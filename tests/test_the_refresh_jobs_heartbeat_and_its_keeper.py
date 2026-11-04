"""(block 61, section 3; his 444) The refresh job's heartbeat never stops while it works, and the keeper judges on
time.

What happened (the block-61 report, section 3): the Compass Recorder's keeper judged the refresh job "frozen, nothing
heard since 22:05" on 1 November at 02:50 and "since 02:50" on 2 November at 12:13 while it beat every minute.  Both
times were the moments the keeper had itself started the job: one read of the health file refused in the instant the
job replaced it, and the keeper put its own start time in place of the heartbeat.  Now a refused read is read again,
and failing that judged by the last stamp the keeper read; the job's own health writer says a failure as a warning
and tries once more a second later (it was a debug line, below his log's level).  And two keepers racing to start it
make one job and one pass: the lock is taken before anything is logged.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import shutil
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import recorder_program as rp
from compass.refresh import HEALTH_FILENAME, RefreshJob, read_health

from tests.compass_support import make_settings, temp_root
from tests.test_the_compass_recorder import Clock, Jobs

UTC = _dt.timezone.utc


class Said:
    """A logger that keeps what was said."""

    def __init__(self) -> None:
        self.lines: list[tuple[str, str]] = []

    def _keep(self, level: str, message: str, *args: object, **_: object) -> None:
        self.lines.append((level, message % args if args else message))

    def info(self, message: str, *args: object, **kw: object) -> None:
        self._keep("info", message, *args, **kw)

    def warning(self, message: str, *args: object, **kw: object) -> None:
        self._keep("warning", message, *args, **kw)

    def debug(self, message: str, *args: object, **kw: object) -> None:
        self._keep("debug", message, *args, **kw)

    def warnings(self) -> list[str]:
        return [text for level, text in self.lines if level == "warning"]


class TheHeartbeatBehindALongPull(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.said = Said()
        self.job = RefreshJob(self.settings, logger=self.said, store_provider=lambda: None)
        self.job.HEARTBEAT_SECONDS = 0.2
        self.job.HEALTH_RETRY_SECONDS = 0.05
        self.path = Path(self.settings.storage.state_directory) / "refresh" / HEALTH_FILENAME

    def stamps_during_a_pull(self, seconds: float) -> list[str]:
        seen: list[str] = []
        with self.job._beating("wiki-events"):          # the made long pull
            ends = time.monotonic() + seconds
            while time.monotonic() < ends:
                stamp = (read_health(self.settings) or {}).get("written_at")
                if stamp and stamp not in seen:
                    seen.append(stamp)
                time.sleep(0.02)
        return seen

    def test_written_at_moves_at_every_beat_of_a_long_pull(self) -> None:
        self.assertGreaterEqual(len(self.stamps_during_a_pull(1.1)), 4, "a beat every 0.2 s over 1.1 s")

    def test_a_refused_write_is_a_warning_and_is_tried_again(self) -> None:
        from gw2api import storage

        real, refused = storage.write_json_atomically, [0]

        def refuse_twice(path, payload):                 # noqa: ANN001, ANN202
            if Path(path).name == HEALTH_FILENAME and refused[0] < 2:
                refused[0] += 1
                raise PermissionError(13, "Access is denied", str(path))
            return real(path, payload)

        with mock.patch("compass.refresh.write_json_atomically", side_effect=refuse_twice):
            seen = self.stamps_during_a_pull(1.1)
        warned = self.said.warnings()
        self.assertEqual(len(warned), 2, warned)
        self.assertTrue(all(w.startswith("could not write the health file error=PermissionError") for w in warned))
        self.assertIn("note=tried again in a second", warned[0])
        self.assertGreaterEqual(len(seen), 3, "written_at moved again after the refusals")

    def test_anything_the_payload_raises_is_said_and_never_ends_the_beat(self) -> None:
        real, broke = self.job.health_payload, [0]

        def broken_once():                               # noqa: ANN202
            if broke[0] < 1:
                broke[0] += 1
                raise KeyError("a field")
            return real()

        with mock.patch.object(self.job, "health_payload", side_effect=broken_once):
            seen = self.stamps_during_a_pull(1.1)
        self.assertEqual(len(self.said.warnings()), 1)
        self.assertIn("KeyError", self.said.warnings()[0])
        self.assertGreaterEqual(len(seen), 3)

    def test_the_wait_between_passes_survives_a_payload_that_raises(self) -> None:
        with mock.patch.object(self.job, "health_payload", side_effect=KeyError("a field")):
            self.assertFalse(self.job._heartbeat_wait(0.0, threading.Event()))
        self.assertTrue(self.said.warnings())


class TheKeeperJudgesOnTime(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        self.jobs = Jobs(self.state)
        self.addCleanup(self.jobs.release_all)
        self.clock = Clock()
        self.program = rp.RecorderProgram(self.settings, start=self.start, end=self.jobs.end,
                                          alive=self.jobs.alive, now=self.clock)

    def start(self, job: rp.Job) -> int:
        pid = self.jobs.start(job)
        self.stamp(job)
        return pid

    def stamp(self, job: rp.Job, at: _dt.datetime | None = None) -> None:
        job.health_path(self.state).write_text(json.dumps({job.stamp: (at or self.clock.at).isoformat()}),
                                               encoding="utf-8")

    def the(self, key: str) -> rp.Job:
        return next(j for j in rp.JOBS if j.key == key)

    def beat_all(self) -> None:
        for job in rp.JOBS:
            self.stamp(job)

    def test_a_refused_read_of_a_job_this_program_started_days_ago_ends_nothing(self) -> None:
        self.program.look()                              # started all three here, on 23 October as it were
        for _ in range(16):                              # past the grace, every job beating
            self.clock.forward(rp.KEEPER_SECONDS)
            self.beat_all()
            self.assertEqual([], self.program.look())
        self.clock.forward(8 * 86400)                    # eight days on, still beating every minute
        self.beat_all()
        self.assertEqual([], self.program.look())
        refresh = self.the("refresh")
        from compass import shared

        real_shared, real_path = shared.read_text, Path.read_text
        target = refresh.health_path(self.state)

        def refused_shared(path, *a, **kw):              # noqa: ANN001, ANN002, ANN003, ANN202
            if Path(path) == target:
                raise PermissionError(13, "Access is denied", str(path))
            return real_shared(path, *a, **kw)

        def refused_path(self_, *a, **kw):               # noqa: ANN001, ANN002, ANN003, ANN202
            if Path(self_) == target:
                raise PermissionError(13, "Access is denied", str(self_))
            return real_path(self_, *a, **kw)

        self.clock.forward(rp.KEEPER_SECONDS)
        self.beat_all()
        # Every read of its file refused this look, however it is read (df5f975 read it with Path.read_text).
        with mock.patch("compass.shared.read_text", side_effect=refused_shared),                 mock.patch.object(Path, "read_text", refused_path):
            did = self.program.look()
        self.assertEqual([], did, "judged by the stamp it read 30 s ago, not by its own start eight days ago")
        self.assertEqual([], self.jobs.ended)

    def test_a_stale_health_is_judged_within_one_turn_of_5_minutes(self) -> None:
        for job in rp.START_ORDER:                       # found running: judged by its stamp alone
            self.jobs.start(job)
            self.stamp(job)
        silent_from = self.clock.at
        judged_at = None
        for _ in range(20):
            self.clock.forward(rp.KEEPER_SECONDS)
            self.stamp(self.the("recorder"))
            self.stamp(self.the("puller"))
            did = self.program.look()
            if did:
                judged_at = (self.clock.at - silent_from).total_seconds()
                break
        self.assertIsNotNone(judged_at)
        self.assertGreaterEqual(judged_at, 300)
        self.assertLessEqual(judged_at, 300 + rp.KEEPER_SECONDS)
        heard = rp._clock(silent_from.isoformat())
        self.assertEqual([f"refresh job frozen, nothing heard since {heard}; ended pid 9003 and started again"], did)


class TwoKeepersRacing(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)

    def test_one_refresh_job_and_one_pass(self) -> None:
        from compass import cli

        passes: list[str] = []
        said: list[str] = []
        both = threading.Barrier(2)

        class OnePass:
            def __init__(self, settings, **_):           # noqa: ANN001, ANN003
                pass

            def run(self, stop, *, max_passes=None):     # noqa: ANN001, ANN202
                passes.append(threading.current_thread().name)
                time.sleep(0.5)                          # holding the lock while it works
                return 1

            def write_ended(self, reason):               # noqa: ANN001, ANN202
                pass

        class Log:
            def info(self, message, *args, **_):         # noqa: ANN001, ANN002, ANN003, ANN202
                said.append(message % args if args else message)

        def run(name: str) -> None:
            both.wait(5)                                 # the puller's keeper and the Compass Recorder, at once
            cli.cmd_refresh_job_run(argparse.Namespace(config=None, quiet=True, passes=1))

        with mock.patch("compass.cli.load_settings", return_value=self.settings), \
                mock.patch("compass.cli.configure_logging"), mock.patch("compass.cli.get_logger", return_value=Log()), \
                mock.patch("compass.refresh.RefreshJob", OnePass), mock.patch("builtins.print"):
            threads = [threading.Thread(target=run, args=(n,), name=n) for n in ("the-puller's-keeper",
                                                                                 "the-compass-recorder")]
            for t in threads:
                t.start()
            for t in threads:
                t.join(10)
        self.assertEqual(len(passes), 1, passes)
        self.assertEqual(said, ["refresh job not started: another copy is already running on this computer"])


if __name__ == "__main__":
    unittest.main()
