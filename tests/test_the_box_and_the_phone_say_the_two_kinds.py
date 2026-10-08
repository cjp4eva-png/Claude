"""The "Left to spend" box's grey line and the phone's plan answers say the note's two counts (block 52, section 2;
question 381 of 7 Oct, the block-51 report's Finding 2).

Block 51 made the note under the table count the steps "left to spend" has no gold figure for in two kinds - "4 steps
are paid in something other than gold" and/or "N steps could not be priced".  Beside it the box's grey line still
said "4 steps could not be priced", the phone's next steps / plan answer "the cost not priced, with 4 steps not
priced" and its unlock answer "the cost not priced, 4 steps not priced" - for steps paid in Pinch of Stardust, lanterns
lit and Research Note.  Now all three say the note's counts in the note's words.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from compass.mcp.tools import Questions
from compass.mcp.unlocks import Unlocks
from compass.projects.plan import Plan, Summary
from compass.screens.projects import _line_row, _summary_boxes

from tests.test_the_note_says_what_is_not_in_the_gold_figure import AMNYTAS, POUCH, REAGENT, SKYWATCH, _open, \
    _summarised

FOUR = "4 steps are paid in something other than gold"
BOTH = "1 step is paid in something other than gold and 1 step could not be priced"


def _his_pants() -> Plan:
    return _summarised(*(_open(*step) for step in (POUCH, AMNYTAS, SKYWATCH, REAGENT)))


def _both_kinds() -> Plan:
    """Gold steps, one step paid in Pinch of Stardust and one nothing prices."""
    return _summarised(_open("Glob of Ectoplasm", "25s", 2_500), _open(*POUCH),
                       _open("Gift of Battle", "not priced: it is earned, not bought"))


def _spend_sub(plan: Plan) -> str:
    return next(b for b in _summary_boxes(plan) if b["key"] == "spend")["sub"]


def _plan_answer(plan: Plan) -> str:
    view = SimpleNamespace(lines=[_line_row(line) for line in plan.lines])
    asked = SimpleNamespace(_account_age=lambda now: "3 min ago")
    return Questions._plan_answer(asked, plan.project.name, plan, view, 10, prices="")["spoken"]


def _unlock_answer(plan: Plan) -> str:
    view = SimpleNamespace(lines=[_line_row(line) for line in plan.lines])
    questions = SimpleNamespace(_not_loaded=lambda: None, _account_age=lambda now: "",
                                plan_of=lambda thing: {"answer": None, "name": plan.project.name, "plan": plan,
                                                       "view": view, "prices": ""})
    return Unlocks(questions, look=None, stories=None).planned(plan.project.name)["spoken"]


class TheWordsTests(unittest.TestCase):
    def test_the_counts_in_the_notes_words(self) -> None:
        self.assertEqual(FOUR, Summary(left_to_spend_unknown=4, left_to_spend_other=4).unpriced_words())
        self.assertEqual(BOTH, Summary(left_to_spend_unknown=2, left_to_spend_other=1,
                                       left_to_spend_not_priced=1).unpriced_words())
        self.assertEqual("2 steps could not be priced",
                         Summary(left_to_spend_unknown=2, left_to_spend_not_priced=2).unpriced_words())
        self.assertEqual("", Summary().unpriced_words())

    def test_the_plan_counts_the_two_kinds_apart(self) -> None:
        summary = _both_kinds().summary
        self.assertEqual((2, 1, 1), (summary.left_to_spend_unknown, summary.left_to_spend_other,
                                     summary.left_to_spend_not_priced))

    def test_the_note_begins_with_the_same_words(self) -> None:
        self.assertEqual([f"{FOUR}, so 'left to spend' has no gold figure"],
                         [n for n in _his_pants().notes if "'left to spend'" in n])
        self.assertEqual([f"{BOTH}, so 'left to spend' counts gold only and is what the priced ones come to"],
                         [n for n in _both_kinds().notes if "'left to spend'" in n])


class TheBoxTests(unittest.TestCase):
    def test_his_pants_the_grey_line(self) -> None:
        sub = _spend_sub(_his_pants())
        self.assertTrue(sub.startswith(f"cheapest routes, after what you hold; {FOUR} · "), sub)
        self.assertNotIn("could not be priced", sub)

    def test_both_kinds_the_grey_line(self) -> None:
        self.assertTrue(_spend_sub(_both_kinds()).startswith(f"cheapest routes, after what you hold; {BOTH} · "))

    def test_no_such_step_nothing_more(self) -> None:
        sub = _spend_sub(_summarised(_open("Glob of Ectoplasm", "25s", 2_500)))
        self.assertTrue(sub.startswith("cheapest routes, after what you hold · "), sub)


class ThePhoneTests(unittest.TestCase):
    def test_his_pants_the_plan_answer(self) -> None:
        said = _plan_answer(_his_pants())
        self.assertIn(f"Obsidian Light Pants: 0 of 6 steps done, the cost not priced; {FOUR}.", said)
        self.assertNotIn("not priced, with", said)

    def test_his_pants_the_unlock_answer(self) -> None:
        said = _unlock_answer(_his_pants())
        self.assertIn(f"Obsidian Light Pants has 6 steps left of 6, the cost not priced; {FOUR}.", said)
        self.assertNotIn("steps not priced", said)

    def test_both_kinds_both_answers(self) -> None:
        plan = _both_kinds()
        self.assertIn(f"Obsidian Light Pants: 0 of 5 steps done, about 25 silver left to spend; {BOTH}.",
                      _plan_answer(plan))
        self.assertIn(f"Obsidian Light Pants has 5 steps left of 5, about 25 silver left to buy; {BOTH}.",
                      _unlock_answer(plan))

    def test_no_such_step_nothing_more(self) -> None:
        plan = _summarised(_open("Glob of Ectoplasm", "25s", 2_500))
        self.assertIn("Obsidian Light Pants: 0 of 3 steps done, about 25 silver left to spend.", _plan_answer(plan))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
