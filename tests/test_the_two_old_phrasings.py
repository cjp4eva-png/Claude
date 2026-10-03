"""Block 44, section 1(g) (the block-43 check's Finding 8): two old phrasings of the phone's answers.

find "Mystic" said "They are an achievement, a finisher and an item and 5 more kinds" - two "and"s; a trades
summary said "you bought 45 of 1 different item".  Now: "They are an achievement, a finisher, an item and 5 more
kinds" (one list, one "and") and "you bought 45 of one item".
"""

from __future__ import annotations

import unittest

from compass.mcp import words
from compass.mcp.lookups import _items_words

from tests.compass_support import temp_root
from tests.test_phone_1_lookups import a_look, item


class TheKindsAreOneListTests(unittest.TestCase):
    def test_eight_kinds_are_three_and_five_more(self) -> None:
        kinds = ["an achievement", "a finisher", "an item", "a mini", "a mount skin", "a novelty", "a skin", "a title"]
        self.assertEqual("an achievement, a finisher, an item and 5 more kinds",
                         words.listed(kinds, most=3, more="more kinds"))

    def test_the_find_answer_says_it_so(self) -> None:
        look = a_look(temp_root())
        reference = look.world.state.graph.reference
        reference.items[800_001] = item(800_001, "Mystic Made Item")
        reference.currencies[901] = "Mystic Made Currency"
        tools = {t.name: t for t in look.questions.tools()}
        said = tools["find"].handler({"name": "Mystic Made"})
        self.assertIn("They are a currency and an item", said["spoken"])
        self.assertNotIn(" and an item and ", said["spoken"])


class OneItemTests(unittest.TestCase):
    def test_one_item_and_several_different_items(self) -> None:
        self.assertEqual("one item", _items_words(1))
        self.assertEqual("3 different items", _items_words(3))
        self.assertEqual("1,234 different items", _items_words(1234))


if __name__ == "__main__":
    unittest.main()
