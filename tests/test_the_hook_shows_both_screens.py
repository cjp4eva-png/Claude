"""The pre-commit hook shows both screens, not one.

The Projects tab and the Command Center share the plan's words.  When those
words changed and only the plan was re-read, "Earn 3 Gift of Battle" became
"Earn not priced: it is earned, not bought" and every test still passed, because
no test and no hook ever looked at the second screen.

Since block 12 the hook does all of it in one process (tools/plan_check.py): the
world loaded once, every plan built once, each of his plans printed, Do next
printed from those same plans, and the truths run against them.  These tests
hold every guard the four separate commands used to hold.
"""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.compass_support import temp_root

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".githooks" / "pre-commit"
TOOL = ROOT / "tools" / "plan_check.py"


class TheHookRunsBothTests(unittest.TestCase):
    def setUp(self) -> None:
        self.said = HOOK.read_text(encoding="utf-8")
        self.tool = TOOL.read_text(encoding="utf-8")

    def test_it_runs_the_projects_he_actually_has(self) -> None:
        # It ran three names typed into it - Aurora, Conflux, Coalescence - and
        # Aurora has not been on his list since 15 September, so the hook
        # refused every commit with "There is no project called Aurora".  A
        # guard that stops working when he changes his mind about a project is
        # not a guard (block 10).
        from tools.plan_check import his_goals

        self.assertNotIn("for GOAL in Aurora Conflux Coalescence", self.said)
        self.assertIn("python tools/plan_check.py", self.said)
        root = temp_root()
        (root / "state" / "projects").mkdir(parents=True)
        (root / "state" / "projects" / "projects.json").write_text(json.dumps({"projects": [
            {"name": "Obsidian Light Pants"}, {"name": "Conflux"},
            {"name": "Aurora", "done_at": "2026-09-15T00:00:00+00:00"}]}), encoding="utf-8")
        config = root / "config.json"
        config.write_text(json.dumps({"storage": {"state_directory": str(root / "state")}}),
                          encoding="utf-8")
        self.assertEqual(["Obsidian Light Pants", "Conflux"], his_goals(str(config)),
                         "his projects, from his store, and never one already done")

    def test_it_still_refuses_when_a_plan_will_not_print(self) -> None:
        self.assertIn("'projects plan {goal}' failed on what you are committing.", self.tool)
        self.assertIn("ran but printed no plan", self.tool)

    def test_and_now_the_do_next_panel_as_well(self) -> None:
        self.assertIn("print_do_next(world.store, plans, world.graph.account)", self.tool)
        self.assertIn("the Command Center's Do next, from the same checkout", self.tool)

    def test_it_refuses_when_that_panel_cannot_print(self) -> None:
        self.assertIn("Do next panel failed on what you are committing", self.tool)
        self.assertIn("Do next ran but printed no panel", self.tool)

    def test_a_change_to_either_screen_wakes_it(self) -> None:
        """It watched compass/screens/projects.py alone, so a change to the
        Command Center's own file ran nothing."""
        self.assertIn("compass/screens/", self.said)
        self.assertNotIn("compass/screens/projects", self.said)

    def test_and_the_file_the_forge_rule_lives_in(self) -> None:
        self.assertIn("compass/forge", self.said)


class _Store:
    def __init__(self, names):
        self.names = list(names)

    def get(self, name):
        return SimpleNamespace(name=name) if name in self.names else None

    def __iter__(self):
        return iter(SimpleNamespace(name=n) for n in self.names)


class _World:
    """What the check reads of a world, and a count of how often it is asked."""

    def __init__(self, names, plans):
        self.store = _Store(names)
        self.graph = SimpleNamespace(account=None)
        self._plans = plans
        self.built = 0

    def plans(self, *, rates_kept=()):  # noqa: ANN001 - the commit check names the rates it reused
        self.built += 1
        return self._plans, "the reservations"


class TheCheckIsOneProcessTests(unittest.TestCase):
    """Block 12, section 1: one world, one build, and every refusal it had."""

    def setUp(self) -> None:
        self.root = temp_root()
        (self.root / "state" / "projects").mkdir(parents=True)
        (self.root / "state" / "projects" / "projects.json").write_text(json.dumps(
            {"projects": [{"name": "Obsidian Light Pants"}, {"name": "Conflux"}]}), encoding="utf-8")
        self.config = self.root / "config.json"
        self.config.write_text(json.dumps({"storage": {"state_directory": str(self.root / "state")}}),
                               encoding="utf-8")
        self.loads = 0
        self.handed = []

    def run_it(self, world, *, plan_text=None, panel="Do next: 2 in all, 2 shown\n  and nothing after them",
               truths_pass=True):
        import gc

        from tools import plan_check

        # The check freezes everything alive, for its own speed (gc.freeze): in its own process that ends a few
        # seconds later; in this one it would hide every object of the suite from the collector until the run's
        # end (block 40, section 1g).
        self.addCleanup(gc.unfreeze)

        def load(_):
            self.loads += 1
            return world

        def printed(plan):
            return plan_text if plan_text is not None else f"The plan for {plan}\n  one line"

        test = self

        class Truth(unittest.TestCase):
            def test_it(self):
                import tests.test_plan_truths as truths

                test.handed.append(truths.ALREADY_BUILT)
                self.assertTrue(truths_pass, "a truth that fails")

        heard = io.StringIO()
        with mock.patch("compass.cli._project_world", load), \
                mock.patch("compass.screens.projects.print_plan", printed), \
                mock.patch("compass.screens.command.print_do_next", lambda *a, **k: panel), \
                mock.patch.object(unittest.defaultTestLoader, "loadTestsFromModule",
                                  lambda module: unittest.TestSuite([Truth("test_it")])), \
                redirect_stdout(heard):
            answer = plan_check.run(str(self.config), self.root / "out")
        return answer, heard.getvalue()

    def test_the_world_is_loaded_once_and_every_plan_built_once(self) -> None:
        world = _World(["Obsidian Light Pants", "Conflux"],
                       {"Obsidian Light Pants": "Obsidian Light Pants", "Conflux": "Conflux"})
        answer, said = self.run_it(world)
        self.assertEqual(0, answer, said)
        self.assertEqual(1, self.loads, "one world for the plans, Do next and the truths")
        self.assertEqual(1, world.built, "one build of every plan")
        self.assertIn("pre-commit: Obsidian Light Pants still prints.", said)
        self.assertIn("pre-commit: Conflux still prints.", said)
        self.assertIn("pre-commit:   Do next: 2 in all, 2 shown", said)
        self.assertIn("pre-commit: the plans satisfy every truth.", said)

    def test_the_truths_are_handed_those_very_plans(self) -> None:
        plans = {"Obsidian Light Pants": "Obsidian Light Pants", "Conflux": "Conflux"}
        world = _World(["Obsidian Light Pants", "Conflux"], plans)
        self.run_it(world)
        self.assertEqual(1, len(self.handed))
        self.assertIs(plans, self.handed[0][0])
        self.assertIs(world, self.handed[0][2])
        import tests.test_plan_truths as truths

        self.assertIsNone(truths.ALREADY_BUILT, "and taken back afterwards")

    def test_a_project_that_is_not_there_is_refused(self) -> None:
        world = _World(["Conflux"], {"Conflux": "Conflux"})
        answer, said = self.run_it(world)
        self.assertEqual(1, answer)
        self.assertIn("REFUSED - 'projects plan Obsidian Light Pants' failed on what you are committing.", said)

    def test_a_plan_that_prints_nothing_is_refused(self) -> None:
        world = _World(["Obsidian Light Pants", "Conflux"],
                       {"Obsidian Light Pants": "x", "Conflux": "y"})
        answer, said = self.run_it(world, plan_text="nothing of the kind")
        self.assertEqual(1, answer)
        self.assertIn("REFUSED - 'Obsidian Light Pants' ran but printed no plan.", said)

    def test_a_plan_that_crashes_is_refused(self) -> None:
        class Broken(_World):
            def plans(self, *, rates_kept=()):  # noqa: ANN001
                raise RuntimeError("the walk fell over")

        answer, said = self.run_it(Broken(["Obsidian Light Pants"], {}))
        self.assertEqual(1, answer)
        self.assertIn("REFUSED - 'projects plan Obsidian Light Pants' failed", said)
        self.assertIn("the walk fell over", said)

    def test_a_do_next_panel_that_prints_nothing_is_refused(self) -> None:
        world = _World(["Obsidian Light Pants", "Conflux"],
                       {"Obsidian Light Pants": "Obsidian Light Pants", "Conflux": "Conflux"})
        answer, said = self.run_it(world, panel="")
        self.assertEqual(1, answer)
        self.assertIn("REFUSED - Do next ran but printed no panel.", said)

    def test_a_truth_that_fails_is_refused(self) -> None:
        world = _World(["Obsidian Light Pants", "Conflux"],
                       {"Obsidian Light Pants": "Obsidian Light Pants", "Conflux": "Conflux"})
        answer, said = self.run_it(world, truths_pass=False)
        self.assertEqual(1, answer)
        self.assertIn("REFUSED - a plan broke one of the truths it has to satisfy.", said)
        self.assertIn("a truth that fails", said)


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
