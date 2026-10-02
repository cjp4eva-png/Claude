"""His pin first (block 41, section 1a; question 185, his answer of 1 Oct 22:08: "my pin first obviously"; THE list
item 191): the Appointments box shows his pins first - a run that is on first, then the soonest start - then what his
plans need, and the overlay's "Next", the box's first row the schedule clocks, is his pin whenever he has one.

The made schedule of the feed tests (tests/test_the_overlay_feed.a_schedule) at its moment, 30 Sep 18:42:13 UTC: the
Megadestroyer's 18:30 run is on (15 minutes), the Fire Elemental starts at 18:45, the Defense of Amnytas his Obsidian
Light Pants plan needs at 20:00, his Convergence at 21:00."""

from __future__ import annotations

import datetime as _dt
import unittest
from types import SimpleNamespace

from compass import overlay
from compass.screens import command as command_screen

from tests.compass_support import temp_root
from tests.test_the_overlay_feed import (MOMENT, AWindow, a_meta_row, a_named_row, a_schedule, the_maps,
                                         the_unlock_lists)


def a_pin(what: str) -> SimpleNamespace:
    return SimpleNamespace(id=f"pin-{what.lower()}", what=what, kind="event", key=f"event:{what.lower()}")


CONVERGENCE, MEGADESTROYER, FIRE = a_pin("Convergence"), a_pin("Megadestroyer"), a_pin("Fire Elemental")
OBSIDIAN = ("Obsidian Light Pants", a_meta_row("Pouch of Stardust", "The Defense of Amnytas", "[&BDQOAAA=]"))


class HisPinFirst(unittest.TestCase):
    def setUp(self) -> None:
        from unittest import mock

        held = mock.patch("compass.sources.estreya.ADDITIONS", temp_root() / "no-additions.json")
        held.start()
        self.addCleanup(held.stop)
        self.root = temp_root()
        a_schedule(self.root)
        the_maps(self.root)
        the_unlock_lists(self.root)
        self.window = AWindow(self.root)

    def the_box(self, at: _dt.datetime = MOMENT) -> dict:
        built = self.window.plans_ready() or {"store": SimpleNamespace(active=[]), "plans": {}}
        return command_screen.appointments(built["store"], built["plans"], self.window.mine(),
                                           events=self.window.events(), now=at)

    def the_feed(self, at: _dt.datetime = MOMENT) -> dict:
        return overlay.Feed(self.window, clock=lambda: at, fetch=None).keep()["appointment"]

    def test_his_pin_comes_before_what_his_plans_need_in_the_box_and_the_feed(self) -> None:
        self.window.pins = (CONVERGENCE,)
        self.window.plans_need(OBSIDIAN)
        rows = command_screen.rows_in_order(self.the_box())
        self.assertEqual([("Convergence", "pinned"), ("The Defense of Amnytas", "needed")],
                         [(row["what"], row["part"]) for row in rows], "his pins, then what his plans need")
        appointment = self.the_feed()
        self.assertEqual(("Convergence", "next at 17:00, every 3 hours", "Lowland Shore"),
                         (appointment["name"], appointment["when"], appointment["map"]),
                         "the overlay's Next is his pin, though the plan's need starts an hour sooner")

    def test_with_no_pin_the_plans_need_is_first(self) -> None:
        self.window.plans_need(OBSIDIAN)
        self.assertEqual(["The Defense of Amnytas"], [r["what"] for r in command_screen.rows_in_order(self.the_box())])
        self.assertEqual(("The Defense of Amnytas", "Obsidian Light Pants needs Pouch of Stardust"),
                         (self.the_feed()["name"], self.the_feed()["project_words"]))

    def test_a_pinned_run_that_is_on_comes_first_then_the_soonest(self) -> None:
        self.window.pins = (CONVERGENCE, FIRE, MEGADESTROYER)
        self.window.plans_need(OBSIDIAN)
        rows = command_screen.rows_in_order(self.the_box())
        self.assertEqual([("Megadestroyer", "on now, every 3 hours"), ("Fire Elemental", "next at 14:45, every 2 hours"),
                          ("Convergence", "next at 17:00, every 3 hours"), ("The Defense of Amnytas", "next at 16:00")],
                         [(row["what"], row["when"]) for row in rows],
                         "on now first, then by the next start, whatever the order he pinned them in")
        appointment = self.the_feed()
        self.assertEqual(("Megadestroyer", 0.0), (appointment["name"], appointment["seconds_to_start"]),
                         "the overlay draws now while its run is on")
        after = MOMENT + _dt.timedelta(minutes=5)            # the Megadestroyer's run ended at 18:45
        self.assertEqual(["Fire Elemental", "Convergence", "Megadestroyer"],
                         [r["what"] for r in command_screen.rows_in_order(self.the_box(after))][:3])
        self.assertEqual("Fire Elemental", self.the_feed(after)["name"])

    def test_a_pin_the_schedule_has_no_time_for_comes_after_the_clocked_ones_and_is_passed_over(self) -> None:
        self.window.pins = (a_pin("Nobody Times This"), CONVERGENCE)
        rows = command_screen.rows_in_order(self.the_box())
        self.assertEqual(["Convergence", "Nobody Times This"], [r["what"] for r in rows])
        self.assertEqual("Convergence", self.the_feed()["name"])

    def test_with_neither_a_pin_nor_a_timed_need_the_schedule_s_first_as_before(self) -> None:
        self.window.plans_need(("Nothing Timed", a_named_row("Gift of Nothing", "buy it from the vendor")))
        self.assertEqual("Fire Elemental", self.the_feed()["name"])


class ThePhoneSaysTheBoxsOrder(unittest.TestCase):
    def test_his_pins_his_own_rows_then_the_plans_needs(self) -> None:
        from compass.mcp.tools import _appointment_rows

        box = {"pinned": [{"what": "Convergence", "when": "next at 17:00"}],
               "needed": [{"what": "The Defense of Amnytas", "when": "next at 16:00", "why": "Pants needs Pouch"}],
               "yours": [{"what": "Kill 25 for Karmic Retribution", "when": "back at 20:00", "said": "Written."}]}
        rows = _appointment_rows(box)
        self.assertEqual([("Convergence", "pinned"), ("Kill 25 for Karmic Retribution", "yours"),
                          ("The Defense of Amnytas", "needed")], [(r["what"], r["part"]) for r in rows])


if __name__ == "__main__":
    unittest.main()
