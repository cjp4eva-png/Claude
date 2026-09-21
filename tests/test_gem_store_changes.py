"""What changed in the gem store, and how anybody could know.

Since block 13 (section 3i) what moved is worked out from every thing's STATE -
compass.gemstore's, from every source together - not from two copies of the
wiki's list: the refresh job saves the states of each pass and writes down what
moved since the last one, in five kinds, keyed by the thing.  The five kinds'
tests below were the list copies' (``changes_between``, which retired with the
old box in section 6h) and are asked of the states now.

And "you own this" is the one function on the account's side (section 4).
"""

from __future__ import annotations

import datetime as _dt
import unittest

from compass import gemstore

from tests.compass_support import temp_root

AT = "2026-09-15T06:00:00+00:00"
NOW = _dt.datetime(2026, 9, 15, 12, 0, tzinfo=_dt.timezone.utc)


def a_state(name: str = "A Cape", *, in_store: bool = True, price: int | None = 400, sale: bool = False,
            past: bool = False, left: str | None = None) -> dict:
    """One thing's saved state, in the shape the refresh job keeps (gemstore.snapshot)."""
    return {"name": name, "in": in_store, "price": price if in_store else None, "sale": sale and in_store,
            "off": None, "past": past, "left": left}


def changes(before: dict, after: dict) -> list:
    return gemstore.changes_between_states(before, after, at=AT)


class FiveKindsAndEachIsAFactTests(unittest.TestCase):
    def test_something_that_was_not_there_is_new(self) -> None:
        said = changes({"k": a_state(in_store=False)}, {"k": a_state()})
        self.assertEqual([gemstore.NEW], [c.kind for c in said])
        self.assertEqual("new", said[0].words())

    def test_something_history_has_seen_before_is_back(self) -> None:
        said = changes({"k": a_state(in_store=False, past=True, left="2026-09-01T16:00:00+00:00")},
                       {"k": a_state(past=True, left="2026-09-01T16:00:00+00:00")})
        self.assertEqual([gemstore.BACK], [c.kind for c in said])
        self.assertEqual("back after 13 days away", said[0].words())

    def test_back_with_nothing_to_measure_says_so_rather_than_nought(self) -> None:
        said = changes({"k": a_state(in_store=False, past=True)}, {"k": a_state(past=True)})
        self.assertEqual(gemstore.BACK, said[0].kind)
        self.assertIn("do not say how long", said[0].words())

    def test_fewer_gems_is_a_price_down(self) -> None:
        said = changes({"k": a_state(price=800)}, {"k": a_state(price=500)})
        self.assertEqual([gemstore.PRICE_DOWN], [c.kind for c in said])
        self.assertEqual("price down, 800 to 500 gems", said[0].words())

    def test_more_gems_is_not_on_the_list_at_all(self) -> None:
        """The box was about what is worth looking at, and "it costs more now" is not."""
        self.assertEqual([], changes({"k": a_state(price=500)}, {"k": a_state(price=800)}))

    def test_a_sale_starting_is_a_sale(self) -> None:
        said = changes({"k": a_state()}, {"k": a_state(sale=True)})
        self.assertEqual([gemstore.SALE], [c.kind for c in said])
        self.assertEqual("on sale", said[0].words())

    def test_something_that_has_left_is_gone(self) -> None:
        said = changes({"k": a_state()}, {"k": a_state(in_store=False)})
        self.assertEqual([gemstore.GONE], [c.kind for c in said])
        self.assertEqual("gone", said[0].words())

    def test_two_passes_that_are_the_same_have_nothing_to_say(self) -> None:
        one = {"k": a_state(), "t": a_state("A Tome", price=200)}
        self.assertEqual([], changes(one, one))


class TheRecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()

    def test_it_is_appended_and_read_back_newest_first(self) -> None:
        gemstore.write_changes(self.root, gemstore.changes_between_states(
            {"k": a_state(in_store=False)}, {"k": a_state()}, at="2026-09-14T06:00:00+00:00"))
        gemstore.write_changes(self.root, gemstore.changes_between_states(
            {"k": a_state()}, {"k": a_state(in_store=False)}, at=AT))
        said = gemstore.read_changes(self.root)
        self.assertEqual([gemstore.GONE, gemstore.NEW], [c.kind for c in said])
        self.assertEqual(["k", "k"], [c.key for c in said], "keyed by the thing")

    def test_a_window_leaves_out_what_is_older_than_it(self) -> None:
        gemstore.write_changes(self.root, gemstore.changes_between_states(
            {"o": a_state("An Old Cape", in_store=False)}, {"o": a_state("An Old Cape")},
            at="2026-07-01T06:00:00+00:00"))
        gemstore.write_changes(self.root, gemstore.changes_between_states(
            {"k": a_state(in_store=False)}, {"k": a_state()}, at=AT))
        said = gemstore.read_changes(self.root, since="2026-09-01T00:00:00+00:00")
        self.assertEqual(["A Cape"], [c.item for c in said])

    def test_nothing_written_yet_is_an_empty_list_and_not_a_crash(self) -> None:
        self.assertEqual([], gemstore.read_changes(self.root))

    # Block 13, section 3i: "what changed" is written from every thing's state by
    # the refresh job, not from two copies of the wiki's list, so the two tests of
    # note_adoption left with it; the first run writing nothing and a pass writing
    # what moved are tests.test_the_store_state.WhatChangedTests now.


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

    # Block 13, section 3i: how long a thing was away is its own page's last
    # period, not the kept copies of the list; seen_in_history left with them.


class YouOwnThisTests(unittest.TestCase):
    """Rewritten onto the one function on the account's side (block 13, section 4):
    the skin-name lookup these asked left, and "cannot tell" left the store with it.
    Every kind is tests.test_yours_for_every_unlock now; what still proves
    something about the skins is here."""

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

    def test_with_the_skins_never_read_nothing_is_said(self) -> None:
        from compass.account import AccountState
        from compass.unlocks import UnlockIndex, owns

        self.assertIsNone(owns({"id": 1, "name": "Swaggering Cape Skin", "details": {"skins": [1]}},
                               AccountState(), UnlockIndex()))


# Block 13, section 6h: the Market tab's box "What changed in the gem store" went
# when the store got a tab of its own, and TheBoxTests went with it:
# test_a_row_carries_what_the_board_asks_for, test_the_subline_carries_the_rate_and_when_it_was_read
# and test_the_footnote_says_where_yours_comes_from were rewritten onto the store's own
# row, sub-line and foot (tests.test_the_gem_store_screen); test_the_empty_state_is_the_boards_words,
# test_with_no_kept_copy_at_all_it_says_that_instead, test_ten_rows_and_the_rest_folded and
# test_the_last_thirty_days asked of a box, an empty state, a ten-row fold and a thirty-day
# window that no longer exist.


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
