"""Block 46, (f) (the block-45 report's Finding 5): THE SIXTH RULE OF THE WAY'S LINE - THE FOLD.

Journeykin Outpost's line ran to twelve pieces: "... then 577 m on foot, then 5 m in the air, then 2 m on foot, then
12 m in the air, then 463 m on foot".  In the line's words only (the feed's legs stay as they are: the game draws every
hop), after rules 1 to 4 have made the pieces, a piece whose whole metres are under 10 that stands between two pieces of
one kind (and, on a mount, one mount) is folded into them - the three become one piece with their metres added; from
the start of the line, the first such piece each time, again until none is left; a piece under 10 m at the start or at
the end, or between two pieces of different kinds, stays; a teleport piece and a swap piece are never folded and
nothing folds across them; the line's seconds are the way's.  Overlay 7 builds the same into the add-on's way_line.
Block 47, (d) (his 308): a portal piece, a zipline piece and a launch pad piece are never folded and nothing folds across
them either - "100 m on foot, then through a portal, then 50 m on foot" read "155 m on foot" when the portal measured
under 10 m between its ends; overlay 8 builds the same.  On made ways (never his).
"""

from __future__ import annotations

import copy
import unittest

from compass.route import FOLD_UNDER_M, NEVER_FOLDED, folded, said_legs, way_words


def way(*legs: tuple, metres: int = 0, seconds: int = 0) -> dict:
    """A way of the feed's shape from (kind, metres[, mount[, swap]]) legs."""
    made = []
    for leg in legs:
        one = {"kind": leg[0], "metres": leg[1], "seconds": 0, "points": []}
        if len(leg) > 2 and leg[2]:
            one["mount"] = leg[2]
        if len(leg) > 3 and leg[3]:
            one["swap"] = leg[3]
        if leg[0] == "teleport":
            one["waypoint"] = "Hot Springs Waypoint [&BMoQAAA=]"
        made.append(one)
    return {"to": "t", "seconds": seconds, "metres": metres, "legs": made, "near": [0, 0]}


#: The block-45 check's T21: the two ways from his row of 2 October 21:07:27, no teleport, over the hop networks.
JOURNEYKIN = way(("air", 49), ("foot", 782), ("air", 44), ("foot", 128), ("air", 6), ("foot", 29), ("air", 30),
                 ("foot", 577), ("air", 5), ("foot", 2), ("air", 12), ("foot", 463), metres=2128, seconds=314)
HOT_SPRINGS = way(("air", 49), ("foot", 782), ("air", 44), ("foot", 128), ("air", 6), ("foot", 29), ("air", 30),
                  ("foot", 480), metres=1548, seconds=229)


class TheSixthRuleTests(unittest.TestCase):
    def test_journeykin_and_hot_springs(self) -> None:
        self.assertEqual("the way: 2128 m, about 5 min - 49 m in the air, then 782 m on foot, then 44 m in the air, then "
                         "163 m on foot, then 30 m in the air, then 584 m on foot, then 12 m in the air, then 463 m on "
                         "foot", way_words(JOURNEYKIN))
        self.assertTrue(way_words(JOURNEYKIN).endswith("then 584 m on foot, then 12 m in the air, then 463 m on foot"),
                        "the block's own words: the 12 m piece is not under 10 and stays")
        self.assertEqual("the way: 1548 m, about 4 min - 49 m in the air, then 782 m on foot, then 44 m in the air, then "
                         "163 m on foot, then 30 m in the air, then 480 m on foot", way_words(HOT_SPRINGS))

    def test_the_blocks_made_ways(self) -> None:
        self.assertEqual("the way: 305 m, about 46 s - 5 m in the air, then 300 m on foot",
                         way_words(way(("air", 5), ("foot", 300), metres=305, seconds=46)), "at the start: stays")
        self.assertEqual("the way: 505 m, about 1 min - 300 m on foot, then 5 m in the air, then 200 m on Raptor",
                         way_words(way(("foot", 300), ("air", 5), ("mount", 200, "Raptor"), metres=505, seconds=60)),
                         "between two different kinds: stays")
        self.assertEqual("the way: 305 m, about 46 s - 100 m on foot, then swap to Raptor, then 5 m in the air, then "
                         "200 m on foot",
                         way_words(way(("foot", 100), ("air", 5, "", "Raptor"), ("foot", 200), metres=305, seconds=46)),
                         "across a swap never: the swap piece stands on its left")
        self.assertEqual("the way: 209 m, about 31 s - 209 m on foot",
                         way_words(way(("foot", 100), ("air", 3), ("foot", 4), ("air", 2), ("foot", 100), metres=209,
                                       seconds=31)), "two folds in a row")

    def test_at_the_end_stays_and_on_a_mount_one_mount(self) -> None:
        self.assertEqual("the way: 305 m, about 46 s - 300 m on foot, then 5 m in the air",
                         way_words(way(("foot", 300), ("air", 5), metres=305, seconds=46)))
        self.assertEqual("the way: 305 m, about 20 s - 305 m on Raptor",
                         way_words(way(("mount", 100, "Raptor"), ("air", 5), ("mount", 200, "Raptor"), metres=305,
                                       seconds=20)))
        self.assertEqual("the way: 305 m, about 20 s - 100 m on Raptor, then 5 m in the air, then 200 m on Skimmer",
                         way_words(way(("mount", 100, "Raptor"), ("air", 5), ("mount", 200, "Skimmer"), metres=305,
                                       seconds=20)), "two mounts are two kinds")

    def test_a_teleport_is_never_folded_and_nothing_folds_across_it(self) -> None:
        self.assertEqual("the way: 200 m, about 39 s - 100 m on foot, then teleport to Hot Springs Waypoint, then "
                         "100 m on foot",
                         way_words(way(("foot", 100), ("teleport", 0), ("foot", 100), metres=200, seconds=39)))
        self.assertEqual("the way: 205 m, about 39 s - 100 m on foot, then 5 m in the air, then teleport to Hot Springs "
                         "Waypoint, then 100 m on foot",
                         way_words(way(("foot", 100), ("air", 5), ("teleport", 0), ("foot", 100), metres=205,
                                       seconds=39)))

    def test_a_portal_a_zipline_and_a_launch_pad_are_never_folded(self) -> None:
        self.assertEqual("the way: 155 m, about 26 s - 100 m on foot, then through a portal, then 50 m on foot",
                         way_words(way(("foot", 100), ("portal", 5), ("foot", 50), metres=155, seconds=26)),
                         "was '155 m on foot': the game draws the portal, the line says it")
        self.assertEqual("the way: 155 m, about 26 s - 100 m on foot, then 5 m by zipline, then 50 m on foot",
                         way_words(way(("foot", 100), ("zipline", 5), ("foot", 50), metres=155, seconds=26)))
        self.assertEqual("the way: 155 m, about 26 s - 100 m on foot, then 5 m by launch pad, then 50 m on foot",
                         way_words(way(("foot", 100), ("launch", 5), ("foot", 50), metres=155, seconds=26)))
        self.assertEqual({"teleport", "portal", "zipline", "launch"}, set(NEVER_FOLDED))

    def test_nothing_folds_across_a_portal_a_zipline_or_a_launch_pad(self) -> None:
        self.assertEqual("the way: 75 m, about 10 s - 30 m by zipline, then 5 m on foot, then 40 m by zipline",
                         way_words(way(("zipline", 30), ("foot", 5), ("zipline", 40), metres=75, seconds=10)))
        self.assertEqual("the way: 65 m, about 9 s - through a portal, then 5 m on foot, then through a portal",
                         way_words(way(("portal", 30), ("foot", 5), ("portal", 30), metres=65, seconds=9)))
        self.assertEqual("the way: 73 m, about 9 s - 30 m by launch pad, then 3 m in the air, then 40 m by launch pad",
                         way_words(way(("launch", 30), ("air", 3), ("launch", 40), metres=73, seconds=9)))
        self.assertEqual("the way: 209 m, about 31 s - 209 m on foot",
                         way_words(way(("foot", 100), ("air", 3), ("foot", 4), ("air", 2), ("foot", 100), metres=209,
                                       seconds=31)), "a short air piece between two foot pieces still folds")

    def test_whole_metres_under_ten(self) -> None:
        self.assertEqual(10, FOLD_UNDER_M)
        self.assertEqual("the way: 210 m, about 31 s - 100 m on foot, then 10 m in the air, then 100 m on foot",
                         way_words(way(("foot", 100), ("air", 10), ("foot", 100), metres=210, seconds=31)), "10 m stays")
        self.assertEqual("the way: 209 m, about 31 s - 209 m on foot",
                         way_words(way(("foot", 100), ("air", 9.4), ("foot", 100), metres=209, seconds=31)))

    def test_in_the_lines_words_only(self) -> None:
        before = copy.deepcopy(JOURNEYKIN)
        way_words(JOURNEYKIN)
        self.assertEqual(before, JOURNEYKIN, "the feed's legs stay as they are: the game draws every hop")
        self.assertEqual(12, len(said_legs(JOURNEYKIN["legs"])), "rules 1 to 4 alone, as block 45 made them")
        self.assertEqual(8, len(folded(said_legs(JOURNEYKIN["legs"]))))


if __name__ == "__main__":
    unittest.main()
