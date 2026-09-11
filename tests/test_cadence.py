"""A 5-minute job means a snapshot every 5 minutes, not every 5 plus its own length."""

from __future__ import annotations

import datetime as _dt
import unittest
from unittest import mock

from compass.market import Job, MarketRecorder
from compass.watchlist import Watchlist

from tests.compass_support import make_settings, temp_root


class FakeClock:
    def __init__(self, start: _dt.datetime) -> None:
        self._now = start
        self._monotonic = 0.0

    def now(self) -> _dt.datetime:
        return self._now

    def monotonic(self) -> float:
        return self._monotonic

    def advance(self, seconds: float) -> None:
        self._now += _dt.timedelta(seconds=seconds)
        self._monotonic += seconds

    def wait(self, seconds: float, stop) -> bool:  # type: ignore[no-untyped-def]
        self.advance(seconds)
        return stop.is_set()


class CadenceTests(unittest.TestCase):
    def recorder(self, clock: FakeClock) -> MarketRecorder:
        settings = make_settings(temp_root())
        client = mock.Mock(requests_made=0,
                           limiter=mock.Mock(snapshot=lambda: {"level": 300, "capacity": 300, "rate_limit_hits": 0}))
        return MarketRecorder(client, settings, watchlist=Watchlist(settings.market.watchlist_file), clock=clock)

    def due_after_a_run(self, *, interval_minutes: float, run_seconds: float) -> _dt.datetime:
        clock = FakeClock(_dt.datetime(2026, 9, 11, 4, 0, 0, tzinfo=_dt.timezone.utc))
        recorder = self.recorder(clock)
        from gw2api.client import Priority
        job = Job("prices", "prices", "commerce/prices", "full", interval_minutes,
                  Priority.MARKET_SWEEP, "best buy and sell for every tradable item")
        recorder.jobs = {"prices": job}

        def sweep(job, *, stop=None):        # type: ignore[no-untyped-def]
            clock.advance(run_seconds)
            from compass.market import JobRun
            return JobRun(name=job.name, run_id="r" * 32, started_at=clock.now().isoformat())

        with mock.patch.object(MarketRecorder, "_run_sweep", side_effect=sweep):
            recorder.run_job(job)
        return _dt.datetime.fromisoformat(recorder.schedule["prices"]["next_due"])

    def test_the_gap_is_the_interval_not_the_interval_plus_the_sweep(self) -> None:
        due = self.due_after_a_run(interval_minutes=5, run_seconds=60)
        self.assertEqual(_dt.datetime(2026, 9, 11, 4, 5, 0, tzinfo=_dt.timezone.utc), due,
                         "a one-minute sweep must not turn a 5-minute job into a 6-minute one")

    def test_a_run_that_overran_is_followed_by_one_run_not_a_burst(self) -> None:
        due = self.due_after_a_run(interval_minutes=5, run_seconds=7 * 60)
        self.assertEqual(_dt.datetime(2026, 9, 11, 4, 7, 0, tzinfo=_dt.timezone.utc), due,
                         "never in the past: the next one starts when this one finished")


if __name__ == "__main__":
    unittest.main()
