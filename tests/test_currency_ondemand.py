"""Currency rates are worked out on demand and shared through the rates file."""

from __future__ import annotations

import unittest
from unittest import mock

from compass.graph import Graph
from compass.graph.currencies import CurrencyRates
from compass.graph.factory import ensure_rates, rates_are_current, rates_path
from compass.market import MarketRecorder

from tests.compass_support import make_settings, temp_root
from tests.test_graph import build_world


class OnDemandRateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.settings = make_settings(self.root)
        self.graph = Graph(self.ref, self.market)

    def test_worked_out_once_then_kept_until_new_prices_land(self) -> None:
        rates, worked_out = ensure_rates(self.settings, self.graph)
        self.assertTrue(worked_out)
        self.assertEqual(self.market.prices_at, rates.priced_from, "the rates remember which prices made them")
        self.assertTrue(rates_path(self.settings).is_file(), "written where every reader looks")

        again, worked_again = ensure_rates(self.settings, self.graph)
        self.assertFalse(worked_again, "the same prices: the answer is kept, not worked out twice")
        self.assertIs(rates, again)

        self.market.prices_at = "2026-09-11T09:00:00+00:00"     # a newer snapshot lands
        self.assertFalse(rates_are_current(self.settings, self.graph))
        _, worked_after = ensure_rates(self.settings, self.graph)
        self.assertTrue(worked_after)

    def test_the_saved_figure_carries_its_age_for_every_reader(self) -> None:
        ensure_rates(self.settings, self.graph)
        saved = CurrencyRates.load(rates_path(self.settings))
        self.assertIsNotNone(saved)
        self.assertEqual(self.market.prices_at, saved.priced_from)
        self.assertIsNotNone(saved.age_minutes(), "a reader can always say how old this is")

    def test_a_forced_run_reprices_even_when_current(self) -> None:
        ensure_rates(self.settings, self.graph)
        _, worked_out = ensure_rates(self.settings, self.graph, force=True)
        self.assertTrue(worked_out)


class OnlyWhenNeededTests(unittest.TestCase):
    """Pricing every currency costs a couple of minutes, so it happens only when the
    answer in hand actually paid in one."""

    def payload(self, steps):
        return {"cheapest": {"steps": steps}, "fastest": {"same": True}, "others": []}

    def test_a_road_paid_in_gold_alone_needs_no_rate(self) -> None:
        from compass.server import _uses_a_currency
        self.assertFalse(_uses_a_currency(self.payload([
            {"kind": "forge", "children": [{"kind": "tp_buy", "children": []}]}])))

    def test_a_road_that_pays_in_a_currency_does(self) -> None:
        from compass.server import _uses_a_currency
        self.assertTrue(_uses_a_currency(self.payload([
            {"kind": "salvage", "children": [{"kind": "currency", "children": []}]}])))

    def test_it_looks_at_the_other_ways_too(self) -> None:
        from compass.server import _uses_a_currency
        payload = {"cheapest": {"steps": [{"kind": "tp_buy", "children": []}]}, "fastest": {"same": True},
                   "others": [{"steps": [{"kind": "vendor_buy", "children": [{"kind": "currency", "children": []}]}]}]}
        self.assertTrue(_uses_a_currency(payload))

    def test_an_empty_answer_asks_for_nothing(self) -> None:
        from compass.server import _uses_a_currency
        self.assertFalse(_uses_a_currency({"cheapest": {}, "fastest": {}, "others": []}))


class NoTimerTests(unittest.TestCase):
    def test_the_recorder_has_no_repricing_job_left(self) -> None:
        self.assertFalse(hasattr(MarketRecorder, "_reprice_currencies"),
                         "re-pricing left the recorder: no timer anywhere")
        import compass.market as market_module
        source = market_module.__file__
        with open(source, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("currency_reprice", text)
        self.assertNotIn("price_routes", text)

    def test_the_setting_is_gone(self) -> None:
        from gw2api.settings import OPTIONS
        self.assertNotIn("market.currency_reprice", [o.path for o in OPTIONS])

    def test_the_window_prices_on_demand_and_survives_a_failure(self) -> None:
        from compass.server import AppState
        state = AppState(make_settings(temp_root()))
        with mock.patch("compass.server.rates_are_current", return_value=False), \
             mock.patch("compass.server.ensure_rates", side_effect=RuntimeError("no prices yet")):
            state._price_currencies(mock.Mock())        # must not raise: an old rate beats no answer


if __name__ == "__main__":
    unittest.main()
