"""The Vol. 4 rule (block 16, section 3; list item 90; his decision of 23 September:
"Add the rule").

After block 15's 6b Astralaria Vol. 4 read "READY - buy it now from Grandmaster
Craftsman Hobbs" because the seller's record carries only the mastery he has,
while the game sells it only after The Mechanism is crafted - a WAITING craft
step on the same plan.  A part named in its own collection's unlock words now
waits on the thing those words name when it is a step of the plan; otherwise
the row stays, and its "i" says what the collection's words ask.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from compass.projects.plan import BLOCKED, DONE, READY, WAITING, Line, PlanBuilder

LOCK = ("not unlocked yet: nothing on record says what unlocks it · its part Astralaria Vol. 4: purchasable "
        "after crafting The Mechanism and training the Scholar of Secrets mastery (Grandmaster Craftsman "
        "Hobbs, Lion's Arch)")


def the_rows(mechanism_state: str = WAITING, with_mechanism: bool = True):
    heading = Line(state=BLOCKED, kind="collect", step="Astralaria IV: The Cosmos", need=54, have=0,
                   unblock=LOCK, heading=True)
    part = Line(state=READY, kind="buy", step="Astralaria Vol. 4", need=1, have=0,
                how="buy it now from Grandmaster Craftsman Hobbs, Trader's Forum, with 80c of your 9,652g 24s 35c",
                group="Astralaria IV: The Cosmos")
    lines = [heading]
    if with_mechanism:
        lines.append(Line(state=mechanism_state, kind="craft", step="The Mechanism", need=1, have=0))
    return heading, part, SimpleNamespace(lines=lines)


class TheRuleTests(unittest.TestCase):
    def test_vol_4_waits_on_the_mechanism_in_the_plans_own_words(self) -> None:
        heading, part, plan = the_rows()
        PlanBuilder._wait_on_what_the_lock_names(part, LOCK, heading, plan, [part])
        self.assertEqual(WAITING, part.state)
        # Waits on it, is not made of it (block 17, section 2): the row keeps its
        # own price, so The Mechanism is a wait, never an ingredient.
        self.assertEqual(["The Mechanism"], part.waits_on)
        self.assertEqual([], part.needs)
        self.assertEqual("buy it from Grandmaster Craftsman Hobbs, Trader's Forum, with 80c of your 9,652g 24s 35c; "
                         "after The Mechanism (in this plan)", part.how)

    def test_once_the_mechanism_is_done_the_row_is_as_it_was(self) -> None:
        heading, part, plan = the_rows(mechanism_state=DONE)
        PlanBuilder._wait_on_what_the_lock_names(part, LOCK, heading, plan, [part])
        self.assertEqual(READY, part.state)
        self.assertTrue(part.how.startswith("buy it now from"))

    def test_a_named_thing_not_on_the_plan_leaves_the_row_and_says_so_behind_its_i(self) -> None:
        heading, part, plan = the_rows(with_mechanism=False)
        PlanBuilder._wait_on_what_the_lock_names(part, LOCK, heading, plan, [part])
        self.assertEqual(READY, part.state)
        self.assertEqual("what Astralaria IV: The Cosmos asks: purchasable after crafting The Mechanism and training "
                         "the Scholar of Secrets mastery (Grandmaster Craftsman Hobbs, Lion's Arch)", part.explain)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
