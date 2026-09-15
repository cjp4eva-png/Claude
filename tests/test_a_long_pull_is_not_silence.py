"""A refresh that takes minutes says so while it takes them.

On 14 September the refresh job spent 8 minutes 49 seconds adopting
wiki-events and wrote nothing at all in that time: the heartbeat was written
between sources, never during one.  The health window calls three minutes of
quiet a frozen program, so it called a working one frozen, with a note telling
him to go and end the process by hand.

Two halves, tested apart: the job writes while it works and says which source
and which step it is on, and the window reads that and shows the working row.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
import time
import unittest
from pathlib import Path
from typing import Any

from compass import health
from compass.pipeline import FETCHING, PUTTING_IN_USE, VERIFYING
from compass.processes import Running
from compass.refresh import RefreshJob

from tests.compass_support import make_settings, temp_root


class SlowStore:
    """A store whose one source takes a while, and says what it is doing."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.on_step: Any = None
        self.manifest = type("M", (), {"game_update": {}, "sources": {}})()

    def note_game_build(self, build: Any) -> bool:
        return False

    def behind_the_update(self) -> list[str]:
        return []

    def what_is_due(self) -> list[tuple[str, str]]:
        return [("wiki-events", "due")]

    def refresh(self, name: str) -> Any:
        for step in (FETCHING, VERIFYING, PUTTING_IN_USE):
            if self.on_step is not None:
                self.on_step(name, step)
            time.sleep(self.seconds / 3.0)
        return type("O", (), {"action": "adopted", "message": "", "problem": False,
                              "cause": None, "seconds": self.seconds, "counts": {},
                              "changes": []})()


class TheJobKeepsBeatingWhileItPullsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.health = Path(self.settings.storage.state_directory) / "refresh" / "health.json"

    def a_job(self, seconds: float) -> RefreshJob:
        store = SlowStore(seconds)
        job = RefreshJob(self.settings, store_provider=lambda: store,
                         build_provider=lambda: 205780, logger=_Quiet())
        job.HEARTBEAT_SECONDS = 0.05
        return job

    def written(self) -> dict[str, Any]:
        return json.loads(self.health.read_text(encoding="utf-8"))

    def test_the_file_moves_while_one_source_is_being_pulled(self) -> None:
        """The whole fault: between sources it beat, during one it did not."""
        job = self.a_job(1.2)
        seen: list[str] = []
        stop = threading.Event()

        def watch() -> None:
            while not stop.wait(0.05):
                try:
                    said = self.written()
                except (OSError, ValueError):
                    continue
                if said.get("source") == "wiki-events":
                    seen.append(str(said.get("written_at")))

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        job.check()
        stop.set()
        watcher.join(timeout=2.0)
        self.assertGreater(len(set(seen)), 1,
                           "the health file did not move while the source was being pulled")

    def test_it_says_which_source_and_which_step(self) -> None:
        job = self.a_job(0.0)
        said: list[str] = []
        job.working_on = "wiki-events"
        job.working_since = job.clock.now().isoformat()
        for step in (FETCHING, VERIFYING, PUTTING_IN_USE):
            job.say_step("wiki-events", step)
            said.append(str(self.written()["doing"]))
        self.assertEqual(["refreshing wiki-events: fetching",
                          "refreshing wiki-events: verifying",
                          "refreshing wiki-events: putting it in use"], said)

    def test_after_three_minutes_it_says_three_minutes(self) -> None:
        """"refreshing wiki-events: verifying, 3 min", which is the sentence the
        window is built from."""
        job = self.a_job(0.0)
        job.working_on = "wiki-events"
        job.step = VERIFYING
        job.working_since = (job.clock.now() - _dt.timedelta(minutes=3)).isoformat()
        self.assertEqual("refreshing wiki-events: verifying, 3 min",
                         job.health_payload()["doing"])

    def test_a_step_from_a_source_it_is_not_on_is_ignored(self) -> None:
        """A store finishing one source while the job has moved to the next
        would otherwise put the wrong name on the screen."""
        job = self.a_job(0.0)
        job.working_on = "wiki-spots"
        job.say_step("wiki-events", VERIFYING)
        self.assertEqual("", job.step)

    def test_with_nothing_being_pulled_it_says_what_it_used_to_say(self) -> None:
        job = self.a_job(0.0)
        job.doing = "waiting for the next hour"
        self.assertEqual("waiting for the next hour", job.health_payload()["doing"])


class TheWindowShowsWorkingNotFrozenTests(unittest.TestCase):
    """The owner's truth: a job mid-adoption for two minutes is working."""

    NOW = _dt.datetime(2026, 9, 15, 2, 49, tzinfo=_dt.timezone.utc)

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        (self.state / "refresh").mkdir(parents=True, exist_ok=True)

    def write(self, **over: Any) -> None:
        body = {"written_at": (self.NOW - _dt.timedelta(seconds=20)).isoformat(),
                "alive": True, "doing": "refreshing wiki-events: verifying, 2 min",
                "source": "wiki-events", "step": "verifying",
                "source_since": (self.NOW - _dt.timedelta(minutes=2)).isoformat(),
                "progress": None, "passes": 3, "adoptions": 1, "game_build": 205780,
                "game_update": None, "next_due": None, "backoff_until": None,
                "last_adoption": None, "behind_the_update": []}
        body.update(over)
        (self.state / "refresh" / "health.json").write_text(json.dumps(body), encoding="utf-8")
        (self.state / "refresh" / "refresh.pid").write_text("Dedicated-PC pid=3 run\n",
                                                            encoding="utf-8")

    def row(self) -> dict[str, Any]:
        from unittest import mock

        with mock.patch.object(health, "look_at", lambda pid: Running(3, None, 32.0)):
            return health._refresh_row(self.settings, self.NOW).to_dict()

    def test_two_minutes_into_an_adoption_reads_as_working(self) -> None:
        self.write()
        row = self.row()
        self.assertEqual("working", row["chip"])
        self.assertNotEqual(health.FROZEN, row["chip"])
        self.assertEqual("Working on wiki events, verifying, 2 min", row["saying"])
        self.assertFalse(row["problem"], "a working program is not a fault")

    def test_the_old_way_round_is_what_it_would_have_said(self) -> None:
        """Without the heartbeat the file stands still, and three minutes of a
        standing file is what the window calls frozen."""
        self.write(written_at=(self.NOW - _dt.timedelta(minutes=9)).isoformat())
        row = self.row()
        self.assertEqual(health.FROZEN, row["chip"])

    def test_it_still_says_how_far_through_when_the_source_counts_parts(self) -> None:
        self.write(step="fetching", progress="3 of 5 chunks")
        self.assertEqual("Working on wiki events, fetching, 3 of 5 parts, 2 min",
                         self.row()["saying"])

    def test_a_source_just_begun_says_no_minutes_rather_than_nought(self) -> None:
        self.write(source_since=self.NOW.isoformat())
        self.assertEqual("Working on wiki events, verifying", self.row()["saying"])


class _Quiet:
    def info(self, *args, **kw) -> None:
        return

    warning = error = debug = info


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
