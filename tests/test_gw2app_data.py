"""What the gw2.app cache contributes: guaranteed contents and the rotating item, the
statuette catalogue for redemption, vendor waypoints preferred and differences logged,
forge-yield cross-checks, Wizard's Vault routes, timers compared."""

from __future__ import annotations

import json
import sqlite3
import unittest
from pathlib import Path

from compass.graph import DropResearch, Graph, MarketData, MysticCraftingData, Places, ReferenceData, net_after_fees
from compass.graph.currencies import derive
from compass.graph.gw2app_data import Gw2AppData, compare_timers

from tests.compass_support import temp_root
from tests.test_graph import BOOKS, ITEMS, PRICES, RECIPES, build_world, write_jsonl
from tests.test_graph_curated import CURATED_ITEMS, build_mystic_db, write_continents
from tests.test_graph_drops import CURATED_BOX, DROP_ITEMS, write_odds, write_pages

GW2APP_ITEMS = [
    {"id": 20316, "name": "Black Lion Chest", "type": "Container", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 86694, "name": "Black Lion Statuette", "type": "Gizmo", "rarity": "Rare", "level": 0, "vendor_value": 0, "flags": ["AccountBound", "NoSell"]},
    {"id": 88151, "name": "Rotating Thing", "type": "Consumable", "rarity": "Exotic", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 90, "name": "Acclaim Prize", "type": "Consumable", "rarity": "Rare", "level": 0, "vendor_value": 0, "flags": []},
]


def page(item_id: int, acquisition=(), used=()):  # type: ignore[no-untyped-def]
    return {"source": "gw2app", "confidence": "curated", "fetched_at": "2026-09-10T17:00:00+00:00", "request_id": "r",
            "url": f"x/{item_id}", "item_id": item_id, "data": {"item": {"id": item_id}, "acquisitionMethods": list(acquisition),
                                                                 "usedIn": list(used)}}


def write_cache(root: Path, pages: dict, feeds: dict | None = None) -> None:  # type: ignore[type-arg]
    folder = root / "reference" / "gw2app" / "items"
    folder.mkdir(parents=True, exist_ok=True)
    for item_id, document in pages.items():
        (folder / f"{item_id}.json").write_text(json.dumps(document), encoding="utf-8")
    if feeds:
        feed_dir = root / "reference" / "gw2app" / "feeds"
        feed_dir.mkdir(parents=True, exist_ok=True)
        for name, data in feeds.items():
            (feed_dir / f"{name}.json").write_text(json.dumps({"source": "gw2app", "fetched_at": "2026-09-10T17:00:00+00:00", "data": data}), encoding="utf-8")


def containeritem(container_item_id: int, output_id: int, count: int = 1, kind: str = "Guaranteed", notes: str = "") -> dict:  # type: ignore[type-arg]
    return {"containeritem": {"id": 1, "container_id": 316, "output_item_id": output_id, "output_count_min": count, "output_count_max": count,
                              "chance_kind": kind, "notes": notes, "container": {"id": 316, "item_id": container_item_id}}}


def vendoritem(entry_id: int, output_id: int, ingredients, vendor_name: str, waypoint=None, count: int = 1):  # type: ignore[no-untyped-def]
    vendor = {"id": 289, "name": vendor_name, "locations": ["Trade Commons"]}
    if waypoint:
        vendor["waypoint"] = waypoint
    return {"vendoritem": {"id": entry_id, "vendor_id": 289, "output_item_id": output_id, "output_item_count": count,
                           "ingredients": list(ingredients), "caps": {}, "vendor": vendor}}


class DataTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        write_cache(self.root, {
            20316: page(20316, used=[containeritem(20316, 86694), containeritem(20316, 88151),
                                     containeritem(20316, 5, 1, "Common")]),
            86694: page(86694, used=[vendoritem(7, 5, [{"type": "Item", "id": 86694, "count": 2}], "Black Lion Chest Merchant"),
                                     vendoritem(8, 4, [{"type": "Item", "id": 86694, "count": 5}, {"type": "Currency", "id": 1, "count": 100}], "Black Lion Chest Merchant")]),
            20: page(20, acquisition=[vendoritem(9, 20, [{"type": "Currency", "id": 1, "count": 1496}], "Abram",
                                                 waypoint={"id": "waypoint-1", "name": "Trader's Forum Waypoint", "map_id": 50, "chat_link": "[&BB0EAAA=]"}, count=10)]),
            22: page(22, acquisition=[{"mysticforgerecipe": {"id": 1, "output_item_id": 22, "output_item_count": 0.5,
                                                              "ingredients": [{"type": "Item", "id": 1, "count": 1}]}}]),
        }, feeds={"wizards-vault-normal": [{"id": 1, "item_id": 90, "item_count": 2, "type": "Normal", "cost": 150}],
                  "wizards-vault-featured": [],
                  "timers": {"sections": [{"timers": [{"name": "World Bosses", "events": [{"phases": [{"name": "Megadestroyer"}, {"name": "Tequatl the Sunless"}]}]}]}]}})
        self.data = Gw2AppData(self.root / "reference", self.root / "state")

    def test_guaranteed_contents_and_the_rotating_item(self) -> None:
        self.assertEqual([(86694, 1, ""), (88151, 1, "")], self.data.guaranteed_contents(20316), "the Common line is not guaranteed")
        self.assertEqual((88151, "2026-09-10T17:00:00+00:00"), self.data.rotating_item())
        self.assertEqual([], self.data.guaranteed_contents(999), "not pulled yet: nothing, not an error")

    def test_the_statuette_catalogue_and_vendor_waypoints(self) -> None:
        offers = self.data.offers_costing(86694)
        self.assertEqual([(5, 2), (4, 5)], [(o.item_id, next(c.amount for c in o.costs if c.kind == "item")) for o in offers])
        self.assertEqual("Black Lion Chest Merchant (per gw2.app)", offers[0].vendor_name)
        self.assertEqual("Trader's Forum Waypoint [&BB0EAAA=]", self.data.vendor_waypoint(20, "Abram").describe())
        self.assertIsNone(self.data.vendor_waypoint(20, "Someone Else"))

    def test_forge_expectations_wizard_vault_and_timers(self) -> None:
        self.assertEqual([(frozenset({(1, 1)}), 0.5)], self.data.forge_expected(22))
        self.assertEqual([(90, 2, 150, "Normal")], self.data.wizard_vault_listings())
        differences = compare_timers(self.data, {"eventCategories": [{"name": "World Bosses", "events": [{"name": "Megadestroyer"}, {"name": "Shatterer"}]}]})
        self.assertEqual({"only_gw2app": ["tequatl the sunless"], "only_estreya": ["shatterer"]}, differences)
        self.assertTrue(self.data.log_difference("forge-yield", "22:1", {"ours": 0.3, "gw2app": 0.5}))
        self.assertFalse(self.data.log_difference("forge-yield", "22:1", {"ours": 0.3, "gw2app": 0.5}), "once per difference")
        self.assertEqual(1, len((self.root / "state" / "gw2app" / "forge-yield-differences.jsonl").read_text(encoding="utf-8").splitlines()))


class GraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self._saved = (dict(PRICES), dict(BOOKS))
        PRICES[88151] = (50000, 5, 60000, 5); BOOKS[88151] = ([(50000, 5)], [(60000, 5)])
        PRICES[90] = (20000, 5, 25000, 5); BOOKS[90] = ([(20000, 5)], [(25000, 5)])
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + CURATED_ITEMS + DROP_ITEMS + GW2APP_ITEMS)
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES)
        write_jsonl(self.root / "reference" / "api-currencies" / "currencies.jsonl", "currencies",
                    [{"id": 1, "name": "Coin"}, {"id": 4, "name": "Gem"}, {"id": 63, "name": "Astral Acclaim"}])
        write_continents(self.root / "reference" / "api-continents" / "continents.jsonl")
        write_cache(self.root, {
            20316: page(20316, used=[containeritem(20316, 86694), containeritem(20316, 88151)]),
            86694: page(86694, used=[vendoritem(7, 88151, [{"type": "Item", "id": 86694, "count": 5}], "Black Lion Chest Merchant")]),
            20: page(20, acquisition=[vendoritem(9, 20, [{"type": "Currency", "id": 1, "count": 1496}], "Abram",
                                                 waypoint={"id": "w", "name": "Elsewhere Waypoint", "map_id": 50, "chat_link": "[&XXXX=]"}, count=10)]),
        }, feeds={"wizards-vault-normal": [{"id": 1, "item_id": 90, "item_count": 1, "type": "Normal", "cost": 100}], "wizards-vault-featured": []})
        chest = dict(CURATED_BOX)
        chest.update({"item": "Black Lion Chest", "requires": [],
                      "guaranteed": [{"item": "Black Lion Statuette", "quantity": 1, "expected_per_chest": 1, "text": "Guaranteed Black Lion Statuette 100.00%"},
                                     {"name": "Guaranteed Rotating Item", "expected_per_chest": 1, "text": "Guaranteed Rotating Item 100.00%", "note": "not on record"}],
                      "pools": {}, "fifth_slot": []})
        write_odds(self.root, "Guaranteed Black Lion Statuette 100.00% Guaranteed Rotating Item 100.00%")
        self.curated_path = self.root / "chest.json"
        self.curated_path.write_text(json.dumps(chest), encoding="utf-8")
        build_mystic_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        self.ref = ReferenceData.load(self.root / "reference")
        self.curated = MysticCraftingData.load(self.root / "reference")
        self.gw2app = Gw2AppData(self.root / "reference", self.root / "state")
        self.drops = DropResearch.load(self.root / "reference", self.ref.items, self.ref.currencies, self.curated_path, gw2app=self.gw2app)
        self.graph = Graph(self.ref, MarketData.load(self.root / "archive"), curated=self.curated, drops=self.drops,
                           places=Places.load(self.root / "reference"), gw2app=self.gw2app)

    def tearDown(self) -> None:
        PRICES.clear(); PRICES.update(self._saved[0])
        BOOKS.clear(); BOOKS.update(self._saved[1])

    def test_the_chests_rotating_item_is_the_one_gw2app_names_today(self) -> None:
        dist = self.drops.get(20316)
        names = {c.name: c for c in dist.contents}
        self.assertNotIn("Guaranteed Rotating Item", names)
        self.assertIn("the current Guaranteed Rotating Item per gw2.app", names["Rotating Thing"].note)
        self.assertEqual(1.0, names["Rotating Thing"].expected)
        value = self.graph.value(self.ref.items[20316], 1)
        self.assertIsNotNone(value.opened)
        rotating = next(l for l in value.opened.lines if l.name == "Rotating Thing")
        self.assertEqual(net_after_fees(50000), rotating.total)

    def test_statuettes_redeem_through_gw2apps_catalogue(self) -> None:
        value = self.graph.value(self.ref.items[86694], 5)
        self.assertEqual("redeem", value.method)
        self.assertEqual(net_after_fees(50000), value.total, "5 statuettes buy one Rotating Thing at the merchant per gw2.app")
        self.assertIn("(per gw2.app)", value.steps[0].note)

    def test_gw2apps_waypoint_is_preferred_and_the_difference_logged(self) -> None:
        result = self.graph.cost(self.ref.find("Thermo Reagent"), 10)
        vendor = next(s for s in [result.steps[0], *result.alternatives] if s.kind == "vendor_buy" and "Abram" in (s.where or ""))
        self.assertIn("waypoint Elsewhere Waypoint [&XXXX=] (per gw2.app)", vendor.where)
        self.assertIn("the map data pointed at [&WP1=]", vendor.where)
        log = self.root / "state" / "gw2app" / "vendor-waypoint-differences.jsonl"
        self.assertTrue(log.is_file())
        self.assertIn('"vendor": "Abram"', log.read_text(encoding="utf-8"))

    def test_astral_acclaim_is_rated_from_the_wizards_vault(self) -> None:
        routes, rates = derive(self.graph, only=[63], ladder=(1000,))
        acclaim = rates.get(63)
        self.assertTrue(acclaim.known)
        self.assertIn("Wizard's Vault (Normal, per gw2.app)", acclaim.rungs[0].routes[0])
        self.assertEqual(5 * net_after_fees(20000), acclaim.rungs[0].value, "five prizes sold into the five buy orders")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
