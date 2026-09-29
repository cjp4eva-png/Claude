"""The PC he plays on reads the full track (block DR2, section 1).

DEDICATED-PC reads its own positions: what its recorder heard (``state/positions/<day>.jsonl``) and
the tracks its merge took from the other PCs (``state/positions/own/<MACHINE>/<day>.jsonl``).  The
window on the PC he plays on read only its own track, so its Diminishing returns tab lost every run
from before that track began.  Now the recorder publishes the master's positions of today and the
last 14 days, the local copy takes them, and the study there reads the copy, and its own live track
only for the readings newer than the copy's last line: a reading is counted once, the copy's line
wins, and away from home (the NAS out of reach) the copy stays as it was while its own track goes on.
The two PCs are block 3's scratch pair; no game runs here.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path

from compass.karma.sources import Positions
from compass.karma.study import study_for
from compass.local_copy import PARTS_BY_NAME
from compass.publish import Publisher
from compass.published_parts import POSITIONS_DAYS, POSITIONS_PUBLISHED, recorder_parts

from tests.test_the_two_pcs_merge import NOW, TwoPCs
from tests.test_the_viewer import Heard

TODAY = NOW.date()                 # 17 September 2026


def row(character: str, at: _dt.datetime, map_id: int, *, machine: str = "CHINO-DESKTOP",
        in_combat: bool = False, heard_from: str = "compass") -> bytes:
    """One line of a positions day file, as the recorder and the window write them."""
    return (json.dumps({"position": {"machine": machine, "character": character, "map_id": map_id,
                                     "at": at.isoformat(), "ui": {"in_combat": in_combat}},
                        "arrived_at": at.isoformat(), "heard_from": heard_from}) + "\n").encode("utf-8")


def t(day: int, hour: int, minute: int, second: int = 0) -> _dt.datetime:
    return _dt.datetime(2026, 9, day, hour, minute, second, tzinfo=_dt.timezone.utc)


class TheMastersPositionsTravel(TwoPCs):
    def setUp(self) -> None:
        super().setUp()
        self.heard = self.a_state / "positions"
        self.merged = self.heard / "own" / "CHINO-DESKTOP"
        self.merged.mkdir(parents=True)
        self.b_own = self.b_state / "positions" / "own" / "CHINO-DESKTOP"
        self.b_own.mkdir(parents=True)

    def write(self, path: Path, *lines: bytes) -> Path:
        with path.open("ab") as out:
            out.write(b"".join(lines))
        return path

    def publish_positions(self, *, today: _dt.date = TODAY) -> dict:
        publisher = Publisher(self.mirror, self.a_state / "market", program="recorder", log=Heard(),
                              machine="DEDICATED-PC")
        parts = {part.name: part for part in recorder_parts(self.producer, today=lambda: today)}
        publisher.publish(parts["position"])
        return publisher.publish(parts["positions"]).to_dict()

    def copy_positions(self) -> Path:
        return self.copy / POSITIONS_PUBLISHED

    def test_the_part_is_the_heard_days_and_the_merged_tracks_of_today_and_the_last_14_days(self) -> None:
        first = TODAY - _dt.timedelta(days=POSITIONS_DAYS - 1)
        self.assertEqual(_dt.date(2026, 9, 3), first, "today and the last 14 days")
        for day in ("2026-09-02", "2026-09-03", "2026-09-17", "2026-09-18"):
            self.write(self.heard / f"{day}.jsonl", row("Roba Vieja", t(17, 1, 0), 1271))
        for day in ("2026-09-02", "2026-09-17"):
            self.write(self.merged / f"{day}.jsonl", row("Roba Vieja", t(17, 1, 0), 1271))
        self.write(self.heard / "game-sessions.jsonl", b'{"kind": "opened"}\n')
        part = {p.name: p for p in recorder_parts(self.producer, today=lambda: TODAY)}["positions"]
        self.assertEqual([f"{POSITIONS_PUBLISHED}/2026-09-03.jsonl", f"{POSITIONS_PUBLISHED}/2026-09-17.jsonl",
                          f"{POSITIONS_PUBLISHED}/own/CHINO-DESKTOP/2026-09-17.jsonl"],
                         [rel for _, rel in part.files()],
                         "never latest.json, the game's sessions, a day too old or a day not come yet")
        # It costs a sweep nothing: it waits while one runs, on a lane of its own, and it is
        # looked at every five minutes - the PC he plays on reads its own track live meanwhile.
        self.assertTrue(part.yields)
        self.assertEqual("positions", part.lane_name)
        self.assertEqual(300.0, part.every)
        self.assertEqual((f"{POSITIONS_PUBLISHED}/",), part.prune)

    def test_published_and_copied_byte_for_byte_and_latest_json_stays_the_position_parts(self) -> None:
        heard = self.write(self.heard / "2026-09-17.jsonl", row("Roba Vieja", t(17, 1, 0), 1271),
                           row("Roba Vieja", t(17, 1, 1), 1271))
        merged = self.write(self.merged / "2026-09-17.jsonl", row("Roba Vieja", t(17, 1, 2), 1271))
        said = self.publish_positions()
        self.assertEqual((2, 2), (said["files"], said["copied"]))
        self.refresh_b(minutes=2)
        self.assertEqual(heard.read_bytes(), (self.copy_positions() / "2026-09-17.jsonl").read_bytes())
        self.assertEqual(merged.read_bytes(),
                         (self.copy_positions() / "own" / "CHINO-DESKTOP" / "2026-09-17.jsonl").read_bytes())
        self.assertFalse(PARTS_BY_NAME["positions"].owns(f"{POSITIONS_PUBLISHED}/latest.json"))
        self.assertTrue(PARTS_BY_NAME["position"].owns(f"{POSITIONS_PUBLISHED}/latest.json"))
        self.assertTrue((self.copy_positions() / "latest.json").is_file(), "the position part keeps it")
        # A day that leaves the fifteen leaves the mirror, and this PC KEEPS it (block 34, section 2: the
        # PC he plays on keeps every positions day it once copied); latest.json stays the position part's.
        self.publish_positions(today=TODAY + _dt.timedelta(days=POSITIONS_DAYS))
        self.refresh_b(minutes=3)
        self.assertFalse((self.mirror / POSITIONS_PUBLISHED / "2026-09-17.jsonl").exists())
        self.assertEqual(heard.read_bytes(), (self.copy_positions() / "2026-09-17.jsonl").read_bytes())
        self.assertEqual(merged.read_bytes(),
                         (self.copy_positions() / "own" / "CHINO-DESKTOP" / "2026-09-17.jsonl").read_bytes())
        self.assertTrue((self.copy_positions() / "latest.json").is_file())
        from compass.local_copy import read_record

        said = read_record(self.settings)["parts"]["positions"]
        self.assertEqual([f"{POSITIONS_PUBLISHED}/2026-09-17.jsonl",
                          f"{POSITIONS_PUBLISHED}/own/CHINO-DESKTOP/2026-09-17.jsonl"], said["kept"],
                         "the part's record names the files it keeps")
        self.assertTrue(PARTS_BY_NAME["positions"].keeps and PARTS_BY_NAME["karma"].keeps)
        self.assertFalse(PARTS_BY_NAME["archive"].keeps, "a snapshot that leaves the mirror still leaves the copy")
        # And the study there still reads the day it keeps.
        positions = Positions(self.b_state, record=self.copy_positions())
        positions.refresh()
        self.assertEqual(3, len(positions.arrays("Roba Vieja")[0]))

    def test_the_copy_wins_and_the_own_track_fills_only_after_its_last_line(self) -> None:
        # DEDICATED-PC's recorder heard 01:00:00 and 01:00:03 (two packets lost between), and its
        # merge has taken the track of this PC as far as 01:00:01.
        self.write(self.heard / "2026-09-17.jsonl", row("Roba Vieja", t(17, 1, 0, 0), 1271, heard_from="blackbox"),
                   row("Roba Vieja", t(17, 1, 0, 3), 1271, heard_from="blackbox"))
        self.write(self.merged / "2026-09-17.jsonl", row("Roba Vieja", t(17, 1, 0, 0), 1271),
                   row("Roba Vieja", t(17, 1, 0, 1), 1271))
        self.publish_positions()
        self.refresh_b(minutes=2)
        # This PC's own track: every second from 01:00:00 to 01:00:06 - 01:00:02 (older than the
        # copy's last line, and not in the copy) and 01:00:06 on another map.
        self.write(self.b_own / "2026-09-17.jsonl",
                   *(row("Roba Vieja", t(17, 1, 0, s), 1288 if s in (2, 6) else 1271) for s in range(7)))
        positions = Positions(self.b_state, record=self.copy_positions())
        positions.refresh()
        times, maps, _ = positions.arrays("Roba Vieja")
        self.assertEqual(t(17, 1, 0, 3).timestamp(), positions.copy_last())
        self.assertEqual([t(17, 1, 0, s).timestamp() for s in (0, 1, 3, 4, 5, 6)], times,
                         "each second once: the copy's three, then this PC's own after the copy's last line")
        self.assertEqual([1271, 1271, 1271, 1271, 1271, 1288], maps,
                         "01:00:02 is older than the copy's last line: the copy's lines win")
        self.assertEqual(("Roba Vieja", t(17, 1, 0, 6).timestamp(), 1288), positions.newest(t(17, 2, 0).timestamp()))
        # The next copy carries the merged 01:00:02 and a newer last line: read again, once each.
        self.write(self.merged / "2026-09-17.jsonl", *(row("Roba Vieja", t(17, 1, 0, s), 1288 if s == 2 else 1271)
                                                       for s in (2, 3, 4)))
        self.publish_positions()
        self.refresh_b(minutes=3)
        positions.refresh()
        times, maps, _ = positions.arrays("Roba Vieja")
        self.assertEqual([t(17, 1, 0, s).timestamp() for s in range(7)], times)
        self.assertEqual([1271, 1271, 1288, 1271, 1271, 1271, 1288], maps)

    def test_away_from_home_the_copy_stays_as_it_was_and_the_own_track_goes_on(self) -> None:
        self.write(self.heard / "2026-09-17.jsonl", *(row("Don Rámón", t(17, 1, m), 1271) for m in range(3)))
        self.publish_positions()
        self.refresh_b(minutes=2)
        positions = Positions(self.b_state, record=self.copy_positions())
        positions.refresh()
        self.assertEqual(3, len(positions.arrays("Don Rámón")[0]))
        # The NAS out of reach: the copy is not refreshed, and stays.
        away = self.mirror.with_name(self.mirror.name + "-out-of-reach")
        self.mirror.rename(away)
        try:
            said = self.refresh_b(minutes=30)
            self.assertFalse(said.get("landed"), said)
            self.write(self.b_own / "2026-09-17.jsonl", *(row("Don Rámón", t(17, 2, m), 1288) for m in range(4)))
            positions.refresh()
            times, maps, _ = positions.arrays("Don Rámón")
            self.assertEqual([t(17, 1, m).timestamp() for m in range(3)] + [t(17, 2, m).timestamp() for m in range(4)],
                             times, "the older runs stay, and the ones made away are whole")
            self.assertEqual([1271] * 3 + [1288] * 4, maps)
        finally:
            away.rename(self.mirror)

    def test_dedicated_pc_reads_its_own_record_and_the_tracks_merged_into_it_as_before(self) -> None:
        self.write(self.heard / "2026-09-17.jsonl", row("Remamis", t(17, 1, 0, 0), 1271, heard_from="blackbox"),
                   row("Remamis", t(17, 1, 0, 1), 1271, heard_from="blackbox"))
        self.write(self.merged / "2026-09-17.jsonl", row("Remamis", t(17, 1, 0, 1), 1288))
        positions = Positions(self.a_state)
        positions.refresh()
        self.assertIsNone(positions.copy_last())
        self.assertEqual(([t(17, 1, 0, 0).timestamp(), t(17, 1, 0, 1).timestamp()], [1271, 1288]),
                         positions.arrays("Remamis")[:2], "the own row where there is one")

    def test_the_study_reads_the_copy_on_the_pc_he_plays_on_and_its_own_state_on_dedicated_pc(self) -> None:
        on_b = study_for(self.settings)
        self.assertEqual(self.copy_positions(), on_b.positions.record.folder)
        self.assertEqual(self.b_state / "positions", on_b.positions.live.folder)
        on_a = study_for(self.producer)
        self.assertIsNone(on_a.positions.record)
        self.assertEqual(self.a_state / "positions", on_a.positions.live.folder)
