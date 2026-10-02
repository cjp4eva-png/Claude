"""The Command Center: what to do next, the gauges, and today.

The screen answers one question - what do I do now - so what these tests hold is
the order it answers it in, and that every word on a line came from the plan line
behind it.  The hard wall, the one exception to it, and the shape rule that makes
six vendor buys one trip.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.command import Activity, Mine
from compass.graph import Graph
from compass.projects import PlanBuilder, Project, ProjectStore
from compass.projects.plan import Line, Plan
from compass.screens import command
from compass.sources import estreya

from tests.compass_support import make_settings, temp_root
from tests.test_projects_plan import build_world

NOW = _dt.datetime(2026, 9, 13, 12, 0, tzinfo=_dt.timezone.utc)

BURN_RAZOR = ("Legendary Retired Commander Burn Razor, Armistice Bastion; nearest waypoint "
              "Mist Portals Waypoint (Armistice Bastion)")
FORGE = "any Mystic Forge, Lion's Arch, Mystic Plaza"
BABYRASTA = "Babyrasta, Weaponsmith 500, any crafting station"
MIYANI = "Miyani, Trader's Forum; nearest waypoint Trader's Forum Waypoint (Lion's Arch)"


def a_line(step: str, *, source: str = "vendor_buy", how: str = BURN_RAZOR, kind: str = "buy",
           need: int = 1, have: int = 0, get: str = "uses what you hold", copper: int | None = None,
           time: str = "instant", state: str = "READY", start_now: int = 0, lead: int = 0,
           marked: str = "seen by the API", waypoints: tuple[str, ...] = ()) -> Line:
    line = Line(state=state, kind=kind, step=step, need=need, have=have, get=get, time=time,
                how=how, source=source, marked=marked, start_now_days=start_now,
                lead_days=lead or start_now)
    line.get_copper = copper
    line.waypoints = list(waypoints)
    return line


class _holding:
    """An account that holds one thing, which is all the forge line asks about."""

    def __init__(self, *item_ids: int) -> None:
        self.items = set(item_ids)

    def owned_anywhere(self, item_id: int) -> int:
        return 1 if item_id in self.items else 0


def a_plan(name: str, priority: str, lines: list[Line]) -> tuple[Project, Plan]:
    project = Project(name=name, priority=priority, item_id=1, started_at="2026-09-01")
    plan = Plan(project=project)
    plan.lines = lines
    return project, plan


def a_world(*plans: tuple[Project, Plan]) -> tuple[ProjectStore, dict[str, Plan]]:
    store = ProjectStore([p for p, _ in plans])
    return store, {p.name: plan for p, plan in plans}


class TheOrderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.high = a_plan("Conflux", "High", [
            a_line("WvW Skirmish Claim Ticket", source="currency", kind="earn", need=1500, have=364,
                   get="1,136 WvW Skirmish Claim Ticket", time="22 d", start_now=22,
                   how="WvW skirmish rewards; the wiki says: The maximum number of WvW Skirmish "
                       "Claim Tickets that can be obtained from pips in one week, requiring 1450 "
                       "pips, is 365"),
            a_line("Ancient Bone", source="forge", kind="forge", how=FORGE, get="18s 77c",
                   copper=1877, time="under 1 min"),
            a_line("Armored Scale", source="forge", kind="forge", how=FORGE, time="under 1 min"),
            a_line("Certificate of Heroics", how=BURN_RAZOR + "; you own Heart of Thorns",
                   waypoints=("[&BMULAAA=]",)),
            a_line("Certificate of Honor", how=BURN_RAZOR + "; you own Heart of Thorns",
                   waypoints=("[&BMULAAA=]",)),
            a_line("Essence of Carnage", get="20g 25s 16c", copper=202516, waypoints=("[&BMULAAA=]",)),
        ])
        self.medium = a_plan("Coalescence", "Medium", [
            a_line("Legendary Insight", source="currency", kind="earn", need=150, have=64,
                   get="86 Legendary Insight", time="8 d", start_now=8,
                   how="raids; the wiki says: Up to 77 Legendary Insights can be acquired per week "
                       "by completing all raids"),
            a_line("Gift of Blood", source="craft", kind="craft", how=BABYRASTA, get="11g 56s 00c",
                   copper=115600, time="under 1 min"),
            a_line("Gift of Bones", source="craft", kind="craft", how=BABYRASTA, get="9g 52s 00c",
                   copper=95200, time="under 1 min"),
        ])
        self.store, self.plans = a_world(self.high, self.medium)
        self.actions = command.actions_for(self.store, self.plans)

    def test_a_start_now_line_from_any_project_comes_first(self) -> None:
        self.assertEqual(["Conflux", "Coalescence"], [a.project for a in self.actions[:2]])
        self.assertEqual([22, 8], [a.start_now_days for a in self.actions[:2]])

    def test_the_line_that_jumped_the_wall_carries_the_clock_mark(self) -> None:
        jumped = self.actions[1]
        self.assertTrue(jumped.clock_mark, "a Medium start-now above High work says why")
        self.assertFalse(self.actions[0].clock_mark, "the High one jumped nothing")
        self.assertIn("the clock mark means a time gate", jumped.why)
        self.assertIn("this Medium line is ahead of High work", jumped.why)

    def test_no_medium_ready_line_sits_above_a_high_one(self) -> None:
        ordinary = [a for a in self.actions if not a.start_now_days]
        first_medium = next(i for i, a in enumerate(ordinary) if a.priority == "MEDIUM")
        last_high = max(i for i, a in enumerate(ordinary) if a.priority == "HIGH")
        self.assertLess(last_high, first_medium, "the wall holds for everything but a start-now")

    def test_waiting_and_blocked_are_not_actions(self) -> None:
        project, plan = a_plan("Later", "High", [
            a_line("Waiting thing", state="WAITING"), a_line("Blocked thing", state="BLOCKED")])
        store, plans = a_world((project, plan))
        self.assertEqual([], command.actions_for(store, plans))

    def test_every_line_is_numbered_in_the_order_it_is_shown(self) -> None:
        self.assertEqual(list(range(1, len(self.actions) + 1)), [a.number for a in self.actions])


class OneTripIsOneLineTests(TheOrderTests):
    def test_six_things_from_one_vendor_are_one_line(self) -> None:
        trip = next(a for a in self.actions if "Burn Razor" in a.what)
        self.assertEqual("Buy 3 things from Legendary Retired Commander Burn Razor", trip.what)
        self.assertEqual(3, trip.count, "the count is the lines behind it")
        self.assertEqual(["Certificate of Heroics", "Certificate of Honor", "Essence of Carnage"],
                         [b["step"] for b in trip.behind])
        self.assertEqual("show the 3", trip.to_dict()["show_the"])

    def test_the_forge_is_one_visit(self) -> None:
        trip = next(a for a in self.actions if "Mystic Forge steps" in a.what)
        self.assertEqual("2 Mystic Forge steps", trip.what)
        self.assertEqual("at a Mystic Forge", trip.where,
                         "every forge is the same forge: say which one to use")

    def test_the_forge_sends_him_to_lions_arch_without_a_passkey(self) -> None:
        trip = next(a for a in self.actions if "Mystic Forge steps" in a.what)
        self.assertEqual(["[&BBAEAAA=]"], trip.waypoints, "Trader's Forum, beside Miyani")

    def test_a_passkey_sends_him_to_mistlock_sanctuary(self) -> None:
        for passkey in command.MISTLOCK_PASSKEYS:
            with self.subTest(passkey=passkey):
                actions = command.actions_for(self.store, self.plans, _holding(passkey))
                trip = next(a for a in actions if "Mystic Forge steps" in a.what)
                self.assertEqual(["[&BPMJAAA=]"], trip.waypoints)
                self.assertEqual("at a Mystic Forge", trip.where, "the words do not change")

    def test_the_forge_carries_one_waypoint_and_only_one(self) -> None:
        for account in (None, _holding(81664)):
            with self.subTest(account=account):
                actions = command.actions_for(self.store, self.plans, account)
                trip = next(a for a in actions if "Mystic Forge steps" in a.what)
                self.assertEqual(1, len(trip.waypoints))

    def test_a_crafting_station_is_one_trip_and_gifts_are_gifts(self) -> None:
        trip = next(a for a in self.actions if a.what.startswith("Craft "))
        self.assertEqual("Craft 2 gifts with Babyrasta, Weaponsmith 500", trip.what)
        self.assertEqual("any crafting station", trip.where)

    def test_a_step_alone_stays_a_plain_line(self) -> None:
        alone = self.actions[0]
        self.assertEqual(1, alone.count)
        self.assertEqual("", alone.to_dict()["show_the"])

    def test_the_trip_says_where_it_goes_and_carries_the_waypoint(self) -> None:
        trip = next(a for a in self.actions if "Burn Razor" in a.what)
        self.assertEqual("Armistice Bastion, Mist Portals Waypoint", trip.where)
        self.assertEqual(["[&BMULAAA=]"], trip.waypoints)


class TheWordsTests(TheOrderTests):
    def test_the_cost_is_the_plans_words_and_says_what_it_could_not_price(self) -> None:
        trip = next(a for a in self.actions if "Burn Razor" in a.what)
        self.assertEqual("20g 25s 16c for 1, 2 from what you hold", trip.cost)

    def test_a_forge_visit_prices_a_step_not_the_visit(self) -> None:
        trip = next(a for a in self.actions if "Mystic Forge steps" in a.what)
        self.assertIn("18s 77c", trip.cost)

    def test_why_now_says_what_the_wiki_says_about_the_cap(self) -> None:
        self.assertIn("at most 365 a week from pips", self.actions[0].why)
        self.assertIn("sets Conflux's 22 days", self.actions[0].why)

    def test_why_now_names_what_he_owns_that_lets_him_buy(self) -> None:
        trip = next(a for a in self.actions if "Burn Razor" in a.what)
        self.assertIn("you own Heart of Thorns, which 2 require", trip.why)

    def test_the_short_cap_reads_as_a_person_says_it(self) -> None:
        self.assertEqual("at most 365 a week from pips", command.short_cap(
            "WvW skirmish rewards; the wiki says: The maximum number of WvW Skirmish Claim Tickets "
            "that can be obtained from pips in one week, requiring 1450 pips, is 365"))
        self.assertEqual("at most 77 a week from raids", command.short_cap(
            "raids; the wiki says: Up to 77 Legendary Insights can be acquired per week", "raids"))
        self.assertEqual("", command.short_cap("raids"), "no wiki sentence, no cap")

    def test_the_rest_says_what_is_left_by_project_and_by_kind(self) -> None:
        said = command.the_rest(self.actions, shown=2)
        self.assertTrue(said.startswith("The rest: Conflux's "), said)
        self.assertIn("Mystic Forge step", said)
        self.assertIn("Coalescence's", said)


class TheGaugesTests(TheOrderTests):
    def test_one_bar_per_long_job_with_the_count_and_the_pace(self) -> None:
        bars = command.gauges_for(self.store, self.plans)
        self.assertEqual(["WvW Skirmish Claim Ticket", "Legendary Insight"], [g.what for g in bars])
        first = bars[0].to_dict()
        self.assertEqual((364, 1500), (first["have"], first["need"]))
        self.assertEqual(0.2427, first["fraction"])
        self.assertEqual("Conflux · at most 365 a week from pips · 22 days at that pace", first["sub"])

    def test_a_gauge_and_its_do_next_line_agree(self) -> None:
        bars = {g.what: g for g in command.gauges_for(self.store, self.plans)}
        for action in self.actions:
            gauge = bars.get(action.step)
            if gauge is None:
                continue
            behind = action.behind[0]
            self.assertEqual((behind["have"], behind["need"]), (gauge.have, gauge.need))

    def test_bars_come_and_go_with_the_plans(self) -> None:
        store, plans = a_world(a_plan("Nothing", "High", [a_line("Bought thing")]))
        self.assertEqual([], command.gauges_for(store, plans))


class WhyNowNamesThePlaceTests(unittest.TestCase):
    """A back-reference names the project and the thing, and the trading post is
    not a place at all."""

    def setUp(self) -> None:
        high = a_plan("Conflux", "High", [
            a_line("Ancient Bone", source="forge", kind="forge", how=FORGE, time="under 1 min"),
            a_line("Armored Scale", source="forge", kind="forge", how=FORGE, time="under 1 min"),
            a_line("Gift of Blood", source="craft", kind="craft", how=BABYRASTA, time="under 1 min"),
            a_line("Gift of Bones", source="craft", kind="craft", how=BABYRASTA, time="under 1 min"),
            a_line("Philosopher's Stone", how=MIYANI, need=848, waypoints=("[&BBAEAAA=]",)),
            a_line("Large Bone", source="tp_buy", how="trading post, lowest 48c each", need=54),
        ])
        medium = a_plan("Coalescence", "Medium", [
            a_line("Amalgamated Gemstone", source="forge", kind="forge", how=FORGE, time="under 1 min"),
            a_line("Mystic Crystal", source="forge", kind="forge", how=FORGE, time="under 1 min"),
            a_line("Gift of Claws", source="craft", kind="craft", how=BABYRASTA, time="under 1 min"),
            a_line("Gift of Scales", source="craft", kind="craft", how=BABYRASTA, time="under 1 min"),
            a_line("Philosopher's Stone", how=MIYANI, need=2248, waypoints=("[&BBAEAAA=]",)),
            a_line("Vial of Potent Blood", source="tp_buy", how="trading post, lowest 48c each", need=1700),
        ])
        self.store, self.plans = a_world(high, medium)
        self.actions = command.actions_for(self.store, self.plans)
        self.why = {(a.project, a.step): a.why for a in self.actions}

    def test_the_forge_names_the_project_and_the_work(self) -> None:
        self.assertTrue(self.why[("Coalescence", "Amalgamated Gemstone")]
                        .startswith("same place as Conflux's forge steps"),
                        self.why[("Coalescence", "Amalgamated Gemstone")])

    def test_a_crafter_is_a_crafter_not_a_place_and_never_a_bare_rating(self) -> None:
        said = self.why[("Coalescence", "Gift of Claws")]
        self.assertTrue(said.startswith("same crafter as Conflux's gifts"), said)
        self.assertNotIn("500", said, "the rating of a crafter is not the work he repeats")

    def test_a_vendor_is_a_vendor_and_the_thing_keeps_its_capitals(self) -> None:
        said = self.why[("Coalescence", "Philosopher's Stone")]
        self.assertEqual("same vendor as Conflux's Philosopher's Stones", said)

    def test_the_trading_post_is_never_a_place(self) -> None:
        said = self.why[("Coalescence", "Vial of Potent Blood")]
        self.assertEqual("nothing waits on it", said)
        for why in self.why.values():
            self.assertNotIn("trading post", why.lower())

    def test_no_why_now_carries_a_lower_cased_item(self) -> None:
        for (project, step), why in self.why.items():
            with self.subTest(step=step):
                self.assertNotIn(step.lower(), why, f"{step!r} lower-cased in {why!r}")


class WorldVersusWorldIsOnePlaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store, self.plans = a_world(a_plan("Conflux", "High", [
            a_line("WvW Skirmish Claim Ticket", source="currency", kind="earn", need=1500, have=364,
                   get="1,136 WvW Skirmish Claim Ticket", time="22 d", start_now=22,
                   how="WvW skirmish rewards"),
            a_line("Gift of Battle", source="unknown", kind="earn", need=5, have=2,
                   get="3 Gift of Battle", time="about 24 h",
                   how="the Gift of Battle reward track in WvW - World versus World (about 8 h)"),
        ]))
        self.actions = command.actions_for(self.store, self.plans)

    def test_the_reward_track_is_the_same_trip_as_the_pips(self) -> None:
        battle = next(a for a in self.actions if a.step == "Gift of Battle")
        self.assertEqual("same place as the tickets; the track fills while you play there",
                         battle.why)

    def test_the_tickets_line_says_what_it_sets_rather_than_pointing_at_itself(self) -> None:
        tickets = next(a for a in self.actions if a.step == "WvW Skirmish Claim Ticket")
        self.assertTrue(tickets.why.startswith("sets Conflux's 22 days"), tickets.why)


class TheSameMarkerOnBothScreensTests(unittest.TestCase):
    """Whatever the plan says about who marks a line done, the Command Center
    says the same: one answer, read twice."""

    def setUp(self) -> None:
        self.store, self.plans = a_world(a_plan("Conflux", "High", [
            a_line("WvW Skirmish Claim Ticket", source="currency", kind="earn", need=1500, have=364,
                   time="22 d", start_now=22, how="WvW skirmish rewards"),
            a_line("Gift of Battle", source="unknown", kind="earn", need=5, have=2,
                   time="about 24 h", how="the Gift of Battle reward track in WvW"),
            a_line("Ancient Bone", source="forge", kind="forge", how=FORGE, time="under 1 min"),
            a_line("Armored Scale", source="forge", kind="forge", how=FORGE, time="under 1 min"),
        ]))
        self.actions = command.actions_for(self.store, self.plans)

    def test_the_command_center_reads_the_plans_own_answer(self) -> None:
        by_step = {l.step: l for _, plan in [(None, self.plans["Conflux"])] for l in plan.lines}
        for action in self.actions:
            if len(action.lines) > 1:
                continue                      # one tick cannot stand for six steps
            with self.subTest(step=action.step):
                self.assertEqual(by_step[action.step].can_tick, action.can_tick)
                self.assertEqual(by_step[action.step].marked or "", action.marked)

    def test_a_folded_trip_is_never_his_to_tick(self) -> None:
        trip = next(a for a in self.actions if len(a.lines) > 1)
        self.assertFalse(trip.can_tick, "one tick cannot stand for every step of a trip")


class WhatTheApiTicksTests(unittest.TestCase):
    """A wing is four encounters and a dungeon four paths: the row counts them
    rather than answering yes or no to something he half did."""

    def setUp(self) -> None:
        from compass.account import AccountState, AreaStatus
        from compass.gamelists import Dungeon, Encounter, Path_, Wing

        self.lists = {
            "wings": [Wing(id="bastion_of_the_penitent", name="Bastion of the Penitent",
                           raid="Bastion of the Penitent", encounters=(
                               Encounter("cairn", "Cairn the Indomitable", True),
                               Encounter("mursaat_overseer", "Mursaat Overseer", True),
                               Encounter("samarog", "Samarog", True),
                               Encounter("deimos", "Deimos", True)))],
            "dungeons": [Dungeon(id="ascalonian_catacombs", name="Ascalonian Catacombs", paths=(
                Path_("ac_story", "Story mode", True), Path_("hodgins", "Hodgins", False),
                Path_("detha", "Detha", False), Path_("tzark", "Tzark", False)))],
            "rifts": [],
        }
        self.account = AccountState()
        for area in ("raids", "dungeons", "achievements"):
            self.account.areas[area] = AreaStatus(area, True, at="2026-09-13T12:00:00+00:00")
        self.account.raids = {"cairn", "twin_largos", "qadim"}
        self.account.dungeons = set()

    def said(self, kind: str, key: str) -> tuple[str, bool]:
        return command.api_progress(self.account, Activity(id="a", what="x", kind=kind, key=key),
                                    self.lists)

    def test_a_wing_added_whole_counts_its_parts_without_naming_them(self) -> None:
        """No noun: four of the thirty encounters are checkpoints, and the row
        is counting what he has done, not classifying it."""
        self.assertEqual(("1 of 4 done this week", False),
                         self.said("raid", "wing:bastion_of_the_penitent"))

    def test_a_dungeon_added_whole_counts_its_paths(self) -> None:
        self.assertEqual(("0 of 4 done today", False),
                         self.said("dungeon", "dungeon:ascalonian_catacombs"))

    def test_one_boss_answers_for_itself(self) -> None:
        self.assertEqual(("done this week", True), self.said("raid", "encounter:cairn"))
        self.assertEqual(("not done this week", False), self.said("raid", "encounter:deimos"))

    def test_one_path_answers_for_itself(self) -> None:
        self.assertEqual(("not done today", False), self.said("dungeon", "path:hodgins"))

    def test_a_wing_he_finished_says_so(self) -> None:
        self.account.raids = {"cairn", "mursaat_overseer", "samarog", "deimos"}
        self.assertEqual(("4 of 4 done this week", True),
                         self.said("raid", "wing:bastion_of_the_penitent"))

    def test_an_area_nobody_has_read_never_reads_as_none_done(self) -> None:
        from compass.account import AccountState

        self.account = AccountState()          # nothing observed at all
        self.assertEqual(("not read yet", False),
                         self.said("raid", "wing:bastion_of_the_penitent"))
        self.assertEqual(("not read yet", False),
                         self.said("dungeon", "dungeon:ascalonian_catacombs"))


class WhatARiftMapSaysTests(unittest.TestCase):
    def setUp(self) -> None:
        from compass.account import AccountState, AreaStatus
        from compass.gamelists import Rift

        self.lists = {"wings": [], "dungeons": [],
                      "rifts": [Rift(achievement_id=7061, name="Mount Maelstrom Incursions",
                                     map="Mount Maelstrom", tiers=5)]}
        self.account = AccountState()
        self.account.areas["achievements"] = AreaStatus("achievements", True,
                                                        at="2026-09-13T12:00:00+00:00")

    def said(self) -> tuple[str, bool]:
        return command.api_progress(self.account,
                                    Activity(id="a", what="Mount Maelstrom Incursions",
                                             kind="rift", key="rift:7061", cadence="weekly"),
                                    self.lists)

    def test_a_map_he_has_not_touched_this_week_says_so(self) -> None:
        self.assertEqual(("not started this week", False), self.said())

    def test_a_map_in_progress_counts_its_tiers(self) -> None:
        from compass.account import AchievementProgress

        self.account.achievements[7061] = AchievementProgress(
            achievement_id=7061, current=2, maximum=5, done=False)
        self.assertEqual(("2 of 5 this week", False), self.said())

    def test_a_map_he_finished_reads_as_finished(self) -> None:
        from compass.account import AchievementProgress

        self.account.achievements[7061] = AchievementProgress(
            achievement_id=7061, current=5, maximum=5, done=True)
        self.assertEqual(("5 of 5 this week", True), self.said())

    def test_unread_achievements_are_not_an_unstarted_week(self) -> None:
        from compass.account import AccountState

        self.account = AccountState()
        self.assertEqual(("not read yet", False), self.said())


class TheChecklistSaysWhenItWasReadTests(unittest.TestCase):
    """A list read before a reset is not today's list, and the only way to tell
    one from the other is to say when it was read."""

    def setUp(self) -> None:
        self.store, self.plans = a_world(a_plan("Conflux", "High", [a_line("Bought thing")]))

    def said(self, minutes: float | None) -> str:
        """The game's lists read ``minutes`` before NOW - their own read since block 40 (section 6), never the newest
        file of any job: a holdings read a minute old changes nothing here."""
        from compass.account import AccountState, AreaStatus

        account = AccountState()
        account.account_at = (NOW - _dt.timedelta(minutes=1)).isoformat()
        if minutes is not None:
            read = (NOW - _dt.timedelta(minutes=minutes)).isoformat()
            for area in ("dailycrafting", "wizardsvault_daily", "wizardsvault_weekly"):
                account.areas[area] = AreaStatus(area, True, at=read, last_observed=read)
        return command.checklist(account, Mine(), self.store, self.plans, {}, NOW, judged={})["subline"]

    def test_the_subline_carries_the_read_time(self) -> None:
        self.assertTrue(self.said(12).endswith(" · read 12 minutes ago"), self.said(12))

    def test_one_minute_is_a_minute(self) -> None:
        self.assertTrue(self.said(1).endswith(" · read just now"), self.said(1))
        self.assertTrue(self.said(2).endswith(" · read 2 minutes ago"), self.said(2))

    def test_hours_and_days_when_it_has_been_longer(self) -> None:
        self.assertTrue(self.said(200).endswith(" · read 3.3 hours ago"), self.said(200))
        self.assertTrue(self.said(5000).endswith(" · read 3.5 days ago"), self.said(5000))

    def test_never_read_says_so_rather_than_pretending_to_be_fresh(self) -> None:
        self.assertTrue(self.said(None).endswith(" · not read yet"), self.said(None))

    def test_the_day_is_still_the_first_thing_it_says(self) -> None:
        self.assertTrue(self.said(12).startswith("Sunday 13 September"), self.said(12))


class TheGaugesFollowTheListTests(unittest.TestCase):
    """A gauge's position is the rank of its Do next line, never its project.

    Two projects, two long jobs each: one start-now, one not.  Grouped by
    project the bars would read tickets, battle, insights, mosaics; in the order
    of the list they read tickets, insights, battle, mosaics, because the two
    start-now lines lead.
    """

    def setUp(self) -> None:
        high = a_plan("Conflux", "High", [
            a_line("WvW Skirmish Claim Ticket", source="currency", kind="earn", need=1500, have=364,
                   get="1,136 WvW Skirmish Claim Ticket", time="22 d", start_now=22,
                   how="WvW skirmish rewards"),
            a_line("Gift of Battle", source="currency", kind="earn", need=5, have=2,
                   get="3 Gift of Battle", time="about 24 h",
                   how="the Gift of Battle reward track in WvW - World versus World (about 8 h)"),
        ])
        medium = a_plan("Coalescence", "Medium", [
            a_line("Legendary Insight", source="currency", kind="earn", need=150, have=64,
                   get="86 Legendary Insight", time="8 d", start_now=8, how="raids"),
            a_line("Elegy Mosaic", source="currency", kind="earn", need=1050, have=65,
                   get="985 Elegy Mosaic", time="pace not measured yet",
                   how="one of 30 events and bounties"),
        ])
        self.store, self.plans = a_world(high, medium)
        self.actions = command.actions_for(self.store, self.plans)

    def test_the_bars_read_in_the_order_of_the_lines(self) -> None:
        self.assertEqual(["WvW Skirmish Claim Ticket", "Legendary Insight",
                          "Gift of Battle", "Elegy Mosaic"],
                         [g.what for g in command.gauges_for(self.store, self.plans)])

    def test_every_bar_sits_at_the_rank_of_its_line(self) -> None:
        ranks = {a.step: a.number for a in self.actions}
        numbers = [ranks[g.what] for g in command.gauges_for(self.store, self.plans)]
        self.assertEqual(sorted(numbers), numbers, "the bars follow the list, top to bottom")

    def test_the_screen_shows_them_in_that_order_too(self) -> None:
        said = command.build(self.store, self.plans, now=NOW)
        self.assertEqual(["WvW Skirmish Claim Ticket", "Legendary Insight",
                          "Gift of Battle", "Elegy Mosaic"],
                         [b["what"] for b in said["gauges"]["bars"]])


class TheMapPanelTests(unittest.TestCase):
    """The space reserved on 13 September, filled by the map on 15 September."""

    def test_it_carries_the_maps_own_words(self) -> None:
        panel = command.map_panel()
        self.assertEqual("Live map", panel["title"])
        self.assertEqual("the map you are on, your position, the timed things on it, the fixed "
                         "places, WvW objectives live when you are there", panel["subline"])
        self.assertEqual("Click a waypoint chip on the left and a pin marks it here.", panel["pin"])
        self.assertEqual("Open the map in its own window", panel["button"])

    def test_and_they_are_the_maps_words_not_a_second_copy_of_them(self) -> None:
        from compass.screens import map as mapscreen

        self.assertIs(command.MAP_TITLE, mapscreen.TITLE)
        self.assertIs(command.MAP_SUBLINE, mapscreen.SUBLINE)
        self.assertIs(command.MAP_BUTTON, mapscreen.BUTTON)

    def test_nothing_says_it_is_unbuilt_any_more(self) -> None:
        self.assertNotIn("box", command.map_panel())
        self.assertNotIn("later", command.map_panel())


class TodayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.store, self.plans = a_world(a_plan("Conflux", "High", [a_line("Bought thing")]))

    def test_the_checklist_says_the_day_and_both_halves(self) -> None:
        said = command.checklist(None, Mine(), self.store, self.plans, {}, NOW)
        self.assertEqual("Today's checklist", said["title"])
        self.assertTrue(said["subline"].startswith("Sunday 13 September · ticked by the API"))
        self.assertEqual("The game's lists", said["game_lists"])
        self.assertEqual("Your list", said["your_list"])
        # The add row and its note moved to the Appointments box with his own rows (block 40, section 3).
        self.assertNotIn("note", said)
        self.assertNotIn("add_box", said)
        box = command.appointments(self.store, self.plans, Mine(), {}, NOW)
        self.assertIn("Map chests, world bosses, fractals, dungeons and raids are ticked by the API",
                      box["note"])
        self.assertEqual("add an activity: search, or type your own words · daily, weekly or once · "
                         "a time if it has one", box["add_box"])

    def test_an_area_nobody_has_read_says_so_and_never_zero(self) -> None:
        rows = {r["name"]: r for r in command.checklist(None, Mine(), self.store, self.plans, {}, NOW)["rows"]}
        self.assertEqual("not read yet", rows["Wizard's Vault, daily"]["state"])
        self.assertEqual("the recorder reads these every 30 minutes; nothing read yet",
                         rows["Wizard's Vault, daily"]["detail"])
        self.assertEqual("not read yet", rows["Daily crafts"]["state"])

    def test_the_vault_reads_as_the_game_shows_it_once_it_is_read(self) -> None:
        from compass.account import AccountState, AreaStatus

        account = AccountState()
        account.areas["wizardsvault_daily"] = AreaStatus("wizardsvault_daily", True)
        account.wizardsvault_daily = {"meta_progress_current": 2, "meta_progress_complete": 3,
                                      "objectives": [
                                          {"title": "Complete 3 events", "progress_current": 3,
                                           "progress_complete": 3},
                                          {"title": "Kill 12 enemies", "progress_current": 4,
                                           "progress_complete": 12}]}
        row = command.vault_row(account, "daily")
        self.assertEqual("1 of 2 done", row["state"])
        self.assertIn("not yet: Kill 12 enemies", row["detail"])
        self.assertIn("the daily meta is 2 of 3", row["detail"])

    def test_a_meta_past_its_bar_says_done_and_still_says_the_count(self) -> None:
        """The Vault counts every objective completed, not only the meta's own,
        so a finished week answers 7 of 6.  "7 of 6" alone is a number, not a
        sentence; "done" alone hides a count he chooses by."""
        from compass.account import AccountState, AreaStatus

        account = AccountState()
        account.areas["wizardsvault_weekly"] = AreaStatus("wizardsvault_weekly", True)
        account.wizardsvault_weekly = {"meta_progress_current": 7, "meta_progress_complete": 6,
                                       "meta_reward_claimed": True,
                                       "objectives": [{"title": "Complete a Convergence",
                                                       "progress_current": 0, "progress_complete": 1}]}
        row = command.vault_row(account, "weekly")
        self.assertIn("the weekly meta is done, 7 of 6", row["detail"])

    def test_a_meta_exactly_on_its_bar_is_done_too(self) -> None:
        from compass.account import AccountState, AreaStatus

        account = AccountState()
        account.areas["wizardsvault_daily"] = AreaStatus("wizardsvault_daily", True)
        account.wizardsvault_daily = {"meta_progress_current": 4, "meta_progress_complete": 4,
                                      "objectives": []}
        self.assertIn("the daily meta is done, 4 of 4", command.vault_row(account, "daily")["detail"])

    def test_a_meta_short_of_its_bar_says_how_short(self) -> None:
        from compass.account import AccountState, AreaStatus

        account = AccountState()
        account.areas["wizardsvault_daily"] = AreaStatus("wizardsvault_daily", True)
        account.wizardsvault_daily = {"meta_progress_current": 3, "meta_progress_complete": 4,
                                      "objectives": []}
        said = command.vault_row(account, "daily")["detail"]
        self.assertIn("the daily meta is 3 of 4", said)
        self.assertNotIn("done", said)

    def test_his_own_activity_is_his_to_tick(self) -> None:
        """In the Appointments box since block 40 (section 3; the picture's P3 row 5): his words, "back at" the
        reset, his own chip, "Written in your own words." - and off the checklist."""
        mine = Mine(path=Mine.file(self.root / "state"))
        mine.add("Bjora Marches, the eternal ice circle", cadence="daily")
        self.assertEqual([], command.checklist(None, mine, self.store, self.plans, {}, NOW)["yours"])
        row = command.appointments(self.store, self.plans, mine, {}, NOW)["yours"][0]
        self.assertEqual("Bjora Marches, the eternal ice circle", row["what"])
        self.assertEqual("☐ tick it yourself", row["tick"]["text"])
        self.assertFalse(row["tick"]["by_api"])
        self.assertEqual("☐ tick it yourself Written in your own words.", row["said"])
        mine.tick(mine.activities[0].id, now=NOW)
        again = command.appointments(self.store, self.plans, mine, {}, NOW)["yours"][0]
        self.assertEqual("☑ done today, you said", again["tick"]["text"])

    def test_appointments_say_the_two_empty_states(self) -> None:
        said = command.appointments(self.store, self.plans, Mine(), {}, NOW)
        self.assertEqual("None of your plans needs a timed meta today.", said["none_needed"])
        self.assertEqual("Pinned by you: none yet.", said["none_pinned"])
        self.assertEqual("pin something you always run: search", said["pin_box"])
        self.assertEqual([], said["needed"])
        self.assertEqual([], said["pinned"])

    def test_a_pinned_event_says_when_it_starts_and_where_to_go(self) -> None:
        """The owner's row, word for word: when it starts, how often it comes
        round, where it is - and no duration anywhere."""
        mine = Mine(path=Mine.file(self.root / "state"))
        mine.pin("Chak Gerent", kind="event")
        events = {"Chak Gerent": {"offset": "02:30", "repeat": "02:00", "duration": 16,
                                  "location": "Tangled Depths", "waypoint": "[&BPUHAAA=]"}}
        row = command.appointments(self.store, self.plans, mine, events, NOW)["pinned"][0]
        self.assertEqual("Chak Gerent", row["what"])
        self.assertRegex(row["when"], r"^next at \d\d:\d\d, every 2 hours$")
        self.assertEqual("Tangled Depths", row["where"])
        self.assertEqual("[&BPUHAAA=]", row["waypoint"])

    def test_no_appointment_row_carries_a_duration(self) -> None:
        mine = Mine(path=Mine.file(self.root / "state"))
        mine.pin("Chak Gerent", kind="event")
        events = {"Chak Gerent": {"offset": "02:30", "repeat": "02:00", "duration": 16,
                                  "location": "Tangled Depths", "waypoint": "[&BPUHAAA=]"}}
        said = command.appointments(self.store, self.plans, mine, events, NOW)
        for row in said["needed"] + said["pinned"]:
            for word in ("minute", "16", " to ", "lasts"):
                self.assertNotIn(word, row["when"], row)

    def test_an_event_the_schedule_cannot_time_says_so(self) -> None:
        mine = Mine(path=Mine.file(self.root / "state"))
        mine.pin("Something", kind="event")
        row = command.appointments(self.store, self.plans, mine, {}, NOW)["pinned"][0]
        self.assertEqual("no time on record", row["when"])

    def test_the_next_window_is_worked_out_from_the_schedule(self) -> None:
        window = estreya.next_window({"offset": "00:25", "repeat": "02:00", "duration": "5"}, NOW)
        self.assertEqual((_dt.datetime(2026, 9, 13, 12, 25, tzinfo=_dt.timezone.utc),
                          _dt.datetime(2026, 9, 13, 12, 30, tzinfo=_dt.timezone.utc)), window)
        self.assertIsNone(estreya.next_window({"offset": "00:25"}, NOW), "no repeat, no window")

    def test_how_often_it_comes_round_is_said_in_words(self) -> None:
        self.assertEqual("every 2 hours", estreya.how_often({"repeat": "02:00"}))
        self.assertEqual("every hour", estreya.how_often({"repeat": "01:00"}))
        self.assertEqual("every 30 minutes", estreya.how_often({"repeat": "00:30"}))
        self.assertEqual("once a day", estreya.how_often({"repeat": "01.00:00"}))
        self.assertEqual("", estreya.how_often({}))


class HisOwnFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.mine = Mine.load(self.root / "state")

    def test_what_he_adds_is_kept_in_his_own_file(self) -> None:
        self.mine.add("Bjora Marches, the eternal ice circle", cadence="daily")
        self.mine.pin("Dragon's End", kind="event", key="Dragon's End")
        again = Mine.load(self.root / "state")
        self.assertEqual(["Bjora Marches, the eternal ice circle"], [a.what for a in again.activities])
        self.assertEqual(["Dragon's End"], [p.what for p in again.pins])
        held = json.loads(Mine.file(self.root / "state").read_text(encoding="utf-8"))
        self.assertIn("Yours: nothing Compass fetches ever changes this file.", held["what"])

    def test_the_same_thing_twice_is_one_thing(self) -> None:
        self.mine.add("Dragonstorm")
        self.mine.add("dragonstorm")
        self.assertEqual(1, len(self.mine.activities))

    def test_a_weekly_tick_is_a_week_not_a_day(self) -> None:
        made = self.mine.add("Raids", kind="raid", cadence="weekly", key="vale_guardian")
        self.mine.tick(made.id, now=NOW)
        self.assertTrue(made.ticked(NOW))
        self.assertTrue(made.ticked(NOW + _dt.timedelta(hours=6)), "still this week")
        self.assertFalse(made.ticked(NOW + _dt.timedelta(days=8)), "next week is a new tick")

    def test_how_often_has_to_be_one_of_the_three(self) -> None:
        with self.assertRaises(ValueError):
            self.mine.add("Something", cadence="fortnightly")

    def test_taking_one_off_the_list(self) -> None:
        made = self.mine.add("Dragonstorm")
        self.assertTrue(self.mine.remove(made.id))
        self.assertEqual([], Mine.load(self.root / "state").activities)


class WhileItIsStillReadingTests(unittest.TestCase):
    """A plan is about a minute's work, and he watched five empty boxes for it."""

    def screen(self, **kw):
        return command.build(ProjectStore([]), {}, reading=True, now=NOW, **kw)

    def test_the_intro_says_how_long_it_took_last_time(self) -> None:
        said = self.screen(reading_seconds=58.4)["intro"]
        self.assertEqual("Working out what to do next. This reads every project's plan; "
                         "last time it took 58 seconds.", said)

    def test_with_nothing_measured_it_says_that_rather_than_a_number(self) -> None:
        """"a few seconds" was sixty-nine on his machine; a typed number is a
        guess wearing a measurement's clothes."""
        said = self.screen(reading_seconds=None)["intro"]
        self.assertIn("this is the first time, so how long is not on record yet", said)
        self.assertNotIn("seconds.", said)

    def test_do_next_says_which_plan_it_is_on(self) -> None:
        store = ProjectStore([Project(name="Conflux", kind="item"),
                              Project(name="Coalescence", kind="item")])
        said = command.build(store, {}, reading=True, reading_project="Conflux", now=NOW)
        self.assertEqual("Reading Conflux's plan, 1 of 2", said["reading_what"])

    def test_with_no_project_named_it_still_says_what_it_is_doing(self) -> None:
        self.assertEqual("Reading your projects' plans", self.screen()["reading_what"])

    def test_the_gauges_say_they_are_waiting_rather_than_standing_empty(self) -> None:
        self.assertIn("filled in when the plans are read", self.screen()["gauges"]["subline"])

    def test_the_three_panels_that_need_no_plan_are_answered_anyway(self) -> None:
        said = self.screen()
        self.assertIn("checklist", said)
        self.assertIn("appointments", said)
        self.assertIn("gauges", said)

    def test_once_they_are_read_nothing_says_it_is_reading(self) -> None:
        said = command.build(ProjectStore([]), {}, now=NOW)
        self.assertFalse(said["reading"])
        self.assertEqual("", said["intro"])
        self.assertNotIn("filled in when the plans are read", said["gauges"]["subline"])


class TheWholeScreenTests(unittest.TestCase):
    def test_it_builds_every_panel_the_board_draws(self) -> None:
        root = temp_root()
        ref, market = build_world(root)
        store, plans = a_world(a_plan("Conflux", "High", [a_line("Bought thing")]))
        built = command.build(store, plans, account=None, mine=Mine(), names=ref.items,
                              events={}, now=NOW)
        self.assertEqual("Command Center", built["title"])
        # "shut" since block 11, section 9: what the game is stopping, which a
        # board that lists only what can be done now never showed.
        self.assertEqual({"title", "do_next", "map", "gauges", "shut", "appointments", "checklist",
                          "reading", "intro", "reading_what", "quiet"}, set(built))
        self.assertFalse(built["reading"], "the plans are built, so nothing is being read")
        self.assertEqual("", built["intro"])
        self.assertEqual("", built["reading_what"])
        self.assertEqual("Do next", built["do_next"]["title"])
        self.assertIn("· 6 shown", built["do_next"]["subline"])
        # Every cost on this panel rests on prices, and the panel says how old
        # they are rather than leaving him to take them for this minute.
        self.assertTrue(built["do_next"]["subline"].endswith(
            "prices: nothing on record says when these were taken"),
            built["do_next"]["subline"])
        self.assertEqual([c["label"] for c in built["do_next"]["columns"]],
                         ["", "project", "what", "time", "marked done by"])
        self.assertEqual("view the rest", built["do_next"]["view_the_rest"])
        self.assertEqual("plan ↗", built["do_next"]["plan_link"])
        self.assertEqual("☐ I did this in game", built["do_next"]["tick"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
