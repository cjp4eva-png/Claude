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
