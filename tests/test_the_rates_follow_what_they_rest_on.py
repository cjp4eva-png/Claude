"""Block 31, section 5: every currency rate follows what it rests on (THE list item 171).

Phone 1's Warbringer answer said "prices from 14:49, 12.2 days ago" while the price
records were minutes old; his Projects screen said the same.  A rate kept its first
stamp for as long as nothing it spent moved, so a plan paying in Badges of Honor was
"12 days old" though every price under it had been read again, unchanged, five minutes
before.  And the gem's rate in the rates file stood at 11 September's exchange for two
weeks: nothing a sweep changes is a price it spends.

Now each rate says when the newest price or exchange rate under it was taken:
- gold and a figure from his settings rest on no price;
- the gem rests on the gem exchange, and is worked out again when the recorded exchange
  moves - and every rate priced through gems with it;
- a derived rate whose prices a newer sweep read again unchanged rests on that sweep;
  one priced through another currency moves when that one does, and is never fresher.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import unittest
from pathlib import Path
from unittest import mock

from compass.graph import Graph
from compass.graph.currencies import (COIN_ID, GEM_ID, CurrencyRate, CurrencyRates, Rung, exchange_rate,
                                      rungs_of)
from compass.graph.factory import (follow_the_exchange, gem_moved, prices_behind_the_rates, rates_moved,
                                   rates_path, rests_on, stale_currencies)
from compass.graph.loaders import Exchange, ExchangeRung

from tests.compass_support import make_settings, temp_root
from tests.test_graph import build_world

ROOT = Path(__file__).resolve().parent.parent
OLD = "2026-09-15T18:49:57.720330+00:00"            # the stamp behind "14:49, 12.2 days ago"
SWEEP = "2026-09-28T15:40:03+00:00"


def exchange(at: str, coins_per_gem: int) -> Exchange:
    return Exchange((ExchangeRung(100, coins_per_gem + 40, 100),),
                    (ExchangeRung(100, coins_per_gem, 100), ExchangeRung(10000, coins_per_gem + 20, 10000)), at)


def derived(cid: int, spent: dict | None, *, through: dict | None = None, priced_from: str = OLD,
            value: int = 5000, books: dict | None = None) -> CurrencyRate:
    return CurrencyRate(cid, f"Token {cid}", "derived", [Rung(1000, 1000, value, ("sold",))],
                        priced_from=priced_from, spent_prices=spent, spent_rates=through or {},
                        worked_at=_dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
                        spent_books={} if books is None else books)


class World:
    def __init__(self, test: unittest.TestCase) -> None:
        self.root = temp_root()
        test.addCleanup(shutil.rmtree, self.root, True)
        self.ref, self.market = build_world(self.root)
        self.settings = make_settings(self.root)
        self.graph = Graph(self.ref, self.market)
        self.item = next(iter(self.market.prices))
        price = self.market.prices[self.item]
        self.spent = {self.item: [price.buy_price, price.sell_price]}
        self.market.prices_at = SWEEP
        self.graph.currency_rates = CurrencyRates(priced_from="2026-09-11T04:25:43.216692+00:00")

    def move_the_price(self) -> None:
        import dataclasses

        price = self.market.prices[self.item]
        self.market.prices[self.item] = dataclasses.replace(price, sell_price=(price.sell_price or 0) + 11)


class WhatEachRestsOnTests(unittest.TestCase):
    def test_a_rate_whose_prices_a_newer_sweep_read_again_is_as_fresh_as_that_sweep(self) -> None:
        world = World(self)
        rate = derived(15, world.spent)
        self.assertEqual(SWEEP, rests_on(rate, world.graph))

    def test_a_rate_whose_prices_moved_is_as_old_as_its_own_stamp(self) -> None:
        world = World(self)
        rate = derived(15, world.spent)
        world.move_the_price()
        self.assertEqual(OLD, rests_on(rate, world.graph))

    def test_a_rate_that_never_kept_its_prices_cannot_be_confirmed(self) -> None:
        world = World(self)
        self.assertEqual(OLD, rests_on(derived(15, None), world.graph))
        self.assertEqual("2026-09-11T04:25:43.216692+00:00",
                         rests_on(derived(15, None, priced_from=""), world.graph, world.graph.currency_rates.priced_from),
                         "no stamp of its own: the file's")

    def test_a_rate_that_spends_no_price_rests_on_the_prices_in_hand(self) -> None:
        world = World(self)
        self.assertEqual(SWEEP, rests_on(derived(20, {}), world.graph))

    def test_gold_and_his_own_figures_rest_on_no_price(self) -> None:
        world = World(self)
        coin = CurrencyRate(COIN_ID, "Coin", "coin", [Rung(1000, 1000, 1000, ("gold is gold",))], priced_from=OLD)
        mine = CurrencyRate(50, "Festival Token", "override", [Rung(1000, 1000, 9000, ("manual",))], priced_from="")
        self.assertEqual(SWEEP, rests_on(coin, world.graph))
        self.assertEqual(SWEEP, rests_on(mine, world.graph))

    def test_the_gem_rests_on_the_exchange_recording(self) -> None:
        world = World(self)
        world.market.exchange = exchange("2026-09-28T14:07:42+00:00", 2584)
        gem = exchange_rate(world.graph)
        self.assertEqual("2026-09-28T14:07:42+00:00", gem.priced_from)
        self.assertEqual("2026-09-28T14:07:42+00:00", rests_on(gem, world.graph))

    def test_never_fresher_than_a_currency_it_is_priced_through(self) -> None:
        world = World(self)
        karma = derived(2, None)                                        # its own prices never kept
        world.graph.currency_rates.rates[2] = karma
        mosaic = derived(35, world.spent, through={2: rungs_of(karma)})
        self.assertEqual(OLD, rests_on(mosaic, world.graph))
        karma.spent_prices = dict(world.spent)
        self.assertEqual(SWEEP, rests_on(mosaic, world.graph))


class TheBooksItWalkedTests(unittest.TestCase):
    """A currency's value walks the order books of what it buys: a newer book sweep can
    move it as surely as a newer price (block 26's record kept prices alone, and
    Badges of Honor, Testimonies and WvW Skirmish Claim Tickets were walked from books
    and kept an empty one)."""

    def test_it_rests_on_the_older_of_the_prices_and_the_books_it_walked(self) -> None:
        world = World(self)
        world.market.listings_at = "2026-09-28T15:05:00+00:00"
        rate = derived(15, world.spent, books={"listings": "2026-09-28T15:05:00+00:00"})
        self.assertEqual("2026-09-28T15:05:00+00:00", rests_on(rate, world.graph))

    def test_a_newer_book_sweep_makes_it_as_old_as_its_stamp_and_stale(self) -> None:
        world = World(self)
        world.market.listings_at = "2026-09-28T16:05:00+00:00"
        rate = derived(15, world.spent, books={"listings": "2026-09-28T15:05:00+00:00"})
        rate.worked_at = "2026-09-28T10:00:00+00:00"
        world.graph.currency_rates.rates[15] = rate
        self.assertEqual(OLD, rests_on(rate, world.graph))
        self.assertEqual({15}, stale_currencies(world.graph, {15}, now=_dt.datetime(2026, 9, 28, 16, 10,
                                                                                     tzinfo=_dt.timezone.utc)))

    def test_a_rate_whose_books_were_never_kept_cannot_be_confirmed(self) -> None:
        world = World(self)
        rate = derived(15, world.spent)
        rate.spent_books = None
        self.assertEqual(OLD, rests_on(rate, world.graph))

    def test_a_rate_that_read_nothing_follows_the_game_data_its_routes_came_from(self) -> None:
        from compass.graph.currencies import fingerprint_key, reference_fingerprint
        from compass.graph.factory import reference_moved

        world = World(self)
        rate = derived(20, {})
        rate.spent_reference = fingerprint_key(reference_fingerprint(world.graph))
        rate.worked_at = "2026-09-28T10:00:00+00:00"
        world.graph.currency_rates.rates[20] = rate
        self.assertFalse(reference_moved(rate, world.graph))
        self.assertEqual(SWEEP, rests_on(rate, world.graph))
        rate.spent_reference = "a game build ago"
        self.assertTrue(reference_moved(rate, world.graph))
        self.assertEqual(OLD, rests_on(rate, world.graph))
        self.assertEqual({20}, stale_currencies(world.graph, {20}, now=_dt.datetime(2026, 9, 28, 16, 10,
                                                                                     tzinfo=_dt.timezone.utc)))

    def test_a_walk_records_the_books_and_the_values_the_memo_served(self) -> None:
        from compass.graph.loaders import books_read, prices_read

        world = World(self)
        item = world.ref.items[world.item]
        with prices_read() as first_ids, books_read() as first_books:
            world.graph.value(item, 3)                                 # worked out: what it reads
        self.assertTrue(first_ids or first_books, "a value reads a price or a book")
        with prices_read() as ids, books_read() as books:
            world.graph.value(item, 3)                                 # served from the memo inside a walk
        self.assertEqual((set(first_ids), dict(first_books)), (set(ids), dict(books)),
                         "the kept value's own reads are counted again")
        source = (ROOT / "compass" / "graph" / "currencies.py").read_text(encoding="utf-8")
        # ...and, since block 34 (section 10e), each book's content as a mark beside them.
        self.assertIn("with prices_read() as ids, books_read() as books, book_marks_read() as marks:", source)
        self.assertIn("known[cid].spent_books = dict(books)", source)


class ThePlansAgeTests(unittest.TestCase):
    def test_a_plan_paying_in_rates_confirmed_by_the_newest_sweep_is_minutes_old_not_days(self) -> None:
        world = World(self)
        rates = world.graph.currency_rates
        rates.rates[15] = derived(15, world.spent)                     # Badge of Honor, stamped 15 September
        rates.rates[26] = derived(26, world.spent, through={15: rungs_of(rates.rates[15])})
        self.assertEqual(SWEEP, prices_behind_the_rates(world.graph, {15, 26}))
        world.move_the_price()
        self.assertEqual(OLD, prices_behind_the_rates(world.graph, {15, 26}),
                         "a price under it moved and it was not worked out again yet: its own age")

    def test_a_currency_with_no_figure_carries_no_age(self) -> None:
        world = World(self)
        world.graph.currency_rates.rates[30] = CurrencyRate(30, "PvP League Ticket", "unknown", priced_from="")
        world.graph.currency_rates.rates[15] = derived(15, world.spent)
        self.assertEqual(SWEEP, prices_behind_the_rates(world.graph, {15, 30}))

    def test_the_words_are_unchanged(self) -> None:
        source = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        self.assertIn("return prices_behind_the_rates(graph, currencies_a_plan_pays_in(plans.values(), graph))", source)


class TheGemFollowsTheExchangeTests(unittest.TestCase):
    def test_a_saved_gem_at_an_old_exchange_is_worked_out_again_and_saved(self) -> None:
        world = World(self)
        world.market.exchange = exchange("2026-09-11T04:26:00+00:00", 2617)
        world.graph.currency_rates.rates[GEM_ID] = exchange_rate(world.graph)
        world.graph.currency_rates.rates[15] = derived(15, world.spent)
        self.assertFalse(gem_moved(world.graph))
        self.assertIsNone(follow_the_exchange(world.settings, world.graph))
        self.assertFalse(rates_path(world.settings).exists(), "nothing moved: nothing written")
        world.market.exchange = exchange("2026-09-28T14:07:42+00:00", 2584)   # the recorder's newest
        self.assertTrue(gem_moved(world.graph))
        self.assertEqual({GEM_ID}, stale_currencies(world.graph, {GEM_ID, 15}))
        moved = follow_the_exchange(world.settings, world.graph)
        self.assertEqual(2604 * 10000, moved.value_of(10000))
        self.assertEqual("2026-09-28T14:07:42+00:00", moved.priced_from)
        saved = json.loads(rates_path(world.settings).read_text(encoding="utf-8"))["rates"]
        self.assertEqual("2026-09-28T14:07:42+00:00", saved[str(GEM_ID)]["priced_from"])
        self.assertIn("rate recorded 2026-09-28 14:07", saved[str(GEM_ID)]["rungs"][0]["routes"][0])
        self.assertEqual(OLD, saved["15"]["priced_from"], "every other rate as it was")
        self.assertIsNone(follow_the_exchange(world.settings, world.graph), "and once only")

    def test_a_rate_priced_through_gems_moves_with_them(self) -> None:
        world = World(self)
        world.market.exchange = exchange("2026-09-11T04:26:00+00:00", 2617)
        gem = exchange_rate(world.graph)
        world.graph.currency_rates.rates[GEM_ID] = gem
        through = derived(77, world.spent, through={GEM_ID: rungs_of(gem)})
        world.graph.currency_rates.rates[77] = through
        self.assertFalse(rates_moved(through, world.graph))
        world.market.exchange = exchange("2026-09-28T14:07:42+00:00", 2584)
        self.assertTrue(rates_moved(through, world.graph))
        self.assertEqual({GEM_ID, 77}, stale_currencies(world.graph, {GEM_ID, 77}))

    def test_a_walk_keeps_what_each_rate_was_priced_through(self) -> None:
        source = (ROOT / "compass" / "graph" / "currencies.py").read_text(encoding="utf-8")
        self.assertIn("known[cid].spent_rates = {n: rungs_of(known.get(n)) for n in sorted(needs)}", source)

    def test_the_window_follows_a_new_exchange_recording(self) -> None:
        from compass.server import AppState

        world = World(self)
        world.market.exchange = exchange("2026-09-11T04:26:00+00:00", 2617)
        world.graph.currency_rates.rates[GEM_ID] = exchange_rate(world.graph)
        state = AppState(world.settings)
        state.graph = world.graph
        newer = exchange("2026-09-28T14:07:42+00:00", 2584)
        with mock.patch("compass.graph.loaders._load_exchange", return_value=newer):
            state._reload_exchange()
        self.assertIs(newer, world.graph.market.exchange)
        saved = json.loads(rates_path(world.settings).read_text(encoding="utf-8"))["rates"][str(GEM_ID)]
        self.assertEqual("2026-09-28T14:07:42+00:00", saved["priced_from"])

    def test_a_rate_file_round_trip_keeps_what_it_rests_on(self) -> None:
        rate = derived(26, {19721: [100, 110]}, through={15: [[1000, 1000, 5000]]})
        again = CurrencyRate.from_dict(json.loads(json.dumps(rate.to_dict())))
        self.assertEqual({15: [[1000, 1000, 5000]]}, again.spent_rates)
        self.assertIsNone(CurrencyRate.from_dict({"currency_id": 3, "name": "Laurel"}).spent_rates)


if __name__ == "__main__":
    unittest.main()
