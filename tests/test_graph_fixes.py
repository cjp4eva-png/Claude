"""The four wording and lookup fixes after the step-4 review closed."""

from __future__ import annotations

import unittest

from compass.account import AccountState
from compass.graph import Graph, ReferenceData, net_after_fees
from compass.graph.loaders import LookupError_

from tests.compass_support import temp_root
from tests.test_graph import ITEMS, RECIPES, build_world, write_jsonl
from tests.test_graph_account import character, write_account

TWIN_MATERIAL = {"id": 15, "name": "Lump of Mithrillium", "type": "CraftingMaterial", "rarity": "Ascended",
                 "level": 0, "vendor_value": 0, "flags": ["AccountBound"]}
TWIN_CONTAINER = {"id": 16, "name": "Lump of Mithrillium", "type": "Container", "rarity": "Ascended",
                  "level": 0, "vendor_value": 0, "flags": ["AccountBound"]}
LUMP_RECIPE = {"id": 108, "type": "RefinementEctoplasm", "output_item_id": 15, "output_item_count": 1,
               "time_to_craft_ms": 0, "disciplines": ["Armorsmith"], "min_rating": 450, "flags": ["AutoLearned"],
               "ingredients": [{"type": "Item", "id": 3, "count": 5}]}
# The same ingot route under two discipline sets (the real API lists many recipes this way).
INGOT_TWIN = {"id": 109, "type": "Refinement", "output_item_id": 4, "output_item_count": 1, "time_to_craft_ms": 1000,
              "disciplines": ["Weaponsmith", "Huntsman"], "min_rating": 100, "flags": ["AutoLearned"],
              "ingredients": [{"type": "Item", "id": 3, "count": 5}]}


class FixTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + [TWIN_MATERIAL, TWIN_CONTAINER])
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES + [LUMP_RECIPE, INGOT_TWIN])
        self.ref = ReferenceData.load(self.root / "reference")

    def graph(self, **account) -> Graph:  # type: ignore[no-untyped-def]
        if account:
            write_account(self.root, **account)
            return Graph(self.ref, self.market, AccountState.load(self.root / "archive"))
        return Graph(self.ref, self.market)

    def test_1_owned_wording_reads_naturally(self) -> None:
        graph = self.graph(holdings={1: {"materials": 4}}, characters=[character("Babyrasta")])
        result = graph.cost(self.ref.find("Quartz Crystal"), 10)
        note = result.steps[0].note
        self.assertIn("uses up 4 of yours, worth about", note)
        self.assertNotIn("if sold of yours", note)
        whole = graph.cost(self.ref.find("Quartz Crystal"), 2)
        self.assertIn("costs nothing in gold, uses up 2 of yours, worth about", whole.steps[0].note)

    def test_2_route_materials_and_owned_finished_units_stay_apart(self) -> None:
        # Sword needs 2 ingots + 3 quartz; own 1 sword and 3 quartz.  Asking for 2 swords:
        graph = self.graph(holdings={5: {"bank": 1}, 1: {"materials": 3}},
                           characters=[character("Babyrasta", Weaponsmith=500, Armorsmith=500)], recipes=[101])
        result = graph.cost(self.ref.find("Dusty Sword"), 2)
        top = result.steps[0]
        self.assertEqual(1, top.have)
        self.assertEqual(net_after_fees(90000), result.owned_opportunity, "the owned sword, on its own")
        self.assertEqual(net_after_fees(90000), top.owned_opportunity)
        self.assertEqual(3 * net_after_fees(300), result.opportunity, "the route uses up only the 3 quartz")
        self.assertEqual(top.opportunity, result.opportunity, "the detail line shows the route's materials only")

    def test_3_a_name_shared_with_a_container_prefers_the_item_with_a_recipe(self) -> None:
        graph = self.graph()
        item, note = graph.find("Lump of Mithrillium")
        self.assertEqual(15, item.id)
        self.assertIn("using the one that has a recipe or is on the trading post", note)
        self.assertIn("id 15", note)
        self.assertIn("Container id 16", note)

    def test_3_a_tie_with_no_tiebreak_is_still_refused(self) -> None:
        graph = self.graph()
        with self.assertRaises(LookupError_):
            graph.find("Twin")           # two tradable weapons/armor, neither has a recipe... both tradable
        item, note = graph.find("10")
        self.assertEqual(10, item.id)
        self.assertIsNone(note)

    def test_4_identical_routes_under_different_disciplines_fold_into_one(self) -> None:
        graph = self.graph(characters=[character("Babyrasta", Huntsman=500)])
        result = graph.cost(self.ref.find("Dusty Ingot"), 1)
        crafts = [s for s in [result.steps[0], *result.alternatives] if s.kind == "craft"]
        dust_routes = [s for s in crafts if s.children and s.children[0].name == "Pile of Dust"]
        self.assertEqual(1, len(dust_routes), "one route, not two")
        # Since block 11's section 7 a route somebody on his account can do
        # names that character instead of the discipline and level, which he
        # already knows: "Babyrasta (Huntsman 500) can do it".
        self.assertIn("can do it", dust_routes[0].note)
        self.assertIn("Huntsman", dust_routes[0].note, "and which discipline they did it with")
        self.assertEqual("Babyrasta (Huntsman 500)", dust_routes[0].crafter, "any of the merged disciplines qualifies")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
