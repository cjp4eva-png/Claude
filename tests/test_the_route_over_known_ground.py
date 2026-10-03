"""Block 44, section 3 (his 263, 264, 265, 267, 268; the route facts' parts 2 and 3): THE ROUTE AND THE FEED'S WAY.

From his place to the needle's target, the cheapest in seconds over the map's walked network: a foot or mount leg at
his own speed for the mount he is on, a zipline at its kind's speed, a teleport only when it saves 30 seconds or more
and only to a waypoint of his, an air leg where he or the target stands off the known ground; the feed's "way" in the
shape shared word for word with the add-on's overlay 5, its words the add-on's own.  On made networks (never his).
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import os
import time
import unittest
from pathlib import Path

from compass import route
from compass.route import (FOOT_MPS, TELEPORT_OTHER_MAP_S, TELEPORT_S, Network, Networks, find_way, his_waypoints,
                           leg_words, speed_of, way_for_the_feed, way_words, whole)
from compass.routes import map_file
from compass.routes.network import build_map, write

from tests.compass_support import temp_root

MAP = 1550
WAYPOINT = {"id": 4014, "name": "Made Waypoint", "link": "[&BK4OAAA=]", "x": 1000.0, "z": 0.0}


def a_line(x0: float, x1: float, *, z: float = 0.0, height: float = 5.0) -> list[tuple[float, float, float]]:
    """A ground trail's section along x, a point every 2 m: (x, height, z)."""
    step = 2.0 if x1 >= x0 else -2.0
    count = int(abs(x1 - x0) / 2.0)
    return [(x0 + step * k, height, z) for k in range(count + 1)]


def a_row(second: int, x: float, z: float, y: float = 5.0, mount: int = 0) -> tuple:
    return ("Babyrasta", float(second), x, y, z, mount)


def a_network(root: Path, *, ground=None, waypoints=(WAYPOINT,), rows=(a_row(0, 995.0, 0.0),), links=(), saved=(),
              markers=(), map_id: int = MAP) -> Network:
    """A made map written where the route reads it: by default a straight trail from x 0 to x 1000 and a waypoint at
    its end, which a position of his reached (5 m from it)."""
    built = build_map(map_id, name="Made Shore", ground=ground if ground is not None else [a_line(0, 1000)],
                      links=links, rows=list(rows), waypoints=waypoints, saved=saved, markers=markers)
    path = map_file(root / "reference", map_id)
    write(path, built)
    return Network(path.read_bytes())


def kinds(way) -> list[str]:  # noqa: ANN001
    return [leg.kind for leg in way.legs]


class TheCheapestInSecondsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.network = a_network(self.root)
        self.mine = his_waypoints(self.network)

    def way(self, x: float, *, z: float = 0.0, mount: int = 0, to=(1000.0, 0.0, None), mine=None):  # noqa: ANN001
        return find_way(self.network, (x, z, 5.0), to, to="Made Waypoint", mount=mount,
                        waypoints=self.mine if mine is None else mine)

    def test_along_the_known_ground_at_his_own_speed(self) -> None:
        way = self.way(940.0)
        self.assertEqual(["foot"], kinds(way))
        self.assertAlmostEqual(60.0, way.metres, delta=0.01)
        self.assertAlmostEqual(60.0 / FOOT_MPS, way.seconds, delta=0.01)
        leg = way.legs[0]
        self.assertEqual((940.0, 0.0, 5.0), leg.points[0])
        self.assertEqual((1000.0, 0.0, 5.0), leg.points[-1])
        self.assertTrue(all(math.dist(p, q) <= 2.01 for p, q in zip(leg.points, leg.points[1:])),
                        "a point every 2 m")

    def test_a_teleport_only_when_it_saves_30_seconds_his_267(self) -> None:
        near = self.way(750.0)                                  # 250 m: 36.9 s on foot, the teleport saves 27.9 s
        self.assertEqual(["foot"], kinds(near))
        self.assertAlmostEqual(250.0 / FOOT_MPS - TELEPORT_S, near.without_teleport_s - TELEPORT_S, delta=0.01)
        far = self.way(700.0)                                   # 300 m: 44.3 s on foot, the teleport saves 35.3 s
        self.assertEqual(["teleport"], kinds(far))
        leg = far.legs[0]
        self.assertEqual((TELEPORT_S, 0.0, "Made Waypoint [&BK4OAAA=]"), (leg.seconds, leg.metres, leg.waypoint))
        self.assertEqual((1000.0, 0.0, 5.0), leg.waypoint_at)
        self.assertAlmostEqual(300.0 / FOOT_MPS, far.without_teleport_s, delta=0.01)

    def test_only_to_a_waypoint_of_his(self) -> None:
        network = a_network(self.root, rows=[a_row(0, 400.0, 0.0)])             # nowhere near the waypoint
        self.assertEqual([], his_waypoints(network))
        self.assertEqual(["Made Waypoint"], [w["name"] for w in his_waypoints(network, every=True)],
                         "every waypoint of a map he marked \"every waypoint here is yours\"")
        self.assertEqual(["Made Waypoint"], [w["name"] for w in his_waypoints(
            network, near_him=lambda x, z: math.hypot(x - 1000.0, z) <= 30.0)], "reached since the network was built")
        walk = find_way(network, (0.0, 0.0, 5.0), (1000.0, 0.0, None), to="t", waypoints=his_waypoints(network))
        self.assertEqual(["foot"], kinds(walk))
        jump = find_way(network, (0.0, 0.0, 5.0), (1000.0, 0.0, None), to="t",
                        waypoints=his_waypoints(network, every=True))
        self.assertEqual(["teleport"], kinds(jump))

    def test_on_a_flying_mount_one_air_leg_straight_to_the_target_at_its_own_speed(self) -> None:
        # Block 45, 1(f) (his 289): on the skyscale or the griffon the way is the dashed line in the game, never the
        # ground - from 2 October's skyscale row block 44 sent "15 m in the air, then 291 m on Skyscale".
        way = self.way(700.0, z=40.0, mount=8, to=(900.0, 0.0, 5.0), mine=())
        self.assertEqual(["air"], kinds(way))
        air = way.legs[0]
        self.assertEqual([(700.0, 40.0, 5.0), (900.0, 0.0, 5.0)], air.points, "the two ends only")
        self.assertAlmostEqual(math.hypot(200.0, 40.0), air.metres, delta=0.01)
        self.assertAlmostEqual(math.hypot(200.0, 40.0) / speed_of(8), air.seconds, delta=0.01)
        griffon = self.way(700.0, z=40.0, mount=2, to=(900.0, 0.0, 5.0), mine=())
        self.assertEqual(["air"], kinds(griffon))
        self.assertAlmostEqual(math.hypot(200.0, 40.0) / speed_of(2), griffon.seconds, delta=0.01)
        # Its height too: from 60 m above the trail, the straight line down to the target.
        high = find_way(self.network, (800.0, 0.0, 65.0), (900.0, 0.0, 5.0), to="t", mount=8)
        self.assertEqual(["air"], kinds(high))
        self.assertAlmostEqual(math.hypot(100.0, 60.0), high.metres, delta=0.01)

    def test_a_flyers_teleport_as_for_every_way_then_one_air_leg(self) -> None:
        far = self.way(0.0, mount=8, to=(990.0, 0.0, None))          # 990 m: 63 s on the skyscale; teleport 9 s + 10 m
        self.assertEqual(["teleport", "air"], kinds(far))
        self.assertEqual([(1000.0, 0.0, 5.0), (990.0, 0.0, 5.0)], far.legs[1].points)
        near = self.way(600.0, mount=8, to=(990.0, 0.0, None))       # 390 m: 25 s - a teleport saves under 30 s
        self.assertEqual(["air"], kinds(near))
        other = find_way(self.network, None, (900.0, 0.0, None), to="t", mount=8, waypoints=self.mine,
                         another_map=True)
        self.assertEqual(["teleport", "air"], kinds(other))
        self.assertEqual(TELEPORT_OTHER_MAP_S, other.legs[0].seconds)
        self.assertAlmostEqual(100.0 / speed_of(8), other.legs[1].seconds, delta=0.01)

    def test_on_a_mount_at_its_own_speed_and_a_mount_without_a_row_at_the_foot_speed(self) -> None:
        way = self.way(700.0, mount=4)                          # the skimmer: 300 m in 14.3 s, no teleport
        self.assertEqual(["mount"], kinds(way))
        self.assertEqual("Skimmer", way.legs[0].mount)
        self.assertAlmostEqual(300.0 / 20.93, way.seconds, delta=0.01)
        self.assertEqual(FOOT_MPS, speed_of(5), "the raptor: no row of his - the foot speed")
        self.assertEqual((15.64, 30.54, 16.38), (speed_of(8), speed_of(6), speed_of(7)))

    def test_from_another_map_a_teleport_first(self) -> None:
        way = find_way(self.network, None, (900.0, 0.0, None), to="t", waypoints=self.mine, another_map=True)
        self.assertEqual(["teleport", "foot"], kinds(way))
        self.assertEqual(TELEPORT_OTHER_MAP_S, way.legs[0].seconds)
        self.assertAlmostEqual(100.0, way.legs[1].metres, delta=0.01)
        self.assertIsNone(find_way(self.network, None, (900.0, 0.0, None), to="t", waypoints=(), another_map=True),
                          "no waypoint of his on the target's map: no way")

    def test_off_the_known_ground_an_air_leg_to_it_said_at_the_foot_speed(self) -> None:
        way = self.way(500.0, z=100.0, to=(900.0, 0.0, None), mine=())
        self.assertEqual(["air", "foot"], kinds(way))
        air = way.legs[0]
        self.assertEqual([(500.0, 100.0, 5.0), (500.0, 0.0, 5.0)], air.points, "the two ends only")
        self.assertAlmostEqual(100.0 / FOOT_MPS, air.seconds, delta=0.01)
        self.assertAlmostEqual(400.0, way.legs[1].metres, delta=0.01)

    def test_the_target_off_the_known_ground_an_air_leg_at_the_end(self) -> None:
        way = self.way(800.0, to=(900.0, 50.0, 7.0), mine=())
        self.assertEqual(["foot", "air"], kinds(way))
        self.assertEqual((900.0, 50.0, 7.0), way.legs[-1].points[-1])
        # The air leg weighs double in the search: the way walks on until the dashed end is the cheaper.
        self.assertLess(way.legs[-1].metres, 60.0)

    def test_no_way_over_the_known_ground_the_straight_line(self) -> None:
        way = self.way(500.0, z=500.0, to=(520.0, 500.0, 5.0), mine=())
        self.assertEqual(["air"], kinds(way))
        self.assertAlmostEqual(20.0, way.metres, delta=0.01)
        self.assertAlmostEqual(20.0 / FOOT_MPS, way.seconds, delta=0.01)

    def test_the_known_ground_where_it_leads_there_never_a_line_pretending_to_be_one(self) -> None:
        # A trail that winds: out 200 m along x, back along z = 100 - five times the straight 100 m between its ends.
        network = a_network(self.root, ground=[a_line(0, 200), [(200.0, 5.0, float(z)) for z in range(0, 101, 2)],
                                               a_line(200, 0, z=100.0)], waypoints=())
        way = find_way(network, (0.0, 0.0, 5.0), (0.0, 100.0, 5.0), to="t")
        self.assertEqual(["foot"], kinds(way))
        self.assertAlmostEqual(500.0, way.metres, delta=5.0)          # the two corners cut by a diagonal join

    def test_a_swap_marker_starts_a_leg_of_its_own(self) -> None:
        network = a_network(self.root, markers=[(600.0, 5.0, 0.0, "raptor")])
        way = find_way(network, (500.0, 0.0, 5.0), (700.0, 0.0, None), to="t")
        self.assertEqual(["foot", "foot"], kinds(way))
        self.assertEqual(("", "Raptor"), (way.legs[0].swap, way.legs[1].swap))
        self.assertLessEqual(abs(way.legs[1].points[0][0] - 600.0), route.SWAP_AT_M)

    def test_a_dashed_hop_between_two_pieces_in_the_middle_of_a_way(self) -> None:
        # Block 45, 1(g) (his 292's 4): two trails, two pieces 35 m apart where they pass; he 302 m from the second,
        # out of every reach of the two ends - block 44 sent the straight line, 801 m in the air.
        network = a_network(self.root, ground=[a_line(0, 400), a_line(300, 800, z=35.0)], waypoints=())
        self.assertGreaterEqual(network.hops, 1)
        way = find_way(network, (0.0, 0.0, 5.0), (800.0, 35.0, 5.0), to="t")
        self.assertEqual(["foot", "air", "foot"], kinds(way))
        hop = way.legs[1]
        self.assertEqual(2, len(hop.points), "the hop's two ends")
        self.assertAlmostEqual(35.0, hop.metres, delta=0.5)
        self.assertAlmostEqual(hop.metres / FOOT_MPS, hop.seconds, delta=0.01, msg="said at the foot speed")
        self.assertLess(way.legs[0].metres + way.legs[2].metres, 870.0, "across where they pass, never round about")
        # Where the ground leads there itself, no hop: the way along the first trail.
        along = find_way(network, (0.0, 0.0, 5.0), (390.0, 0.0, 5.0), to="t")
        self.assertEqual(["foot"], kinds(along))

    def test_a_hop_only_where_it_makes_the_way_shorter_than_the_two_ends_rule(self) -> None:
        # The second trail meets the first 35 m off at its end, then winds 3.6 km round to a target 700 m from him:
        # the hop's way weighs 546 s against the straight line's 207 s (its 700 m in the air weighed double) - the
        # straight line stays, as the two ends' rule gave it.
        winding = ([(400.0, 5.0, float(z)) for z in range(35, 2001, 2)]
                   + [(float(x), 5.0, 2000.0) for x in range(400, -1, -2)]
                   + [(0.0, 5.0, float(z)) for z in range(2000, 699, -2)])
        network = a_network(self.root, ground=[a_line(0, 400), winding], waypoints=())
        way = find_way(network, (0.0, 0.0, 5.0), (0.0, 700.0, 5.0), to="t")
        self.assertEqual(["air"], kinds(way))
        self.assertAlmostEqual(700.0, way.metres, delta=0.01)

    def test_a_zipline_at_its_kinds_speed(self) -> None:
        network = a_network(self.root, ground=[a_line(0, 100), a_line(0, 100, z=300.0)], waypoints=(),
                            links=[("zipline", False, [(100.0, 5.0, 0.0), (100.0, 5.0, 300.0)])])
        way = find_way(network, (0.0, 0.0, 5.0), (0.0, 300.0, 5.0), to="t")
        self.assertEqual(["foot", "zipline", "foot"], kinds(way))
        self.assertAlmostEqual(300.0 / route.LINK_MPS, way.legs[1].seconds, delta=0.01)
        back = find_way(network, (0.0, 300.0, 5.0), (0.0, 0.0, 5.0), to="t")
        self.assertEqual(["air"], kinds(back), "a zipline runs one way: back, the straight line")

    def test_standing_on_the_target_he_is_there_and_the_way_has_no_leg(self) -> None:
        # Block 45, 1(c) (his 284): within 3 m of the target the way has no leg and its line says "you are there" -
        # the in-game overlay draws nothing.  The check of block 44 (T49) saw "the way: 0 m, about 0 s - " there.
        way = self.way(998.0, to=(1000.0, 0.0, None))
        self.assertEqual([], way.legs)
        said = way_for_the_feed(way, (998.0, 0.0, 5.0))
        self.assertEqual({"to": "Made Waypoint", "seconds": 0, "metres": 0, "legs": [], "near": None}, said)
        self.assertEqual("you are there", way_words(said))
        self.assertEqual(["foot"], kinds(self.way(996.0, to=(1000.0, 0.0, None))), "4 m away: a way of one leg")
        # In three dimensions where both heights are known: 2 m across, but 10 m above it, he is not there yet.
        self.assertTrue(route.arrived((998.0, 0.0, 6.0), (1000.0, 0.0, 5.0)))
        self.assertFalse(route.arrived((998.0, 0.0, 15.0), (1000.0, 0.0, 5.0)))
        self.assertTrue(find_way(self.network, (998.0, 0.0, 15.0), (1000.0, 0.0, 5.0), to="t").legs)

    def test_the_time_per_question(self) -> None:
        started = time.perf_counter()
        for x in range(0, 1000, 50):
            self.way(float(x))
        self.assertLess((time.perf_counter() - started) / 20, 0.5)


class TheFeedsWayTests(unittest.TestCase):
    """The shape shared word for word with the add-on's overlay 5."""

    def setUp(self) -> None:
        self.network = a_network(temp_root())
        self.mine = his_waypoints(self.network)

    def test_the_shape_of_a_walk_cut_to_the_points_within_300_m(self) -> None:
        way = find_way(self.network, (0.0, 0.0, 5.0), (600.0, 0.0, None), to="Made Waypoint", waypoints=())
        said = way_for_the_feed(way, (0.0, 0.0, 5.0))
        self.assertEqual(["to", "seconds", "metres", "legs", "near"], list(said))
        self.assertEqual(("Made Waypoint", 600, whole(600 / FOOT_MPS), [0, 0]),
                         (said["to"], said["metres"], said["seconds"], said["near"]))
        leg = said["legs"][0]
        self.assertEqual(["kind", "metres", "seconds", "points"], list(leg))
        self.assertEqual(("foot", 600), (leg["kind"], leg["metres"]))
        self.assertEqual(151, len(leg["points"]), "x 0 to 300, a point every 2 m")
        self.assertEqual([[0.0, 0.0, 5.0], [300.0, 0.0, 5.0]], [leg["points"][0], leg["points"][-1]])
        json.dumps(said)

    def test_a_teleport_leg_names_its_waypoint_and_has_no_points(self) -> None:
        way = find_way(self.network, (0.0, 0.0, 5.0), (900.0, 0.0, None), to="Made Waypoint", waypoints=self.mine)
        said = way_for_the_feed(way, (0.0, 0.0, 5.0))
        self.assertEqual(["teleport", "foot"], [leg["kind"] for leg in said["legs"]])
        jump = said["legs"][0]
        self.assertEqual({"kind": "teleport", "waypoint": "Made Waypoint [&BK4OAAA=]", "waypoint_at": [1000.0, 0.0, 5.0],
                          "metres": 0, "seconds": 9, "points": []}, jump)
        self.assertEqual([], said["legs"][1]["points"], "the walk from the waypoint lies over 300 m from him")
        self.assertEqual([0, 0], said["near"], "the teleport starts at his feet: the add-on finds its words from it")

    def test_from_another_map_no_point_of_the_other_map_is_sent(self) -> None:
        way = find_way(self.network, None, (900.0, 0.0, None), to="Made Waypoint", waypoints=self.mine,
                       another_map=True)
        said = way_for_the_feed(way, (12.0, -40.0, 3.0))
        self.assertEqual([[], []], [leg["points"] for leg in said["legs"]])
        self.assertEqual((17, [0, 0]), (said["legs"][0]["seconds"], said["near"]))

    def test_a_mount_leg_names_its_mount_and_a_swap_its_marker(self) -> None:
        network = a_network(temp_root(), markers=[(600.0, 5.0, 0.0, "raptor")])
        way = find_way(network, (500.0, 0.0, 5.0), (700.0, 0.0, None), to="t", mount=6)
        said = way_for_the_feed(way, (500.0, 0.0, 5.0))
        self.assertEqual([("mount", "Roller Beetle", None), ("mount", "Roller Beetle", "Raptor")],
                         [(leg["kind"], leg["mount"], leg.get("swap")) for leg in said["legs"]])

    def test_an_air_leg_keeps_its_two_ends(self) -> None:
        way = find_way(self.network, (500.0, 100.0, 5.0), (900.0, 0.0, None), to="t", waypoints=())
        said = way_for_the_feed(way, (500.0, 100.0, 5.0))
        self.assertEqual([[500.0, 100.0, 5.0], [500.0, 0.0, 5.0]], said["legs"][0]["points"])

    def test_near_is_written_leg_and_point_in_the_shapes_text_and_on_the_wire(self) -> None:
        # Block 45, 1(i) (his 292's 6): "near" as [leg, point] written into the shape's text in the code and the
        # README - the add-on reads it so already (overlay 5 reads three forms; Compass sends this one).
        root = Path(__file__).resolve().parent.parent
        self.assertIn('"near": [<leg>, <point>]}', (root / "compass" / "overlay.py").read_text(encoding="utf-8"))
        self.assertIn('"near": [<leg>, <point>]}', (root / "README.md").read_text(encoding="utf-8"))
        way = find_way(self.network, (0.0, 0.0, 5.0), (900.0, 0.0, None), to="t", waypoints=self.mine)
        near = json.loads(json.dumps(way_for_the_feed(way, (0.0, 0.0, 5.0))))["near"]
        self.assertIsInstance(near, list)
        self.assertEqual(2, len(near))
        self.assertTrue(all(isinstance(n, int) for n in near))


class TheWaysWordsTests(unittest.TestCase):
    """The way's line: the add-on's own words (overlay 5's words.cpp), the same numbers giving the same line."""

    def test_overlay_5s_two_made_ways_read_the_same(self) -> None:
        made = {"metres": 100, "seconds": 21, "legs": [
            {"kind": "teleport", "waypoint": "Harvest Den Waypoint [&BK4OAAA=]", "metres": 0},
            {"kind": "foot", "metres": 20}, {"kind": "mount", "mount": "Raptor", "metres": 30},
            {"kind": "air", "metres": 50}]}
        self.assertEqual("the way: 100 m, about 21 s - teleport to Harvest Den Waypoint, then 20 m on foot, then "
                         "30 m on Raptor, then 50 m in the air", way_words(made))
        self.assertEqual("the way: 30 m, about 5 s - 20 m on foot, then 10 m by zipline", way_words(
            {"metres": 30, "seconds": 5, "legs": [{"kind": "foot", "metres": 20}, {"kind": "zipline", "metres": 10}]}))

    def test_every_kind_and_what_a_missing_name_says(self) -> None:
        self.assertEqual("on foot", leg_words({"kind": "foot", "metres": 0.4}))
        self.assertEqual("12 m by launch pad", leg_words({"kind": "launch", "metres": 12}))
        self.assertEqual("by launch pad", leg_words({"kind": "launch", "metres": 0.4}))
        self.assertEqual("through a portal", leg_words({"kind": "portal", "metres": 3}))
        self.assertEqual("8 m on a mount", leg_words({"kind": "mount", "metres": 8}))
        self.assertEqual("teleport to a waypoint", leg_words({"kind": "teleport"}))

    def test_two_legs_of_one_kind_are_one_and_a_swap_is_named(self) -> None:
        # Block 45, 1(j) (his 292's 7): block 44's line read "then 171 m on foot, then 1115 m on foot" at a griffon
        # marker - the check's T44.
        def line(*legs: dict) -> str:
            return way_words({"metres": 1, "seconds": 1, "legs": list(legs)}).split(" - ", 1)[1]

        self.assertEqual("43 m in the air, then 171 m on foot, then swap to Griffon, then 1115 m on foot",
                         line({"kind": "air", "metres": 43}, {"kind": "foot", "metres": 171},
                              {"kind": "foot", "metres": 1115, "swap": "Griffon"}))
        self.assertEqual("60 m in the air, then 300 m on foot",
                         line({"kind": "air", "metres": 40}, {"kind": "air", "metres": 20},
                              {"kind": "foot", "metres": 100}, {"kind": "foot", "metres": 200}),
                         "an air end and a hop beside it are one stretch in the air")
        self.assertEqual("50 m on Raptor", line({"kind": "mount", "mount": "Raptor", "metres": 20},
                                                {"kind": "mount", "mount": "Raptor", "metres": 30, "swap": "Raptor"}),
                         "a swap to the mount he rides is no swap")
        self.assertEqual("swap to Raptor, then 20 m on foot", line({"kind": "foot", "metres": 20, "swap": "Raptor"}))
        self.assertEqual("teleport to Made Waypoint, then teleport to Made Waypoint",
                         line({"kind": "teleport", "waypoint": "Made Waypoint [&BK4OAAA=]"},
                              {"kind": "teleport", "waypoint": "Made Waypoint [&BK4OAAA=]"}), "a teleport never joins")
        self.assertEqual("through a portal, then 5 m on foot",
                         line({"kind": "portal", "metres": 3}, {"kind": "portal", "metres": 4}, {"kind": "foot",
                                                                                               "metres": 5}))

    def test_the_waypoints_name_cut_as_the_add_on_cuts_it(self) -> None:
        # The check of block 44, T49: Compass cut at the FIRST " [&", the add-on at the LAST and only before a "]".
        self.assertEqual("Harvest Den Waypoint", route.waypoint_name("Harvest Den Waypoint [&BK4OAAA=]"))
        self.assertEqual("A [&made] Waypoint", route.waypoint_name("A [&made] Waypoint [&BK4OAAA=]"))
        self.assertEqual("No Code Waypoint", route.waypoint_name("No Code Waypoint"))
        self.assertEqual("Odd [&BK4OAAA=] words", route.waypoint_name("Odd [&BK4OAAA=] words"))
        self.assertEqual("teleport to A [&made] Waypoint",
                         leg_words({"kind": "teleport", "waypoint": "A [&made] Waypoint [&BK4OAAA=]"}))

    def test_a_minute_and_more_in_minutes_a_half_away_from_nought(self) -> None:
        def said(seconds: int) -> str:
            return way_words({"metres": 1, "seconds": seconds, "legs": [{"kind": "foot", "metres": 1}]})

        self.assertEqual(("about 59 s", "about 1 min", "about 3 min"),
                         tuple(said(s).split(", ")[1].split(" - ")[0] for s in (59, 89, 150)))
        self.assertEqual((3, -3, 2, 0), (whole(2.5), whole(-2.5), whole(2.4999), whole(0.49)))
        self.assertEqual("", way_words(None))


class TheNetworksAreReadOnceTests(unittest.TestCase):
    def test_a_map_read_once_and_again_when_its_file_changes(self) -> None:
        root = temp_root()
        a_network(root)
        networks = Networks(root / "reference")
        self.assertIsNone(networks.get(None))
        self.assertIsNone(networks.get(15), "no file: no network")
        first = networks.get(MAP)
        self.assertIs(first, networks.get(MAP))
        a_network(root, ground=[a_line(0, 500)])
        path = map_file(root / "reference", MAP)
        later = time.time() + 5
        os.utime(path, (later, later))
        again = networks.get(MAP)
        self.assertIsNot(first, again)
        self.assertLess(len(again.xs), len(first.xs))


class ASavedTrailIsATargetTests(unittest.TestCase):
    """One of his saved trails picked: the needle points at its point nearest him (on its map), and the way leads
    there; from another map, its first point."""

    def setUp(self) -> None:
        from compass.maps import maps_on_disk

        from tests.test_the_overlay_feed import the_maps

        root = temp_root()
        the_maps(root)
        maps_on_disk.cache_clear()
        self.maps = maps_on_disk(str(root / "reference"))
        self.trail = {"id": "t1", "name": "firefly", "map_id": 1558, "loop": True,
                      "points": [[100.0, 0.0, 5.0], [200.0, 0.0, 6.0], [300.0, 0.0, 7.0]]}

    def test_its_point_nearest_him_on_its_map(self) -> None:
        from compass.overlay_places import TRAIL, needle_to_trail, the_needles_target

        needle = needle_to_trail(self.trail, 1558, 190.0, 30.0, self.maps)
        self.assertEqual((TRAIL, "firefly", "t1", [200.0, 0.0, 6.0]),
                         (needle["kind"], needle["name"], needle["trail_id"], needle["point"]))
        self.assertEqual({"x_m": 200.0, "z_m": 0.0, "map_id": 1558, "y_m": 6.0}, needle["target"])
        self.assertEqual(("Homestead Waypoint", "[&BMUOAAA=]"), (needle["waypoint"], needle["link"]))
        self.assertEqual(needle, the_needles_target([], "t1", "Babyrasta", 1558, 190.0, 30.0, None, self.maps,
                                                    trails={"t1": self.trail}))

    def test_from_another_map_its_first_point(self) -> None:
        from compass.overlay_places import needle_to_trail

        needle = needle_to_trail(self.trail, 1550, 0.0, 0.0, self.maps)
        self.assertEqual(([100.0, 0.0, 5.0], None, False), (needle["point"], needle["target"], needle["same_map"]))


class AWaypointReachedSinceTests(unittest.TestCase):
    """The window's own reading of his positions answers "has he been within 30 m of it?" (a waypoint is his once
    he has, since the network was built too)."""

    def test_within_30_m_and_never_before_the_record_is_read(self) -> None:
        from compass.maps.ground import GroundReading

        from tests.test_the_ground_under_the_appointment import a_row as a_position, write as write_rows

        state = temp_root() / "state"
        write_rows(state / "positions" / "2026-10-02.jsonl", [a_position("CHINO-DESKTOP", 1, 500.0, 5.0, 20.0, MAP)])
        reading = GroundReading(state)
        self.assertFalse(reading.any_within(MAP, 500.0, 0.0, 30.0), "not read yet: no")
        reading.read_now()
        self.assertTrue(reading.any_within(MAP, 500.0, 0.0, 30.0))
        self.assertTrue(reading.any_within(MAP, 470.5, 15.0, 30.0))
        self.assertFalse(reading.any_within(MAP, 460.0, 0.0, 30.0))
        self.assertFalse(reading.any_within(MAP + 1, 500.0, 20.0, 30.0), "another map's positions are not this map's")
        self.assertFalse(reading.any_within(None, 500.0, 20.0, 30.0))


class TheFeedCarriesTheWayTests(unittest.TestCase):
    """The overlay feed's ground part gains "way" (overlay.Feed._ground): worked out again when he moves 10 m, the
    target changes or the mount changes; null where the target's map has no network."""

    def setUp(self) -> None:
        from unittest import mock

        from tests.test_the_overlay_feed import a_schedule, the_maps, the_unlock_lists

        held = mock.patch("compass.sources.estreya.ADDITIONS", temp_root() / "no-additions.json")
        held.start()
        self.addCleanup(held.stop)
        self.root = temp_root()
        a_schedule(self.root)
        the_maps(self.root)
        the_unlock_lists(self.root)

    def test_the_way_to_the_appointment_and_when_it_is_worked_out_again(self) -> None:
        from compass import overlay

        from tests.test_the_overlay_feed import HERE, MOMENT, AWindow

        window = AWindow(self.root)
        # Hearth's Glow (1558): a made trail from where he stands to Homestead Waypoint (117.531, -49.499 m).
        hx, hz = HERE["x"], HERE["z"]
        wx, wz = 117.531, -49.499
        across = math.hypot(wx - hx, wz - hz)
        steps = int(across / 2.0)
        line = [(hx + (wx - hx) * k / steps, 12.3, hz + (wz - hz) * k / steps) for k in range(steps + 1)]
        built = build_map(1558, name="Hearth's Glow", ground=[line], rows=[],
                          waypoints=[{"id": 3781, "name": "Homestead Waypoint", "link": "[&BMUOAAA=]", "x": wx,
                                      "z": wz}])
        write(map_file(Path(window.settings.reference.directory), 1558), built)
        later = MOMENT + _dt.timedelta(minutes=10)
        feed = overlay.Feed(window, clock=lambda: later, fetch=None)
        feed.ground_reading.read_now()

        def keep(reading: dict) -> dict:
            window.playing(reading, later)
            return feed.keep()["ground"]

        here = dict(HERE, y=12.3, mount=0)
        ground = keep(here)
        way = ground["way"]
        self.assertEqual(ground["needle"]["kind"], "appointment")
        self.assertEqual(("Homestead Waypoint", ["foot"]), (way["to"], [leg["kind"] for leg in way["legs"]]))
        self.assertAlmostEqual(across, way["metres"], delta=1.0)
        self.assertEqual([0, 0], way["near"])
        self.assertEqual(1, feed.ways_worked_out)
        ux, uz = (wx - hx) / across, (wz - hz) / across                     # along the trail

        def along(metres: float, **more) -> dict:
            return dict(here, x=hx + ux * metres, z=hz + uz * metres, **more)

        keep(along(5.0))                                                   # 5 m: the way kept
        self.assertEqual(1, feed.ways_worked_out)
        keep(along(12.0))                                                  # 12 m: worked out again
        self.assertEqual(2, feed.ways_worked_out)
        mounted = keep(along(12.0, mount=6))                               # the roller beetle: again
        self.assertEqual(3, feed.ways_worked_out)
        self.assertEqual(["mount"], [leg["kind"] for leg in mounted["way"]["legs"]])
        self.assertEqual("Roller Beetle", mounted["way"]["legs"][0]["mount"])
        # Block 45, 1(c): 7 m from the waypoint, then 2 m - under the 10 m of a new work-out, but arriving within 3 m
        # is worked out at once: the way of no leg, "to" the target; and walking off it again, a leg again.
        near = keep(along(across - 7.0))
        self.assertEqual(["foot"], [leg["kind"] for leg in near["way"]["legs"]])
        there = keep(along(across - 2.0))
        self.assertEqual({"to": "Homestead Waypoint", "seconds": 0, "metres": 0, "legs": [], "near": None},
                         there["way"])
        self.assertEqual(["foot"], [leg["kind"] for leg in keep(along(across - 6.0))["way"]["legs"]])
        map_file(Path(window.settings.reference.directory), 1558).unlink()
        self.assertIsNone(keep(here)["way"], "no network on the target's map: null, the straight line stays")


if __name__ == "__main__":
    unittest.main()
