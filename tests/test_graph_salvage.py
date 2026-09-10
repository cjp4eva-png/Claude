"""Salvage: the four wiki page shapes, the kit table, salvaging as a value and as a cost route."""

from __future__ import annotations

import json
import unittest

from compass.graph import DropResearch, Graph, MarketData, MysticCraftingData, ReferenceData, SalvageResearch, net_after_fees

from tests.compass_support import temp_root
from tests.test_graph import BOOKS, ITEMS, PRICES, RECIPES, build_world, write_jsonl
from tests.test_graph_curated import CURATED_ITEMS, build_mystic_db
from tests.test_graph_drops import DROP_ITEMS

SALVAGE_ITEMS = [
    {"id": 40, "name": "Old Garment", "type": "Trophy", "rarity": "Basic", "level": 0, "vendor_value": 0, "flags": ["AccountBound", "NoSell"]},
    {"id": 41, "name": "Superior Rune of Testing", "type": "UpgradeComponent", "rarity": "Exotic", "level": 60, "vendor_value": 0, "flags": []},
    {"id": 42, "name": "Major Rune of Testing", "type": "UpgradeComponent", "rarity": "Rare", "level": 39, "vendor_value": 0, "flags": []},
    {"id": 43, "name": "Relic of Testing", "type": "UpgradeComponent", "rarity": "Exotic", "level": 80, "vendor_value": 0, "flags": []},
    {"id": 44, "name": "Sealed Crate", "type": "Container", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": ["NoSalvage"]},
]

GARMENT_PAGE = """{{Salvage research header
|icon links=Old Garment, Quartz Crystal, Pile of Dust
|icon labels=Old Garment, Quartz, Dust
|title=Old Garment
}}
{{Salvage research line|Copper-Fed Salvage-o-Matic|100|150|300|signed=[[User:A|A]]}}
{{Salvage research line|Copper-Fed Salvage-o-Matic|100|140|280|signed=[[User:B|B]]}}
{{Salvage research line|Golden Salvage Kit|10|30|0|signed=[[User:C|C]]}}
"""

RUNE_PAGE = """{{Salvage research header
|icon links = Rune, Quartz Crystal, Charm (ingredient)
|icon labels = Rune, Quartz, Charm
}}
{{Salvage research line|Superior|1000|3000|100|signed=[[User:A|A]]}}
{{Salvage research line|Major|500|1000|10|signed=[[User:A|A]]}}
"""

RELIC_PAGE = """{{research}}
== (1) Relics ==
{| {{STDT|mech1 align-center sortable}}
! Relic || Qty salvaged || Kit used || {{item icon|Quartz Crystal}} || {{item icon|Pile of Dust}} || Contributor
|-
| [[Relic of Testing]] || 4 || Black Lion Salvage Kit || 40 || 2 || [[User:A|A]]
|-
| [[Relic of Testing]] || 6 || Black Lion Salvage Kit || 50 || 0 || [[User:B|B]]
|}
"""

GEAR_PAGE = """{{research}}
== Direct salvage (no identify) with Copper-Fed Salvage-o-Matic ==
{| {{STDT|item expandable}}
|-
|
{{SDRH | manual totals = yes
  | Copper-Fed Salvage-o-Matic | s1 = CopperFed
  | Silver-Fed Salvage-o-Matic | s2 = SilverFed
  | Tribal Greatsword | s3 = Exotic | l3 = Exotic equipment
  | Charged Quartz Crystal | s4 = Charged
  | Pile of Dust | s5 = Dust
}}
{{SDRL | Total = 200 | CopperFed = 200 | SilverFed = 0 | Exotic = 2 | Charged = 100 | Dust = 400 | [[User:A|A]] }}
|}
== Salvage after identifying ==
{{SDRH | manual totals = yes
  | Copper-Fed Salvage-o-Matic | s1 = CopperFed
  | Silver-Fed Salvage-o-Matic | s2 = SilverFed
  | Charged Quartz Crystal | s3 = Charged
}}
{{SDRL | Total = 100 | CopperFed = 0 | SilverFed = 100 | Charged = 80 | [[User:A|A]] }}
"""

NOTES_PAGE = """{{TOCright}}{{research}}
== [[Armorsmith]] ==
=== Salvageable ===
==== Master (400-499) ====
{| {{STDT|item sortable}}
|-
! Rarity || Item || Level || Research Notes || Average
|-
| Rare 39 || {{item icon|Major Rune of Testing}} || 400
| {{token|Research Note|1}} {{token|Research Paper|0}} || 1.5 || x
|-
| Asc 80 || {{item icon|Superior Rune of Testing#itemct12}} || 500
| {{token|Research Note|0}} {{token|Research Notebook|3}} || 275 || x
|}
=== Salvages for Zero Notes ===
* [[Old Garment]]
"""


def write_salvage_pages(root, pages) -> None:  # type: ignore[no-untyped-def]
    write_jsonl(root / "reference" / "wiki-salvage-rates" / "salvage-rates.jsonl", "Category:Salvage rates",
                [{"title": t, "wikitext": x} for t, x in pages.items()])


class SalvageParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, _ = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + CURATED_ITEMS + DROP_ITEMS + SALVAGE_ITEMS)
        write_jsonl(self.root / "reference" / "api-currencies" / "currencies.jsonl", "currencies",
                    [{"id": 1, "name": "Coin"}, {"id": 61, "name": "Research Note"}])
        write_salvage_pages(self.root, {
            "Old Garment/Salvage research": GARMENT_PAGE, "Rune/salvage research": RUNE_PAGE,
            "Relic/salvage research": RELIC_PAGE, "Charged Sack/Salvage Rate": GEAR_PAGE,
            "Research Note/Salvage research": NOTES_PAGE, "User:Someone": GARMENT_PAGE,
        })
        self.ref = ReferenceData.load(self.root / "reference")
        self.salvage = SalvageResearch.load(self.root / "reference", self.ref.items, self.ref.currencies)

    def test_research_lines_group_by_kit(self) -> None:
        dists = {d.kit: d for d in self.salvage.get(40)}
        copper = dists["Copper-Fed Salvage-o-Matic"]
        self.assertEqual(200, copper.samples)
        self.assertEqual(1.45, round(copper.expected(1), 3))
        self.assertEqual(2.9, round(copper.expected(3), 3))
        self.assertEqual(3.0, dists["Golden Salvage Kit"].expected(1))
        self.assertEqual(2, len(self.salvage.get(40)), "the user page is ignored")

    def test_rune_tiers_map_to_every_rune_of_that_tier(self) -> None:
        superior = [d for d in self.salvage.get(41) if d.expected(1)]
        self.assertEqual(1, len(superior))
        self.assertIsNone(superior[0].kit)
        self.assertEqual(3.0, superior[0].expected(1))
        self.assertIn("a random charm", [o.name for o in superior[0].outcomes])
        self.assertEqual(2.0, max(d.expected(1) for d in self.salvage.get(42)))

    def test_relic_rows_and_kit_sections(self) -> None:
        relic = self.salvage.get(43)[0]
        self.assertEqual(10, relic.samples)
        self.assertEqual(9.0, relic.expected(1))
        by_method = {(d.kit, d.method): d for d in self.salvage.get(31)}
        direct = by_method[("Copper-Fed Salvage-o-Matic", "")]
        self.assertEqual(0.5, direct.expected(2))
        self.assertEqual([("gear", 0.01)], [(o.kind, o.expected) for o in direct.outcomes if o.kind == "gear"])
        after = by_method[("Silver-Fed Salvage-o-Matic", "after identifying")]
        self.assertEqual(0.8, after.expected(2))

    def test_salvage_pages_filed_under_drop_rates_are_read_too(self) -> None:
        from tests.test_graph_drops import write_pages
        write_pages(self.root, {"Sealed Crate/Salvage Rate": GEAR_PAGE, "Sealed Crate/Drop rate": GEAR_PAGE})
        salvage = SalvageResearch.load(self.root / "reference", self.ref.items, self.ref.currencies)
        self.assertEqual(2, len(salvage.get(44)), "the salvage page counts once; the drop-rate page is not salvage data")

    def test_research_note_rows_give_the_average_and_skip_zero_sections(self) -> None:
        notes = [d for d in self.salvage.get(42) if d.outcomes and d.outcomes[0].kind == "currency"]
        self.assertEqual(1.5, notes[0].outcomes[0].expected)
        self.assertEqual(61, notes[0].outcomes[0].id)
        ascended = [d for d in self.salvage.get(41) if d.outcomes and d.outcomes[0].kind == "currency"]
        self.assertEqual(275.0, ascended[0].outcomes[0].expected, "'Asc 80' and '#itemct12' are understood")
        self.assertEqual([(40, 3.0), (40, 1.45)], [(i, round(e, 3)) for i, _, e in self.salvage.sources_for(1) if i == 40][:2], "best-yielding kit first")


class SalvageGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self._saved = (dict(PRICES), dict(BOOKS))
        PRICES[31] = (1000, 100, 1200, 100)
        BOOKS[31] = ([(1000, 100)], [(1200, 100)])
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + CURATED_ITEMS + DROP_ITEMS + SALVAGE_ITEMS)
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES)
        write_salvage_pages(self.root, {"Old Garment/Salvage research": GARMENT_PAGE, "Charged Sack/Salvage Rate": GEAR_PAGE})
        build_mystic_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        self.ref = ReferenceData.load(self.root / "reference")
        self.curated = MysticCraftingData.load(self.root / "reference")
        self.salvage = SalvageResearch.load(self.root / "reference", self.ref.items, self.ref.currencies)
        self.graph = Graph(self.ref, self.market, curated=self.curated, salvage=self.salvage)

    def tearDown(self) -> None:
        PRICES.clear(); PRICES.update(self._saved[0])
        BOOKS.clear(); BOOKS.update(self._saved[1])

    def test_a_bound_scrap_is_worth_what_it_salvages_into(self) -> None:
        result = self.graph.value(self.ref.find("Old Garment"), 100)
        self.assertEqual("salvage", result.method)
        self.assertEqual(145 * net_after_fees(300) - 100 * 3, result.total, "145 quartz sold, dust nets to nothing, 3c a use")
        self.assertTrue(result.recommendation.startswith("Salvage them: salvage with Copper-Fed Salvage-o-Matic"), result.recommendation)
        self.assertIn("200 recorded salvages", result.steps[0].note)
        self.assertIn("Copper-Fed Salvage-o-Matic at 3c a use", result.steps[0].children[-1].note)

    def test_a_kit_the_table_does_not_know_is_not_chosen_over_a_priced_one(self) -> None:
        result = self.graph.value(self.ref.find("Old Garment"), 10)
        self.assertIn("Copper-Fed", result.steps[0].note, "the Golden Kit yields more quartz but its use is unpriced")

    def test_selling_wins_when_salvage_gives_less(self) -> None:
        result = self.graph.value(self.ref.find("Charged Sack"), 4)
        self.assertEqual("tp_sell", result.method)
        self.assertTrue(any(n.startswith("salvaging instead") for n in result.notes), result.notes)

    def test_no_salvage_flag_disables_the_edge(self) -> None:
        write_salvage_pages(self.root, {"Sealed Crate/Salvage research": GARMENT_PAGE.replace("Old Garment", "Sealed Crate")})
        salvage = SalvageResearch.load(self.root / "reference", self.ref.items, self.ref.currencies)
        graph = Graph(self.ref, self.market, curated=self.curated, salvage=salvage)
        result = graph.value(self.ref.find("Sealed Crate"), 5)
        self.assertNotEqual("salvage", result.method)

    def test_salvaging_a_bought_item_is_a_cost_route(self) -> None:
        result = self.graph.cost(self.ref.find("Charged Quartz Crystal"), 1)
        self.assertEqual("salvage", result.method)
        self.assertEqual(2 * 1200 + 2 * 3, result.total, "two sacks off the sell listings plus two kit uses")
        self.assertIn("salvage 2x Charged Sack with Copper-Fed Salvage-o-Matic: about 0.5 per salvage (200 recorded salvages)",
                      result.steps[0].note)
        self.assertTrue(any("Silver-Fed" in a.note for a in result.alternatives), "the dearer kit is an alternative")
        kinds = [c.kind for c in result.steps[0].children]
        self.assertEqual("tp_buy", kinds[0])
        self.assertIn("currency", kinds)

    def test_the_drop_step_no_longer_promises_a_salvage_valuation_for_random_gear(self) -> None:
        from compass.graph.drops import GEAR_NOTE
        self.assertIn("no salvage research", GEAR_NOTE)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
