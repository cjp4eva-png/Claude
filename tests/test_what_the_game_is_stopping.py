"""(Block 11, section 9) The Command Center says what is shut and what is not known.

His item 16: a High project with ninety-six blocked steps looked fine on that
board, because "Do next" lists only what can be done now.  The strip says, per
project, how many steps the game stops, the ROOT cause once, and how many steps
wait behind it - and under it one line for anything nobody knows a way to.

WAITING is not BLOCKED and is not here.
"""

from __future__ import annotations

import unittest

from compass.projects.model import Project, ProjectStore
from compass.projects.plan import Line, Plan
from compass.screens.command import NOTHING_SHUT, what_is_shut


def a_line(step: str, state: str = "BLOCKED", unblock: str = "") -> Line:
    return Line(state=state, kind="buy", step=step, need=1, have=0, unblock=unblock,
                how="a seller, somewhere")


def a_world(*projects_and_lines):
    store = ProjectStore()
    store.projects = []
    plans = {}
    for name, lines in projects_and_lines:
        store.projects.append(Project(name=name, kind="item", item_id=1))
        plan = Plan(project=store.projects[-1])
        plan.lines = list(lines)
        plans[name] = plan
    return store, plans


class WhatIsShutTests(unittest.TestCase):
    def test_the_root_cause_is_said_once_with_what_waits_behind_it(self) -> None:
        shut = [a_line("Transcendental Binding",
                       unblock="Scholar Glenna, Hall of Chains; not unlocked yet: To unlock this "
                               "collection, you need to loot a victory chest from any raid"),
                a_line("Meditation Logbook",
                       unblock="at a Mystic Forge; not unlocked yet: To unlock this collection, "
                               "you need to loot a victory chest from any raid")]
        store, plans = a_world(("Coalescence", shut))
        said = what_is_shut(store, plans)
        row = said["rows"][0]
        self.assertEqual("Coalescence", row["project"])
        self.assertEqual(2, row["steps"])
        self.assertTrue(row["cause"].startswith("not unlocked yet"), row["cause"])
        self.assertEqual(1, row["behind"], "one more step waits behind the same cause")

    def test_the_reason_beats_the_place_the_seller_stands_in(self) -> None:
        store, plans = a_world(("Warbringer", [
            a_line("Commander's Wings of War",
                   unblock="Legendary Retired Commander Burn Razor, Armistice Bastion; "
                           "reach WvW rank 350; you are 107, 243 to go")]))
        said = what_is_shut(store, plans)
        self.assertIn("reach WvW rank 350", said["rows"][0]["cause"])

    def test_waiting_is_not_in_the_strip(self) -> None:
        store, plans = a_world(("Conflux", [a_line("Gift of Battle", state="WAITING"),
                                            a_line("Vision Crystal", state="READY")]))
        said = what_is_shut(store, plans)
        self.assertEqual([], said["rows"])
        self.assertEqual(NOTHING_SHUT, said["none"])

    def test_a_row_nobody_knows_a_way_to_gets_its_own_line(self) -> None:
        store, plans = a_world(("The Ascension", [a_line("Perfect Mist Core", state="NOT KNOWN")]))
        said = what_is_shut(store, plans)
        self.assertEqual([], said["rows"], "not knowing is not the game stopping him")
        self.assertIn("Compass does not know how to get 1 thing", said["not_known"])
        self.assertIn("Perfect Mist Core", said["not_known"])

    def test_nothing_shut_and_nothing_unknown_says_so(self) -> None:
        store, plans = a_world(("Conflux", [a_line("Gift of Battle", state="READY")]))
        said = what_is_shut(store, plans)
        self.assertEqual([], said["rows"])
        self.assertEqual("", said["not_known"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
