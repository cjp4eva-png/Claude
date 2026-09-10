"""Containers: the ``open`` edge from the wiki's drop-rate pages and the curated
Black Lion table, redemption of account-bound tokens, and opening as a cost route."""

from __future__ import annotations

import json
import sqlite3
import unittest
from pathlib import Path

from compass.graph import DropResearch, Graph, MysticCraftingData, ReferenceData, net_after_fees
from compass.graph.drops import GEAR_NOTE, UNLOCK_NOTE, parse_contents_tables
from compass.graph.research import parse_research_tables

from tests import test_graph
from tests.compass_support import temp_root
from tests.test_graph import BOOKS, ITEMS, PRICES, RECIPES, build_world, write_jsonl
from tests.test_graph_curated import CURATED_ITEMS, build_mystic_db

DROP_ITEMS = [
    {"id": 30, "name": "Moldy Sack", "type": "Container", "rarity": "Basic", "level": 0, "vendor_value": 0, "flags": ["AccountBound", "NoSell"]},
    {"id": 31, "name": "Charged Sack", "type": "Container", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 32, "name": "Guaranteed Wardrobe Unlock", "type": "Consumable", "rarity": "Rare", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
    {"id": 33, "name": "Locked Box", "type": "Container", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": ["AccountBound", "NoSell"]},
    {"id": 34, "name": "Box Key", "type": "Gizmo", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": ["AccountBound", "NoSell"]},
    {"id": 35, "name": "Research Sack", "type": "Container", "rarity": "Basic", "level": 0, "vendor_value": 0, "flags": ["AccountBound", "NoSell"]},
]

MOLDY_PAGE = """{{TOCright}}{{Individual contents header}}
== Drops ==
=== below level 80 ===
{| {{STDT}}
|-
! colspan="6" | [[Moldy Sack]] - item #30 !! by !! sig
|-
| 2 {{item icon|Quartz Crystal}} || {{token|Pile of Dust|5}} || {{coin|150}} || {{no}} || {{e}}40 || Someone 2020-01-01
|}
=== level 80 ===
{| {{STDT}}
|-
! colspan="6" | [[Moldy Sack]] - item #30 !! by !! sig
|-
| 3 {{item icon|Quartz Crystal}} || {{token|Pile of Dust|10}} || {{coin|200}} || mw80 {{item icon|Iron Rifle}} || {{e}}80 || Someone 2020-01-02
|-
| {{item icon|Quartz Crystal}} || {{no}} || {{coin|100}} || X {{item icon|Dusty Ingot}} || {{item icon|Guaranteed Wardrobe Unlock}} || {{r}}80 || Someone 2020-01-03
|-
| Total || 4 {{item icon|Quartz Crystal}} || {{token|Pile of Dust|10}} || {{coin|300}} || || ||
|}
== Result ==
{| {{STDT}}
|-
| {{coin|999999}} || average
|}
"""

RESEARCH_PAGE = """{{SDRH | manual totals = yes
| Quartz Crystal | s1 = Quartz Crystal
| Coin | s2 = Coin
}}
<!-- Data starts here. -->
{{SDRL | Total = 60 | Quartz Crystal = 18 | Coin = 3000 | [[User:A|A]] }}
{{SDRL | Total = 40 | Quartz Crystal = 12 | Coin = 2000 | [[User:B|B]] }}
"""

CHARGED_PAGE = """{{SDRH | manual totals = yes
| Charged Quartz Crystal | s1 = Charged
| Pile of Dust | s2 = Dust
}}
{{SDRL | Total = 200 | Charged = 100 | Dust = 400 | [[User:A|A]] }}
"""

LOCKED_PAGE = """{{SDRH | manual totals = yes | Quartz Crystal }}
{{SDRL | Total = 10 | Quartz Crystal = 20 | [[User:A|A]] }}
"""

ARCHIVE_PAGE = """{{SDRH | manual totals = yes | Quartz Crystal }}
{{SDRL | Total = 1000 | Quartz Crystal = 9000 | [[User:A|A]] }}
"""

CURATED_BOX = {
    "item": "Locked Box",
    "source": "a published odds table",
    "requires": [{"item": "Box Key", "per_opening": 1}],
    "guaranteed": [{"item": "Quartz Crystal", "quantity": 2, "expected_per_chest": 2, "text": "Guaranteed Quartz 100%"}],
    "pools": {"A": [{"item": "Dusty Ingot", "quantity": 1, "pct": 50, "text": "Dusty Ingot 50%"}]},
    "fifth_slot": [{"name": "the Rotating Thing", "pct": 10, "text": "Rotating Thing 10%", "note": "not on record"}],
}


def write_pages(root: Path, pages: dict[str, str]) -> None:
    write_jsonl(root / "reference" / "wiki-drop-rates" / "drop-rates.jsonl", "Category:Drop rates",
                [{"title": title, "wikitext": text} for title, text in pages.items()])


def write_odds(root: Path, text: str) -> None:
    path = root / "reference" / "blacklion-odds" / "disclosure-of-odds.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"sections": [{"heading": "Odds Table", "text": text}]}), encoding="utf-8")


class ParserTests(unittest.TestCase):
    def test_contents_tables_use_level_80_rows_and_skip_summaries(self) -> None:
        tables = parse_contents_tables(MOLDY_PAGE)
        self.assertEqual(["below level 80", "level 80"], [t.section for t in tables], "the Result table is a summary")
        table = tables[1]
        self.assertEqual(30, table.item_id)
        self.assertEqual(2, table.rows, "the Total row is not an opening")
        self.assertEqual(4.0, table.items["Quartz Crystal"])
        self.assertEqual(10.0, table.tokens["Pile of Dust"])
        self.assertEqual(300, table.coin)
        self.assertEqual({"masterwork": 1}, table.gear)
        self.assertEqual(1.0, table.items["Dusty Ingot"])
        self.assertEqual(1, table.unknown_amounts)

    def test_research_tables_keep_spaced_aliases_and_totals(self) -> None:
        table = parse_research_tables(RESEARCH_PAGE)[0]
        self.assertEqual({"Quartz Crystal": "Quartz Crystal", "Coin": "Coin"}, table.slots)
        self.assertEqual(100, table.attempts)
        self.assertEqual(0.3, table.probability("Quartz Crystal"))


class DropResearchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + CURATED_ITEMS + DROP_ITEMS)
        write_pages(self.root, {
            "Moldy Sack/Drop rate": MOLDY_PAGE,
            "Moldy Sack/Drop rate/Archive 2019": ARCHIVE_PAGE,
            "Research Sack/Drop rate": RESEARCH_PAGE,
            "Charged Sack/Drop rate": CHARGED_PAGE,
            "Locked Box/Drop rate": LOCKED_PAGE,
            "Cryptic World Chest/Drop rate": LOCKED_PAGE,
        })
        self.ref = ReferenceData.load(self.root / "reference")
        self.curated_path = self.root / "black_lion_chest.json"
        self.curated_path.write_text(json.dumps(CURATED_BOX), encoding="utf-8")

    def load(self) -> DropResearch:
        return DropResearch.load(self.root / "reference", self.ref.items, self.ref.currencies, self.curated_path)

    def test_pages_map_to_items_and_archives_are_ignored(self) -> None:
        drops = self.load()
        moldy = drops.get(30)
        self.assertIsNotNone(moldy)
        self.assertEqual(2.0, moldy.expected(1), "level-80 rows only: (3 + 1) quartz over 2 openings")
        self.assertEqual(2, moldy.openings)
        self.assertEqual("level-80 openings only", moldy.level_note)
        kinds = {(c.kind, c.name): round(c.expected, 3) for c in moldy.contents}
        self.assertEqual(5.0, kinds[("item", "Pile of Dust")])
        self.assertEqual(150.0, kinds[("coin", "coin")])
        self.assertEqual(0.5, kinds[("gear", "a random masterwork piece of gear")])
        self.assertEqual(0.5, kinds[("item", "Guaranteed Wardrobe Unlock")])
        self.assertIn(UNLOCK_NOTE, [c.note for c in moldy.contents if c.name == "Guaranteed Wardrobe Unlock"])
        research = drops.get(35)
        self.assertEqual(100, research.openings)
        self.assertAlmostEqual(0.3, research.expected(1))
        self.assertEqual([50.0], [c.expected for c in research.contents if c.kind == "coin"])
        self.assertEqual([(31, 0.5)], [(d.container_id, e) for d, e in drops.containers_for(2)])
        self.assertIsNone(next((d for d in drops._by_container.values() if "Cryptic" in d.source), None),
                          "a world chest that is not an item maps to nothing")

    def test_the_curated_table_is_admitted_only_when_the_odds_page_agrees(self) -> None:
        write_odds(self.root, "Guaranteed Quartz 100% Dusty Ingot 50% Rotating Thing 10%")
        box = self.load().get(33)
        self.assertEqual("confirmed", box.confidence)
        self.assertEqual(((34, 1),), box.requires)
        self.assertEqual(2.0, box.expected(1))
        self.assertEqual(0.5, box.expected(4))
        self.assertEqual([("unknown", 0.1)], [(c.kind, round(c.expected, 3)) for c in box.contents if c.kind == "unknown"])
        write_odds(self.root, "Guaranteed Quartz 100% Dusty Ingot 40% Rotating Thing 10%")
        box = self.load().get(33)
        self.assertEqual("estimated", box.confidence, "falls back to the wiki page")
        self.assertEqual(2.0, box.expected(1))
        self.assertIn("no longer says 'Dusty Ingot 50%'", box.notes[0])


class GraphContainerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self._saved = (dict(PRICES), dict(BOOKS))
        PRICES[31] = (1000, 100, 1200, 100)
        BOOKS[31] = ([(1000, 100)], [(1200, 100)])
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + CURATED_ITEMS + DROP_ITEMS)
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES)
        write_pages(self.root, {
            "Moldy Sack/Drop rate": MOLDY_PAGE,
            "Research Sack/Drop rate": RESEARCH_PAGE,
            "Charged Sack/Drop rate": CHARGED_PAGE,
            "Locked Box/Drop rate": LOCKED_PAGE,
        })
        write_odds(self.root, "Guaranteed Quartz 100% Dusty Ingot 50% Rotating Thing 10%")
        curated_path = self.root / "black_lion_chest.json"
        curated_path.write_text(json.dumps(CURATED_BOX), encoding="utf-8")
        db = build_mystic_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        conn = sqlite3.connect(db)
        conn.execute("INSERT INTO Vendor VALUES (?,?,?,?,?,?)", (7, "Sword Trader", 0, "Current", '["Lion\'s Arch"]', '{"X":0.0,"Y":0.0}'))
        conn.execute("INSERT INTO VendorSellsItem VALUES (?,?,?,?,?,?,?,?,?,?,?)", (20, 5, 1, 7, "", None, None, None, None, 0, "Current"))
        conn.execute("INSERT INTO VendorSellsItemCost VALUES (?,?,?,?,?)", (30, 20, 0, 24, 2))     # a Dusty Sword for 2 Tokens
        conn.commit(); conn.close()
        self.ref = ReferenceData.load(self.root / "reference")
        self.curated = MysticCraftingData.load(self.root / "reference")
        self.drops = DropResearch.load(self.root / "reference", self.ref.items, self.ref.currencies, curated_path)
        self.graph = Graph(self.ref, self.market, curated=self.curated, drops=self.drops)

    def tearDown(self) -> None:
        PRICES.clear(); PRICES.update(self._saved[0])
        BOOKS.clear(); BOOKS.update(self._saved[1])

    def test_a_bound_container_is_worth_its_expected_contents(self) -> None:
        result = self.graph.value(self.ref.find("Moldy Sack"), 10)
        quartz = 20 * net_after_fees(300)          # 2 per opening, sold into the 300c tier
        ingot = 5 * net_after_fees(2500)           # the "X" amounts count as 1 each: 0.5 per opening
        coin = 10 * 150
        self.assertEqual("open", result.method)
        self.assertEqual(quartz + ingot + coin, result.total, "dust nets to nothing after the minimum fees")
        self.assertEqual("estimated", result.confidence)
        self.assertTrue(result.recommendation.startswith("Open them: contents worth about"))
        self.assertIn("2 recorded openings", result.opened.source)
        unpriced = " ".join(result.opened.unpriced)
        self.assertIn(GEAR_NOTE, unpriced)
        self.assertIn(UNLOCK_NOTE, unpriced)
        self.assertEqual(["unsellable"], [s.kind for s in result.alternatives])

    def test_selling_wins_when_the_contents_are_worth_less(self) -> None:
        result = self.graph.value(self.ref.find("Charged Sack"), 4)
        self.assertEqual("tp_sell", result.method)
        self.assertEqual(4 * net_after_fees(1000), result.total)
        self.assertIsNotNone(result.opened)
        self.assertEqual(0, result.opened.total, "charged quartz is bound with no vendor value; dust nets to nothing")
        self.assertTrue(any("keep it closed" in n for n in result.notes))

    def test_an_account_bound_token_is_valued_through_what_it_buys(self) -> None:
        token = self.ref.find("Token")
        four = self.graph.value(token, 4)
        self.assertEqual("redeem", four.method)
        self.assertEqual(2 * net_after_fees(90000), four.total, "two swords, sold into the two 90,000c buy orders")
        self.assertIn("buy 2x Dusty Sword for 4 Token at Sword Trader", four.recommendation)
        one = self.graph.value(token, 1)
        self.assertEqual(net_after_fees(90000) // 2, one.total, "fewer tokens than one purchase scale it")
        self.assertIn("scaled to 1 of the 2 needed", one.steps[0].note)

    def test_a_key_that_cannot_be_priced_keeps_the_open_value_from_standing(self) -> None:
        result = self.graph.value(self.ref.find("Locked Box"), 2)
        self.assertEqual("unsellable", result.method)
        self.assertEqual(0, result.total)
        self.assertFalse(result.opened.usable)
        self.assertEqual(4 * net_after_fees(300) + 1 * net_after_fees(2500), result.opened.total)
        self.assertTrue(any("before keys" in n for n in result.notes), result.notes)
        self.assertIn("2 Box Key", result.opened.blocking[0])

    def test_opening_a_bought_container_is_a_cost_route(self) -> None:
        result = self.graph.cost(self.ref.find("Charged Quartz Crystal"), 1)
        self.assertEqual("open", result.method)
        self.assertEqual(2 * 1200, result.total, "0.5 per opening -> 2 sacks off the sell listings")
        self.assertIn("open 2x Charged Sack: about 0.5 per opening (200 recorded openings)", result.steps[0].note)
        self.assertEqual("tp_buy", result.steps[0].children[0].kind)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
