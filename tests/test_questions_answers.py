"""(11.2) The nine answers: words first, rows second, and never a guess.

Every answer has ``spoken`` - plain words to read aloud - and ``rows``, the
lines behind them.  A thing that cannot be known says why in one sentence.  A
goal that is not a project is planned beside his projects the way "+ New
project" would plan it, answered with a ticket when it takes longer than thirty
seconds, and never saved.

The truths on his real data are read through the scripted client
(tools/ask_compass.py) and quoted in the report; these tests pin the rules.
"""

from __future__ import annotations

import threading
import time
import unittest
from dataclasses import dataclass, field
from types import SimpleNamespace
from unittest import mock

from compass.mcp import tools as questions_module
from compass.mcp.tools import Questions, gate_words, _doing, _one_thing, _ways
from compass.mcp.words import problems, sentences
from compass.projects.plan import BLOCKED, DONE, READY, WAITING, Summary


@dataclass
class L:
    step: str
    state: str = READY
    kind: str = "buy"
    need: int = 1
    have: int = 0
    needs: list = field(default_factory=list)
    unblock: str = ""
    heading: bool = False
    group: str = ""


def a_plan(lines, days_left=0, days_set_by=""):
    return SimpleNamespace(lines=lines, summary=SimpleNamespace(days_left=days_left, days_set_by=days_set_by))


class TheGate(unittest.TestCase):
    def test_a_blocked_step_is_the_gate_with_what_unblocks_it(self):
        plan = a_plan([L("Gift of Maguuma"), L("Mastery", state=BLOCKED, unblock="finish the story first")])
        self.assertEqual(gate_words(plan), "The gate is Mastery, which is blocked: finish the story first")

    def test_a_clock_is_the_gate_whenever_there_is_one(self):
        plan = a_plan([L("Gift of the World", state=WAITING, needs=["Gift of War Dedication"]),
                       L("Gift of War Dedication")], days_left=22, days_set_by="WvW Skirmish Claim Ticket")
        self.assertEqual(gate_words(plan), "The gate is time: 22 days, set by WvW Skirmish Claim Ticket")

    def test_a_step_behind_a_collection_names_the_collection_and_how_far_along_it_is(self):
        # Orrax Manifested on his data, 16 September: Orrax Contained waits on
        # the collection Unknown Nightmares: Orrax Contained, 3 of 5 done.
        plan = a_plan([
            L("Amalgamated Rift Essence", kind="craft", need=25, have=10),
            L("Orrax Contained", state=WAITING, needs=["Unknown Nightmares: Orrax Contained"]),
            L("Unknown Nightmares: Orrax Contained", state=WAITING, kind="collect", need=5, have=3),
        ])
        self.assertEqual(gate_words(plan), "The gate is Orrax Contained, behind the collection "
                                           "Unknown Nightmares: Orrax Contained, 3 of 5 done")

    def test_a_step_that_only_waits_on_something_ready_is_a_queue_not_a_gate(self):
        plan = a_plan([L("Gift of the World", state=WAITING, needs=["Gift of War Dedication"]),
                       L("Gift of War Dedication", kind="forge")])
        self.assertEqual(gate_words(plan),
                         "Nothing is gated: Gift of the World only waits on steps you can do today")

    def test_a_plan_with_nothing_waiting(self):
        self.assertEqual(gate_words(a_plan([L("Mystic Coin", state=DONE)])),
                         "Nothing is gated: no step waits on another")


class TheFirstThingsToDo(unittest.TestCase):
    def test_each_line_is_said_as_the_thing_to_do(self):
        self.assertEqual(_doing({"kind": "earn", "step": "WvW Skirmish Claim Ticket", "need": 1500, "have": 364}),
                         "earn 1,136 WvW Skirmish Claim Ticket")
        self.assertEqual(_doing({"kind": "buy", "step": "Certificate of Heroics", "need": 1, "have": 0}),
                         "buy Certificate of Heroics")
        self.assertEqual(_doing({"kind": "collect", "step": "Bava Nisos Mastery", "need": 10, "have": 7}),
                         "finish Bava Nisos Mastery")


class HeardInAList(unittest.TestCase):
    def test_a_do_next_line_with_a_comma_inside_is_said_as_one_thing(self):
        # 16 September: "Craft 2 gifts with Babyrasta, Weaponsmith 500" in the
        # "After that" sentence made four things out of three and was refused.
        from compass.mcp.words import listed, problems

        said = "After that, " + listed([_one_thing(w) for w in (
            "Buy 6 things from Legendary Retired Commander Burn Razor",
            "Craft 2 gifts with Babyrasta, Weaponsmith 500", "13 Mystic Forge steps")]) + "."
        self.assertEqual(problems(said), [])

    def test_every_way_to_get_more_says_what_it_uses(self):
        found = _ways({"quantity": 568, "cheapest": {"kind": "tp_buy", "label": "Buy", "gold": 10_792_000},
                       "fastest": {"same": True},
                       "others": [{"label": "Open", "name": "Mystic Coin", "gold": None, "blocked": "",
                                   "describe": "open 53,794x Mystic Clover: about 0.0106 per opening"},
                                  {"label": "Open", "name": "Mystic Coin", "gold": None, "blocked": "",
                                   "describe": "open 4,951,256x Fluctuating Mass: about 0.000115 per opening"},
                                  {"label": "Forge", "name": "Mystic Coin", "gold": 1, "blocked": "no recipe"}]})
        self.assertEqual([w["words"] for w in found], ["buy 568 for about 1,079 gold", "open Mystic Clover",
                                                         "open Fluctuating Mass"])


class FakeWorld:
    """Enough of the world for the answers that do not need a plan."""

    def __init__(self, state, loaded=True, error=""):
        self.state = state
        self.loaded = loaded
        self.error = error
        self.his = None

    def wait_ready(self, seconds):
        return True

    def plans_when_ready(self, seconds):
        return self.state.plans_ready()


class ANameThatMeansNothing(unittest.TestCase):
    def setUp(self):
        item = SimpleNamespace(id=19721, name="Glob of Ectoplasm", rarity="Exotic", type="Trophy", icon="")
        graph = SimpleNamespace(reference=SimpleNamespace(items={19721: item}), account=None)
        state = SimpleNamespace(snapshot=lambda: (graph, None), stage="ready")
        self.questions = Questions(FakeWorld(state))

    def test_an_item_nobody_has_heard_of_is_one_plain_sentence_and_not_an_error(self):
        for ask in (self.questions.do_i_hold, self.questions.about_item):
            with self.subTest(tool=ask.__name__):
                said = ask("Blorp of Nothing")
                self.assertEqual(said["spoken"], "Compass knows no item called Blorp of Nothing.")
                self.assertEqual(said["rows"], [])
                self.assertEqual(len(sentences(said["spoken"])), 1)

    def test_while_the_data_loads_the_answer_says_so_and_what_it_is_doing(self):
        state = SimpleNamespace(stage="reading item data and prices")
        said = Questions(FakeWorld(state, loaded=False)).do_i_hold("Glob of Ectoplasm")
        self.assertEqual(said["spoken"], "Compass is still loading its data, reading item data and prices. "
                                         "Ask again in a minute.")

    def test_a_count_that_is_not_a_number_is_the_askers_to_fix(self):
        tool = next(t for t in self.questions.tools() if t.name == "market_now")
        with self.assertRaises(ValueError):
            tool.handler({"count": "lots"})


class APlanForAGoalThatIsNotAProject(unittest.TestCase):
    """plan_goal plans beside his projects, answers with a ticket when it is slow, and never saves."""

    def setUp(self):
        self.saved = []
        orrax = SimpleNamespace(id=104857, name="Orrax Manifested", rarity="Legendary", type="Back")
        graph = SimpleNamespace(reference=SimpleNamespace(items={104857: orrax}, currencies={}), account=None)
        conflux = SimpleNamespace(name="Conflux", key="item:81462", done=False)
        test = self

        class Store:
            active = [conflux]
            finished = []

            def __init__(self):
                self.projects = [conflux]

            def add(self, project):
                self.projects.append(project)
                return project

            def save(self, *a, **k):
                test.saved.append("saved")

        self.release = threading.Event()
        self.state = SimpleNamespace(
            snapshot=lambda: (graph, None), stage="ready", project_store=Store,
            achievements=lambda: {}, skin_names=lambda: {}, requirements=lambda: None,
            project_index=lambda earned: None, acquisition_text=lambda: {}, masteries=lambda: {},
            events=lambda: {}, event_facts=lambda: {}, seen_today=lambda: {},
            prices_behind_the_plans=lambda g, p: "", pricing_now=lambda: False, account_read=lambda now: {"age": "3 min ago"},
            settings=SimpleNamespace(storage=SimpleNamespace(state_directory="unused")),
            _engine_lock=threading.Lock())
        self.questions = Questions(FakeWorld(self.state))

    def planned(self, store, **kwargs):
        self.release.wait(5)
        names = [p.name for p in store.projects]
        # The plan's own summary: the answer says its counts in the note's words (block 52, section 2).
        summary = Summary(steps_done=20, steps_total=48, left_to_spend=10_000_234, left_to_spend_unknown=2,
                          left_to_spend_not_priced=2, days_left=0, days_set_by="")
        plans = {name: SimpleNamespace(lines=[], summary=summary) for name in names}
        return plans, SimpleNamespace()

    def test_a_slow_plan_answers_with_a_ticket_then_with_the_plan_and_nothing_is_saved(self):
        view = SimpleNamespace(lines=[{"state": READY, "kind": "craft", "step": "Amalgamated Rift Essence",
                                       "need": 25, "have": 10}])
        with mock.patch.object(questions_module, "PLAN_GOAL_SECONDS", 0.3), \
                mock.patch("compass.projects.plan_all", side_effect=self.planned), \
                mock.patch("compass.projects.EarnedTable.load", return_value=None), \
                mock.patch("compass.projects.overlaps", return_value=[]), \
                mock.patch("compass.projects.what_he_holds", return_value={}), \
                mock.patch("compass.screens.projects.build", return_value=view):
            first = self.questions.plan_goal("Orrax Manifested")
            self.assertTrue(first["planning"])
            self.assertEqual(first["spoken"], "Compass is planning Orrax Manifested. Ask again in a minute for the plan.")
            ticket = first["ticket"]
            self.assertEqual(first["rows"][0]["ticket"], ticket)
            self.release.set()
            deadline = time.monotonic() + 5
            second = self.questions.plan_goal("Orrax Manifested")
            while second.get("planning") and time.monotonic() < deadline:
                time.sleep(0.05)
                second = self.questions.plan_goal("Orrax Manifested")
        self.assertEqual(second["ticket"], ticket)
        self.assertEqual((second["steps_done"], second["steps_total"]), (20, 48))
        self.assertIn("was not saved", second["spoken"])
        self.assertIn("20 of 48 steps done, about 1,000 gold left to spend", second["spoken"])
        self.assertEqual(self.saved, [])
        self.assertEqual(problems(second["spoken"]), [])


if __name__ == "__main__":
    unittest.main()
