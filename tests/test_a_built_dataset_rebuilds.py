"""(10.2) A dataset Compass builds rebuilds when its builder changes.

Correction 9 rewrote the rules for the legendary list - 202 rows and 54
precursors became 201 and 171 - and the new list never reached the disk.  The
job re-read it an hour later for a game build, under the *old* code, found the
bytes unchanged, and the daily rule then said "not due for a day".  A clock
cannot know that our own code changed.

So a source that is built rather than fetched carries a builder version, every
copy records the version that made it, and a copy made by older code is due at
the next pass whatever the clocks say.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any

from gw2api.settings import Settings

from compass.manifest import Manifest
from compass.pipeline import Fetched, ReferenceSource, ReferenceStore, Validation

from tests.compass_support import FakeClock, make_settings, temp_root


class BuiltSource(ReferenceSource):
    """A source built out of other data, like the legendary list."""

    name = "estreya"                      # a real name, so the settings validate
    kind = "test"
    confidence = "curated"
    description = "built here"
    live_filename = "built.json"
    default_cadence_days = 7
    default_auto_adopt = True
    builder_version = 1

    def __init__(self) -> None:
        self.rows = list(range(10))
        self.builds = 0

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        self.builds += 1
        target = staging / self.live_filename
        # The point of the fixture: the same inputs give the same bytes, so
        # nothing but the builder version can make this come due.
        target.write_text(json.dumps({"rows": self.rows, "built_by": self.builder_version}),
                          encoding="utf-8")
        return Fetched(path=target, origin="built://here", upstream_version="1")

    def validate(self, path: Path) -> Validation:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Validation(counts={"rows": len(data["rows"])}, version="1")


class ABuiltDatasetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.clock = FakeClock()
        self.source = BuiltSource()

    def store(self, **overrides: Any) -> ReferenceStore:
        settings = make_settings(self.root, **overrides)
        return ReferenceStore(settings, [self.source], clock=self.clock)

    def test_the_copy_records_which_code_built_it(self) -> None:
        store = self.store()
        store.refresh("estreya")
        self.assertEqual(1, store.manifest.get("estreya").builder_version)

    def test_and_it_is_on_disk_for_the_next_run_to_read(self) -> None:
        store = self.store()
        store.refresh("estreya")
        again = Manifest.load(store.manifest.path).get("estreya")
        self.assertEqual(1, again.builder_version)

    def test_a_copy_built_by_older_code_is_due_whatever_the_clock_says(self) -> None:
        store = self.store()
        store.refresh("estreya")
        due, why = store.is_due("estreya")
        self.assertFalse(due, "just built, and the rules have not moved")

        self.source.builder_version = 2
        due, why = store.is_due("estreya")
        self.assertTrue(due)
        self.assertEqual("builder changed", why)

    def test_and_it_says_so_without_asking_the_upstream(self) -> None:
        """Our own code is not something you go and look up."""
        store = self.store()
        store.refresh("estreya")
        self.source.builder_version = 2
        _, _, looked = store.decide("estreya")
        self.assertFalse(looked)

    def test_the_rebuild_is_adopted_and_the_new_version_written_down(self) -> None:
        store = self.store()
        store.refresh("estreya")
        self.source.builder_version = 2
        self.source.rows = list(range(11))
        self.assertEqual("adopted", store.refresh("estreya").action)
        self.assertEqual(2, store.manifest.get("estreya").builder_version)
        self.assertFalse(store.is_due("estreya")[0], "and it stops being due")

    def test_even_when_the_bytes_come_out_the_same(self) -> None:
        """The case that bit: the job looked, the bytes matched, and the daily
        rule then held the old copy for a day."""
        store = self.store()
        store.refresh("estreya")
        built = self.source.builds
        self.source.builder_version = 2
        self.assertTrue(store.is_due("estreya")[0])
        outcome = store.refresh("estreya")
        self.assertEqual(built + 1, self.source.builds, "it really did build again")
        self.assertIn(outcome.action, ("adopted", "unchanged"))
        self.assertEqual(2, store.manifest.get("estreya").builder_version,
                         "and the copy on disk is now stamped with the new rules")

    def test_a_copy_from_before_the_idea_existed_is_due_too(self) -> None:
        """Every entry already on his disk has no builder version at all."""
        store = self.store()
        store.refresh("estreya")
        entry = store.manifest.get("estreya")
        entry.builder_version = None
        store.manifest.save()
        self.assertEqual((True, "builder changed"), store.is_due("estreya"))

    def test_a_source_that_is_merely_fetched_is_not_affected(self) -> None:
        """Nothing of ours decides what is in it, so there is nothing to stamp."""
        self.source.builder_version = 0
        store = self.store()
        store.refresh("estreya")
        self.assertIsNone(store.manifest.get("estreya").builder_version)
        self.assertFalse(store.is_due("estreya")[0])

    def test_a_builder_change_is_asked_before_the_clocks(self) -> None:
        """Ahead of the daily-after-an-update rule, which is what quieted it."""
        said = (Path(__file__).resolve().parent.parent / "compass" / "pipeline.py").read_text(
            encoding="utf-8")
        at = said.index("def decide(")
        body = said[at:said.index("\n    def ", at + 10)]
        self.assertLess(body.index("builder changed"), body.index("_daily_after_an_update"))
        self.assertLess(body.index("builder changed"), body.index("_build_change_due"))

    def test_the_status_screen_names_the_reason(self) -> None:
        store = self.store()
        store.refresh("estreya")
        row = next(r for r in store.status_rows() if r["source"] == "estreya")
        self.assertIsNone(row.get("due_reason"), "nothing to say while the rules match")

        self.source.builder_version = 2
        row = next(r for r in store.status_rows() if r["source"] == "estreya")
        self.assertTrue(row["due"])
        self.assertEqual("builder changed", row["due_reason"])

    def test_and_drawing_a_status_row_never_goes_near_the_network(self) -> None:
        """An ArenaNet source's own is_due asks the game for the build.  A
        status screen - and the health window that reads the same rows - must
        not make a request to draw a line."""
        said = (Path(__file__).resolve().parent.parent / "compass" / "pipeline.py").read_text(
            encoding="utf-8")
        at = said.index("def status_rows(")
        body = said[at:said.index("\n    # ---", at)]
        self.assertNotIn("self.is_due(", body)
        self.assertNotIn("self.decide(", body)


class TheLegendaryListSaysWhichRulesBuiltItTests(unittest.TestCase):
    def test_it_is_a_built_source_and_carries_a_version(self) -> None:
        from compass.sources.legendaries import LegendariesSource

        self.assertGreaterEqual(LegendariesSource.builder_version, 2,
                                "correction 9 changed how the list is built")

    def test_and_the_version_is_explained_where_it_is_set(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "sources"
                / "legendaries.py").read_text(encoding="utf-8")
        at = said.index("builder_version = ")
        before = said[max(0, at - 900):at]
        self.assertIn("correction 9", before.lower())

    def test_every_source_that_builds_rather_than_fetches_has_one(self) -> None:
        """So the next built dataset is not forgotten.

        A source that builds its file out of data already on this PC, rather
        than fetching it, must carry a builder version or a rule change waits
        for a clock again.
        """
        from compass.sources import all_sources

        sources = all_sources()
        self.assertGreater(len(sources), 10, "the registry must really be loaded")
        built = [s for s in sources if s.builds_from_local_data]
        # Block 44, section 2: his marker packs read, and the walked network built from them.
        self.assertEqual(["blish-packs", "routes", "legendaries", "maps-without-tiles"], [s.name for s in built],
                         "a new built dataset belongs in this list, with a builder version")
        for source in built:
            self.assertGreater(source.builder_version, 0, source.name)

    def test_and_the_legendary_list_is_the_one_that_says_so(self) -> None:
        from compass.sources.legendaries import LegendariesSource

        self.assertTrue(LegendariesSource.builds_from_local_data)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
