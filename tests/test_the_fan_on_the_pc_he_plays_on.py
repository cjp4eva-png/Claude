"""The fan on the PC he plays on (block 30; list item 172).

Read on his CHINO-DESKTOP on 27 September at 22:4x, the game running: the window's
/api/map/you answered {"map_id": 1554, "angle": 236.7, "from": "this PC's game",
"fov": null, "fan": null}.  The window there reads the game itself, and that reading
made a Position of its own with no field of view and no window size - block 16's
code - while block 26 had added both to the packet.  So the fan showed only where a
position arrived by packet.  Now the reading IS the packet (``mumble.position_of``):
every field the packet carries, the game window's size from the one rule the packet
takes it from (``mumble.GameWindow``).

No game runs here: the suite's own fixture blocks drive it (an identity with "fov").
"""

from __future__ import annotations

import datetime as _dt
import json
import struct
import unittest
from pathlib import Path
from unittest import mock

from compass.maps import mumble, sender
from compass.maps.position import ASPECT_ASSUMED, NEW_FIELDS, Position, fan_degrees
from compass.maps.sender import Sender, packet_of
from tests.compass_support import make_settings
from tests.test_the_games_own_position import AFakeMapping, a_block, a_ticking_game
from tests.test_the_position_record_grows import a_whole_block

NOW = _dt.datetime(2026, 9, 27, 22, 45, 0, tzinfo=_dt.timezone.utc)
GAME_PID = 4242


def with_process(raw: bytes, pid: int = GAME_PID) -> bytes:
    """The block naming the game's own process, as the game's context does."""
    out = bytearray(raw)
    struct.pack_into("<I", out, mumble.CONTEXT_AT + mumble.CONTEXT_PROCESS_AT, pid)
    return bytes(out)


def with_identity(raw: bytes, **identity) -> bytes:  # noqa: ANN003
    out = bytearray(raw)
    out[mumble.IDENTITY_AT:mumble.IDENTITY_AT + 512] = bytes(512)
    encoded = json.dumps(identity).encode("utf-16-le")
    out[mumble.IDENTITY_AT:mumble.IDENTITY_AT + len(encoded)] = encoded
    return bytes(out)


def a_reader(raw: bytes) -> mumble.Reader:
    """A reader of the made game's block; the game ticks between a first look's two reads (block 36, 2)."""
    blocks = [raw]
    return mumble.Reader(now=lambda: NOW, open_it=lambda tag: AFakeMapping(blocks), machine="CHINO-DESKTOP",
                         pause=a_ticking_game(blocks))


def the_packets_position(raw: bytes, size=(None, None)) -> Position:  # noqa: ANN001
    """The same block by the packet path: what the window sends, as the recorder reads it."""
    packet = packet_of(mumble.Block(raw), "CHINO-DESKTOP", NOW, size)
    return Position.from_payload(json.loads(json.dumps(packet)), arrived_at=NOW.isoformat(), heard_from="compass")


class TheReadingCarriesThePacketsFieldsTests(unittest.TestCase):
    def test_the_field_of_view_is_the_identitys(self) -> None:
        found = a_reader(a_whole_block()).look()
        self.assertEqual(mumble.FROM_THIS_PC, found.source)
        self.assertAlmostEqual(0.873, found.fov, places=6, msg="the identity's fov, radians")
        self.assertEqual(mumble.Block(a_whole_block()).fov, found.fov)

    def test_every_field_the_packet_carries_the_block_knows(self) -> None:
        with mock.patch.object(mumble, "game_window_size", return_value=(2560, 1080)):
            here = a_reader(with_process(a_whole_block())).look()
        there = the_packets_position(with_process(a_whole_block()), (2560, 1080))
        for name in NEW_FIELDS:
            self.assertEqual(getattr(there, name), getattr(here, name), name)
        # ...and block 16's and block 12's own, which the reading had before.
        for name in ("machine", "character", "map_id", "x", "y", "z", "facing", "continent", "at"):
            self.assertEqual(getattr(there, name), getattr(here, name), name)
        self.assertEqual((9, 12, 77, 5, 1206, 170_000), (here.team_color_id, here.ui_tick, here.instance, here.mount,
                                                          here.map_id, here.build_id))
        self.assertTrue(here.ui["in_combat"])
        self.assertEqual((10.0, 6.5, -60.0), here.camera_position)
        self.assertEqual((2560, 1080), (here.width, here.height))
        # What is not the packet's: where it came from, and that no feed brought it.
        self.assertEqual(("this PC's game", "", "compass"), (here.source, here.heard_from, there.heard_from))

    def test_its_row_is_every_field_whole(self) -> None:
        said = a_reader(a_whole_block()).look().payload()
        for name in NEW_FIELDS:
            self.assertIn(name, said, name)
        self.assertEqual("this PC's game", said["source"])

    def test_a_block_the_packet_would_refuse_is_no_position_here_either(self) -> None:
        raw = bytearray(a_whole_block())
        struct.pack_into("<3f", raw, mumble.AVATAR_AT, float("nan"), 0.0, 1.0)
        self.assertIsNone(a_reader(bytes(raw)).look(), "one rule: the packet path refuses a metre not a number")


class TheFanIsTheSameBothWaysTests(unittest.TestCase):
    def test_the_suites_block_at_the_game_windows_shape(self) -> None:
        with mock.patch.object(mumble, "game_window_size", return_value=(3440, 1440)):
            here = fan_degrees(a_reader(with_process(a_whole_block())).look())
        there = fan_degrees(the_packets_position(with_process(a_whole_block()), (3440, 1440)))
        print(f"\n[the fan, fov 0.873 at 3440 x 1440] the reading {here}, the packet {there}")
        self.assertEqual(there, here)
        self.assertEqual((96.2, ""), here)

    def test_the_suites_block_with_no_game_window_found(self) -> None:
        here = fan_degrees(a_reader(a_whole_block()).look())
        there = fan_degrees(the_packets_position(a_whole_block()))
        print(f"[the fan, fov 0.873, no window found] the reading {here}, the packet {there}")
        self.assertEqual(there, here)
        self.assertEqual((79.3, ASPECT_ASSUMED), here)

    def test_his_own_reading_of_27_september(self) -> None:
        """His packet of 22:59:38 EDT (DEDICATED-PC's latest.json, read, never written):
        Remamis on map 1206, fov 1.222, his game's window 3840 x 2160."""
        raw = with_process(with_identity(a_whole_block(character="Remamis"), name="Remamis", profession=8,
                                         map_id=1206, world_id=1001, team_color_id=0, commander=False,
                                         fov=1.222, uisz=1))
        with mock.patch.object(mumble, "game_window_size", return_value=(3840, 2160)):
            found = a_reader(raw).look()
        there = fan_degrees(the_packets_position(raw, (3840, 2160)))
        print(f"[the fan, his 1.222 at 3840 x 2160] the reading {fan_degrees(found)}, the packet {there}")
        self.assertEqual(1.222, round(found.fov, 3))
        self.assertEqual((102.5, ""), fan_degrees(found))
        self.assertEqual(there, fan_degrees(found))


class OneRuleForTheWindowsSizeTests(unittest.TestCase):
    def test_the_sender_has_no_copy_of_its_own(self) -> None:
        self.assertIs(mumble.game_window_size, sender.game_window_size)
        body = Path(sender.__file__).read_text(encoding="utf-8")
        self.assertNotIn("EnumWindows", body, "the window is looked for in one place: compass.maps.mumble")
        self.assertNotIn("WINDOW_EVERY_SECONDS", body)

    def test_the_reading_and_the_sender_both_ask_the_same_rule(self) -> None:
        asked: list[int] = []

        def found(pid: int):  # noqa: ANN202
            asked.append(pid)
            return (1280, 960)

        raw = with_process(a_whole_block())
        with mock.patch.object(mumble, "game_window_size", side_effect=found):
            here = a_reader(raw).look()
            mouth = Sender(reader=a_reader(raw), send_to="127.0.0.1", port=9, machine="CHINO-DESKTOP")
            packet, _block = mouth.packet()
        self.assertEqual([GAME_PID, GAME_PID], asked, "each asked the block's own process")
        self.assertEqual((1280, 960), (here.width, here.height))
        self.assertEqual((1280, 960), (packet["width"], packet["height"]))

    def test_looked_for_again_every_ten_seconds_or_for_another_process(self) -> None:
        asked: list[int] = []
        clock = [1000.0]

        def found(pid: int):  # noqa: ANN202
            asked.append(pid)
            return (1920, 1080)

        reader = a_reader(with_process(a_whole_block()))
        reader.game_window = mumble.GameWindow(clock=lambda: clock[0])
        with mock.patch.object(mumble, "game_window_size", side_effect=found):
            for _ in range(5):
                reader.look()
            clock[0] += mumble.WINDOW_EVERY_SECONDS - 0.1
            reader.look()
            self.assertEqual(1, len(asked), "once in ten seconds, however often the map asks")
            clock[0] += 0.2
            reader.look()
            self.assertEqual(2, len(asked))
            reader.game_window.size(mumble.Block(with_process(a_whole_block(), 777)))
            self.assertEqual([GAME_PID, GAME_PID, 777], asked, "a new game process is looked for at once")
        self.assertEqual(10.0, mumble.WINDOW_EVERY_SECONDS)

    def test_no_window_found_is_no_size_and_the_fan_says_it_assumed(self) -> None:
        with mock.patch.object(mumble, "game_window_size", return_value=(None, None)):
            found = a_reader(with_process(a_whole_block())).look()
        self.assertEqual((None, None), (found.width, found.height))
        self.assertEqual(ASPECT_ASSUMED, fan_degrees(found)[1])

    def test_a_block_naming_no_process_looks_for_no_window(self) -> None:
        self.assertEqual((None, None), mumble.game_window_size(0))
        self.assertEqual((None, None), a_reader(a_whole_block()).game_window.size(mumble.Block(a_whole_block())))


class TheWindowOnThePlayingPcAnswersTheFanTests(unittest.TestCase):
    """The light read /api/map/you on a window whose position is the game's own reading."""

    def setUp(self) -> None:
        from compass.maps import maps_on_disk
        from compass.maps.places import map_names
        from compass.server import AppState
        from tests.test_map_places import BAVA, a_folder

        maps_on_disk.cache_clear()
        map_names.cache_clear()
        self.addCleanup(maps_on_disk.cache_clear)
        self.addCleanup(map_names.cache_clear)
        self.state = AppState(make_settings(a_folder(BAVA).parent))
        raw = with_process(a_block(map_id=1574, continent=(37_000.0, 11_624.0), front=(0.6, 0.0, -0.8)))
        self.state._mumble = a_reader(raw)

    def test_fov_and_fan_are_not_null(self) -> None:
        with mock.patch.object(mumble, "game_window_size", return_value=(None, None)):
            said = self.state.where_you_are(NOW)
        print(f"[the light read, the game read on this PC] from {said['from']!r}, angle {said['angle']}, "
              f"fov {said['fov']}, fan {said['fan']}, note {said['fan_note']!r}")
        self.assertEqual("this PC's game", said["from"])
        self.assertIsNotNone(said["angle"])
        self.assertAlmostEqual(0.873, said["fov"], places=6)
        self.assertEqual(79.3, said["fan"])
        self.assertEqual(ASPECT_ASSUMED, said["fan_note"])

    def test_the_game_windows_shape_reaches_the_light_read(self) -> None:
        with mock.patch.object(mumble, "game_window_size", return_value=(1280, 960)):
            said = self.state.where_you_are(NOW)
        self.assertEqual((fan_degrees(self.state._mumble.last)[0], ""), (said["fan"], said["fan_note"]))
        self.assertEqual(63.8, said["fan"], "0.873 across a 4:3 window")

    def test_the_whole_map_payload_draws_it_too(self) -> None:
        with mock.patch.object(mumble, "game_window_size", return_value=(None, None)):
            you = self.state.map_payload({}, now=NOW)["map"]["you"]
        self.assertEqual((79.3, ASPECT_ASSUMED), (you["fan"], you["fan_note"]))


if __name__ == "__main__":
    unittest.main()
