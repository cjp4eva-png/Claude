"""(C11.2) The recorder's heartbeat keeps going while its hourly sweep runs.

Every hour, for the three to four minutes of the full-depth listings sweep
(10:02 to 10:06 on 16 September, 21:55 to 22:00 the night before), the recorder
wrote no heartbeat.  The health window calls three minutes of quiet frozen, so
every hour it called a working recorder frozen and told the owner to end it in
Task Manager.

Two halves, tested apart: the recorder writes every minute while a job runs and
says what it is on ("full depth, chunk 2 of 3"), and the window reads that as
alive - while a heartbeat that has really stopped still reads frozen.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from gw2api.testing import bulk_echo

from compass import health
from compass.processes import Running

from tests.compass_support import make_settings, temp_root
from tests.test_market import MarketBase, listing_body


class Heard:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, message: str, *args: Any) -> None:
        self.lines.append(message % args if args else message)

    debug = warning = error = info


class TheRecorderBeatsDuringASweep(MarketBase):
    def test_a_slow_sweep_writes_the_heartbeat_and_says_which_chunk_it_is_on(self) -> None:
        recorder = self.recorder()
        recorder.HEARTBEAT_SECONDS = 0.05
        heard = Heard()
        recorder.log = heard
        health_file = recorder.state_dir / "market-health.json"
        echo = bulk_echo({r["id"]: r for r in listing_body(self.tradable)})
        seen: list[str] = []
        calls = {"n": 0}

        def slow(call):  # type: ignore[no-untyped-def]
            calls["n"] += 1
            if calls["n"] == 2:
                # The second chunk takes a while: long enough for several beats,
                # and the file is read from outside while it waits, as the
                # health window reads it.
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    try:
                        doing = json.loads(health_file.read_text(encoding="utf-8")).get("doing", "")
                    except (OSError, ValueError):
                        doing = ""
                    if doing:
                        seen.append(doing)
                    if len([s for s in seen if "chunk 2 of 3" in s]) >= 3:
                        break
                    time.sleep(0.02)
            return echo(call)

        self.transport.handle("/v2/commerce/listings?ids=", slow, instead=True)
        run = recorder.run_job(recorder.jobs["listings"])
        self.assertTrue(run.ok, run.error)
        self.assertIn("full depth, chunk 2 of 3", seen)
        beats = [line for line in heard.lines if line.startswith("heartbeat ")]
        self.assertGreaterEqual(len(beats), 2, "a heartbeat line in the log for every beat")
        self.assertTrue(any("doing=full depth, chunk 2 of 3" in line for line in beats), beats)
        self.assertEqual("", recorder.doing, "between jobs there is nothing to say")
        recorder.write_health()
        self.assertEqual("", json.loads(health_file.read_text(encoding="utf-8"))["doing"])

    def test_the_heartbeat_stops_when_the_job_ends(self) -> None:
        recorder = self.recorder()
        recorder.HEARTBEAT_SECONDS = 0.02
        recorder.log = Heard()
        recorder.run_job(recorder.jobs["prices"])
        alive = [t for t in threading.enumerate() if t.name.startswith("recorder-heartbeat-")]
        self.assertEqual([], alive)


class TheWindowReadsIt(unittest.TestCase):
    NOW = _dt.datetime(2026, 9, 16, 14, 4, tzinfo=_dt.timezone.utc)

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        (self.state / "market").mkdir(parents=True)

    def write(self, **over: Any) -> None:
        body = {"alive": True, "checked_at": (self.NOW - _dt.timedelta(seconds=30)).isoformat(),
                "doing": "full depth, chunk 42 of 140", "requests_made": 4441, "api_key": "healthy",
                "jobs": {"prices": {"interval_minutes": 5, "last": {"records": 27993,
                                                                     "finished_at": "2026-09-16T14:02:00+00:00"},
                                    "next_due": "2026-09-16T14:07:00+00:00"}},
                "position": {}}
        body.update(over)
        (self.state / "market" / "market-health.json").write_text(json.dumps(body), encoding="utf-8")
        (self.state / "market" / "recorder.pid").write_text("Dedicated-PC pid=20928 run\n", encoding="utf-8")

    def row(self) -> dict[str, Any]:
        with mock.patch.object(health, "look_at", lambda pid: Running(20928, None, 121.0)):
            return health._recorder_row(self.settings, self.NOW).to_dict()

    def test_two_minutes_into_the_hourly_sweep_reads_alive_and_working(self) -> None:
        self.write()
        row = self.row()
        self.assertEqual("alive", row["chip"])
        self.assertFalse(row["problem"])
        self.assertEqual("working: full depth, chunk 42 of 140", row["notes"][0])

    def test_a_heartbeat_that_has_really_stopped_still_reads_frozen(self) -> None:
        self.write(checked_at=(self.NOW - _dt.timedelta(minutes=9)).isoformat())
        row = self.row()
        self.assertEqual(health.FROZEN, row["chip"])
        self.assertTrue(row["problem"])

    def test_between_jobs_there_is_no_working_line(self) -> None:
        self.write(doing="")
        self.assertFalse(any(n.startswith("working:") for n in self.row()["notes"]))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
