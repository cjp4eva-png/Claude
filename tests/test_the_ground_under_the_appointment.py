"""Block 43, section 2 (THE list item 192, Compass's half): the ground height of a point, from his recorded positions.

A waypoint has no height in the game's map data, so the overlay's column for an appointment stood at his own height and
went through the floor in a place with several levels.  ONE READING now: the median height of his recorded positions
within 5 m of the point, else within 10 m, none within 10 m = no height; the positions record read once and kept per
map; the feed's appointment target carries it as y_m (the add-on already reads y_m: has_y).  The made positions here
stand around a waypoint at the heights the facts measured at Bastion of the Natural (270.18 to 270.76 within 5 m), with
a mount in the air and another level further out.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass import overlay
from compass.maps.ground import Ground, GroundReading

from tests.compass_support import temp_root
from tests.test_the_overlay_feed import HERE, MOMENT, AWindow, a_schedule, the_maps, the_unlock_lists

MAP = 1517
SPOT = (310.5, -120.25)
#: Fourteen heights within 5 m - the facts' Bastion of the Natural: 270.18 to 270.76.
NEAR5 = [270.18, 270.21, 270.22, 270.22, 270.25, 270.30, 270.35, 270.40, 270.44, 270.50, 270.58, 270.62, 270.70,
         270.76]


def a_row(machine: str, second: int, x: float, y: float, z: float, map_id: int = MAP, *, day: str = "2026-10-02",
          heard_from: str = "compass") -> dict:
    at = f"{day}T12:{second // 60 % 60:02d}:{second % 60:02d}+00:00"
    return {"position": {"machine": machine, "character": "Babyrasta", "map_id": map_id, "x": x, "y": y, "z": z,
                         "at": at}, "arrived_at": at, "heard_from": heard_from}


def write(path: Path, rows: list[dict], mode: str = "w") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open(mode, encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(row) + "\n")


def around(n: int, radius: float, heights: list[float], start: int = 0) -> list[dict]:
    """Rows at ``radius`` metres from the spot, one a second, the heights in turn."""
    import math

    return [a_row("CHINO-DESKTOP", start + i, SPOT[0] + radius * math.cos(i), heights[i % len(heights)],
                  SPOT[1] + radius * math.sin(i)) for i in range(n)]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class TheOneReadingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = temp_root() / "state"
        self.day = self.state / "positions" / "2026-10-02.jsonl"
        self.own = self.state / "positions" / "own" / "CHINO-DESKTOP" / "2026-10-02.jsonl"

    def reading(self, clock=None) -> GroundReading:  # noqa: ANN001
        reading = GroundReading(self.state, clock=clock or Clock())
        reading.read_now()
        return reading

    def test_the_median_of_the_positions_within_5_m_first(self) -> None:
        write(self.day, around(14, 3.0, NEAR5) + around(40, 8.0, [271.9], start=100)
              + around(30, 9.0, [312.0], start=200))                       # a mount in the air within 10 m
        ground = self.reading().near(MAP, *SPOT)
        self.assertEqual(Ground(y_m=270.375, positions=14, within_m=5.0, spread_m=ground.spread_m), ground)
        self.assertAlmostEqual(0.58, ground.spread_m, places=6)

    def test_else_the_median_within_10_m(self) -> None:
        write(self.day, around(9, 7.5, [218.70, 218.72, 218.75]) + around(1, 9.5, [261.5], start=50))
        ground = self.reading().near(MAP, *SPOT)
        self.assertEqual((218.72, 10, 10.0), (ground.y_m, ground.positions, ground.within_m))

    def test_none_within_10_m_is_no_height_never_a_guess(self) -> None:
        write(self.day, around(50, 12.0, [270.2]) + around(5, 3.0, [270.2], start=100)[:0])
        reading = self.reading()
        self.assertIsNone(reading.near(MAP, *SPOT))
        self.assertIsNone(reading.near(MAP + 1, *SPOT), "another map's positions are never this map's")
        self.assertIsNone(reading.near(None, *SPOT))

    def test_a_pcs_own_track_and_the_rows_heard_count_a_second_once(self) -> None:
        rows = around(14, 3.0, NEAR5)
        write(self.own, rows)
        write(self.day, [dict(r, heard_from="compass") for r in rows])     # the same seconds, heard on DEDICATED-PC
        reading = self.reading()
        self.assertEqual(14, reading.near(MAP, *SPOT).positions)
        self.assertEqual((14, 14), (reading.cost["rows"], reading.cost["passed over"]))

    def test_nothing_is_said_before_it_is_read_and_the_read_starts_by_itself(self) -> None:
        write(self.day, around(14, 3.0, NEAR5))
        reading = GroundReading(self.state)
        self.assertIsNone(reading.near(MAP, *SPOT), "not read yet: no height")
        self.assertTrue(reading._ready.wait(10))
        self.assertEqual(14, reading.near(MAP, *SPOT).positions)

    def test_the_lines_added_since_are_read_their_tail_only(self) -> None:
        write(self.day, around(4, 3.0, NEAR5))
        clock = Clock()
        reading = self.reading(clock)
        self.assertEqual(4, reading.near(MAP, *SPOT).positions)
        write(self.day, around(10, 3.0, NEAR5, start=10), mode="a")
        self.assertEqual(4, reading.near(MAP, *SPOT).positions, "within the minute: as read")
        clock.now += 61
        self.assertEqual(14, reading.near(MAP, *SPOT).positions)
        self.assertEqual(10, reading.cost["rows added since"])

    def test_a_file_written_anew_is_read_again_whole(self) -> None:
        write(self.day, around(14, 3.0, NEAR5))
        clock = Clock()
        reading = self.reading(clock)
        write(self.day, around(3, 3.0, [100.0]))                            # shorter: written anew
        clock.now += 61
        reading.near(MAP, *SPOT)                                            # the top-up sees it and reads again
        self.assertEqual((3, 100.0), (reading.near(MAP, *SPOT).positions, reading.near(MAP, *SPOT).y_m))

    def test_the_cost_of_the_read_is_kept(self) -> None:
        write(self.day, around(14, 3.0, NEAR5))
        write(self.own, around(5, 4.0, NEAR5, start=500))
        cost = self.reading().cost
        self.assertEqual((2, 19, 1, 1), (cost["files"], cost["rows"], cost["days"], cost["maps"]))
        self.assertEqual(self.day.stat().st_size + self.own.stat().st_size, cost["bytes"])
        self.assertGreaterEqual(cost["seconds"], 0)


class TheAppointmentStandsOnTheFloorTests(unittest.TestCase):
    """The feed's appointment target carries y_m where he has walked near its waypoint, and none where he has not."""

    def setUp(self) -> None:
        from unittest import mock

        held = mock.patch("compass.sources.estreya.ADDITIONS", temp_root() / "no-additions.json")
        held.start()
        self.addCleanup(held.stop)
        self.root = temp_root()
        a_schedule(self.root)
        the_maps(self.root)
        the_unlock_lists(self.root)

    def keep(self, window: AWindow) -> dict:
        later = MOMENT + _dt.timedelta(minutes=10)
        window.playing(HERE, later)
        feed = overlay.Feed(window, clock=lambda: later, fetch=None)
        feed.ground_reading.read_now()
        return feed.keep()["appointment"]

    def test_the_target_carries_the_ground_height_of_his_positions_near_the_waypoint(self) -> None:
        window = AWindow(self.root)
        state = Path(window.settings.storage.state_directory)
        # Homestead Waypoint on Hearth's Glow: the target the overlay feed tests know, 117.531 / -49.499 m.
        write(state / "positions" / "2026-09-30.jsonl",
              [a_row("CHINO-DESKTOP", i, 117.531 + 0.5 * (i % 3), 12.3 + 0.01 * i, -49.499 - 0.4 * (i % 2), 1558,
                     day="2026-09-30") for i in range(9)])
        target = self.keep(window)["target"]
        self.assertEqual((117.531, -49.499, 1558), (target["x_m"], target["z_m"], target["map_id"]))
        self.assertEqual(12.34, target["y_m"])
        self.assertEqual({"positions": 9, "within_m": 5.0, "spread_m": 0.08}, target["y_from"])

    def test_a_waypoint_he_never_walked_near_has_no_height(self) -> None:
        window = AWindow(self.root)
        state = Path(window.settings.storage.state_directory)
        write(state / "positions" / "2026-09-30.jsonl",
              [a_row("CHINO-DESKTOP", i, 400.0, 30.0, 400.0, 1558, day="2026-09-30") for i in range(5)])
        target = self.keep(window)["target"]
        self.assertEqual({"x_m": 117.531, "z_m": -49.499, "map_id": 1558}, target)


if __name__ == "__main__":
    unittest.main()
