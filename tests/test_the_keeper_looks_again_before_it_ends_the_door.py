"""(block 61, section 2; his 443) The keeper looks at the door again before it ends it.

The door was ended on 4, 9, 10 and 30 October with "door switched on but its heartbeat stopped at 23:20" - said at
23:20:15, the heartbeat seconds old.  It was not hung: the keeper read the heartbeat file in the instant the door
replaced it (every ten seconds), Windows refused that read, and the keeper believed the one refused read
(``cli.door_running`` -> None).  Measured on DEDICATED-PC: 3,747 of 78,447 plain reads refused while the file was
replaced.  Reading the door's own code for a lock order that could hang it found none (the block-61 report, section
2).  The keeper now looks again, SECOND_LOOKS times SECOND_LOOK_SECONDS apart, before it ends a door.
"""

from __future__ import annotations

import datetime as _dt
import os
import shutil
import threading
import unittest
from pathlib import Path
from unittest import mock

from gw2api.storage import write_json_atomically

from compass import recorder_program as program
from compass.mcp.door import door_folder, setup
from compass.processes import Running

from tests.compass_support import make_settings, temp_root


class TheKeeperLooksAgain(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        setup(self.state)
        self.ended: list[int] = []
        self.started: list[int] = []
        self.program = program.RecorderProgram(
            self.settings, now=lambda: _dt.datetime.now(tz=_dt.timezone.utc), start=lambda job: None,
            start_door=self.start_door, end=self.end, alive=lambda pid: True)

    def start_door(self) -> int:
        self.started.append(60_000 + len(self.started))
        return self.started[-1]

    def end(self, pid: int) -> bool:
        self.ended.append(pid)
        return True

    def beat(self) -> None:
        write_json_atomically(door_folder(self.state) / "health.json", {
            "alive": True, "pid": os.getpid(), "port": 8871, "doing": "answering questions",
            "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat()})

    def test_one_refused_read_does_not_end_a_beating_door(self) -> None:
        self.beat()
        from compass import cli

        real = cli.door_running
        asked = [0]

        def door_running(settings, now=None):           # noqa: ANN001, ANN202
            asked[0] += 1
            if asked[0] == 1:                           # the first read falls in the door's replace
                return None
            return real(settings, now)

        with mock.patch("compass.cli.door_running", side_effect=door_running):
            did: list[str] = []
            self.program.keep_door(did)
        self.assertEqual(did, [])
        self.assertEqual(self.ended, [])
        self.assertEqual(self.started, [])

    def test_a_door_rewriting_its_heartbeat_is_never_ended(self) -> None:
        # The order on DEDICATED-PC: the door's beat replaces health.json while the keeper reads it.  Here the door
        # replaces it as fast as it can, and the keeper looks 1,500 times (df5f975 ended it at 5 of them).
        self.beat()
        stop = threading.Event()

        def door() -> None:
            while not stop.is_set():
                try:
                    self.beat()
                except OSError:
                    pass
                stop.wait(0.002)

        writer = threading.Thread(target=door, name="the-door-beating", daemon=True)
        writer.start()
        try:
            for _ in range(1500):
                did: list[str] = []
                self.program.keep_door(did)
                self.assertEqual(did, [], "a beating door was ended")
                self.program.door_pid = None
        finally:
            stop.set()
            writer.join(5)
        self.assertEqual(self.ended, [])

    def test_a_door_whose_heartbeat_really_stopped_is_still_ended(self) -> None:
        old = _dt.datetime.now(tz=_dt.timezone.utc) - _dt.timedelta(minutes=10)
        write_json_atomically(door_folder(self.state) / "health.json", {
            "alive": True, "pid": os.getpid(), "port": 8871, "written_at": old.isoformat()})
        with mock.patch("compass.processes.look_at", return_value=Running(os.getpid())):
            did: list[str] = []
            self.program.keep_door(did)
        self.assertEqual(len(did), 1)
        self.assertIn("heartbeat stopped", did[0])
        self.assertEqual(self.ended, [os.getpid()])

    def test_the_second_looks(self) -> None:
        self.assertEqual((program.SECOND_LOOKS, program.SECOND_LOOK_SECONDS), (4, 0.25))


if __name__ == "__main__":
    unittest.main()
