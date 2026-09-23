"""One row per gem store thing (block 15, section 6a; list item 87).

The catalogue keeps several listings for one thing and the screen showed each:
78 names on 158 rows on 21 September, Infinite Volatile Magic Gathering Tools
twice in Always with the rotation date on one of them, Jack-in-the-Box Scythe
twice with two chat codes.  Listings that are the same thing - the same chat
code, or the same wiki page - are one row carrying every fact any of them has;
different chat codes stay apart and say what tells them apart; a star on
either listing counts for the row; the recorded states are not rewritten.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from types import SimpleNamespace

from compass import gemstore as G
from compass.server import AppState
from compass.stars import Star
from tests.compass_support import temp_root
from tests.gemstore_fixture import FIXED_DAY, a_store

IVMGT = "Infinite Volatile Magic Gathering Tools"
LACE = "Delicate Lace Cape Skin"


def a_thing(key: str, name: str, *, code: int = 0, hidden: bool = False, contents: dict | None = None,
            page: str = "", schedule: list | None = None, item: dict | None = None) -> G.Thing:
    flags = ["giftable"] + (["hidden"] if hidden else [])
    entry = {"name": name, "id": code, "flags": flags, "image": key[:8].lower()}
    if contents:
        entry["contents"] = dict(contents)
    thing = G.Thing(key=key, name=name, guid=key, entry=entry, page=page or name, schedule=list(schedule or []),
                    item=item)
    return thing


def a_row(start: str, end: str, category: str = "") -> dict:
    utc = _dt.timezone.utc
    return {"start": _dt.datetime.fromisoformat(start).replace(tzinfo=utc),
            "end": _dt.datetime.fromisoformat(end).replace(tzinfo=utc), "no_start": False, "category": category}


class TheJoinTests(unittest.TestCase):
    def test_a_bundle_and_the_item_it_sells_are_one_row_led_by_the_item(self) -> None:
        bundle = a_thing("B", LACE, contents={"I": 1, "STRAPS": 1}, schedule=[a_row("2026-10-16T16:00", "2026-11-03T16:00")])
        item = a_thing("I", LACE, code=101698, hidden=True, item={"id": 101698, "name": LACE, "chat_link": "[&AgGyjQEA]"})
        joined = G.one_per_thing([bundle, item])
        self.assertEqual(1, len(joined))
        row = joined[0]
        self.assertEqual("I", row.key, "the listing with a chat code leads")
        self.assertEqual(["I", "B"], row.keys)
        self.assertEqual(1, len(row.schedule), "the bundle's rotation date travels with it")
        self.assertFalse(row.hidden, "one listing the store shows is enough")
        self.assertEqual({"I": 1, "STRAPS": 1}, row.contents, "what the bundle listing holds is kept")
        self.assertIsNone(row.code and None, "")
        self.assertEqual(101698, row.code)

    def test_two_bundles_of_one_name_are_one_row_led_by_the_one_the_store_shows(self) -> None:
        hidden = a_thing("H", IVMGT, hidden=True, contents={"M1": 1, "L1": 1, "F1": 1})
        shown = a_thing("S", IVMGT, contents={"M2": 1, "L2": 1, "F2": 1, "G": 3},
                        schedule=[a_row("2026-10-06T16:00", "2026-10-20T16:00", "C1")])
        joined = G.one_per_thing([hidden, shown])
        self.assertEqual(["S"], [t.key for t in joined])
        self.assertEqual(["S", "H"], joined[0].keys)
        self.assertEqual({"M2": 1, "L2": 1, "F2": 1, "G": 3}, joined[0].contents, "the leading listing's own contents")
        self.assertEqual(1, len(joined[0].schedule))

    def test_two_chat_codes_stay_two_rows(self) -> None:
        old = a_thing("O", "Jack-in-the-Box Scythe", code=44876, hidden=True)
        new = a_thing("N", "Jack-in-the-Box Scythe", code=48934)
        self.assertEqual(["O", "N"], [t.key for t in G.one_per_thing([old, new])])

    def test_a_listing_without_a_code_on_a_page_with_two_codes_stays_its_own_row(self) -> None:
        bundle = a_thing("B", "Customer Appreciation Package", hidden=True, contents={"KEY": 1})
        one = a_thing("1", "Customer Appreciation Package", code=79698)
        two = a_thing("2", "Customer Appreciation Package", code=86779)
        self.assertEqual(["B", "1", "2"], [t.key for t in G.one_per_thing([bundle, one, two])])

    def test_the_same_chat_code_is_one_row_whatever_the_page(self) -> None:
        one = a_thing("1", "Dye Pack", code=19998, page="Dye Pack")
        two = a_thing("2", "Dye Pack (container)", code=19998, page="Dye Pack (container)")
        joined = G.one_per_thing([one, two])
        self.assertEqual(1, len(joined))
        self.assertEqual(["1", "2"], joined[0].keys)

    def test_the_guids_and_the_aliases_reach_the_folded_listings(self) -> None:
        bundle = a_thing("B", LACE, contents={"I": 1})
        item = a_thing("I", LACE, code=101698)
        joined = G.one_per_thing([bundle, item])
        self.assertEqual({"I": joined[0], "B": joined[0]}, G.by_guid_of(joined))
        self.assertEqual({"B": "I"}, G.aliases_of(joined))

    def test_the_chat_code_of_an_item_id(self) -> None:
        self.assertEqual("[&AgFSNwEA]", G.chat_link_of(79698))
        self.assertEqual("", G.chat_link_of(0))


class WhatTellsThemApartTests(unittest.TestCase):
    def sources(self) -> G.Sources:
        found = G.Sources(reference_dir=temp_root())
        found.catalogue = {"PACK": {"name": "Infinite Cosmic Gathering Tools", "id": 0, "contents": {"NEW": 1}},
                           "OLD": {"name": "Cosmic Harvesting Tool", "id": 79721},
                           "NEW": {"name": "Cosmic Harvesting Tool", "id": 100307, "flags": ["hidden"]}}
        found.categories = {"C1": "Seasonal Swap"}
        return found

    def test_the_bundle_the_section_and_the_listing_are_said_and_the_code_always(self) -> None:
        sources = self.sources()
        old = a_thing("OLD", "Cosmic Harvesting Tool", code=79721, schedule=[a_row("2026-09-01T16:00", "2026-10-01T16:00", "C1")],
                      item={"id": 79721, "chat_link": "[&AgFpNwEA]", "flags": ["AccountBindOnUse"]})
        new = a_thing("NEW", "Cosmic Harvesting Tool", code=100307, hidden=True,
                      item={"id": 100307, "chat_link": "[&AgHThwEA]", "flags": ["AccountBindOnUse"]})
        G.tell_apart([old, new], sources)
        self.assertEqual("2 things share this name · this one: in the store's Seasonal Swap section, "
                         "a listing the store shows, chat code [&AgFpNwEA]", old.apart)
        self.assertEqual("2 things share this name · this one: sold inside Infinite Cosmic Gathering Tools, "
                         "a listing the store keeps hidden, chat code [&AgHThwEA]", new.apart)

    def test_the_binding_is_said_only_where_it_differs(self) -> None:
        sources = self.sources()
        soul = a_thing("O", "Jack-in-the-Box Scythe", code=44876, hidden=True,
                       item={"id": 44876, "chat_link": "[&AgFMrwAA]", "flags": ["SoulBindOnUse"]})
        account = a_thing("N", "Jack-in-the-Box Scythe", code=48934,
                          item={"id": 48934, "chat_link": "[&AgEmvwAA]", "flags": ["AccountBindOnUse"]})
        G.tell_apart([soul, account], sources)
        self.assertEqual("2 things share this name · this one: Soulbound on Use, a listing the store keeps hidden, "
                         "chat code [&AgFMrwAA]", soul.apart)
        self.assertEqual("2 things share this name · this one: Account Bound on Use, a listing the store shows, "
                         "chat code [&AgEmvwAA]", account.apart)

    def test_a_code_without_an_api_item_is_still_said(self) -> None:
        sources = self.sources()
        ones = [a_thing(k, "Week 1 Black Lion Stolen Goods", code=c, hidden=True)
                for k, c in (("A", 100988), ("B", 100990), ("C", 101006))]
        G.tell_apart(ones, sources)
        self.assertEqual("3 things share this name · this one: chat code [&AgF8igEA]", ones[0].apart)

    def test_a_name_on_its_own_says_nothing(self) -> None:
        one = a_thing("X", "Bag Slot Expansion", code=19993)
        G.tell_apart([one], self.sources())
        self.assertEqual("", one.apart)


class OnTheKeptStoreTests(unittest.TestCase):
    """The kept files of 20 September hold both Infinite Volatile Magic Gathering
    Tools listings and the Delicate Lace Cape Skin pair."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.reference = a_store()
        cls.sources = G.load(cls.reference)
        cls.found = G.things(cls.sources)
        cls.states = {t.key: G.state_of(t, cls.sources, FIXED_DAY, by_guid=G.by_guid_of(cls.found)) for t in cls.found}

    def test_infinite_volatile_magic_gathering_tools_is_one_row(self) -> None:
        rows = [t for t in self.found if t.name == IVMGT]
        self.assertEqual(1, len(rows))
        self.assertEqual(2, len(rows[0].listings))
        self.assertEqual("56AC3236-F3C0-4526-AB40-DA781B7478B4", rows[0].key, "the listing the store shows leads")
        self.assertIn("1967AC7C-29D1-4DCF-B0FB-341EF02B61D8", rows[0].keys)

    def test_the_lace_cape_skin_is_one_row_with_the_bundles_dates(self) -> None:
        rows = [t for t in self.found if t.name == LACE]
        self.assertEqual(1, len(rows))
        self.assertEqual(101698, rows[0].code)
        state = self.states[rows[0].key]
        self.assertEqual("skin", state.kind)
        self.assertTrue(state.chat_link)
        self.assertEqual("", state.apart)

    def test_no_row_shares_a_name_without_saying_what_tells_it_apart(self) -> None:
        names: dict[str, list[G.Thing]] = {}
        for thing in self.found:
            names.setdefault(thing.name, []).append(thing)
        for name, ones in names.items():
            if len(ones) > 1:
                for thing in ones:
                    self.assertTrue(thing.apart, f"{name} ({thing.key}) shares its name and says nothing")
                    self.assertIn("chat code", thing.apart)

    def test_a_row_is_the_listings_it_stands_for_in_the_states(self) -> None:
        for thing in self.found:
            self.assertEqual(thing.key, thing.keys[0])
            self.assertEqual(thing.apart, self.states[thing.key].apart)


class TheStatesAreNotRewrittenTests(unittest.TestCase):
    def test_states_saved_by_the_old_rules_write_no_change_line(self) -> None:
        root = temp_root()
        reference = a_store(root)
        state = root / "state"
        (state / "market").mkdir(parents=True)
        # The old pass's states, keyed by every listing, under the old rules.
        old = {"rules": "2", "at": "2026-09-19T12:00:00+00:00",
               "things": {"1967AC7C-29D1-4DCF-B0FB-341EF02B61D8": {"name": IVMGT, "in": False, "price": None,
                                                                    "sale": False, "off": None, "past": True, "left": None},
                          "56AC3236-F3C0-4526-AB40-DA781B7478B4": {"name": IVMGT, "in": True, "price": 2500,
                                                                    "sale": False, "off": None, "past": True, "left": None}}}
        (state / "market" / "gemstore-states.json").write_text(json.dumps(old), encoding="utf-8")
        changes = G.note_what_changed(state, reference, FIXED_DAY)
        self.assertEqual([], changes)
        self.assertFalse((state / "market" / "gemstore-changes.jsonl").exists(), "no change line")
        saved = json.loads((state / "market" / "gemstore-states.json").read_text(encoding="utf-8"))
        self.assertEqual("3", saved["rules"])
        self.assertEqual(G.RULES_VERSION, saved["rules"])
        self.assertNotIn("1967AC7C-29D1-4DCF-B0FB-341EF02B61D8", saved["things"], "the folded listing's key is gone")
        self.assertIn("56AC3236-F3C0-4526-AB40-DA781B7478B4", saved["things"])


class AStarOnEitherListingTests(unittest.TestCase):
    def app(self, stars: list[Star]) -> SimpleNamespace:
        found = G.one_per_thing([a_thing("B", LACE, contents={"I": 1}), a_thing("I", LACE, code=101698)])
        view = {"aliases": G.aliases_of(found)}
        app = SimpleNamespace(stars=lambda: SimpleNamespace(watched=lambda: [s for s in stars if s.on]))
        app._his_stars = lambda view: AppState._his_stars(app, view)
        return SimpleNamespace(app=app, view=view)

    def test_a_star_on_the_folded_listing_counts_for_the_row(self) -> None:
        made = self.app([Star(key="B", name=LACE, on=True, at="2026-09-20T10:00:00+00:00")])
        starred, watched = made.app._his_stars(made.view)
        self.assertEqual({"I"}, starred)
        self.assertEqual([("I", LACE)], [(s.key, s.name) for s in watched])

    def test_two_stars_on_one_thing_are_one_the_latest(self) -> None:
        made = self.app([Star(key="B", name=LACE, on=True, at="2026-09-20T10:00:00+00:00"),
                         Star(key="I", name=LACE, on=True, at="2026-09-21T10:00:00+00:00")])
        starred, watched = made.app._his_stars(made.view)
        self.assertEqual({"I"}, starred)
        self.assertEqual(1, len(watched))
        self.assertEqual("2026-09-21T10:00:00+00:00", watched[0].at)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
