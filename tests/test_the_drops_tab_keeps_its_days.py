"""The Drops tab keeps its assembled days (block 22, section 4; list item 117).

Each day was read once and kept, but put together again on every call: 0.76 s for
the tab's first answer every time on 24 September, 1.9 s for 16 to 24 September.
Of that, 0.74 s was one question to the archive - which days hold rows - asked of
all 930 MB each time, and the rest was making the rows of days that had not moved.
Now a past day's rows are kept by what they were built from, and the day list by
the archive files' own write times; today is put together on every call.
"""

from __future__ import annotations

import json
import unittest
from collections import Counter
from unittest import mock

from compass.droprecord import record_path
from compass.screens import drops as screen
from compass.server import AppState

from tests.compass_support import make_settings, rows_of, temp_root
from tests.test_graph import build_world
from tests.test_the_drops_tab_joins_new_and_old import DUST, VIAL, a_line, an_archive

DAYS = ("2026-09-22", "2026-09-23", "2026-09-24")


def at(day: str, hour: int, minute: int) -> str:
    """Mid-afternoon UTC is the same day on his clock."""
    return f"{day}T{hour:02d}:{minute:02d}:07.1234567+00:00"


class AssembledDays(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        rows = []
        for n, day in enumerate(DAYS):
            for m in range(3):
                rows.append((f"k{n}{m}", at(day, 16, m), "Don Ramon", "item", DUST, 1 + m, 1330, 2104, None, 300))
        (self.root / "bb").mkdir()
        archive = an_archive(self.root / "bb", rows)
        self.settings = make_settings(self.root, archive_path=str(archive.path))
        self.state = AppState(self.settings)
        self.state.load()
        self.state.DAY_AGAIN_SECONDS = 0.0        # a day that moved is read again at once here
        self.made: Counter = Counter()
        real = screen.row_of

        def counted(event, verdict, values=None):  # noqa: ANN001, ANN202 - values: block 32, section 1
            self.made[event.local_day()] += 1
            return real(event, verdict, values)

        patcher = mock.patch.object(screen, "row_of", counted)
        patcher.start()
        self.addCleanup(patcher.stop)

    def the_range(self) -> dict:
        return self.state.drops_screen(since=DAYS[0], until=DAYS[-1], dates_set=True)

    def test_a_second_call_assembles_no_past_day_again_and_reads_the_same(self) -> None:
        first = self.the_range()
        self.assertEqual({day: 3 for day in DAYS}, dict(self.made))
        self.made.clear()
        second = self.the_range()
        self.assertEqual({}, dict(self.made), "no past day put together again")
        self.assertEqual(rows_of(first), rows_of(second))
        self.assertEqual([d["heading"] for d in first["days"]], [d["heading"] for d in second["days"]])

    def test_the_filters_the_search_and_the_floor_still_work_on_the_kept_rows(self) -> None:
        self.the_range()
        self.made.clear()
        found = self.state.drops_screen(since=DAYS[0], until=DAYS[-1], dates_set=True, search="Crystalline",
                                        at_least=2104 * 2, which=screen.DROPS)
        self.assertEqual({}, dict(self.made))
        self.assertEqual(6, found["shown"], "two of three a day are worth at least two dust")
        self.assertEqual(0, self.state.drops_screen(since=DAYS[0], until=DAYS[-1], dates_set=True,
                                                    search="Vial")["shown"])

    def test_a_day_whose_record_gained_a_row_is_put_together_again_and_no_other(self) -> None:
        self.the_range()
        self.made.clear()
        path = record_path(self.settings.storage.state_directory)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps(a_line("2026-09-24T17:30:07.7654321Z", {VIAL: 2})) + "\n")
        said = self.the_range()
        self.assertEqual({"2026-09-24": 4}, dict(self.made), "that day again, with its new row; the others kept")
        self.assertEqual(1, sum(1 for r in rows_of(said) if r.get("item_id") == VIAL), "the tab shows it")

    def test_the_day_list_is_asked_again_only_when_the_archive_is_written(self) -> None:
        reader = self.state.reader()
        with mock.patch.object(type(reader.archive), "days", autospec=True,
                               side_effect=lambda archive, limit=14: [(d, 3) for d in DAYS]) as asked:
            self.state._days_kept = None
            self.the_range()
            self.the_range()
            self.assertEqual(1, asked.call_count)
            import os
            import time

            path = self.settings.drops.archive_path
            os.utime(path, (time.time() + 5, time.time() + 5))
            self.the_range()
            self.assertEqual(2, asked.call_count)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
