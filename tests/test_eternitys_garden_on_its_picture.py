"""Eternity's Garden on the wiki's real map picture, lined up by a measured fit (block 34, section 6; item 182;
his "yes to the wiki picture fix" of 29 September).

The tile service's tiles of Eternity's Garden are the blurry world-map art, and the window drew its places
on a fog.  The wiki's picture is now the GROUND of such a map, placed through a least-squares fit of the
picture's own waypoint icons to the API's waypoints; a fit whose worst waypoint is over 12 px from its icon
fails and the map keeps its tiles.  The six no-tile maps keep their picture beside the places, as before.
"""

from __future__ import annotations

import json
import math
import struct
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass.sources import map_fit
from compass.sources import maps_without_tiles as mwt

from tests.compass_support import temp_root

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "compass" / "web"
RECT = ((1000.0, 2000.0), (3000.0, 4400.0))
SX, SY, OX, OY = 0.25, 0.26, -240.0, -510.0
WAYPOINTS = [{"name": f"WP {n}", "id": n, "x": x, "y": y}
             for n, (x, y) in enumerate(((1400.0, 2500.0), (2600.0, 2600.0), (1300.0, 3900.0), (2800.0, 4100.0),
                                         (2000.0, 3300.0)), start=1)]


def a_picture(width: int = 520, height: int = 660, icons: list[tuple[float, float]] | None = None) -> map_fit.Picture:
    """A made map picture: a green ground, a teal lake, and each icon as the game draws it - a cyan ring round
    a white centre, the ring 11 x 11."""
    spots = icons if icons is not None else [(SX * w["x"] + OX, SY * w["y"] + OY) for w in WAYPOINTS]

    def pixel(x: int, y: int) -> tuple[int, int, int]:
        for cx, cy in spots:
            dx, dy = abs(x - round(cx)), abs(y - round(cy))
            if dx <= 5 and dy <= 5:
                return (240, 255, 255) if dx <= 2 and dy <= 2 else (30, 230, 250)
        if 200 < x < 330 and 250 < y < 380:
            return (60, 100, 80)                      # the lake: teal, far from the icon's cyan
        return (70, 120, 40)
    return map_fit.Picture.from_rgb(width, height, pixel)


class TheFitIsMeasured(unittest.TestCase):
    def test_every_waypoint_found_and_the_transform_recovered(self) -> None:
        said = map_fit.fit(a_picture(), RECT, WAYPOINTS)
        self.assertTrue(said["passed"], said.get("why"))
        self.assertEqual(5, said["icons_found"])
        self.assertAlmostEqual(SX, said["scale_x"], places=3)
        self.assertAlmostEqual(SY, said["scale_y"], places=3)
        self.assertAlmostEqual(OX, said["offset_x"], delta=1.0)
        self.assertAlmostEqual(OY, said["offset_y"], delta=1.0)
        self.assertLessEqual(said["worst"], 1.0)
        self.assertEqual([w["name"] for w in WAYPOINTS], [w["name"] for w in said["waypoints"]])
        self.assertEqual(map_fit.WAY, said["way"])

    def test_a_worst_over_twelve_px_fails(self) -> None:
        spots = [(SX * w["x"] + OX, SY * w["y"] + OY) for w in WAYPOINTS]
        spots[4] = (spots[4][0] + 30.0, spots[4][1])    # one icon 30 px off: within reach, over 12 after the fit
        said = map_fit.fit(a_picture(icons=spots), RECT, WAYPOINTS)
        self.assertFalse(said["passed"])
        self.assertGreater(said["worst"], map_fit.WORST_PX)
        self.assertIn("over the 12 px allowed", said["why"])

    def test_a_waypoint_with_no_icon_fails_the_whole_fit(self) -> None:
        spots = [(SX * w["x"] + OX, SY * w["y"] + OY) for w in WAYPOINTS][:4]
        said = map_fit.fit(a_picture(icons=spots), RECT, WAYPOINTS)
        self.assertFalse(said["passed"])
        self.assertIn("no icon found for WP 5", said["why"])

    def test_fewer_than_four_waypoints_is_no_fit(self) -> None:
        said = map_fit.fit(a_picture(), RECT, WAYPOINTS[:3])
        self.assertFalse(said["passed"])
        self.assertIn("at least 4", said["why"])

    def test_the_lake_is_not_an_icon(self) -> None:
        found = map_fit.icons(map_fit.patches(a_picture(icons=[])))
        self.assertEqual([], found)

    def test_a_bmp_windows_writes_is_read(self) -> None:
        made = a_picture(width=30, height=20, icons=[(10.0, 8.0)])
        stride = (30 * 3 + 3) & ~3
        body = b"".join(made.row(y) + b"\0" * (stride - 90) for y in reversed(range(20)))
        raw = (b"BM" + struct.pack("<IHHI", 54 + len(body), 0, 0, 54)
               + struct.pack("<IiiHHIIiiII", 40, 30, 20, 1, 24, 0, len(body), 2835, 2835, 0, 0) + body)
        again = map_fit.Picture.from_bmp(raw)
        self.assertEqual((30, 20), (again.width, again.height))
        self.assertEqual([made.row(y) for y in range(20)], [again.row(y) for y in range(20)])


class Http:
    """The tile service and the wiki, stood in: zoom 8 answers nothing; zoom 7's middle tile is the same bytes
    on every floor (the world art), unless ``real`` names a floor with a picture of its own."""

    def __init__(self, picture: bytes = b"\xff\xd8\xffmade jpeg", real: int | None = None, above: bool = False) -> None:
        self.picture, self.real, self.above, self.asked = picture, real, above, []

    def get(self, url: str, headers: dict | None = None) -> SimpleNamespace:
        self.asked.append(url)
        if "wiki" in url:
            return SimpleNamespace(status=200, body=self.picture) if "Eternity" in url else SimpleNamespace(status=404, body=b"")
        parts = url.split("/")
        floor, zoom = int(parts[-4]), int(parts[-3])
        if zoom == 8:
            return SimpleNamespace(status=200 if self.above else 404, body=b"tile8" if self.above else b"")
        body = b"world art bytes" if floor != self.real else b"a real zone map"
        return SimpleNamespace(status=200, body=body)


class Found:
    def __init__(self, map_id: int = 1622, name: str = "Eternity's Garden") -> None:
        self.id, self.name, self.region, self.continent, self.floor = map_id, name, "Castora", 1, 1
        self.continent_rect = RECT

    def payload(self) -> dict:
        return {"places": [{"kind": "waypoint", **w} for w in WAYPOINTS] + [{"kind": "sector", "name": "An Area",
                                                                           "x": 1500.0, "y": 3000.0}]}


class TheSecondList(unittest.TestCase):
    def member(self, http: Http, before: dict | None = None) -> tuple[dict | None, mock.Mock]:
        log = mock.Mock()
        kept: dict = {}
        with mock.patch.object(map_fit, "decode", lambda body, work: a_picture()):
            row = mwt.MapsWithoutTilesSource(http).world_art_member(
                http, Found(), 1622, "Eternity's Garden", {1622: [1, 3, 2, 0]}, kept, before, temp_root(), log)
        return row, log

    def test_a_member_rechecked_and_fitted(self) -> None:
        http = Http()
        row, log = self.member(http)
        self.assertEqual(mwt.WORLD_ART, row["list"])
        self.assertTrue(row["ground"])
        self.assertTrue(row["tiles"]["world_art"])
        self.assertEqual([1, 3, 2, 0], row["tiles"]["floors"])
        self.assertEqual("Eternity's Garden map.jpg", row["picture_file"])
        self.assertLessEqual(row["fit"]["worst"], 1.0)
        asked_tiles = [u for u in http.asked if "tiles" in u]
        self.assertEqual(5, len(asked_tiles), "zoom 8 once, zoom 7's middle on each of the four floors")
        self.assertTrue(any("/1/1/8/" in u for u in asked_tiles))
        said = " ".join(str(c) for c in log.info.call_args_list)
        self.assertIn("fitted to its 5 waypoints", said)

    def test_a_member_that_gains_real_tiles_leaves_with_a_log_line(self) -> None:
        for http in (Http(real=2), Http(above=True)):
            row, log = self.member(http)
            self.assertIsNone(row)
            self.assertIn("left the world-art list", " ".join(str(c) for c in log.info.call_args_list))

    def test_a_new_picture_on_the_wiki_is_said(self) -> None:
        row, log = self.member(Http(), before={"picture_sha256": "an older picture"})
        self.assertIn("a new picture on the wiki", " ".join(str(c) for c in log.info.call_args_list))

    def test_a_failed_fit_keeps_the_tiles(self) -> None:
        log = mock.Mock()
        with mock.patch.object(map_fit, "decode", lambda body, work: a_picture(icons=[])):
            row = mwt.MapsWithoutTilesSource(Http()).world_art_member(
                Http(), Found(), 1622, "Eternity's Garden", {1622: [1]}, {}, None, temp_root(), log)
        self.assertFalse(row["ground"])
        self.assertIn("the fit failed", " ".join(str(c) for c in log.info.call_args_list))
        self.assertIsNone(mwt.WithoutTiles([row], {}).ground(1622))

    def test_a_candidate_is_logged_and_never_added(self) -> None:
        log = mock.Mock()
        source = mwt.MapsWithoutTilesSource(Http())
        maps = {1622: Found(), 9001: Found(9001, "A New Zone")}
        said = source.candidates(Http(), maps, {9001: [1, 2]}, [1622], log)
        self.assertEqual([9001], [c["map_id"] for c in said])
        self.assertIn("for the design chat; not added", " ".join(str(c) for c in log.info.call_args_list))
        self.assertNotIn(9001, mwt.WORLD_ART_MAPS)
        first = mock.Mock()
        self.assertEqual([], source.candidates(Http(), maps, {}, None, first))
        self.assertIn("no earlier list of maps", str(first.info.call_args_list))

    def test_the_no_tile_list_is_carried_over_as_it_stands(self) -> None:
        live = temp_root() / "maps-without-tiles.jsonl"
        head = {"what": "x", "checked": 1086, "maps": 1, "pictures": 1}
        picture = {"picture_file": "White Mantle Hideout map.jpg", "picture_sha256": "s", "picture": "/9j/"}
        rows = [{"map_id": 1202, "name": "White Mantle Hideout", "picture_file": "White Mantle Hideout map.jpg",
                 "why": "no tile"},
                {"map_id": 1622, "name": "Eternity's Garden", "list": mwt.WORLD_ART, "ground": True}]
        live.write_text("".join(json.dumps(r) + "\n" for r in [head, picture, *rows]), encoding="utf-8")
        carried = mwt.MapsWithoutTilesSource().carried(live)
        self.assertEqual(([1202], ["White Mantle Hideout map.jpg"], 1086),
                         ([r["map_id"] for r in carried[0]], list(carried[1]), carried[2]))
        live.write_text("".join(json.dumps(r) + "\n" for r in [{**head, "no_tile_rules": 4}, picture, *rows]),
                        encoding="utf-8")
        self.assertIsNone(mwt.MapsWithoutTilesSource().carried(live), "other rules: the pass runs again")

    def test_the_list_on_this_machine_keeps_the_two_apart(self) -> None:
        row, _ = self.member(Http())
        picture = {"picture_file": row["picture_file"], "picture": "/9j/4AAQ", "picture_sha256": row["picture_sha256"]}
        no_tile = {"map_id": 1202, "name": "White Mantle Hideout", "picture_file": row["picture_file"], "why": "x"}
        found = mwt.WithoutTiles([row, no_tile], {row["picture_file"]: picture})
        self.assertIn(1202, found)
        self.assertNotIn(1622, found, "a world-art map is not a map without tiles")
        self.assertEqual(1, len(found))
        self.assertIs(found.ground(1622), found.world_art[1622])
        self.assertIsNone(found.ground(1202))

    def test_what_it_counts_and_what_it_refuses(self) -> None:
        row, _ = self.member(Http())
        path = temp_root() / "maps-without-tiles.jsonl"
        head = {"what": "x", "checked": 1086, "world_art_checked": 1}
        bad = {**row, "map_id": 1623, "fit": {**row["fit"], "worst": 40.0, "passed": False}}
        picture = {"picture_file": row["picture_file"], "picture": "/9j/4AAQ", "picture_sha256": "s"}
        path.write_text("".join(json.dumps(r) + "\n" for r in [head, picture, row, bad]), encoding="utf-8")
        said = mwt.MapsWithoutTilesSource().validate(path)
        self.assertEqual((1, 2, 2), (said.counts["world_art_checked"], said.counts["world_art"], said.counts["grounds"]))
        self.assertEqual(["Eternity's Garden is drawn on its picture without a fit that holds"], said.problems)


class TheWindowDrawsItOnTheGround(unittest.TestCase):
    def test_the_payload_of_a_ground(self) -> None:
        from compass.server import AppState

        row = {"picture_file": "Eternity's Garden map.jpg", "picture_sha256": "9a44711a1de9e2fa72c2",
               "fit": {"scale_x": 1.171996, "scale_y": 1.172029, "offset_x": -3758.699, "offset_y": -70258.828,
                       "width": 2903, "height": 3759, "worst": 0.28}}
        said = AppState.map_ground_payload(Found(), row)
        self.assertEqual("wiki", said["ground"])
        self.assertEqual("/map-picture/1622?v=9a44711a1de9", said["url"])
        self.assertEqual({"scale_x": 1.171996, "scale_y": 1.172029, "offset_x": -3758.699, "offset_y": -70258.828},
                         said["fit"])
        self.assertEqual({"width": 2903, "height": 3759}, said["size"])
        self.assertTrue(said["places"])
        self.assertEqual("", said["words"])

    def test_the_server_draws_it_on_top_with_no_sector_names_and_asks_no_tiles(self) -> None:
        server = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        at = server.index("ground = without.ground(found.id)")
        part = server[at:server.index("if found.id in without:", at)]
        self.assertIn('payload["tiles"] = None', part)
        self.assertIn('if place.get("kind") != "sector"', part)
        self.assertIn("THIS_MAP_SOURCE_WIKI", part)
        self.assertIn("return payload", part, "returned before the tile service's zoom is ever asked")
        self.assertLess(at, server.index("zoom = cache.zoom_or_start("))

    def test_the_page_places_the_picture_through_the_fit(self) -> None:
        page = (WEB / "map.js").read_text(encoding="utf-8")
        self.assertIn('if (data.picture && data.picture.ground === "wiki") return "wiki";', page)
        self.assertIn("this.place(img, -f.offset_x / f.scale_x, -f.offset_y / f.scale_y,", page)
        self.assertIn("if (this.wikiGround()) this.scale = Math.min(this.scale, this.mostScale());", page)
        self.assertIn("if (!self.data || (!self.data.tiles && !self.wikiGround())) return;", page)
        self.assertIn("var most = self.mostScale(), least = self.leastScale();", page)
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertIn(".mapground {", css)

    def test_the_six_no_tile_maps_keep_their_picture_beside_the_places(self) -> None:
        from compass.server import AppState

        found = SimpleNamespace(id=1202, continent_rect=((0.0, 0.0), (10.0, 10.0)))
        without = mwt.WithoutTiles([{"map_id": 1202, "picture_file": "White Mantle Hideout map.jpg"}],
                                   {"White Mantle Hideout map.jpg": {"picture": "/9j/4AAQ"}})
        said = AppState.map_picture_payload(AppState.__new__(AppState), found, without)
        self.assertEqual(mwt.NOT_TO_THE_GRID, said["words"])
        self.assertFalse(said["places"])
        self.assertNotIn("ground", said)


class TheCheckAsksIt(unittest.TestCase):
    def test_the_contract_and_the_golden_question(self) -> None:
        contract = json.loads((ROOT / "compass" / "contracts" / "maps-without-tiles.json").read_text(encoding="utf-8"))
        self.assertIn("world_art_checked", [r["name"] for r in contract["requires"]])
        from compass.contracts.golden import ASKERS, load_questions

        self.assertIn("eternitys-garden-is-drawn-on-its-picture", ASKERS)
        self.assertIn("eternitys-garden-is-drawn-on-its-picture", [q.id for q in load_questions()])
        self.assertEqual(1622, next(iter(mwt.WORLD_ART_MAPS)))


if __name__ == "__main__":
    unittest.main()
