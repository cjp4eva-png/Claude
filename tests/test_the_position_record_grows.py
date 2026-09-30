"""The position record grows, and the Compass window sends it (block 16, section 5;
item 66, item 102's field of view, the karma study's holes).

The window on the PC he plays on reads the game's own block - now also the
camera's position and direction, the instance, the field of view, the team
colour and the ui state's bits by name - and sends all of it once a second on
Compass's own port.  The recorder hears both feeds and keeps one per machine
and second: Compass's while any arrived in the last five seconds, Black Box's
otherwise.  Every track row carries every field and which feed brought it.
No game runs here: a fixture block drives it.
"""

from __future__ import annotations

import datetime as _dt
import json
import socket
import struct
import unittest
from pathlib import Path

from compass.maps import mumble, position
from compass.maps.sender import Sender, packet_of
from tests.compass_support import temp_root
from tests.test_the_games_own_position import AFakeMapping, a_block, a_ticking_game

ROOT = Path(__file__).resolve().parents[1]
UTC = _dt.timezone.utc


def a_whole_block(*, ui_state: int = 64 | 8 | 1, context_length: int = 48, tick: int = 12,
                  character: str = "Babyrasta") -> bytes:
    """The fixture block of block 12's tests, with block 16's fields filled in."""
    raw = bytearray(a_block(context_length=context_length, tick=tick, character=character, map_id=1206))
    struct.pack_into("<3f", raw, mumble.CAMERA_AT, 10.0, 6.5, -60.0)
    struct.pack_into("<3f", raw, mumble.CAMERA_FRONT_AT, 0.5, -0.2, -0.84)
    struct.pack_into("<3f", raw, mumble.CAMERA_TOP_AT, 0.0, 1.0, 0.0)
    identity = json.dumps({"name": character, "profession": 4, "map_id": 1206, "world_id": 1001,
                           "team_color_id": 9, "commander": False, "fov": 0.873, "uisz": 1})
    raw[mumble.IDENTITY_AT:mumble.IDENTITY_AT + 512] = bytes(512)
    encoded = identity.encode("utf-16-le")
    raw[mumble.IDENTITY_AT:mumble.IDENTITY_AT + len(encoded)] = encoded
    struct.pack_into("<I", raw, mumble.CONTEXT_AT + mumble.CONTEXT_INSTANCE_AT, 77)
    struct.pack_into("<I", raw, mumble.CONTEXT_AT + mumble.CONTEXT_UI_STATE_AT, ui_state)
    raw[mumble.CONTEXT_AT + mumble.CONTEXT_MOUNT_AT] = 5
    return bytes(raw)


class TheBlockSaysMoreTests(unittest.TestCase):
    def test_the_camera_the_instance_the_fov_and_the_team_colour(self) -> None:
        block = mumble.Block(a_whole_block())
        self.assertEqual((10.0, 6.5, -60.0), block.camera_position)
        self.assertEqual(0.5, round(block.camera_front[0], 6))
        self.assertEqual(77, block.instance)
        self.assertEqual(0.873, round(block.fov, 3))
        self.assertEqual(9, block.team_color_id)

    def test_the_ui_bits_by_the_wikis_numbering(self) -> None:
        # Bit 1 = IsMapOpen (1), bit 4 = Game has focus (8), bit 7 = Is in Combat (64).
        ui = mumble.Block(a_whole_block(ui_state=64 | 8 | 1)).ui
        self.assertEqual({"map_open": True, "compass_top_right": False, "compass_rotation_enabled": False,
                          "game_has_focus": True, "competitive": False, "textbox_has_focus": False,
                          "in_combat": True}, ui)
        self.assertFalse(mumble.Block(a_whole_block(ui_state=0)).ui["in_combat"])

    def test_the_ui_state_and_the_mount_are_read_past_a_context_len_of_48(self) -> None:
        # The wiki: "Despite the actual context containing more data, this value is currently 48."
        block = mumble.Block(a_whole_block(context_length=48, ui_state=64))
        self.assertEqual(64, block.ui_state)
        self.assertEqual(5, block.mount)
        self.assertIsNone(block.continent, "the settled position rule is unchanged")


class ThePacketTests(unittest.TestCase):
    def test_every_field_the_block_reads(self) -> None:
        at = _dt.datetime(2026, 9, 23, 22, 0, 1, tzinfo=UTC)
        packet = packet_of(mumble.Block(a_whole_block()), "CHINO-DESKTOP", at)
        self.assertEqual(
            ["machine", "character", "map_id", "map_type", "shard_id", "instance", "build_id", "ui", "mount",
             "x", "y", "z", "facing", "camera_position", "camera_front", "fov", "team_color_id", "ui_tick",
             "width", "height", "continent", "at"], list(packet))
        self.assertEqual(("CHINO-DESKTOP", "Babyrasta", 1206, 77, 9, 12, 5),
                         (packet["machine"], packet["character"], packet["map_id"], packet["instance"],
                          packet["team_color_id"], packet["ui_tick"], packet["mount"]))
        self.assertTrue(packet["ui"]["in_combat"])
        self.assertEqual([10.0, 6.5, -60.0], packet["camera_position"])
        self.assertEqual("2026-09-23T22:00:01+00:00", packet["at"])


def a_free_port() -> int:
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


class ASentPacketIsHeardAndWrittenTests(unittest.TestCase):
    def test_a_scratch_window_sends_and_a_scratch_ear_writes_every_field(self) -> None:
        state = temp_root() / "state"
        port = a_free_port()
        ear = position.Listener(state, port=port, heard_from=position.COMPASS, chooser=position.Chooser(),
                                share_port=False)
        self.assertTrue(ear.open())
        try:
            blocks = [a_whole_block()]              # a game that runs: it ticks between two reads (block 36, 2)
            reader = mumble.Reader(open_it=lambda tag: AFakeMapping(blocks), machine="CHINO-DESKTOP",
                                   pause=a_ticking_game(blocks))
            mouth = Sender(reader=reader, send_to="127.0.0.1", port=port)
            sent = mouth.once()
            self.assertIsNotNone(sent)
            heard = ear.once()
        finally:
            ear.stop()
            mouth.stop()
        self.assertIsNotNone(heard)
        rows = [json.loads(line) for line in next((state / "positions").glob("????-??-??.jsonl"))
                .read_text(encoding="utf-8").splitlines()]
        self.assertEqual(1, len(rows))
        row = rows[0]
        self.assertEqual("compass", row["heard_from"])
        for name in position.NEW_FIELDS:
            self.assertIn(name, row["position"], name)
            if name in ("width", "height"):
                continue                     # the game's window: none on a test's PC (block 26, 6)
            self.assertIsNotNone(row["position"][name], name)
        self.assertEqual(0.873, round(row["position"]["fov"], 3))
        self.assertTrue(row["position"]["ui"]["in_combat"])

    def test_a_black_box_row_carries_the_new_fields_as_null(self) -> None:
        state = temp_root() / "state"
        payload = {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1206,
                   "x": 1.0, "y": 2.0, "z": 3.0, "facing": [0.1, -0.9], "at": "2026-09-23T22:00:00+00:00"}
        position.keep(state, payload, _dt.datetime(2026, 9, 23, 22, 0, tzinfo=UTC), heard_from=position.BLACKBOX)
        row = json.loads(next((state / "positions").glob("????-??-??.jsonl")).read_text(encoding="utf-8"))
        self.assertEqual("blackbox", row["heard_from"])
        self.assertEqual({name: None for name in position.NEW_FIELDS},
                         {name: row["position"][name] for name in position.NEW_FIELDS})


class TheChooserTests(unittest.TestCase):
    def test_compass_is_kept_and_black_box_waits_five_seconds(self) -> None:
        choose = position.Chooser()
        t = _dt.datetime(2026, 9, 23, 22, 0, 0, 100000, tzinfo=UTC)
        self.assertTrue(choose.wanted("CHINO-DESKTOP", position.COMPASS, t))
        self.assertFalse(choose.wanted("CHINO-DESKTOP", position.BLACKBOX, t + _dt.timedelta(seconds=1)))
        self.assertFalse(choose.wanted("CHINO-DESKTOP", position.BLACKBOX, t + _dt.timedelta(seconds=4.8)))
        self.assertTrue(choose.wanted("CHINO-DESKTOP", position.BLACKBOX, t + _dt.timedelta(seconds=5.2)))

    def test_never_both_for_the_same_second(self) -> None:
        choose = position.Chooser()
        t = _dt.datetime(2026, 9, 23, 22, 0, 0, 100000, tzinfo=UTC)
        self.assertTrue(choose.wanted("CHINO-DESKTOP", position.BLACKBOX, t))
        self.assertFalse(choose.wanted("CHINO-DESKTOP", position.COMPASS, t + _dt.timedelta(milliseconds=500)))
        self.assertTrue(choose.wanted("CHINO-DESKTOP", position.COMPASS, t + _dt.timedelta(seconds=1)))

    def test_another_machine_is_its_own(self) -> None:
        choose = position.Chooser()
        t = _dt.datetime(2026, 9, 23, 22, 0, 0, tzinfo=UTC)
        self.assertTrue(choose.wanted("CHINO-DESKTOP", position.COMPASS, t))
        self.assertTrue(choose.wanted("LAPTOP", position.BLACKBOX, t))


class WhichFeedItHearsTests(unittest.TestCase):
    def test_the_health_words(self) -> None:
        now = _dt.datetime(2026, 9, 20, 22, 0, 30, tzinfo=UTC)
        base = {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1206, "x": 1.0, "z": 3.0}
        heard = position.Position.from_payload(base, arrived_at="2026-09-20T22:00:27+00:00",
                                               heard_from=position.COMPASS)
        self.assertEqual("position: Babyrasta on Mistlock Sanctuary, from CHINO-DESKTOP by Compass, 3 s ago",
                         position.health_clause(heard, "Mistlock Sanctuary", now))
        heard = position.Position.from_payload(base, arrived_at="2026-09-20T22:00:27+00:00",
                                               heard_from=position.BLACKBOX)
        self.assertIn("from CHINO-DESKTOP by Black Box", position.health_clause(heard, "Mistlock Sanctuary", now))

    def test_the_recorder_listens_on_both_ports_with_one_chooser(self) -> None:
        source = (ROOT / "compass" / "market.py").read_text(encoding="utf-8")
        self.assertIn("heard_from=position_feed.BLACKBOX, chooser=self._choose_position", source)
        self.assertIn("heard_from=position_feed.COMPASS, chooser=self._choose_position", source)
        self.assertIn("self.compass_positions.start()", source)
        server = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        self.assertIn("self.start_sending()", server)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
