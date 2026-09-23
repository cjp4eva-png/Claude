"""Nevermore's four (block 14, section 4b; list item 60; block 11's report, findings 2 to 6).

(i)   A part is named by the one namer, the walk's - and among the wiki pages that
      carry its game id, by the one that says it is part of the collection: 76784
      is both "Feed Passion to Your Raven Chick" and the skill "Emergency Jade
      Shield (backfired)".
(ii)  The Blocked box names the cause that shuts the most rows, with its count and
      how many other causes there are - the same count the Command Center's strip
      makes.
(iii) A way whose source is the thing itself is no way - by the item's id, never
      its name: "Dragon's Stand: Commander's Choice Chest" is two items.
(iv)  ONE writer of a recipe's ingredients: the same thing in several slots is
      summed and says so.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


class OneNamerTests(unittest.TestCase):
    def _index(self):  # noqa: ANN202
        from compass.projects.requirements import Fact, RequirementData
        from compass.projects.walk import Index

        facts = [Fact(page="Feed Passion to Your Raven Chick", property="Is part of collection",
                      value="Nevermore IV: The Raven Spirit", group="collection", pulled_at=""),
                 Fact(page="Feed Passion to Your Raven Chick", property="Has game id", value="76784",
                      group="identity", pulled_at=""),
                 Fact(page="Emergency Jade Shield (backfired)", property="Has game id", value="76784",
                      group="identity", pulled_at=""),
                 Fact(page="Only One Page", property="Has game id", value="555", group="identity", pulled_at="")]
        graph = SimpleNamespace(reference=SimpleNamespace(items={}))
        wiki_ids = {"Feed Passion to Your Raven Chick": 76784, "Emergency Jade Shield (backfired)": 76784,
                    "Only One Page": 555}
        return graph, Index(graph, requirements=RequirementData(facts), wiki_ids=wiki_ids)

    def test_the_page_of_the_collection_wins_among_pages_sharing_an_id(self) -> None:
        _, index = self._index()
        self.assertEqual("Feed Passion to Your Raven Chick", index.page_for(76784, "Nevermore IV: The Raven Spirit"))
        self.assertEqual("", index.page_for(76784, "Some Other Collection"), "two pages and neither: no guess")
        self.assertEqual("Only One Page", index.page_for(555))

    def test_a_part_the_api_does_not_know_is_named_from_its_collection(self) -> None:
        from compass.projects import walk

        graph, index = self._index()
        original = walk.obtainable
        walk.obtainable = lambda graph, item_id, index=None: (False, "no road")
        try:
            step = walk._bit_step(graph, {"type": "Item", "id": 76784, "text": "Feed a passion fruit to your raven chick."},
                                  "a part of Nevermore IV", index, collection="Nevermore IV: The Raven Spirit")
        finally:
            walk.obtainable = original
        self.assertEqual("Feed Passion to Your Raven Chick", step.what)
        self.assertEqual("Feed a passion fruit to your raven chick.", step.note)

    def test_the_plans_next_part_is_named_by_the_same_namer(self) -> None:
        said = (ROOT / "compass" / "projects" / "plan.py").read_text(encoding="utf-8")
        body = said[said.index("    def _next_bit("):said.index("    def _name_what_it_counts(")]
        self.assertIn("_bit_step(", body)
        self.assertNotIn("reference.items.get", body, "a second namer is back")


class TheCauseThatShutsMostTests(unittest.TestCase):
    def _lines(self):  # noqa: ANN202
        from compass.projects.plan import Line

        root = Line(state="BLOCKED", kind="collect", step="Nevermore IV: The Raven Spirit", need=1, have=0,
                    unblock="not unlocked yet: nothing on record says what unlocks it · its part Nevermore Vol. 4: ...")
        parts = [Line(state="BLOCKED", kind="collect", step=f"part {n}", need=1, have=0,
                      how="Grandmaster Craftsman Hobbs; not unlocked yet: nothing on record says what unlocks it")
                 for n in range(5)]
        recipes = [Line(state="BLOCKED", kind="craft", step=f"head {n}", need=1, have=0,
                        unblock="the recipe is not unlocked on this account - it must be learned from its recipe sheet first")
                   for n in range(2)]
        # The first blocked row in the plan's order is a recipe row: the old box named it.
        return recipes[:1] + [root] + parts + recipes[1:]

    def test_the_box_names_the_most_frequent_cause_with_its_count(self) -> None:
        from compass.projects.plan import what_shuts

        shuts = what_shuts(self._lines())
        self.assertEqual("not unlocked yet: nothing on record says what unlocks it", shuts[0].cause)
        self.assertEqual(6, shuts[0].rows)
        self.assertEqual("5 behind Nevermore IV: The Raven Spirit (not unlocked yet: nothing on record says what "
                         "unlocks it)", shuts[0].words())
        self.assertEqual("2 steps (the recipe is not unlocked on this account - it must be learned from its "
                         "recipe sheet first): head 0 and 1 more", shuts[1].words())

    def test_the_strip_and_the_box_count_with_one_function(self) -> None:
        said = (ROOT / "compass" / "screens" / "command.py").read_text(encoding="utf-8")
        self.assertIn("what_shuts(plan.lines)", said)
        self.assertNotIn("def _root_cause", said)


class NoThingIsItsOwnSourceTests(unittest.TestCase):
    def test_by_id_a_way_opening_the_thing_itself_is_dropped_and_a_namesake_is_kept(self) -> None:
        from compass.everywhere import OPEN, Everywhere, Way

        look = Everywhere(reference_dir=Path("nowhere"))
        itself = Way(kind=OPEN, words="open X", source="gw2.app's page", place="X", source_id=104906)
        namesake = Way(kind=OPEN, words="open X (container)", source="gw2.app's page", place="X (container)",
                       source_id=104894)
        look._page_ways = lambda item_id: [itself, namesake]
        for name in ("_recipes_for", "_vendor_ways", "_achievement_ways"):
            setattr(look, name, lambda item_id: [])
        # The wiki ways take the item's id too since block 15, section 1d (a
        # same-named source says which is which).
        look._wiki_ways = lambda name, item_id=None: []
        for name in ("_place_ways", "_currency_ways"):
            setattr(look, name, lambda name: [])
        found = look.ways(item_id=104906, name="Dragon's Stand: Commander's Choice Chest")
        self.assertEqual(["open X (container)"], [w.words for w in found])

    def test_the_plans_own_road_asks_the_same_rule(self) -> None:
        said = (ROOT / "compass" / "projects" / "plan.py").read_text(encoding="utf-8")
        self.assertIn("comes_out_of_itself(", said)


class OneRecipeWriterTests(unittest.TestCase):
    def test_the_same_thing_in_several_slots_is_summed_and_says_so(self) -> None:
        from compass.graph.model import ingredients_words

        self.assertEqual("1 Pile of Crystalline Dust + 9 Gold Doubloon (3 in each of 3 slots)",
                         ingredients_words([("Pile of Crystalline Dust", 1), ("Gold Doubloon", 3),
                                            ("Gold Doubloon", 3), ("Gold Doubloon", 3)]))
        self.assertEqual("5 A (2 + 3 in 2 slots) + 1 B", ingredients_words([("A", 2), ("B", 1), ("A", 3)]))
        self.assertEqual("250 Fine Rift Essence + 1 Vision Crystal",
                         ingredients_words([("Fine Rift Essence", 250), ("Vision Crystal", 1)]))

    def test_every_writer_of_a_recipe_calls_it(self) -> None:
        for path in ("compass/projects/plan.py", "compass/server.py", "compass/everywhere.py"):
            said = (ROOT / path).read_text(encoding="utf-8")
            self.assertIn("ingredients_words(", said, path)
            self.assertIsNone(re.search(r'" \+ "\.join\(f"\{count:,\} \{name\}"', said), f"{path} joins slots itself")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
