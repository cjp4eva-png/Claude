"""(C12.1) No program dies silently.

On 16 September the recorder died at 07:56:19 and the puller at 09:34:41, each
on a rename Windows refused because somebody was reading the file, and neither
log said a word: the boundary in ``cli.main`` printed the error to a console a
windowless program does not have.  The audit then showed a full disk ending the
recorder at its first write, a full logs folder losing every line silently, and
leftover temporary files that nobody ever took away.

What these pin:

* a save refused while somebody reads the file is tried again, and lands;
* a folder that cannot be written is a sentence in the health file and a red row
  on the health window, and the next pass that can write takes it away;
* a death leaves its traceback in the program's own log and "ended: <reason>" in
  its health file, launched the way the scheduled task launches it;
* a lost log line is counted, never shouted;
* each program takes away its own leftovers at start, and says so.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import runpy
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from gw2api import observability
from gw2api.storage import TROUBLES, replace_patiently, write_json_atomically

from compass import health
from compass.leftovers import orphan_parts, remove_leftovers, stale_marker
from compass.processes import Running

from tests.compass_support import make_settings, temp_root, with_paths_inside
from tests.test_market import MarketBase

HERE = Path(__file__).resolve().parent.parent


class Heard:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, message: str, *args: Any, **kw: Any) -> None:
        self.lines.append(message % args if args else message)

    debug = warning = error = critical = info


def hold_open(path: Path, seconds: float) -> threading.Thread:
    """Somebody reading the file - a window, the audit's own loop - for a while."""
    opened = threading.Event()

    def read() -> None:
        with path.open("rb"):
            opened.set()
            time.sleep(seconds)

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    opened.wait(5)
    return thread


def deny_writes(folder: Path) -> None:
    """A read-only folder, the way Windows makes one: nobody may add a file to it."""
    subprocess.run(["icacls", str(folder), "/deny", "*S-1-1-0:(OI)(CI)(W)"],
                   check=True, capture_output=True)


def allow_writes(folder: Path) -> None:
    subprocess.run(["icacls", str(folder), "/remove:d", "*S-1-1-0"], check=True, capture_output=True)


class ASaveThatIsRefusedIsTriedAgain(unittest.TestCase):
    def setUp(self) -> None:
        TROUBLES.clear()

    @unittest.skipUnless(sys.platform == "win32", "only Windows refuses a rename over an open file")
    def test_a_rename_refused_while_somebody_reads_lands_on_a_later_try(self) -> None:
        root = temp_root()
        path = root / "sweep-prices.json"
        write_json_atomically(path, {"n": 1})
        reader = hold_open(path, 1.2)
        with self.assertLogs("gw2api.storage", level="INFO") as said:
            write_json_atomically(path, {"n": 2})
        reader.join()
        self.assertEqual({"n": 2}, json.loads(path.read_text(encoding="utf-8")))
        self.assertTrue(any("save retried file=sweep-prices.json attempt=1 of=10" in line
                            for line in said.output), said.output)
        self.assertTrue(any("save landed file=sweep-prices.json" in line for line in said.output),
                        said.output)
        self.assertEqual([], TROUBLES.open(), "a save that landed leaves nothing to say")
        self.assertEqual([], [p.name for p in root.iterdir() if p.name.endswith(".tmp")])

    @unittest.skipUnless(sys.platform == "win32", "only Windows refuses a rename over an open file")
    def test_a_rename_still_refused_after_ten_tries_is_written_down_and_leaves_nothing(self) -> None:
        root = temp_root()
        path = root / "market-schedule.json"
        write_json_atomically(path, {"n": 1})
        reader = hold_open(path, 1.0)
        with mock.patch("gw2api.storage.RENAME_SECONDS", 0.2), \
             mock.patch("gw2api.storage.replace_patiently",
                        side_effect=lambda s, t: replace_patiently(s, t, tries=3, seconds=0.1)):
            with self.assertRaises(PermissionError):
                write_json_atomically(path, {"n": 2})
        reader.join()
        [trouble] = TROUBLES.open()
        self.assertEqual("market-schedule.json", trouble.file)
        self.assertTrue(trouble.words().startswith("cannot write market-schedule.json: [WinError 5]"),
                        trouble.words())
        self.assertIn(", since ", trouble.words())
        self.assertEqual([], [p.name for p in root.iterdir() if p.name.endswith(".tmp")],
                         "the temporary file goes with the failed save")

    def test_a_disk_that_is_full_is_not_waited_for(self) -> None:
        """Only a refusal is worth another try; a full disk is written down at once."""
        root = temp_root()
        path = root / "latest.json"
        full = OSError(28, "No space left on device")
        started = time.monotonic()
        with mock.patch("gw2api.storage.json.dump", side_effect=full):
            with self.assertRaises(OSError):
                write_json_atomically(path, {"n": 1})
        self.assertLess(time.monotonic() - started, 1.0)
        [trouble] = TROUBLES.open()
        self.assertEqual("cannot write latest.json: No space left on device", trouble.words().split(", since")[0])
        write_json_atomically(path, {"n": 2})
        self.assertEqual([], TROUBLES.open(), "the next write that works heals the folder")


class TheRecorderCarriesOn(MarketBase):
    def setUp(self) -> None:
        super().setUp()
        TROUBLES.clear()

    def tearDown(self) -> None:
        TROUBLES.clear()

    @unittest.skipUnless(sys.platform == "win32", "only Windows refuses a rename over an open file")
    def test_a_state_file_held_open_while_it_is_saved_does_not_stop_the_cycles(self) -> None:
        recorder = self.recorder()
        recorder.run_once()
        self.assertEqual(1, recorder.cycles)
        schedule = recorder.state_dir / "market-schedule.json"
        reader = hold_open(schedule, 1.5)
        with self.assertLogs("gw2api.storage", level="INFO") as said:
            recorder.run_once(force=True)
        reader.join()
        recorder.run_once()
        self.assertEqual(3, recorder.cycles, "the cycle count keeps rising")
        self.assertTrue(any("save retried file=market-schedule.json" in line for line in said.output),
                        said.output)
        self.assertTrue(any("save landed file=market-schedule.json" in line for line in said.output),
                        said.output)
        health_file = json.loads((recorder.state_dir / "market-health.json").read_text(encoding="utf-8"))
        self.assertEqual([], health_file["cannot_write"])

    @unittest.skipUnless(sys.platform == "win32", "icacls is how a Windows folder is made read-only")
    def test_a_read_only_archive_folder_is_said_red_and_heals_on_the_next_pass(self) -> None:
        recorder = self.recorder()
        heard = Heard()
        recorder.log = heard
        prices = recorder.archive_root / "prices"
        prices.mkdir(parents=True, exist_ok=True)
        deny_writes(prices)
        try:
            run = recorder._run_guarded(recorder.jobs["prices"], stop=None)
            self.assertIsNone(run, "the job stops; the recorder does not")
            recorder.write_health()
            said = json.loads((recorder.state_dir / "market-health.json").read_text(encoding="utf-8"))
            [fault] = said["cannot_write"]
            self.assertTrue(fault["words"].startswith("cannot write "), fault)
            self.assertIn("[WinError 5] Access is denied, since ", fault["words"])
            requests = self.client.requests_made
            # The next minute, still read-only: no request is spent on a sweep
            # that could not be kept.
            self.clock.advance(seconds=61)
            self.assertIsNone(recorder._run_guarded(recorder.jobs["prices"], stop=None))
            self.assertEqual(requests, self.client.requests_made, "its API budget is kept")
            self.assertTrue(any(line.startswith("job skipped") for line in heard.lines), heard.lines)
            row = self.row(recorder)
            self.assertEqual(("cannot write", "bad"), (row["chip"], row["tone"]))
            self.assertEqual(fault["words"], row["saying"])
        finally:
            allow_writes(prices)
        self.clock.advance(seconds=61)
        run = recorder._run_guarded(recorder.jobs["prices"], stop=None)
        self.assertIsNotNone(run)
        self.assertTrue(run.ok, run.error)
        recorder.write_health()
        said = json.loads((recorder.state_dir / "market-health.json").read_text(encoding="utf-8"))
        self.assertEqual([], said["cannot_write"])
        row = self.row(recorder)
        self.assertEqual(("alive", "ok"), (row["chip"], row["tone"]))
        self.assertTrue(any(line.startswith("writes work again") for line in heard.lines), heard.lines)

    def row(self, recorder: Any) -> dict[str, Any]:
        (recorder.state_dir / "recorder.pid").write_text("TEST pid=1 run\n", encoding="utf-8")
        now = recorder.clock.now()
        with mock.patch.object(health, "look_at", return_value=Running(1, now, 80.0)):
            return health._recorder_row(self.settings, now).to_dict()

    def test_a_cycle_that_raises_is_a_line_in_the_log_and_the_loop_goes_on(self) -> None:
        recorder = self.recorder()
        heard = Heard()
        recorder.log = heard
        recorder.positions.start = lambda: True           # type: ignore[method-assign]
        recorder.positions.stop = lambda: None            # type: ignore[method-assign]
        calls = {"n": 0}
        real = recorder.run_once

        def once(**kw: Any) -> Any:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("audit B: a cycle that goes wrong")
            return real(**kw)

        recorder.run_once = once                          # type: ignore[method-assign]
        recorder.run_forever(max_cycles=2)
        self.assertEqual(2, recorder.cycles)
        self.assertTrue(any(line.startswith("cycle failed") for line in heard.lines), heard.lines)


class ADeathLeavesItsReason(unittest.TestCase):
    """The launcher the scheduled task runs, with a recorder that raises."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.config = self.root / "config.local.json"
        self.config.write_text(json.dumps(with_paths_inside(self.root, {
            "features": [],
            "storage": {"directory": str(self.root / "archive"),
                        "gap_database": str(self.root / "archive" / "gaps.sqlite"),
                        "state_directory": str(self.root / "state")},
            "logging": {"directory": str(self.root / "logs"), "console": False},
            "market": {"watchlist_file": str(self.root / "config" / "watchlist.json")},
        })), encoding="utf-8")
        self.cwd = os.getcwd()
        self.path = list(sys.path)

    def tearDown(self) -> None:
        os.chdir(self.cwd)
        sys.path[:] = self.path
        from compass import cli

        cli.LAST_WORDS.clear()
        package = logging.getLogger("gw2api")
        for handler in list(package.handlers):
            if isinstance(handler, logging.FileHandler):
                package.removeHandler(handler)
                handler.close()

    def test_an_error_inside_the_launcher_leaves_the_traceback_in_the_log_and_the_health_file(self) -> None:
        from compass import cli
        from compass.market import MarketRecorder

        real_main = cli.main
        config = str(self.config)

        def main(argv: list[str], from_launcher: bool = False) -> int:
            return real_main(["--config", config, *argv], from_launcher=from_launcher)

        def boom(self: Any, **kw: Any) -> int:
            raise RuntimeError("audit B: the recorder's loop raised")

        with mock.patch.object(cli, "main", side_effect=main), \
             mock.patch.object(MarketRecorder, "run_forever", boom):
            with self.assertRaises(RuntimeError):
                runpy.run_path(str(HERE / "Market Recorder (no window).pyw"), run_name="__main__")
        log = (self.root / "logs" / "compass-recorder.log").read_text(encoding="utf-8")
        self.assertIn("CRITICAL ended: RuntimeError: audit B: the recorder's loop raised", log)
        self.assertIn("Traceback (most recent call last):", log)
        self.assertIn('in boom', log)
        self.assertIn("market recorder stopped on an error it could not handle: "
                      "RuntimeError: audit B: the recorder's loop raised", log)
        said = json.loads((self.root / "state" / "market" / "market-health.json").read_text(encoding="utf-8"))
        self.assertEqual("ended: RuntimeError: audit B: the recorder's loop raised", said["ended"])
        self.assertFalse(said["alive"])

    def test_the_health_window_names_the_reason_on_the_stopped_row(self) -> None:
        settings = make_settings(self.root)
        folder = Path(settings.storage.state_directory) / "market"
        folder.mkdir(parents=True, exist_ok=True)
        now = _dt.datetime.now(tz=_dt.timezone.utc)
        (folder / "market-health.json").write_text(json.dumps({
            "alive": False, "checked_at": (now - _dt.timedelta(minutes=2)).isoformat(),
            "ended": "ended: RuntimeError: audit B", "jobs": {}}), encoding="utf-8")
        with mock.patch.object(health, "look_at", return_value=None):
            row = health._recorder_row(settings, now).to_dict()
        self.assertEqual("not answering", row["chip"])
        self.assertEqual("ended: RuntimeError: audit B", row["notes"][0])


class ALostLogLineIsCounted(unittest.TestCase):
    def setUp(self) -> None:
        TROUBLES.clear()
        observability.LOST_LINES.update(count=0, since=None, reason="", healed_at=None)

    def tearDown(self) -> None:
        observability.LOST_LINES.update(count=0, since=None, reason="", healed_at=None)
        TROUBLES.clear()

    def test_a_full_logs_folder_loses_lines_quietly_and_counts_them(self) -> None:
        root = temp_root()
        handler = observability.SharedRotatingFileHandler(root / "compass-recorder.log", maxBytes=10**6,
                                                         backupCount=1, encoding="utf-8")
        logger = logging.Logger("lost-lines-test")
        logger.addHandler(handler)
        full = OSError(28, "No space left on device")
        try:
            with mock.patch.object(handler, "flush", side_effect=full), \
                 mock.patch("sys.stderr") as stderr:
                logger.error("heartbeat %s", "one")
                logger.error("heartbeat %s", "two")
            self.assertFalse(stderr.write.called, "nothing is shouted at a console that is not there")
            lost = observability.lost_log_lines()
            self.assertEqual(2, lost["count"])
            self.assertIn("No space left on device", lost["reason"])
            [trouble] = TROUBLES.open()
            self.assertEqual("compass-recorder.log", trouble.file)
            logger.error("heartbeat %s", "three")
            self.assertIsNotNone(observability.lost_log_lines()["healed_at"])
            self.assertEqual([], TROUBLES.open(), "the first line that lands takes the fault away")
        finally:
            handler.close()


class LeftoversAreTakenAway(unittest.TestCase):
    def old(self, path: Path, text: str = "{}", minutes: float = 10) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        then = time.time() - minutes * 60
        os.utime(path, (then, then))
        return path

    def test_a_leftover_is_removed_and_named_with_its_time(self) -> None:
        root = temp_root()
        leftover = self.old(root / "market" / "tmp9b9h33lf.tmp")
        when = _dt.datetime.fromtimestamp(leftover.stat().st_mtime).strftime("%H:%M")
        young = root / "market" / "market-schedule.json.abc.tmp"
        young.write_text("{}", encoding="utf-8")
        heard = Heard()
        removed = remove_leftovers([root / "market"], log=heard)
        self.assertEqual(["tmp9b9h33lf.tmp"], removed)
        self.assertIn(f"removed leftover tmp9b9h33lf.tmp from {when}", heard.lines)
        self.assertTrue(young.is_file(), "a save younger than a minute may be somebody's, in progress")

    def test_the_only_whole_copy_of_a_cut_file_is_kept_for_the_reader(self) -> None:
        root = temp_root()
        self.old(root / "projects" / "projects.json", '{"projects": [{"na')
        whole = self.old(root / "projects" / "projects.json.tmp", '{"projects": []}')
        heard = Heard()
        self.assertEqual([], remove_leftovers([root / "projects"], log=heard))
        self.assertTrue(whole.is_file())
        self.assertTrue(heard.lines[0].startswith("kept leftover projects.json.tmp"), heard.lines)

    def test_an_orphan_part_goes_and_the_resume_point_stays(self) -> None:
        root = temp_root() / "market"
        orphan = self.old(root / "prices" / "2026-09-16" / "142541-24533994.jsonl.part", "")
        resume = self.old(root / "prices" / "2026-09-16" / "150000-aaaabbbb.jsonl.part", "")
        heard = Heard()
        removed = remove_leftovers([], log=heard, parts=orphan_parts(root), keep_parts=[resume])
        self.assertEqual(["142541-24533994.jsonl.part"], removed)
        self.assertTrue(resume.is_file())

    def test_a_refresh_marker_nobody_has_touched_for_five_minutes_goes(self) -> None:
        root = temp_root()
        marker = self.old(root / "refresh-job.json", minutes=6)
        fresh = self.old(root / "other" / "refresh-job.json", minutes=1)
        heard = Heard()
        self.assertTrue(stale_marker(marker, log=heard))
        self.assertFalse(stale_marker(fresh, log=heard))
        self.assertFalse(marker.exists())
        self.assertTrue(fresh.exists())

    def test_the_recorder_takes_its_own_at_start(self) -> None:
        base = MarketBase("setUp")
        base.setUp()
        recorder = base.recorder()
        heard = Heard()
        recorder.log = heard
        self.old(recorder.state_dir / "tmp9b9h33lf.tmp")
        part = self.old(recorder.archive_root / "prices" / "2026-09-16" / "142541-24533994.jsonl.part", "")
        removed = recorder.remove_leftovers()
        self.assertEqual({"tmp9b9h33lf.tmp", "142541-24533994.jsonl.part"}, set(removed))
        self.assertFalse(part.exists())


class ThePullerCarriesOn(unittest.TestCase):
    def setUp(self) -> None:
        TROUBLES.clear()

    def test_a_page_that_cannot_be_kept_stays_in_the_queue_and_the_puller_waits(self) -> None:
        from compass.gw2app import Gw2AppPuller, Task

        root = temp_root()
        settings = make_settings(root)
        heard = Heard()

        class Http:
            def get_json(self, url: str, **kw: Any) -> Any:
                return {"id": 1}

        puller = Gw2AppPuller(settings, http=Http(), logger=heard, item_ids=lambda: [5])
        full = OSError(28, "No space left on device")
        with mock.patch.object(Gw2AppPuller, "_write", side_effect=full):
            self.assertIsNone(puller.step())
        self.assertGreater(puller.write_blocked_until, 0)
        self.assertTrue(any(line.startswith("gw2app could not keep a page") for line in heard.lines))
        self.assertNotIn(5, puller._done["items"], "the page stays to be fetched again")
        with mock.patch("compass.gw2app.write_json_atomically", side_effect=full):
            self.assertFalse(puller._save_progress())
            puller.write_health()                        # never raises


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
