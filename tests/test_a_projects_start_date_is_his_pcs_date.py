"""A project's start date is his PC's date (block 58, section 4; his 431; the block-57 check's Finding 10).

At 8a96340 the Projects screen wrote the stored moment's first ten characters - the UTC date - so The Bifrost added at
20:15 his clock on 14 Oct read "started 2026-10-15".  Now the started date, and the finished date a project row names,
are the day on his PC's own calendar, as every other clock Compass shows; the stored moment is unchanged (UTC).
"""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.projects import Project, ProjectStore
from compass.projects.plan import Plan
from compass.projects.sharing import Reservations
from compass.screens import projects as screen

HIS = _dt.timezone(_dt.timedelta(hours=-4))              # his clock in October (EDT)
AT_2130 = "2026-10-15T01:30:00+00:00"                     # 21:30 his clock on 14 Oct
AT_1000 = "2026-10-14T14:00:00+00:00"                     # 10:00 his clock on 14 Oct


class HisDay(unittest.TestCase):
    def test_added_after_20_00_his_clock_started_today(self) -> None:
        self.assertEqual("2026-10-14", screen.his_day(AT_2130, HIS))
        self.assertEqual("2026-10-14", screen.his_day("2026-10-15T01:30:00Z", HIS))

    def test_added_at_10_00_unchanged(self) -> None:
        self.assertEqual("2026-10-14", screen.his_day(AT_1000, HIS))
        self.assertEqual(AT_1000[:10], screen.his_day(AT_1000, HIS))

    def test_none_and_a_stamp_that_does_not_read(self) -> None:
        self.assertEqual("", screen.his_day("", HIS))
        self.assertEqual("", screen.his_day(None, HIS))
        self.assertEqual("2026-10-1x", screen.his_day("2026-10-1x and more", HIS))

    def test_his_pcs_own_calendar_by_default(self) -> None:
        local = _dt.datetime.fromisoformat(AT_2130).astimezone().date().isoformat()
        self.assertEqual(local, screen.his_day(AT_2130))


class TheScreen(unittest.TestCase):
    def built(self, started: str, done_at: str = "") -> screen.ProjectsView:
        project = Project(name="The Bifrost", kind="item", started_at=started, done_at=done_at)
        store = ProjectStore([project])
        return screen.build(store, {"The Bifrost": Plan(project=project)}, Reservations(), open_name="The Bifrost")

    def test_the_header_and_the_tab_name_his_day_and_the_stored_moment_is_kept(self) -> None:
        view = self.built(AT_2130, done_at=AT_2130)
        local = screen.his_day(AT_2130)
        self.assertEqual(local, view.header["started"])
        self.assertEqual(local, view.header["done_at"])
        tab = next(t for t in list(view.tabs) + list(view.folded) if t["name"] == "The Bifrost")
        self.assertEqual(f"finished {local}", tab["note"])
        self.assertEqual(AT_2130, tab["done_at"], "the stored moment unchanged (UTC)")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
