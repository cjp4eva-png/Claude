"""(Block 10, section 6) The Command Center never shows a silent old list.

On 19 September he set Obsidian Light Pants from High to Low (saved 07:03:54Z)
and saved a new project, Conflux, as High (07:04:44Z).  Both were in the
projects file at once.  Going from Projects to the Command Center, "Do next"
still showed Obsidian Light Pants as HIGH and no Conflux at all, with no word
that anything was being worked out; at 07:07:31Z the window's own /api/command
answered correctly.

Which of the two he saw: the page.  ``command.js``'s ``open()`` asked the server
again only when it had never had an answer, so showing the screen redrew
whatever it had last been told.  The server reads the projects file fresh on
every request and its plan cache is keyed on that file's own timestamp, so it
had the new labels all along - and its Do next panel left out a project whose
plan was not built yet rather than saying so.

Both are fixed here: showing the screen always asks again, and a project whose
plan is not built has a line of its own.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from compass.projects import Plan, Project, ProjectStore
from compass.screens import command

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"


def a_store(*projects: Project) -> ProjectStore:
    store = ProjectStore()
    store.projects.extend(projects)
    return store


class AProjectWithNoPlanYetSaysSoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = a_store(Project(name="Conflux", item_id=93105, priority="High"),
                             Project(name="Obsidian Light Pants", item_id=101501, priority="Low"))

    def test_each_one_gets_a_line_of_its_own(self) -> None:
        actions = command.actions_for(self.store, {}, None, 42.0)
        self.assertEqual(["Conflux", "Obsidian Light Pants"], [a.project for a in actions])
        self.assertEqual(["working out Conflux's plan",
                          "working out Obsidian Light Pants's plan"], [a.what for a in actions])
        self.assertTrue(all(a.working_out for a in actions))

    def test_the_label_and_the_order_are_the_stores_own(self) -> None:
        actions = command.actions_for(self.store, {}, None, 42.0)
        self.assertEqual(["HIGH", "LOW"], [a.priority for a in actions])
        self.assertEqual([1, 2], [a.number for a in actions])

    def test_it_says_how_long_it_took_last_time(self) -> None:
        said = command.actions_for(self.store, {}, None, 42.4)[0]
        self.assertEqual("about 42 s last time", said.time)

    def test_with_no_measurement_it_says_that_instead_of_guessing(self) -> None:
        said = command.actions_for(self.store, {}, None, None)[0]
        self.assertEqual("how long is not on record yet", said.time)

    def test_it_is_not_something_he_can_tick_off(self) -> None:
        said = command.actions_for(self.store, {}, None, 42.0)[0]
        self.assertFalse(said.can_tick)
        self.assertEqual(0, said.count)
        self.assertEqual("", said.why)
        self.assertTrue(said.to_dict()["working_out"])

    def test_a_project_whose_plan_is_built_has_no_such_line(self) -> None:
        plans = {"Conflux": Plan(project=self.store.projects[0])}
        actions = command.actions_for(self.store, plans, None, 42.0)
        self.assertEqual(["Obsidian Light Pants"], [a.project for a in actions if a.working_out])

    def test_the_screen_carries_them_while_it_is_reading(self) -> None:
        screen = command.build(self.store, {}, reading=True, reading_seconds=42.0)
        rows = screen["do_next"]["actions"]
        self.assertEqual(["working out Conflux's plan",
                          "working out Obsidian Light Pants's plan"], [r["what"] for r in rows])
        self.assertEqual(["HIGH", "LOW"], [r["priority"] for r in rows])
        self.assertTrue(screen["reading"])

    def test_with_the_plans_built_the_panel_is_the_panel_it_always_was(self) -> None:
        plans = {p.name: Plan(project=p) for p in self.store.projects}
        screen = command.build(self.store, plans, reading=False)
        self.assertEqual([], screen["do_next"]["actions"])
        self.assertFalse(screen["reading"])


class ShowingTheScreenAsksAgainTests(unittest.TestCase):
    """The page's own half: ``open()`` always asks whether what it rests on moved.

    Since block 15, section 4a, the asking is one light read (/api/stamps) and
    the reload follows only when the stamp moved - and a priority he saved or a
    project he added moves it, so what this file fixed stays fixed without
    drawing the whole screen again on a click where nothing moved.
    """

    def body(self) -> str:
        said = (WEB / "command.js").read_text(encoding="utf-8")
        return said[said.index("function open()"):said.index("$(\"nav-command\")")]

    def test_open_asks_every_time_it_is_shown_and_reloads_when_something_moved(self) -> None:
        body = self.body()
        self.assertNotIn("if (!state.data) reload();", body,
                         "showing the screen must not depend on never having had an answer")
        self.assertTrue(re.search(r'whenMoved\("command", state\.stamp, function \(\) \{ return reload\(\); \}', body), body)
        # ...and nothing in open() reloads without asking first.
        self.assertFalse(re.search(r"\n\s*reload\(\);", body), body)

    def test_it_still_puts_him_back_where_he_was(self) -> None:
        self.assertIn("state.restoreScroll", self.body())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
