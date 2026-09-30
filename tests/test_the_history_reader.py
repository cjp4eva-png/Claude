"""History 1, section 4: the charts' door, the contract and the golden question.

``compass.history.read`` gives one item's lines in order, both sources side by side where
both hold a day; the history contract counts every kind, source and field off the manifest;
and the golden question asks Glob of Ectoplasm's first and last day of the store through the
same door, waiting while the store is not filled.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.contracts import check, load_contracts
from compass.contracts.golden import ASKERS, load_questions
from compass.history import read
from compass.history import datawars2, gw2ei
from compass.history.contract import measure
from compass.history.store import HistoryStore

from tests.compass_support import temp_root
from tests.history_fixture import SUMMARY_COLUMNS, _cells

ECTO = 19721


def ectoplasm_days() -> list[dict]:
    """DataWars2's days for Ectoplasm: its first day, a day in 2019, and 20 Jul to 29 Sep 2026."""
    rows = [_cells(count=1, date="2012-10-12T00:00:00.000Z", itemID=ECTO, buy_price_max=1464, buy_price_min=1464,
                   buy_quantity_max=62327, buy_quantity_min=62327, sell_price_max=1499, sell_price_min=1499,
                   sell_quantity_max=16441, sell_quantity_min=16441)]
    rows.append(_cells(count=300, date="2019-07-14T00:00:01.000Z", itemID=ECTO, buy_price_avg=1600,
                       buy_price_max=1650, sell_price_avg=1700, sell_price_max=1750, buy_sold=10, sell_sold=20))
    day = _dt.date(2026, 7, 20)
    while day <= _dt.date(2026, 9, 29):
        rows.append(_cells(count=300, date=f"{day.isoformat()}T00:00:00Z", itemID=ECTO, buy_price_avg=1700,
                           buy_price_max=1750, sell_price_avg=1800, sell_price_max=1850, buy_sold=10, sell_sold=20))
        day += _dt.timedelta(days=1)
    return [datawars2.row_from_csv(r) for r in rows]


def gw2ei_days() -> list[dict]:
    """GW2EI's daily rows for Ectoplasm, 28 Jul to 23 Sep 2026."""
    rows = []
    day = _dt.date(2026, 7, 28)
    while day <= _dt.date(2026, 9, 23):
        row = {name: 1 for name in SUMMARY_COLUMNS}
        row.update(ItemId=ECTO, RecordedAt=f"{day.isoformat()}T00:00:00.0000000+00:00", BuyUnitPrice=1690,
                   SellUnitPrice=1790, Source="official-gw2-api")
        rows.append(row)
        day += _dt.timedelta(days=1)
    return rows


def a_store(root: Path, *, sources=("datawars2", "gw2ei")) -> HistoryStore:
    store = HistoryStore(root)
    if "datawars2" in sources:
        rows = ectoplasm_days()
        store.write("daily", ECTO, "datawars2", datawars2.lines_from_rows(rows)[0], rows=len(rows))
    if "gw2ei" in sources:
        rows = gw2ei_days()
        store.write("daily", ECTO, "gw2ei", [gw2ei.line_from_row("daily", r) for r in rows], rows=len(rows))
    store.checkpoint()
    return store


class TheDoor(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root() / "state" / "market" / "history"
        a_store(self.root)

    def test_both_sources_for_the_weeks_both_hold_and_datawars2_alone_before(self) -> None:
        lines = read(self.root, ECTO, "daily")
        both = [l for l in lines if "2026-07-28" <= l["at"] <= "2026-09-23"]
        self.assertEqual(len(both), 2 * 58)
        for first, second in zip(both[::2], both[1::2]):
            self.assertEqual((first["at"], first["source"], second["source"]),
                             (second["at"], "datawars2", "gw2ei"))
        before = [l for l in lines if l["at"] < "2026-07-28"]
        self.assertEqual({l["source"] for l in before}, {"datawars2"})
        self.assertEqual(before[0]["at"], "2012-10-12")
        after = [l for l in lines if l["at"] > "2026-09-23"]
        self.assertEqual({l["source"] for l in after}, {"datawars2"})
        self.assertEqual([l["at"] for l in lines], sorted(l["at"] for l in lines))

    def test_since_and_until_keep_both_ends(self) -> None:
        got = read(self.root, ECTO, "daily", since="2026-09-23", until="2026-09-23")
        self.assertEqual([(l["at"], l["source"]) for l in got],
                         [("2026-09-23", "datawars2"), ("2026-09-23", "gw2ei")])
        got = read(self.root, ECTO, "daily", since=_dt.date(2026, 9, 28))
        self.assertEqual([l["at"] for l in got], ["2026-09-28", "2026-09-29"])
        got = read(self.root, ECTO, "daily", until=_dt.datetime(2019, 7, 14, 12, tzinfo=_dt.timezone.utc))
        self.assertEqual([l["at"] for l in got], ["2012-10-12", "2019-07-14"])

    def test_a_day_as_until_keeps_the_whole_day_of_finer_kinds(self) -> None:
        store = HistoryStore(self.root)
        rows = [dict({n: 1 for n in SUMMARY_COLUMNS}, ItemId=ECTO, RecordedAt=f"2026-07-28T{h:02d}:00:00.0000000+00:00")
                for h in (0, 12, 23)] + [dict({n: 1 for n in SUMMARY_COLUMNS}, ItemId=ECTO,
                                              RecordedAt="2026-07-29T00:00:00.0000000+00:00")]
        store.write("hourly", ECTO, "gw2ei", [gw2ei.line_from_row("hourly", r) for r in rows], rows=len(rows))
        got = read(self.root, ECTO, "hourly", since="2026-07-28", until="2026-07-28")
        self.assertEqual([l["at"] for l in got], ["2026-07-28T00:00:00Z", "2026-07-28T12:00:00Z",
                                                  "2026-07-28T23:00:00Z"])

    def test_status_looks_through_the_door(self) -> None:
        from compass.history.status import page

        said = page(HistoryStore(self.root))
        self.assertIn("  Through the charts' door, Glob of Ectoplasm's daily lines: 132 lines from 2012-10-12 to "
                      "2026-09-29, both sources side by side on 58 days", said)

    def test_an_item_with_no_file_has_no_lines(self) -> None:
        self.assertEqual(read(self.root, 1, "raw"), [])
        with self.assertRaises(ValueError):
            read(self.root, ECTO, "weekly")


class TheDoorSaysItOnce(unittest.TestCase):
    """History 1d, section 3 (the check of 36f4a6e, Findings 5 and 2): the door logged its sentence AND gave it to
    ``said``, so ``status`` printed it twice - the second time on stderr, through Python's last resort; and it
    promised that the next run would set the file aside, which no run does for a finished item."""

    SENTENCE = (f"The history file daily/{ECTO} cannot be read (it ends too soon): these are the lines before the "
                f"damage. No run sets it aside by itself yet: that comes with the read-back check of a later block.")

    def setUp(self) -> None:
        self.root = temp_root() / "history"
        a_store(self.root)
        target = self.root / "daily" / f"{ECTO}.jsonl.gz"
        whole = target.read_bytes()
        target.write_bytes(whole[: len(whole) * 3 // 4])                # it ends too soon

    def test_with_said_the_caller_shows_it_and_nothing_is_logged(self) -> None:
        said: list[str] = []
        with self.assertNoLogs("compass.history"):
            lines = read(self.root, ECTO, "daily", said=said)
        self.assertTrue(lines, "the lines before the damage")
        self.assertEqual(said, [self.SENTENCE])

    def test_without_said_the_log_is_its_only_voice(self) -> None:
        with self.assertLogs("compass.history", level="WARNING") as heard:
            read(self.root, ECTO, "daily")
        self.assertEqual(heard.output, [f"WARNING:compass.history:{self.SENTENCE}"], "the warning once")

    def test_status_prints_it_once_and_nothing_on_stderr(self) -> None:
        import contextlib
        import io
        import subprocess
        import sys

        from compass.cli import main

        out, err = io.StringIO(), io.StringIO()
        with self.assertNoLogs("compass.history"), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(main(["history", "status", "--into", str(self.root)]), 0)
        self.assertEqual(out.getvalue().count(self.SENTENCE), 1)
        self.assertIn(f"    {self.SENTENCE}", out.getvalue().splitlines(), "under the Ectoplasm line")
        self.assertEqual(err.getvalue(), "")
        # And as he runs it, in a process of its own: there Python's last resort prints on stderr any warning that
        # reaches a logger with no handler (the suite silences it, tests/__init__.py).
        done = subprocess.run([sys.executable, "-X", "utf8", "-m", "compass", "history", "status", "--into",
                               str(self.root)], cwd=str(Path(__file__).resolve().parents[1]), capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stdout.count(self.SENTENCE), 1)
        self.assertEqual(done.stderr, "", "nothing on stderr")


class TheContract(unittest.TestCase):
    def test_the_contract_names_what_measure_counts(self) -> None:
        contract = load_contracts()["history"]
        state = temp_root() / "state"
        a_store(state / "market" / "history")
        counts = measure(state)
        self.assertEqual(counts["the manifest reads"], 1)
        self.assertEqual(counts["daily from GW2EI: lines"], 58)
        self.assertEqual(counts["daily from DataWars2: items"], 1)
        self.assertEqual(counts["daily from GW2EI: field IsLegacyCloseOnly"], 1)
        self.assertEqual(counts["daily from DataWars2: field buy_price_avg"], 1)
        for name in counts:
            if name.startswith("daily from"):
                self.assertIsNotNone(contract.requirement(name), f"{name} is counted but the contract lacks it")
        self.assertIn("raw from GW2EI: field CollectionRunId", contract.names)
        self.assertIn("minute from GW2EI: field SampleCount", contract.names)
        self.assertIn("hourly from GW2EI: lines", contract.names)
        for kind, source in (("daily", "DataWars2"), ("daily", "GW2EI"), ("hourly", "GW2EI"),
                             ("minute", "GW2EI"), ("raw", "GW2EI")):
            for word in ("at", "source", "buy", "sell", "buy_qty", "sell_qty", "sold", "bought"):
                self.assertIn(f"{kind} from {source}: field {word}", contract.names)

    def test_the_contract_and_measure_name_exactly_the_same_things(self) -> None:
        """The made source has every column of GW2EI's four tables and every DataWars2 era."""
        from tests.test_the_history_store import fill

        state = temp_root() / "state"
        fill(HistoryStore(state / "market" / "history"))
        counted_names = set(measure(state))
        required = set(load_contracts()["history"].names)
        self.assertEqual(set(), required - counted_names, "the contract names what the store no longer counts")
        self.assertEqual(set(), counted_names - required, "the store counts what the contract does not name")

    def test_the_nas_copy_alone_counts_what_the_store_counts(self) -> None:
        """History 1b, section 2 (the check of caffc04, Finding 3): the NAS manifest had the numbers of the
        field lists but not the lists, so a store rebuilt from the NAS counted 0 field names."""
        import shutil

        from tests.test_the_history_store import fill

        base = temp_root()
        root, nas = base / "state" / "market" / "history", base / "nas" / "history"
        store = HistoryStore(root, nas=nas)
        fill(store)
        store.checkpoint()
        fresh = base / "rebuilt" / "state"
        shutil.copytree(nas, fresh / "market" / "history")
        here, there = measure(base / "state"), measure(fresh)
        fields = [name for name in here if ": field " in name]
        self.assertGreater(len(fields), 100)
        self.assertEqual(there, here, "the same names and the same counts off the NAS copy alone")
        self.assertTrue(check(load_contracts()["history"], there).missing == [])

    def test_a_nas_manifest_made_before_is_numbered_again(self) -> None:
        """A NAS manifest of History 1's making (its list of field lists empty) is put right at the next save."""
        from tests.test_the_history_store import fill

        base = temp_root()
        root, nas = base / "state" / "market" / "history", base / "nas" / "history"
        store = HistoryStore(root, nas=nas)
        fill(store)
        store.checkpoint()
        raw = json.loads((nas / "manifest.json").read_text(encoding="utf-8"))
        raw["field_sets"] = []                                   # as History 1 wrote it
        raw.pop("field_sets_are_its_own", None)
        raw["items"]["101"]["raw"]["sha256"] = "not the local file's"
        for name in ("manifest.json", "manifest.json.last-good"):
            (nas / name).write_text(json.dumps(raw), encoding="utf-8")
        again = HistoryStore(root, nas=nas, writer="the GW2EI import")
        self.assertEqual(again.catch_up_the_nas(), 1, "the one whose file differs is copied again")
        again.checkpoint()
        again.unlock()
        fresh = base / "rebuilt" / "state"
        import shutil

        shutil.copytree(nas, fresh / "market" / "history")
        self.assertEqual(measure(fresh), measure(base / "state"))

    def test_the_nas_manifest_is_read_back_after_its_save(self) -> None:
        from unittest import mock

        from tests.test_the_history_store import fill

        base = temp_root()
        store = HistoryStore(base / "history", nas=base / "nas")
        fill(store, items=(101,))
        with mock.patch("compass.history.store.sha256_of", return_value="0" * 64):
            store.checkpoint()
        self.assertEqual(len(store.nas.failed), 2)
        self.assertIn("the NAS's manifest.json did not read back as written", store.nas.failed[0])

    def test_a_store_never_filled_counts_nothing_and_a_broken_manifest_fails(self) -> None:
        state = temp_root() / "state"
        self.assertEqual(measure(state), {})
        root = state / "market" / "history"
        root.mkdir(parents=True)
        (root / "manifest.json").write_text("{ cut sho", encoding="utf-8")
        counts = measure(state)
        self.assertEqual(counts, {"the manifest reads": 0})
        self.assertFalse(check(load_contracts()["history"], counts).ok)

    def test_check_says_no_data_yet_for_a_store_never_filled(self) -> None:
        from compass.cli import contract_verdict
        from gw2api.cli import OK

        mark, line = contract_verdict("history", {}, "contract not checked: nothing counted yet", temp_root())
        self.assertEqual(mark, OK)
        self.assertIn("no data yet", line)


class TheGoldenQuestion(unittest.TestCase):
    def ask(self, state: Path):
        question = next(q for q in load_questions() if q.id == "ectoplasm-has-its-whole-history")
        self.assertEqual(question.needs, ("history",))
        settings = SimpleNamespace(storage=SimpleNamespace(state_directory=str(state)))
        return ASKERS[question.id]({"settings": settings})

    def test_it_is_answered_from_a_filled_store(self) -> None:
        state = temp_root() / "state"
        a_store(state / "market" / "history")
        ok, got, waiting = self.ask(state)
        self.assertTrue(ok, got)
        self.assertEqual(waiting, "")
        self.assertEqual(got, "yes: on 12 Oct 2012 from DataWars2 (buy 1,464, sell 1,499 copper), and on 23 Sep 2026 "
                              "from DataWars2 (buy 1,700, sell 1,800) and from GW2EI (buy 1,690, sell 1,790)")

    def test_it_waits_for_a_store_not_filled_or_a_tool_not_there_yet(self) -> None:
        state = temp_root() / "state"
        ok, got, waiting = self.ask(state)
        self.assertEqual((ok, waiting), (True, "the price history store is not filled on this PC yet "
                                                "(his run of history 1 fills it)"))
        a_store(state / "market" / "history", sources=("gw2ei",))
        ok, got, waiting = self.ask(state)
        self.assertEqual((ok, waiting), (True, "the DataWars2 pull has not reached Glob of Ectoplasm yet"))

    def test_it_fails_when_the_first_day_is_not_what_datawars2_gave(self) -> None:
        state = temp_root() / "state"
        store = a_store(state / "market" / "history")
        rows = ectoplasm_days()
        rows[0]["buy_price_max"] = 1465
        rows[0]["zz_one_more"] = 1                     # richer, so it replaces the first day's line
        store.write("daily", ECTO, "datawars2", datawars2.lines_from_rows(rows)[0], rows=len(rows))
        store.checkpoint()
        ok, got, _ = self.ask(state)
        self.assertFalse(ok)
        self.assertEqual(got, "on 2012-10-12 DataWars2's line says buy 1465, sell 1499")


if __name__ == "__main__":
    unittest.main()
