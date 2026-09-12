"""Mastery requirements on vendor offers, and the fastest route beneath the cheapest."""

from __future__ import annotations

import json
import sqlite3
import unittest

from compass.account import AccountState
from compass.graph import Graph, MysticCraftingData, Places, ReferenceData

from tests.compass_support import temp_root
from tests.test_graph import ITEMS, RECIPES, build_world, write_jsonl
from tests.test_graph_account import ACCOUNT_AREAS, HOLDING_AREAS, character, write_account
from tests.test_graph_curated import CURATED_ITEMS, build_mystic_db, write_continents

MASTERIES = [
    {"id": 37, "name": "Astral Ward", "region": "Tyria", "levels": [{"name": f"Astral {i}"} for i in range(5)] + [{"name": "Wayfinder Mastery"}]},
    {"id": 39, "name": "Inner Nayos", "region": "Tyria", "levels": [{"name": "Nayos One"}, {"name": "Nayos Two"}, {"name": "Nayos Three"}]},
    {"id": 31, "name": "Fishing", "region": "Cantha", "levels": [{"name": "Fishing Hole Master"}, {"name": "Avid Angler"}]},
]


def write_account_with_masteries(root, masteries: dict[int, int] | None, **kw):  # type: ignore[no-untyped-def]
    """write_account, then patch a masteries row into the account snapshot."""
    write_account(root, **kw)
    if masteries is None:
        return
    from compass.archive import PART_SUFFIX, SnapshotWriter, iter_snapshot
    import gzip
    latest = sorted((root / "archive" / "market" / "account").rglob("*.jsonl.gz"))[-1]
    header, rows, trailer = iter_snapshot(latest)
    rows = list(rows)
    rows = [r for r in rows if not (r.get("kind") == "area" and r.get("area") == "masteries")]
    rows.append({"kind": "masteries", "value": [{"id": k, "level": v} for k, v in masteries.items()]})
    rows.append({"kind": "area", "area": "masteries", "observed": True})
    latest.unlink()
    writer = SnapshotWriter(latest.with_name(latest.name.replace(".jsonl.gz", PART_SUFFIX)))
    writer.write_header(header)
    writer.write_rows(rows)
    writer.finish({k: v for k, v in trailer.items() if k != "complete"})


class MasteryRequirementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + CURATED_ITEMS)
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES)
        write_jsonl(self.root / "reference" / "api-masteries" / "masteries.jsonl", "masteries", MASTERIES)
        write_continents(self.root / "reference" / "api-continents" / "continents.jsonl")
        db = build_mystic_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        conn = sqlite3.connect(db)
        conn.executemany("INSERT INTO VendorSellsItem VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
            (7, 20, 10, 6, "Wayfinder Mastery", None, None, None, None, 0, "Current"),
            (8, 21, 1, 6, "[[Inner Nayos]] Mastery III", None, None, None, None, 0, "Current"),
            (9, 22, 1, 6, "the [[Fishing]] Mastery track", None, None, None, None, 0, "Current"),
            (10, 23, 1, 6, "Trials of Koda Mastery", None, None, None, None, 0, "Current"),
        ])
        conn.executemany("INSERT INTO VendorSellsItemCost VALUES (?,?,?,?,?)", [
            (8, 7, 1, 0, 1000), (9, 8, 1, 0, 1000), (10, 9, 1, 0, 1000), (11, 10, 1, 0, 1000),
        ])
        conn.commit(); conn.close()
        self.ref = ReferenceData.load(self.root / "reference")
        self.curated = MysticCraftingData.load(self.root / "reference")
        self.places = Places.load(self.root / "reference")

    def graph(self, masteries: dict[int, int] | None) -> Graph:
        write_account_with_masteries(self.root, masteries, characters=[character("Babyrasta")], wallet={2: 100000},
                                     missing=[] if masteries is not None else ["masteries"])
        return Graph(self.ref, self.market, AccountState.load(self.root / "archive"), curated=self.curated, places=self.places)

    def test_the_reference_index_resolves_level_track_and_numeral(self) -> None:
        self.assertEqual((37, 5, "Wayfinder Mastery (Astral Ward track, level 6)"), self.ref.find_mastery("Wayfinder Mastery"))
        self.assertEqual((39, 2, "Inner Nayos mastery track III"), self.ref.find_mastery("Inner Nayos Mastery III"))
        self.assertEqual((31, 0, "Fishing mastery track"), self.ref.find_mastery("the Fishing Mastery track"))
        self.assertIsNone(self.ref.find_mastery("Trials of Koda Mastery"))

    def test_a_trained_mastery_is_noted_and_an_untrained_one_blocks(self) -> None:
        graph = self.graph({37: 5, 39: 1, 31: 0})
        reagent = graph.cost(self.ref.find("Thermo Reagent"), 10)
        wayfinder = next(s for s in [reagent.steps[0], *reagent.alternatives] if "Wayfinder" in (s.note or "") + (s.blocked or ""))
        self.assertIsNone(wayfinder.blocked)
        self.assertIn("requires the Wayfinder Mastery (Astral Ward track, level 6) (you have it)", wayfinder.note)
        bar = graph.cost(self.ref.find("Forged Bar"), 1)
        nayos = next(s for s in [bar.steps[0], *bar.alternatives] if s.kind == "vendor_buy")
        self.assertIn("needs the Inner Nayos mastery track III - not trained", nayos.blocked)
        clover = graph.cost(self.ref.find("Lucky Clover"), 1)
        fishing = next(s for s in [clover.steps[0], *clover.alternatives] if s.kind == "vendor_buy")
        self.assertIsNone(fishing.blocked)
        self.assertIn("(you have it)", fishing.note)

    def test_an_unknown_mastery_stays_not_checked(self) -> None:
        graph = self.graph({37: 5})
        trinket = graph.cost(self.ref.find("Karma Trinket"), 1)
        koda = next(s for s in [trinket.steps[0], *trinket.alternatives] if "Koda" in (s.note or ""))
        # The cost model has no achievement or mastery data for an unknown
        # requirement, so it says what the offer asks for and stops there; the
        # plan checks it against the account and, where nothing can say, uses
        # the screen's own words - "check in game", never "(not checked)".
        self.assertIn("requires Trials of Koda Mastery", koda.note)
        self.assertNotIn("not checked", koda.note)
        self.assertIsNone(koda.blocked)

    def test_masteries_not_recorded_cannot_say(self) -> None:
        graph = self.graph(None)
        reagent = graph.cost(self.ref.find("Thermo Reagent"), 10)
        wayfinder = next(s for s in [reagent.steps[0], *reagent.alternatives] if "Wayfinder" in (s.note or ""))
        self.assertIsNone(wayfinder.blocked)
        self.assertIn("masteries never recorded, cannot say", wayfinder.note)

    def test_account_state_reads_masteries(self) -> None:
        self.graph({37: 5, 31: 0})
        state = AccountState.load(self.root / "archive")
        self.assertTrue(state.mastery_unlocked(37, 5))
        self.assertFalse(state.mastery_unlocked(37, 6))
        self.assertFalse(state.mastery_unlocked(39, 0), "a track absent from the account is untrained")


class FastestRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + CURATED_ITEMS)
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES)
        write_continents(self.root / "reference" / "api-continents" / "continents.jsonl")
        build_mystic_db(self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db")
        self.ref = ReferenceData.load(self.root / "reference")
        self.curated = MysticCraftingData.load(self.root / "reference")

    def test_the_fastest_route_is_shown_when_it_differs(self) -> None:
        # Karma Trinket x12: the daily-capped vendor (3 days) is the only unblocked... make it unblocked
        # by using Thermo Reagent: vendor (instant) vs TP (instant) - same time, so no fastest line.
        write_account(self.root, characters=[character("Babyrasta", Armorsmith=500)], wallet={2: 100000})
        graph = Graph(self.ref, self.market, AccountState.load(self.root / "archive"), curated=self.curated)
        reagent = graph.cost(self.ref.find("Thermo Reagent"), 10)
        self.assertIsNone(reagent.fastest, "vendor and trading post take the same (no) time")
        # Dusty Ingot: craft (1s, 10c) is cheapest; buying (3000c) is instant -> fastest, shown with its extra cost.
        ingot = graph.cost(self.ref.find("Dusty Ingot"), 1)
        self.assertEqual("craft", ingot.method)
        self.assertIsNotNone(ingot.fastest)
        self.assertEqual("tp_buy", ingot.fastest.step.kind)
        self.assertEqual(3000 - 10, ingot.fastest.extra)
        self.assertEqual("under a minute", ingot.fastest.describe_time)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
