"""Worth flipping now: the four-part gate, and the movement behind it.

The old app showed a spread and called it a profit (scope 6.4).  The spread was
real and the profit was not, because nobody was buying, or nobody was selling,
or nobody had touched the item for a week.  So four tests, and not one of them
is decoration:

1. the gain is at least a silver and at least a tenth of what he pays;
2. the listing is no more than three times the buy order;
3. at least fifty units within 5% of the top price on both sides;
4. at least twenty units a day really moved, on both sides.

And movement is measured rather than guessed: a fall in the listed quantity
while the price did not fall is a sale, and a fall with the price is somebody
pulling their listing.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass import flips
from compass.screens import market as screen

NOW = _dt.datetime(2026, 9, 15, 6, 0, tzinfo=_dt.timezone.utc)


class Point:
    def __init__(self, minutes: int, buy: int | None, sell: int | None,
                 demand: int, supply: int) -> None:
        self.at = NOW - _dt.timedelta(minutes=minutes)
        self.buy, self.sell, self.demand, self.supply = buy, sell, demand, supply


class Tier:
    def __init__(self, unit_price: int, quantity: int) -> None:
        self.unit_price, self.quantity = unit_price, quantity


class Book:
    def __init__(self, buys=(), sells=()) -> None:
        self.buys = tuple(Tier(p, q) for p, q in buys)
        self.sells = tuple(Tier(p, q) for p, q in sells)


class TheGainGateTests(unittest.TestCase):
    """(i) at least a silver, and at least a tenth of what he pays."""

    def test_a_gain_under_a_silver_does_not_pass(self) -> None:
        ok, _, _, gain = flips.prices_pass(100, 220)
        self.assertLess(gain, flips.GAIN_FLOOR)
        self.assertFalse(ok)

    def test_a_gain_under_a_tenth_of_the_price_does_not_pass_either(self) -> None:
        """Ten gold in to make eight silver is not a trade, however big."""
        ok, buy_at, _, gain = flips.prices_pass(100_000, 119_000)
        self.assertGreater(gain, flips.GAIN_FLOOR, "it clears a silver easily")
        self.assertLess(gain, buy_at * flips.GAIN_SHARE)
        self.assertFalse(ok)

    def test_both_together_pass(self) -> None:
        ok, buy_at, sell_at, gain = flips.prices_pass(2000, 3000)
        self.assertTrue(ok)
        self.assertEqual(2001, buy_at)
        self.assertEqual(2999, sell_at)
        self.assertEqual(flips.gain_of(2001, 2999), gain)

    def test_the_gain_is_netted_by_the_one_arithmetic(self) -> None:
        """Prompt 8 section 2: the fees are taken on the sale, and one unit is
        a whole sale."""
        from compass.graph.valuation import net_of_a_sale

        self.assertEqual(net_of_a_sale(2999, 1) - 2001, flips.gain_of(2001, 2999))

    def test_nothing_on_one_side_is_not_a_flip(self) -> None:
        self.assertFalse(flips.prices_pass(None, 3000)[0])
        self.assertFalse(flips.prices_pass(2000, None)[0])


class TheOneMarketGateTests(unittest.TestCase):
    """(ii) the listing no more than three times the buy order."""

    def test_a_listing_over_three_times_the_buy_order_is_refused(self) -> None:
        ok, _, _, gain = flips.prices_pass(1000, 3001)
        self.assertGreater(gain, flips.GAIN_FLOOR, "the spread is enormous, which is the point")
        self.assertFalse(ok, "a wish and a different wish are not one market")

    def test_exactly_three_times_still_passes(self) -> None:
        self.assertTrue(flips.prices_pass(1000, 3000)[0])


class TheDepthGateTests(unittest.TestCase):
    """(iii) fifty units within 5% of the top, on both sides."""

    def test_only_what_is_near_the_top_counts_on_the_buy_side(self) -> None:
        deep = Book(buys=[(1000, 30), (960, 40), (500, 9999)])
        self.assertEqual(70, flips.near_the_top(deep.buys, best_first=True),
                         "950 is the floor; the 500 tier is a different market")

    def test_and_on_the_sell_side(self) -> None:
        deep = Book(sells=[(1000, 20), (1040, 35), (2000, 9999)])
        self.assertEqual(55, flips.near_the_top(deep.sells, best_first=False))

    def test_an_empty_side_is_nought_rather_than_a_crash(self) -> None:
        self.assertEqual(0, flips.near_the_top((), best_first=True))

    def test_a_deep_book_far_from_the_top_does_not_pass(self) -> None:
        sides = flips.sides_of(Book(buys=[(1000, 5), (100, 100000)],
                                    sells=[(1100, 5), (9000, 100000)]))
        self.assertLess(sides.buy, flips.DEPTH_FLOOR)
        self.assertLess(sides.sell, flips.DEPTH_FLOOR)


class TheMovementGateTests(unittest.TestCase):
    """(iv) something really moved, on both sides."""

    def test_a_fall_in_the_listings_with_the_price_holding_is_a_sale(self) -> None:
        moved = flips._walk([Point(60, 100, 200, 500, 900), Point(0, 100, 200, 500, 700)], 24.0)
        self.assertEqual(200, moved.sold)
        self.assertEqual(0, moved.withdrawn)

    def test_a_fall_with_the_price_is_a_listing_pulled_and_not_a_sale(self) -> None:
        """Somebody undercutting by taking their listing down did not sell it."""
        moved = flips._walk([Point(60, 100, 200, 500, 900), Point(0, 100, 190, 500, 700)], 24.0)
        self.assertEqual(0, moved.sold)
        self.assertEqual(200, moved.withdrawn)

    def test_the_buy_side_is_the_same_rule_the_other_way_up(self) -> None:
        filled = flips._walk([Point(60, 100, 200, 500, 900), Point(0, 100, 200, 300, 900)], 24.0)
        self.assertEqual(200, filled.filled)
        pulled = flips._walk([Point(60, 100, 200, 500, 900), Point(0, 90, 200, 300, 900)], 24.0)
        self.assertEqual(0, pulled.filled)
        self.assertEqual(200, pulled.cancelled)

    def test_a_rise_is_somebody_listing_and_is_not_movement(self) -> None:
        moved = flips._walk([Point(60, 100, 200, 500, 900), Point(0, 100, 200, 800, 1500)], 24.0)
        self.assertEqual(0, moved.sold)
        self.assertEqual(0, moved.filled)

    def test_a_count_over_a_window_is_said_as_a_rate(self) -> None:
        moved = flips.Movement(sold=120, filled=60, hours=12.0)
        self.assertEqual(240.0, moved.sold_a_day)
        self.assertEqual(120.0, moved.filled_a_day)

    def test_a_window_of_no_length_is_no_rate_rather_than_a_division(self) -> None:
        self.assertEqual(0.0, flips.Movement(sold=120, hours=0.0).sold_a_day)


class WhatHeCouldDoTests(unittest.TestCase):
    def test_it_is_the_smallest_of_the_four(self) -> None:
        sides = flips.Sides(buy=300, sell=120)
        moved = flips.Movement(sold=200, filled=4000, hours=24.0)
        self.assertEqual(120, flips.could_do(sides, moved), "the sell-side depth stops him")
        self.assertEqual(200, flips.could_do(flips.Sides(buy=900, sell=900), moved),
                         "now the day's selling stops him")


class AnEmptyReadIsNotASaleTests(unittest.TestCase):
    """The failure the gate exists to stop, and it got through.

    The prices sweep of 14 September 19:54:42Z answered every one of its 27,987
    ids and carried nothing on either side for 2,674 of them - 17,473,787
    listed units that were there five minutes before and back five minutes
    later.  Read as a fall against no price, that one read "sold" every one of
    them: Nightmare Coil showed "about 131 a day" against 4 really sold.
    """

    def test_a_fall_into_an_empty_side_is_no_sale(self) -> None:
        moved = flips._walk([Point(10, 100, 200, 500, 900), Point(5, None, None, 0, 0)], 24.0)
        self.assertEqual(0, moved.sold)
        self.assertEqual(0, moved.filled)
        self.assertEqual(0, moved.withdrawn)
        self.assertEqual(0, moved.cancelled)

    def test_and_the_rise_back_out_of_it_is_nothing_either(self) -> None:
        moved = flips._walk([Point(10, 100, 200, 500, 900), Point(5, None, None, 0, 0),
                             Point(0, 100, 200, 500, 900)], 24.0)
        self.assertEqual(0, moved.sold)
        self.assertEqual(0, moved.filled)

    def test_the_real_day_of_the_two_rows_it_inflated(self) -> None:
        """Nightmare Coil's real day, with one empty read in the middle of it:
        4 units sold, not the 1,663 the empty read would have counted."""
        day = [Point(30, 2007, 5954, 1663, 128),
               Point(25, None, None, 0, 0),
               Point(20, 2007, 5954, 1663, 128),
               Point(15, 2007, 5954, 1663, 124)]
        self.assertEqual(4, flips._walk(day, 24.0).sold)

    def test_a_side_that_is_empty_in_both_reads_says_nothing(self) -> None:
        moved = flips._walk([Point(10, 100, None, 500, 0), Point(5, 100, None, 400, 0)], 24.0)
        self.assertEqual(0, moved.sold, "there was never anything listed")
        self.assertEqual(100, moved.filled, "but the buy side was priced in both")

    def test_an_ordinary_pair_is_still_counted(self) -> None:
        """Quieting the wrong thing is how a real measure goes silent."""
        moved = flips._walk([Point(10, 100, 200, 500, 900), Point(5, 100, 200, 500, 700)], 24.0)
        self.assertEqual(200, moved.sold)

    def test_the_window_it_measured_is_written_down_with_the_figures(self) -> None:
        box = screen.flips_box([], {"priced": 1, "passed": 0, "since": "2026-09-14T14:00:00+00:00",
                                    "until": "2026-09-15T14:00:00+00:00"})
        self.assertEqual("2026-09-14T14:00:00+00:00", box["measured_since"])
        self.assertEqual("2026-09-15T14:00:00+00:00", box["measured_until"])


class TheCrossCheckIsGoneTests(unittest.TestCase):
    """Dropped by the owner on 15 September: gw2.app publishes no traded volume,
    so the second measure was a lower bound and fired on almost every row it
    could speak about."""

    def test_nothing_measures_movement_but_our_own_snapshots(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "flips.py").read_text(
            encoding="utf-8")
        for gone in ("gw2app_a_day", "def agree(", "DISAGREE", "movement uncertain"):
            self.assertNotIn(gone, said, gone)

    def test_no_row_can_read_movement_uncertain(self) -> None:
        flip = flips.Flip(item_id=1, name="A Thing", buy_at=100, sell_at=300, each=140,
                          percent=1.4, a_day=900.0, could=50, tied_up=5000)
        self.assertEqual("about 900", screen.flip_row(flip)["aday"])

    def test_the_count_line_says_how_many_pass_and_nothing_more(self) -> None:
        note = screen.flips_box([], {"priced": 27987, "passed": 214})["note"]
        self.assertTrue(note.endswith("214 items pass today out of 27,987 priced"), note)
        self.assertNotIn("more pass the gate", note)

    def test_gw2apps_daily_history_is_still_there_for_the_item_screen(self) -> None:
        """Only the cross-check went; the dashed line on the price chart stays."""
        from compass.series import gw2app_ranges

        self.assertTrue(callable(gw2app_ranges))


class TheRowsTheScreenDrawsTests(unittest.TestCase):
    def flip(self, **over) -> flips.Flip:
        base = dict(item_id=66853, name="Nightmare Coil", buy_at=20703, sell_at=59539,
                    each=29905, percent=1.4444, a_day=131.0, could=87, tied_up=1801161,
                    book_at="2026-09-15T05:52:56+00:00")
        base.update(over)
        return flips.Flip(**base)

    def test_the_seven_columns_of_the_board(self) -> None:
        """The board's seven, and then the check-now control, which has no
        heading because it is a button rather than a figure."""
        self.assertEqual(["item", "buy at", "sell at", "you would make, each", "how many a day",
                          "you could do", "money tied up", ""],
                         [label for _, label in screen.FLIP_COLUMNS])

    def test_a_row_carries_every_one_of_them(self) -> None:
        row = screen.flip_row(self.flip(), NOW)
        self.assertEqual("Nightmare Coil", row["item"])
        self.assertEqual(20703, row["buy"])
        self.assertEqual(59539, row["sell"])
        self.assertEqual(29905, row["each"])
        self.assertEqual("(144%)", row["each_note"])
        self.assertEqual("about 131", row["aday"])
        self.assertEqual("87", row["could"])
        self.assertEqual(1801161, row["tied"])

    def test_ten_rows_and_the_rest_folded_in_his_words(self) -> None:
        rows = [screen.flip_row(self.flip(item_id=n), NOW) for n in range(206)]
        box = screen.flips_box(rows, {"priced": 27987, "passed": 206})
        self.assertEqual(10, box["shown"], "ten are drawn")
        self.assertEqual(206, len(box["rows"]), "and the rest travel with them, for the fold")
        self.assertEqual(196, box["more"])
        self.assertEqual("196 more that pass the same test · show", box["more_words"])

    def test_the_footnote_says_where_the_figures_come_from(self) -> None:
        box = screen.flips_box([], {"priced": 27987, "passed": 206})
        self.assertIn("how many a day: sold, from the recorder's last 24 hours", box["note"])
        self.assertIn("206 items pass today out of 27,987 priced", box["note"])

    def test_it_never_calls_anything_junk_or_an_outlier(self) -> None:
        """Two words the owner will not have on a screen: they are a judgement
        dressed up as a category."""
        rows = [screen.flip_row(self.flip(a_day=0.0), NOW), screen.flip_row(self.flip(), NOW)]
        said = str(screen.flips_box(rows, {"priced": 1, "passed": 1})).lower()
        self.assertNotIn("junk", said)
        self.assertNotIn("outlier", said)

    def test_the_whole_screen_never_says_them_either(self) -> None:
        source = Path(__file__).resolve().parent.parent / "compass"
        for name in ("screens/market.py", "flips.py", "web/market.js"):
            said = (source / name).read_text(encoding="utf-8").lower()
            self.assertNotIn("junk", said, name)
            self.assertNotIn("outlier", said, name)

    def test_with_nothing_passing_it_says_what_the_test_is(self) -> None:
        box = screen.flips_box([], {"priced": 27987, "passed": 0})
        self.assertIn("All four parts have to hold at once", box["empty"])

    def test_with_no_sweep_at_all_it_says_that_instead(self) -> None:
        self.assertEqual(screen.FLIPS_NO_READS, screen.flips_box([], {})["empty"])

    def test_while_it_is_working_it_says_so_rather_than_showing_a_blank(self) -> None:
        box = screen.flips_box([], {}, working=True)
        self.assertTrue(box["working"])
        self.assertIn("Working out what the market would take today", box["empty"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
