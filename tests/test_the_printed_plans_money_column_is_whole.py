"""The printed plan's money column is whole (block 52, section 5; questions 384 and 385 of 7 Oct, the block-51 report's
Finding 5 and its check's Finding 6).

`python -m compass projects plan "<name>"` - "exactly as the screen shows it", its help says - capped the money column
at 20 characters: every money cell was cut ("1 now: 250 Pinch of", "43 lanterns to light", "313 now: 15,650 Rese") and
the goal's to "not priced: nothing".  Now the printed plan prints "not priced" where the screen's cell says it (the
whole sentence in the note under the table and the "Left to spend" line), and the money column is as wide as its
longest cell; the other columns are as before.
"""

from __future__ import annotations

import unittest

from compass.projects.model import Project
from compass.projects.plan import COLUMNS, Line, Plan, PlanBuilder
from compass.screens.projects import print_plan

GOAL = "not priced: nothing on this plan has a gold figure"
HIS = [("Pouch of Stardust", "1 now: 250 Pinch of Stardust"),
       ("Gift of Amnytas", "43 lanterns to light · 12 of 55 are lit"),
       ("Gift of Skywatch Archipelago", "47 lanterns to light · 10 of 57 are lit"),
       ("Hydrocatalytic Reagent", "313 now: 15,650 Research Note")]


def _plan(*paid: tuple[str, str, int | None], how: str = "") -> Plan:
    """The goal, made of a gift made of ``paid`` (step, get, copper): summarised as the plan is."""
    goal = Line(state="WAITING", kind="craft", step="Obsidian Light Pants", need=1, have=0, get="uses what you hold",
                get_copper=0, needs=["Gift of Expertise"], source="craft")
    gift = Line(state="READY", kind="forge", step="Gift of Expertise", need=1, have=0, get="uses what you hold",
                get_copper=0, needs=[step for step, _, _ in paid], source="forge", how=how)
    lines = [Line(state="READY", kind="buy", step=step, need=1, have=0, get=get, get_copper=copper,
                  source="vendor_buy") for step, get, copper in paid]
    plan = Plan(project=Project(name="Obsidian Light Pants", item_id=101501), lines=[goal, gift, *lines])
    builder = PlanBuilder.__new__(PlanBuilder)
    builder.goal_name = "Obsidian Light Pants"
    builder._summarise(plan, None)
    return plan


def _rows(text: str) -> dict[str, str]:
    """Each printed table row, by its step."""
    lines = text.splitlines()
    head = next(i for i, l in enumerate(lines) if l.startswith("state"))
    rows = {}
    for line in lines[head + 2:]:
        if not line.strip():
            break
        for step in ("Obsidian Light Pants", "Gift of Expertise", *(s for s, _ in HIS), "Mystic Clover", "Glob of"):
            if step in line:
                rows.setdefault(step, line)
    return rows


class HisPlanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.plan = _plan(*((step, get, None) for step, get in HIS))
        self.text = print_plan(self.plan)

    def test_every_money_cell_is_whole(self) -> None:
        rows = _rows(self.text)
        for step, get in HIS:
            self.assertIn(get, rows[step], step)

    def test_the_goals_cell_says_not_priced_as_the_screen_does(self) -> None:
        self.assertEqual(GOAL, self.plan.lines[0].get, "the plan's own line keeps the whole sentence")
        row = _rows(self.text)["Obsidian Light Pants"]
        self.assertIn("  not priced  ", row)
        self.assertNotIn("not priced: nothing", row)

    def test_the_whole_sentence_is_under_the_table_and_in_the_box_line(self) -> None:
        self.assertIn(f"  Left to spend   {GOAL}", self.text)
        self.assertIn("* 4 steps are paid in something other than gold, so 'left to spend' has no gold figure",
                      self.text)

    def test_the_money_column_is_as_wide_as_its_longest_cell(self) -> None:
        lines = self.text.splitlines()
        head = next(i for i, l in enumerate(lines) if l.startswith("state"))
        widths = [len(dashes) for dashes in lines[head + 1].split("  ")]
        at = [c.key for c in COLUMNS].index("get")
        self.assertEqual(len("43 lanterns to light · 12 of 55 are lit"), widths[at])


class TheOtherColumnsTests(unittest.TestCase):
    def test_the_how_column_is_still_cut_at_62(self) -> None:
        how = "Octavio Mesa, Tailor 500, any crafting station: 1 Arcanum of Amnytas + 1 Gift of Expertise and more"
        text = print_plan(_plan(("Pouch of Stardust", "1 now: 250 Pinch of Stardust", None), how=how))
        lines = text.splitlines()
        head = next(i for i, l in enumerate(lines) if l.startswith("state"))
        widths = [len(dashes) for dashes in lines[head + 1].split("  ")]
        self.assertEqual(62, widths[[c.key for c in COLUMNS].index("how")])
        self.assertIn(how[:62], text)
        self.assertNotIn(how, text)


class APricedPlanTests(unittest.TestCase):
    def test_gold_cells_print_whole_and_nothing_says_not_priced(self) -> None:
        plan = _plan(("Mystic Clover", "5,841g 20s 53c", 58_412_053), ("Glob of Ectoplasm", "25s", 2_500))
        text = print_plan(plan)
        rows = _rows(text)
        self.assertIn("5,841g 20s 53c", rows["Mystic Clover"])
        self.assertIn("5,841g 45s 53c", rows["Obsidian Light Pants"], "the goal's figure: the sum it pays")
        self.assertNotIn("not priced", text)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
