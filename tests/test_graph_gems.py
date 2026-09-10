"""The gem exchange edge, opportunity cost through every edge, unknown owned
inputs, and routes that pay for themselves."""

from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import unittest

from compass.account import AccountState
from compass.archive import SnapshotWriter
from compass.graph import DropResearch, Graph, MarketData, MysticCraftingData, ReferenceData, net_after_fees

from tests.compass_support import temp_root
from tests.test_graph import BOOKS, ITEMS, NOW, PRICES, RECIPES, build_world, write_jsonl
from tests.test_graph_account import character, write_account
from tests.test_graph_curated import CURATED_ITEMS, build_mystic_db
from tests.test_graph_drops import CHARGED_PAGE, DROP_ITEMS, write_odds, write_pages

CURATED_SACK = {
    "item": "Charged Sack",
    "source": "a published odds table",
    "requires": [{"item": "Box Key", "per_opening": 1}],
    "guaranteed": [{"item": "Quartz Crystal", "quantity": 2, "expected_per_chest": 2, "text": "Guaranteed Quartz 100%"}],
    "pools": {"A": [{"item": "Dusty Ingot", "quantity": 1, "pct": 50, "text": "Dusty Ingot 50%"}]},
    "fifth_slot": [],
}

INGOT_PAGE = """{{SDRH | manual totals = yes
| Charged Quartz Crystal | s1 = Charged
| Dusty Ingot | s2 = Ingot
}}
{{SDRL | Total = 100 | Charged = 50 | Ingot = 100 | [[User:A|A]] }}
"""


def write_exchange(root, *, when=None) -> None:  # type: ignore[no-untyped-def]
    when = when or NOW - _dt.timedelta(minutes=2)
    writer = SnapshotWriter.start(root / "archive" / "market", "exchange", "e" * 32, when)
    writer.write_header({"kind": "exchange", "started_at": when.isoformat()})
    writer.write_rows([
        {"direction": "coins_to_gems", "quantity_in": 100000, "coins_per_gem": 3000, "quantity_out": 33},
        {"direction": "coins_to_gems", "quantity_in": 1000000, "coins_per_gem": 2900, "quantity_out": 344},
        {"direction": "gems_to_coins", "quantity_in": 100, "coins_per_gem": 2500, "quantity_out": 250000},
        {"direction": "gems_to_coins", "quantity_in": 1000, "coins_per_gem": 2600, "quantity_out": 2600000},
    ])
    writer.finish({"records": 4})


class ExchangeLoaderTests(unittest.TestCase):
    def test_the_ladder_is_read_and_used_by_amount(self) -> None:
        root = temp_root()
        _, market = build_world(root)
        self.assertIsNone(market.exchange)
        write_exchange(root)
        market = MarketData.load(root / "archive")
        exchange = market.exchange
        self.assertIsNotNone(exchange)
        self.assertEqual(50 * 2500, exchange.coins_for_gems(50), "below the first rung uses the first rung")
        self.assertEqual(1500 * 2600, exchange.coins_for_gems(1500), "the rung below the amount")
        self.assertEqual(20 * 3000, exchange.coins_to_buy_gems(20), "the cheapest purchase that covers it")
        self.assertEqual(200 * 2900, exchange.coins_to_buy_gems(200))
        self.assertEqual(2900, exchange.buy_rate(200))
        self.assertIsNotNone(market.ages(NOW)["exchange_minutes"])


class GemEdgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self._saved = (dict(PRICES), dict(BOOKS))
        PRICES[31] = (1000, 100, 1200, 100)
        BOOKS[31] = ([(1000, 100)], [(1200, 100)])
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + CURATED_ITEMS + DROP_ITEMS)
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES)
        write_jsonl(self.root / "reference" / "api-currencies" / "currencies.jsonl", "currencies",
                    [{"id": 1, "name": "Coin"}, {"id": 2, "name": "Karma"}, {"id": 4, "name": "Gem"}, {"id": 61, "name": "Research Note"}])
        write_pages(self.root, {"Charged Sack/Drop rate": CHARGED_PAGE})
        write_odds(self.root, "Guaranteed Quartz 100% Dusty Ingot 50%")
        self.curated_path = self.root / "black_lion_chest.json"
        self.curated_path.write_text(json.dumps(CURATED_SACK), encoding="utf-8")
        db = build_mystic_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        conn = sqlite3.connect(db)
        conn.execute("INSERT INTO Vendor VALUES (?,?,?,?,?,?)", (8, "Gem Store", 0, "Current", '[]', '{"X":0.0,"Y":0.0}'))
        conn.execute("INSERT INTO VendorSellsItem VALUES (?,?,?,?,?,?,?,?,?,?,?)", (21, 34, 1, 8, "", None, None, None, None, 0, "Current"))
        conn.execute("INSERT INTO VendorSellsItemCost VALUES (?,?,?,?,?)", (31, 21, 4, 0, 125))     # a Box Key for 125 gems
        conn.commit(); conn.close()
        self.ref = ReferenceData.load(self.root / "reference")
        self.curated = MysticCraftingData.load(self.root / "reference")
        self.drops = DropResearch.load(self.root / "reference", self.ref.items, self.ref.currencies, self.curated_path)

    def tearDown(self) -> None:
        PRICES.clear(); PRICES.update(self._saved[0])
        BOOKS.clear(); BOOKS.update(self._saved[1])

    def graph(self, wallet=None, holdings=None, journal=None):  # type: ignore[no-untyped-def]
        market = MarketData.load(self.root / "archive")
        account = None
        if wallet is not None or holdings is not None:
            write_account(self.root, characters=[character("Babyrasta")], wallet=wallet or {}, holdings=holdings)
            account = AccountState.load(self.root / "archive")
        return Graph(self.ref, market, account, curated=self.curated, drops=self.drops, journal=journal)

    def test_gems_are_bought_with_gold_at_the_recorded_rate(self) -> None:
        graph = self.graph()
        key = graph.cost(self.ref.find("Box Key"), 2)
        self.assertEqual("unknown", key.confidence, "no exchange snapshot yet")
        self.assertIn("gem exchange rate has not been recorded", key.steps[0].children[0].note)
        write_exchange(self.root)
        graph = self.graph()
        key = graph.cost(self.ref.find("Box Key"), 2)
        self.assertEqual("vendor_buy", key.method)
        self.assertEqual(250 * 2900, key.total, "250 gems at the rung that covers them")
        self.assertIn("buy 250 with gold at 29s 00c per gem", key.steps[0].children[0].note)

    def test_gems_in_the_wallet_are_worth_gold_and_count_as_opportunity(self) -> None:
        write_exchange(self.root)
        graph = self.graph(wallet={4: 100})
        key = graph.cost(self.ref.find("Box Key"), 1)
        self.assertEqual(25 * 3000, key.total, "100 from the wallet, 25 bought at the small rung")
        self.assertEqual(100 * 2500, key.opportunity, "the wallet gems would sell for gold")
        gem_step = key.steps[0].children[0]
        self.assertIn("100 from your wallet (100 there), worth about 25g 00s 00c if sold for gold", gem_step.note)

    def test_a_key_is_worth_what_opening_yields_net_of_the_container(self) -> None:
        write_exchange(self.root)
        graph = self.graph()
        key = graph.value(self.ref.find("Box Key"), 2)
        opened = 4 * net_after_fees(300) + 1 * net_after_fees(2500)     # 2 quartz + 0.5 ingot per sack, two sacks
        self.assertEqual("use", key.method)
        self.assertEqual(opened - 2 * 1200, key.total)
        self.assertIn("opens 2x Charged Sack bought at 12s 00c each", key.recommendation)
        have, phrase = graph._opportunity(self.ref.find("Box Key"), 2)
        self.assertEqual(key.total, have)
        self.assertTrue(phrase.endswith("if used"), phrase)

    def test_an_untradable_key_is_priced_through_the_gem_store_when_valuing_the_container(self) -> None:
        write_exchange(self.root)
        graph = self.graph()
        sack = graph.value(self.ref.find("Charged Sack"), 2)
        self.assertEqual("tp_sell", sack.method, "two keys at 125 gems each cost far more than the contents")
        opened = 4 * net_after_fees(300) + 1 * net_after_fees(2500)
        self.assertEqual(opened - 250 * 2900, sack.opened.total)
        self.assertTrue(sack.opened.usable)
        self.assertIn("250 gems = 72g 50s 00c at the recorded rate", sack.opened.key_steps[0].note)
        self.assertTrue(any(n.startswith("opening would lose about") for n in sack.notes), sack.notes)

    def test_an_owned_input_of_unknown_value_makes_the_route_unknown(self) -> None:
        root = temp_root()
        ref, _ = build_world(root, book_missing=[4])
        write_account(root, characters=[character("Babyrasta", Weaponsmith=500)], holdings={4: {"materials": 2}})
        graph = Graph(ref, MarketData.load(root / "archive"), AccountState.load(root / "archive"))
        sword = graph.cost(ref.find("Dusty Sword"), 1)
        craft = next(s for s in [sword.steps[0], *sword.alternatives] if s.kind == "craft")
        self.assertEqual("unknown", craft.confidence, "the two owned ingots have no known value")
        self.assertIsNone(craft.total)
        ingot = next(c for c in craft.children if c.name == "Dusty Ingot")
        self.assertIn("value unknown", ingot.note)
        self.assertEqual("tp_buy", sword.method, "the unknown route cannot rank first")

    def test_a_route_that_pays_for_itself_is_worded_and_journaled(self) -> None:
        write_pages(self.root, {"Charged Sack/Drop rate": INGOT_PAGE})
        self.curated_path.write_text("{}", encoding="utf-8")
        self.drops = DropResearch.load(self.root / "reference", self.ref.items, self.ref.currencies, self.curated_path)
        journal = self.root / "state" / "graph" / "pays-for-itself.jsonl"
        graph = self.graph(journal=journal)
        result = graph.cost(self.ref.find("Charged Quartz Crystal"), 1)
        self.assertEqual("open", result.method)
        self.assertEqual(2 * 1200, result.total)
        self.assertEqual(2 * net_after_fees(2500), result.recovered, "two ingots come back and sell")
        self.assertTrue(result.pays_for_itself)
        self.assertEqual(2 * 1200 - 2 * net_after_fees(2500), result.economic)
        lines = [json.loads(l) for l in journal.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(1, len(lines))
        self.assertEqual(("Charged Quartz Crystal", 1, "open"), (lines[0]["name"], lines[0]["quantity"], lines[0]["method"]))
        self.assertLess(lines[0]["economic"], 0)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
