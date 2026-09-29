"""The rates and the plans' age keep their truth (block 34, section 10 (c) to (f); the check of 687be43,
Findings 12, 8, 11 and 13).

(c) While the plans were first read the Command Center's Do next line said a prices age fresher than the
    truth ("prices from 15:57, 2 min ago" for about 25 s); the phone passed the raw stamp.  Both say the
    "being worked out" words now, and no age.
(d) A save from an older copy in memory wiped another program's re-pricing: the writer re-reads the file
    under its lock, and a rate on disk is overwritten only by one worked out later.
(e) An order-book sweep counted as "moved" by its time alone: 30 of 38 walked rates walk the watch-list
    books swept every 5 minutes, so a Projects open walked Badge of Honor again to the same value.  Each
    walked book's content is kept with the rate as a mark; a newer sweep moves it only when one changed.
(f) The typed `compass currencies` stamped every rate, the gem included, with the prices' time: it stamps
    as the windows do.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import inspect
import json
import shutil
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass.graph.currencies import GEM_ID, CurrencyRate, CurrencyRates, Rung
from compass.graph.factory import books_moved, rests_on, stale_currencies, stamp_rates
from compass.graph.loaders import book_mark, book_marks_read, books_read, prices_read
from compass.graph.model import Book, Tier
from compass.screens.ages import BEING_WORKED_OUT

from tests.compass_support import temp_root
from tests.test_the_rates_follow_what_they_rest_on import OLD, SWEEP, World, derived

ROOT = Path(__file__).resolve().parents[1]
UTC = _dt.timezone.utc


def rate(cid: int, value: int, worked: str, *, priced_from: str = OLD) -> CurrencyRate:
    return CurrencyRate(cid, f"Token {cid}", "derived", [Rung(1000, 1000, value, ("sold",))], priced_from=priced_from,
                        worked_at=worked)


class TheAgeWhileThePlansAreRead(unittest.TestCase):
    def test_the_command_centers_line_says_the_words_and_no_age(self) -> None:
        from compass.projects.model import ProjectStore
        from compass.screens import command

        store = ProjectStore([])
        now = _dt.datetime(2026, 9, 29, 16, 0, tzinfo=UTC)
        reading = command.build(store, {}, prices_from="2026-09-29T15:57:00+00:00", reading=True, now=now)
        subline = reading["do_next"]["subline"]
        self.assertIn(BEING_WORKED_OUT, subline)
        self.assertNotIn("prices from", subline)
        ready = command.build(store, {}, prices_from="2026-09-29T15:57:00+00:00", now=now)
        self.assertIn("prices from", ready["do_next"]["subline"], "once read, the age as ever")

    def test_the_phone_says_the_same_and_never_asks_for_the_stamp(self) -> None:
        from compass.mcp import tools

        state = mock.MagicMock()
        state.command_center.return_value = {"reading": True, "do_next": {"actions": []}, "checklist": {}}
        state.pricing_now.return_value = False
        questions = tools.Questions(world=SimpleNamespace(state=state))
        with mock.patch.object(tools.Questions, "_not_loaded", return_value=None), \
                mock.patch.object(tools.Questions, "_plans", return_value=None), \
                mock.patch.object(tools.Questions, "_account_age", return_value="4 minutes ago"):
            said = questions.whats_next_today()
        self.assertEqual(BEING_WORKED_OUT, self.plans_prices(said))
        state.prices_behind_the_plans.assert_not_called()
        state.command_center.return_value = {"reading": False, "do_next": {"actions": []}, "checklist": {}}
        state.pricing_now.return_value = True
        with mock.patch.object(tools.Questions, "_not_loaded", return_value=None), \
                mock.patch.object(tools.Questions, "_plans", return_value=None), \
                mock.patch.object(tools.Questions, "_account_age", return_value="4 minutes ago"):
            self.assertEqual(BEING_WORKED_OUT, self.plans_prices(questions.whats_next_today()))

    @staticmethod
    def plans_prices(said: dict) -> str:
        found = []

        def walk(value) -> None:  # noqa: ANN001
            if isinstance(value, dict):
                if "plans_prices" in value:
                    found.append(value["plans_prices"])
                for inner in value.values():
                    walk(inner)
            elif isinstance(value, list):
                for inner in value:
                    walk(inner)

        walk(said)
        return found[0] if found else ""


class ASaveKeepsANewerRate(unittest.TestCase):
    def test_the_checks_scenario(self) -> None:
        path = temp_root() / "currency-rates.json"
        early, a_time, b_time = "2026-09-15T18:49:57+00:00", "2026-09-29T15:00:00+00:00", "2026-09-29T15:05:00+00:00"
        CurrencyRates(rates={cid: rate(cid, 100, early) for cid in (2, 15, 23)} | {GEM_ID: rate(GEM_ID, 2500, early)}
                      ).save(path)
        mine = CurrencyRates.load(path)                                   # program B's copy, read now
        theirs = CurrencyRates.load(path)                                 # program A's
        for cid in (2, 15, 23):
            theirs.rates[cid] = rate(cid, 777, a_time)                    # A re-prices three rates, and saves
        theirs.save(path)
        mine.rates[GEM_ID] = rate(GEM_ID, 2600, b_time)                   # B follows a newer exchange, and saves
        mine.save(path)
        kept = CurrencyRates.load(path)
        self.assertEqual({2: 777, 15: 777, 23: 777}, {cid: kept.rates[cid].rungs[0].value for cid in (2, 15, 23)},
                         "A's three values stay")
        self.assertEqual(2600, kept.rates[GEM_ID].rungs[0].value, "B's newer gem is written")
        self.assertEqual(777, mine.rates[2].rungs[0].value, "and B's own copy takes A's newer rates too")

    def test_a_rate_only_the_file_holds_is_kept_and_a_tie_is_ours(self) -> None:
        path = temp_root() / "currency-rates.json"
        at = "2026-09-29T15:00:00+00:00"
        CurrencyRates(rates={9: rate(9, 5, at), 10: rate(10, 5, at)}).save(path)
        CurrencyRates(rates={10: rate(10, 6, at)}).save(path)
        kept = CurrencyRates.load(path)
        self.assertEqual({9: 5, 10: 6}, {cid: r.rungs[0].value for cid, r in kept.rates.items()})

    def test_a_rate_with_no_stamp_is_never_the_newer_one(self) -> None:
        path = temp_root() / "currency-rates.json"
        CurrencyRates(rates={9: rate(9, 5, "")}).save(path)
        CurrencyRates(rates={9: rate(9, 6, "2026-09-29T15:00:00+00:00")}).save(path)
        self.assertEqual(6, CurrencyRates.load(path).rates[9].rungs[0].value)
        CurrencyRates(rates={9: rate(9, 7, "")}).save(path)
        self.assertEqual(6, CurrencyRates.load(path).rates[9].rungs[0].value,
                         "a copy with no stamp never overwrites one worked out at a known time")

    def test_it_reads_again_under_the_files_lock(self) -> None:
        body = inspect.getsource(CurrencyRates.save)
        self.assertLess(body.index("with FileLock(path):"), body.index("CurrencyRates.load(path)"))
        self.assertLess(body.index("CurrencyRates.load(path)"), body.index("replace_patiently(tmp, path)"))


def book(item: int, price: int, quantity: int, at: str) -> Book:
    return Book(item, (Tier(price, quantity),), (Tier(price + 10, quantity),), at, "listings-watch")


class ASweepMovesARateOnlyByItsBooks(unittest.TestCase):
    WALKED, NEWER = "2026-09-28T15:00:00+00:00", "2026-09-28T15:05:00+00:00"   # both before the prices sweep

    def world(self, same: bool) -> tuple[World, CurrencyRate]:
        world = World(self)
        item = world.item
        was = book(item, 500, 40, self.WALKED)
        walked = derived(15, world.spent, books={"listings-watch": self.WALKED})
        walked.spent_book_marks = {str(item): book_mark(was)}
        walked.worked_at = "2026-09-28T15:00:30+00:00"
        world.graph.currency_rates.rates[15] = walked
        now = book(item, 500 if same else 501, 40, self.NEWER)            # a newer sweep of the same book
        world.market._books[item] = now
        world.market._book_loaded_for.add(item)
        world.market.watch_at = self.NEWER
        return world, walked

    def test_a_newer_sweep_of_the_same_books_moves_nothing(self) -> None:
        world, walked = self.world(same=True)
        self.assertFalse(books_moved(walked, world.graph))
        self.assertEqual(set(), stale_currencies(world.graph, {15}, now_asked=True))
        self.assertEqual(self.NEWER, rests_on(walked, world.graph), "as fresh as the sweep that read it again")

    def test_a_book_really_changed_moves_it(self) -> None:
        world, walked = self.world(same=False)
        self.assertTrue(books_moved(walked, world.graph))
        self.assertEqual({15}, stale_currencies(world.graph, {15}, now_asked=True))
        self.assertEqual(OLD, rests_on(walked, world.graph))

    def test_a_figure_from_before_the_marks_goes_by_the_sweeps_times(self) -> None:
        world, walked = self.world(same=True)
        walked.spent_book_marks = None
        self.assertTrue(books_moved(walked, world.graph))

    def test_the_mark_is_the_books_content_not_its_time(self) -> None:
        self.assertEqual(book_mark(book(1, 5, 2, "a")), book_mark(book(1, 5, 2, "b")))
        self.assertNotEqual(book_mark(book(1, 5, 2, "a")), book_mark(book(1, 5, 3, "a")))
        self.assertNotEqual(book_mark(book(1, 5, 2, "a")),
                            book_mark(dataclasses.replace(book(1, 5, 2, "a"), sells=())))
        self.assertEqual("-", book_mark(None))

    def test_a_walk_keeps_each_book_it_read_and_the_memo_counts_them_again(self) -> None:
        world = World(self)
        item = world.ref.items[world.item]
        with prices_read(), books_read(), book_marks_read() as first:
            world.graph.value(item, 3)
        with prices_read(), books_read(), book_marks_read() as again:
            world.graph.value(item, 3)                                    # served from the memo
        self.assertEqual(first, again)
        source = (ROOT / "compass" / "graph" / "currencies.py").read_text(encoding="utf-8")
        self.assertIn("known[cid].spent_book_marks = dict(marks)", source)

    def test_the_marks_round_trip_through_the_file(self) -> None:
        path = temp_root() / "currency-rates.json"
        walked = rate(15, 5, "2026-09-29T15:00:00+00:00")
        walked.spent_book_marks = {"19721": "abc"}
        CurrencyRates(rates={15: walked}).save(path)
        self.assertEqual({"19721": "abc"}, CurrencyRates.load(path).rates[15].spent_book_marks)


class TheTypedCommandStampsAsTheWindowsDo(unittest.TestCase):
    def test_the_gem_keeps_its_exchange_and_a_walked_rate_the_older_of_prices_and_books(self) -> None:
        graph = SimpleNamespace(market=SimpleNamespace(prices_at="2026-09-29T15:10:00+00:00"))
        gem = rate(GEM_ID, 2500, "", priced_from="2026-09-29T14:07:42+00:00")
        walked = rate(15, 5, "", priced_from="")
        walked.spent_books = {"listings-watch": "2026-09-29T15:05:00+00:00"}
        plain = rate(20, 5, "", priced_from="")
        stamp_rates(CurrencyRates(rates={GEM_ID: gem, 15: walked, 20: plain}), graph, "2026-09-29T15:11:00+00:00")
        self.assertEqual(("2026-09-29T14:07:42+00:00", "2026-09-29T15:05:00+00:00", "2026-09-29T15:10:00+00:00"),
                         (gem.priced_from, walked.priced_from, plain.priced_from))
        self.assertEqual({"2026-09-29T15:11:00+00:00"}, {gem.worked_at, walked.worked_at, plain.worked_at})

    def test_the_command_and_the_windows_stamp_through_the_one_function(self) -> None:
        from compass import cli
        from compass.graph import factory

        self.assertIn("stamp_rates(rates, graph)", inspect.getsource(cli.cmd_currencies))
        self.assertNotIn("rate.priced_from = graph.market.prices_at", inspect.getsource(cli.cmd_currencies))
        self.assertIn("stamp_rates(priced, graph)", inspect.getsource(factory.ensure_rates))


if __name__ == "__main__":
    unittest.main()
