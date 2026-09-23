"""(10.1) Two places, one map.

The Command Center's right column has had a 320-pixel square reserved for the
map since 13 September; the map's own window is the same engine and the same
data, big enough to drag onto another monitor.  One ``/api/map`` read feeds
both, so the panel and the window cannot show two different things.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.maps.showing import LastDrop, which_map
from compass.screens import map as screen

from tests.compass_support import temp_root
from tests.test_map_places import BAVA, a_folder

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
NOW = _dt.datetime(2026, 9, 15, 23, 0, tzinfo=_dt.timezone.utc)


class TheWordsAreTheBoardsTests(unittest.TestCase):
    def test_the_panel(self) -> None:
        self.assertEqual("Live map", screen.TITLE)
        self.assertEqual("the map you are on, your position, the timed things on it, the fixed "
                         "places, WvW objectives live when you are there", screen.SUBLINE)
        self.assertEqual("Open the map in its own window", screen.BUTTON)

    def test_the_window_and_its_seven_cards_in_the_boards_order(self) -> None:
        # Trails is the seventh, added in block 8, and it is first because it is
        # the card he acts on rather than reads.
        self.assertEqual("Compass map", screen.WINDOW_TITLE)
        self.assertEqual(("Trails", "This map", "Your position", "Timed here", "Places",
                          "WvW", "Pin"), screen.CARDS)

    def test_the_command_center_carries_the_maps_own_words(self) -> None:
        from compass.screens import command

        self.assertIs(screen.TITLE, command.MAP_TITLE)
        self.assertIs(screen.SUBLINE, command.MAP_SUBLINE)
        self.assertIs(screen.BUTTON, command.MAP_BUTTON)


class WhichMapIsShowingTests(unittest.TestCase):
    def setUp(self) -> None:
        from compass.maps import maps_on_disk

        self.folder = a_folder(BAVA)
        self.maps = maps_on_disk(str(self.folder))

    def test_before_anything_has_said_it_is_the_last_recorded_drop(self) -> None:
        drop = LastDrop(map_id=1574, at="2026-09-15T22:59:01+00:00", character="Babyrasta",
                        machine="CHINO-DESKTOP")
        found, why, note = which_map(self.maps, drop=drop, now=NOW)
        self.assertEqual("Bava Nisos", found.name)
        self.assertEqual("the map of your last recorded drop", why)
        self.assertEqual("today 18:59:01 (Babyrasta)", note)

    def test_a_map_he_asked_for_beats_the_drop(self) -> None:
        drop = LastDrop(map_id=9999, at="", character="")
        found, why, _ = which_map(self.maps, chosen=1574, drop=drop, now=NOW)
        self.assertEqual("Bava Nisos", found.name)
        self.assertEqual("the map you asked for", why)

    def test_and_his_position_beats_everything(self) -> None:
        class Where:
            map_id = 1574

        found, why, _ = which_map(self.maps, position=Where(), chosen=1, now=NOW)
        self.assertEqual("Bava Nisos", found.name)
        self.assertEqual("where you are now", why)

    def test_with_nothing_at_all_there_is_no_map_and_it_says_so(self) -> None:
        found, why, _ = which_map(self.maps, now=NOW)
        self.assertIsNone(found)
        self.assertEqual(screen.NO_MAP, screen.this_map(None, why)["note"])

    def test_the_line_reads_as_the_board_has_it(self) -> None:
        drop = LastDrop(map_id=1574, at="2026-09-15T22:59:01+00:00", character="Babyrasta")
        found, why, note = which_map(self.maps, drop=drop, now=NOW)
        self.assertEqual("Bava Nisos · Janthir · the map of your last recorded drop · "
                         "today 18:59:01 (Babyrasta)", screen.this_map(found, why, note)["line"])

    def test_yesterday_and_a_day_of_the_month_are_said_as_a_person_says_them(self) -> None:
        self.assertTrue(screen.drop_words("Babyrasta", "2026-09-14T22:59:01+00:00", NOW)
                        .startswith("yesterday "))
        self.assertTrue(screen.drop_words("", "2026-09-01T10:00:00+00:00", NOW)
                        .startswith("1 September "))


class TheArchiveIsReadOnlyTests(unittest.TestCase):
    """Black Box's archive is read-only for Compass, always."""

    def test_it_is_opened_read_only_and_immutable(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "maps" /
                "showing.py").read_text(encoding="utf-8")
        self.assertIn("mode=ro&immutable=1", said)
        for mark in ("INSERT", "UPDATE", "DELETE", "CREATE", "executemany", "commit("):
            self.assertNotIn(mark, said, f"nothing here may {mark}")

    def test_an_archive_that_is_not_there_is_nothing_to_say(self) -> None:
        from compass.maps import last_drop

        self.assertIsNone(last_drop(None))
        self.assertIsNone(last_drop(temp_root() / "nowhere.db"))

    def test_and_a_file_that_is_not_a_database_is_not_a_crash(self) -> None:
        from compass.maps import last_drop

        path = temp_root() / "not-a-database.db"
        path.write_text("this is not a database", encoding="utf-8")
        self.assertIsNone(last_drop(path))


class OnePayloadForBothTests(unittest.TestCase):
    def source(self) -> str:
        return (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")

    def test_the_server_builds_it_once(self) -> None:
        said = self.source()
        self.assertIn('elif path == "/api/map":', said)
        self.assertIn("state.map_payload(query, now)", said)

    def test_the_window_has_its_own_page(self) -> None:
        said = self.source()
        self.assertIn('if path == "/map":', said)
        self.assertIn('self._file(WEB_DIR / "map.html")', said)
        self.assertTrue((WEB / "map.html").is_file())
        self.assertTrue((WEB / "mapwindow.js").is_file())

    def test_the_panel_and_the_window_read_the_same_address(self) -> None:
        panel = (WEB / "map.js").read_text(encoding="utf-8")
        window = (WEB / "mapwindow.js").read_text(encoding="utf-8")
        self.assertIn('fetch("/api/map")', panel)
        self.assertIn('"/api/map"', window)

    def test_and_the_window_uses_the_panels_engine(self) -> None:
        window = (WEB / "mapwindow.js").read_text(encoding="utf-8")
        self.assertIn("window.compassMap.Engine", window)

    def test_the_panel_is_the_boards_320_pixel_square(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertIn("#cc-map-picture { width: 320px; height: 320px;", css)

    def test_the_button_opens_one_window_and_brings_it_to_the_front(self) -> None:
        said = (WEB / "command.js").read_text(encoding="utf-8")
        self.assertIn('window.open("/map", "compass-map"', said)
        self.assertIn(".focus()", said, "a window already open is brought forward, not doubled")

    def test_the_window_remembers_where_it_sat(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "cli.py").read_text(
            encoding="utf-8")
        at = said.index("def cmd_map")
        body = said[at:said.index(chr(10) + "def ", at + 10)]
        self.assertIn('placement="map-placement.json"', body)
        self.assertIn('path="/map"', body)
        self.assertIn("load_data=False", body, "the map needs no cost graph")

    def test_and_the_command_is_written_down(self) -> None:
        readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
        self.assertIn("python -m compass map", readme)


class NoColourLiteralOutsideTheTokensTests(unittest.TestCase):
    """The owner's standing rule, and the map is a lot of new colour."""

    def test_the_maps_own_colours_are_tokens(self) -> None:
        tokens = (WEB / "tokens.css").read_text(encoding="utf-8")
        for name in ("--map-ground", "--map-mark", "--map-mark-edge", "--map-sector",
                     "--map-you", "--map-you-stale", "--map-pin"):
            self.assertIn(name + ":", tokens, name)

    def test_and_nothing_in_the_map_css_or_js_writes_one(self) -> None:
        import re

        literal = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(")
        for path in ((WEB / "map.js"), (WEB / "mapwindow.js"), (WEB / "map.html")):
            said = path.read_text(encoding="utf-8")
            # A chat code carries a "#" in no case; a colour does.
            self.assertIsNone(literal.search(said), f"{path.name} writes a colour literal")

    def test_the_map_rules_in_app_css_use_tokens_only(self) -> None:
        import re

        css = (WEB / "app.css").read_text(encoding="utf-8")
        at = css.index("---------------------------------------------------------- the live map")
        literal = re.compile(r"#[0-9a-fA-F]{3,8}\b")
        self.assertIsNone(literal.search(css[at:]), "the map's rules write a colour literal")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
