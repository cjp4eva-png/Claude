"""The gem store's state from every source together (block 13, section 3).

The fixed day: the kept files of 20 September 2026 (tests/data/gemstore-2026-09-20,
trimmed; its NOTE.md says from where) and "now" = 20 Sep 2026 12:00 UTC.  Every
figure below is the block's own truth for that day.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest

from compass import gemstore as G
from compass.everywhere import NO_STORE_DATES, NO_STORE_PRICE, STORE_PRICE_SOURCES

from tests.compass_support import temp_root
from tests.gemstore_fixture import FIXED_DAY, a_store


def _day(year: int, month: int, day: int) -> _dt.datetime:
    return _dt.datetime(year, month, day, 16, tzinfo=_dt.timezone.utc)


class TheFixedDayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.reference = a_store()
        cls.sources = G.load(cls.reference)
        cls.states = G.everything(cls.sources, FIXED_DAY)
        cls.by_name = {}
        for state in cls.states:
            cls.by_name.setdefault(state.name, state)

    def state(self, name: str) -> G.State:
        self.assertIn(name, self.by_name, f"{name} is not a thing of the fixture")
        return self.by_name[name]

    def test_bag_slot_expansion(self) -> None:
        bag = self.state("Bag Slot Expansion")
        self.assertTrue(bag.in_store)
        self.assertIsNone(bag.until, "no end date")
        self.assertEqual(G.PAGE, bag.said_by, "the schedule has no row for it: its own page says")
        self.assertEqual([], [row for row in self.sources.schedule.get(bag.guid, ())])
        self.assertTrue(bag.on_sale)
        self.assertEqual(20, bag.off)
        self.assertEqual((320, 400), (bag.price_now, bag.regular))
        self.assertEqual(_day(2026, 9, 22), bag.sale_until)
        self.assertEqual("on sale · 20% off · until Tue 22 Sep", G.sale_words(bag, FIXED_DAY))

    def test_the_minis_on_sale_since_the_18th(self) -> None:
        chest = self.state("Mini Angry Chest")
        self.assertEqual(_day(2026, 10, 2), chest.until)
        self.assertEqual((True, 20, 320, 400), (chest.on_sale, chest.off, chest.price_now, chest.regular))
        self.assertEqual("on sale · 20% off", G.sale_words(chest, FIXED_DAY), "the sale ends the day it leaves")
        sabetha = self.state("Mini Sabetha")
        self.assertEqual((280, 350), (sabetha.price_now, sabetha.regular))

    def test_wide_rim_glasses_left_on_the_18th(self) -> None:
        glasses = self.state("Wide-Rim Glasses Skin")
        self.assertFalse(glasses.in_store, "the list of 17 September still says available; its page says it left")
        self.assertEqual(G.FOLD_OUT, glasses.fold)
        self.assertEqual(_day(2026, 9, 18), glasses.last_seen)
        self.assertEqual(150, glasses.regular, "120 on sale on the list, worked back through 20 %")
        self.assertEqual(9, glasses.habit[0])
        self.assertEqual("last seen 18 Sep 2026 · usually back in September", G.state_words(glasses, FIXED_DAY))

    def test_witchs_outfit(self) -> None:
        witch = self.state("Witch's Outfit")
        self.assertEqual(_day(2026, 9, 25), witch.until)
        self.assertEqual("until Fri 25 Sep · 5 days left", G.state_words(witch, FIXED_DAY))
        self.assertEqual((True, 20, 560, 700), (witch.on_sale, witch.off, witch.price_now, witch.regular))
        self.assertEqual((19, "2012"), (witch.times, witch.since))
        self.assertEqual((10, 8, 19), witch.habit, "October, 8 of its 19 times")

    def test_abaddons_glider_comes_back_on_the_25th(self) -> None:
        glider = self.state("Abaddon's Glider")
        self.assertEqual(G.FOLD_COMING, glider.fold)
        self.assertEqual((_day(2026, 9, 25), _day(2026, 10, 9)), (glider.back_from, glider.back_to))
        self.assertTrue(glider.returning)
        self.assertEqual("back Fri 25 Sep · in 5 days, until Fri 9 Oct", G.state_words(glider, FIXED_DAY))
        self.assertEqual((10, "2017", 400), (glider.times, glider.since, glider.regular))

    def test_ravensoul_dagger_skin_comes_back_in_october(self) -> None:
        dagger = self.state("Ravensoul Dagger Skin")
        self.assertEqual((_day(2026, 10, 23), _day(2026, 11, 6)), (dagger.back_from, dagger.back_to))

    def test_flower_fashion_package_is_a_bundle_out_of_the_store(self) -> None:
        flower = self.state("Flower Fashion Package")
        self.assertEqual(G.BUNDLE, flower.kind)
        self.assertEqual(G.FOLD_OUT, flower.fold)
        self.assertEqual(_day(2026, 9, 18), flower.last_seen)
        self.assertEqual(500, flower.regular)
        self.assertEqual({"Flower Eyepatch Skin", "Flower Corsage Shoulder Skin"},
                         {part["name"] for part in flower.contents})

    def test_foggy_day_forest_homestead_sky_is_always_in_the_store(self) -> None:
        sky = self.state("Foggy Day Forest Homestead Sky")
        self.assertEqual(G.FOLD_ALWAYS, sky.fold)
        self.assertEqual(800, sky.price_now)
        self.assertEqual("always in the store", G.state_words(sky, FIXED_DAY))

    def test_code_of_creation_the_sale_and_the_thing_end_apart(self) -> None:
        code = self.state("Code of Creation Supply Drop Requisition")
        self.assertEqual(_day(2026, 10, 13), code.until)
        self.assertEqual((True, 20, _day(2026, 9, 22)), (code.on_sale, code.off, code.sale_until))
        self.assertEqual((2400, 3000), (code.price_now, code.regular))
        self.assertEqual(1, code.times, "its three announced rows count neither in times ...")
        self.assertEqual(1, len(code.earlier), "... nor in 'earlier in the store'")
        self.assertEqual("on sale · 20% off · until Tue 22 Sep", G.sale_words(code, FIXED_DAY))
        self.assertEqual(_day(2026, 9, 22), code.ends, "the filter takes the earlier of the two")

    def test_every_thing_has_one_of_the_four_folds_and_a_kind_in_the_games_words(self) -> None:
        raw = {"mountrandomunlock", "halloween", "contractnpc", "magicdoorskin", "generic", "consumable"}
        for state in self.states:
            self.assertIn(state.fold, G.FOLDS, state.name)
            self.assertNotIn(state.kind.lower(), raw, state.name)


class NeverSaysItDoesNotKnowBeforeAskingTests(unittest.TestCase):
    """List item 48: every "–" and every "no store dates on record" is checked against
    every source; a thing a source knows fails the test, and each is printed."""

    def test_no_price_and_no_dates_only_where_no_source_has_one(self) -> None:
        reference = a_store()
        sources = G.load(reference)
        found = G.things(sources)
        by_guid = {thing.guid: thing for thing in found if thing.guid}
        no_price, no_dates = [], []
        for thing in found:
            state = G.state_of(thing, sources, FIXED_DAY, by_guid=by_guid)
            if state.no_price:
                self.assertEqual(NO_STORE_PRICE, state.no_price)
                costs = [e.get("cost") for e in thing.list_entries if e.get("cost")]
                known = {STORE_PRICE_SOURCES[0]: costs,
                         STORE_PRICE_SOURCES[1]: sources.historical.get(thing.name) or [],
                         STORE_PRICE_SOURCES[2]: sources.gw2app_price(thing.item_id),
                         STORE_PRICE_SOURCES[3]: sources.addon.get(thing.item_id or -1)}
                self.assertFalse(any(known.values()), f"{thing.name} says no price, and {known} has one")
                no_price.append(thing.name)
            if state.no_dates:
                self.assertEqual(NO_STORE_DATES, state.no_dates)
                self.assertEqual([], thing.schedule, thing.name)
                self.assertEqual([], thing.periods, thing.name)
                no_dates.append(thing.name)
        print(f"\n[the store asks every source] {len(no_price)} thing(s) with no price on record: "
              f"{no_price[:12]}; {len(no_dates)} with no store dates: {no_dates[:12]}")

    def test_the_words_refuse_to_be_said_early(self) -> None:
        from compass.everywhere import store_price_unknown

        with self.assertRaises(ValueError):
            store_price_unknown(STORE_PRICE_SOURCES[:3])


class WhatChangedTests(unittest.TestCase):
    """3i: written from the states, keyed by the thing."""

    def test_the_fixed_day_then_the_25th(self) -> None:
        reference = a_store()
        state_dir = temp_root() / "state"
        self.assertEqual([], G.note_what_changed(state_dir, reference, FIXED_DAY), "the first run writes nothing")
        self.assertTrue(G.states_path(state_dir).is_file(), "it saves the states")
        later = _dt.datetime(2026, 9, 25, 17, 0, tzinfo=_dt.timezone.utc)
        changes = G.note_what_changed(state_dir, reference, later)
        glider = [c for c in changes if c.item == "Abaddon's Glider"]
        witch = [c for c in changes if c.item == "Witch's Outfit"]
        self.assertEqual([G.BACK], [c.kind for c in glider])
        self.assertEqual([G.GONE], [c.kind for c in witch])
        self.assertTrue(all(c.key for c in changes), "every line carries the thing's key")
        written = [json.loads(line) for line in G.changes_path(state_dir).read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(changes), len(written))
        print(f"\n[what changed, 20 Sep 12:00 -> 25 Sep 17:00] {len(changes)} line(s); "
              f"{glider[0].item}: {glider[0].kind}; {witch[0].item}: {witch[0].kind}")

    def test_a_rename_and_a_move_on_the_wiki_are_no_change(self) -> None:
        reference = a_store()
        state_dir = temp_root() / "state"
        G.note_what_changed(state_dir, reference, FIXED_DAY)
        listed = reference / "gemstore" / "gemstore.json"
        document = json.loads(listed.read_text(encoding="utf-8"))
        for entry in document["entries"]:
            if entry["item"] == "Foggy Day Forest Homestead Sky":
                entry["item"] = "Foggy Forest Homestead Sky"            # the name before the wiki's rename
            if entry["item"] == "Blazing Lands Homestead Sky":
                entry["section"] = "Decorations" if entry.get("section") == "Style" else "Style"
        listed.write_text(json.dumps(document), encoding="utf-8")
        # The rename is the wiki's redirect, as the history load keeps it.
        history = reference / "wiki-gemstore-history" / "history.jsonl"
        with history.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"name": "Foggy Forest Homestead Sky", "page": "Foggy Day Forest Homestead Sky",
                                  "redirect": "Foggy Day Forest Homestead Sky", "container": False,
                                  "rows": [{"from": "2026-06-08", "to": "live", "off": "", "note": "New"}]}) + "\n")
        self.assertEqual([], G.note_what_changed(state_dir, reference, FIXED_DAY + _dt.timedelta(minutes=5)))

    def test_a_viewer_never_writes_it(self) -> None:
        reference = a_store()
        state_dir = temp_root() / "state"
        self.assertEqual([], G.note_what_changed(state_dir, reference, FIXED_DAY, viewer=True))
        self.assertFalse(G.states_path(state_dir).exists())


if __name__ == "__main__":
    unittest.main()
