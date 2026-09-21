"""Left to spend counts the gold a vendor takes (block 14, section 4c; list item 76).

His decision, 21 September: count it, and the box says how much of its total
goes to vendors.  A row his wallet buys from a vendor for Coin wrote its price in
words only and set no copper, so the sum left it out and counted the row as not
priced.  Coin is gold; other currencies are not, and stay out.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from compass.projects.plan import Line, PlanBuilder, Summary
from compass.screens.projects import _summary_boxes


def _builder() -> PlanBuilder:
    builder = PlanBuilder.__new__(PlanBuilder)
    builder.speaks_for = {}
    builder._bought_now = {}
    builder._currency_ids = {}
    return builder


class TheRowCarriesItsGoldTests(unittest.TestCase):
    def test_a_row_paid_in_coin_carries_its_copper(self) -> None:
        line = Line(state="READY", kind="buy", step="Icy Runestone", need=100, have=4, item_id=19676, how="")
        way = SimpleNamespace(words="Rojan the Penitent, Earthshake Basin", place="", waypoint="")
        _builder()._say_the_wallet_buys(line, 96, 10_000, SimpleNamespace(name="Coin"), way, 87_713_495)
        self.assertEqual(960_000, line.get_copper)
        self.assertEqual(960_000, line.to_vendors)
        self.assertEqual("96 now: 96g", line.get, "the row's words are as they were")

    def test_another_currency_is_not_gold_and_stays_out(self) -> None:
        line = Line(state="READY", kind="buy", step="Hydrocatalytic Reagent", need=500, have=60, item_id=46747, how="")
        way = SimpleNamespace(words="Abram, District Promenade", place="", waypoint="")
        _builder()._say_the_wallet_buys(line, 313, 50, SimpleNamespace(name="Research Note"), way, 15_679)
        self.assertIsNone(line.get_copper)
        self.assertEqual(0, line.to_vendors)


class TheBoxSaysTheVendorPartTests(unittest.TestCase):
    def _box(self, **values) -> dict:  # noqa: ANN003
        summary = Summary(**values)
        return next(b for b in _summary_boxes(SimpleNamespace(summary=summary)) if b["key"] == "spend")

    def test_the_sub_line_names_the_vendor_part(self) -> None:
        box = self._box(left_to_spend=20_236_985, to_vendors=960_000)
        self.assertEqual("2,023g 69s 85c", box["value"])
        self.assertIn(" · 96g of it to vendors", box["sub"])

    def test_and_says_nothing_of_vendors_when_there_is_none(self) -> None:
        box = self._box(left_to_spend=2_390_262, to_vendors=0)
        self.assertNotIn("vendor", box["sub"])
        self.assertNotIn("0c to vendors", box["sub"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
