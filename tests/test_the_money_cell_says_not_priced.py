"""The plan table's money cell says "not priced" and its hover says why (block 51, section 1; question 370 of 7 Oct).

Since block 50 the goal line of his Obsidian Light Pants says the box's own sentence, "not priced: nothing on this plan
has a gold figure", and in the table's narrow money column it wrapped on three lines (the block-50 check's two
stills).  Now every line whose get begins "not priced" shows "not priced" in the money cell, and the whole sentence,
its reason with it, is the cell's hover.  The plan's own lines keep the whole sentence (the golden question reads that
every unpriced cell says why), the "Left to spend" box keeps it too, and a line priced in gold is unchanged.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from compass.projects.model import Project
from compass.projects.plan import Line, Plan, PlanBuilder
from compass.screens.projects import NOT_PRICED_CELL, _line_row, _summary_boxes

NOT_PRICED = "not priced: nothing on this plan has a gold figure"


def _line(get: str, copper: int | None = None, hover: str = "", step: str = "Obsidian Light Pants") -> Line:
    return Line(state="WAITING", kind="craft", step=step, need=1, have=0, get=get, get_copper=copper,
                get_hover=hover, source="craft")


class TheMoneyCellTests(unittest.TestCase):
    def test_the_goal_line_says_not_priced_and_its_hover_the_whole_sentence(self) -> None:
        row = _line_row(_line(NOT_PRICED))
        self.assertEqual("not priced", NOT_PRICED_CELL)
        self.assertEqual((NOT_PRICED_CELL, NOT_PRICED), (row["get"], row["get_hover"]))

    def test_every_line_nothing_prices_does_the_same(self) -> None:
        for said in ("not priced: it is earned, not bought", "not priced: no price on record for Mystic Coin",
                     "not priced: it is no longer in the game"):
            row = _line_row(_line(said, step="Mystic Coin"))
            self.assertEqual((NOT_PRICED_CELL, said), (row["get"], row["get_hover"]), said)

    def test_a_waiting_lines_hover_already_holding_the_sentence_is_kept(self) -> None:
        hover = f"waits on Gift of Stormy Skies; {NOT_PRICED}"
        row = _line_row(_line(NOT_PRICED, hover=hover))
        self.assertEqual((NOT_PRICED_CELL, hover), (row["get"], row["get_hover"]))

    def test_a_hover_that_is_only_the_reason_gives_way_to_the_sentence(self) -> None:
        reason = "beyond the 200 units the trading post's record shows"
        row = _line_row(_line(f"not priced: {reason}", hover=reason, step="Glob of Ectoplasm"))
        self.assertEqual((NOT_PRICED_CELL, f"not priced: {reason}"), (row["get"], row["get_hover"]))

    def test_a_hover_saying_something_else_is_put_in_front_of_the_sentence(self) -> None:
        row = _line_row(_line(NOT_PRICED, hover="waits on The Mechanism"))
        self.assertEqual(f"waits on The Mechanism; {NOT_PRICED}", row["get_hover"])

    def test_a_line_priced_in_gold_is_unchanged(self) -> None:
        row = _line_row(_line("5,841g 20s 53c", copper=58_412_053, step="Mystic Clover"))
        self.assertEqual(("5,841g 20s 53c", ""), (row["get"], row["get_hover"]))
        hover = "waits on The Mechanism; its own price 80c"
        row = _line_row(_line("80c", copper=80, hover=hover, step="Astralaria Vol. 4"))
        self.assertEqual(("80c", hover), (row["get"], row["get_hover"]))

    def test_a_line_priced_in_another_currency_or_held_is_unchanged(self) -> None:
        for said in ("313 now: 15,650 Research Note", "44 lanterns to light · 11 of 55 are lit", "uses what you hold",
                     "nothing"):
            row = _line_row(_line(said, step="Hydrocatalytic Reagent"))
            self.assertEqual((said, ""), (row["get"], row["get_hover"]), said)

    def test_the_plans_own_line_keeps_the_whole_sentence(self) -> None:
        line = _line(NOT_PRICED)
        _line_row(line)
        self.assertEqual(NOT_PRICED, line.get, "the plan's line is not rewritten; only the table's cell")


class ThePhoneKeepsTheWholeSentenceTests(unittest.TestCase):
    """The phone's plan answers read the screen's rows and have no hover: they say the plan's whole words."""

    def test_the_rows_carry_the_plans_own_words(self) -> None:
        self.assertEqual(NOT_PRICED, _line_row(_line(NOT_PRICED))["get_whole"])
        self.assertEqual("80c", _line_row(_line("80c", copper=80, step="Astralaria Vol. 4"))["get_whole"])

    def test_the_plan_answer_says_the_whole_sentence(self) -> None:
        from compass.mcp.tools import _plan_row

        self.assertEqual(NOT_PRICED, _plan_row(_line_row(_line(NOT_PRICED)))["to_get_the_rest"])
        self.assertEqual("5,841g 20s 53c", _plan_row(_line_row(_line("5,841g 20s 53c", copper=58_412_053,
                                                                     step="Mystic Clover")))["to_get_the_rest"])

    def test_the_unlock_answer_says_the_whole_sentence(self) -> None:
        from types import SimpleNamespace

        from compass.mcp.unlocks import Unlocks

        goal = _line(NOT_PRICED)
        plan = Plan(project=Project(name="Obsidian Light Pants", item_id=101501), lines=[goal])
        view = SimpleNamespace(lines=[_line_row(goal)])
        questions = SimpleNamespace(_not_loaded=lambda: None, _account_age=lambda now: "",
                                    plan_of=lambda thing: {"answer": None, "name": "Obsidian Light Pants",
                                                           "plan": plan, "view": view, "prices": ""})
        said = Unlocks(questions, look=None, stories=None).planned("Obsidian Light Pants")
        [row] = [r for r in said["rows"] if r.get("section") == "step"]
        self.assertEqual(NOT_PRICED, row["to_get_the_rest"])


class TheLeftToSpendBoxTests(unittest.TestCase):
    def test_the_box_keeps_the_whole_sentence(self) -> None:
        goal = Line(state="WAITING", kind="craft", step="Obsidian Light Pants", need=1, have=0,
                    get="uses what you hold", get_copper=0, needs=["Pouch of Stardust"], source="craft")
        pouch = Line(state="WAITING", kind="buy", step="Pouch of Stardust", need=1, have=0,
                     get="1 now: 250 Pinch of Stardust", get_copper=None, source="open-road")
        plan = Plan(project=Project(name="Obsidian Light Pants", item_id=101501), lines=[goal, pouch])
        builder = PlanBuilder.__new__(PlanBuilder)
        builder.goal_name = "Obsidian Light Pants"
        builder._summarise(plan, None)
        box = next(b for b in _summary_boxes(plan) if b["key"] == "spend")
        self.assertEqual(NOT_PRICED, box["value"])
        self.assertEqual((NOT_PRICED_CELL, NOT_PRICED), (_line_row(goal)["get"], _line_row(goal)["get_hover"]))


class ThePageTests(unittest.TestCase):
    def test_the_page_puts_the_hover_on_the_money_cell(self) -> None:
        page = (Path(__file__).resolve().parents[1] / "compass" / "web" / "projects.js").read_text(encoding="utf-8")
        self.assertIn("cell.textContent = line.get;", page)
        self.assertIn("if (line.get_hover) cell.title = line.get_hover;", page)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
