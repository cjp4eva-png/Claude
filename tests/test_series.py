"""The per-item price series derived from the prices snapshots."""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.archive import SnapshotWriter
from compass.series import SeriesStore, gw2app_ranges, local_ranges

from tests.compass_support import temp_root

T0 = _dt.datetime(2026, 9, 10, 8, 0, tzinfo=_dt.timezone.utc)


def write_prices(archive, at, rows, *, complete=True, run="a"):  # type: ignore[no-untyped-def]
    writer = SnapshotWriter.start(archive, "prices", run * 32, at)
    writer.write_header({"kind": "prices", "endpoint": "commerce/prices", "started_at": at.isoformat(), "game_build": 1})
    writer.write_rows([{"id": i, "buys": {"unit_price": b, "quantity": bq}, "sells": {"unit_price": s, "quantity": sq},
                        "observed_at": at.isoformat()} for i, (b, bq, s, sq) in rows.items()])
    if complete:
        return writer.finish({"records": len(rows), "missing_ids": []})
    return writer.part


class SeriesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.archive = self.root / "archive" / "market"
        self.store = SeriesStore(self.root / "state" / "market" / "series")

    def test_only_changes_are_written_after_the_daily_anchor(self) -> None:
        write_prices(self.archive, T0, {1: (100, 10, 120, 5), 2: (50, 1, 60, 1)}, run="a")
        write_prices(self.archive, T0 + _dt.timedelta(minutes=5), {1: (100, 10, 120, 5), 2: (55, 1, 60, 1)}, run="b")
        write_prices(self.archive, T0 + _dt.timedelta(minutes=10), {1: (101, 10, 120, 5), 2: (55, 1, 60, 1)}, run="c")
        folded = self.store.fold(self.archive / "prices")
        self.assertEqual(3, len(folded))
        one = self.store.read(1)
        self.assertEqual([100, 101], [p.buy for p in one], "item 1: the anchor and its one change")
        self.assertEqual([T0, T0 + _dt.timedelta(minutes=10)], [p.at for p in one])
        two = self.store.read(2)
        self.assertEqual([50, 55], [p.buy for p in two])
        self.assertEqual(1, two[0].demand)

    def test_fold_is_idempotent_and_skips_incomplete_snapshots(self) -> None:
        write_prices(self.archive, T0, {1: (100, 10, 120, 5)}, run="a")
        write_prices(self.archive, T0 + _dt.timedelta(minutes=5), {1: (200, 10, 220, 5)}, run="b", complete=False)
        self.assertEqual(1, len(self.store.fold(self.archive / "prices")))
        self.assertEqual([], self.store.fold(self.archive / "prices"), "nothing new: nothing folded")
        fresh = SeriesStore(self.store.root)
        self.assertEqual([], fresh.fold(self.archive / "prices"), "a new process remembers what was folded")
        self.assertEqual(1, len(fresh.read(1)))

    def test_a_window_keeps_the_value_in_force_when_it_opens(self) -> None:
        write_prices(self.archive, T0, {1: (100, 10, 120, 5)}, run="a")
        write_prices(self.archive, T0 + _dt.timedelta(hours=2, minutes=30), {1: (130, 10, 150, 5)}, run="b")
        self.store.fold(self.archive / "prices")
        now = T0 + _dt.timedelta(hours=4)
        ranges = local_ranges(self.store, 1, now)
        one_hour = ranges[0]
        self.assertEqual("1 h", one_hour.label)
        self.assertEqual(150, one_hour.first_sell, "the 1 h window opens on the value set before it")
        self.assertEqual(150, one_hour.last_sell)
        six = ranges[1]
        self.assertEqual(120, six.first_sell)
        self.assertEqual(150, six.high_sell)
        self.assertEqual(2, len(ranges), "the recorder has not run for 24 h yet, so no longer window is offered")

    def test_a_finished_day_is_compressed_when_the_next_day_starts(self) -> None:
        write_prices(self.archive, T0, {1: (100, 10, 120, 5)}, run="a")
        write_prices(self.archive, T0 + _dt.timedelta(days=1), {1: (100, 10, 120, 5)}, run="b")
        self.store.fold(self.archive / "prices")
        day_one = self.store.root / "2026-09-10"
        self.assertTrue((day_one / "1.jsonl.gz").is_file())
        self.assertFalse((day_one / "1.jsonl").exists())
        self.assertEqual(2, len(self.store.read(1)), "the new day starts with an anchor even though nothing changed")
        self.assertEqual({"files": 2, "days": 2}, {k: self.store.usage()[k] for k in ("files", "days")})

    def test_gw2app_history_is_read_apart_and_labelled(self) -> None:
        import gzip
        import json
        path = self.root / "reference" / "gw2app" / "prices" / "1.json.gz"
        path.parent.mkdir(parents=True)
        days = [int((T0 - _dt.timedelta(days=d)).timestamp()) for d in (400, 20, 1)]
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            json.dump({"columns": {"date": days, "buy_price": [10, 20, 30], "sell_price": [15, 25, 35]}}, handle)
        ranges = gw2app_ranges(self.root / "reference", 1, T0)
        self.assertEqual(["30 d", "1 y", "all time (since 2025-08-06)"], [r.label for r in ranges])
        self.assertEqual(25, ranges[0].first_sell)
        self.assertEqual(35, ranges[2].high_sell)
        self.assertTrue(all(r.source == "gw2.app daily" for r in ranges))
        self.assertEqual([], gw2app_ranges(self.root / "reference", 2, T0))


if __name__ == "__main__":
    unittest.main()
