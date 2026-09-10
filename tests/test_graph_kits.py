"""Kits the account holds are information, not a filter; a forge-made kit is priced
from its recipe; every id of the same key opens the chest."""

from __future__ import annotations

import json
import sqlite3
import unittest

from compass.account import AccountState
from compass.graph import DropResearch, Graph, MarketData, MysticCraftingData, ReferenceData, SalvageResearch, net_after_fees

from tests.compass_support import temp_root
from tests.test_graph import BOOKS, ITEMS, PRICES, RECIPES, build_world, write_jsonl
from tests.test_graph_account import character, write_account
from tests.test_graph_curated import CURATED_ITEMS, build_mystic_db
from tests.test_graph_drops import CHARGED_PAGE, DROP_ITEMS, write_odds, write_pages
from tests.test_graph_gems import write_exchange
from tests.test_graph_salvage import SALVAGE_ITEMS, write_salvage_pages

KIT_ITEMS = [
    {"id": 50, "name": "Copper Salvage Kit", "type": "Tool", "rarity": "Basic", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
    {"id": 51, "name": "Silver Salvage Kit", "type": "Tool", "rarity": "Rare", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
    {"id": 52, "name": "Forge Salvage Kit", "type": "Tool", "rarity": "Rare", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
    {"id": 53, "name": "Forge Stone", "type": "Gizmo", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
    {"id": 54, "name": "Box Key", "type": "Gizmo", "rarity": "Basic", "level": 0, "vendor_value": 0, "flags": ["AccountBound", "NoSell"]},
]

KIT_TABLE = {"kits": {
    "Copper Salvage Kit": {"per_use_copper": 3, "item": "Copper Salvage Kit"},
    "Silver Salvage Kit": {"per_use_copper": 60, "item": "Silver Salvage Kit"},
    "Forge Salvage Kit": {"charges": 250, "item": "Forge Salvage Kit", "note": "made in the Mystic Forge"},
}}

# Silver gives more quartz (best on cost); Copper is what the account holds; the Forge Salvage Kit is priced from its recipe.
GARMENT_PAGE = """{{Salvage research header
|icon links=Old Garment, Quartz Crystal
}}
{{Salvage research line|Copper Salvage Kit|100|100|signed=[[User:A|A]]}}
{{Salvage research line|Silver Salvage Kit|100|150|signed=[[User:A|A]]}}
{{Salvage research line|Forge Salvage Kit|100|120|signed=[[User:A|A]]}}
"""

CURATED_SACK = {
    "item": "Charged Sack", "source": "a table",
    "requires": [{"item": "Box Key", "per_opening": 1}],
    "guaranteed": [{"item": "Quartz Crystal", "quantity": 2, "expected_per_chest": 2, "text": "Guaranteed Quartz 100%"},
                   {"item": "Charged Quartz Crystal", "quantity": 1, "expected_per_chest": 0.5, "text": "Charged 50%"}],
    "pools": {}, "fifth_slot": [],
}


class KitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self._saved = (dict(PRICES), dict(BOOKS))
        PRICES[31] = (250, 100, 300, 100)
        BOOKS[31] = ([(250, 100)], [(300, 100)])
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + CURATED_ITEMS + DROP_ITEMS + SALVAGE_ITEMS + KIT_ITEMS)
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES)
        write_jsonl(self.root / "reference" / "api-currencies" / "currencies.jsonl", "currencies",
                    [{"id": 1, "name": "Coin"}, {"id": 4, "name": "Gem"}])
        write_salvage_pages(self.root, {"Old Garment/Salvage research": GARMENT_PAGE})
        write_pages(self.root, {"Charged Sack/Drop rate": CHARGED_PAGE})
        write_odds(self.root, "Guaranteed Quartz 100% Charged 50%")
        write_exchange(self.root)
        self.kits_path = self.root / "kits.json"
        self.kits_path.write_text(json.dumps(KIT_TABLE), encoding="utf-8")
        self.curated_path = self.root / "chest.json"
        self.curated_path.write_text(json.dumps(CURATED_SACK), encoding="utf-8")
        db = build_mystic_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        conn = sqlite3.connect(db)
        conn.execute("INSERT INTO Vendor VALUES (?,?,?,?,?,?)", (8, "Gem Store", 0, "Current", '[]', '{"X":0.0,"Y":0.0}'))
        conn.executemany("INSERT INTO VendorSellsItem VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
            (30, 51, 1, 8, "", None, None, None, None, 0, "Current"),     # Silver Salvage Kit: 500 gems
            (31, 53, 5, 8, "", None, None, None, None, 0, "Current"),     # 5 Forge Stones: 250 gems
        ])
        conn.executemany("INSERT INTO VendorSellsItemCost VALUES (?,?,?,?,?)", [(40, 30, 4, 0, 500), (41, 31, 4, 0, 250)])
        conn.execute("INSERT INTO Recipe VALUES (?,?,?,?,?)", (9, "Forge Salvage Kit", 52, 1, 1))
        conn.executemany("INSERT INTO Ingredient VALUES (?,?,?,?,?,?)", [(90, 9, 20, "Thermo Reagent", 10, 1), (91, 9, 53, "Forge Stone", 3, 2)])
        conn.commit(); conn.close()
        self.ref = ReferenceData.load(self.root / "reference")
        self.curated = MysticCraftingData.load(self.root / "reference")
        self.salvage = SalvageResearch.load(self.root / "reference", self.ref.items, self.ref.currencies, self.kits_path)
        self.drops = DropResearch.load(self.root / "reference", self.ref.items, self.ref.currencies, self.curated_path)

    def tearDown(self) -> None:
        PRICES.clear(); PRICES.update(self._saved[0])
        BOOKS.clear(); BOOKS.update(self._saved[1])

    def graph(self, holdings=None):  # type: ignore[no-untyped-def]
        account = None
        if holdings is not None:
            write_account(self.root, characters=[character("Babyrasta")], wallet={}, holdings=holdings)
            account = AccountState.load(self.root / "archive")
        return Graph(self.ref, MarketData.load(self.root / "archive"), account, curated=self.curated,
                     salvage=self.salvage, drops=self.drops)

    def test_the_best_kit_is_shown_first_and_the_held_one_beneath(self) -> None:
        graph = self.graph(holdings={50: {"shared": 1}})
        result = graph.value(self.ref.find("Old Garment"), 100)
        self.assertEqual("salvage", result.method)
        self.assertIn("Silver Salvage Kit", result.steps[0].note, "the best kit on true cost, although not held")
        self.assertEqual(150 * net_after_fees(300) - 100 * 60, result.total)
        self.assertIn("kit not held - Silver Salvage Kit costs", result.steps[0].note)
        self.assertIn("500 gems", result.steps[0].note)
        self.assertIsNotNone(result.salvage_held)
        self.assertIn("Copper Salvage Kit", result.salvage_held.note)
        self.assertIn("kit held (shared 1)", result.salvage_held.note)
        self.assertEqual(100 * net_after_fees(300) - 100 * 3, result.salvage_held.total)

    def test_no_held_line_when_the_best_kit_is_held(self) -> None:
        graph = self.graph(holdings={51: {"bank": 1}})
        result = graph.value(self.ref.find("Old Garment"), 100)
        self.assertIn("Silver Salvage Kit", result.steps[0].note)
        self.assertIn("kit held (bank 1)", result.steps[0].note)
        self.assertIsNone(result.salvage_held)

    def test_a_forge_made_kit_is_priced_from_its_recipe(self) -> None:
        graph = self.graph()
        cost, note = graph._kit_cost("Forge Salvage Kit", 250)
        reagents = 1496                                   # 10 Thermo Reagents at Abram
        stones = 250 * 2900                               # 3 stones need one 5-stone purchase: 250 gems at the recorded rate
        self.assertIn("made in the Mystic Forge", note)
        self.assertEqual(int(round((reagents + stones) / 250 * 250)), cost)
        held, remedy = graph._kit_holding("Forge Salvage Kit")
        self.assertIsNone(held, "no account: cannot say")

    def test_both_key_ids_open_the_chest(self) -> None:
        key_ids = self.ref._by_name["box key"]
        self.assertEqual(2, len(key_ids))
        other = [i for i in key_ids if i != 34][0]
        graph = self.graph()
        for key_id in key_ids:
            value = graph.value(self.ref.items[key_id], 2)
            self.assertEqual("use", value.method, f"key {key_id}")
            self.assertEqual(4 * net_after_fees(300) - 2 * 300, value.total)
        graph = self.graph(holdings={other: {"bank": 3}, 31: {"bank": 3}})
        cost = graph.cost(self.ref.find("Charged Quartz Crystal"), 1)
        open_step = next(s for s in [cost.steps[0], *cost.alternatives] if s.kind == "open")
        keys = [c for c in open_step.children if c.name == "Box Key"]
        self.assertEqual([other], [c.item_id for c in keys], "the held id is used, not the canonical one")
        self.assertEqual("owned", keys[0].kind)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
