"""(3) The pre-commit hook never touches his store.

The hook runs the three acceptance plans and the Do next lines from a clean
checkout, with no settings file - so it found his own ``config.local.json`` and
ran against his live store.  Every commit re-saved
``state/projects/projects.json`` and re-priced
``state/graph/currency-rates.json`` under him: the stamp moved at 04:12, 13:47
and 17:47 on 15 September without anyone touching a project.

It now writes itself a scratch settings file first: his settings with the key
taken out, his reference data, and a throwaway state directory holding a copy of
the folders a plan reads.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tests.compass_support import temp_root

from tools.plan_check_settings import COPIED, FILENAME, NO_KEY_ENV, write_scratch_settings

HOOK = Path(__file__).resolve().parent.parent / ".githooks" / "pre-commit"


def his_config(root: Path) -> Path:
    """A settings file shaped like his, with a state directory beside it."""
    state = root / "his" / "state"
    for name in ("projects", "graph", "recipes", "market", "window"):
        (state / name).mkdir(parents=True, exist_ok=True)
    (state / "projects" / "projects.json").write_text('{"projects": []}', encoding="utf-8")
    (state / "graph" / "currency-rates.json").write_text('{"rates": {}}', encoding="utf-8")
    # The two big ones the hook must not copy: 253 MB and 43 MB on his disk.
    (state / "market" / "series").mkdir(exist_ok=True)
    (state / "window" / "cache").mkdir(exist_ok=True)

    path = root / "his" / "config.local.json"
    path.write_text(json.dumps({
        "api_key": "56AB4EFF-70EC-5546-828E-B720DFFD05A3",
        "api_key_env": "GW2_API_KEY",
        "api_key_file": None,
        "storage": {"directory": str(root / "his" / "archive"),
                    "gap_database": str(root / "his" / "archive" / "gaps.sqlite"),
                    "state_directory": str(state),
                    "allow_delete": True},
        "logging": {"directory": str(root / "his" / "logs"), "console": False},
        "reference": {"directory": str(root / "his" / "reference")},
    }, indent=2), encoding="utf-8")
    return path


class TheScratchSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.config = his_config(self.root)
        self.into = self.root / "run"
        self.into.mkdir()
        self.written = write_scratch_settings(self.into, config=self.config)
        self.raw = json.loads(self.written.read_text(encoding="utf-8"))
        self.his = json.loads(self.config.read_text(encoding="utf-8"))

    def test_it_is_written_into_the_folder_the_hook_will_delete(self) -> None:
        self.assertEqual(self.into / FILENAME, self.written)

    def test_the_state_directory_is_the_throwaway_one(self) -> None:
        self.assertEqual(str(self.into / "state"), self.raw["storage"]["state_directory"])
        self.assertNotEqual(self.his["storage"]["state_directory"],
                            self.raw["storage"]["state_directory"])

    def test_the_gap_database_and_the_logs_go_there_too(self) -> None:
        self.assertTrue(self.raw["storage"]["gap_database"].startswith(str(self.into)))
        self.assertTrue(self.raw["logging"]["directory"].startswith(str(self.into)))

    def test_the_reference_directory_is_still_his(self) -> None:
        """It is read, never written: the refresh job owns that folder."""
        self.assertEqual(self.his["reference"]["directory"], self.raw["reference"]["directory"])

    def test_the_archive_is_still_his_because_the_plan_reads_it(self) -> None:
        self.assertEqual(self.his["storage"]["directory"], self.raw["storage"]["directory"])

    def test_the_key_is_taken_out_and_cannot_come_back_from_the_environment(self) -> None:
        self.assertIsNone(self.raw["api_key"])
        self.assertIsNone(self.raw["api_key_file"])
        self.assertEqual(NO_KEY_ENV, self.raw["api_key_env"])
        self.assertNotIn("GW2_API_KEY", self.raw["api_key_env"])

    def test_nothing_may_be_deleted(self) -> None:
        self.assertFalse(self.raw["storage"]["allow_delete"])

    def test_the_folders_a_plan_reads_are_copied(self) -> None:
        state = self.into / "state"
        self.assertTrue((state / "projects" / "projects.json").is_file())
        self.assertTrue((state / "graph" / "currency-rates.json").is_file())
        self.assertIn("projects", COPIED)
        self.assertIn("graph", COPIED)

    def test_the_recorders_two_big_folders_are_not(self) -> None:
        """253 MB and 43 MB, read by no plan, on every single commit."""
        state = self.into / "state"
        self.assertFalse((state / "market").exists())
        self.assertFalse((state / "window").exists())
        self.assertNotIn("market", COPIED)
        self.assertNotIn("window", COPIED)

    def test_his_own_files_are_not_moved_or_changed(self) -> None:
        his_state = Path(self.his["storage"]["state_directory"])
        self.assertEqual('{"projects": []}',
                         (his_state / "projects" / "projects.json").read_text(encoding="utf-8"))
        self.assertEqual('{"rates": {}}',
                         (his_state / "graph" / "currency-rates.json").read_text(encoding="utf-8"))

    def test_a_folder_he_does_not_have_is_simply_skipped(self) -> None:
        self.assertFalse((self.into / "state" / "ledger").exists())

    def test_the_settings_it_writes_really_load(self) -> None:
        from gw2api.settings import load_settings

        settings = load_settings(self.written, env={})
        self.assertEqual(str(self.into / "state"), str(settings.storage.state_directory))
        self.assertFalse(settings.has_key if hasattr(settings, "has_key") else settings.api_key)


class TheHookAsksForThemTests(unittest.TestCase):
    """The shell script is the thing that actually runs on every commit."""

    def hook(self) -> str:
        return HOOK.read_text(encoding="utf-8")

    def test_it_writes_a_scratch_settings_file_before_it_runs_anything(self) -> None:
        said = self.hook()
        self.assertIn("tools/plan_check_settings.py", said)
        at = said.index("plan_check_settings.py")
        self.assertLess(at, said.index("projects plan"), "before the first plan is run")

    def test_every_run_names_that_file(self) -> None:
        said = self.hook()
        for command in ("projects plan", "projects do-next"):
            at = said.index(command)
            line = said[said.rindex("\n", 0, at):said.index("\n", at)]
            self.assertIn("--config", line, command)

    def test_the_truths_are_run_against_it_too(self) -> None:
        said = self.hook()
        self.assertIn('GW2_CONFIG="$CONFIG"', said,
                      "tests.test_plan_truths takes no --config; it is told through the environment")

    def test_the_throwaway_folder_is_removed_when_it_is_done(self) -> None:
        said = self.hook()
        self.assertIn("cleanup()", said)
        self.assertIn("$SCRATCH", said)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
