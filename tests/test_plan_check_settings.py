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

from tests.compass_support import temp_root, with_paths_inside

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
    path.write_text(json.dumps(with_paths_inside(root / "his", {
        # A made-up key of the API's own shape, nobody's (block 15, section 1a).
        "api_key": "00000000-0000-4000-8000-00000000000000000000-0000-4000-8000-000000000000",
        "api_key_env": "GW2_API_KEY",
        "api_key_file": None,
        "storage": {"directory": str(root / "his" / "archive"),
                    "gap_database": str(root / "his" / "archive" / "gaps.sqlite"),
                    "state_directory": str(state),
                    "allow_delete": True},
        "logging": {"directory": str(root / "his" / "logs"), "console": False},
        "reference": {"directory": str(root / "his" / "reference")},
    }), indent=2), encoding="utf-8")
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
        self.assertLess(at, said.index('python tools/plan_check.py "$CONFIG"'),
                        "before the plans are built")

    def test_every_run_names_that_file(self) -> None:
        # Since block 12 one process builds every plan, prints Do next and runs
        # the truths, and it is handed the scratch settings; nothing else in
        # the hook builds a plan at all.
        said = self.hook()
        at = said.index("python tools/plan_check.py")
        line = said[said.rindex("\n", 0, at):said.index("\n", at)]
        self.assertIn('"$CONFIG"', line)
        self.assertNotIn("python -m compass", said, "no second way into his plans")

    def test_the_truths_are_run_against_it_too(self) -> None:
        # The truths are handed the plans that were built from those settings,
        # rather than building a world of their own from the environment.
        tool = (HOOK.parent.parent / "tools" / "plan_check.py").read_text(encoding="utf-8")
        self.assertIn("truths.ALREADY_BUILT = (plans, reservations, world)", tool)
        import tests.test_plan_truths as truths

        handed = ({"Conflux": object()}, object(), object())
        truths.ALREADY_BUILT = handed
        try:
            self.assertIs(handed, truths.the_real_plans())
        finally:
            truths.ALREADY_BUILT = None

    def test_the_throwaway_folder_is_removed_when_it_is_done(self) -> None:
        said = self.hook()
        self.assertIn("cleanup()", said)
        self.assertIn("$SCRATCH", said)


class TheTruthsRunOnAStoreOfTheirOwnTests(unittest.TestCase):
    """The hook was not the only writer.

    ``tests.test_plan_truths`` builds the three real plans the way the typed
    command builds them, and building a plan saves things: the projects file is
    re-stamped and the currency rates are re-priced and written back.  It took
    no settings at all, so it found his ``config.local.json`` and did that to his
    store on every single run of the suite - measured on 15 September, `python
    -m unittest tests.test_plan_truths` on its own moved his projects.json and
    currency-rates.json to 14:56.
    """

    def source(self) -> str:
        return (Path(__file__).resolve().parent / "test_plan_truths.py").read_text(encoding="utf-8")

    def test_it_no_longer_builds_the_world_with_no_settings(self) -> None:
        said = self.source()
        self.assertNotIn("argparse.Namespace(config=None)", said)
        self.assertIn("argparse.Namespace(config=config)", said)

    def test_it_makes_its_own_store_from_the_same_tool_the_hook_uses(self) -> None:
        said = self.source()
        self.assertIn("from tools.plan_check_settings import write_scratch_settings", said)
        self.assertIn("a_store_of_our_own", said)

    def test_it_takes_the_hooks_settings_when_the_hook_has_set_them(self) -> None:
        from tests.test_plan_truths import a_store_of_our_own
        from unittest import mock

        with mock.patch.dict("os.environ", {"GW2_CONFIG": "somewhere.json"}):
            with a_store_of_our_own() as config:
                self.assertIsNone(config, "nothing new is made; the CLI reads GW2_CONFIG itself")

    def test_and_makes_one_when_it_has_not_and_takes_it_away_after(self) -> None:
        from tests.test_plan_truths import a_store_of_our_own
        from unittest import mock

        root = temp_root()
        config = his_config(root)
        with mock.patch.dict("os.environ", {}, clear=False):
            import os

            os.environ.pop("GW2_CONFIG", None)
            with mock.patch("tests.test_plan_truths.write_scratch_settings",
                            lambda into: write_scratch_settings(into, config=config)):
                with a_store_of_our_own() as written:
                    self.assertIsNotNone(written)
                    made = Path(written)
                    self.assertTrue(made.is_file())
                    self.assertTrue((made.parent / "state" / "projects").is_dir())
        self.assertFalse(made.exists(), "the folder goes away with the run")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
