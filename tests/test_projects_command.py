"""The typed plan command, driven end to end.

A plan that crashes is worse than a plan that is wrong: it says nothing at all.
The unit tests build a PlanBuilder directly and so never touch the wiring - the
settings, the reference loaders, the store, the printing - which is exactly
where a plan has crashed before while every test passed.  These drive the
command itself, the way the owner types it.
"""

from __future__ import annotations

import contextlib
import io
import json
import unittest
from pathlib import Path

from compass.cli import main

from tests.compass_support import temp_root, with_paths_inside
from tests.test_projects_plan import ITEMS, RECIPES, CURRENCIES, NOW, write_jsonl


def a_world(root: Path) -> Path:
    """Settings, reference data and one saved project, as a real install has."""
    nas = root / "nas"
    nas.mkdir(parents=True, exist_ok=True)
    config = root / "config.local.json"
    config.write_text(json.dumps(with_paths_inside(root, {
        "features": [],
        "storage": {"directory": str(root / "archive"),
                    "gap_database": str(root / "archive" / "gaps.sqlite"),
                    "state_directory": str(root / "state")},
        "logging": {"directory": str(root / "logs"), "console": False},
        "reference": {"directory": str(root / "reference"),
                      "local_files_directory": str(nas),
                      "check_contracts": False,
                      "arenanet_sources": [], "web_sources": []},
    })), encoding="utf-8")

    ref = root / "reference"
    # Two things of one name, because that is the case the command must refuse
    # to guess at rather than pick one of.
    twins = [{"id": 90, "name": "Twin", "type": "Weapon", "rarity": "Fine", "level": 1,
              "vendor_value": 1, "flags": []},
             {"id": 91, "name": "Twin", "type": "Armor", "rarity": "Fine", "level": 1,
              "vendor_value": 1, "flags": []}]
    write_jsonl(ref / "api-items" / "items.jsonl", "items", ITEMS + twins)
    write_jsonl(ref / "api-recipes" / "recipes.jsonl", "recipes", RECIPES)
    write_jsonl(ref / "api-currencies" / "currencies.jsonl", "currencies", CURRENCIES)

    projects = root / "state" / "projects"
    projects.mkdir(parents=True, exist_ok=True)
    (projects / "projects.json").write_text(json.dumps({"projects": [
        {"name": "Aurora", "kind": "item", "item_id": 5, "quantity": 1,
         "priority": "High", "started_at": "2026-02-01T00:00:00+00:00"},
        {"name": "Vision", "kind": "item", "item_id": 6, "quantity": 1,
         "priority": "Medium", "started_at": "2026-01-01T00:00:00+00:00"},
    ]}), encoding="utf-8")
    return config


def run(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(list(args))
    return code, out.getvalue()


class ThePlanCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.config = a_world(self.root)

    def test_it_prints_a_plan_without_falling_over(self) -> None:
        code, said = run("--config", str(self.config), "projects", "plan", "Aurora")
        self.assertEqual(0, code, said)
        self.assertIn("The plan for Aurora", said)
        self.assertNotIn("Traceback", said)
        self.assertNotIn("could not be planned", said)

    def test_the_printed_plan_carries_the_shared_columns(self) -> None:
        from compass.projects import COLUMNS
        _, said = run("--config", str(self.config), "projects", "plan", "Aurora")
        for column in COLUMNS:
            self.assertIn(column.label or "state", said, f"the {column.key} column is missing")

    def test_every_line_says_what_state_it_is_in(self) -> None:
        from compass.projects import BLOCKED, DONE, NOT_KNOWN, READY, WAITING
        _, said = run("--config", str(self.config), "projects", "plan", "Aurora")
        # Everything under the rule line.  The state column has no heading of
        # its own since block 11's section 2, so the rule line is found by the
        # widest run of dashes in it rather than by a fixed one.
        rule = next(line for line in said.splitlines() if set(line.strip()) == {"-", " "}
                    and line.count("-") > 20)
        body = said.split(rule, 1)[-1]
        rows = [line for line in body.splitlines() if line.strip() and not line.startswith(("*", " "))]
        self.assertTrue(rows, "the plan printed no rows at all")
        # The footers under the table are sentences, not rows.
        footers = ("Blocked steps", "Unconfirmed,")
        for row in rows:
            if row.startswith(footers):
                continue
            self.assertTrue(row.startswith((READY, WAITING, BLOCKED, DONE, NOT_KNOWN)),
                            f"a row with no state: {row[:60]}")

    def test_it_writes_the_plan_to_a_file_when_asked(self) -> None:
        out = self.root / "aurora.txt"
        code, _ = run("--config", str(self.config), "projects", "plan", "Aurora", "--out", str(out))
        self.assertEqual(0, code)
        self.assertIn("The plan for Aurora", out.read_text(encoding="utf-8"))

    def test_a_project_that_is_not_there_says_so_and_names_the_ones_that_are(self) -> None:
        code, said = run("--config", str(self.config), "projects", "plan", "Nonsense")
        self.assertEqual(1, code)
        self.assertIn("no project called", said)
        self.assertIn("Aurora", said, "it says which projects there are")

    def test_the_list_command_serves_them_in_order(self) -> None:
        code, said = run("--config", str(self.config), "projects", "list")
        self.assertEqual(0, code, said)
        self.assertLess(said.index("Aurora"), said.index("Vision"),
                        "High is served before Medium whatever the dates say")

    def test_adding_and_removing_go_through_the_command(self) -> None:
        code, said = run("--config", str(self.config), "projects", "add", "Beryl Orb")
        self.assertEqual(0, code, said)
        code, said = run("--config", str(self.config), "projects", "plan", "Beryl Orb")
        self.assertEqual(0, code, said)
        self.assertIn("The plan for Beryl Orb", said)
        code, said = run("--config", str(self.config), "projects", "remove", "Beryl Orb")
        self.assertEqual(0, code, said)
        self.assertIn("removed", said)

    def test_adding_something_that_is_not_there_never_guesses(self) -> None:
        code, said = run("--config", str(self.config), "projects", "add", "Not A Real Thing")
        self.assertEqual(1, code)
        self.assertIn("Nothing on your account's data matches", said)

    def test_two_things_of_one_name_are_listed_rather_than_guessed(self) -> None:
        code, said = run("--config", str(self.config), "projects", "add", "Twin")
        self.assertEqual(1, code, said)
        self.assertIn("Name one of these exactly", said)


if __name__ == "__main__":
    unittest.main()
