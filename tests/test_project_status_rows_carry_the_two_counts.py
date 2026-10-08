"""project_status's rows carry the note's two counts (block 53, section 1(b); question 395 of 8 Oct, the block-52
report's Finding 2).

Its rows carried "not_priced_steps": 3 for Obsidian Light Pants (three steps paid in Pinch of Stardust, lanterns and
Research Note) and 2 for a made plan with one step paid in Spirit Shard and one nothing prices - both kinds in one
number, where the note under the table, the box's grey line and the two other phone answers say them apart since block
52.  Now the rows carry "steps_paid_in_other_currency" and "steps_not_priced" (Summary.unpriced_words' own numbers),
"not_priced_steps" goes (nothing reads it), and the spoken line is unchanged.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.mcp.tools import Questions
from compass.projects.plan import Summary

from tests.test_questions_answers import FakeWorld

ROOT = Path(__file__).resolve().parent.parent


def _status(plans: dict) -> dict:
    graph = SimpleNamespace(reference=SimpleNamespace(items={}, currencies={}), account=None)
    built = {"plans": plans, "store": None, "reservations": None, "overlaps": []}
    state = SimpleNamespace(snapshot=lambda: (graph, None), stage="ready", plans_ready=lambda: built,
                            prices_behind_the_plans=lambda g, p: "", account_read=lambda now: {"age": "3 min ago"})
    questions = Questions(FakeWorld(state))
    tabs = [{"name": name, "priority": "Medium", "done": False, "done_at": ""} for name in plans]
    questions._projects_view = lambda built, open_name="": SimpleNamespace(tabs=tabs, folded=[])
    return questions.project_status()


def _plan(steps_done: int, steps_total: int, other: int, none: int, gold: int | None) -> SimpleNamespace:
    return SimpleNamespace(summary=Summary(steps_done=steps_done, steps_total=steps_total, left_to_spend=gold,
                                           left_to_spend_unknown=other + none, left_to_spend_other=other,
                                           left_to_spend_not_priced=none))


class TheRowsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.said = _status({"Obsidian Light Pants": _plan(22, 33, 3, 0, None),
                             "Mystic Clover": _plan(2, 6, 1, 1, 59_082_873)})
        self.rows = {row["project"]: row for row in self.said["rows"] if row.get("section") == "project"}

    def test_his_pants_three_paid_otherwise_none_unpriced(self) -> None:
        row = self.rows["Obsidian Light Pants"]
        self.assertEqual((3, 0), (row["steps_paid_in_other_currency"], row["steps_not_priced"]))

    def test_the_made_clover_one_of_each(self) -> None:
        row = self.rows["Mystic Clover"]
        self.assertEqual((1, 1), (row["steps_paid_in_other_currency"], row["steps_not_priced"]))

    def test_the_one_number_of_both_kinds_is_gone(self) -> None:
        for row in self.rows.values():
            self.assertNotIn("not_priced_steps", row)

    def test_the_spoken_line_unchanged(self) -> None:
        self.assertIn("Obsidian Light Pants, Medium: 22 of 33 steps, the cost not priced, time left", self.said["spoken"])
        self.assertIn("Mystic Clover, Medium: 2 of 6 steps, about 5,908 gold left to spend, time left",
                      self.said["spoken"])

    def test_nothing_in_the_code_reads_the_old_key(self) -> None:
        found = [str(path) for path in (ROOT / "compass").rglob("*") if path.suffix in (".py", ".js", ".json", ".html")
                 and "not_priced_steps" in path.read_text(encoding="utf-8", errors="replace")]
        self.assertEqual([], found)


if __name__ == "__main__":
    unittest.main()
