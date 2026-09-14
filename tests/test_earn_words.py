"""What an earn step is called, built in one place for both screens.

The Command Center used to read the plan's get cell and guess from its exact
spelling.  The day that cell started saying why a thing has no price, the guard
stopped matching and line 3 of Do next read "Earn not priced: it is earned, not
bought" where it had read "Earn 3 Gift of Battle".

A get cell that begins with "not priced" answers the Projects tab's get column
and nothing else.  It is never words for a *what* on any screen.
"""

from __future__ import annotations

import unittest

from compass.projects.plan import Line, earn_words, is_a_reason, not_priced, EARNED_NOT_BOUGHT
from compass.screens import command


def a_line(**kw) -> Line:
    base = dict(state="READY", kind="earn", step="Gift of Battle", need=5, have=2,
                get=not_priced(EARNED_NOT_BOUGHT),
                how="the Gift of Battle reward track in WvW - World versus World (about 8 h)")
    base.update(kw)
    return Line(**base)


class WhatAnEarnStepIsCalledTests(unittest.TestCase):
    def test_it_is_how_many_are_short_and_the_steps_own_name(self) -> None:
        self.assertEqual("Earn 3 Gift of Battle", earn_words(a_line()))

    def test_with_nothing_short_it_is_just_the_step(self) -> None:
        self.assertEqual("Earn Gift of Battle", earn_words(a_line(need=5, have=5)))
        self.assertEqual("Earn Gift of Battle", earn_words(a_line(need=5, have=9)))

    def test_a_big_count_is_grouped_the_way_he_reads_one(self) -> None:
        said = earn_words(a_line(step="WvW Skirmish Claim Ticket", need=1500, have=364))
        self.assertEqual("Earn 1,136 WvW Skirmish Claim Ticket", said)

    def test_the_get_cell_never_reaches_the_words(self) -> None:
        """Whatever the cell says - a reason, a price, a currency count - the
        words are the step and the shortfall."""
        for cell in (not_priced(EARNED_NOT_BOUGHT), "not priced", "86 Legendary Insight",
                     "12g 30s 00c", ""):
            self.assertEqual("Earn 3 Gift of Battle", earn_words(a_line(get=cell)), cell)


class TheCommandCenterAsksThePlanTests(unittest.TestCase):
    def test_the_gift_of_battle_line_reads_its_own_words_again(self) -> None:
        self.assertEqual("Earn 3 Gift of Battle", command._one_words(a_line()))

    def test_no_what_ever_carries_a_reason(self) -> None:
        for cell in (not_priced(EARNED_NOT_BOUGHT), not_priced("no price on record for Thing"),
                     not_priced("it is no longer in the game")):
            said = command._one_words(a_line(get=cell))
            self.assertNotIn("not priced", said, cell)

    def test_the_other_kinds_are_untouched(self) -> None:
        self.assertEqual("Buy 3 Gift of Battle", command._one_words(a_line(kind="buy")))
        self.assertEqual("Craft 3 Gift of Battle", command._one_words(a_line(kind="craft")))


class AReasonIsNotWordsTests(unittest.TestCase):
    def test_it_knows_a_reason_when_it_sees_one(self) -> None:
        self.assertTrue(is_a_reason(not_priced(EARNED_NOT_BOUGHT)))
        self.assertTrue(is_a_reason("not priced"))
        self.assertTrue(is_a_reason("Not priced: nothing on record prices it"))

    def test_and_a_figure_when_it_sees_one(self) -> None:
        for cell in ("12g 30s 00c", "86 Legendary Insight", "uses what you hold", "nothing", ""):
            self.assertFalse(is_a_reason(cell), cell)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
