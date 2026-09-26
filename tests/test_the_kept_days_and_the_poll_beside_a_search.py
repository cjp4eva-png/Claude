"""The kept days and the poll beside a search (block 26, section 2; list item 147; the
check of block 25, Finding 2).

_day_verdicts copied the kept days when a read began and wrote its copy back when it
ended, so of two reads at once the one that finished last dropped the day the other had
kept; the page's poll for 17 September then found its day gone, took its own newest row
for a landing and read the day again - 16 to 23 s, four of 66 polls, beside a search.
Now the kept days are one dict merged into under the lock; a landing is a row newer than
the page's newest; a question reads the days of its range and no other, one at a time,
and none more once the page has called it off.
"""

from __future__ import annotations

import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from compass.server import CalledOff
from tests.test_a_days_recorded_count_is_one_number import DAY, OTHER, an_event, the_day, the_other_day, trades
from tests.test_alerts_sound_at_once import a_window


class TheKeptDaysTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = a_window()
        self.addCleanup(self.app._stop.set)
        self.slow: dict[str, float] = {}
        self.newer: list = []
        archive = SimpleNamespace(present=True, unreachable="", days=lambda limit=14: [(DAY, 4), (OTHER, 1)],
                                  count=lambda day="": 4 if day == DAY else 1, first_day=lambda: OTHER)
        reader = SimpleNamespace(archive=archive, live_here=True, newer_than=lambda after, day="": list(self.newer),
                                 look=lambda **kw: None, due=lambda: True, every=SimpleNamespace(
                                     total_seconds=lambda: 600.0))

        def read_the_day(day, **kw):  # noqa: ANN001, ANN003, ANN202
            time.sleep(self.slow.get(day, 0.0))
            return {**(the_day() if day == DAY else the_other_day()), "read_at": None}

        for name, value in (("reader", lambda: reader), ("_read_the_day", read_the_day),
                            ("_trade_rows", lambda: trades()), ("_record_pairs", lambda day: []),
                            ("_record_events", lambda day: []), ("_record_lines", lambda: [])):
            patch = mock.patch.object(self.app, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_two_threads_reading_two_days_at_once_keep_both(self) -> None:
        self.slow = {DAY: 0.4, OTHER: 0.05}
        first = threading.Thread(target=self.app._day_verdicts, args=(DAY,))
        second = threading.Thread(target=self.app._day_verdicts, args=(OTHER,))
        first.start()
        time.sleep(0.05)
        second.start()
        first.join(5)
        second.join(5)
        self.assertEqual({DAY, OTHER}, set(self.app._drops_days), "the day the other read kept is still kept")

    def test_a_poll_beside_a_held_search_answers_at_once_and_reads_nothing(self) -> None:
        whole = self.app.drops_screen(since=DAY, until=DAY, dates_set=True)
        newest = max(r["at"] for d in whole["days"] for r in d["rows"])
        self.newer = [e for e, _ in the_day()["verdicts"] if e.occurred_at >= newest]   # the archive's "at or after"
        self.slow = {OTHER: 3.0}
        self.app._drops_days.pop(OTHER, None)
        search = threading.Thread(target=lambda: self.app.drops_screen(search="Vial"), daemon=True)
        search.start()
        time.sleep(0.2)
        reads = len(self.app.days_read)
        took = []
        for _ in range(5):
            t0 = time.perf_counter()
            said = self.app.drops_since(day=DAY, after=newest)
            took.append(time.perf_counter() - t0)
            self.assertEqual([], said["rows"], "nothing the page has is handed back")
            self.assertIn(DAY, self.app._drops_days, "17 September kept at every poll")
        self.assertLess(max(took), 0.1, took)
        self.assertEqual(reads, len(self.app.days_read), "no day read for the poll")
        search.join(10)

    def test_the_newest_row_again_is_never_a_landing_even_with_the_day_not_kept(self) -> None:
        whole = self.app.drops_screen(since=DAY, until=DAY, dates_set=True)
        newest = max(r["at"] for d in whole["days"] for r in d["rows"])
        self.newer = [e for e, _ in the_day()["verdicts"] if e.occurred_at >= newest]
        self.app._drops_days.clear()                     # as after a restart
        reads = len(self.app.days_read)
        said = self.app.drops_since(day=DAY, after=newest)
        self.assertEqual([], said["rows"])
        self.assertEqual(reads, len(self.app.days_read))
        landed = an_event("d9", DAY, "23:59:50")
        self.newer = [landed]
        # A row landing is a write to Black Box's files (here: its live file's log).
        with mock.patch.object(self.app, "_archive_marks", return_value=["-", "-", "-", "a row in the log"]):
            self.app.drops_since(day=DAY, after=newest)
        self.assertEqual(reads + 1, len(self.app.days_read), "a row newer than the page's newest is a landing")

    def test_a_row_landing_in_a_write_ahead_log_or_the_record_moves_the_marks(self) -> None:
        # Found by the suite: Black Box keeps its live file in SQLite's WAL mode, where a
        # new row lands in "<file>-wal" and the file itself is written only at a
        # checkpoint - the poll's quiet answer must see the log move, and the record.
        from compass import droprecord
        from compass.server import AppState
        from tests.compass_support import make_settings, temp_root

        root = temp_root()
        live = root / "live.db"
        live.write_bytes(b"SQLite format 3")
        app = AppState(make_settings(root, live_archive_path=str(live)))
        self.addCleanup(app._stop.set)
        quiet = app._poll_marks()
        self.assertEqual(quiet, app._poll_marks(), "nothing written, nothing moved")
        (root / "live.db-wal").write_bytes(b"a page with a new row")
        in_the_log = app._poll_marks()
        self.assertNotEqual(quiet, in_the_log, "a row in the log moves the marks; the file itself did not")
        self.assertNotEqual(app._archive_marks()[2:], ["-", "-"], "the live file and its log are watched")
        record = droprecord.record_path(app.settings.storage.state_directory)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text('{"kind": "drop"}\n', encoding="utf-8")
        self.assertNotEqual(in_the_log, app._poll_marks(), "a line in the drop record moves them too")

    def test_a_from_of_three_days_ago_reads_three_days(self) -> None:
        from compass.blackbox import today as _today
        import datetime as _dt

        today = _today()
        days = [(_dt.date.fromisoformat(today) - _dt.timedelta(days=n)).isoformat() for n in range(0, 9)]
        self.app._days_with_rows = lambda reader: list(days)
        self.app.days_read.clear()
        said = self.app.drops_screen(since=days[2], until=today, dates_set=True)
        self.assertEqual([days[1], days[2]], sorted(self.app.days_read, reverse=True),
                         "the two past days of the range read; today is the kept day")
        self.assertEqual((days[2], today), (said["since"], said["until"]))

    def test_a_question_called_off_reads_no_further_day(self) -> None:
        import datetime as _dt
        from compass.blackbox import today as _today

        today = _today()
        days = [(_dt.date.fromisoformat(today) - _dt.timedelta(days=n)).isoformat() for n in range(1, 6)]
        self.app._days_with_rows = lambda reader: list(days)
        self.app.days_read.clear()
        asked = iter([True, False])
        with self.assertRaises(CalledOff):
            self.app.drops_screen(since=days[-1], until=days[0], dates_set=True,
                                  still_asked=lambda: next(asked, False))
        self.assertEqual(1, len(self.app.days_read))


if __name__ == "__main__":
    unittest.main()
