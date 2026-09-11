"""The Get more tab: the cost engine's routes for obtaining more of an item."""

from __future__ import annotations

import unittest
from unittest import mock

from compass.account import AccountState, AreaStatus, Holding
from compass.graph import Graph
from compass.graph.model import Step
from compass.server import (
    AppState,
    _rank_route,
    _route_row,
    _step_node,
    getmore_payload,
    item_payload_quantity,
)

from tests.compass_support import make_settings, temp_root
from tests.test_graph import build_world


def account_holding(item_id: int, count: int) -> AccountState:
    state = AccountState()
    holding = Holding()
    holding.total = count
    holding.by_location["bank"] = count
    state.holdings[item_id] = holding
    for area in ("materials", "bank", "shared", "characters"):
        state.areas[area] = AreaStatus(area, True, at="2026-09-10T08:00:00+00:00")
    state.holdings_at = "2026-09-10T08:00:00+00:00"
    return state


class RouteRowTests(unittest.TestCase):
    def test_a_blocked_route_says_why_and_is_never_hidden(self) -> None:
        step = Step("vendor_buy", 1, "Quartz Crystal", 50, 186748, "curated", "buy 50x from the vendor",
                    blocked="only available during the festival Halloween")
        row = _route_row(step, yields=500000)
        self.assertEqual("Vendor", row["label"])
        self.assertEqual("only available during the festival Halloween", row["note"])
        self.assertFalse(row["losing"], "blocked wins: one reason, the real one")

    def test_buying_on_the_trading_post_is_never_red(self) -> None:
        # The 15% fee puts nearly every buy above what the same units fetch back.
        # That is the fee, not a bad road, and it must not colour the row.
        step = Step("tp_buy", 1, "Quartz Crystal", 250, 569796, "confirmed", "bought up the sell listings")
        row = _route_row(step, yields=483545)
        self.assertFalse(row["losing"])
        self.assertEqual("confirmed, from ArenaNet's own data", row["note"])

    def test_a_route_that_eats_more_than_it_gives_back_is_red(self) -> None:
        # A forge promotion swallowing materials worth 10g to make something worth 6g.
        step = Step("forge", 1, "Quartz Crystal", 1, 0, "curated", "Mystic Forge 1x", opportunity=100000)
        row = _route_row(step, yields=60000)
        self.assertTrue(row["losing"])
        self.assertIn("loses money against what it uses up", row["note"])
        self.assertIn("of yours in", row["note"])

    def test_a_route_that_gives_back_more_than_it_eats_is_not_red(self) -> None:
        step = Step("salvage", 1, "Quartz Crystal", 250, 525822, "estimated", "salvage it", opportunity=2313,
                    recovered=45763)
        self.assertFalse(_route_row(step, yields=483545)["losing"],
                         "gold spent is not one of the route's own inputs")

    def test_gold_alone_never_makes_a_route_red(self) -> None:
        step = Step("open", 1, "Quartz Crystal", 250, 9999999, "estimated", "open containers")
        self.assertFalse(_route_row(step, yields=1)["losing"], "nothing of the owner's is used up")

    def test_the_note_carries_the_confidence_and_its_source(self) -> None:
        step = Step("salvage", 1, "Piece of Rare Unidentified Gear", 284, 525822, "estimated",
                    "salvage 284x with the Silver-Fed Salvage-o-Matic: about 0.881 per salvage (251,308 recorded salvages)")
        self.assertEqual("estimated, from 251,308 recorded salvages", _route_row(step, yields=999999)["note"])

    def test_true_cost_is_gold_plus_what_is_used_up_less_what_comes_back(self) -> None:
        step = Step("forge", 1, "Eternity", 1, 100, "curated", "", opportunity=30, recovered=10)
        self.assertEqual(120, _route_row(step, yields=None)["true_cost"])

    def test_routes_rank_workable_and_cheapest_first(self) -> None:
        rows = [_route_row(s, yields=None) for s in (
            Step("open", 1, "b", 1, 900, "estimated", ""),
            Step("tp_buy", 1, "a", 1, 500, "confirmed", ""),
            Step("forge", 1, "c", 1, None, "unknown", ""),
            Step("vendor_buy", 1, "d", 1, 100, "curated", "", blocked="festival only"),
        )]
        self.assertEqual(["a", "b", "d", "c"], [r["name"] for r in sorted(rows, key=_rank_route)])

    def test_a_step_carries_its_waypoint_code_its_crafter_and_its_legs(self) -> None:
        child = Step("tp_buy", 2, "Mithril Ore", 10, 50, "confirmed", "")
        step = Step("craft", 1, "Dusty Sword", 1, 500, "confirmed", "craft it", children=[child],
                    crafter="Esclavomula (Weaponsmith 400)", where="Lion's Arch [&BDAEAAA=]")
        node = _step_node(step)
        self.assertEqual("Craft", node["label"])
        self.assertEqual("[&BDAEAAA=]", node["waypoint"])
        self.assertEqual("Esclavomula (Weaponsmith 400)", node["crafter"])
        self.assertEqual(["Mithril Ore"], [c["name"] for c in node["children"]])


class GetMorePayloadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)

    def test_the_units_already_held_are_not_set_against_the_need(self) -> None:
        graph = Graph(self.ref, self.market, account=account_holding(1, 5000))
        payload = getmore_payload(graph, self.ref.items[1], 250)
        self.assertNotEqual("owned", payload["cheapest"]["kind"],
                            "the tab asks how to get more, so the shelf is treated as empty")
        self.assertEqual(5000, payload["held"], "what is held is still reported")
        self.assertEqual(250, payload["quantity"])
        self.assertIsNotNone(payload["cheapest"]["true_cost"])

    def test_the_cheapest_route_carries_its_steps_and_how_well_it_is_known(self) -> None:
        graph = Graph(self.ref, self.market)
        payload = getmore_payload(graph, self.ref.items[1], 100)
        cheapest = payload["cheapest"]
        self.assertEqual("Buy", cheapest["label"])
        self.assertTrue(cheapest["steps"])
        self.assertIn("confirmed", cheapest["source"])
        self.assertIn(payload["fastest"]["same"], (True, False))

    def test_an_item_with_no_route_says_so_rather_than_guessing(self) -> None:
        graph = Graph(self.ref, self.market)
        item = next(i for i in self.ref.items.values() if i.name == "Charged Quartz Crystal")
        payload = getmore_payload(graph, item, 1)
        self.assertIn(payload["cheapest"]["kind"], ("unknown", "craft", "forge", "vendor_buy"))
        if payload["cheapest"]["kind"] == "unknown":
            self.assertIsNone(payload["cheapest"]["true_cost"])


class QuantityDefaultTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.settings = make_settings(self.root)

    def test_one_when_none_is_held_and_the_safe_count_otherwise(self) -> None:
        state = AppState(self.settings)
        graph = Graph(self.ref, self.market)
        self.assertEqual(1, item_payload_quantity(graph, state, self.ref.items[1]), "none held: one")
        held = Graph(self.ref, self.market, account=account_holding(1, 3365))
        self.assertEqual(3365, item_payload_quantity(held, state, self.ref.items[1]))
        with mock.patch.object(AppState, "holdbacks", return_value={"1": {"units": 365}}):
            self.assertEqual(3000, item_payload_quantity(held, state, self.ref.items[1]),
                             "what is held back is not part of what is safe to sell")


if __name__ == "__main__":
    unittest.main()
