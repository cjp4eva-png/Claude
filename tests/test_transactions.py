"""The account's own trading-post transactions: fetched, recorded, read back."""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from gw2api.testing import Stub

from compass.archive import SnapshotWriter, read_snapshot
from compass.market import MarketRecorder
from compass.transactions import Ledger, add_manual, current_fingerprint, fetch_transactions, prune_known, read_manual
from compass.watchlist import Watchlist

from tests.compass_support import make_settings, temp_root
from tests.support import BUILD_ID, make_client

T0 = "2026-09-08T10:00:00+00:00"
T1 = "2026-09-09T10:00:00+00:00"


def history(kind: str, *ids: int) -> list[dict]:  # type: ignore[type-arg]
    return [{"id": i, "item_id": 19721, "price": 2000 + i, "quantity": 10, "created": T0, "purchased": T1} for i in ids]


class TransactionsBase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.client, self.transport, self.clock = make_client(api_key="0123-4567-89AB-SECRET", build_id=BUILD_ID)
        self.settings = make_settings(self.root)
        self.transport.respond("/v2/tokeninfo", body={"id": "x", "name": "k", "permissions":
                               ["account", "inventories", "characters", "tradingpost"]}, times=50)
        self.buys = {0: history("history_buy", 3, 2), 1: history("history_buy", 1)}       # newest first, two pages
        self.sells = {0: history("history_sell", 9)}
        self.current_buys = [{"id": 50, "item_id": 19721, "price": 1900, "quantity": 100, "created": T1}]
        self.current_sells = [{"id": 60, "item_id": 19721, "price": 2300, "quantity": 40, "created": T1}]
        self.delivery = {"coins": 1234, "items": [{"id": 19721, "count": 7}]}

        def pages(table):  # type: ignore[no-untyped-def]
            def handler(call):  # type: ignore[no-untyped-def]
                page = int(call.params.get("page", ["0"])[0])
                return Stub(body=table.get(page, []), headers={"X-Page-Total": str(len(table)), "X-Result-Total": "3"})
            return handler

        self.transport.handle("/v2/commerce/transactions/history/buys", pages(self.buys))
        self.transport.handle("/v2/commerce/transactions/history/sells", pages(self.sells))
        self.transport.handle("/v2/commerce/transactions/current/buys", lambda c: Stub(body=self.current_buys, headers={"X-Page-Total": "1"}))
        self.fail_sells = False
        self.transport.handle("/v2/commerce/transactions/current/sells",
                              lambda c: Stub(status=500, body={"text": "boom"}) if self.fail_sells
                              else Stub(body=self.current_sells, headers={"X-Page-Total": "1"}))
        self.transport.handle("/v2/commerce/delivery", lambda c: Stub(body=self.delivery))

    def recorder(self) -> MarketRecorder:
        return MarketRecorder(self.client, self.settings, watchlist=Watchlist(self.root / "config" / "watchlist.json"), clock=self.clock)

    def snapshots(self) -> list[Path]:
        root = Path(self.settings.storage.directory) / "market" / "transactions"
        return sorted(p for p in root.rglob("*.jsonl*") if p.is_file()) if root.exists() else []


class FetchTests(TransactionsBase):
    def test_history_pages_stop_at_the_first_page_with_nothing_new(self) -> None:
        rows, newly, problems = fetch_transactions(self.client, known={})
        self.assertEqual([], problems)
        self.assertEqual({"1", "2", "3"}, set(newly["history_buy"]))
        self.assertEqual({"9"}, set(newly["history_sell"]))
        self.assertEqual(2, len(self.transport.calls_to("history/buys")), "both pages were new")
        self.transport.reset()
        rows, newly, problems = fetch_transactions(self.client, known={"history_buy": {"1": T1, "2": T1, "3": T1}, "history_sell": {"9": T1}})
        self.assertEqual({}, newly)
        self.assertEqual(1, len(self.transport.calls_to("history/buys")), "the first page held nothing new: stop")
        kinds = [r["kind"] for r in rows]
        self.assertIn("current_buy", kinds)
        self.assertIn("current_sell", kinds)
        self.assertIn("delivery", kinds)
        self.assertEqual(1234, next(r["coins"] for r in rows if r["kind"] == "delivery_coins"))
        self.assertTrue(all(r.get("observed") for r in rows if r["kind"] == "area"))

    def test_a_failing_area_is_marked_not_read_not_empty(self) -> None:
        self.fail_sells = True
        rows, newly, problems = fetch_transactions(self.client, known={})
        self.assertEqual(1, len(problems))
        area = next(r for r in rows if r["kind"] == "area" and r["area"] == "current_sell")
        self.assertFalse(area["observed"])
        self.assertTrue(any(r["kind"] == "current_buy" for r in rows), "the other areas still came through")

    def test_prune_and_fingerprint(self) -> None:
        now = _dt.datetime(2026, 10, 25, tzinfo=_dt.timezone.utc)      # 100 days back is 2026-07-17
        kept = prune_known({"history_buy": {"1": T1, "2": "2026-01-01T00:00:00+00:00"}}, now)
        self.assertEqual({"1"}, set(kept["history_buy"]))
        a = current_fingerprint([{"kind": "current_buy", "id": 1, "item_id": 2, "price": 3, "quantity": 4}, {"kind": "history_buy", "id": 9}])
        b = current_fingerprint([{"kind": "current_buy", "id": 1, "item_id": 2, "price": 3, "quantity": 5}])
        self.assertNotEqual(a, b)
        self.assertEqual(a, current_fingerprint([{"kind": "current_buy", "id": 1, "item_id": 2, "price": 3, "quantity": 4}]),
                         "history rows do not enter the open-orders fingerprint")


class RecorderJobTests(TransactionsBase):
    def test_new_rows_are_written_once_and_a_quiet_run_writes_nothing(self) -> None:
        recorder = self.recorder()
        run = recorder.run_job(recorder.jobs["transactions"])
        self.assertTrue(run.ok, run.error)
        self.assertEqual(1, len(self.snapshots()))
        header, rows, trailer = read_snapshot(self.snapshots()[0])
        self.assertEqual("transactions", header["kind"])
        self.assertEqual(4, trailer["new_history"])
        self.assertTrue(trailer["complete"])
        self.clock.advance(seconds=600)
        again = recorder.run_job(recorder.jobs["transactions"])
        self.assertTrue(again.ok)
        self.assertEqual(0, again.records)
        self.assertEqual(1, len(self.snapshots()), "nothing new, nothing changed: no file")
        self.current_sells.append({"id": 61, "item_id": 19721, "price": 2400, "quantity": 5, "created": T1})
        self.clock.advance(seconds=600)
        recorder.run_job(recorder.jobs["transactions"])
        self.assertEqual(2, len(self.snapshots()), "an open order changed: the state is snapshotted")
        header, rows, trailer = read_snapshot(self.snapshots()[1])
        self.assertEqual(0, trailer["new_history"])
        self.assertEqual(0, sum(1 for r in rows if r["kind"].startswith("history_")), "history rows are never written twice")
        known = json.loads((recorder.state_dir / "transactions-known.json").read_text(encoding="utf-8"))
        self.assertEqual({"1", "2", "3"}, set(known["history_buy"]))

    def test_the_job_survives_a_restart_without_rewriting_history(self) -> None:
        self.recorder().run_job(self.recorder().jobs["transactions"])
        self.clock.advance(seconds=600)
        fresh = self.recorder()
        run = fresh.run_job(fresh.jobs["transactions"])
        self.assertEqual(0, run.records)
        self.assertEqual(1, len(self.snapshots()))

    def test_ids_never_reach_the_log(self) -> None:
        import logging
        records: list[str] = []

        class Catch(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                records.append(record.getMessage())

        logger = logging.getLogger("gw2api.market")
        handler = Catch()
        logger.addHandler(handler)
        # The line this test is about is an INFO one, and a logger nobody has
        # configured sits at WARNING: without this the test caught nothing at
        # all and then asserted that nothing contained an id, which it always
        # did (found while running the suite for block 11).
        was = logger.level
        logger.setLevel(logging.INFO)
        try:
            recorder = self.recorder()
            recorder.run_job(recorder.jobs["transactions"])
        finally:
            logger.removeHandler(handler)
            logger.setLevel(was)
        text = "\n".join(records)
        self.assertIn("transactions", text)
        for forbidden in ("id=1", "id=2", "id=3", "id=9", "id=50", "id=60"):
            self.assertNotIn(forbidden, text)


class LedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.archive = self.root / "archive" / "market"
        self.now = _dt.datetime(2026, 9, 10, 12, 0, tzinfo=_dt.timezone.utc)

    def write(self, rows, minutes, run):  # type: ignore[no-untyped-def]
        at = self.now + _dt.timedelta(minutes=minutes)
        writer = SnapshotWriter.start(self.archive, "transactions", run * 32, at)
        writer.write_header({"kind": "transactions", "started_at": at.isoformat()})
        writer.write_rows(rows)
        return writer.finish({"records": len(rows), "new_history": 0})

    def test_history_is_deduplicated_across_snapshots_and_current_comes_from_the_latest(self) -> None:
        self.write([{"kind": "history_buy", "id": 1, "item_id": 5, "price": 100, "quantity": 3, "created": T0, "purchased": T1},
                    {"kind": "current_sell", "id": 7, "item_id": 5, "price": 200, "quantity": 2, "created": T1},
                    {"kind": "area", "area": "current_sell", "observed": True}], 0, "a")
        self.write([{"kind": "history_buy", "id": 1, "item_id": 5, "price": 100, "quantity": 3, "created": T0, "purchased": T1},
                    {"kind": "history_sell", "id": 2, "item_id": 5, "price": 300, "quantity": 1, "created": T1, "purchased": T1},
                    {"kind": "delivery", "item_id": 5, "quantity": 4}, {"kind": "delivery_coins", "coins": 10},
                    {"kind": "area", "area": "current_sell", "observed": False, "error": "500"},
                    {"kind": "area", "area": "delivery", "observed": True}], 10, "b")
        ledger = Ledger.load(self.root / "archive")
        self.assertTrue(ledger.loaded)
        self.assertEqual(2, ledger.snapshots)
        self.assertEqual(2, len(ledger.transactions(5)), "the repeated buy counts once")
        self.assertEqual(0, ledger.listed(5), "the latest snapshot had no current rows: the older state is not carried forward")
        self.assertFalse(ledger.area_observed("current_sell"))
        self.assertEqual(4, ledger.in_delivery(5))
        self.assertEqual(10, ledger.delivery_coins)
        self.assertIn("recorded since 2026-09-10", ledger.since_text())

    def test_manual_entries_are_appended_and_folded_in(self) -> None:
        path = self.root / "state" / "ledger" / "manual.jsonl"
        when = _dt.datetime(2026, 9, 9, 15, 0, tzinfo=_dt.timezone.utc)
        add_manual(path, item_id=5, kind="bought", quantity=10, unit_price=250, when=when, note="player trade")
        with self.assertRaises(ValueError):
            add_manual(path, item_id=5, kind="stole", quantity=1, unit_price=1, when=when)
        with self.assertRaises(ValueError):
            add_manual(path, item_id=5, kind="left", quantity=0, unit_price=None, when=when)
        entries = read_manual(path)
        self.assertEqual(1, len(entries))
        self.assertEqual("bought", entries[0].manual_kind)
        self.assertTrue(entries[0].is_buy)
        ledger = Ledger.load(self.root / "archive", path)
        self.assertEqual(1, len(ledger.transactions(5)))
        self.assertEqual("manual", ledger.transactions(5)[0].source)
        self.assertFalse(ledger.loaded, "manual entries alone do not mean the recorder has run")


if __name__ == "__main__":
    unittest.main()
