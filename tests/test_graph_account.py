"""The conversion graph made personal by account state (scope spec §7.5).

"You need 250, you have 96, the other 154 cost X"; "needs Armorsmith 450 -
Babyrasta has 500"; a recipe not unlocked is blocked with the remedy; a
currency covered by the wallet is confirmed; the same owned stack is never
set against two needs; an area that was not observed is unknown, not zero;
owned materials carry their opportunity cost and the recommendation ranks
on it; daily gates use the fixed id table and name the item that sets the
day count.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from compass import account as account_module
from compass.account import AccountState
from compass.archive import SnapshotWriter
from compass.graph import Graph, ReferenceData, net_after_fees
from compass.holdings import area_row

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
HOLDING_AREAS = ("materials", "bank", "shared", "characters")
ACCOUNT_AREAS = ("characters", "recipes", "wallet", "dailycrafting")


def write_account(root: Path, *, holdings: dict[int, dict[str, int]] | None = None, characters: list[dict[str, Any]] = (),
                  recipes: list[int] = (), wallet: dict[int, int] | None = None, daily_done: list[str] = (),
                  missing: list[str] = (), when: _dt.datetime | None = None, run: str = "h") -> None:
    """One holdings + one account snapshot.  ``missing`` names areas that were not observed."""
    when = when or NOW - _dt.timedelta(minutes=10)
    archive = root / "archive" / "market"
    writer = SnapshotWriter.start(archive, "holdings", run * 32, when)
    writer.write_header({"kind": "holdings", "started_at": when.isoformat()})
    rows: list[dict[str, Any]] = []
    for item_id, locations in (holdings or {}).items():
        for location, count in locations.items():
            row = {"item_id": item_id, "count": count,
                   "location": "character" if location not in ("materials", "bank", "shared") else location}
            if row["location"] == "character":
                row["character"] = location
            rows.append(row)
    for area in HOLDING_AREAS:
        rows.append(area_row(area, area not in missing, "boom" if area in missing else None))
    for c in characters:
        rows.append(area_row(f"character:{c['name']}", True))
    writer.write_rows(rows)
    writer.finish({"records": len(rows), "problems": [a for a in missing]})

    writer = SnapshotWriter.start(archive, "account", run * 32, when)
    writer.write_header({"kind": "account", "started_at": when.isoformat()})
    rows = [{"kind": "character", **c} for c in characters]
    if "recipes" not in missing:
        rows.append({"kind": "recipes", "value": list(recipes)})
    if "wallet" not in missing:
        rows.append({"kind": "wallet", "value": [{"id": k, "value": v} for k, v in (wallet or {}).items()]})
    if "dailycrafting" not in missing:
        rows.append({"kind": "dailycrafting_done", "value": list(daily_done)})
    for area in ACCOUNT_AREAS:
        rows.append(area_row(area, area not in missing, "boom" if area in missing else None))
    writer.write_rows(rows)
    writer.finish({"records": len(rows), "problems": [a for a in missing]})


def character(name: str, *, inactive: tuple[str, ...] = (), **crafting: int) -> dict[str, Any]:
    return {"name": name, "level": 80, "profession": "Warrior",
            "crafting": [{"discipline": d, "rating": r, "active": d not in inactive} for d, r in crafting.items()]}


def daily_table(**slugs: int):  # type: ignore[no-untyped-def]
    """Extend the fixed daily table for a test, e.g. dusty_ingot=4."""
    items = {**account_module.DAILY_CRAFT_ITEMS, **slugs}
    return mock.patch.multiple(account_module, DAILY_CRAFT_ITEMS=items,
                               DAILY_ITEM_SLUGS={v: k for k, v in items.items()})


class AccountStateTests(unittest.TestCase):
    def test_load_reads_every_kind_and_sums_holdings_by_location(self) -> None:
        root = temp_root()
        write_account(root, holdings={1: {"materials": 90, "bank": 6, "Babyrasta": 4}},
                      characters=[character("Babyrasta", Armorsmith=500, Weaponsmith=300)],
                      recipes=[101], wallet={1: 12345, 61: 340}, daily_done=["lump_of_mithrilium"])
        state = AccountState.load(root / "archive")
        self.assertTrue(state.loaded)
        self.assertEqual(100, state.owned(1))
        self.assertEqual({"materials": 90, "bank": 6, "Babyrasta": 4}, state.holdings[1].by_location)
        self.assertEqual("you have 100 (materials 90, bank 6, Babyrasta 4)", state.holdings_note(1))
        self.assertEqual(500, state.characters[0].rating("Armorsmith"))
        self.assertEqual({101}, state.known_recipes)
        self.assertEqual(340, state.wallet[61])
        self.assertEqual({"lump_of_mithrilium"}, state.daily_done)
        self.assertTrue(state.daily_done_for(46742), "the fixed table maps the one-L id to the two-L item")
        self.assertFalse(state.daily_done_for(43772))
        self.assertEqual("Babyrasta", state.crafters(["Weaponsmith"], 300)[0][0].name)
        self.assertEqual([], state.crafters(["Weaponsmith"], 400))
        closest_character, discipline, rating = state.closest_crafter(["Weaponsmith"])
        self.assertEqual(("Babyrasta", "Weaponsmith", 300), (closest_character.name, discipline, rating))
        self.assertTrue(all(s.observed for s in state.areas.values()))

    def test_three_states_observed_not_since_and_never(self) -> None:                     # change 1
        root = temp_root()
        earlier = NOW - _dt.timedelta(hours=2)
        write_account(root, holdings={1: {"materials": 90}}, characters=[character("Babyrasta")],
                      wallet={61: 340}, when=earlier, run="a")
        write_account(root, holdings={1: {"materials": 90, "bank": 6}}, characters=[character("Babyrasta")],
                      missing=["wallet", "characters"], run="b")
        state = AccountState.load(root / "archive")
        self.assertEqual("observed", state.areas["materials"].state)
        self.assertEqual("not observed since", state.areas["wallet"].state)
        self.assertEqual(earlier.isoformat(), state.areas["wallet"].last_observed)
        self.assertIn("wallet not recorded since", state.not_recorded("wallet"))
        self.assertEqual({}, state.wallet, "no wallet row in the latest snapshot - and nothing pretends there is")
        # Holdings: the observed areas still answer; the failed one is the last
        # read's, and named as such (block 14, section 2 - a failed read is not
        # an empty shelf; before, it said "not recorded since" and counted none).
        note = state.holdings_note(1)
        self.assertTrue(note.startswith("you have 96 (materials 90, bank 6); character bags as of "), note)
        self.assertTrue(note.endswith(" failed)"), note)
        self.assertNotIn("bank not recorded", note)

    def test_an_area_never_looked_says_never(self) -> None:
        root = temp_root()
        write_account(root, characters=[character("Babyrasta")], missing=["wallet"])
        state = AccountState.load(root / "archive")
        self.assertEqual("never looked", state.areas["wallet"].state)
        self.assertEqual("wallet never recorded", state.not_recorded("wallet"))
        self.assertFalse(state.daily_done_for(46742), "dailies were observed: not done is a known False")
        state.areas["dailycrafting"].observed = False
        self.assertIsNone(state.daily_done_for(46742), "not observed: neither done nor not done")

    def test_nothing_recorded_is_not_loaded(self) -> None:
        state = AccountState.load(temp_root() / "archive")
        self.assertFalse(state.loaded)
        self.assertEqual("holdings never recorded", state.holdings_note(1))

    def test_unknown_daily_ids_are_surfaced_not_guessed(self) -> None:
        root = temp_root()
        write_account(root, characters=[character("Babyrasta")], daily_done=["new_thing_2027", "charged_quartz_crystal"])
        state = AccountState.load(root / "archive")
        self.assertEqual(["new_thing_2027"], state.daily_unmapped)


class PersonalCostTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes", RECIPES + EXTRA_RECIPES)
        write_jsonl(self.root / "reference" / "api-items" / "items.jsonl", "items", ITEMS + EXTRA_ITEMS)
        self.ref = ReferenceData.load(self.root / "reference")

    def graph(self, **account: Any) -> Graph:
        overrides = account.pop("currency_overrides", None)
        write_account(self.root, **account)
        return Graph(self.ref, self.market, AccountState.load(self.root / "archive"), currency_overrides=overrides)

    # -- ownership -------------------------------------------------------------

    def test_what_you_own_is_set_against_the_need_first_and_priced_both_ways(self) -> None:   # change 3
        graph = self.graph(holdings={1: {"materials": 4}}, characters=[character("Babyrasta")])
        result = graph.cost(self.ref.find("Quartz Crystal"), 10)
        self.assertEqual("tp_buy", result.method)
        self.assertEqual(4, result.have)
        self.assertEqual(6 * 400, result.total, "gold: only the shortfall is bought")
        self.assertEqual(0, result.opportunity, "buying uses up nothing of yours")
        self.assertEqual(4 * net_after_fees(300), result.owned_opportunity, "the 4 you already have, valued as if sold")
        self.assertEqual(6 * 400, result.economic, "the true cost of the shortfall route")
        self.assertIn("you have 4 (materials 4); uses up 4 of yours, worth about", result.steps[0].note)
        self.assertIn("obtaining the other 6", result.steps[0].note)

    def test_unsellable_owned_materials_are_worded_honestly(self) -> None:
        graph = self.graph(holdings={2: {"materials": 5}}, characters=[character("Babyrasta")])   # account bound, NoSell
        result = graph.cost(self.ref.find("Charged Quartz Crystal"), 5)
        self.assertEqual("owned", result.method)
        self.assertTrue(result.owned_unsellable)
        self.assertIn("cannot be sold, so nothing is given up", result.steps[0].note)

    def test_owning_enough_costs_no_gold_but_shows_what_it_uses_up(self) -> None:
        graph = self.graph(holdings={1: {"bank": 50}}, characters=[character("Babyrasta")])
        result = graph.cost(self.ref.find("Quartz Crystal"), 10)
        self.assertEqual("owned", result.method)
        self.assertEqual(0, result.total)
        self.assertEqual(10 * net_after_fees(300), result.owned_opportunity)
        self.assertIn("costs nothing in gold, uses up 10 of yours, worth about", result.steps[0].note)

    def test_the_recommendation_ranks_on_opportunity_cost(self) -> None:                   # change 3
        # Ingot: the 20-quartz recipe costs no gold when you own 20 quartz, but those quartz would
        # sell for 20 x 255c = 51s; buying the ingot costs 30s.  Buying wins.
        graph = self.graph(holdings={1: {"materials": 20}}, characters=[character("Babyrasta", Jeweler=500)])
        write_jsonl(self.root / "reference" / "api-recipes" / "recipes.jsonl", "recipes",
                    [r for r in RECIPES + EXTRA_RECIPES if r["id"] != 100])          # no dust recipe
        graph = Graph(ReferenceData.load(self.root / "reference"), self.market, AccountState.load(self.root / "archive"))
        result = graph.cost(self.ref.find("Dusty Ingot"), 1)
        self.assertEqual("tp_buy", result.method)
        self.assertEqual(3000, result.total)
        craft = next(a for a in result.alternatives if a.kind == "craft")
        self.assertEqual(0, craft.total)
        self.assertEqual(20 * net_after_fees(300), craft.opportunity)

    def test_the_same_stack_is_never_counted_twice_across_branches(self) -> None:
        graph = self.graph(holdings={1: {"materials": 4}}, characters=[character("Babyrasta", Jeweler=500)])
        result = graph.cost(self.ref.find("Quartz Sculpture"), 1)
        self.assertEqual("craft", result.method)
        self.assertEqual(400, result.total)
        self.assertEqual(4 * net_after_fees(300), result.opportunity, "all 4 owned quartz used by the route, valued once")
        self.assertIsNone(result.owned_opportunity, "none of the finished item itself was owned")
        step = result.steps[0]
        direct = next(c for c in step.children if c.name == "Quartz Crystal")
        pair = next(c for c in step.children if c.name == "Quartz Pair")
        inner = pair.children[0]
        self.assertEqual((2, 2, 0), (direct.quantity, direct.have, direct.total))
        self.assertEqual((3, 2, 400), (inner.quantity, inner.have, inner.total))

    def test_evaluating_a_rejected_option_does_not_consume_holdings(self) -> None:
        graph = self.graph(holdings={1: {"materials": 3}},
                           characters=[character("Babyrasta", Weaponsmith=500, Armorsmith=500, Jeweler=500)], recipes=[101])
        result = graph.cost(self.ref.find("Dusty Sword"), 1)
        quartz = next(c for c in result.steps[0].children if c.name == "Quartz Crystal")
        self.assertEqual((3, 0), (quartz.have, quartz.total))

    # -- missing areas -----------------------------------------------------------

    def test_a_failed_holdings_area_counts_its_last_read_and_names_it(self) -> None:   # change 1, block 14 s2
        earlier = NOW - _dt.timedelta(hours=1)
        write_account(self.root, holdings={1: {"materials": 90, "bank": 6, "Babyrasta": 50}},
                      characters=[character("Babyrasta")], when=earlier, run="a")
        graph = self.graph(holdings={1: {"materials": 90, "bank": 6}}, characters=[character("Babyrasta")],
                           missing=["characters"], run="b")
        result = graph.cost(self.ref.find("Quartz Crystal"), 100)
        self.assertEqual(100, result.have, "a failed read lowered the count below the need: the bags are the last read's")
        self.assertIn("you have 146 (materials 90, Babyrasta 50, bank 6); character bags as of ", result.steps[0].note)
        self.assertIn(" failed)", result.steps[0].note)

    def test_a_missing_wallet_cannot_say_rather_than_you_have_zero(self) -> None:           # change 1
        graph = self.graph(characters=[character("Babyrasta", Armorsmith=500)], missing=["wallet"])
        result = graph.cost(self.ref.find("Legendary Gift"), 1)
        self.assertEqual("unknown", result.confidence)
        currency = next(c for c in result.steps[0].children if c.kind == "currency")
        self.assertIn("wallet never recorded, cannot say", currency.note)
        self.assertNotIn("you have 0", currency.note)

    def test_missing_recipes_never_says_not_unlocked(self) -> None:                        # change 1
        graph = self.graph(characters=[character("Babyrasta", Weaponsmith=500, Armorsmith=500)], missing=["recipes"])
        result = graph.cost(self.ref.find("Dusty Sword"), 1)
        craft = result.steps[0] if result.method == "craft" else next(a for a in result.alternatives if a.kind == "craft")
        self.assertIsNone(craft.blocked)
        self.assertIn("unlocked recipes never recorded, cannot say whether it is learned", craft.note)

    def test_missing_characters_cannot_say_who_crafts_and_blocks_nothing(self) -> None:
        graph = self.graph(characters=[], missing=["characters"], recipes=[101])
        result = graph.cost(self.ref.find("Dusty Ingot"), 1)
        self.assertEqual("craft", result.method)
        self.assertIsNone(result.blocked)
        self.assertIn("characters never recorded, cannot say who can craft it", result.steps[0].note)

    # -- crafters ----------------------------------------------------------------

    def test_a_crafting_step_names_who_can_do_it_active_first(self) -> None:                # change 4
        graph = self.graph(characters=[character("Babyrasta", Weaponsmith=500, Armorsmith=400),
                                       character("Bearington", Armorsmith=500, inactive=("Armorsmith",)),
                                       character("Octavio", Armorsmith=450)], recipes=[101])
        result = graph.cost(self.ref.find("Dusty Sword"), 1)
        self.assertIsNone(result.blocked)
        self.assertEqual("Babyrasta (Weaponsmith 500)", result.steps[0].crafter)
        ingot = next(c for c in result.steps[0].children if c.name == "Dusty Ingot")
        self.assertEqual("Octavio (Armorsmith 450)", ingot.crafter,
                         "an active 450 beats an inactive 500 and Babyrasta's 400 meets the 100 too - highest active wins")

    def test_only_an_inactive_character_qualifies_says_to_swap(self) -> None:               # change 4
        graph = self.graph(characters=[character("Bearington", Armorsmith=500, inactive=("Armorsmith",)),
                                       character("Babyrasta", Armorsmith=50)])
        result = graph.cost(self.ref.find("Dusty Ingot"), 1)
        self.assertEqual("craft", result.method)
        self.assertEqual("Bearington (Armorsmith 500, not active - swap it in at a crafting station)", result.steps[0].crafter)

    def test_no_capable_character_blocks_the_step_with_the_remedy(self) -> None:
        graph = self.graph(characters=[character("Babyrasta", Weaponsmith=300, Armorsmith=500)], recipes=[101])
        result = graph.cost(self.ref.find("Dusty Sword"), 1)
        self.assertEqual("tp_buy", result.method)
        craft = next(a for a in result.alternatives if a.kind == "craft")
        self.assertIn("no character has Weaponsmith 400; closest is Babyrasta (Weaponsmith 300, 100 short)", craft.blocked)

    def test_a_blocked_route_is_still_chosen_when_nothing_else_exists(self) -> None:
        graph = self.graph(characters=[character("Babyrasta", Weaponsmith=300)])
        result = graph.cost(self.ref.find("Quartz Sculpture"), 1)
        self.assertEqual("craft", result.method)
        self.assertIn("no character has Jeweler 0", result.blocked)

    def test_a_recipe_not_unlocked_is_blocked_with_the_remedy(self) -> None:
        graph = self.graph(characters=[character("Babyrasta", Weaponsmith=500, Armorsmith=500)], recipes=[])
        result = graph.cost(self.ref.find("Dusty Sword"), 1)
        self.assertEqual("tp_buy", result.method)
        craft = next(a for a in result.alternatives if a.kind == "craft")
        self.assertIn("not unlocked on this account", craft.blocked)
        self.assertIn("recipe sheet", craft.blocked)

    # -- wallet ----------------------------------------------------------------------

    def test_a_currency_ingredient_covered_by_the_wallet_is_priced_by_its_rate(self) -> None:
        # Without a gold value for the currency the route is unknown (never zero); with one it is priced.
        graph = self.graph(characters=[character("Babyrasta", Armorsmith=500)], wallet={61: 340})
        result = graph.cost(self.ref.find("Legendary Gift"), 1)
        self.assertEqual("unknown", result.confidence)
        currency = next(c for c in result.steps[0].children if c.kind == "currency")
        self.assertIn("no gold value on record for Research Note", currency.note)
        graph = self.graph(characters=[character("Babyrasta", Armorsmith=500)], wallet={61: 340}, currency_overrides={"Research Note": 5})
        result = graph.cost(self.ref.find("Legendary Gift"), 1)
        self.assertEqual("curated", result.confidence)
        self.assertEqual(10, result.total)
        currency = next(c for c in result.steps[0].children if c.kind == "currency")
        self.assertEqual(100, currency.have)
        self.assertEqual(500, currency.opportunity, "what the first 100 notes would have earned")
        self.assertIn("340 Research Note there", currency.note)

    def test_a_currency_shortfall_says_how_many_you_have(self) -> None:
        graph = self.graph(characters=[character("Babyrasta", Armorsmith=500)], wallet={61: 40})
        result = graph.cost(self.ref.find("Legendary Gift"), 1)
        self.assertEqual("unknown", result.confidence)
        currency = next(c for c in result.steps[0].children if c.kind == "currency")
        self.assertIn("you have 40", currency.note)
        self.assertIn("no gold value on record", currency.note)
        short = self.graph(characters=[character("Babyrasta", Armorsmith=500)], wallet={61: 40}, currency_overrides={"Research Note": 5})
        result = short.cost(self.ref.find("Legendary Gift"), 1)
        currency = next(c for c in result.steps[0].children if c.kind == "currency")
        self.assertIn("short of Research Note: needs 100, you have 40", currency.blocked)

    # -- daily gates --------------------------------------------------------------------

    def test_daily_gates_use_the_fixed_table_count_per_day_and_name_the_item(self) -> None:   # change 2
        with daily_table(dusty_ingot=4):
            graph = self.graph(characters=[character("Babyrasta", Armorsmith=500, Weaponsmith=500)], recipes=[101],
                               daily_done=["dusty_ingot"])
            result = graph.cost(self.ref.find("Dusty Sword"), 1)
            self.assertEqual(3, result.gated_days, "two ingots, one per day, plus one because today's is done")
            self.assertEqual("Dusty Ingot", result.gated_by)
            ingot = next(c for c in result.steps[0].children if c.name == "Dusty Ingot")
            self.assertIn("daily-limited: 2 craft(s), one per day (today's is already done)", ingot.note)

    def test_the_real_table_matches_the_one_l_id_to_the_two_l_item(self) -> None:            # change 2
        from compass.graph.model import Item
        lump = Item(46742, "Lump of Mithrillium", "CraftingMaterial", "Ascended", 0, 0, frozenset())
        container = Item(103867, "Lump of Mithrillium", "Container", "Ascended", 0, 0, frozenset())
        self.assertTrue(self.ref.daily_gated(lump))
        self.assertFalse(self.ref.daily_gated(container), "same name, different item - not gated")

    def test_daily_status_not_recorded_adds_no_day_and_says_so(self) -> None:
        with daily_table(dusty_ingot=4):
            graph = self.graph(characters=[character("Babyrasta", Armorsmith=500, Weaponsmith=500)], recipes=[101],
                               missing=["dailycrafting"])
            result = graph.cost(self.ref.find("Dusty Sword"), 1)
            self.assertEqual(2, result.gated_days)
            ingot = next(c for c in result.steps[0].children if c.name == "Dusty Ingot")
            self.assertIn("never recorded, cannot say if done", ingot.note)

    # -- value ----------------------------------------------------------------------------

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
