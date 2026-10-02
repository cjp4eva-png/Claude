"""The per-item price series derived from the prices snapshots."""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.archive import SnapshotWriter
from compass.series import SeriesStore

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
        """Read through the one reading of a price over time since block 41 (section 4)."""
        from compass.history.over_time import price_over_time

        write_prices(self.archive, T0, {1: (100, 10, 120, 5)}, run="a")
        write_prices(self.archive, T0 + _dt.timedelta(hours=2, minutes=30), {1: (130, 10, 150, 5)}, run="b")
        self.store.fold(self.archive / "prices")
        now = T0 + _dt.timedelta(hours=4)
        hour = price_over_time(1, series=self.store, history_root=None, since=now - _dt.timedelta(hours=1), now=now)
        self.assertEqual([150], [p["sell"] for p in hour.points], "the 1 h window opens on the value set before it")
        six = price_over_time(1, series=self.store, history_root=None, since=now - _dt.timedelta(hours=6), now=now)
        self.assertEqual([120, 150], [p["sell"] for p in six.points])

    def test_a_finished_day_is_compressed_when_the_next_day_starts(self) -> None:
        write_prices(self.archive, T0, {1: (100, 10, 120, 5)}, run="a")
        write_prices(self.archive, T0 + _dt.timedelta(days=1), {1: (100, 10, 120, 5)}, run="b")
        self.store.fold(self.archive / "prices")
        day_one = self.store.root / "2026-09-10"
        self.assertTrue((day_one / "1.jsonl.gz").is_file())
        self.assertFalse((day_one / "1.jsonl").exists())
        self.assertEqual(2, len(self.store.read(1)), "the new day starts with an anchor even though nothing changed")
        self.assertEqual({"files": 2, "days": 2}, {k: self.store.usage()[k] for k in ("files", "days")})


if __name__ == "__main__":
    unittest.main()
