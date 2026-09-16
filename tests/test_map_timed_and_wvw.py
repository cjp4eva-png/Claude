"""(10.4) Timed things on this map, and WvW.

Timed here is the Estreya schedule read through its own clock, in the words the
owner decided on 13 September: the game's clock, how often it comes round,
where it starts, and no durations.  Nothing sounds.

WvW is the only live thing on the map.  The objectives never move, so they are
fetched once and kept; who holds one and when it last flipped comes from the
match feed, read once a minute **while a WvW map is shown and never
otherwise**.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.maps.places import map_named, maps_on_disk
from compass.maps.timed import (EVERY_SECONDS, OBJECTIVES_FILE, WVW_MAPS, WvwFeed, is_wvw,
                                timed_on)
from compass.screens import map as screen

from tests.compass_support import make_settings, temp_root
from tests.test_map_places import BAVA, a_folder

NOW = _dt.datetime(2026, 9, 15, 16, 0, tzinfo=_dt.timezone.utc)

#: The schedule, cut to the rows that matter: one on this map, one that starts
#: at a waypoint here, and one somewhere else entirely.
SCHEDULE = {
    "eventCategories": [
        {"name": "Bava Nisos", "events": [
            {"key": "aTitanicVoyage", "name": "A Titanic Voyage", "offset": "01:20",
             "repeat": "02:00", "location": "Bava Nisos", "mapIds": [1574],
             "waypoint": "[&BGEPAAA=]", "duration": 25},
        ]},
        {"name": "Somewhere else", "events": [
            {"key": "elsewhere", "name": "Something Elsewhere", "offset": "00:30",
             "repeat": "01:00", "location": "Elsewhere", "waypoint": "[&BAAAAAAA=]",
             "duration": 10},
            {"key": "byWaypoint", "name": "By The Nodule", "offset": "00:45",
             "repeat": "06:00", "location": "", "waypoint": "[&BG0PAAA=]", "duration": 15},
        ]},
    ]
}


def a_schedule(folder: Path) -> Path:
    path = Path(folder) / "estreya" / "events.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(SCHEDULE), encoding="utf-8")
    return folder


class TimedHereTests(unittest.TestCase):
    def setUp(self) -> None:
        maps_on_disk.cache_clear()
        self.folder = a_schedule(a_folder(BAVA))
        self.map = map_named(self.folder, "Bava Nisos")
        self.rows = timed_on(self.folder, self.map, NOW)

    def test_the_line_reads_as_the_board_has_it(self) -> None:
        voyage = next(r for r in self.rows if r["name"] == "A Titanic Voyage")
        at = _dt.datetime(2026, 9, 15, 17, 20, tzinfo=_dt.timezone.utc).astimezone()
        self.assertEqual(f"A Titanic Voyage · next at {at:%H:%M} · every 2 hours · "
                         f"Mantle's Arrival Waypoint [&BGEPAAA=]", voyage["line"])

    def test_no_duration_anywhere_in_it(self) -> None:
        """The owner cut durations from every event line on 13 September."""
        for row in self.rows:
            self.assertNotIn("25", row["when"])
            self.assertNotIn("minutes long", row["line"])

    def test_the_schedule_naming_this_map_is_enough(self) -> None:
        voyage = next(r for r in self.rows if r["name"] == "A Titanic Voyage")
        self.assertEqual("the schedule names this map", voyage["because"])

    def test_and_so_is_starting_at_a_waypoint_here(self) -> None:
        """The block's own rule, for an event whose schedule names no map."""
        nodule = next(r for r in self.rows if r["name"] == "By The Nodule")
        self.assertEqual("it starts at a waypoint here", nodule["because"])
        self.assertEqual("Hidden Nodule Waypoint", nodule["where"])

    def test_an_event_somewhere_else_is_not_on_this_map(self) -> None:
        self.assertNotIn("Something Elsewhere", {r["name"] for r in self.rows})

    def test_soonest_first(self) -> None:
        self.assertEqual(sorted(r["at"] for r in self.rows), [r["at"] for r in self.rows])

    def test_with_no_map_there_is_nothing_timed(self) -> None:
        self.assertEqual([], timed_on(self.folder, None, NOW))

    def test_with_no_schedule_there_is_nothing_timed_and_no_crash(self) -> None:
        maps_on_disk.cache_clear()
        bare = a_folder(BAVA)
        self.assertEqual([], timed_on(bare, map_named(bare, "Bava Nisos"), NOW))

    def test_and_the_card_says_so_rather_than_standing_empty(self) -> None:
        self.assertEqual("no timed thing on this map", screen.timed_card([])["empty"])
        self.assertEqual("", screen.timed_card(self.rows)["empty"])


class WhichMapsAreWvwTests(unittest.TestCase):
    def test_the_four_of_them(self) -> None:
        self.assertEqual({38: "Eternal Battlegrounds", 95: "Green Borderlands",
                          96: "Blue Borderlands", 1099: "Red Borderlands"}, WVW_MAPS)
        for map_id in WVW_MAPS:
            self.assertTrue(is_wvw(map_id))

    def test_and_a_zone_is_not(self) -> None:
        self.assertFalse(is_wvw(1574))
        self.assertFalse(is_wvw(None))
        self.assertFalse(is_wvw("Bava Nisos"))


class Http:
    """The two WvW endpoints, counting what is asked of each."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def get_json(self, url: str, **kwargs):      # noqa: ANN001, ARG002
        self.asked.append(url)
        if "objectives" in url:
            return [
                {"id": "38-11", "name": "Overlook", "type": "Keep", "map_id": 38,
                 "coord": [9413.84, 14792.8, -1313.37], "marker": "keep.png"},
                {"id": "38-12", "name": "Danelon Passage", "type": "Camp", "map_id": 38,
                 "coord": [11037.9, 15556.2, -1000], "marker": "camp.png"},
                {"id": "95-62", "name": "Temple of the Fallen", "type": "Ruins", "map_id": 95,
                 "coord": [6897.13, 13979.5, -1168], "marker": "ruins.png"},
            ]
        return [{"id": "2-1", "maps": [{"id": 38, "objectives": [
            {"id": "38-11", "owner": "Red", "last_flipped": "2026-09-15T14:02:00Z"},
            {"id": "38-12", "owner": "Green", "last_flipped": "2026-09-15T15:30:00Z"},
        ]}]}]


class Clock:
    def __init__(self) -> None:
        self.at = 1000.0

    def monotonic(self) -> float:
        return self.at


class AMap:
    def __init__(self, map_id: int) -> None:
        self.id = map_id
        self.places: list = []


class TheWvwFeedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.http = Http()
        self.clock = Clock()
        self.feed = WvwFeed(self.settings, http=self.http, clock=self.clock)

    def test_an_objective_reads_as_the_board_has_it(self) -> None:
        rows = self.feed.rows_for(AMap(38), 1022, NOW)
        overlook = next(r for r in rows if r["name"] == "Overlook")
        at = _dt.datetime(2026, 9, 15, 14, 2, tzinfo=_dt.timezone.utc).astimezone()
        self.assertEqual(f"Overlook · Keep · red since {at:%H:%M}", overlook["line"])
        self.assertEqual("red", overlook["owner"])
        self.assertEqual((9413.84, 14792.8), (overlook["x"], overlook["y"]))
        self.assertEqual("keep.png", overlook["marker"])

    def test_only_this_maps_objectives(self) -> None:
        rows = self.feed.rows_for(AMap(38), 1022, NOW)
        self.assertEqual({"Overlook", "Danelon Passage"}, {r["name"] for r in rows})

    def test_a_pve_map_asks_the_feed_nothing_at_all(self) -> None:
        """The block's own test: never otherwise."""
        self.assertIsNone(self.feed.rows_for(AMap(1574), 1022, NOW))
        self.assertEqual([], self.http.asked)

    def test_nor_does_the_server_when_a_pve_map_is_shown(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        at = said.index("def wvw_on")
        body = said[at:said.index(chr(10) + "    def ", at + 10)]
        self.assertIn("if found is None or not is_wvw(found.id):", body)
        self.assertLess(body.index("is_wvw"), body.index("rows_for"),
                        "it asks whether this is a WvW map before it asks the feed anything")

    def test_the_objectives_are_fetched_once_and_kept(self) -> None:
        self.feed.rows_for(AMap(38), 1022, NOW)
        self.assertEqual(1, sum(1 for u in self.http.asked if "objectives" in u))
        kept = self.root / "reference" / "wvw" / OBJECTIVES_FILE
        self.assertTrue(kept.is_file())

        again = WvwFeed(self.settings, http=self.http, clock=self.clock)
        again.rows_for(AMap(38), 1022, NOW)
        self.assertEqual(1, sum(1 for u in self.http.asked if "objectives" in u),
                         "a keep does not move")

    def test_the_match_is_read_once_a_minute_and_no_oftener(self) -> None:
        self.assertEqual(60.0, EVERY_SECONDS)
        for _ in range(5):
            self.feed.rows_for(AMap(38), 1022, NOW)
        self.assertEqual(1, sum(1 for u in self.http.asked if "matches" in u))
        self.clock.at += 61
        self.feed.rows_for(AMap(38), 1022, NOW)
        self.assertEqual(2, sum(1 for u in self.http.asked if "matches" in u))

    def test_it_asks_for_his_world(self) -> None:
        self.feed.rows_for(AMap(38), 1022, NOW)
        self.assertIn("matches?world=1022", " ".join(self.http.asked))

    def test_with_no_world_on_record_the_objectives_still_draw(self) -> None:
        rows = self.feed.rows_for(AMap(38), None, NOW)
        self.assertEqual(2, len(rows))
        self.assertEqual({""}, {r["owner"] for r in rows}, "nobody is claimed to hold them")

    def test_an_api_that_will_not_answer_is_not_a_crash(self) -> None:
        class Angry:
            def get_json(self, url, **kwargs):   # noqa: ANN001, ARG002
                raise OSError("the network is not there")

        feed = WvwFeed(self.settings, http=Angry(), clock=self.clock)
        self.assertEqual([], feed.rows_for(AMap(38), 1022, NOW))

    def test_the_card_says_the_boards_sentence_on_a_pve_map(self) -> None:
        card = screen.wvw_card(None)
        self.assertEqual("Not a WvW map. On a WvW map the objectives show live: owner and when "
                         "each last flipped, from the match feed.", card["empty"])
        self.assertEqual([], card["rows"])

    def test_the_server_reads_his_world_off_the_account_record(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        at = said.index("def my_world")
        body = said[at:said.index(chr(10) + "    def ", at + 10)]
        self.assertIn('record.get("world")', body)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
