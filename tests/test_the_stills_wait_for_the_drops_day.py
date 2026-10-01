"""Block 40, section 1(h) (the block-35 check's Finding 9): the stills tool stops waiting on a short Drops day.

The Drops shot was ready when the page held more than three rows, so a day of fewer than four waited the whole seven
minutes (427.7 s measured) before its still - a right picture, taken late.  It is ready now when the tab says its day
is drawn: its own line above the days says how many rows it shows ("2 shown today · ..."), and that many are on the
page - or the 300 the tab's fold shows of a longer day.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import take_the_stills as stills  # noqa: E402

from compass.screens import drops as screen  # noqa: E402


class TheDropsShotWaitsForItsDayTests(unittest.TestCase):
    def the_drops_shot(self) -> tuple:
        return next(shot for shot in stills.SHOTS if shot[0] == "6-drops.png")

    def test_ready_when_the_tab_says_its_day_is_drawn_never_on_a_count_of_four(self) -> None:
        ready = self.the_drops_shot()[3]
        self.assertIn(stills.DROPS_DRAWN, ready)
        self.assertIn(stills.SETTLED, ready)
        self.assertNotIn("length > 3", ready)

    def test_the_line_it_reads_is_the_tabs_own_count(self) -> None:
        self.assertIn("getElementById('drops-count')", stills.DROPS_DRAWN)
        self.assertTrue(screen.COUNT.startswith("{rows:,} shown "), "the words the tool reads the number from")
        for rows in (0, 2, 484):
            said = screen.COUNT.format(rows=rows, when="today", drops=0, drop_word="drops")
            self.assertRegex(said, r"^([0-9,]+) shown ")

    def test_a_longer_day_is_drawn_at_the_tabs_fold(self) -> None:
        self.assertEqual(300, screen.FOLD_AT)
        self.assertIn("Math.min(n, 300)", stills.DROPS_DRAWN)


if __name__ == "__main__":
    unittest.main()
