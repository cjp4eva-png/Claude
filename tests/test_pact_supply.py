"""The Pact Supply Network Agents: the schedule with waypoints, the pool by item id, the one-a-day cap, and their
place in a currency's ladder - from the game's data and the wiki on disk since block 40 (section 5): the wiki's own
table of the seven days (Template:Pact Supply Network Agent row), each place's map and chat code from the game's map
data, and the recipe pool from the wiki's recipe unlocks page, each sheet named to its item.  Never a gw2.app pull:
the refresh job's weekly gw2app-psna source is gone."""

from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import unittest
from pathlib import Path

from compass.graph import Graph, MarketData, MysticCraftingData, ReferenceData
from compass.graph.currencies import _expected_max, derive
from compass.graph.pact import PactSupply, parse_schedule, parse_wiki_table, recipe_pool
from compass.maps.places import maps_on_disk

from tests.compass_support import temp_root
from tests.test_graph import BOOKS, ITEMS, PRICES, RECIPES, build_world, write_jsonl
from tests.test_graph_curated import CURATED_ITEMS, build_mystic_db

#: The wiki's day 0: 29 October 2015 08:00 UTC.
EPOCH = _dt.datetime(2015, 10, 29, 8, 0, tzinfo=_dt.timezone.utc)
AGENTS = (("kryta", "Lady Derwena", "K", "Queensdale", 15), ("ascalon", "Verma Giftrender", "A", "Plains of Ashford", 19))


def the_template() -> str:
    """The wiki's row template in its own shape, two of the six columns: a place a day, the NPCs row naming each."""
    blocks = []
    for region, _, letter, _, _ in AGENTS:
        days = "\n".join(f" | {day} = {region.title()} spot {day}" for day in range(7))
        blocks.append(f"{{{{#vardefine:{region}|{{{{#switch: {{{{#var:index}}}}\n{days}\n}}}}}}}}")
    npcs = "".join(f"| [[{agent}]]\n" for _, agent, _, _, _ in AGENTS)
    return ("<includeonly>{{#vardefine:index|{{#expr: (({{#time: U | {{{date|now}}} {{{1|}}} }} - "
            "{{#time: U | 2015/10/29 08:00 }})/(60*60*24)) mod 7 }}}}\n\n" + "\n\n".join(blocks) + "\n"
            "{{#arraymap: {{{locations|kryta, ascalon}}} |,|@@@| x }}</includeonly><noinclude>\n"
            "| NPCs:\n" + npcs + "|-\n</noinclude>")


RECIPES_PAGE = """== Fine recipes ==
{{recipe sheet unlock table|show id=true|recipe sheets=
Recipe: Dusty Sword
Recipe: Twin
}}

== Exotic recipes ==
{{recipe sheet unlock table|show id=true|recipe sheets=
Recipe: Dusty Ingot
Recipe: Quartz Crystal
Recipe: Nothing
Recipe: Not An Item
}}
"""

PACT_ITEMS = [
    {"id": 70, "name": "Recipe: Dusty Sword", "type": "Consumable", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 71, "name": "Recipe: Twin", "type": "Consumable", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 72, "name": "Recipe: Dusty Ingot", "type": "Consumable", "rarity": "Exotic", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 73, "name": "Recipe: Quartz Crystal", "type": "Consumable", "rarity": "Exotic", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 74, "name": "Recipe: Nothing", "type": "Consumable", "rarity": "Exotic", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 75, "name": "Mapping Materials", "type": "Container", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 76, "name": "Recipe: Twin", "type": "Consumable", "rarity": "Exotic", "level": 0, "vendor_value": 0, "flags": []},
]


def write_the_wiki_and_the_maps(reference: Path) -> None:
    page = reference / "wiki-pact-supply" / "pact-supply.jsonl"
    page.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"_compass": {"endpoint": "pages"}},
            {"title": "Pact Supply Network Agent", "wikitext": "the page"},
            {"title": "Pact Supply Network Agent/recipe unlocks", "wikitext": RECIPES_PAGE},
            {"title": "Template:Pact Supply Network Agent row", "revid": 2544046, "wikitext": the_template(),
             "observed_at": "2026-09-10T20:20:55+00:00"}]
    page.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    maps = {}
    for region, _, letter, map_name, map_id in AGENTS:
        maps[str(map_id)] = {
            "id": map_id, "name": map_name, "default_floor": 1,
            "continent_rect": [[0, 0], [100, 100]], "map_rect": [[-100, -100], [100, 100]],
            "points_of_interest": {str(map_id * 10 + d): {"name": f"{region.title()} spot {d}", "type": "waypoint",
                                                         "coord": [1, 2], "id": map_id * 10 + d,
                                                         "chat_link": f"[&{letter}{d}]"} for d in range(7)},
            "sectors": {}, "mastery_points": [], "tasks": {}, "skill_challenges": [], "adventures": []}
    continents = reference / "api-continents" / "continents.jsonl"
    continents.parent.mkdir(parents=True, exist_ok=True)
    continents.write_text("\n".join(json.dumps(r) for r in [
        {"_compass": {"endpoint": "continents"}}, {"id": 1, "compass_kind": "continent", "name": "Tyria"},
        {"id": 1, "compass_kind": "floor", "continent_id": 1, "regions": {"1": {"name": "Tyria", "maps": maps}}}]) + "\n",
        encoding="utf-8")
    maps_on_disk.cache_clear()


def day_of(when: _dt.datetime) -> int:
    return int((when - EPOCH).total_seconds() // 86400) % 7


class ScheduleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", PACT_ITEMS)
        write_the_wiki_and_the_maps(self.root / "reference")
        self.pact = PactSupply.load(self.root / "reference")

    def test_the_agents_come_from_the_wikis_table_and_the_games_map_data(self) -> None:
        self.assertEqual(["Lady Derwena", "Verma Giftrender"], [a.name for a in self.pact.agents])
        self.assertEqual(["derwena", "verma"], [a.key for a in self.pact.agents])
        self.assertEqual("the wiki (2026-09-10)", self.pact.source)
        when = _dt.datetime(2026, 9, 29, 20, 54, tzinfo=_dt.timezone.utc)
        today = day_of(when)
        spots = self.pact.locations_on(when)
        self.assertEqual(f"Kryta spot {today} [&K{today}] (Queensdale)", spots[0][1].describe())
        self.assertEqual(f"Ascalon spot {today} [&A{today}] (Plains of Ashford)", spots[1][1].describe())

    def test_the_day_turns_at_eight_utc_counted_from_the_wikis_own_day_0(self) -> None:
        before = _dt.datetime(2026, 9, 30, 7, 59, tzinfo=_dt.timezone.utc)
        after = _dt.datetime(2026, 9, 30, 8, 0, tzinfo=_dt.timezone.utc)
        self.assertEqual(day_of(before), self.pact.rotation_day_on(before))
        self.assertEqual((day_of(before) + 1) % 7, self.pact.rotation_day_on(after))
        self.assertEqual(self.pact.rotation_day_on(after), self.pact.rotation_day_on(after + _dt.timedelta(days=7)))

    def test_the_pool_is_the_wikis_recipe_sheets_named_to_their_items(self) -> None:
        self.assertEqual((70, 71, 72, 73, 74), self.pact.pool_ids,
                         "a sheet of the section's own rarity (Recipe: Twin is Fine there, not the Exotic 76); a "
                         "name no item carries is passed over")
        self.assertEqual({"fine": (70, 71), "exotic": (72, 73, 74)},
                         self.pact.pools_by_rarity({i["id"]: type("I", (), i)() for i in PACT_ITEMS}))
        self.assertEqual(self.pact.pool_ids, recipe_pool(self.root / "reference"))

    def test_no_wiki_read_on_disk_is_no_agents_rather_than_a_crash(self) -> None:
        self.assertFalse(PactSupply.load(temp_root() / "nothing").loaded)

    def test_a_template_that_names_no_npcs_keeps_compass_s_own_names(self) -> None:
        table = parse_wiki_table(the_template().split("<noinclude>")[0])
        self.assertEqual(("Mehem the Traveled", "The Fox"), table.agents, "the six names Compass has always used")

    def test_parse_schedule_tolerates_unknown_agents(self) -> None:
        agents = parse_schedule({"0": [{"vendor": "newbie", "region": "somewhere",
                                        "location": {"name": "Spot", "map": {"name": "Map"}, "chat_link": "[&x]",
                                                     "coord": [1, 2]}}]})
        self.assertEqual(["Newbie"], [a.name for a in agents])

    def test_expected_max_of_independent_draws(self) -> None:
        self.assertEqual(0.0, _expected_max(0, []))
        self.assertAlmostEqual(2.0, _expected_max(0, [[1, 2, 3]]))
        self.assertAlmostEqual(2 + 1 / 3, _expected_max(2, [[1, 2, 3]]))
        self.assertAlmostEqual(7.5, _expected_max(0, [[0, 10], [0, 10]]))

    def test_the_refresh_job_pulls_no_gw2app_agents(self) -> None:
        from compass.pipeline import RETIRED
        from compass.sources import WEB_SOURCE_CLASSES
        from gw2api.settings import KNOWN_REFERENCE_SOURCES, RETIRED_REFERENCE_SOURCES

        self.assertNotIn("gw2app-psna", [cls.name for cls in WEB_SOURCE_CLASSES])
        self.assertNotIn("gw2app-psna", KNOWN_REFERENCE_SOURCES)
        self.assertIn("gw2app-psna", RETIRED)
        self.assertIn("gw2app-psna", RETIRED_REFERENCE_SOURCES)

    def test_a_settings_file_that_still_names_it_is_read(self) -> None:
        from gw2api.settings import load_settings

        from tests.compass_support import with_paths_inside

        config = self.root / "config.json"
        payload = with_paths_inside(self.root, {"reference": {
            "web_sources": ["estreya", "gw2app-psna"],
            "urls": {"gw2app-psna": "https://gw2.app/api/v1/daily-psna?lang=en"},
            "cadence_days": {"gw2app-psna": 7}}})
        config.write_text(json.dumps(payload), encoding="utf-8")
        settings = load_settings(config)
        self.assertEqual(("estreya",), tuple(settings.reference.web_sources))
        self.assertNotIn("gw2app-psna", settings.reference.urls)


class PactRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self._saved = (dict(PRICES), dict(BOOKS))
        for rid, (buy, sell) in {70: (5000, 6000), 71: (100, 120), 72: (200000, 250000), 73: (30000, 35000), 74: (None, None), 75: (800, 900)}.items():
            if buy:
                PRICES[rid] = (buy, 50, sell, 50)
                BOOKS[rid] = ([(buy, 50)], [(sell, 50)])
            else:
                PRICES[rid] = (None, 0, 50, 3)
                BOOKS[rid] = ([], [(50, 3)])
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + CURATED_ITEMS + PACT_ITEMS)
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES)
        write_jsonl(self.root / "reference" / "api-currencies" / "currencies.jsonl", "currencies",
                    [{"id": 1, "name": "Coin"}, {"id": 2, "name": "Karma"}, {"id": 4, "name": "Gem"}])
        write_the_wiki_and_the_maps(self.root / "reference")
        db = build_mystic_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        conn = sqlite3.connect(db)
        conn.execute("INSERT INTO Vendor VALUES (?,?,?,?,?,?)", (9, "Pact Supply Network Agent", 0, "", "[]", '{"X":0.0,"Y":0.0}'))
        rows = [(40 + i, 70 + i, 1, 9, "", None, None, None, None, 0, "") for i in range(6)]
        conn.executemany("INSERT INTO VendorSellsItem VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        conn.executemany("INSERT INTO VendorSellsItemCost VALUES (?,?,?,?,?)",
                         [(60 + i, 40 + i, 2, 0, 25200 if i < 5 else 1000) for i in range(6)])
        conn.commit(); conn.close()
        self.ref = ReferenceData.load(self.root / "reference")
        self.curated = MysticCraftingData.load(self.root / "reference")

    def tearDown(self) -> None:
        PRICES.clear(); PRICES.update(self._saved[0])
        BOOKS.clear(); BOOKS.update(self._saved[1])

    def graph(self) -> Graph:
        return Graph(self.ref, MarketData.load(self.root / "archive"), curated=self.curated,
                     pact=PactSupply.load(self.root / "reference"))

    def test_pact_offers_are_capped_at_one_a_day(self) -> None:
        offers = self.curated.vendor_offers(72)
        self.assertEqual(1, len(offers))
        self.assertTrue(offers[0].pact_supply)
        self.assertEqual(1, offers[0].daily_cap)

    def test_the_agents_are_one_route_valued_at_the_expected_best_draw(self) -> None:
        graph = self.graph()
        routes, rates = derive(graph, only=[2], ladder=(100000, 1000000))
        karma = rates.get(2)
        self.assertTrue(karma.known)
        pact = next(r for r in routes.routes[2] if r.kind == "pact")
        self.assertEqual(2, pact.agents, "two agents in the fixture's table")
        self.assertEqual({"fine", "exotic"}, set(pact.pools))
        self.assertEqual([75], [e["item_id"] for e in pact.fixed], "Mapping Materials are not in the pool: a fixed offer")
        first = karma.rungs[0]
        self.assertEqual(2 * pact.price + 40000, first.spent, "one purchase per agent, plus the shared fixture's quartz offer")
        self.assertIn("2 Pact Supply Network Agent purchases", first.routes[0])
        self.assertIn("exotic pool of 3", first.routes[0])
        self.assertIn("fixed best Mapping Materials", first.routes[0])
        self.assertIn("no source exists for today's draw", first.routes[0])
        today = day_of(_dt.datetime.now(tz=_dt.timezone.utc))
        self.assertIn(f"Lady Derwena at Kryta spot {today} [&K{today}] (Queensdale)", first.routes[0])
        self.assertTrue(any(r.startswith("2 Pact Supply Network Agent purchases") for r in karma.rungs[1].routes),
                        "a million karma buys no more from the agents today: one per agent")

    def test_a_vendor_step_names_the_rule_and_the_agents_places(self) -> None:
        graph = self.graph()
        result = graph.cost(self.ref.find("Recipe: Dusty Ingot"), 2)
        vendor = next(s for s in [result.steps[0], *result.alternatives] if s.kind == "vendor_buy")
        self.assertIn("one item per agent per day", vendor.note)
        self.assertIn("daily cap 1: 2 days", vendor.note)
        today = day_of(_dt.datetime.now(tz=_dt.timezone.utc))
        self.assertIn(f"Verma Giftrender at Ascalon spot {today} [&A{today}] (Plains of Ashford)", vendor.where)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
