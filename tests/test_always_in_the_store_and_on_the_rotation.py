"""The gem store: always in the store, AND on the rotation (block 14, section 5; list
items 82, 81 and 85).

His decision, 21 September: the row says "always in the store · on the rotation
again Fri 9 Oct", and "coming within 4 weeks" counts it - "That date is often the
cheapest moment to buy".  A thing whose own page has a live period that began
BEFORE the rotation row began is always in the store; a live period that began ON
or after the row's start is an editor who does not know the end yet, and there
the schedule's end stands.

The fixed day is the kept files of 20 September 2026, which gained Infinite
Volatile Magic Gathering Tools and Piñata Gathering Tools for this section.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass import gemstore as G
from compass.screens import gemstore as S

from tests.compass_support import temp_root
from tests.gemstore_fixture import FIXED_DAY, a_store

TOOLS, PINATA, BAG, WITCH = ("Infinite Volatile Magic Gathering Tools", "Piñata Gathering Tools",
                             "Bag Slot Expansion", "Witch's Outfit")
ROTATION = "56AC3236-F3C0-4526-AB40-DA781B7478B4"          # the tools' catalogue thing with the rotation row
STARTS = _dt.datetime(2026, 10, 9, 16, tzinfo=_dt.timezone.utc)
ENDS = _dt.datetime(2026, 10, 23, 16, tzinfo=_dt.timezone.utc)


class _Store(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.reference = a_store()
        cls.sources = G.load(cls.reference)
        cls.things = G.things(cls.sources)
        cls.by_guid = {thing.guid: thing for thing in cls.things if thing.guid}

    def at(self, now: _dt.datetime, key: str = ROTATION) -> G.State:
        thing = next(t for t in self.things if t.key == key)
        return G.state_of(thing, self.sources, now, by_guid=self.by_guid)

    def named(self, name: str, now: _dt.datetime = FIXED_DAY) -> G.State:
        thing = next(t for t in self.things if t.name == name and (name != TOOLS or t.key == ROTATION))
        return G.state_of(thing, self.sources, now, by_guid=self.by_guid)


class AlwaysAndOnTheRotationTests(_Store):
    def test_the_row_says_always_and_when_it_is_on_the_rotation_again(self) -> None:
        tools = self.at(FIXED_DAY)
        self.assertEqual(G.FOLD_ALWAYS, tools.fold)
        self.assertTrue(tools.in_store)
        self.assertIsNone(tools.until, "the rotation's end is not the day it leaves")
        self.assertEqual((STARTS, ENDS, False), (tools.rotation_from, tools.rotation_to, tools.rotation_running))
        self.assertEqual("always in the store · on the rotation again Fri 9 Oct", G.state_words(tools, FIXED_DAY))

    def test_while_the_rotation_runs(self) -> None:
        now = _dt.datetime(2026, 10, 11, 12, tzinfo=_dt.timezone.utc)
        tools = self.at(now)
        self.assertEqual(G.FOLD_ALWAYS, tools.fold)
        self.assertTrue(tools.rotation_running)
        self.assertEqual("always in the store · on the rotation until Fri 23 Oct", G.state_words(tools, now))

    def test_the_hovers_in_the_store(self) -> None:
        self.assertEqual("Always: it has no end date. On the rotation again Fri 9 Oct, until Fri 23 Oct "
                         "(the game's own schedule).", G.in_the_store_words(self.at(FIXED_DAY), self.sources, FIXED_DAY))

    def test_a_live_period_begun_the_day_its_row_began_is_an_editor_who_does_not_know_the_end(self) -> None:
        pinata = self.named(PINATA)
        self.assertEqual(G.FOLD_NOW, pinata.fold, "its page says live from 25 Aug, the day its row began")
        self.assertEqual("until Tue 6 Oct · 16 days left", G.state_words(pinata, FIXED_DAY))

    def test_a_live_period_begun_before_a_running_row_is_always_in_the_store(self) -> None:
        thing = next(t for t in self.things if t.name == PINATA)
        earlier = G.Period(start="2026-08-01", end="live", off=None, note="New",
                           begins=_dt.datetime(2026, 8, 1, tzinfo=_dt.timezone.utc), ends=None, live=True)
        thing.periods.insert(0, earlier)
        try:
            pinata = G.state_of(thing, self.sources, FIXED_DAY, by_guid=self.by_guid)
        finally:
            thing.periods.remove(earlier)
        self.assertEqual(G.FOLD_ALWAYS, pinata.fold)
        self.assertEqual("always in the store · on the rotation until Tue 6 Oct", G.state_words(pinata, FIXED_DAY))


class TheFiltersTests(_Store):
    def test_coming_within_four_weeks_counts_its_rotation_and_leaving_never_does(self) -> None:
        row = S.row(self.at(FIXED_DAY), now=FIXED_DAY)
        self.assertEqual("2026-10-09T16:00:00Z", row["rotation"])
        self.assertLess(_dt.datetime.fromisoformat(row["rotation"].replace("Z", "+00:00")) - FIXED_DAY,
                        _dt.timedelta(days=S.SOON_DAYS))
        self.assertNotIn("ends", row, "a rotation's end is not a leaving")
        running = S.row(self.at(_dt.datetime(2026, 10, 11, 12, tzinfo=_dt.timezone.utc)),
                        now=_dt.datetime(2026, 10, 11, 12, tzinfo=_dt.timezone.utc))
        self.assertNotIn("rotation", running, "running: nothing to come")
        self.assertNotIn("ends", running)
        said = (Path(__file__).resolve().parents[1] / "compass" / "web" / "gemstore.js").read_text(encoding="utf-8")
        self.assertIn("r.rotation && Date.parse(r.rotation) - now < bar.soon_days * DAY", said)


class TheReminderTests(_Store):
    def test_35_29_and_0_days_before_and_while_it_runs(self) -> None:
        self.assertIsNone(G.reminder(self.at(STARTS - _dt.timedelta(days=35)), STARTS - _dt.timedelta(days=35)))
        before = STARTS - _dt.timedelta(days=29)
        said = G.reminder(self.at(before), before)
        self.assertEqual("Fri 9 Oct", said["when"])
        self.assertEqual("Infinite Volatile Magic Gathering Tools is on the rotation again in the gem store · "
                         "2,700 gems · until Fri 23 Oct", said["says"])
        on_the_day = G.reminder(self.at(STARTS), STARTS)
        self.assertEqual("until Fri 23 Oct", on_the_day["when"])
        self.assertEqual("Infinite Volatile Magic Gathering Tools is on the rotation in the gem store · "
                         "2,700 gems · 14 days left", on_the_day["says"])
        now = _dt.datetime(2026, 10, 11, 12, tzinfo=_dt.timezone.utc)
        self.assertEqual("Infinite Volatile Magic Gathering Tools is on the rotation in the gem store · "
                         "2,700 gems · 12 days left", G.reminder(self.at(now), now)["says"])


class TheHoverOfAThingAlwaysThereTests(_Store):
    def test_the_bag_slot_expansions_sales_and_promotions(self) -> None:
        said = S.hover(self.named(BAG), self.sources, now=FIXED_DAY)
        self.assertEqual("its sales and promotions · 47 times since 2013", said["earlier_title"])
        self.assertTrue(all(one["off"] != S.FULL_PRICE for one in said["earlier"]))
        self.assertRegex(said["habit"], r"^It has most often been on sale in \w+ \(\d+ of its 47 times\)\. "
                                        r"That is its past, not a promise\.$")

    def test_a_thing_that_comes_and_goes_keeps_its_words(self) -> None:
        said = S.hover(self.named(WITCH), self.sources, now=FIXED_DAY)
        self.assertEqual("earlier in the store · 19 times since 2012", said["earlier_title"])
        self.assertTrue(said["habit"].startswith("It has most often come back in October"))

    def test_a_period_with_no_discount_on_record_says_so(self) -> None:
        state = G.State(key="k", name="A Thing", in_store=True, fold=G.FOLD_ALWAYS,
                        earlier=[{"from": "2012-08-25", "to": "live", "off": None, "note": "New"},
                                 {"from": "2013-02-21", "to": "2013-02-26", "off": None, "note": "Promotion"}],
                        times=2, since="2012")
        said = S.hover(state, self.sources, now=FIXED_DAY)
        self.assertEqual("its sales and promotions · 1 time since 2013", said["earlier_title"])
        self.assertEqual("discount not on record", said["earlier"][0]["off"])


class TheBundlesTextTests(unittest.TestCase):
    def test_the_text_stops_where_the_list_begins_and_no_lead_in_dangles(self) -> None:
        state = G.State(key="k", name="Flower Fashion Package", kind=G.BUNDLE,
                        description=("This package contains a Flower Corsage Shoulder Skin and Flower Eyepatch Skin. "
                                     "This pack contains the following items: · Flower Eyepatch Skin · "
                                     "Flower Corsage Shoulder Skin"),
                        contents=[{"name": "Flower Eyepatch Skin", "count": 1}, {"name": "Flower Corsage Shoulder Skin",
                                                                              "count": 1}])
        said = S.hover(state, G.Sources(reference_dir=Path("nowhere")), now=FIXED_DAY)
        self.assertEqual("This package contains a Flower Corsage Shoulder Skin and Flower Eyepatch Skin.",
                         said["description"])

    def test_the_load_keeps_the_pages_text_whole(self) -> None:
        from compass.sources.wiki_gemstore_history import RECORD_VERSION, bundle_description

        page = ("{{Gem store combo infobox\n| description = This package contains a [[Flower Corsage Shoulder Skin]]"
                " and [[Flower Eyepatch Skin]].\nThis pack contains the following items:\n* [[Flower Eyepatch Skin]]\n"
                "* [[Flower Corsage Shoulder Skin]]\n| cost = 700\n}}")
        self.assertEqual("This package contains a Flower Corsage Shoulder Skin and Flower Eyepatch Skin. This pack "
                         "contains the following items:\n* Flower Eyepatch Skin\n* Flower Corsage Shoulder Skin",
                         bundle_description(page))
        self.assertEqual("2", RECORD_VERSION, "a page read by the earlier load is read again")


class ARuleChangeIsNotAStoreChangeTests(unittest.TestCase):
    def test_states_saved_by_other_rules_write_no_line_and_a_real_change_does(self) -> None:
        reference = a_store()
        state_dir = temp_root() / "state"
        G.note_what_changed(state_dir, reference, FIXED_DAY)
        path = G.states_path(state_dir)
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(G.RULES_VERSION, saved["rules"])
        # As 79d4437's code saved them: no rules at all, and the rotation's things
        # in and out as those rules had them.
        del saved["rules"]
        for key, one in saved["things"].items():
            one["in"] = not one["in"] if one["name"] == TOOLS else one["in"]
        path.write_text(json.dumps(saved), encoding="utf-8")
        self.assertEqual([], G.note_what_changed(state_dir, reference, FIXED_DAY + _dt.timedelta(minutes=5)))
        self.assertFalse(G.changes_path(state_dir).exists(), "no line was written")
        self.assertEqual(G.RULES_VERSION, json.loads(path.read_text(encoding="utf-8"))["rules"])
        later = _dt.datetime(2026, 9, 25, 17, 0, tzinfo=_dt.timezone.utc)
        changes = G.note_what_changed(state_dir, reference, later)
        self.assertTrue(changes, "a real change after it writes its line")
        self.assertTrue(G.changes_path(state_dir).is_file())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
