"""(Block 10, section 2) A discontinued way is never the plan's way.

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
        # Not knowing where a thing comes from is not a road shut today.
        line = a_line()
        self.assertEqual(WAITING, line.state)
        self.assertIn("nothing says where this comes from", line.how)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
