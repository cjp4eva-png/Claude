"""The door's first question fast after a start and after every adoption (block 59, section 2; his 436; the block-58
check's Finding 7).

The first whats_next_today after a door start took 2.24-2.87 s of its own work, and 2.33 s after every adopted dataset:
the quiet line's gem store view (1.42-2.17 s), the rifts list (0.28 s) and the schedule pairing (0.18-0.29 s) were
worked out by that first question.  Now the door's ``warm()`` - at every start and again after every reference reload -
works them out behind the answers in a thread of its own; never by building the whole Command Center, whose quiet line
writes his "since you last looked" mark.
"""

from __future__ import annotations

import shutil
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import gamelists
from compass.mcp.world import World

from tests.compass_support import make_settings, temp_root

THREAD = "compass-door-warms-the-command-center"


class FakeState:
    loaded = True

    def __init__(self, settings) -> None:  # noqa: ANN001
        self.settings = settings
        self.asked: list[tuple[str, str]] = []
        self.warmed = threading.Event()
        self.changed = False

    def load(self) -> None:
        pass

    def refresh_if_changed(self) -> bool:
        if self.changed:
            self.changed = False
            return True
        return False

    def store_view(self) -> dict:
        self.asked.append(("store_view", threading.current_thread().name))
        return {}

    def _schedule_pairing(self, reference: Path) -> dict:
        self.asked.append(("_schedule_pairing", threading.current_thread().name))
        self.warmed.set()
        return {"metas": {}, "map_names": {}}

    def quiet_line(self, **kw) -> dict:  # noqa: ANN003
        self.asked.append(("quiet_line", threading.current_thread().name))
        return {}

    def command_center(self) -> dict:
        self.asked.append(("command_center", threading.current_thread().name))
        return {}

    def _looked_now(self) -> None:
        self.asked.append(("_looked_now", threading.current_thread().name))


class Log:
    def __init__(self) -> None:
        self.said: list[str] = []

    def info(self, message, *args):  # noqa: ANN001, ANN002
        self.said.append(message % args if args else message)

    warning = debug = info


class TheDoorWarmsTheCommandCentersFirstReads(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root / "his")
        (Path(self.settings.storage.state_directory) / "projects").mkdir(parents=True)
        self.temp = self.root / "temp"
        self.temp.mkdir()
        self.log = Log()
        self.states: list[FakeState] = []
        self.rifts: list[str] = []
        real = gamelists.rifts

        def rifts(reference):  # noqa: ANN001, ANN202
            self.rifts.append(threading.current_thread().name)
            return real(reference)

        patcher = mock.patch.object(gamelists, "rifts", side_effect=rifts)
        patcher.start()
        self.addCleanup(patcher.stop)

    def world(self) -> World:
        def made(settings):  # noqa: ANN001, ANN202
            state = FakeState(settings)
            self.states.append(state)
            return state

        world = World(self.settings, logger=self.log, scratch_root=self.temp, state_factory=made, top_up_seconds=0.05)
        self.addCleanup(world.close)
        return world

    def said(self) -> str:
        deadline = time.monotonic() + 5
        while not any("warmed the Command Center's first reads" in line for line in self.log.said):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        return next(line for line in self.log.said if "warmed the Command Center's first reads" in line)

    def test_a_start_works_them_out_behind_the_answers(self) -> None:
        world = self.world()
        world.start()
        self.assertTrue(world.wait_ready(5))
        state = self.states[0]
        self.assertTrue(state.warmed.wait(5), "the warm-up worked out the gem store, the rifts and the pairing")
        self.assertEqual([("store_view", THREAD), ("_schedule_pairing", THREAD)], state.asked)
        self.assertEqual([THREAD], self.rifts)
        said = self.said()
        self.assertTrue(said.startswith("warmed the Command Center's first reads: the gem store "), said)
        self.assertIn(" s, the rifts ", said)
        self.assertIn(" s, the schedule pairing ", said)

    def test_never_by_the_whole_command_center_nor_his_looked_mark(self) -> None:
        world = self.world()
        world.start()
        self.assertTrue(world.wait_ready(5))
        state = self.states[0]
        self.assertTrue(state.warmed.wait(5))
        self.said()
        asked = {name for name, _ in state.asked}
        self.assertFalse(asked & {"command_center", "quiet_line", "_looked_now"}, state.asked)

    def test_an_adopted_dataset_works_them_out_again(self) -> None:
        world = self.world()
        world.start()
        self.assertTrue(world.wait_ready(5))
        state = self.states[0]
        self.assertTrue(state.warmed.wait(5))
        state.warmed.clear()
        state.changed = True                          # the reference read again: a dataset adopted
        self.assertTrue(state.warmed.wait(5), "worked out again after the reference reload")
        self.assertEqual(2, sum(1 for name, _ in state.asked if name == "store_view"))
        self.assertTrue(all(thread == THREAD for _, thread in state.asked))

    def test_an_error_is_a_courtesy_lost_and_the_rest_still_warmed(self) -> None:
        world = self.world()
        world.start()
        self.assertTrue(world.wait_ready(5))
        state = self.states[0]
        self.assertTrue(state.warmed.wait(5))
        state.warmed.clear()
        with mock.patch.object(FakeState, "store_view", side_effect=RuntimeError("no")):
            world.warm()
            self.assertTrue(state.warmed.wait(5), "the pairing is warmed whatever the gem store said")
        self.assertTrue(any("the gem store could not be warmed: no" in line for line in self.log.said))


if __name__ == "__main__":
    unittest.main()
