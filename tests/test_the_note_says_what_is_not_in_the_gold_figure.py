"""The note under the plan's table says what kind of steps are not in the gold figure (block 51, section 2; question
371 of 7 Oct, the block-50 check's Finding 4).

His Obsidian Light Pants on 7 October: the four open steps the box pays for are paid in Pinch of Stardust, in lanterns
lit and in Research Note - priced in their own currencies, none in gold - and the note under the table said "4 steps
could not be priced, so 'left to spend' is what the priced ones come to and no more", beside a box that says nothing
on the plan has a gold figure.  Now the note counts the two kinds apart: steps paid in something other than gold (their
get words name it) and steps nothing prices ("not priced: <why>"); and it ends by what is true of the box - "counts
gold only and is what the priced ones come to" when something is priced, "has no gold figure" when nothing is.
"""

from __future__ import annotations

import unittest

from compass.projects.model import Project
from compass.projects.plan import Line, Plan, PlanBuilder


def _summarised(*paid: Line) -> Plan:
    """The goal made of a gift that is made of ``paid`` - the lines the box pays for."""
    goal = Line(state="WAITING", kind="craft", step="Obsidian Light Pants", need=1, have=0, get="uses what you hold",
                get_copper=0, needs=["Gift of Expertise"], source="craft")
    gift = Line(state="READY", kind="forge", step="Gift of Expertise", need=1, have=0, get="uses what you hold",
                get_copper=0, needs=[line.step for line in paid], source="forge")
    plan = Plan(project=Project(name="Obsidian Light Pants", item_id=101501), lines=[goal, gift, *paid])
    builder = PlanBuilder.__new__(PlanBuilder)
    builder.goal_name = "Obsidian Light Pants"
    builder._summarise(plan, None)
    return plan


def _open(step: str, get: str, copper: int | None = None) -> Line:
    return Line(state="READY", kind="buy", step=step, need=1, have=0, get=get, get_copper=copper, source="vendor_buy")


#: His four, as the plan said them on 7 October.
POUCH = ("Pouch of Stardust", "1 now: 250 Pinch of Stardust")
AMNYTAS = ("Gift of Amnytas", "44 lanterns to light · 11 of 55 are lit")
SKYWATCH = ("Gift of Skywatch Archipelago", "47 lanterns to light · 10 of 57 are lit")
REAGENT = ("Hydrocatalytic Reagent", "313 now: 15,650 Research Note")


def _notes_about_gold(plan: Plan) -> list[str]:
    return [n for n in plan.notes if "'left to spend'" in n]


class TheNoteTests(unittest.TestCase):
    def test_his_pants_four_paid_in_other_currencies_and_nothing_priced(self) -> None:
        plan = _summarised(*(_open(*step) for step in (POUCH, AMNYTAS, SKYWATCH, REAGENT)))
        self.assertIsNone(plan.summary.left_to_spend)
        self.assertEqual(["4 steps are paid in something other than gold, so 'left to spend' has no gold figure"],
                         _notes_about_gold(plan))

    def test_one_step_nothing_prices_beside_gold_steps(self) -> None:
        plan = _summarised(_open("Glob of Ectoplasm", "25s", 2_500), _open("Mystic Coin", "1g 40s", 14_000),
                           _open("Philosopher's Stone", "not priced: no price on record for Philosopher's Stone"))
        self.assertEqual(16_500, plan.summary.left_to_spend)
        self.assertEqual(["1 step could not be priced, so 'left to spend' counts gold only and is what the priced "
                          "ones come to"], _notes_about_gold(plan))

    def test_both_kinds_beside_gold_steps(self) -> None:
        plan = _summarised(_open("Glob of Ectoplasm", "25s", 2_500), _open(*POUCH), _open(*REAGENT),
                           _open("Gift of Battle", "not priced: it is earned, not bought"))
        self.assertEqual(["2 steps are paid in something other than gold and 1 step could not be priced, so 'left "
                          "to spend' counts gold only and is what the priced ones come to"], _notes_about_gold(plan))

    def test_one_paid_in_another_currency_and_nothing_priced(self) -> None:
        plan = _summarised(_open(*POUCH))
        self.assertEqual(["1 step is paid in something other than gold, so 'left to spend' has no gold figure"],
                         _notes_about_gold(plan))

    def test_only_steps_nothing_prices_and_nothing_priced(self) -> None:
        plan = _summarised(_open("Gift of Battle", "not priced: it is earned, not bought"),
                           _open("Mystic Coin", "not priced: no price on record for Mystic Coin"))
        self.assertEqual(["2 steps could not be priced, so 'left to spend' has no gold figure"],
                         _notes_about_gold(plan))

    def test_no_such_step_no_note(self) -> None:
        for paid in ((_open("Glob of Ectoplasm", "25s", 2_500),), (_open("Gift of Research", "nothing"),),
                     (_open("Gift of Research", "nothing"), _open("Mystic Coin", "1g 40s", 14_000))):
            plan = _summarised(*paid)
            self.assertEqual([], _notes_about_gold(plan), [line.step for line in paid])

    def test_the_counts_add_up_to_the_boxes(self) -> None:
        plan = _summarised(_open(*POUCH), _open(*AMNYTAS), _open("Gift of Battle", "not priced: it is earned, not bought"))
        self.assertEqual(3, plan.summary.left_to_spend_unknown)
        self.assertEqual(["2 steps are paid in something other than gold and 1 step could not be priced, so 'left "
                          "to spend' has no gold figure"], _notes_about_gold(plan))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
