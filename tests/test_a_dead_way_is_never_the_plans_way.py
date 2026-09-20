"""(Block 10, sections 2 and 3) A discontinued way is never chosen, and a seller is listed once.

With Obsidian Light Pants as his project, three of its materials read BLOCKED -
"the only road on record: sold by Gharr Leadclaw/Bulk Exchanges (historical),
historical, no longer available" - while the row's own list of ways showed that
dead way at number one, "in use", and two live ways underneath it.  The cost
model could not price the step, and the branch for a step it cannot price asked
whether any road was shut without ever asking whether one was open.

"""

from __future__ import annotations

import unittest

from compass.graph.model import Step
from compass.projects import Plan, PlanBuilder, Project
from compass.projects.plan import BLOCKED, NOT_MEASURED, READY, WAITING
from compass.projects.requirements import Fact, RequirementData
from compass.projects.ways import Way, one_row_per_seller, seller_of

from tests.test_projects_review import a_graph


def a_step(name: str = "Case of Captured Lightning") -> Step:
    return Step("unknown", 100267, name, 18, None, "unknown", "nothing says where this comes from")


def a_closed_road(name: str = "Case of Captured Lightning") -> Fact:
    return Fact(page=name, property="Sells item", value=name, group="acquisition",
                pulled_at="2026-09-19",
                extra={"Has vendor": ["Gharr Leadclaw/Bulk Exchanges"],
                       "Has availability": ["Historical"]},
                source_page="Gharr Leadclaw#vendor1")


def an_open_road(name: str = "Case of Captured Lightning") -> Fact:
    return Fact(page=name, property="Contains item", value=name, group="acquisition",
                pulled_at="2026-09-19",
                extra={"Contained in": ["Citadel of Zakiros: Hero's Choice Chest"]},
                source_page="Citadel of Zakiros: Hero's Choice Chest")


def a_line(*facts: Fact, step: Step | None = None):  # type: ignore[no-untyped-def]
    builder = PlanBuilder(graph=a_graph(), data=RequirementData(facts))
    return builder._line(step or a_step(), Plan(project=Project(name="Obsidian Light Pants")))


class AClosedRoadBlocksNothingWhileOneIsOpenTests(unittest.TestCase):
    def test_with_both_on_record_the_line_takes_the_open_one(self) -> None:
        line = a_line(a_closed_road(), an_open_road())
        self.assertNotEqual(BLOCKED, line.state)
        self.assertNotIn("the only road on record", line.how)
        self.assertNotIn("Gharr Leadclaw", line.how)
        self.assertIn("Citadel of Zakiros: Hero's Choice Chest", line.how)

    def test_the_open_way_is_the_lines_way_not_a_note_beside_it(self) -> None:
        line = a_line(a_closed_road(), an_open_road())
        self.assertEqual("open-road", line.source)
        self.assertEqual("earn", line.kind)
        self.assertEqual("", line.unblock)

    def test_a_line_whose_open_way_has_no_measured_pace_waits(self) -> None:
        # The rule every other line follows, the one the blocked branch has
        # always followed: READY is for something he can do now, and a way whose
        # pace nobody has measured is not a day he can count on.
        line = a_line(a_closed_road(), an_open_road())
        self.assertEqual(NOT_MEASURED, line.time)
        self.assertEqual(WAITING, line.state)

    def test_with_every_road_shut_it_still_says_so_and_stays_blocked(self) -> None:
        line = a_line(a_closed_road())
        self.assertEqual(BLOCKED, line.state)
        self.assertIn("the only road on record", line.how)
        self.assertIn("Gharr Leadclaw", line.how)
        self.assertIn("historical, no longer available", line.how)

    def test_with_nothing_on_record_at_all_it_is_not_blocked(self) -> None:
        # Not knowing where a thing comes from is not a road shut today.  Since
        # block 11's section 2 it is not "waiting" either: NOT KNOWN is its own
        # state, because waiting says something will come and this says nobody
        # knows how.
        from compass.projects import NOT_KNOWN

        line = a_line()
        self.assertEqual(NOT_KNOWN, line.state)
        self.assertNotEqual(BLOCKED, line.state, "the game is not stopping him")
        # And the words are the one sentence only this lookup may say (block
        # 11, section 1), with what to do about it.
        self.assertIn("Compass does not know how this is got", line.how)
        self.assertIn("record how it is made", line.how)


class OneRowPerSellerTests(unittest.TestCase):
    """Section 3: the plan's own route and the wiki's vendor are one row."""

    def the_plans_route(self) -> Way:
        return Way(key="plan", words="Legendary Retired Commander Burn Razor, Armistice Bastion",
                   copper=0, time="now", in_use=True)

    def the_wikis_vendor(self) -> Way:
        return Way(key="vendor:Legendary Retired Commander Burn Razor",
                   words="Legendary Retired Commander Burn Razor, Armistice Bastion",
                   place="Armistice Bastion", waypoint="[&BMULAAA=]",
                   after="for Testimony of Castoran Heroics", wants=500,
                   currency="Testimony of Castoran Heroics", time="now", days=0)

    def test_two_sources_naming_one_seller_are_one_row(self) -> None:
        found = one_row_per_seller([self.the_plans_route(), self.the_wikis_vendor()])
        self.assertEqual(1, len(found))
        self.assertEqual("plan", found[0].key, "the row that was in use keeps its place")
        self.assertTrue(found[0].in_use)

    def test_the_folded_row_keeps_what_the_other_one_knew(self) -> None:
        found = one_row_per_seller([self.the_plans_route(), self.the_wikis_vendor()])
        kept = found[0]
        self.assertEqual("Armistice Bastion", kept.place)
        self.assertEqual("[&BMULAAA=]", kept.waypoint)
        self.assertEqual(500, kept.wants)
        self.assertEqual("Testimony of Castoran Heroics", kept.currency)
        self.assertEqual("for Testimony of Castoran Heroics", kept.after)

    def test_two_vendors_of_one_name_are_one_row(self) -> None:
        twice = [self.the_wikis_vendor(), self.the_wikis_vendor()]
        self.assertEqual(1, len(one_row_per_seller(twice)))

    def test_other_sellers_are_all_still_listed(self) -> None:
        other = Way(key="vendor:Legendary Commander War Razor", words="Legendary Commander War Razor")
        found = one_row_per_seller([self.the_plans_route(), self.the_wikis_vendor(), other])
        self.assertEqual(["plan", "vendor:Legendary Commander War Razor"], [w.key for w in found])

    def test_a_row_about_nobody_is_never_folded_into_anything(self) -> None:
        craft = Way(key="plan", words="craft it with Babyrasta, Weaponsmith 500")
        post = Way(key="way:2", words="buy it on the trading post")
        found = one_row_per_seller([craft, post])
        self.assertEqual(2, len(found))
        self.assertEqual("", seller_of(craft))
        self.assertEqual("", seller_of(post))

    def test_a_seller_the_plan_is_not_using_keeps_its_own_row(self) -> None:
        mine = Way(key="plan", words="craft it with Babyrasta, Weaponsmith 500", in_use=True)
        found = one_row_per_seller([mine, self.the_wikis_vendor()])
        self.assertEqual(2, len(found))
        self.assertTrue(found[0].in_use)
        self.assertFalse(found[1].in_use)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
