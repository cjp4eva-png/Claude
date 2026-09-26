"""The plans: rebuilt behind the screen when their data moves, the kept ones served
meanwhile, one build at a time (block 22, section 3; list item 117).

Every prices sweep (every 5 minutes), every account read (every 10), a recipe, a
project saved and a merge of his projects threw the plans away and rebuilt nothing,
so most Projects clicks a few minutes apart paid the whole build at the click - 15 to
28 seconds in his words.  Now the plans are kept, said to be stale, and worked out
again behind the screen; the page shows the kept ones with their time and "being
worked out again", and redraws by itself when the new ones land.
"""

from __future__ import annotations

import re
import threading
import time
import unittest
from pathlib import Path

import compass.server as server_module
from compass.projects import Project, ProjectStore
from compass.screens import projects as projects_screen
from compass.server import AppState

from tests.compass_support import make_settings, temp_root
from tests.test_graph import build_world

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
REAL_PLAN_ALL = server_module.plan_all


class CountedPlanAll:
    """plan_all, counted, and held at a gate when one is set."""

    def __init__(self) -> None:
        self.calls = 0
        self.started = threading.Event()
        self.gate: threading.Event | None = None

    def __call__(self, *args, **kw):  # noqa: ANN002, ANN003, ANN204
        self.calls += 1
        self.started.set()
        if self.gate is not None:
            self.gate.wait(30)
        return REAL_PLAN_ALL(*args, **kw)


def until(condition, seconds: float = 30.0) -> bool:  # noqa: ANN001
    ends = time.monotonic() + seconds
    while time.monotonic() < ends:
        if condition():
            return True
        time.sleep(0.02)
    return False


class APlannedWorld(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        self.state = AppState(make_settings(self.root))
        self.state.load()
        self.state.save_projects(ProjectStore([Project(name="Thing", item_id=1)]))
        self.counted = CountedPlanAll()
        server_module.plan_all = self.counted
        self.first = self.state.plans()
        self.assertIn("Thing", self.first["plans"])
        self.assertEqual(1, self.counted.calls)
        # The rates the first build pays in are worked out behind it, and the plans
        # worked out again on them: all of that settles before a test begins.
        self.assertTrue(until(lambda: not self.state.pricing_now() and not self.state.building_plans()[0]))
        self.assertIsNotNone(self.state.plans_ready())
        self.first = self.state.plans()
        self.counted.calls = 0

    def tearDown(self) -> None:
        server_module.plan_all = REAL_PLAN_ALL
        if self.counted.gate is not None:
            self.counted.gate.set()
        until(lambda: not self.state.building_plans()[0])

    def a_sweep_that_moved(self) -> None:
        """A prices sweep in which a price the plans spent moved, an hour after their
        last build: what builds them again behind the screen since block 26, section 4."""
        import time as _time

        with self.state.lock:
            self.state._plans_spent = None
            self.state._plans_built_at = _time.monotonic() - 3700
        self.state._reload_prices()

    def hold_the_builds(self) -> threading.Event:
        self.counted.gate = threading.Event()
        self.counted.started.clear()
        return self.counted.gate


class A_KeptStaleAndBuiltBehindTheScreen(APlannedWorld):
    def test_each_throw_away_keeps_them_and_starts_one_build(self) -> None:
        for name, landed in (("prices", self.a_sweep_that_moved), ("account", self.state._reload_account),
                             ("recipes", self.state.recipes_changed), ("projects", self.state.forget_the_plans),
                             ("a save", lambda: self.state.save_projects(self.state.project_store()))):
            before = self.counted.calls
            landed()
            self.assertIsNotNone(self.state._plans, f"{name}: the plans are kept")
            self.assertTrue(until(lambda: self.counted.calls == before + 1 and not self.state.building_plans()[0]),
                            f"{name}: one build behind the screen")
            self.assertIsNotNone(self.state.plans_ready(), f"{name}: and it landed")

    def test_a_move_during_a_build_queues_exactly_one_more(self) -> None:
        gate = self.hold_the_builds()
        self.a_sweep_that_moved()
        self.assertTrue(self.counted.started.wait(10))
        for _ in range(3):                                   # three sweeps land during the build
            self.a_sweep_that_moved()
        self.assertEqual(1, self.counted.calls, "never a second build beside the first")
        gate.set()
        self.assertTrue(until(lambda: not self.state.building_plans()[0]))
        self.assertEqual(2, self.counted.calls, "exactly one more after it")
        self.assertIsNotNone(self.state.plans_ready())


class B_TheKeptOnesAreServedMeanwhile(APlannedWorld):
    def test_a_click_during_the_build_is_answered_at_once_with_the_kept_plans(self) -> None:
        gate = self.hold_the_builds()
        self.a_sweep_that_moved()
        self.assertTrue(self.counted.started.wait(10))
        started = time.monotonic()
        served = self.state.plans()
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertIs(self.first["plans"], served["plans"])
        self.assertIsNotNone(served.get("again"), "said to be worked out again, with their time")
        gate.set()
        self.assertTrue(until(lambda: not self.state.building_plans()[0]))
        self.assertIsNone(self.state.plans().get("again"))

    def test_the_words_go_where_the_plans_money_says_its_age(self) -> None:
        store = self.state.project_store()
        plan = self.first["plans"]["Thing"]
        view = projects_screen.build(store, self.first["plans"], self.first["reservations"], open_name="Thing",
                                     again_as_of="10:31")
        spend = next(box for box in view.summary if box.get("sub", "").startswith(projects_screen.UNDER_SPEND))
        self.assertTrue(spend["sub"].endswith("as of 10:31, being worked out again"), spend["sub"])
        plain = projects_screen.build(store, self.first["plans"], self.first["reservations"], open_name="Thing")
        spend = next(box for box in plain.summary if box.get("sub", "").startswith(projects_screen.UNDER_SPEND))
        self.assertNotIn("being worked out again", spend["sub"])
        self.assertIsNotNone(plan)

    def test_with_nothing_kept_it_builds_itself(self) -> None:
        with self.state.lock:
            self.state._plans = None
        said = self.state.plans()
        self.assertEqual(1, self.counted.calls)
        self.assertIsNone(said.get("again"))

    def test_a_project_the_kept_plans_do_not_hold_is_built_at_the_click(self) -> None:
        store = self.state.project_store()
        store.projects.append(Project(name="Other thing", item_id=1))
        self.state.save_projects(store)
        said = self.state.plans()
        self.assertIn("Other thing", said["plans"], "never 'not one of your projects' over a new one")
        self.assertIsNone(said.get("again"))


class C_OneBuildForTwoAsks(APlannedWorld):
    def test_two_overlapping_asks_with_a_stale_mark_make_one_build(self) -> None:
        self.hold_the_builds()
        self.a_sweep_that_moved()
        self.assertTrue(self.counted.started.wait(10))
        answers = []
        asks = [threading.Thread(target=lambda: answers.append(self.state.plans())) for _ in range(2)]
        for ask in asks:
            ask.start()
        for ask in asks:
            ask.join(5)
        self.assertEqual(2, len(answers))
        self.counted.gate.set()
        self.assertTrue(until(lambda: not self.state.building_plans()[0]))
        self.assertEqual(1, self.counted.calls)

    def test_with_nothing_kept_the_second_ask_joins_the_first(self) -> None:
        with self.state.lock:
            self.state._plans = None
        gate = self.hold_the_builds()
        answers = []
        asks = [threading.Thread(target=lambda: answers.append(self.state.plans())) for _ in range(2)]
        for ask in asks:
            ask.start()
        self.assertTrue(self.counted.started.wait(10))
        time.sleep(0.2)
        gate.set()
        for ask in asks:
            ask.join(30)
        self.assertEqual(2, len(answers))
        self.assertEqual(1, self.counted.calls, "the second waited for the first and took its plans")
        self.assertIs(answers[0]["plans"], answers[1]["plans"])

    def test_the_marks_that_move_today_still_move_the_stamps(self) -> None:
        before = self.state.stamps()["stamps"]["projects"]
        self.state.forget_the_plans()
        self.assertTrue(until(lambda: not self.state.building_plans()[0]))
        after = self.state.stamps()["stamps"]["projects"]
        self.assertNotEqual(before.split("|")[0], after.split("|")[0], "the plans' counter moved when they landed")


class D_ThePageAsksAgainUntilTheyLand(unittest.TestCase):
    def test_the_page_asks_the_stamps_every_3_seconds_while_the_plans_are_rebuilt(self) -> None:
        text = (WEB / "projects.js").read_text(encoding="utf-8")
        body = text[text.index("function askAgainSoon"):]
        body = body[:body.index("\n  }\n") + 4]
        self.assertIn("3000", body)
        self.assertIn("/api/stamps?showing=projects", body)
        self.assertIn("rebuilding", body)
        self.assertRegex(text, r"if \(d\.rebuilding\) askAgainSoon\(\)")
        # Redrawn once when the plans' counter moves, then it stops asking.
        self.assertIn("counter(", body)
        self.assertTrue(re.search(r"reload\(\)", body))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
