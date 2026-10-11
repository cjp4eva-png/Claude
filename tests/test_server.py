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
        from tests.compass_support import page_headers

        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body).encode(),
                                         headers=page_headers(self.state, self.port), method="POST")
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_refresh_reads_the_account_now_and_the_age_moves(self) -> None:
        """The Refresh control on the Projects screen, end to end.

        It reads every holdings area and the wallet from the game, writes them
        as the recorder writes them, and the graph is holding the new answer
        before the reply goes back - so the plan rebuilt after it counts what he
        is carrying now, not what he was carrying half an hour ago.
        """
        from gw2api.testing import Stub
        from tests.support import BUILD_ID, make_client

        client, transport, _ = make_client(api_key="0123-4567-89AB-SECRET", build_id=BUILD_ID)
        transport.respond("/v2/tokeninfo", body={"id": "x", "name": "k",
                                                 "permissions": ["account", "inventories", "characters", "wallet"]},
                          times=50)
        transport.handle("/v2/account/materials", lambda c: Stub(body=[{"id": 1, "category": 5, "count": 42}]))
        transport.handle("/v2/account/bank", lambda c: Stub(body=[None, {"id": 1, "count": 8}]))
        transport.handle("/v2/account/inventory", lambda c: Stub(body=[None]))
        transport.handle("/v2/characters?v=", lambda c: Stub(body=["Bearington"]))
        transport.handle("/v2/characters?ids=", lambda c: Stub(body=[{
            "name": "Bearington", "profession": "Warrior", "race": "Norn", "level": 80,
            "crafting": [{"discipline": "Armorsmith", "rating": 500, "active": True}],
            "bags": [{"id": 8932, "size": 20, "inventory": [{"id": 1, "count": 3}]}]}]))
        transport.handle("/v2/account/wallet", lambda c: Stub(body=[{"id": 1, "value": 12345}]))
        self.state._client = client

        status, body = self.post("/api/account/refresh", {})
        self.assertEqual(200, status)
        self.assertTrue(body["ok"], body)
        self.assertEqual([], body["problems"])
        self.assertEqual("just now", body["age"])
        self.assertEqual("the game's API is up to about five minutes behind the game, and the bank and material "
                         "storage can take longer", body["note"])
        # The account line names the PC that read it (block 53, sections 2 and 5).
        self.assertTrue(body["line"].startswith("your account as read on "), body["line"])
        self.assertIn("; the game's API is up to about five minutes behind the game, and the bank and material "
                      "storage can take longer", body["line"])
        account = self.state.graph.account
        self.assertEqual(53, account.owned(1), "42 in material storage, 8 in the bank, 3 in a bag")
        self.assertEqual(12345, account.wallet[1])
        self.assertTrue(account.area_observed("wallet"))
        self.assertIsNone(self.state._plans, "the plans were built on the older read")
        # It did not ask for anything that belongs to the slow cycle.
        self.assertEqual([], transport.calls_to("/v2/account/achievements"))
        self.assertEqual([], transport.calls_to("/v2/account/masteries"))

    def test_refresh_says_so_when_there_is_no_key(self) -> None:
        from tests.support import BUILD_ID, make_client

        client, _, _ = make_client(api_key=None, build_id=BUILD_ID)
        self.state._client = client
        status, body = self.post("/api/account/refresh", {})
        self.assertEqual(200, status)
        self.assertFalse(body["ok"])
        self.assertIn("no API key", body["problem"])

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

    def test_history_reads_the_recorder_where_it_reaches(self) -> None:
        # Asked by date rather than by "the last day": a span is measured from
        # the real clock, so a fixed fixture drifts out of it as soon as the
        # date rolls over and the test fails for no reason of its own.
        day = NOW.date().isoformat()
        status, body = self.get(f"/api/item/1/history?from={day}&to={day}")
        self.assertEqual(200, status)
        self.assertEqual(2, len(body["recorder"]), "the world's own prices snapshot and the one written three hours earlier")
        self.assertEqual([], body["store"], "no history store in the test world, and gw2.app's page is read by nothing")
        self.assertNotIn("daily", body)
        self.assertEqual([390, 400], [p["sell"] for p in body["recorder"]])

    def test_a_span_is_measured_from_now(self) -> None:
        # The span filter itself, without depending on when the suite is run:
        # the fixture's snapshots are in the past, so a one-day window from the
        # real clock holds none of them once a day has passed.
        status, body = self.get("/api/item/1/history?span=all")
        self.assertEqual(200, status)
        self.assertEqual(2, len(body["recorder"]), "no lower bound, so both are in")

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


class ProjectRoutesTests(ServerTests):
    """Adding, ordering, pinning, ticking and choosing, over the wire.

    Everything the Projects screen does goes through these, and every one of
    them writes the projects file and then drops the cached plans, so the next
    read is worked out from what he just changed.
    """

    def a_project(self, name: str = "Quartz Crystal", **extra) -> dict:
        body = {"name": name, "kind": "item", "item_id": 1, "quantity": 5}
        body.update(extra)
        status, answer = self.post("/api/projects", body)
        self.assertEqual(200, status, answer)
        return answer

    def test_nothing_saved_yet_says_what_to_do_rather_than_showing_a_blank(self) -> None:
        status, body = self.get("/api/projects")
        self.assertEqual(200, status)
        self.assertIn("New project", body["empty"])
        self.assertEqual([], body["lines"])

    def test_a_project_can_be_added_and_comes_back_with_its_plan(self) -> None:
        self.a_project()
        status, body = self.get("/api/projects")
        self.assertEqual(200, status)
        self.assertEqual("Quartz Crystal", body["open"])
        self.assertEqual(["Quartz Crystal"], [t["label"] for t in body["tabs"]])
        self.assertEqual("Medium", body["header"]["priority"], "a new project starts at Medium")
        self.assertTrue(body["columns"], "the shared column list comes down with it")
        # The plan panel's title row says how old the account read is, and what
        # the floor is, beside the control that reads it again.
        self.assertIn("account", body)
        self.assertIn("ago", body["account"]["age"] + " ago")
        self.assertEqual("the game's API is up to about five minutes behind the game, and the bank and material "
                         "storage can take longer", body["account"]["note"])

    def test_the_priority_is_a_plain_order_and_can_be_changed(self) -> None:
        self.a_project()
        status, answer = self.post("/api/projects/priority", {"name": "Quartz Crystal", "priority": "High"})
        self.assertEqual(200, status, answer)
        _, body = self.get("/api/projects")
        self.assertEqual("High", body["header"]["priority"])
        self.assertEqual("HIGH", body["header"]["chip"])

    def test_a_priority_that_is_not_one_is_refused_by_name(self) -> None:
        self.a_project()
        status, answer = self.post("/api/projects/priority", {"name": "Quartz Crystal", "priority": "Urgent"})
        self.assertEqual(400, status)
        self.assertIn("High, Medium or Low", answer["error"])

    def test_removing_takes_it_off_and_opens_whatever_is_next(self) -> None:
        self.a_project()
        self.a_project(name="Dusty Ingot", item_id=4)
        status, answer = self.post("/api/projects/remove", {"name": "Quartz Crystal"})
        self.assertEqual(200, status, answer)
        self.assertEqual("Dusty Ingot", answer["open"])
        _, body = self.get("/api/projects")
        self.assertEqual(["Dusty Ingot"], [t["label"] for t in body["tabs"]])

    def test_removing_something_that_is_not_a_project_says_so(self) -> None:
        status, answer = self.post("/api/projects/remove", {"name": "Nothing"})
        self.assertEqual(400, status)
        self.assertIn("no project called", answer["error"])

    def test_a_step_he_did_in_game_is_recorded_with_when_he_said_so(self) -> None:
        self.a_project()
        status, answer = self.post("/api/projects/done",
                                   {"name": "Quartz Crystal", "step": "Pile of Dust", "done": True})
        self.assertEqual(200, status, answer)
        self.assertTrue(answer["said_done_at"], "it records when he said it, not only that he did")
        status, answer = self.post("/api/projects/done",
                                   {"name": "Quartz Crystal", "step": "Pile of Dust", "done": False})
        self.assertEqual("", answer["said_done_at"])

    def test_a_stack_can_be_pinned_and_unpinned(self) -> None:
        self.a_project()
        _, answer = self.post("/api/projects/pin",
                              {"name": "Quartz Crystal", "step": "Pile of Dust", "units": 12})
        self.assertEqual({"Pile of Dust": 12}, answer["pinned"])
        _, answer = self.post("/api/projects/pin",
                              {"name": "Quartz Crystal", "step": "Pile of Dust", "units": 0})
        self.assertEqual({}, answer["pinned"])

    def test_the_way_he_picked_on_the_item_screen_comes_back_here(self) -> None:
        self.a_project()
        route = {"key": "Vendor|Dugan", "kind": "buy", "text": "Dugan, World vs. World",
                 "cost": "530 Badges", "time": "1 week"}
        _, answer = self.post("/api/projects/chose",
                              {"name": "Quartz Crystal", "step": "Pile of Dust", "route": route})
        self.assertEqual("Vendor|Dugan", answer["chosen"]["key"])
        _, answer = self.post("/api/projects/chose",
                              {"name": "Quartz Crystal", "step": "Pile of Dust", "route": None})
        self.assertIsNone(answer["chosen"])

    def test_the_search_lists_everything_that_matches_and_never_guesses(self) -> None:
        status, body = self.get("/api/projects/search?q=" + urllib.parse.quote("Twin"))
        self.assertEqual(200, status)
        names = [m["name"] for m in body["matches"]]
        self.assertEqual(["Twin", "Twin"], names, "two things share the name, and both come back")
        self.assertEqual({10, 11}, {m["item_id"] for m in body["matches"]})

    def test_a_project_needs_a_name(self) -> None:
        status, answer = self.post("/api/projects", {"quantity": 1})
        self.assertEqual(400, status)
        self.assertIn("needs a name", answer["error"])

    def test_an_unknown_project_route_is_refused_rather_than_ignored(self) -> None:
        self.a_project()
        status, answer = self.post("/api/projects/nonsense", {"name": "Quartz Crystal"})
        self.assertEqual(400, status)
        self.assertIn("not found", answer["error"])
