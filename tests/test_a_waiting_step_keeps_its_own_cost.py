"""A waiting step keeps its own cost (block 17, section 2; finding 3 of the block-16 check).

Astralaria Vol. 4 is sold only after The Mechanism is crafted.  Block 16 made it
wait on that step with the plan's "needs" link - which is the ingredient link -
so the row's money showed The Mechanism's 25g 30s 96c instead of its own 80c,
and the 80c left "left to spend", because a row that needs another row is
counted as made from it.  Six older "after X (in this plan)" rows had the same
shape since block 11.  Now a row WAITS ON a step without being made of it: its
own price stays its own, it stays in "left to spend", and the step it waits on
is neither added to its money nor counted twice.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from compass.projects.plan import READY, WAITING, Line, Plan, PlanBuilder

MECHANISM = 253096      # 25g 30s 96c, The Mechanism's cost that day
VOL_4 = 80              # 80c, the book's own price


def a_builder() -> PlanBuilder:
    builder = PlanBuilder.__new__(PlanBuilder)
    builder.wants, builder.demand, builder.goal_name = {}, {}, "Astralaria"
    return builder


def the_plan() -> Plan:
    mechanism = Line(state=READY, kind="craft", step="The Mechanism", need=1, have=0, get_copper=MECHANISM,
                     get="25g 30s 96c")
    vol_4 = Line(state=WAITING, kind="buy", step="Astralaria Vol. 4", need=1, have=0, get_copper=VOL_4, get="80c",
                 how="buy it from Grandmaster Craftsman Hobbs, Trader's Forum; after The Mechanism (in this plan)",
                 waits_on=["The Mechanism"])
    heading = Line(state=WAITING, kind="collect", step="Astralaria IV: The Cosmos", need=1, have=0, heading=True,
                   needs=["Astralaria Vol. 4"])
    goal = Line(state=WAITING, kind="craft", step="Astralaria", need=1, have=0, needs=["The Mechanism", heading.step])
    return Plan(project=SimpleNamespace(name="Astralaria"), lines=[mechanism, vol_4, heading, goal])


class AWaitIsNoIngredientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.builder = a_builder()
        self.plan = the_plan()
        self.builder._roll_up(self.plan)
        self.vol_4 = self.plan.lines[1]

    def test_the_row_keeps_its_own_price(self) -> None:
        self.assertEqual((VOL_4, "80c"), (self.vol_4.get_copper, self.vol_4.get))

    def test_it_stays_in_left_to_spend_as_itself_and_the_step_is_counted_once(self) -> None:
        paid = self.builder._paid_for(self.plan)
        self.assertEqual(["The Mechanism", "Astralaria Vol. 4"], [line.step for line in paid])
        self.builder._summarise(self.plan, None)
        self.assertEqual(MECHANISM + VOL_4, self.plan.summary.left_to_spend)

    def test_its_money_says_whose_wait_and_that_the_price_is_its_own(self) -> None:
        self.builder._summarise(self.plan, None)
        self.assertEqual("waits on The Mechanism; its own price 80c", self.vol_4.get_hover)

    def test_it_still_waits_and_its_chain_runs_through_the_step(self) -> None:
        self.plan.lines[0].lead_days = 3
        self.builder._chain(self.plan)
        self.assertEqual((3, "The Mechanism"), (self.vol_4.chain_days, self.vol_4.chain_from))
        self.assertIs(self.plan.lines[0], self.builder._first_doable(self.plan, self.vol_4))

    def test_the_row_payload_carries_the_hover(self) -> None:
        from compass.screens.projects import _line_row

        self.builder._summarise(self.plan, None)
        self.assertEqual("waits on The Mechanism; its own price 80c", _line_row(self.vol_4)["get_hover"])

    def test_the_page_shows_the_hover_on_the_money(self) -> None:
        from pathlib import Path

        page = (Path(__file__).resolve().parents[1] / "compass" / "web" / "projects.js").read_text(encoding="utf-8")
        self.assertIn("if (line.get_hover) cell.title = line.get_hover;", page)


class AnIngredientIsStillAnIngredientTests(unittest.TestCase):
    def test_a_row_made_of_a_step_still_carries_its_cost(self) -> None:
        builder = a_builder()
        plan = the_plan()
        plan.lines[1].waits_on, plan.lines[1].needs = [], ["The Mechanism"]
        builder._roll_up(plan)
        self.assertEqual(MECHANISM, plan.lines[1].get_copper, "the old link, kept for real ingredients")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
