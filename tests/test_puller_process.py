"""The gw2.app puller runs in its own process, and both heartbeats show memory."""

from __future__ import annotations

import threading
import unittest
from pathlib import Path
from unittest import mock

from gw2api.observability import working_set_mb

import compass.market as market_module
from compass.market import InstanceLock, MarketRecorder, RecorderAlreadyRunning

from tests.compass_support import make_settings, temp_root


class PullerIsItsOwnProcessTests(unittest.TestCase):
    def test_the_recorder_no_longer_starts_the_puller(self) -> None:
        self.assertFalse(hasattr(MarketRecorder, "start_gw2app"),
                         "the recorder does ArenaNet fetches and the price series, nothing else")
        text = Path(market_module.__file__).read_text(encoding="utf-8")
        self.assertNotIn("Gw2AppPuller", text)
        self.assertNotIn("gw2app-puller", text)

    def test_the_puller_has_its_own_lock_so_a_second_copy_backs_out(self) -> None:
        root = temp_root()
        path = root / "gw2app" / "puller.lock"
        first = InstanceLock(path).acquire(note="run")
        try:
            with self.assertRaises(RecorderAlreadyRunning):
                InstanceLock(path).acquire(note="run")
        finally:
            first.release()
        InstanceLock(path).acquire(note="run").release()      # freed with the first, so it can be taken again

    def test_the_puller_lock_is_not_the_recorder_lock(self) -> None:
        root = temp_root()
        recorder = InstanceLock(root / "market" / "recorder.lock").acquire(note="run")
        puller = InstanceLock(root / "gw2app" / "puller.lock").acquire(note="run")
        try:
            self.assertNotEqual(recorder.path, puller.path, "one may run without the other")
        finally:
            recorder.release()
            puller.release()


class MemoryOnTheHealthLineTests(unittest.TestCase):
    def test_the_working_set_reads_on_this_machine(self) -> None:
        megabytes = working_set_mb()
        self.assertIsNotNone(megabytes, "Windows and Linux can both read this")
        self.assertGreater(megabytes, 1.0)
        self.assertLess(megabytes, 100_000.0)

    def test_a_reader_that_fails_never_breaks_the_health_line(self) -> None:
        with mock.patch("sys.platform", "some-other-os"), \
             mock.patch("builtins.open", side_effect=OSError("no /proc here")):
            self.assertIsNone(working_set_mb())

    def test_the_recorder_heartbeat_carries_memory(self) -> None:
        settings = make_settings(temp_root())
        from compass.watchlist import Watchlist
        recorder = MarketRecorder(mock.Mock(requests_made=0, limiter=mock.Mock(
            snapshot=lambda: {"level": 300, "capacity": 300, "rate_limit_hits": 0})), settings,
            watchlist=Watchlist(settings.market.watchlist_file))
        self.assertIn("memory=", recorder.heartbeat())

    def test_the_puller_health_carries_memory(self) -> None:
        from compass.gw2app import Gw2AppPuller
        settings = make_settings(temp_root())
        puller = Gw2AppPuller(settings)
        self.assertIn("memory_mb", puller.health_payload())


if __name__ == "__main__":
    unittest.main()
