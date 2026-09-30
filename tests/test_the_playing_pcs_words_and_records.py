"""The playing PC's words and records put right (block 17, section 3).

Three findings of 23 September: the map still said the position came "from Black
Box on the PC that plays"; the window wrote "Chino-Desktop" (Windows' spelling)
into its packets, its track folder and its game-session rows while the health
file and Black Box said "CHINO-DESKTOP"; and a window that started while the
game was shut wrote an "opened" and a "closed: the game's process is gone" five
seconds apart (19:27:08-19:27:13), because the shared block still held the last
session.  One spelling now, every reader folding the old one, and a stale block
opens nothing.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass import processes
from gw2api.clock import local_clock
from compass.maps import mumble, own, position
from compass.maps.sender import Sender
from compass.screens import map as screen
from tests.compass_support import temp_root
from tests.test_the_games_own_position import AFakeMapping, a_ticking_game
from tests.test_the_playing_pc_keeps_its_own_track import a_game_block
from tests.test_the_position_record_grows import a_free_port

UTC = _dt.timezone.utc
START = _dt.datetime(2026, 9, 23, 23, 27, 8, tzinfo=UTC)


def settings_in(root: Path) -> SimpleNamespace:
    return SimpleNamespace(storage=SimpleNamespace(state_directory=str(root / "state")))


class AWindow:
    """A scratch window on a PC Windows calls "Chino-Desktop": a fixture block, a
    sender and its own record, seconds driven by hand."""

    def __init__(self, root: Path, *, tick: int, alive: bool, started_tick: int | None) -> None:
        self.at = START
        self.blocks = [a_game_block(tick=tick, character="Babyrasta")]
        self.alive = alive
        with mock.patch.dict(os.environ, {processes.MACHINE_NAME_ENV: "Chino-Desktop"}):
            self.machine = processes.machine_name()
        self.own = own.OwnRecord(settings_in(root), self.machine, now=lambda: self.at,
                                 process_alive=lambda pid: self.alive, started_tick=started_tick)
        # The made game ticks between a look's two reads only in a second it moves (block 36, section 2).
        self.running = False
        ticks = a_ticking_game(self.blocks)
        reader = mumble.Reader(open_it=lambda tag: AFakeMapping(self.blocks), now=lambda: self.at,
                               machine=self.machine, pause=lambda seconds: ticks(seconds) if self.running else None)
        self.mouth = Sender(reader=reader, send_to="127.0.0.1", port=a_free_port(), machine=self.machine,
                            now=lambda: self.at, on_packet=self.own.packet, on_quiet=self.own.quiet)
        self.packets: list[dict] = []

    def second(self, tick: int | None = None) -> None:
        self.running = tick is not None
        if tick is not None:
            self.blocks[0] = a_game_block(tick=tick, character="Babyrasta")
        sent = self.mouth.once()
        if sent is not None:
            self.packets.append(sent)
        self.at += _dt.timedelta(seconds=1)


class AStaleBlockOpensNothingTests(unittest.TestCase):
    def test_a_stale_block_and_no_live_process_write_no_opened_and_no_row(self) -> None:
        root = temp_root()
        window = AWindow(root, tick=900, alive=False, started_tick=900)
        for _ in range(45):                       # the block never moves; the game is shut
            window.second()
        window.mouth.stop()
        self.assertEqual([], own.read_sessions(root / "state"), "no opened, and so no closed")
        self.assertFalse(own.own_folder(root / "state", window.machine).exists(), "no track row either")

    def test_a_live_process_whose_tick_has_not_moved_opens_nothing_until_it_moves(self) -> None:
        root = temp_root()
        window = AWindow(root, tick=900, alive=True, started_tick=900)
        window.second()
        self.assertEqual([], own.read_sessions(root / "state"))
        window.second(tick=901)
        said = own.read_sessions(root / "state")
        self.assertEqual(["opened"], [row["kind"] for row in said])
        self.assertEqual("2026-09-23T23:27:09+00:00", said[0]["at"])
        window.mouth.stop()

    def test_a_dead_process_opens_nothing_even_when_the_tick_moves(self) -> None:
        root = temp_root()
        window = AWindow(root, tick=900, alive=False, started_tick=None)
        for tick in (901, 902, 903):
            window.second(tick=tick)
        window.mouth.stop()
        self.assertEqual([], own.read_sessions(root / "state"))


class OneSpellingTests(unittest.TestCase):
    def test_the_name_is_upper_whatever_windows_calls_the_pc(self) -> None:
        with mock.patch.dict(os.environ, {processes.MACHINE_NAME_ENV: "Chino-Desktop"}):
            self.assertEqual("CHINO-DESKTOP", processes.machine_name())
        self.assertTrue(processes.same_machine("Chino-Desktop", "CHINO-DESKTOP"))

    def test_the_packet_the_folder_the_rows_and_the_health_words_all_say_chino_desktop(self) -> None:
        root = temp_root()
        window = AWindow(root, tick=1, alive=True, started_tick=None)
        for tick in (2, 3, 4):
            window.second(tick=tick)
        window.mouth.stop()
        self.assertEqual({"CHINO-DESKTOP"}, {p["machine"] for p in window.packets})
        folder = own.own_folder(root / "state", window.machine)
        self.assertEqual("CHINO-DESKTOP", folder.name)
        rows = [json.loads(line) for line in next(folder.iterdir()).read_text(encoding="utf-8").splitlines()]
        self.assertEqual({"CHINO-DESKTOP"}, {row["position"]["machine"] for row in rows})
        self.assertEqual({"CHINO-DESKTOP"}, {row["machine"] for row in own.read_sessions(root / "state")})
        self.assertEqual("game running on CHINO-DESKTOP since " + local_clock("2026-09-23T23:27:08+00:00"),
                         own.game_words(root / "state"))
        heard = position.Position.from_payload(dict(window.packets[0], machine="Chino-Desktop"),
                                               arrived_at=START.isoformat(), heard_from=position.COMPASS)
        self.assertEqual("from CHINO-DESKTOP by Compass", position.from_words(heard))


class TheReadersFoldTheOldSpellingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = temp_root() / "state"
        folder = position.folder_of(self.state)
        # Block 16's window wrote its own track and its records as "Chino-Desktop";
        # the recorder heard Black Box's packets as "CHINO-DESKTOP".
        mine = own.own_folder(self.state, "Chino-Desktop")
        mine.mkdir(parents=True)
        second = "2026-09-23T19:02:05+00:00"
        own_row = {"position": {"machine": "Chino-Desktop", "character": "Babyrasta", "map_id": 1206, "at": second},
                   "arrived_at": second, "heard_from": "compass"}
        heard_row = {"position": {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1206,
                                  "at": second}, "arrived_at": second, "heard_from": "blackbox"}
        (mine / "2026-09-23.jsonl").write_text(json.dumps(own_row) + "\n", encoding="utf-8")
        (folder / "2026-09-23.jsonl").write_text(json.dumps(heard_row) + "\n", encoding="utf-8")
        own.sessions_path(self.state).write_text("".join(json.dumps(row) + "\n" for row in (
            {"kind": "opened", "machine": "Chino-Desktop", "at": "2026-09-23T19:02:00+00:00",
             "character": "Babyrasta", "map_id": 1206},
            {"kind": "closed", "machine": "CHINO-DESKTOP", "at": "2026-09-23T21:40:00+00:00",
             "character": "Babyrasta", "map_id": 1206, "because": "it stopped for 30 seconds"},
        )), encoding="utf-8")

    def test_one_pc_one_row_for_the_second_the_own_row_kept(self) -> None:
        rows = own.read_track(self.state, "2026-09-23")
        self.assertEqual(1, len(rows))
        self.assertEqual("compass", rows[0]["heard_from"])

    def test_the_game_words_name_one_pc(self) -> None:
        said = own.game_words(self.state)
        self.assertEqual(1, said.count("game "), said)
        self.assertTrue(said.startswith("game last seen on CHINO-DESKTOP at "), said)


class TheFalsePairIsNoSessionTests(unittest.TestCase):
    def test_an_opened_closed_within_thirty_seconds_is_stepped_over(self) -> None:
        state = temp_root() / "state"
        own.sessions_path(state).parent.mkdir(parents=True)
        own.sessions_path(state).write_text("".join(json.dumps(row) + "\n" for row in (
            {"kind": "opened", "machine": "CHINO-DESKTOP", "at": "2026-09-23T17:00:00+00:00", "character": "B"},
            {"kind": "closed", "machine": "CHINO-DESKTOP", "at": "2026-09-23T18:40:00+00:00", "character": "B",
             "because": "it stopped for 30 seconds"},
            # 23 Sep 19:27:08-19:27:13 on his clock: the stale block's pair.
            {"kind": "opened", "machine": "Chino-Desktop", "at": "2026-09-23T23:27:08+00:00", "character": "B"},
            {"kind": "closed", "machine": "Chino-Desktop", "at": "2026-09-23T23:27:13+00:00", "character": "B",
             "because": "the game's process is gone"},
        )), encoding="utf-8")
        self.assertEqual("game last seen on CHINO-DESKTOP at " + local_clock("2026-09-23T18:40:00+00:00"),
                         own.game_words(state))
        self.assertEqual(4, len(own.read_sessions(state)), "the records themselves are never edited")


class TheMapSentenceTests(unittest.TestCase):
    def test_his_words_letter_for_letter(self) -> None:
        self.assertEqual("from the PC that plays", screen.POSITION_SOURCE)
        self.assertEqual("from the PC that plays", screen.position_card(None, None, START)["source"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
