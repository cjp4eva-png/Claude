"""The door works out the parking spots' own items in its own warm-up (block 58, section 5; his 432; the block-57
check's Finding 11).

Block 57 worked AppState.spots_own out in the WINDOW's warm-up; the door never runs it, so the door's first
whats_next_today paid for it - 0.63 s after a start and 7.3 s after an adopted reference dataset (it built the one lookup
itself).  Now the door's ``warm()`` - run at every start and again after every reference reload - works them out behind
the answers in a thread of its own; and the one lookup is built once at a time, so the plans' build and this never
build it twice side by side.
"""

from __future__ import annotations

import shutil
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass.mcp.world import World
from compass.server import AppState

from tests.compass_support import make_settings, temp_root


class FakeState:
    loaded = True

    def __init__(self, settings, log):  # noqa: ANN001
        self.log = log
        self.refreshes = []
        self.spots_asked = threading.Event()
        self.asked_in: list[str] = []
        self.changed = False

    def load(self) -> None:
        pass

    def build_plans_later(self) -> None:
        pass

    def refresh_if_changed(self) -> bool:
        if self.changed:
            self.changed = False
            return True
        return False

    def spots_own(self) -> dict:
        self.asked_in.append(threading.current_thread().name)
        self.spots_asked.set()
        return {"Potato (node)": (91838, 91788), "Large Chest of Vigilance": ()}


class Log:
    def __init__(self) -> None:
        self.said: list[str] = []

    def info(self, message, *args):  # noqa: ANN001, ANN002
        self.said.append(message % args if args else message)

    warning = debug = info


class TheDoorsWarmUp(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root / "his")
        (Path(self.settings.storage.state_directory) / "projects").mkdir(parents=True)
        self.temp = self.root / "temp"
        self.temp.mkdir()
        self.log = Log()
        self.states: list[FakeState] = []

    def world(self) -> World:
        def made(settings):  # noqa: ANN001, ANN202
            state = FakeState(settings, self.log)
            self.states.append(state)
            return state

        world = World(self.settings, logger=self.log, scratch_root=self.temp, state_factory=made, top_up_seconds=0.05)
        self.addCleanup(world.close)
        return world

    def test_a_start_works_the_spots_out_behind_the_answers(self) -> None:
        world = self.world()
        world.start()
        self.assertTrue(world.wait_ready(5))
        state = self.states[0]
        self.assertTrue(state.spots_asked.wait(5), "the warm-up asked for the spots' own items")
        self.assertEqual(["compass-door-warms-the-spots"], state.asked_in, "in a thread of its own, never an answer's")
        deadline = time.monotonic() + 5
        while not any("warmed the parking spots' own items" in line for line in self.log.said):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        said = next(line for line in self.log.said if "warmed the parking spots' own items" in line)
        self.assertTrue(said.startswith("warmed the parking spots' own items: 1 of 2 spots answered by the bags, in "))

    def test_an_adopted_dataset_works_them_out_again(self) -> None:
        world = self.world()
        world.start()
        self.assertTrue(world.wait_ready(5))
        state = self.states[0]
        self.assertTrue(state.spots_asked.wait(5))
        state.spots_asked.clear()
        state.changed = True                          # the reference read again: a dataset adopted
        self.assertTrue(state.spots_asked.wait(5), "worked out again after the reference reload")
        self.assertEqual(2, len(state.asked_in))
        self.assertTrue(all(name == "compass-door-warms-the-spots" for name in state.asked_in))

    def test_an_error_is_a_courtesy_lost_never_a_crash(self) -> None:
        world = self.world()
        world.start()
        self.assertTrue(world.wait_ready(5))
        with mock.patch.object(FakeState, "spots_own", side_effect=RuntimeError("no")):
            world.warm()
            time.sleep(0.2)
        self.assertTrue(any("could not be warmed: no" in line for line in self.log.said))


class TheOneLookupIsBuiltOnceAtATime(unittest.TestCase):
    def test_two_askers_side_by_side_build_it_once(self) -> None:
        state = AppState.__new__(AppState)
        state.lock = threading.RLock()
        state.settings = make_settings(temp_root())
        state.requirements = lambda: None
        state.achievements = lambda: None
        graph = mock.Mock()
        built = []
        gate = threading.Event()

        class Slow:
            def __init__(self, **kw):  # noqa: ANN003
                built.append(kw)
                self.graph = kw["graph"]
                gate.wait(2)

        found = []
        with mock.patch("compass.everywhere.Everywhere", Slow):
            askers = [threading.Thread(target=lambda: found.append(state.everywhere(graph))) for _ in range(2)]
            for asker in askers:
                asker.start()
            time.sleep(0.2)
            gate.set()
            for asker in askers:
                asker.join(5)
        self.assertEqual(1, len(built), "built once")
        self.assertIs(found[0], found[1])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
