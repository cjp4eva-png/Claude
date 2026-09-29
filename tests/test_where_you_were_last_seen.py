"""The Command Center's map: "where you were last seen", and the picture fills its frame (block 34, section 7;
items 179 and 180; his "Agreed" of 28 September).

(a) "where you are now" stood over a position 14 h 55 min old (the check of 687be43, Finding 19): the heading
says "where you were last seen" once no PC has said where he is within the position card's own five minutes.
(b) The small map's picture sat in about 275 x 280 of its 320 x 320 frame, dark strips at the right and the
bottom (Finding 20): the part of the map's rectangle the picture really covers is fitted to the frame, keeping
its shape, centred, the map's own ground colour behind it; the frame clips its names.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.everywhere import SENTENCES, WHERE_LAST_SEEN
from compass.maps.position import GONE_SECONDS
from compass.maps.showing import which_map
from compass.screens import map as screen

from tests.compass_support import make_settings, temp_root

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"
AT = _dt.datetime(2026, 9, 29, 6, 12, 37, tzinfo=_dt.timezone.utc)


class Position(SimpleNamespace):
    def seconds_since(self, now: _dt.datetime) -> float:
        return (now - AT).total_seconds()


class TheHeadingSaysHowOldThePositionIs(unittest.TestCase):
    def setUp(self) -> None:
        self.maps = {28: SimpleNamespace(id=28, name="Wayfarer Foothills")}
        self.position = Position(map_id=28)

    def test_fresh_is_where_you_are_now(self) -> None:
        for seconds in (0, 10, GONE_SECONDS - 0.5):
            found, why, _ = which_map(self.maps, position=self.position, now=AT + _dt.timedelta(seconds=seconds))
            self.assertEqual(screen.BECAUSE_POSITION, why, seconds)
            self.assertEqual("where you are now", why)

    def test_past_the_five_minutes_is_where_you_were_last_seen(self) -> None:
        for seconds in (GONE_SECONDS, GONE_SECONDS + 0.5, 14 * 3600 + 55 * 60):
            found, why, _ = which_map(self.maps, position=self.position, now=AT + _dt.timedelta(seconds=seconds))
            self.assertEqual(28, found.id)
            self.assertEqual("where you were last seen", why, seconds)
        self.assertEqual(300.0, GONE_SECONDS, "the position card's own five minutes, where its line says last seen")

    def test_the_words_live_in_the_one_lookup(self) -> None:
        self.assertIn(WHERE_LAST_SEEN, SENTENCES)
        line = screen.this_map(SimpleNamespace(name="Wayfarer Foothills", region="Shiverpeak Mountains"),
                               WHERE_LAST_SEEN)["line"]
        self.assertEqual("Wayfarer Foothills · Shiverpeak Mountains · where you were last seen", line)

    def test_the_server_hands_the_clock_to_the_choice(self) -> None:
        server = (Path(__file__).resolve().parents[1] / "compass" / "server.py").read_text(encoding="utf-8")
        self.assertIn("chosen=chosen, drop=self._last_drop(), now=now)", server)


class ThePictureFillsItsFrame(unittest.TestCase):
    def setUp(self) -> None:
        self.page = (WEB / "map.js").read_text(encoding="utf-8")

    def test_the_small_map_asks_for_it_and_the_window_does_not(self) -> None:
        self.assertIn("chevronEvery: CHEVRON_EVERY_SMALL, fill: true });", self.page)
        self.assertEqual(1, self.page.count("fill: true"))

    def test_the_covered_part_of_the_rectangle_is_fitted(self) -> None:
        at = self.page.index("Engine.prototype.rect = function")
        rect = self.page[at:self.page.index("Engine.prototype.settled", at)]
        self.assertIn("if (rect && this.options.fill && this.drawnBox) {", rect)
        self.assertIn("left: Math.max(rect.left, b.left)", rect)
        self.assertIn("if (this.options.fill && this.wikiGround()) this.drawnBox = this.groundBox();", rect)

    def test_only_once_every_tile_is_in_and_never_on_an_outage(self) -> None:
        at = self.page.index("Engine.prototype.coverTheFrame = function")
        body = self.page[at:self.page.index("Engine.prototype.groundBox", at)]
        self.assertIn("if (waiting || !loaded.length) return;", body)
        self.assertIn("if (Object.keys(this.unsure).length) return;", body)
        self.assertIn("if (moved && !this.hisView) { this.fitted = false; this.draw(); }", body)
        self.assertIn('if (!said || said === "here" || said === notNow || (notYet && said === notYet)) self.unsure[key] = true;',
                      self.page)

    def test_the_maps_own_ground_colour_behind_it(self) -> None:
        at = self.page.index("Engine.prototype.paintGround = function")
        body = self.page[at:at + 1800]
        self.assertIn("ctx.getImageData(0, 0, 16, 16)", body)
        self.assertIn('this.groundColour = "#" + [r / n, g / n, b / n].map(', body, "measured, never a literal")
        self.assertIn("this.host.style.backgroundColor = this.groundColour;", body)
        self.assertIn('if (this.options.fill) this.host.style.backgroundColor = "";', self.page, "a new map clears it")

    def test_fitted_to_the_frames_inside(self) -> None:
        self.assertIn("var inside = { width: this.host.clientWidth || box.width, height: this.host.clientHeight || box.height };",
                      self.page)

    def test_the_frame_clips_its_names(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        engine = css[css.index(".mapengine {"):css.index("}", css.index(".mapengine {"))]
        self.assertIn("overflow: hidden;", engine)
        self.assertIn('var cut = r.left < inside.left || r.right > inside.right', self.page,
                      "a name crossing the frame's edge is hidden whole")


class AnOutageIsNotTheServicesNoTile(unittest.TestCase):
    def test_the_route_tells_them_apart(self) -> None:
        import time

        from compass.maps.tiles import NO_TILE, NOT_NOW, Tile, TileCache

        root = temp_root()
        cache = TileCache(make_settings(root, tiles_directory=str(root / "tiles")), http=SimpleNamespace())
        gone, failed = Tile(1, -31, 7, 190, 130), Tile(1, -31, 7, 191, 130)
        cache._missing.add(gone.url_path)
        cache._failed[failed.url_path] = time.monotonic()
        self.assertEqual((None, False), cache.bytes_or_coming(gone))
        self.assertEqual((None, False), cache.bytes_or_coming(failed))
        self.assertTrue(cache.is_missing(gone))
        self.assertFalse(cache.is_missing(failed))
        self.assertNotEqual(NO_TILE, NOT_NOW)
        server = (Path(__file__).resolve().parents[1] / "compass" / "server.py").read_text(encoding="utf-8")
        self.assertIn('NOT_YET if coming else NO_TILE if cache.is_missing(tile) else NOT_NOW', server)


if __name__ == "__main__":
    unittest.main()
