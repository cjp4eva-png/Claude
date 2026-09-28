"""The pricing walk, the plan builds, the flips and the archive's newest file (block 26,
section 4; list item 148, causes 2 to 4).

Measured on 26 September: every prices sweep (every 5 minutes) made every currency the
plans pay in stale, so the pricing walk ran twelve times an hour (29 to 46 s of the
window's processor each) and the plans were built again after it; the flips walked after
every prices sweep AND every listings sweep, 24 pairs an hour; and every 30 s the window
listed and stat-ed all 15,311 files of his archive to find each kind's newest.  Now a
currency is stale when a price its routes spent MOVED, at most once an hour behind the
screen and at once when he opens the Projects screen; the plans are built again only
when a rate or a price they spent changed; the flips walk once per sweep pair; and the
newest file is found in the newest day folder.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import os
import shutil
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass.graph.currencies import CurrencyRate, CurrencyRates, Rung
from compass.graph.factory import WALK_AGAIN_SECONDS, stale_currencies
from compass.graph.loaders import MarketData, Price, prices_moved, prices_read, spent_prices
from tests.compass_support import temp_root

UTC = _dt.timezone.utc
NOW = _dt.datetime(2026, 9, 26, 21, 0, tzinfo=UTC)


def a_price(item_id: int, buy: int, sell: int) -> Price:
    return Price(item_id=item_id, buy_price=buy, buy_quantity=1, sell_price=sell, sell_quantity=1, observed_at="")


class AGraph:
    """What stale_currencies asks of a graph, and nothing else."""

    def __init__(self, prices: dict, rates: CurrencyRates, prices_at: str) -> None:
        self.market = MarketData(archive_dir=Path("."), prices=prices, prices_at=prices_at)
        self.currency_rates = rates


def rates_with(worked_minutes_ago: float, spent: dict | None) -> CurrencyRates:
    # spent_books={}: a walk that walked no order book (block 31, section 5, keeps those
    # too; a figure without that record counts as moved, as one without its prices does).
    rate = CurrencyRate(2, "Karma", "derived", [Rung(1000, 987, 21586, ("routes",))], priced_from="sweep 1",
                        spent_prices=spent, spent_books={},
                        worked_at=(NOW - _dt.timedelta(minutes=worked_minutes_ago)).isoformat())
    return CurrencyRates({2: rate})


class StaleMeansMovedTests(unittest.TestCase):
    def test_a_new_sweep_with_the_spent_prices_unchanged_is_not_stale(self) -> None:
        graph = AGraph({100: a_price(100, 10, 20), 200: a_price(200, 5, 9)}, rates_with(120, {100: [10, 20]}), "sweep 2")
        self.assertEqual(set(), stale_currencies(graph, {2}, now=NOW))
        self.assertEqual(set(), stale_currencies(graph, {2}, now=NOW, now_asked=True))

    def test_a_spent_price_that_moved_makes_it_stale_after_the_hour(self) -> None:
        graph = AGraph({100: a_price(100, 11, 20)}, rates_with(120, {100: [10, 20]}), "sweep 2")
        self.assertEqual({2}, stale_currencies(graph, {2}, now=NOW))

    def test_within_the_hour_behind_the_screen_it_waits(self) -> None:
        graph = AGraph({100: a_price(100, 11, 20)}, rates_with(30, {100: [10, 20]}), "sweep 2")
        self.assertEqual(set(), stale_currencies(graph, {2}, now=NOW))
        self.assertEqual(60 * 60, WALK_AGAIN_SECONDS)

    def test_the_projects_screen_asks_at_once(self) -> None:
        graph = AGraph({100: a_price(100, 11, 20)}, rates_with(1, {100: [10, 20]}), "sweep 2")
        self.assertEqual({2}, stale_currencies(graph, {2}, now=NOW, now_asked=True))

    def test_a_price_that_went_away_moved(self) -> None:
        graph = AGraph({}, rates_with(120, {100: [10, 20]}), "sweep 2")
        self.assertEqual({2}, stale_currencies(graph, {2}, now=NOW))

    def test_a_figure_from_before_this_was_recorded_counts_as_moved_once(self) -> None:
        graph = AGraph({100: a_price(100, 10, 20)}, rates_with(120, None), "sweep 2")
        self.assertEqual({2}, stale_currencies(graph, {2}, now=NOW))
        self.assertTrue(prices_moved(None, {}))
        self.assertFalse(prices_moved({}, {}), "a walk that spent no price: no sweep moves it")

    def test_the_same_sweep_is_never_stale(self) -> None:
        graph = AGraph({100: a_price(100, 11, 20)}, rates_with(120, {100: [10, 20]}), "sweep 1")
        self.assertEqual(set(), stale_currencies(graph, {2}, now=NOW, now_asked=True))

    def test_the_prices_a_walk_read_are_what_it_keeps(self) -> None:
        market = MarketData(archive_dir=Path("."), prices={100: a_price(100, 10, 20), 200: a_price(200, 5, 9)})
        other: set = set()

        def elsewhere() -> None:
            market.prices.get(200)               # another thread's read is not this walk's
            other.add(1)

        with prices_read() as read:
            market.prices.get(100)
            market.prices[100]
            thread = threading.Thread(target=elsewhere)
            thread.start()
            thread.join()
        self.assertEqual({100}, read)
        self.assertEqual({100: [10, 20]}, spent_prices(market.prices, read))
        rate = CurrencyRate(2, "Karma", "derived", spent_prices={100: [10, 20]}, worked_at="x")
        self.assertEqual(rate.spent_prices, CurrencyRate.from_dict(rate.to_dict()).spent_prices)
        self.assertIsNone(CurrencyRate.from_dict({"currency_id": 2}).spent_prices)


class TheWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        from tests.test_alerts_sound_at_once import a_window

        self.app = a_window()
        self.addCleanup(self.app._stop.set)

        class G:
            """The window's graph, as much of it as these walks ask of."""

            def __init__(self, market: MarketData) -> None:
                from types import SimpleNamespace

                self.market, self.currency_rates = market, None
                self.reference = SimpleNamespace(currencies={2: "Karma"})

            def again_with(self, market: MarketData) -> "G":
                made = G(market)
                made.currency_rates = self.currency_rates
                return made

        self.app.graph = G(MarketData(archive_dir=Path("."), prices={100: a_price(100, 10, 20)}, prices_at="sweep 1"))
        self.stale: list[int] = []
        patch = mock.patch.object(self.app, "plans_are_stale", lambda: self.stale.append(1))
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_plans_again_only_when_a_price_they_spent_moved_and_at_most_hourly(self) -> None:
        prices = self.app.graph.market.prices
        item_id = next(iter(prices))
        with self.app.lock:
            self.app._plans = {"plans": {}}
            self.app._plans_spent = spent_prices(prices, [item_id])
            self.app._plans_built_at = time.monotonic() - 600
        self.assertFalse(self.app.plans_prices_moved(), "nothing moved")
        was = dict.get(prices, item_id)
        prices[item_id] = dataclasses.replace(was, buy_price=(was.buy_price or 0) + 3)
        self.assertFalse(self.app.plans_prices_moved(), "moved, but built ten minutes ago")
        self.assertTrue(self.app.plans_prices_moved(now_asked=True), "he opened the Projects screen")
        with self.app.lock:
            self.app._plans_built_at = time.monotonic() - 3700
        self.assertTrue(self.app.plans_prices_moved(), "moved, and built over an hour ago")
        self.assertEqual(2, len(self.stale))

    def test_the_plans_are_built_again_after_a_walk_only_when_a_rate_changed(self) -> None:
        graph = self.app.graph
        graph.currency_rates = rates_with(120, {})

        def walked_the_same(settings, graph, plans, **kw):  # noqa: ANN001, ANN003, ANN202
            return {2}, True

        with mock.patch("compass.server.price_what_the_plans_spend", walked_the_same):
            self.app._run_plan_pricing(graph, [])
        self.assertEqual([], self.stale, "the same figures: the plans stand")

        def walked_a_change(settings, graph, plans, **kw):  # noqa: ANN001, ANN003, ANN202
            graph.currency_rates.rates[2].rungs = [Rung(1000, 990, 30000, ("routes",))]
            return {2}, True

        with mock.patch("compass.server.price_what_the_plans_spend", walked_a_change):
            self.app._run_plan_pricing(graph, [])
        self.assertEqual(1, len(self.stale))

    def test_one_flips_walk_per_sweep_pair(self) -> None:
        walks: list[str] = []
        with mock.patch.object(self.app, "_work_the_flips_out", lambda key: walks.append(key)):
            self.app._reload_books()                 # the listings sweep of the mark
            time.sleep(0.2)
            self.assertEqual([], walks, "a book sweep starts no walk of its own")
            with mock.patch("compass.graph.factory.load_market", lambda settings: dataclasses.replace(
                    self.app.graph.market, prices_at="sweep 2")):
                self.app._reload_prices()            # the prices sweep, 40 s later in the recorder's cycle
            ends = time.time() + 5
            while not walks and time.time() < ends:
                time.sleep(0.05)
            time.sleep(0.3)
        self.assertEqual(1, len(walks), walks)


class TheNewestFileTests(unittest.TestCase):
    """A made archive of three day folders, the newest ending in an unfinished file."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.kind = self.root / "market" / "prices"

    def write(self, day: str, name: str, whole: bool = True) -> Path:
        import gzip
        import json

        folder = self.kind / day
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        lines = [json.dumps({"_compass": {"started_at": f"{day}T00:00:00+00:00"}}), json.dumps({"id": 1})]
        if whole:
            lines.append(json.dumps({"_compass_end": {"missing_ids": []}}))
        text = "\n".join(lines) + "\n"
        if name.endswith(".gz"):
            with gzip.open(path, "wt", encoding="utf-8") as out:
                out.write(text)
        else:
            path.write_text(text, encoding="utf-8")
        return path

    def test_the_newest_whole_file_from_the_newest_day_folder_first(self) -> None:
        from compass.archive import newest_whole

        self.write("2026-09-24", "235500-a.jsonl.gz")
        self.write("2026-09-25", "120000-b.jsonl.gz")
        expected = self.write("2026-09-26", "100000-c.jsonl.gz")
        cut = self.write("2026-09-26", "100500-d.jsonl.gz", whole=False)
        (self.kind / "2026-09-26" / "101000-e.jsonl.part").write_text("{}\n", encoding="utf-8")
        found, skipped = newest_whole(self.kind)
        self.assertEqual(expected, found)
        self.assertEqual([cut], skipped)
        time.sleep(0.05)
        newer = self.write("2026-09-26", "101500-f.jsonl.gz")
        self.assertEqual(newer, newest_whole(self.kind)[0], "a file landing moves the folder: listed again")

    def test_a_newest_day_with_nothing_whole_steps_back_a_day(self) -> None:
        from compass.archive import newest_whole

        expected = self.write("2026-09-25", "120000-b.jsonl.gz")
        cut = self.write("2026-09-26", "000500-x.jsonl.gz", whole=False)
        found, skipped = newest_whole(self.kind)
        self.assertEqual((expected, [cut]), (found, skipped))

    def test_one_implementation_for_every_caller(self) -> None:
        root = Path(__file__).resolve().parent.parent / "compass"
        loaders = (root / "graph" / "loaders.py").read_text(encoding="utf-8")
        self.assertIn("return newest_whole(kind_dir)[0]", loaders, "_latest_complete: marks(), the walks, the plans")
        archive = (root / "archive.py").read_text(encoding="utf-8")
        body = archive[archive.index("def newest_whole"):archive.index("def incomplete_words")]
        self.assertNotIn("whole_files(", body, "never a walk of every file")


if __name__ == "__main__":
    unittest.main()
