"""The owner's review of Parts 2 to 5, checked on real behaviour.

Seven things he asked for after running the plan on his own account, plus the
availability rule: a goal is made and not bought, the requirement walk reaches
the plan, a wait behind a wait counts end to end, the serving order matches the
rule the screen states, blocked lines carry a remedy he can act on, uncurated
steps say what the wiki says, a reserved stack names who has it, and a vendor
removed in 2016 is not a road.
"""

from __future__ import annotations

import unittest

from compass.account import AccountState, AchievementProgress, AreaStatus
from compass.graph import Graph
from compass.projects import (
    BLOCKED,
    DONE,
    Fact,
    Line,
    Plan,
    PlanBuilder,
    Project,
    READY,
    WAITING,
    RequirementData,
)

from tests.compass_support import temp_root
from tests.test_projects_plan import build_world


def a_graph(account: AccountState | None = None) -> Graph:
    ref, market = build_world(temp_root())
    return Graph(ref, market, account)


class TheGoalIsMadeNotBoughtTests(unittest.TestCase):
    """A project is a statement of intent to make the thing.

    If buying were the answer he would have opened the trading post rather than
    starting a project.  So the plan is the making route, and the outright price
    stands beside it as a comparison.
    """

    def setUp(self) -> None:
        self.graph = a_graph()

    def test_a_goal_that_can_be_bought_is_still_planned_as_made(self) -> None:
        plan = PlanBuilder(graph=self.graph).build(Project(name="Beryl Orb", item_id=2))
        orb = next(l for l in plan.lines if l.step == "Beryl Orb")
        self.assertNotEqual("buy", orb.kind, "the goal itself is never planned as a purchase")

    def test_the_comparison_names_both_numbers(self) -> None:
        plan = PlanBuilder(graph=self.graph).build(Project(name="Beryl Orb", item_id=2))
        text = plan.comparison.text()
        self.assertIn("Making it:", text)
        self.assertTrue("Buying it outright:" in text or "cannot be bought" in text, text)

    def test_it_says_plainly_when_making_costs_more(self) -> None:
        from compass.projects.plan import Comparison
        self.assertIn("Making it costs more", Comparison(making_gold=200, buying_gold=100).text())
        self.assertNotIn("Making it costs more", Comparison(making_gold=50, buying_gold=100).text())

    def test_a_goal_nothing_makes_gets_the_buy_line_and_says_so(self) -> None:
        from compass.projects.plan import Comparison
        self.assertIn("Nothing on record makes this",
                      Comparison(buying_gold=1000, only_buying=True).text())

    def test_gold_is_never_a_step_of_its_own(self) -> None:
        plan = PlanBuilder(graph=self.graph).build(Project(name="Aurora", item_id=5))
        self.assertNotIn("Coin", [l.step for l in plan.lines])


class TheChainRuleTests(unittest.TestCase):
    """A wait behind another wait is the sum, and start-now points at the first
    thing he can actually do today."""

    def setUp(self) -> None:
        self.builder = PlanBuilder(graph=a_graph())

    def a_plan(self) -> Plan:
        plan = Plan(project=Project(name="x"))
        plan.lines = [
            Line(state=READY, kind="earn", step="Chapter", need=1, have=0, lead_days=3),
            Line(state=READY, kind="earn", step="Farm", need=1, have=0, lead_days=16, needs=["Chapter"]),
        ]
        return plan

    def test_a_wait_behind_a_wait_counts_end_to_end(self) -> None:
        plan = self.a_plan()
        self.builder._chain(plan)
        chapter, farm = plan.lines
        self.assertEqual(3, chapter.chain_days)
        self.assertEqual(19, farm.chain_days, "sixteen days after the three, not sixteen from today")
        self.assertEqual("Chapter", farm.chain_from)

    def test_start_now_points_at_the_first_doable_step_of_the_longest_chain(self) -> None:
        plan = self.a_plan()
        self.builder._chain(plan)
        self.builder._order(plan)
        first = plan.lines[0]
        self.assertEqual("Chapter", first.step, "the step to start today comes first")
        self.assertEqual(19, first.start_now_days)
        self.assertIn("starts here", first.start_now_because)
        farm = next(l for l in plan.lines if l.step == "Farm")
        self.assertEqual(0, farm.start_now_days, "the long step at the end is not what he starts")

    def test_the_summary_names_the_chain_and_not_only_its_last_link(self) -> None:
        plan = self.a_plan()
        self.builder._chain(plan)
        self.builder._order(plan)
        self.builder._summarise(plan, None)
        self.assertEqual(19, plan.summary.days_left)
        self.assertIn("behind Chapter", plan.summary.days_set_by)


class ClosestToFinishingTests(unittest.TestCase):
    def test_within_a_priority_the_one_closest_to_finishing_is_served_first(self) -> None:
        from compass.projects.sharing import serving_order
        older = Project(name="Older", priority="Medium", started_at="2026-01-01")
        newer = Project(name="Newer", priority="Medium", started_at="2026-03-01")
        order = serving_order([older, newer], {"Older": 0.1, "Newer": 0.9})
        self.assertEqual(["Newer", "Older"], [p.name for p in order])

    def test_priority_still_beats_being_nearly_finished(self) -> None:
        from compass.projects.sharing import serving_order
        low = Project(name="Nearly", priority="Low", started_at="2026-01-01")
        high = Project(name="Barely", priority="High", started_at="2026-03-01")
        order = serving_order([low, high], {"Nearly": 0.99, "Barely": 0.01})
        self.assertEqual(["Barely", "Nearly"], [p.name for p in order])

    def test_equally_far_on_falls_back_to_the_older_project(self) -> None:
        from compass.projects.sharing import serving_order
        older = Project(name="Older", priority="Medium", started_at="2026-01-01")
        newer = Project(name="Newer", priority="Medium", started_at="2026-03-01")
        order = serving_order([newer, older], {"Older": 0.5, "Newer": 0.5})
        self.assertEqual(["Older", "Newer"], [p.name for p in order])


class RemediesTests(unittest.TestCase):
    """A blocked line resolved to today's action, with a place."""

    AWAKENING = {"id": 3522, "name": "Aurora: Awakening", "type": "ItemSet",
                 "bits": [{"type": "Item", "id": 4}] * 7,
                 "rewards": [{"type": "Item", "id": 4}]}

    def a_builder(self, *, current: int, total: int, done: bool) -> PlanBuilder:
        account = AccountState()
        account.areas["achievements"] = AreaStatus("achievements", True)
        account.achievements[3522] = AchievementProgress(achievement_id=3522, current=current, maximum=total, done=done)
        return PlanBuilder(graph=a_graph(account), achievements={3522: self.AWAKENING})

    def test_a_met_prerequisite_is_done_not_work_still_to_do(self) -> None:
        # The collection is finished, so its reward was collected when he
        # finished it - years ago - and spent on whatever he was making then.
        # Putting "claim the reward" on the plan invents work that is not there.
        builder = self.a_builder(current=7, total=7, done=True)
        line = Line(state=BLOCKED, kind="earn", step="Gift of Valor", need=1, have=0, item_id=4)
        builder._reward_remedy(line, self.AWAKENING)
        self.assertEqual(DONE, line.state)
        self.assertEqual("the collection Aurora: Awakening is finished", line.how)
        self.assertEqual("", line.unblock)
        self.assertEqual("done", line.marked)
        self.assertFalse(line.can_tick, "nothing for him to tick: it is already done")

    def test_an_unfinished_collection_says_which_one_and_how_far_along(self) -> None:
        builder = self.a_builder(current=3, total=7, done=False)
        line = Line(state=BLOCKED, kind="earn", step="Gift of Valor", need=1, have=0, item_id=4)
        builder._reward_remedy(line, self.AWAKENING)
        self.assertEqual(BLOCKED, line.state)
        self.assertIn("Aurora: Awakening", line.unblock)
        self.assertIn("3 of 7 done", line.unblock)

    def test_a_discipline_nobody_has_links_to_the_guide_and_pulls_nothing(self) -> None:
        from compass.projects.plan import CRAFTING_GUIDE, _guide_for
        said = _guide_for("no character has Scribe 400")
        self.assertIn(CRAFTING_GUIDE, said)
        self.assertIn("scribe", said)

    def test_a_discipline_somebody_has_is_never_a_reason_to_level_another(self) -> None:
        from compass.projects.plan import _guide_for
        self.assertEqual("", _guide_for("Babyrasta (Armorsmith 500) can do it"))
        self.assertEqual("", _guide_for("swap it in at a crafting station"))

    def test_a_mastery_is_named_by_the_number_a_person_sees_in_the_game(self) -> None:
        # The API's level is the zero-based index of the highest trained tier, so
        # the fifth tier is index 4.  The screen always shows the fifth.
        account = AccountState()
        account.areas["masteries"] = AreaStatus("masteries", True)
        account.areas["mastery_points"] = AreaStatus("mastery_points", True)
        account.mastery_points["Tyria"] = (9, 2)
        builder = PlanBuilder(graph=a_graph(account), masteries={
            4: {"id": 4, "name": "Pact Commander", "region": "Tyria",
                "levels": [{"name": "Pact Mentor", "point_cost": 1}] * 4
                          + [{"name": "Advanced Logistics", "point_cost": 2}]}})
        builder.graph.reference.mastery_names.append(("pact commander", 4, 4, "Advanced Logistics"))
        step = type("S", (), {"kind": "mastery", "what": "Pact Commander mastery", "why": "",
                              "item_id": None, "achievement_id": None})()
        said = builder._mastery_remedy(step)
        self.assertIn("tier 5", said)
        self.assertIn("Advanced Logistics", said)
        self.assertIn("Pact Commander", said)
        self.assertIn("2 mastery point(s)", said)
        self.assertIn("7 free in Tyria", said)


class WhatTheWikiSaysTests(unittest.TestCase):
    """An uncurated step shows the sentence itself - never where it came from."""

    def test_the_sentence_is_the_lines_own_way(self) -> None:
        # Block 11: the words say the fact, not the dataset (list item 30), and
        # a thing nobody can price is not a thing that is blocked: the sentence
        # is how, and nothing sits in unblock.
        from compass.graph.model import Step
        builder = PlanBuilder(graph=a_graph(),
                              acquisition_text={"Mordrem Bloom": "Rewards for successful event "
                                                                 "completion: The Mordrem have invaded "
                                                                 "Brisban Wildlands"})
        step = Step("unknown", 99, "Mordrem Bloom", 1, None, "unknown",
                    "nothing in the data says where this comes from")
        line = builder._line(step, Plan(project=Project(name="x")))
        self.assertIn("Brisban Wildlands", line.how)
        self.assertNotIn("the wiki says", line.how)
        self.assertEqual("", line.unblock)
        self.assertTrue(line.unconfirmed)

    def test_without_a_sentence_it_still_says_what_it_does_not_know(self) -> None:
        from compass.graph.model import Step
        builder = PlanBuilder(graph=a_graph())
        step = Step("unknown", 99, "Something Obscure", 1, None, "unknown",
                    "nothing in the data says where this comes from")
        line = builder._line(step, Plan(project=Project(name="x")))
        # NOT KNOWN since 2026-09-20, and nothing else: BLOCKED is for a road
        # the game shuts today - a festival that is off, a discontinued thing,
        # a gate unmet - and WAITING was Compass's own ignorance wearing the
        # word for something waiting on the rest of the plan.  The row says so
        # in its own words and nothing sits in unblock.
        from compass.everywhere import NOT_KNOWN_ROW
        from compass.projects.plan import NOT_KNOWN
        self.assertEqual(NOT_KNOWN, line.state)
        self.assertEqual("", line.unblock)
        self.assertEqual(NOT_KNOWN_ROW, line.how)


class WhoIsHoldingItTests(unittest.TestCase):
    def test_the_line_names_the_project_holding_the_stack(self) -> None:
        from compass.graph.model import Step
        builder = PlanBuilder(graph=a_graph(), reserved={3: 10},
                              reserved_to={3: [("Vision", 10, True)]})
        step = Step("tp_buy", 3, "Beryl Crystal", 12, 100, "confirmed", "bought up the listings", have=10)
        line = builder._line(step, Plan(project=Project(name="Aurora")))
        self.assertIn("10 to Vision", line.how)
        self.assertIn("pinned", line.how)
        self.assertEqual([{"project": "Vision", "units": 10, "pinned": True}], line.taken_by)


class ClosedRoadsTests(unittest.TestCase):
    """A vendor removed in 2016 is not a road."""

    def test_a_historical_fact_is_left_out_of_the_ordinary_reading(self) -> None:
        data = RequirementData([
            Fact(page="Gift of Battle", property="Sells item", value="Gift of Battle",
                 group="acquisition", pulled_at="t",
                 extra={"Has vendor": ["Battle Master"], "Has availability": ["Historical"]}),
            Fact(page="Gift of Battle", property="Sells item", value="Gift of Battle",
                 group="acquisition", pulled_at="t", extra={"Has vendor": ["Someone Current"]}),
        ])
        live = data.for_page("Gift of Battle", group="acquisition")
        self.assertEqual(1, len(live))
        self.assertIn("Someone Current", " ".join(live[0].extra["Has vendor"]))
        self.assertEqual(1, len(data.historical_for("Gift of Battle", group="acquisition")))

    def test_asking_for_them_on_purpose_returns_them(self) -> None:
        data = RequirementData([
            Fact(page="x", property="Sells item", value="x", group="acquisition", pulled_at="t",
                 extra={"Has availability": ["Historical"]}),
        ])
        self.assertEqual([], data.for_page("x", group="acquisition"))
        self.assertEqual(1, len(data.for_page("x", group="acquisition", include_historical=True)))

    def test_the_boolean_form_counts_as_historical_too(self) -> None:
        flagged = Fact(page="x", property="Sells item", value="x", group="acquisition",
                       pulled_at="t", extra={"Is historical": ["t"]})
        self.assertTrue(flagged.historical)
        self.assertEqual("Historical", flagged.availability)

    def test_an_unmarked_road_is_taken_as_open(self) -> None:
        plain = Fact(page="x", property="Sells item", value="x", group="acquisition", pulled_at="t")
        self.assertTrue(plain.current)
        self.assertEqual("", plain.availability)

    def test_a_closed_road_is_named_and_stays_blocked(self) -> None:
        from compass.projects.walk import Index
        data = RequirementData([
            Fact(page="Gift of Battle", property="Sells item", value="Gift of Battle",
                 group="acquisition", pulled_at="t",
                 extra={"Has vendor": ["Battle Master"], "Has availability": ["Historical"]}),
        ])
        index = Index(a_graph(), requirements=data)
        self.assertIsNone(index.has_acquisition("Gift of Battle"),
                          "a closed road is not a way to get the thing")
        said = index.closed_road("Gift of Battle")
        self.assertIn("Battle Master", said)
        self.assertIn("historical, no longer available", said)


if __name__ == "__main__":
    unittest.main()


class ACollectionProjectTests(unittest.TestCase):
    """A collection has no cost tree at all; its parts are the plan."""

    RECORD = {"id": 3522, "name": "Aurora: Awakening", "type": "ItemSet",
              "bits": [{"type": "Text", "text": f"Part {n}"} for n in range(1, 8)],
              "rewards": [{"type": "Item", "id": 4}]}

    def a_builder(self, ticked=(), done=False) -> PlanBuilder:
        account = AccountState()
        account.areas["achievements"] = AreaStatus("achievements", True)
        account.achievements[3522] = AchievementProgress(
            achievement_id=3522, current=len(ticked), maximum=7, done=done,
            bits=frozenset(ticked))
        return PlanBuilder(graph=a_graph(account), achievements={3522: self.RECORD},
                           data=RequirementData())

    def test_its_parts_become_the_plan(self) -> None:
        plan = self.a_builder().build(Project(name="Aurora: Awakening", kind="collection",
                                              achievement_id=3522))
        self.assertEqual(7, len(plan.lines))
        self.assertEqual(["Part 1", "Part 2", "Part 3", "Part 4", "Part 5", "Part 6", "Part 7"],
                         sorted(l.step for l in plan.lines))
        for line in plan.lines:
            # Never where the step came from: the project's own name already
            # says which collection this is, and a part with nothing on record
            # says that plainly rather than repeating it.
            self.assertNotIn("a part of Aurora: Awakening", line.how)
            self.assertIn("check in game", line.how)

    def test_the_parts_he_already_has_are_done(self) -> None:
        plan = self.a_builder(ticked=(0, 2, 4)).build(
            Project(name="Aurora: Awakening", kind="collection", achievement_id=3522))
        self.assertEqual(3, plan.summary.steps_done)
        self.assertEqual(7, plan.summary.steps_total)

    def test_a_finished_collection_counts_every_part(self) -> None:
        plan = self.a_builder(ticked=(), done=True).build(
            Project(name="Aurora: Awakening", kind="collection", achievement_id=3522))
        self.assertEqual(7, plan.summary.steps_done,
                         "the API stops listing the bits once it is finished")

    def test_it_does_not_pretend_to_be_made_or_bought(self) -> None:
        plan = self.a_builder().build(Project(name="Aurora: Awakening", kind="collection",
                                              achievement_id=3522))
        self.assertEqual("", plan.comparison.text(),
                         "a collection is not made of gold and is not for sale")

    def test_nothing_to_spend_says_nothing_rather_than_a_price_of_zero(self) -> None:
        from compass.projects.plan import Summary
        self.assertEqual("nothing", Summary(left_to_spend=0).spend_text())
        # "Not priced" on its own is the one thing the screen must never say:
        # unknown has to say why it is unknown.
        self.assertEqual("not priced: nothing on this plan has a gold figure",
                         Summary(left_to_spend=None).spend_text())


class OwnershipTests(unittest.TestCase):
    """The Legendary Armory counts, and an owned goal is a finished project."""

    def an_account(self, *, armory=(), equipped=()) -> AccountState:
        account = AccountState()
        account.areas["holdings"] = AreaStatus("holdings", True)
        account.areas["armory"] = AreaStatus("armory", True)
        for item_id, count in armory:
            account.armory[item_id] = count
        for item_id, who in equipped:
            account.equipped.setdefault(item_id, []).append((who, "Back"))
        return account

    def test_one_in_the_armory_is_one_however_many_characters_wear_it(self) -> None:
        # The armory lets every character equip the same item at once, so
        # counting the wearers said he had twenty Auroras.
        account = self.an_account(armory=[(5, 1)],
                                  equipped=[(5, f"Character {n}") for n in range(20)])
        self.assertEqual(1, account.owned_anywhere(5))
        self.assertIn("Legendary Armory", account.owned_where(5))
        self.assertIn("20 characters", account.owned_where(5))

    def test_something_worn_but_not_in_the_armory_counts_per_wearer(self) -> None:
        account = self.an_account(equipped=[(5, "Ana"), (5, "Bo")])
        self.assertEqual(2, account.owned_anywhere(5))

    def test_what_he_could_sell_is_unchanged_by_any_of_it(self) -> None:
        # Safe-to-sell must not count things that cannot be sold.
        account = self.an_account(armory=[(5, 1)], equipped=[(5, "Ana")])
        self.assertEqual(0, account.owned(5), "the armory is not stock")

    def test_owning_the_goal_finishes_the_project_in_one_line(self) -> None:
        account = self.an_account(armory=[(5, 1)])
        plan = PlanBuilder(graph=a_graph(account)).build(Project(name="Aurora", item_id=5))
        self.assertTrue(plan.goal_owned)
        self.assertEqual(1, len(plan.lines))
        self.assertEqual(DONE, plan.lines[0].state)
        self.assertIn("you own this", plan.lines[0].how)
        self.assertIn("Legendary Armory", plan.lines[0].how)
        self.assertEqual(1, plan.summary.steps_done)

    def test_not_owning_it_plans_it_as_before(self) -> None:
        plan = PlanBuilder(graph=a_graph(self.an_account())).build(Project(name="Aurora", item_id=5))
        self.assertFalse(plan.goal_owned)
        self.assertGreater(len(plan.lines), 1)


class WhatIsPaidForTests(unittest.TestCase):
    """A craft's price already contains its ingredients."""

    def test_a_price_is_counted_once_and_not_at_every_level(self) -> None:
        from compass.projects.plan import Line, Plan, PlanBuilder
        builder = PlanBuilder(graph=a_graph())
        plan = Plan(project=Project(name="x"))
        plan.lines = [
            Line(state=READY, kind="buy", step="Crystal", need=3, have=0, get_copper=75),
            Line(state=READY, kind="craft", step="Orb", need=1, have=0, get_copper=75,
                 needs=["Crystal"]),
        ]
        paid = builder._paid_for(plan)
        self.assertEqual(["Crystal"], [l.step for l in paid],
                         "the orb's price is the crystals; charging for both charges twice")

    def test_something_finished_is_not_paid_for_again(self) -> None:
        from compass.projects.plan import Line, Plan, PlanBuilder
        builder = PlanBuilder(graph=a_graph())
        plan = Plan(project=Project(name="x"))
        plan.lines = [Line(state=DONE, kind="buy", step="Crystal", need=3, have=3, get_copper=0)]
        self.assertEqual([], builder._paid_for(plan))


class ThePileIsOnlyHandedOutOnceTests(unittest.TestCase):
    """Two projects cannot both be given the same sixty fangs."""

    def test_a_pinned_stack_is_not_claimed_again_by_the_next_project(self) -> None:
        from compass.projects import ProjectStore, pin, plan_all
        from tests.test_projects_plan import build_world
        from compass.account import AccountState, AreaStatus
        account = AccountState()
        account.areas["holdings"] = AreaStatus("holdings", True)
        ref, market = build_world(temp_root())
        graph = Graph(ref, market, account)

        first = Project(name="First", item_id=5, priority="High", started_at="2026-01-01")
        pin(first, "Mystic Clover", 5)
        second = Project(name="Second", item_id=6, priority="Medium", started_at="2026-02-01")
        _, reservations = plan_all(ProjectStore([first, second]), graph=graph)
        for item_id, claims in reservations.claims.items():
            owned = account.owned_anywhere(item_id)
            taken = sum(c.units for c in claims)
            self.assertLessEqual(taken, max(owned, 5),
                                 f"more of item {item_id} is spoken for than exists")

    def test_free_is_never_negative_however_many_projects_want_it(self) -> None:
        from compass.projects import Claim, Reservations
        reservations = Reservations(order=["A", "B"])
        reservations.add(Claim("A", 1, "Thing", 60))
        self.assertEqual(0, reservations.free(1, owned=60))
        self.assertEqual(40, reservations.free(1, owned=100))
