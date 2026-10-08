"""The phone's plan answers say the true age of the prices (block 53, section 1(a); question 394 of 8 Oct, the block-52
report's Finding 1).

His door's log, 7 October 14:25: four unlock answers "from Compass (prices from 00:25, 26.6 days ago ...)" while the
gold prices were minutes old.  The age is the oldest of the market's prices and what each currency the plan pays in
rests on; the pass behind the screen checked every rate against the prices of the moment and SKIPPED one whose spent
prices did not move without writing down that it had looked - so a rate still right kept its first stamp - and a goal
planned for the phone that is not one of his projects never went through the pass at all, so its currencies kept the
rates file's own 11 September stamp.  The window hid it: opening the Projects screen works every rate out again.

Now a rate the pass checks and finds unmoved is written down as checked against those prices ("checked_against",
saved with the rate), what it rests on is the newer of its own stamp and that one, a rate never checked keeps its own
stamp, and a goal's plan goes through the same pass - behind the answer, never in front of it.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from compass.graph.currencies import COIN_ID, GEM_ID, CurrencyRate, CurrencyRates, Rung
from compass.graph.factory import note_the_checked, prices_behind_the_rates, rates_path, rests_on, stale_currencies

from tests.test_the_rates_follow_what_they_rest_on import OLD, SWEEP, World, derived

NEWER = "2026-10-08T03:22:26+00:00"


def _his_world(test: unittest.TestCase) -> World:
    world = World(test)
    world.market.prices_at = NEWER
    return world


class TheStampTests(unittest.TestCase):
    def test_a_rate_checked_and_found_unmoved_is_stamped_with_the_prices_it_was_checked_against(self) -> None:
        world = _his_world(self)
        rate = derived(15, world.spent)
        world.graph.currency_rates.rates[15] = rate
        self.assertEqual({15}, note_the_checked(world.graph, [15]))
        self.assertEqual(NEWER, rate.checked_against)
        self.assertEqual(OLD, rate.priced_from, "its own stamp is not touched: it was not worked out again")

    def test_the_same_prices_are_not_stamped_twice(self) -> None:
        world = _his_world(self)
        world.graph.currency_rates.rates[15] = derived(15, world.spent)
        note_the_checked(world.graph, [15])
        self.assertEqual(set(), note_the_checked(world.graph, [15]))

    def test_a_rate_whose_spent_prices_moved_is_not_stamped(self) -> None:
        world = _his_world(self)
        rate = derived(15, world.spent)
        world.graph.currency_rates.rates[15] = rate
        world.move_the_price()
        self.assertEqual(set(), note_the_checked(world.graph, [15]))
        self.assertEqual("", rate.checked_against)

    def test_a_rate_that_never_kept_its_prices_is_not_stamped(self) -> None:
        world = _his_world(self)
        rate = derived(15, None)
        world.graph.currency_rates.rates[15] = rate
        self.assertEqual(set(), note_the_checked(world.graph, [15]), "his September rates: worked out, not stamped")

    def test_gold_the_gem_his_own_figures_and_a_rate_with_no_figure_are_never_stamped(self) -> None:
        world = _his_world(self)
        rates = world.graph.currency_rates.rates
        rates[COIN_ID] = CurrencyRate(COIN_ID, "Coin", "coin", [Rung(1, 1, 1, ())], priced_from=OLD)
        rates[GEM_ID] = CurrencyRate(GEM_ID, "Gem", "exchange", [Rung(100, 100, 9000, ())], priced_from=OLD)
        rates[50] = CurrencyRate(50, "Festival Token", "override", [Rung(1, 1, 9, ())], priced_from=OLD)
        rates[60] = CurrencyRate(60, "Nothing", "derived", [], priced_from=OLD, spent_prices=dict(world.spent))
        self.assertEqual(set(), note_the_checked(world.graph, [COIN_ID, GEM_ID, 50, 60]))

    def test_only_what_was_asked_about(self) -> None:
        world = _his_world(self)
        world.graph.currency_rates.rates[15] = derived(15, world.spent)
        world.graph.currency_rates.rates[16] = derived(16, world.spent)
        self.assertEqual({16}, note_the_checked(world.graph, [16]))
        self.assertEqual("", world.graph.currency_rates.rates[15].checked_against)

    def test_the_stamp_never_makes_a_rate_stale_or_fresh_for_the_pass(self) -> None:
        world = _his_world(self)
        rate = derived(15, world.spent)
        world.graph.currency_rates.rates[15] = rate
        before = stale_currencies(world.graph, [15])
        note_the_checked(world.graph, [15])
        self.assertEqual(before, stale_currencies(world.graph, [15]))


class TheAgeTests(unittest.TestCase):
    def test_a_rate_checked_then_moved_is_as_old_as_the_prices_it_was_checked_against(self) -> None:
        world = _his_world(self)
        rate = derived(15, world.spent)
        world.graph.currency_rates.rates[15] = rate
        note_the_checked(world.graph, [15])
        world.move_the_price()
        world.market.prices_at = "2026-10-08T04:16:30+00:00"
        self.assertEqual(NEWER, rests_on(rate, world.graph), "the newest prices the figure agrees with")
        self.assertEqual(NEWER, prices_behind_the_rates(world.graph, [15]))

    def test_a_rate_never_checked_keeps_its_own_stamp(self) -> None:
        world = _his_world(self)
        rate = derived(15, world.spent)
        world.move_the_price()
        self.assertEqual(OLD, rests_on(rate, world.graph))

    def test_the_newer_of_the_two_an_older_check_never_ages_it(self) -> None:
        world = _his_world(self)
        rate = derived(15, world.spent, priced_from=NEWER)
        rate.checked_against = OLD
        world.move_the_price()
        self.assertEqual(NEWER, rests_on(rate, world.graph))

    def test_a_rate_with_no_stamp_of_its_own_checked_rests_on_the_check_not_the_file(self) -> None:
        world = _his_world(self)
        rate = derived(15, world.spent, priced_from="")
        rate.checked_against = NEWER
        world.move_the_price()
        world.market.prices_at = "2026-10-08T04:16:30+00:00"
        self.assertEqual(NEWER, rests_on(rate, world.graph, world.graph.currency_rates.priced_from))


class TheFileTests(unittest.TestCase):
    def test_saved_with_the_rate_and_read_back(self) -> None:
        rate = CurrencyRate(15, "Token", "derived", [Rung(1, 1, 5, ())], priced_from=OLD, checked_against=NEWER)
        self.assertEqual(NEWER, rate.to_dict()["checked_against"])
        self.assertEqual(NEWER, CurrencyRate.from_dict(rate.to_dict()).checked_against)
        self.assertEqual("", CurrencyRate.from_dict({"currency_id": 15}).checked_against, "an older file: never checked")

    def test_in_the_rates_file(self) -> None:
        world = _his_world(self)
        world.graph.currency_rates.rates[15] = derived(15, world.spent)
        note_the_checked(world.graph, [15])
        path = rates_path(world.settings)
        world.graph.currency_rates.save(path)
        said = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(NEWER, said["rates"]["15"]["checked_against"])


class ThePassTests(unittest.TestCase):
    """AppState._price_the_plans_later: the window's and the door's pass behind the screen."""

    def setUp(self) -> None:
        from tests.test_alerts_sound_at_once import a_window

        self.app = a_window()
        self.addCleanup(self.app._stop.set)
        self.world = _his_world(self)
        self.rate = derived(15, self.world.spent)
        self.world.graph.currency_rates.rates[15] = self.rate
        self.started: list[str] = []
        patch = mock.patch.object(self.app, "_run_plan_pricing",
                                  lambda graph, plans, now_asked=False: self.started.append("walk"))
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch("compass.server.currencies_a_plan_pays_in", lambda plans, graph: {15})
        patch.start()
        self.addCleanup(patch.stop)

    def _wait(self) -> None:
        deadline = time.monotonic() + 3
        while not self.started and time.monotonic() < deadline:
            time.sleep(0.02)

    def test_an_unmoved_rate_is_stamped_saved_and_no_walk_starts(self) -> None:
        self.app._price_the_plans_later(self.world.graph, [])
        self.assertEqual(NEWER, self.rate.checked_against)
        said = json.loads(rates_path(self.app.settings).read_text(encoding="utf-8"))
        self.assertEqual(NEWER, said["rates"]["15"]["checked_against"])
        time.sleep(0.1)
        self.assertEqual([], self.started, "a compare, no walk")

    def test_a_rate_whose_spent_prices_moved_is_worked_out_again_as_before(self) -> None:
        self.world.move_the_price()
        self.rate.worked_at = (_dt.datetime.now(tz=_dt.timezone.utc) - _dt.timedelta(hours=2)).isoformat()
        self.app._price_the_plans_later(self.world.graph, [])
        self._wait()
        self.assertEqual(["walk"], self.started)
        self.assertEqual("", self.rate.checked_against)
        self.assertFalse(rates_path(self.app.settings).exists(), "nothing stamped, nothing saved")

    def test_the_projects_screen_still_works_them_out_at_once(self) -> None:
        self.world.move_the_price()
        self.app._price_the_plans_later(self.world.graph, [], now_asked=True)
        self._wait()
        self.assertEqual(["walk"], self.started)


class TheGoalsPlanGoesThroughThePassTests(unittest.TestCase):
    """A goal the phone plans beside his projects (unlock, plan_goal): its plans go through the pass, behind the
    answer."""

    def test_the_pass_is_asked_after_the_goal_is_planned(self) -> None:
        from compass.mcp import tools as questions_module
        from compass.mcp.tools import Questions

        from tests.test_questions_answers import FakeWorld

        graph = SimpleNamespace(reference=SimpleNamespace(items={}, currencies={}), account=None)
        asked: list[list] = []

        class Store:
            active, finished, projects = [], [], []

            def add(self, project):  # noqa: ANN001, ANN202
                self.projects.append(project)

        state = SimpleNamespace(
            snapshot=lambda: (graph, None), stage="ready", project_store=Store,
            achievements=lambda: {}, requirements=lambda: None, project_index=lambda earned: None,
            acquisition_text=lambda: {}, masteries=lambda: {}, events=lambda: {}, event_facts=lambda: {},
            seen_today=lambda: {}, prices_behind_the_plans=lambda g, p: "", pricing_now=lambda: False,
            settings=SimpleNamespace(storage=SimpleNamespace(state_directory="unused")),
            _engine_lock=threading.Lock(),
            _price_the_plans_later=lambda g, plans: asked.append(list(plans)))
        questions = Questions(FakeWorld(state))
        plan = SimpleNamespace(lines=[], summary=None)
        job = {"match": {"name": "Obsidian Light Gloves", "kind": "item", "item_id": 1}}
        with mock.patch("compass.projects.plan_all", return_value=({"Obsidian Light Gloves": plan}, None)), \
                mock.patch("compass.projects.EarnedTable.load", return_value=None), \
                mock.patch("compass.projects.overlaps", return_value=[]), \
                mock.patch("compass.projects.what_he_holds", return_value={}), \
                mock.patch("compass.recipes.forged_at", return_value=None), \
                mock.patch("compass.screens.projects.build", return_value=SimpleNamespace(lines=[])):
            questions_module.Questions._work_out_goal(questions, job)
        self.assertNotIn("error", job, job.get("error"))
        self.assertEqual([[plan]], asked)


if __name__ == "__main__":
    unittest.main()
