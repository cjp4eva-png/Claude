"""Currency valuation: passes until stable, ladders with routes, dead ends, overrides,
and the currency step reading the ladder from the bottom up."""

from __future__ import annotations

import json
import sqlite3
import unittest

from compass.account import AccountState
from compass.graph import Graph, MarketData, MysticCraftingData, ReferenceData, net_after_fees
from compass.graph.currencies import CurrencyRate, CurrencyRates, Rung, derive, describe

from tests.compass_support import temp_root
from tests.test_graph import BOOKS, ITEMS, PRICES, RECIPES, build_world, write_jsonl
from tests.test_graph_account import character, write_account
from tests.test_graph_curated import CURATED_ITEMS, build_mystic_db
from tests.test_graph_gems import write_exchange

CURRENCIES = [{"id": 1, "name": "Coin"}, {"id": 2, "name": "Karma"}, {"id": 4, "name": "Gem"}, {"id": 15, "name": "Badge of Honor"},
              {"id": 23, "name": "Spirit Shard"}, {"id": 45, "name": "Volatile Magic"}, {"id": 61, "name": "Research Note"}]

MORE_ITEMS = [
    {"id": 60, "name": "Bead", "type": "CraftingMaterial", "rarity": "Basic", "level": 0, "vendor_value": 0, "flags": ["AccountBound", "NoSell"]},
]


class LadderTests(unittest.TestCase):
    def test_value_of_reads_the_ladder_from_the_bottom_up(self) -> None:
        rate = CurrencyRate(2, "Karma", "derived", [Rung(1000, 1000, 2000, ("a",)), Rung(10000, 10000, 11000, ("b",)),
                                                    Rung(100000, 50000, 31000, ("c",))])
        self.assertEqual(1000, rate.value_of(500), "the first 500 earn at the best rate")
        self.assertEqual(2000, rate.value_of(1000))
        self.assertEqual(6500, rate.value_of(5500), "between rungs: the rung's marginal rate")
        self.assertEqual(31000, rate.value_of(50000))
        self.assertIsNone(rate.value_of(60000), "beyond what can be spent today the value is unknown, never extrapolated")
        self.assertEqual(50000, rate.capacity)
        self.assertEqual((50000, 31000), rate.spend(60000))
        self.assertEqual((500, 1000), rate.spend(500))
        self.assertIsNone(CurrencyRate(3, "Laurel", "unknown").value_of(10))
        line = describe(rate, 60000)[0]
        self.assertIn("worth about 3g 10s 00c spent today; only 50,000 of the 60,000 can be spent today through priced routes, the rest is unknown", line)

    def test_rates_round_trip_through_the_file(self) -> None:
        root = temp_root()
        rates = CurrencyRates({2: CurrencyRate(2, "Karma", "derived", [Rung(1000, 1000, 2000, ("x",))], []),
                               3: CurrencyRate(3, "Laurel", "unknown", [], ["needs 1 Thing (no price)"])}, "2026-09-11T09:00:00+00:00")
        path = rates.save(root / "state" / "graph" / "currency-rates.json")
        again = CurrencyRates.load(path)
        self.assertEqual(2000, again.value_of(2, 1000))
        self.assertEqual(["needs 1 Thing (no price)"], again.get(3).waiting)
        self.assertIn("unknown - no priced route", describe(again.get(3))[1])


class DeriveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + CURATED_ITEMS + MORE_ITEMS)
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES + [
            # 5 beads -> 1 Dusty Sword (Weaponsmith 400): the "beads into weapons" route
            {"id": 200, "type": "Sword", "output_item_id": 5, "output_item_count": 1, "time_to_craft_ms": 1000,
             "disciplines": ["Weaponsmith"], "min_rating": 400, "flags": ["AutoLearned"], "ingredients": [{"type": "Item", "id": 60, "count": 5}]},
        ])
        write_jsonl(self.root / "reference" / "api-currencies" / "currencies.jsonl", "currencies", CURRENCIES)
        write_exchange(self.root)
        db = build_mystic_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        conn = sqlite3.connect(db)
        conn.execute("INSERT INTO Vendor VALUES (?,?,?,?,?,?)", (9, "Karma Merchant", 0, "Current", '["Queensdale"]', '{"X":0.0,"Y":0.0}'))
        conn.executemany("INSERT INTO VendorSellsItem VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
            (40, 60, 1, 9, "", None, None, None, None, 0, "Current"),       # Bead for 100 karma (bound; worth it crafted)
            (41, 1, 10, 9, "", None, None, None, None, 0, "Current"),       # 10 Quartz for 5,000 karma
            (42, 4, 1, 9, "", None, None, 2, None, 0, "Current"),          # Dusty Ingot for 200 karma, capped at 2 per account
            (43, 4, 1, 9, "", None, None, None, None, 0, "Current"),       # Dusty Ingot for 10 badges + 5 karma (mixed)
            (44, 25, 1, 9, "", None, None, None, None, 0, "Current"),      # Token Trinket (worthless) for 10 spirit shards
            (45, 5, 1, 9, "", None, None, None, None, 0, "Current"),       # Dusty Sword for 100 volatile magic + 1 Legendary Gift (no price)
        ])
        conn.executemany("INSERT INTO VendorSellsItemCost VALUES (?,?,?,?,?)", [
            (60, 40, 2, 0, 100), (61, 41, 2, 0, 5000), (62, 42, 2, 0, 200),
            (63, 43, 15, 0, 10), (64, 43, 2, 0, 5),
            (65, 44, 23, 0, 10),
            (66, 45, 45, 0, 100), (67, 45, 0, 7, 1),
        ])
        # an offer whose item the database could not resolve (NULL item): paid in karma, must be skipped
        conn.execute("INSERT INTO VendorSellsItem VALUES (?,?,?,?,?,?,?,?,?,?,?)", (46, None, 1, 9, "", None, None, None, None, 0, "Current"))
        conn.execute("INSERT INTO VendorSellsItemCost VALUES (?,?,?,?,?)", (68, 46, 2, 0, 10))
        conn.commit(); conn.close()
        self.ref = ReferenceData.load(self.root / "reference")
        self.curated = MysticCraftingData.load(self.root / "reference")

    def graph(self, **kw):  # type: ignore[no-untyped-def]
        write_account(self.root, characters=[character("Babyrasta", Weaponsmith=500)], wallet={2: 20000, 15: 100, 23: 50, 45: 1000})
        return Graph(self.ref, MarketData.load(self.root / "archive"), AccountState.load(self.root / "archive"), curated=self.curated, **kw)

    def test_passes_rate_karma_then_badges_and_log_the_dead_ends(self) -> None:
        graph = self.graph()
        _, rates = derive(graph, ladder=(1000, 10000, 100000))
        karma = rates.get(2)
        self.assertTrue(karma.known)
        # 1,000 karma: beads crafted into swords net the most per karma; the sword book only takes two,
        # so the 10,000 rung earns less per karma (quantity-aware) and the capped ingot offer joins in.
        first, second = karma.rungs[0], karma.rungs[1]
        self.assertEqual(1000, first.spent)
        self.assertIn("10x Bead for 1,000 Karma at Karma Merchant", first.routes[0])
        self.assertIn("crafted", first.routes[0])
        self.assertLess(second.rate, first.rate)
        self.assertTrue(any("Dusty Ingot" in r and "(2 per account)" in r for r in second.routes), second.routes)
        badges = rates.get(15)
        self.assertTrue(badges.known, "the mixed badges+karma offer resolves once karma is rated")
        self.assertIn("plus 250 Karma", badges.rungs[0].routes[0], "50 ingots need 5 karma each, netted off at the derived rate")
        shards = rates.get(23)
        self.assertFalse(shards.known)
        self.assertIn("unknown - no priced route", describe(shards)[1])
        magic = rates.get(45)
        self.assertFalse(magic.known)
        self.assertIn("needs Legendary Gift (no price): 1 offer(s), e.g. Dusty Sword for 100", magic.waiting[0])
        gem = rates.get(4)
        self.assertEqual("exchange", gem.source)
        self.assertEqual(1000 * 2600, gem.rungs[0].value)

    def test_a_rated_currency_prices_a_vendor_step_and_a_short_wallet_blocks(self) -> None:
        _, rates = derive(self.graph(), ladder=(1000, 10000, 100000))
        graph = self.graph(currency_rates=rates)
        quartz = graph.cost(self.ref.find("Quartz Crystal"), 10)
        vendor = next(s for s in [quartz.steps[0], *quartz.alternatives]
                      if s.kind == "vendor_buy" and any(c.name == "Karma" and c.quantity == 5000 for c in s.children))
        karma = next(c for c in vendor.children if c.name == "Karma")
        self.assertIsNone(karma.blocked)
        self.assertEqual(rates.value_of(2, 5000), karma.opportunity, "what the first 5,000 karma would have earned")
        self.assertIn("would have earned about", karma.note)
        big = graph.cost(self.ref.find("Quartz Crystal"), 100)
        vendor = next(s for s in [big.steps[0], *big.alternatives]
                      if s.kind == "vendor_buy" and any(c.name == "Karma" and c.quantity == 50000 for c in s.children))
        self.assertIn("short of Karma", vendor.blocked)

    def test_an_override_wins_and_an_unrated_currency_stays_unknown(self) -> None:
        graph = self.graph(currency_overrides={"Karma": 0.5})
        copper, source = graph._currency_price(2, 1000)
        self.assertEqual((500, "manual override in settings"), (copper, source))
        self.assertEqual((None, "no gold value on record"), graph._currency_price(23, 10))
        _, rates = derive(graph, ladder=(1000,))
        self.assertEqual("override", rates.get(2).source)
        self.assertEqual(500, rates.get(2).rungs[0].value)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
