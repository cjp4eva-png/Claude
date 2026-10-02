"""Block 43, section 1(d) (his 243; the block-42 check's Finding 4): a name that means several things.

"Mystic" on the scratch door answered "30 items match Mystic. The first are Mystic Coin (Rare Trophy), Mystic Core (Fine
Trophy) and Mystic Mote (Rare CraftingMaterial). Ask again with the full name." with 10 choices, "rows 1 to 10 of 10",
where 121 items carry the word: the search stopped at 30 (compass/mcp/tools.py `search(graph, text, limit=30)`) and
the choices at 10 (`pick[:10]`); its twin, the goal finder, at 50 and 10.  Every match is counted and listed now, the
rows through the shared page (compass/mcp/paging.py), which says "Rows N to M of T" when a page leaves rows out.
"""

from __future__ import annotations

import unittest

from compass.mcp import words

from tests.compass_support import temp_root
from tests.test_phone_1_lookups import a_look, item

MADE = 121


class EveryMatchIsCountedAndListedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.look = a_look(temp_root())
        state = self.look.world.state
        for n in range(MADE):
            state.graph.reference.items[700_000 + n] = item(700_000 + n, f"Mystic Made Thing {n:03d}")
        state.achievements = lambda: {9001: {"name": "Mystic Made Achievement", "type": "Default"}}
        state.skin_names = lambda: {"Mystic Made Skin": 5001}
        self.questions = self.look.questions
        self.tools = {t.name: t for t in self.questions.tools()}

    def test_every_item_that_matches_is_counted_and_listed(self) -> None:
        said = self.tools["do_i_hold"].handler({"item": "Mystic"})
        self.assertTrue(said["spoken"].startswith(f"{MADE} items match Mystic. The first are Mystic Made Thing 000 "),
                        said["spoken"])
        self.assertIn("Ask again with the full name", said["spoken"])
        self.assertEqual(MADE, said["choices"])
        self.assertEqual({"from": 1, "to": MADE, "of": MADE}, said["rows_shown"])
        self.assertEqual({700_000 + n for n in range(MADE)}, {r["item_id"] for r in said["rows"]})
        self.assertEqual([], words.problems(said["spoken"]))

    def test_a_page_smaller_than_the_matches_says_how_to_ask_for_the_rest(self) -> None:
        first = self.tools["about_item"].handler({"item": "Mystic", "rows": 50})
        self.assertEqual({"from": 1, "to": 50, "of": MADE}, first["rows_shown"])
        self.assertIn(f"Rows 1 to 50 of {MADE}; ask again with start=51 for the next.", first["spoken"])
        last = self.tools["about_item"].handler({"item": "Mystic", "start": 101, "rows": 50})
        self.assertEqual({"from": 101, "to": MADE, "of": MADE}, last["rows_shown"])
        seen = {r["item_id"] for r in first["rows"]} | {r["item_id"] for r in last["rows"]}
        middle = self.tools["about_item"].handler({"item": "Mystic", "start": 51, "rows": 50})
        seen |= {r["item_id"] for r in middle["rows"]}
        self.assertEqual(MADE, len(seen), "every match on one page or another, none twice")

    def test_the_goal_finder_counts_every_thing_too(self) -> None:
        _, said = self.questions._goal_named("Mystic")
        everything = MADE + 2                                  # the items, the achievement, the skin
        self.assertTrue(said["spoken"].startswith(f"{everything} things match Mystic. The first are "), said["spoken"])
        self.assertEqual(everything, said["choices"])
        self.assertEqual(everything, len(said["rows"]))

    def test_one_exact_name_is_still_the_one_item(self) -> None:
        found, problem = self.questions._find_item("Mystic Made Thing 007")
        self.assertIsNone(problem)
        self.assertEqual(700_007, found.id)


if __name__ == "__main__":
    unittest.main()
