"""(block 8, section 5) The trails list, the length, and the waypoint it starts from.

"1,700 continent pixels" answers nothing, so a trail's length is said as the
walk it is: the map's OWN units per continent pixel - 24 on Queensdale and on
Sandswept Isles, 12 on Mistlock Sanctuary, worked out per map and never assumed
- at the game's own out-of-combat running speed, rounded up to the minute.

And where it starts: the waypoint of that map nearest its first point, with the
code that takes him there.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from compass import records
from compass.screens import map as screen
from compass.trails import Trail, Trails, minutes_on_foot, units_per_pixel

from tests.compass_support import make_settings, temp_root
from tests.test_map_places import BAVA, a_folder

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"

#: Queensdale and Sandswept Isles are 24 game units to the continent pixel;
#: Mistlock Sanctuary is 12.  Two maps' own rectangles, as api-continents has them.
QUEENSDALE_CONTINENT = [[8960, 11264], [12160, 14464]]
QUEENSDALE_MAP = [[-43008, -27648], [33792, 49152]]
MISTLOCK_CONTINENT = [[46368, 33520], [48416, 35568]]
MISTLOCK_MAP = [[-12288, -12288], [12288, 12288]]


class HowManyUnitsAPixelIsTests(unittest.TestCase):

    def test_it_is_worked_out_from_the_map_s_own_two_rectangles(self) -> None:
        self.assertAlmostEqual(24.0, units_per_pixel(QUEENSDALE_MAP, QUEENSDALE_CONTINENT))
        self.assertAlmostEqual(12.0, units_per_pixel(MISTLOCK_MAP, MISTLOCK_CONTINENT))

    def test_a_map_with_no_width_is_not_a_division_by_zero(self) -> None:
        self.assertEqual(0.0, units_per_pixel([[0, 0], [10, 10]], [[5, 5], [5, 5]]))


class HowLongAWalkItIsTests(unittest.TestCase):

    def straight(self, pixels: float, **kw) -> Trail:
        return Trail(map_id=15, name="A straight line",
                     points=[[0.0, 0.0], [float(pixels), 0.0]], **kw)

    def test_a_thousand_pixels_on_queensdale_is_about_two_minutes(self) -> None:
        trail = self.straight(1000)
        self.assertAlmostEqual(1000.0, trail.pixels())
        seconds = trail.seconds(24.0)                       # 24,000 units
        self.assertAlmostEqual(24000 / 294.0, seconds)
        self.assertAlmostEqual(81.6, seconds, places=1)
        self.assertEqual(2, minutes_on_foot(seconds))
        self.assertEqual("about 2 min on foot", screen.length_words(seconds))

    def test_the_same_thousand_on_mistlock_is_under_a_minute(self) -> None:
        seconds = self.straight(1000).seconds(12.0)          # 12,000 units
        self.assertAlmostEqual(12000 / 294.0, seconds)
        self.assertAlmostEqual(40.8, seconds, places=1)
        self.assertEqual(1, minutes_on_foot(seconds))
        self.assertEqual("under a minute on foot", screen.length_words(seconds))

    def test_a_looped_triangle_counts_its_closing_leg(self) -> None:
        corners = [[0.0, 0.0], [300.0, 0.0], [0.0, 400.0]]
        open_one = Trail(map_id=15, points=list(corners))
        closed = Trail(map_id=15, points=list(corners), loop=True)
        self.assertAlmostEqual(300 + 500, open_one.pixels())
        self.assertAlmostEqual(300 + 500 + 400, closed.pixels(),
                               msg="the closing leg is walked too")
        self.assertGreater(closed.seconds(24.0), open_one.seconds(24.0))

    def test_it_is_rounded_up_because_half_a_minute_is_a_minute_of_his_time(self) -> None:
        self.assertEqual(1, minutes_on_foot(1))
        self.assertEqual(1, minutes_on_foot(60))
        self.assertEqual(2, minutes_on_foot(61))
        self.assertEqual(0, minutes_on_foot(0))


class TheRowAndItsWaypointTests(unittest.TestCase):

    def setUp(self) -> None:
        from compass.maps import maps_on_disk

        maps_on_disk.cache_clear()
        records._LOADED.clear()
        self.folder = a_folder(BAVA)
        self.settings = make_settings(self.folder.parent)

    def state(self):  # noqa: ANN201
        from compass.server import AppState

        return AppState(self.settings)

    def test_the_card_carries_every_trail_of_the_map_and_its_length(self) -> None:
        import datetime as _dt

        from compass.maps import maps_on_disk

        state = self.state()
        found = list(maps_on_disk(str(self.settings.reference.directory)).values())[0]
        store = Trails(self.settings.storage.state_directory)
        (left, top), (right, bottom) = found.continent_rect
        store.add(Trail(map_id=found.id, name="Ore run",
                        points=[[left + 10, top + 10], [left + 1010, top + 10]]))
        store.add(Trail(map_id=found.id, name="Hidden one",
                        points=[[left + 10, top + 10], [left + 110, top + 10]], shown=False))

        card = state.map_payload({"map": [str(found.id)]},
                                 now=_dt.datetime(2026, 9, 18, 14, 20,
                                                  tzinfo=_dt.timezone.utc))["trails"]
        self.assertEqual("Trails", card["title"])
        self.assertEqual(2, len(card["rows"]))
        first = card["rows"][0]
        self.assertEqual("Ore run", first["name"])
        self.assertIn("2 points", first["line"])
        self.assertIn("drawn by clicking", first["line"])
        self.assertTrue(first["length"], "every row says how long a walk it is")
        self.assertFalse(card["rows"][1]["shown"], "a hidden one is still in the list")
        self.assertTrue(card["units_per_pixel"] > 0,
                        "the toolbar needs it to say the length of an unsaved trail")

    def test_the_row_names_the_waypoint_it_starts_from_with_its_code(self) -> None:
        import datetime as _dt
        from compass.maps import maps_on_disk
        from compass.maps.places import WAYPOINT

        found = list(maps_on_disk(str(self.settings.reference.directory)).values())[0]
        waypoints = found.of(WAYPOINT)
        if not waypoints:
            self.skipTest("this test world's map has no waypoint")
        near = waypoints[0]
        store = Trails(self.settings.storage.state_directory)
        store.add(Trail(map_id=found.id, name="From the waypoint",
                        points=[[near.x + 1, near.y + 1], [near.x + 200, near.y + 200]]))
        card = self.state().map_payload({"map": [str(found.id)]},
                                        now=_dt.datetime(2026, 9, 18, 14, 20,
                                                         tzinfo=_dt.timezone.utc))["trails"]
        start = card["rows"][0]["start"]
        self.assertEqual(near.name, start["name"])
        self.assertEqual(f"start: {near.name}", start["words"])
        self.assertEqual(near.chat_link, start["chat_link"])

    def test_a_map_with_no_waypoint_says_nothing_there(self) -> None:
        from compass.server import AppState

        class NoPlaces:
            id = 1206

            @staticmethod
            def of(kind):  # noqa: ANN001, ARG004
                return []

        self.assertIsNone(AppState._waypoint_nearest(NoPlaces(), [1.0, 2.0]))
        self.assertIsNone(AppState._waypoint_nearest(None, [1.0, 2.0]))


class WhatTheListShowsTests(unittest.TestCase):

    def setUp(self) -> None:
        self.window = (WEB / "mapwindow.js").read_text(encoding="utf-8")
        self.panel = (WEB / "map.js").read_text(encoding="utf-8")

    def test_the_row_shows_its_colour_its_name_what_it_is_and_how_long(self) -> None:
        at = self.window.index("function trails(d)")
        body = self.window[at:self.window.index("\n  function ", at + 10)]
        for part in ("trailswatch", "row.name", "row.line", "row.length", "row.start"):
            self.assertIn(part, body, f"a row must show {part}")

    def test_and_its_three_controls(self) -> None:
        at = self.window.index("function trails(d)")
        body = self.window[at:self.window.index("\n  function ", at + 10)]
        self.assertIn("/api/trails/show", body)
        self.assertIn("words.rename", body)
        self.assertIn("/api/trails/delete", body)
        self.assertIn("words.delete_asks", body, "a delete asks once, in its own row")

    def test_picking_a_row_picks_the_trail_for_the_toolbar(self) -> None:
        at = self.window.index("function trails(d)")
        body = self.window[at:self.window.index("\n  function ", at + 10)]
        self.assertIn("window.compassTrails.pick(", body)

    def test_the_panel_lists_the_shown_ones_by_name_only(self) -> None:
        at = self.panel.index("// The trails of this map that are shown")
        body = self.panel[at:self.panel.index("\n  }", at)]
        self.assertIn("row.shown !== false", body)
        self.assertIn("row.name", body)
        for more in ("row.line", "row.length", "row.start", "row.stops"):
            self.assertNotIn(more, body, f"the panel says names and nothing else, not {more}")

    def test_the_toolbar_says_the_length_while_he_draws(self) -> None:
        said = (WEB / "trails.js").read_text(encoding="utf-8")
        self.assertIn('say("trail-length"', said)
        self.assertIn("words.length_short", said)
        self.assertIn('id="trail-length"', (WEB / "map.html").read_text(encoding="utf-8"))

    def test_the_words_are_the_screen_s_own(self) -> None:
        self.assertEqual("about {minutes} min on foot", screen.LENGTH)
        self.assertEqual("under a minute on foot", screen.LENGTH_SHORT)
        self.assertEqual("start: {name}", screen.START)
        self.assertEqual("delete {name}? it cannot be undone", screen.DELETE_ASKS)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
