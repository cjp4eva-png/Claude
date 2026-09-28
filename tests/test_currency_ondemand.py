"""Currency rates are worked out on demand and shared through the rates file."""

from __future__ import annotations

import dataclasses
import unittest
from unittest import mock

from compass.graph import Graph
from compass.graph.currencies import CurrencyRates
from compass.graph.factory import ensure_rates, rates_are_current, rates_path, stale_currencies
from compass.market import MarketRecorder

from tests.compass_support import make_settings, temp_root
from tests.test_graph import build_world


def derived(cid: int, priced_from: str, spent: dict) -> "CurrencyRate":
    """A currency priced from the market, as a walk leaves it."""
    import datetime as _dt

    from compass.graph.currencies import CurrencyRate, Rung

    return CurrencyRate(cid, f"Token {cid}", "derived", [Rung(1000, 1000, 5000, ("sold",))], priced_from=priced_from,
                        spent_prices=spent, spent_rates={}, spent_books={},
                        worked_at=_dt.datetime.now(tz=_dt.timezone.utc).isoformat())


def exchange(at: str, coins_per_gem: int):  # noqa: ANN201
    """A gem exchange as the recorder records it: one rung each way."""
    from compass.graph.loaders import Exchange, ExchangeRung

    return Exchange((ExchangeRung(100, coins_per_gem + 40, 100),), (ExchangeRung(100, coins_per_gem, 100),), at)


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

        # A figure priced from the market (this world's routes price none: one made here,
        # as a walk leaves it - the prices it spent kept beside it).
        spent = next(iter(self.market.prices))
        price = self.market.prices[spent]
        rates.rates[99] = derived(99, self.market.prices_at, {spent: [price.buy_price, price.sell_price]})
        self.market.prices_at = "2026-09-11T09:00:00+00:00"     # a newer snapshot lands
        self.assertTrue(rates_are_current(self.settings, self.graph, now_asked=True),
                        "its prices read again, unchanged: it stands (block 31, section 5)")
        self.market.prices[spent] = dataclasses.replace(price, sell_price=(price.sell_price or 0) + 7)
        # Asked now (a typed command, a Get more walk), a figure that moved is worked out
        # again; behind the screen, not within the hour (block 26, section 4).
        self.assertFalse(rates_are_current(self.settings, self.graph, now_asked=True))
        self.assertTrue(rates_are_current(self.settings, self.graph))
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


class OnlyWhatTheRoadPaysInTests(unittest.TestCase):
    """Pricing one currency walks a value route for it, so all 79 cost a couple of
    minutes.  Only the ones a road actually pays in are worked out."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)
        from compass.graph.currencies import COIN_ID, GEM_ID
        # A real wallet currency, not coin and not gems: those two never come from a
        # value route, so they are the wrong subject for these.
        self.names = {cid: name for cid, name in self.ref.currencies.items() if cid not in (COIN_ID, GEM_ID)}
        self.a_currency = next(iter(self.names.items()))

    def payload(self, steps):
        return {"cheapest": {"steps": steps}, "fastest": {"same": True}, "others": []}

    def named(self, kind, name, children=()):
        return {"kind": kind, "name": name, "children": list(children)}

    def test_a_road_paid_in_gold_alone_asks_for_nothing(self) -> None:
        from compass.server import currencies_paid_in
        self.assertEqual(set(), currencies_paid_in(self.payload([
            self.named("forge", "Eternity", [self.named("tp_buy", "Sunrise")])]), self.graph))

    def test_a_road_that_pays_in_a_currency_names_that_one_only(self) -> None:
        from compass.server import currencies_paid_in
        cid, name = self.a_currency
        found = currencies_paid_in(self.payload([
            self.named("vendor_buy", "a thing", [self.named("currency", name)])]), self.graph)
        self.assertEqual({cid}, found, "one currency, not the whole wallet")

    def test_a_leg_that_is_not_a_wallet_currency_is_skipped(self) -> None:
        from compass.server import currencies_paid_in
        # A salvage kit's charges are a "currency" leg already priced in gold; no
        # rate is needed and none must be worked out for it.
        self.assertEqual(set(), currencies_paid_in(self.payload([
            self.named("salvage", "gear", [self.named("currency", "kit use")])]), self.graph))

    def test_it_looks_at_the_other_ways_too(self) -> None:
        from compass.server import currencies_paid_in
        cid, name = self.a_currency
        payload = {"cheapest": {"steps": [self.named("tp_buy", "a thing")]}, "fastest": {"same": True},
                   "others": [{"steps": [self.named("vendor_buy", "x", [self.named("currency", name)])]}]}
        self.assertEqual({cid}, currencies_paid_in(payload, self.graph))

    def test_an_empty_answer_asks_for_nothing(self) -> None:
        from compass.server import currencies_paid_in
        self.assertEqual(set(), currencies_paid_in({"cheapest": {}, "fastest": {}, "others": []}, self.graph))

    def test_coin_and_gems_are_never_worked_out_from_a_route(self) -> None:
        from compass.graph.currencies import COIN_ID, GEM_ID
        from compass.server import currencies_paid_in
        steps = [self.named("vendor_buy", "a thing", [
            self.named("currency", self.ref.currencies.get(COIN_ID, "Coin")),
            self.named("currency", self.ref.currencies.get(GEM_ID, "Gem"))])]
        self.assertEqual(set(), currencies_paid_in(self.payload(steps), self.graph),
                         "coin is gold, and the gem rate comes from the exchange")

    def test_only_the_stale_ones_are_worked_out(self) -> None:
        # The gem is the one this world can re-price: it rests on the gem exchange alone
        # (block 31, section 5).
        from compass.graph.currencies import GEM_ID

        self.market.exchange = exchange("2026-09-11T08:50:00+00:00", 2617)
        rates, _ = ensure_rates(self.settings_for(), self.graph)
        wanted = {GEM_ID}
        self.assertEqual(set(), stale_currencies(self.graph, wanted), "just priced")
        self.market.prices_at = "2026-09-11T09:00:00+00:00"
        self.assertEqual(set(), stale_currencies(self.graph, wanted, now_asked=True),
                         "new prices, the same exchange: the gem stands")
        self.market.exchange = exchange("2026-09-11T09:01:00+00:00", 2584)
        self.assertEqual(wanted, stale_currencies(self.graph, wanted, now_asked=True),
                         "a newer exchange recorded: that one is behind")
        before = dict(self.graph.currency_rates.rates)
        ensure_rates(self.settings_for(), self.graph, only=wanted)
        after = self.graph.currency_rates.rates
        self.assertEqual(set(before), set(after), "the others are kept, not dropped")
        for cid in wanted:
            self.assertEqual("2026-09-11T09:01:00+00:00", after[cid].priced_from, "the exchange it rests on")
            self.assertEqual(2584 * 1000, after[cid].value_of(1000))
        for cid in set(after) - wanted:
            self.assertNotEqual("2026-09-11T09:01:00+00:00", after[cid].priced_from,
                                "an untouched currency keeps its own age")

    def settings_for(self):
        if not hasattr(self, "_settings"):
            self._settings = make_settings(self.root)
        return self._settings


class ByHandPricesEverythingTests(unittest.TestCase):
    """The narrowing is for a route walk.  Run by hand, the command still prices the
    whole wallet, which is what the owner asks it for."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.settings = make_settings(self.root)
        self.graph = Graph(self.ref, self.market)

    def test_no_only_prices_every_currency_that_has_routes(self) -> None:
        from compass.graph.currencies import find_routes, price_routes
        routes = find_routes(self.graph)
        everything = price_routes(self.graph, routes)
        one = next(iter(routes.routes), None)
        if one is None:
            self.skipTest("this world has no currency routes to narrow")
        narrowed = price_routes(self.graph, routes, only={one})
        self.assertGreaterEqual(len(everything.rates), len(narrowed.rates))
        self.assertIn(one, narrowed.rates)

    def test_narrowing_still_prices_what_the_road_spends(self) -> None:
        from compass.graph.currencies import find_routes, spends
        routes = find_routes(self.graph)
        for cid, ways in routes.routes.items():
            spent = {int(e["id"]) for r in ways for e in r.extra if e["kind"] == "currency"}
            if spent - {cid}:
                self.assertTrue(spent <= spends(routes, [cid]),
                                "a currency paid for with another must bring that one along")
                return
        self.assertEqual({1}, spends(routes, [1]), "nothing to follow: just the one asked for")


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
        with mock.patch("compass.server.ensure_rates", side_effect=RuntimeError("no prices yet")):
            state._price_currencies(mock.Mock(), {1})   # must not raise: an old rate beats no answer

    def test_nothing_stale_means_nothing_is_worked_out(self) -> None:
        from compass.server import AppState
        state = AppState(make_settings(temp_root()))
        with mock.patch("compass.server.ensure_rates") as priced:
            state._price_currencies(mock.Mock(), set())
        priced.assert_not_called()


if __name__ == "__main__":
    unittest.main()
