"""(10.2) The picture: ArenaNet's own map, at the zoom where it is drawn.

Measured on 15 September: the API reports ``max_zoom`` 8 for Tyria and zoom 8
answers 404; zoom 7 is where a zone is drawn as the game draws it.  The wider
levels carry the world-map art, which for Bava Nisos is the titan's body and
reads as fog - a picture that looks like a broken map rather than a map of
somewhere else.  So the closest zoom that answers is probed once per continent,
written down, and nothing wider is ever drawn for a zone.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.maps.tiles import (HOSTS, NO_TILE, TILE, ZOOM_FILENAME, Tile, TileCache, Tiles,
                                tile_size, tiles_for)
from compass.http import HttpError

from tests.compass_support import make_settings, temp_root

#: Bava Nisos, as api-continents has it on this PC.
BAVA = [[35720, 10344], [38280, 12904]]
CONTINENT, FLOOR = 1, 1


class Answer:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.status = 200


class FakeHttp:
    """The tile service, with a zoom it refuses and a row above the floor."""

    def __init__(self, *, closest: int = 7, missing: set[str] | None = None,
                 only: set[tuple[int, int, int]] | None = None) -> None:
        self.closest = closest
        self.missing = missing or set()
        #: (zoom, x, y) triples that are the ONLY tiles this service has - for the
        #: shape of a map drawn at one place and nowhere else (block 7, section 5).
        self.only = only
        self.asked: list[str] = []

    def get(self, url: str, **kwargs):           # noqa: ANN001, ARG002
        self.asked.append(url)
        parts = url.rsplit("/", 5)[-5:]
        zoom = int(parts[2])
        key = "/".join(parts)
        if self.only is not None:
            at = (zoom, int(parts[3]), int(parts[4].split(".")[0]))
            if at not in self.only:
                raise HttpError("not found", url=url, status=404)
            return Answer(f"tile {key}".encode())
        if zoom > self.closest or key in self.missing:
            raise HttpError("not found", url=url, status=404)
        return Answer(f"tile {key}".encode())


class WhichTilesAZoneNeedsTests(unittest.TestCase):
    def test_one_continent_pixel_is_one_tile_pixel_at_the_closest_zoom(self) -> None:
        self.assertEqual(256, tile_size(7, 7))
        self.assertEqual(512, tile_size(6, 7))
        self.assertEqual(1024, tile_size(5, 7))

    def test_bava_nisos_is_a_hundred_and_twenty_one_tiles_with_no_margin(self) -> None:
        """The block's own figure, before the margin."""
        (x0, y0, x1, y1), coords = tiles_for(BAVA, 7, 7, margin=0)
        self.assertEqual((139, 40, 149, 50), (x0, y0, x1, y1))
        self.assertEqual(121, len(coords))

    def test_and_a_tile_of_margin_round_it(self) -> None:
        """The edge of the map is part of the picture: the road out of a zone
        should not stop in mid-air."""
        (x0, y0, x1, y1), coords = tiles_for(BAVA, 7, 7)
        self.assertEqual((138, 39, 150, 51), (x0, y0, x1, y1))
        self.assertEqual(169, len(coords))

    def test_the_margin_never_asks_for_a_tile_before_the_first(self) -> None:
        (x0, y0, _, _), _ = tiles_for([[0, 0], [256, 256]], 7, 7)
        self.assertEqual((0, 0), (x0, y0))

    def test_a_wider_zoom_needs_fewer_and_bigger_tiles(self) -> None:
        _, coords = tiles_for(BAVA, 6, 7, margin=0)
        self.assertLess(len(coords), 121)


class TheClosestZoomIsProbedOnceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.http = FakeHttp(closest=7)
        self.cache = TileCache(self.settings, http=self.http)

    def test_the_zoom_the_api_claims_is_asked_and_refused(self) -> None:
        self.assertEqual(7, self.cache.closest_zoom(CONTINENT, FLOOR, (139, 40), highest=8))
        self.assertEqual(["8", "7"], [u.rsplit("/", 3)[1] for u in self.http.asked])

    def test_and_written_down_so_it_is_asked_once(self) -> None:
        self.cache.closest_zoom(CONTINENT, FLOOR, (139, 40), highest=8)
        asked = len(self.http.asked)
        self.cache.closest_zoom(CONTINENT, FLOOR, (139, 40), highest=8)
        self.assertEqual(asked, len(self.http.asked), "it did not ask again")

        again = TileCache(self.settings, http=self.http)
        self.assertEqual(7, again.closest_zoom(CONTINENT, FLOOR, (139, 40), highest=8))
        self.assertEqual(asked, len(self.http.asked), "nor did a new cache")

    def test_more_than_one_tile_may_be_asked_about_at_each_zoom(self) -> None:
        """Block 7, section 5: the window asked about one tile - the top-left corner
        of the map - and Mistlock Sanctuary's corner answers 404 at every zoom while
        its middle answers 200 at zoom 7, so the window took the API's word for the
        zoom and drew the whole map as a grid of "no tile" squares."""
        http = FakeHttp(closest=7, only={(7, 200, 60)})
        cache = TileCache(self.settings, http=http)
        self.assertEqual(7, cache.closest_zoom(CONTINENT, FLOOR, [(139, 40), (200, 60)], highest=8),
                         "the second tile answered, so the zoom is the one it answered at")

    def test_the_window_asks_about_the_middle_first_then_the_corners(self) -> None:
        from compass.server import _probe_tiles_for
        from compass.maps.places import MapPlaces
        from compass.sources.maps_without_tiles import CORNER_PROBES, tiles_of

        found = MapPlaces(id=1206, name="Mistlock Sanctuary", region="Fractals of the Mists",
                          continent=1, floor=-31,
                          continent_rect=((46368, 33520), (48416, 35568)),
                          map_rect=((0, 0), (100, 100)))
        said = _probe_tiles_for(found)
        self.assertEqual(CORNER_PROBES, len(said))
        self.assertEqual(tiles_of(found.continent_rect, 7)[:CORNER_PROBES], said)
        self.assertNotEqual((181, 130), said[0], "the corner is no longer what it asks about first")
        self.assertIn((180, 129), said, "and the corners are still asked about")

    def test_the_file_says_what_it_is_for(self) -> None:
        self.cache.closest_zoom(CONTINENT, FLOOR, (139, 40), highest=8)
        said = json.loads((self.root / "reference" / "tiles" / ZOOM_FILENAME)
                          .read_text(encoding="utf-8"))
        # Per continent and floor since block 4, section 3.7: the service answers
        # different zooms on different floors of the Mists.
        self.assertEqual({f"{CONTINENT}/{FLOOR}": 7}, said["closest"])
        self.assertIn("The API reports one it does not serve", said["what"])

    def test_a_zoom_written_down_before_it_was_kept_per_floor_still_answers(self) -> None:
        from compass.maps.tiles import ZOOM_FILENAME as NAME

        path = self.root / "reference" / "tiles" / NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"what": "the old shape", "closest": {str(CONTINENT): 7}}),
                        encoding="utf-8")
        cache = TileCache(self.settings, http=self.http)
        asked = len(self.http.asked)
        self.assertEqual(7, cache.closest_zoom(CONTINENT, FLOOR, (139, 40), highest=8))
        self.assertEqual(asked, len(self.http.asked), "nothing was asked again")

    def test_the_whole_ladder_is_tried_even_when_the_api_claims_less(self) -> None:
        """Measured on 17 September: the API says continent 2 stops at zoom 6, and
        6 answers nothing for Armistice Bastion's floor while 7 answers the map."""
        http = FakeHttp(closest=7)
        cache = TileCache(self.settings, http=http)
        self.assertEqual(7, cache.closest_zoom(CONTINENT, FLOOR, (139, 40), highest=6))
        self.assertIn("7", [u.rsplit("/", 3)[1] for u in http.asked])

    def test_a_continent_that_answers_nothing_still_gives_a_number(self) -> None:
        """Every tile will be the "no tile" square, and it says so rather than
        leaving the arithmetic without a zoom."""
        cache = TileCache(self.settings, http=FakeHttp(closest=-1))
        self.assertEqual(8, cache.closest_zoom(CONTINENT, FLOOR, (139, 40), highest=8))

    def test_nothing_is_ever_drawn_from_a_wider_level(self) -> None:
        """The whole point: the wider levels are the world-map art."""
        zoom = self.cache.closest_zoom(CONTINENT, FLOOR, (139, 40), highest=8)
        picture = Tiles(CONTINENT, FLOOR, BAVA, zoom, zoom)
        self.assertEqual({7}, {t.zoom for t in picture})


class FetchedOnceAndKeptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.http = FakeHttp(closest=7)
        self.cache = TileCache(self.settings, http=self.http)
        self.tile = Tile(CONTINENT, FLOOR, 7, 144, 45)

    def test_the_first_ask_fetches_it_and_keeps_it(self) -> None:
        self.assertEqual(b"tile 1/1/7/144/45.jpg", self.cache.bytes_for(self.tile))
        kept = self.root / "reference" / "tiles" / "1" / "1" / "7" / "144" / "45.jpg"
        self.assertTrue(kept.is_file())
        counts = self.cache.counts
        self.assertEqual({"asked": 1, "fetched": 1, "missing": 0},
                         {k: counts[k] for k in ("asked", "fetched", "missing")})

    def test_and_the_second_reads_it_off_the_disk(self) -> None:
        self.cache.bytes_for(self.tile)
        asked = len(self.http.asked)
        self.assertEqual(b"tile 1/1/7/144/45.jpg", self.cache.bytes_for(self.tile))
        self.assertEqual(asked, len(self.http.asked))

    def test_a_second_open_of_the_same_map_fetches_none(self) -> None:
        """The block's own truth, with the request count quoted."""
        picture = Tiles(CONTINENT, FLOOR, BAVA, 7, 7)
        for tile in picture:
            self.cache.bytes_for(tile)
        self.assertEqual(169, self.cache.counts["fetched"])

        again = TileCache(self.settings, http=self.http)
        for tile in Tiles(CONTINENT, FLOOR, BAVA, 7, 7):
            again.bytes_for(tile)
        self.assertEqual(0, again.counts["fetched"], "a second open fetched nothing at all")
        self.assertEqual(169, again.counts["asked"])

    def test_a_tile_the_service_does_not_have_is_no_tile_and_not_a_crash(self) -> None:
        """A row above the floor's clamped view answers 404.  That is an answer."""
        cache = TileCache(self.settings, http=FakeHttp(missing={"1/1/7/144/45.jpg"}))
        self.assertIsNone(cache.bytes_for(self.tile))
        self.assertEqual(1, cache.counts["missing"])

    def test_and_is_not_asked_for_twice(self) -> None:
        http = FakeHttp(missing={"1/1/7/144/45.jpg"})
        cache = TileCache(self.settings, http=http)
        cache.bytes_for(self.tile)
        asked = len(http.asked)
        cache.bytes_for(self.tile)
        self.assertEqual(asked, len(http.asked))

    def test_a_service_that_will_not_answer_at_all_is_not_a_crash_either(self) -> None:
        class Angry:
            def get(self, url, **kwargs):        # noqa: ANN001, ARG002
                raise OSError("the network is not there")

        self.assertIsNone(TileCache(self.settings, http=Angry()).bytes_for(self.tile))

    def test_the_mirrors_share_the_work(self) -> None:
        for tile in Tiles(CONTINENT, FLOOR, BAVA, 7, 7):
            self.cache.bytes_for(tile)
        hosts = {url.split("/1/1/7/")[0] for url in self.http.asked}
        self.assertEqual(set(HOSTS), hosts, "all five addresses, so one host is not hammered")


class WhatTheScreenIsHandedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.picture = Tiles(CONTINENT, FLOOR, BAVA, 7, 7)
        self.payload = self.picture.payload()

    def test_every_tile_carries_where_it_sits_in_continent_pixels(self) -> None:
        first = self.payload["tiles"][0]
        self.assertEqual({"x": 138, "y": 39, "left": 35328, "top": 9984,
                          "url": "/tiles/1/1/7/138/39.jpg"}, first)

    def test_and_the_zone_rectangle_the_map_data_uses(self) -> None:
        self.assertEqual({"left": 35720, "top": 10344, "right": 38280, "bottom": 12904},
                         self.payload["rect"])

    def test_and_what_the_tiles_cover_round_it(self) -> None:
        self.assertEqual({"left": 35328, "top": 9984, "right": 38656, "bottom": 13312},
                         self.payload["covered"])

    def test_and_no_words_at_all_for_a_tile_that_is_not_there(self) -> None:
        """It draws nothing now, so there is nothing to write on it (block 8, 6)."""
        self.assertNotIn("no_tile", self.payload)
        # The window's own route still answers a 404 with those words in it: that
        # is an answer to a request, not something drawn on the map.
        self.assertEqual("no tile", NO_TILE)

    def test_the_zoom_it_is_drawn_at_and_the_closest_there_is(self) -> None:
        self.assertEqual(7, self.payload["zoom"])
        self.assertEqual(7, self.payload["closest_zoom"])
        self.assertEqual(TILE, self.payload["tile"])
        self.assertEqual(256, self.payload["size"])


class TheServerServesThemTests(unittest.TestCase):
    """Only a tile, and only when a map is being drawn."""

    def said(self) -> str:
        return (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")

    def test_a_tile_address_and_nothing_else(self) -> None:
        from compass.server import CompassHandler

        good = CompassHandler.A_TILE.match("1/1/7/144/45.jpg")
        self.assertIsNotNone(good)
        self.assertEqual(("1", "1", "7", "144", "45"), good.groups())
        # Every floor of the Mists is negative - Mistlock Sanctuary is continent 1
        # floor -31 - and until block 7 the window answered "not a tile" to its own
        # page for all of them (block 7, section 5).
        mists = CompassHandler.A_TILE.match("1/-31/7/185/134.jpg")
        self.assertIsNotNone(mists, "a negative floor is a floor")
        self.assertEqual(("1", "-31", "7", "185", "134"), mists.groups())
        for bad in ("../../config.local.json", "1/1/7/144/45.png", "1/1/7/144",
                    "a/1/7/144/45.jpg", "1/1/7/144/45.jpg/x", "1/--31/7/185/134.jpg",
                    "1/-/7/185/134.jpg", "-1/1/7/144/45.jpg"):
            self.assertIsNone(CompassHandler.A_TILE.match(bad), bad)

    def test_it_is_answered_from_the_cache(self) -> None:
        said = self.said()
        at = said.index("def _tile")
        body = said[at:said.index(chr(10) + "    def ", at + 10)]
        # ...or on its way from the tile lane, never fetched in the handler (block 26, 1).
        self.assertIn("body, coming = cache.bytes_or_coming(tile)", body)
        self.assertIn("cache = state.tiles()", body)
        # ...and tells the service's own "no tile" from one the internet did not give (block 34, 7).
        self.assertIn('self._json({"error": NOT_YET if coming else NO_TILE if cache.is_missing(tile) else NOT_NOW}, 404)',
                      body)

    def test_and_kept_by_the_browser_because_a_tile_never_changes(self) -> None:
        said = self.said()
        at = said.index("def _tile")
        body = said[at:said.index(chr(10) + "    def ", at + 10)]
        self.assertIn("public, max-age=", body)

    def test_nothing_fetches_a_tile_unless_a_screen_asks_for_one(self) -> None:
        """The cache is asked by the screen that is about to draw it, and the
        server's route is the only caller."""
        folder = Path(__file__).resolve().parent.parent / "compass"
        callers = sorted(p.name for p in folder.rglob("*.py")
                         if "bytes_or_coming(" in p.read_text(encoding="utf-8"))
        self.assertEqual(["server.py", "tiles.py"], callers)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
