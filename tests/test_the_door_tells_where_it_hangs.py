"""(block 61, section 1; his 443) The door tells where it hangs.

Three times in four weeks (9, 10 and 30 October) the Compass Recorder ended the door with "door switched on but its
heartbeat stopped at ...", and nothing in the door's own log said where it was.  The door now arms a watchdog in its
own process at every heartbeat (``door.HangWatch``, the interpreter's ``faulthandler``): when the heartbeat has not
moved for the keeper's rule minus a margin (120 - 30 = 90 s), every thread's stack is written into
``state/door/hang-armed.txt``; the keeper keeps it as ``hang-<UTC time>.txt`` once it has ended the door (at most
ten, the oldest dropped) and names it in its line.  A door that beats normally writes no file.

Everything here runs on a scratch store and a free port on 127.0.0.1.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import recorder_program as program
from compass.mcp import door as door_module
from compass.mcp.door import HANG_ARMED, HANGS_KEPT, door_folder, keep_the_hang, read_door, setup, switch

from tests.compass_support import make_settings, temp_root
from tests.test_the_door import a_free_port


def _hangs(state: Path) -> list[Path]:
    return sorted(p for p in door_folder(state).glob("hang-*.txt") if p.name != HANG_ARMED)


class TheDoorsWatchdog(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        setup(self.state)
        data = read_door(self.state)
        data["port"] = a_free_port()
        (door_folder(self.state) / "door.json").write_text(json.dumps(data), encoding="utf-8")

    def run_door(self, fake: mock.MagicMock) -> threading.Thread:
        from compass.mcp import run_door

        patcher = mock.patch("compass.mcp.World", return_value=fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        runner = threading.Thread(target=run_door, args=(self.settings,),
                                  kwargs={"beat_seconds": 0.05, "hang_seconds": 0.5}, name="the-door-under-test")
        runner.start()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not door_module.read_health(self.state).get("alive"):
            time.sleep(0.02)
        return runner

    def close(self, runner: threading.Thread) -> None:
        switch(self.state, False)
        runner.join(timeout=5)
        self.assertFalse(runner.is_alive())

    def test_a_door_that_beats_writes_no_file(self) -> None:
        fake = mock.MagicMock(loaded=True)
        fake.warming_said.return_value = ""
        runner = self.run_door(fake)
        time.sleep(1.5)                                 # three times the watch's 0.5 s, beating every 0.05 s
        self.assertEqual(_hangs(self.state), [])
        armed = door_folder(self.state) / HANG_ARMED
        self.assertEqual(armed.stat().st_size, 0, "armed, and nothing written")
        self.close(runner)
        self.assertEqual(_hangs(self.state), [])
        self.assertFalse(armed.exists(), "an empty armed file is taken away when the door closes")

    def test_a_hang_after_the_slow_flips_pass_writes_every_threads_stack(self) -> None:
        # The made hang: a thread that has just finished its slow-flips pass holds the state's lock on purpose, and
        # the door's heartbeat asks that lock (World.warming_said -> AppState.judging_again takes AppState.lock).
        state_lock = threading.RLock()
        holding, release = threading.Event(), threading.Event()

        def hold_the_lock_after_the_slow_flips_pass() -> None:
            with state_lock:
                holding.set()
                release.wait(10)

        def warming_said() -> str:
            with state_lock:
                return ""

        fake = mock.MagicMock(loaded=True)
        fake.warming_said.side_effect = warming_said
        runner = self.run_door(fake)
        flips = threading.Thread(target=hold_the_lock_after_the_slow_flips_pass, name="compass-flips", daemon=True)
        flips.start()
        holding.wait(5)
        armed = door_folder(self.state) / HANG_ARMED
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not (armed.exists() and armed.stat().st_size):
            time.sleep(0.05)
        dump = armed.read_text(encoding="utf-8")
        self.assertIn("Timeout (0:00:00.500000)!", dump)
        self.assertIn("in hold_the_lock_after_the_slow_flips_pass", dump, "the thread holding the lock")
        self.assertIn("in warming_said", dump, "the heartbeat stuck on it")
        self.assertIn("in run_door", dump)
        release.set()                                   # the beat comes back: the door keeps the dump itself
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not _hangs(self.state):
            time.sleep(0.05)
        kept = _hangs(self.state)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].read_text(encoding="utf-8"), dump)
        self.close(runner)


class TheKeeperNamesTheFile(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        setup(self.state)
        self.ended: list[int] = []
        self.program = program.RecorderProgram(
            self.settings, now=lambda: _dt.datetime.now(tz=_dt.timezone.utc), start=lambda job: None,
            start_door=lambda: 50_001, end=lambda pid: self.ended.append(pid) or True, alive=lambda pid: True)

    def frozen_door(self) -> None:
        folder = door_folder(self.state)
        written = _dt.datetime.now(tz=_dt.timezone.utc) - _dt.timedelta(minutes=10)
        (folder / "health.json").write_text(json.dumps({"alive": True, "pid": os.getpid(),
                                                        "written_at": written.isoformat(), "port": 8871}),
                                            encoding="utf-8")

    def test_the_frozen_line_names_the_kept_file(self) -> None:
        self.frozen_door()
        (door_folder(self.state) / HANG_ARMED).write_text("Timeout (0:01:30)!\nThread 0x1 (most recent call first):\n"
                                                          '  File "x.py", line 1 in stuck\n', encoding="utf-8")
        did: list[str] = []
        self.program.keep_door(did)
        self.assertEqual(len(did), 1)
        kept = _hangs(self.state)
        self.assertEqual(len(kept), 1)
        self.assertIn("heartbeat stopped", did[0])
        self.assertTrue(did[0].endswith(program.DOOR_HANG_FILE.format(path=kept[0])), did[0])
        self.assertIn("in stuck", kept[0].read_text(encoding="utf-8"))
        self.assertFalse((door_folder(self.state) / HANG_ARMED).exists())

    def test_without_a_dump_the_line_is_as_before(self) -> None:
        self.frozen_door()
        did: list[str] = []
        self.program.keep_door(did)
        self.assertEqual(len(did), 1)
        self.assertNotIn("stack", did[0])
        self.assertEqual(_hangs(self.state), [])

    def test_at_most_ten_are_kept_the_oldest_dropped(self) -> None:
        folder = door_folder(self.state)
        for n in range(HANGS_KEPT + 2):
            armed = folder / HANG_ARMED
            armed.write_text(f"dump {n}\n", encoding="utf-8")
            at = time.time() - 3600 + n * 60
            os.utime(armed, (at, at))
            self.assertIsNotNone(keep_the_hang(self.state))
        kept = _hangs(self.state)
        self.assertEqual(len(kept), HANGS_KEPT)
        self.assertEqual(kept[0].read_text(encoding="utf-8"), "dump 2\n", "the two oldest dropped")


if __name__ == "__main__":
    unittest.main()
