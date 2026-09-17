"""Where the program writes by default.

The operator's rule: nothing is written next to the settings file.  Every
default output location lives under ``%UserProfile%\\GW2Compass`` - a folder
that is Compass-specific and shared with nothing else - and the
``%UserProfile%`` placeholder is filled in at load time so the config file
can stay readable.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from gw2api.settings import (
    DEFAULT_DATA_ROOT,
    LoggingSettings,
    StorageSettings,
    example_config,
    expand_path,
    load_settings,
)

from tests.compass_support import outside_the_test_folder


class DefaultLocationTests(unittest.TestCase):
    def test_every_default_output_location_is_under_the_compass_folder(self) -> None:
        for name, value in {
            "storage.directory": StorageSettings().directory,
            "storage.gap_database": StorageSettings().gap_database,
            "storage.state_directory": StorageSettings().state_directory,
            "logging.directory": LoggingSettings().directory,
        }.items():
            with self.subTest(setting=name):
                self.assertTrue(
                    value.startswith(DEFAULT_DATA_ROOT),
                    f"{name} defaults to {value!r}, which is not under {DEFAULT_DATA_ROOT}",
                )

    def test_no_default_is_a_relative_path_next_to_the_config(self) -> None:
        # "data", "logs" and "state" would land beside whatever config file the
        # program was started with.  That is exactly what the operator ruled out.
        example = example_config()
        for setting in ("directory", "gap_database", "state_directory"):
            with self.subTest(setting=f"storage.{setting}"):
                self.assertIn("GW2Compass", example["storage"][setting])
        self.assertIn("GW2Compass", example["logging"]["directory"])

    def test_the_shared_folder_name_is_compass_specific(self) -> None:
        # Must never collide with GW2EI or GW2BlackBox, which stay installed.
        self.assertTrue(DEFAULT_DATA_ROOT.endswith("/GW2Compass"))
        self.assertNotIn("GW2EI", DEFAULT_DATA_ROOT)
        self.assertNotIn("BlackBox", DEFAULT_DATA_ROOT)


class ExpansionTests(unittest.TestCase):
    def test_userprofile_is_expanded_whatever_its_capitalisation(self) -> None:
        env = {"USERPROFILE": r"C:\Users\someone"}
        expanded = expand_path("%UserProfile%/GW2Compass/archive", env)
        self.assertNotIn("%", expanded)
        self.assertTrue(expanded.replace("\\", "/").endswith("someone/GW2Compass/archive"))

    def test_localappdata_still_expands_for_anyone_who_sets_it(self) -> None:
        env = {"LOCALAPPDATA": r"C:\Users\someone\AppData\Local"}
        expanded = expand_path("%LocalAppData%/GW2Compass", env)
        self.assertTrue(expanded.replace("\\", "/").endswith("someone/AppData/Local/GW2Compass"))

    def test_missing_variables_fall_back_to_a_per_user_folder(self) -> None:
        for text in ("%UserProfile%/GW2Compass", "%LocalAppData%/GW2Compass"):
            with self.subTest(text=text):
                expanded = expand_path(text, env={})
                self.assertNotIn("%", expanded)
                self.assertIn("GW2Compass", expanded)

    def test_the_default_root_is_not_under_appdata(self) -> None:
        # The build tooling on the owner's PC runs in a sandbox that redirects
        # writes under AppData to a private copy of the disk; anything written
        # there is invisible to the owner.
        self.assertNotIn("AppData", DEFAULT_DATA_ROOT)
        self.assertNotIn("LocalAppData", DEFAULT_DATA_ROOT)

    def test_an_unknown_placeholder_is_left_alone_rather_than_swallowed(self) -> None:
        self.assertIn("%NoSuchThing%", expand_path("%NoSuchThing%/x", env={}))

    def test_loaded_settings_carry_expanded_paths(self) -> None:
        directory = Path(tempfile.mkdtemp())
        config = directory / "config.local.json"
        config.write_text(json.dumps({"api_key": "0123-4567-89AB-SECRET"}), encoding="utf-8")
        env = {"USERPROFILE": str(directory)}
        with outside_the_test_folder("this is about the defaults themselves - what "
                                     "%USERPROFILE% expands to - and it only loads them"):
            settings = load_settings(config, env=env)
        for value in (
            settings.storage.directory,
            settings.storage.gap_database,
            settings.storage.state_directory,
            settings.logging.directory,
        ):
            with self.subTest(path=value):
                self.assertNotIn("%", value)
                self.assertTrue(value.startswith(str(directory)))
                self.assertIn("GW2Compass", value)

    def test_an_explicit_path_in_the_config_is_still_honoured(self) -> None:
        directory = Path(tempfile.mkdtemp())
        config = directory / "config.local.json"
        custom = directory / "elsewhere"
        config.write_text(
            json.dumps({"api_key": "0123-4567-89AB-SECRET",
                        "storage": {"directory": str(custom)}}),
            encoding="utf-8",
        )
        with outside_the_test_folder("this is about the defaults themselves - what "
                                     "%USERPROFILE% expands to - and it only loads them"):
            settings = load_settings(config, env={"USERPROFILE": str(directory)})
        self.assertEqual(str(custom), settings.storage.directory)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
