"""The spots' reader takes "Drops item" (block 58, section 6; his 433; the block-57 check's Finding 7).

Legendary Wyvern Matriarch's wiki page names two drops ("Drops item" facts: Noxious Seed Pouch and Tasty Wyvern Wing)
which ``wiki_spots.gives_of`` did not take - it read a spot page's "Gathered item" and "Contains item" only - so block
57's table said "its wiki page names nothing it gives".  Now it takes "Drops item" beside them; the spot's verdict (his
own tick) stays: both drops come from many other places.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from compass.projects.requirements import Fact, RequirementData
from compass.sources import wiki_spots

PULLED = "2026-10-20T22:00:00+00:00"
MATRIARCH = "Legendary Wyvern Matriarch"


def fact(item: str, prop: str, source: str) -> Fact:
    return Fact(page=item, property=prop, value=source, group="acquisition", pulled_at=PULLED, source_page=source)


FACTS = RequirementData([fact("Noxious Seed Pouch", "Drops item", MATRIARCH),
                         fact("Tasty Wyvern Wing", "Drops item", MATRIARCH),
                         fact("Tasty Wyvern Wing", "Drops item", "Wyvern"),
                         fact("Garden Potato Eye", "Gathered item", "Potato (node)#gather1"),
                         fact("Cotton Scrap", "Contains item", "Large Chest of Vigilance"),
                         fact("Glob of Ectoplasm", "Sells item", MATRIARCH)])
ITEMS = {79899: SimpleNamespace(name="Noxious Seed Pouch"), 70040: SimpleNamespace(name="Tasty Wyvern Wing"),
         91838: SimpleNamespace(name="Garden Potato Eye")}


class TheReader(unittest.TestCase):
    def test_a_creatures_page_gives_its_drops(self) -> None:
        self.assertEqual([{"item": "Noxious Seed Pouch", "item_id": 79899, "how": "dropped"},
                          {"item": "Tasty Wyvern Wing", "item_id": 70040, "how": "dropped"}],
                         wiki_spots.gives_of(MATRIARCH, FACTS, ITEMS))

    def test_gathered_and_contained_as_before(self) -> None:
        self.assertEqual([{"item": "Garden Potato Eye", "item_id": 91838, "how": "gathered"}],
                         wiki_spots.gives_of("Potato (node)", FACTS, ITEMS))
        self.assertEqual([{"item": "Cotton Scrap", "item_id": None, "how": "contained"}],
                         wiki_spots.gives_of("Large Chest of Vigilance", FACTS, ITEMS))

    def test_only_the_three_giving_facts(self) -> None:
        self.assertEqual({"Gathered item": "gathered", "Contains item": "contained", "Drops item": "dropped"},
                         wiki_spots.GIVING_FACTS)
        self.assertNotIn("Glob of Ectoplasm", [g["item"] for g in wiki_spots.gives_of(MATRIARCH, FACTS, ITEMS)],
                         "a vendor's Sells item is not what a spot gives")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
