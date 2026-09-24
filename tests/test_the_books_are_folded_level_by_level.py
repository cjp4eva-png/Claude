"""Sold and filled counted level by level from the hourly full books (block 15,
section 2; list item 98).

The rule, the owner's of 22 September: between two consecutive full books, on
the sell side sorted lowest first, units gone from the lowest level are sold; a
whole level gone, the next is walked the same way; units gone from a level below
one still there are withdrawn.  The buy side the same shape from the highest buy
order.  A level that grew counts nothing; an empty side is no evidence.

The fold writes one point per item that moved into the series store's own day
folders, the recorder folds every new book on its own thread and backfills the
week at its first start, and a window that counts movement says so in place
until the fold can answer.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import unittest
from pathlib import Path

from compass import moves as M
from compass.moves import Moved, MovesFolder, MovesStore, fold_item, fold_pair, fold_side, levels
from tests.compass_support import temp_root

UTC = _dt.timezone.utc


def a_book(folder: Path, when: _dt.datetime, rows: dict[int, dict], *, complete: bool = True,
           order: list[int] | None = None) -> Path:
    """One hourly full book as the recorder writes it: a header, a row per item,
    a trailer; named by the second the sweep started."""
    day = folder / when.strftime("%Y-%m-%d")
    day.mkdir(parents=True, exist_ok=True)
    path = day / f"{when:%H%M%S}-abcdef01.jsonl.gz"
    lines = [json.dumps({"_compass": {"kind": "listings", "job": "listings", "started_at": when.isoformat()}})]
    for item_id in (order or sorted(rows)):
        row = rows[item_id]
        lines.append(json.dumps({"id": item_id,
                                 "buys": [{"listings": 1, "unit_price": p, "quantity": q} for p, q in row.get("buys", ())],
                                 "sells": [{"listings": 1, "unit_price": p, "quantity": q} for p, q in row.get("sells", ())]}))
    if complete:
        lines.append(json.dumps({"_compass_end": {"complete": True, "records": len(rows)}}))
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return path


#: The five cases, as sell sides (lowest first) - the buy side is the same shape
#: from the highest buy order.
PARTLY = ([(100, 5), (101, 3)], [(100, 3), (101, 3)])                       # 2 gone from the lowest level
WHOLE_THEN_PARTLY = ([(100, 5), (101, 3), (102, 4)], [(101, 1), (102, 4)])   # 5 + 2: the walk goes on
DEEPER_UNDER_A_TOP = ([(100, 5), (105, 10)], [(100, 5), (105, 9)])           # the top stayed: 1 pulled
GREW = ([(100, 5)], [(100, 8)])                                              # hides sales: nothing
EMPTY_SIDE = ([(100, 5)], [])                                                # no evidence


class TheRuleTests(unittest.TestCase):
    def test_a_level_partly_gone_is_sold(self) -> None:
        self.assertEqual((2, 0), fold_side(*PARTLY))

    def test_a_whole_level_gone_and_the_next_partly_walks_on(self) -> None:
        self.assertEqual((7, 0), fold_side(*WHOLE_THEN_PARTLY))

    def test_a_deeper_level_gone_under_an_unchanged_top_is_pulled_not_sold(self) -> None:
        self.assertEqual((0, 1), fold_side(*DEEPER_UNDER_A_TOP))

    def test_a_level_that_grew_counts_nothing(self) -> None:
        self.assertEqual((0, 0), fold_side(*GREW))

    def test_an_empty_side_in_either_book_is_no_evidence(self) -> None:
        self.assertEqual((0, 0), fold_side(*EMPTY_SIDE))
        self.assertEqual((0, 0), fold_side([], [(100, 5)]))

    def test_a_partly_gone_level_stops_the_walk(self) -> None:
        # 3 gone from the lowest, then a whole level below it gone too: that one is pulled.
        self.assertEqual((3, 4), fold_side([(100, 5), (101, 4)], [(100, 2)]))

    def test_the_buy_side_is_the_same_shape_the_other_way_up(self) -> None:
        # Highest buy order first: 2 filled from the top, the level under it untouched.
        self.assertEqual((2, 0), fold_side([(90, 5), (89, 3)], [(90, 3), (89, 3)]))
        one = fold_item([(100, 5)], [(90, 5), (89, 3)], [(100, 4)], [(90, 5), (89, 1)])
        self.assertEqual(Moved(sold=1, filled=0, withdrawn=0, cancelled=2), one)

    def test_levels_are_read_best_first_from_the_books_own_rows(self) -> None:
        raw = [{"unit_price": 105, "quantity": 2}, {"unit_price": 100, "quantity": 5}, {"quantity": 9}]
        self.assertEqual([(100, 5), (105, 2)], levels(raw, best_first=False))
        self.assertEqual([(105, 2), (100, 5)], levels(raw, best_first=True))
        self.assertEqual([(100, 5)], levels(raw, best_first=False, cut=1))

    def test_the_totals_are_never_compared(self) -> None:
        """Permanent Bank Access Contract's week: the totals fell by 1,395 while
        the top order stayed, and none of it was a trade."""
        before = [(45000000, 1), (44000000, 1), (100, 1395)]
        after = [(45000000, 1), (44000000, 1)]
        self.assertEqual((0, 1395), fold_side(before, after), "1,395 pulled from far below the top")


class APairOfBooksTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.listings = self.root / "archive" / "market" / "listings"
        self.t0 = _dt.datetime(2026, 9, 22, 13, 2, 9, tzinfo=UTC)
        self.t1 = self.t0 + _dt.timedelta(hours=1)
        before = {1: {"sells": PARTLY[0], "buys": [(90, 5), (89, 3)]},
                  2: {"sells": WHOLE_THEN_PARTLY[0], "buys": [(50, 2)]},
                  3: {"sells": DEEPER_UNDER_A_TOP[0], "buys": []},
                  4: {"sells": GREW[0], "buys": [(10, 1)]},
                  5: {"sells": EMPTY_SIDE[0], "buys": [(10, 1)]},
                  6: {"sells": [(7, 7)], "buys": [(6, 6)]}}
        after = {1: {"sells": PARTLY[1], "buys": [(90, 3), (89, 3)]},
                 2: {"sells": WHOLE_THEN_PARTLY[1], "buys": [(50, 2)]},
                 3: {"sells": DEEPER_UNDER_A_TOP[1], "buys": []},
                 4: {"sells": GREW[1], "buys": [(10, 1)]},
                 5: {"sells": EMPTY_SIDE[1], "buys": [(10, 1)]},
                 7: {"sells": [(7, 7)], "buys": [(6, 6)]}}          # 6 gone, 7 new: no evidence either way
        self.before = a_book(self.listings, self.t0, before)
        self.after = a_book(self.listings, self.t1, after)

    def test_every_case_in_one_pair(self) -> None:
        pair = fold_pair(self.before, self.after)
        self.assertTrue(pair.complete)
        self.assertEqual((self.t0.isoformat(), self.t1.isoformat()), (pair.started, pair.ended))
        self.assertEqual({1: Moved(sold=2, filled=2), 2: Moved(sold=7), 3: Moved(withdrawn=1)}, pair.moved)

    def test_a_book_out_of_id_order_is_folded_all_the_same(self) -> None:
        shuffled = a_book(self.listings, self.t1 + _dt.timedelta(hours=1),
                          {1: {"sells": [(100, 1), (101, 3)], "buys": [(90, 3), (89, 3)]},
                           3: {"sells": [(100, 5), (105, 9)], "buys": []},
                           2: {"sells": [(101, 1), (102, 4)], "buys": [(50, 2)]}}, order=[3, 1, 2])
        pair = fold_pair(self.after, shuffled)
        self.assertEqual({1: Moved(sold=2)}, pair.moved)

    def test_a_cut_book_is_not_a_pair(self) -> None:
        cut = a_book(self.listings, self.t1 + _dt.timedelta(hours=1), {1: {"sells": [(100, 1)], "buys": []}},
                     complete=False)
        pair = fold_pair(self.after, cut)
        self.assertFalse(pair.complete)


class TheStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.store = MovesStore(self.root / "state" / "market" / "series")
        self.t0 = _dt.datetime(2026, 9, 22, 13, 2, 9, tzinfo=UTC)

    def pair(self, hours: int, moved: dict[int, Moved]) -> M.Pair:
        t0 = self.t0 + _dt.timedelta(hours=hours)
        return M.Pair(before=Path(f"b{hours}.jsonl.gz"), after=Path(f"a{hours}.jsonl.gz"),
                      started=t0.isoformat(), ended=(t0 + _dt.timedelta(hours=1)).isoformat(), moved=moved)

    def test_a_pair_is_one_line_per_bucket_in_the_later_books_day(self) -> None:
        self.store.write_pair(self.pair(0, {1: Moved(sold=2), 65: Moved(filled=3), 2: Moved(withdrawn=1)}))
        day = self.root / "state" / "market" / "series" / "2026-09-22"
        one = json.loads((day / "1.moves.jsonl").read_text(encoding="utf-8"))
        self.assertEqual({"1": [2, 0, 0, 0], "65": [0, 3, 0, 0]}, one["i"])
        self.assertEqual((self.t0.isoformat(), (self.t0 + _dt.timedelta(hours=1)).isoformat()), (one["t0"], one["t1"]))
        self.assertTrue((day / "2.moves.jsonl").is_file())
        self.assertEqual(["a0.jsonl.gz"], self.store.folded()["books"])

    def test_a_window_sums_the_pairs_that_end_inside_it(self) -> None:
        self.store.write_pair(self.pair(0, {1: Moved(sold=2)}))
        self.store.write_pair(self.pair(1, {1: Moved(sold=3, filled=1)}))
        self.store.write_pair(self.pair(30, {1: Moved(sold=100)}))               # another day
        since, until = self.t0, self.t0 + _dt.timedelta(hours=2)
        self.assertEqual({1: Moved(sold=5, filled=1)}, self.store.moved_over(since, until))
        self.assertEqual({}, self.store.moved_over(self.t0 - _dt.timedelta(days=2), self.t0))
        self.assertEqual({1: Moved(sold=105, filled=1)},
                         self.store.moved_over(self.t0, self.t0 + _dt.timedelta(days=3)))

    def test_the_same_pair_twice_is_one_pair(self) -> None:
        self.store.write_pair(self.pair(0, {1: Moved(sold=2)}))
        self.store.write_pair(self.pair(0, {1: Moved(sold=2)}))
        self.assertEqual({1: Moved(sold=2)}, self.store.moved_over(self.t0, self.t0 + _dt.timedelta(hours=2)))

    def test_a_finished_day_compressed_by_the_series_store_still_reads(self) -> None:
        from compass.series import SeriesStore

        self.store.write_pair(self.pair(0, {1: Moved(sold=2)}))
        SeriesStore(self.store.root)._compress_day("2026-09-22")
        day = self.root / "state" / "market" / "series" / "2026-09-22"
        self.assertTrue((day / "1.moves.jsonl.gz").is_file())
        self.assertFalse((day / "1.moves.jsonl").exists())
        self.assertEqual({1: Moved(sold=2)}, self.store.moved_over(self.t0, self.t0 + _dt.timedelta(hours=2)))

    def test_the_price_points_do_not_read_the_folds_files(self) -> None:
        from compass.series import SeriesStore

        self.store.write_pair(self.pair(0, {1: Moved(sold=2)}))
        self.assertEqual([], SeriesStore(self.store.root).read(1))


class WhatTheWindowsSayTests(unittest.TestCase):
    def test_nothing_folded_and_no_backfill_known(self) -> None:
        store = MovesStore(temp_root() / "series")
        self.assertEqual(M.COUNTING_NOTHING_YET, store.counting_words())

    def test_the_backfill_running(self) -> None:
        store = MovesStore(temp_root() / "series")
        store.mark_backfill(40, 166, finished=False)
        self.assertEqual("counting the week's books, 40 of 166 done", store.counting_words())

    def test_the_backfill_done(self) -> None:
        store = MovesStore(temp_root() / "series")
        store.write_pair(M.Pair(before=Path("b"), after=Path("a"), started="2026-09-22T13:02:09+00:00",
                                ended="2026-09-22T14:02:09+00:00", moved={1: Moved(sold=1)}))
        store.mark_backfill(166, 166, finished=True)
        self.assertEqual("", store.counting_words())


class TheFolderTests(unittest.TestCase):
    """The recorder's own thread: every pair on this PC at the first start,
    oldest first, then each new book against the one before it."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.listings = self.root / "archive" / "market" / "listings"
        self.store = MovesStore(self.root / "state" / "market" / "series")
        self.t0 = _dt.datetime(2026, 9, 22, 13, 2, 9, tzinfo=UTC)
        self.published = 0
        self.folder = MovesFolder(self.store, self.listings, on_folded=self._published)
        for hour, quantity in enumerate((10, 8, 8, 5)):
            a_book(self.listings, self.t0 + _dt.timedelta(hours=hour),
                   {1: {"sells": [(100, quantity)], "buys": [(90, 5)]}})

    def _published(self) -> None:
        self.published += 1

    def test_the_backfill_folds_every_pair_oldest_first_and_says_how_far_it_is(self) -> None:
        pending, of = self.folder.pairs()
        self.assertEqual((3, 3), (len(pending), of))
        self.assertEqual(2, self.folder.fold_now(limit=2))
        self.assertEqual({"done": 2, "of": 3, "finished": False}, {k: self.store.folded()["backfill"][k]
                                                                   for k in ("done", "of", "finished")})
        self.assertEqual("folding the week's books: 2 of 3", self.folder.doing)
        self.assertEqual("counting the week's books, 2 of 3 done", self.store.counting_words())
        self.assertEqual(1, self.folder.fold_now())
        self.assertTrue(self.store.folded()["backfill"]["finished"])
        self.assertEqual("", self.folder.doing)
        self.assertEqual("", self.store.counting_words())
        self.assertEqual(3, self.published, "each pair folded is published")
        moved = self.store.moved_over(self.t0, self.t0 + _dt.timedelta(hours=4))
        self.assertEqual({1: Moved(sold=5)}, moved, "10 -> 8 -> 8 -> 5: 2 sold, then 3")

    def test_a_new_book_is_one_more_pair_and_the_first_book_is_nobodys_pair(self) -> None:
        self.folder.fold_now()
        a_book(self.listings, self.t0 + _dt.timedelta(hours=4), {1: {"sells": [(100, 4)], "buys": [(90, 5)]}})
        pending, of = self.folder.pairs()
        self.assertEqual((1, 4), (len(pending), of))
        self.assertEqual(1, self.folder.fold_now())
        self.assertEqual({"done": 4, "of": 4, "finished": True}, {k: self.store.folded()["backfill"][k]
                                                                  for k in ("done", "of", "finished")})

    def test_a_days_books_are_owed_until_folded_so_the_day_does_not_leave(self) -> None:
        day = self.listings / "2026-09-22"
        self.assertEqual(4, len(self.folder.owed_in(day)), "the four books of the three pairs, the first as the "
                                                           "earlier book of the first pair (block 18)")
        self.folder.fold_now()
        self.assertEqual([], self.folder.owed_in(day))

    def test_the_thread_folds_and_stops(self) -> None:
        self.folder.wake()
        self.assertTrue(self.folder.wait(60.0), "the thread finished the three pairs")
        self.folder.stop()
        self.assertTrue(self.store.folded()["backfill"]["finished"])
        self.assertEqual(3, self.store.folded()["pairs"])
        self.assertEqual(3, self.folder.health()["pairs"])

    def test_the_fold_writes_only_under_the_state_directory(self) -> None:
        self.folder.fold_now()
        written = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file()
                         and "archive" not in p.parts)
        self.assertTrue(written, "something was written")
        self.assertTrue(all(one.startswith("state/market/series/") for one in written), written)


class TheRecorderFoldsAfterAFullBookSweepTests(unittest.TestCase):
    def test_the_recorder_wakes_the_fold_after_a_full_book_sweep_and_at_its_start(self) -> None:
        source = (Path(__file__).resolve().parent.parent / "compass" / "market.py").read_text(encoding="utf-8")
        self.assertIn('if job.name == "listings" and run.ok:\n', source)
        self.assertIn("self.moves_folder.wake()", source)
        started = source[source.index("self._start_merging()\n"):]
        self.assertLess(started.index("self.moves_folder.wake()"), started.index("while not stop.is_set():"),
                        "the backfill starts with the recorder, before its first cycle")
        self.assertIn("self.moves_folder.stop()", source)
        self.assertIn('"moves": self._moves_health()', source)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
