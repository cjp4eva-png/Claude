"""The window asks, at open, whether the game has updated.

It never once did.  ``check_the_game_build`` used a name that was never
imported, the catch-all around it turned that into one warning in a log nobody
reads, and the band it exists to fill stayed empty from 12 September on.

So: it runs, and when it cannot run the page says so.  A check that could not
happen is not the same answer as "the game has not updated".
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.manifest import MANIFEST_FILENAME
from compass.refresh import update_words
from compass.server import BUILD_CHECK_FAILED

from tests.compass_support import make_settings, temp_root

NOW = _dt.datetime(2026, 9, 15, 10, 0, tzinfo=_dt.timezone.utc)


class TheNameIsImportedTests(unittest.TestCase):
    def test_check_the_game_build_can_name_a_reference_store(self) -> None:
        """The whole fault: one import, for two days, silently."""
        from compass.server import AppState

        source = Path(AppState.__module__.replace(".", "/") + ".py")
        said = (Path(__file__).resolve().parent.parent / source).read_text(encoding="utf-8")
        at = said.index("def check_the_game_build")
        body = said[at:said.index("\n    def ", at + 10)]
        self.assertIn("ReferenceStore", body, "it still uses the name")
        self.assertIn("from .pipeline import ReferenceStore", body,
                      "and now it imports it")

    def test_a_failed_check_is_said_and_not_only_logged(self) -> None:
        said = BUILD_CHECK_FAILED.format(why="the API did not answer")
        self.assertIn("could not check whether the game has updated", said)
        self.assertIn("the API did not answer", said)
        self.assertIn("whatever was last loaded", said,
                      "it says what is on screen instead of leaving him to guess")


class TheBandAfterAChangeTests(unittest.TestCase):
    """The owner's words from prompt 1, filled in from what the check wrote."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.reference = Path(self.settings.reference.directory)
        self.reference.mkdir(parents=True, exist_ok=True)

    def write_manifest(self, build: int, update: dict | None = None,
                       sources: dict | None = None) -> None:
        body = {"game_build": build, "game_update": update or {},
                "sources": sources or {}}
        (self.reference / MANIFEST_FILENAME).write_text(json.dumps(body), encoding="utf-8")

    def test_with_no_change_there_is_no_band(self) -> None:
        self.write_manifest(205780)
        self.assertIsNone(update_words(self.settings, now=NOW))

    def test_with_a_change_it_reads_the_owners_words(self) -> None:
        self.write_manifest(
            205999,
            update={"seen_at": "2026-09-15T09:00:00+00:00", "from_build": 205780},
            sources={"api-items": {"game_build": 205999, "status": "current"},
                     "api-maps": {"game_build": 205999, "status": "current"},
                     "api-achievements": {"game_build": 205780, "status": "stale"}})
        said = update_words(self.settings, now=NOW)
        self.assertIsNotNone(said, "a game update with nothing said about it is the old fault")
        self.assertIn("The game updated on", said)

    def test_a_manifest_that_cannot_be_read_says_nothing_rather_than_guessing(self) -> None:
        (self.reference / MANIFEST_FILENAME).write_text("not json", encoding="utf-8")
        self.assertIsNone(update_words(self.settings, now=NOW))


class TheCheckRunsAgainstAFakeApiTests(unittest.TestCase):
    """A build that differs from the manifest's, and what the check does with it."""

    def test_it_notes_the_change_and_the_band_says_so(self) -> None:
        from compass.pipeline import ReferenceStore

        root = temp_root()
        settings = make_settings(root)
        reference = Path(settings.reference.directory)
        reference.mkdir(parents=True, exist_ok=True)
        (reference / MANIFEST_FILENAME).write_text(json.dumps(
            {"game_build": 205780,
             "sources": {"api-items": {"game_build": 205780, "status": "current"}}}),
            encoding="utf-8")

        store = ReferenceStore(settings, [], logger=None)
        changed = store.note_game_build(205999)
        self.assertTrue(changed, "a new build is a change")
        # Which datasets are behind is asked of the sources the store was built
        # with, and this one was built with none, so the list is empty here by
        # construction; the contract tests are where that count is checked.
        self.assertEqual([], store.behind_the_update())
        # And the band the window shows is built from what the check wrote.
        said = update_words(settings, now=NOW)
        self.assertIsNotNone(said)
        self.assertIn("The game updated on", said)

    def test_the_same_build_twice_is_not_a_change(self) -> None:
        from compass.pipeline import ReferenceStore

        root = temp_root()
        settings = make_settings(root)
        reference = Path(settings.reference.directory)
        reference.mkdir(parents=True, exist_ok=True)
        (reference / MANIFEST_FILENAME).write_text(json.dumps(
            {"game_build": 205780, "sources": {}}), encoding="utf-8")
        store = ReferenceStore(settings, [], logger=None)
        self.assertFalse(store.note_game_build(205780))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
