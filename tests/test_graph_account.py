"""The conversion graph made personal by account state (scope spec §7.5).

"You need 250, you have 96, the other 154 cost X"; "needs Armorsmith 450 -
Babyrasta has 500"; a recipe not unlocked is blocked with the remedy; a
currency covered by the wallet is confirmed; the same owned stack is never
set against two needs.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from typing import Any

from compass.account import AccountState, slug
from compass.archive import SnapshotWriter
from compass.graph import Graph

from tests.compass_support import temp_root
from tests.test_graph import ITEMS, NOW, RECIPES, build_world, write_jsonl

EXTRA_ITEMS = [
    {"id": 13, "name": "Quartz Pair", "type": "CraftingMaterial", "rarity": "Fine", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
    {"id": 14, "name": "Quartz Sculpture", "type": "Gizmo", "rarity": "Rare", "level": 0, "vendor_value": 0, "flags": ["AccountBound"]},
]
EXTRA_RECIPES = [
    {"id": 106, "type": "Component", "output_item_id": 13, "output_item_count": 1, "time_to_craft_ms": 0,
     "disciplines": ["Jeweler"], "min_rating": 0, "flags": ["AutoLearned"], "ingredients": [{"type": "Item", "id": 1, "count": 3}]},
    {"id": 107, "type": "Gizmo", "output_item_id": 14, "output_item_count": 1, "time_to_craft_ms": 0,
     "disciplines": ["Jeweler"], "min_rating": 0, "flags": ["AutoLearned"],
     "ingredients": [{"type": "Item", "id": 1, "count": 2}, {"type": "Item", "id": 13, "count": 1}]},
]


def write_account(root: Path, *, holdings: dict[int, dict[str, int]] | None = None, characters: list[dict[str, Any]] = (),
                  recipes: list[int] = (), wallet: dict[int, int] | None = None, daily_done: list[str] = ()) -> None:
    archive = root / "archive" / "market"
    writer = SnapshotWriter.start(archive, "holdings", "h" * 32, NOW - _dt.timedelta(minutes=10))
    writer.write_header({"kind": "holdings", "started_at": (NOW - _dt.timedelta(minutes=10)).isoformat()})
    rows = []
    for item_id, locations in (holdings or {}).items():
        for location, count in locations.items():
            row = {"item_id": item_id, "count": count, "location": "character" if location not in ("materials", "bank", "shared") else location}
            if row["location"] == "character":
                row["character"] = location
            rows.append(row)
    writer.write_rows(rows)
    writer.finish({"records": len(rows), "problems": []})
    writer = SnapshotWriter.start(archive, "account", "a" * 32, NOW - _dt.timedelta(minutes=10))
    writer.write_header({"kind": "account", "started_at": (NOW - _dt.timedelta(minutes=10)).isoformat()})
    rows = [{"kind": "character", **c} for c in characters]
    rows.append({"kind": "recipes", "value": list(recipes)})
    rows.append({"kind": "wallet", "value": [{"id": k, "value": v} for k, v in (wallet or {}).items()]})
    rows.append({"kind": "dailycrafting_done", "value": list(daily_done)})
    writer.write_rows(rows)
    writer.finish({"records": len(rows), "problems": []})


def character(name: str, **crafting: int) -> dict[str, Any]:
    return {"name": name, "level": 80, "profession": "Warrior",
            "crafting": [{"discipline": d, "rating": r, "active": True} for d, r in crafting.items()]}


class AccountStateTests(unittest.TestCase):
    def test_load_reads_every_kind_and_sums_holdings_by_location(self) -> None:
        root = temp_root()
        write_account(root, holdings={1: {"materials": 90, "bank": 6, "Babyrasta": 4}},
                      characters=[character("Babyrasta", Armorsmith=500, Weaponsmith=300)],
                      recipes=[101], wallet={1: 12345, 61: 340}, daily_done=["dusty_ingot"])
        state = AccountState.load(root / "archive")
        self.assertTrue(state.loaded)
        self.assertEqual(100, state.owned(1))
        self.assertEqual({"materials": 90, "bank": 6, "Babyrasta": 4}, state.holdings[1].by_location)
        self.assertEqual("100 (materials 90, bank 6, Babyrasta 4)", state.holdings[1].describe())
        self.assertEqual(500, state.characters[0].rating("Armorsmith"))
        self.assertEqual({101}, state.known_recipes)
        self.assertEqual(340, state.wallet[61])
        self.assertEqual({"dusty_ingot"}, state.daily_done)
        self.assertEqual("Babyrasta", state.crafters(["Weaponsmith"], 300)[0][0].name)
        self.assertEqual([], state.crafters(["Weaponsmith"], 400))
        closest_character, discipline, rating = state.closest_crafter(["Weaponsmith"])
        self.assertEqual(("Babyrasta", "Weaponsmith", 300), (closest_character.name, discipline, rating))

    def test_nothing_recorded_is_not_loaded(self) -> None:
        state = AccountState.load(temp_root() / "archive")
        self.assertFalse(state.loaded)

    def test_slug_matches_the_dailycrafting_id_form(self) -> None:
        self.assertEqual("charged_quartz_crystal", slug("Charged Quartz Crystal"))
        self.assertEqual("glob_of_elder_spirit_residue", slug("Glob of Elder Spirit Residue"))


class PersonalCostTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + EXTRA_ITEMS)
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES + EXTRA_RECIPES)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + EXTRA_ITEMS)
        from compass.graph import ReferenceData
        self.ref = ReferenceData.load(self.root / "reference")

    def graph(self, **account: Any) -> Graph:
        write_account(self.root, **account)
        return Graph(self.ref, self.market, AccountState.load(self.root / "archive"))

    def test_what_you_own_is_set_against_the_need_first(self) -> None:
        graph = self.graph(holdings={1: {"materials": 4}}, characters=[character("Babyrasta")])
        result = graph.cost(self.ref.find("Quartz Crystal"), 10)
        self.assertEqual("tp_buy", result.method)
        self.assertEqual(4, result.have)
        self.assertEqual(6 * 400, result.total, "only the shortfall is bought")
        self.assertEqual(400, result.per_unit)
        self.assertIn("you have 4 (materials 4); obtaining the other 6", result.steps[0].note)

    def test_owning_enough_costs_nothing(self) -> None:
        graph = self.graph(holdings={1: {"bank": 50}}, characters=[character("Babyrasta")])
        result = graph.cost(self.ref.find("Quartz Crystal"), 10)
        self.assertEqual("owned", result.method)
        self.assertEqual(0, result.total)
        self.assertEqual(10, result.have)

    def test_the_same_stack_is_never_counted_twice_across_branches(self) -> None:
        # Sculpture = 2 quartz + 1 Pair (= 3 quartz).  Owning 4 quartz covers 2 + 2; 1 must be bought.
        graph = self.graph(holdings={1: {"materials": 4}}, characters=[character("Babyrasta", Jeweler=500)])
        result = graph.cost(self.ref.find("Quartz Sculpture"), 1)
        self.assertEqual("craft", result.method)
        self.assertEqual(400, result.total)
        step = result.steps[0]
        direct = next(c for c in step.children if c.name == "Quartz Crystal")
        pair = next(c for c in step.children if c.name == "Quartz Pair")
        inner = pair.children[0]
        self.assertEqual((2, 2, 0), (direct.quantity, direct.have, direct.total))
        self.assertEqual((3, 2, 400), (inner.quantity, inner.have, inner.total))

    def test_evaluating_a_rejected_option_does_not_consume_holdings(self) -> None:
        # The ingot's 20-quartz recipe is evaluated and rejected; those 20 quartz must still be
        # available to the sword's direct quartz need.
        graph = self.graph(holdings={1: {"materials": 3}}, characters=[character("Babyrasta", Weaponsmith=500, Armorsmith=500, Jeweler=500)],
                           recipes=[101])
        result = graph.cost(self.ref.find("Dusty Sword"), 1)
        quartz = next(c for c in result.steps[0].children if c.name == "Quartz Crystal")
        self.assertEqual(3, quartz.have)
        self.assertEqual(0, quartz.total)

    def test_a_crafting_step_names_who_can_do_it(self) -> None:
        graph = self.graph(characters=[character("Babyrasta", Weaponsmith=500, Armorsmith=400),
                                       character("Bearington", Armorsmith=500)], recipes=[101])
        result = graph.cost(self.ref.find("Dusty Sword"), 1)
        self.assertIsNone(result.blocked)
        self.assertEqual("Babyrasta (Weaponsmith 500)", result.steps[0].crafter)
        self.assertIn("Babyrasta (Weaponsmith 500) can do it", result.steps[0].note)
        ingot = next(c for c in result.steps[0].children if c.name == "Dusty Ingot")
        self.assertEqual("Bearington (Armorsmith 500)", ingot.crafter, "the best-rated character is named")

    def test_no_capable_character_blocks_the_step_with_the_remedy(self) -> None:
        graph = self.graph(characters=[character("Babyrasta", Weaponsmith=300, Armorsmith=500)], recipes=[101])
        result = graph.cost(self.ref.find("Dusty Sword"), 1)
        # Crafting would be far cheaper, but nobody can do it: buying is what can actually happen,
        # and the craft route stays visible underneath with its remedy.
        self.assertEqual("tp_buy", result.method)
        self.assertIsNone(result.blocked)
        craft = next(a for a in result.alternatives if a.kind == "craft")
        self.assertIn("no character has Weaponsmith 400; closest is Babyrasta (Weaponsmith 300, 100 short)", craft.blocked)

    def test_a_blocked_route_is_still_chosen_when_nothing_else_exists(self) -> None:
        # The bound Sculpture cannot be bought; its craft needs a Jeweler nobody has.
        graph = self.graph(characters=[character("Babyrasta", Weaponsmith=300)])
        result = graph.cost(self.ref.find("Quartz Sculpture"), 1)
        self.assertEqual("craft", result.method)
        self.assertIn("no character has Jeweler 0", result.blocked)

    def test_a_blocked_route_loses_to_an_unblocked_one_when_costs_are_close(self) -> None:
        # Ingot: craft (10c, needs Armorsmith 100) vs buy (3,000c).  With no armorsmith at all, the
        # craft is blocked - and buying, though dearer, is what can actually be done.
        graph = self.graph(characters=[character("Babyrasta", Weaponsmith=500)])
        result = graph.cost(self.ref.find("Dusty Ingot"), 1)
        self.assertEqual("tp_buy", result.method)
        self.assertIsNone(result.blocked)
        craft = next(a for a in result.alternatives if a.kind == "craft" and a.total == 10)
        self.assertIn("no character has Armorsmith 100", craft.blocked)

    def test_a_recipe_not_unlocked_is_blocked_with_the_remedy(self) -> None:
        graph = self.graph(characters=[character("Babyrasta", Weaponsmith=500, Armorsmith=500)], recipes=[])
        result = graph.cost(self.ref.find("Dusty Sword"), 1)
        self.assertEqual("tp_buy", result.method, "buying is possible, so it is the recommendation")
        craft = next(a for a in result.alternatives if a.kind == "craft")
        self.assertIn("not unlocked on this account", craft.blocked)
        self.assertIn("recipe sheet", craft.blocked)

    def test_a_currency_ingredient_covered_by_the_wallet_is_confirmed(self) -> None:
        graph = self.graph(characters=[character("Babyrasta", Armorsmith=500)], wallet={61: 340})
        result = graph.cost(self.ref.find("Legendary Gift"), 1)
        self.assertEqual("confirmed", result.confidence)
        self.assertEqual(10, result.total, "one crafted ingot; the research notes come from the wallet")
        currency = next(c for c in result.steps[0].children if c.kind == "currency")
        self.assertEqual(100, currency.have)
        self.assertIn("340 Research Note there", currency.note)

    def test_a_currency_shortfall_says_how_many_you_have(self) -> None:
        graph = self.graph(characters=[character("Babyrasta", Armorsmith=500)], wallet={61: 40})
        result = graph.cost(self.ref.find("Legendary Gift"), 1)
        self.assertEqual("unknown", result.confidence)
        currency = next(c for c in result.steps[0].children if c.kind == "currency")
        self.assertIn("you have 40", currency.note)
        self.assertIn("other 60", currency.note)

    def test_daily_limited_crafts_report_days(self) -> None:
        write_jsonl(self.root / "reference" / "api-dailycrafting" / "dailycrafting.jsonl", "dailycrafting",
                    [{"id": "dusty_ingot"}])
        from compass.graph import ReferenceData
        self.ref = ReferenceData.load(self.root / "reference")
        graph = self.graph(characters=[character("Babyrasta", Armorsmith=500, Weaponsmith=500)], recipes=[101],
                           daily_done=["dusty_ingot"])
        result = graph.cost(self.ref.find("Dusty Sword"), 1)
        self.assertEqual(2, result.gated_days, "two ingots, one per day")
        ingot = next(c for c in result.steps[0].children if c.name == "Dusty Ingot")
        self.assertIn("daily-limited: 2 day(s) (today's is already done)", ingot.note)

    def test_value_reports_what_you_hold(self) -> None:
        graph = self.graph(holdings={1: {"materials": 250, "bank": 10}}, characters=[character("Babyrasta")])
        result = graph.value(self.ref.find("Quartz Crystal"), 10)
        self.assertEqual(260, result.owned)
        self.assertEqual("you hold 260 (materials 250, bank 10)", result.owned_note)

    def test_without_account_data_nothing_is_blocked_and_the_memo_is_used(self) -> None:
        graph = Graph(self.ref, self.market, AccountState())
        a = graph.cost(self.ref.find("Dusty Sword"), 1)
        self.assertIsNone(a.blocked)
        self.assertIn("recipe must be learned first", a.steps[0].note)
        self.assertIs(a, graph.cost(self.ref.find("Dusty Sword"), 1))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
