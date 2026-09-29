"""§12 operational basics: resumable sweeps, a visible health signal, and
nothing deleted without being asked twice."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path

from dataclasses import replace

from gw2api.settings import Settings, StorageSettings, SweepSettings
from gw2api.storage import StateStore, delete_files, retention_candidates
from gw2api.sweep import SweepRunner
from gw2api.testing import Stub
from tests.compass_support import settings_inside
from tests.support import make_client, price_body


def settings_in(directory: Path, **sweep: object) -> Settings:
    # Every folder inside this test's own, the mirror and Black Box's archive included:
    # the defaults are the owner's own, and settings that name them are refused here.
    base = settings_inside(directory)
    return replace(
        base,
        features=("account_sync",),
        storage=StorageSettings(
            directory=str(directory / "data"),
            gap_database=str(directory / "data" / "gaps.sqlite"),
            state_directory=str(directory / "state"),
            retention_days=sweep.pop("retention_days", None),  # type: ignore[arg-type]
            allow_delete=bool(sweep.pop("allow_delete", False)),
            nas_directory=base.storage.nas_directory,
            published_directory=base.storage.published_directory,
            keeper_directory=base.storage.keeper_directory,
        ),
        sweep=SweepSettings(**sweep),  # type: ignore[arg-type]
    )


class ResumeTests(unittest.TestCase):
    """A sweep interrupted halfway must continue, not restart."""

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.client, self.transport, self.clock = make_client()
        self.settings = settings_in(
            self.dir, ids_per_request=2, watchlist=(1, 2, 3, 4, 5, 6), interval_minutes=1
        )
        self.transport.handle(
            "commerce/prices", lambda call: Stub(status=200, body=price_body(call.ids))
        )
        self.runner = SweepRunner(self.client, self.settings, clock=self.clock)

    def test_an_interrupted_sweep_resumes_where_it_stopped(self) -> None:
        stop = threading.Event()
        # Stop the sweep once the first chunk has been fetched.
        original = self.client.get_ids

        def stop_after_first(*args, **kwargs):
            result = original(*args, **kwargs)
            stop.set()
            return result

        self.client.get_ids = stop_after_first  # type: ignore[method-assign]
        first = self.runner.run_once("commerce/prices", stop=stop)

        self.assertTrue(first.interrupted)
        self.assertFalse(first.complete)
        self.assertEqual(1, first.chunks_done)
        self.assertEqual(2, first.records)

        # Resume: the remaining chunks run, the finished one is not refetched.
        self.client.get_ids = original  # type: ignore[method-assign]
        calls_before = len(self.transport.calls_to("commerce/prices"))
        second = self.runner.run_once("commerce/prices")

        self.assertTrue(second.resumed, "it continued rather than starting over")
        self.assertTrue(second.complete)
        self.assertEqual(3, second.chunks_done)
        self.assertEqual(6, second.records)
        self.assertEqual(
            2, len(self.transport.calls_to("commerce/prices")) - calls_before,
            "only the two unfinished chunks were fetched again",
        )

    def test_resuming_appends_to_the_same_file_without_duplicating_rows(self) -> None:
        stop = threading.Event()
        original = self.client.get_ids
        self.client.get_ids = lambda *a, **k: (stop.set(), original(*a, **k))[1]  # type: ignore[method-assign]
        first = self.runner.run_once("commerce/prices", stop=stop)
        self.client.get_ids = original  # type: ignore[method-assign]
        second = self.runner.run_once("commerce/prices")

        self.assertEqual(first.output_file, second.output_file)
        rows = [json.loads(l) for l in Path(second.output_file).read_text().splitlines()]
        self.assertEqual(6, len(rows))
        self.assertEqual(6, len({r["id"] for r in rows}), "no id was collected twice")
        self.assertEqual(
            1, len({r["request_id"] for r in rows}),
            "a resumed sweep is still one sweep, so the request id carries across",
        )

    def test_a_changed_watchlist_starts_a_fresh_sweep_rather_than_resuming(self) -> None:
        stop = threading.Event()
        original = self.client.get_ids
        self.client.get_ids = lambda *a, **k: (stop.set(), original(*a, **k))[1]  # type: ignore[method-assign]
        self.runner.run_once("commerce/prices", stop=stop)
        self.client.get_ids = original  # type: ignore[method-assign]

        changed = SweepRunner(
            self.client,
            settings_in(self.dir, ids_per_request=2, watchlist=(7, 8, 9, 10)),
            clock=self.clock,
        )
        report = changed.run_once("commerce/prices")
        self.assertFalse(report.resumed, "different work must not inherit old progress")
        self.assertTrue(report.complete)

    def test_resuming_can_be_switched_off(self) -> None:
        stop = threading.Event()
        original = self.client.get_ids
        self.client.get_ids = lambda *a, **k: (stop.set(), original(*a, **k))[1]  # type: ignore[method-assign]
        self.runner.run_once("commerce/prices", stop=stop)
        self.client.get_ids = original  # type: ignore[method-assign]

        no_resume = SweepRunner(
            self.client,
            settings_in(self.dir, ids_per_request=2, watchlist=(1, 2, 3, 4, 5, 6),
                        resume_interrupted=False),
            clock=self.clock,
        )
        report = no_resume.run_once("commerce/prices")
        self.assertFalse(report.resumed)
        self.assertEqual(3, report.chunks_done)

    def test_progress_is_saved_after_every_chunk_not_at_the_end(self) -> None:
        self.runner.run_once("commerce/prices")
        state = StateStore(self.settings.storage.state_directory).load("commerce/prices")
        self.assertIsNotNone(state)
        self.assertEqual([0, 1, 2], sorted(state.completed_chunks))
        self.assertTrue(state.complete)


class HealthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.client, self.transport, self.clock = make_client()
        self.settings = settings_in(self.dir, watchlist=(1, 2), ids_per_request=200)
        self.transport.handle(
            "commerce/prices", lambda call: Stub(status=200, body=price_body(call.ids))
        )
        self.runner = SweepRunner(self.client, self.settings, clock=self.clock)

    def test_a_cycle_writes_a_health_file_anyone_can_read(self) -> None:
        self.runner.run_cycle()
        health = json.loads((self.dir / "state" / "health.json").read_text())
        self.assertTrue(health["alive"])
        self.assertEqual(1, health["cycles_completed"])
        self.assertEqual(170_000, health["game_build"])
        self.assertIn("commerce/prices", health["last_sweeps"])
        self.assertEqual(2, health["last_sweeps"]["commerce/prices"]["records_collected"])

    def test_the_heartbeat_says_it_is_alive_and_what_it_is_doing(self) -> None:
        self.runner.run_cycle()
        beat = self.runner.heartbeat()
        self.assertIn("alive=yes", beat)
        self.assertIn("cycles=1", beat)
        self.assertIn("open_gaps=0", beat)
        self.assertIn("budget=", beat)

    def test_a_sweep_reports_its_holes_rather_than_hiding_them(self) -> None:
        self.transport.replace("commerce/prices", [Stub(status=206, body=price_body([1]))])
        report = self.runner.run_once("commerce/prices")
        self.assertEqual(1, report.missing)
        self.assertIn("missing=1", report.summary())

    def test_run_forever_stops_when_asked(self) -> None:
        cycles = self.runner.run_forever(max_cycles=2)
        self.assertEqual(2, cycles)


class RetentionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        data = self.dir / "data" / "commerce-prices" / "2020-01-01"
        data.mkdir(parents=True)
        self.old_file = data / "old.jsonl"
        self.old_file.write_text('{"id": 1}\n')
        import os
        import time
        ancient = time.time() - 90 * 24 * 3600
        os.utime(self.old_file, (ancient, ancient))

    def test_nothing_is_old_when_no_retention_is_configured(self) -> None:
        report = retention_candidates(settings_in(self.dir))
        self.assertIsNone(report.older_than_days)
        self.assertEqual([], report.files)

    def test_old_files_are_listed_but_not_touched(self) -> None:
        report = retention_candidates(settings_in(self.dir, retention_days=30))
        self.assertEqual([self.old_file], report.files)
        self.assertTrue(self.old_file.exists(), "listing must never delete")

    def test_deleting_requires_the_config_switch(self) -> None:
        settings = settings_in(self.dir, retention_days=30)
        report = retention_candidates(settings)
        with self.assertRaises(PermissionError) as caught:
            delete_files(report, settings, confirmed=True)
        self.assertIn("storage.allow_delete", str(caught.exception))
        self.assertTrue(self.old_file.exists())

    def test_deleting_also_requires_confirmation_on_the_command_line(self) -> None:
        settings = settings_in(self.dir, retention_days=30, allow_delete=True)
        report = retention_candidates(settings)
        with self.assertRaises(PermissionError) as caught:
            delete_files(report, settings, confirmed=False)
        self.assertIn("--yes", str(caught.exception))
        self.assertTrue(self.old_file.exists())

    def test_with_both_locks_open_the_files_go(self) -> None:
        settings = settings_in(self.dir, retention_days=30, allow_delete=True)
        report = delete_files(retention_candidates(settings), settings, confirmed=True)
        self.assertEqual([self.old_file], report.deleted)
        self.assertFalse(self.old_file.exists())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
