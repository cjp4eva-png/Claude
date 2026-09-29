"""Block 29, section 2, truth (v): a festival hour of 150,000 rows is kept in under 500 MB.

The flood test measured the window where he plays growing 1,050 MB over the hour: the
record's lines kept parsed (four times their bytes, and the record holds every day since
the switch), the words of every line heard kept twice, each hearing and each row's change
kept for the day, each row's objects with a dict of their own and its words - the times of
its message, the character on the map - made again for every row.  Now the record's lines
are kept as their bytes and parsed where asked; only the newest lines heard keep their
words; the changes the page is told of are the newest ones; a row's objects are slotted and
the words many rows share are made once.
"""

from __future__ import annotations

import datetime as _dt
import gc
import json
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

from compass.droprecord import record_path
from compass.keptday import KeptDay
from compass.server import AppState
from tests.test_the_day_is_judged_the_same_both_ways import (ECTO, QUARTZ, a_day, a_line, a_window, differences,
                                                             the_day)

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off

UTC = _dt.timezone.utc


def write_record(app: AppState, lines: list[dict]) -> Path:
    path = record_path(app.settings.storage.state_directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        for line in lines:
            out.write(json.dumps(line) + "\n")
    return path


class TheRecordIsKeptAsItsBytesTests(unittest.TestCase):
    def test_each_reader_parses_only_what_it_asks_for(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        now = _dt.datetime.now(tz=UTC).replace(hour=12)
        yesterday = now - _dt.timedelta(days=1)
        old = [a_line(yesterday + _dt.timedelta(seconds=n), {ECTO: 1}, {}, n + 1) for n in range(5)]
        new = [a_line(now + _dt.timedelta(seconds=n), {QUARTZ: 2}, {}, n + 10) for n in range(5)]
        new[2]["map_id"], new[2]["map_name"] = 1452, "Lion's Arch"
        write_record(app, old + new)
        kept = app._grown(record_path(app.settings.storage.state_directory), "_record_kept")
        self.assertTrue(all(isinstance(raw, bytes) for raw in kept[1]), "kept as the bytes written")
        self.assertEqual(10, len(app._record_lines()))
        today = now.astimezone().date().isoformat()
        self.assertEqual([line["key"] for line in new], [line["key"] for line in app._record_lines(day=today)])
        self.assertEqual([line["key"] for line in old], [line["key"] for line in app._record_lines(having=ECTO)])
        self.assertEqual({today, yesterday.astimezone().date().isoformat()}, app._record_days())
        self.assertEqual(new[2]["key"], app._record_newest_map()["key"])
        with mock.patch("compass.server.json.loads", wraps=json.loads) as parsed:
            app._record_newest_map()
            self.assertEqual(1, parsed.call_count, "the map's line alone is parsed")


class OnlyTheNewestHeardKeepTheirWordsTests(unittest.TestCase):
    def test_a_build_after_many_heard_still_has_every_line(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=30)
        lines = [a_line(at, items, curr, n + 1) for n, (at, items, curr) in enumerate(a_day(start, 40, every=2.0))]
        with mock.patch.object(AppState, "HEARD_KEPT_WHOLE", 6):
            for line in lines:
                app._write_the_alerts_log(app.heard_at_once(line))
            write_record(app, lines)                     # every line heard is written at once
            self.assertEqual(6, sum(1 for text in app._heard.values() if text is not None))
            self.assertEqual(40, len(app._heard), "every key kept: heard once is heard")
            self.assertEqual(6, len(app.heard_today()))
            day = app.today_kept()["day"]
            self.assertEqual([line["key"] for line in lines[10:]],
                             [line["key"] for line in app._heard_after(day, 10)], "the rest read from the record")
            heard = the_day(app)
            app._build_today()
            self.assertEqual([], differences(heard, the_day(app)))


class APageThatSleptTakesTodayWholeTests(unittest.TestCase):
    def test_a_number_older_than_the_kept_changes(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=30)
        lines = [a_line(at, items, curr, n + 1) for n, (at, items, curr) in enumerate(a_day(start, 60, every=2.0))]
        with mock.patch.object(KeptDay, "CHANGES_KEPT", 40):
            for line in lines[:10]:
                app._write_the_alerts_log(app.heard_at_once(line))
            kept = app.kept_today()
            day, asleep = kept.day, kept.seq
            for line in lines[10:]:
                app._write_the_alerts_log(app.heard_at_once(line))
            self.assertGreater(kept.changes_from, asleep)
            self.assertLessEqual(len(kept.changes), 40)
            said = app._today_payload_for_since(day, "", "all", "", 0, changed=asleep, built=kept.built)
            self.assertIsNotNone(said.get("whole_day"), "told whole")
            self.assertNotIn("day_counts", said)
            self.assertEqual(kept.seq, said["seq"])
            recent = kept.seq - 3
            said = app._today_payload_for_since(day, "", "all", "", 0, changed=recent, built=kept.built)
            self.assertIn("day_counts", said, "a recent number is told one by one")
            self.assertEqual((kept.rows, kept.drops), kept.view_counts(("all", "", 0), lambda one: True))


class ARowIsSmallTests(unittest.TestCase):
    def test_the_rows_of_one_message_share_their_words(self) -> None:
        app = a_window()
        self.addCleanup(app._stop.set)
        at = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=5)
        app._write_the_alerts_log(app.heard_at_once(a_line(at, {ECTO: 1, QUARTZ: 2}, {}, 1)))
        one, two = app.today_kept()["rows"][:2]
        for field in ("time", "time_full", "day", "who"):
            self.assertIs(one[field], two[field], field)

    def test_a_row_kept_costs_under_three_kilobytes(self) -> None:
        # A made day of 1,500 messages, two rows each (a festival message is nearly four,
        # so a message's own share weighs twice here): 3,537 bytes a row at 53c3433,
        # 2,689 now; the festival hour's shape: 4.4 KB a row before (tracemalloc, 20,000
        # messages heard on both PCs).
        app = a_window()
        self.addCleanup(app._stop.set)
        start = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=50)
        lines = [a_line(at, items, curr, n + 1) for n, (at, items, curr) in enumerate(a_day(start, 1500, every=1.5))]
        app._write_the_alerts_log(app.heard_at_once(lines[0]))
        gc.collect()
        tracemalloc.start()
        try:
            before = tracemalloc.take_snapshot()
            for line in lines[1:]:
                app._write_the_alerts_log(app.heard_at_once(line))
            gc.collect()
            after = tracemalloc.take_snapshot()
        finally:
            tracemalloc.stop()
        grown = sum(stat.size_diff for stat in after.compare_to(before, "filename"))
        rows = app.today_kept()["rows"]
        each = grown / len(rows)
        print(f"[kept small] {len(rows):,} rows kept in {grown / 1e6:.1f} MB: {each:,.0f} bytes a row")
        self.assertLess(each, 3000)


if __name__ == "__main__":
    unittest.main()
