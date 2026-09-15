"""What changed in the gem store, and how anybody could know.

The wiki's list says what is on sale today and nothing about yesterday, so
"new", "back after a while" and "gone" were questions nobody could answer.  Now
every adoption keeps the copy it replaced - one per day at most - and writes
down what moved between the two.

And "you own this" is shown for skins and for nothing else, because a skin is
the one thing the API can confirm.  An outfit, an emote or a tome reads "cannot
tell", which is the whole truth about those.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass import gemstore
from compass.screens import market as screen

from tests.compass_support import temp_root

AT = "2026-09-15T06:00:00+00:00"
NOW = _dt.datetime(2026, 9, 15, 12, 0, tzinfo=_dt.timezone.utc)


def offer(item: str, cost: str = "400", section: str = "Style",
          availability: str = "available") -> dict:
    return {"item": item, "cost": cost, "section": section, "subsection": "",
            "availability": availability}


def copy_of(*offers: dict) -> dict:
    return {key: row for row, key in
            ((o, f"{o['item']}|{o['section']}|{o['subsection']}") for o in offers)}


class FiveKindsAndEachIsAFactTests(unittest.TestCase):
    def test_something_that_was_not_there_is_new(self) -> None:
        said = gemstore.changes_between(copy_of(), copy_of(offer("A Cape")), at=AT)
        self.assertEqual([gemstore.NEW], [c.kind for c in said])
        self.assertEqual("new", said[0].words())

    def test_something_history_has_seen_before_is_back(self) -> None:
        said = gemstore.changes_between(copy_of(), copy_of(offer("A Cape")),
                                        seen_before={"A Cape|Style|": "2026-09-01"}, at=AT)
        self.assertEqual([gemstore.BACK], [c.kind for c in said])
        self.assertEqual("back after 14 days away", said[0].words())

    def test_back_with_nothing_to_measure_says_so_rather_than_nought(self) -> None:
        said = gemstore.changes_between(copy_of(), copy_of(offer("A Cape")),
                                        seen_before={"A Cape|Style|": ""}, at=AT)
        self.assertEqual(gemstore.BACK, said[0].kind)
        self.assertIn("do not say how long", said[0].words())

    def test_fewer_gems_is_a_price_down(self) -> None:
        said = gemstore.changes_between(copy_of(offer("A Cape", "800")),
                                        copy_of(offer("A Cape", "500")), at=AT)
        self.assertEqual([gemstore.PRICE_DOWN], [c.kind for c in said])
        self.assertEqual("price down, 800 to 500 gems", said[0].words())

    def test_more_gems_is_not_on_the_list_at_all(self) -> None:
        """The box is about what is worth looking at, and "it costs more now"
        is not."""
        self.assertEqual([], gemstore.changes_between(copy_of(offer("A Cape", "500")),
                                                      copy_of(offer("A Cape", "800")), at=AT))

    def test_a_sale_is_the_wikis_own_word_for_it(self) -> None:
        said = gemstore.changes_between(copy_of(offer("A Cape")),
                                        copy_of(offer("A Cape", availability="on sale")), at=AT)
        self.assertEqual([gemstore.SALE], [c.kind for c in said])
        self.assertEqual("on sale", said[0].words())

    def test_something_that_has_left_is_gone(self) -> None:
        said = gemstore.changes_between(copy_of(offer("A Cape")), copy_of(), at=AT)
        self.assertEqual([gemstore.GONE], [c.kind for c in said])
        self.assertEqual("gone", said[0].words())

    def test_two_copies_that_are_the_same_have_nothing_to_say(self) -> None:
        one = copy_of(offer("A Cape"), offer("A Tome", "200"))
        self.assertEqual([], gemstore.changes_between(one, one, at=AT))


class TheRecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()

    def test_it_is_appended_and_read_back_newest_first(self) -> None:
        gemstore.write_changes(self.root, gemstore.changes_between(
            copy_of(), copy_of(offer("A Cape")), at="2026-09-14T06:00:00+00:00"))
        gemstore.write_changes(self.root, gemstore.changes_between(
            copy_of(offer("A Cape")), copy_of(), at=AT))
        said = gemstore.read_changes(self.root)
        self.assertEqual([gemstore.GONE, gemstore.NEW], [c.kind for c in said])

    def test_a_window_leaves_out_what_is_older_than_it(self) -> None:
        gemstore.write_changes(self.root, gemstore.changes_between(
            copy_of(), copy_of(offer("An Old Cape")), at="2026-07-01T06:00:00+00:00"))
        gemstore.write_changes(self.root, gemstore.changes_between(
            copy_of(), copy_of(offer("A Cape")), at=AT))
        said = gemstore.read_changes(self.root, since="2026-09-01T00:00:00+00:00")
        self.assertEqual(["A Cape"], [c.item for c in said])

    def test_nothing_written_yet_is_an_empty_list_and_not_a_crash(self) -> None:
        self.assertEqual([], gemstore.read_changes(self.root))

    def test_an_adoption_with_nothing_before_it_writes_nothing(self) -> None:
        """A first copy is not a change."""
        live = self.root / "gemstore.json"
        live.write_text(json.dumps({"entries": [offer("A Cape")]}), encoding="utf-8")
        self.assertEqual([], gemstore.note_adoption(self.root, self.root, live=live,
                                                    previous=None, at=AT))
        self.assertFalse(gemstore.changes_path(self.root).is_file())

    def test_an_adoption_writes_what_moved(self) -> None:
        before = self.root / "before.json"
        live = self.root / "gemstore.json"
        before.write_text(json.dumps({"entries": [offer("A Cape", "800")]}), encoding="utf-8")
        live.write_text(json.dumps({"entries": [offer("A Cape", "500")]}), encoding="utf-8")
        said = gemstore.note_adoption(self.root, self.root, live=live, previous=before, at=AT)
        self.assertEqual([gemstore.PRICE_DOWN], [c.kind for c in said])
        self.assertEqual(1, len(gemstore.read_changes(self.root)))


class OneCopyADayTests(unittest.TestCase):
    """The history is for answering "when did this appear" and "how long was it
    away", and a day is the resolution those questions have."""

    def test_the_kept_copy_is_named_by_its_day(self) -> None:
        import logging

        from compass.pipeline import ReferenceStore
        from tests.compass_support import make_settings
        from tests.test_reference_pipeline import FakeSource

        root = temp_root()
        source = FakeSource()
        source.keep_history = True
        try:
            store = ReferenceStore(make_settings(root), [source],
                                   logger=logging.getLogger("gw2api.reference"))
            store.refresh("estreya")
            source.upstream = {"version": "2", "rows": list(range(11))}
            store.refresh("estreya", force=True)
            history = store.source_dir("estreya") / "history"
            kept = sorted(p.name for p in history.glob("*"))
            self.assertEqual(1, len(kept), kept)
            self.assertRegex(kept[0], r"^\d{4}-\d\d-\d\d\.json$")
        finally:
            source.keep_history = False

    def test_history_remembers_when_each_offer_was_last_seen(self) -> None:
        root = temp_root()
        history = root / "history"
        history.mkdir(parents=True)
        (history / "2026-09-01.json").write_text(
            json.dumps({"entries": [offer("A Cape"), offer("A Tome")]}), encoding="utf-8")
        (history / "2026-09-10.json").write_text(
            json.dumps({"entries": [offer("A Cape")]}), encoding="utf-8")
        said = gemstore.seen_in_history(history)
        self.assertEqual("2026-09-10", said["A Cape|Style|"])
        self.assertEqual("2026-09-01", said["A Tome|Style|"])


class YouOwnThisTests(unittest.TestCase):
    def by_name(self) -> dict[str, int]:
        return gemstore.skins_by_name({1: {"name": "Swaggering Cape"},
                                       2: {"name": "Twin"}, 3: {"name": "Twin"}})

    def test_a_skin_he_has_unlocked_reads_you_own_this(self) -> None:
        self.assertEqual("you own this",
                         gemstore.owns("Swaggering Cape", self.by_name(), {1, 99}))

    def test_a_skin_he_has_not_reads_cannot_tell_and_not_no(self) -> None:
        """"cannot tell" and "you do not own this" are different claims, and
        only one of them is true of an offer the API cannot speak for."""
        self.assertEqual("cannot tell", gemstore.owns("Swaggering Cape", self.by_name(), {99}))

    def test_an_offer_that_is_not_a_skin_reads_cannot_tell(self) -> None:
        self.assertEqual("cannot tell",
                         gemstore.owns('"/Breakdance" Emote Tome', self.by_name(), {1}))

    def test_a_name_two_skins_share_is_nobody_and_reads_cannot_tell(self) -> None:
        self.assertEqual("cannot tell", gemstore.owns("Twin", self.by_name(), {2, 3}))

    def test_with_the_skins_never_read_everything_reads_cannot_tell(self) -> None:
        self.assertEqual("cannot tell", gemstore.owns("Swaggering Cape", self.by_name(), None))

    def test_the_recorders_slow_cycle_asks_for_them(self) -> None:
        from compass.account import AREA_ROWS, SLOW_AREAS

        self.assertIn("skins", SLOW_AREAS)
        self.assertEqual(("skins",), AREA_ROWS["skins"])

    def test_an_account_read_carrying_them_fills_them_in(self) -> None:
        from compass.account import AccountState

        state = AccountState()
        self.assertEqual(set(), state.skins)
        self.assertFalse(state.skins_read, "unread and none-owned never read the same")
        state._account_values([{"kind": "skins", "value": [1, 2, 3]}])
        self.assertEqual({1, 2, 3}, state.skins)
        self.assertTrue(state.skins_read)


class TheBoxTests(unittest.TestCase):
    def a_row(self, **over):
        change = gemstore.Change(kind=gemstore.NEW, item="A Cape", section="Style", gems=500,
                                 at=AT)
        return screen.gem_row(change, gold=190_000, owned="you own this", now=NOW, **over)

    def test_a_row_carries_what_the_board_asks_for(self) -> None:
        row = self.a_row()
        self.assertEqual("today", row["when"])
        self.assertEqual("A Cape", row["item"])
        self.assertEqual("new", row["what"])
        self.assertEqual("Style", row["section"])
        self.assertEqual("500", row["gems"])
        self.assertEqual(190_000, row["gold"])
        self.assertEqual("you own this", row["owned"])

    def test_the_empty_state_is_the_boards_words(self) -> None:
        said = screen.gems_box([], since="10 September", listed=689, on_sale=566,
                               checked="14 September 20:23")["empty"]
        self.assertEqual("Nothing has changed since 10 September, when Compass began keeping the "
                         "store list: 566 of 689 listed items are on sale now. Checked "
                         "14 September 20:23.", said)

    def test_with_no_kept_copy_at_all_it_says_that_instead(self) -> None:
        self.assertEqual(screen.GEMS_NO_HISTORY, screen.gems_box([])["empty"])

    def test_the_subline_carries_the_rate_and_when_it_was_read(self) -> None:
        box = screen.gems_box([], rate_words="100 gems = 40g 00s 00c", rate_at=AT)
        self.assertIn("100 gems = 40g 00s 00c at today's rate (", box["subline"])

    def test_ten_rows_and_the_rest_folded(self) -> None:
        rows = [self.a_row() for _ in range(14)]
        box = screen.gems_box(rows)
        self.assertEqual(10, box["shown"])
        self.assertEqual(4, box["more"])

    def test_the_footnote_says_why_most_rows_cannot_tell(self) -> None:
        self.assertIn("never a guess", screen.gems_box([])["note"])

    def test_the_last_thirty_days(self) -> None:
        self.assertEqual(30, screen.GEM_DAYS)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
