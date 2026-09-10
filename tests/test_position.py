"""FIFO cost basis and the position, reconciled against the account."""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.graph.valuation import net_after_fees
from compass.position import Position, fifo
from compass.transactions import Transaction

T0 = _dt.datetime(2026, 9, 1, tzinfo=_dt.timezone.utc)


def buy(qty, price, day, key="b"):  # type: ignore[no-untyped-def]
    return Transaction("history_buy", 1, qty, price, T0 + _dt.timedelta(days=day), "api", key=f"{key}{day}")


def sell(qty, price, day):  # type: ignore[no-untyped-def]
    return Transaction("history_sell", 1, qty, price, T0 + _dt.timedelta(days=day), "api", key=f"s{day}")


def manual(kind, qty, price, day, note=""):  # type: ignore[no-untyped-def]
    return Transaction("manual", 1, qty, price, T0 + _dt.timedelta(days=day), "manual", manual_kind=kind, note=note)


class FifoTests(unittest.TestCase):
    def test_lots_are_consumed_oldest_first_and_sells_net_the_fee(self) -> None:
        basis = fifo([buy(100, 200, 1), buy(100, 300, 2), sell(150, 400, 3)])
        self.assertEqual(50, basis.tracked)
        self.assertEqual(300, basis.average, "what is left is the newer, dearer lot")
        self.assertEqual(50 * 300, basis.basis)
        expected = 100 * (net_after_fees(400) - 200) + 50 * (net_after_fees(400) - 300)
        self.assertEqual(expected, basis.realised)
        self.assertEqual(150, basis.realised_units)
        self.assertGreaterEqual(net_after_fees(basis.break_even), 300)

    def test_selling_what_was_never_bought_claims_no_profit(self) -> None:
        basis = fifo([sell(20, 400, 1)])
        self.assertEqual(20, basis.sold_untracked)
        self.assertEqual(0, basis.realised)
        self.assertIn("no profit is claimed", basis.notes[0])

    def test_the_account_is_truth_units_that_left_are_the_oldest(self) -> None:
        basis = fifo([buy(100, 200, 1), buy(100, 300, 2)], held_now=120)
        self.assertEqual(80, basis.left_unattributed)
        self.assertEqual(120, basis.tracked)
        self.assertEqual([20, 100], [lot.quantity for lot in basis.lots])
        self.assertIn("left another way", basis.notes[0])

    def test_units_held_beyond_the_ledger_have_no_basis_not_zero(self) -> None:
        basis = fifo([buy(100, 200, 1)], held_now=250)
        self.assertEqual(150, basis.arrived_unrecorded)
        self.assertEqual(100, basis.tracked)
        self.assertEqual(200, basis.average, "the average covers the tracked units only")
        self.assertIn("no cost basis for them", basis.notes[0])

    def test_manual_entries_fold_in_a_vendor_sale_pays_no_fee(self) -> None:
        basis = fifo([manual("bought", 10, 100, 1, "player trade"), manual("arrived", 5, None, 2), manual("sold", 4, 150, 3),
                      manual("left", 3, None, 4)])
        self.assertEqual(4 * (150 - 100), basis.realised, "a manual sale is taken at the price entered, no fee")
        self.assertEqual(8, basis.tracked, "10 + 5 - 4 - 3")
        self.assertEqual(3, basis.priced, "the 5 that arrived without a price stay unpriced; the 4 sold and 3 left came off the priced lot first")
        self.assertEqual(100, basis.average)

    def test_nothing_recorded_is_an_empty_basis(self) -> None:
        basis = fifo([])
        self.assertEqual(0, basis.tracked)
        self.assertIsNone(basis.average)
        self.assertIsNone(basis.break_even)


class PositionTests(unittest.TestCase):
    def test_held_counts_what_is_listed_and_in_delivery_safe_to_sell_excludes_reserved(self) -> None:
        p = Position(owned=100, by_location={"materials": 100}, listed=20, on_order=5, in_delivery=3,
                     reserved=30, reserved_note="", holdings_note="", ledger_note="")
        self.assertEqual(123, p.held, "buy orders are not owned yet")
        self.assertEqual(70, p.safe_to_sell)


if __name__ == "__main__":
    unittest.main()
