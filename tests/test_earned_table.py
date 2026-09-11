"""The earned-by-playing table: whose rows last, and whose do not."""

from __future__ import annotations

import json
import unittest
from unittest import mock

from compass.projects import Earned, EarnedTable

from tests.compass_support import temp_root


class WhoseRowLastsTests(unittest.TestCase):
    def test_a_row_the_walk_added_goes_when_its_gap_goes(self) -> None:
        table = EarnedTable([Earned(item="Crimson Assassin Token", activity="", from_walk=True)])
        added, dropped = table.refresh_from_walk([])
        self.assertEqual((0, 1), (added, dropped))
        self.assertEqual([], table.rows)

    def test_a_row_the_walk_added_stays_while_its_gap_stays(self) -> None:
        table = EarnedTable([Earned(item="Mordrem Bloom", activity="", from_walk=True)])
        added, dropped = table.refresh_from_walk(["Mordrem Bloom"])
        self.assertEqual((0, 0), (added, dropped))
        self.assertEqual(1, len(table.rows))

    def test_a_row_the_owner_confirmed_is_permanent(self) -> None:
        table = EarnedTable([Earned(item="Gift of Battle", activity="a reward track",
                                    from_walk=True, confirmed=True)])
        table.refresh_from_walk([])
        self.assertEqual(1, len(table.rows), "once he has confirmed it, it is his row")

    def test_a_row_the_owner_wrote_is_permanent(self) -> None:
        table = EarnedTable([Earned(item="Something He Added", activity="playing", from_walk=False)])
        table.refresh_from_walk([])
        self.assertEqual(1, len(table.rows))

    def test_the_seeds_survive_a_walk_that_resolves_them(self) -> None:
        table = EarnedTable.seeded()
        table.refresh_from_walk([])
        self.assertEqual(2, len(table.rows), "the seeds are put there for him to confirm, not by a walk")

    def test_a_new_gap_gets_a_row_marked_as_the_walk_s(self) -> None:
        table = EarnedTable.seeded()
        added, _ = table.refresh_from_walk(["A New Gap"])
        self.assertEqual(1, added)
        self.assertTrue(table.by_item("A New Gap").from_walk)

    def test_a_bad_run_cannot_leave_its_guesses_behind(self) -> None:
        # What actually happened: a walk against a truncated dataset wrote 40 rows.
        bad_run = [f"Guess {i}" for i in range(40)]
        table = EarnedTable.seeded()
        table.refresh_from_walk(bad_run)
        self.assertEqual(42, len(table.rows))
        table.refresh_from_walk([])            # a good run finds none of them
        self.assertEqual(2, len(table.rows), "only the seeds are left")


class GiftOfExplorationTests(unittest.TestCase):
    def test_one_world_completion_gives_two(self) -> None:
        row = EarnedTable.seeded().by_item("Gift of Exploration")
        self.assertEqual(2, row.gives, "one completion gives two, which is what a first-gen needs")
        self.assertEqual(40.0, row.hours)
        self.assertIn("One completion, not two", row.note)


class RoundTripTests(unittest.TestCase):
    def test_the_walk_flag_survives_the_file(self) -> None:
        root = temp_root()
        table = EarnedTable([Earned(item="X", activity="", from_walk=True),
                             Earned(item="Y", activity="playing", from_walk=False)])
        table.save(root)
        again = EarnedTable.load(root)
        self.assertTrue(again.by_item("X").from_walk)
        self.assertFalse(again.by_item("Y").from_walk)

    def test_a_file_written_before_the_flag_existed_reads_as_the_owners(self) -> None:
        root = temp_root()
        path = EarnedTable.path(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"rows": [{"item": "Old Row", "activity": "playing"}]}), encoding="utf-8")
        table = EarnedTable.load(root)
        self.assertFalse(table.by_item("Old Row").from_walk)
        self.assertTrue(table.by_item("Old Row").permanent, "an old row is never thrown away by a walk")


class StaleSourceGuardTests(unittest.TestCase):
    def test_a_source_mid_refresh_stops_the_walk(self) -> None:
        from compass.cli import _stale_walk_sources
        root = temp_root()
        settings = mock.Mock()
        settings.reference.directory = str(root)
        (root / "wiki-requirements" / "staging").mkdir(parents=True)
        (root / "wiki-requirements" / "staging" / "progress.json").write_text("{}", encoding="utf-8")
        (root / "manifest.json").write_text(json.dumps({"sources": {
            name: {"status": "current"} for name in
            ("wiki-requirements", "api-items", "api-achievements", "api-minis", "api-skins",
             "wardrobe", "mysticcrafting", "gw2efficiency-legendaries")}}), encoding="utf-8")
        stale = _stale_walk_sources(settings)
        self.assertEqual([("wiki-requirements", "a refresh is part-way through writing it")], stale)

    def test_a_stale_source_stops_the_walk(self) -> None:
        from compass.cli import _stale_walk_sources
        root = temp_root()
        settings = mock.Mock()
        settings.reference.directory = str(root)
        entries = {name: {"status": "current"} for name in
                   ("wiki-requirements", "api-items", "api-achievements", "api-minis", "api-skins",
                    "wardrobe", "mysticcrafting", "gw2efficiency-legendaries")}
        entries["wardrobe"] = {"status": "stale"}
        (root / "manifest.json").write_text(json.dumps({"sources": entries}), encoding="utf-8")
        self.assertEqual([("wardrobe", "stale")], _stale_walk_sources(settings))

    def test_everything_current_lets_the_walk_run(self) -> None:
        from compass.cli import _stale_walk_sources, WALK_SOURCES
        root = temp_root()
        settings = mock.Mock()
        settings.reference.directory = str(root)
        (root / "manifest.json").write_text(json.dumps({"sources": {
            name: {"status": "current"} for name in WALK_SOURCES}}), encoding="utf-8")
        self.assertEqual([], _stale_walk_sources(settings))

    def test_a_source_never_loaded_stops_the_walk(self) -> None:
        from compass.cli import _stale_walk_sources
        root = temp_root()
        settings = mock.Mock()
        settings.reference.directory = str(root)
        (root / "manifest.json").write_text(json.dumps({"sources": {}}), encoding="utf-8")
        stale = _stale_walk_sources(settings)
        self.assertTrue(all(why == "never loaded" for _, why in stale))


if __name__ == "__main__":
    unittest.main()
