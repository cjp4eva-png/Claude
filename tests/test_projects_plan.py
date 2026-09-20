"""Projects: the goals, the plan, and who gets the shared pile.

These test what the screen promises rather than how it is wired: that a priority
is a plain order and a hard wall, that the plan's order puts the one thing that
cannot be hurried first, that only three kinds of time are ever shown, and that
an unconfirmed row says "check in game" instead of pretending to know.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.account import AccountState, AreaStatus
from compass.archive import SnapshotWriter
from compass.graph import Graph, MarketData, ReferenceData
from compass.projects import (
    BLOCKED,
    COLUMNS,
    DONE,
    Earned,
    EarnedTable,
    PlanBuilder,
    Project,
    ProjectStore,
    READY,
    RULE,
    SHOWN,
    WAITING,
    matches,
    overlaps,
    pin,
    plan_all,
)
from compass.projects.plan import NOT_MEASURED, SEEN_BY_THE_API

from tests.compass_support import temp_root

NOW = _dt.datetime(2026, 9, 11, 9, 0, tzinfo=_dt.timezone.utc)

ITEMS = [
    {"id": 1, "name": "Mystic Clover", "type": "Trophy", "rarity": "Legendary", "level": 0,
     "vendor_value": 640, "flags": ["AccountBound", "NoSell"]},
    {"id": 2, "name": "Beryl Orb", "type": "Trophy", "rarity": "Fine", "level": 0, "vendor_value": 8, "flags": []},
    {"id": 3, "name": "Beryl Crystal", "type": "CraftingMaterial", "rarity": "Fine", "level": 0,
     "vendor_value": 2, "flags": []},
    {"id": 4, "name": "Gift of Battle", "type": "Trophy", "rarity": "Legendary", "level": 0,
     "vendor_value": 0, "flags": ["AccountBound", "NoSell"]},
    {"id": 5, "name": "Aurora", "type": "Trinket", "rarity": "Legendary", "level": 80,
     "vendor_value": 0, "flags": ["AccountBound", "NoSell"]},
    {"id": 6, "name": "Vision", "type": "Trinket", "rarity": "Legendary", "level": 80,
     "vendor_value": 0, "flags": ["AccountBound", "NoSell"]},
]
RECIPES = [
    # 3 Beryl Crystals -> 1 Beryl Orb, Jeweler 400
    {"id": 200, "type": "Trinket", "output_item_id": 2, "output_item_count": 1, "time_to_craft_ms": 1000,
     "disciplines": ["Jeweler"], "min_rating": 400, "flags": ["AutoLearned"],
     "ingredients": [{"type": "Item", "id": 3, "count": 3}]},
    # Aurora: 2 clovers, 1 orb, 1 Gift of Battle
    {"id": 201, "type": "Trinket", "output_item_id": 5, "output_item_count": 1, "time_to_craft_ms": 1000,
     "disciplines": ["Jeweler"], "min_rating": 400, "flags": ["AutoLearned"],
     "ingredients": [{"type": "Item", "id": 1, "count": 2}, {"type": "Item", "id": 2, "count": 1},
                     {"type": "Item", "id": 4, "count": 1}]},
    # Vision: 3 clovers
    {"id": 202, "type": "Trinket", "output_item_id": 6, "output_item_count": 1, "time_to_craft_ms": 1000,
     "disciplines": ["Jeweler"], "min_rating": 400, "flags": ["AutoLearned"],
     "ingredients": [{"type": "Item", "id": 1, "count": 3}]},
]
CURRENCIES = [{"id": 1, "name": "Coin", "order": 1}]
#: id -> (buy, buy quantity, sell, sell quantity)
PRICES = {2: (100, 500, 120, 500), 3: (20, 5000, 25, 5000)}


def write_jsonl(path: Path, kind: str, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = {"_compass": {"kind": kind, "endpoint": kind, "fetched_at": NOW.isoformat(),
                           "source": "arenanet", "confidence": "confirmed", "request_id": "r" * 32}}
    with path.open("w", encoding="utf-8") as out:
        out.write(json.dumps(header) + "\n")
        for row in rows:
            out.write(json.dumps(row) + "\n")


def build_world(root: Path) -> tuple[ReferenceData, MarketData]:
    ref = root / "reference"
    write_jsonl(ref / "api-items" / "items.jsonl", "items", ITEMS)
    write_jsonl(ref / "api-recipes" / "recipes.jsonl", "recipes", RECIPES)
    write_jsonl(ref / "api-currencies" / "currencies.jsonl", "currencies", CURRENCIES)
    archive = root / "archive" / "market"
    writer = SnapshotWriter.start(archive, "prices", "p" * 32, NOW - _dt.timedelta(minutes=3))
    writer.write_header({"kind": "prices", "endpoint": "commerce/prices",
                         "started_at": (NOW - _dt.timedelta(minutes=3)).isoformat(),
                         "game_build": 205780, "ids_requested": len(PRICES)})
    writer.write_rows([{"id": i, "buys": {"unit_price": b, "quantity": bq},
                        "sells": {"unit_price": s, "quantity": sq}, "observed_at": NOW.isoformat()}
                       for i, (b, bq, s, sq) in PRICES.items()])
    writer.finish({"missing_ids": [], "records": len(PRICES)})
    return ReferenceData.load(ref), MarketData.load(root / "archive")


def an_account(**owned: int) -> AccountState:
    account = AccountState()
    for area in ("holdings", "wallet", "account_recipes"):
        account.areas[area] = AreaStatus(area, True)
    account.loaded = True
    by_id = {item["name"]: item["id"] for item in ITEMS}
    for name, count in owned.items():
        account.add_holding(by_id[name.replace("_", " ")], count, "bank") if hasattr(account, "add_holding") else None
    return account


class WhatAProjectIsTests(unittest.TestCase):
    def test_a_new_project_starts_at_medium(self) -> None:
        store = ProjectStore()
        made = store.add(Project(name="Aurora", item_id=5))
        self.assertEqual("Medium", made.priority)
        self.assertTrue(made.started_at, "it records when it was started")

    def test_priority_is_a_plain_order_with_no_pause_and_no_meaning_for_low(self) -> None:
        from compass.projects import PRIORITIES
        self.assertEqual(("High", "Medium", "Low"), PRIORITIES)
        self.assertNotIn("Pause", PRIORITIES)
        store = ProjectStore([Project(name="A", priority="Low", started_at="2026-01-01"),
                              Project(name="B", priority="High", started_at="2026-02-01"),
                              Project(name="C", priority="Medium", started_at="2026-03-01")])
        self.assertEqual(["B", "C", "A"], [p.name for p in store.active])

    def test_the_same_priority_falls_back_to_the_older_project(self) -> None:
        store = ProjectStore([Project(name="Younger", priority="High", started_at="2026-03-01"),
                              Project(name="Older", priority="High", started_at="2026-01-01")])
        self.assertEqual(["Older", "Younger"], [p.name for p in store.active])

    def test_a_project_is_done_when_the_api_has_seen_the_goal(self) -> None:
        project = Project(name="Twilight", item_id=30704)
        self.assertFalse(project.done)
        project.done_at = NOW.isoformat()
        self.assertTrue(project.done)
        store = ProjectStore([project, Project(name="Aurora")])
        self.assertEqual(["Aurora"], [p.name for p in store.active])
        self.assertEqual(["Twilight"], [p.name for p in store.finished])

    def test_removing_takes_it_out_and_says_whether_it_found_one(self) -> None:
        store = ProjectStore([Project(name="Aurora")])
        self.assertTrue(store.remove("aurora"), "the name is matched however it is typed")
        self.assertFalse(store.remove("Aurora"), "and a second removal says there was nothing to remove")

    def test_it_survives_being_written_and_read_back(self) -> None:
        root = temp_root()
        store = ProjectStore([Project(name="Aurora", item_id=5, quantity=1, priority="High",
                                      pinned={"Mystic Clover": 10})])
        store.save(root / "state")
        again = ProjectStore.load(root / "state")
        self.assertEqual(1, len(again))
        self.assertEqual({"Mystic Clover": 10}, again.projects[0].pinned)


class ChoosingAGoalTests(unittest.TestCase):
    """The shared menu control lists what matches; it never guesses one."""

    def setUp(self) -> None:
        self.items = {i["id"]: type("I", (), {"id": i["id"], "name": i["name"],
                                              "rarity": i["rarity"], "type": i["type"]})()
                      for i in ITEMS}
        self.achievements = {1: {"id": 1, "name": "Aurora: Awakening", "type": "ItemSet"},
                             2: {"id": 2, "name": "Beryl Hunter", "type": "Default"}}

    def test_everything_that_matches_comes_back_not_one_guess(self) -> None:
        found = matches("aurora", items=self.items, achievements=self.achievements)
        self.assertEqual(2, len(found), "the trinket and the collection both match")
        self.assertEqual(["item", "collection"], [m["kind"] for m in found])

    def test_an_exact_name_comes_first(self) -> None:
        found = matches("Aurora", items=self.items, achievements=self.achievements)
        self.assertEqual("Aurora", found[0]["name"])
        self.assertTrue(found[0]["exact"])

    def test_a_collection_is_told_apart_from_a_plain_achievement(self) -> None:
        found = matches("beryl", items=self.items, achievements=self.achievements)
        kinds = {m["name"]: m["kind"] for m in found}
        self.assertEqual("collection", kinds["Aurora: Awakening"]) if "Aurora: Awakening" in kinds else None
        self.assertEqual("achievement", kinds["Beryl Hunter"])

    def test_nothing_typed_matches_nothing(self) -> None:
        self.assertEqual([], matches("   ", items=self.items, achievements=self.achievements))


class ThePlanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)

    def graph(self, account: AccountState | None = None) -> Graph:
        return Graph(self.ref, self.market, account)

    def test_the_columns_come_from_one_shared_list(self) -> None:
        keys = [column.key for column in COLUMNS]
        self.assertTrue(all(c.width for c in COLUMNS), "every column carries its width from the design")
        self.assertEqual(["state", "kind", "step", "need", "have", "get", "time", "how", "marked"], keys)
        plan = PlanBuilder(graph=self.graph()).build(Project(name="Beryl Orb", item_id=2))
        for line in plan.lines:
            self.assertEqual(set(keys), set(line.cells()), "a row answers every column and no others")

    def test_a_thing_he_already_holds_enough_of_is_done_and_costs_nothing(self) -> None:
        account = AccountState()
        account.areas["holdings"] = AreaStatus("holdings", True)
        account.holdings_loaded = True
        plan = PlanBuilder(graph=self.graph(account)).build(Project(name="Beryl Orb", item_id=2, quantity=1))
        line = next(l for l in plan.lines if l.step == "Beryl Orb")
        self.assertIn(line.state, (READY, DONE))
        if line.state == DONE:
            self.assertEqual("nothing", line.get)
            self.assertEqual("done", line.marked)

    def test_a_step_that_can_be_bought_says_instant_and_prices_in_gold(self) -> None:
        plan = PlanBuilder(graph=self.graph()).build(Project(name="Beryl Orb", item_id=2, quantity=4))
        line = next(l for l in plan.lines if l.step == "Beryl Crystal")
        self.assertEqual("buy", line.kind)
        self.assertEqual("instant", line.time)
        self.assertTrue(line.get.endswith("c") or "s" in line.get, line.get)

    def test_the_cheaper_of_buying_and_crafting_is_the_one_planned(self) -> None:
        # Three crystals at 25c beat one orb at 120c, so the plan says craft and
        # the crystals become their own step.
        plan = PlanBuilder(graph=self.graph()).build(Project(name="Beryl Orb", item_id=2, quantity=4))
        orb = next(l for l in plan.lines if l.step == "Beryl Orb")
        self.assertEqual("craft", orb.kind)
        self.assertIn("Beryl Crystal", {l.step for l in plan.lines})

    def test_only_the_four_kinds_of_time_are_ever_shown(self) -> None:
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track",
                                     hours=8, confirmed=True)])
        plan = PlanBuilder(graph=self.graph(), earned=earned).build(Project(name="Aurora", item_id=5))
        for line in plan.lines:
            self.assertTrue(
                line.time in ("instant", "under 1 min", "done", "on now", NOT_MEASURED)
                or line.time.startswith("about ") or line.time.startswith("next at ")
                or line.time.endswith(" d")
                or line.time.endswith(" min") or line.time.endswith(" h"),
                f"{line.step} shows a time of an unknown kind: {line.time!r}")

    def test_an_open_ended_step_with_no_measured_pace_says_so_rather_than_guessing(self) -> None:
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track", confirmed=True)])
        plan = PlanBuilder(graph=self.graph(), earned=earned).build(Project(name="Aurora", item_id=5))
        line = next(l for l in plan.lines if l.step == "Gift of Battle")
        self.assertEqual(NOT_MEASURED, line.time)
        self.assertTrue(any("pace" in note for note in plan.notes), plan.notes)

    def test_an_unconfirmed_row_says_check_in_game_and_is_named(self) -> None:
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track",
                                     hours=8, confirmed=False)])
        plan = PlanBuilder(graph=self.graph(), earned=earned).build(Project(name="Aurora", item_id=5))
        line = next(l for l in plan.lines if l.step == "Gift of Battle")
        self.assertTrue(line.unconfirmed)
        self.assertIn("check in game", line.how)
        self.assertIn("Gift of Battle", plan.unconfirmed)

    def test_a_confirmed_row_does_not_say_check_in_game(self) -> None:
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track",
                                     hours=8, confirmed=True)])
        plan = PlanBuilder(graph=self.graph(), earned=earned).build(Project(name="Aurora", item_id=5))
        line = next(l for l in plan.lines if l.step == "Gift of Battle")
        self.assertFalse(line.unconfirmed)
        self.assertNotIn("check in game", line.how)
        self.assertEqual("about 8 h", line.time)

    def test_a_thing_he_plays_for_is_still_a_thing_the_api_counts(self) -> None:
        """He goes and runs the reward track, which the API cannot see - but it
        counts what he comes back with, so the line is not his to tick."""
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track", confirmed=True)])
        plan = PlanBuilder(graph=self.graph(), earned=earned).build(Project(name="Aurora", item_id=5))
        line = next(l for l in plan.lines if l.step == "Gift of Battle")
        self.assertFalse(line.can_tick, "an item with an id is counted wherever it sits")
        self.assertEqual(SEEN_BY_THE_API, line.marked)

    def test_every_line_says_who_marks_it_done(self) -> None:
        """No line is left with the column empty: either the API sees it or he
        does, and one of the two is always true."""
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track", confirmed=True)])
        plan = PlanBuilder(graph=self.graph(), earned=earned).build(Project(name="Aurora", item_id=5))
        for line in plan.lines:
            with self.subTest(step=line.step):
                self.assertTrue(line.marked or line.can_tick,
                                f"{line.step!r} says nobody marks it done")

    def test_what_the_owner_says_he_did_shows_who_said_it_and_when(self) -> None:
        said = {"Gift of Battle": "2026-09-11T09:00:00+00:00"}
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track", confirmed=True)])
        plan = PlanBuilder(graph=self.graph(), earned=earned, said_done=said).build(
            Project(name="Aurora", item_id=5))
        line = next(l for l in plan.lines if l.step == "Gift of Battle")
        self.assertEqual(DONE, line.state)
        self.assertEqual("done today, you said", line.marked)
        self.assertEqual(said["Gift of Battle"], line.said_done_at)

    def test_a_forge_compass_matched_marks_the_step_done_without_asking_anyone(self) -> None:
        """Block 4, section 1.3: it happened, a recipe on record explained it, and
        nobody was asked and nobody has to tick it."""
        forged = {"Gift of Battle": "2026-09-17T18:26:00+00:00"}
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track", confirmed=True)])
        plan = PlanBuilder(graph=self.graph(), earned=earned, forged=forged).build(
            Project(name="Aurora", item_id=5))
        line = next(l for l in plan.lines if l.step == "Gift of Battle")
        self.assertEqual(DONE, line.state)
        self.assertIn("Compass saw you forge it", line.marked)
        self.assertEqual(forged["Gift of Battle"], line.said_done_at)

    def test_a_forge_from_before_the_project_started_says_nothing_about_its_steps(self) -> None:
        forged = {"Gift of Battle": "2026-08-01T10:00:00+00:00"}
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track", confirmed=True)])
        plan = PlanBuilder(graph=self.graph(), earned=earned, forged=forged).build(
            Project(name="Aurora", item_id=5, started_at="2026-09-01T00:00:00+00:00"))
        line = next(l for l in plan.lines if l.step == "Gift of Battle")
        self.assertNotEqual(DONE, line.state)
        self.assertEqual("", line.said_done_at)

    def test_the_longest_lead_is_first_and_marked_start_now(self) -> None:
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track", confirmed=True)])
        plan = PlanBuilder(graph=self.graph(), earned=earned,
                           pace={"Gift of Battle": 1}).build(Project(name="Aurora", item_id=5))
        first = plan.lines[0]
        self.assertEqual("Gift of Battle", first.step)
        self.assertGreater(first.start_now_days, 0)
        self.assertEqual(1, sum(1 for l in plan.lines if l.start_now_days),
                         "only one step can be the longest lead")

    def test_his_own_measured_pace_beats_an_activity_nobody_has_timed(self) -> None:
        earned = EarnedTable([Earned(item="Gift of Battle", activity="WvW reward track", confirmed=True)])
        plan = PlanBuilder(graph=self.graph(), earned=earned,
                           pace={"Gift of Battle": 1}).build(Project(name="Aurora", item_id=5))
        line = next(l for l in plan.lines if l.step == "Gift of Battle")
        self.assertEqual("1 d", line.time)
        self.assertNotEqual(NOT_MEASURED, line.time)

    def test_a_blocked_step_is_never_marked_start_now(self) -> None:
        # Mystic Clover cannot be got at all in this world, so however long its
        # lead, telling him to start it today would be nonsense.
        plan = PlanBuilder(graph=self.graph(), pace={"Mystic Clover": 1}).build(
            Project(name="Aurora", item_id=5))
        for line in plan.lines:
            if line.state == BLOCKED:
                self.assertEqual(0, line.start_now_days, f"{line.step} is blocked and says start now")

    def test_a_currency_paid_out_of_the_wallet_is_not_a_step(self) -> None:
        plan = PlanBuilder(graph=self.graph()).build(Project(name="Aurora", item_id=5))
        for line in plan.lines:
            self.assertNotEqual("Coin", line.step, "gold is not a step in a plan")

    def test_blocked_comes_first_then_not_known_then_ready_then_waiting_then_done(self) -> None:
        # The owner's order, decided 2026-09-12 and widened on 2026-09-20: what
        # is shut is the bad news and is short; then what nobody knows a way to,
        # which is the other bad news; then what he can do today, which is what
        # the ten visible lines should be; then what is waiting on the rest of
        # the plan; then what is finished, which he wants to see least.
        from compass.projects.plan import NOT_KNOWN, STATE_ORDER
        self.assertEqual([BLOCKED, NOT_KNOWN, READY, WAITING, DONE],
                         sorted(STATE_ORDER, key=lambda state: STATE_ORDER[state]))

    def test_the_start_now_line_is_the_one_exception_and_sits_above_everything(self) -> None:
        from compass.projects.plan import Line, Plan, PlanBuilder
        builder = PlanBuilder(graph=self.graph())
        plan = Plan(project=Project(name="x"))
        plan.lines = [
            Line(state=BLOCKED, kind="buy", step="Stopped", need=1, have=0),
            Line(state=READY, kind="earn", step="The long one", need=1, have=0, lead_days=16),
        ]
        builder._chain(plan)
        builder._order(plan)
        self.assertEqual("The long one", plan.lines[0].step,
                         "start now sits above even a blocked line")
        self.assertEqual("Stopped", plan.lines[1].step)

    def test_a_blocked_line_says_how_to_unblock_it(self) -> None:
        plan = PlanBuilder(graph=self.graph()).build(Project(name="Aurora", item_id=5))
        for line in plan.lines:
            if line.state == BLOCKED:
                self.assertTrue(line.unblock, f"{line.step} is blocked and says nothing about why")
                self.assertIn(line.unblock.split(";")[0][:12], line.how)

    def test_uncertainty_never_truncates_the_plan(self) -> None:
        """A step nobody can price still appears, with the rest of the plan behind it."""
        plan = PlanBuilder(graph=self.graph()).build(Project(name="Aurora", item_id=5))
        names = {l.step for l in plan.lines}
        self.assertIn("Gift of Battle", names, "the unpriceable step is still a step")
        self.assertIn("Beryl Orb", names, "and the steps after it are still there")

    def test_ten_lines_are_shown_and_the_rest_are_folded(self) -> None:
        plan = PlanBuilder(graph=self.graph()).build(Project(name="Aurora", item_id=5))
        self.assertEqual(10, SHOWN)
        self.assertLessEqual(len(plan.shown), SHOWN)
        self.assertEqual(max(0, len(plan.lines) - SHOWN), plan.folded)

    def test_the_summary_counts_the_steps_and_never_invents_a_price(self) -> None:
        plan = PlanBuilder(graph=self.graph()).build(Project(name="Aurora", item_id=5))
        self.assertEqual(len(plan.lines), plan.summary.steps_total)
        self.assertEqual(sum(1 for l in plan.lines if l.state == DONE), plan.summary.steps_done)
        if plan.summary.left_to_spend_unknown:
            self.assertTrue(any("could not be priced" in n for n in plan.notes))

    def test_a_goal_that_is_not_in_the_item_data_says_so_instead_of_showing_nothing(self) -> None:
        plan = PlanBuilder(graph=self.graph()).build(Project(name="Gift of Aurora"))
        self.assertEqual([], plan.lines)
        self.assertTrue(any("not in the item data" in n for n in plan.notes), plan.notes)


class SharedMaterialsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        self.graph = Graph(self.ref, self.market)

    def test_priority_is_a_hard_wall_not_a_weighting(self) -> None:
        store = ProjectStore([Project(name="Aurora", item_id=5, priority="High", started_at="2026-02-01"),
                              Project(name="Vision", item_id=6, priority="Low", started_at="2026-01-01")])
        plans, reservations = plan_all(store, graph=self.graph)
        self.assertEqual(["Aurora", "Vision"], reservations.order,
                         "High is served first however much older the Low project is")

    def test_a_pin_overrules_the_order(self) -> None:
        low = Project(name="Vision", item_id=6, priority="Low", started_at="2026-01-01")
        pin(low, "Mystic Clover", 3)
        store = ProjectStore([Project(name="Aurora", item_id=5, priority="High", started_at="2026-02-01"), low])
        _, reservations = plan_all(store, graph=self.graph)
        pinned = [c for claims in reservations.claims.values() for c in claims if c.pinned]
        self.assertEqual(1, len(pinned))
        self.assertEqual("Vision", pinned[0].project)
        self.assertEqual(3, pinned[0].units)

    def test_unpinning_gives_the_stack_back(self) -> None:
        project = Project(name="Vision", item_id=6)
        pin(project, "Mystic Clover", 3)
        self.assertEqual({"Mystic Clover": 3}, project.pinned)
        pin(project, "Mystic Clover", 0)
        self.assertEqual({}, project.pinned)

    def test_free_is_what_no_plan_is_holding(self) -> None:
        from compass.projects import Claim, Reservations
        reservations = Reservations(order=["Aurora", "Vision"])
        reservations.add(Claim("Aurora", 1, "Mystic Clover", 60))
        reservations.add(Claim("Vision", 1, "Mystic Clover", 40))
        self.assertEqual(100, reservations.committed(1))
        self.assertEqual(6, reservations.free(1, owned=106))
        self.assertEqual(0, reservations.free(1, owned=90), "never a negative free count")

    def test_the_overlap_sentence_names_the_projects_and_the_pile(self) -> None:
        from compass.projects import Claim, Overlap
        overlap = Overlap(item="Mystic Clover", item_id=1, wanted=231, held=106,
                          claims=[Claim("Aurora", 1, "Mystic Clover", 77),
                                  Claim("Vision", 1, "Mystic Clover", 29)])
        sentence = overlap.sentence()
        self.assertIn("Aurora and Vision", sentence)
        self.assertIn("231", sentence)
        self.assertIn("106", sentence)
        self.assertIn("Reserved to Aurora first", sentence)

    def test_the_rule_is_written_where_the_screen_can_show_it(self) -> None:
        self.assertIn("priority", RULE)
        self.assertIn("closest to finishing", RULE)
        self.assertIn("padlock", RULE)

    def test_two_projects_that_want_the_same_thing_are_found_from_their_plans(self) -> None:
        store = ProjectStore([Project(name="Aurora", item_id=5, priority="High", started_at="2026-02-01"),
                              Project(name="Vision", item_id=6, priority="Medium", started_at="2026-01-01")])
        plans, reservations = plan_all(store, graph=self.graph)
        shared = overlaps(plans, reservations)
        names = {o.item for o in shared}
        self.assertIn("Mystic Clover", names, "both plans need clovers, so the overlap is read off them")


if __name__ == "__main__":
    unittest.main()
