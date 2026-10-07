"""(C12.2) The re-read ends once, and the update path says what is behind.

Audit B, 16 September.  His puller finished re-reading every gw2.app page for
build 207109 at 11:10:20 and began the same 74,262 pages again at 11:11:27: a
queue that ends by skipping never marked the build done.  On a scratch refresh
job the band listed only what had caught up and never named wizardsvault's 500,
the health window said "39 of 45 current" when 42 were, a second build change
an hour later restarted the week of daily refreshes from itself, a rebuild that
changed nothing stayed due as "builder changed" on every pass, and a wiki log
line said 807 pages were re-read when 5 were asked for.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from compass import health
from compass.manifest import MANIFEST_FILENAME, Manifest
from compass.pipeline import ReferenceStore
from compass.processes import Running
from compass.refresh import behind_sentences, daily_words, failure_words, update_words

from tests.compass_support import FakeClock, make_settings, temp_root
from tests.test_a_built_dataset_rebuilds import BuiltSource
from tests.test_the_puller_after_an_update import CACHED, Quiet, a_puller, write_build

SEEN = _dt.datetime(2026, 9, 15, 22, 19, 18, tzinfo=_dt.timezone.utc)


def manifest_with_update(root: Path, *, build: int = 207109, seen: _dt.datetime = SEEN,
                         sources: dict[str, dict[str, Any]] | None = None) -> Path:
    path = Path(root) / "reference" / MANIFEST_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "game_build": build,
        "game_update": {"build": build, "previous": 207032, "seen_at": seen.isoformat()},
        "sources": sources or {},
    }, indent=1), encoding="utf-8")
    return path


def touch(path: Path, when: _dt.datetime) -> None:
    os.utime(path, (when.timestamp(), when.timestamp()))


class TheReReadEndsOnce(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock(_dt.datetime(2026, 9, 16, 18, 40, tzinfo=_dt.timezone.utc))
        self.log = Quiet()
        self.settings, self.puller = a_puller(self.root, self.clock, log=self.log)
        write_build(self.settings, 207109)
        manifest_with_update(self.root)

    def test_his_case_a_second_pass_whose_pages_were_all_read_after_the_update_ends_at_once(self) -> None:
        """Every page fetched after 15 September 18:19 local: nothing is asked again."""
        for item_id in CACHED:
            touch(self.puller.item_path(item_id), SEEN + _dt.timedelta(hours=3))
        self.puller.progress.reread_build = 207109
        self.puller.progress.reread_left = list(CACHED)
        self.puller.progress.reread_total = 74262
        started = time.monotonic()
        self.assertIsNone(self.puller.next_task())
        self.assertLess(time.monotonic() - started, 60.0)
        self.assertEqual([], self.puller.progress.reread_left)
        self.assertEqual(207109, self.puller.progress.reread_done_build)
        saved = json.loads((self.puller.state_dir / "progress.json").read_text(encoding="utf-8"))
        self.assertEqual(207109, saved["reread_done_build"])
        done = [line for line in self.log.lines if "gw2app re-read done" in line]
        self.assertEqual(1, len(done), self.log.lines)
        self.assertIn("build=207109 pages=74262 skipped=8", done[0])
        self.assertIn("were already read after the update was seen on", done[0])
        self.assertFalse(self.puller.start_reread(), "a done build is never queued again")
        self.assertEqual([], self.puller.progress.reread_left)

    def test_a_page_read_before_the_update_is_still_read_again(self) -> None:
        old, fresh = CACHED[:2], CACHED[2:]
        for item_id in old:
            touch(self.puller.item_path(item_id), SEEN - _dt.timedelta(days=2))
        for item_id in fresh:
            touch(self.puller.item_path(item_id), SEEN + _dt.timedelta(hours=1))
        self.puller.progress.reread_build = 207109
        self.puller.progress.reread_left = list(CACHED)
        self.puller.progress.reread_total = len(CACHED)
        asked = []
        while True:
            task = self.puller.step()
            if task is None:
                break
            asked.append(int(task.key))
        self.assertEqual(old, asked)
        self.assertEqual(207109, self.puller.progress.reread_done_build)
        self.assertEqual(1, sum(1 for line in self.log.lines if "gw2app re-read done" in line))

    def test_a_queue_that_ran_out_unmarked_is_marked_and_not_started_again(self) -> None:
        """The state his puller was left in at 11:11:27."""
        self.puller.progress.reread_build = 207109
        self.puller.progress.reread_left = []
        self.puller.progress.reread_total = 74148
        self.puller.progress.reread_done_build = None
        self.assertFalse(self.puller.start_reread())
        self.assertEqual(207109, self.puller.progress.reread_done_build)
        self.assertEqual([], self.puller.progress.reread_left)

    def test_with_the_manifest_moved_on_nothing_is_skipped(self) -> None:
        manifest_with_update(self.root, build=207111)
        for item_id in CACHED:
            touch(self.puller.item_path(item_id), SEEN + _dt.timedelta(hours=3))
        self.puller.progress.reread_build = 207109
        self.puller.progress.reread_left = list(CACHED)
        self.puller.progress.reread_total = len(CACHED)
        task = self.puller.next_task()
        self.assertIsNotNone(task, "the change it would skip against is not this build's")


class TheWordsForWhatIsBehind(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        failed_at = _dt.datetime(2026, 9, 16, 16, 53, tzinfo=_dt.timezone.utc)
        self.clock_words = failed_at.astimezone().strftime("%H:%M")
        manifest_with_update(self.root, build=207110, seen=_dt.datetime(2026, 9, 16, 14, 56, 50,
                                                                         tzinfo=_dt.timezone.utc),
                             sources={
            "api-currencies": {"name": "api-currencies", "status": "current", "file": "c",
                               "game_build": 207110},
            "api-minis": {"name": "api-minis", "status": "current", "file": "m", "game_build": 207110},
            "api-wizardsvault": {"name": "api-wizardsvault", "status": "stale", "file": "w",
                                 "game_build": 207109,
                                 "failure_reason": "could not fetch: /v2/wizardsvault: server error 500 "
                                                   "(gave up after 5 attempts)",
                                 "failed_at": failed_at.isoformat()},
        })
        refresh = Path(self.settings.storage.state_directory) / "refresh"
        refresh.mkdir(parents=True, exist_ok=True)
        now = _dt.datetime.now(tz=_dt.timezone.utc)
        (refresh / "health.json").write_text(json.dumps({
            "written_at": now.isoformat(), "alive": True, "game_build": 207110,
            "behind_the_update": ["api-wizardsvault"], "next_due": now.isoformat()}), encoding="utf-8")
        (refresh / "refresh.pid").write_text("TEST pid=3 run\n", encoding="utf-8")
        self.now = now

    def test_the_failure_in_a_few_words(self) -> None:
        self.assertEqual("the API answered 500", failure_words(
            "could not fetch: /v2/wizardsvault: server error 500 (gave up after 5 attempts)"))
        self.assertEqual("refused: only 99 records came back", failure_words(
            "rejected as invalid: only 99 records; at least 500 expected; below the contract's floor"))
        self.assertEqual("refused: only 0 records came back", failure_words(
            "rejected as invalid: only 0 records; at least 3 expected"))
        self.assertEqual("the wiki answered 500", failure_words(
            "could not fetch: could not download https://wiki.guildwars2.com/api.php: gave up after "
            "5 attempts: server error 500"))

    def test_the_band_names_the_dataset_behind_what_failed_and_when(self) -> None:
        said = update_words(self.settings)
        self.assertEqual("The game updated on Wednesday. Loading what's new: currencies done, minis done. "
                         f"wizardsvault: the API answered 500 at {self.clock_words}; "
                         "still from before the update", said)

    def test_the_ones_not_tried_yet_are_named_in_one_clause(self) -> None:
        manifest = Manifest.load(self.root / "reference" / MANIFEST_FILENAME)
        for name in ("api-items", "api-maps"):
            manifest.sources[name] = type(manifest.sources["api-minis"])(
                name=name, status="current", file="x", game_build=207109)
        manifest.save()
        said = update_words(self.settings)
        self.assertTrue(said.endswith("; still from before the update. Still to load: items, maps"), said)

    def test_and_the_refresh_row_says_the_same_sentence(self) -> None:
        with mock.patch.object(health, "look_at", return_value=Running(3, self.now, 50.0)):
            row = health._refresh_row(self.settings, self.now).to_dict()
        self.assertIn(f"wizardsvault: the API answered 500 at {self.clock_words}; "
                      "still from before the update", row["notes"])
        # The behind sentence, then the row's last line: its start and the commit it runs (block 51, section 3).
        self.assertEqual(behind_sentences(self.settings, ["api-wizardsvault"])[0], row["notes"][-2],
                         "one function, both screens")
        self.assertEqual(f"Alive since {self.now.astimezone():%H:%M} · commit not written", row["notes"][-1])


class TheFirstChangeStaysOnRecord(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock(_dt.datetime(2026, 9, 16, 14, 56, 50, tzinfo=_dt.timezone.utc))

    def store(self, source: Any) -> ReferenceStore:
        return ReferenceStore(make_settings(self.root), [source], clock=self.clock)

    def test_two_changes_in_an_hour_count_the_week_from_the_first(self) -> None:
        source = BuiltSource()
        source.refresh_on_game_build = True
        store = self.store(source)
        store.note_game_build(207109)
        store.refresh("estreya")
        self.assertEqual(207109, store.manifest.get("estreya").game_build)

        self.clock.advance(seconds=9 * 60 + 16)
        store = self.store(source)
        self.assertTrue(store.note_game_build(207110))
        first = store.manifest.game_update["first_seen_at"]
        self.assertEqual("2026-09-16T15:06:06+00:00", first)

        # Ten minutes later the game moves again, and estreya is still behind.
        self.clock.advance(seconds=600)
        store = self.store(source)
        self.assertTrue(store.note_game_build(207111))
        update = Manifest.load(store.manifest.path).game_update
        self.assertEqual(207111, update["build"])
        self.assertEqual("2026-09-16T15:16:06+00:00", update["seen_at"])
        self.assertEqual(first, update["first_seen_at"], "the first change stays until the catch-up ends")
        words = daily_words(make_settings(self.root), now=self.clock.now())
        until = (_dt.datetime(2026, 9, 16, 15, 6, 6, tzinfo=_dt.timezone.utc)
                 + _dt.timedelta(days=7)).astimezone()
        self.assertTrue(words.startswith(f"daily until {until.day} {until:%B}"), words)

    def test_once_everything_has_caught_up_a_new_change_starts_its_own_week(self) -> None:
        source = BuiltSource()
        source.refresh_on_game_build = True
        store = self.store(source)
        store.note_game_build(207109)
        store.refresh("estreya")
        self.clock.advance(days=1)
        store = self.store(source)
        store.note_game_build(207110)
        store.refresh("estreya", force=True)              # caught up
        self.clock.advance(days=1)
        store = self.store(source)
        store.note_game_build(207111)
        update = store.manifest.game_update
        self.assertEqual(update["seen_at"], update["first_seen_at"])


class SameBytesSource(BuiltSource):
    """Built from the same inputs by new rules that happen to give the same list."""

    def fetch(self, staging: Path, settings: Any) -> Any:
        from compass.pipeline import Fetched

        target = staging / self.live_filename
        target.write_text(json.dumps({"rows": self.rows}), encoding="utf-8")
        return Fetched(path=target, origin="built://here", upstream_version="1")


class AnUnchangedRebuildRecordsItsBuilder(unittest.TestCase):
    def test_not_due_again_on_the_next_pass(self) -> None:
        """The audit's legendaries case: builder 2 against a copy marked 1, same bytes."""
        root = temp_root()
        clock = FakeClock()
        source = SameBytesSource()
        store = ReferenceStore(make_settings(root), [source], clock=clock)
        store.refresh("estreya")
        source.builder_version = 2
        self.assertEqual((True, "builder changed"), store.is_due("estreya"))
        outcome = store.refresh("estreya")
        self.assertEqual("unchanged", outcome.action)
        self.assertEqual(2, Manifest.load(store.manifest.path).get("estreya").builder_version)
        again = ReferenceStore(make_settings(root), [source], clock=clock)
        due, why = again.is_due("estreya")
        self.assertNotEqual("builder changed", why)
        self.assertFalse(due)


class TheWikiLineCountsThePagesAskedFor(unittest.TestCase):
    def test_only_the_edited_pages_of_this_copy_are_counted(self) -> None:
        from compass.sources.wiki_promotions import WikiPromotionsSource

        root = temp_root()
        live = root / "promotions.jsonl"
        header = {"_compass": {"yields_by_page": {f"Page {n}": [[1, 2]] for n in range(117)}}}
        live.write_text(json.dumps(header) + "\n", encoding="utf-8")
        staging = root / "staging"
        staging.mkdir()
        edited_everywhere = {f"Page {n}" for n in range(5)} | {f"Elsewhere {n}" for n in range(802)}
        source = WikiPromotionsSource()
        taken = source.seed_from(live, staging, skip=edited_everywhere)
        self.assertEqual(112, taken)
        self.assertEqual(5, source.edited_in_copy)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
