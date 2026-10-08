"""`status` says "not running" for a window that is not running (block 52, section 6; question 388 of 7 Oct, the
block-51 install report's Finding 2).

On DEDICATED-PC, where no Compass window runs, `status`'s "Programs, and the commit each runs" listed "Compass window
commit not written" - read from a heartbeat.json of 27 September a window left in state\\window when it ran then.  The
health page's rows judge a program alive by its heartbeat's age; `status`'s list did not.  Now it judges the window as
the page does: a heartbeat older than the alive window (three minutes) says "not running (its last heartbeat <date>
<time>)", never "commit not written" for a window that is not running; a running window whose beat older code wrote
still says "commit not written", and one that names its commit names it.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import io
import json
import os
import shutil
import unittest
from pathlib import Path

from compass import cli, health
from tests.compass_support import make_settings, temp_root, with_paths_inside

NOW = _dt.datetime(2026, 10, 7, 23, 50, tzinfo=_dt.timezone.utc)
#: His file of 27 September, as it stands in his state\window (read on 7 October).
HIS_OLD_BEAT = {"written_at": "2026-09-27T19:16:53.574429+00:00", "machine": "DEDICATED-PC",
                "loaded_at": "2026-09-27T19:13:23.163390+00:00", "read_mirror_at": None}


class TheWindowLineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.beat = Path(self.settings.storage.state_directory) / "window" / health.WINDOW_BEAT
        self.beat.parent.mkdir(parents=True, exist_ok=True)

    def window(self, now: _dt.datetime = NOW) -> str:
        return dict(health.program_commits(self.settings, now=now))["Compass window"]

    def test_his_27_september_file_says_not_running_with_its_time(self) -> None:
        self.beat.write_text(json.dumps(HIS_OLD_BEAT), encoding="utf-8")
        last = _dt.datetime(2026, 9, 27, 19, 16, 53, tzinfo=_dt.timezone.utc).astimezone()
        self.assertEqual(f"not running (its last heartbeat {last:%Y-%m-%d %H:%M})", self.window())
        self.assertNotIn("commit not written", self.window())

    def test_a_fresh_beat_names_its_commit(self) -> None:
        beat = {"written_at": (NOW - _dt.timedelta(seconds=30)).isoformat(), "commit": "fc372eb"}
        self.beat.write_text(json.dumps(beat), encoding="utf-8")
        self.assertEqual("fc372eb", self.window())

    def test_a_running_window_older_code_wrote_still_says_commit_not_written(self) -> None:
        self.beat.write_text(json.dumps({"written_at": (NOW - _dt.timedelta(minutes=1)).isoformat()}), encoding="utf-8")
        self.assertEqual("commit not written", self.window())

    def test_the_alive_window_is_the_health_pages(self) -> None:
        self.assertEqual(_dt.timedelta(minutes=3), health.HEARTBEAT_ALLOWANCE)
        beat = {"written_at": (NOW - _dt.timedelta(minutes=2, seconds=59)).isoformat(), "commit": "fc372eb"}
        self.beat.write_text(json.dumps(beat), encoding="utf-8")
        self.assertEqual("fc372eb", self.window())
        self.assertTrue(self.window(NOW + _dt.timedelta(seconds=2)).startswith("not running (its last heartbeat "))

    def test_a_beat_that_never_said_when_is_dated_by_its_file(self) -> None:
        self.beat.write_text(json.dumps({"commit": "c504fba"}), encoding="utf-8")
        stamp = _dt.datetime(2026, 9, 27, 19, 16, 53, tzinfo=_dt.timezone.utc).timestamp()
        os.utime(self.beat, (stamp, stamp))
        last = _dt.datetime.fromtimestamp(stamp, tz=_dt.timezone.utc).astimezone()
        self.assertEqual(f"not running (its last heartbeat {last:%Y-%m-%d %H:%M})", self.window())

    def test_no_file_is_still_no_health_file(self) -> None:
        self.assertEqual("no health file", self.window())

    def test_the_other_programs_are_as_before(self) -> None:
        state = Path(self.settings.storage.state_directory)
        (state / "door").mkdir(parents=True, exist_ok=True)
        (state / "door" / "health.json").write_text(json.dumps({"commit": "e83f19e"}), encoding="utf-8")
        self.beat.write_text(json.dumps(HIS_OLD_BEAT), encoding="utf-8")
        said = dict(health.program_commits(self.settings, now=NOW))
        self.assertEqual(("e83f19e", "no health file"), (said["Door"], said["Market recorder"]))


class StatusPrintsItTests(unittest.TestCase):
    def test_status_prints_the_line(self) -> None:
        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)
        state = root / "state"
        config = root / "config.local.json"
        config.write_text(json.dumps(with_paths_inside(root, {
            "features": [],
            "storage": {"directory": str(root / "archive"), "gap_database": str(root / "archive" / "gaps.sqlite"),
                        "state_directory": str(state)},
            "logging": {"directory": str(root / "logs"), "console": False},
            "reference": {"directory": str(root / "reference"), "check_contracts": False,
                          "arenanet_sources": [], "web_sources": []}})), encoding="utf-8")
        (state / "window").mkdir(parents=True, exist_ok=True)
        (state / "window" / health.WINDOW_BEAT).write_text(json.dumps(HIS_OLD_BEAT), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--config", str(config), "status"])
        self.assertEqual(0, code)
        last = _dt.datetime(2026, 9, 27, 19, 16, 53, tzinfo=_dt.timezone.utc).astimezone()
        self.assertIn(f"  Compass window         not running (its last heartbeat {last:%Y-%m-%d %H:%M})",
                      out.getvalue())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
