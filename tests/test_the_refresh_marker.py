"""(1) The refresh job's marker lives beside the reference data.

"Is somebody already refreshing this data" was asked of the *state* directory,
and the folder being refreshed is the *reference* directory.  Those are two
different things, and on 15 September at 12:32:45 they came apart: a window
served with a scratch state directory and the owner's real reference found no
job in its own state, decided nobody was looking after the data, and caught up
into his live reference itself - 34 datasets by 12:49 - while the real job, pid
14704, was alive the whole time and doing the same work.

The data came out right.  The mechanism raced the job that owns the folder.

So the job now leaves a mark in the folder it owns, and whoever is about to
touch that folder reads the mark first.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.refresh import MARKER_FILENAME, looks_alive, read_marker

from tests.compass_support import FakeClock, make_settings, temp_root


class Quiet:
    def info(self, *a, **k) -> None: pass
    def debug(self, *a, **k) -> None: pass
    def warning(self, *a, **k) -> None: pass
    def error(self, *a, **k) -> None: pass


def a_job(settings, clock):                      # type: ignore[no-untyped-def]
    from compass.refresh import RefreshJob

    return RefreshJob(settings, clock=clock, logger=Quiet(),
                      store_provider=lambda: _NoSources(), build_provider=lambda: None)


class _NoSources:
    """A reference store with nothing in it: this is about the mark, not a pass."""

    game_build = None

    def note_game_build(self, build):            # noqa: ARG002
        return False

    def behind_the_update(self):
        return []

    def due(self, *a, **k):                      # noqa: ARG002
        return []

    def sources(self):
        return {}


class TheMarkTheJobLeavesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.clock = FakeClock(_dt.datetime(2026, 9, 15, 16, 32, tzinfo=_dt.timezone.utc))
        self.job = a_job(self.settings, self.clock)
        self.marker = Path(self.settings.reference.directory) / MARKER_FILENAME

    def test_it_is_written_in_the_folder_the_job_refreshes(self) -> None:
        self.job.write_health()
        self.assertTrue(self.marker.is_file(), f"nothing at {self.marker}")
        self.assertEqual(Path(self.settings.reference.directory), self.marker.parent,
                         "beside the data, not in the state folder")

    def test_it_says_who_is_working_and_when_it_last_said_so(self) -> None:
        import os

        from compass.processes import machine_name

        self.job.write_health()
        said = json.loads(self.marker.read_text(encoding="utf-8"))
        self.assertEqual(machine_name(), said["machine"])
        self.assertEqual(os.getpid(), said["pid"])
        self.assertEqual(self.clock.now().isoformat(), said["written_at"])
        self.assertTrue(said["doing"], "and what it is doing")
        self.assertIn("reads this first", said["what"], "and says what it is for, in the file")

    def test_it_moves_with_every_heartbeat(self) -> None:
        self.job.write_health()
        first = json.loads(self.marker.read_text(encoding="utf-8"))["written_at"]
        self.clock.advance(seconds=60)
        self.job.write_health()
        self.assertNotEqual(first, json.loads(self.marker.read_text(encoding="utf-8"))["written_at"])

    def test_a_clean_stop_takes_it_away(self) -> None:
        self.job.write_health()
        self.job.remove_marker()
        self.assertFalse(self.marker.exists())
        self.assertIsNone(read_marker(self.settings))

    def test_removing_one_that_is_not_there_is_not_a_fault(self) -> None:
        self.job.remove_marker()                 # nothing written yet
        self.job.remove_marker()

    def test_a_reference_folder_that_cannot_be_written_is_not_a_fault(self) -> None:
        """The mark is a courtesy; it must never be the thing that ends a pass."""
        from unittest import mock

        with mock.patch("compass.refresh.write_json_atomically",
                        side_effect=OSError("the folder is read only")):
            self.job.write_marker()              # says so in the debug log and carries on


class WhoIsLookingAfterThisFolderTests(unittest.TestCase):
    """The window's question, asked of the folder rather than of its own state."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.now = _dt.datetime(2026, 9, 15, 16, 32, 45, tzinfo=_dt.timezone.utc)
        self.clock = FakeClock(self.now)
        # His: the real state directory and the real reference directory.
        self.his = make_settings(self.root)
        # A window served by a coding session: a scratch state of its own, and
        # his reference directory, exactly as on 15 September.
        self.window = make_settings(self.root / "scratch",
                                    directory=str(Path(self.his.reference.directory)))
        self.job = a_job(self.his, self.clock)

    def test_the_window_saw_no_job_at_all_before_this(self) -> None:
        self.job.write_health()
        self.assertIsNotNone(read_marker(self.window),
                             "the mark is in his reference folder, which the window is pointed at")
        from compass.refresh import read_health

        self.assertIsNone(read_health(self.window),
                          "and its own state folder knows nothing, which is how this happened")

    def test_and_now_it_sees_him(self) -> None:
        self.job.write_health()
        self.assertTrue(looks_alive(self.window, self.now))

    def test_a_marker_older_than_five_minutes_counts_as_no_job(self) -> None:
        """The block's own truth.  A job that was killed leaves its mark behind."""
        self.job.write_health()
        self.assertTrue(looks_alive(self.window, self.now + _dt.timedelta(minutes=4)))
        self.assertFalse(looks_alive(self.window, self.now + _dt.timedelta(minutes=6)))

    def test_a_marker_nobody_can_read_counts_as_no_job(self) -> None:
        (Path(self.his.reference.directory)).mkdir(parents=True, exist_ok=True)
        (Path(self.his.reference.directory) / MARKER_FILENAME).write_text("{", encoding="utf-8")
        self.assertIsNone(read_marker(self.window))
        self.assertFalse(looks_alive(self.window, self.now))

    def test_with_no_marker_the_old_rule_still_answers(self) -> None:
        self.job.write_health()
        (Path(self.his.reference.directory) / MARKER_FILENAME).unlink()
        self.assertTrue(looks_alive(self.his, self.now), "his own state directory still says so")
        self.assertFalse(looks_alive(self.window, self.now), "and the window's still knows nothing")


class AHealthFileSpeaksForOneComputerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.now = _dt.datetime(2026, 9, 15, 16, 32, tzinfo=_dt.timezone.utc)
        self.clock = FakeClock(self.now)
        self.job = a_job(self.settings, self.clock)
        self.job.write_health()
        self.job.remove_marker()                 # the health file alone, as before
        self.health = Path(self.settings.storage.state_directory) / "refresh" / "health.json"

    def written(self) -> dict:
        return json.loads(self.health.read_text(encoding="utf-8"))

    def test_the_job_says_which_computer_wrote_it(self) -> None:
        from compass.processes import machine_name

        self.assertEqual(machine_name(), self.written()["machine"])

    def test_one_from_another_computer_is_not_a_job_here(self) -> None:
        """A state folder can be a copy - the scratch stores are copies of his."""
        said = self.written()
        said["machine"] = "CHINO-DESKTOP"
        self.health.write_text(json.dumps(said), encoding="utf-8")
        self.assertFalse(looks_alive(self.settings, self.now))

    def test_one_from_an_older_job_that_named_no_computer_is_read_as_it_was(self) -> None:
        """Being strict about a missing name would send a window off refreshing,
        which is the direction this whole section exists to stop."""
        said = self.written()
        said.pop("machine")
        self.health.write_text(json.dumps(said), encoding="utf-8")
        self.assertTrue(looks_alive(self.settings, self.now))


class TheWindowLeavesItAloneTests(unittest.TestCase):
    """What the served window does with the answer."""

    def test_the_catch_up_asks_before_it_starts(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        at = said.index("def check_the_game_build")
        body = said[at:said.index(chr(10) + "    def ", at + 10)]
        self.assertIn("looks_alive(self.settings)", body)
        self.assertIn("the refresh job is on it", body)
        self.assertLess(body.index("looks_alive(self.settings)"),
                        body.index("compass-catch-up"),
                        "it is asked before the thread is started, not after")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
