"""The suite's own folder, and the ones earlier runs left (block 36, section 6; THE list item 189; the History 1c check's
Finding 6 and the 1d check's Finding 7).

tests/__init__.py makes one compass-run-<random> folder in the Temp folder for the whole run and removed it at exit -
but logging's own shutdown ran AFTER that removal (atexit runs the last registered first, and logging registers its
shutdown at import), so the log files a test's window still held open stayed: about 2 MB a run, 506 folders by
30 September.  Now the exit closes what the run holds open first, then removes the folder, and once more after a short
wait; and a run's start removes every compass-run-* folder an earlier run left - never one a live run is still
writing, never anything else in Temp.
"""

from __future__ import annotations

import atexit
import logging
import os
import tempfile
import time
import unittest
from pathlib import Path

import tests
from tests.compass_support import temp_root


class TheStartClearsEarlierRuns(unittest.TestCase):
    def test_an_old_leftover_goes_and_a_live_run_and_anything_else_stay(self) -> None:
        temp = temp_root()
        old, live, other = temp / "compass-run-old12345", temp / "compass-run-live1234", temp / "someone-elses-folder"
        for folder in (old, live, other):
            (folder / "logs").mkdir(parents=True)
            (folder / "logs" / "window.log").write_text("a line\n", encoding="utf-8")
        (temp / "compass-run-a-file").write_text("not a folder", encoding="utf-8")
        long_ago = time.time() - 2 * 3600
        for folder in (old, other):
            os.utime(folder, (long_ago, long_ago))
        removed = tests.clear_earlier_runs(str(temp))
        self.assertEqual(["compass-run-old12345"], removed)
        self.assertFalse(old.exists())
        self.assertTrue(live.exists(), "written to a moment ago: a run still going")
        self.assertTrue(other.exists(), "nothing but this package's own folders")
        self.assertTrue((temp / "compass-run-a-file").is_file())

    def test_a_live_run_is_one_written_to_in_the_last_half_hour(self) -> None:
        temp = temp_root()
        folder = temp / "compass-run-recent1"
        folder.mkdir()
        now = time.time()
        self.assertEqual([], tests.clear_earlier_runs(str(temp), now=now + tests.LIVE_RUN_SECONDS - 60))
        self.assertEqual(["compass-run-recent1"], tests.clear_earlier_runs(str(temp), now=now + tests.LIVE_RUN_SECONDS + 60))

    def test_this_run_did_it_at_its_start(self) -> None:
        self.assertIsInstance(tests.EARLIER_RUNS_REMOVED, list)
        self.assertTrue(Path(tempfile.gettempdir()).name.startswith(tests.RUN_PREFIX))


class TheEndClosesFirstThenRemoves(unittest.TestCase):
    def a_folder_with_an_open_log(self) -> tuple[Path, logging.Handler]:
        folder = temp_root() / "compass-run-ending1"
        (folder / "logs").mkdir(parents=True)
        handler = logging.FileHandler(folder / "logs" / "window.log", encoding="utf-8")
        handler.emit(logging.makeLogRecord({"msg": "a line the window wrote"}))
        return folder, handler

    def test_what_is_held_open_is_closed_and_the_folder_goes(self) -> None:
        folder, handler = self.a_folder_with_an_open_log()
        self.assertTrue(tests.remove_run_folder(str(folder), shutdown=handler.close, wait=0.1))
        self.assertFalse(folder.exists())

    @unittest.skipUnless(os.name == "nt", "a file held open cannot be removed on Windows only")
    def test_without_closing_first_the_open_log_stays_as_it_did(self) -> None:
        folder, handler = self.a_folder_with_an_open_log()
        self.addCleanup(handler.close)
        self.assertFalse(tests.remove_run_folder(str(folder), shutdown=lambda: None, wait=0.1))
        self.assertTrue((folder / "logs" / "window.log").exists(), "block 35's leftover, made again")

    def test_the_databases_and_files_a_window_keeps_open_are_closed_too(self) -> None:
        import sqlite3

        folder = temp_root() / "compass-run-holding1"
        (folder / "state" / "alerts").mkdir(parents=True)
        (folder / "reference").mkdir()
        database = sqlite3.connect(folder / "reference" / "mysticcrafting-data.db")
        database.execute("CREATE TABLE t (x)")
        database.commit()
        log = open(folder / "state" / "alerts" / "log.jsonl", "a", encoding="utf-8")   # noqa: SIM115 - held, as a window holds it
        log.write("{}\n")
        log.flush()
        elsewhere = open(temp_root() / "not-under-the-folder.txt", "w", encoding="utf-8")  # noqa: SIM115
        self.addCleanup(elsewhere.close)
        other = sqlite3.connect(temp_root() / "not-under-the-folder.db")
        self.addCleanup(other.close)
        self.assertEqual(2, tests.close_what_it_holds(str(folder)))
        self.assertTrue(log.closed)
        self.assertFalse(elsewhere.closed, "only what lies under the run's folder")
        self.assertEqual([(1,)], other.execute("SELECT 1").fetchall(), "a database elsewhere stays open")
        with self.assertRaises(sqlite3.ProgrammingError):
            database.execute("SELECT 1")
        self.assertTrue(tests.remove_run_folder(str(folder), shutdown=lambda: None, wait=0.1))

    def test_it_is_what_the_package_asks_at_exit(self) -> None:
        source = (Path(tests.__file__)).read_text(encoding="utf-8")
        self.assertIn("atexit.register(remove_run_folder, _RUN_FOLDER)", source)
        self.assertNotIn("atexit.register(shutil.rmtree", source)
        self.assertIn("EARLIER_RUNS_REMOVED = clear_earlier_runs(tempfile.gettempdir())", source)
        self.assertLess(source.index("EARLIER_RUNS_REMOVED ="), source.index("_RUN_FOLDER = tempfile.mkdtemp"),
                        "the earlier runs go before this run makes its own folder")
        self.assertTrue(callable(atexit.register))


if __name__ == "__main__":
    unittest.main()
