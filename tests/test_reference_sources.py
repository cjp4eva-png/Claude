"""The three file-backed sources and the comment-tolerant JSON reader.

Spec §7 cases: 3 (Estreya JSON with ``//`` comments parses), 4 (Mystic
Crafting row counts match what the manifest records), plus the file lookup
and the human-readable diffs.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from gw2api.settings import KNOWN_REFERENCE_SOURCES

from compass import jsonc
from compass.pipeline import ReferenceStore
from compass.sources import all_sources, source_names
from compass.sources.estreya import EstreyaEventsSource
from compass.sources.mysticcrafting import MysticCraftingSource
from compass.sources.wardrobe import WardrobeAnalyserSource

from tests.compass_support import (
    FakeClock, make_settings, temp_root, write_estreya, write_mystic_db, write_wardrobe,
)


def no_floors(source_class):
    """The real floors are sized for the real datasets; tests use tiny ones."""
    return mock.patch.object(source_class, "floors", {})


class JsoncTests(unittest.TestCase):
    def test_plain_json_is_untouched(self) -> None:
        self.assertEqual({"a": 1}, jsonc.loads('{"a": 1}'))

    def test_line_comments_are_stripped(self) -> None:                       # case 3
        text = '// header\n{\n  "a": 1, // trailing\n  "b": "x"\n}\n'
        self.assertEqual({"a": 1, "b": "x"}, jsonc.loads(text))

    def test_block_comments_are_stripped(self) -> None:
        self.assertEqual({"a": 1}, jsonc.loads('/* top */ {"a": /* mid */ 1}'))

    def test_slashes_inside_strings_survive(self) -> None:
        text = '{"wiki": "https://wiki.guildwars2.com/wiki/Meta", "note": "a // b"}'
        self.assertEqual("https://wiki.guildwars2.com/wiki/Meta", jsonc.loads(text)["wiki"])
        self.assertEqual("a // b", jsonc.loads("// c\n" + text)["note"])

    def test_a_byte_order_mark_is_tolerated(self) -> None:
        self.assertEqual({"a": 1}, jsonc.loads('﻿{"a": 1}'))


class RegistryTests(unittest.TestCase):
    def test_registered_sources_match_the_documented_settings(self) -> None:
        self.assertEqual(sorted(KNOWN_REFERENCE_SOURCES), sorted(source_names()))

    def test_every_source_declares_what_the_status_screen_needs(self) -> None:
        for source in all_sources(client_provider=lambda: None):
            with self.subTest(source=source.name):
                self.assertTrue(source.description)
                self.assertTrue(source.live_filename)
                self.assertIn(source.confidence, ("confirmed", "curated", "estimated"))
                self.assertIn(source.group, ("curated", "web", "api"))


class LocateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.nas = self.root / "nas"
        self.nas.mkdir()

    def test_missing_folder_names_the_setting_to_fix(self) -> None:
        with self.assertRaises(FileNotFoundError) as caught:
            EstreyaEventsSource().locate(self.root / "unplugged")
        self.assertIn("reference.local_files_directory", str(caught.exception))

    def test_missing_file_names_what_it_looked_for_and_where(self) -> None:
        with self.assertRaises(FileNotFoundError) as caught:
            MysticCraftingSource().locate(self.nas)
        self.assertIn("mysticcrafting-data.db", str(caught.exception))
        self.assertIn(str(self.nas), str(caught.exception))

    def test_the_newest_matching_file_wins(self) -> None:
        old = write_estreya(self.nas / "gw2-event-schedule-CURRENT-v3.2.0.json", ["a"] * 1, version="3.2.0")
        new = write_estreya(self.nas / "gw2-event-schedule-CURRENT-v3.3.0.json", ["a"] * 1, version="3.3.0")
        import os
        os.utime(old, (1_600_000_000, 1_600_000_000))
        os.utime(new, (1_700_000_000, 1_700_000_000))
        self.assertEqual(new, EstreyaEventsSource().locate(self.nas))


class MysticCraftingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.nas = self.root / "nas"

    def test_counts_are_recorded_exactly(self) -> None:                       # case 4
        write_mystic_db(self.nas / "mysticcrafting-data.db", vendors=7, recipes=5, forge=3, items=9, historical=2)
        with no_floors(MysticCraftingSource):
            store = ReferenceStore(make_settings(self.root), [MysticCraftingSource()], clock=FakeClock())
            outcome = store.refresh("mysticcrafting")
        self.assertEqual("adopted", outcome.action, outcome.message)
        counts = store.manifest.get("mysticcrafting").record_counts
        self.assertEqual(7, counts["Vendor"])
        self.assertEqual(5, counts["VendorCurrent"])
        self.assertEqual(5, counts["Recipe"])
        self.assertEqual(3, counts["MysticForgeRecipe"])
        self.assertEqual(9, counts["Item"])
        self.assertEqual(1, counts["PurchaseCapRows"])
        self.assertTrue(store.manifest.get("mysticcrafting").upstream_version.startswith("file dated "))

    def test_a_file_that_is_not_a_database_is_rejected(self) -> None:
        (self.nas).mkdir()
        (self.nas / "mysticcrafting-data.db").write_text("hello", encoding="utf-8")
        store = ReferenceStore(make_settings(self.root), [MysticCraftingSource()], clock=FakeClock())
        outcome = store.refresh("mysticcrafting")
        self.assertEqual("rejected", outcome.action)
        self.assertFalse(store.live_path(MysticCraftingSource()).exists())

    def test_missing_tables_are_named(self) -> None:
        import sqlite3
        self.nas.mkdir()
        conn = sqlite3.connect(self.nas / "mysticcrafting-data.db")
        conn.execute("CREATE TABLE Vendor (Id INTEGER, Name TEXT, IsHistorical INTEGER)")
        conn.commit()
        conn.close()
        with no_floors(MysticCraftingSource):
            validation = MysticCraftingSource().validate(self.nas / "mysticcrafting-data.db")
        self.assertFalse(validation.ok)
        self.assertIn("Recipe", validation.problems[0])

    def test_the_real_floors_refuse_a_toy_database(self) -> None:
        # Without the floors a first load has nothing to compare against.
        write_mystic_db(self.nas / "mysticcrafting-data.db")
        validation = MysticCraftingSource().validate(self.nas / "mysticcrafting-data.db")
        self.assertFalse(validation.ok)
        self.assertTrue(any("Vendor" in p for p in validation.problems))

    def test_validation_never_writes_next_to_the_database(self) -> None:
        path = write_mystic_db(self.nas / "mysticcrafting-data.db")
        with no_floors(MysticCraftingSource):
            MysticCraftingSource().validate(path)
        self.assertEqual({"mysticcrafting-data.db"}, {p.name for p in self.nas.iterdir()})

    def test_diff_samples_vendor_changes(self) -> None:
        old = write_mystic_db(self.root / "old.db", vendors=3)
        new = write_mystic_db(self.root / "new.db", vendors=5)
        lines = MysticCraftingSource().diff(old, new)
        self.assertEqual(1, len(lines))
        self.assertIn("vendors added: 2", lines[0])
        self.assertIn("Vendor 3", lines[0])


class WardrobeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.nas = self.root / "nas"

    def test_counts_include_the_gwu_pool(self) -> None:
        write_wardrobe(self.nas / "wardrobe-unlock-analyser-content.json", list(range(10)))
        with no_floors(WardrobeAnalyserSource):
            store = ReferenceStore(make_settings(self.root), [WardrobeAnalyserSource()], clock=FakeClock())
            outcome = store.refresh("wardrobe")
        self.assertEqual("adopted", outcome.action, outcome.message)
        counts = outcome.counts
        self.assertEqual(10, counts["records"])
        self.assertEqual(5, counts["gwu"])
        self.assertEqual(3, counts["vendors"])
        self.assertEqual(1, counts["categories"])

    def test_wrong_shape_is_rejected(self) -> None:
        self.nas.mkdir()
        (self.nas / "wardrobe-unlock-analyser-content.json").write_text('{"items": "nope"}', encoding="utf-8")
        validation = WardrobeAnalyserSource().validate(self.nas / "wardrobe-unlock-analyser-content.json")
        self.assertFalse(validation.ok)

    def test_diff_samples_added_and_removed_records(self) -> None:
        old = write_wardrobe(self.root / "old.json", [1, 2, 3])
        new = write_wardrobe(self.root / "new.json", [2, 3, 4, 5])
        lines = WardrobeAnalyserSource().diff(old, new)
        self.assertTrue(any("added: 2" in l and "Skin 4" in l for l in lines))
        self.assertTrue(any("removed: 1" in l and "Skin 1" in l for l in lines))


class EstreyaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.nas = self.root / "nas"

    def test_a_schedule_with_comments_loads_and_records_its_version(self) -> None:   # case 3
        write_estreya(self.nas / "gw2-event-schedule-CURRENT-v3.3.0.json",
                      [f"e{i}" for i in range(6)], version="3.3.0", comments=True)
        with no_floors(EstreyaEventsSource):
            store = ReferenceStore(make_settings(self.root), [EstreyaEventsSource()], clock=FakeClock())
            outcome = store.refresh("estreya")
        self.assertEqual("adopted", outcome.action, outcome.message)
        entry = store.manifest.get("estreya")
        self.assertEqual("3.3.0", entry.upstream_version)
        self.assertEqual(6, entry.record_counts["events"])
        self.assertEqual(3, entry.record_counts["with_waypoint"])
        self.assertEqual(2, entry.record_counts["with_api_code"])
        # The live copy is the file as delivered, comments and all.
        self.assertIn("//", store.live_path(EstreyaEventsSource()).read_text(encoding="utf-8"))

    def test_diff_reports_event_and_version_changes(self) -> None:
        old = write_estreya(self.root / "old.json", ["a", "b"], version="3.2.0")
        new = write_estreya(self.root / "new.json", ["b", "c"], version="3.3.0")
        lines = EstreyaEventsSource().diff(old, new)
        self.assertTrue(any("added: 1" in l and "Event c" in l for l in lines))
        self.assertTrue(any("removed: 1" in l and "Event a" in l for l in lines))
        self.assertIn("version: 3.2.0 -> 3.3.0", lines)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
