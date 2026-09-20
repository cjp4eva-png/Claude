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
        # Counted from the seed rather than written down here, so adding one
        # never breaks a test about a rule that has nothing to do with how many.
        from compass.projects.earned import SEED

        table = EarnedTable.seeded()
        table.refresh_from_walk([])
        self.assertEqual(len(SEED), len(table.rows),
                         "the seeds are put there for him to confirm, not by a walk")

    def test_a_new_gap_gets_a_row_marked_as_the_walk_s(self) -> None:
        table = EarnedTable.seeded()
        added, _ = table.refresh_from_walk(["A New Gap"])
        self.assertEqual(1, added)
        self.assertTrue(table.by_item("A New Gap").from_walk)

    def test_a_bad_run_cannot_leave_its_guesses_behind(self) -> None:
        # What actually happened: a walk against a truncated dataset wrote 40 rows.
        from compass.projects.earned import SEED

        bad_run = [f"Guess {i}" for i in range(40)]
        table = EarnedTable.seeded()
        table.refresh_from_walk(bad_run)
        self.assertEqual(len(SEED) + 40, len(table.rows))
        table.refresh_from_walk([])            # a good run finds none of them
        self.assertEqual(len(SEED), len(table.rows), "only the seeds are left")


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
             "wardrobe", "mysticcrafting", "legendaries")}}), encoding="utf-8")
        stale = _stale_walk_sources(settings)
        self.assertEqual([("wiki-requirements", "a refresh is part-way through writing it")], stale)

    def test_a_stale_source_stops_the_walk(self) -> None:
        from compass.cli import _stale_walk_sources
        root = temp_root()
        settings = mock.Mock()
        settings.reference.directory = str(root)
        entries = {name: {"status": "current"} for name in
                   ("wiki-requirements", "api-items", "api-achievements", "api-minis", "api-skins",
                    "wardrobe", "mysticcrafting", "legendaries")}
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


class TheWikiFillsTheBlanksTests(unittest.TestCase):
    """A row nobody has filled in should not be blank when the wiki can speak.

    The walk adds a row when nothing structured says where a thing comes from.
    The wiki often says so in prose, and that sentence belongs on the row, so
    that opening the file to confirm one shows the wiki's own answer rather than
    an empty line.
    """

    def test_a_plan_line_shows_the_sentence_instead_of_a_bare_check_in_game(self) -> None:
        from compass.graph.model import Step
        from compass.projects import Earned, EarnedTable, PlanBuilder, Plan, Project
        from tests.test_projects_review import a_graph
        builder = PlanBuilder(graph=a_graph(),
                              earned=EarnedTable([Earned(item="Mordrem Bloom", from_walk=True)]),
                              acquisition_text={"Mordrem Bloom": "Rewards for successful event completion"})
        step = Step("unknown", 99, "Mordrem Bloom", 1, None, "unknown", "nothing says where this comes from")
        line = builder._line(step, Plan(project=Project(name="x")))
        # "the wiki says:" was taken off the rows in block 11's section 7: a
        # row says what to do, not which source said it.
        self.assertNotIn("the wiki says:", line.how)
        self.assertNotIn("check in game", line.how.split(";")[0],
                         "the sentence stands in front of the fallback")
        self.assertIn("successful event completion", line.how)

    def test_a_row_the_owner_filled_in_keeps_his_words(self) -> None:
        from compass.graph.model import Step
        from compass.projects import Earned, EarnedTable, PlanBuilder, Plan, Project
        from tests.test_projects_review import a_graph
        builder = PlanBuilder(graph=a_graph(),
                              earned=EarnedTable([Earned(item="Gift of Battle",
                                                         activity="the WvW reward track",
                                                         confirmed=True)]),
                              acquisition_text={"Gift of Battle": "something the wiki says"})
        step = Step("unknown", 99, "Gift of Battle", 1, None, "unknown", "nothing says where this comes from")
        line = builder._line(step, Plan(project=Project(name="x")))
        self.assertIn("the WvW reward track", line.how)
        self.assertNotIn("something the wiki says", line.how)
