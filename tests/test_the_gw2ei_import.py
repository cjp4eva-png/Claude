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
import json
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


class CommandLine:
    """The history commands run the way he runs them, their screen caught."""

    def run_cli(self, *line: str) -> tuple[int, str]:
        from unittest import mock

        from compass.cli import main

        out = io.StringIO()
        with mock.patch("compass.history.gw2ei.running_programs", nothing_runs), \
                mock.patch.dict(os.environ, {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(list(line))
        return code, out.getvalue()

    def status(self, root: Path) -> list[str]:
        code, said = self.run_cli("history", "status", "--into", str(root))
        self.assertEqual(code, 0, said)       # type: ignore[attr-defined]
        return said.splitlines()


class AnyUnreadableFileIsSetAside(CommandLine, unittest.TestCase):
    """History 1c, section 1 (the check of 17706db, Finding 1): a file saved long ago that turns unreadable
    stopped the writer with "set it aside and run the line again" - and doing that by hand lost the other
    tool's lines for good, since the manifest still called them read."""

    SHAPES = (("not a gzip file", lambda b: b"\0" * len(b)), ("it ends too soon", lambda b: b[: len(b) // 2]),
              ("its packed bytes are damaged", lambda b: b[:10] + b"\xff" * (len(b) - 10)))

    def test_the_pull_goes_past_it_and_the_import_line_puts_the_lines_back(self) -> None:
        from tests.datawars2_standin import StandIn

        for why, damage in self.SHAPES:
            with self.subTest(why=why):
                base = temp_root()
                (base / "GW2EI").mkdir()
                db = make_market_db(base / "GW2EI" / "market.db")
                root = base / "history"
                import_gw2ei(db, HistoryStore(root), kinds=["daily"], say=Heard(), running=nothing_runs)
                self.assertFalse((root / "manifest.journal.jsonl").exists(), "saved: the journal names nothing")
                target = root / "daily" / f"{ITEMS[0]}.jsonl.gz"
                spoiled = damage(target.read_bytes())
                target.write_bytes(spoiled)
                with StandIn() as site:
                    code, said = self.run_cli("history", "pull-datawars2", "--into", str(root), "--items",
                                              f"{ITEMS[0]},{ITEMS[1]}", "--site", site.url)
                self.assertEqual(code, 0, said)
                self.assertIn("DataWars2 pull: done - 2 items pulled", said, "the run goes on past it")
                aside = list((root / "daily").glob(f"{ITEMS[0]}.jsonl.gz.damaged-*"))
                self.assertEqual(len(aside), 1)
                self.assertEqual(aside[0].read_bytes(), spoiled, "every byte kept")
                sentence = (f"The history file daily/{ITEMS[0]} could not be read ({why}): it was set aside as "
                            f"daily/{aside[0].name} and the item is read again. It held GW2EI's lines: run the GW2EI "
                            f"import line again to put them back (it skips every item already whole, so the rerun "
                            f"is quick).")
                self.assertIn(sentence, said)
                self.assertIn(sentence, (root / "logs" / "pull-datawars2.log").read_text(encoding="utf-8"))
                self.assertNotIn("set it aside and run", said)
                page = self.status(root)
                self.assertIn(f"  1 file set aside or unreadable: daily/{ITEMS[0]} (GW2EI's lines): run the GW2EI "
                              f"import line again to put them back.", page)
                code, said = self.run_cli("history", "import-gw2ei", "--db", str(db), "--into", str(root),
                                          "--kinds", "daily")
                self.assertEqual(code, 0, said)
                self.assertIn("GW2EI import, daily: done in 0 s - 1 item written, 2 already there, 5 rows", said)
                rows = gw2ei_rows("daily", ITEMS[0])
                store = HistoryStore(root)
                self.assertEqual(len([l for l in store.lines("daily", ITEMS[0]) if l["source"] == "gw2ei"]),
                                 len(rows), "GW2EI's lines are back")
                self.assertTrue(store.done("daily", ITEMS[0], "gw2ei", rows=len(rows)))
                page = self.status(root)
                self.assertFalse([l for l in page if "set aside or unreadable" in l], "whole again: no longer named")
                self.assertIn("  daily   GW2EI             3             15   2026-07-28  2026-09-23", page)

    def test_a_two_source_file_damaged_during_the_pull(self) -> None:
        """The pull puts DataWars2's lines back; status names the GW2EI line until it is run (the check, Finding 2)."""
        from tests.datawars2_standin import StandIn

        base = temp_root()
        (base / "GW2EI").mkdir()
        db = make_market_db(base / "GW2EI" / "market.db", items=(19721,))
        root, nas = base / "history", base / "nas"
        code, said = self.run_cli("history", "import-gw2ei", "--db", str(db), "--into", str(root), "--nas", str(nas),
                                  "--kinds", "daily")
        self.assertEqual(code, 0, said)
        with StandIn() as site:
            code, said = self.run_cli("history", "pull-datawars2", "--into", str(root), "--nas", str(nas),
                                      "--items", "19721", "--site", site.url)
        self.assertEqual(code, 0, said)
        target = root / "daily" / "19721.jsonl.gz"
        store = HistoryStore(root)
        entry = store.manifest.entry(19721, "daily")
        self.assertEqual(sorted(entry["sources"]), ["datawars2", "gw2ei"])
        # the pull's run as a power cut leaves it: its last write in the journal, the file's bytes never on the disk
        with open(root / "manifest.journal.jsonl", "a", encoding="utf-8") as journal:
            journal.write(json.dumps({"item": "19721", "kind": "daily", "entry": entry}) + "\n")
        target.write_bytes(b"\0" * 64)
        page = self.status(root)
        self.assertIn("  1 file set aside or unreadable: daily/19721 (DataWars2's and GW2EI's lines): run the "
                      "DataWars2 pull line and the GW2EI import line again to put them back.", page)
        with StandIn() as site:
            code, said = self.run_cli("history", "pull-datawars2", "--into", str(root), "--nas", str(nas),
                                      "--items", "19721", "--site", site.url)
        self.assertEqual(code, 0, said)
        aside = list((root / "daily").glob("19721.jsonl.gz.damaged-*"))
        self.assertIn(f"The history file daily/19721 did not hold what the manifest's journal says (a power cut or a "
                      f"stopped run): it was set aside as daily/{aside[0].name} and the item is read again. It held "
                      f"DataWars2's lines: the DataWars2 pull reads them again. It held GW2EI's lines too: run the "
                      f"GW2EI import line again to put them back (it skips every item already whole, so the rerun is "
                      f"quick).", said)
        store = HistoryStore(root)
        self.assertEqual(sorted(store.manifest.entry(19721, "daily")["sources"]), ["datawars2"])
        page = self.status(root)
        self.assertIn("  1 file set aside or unreadable: daily/19721 (GW2EI's lines): run the GW2EI import line "
                      "again to put them back.", page)
        code, said = self.run_cli("history", "import-gw2ei", "--db", str(db), "--into", str(root), "--nas", str(nas),
                                  "--kinds", "daily")
        self.assertEqual(code, 0, said)
        page = self.status(root)
        self.assertFalse([l for l in page if "set aside or unreadable" in l])
        self.assertEqual(sha256_of(target), sha256_of(nas / "daily" / "19721.jsonl.gz"),
                         "whole again: the same bytes as the NAS copy, left as it was")

    def test_a_reader_never_stops_and_names_what_it_cannot_read(self) -> None:
        from compass.history import read

        base = temp_root()
        (base / "GW2EI").mkdir()
        db = make_market_db(base / "GW2EI" / "market.db")
        root = base / "history"
        import_gw2ei(db, HistoryStore(root), kinds=["daily", "raw"], say=Heard(), running=nothing_runs)
        target = root / "raw" / f"{ITEMS[2]}.jsonl.gz"
        target.write_bytes(b"\0" * 80)
        said: list[str] = []
        self.assertEqual(read(root, ITEMS[2], "raw", said=said), [])
        self.assertEqual(said, [f"The history file raw/{ITEMS[2]} cannot be read (not a gzip file): none of its "
                                f"lines can be read. No run sets it aside by itself yet: that comes with the read-back "
                                f"check of a later block."])
        self.assertEqual(len(read(root, ITEMS[1], "raw")), len(gw2ei_rows("raw", ITEMS[1])), "the rest answered")

    def test_status_names_a_file_the_journal_says_is_not_what_it_wrote(self) -> None:
        """Right after a power cut, before any tool has run again (the check's Finding 4)."""
        base = temp_root()
        (base / "GW2EI").mkdir()
        db = make_market_db(base / "GW2EI" / "market.db", items=(ITEMS[0],))
        root = base / "history"
        store = HistoryStore(root, writer="the GW2EI import")
        import_gw2ei(db, store, kinds=["daily"], say=Heard(), running=nothing_runs)
        # as a power cut would leave it: the last write in the journal, its bytes never on the disk
        entry = store.manifest.entry(ITEMS[0], "daily")
        with open(root / "manifest.journal.jsonl", "a", encoding="utf-8") as journal:
            journal.write(json.dumps({"item": str(ITEMS[0]), "kind": "daily", "entry": entry}) + "\n")
        store.unlock()
        (root / "daily" / f"{ITEMS[0]}.jsonl.gz").write_bytes(b"\0" * 64)
        page = self.status(root)
        self.assertEqual(page[1:3], ["  It holds no item it can read yet.",
                                     f"  1 file set aside or unreadable: daily/{ITEMS[0]} (GW2EI's lines): run the "
                                     f"GW2EI import line again to put them back."])
        self.assertTrue((root / "daily" / f"{ITEMS[0]}.jsonl.gz").exists(), "a look moves nothing")

    def test_a_set_aside_outlives_a_run_that_dies_before_the_save(self) -> None:
        base = temp_root()
        (base / "GW2EI").mkdir()
        db = make_market_db(base / "GW2EI" / "market.db")
        root = base / "history"
        import_gw2ei(db, HistoryStore(root), kinds=["daily"], say=Heard(), running=nothing_runs)
        (root / "daily" / f"{ITEMS[0]}.jsonl.gz").write_bytes(b"\0" * 64)
        writer = HistoryStore(root, writer="the DataWars2 pull", say=Heard())
        writer.write("daily", ITEMS[0], "datawars2", [], rows=0)
        # the run dies here: no save of the manifest, the mark left behind
        writer._locked = None
        reopened = HistoryStore(root)
        self.assertFalse(reopened.done("daily", ITEMS[0], "gw2ei"), "the forgetting reached the journal")
        self.assertEqual([r["item"] for r in reopened.not_whole()], [str(ITEMS[0])])


class AStopInsideASetAside(CommandLine, unittest.TestCase):
    """History 1d, section 2 (the check of 36f4a6e, Finding 3): a run stopped between a set-aside's record and its
    rename left the damaged file under its name with the item already forgotten; the next pull set it aside again
    with no word of whose lines and a record holding no source, and status - reading only the newest record - named
    nothing while GW2EI's lines were gone."""

    def stopped_between_the_record_and_the_rename(self) -> tuple[Path, Path]:
        """GW2EI's daily rows imported and saved; daily/<first item> zeroed; a pull's write of it stopped by a hook
        right after the forgetting and the record reached the journal, before the rename (nothing saved)."""
        from unittest import mock

        import gw2api.storage as storage

        base = temp_root()
        (base / "GW2EI").mkdir()
        db = make_market_db(base / "GW2EI" / "market.db")
        root = base / "history"
        import_gw2ei(db, HistoryStore(root), kinds=["daily"], say=Heard(), running=nothing_runs)
        target = root / "daily" / f"{ITEMS[0]}.jsonl.gz"
        target.write_bytes(b"\0" * target.stat().st_size)

        class Killed(BaseException):
            pass

        real = storage.replace_patiently

        def killed_at_the_rename(source, aside, *args, **kwargs):
            if ".damaged-" in str(aside):
                raise Killed()
            return real(source, aside, *args, **kwargs)

        writer = HistoryStore(root, writer="the DataWars2 pull", say=Heard())
        with mock.patch.object(storage, "replace_patiently", killed_at_the_rename), self.assertRaises(Killed):
            writer.write("daily", ITEMS[0], "datawars2", [], rows=0, extra={"asked": 1})
        writer.unlock()                                  # the mark of a run that has ended: the next one takes it
        journal = (root / "manifest.journal.jsonl").read_text(encoding="utf-8")
        self.assertIn('{"forget":{"item":"%s","kind":"daily"}}' % ITEMS[0], journal)
        self.assertIn('"set_aside":{"kind":"daily","item":"%s","sources":["gw2ei"]' % ITEMS[0], journal)
        self.assertTrue(target.is_file(), "the damaged file still under its own name")
        return db, root

    def records(self, root: Path) -> list[list[str]]:
        return [r["sources"] for r in HistoryStore(root).manifest.set_aside_files() if r["item"] == str(ITEMS[0])]

    def test_the_next_pull_names_whose_lines_and_status_names_them_until_the_import_line(self) -> None:
        from tests.datawars2_standin import StandIn

        db, root = self.stopped_between_the_record_and_the_rename()
        with StandIn() as site:
            code, said = self.run_cli("history", "pull-datawars2", "--into", str(root), "--items", str(ITEMS[0]),
                                      "--site", site.url)
        self.assertEqual(code, 0, said)
        aside = list((root / "daily").glob(f"{ITEMS[0]}.jsonl.gz.damaged-*"))
        self.assertEqual(len(aside), 1)
        self.assertIn(f"The history file daily/{ITEMS[0]} could not be read (not a gzip file): it was set aside as "
                      f"daily/{aside[0].name} and the item is read again. It held GW2EI's lines: run the GW2EI import "
                      f"line again to put them back (it skips every item already whole, so the rerun is quick).", said)
        self.assertEqual(self.records(root), [["gw2ei"], ["gw2ei"]], "the new record says whose lines")
        named = (f"  1 file set aside or unreadable: daily/{ITEMS[0]} (GW2EI's lines): run the GW2EI import line again "
                 f"to put them back.")
        self.assertIn(named, self.status(root))
        self.assertEqual([(r["item"], r["missing"]) for r in HistoryStore(root).not_whole()],
                         [(str(ITEMS[0]), ["gw2ei"])], "a look names it too")
        code, said = self.run_cli("history", "import-gw2ei", "--db", str(db), "--into", str(root), "--kinds", "daily")
        self.assertEqual(code, 0, said)
        self.assertIn("GW2EI import, daily: done in 0 s - 1 item written, 2 already there, 5 rows", said)
        page = self.status(root)
        self.assertFalse([l for l in page if "set aside or unreadable" in l], "whole: no longer named")
        self.assertIn("  daily   GW2EI             3             15   2026-07-28  2026-09-23", page)
        self.assertEqual(self.records(root), [["gw2ei"], ["gw2ei"]], "both records kept, as history")

    def test_the_next_import_reads_them_back_and_says_whose_they_were(self) -> None:
        db, root = self.stopped_between_the_record_and_the_rename()
        code, said = self.run_cli("history", "import-gw2ei", "--db", str(db), "--into", str(root), "--kinds", "daily")
        self.assertEqual(code, 0, said)
        self.assertIn("and the item is read again. It held GW2EI's lines: the GW2EI import reads them again.", said)
        self.assertIn("GW2EI import, daily: done in 0 s - 1 item written, 2 already there, 5 rows", said)
        self.assertEqual(HistoryStore(root).not_whole(), [])

    def test_a_newer_record_holding_no_source_hides_no_older_one(self) -> None:
        """A store 36f4a6e left this way (the check's f1-k1-followup.txt): the records [gw2ei] then []."""
        root = temp_root() / "history"
        store = HistoryStore(root)
        for item in ITEMS[:2]:
            rows = gw2ei_rows("daily", item)
            store.write("daily", item, "gw2ei", [gw2ei.line_from_row("daily", r) for r in rows], rows=len(rows))
        store.manifest.forget(ITEMS[0], "daily", lasting=True)
        for sources in (["gw2ei"], []):
            store.manifest.note_set_aside({"kind": "daily", "item": str(ITEMS[0]), "sources": sources,
                                           "at": "2026-09-30T04:47:50Z", "aside": None, "why": "not a gzip file"})
        store.checkpoint()
        look = HistoryStore(root)
        self.assertEqual([(r["item"], r["missing"]) for r in look.not_whole()], [(str(ITEMS[0]), ["gw2ei"])])
        self.assertIn(f"  1 file set aside or unreadable: daily/{ITEMS[0]} (GW2EI's lines): run the GW2EI import "
                      f"line again to put them back.", self.status(root))
        rows = gw2ei_rows("daily", ITEMS[0])
        store.write("daily", ITEMS[0], "gw2ei", [gw2ei.line_from_row("daily", r) for r in rows], rows=len(rows))
        self.assertEqual(store.not_whole(), [], "every source any record held is back")


class TheWordsAfterAPowerCut(CommandLine, unittest.TestCase):
    """History 1c, section 2 (the check of 17706db, Finding 2): the words said it would happen by itself, and
    the NAS's refusal of the shorter file was said twice."""

    def test_the_refusal_is_said_once_and_the_line_to_run_is_plain(self) -> None:
        from tests.datawars2_standin import StandIn

        base = temp_root()
        (base / "GW2EI").mkdir()
        db = make_market_db(base / "GW2EI" / "market.db", items=(19721,))
        root, nas = base / "history", base / "nas"
        self.run_cli("history", "import-gw2ei", "--db", str(db), "--into", str(root), "--nas", str(nas), "--kinds",
                     "daily")
        with StandIn() as site:
            self.run_cli("history", "pull-datawars2", "--into", str(root), "--nas", str(nas), "--items", "19721",
                         "--site", site.url)
        entry = HistoryStore(root).manifest.entry(19721, "daily")
        with open(root / "manifest.journal.jsonl", "a", encoding="utf-8") as journal:
            journal.write(json.dumps({"item": "19721", "kind": "daily", "entry": entry}) + "\n")
        (root / "daily" / "19721.jsonl.gz").write_bytes(b"\0" * 64)
        log = root / "logs" / "pull-datawars2.log"
        before = log.read_text(encoding="utf-8").count("refused: the NAS copy of daily/19721.jsonl.gz")
        with StandIn() as site:
            code, said = self.run_cli("history", "pull-datawars2", "--into", str(root), "--nas", str(nas),
                                      "--items", "19721,19976", "--site", site.url)
        self.assertEqual(code, 0, said)
        self.assertIn("It held GW2EI's lines too: run the GW2EI import line again to put them back (it skips every "
                      "item already whole, so the rerun is quick).", said)
        refusal = "refused: the NAS copy of daily/19721.jsonl.gz holds 4,966 lines"
        self.assertEqual(said.count(refusal), 1, "once on the screen")
        self.assertEqual(log.read_text(encoding="utf-8").count(refusal) - before, 1, "once in the log")
        page = self.status(root)
        self.assertIn("  1 file set aside or unreadable: daily/19721 (GW2EI's lines): run the GW2EI import line "
                      "again to put them back.", page)
        code, said = self.run_cli("history", "import-gw2ei", "--db", str(db), "--into", str(root), "--nas", str(nas),
                                  "--kinds", "daily")
        self.assertIn("GW2EI import, daily: done in 0 s - 1 item written, 0 already there, 5 rows", said)
        page = self.status(root)
        self.assertFalse([l for l in page if "set aside or unreadable" in l], "whole again")
        self.assertEqual(sha256_of(root / "daily" / "19721.jsonl.gz"), sha256_of(nas / "daily" / "19721.jsonl.gz"))


class TheEndsSayWhatIsSetAside(CommandLine, unittest.TestCase):
    """Block 38, section 3 (the check of fd67704, his 59): the pull and the import end, after their done line, with
    the lines status prints for a file set aside and the line to run - status's own function, so status's own words -
    and with nothing more when nothing is set aside.  The moment a file is set aside can be hours up the screen of a
    pull of eight."""

    def two_sources_then_a_power_cut(self) -> tuple[Path, Path, Path]:
        """Glob of Ectoplasm's daily file holding both sources (the ends of a run with nothing set aside looked at on
        the way), then left as a power cut leaves it: its last write in the journal, its bytes never on the disk."""
        from tests.datawars2_standin import StandIn

        base = temp_root()
        (base / "GW2EI").mkdir()
        db = make_market_db(base / "GW2EI" / "market.db", items=(19721,))
        root, nas = base / "history", base / "nas"
        code, said = self.run_cli("history", "import-gw2ei", "--db", str(db), "--into", str(root), "--nas", str(nas),
                                  "--kinds", "daily")
        self.assertEqual(code, 0, said)
        self.assertFalse([l for l in said.splitlines() if "set aside or unreadable" in l], "nothing set aside")
        with StandIn() as site:
            code, said = self.run_cli("history", "pull-datawars2", "--into", str(root), "--nas", str(nas),
                                      "--items", "19721", "--site", site.url)
        self.assertEqual(code, 0, said)
        lines = said.splitlines()
        done = next(n for n, line in enumerate(lines) if line.startswith("DataWars2 pull: done - "))
        self.assertTrue(lines[done + 1].startswith(f"The NAS copy at {nas}: "), "nothing set aside: nothing more")
        entry = HistoryStore(root).manifest.entry(19721, "daily")
        with open(root / "manifest.journal.jsonl", "a", encoding="utf-8") as journal:
            journal.write(json.dumps({"item": "19721", "kind": "daily", "entry": entry}) + "\n")
        (root / "daily" / "19721.jsonl.gz").write_bytes(b"\0" * 64)
        return db, root, nas

    def after_the_done_line(self, said: str, done_starts: str, log: Path) -> tuple[str, str]:
        """The line the screen and the tool's log say right after the (last) done line."""
        lines = said.splitlines()
        done = max(n for n, line in enumerate(lines) if line.startswith(done_starts))
        logged = log.read_text(encoding="utf-8").splitlines()
        at = max(n for n, line in enumerate(logged) if done_starts in line)
        return lines[done + 1], logged[at + 1]

    def test_the_pull_ends_with_the_set_aside_line_and_the_line_to_run(self) -> None:
        from tests.datawars2_standin import StandIn

        db, root, nas = self.two_sources_then_a_power_cut()
        with StandIn() as site:
            code, said = self.run_cli("history", "pull-datawars2", "--into", str(root), "--nas", str(nas),
                                      "--items", "19721", "--site", site.url)
        self.assertEqual(code, 0, said)
        named = ("  1 file set aside or unreadable: daily/19721 (GW2EI's lines): run the GW2EI import line again to put "
                 "them back.")
        on_screen, in_the_log = self.after_the_done_line(said, "DataWars2 pull: done - ",
                                                         root / "logs" / "pull-datawars2.log")
        self.assertEqual(on_screen, named, "right after the done line")
        self.assertTrue(in_the_log.endswith(named), in_the_log)
        self.assertIn(named, self.status(root), "status's own words")

    def test_the_import_ends_with_the_set_aside_line_and_the_line_to_run(self) -> None:
        db, root, nas = self.two_sources_then_a_power_cut()
        code, said = self.run_cli("history", "import-gw2ei", "--db", str(db), "--into", str(root), "--nas", str(nas),
                                  "--kinds", "daily")
        self.assertEqual(code, 0, said)
        named = ("  1 file set aside or unreadable: daily/19721 (DataWars2's lines): run the DataWars2 pull line again "
                 "to put them back.")
        on_screen, in_the_log = self.after_the_done_line(said, "GW2EI import, daily: done in ",
                                                         root / "logs" / "import-gw2ei.log")
        self.assertEqual(on_screen, named, "right after the done line")
        self.assertTrue(in_the_log.endswith(named), in_the_log)
        self.assertIn(named, self.status(root), "status's own words")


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

        from tests.history_fixture import outside_the_tests

        self.assertTrue(os.environ.get("COMPASS_PATHS_ONLY_UNDER"))
        base = temp_root()
        outside = outside_the_tests()
        with self.assertRaises(OutsideTheTestFolder):
            from compass.history.store import HistoryStore as Store

            Store(Path("C:/Users/Alvar/GW2Compass/state/market/history"))
        for into in ("C:/Users/Alvar/GW2Compass/state/market/history", str(outside)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = main(["history", "import-gw2ei", "--db", str(base / "x.db"), "--into", into])
            self.assertNotEqual(code, 0)
            self.assertIn("is refused while the tests run", out.getvalue())
        # Refused before anything is made (his own store's folder is refused by its name and never looked at).
        self.assertFalse(outside.parent.exists())


if __name__ == "__main__":
    unittest.main()
