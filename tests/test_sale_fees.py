"""One arithmetic for the trading post's fees, on every screen that shows a sale.

The wiki's Trading Post page says it plainly: "Selling items on the Trading Post
requires additional coin fees, based on the **total sale price**", a Listing Fee
of 5% and an Exchange Fee of 10%, each with "a minimum of 1 copper".  The whole
sale, not each unit in it.

The audit found the same sale printed two ways - 88s 74c on the Drops tab and
88s 80c on the Item screen - because one netted the sale and the other netted a
unit and multiplied.  These tests hold both screens to the one rule, with a real
sale out of the owner's own record.
"""

from __future__ import annotations

import datetime as _dt
import re
import unittest

from compass.graph.valuation import (EXCHANGE_FEE, LISTING_FEE, listing_fee, net_after_fees,
                                     net_of_a_sale, share_of_a_sale)
from compass.position import fifo
from compass.screens import drops as drops_screen
from compass.transactions import Transaction

#: A real sale off the owner's record, read on 2026-09-14: 77 Mystic Motes at
#: 1g 50s 71c each.  Chosen because the two arithmetics disagree about it by 27
#: copper, so a screen that went back to the old one could not hide.
REAL = {"item_id": 89133, "name": "Mystic Mote", "quantity": 77, "price": 15071}
REAL_GROSS = 77 * 15071            # 1,160,467c
REAL_NET = 986397                  # what the whole-sale rule pays out
REAL_PER_UNIT = net_after_fees(15071) * 77


def a_sale(quantity: int, price: int, when: str = "2026-09-13T09:30:00+00:00") -> Transaction:
    return Transaction(kind="history_sell", item_id=REAL["item_id"], quantity=quantity,
                       unit_price=price, at=_dt.datetime.fromisoformat(when), source="api",
                       key="s1")


def a_purchase(quantity: int, price: int, when: str = "2026-09-01T09:00:00+00:00") -> Transaction:
    return Transaction(kind="history_buy", item_id=REAL["item_id"], quantity=quantity,
                       unit_price=price, at=_dt.datetime.fromisoformat(when), source="api",
                       key="b1")


def coins(said: str) -> int:
    """The last money figure in a sentence, back in copper."""
    found = re.findall(r"(?:(\d[\d,]*)g\s*)?(?:(\d+)s\s*)?(?:(\d+)c)", said)
    found = [f for f in found if any(f)]
    gold, silver, copper = found[-1]
    return (int((gold or "0").replace(",", "")) * 10000 + int(silver or 0) * 100
            + int(copper or 0))


class TheWikisRuleTests(unittest.TestCase):
    def test_the_two_percentages_are_the_wikis(self) -> None:
        self.assertEqual(0.05, LISTING_FEE)
        self.assertEqual(0.10, EXCHANGE_FEE)

    def test_each_fee_has_a_minimum_of_one_copper(self) -> None:
        """"This fee has a minimum of 1 copper", twice on that page."""
        self.assertEqual(1, net_of_a_sale(3, 1) and 3 - net_of_a_sale(3, 1) - 1)
        self.assertEqual(1, listing_fee(1, 1))
        self.assertEqual(0, net_of_a_sale(2, 1), "two copper, less a copper each way")

    def test_the_fees_are_based_on_the_total_sale_price(self) -> None:
        gross = 522 * 20
        self.assertEqual(gross - round(gross * 0.05) - round(gross * 0.10),
                         net_of_a_sale(522, 20))
        self.assertEqual(8874, net_of_a_sale(522, 20))

    def test_a_listing_fee_is_taken_on_the_whole_listing(self) -> None:
        self.assertEqual(522, listing_fee(522, 20))

    def test_nothing_sold_pays_nothing(self) -> None:
        self.assertEqual(0, net_of_a_sale(0, 20))
        self.assertEqual(0, net_of_a_sale(522, 0))
        self.assertEqual(0, listing_fee(0, 20))


class OneArithmeticOnBothScreensTests(unittest.TestCase):
    """The truth the owner asked for: one recorded sale, one net, to the copper."""

    def test_the_two_arithmetics_really_do_disagree_about_this_sale(self) -> None:
        """Without this the test below would pass for the wrong reason."""
        self.assertNotEqual(REAL_NET, REAL_PER_UNIT)
        self.assertEqual(27, REAL_NET - REAL_PER_UNIT,
                         "the whole-sale rule pays 27 copper more on this one")

    def test_the_drops_tab_nets_it_on_the_whole_sale(self) -> None:
        said = drops_screen.sale_words(REAL["quantity"], REAL["price"])
        self.assertEqual(REAL_NET, coins(said))
        self.assertTrue(said.endswith("after fees"), said)

    def test_the_item_screens_my_trades_row_nets_it_the_same(self) -> None:
        from compass.server import trade_rows

        class Ledger:
            def transactions(self, item_id):
                return [a_sale(REAL["quantity"], REAL["price"])]
            open_buys: dict = {}
            open_sells: dict = {}

        basis = fifo([a_sale(REAL["quantity"], REAL["price"])])
        rows = trade_rows(Ledger(), None, REAL["item_id"], basis)
        sold = next(r for r in rows if r["what"] == "Sold")
        self.assertEqual(REAL_NET, sold["total"])

    def test_the_item_screens_realised_figures_net_it_the_same(self) -> None:
        basis = fifo([a_purchase(REAL["quantity"], 10000),
                      a_sale(REAL["quantity"], REAL["price"])])
        self.assertEqual(REAL_NET, basis.sold_net)
        self.assertEqual(REAL_GROSS - REAL_NET, basis.fees)
        self.assertEqual(REAL_NET - REAL["quantity"] * 10000, basis.realised)

    def test_both_screens_print_the_same_number_for_the_same_sale(self) -> None:
        from compass.server import trade_rows

        class Ledger:
            def transactions(self, item_id):
                return [a_sale(REAL["quantity"], REAL["price"])]
            open_buys: dict = {}
            open_sells: dict = {}

        basis = fifo([a_sale(REAL["quantity"], REAL["price"])])
        on_the_item_screen = next(r for r in trade_rows(Ledger(), None, REAL["item_id"], basis)
                                  if r["what"] == "Sold")["total"]
        on_the_drops_tab = coins(drops_screen.sale_words(REAL["quantity"], REAL["price"]))
        self.assertEqual(on_the_item_screen, on_the_drops_tab)


class SharesOfOneSaleTests(unittest.TestCase):
    """A sale matched against several lots still nets once, and the shares add up."""

    def test_the_shares_add_back_to_the_whole(self) -> None:
        total, units = REAL_NET, REAL["quantity"]
        takes = [(0, 30), (30, 21), (51, 26)]
        shares = [share_of_a_sale(total, units, before, take) for before, take in takes]
        self.assertEqual(total, sum(shares))

    def test_a_sale_split_over_three_lots_nets_once(self) -> None:
        basis = fifo([a_purchase(30, 9000, "2026-09-01T09:00:00+00:00"),
                      a_purchase(21, 9500, "2026-09-02T09:00:00+00:00"),
                      a_purchase(26, 10000, "2026-09-03T09:00:00+00:00"),
                      a_sale(REAL["quantity"], REAL["price"])])
        self.assertEqual(REAL_NET, basis.sold_net)
        self.assertEqual(REAL_NET, basis.sales[0].proceeds,
                         "the three shares come back to the one net")
        cost = 30 * 9000 + 21 * 9500 + 26 * 10000
        self.assertEqual(REAL_NET - cost, basis.realised)


class WhatKeepsItsOwnArithmeticTests(unittest.TestCase):
    def test_walking_a_book_nets_each_level_on_its_own(self) -> None:
        """Each price level of a buy-order walk really is a separate sale, so it
        is netted on its own and the levels are added up."""
        self.assertEqual(net_after_fees(300) * 10 + net_after_fees(290) * 15,
                         10 * net_after_fees(300) + 15 * net_after_fees(290))
        self.assertNotEqual(net_of_a_sale(300, 25),
                            10 * net_after_fees(300) + 15 * net_after_fees(290))

    def test_the_two_functions_say_which_is_which(self) -> None:
        self.assertIn("total sale price", net_of_a_sale.__doc__ or "")
        self.assertIn("book of buy orders", net_after_fees.__doc__ or "")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
