"""A drop's map from the readings around it (block 26, section 5; list item 151).

The Celestial Rascal Coat of the Thief landed at 18:05:24.1 on 26 September in a 2.6 s
hole between two readings of Shipwreck Strand; the playing PC's reading was 2.55 s old
and DEDICATED-PC's packet 1.8 s old, both past their limits, and both PCs wrote "map
not on record".  Now ONE rule places a drop on both PCs (``droprecord.place``): a
reading within READING_SECONDS places it at once; a drop between two readings of the
same map gets that map, whatever the hole; the line waits (held) for the reading after
it, is written whole once, or map-less at HOLD_SECONDS.  The old lines are filled by
the same rule (``droprecord.fill_maps``, the command ``drops-fill-maps``).  And the
playing PC reads the game on the second, in a thread that does nothing else.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import threading
import time
import unittest
from pathlib import Path

from compass import drf, droprecord
from compass.maps.sender import Sender
from tests.compass_support import make_settings, temp_root

UTC = _dt.timezone.utc
T = _dt.datetime(2026, 9, 26, 18, 5, 24, 100000, tzinfo=UTC)


def reading(seconds: float, map_id: int | None = 1595, *, game: bool = True) -> droprecord.Reading:
    return droprecord.Reading(map_id=map_id, x=float(seconds), y=2.0, z=3.0, at=T + _dt.timedelta(seconds=seconds),
                              machine="CHINO-DESKTOP", from_the_game=game)


class TheOneRuleTests(unittest.TestCase):
    def test_a_reading_within_two_seconds_places_the_drop_at_once(self) -> None:
        where = droprecord.place(reading(-1.8, game=False), None, T)
        self.assertEqual((1595, "a position packet 1.8 s old from CHINO-DESKTOP"), (where.map_id, where.said))
        where = droprecord.place(reading(-0.4), None, T)
        self.assertEqual((1595, "the game on this PC"), (where.map_id, where.said))

    def test_a_drop_in_a_hole_waits_for_the_reading_after_it(self) -> None:
        self.assertEqual(droprecord.WAIT, droprecord.place(reading(-2.55), None, T))

    def test_between_two_readings_of_the_same_map_it_gets_that_map_and_the_nearer_reading(self) -> None:
        where = droprecord.place(reading(-2.55), reading(0.003), T)
        self.assertEqual((1595, "the game on this PC, a reading 0.0 s old"), (where.map_id, where.said))
        self.assertEqual(0.003, where.x, "the nearer reading's position")
        where = droprecord.place(reading(-2.6, game=False), reading(20.0, game=False), T)
        self.assertEqual((1595, "a reading 2.6 s old from CHINO-DESKTOP"), (where.map_id, where.said))
        self.assertEqual(-2.6, where.x)
        where = droprecord.place(reading(-40.0), reading(50.0), T)
        self.assertEqual(1595, where.map_id, "whatever the hole, within a minute on either side")

    def test_a_hole_across_a_map_change_or_a_minute_is_not_known(self) -> None:
        self.assertIsNone(droprecord.place(reading(-3.0, 1595), reading(4.0, 15), T))
        self.assertEqual((None, droprecord.A_MAP_CHANGE), droprecord.placed(reading(-3.0, 1595), reading(4.0, 15), T))
        self.assertIsNone(droprecord.place(reading(-61.0), reading(1.0), T))
        self.assertIsNone(droprecord.place(reading(-5.0), reading(61.0), T))
        self.assertIsNone(droprecord.place(None, reading(1.0), T))

    def test_one_rule_one_number(self) -> None:
        self.assertEqual(2.0, droprecord.READING_SECONDS)
        self.assertEqual(60.0, droprecord.HOLD_SECONDS)
        for gone in ("PACKET_SECONDS", "OWN_READING_SECONDS"):
            self.assertFalse(hasattr(droprecord, gone), f"{gone}: a second number for the same rule")


class TheHeldLineTests(unittest.TestCase):
    """A fake feed and a fake reader: the message at t, the next reading at t + 2.6 s."""

    MESSAGE = (b'{"kind":"data","payload":{"character":"None Gro","drop":{"items":{"95399":-1},"curr":{},'
               b'"mf":307,"timestamp":"2026-09-26T18:05:24.050554313Z"}}}')

    def builder(self, track: list[droprecord.Reading], clock: dict) -> droprecord.Builder:
        def newest(character: str, at: _dt.datetime):  # noqa: ANN202
            seen = [r for r in track if r.at <= clock["now"]]
            return seen[-1] if seen else None

        return droprecord.Builder(machine="CHINO-DESKTOP", where=newest,
                                  map_name=lambda map_id: {1595: "Shipwreck Strand"}.get(map_id),
                                  now=lambda: clock["now"])

    def hear(self, builder: droprecord.Builder) -> tuple[dict, list[dict], bool]:
        line = builder.build(drf.parse(self.MESSAGE), drf.Hearing(machine="CHINO-DESKTOP", connection="c",
                                                                  ordinal=1, arrived_at=T))
        written: list[dict] = []
        held = builder.when_whole(line, written.append)
        return line, written, held

    def test_the_reading_after_lands_one_line_with_its_map(self) -> None:
        clock = {"now": T}
        builder = self.builder([reading(-2.4), reading(2.6)], clock)
        line, written, held = self.hear(builder)
        self.assertTrue(held)
        self.assertEqual([], written, "nothing written before the reading after it")
        clock["now"] = T + _dt.timedelta(seconds=2.0)
        builder.look()
        self.assertEqual([], written)
        clock["now"] = T + _dt.timedelta(seconds=2.7)
        builder.look()
        builder.look()
        self.assertEqual(1, len(written), "one line, once")
        self.assertEqual((1595, "Shipwreck Strand", "the game on this PC, a reading 2.4 s old"),
                         (written[0]["map_id"], written[0]["map_name"], written[0]["where_from"]))
        self.assertEqual(set(droprecord.FIELDS), set(written[0]), "every field on the line")
        self.assertEqual((1, 0), (builder.placed_after, builder.written_mapless))

    def test_no_reading_after_it_one_line_at_sixty_seconds_without_a_map(self) -> None:
        clock = {"now": T}
        builder = self.builder([reading(-2.55)], clock)
        line, written, held = self.hear(builder)
        clock["now"] = T + _dt.timedelta(seconds=59.9)
        builder.look()
        self.assertEqual([], written)
        clock["now"] = T + _dt.timedelta(seconds=60.0)
        builder.look()
        self.assertEqual(1, len(written))
        self.assertIsNone(written[0]["map_id"])
        self.assertIsNone(written[0]["where_from"])

    def test_a_stop_writes_every_held_line_without_its_map(self) -> None:
        clock = {"now": T}
        builder = self.builder([reading(-2.55)], clock)
        _, written, _ = self.hear(builder)
        self.assertEqual(1, builder.holding)
        builder.stop()
        self.assertEqual(1, len(written))
        self.assertIsNone(written[0]["map_id"])
        self.assertEqual(0, builder.holding)

    def test_a_line_placed_at_once_is_handed_on_at_once(self) -> None:
        clock = {"now": T}
        builder = self.builder([reading(-0.5)], clock)
        _, written, held = self.hear(builder)
        self.assertFalse(held)
        self.assertEqual(1595, written[0]["map_id"])

    def test_the_held_line_thread_places_it_by_itself(self) -> None:
        """The real thread and the real clock: the reading after lands 0.4 s later."""
        track: list[droprecord.Reading] = []
        start = _dt.datetime.now(tz=UTC)
        track.append(droprecord.Reading(map_id=15, x=1.0, y=1.0, z=1.0, at=start - _dt.timedelta(seconds=3),
                                        from_the_game=True))

        def newest(character: str, at: _dt.datetime):  # noqa: ANN202
            return track[-1]

        builder = droprecord.Builder(machine="CHINO-DESKTOP", where=newest)
        line = builder.build(drf.parse(self.MESSAGE), drf.Hearing(machine="CHINO-DESKTOP", connection="c",
                                                                  ordinal=2, arrived_at=start))
        written: list[dict] = []
        self.assertTrue(builder.when_whole(line, written.append))
        time.sleep(0.4)
        track.append(droprecord.Reading(map_id=15, x=2.0, y=2.0, z=2.0, at=_dt.datetime.now(tz=UTC),
                                        from_the_game=True))
        ends = time.time() + 3
        while not written and time.time() < ends:
            time.sleep(0.05)
        builder.stop()
        self.assertEqual(1, len(written))
        self.assertEqual(15, written[0]["map_id"])


class TheOldLinesTests(unittest.TestCase):
    """``fill_maps`` on a made record and made tracks."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.state = self.root / "state"
        own = self.state / "positions" / "own" / "CHINO-DESKTOP"
        own.mkdir(parents=True)
        rows = []
        for n, (second, map_id) in enumerate(((0, 1595), (1, 1595), (4, 1595), (5, 1595), (10, 1595),
                                              (14, 15), (15, 15))):
            at = (T + _dt.timedelta(seconds=second)).isoformat()
            rows.append({"position": {"machine": "CHINO-DESKTOP", "character": "None Gro", "map_id": map_id,
                                      "x": float(n), "y": 0.0, "z": 0.0, "at": at},
                         "arrived_at": at, "heard_from": "compass"})
        (own / "2026-09-26.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        heard = self.state / "positions"
        (heard / "2026-09-26.jsonl").write_text(
            "\n".join(json.dumps(dict(r, heard_from="compass")) for r in rows[:3]) + "\n", encoding="utf-8")
        lines = [{"what": "the drops Compass heard"}]
        for n, (second, machine, map_id) in enumerate(((7.5, "CHINO-DESKTOP", None), (12.5, "CHINO-DESKTOP", None),
                                                       (0.5, "CHINO-DESKTOP", 1595), (100.0, "CHINO-DESKTOP", None),
                                                       (2.6, "DEDICATED-PC", None))):
            lines.append({"kind": "drop", "key": f"drflive:c:{n}", "character": "None Gro", "machine": machine,
                          "map_id": map_id, "map_name": None, "position": None, "where_from": None,
                          "heard_at": (T + _dt.timedelta(seconds=second)).isoformat(), "id": f"id{n}"})
        self.record = droprecord.record_path(self.state)
        self.record.parent.mkdir(parents=True)
        self.record.write_text("\n".join(json.dumps(r) for r in lines) + "\n", encoding="utf-8")

    def test_the_counts_and_the_filled_lines(self) -> None:
        said = droprecord.fill_maps(self.state, now=T)
        self.assertEqual((5, 4, 2), (said["lines"], said["mapless"], said["filled"]))
        self.assertEqual({droprecord.A_MAP_CHANGE: 1, droprecord.NO_READING_BEFORE: 1}, said["left"])
        rows = {r["key"]: r for r in (json.loads(x) for x in self.record.read_text(encoding="utf-8").splitlines())
                if r.get("kind") == "drop"}
        self.assertEqual((1595, "the game on this PC, a reading 2.5 s old"),
                         (rows["drflive:c:0"]["map_id"], rows["drflive:c:0"]["where_from"]))
        self.assertEqual(3.0, rows["drflive:c:0"]["position"]["x"], "the nearer reading's position")
        self.assertEqual((1595, "a position packet 1.6 s old from CHINO-DESKTOP"),
                         (rows["drflive:c:4"]["map_id"], rows["drflive:c:4"]["where_from"]),
                         "DEDICATED-PC's hearing, by the packets it heard")
        self.assertIsNone(rows["drflive:c:1"]["map_id"], "a map change across the hole")
        self.assertIsNone(rows["drflive:c:3"]["map_id"], "no reading within a minute")
        self.assertEqual("id0", rows["drflive:c:0"]["id"], "the line keeps its id")
        self.assertTrue(Path(said["backup"]).is_file(), "the record as it was, beside it")

    def test_a_dry_run_writes_nothing(self) -> None:
        before = self.record.read_bytes()
        said = droprecord.fill_maps(self.state, write=False, now=T)
        self.assertEqual(2, said["filled"])
        self.assertEqual(before, self.record.read_bytes())
        self.assertFalse(said["written"])

    def test_only_the_two_newest_copies_are_kept(self) -> None:
        for n in range(4):
            self.record.write_text(self.record.read_text(encoding="utf-8").replace('"map_id": 1595', '"map_id": null'),
                                   encoding="utf-8")
            droprecord.fill_maps(self.state, now=T + _dt.timedelta(seconds=n))
        self.assertEqual(2, len(list(self.record.parent.glob("drops.jsonl" + droprecord.BEFORE_FILL + "*"))))


class TheReadingOnTheSecondTests(unittest.TestCase):
    """The playing PC reads the game in a thread that does nothing else (block 26, 5)."""

    class Game:
        def __init__(self) -> None:
            self.tick = 0

        def block(self):  # noqa: ANN201
            from types import SimpleNamespace

            self.tick += 1
            return SimpleNamespace(playing=True, identity={"name": "None Gro"}, name="None Gro", map_id=1595,
                                   metres=(1.0, 2.0, 3.0), facing=(0.0, 1.0), camera_position=None,
                                   camera_front=None, continent=None, map_type=5, shard_id=1, instance=0,
                                   build_id=1, ui={}, mount=0, fov=1.222, team_color_id=0, ui_tick=self.tick,
                                   character="None Gro")

        def ticking(self, block) -> bool:  # noqa: ANN001
            return True

    def test_a_slow_record_never_holds_the_next_reading_up(self) -> None:
        read_at: list[float] = []
        wrote = threading.Event()

        def slow(packet, block) -> None:  # noqa: ANN001
            time.sleep(1.6)                  # a disk, a busy window
            wrote.set()

        mouth = Sender(reader=self.Game(), send_to="127.0.0.1", port=9, machine="CHINO-DESKTOP",
                       every_seconds=0.2, on_packet=slow,
                       on_read=lambda packet: read_at.append(time.monotonic()))
        try:
            mouth.start()
            time.sleep(1.3)
        finally:
            mouth.stop()
        gaps = [b - a for a, b in zip(read_at, read_at[1:])]
        self.assertGreaterEqual(len(read_at), 5, read_at)
        self.assertLess(max(gaps), 0.35, f"one reading every 0.2 s: {gaps}")

    def test_no_packet_goes_to_his_ports_from_a_test_or_a_scratch_window(self) -> None:
        self.assertTrue(os.environ.get("COMPASS_PATHS_ONLY_UNDER"), "the tests' guard is set")
        mouth = Sender(reader=self.Game(), port=41327)
        self.assertEqual(("127.0.0.1", 9), (mouth.send_to, mouth.port))
        mouth = Sender(reader=self.Game(), port=41326)
        self.assertEqual(9, mouth.port)


class TheSettingsNameTheStoreTests(unittest.TestCase):
    def test_the_command_is_there(self) -> None:
        from compass import cli

        parser = cli.build_parser() if hasattr(cli, "build_parser") else None
        if parser is None:
            self.skipTest("no parser builder to ask")
        said = parser.parse_args(["drops-fill-maps", "--dry-run"])
        self.assertTrue(said.dry_run)


if __name__ == "__main__":
    unittest.main()
