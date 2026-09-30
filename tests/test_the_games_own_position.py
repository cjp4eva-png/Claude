"""(Step 6, block 4, section 2) The game's own position, read where the game runs.

On CHINO-DESKTOP the window reads MumbleLink itself instead of waiting for Black
Box's packet to cross the network: the same values, a second sooner, and with the
continent coordinates the game's own compass uses rather than a sum of ours.

Everything here is driven with a made-up block, so it runs on any machine.
"""

from __future__ import annotations

import datetime as _dt
import json
import mmap
import os
import struct
import unittest

from compass.maps import mumble
from compass.maps.position import Position, from_words, where_words
from compass.screens.map import NO_POSITION, nothing_live, position_card

NOW = _dt.datetime(2026, 9, 17, 20, 0, tzinfo=_dt.timezone.utc)


def a_block(*, tick: int = 12, character: str = "El Chavo Del Ochö", map_id: int = 1442,
            metres: tuple[float, float, float] = (12.5, 4.0, -67.25),
            continent: tuple[float, float] | None = (35_000.0, 28_000.0),
            context_length: int = 96,
            front: tuple[float, float, float] = (0.6, 0.0, -0.8)) -> bytes:
    """One MumbleLink block, as the game writes it."""
    raw = bytearray(mumble.BLOCK_BYTES)
    struct.pack_into("<I", raw, mumble.UI_VERSION_AT, 2)
    struct.pack_into("<I", raw, mumble.UI_TICK_AT, tick)
    struct.pack_into("<3f", raw, mumble.AVATAR_AT, *metres)
    # fAvatarFront, straight after the position: which way he faces, y up.
    struct.pack_into("<3f", raw, mumble.AVATAR_AT + 12, *front)
    _text(raw, mumble.NAME_AT, "Guild Wars 2")
    _text(raw, mumble.IDENTITY_AT, json.dumps({"name": character, "profession": 4, "map_id": map_id,
                                               "world_id": 1001, "fov": 0.873}))
    struct.pack_into("<I", raw, mumble.CONTEXT_LEN_AT, context_length)
    struct.pack_into("<I", raw, mumble.CONTEXT_AT + mumble.CONTEXT_MAP_ID_AT, map_id)
    struct.pack_into("<I", raw, mumble.CONTEXT_AT + mumble.CONTEXT_MAP_TYPE_AT, 5)
    struct.pack_into("<I", raw, mumble.CONTEXT_AT + mumble.CONTEXT_SHARD_AT, 268_435_480)
    struct.pack_into("<I", raw, mumble.CONTEXT_AT + mumble.CONTEXT_BUILD_AT, 170_000)
    struct.pack_into("<I", raw, mumble.CONTEXT_AT + mumble.CONTEXT_UI_STATE_AT, 0b101)
    if continent is not None:
        struct.pack_into("<2f", raw, mumble.CONTEXT_AT + mumble.CONTEXT_PLAYER_AT, *continent)
    raw[mumble.CONTEXT_AT + mumble.CONTEXT_MOUNT_AT] = 3
    return bytes(raw)


def _text(raw: bytearray, at: int, said: str) -> None:
    encoded = said.encode("utf-16-le")
    raw[at:at + len(encoded)] = encoded


class AFakeMapping:
    """Shared memory as mmap hands it over: seek, read, close.

    It reads whatever the block says now, because the game writes into the same
    memory while the window is holding it open.
    """

    def __init__(self, blocks: list) -> None:
        self.blocks = blocks
        self.at = 0

    def seek(self, at: int) -> None:
        self.at = at

    def read(self, count: int) -> bytes:
        return self.blocks[0][self.at:self.at + count]

    def close(self) -> None:
        pass


def a_ticking_game(blocks: list):  # noqa: ANN201
    """A reader's pause while the made game runs: the game ticks during it.  A look that cannot trust
    the tick it remembers reads the block twice, a tenth of a second apart (block 36, section 2), and
    a game that runs has moved between them - a made block that stands still is a closed game."""

    def pause(seconds: float) -> None:
        raw = bytearray(blocks[0])
        struct.pack_into("<I", raw, mumble.UI_TICK_AT, struct.unpack_from("<I", raw, mumble.UI_TICK_AT)[0] + 1)
        blocks[0] = bytes(raw)

    return pause


class TheBlockReadsTests(unittest.TestCase):
    def block(self, **over) -> mumble.Block:   # type: ignore[no-untyped-def]
        return mumble.Block(a_block(**over))

    def test_every_number_the_owner_asked_for_comes_out_of_it(self) -> None:
        block = self.block()
        self.assertEqual(2, block.ui_version)
        self.assertEqual(12, block.ui_tick)
        self.assertEqual("Guild Wars 2", block.name)
        self.assertEqual("El Chavo Del Ochö", block.character)
        self.assertEqual(1442, block.map_id)
        self.assertEqual(5, block.map_type)
        self.assertEqual(268_435_480, block.shard_id)
        self.assertEqual(170_000, block.build_id)
        self.assertEqual(0b101, block.ui_state)
        self.assertEqual(3, block.mount)
        self.assertEqual((35_000.0, 28_000.0), block.continent)
        self.assertEqual((12.5, 4.0, -67.25), block.metres)
        self.assertTrue(block.playing)

    def test_the_identity_json_is_read_and_a_broken_one_is_not_a_crash(self) -> None:
        self.assertEqual(1442, self.block().identity["map_id"])
        raw = bytearray(a_block())
        _text(raw, mumble.IDENTITY_AT, "{not json at all")
        self.assertEqual({}, mumble.Block(bytes(raw)).identity)
        self.assertEqual("", mumble.Block(bytes(raw)).character)

    def test_a_context_too_short_for_the_compass_numbers_says_so(self) -> None:
        block = self.block(context_length=48)
        self.assertIsNone(block.continent, "nothing is read past what the context says it holds")
        self.assertEqual(1442, block.map_id, "and what is inside it still is")

    def test_an_empty_block_is_not_a_game(self) -> None:
        block = mumble.Block(bytes(mumble.BLOCK_BYTES))
        self.assertFalse(block.playing)
        self.assertIsNone(block.map_id)
        self.assertEqual("", block.character)

    def test_the_facing_is_read_now_that_he_has_asked_for_it(self) -> None:
        # Block 12, section 2.  He once asked for no facing, and on 20 September
        # at 20:21 he asked for the arrow: "lets do add to the compass map the way
        # my character is facing at all times".  fAvatarFront's x and z, the
        # same pair a Black Box packet carries.
        self.assertEqual(mumble.AVATAR_AT + 12, mumble.FRONT_AT)
        found = mumble.Block(a_block(front=(0.6, 0.25, -0.8))).facing
        self.assertAlmostEqual(0.6, found[0], places=6)
        self.assertAlmostEqual(-0.8, found[1], places=6)

    def test_a_front_of_nothing_is_no_facing(self) -> None:
        self.assertIsNone(mumble.Block(a_block(front=(0.0, 0.0, 0.0))).facing)
        self.assertIsNone(mumble.Block(a_block(front=(0.0, 1.0, 0.0))).facing,
                          "straight up or down says nothing about the ground")
        self.assertIsNone(mumble.Block(a_block(front=(float("nan"), 0.0, 1.0))).facing)


class WhatTheWindowReadsTests(unittest.TestCase):
    def reader(self, blocks, at=NOW, *, running=True):  # type: ignore[no-untyped-def]
        """A reader over a list of blocks, one per read, and a clock we move; the made game
        ticks while the reader pauses between two reads, unless it is not ``running``."""
        self.clock = [at]
        self.blocks = list(blocks)

        def open_it(tag):                       # noqa: ANN001
            return AFakeMapping(self.blocks)

        reader = mumble.Reader(now=lambda: self.clock[0], open_it=open_it, machine="CHINO-DESKTOP",
                               pause=a_ticking_game(self.blocks) if running else (lambda seconds: None))
        return reader

    def test_it_reads_the_game_as_an_ordinary_position(self) -> None:
        reader = self.reader([a_block()])
        found = reader.look()
        self.assertIsInstance(found, Position)
        self.assertEqual("El Chavo Del Ochö", found.character)
        self.assertEqual(1442, found.map_id)
        self.assertEqual("CHINO-DESKTOP", found.machine)
        self.assertEqual(mumble.FROM_THIS_PC, found.source)
        self.assertAlmostEqual(0.6, found.facing[0], places=6)
        self.assertAlmostEqual(-0.8, found.facing[1], places=6)
        self.assertEqual((35_000.0, 28_000.0), found.continent)

    def test_the_continent_numbers_are_used_as_they_are(self) -> None:
        reader = self.reader([a_block()])
        found = reader.look()

        class Map:
            id = 1442
            map_rect = ((0, 0), (10_000, 10_000))
            continent_rect = ((0, 0), (1_000, 1_000))

        self.assertEqual((35_000.0, 28_000.0), found.on(Map()),
                         "the game's own compass numbers, not a sum of ours")

    def test_without_them_the_metres_are_converted_the_settled_way(self) -> None:
        from compass.maps.places import to_continent
        from compass.maps.position import INCHES_PER_METRE, Z_SIGN

        reader = self.reader([a_block(continent=None, context_length=48)])
        found = reader.look()
        self.assertIsNone(found.continent)

        class Map:
            id = 1442
            map_rect = ((-10_000, -10_000), (10_000, 10_000))
            continent_rect = ((10_000, 10_000), (12_000, 12_000))

        across = 12.5 * INCHES_PER_METRE
        down = -67.25 * INCHES_PER_METRE * Z_SIGN
        self.assertEqual(to_continent(across, down, Map.map_rect, Map.continent_rect), found.on(Map()))

    def test_a_game_that_is_not_running_is_simply_no_position(self) -> None:
        reader = self.reader([bytes(mumble.BLOCK_BYTES)])
        self.assertIsNone(reader.look())

    def test_a_tick_that_has_stopped_moving_is_not_a_live_position(self) -> None:
        reader = self.reader([a_block(tick=7)])
        self.assertIsNotNone(reader.look(), "the first read is live")
        self.clock[0] = NOW + _dt.timedelta(seconds=mumble.STOPPED_SECONDS + 1)
        self.assertIsNone(reader.look(), "the game was closed and left its block behind")
        self.blocks[0] = a_block(tick=100)
        self.assertIsNotNone(reader.look(), "and it comes back the moment the tick moves")

    def test_nothing_is_ever_written(self) -> None:
        reader = self.reader([a_block()], running=False)          # no made game writing either
        before = bytes(self.blocks[0])
        reader.look()
        self.assertEqual(before, self.blocks[0])


@unittest.skipUnless(os.name == "nt", "the game's block is a Windows named mapping")
class TheWindowNeverTakesTheBlockFromTheGameTests(unittest.TestCase):
    """Found on 18 September while proving block 5's section 4.

    The obvious way to read a named piece of shared memory in Python *creates* it
    when it is not there, read-only - and Windows then refuses the game its own
    read-write mapping when it starts.  A Compass window left open on the PC he
    plays on would have taken MumbleLink away from the game, and from Black Box,
    which reads it to broadcast his position.  Measured here, in this order:
    a writer alone succeeds; a reader beside a writer succeeds; a writer after a
    read-only *create* fails.  So Compass opens and never creates.
    """

    TAG = "CompassTestMumbleLink"

    def test_opening_a_block_that_is_not_there_creates_nothing(self) -> None:
        self.assertIsNone(mumble.open_block(self.TAG), "nothing of that name exists yet")
        # ...and because nothing was created, the game can still make its own.
        writer = mmap.mmap(-1, mumble.BLOCK_BYTES, tagname=self.TAG, access=mmap.ACCESS_WRITE)
        self.addCleanup(writer.close)
        writer.seek(0)
        writer.write(a_block())
        opened = mumble.open_block(self.TAG)
        self.assertIsNotNone(opened, "and once the game is there, the window reads it")
        self.addCleanup(opened.close)
        opened.seek(0)
        self.assertEqual(a_block()[:64], opened.read(mumble.BLOCK_BYTES)[:64])

    def test_the_way_that_would_have_broken_it(self) -> None:
        """The measurement itself, so nobody goes back to mmap by accident."""
        reader = mmap.mmap(-1, mumble.BLOCK_BYTES, tagname=self.TAG + "2", access=mmap.ACCESS_READ)
        self.addCleanup(reader.close)
        with self.assertRaises(OSError):
            mmap.mmap(-1, mumble.BLOCK_BYTES, tagname=self.TAG + "2", access=mmap.ACCESS_WRITE)

    def test_and_a_reader_beside_a_writer_is_fine_which_is_the_real_case(self) -> None:
        writer = mmap.mmap(-1, mumble.BLOCK_BYTES, tagname=self.TAG + "3", access=mmap.ACCESS_WRITE)
        self.addCleanup(writer.close)
        opened = mumble.open_block(self.TAG + "3")
        self.assertIsNotNone(opened)
        self.addCleanup(opened.close)


class WhatTheCardSaysTests(unittest.TestCase):
    def a_position(self, **over):               # type: ignore[no-untyped-def]
        said = {"machine": "CHINO-DESKTOP", "character": "El Chavo Del Ochö", "map_id": 1442,
                "x": 1.0, "y": 0.0, "z": 1.0, "facing": None, "at": NOW.isoformat(),
                "arrived_at": NOW.isoformat(), "source": mumble.FROM_THIS_PC,
                "continent": (100.0, 200.0)}
        said.update(over)
        return Position(**said)                 # type: ignore[arg-type]

    class Map:
        id = 1442
        name = "Shipwreck Strand"
        region = "Janthir"
        map_rect = ((0, 0), (1, 1))
        continent_rect = ((0, 0), (1, 1))

    def test_from_this_pcs_game(self) -> None:
        card = position_card(self.a_position(), self.Map(), NOW)
        self.assertEqual("El Chavo Del Ochö on Shipwreck Strand, from this PC's game · 0 s ago",
                         card["line"])
        self.assertEqual({"x": 100.0, "y": 200.0, "name": "El Chavo Del Ochö", "stale": False},
                         card["dot"])

    def test_from_the_machine_that_sent_the_packet(self) -> None:
        card = position_card(self.a_position(source="", continent=None), self.Map(), NOW)
        self.assertIn("from CHINO-DESKTOP", card["line"])
        self.assertNotIn("this PC's game", card["line"])

    def test_the_health_line_says_it_the_same_way(self) -> None:
        self.assertEqual("El Chavo Del Ochö on Shipwreck Strand, from this PC's game, 0 s ago",
                         where_words(self.a_position(), "Shipwreck Strand", NOW))
        self.assertEqual("from this PC's game", from_words(self.a_position()))
        self.assertEqual("from CHINO-DESKTOP", from_words(self.a_position(source="")))

    def test_with_no_game_and_no_packet_it_says_both(self) -> None:
        self.assertEqual("no position: the game is not running on this PC, and nothing heard "
                         "from Black Box since 17:04",
                         nothing_live("2026-09-17T21:04:00+00:00"))
        self.assertIn("nothing has been heard from Black Box", nothing_live())
        # And the card with nothing at all is still the old sentence.
        self.assertEqual(NO_POSITION, position_card(None, self.Map(), NOW)["line"])


class WhichOneTheWindowShowsTests(unittest.TestCase):
    """Mumble while it ticks; the packets the moment it stops."""

    def setUp(self) -> None:
        from compass.server import AppState

        from tests.compass_support import make_settings, temp_root

        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.state = AppState(self.settings)
        self.blocks = [a_block()]
        self.clock = [NOW]

        def open_it(tag):                       # noqa: ANN001
            return AFakeMapping(self.blocks)

        self.state._mumble = mumble.Reader(now=lambda: self.clock[0], open_it=open_it,
                                           machine="CHINO-DESKTOP", pause=a_ticking_game(self.blocks))

    def a_packet(self, at: _dt.datetime) -> None:
        from compass.maps.position import keep

        keep(self.settings.storage.state_directory,
             {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1442,
              "x": 1.0, "y": 0.0, "z": 2.0, "at": at.isoformat()}, at)

    def test_the_game_here_wins_over_the_packet(self) -> None:
        self.a_packet(NOW)
        found = self.state.position()
        self.assertEqual(mumble.FROM_THIS_PC, found.source)
        self.assertEqual("El Chavo Del Ochö", found.character)

    def test_when_the_game_stops_the_packets_answer_again(self) -> None:
        self.a_packet(NOW)
        self.state.position()
        self.clock[0] = NOW + _dt.timedelta(seconds=mumble.STOPPED_SECONDS + 1)
        found = self.state.position()
        self.assertEqual("", found.source, "the packet, as before")
        self.assertEqual("Babyrasta", found.character)

    def test_the_note_under_a_line_from_the_game_says_the_game(self) -> None:
        """Block 5, section 4.  On CHINO-DESKTOP at 23:23 the line read "from this
        PC's game" and the note under it still said the window was listening for
        Black Box's packets."""
        from compass.screens.map import FROM_THE_GAME_SOURCE

        self.a_packet(NOW)
        card = self.state.position_payload(None, NOW)
        self.assertIn("from this PC's game", card["line"])
        self.assertEqual(FROM_THE_GAME_SOURCE, card["source"])
        self.assertEqual("read from the game on this PC, once a second", card["source"])

    def test_and_the_note_under_a_line_from_the_packets_is_the_packets(self) -> None:
        from compass.screens.map import POSITION_SOURCE

        self.a_packet(NOW)
        self.blocks[0] = bytes(mumble.BLOCK_BYTES)          # no game on this PC
        card = self.state.position_payload(None, NOW)
        self.assertIn("Babyrasta", card["line"])
        self.assertNotIn("this PC's game", card["line"])
        self.assertEqual(POSITION_SOURCE, card["source"])

    def test_with_the_game_shut_and_the_packets_old_the_card_says_both(self) -> None:
        long_ago = NOW - _dt.timedelta(hours=2)
        self.a_packet(long_ago)
        self.blocks[0] = bytes(mumble.BLOCK_BYTES)          # no game on this PC
        card = self.state.position_payload(None, NOW)
        self.assertIn("the game is not running on this PC", card["line"])
        self.assertIn("nothing heard from Black Box since", card["line"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
