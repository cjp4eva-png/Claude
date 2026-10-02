"""The overlay's ground (overlay 3; THE list item 186, his 183): the feed's "ground" part.

The add-on draws on the ground of the map he is on, in the game's own metres (the frame it reads his place in), so
the feed hands it his saved trails of that map already turned into metres: the trails his map window draws, each
with its id, name, colour and loop, a point [x, z] - or [x, z, y] where a point carries a height - and nothing of
another map, nothing he hid. Worked out again only when the map or his trails file changes. And (section 6)
his marked places of that map from the add-on's places file, the needle's target in its order (his own target,
the character's parking spot when he is away from it, the appointment), the file's road to the NAS and the
keeper's entry that keeps it there for ever.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
import os
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import overlay, overlay_places
from compass.maps import places
from compass.maps.places import maps_on_disk

from tests.compass_support import temp_root
from tests.test_the_overlay_feed import AWindow, a_schedule
from tests.test_the_two_pcs_merge import TwoPCs
from tests.test_the_viewer import Heard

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
        ground = feed.keep(self.moment)["ground"]
        self.assertEqual((1558, []), (ground["map_id"], ground["trails"]),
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


# ---------------------------------------------------------------- section 6: "Compass: mark this place" --

#: Two places as the add-on writes them (its places line: overlay 3, section 6) - one of them Remamis's parking spot.
CRAB_BEACH = {"kind": "place", "id": "CHINO-DESKTOP-1759363800123", "at": "2026-10-02T00:10:00.123Z",
              "machine": "CHINO-DESKTOP", "map_id": 1288, "x": 120.5, "y": 12.25, "z": 300.75,
              "name": "the crab beach", "character": "Remamis", "parking": False}
REMAMIS_SPOT = {"kind": "place", "id": "CHINO-DESKTOP-1759363860456", "at": "2026-10-02T00:11:00.456Z",
                "machine": "CHINO-DESKTOP", "map_id": 1288, "x": 400.0, "y": 30.5, "z": 210.0,
                "name": "Remamis parks here", "character": "Remamis", "parking": True}


def places_folder(root: Path) -> Path:
    """The add-on's folder in the test's own tree, under a "Guild Wars 2" folder (the game installed)."""
    folder = root / "Documents" / "Guild Wars 2" / "addons" / "compass-overlay"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def mark(folder: Path, *rows: dict, raw: bytes = b"") -> Path:
    path = folder / "places.jsonl"
    with path.open("ab") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False).encode("utf-8") + b"\n")
        out.write(raw)
    return path


class TheMarkedPlaces(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        a_schedule(self.root)
        kourna_with_a_waypoint(self.root)
        self.window = AWindow(self.root)
        self.folder = places_folder(self.root)
        self.moment = _dt.datetime(2026, 10, 2, 0, 12, 0, tzinfo=UTC)
        self.env = mock.patch.dict(os.environ, {"COMPASS_OVERLAY_DIR": str(self.folder),
                                                "COMPASS_PATHS_ONLY_UNDER": str(self.root)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def playing(self, character: str, map_id: int, x: float, z: float) -> None:
        self.window.playing({"character": character, "map_id": map_id, "x": x, "y": 12.0, "z": z,
                             "facing": [0.0, 1.0]}, self.moment)

    def ground(self) -> dict:
        return overlay.Feed(self.window, clock=lambda: self.moment, fetch=None).keep(self.moment)["ground"]

    def test_the_file_read_the_newer_word_wins_and_a_broken_line_is_counted(self) -> None:
        path = mark(self.folder, CRAB_BEACH, REMAMIS_SPOT, dict(CRAB_BEACH, name="the crab beach, renamed"),
                    raw=b'{"kind": "place", "id": "half')
        found, skipped = overlay_places.read_places(path)
        self.assertEqual(["CHINO-DESKTOP-1759363860456", "CHINO-DESKTOP-1759363800123"], [p.id for p in found])
        self.assertEqual("the crab beach, renamed", found[1].name)
        self.assertEqual(1, skipped, "the half-written last line: passed over and counted, never guessed at")

    def test_the_ground_part_carries_both_places_with_their_continent_points(self) -> None:
        mark(self.folder, CRAB_BEACH, REMAMIS_SPOT)
        self.playing("Octavio Mesa", 1288, 104.0, 316.0)
        places = self.ground()["places"]
        self.assertEqual(["the crab beach", "Remamis parks here"], [p["name"] for p in places])
        self.assertEqual({"id": CRAB_BEACH["id"], "name": "the crab beach", "x": 120.5, "y": 12.25, "z": 300.75,
                          "character": "Remamis", "parking": False, "at": CRAB_BEACH["at"]},
                         {k: v for k, v in places[0].items() if k != "continent"})
        one_map = maps_on_disk(str(self.root / "reference"))[1288]
        back = overlay.target_in_metres(*places[0]["continent"], one_map)
        self.assertAlmostEqual(120.5, back[0], places=1)
        self.assertAlmostEqual(300.75, back[1], places=1)
        self.playing("Octavio Mesa", 1558, 0.0, 0.0)
        self.assertEqual([], self.ground()["places"], "another map: none of these")

    def test_the_needles_order(self) -> None:
        """186: his own target > the character's parking spot when he is on it and away > the appointment."""
        mark(self.folder, CRAB_BEACH, REMAMIS_SPOT)
        # 1. Nothing picked, Remamis on Kourna 300 m from her spot: the parking spot.
        self.playing("Remamis", 1288, 104.0, 316.0)
        needle = self.ground()["needle"]
        self.assertEqual(("parking spot", "Remamis parks here", True), (needle["kind"], needle["name"],
                                                                       needle["same_map"]))
        self.assertEqual({"x_m": 400.0, "z_m": 210.0, "y_m": 30.5, "map_id": 1288}, needle["target"])
        self.assertEqual(("Sun's Refuge Waypoint", "[&BCAIAAA=]"), (needle["waypoint"], needle["link"]),
                         "the map's waypoint nearest it")
        # 2. His own target picked in the overlay's settings: it, whatever else.
        (self.folder / "overlay.json").write_text(json.dumps({"needle_target": CRAB_BEACH["id"]}), encoding="utf-8")
        needle = self.ground()["needle"]
        self.assertEqual(("his target", "the crab beach"), (needle["kind"], needle["name"]))
        # 3. No pick, Remamis standing on her spot (within 10 m): the appointment.
        (self.folder / "overlay.json").write_text(json.dumps({}), encoding="utf-8")
        self.playing("Remamis", 1288, 403.0, 214.0)
        needle = self.ground()["needle"]
        self.assertEqual("appointment", needle["kind"])
        # ...and another character: never Remamis's spot.
        self.playing("Octavio Mesa", 1288, 104.0, 316.0)
        self.assertEqual("appointment", self.ground()["needle"]["kind"])
        # Remamis on another map: her spot, with its map and waypoint for the window's line.
        self.playing("Remamis", 1558, 0.0, 0.0)
        needle = self.ground()["needle"]
        self.assertEqual(("parking spot", False, None, "Domain of Kourna"),
                         (needle["kind"], needle["same_map"], needle["target"], needle["map"]))

    def test_no_file_no_places(self) -> None:
        self.playing("Remamis", 1288, 104.0, 316.0)
        ground = self.ground()
        self.assertEqual([], ground["places"])
        self.assertEqual("appointment", ground["needle"]["kind"])


def kourna_with_a_waypoint(root: Path) -> None:
    """Kourna again, with one waypoint (made numbers: the needle's line names the nearest)."""
    with_waypoint = dict(KOURNA, points_of_interest={"2080": {
        "name": "Sun's Refuge Waypoint", "type": "waypoint", "floor": 1, "coord": [66200.0, 61400.0], "id": 2080,
        "chat_link": "[&BCAIAAA=]"}})
    path = root / "reference" / "api-continents" / "continents.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"_compass": {"endpoint": "continents"}},
            {"id": 1, "compass_kind": "continent", "name": "Tyria", "continent_dims": [81920, 114688],
             "min_zoom": 0, "max_zoom": 8},
            {"id": 1, "compass_kind": "floor", "continent_id": 1,
             "regions": {"1": {"name": "Elona", "maps": {"1288": with_waypoint}}}}]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    maps_on_disk.cache_clear()
    places._WAYPOINTS.clear()


class ThePlacesRoadAndTheKeeper(TwoPCs):
    """The road home (the karma lines' road, no merge): the window on the PC he plays on appends the file's new whole
    lines to peers/<MACHINE>/places/places.jsonl on the NAS; the keeper on DEDICATED-PC keeps that file for ever."""

    def setUp(self) -> None:
        super().setUp()
        self.folder = places_folder(self.viewer_root)
        self.env = mock.patch.dict(os.environ, {"COMPASS_OVERLAY_DIR": str(self.folder)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def nas_copy(self) -> Path:
        return self.mirror / "peers" / "CHINO-DESKTOP" / "places" / "places.jsonl"

    def test_the_nas_copy_is_the_add_on_file_byte_for_byte_and_grows_with_it(self) -> None:
        source = mark(self.folder, CRAB_BEACH)
        said = self.refresh_b(minutes=2)
        self.assertEqual(1, said["places"])
        self.assertEqual(source.read_bytes(), self.nas_copy().read_bytes())
        mark(self.folder, REMAMIS_SPOT)
        self.assertEqual(1, self.refresh_b(minutes=3)["places"], "only the new line")
        self.assertEqual(source.read_bytes(), self.nas_copy().read_bytes())
        self.assertEqual(0, self.refresh_b(minutes=4)["places"])

    def test_the_keeper_keeps_it_with_its_manifest_line(self) -> None:
        from compass.keeper import MANIFEST, Keeper, kind_of
        from compass.published_parts import keeper_parts

        mark(self.folder, CRAB_BEACH, REMAMIS_SPOT)
        self.refresh_b(minutes=2)
        settings = dataclasses.replace(self.producer, storage=dataclasses.replace(
            self.producer.storage, keeper_directory=str(self.base / "nas-kept")))
        keeper = Keeper(self.base / "nas-kept", Path(settings.storage.state_directory) / "market", log=Heard())
        part = {p.name: p for p in keeper_parts(settings, keeper)}["kept-places"]
        self.assertEqual([(self.nas_copy(), "places/CHINO-DESKTOP/places.jsonl")], part.files())
        keeper.publish(part)
        kept_copy = self.base / "nas-kept" / "places" / "CHINO-DESKTOP" / "places.jsonl"
        self.assertEqual(self.nas_copy().read_bytes(), kept_copy.read_bytes())
        manifest = json.loads((self.base / "nas-kept" / MANIFEST).read_text(encoding="utf-8"))
        entry = manifest["files"]["places/CHINO-DESKTOP/places.jsonl"]
        self.assertEqual(len(kept_copy.read_bytes()), entry["size"])
        self.assertEqual("places", kind_of("places/CHINO-DESKTOP/places.jsonl"))


if __name__ == "__main__":
    unittest.main()
