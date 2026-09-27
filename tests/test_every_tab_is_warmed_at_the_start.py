"""Every tab warmed when the window starts (block 22, section 2; list item 117).

Measured on 24 September on a scratch window, first visit after a start: Projects
34.3 s, the Gem store 17.2 s, the Command Center 7.5 s, Drops 4.9 s.  Each was the
tab's own first answer, worked out at his click.  Now one thread works them out
behind the screen as soon as the data is ready - and again after a reference
reload - one part after another; a click that comes first is answered as before.
"""

from __future__ import annotations

import json
import sys
import threading
import time
import unittest
import urllib.request
from pathlib import Path

from compass.manifest import MANIFEST_FILENAME
from compass.projects.earned import EarnedTable
from compass.server import AppState, make_server

from tests.compass_support import make_settings, temp_root
from tests.test_graph import NOW, build_world

#: Files opened on this thread while counting (the interpreter's own "open" event).
_COUNTING: dict[int, int] = {}


def _count_opens(event: str, args: tuple) -> None:
    if event == "open":
        me = threading.get_ident()
        if me in _COUNTING:
            _COUNTING[me] += 1


sys.addaudithook(_count_opens)


def opens_during(call) -> int:  # noqa: ANN001
    me = threading.get_ident()
    _COUNTING[me] = 0
    try:
        call()
    finally:
        found = _COUNTING.pop(me)
    return found


def a_manifest(reference: Path, content_hash: str) -> None:
    (reference / MANIFEST_FILENAME).write_text(json.dumps({
        "generated_at": NOW.isoformat(),
        "sources": {"api-items": {"name": "api-items", "status": "current", "file": "api-items/items.jsonl",
                                  "content_hash": content_hash, "adopted_at": NOW.isoformat(), "bytes": 10}}}),
        encoding="utf-8")


class Said:
    """The window log, as the warm-up writes it."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, text: str, *args, **kw) -> None:  # noqa: ANN002, ANN003
        self.lines.append(text % args if args else text)

    warning = info

    def debug(self, *args, **kw) -> None:  # noqa: ANN002, ANN003
        pass


def until(condition, seconds: float = 60.0) -> bool:  # noqa: ANN001
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        if condition():
            return True
        time.sleep(0.05)
    return False


class AWorld(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        self.settings = make_settings(self.root)
        self.reference = Path(self.settings.reference.directory)
        a_manifest(self.reference, "aaa")
        self.state = AppState(self.settings)
        self.said = Said()
        self.state.log = self.said

    def tearDown(self) -> None:
        self.state._stop.set()
        until(lambda: not self.state.warming(), 30)


class TheWarmUpRunsOncePerLoad(AWorld):
    def runs(self) -> list[int]:
        runs: list[int] = []

        def stand_in() -> None:
            runs.append(1)
            with self.state.lock:
                self.state._warming = ""

        self.state._warm = stand_in
        return runs

    def test_a_stand_in_that_is_not_the_running_window_does_not_warm(self) -> None:
        runs = self.runs()
        self.state.load()
        time.sleep(0.2)
        self.assertEqual([], runs)

    def test_once_at_the_start_and_once_per_reference_reload(self) -> None:
        runs = self.runs()
        self.state.warms_up = True
        self.state.load()
        self.assertTrue(until(lambda: len(runs) == 1))
        self.state.refresh_if_changed()               # nothing moved
        time.sleep(0.2)
        self.assertEqual(1, len(runs))
        a_manifest(self.reference, "bbb")               # the refresh job adopted a dataset
        self.state.refresh_if_changed()
        self.assertTrue(until(lambda: len(runs) == 2))
        time.sleep(0.2)
        self.assertEqual(2, len(runs))
        self.assertEqual(2, self.state._warm_ups)

    def test_a_load_while_it_runs_warms_again_once_after_it(self) -> None:
        release = threading.Event()
        runs: list[int] = []

        def slow() -> None:
            runs.append(1)
            release.wait(10)

        self.state._warm_the_first_reads = slow
        for name in ("_warm_the_plan_loaders", "_warm_the_plans", "_warm_the_flips"):
            setattr(self.state, name, lambda: "")
        self.state.gemstore_screen = lambda: None
        self.state.drops_screen = lambda: None
        self.state.warms_up = True
        self.state.load()
        self.assertTrue(until(lambda: len(runs) == 1))
        self.state.load()                               # a reference reload while it runs
        self.state.load()
        release.set()
        self.assertTrue(until(lambda: not self.state.warming()))
        self.assertEqual(2, len(runs), "one warm-up after the one running, however many loads came")


class TheWarmUpWarmsEveryPart(AWorld):
    def test_every_part_warmed_and_said_in_the_log_with_its_seconds(self) -> None:
        self.state.warms_up = True
        self.state.load()
        self.assertTrue(until(lambda: self.state._warm_ups == 1 and not self.state.warming(), 120))
        warmed = [line for line in self.said.lines if line.startswith("warmed ")]
        for part in ("the first reads", "the plans' reference data", "the plans", "the gem store",
                     "the Drops tab", "the flips"):
            self.assertEqual(1, sum(1 for line in warmed if line.startswith(f"warmed {part} in ")), part)
        self.assertEqual([], [line for line in self.said.lines if line.startswith("could not warm")])
        self.assertIsNotNone(self.state.plans_ready(), "the plans are ready before the first visit")
        # The fast list and the slow walk, each stored under its own key (block 23, section 2).
        self.assertEqual(self.state.flips_key(), self.state._flips_fast[0], "the flips are ready too")
        self.assertEqual(self.state.flips_key(), self.state._flips_slow[0], "and the slow option")
        self.assertIsNotNone(getattr(self.state, "_store_payload", None))
        self.assertIsNotNone(self.state._mumble, "the position reader was built")
        # Today's alerts are the kept day's, decided as it was built (block 29, section 2).
        self.assertIsNotNone(getattr(self.state, "_today", None), "today's alerts were judged")

    def test_the_status_says_warming_until_it_is_done(self) -> None:
        release = threading.Event()

        def held() -> str:
            release.wait(10)
            return ""

        self.state._warm_the_plans = held
        self.state.warms_up = True
        self.state.load()
        self.assertTrue(until(lambda: self.state.warming() == "the plans"))
        server = make_server(self.settings, self.state, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            said = json.loads(urllib.request.urlopen(base + "/api/status", timeout=10).read())
            self.assertEqual("ready", said["stage"], "ready is not held back by the warm-up")
            self.assertEqual("the plans", said["warming"])
            release.set()
            self.assertTrue(until(lambda: not self.state.warming()))
            said = json.loads(urllib.request.urlopen(base + "/api/status", timeout=10).read())
            self.assertNotIn("warming", said)
        finally:
            server.shutdown()
            server.server_close()


class EveryLoaderKeepsItsResult(AWorld):
    def setUp(self) -> None:
        super().setUp()
        self.state.load()

    def test_a_second_call_opens_no_file(self) -> None:
        state = self.state
        graph, _ = state.snapshot()
        earned = EarnedTable.load(self.settings.storage.state_directory)
        loaders = {"requirements": state.requirements, "achievements": state.achievements,
                   "masteries": state.masteries, "acquisition_text": state.acquisition_text,
                   "events": state.events, "event_facts": state.event_facts,
                   "project_index": lambda: state.project_index(earned),
                   "everywhere": lambda: state.everywhere(graph), "seen_today": state.seen_today}
        for name, loader in loaders.items():
            loader()
            self.assertEqual(0, opens_during(loader), f"{name} read a file again")

    def test_the_one_lookup_is_kept_past_a_prices_and_an_account_reload(self) -> None:
        state = self.state
        kept = state.everywhere()
        graph, _ = state.snapshot()
        state.graph = graph.again_with(market=graph.market)       # what _reload_prices hands on
        self.assertIs(kept, state.everywhere())
        state.graph = state.graph.again_with(account=graph.account)
        self.assertIs(kept, state.everywhere())

    def test_it_goes_with_a_reference_read_and_with_his_recipes(self) -> None:
        state = self.state
        kept = state.everywhere()
        state.recipes_changed()
        again = state.everywhere()
        self.assertIsNot(kept, again, "his own recipes are among its ways")
        state.forget_what_the_reference_data_fed()
        self.assertIsNot(again, state.everywhere())


class AClickDuringTheWarmUpIsAnswered(AWorld):
    def test_every_tab_answers_while_the_plans_are_being_warmed(self) -> None:
        release = threading.Event()

        def held() -> str:
            release.wait(30)
            return ""

        self.state._warm_the_plans = held
        self.state.warms_up = True
        self.state.load()
        self.assertTrue(until(lambda: self.state.warming() == "the plans"))
        try:
            for name, click in (("stamps", lambda: self.state.stamps(showing="market")),
                                ("the Market", self.state.market_screen),
                                ("the Settings", self.state.settings_screen),
                                ("the Drops tab", self.state.drops_screen),
                                ("the Gem store", self.state.gemstore_screen),
                                ("the Command Center", self.state.command_center)):
                started = time.monotonic()
                self.assertIsNotNone(click(), name)
                self.assertLess(time.monotonic() - started, 10.0, name)
            self.assertEqual("the plans", self.state.warming(), "nothing waited on the warm-up")
        finally:
            release.set()
        self.assertTrue(until(lambda: not self.state.warming(), 120))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
