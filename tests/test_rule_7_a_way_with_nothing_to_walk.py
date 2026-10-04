"""Block 48, (e) (the design chat's 331, his screenshot: "the way: 0 m, about 17 s - teleport to Harvest Den Waypoint"):
RULE 7 OF THE WAY'S LINE, in the line's words only.

RULE 7 - when the way's whole metres are 0 (every piece a teleport, or nothing to walk), the line opens "the way: about
<s> s - " without the metres; otherwise "the way: <m> m, about <s> s - " as today.  Overlay 9 builds the same into the
add-on's words.cpp way_line.  On made ways (the overlay-9 run's two made feeds among them) and made ground (never his).
"""

from __future__ import annotations

import inspect
import shutil
import unittest

from compass import route
from compass.routes import map_file
from compass.routes.network import build_map, write

from tests.compass_support import temp_root

RULE_7 = ('RULE 7 - when the way\'s whole metres are 0 (every piece a teleport, or nothing to walk), the line opens '
          '"the way: about <s> s - " without the metres; otherwise "the way: <m> m, about <s> s - " as today.')
DEN = "Harvest Den Waypoint [&BK4OAAA=]"


class TheLineTests(unittest.TestCase):
    def test_a_teleport_from_another_map(self) -> None:
        way = {"to": "Harvest Den Waypoint", "seconds": 17, "metres": 0, "near": [0, 0],
               "legs": [{"kind": "teleport", "waypoint": DEN, "waypoint_at": [0.0, 20.0, 1.0], "metres": 0,
                         "seconds": 17}]}
        self.assertEqual("the way: about 17 s - teleport to Harvest Den Waypoint", route.way_words(way))

    def test_a_teleport_then_a_walk_as_today(self) -> None:
        way = {"to": "the crab beach", "seconds": 26, "metres": 46, "near": [0, 0],
               "legs": [{"kind": "teleport", "waypoint": DEN, "waypoint_at": [0.0, 20.0, 1.0], "metres": 0,
                         "seconds": 18}, {"kind": "foot", "metres": 46, "seconds": 8}]}
        self.assertEqual("the way: 46 m, about 26 s - teleport to Harvest Den Waypoint, then 46 m on foot",
                         route.way_words(way))

    def test_nothing_to_walk_whatever_the_pieces(self) -> None:
        portal = {"to": "a made gate", "seconds": 3, "metres": 0,
                  "legs": [{"kind": "portal", "metres": 0, "seconds": 3}]}
        self.assertEqual("the way: about 3 s - through a portal", route.way_words(portal))
        long = {"to": "Harvest Den Waypoint", "seconds": 75, "metres": 0,
                "legs": [{"kind": "teleport", "waypoint": DEN, "metres": 0, "seconds": 75}]}
        self.assertEqual("the way: about 1 min - teleport to Harvest Den Waypoint", route.way_words(long),
                         "the seconds' words as today")

    def test_every_other_way_keeps_its_metres(self) -> None:
        self.assertEqual("the way: 1 m, about 1 s - 1 m on foot", route.way_words(
            {"metres": 1, "seconds": 1, "legs": [{"kind": "foot", "metres": 1, "seconds": 1}]}))
        self.assertEqual("the way: 155 m, about 26 s - 100 m on foot, then through a portal, then 50 m on foot",
                         route.way_words({"metres": 155, "seconds": 26, "legs": [
                             {"kind": "foot", "metres": 100}, {"kind": "portal", "metres": 5},
                             {"kind": "foot", "metres": 50}]}), "block 47's made way")
        self.assertEqual(route.YOU_ARE_THERE, route.way_words({"metres": 0, "seconds": 0, "legs": []}),
                         "a way of no leg is still 'you are there'")

    def test_the_rule_word_for_word_in_the_code(self) -> None:
        said = " ".join(inspect.getdoc(route.way_words).split())
        self.assertIn(RULE_7, said)


class TheWayFromAnotherMapTests(unittest.TestCase):
    """find_way and the feed's shape, as the window works them out: from another map to Harvest Den Waypoint itself."""

    def test_the_teleport_alone(self) -> None:
        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)
        den = {"id": 4014, "name": "Harvest Den Waypoint", "link": "[&BK4OAAA=]", "x": 0.0, "z": 0.0}
        built = build_map(1550, name="Lowland Shore", ground=[[(float(x), 5.0, 0.0) for x in range(-100, 101, 2)]],
                          rows=[("Babyrasta", 0.0, 1.0, 5.0, 0.0, 0)], waypoints=[den])
        write(map_file(root / "reference", 1550), built)
        network = route.Networks(root / "reference").get(1550)
        mine = route.his_waypoints(network)
        way = route.find_way(network, None, (0.0, 0.0, 5.0), to="Harvest Den Waypoint", mount=0, waypoints=mine,
                             another_map=True)
        feed = route.way_for_the_feed(way, None)
        self.assertEqual((0, 17), (feed["metres"], feed["seconds"]))
        self.assertEqual("the way: about 17 s - teleport to Harvest Den Waypoint", route.way_words(feed))
        on = route.find_way(network, None, (46.0, 0.0, 5.0), to="the crab beach", mount=0, waypoints=mine,
                            another_map=True)
        words = route.way_words(route.way_for_the_feed(on, None))
        self.assertTrue(words.startswith("the way: 46 m, about "), words)
        self.assertTrue(words.endswith(" - teleport to Harvest Den Waypoint, then 46 m on foot"), words)


if __name__ == "__main__":
    unittest.main()
