"""The printed plan gives the reason beside every "not priced" (block 53, section 1(c); question 396 of 8 Oct, the
block-52 report's Finding 3).

Since block 52 `python -m compass projects plan "<name>"` prints "not priced" in the money cell where the screen's
cell says it - for the goal and for "crafting at rating 400" - with no reason anywhere in the print, while the screen
carries the whole sentence on hover and the phone says it whole.  Now, under the table after the plan's notes, one
line per step whose money cell says "not priced": "<step>: <the whole sentence>", in the table's order; nothing when
no cell says it - each with the notes' own bullet, "* ", so it reads as a sentence under the table and never as a
row of it.
"""

from __future__ import annotations

import unittest

from compass.screens.projects import NOT_PRICED_CELL, _money_cell, not_priced_reasons, print_plan

from tests.test_the_printed_plans_money_column_is_whole import HIS, _plan


class TheReasonLinesTests(unittest.TestCase):
    def test_his_pants_the_goals_reason_under_the_table(self) -> None:
        plan = _plan(*((step, get, None) for step, get in HIS))
        goal = next(line for line in plan.lines if line.step == "Obsidian Light Pants")
        self.assertEqual(NOT_PRICED_CELL, _money_cell(goal)[0])
        text = print_plan(plan).splitlines()
        said = "* Obsidian Light Pants: not priced: nothing on this plan has a gold figure"
        self.assertIn(said, text)
        # After the notes, before the gates sentence.
        reason = text.index(said)
        notes = [text.index(f"* {note}") for note in plan.notes]
        self.assertTrue(notes and max(notes) < reason, text)
        self.assertLess(reason, len(text) - 1, "the gates sentence still last")

    def test_a_plan_with_no_notes_still_draws_its_reason_after_a_blank_line(self) -> None:
        plan = _plan(("Glob of Ectoplasm", "25s", 2_500))
        goal = next(line for line in plan.lines if line.step == "Glob of Ectoplasm")
        goal.get = "not priced: no price on record for Glob of Ectoplasm"
        plan.notes = []
        text = print_plan(plan).splitlines()
        reason = text.index("* Glob of Ectoplasm: not priced: no price on record for Glob of Ectoplasm")
        self.assertEqual("", text[reason - 1])

    def test_one_line_per_such_step_in_the_tables_order(self) -> None:
        plan = _plan(("Pouch of Stardust", "not priced: nothing on record prices it", None),
                     ("Glob of Ectoplasm", "25s", 2_500),
                     ("crafting at rating 400", "not priced: nothing on record prices it", None))
        lines = not_priced_reasons(plan)
        cells = [line.step for line in plan.lines if _money_cell(line)[0] == NOT_PRICED_CELL]
        self.assertEqual(cells, [line.split(": ", 1)[0] for line in lines])
        self.assertIn("Pouch of Stardust: not priced: nothing on record prices it", lines)
        self.assertIn("crafting at rating 400: not priced: nothing on record prices it", lines)
        self.assertLess(lines.index("Pouch of Stardust: not priced: nothing on record prices it"),
                        lines.index("crafting at rating 400: not priced: nothing on record prices it"))

    def test_a_priced_plan_has_no_such_line(self) -> None:
        plan = _plan(("Glob of Ectoplasm", "25s", 2_500), ("Mystic Coin", "1g 2s", 10_200))
        self.assertEqual([], not_priced_reasons(plan))
        self.assertNotIn(": not priced", print_plan(plan))

    def test_every_not_priced_cell_has_its_line(self) -> None:
        plan = _plan(*((step, get, None) for step, get in HIS),
                     ("crafting at rating 400", "not priced: nothing on record prices it", None))
        printed = print_plan(plan)
        for line in plan.lines:
            if _money_cell(line)[0] == NOT_PRICED_CELL:
                self.assertIn(f"* {line.step}: {line.get.strip()}", printed)


if __name__ == "__main__":
    unittest.main()
