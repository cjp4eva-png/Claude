"""The owner's fifth round, run on his own account: collections, and what he holds.

A collection the goal needs is not one step.  "Finish the collection Coalescence
I: Unbridled, 0 of 10" says what is true and gives him nothing to do, so the
collection becomes the heading of its own group and every part sits beneath it,
resolved to a road with a place and a time.  Beside that: a part's own
instruction is not part of its name, a chat code is a chip and not text in a
sentence, and two lines must never disagree about what he holds.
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
    RequirementData,
    Index,
)
from compass.projects.walk import _bit_step

from tests.compass_support import temp_root
from tests.test_projects_plan import build_world


def a_graph(account: AccountState | None = None) -> Graph:
    ref, market = build_world(temp_root())
    return Graph(ref, market, account)


def an_account_with(progress: dict[int, AchievementProgress]) -> AccountState:
    account = AccountState()
    for area in ("holdings", "wallet", "achievements"):
        account.areas[area] = AreaStatus(area, True)
    account.achievements = progress
    return account


#: A collection that rewards the thing the goal is made of, with ten parts and
#: none of them ticked - the shape of Coalescence I: Unbridled.
UNBRIDLED = {
    "id": 4000, "name": "Coalescence I: Unbridled", "type": "ItemSet",
    "requirement": "Collect the things.",
    "bits": [{"type": "Item", "id": 1, "text": ""},
             {"type": "Text", "text": "Speak to the vendor in Amnoon."},
             {"type": "Text", "text": "Meditate at the Crystal Oasis vista."}],
}


class ACollectionOpensUpIntoItsPartsTests(unittest.TestCase):
    """The rule the owner set: a collection the goal needs never stops at
    "finish the collection, N of M; next: X"."""

    def setUp(self) -> None:
        self.account = an_account_with(
            {4000: AchievementProgress(achievement_id=4000, current=0, maximum=3, done=False)})
        self.graph = a_graph(self.account)
        self.builder = PlanBuilder(graph=self.graph, data=RequirementData(),
                                   achievements={4000: UNBRIDLED})

    def a_plan_needing_the_collection(self) -> Plan:
        plan = Plan(project=Project(name="Coalescence"))
        plan.lines = [self.builder._collection_line(UNBRIDLED, because="Hateful Sworl")]
        return plan

    def test_the_collection_becomes_a_heading_with_its_parts_beneath_it(self) -> None:
        plan = self.a_plan_needing_the_collection()
        self.builder._expand_collections(plan, set())
        heading = plan.lines[0]
        self.assertTrue(heading.heading, "the collection is the heading of its own group")
        parts = [l for l in plan.lines if l.group == "Coalescence I: Unbridled"]
        self.assertEqual(3, len(parts), "every part of the collection reaches the plan")
        self.assertTrue(all(not p.heading for p in parts))

    def test_the_heading_still_says_how_far_along_it_is(self) -> None:
        plan = self.a_plan_needing_the_collection()
        self.builder._expand_collections(plan, set())
        heading = plan.lines[0]
        self.assertEqual(3, heading.need)
        self.assertEqual(0, heading.have)
        self.assertIn("0 of 3 done", heading.how)

    def test_it_no_longer_points_at_one_part_when_they_are_all_listed(self) -> None:
        plan = self.a_plan_needing_the_collection()
        self.builder._expand_collections(plan, set())
        self.assertNotIn("next:", plan.lines[0].how,
                         "the next part is the line directly beneath it now")

    def test_the_collection_waits_on_its_parts_rather_than_standing_beside_them(self) -> None:
        plan = self.a_plan_needing_the_collection()
        self.builder._expand_collections(plan, set())
        heading = plan.lines[0]
        for part in (l for l in plan.lines if l.group):
            self.assertIn(part.step, heading.needs)

    def test_a_part_he_already_has_is_done(self) -> None:
        self.account.achievements = {
            4000: AchievementProgress(achievement_id=4000, current=1, maximum=3, done=False,
                                bits=frozenset({0}))}
        plan = self.a_plan_needing_the_collection()
        self.builder._expand_collections(plan, set())
        parts = [l for l in plan.lines if l.group]
        self.assertEqual(DONE, parts[0].state, "the first part is ticked off in the game")
        self.assertEqual("done", parts[0].marked)

    def test_a_finished_collection_is_not_opened_up(self) -> None:
        self.account.achievements = {
            4000: AchievementProgress(achievement_id=4000, current=3, maximum=3, done=True,
                                bits=frozenset({0, 1, 2}))}
        plan = self.a_plan_needing_the_collection()
        self.builder._expand_collections(plan, set())
        self.assertEqual(1, len(plan.lines), "there is nothing left to do about it")


class PartsTravelWithTheirCollectionTests(unittest.TestCase):
    """The order is worked out line by line; a group must not be scattered by it."""

    def setUp(self) -> None:
        self.builder = PlanBuilder(graph=a_graph())

    def a_scattered_plan(self) -> Plan:
        plan = Plan(project=Project(name="x"))
        plan.lines = [
            Line(state=BLOCKED, kind="buy", step="Something blocked", need=1, have=0),
            Line(state=READY, kind="collect", step="A Collection", need=2, have=0, heading=True),
            Line(state=BLOCKED, kind="earn", step="Part one", need=1, have=0, group="A Collection"),
            Line(state=READY, kind="buy", step="Part two", need=1, have=0, group="A Collection"),
            Line(state=READY, kind="buy", step="Something else", need=1, have=0),
        ]
        return plan

    def test_the_parts_follow_the_heading_wherever_the_order_puts_it(self) -> None:
        plan = self.a_scattered_plan()
        self.builder._order(plan)
        self.builder._regroup(plan)
        names = [l.step for l in plan.lines]
        where = names.index("A Collection")
        self.assertEqual(["Part one", "Part two"], names[where + 1:where + 3],
                         "a blocked part must not sort away from its collection")

    def test_the_start_now_line_stays_at_the_top_even_when_it_is_a_part(self) -> None:
        plan = self.a_scattered_plan()
        part = plan.lines.pop(3)                   # Part two is the step to start today
        part.start_now_days = 12
        plan.lines.insert(0, part)
        self.builder._regroup(plan)
        self.assertEqual("Part two", plan.lines[0].step,
                         "the owner put the start-now line at the very top as the one exception")
        under = [l.step for l in plan.lines if l.group and not l.start_now_days]
        self.assertEqual(["Part one"], under, "and it is not also listed under its collection")


class APartsInstructionIsNotItsNameTests(unittest.TestCase):
    """The step column is 300px wide and holds a name."""

    def setUp(self) -> None:
        self.graph = a_graph()

    def test_the_name_is_the_step_and_the_instruction_is_beside_it(self) -> None:
        step = _bit_step(self.graph, {"type": "Item", "id": 1, "text": ""}, "a part of Set", None,
                         fallback_text="Soothe its bloodlust somehow.")
        self.assertEqual("Mystic Clover", step.what)
        self.assertEqual("Soothe its bloodlust somehow.", step.note)

    def test_the_instruction_reaches_the_line_in_place_of_where_it_came_from(self) -> None:
        builder = PlanBuilder(graph=self.graph, data=RequirementData())
        step = _bit_step(self.graph, {"type": "Item", "id": 1, "text": ""}, "a part of Set", None,
                         fallback_text="Soothe its bloodlust somehow.")
        line = builder._walk_line(step, Plan(project=Project(name="x")))
        self.assertEqual("Soothe its bloodlust somehow.", line.how)
        self.assertNotIn("a part of", line.how, "where the step came from is not where he goes")


class AWaypointIsAChipTests(unittest.TestCase):
    """Round D, item 8: chat codes are inline chips with copy, everywhere."""

    def test_a_chat_code_in_a_walk_line_is_lifted_out_of_the_sentence(self) -> None:
        builder = PlanBuilder(graph=a_graph())
        plan = Plan(project=Project(name="x"))
        plan.lines = [Line(state=READY, kind="collect", step="A Collection", need=1, have=0,
                           how="next: Transcendental Binding - Amnoon [&BGoKAAA=]")]
        builder._chips(plan)
        line = plan.lines[0]
        self.assertEqual(["[&BGoKAAA=]"], line.waypoints)
        self.assertNotIn("[&", line.how, "the code is a chip, not text in the sentence")
        self.assertIn("Transcendental Binding", line.how)

    def test_a_code_in_the_unblock_words_is_lifted_too(self) -> None:
        builder = PlanBuilder(graph=a_graph())
        plan = Plan(project=Project(name="x"))
        plan.lines = [Line(state=BLOCKED, kind="collect", step="Hateful Sworl", need=1, have=0,
                           unblock="finish the collection; next: Binding [&BGoKAAA=]",
                           how="finish the collection; next: Binding [&BGoKAAA=]")]
        builder._chips(plan)
        self.assertEqual(["[&BGoKAAA=]"], plan.lines[0].waypoints)
        self.assertNotIn("[&", plan.lines[0].unblock)


class TwoLinesMustAgreeAboutWhatHeHoldsTests(unittest.TestCase):
    """The wallet is handed out once across a plan, so a later step can be told
    it has none of something he plainly holds.  "You have 0" of the sixty-five
    Elegy Mosaic in his wallet contradicts the line above it, which says 65."""

    def a_graph_holding(self, amount: int) -> Graph:
        graph = a_graph()
        account = AccountState()
        for area in ("holdings", "wallet"):
            account.areas[area] = AreaStatus(area, True)
        account.wallet = {7: amount}
        graph.account = account
        graph.reference.currencies[7] = "Elegy Mosaic"
        graph.currency_overrides = {"Elegy Mosaic": 100}   # so it has a gold value at all
        from compass.graph.valuation import _Ledger
        graph._ledger = _Ledger(account)
        return graph

    def test_the_second_claim_says_what_he_holds_not_a_bare_zero(self) -> None:
        graph = self.a_graph_holding(65)
        first = graph._currency_step(7, 75)
        self.assertEqual(65, first.have, "the first step takes everything he has")
        second = graph._currency_step(7, 75)
        self.assertEqual(0, second.have, "and the wallet is empty for the second")
        self.assertIn("you have 65", second.blocked)
        self.assertIn("reserved to the steps above", second.blocked)
        self.assertNotIn("you have 0", second.blocked)

    def test_it_still_says_how_many_more_this_step_needs(self) -> None:
        graph = self.a_graph_holding(65)
        graph._currency_step(7, 75)
        self.assertIn("75 more to earn", graph._currency_step(7, 75).blocked)

    def test_a_partial_claim_says_what_is_free_here_and_what_is_not(self) -> None:
        graph = self.a_graph_holding(65)
        graph._currency_step(7, 40)                      # takes 40 of the 65
        second = graph._currency_step(7, 75)
        self.assertIn("you have 65", second.blocked)
        self.assertIn("25 of them free here", second.blocked)
        self.assertIn("40 already reserved to the steps above", second.blocked)

    def test_the_first_claim_is_worded_as_it_always_was(self) -> None:
        graph = self.a_graph_holding(65)
        first = graph._currency_step(7, 75)
        self.assertIn("you have 65", first.blocked)
        self.assertIn("earn the rest in game", first.blocked)


class AShutRoadMayStillBeNamedTests(unittest.TestCase):
    """"Nothing on record says where this comes from" is untrue when the wiki
    has a Battle Master who sold it until 2016."""

    def a_builder(self, *facts) -> PlanBuilder:
        return PlanBuilder(graph=a_graph(), data=RequirementData(facts))

    def a_closed_offer(self) -> Fact:
        return Fact(page="Gift of Battle", property="Sells item", value="Gift of Battle",
                    group="acquisition", pulled_at="2026-09-11",
                    extra={"Has vendor": ["Battle Master"], "Has availability": ["Historical"]},
                    source_page="Battle Master#vendor1")

    def test_the_only_road_on_record_is_named_with_the_reason_it_is_shut(self) -> None:
        said = self.a_builder(self.a_closed_offer())._closed_road("Gift of Battle")
        self.assertIn("Battle Master", said)
        self.assertIn("historical, no longer available", said)

    def test_an_open_road_is_not_reported_as_shut(self) -> None:
        open_offer = Fact(page="Gift of Battle", property="Sells item", value="Gift of Battle",
                          group="acquisition", pulled_at="2026-09-11",
                          extra={"Has vendor": ["Dugan"]}, source_page="Dugan#vendor1")
        self.assertEqual("", self.a_builder(open_offer)._closed_road("Gift of Battle"))


if __name__ == "__main__":                      # pragma: no cover
    unittest.main()
