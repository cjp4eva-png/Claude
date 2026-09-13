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

from compass.command import Mine
from compass.graph import Graph
from compass.projects import PlanBuilder, Project, ProjectStore
from compass.projects.plan import Line, Plan
from compass.screens import command

from tests.compass_support import make_settings, temp_root
from tests.test_projects_plan import build_world

NOW = _dt.datetime(2026, 9, 13, 12, 0, tzinfo=_dt.timezone.utc)

BURN_RAZOR = ("Legendary Retired Commander Burn Razor, Armistice Bastion; nearest waypoint "
              "Mist Portals Waypoint (Armistice Bastion)")
FORGE = "any Mystic Forge, Lion's Arch, Mystic Plaza"
BABYRASTA = "Babyrasta, Weaponsmith 500, any crafting station"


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
        self.assertEqual(FORGE, trip.where)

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


class TheMapPanelTests(unittest.TestCase):
    def test_it_says_what_it_is_for_rather_than_standing_empty(self) -> None:
        panel = command.map_panel()
        self.assertEqual("Live map", panel["title"])
        self.assertIn("Not built yet. This space is the map", panel["box"])
        self.assertIn("reads your position from the game on CHINO-DESKTOP", panel["box"])
        self.assertEqual("Click a waypoint chip on the left and a pin marks it here.", panel["pin"])
        self.assertEqual("Open the map in its own window", panel["button"])
        self.assertEqual("comes with the map work", panel["later"])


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
        self.assertIn("Map chests, world bosses, fractals, dungeons and raids are ticked by the API",
                      said["note"])
        self.assertEqual("add an activity: search, or type your own words · daily, weekly or once · "
                         "a time if it has one", said["add_box"])

    def test_an_area_nobody_has_read_says_so_and_never_zero(self) -> None:
        rows = {r["name"]: r for r in command.checklist(None, Mine(), self.store, self.plans, {}, NOW)["rows"]}
        self.assertEqual("not read yet", rows["Wizard's Vault, daily"]["state"])
        self.assertEqual("the recorder does not read the daily objectives yet; it will",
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

    def test_a_meta_past_its_bar_is_done_not_seven_of_six(self) -> None:
        """The Vault counts every objective completed, not only the meta's own,
        so a finished week answers 7 of 6 - which is a number, not a sentence."""
        from compass.account import AccountState, AreaStatus

        account = AccountState()
        account.areas["wizardsvault_weekly"] = AreaStatus("wizardsvault_weekly", True)
        account.wizardsvault_weekly = {"meta_progress_current": 7, "meta_progress_complete": 6,
                                       "meta_reward_claimed": True,
                                       "objectives": [{"title": "Complete a Convergence",
                                                       "progress_current": 0, "progress_complete": 1}]}
        row = command.vault_row(account, "weekly")
        self.assertIn("the weekly meta is done", row["detail"])
        self.assertNotIn("7 of 6", row["detail"])

    def test_his_own_activity_is_his_to_tick(self) -> None:
        mine = Mine(path=Mine.file(self.root / "state"))
        mine.add("Bjora Marches, the eternal ice circle", cadence="daily")
        said = command.checklist(None, mine, self.store, self.plans, {}, NOW)
        row = said["yours"][0]
        self.assertEqual("Bjora Marches, the eternal ice circle", row["name"])
        self.assertEqual("☐ I did this today", row["state"])
        self.assertFalse(row["by_api"])
        self.assertIn("daily · your own words, typed by you; the API cannot see it, so you tick it",
                      row["detail"])
        mine.tick(mine.activities[0].id, now=NOW)
        again = command.checklist(None, mine, self.store, self.plans, {}, NOW)["yours"][0]
        self.assertEqual("☑ done today, you said", again["state"])

    def test_appointments_say_the_two_empty_states(self) -> None:
        said = command.appointments(self.store, self.plans, Mine(), {}, NOW)
        self.assertEqual("None of your plans needs a timed meta today.", said["none_needed"])
        self.assertEqual("Pinned by you: none yet.", said["none_pinned"])
        self.assertEqual("pin something you always run: search", said["pin_box"])
        self.assertEqual([], said["needed"])
        self.assertEqual([], said["pinned"])

    def test_a_pinned_event_says_when_it_next_runs(self) -> None:
        mine = Mine(path=Mine.file(self.root / "state"))
        mine.pin("Dragon's End", kind="event")
        events = {"Dragon's End": {"offset": "01:30", "repeat": "02:00", "duration": "25"}}
        said = command.appointments(self.store, self.plans, mine, events, NOW)
        self.assertEqual("Dragon's End", said["pinned"][0]["what"])
        self.assertRegex(said["pinned"][0]["when"], r"^\d\d:\d\d to \d\d:\d\d$")

    def test_the_next_window_is_worked_out_from_the_schedule(self) -> None:
        window = command.next_window({"offset": "00:25", "repeat": "02:00", "duration": "5"}, NOW)
        self.assertEqual((_dt.datetime(2026, 9, 13, 12, 25, tzinfo=_dt.timezone.utc),
                          _dt.datetime(2026, 9, 13, 12, 30, tzinfo=_dt.timezone.utc)), window)
        self.assertIsNone(command.next_window({"offset": "00:25"}, NOW), "no repeat, no window")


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


class TheWholeScreenTests(unittest.TestCase):
    def test_it_builds_every_panel_the_board_draws(self) -> None:
        root = temp_root()
        ref, market = build_world(root)
        store, plans = a_world(a_plan("Conflux", "High", [a_line("Bought thing")]))
        built = command.build(store, plans, account=None, mine=Mine(), names=ref.items,
                              events={}, now=NOW)
        self.assertEqual("Command Center", built["title"])
        self.assertEqual({"title", "do_next", "map", "gauges", "appointments", "checklist"},
                         set(built))
        self.assertEqual("Do next", built["do_next"]["title"])
        self.assertTrue(built["do_next"]["subline"].endswith("· 6 shown"))
        self.assertEqual([c["label"] for c in built["do_next"]["columns"]],
                         ["", "project", "what", "time", "marked done by"])
        self.assertEqual("view the rest", built["do_next"]["view_the_rest"])
        self.assertEqual("plan ↗", built["do_next"]["plan_link"])
        self.assertEqual("☐ I did this in game", built["do_next"]["tick"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
