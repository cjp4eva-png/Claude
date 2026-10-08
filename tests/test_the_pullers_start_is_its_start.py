"""The gw2.app puller's "started_at" is its start (block 52, section 7; question 389 of 7 Oct, the block-51 install
report's Finding 4).

The puller's health file said "started_at": 2026-09-10T20:40:18Z after every restart: the date lived in its saved
progress, written once - when it first ran - and kept.  The health page on DEDICATED-PC takes "Alive since" from the
process, so its row was right, but the file misled every other reader: a PC that only views takes a program's start
from its published file, and `compass gw2app` printed "started" from it.  Now the puller writes its own start when it
runs, as the refresh job does, and the old date is named for what it is: "first_run_at", the puller's first run ever.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
import unittest
from pathlib import Path
from unittest import mock

from gw2api.testing import FakeTransport, Stub

from compass.gw2app import PROGRESS_FILENAME, Gw2AppPuller, Progress
from compass.http import HttpClient

from tests.compass_support import make_settings, temp_root
from tests.test_gw2app import StopWhenItSettles

FIRST = "2026-09-10T20:40:18.861225+00:00"


class TheStartTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.transport = FakeTransport(default=Stub(body={"ok": True}))

    def a_puller(self, stop: threading.Event) -> tuple[Gw2AppPuller, StopWhenItSettles]:
        clock = StopWhenItSettles(stop)
        http = HttpClient(transport=self.transport, clock=clock, throttle_seconds=0.0, max_attempts=1)
        return Gw2AppPuller(self.settings, http=http, clock=clock, item_ids=lambda: ()), clock

    def write_old_progress(self) -> None:
        """A progress file as older code saved it: the first run under "started_at"."""
        folder = self.root / "state" / "gw2app"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / PROGRESS_FILENAME).write_text(json.dumps({"requests": 5, "passes": 102, "started_at": FIRST}),
                                                encoding="utf-8")

    def health(self, puller: Gw2AppPuller) -> dict:
        return json.loads((puller.state_dir / "health.json").read_text(encoding="utf-8"))

    def test_a_restart_writes_its_own_start_and_keeps_the_first_run_named(self) -> None:
        self.write_old_progress()
        stop = threading.Event()
        puller, clock = self.a_puller(stop)
        self.assertEqual(FIRST, puller.progress.first_run_at, "the old date, read under its own name")
        began = clock.now()
        puller.run(stop)
        said = self.health(puller)
        self.assertEqual(began.isoformat(), said["started_at"], "this process's start")
        self.assertNotEqual(FIRST, said["started_at"])
        self.assertEqual(FIRST, said["first_run_at"])

    def test_the_first_run_ever_is_both(self) -> None:
        stop = threading.Event()
        puller, clock = self.a_puller(stop)
        began = clock.now()
        puller.run(stop)
        said = self.health(puller)
        self.assertEqual((began.isoformat(), began.isoformat()), (said["started_at"], said["first_run_at"]))

    def test_a_second_start_moves_started_at_and_not_the_first_run(self) -> None:
        stop = threading.Event()
        puller, clock = self.a_puller(stop)
        puller.run(stop)
        first = self.health(puller)
        stop = threading.Event()
        again, clock = self.a_puller(stop)
        clock.advance(3600)
        later = clock.now()
        again.run(stop)
        second = self.health(again)
        self.assertEqual(later.isoformat(), second["started_at"])
        self.assertEqual(first["first_run_at"], second["first_run_at"])

    def test_switched_off_writes_its_start_too(self) -> None:
        stop = threading.Event()
        puller, clock = self.a_puller(stop)
        began = clock.now()
        stop.set()
        puller.wait_switched_off(stop)
        self.assertEqual(began.isoformat(), self.health(puller)["started_at"])

    def test_the_progress_file_saves_the_new_name(self) -> None:
        self.write_old_progress()
        puller, _ = self.a_puller(threading.Event())
        puller._save_progress()
        saved = json.loads((puller.state_dir / PROGRESS_FILENAME).read_text(encoding="utf-8"))
        self.assertEqual(FIRST, saved["first_run_at"])
        self.assertNotIn("started_at", saved)

    def test_progress_reads_either_name(self) -> None:
        self.assertEqual(FIRST, Progress.from_dict({"started_at": FIRST}).first_run_at)
        self.assertEqual(FIRST, Progress.from_dict({"first_run_at": FIRST, "started_at": "x"}).first_run_at)


class TheViewersAliveSinceTests(unittest.TestCase):
    def test_a_viewer_takes_the_start_from_the_published_file(self) -> None:
        """On a PC that only views, the row's start comes from the file - now the puller's own start."""
        from compass import health

        started = _dt.datetime(2026, 10, 7, 23, 40, 51, tzinfo=_dt.timezone.utc)
        now = started + _dt.timedelta(minutes=10)
        said = {"written_at": now.isoformat(), "started_at": started.isoformat(), "first_run_at": FIRST}
        settings = make_settings(temp_root())
        with mock.patch("compass.viewer.is_viewer", return_value=True):
            running = health._running(settings, Path("no-pid-file"), said, now)
        self.assertEqual(started, running.started_at)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
