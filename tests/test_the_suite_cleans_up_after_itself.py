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
        long_ago = time.time() - 2 * 24 * 3600
        for folder in (old, other):
            os.utime(folder, (long_ago, long_ago))
        removed = tests.clear_earlier_runs(str(temp))
        self.assertEqual(["compass-run-old12345"], removed)
        self.assertFalse(old.exists())
        self.assertTrue(live.exists(), "written to a moment ago: a run still going")
        self.assertTrue(other.exists(), "nothing but this package's own folders")
        self.assertTrue((temp / "compass-run-a-file").is_file())

    def test_a_live_run_is_one_written_to_in_the_last_day(self) -> None:
        self.assertEqual(24 * 3600, tests.LIVE_RUN_SECONDS, "older than a day (block 40, section 1g)")
        temp = temp_root()
        folder = temp / "compass-run-recent1"
        folder.mkdir()
        now = time.time()
        self.assertEqual([], tests.clear_earlier_runs(str(temp), now=now + tests.LIVE_RUN_SECONDS - 60))
        self.assertEqual(["compass-run-recent1"], tests.clear_earlier_runs(str(temp), now=now + tests.LIVE_RUN_SECONDS + 60))

    def test_this_run_did_it_at_its_start(self) -> None:
        self.assertIsInstance(tests.EARLIER_RUNS_REMOVED, list)
        self.assertTrue(Path(tempfile.gettempdir()).name.startswith(tests.RUN_PREFIX))

    def test_the_folders_have_short_names_so_a_long_temp_still_fits(self) -> None:
        """Block 42, section 2(c) (the rotation check's 169): the run's folder "cpr-" and four, a test's "t" and five
        - 15 characters with their two separators where "compass-run-" and "compass-test-" and eight each took 43."""
        run = Path(tempfile.gettempdir()).name
        self.assertRegex(run, r"^cpr-[a-z0-9]{4}$")
        self.assertRegex(temp_root().name, r"^t[a-z0-9]{5}$")
        self.assertEqual(("compass-run-",), tests.EARLIER_RUN_PREFIXES)

    def test_a_folder_of_the_runs_before_and_of_this_naming_both_go(self) -> None:
        temp = temp_root()
        before, now_named = temp / "compass-run-oldname1", temp / "cpr-ab12"
        for folder in (before, now_named):
            folder.mkdir()
            long_ago = time.time() - 2 * 24 * 3600
            os.utime(folder, (long_ago, long_ago))
        self.assertEqual(["compass-run-oldname1", "cpr-ab12"], sorted(tests.clear_earlier_runs(str(temp))))

    def test_a_short_folder_is_never_one_already_there(self) -> None:
        parent = temp_root()
        made = {tests.short_folder(str(parent), "t", 1) for _ in range(30)}
        self.assertEqual(30, len(made), "one letter of 36: tried again until a free one, never taken over")
        self.assertTrue(all(Path(p).is_dir() for p in made))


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

    def a_database_with_a_cursor_left_part_read(self, folder: Path):  # noqa: ANN201
        import sqlite3

        (folder / "reference").mkdir(parents=True)
        database = sqlite3.connect(folder / "reference" / "mysticcrafting-data.db")
        database.execute("CREATE TABLE t (x)")
        database.executemany("INSERT INTO t VALUES (?)", [(n,) for n in range(50)])
        database.commit()
        cursor = database.execute("SELECT x FROM t")
        cursor.fetchone()                                   # a statement left part-way, as a test's loop may leave it
        return database, cursor

    def test_a_cursor_left_part_read_is_closed_before_its_connection(self) -> None:
        folder = temp_root() / "compass-run-cursor01"
        database, cursor = self.a_database_with_a_cursor_left_part_read(folder)
        self.addCleanup(lambda: cursor)                     # still referenced when the run ends
        self.assertEqual(1, tests.close_what_it_holds(str(folder)))
        self.assertTrue(tests.remove_run_folder(str(folder), shutdown=lambda: None, wait=0.1),
                        "a closed connection with a live statement keeps its file; closing the cursor first frees it")

    @unittest.skipUnless(os.name == "nt", "a file held open cannot be removed on Windows only")
    def test_a_connection_a_test_closed_with_a_cursor_still_alive_is_freed_once_collected(self) -> None:
        import gc

        folder = temp_root() / "compass-run-cursor02"
        database, cursor = self.a_database_with_a_cursor_left_part_read(folder)
        database.close()                                    # the test closed it; its cursor lives on, in a cycle
        holder = {"cursor": cursor}
        holder["self"] = holder
        del cursor, holder
        gc.disable()
        self.addCleanup(gc.enable)
        self.assertTrue(tests.remove_run_folder(str(folder), shutdown=lambda: tests.close_what_it_holds(str(folder)),
                                                wait=0.1),
                        "the cursor is garbage in a cycle: collected at the end, the file goes with it")

    @unittest.skipUnless(os.name == "nt", "a file held open cannot be removed on Windows only")
    def test_a_reader_frozen_by_the_plan_check_and_kept_by_its_cache_is_freed(self) -> None:
        """The whole run's exit after a878780 (49 files left): the forge database's readers were kept by their
        methods' caches, each connection closed by its test with a statement still alive, and all of it frozen by
        the plan check a test runs in this process - so the collector neither listed nor collected any of it."""
        import functools
        import gc

        folder = temp_root() / "compass-run-frozen01"
        database, cursor = self.a_database_with_a_cursor_left_part_read(folder)

        class Reader:
            def __init__(self) -> None:
                self.database, self.cursor = database, cursor

            @functools.lru_cache(maxsize=4)
            def recipes(self, item_id: int) -> tuple[int, ...]:
                return (item_id,)

        Reader().recipes(1)                                 # kept by the method's cache, and only there
        database.close()                                    # closed by its test; the cursor's statement lives on
        del database, cursor
        gc.freeze()                                         # tools/plan_check.py, run in this process by a test
        self.addCleanup(gc.unfreeze)
        self.assertTrue(tests.remove_run_folder(str(folder), shutdown=lambda: tests.close_what_it_holds(str(folder)),
                                                wait=0.1),
                        "thawed, the cache emptied and collected: the reader goes, and the file with it")

    def test_the_plan_check_test_thaws_what_the_check_froze(self) -> None:
        said = (Path(__file__).parent / "test_the_hook_shows_both_screens.py").read_text(encoding="utf-8")
        self.assertIn("self.addCleanup(gc.unfreeze)", said)

    def test_a_folder_of_yesterday_goes_and_one_of_another_name_stays(self) -> None:
        temp = temp_root()
        yesterday, other = temp / "compass-run-yesterd1", temp / "not-a-compass-run"
        for folder in (yesterday, other):
            (folder / "state").mkdir(parents=True)
            (folder / "state" / "kept.json").write_text("{}", encoding="utf-8")
            a_day_and_an_hour_ago = time.time() - 25 * 3600
            os.utime(folder, (a_day_and_an_hour_ago, a_day_and_an_hour_ago))
        self.assertEqual(["compass-run-yesterd1"], tests.clear_earlier_runs(str(temp)))
        self.assertFalse(yesterday.exists())
        self.assertTrue((other / "state" / "kept.json").is_file())

    def test_it_is_what_the_package_asks_at_exit(self) -> None:
        source = (Path(tests.__file__)).read_text(encoding="utf-8")
        self.assertIn("atexit.register(remove_run_folder, _RUN_FOLDER)", source)
        self.assertNotIn("atexit.register(shutil.rmtree", source)
        self.assertIn("EARLIER_RUNS_REMOVED = clear_earlier_runs(tempfile.gettempdir())", source)
        self.assertLess(source.index("EARLIER_RUNS_REMOVED ="), source.index("_RUN_FOLDER = short_folder("),
                        "the earlier runs go before this run makes its own folder")
        self.assertTrue(callable(atexit.register))


if __name__ == "__main__":
    unittest.main()
