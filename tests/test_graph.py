"""The conversion graph over synthetic reference data and recorded snapshots.

Scope spec §12 checks covered: "selling 300,000 of something recommends
vendoring, not listing"; missing never means zero (a gap is unknown, not a
free item); the 15% fee applied once at the edge; craft-vs-buy picks the
cheaper known route and never recommends an unknown one.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from typing import Any

from compass.archive import SnapshotWriter
from compass.graph import Graph, MarketData, ReferenceData, format_gold, net_after_fees
from compass.graph.loaders import LookupError_

from tests.compass_support import temp_root

NOW = _dt.datetime(2026, 9, 11, 9, 0, tzinfo=_dt.timezone.utc)

ITEMS = [
    {"id": 1, "name": "Quartz Crystal", "type": "CraftingMaterial", "rarity": "Fine", "level": 0, "vendor_value": 3, "flags": []},
    {"id": 2, "name": "Charged Quartz Crystal", "type": "CraftingMaterial", "rarity": "Rare", "level": 0, "vendor_value": 0,
     "flags": ["AccountBound", "NoSell"]},
    {"id": 3, "name": "Pile of Dust", "type": "CraftingMaterial", "rarity": "Basic", "level": 0, "vendor_value": 1, "flags": []},
    {"id": 4, "name": "Dusty Ingot", "type": "CraftingMaterial", "rarity": "Fine", "level": 0, "vendor_value": 10, "flags": []},
    {"id": 5, "name": "Dusty Sword", "type": "Weapon", "rarity": "Exotic", "level": 80, "vendor_value": 200, "flags": ["SoulBindOnUse"]},
    {"id": 6, "name": "Phantom Chest", "type": "Container", "rarity": "Basic", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 7, "name": "Legendary Gift", "type": "Trophy", "rarity": "Legendary", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
    {"id": 8, "name": "Loop A", "type": "CraftingMaterial", "rarity": "Basic", "level": 0, "vendor_value": 1, "flags": []},
    {"id": 9, "name": "Loop B", "type": "CraftingMaterial", "rarity": "Basic", "level": 0, "vendor_value": 1, "flags": []},
    {"id": 10, "name": "Twin", "type": "Weapon", "rarity": "Fine", "level": 1, "vendor_value": 1, "flags": []},
    {"id": 11, "name": "Twin", "type": "Armor", "rarity": "Fine", "level": 1, "vendor_value": 1, "flags": []},
    {"id": 12, "name": "Unpriced Widget", "type": "Gizmo", "rarity": "Basic", "level": 0, "vendor_value": 5, "flags": []},
]
RECIPES = [
    # 5 dust -> 1 ingot (Armorsmith 100), 2 ingots + 3 quartz -> 1 sword
    {"id": 100, "type": "Refinement", "output_item_id": 4, "output_item_count": 1, "time_to_craft_ms": 1000,
     "disciplines": ["Armorsmith"], "min_rating": 100, "flags": ["AutoLearned"],
     "ingredients": [{"type": "Item", "id": 3, "count": 5}]},
    {"id": 101, "type": "Sword", "output_item_id": 5, "output_item_count": 1, "time_to_craft_ms": 2000,
     "disciplines": ["Weaponsmith"], "min_rating": 400, "flags": ["LearnedFromItem"],
     "ingredients": [{"type": "Item", "id": 4, "count": 2}, {"type": "Item", "id": 1, "count": 3}]},
    # a second, worse recipe for the ingot: 20 quartz
    {"id": 102, "type": "Refinement", "output_item_id": 4, "output_item_count": 1, "time_to_craft_ms": 500,
     "disciplines": ["Jeweler"], "min_rating": 50, "flags": ["AutoLearned"],
     "ingredients": [{"type": "Item", "id": 1, "count": 20}]},
    # legendary gift: needs a currency
    {"id": 103, "type": "Legendary", "output_item_id": 7, "output_item_count": 1, "time_to_craft_ms": 0,
     "disciplines": [], "min_rating": 0, "flags": ["AutoLearned"],
     "ingredients": [{"type": "Currency", "id": 61, "count": 100}, {"type": "Item", "id": 4, "count": 1}]},
    # loop: A needs B, B needs A
    {"id": 104, "type": "x", "output_item_id": 8, "output_item_count": 1, "time_to_craft_ms": 0, "disciplines": [], "min_rating": 0,
     "flags": [], "ingredients": [{"type": "Item", "id": 9, "count": 1}]},
    {"id": 105, "type": "x", "output_item_id": 9, "output_item_count": 1, "time_to_craft_ms": 0, "disciplines": [], "min_rating": 0,
     "flags": [], "ingredients": [{"type": "Item", "id": 8, "count": 1}]},
]
CURRENCIES = [{"id": 1, "name": "Coin"}, {"id": 2, "name": "Karma"}, {"id": 61, "name": "Research Note"}]
BLACKLIST = [{"id": 6, "name": "Phantom Chest"}]

PRICES = {
    1: (300, 5000, 400, 8000),        # quartz: best buy 3s, 5000 wanted; best sell 4s, 8000 listed
    3: (1, 100000, 2, 100000),
    4: (2500, 50, 3000, 40),
    5: (90000, 2, 120000, 3),
    6: (10, 1, 20, 1),                # phantom: listed by the API, blacklisted
    8: (5, 10, 6, 10), 9: (5, 10, 6, 10), 10: (5, 10, 6, 10), 11: (5, 10, 6, 10),
    12: (None, 0, 50, 3),             # no buy orders at all
}
BOOKS = {
    1: ([(300, 1000), (250, 2000), (200, 2000)], [(400, 8000), (450, 4000)]),   # 5,000 wanted, 12,000 for sale
    3: ([(1, 100000)], [(2, 100000)]),
    4: ([(2500, 50)], [(3000, 10), (3500, 30)]),                        # only 40 for sale
    5: ([(90000, 2)], [(120000, 3)]),
    6: ([(10, 1)], [(20, 1)]),
    8: ([(5, 10)], [(6, 10)]), 9: ([(5, 10)], [(6, 10)]), 10: ([(5, 10)], [(6, 10)]), 11: ([(5, 10)], [(6, 10)]),
    12: ([], [(50, 3)]),
}


def write_jsonl(path: Path, endpoint: str, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as out:
        out.write(json.dumps({"_compass": {"endpoint": endpoint, "game_build": 205780}}) + "\n")
        for row in rows:
            out.write(json.dumps({**row, "observed_at": NOW.isoformat(), "source": "gw2_api", "confidence": "confirmed"}) + "\n")


def build_world(root: Path, *, price_missing: list[int] = (), book_missing: list[int] = (),
                skip_books: list[int] = ()) -> tuple[ReferenceData, MarketData]:
    ref = root / "reference"
    write_jsonl(ref / "api-items" / "items.jsonl", "items", ITEMS)
    write_jsonl(ref / "api-recipes" / "recipes.jsonl", "recipes", RECIPES)
    write_jsonl(ref / "api-currencies" / "currencies.jsonl", "currencies", CURRENCIES)
    (ref / "gw2efficiency-blacklist").mkdir(parents=True, exist_ok=True)
    (ref / "gw2efficiency-blacklist" / "commerce-blacklist.json").write_text(json.dumps({"items": BLACKLIST}), encoding="utf-8")

    archive = root / "archive" / "market"
    writer = SnapshotWriter.start(archive, "prices", "p" * 32, NOW - _dt.timedelta(minutes=3))
    writer.write_header({"kind": "prices", "endpoint": "commerce/prices", "started_at": (NOW - _dt.timedelta(minutes=3)).isoformat(),
                         "game_build": 205780, "ids_requested": len(PRICES)})
    writer.write_rows([{"id": i, "buys": {"unit_price": b or 0, "quantity": bq}, "sells": {"unit_price": s or 0, "quantity": sq},
                        "observed_at": NOW.isoformat()} for i, (b, bq, s, sq) in PRICES.items() if i not in price_missing])
    writer.finish({"missing_ids": [str(i) for i in price_missing], "records": len(PRICES)})

    writer = SnapshotWriter.start(archive, "listings", "l" * 32, NOW - _dt.timedelta(minutes=40))
    writer.write_header({"kind": "listings", "endpoint": "commerce/listings",
                         "started_at": (NOW - _dt.timedelta(minutes=40)).isoformat(), "game_build": 205780})
    writer.write_rows([{"id": i, "buys": [{"unit_price": p, "quantity": q, "listings": 1} for p, q in buys],
                        "sells": [{"unit_price": p, "quantity": q, "listings": 1} for p, q in sells],
                        "observed_at": (NOW - _dt.timedelta(minutes=40)).isoformat()}
                       for i, (buys, sells) in BOOKS.items() if i not in book_missing and i not in skip_books])
    writer.finish({"missing_ids": [str(i) for i in book_missing], "records": len(BOOKS)})
    return ReferenceData.load(ref), MarketData.load(root / "archive")


class ValueTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)

    def test_fees_are_applied_once_at_the_edge(self) -> None:
        self.assertEqual(85, net_after_fees(100))
        self.assertEqual(255, net_after_fees(300))
        self.assertEqual(1, net_after_fees(3), "each fee is at least 1 copper")

    def test_a_small_stack_sells_into_the_best_buy_orders(self) -> None:
        result = self.graph.value(self.ref.find("Quartz Crystal"), 10)
        self.assertEqual(10 * net_after_fees(300), result.total)
        self.assertEqual("confirmed", result.confidence)
        self.assertEqual(["tp_sell"], [s.kind for s in result.steps])
        self.assertIn("Sell all 10", result.recommendation)

    def test_selling_300000_walks_the_book_then_vendors_the_rest(self) -> None:     # the quartz lesson
        result = self.graph.value(self.ref.find("Quartz Crystal"), 300_000)
        book_part = 1000 * net_after_fees(300) + 2000 * net_after_fees(250) + 2000 * net_after_fees(200)
        vendor_part = 295_000 * 3
        self.assertEqual(book_part + vendor_part, result.total)
        self.assertEqual(["tp_sell", "vendor_sell"], [s.kind for s in result.steps])
        self.assertEqual(5000, result.steps[0].quantity)
        self.assertEqual(295_000, result.steps[1].quantity)
        self.assertIn("vendor the remaining 295,000", result.recommendation)
        self.assertEqual(3.0, result.steps[1].unit_price, "the marginal unit realises the vendor price")
        self.assertLess(result.per_unit, net_after_fees(300), "far below what the best buy order suggests")

    def test_the_list_estimate_is_shown_but_never_summed_in(self) -> None:
        result = self.graph.value(self.ref.find("Quartz Crystal"), 10)
        self.assertEqual(10 * net_after_fees(399), result.list_estimate)
        self.assertIn("not guaranteed", result.recommendation)

    def test_an_account_bound_item_can_only_be_vendored_or_not_at_all(self) -> None:
        result = self.graph.value(self.ref.find("Charged Quartz Crystal"), 5)
        self.assertFalse(result.tradable)
        self.assertIn("account bound", result.tradable_reason)
        self.assertEqual(0, result.total)
        self.assertEqual("unsellable", result.steps[0].kind)
        self.assertIn("cannot be vendored", result.recommendation)

    def test_a_blacklisted_item_is_not_tradable_even_though_the_api_prices_it(self) -> None:
        result = self.graph.value(self.ref.find("Phantom Chest"), 1)
        self.assertFalse(result.tradable)
        self.assertIn("blacklist", result.tradable_reason)

    def test_no_buy_orders_means_vendor(self) -> None:
        result = self.graph.value(self.ref.find("Unpriced Widget"), 4)
        self.assertEqual(20, result.total)
        self.assertIn("No buy orders", result.recommendation)

    def test_a_gap_in_the_depth_sweep_is_unknown_not_zero(self) -> None:
        ref, market = build_world(temp_root(), book_missing=[1])
        result = Graph(ref, market).value(ref.find("Quartz Crystal"), 10)
        self.assertIsNone(result.total)
        self.assertEqual("unknown", result.confidence)
        self.assertIn("did not come back", result.notes[0])
        self.assertEqual(30, result.vendor_total, "the vendor floor is still known")

    def test_depth_never_recorded_is_also_unknown_with_a_different_reason(self) -> None:
        ref, market = build_world(temp_root(), skip_books=[1])
        result = Graph(ref, market).value(ref.find("Quartz Crystal"), 10)
        self.assertIsNone(result.total)
        self.assertIn("not been recorded", result.notes[0])

    def test_no_snapshot_at_all_says_start_the_recorder(self) -> None:
        root = temp_root()
        ref, _ = build_world(root)
        empty = MarketData.load(root / "nowhere")
        result = Graph(ref, empty).value(ref.find("Quartz Crystal"), 10)
        self.assertFalse(result.tradable)
        self.assertIn("recorder", result.tradable_reason)


class CostTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)

    def test_buying_walks_up_the_sell_listings(self) -> None:
        result = self.graph.cost(self.ref.find("Quartz Crystal"), 10_000)     # no recipe: buying is the only route
        self.assertEqual("tp_buy", result.method)
        self.assertEqual(8000 * 400 + 2000 * 450, result.total)
        self.assertEqual("confirmed", result.confidence)

    def test_crafting_wins_when_it_is_cheaper_and_the_worse_recipe_is_an_alternative(self) -> None:
        # ingot: buy = 3000+; craft from 5 dust at 2c = 10c
        result = self.graph.cost(self.ref.find("Dusty Ingot"), 1)
        self.assertEqual("craft", result.method)
        self.assertEqual(10, result.total)
        self.assertEqual(1000, result.craft_time_ms)
        kinds = sorted(a.kind for a in result.alternatives)
        self.assertEqual(["craft", "tp_buy"], kinds)
        worse = next(a for a in result.alternatives if a.kind == "craft")
        self.assertEqual(20 * 400, worse.total, "the 20-quartz recipe buys quartz at 4s")

    def test_the_tree_recurses_and_reports_time(self) -> None:
        result = self.graph.cost(self.ref.find("Dusty Sword"), 1)
        self.assertEqual("craft", result.method)
        self.assertEqual(2 * 10 + 3 * 400, result.total, "2 crafted ingots + 3 bought quartz")
        self.assertEqual(2000 + 2 * 1000, result.craft_time_ms)
        step = result.steps[0]
        self.assertIn("recipe must be learned", step.note)
        self.assertEqual({"Dusty Ingot", "Quartz Crystal"}, {c.name for c in step.children})
        ingot = next(c for c in step.children if c.name == "Dusty Ingot")
        self.assertEqual("craft", ingot.kind)
        self.assertEqual("Pile of Dust", ingot.children[0].name)

    def test_more_than_the_book_holds_is_unknown_not_partially_priced(self) -> None:
        # ingot: 40 for sale; crafting 100 costs 1,000 dust = 20s -> craft wins anyway, so ask for dust itself
        result = self.graph.cost(self.ref.find("Pile of Dust"), 200_000)
        self.assertEqual("unknown", result.confidence)
        self.assertIsNone(result.total)
        self.assertIn("only 100,000 are listed", result.steps[0].note)

    def test_a_currency_ingredient_makes_the_route_unknown_and_says_which_currency(self) -> None:
        result = self.graph.cost(self.ref.find("Legendary Gift"), 1)
        self.assertEqual("unknown", result.confidence)
        self.assertIsNone(result.total)
        currency = next(c for c in result.steps[0].children if c.kind == "currency")
        self.assertIn("Research Note", currency.note)
        self.assertIn("100 Research Note", currency.note)

    def test_a_crafting_loop_terminates(self) -> None:
        result = self.graph.cost(self.ref.find("Loop A"), 1)
        self.assertIsNotNone(result.total)
        self.assertEqual("tp_buy", result.method)

    def test_results_are_memoised_per_quantity(self) -> None:
        a = self.graph.cost(self.ref.find("Dusty Ingot"), 1)
        b = self.graph.cost(self.ref.find("Dusty Ingot"), 1)
        self.assertIs(a, b)
        self.assertIsNot(a, self.graph.cost(self.ref.find("Dusty Ingot"), 2))


class LookupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ref, _ = build_world(temp_root())

    def test_find_by_name_is_case_insensitive_and_by_id_works(self) -> None:
        self.assertEqual(1, self.ref.find("quartz crystal").id)
        self.assertEqual("Quartz Crystal", self.ref.find("1").name)

    def test_ambiguous_names_list_the_candidates(self) -> None:
        with self.assertRaises(LookupError_) as caught:
            self.ref.find("Twin")
        self.assertIn("id 10", str(caught.exception))
        self.assertIn("id 11", str(caught.exception))

    def test_unknown_names_suggest_close_ones(self) -> None:
        with self.assertRaises(LookupError_) as caught:
            self.ref.find("Quartz")
        self.assertIn("Quartz Crystal", str(caught.exception))

    def test_a_recipe_type_bucketed_as_unknown_shows_its_raw_value(self) -> None:
        from compass.graph.model import Recipe
        recipe = Recipe.from_payload({"id": 1, "output_item_id": 2, "type": "unknown", "ingredients": [],
                                      "unknown_enums": [{"field": "type", "enum": "CraftingDiscipline", "raw": "Refinement"}]})
        self.assertEqual("Refinement", recipe.type)

    def test_format_gold(self) -> None:
        self.assertEqual("123g 45s 67c", format_gold(1234567))
        self.assertEqual("45s 67c", format_gold(4567))
        self.assertEqual("7c", format_gold(7))
        self.assertEqual("1g 00s 05c", format_gold(10005))
        self.assertEqual("unknown", format_gold(None))
        self.assertEqual("-3s 00c", format_gold(-300))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
