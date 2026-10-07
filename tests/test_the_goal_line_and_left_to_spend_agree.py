"""A plan's goal line, its Left to spend box and its Making figure are ONE figure (block 50; the block-49 check's
Finding 17, question 364).

His Obsidian Light Pants on 7 October: 21 of 33 steps done, and the four open steps the box pays for are paid in Pinch
of Stardust, in lanterns lit and in Research Note - none in gold.  The box said "not priced: nothing on this plan has a
gold figure" while the goal's own line said "uses what you hold" at 0, and the plan truths failed (None != 0).  Now:
priced open steps - their sum on both; none priced and none that could not be - 0 on both ("uses what you hold" on the
line, "nothing" in the box, as before); none priced and some that could not be - "not priced" on both, and the Making
figure the same, with no other total standing in.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from compass.graph.model import format_gold
from compass.projects.model import Project
from compass.projects.plan import Line, Plan, PlanBuilder

NOT_PRICED = "not priced: nothing on this plan has a gold figure"


def _builder(goal: str) -> PlanBuilder:
    builder = PlanBuilder.__new__(PlanBuilder)
    builder.goal_name = goal
    return builder


def _plan(*paid: Line, goal_get: str = "uses what you hold", goal_copper: int | None = 0,
          waits_on: tuple[str, ...] = ()) -> tuple[PlanBuilder, Plan, Line]:
    """The goal made of a gift that is made of ``paid`` - the lines nothing else on the plan stands on."""
    goal = Line(state="WAITING", kind="craft", step="Obsidian Light Pants", need=1, have=0, get=goal_get,
                get_copper=goal_copper, needs=["Gift of Expertise"], waits_on=list(waits_on), source="craft")
    gift = Line(state="READY", kind="forge", step="Gift of Expertise", need=1, have=0, get="uses what you hold",
                get_copper=0, needs=[line.step for line in paid], source="forge")
    plan = Plan(project=Project(name="Obsidian Light Pants", item_id=101501), lines=[goal, gift, *paid])
    return _builder("Obsidian Light Pants"), plan, goal


def _open(step: str, get: str, copper: int | None) -> Line:
    return Line(state="READY", kind="buy", step=step, need=1, have=0, get=get, get_copper=copper, source="vendor_buy")


class OneFigureTests(unittest.TestCase):
    def test_none_priced_some_could_not_be_both_say_not_priced(self) -> None:
        builder, plan, goal = _plan(_open("Hydrocatalytic Reagent", "313 now: 15,650 Research Note", None),
                                    _open("Gift of Amnytas", "44 lanterns to light · 11 of 55 are lit", None))
        builder._summarise(plan, None)
        self.assertIsNone(plan.summary.left_to_spend)
        self.assertEqual(2, plan.summary.left_to_spend_unknown)
        self.assertEqual(NOT_PRICED, plan.summary.spend_text())
        self.assertIsNone(goal.get_copper, "never 0 on the line beside a box with no gold figure")
        self.assertEqual(NOT_PRICED, goal.get, "the goal line says what the box says")
        made = builder._compare(plan, SimpleNamespace(total=1_234_567), None)
        self.assertIsNone(made.making_gold, "the Making figure follows: no other total stands in")

    def test_none_priced_none_unpriced_both_are_nothing(self) -> None:
        builder, plan, goal = _plan(_open("Gift of Research", "nothing", None))
        builder._summarise(plan, None)
        self.assertEqual(0, plan.summary.left_to_spend)
        self.assertEqual("nothing", plan.summary.spend_text())
        self.assertEqual((0, "uses what you hold"), (goal.get_copper, goal.get), "as before")
        self.assertEqual(0, builder._compare(plan, SimpleNamespace(total=5), None).making_gold)

    def test_priced_steps_their_sum_on_both(self) -> None:
        builder, plan, goal = _plan(_open("Glob of Ectoplasm", "25s", 2_500),
                                    _open("Mystic Coin", "1g 40s", 14_000),
                                    _open("Pouch of Stardust", "1 now: 250 Pinch of Stardust", None))
        builder._summarise(plan, None)
        self.assertEqual(16_500, plan.summary.left_to_spend)
        self.assertEqual((16_500, format_gold(16_500)), (goal.get_copper, goal.get), "as before")
        self.assertEqual(16_500, builder._compare(plan, SimpleNamespace(total=99), None).making_gold)

    def test_a_waiting_goals_hover_says_what_its_cell_says(self) -> None:
        builder, plan, goal = _plan(_open("Pouch of Stardust", "1 now: 250 Pinch of Stardust", None),
                                    waits_on=("Gift of Stormy Skies",))
        builder._summarise(plan, None)
        self.assertEqual(f"waits on Gift of Stormy Skies; {NOT_PRICED}", goal.get_hover)

    def test_a_goal_made_of_nothing_on_the_plan_keeps_its_own_line(self) -> None:
        goal = Line(state="READY", kind="buy", step="Mini Llama", need=1, have=0, get="12g", get_copper=120_000,
                    source="vendor_buy")
        plan = Plan(project=Project(name="Mini Llama"), lines=[goal])
        _builder("Mini Llama")._summarise(plan, None)
        self.assertEqual((120_000, 120_000, "12g"), (plan.summary.left_to_spend, goal.get_copper, goal.get))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
