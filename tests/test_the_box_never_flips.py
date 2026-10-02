"""The Appointments box never flips while the plans are worked out again (block 41, section 1b; THE list item 191,
his words of 1 Oct 20:47: "when i go to the point it tells me to go it switches to another activity on another
map").

The viewing window reloads prices every five minutes and the account every ten, and works the plans out again after
each; for those seconds the box had no plan rows, its first row became his pin and the overlay's "Next" flipped
between the two.  Now the box - and the feed that follows its first row - keeps the last plans worked out until the
new ones land, and says its "Plans being read" words only before the first work-out after a start."""

from __future__ import annotations

import threading
import unittest
from types import SimpleNamespace

from compass import overlay
from compass.screens import command as command_screen

from tests.compass_support import temp_root
from tests.test_the_overlay_feed import MOMENT, AWindow, a_meta_row, a_schedule, the_maps, the_unlock_lists

READING_WORDS = "Plans being read; what they need at a set time is filled in after that."
OBSIDIAN = ("Obsidian Light Pants", a_meta_row("Pouch of Stardust", "The Defense of Amnytas", "[&BDQOAAA=]"))
CONVERGENCE = SimpleNamespace(id="pin-convergence", what="Convergence", kind="event", key="event:convergence")


class ReWorking(AWindow):
    """The window while its plans are worked out again: none fresh (``plans_ready``), the last ones kept."""

    def __init__(self, root) -> None:
        super().__init__(root)
        self.re_working = False

    def plans_ready(self):
        return None if self.re_working else self._built

    def plans_for_the_box(self):
        return self._built


class TheFeedKeepsTheLastPlans(unittest.TestCase):
    def setUp(self) -> None:
        from unittest import mock

        held = mock.patch("compass.sources.estreya.ADDITIONS", temp_root() / "no-additions.json")
        held.start()
        self.addCleanup(held.stop)
        self.root = temp_root()
        a_schedule(self.root)
        the_maps(self.root)
        the_unlock_lists(self.root)

    def the_feed(self, window) -> dict:
        return overlay.Feed(window, clock=lambda: MOMENT, fetch=None).keep()["appointment"]

    def test_while_the_plans_are_re_worked_next_stays_on_what_they_need(self) -> None:
        window = ReWorking(self.root)
        window.plans_need(OBSIDIAN)
        before = self.the_feed(window)
        window.re_working = True
        during = self.the_feed(window)
        self.assertEqual(("The Defense of Amnytas", "Obsidian Light Pants needs Pouch of Stardust"),
                         (during["name"], during["project_words"]), "never the schedule's first, never the reading words")
        self.assertEqual(before, during)

    def test_the_reading_words_only_before_the_first_work_out(self) -> None:
        window = ReWorking(self.root)
        window.pins = (CONVERGENCE,)
        first = self.the_feed(window)
        self.assertEqual(("Convergence", READING_WORDS), (first["name"], first["project_words"]))


class TheWindowKeepsTheLastPlans(unittest.TestCase):
    """compass.server.AppState.plans_for_the_box, on a stand-in of the window's own fields."""

    def a_window(self, *, fresh=None, last=None) -> SimpleNamespace:
        window = SimpleNamespace(lock=threading.Lock(), _last_plans=last, plans_ready=lambda: fresh,
                                 project_store=lambda: "the projects now")
        return window

    def ask(self, window) -> object:
        from compass.server import AppState

        return AppState.plans_for_the_box(window)

    def test_the_plans_in_hand_first(self) -> None:
        fresh = {"plans": {"a": 1}, "store": "s"}
        self.assertIs(fresh, self.ask(self.a_window(fresh=fresh, last={"plans": {"old": 1}})))

    def test_while_they_are_re_worked_the_last_ones_with_the_projects_now(self) -> None:
        self.assertEqual({"plans": {"old": 1}, "store": "the projects now"},
                         self.ask(self.a_window(last={"plans": {"old": 1}})))

    def test_none_before_the_first(self) -> None:
        self.assertIsNone(self.ask(self.a_window()))


class TheScreenDrawsTheBoxFromThem(unittest.TestCase):
    def test_the_box_keeps_its_rows_while_do_next_reads(self) -> None:
        from compass.projects import Project, ProjectStore

        root = temp_root()
        a_schedule(root)
        window = AWindow(root)
        window.plans_need(OBSIDIAN)
        built = window.plans_ready()
        events = window.events()
        store = ProjectStore([Project(name="Obsidian Light Pants")])
        screen = command_screen.build(store, {}, reading=True, mine=window.mine(), events=events,
                                      now=MOMENT, box_plans=built["plans"])
        self.assertTrue(screen["reading"], "Do next still says it is reading")
        box = screen["appointments"]
        self.assertEqual(["The Defense of Amnytas"], [row["what"] for row in box["needed"]])
        self.assertNotEqual(READING_WORDS, box["none_needed"])
        before = command_screen.build(ProjectStore([]), {}, reading=True, mine=window.mine(), events=events,
                                      now=MOMENT)
        self.assertEqual(([], READING_WORDS), (before["appointments"]["needed"], before["appointments"]["none_needed"]),
                         "before the first work-out: the reading words")


if __name__ == "__main__":
    unittest.main()
