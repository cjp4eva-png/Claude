"""The My position tab: cost of what you hold, where they are, committed and free."""

from __future__ import annotations

import datetime as _dt
import json
import threading
import unittest
import urllib.request

from compass.account import AccountState, AreaStatus, Character, Holding
from compass.graph import Graph
from compass.position import CostBasis, fifo
from compass.server import AppState, item_payload, make_server, position_payload
from compass.transactions import Ledger, Transaction

from tests.compass_support import make_settings, temp_root
from tests.test_graph import NOW, build_world

T = "2026-09-10T08:00:00+00:00"


def account_with(holdings: dict[str, int], *, characters: list[str], unread: list[str] = ()) -> AccountState:
    state = AccountState()
    holding = Holding()
    for place, count in holdings.items():
        holding.total += count
        holding.by_location[place] = count
    state.holdings[1] = holding
    state.characters = [Character(name, 80, "Warrior", {}, frozenset()) for name in characters]
    for area in ("materials", "bank", "shared", "characters"):
        state.areas[area] = AreaStatus(area, True, at=T)
    for name in characters:
        state.areas[f"character:{name}"] = AreaStatus(f"character:{name}", name not in unread, at=T,
                                                      last_observed=None if name not in unread else "2026-09-09T20:00:00+00:00")
    state.holdings_at = T
    state.account_at = T
    return state


class PositionTabTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)

    def test_where_they_are_lists_every_place_that_can_hold_it(self) -> None:
        names = [f"Char{i}" for i in range(1, 9)]
        account = account_with({"materials": 250, "Char1": 40, "Char2": 30, "Char3": 20, "Char4": 10, "Char5": 5, "Char6": 4, "Char7": 3,
                                "bank": 100, "shared": 1}, characters=names, unread=["Char8"])
        graph = Graph(self.ref, self.market, account=account)
        ledger = Ledger()
        basis = fifo([], held_now=463)
        p = position_payload(graph, ledger, self.ref.items[1], basis, holdback=None, material_ids={1}, now=NOW)
        places = [(pl["place"], pl["count"]) for pl in p["places"]]
        self.assertEqual(("material storage", 250), places[0])
        self.assertEqual([("Char1", 40), ("Char2", 30), ("Char3", 20), ("Char4", 10), ("Char5", 5), ("Char6", 4), ("Char7", 3)], places[1:8],
                         "characters holding some, largest first")
        self.assertEqual(("bank", 100), places[8])
        self.assertEqual(("shared inventory slots", 1), places[9])
        self.assertEqual(("0 other characters checked, none holding any", 0), places[10])
        self.assertEqual(("Char8", None), places[11])
        self.assertIn("not recorded since", p["places"][11]["note"])
        self.assertEqual(("on the trading post, listed to sell", None), places[12], "no trading post history yet: said in place")
        self.assertEqual(463, p["total"])
        # With no plans worked out there is no safe-to-sell count at all: a count
        # nothing has claimed against is everything he holds, and that is not what
        # the words mean (block 7, section 4).
        self.assertIsNone(p["committed"]["safe_to_sell"])
        self.assertEqual("your projects have not been planned yet, so there is no count yet",
                         p["committed"]["safe_note"])
        self.assertEqual("your projects have not been planned yet", p["committed"]["reserved_note"],
                         "with no plans worked out, the screen says so rather than showing a zero "
                         "that would make a sale look safe")
        self.assertTrue(all(pl.get("kind") == "character" for pl in p["places"][1:8]))

    def a_world(self):
        """One item, held in a few places, with nothing reserved yet."""
        account = account_with({"materials": 250, "bank": 100}, characters=["Char1"])
        graph = Graph(self.ref, self.market, account=account)
        item = self.ref.items[1]
        return graph, Ledger(), item, fifo([], held_now=350)

    def test_what_the_projects_hold_is_named_and_taken_off_safe_to_sell(self) -> None:
        from compass.projects import Claim, Reservations
        graph, ledger, item, basis = self.a_world()
        reservations = Reservations(order=["Aurora"])
        reservations.add(Claim("Aurora", item.id, item.name, 40))
        p = position_payload(graph, ledger, item, basis, holdback=None,
                             reservations=reservations, material_ids=set(), now=NOW)
        committed = p["committed"]
        self.assertEqual(40, committed["reserved"])
        self.assertEqual([{"project": "Aurora", "units": 40, "pinned": False}], committed["reserved_names"])
        self.assertIn("40 to Aurora", committed["reserved_note"])
        self.assertEqual(310, committed["safe_to_sell"], "what a plan is holding is not safe to sell")

    def test_nothing_wanting_it_says_so_rather_than_leaving_a_blank(self) -> None:
        from compass.projects import Reservations
        graph, ledger, item, basis = self.a_world()
        p = position_payload(graph, ledger, item, basis, holdback=None,
                             reservations=Reservations(), material_ids=set(), now=NOW)
        self.assertEqual("no project needs this", p["committed"]["reserved_note"])
        self.assertEqual(0, p["committed"]["reserved"])
        self.assertEqual(350, p["committed"]["safe_to_sell"])

    def test_a_non_material_has_no_material_storage_line_and_zero_places_still_show(self) -> None:
        account = account_with({"bank": 3}, characters=["Solo"])
        graph = Graph(self.ref, self.market, account=account)
        p = position_payload(graph, Ledger(), self.ref.items[1], CostBasis(), holdback=None, material_ids=set(), now=NOW)
        names = [pl["place"] for pl in p["places"]]
        self.assertNotIn("material storage", names)
        self.assertEqual(("shared inventory slots", 0), (p["places"][1]["place"], p["places"][1]["count"]), "zero is shown, not dropped")
        self.assertEqual("1 other character checked, none holding any", p["places"][2]["place"])

    def test_cost_of_what_you_hold_and_the_holdback(self) -> None:
        account = account_with({"materials": 120}, characters=["Solo"])
        graph = Graph(self.ref, self.market, account=account)
        buys = [Transaction("history_buy", 1, 100, 200, _dt.datetime(2026, 9, 1, tzinfo=_dt.timezone.utc), "api", key="a")]
        ledger = Ledger()
        ledger.history[1] = buys
        ledger.snapshots = 1
        ledger.recorded_since = "2026-09-10T00:00:00+00:00"
        basis = fifo(buys, held_now=120)
        p = position_payload(graph, ledger, self.ref.items[1], basis, holdback={"units": 50, "note": "for a legendary"}, material_ids={1}, now=NOW)
        cost = p["cost"]
        self.assertEqual((100, 120, 20), (cost["tracked"], cost["held"], cost["unpriced"]))
        self.assertEqual(200, cost["average"])
        self.assertEqual(20000, cost["total_paid"])
        self.assertGreaterEqual(cost["break_even"], 236, "the listing that returns 200 after the 15% fee")
        self.assertEqual("2026-09-10", cost["recorded_since"])
        self.assertEqual(50, p["committed"]["held_back"])
        self.assertIsNone(p["committed"]["safe_to_sell"], "no plan has been worked out, so no count")
        view = item_payload(graph, ledger, AppState(make_settings(self.root)).series, self.ref.items[1], quantity=None, now=NOW,
                            holdback={"units": 50}, material_ids={1})
        self.assertEqual(70, view["walk"]["quantity"],
                         "the quantity box still starts from what he holds less his holdback")
        self.assertIsNone(view["safe_to_sell"])

    def test_the_holdback_is_set_through_the_server_and_kept(self) -> None:
        settings = make_settings(self.root)
        state = AppState(settings)
        state.load()
        server = make_server(settings, state, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            from tests.compass_support import page_headers

            request = urllib.request.Request(f"http://127.0.0.1:{port}/api/holdback", data=json.dumps({"item_id": 1, "units": 25, "note": "keep"}).encode(),
                                             headers=page_headers(state, port), method="POST")
            with urllib.request.urlopen(request) as response:
                body = json.loads(response.read())
            self.assertEqual(25, body["holdback"]["units"])
            self.assertEqual(25, state.holdbacks()["1"]["units"])
            self.assertEqual(0, AppState(settings).set_holdback(1, 0, "")["units"], "zero removes the entry")
            self.assertNotIn("1", state.holdbacks())
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
