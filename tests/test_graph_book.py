"""The order-book engine: walks, the flip, competitive orders, the target price."""

from __future__ import annotations

import unittest

from compass.graph.book import (buy_now, competitive_buy, competitive_sell, cumulative, flip, price_for_net, sell_now,
                                target, walk)
from compass.graph.model import Book, Tier
from compass.graph.valuation import net_after_fees

BOOK = Book(1, buys=(Tier(300, 10), Tier(290, 20), Tier(250, 100)), sells=(Tier(320, 5), Tier(330, 50)),
            observed_at="2026-09-10T12:00:00+00:00", snapshot="listings-watch")


class WalkTests(unittest.TestCase):
    def test_cumulative_columns(self) -> None:
        levels = cumulative(BOOK.buys)
        self.assertEqual([10, 30, 130], [l.cumulative for l in levels])
        self.assertEqual(300 * 10 + 290 * 20, levels[1].cumulative_value)

    def test_a_walk_takes_the_best_levels_first_and_reports_what_is_left(self) -> None:
        w = walk(BOOK.buys, 25)
        self.assertEqual([(300, 10), (290, 15)], w.fills)
        self.assertEqual(0, w.unfilled)
        self.assertEqual(290, w.worst_price)
        w = walk(BOOK.buys, 200)
        self.assertEqual(130, w.filled)
        self.assertEqual(70, w.unfilled, "quantity is a walk, never a multiplier")

    def test_selling_now_nets_the_fee_per_level(self) -> None:
        s = sell_now(BOOK, 25)
        self.assertEqual(10 * net_after_fees(300) + 15 * net_after_fees(290), s.net)
        self.assertAlmostEqual(s.net / 25, s.net_each)
        b = buy_now(BOOK, 10)
        self.assertEqual(5 * 320 + 5 * 330, b.cost)


class CompetitiveTests(unittest.TestCase):
    def test_orders_sit_one_copper_inside_the_spread(self) -> None:
        self.assertEqual(301, competitive_buy(BOOK).price)
        self.assertEqual(0, competitive_buy(BOOK).ahead)
        self.assertEqual(319, competitive_sell(BOOK).price)

    def test_a_one_copper_spread_cannot_be_beaten_so_the_order_queues(self) -> None:
        tight = Book(1, buys=(Tier(319, 40),), sells=(Tier(320, 5),), observed_at="", snapshot="listings")
        buy = competitive_buy(tight)
        self.assertEqual(319, buy.price)
        self.assertEqual(40, buy.ahead)
        self.assertIn("queue behind 40", buy.note)
        sell = competitive_sell(tight)
        self.assertEqual(320, sell.price)
        self.assertEqual(5, sell.ahead)

    def test_an_empty_side_is_said_plainly(self) -> None:
        empty = Book(1, buys=(), sells=(Tier(320, 5),), observed_at="", snapshot="listings")
        self.assertIn("no buy orders", competitive_buy(empty).note)
        self.assertIsNone(competitive_buy(Book(1, (), (), "", "listings")))


class FlipTests(unittest.TestCase):
    def test_projected_and_immediate_side_by_side(self) -> None:
        f = flip(BOOK, 10)
        self.assertEqual(10 * 301, f.projected_cost)
        self.assertEqual(10 * net_after_fees(319), f.projected_net)
        self.assertEqual(f.projected_net - f.projected_cost, f.projected_profit)
        bought, sold = f.immediate
        self.assertEqual(5 * 320 + 5 * 330, bought.cost)
        self.assertEqual(10 * net_after_fees(300), sold.net)
        self.assertEqual(sold.net - bought.cost, f.immediate_profit)
        self.assertLess(f.immediate_profit, f.projected_profit)

    def test_immediate_is_not_claimed_when_the_book_cannot_fill_it(self) -> None:
        f = flip(BOOK, 1000)
        self.assertIsNone(f.immediate_profit)
        self.assertEqual(945, f.immediate[0].walk.unfilled)


class TargetTests(unittest.TestCase):
    def test_price_for_net_is_the_smallest_price_that_pays_out_the_target(self) -> None:
        for goal in (1, 85, 100, 2500, 123456):
            price = price_for_net(goal)
            self.assertGreaterEqual(net_after_fees(price), goal)
            self.assertLess(net_after_fees(price - 1), goal)
        self.assertEqual(0, price_for_net(0))

    def test_the_required_price_and_what_clears_today(self) -> None:
        t = target(BOOK, 30, cost_each=200, roi=0.10)
        self.assertGreaterEqual(t.net_each, 220)
        self.assertEqual(price_for_net(220), t.required_price)
        self.assertEqual(30, t.clears_now, "300 and 290 are both above the required price")
        self.assertEqual(10 * net_after_fees(300) + 20 * net_after_fees(290), t.clears_now_net)
        self.assertTrue(t.beats_market)
        far = target(BOOK, 30, cost_each=300, roi=0.10)
        self.assertEqual(0, far.clears_now)
        self.assertFalse(far.beats_market, "the required price is above the lowest listing: it waits")
        self.assertEqual(30 * far.net_each - 30 * 300, far.profit)
        none = target(None, 5, cost_each=100, roi=0.0)
        self.assertEqual(0, none.clears_now)
        self.assertIsNone(none.beats_market)


if __name__ == "__main__":
    unittest.main()
