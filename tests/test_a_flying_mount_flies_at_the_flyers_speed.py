"""Block 46, (d) (the block-45 check's Finding 15 and T19): A FLYING MOUNT WITH NO ROWS OF HIS FLIES AT THE SKYSCALE'S
MEASURED SPEED.

He has no griffon rows, so the griffon went at his foot speed (6.77 m/s): its one air leg from 292 m took 43 s and the
way became "teleport to Harvest Den Waypoint", where the skyscale (15.64 m/s) takes 19 s.  Now a flying mount (route.py
FLYING_MOUNTS: the griffon, the skyscale) with no rows of his flies at the other flyer's measured speed until its own
rows measure it; the ground mounts keep the foot speed rule; and the health page's speeds table says so - "griffon:
the skyscale's 15.64 m/s until your own rows measure it" - under the row of the window that measures them.  On made
numbers and a made network (never his).
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import health, route
from compass.routes import map_file, speeds
from compass.routes.network import build_map, write

from tests.compass_support import make_settings, temp_root

#: His table of 3 October (the block-45 report's): no griffon, no raptor ... rows.
TODAY = {0: 6.77, 4: 20.93, 6: 30.54, 7: 16.38, 8: 15.65}
TABLE = ["on foot: 6.77 m/s",
         "griffon: the skyscale's 15.65 m/s until your own rows measure it",
         "skimmer: 20.93 m/s",
         "roller beetle: 30.54 m/s",
         "warclaw: 16.38 m/s",
         "skyscale: 15.65 m/s",
         "jackal, springer, raptor, skiff, siege turtle: the foot speed, 6.77 m/s, until your own rows measure them"]


def measured(table: dict[int, float]) -> dict[int, dict]:
    return {mount: {"name": speeds.NAMES[mount], "speed": mps, "steady stretches": 5} for mount, mps in table.items()}


class TheRuleTests(unittest.TestCase):
    def test_a_flyer_with_no_rows_flies_at_the_other_flyers_measured_speed(self) -> None:
        self.assertEqual(15.65, route.speed_of(2, TODAY), "the griffon: the skyscale's")
        self.assertEqual(20.0, route.speed_of(8, {0: 6.77, 2: 20.0}), "the skyscale, if ever without: the griffon's")
        self.assertEqual(21.0, route.speed_of(2, {0: 6.77, 2: 21.0, 8: 15.65}), "its own rows measure it: its own")
        self.assertEqual(6.77, route.speed_of(2, {0: 6.77}), "no flyer measured: the foot speed")

    def test_the_ground_mounts_keep_the_foot_speed_rule(self) -> None:
        for mount in (1, 3, 5, 9, 10):
            self.assertEqual(6.77, route.speed_of(mount, TODAY), route.MOUNT_NAMES[mount])
        self.assertEqual(20.93, route.speed_of(4, TODAY))

    def test_before_the_first_measure_the_codes_own_table_by_the_same_rule(self) -> None:
        self.assertEqual((15.64, 15.64, route.FOOT_MPS), (route.speed_of(2), route.speed_of(8), route.speed_of(5)))


class TheGriffonsWayTests(unittest.TestCase):
    """The check's T19: from 292 m on the griffon, "the way: 0 m, about 9 s - teleport to Harvest Den Waypoint" -
    the air leg at the foot speed would take 43 s.  At the skyscale's 15.64 m/s it takes 19 s: no teleport."""

    def test_one_air_leg_at_the_skyscales_speed_and_no_teleport(self) -> None:
        root = temp_root()
        self.addCleanup(shutil.rmtree, root, True)
        den = {"id": 4014, "name": "Harvest Den Waypoint", "link": "[&BK4OAAA=]", "x": 0.0, "z": 0.0}
        built = build_map(1550, name="Lowland Shore", ground=[[(float(x), 5.0, 0.0) for x in range(-100, 101, 2)]],
                          rows=[("Babyrasta", 0.0, 1.0, 5.0, 0.0, 0)], waypoints=[den])
        write(map_file(root / "reference", 1550), built)
        network = route.Networks(root / "reference").get(1550)
        mine = route.his_waypoints(network)
        self.assertEqual(["Harvest Den Waypoint"], [w["name"] for w in mine])
        for table in (None, TODAY):
            way = route.find_way(network, (0.0, 292.0, 5.0), (0.0, 0.0, 5.0), to="Harvest Den Waypoint", mount=2,
                                 waypoints=mine, speeds=table)
            self.assertEqual(["air"], [leg.kind for leg in way.legs], "no teleport: it saves under 30 s")
            self.assertEqual("the way: 292 m, about 19 s - 292 m in the air",
                             route.way_words(route.way_for_the_feed(way, (0.0, 292.0, 5.0))))
        walking = route.find_way(network, (0.0, 292.0, 5.0), (0.0, 0.0, 5.0), to="Harvest Den Waypoint", mount=2,
                                 waypoints=mine, speeds={0: 6.77})
        self.assertEqual(["teleport"], [leg.kind for leg in walking.legs],
                         "no flyer measured at all: the foot speed, and the teleport wins as before")


class TheTableTests(unittest.TestCase):
    def test_the_tables_words(self) -> None:
        self.assertEqual(TABLE, speeds.table_words(TODAY))
        self.assertEqual("griffon: the skyscale's 15.64 m/s until your own rows measure it",
                         speeds.table_words({0: 6.77, 8: 15.64})[1], "the design's words")

    def test_one_ground_mount_waiting_is_said_as_one(self) -> None:
        table = {0: 6.77, 1: 10.0, 2: 20.0, 3: 9.0, 4: 20.0, 6: 30.0, 7: 16.0, 8: 15.0, 9: 8.0, 10: 5.0}
        self.assertEqual("raptor: the foot speed, 6.77 m/s, until your own rows measure it",
                         speeds.table_words(table)[-1])


class TheHealthPageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)

    def test_none_measured_on_this_pc_no_table(self) -> None:
        self.assertEqual([], health.speeds_words(self.settings))

    def test_the_window_that_measures_them_shows_the_table(self) -> None:
        speeds.write(self.settings.storage.state_directory, measured(TODAY))
        words = health.speeds_words(self.settings)
        self.assertEqual([health.SPEEDS_LEAD] + TABLE, words)
        self.assertEqual("your speeds, measured from your own rows as you ride:", health.SPEEDS_LEAD)
        row = health._own_window_row(self.settings, _dt.datetime.now(tz=_dt.timezone.utc))
        self.assertEqual(words, row.notes)

    def test_dedicated_pcs_page_shows_it_under_that_pcs_row(self) -> None:
        peers = Path(self.settings.storage.published_directory) / "peers" / "CHINO-DESKTOP"
        peers.mkdir(parents=True)
        now = _dt.datetime.now(tz=_dt.timezone.utc)
        (peers / "health.json").write_text(json.dumps({
            "machine": "CHINO-DESKTOP", "written_at": now.isoformat(), "read_mirror_at": now.isoformat(),
            "window_open": True, "window_words": "its window: open",
            "speeds": [health.SPEEDS_LEAD] + TABLE}), encoding="utf-8")
        with mock.patch.object(health, "machine_name", lambda: "DEDICATED-PC"):
            rows = health._peer_rows(self.settings, now)
        self.assertEqual(1, len(rows))
        self.assertEqual("CHINO-DESKTOP window", rows[0].name)
        # ...and, last, its window's start and the commit it runs (block 51, section 3): this file names neither, as
        # one older code wrote would not.
        self.assertEqual(["its window: open", health.SPEEDS_LEAD] + TABLE + ["Alive · commit not written"],
                         rows[0].notes)


class TheWindowWritesItBesideItsRowTests(unittest.TestCase):
    def test_the_peer_file_carries_the_table(self) -> None:
        from tests.test_the_local_copy import ACopyFixture

        fixture = ACopyFixture("setUp")
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.addCleanup(shutil.rmtree, fixture.base, True)
        speeds.write(fixture.settings.storage.state_directory, measured(TODAY))
        fixture.refresh()
        health.peer_beat(fixture.settings, _dt.datetime.now(tz=_dt.timezone.utc), force=True)
        ends = time.monotonic() + 15
        while time.monotonic() < ends and any(t.name == "compass-peer-file" and t.is_alive()
                                              for t in threading.enumerate()):
            time.sleep(0.05)
        from compass import records

        said = json.loads((fixture.mirror / "peers" / records.machine_now() / "health.json").read_text(encoding="utf-8"))
        self.assertEqual([health.SPEEDS_LEAD] + TABLE, said["speeds"])


if __name__ == "__main__":
    unittest.main()
