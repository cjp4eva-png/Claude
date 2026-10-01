"""(Step 6, block 1, section 1) DEDICATED-PC publishes to the NAS.

A window on another PC needs the reference, the newest snapshots, the series, the
index, the position, the health files and the owner's own files.  The programs that
produce them keep a mirror on the NAS: changed files only, each whole, never in the
way of a sweep, and a NAS that does not answer is waited for and said.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import health, nas
from compass.publish import (ONLY_UNDER_ENV, PUBLISHED_FILENAME, Part, Publisher, PublishRefused,
                             PublishWorker, one, tree)
from compass.published_parts import WrittenPages, puller_parts, recorder_parts, refresh_parts

from tests.compass_support import make_settings, temp_root


class Heard:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, message: str, *args, **kw) -> None:  # noqa: ANN001
        self.lines.append(message % args if args else message)

    warning = error = debug = info


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class Base(unittest.TestCase):
    def setUp(self) -> None:
        nas.forget()
        self.root = temp_root()
        self.mirror = self.root / "published"
        self.local = self.root / "local"
        self.heard = Heard()

    def tearDown(self) -> None:
        nas.forget()

    def publisher(self, **kw) -> Publisher:  # noqa: ANN003
        return Publisher(self.mirror, self.root / "state", program="recorder", log=self.heard,
                         machine="DEDICATED-PC", **kw)


class ChangedFilesOnlyTests(Base):
    def test_a_file_lands_whole_once_and_again_only_when_it_changes(self) -> None:
        a = write(self.local / "a.json", '{"a": 1}')
        write(self.local / "b.json", '{"b": 2}')
        part = Part("things", lambda: tree(self.local, "state/things"))
        publisher = self.publisher()
        copied: list[str] = []
        real = publisher._copy
        publisher._copy = lambda source, rel: (copied.append(rel), real(source, rel))  # type: ignore[method-assign]
        publisher.publish(part)
        self.assertEqual(["state/things/a.json", "state/things/b.json"], copied)
        self.assertEqual('{"a": 1}', (self.mirror / "state/things/a.json").read_text(encoding="utf-8"))
        self.assertEqual([], [p.name for p in self.mirror.rglob("*.publishing")], "nothing is left part-way")
        copied.clear()
        publisher.publish(part)
        self.assertEqual([], copied, "nothing changed, nothing copied")
        time.sleep(0.01)
        a.write_text('{"a": 11}', encoding="utf-8")
        again = self.publisher()                         # a restart: the record is on disk
        again._copy = lambda source, rel: (copied.append(rel), real(source, rel))  # type: ignore[method-assign]
        again.publish(part)
        self.assertEqual(["state/things/a.json"], copied)
        self.assertEqual('{"a": 11}', (self.mirror / "state/things/a.json").read_text(encoding="utf-8"))

    def test_published_json_says_what_when_per_part_and_which_machine(self) -> None:
        write(self.local / "a.json", "{}")
        self.publisher().publish(Part("things", lambda: tree(self.local, "state/things")))
        said = json.loads((self.mirror / PUBLISHED_FILENAME).read_text(encoding="utf-8"))
        part = said["parts"]["things"]
        self.assertEqual(("DEDICATED-PC", "recorder", "done", 1), (part["machine"], part["program"], part["state"], part["files"]))
        self.assertTrue(part["published_at"])

    def test_the_manifest_goes_last(self) -> None:
        for name in ("manifest.json", "api-items/items.jsonl", "api-minis/minis.jsonl"):
            write(self.local / name, name)
        order: list[str] = []
        publisher = self.publisher()
        publisher._copy = lambda source, rel: order.append(rel)  # type: ignore[method-assign]
        publisher.publish(Part("reference", lambda: tree(self.local, "reference"), last=("reference/manifest.json",)))
        self.assertEqual("reference/manifest.json", order[-1])

    def test_locks_pids_and_parts_are_never_published(self) -> None:
        for name in ("recorder.lock", "recorder.pid", "x.tmp", "y.jsonl.part", "projects.json.broken-20260916-1",
                     "keep.json"):
            write(self.local / name, "x")
        self.publisher().publish(Part("things", lambda: tree(self.local, "state/things")))
        self.assertEqual(["keep.json"], sorted(p.name for p in (self.mirror / "state/things").iterdir()))

    def test_a_day_older_than_two_falls_out_of_the_mirror(self) -> None:
        settings = make_settings(self.root)
        archive = Path(settings.storage.directory) / "market"
        for day in ("2026-09-14", "2026-09-15", "2026-09-16"):
            write(archive / "prices" / day / f"000000-{day}.jsonl.gz", day)
        write(archive / "transactions" / "2026-09-10" / "000000-first.jsonl.gz", "history")
        today = {"d": _dt.date(2026, 9, 16)}
        parts = {p.name: p for p in recorder_parts(settings, today=lambda: today["d"])}
        publisher = Publisher(self.mirror, self.root / "state", program="recorder", log=self.heard, machine="X")
        publisher.publish(parts["archive"])
        days = sorted(p.name for p in (self.mirror / "archive/market/prices").iterdir())
        self.assertEqual(["2026-09-15", "2026-09-16"], days)
        self.assertTrue((self.mirror / "archive/market/transactions/2026-09-10/000000-first.jsonl.gz").is_file(),
                        "every trade snapshot: the history is folded from all of them")
        today["d"] = _dt.date(2026, 9, 17)
        publisher.publish(parts["archive"])
        self.assertFalse((self.mirror / "archive/market/prices/2026-09-15/000000-2026-09-15.jsonl.gz").exists())


class WhatEachProgramPublishesTests(Base):
    def test_the_recorder_and_the_refresh_job_publish_nothing_from_the_never_list(self) -> None:
        settings = make_settings(self.root)
        state = Path(settings.storage.state_directory)
        reference = Path(settings.reference.directory)
        for rel in ("market/recorder.lock", "market/recorder.pid", "market/market-health.json", "market/series/folded.json",
                    "market/series/2026-09-16/1.jsonl", "market/index/listings/a.index.json", "positions/latest.json",
                    "positions/2026-09-16.jsonl", "window/placement.json", "window/engine-profile/x", "door/door.json",
                    "projects/projects.json", "projects/projects.json.before-correction-7", "recipes/you-told-me.jsonl",
                    "alerts/alerts.json", "alerts/log.jsonl", "market/watch.json", "graph/currency-rates.json",
                    "refresh/health.json", "refresh/last-build.json", "refresh/refresh.lock", "gw2app/health.json"):
            write(state / rel, "{}")
        for rel in ("manifest.json", "api-items/items.jsonl", "api-items/items.jsonl.previous", "api-items/staging/x",
                    "refresh-job.json", "tiles/1/2.jpg", "webview2/WebView2Loader.dll", "wvw/objectives.json",
                    "gw2app/items/1.json"):
            write(reference / rel, "{}")
        written = WrittenPages(reference)
        publisher = Publisher(self.mirror, state / "market", program="recorder", log=self.heard, machine="X")
        # On the 16th: the positions record's day file of that day is published since block DR2
        # (section 1: today and the last 14 days, for the PC he plays on).
        for part in (recorder_parts(settings, today=lambda: _dt.date(2026, 9, 16)) + refresh_parts(settings)
                     + puller_parts(settings, written)):
            publisher.publish(part)
        got = sorted(p.relative_to(self.mirror).as_posix() for p in self.mirror.rglob("*")
                     if p.is_file() and not p.relative_to(self.mirror).as_posix().startswith("parts/")
                     and p.name != PUBLISHED_FILENAME)
        self.assertEqual([
            "owner/alerts/alerts.json", "owner/graph/currency-rates.json", "owner/market/watch.json",
            "owner/projects/projects.json", "owner/recipes/you-told-me.jsonl",
            "reference/api-items/items.jsonl", "reference/gw2app/items/1.json", "reference/manifest.json",
            "state/gw2app/health.json", "state/market/index/listings/a.index.json", "state/market/market-health.json",
            "state/market/series/2026-09-16/1.jsonl", "state/market/series/folded.json",
            "state/positions/2026-09-16.jsonl", "state/positions/latest.json", "state/refresh/health.json",
            "state/refresh/last-build.json",
        ], got)

    def test_the_puller_walks_its_pages_once_then_publishes_what_it_wrote(self) -> None:
        settings = make_settings(self.root)
        reference = Path(settings.reference.directory)
        for n in range(5):
            write(reference / "gw2app" / "items" / f"{n}.json", str(n))
        written = WrittenPages(reference)
        parts = {p.name: p for p in puller_parts(settings, written)}
        publisher = Publisher(self.mirror, self.root / "state", program="puller", log=self.heard, machine="X")
        worker = PublishWorker(publisher, [parts["gw2app"]], log=self.heard)
        worker.run_once()
        self.assertEqual(5, len(list((self.mirror / "reference/gw2app/items").iterdir())))
        page = write(reference / "gw2app" / "items" / "7.json", "7")
        written.note(page)
        with mock.patch("compass.published_parts.tree", side_effect=AssertionError("no walk after the first")):
            worker._looked["gw2app"] = 0.0
            worker.run_once()
        self.assertEqual("7", (self.mirror / "reference/gw2app/items/7.json").read_text(encoding="utf-8"))


class TheNasStopsAnsweringTests(Base):
    def test_the_wait_the_words_and_the_heal(self) -> None:
        write(self.local / "a.json", "{}")
        part = Part("things", lambda: tree(self.local, "state/things"))
        publisher = self.publisher()
        worker = PublishWorker(publisher, [part], log=self.heard)
        worker.run_once()
        last = _dt.datetime.fromisoformat(publisher.last_published).astimezone().strftime("%H:%M")
        write(self.local / "b.json", "{}")
        worker.dirty("things")
        real = nas.look

        def a_share_that_hangs(path, what=None, *, seconds=None):  # noqa: ANN001
            return real(path, lambda p: time.sleep(2), seconds=0.2)

        with mock.patch.object(nas, "is_remote", return_value=True), \
             mock.patch.object(nas, "look", side_effect=a_share_that_hangs):
            started = time.monotonic()
            self.assertEqual([], worker.run_once())
            self.assertLess(time.monotonic() - started, 1.0, "one look of a fifth of a second")
        since = _dt.datetime.fromisoformat(publisher.waiting_since).astimezone().strftime("%H:%M")
        self.assertEqual(f"publishing: waiting for the NAS since {since}; last published {last}", publisher.words())
        self.assertTrue(any(line.startswith("publishing waiting") for line in self.heard.lines))
        self.assertEqual([], worker.run_once(), "and it waits a minute before it looks again")
        nas.forget()
        worker._retry_at.clear()
        self.assertEqual(["things"], worker.run_once())
        self.assertTrue((self.mirror / "state/things/b.json").is_file())
        self.assertTrue(publisher.words().startswith("published "), publisher.words())

    def test_the_first_copy_says_how_far_it_has_got(self) -> None:
        for n in range(1200):
            write(self.local / f"{n:05d}.json", "{}")
        publisher = self.publisher()
        seen: list[str] = []
        real = publisher._copy

        def copy(source, rel):  # noqa: ANN001
            if rel.endswith("00600.json"):
                seen.append(publisher.words())
            real(source, rel)

        publisher._copy = copy  # type: ignore[method-assign]
        publisher.publish(Part("pages", lambda: tree(self.local, "reference/gw2app")))
        self.assertEqual(["publishing: 600 of 1,200 files"], seen)
        self.assertTrue(any(line.startswith("publishing part=pages files=1200") for line in self.heard.lines), self.heard.lines)
        self.assertTrue(any(line.startswith("published part=pages") for line in self.heard.lines))


class TheSmallPartsHaveALaneOfTheirOwnTests(Base):
    def test_health_is_published_while_a_big_first_copy_runs(self) -> None:
        for n in range(30):
            write(self.local / "pages" / f"{n}.json", "{}")
        write(self.local / "health.json", '{"alive": true}')
        publisher = self.publisher()
        copying = threading.Event()
        let_go = threading.Event()
        real = publisher._copy

        def slow(source, rel):  # noqa: ANN001
            if rel.startswith("reference/"):
                copying.set()
                let_go.wait(10)
            real(source, rel)

        publisher._copy = slow  # type: ignore[method-assign]
        big = Part("gw2app", lambda: tree(self.local / "pages", "reference/gw2app"))
        small = Part("puller-health", lambda: one(self.local / "health.json", "state/gw2app/health.json"),
                     yields=False, every=60.0)
        worker = PublishWorker(publisher, [big, small], log=self.heard)
        worker.start()
        try:
            self.assertTrue(copying.wait(5))
            deadline = time.monotonic() + 5
            while not (self.mirror / "state/gw2app/health.json").is_file() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue((self.mirror / "state/gw2app/health.json").is_file(),
                            "the health file did not wait for the pages")
        finally:
            let_go.set()
            worker.stop()


class NeverTheRealNasFromATestTests(unittest.TestCase):
    def test_a_mirror_outside_the_temporary_folder_is_refused(self) -> None:
        self.assertTrue(os.environ.get(ONLY_UNDER_ENV))
        with self.assertRaises(PublishRefused):
            Publisher(r"N:\GW2 Compass\published", temp_root(), program="recorder", log=Heard(), machine="X")


class TheRecorderPublishesBesideItsSweepsTests(unittest.TestCase):
    def test_a_fold_and_a_snapshot_reach_the_mirror_and_the_health_says_so(self) -> None:
        from tests.test_market import MarketBase

        base = MarketBase()
        base.setUp()
        recorder = base.recorder()
        recorder.positions.start = lambda: True           # type: ignore[method-assign]
        recorder.positions.stop = lambda: None            # type: ignore[method-assign]
        mirror = Path(recorder.settings.storage.published_directory)
        recorder.run_forever(max_cycles=1)
        worker = recorder.publishing
        self.assertIsNotNone(worker)
        worker.publisher.stop.clear()                      # stopped with the recorder; one more pass by hand
        # Of every part: since block 22 (section 6) the archive has a lane of its own, so
        # the series is reached before the stop and cut off part-way, not left untouched.
        worker.dirty(*worker.parts)
        worker.run_once()                                  # whatever the threads had not finished
        self.assertTrue(list((mirror / "archive/market/prices").rglob("*.jsonl.gz")))
        self.assertTrue((mirror / "state/market/series/folded.json").is_file())
        said = recorder.health_payload()["publishing"]
        self.assertTrue(said["words"].startswith("published "), said)

    def test_the_big_parts_wait_while_a_sweep_runs(self) -> None:
        root = temp_root()
        local = root / "local"
        write(local / "a.json", "{}")
        sweeping = threading.Event()
        sweeping.set()
        publisher = Publisher(root / "published", root / "state", program="recorder", log=Heard(), machine="X",
                              may_go_on=lambda: not sweeping.is_set())
        done = threading.Event()
        threading.Thread(target=lambda: (publisher.publish(Part("big", lambda: tree(local, "x"))), done.set()),
                         daemon=True).start()
        self.assertFalse(done.wait(1.5), "nothing copied while the sweep runs")
        sweeping.clear()
        self.assertTrue(done.wait(5))


class ThePagesSummaryTests(Base):
    def test_the_summary_goes_on_the_small_lane_and_not_with_the_pages(self) -> None:
        settings = make_settings(self.root)
        reference = Path(settings.reference.directory)
        write(reference / "gw2app" / "items" / "1.json", "{}")
        write(reference / "gw2app" / "sources.json", '{"sources": {}}')
        parts = {p.name: p for p in puller_parts(settings, WrittenPages(reference))}
        self.assertEqual(["reference/gw2app/items/1.json"], [rel for _, rel in parts["gw2app"].files()])
        self.assertEqual(["reference/gw2app/sources.json"], [rel for _, rel in parts["gw2app-summary"].files()])
        self.assertFalse(parts["gw2app-summary"].yields)


class TheRefreshJobPublishesAfterEveryPassTests(unittest.TestCase):
    def test_a_pass_that_adopts_nothing_still_publishes_the_manifest_it_rewrote(self) -> None:
        from compass.refresh import Pass, RefreshJob

        job = RefreshJob(make_settings(temp_root()), logger=Heard())
        asked: list[tuple[str, ...]] = []
        publisher = type("Publisher", (), {"to_health": lambda self: {"words": "published 23:17"}})()
        job.publishing = type("Worker", (), {"dirty": lambda self, *names: asked.append(names),
                                             "publisher": publisher})()
        job._finish(Pass(started_at="2026-09-16T23:17:55+00:00"), job.clock.monotonic())
        self.assertIn(("reference",), asked)


class TheHealthWindowLineTests(unittest.TestCase):
    def cell(self, publishing: dict) -> dict:
        health._LAST_GOOD.clear()
        settings = make_settings(temp_root())
        market = Path(settings.storage.state_directory) / "market"
        market.mkdir(parents=True)
        (market / "market-health.json").write_text(json.dumps({
            "checked_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(), "jobs": {},
            "publishing": publishing}), encoding="utf-8")
        cells = health._data_cells(settings, _dt.datetime.now(tz=_dt.timezone.utc))
        return {c.key: c.to_dict() for c in cells}["published"]

    def test_published_reads_its_time(self) -> None:
        stamp = "2026-09-16T23:42:00+00:00"
        cell = self.cell({"words": "published 19:42", "last_published": stamp})
        local = _dt.datetime.fromisoformat(stamp).astimezone().strftime("%H:%M")
        self.assertEqual((f"Published to the NAS: {local}", False), (cell["value"], cell["problem"]))

    def test_waiting_for_the_nas_is_red(self) -> None:
        cell = self.cell({"words": "publishing: waiting for the NAS since 10:12; last published 10:02",
                          "waiting_since": "2026-09-16T14:12:00+00:00", "last_published": "2026-09-16T14:02:00+00:00"})
        self.assertEqual(("publishing: waiting for the NAS since 10:12; last published 10:02", True),
                         (cell["value"], cell["problem"]))


class ThirtyDaysOfWhatHeHoldsTests(Base):
    """Block 22, section 6 (list item 122; his "lets do 30 days for the handover"): the
    mirror keeps 30 days of the holdings and account readings, today included; two of
    the prices, listings, listings-watch and exchange, as before; the trades whole."""

    DAYS = [(_dt.date(2026, 9, 25) - _dt.timedelta(days=n)).isoformat() for n in range(40)]
    #: Each day's one snapshot file, under its kind and its day.  Short names for what these tests make (block 37,
    #: section 5; the check of f5bae75, Finding 14): from a Temp folder 124 characters deep the mirror's landing
    #: ".../compass-test-37_8jrph/published/archive/market/listings-watch/2026-09-24/010000-listings-watch.jsonl.gz
    #: .publishing" was 260 characters, Windows' old limit, and two of these tests failed.  The mirror's own layout
    #: (archive/market/<kind>/<day>/ and ".publishing") and the suite's run folder are not theirs to shorten.
    SNAPSHOT = "s.gz"

    def setUp(self) -> None:
        super().setUp()
        self.root = Path(tempfile.mkdtemp(prefix="p"))
        self.mirror = Path(tempfile.mkdtemp(prefix="m"))

    def a_forty_day_archive(self):  # noqa: ANN201
        settings = make_settings(self.root)
        archive = Path(settings.storage.directory) / "market"
        for kind in ("prices", "listings", "listings-watch", "exchange", "transactions", "holdings", "account"):
            for day in self.DAYS:
                write(archive / kind / day / self.SNAPSHOT, day)
        return settings

    def days_in_the_mirror(self, kind: str) -> list[str]:
        folder = self.mirror / "archive" / "market" / kind
        return sorted(p.name for p in folder.iterdir() if any(p.iterdir())) if folder.is_dir() else []

    def test_thirty_days_of_holdings_and_account_two_of_the_rest_every_trade_day(self) -> None:
        from compass.published_parts import days_of

        settings = self.a_forty_day_archive()
        today = {"d": _dt.date(2026, 9, 25)}
        parts = {p.name: p for p in recorder_parts(settings, today=lambda: today["d"])}
        Publisher(self.mirror, self.root / "state", program="recorder", log=self.heard,
                  machine="X").publish(parts["archive"])
        for kind in ("holdings", "account"):
            self.assertEqual(30, days_of(kind))
            self.assertEqual(sorted(self.DAYS[:30]), self.days_in_the_mirror(kind), kind)
        for kind in ("prices", "listings", "listings-watch", "exchange"):
            self.assertEqual(2, days_of(kind))
            self.assertEqual(["2026-09-24", "2026-09-25"], self.days_in_the_mirror(kind), kind)
        self.assertEqual(sorted(self.DAYS), self.days_in_the_mirror("transactions"))

    def test_a_day_rolling_past_thirty_leaves_the_mirror_on_the_next_pass(self) -> None:
        settings = self.a_forty_day_archive()
        today = {"d": _dt.date(2026, 9, 25)}
        parts = {p.name: p for p in recorder_parts(settings, today=lambda: today["d"])}
        publisher = Publisher(self.mirror, self.root / "state", program="recorder", log=self.heard, machine="X")
        publisher.publish(parts["archive"])
        oldest = self.mirror / "archive/market/holdings/2026-08-27" / self.SNAPSHOT
        self.assertTrue(oldest.is_file())
        today["d"] = _dt.date(2026, 9, 26)
        state = publisher.publish(parts["archive"])
        self.assertFalse(oldest.exists(), "the 31st day back is gone")
        self.assertFalse((self.mirror / "archive/market/account/2026-08-27" / self.SNAPSHOT).exists())
        self.assertTrue((self.mirror / "archive/market/holdings/2026-08-28" / self.SNAPSHOT).is_file())
        # holdings and account one day each, and prices, listings, listings-watch and exchange one each.
        self.assertEqual(6, state.removed)

    def test_the_archive_s_first_copy_holds_up_no_other_part(self) -> None:
        settings = self.a_forty_day_archive()
        state = Path(settings.storage.state_directory)
        write(state / "market" / "series" / "folded.json", "{}")
        write(state / "market" / "index" / "listings" / "i.json", "{}")
        write(state / "projects" / "projects.json", '{"projects": []}')
        publisher = Publisher(self.mirror, self.root / "state", program="recorder", log=self.heard, machine="X")
        copying, let_go = threading.Event(), threading.Event()
        real = publisher._copy

        def slow(source, rel):  # noqa: ANN001
            if rel.startswith("archive/"):
                copying.set()
                let_go.wait(10)
            real(source, rel)

        publisher._copy = slow  # type: ignore[method-assign]
        parts = recorder_parts(settings, today=lambda: _dt.date(2026, 9, 25))
        self.assertEqual("archive", {p.name: p for p in parts}["archive"].lane_name)
        worker = PublishWorker(publisher, parts, log=self.heard)
        worker.start()
        try:
            self.assertTrue(copying.wait(5))
            wanted = [self.mirror / "state/market/series/folded.json",
                      self.mirror / "state/market/index/listings/i.json",
                      self.mirror / "owner/projects/projects.json"]
            deadline = time.monotonic() + 10
            while not all(p.is_file() for p in wanted) and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertEqual([True] * 3, [p.is_file() for p in wanted],
                             "the series, the index and his files did not wait for the archive's copy")
        finally:
            let_go.set()
            worker.stop()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
