"""The local server behind the Compass window: resident data, the item screen's routes."""

from __future__ import annotations

import datetime as _dt
import json
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

from compass.archive import SnapshotWriter
from compass.graph.loaders import MarketData
from compass.server import AppState, make_server
from compass.transactions import add_manual

from tests.compass_support import make_settings, temp_root
from tests.test_graph import NOW, build_world
from tests.test_series import write_prices


class ServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)                      # reference data + prices + depth under root/archive
        self.settings = make_settings(self.root)
        at = NOW - _dt.timedelta(minutes=2)
        writer = SnapshotWriter.start(self.root / "archive" / "market", "transactions", "t" * 32, at)
        writer.write_header({"kind": "transactions", "started_at": at.isoformat()})
        writer.write_rows([
            {"kind": "history_buy", "id": 1, "item_id": 1, "price": 200, "quantity": 100, "created": "2026-09-01T00:00:00+00:00",
             "purchased": "2026-09-01T01:00:00+00:00"},
            {"kind": "history_sell", "id": 2, "item_id": 1, "price": 400, "quantity": 20, "created": "2026-09-02T00:00:00+00:00",
             "purchased": "2026-09-02T01:00:00+00:00"},
            {"kind": "current_sell", "id": 3, "item_id": 1, "price": 450, "quantity": 30, "created": "2026-09-03T00:00:00+00:00"},
            {"kind": "area", "area": "current_sell", "observed": True},
        ])
        writer.finish({"records": 4, "new_history": 2})
        write_prices(self.root / "archive" / "market", NOW - _dt.timedelta(hours=3), {1: (280, 10, 390, 5)}, run="x")
        self.state = AppState(self.settings)
        self.state.series.fold(self.root / "archive" / "market" / "prices")
        self.state.load()
        self.server = make_server(self.settings, self.state, port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def get(self, path: str) -> tuple[int, dict]:  # type: ignore[type-arg]
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}") as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def post(self, path: str, body: dict) -> tuple[int, dict]:  # type: ignore[type-arg]
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_binds_to_this_computer_only_and_reports_its_state(self) -> None:
        self.assertEqual("127.0.0.1", self.server.server_address[0])
        status, body = self.get("/api/status")
        self.assertEqual(200, status)
        self.assertTrue(body["loaded"])
        self.assertEqual("ready", body["stage"])
        self.assertIn("prices_minutes", body["freshness"])

    def test_the_page_shell_and_its_files_are_served(self) -> None:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/item/1") as response:
            html = response.read().decode()
        self.assertIn("Buy orders and sell listings", html)
        self.assertNotIn("order book", html.lower())
        self.assertNotIn("FIFO", html)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/static/app.css") as response:
            css = response.read().decode()
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,6}\b", "no colour literal outside tokens.css")
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/static/app.js") as response:
            js = response.read().decode()
        self.assertNotRegex(js, r"#[0-9a-fA-F]{6}\b", "the script takes its colours from the tokens too")

    def test_search_lists_matches_and_marks_exact_names(self) -> None:
        status, body = self.get("/api/search?q=" + urllib.parse.quote("twin"))
        self.assertEqual(200, status)
        names = [(m["name"], m["exact"], m["id"]) for m in body["matches"]]
        self.assertEqual({("Twin", True, 10), ("Twin", True, 11)}, set(names), "both exact matches are listed; nothing is guessed")
        status, body = self.get("/api/search?q=quartz")
        self.assertEqual(["Quartz Crystal", "Charged Quartz Crystal"], [m["name"] for m in body["matches"]], "a name that starts with the text comes first")

    def test_the_item_screen_tiles_book_walk_and_trades(self) -> None:
        status, body = self.get("/api/item/1")
        self.assertEqual(200, status)
        self.assertEqual("Quartz Crystal", body["item"]["name"])
        tiles = body["tiles"]
        self.assertEqual({"buy": 300, "sell": 400, "wanted": 5000, "listed": 8000}, tiles["price"])
        self.assertIsNone(tiles["hold"], "no holdings recorded: the tile says so, never zero")
        self.assertEqual([1000, 3000, 5000], [r["running"] for r in body["book"]["buys"]])
        self.assertEqual(2, body["trades"]["count"])
        whats = [r["what"] for r in body["trades"]["rows"]]
        self.assertIn("Sell listing", whats)
        self.assertIn("Bought", whats)
        waiting = next(r for r in body["trades"]["rows"] if r["what"] == "Sell listing")
        self.assertIn("waiting", waiting["status"])
        summary = body["trades"]["summary"]
        self.assertEqual(100, summary["bought"]["units"])
        self.assertEqual(20, summary["sold"]["units"])
        self.assertGreater(summary["made"]["gold"], 0)
        self.assertEqual(20 * (400 - 340), summary["fees"]["on_sales"])
        status, body = self.get("/api/item/1/walk?qty=1500")
        self.assertEqual(1500, body["sell_now"]["filled"])
        self.assertEqual(399, body["list_at"]["price"])
        status, body = self.get("/api/item/999999")
        self.assertEqual(404, status)

    def test_history_keeps_the_recorder_and_gw2app_apart(self) -> None:
        status, body = self.get("/api/item/1/history?span=1d")
        self.assertEqual(200, status)
        self.assertEqual(2, len(body["recorder"]), "the world's own prices snapshot and the one written three hours earlier")
        self.assertEqual([], body["daily"])
        self.assertEqual([390, 400], [p["sell"] for p in body["recorder"]])

    def test_a_hand_recorded_trade_is_appended_and_shows_as_used(self) -> None:
        status, body = self.post("/api/ledger", {"item_id": 1, "kind": "left", "quantity": 10, "note": "Mystic Forge, clovers"})
        self.assertEqual(200, status, body)
        status, body = self.get("/api/item/1/trades?span=all")
        used = [r for r in body["rows"] if r["what"] == "Used"]
        self.assertEqual(1, len(used))
        self.assertIn("Mystic Forge, clovers", used[0]["status"])
        self.assertIn("not seen by the API", used[0]["status"])
        self.assertEqual(0, body["summary"]["holding"]["units"], "no holdings recorded in this world")
        status, body = self.post("/api/ledger", {"item_id": 1, "kind": "bought", "quantity": 5})
        self.assertEqual(400, status)
        self.assertIn("price per unit", body["error"])

    def test_a_request_before_the_data_is_loaded_says_loading(self) -> None:
        fresh = AppState(self.settings)
        server = make_server(self.settings, fresh, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/api/item/1")
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(request)
            self.assertEqual(503, caught.exception.code)
        finally:
            server.shutdown()
            server.server_close()

    def test_new_snapshots_are_picked_up_without_a_restart(self) -> None:
        before = self.state.loaded_at
        self.assertFalse(self.state.refresh_if_changed(), "nothing changed: nothing reloaded")
        add_manual(self.state.manual_path, item_id=1, kind="arrived", quantity=3, unit_price=None,
                   when=_dt.datetime(2026, 9, 5, tzinfo=_dt.timezone.utc))
        self.assertTrue(self.state.refresh_if_changed())
        self.assertNotEqual(before, self.state.loaded_at)


class FreshnessTests(unittest.TestCase):
    def test_depth_ages_are_known_before_any_book_is_read(self) -> None:
        root = temp_root()
        build_world(root)
        market = MarketData.load(root / "archive")
        ages = market.ages(NOW)
        self.assertAlmostEqual(40.0, ages["listings_minutes"], places=1)
        self.assertAlmostEqual(3.0, ages["prices_minutes"], places=1)


if __name__ == "__main__":
    unittest.main()
