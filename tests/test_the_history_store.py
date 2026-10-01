"""History 1, section 1: the price history store keeps every row it is given.

A made source of three items - DataWars2's rows in every era of its columns, and
GW2EI's four tables - goes in through the store's own write.  Each file holds one line
per row (a day DataWars2 answered twice is one line carrying its twin), every field the
row gave is on its line under its own name with its own value, the lines are in order,
and the manifest says what each file holds.  A second run changes no byte; a richer row
replaces exactly its own line and a poorer one replaces nothing; the NAS copy is checked
and is never given a shorter file.
"""

from __future__ import annotations

import contextlib
import gzip
import io
import json
import logging
import os
import unittest
from pathlib import Path

from compass.history import datawars2, gw2ei
from compass.history.store import (COMMON, TWINS, HistoryStore, OutsideTheTestFolder, at_key, moment, read_lines,
                                   sha256_of, write_lines)

from tests.compass_support import temp_root
from tests.history_fixture import ITEMS, dw2_records, gw2ei_rows

KINDS = ("daily", "hourly", "minute", "raw")


def dw2_rows(item: int) -> list[dict]:
    return [datawars2.row_from_csv(r) for r in dw2_records(item, doubled=item == ITEMS[0])]


def fill(store: HistoryStore, items=ITEMS) -> None:
    """The made source through the store, the way the two tools write it."""
    for item in items:
        rows = dw2_rows(item)
        lines, _ = datawars2.lines_from_rows(rows)
        store.write("daily", item, "datawars2", lines, rows=len(rows))
        for kind in KINDS:
            got = gw2ei_rows(kind, item)
            store.write(kind, item, "gw2ei", [gw2ei.line_from_row(kind, r) for r in got], rows=len(got))


def files_of(root: Path) -> dict[str, tuple[str, int]]:
    return {str(p.relative_to(root)): (sha256_of(p), p.stat().st_mtime_ns)
            for p in sorted(root.rglob("*.jsonl.gz"))}


class EveryRowIsALine(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root() / "history"
        self.store = HistoryStore(self.root)
        fill(self.store)

    def test_the_line_counts_equal_the_rows_given(self) -> None:
        for item in ITEMS:
            for kind in KINDS:
                lines = self.store.lines(kind, item)
                gw2ei_lines = [l for l in lines if l["source"] == "gw2ei"]
                self.assertEqual(len(gw2ei_lines), len(gw2ei_rows(kind, item)), f"{kind}/{item}")
            dw2 = [l for l in self.store.lines("daily", item) if l["source"] == "datawars2"]
            twins = sum(len(l.get(TWINS, ())) for l in dw2)
            self.assertEqual(len(dw2) + twins, len(dw2_rows(item)))
            self.assertEqual(twins, 1 if item == ITEMS[0] else 0)

    def test_every_source_field_is_on_its_line_under_its_own_name(self) -> None:
        for item in ITEMS:
            for kind in KINDS:
                by_at = {l["at"]: l for l in self.store.lines(kind, item) if l["source"] == "gw2ei"}
                for row in gw2ei_rows(kind, item):
                    line = by_at[moment(row["RecordedAt"], day=kind == "daily")]
                    for name, value in row.items():
                        self.assertIn(name, line)
                        self.assertEqual(line[name], value, f"{kind}/{item} {name}")
                    self.assertEqual(set(line) - set(row), set(COMMON))
                    self.assertEqual(line["buy"], row["BuyUnitPrice"] or None)
                    self.assertEqual(line["sell"], row["SellUnitPrice"] or None)
                    self.assertEqual((line["buy_qty"], line["sell_qty"]), (row["BuyQuantity"], row["SellQuantity"]))
                    self.assertEqual((line["sold"], line["bought"]), (None, None))
            kept = {l["at"]: l for l in self.store.lines("daily", item) if l["source"] == "datawars2"}
            for record in dw2_records(item, doubled=item == ITEMS[0]):
                line = kept[record["date"][:10]]
                if record["count"] != str(line["count"]):
                    line = next(t for t in line[TWINS] if str(t["count"]) == record["count"])
                for name, cell in record.items():
                    if cell == "":
                        self.assertNotIn(name, line, "an empty cell is not a value")
                        continue
                    self.assertIn(name, line)
                    self.assertEqual(line[name], datawars2.value_of(cell), name)
                    self.assertEqual(str(line[name]) if not isinstance(line[name], float) else repr(line[name]),
                                     cell if name != "date" else line["date"])

    def test_the_chart_words_follow_the_era(self) -> None:
        kept = {l["at"]: l for l in self.store.lines("daily", ITEMS[0]) if l["source"] == "datawars2"}
        old = kept["2012-10-12"]
        self.assertEqual((old["buy"], old["sell"], old["buy_qty"], old["sell_qty"]),
                         (old["buy_price_max"], old["sell_price_max"], old["buy_quantity_max"],
                          old["sell_quantity_max"]))
        self.assertIsNone(kept["2012-10-13"]["buy"], "a buy price of 0 is no buy orders")
        self.assertEqual(kept["2012-10-13"]["buy_price_max"], 0, "and the source's own 0 is kept")
        self.assertEqual(kept["2018-05-29"]["buy"], kept["2018-05-29"]["buy_price_max"])
        sold = kept["2019-03-21"]
        self.assertEqual((sold["sold"], sold["bought"]), (sold["sell_sold"], sold["buy_sold"]))
        self.assertEqual(sold["buy"], sold["buy_price_max"], "no average that day")
        new = kept["2019-07-13"]
        self.assertEqual((new["buy"], new["sell"], new["buy_qty"], new["sell_qty"]),
                         (1620, 1739, 253799, 1489079))
        self.assertIsNone(old["sold"])
        twice = kept["2025-08-16"]
        self.assertEqual(twice["count"], 281, "the day read more often is the line")
        self.assertEqual([t["count"] for t in twice[TWINS]], [74])

    def test_the_lines_are_in_order_one_per_moment_and_source(self) -> None:
        for item in ITEMS:
            for kind in KINDS:
                lines = self.store.lines(kind, item)
                keys = [(at_key(l["at"]), l["source"]) for l in lines]
                self.assertEqual(keys, sorted(keys))
                self.assertEqual(len(set((l["at"], l["source"]) for l in lines)), len(lines))
        raw = [l["at"] for l in self.store.lines("raw", ITEMS[0])]
        self.assertEqual(raw, ["2026-08-01T03:15:54.67Z", "2026-08-01T03:15:54.6709377Z", "2026-08-01T03:15:55Z",
                               "2026-08-01T03:16:24.1000001Z"])

    def test_the_manifest_says_what_each_file_holds(self) -> None:
        self.store.checkpoint()
        reopened = HistoryStore(self.root)
        for item in ITEMS:
            for kind in KINDS:
                entry = reopened.manifest.entry(item, kind)
                path = self.root / kind / f"{item}.jsonl.gz"
                self.assertEqual(entry["file"], f"{kind}/{item}.jsonl.gz")
                self.assertEqual(entry["sha256"], sha256_of(path))
                self.assertEqual(entry["bytes"], path.stat().st_size)
                lines = read_lines(path)
                self.assertEqual(entry["lines"], len(lines))
                mine = entry["sources"]["gw2ei"]
                rows = gw2ei_rows(kind, item)
                self.assertEqual(mine["rows"], len(rows))
                self.assertEqual(mine["lines"], len(rows))
                ats = sorted((moment(r["RecordedAt"], day=kind == "daily") for r in rows), key=at_key)
                self.assertEqual((mine["first"], mine["last"]), (ats[0], ats[-1]))
                self.assertTrue(mine["written_at"])
                self.assertIn("BuyUnitPrice", reopened.manifest.fields_of(mine["field_set"]))
            dw2 = reopened.manifest.source(item, "daily", "datawars2")
            self.assertEqual((dw2["first"], dw2["last"], dw2["rows"]),
                             ("2012-10-12", "2026-09-27", len(dw2_rows(item))))
            self.assertIn("buy_price_avg", reopened.manifest.fields_of(dw2["field_set"]))


class ASecondRunAndARicherRow(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root() / "history"
        self.store = HistoryStore(self.root)
        fill(self.store)

    def test_a_second_run_over_the_same_source_changes_no_file(self) -> None:
        before = files_of(self.root)
        self.assertEqual(len(before), len(ITEMS) * len(KINDS))
        again = HistoryStore(self.root)
        fill(again)
        self.assertEqual(files_of(self.root), before, "every sha256 and every write time the same")

    def test_one_richer_row_replaces_exactly_one_line(self) -> None:
        item = ITEMS[1]
        rows = gw2ei_rows("hourly", item)
        lines = [gw2ei.line_from_row("hourly", r) for r in rows]
        lines[2]["ExtraColumn"] = 7                          # the same moment, one field more
        before = self.store.lines("hourly", item)
        said = self.store.write("hourly", item, "gw2ei", lines, rows=len(rows))
        self.assertEqual((said.replaced, said.added, said.same, said.kept), (1, 0, len(rows) - 1, 0))
        after = self.store.lines("hourly", item)
        changed = [n for n, (a, b) in enumerate(zip(before, after)) if a != b]
        self.assertEqual(changed, [2])
        self.assertEqual(after[2]["ExtraColumn"], 7)

    def test_a_poorer_row_replaces_nothing(self) -> None:
        item = ITEMS[2]
        rows = gw2ei_rows("minute", item)
        lines = [gw2ei.line_from_row("minute", r) for r in rows]
        del lines[0]["DemandSum"]                           # one field fewer
        before = files_of(self.root)
        said = self.store.write("minute", item, "gw2ei", lines, rows=len(rows))
        self.assertEqual((said.replaced, said.kept, said.changed), (0, 1, False))
        self.assertEqual(files_of(self.root), before)


class TheNasCopy(unittest.TestCase):
    def setUp(self) -> None:
        self.base = temp_root()
        self.root, self.nas = self.base / "history", self.base / "nas" / "history"
        self.log = logging.getLogger("compass.history.test-nas")

    def test_every_file_is_copied_and_checked(self) -> None:
        store = HistoryStore(self.root, nas=self.nas, log=self.log)
        fill(store)
        store.checkpoint()
        for item in ITEMS:
            for kind in KINDS:
                local, there = self.root / kind / f"{item}.jsonl.gz", self.nas / kind / f"{item}.jsonl.gz"
                self.assertEqual(sha256_of(there), sha256_of(local))
                self.assertEqual(store.nas.manifest.entry(item, kind)["sha256"], sha256_of(local))
        self.assertTrue((self.nas / "manifest.json").is_file())
        self.assertEqual(store.waiting_for_the_nas(), 0)
        self.assertEqual(list(self.nas.rglob("*.copying")), [])

    def test_a_shorter_file_is_refused_and_the_refusal_logged(self) -> None:
        store = HistoryStore(self.root, nas=self.nas, log=self.log)
        fill(store)
        store.checkpoint()
        kept = sha256_of(self.nas / "daily" / f"{ITEMS[0]}.jsonl.gz")
        other = HistoryStore(self.base / "another-store", nas=self.nas, log=self.log)
        rows = gw2ei_rows("daily", ITEMS[0])[:2]
        with self.assertLogs(self.log, level="WARNING") as heard:
            other.write("daily", ITEMS[0], "gw2ei", [gw2ei.line_from_row("daily", r) for r in rows], rows=2)
        self.assertEqual(sha256_of(self.nas / "daily" / f"{ITEMS[0]}.jsonl.gz"), kept, "the NAS file untouched")
        self.assertEqual(len(other.nas.refused), 1)
        self.assertIn("refused: the NAS copy of daily/101.jsonl.gz holds 13 lines and 292 source fields; "
                      "this file holds 2 lines and 62 source fields.", heard.output[0])
        self.assertIn("The NAS is never given a shorter file.", heard.output[0])

    def test_a_refusal_is_said_once_per_file_per_run(self) -> None:
        """History 1c, section 2: a file offered by its write and again by the catch-up was refused twice."""
        store = HistoryStore(self.root, nas=self.nas, log=self.log)
        fill(store)
        store.checkpoint()
        other = HistoryStore(self.base / "another-store", nas=self.nas, log=self.log)
        rows = gw2ei_rows("daily", ITEMS[0])[:2]
        with self.assertLogs(self.log, level="WARNING") as heard:
            other.write("daily", ITEMS[0], "gw2ei", [gw2ei.line_from_row("daily", r) for r in rows], rows=2)
            other.catch_up_the_nas()
            other.catch_up_the_nas()
        self.assertEqual(len(other.nas.refused), 1)
        self.assertEqual(len([line for line in heard.output if "refused: the NAS copy of daily/101" in line]), 1)
        next_run = HistoryStore(self.base / "another-store", nas=self.nas, log=self.log)
        with self.assertLogs(self.log, level="WARNING"):
            next_run.catch_up_the_nas()
        self.assertEqual(len(next_run.nas.refused), 1, "and once again in the next run, while it is still shorter")

    def test_a_longer_file_replaces_the_nas_copy(self) -> None:
        store = HistoryStore(self.root, nas=self.nas, log=self.log)
        fill(store, items=ITEMS[:1])
        rows = gw2ei_rows("raw", ITEMS[0])
        more = rows + [dict(rows[-1], RecordedAt="2026-08-01T03:17:00.0000000+00:00")]
        store.write("raw", ITEMS[0], "gw2ei", [gw2ei.line_from_row("raw", r) for r in more], rows=len(more))
        self.assertEqual(sha256_of(self.nas / "raw" / f"{ITEMS[0]}.jsonl.gz"),
                         sha256_of(self.root / "raw" / f"{ITEMS[0]}.jsonl.gz"))
        self.assertEqual(len(read_lines(self.nas / "raw" / f"{ITEMS[0]}.jsonl.gz")), len(more))

    def test_a_nas_that_does_not_answer_is_caught_up_later(self) -> None:
        blocked = self.base / "not-a-folder"
        blocked.write_text("a file where the NAS folder should be", encoding="utf-8")
        store = HistoryStore(self.root, nas=blocked / "history", log=self.log)
        with self.assertLogs(self.log, level="WARNING") as heard:
            fill(store, items=ITEMS[:1])
        self.assertTrue(store.nas.down)
        self.assertEqual(len(heard.output), 1, "said once, not once a file")
        self.assertEqual(store.waiting_for_the_nas(), len(KINDS))
        store.checkpoint()
        later = HistoryStore(self.root, nas=self.nas, log=self.log)   # the next run, the share answering
        self.assertEqual(later.waiting_for_the_nas(), len(KINDS))
        self.assertEqual(later.catch_up_the_nas(), len(KINDS))
        self.assertEqual(later.waiting_for_the_nas(), 0)
        self.assertEqual(HistoryStore(self.root, nas=self.nas).waiting_for_the_nas(), 0, "its manifest saved")


class TheNasKeepsEverySource(unittest.TestCase):
    """History 1e (the check of e981048, Finding 1): the NAS compared files by how many lines they hold, never by
    whose.  After a disk fault on a GW2EI-only file, the pull's DataWars2-only file - more lines - replaced the NAS's
    only good copy of GW2EI's days, with nothing said, while status said the NAS held every file."""

    SENTENCE = ("refused: the NAS copy of daily/{item}.jsonl.gz holds GW2EI's lines and this file does not. The NAS is "
                "never given a file that lacks a source its copy holds.")

    def setUp(self) -> None:
        import csv

        from tests.datawars2_standin import saved_rows

        self.base = temp_root()
        self.root, self.nas = self.base / "history", self.base / "nas" / "history"
        self.log = logging.getLogger("compass.history.test-nas-sources")
        # The report's own way: the made GW2EI rows of Glob of Ectoplasm, and DataWars2's saved answer for it (4,961
        # lines, more lines AND more fields than GW2EI's five, so the shorter-file rule alone lets it through).
        self.item = 19721
        got = gw2ei_rows("daily", self.item)
        self.gw2ei = ([gw2ei.line_from_row("daily", r) for r in got], len(got))
        header, saved = saved_rows()
        rows = [datawars2.row_from_csv(r) for r in csv.DictReader(io.StringIO("\n".join([header, *saved[self.item]])))]
        self.dw2 = (datawars2.lines_from_rows(rows)[0], len(rows))
        store = HistoryStore(self.root, nas=self.nas, log=self.log)
        store.write("daily", self.item, "gw2ei", self.gw2ei[0], rows=self.gw2ei[1])
        store.checkpoint()
        self.there = self.nas / "daily" / f"{self.item}.jsonl.gz"
        self.kept = self.there.read_bytes()

    def status(self) -> list[str]:
        from compass.history.status import page

        return page(HistoryStore(self.root, nas=self.nas))

    def test_a_file_lacking_gw2ei_is_refused_until_the_import_line_puts_the_lines_back(self) -> None:
        target = self.root / "daily" / f"{self.item}.jsonl.gz"
        target.write_bytes(b"\0" * target.stat().st_size)                 # a disk fault, after the save
        pull = HistoryStore(self.root, nas=self.nas, log=self.log, writer="the DataWars2 pull", say=lambda s: None)
        with self.assertLogs(self.log, level="WARNING") as heard:
            pull.write("daily", self.item, "datawars2", self.dw2[0], rows=self.dw2[1])
            pull.catch_up_the_nas()                                        # offered a second time in the same run
        entry = pull.manifest.entry(self.item, "daily")
        self.assertEqual(sorted(entry["sources"]), ["datawars2"])
        self.assertGreater(entry["lines"], self.gw2ei[1], "more lines than the NAS's copy: the old rule copied it")
        sentence = self.SENTENCE.format(item=self.item)
        self.assertEqual(pull.nas.refused, [sentence], "said once")
        self.assertEqual([l for l in heard.output if "refused" in l], [f"WARNING:{self.log.name}:{sentence}"])
        self.assertEqual(self.there.read_bytes(), self.kept, "the NAS's file untouched")
        self.assertEqual(pull.waiting_for_the_nas(), 1)
        pull.checkpoint()
        pull.unlock()
        page = self.status()
        self.assertIn(f"  1 file set aside or unreadable: daily/{self.item} (GW2EI's lines): run the GW2EI import line "
                      f"again to put them back.", page)
        self.assertIn(f"  The NAS copy at {self.nas}: 1 file not there yet", page)
        # the import line again: both sources in the file, and the NAS takes it
        imported = HistoryStore(self.root, nas=self.nas, log=self.log, writer="the GW2EI import", say=lambda s: None)
        imported.write("daily", self.item, "gw2ei", self.gw2ei[0], rows=self.gw2ei[1])
        imported.catch_up_the_nas()
        imported.checkpoint()
        imported.unlock()
        self.assertEqual(imported.nas.refused, [])
        self.assertEqual(self.there.read_bytes(), target.read_bytes(), "both sources on the NAS, byte for byte")
        self.assertEqual(sorted(imported.nas.manifest.entry(self.item, "daily")["sources"]), ["datawars2", "gw2ei"])
        self.assertEqual(imported.waiting_for_the_nas(), 0)
        page = self.status()
        self.assertIn(f"  The NAS copy at {self.nas}: it holds every file of the store", page)
        self.assertFalse([l for l in page if "set aside or unreadable" in l])

    def test_a_file_with_every_source_and_more_lines_is_copied(self) -> None:
        store = HistoryStore(self.root, nas=self.nas, log=self.log)
        store.write("daily", self.item, "datawars2", self.dw2[0], rows=self.dw2[1])
        self.assertEqual(store.nas.refused, [])
        self.assertEqual(self.there.read_bytes(), (self.root / "daily" / f"{self.item}.jsonl.gz").read_bytes())
        self.assertEqual(sorted(store.nas.manifest.entry(self.item, "daily")["sources"]), ["datawars2", "gw2ei"])

    def test_a_file_with_the_same_sources_and_fewer_lines_is_refused_as_before(self) -> None:
        other = HistoryStore(self.base / "another-store", nas=self.nas, log=self.log)
        with self.assertLogs(self.log, level="WARNING"):
            other.write("daily", self.item, "gw2ei", self.gw2ei[0][:2], rows=2)
        self.assertEqual(len(other.nas.refused), 1)
        self.assertIn("this file holds 2 lines", other.nas.refused[0])
        self.assertIn("The NAS is never given a shorter file.", other.nas.refused[0])
        self.assertEqual(self.there.read_bytes(), self.kept)

    FEWER = ("refused: the NAS copy of daily/{item}.jsonl.gz holds {n} GW2EI lines and this file {m}. The NAS is never "
             "given a file that holds fewer lines of a source than its copy.")

    def both_sources_on_the_nas(self) -> bytes:
        """The NAS holds the two-source file: GW2EI's five lines and DataWars2's 4,961."""
        store = HistoryStore(self.root, nas=self.nas, log=self.log)
        store.write("daily", self.item, "datawars2", self.dw2[0], rows=self.dw2[1])
        store.checkpoint()
        self.assertEqual(store.nas.manifest.entry(self.item, "daily")["sources"]["gw2ei"]["lines"], self.gw2ei[1])
        return self.there.read_bytes()

    def a_file_of(self, root: Path, gw2ei_lines: list, dw2_lines: list) -> dict:
        """The same item written in another store (no NAS), as a later run's file would be; its manifest entry."""
        other = HistoryStore(root, log=self.log)
        other.write("daily", self.item, "gw2ei", gw2ei_lines, rows=len(gw2ei_lines))
        other.write("daily", self.item, "datawars2", dw2_lines, rows=len(dw2_lines))
        other.checkpoint()
        return other.manifest.entry(self.item, "daily")

    def test_a_file_holding_fewer_lines_of_one_source_is_refused_once_and_waits(self) -> None:
        """Block 38, section 3 (the check of fd67704, his 60): every source there and more lines in all - a later
        pull's two new days - but GW2EI's lines one fewer than the NAS copy holds.  The old rules let it through."""
        both = self.both_sources_on_the_nas()
        later = [dict(self.dw2[0][-1], at=day, date=f"{day}T00:00:00Z") for day in ("2026-09-30", "2026-10-01")]
        other_root = self.base / "another-store"
        entry = self.a_file_of(other_root, self.gw2ei[0][:-1], self.dw2[0] + later)
        there = HistoryStore(self.root, nas=self.nas).nas.manifest.entry(self.item, "daily")
        self.assertGreater(entry["lines"], there["lines"], "not a shorter file")
        self.assertGreaterEqual(entry["fields"], there["fields"], "nor poorer")
        self.assertEqual(sorted(entry["sources"]), ["datawars2", "gw2ei"], "nor lacking a source")
        offered = HistoryStore(other_root, nas=self.nas, log=self.log)
        with self.assertLogs(self.log, level="WARNING") as heard:
            offered.catch_up_the_nas()
            offered.catch_up_the_nas()                                      # offered twice in one run
        sentence = self.FEWER.format(item=self.item, n=self.gw2ei[1], m=self.gw2ei[1] - 1)
        self.assertEqual(offered.nas.refused, [sentence], "said once")
        self.assertEqual([l for l in heard.output if "refused" in l], [f"WARNING:{self.log.name}:{sentence}"])
        self.assertEqual(self.there.read_bytes(), both, "the NAS's file untouched")
        self.assertEqual(offered.waiting_for_the_nas(), 1)
        from compass.history.status import page

        self.assertIn(f"  The NAS copy at {self.nas}: 1 file not there yet", page(HistoryStore(other_root, nas=self.nas)))

    def test_the_three_rules_speak_once_for_one_file_and_the_shorter_file_rule_first(self) -> None:
        """One source's lines cut by one and nothing added is a shorter file: its sentence alone, as before."""
        both = self.both_sources_on_the_nas()
        other_root = self.base / "another-store"
        self.a_file_of(other_root, self.gw2ei[0][:-1], self.dw2[0])
        offered = HistoryStore(other_root, nas=self.nas, log=self.log)
        with self.assertLogs(self.log, level="WARNING"):
            offered.catch_up_the_nas()
            offered.catch_up_the_nas()
        self.assertEqual(len(offered.nas.refused), 1)
        self.assertIn("this file holds 4,965 lines", offered.nas.refused[0])
        self.assertIn("The NAS is never given a shorter file.", offered.nas.refused[0])
        self.assertNotIn("fewer lines of a source", offered.nas.refused[0])
        self.assertEqual(self.there.read_bytes(), both)

    def test_a_nas_entry_without_each_sources_lines_is_read_from_the_file(self) -> None:
        """An entry naming its sources without their lines: the NAS's file is read and counted per source."""
        from compass.history.store import NasCopy

        store = HistoryStore(self.root, nas=self.nas, log=self.log)
        entry = store.nas.manifest.entry(self.item, "daily")
        store.nas.manifest.set_entry(self.item, "daily", {**entry, "sources": {
            source: {k: v for k, v in said.items() if k != "lines"} for source, said in entry["sources"].items()}})
        store.nas.checkpoint()
        nas = NasCopy(self.nas, log=self.log)
        self.assertIsNone(nas._source_lines(nas.manifest.entry(self.item, "daily")))
        lines, fields, sources = nas.held("daily", self.item, self.there)
        self.assertEqual((lines, sources), (self.gw2ei[1], {"gw2ei": self.gw2ei[1]}), "counted from the file")
        other = HistoryStore(self.base / "another-store", nas=self.nas, log=self.log)
        with self.assertLogs(self.log, level="WARNING"):
            other.write("daily", self.item, "datawars2", self.dw2[0], rows=self.dw2[1])
        self.assertEqual(other.nas.refused, [self.SENTENCE.format(item=self.item)])
        self.assertEqual(self.there.read_bytes(), self.kept)


class AStopLosesNothing(unittest.TestCase):
    def test_every_write_is_in_the_journal_before_the_manifest_is_saved(self) -> None:
        root = temp_root() / "history"
        fill(HistoryStore(root), items=ITEMS[:2])               # no checkpoint: the run was stopped
        self.assertFalse((root / "manifest.json").exists())
        reopened = HistoryStore(root)
        for item in ITEMS[:2]:
            self.assertTrue(reopened.done("daily", item, "datawars2", rows=len(dw2_rows(item))))
            self.assertTrue(reopened.done("raw", item, "gw2ei", rows=len(gw2ei_rows("raw", item))))
        self.assertEqual(reopened.redo, [])

    def test_a_cut_manifest_is_read_from_its_copy_and_kept_aside(self) -> None:
        root = temp_root() / "history"
        store = HistoryStore(root)
        fill(store, items=ITEMS[:1])
        store.checkpoint()
        whole = (root / "manifest.json").read_bytes()
        self.assertTrue(whole.startswith(b'{"what":'), "written compact")
        (root / "manifest.json").write_bytes(whole[: len(whole) // 2])         # cut short
        reopened = HistoryStore(root)
        self.assertTrue(reopened.done("raw", ITEMS[0], "gw2ei"))
        reopened.checkpoint()
        self.assertEqual(len(list(root.glob("manifest.json.broken-*"))), 1, "every byte of the cut one kept")
        self.assertEqual((root / "manifest.json").read_bytes()[:20], whole[:20])

    def test_a_file_that_never_reached_the_disk_is_set_aside_and_read_again(self) -> None:
        """History 1b, section 1: the re-read used to merge into the damaged file and stop there, every run."""
        for shape, damage in (("zeros", lambda b: b"\0" * len(b)), ("half", lambda b: b[: len(b) // 2]),
                              ("empty", lambda b: b"")):
            with self.subTest(shape=shape):
                root = temp_root() / "history"
                fill(HistoryStore(root), items=ITEMS[:1])                   # stopped before the manifest's save
                damaged = root / "hourly" / f"{ITEMS[0]}.jsonl.gz"
                spoiled = damage(damaged.read_bytes())
                damaged.write_bytes(spoiled)                               # what a power cut can leave
                heard: list[str] = []
                reopened = HistoryStore(root, writer="the GW2EI import", say=heard.append)
                self.assertEqual(reopened.redo, [f"hourly/{ITEMS[0]}"])
                self.assertFalse(reopened.done("hourly", ITEMS[0], "gw2ei"))
                self.assertTrue(reopened.done("minute", ITEMS[0], "gw2ei"))
                self.assertFalse(damaged.exists(), "moved aside, not left to be merged into")
                aside = list((root / "hourly").glob(f"{ITEMS[0]}.jsonl.gz.damaged-*"))
                self.assertEqual(len(aside), 1)
                self.assertEqual(aside[0].read_bytes(), spoiled, "every byte kept")
                self.assertEqual(heard, [
                    f"The history file hourly/{ITEMS[0]} did not hold what the manifest's journal says (a power cut "
                    f"or a stopped run): it was set aside as hourly/{aside[0].name} and the item is read again. It "
                    f"held GW2EI's lines: the GW2EI import reads them again."])
                rows = gw2ei_rows("hourly", ITEMS[0])                      # the re-read goes through
                said = reopened.write("hourly", ITEMS[0], "gw2ei", [gw2ei.line_from_row("hourly", r) for r in rows],
                                      rows=len(rows))
                self.assertEqual((said.added, said.lines), (len(rows), len(rows)))
                reopened.checkpoint()
                reopened.unlock()
                self.assertTrue(HistoryStore(root).done("hourly", ITEMS[0], "gw2ei", rows=len(rows)))

    def test_a_look_sets_nothing_aside(self) -> None:
        root = temp_root() / "history"
        fill(HistoryStore(root), items=ITEMS[:1])
        damaged = root / "raw" / f"{ITEMS[0]}.jsonl.gz"
        damaged.write_bytes(b"\0" * 64)
        look = HistoryStore(root)                                          # status, say: no writer
        self.assertEqual(look.redo, [f"raw/{ITEMS[0]}"])
        self.assertTrue(damaged.exists())
        self.assertEqual(list(root.rglob("*.damaged-*")), [])

    def test_a_damaged_file_is_named_and_never_left_to_him_to_move(self) -> None:
        """History 1c: the sentence names the file and why; no one is told to set it aside by hand."""
        from compass.history.store import UnreadableFile, read_lines, read_what_it_can

        root = temp_root()
        good = root / "good.jsonl.gz"
        lines = [{"at": f"2026-07-{d:02d}", "source": "gw2ei", "x": d, "pad": "p" * 400} for d in range(1, 29)]
        write_lines(good, lines)
        whole = good.read_bytes()
        for why, spoiled in (("not a gzip file", b"\0" * 64), ("it ends too soon", whole[: len(whole) * 3 // 4]),
                             ("it is empty", b""), ("its packed bytes are damaged", whole[:10] + b"\xff" * 200),
                             ("a line in it is not whole", gzip.compress(b'{"at": "2026-07-28", "sou', mtime=0))):
            with self.subTest(why=why):
                bad = root / "bad.jsonl.gz"
                bad.write_bytes(spoiled)
                with self.assertRaises(UnreadableFile) as said:
                    read_lines(bad)
                self.assertEqual(str(said.exception), f"The history file {bad} cannot be read ({why}).")
                self.assertNotIn("set it aside", str(said.exception))
                kept, reason = read_what_it_can(bad)
                self.assertEqual(reason, why)
                self.assertEqual(kept, lines[: len(kept)], "the lines before the damage, as they were")


class AStopAfterTheRename(unittest.TestCase):
    """History 1d, section 1 (the check of 36f4a6e, Finding 1): a stop between a file's rename and its journal line
    left the entry with the old file's size and sha256 for good, and the NAS refused the whole file while every
    screen said it held every file."""

    def stopped_after_the_rename(self, how: str) -> tuple[Path, Path, dict, list, list]:
        """GW2EI's daily lines of one item saved, with a NAS copy; DataWars2's lines added by a write stopped right
        after the two-source file took its name and before its journal line - by a kill (nothing saved) or by
        Ctrl+C (the tool's own finally saves the manifest)."""
        from unittest import mock

        from compass.history import store as store_module

        base = temp_root()
        root, nas = base / "history", base / "nas" / "history"
        item = ITEMS[0]
        store = HistoryStore(root, nas=nas, now=lambda: "2026-09-29T20:00:00Z")
        got = gw2ei_rows("daily", item)
        store.write("daily", item, "gw2ei", [gw2ei.line_from_row("daily", r) for r in got], rows=len(got))
        store.checkpoint()
        old = dict(store.manifest.entry(item, "daily"))
        rows = dw2_rows(item)
        lines, _ = datawars2.lines_from_rows(rows)
        real = store_module.write_lines

        def stopped(path: Path, merged) -> tuple[str, int]:
            real(path, merged)
            raise KeyboardInterrupt                   # right after the rename, before the journal line

        with mock.patch.object(store_module, "write_lines", stopped), self.assertRaises(KeyboardInterrupt):
            store.write("daily", item, "datawars2", lines, rows=len(rows))
        if how == "ctrl-c":
            store.checkpoint()
        return root, nas, old, lines, rows

    def test_the_next_write_of_the_same_lines_takes_the_files_own_size_and_sha256(self) -> None:
        item = ITEMS[0]
        for how in ("kill", "ctrl-c"):
            with self.subTest(how=how):
                root, nas, old, lines, rows = self.stopped_after_the_rename(how)
                path = root / "daily" / f"{item}.jsonl.gz"
                self.assertEqual(sorted({l["source"] for l in read_lines(path)}), ["datawars2", "gw2ei"],
                                 "the whole two-source file took its name")
                again = HistoryStore(root, nas=nas, now=lambda: "2026-09-30T06:00:00Z")
                self.assertEqual(again.manifest.entry(item, "daily"), old, "the entry still the old file's")
                self.assertNotEqual(sha256_of(path), old["sha256"])
                self.assertEqual(again.redo, [], "a whole file: nothing set aside")
                said = again.write("daily", item, "datawars2", lines, rows=len(rows))
                self.assertFalse(said.changed, "the same lines: the file is not written again")
                entry = again.manifest.entry(item, "daily")
                self.assertEqual((entry["sha256"], entry["bytes"]), (sha256_of(path), path.stat().st_size))
                self.assertEqual(entry["written_at"], "2026-09-30T06:00:00Z", "written_at moves")
                self.assertEqual(entry["lines"], len(read_lines(path)))
                self.assertEqual(sorted(entry["sources"]), ["datawars2", "gw2ei"])
                journal = [json.loads(t) for t in (root / "manifest.journal.jsonl").read_text(encoding="utf-8")
                           .splitlines()]
                self.assertIn({"item": str(item), "kind": "daily", "entry": entry}, journal, "the journal holds it")
                # (b) the NAS copy follows in that same write
                there = nas / "daily" / f"{item}.jsonl.gz"
                self.assertEqual(there.read_bytes(), path.read_bytes(), "the NAS's file is the store's, byte for byte")
                on_the_nas = again.nas.manifest.entry(item, "daily")
                self.assertEqual((on_the_nas["sha256"], on_the_nas["lines"]), (entry["sha256"], entry["lines"]))
                self.assertEqual(sorted(on_the_nas["sources"]), ["datawars2", "gw2ei"])
                self.assertEqual((again.nas.failed, again.nas.refused), ([], []))
                self.assertEqual(again.waiting_for_the_nas(), 0)
                again.checkpoint()
                reopened = HistoryStore(root, nas=nas)
                self.assertEqual(reopened.manifest.entry(item, "daily"), entry, "and so it stays")
                self.assertEqual(reopened.waiting_for_the_nas(), 0)

    def test_an_unchanged_write_on_a_whole_file_changes_nothing(self) -> None:
        """(c): the entry equal, no journal line, written_at kept - and the pull's empty answer for an item whose
        file holds GW2EI's lines alone leaves the file's size, sha256 and written_at as they were."""
        root = temp_root() / "history"
        store = HistoryStore(root, now=lambda: "2026-09-29T20:00:00Z")
        fill(store, items=ITEMS[:1])
        got = gw2ei_rows("daily", ITEMS[1])
        store.write("daily", ITEMS[1], "gw2ei", [gw2ei.line_from_row("daily", r) for r in got], rows=len(got))
        store.checkpoint()
        files = files_of(root)
        later = HistoryStore(root, now=lambda: "2026-09-30T06:00:00Z")
        before = {kind: dict(later.manifest.entry(ITEMS[0], kind)) for kind in KINDS}
        fill(later, items=ITEMS[:1])
        self.assertFalse((root / "manifest.journal.jsonl").exists(), "no journal line: every entry is equal")
        for kind in KINDS:
            self.assertEqual(later.manifest.entry(ITEMS[0], kind), before[kind])
            self.assertEqual(later.manifest.entry(ITEMS[0], kind)["written_at"], "2026-09-29T20:00:00Z")
        only_gw2ei = dict(later.manifest.entry(ITEMS[1], "daily"))
        later.write("daily", ITEMS[1], "datawars2", [], rows=0, extra={"asked": 1})
        entry = later.manifest.entry(ITEMS[1], "daily")
        self.assertEqual({k: entry[k] for k in ("file", "sha256", "bytes", "lines", "written_at")},
                         {k: only_gw2ei[k] for k in ("file", "sha256", "bytes", "lines", "written_at")})
        self.assertEqual(entry["sources"]["datawars2"]["asked"], 1)
        self.assertEqual(files_of(root), files, "no file written")


class OneToolAtATime(unittest.TestCase):
    def test_a_second_tool_on_the_same_store_is_refused(self) -> None:
        from compass.history.store import StoreBusy

        root = temp_root() / "history"
        first = HistoryStore(root)
        first.lock("the GW2EI import")
        with self.assertRaises(StoreBusy) as said:
            HistoryStore(root).lock("the DataWars2 pull")
        self.assertIn("the GW2EI import is writing this store (process", str(said.exception))
        self.assertIn("one tool at a time", str(said.exception))
        first.unlock()
        second = HistoryStore(root)
        second.lock("the DataWars2 pull")
        second.unlock()
        self.assertFalse((root / "writing.lock").exists())

    def test_a_mark_left_by_a_run_that_ended_is_taken_over(self) -> None:
        import json
        import subprocess
        import sys

        root = temp_root() / "history"
        root.mkdir(parents=True)
        ended = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
        (root / "writing.lock").write_text(json.dumps({"tool": "the GW2EI import", "pid": int(ended.stdout),
                                                       "since": "2026-09-29T20:00:00Z"}), encoding="utf-8")
        store = HistoryStore(root)
        store.lock("the DataWars2 pull")
        self.assertEqual(json.loads((root / "writing.lock").read_text(encoding="utf-8"))["tool"],
                         "the DataWars2 pull")
        store.unlock()


class TheGuard(unittest.TestCase):
    def test_a_store_or_a_nas_copy_outside_the_test_folder_is_refused(self) -> None:
        from tests.history_fixture import outside_the_tests

        self.assertTrue(os.environ.get("COMPASS_PATHS_ONLY_UNDER"))
        outside = outside_the_tests()
        for root, nas in (("C:/Users/Alvar/GW2Compass/state/market/history", None), (str(outside), None),
                          (str(temp_root() / "history"), "N:/GW2 Compass/archive/history"),
                          (str(temp_root() / "history"), str(outside))):
            with self.assertRaises(OutsideTheTestFolder):
                HistoryStore(root, nas=nas)
        # Refused before anything is made (his own store's folder is refused by its name and never looked at).
        self.assertFalse(outside.parent.exists())


class TheStatusPage(unittest.TestCase):
    def test_status_prints_the_page(self) -> None:
        from compass.cli import main

        root = temp_root() / "history"
        store = HistoryStore(root)
        fill(store)
        store.checkpoint()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["history", "status", "--into", str(root)]), 0)
        said = out.getvalue()
        self.assertIn(f"The price history store at {root}", said)
        page = said.splitlines()
        self.assertIn("  daily   DataWars2         3             22   2012-10-12  2026-09-27", page)
        self.assertIn("  daily   GW2EI             3             15   2026-07-28  2026-09-23", page)
        self.assertIn("  minute  GW2EI             3              9   2026-07-28  2026-07-28", page)
        self.assertIn("  raw     GW2EI             3             12   2026-08-01  2026-08-01", page)
        self.assertIn("in 12 files, and the manifest", said)


class Moments(unittest.TestCase):
    def test_a_source_time_becomes_the_stores_at(self) -> None:
        self.assertEqual(moment("2026-07-28T00:00:00.0000000+00:00", day=True), "2026-07-28")
        self.assertEqual(moment("2012-10-13T00:00:01.000Z", day=True), "2012-10-13")
        self.assertEqual(moment("2026-09-27T00:00:00Z", day=True), "2026-09-27")
        self.assertEqual(moment("2026-07-28T18:00:00.0000000+00:00"), "2026-07-28T18:00:00Z")
        self.assertEqual(moment("2026-08-01T03:15:54.6709377+00:00"), "2026-08-01T03:15:54.6709377Z")
        self.assertEqual(moment("2026-08-01T01:15:54.5+02:00"), "2026-07-31T23:15:54.5Z")
        with self.assertRaises(ValueError):
            moment("yesterday")

    def test_order_is_by_time_not_by_spelling(self) -> None:
        ats = ["2026-08-01T03:15:55Z", "2026-08-01T03:15:54.6709377Z", "2026-08-01T03:15:54.67Z"]
        self.assertEqual(sorted(ats, key=at_key),
                         ["2026-08-01T03:15:54.67Z", "2026-08-01T03:15:54.6709377Z", "2026-08-01T03:15:55Z"])

    def test_the_same_lines_make_the_same_bytes(self) -> None:
        from compass.history.store import write_lines

        root = temp_root()
        lines = [{"at": "2026-07-28", "source": "gw2ei", "x": 1}]
        one = write_lines(root / "a.jsonl.gz", lines)
        two = write_lines(root / "b.jsonl.gz", lines)
        self.assertEqual(one, two)
        with gzip.open(root / "a.jsonl.gz", "rt", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), '{"at":"2026-07-28","source":"gw2ei","x":1}\n')


if __name__ == "__main__":
    unittest.main()
