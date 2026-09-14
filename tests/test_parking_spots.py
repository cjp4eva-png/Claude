"""Parking spots: the list, parking at one, and the single line it makes.

Nothing in here touches his own file: every test builds a store of its own
under a temporary root, which is the rule for every test that changes anything
he owns.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass.command import Mine
from compass.projects import Plan, Project, ProjectStore
from compass.projects.plan import Line
from compass.screens import command
from compass.sources import wiki_spots

from tests.compass_support import temp_root

NOW = _dt.datetime(2026, 9, 14, 12, 0, tzinfo=_dt.timezone.utc)

VEIN = wiki_spots.Spot(
    what="Rich Orichalcum Vein", page="Rich Orichalcum Vein", map_name="Crystal Oasis",
    area="Amnoon Southern Outskirts", waypoint_name="Amnoon Waypoint", waypoint="[&BLsKAAA=]",
    gives=[{"item": "Orichalcum Ore", "item_id": 19701, "how": "gathered"},
           {"item": "Sapphire Orb", "item_id": 24507, "how": "gathered"}])
CHEST = wiki_spots.Spot(
    what="Large Chest of Vigilance", page="Large Chest of Vigilance", map_name="Bjora Marches",
    area="Shrine of the Vigilant Eagle", waypoint="[&BDkMAAA=]",
    needs="Essence of Valor, tier 2",
    gives=[{"item": "Eternal Ice Shard", "item_id": 88045, "how": "contained"}])
SPOTS = {VEIN.what: VEIN, CHEST.what: CHEST}


def a_store_and_plans(needs: str = "Sapphire Orb"):
    """One active project whose plan needs something a spot gives."""
    project = Project(name="Coalescence", item_id=1)
    plan = Plan(project=project)
    plan.lines.append(Line(state="READY", kind="buy", step=needs, need=10, have=0))
    return ProjectStore([project]), {"Coalescence": plan}


class TheSpotListTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.mine = Mine(path=Mine.file(self.root / "state"))
        self.store, self.plans = a_store_and_plans()

    def said(self):
        return command.parking(self.mine, self.store, self.plans, SPOTS)

    def test_a_spot_that_feeds_a_project_comes_first_and_says_which(self) -> None:
        rows = self.said()["rows"]
        self.assertEqual("Rich Orichalcum Vein", rows[0]["name"])
        self.assertEqual("feeds Coalescence: Sapphire Orb", rows[0]["feeds"])
        self.assertEqual("none of your projects", rows[1]["feeds"])

    def test_with_nothing_fed_the_order_is_what_they_give(self) -> None:
        store, plans = a_store_and_plans(needs="Something else")

        class Prices:
            class reference:
                items = {}

            def value(self, item, qty):        # noqa: D401 - a stand-in
                raise AssertionError("not asked")

        rows = command.parking(self.mine, store, plans, SPOTS)["rows"]
        self.assertEqual({"Large Chest of Vigilance", "Rich Orichalcum Vein"},
                         {r["name"] for r in rows[:2]})
        for row in rows[:2]:
            self.assertEqual("none of your projects", row["feeds"])

    def test_the_rest_of_the_list_says_it_is_not_on_record(self) -> None:
        last = self.said()["rows"][-1]
        self.assertEqual("the rest of the list", last["name"])
        self.assertEqual("not on record yet", last["where"])
        self.assertEqual("", last["action"], "there is nothing to park at yet")

    def test_no_row_names_a_character(self) -> None:
        """He decides who stands where; a program that assigned his alts would
        be telling him how to play."""
        said = self.said()
        for row in said["rows"]:
            for word in ("Babyrasta", "character", "alt"):
                self.assertNotIn(word.lower(), f"{row['name']} {row['where']} {row['feeds']}".lower())

    def test_a_name_that_maps_to_no_wiki_page_is_left_off_with_its_reason(self) -> None:
        unmapped = self.said()["unmapped"]
        self.assertEqual(["Large Chest of Essence"], [u["what"] for u in unmapped])
        self.assertIn("no wiki page", unmapped[0]["why"])

    def test_the_gold_says_what_it_counts(self) -> None:
        self.assertIn("one of each thing the spot gives", self.said()["subline"])

    def test_what_it_gives_leads_with_the_dearest_thing(self) -> None:
        """The reason to stand at a Rich Orichalcum Vein is the orichalcum;
        alphabetical order put Agate Orb in front of it."""
        class Prices:
            class reference:
                items = {19701: type("I", (), {"id": 19701, "name": "Orichalcum Ore"})(),
                         24507: type("I", (), {"id": 24507, "name": "Sapphire Orb"})()}

            def value(self, item, qty):
                worth = {19701: 2000, 24507: 30}.get(getattr(item, "id", 0), 0)
                return type("V", (), {"total": worth})()

        rows = command.parking(self.mine, self.store, self.plans, SPOTS, Prices())["rows"]
        vein = next(r for r in rows if r["name"] == "Rich Orichalcum Vein")
        self.assertTrue(vein["gives"].startswith("Orichalcum Ore"), vein["gives"])


class ParkingAtOneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.mine = Mine(path=Mine.file(self.root / "state"))
        self.store, self.plans = a_store_and_plans()

    def park(self) -> None:
        self.mine.add("Rich Orichalcum Vein", kind=command.PARKING_KIND, cadence="daily")

    def test_nothing_is_parked_until_he_parks_it(self) -> None:
        rows = command.parking(self.mine, self.store, self.plans, SPOTS)["rows"]
        self.assertEqual(["park here", "park here", ""], [r["action"] for r in rows])
        self.assertIsNone(command.loot_your_spots(self.mine, SPOTS))

    def test_parking_puts_it_on_his_list_and_on_do_next(self) -> None:
        self.park()
        said = command.checklist(None, self.mine, self.store, self.plans, {}, NOW, None, SPOTS)
        row = next(r for r in said["yours"] if r["name"] == "Rich Orichalcum Vein")
        self.assertEqual("[&BLsKAAA=]", row["waypoint"])
        self.assertIn("Crystal Oasis", row["detail"])
        line = command.loot_your_spots(self.mine, SPOTS, now=NOW)
        self.assertIsNotNone(line)
        self.assertTrue(line.what.startswith("loot your parked spots: 1 spot"))
        self.assertEqual(["Rich Orichalcum Vein"], [b["step"] for b in line.behind])
        self.assertEqual(["[&BLsKAAA=]"], line.waypoints)

    def test_taking_it_off_takes_it_off_both(self) -> None:
        self.park()
        found = next(a for a in self.mine.activities if a.kind == command.PARKING_KIND)
        self.mine.remove(found.id)
        said = command.checklist(None, self.mine, self.store, self.plans, {}, NOW, None, SPOTS)
        self.assertEqual([], [r for r in said["yours"] if r["name"] == "Rich Orichalcum Vein"])
        self.assertIsNone(command.loot_your_spots(self.mine, SPOTS, now=NOW))

    def test_the_button_changes_to_taking_it_off(self) -> None:
        self.park()
        rows = command.parking(self.mine, self.store, self.plans, SPOTS)["rows"]
        vein = next(r for r in rows if r["name"] == "Rich Orichalcum Vein")
        self.assertTrue(vein["parked"])
        self.assertEqual("parked · take it off", vein["action"])

    def test_many_spots_are_still_one_line(self) -> None:
        self.park()
        self.mine.add("Large Chest of Vigilance", kind=command.PARKING_KIND, cadence="daily")
        line = command.loot_your_spots(self.mine, SPOTS, now=NOW)
        self.assertIn("2 spots", line.what)
        self.assertEqual(2, len(line.behind), "both are behind the one line")

    def test_with_no_reading_to_compare_he_ticks_it_himself(self) -> None:
        """The bags can only answer when the recorder has written twice today;
        until then the row is his to tick, and never a silent no."""
        self.park()
        said = command.checklist(None, self.mine, self.store, self.plans, {}, NOW, None, SPOTS,
                                 None, self.root / "archive")
        row = next(r for r in said["yours"] if r["name"] == "Rich Orichalcum Vein")
        self.assertEqual("☐ I did this today", row["state"])
        self.assertFalse(row["ticked"])


class WhatLandedInTheBagsTests(unittest.TestCase):
    """The only thing that can say a parked spot was looted today."""

    def test_nothing_to_compare_says_so_rather_than_no(self) -> None:
        from compass.account import landed_today

        self.assertIsNone(landed_today(temp_root() / "archive", [19701], NOW))
        self.assertIsNone(landed_today(temp_root() / "archive", [], NOW))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
