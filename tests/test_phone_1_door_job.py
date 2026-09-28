"""(phone 1, section 5) The door is the Compass Recorder's fourth job.

Started as ``pythonw -m compass door run`` while door.json says on and it does
not answer - no launcher file, no start-up entry of its own - given time to load,
started again at once when it dies, ended and started again when its heartbeat
stops, ended when it outlives "door off".  Since phone 2 it runs only while its
own switch is on and the recording is not stopped: "Stop recording" closes it too
(tests/test_phone_2_stop_closes_the_door.py).  The real start, kill, off, stop and
start on a scratch store is tools/phone_truth_recorder.py, quoted in the reports.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import unittest
from pathlib import Path

from compass import recorder_program as program
from compass.mcp.door import door_folder, setup, switch

from tests.compass_support import make_settings, temp_root

NOW = _dt.datetime(2026, 9, 27, 23, 0, tzinfo=_dt.timezone.utc)


class Clock:
    def __init__(self) -> None:
        self.at = NOW

    def __call__(self) -> _dt.datetime:
        return self.at

    def later(self, seconds: float) -> None:
        self.at += _dt.timedelta(seconds=seconds)


class TheDoorJob(unittest.TestCase):
    def setUp(self):
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        setup(self.state)
        self.clock = Clock()
        self.started: list[int] = []
        self.ended: list[int] = []
        self.dead: set[int] = set()
        self.program = program.RecorderProgram(
            self.settings, now=self.clock, start=lambda job: None, start_door=self.start_door,
            end=self.end, alive=lambda pid: pid not in self.dead)

    def start_door(self) -> int:
        pid = 50_000 + len(self.started)
        self.started.append(pid)
        return pid

    def end(self, pid: int) -> bool:
        self.ended.append(pid)
        self.dead.add(pid)
        return True

    def beat(self, pid: int, *, alive: bool = True, seconds_ago: float = 0.0) -> None:
        folder = door_folder(self.state)
        folder.mkdir(parents=True, exist_ok=True)
        written = self.clock() - _dt.timedelta(seconds=seconds_ago)
        (folder / "health.json").write_text(json.dumps({"alive": alive, "pid": pid, "written_at": written.isoformat(),
                                                        "doing": "answering questions", "port": 8871}),
                                            encoding="utf-8")

    def look(self) -> list[str]:
        did: list[str] = []
        self.program.keep_door(did)
        return did

    def test_on_and_not_answering_it_is_started(self):
        did = self.look()
        self.assertEqual(did, [program.DOOR_STARTED])
        self.assertEqual(len(self.started), 1)
        self.assertEqual(self.program.events[-1]["job"], program.DOOR_KEY)

    def test_while_it_loads_it_is_given_time(self):
        self.look()
        self.clock.later(30)
        self.assertEqual(self.look(), [])
        self.assertEqual(len(self.started), 1)

    def test_one_that_died_while_loading_is_started_again_at_once(self):
        self.look()
        self.dead.add(self.started[0])
        self.clock.later(30)
        self.assertEqual(self.look(), [program.DOOR_STARTED])
        self.assertEqual(len(self.started), 2)

    def test_a_door_that_beats_is_left_alone(self):
        self.beat(os.getpid())                      # a pid that is really alive: door_running believes it
        self.assertEqual(self.look(), [])
        self.assertEqual(self.started, [])

    def test_a_frozen_door_is_ended_and_started_again(self):
        self.beat(os.getpid(), seconds_ago=600)     # alive but silent for ten minutes
        self.dead.discard(os.getpid())
        did = self.look()
        self.assertEqual(len(did), 1)
        self.assertIn("heartbeat stopped", did[0])
        self.assertEqual(self.ended, [os.getpid()])
        self.assertEqual(len(self.started), 1)

    def test_switched_off_it_is_not_started(self):
        switch(self.state, False)
        self.assertEqual(self.look(), [])
        self.assertEqual(self.started, [])

    def test_one_that_outlives_door_off_is_ended(self):
        self.beat(os.getpid())
        switch(self.state, False)
        self.clock.at = _dt.datetime.now(tz=_dt.timezone.utc) + _dt.timedelta(seconds=30)
        self.beat(os.getpid())
        self.assertEqual(self.look(), [])           # it closes itself within ten seconds: not yet
        self.clock.later(60)
        self.beat(os.getpid())
        did = self.look()
        self.assertEqual(len(did), 1)
        self.assertIn("after it was switched off", did[0])

    def test_while_the_recording_is_stopped_no_door_is_started(self):
        # Phone 1 kept the door on its own switch alone; his decision of 27 September
        # (phone 2, section 2) closes it with the recording.
        folder = program.program_dir(self.settings)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / program.STOPPED_FILENAME).write_text(json.dumps({"at": NOW.isoformat(), "by": "you"}),
                                                       encoding="utf-8")
        did = self.program.look()
        self.assertNotIn(program.DOOR_STARTED, did)
        self.assertEqual(self.started, [])

    def test_the_door_is_started_as_pythonw_m_compass_door_run_with_no_launcher_file(self):
        from unittest import mock

        with mock.patch("compass.cli.start_windowless", return_value=(4321, True, "")) as started:
            pid = program.RecorderProgram(self.settings, config=str(self.root / "c.json"))._start_door_detached()
        self.assertEqual(pid, 4321)
        arguments = started.call_args.args[0]
        self.assertEqual(arguments, ["-m", "compass", "door", "run", "--quiet"])
        self.assertTrue(str(started.call_args.kwargs["config"]).endswith("c.json"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
