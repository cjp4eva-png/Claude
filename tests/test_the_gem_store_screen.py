"""The Gem store tab's payload: its words, its rows and its hover (block 13, section 6).

The picture he approved is page 8, version 24 of the block-11 picture; its words
are binding except where block 13 gives others.  Asked on the fixed day of the
kept files of 20 September (tests/data/gemstore-2026-09-20), 12:00 UTC.

The old box's tests that still proved something were rewritten here: its row
(now the store's row), its sub-line with the rate (now the panel's), and its
foot line (now the store's foot).
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from types import SimpleNamespace

from compass import gemstore as G
from compass import unlocks as U
from compass.screens import gemstore as S

from tests.gemstore_fixture import FIXED_DAY, a_store
from tests.test_yours_for_every_unlock import _list, a_reference, an_account

WITCH, GLIDER, BAG, GLASSES, FLOWER = ("Witch's Outfit", "Abaddon's Glider", "Bag Slot Expansion",
                                       "Wide-Rim Glasses Skin", "Flower Fashion Package")


class _FixedDay(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.reference = a_store()
        cls.sources = G.load(cls.reference)
        found = G.things(cls.sources)
        by_guid = {thing.guid: thing for thing in found if thing.guid}
        cls.states = {thing.key: G.state_of(thing, cls.sources, FIXED_DAY, by_guid=by_guid) for thing in found}
        cls.by_name = {state.name: state for state in cls.states.values()}
        cls.rows = {state.name: S.row(state, now=FIXED_DAY) for state in cls.states.values()}


class TheRowTests(_FixedDay):
    """One row, one set of columns, for every fold and every week (6d)."""

    def test_a_thing_leaving_with_its_sale(self) -> None:
        row = self.rows[WITCH]
        self.assertEqual(("now", "until Fri 25 Sep", "· 5 days left", "on sale · 20% off"),
                         (row["fold"], row["state"], row["state_sub"], row["sale"]))
        self.assertEqual((560, 700, "outfit"), (row["gems"], row["was"], row["kind"]))
        self.assertTrue(row["code"].startswith("[&"), "its own chat code, for the one shared chip")
        self.assertTrue(row["on_sale"])
        self.assertEqual(("Fri 25 Sep", "2026-09-25T16:00:00Z"), (row["leaves_day"], row["ends"]))

    def test_a_thing_in_the_store_for_good_on_a_sale_that_ends(self) -> None:
        row = self.rows[BAG]
        self.assertEqual(("now", "in the store", "on sale · 20% off · until Tue 22 Sep"),
                         (row["fold"], row["state"], row["sale"]))
        self.assertEqual(("Tue 22 Sep", 320, 400), (row["leaves_day"], row["gems"], row["was"]))

    def test_a_thing_coming_back(self) -> None:
        row = self.rows[GLIDER]
        self.assertEqual(("coming", "back Fri 25 Sep", "· in 5 days, until Fri 9 Oct"),
                         (row["fold"], row["state"], row["state_sub"]))
        self.assertEqual(("Fri 25 Sep", "5 days", 400), (row["back_day"], row["back_in"], row["gems"]))
        self.assertNotIn("was", row, "not on sale: nothing struck through")

    def test_a_thing_out_of_rotation_is_muted_and_says_its_habit(self) -> None:
        row = self.rows[GLASSES]
        self.assertEqual(("out", "last seen 18 Sep 2026 · usually back in September", True),
                         (row["fold"], row["state"], row["muted"]))
        self.assertEqual("2026-09-18", row["last"])

    def test_a_bundle_shows_no_chip(self) -> None:
        row = self.rows[FLOWER]
        self.assertEqual("bundle", row["kind"])
        self.assertNotIn("code", row)

    def test_no_price_is_said_through_the_one_lookup(self) -> None:
        unpriced = [row for row in self.rows.values() if "gems" not in row]
        self.assertTrue(unpriced)
        self.assertEqual({"no price on record yet"}, {row["no_price"] for row in unpriced})

    def test_every_row_has_an_icon(self) -> None:
        self.assertEqual([], [name for name, row in self.rows.items() if not row.get("icon")])

    def test_yours_and_gold_come_in_from_outside(self) -> None:
        owned = U.Owned(have=3, of=4, kind="skins", joined_by="test")
        row = S.row(self.by_name[GLASSES], yours=owned, gold=597_600, now=FIXED_DAY)
        self.assertEqual(("3 of 4 unlocked", 597_600), (row["yours"], row["gold"]))
        self.assertNotIn("owned", row, "not owned is left out; the page reads it as not owned")
        mine = S.row(self.by_name[GLASSES], yours=U.Owned(4, 4, "skins", "test"), now=FIXED_DAY)
        self.assertEqual(("you own it", True), (mine["yours"], mine["owned"]))


class ThePanelTests(_FixedDay):
    def payload(self, **kw):
        rows = list(self.rows.values())
        empty = G.watched(self.states, [], FIXED_DAY)
        return S.build(self.states, self.sources, rows=rows, boxes=empty, starred=[], now=FIXED_DAY, **kw)

    def test_the_words_of_the_picture(self) -> None:
        said = self.payload()
        self.assertEqual("Gem store", said["title"])
        self.assertEqual([("now", "In the store now, with an end date", "the first leaves {day}"),
                          ("coming", "Coming back, week by week", "the game’s own dates"),
                          ("always", "Always in the store", "no end date"),
                          ("out", "Out of rotation", "no return date known · last seen first")],
                         [(f["key"], f["title"], f["sub"]) for f in said["folds"]])
        self.assertEqual(["", "item", "in the store", "kind", "gems", "today’s gold", "yours?"],
                         [c["label"] for c in said["columns"]])
        self.assertEqual(["on sale", "leaving or sale ending within 7 days", "coming within 4 weeks",
                          "not unlocked yet", "watched"], [f["label"] for f in said["bar"]["filters"]])
        self.assertEqual("Search the whole store: a name, or part of one", said["bar"]["search"])
        self.assertEqual("every kind", said["bar"]["every_kind"])
        self.assertEqual((60, 4, 60), (said["step"], said["weeks_open"], said["opens_itself"]))
        self.assertEqual("show {step} more of the {left} left", said["words"]["more"])
        self.assertEqual("Nothing matches here.", said["words"]["empty"])

    def test_the_kind_menu_holds_the_kinds_that_exist(self) -> None:
        kinds = self.payload()["bar"]["kinds"]
        self.assertEqual(sorted({row["kind"] for row in self.rows.values()}), kinds)
        self.assertNotIn("mountrandomunlock", kinds)

    def test_the_subline_has_every_figure_live(self) -> None:
        """Rewritten from the old box's "the subline carries the rate and when it was read"."""
        said = self.payload(rate_words="100 gems = 38g 75s 00c", rate_at="2026-09-20T02:42:00+00:00")["subline"]
        reaches = self.sources.schedule_reaches
        clock = _dt.datetime(2026, 9, 20, 2, 42, tzinfo=_dt.timezone.utc).astimezone().strftime("%H:%M")
        self.assertEqual(f"the whole store · {len(self.rows):,} things · rotation dates from the game’s own "
                         f"schedule, through {G.MONTH_NAMES[reaches.month - 1]} {reaches.year} · "
                         f"100 gems = 38g 75s 00c at today’s rate ({clock})", said)

    def test_a_catalogue_older_than_ten_days_says_since_when(self) -> None:
        old = SimpleNamespace(schedule_reaches=self.sources.schedule_reaches,
                              catalogue_fetched_at=FIXED_DAY - _dt.timedelta(days=12))
        said = S.subline(5, old, now=FIXED_DAY)
        self.assertTrue(said.endswith(" · the game’s store data was last read Tue 8 Sep, 12 days ago"), said)
        fresh = SimpleNamespace(schedule_reaches=None, catalogue_fetched_at=FIXED_DAY - _dt.timedelta(days=3))
        self.assertEqual("the whole store · 5 things · the game’s own schedule is not loaded",
                         S.subline(5, fresh, now=FIXED_DAY))

    def test_the_foot_and_the_hint_say_when_the_recorder_read_his_unlocks(self) -> None:
        """Rewritten from the old box's "the footnote says where yours comes from"."""
        at = FIXED_DAY - _dt.timedelta(hours=2)
        said = self.payload(read_at=at.isoformat())
        clock = at.astimezone().strftime("%H:%M")
        # Block 16, section 1: no cell stays empty any more, and Black Box answers too.
        self.assertEqual(f"“Yours?” comes from your account as the recorder last read it ({clock}), or from what "
                         "Black Box saw arrive and go where the game’s API does not list the unlock; hover an "
                         "answer to see which.", said["foot"])
        self.assertTrue(said["bar"]["hint"].startswith(
            f"“Not unlocked yet” is answered from your account as the recorder last read it ({clock}): skins, "))
        self.assertIn("it has not read them yet", self.payload()["foot"])


class TheHoverTests(_FixedDay):
    def test_witchs_outfit_whole(self) -> None:
        said = S.hover(self.by_name[WITCH], self.sources, now=FIXED_DAY)
        self.assertTrue(said["picture"].startswith("https://services.staticwars.com/gw2/img/content/"))
        self.assertTrue(said["picture"].endswith("_large.png"))
        self.assertEqual("Now, until Fri 25 Sep (5 days left; the game's own schedule).", said["store"])
        self.assertEqual("earlier in the store · 19 times since 2012", said["earlier_title"])
        self.assertEqual(7, len(said["earlier"]), "the newest seven")
        self.assertEqual({"dates": "11 Sep 2026 – 25 Sep 2026", "gems": "560 gems", "off": "20% off",
                          "note": "Returning"}, said["earlier"][0])
        self.assertEqual("and 12 earlier", said["earlier_more"])
        self.assertEqual(S.EARLIER_NOTE, said["earlier_note"])
        self.assertEqual("It has most often come back in October (8 of its 19 times). That is its past, not a "
                         "promise.", said["habit"])
        self.assertEqual("", said["never"])

    def test_a_bundle_says_what_is_in_it(self) -> None:
        said = S.hover(self.by_name[FLOWER], self.sources, now=FIXED_DAY)
        self.assertEqual("what is in it", said["contents_title"])
        self.assertEqual({"Flower Eyepatch Skin", "Flower Corsage Shoulder Skin"},
                         {part["name"] for part in said["contents"]})
        for part in said["contents"]:
            self.assertTrue(part["icon"] and part["code"], part)
        # Its store text is its own page's (none in the kept files of this one), and
        # a bundle with contents never says "The game gives this one no description."
        self.assertNotEqual(S.NO_DESCRIPTION, said["description"])
        self.assertFalse(said["no_description"])

    def test_a_thing_coming_with_no_past_may_be_new(self) -> None:
        state = G.State(key="GUID-NEW", name="A New Cape", fold=G.FOLD_COMING,
                        back_from=FIXED_DAY + _dt.timedelta(days=3), back_said_by=G.SCHEDULE)
        said = S.hover(state, self.sources, now=FIXED_DAY)
        self.assertEqual(("earlier in the store", "Never on record: it may be new."),
                         (said["earlier_title"], said["never"]))
        self.assertEqual("The game gives this one no description.", said["description"])
        self.assertTrue(said["no_description"])

    def test_other_ways_name_the_vaults_cost(self) -> None:
        reference = a_store()
        _list(reference, "api-currencies", "currencies.jsonl", [{"id": 63, "name": "Astral Acclaim"}])
        sources = G.load(reference)
        bag = next(thing for thing in G.things(sources) if thing.name == BAG)
        ways = sources.other_ways(bag.item_id, bag.name)
        self.assertIn("the Wizard's Vault, 500 Astral Acclaim", ways)
        self.assertFalse([way for way in ways if "gem store" in way.lower()], "the store's own offer is left out")


class TheStatesAreKeptWhileTheyHoldTests(unittest.TestCase):
    """The window keeps the store's states until the next moment one can change
    (compass.server AppState.store_view): the turnover at 16:00 UTC or a new day."""

    def test_the_next_turn(self) -> None:
        def at(hour: int, minute: int = 0, day: int = 20) -> _dt.datetime:
            return _dt.datetime(2026, 9, day, hour, minute, tzinfo=_dt.timezone.utc)

        self.assertEqual(at(16), G.next_turn(at(12)))
        self.assertEqual(at(0, day=21), G.next_turn(at(16)))
        self.assertEqual(at(0, day=21), G.next_turn(at(23, 59)))
        self.assertEqual(at(16, day=21), G.next_turn(at(0, day=21)))

    def test_every_word_is_the_same_between_two_turns_and_moves_at_one(self) -> None:
        sources = G.load(a_store())
        found = G.things(sources)
        by_guid = {thing.guid: thing for thing in found if thing.guid}

        def said(now: _dt.datetime) -> dict:
            out = {}
            for thing in found:
                state = G.state_of(thing, sources, now, by_guid=by_guid)
                out[thing.key] = (state.fold, G.state_words(state, now), G.sale_words(state, now),
                                  G.in_the_store_words(state, sources, now), json.dumps(G.reminder(state, now)))
            return out

        base = _dt.datetime(2026, 9, 22, tzinfo=_dt.timezone.utc)
        self.assertEqual(said(base + _dt.timedelta(hours=16, seconds=1)), said(base + _dt.timedelta(hours=23, minutes=59)))
        self.assertNotEqual(said(base + _dt.timedelta(hours=15, minutes=59)), said(base + _dt.timedelta(hours=16, minutes=1)),
                            "the Bag Slot Expansion's sale ends at the turnover of 22 September")


class WhatTheStripCountsTests(unittest.TestCase):
    def test_only_what_he_watches_in_four_kinds_once_each(self) -> None:
        def change(kind: str, key: str, at: str) -> G.Change:
            return G.Change(kind=kind, item=key, key=key, at=at)

        changes = [change(G.GONE, "A", "3"), change(G.BACK, "A", "2"), change(G.PRICE_DOWN, "B", "3"),
                   change(G.SALE, "C", "3"), change(G.NEW, "D", "3")]
        said = G.watched_changes(changes, {"A", "B", "C"})
        self.assertEqual([("A", G.GONE), ("C", G.SALE)], [(c.key, c.kind) for c in said])


class AContainerOfTheSameNameTests(unittest.TestCase):
    """Witch's Outfit is sold as a container (36379) holding the outfit's own unlock
    item (65201), which the outfits list names: the item of the same name answers."""

    def a_thing(self, *others: dict) -> tuple:
        index = U.UnlockIndex.load(a_reference())
        container = {"id": 36379, "name": WITCH, "type": "Container", "details": {"type": "Default"}}
        sources = SimpleNamespace(unlocks=index, items_by_name={WITCH: [container, *others]})
        return G.Thing(key="GUID-WITCH", name=WITCH, item=container), sources

    def test_the_same_name_unlock_answers(self) -> None:
        thing, sources = self.a_thing({"id": 500, "name": WITCH, "type": "Consumable",
                                       "details": {"type": "Unlock", "unlock_type": "Outfit"}})
        self.assertEqual("you own it", G.yours_of(thing, an_account(outfits=[3]), sources).words)
        self.assertEqual("not unlocked", G.yours_of(thing, an_account(outfits=[]), sources).words)

    def test_two_that_answer_are_no_answer(self) -> None:
        thing, sources = self.a_thing({"id": 500, "name": WITCH}, {"id": 501, "name": WITCH})
        self.assertIsNone(G.yours_of(thing, an_account(outfits=[3], gliders=[15]), sources))


if __name__ == "__main__":
    unittest.main()
