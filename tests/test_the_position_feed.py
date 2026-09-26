"""(10.5) Your position, from Black Box on the PC that plays.

The game tells only the machine it runs on, so the position arrives as one UDP
packet a second on the home network.  The recorder - the one program that is
always on - listens, keeps the newest packet and appends every packet to the
day's file.

Metres become continent pixels here, not in the packet: the sender says what
Mumble said, and every reader does the same sum from the map data it already
has.  Nothing in this file reaches the network or needs the NAS.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.maps import maps_on_disk
from compass.maps import position as feed
from compass.maps.places import map_named, map_names, to_continent
from compass.screens import map as screen
from compass.server import AppState

from tests.compass_support import make_settings, temp_root
from tests.test_map_places import BAVA, OASIS, a_folder

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
NOW = _dt.datetime(2026, 9, 15, 20, 0, tzinfo=_dt.timezone.utc)


def a_packet(**over) -> dict:
    """One packet in the shape the Black Box block agreed to send."""
    packet = {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1574,
              "x": -119.2, "y": 12.4, "z": 213.7, "facing": [0.31, -0.95],
              "at": "2026-09-15T19:59:59+00:00"}
    packet.update(over)
    return packet


class TheAgreedPacketTests(unittest.TestCase):
    def test_the_one_port(self) -> None:
        self.assertEqual(41326, feed.PORT)

    def test_a_packet_is_read_whole(self) -> None:
        got = feed.Position.from_payload(a_packet(), arrived_at=NOW.isoformat())
        self.assertEqual("CHINO-DESKTOP", got.machine)
        self.assertEqual("Babyrasta", got.character)
        self.assertEqual(1574, got.map_id)
        self.assertEqual((-119.2, 12.4, 213.7), (got.x, got.y, got.z))
        self.assertEqual((0.31, -0.95), got.facing)

    def test_anything_can_arrive_on_a_broadcast_port_and_is_not_a_position(self) -> None:
        for rubbish in ({}, {"hello": "there"}, {"x": 1.0}, {"x": "left", "z": 2.0}):
            self.assertIsNone(feed.Position.from_payload(rubbish))

    def test_a_packets_own_clock_is_kept_but_never_subtracted_from_ours(self) -> None:
        """It is the playing PC's clock; how long ago is measured on arrival."""
        got = feed.Position.from_payload(a_packet(at="2019-01-01T00:00:00+00:00"),
                                         arrived_at=(NOW - _dt.timedelta(seconds=3)).isoformat())
        self.assertEqual("2019-01-01T00:00:00+00:00", got.at)
        self.assertEqual(3.0, got.seconds_since(NOW))


class MetresIntoContinentPixelsTests(unittest.TestCase):
    def setUp(self) -> None:
        maps_on_disk.cache_clear()
        self.folder = a_folder(BAVA)
        self.map = map_named(self.folder, "Bava Nisos")

    def test_the_standard_conversion_and_no_other(self) -> None:
        got = feed.Position.from_payload(a_packet(), arrived_at=NOW.isoformat())
        across, down = got.x * 39.3701, got.z * 39.3701
        self.assertEqual(to_continent(across, down, self.map.map_rect, self.map.continent_rect),
                         got.on(self.map))

    def test_the_middle_of_the_map_is_the_middle_of_the_rectangle(self) -> None:
        """The sign of the y term, which is the one a person gets wrong."""
        middle = feed.Position.from_payload(a_packet(x=0.0, z=0.0), arrived_at=NOW.isoformat())
        self.assertEqual((37000.0, 11624.0), middle.on(self.map))

    def test_the_z_term_runs_the_way_the_block_says(self) -> None:
        """Mumble's z is the game's map y, and continent y is the inverse of
        map y - the inversion the wiki's API:1/event details describes, done in
        ``to_continent`` where it belongs.  So a larger z is a smaller continent
        y under the formula the block gives.

        Checked on 298 real packets on 16 September: he sat one pixel - 0.6 m -
        from a mastery point for 32 of them, and mirrored he never came within
        11 m of anything on the map.
        """
        self.assertEqual(1.0, feed.Z_SIGN)
        less = feed.Position.from_payload(a_packet(z=-100.0), arrived_at=NOW.isoformat())
        more = feed.Position.from_payload(a_packet(z=100.0), arrived_at=NOW.isoformat())
        self.assertGreater(less.on(self.map)[1], more.on(self.map)[1])

    def test_and_flipping_that_one_number_flips_it(self) -> None:
        """So the first real packet settles it with a one-line change."""
        got = feed.Position.from_payload(a_packet(z=100.0), arrived_at=NOW.isoformat())
        was = got.on(self.map)[1]
        feed.Z_SIGN = -1.0
        try:
            self.assertNotEqual(was, got.on(self.map)[1])
        finally:
            feed.Z_SIGN = 1.0

    def test_east_is_right(self) -> None:
        west = feed.Position.from_payload(a_packet(x=-100.0), arrived_at=NOW.isoformat())
        east = feed.Position.from_payload(a_packet(x=100.0), arrived_at=NOW.isoformat())
        self.assertLess(west.on(self.map)[0], east.on(self.map)[0])

    def test_a_position_on_another_map_draws_nothing_on_this_one(self) -> None:
        got = feed.Position.from_payload(a_packet(map_id=1210), arrived_at=NOW.isoformat())
        self.assertIsNone(got.on(self.map))
        self.assertIsNone(got.on(None))


class WhatTheRecorderKeepsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.state = self.root / "state"

    def test_before_a_packet_there_is_nothing_and_no_crash(self) -> None:
        self.assertIsNone(feed.read_latest(self.state))

    def test_the_newest_packet_is_what_is_read_back(self) -> None:
        feed.keep(self.state, a_packet(character="Babyrasta"), NOW)
        feed.keep(self.state, a_packet(character="Rasta Wars"), NOW)
        self.assertEqual("Rasta Wars", feed.read_latest(self.state).character)

    def test_and_every_packet_is_added_to_the_days_file(self) -> None:
        """The owner said on 15 September to keep them."""
        for _ in range(3):
            feed.keep(self.state, a_packet(), NOW)
        day = feed.day_path(self.state, NOW)
        self.assertEqual("2026-09-15.jsonl", day.name)
        rows = [json.loads(line) for line in day.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(3, len(rows))
        self.assertEqual(NOW.isoformat(), rows[0]["arrived_at"])
        self.assertEqual(1574, rows[0]["position"]["map_id"])

    def test_a_new_day_is_a_new_file(self) -> None:
        feed.keep(self.state, a_packet(), NOW)
        feed.keep(self.state, a_packet(), NOW + _dt.timedelta(days=1))
        names = sorted(p.name for p in feed.folder_of(self.state).glob("*.jsonl"))
        self.assertEqual(["2026-09-15.jsonl", "2026-09-16.jsonl"], names)

    def test_a_ruined_latest_is_no_position_rather_than_a_crash(self) -> None:
        path = feed.path_of(self.state)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json", encoding="utf-8")
        self.assertIsNone(feed.read_latest(self.state))


class TheListenerTests(unittest.TestCase):
    """The socket itself is not opened here; what one packet's bytes do is."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.ear = feed.Listener(self.root / "state", now=lambda: NOW)

    def test_a_packet_is_kept(self) -> None:
        got = self.ear.take(json.dumps(a_packet()).encode("utf-8"))
        self.assertEqual("Babyrasta", got.character)
        self.assertEqual(1, self.ear.kept)
        self.assertEqual("Babyrasta", feed.read_latest(self.root / "state").character)

    def test_rubbish_on_the_port_is_dropped_and_counted_not_complained_about(self) -> None:
        self.assertIsNone(self.ear.take(b"\x00\x01\x02"))
        self.assertIsNone(self.ear.take(b'{"hello": "there"}'))
        self.assertIsNone(self.ear.take(b'"a string"'))
        self.assertEqual(3, self.ear.dropped)
        self.assertEqual(0, self.ear.kept)
        self.assertIsNone(self.ear.problem, "rubbish is not a fault of the feed")

    def test_a_port_already_taken_is_said_and_is_not_a_crash(self) -> None:
        import socket

        held = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        held.bind(("127.0.0.1", 0))
        try:
            ear = feed.Listener(self.root / "state", port=held.getsockname()[1])
            # Another socket may share the port on some systems; what must never
            # happen is a crash, and what must always happen is an answer.
            self.assertIn(ear.start(), (True, False))
            if ear.problem:
                self.assertIn("could not listen on port", ear.problem)
            ear.stop()
        finally:
            held.close()


class TheThreeAgesTests(unittest.TestCase):
    def setUp(self) -> None:
        maps_on_disk.cache_clear()
        self.folder = a_folder(BAVA)
        self.map = map_named(self.folder, "Bava Nisos")

    def at(self, seconds_ago: float):
        return feed.Position.from_payload(
            a_packet(), arrived_at=(NOW - _dt.timedelta(seconds=seconds_ago)).isoformat())

    def test_the_ages_the_board_set(self) -> None:
        self.assertEqual((10.0, 300.0), (feed.STALE_SECONDS, feed.GONE_SECONDS))

    def test_before_any_packet_the_line_says_so(self) -> None:
        card = screen.position_card(None, self.map, NOW)
        self.assertEqual("no position received yet", card["line"])
        self.assertIsNone(card["dot"])

    def test_live_reads_who_where_and_how_long_ago(self) -> None:
        card = screen.position_card(self.at(1), self.map, NOW)
        self.assertEqual("Babyrasta on Bava Nisos, from CHINO-DESKTOP · 1 s ago", card["line"])
        self.assertFalse(card["dot"]["stale"])

    def test_after_ten_seconds_the_dot_greys_and_the_line_says_last_seen(self) -> None:
        card = screen.position_card(self.at(12), self.map, NOW)
        self.assertEqual("Babyrasta on Bava Nisos, from CHINO-DESKTOP · last seen 12 s ago", card["line"])
        self.assertTrue(card["dot"]["stale"])

    def test_after_five_minutes_it_stops_pretending(self) -> None:
        card = screen.position_card(self.at(400), self.map, NOW)
        seen = (NOW - _dt.timedelta(seconds=400)).astimezone()
        self.assertEqual(f"last seen at {seen:%H:%M} on Bava Nisos, from CHINO-DESKTOP", card["line"])

    def test_it_names_the_map_he_is_on_not_the_one_being_looked_at(self) -> None:
        """He can ask for another map, and his pin can be on another map.  A
        line that says he is somewhere he is not is worse than one that says
        nothing about where he is."""
        elsewhere = feed.Position.from_payload(a_packet(map_id=1210),
                                               arrived_at=NOW.isoformat())
        card = screen.position_card(elsewhere, self.map, NOW, on_map="Crystal Oasis")
        self.assertEqual("Babyrasta on Crystal Oasis, from CHINO-DESKTOP · 0 s ago", card["line"])
        self.assertIsNone(card["dot"], "and no dot on a map he is not on")

    def test_and_with_no_name_to_hand_it_says_the_map_by_its_number(self) -> None:
        """(C12.4) A map the reference does not know is still a map: never the wrong name."""
        elsewhere = feed.Position.from_payload(a_packet(map_id=1210),
                                               arrived_at=NOW.isoformat())
        self.assertEqual("Babyrasta on an unknown map (1210), from CHINO-DESKTOP · 0 s ago",
                         screen.position_card(elsewhere, self.map, NOW)["line"])

    def test_and_every_line_says_where_the_fact_came_from(self) -> None:
        for card in (screen.position_card(None, self.map, NOW),
                     screen.position_card(self.at(1), self.map, NOW)):
            # His words since block 17, section 3a.
            self.assertEqual("from the PC that plays", card["source"])


class ThreePacketsThroughTheServerTests(unittest.TestCase):
    def setUp(self) -> None:
        maps_on_disk.cache_clear()
        map_names.cache_clear()
        self.folder = a_folder(BAVA, OASIS)
        self.settings = make_settings(self.folder.parent)
        self.state = AppState(self.settings)
        self.store = self.settings.storage.state_directory

    def test_three_packets_and_the_dot_moves(self) -> None:
        seen = []
        for step in (0.0, 50.0, 100.0):
            feed.keep(self.store, a_packet(x=step), NOW)
            payload = self.state.map_payload({}, now=NOW)
            seen.append(payload["map"]["you"]["x"])
        self.assertEqual(sorted(seen), seen)
        self.assertEqual(3, len(set(seen)), "three packets, three places")
        self.assertEqual("Babyrasta", payload["map"]["you"]["name"])

    def test_and_the_map_switches_when_the_map_id_changes(self) -> None:
        feed.keep(self.store, a_packet(map_id=1574), NOW)
        self.assertEqual("Bava Nisos", self.state.map_payload({}, now=NOW)["this_map"]["name"])
        feed.keep(self.store, a_packet(map_id=1210), NOW)
        said = self.state.map_payload({}, now=NOW)
        self.assertEqual("Crystal Oasis", said["this_map"]["name"])
        self.assertEqual(screen.BECAUSE_POSITION, said["this_map"]["why"])

    def test_silence_greys_the_dot_and_then_stops_pretending(self) -> None:
        feed.keep(self.store, a_packet(), NOW)
        ten = self.state.map_payload({}, now=NOW + _dt.timedelta(seconds=12))
        self.assertTrue(ten["map"]["you"]["stale"])
        self.assertIn("last seen 12 s ago", ten["position"]["line"])
        five = self.state.map_payload({}, now=NOW + _dt.timedelta(minutes=6))
        self.assertIn("last seen at", five["position"]["line"])
        self.assertEqual("Bava Nisos", five["this_map"]["name"],
                         "the map stays where he was")

    def test_a_map_he_asked_for_does_not_move_him_onto_it(self) -> None:
        """The bug a served window found: the card named the map on the screen."""
        feed.keep(self.store, a_packet(map_id=1574), NOW)
        said = self.state.map_payload({"map": ["1210"]}, now=NOW)
        self.assertEqual("Crystal Oasis", said["this_map"]["name"])
        self.assertIn("on Bava Nisos", said["position"]["line"])
        self.assertIsNone(said["map"].get("you"), "no dot on a map he is not on")

    def test_with_no_packet_the_panel_says_so(self) -> None:
        said = self.state.map_payload({}, now=NOW)
        self.assertEqual("no position received yet", said["position"]["line"])

    def test_the_panel_and_the_window_read_the_same_position(self) -> None:
        feed.keep(self.store, a_packet(), NOW)
        window = self.state.map_payload({"map": ["1574"]}, now=NOW)
        panel = self.state.map_payload({}, now=NOW)
        self.assertEqual(panel["position"], window["position"])
        self.assertEqual(panel["map"]["you"], window["map"]["you"])


class TheRecordersOwnWordsTests(unittest.TestCase):
    def setUp(self) -> None:
        maps_on_disk.cache_clear()
        map_names.cache_clear()
        self.folder = a_folder(BAVA)
        self.root = self.folder.parent
        self.state = self.root / "state"

    def test_none_yet_until_black_box_ships(self) -> None:
        self.assertEqual("position feed: none yet", feed.NONE_YET)
        self.assertEqual("position feed: none yet", feed.health_clause(None, "", NOW))

    def test_and_then_who_is_where_and_how_long_ago(self) -> None:
        got = feed.Position.from_payload(
            a_packet(), arrived_at=(NOW - _dt.timedelta(seconds=1)).isoformat())
        self.assertEqual("position: Babyrasta on Bava Nisos, from CHINO-DESKTOP, 1 s ago",
                         feed.health_clause(got, "Bava Nisos", NOW))

    def test_the_names_are_read_without_reading_every_map(self) -> None:
        names = map_names(str(self.folder))
        self.assertEqual("Bava Nisos", names[1574])
        self.assertIsInstance(names[1574], str, "names, not maps")

    def test_the_health_window_carries_the_clause_on_the_recorders_row(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "health.py").read_text(
            encoding="utf-8")
        at = said.index("def _recorder_row")
        body = said[at:said.index("\ndef ", at + 10)]
        self.assertIn('health.get("position")', body)
        self.assertIn('feed.get("clause")', body)

    def test_the_recorder_listens_and_stops_listening(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "market.py").read_text(
            encoding="utf-8")
        at = said.index("def run_forever")
        body = said[at:said.index("\n    # ---", at)]
        self.assertIn("self.positions.start()", body)
        self.assertIn("self.positions.stop()", body)

    def test_and_making_a_recorder_does_not_take_the_port(self) -> None:
        said = (Path(__file__).resolve().parent.parent / "compass" / "market.py").read_text(
            encoding="utf-8")
        at = said.index("    def __init__(\n")
        body = said[at:said.index("\n    def ", at + 10)]
        self.assertIn("PositionListener(", body)
        self.assertNotIn(".start()", body)


class TheDotOnThePictureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.map = (WEB / "map.js").read_text(encoding="utf-8")

    def test_the_engine_draws_it(self) -> None:
        # One mark, made once and moved since block 12, section 2: every draw
        # hands it the payload's position, and a stale one greys it.
        self.assertIn("this.drawYou(this.data.map.you);", self.map)
        self.assertIn('this.youNode = node("div", "mapyou");', self.map)
        self.assertIn('this.youNode.classList.toggle("stale", !!you.stale);', self.map)

    def test_the_panel_reads_while_it_is_looked_at_and_the_whole_map_when_it_moved(self) -> None:
        # Block 26, section 3: his mark by the light read, the whole map only when its
        # stamp moved, and nothing at all while another screen shows.
        at = self.map.index("function open()")
        body = self.map[at:self.map.index("\n  function ", at + 10)]
        self.assertNotIn("setInterval(", body)
        self.assertIn("panel, function () { return state.stamp; });", body)
        self.assertIn("state.following.stop();", self.map[self.map.index("function shown(name)"):])

    def test_the_window_reads_the_same_way(self) -> None:
        window = (WEB / "mapwindow.js").read_text(encoding="utf-8")
        self.assertNotIn("setInterval(function () { draw(chosen); }, 1000)", window)
        self.assertIn("function () { draw(chosen); }, function () { return drawn.stamp; });", window)

    def test_no_colour_of_its_own(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        for rule in (".mapyou .tear .edge {", ".mapyou .tear .body {", ".mapyou::after {", ".mapyouname {",
                     ".mapyou.stale .tear .edge, .mapyou.stale .tear .body {"):
            at = css.index("\n" + rule) + 1          # the rule of its own, at the start of a line
            self.assertIn("var(--map-you", css[at:css.index("}", at)])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
