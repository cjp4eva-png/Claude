"""Starting up is not the game updating.

On 14 September the machine rebooted, the refresh job started, and its log
read "refresh start source=wiki-events reason=game build changed None -> 205780"
at 22:40:14.  The game had not updated.  Nothing had changed at all: the job
knew no build, a copy that carried no build read as a copy from before a
change, and off it went to pull the wiki.

Worse, it kept going: a copy adopted while nobody had asked the API for the
build was written down with no build of its own, so every hour after that it
read as out of date again.  wiki-spots was re-pulled at 20:19, 20:35, 22:49 and
00:50 for that reason and no other.

So the last build anybody saw is written down, and a build nobody has asked
about is not a build that changed.
"""

from __future__ import annotations

import json
import logging
import unittest
from pathlib import Path
from typing import Any

from compass.pipeline import LAST_BUILD_FILENAME, ReferenceStore, last_build_path, read_last_build

from tests.compass_support import FakeClock, make_settings, temp_root
from tests.test_reference_pipeline import FakeSource


class TheLastBuildIsWrittenDownTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock()
        self.source = FakeSource()
        self.source.refresh_on_game_build = True
        self.log = logging.getLogger("gw2api.reference")

    def tearDown(self) -> None:
        self.source.refresh_on_game_build = False

    def store(self, **overrides: Any) -> ReferenceStore:
        settings = make_settings(self.root, **overrides)
        self.settings = settings
        return ReferenceStore(settings, [self.source], clock=self.clock, logger=self.log)

    def test_being_told_a_build_writes_it_down(self) -> None:
        store = self.store()
        store.note_game_build(205780)
        path = last_build_path(store.settings)
        self.assertTrue(path.is_file(), f"nothing at {LAST_BUILD_FILENAME}")
        said = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(205780, said["game_build"])
        self.assertTrue(said["seen_at"], "and when it was seen")

    def test_a_fresh_store_reads_it_back(self) -> None:
        """Which is what a restart is: the same folders, a new process."""
        store = self.store()
        store.note_game_build(205780)
        self.assertEqual(205780, read_last_build(store.settings))
        self.assertEqual(205780, self.store().last_build_seen)

    def test_a_machine_that_has_never_seen_one_says_so(self) -> None:
        self.assertIsNone(self.store().last_build_seen)

    def test_a_file_that_cannot_be_read_is_not_a_build(self) -> None:
        store = self.store()
        path = last_build_path(store.settings)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not json", encoding="utf-8")
        self.assertIsNone(read_last_build(store.settings))


class NothingIsDueForABuildThatNeverMovedTests(unittest.TestCase):
    """The truth the owner asked for: restarted with the same build, due=0."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock()
        self.source = FakeSource()
        self.source.refresh_on_game_build = True
        self.log = logging.getLogger("gw2api.reference")
        self.settings = make_settings(self.root, cadence_days={"estreya": 7})

    def tearDown(self) -> None:
        self.source.refresh_on_game_build = False

    def store(self) -> ReferenceStore:
        return ReferenceStore(self.settings, [self.source], clock=self.clock, logger=self.log)

    def test_a_copy_taken_by_hand_carries_the_build_this_machine_last_saw(self) -> None:
        """A refresh run by the owner never asks the API for the build.  The
        copy it adopts used to be written down with no build at all, and read
        as out of date every hour for ever afterwards."""
        first = self.store()
        first.note_game_build(205780)                   # the job, an hour ago

        by_hand = self.store()                          # a refresh run by hand
        self.assertIsNone(by_hand.game_build, "nobody asked the API")
        by_hand.refresh("estreya", force=True)
        entry = by_hand.manifest.get("estreya")
        assert entry is not None
        self.assertEqual(205780, entry.game_build)

    def test_a_restart_with_the_same_build_leaves_nothing_due(self) -> None:
        first = self.store()
        first.note_game_build(205780)
        first.refresh("estreya")

        restarted = self.store()                        # a new process, same folders
        restarted.note_game_build(205780)               # the same build, still
        self.assertEqual([], [name for name, _ in restarted.what_is_due()],
                         "a restart is not a game update")

    def test_a_copy_with_no_build_at_all_is_left_to_its_own_clock(self) -> None:
        """The state wiki-spots was in: adopted before the build was written
        down anywhere, and re-pulled every hour because of it."""
        store = self.store()
        store.refresh("estreya")                        # adopted knowing no build
        entry = store.manifest.get("estreya")
        assert entry is not None
        self.assertIsNone(entry.game_build)

        later = self.store()
        later.note_game_build(205780)
        due, why = later.is_due("estreya")
        self.assertFalse(due, why)
        self.assertIn("refreshed every 7", why, "its own clock, not the build")

    def test_a_build_that_really_did_change_is_still_a_reason(self) -> None:
        """Quieting the wrong thing is how a real update goes unnoticed."""
        store = self.store()
        store.note_game_build(205780)
        store.refresh("estreya")
        store.note_game_build(205900)
        due, why = store.is_due("estreya")
        self.assertTrue(due, why)
        self.assertIn("game build changed 205780 -> 205900", why)

    def test_and_so_is_a_build_nobody_here_has_ever_seen(self) -> None:
        store = self.store()
        store.refresh("estreya")                        # no build written down at all
        Path(last_build_path(self.settings)).unlink(missing_ok=True)
        fresh = self.store()
        fresh.game_build = 205900
        due, why = fresh.is_due("estreya")
        self.assertTrue(due, why)
        self.assertIn("game build changed None -> 205900", why)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
