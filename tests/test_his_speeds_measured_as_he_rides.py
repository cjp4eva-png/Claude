"""Block 45, section 1(h) (his 292's 5; the route facts' part 2.2): HIS SPEEDS, MEASURED FROM HIS OWN ROWS AS HE RIDES.

Block 44 held five speeds in the code and sent every other mount at the foot speed.  Now each mount's speed is the
metres over its steady stretches (five moving pairs or more in a row, 0.5 to 1.5 s apart, 1 to 150 m a second) by
their seconds, measured from his own positions, kept in his state (state\\routes\\speeds.json) and used by the route; a
mount with no steady stretch yet at his own foot speed.  On made rows (never his).
"""

from __future__ import annotations

import json
import unittest

from compass import route
from compass.routes import speeds
from compass.routes.network import build_map, write
from compass.routes import map_file

from tests.compass_support import temp_root


def ride(character: str, mount: int | None, start: float, seconds: int, mps: float, *, x0: float = 0.0,
         z: float = 0.0) -> list[tuple]:
    """A row a second, moving along x at ``mps`` metres a second."""
    return [(character, start + t, x0 + t * mps, 5.0, z, mount) for t in range(seconds + 1)]


class MeasuredTests(unittest.TestCase):
    def test_the_steady_stretches_of_each_mount(self) -> None:
        rows = {1550: ride("A", 0, 0.0, 10, 7.0) + ride("A", 5, 100.0, 8, 25.0, x0=500.0)}
        rows[1550].sort(key=lambda r: (r[0], r[1]))
        said = speeds.measure(rows)
        self.assertEqual({0, 5}, set(said))
        self.assertEqual((10, 1, 7.0), (said[0]["moving pairs"], said[0]["steady stretches"], said[0]["speed"]))
        self.assertEqual(("Raptor", 25.0), (said[5]["name"], said[5]["speed"]))
        self.assertEqual({0: 7.0, 5: 25.0}, speeds.table_of(said))

    def test_standing_turning_and_short_bursts_are_not_steady(self) -> None:
        standing = [("A", float(t), 0.0, 5.0, 0.0, 0) for t in range(20)]
        burst = ride("B", 0, 0.0, 4, 9.0)                       # four moving pairs: not a steady stretch
        gap = ride("C", 8, 0.0, 3, 15.0) + ride("C", 8, 10.0, 3, 15.0, x0=200.0)   # two of three, a gap between
        older = ride("D", None, 0.0, 30, 6.0)                   # before 23 September: no mount, never measured
        said = speeds.measure({1: standing, 2: burst, 3: gap, 4: older})
        # On foot: A's 19 pairs standing, B's 4 moving - no steady stretch among them, so no speed of its own.
        self.assertEqual((23, 4, None), (said[0]["pairs"], said[0]["moving pairs"], said[0]["speed"]))
        self.assertEqual((2, 2, 0), (said[8]["pairs"] - 4, said[8]["moving pairs"] - 4, said[8]["steady stretches"]))
        self.assertNotIn(None, said)
        self.assertEqual({}, speeds.table_of(said), "nothing steady: no speed of its own yet")

    def test_the_median_beside_it_counts_every_slow_second(self) -> None:
        # Six pairs at 16 m/s, a pause, then two short slow bursts of three pairs at 2 m/s, a pause between them.
        xs = [16.0 * t for t in range(7)] + [96.0, 98.0, 100.0, 102.0, 102.0, 104.0, 106.0, 108.0]
        rows = [("A", float(t), x, 5.0, 0.0, 8) for t, x in enumerate(xs)]
        said = speeds.measure({1: rows})[8]
        self.assertEqual((16.0, 1, 12), (said["speed"], said["steady stretches"], said["moving pairs"]),
                         "the steady stretch alone")
        self.assertEqual(9.0, said["median of the moving pairs"], "the slow bursts pull the middle down")


class KeptInHisStateTests(unittest.TestCase):
    def test_measured_written_and_read_back(self) -> None:
        state = temp_root() / "state"
        self.assertIsNone(speeds.read(state), "none measured on this PC yet")
        from tests.test_the_ground_under_the_appointment import a_row, write as write_rows

        lines = [a_row("CHINO-DESKTOP", t, t * 16.0, 5.0, 0.0, 1550) for t in range(12)]
        for line in lines:
            line["position"]["mount"] = 8                       # the skyscale, as the game's block says since 23 Sep
        write_rows(state / "positions" / "2026-10-02.jsonl", lines)
        table = speeds.measure_and_keep(state)
        self.assertEqual({8: 16.0}, table)
        said = json.loads(speeds.path_of(state).read_text(encoding="utf-8"))
        self.assertEqual(["8"], list(said["mounts"]))
        self.assertEqual("Skyscale", said["mounts"]["8"]["name"])
        self.assertEqual({8: 16.0}, speeds.read(state))


class TheRouteUsesThemTests(unittest.TestCase):
    def test_a_measured_mount_its_own_speed_and_one_with_no_rows_the_measured_foot_speed(self) -> None:
        table = {0: 7.2, 5: 24.0}
        self.assertEqual(24.0, route.speed_of(5, table), "the raptor, measured")
        self.assertEqual(7.2, route.speed_of(6, table), "the roller beetle: no rows yet - his own foot speed")
        self.assertEqual(7.2, route.speed_of(0, table))
        # None measured yet on this PC: the code's own table (block 44's numbers).
        self.assertEqual((route.FOOT_MPS, 15.64, route.FOOT_MPS), (route.speed_of(0), route.speed_of(8),
                                                                   route.speed_of(5)))

    def test_the_way_at_the_measured_speed(self) -> None:
        root = temp_root()
        built = build_map(1550, ground=[[(float(x), 5.0, 0.0) for x in range(0, 401, 2)]], rows=[])
        write(map_file(root / "reference", 1550), built)
        network = route.Networks(root / "reference").get(1550)
        way = route.find_way(network, (0.0, 0.0, 5.0), (400.0, 0.0, 5.0), to="t", mount=5, speeds={0: 7.2, 5: 24.0})
        self.assertEqual(["mount"], [leg.kind for leg in way.legs])
        self.assertAlmostEqual(400.0 / 24.0, way.seconds, delta=0.01)
        walk = route.find_way(network, (0.0, 0.0, 5.0), (400.0, 0.0, 5.0), to="t", mount=0, speeds={0: 7.2})
        self.assertAlmostEqual(400.0 / 7.2, walk.seconds, delta=0.01)


if __name__ == "__main__":
    unittest.main()
