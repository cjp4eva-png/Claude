"""The star: a watch list of his, and Appointments a month ahead (block 13, section 5).

His pick, 20 September: "i definitely want the star to add them to a 'watch
list' and compass will remind me in the appointment section"; "make it a month
please".  A new record kind, built the way "watch" is: one thing per record, a
star taken off kept as off, the latest press on either PC winning.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from types import SimpleNamespace
from unittest import mock

from compass import gemstore as G
from compass import peers, records
from compass.screens import command as command_screen
from compass.stars import Star, Stars, star_id

from tests.compass_support import temp_root
from tests.gemstore_fixture import FIXED_DAY, a_store
from tests.test_the_two_pcs_merge import TwoPCs, clock
from tests.test_the_viewer import Heard

GLIDER, DAGGER, WITCH, BAG = "Abaddon's Glider", "Ravensoul Dagger Skin", "Witch's Outfit", "Bag Slot Expansion"


class TheRecordTests(unittest.TestCase):
    def test_it_is_a_record_kind_of_its_own(self) -> None:
        self.assertIn("stars", records.KINDS)
        self.assertEqual(("market", "gemstore-stars.json"), records.KINDS["stars"].parts)
        from compass.published_parts import OWNER_FILES

        self.assertIn(("market", "gemstore-stars.json"), OWNER_FILES, "published with his owner files")

    def test_a_press_is_a_record_and_taking_it_off_is_one_too(self) -> None:
        state = temp_root() / "state"
        stars = Stars(state)
        stars.set("GUID-1", GLIDER, True, now=FIXED_DAY)
        self.assertEqual({"GUID-1"}, Stars(state).keys())
        stars.set("GUID-1", GLIDER, False, now=FIXED_DAY + _dt.timedelta(minutes=1))
        again = Stars(state)
        self.assertEqual(set(), again.keys())
        self.assertFalse(again.stars["GUID-1"].on, "kept as off, never removed")
        rows = records.records_in(records.read_payload(stars.path, "stars"), "stars")
        self.assertEqual([star_id("GUID-1")], list(rows), "one record for the thing, its id from the key")
        row = next(iter(rows.values()))
        self.assertTrue(row.get("changed_at") and row.get("changed_on"))
        self.assertEqual(GLIDER, row["name"])


class TheStarTravelsTests(TwoPCs):
    def star_on(self, pc: str, key: str, name: str, on: bool, *, minutes: float) -> None:
        with (self.as_b() if pc == "B" else self.as_a()), mock.patch.object(records, "_now", clock(minutes)):
            state = self.b_state if pc == "B" else self.a_state
            Stars(state).set(key, name, on, now=clock(minutes)())

    def test_a_star_pressed_on_b_reaches_a_and_comes_back(self) -> None:
        self.star_on("B", "GUID-GLIDER", GLIDER, True, minutes=1)
        self.refresh_b(minutes=1)
        said = self.merge_on_a(minutes=2)
        self.assertEqual(1, said["applied"])
        self.assertEqual({"GUID-GLIDER"}, Stars(self.a_state).keys(), "in A's merged records after one look")
        self.publish_owner()
        self.refresh_b(minutes=3)
        self.assertEqual({"GUID-GLIDER"}, Stars(self.b_state).keys(), "and back on B after A publishes")

    def test_on_on_a_and_off_on_b_later_both_end_off(self) -> None:
        self.star_on("A", "GUID-WITCH", WITCH, True, minutes=1)
        self.publish_owner()
        self.refresh_b(minutes=2)
        self.assertEqual({"GUID-WITCH"}, Stars(self.b_state).keys())
        self.star_on("B", "GUID-WITCH", WITCH, False, minutes=3)
        self.refresh_b(minutes=3)
        self.merge_on_a(minutes=4)
        self.publish_owner()
        self.refresh_b(minutes=5)
        self.assertEqual(set(), Stars(self.a_state).keys())
        self.assertEqual(set(), Stars(self.b_state).keys())

    def test_an_older_a_waits_at_the_stars_line_and_loses_nothing(self) -> None:
        self.star_on("B", "GUID-DAGGER", DAGGER, True, minutes=1)
        self.refresh_b(minutes=1)
        older = {name: described for name, described in records.KINDS.items() if name != "stars"}
        heard = Heard()
        with mock.patch.dict(records.KINDS, older, clear=True):
            first = self.merge_on_a(minutes=2, log=heard)
        self.assertEqual((0, 1), (first["applied"], first["waiting"]))
        self.assertTrue(any("waits for a version of Compass" in line for line in heard.lines), heard.lines)
        self.assertFalse(records.KINDS["stars"].path(self.a_state).exists(), "nothing of it written")
        landed = self.merge_on_a(minutes=3)
        self.assertEqual(1, landed["applied"], "and it lands once A knows the kind")
        self.assertEqual({"GUID-DAGGER"}, Stars(self.a_state).keys())


class WhatHeWatchesTests(unittest.TestCase):
    """The fixed day, with the four the block names starred."""

    @classmethod
    def setUpClass(cls) -> None:
        sources = G.load(a_store())
        found = G.things(sources)
        by_guid = {thing.guid: thing for thing in found if thing.guid}
        cls.states = {thing.key: G.state_of(thing, sources, FIXED_DAY, by_guid=by_guid) for thing in found}
        by_name = {state.name: state for state in cls.states.values()}
        cls.stars = [Star(key=by_name[name].key, name=name, on=True) for name in (GLIDER, DAGGER, WITCH, BAG)]
        cls.boxes = G.watched(cls.states, cls.stars, FIXED_DAY)

    def test_the_watched_box_soonest_first(self) -> None:
        rows = self.boxes["watched"]["rows"]
        self.assertEqual([BAG, WITCH, GLIDER, DAGGER], [row["name"] for row in rows])
        words = {row["name"]: row["words"] for row in rows}
        self.assertEqual("until Fri 25 Sep · 5 days left · on sale 20% off · 560 gems", words[WITCH])
        self.assertEqual("back Fri 23 Oct · in 33 days, until Fri 6 Nov · 600 gems", words[DAGGER])
        self.assertEqual("in the store · on sale 20% off · 320 gems", words[BAG])

    def test_what_appointments_will_say(self) -> None:
        lines = self.boxes["says"]["lines"]
        said = [f"{line['when']} · {line['says']}" for line in lines]
        self.assertEqual([
            "until Tue 22 Sep · Bag Slot Expansion is on sale in the gem store · 320 gems, 20% off · 2 days left",
            "until Fri 25 Sep · Witch's Outfit is in the gem store · 560 gems, 20% off · 5 days left",
            "Fri 25 Sep · Abaddon's Glider is back in the gem store · 400 gems · until Fri 9 Oct",
        ], said)
        self.assertNotIn(DAGGER, " ".join(said), "back in 33 days: in Watched and not yet here")

    def test_the_command_centers_appointments_carry_the_very_same_lines(self) -> None:
        store = SimpleNamespace(projects=[], __iter__=lambda self: iter(()))
        with mock.patch.object(command_screen, "_served", lambda store, plans: []):
            said = command_screen.appointments(store, {}, SimpleNamespace(pins=[]), {}, FIXED_DAY,
                                               watched=self.boxes["says"]["lines"])
        self.assertEqual("Watched in the gem store:", said["watched_title"])
        self.assertEqual([line["says"] for line in self.boxes["says"]["lines"]],
                         [line["says"] for line in said["watched"]])
        self.assertTrue(said["subline"].endswith(" · and what you watch in the gem store"))

    def test_the_empty_words(self) -> None:
        self.assertEqual(G.WATCHED_EMPTY, G.watched(self.states, [], FIXED_DAY)["watched"]["empty"])
        self.assertEqual(G.SAYS_NOTHING_WATCHED, G.watched(self.states, [], FIXED_DAY)["says"]["empty"])
        dagger = [star for star in self.stars if star.name == DAGGER]
        self.assertEqual(G.SAYS_NOTHING_DUE, G.watched(self.states, dagger, FIXED_DAY)["says"]["empty"])

    def test_a_star_on_a_thing_the_catalogue_lost_stays(self) -> None:
        gone = Star(key="GUID-NOT-THERE", name="Old Cape", on=True)
        rows = G.watched(self.states, [gone], FIXED_DAY)["watched"]["rows"]
        self.assertEqual([("Old Cape", "no longer in the game's store data")], [(r["name"], r["words"]) for r in rows])


class TheStripTests(unittest.TestCase):
    def test_the_store_part_speaks_of_what_he_watches(self) -> None:
        none = command_screen.quiet_line(store=0)
        part = next(p for p in none["parts"] if p["key"] == "gems")
        self.assertEqual("nothing new on what you watch in the gem store", part["words"])
        self.assertEqual("gemstore:watched", part["opens"])
        two = next(p for p in command_screen.quiet_line(store=2)["parts"] if p["key"] == "gems")
        self.assertEqual("2 things you watch changed in the gem store", two["words"])
        self.assertEqual("each part opens its own screen · nothing sounds, nothing pops up", none["note"])


if __name__ == "__main__":
    unittest.main()
