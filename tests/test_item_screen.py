"""The item screen: one view from the market, the account, the ledger and the series."""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.archive import SnapshotWriter
from compass.cli import parse_money
from compass.graph import Graph
from compass.graph.valuation import net_after_fees
from compass.screens import item as item_screen
from compass.series import SeriesStore
from compass.transactions import Ledger, add_manual

from tests.compass_support import temp_root
from tests.test_graph import NOW, build_world


class ItemScreenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)
        self.series = SeriesStore(self.root / "state" / "market" / "series")
        self.manual = self.root / "state" / "ledger" / "manual.jsonl"

    def ledger(self) -> Ledger:
        return Ledger.load(self.root / "archive", self.manual)

    def write_transactions(self, rows) -> None:  # type: ignore[no-untyped-def]
        at = NOW - _dt.timedelta(minutes=2)
        writer = SnapshotWriter.start(self.root / "archive" / "market", "transactions", "t" * 32, at)
        writer.write_header({"kind": "transactions", "started_at": at.isoformat()})
        writer.write_rows(rows)
        writer.finish({"records": len(rows), "new_history": len(rows)})

    def view(self, name: str, **kw):  # type: ignore[no-untyped-def]
        item, chosen = self.graph.find(name)
        return item_screen.build(self.graph, item, ledger=self.ledger(), series=self.series, reference_dir=self.root / "reference",
                                 chosen=chosen, now=NOW, **kw)

    def test_market_position_book_and_flip_for_a_tradable_item(self) -> None:
        view = self.view("Quartz Crystal", quantity=1500)
        self.assertEqual((300, 5000, 400, 8000), (view.best_buy, view.demand, view.best_sell, view.supply))
        self.assertEqual(1500, view.quantity)
        self.assertEqual([1000, 3000, 5000], [l.cumulative for l in view.buys])
        self.assertEqual(1000 * net_after_fees(300) + 500 * net_after_fees(250), view.sell_now.net)
        self.assertEqual(301, view.flip.buy_at.price)
        self.assertEqual(399, view.flip.sell_at.price)
        self.assertIsNotNone(view.flip.immediate_profit)
        self.assertIsNone(view.target, "no cost basis: no target price")
        self.assertIn("no cost basis on record", view.target_note)
        self.assertEqual(0, view.position.owned)
        self.assertIn("crafted into Dusty Sword (Weaponsmith)", view.used_in)
        self.assertIsNotNone(view.value)
        self.assertIsNotNone(view.cost)
        text = "\n".join(item_screen.render(view))
        self.assertIn("MARKET NOW", text)
        self.assertIn("SELL 1,500 NOW", text)
        self.assertIn("FLIP 1,500", text)
        self.assertIn("CAVEATS", text)
        self.assertIn("not recorded yet", text)

    def test_cost_basis_target_and_transactions_from_the_ledger(self) -> None:
        self.write_transactions([
            {"kind": "history_buy", "id": 1, "item_id": 1, "price": 200, "quantity": 100, "created": "2026-09-01T00:00:00+00:00",
             "purchased": "2026-09-01T01:00:00+00:00"},
            {"kind": "current_sell", "id": 2, "item_id": 1, "price": 450, "quantity": 30, "created": "2026-09-02T00:00:00+00:00"},
            {"kind": "area", "area": "current_sell", "observed": True},
        ])
        add_manual(self.manual, item_id=1, kind="left", quantity=10, unit_price=None,
                   when=_dt.datetime(2026, 9, 3, tzinfo=_dt.timezone.utc), note="forge")
        view = self.view("Quartz Crystal", quantity=50, roi=0.10)
        self.assertEqual(30, view.position.listed)
        self.assertEqual(90, view.basis.tracked, "100 bought, 10 left through the forge")
        self.assertEqual(200, view.basis.average)
        self.assertIsNotNone(view.target)
        self.assertGreaterEqual(view.target.net_each, 220)
        self.assertEqual(50, view.target.clears_now, "the 300 and 250 buy orders are above the required price")
        self.assertEqual(2, view.transactions_total)
        text = "\n".join(item_screen.render(view))
        self.assertIn("COST OF WHAT YOU HOLD", text)
        self.assertIn("required listing", text)
        self.assertIn("clears today     50", text)
        self.assertIn("manual: forge", text)

    def test_a_bound_item_has_no_book_and_says_why(self) -> None:
        view = self.view("Charged Quartz Crystal", with_routes=False)
        self.assertFalse(view.tradable)
        self.assertIsNone(view.book)
        text = "\n".join(item_screen.render(view))
        self.assertIn("not tradable: account bound", text)
        self.assertIn("not tradable, so no buy orders or sell listings", text)

    def test_missing_depth_is_named_not_faked(self) -> None:
        ref, market = build_world(self.root, book_missing=[4])
        graph = Graph(ref, market)
        item, _ = graph.find("Dusty Ingot")
        view = item_screen.build(graph, item, ledger=self.ledger(), series=self.series, reference_dir=self.root / "reference",
                                 now=NOW, with_routes=False)
        self.assertIsNone(view.book)
        self.assertIn("did not come back", view.book_note)

    def test_history_comes_from_the_series(self) -> None:
        from tests.test_series import write_prices
        write_prices(self.root / "archive" / "market", NOW - _dt.timedelta(hours=2), {1: (280, 10, 390, 5)}, run="x")
        write_prices(self.root / "archive" / "market", NOW - _dt.timedelta(minutes=30), {1: (300, 10, 400, 5)}, run="y")
        self.series.fold(self.root / "archive" / "market" / "prices")
        view = self.view("Quartz Crystal", with_routes=False)
        # The one reading of its price over time (block 41, section 4): the hour opens on the value in force.
        self.assertEqual("1 h", view.history[0].label)
        self.assertEqual(390, view.history[0].range.first_sell)
        self.assertEqual(400, view.history[0].range.last_sell)
        self.assertTrue(view.history[0].covers.startswith("your recorder: 3 points, "), view.history[0].covers)


class MoneyParsingTests(unittest.TestCase):
    def test_prices_in_words_and_copper(self) -> None:
        self.assertEqual(2450, parse_money("24s 50c"))
        self.assertEqual(10203, parse_money("1g 2s 3c"))
        self.assertEqual(15000, parse_money("1.5g"))
        self.assertEqual(777, parse_money("777"))
        for bad in ("", "abc", "24 silver", "1g 2x"):
            with self.assertRaises(ValueError):
                parse_money(bad)


if __name__ == "__main__":
    unittest.main()


class AnEmptyChartSaysSinceWhenTests(unittest.TestCase):
    """An empty chart with "0 point(s)" beside it is a question, not an answer - said since block 41 (section 4) by
    the one reading of a price over time, in compass/everywhere.py's sentences."""

    def words(self, **kw):  # noqa: ANN003, ANN201
        import datetime as dt

        from compass.history.over_time import OverTime, empty_words

        utc = dt.timezone.utc
        reading = OverTime(19721, dt.datetime(2013, 1, 1, tzinfo=utc), dt.datetime(2013, 6, 1, tzinfo=utc),
                           first_known=dt.datetime(2012, 10, 12, tzinfo=utc))
        for name, value in kw.items():
            setattr(reading, name, value)
        return empty_words(reading)

    def test_it_says_what_is_missing_and_since_when(self) -> None:
        self.assertEqual("No prices recorded between 2013-01-01 and 2013-06-01.", self.words())

    def test_with_points_to_draw_it_says_nothing(self) -> None:
        self.assertEqual("", self.words(recorder=[{"t": "2026-09-14T00:00:00+00:00"}]))
        self.assertEqual("", self.words(store=[{"t": "2026-09-14T00:00:00+00:00"}]))

    def test_it_never_invents_a_date_it_does_not_have(self) -> None:
        self.assertEqual("Compass has no prices of it yet", self.words(first_known=None))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
