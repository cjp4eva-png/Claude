"""(10.3) The fixed places, from the map data already on this PC.

``api-continents`` carries, for every map of every floor, the waypoints, vistas
and landmarks, the hero challenges, the mastery points, the hearts, the
adventures and the sector names, each at a coordinate in **continent pixels** -
the same pixels the tiles are measured in.  So a waypoint goes on the picture
with no conversion at all.

Nothing here reaches the network, which is what makes the map work on a PC away
from home: every copy of Compass has this folder.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.maps.places import (ADVENTURE, HEART, HERO, LANDMARK, LEGEND, MASTERY, NONE_HERE,
                                 SECTOR, SHAPES, VISTA, WAYPOINT, MapPlaces, Place, map_named,
                                 maps_on_disk, to_continent, to_map_coords)

from tests.compass_support import outside_the_test_folder, temp_root

#: Bava Nisos, cut down to one of each thing, in the shape api-continents has.
BAVA = {
    "id": 1574, "name": "Bava Nisos", "default_floor": 1, "min_level": 80, "max_level": 80,
    "continent_rect": [[35720, 10344], [38280, 12904]],
    "map_rect": [[-30720, -30720], [30720, 30720]],
    "label_coord": [37000, 11624],
    "points_of_interest": {
        "3935": {"name": "Southern Organ Chamber", "type": "landmark", "floor": 1,
                 "coord": [37223.5, 12349.5], "id": 3935, "chat_link": "[&BF8PAAA=]"},
        "3937": {"name": "Mantle's Arrival Waypoint", "type": "waypoint", "floor": 1,
                 "coord": [36051.3, 11654.2], "id": 3937, "chat_link": "[&BGEPAAA=]"},
        "3949": {"name": "Hidden Nodule Waypoint", "type": "waypoint", "floor": 1,
                 "coord": [37988.2, 12288.6], "id": 3949, "chat_link": "[&BG0PAAA=]"},
        "3941": {"name": "Mirror Nexus", "type": "vista", "floor": 1,
                 "coord": [36300.0, 11200.0], "id": 3941, "chat_link": "[&BGUPAAA=]"},
    },
    "sectors": {"2072": {"name": "Mantle's Arrival", "level": 80, "coord": [36083.2, 11620.2],
                         "id": 2072, "chat_link": "[&BBgIAAA=]"}},
    "mastery_points": [{"coord": [36332.7, 11543.4], "id": 874, "region": "Wild"}],
    "tasks": {},
    "skill_challenges": [],
    "adventures": [],
}

#: A map with the things Bava Nisos has none of.
OASIS = {
    "id": 1210, "name": "Crystal Oasis", "default_floor": 1,
    "continent_rect": [[58000, 42000], [62000, 46000]],
    "map_rect": [[-30720, -30720], [30720, 30720]],
    "points_of_interest": {},
    "sectors": {},
    "mastery_points": [{"coord": [59018.6, 43615.5], "id": 391, "region": "Desert"}],
    "tasks": {"5": {"objective": "Give aid to the refugees at Marifa Camp.", "level": 80,
                    "coord": [59259, 44140.3], "id": 5, "chat_link": "[&BCcJAAA=]"}},
    "skill_challenges": [{"coord": [59411.2, 42953.6], "id": "2-0"}],
    "adventures": [{"name": "Sand Sharks", "coord": [59000, 43000], "id": "a-1",
                    "description": "Race the sharks."}],
}


def _his_reference() -> "Path | None":
    """The reference folder this machine really has, or None.

    Read the way every program reads it; nothing here writes to it.
    """
    try:
        from gw2api.settings import load_settings

        with outside_the_test_folder("the map truths read his own map data on this machine; "
                                     "they only read"):
            folder = Path(load_settings().reference.directory)
    except Exception:                            # noqa: BLE001 - no settings is a skip
        return None
    return folder if (folder / "api-continents" / "continents.jsonl").is_file() else None


def a_folder(*maps, region: str = "Janthir", continent: int = 1, floor: int = 0) -> Path:
    root = temp_root()
    path = root / "reference" / "api-continents" / "continents.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {"_compass": {"endpoint": "continents"}},
        {"id": continent, "compass_kind": "continent", "name": "Tyria",
         "continent_dims": [81920, 114688], "min_zoom": 0, "max_zoom": 8},
        {"id": floor, "compass_kind": "floor", "continent_id": continent,
         "regions": {"1": {"name": region, "maps": {str(m["id"]): m for m in maps}}}},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    maps_on_disk.cache_clear()
    return root / "reference"


class WhatIsDrawnOnAMapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = a_folder(BAVA)
        self.map = map_named(self.folder, "Bava Nisos")

    def test_the_map_is_found_by_its_name(self) -> None:
        self.assertIsNotNone(self.map)
        self.assertEqual(1574, self.map.id)
        self.assertEqual("Janthir", self.map.region)
        self.assertEqual(1, self.map.continent)

    def test_the_floor_is_the_one_the_game_draws_it_on(self) -> None:
        """Bava Nisos is on four floors and its default_floor is 1; the tiles
        come from that one."""
        self.assertEqual(1, self.map.floor)

    def test_a_waypoint_carries_its_name_its_place_and_its_chat_code(self) -> None:
        waypoints = {p.name: p for p in self.map.of(WAYPOINT)}
        self.assertEqual({"Mantle's Arrival Waypoint", "Hidden Nodule Waypoint"}, set(waypoints))
        found = waypoints["Mantle's Arrival Waypoint"]
        self.assertEqual((36051.3, 11654.2), (found.x, found.y))
        self.assertEqual("[&BGEPAAA=]", found.chat_link)

    def test_every_kind_is_read_and_shaped_as_the_board_draws_it(self) -> None:
        self.assertEqual("dot", SHAPES[WAYPOINT])
        self.assertEqual("triangle", SHAPES[VISTA])
        self.assertEqual("small dot", SHAPES[LANDMARK])
        self.assertEqual("diamond", SHAPES[MASTERY])
        self.assertEqual("name", SHAPES[SECTOR])
        self.assertEqual("dot", self.map.of(WAYPOINT)[0].shape)
        self.assertEqual("diamond", self.map.of(MASTERY)[0].shape)

    def test_a_sector_is_a_name_at_a_coordinate(self) -> None:
        sector = self.map.of(SECTOR)[0]
        self.assertEqual("Mantle's Arrival", sector.name)
        self.assertEqual((36083.2, 11620.2), (sector.x, sector.y))

    def test_a_mastery_point_carries_its_region(self) -> None:
        point = self.map.of(MASTERY)[0]
        self.assertEqual("Wild", point.extra["region"])

    def test_the_kinds_a_map_has_none_of_are_simply_absent(self) -> None:
        self.assertEqual([], self.map.of(HERO))
        self.assertEqual([], self.map.of(HEART))
        self.assertEqual([], self.map.of(ADVENTURE))
        self.assertEqual("none on this map", NONE_HERE)

    def test_and_the_ones_another_map_has_are_read_too(self) -> None:
        other = map_named(a_folder(OASIS, region="Crystal Desert"), "Crystal Oasis")
        self.assertEqual(1, len(other.of(HERO)))
        self.assertEqual(1, len(other.of(HEART)))
        self.assertEqual(1, len(other.of(ADVENTURE)))
        self.assertEqual("Give aid to the refugees at Marifa Camp.", other.of(HEART)[0].name)
        self.assertEqual("Sand Sharks", other.of(ADVENTURE)[0].name)


class OnHisOwnMapDataTests(unittest.TestCase):
    """The block's own truth, on the folder the refresh job keeps.

    The folder comes from the settings, never typed in here: a path
    written into a test is wrong on the next machine, the same way a date
    written into one is wrong the day it passes.
    """

    def setUp(self) -> None:
        folder = _his_reference()
        if folder is None:
            self.skipTest("the map data is not on this machine")
        maps_on_disk.cache_clear()
        self.map = map_named(folder, "Bava Nisos")

    def test_bava_nisos_holds_what_the_data_says_it_holds(self) -> None:
        self.assertIsNotNone(self.map)
        counts = self.map.counts()
        self.assertEqual(2, counts.get(WAYPOINT))
        self.assertEqual(3, counts.get(VISTA))
        self.assertEqual(10, counts.get(LANDMARK))
        self.assertEqual(6, counts.get(MASTERY))
        self.assertEqual(9, counts.get(SECTOR))
        self.assertIsNone(counts.get(HERO), "no hero challenges on this map")

    def test_and_mantles_arrival_is_where_the_data_puts_it(self) -> None:
        found = next(p for p in self.map.of(WAYPOINT) if p.name == "Mantle's Arrival Waypoint")
        self.assertEqual((36051, 11654), (round(found.x), round(found.y)))
        self.assertEqual("[&BGEPAAA=]", found.chat_link)


class TheCoordinateConversionTests(unittest.TestCase):
    """Map coordinates are the game's inches; the map is drawn in continent pixels."""

    MAP = [[-30720, -30720], [30720, 30720]]
    CONTINENT = [[35720, 10344], [38280, 12904]]

    def test_the_middle_of_the_map_is_the_middle_of_the_rectangle(self) -> None:
        self.assertEqual((37000.0, 11624.0), to_continent(0, 0, self.MAP, self.CONTINENT))

    def test_the_corners_land_on_the_corners(self) -> None:
        """The map rectangle's top is its larger y and continent y grows
        downwards, so the y term is subtracted.  That is the sign a person gets
        wrong once and never again."""
        self.assertEqual((35720.0, 10344.0), to_continent(-30720, 30720, self.MAP, self.CONTINENT))
        self.assertEqual((38280.0, 12904.0), to_continent(30720, -30720, self.MAP, self.CONTINENT))

    def test_north_is_up(self) -> None:
        _, higher = to_continent(0, 10000, self.MAP, self.CONTINENT)
        _, lower = to_continent(0, -10000, self.MAP, self.CONTINENT)
        self.assertLess(higher, lower, "a larger map y is further up the picture")

    def test_it_goes_back_the_way_it_came(self) -> None:
        there = to_continent(-22768.8, -724.8, self.MAP, self.CONTINENT)
        back = to_map_coords(*there, self.MAP, self.CONTINENT)
        self.assertAlmostEqual(-22768.8, back[0], places=3)
        self.assertAlmostEqual(-724.8, back[1], places=3)

    def test_a_rectangle_of_no_width_is_not_a_crash(self) -> None:
        self.assertEqual((0.0, 0.0), to_continent(5, 5, [[0, 0], [0, 0]], [[0, 0], [0, 0]]))


class WhatTheScreenIsHandedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.payload = map_named(a_folder(BAVA), "Bava Nisos").payload()

    def test_the_map_its_region_and_its_rectangle(self) -> None:
        self.assertEqual(1574, self.payload["id"])
        self.assertEqual("Bava Nisos", self.payload["name"])
        self.assertEqual("Janthir", self.payload["region"])
        self.assertEqual({"left": 35720, "top": 10344, "right": 38280, "bottom": 12904},
                         self.payload["rect"])

    def test_every_place_with_its_shape_and_its_code(self) -> None:
        waypoint = next(p for p in self.payload["places"] if p["kind"] == WAYPOINT
                        and p["name"] == "Mantle's Arrival Waypoint")
        self.assertEqual("dot", waypoint["shape"])
        self.assertEqual("[&BGEPAAA=]", waypoint["chat_link"])
        self.assertEqual(36051.3, waypoint["x"])

    def test_the_counts_for_the_places_card(self) -> None:
        self.assertEqual({LANDMARK: 1, WAYPOINT: 2, VISTA: 1, MASTERY: 1, SECTOR: 1},
                         self.payload["counts"])

    def test_and_the_legend_under_the_map_in_the_boards_order(self) -> None:
        # Each entry also carries the icon it draws with now (block 4, 3.1); the
        # shape stays for a machine that has not loaded the icons yet.
        self.assertEqual([{"kind": "waypoint", "shape": "dot", "icon": "waypoint"},
                          {"kind": "vista", "shape": "triangle", "icon": "vista"},
                          {"kind": "landmark", "shape": "small dot", "icon": "landmark"},
                          {"kind": "mastery point", "shape": "diamond", "icon": "mastery:none"},
                          {"kind": "sector", "shape": "SECTOR names", "icon": ""}],
                         self.payload["legend"])
        self.assertEqual(5, len(LEGEND))


class NothingHereReachesTheNetworkTests(unittest.TestCase):
    """The owner's requirement of 10 September: it works on a PC away from home."""

    def test_the_reader_opens_one_file_and_nothing_else(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "maps" /
                "places.py").read_text(encoding="utf-8")
        for mark in ("http", "urlopen", "requests", "HttpClient"):
            self.assertNotIn(mark, said, f"places.py must not know about {mark}")

    def test_a_folder_with_no_map_data_is_no_maps_and_no_crash(self) -> None:
        maps_on_disk.cache_clear()
        self.assertEqual({}, maps_on_disk(str(temp_root() / "nothing")))
        self.assertIsNone(map_named(temp_root() / "nothing", "Bava Nisos"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
