"""The runs before the karma add-on come once, from ArcDPS's saved logs (block DR1, section 3).

``python -m compass karma import-arcdps <folder>`` reads every .zevtc under the folder and writes
its kills into the karma record as lines of kinds of their own - one "saved_log" line per log
(its name, size, character, kills and every creature's name) and one "saved_log_kill" line per kill
- once: a log already in the record is skipped by its name and size.  The logs here are made by
hand in the EVTC shape the reader reads (a zip of one file: the header, the agents, the skills and
64-byte events).
"""

from __future__ import annotations

import datetime as _dt
import io
import json
import struct
import unittest
import zipfile
from pathlib import Path

from compass.karma import arcdps, record, sources
from compass.karma.study import Study

from tests.compass_support import temp_root

START = int(_dt.datetime(2026, 9, 23, 20, 4, 40, tzinfo=_dt.timezone.utc).timestamp())
ME = 1000


def a_log(who: str, creatures: list[tuple[int, int, str]], hits: list[int], deaths: list[tuple[float, int]]) -> bytes:
    """One saved log: the player ``who`` (address 1000) hit ``hits`` and saw ``deaths`` ((seconds after the
    start, address)); ``creatures`` are (address, species, name)."""
    out = io.BytesIO()
    out.write(b"EVTC20260920\0\0\0\0")
    agents = [(ME, 1, 5, who)] + [(addr, species, 0xFFFFFFFF, name) for addr, species, name in creatures]
    out.write(struct.pack("<I", len(agents)))
    for addr, prof, elite, name in agents:
        raw = bytearray(96)
        struct.pack_into("<QII", raw, 0, addr, prof, elite)
        encoded = name.encode("utf-8")[:63]
        raw[28:28 + len(encoded)] = encoded
        out.write(bytes(raw))
    out.write(struct.pack("<I", 0))                       # no skills

    def event(t: int, src: int, dst: int, sc: int, value: int = 0) -> bytes:
        raw = bytearray(64)
        struct.pack_into("<QQQ", raw, 0, t, src, dst)
        struct.pack_into("<i", raw, 24, value)
        raw[56] = sc
        return bytes(raw)

    out.write(event(5000, 0, 0, 9, START))               # the start: the server's time at event time 5000
    out.write(event(5000, ME, 0, 13))                    # the point of view
    for dst in hits:
        out.write(event(6000, ME, dst, 0))
    for seconds, addr in deaths:
        out.write(event(5000 + int(seconds * 1000), addr, 0, 4))
    zipped = io.BytesIO()
    with zipfile.ZipFile(zipped, "w") as z:
        z.writestr("log.evtc", out.getvalue())
    return zipped.getvalue()


class TheImport(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.state = self.root / "state"
        self.logs = self.root / "arcdps.cbtlogs"
        (self.logs / "Mark II Golem (5175)").mkdir(parents=True)
        (self.logs / "Mark II Golem (5175)" / "20260923-160500.zevtc").write_bytes(a_log(
            "Roba Vieja", [(1, 5175, "Mark II Golem"), (2, 5175, "Mark II Golem"), (3, 27033, "ch27033-5399"),
                           (4, 3937, "Mark I Golemite")],
            hits=[1, 2, 3], deaths=[(10, 1), (12, 2), (15, 3), (18, 4)]))
        (self.logs / "Mark II Golem (5175)" / "20260923-161000.zevtc").write_bytes(a_log(
            "Roba Vieja", [(9, 5175, "Mark II Golem")], hits=[9], deaths=[(300, 9)]))
        (self.logs / "Mark II Golem (5175)" / "20260923-162000.zevtc").write_bytes(b"not a zip at all")

    def imported(self) -> dict:
        return arcdps.import_logs(self.state, self.logs, machine="DEDICATED-PC",
                                  now=lambda: _dt.datetime(2026, 9, 29, 5, tzinfo=_dt.timezone.utc))

    def rows(self) -> list[dict]:
        return [row for path in record.day_files(record.master_folder(self.state)) for row in record.read_master(path)]

    def test_every_log_read_its_kills_written_and_a_broken_one_named(self) -> None:
        said = self.imported()
        self.assertEqual((3, 2, 0, 4), (said["found"], said["read"], said["skipped"], said["kills"]))
        self.assertEqual(1, len(said["unreadable"]))
        self.assertIn("20260923-162000.zevtc", said["unreadable"][0])
        logs = [row for row in self.rows() if row["kind"] == record.SAVED_LOG]
        kills = [row for row in self.rows() if row["kind"] == record.SAVED_KILL]
        self.assertEqual(["Mark II Golem (5175)/20260923-160500.zevtc", "Mark II Golem (5175)/20260923-161000.zevtc"],
                         [row["log"] for row in logs])
        self.assertEqual([3, 1], [row["kills"] for row in logs])
        # The Mark I Golemite died in the log but was never hit by him: not his kill, but named.
        self.assertEqual({"5175": "Mark II Golem", "27033": "ch27033-5399", "3937": "Mark I Golemite"}, logs[0]["names"])
        self.assertEqual([5175, 5175, 27033, 5175], [row["species"] for row in kills])
        self.assertEqual(START + 10.0, kills[0]["t"])
        self.assertEqual("Roba Vieja", kills[0]["character"])
        for row in logs:
            self.assertEqual(set(record.SAVED_LOG_FIELDS), set(row))
        for row in kills:
            self.assertEqual(set(record.SAVED_KILL_FIELDS), set(row))
        self.assertEqual(1, record.measure(self.state)["every line whole"])

    def test_a_second_import_skips_every_log_already_in(self) -> None:
        self.imported()
        before = len(self.rows())
        said = self.imported()
        self.assertEqual((0, 2, 0), (said["read"], said["skipped"], said["kills"]))
        self.assertEqual(before, len(self.rows()))
        # A log that grew (ArcDPS saved it again) is read again.
        path = self.logs / "Mark II Golem (5175)" / "20260923-161000.zevtc"
        path.write_bytes(a_log("Roba Vieja", [(9, 5175, "Mark II Golem"), (10, 5175, "Mark II Golem")],
                               hits=[9, 10], deaths=[(300, 9), (301, 10)]))
        self.assertEqual(1, self.imported()["read"])

    def test_the_study_reads_them_before_the_add_on_s_first_day_with_arcdps_s_names_first(self) -> None:
        self.imported()
        karma = sources.Karma(record.master_folder(self.state), machine="DEDICATED-PC")
        karma.refresh()
        self.assertEqual(4, len(karma.log_kills["Roba Vieja"]))
        study = Study(sources.Positions(self.state), karma, sources.Drops([], None), sources.Reference(None))
        kills = study.kills_for("Roba Vieja", 0, START + 3600)
        self.assertEqual([5175, 5175, 27033, 5175], [sid for _t, sid, _n in kills])
        self.assertEqual("Mark II Golem", study.species_name(5175))
        self.assertEqual("Mark I Golemite", study.species_name(3937), "named by a log he killed nothing in")
        self.assertEqual("ch27033-5399", study.species_name(27033), "the placeholder: no name anywhere")
        self.assertEqual(START + 10.0, study.first_kill_count_on_record())

    def test_the_command(self) -> None:
        from compass import cli
        from tests.compass_support import make_settings

        settings = make_settings(self.root)
        config = self.root / "config.json"
        config.write_text(json.dumps({"storage": {"state_directory": settings.storage.state_directory,
                                                  "directory": settings.storage.directory,
                                                  "gap_database": settings.storage.gap_database,
                                                  "nas_directory": settings.storage.nas_directory,
                                                  "published_directory": settings.storage.published_directory,
                                                  "keeper_directory": settings.storage.keeper_directory},
                                      "logging": {"directory": str(self.root / "logs"), "console": False},
                                      "reference": {"directory": settings.reference.directory,
                                                    "tiles_directory": settings.reference.tiles_directory,
                                                    "local_files_directory": settings.reference.local_files_directory,
                                                    "check_contracts": False},
                                      "drops": {"archive_path": settings.drops.archive_path,
                                                "live_archive_path": settings.drops.live_archive_path,
                                                "backups_directory": settings.drops.backups_directory},
                                      "market": {"watchlist_file": settings.market.watchlist_file},
                                      "viewer": {"local_copy_directory": ""}, "features": []}), encoding="utf-8")
        import contextlib
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["--config", str(config), "karma", "import-arcdps", str(self.logs)])
        self.assertEqual(0, code, out.getvalue())
        said = out.getvalue()
        self.assertIn("3 saved logs found: 2 read, 0 already in the karma record, 1 could not be read", said)
        self.assertIn("4 kills written", said)


if __name__ == "__main__":
    unittest.main()
