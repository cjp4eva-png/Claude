"""The pre-commit hook shows both screens, not one.

The Projects tab and the Command Center share the plan's words.  When those
words changed and only the plan was re-read, "Earn 3 Gift of Battle" became
"Earn not priced: it is earned, not bought" and every test still passed, because
no test and no hook ever looked at the second screen.
"""

from __future__ import annotations

import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / ".githooks" / "pre-commit"


class TheHookRunsBothTests(unittest.TestCase):
    def setUp(self) -> None:
        self.said = HOOK.read_text(encoding="utf-8")

    def test_it_runs_the_projects_he_actually_has(self) -> None:
        # It ran three names typed into it - Aurora, Conflux, Coalescence - and
        # Aurora has not been on his list since 15 September, so the hook
        # refused every commit with "There is no project called Aurora".  A
        # guard that stops working when he changes his mind about a project is
        # not a guard (block 10).
        self.assertNotIn("for GOAL in Aurora Conflux Coalescence", self.said)
        self.assertIn("projects/projects.json", self.said)
        self.assertIn("while IFS= read -r GOAL", self.said)
        self.assertIn('projects plan "$GOAL"', self.said)

    def test_it_still_refuses_when_a_plan_will_not_print(self) -> None:
        self.assertIn("REFUSED - 'projects plan $GOAL' failed", self.said)
        self.assertIn("ran but printed no plan", self.said)

    def test_and_now_the_do_next_panel_as_well(self) -> None:
        self.assertIn("projects do-next", self.said)
        self.assertIn("the Command Center's Do next, from the same checkout", self.said)

    def test_it_refuses_when_that_panel_cannot_print(self) -> None:
        self.assertIn("Do next panel failed on what you are committing", self.said)
        self.assertIn("Do next ran but printed no panel", self.said)

    def test_a_change_to_either_screen_wakes_it(self) -> None:
        """It watched compass/screens/projects.py alone, so a change to the
        Command Center's own file ran nothing."""
        self.assertIn("compass/screens/", self.said)
        self.assertNotIn("compass/screens/projects", self.said)

    def test_and_the_file_the_forge_rule_lives_in(self) -> None:
        self.assertIn("compass/forge", self.said)


class TheCommandItCallsTests(unittest.TestCase):
    def test_the_cli_has_it(self) -> None:
        from compass.cli import build_parser

        for action in build_parser()._actions:
            if hasattr(action, "_name_parser_map"):
                projects = action._name_parser_map["projects"]
                for inner in projects._actions:
                    if hasattr(inner, "_name_parser_map"):
                        self.assertIn("do-next", inner._name_parser_map)
                        return
        self.fail("no projects sub-commands at all")

    def test_it_prints_the_panel_in_the_screens_own_words(self) -> None:
        from compass.projects import Project, ProjectStore
        from compass.projects.plan import Line, Plan
        from compass.screens.command import print_do_next

        project = Project(name="Conflux", kind="item")
        plan = Plan(project=project)
        plan.lines.append(Line(state="READY", kind="earn", step="Gift of Battle",
                               need=5, have=2, how="the Gift of Battle reward track"))
        said = print_do_next(ProjectStore([project]), {"Conflux": plan})
        self.assertIn("Do next: ", said)
        self.assertIn("Earn 3 Gift of Battle", said)
        self.assertIn("the Gift of Battle reward track", said)

    def test_the_readme_documents_it(self) -> None:
        readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
        self.assertIn("compass projects do-next", readme)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
