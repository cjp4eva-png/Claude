"""(block 8, section 6) A tile the service does not have draws nothing.

The engine drew a bordered box with "no tile" written in it for every tile that
answered 404.  On a big zone those sit off the edge of the view and nobody ever
saw them; on a small one they are most of the picture.  Mistlock Sanctuary's
window asks for 121 tiles and the service has 56, so the island sat inside a
grid of labelled boxes - the owner's first and third screenshots of 18
September, in the map window and on the Command Center's panel alike.

Now nothing is drawn for it and the map ground shows.  The cache goes on
counting what is missing, in the log, where a count belongs.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from compass.maps.tiles import NO_TILE, Tiles
from compass.screens import map as screen

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"


class NothingIsDrawnForItTests(unittest.TestCase):

    def setUp(self) -> None:
        self.engine = (WEB / "map.js").read_text(encoding="utf-8")
        self.css = (WEB / "app.css").read_text(encoding="utf-8")

    def test_the_engine_has_no_way_to_draw_one_any_more(self) -> None:
        self.assertNotIn("noTile", self.engine)
        self.assertNotIn("notile", self.engine)

    def test_a_tile_that_answers_404_takes_its_node_off_the_page(self) -> None:
        at = self.engine.index('img.addEventListener("error"')
        # ...once the window has said it is "no tile" rather than "no tile yet" (block 26, 1).
        body = self.engine[at:self.engine.index("img.src = tile.url;", at)]
        self.assertIn("img.remove()", body)
        self.assertIn("delete self.tiles[key]", body,
                      "and it is forgotten, so a later draw does not position a dead node")
        self.assertIn("self.gone[key] = true", body,
                      "and remembered as gone, so it is never asked for again")

    def test_and_is_never_asked_for_again_while_this_map_is_on_the_screen(self) -> None:
        """The page draws once a second.  A tile that was only taken off came
        straight back on the next draw, failed again and was taken off again -
        so a map with 65 missing tiles asked for all 65 of them every second,
        and a fresh batch of the browser's own broken-picture boxes was on the
        screen at every instant."""
        self.assertIn("if (self.gone[key]) return;", self.engine)
        at = self.engine.index("Engine.prototype.forget = function ()")
        body = self.engine[at:self.engine.index(chr(10) + "  };", at)]
        self.assertIn("this.gone = {};", body, "a new map starts asking again")

    def test_the_stylesheet_has_no_rule_for_one_either(self) -> None:
        self.assertNotIn(".maptile.notile", self.css)
        self.assertNotIn(".notile", self.css)

    def test_the_tiles_that_are_there_are_drawn_exactly_as_before(self) -> None:
        self.assertIn('img = node("img", "maptile")', self.engine)
        self.assertIn("self.place(img, tile.left, tile.top, size, size)", self.engine)

    def test_the_margin_tiles_are_still_asked_for_and_still_draw_nothing_when_missing(self) -> None:
        """The margin is why the road out of a zone does not stop in mid-air; a
        margin tile the service has not got is the same nothing as any other."""
        payload = Tiles(1, -31, [[46368, 33520], [48416, 35568]], 7, 7).payload()
        self.assertEqual(121, len(payload["tiles"]), "11 x 11: the rectangle and a tile of margin")


class TheWordsAreOffTheScreenTests(unittest.TestCase):

    def test_the_payload_the_screen_draws_from_carries_no_words_for_it(self) -> None:
        payload = Tiles(1, 1, [[35720, 10344], [38280, 12904]], 7, 7).payload()
        self.assertNotIn("no_tile", payload)

    def test_the_map_screen_has_no_such_words_left(self) -> None:
        self.assertFalse(hasattr(screen, "NO_TILE"))

    def test_but_the_window_s_own_route_still_answers_a_404_with_them(self) -> None:
        """A request that cannot be answered is answered, and says so; that is not
        something drawn on a map."""
        self.assertEqual("no tile", NO_TILE)
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        # ...and tells the service's own "no tile" from one the internet did not give (block 34, 7).
        self.assertIn('self._json({"error": NOT_YET if coming else NO_TILE if cache.is_missing(tile) else NOT_NOW}, 404)',
                      said)


class TheLogStillCountsThemTests(unittest.TestCase):

    def test_the_cache_counts_what_the_service_has_not_got(self) -> None:
        from compass.maps.tiles import TileCache, Tile
        from compass.http import HttpError

        from tests.compass_support import make_settings, temp_root

        class Empty:
            def get(self, url, **kwargs):        # noqa: ANN001, ARG002
                raise HttpError("not found", url=url, status=404)

        root = temp_root()
        cache = TileCache(make_settings(root, tiles_directory=str(root / "tiles")), http=Empty())
        self.assertIsNone(cache.bytes_for(Tile(1, -31, 7, 181, 130)))
        self.assertEqual(1, cache.counts["missing"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
