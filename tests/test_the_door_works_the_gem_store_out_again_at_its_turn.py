"""The door works the gem store out again at its turn (block 60, section 2; his 441; the block-59 report's Finding 2).

Since block 59 the door's warm-up works the gem store view out after a start and after every adopted dataset, but the
kept view lasts only until the store's next turn (16:00 UTC) or a new day (``store_view``'s "until"), so the first
question after either paid about 2-3 s again.  Now the door's own loop, at every top-up, sees the kept view's "until"
passed and works the view out again in a thread of its own - never inside an answer, and once per turn.
"""

from __future__ import annotations

import datetime as _dt
import shutil
import threading
import time
import unittest
from pathlib import Path

from compass.mcp.world import World

from tests.compass_support import make_settings, temp_root

THREAD = "compass-door-warms-the-gem-store-at-its-turn"


def utc_now() -> _dt.datetime:
    return _dt.datetime.now(tz=_dt.timezone.utc)


class FakeState:
    loaded = True

    def __init__(self, settings) -> None:  # noqa: ANN001
        self.settings = settings
        self.lock = threading.Lock()
        self._store_view: dict | None = None
        self.asked: list[str] = []
        self.failing = False
        self.at_turn = threading.Event()

    def load(self) -> None:
        pass

    def refresh_if_changed(self) -> bool:
        return False

    def store_view(self) -> dict:
        name = threading.current_thread().name
        self.asked.append(name)
        if name == THREAD:
            self.at_turn.set()
        if self.failing:
            raise RuntimeError("no")
        view = {"now": utc_now(), "until": utc_now() + _dt.timedelta(hours=1)}
        with self.lock:
            self._store_view = view
        return view


class Log:
    def __init__(self) -> None:
        self.said: list[str] = []

    def info(self, message, *args):  # noqa: ANN001, ANN002
        self.said.append(message % args if args else message)

    warning = debug = info


class TheDoorWorksTheGemStoreOutAgainAtItsTurn(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root / "his")
        (Path(self.settings.storage.state_directory) / "projects").mkdir(parents=True)
        self.temp = self.root / "temp"
        self.temp.mkdir()
        self.log = Log()
        self.states: list[FakeState] = []

    def started(self) -> FakeState:
        def made(settings):  # noqa: ANN001, ANN202
            state = FakeState(settings)
            self.states.append(state)
            return state

        world = World(self.settings, logger=self.log, scratch_root=self.temp, state_factory=made, top_up_seconds=0.05)
        self.addCleanup(world.close)
        world.start()
        self.assertTrue(world.wait_ready(5))
        state = self.states[0]
        deadline = time.monotonic() + 5
        while state._store_view is None:              # the start's own warm-up has kept a view
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        return state

    def passed(self, state: FakeState, seconds: float = 1) -> None:
        with state.lock:
            state._store_view = {"now": utc_now() - _dt.timedelta(hours=1),
                                 "until": utc_now() - _dt.timedelta(seconds=seconds)}

    def test_a_passed_until_is_worked_out_again_behind_the_answers(self) -> None:
        state = self.started()
        self.passed(state)
        self.assertTrue(state.at_turn.wait(5), "the loop worked the gem store out again")
        self.assertGreater(state._store_view["until"], utc_now(), "the view kept again, until its next turn")
        deadline = time.monotonic() + 5
        while not any(line.startswith("warmed the gem store at its turn") for line in self.log.said):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        self.assertNotIn(threading.main_thread().name, state.asked)

    def test_a_kept_view_still_true_is_left_alone(self) -> None:
        state = self.started()
        time.sleep(0.5)                               # ten top-ups
        self.assertNotIn(THREAD, state.asked)

    def test_once_per_turn_even_when_it_fails(self) -> None:
        state = self.started()
        state.failing = True
        self.passed(state)
        self.assertTrue(state.at_turn.wait(5))
        time.sleep(0.5)                               # ten more top-ups, the same until still passed
        self.assertEqual(1, state.asked.count(THREAD))
        self.assertTrue(any("could not be warmed at its turn: no" in line for line in self.log.said))
        state.at_turn.clear()
        self.passed(state, seconds=2)                 # the next turn: tried again
        self.assertTrue(state.at_turn.wait(5))
        self.assertEqual(2, state.asked.count(THREAD))


if __name__ == "__main__":
    unittest.main()
