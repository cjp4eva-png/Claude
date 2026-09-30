"""The playing PC's own track, and the game-session records (block 16, section 6;
the karma study's holes 2 and 3).

The window on the PC he plays on writes its own track from the game's own block,
one row a second, and three kinds of game-session record: "opened", "character"
and "closed".  Both travel to DEDICATED-PC - the records by the journal, the
track by its own day files beside it - and arrive there whole.  No game runs
here: a fixture block drives a scratch window, and the two PCs are the scratch
pair block 3 built.
"""

from __future__ import annotations

import datetime as _dt
import json
import struct
import unittest
from pathlib import Path
from unittest import mock

from compass import peers, records
from compass.maps import mumble, own, position
from compass.maps.sender import Sender
from tests.test_the_games_own_position import AFakeMapping, a_ticking_game
from tests.test_the_position_record_grows import a_free_port, a_whole_block
from tests.test_the_two_pcs_merge import NOW, TwoPCs, clock

ROOT = Path(__file__).resolve().parents[1]
MACHINE = "CHINO-DESKTOP"
PID = 4242


def a_game_block(*, tick: int, character: str) -> bytes:
    """Section 5's whole block (camera, fov, team colour, instance), with the game's process id."""
    raw = bytearray(a_whole_block(tick=tick, character=character))
    struct.pack_into("<I", raw, mumble.CONTEXT_AT + mumble.CONTEXT_PROCESS_AT, PID)
    return bytes(raw)


class AGameEvening:
    """A fixture evening on a scratch window: five seconds as Babyrasta, five as
    Chino Alvar, then the game stops ticking and stays stopped."""

    def __init__(self, settings, *, start: _dt.datetime, alive: bool = True) -> None:  # noqa: ANN001
        self.at = start
        self.blocks = [a_game_block(tick=1, character="Babyrasta")]
        self.alive = alive
        self.own = own.OwnRecord(settings, MACHINE, now=lambda: self.at, process_alive=lambda pid: self.alive)
        # The made game ticks between a look's two reads only in a second it moves (block 36, section 2).
        self.running = False
        ticks = a_ticking_game(self.blocks)
        reader = mumble.Reader(open_it=lambda tag: AFakeMapping(self.blocks), now=lambda: self.at,
                               machine=MACHINE, pause=lambda seconds: ticks(seconds) if self.running else None)
        self.mouth = Sender(reader=reader, send_to="127.0.0.1", port=a_free_port(), machine=MACHINE,
                            now=lambda: self.at, on_packet=self.own.packet, on_quiet=self.own.quiet)
        self.sent = 0

    def second(self, *, tick: int | None, character: str = "Babyrasta") -> None:
        self.running = tick is not None
        if tick is not None:
            self.blocks[0] = a_game_block(tick=tick, character=character)
        if self.mouth.once() is not None:
            self.sent += 1
        self.at += _dt.timedelta(seconds=1)

    def play(self) -> None:
        tick = 1
        for _ in range(5):
            tick += 1
            self.second(tick=tick, character="Babyrasta")
        for _ in range(5):
            tick += 1
            self.second(tick=tick, character="Chino Alvar")
        for _ in range(40):                       # the tick freezes: the game is gone
            self.second(tick=None)

    def close(self) -> None:
        self.mouth.stop()


def rows_of(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def sessions_of(state: Path) -> list[dict]:
    return own.read_sessions(state)


#: Every field a row of the track carries (section 5's shape).
POSITION_FIELDS = {"machine", "character", "map_id", "x", "y", "z", "facing", *position.NEW_FIELDS}
SESSION_FIELDS = {"kind", "machine", "at", "character", "map_id"}


class TheScratchWindowWritesBothFiles(TwoPCs):
    def play_on_b(self, *, start_minutes: float = 1, alive: bool = True) -> AGameEvening:
        evening = AGameEvening(self.settings, start=NOW + _dt.timedelta(minutes=start_minutes), alive=alive)
        try:
            with self.as_b(), mock.patch.object(records, "_now", lambda: evening.at):
                evening.play()
        finally:
            evening.close()
        return evening

    def test_one_row_a_second_while_it_ticks_and_every_field_in_every_row(self) -> None:
        evening = self.play_on_b()
        track = rows_of(own.own_day_path(self.b_state, MACHINE, NOW))
        # Ten seconds of ticking, and the block counts as ticking while the
        # frozen tick is under five seconds old (mumble.STOPPED_SECONDS: 14:31:10
        # to 14:31:13): fourteen packets, fourteen rows.
        self.assertEqual(evening.sent, len(track))
        self.assertEqual(14, len(track))
        for row in track:
            self.assertEqual({"position", "arrived_at", "heard_from"}, set(row))
            self.assertEqual("compass", row["heard_from"])
            self.assertTrue(POSITION_FIELDS <= set(row["position"]), POSITION_FIELDS - set(row["position"]))
            # The game's window's size is None where no game window is (block 26, 6).
            for name in POSITION_FIELDS - {"continent", "width", "height"}:
                self.assertIsNotNone(row["position"][name], name)
        self.assertEqual(14 * len(POSITION_FIELDS),
                         sum(len(POSITION_FIELDS & set(row["position"])) for row in track))

    def test_opened_character_and_closed_with_their_times(self) -> None:
        self.play_on_b()
        said = sessions_of(self.b_state)
        self.assertEqual(["opened", "character", "closed"], [row["kind"] for row in said])
        opened, switched, closed = said
        self.assertEqual("2026-09-17T14:31:00+00:00", opened["at"])
        self.assertEqual("Babyrasta", opened["character"])
        self.assertEqual(1206, opened["map_id"])
        self.assertEqual("2026-09-17T14:31:05+00:00", switched["at"])
        self.assertEqual(("Babyrasta", "Chino Alvar"), (switched["from"], switched["to"]))
        # The last tick was at 14:31:09; it counted as ticking until 14:31:13,
        # and thirty seconds after the last packet the session is closed - at
        # the time of that last packet, which is when he was last seen.
        self.assertEqual("2026-09-17T14:31:13+00:00", closed["at"])
        self.assertEqual("it stopped for 30 seconds", closed["because"])
        for row in said:
            self.assertTrue(SESSION_FIELDS <= set(row), SESSION_FIELDS - set(row))
            self.assertEqual(MACHINE, row["machine"])

    def test_a_game_whose_process_is_gone_is_closed_at_once(self) -> None:
        evening = AGameEvening(self.settings, start=NOW + _dt.timedelta(minutes=1), alive=True)
        try:
            with self.as_b(), mock.patch.object(records, "_now", lambda: evening.at):
                for tick in range(2, 5):
                    evening.second(tick=tick)
                evening.alive = False
                for _ in range(7):                  # five seconds still ticking, then quiet
                    evening.second(tick=None)
        finally:
            evening.close()
        said = sessions_of(self.b_state)
        self.assertEqual(["opened", "closed"], [row["kind"] for row in said])
        self.assertEqual("the game's process is gone", said[-1]["because"])

    def test_both_arrive_on_the_scratch_master_with_the_seq_advancing(self) -> None:
        self.play_on_b(start_minutes=1)
        self.refresh_b(minutes=2)
        said = self.merge_on_a(minutes=2)
        merged = peers.read_merged(self.producer)
        row = merged["machines"][MACHINE]
        self.assertEqual(3, row["seq"], "the three game-session lines of the journal")
        self.assertEqual(3, said["machines"][MACHINE]["applied"])
        self.assertEqual(["opened", "character", "closed"], [r["kind"] for r in sessions_of(self.a_state)])
        mine = own.own_day_path(self.b_state, MACHINE, NOW)
        theirs = own.own_day_path(self.a_state, MACHINE, NOW)
        self.assertEqual(mine.read_bytes(), theirs.read_bytes(), "the same track, byte for byte")
        self.assertEqual({mine.name: mine.stat().st_size}, row["track"])
        self.assertEqual({MACHINE: 14}, said["track"])

        # A second evening: the seq moves on, and the track grows by what is new only.
        self.play_on_b(start_minutes=10)
        self.refresh_b(minutes=11)
        said = self.merge_on_a(minutes=11)
        row = peers.read_merged(self.producer)["machines"][MACHINE]
        self.assertEqual(6, row["seq"])
        self.assertEqual(6, len(sessions_of(self.a_state)))
        self.assertEqual({MACHINE: 14}, said["track"])
        self.assertEqual(28, len(rows_of(theirs)))
        self.assertEqual(mine.read_bytes(), theirs.read_bytes())

        # Nothing new: nothing taken twice.
        self.refresh_b(minutes=12)
        said = self.merge_on_a(minutes=12)
        self.assertNotIn("track", said)
        self.assertEqual(28, len(rows_of(theirs)))

    def test_a_line_cut_on_the_nas_is_finished_by_the_next_pass(self) -> None:
        self.play_on_b(start_minutes=1)
        self.refresh_b(minutes=2)
        nas_copy = self.mirror / "peers" / MACHINE / own.TRACK_DIRNAME / f"{NOW:%Y-%m-%d}.jsonl"
        whole = nas_copy.read_bytes()
        nas_copy.write_bytes(whole[:-40])          # a pass cut off part-way through the last line
        self.merge_on_a(minutes=2)
        theirs = own.own_day_path(self.a_state, MACHINE, NOW)
        self.assertEqual(13, len(rows_of(theirs)), "the cut line is not taken")
        self.refresh_b(minutes=3)
        self.assertEqual(whole, nas_copy.read_bytes(), "the next pass finishes it")
        self.merge_on_a(minutes=3)
        self.assertEqual(14, len(rows_of(theirs)))

    def test_an_older_recorder_waits_at_the_first_session_line_and_loses_nothing(self) -> None:
        # The install restarts the recorder first; until it has, a recorder that
        # does not know the kind keeps the lines waiting rather than skipping them.
        from tests.test_the_viewer import Heard

        self.play_on_b(start_minutes=1)
        self.refresh_b(minutes=2)
        older = {name: described for name, described in records.KINDS.items() if name != "game-sessions"}
        heard = Heard()
        with mock.patch.dict(records.KINDS, older, clear=True):
            first = self.merge_on_a(minutes=2, log=heard)
        self.assertEqual((0, 3), (first["applied"], first["waiting"]))
        self.assertFalse(own.sessions_path(self.a_state).exists(), "nothing of it written")
        landed = self.merge_on_a(minutes=3)
        self.assertEqual(3, landed["applied"], "and all three land once the recorder knows the kind")
        self.assertEqual(3, len(sessions_of(self.a_state)))

    def test_the_recorder_never_writes_the_kind(self) -> None:
        for name in ("market.py", "peers.py", "health.py"):
            source = (ROOT / "compass" / name).read_text(encoding="utf-8")
            self.assertNotIn("OwnRecord", source, name)
        self.assertEqual(("positions", "game-sessions.jsonl"), records.KINDS["game-sessions"].parts)
        self.assertTrue(records.KINDS["game-sessions"].jsonl)


class TheReadersPreferTheMachinesOwnRows(unittest.TestCase):
    def test_own_rows_for_their_seconds_and_heard_rows_for_the_rest(self) -> None:
        from tests.compass_support import temp_root

        state = temp_root() / "state"

        def a_row(second: int, heard_from: str) -> dict:
            at = (NOW + _dt.timedelta(seconds=second)).isoformat()
            where = position.Position.from_payload(
                {"machine": MACHINE, "character": "Babyrasta", "map_id": 1206, "x": float(second), "z": 0.0,
                 "at": at}, arrived_at=at, heard_from=heard_from)
            return position.track_row(where)

        heard = position.folder_of(state) / f"{NOW:%Y-%m-%d}.jsonl"
        heard.parent.mkdir(parents=True)
        heard.write_text("".join(json.dumps(a_row(s, position.BLACKBOX)) + "\n" for s in range(6)),
                         encoding="utf-8")
        mine = own.own_day_path(state, MACHINE, NOW)
        mine.parent.mkdir(parents=True)
        mine.write_text("".join(json.dumps(a_row(s, position.COMPASS)) + "\n" for s in (2, 3, 4, 7)),
                        encoding="utf-8")
        track = own.read_track(state, f"{NOW:%Y-%m-%d}")
        self.assertEqual([(0.0, "blackbox"), (1.0, "blackbox"), (2.0, "compass"), (3.0, "compass"),
                          (4.0, "compass"), (5.0, "blackbox"), (7.0, "compass")],
                         [(row["position"]["x"], row["heard_from"]) for row in track])


class TheHealthWordsReadTheRecords(unittest.TestCase):
    def test_running_and_last_seen(self) -> None:
        from gw2api.clock import local_clock
        from tests.compass_support import temp_root

        state = temp_root() / "state"
        path = own.sessions_path(state)
        path.parent.mkdir(parents=True)
        self.assertEqual("", own.game_words(state), "no record, no words: the packets answer as before")
        lines = [{"kind": "opened", "machine": MACHINE, "at": "2026-09-17T14:31:00+00:00",
                  "character": "Babyrasta", "map_id": 1206}]
        path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        self.assertEqual(f"game running on CHINO-DESKTOP since {local_clock('2026-09-17T14:31:00+00:00')}",
                         own.game_words(state))
        lines.append({"kind": "closed", "machine": MACHINE, "at": "2026-09-17T16:02:09+00:00",
                      "character": "Babyrasta", "map_id": 1206})
        path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        self.assertEqual(f"game last seen on CHINO-DESKTOP at {local_clock('2026-09-17T16:02:09+00:00')}",
                         own.game_words(state))

    def test_the_recorders_position_line_adds_them(self) -> None:
        source = (ROOT / "compass" / "market.py").read_text(encoding="utf-8")
        self.assertIn("from .maps.own import game_words", source)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
