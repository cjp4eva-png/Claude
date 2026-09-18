"""(block 8, section 1) A trail is a record of his, so it travels like one.

Drawn on either PC, it reaches the other: a viewer journals it, DEDICATED-PC
folds the journal in and publishes his files again, and the viewer merges the
published master back.  Renamed on one, renamed on the other.  Deleted on one,
gone on the other - a tombstone travels, so it is not put back.

The same A/B pair block 3 built for his projects, with trails on it.
"""

from __future__ import annotations

import os
import unittest
from unittest import mock

from compass import records
from compass.trails import CLICKED, WALKED, Stop, Trail, Trails

from tests.test_the_two_pcs_merge import TwoPCs, clock

#: Sandswept Isles, and a line across it in continent pixels.
SANDSWEPT = 1271
POINTS = [[38000.0, 29000.0], [38200.0, 29100.0], [38500.0, 29050.0], [38900.0, 29300.0]]


class ATrailTravels(TwoPCs):

    # -- the two sides -------------------------------------------------------

    def a_trails(self) -> Trails:
        with self.as_a():
            return Trails(self.a_state)

    def b_trails(self) -> Trails:
        with self.as_b():
            return Trails(self.b_state)

    def draw_on_b(self, *, minutes: float = 1, name: str = "Ore run") -> Trail:
        with self.as_b(), mock.patch.object(records, "_now", clock(minutes)):
            store = Trails(self.b_state)
            return store.add(Trail(map_id=SANDSWEPT, name=name, points=list(POINTS),
                                   stops=[Stop(at=1, name="The rich vein", note="up the ramp"),
                                          Stop(at=3, name="Back to the waypoint")],
                                   loop=True, numbers=True, made_by=CLICKED))

    def both_ways(self, *, minutes: float = 2) -> None:
        """One turn of the crank: the viewer publishes, DEDICATED-PC merges and
        publishes, the viewer takes the master back."""
        self.refresh_b(minutes=minutes)
        self.merge_on_a(minutes=minutes)
        self.publish_owner()
        self.refresh_b(minutes=minutes)

    # -- the truth -----------------------------------------------------------

    def test_a_trail_saved_on_b_is_in_a_s_file_with_its_points_and_stops(self) -> None:
        drawn = self.draw_on_b(minutes=1)
        self.assertTrue(drawn.id, "a saved trail has an id")
        self.both_ways(minutes=2)

        theirs = self.a_trails().on_map(SANDSWEPT)
        self.assertEqual(1, len(theirs), "one trail, not two")
        trail = theirs[0]
        self.assertEqual("Ore run", trail.name)
        self.assertEqual(drawn.id, trail.id, "the same record, not a copy of it")
        self.assertEqual(POINTS, trail.points)
        self.assertEqual([{"at": 1, "name": "The rich vein", "note": "up the ramp"},
                          {"at": 3, "name": "Back to the waypoint", "note": ""}],
                         [s.to_dict() for s in trail.stops])
        self.assertTrue(trail.loop)
        self.assertTrue(trail.numbers)
        self.assertEqual(CLICKED, trail.made_by)
        self.assertEqual(self.b_machine, trail.changed_on, "the PC it was drawn on")

    def test_renamed_on_a_the_new_name_is_on_b(self) -> None:
        self.draw_on_b(minutes=1)
        self.both_ways(minutes=2)
        theirs = self.a_trails()
        with self.as_a(), mock.patch.object(records, "_now", clock(3)):
            theirs.rename(theirs.on_map(SANDSWEPT)[0].id, "Ore run, the short way")
        self.publish_owner()
        self.refresh_b(minutes=4)
        self.assertEqual(["Ore run, the short way"],
                         [t.name for t in self.b_trails().on_map(SANDSWEPT)])

    def test_deleted_on_a_it_is_gone_on_b_and_stays_gone(self) -> None:
        self.draw_on_b(minutes=1)
        self.both_ways(minutes=2)
        theirs = self.a_trails()
        gone = theirs.on_map(SANDSWEPT)[0]
        with self.as_a(), mock.patch.object(records, "_now", clock(3)):
            theirs.remove(gone.id)
        self.publish_owner()
        self.refresh_b(minutes=4)
        self.assertEqual([], self.b_trails().on_map(SANDSWEPT))

        # The tombstone is what keeps it gone: without one the viewer's own copy
        # would put it straight back at the next merge.
        stones = records.tombstones_in(records.read_payload(
            records.KINDS["trails"].path(self.b_state), "trails"))
        self.assertIn(gone.id, stones)
        self.both_ways(minutes=5)
        self.assertEqual([], self.b_trails().on_map(SANDSWEPT), "and it stays gone")

    def test_a_trail_drawn_on_each_pc_gives_two_trails_not_one(self) -> None:
        """Different names on different PCs: neither is the other's."""
        self.draw_on_b(minutes=1, name="Ore run")
        with self.as_a(), mock.patch.object(records, "_now", clock(1)):
            Trails(self.a_state).add(Trail(map_id=SANDSWEPT, name="The long way",
                                           points=list(POINTS), made_by=WALKED))
        self.both_ways(minutes=2)
        self.assertEqual(["The long way", "Ore run"],
                         [t.name for t in self.a_trails().on_map(SANDSWEPT)])
        self.assertEqual({"The long way", "Ore run"},
                         {t.name for t in self.b_trails().on_map(SANDSWEPT)})

    def test_the_viewer_writes_only_its_own_peer_folder(self) -> None:
        """Drawing a trail on the viewer must not touch DEDICATED-PC's files."""
        from tests.test_the_viewer import listing

        before = listing(self.mirror)
        self.draw_on_b(minutes=1)
        self.refresh_b(minutes=1)
        after = listing(self.mirror)
        self.assertEqual([f"peers/{self.b_machine}/changes.jsonl"],
                         sorted(set(after) - set(before)))
        self.assertEqual([], [k for k in set(after) & set(before) if after[k] != before[k]])

    def test_the_journal_line_names_the_trail(self) -> None:
        self.draw_on_b(minutes=1)
        lines = [l for l in records.read_journal(records.journal_path(self.settings))
                 if l["kind"] == "trails"]
        self.assertEqual(1, len(lines))
        self.assertEqual("trails/trails.json", lines[0]["file"])
        self.assertEqual(self.b_machine, lines[0]["changed_on"])
        self.assertEqual(SANDSWEPT, lines[0]["record"]["map_id"])


class WhatIsPublishedTests(unittest.TestCase):

    def test_the_trails_folder_is_one_of_his(self) -> None:
        from compass.published_parts import OWNER_FOLDERS

        self.assertIn("trails", OWNER_FOLDERS)

    def test_and_the_record_file_is_known_by_its_folder_and_name(self) -> None:
        self.assertEqual("trails", records.kind_of("state/trails/trails.json"))
        described = records.KINDS["trails"]
        self.assertEqual(("trails", "trails.json"), described.parts)
        self.assertEqual(("trails",), described.lists)
        self.assertEqual("your trails", described.what)

    def test_a_trail_with_no_id_yet_is_known_by_its_map_and_its_name(self) -> None:
        named = records.KINDS["trails"].named_by
        self.assertEqual("trail:1271:ore run", named({"map_id": 1271, "name": "Ore Run"}))
        self.assertNotEqual(named({"map_id": 1271, "name": "Ore Run"}),
                            named({"map_id": 15, "name": "Ore Run"}),
                            "the same name on another map is another trail")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
