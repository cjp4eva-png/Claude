"""The settings file's safety copies are pruned among Compass's own (block 19,
section 1; the install's finding of 24 September, his "i agree").

At the install, DEDICATED-PC's config folder kept config.local.json.before-auto-refresh
and .before-minis and neither of the day's two saves: every ".before-*" was sorted
by name, a letter sorts after a digit, and the fresh stamped copy was the one
removed.  Only the copies Compass made - ".before-<8 digits>-<6 digits>", exactly -
are counted and pruned now, by their stamp; any other copy is left alone.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass import keyrows

from tests.compass_support import temp_root


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = temp_root() / "config"
        self.folder.mkdir(parents=True)
        self.config = self.folder / "config.local.json"
        self.config.write_text(json.dumps({"api_key": None, "drf": {"token": None}}, indent=2) + "\n",
                               encoding="utf-8")

    def copy(self, suffix: str) -> Path:
        path = self.folder / f"config.local.json.before-{suffix}"
        path.write_text("{}", encoding="utf-8")
        return path

    def left(self) -> list[str]:
        return sorted(p.name for p in self.folder.iterdir() if p.name != "config.local.json")

    def save(self, minute: int) -> None:
        keyrows.write_value(self.config, "token", f"token-{minute}", now=_dt.datetime(2026, 9, 24, 14, minute, 4))


class TheCopiesTests(Base):
    def test_the_two_newest_stamped_are_kept_and_both_letter_named(self) -> None:
        self.copy("auto-refresh")
        self.copy("minis")
        for stamp in ("20260920-101500", "20260922-090000", "20260923-235959"):
            self.copy(stamp)
        self.save(3)
        self.assertEqual(["config.local.json.before-20260923-235959", "config.local.json.before-20260924-140304",
                          "config.local.json.before-auto-refresh", "config.local.json.before-minis"], self.left())

    def test_two_saves_beside_two_letter_named_copies_leave_four_files(self) -> None:
        self.copy("auto-refresh")
        self.copy("minis")
        self.save(2)
        self.save(3)
        self.assertEqual(4, len(self.left()), self.left())
        self.assertIn("config.local.json.before-20260924-140204", self.left(), "the first save's copy is kept")
        self.assertIn("config.local.json.before-20260924-140304", self.left(), "and the second's")

    def test_a_stamp_like_name_with_more_after_it_is_foreign_and_stays(self) -> None:
        foreign = self.copy("20260101-000000-old")
        also = self.copy("20260101-0000")
        self.save(1)
        self.save(2)
        self.save(3)
        self.assertTrue(foreign.is_file())
        self.assertTrue(also.is_file())
        self.assertEqual(["config.local.json.before-20260101-0000", "config.local.json.before-20260101-000000-old",
                          "config.local.json.before-20260924-140204", "config.local.json.before-20260924-140304"],
                         self.left())

    def test_the_stamp_decides_not_the_name(self) -> None:
        self.assertEqual([], keyrows.own_copies(self.config))
        for stamp in ("20260924-090000", "20260923-235959", "20260101-000000"):
            self.copy(stamp)
        self.copy("zzz")
        self.assertEqual(["20260101-000000", "20260923-235959", "20260924-090000"],
                         [p.name.rsplit("-", 2)[-2] + "-" + p.name.rsplit("-", 1)[-1]
                          for p in keyrows.own_copies(self.config)])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
