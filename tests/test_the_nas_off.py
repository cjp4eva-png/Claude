"""(C12.6) The NAS off.

Audit B, 16 September, with every NAS path pointed at a share that never answers:
each screen waited about 21 seconds, again on every request; the Drops tab said
"nothing to show yet" beside 920 rows it had already read; "Combined" stayed
green; the addon folder check recorded nothing until the next day; the backup row
read a hard-coded share; and after one Drops read a replace of Black Box's
archive was refused with [WinError 32] until the window closed.
"""

from __future__ import annotations

import datetime as _dt
import os
import shutil
import sqlite3
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import health, nas
from compass.blackbox import Archive, Reader

from tests.compass_support import make_settings, outside_the_test_folder, temp_root

SHARE = r"\\192.0.2.1\NAZ"


def hangs(_: str) -> None:
    time.sleep(3)


class TheMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        nas.forget()

    def tearDown(self) -> None:
        nas.forget()

    def test_the_first_look_costs_at_most_its_seconds_and_the_next_ones_nothing(self) -> None:
        path = SHARE + r"\GW2BlackBox-rebuild\archives\DEDICATED-PC\archive.db"
        started = time.monotonic()
        with self.assertRaises(nas.NasNotAnswering):
            nas.look(path, hangs, seconds=0.3)
        first = time.monotonic() - started
        self.assertLess(first, 1.0)
        started = time.monotonic()
        with self.assertRaises(nas.NasNotAnswering) as said:
            nas.look(SHARE + r"\GW2 Compass\mysticcrafting.db", hangs, seconds=0.3)
        self.assertLess(time.monotonic() - started, 0.1, "the same share is not waited for again")
        clock = _dt.datetime.now().strftime("%H:%M")
        self.assertEqual(f"the NAS is not answering since {clock}; not read since this program started",
                         str(said.exception))

    def test_the_last_good_read_is_named_and_a_share_that_answers_again_heals(self) -> None:
        path = SHARE + r"\archive.db"
        self.assertEqual("ok", nas.look(path, lambda _: "ok"))
        with self.assertRaises(nas.NasNotAnswering):
            nas.look(path, hangs, seconds=0.2)
        clock = _dt.datetime.now().strftime("%H:%M")
        self.assertEqual(f"the NAS is not answering since {clock}; last read at {clock}", nas.words(path))
        with mock.patch.object(nas, "REMEMBER_SECONDS", 0.0):
            self.assertEqual("ok", nas.look(path, lambda _: "ok"))
        self.assertEqual("", nas.words(path))

    def test_a_missing_file_on_a_share_that_answers_is_not_a_nas_fault(self) -> None:
        def missing(_: str) -> None:
            raise FileNotFoundError(2, "The system cannot find the file specified")

        with self.assertRaises(FileNotFoundError):
            nas.look(SHARE + r"\nothing.db", missing)
        self.assertEqual("", nas.words(SHARE + r"\nothing.db"))

    def test_a_local_path_is_never_remembered(self) -> None:
        local = temp_root() / "archive.db"
        self.assertFalse(nas.is_remote(local))
        with self.assertRaises(FileNotFoundError):
            nas.look(local)


class TheScreensTests(unittest.TestCase):
    def setUp(self) -> None:
        nas.forget()
        self.root = temp_root()
        self.path = SHARE + r"\GW2BlackBox-rebuild\archives\DEDICATED-PC\archive.db"

    def tearDown(self) -> None:
        nas.forget()

    def down(self) -> None:
        with self.assertRaises(nas.NasNotAnswering):
            nas.look(self.path, hangs, seconds=0.2)

    def test_the_recording_backup_and_combine_rows_say_it(self) -> None:
        self.down()
        with outside_the_test_folder("a share that is deliberately not there: 192.0.2.1 is "
                                     "the reserved documentation address, and nothing answers"):
            settings = make_settings(self.root, archive_path=self.path,
                                     backups_directory=SHARE + r"\GW2BlackBox-rebuild\archives")
        now = _dt.datetime.now(tz=_dt.timezone.utc)
        started = time.monotonic()
        recording = health._recording_row(now, {}, {}, {}, settings).to_dict()
        found, trouble = health.nas_backups(health.backups_folder(settings))
        combine = health._combine_row(now, {"last_run": now.isoformat(), "next_run": now.isoformat()},
                                      nas_down=nas.words(health.backups_folder(settings))).to_dict()
        self.assertLess(time.monotonic() - started, 1.0)
        for said in (recording["saying"], trouble, combine["saying"]):
            self.assertTrue(said.startswith("the NAS is not answering since "), said)
        self.assertEqual(("cannot say", "bad"), (combine["chip"], combine["tone"]))
        self.assertTrue(recording["problem"])

    def test_the_backup_row_reads_the_folder_from_the_settings(self) -> None:
        folder = self.root / "backups"
        (folder / "CHINO-DESKTOP").mkdir(parents=True)
        (folder / "CHINO-DESKTOP" / "archive.db").write_bytes(b"x")
        settings = make_settings(self.root, backups_directory=str(folder))
        found, trouble = health.nas_backups(health.backups_folder(settings))
        self.assertEqual("", trouble)
        self.assertEqual({"CHINO-DESKTOP"}, set(found))
        self.assertFalse(hasattr(health, "NAS_ARCHIVES"), "no share written into the code")

    def test_the_drops_tab_keeps_its_rows_and_says_why_with_the_time(self) -> None:
        from compass.screens import drops as screen

        self.down()
        view = screen.build([], since="2026-09-16", until="2026-09-16", present=False,
                            unreachable=nas.words(self.path))
        self.assertTrue(view["none"].startswith("The NAS is not answering since "), view["none"])
        self.assertNotIn("nothing to show yet", view["none"])
        self.assertIn("Black Box's archive is on the NAS, and the NAS is not answering since", view["empty"])

    def test_where_you_got_it_does_not_claim_never_seen(self) -> None:
        from compass.drops import where_you_got_it

        self.down()
        said = where_you_got_it(Archive(self.path), 19721)
        self.assertTrue(said["none"].startswith("The NAS is not answering since "), said["none"])
        self.assertNotIn("never seen", said["none"])

    def test_the_addon_folder_check_is_due_at_once_and_fails_fast(self) -> None:
        from compass.sources.mysticcrafting import MysticCraftingSource

        with outside_the_test_folder("a share that is deliberately not there: 192.0.2.1 is "
                                     "the reserved documentation address, and nothing answers"):
            settings = make_settings(self.root, local_files_directory=SHARE + r"\GW2 Compass")
        entry = mock.Mock(has_copy=True, status="current", upstream_version="2026-09-01")
        store = mock.Mock(settings=settings)
        with mock.patch.object(nas, "LOOK_SECONDS", 0.2), \
             mock.patch("os.stat", side_effect=lambda *a, **k: time.sleep(3)):
            started = time.monotonic()
            due = MysticCraftingSource().is_due(entry, _dt.datetime.now(tz=_dt.timezone.utc), store)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertTrue(due[0])
        self.assertTrue(due[1].startswith("the NAS is not answering since "), due)


class TheArchiveIsNeverHeldOpenTests(unittest.TestCase):
    def test_after_a_drops_read_the_archive_can_be_replaced(self) -> None:
        """The audit's WinError 32 after one Drops read."""
        root = temp_root()
        archive = root / "archive.db"
        conn = sqlite3.connect(archive)
        conn.executescript(
            "CREATE TABLE events (id INTEGER PRIMARY KEY, dedup_key TEXT, occurred_at TEXT, machine TEXT, "
            "character TEXT, entity_kind TEXT, entity_id INTEGER, quantity INTEGER, map_id INTEGER, "
            "activity TEXT, unit_price_copper INTEGER, price_basis TEXT, source_entity_id INTEGER, "
            "magic_find INTEGER);"
            "CREATE TABLE items (id INTEGER, name TEXT, rarity TEXT, icon_url TEXT, tradable INTEGER);"
            "CREATE TABLE currencies (id INTEGER, name TEXT, icon_url TEXT);"
            "CREATE TABLE maps (id INTEGER, name TEXT);"
            "CREATE TABLE event_class (dedup_key TEXT, class TEXT, reason TEXT);"
            "INSERT INTO events VALUES (1, 'a', '2026-09-16T01:33:00+00:00', 'CHINO-DESKTOP', 'Babyrasta', "
            "'item', 19721, 1, 1206, 'drop', NULL, '', NULL, 312);")
        conn.commit()
        conn.close()
        replacement = root / "archive.new.db"
        shutil.copyfile(archive, replacement)
        reader = Reader(archive)
        reader.look(day="2026-09-15", force=True)
        reader.archive.count("2026-09-15")
        reader.archive.history_for(19721)
        os.replace(replacement, archive)                   # refused with WinError 32 before
        self.assertFalse(replacement.exists())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
