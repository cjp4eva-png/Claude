"""(block 8, section 1) The trails file itself: what it holds and what it refuses.

A trail is one line on one map, in continent pixels, in walking order.  Fewer
than two points is not a trail.  A colour is one of the window's own.  The file
is read whole or not at all, like every other file of his.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass import records
from compass.trails import (CLICKED, COLOURS, DEFAULT_COLOUR, FEWEST_POINTS, NOT_A_COLOUR,
                            NO_SUCH_TRAIL, TOO_SHORT, WALKED, Stop, Trail, Trails)

from tests.compass_support import temp_root

LINE = [[100.0, 100.0], [200.0, 100.0], [200.0, 200.0]]


class TheFileTests(unittest.TestCase):

    def setUp(self) -> None:
        self.root = temp_root()
        records._LOADED.clear()
        self.store = Trails(self.root / "state")

    def test_it_lives_beside_his_other_records(self) -> None:
        self.assertEqual(self.root / "state" / "trails" / "trails.json", self.store.path)

    def test_a_trail_he_saves_is_read_back_whole(self) -> None:
        self.store.add(Trail(map_id=1271, name="Ore run", points=list(LINE),
                             stops=[Stop(at=1, name="The vein", note="up the ramp")],
                             colour="amber", loop=True, numbers=False, made_by=WALKED))
        again = Trails(self.root / "state")
        trail = again.on_map(1271)[0]
        self.assertEqual("Ore run", trail.name)
        self.assertEqual(LINE, trail.points)
        self.assertEqual([{"at": 1, "name": "The vein", "note": "up the ramp"}],
                         [s.to_dict() for s in trail.stops])
        self.assertEqual("amber", trail.colour)
        self.assertTrue(trail.loop)
        self.assertFalse(trail.numbers)
        self.assertTrue(trail.shown)
        self.assertEqual(WALKED, trail.made_by)

    def test_the_file_says_whose_it_is(self) -> None:
        self.store.add(Trail(map_id=15, name="A line", points=list(LINE)))
        said = json.loads(self.store.path.read_text(encoding="utf-8"))
        self.assertIn("nothing Compass fetches ever adds one", said["what"])
        self.assertIn("no recorder job ever writes this file", said["what"])

    def test_every_trail_carries_the_three_stamps(self) -> None:
        self.store.add(Trail(map_id=15, name="A line", points=list(LINE)))
        row = json.loads(self.store.path.read_text(encoding="utf-8"))["trails"][0]
        for stamp in ("id", "changed_at", "changed_on"):
            self.assertTrue(row.get(stamp), f"a record carries {stamp}")


class WhatIsRefusedTests(unittest.TestCase):

    def setUp(self) -> None:
        self.root = temp_root()
        records._LOADED.clear()
        self.store = Trails(self.root / "state")

    def test_a_trail_of_one_point_is_not_a_trail(self) -> None:
        self.assertEqual(2, FEWEST_POINTS)
        with self.assertRaises(ValueError) as caught:
            self.store.add(Trail(map_id=15, name="A dot", points=[[10.0, 10.0]]))
        self.assertEqual(TOO_SHORT, str(caught.exception))
        self.assertFalse(self.store.path.exists(), "and nothing was written")

    def test_a_colour_the_window_does_not_draw_is_refused(self) -> None:
        with self.assertRaises(ValueError) as caught:
            self.store.add(Trail(map_id=15, name="A line", points=list(LINE), colour="puce"))
        self.assertEqual(NOT_A_COLOUR.format(colour="puce"), str(caught.exception))

    def test_renaming_something_that_is_not_here_says_so(self) -> None:
        with self.assertRaises(ValueError) as caught:
            self.store.rename("nosuchid", "A name")
        self.assertEqual(NO_SUCH_TRAIL, str(caught.exception))

    def test_a_file_written_by_a_stranger_is_read_as_far_as_it_makes_sense(self) -> None:
        """A stop past the end of the line would draw off the map."""
        self.store.path.parent.mkdir(parents=True, exist_ok=True)
        self.store.path.write_text(json.dumps({"trails": [
            {"id": "a", "map_id": 15, "name": "Odd", "points": [[1, 1], [2, 2]],
             "stops": [{"at": 0, "name": "here"}, {"at": 9, "name": "nowhere"}],
             "colour": "puce", "made_by": "teleported"},
            {"id": "b", "name": "no map at all", "points": [[1, 1], [2, 2]]},
        ]}), encoding="utf-8")
        store = Trails(self.root / "state")
        self.assertEqual(1, len(store.trails), "a trail with no map is not a trail")
        trail = store.trails[0]
        self.assertEqual([{"at": 0, "name": "here", "note": ""}],
                         [s.to_dict() for s in trail.stops])
        self.assertEqual(DEFAULT_COLOUR, trail.colour, "an unknown colour falls back")
        self.assertEqual(CLICKED, trail.made_by)


class WhatHeDoesToThemTests(unittest.TestCase):

    def setUp(self) -> None:
        self.root = temp_root()
        records._LOADED.clear()
        self.store = Trails(self.root / "state")
        self.trail = self.store.add(Trail(map_id=1271, name="Ore run", points=list(LINE)))

    def test_hiding_one_keeps_it(self) -> None:
        self.store.show(self.trail.id, False)
        again = Trails(self.root / "state").on_map(1271)[0]
        self.assertFalse(again.shown)
        self.assertEqual("Ore run", again.name)

    def test_renaming_one_keeps_its_id_and_its_line(self) -> None:
        self.store.rename(self.trail.id, "Ore run, the short way")
        again = Trails(self.root / "state").on_map(1271)[0]
        self.assertEqual(self.trail.id, again.id)
        self.assertEqual("Ore run, the short way", again.name)
        self.assertEqual(LINE, again.points)

    def test_drawing_it_again_keeps_its_id_and_its_place_in_the_list(self) -> None:
        self.store.add(Trail(map_id=1271, name="Second", points=list(LINE)))
        longer = list(LINE) + [[300.0, 200.0]]
        self.store.replace(self.trail.id, Trail(map_id=1271, name="Ore run", points=longer))
        again = Trails(self.root / "state").on_map(1271)
        self.assertEqual(["Ore run", "Second"], [t.name for t in again])
        self.assertEqual(self.trail.id, again[0].id)
        self.assertEqual(longer, again[0].points)

    def test_deleting_one_leaves_a_tombstone_so_it_does_not_come_back(self) -> None:
        self.store.remove(self.trail.id)
        self.assertEqual([], Trails(self.root / "state").on_map(1271))
        stones = records.tombstones_in(records.read_payload(self.store.path, "trails"))
        self.assertIn(self.trail.id, stones)

    def test_a_trail_he_did_not_name_is_named_after_its_map(self) -> None:
        made = self.store.add(Trail(map_id=1271, points=list(LINE)))
        self.assertEqual("Trail 2 on map 1271", made.name)
        self.assertEqual("Trail 3 on Sandswept Isles",
                         self.store.a_name_for(1271, "Sandswept Isles"))

    def test_the_colours_are_the_window_s_own_and_teal_is_the_first(self) -> None:
        self.assertEqual("teal", DEFAULT_COLOUR)
        self.assertEqual("teal", COLOURS[0])
        css = (Path(__file__).resolve().parent.parent / "compass" / "web" / "tokens.css").read_text(
            encoding="utf-8")
        for colour in COLOURS:
            self.assertIn(f"--trail-{colour}:", css, f"{colour} needs a token")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
