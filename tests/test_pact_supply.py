"""The Pact Supply Network Agents from gw2.app: the schedule with waypoints, the pool by
item id, the one-a-day cap, and their place in a currency's ladder."""

from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import unittest

from compass.graph import Graph, MarketData, MysticCraftingData, ReferenceData
from compass.graph.currencies import _expected_max, derive
from compass.graph.pact import PactSupply, parse_schedule
from compass.sources.pact import Gw2AppPsnaSource

from tests.compass_support import make_settings, temp_root
from tests.test_graph import BOOKS, ITEMS, PRICES, RECIPES, build_world, write_jsonl
from tests.test_graph_curated import CURATED_ITEMS, build_mystic_db


def location(name: str, map_name: str, link: str, x: float = 1.0, y: float = 2.0) -> dict:  # type: ignore[type-arg]
    return {"id": name.lower().replace(" ", "-"), "type": "POI", "name": name, "map_id": 1,
            "map": {"id": 1, "name": map_name}, "coord": [x, y], "chat_link": link}


def gw2app_answer(rotation_day: int = 0) -> dict:  # type: ignore[type-arg]
    days = {}
    for day in range(7):
        days[str(day)] = [
            {"vendor": "derwena", "region": "kryta", "location": location(f"Kryta spot {day}", "Queensdale", f"[&K{day}]")},
            {"vendor": "verma", "region": "ascalon", "location": location(f"Ascalon spot {day}", "Plains of Ashford", f"[&A{day}]")},
        ]
    return {"rotation_day": rotation_day, "schedule": days, "vendors": days[str(rotation_day)],
            "recipe_item_ids": [70, 71, 72, 73, 74]}


PACT_ITEMS = [
    {"id": 70, "name": "Recipe: Dusty Sword", "type": "Consumable", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 71, "name": "Recipe: Twin", "type": "Consumable", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 72, "name": "Recipe: Dusty Ingot", "type": "Consumable", "rarity": "Exotic", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 73, "name": "Recipe: Quartz Crystal", "type": "Consumable", "rarity": "Exotic", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 74, "name": "Recipe: Nothing", "type": "Consumable", "rarity": "Exotic", "level": 0, "vendor_value": 0, "flags": []},
    {"id": 75, "name": "Mapping Materials", "type": "Container", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": []},
]


def write_gw2app(root, answer, fetched_at="2026-09-10T15:00:00+00:00") -> None:  # type: ignore[no-untyped-def]
    path = root / "reference" / "gw2app-psna" / "daily-psna.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"url": "x", "fetched_at": fetched_at, "rotation_day_at_fetch": answer["rotation_day"], "data": answer}),
                    encoding="utf-8")


class ScheduleTests(unittest.TestCase):
    def test_the_schedule_and_the_rotation_day_are_read(self) -> None:
        root = temp_root()
        write_gw2app(root, gw2app_answer(rotation_day=3), fetched_at="2026-09-10T15:00:00+00:00")
        pact = PactSupply.load(root / "reference")
        self.assertEqual(["Lady Derwena", "Verma Giftrender"], [a.name for a in pact.agents])
        self.assertEqual((70, 71, 72, 73, 74), pact.pool_ids)
        fetched = _dt.datetime(2026, 9, 10, 15, 0, tzinfo=_dt.timezone.utc)
        self.assertEqual(3, pact.rotation_day_on(fetched))
        self.assertEqual(3, pact.rotation_day_on(fetched + _dt.timedelta(hours=16)), "still day 3 before 08:00 UTC")
        self.assertEqual(4, pact.rotation_day_on(fetched + _dt.timedelta(hours=17, minutes=30)), "day 4 after 08:00 UTC")
        self.assertEqual(3, pact.rotation_day_on(fetched + _dt.timedelta(days=7)))
        spots = pact.locations_on(fetched + _dt.timedelta(days=1))
        self.assertEqual("Kryta spot 4 [&K4] (Queensdale)", spots[0][1].describe())
        self.assertEqual({"fine": (70, 71), "exotic": (72, 73, 74)},
                         pact.pools_by_rarity({i["id"]: type("I", (), i)() for i in PACT_ITEMS}))

    def test_parse_schedule_tolerates_unknown_agents(self) -> None:
        agents = parse_schedule({"0": [{"vendor": "newbie", "region": "somewhere", "location": location("Spot", "Map", "[&x]")}]})
        self.assertEqual(["Newbie"], [a.name for a in agents])

    def test_expected_max_of_independent_draws(self) -> None:
        self.assertEqual(0.0, _expected_max(0, []))
        self.assertAlmostEqual(2.0, _expected_max(0, [[1, 2, 3]]))
        self.assertAlmostEqual(2 + 1 / 3, _expected_max(2, [[1, 2, 3]]))
        self.assertAlmostEqual(7.5, _expected_max(0, [[0, 10], [0, 10]]))

    def test_the_source_validates_the_endpoints_shape(self) -> None:
        root = temp_root()
        settings = make_settings(root)

        class Http:
            class clock:
                @staticmethod
                def now():
                    return _dt.datetime(2026, 9, 10, 15, 0, tzinfo=_dt.timezone.utc)

            def get_json(self, url):  # type: ignore[no-untyped-def]
                return gw2app_answer()
        source = Gw2AppPsnaSource(Http())  # type: ignore[arg-type]
        fetched = source.fetch(root / "staging", settings)
        self.assertIn("5 recipes, rotation day 0", fetched.upstream_version)
        validation = source.validate(fetched.path)
        self.assertEqual({"rotation_days": 7, "agents": 2, "recipes": 5}, validation.counts)
        self.assertIn("a rotation day lists 2 agents, not 6", validation.problems)
        self.assertTrue(any("the recipe pool has 5 recipes" in p for p in validation.problems))
        self.assertTrue(source.content_hash(fetched.path).startswith("sha256:"))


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
        write_gw2app(self.root, gw2app_answer(), fetched_at=_dt.datetime.now(tz=_dt.timezone.utc).isoformat())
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
        self.assertEqual(2, pact.agents, "two agents in the fixture schedule")
        self.assertEqual({"fine", "exotic"}, set(pact.pools))
        self.assertEqual([75], [e["item_id"] for e in pact.fixed], "Mapping Materials are not in the pool: a fixed offer")
        first = karma.rungs[0]
        self.assertEqual(2 * pact.price + 40000, first.spent, "one purchase per agent, plus the shared fixture's quartz offer")
        self.assertIn("2x Pact Supply Network Agent purchase(s)", first.routes[0])
        self.assertIn("exotic pool of 3", first.routes[0])
        self.assertIn("fixed best Mapping Materials", first.routes[0])
        self.assertIn("no source exists for today's draw", first.routes[0])
        self.assertIn("Lady Derwena at Kryta spot 0 [&K0] (Queensdale)", first.routes[0])
        self.assertTrue(any(r.startswith("2x Pact Supply Network Agent purchase(s)") for r in karma.rungs[1].routes),
                        "a million karma buys no more from the agents today: one per agent")

    def test_a_vendor_step_names_the_rule_and_the_agents_places(self) -> None:
        graph = self.graph()
        result = graph.cost(self.ref.find("Recipe: Dusty Ingot"), 2)
        vendor = next(s for s in [result.steps[0], *result.alternatives] if s.kind == "vendor_buy")
        self.assertIn("one item per agent per day", vendor.note)
        self.assertIn("daily cap 1: 2 day(s)", vendor.note)
        self.assertIn("Verma Giftrender at Ascalon spot 0 [&A0] (Plains of Ashford)", vendor.where)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
