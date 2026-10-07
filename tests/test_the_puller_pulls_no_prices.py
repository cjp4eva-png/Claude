"""(block 41, section 3; his 162) The gw2.app puller pulls no prices any more, and its switch means what it says.

The facts of 1 October: the puller queued three kinds of task per item - "prices" (the price history back to 2014,
27,997 cached, 27,987 of them fetched on 10-11 September and never again), "hourly" (1,230, a once-off for a newly
held or watched item, read by no code) and "item" (the acquisition and use pages, 74,311 cached, read again once per
game build).  The first two go for good: an item's price over time is Compass's own history store and the recorder's
series.  The item pages stay, and so does their re-read after a game update.  The price files it cached stay where
they are on the disk, read by nothing.

And market.gw2app_enabled was documented and read by no code.  False now means what it says: the program pulls
nothing, keeps the refresh job running, and the health window's row says "switched off in the settings".
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass import cli, gw2app
from compass import health as health_module
from compass.gw2app import Gw2AppPuller
from compass.processes import Running

from tests.compass_support import FakeClock, make_settings, temp_root
from tests.test_the_puller_after_an_update import CACHED, FakeHttp, Quiet, a_puller, write_build

#: Tradable, every one of them: each would have had a "prices" task, and the held ones an "hourly" one too.
NEW = [400, 500]


def an_old_price_file(puller: Gw2AppPuller, kind: str, item_id: int) -> Path:
    """A price file as the puller cached them until this block, in its old folder."""
    path = puller.root / kind / f"{item_id}.json.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps({"source": "gw2app", "item_id": item_id, "points": 1}).encode()))
    return path


class TheQueueTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock(_dt.datetime(2026, 10, 2, 6, 0, tzinfo=_dt.timezone.utc))
        self.http = FakeHttp()
        self.settings, self.puller = a_puller(self.root, self.clock, http=self.http,
                                              item_ids=lambda: CACHED + NEW, tradable_ids=lambda: CACHED + NEW)

    def test_a_cached_store_queues_no_price_and_no_hourly_task(self) -> None:
        plan = self.puller.build_plan()
        self.assertEqual({"item"}, {task.kind for task in plan}, "the item pages alone")
        self.assertEqual(["400", "500"], [task.key for task in plan], "only the two pages it has not got")
        self.assertFalse(hasattr(gw2app, "HISTORY_START") or hasattr(gw2app, "HOURLY_DAYS"))
        self.assertFalse(hasattr(self.puller, "prices_path"), "nowhere to put a price history")

    def test_it_asks_gw2app_for_no_price_and_leaves_the_old_price_files_where_they_are(self) -> None:
        old = [an_old_price_file(self.puller, "prices", 19721), an_old_price_file(self.puller, "hourly", 19721)]
        before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in old]
        while self.puller.step() is not None:
            pass
        self.assertEqual([], [url for url in self.http.asked if "/prices" in url])
        self.assertEqual(2, len(self.http.asked), "the two new pages")
        self.assertEqual(before, [(path.read_bytes(), path.stat().st_mtime_ns) for path in old],
                         "never deleted, never rewritten: his own hand, with the housekeeping")

    def test_a_game_update_still_reads_every_page_again(self) -> None:
        write_build(self.settings, 207970)
        self.assertTrue(self.puller.start_reread())
        for _ in range(len(CACHED)):
            self.puller.step()
        asked = [int(url.rsplit("/items/", 1)[1].split("?")[0]) for url in self.http.asked]
        self.assertEqual(sorted(CACHED), sorted(asked), "each cached page once")
        self.assertEqual(207970, self.puller.progress.reread_done_build)
        self.assertEqual([], [url for url in self.http.asked if "/prices" in url])

    def test_the_health_file_counts_the_item_pages_alone(self) -> None:
        self.assertEqual({"items": len(CACHED)}, self.puller.health_payload()["cached"])


class StopAfter(FakeClock):
    """A clock whose third minute of waiting is the program's last."""

    def __init__(self, start: _dt.datetime, stop: threading.Event, minutes: int = 3) -> None:
        super().__init__(start)
        self.stop, self.minutes, self.waits = stop, minutes, 0

    def wait(self, seconds: float, stop=None) -> bool:  # noqa: ANN001
        self.waits += 1
        if self.waits >= self.minutes:
            self.stop.set()
        return super().wait(seconds, stop)


class SwitchedOffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.stop = threading.Event()
        self.clock = StopAfter(_dt.datetime(2026, 10, 2, 6, 0, tzinfo=_dt.timezone.utc), self.stop)
        self.http = FakeHttp()
        self.settings, self.puller = a_puller(self.root, self.clock, http=self.http)
        self.published: list[list[str]] = []

    def a_publisher(self, settings, program, parts, *, log):  # noqa: ANN001, ANN202, ARG002
        self.published.append([part.name for part in parts])
        return SimpleNamespace(stop=lambda: None, publisher=SimpleNamespace(to_health=lambda: None))

    def test_it_pulls_nothing_and_its_health_file_says_so_every_minute(self) -> None:
        self.puller.build_plan = lambda: self.fail("a switched-off puller plans nothing")  # type: ignore[method-assign]
        with mock.patch("compass.published_parts.start_publishing", self.a_publisher):
            self.puller.wait_switched_off(self.stop)
        self.assertEqual([], self.http.asked, "not one request")
        said = json.loads((self.puller.state_dir / gw2app.HEALTH_FILENAME).read_text(encoding="utf-8"))
        self.assertTrue(said["switched_off"])
        self.assertEqual({"items": len(CACHED)}, said["cached"])
        self.assertEqual(self.clock.now().isoformat(), said["written_at"], "written to the last minute")
        self.assertEqual([["puller-health"]], self.published,
                         "its health file alone is published, so the window on the other PC says so too")

    def test_the_health_row_says_switched_off_in_the_settings(self) -> None:
        now = _dt.datetime(2026, 10, 2, 6, 3, tzinfo=_dt.timezone.utc)
        said = {"written_at": (now - _dt.timedelta(seconds=40)).isoformat(), "requests": 0, "queued": 0,
                "switched_off": True, "cached": {"items": 74311}, "missing": {"item": 41}}
        alive = Running(pid=2, started_at=now - _dt.timedelta(hours=1), memory_mb=61.0)
        with mock.patch.object(health_module, "_read_json", return_value=(said, "")), \
                mock.patch.object(health_module, "_running", return_value=alive):
            row = health_module._puller_row(self.settings, now)
        self.assertEqual(("gw2.app puller", "off", "switched off in the settings"),
                         (row.name, row.chip.word, row.saying))
        # ...and its start and the commit it runs (block 51, section 3): this file names no commit, as older code's.
        began = (now - _dt.timedelta(hours=1)).astimezone()
        self.assertEqual(["74,311 item pages kept · 61 MB", f"Alive since {began:%H:%M} · commit not written"],
                         row.notes)
        self.assertFalse(row.problem, "his own choice, not a fault")

    def test_but_a_switched_off_program_that_goes_quiet_is_still_frozen(self) -> None:
        now = _dt.datetime(2026, 10, 2, 6, 30, tzinfo=_dt.timezone.utc)
        said = {"written_at": (now - _dt.timedelta(minutes=20)).isoformat(), "requests": 0, "queued": 0,
                "switched_off": True, "cached": {"items": 74311}, "missing": {}}
        alive = Running(pid=2, started_at=now - _dt.timedelta(hours=1), memory_mb=61.0)
        with mock.patch.object(health_module, "_read_json", return_value=(said, "")), \
                mock.patch.object(health_module, "_running", return_value=alive):
            row = health_module._puller_row(self.settings, now)
        self.assertIn("frozen", row.chip.word)
        self.assertTrue(row.problem)


class TheProgramTests(unittest.TestCase):
    """`python -m compass gw2app run`, its own program: the switch read where the pulling starts."""

    def run_it(self, enabled: bool) -> dict:
        root = temp_root()
        settings = make_settings(root)
        settings = replace(settings, market=replace(settings.market, gw2app_enabled=enabled))
        heard: dict = {"keeper": 0, "run": 0, "waited": 0}

        def keeper(settings, stop):  # noqa: ANN001, ANN202, ARG001
            heard["keeper"] += 1

        def ran(self, stop=None):  # noqa: ANN001, ANN202, ARG001
            heard["run"] += 1

        def waited(self, stop):  # noqa: ANN001, ANN202, ARG001
            heard["waited"] += 1

        words = list(cli.LAST_WORDS)
        args = SimpleNamespace(config=None, quiet=True)
        try:
            with mock.patch.object(cli, "load_settings", return_value=settings), \
                    mock.patch.object(cli, "configure_logging"), \
                    mock.patch.object(cli, "_keep_the_refresh_job_running", keeper), \
                    mock.patch.object(Gw2AppPuller, "run", ran), \
                    mock.patch.object(Gw2AppPuller, "wait_switched_off", waited):
                # No Peu lane to stand in for since block 41 (section 6): the refresh job reads that site.
                heard["code"] = cli.cmd_gw2app_run(args)
        finally:
            cli.LAST_WORDS[:] = words
            lock = getattr(args, "_lock", None)
            if lock is not None:
                lock.release()
        return heard

    def test_switched_off_it_pulls_nothing_and_still_keeps_the_refresh_job_running(self) -> None:
        heard = self.run_it(False)
        self.assertEqual({"keeper": 1, "run": 0, "waited": 1, "code": 0}, heard)

    def test_switched_on_it_pulls_as_it_did(self) -> None:
        heard = self.run_it(True)
        self.assertEqual({"keeper": 1, "run": 1, "waited": 0, "code": 0}, heard)

    def test_and_it_starts_no_peu_lane_either_way(self) -> None:
        """Block 41, section 6 (his 163): the refresh job's own source is the one reader of Peu Research Center."""
        import inspect

        said = inspect.getsource(cli.cmd_gw2app_run)
        self.assertNotIn("PeuLane", said)
        self.assertNotIn("peu.run", said)


class TheWordsTests(unittest.TestCase):
    def test_the_setting_says_what_it_does(self) -> None:
        from gw2api.settings import OPTIONS_BY_PATH

        said = OPTIONS_BY_PATH["market.gw2app_enabled"].description
        self.assertIn("switched off in the settings", said)
        self.assertIn("No price history comes from gw2.app", said)

    def test_the_status_line_counts_the_item_pages_alone(self) -> None:
        health = {"cache": "c", "started_at": None, "written_at": None, "cached": {"items": 74311},
                  "switched_off": True}
        with mock.patch.object(cli, "load_settings", return_value=make_settings(temp_root())), \
                mock.patch.object(cli, "read_gw2app_health", return_value=health), \
                mock.patch("builtins.print") as printed:
            cli.cmd_gw2app(SimpleNamespace(config=None))
        lines = [str(call.args[0]) if call.args else "" for call in printed.call_args_list]
        self.assertIn("  arrived: item pages 74,311", lines)
        self.assertTrue(any("switched off in the settings" in line for line in lines), lines)
        self.assertFalse(any("price" in line for line in lines), lines)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
