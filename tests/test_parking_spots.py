"""Parking spots: the list, parking at one, and the single line it makes.

Nothing in here touches his own file: every test builds a store of its own
under a temporary root, which is the rule for every test that changes anything
he owns.
"""

from __future__ import annotations

import datetime as _dt
import re
import unittest
from pathlib import Path

from compass.command import Mine
from compass.projects import Plan, Project, ProjectStore
from compass.projects.plan import Line
from compass.screens import command
from compass.sources import wiki_spots

from tests.compass_support import temp_root

NOW = _dt.datetime(2026, 9, 14, 12, 0, tzinfo=_dt.timezone.utc)

#: A price the way the game writes one, which is how Fast Farming writes its
#: profit.  Nothing off his page may appear anywhere in ours.
GOLD = re.compile(r"\d+\s*[gsc](?![a-z])")

VEIN = wiki_spots.Spot(
    what="Rich Orichalcum Vein", page="Rich Orichalcum Vein", map_name="Crystal Oasis",
    area="Amnoon Southern Outskirts", waypoint_name="Amnoon Waypoint", waypoint="[&BLsKAAA=]",
    also_called=["Orichalcum Ore"], fast_profit=15758, fast_row=4,
    gives=[{"item": "Orichalcum Ore", "item_id": 19701, "how": "gathered"},
           {"item": "Sapphire Orb", "item_id": 24507, "how": "gathered"}])
CHEST = wiki_spots.Spot(
    what="Large Chest of Vigilance", page="Large Chest of Vigilance", map_name="Bjora Marches",
    area="Shrine of the Vigilant Eagle", waypoint="[&BDkMAAA=]",
    needs="Essence of Valor Tier 2", also_called=["Large Chest of Essence"], fast_profit=16557, fast_row=3,
    how_often="Each chest can be opened once per day per account.",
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

    def test_with_nothing_fed_the_order_is_fasts_own(self) -> None:
        """His page's order, which needs nothing worked out to know."""
        store, plans = a_store_and_plans(needs="Something else")
        rows = command.parking(self.mine, store, plans, SPOTS)["rows"]
        self.assertEqual(["Large Chest of Vigilance", "Rich Orichalcum Vein"],
                         [r["name"] for r in rows[:2]],
                         "his row 3 before his row 4")
        for row in rows[:2]:
            self.assertEqual("none of your projects", row["feeds"])

    def test_every_row_is_a_spot_he_can_park_at(self) -> None:
        """The whole of Fast Farming's page is mapped now, so there is no
        placeholder row left saying the rest of it has not been read."""
        rows = self.said()["rows"]
        self.assertEqual(2, len(rows))
        for row in rows:
            self.assertEqual("park here", row["action"])

    def test_a_spot_carries_what_fast_farming_calls_it(self) -> None:
        """His own list says "Orichalcum Ore"; the wiki says "Rich Orichalcum
        Vein". Both are on the row so the two lists can be read together."""
        vein = next(r for r in self.said()["rows"] if r["name"] == "Rich Orichalcum Vein")
        self.assertEqual("Orichalcum Ore", vein["also_called"])

    def test_how_often_is_the_page_word_or_it_says_the_page_is_silent(self) -> None:
        rows = {r["name"]: r for r in self.said()["rows"]}
        self.assertEqual("Each chest can be opened once per day per account.",
                         rows["Large Chest of Vigilance"]["often"])
        self.assertEqual("how often: not on the page",
                         rows["Rich Orichalcum Vein"]["often"],
                         "the vein's page never says, and nothing is invented for it")

    def test_a_spot_whose_page_never_says_what_it_holds_says_so(self) -> None:
        """An empty column reads like a chest that gives nothing, which is a
        different claim from a page that never listed its contents."""
        empty = wiki_spots.Spot(what="Magnificent Chest", page="Magnificent Chest")
        row = command.parking(self.mine, self.store, self.plans,
                              {"Magnificent Chest": empty})["rows"][0]
        self.assertEqual("what it gives is not on its wiki page", row["gives"])
        self.assertEqual("wherever one spawns: the page names no single place", row["where"])

    def test_no_row_names_a_character(self) -> None:
        """He decides who stands where; a program that assigned his alts would
        be telling him how to play."""
        said = self.said()
        for row in said["rows"]:
            for word in ("Babyrasta", "character", "alt"):
                self.assertNotIn(word.lower(), f"{row['name']} {row['where']} {row['feeds']}".lower())

    def test_a_name_that_maps_to_no_wiki_page_is_left_off_with_its_reason(self) -> None:
        unmapped = self.said()["unmapped"]
        self.assertEqual(["Elder Wood Log"], [u["what"] for u in unmapped])
        self.assertIn("no one node page", unmapped[0]["why"])

    def test_the_gold_says_whose_it_is(self) -> None:
        """Reversed by the owner on 2026-09-14: Compass does not price these.
        The gold is Fast Farming's own figure, labelled as his."""
        said = self.said()
        self.assertIn("Fast Farming's own figure for that row of his page", said["subline"])
        self.assertIn("Compass does not price these spots", said["subline"])
        self.assertIn("Fast's profit", [c["label"] for c in said["columns"]])

    def test_every_row_carries_fasts_figure_for_its_own_row(self) -> None:
        rows = {r["name"]: r for r in self.said()["rows"]}
        self.assertEqual(15758, rows["Rich Orichalcum Vein"]["worth"], "his row 4")
        self.assertEqual(16557, rows["Large Chest of Vigilance"]["worth"], "his row 3")

    def test_nothing_on_this_screen_prices_a_spot(self) -> None:
        """Decided by the owner on 2026-09-14, overriding prompt 7: fifty-three
        spots was fifty-three value walks for a fold he opens now and then."""
        class Explodes:
            class reference:
                items: dict = {}

            def value(self, item, qty):
                raise AssertionError("a spot was priced")

        said = command.parking(self.mine, self.store, self.plans, SPOTS, Explodes())
        self.assertEqual(2, len(said["rows"]))

    def test_the_gives_column_is_the_datasets_own_order(self) -> None:
        vein = next(r for r in self.said()["rows"] if r["name"] == "Rich Orichalcum Vein")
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
        self.assertEqual(["park here", "park here"], [r["action"] for r in rows])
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


class ReadingTheWikiPageTests(unittest.TestCase):
    """Everything on a spot row bar its name comes off its own wiki page."""

    def test_an_infobox_is_read_whole_even_when_a_value_holds_a_template(self) -> None:
        """A pattern that stops at the first "}}" cuts the box in half and
        loses every field after the nested one."""
        kind, box = wiki_spots.infobox("""{{Object infobox
| location = {{icon|chest}} [[Bjora Marches]]
| req = Essence of Valor Tier 2
}}
Some prose.""")
        self.assertEqual("object infobox", kind)
        self.assertEqual("Bjora Marches", wiki_spots.plain(box["location"]))
        self.assertEqual("Essence of Valor Tier 2", box["req"])

    def test_how_often_is_the_sentence_the_page_wrote(self) -> None:
        said = wiki_spots.how_often_of("""{{Object infobox
| type = chest
}}
[[Greater Arcane Chest]]s are chests. Each chest can be opened once per day per account. More.""")
        self.assertEqual("Each chest can be opened once per day per account.", said)

    def test_a_page_that_never_says_how_often_says_that_instead(self) -> None:
        """Forty-seven of these pages never mention a reset. Answering "once a
        day per character" for all of them would be our guess in the wiki's
        mouth."""
        said = wiki_spots.how_often_of("""{{Object infobox
| gives = Orichalcum Ore
}}
[[Rich Orichalcum Vein]]s can be mined 10 times.""")
        self.assertEqual("how often: not on the page", said)

    def test_a_heading_or_a_bullet_is_never_read_as_a_sentence(self) -> None:
        said = wiki_spots.how_often_of("== Rewards ==\n* a chest, once per day\nNo prose here")
        self.assertEqual("how often: not on the page", said)

    def test_coordinates_come_back_as_two_numbers(self) -> None:
        self.assertEqual((35227.0, 31798.0), wiki_spots.coordinates("[35227,31798,2]"))
        self.assertEqual((None, None), wiki_spots.coordinates(""))

    def test_the_infobox_fills_in_what_the_wiki_facts_never_knew(self) -> None:
        gives = wiki_spots.from_the_infobox({"gives": "[[Clam]], [[Pearl]]"})
        self.assertEqual(["Clam", "Pearl"], [g["item"] for g in gives])

    def test_a_chat_code_is_only_taken_when_the_map_data_knows_it(self) -> None:
        class Places:
            places = [type("P", (), {"chat_link": "[&BA4MAAA=]", "name": "Dalada Forest Waypoint"})()]

        self.assertIsNotNone(wiki_spots.find_code(Places(), "[&BA4MAAA=]"))
        self.assertIsNone(wiki_spots.find_code(Places(), "[&NOPE=]"))
        self.assertIsNone(wiki_spots.find_code(Places(), ""))


class TheSeedListTests(unittest.TestCase):
    """Fast Farming's page, read by hand, and what may and may not come off it."""

    def test_every_name_off_his_list_is_mapped_or_carries_its_reason(self) -> None:
        for seed in wiki_spots.SEEDS:
            self.assertTrue(seed.page or seed.why_not,
                            f"{seed.what} is neither mapped nor explained")
            self.assertTrue(seed.also_called, f"{seed.what} does not say what Fast calls it")

    def test_all_fifty_seven_of_his_rows_are_accounted_for(self) -> None:
        """Fifty-seven rows, fifty-five spots: rows 56 and 57 are row 43 with
        its key bought another way, and one name maps to no page at all."""
        names = [n for s in wiki_spots.SEEDS for n in s.also_called]
        self.assertEqual(57, len(names))
        self.assertEqual(57, len(set(names)), "no row is counted twice")

    def test_every_row_of_his_page_has_its_figure(self) -> None:
        """Reversed by the owner on 2026-09-14. Compass no longer prices these
        spots, so his own figure is what the gold column shows - his number,
        with his name on the heading, and nothing computed from it."""
        self.assertEqual(57, len(wiki_spots.FAST_PROFIT), "one per row of his page")
        for seed in wiki_spots.SEEDS:
            self.assertIsNotNone(wiki_spots.fast_profit_for(seed), seed.what)

    def test_a_folded_spot_takes_the_row_its_name_came_from(self) -> None:
        """Three of his rows are one spot. Adding two of his figures together
        would be a number he never wrote."""
        gauntlet = next(s for s in wiki_spots.SEEDS if s.what == "Gauntlet of the Khan-Ur")
        self.assertEqual(1785, wiki_spots.fast_profit_for(gauntlet),
                         "the run, not either way of buying the key")

    def test_his_two_grand_chests_are_two_spots_with_their_own_figures(self) -> None:
        """Decided by the owner on 2026-09-15, undoing the fold of prompt 7.
        They are not one chest listed twice: his row 8 is the four chests of the
        Echovald Wilds, which the wiki keeps on their own page, and his row 32
        is the jumping-puzzle chest of the core world."""
        eod = next(s for s in wiki_spots.SEEDS if s.what == "Grand Chest (The Echovald Wilds)")
        core = next(s for s in wiki_spots.SEEDS if s.what == "Grand Chest")
        self.assertEqual(9752, wiki_spots.fast_profit_for(eod), "his row 8")
        self.assertEqual(8, wiki_spots.fast_row_for(eod))
        self.assertEqual(2886, wiki_spots.fast_profit_for(core), "his row 32")
        self.assertEqual(32, wiki_spots.fast_row_for(core))
        self.assertNotEqual(eod.page, core.page, "each reads its own page")

    def test_nothing_in_compass_prices_a_spot(self) -> None:
        """The walk is gone: not in the screen, not behind it."""
        root = Path(wiki_spots.__file__).parent.parent.parent
        for name in ("compass/screens/command.py", "compass/server.py"):
            said = (root / name).read_text(encoding="utf-8")
            self.assertNotIn("worth_of_every_spot", said, name)
            self.assertNotIn("_run_spot_pricing", said, name)

    def test_every_chat_code_on_the_list_is_a_real_one(self) -> None:
        """A chip that pastes a dead code into chat is worse than no chip."""
        for seed in wiki_spots.SEEDS:
            if seed.code:
                self.assertRegex(seed.code, r"^\[&[A-Za-z0-9+/=]+\]$", seed.what)


class WhatLandedInTheBagsTests(unittest.TestCase):
    """The only thing that can say a parked spot was looted today."""

    def test_nothing_to_compare_says_so_rather_than_no(self) -> None:
        from compass.account import landed_today

        self.assertIsNone(landed_today(temp_root() / "archive", [19701], NOW))
        self.assertIsNone(landed_today(temp_root() / "archive", [], NOW))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
