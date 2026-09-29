"""New creatures onto ArcDPS's list when the game closes (block DR1, section 6).

ArcDPS saves a log only of a fight with a creature on its list (arcdps.ini's
``boss_encounter_ids2=``: base64, 12 bytes an entry - the species as an 8-byte little-endian number
and a fixed 4-byte tail).  When the window on the PC he plays on sees the game gone, and not before,
it adds the species of the day's kills that are not on the list, the way the study tool's ``add``
does: a backup with the time in its name, the newest two kept, the file read back and compared.
Never while the game runs.  The list here is made by hand in that shape, in the test's own folder.
"""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import json
import struct
import unittest
from pathlib import Path
from unittest import mock

from gw2api.settings import KarmaSettings

from compass.karma import arcdps
from compass.maps import own

from tests.compass_support import temp_root


def a_list(ids: list[int]) -> bytes:
    value = base64.b64encode(b"".join(struct.pack("<Q", i) + arcdps.SUFFIX for i in ids))
    return b"[session]\r\nfoo=1\r\nboss_encounter_ids2=" + value + b"\r\nbar=2\r\n"


def a_kill(species: int, name: str, *, killing_blow: bool = True) -> bytes:
    return json.dumps({"t": "2026-09-28T04:00:23.392Z", "kind": "tagged", "character": "Remamis", "species": species,
                       "name": name, "killing_blow": killing_blow}, separators=(",", ":")).encode()


class TheList(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ini = self.root / "addons" / "arcdps" / "arcdps.ini"
        self.ini.parent.mkdir(parents=True)
        self.ini.write_bytes(a_list([3937, 5175]))
        self.clock = [_dt.datetime(2026, 9, 29, 1, 0, 0)]

    def add(self, killed: dict[int, str], *, running: bool = False) -> dict:
        self.clock[0] += _dt.timedelta(seconds=1)
        return arcdps.add_to_the_list(self.ini, killed, running=lambda: running, now=lambda: self.clock[0])

    def test_the_new_ones_added_in_order_and_the_file_read_back(self) -> None:
        said = self.add({5175: "Mark II Golem", 22442: "Son of Svanir", 27033: ""})
        self.assertEqual("added", said["done"])
        self.assertEqual([22442, 27033], said["added"])
        self.assertEqual("2 creatures added to the ArcDPS list: Son of Svanir, species 27033", said["words"])
        raw = self.ini.read_bytes()
        self.assertEqual([3937, 5175, 22442, 27033], arcdps.ini_ids(raw)[1], "the old ones and then the new, in order")
        self.assertTrue(raw.startswith(b"[session]\r\nfoo=1\r\n") and raw.endswith(b"\r\nbar=2\r\n"),
                        "nothing else in the file moves")
        self.assertEqual(1, len(list(self.ini.parent.glob("arcdps.ini.backup-*"))))

    def test_a_second_run_adds_nothing_and_the_backups_stay_two(self) -> None:
        self.add({22442: "Son of Svanir"})
        self.assertEqual(arcdps.HAS_EVERY, self.add({22442: "Son of Svanir"})["words"])
        self.add({27042: ""})
        self.add({1488: "Wolf"})
        backups = sorted(p.name for p in self.ini.parent.glob("arcdps.ini.backup-*"))
        self.assertEqual(2, len(backups), backups)
        self.assertEqual(["arcdps.ini.backup-2026-09-29-010003", "arcdps.ini.backup-2026-09-29-010004"], backups)
        self.assertEqual([3937, 5175, 22442, 27042, 1488], arcdps.ini_ids(self.ini.read_bytes())[1])

    def test_never_while_the_game_runs(self) -> None:
        before = hashlib.sha256(self.ini.read_bytes()).hexdigest()
        said = self.add({22442: "Son of Svanir"}, running=True)
        self.assertEqual(arcdps.WHILE_IT_RUNS, said["words"])
        self.assertEqual(before, hashlib.sha256(self.ini.read_bytes()).hexdigest())
        self.assertEqual([], list(self.ini.parent.glob("arcdps.ini.backup-*")))

    def test_a_list_that_cannot_be_read_is_said_and_left_alone(self) -> None:
        self.ini.write_bytes(b"[session]\r\nfoo=1\r\n")
        said = self.add({22442: "Son of Svanir"})
        self.assertEqual("the ArcDPS list could not be read: it has no boss_encounter_ids2 line", said["words"])
        self.ini.write_bytes(b"boss_encounter_ids2=AAAA\r\n")
        self.assertIn("not in the list's shape", self.add({22442: ""})["words"])

    def test_a_list_outside_the_tests_folder_is_refused(self) -> None:
        with self.assertRaises(PermissionError):
            arcdps.add_to_the_list(arcdps.USUAL_INI, {22442: ""}, running=lambda: False)
        settings = mock.Mock()
        settings.karma = KarmaSettings()
        self.assertIsNone(arcdps.ini_path(settings), "the usual place is never looked at while the tests run")


class AListThisPCMayNotWrite(unittest.TestCase):
    """Block DR2, section 5: the new list is written beside the old and put in its place first; only then
    is the backup made.  A refused write leaves nothing beside the list, makes no backup and throws none
    away, and says so in one line for the life of the window, which tries again only when it starts
    again."""

    def setUp(self) -> None:
        import os
        import stat

        self.root = temp_root()
        self.ini = self.root / "addons" / "arcdps" / "arcdps.ini"
        self.ini.parent.mkdir(parents=True)
        self.ini.write_bytes(a_list([3937, 5175]))
        self.clock = [_dt.datetime(2026, 9, 29, 1, 0, 0)]
        for species in (22442, 27042):                   # two writes: two backups beside the list
            self.add({species: ""})
        self.read_only = lambda: os.chmod(self.ini, stat.S_IREAD)
        self.addCleanup(lambda: os.chmod(self.ini, stat.S_IREAD | stat.S_IWRITE))
        self.addCleanup(arcdps._REFUSED.clear)
        self.addCleanup(arcdps._SAID_UNREAD.clear)

    def add(self, killed: dict[int, str]) -> dict:
        self.clock[0] += _dt.timedelta(seconds=1)
        return arcdps.add_to_the_list(self.ini, killed, running=lambda: False, now=lambda: self.clock[0])

    def folder(self) -> dict[str, tuple[int, int, str]]:
        return {p.name: (p.stat().st_size, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                for p in sorted(self.ini.parent.iterdir())}

    def test_a_refused_write_leaves_nothing_and_throws_no_backup_away(self) -> None:
        before = self.folder()
        self.assertEqual(["arcdps.ini", "arcdps.ini.backup-2026-09-29-010001", "arcdps.ini.backup-2026-09-29-010002"],
                         sorted(before))
        self.read_only()
        said = self.add({1488: "Wolf"})
        self.assertEqual("unwritten", said["done"])
        self.assertTrue(said["words"].startswith("the ArcDPS list could not be written: "), said["words"])
        self.assertIn(arcdps.LANDING, said["words"], "the error as Python gives it names the file it wrote beside")
        self.assertEqual(before, self.folder(), "the same files, the same times, the same bytes: no churn")

    def test_said_once_for_the_life_of_the_window_and_tried_again_when_it_starts_again(self) -> None:
        folder = self.root / "karma"
        folder.mkdir()
        (folder / f"{_dt.datetime.now().date().isoformat()}.jsonl").write_bytes(a_kill(1488, "Wolf") + b"\n")
        settings = mock.Mock()
        settings.karma = KarmaSettings(addon_directory=str(folder), arcdps_ini=str(self.ini), add_new_creatures=True)
        self.read_only()
        log = mock.Mock()
        before = self.folder()
        for _ in range(3):
            arcdps.when_the_game_closed(settings, log=log, running=lambda: False)
            self.assertEqual(before, self.folder())
        self.assertEqual(1, log.warning.call_count, "one line for three closes")
        self.assertTrue(log.warning.call_args[0][1].startswith("the ArcDPS list could not be written: "))
        # The next window start, the list writable again: it is tried, and written.
        import os
        import stat

        os.chmod(self.ini, stat.S_IREAD | stat.S_IWRITE)
        arcdps._REFUSED.clear()
        said = arcdps.when_the_game_closed(settings, log=log, running=lambda: False)
        self.assertEqual([1488], said["added"])
        self.assertEqual(2, len(list(self.ini.parent.glob("arcdps.ini.backup-*"))), "the newest two kept")

    def test_a_backup_the_folder_refuses_after_the_list_was_written_is_said_and_throws_none_away(self) -> None:
        # Something of the next backup's own name that is not a file: the folder refuses the backup.
        (self.ini.parent / "arcdps.ini.backup-2026-09-29-010003").mkdir()
        said = self.add({1488: "Wolf"})
        self.assertEqual("added", said["done"])
        self.assertEqual([3937, 5175, 22442, 27042, 1488], arcdps.ini_ids(self.ini.read_bytes())[1])
        self.assertTrue(said["words"].startswith("1 creature added to the ArcDPS list: Wolf; the backup of the list "
                                                 "before could not be written: "), said["words"])
        self.assertTrue((self.ini.parent / "arcdps.ini.backup-2026-09-29-010001").is_file(), "none thrown away")
        self.assertFalse((self.ini.parent / "arcdps.ini.compass-new").exists())


class WhatHeKilledToday(unittest.TestCase):
    def test_his_killing_blows_of_today_and_yesterday_by_the_dates_in_their_names(self) -> None:
        folder = temp_root() / "karma"
        folder.mkdir()
        (folder / "2026-09-26.jsonl").write_bytes(a_kill(1, "Old") + b"\n")
        (folder / "2026-09-27.jsonl").write_bytes(b"\n".join([a_kill(5175, "Mark II Golem"), a_kill(6713, "Crab",
                                                             killing_blow=False), b"not JSON"]) + b"\n")
        (folder / "2026-09-28.jsonl").write_bytes(b"\n".join([a_kill(27033, "ch27033-5399"), a_kill(0, "Dark Imp"),
                                                             a_kill(22442, "Son of Svanir")]) + b"\n")
        self.assertEqual({5175: "Mark II Golem", 27033: "", 22442: "Son of Svanir"},
                         arcdps.killed_today(folder, _dt.date(2026, 9, 28)))
        # A close on the 29th reads the 29th (no file yet) and the 28th - never the 27th, although the
        # two newest files in the folder are the 27th's and the 28th's (block DR2, section 5).
        self.assertEqual({27033: "", 22442: "Son of Svanir"}, arcdps.killed_today(folder, _dt.date(2026, 9, 29)))
        self.assertEqual({}, arcdps.killed_today(folder, _dt.date(2026, 10, 1)))


class TheSwitchAndTheHook(unittest.TestCase):
    def test_on_where_he_plays_off_on_dedicated_pc_and_as_set(self) -> None:
        settings = mock.Mock()
        settings.karma = KarmaSettings()
        with mock.patch("compass.viewer.is_viewer", return_value=True):
            self.assertTrue(arcdps.switched_on(settings))
        with mock.patch("compass.viewer.is_viewer", return_value=False):
            self.assertFalse(arcdps.switched_on(settings))
        settings.karma = KarmaSettings(add_new_creatures=False)
        with mock.patch("compass.viewer.is_viewer", return_value=True):
            self.assertFalse(arcdps.switched_on(settings))

    def test_when_the_game_closed_it_is_said_in_the_log_and_unread_once(self) -> None:
        root = temp_root()
        (root / "karma").mkdir()
        today = _dt.datetime.now().date()                # a close is today's: its file is named for today
        (root / "karma" / f"{today.isoformat()}.jsonl").write_bytes(a_kill(22442, "Son of Svanir") + b"\n")
        ini = root / "arcdps.ini"
        ini.write_bytes(a_list([5175]))
        settings = mock.Mock()
        settings.karma = KarmaSettings(addon_directory=str(root / "karma"), arcdps_ini=str(ini), add_new_creatures=True)
        log = mock.Mock()
        said = arcdps.when_the_game_closed(settings, log=log, running=lambda: False)
        self.assertEqual([22442], said["added"])
        log.info.assert_called_with("%s", "1 creature added to the ArcDPS list: Son of Svanir")
        ini.write_bytes(b"nothing here")
        for _ in range(3):
            arcdps.when_the_game_closed(settings, log=log, running=lambda: False)
        self.assertEqual(1, log.warning.call_count, "could not be read: said once")

    def test_the_window_s_own_record_tells_when_the_game_closed(self) -> None:
        root = temp_root()
        settings = mock.Mock()
        settings.storage.state_directory = str(root / "state")
        told: list[dict] = []
        at = [_dt.datetime(2026, 9, 29, 1, 0, 0, tzinfo=_dt.timezone.utc)]
        record = own.OwnRecord(settings, "CHINO-DESKTOP", now=lambda: at[0], process_alive=lambda pid: True,
                               on_closed=told.append)
        packet = {"machine": "CHINO-DESKTOP", "character": "Remamis", "map_id": 1343, "x": 1.0, "y": 2.0, "z": 3.0,
                  "at": at[0].isoformat()}
        with mock.patch("compass.records.append_records"):
            record.packet(packet, at=at[0])
            at[0] += _dt.timedelta(seconds=10)
            record.quiet(at[0])
            self.assertEqual([], told, "ten quiet seconds are not the game gone")
            at[0] += _dt.timedelta(seconds=25)
            record.quiet(at[0])
        self.assertEqual(["closed"], [row["kind"] for row in told])
        self.assertEqual("it stopped for 30 seconds", told[0]["because"])


if __name__ == "__main__":
    unittest.main()
