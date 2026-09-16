"""(C12.3) Half files are never taken as whole.

Audit B cut files on a scratch copy on 16 September, and each was read as the
whole of itself: projects.json read as "No projects yet" with a whole copy beside
it, and the next save wiped five projects; a cut schedule ran every job at once;
a cut prices snapshot made 10,495 items "not on the trading post" and was marked
folded without a point folded; a cut series line swallowed the next one; a fold
killed before folded.json was saved added 14:40:51 twice; a cut manifest stopped
every refresh pass; a refresh job killed between its renames left api-minis with
no file; a broken legendary row passed its contract; a resumed sweep wrote 200
items twice.  Each of those, here.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import os
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from compass.archive import incomplete_words, is_whole, newest_whole, read_snapshot
from compass.command import Mine
from compass.conditions import WatchList
from compass.graph.loaders import MarketData
from compass.projects.model import Project, ProjectStore
from compass.screens import projects as projects_screen
from compass.series import SeriesStore
from compass.wholefile import UNREADABLE, RefusedOverABrokenFile

from tests.compass_support import make_settings, temp_root
from tests.test_market import MarketBase
from tests.test_series import T0, write_prices

FIVE = ("Aurora", "Bolt", "Vision", "Conflux", "Coalescence")


class Heard:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, message: str, *args: Any, **kw: Any) -> None:
        self.lines.append(message % args if args else message)

    debug = warning = error = critical = info


def cut(path: Path, keep: float = 0.5) -> None:
    """Cut a file part-way, the way the audit did: its first half, and no more."""
    data = path.read_bytes()
    path.write_bytes(data[: int(len(data) * keep)])


class ProjectsFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = temp_root() / "state"
        UNREADABLE.clear()
        store = ProjectStore([Project(name=name) for name in FIVE])
        store.save(self.state)
        self.path = ProjectStore.path(self.state)

    def test_a_cut_file_with_its_whole_temporary_copy_beside_it_reads_the_copy(self) -> None:
        """The audit's case: projects.json cut 2,117 -> 1,058 bytes, the whole copy in a .tmp."""
        whole = self.path.read_bytes()
        self.path.with_name("projects.json.tmp").write_bytes(whole)
        self.path.with_name("projects.json.last-good").unlink()
        cut(self.path)
        store = ProjectStore.load(self.state)
        self.assertEqual(list(FIVE), [p.name for p in store.projects])
        self.assertTrue(store.unreadable.startswith("your projects file is unreadable since "), store.unreadable)
        self.assertIn("; the copy from ", store.unreadable)
        self.assertIn(store.unreadable, UNREADABLE.words())

    def test_the_tab_never_says_no_projects_yet_over_a_broken_file(self) -> None:
        for leftover in self.path.parent.glob("projects.json.*"):
            leftover.unlink()
        cut(self.path)
        store = ProjectStore.load(self.state)
        self.assertEqual([], store.projects)
        view = projects_screen.build(store, {}, None)
        self.assertNotIn("No projects yet", view.empty)
        self.assertTrue(view.empty.startswith("Your projects file is unreadable since "), view.empty)
        self.assertIn("no whole copy of it was found", view.empty)

    def test_adding_a_project_on_the_cut_file_keeps_the_five(self) -> None:
        cut(self.path)                        # the last good copy beside it is whole
        store = ProjectStore.load(self.state)
        store.add(Project(name="Glob of Ectoplasm"))
        store.save(self.state)
        again = ProjectStore.load(self.state)
        self.assertEqual(list(FIVE) + ["Glob of Ectoplasm"], [p.name for p in again.projects])
        self.assertEqual("", again.unreadable)
        aside = list(self.path.parent.glob("projects.json.broken-*"))
        self.assertEqual(1, len(aside), "the broken file is moved aside, not written over")

    def test_with_no_whole_copy_anywhere_nothing_is_saved_over_it(self) -> None:
        for leftover in self.path.parent.glob("projects.json.*"):
            leftover.unlink()
        cut(self.path)
        before = self.path.read_bytes()
        store = ProjectStore.load(self.state)
        store.add(Project(name="Glob of Ectoplasm"))
        with self.assertRaises(RefusedOverABrokenFile):
            store.save(self.state)
        self.assertEqual(before, self.path.read_bytes())


class TheOtherListsTests(unittest.TestCase):
    def test_his_watch_list_and_his_own_list_read_their_copies(self) -> None:
        state = temp_root() / "state"
        mine = Mine(path=Mine.file(state))
        mine.pin("Tequatl")
        mine.save()
        watching = WatchList(state)
        watching.watches = []
        watching.save()
        cut(Mine.file(state))
        cut(watching.path, keep=0.3)
        self.assertEqual(1, len(Mine.load(state).pins))
        self.assertIn("your own list is unreadable since", Mine.load(state).unreadable)
        self.assertIn("your watch list is unreadable since", WatchList(state).unreadable)


class ScheduleTests(MarketBase):
    def test_a_cut_schedule_never_runs_every_job_at_once(self) -> None:
        recorder = self.recorder()
        recorder.run_once()
        schedule = recorder.state_dir / "market-schedule.json"
        for copy in recorder.state_dir.glob("market-schedule.json.*"):
            copy.unlink()
        cut(schedule)
        again = self.recorder()
        heard = Heard()
        again.log = heard
        self.assertEqual([], [j.name for j in again.due_jobs()], "rebuilt from the health file's times")

    def test_with_neither_copy_nor_health_each_job_waits_its_own_interval(self) -> None:
        recorder = self.recorder()
        recorder.run_once()
        for leftover in recorder.state_dir.glob("market-*"):
            leftover.unlink()
        schedule = recorder.state_dir / "market-schedule.json"
        schedule.write_text('{"prices": {"next_du', encoding="utf-8")
        again = self.recorder()
        self.assertEqual([], [j.name for j in again.due_jobs()])
        self.clock.advance(seconds=5 * 60 + 1)
        self.assertIn("prices", [j.name for j in again.due_jobs()])


class HalfSnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.archive = self.root / "archive" / "market"

    def test_a_cut_prices_snapshot_is_passed_over_for_the_newest_whole_one(self) -> None:
        rows = {i: (100 + i, 5, 120 + i, 5) for i in range(1, 3000)}
        older = write_prices(self.archive, T0, rows, run="a")
        newest = write_prices(self.archive, T0 + _dt.timedelta(minutes=5), rows, run="b")
        cut(newest, keep=0.6)
        self.assertFalse(is_whole(newest))
        self.assertTrue(is_whole(older))
        used, skipped = newest_whole(self.archive / "prices")
        self.assertEqual(older, used)
        data = MarketData.load(self.root / "archive")
        self.assertEqual(len(rows), len(data.prices), "every item, from the whole snapshot")
        self.assertEqual(older, data.prices_file)
        at = lambda t: t.astimezone().strftime("%H:%M")   # noqa: E731
        self.assertEqual(f"the {at(T0 + _dt.timedelta(minutes=5))} snapshot is incomplete; using {at(T0)}",
                         data.incomplete)

    def test_the_fold_does_not_mark_a_cut_snapshot_folded(self) -> None:
        rows = {i: (100 + i, 5, 120 + i, 5) for i in range(1, 3000)}
        write_prices(self.archive, T0, rows, run="a")
        newest = write_prices(self.archive, T0 + _dt.timedelta(minutes=5), rows, run="b")
        cut(newest, keep=0.6)
        heard = Heard()
        store = SeriesStore(self.root / "series", log=heard)
        folded = store.fold(self.archive / "prices")
        self.assertEqual(1, len(folded))
        self.assertNotIn(newest.name, store.folded())
        self.assertTrue(any("is incomplete (no trailer); it is not folded" in line for line in heard.lines))
        self.assertEqual([], store.fold(self.archive / "prices"))
        self.assertEqual(1, sum(1 for line in heard.lines if "is incomplete" in line), "said once")


class SeriesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.archive = self.root / "archive" / "market"
        self.series = self.root / "state" / "market" / "series"

    def test_a_cut_bucket_line_is_taken_off_and_folded_again_from_its_snapshot(self) -> None:
        """The audit's 13:53 / 13:55 case: nothing is lost and nothing is swallowed."""
        first = T0
        second = T0 + _dt.timedelta(minutes=5)
        third = T0 + _dt.timedelta(minutes=10)
        write_prices(self.archive, first, {64: (100, 5, 120, 5)}, run="a")
        write_prices(self.archive, second, {64: (101, 5, 121, 5)}, run="b")
        store = SeriesStore(self.series, log=Heard())
        store.fold(self.archive / "prices")
        bucket = self.series / "2026-09-10" / "0.jsonl"
        data = bucket.read_bytes()
        bucket.write_bytes(data[: len(data) - 12])            # the second line cut part-way
        write_prices(self.archive, third, {64: (102, 5, 122, 5)}, run="c")
        heard = Heard()
        again = SeriesStore(self.series, log=heard)
        again.fold(self.archive / "prices")
        points = again.read(64)
        self.assertEqual([first, second, third], [p.at for p in points])
        self.assertEqual([100, 101, 102], [p.buy for p in points])
        self.assertTrue(any("a cut line at the end of" in line for line in heard.lines), heard.lines)
        self.assertTrue(any("folded again into" in line for line in heard.lines), heard.lines)
        for line in bucket.read_text(encoding="utf-8").splitlines():
            json.loads(line)

    def test_a_fold_killed_before_folded_json_is_saved_adds_the_snapshot_once(self) -> None:
        """14:40:51 twice, on 16 September; once now."""
        write_prices(self.archive, T0, {1: (100, 5, 120, 5)}, run="a")
        store = SeriesStore(self.series)
        with mock.patch.object(SeriesStore, "_save_folded", side_effect=SystemExit("killed")):
            with self.assertRaises(SystemExit):
                store.fold(self.archive / "prices")
        again = SeriesStore(self.series)
        again.fold(self.archive / "prices")
        self.assertEqual([T0], [p.at for p in again.read(1)])
        self.assertEqual(1, len((self.series / "2026-09-10" / "1.jsonl").read_text(encoding="utf-8").splitlines()))

    def test_a_fold_killed_after_writing_several_snapshots_adds_none_of_them_twice(self) -> None:
        """Found on scratch copies of his own snapshots: three written, folded.json never saved."""
        stamps = [T0 + _dt.timedelta(minutes=5 * n) for n in range(3)]
        for n, at in enumerate(stamps):
            write_prices(self.archive, at, {1: (100 + n, 5, 120 + n, 5)}, run="abc"[n])
        with mock.patch.object(SeriesStore, "_save_folded", side_effect=SystemExit("killed")):
            with self.assertRaises(SystemExit):
                SeriesStore(self.series).fold(self.archive / "prices")
        again = SeriesStore(self.series)
        again.fold(self.archive / "prices")
        self.assertEqual(stamps, [p.at for p in again.read(1)])
        self.assertEqual(3, len((self.series / "2026-09-10" / "1.jsonl").read_text(encoding="utf-8").splitlines()))

    def test_a_cut_folded_list_is_not_an_empty_one(self) -> None:
        write_prices(self.archive, T0, {1: (100, 5, 120, 5)}, run="a")
        write_prices(self.archive, T0 + _dt.timedelta(minutes=5), {1: (101, 5, 121, 5)}, run="b")
        store = SeriesStore(self.series)
        store.fold(self.archive / "prices")
        folded = self.series / "folded.json"
        (self.series / "folded.json.last-good").unlink()
        cut(folded)
        again = SeriesStore(self.series)
        self.assertEqual([], again.fold(self.archive / "prices"), "nothing is folded twice")
        self.assertEqual(2, len(again.read(1)))


class ResumedSweepTests(MarketBase):
    def test_a_chunk_fetched_again_after_a_kill_is_written_once(self) -> None:
        """His 115554-eb475a31: 28,193 rows for 27,993 ids.  Rows now equal the trailer."""
        recorder = self.recorder()
        real_save = recorder.progress.save
        saves = {"n": 0}

        def killed_on_the_second_chunk(state):  # type: ignore[no-untyped-def]
            saves["n"] += 1
            if saves["n"] == 2:
                raise SystemExit("killed between writing the chunk and saving that it was written")
            return real_save(state)

        recorder.progress.save = killed_on_the_second_chunk            # type: ignore[method-assign]
        with self.assertRaises(SystemExit):
            recorder.run_job(recorder.jobs["prices"])
        again = self.recorder()
        heard = Heard()
        again.log = heard
        run = again.run_job(again.jobs["prices"])
        self.assertTrue(run.ok and run.resumed, run.error)
        header, rows, trailer = read_snapshot(Path(run.output))
        ids = [r["id"] for r in rows]
        self.assertEqual(len(set(ids)), len(ids), "no item twice")
        self.assertEqual(len(rows), trailer["records"])
        self.assertEqual(450, len(rows))
        self.assertTrue(any(line.startswith("sweep resumed") for line in heard.lines), heard.lines)

    def test_a_sweep_that_stops_names_the_ids_it_owes(self) -> None:
        from gw2api.errors import RateLimitedError

        recorder = self.recorder()
        real = recorder.client.get_ids
        calls = {"n": 0}

        def stops_on_the_second_chunk(*a, **kw):  # type: ignore[no-untyped-def]
            calls["n"] += 1
            if calls["n"] == 2:
                raise RateLimitedError("the API asked for less")
            return real(*a, **kw)

        with mock.patch.object(recorder.client, "get_ids", side_effect=stops_on_the_second_chunk):
            run = recorder.run_job(recorder.jobs["prices"])
        self.assertTrue(run.interrupted)
        owed = recorder.health_payload()["owes"]["prices"]
        self.assertEqual(250, owed["ids"])
        self.assertTrue(owed["words"].startswith("prices owes 250 ids since "), owed)
        self.assertTrue(self.client.gaps.is_gap("commerce/prices", 450))
        self.transport.reset()
        run = recorder.run_job(recorder.jobs["prices"])
        self.assertTrue(run.ok, run.error)
        self.assertNotIn("prices", recorder.health_payload()["owes"])


class TheRefreshJobPutsBackAFileTests(unittest.TestCase):
    def test_a_dataset_left_with_only_its_previous_copy_is_restored_at_start(self) -> None:
        from compass.refresh import RefreshJob

        root = temp_root()
        settings = make_settings(root)
        folder = Path(settings.reference.directory) / "api-minis"
        folder.mkdir(parents=True)
        (folder / "minis.jsonl.previous").write_text('{"_compass": {}}\n', encoding="utf-8")
        heard = Heard()
        job = RefreshJob(settings, logger=heard)
        job.remove_leftovers()
        self.assertTrue((folder / "minis.jsonl").is_file())
        self.assertFalse((folder / "minis.jsonl.previous").exists())
        self.assertTrue(job.restored[0].startswith("api-minis restored from its previous copy at "), job.restored)
        self.assertEqual(job.restored, job.health_payload()["restored"])


class TheLegendaryListTests(unittest.TestCase):
    def setUp(self) -> None:
        from compass.manifest import Manifest, SourceEntry
        from compass.sources.legendaries import LegendariesSource

        self.root = temp_root()
        self.reference = self.root / "reference"
        folder = self.reference / "legendaries"
        folder.mkdir(parents=True)
        self.path = folder / "legendaries.jsonl"
        lines = [json.dumps({"_compass": {"requested": 4}})]
        lines += [json.dumps({"id": 30000 + n, "name": f"Legendary {n}", "type": "weapon"}) for n in range(30)]
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.path.with_name("legendaries.jsonl.last-good").write_bytes(self.path.read_bytes())
        manifest = Manifest(self.reference / "manifest.json")
        manifest.set(SourceEntry(name="legendaries", status="current", file="legendaries/legendaries.jsonl",
                                 content_hash=LegendariesSource().content_hash(self.path)))
        manifest.save()

    def test_a_broken_row_is_named_by_its_real_line_and_the_last_good_copy_is_used(self) -> None:
        from compass.sources.legendaries import load_legendaries, read_legendaries

        lines = self.path.read_text(encoding="utf-8").splitlines()
        lines[19] = lines[19][:-1]                      # line 20 loses its closing brace
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        rows, problem = read_legendaries(self.reference)
        self.assertEqual(30, len(rows))
        self.assertTrue(problem.startswith("line 20 of legendaries.jsonl does not read"), problem)
        self.assertIn("the last good copy from", problem)
        self.assertEqual(30, len(load_legendaries(self.reference)))

    def test_a_file_that_is_not_the_adopted_copy_is_said(self) -> None:
        from compass.sources.legendaries import read_legendaries

        lines = self.path.read_text(encoding="utf-8").splitlines()
        lines = lines[:-1]
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.path.with_name("legendaries.jsonl.last-good").unlink()
        rows, problem = read_legendaries(self.reference)
        self.assertEqual("legendaries.jsonl is not the copy the manifest adopted; no last good copy of it was found",
                         problem)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
