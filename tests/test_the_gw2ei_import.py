"""History 1, section 2: GW2EI's four price tables into the store, read only, item by item.

A made market.db of GW2EI's shape (its real column names, its (ItemId, RecordedAt)
keys and indexes) is imported whole: every row is a line, every column on it, the
first and last moment the table's own.  A second run finds every item done and writes
nothing; a run stopped part way continues where it stopped.  The import refuses while a
GW2EI program runs or a -wal file lies beside the database, and nothing is ever written
beside it.
"""

from __future__ import annotations

import contextlib
import io
import os
import sqlite3
import unittest
from pathlib import Path

from compass.history import gw2ei
from compass.history.gw2ei import Refused, beside, import_gw2ei, item_ids, open_read_only
from compass.history.store import HistoryStore, moment, sha256_of

from tests.compass_support import temp_root
from tests.history_fixture import ITEMS, KIND_TABLE, gw2ei_rows, make_market_db

KINDS = ("daily", "hourly", "minute", "raw")


def nothing_runs() -> list[str]:
    return []


class Heard(list):
    def __call__(self, text: str) -> None:
        self.append(text)


class TheImport(unittest.TestCase):
    def setUp(self) -> None:
        self.base = temp_root()
        (self.base / "GW2EI").mkdir()
        self.db = make_market_db(self.base / "GW2EI" / "market.db")
        self.root = self.base / "history"

    def run_import(self, **kw) -> tuple[dict, Heard]:
        heard = Heard()
        store = HistoryStore(self.root)
        done = import_gw2ei(self.db, store, say=heard, running=nothing_runs, **kw)
        return done, heard

    def test_every_row_of_every_table_is_a_line_with_every_column(self) -> None:
        done, heard = self.run_import()
        store = HistoryStore(self.root)
        for kind in KINDS:
            self.assertEqual((done[kind].items, done[kind].skipped), (len(ITEMS), 0))
            for item in ITEMS:
                rows = gw2ei_rows(kind, item)
                lines = store.lines(kind, item)
                self.assertEqual(len(lines), len(rows), f"{kind}/{item}")
                by_at = {line["at"]: line for line in lines}
                for row in rows:
                    line = by_at[moment(row["RecordedAt"], day=kind == "daily")]
                    for name, value in row.items():
                        self.assertEqual(line[name], value, f"{kind}/{item} {name}")
                said = store.manifest.source(item, kind, "gw2ei")
                first, last = sorted(r["RecordedAt"] for r in rows)[0], sorted(r["RecordedAt"] for r in rows)[-1]
                self.assertEqual(said["rows"], len(rows))
                self.assertEqual((said["first"], said["last"]),
                                 (moment(first, day=kind == "daily"), moment(last, day=kind == "daily")))
        self.assertIn("GW2EI import, daily: 3 items in PriceHistoryDaily", heard)
        self.assertIn("Beside market.db: the same 1 file before and after, sizes and times unchanged.", heard)

    def test_a_second_run_finds_every_item_done_and_writes_nothing(self) -> None:
        self.run_import()
        files = {p: sha256_of(p) for p in self.root.rglob("*.jsonl.gz")}
        times = {p: p.stat().st_mtime_ns for p in files}
        done, heard = self.run_import()
        for kind in KINDS:
            self.assertEqual((done[kind].items, done[kind].skipped, done[kind].rows), (0, len(ITEMS), 0))
        self.assertEqual({p: sha256_of(p) for p in files}, files)
        self.assertEqual({p: p.stat().st_mtime_ns for p in files}, times)
        self.assertIn("GW2EI import, raw: 3 of 3 items (3 already there), 0 rows read, 0 s so far", heard)

    def test_a_stopped_run_continues_where_it_stopped(self) -> None:
        class Stop(Exception):
            pass

        seen: list[str] = []

        def say(text: str) -> None:
            seen.append(text)
            if text.startswith("GW2EI import, hourly: 2 of 3"):
                raise Stop()

        with self.assertRaises(Stop):
            import_gw2ei(self.db, HistoryStore(self.root), say=say, running=nothing_runs, every=1)
        store = HistoryStore(self.root)
        self.assertTrue(all(store.done("daily", i, "gw2ei") for i in ITEMS))
        self.assertEqual([store.done("hourly", i, "gw2ei") for i in ITEMS], [True, True, False])
        done, _ = self.run_import()
        self.assertEqual((done["daily"].skipped, done["hourly"].skipped, done["hourly"].items), (3, 2, 1))
        self.assertEqual((done["minute"].items, done["raw"].items), (3, 3))

    def test_only_the_kinds_and_items_asked_for(self) -> None:
        done, _ = self.run_import(kinds=["raw", "daily"], items=[ITEMS[1]])
        self.assertEqual(sorted(done), ["daily", "raw"])
        self.assertEqual(sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*.jsonl.gz")),
                         [f"daily/{ITEMS[1]}.jsonl.gz", f"raw/{ITEMS[1]}.jsonl.gz"])

    def test_the_items_are_found_through_the_index(self) -> None:
        connection = open_read_only(self.db)
        try:
            for table in KIND_TABLE.values():
                self.assertEqual(list(item_ids(connection, table)), list(ITEMS))
                plan = " ".join(str(r) for r in connection.execute(
                    f"EXPLAIN QUERY PLAN SELECT * FROM {table} WHERE ItemId=? ORDER BY RecordedAt", (1,)))
                self.assertIn("USING INDEX", plan.upper())
        finally:
            connection.close()

    def test_nothing_is_written_beside_the_database(self) -> None:
        before = beside(self.db)
        self.run_import()
        self.assertEqual(beside(self.db), before)
        self.assertEqual(sorted(before), ["market.db"])

    def test_the_read_takes_no_lock(self) -> None:
        connection = open_read_only(self.db)
        try:
            list(connection.execute("SELECT * FROM PriceHistory"))
            writer = sqlite3.connect(self.db, timeout=0.1)
            writer.execute("BEGIN EXCLUSIVE")                  # would fail while a reader held a lock
            writer.rollback()
            writer.close()
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("CREATE TABLE nothing (x)")
        finally:
            connection.close()


class ADamagedFileIsSetAside(unittest.TestCase):
    """History 1b, section 1 (the check of caffc04, Finding 2): a power cut's file stopped every later run."""

    SHAPES = (("zeros", lambda b: b"\0" * len(b)), ("half", lambda b: b[: len(b) // 2]), ("empty", lambda b: b""))

    def killed_mid_hourly(self, base: Path) -> tuple[Path, Path, Path]:
        """A run killed while it wrote the hourly table: daily saved, two hourly items only in the journal."""
        (base / "GW2EI").mkdir()
        db = make_market_db(base / "GW2EI" / "market.db")
        root, nas = base / "history", base / "nas"

        class Killed(Exception):
            pass

        def say(text: str) -> None:
            if text.startswith("GW2EI import, hourly: 2 of 3"):
                raise Killed()                         # no finally runs: nothing saves the manifest

        store = HistoryStore(root, nas=nas, writer="the GW2EI import")
        with self.assertRaises(Killed):
            import_gw2ei(db, store, say=say, running=nothing_runs, every=1)
        self.assertTrue((root / "manifest.journal.jsonl").is_file())
        # A killed process leaves its mark naming a process that has ended.
        import json
        import subprocess
        import sys

        ended = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
        (root / "writing.lock").write_text(json.dumps({"tool": "the GW2EI import", "pid": int(ended.stdout),
                                                       "since": "2026-09-29T20:00:00Z"}), encoding="utf-8")
        return db, root, nas

    def test_each_shape_is_set_aside_and_the_next_run_completes(self) -> None:
        from unittest import mock

        from compass.cli import main

        for shape, damage in self.SHAPES:
            with self.subTest(shape=shape):
                base = temp_root()
                db, root, nas = self.killed_mid_hourly(base)
                target = root / "hourly" / f"{ITEMS[1]}.jsonl.gz"
                nas_before = sha256_of(nas / "hourly" / f"{ITEMS[1]}.jsonl.gz")
                spoiled = damage(target.read_bytes())
                target.write_bytes(spoiled)
                out = io.StringIO()
                with mock.patch("compass.history.gw2ei.running_programs", nothing_runs), \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    code = main(["history", "import-gw2ei", "--db", str(db), "--into", str(root), "--nas", str(nas)])
                said = out.getvalue()
                self.assertEqual(code, 0, said)
                aside = list((root / "hourly").glob(f"{ITEMS[1]}.jsonl.gz.damaged-*"))
                self.assertEqual(len(aside), 1)
                self.assertEqual(aside[0].read_bytes(), spoiled, "its bytes intact")
                sentence = (f"The history file hourly/{ITEMS[1]} did not hold what the manifest's journal says (a "
                            f"power cut or a stopped run): it was set aside as hourly/{aside[0].name} and the item is "
                            f"read again.")
                self.assertIn(sentence, said)
                self.assertIn(sentence, (root / "logs" / "import-gw2ei.log").read_text(encoding="utf-8"))
                self.assertIn("GW2EI import, hourly: 3 of 3 items (1 already there)", said)
                store = HistoryStore(root)
                rows = gw2ei_rows("hourly", ITEMS[1])
                self.assertEqual(len(store.lines("hourly", ITEMS[1])), len(rows), "the item read again")
                self.assertTrue(store.done("hourly", ITEMS[1], "gw2ei", rows=len(rows)))
                self.assertEqual(sha256_of(nas / "hourly" / f"{ITEMS[1]}.jsonl.gz"), nas_before,
                                 "the NAS copy left as it was; the fresh file is the same bytes")
                self.assertFalse((root / "writing.lock").exists())

    def test_a_damaged_file_the_journal_does_not_name_stops_with_its_name(self) -> None:
        """Past the journal's net - a file saved in the manifest long ago - the tool stops with a sentence."""
        from unittest import mock

        from compass.cli import main
        from tests.datawars2_standin import StandIn

        base = temp_root()
        (base / "GW2EI").mkdir()
        db = make_market_db(base / "GW2EI" / "market.db")
        root = base / "history"
        import_gw2ei(db, HistoryStore(root), kinds=["daily"], say=Heard(), running=nothing_runs)
        target = root / "daily" / f"{ITEMS[0]}.jsonl.gz"
        target.write_bytes(b"\0" * 64)
        out = io.StringIO()
        with StandIn() as site, mock.patch.dict(os.environ, {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(["history", "pull-datawars2", "--into", str(root), "--items", str(ITEMS[0]),
                         "--site", site.url])
        sentence = f"The history file {target} cannot be read (not a gzip file); set it aside and run the line again."
        self.assertEqual(code, 1)
        self.assertIn(f"[fail] {sentence}", out.getvalue())
        self.assertNotIn("Something unexpected", out.getvalue())
        self.assertIn(sentence, (root / "logs" / "pull-datawars2.log").read_text(encoding="utf-8"))
        self.assertFalse((root / "writing.lock").exists())


class TheRefusals(unittest.TestCase):
    def setUp(self) -> None:
        self.base = temp_root()
        (self.base / "GW2EI").mkdir()
        self.db = make_market_db(self.base / "GW2EI" / "market.db")
        self.store = HistoryStore(self.base / "history")

    def test_it_refuses_while_gw2ei_runs(self) -> None:
        with self.assertRaises(Refused) as said:
            import_gw2ei(self.db, self.store, say=Heard(), running=lambda: ["GW2EI.App.exe"])
        self.assertEqual(str(said.exception), "GW2EI is running (GW2EI.App.exe): close it first. The import reads "
                                              "market.db as a file nothing changes, and a running GW2EI changes it.")
        self.assertFalse((self.base / "history" / "daily").exists())

    def test_it_refuses_with_a_wal_file_beside_the_database(self) -> None:
        (self.base / "GW2EI" / "market.db-wal").write_bytes(b"")
        with self.assertRaises(Refused) as said:
            import_gw2ei(self.db, self.store, say=Heard(), running=nothing_runs)
        self.assertIn("market.db-wal lies beside the database", str(said.exception))

    def test_the_restoring_files_gw2ei_keeps_are_not_a_wal(self) -> None:
        """His folder holds market.db.restoring-wal and -shm since 31 July: GW2EI's own restore marks."""
        (self.base / "GW2EI" / "market.db.restoring-wal").write_bytes(b"")
        (self.base / "GW2EI" / "market.db.restoring-shm").write_bytes(b"\0" * 32768)
        self.assertEqual(gw2ei.refusal(self.db, running=nothing_runs), "")

    def test_it_refuses_a_database_that_is_not_there(self) -> None:
        with self.assertRaises(Refused) as said:
            import_gw2ei(self.base / "nowhere.db", self.store, say=Heard(), running=nothing_runs)
        self.assertIn("there is no database at", str(said.exception))

    def test_the_programs_are_listed_by_name(self) -> None:
        self.assertIsInstance(gw2ei.running_programs(), list)


class TheCommand(unittest.TestCase):
    def test_the_command_prints_and_logs_its_lines(self) -> None:
        from unittest import mock

        from compass.cli import main

        base = temp_root()
        (base / "GW2EI").mkdir()
        db = make_market_db(base / "GW2EI" / "market.db")
        root, nas = base / "history", base / "nas"
        out = io.StringIO()
        with mock.patch("compass.history.gw2ei.running_programs", nothing_runs), contextlib.redirect_stdout(out):
            code = main(["history", "import-gw2ei", "--db", str(db), "--into", str(root), "--nas", str(nas),
                         "--kinds", "daily,minute"])
        said = out.getvalue()
        self.assertEqual(code, 0, said)
        self.assertIn("GW2EI import, minute: done in", said)
        self.assertIn(f"The NAS copy at {nas}: it holds every file of the store", said)
        log = (root / "logs" / "import-gw2ei.log").read_text(encoding="utf-8")
        self.assertIn("GW2EI import, daily: 3 of 3 items (0 already there), 15 rows read", log)
        self.assertEqual(len(list(nas.rglob("*.jsonl.gz"))), 6)

    def test_an_unknown_kind_is_refused(self) -> None:
        from compass.cli import main

        base = temp_root()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["history", "import-gw2ei", "--db", str(base / "x.db"), "--into", str(base / "h"),
                         "--kinds", "weekly"])
        self.assertEqual(code, 2)
        self.assertIn("not a kind of the history store: weekly", out.getvalue())

    def test_the_into_folder_outside_the_tests_is_refused(self) -> None:
        from compass.cli import main
        from compass.history.store import OutsideTheTestFolder

        self.assertTrue(os.environ.get("COMPASS_PATHS_ONLY_UNDER"))
        base = temp_root()
        with self.assertRaises(OutsideTheTestFolder):
            from compass.history.store import HistoryStore as Store

            Store(Path("C:/Users/Alvar/GW2Compass/state/market/history"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(["history", "import-gw2ei", "--db", str(base / "x.db"),
                         "--into", "C:/Users/Alvar/GW2Compass/state/market/history"])
        self.assertNotEqual(code, 0)
        self.assertIn("is refused while the tests run", out.getvalue())
        self.assertFalse(Path("C:/Users/Alvar/GW2Compass/state/market/history").exists())


if __name__ == "__main__":
    unittest.main()
