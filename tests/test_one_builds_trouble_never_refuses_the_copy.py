"""Block 44, section 1(h): the rejected rotations copy (the block-43 install of 2 October 22:05).

The refresh job's first pass after the install read 117 builds and could not read 37, then the source's own golden
question REFUSED THE WHOLE COPY for one build - "Condition Evoker Specialized Elements - Scepter & Focus's loop is not
timed by its log" - kept the older code's copy of 16:36 (11 builds) and marked the source stale; and a stale source was
due again at every hourly pass (352 requests to the three sites the first time).  Now:

- a build whose loop its log does not time is KEPT, with its own words on its row ("its loop is not timed by its log"),
  on the pick list's row too, and counted in the golden question's answer - never a refusal of the copy;
- a copy is refused only when it holds no build at all;
- a copy refused or failed waits for the NEXT GAME UPDATE (or newer code), never the next hourly pass - keep it
  internal: the due reason says so;
- (section 1(c)) the pass reads the game's legends list before the builds.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass.contracts.golden import _every_character_has_its_build_or_its_sentence as ask
from compass.everywhere import LOOP_NOT_TIMED
from compass.manifest import SourceEntry
from compass.rotations import build as build_module
from compass.rotations import builds_path, build_path, status
from compass.rotations import source as source_module
from compass.rotations.feed import RotationPart
from compass.rotations.source import SnowCrowsRotationsSource, loop_timed

from tests.compass_support import make_settings, temp_root
from tests.test_rotations import REFERENCE, SLUG, FakeSites, antiquary_record, deadeye_record


class APass(unittest.TestCase):
    """The source as the refresh job's pass runs it, on the made samples (test_rotations.ThePass's own setting)."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        reference = Path(self.settings.reference.directory)
        for part in ("api-skills", "api-professions", "api-specializations", "api-items", "api-itemstats"):
            target = reference / part
            target.mkdir(parents=True, exist_ok=True)
            for f in (REFERENCE / part).iterdir():
                (target / f.name).write_bytes(f.read_bytes())
        self.reference = reference
        self.sites = FakeSites()
        self.records = [antiquary_record(), deadeye_record()]

    def store(self, build: int, *, only=None):  # noqa: ANN001, ANN201
        from compass.http import HttpClient
        from compass.pipeline import ReferenceStore
        from compass.rotations.source import Puller

        http = HttpClient(transport=self.sites, throttle_seconds=0.0, max_attempts=1)
        puller = Puller(self.reference / "rotations" / "requests.log", http=http, sleep=lambda s: None)
        source = SnowCrowsRotationsSource(puller=puller, only=only, addon_dir=self.root / "no-add-on",
                                          characters_of=lambda: (self.records, "2026-10-01T18:52:00+00:00", "x.jsonl.gz"))
        store = ReferenceStore(self.settings, [source])
        store.note_game_build(build)
        return store, source


def untimed(made: tuple) -> tuple:
    """A build read whose loop the log does not time: no step of it found among the log's casts (``build.make`` gives
    the build's document and its order)."""
    document, order = made
    document = dict(document)
    document["loop_in_the_log"] = dict(document.get("loop_in_the_log") or {}, matched=0)
    return document, order


class TheWordsTests(unittest.TestCase):
    def test_the_rows_words(self) -> None:
        self.assertEqual("its loop is not timed by its log", LOOP_NOT_TIMED)

    def test_a_loop_is_timed_when_a_step_was_found_and_the_log_has_its_dps(self) -> None:
        self.assertTrue(loop_timed({"loop_in_the_log": {"matched": 12}, "log": {"dps": 40_000}}))
        self.assertFalse(loop_timed({"loop_in_the_log": {"matched": 0}, "log": {"dps": 40_000}}))
        self.assertFalse(loop_timed({"loop_in_the_log": {"matched": 12}, "log": {}}))


class AnUntimedBuildIsKeptTests(APass):
    def test_the_build_is_read_its_row_says_so_and_the_copy_is_adopted(self) -> None:
        made = build_module.make
        with mock.patch.object(source_module.build_module, "make",
                               side_effect=lambda *a, **kw: untimed(made(*a, **kw))):
            store, _ = self.store(207970, only={SLUG})
            outcome = store.refresh("snowcrows-rotations")
        self.assertEqual("adopted", outcome.action, outcome.message)
        said = json.loads(builds_path(self.reference).read_text(encoding="utf-8"))
        row = said["builds"][SLUG]
        self.assertEqual(f"thief/{SLUG}.json", row["file"], "kept: its file is there")
        self.assertEqual("its loop is not timed by its log", row["not_timed"])
        ok, got, _ = ask({"settings": self.settings})
        self.assertTrue(ok, got)
        self.assertIn("; 1 build whose loop is not timed by its log, said on its row", got)
        # ...on the pick list's row, and in `compass rotations`.
        feed = SimpleNamespace(state=SimpleNamespace(settings=self.settings, graph=None),
                               icons=SimpleNamespace(fetch=None), log=None)
        choice = next(c for c in RotationPart(feed).answer("Seianyx")["choices"] if c["slug"] == SLUG)
        self.assertEqual((True, "its loop is not timed by its log"), (choice["ready"], choice["says"]))
        line = next(line for line in status.lines(self.reference) if "timed by the log" in line)
        self.assertTrue(line.endswith(" - its loop is not timed by its log"), line)

    def test_a_timed_build_has_no_such_words(self) -> None:
        store, _ = self.store(207970, only={SLUG})
        store.refresh("snowcrows-rotations")
        said = json.loads(builds_path(self.reference).read_text(encoding="utf-8"))
        self.assertNotIn("not_timed", said["builds"][SLUG])
        ok, got, _ = ask({"settings": self.settings})
        self.assertTrue(ok, got)
        self.assertNotIn("not timed", got)


class OnlyACopyWithNoBuildIsRefusedTests(APass):
    def test_validate_refuses_a_copy_that_holds_no_build(self) -> None:
        source = SnowCrowsRotationsSource()
        staged = self.root / "staged" / "builds.json"
        staged.parent.mkdir(parents=True)
        staged.write_text(json.dumps({"characters": [{"character": "Seianyx", "choices": [{"slug": "x"}]}],
                                      "builds": {"x": {"slug": "x", "file": None, "cannot_read": "made"}},
                                      "list": {"rows": 1}}), encoding="utf-8")
        self.assertEqual(["the copy holds no build: not one build of the pick lists was read"],
                         source.validate(staged).problems)
        staged.write_text(json.dumps({"characters": [{"character": "Seianyx", "choices": [{"slug": "x"}]}],
                                      "builds": {"x": {"slug": "x", "file": "thief/x.json", "said": "kept"}},
                                      "list": {"rows": 1}}), encoding="utf-8")
        self.assertEqual([], source.validate(staged).problems)

    def test_a_build_not_read_and_a_list_out_of_order_are_counted_never_refused(self) -> None:
        store, _ = self.store(207970, only={SLUG})
        store.refresh("snowcrows-rotations")
        said = json.loads(builds_path(self.reference).read_text(encoding="utf-8"))
        # every build of the lists asked for: 7 a list neither read nor refused (every thief build on both lists
        # since block 49)
        said["limited_to"] = None
        builds_path(self.reference).write_text(json.dumps(said), encoding="utf-8")
        ok, got, _ = ask({"settings": self.settings})
        self.assertTrue(ok, got)
        self.assertIn("; 14 builds of the pick lists not read yet, said on its row", got)


class AFailedCopyWaitsForTheNextGameUpdateTests(APass):
    def stale(self, store, *, build: int, builder: int, how: str = "refused") -> SourceEntry:  # noqa: ANN001
        entry = store.manifest.get("snowcrows-rotations")
        entry.status = "stale"
        entry.failed_under = {"game_build": build, "builder_version": builder, "how": how}
        return entry

    def test_refused_at_this_build_by_this_code_it_is_not_due_until_the_build_moves(self) -> None:
        store, _ = self.store(207970, only={SLUG})
        store.refresh("snowcrows-rotations")
        asked = len(self.sites.asked)
        self.stale(store, build=207970, builder=build_module.MADE_BY)
        self.assertEqual((False, "refused at game build 207970 (the copy in use kept): tried again at the next game "
                                 "update"), store.is_due("snowcrows-rotations"))
        self.assertEqual(asked, len(self.sites.asked), "not asked: no request")
        store.note_game_build(207971)                                  # a made game update
        due, why = store.is_due("snowcrows-rotations")
        self.assertEqual((True, "game build changed 207970 -> 207971"), (due, why))

    def test_newer_code_tries_again_at_once(self) -> None:
        store, _ = self.store(207970, only={SLUG})
        store.refresh("snowcrows-rotations")
        self.stale(store, build=207970, builder=build_module.MADE_BY - 1)
        self.assertNotIn("next game update", store.is_due("snowcrows-rotations")[1])

    def test_a_failure_writes_down_its_build_and_code_and_an_adoption_clears_it(self) -> None:
        store, _ = self.store(207970, only={SLUG})
        with mock.patch.object(SnowCrowsRotationsSource, "fetch", side_effect=source_module.RefreshError("made")):
            outcome = store.refresh("snowcrows-rotations")
        self.assertEqual("failed", outcome.action)
        entry = store.manifest.get("snowcrows-rotations")
        self.assertEqual({"game_build": 207970, "builder_version": build_module.MADE_BY, "how": "failed"},
                         entry.failed_under)
        self.assertEqual((False, "failed at game build 207970: tried again at the next game update"),
                         store.is_due("snowcrows-rotations"))
        store.note_game_build(207971)
        self.assertEqual("adopted", store.refresh("snowcrows-rotations").action)
        self.assertIsNone(store.manifest.get("snowcrows-rotations").failed_under)


if __name__ == "__main__":
    unittest.main()
