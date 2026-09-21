"""(C12.8) The health window and the screens.

Audit B, 16 September: a half-written or empty health file was red "not readable
(JSONDecodeError)" with no time, and one stamped tomorrow turned a frozen recorder
green; a frozen refresh job's note promised a task that does not exist, and
nothing replaced it; opening an item by its address stayed on "Loading your data
/ starting" for good; the Projects tab waited 200 and 300 seconds behind a
currency pricing walk on a fresh window; and check failed on an empty state.
"""

from __future__ import annotations

import datetime as _dt
import json
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import health
from compass.processes import Running

from tests.compass_support import make_settings, temp_root

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"


class Heard:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, message: str, *args, **kw) -> None:  # noqa: ANN001
        self.lines.append(message % args if args else message)

    warning = error = debug = info


class HealthFilesThatCannotBeTrustedTests(unittest.TestCase):
    def setUp(self) -> None:
        health._LAST_GOOD.clear()
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.market = Path(self.settings.storage.state_directory) / "market"
        self.market.mkdir(parents=True)
        (self.market / "recorder.pid").write_text("TEST pid=1 run\n", encoding="utf-8")
        self.now = _dt.datetime.now(tz=_dt.timezone.utc)
        self.path = self.market / "market-health.json"

    def row(self) -> dict:
        with mock.patch.object(health, "look_at", return_value=Running(1, self.now, 60.0)):
            return health._recorder_row(self.settings, self.now).to_dict()

    def test_a_half_written_file_is_red_with_its_time_and_the_last_good_read(self) -> None:
        good = (self.now - _dt.timedelta(minutes=2)).isoformat()
        self.path.write_text(json.dumps({"checked_at": good, "jobs": {}}), encoding="utf-8")
        self.assertEqual("alive", self.row()["chip"])
        self.path.write_text(json.dumps({"checked_at": good, "jobs": {}})[:20], encoding="utf-8")
        row = self.row()
        self.assertEqual(("not answering", "bad"), (row["chip"], row["tone"]))
        self.assertRegex(row["saying"], r"^health file unreadable since \d\d:\d\d \(last good \d\d:\d\d\)$")

    def test_an_empty_file_is_red_too(self) -> None:
        self.path.write_text("", encoding="utf-8")
        row = self.row()
        self.assertTrue(row["problem"])
        self.assertTrue(row["saying"].startswith("health file unreadable since "), row["saying"])

    def test_a_file_stamped_in_the_future_is_never_green(self) -> None:
        tomorrow = self.now + _dt.timedelta(days=1)
        self.path.write_text(json.dumps({"checked_at": tomorrow.isoformat(), "jobs": {}}), encoding="utf-8")
        row = self.row()
        self.assertEqual(("cannot say", "bad"), (row["chip"], row["tone"]))
        local = tomorrow.astimezone()
        self.assertEqual(f"health file stamped in the future, at {local:%H:%M} on {local.day} {local:%B}",
                         row["saying"])


class TheFrozenRefreshJobTests(unittest.TestCase):
    def test_the_note_names_the_keeper_not_a_task(self) -> None:
        root = temp_root()
        settings = make_settings(root)
        folder = Path(settings.storage.state_directory) / "refresh"
        folder.mkdir(parents=True)
        now = _dt.datetime.now(tz=_dt.timezone.utc)
        (folder / "health.json").write_text(json.dumps({
            "written_at": (now - _dt.timedelta(minutes=4)).isoformat(), "alive": True}), encoding="utf-8")
        (folder / "refresh.pid").write_text("TEST pid=3 run\n", encoding="utf-8")
        with mock.patch.object(health, "look_at", return_value=Running(3, now - _dt.timedelta(hours=1), 40.0)):
            row = health._refresh_row(settings, now).to_dict()
        self.assertEqual("frozen", row["chip"])
        self.assertIn("The puller's keeper ends a refresh job that has been silent for five minutes (PID 3)",
                      row["notes"][0])
        self.assertNotIn("Task Manager", " ".join(row["notes"]))

    @unittest.skipUnless(sys.platform == "win32", "the keeper ends a Windows process")
    def test_the_keeper_ends_a_frozen_job_and_starts_a_fresh_one(self) -> None:
        from compass.cli import keep_the_refresh_job

        root = temp_root()
        settings = make_settings(root)
        folder = Path(settings.storage.state_directory) / "refresh"
        folder.mkdir(parents=True)
        # A stand-in for a frozen job: it holds the job's own lock and does nothing.
        child = subprocess.Popen([sys.executable, "-c",
                                  "import sys, time; sys.path.insert(0, sys.argv[1]);"
                                  "from compass.market import InstanceLock;"
                                  "from pathlib import Path;"
                                  "lock = InstanceLock(Path(sys.argv[2])).acquire(note='run');"
                                  "print('holding', flush=True); time.sleep(120)",
                                  str(Path(__file__).resolve().parent.parent), str(folder / "refresh.lock")],
                                 stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual("holding", child.stdout.readline().strip())
            now = _dt.datetime.now(tz=_dt.timezone.utc)
            (folder / "health.json").write_text(json.dumps({
                "written_at": (now - _dt.timedelta(minutes=6)).isoformat(), "alive": True}), encoding="utf-8")
            heard = Heard()
            started: list[bool] = []
            did = keep_the_refresh_job(settings, heard, now=now, start=lambda: started.append(True))
            self.assertEqual("replaced", did)
            self.assertEqual([True], started)
            child.wait(timeout=10)
            self.assertIsNotNone(child.returncode, "the frozen job was ended")
            self.assertTrue(any(line.startswith("refresh job frozen") for line in heard.lines), heard.lines)
            self.assertTrue(any(line.startswith("refresh job replaced") for line in heard.lines), heard.lines)
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=10)
            child.stdout.close()

    def test_a_job_that_is_speaking_is_left_alone(self) -> None:
        from compass.cli import keep_the_refresh_job

        settings = make_settings(temp_root())
        heard = Heard()
        with mock.patch("compass.refresh.is_running", return_value=True), \
             mock.patch("compass.refresh.read_health",
                        return_value={"written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat()}):
            self.assertEqual("", keep_the_refresh_job(settings, heard, start=lambda: None,
                                                      end=lambda pid: self.fail("never ended")))


class OpeningAnItemByItsAddressTests(unittest.TestCase):
    def test_the_boot_says_which_item_is_opening_before_it_loads(self) -> None:
        text = (WEB / "app.js").read_text(encoding="utf-8")
        boot = text[text.index("function boot()"):text.index("boot();")]
        at = boot.index("if (m) {")
        branch = boot[at:boot.index("else if", at)]
        self.assertIn('showLoading("opening item "', branch)
        self.assertLess(branch.index("showLoading("), branch.index("loadItem()"),
                        "the loading screen is marked shown before the item renders into it")


class TheProjectsTabNeverWaitsBehindTheRatesWalkTests(unittest.TestCase):
    def test_a_plan_build_gets_the_engine_between_two_currencies(self) -> None:
        from compass.server import AppState

        state = AppState(make_settings(temp_root()))
        walking = threading.Event()
        planned = threading.Event()
        finished = threading.Event()
        after = []

        def rates_walk() -> None:
            with state._engine_lock:
                walking.set()
                # 200 currencies, 50 ms each: a ten-second walk, far longer than a
                # plan build may wait.  It stops five steps after the plan has had
                # the engine, which is all the proof needs: the test used to sit
                # out the whole ten seconds (block 12, section 1).
                for _ in range(200):
                    state._step_aside_for_a_plan()
                    if planned.is_set():
                        after.append(1)
                        if len(after) >= 5:
                            break
                    time.sleep(0.05)
            finished.set()

        threading.Thread(target=rates_walk, daemon=True).start()
        walking.wait(5)
        started = time.monotonic()
        with state._engine_for_a_plan():
            waited = time.monotonic() - started
        planned.set()
        self.assertLess(waited, 1.0, f"the plan build waited {waited:.1f} s for the engine")
        self.assertFalse(finished.is_set(), "and the walk carried on after it")
        finished.wait(30)
        self.assertTrue(finished.is_set())
        self.assertEqual(5, len(after), "the walk took its next steps after the plan had its turn")


class TheRouteSearchStepsAsideTooTests(unittest.TestCase):
    """The truth on his copied data, 16 September: after the game update the walk
    searched every currency's routes again before pricing them, the search never
    stepped aside, and the plan build still waited 100 seconds for it."""

    def test_every_currency_s_search_is_a_place_to_step_aside(self) -> None:
        from compass.graph import currencies
        from compass.graph.currencies import find_routes, price_routes

        from tests.test_graph_currencies import DeriveTests

        world = DeriveTests(methodName="setUp")             # vendors that take karma, badges, shards, magic
        world.setUp()
        graph = world.graph()
        said: list[str] = []
        real = currencies._search_currency

        def search(*a, **k):  # noqa: ANN002, ANN003
            said.append("search")
            return real(*a, **k)

        with mock.patch.object(currencies, "_search_currency", side_effect=search):
            routes = find_routes(graph, between=lambda: said.append("between"))
        self.assertTrue(price_routes(graph, routes).rates, "the routes the search found still price")
        searches = [n for n, what in enumerate(said) if what == "search"]
        self.assertTrue(searches, "this world has currencies to search")
        self.assertTrue(all(n > 0 and said[n - 1] == "between" for n in searches), said)


class CheckOnAnEmptyStateTests(unittest.TestCase):
    def test_earned_by_playing_with_nothing_in_it_is_no_data_yet(self) -> None:
        from compass.cli import OK, contract_verdict

        mark, line = contract_verdict("earned-by-playing", {}, "contract not checked: nothing counted yet")
        self.assertIs(OK, mark)
        self.assertTrue(line.startswith("no data yet"), line)

    def test_a_dataset_nobody_has_pulled_here_yet_is_no_data_yet(self) -> None:
        """Block 11, section 4: the four wiki loads exist before the refresh job
        has ever run them, and a contract for something nobody has fetched is
        not a fault of the data."""
        from compass.cli import OK, contract_verdict

        from tests.compass_support import temp_root

        reference = temp_root() / "reference"
        reference.mkdir(parents=True)
        mark, line = contract_verdict("wiki-metas", {}, "contract not checked: nothing counted yet",
                                      reference)
        self.assertIs(OK, mark)
        self.assertTrue(line.startswith("no data yet"), line)

    def test_a_dataset_that_is_there_but_counts_nothing_still_asks_for_a_look(self) -> None:
        from compass.cli import OK, contract_verdict

        from tests.compass_support import temp_root

        reference = temp_root() / "reference"
        (reference / "wiki-metas").mkdir(parents=True)
        (reference / "wiki-metas" / "metas.jsonl").write_text("{}", encoding="utf-8")
        mark, line = contract_verdict("wiki-metas", {}, "contract not checked: nothing counted yet",
                                      reference)
        self.assertIsNot(OK, mark, "a dataset put there by hand is worth a look")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
