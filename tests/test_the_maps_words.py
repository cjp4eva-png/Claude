"""(10.7) The map's words and its empty states.

Every line on the panel and every card in the window says where its facts came
from.  The empty words are the board's own, and a thing that has nothing to say
says so rather than standing blank.  Nothing sounds, nothing pops up, and no
colour is written anywhere but tokens.css.
"""

from __future__ import annotations

import datetime as _dt
import re
import unittest
from pathlib import Path

from compass.maps import maps_on_disk
from compass.screens import map as screen

from tests.compass_support import make_settings
from tests.test_map_places import BAVA, a_folder

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
NOW = _dt.datetime(2026, 9, 15, 20, 0, tzinfo=_dt.timezone.utc)


class TheEmptyWordsTests(unittest.TestCase):
    def test_all_of_them_are_the_boards(self) -> None:
        # "no tile" was one of them until block 8: a tile the service does not
        # have draws nothing now, so it has no words on the screen at all.
        self.assertFalse(hasattr(screen, "NO_TILE"))
        self.assertEqual("no position received yet", screen.NO_POSITION)
        self.assertEqual("no timed thing on this map", screen.NOTHING_TIMED)
        self.assertTrue(screen.NOT_WVW.startswith("Not a WvW map."))

    def test_and_nothing_stands_blank(self) -> None:
        """Every card with nothing to say says so."""
        self.assertEqual(screen.NOTHING_TIMED, screen.timed_card([])["empty"])
        self.assertEqual(screen.NOT_WVW, screen.wvw_card(None)["empty"])
        self.assertEqual(screen.NO_PIN, screen.pin_card(None)["line"])
        self.assertEqual(screen.NO_POSITION, screen.position_card(None, None, NOW)["line"])
        self.assertEqual(screen.NO_MAP, screen.this_map(None, "")["line"])


class EveryCardSaysWhereItsFactsCameFromTests(unittest.TestCase):
    def setUp(self) -> None:
        maps_on_disk.cache_clear()
        self.folder = a_folder(BAVA)
        self.settings = make_settings(self.folder.parent)

    def test_the_seven_cards_carry_a_source(self) -> None:
        from compass.server import AppState

        payload = AppState(self.settings).map_payload({}, now=NOW)
        for name in ("trails", "this_map", "position", "timed", "places", "wvw", "pin"):
            self.assertTrue(payload[name].get("source"),
                            f"the {name} card says nothing about where its facts come from")

    def test_and_each_one_says_something_of_its_own(self) -> None:
        said = {screen.THIS_MAP_SOURCE, screen.POSITION_SOURCE, screen.TIMED_SOURCE,
                screen.PLACES_SOURCE, screen.WVW_SOURCE, screen.PIN_SOURCE,
                screen.TRAILS_SOURCE}
        self.assertEqual(7, len(said))

    def test_the_window_prints_every_one_of_them(self) -> None:
        window = (WEB / "mapwindow.js").read_text(encoding="utf-8")
        for card in ("d.this_map.source", "d.position.source", "d.timed.source",
                     "d.places.source", "d.wvw.source", "d.pin.source", "said.source"):
            self.assertIn(card, window)

    def test_and_every_line_on_the_panel_carries_one(self) -> None:
        panel = (WEB / "map.js").read_text(encoding="utf-8")
        at = panel.index("function lines(d)")
        body = panel[at:panel.index("\n  function ", at + 10)]
        for card in ("d.this_map.source", "d.position.source", "d.timed.source",
                     "d.pin.source"):
            self.assertIn(card, body)


class NothingSoundsTests(unittest.TestCase):
    def test_not_on_the_map_nor_in_its_window(self) -> None:
        for name in ("map.js", "mapwindow.js", "map.html"):
            said = (WEB / name).read_text(encoding="utf-8")
            for loud in ("new Audio", "alert(", "confirm(", "Notification("):
                self.assertNotIn(loud, said, f"{name} {loud}")


class NoColourOutsideTokensTests(unittest.TestCase):
    #: A hex colour, or any of the colour functions.
    COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(")

    def test_every_colour_the_map_uses_is_a_token(self) -> None:
        for path in sorted(WEB.glob("*")):
            if path.name == "tokens.css" or path.is_dir():
                continue
            found = self.COLOUR.findall(path.read_text(encoding="utf-8"))
            self.assertEqual([], found, f"{path.name} writes a colour of its own")

    def test_and_the_maps_seven_tokens_are_all_defined(self) -> None:
        tokens = (WEB / "tokens.css").read_text(encoding="utf-8")
        for token in ("--map-ground", "--map-mark", "--map-mark-edge", "--map-sector",
                      "--map-you", "--map-you-stale", "--map-pin"):
            self.assertIn(token + ":", tokens)

    def test_and_nothing_uses_a_token_that_is_not_defined(self) -> None:
        tokens = (WEB / "tokens.css").read_text(encoding="utf-8")
        css = (WEB / "app.css").read_text(encoding="utf-8")
        for used in sorted(set(re.findall(r"var\((--map-[a-z-]+)", css))):
            self.assertIn(used + ":", tokens, f"{used} is used but never defined")


class TheCommandCenterStillReadsAsItDidTests(unittest.TestCase):
    """The map's panel took the place the board reserved for it; the six Do next
    lines beside it must read exactly as they did before it landed."""

    def test_the_panel_took_the_reserved_place_and_nothing_else(self) -> None:
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="cc-map-picture"', html)
        self.assertIn('id="cc-map-lines"', html)
        self.assertNotIn("cc-map-box", html)

    def test_and_do_next_is_still_its_own_card(self) -> None:
        from compass.screens import command

        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="cc-do-title"', html)
        self.assertIn('id="cc-actions"', html)
        self.assertEqual("Do next", command.TITLE)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
