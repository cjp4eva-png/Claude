"""The overlay's ground (overlay 3; THE list item 186, his 183): the feed's "ground" part.

The add-on draws on the ground of the map he is on, in the game's own metres (the frame it reads his place in), so
the feed hands it his saved trails of that map already turned into metres: the trails his map window draws, each
with its id, name, colour and loop, a point [x, z] - or [x, z, y] where a point carries a height - and nothing of
another map, nothing he hid. Worked out again only when the map or his trails file changes.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import time
import unittest
from pathlib import Path

from compass import overlay
from compass.maps import places
from compass.maps.places import maps_on_disk

from tests.compass_support import temp_root
from tests.test_the_overlay_feed import AWindow, a_schedule

UTC = _dt.timezone.utc

#: Domain of Kourna as his map data has it (store\reference\api-maps\maps.jsonl line 772, the facts' part 3).
KOURNA = {"id": 1288, "name": "Domain of Kourna", "default_floor": 1,
          "continent_rect": [[63624.0, 59572.0], [67720.0, 64308.0]],
          "map_rect": [[-49152.0, -55296.0], [49152.0, 58368.0]],
          "points_of_interest": {}, "sectors": {}, "mastery_points": [], "tasks": {}, "skill_challenges": [],
          "adventures": []}
#: firefly's first point, and its metres by the facts' own sum (scratch ground_numbers.py): x 104.571, z 316.329.
FIREFLY_FIRST = [65843.53972318096, 61485.08797087646]


def kourna_on_disk(root: Path) -> None:
    path = root / "reference" / "api-continents" / "continents.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"_compass": {"endpoint": "continents"}},
            {"id": 1, "compass_kind": "continent", "name": "Tyria", "continent_dims": [81920, 114688],
             "min_zoom": 0, "max_zoom": 8},
            {"id": 1, "compass_kind": "floor", "continent_id": 1,
             "regions": {"1": {"name": "Elona", "maps": {"1288": KOURNA}}}}]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    maps_on_disk.cache_clear()
    places._WAYPOINTS.clear()


def a_trail(name: str, points: list, *, map_id: int = 1288, loop: bool = False, shown: bool = True,
            colour: str = "teal", trail_id: str = "") -> dict:
    return {"map_id": map_id, "name": name, "colour": colour, "points": points, "stops": [], "loop": loop,
            "numbers": True, "shown": shown, "made_by": "clicked", "id": trail_id or f"t-{name}",
            "changed_at": "2026-09-23T03:33:00+00:00", "changed_on": "CHINO-DESKTOP"}


def his_trails_file(root: Path, trails: list[dict]) -> Path:
    path = root / "state" / "trails" / "trails.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"what": "made", "written_at": "2026-09-23T03:41:43+00:00", "trails": trails}),
                    encoding="utf-8")
    return path


def a_walk(start: list, count: int, step: float = 30.0) -> list:
    return [[start[0] + step * n, start[1] + step * n * 0.5] for n in range(count)]


class TheGroundPart(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        a_schedule(self.root)
        kourna_on_disk(self.root)
        self.window = AWindow(self.root)
        self.moment = _dt.datetime(2026, 10, 1, 20, 36, 38, tzinfo=UTC)

    def playing_on(self, map_id: int) -> None:
        self.window.playing({"character": "Remamis", "map_id": map_id, "x": 104.0, "z": 316.0,
                             "facing": [0.0, 1.0]}, self.moment)

    def test_a_trail_point_in_the_games_metres(self) -> None:
        """The needle's own sum turned on a trail's point: firefly's first is 104.571 m east, 316.329 m north."""
        one_map = maps_on_disk(str(self.root / "reference"))[1288]
        self.assertEqual([104.571, 316.329], overlay.point_in_metres(FIREFLY_FIRST, one_map))
        self.assertEqual([104.571, 316.329, 46.8], overlay.point_in_metres(FIREFLY_FIRST + [46.8], one_map),
                         "a point with a height keeps it: [x, z, y]")
        self.assertIsNone(overlay.point_in_metres(["a", 1], one_map))

    def test_the_trails_of_his_map_in_metres_and_nothing_else(self) -> None:
        his_trails_file(self.root, [
            a_trail("firefly", [FIREFLY_FIRST] + a_walk(FIREFLY_FIRST, 10)[1:], loop=True),
            a_trail("firefly 2", a_walk([65000.0, 60000.0], 10)),
            a_trail("firefly 3", a_walk([66000.0, 62000.0], 8), loop=True, colour="amber"),
            a_trail("hidden", a_walk([65000.0, 61000.0], 4), shown=False),
            a_trail("elsewhere", a_walk([30000.0, 20000.0], 5), map_id=1558),
            a_trail("one point", [FIREFLY_FIRST])])
        self.playing_on(1288)
        ground = overlay.Feed(self.window, clock=lambda: self.moment, fetch=None).keep(self.moment)["ground"]
        self.assertEqual(1288, ground["map_id"])
        self.assertEqual(["firefly", "firefly 2", "firefly 3"], [t["name"] for t in ground["trails"]],
                         "his map's shown lines only: not the hidden one, not another map's, not a single point")
        self.assertEqual([10, 10, 8], [len(t["points"]) for t in ground["trails"]])
        first = ground["trails"][0]
        self.assertEqual({"id": "t-firefly", "name": "firefly", "colour": "teal", "loop": True}, {
            k: first[k] for k in ("id", "name", "colour", "loop")})
        self.assertEqual([104.571, 316.329], first["points"][0])
        self.assertEqual("amber", ground["trails"][2]["colour"])
        self.assertLess(len(json.dumps(ground, separators=(",", ":"))), 1500, "a small part: under 1.5 KB here")

    def test_no_game_here_no_ground_and_another_map_no_trails(self) -> None:
        his_trails_file(self.root, [a_trail("firefly", a_walk(FIREFLY_FIRST, 10))])
        feed = overlay.Feed(self.window, clock=lambda: self.moment, fetch=None)
        self.assertIsNone(feed.keep(self.moment)["ground"], "the game does not run here: null")
        self.playing_on(1558)
        self.assertEqual({"map_id": 1558, "trails": []}, feed.keep(self.moment)["ground"],
                         "a map with no trail of his (and not in this map data): none")

    def test_worked_out_again_only_when_the_map_or_the_file_changes(self) -> None:
        path = his_trails_file(self.root, [a_trail("firefly", a_walk(FIREFLY_FIRST, 10))])
        self.playing_on(1288)
        feed = overlay.Feed(self.window, clock=lambda: self.moment, fetch=None)
        first = feed.keep(self.moment)["ground"]
        read = []
        before = overlay.his_trail_rows
        try:
            overlay.his_trail_rows = lambda state_dir: read.append(state_dir) or before(state_dir)
            self.assertEqual(first, feed.keep(self.moment)["ground"])
            self.assertEqual([], read, "the same map and file: not read again")
            his_trails_file(self.root, [a_trail("firefly", a_walk(FIREFLY_FIRST, 10)), a_trail("new", a_walk(
                [65100.0, 60100.0], 3))])
            stat = path.stat()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
            again = feed.keep(self.moment)["ground"]
            self.assertEqual(1, len(read), "the file changed: read once")
            self.assertEqual(["firefly", "new"], [t["name"] for t in again["trails"]])
        finally:
            overlay.his_trail_rows = before

    def test_the_answer_carries_it(self) -> None:
        his_trails_file(self.root, [a_trail("firefly", a_walk(FIREFLY_FIRST, 10))])
        self.playing_on(1288)
        feed = overlay.Feed(self.window, clock=lambda: self.moment, fetch=None)
        feed.keep(self.moment)
        answer = feed.answer(self.moment)
        self.assertEqual(1288, answer["ground"]["map_id"])
        self.assertEqual("firefly", answer["ground"]["trails"][0]["name"])


if __name__ == "__main__":
    unittest.main()
