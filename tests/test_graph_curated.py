"""Curated edges: Mystic Forge recipes and vendor purchases from a tiny Mystic
Crafting database, with waypoints from a tiny continents file."""

from __future__ import annotations

import json
import sqlite3
import unittest
from pathlib import Path

from compass.account import AccountState
from compass.graph import ForgeResearch, Graph, MysticCraftingData, Places, ReferenceData, net_after_fees
from compass.graph.curated import strip_wiki

from tests.compass_support import temp_root
from tests.test_graph import ITEMS, RECIPES, build_world, write_jsonl
from tests.test_graph_account import character, write_account

CURATED_ITEMS = [
    {"id": 20, "name": "Thermo Reagent", "type": "CraftingMaterial", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 21, "name": "Forged Bar", "type": "CraftingMaterial", "rarity": "Rare", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
    {"id": 22, "name": "Lucky Clover", "type": "CraftingMaterial", "rarity": "Rare", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
    {"id": 23, "name": "Karma Trinket", "type": "Trinket", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
    {"id": 24, "name": "Token", "type": "Trophy", "rarity": "Basic", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
    {"id": 25, "name": "Token Trinket", "type": "Trinket", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
    {"id": 26, "name": "Mystery Box", "type": "Container", "rarity": "Rare", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
]


def build_mystic_db(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript("""
    CREATE TABLE Recipe (Id INTEGER PRIMARY KEY, Name TEXT, OutputItemId INTEGER, OutputQuantity INTEGER, IsMysticForgeRecipe INTEGER);
    CREATE TABLE Ingredient (Id INTEGER PRIMARY KEY, RecipeId INTEGER, ItemId INTEGER, Name TEXT, Quantity INTEGER, "Index" INTEGER);
    CREATE TABLE Vendor (Id INTEGER PRIMARY KEY, Name TEXT, IsHistorical INTEGER, Availability TEXT, LocationsBlobbed TEXT, CoordinatesBlobbed TEXT);
    CREATE TABLE VendorSellsItem (Id INTEGER PRIMARY KEY, ItemId INTEGER, ItemQuantity INTEGER, VendorId INTEGER, Requirement TEXT,
        DailyPurchaseCap INTEGER, WeeklyPurchaseCap INTEGER, TotalPurchaseCap INTEGER, CharacterPurchaseCap INTEGER, IsHistorical INTEGER, Availability TEXT);
    CREATE TABLE VendorSellsItemCost (Id INTEGER PRIMARY KEY, VendorSellsItemId INTEGER, CurrencyId INTEGER, ItemId INTEGER, UnitPrice INTEGER);
    """)
    # Forge: 2 dust + 1 quartz -> 1 Forged Bar (deterministic); Lucky Clover: 1 quartz -> 1 clover "(random)", plus an "Average" pseudo row
    conn.executemany("INSERT INTO Recipe VALUES (?,?,?,?,?)", [
        (1, "Forged Bar", 21, 1, 1), (2, "1 Lucky Clover or other materials (random)", 22, 1, 1),
        (3, "Lucky Clover Average", 22, 0, 1), (4, "Mystery Box", 26, 1, 1),
    ])
    conn.executemany("INSERT INTO Ingredient VALUES (?,?,?,?,?,?)", [
        (1, 1, 3, "Pile of Dust", 2, 1), (2, 1, 1, "Quartz Crystal", 1, 2),
        (3, 2, 1, "Quartz Crystal", 1, 1), (4, 3, 1, "Quartz Crystal", 3, 1),
        (5, 4, 0, "Symbol", 1, 1),                       # unresolved ingredient
    ])
    conn.executemany("INSERT INTO Vendor VALUES (?,?,?,?,?,?)", [
        (1, "Abram", 0, "Current", '["Trader\'s Forum"]', '{"X":100.0,"Y":100.0}'),      # a sector of Lion's Arch
        (2, "Aggo", 0, "Current", '["Divinity\'s Reach"]', '{"X":0.0,"Y":0.0}'),
        (3, "Old Merchant", 1, "Historical", '["Nowhere"]', '{"X":0.0,"Y":0.0}'),
        (4, "BUY-4373", 0, "Current", '["Beetletun"]', '{"X":900.0,"Y":900.0}'),
        (5, "Token Trader", 0, "", '["Mount Maelstrom"]', '{"X":0.0,"Y":0.0}'),
        (6, "Karma Trader", 0, "Current", '["Queensdale"]', '{"X":0.0,"Y":0.0}'),
    ])
    conn.executemany("INSERT INTO VendorSellsItem VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
        (1, 20, 10, 1, "", None, None, None, None, 0, "Current"),       # 10 reagents for 1496c at Abram
        (2, 20, 10, 2, "", None, None, None, None, 0, "Current"),       # same at Aggo (folds)
        (3, 20, 10, 3, "", None, None, None, None, 1, "Historical"),    # historical: excluded
        (4, 23, 1, 4, "the festival [[Wintersday]]", 5, None, None, None, 0, "Current"),   # 100 karma + 96c, 5 a day
        (5, 25, 1, 5, "", None, None, 2, None, 0, ""),                  # 3 tokens each, only 2 per account
        (6, 1, 250, 6, "", None, None, None, None, 0, "Current"),       # 250 quartz for 40000 karma
    ])
    conn.executemany("INSERT INTO VendorSellsItemCost VALUES (?,?,?,?,?)", [
        (1, 1, 1, 0, 1496), (2, 2, 1, 0, 1496), (3, 3, 1, 0, 1496),
        (4, 4, 2, 0, 100), (5, 4, 1, 0, 96),
        (6, 5, 0, 24, 3),
        (7, 6, 2, 0, 40000),
    ])
    conn.commit()
    conn.close()
    return path


def write_continents(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    floor = {"id": 1, "compass_kind": "floor", "continent_id": 1, "regions": {"1": {"name": "Kryta", "maps": {
        "50": {"id": 50, "name": "Lion's Arch", "continent_rect": [[0, 0], [6000, 6000]],
               "sectors": {"1": {"name": "Trader's Forum"}, "2": {"name": "Sanctum Harbor"}},
               "points_of_interest": {
            "1": {"name": "Trader's Forum Waypoint", "type": "waypoint", "coord": [120.0, 110.0], "chat_link": "[&WP1=]"},
            "2": {"name": "Far Waypoint", "type": "waypoint", "coord": [5000.0, 5000.0], "chat_link": "[&WP2=]"},
            "3": {"name": "Abram's Stall", "type": "landmark", "coord": [101.0, 100.0], "chat_link": "[&LM1=]"},
        }},
        "15": {"id": 15, "name": "Queensdale", "continent_rect": [[0, 0], [2000, 2000]],
               "sectors": {"3": {"name": "Beetletun"}},
               "points_of_interest": {
            "4": {"name": "Beetletun Waypoint", "type": "waypoint", "coord": [850.0, 900.0], "chat_link": "[&WP3=]"},
        }},
        "934": {"id": 934, "name": "Super Adventure Box", "continent_rect": [[0, 0], [9000, 9000]],
                "sectors": {}, "points_of_interest": {
            "9": {"name": "", "type": "waypoint", "coord": [100.0, 100.0], "chat_link": "[&SAB=]"},   # overlaps Lion's Arch
        }},
    }}}}
    with path.open("w", encoding="utf-8") as out:
        out.write(json.dumps({"_compass": {"endpoint": "continents"}}) + "\n")
        out.write(json.dumps({"id": 1, "compass_kind": "continent", "name": "Tyria"}) + "\n")
        out.write(json.dumps(floor) + "\n")


class CuratedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + CURATED_ITEMS)
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES)
        write_continents(self.root / "reference" / "api-continents" / "continents.jsonl")
        build_mystic_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        self.ref = ReferenceData.load(self.root / "reference")
        self.curated = MysticCraftingData.load(self.root / "reference")
        self.places = Places.load(self.root / "reference")
        self.research = self.build_research()

    def build_research(self) -> ForgeResearch:
        """A research page: 8 attempts of the 1x clover recipe, 2 clovers, 6 quartz back."""
        page = {"title": "Lucky Clover/Drop rate", "wikitext": (
            "== 1 Clover ==\n{{SDRH | title = 1 Clover | subject = 1 [[Lucky Clover]] recipe\n"
            "  | Clover | s1 = clover | label1 = Clover | l1 = Lucky Clover\n"
            "  | Quartz | s2 = quartz | label2 = Quartz | l2 = Quartz Crystal\n}}\n"
            "{{SDRL | clover = 1 | quartz = 2 | --[[User:A|A]] }}\n"
            "{{SDRL | quartz = 4 | clover = 1 | --[[User:B|B]] }}\n{{SDRF}}\n")}
        drop_rates = self.root / "reference" / "wiki-drop-rates" / "drop-rates.jsonl"
        drop_rates.parent.mkdir(parents=True, exist_ok=True)
        with drop_rates.open("w", encoding="utf-8") as out:
            out.write(json.dumps({"_compass": {"endpoint": "Category:Drop rates"}}) + "\n")
            out.write(json.dumps(page) + "\n")
        curated = self.root / "forge_outcomes.json"
        curated.write_text(json.dumps({"22": {
            "name": "Lucky Clover", "page": "Lucky Clover/Drop rate", "source": "test", "success_slot": "clover",
            "scale_by_output_count": True,
            "outcomes": {"clover": {"item": "Lucky Clover", "quantity": 1},
                         "quartz": {"item": "Quartz Crystal", "quantity": 1},
                         "mystery": {"item": None, "quantity": 1, "note": "not priced"}}}}), encoding="utf-8")
        names = {name: ids[0] for name, ids in self.ref._by_name.items() if len(ids) == 1}
        return ForgeResearch.load(self.root / "reference", names, curated_path=curated)

    def graph(self, **account) -> Graph:  # type: ignore[no-untyped-def]
        state = None
        if account:
            write_account(self.root, **account)
            state = AccountState.load(self.root / "archive")
        # Karma carries a manual value here so wallet-covered offers are priced, not unknown (owner's rule).
        return Graph(self.ref, self.market, state, curated=self.curated, places=self.places, research=self.research,
                     currency_overrides={"Karma": 0.02})

    # -- vendors -------------------------------------------------------------------

    def test_a_gold_vendor_offer_is_a_route_with_a_waypoint_and_folded_vendors(self) -> None:
        result = self.graph().cost(self.ref.find("Thermo Reagent"), 25)
        self.assertEqual("vendor_buy", result.method)
        self.assertEqual("curated", result.confidence)
        self.assertEqual(3 * 1496, result.total, "3 purchases of 10 for 25")
        step = result.steps[0]
        self.assertIn("buy 3x (makes 30) from the vendor", step.note)
        self.assertIn("Abram, Trader's Forum (and 1 other vendor)", step.where)
        self.assertIn("nearest waypoint Trader's Forum Waypoint [&WP1=] (Lion's Arch)", step.where,
                      "the sector name resolves to Lion's Arch; the overlapping SAB waypoint is never considered")
        self.assertIn("closer point of interest Abram's Stall [&LM1=]", step.where)
        self.assertNotIn("SAB", step.where)

    def test_a_placeholder_vendor_name_and_a_known_map_without_coordinates(self) -> None:
        graph = self.graph(characters=[character("Babyrasta")], wallet={2: 100000})
        result = graph.cost(self.ref.find("Karma Trinket"), 1)
        self.assertIn("a vendor (name not on record), Beetletun", result.steps[0].where)
        self.assertIn("nearest waypoint Beetletun Waypoint [&WP3=] (Queensdale)", result.steps[0].where)
        quartz = graph.cost(self.ref.find("Quartz Crystal"), 250)
        self.assertIn("Karma Trader, Queensdale; in Queensdale (exact spot not on record)", quartz.steps[0].where)

    def test_an_unknown_area_says_map_not_on_record(self) -> None:
        graph = self.graph(holdings={24: {"materials": 9}}, characters=[character("Babyrasta")])
        result = graph.cost(self.ref.find("Token Trinket"), 1)
        self.assertIn("Token Trader, Mount Maelstrom; map not on record", result.steps[0].where)

    def test_historical_offers_are_not_used(self) -> None:
        offers = self.curated.vendor_offers(20)
        self.assertEqual(1, len(offers))
        self.assertEqual("Abram", offers[0].vendor_name, "the vendor with coordinates represents the folded offer")

    def test_a_karma_offer_is_covered_from_the_wallet_or_says_how_short(self) -> None:
        graph = self.graph(characters=[character("Babyrasta")], wallet={2: 1000})
        result = graph.cost(self.ref.find("Karma Trinket"), 2)
        self.assertEqual("vendor_buy", result.method)
        self.assertEqual("curated", result.confidence)
        self.assertEqual(2 * 96, result.total, "gold part only; karma from the wallet")
        karma = next(c for c in result.steps[0].children if c.name == "Karma")
        self.assertIn("paid from your wallet (1,000 Karma there)", karma.note)
        self.assertIn("only available during the festival Wintersday", result.blocked)
        short = self.graph(characters=[character("Babyrasta")], wallet={2: 150}).cost(self.ref.find("Karma Trinket"), 2)
        karma = next(c for c in short.steps[0].children if c.name == "Karma")
        self.assertIn("you have 150", karma.note)
        self.assertIn("short of Karma: needs 200, you have 150", karma.blocked)

    def test_a_daily_cap_counts_days_and_names_the_vendor(self) -> None:
        graph = self.graph(characters=[character("Babyrasta")], wallet={2: 100000})
        result = graph.cost(self.ref.find("Karma Trinket"), 12)
        self.assertEqual(3, result.gated_days, "12 purchases at 5 a day")
        self.assertEqual("Karma Trinket at a vendor (name not on record)", result.gated_by)
        self.assertIn("daily cap 5: 3 day(s)", result.steps[0].note)

    def test_an_item_priced_offer_recurses_and_a_total_cap_blocks(self) -> None:
        graph = self.graph(holdings={24: {"materials": 9}}, characters=[character("Babyrasta")])
        result = graph.cost(self.ref.find("Token Trinket"), 2)
        self.assertEqual("vendor_buy", result.method)
        token = next(c for c in result.steps[0].children if c.name == "Token")
        self.assertEqual((6, 6), (token.quantity, token.have))
        three = graph.cost(self.ref.find("Token Trinket"), 3)
        self.assertIn("only 2 purchase(s) per account", three.blocked)

    def test_karma_can_undercut_the_trading_post_when_the_wallet_covers_it(self) -> None:
        # 250 quartz: TP 8000 listed at 400c = 100,000c; the vendor wants 40,000 karma - covered.
        graph = self.graph(characters=[character("Babyrasta")], wallet={2: 50000})
        result = graph.cost(self.ref.find("Quartz Crystal"), 250)
        self.assertEqual("vendor_buy", result.method)
        self.assertEqual(0, result.total)
        self.assertEqual("curated", result.confidence)

    # -- forge ---------------------------------------------------------------------

    def test_a_deterministic_forge_recipe_is_a_route(self) -> None:
        result = self.graph().cost(self.ref.find("Forged Bar"), 4)
        self.assertEqual("forge", result.method)
        self.assertEqual("curated", result.confidence)
        self.assertEqual(4 * (2 * 2 + 400), result.total, "per bar: 2 dust at 2c + 1 quartz at 4s")
        # How many throws is the row's own sentence now, written from runs and
        # what goes in each time; the note is where it happens (block 11,
        # section 7).
        self.assertEqual("Mystic Forge", result.steps[0].note)
        self.assertEqual(4, result.steps[0].runs)
        self.assertIn("Mystic Forge", result.steps[0].where)

    def test_a_random_forge_recipe_carries_its_full_outcome_distribution(self) -> None:
        distribution = self.research.get(22, 1)
        self.assertIsNotNone(distribution)
        self.assertEqual(8, distribution.attempts)
        self.assertAlmostEqual(0.25, distribution.success_probability)
        result = self.graph().cost(self.ref.find("Lucky Clover"), 2)
        self.assertEqual("forge", result.method)
        self.assertEqual("estimated", result.confidence)
        self.assertEqual(8 * 400, result.total, "8 expected attempts, one quartz each, bought")
        self.assertIn("about 25% per attempt (8 recorded attempts)", result.steps[0].note)
        self.assertIn("expect about 8 attempts for 2 success(es)", result.steps[0].note)
        quartz_in = result.steps[0].children[0]
        self.assertEqual(8, quartz_in.quantity, "ingredients are costed for the expected attempts")
        # 6 of 8 attempts fail and hand back a quartz each: 6 quartz, valued walking the buy orders.
        self.assertEqual(6 * net_after_fees(300), result.recovered)
        self.assertEqual(8 * 400 - 6 * net_after_fees(300), result.economic, "true cost nets the failures off")
        back = next(c for c in result.steps[0].children if c.kind == "recovered")
        self.assertEqual(("Quartz Crystal", 6), (back.name, back.quantity))
        self.assertIn("failed attempts return materials worth about", result.steps[0].note)
        self.assertEqual({"clover", "quartz"}, {o.slug for o in distribution.outcomes},
                         "an outcome no contributor ever recorded is not part of the distribution")
        self.assertEqual(1, len(self.curated.forge_recipes(22)), "the 'Average' pseudo-recipe is skipped")

    def test_a_recovered_value_can_make_forging_the_cheapest_route(self) -> None:
        # Buying the clover is impossible (bound); the forge's true cost is what ranks it.
        result = self.graph().cost(self.ref.find("Lucky Clover"), 2)
        self.assertLess(result.economic, result.total)

    def test_a_festival_only_offer_is_blocked_not_recommended(self) -> None:
        # Karma Trinket's only offer requires the Wintersday festival: blocked, with the requirement.
        graph = self.graph(characters=[character("Babyrasta")], wallet={2: 100000})
        result = graph.cost(self.ref.find("Karma Trinket"), 1)
        self.assertEqual("vendor_buy", result.method, "still the only route")
        self.assertIn("only available during the festival Wintersday", result.blocked)

    def test_a_loop_says_it_is_a_loop(self) -> None:
        # Forged Bar via a forge recipe that needs a Forged Bar: the inner need is a loop.
        conn = sqlite3.connect(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        conn.execute("INSERT INTO Recipe VALUES (9, 'Forged Bar promotion', 21, 2, 1)")
        conn.execute("INSERT INTO Ingredient VALUES (9, 9, 21, 'Forged Bar', 1, 1)")
        conn.commit(); conn.close()
        self.curated = MysticCraftingData.load(self.root / "reference")
        result = self.graph().cost(self.ref.find("Forged Bar"), 1)
        promotion = next(a for a in result.alternatives if "promotion" not in a.note and a.children and a.children[0].name == "Forged Bar")
        self.assertIn("a loop", promotion.children[0].note)

    def test_a_random_forge_recipe_without_research_is_unknown(self) -> None:
        self.research = ForgeResearch({})
        result = self.graph().cost(self.ref.find("Lucky Clover"), 1)
        self.assertEqual("unknown", result.confidence)
        self.assertIn("no research on record - cannot price it", result.steps[0].note)

    def test_an_unresolved_forge_ingredient_is_unknown_not_free(self) -> None:
        result = self.graph().cost(self.ref.find("Mystery Box"), 1)
        self.assertEqual("unknown", result.confidence)
        self.assertIsNone(result.total)
        self.assertIn("could not resolve", result.steps[0].children[0].note)

    def test_without_the_database_nothing_changes_but_the_hint(self) -> None:
        graph = Graph(self.ref, self.market, None, curated=None, places=self.places)
        result = graph.cost(self.ref.find("Forged Bar"), 1)
        self.assertEqual("unknown", result.method)
        self.assertIn("refresh mysticcrafting", result.steps[0].note)

    def test_strip_wiki(self) -> None:
        self.assertEqual("after Chapter 5 of the personal story",
                         strip_wiki("after [[Personal story#Chapter V|Chapter 5]] of the [[personal story]]"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
