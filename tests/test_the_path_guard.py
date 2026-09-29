"""One guard for every path (block 4, section 0).

On 17 September a test of mine wrote fourteen bytes over the owner's own Black Box
archive on the NAS.  The test never named an archive; the default is his, and the
default is what it got.  So while the tests run, every folder and file the settings
carry must lie inside the test's own temporary folder, and settings that name
anything else do not load at all - the program stops before it can write.

This file is the guard's own test: that it is on for this whole run, that it covers
every path the settings carry, that a path added to the settings later cannot skip
it, and that the one door out closes behind itself.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from gw2api.settings import (
    OPTIONS,
    PATHS_IN_SETTINGS,
    PATHS_ONLY_UNDER_ENV,
    SettingsError,
    Settings,
    StorageSettings,
    settings_from_values,
    _validate,                                  # noqa: PLC2701 - the test builds settings
)

from tests.compass_support import make_settings, outside_the_test_folder, temp_root, with_paths_inside

#: Folders of his that a test must never name.  They are the defaults, which is why
#: naming nothing at all is the dangerous case.
HIS = {
    "storage.directory": r"C:\Users\Alvar\GW2Compass\archive",
    "storage.state_directory": r"C:\Users\Alvar\GW2Compass\state",
    "storage.gap_database": r"C:\Users\Alvar\GW2Compass\archive\gaps.sqlite",
    "storage.nas_directory": r"N:\GW2 Compass\archive\market",
    "storage.published_directory": r"N:\GW2 Compass\published",
    # The NAS archive the keeper writes for ever (block 34, section 12).
    "storage.keeper_directory": r"N:\GW2 Compass\archive",
    "logging.directory": r"C:\Users\Alvar\GW2Compass\logs",
    "reference.directory": r"C:\Users\Alvar\GW2Compass\reference",
    # The folder two sessions' scratch settings wrote tiles into before it had a
    # setting of its own for the guard to watch (block 8, section 8).
    "reference.tiles_directory": r"C:\Users\Alvar\GW2Compass\reference\tiles",
    "reference.local_files_directory": r"N:\GW2 Compass",
    "drops.archive_path": r"\\192.168.1.88\NAZ\GW2BlackBox-rebuild\archives\DEDICATED-PC\archive.db",
    "drops.backups_directory": r"\\192.168.1.88\NAZ\GW2BlackBox-rebuild\archives",
    # Black Box's live file on the PC he plays on: the one a test that named
    # no path of its own would have read (block 10, section 9).
    "drops.live_archive_path": r"C:\Users\Alvaro\AppData\Local\BlackBoxArchive\archive.db",
    "market.watchlist_file": r"C:\Users\Alvar\GW2Compass\config\watchlist.json",
    "viewer.local_copy_directory": r"C:\Users\Alvar\GW2Compass\copy",
    # The karma add-on's own folder on the PC he plays on (block DR1, section 1).
    "karma.addon_directory": r"C:\Users\Alvaro\Documents\Guild Wars 2\addons\karma",
    # ...and ArcDPS's own settings file there, whose creature list the window grows (section 6).
    "karma.arcdps_ini": r"C:\Program Files\Guild Wars 2\addons\arcdps\arcdps.ini",
}


def _payload(root: Path, path: str, value: str) -> dict:
    """Settings inside ``root`` with one path, and only one, pointing at his."""
    section, name = path.split(".")
    return with_paths_inside(root, {section: {name: value}})


class TheGuardIsOnTests(unittest.TestCase):
    def test_it_names_the_temporary_folder_for_every_test_in_this_run(self) -> None:
        said = os.environ.get(PATHS_ONLY_UNDER_ENV, "")
        self.assertTrue(said, "tests/__init__.py turns the guard on for the whole suite")
        self.assertEqual(os.path.normcase(tempfile.gettempdir()), os.path.normcase(said))

    def test_the_publisher_is_held_to_the_same_folder_under_the_same_name(self) -> None:
        from compass.publish import ONLY_UNDER_ENV

        self.assertEqual(PATHS_ONLY_UNDER_ENV, ONLY_UNDER_ENV,
                         "one guard, named once: the mirror and the settings agree")

    def test_the_helper_the_tests_use_keeps_everything_inside(self) -> None:
        root = temp_root()
        settings = make_settings(root)
        for path, _ in PATHS_IN_SETTINGS:
            value = _said(settings, path)
            with self.subTest(path=path):
                if not value:
                    continue
                self.assertTrue(os.path.normcase(value).startswith(os.path.normcase(str(root))),
                                f"{path} is {value}")


def _said(settings: Settings, path: str) -> str:
    where: object = settings
    for part in path.split("."):
        where = getattr(where, part, None)
    return str(where or "")


class EveryPathIsGuardedTests(unittest.TestCase):
    """One test per path the settings carry - not a sample of them."""

    def test_each_one_on_its_own_is_refused_when_it_names_his_folder(self) -> None:
        root = temp_root()
        for path, what in PATHS_IN_SETTINGS:
            with self.subTest(path=path):
                raw = _payload(root, path, HIS[path])
                with self.assertRaises(SettingsError) as caught:
                    settings_from_values(_validate(raw, "(test)"), env={}, source="(test)")
                said = str(caught.exception)
                self.assertIn(path, said)
                self.assertIn(what, said)
                self.assertIn("What to do", said)

    def test_settings_built_in_code_are_refused_too_not_only_ones_read_from_a_file(self) -> None:
        root = temp_root()
        inside = make_settings(root)
        with self.assertRaises(SettingsError) as caught:
            Settings(client=inside.client,
                     storage=StorageSettings(directory=HIS["storage.directory"]))
        self.assertIn("storage.directory", str(caught.exception))

    def test_a_file_a_test_writes_with_no_paths_in_it_at_all_is_refused(self) -> None:
        # The shape of the accident: a config that names nothing, and gets his.
        root = temp_root()
        path = root / "config.local.json"
        path.write_text(json.dumps({"features": []}), encoding="utf-8")
        from gw2api.settings import load_settings

        with self.assertRaises(SettingsError) as caught:
            load_settings(path, env={})
        self.assertIn("drops.archive_path", str(caught.exception),
                      "the very setting that was written over")


class TheTableStaysCompleteTests(unittest.TestCase):
    """A path added to the settings next month must join the guard, or this fails."""

    @staticmethod
    def _names_a_place(default: object) -> bool:
        return (isinstance(default, str) and bool(default) and "://" not in default
                and ("%" in default or "/" in default or "\\" in default))

    def test_every_setting_whose_default_is_a_folder_is_in_the_table(self) -> None:
        named = {path for path, _ in PATHS_IN_SETTINGS}
        for option in OPTIONS:
            if self._names_a_place(option.default):
                with self.subTest(option=option.path):
                    self.assertIn(option.path, named,
                                  f"{option.path} names a place on disk and is not guarded")

    def test_the_table_names_nothing_that_is_not_a_setting(self) -> None:
        paths = {option.path for option in OPTIONS}
        for path, _ in PATHS_IN_SETTINGS:
            with self.subTest(path=path):
                self.assertIn(path, paths)

    def test_every_entry_says_what_it_is_in_plain_words(self) -> None:
        for path, what in PATHS_IN_SETTINGS:
            with self.subTest(path=path):
                self.assertTrue(what.strip())
                self.assertNotIn("_", what, f"{path}'s description reads like a variable name")


class TheDoorOutTests(unittest.TestCase):
    """One door, it says why, and it closes behind itself."""

    def test_inside_it_his_folders_load_and_afterwards_they_do_not(self) -> None:
        root = temp_root()
        raw = _payload(root, "drops.archive_path", HIS["drops.archive_path"])
        with outside_the_test_folder("proving the door opens"):
            settings = settings_from_values(_validate(raw, "(test)"), env={}, source="(test)")
            self.assertEqual(HIS["drops.archive_path"], settings.drops.archive_path)
        with self.assertRaises(SettingsError):
            settings_from_values(_validate(raw, "(test)"), env={}, source="(test)")

    def test_it_closes_even_when_the_test_inside_it_fails(self) -> None:
        with self.assertRaises(ZeroDivisionError):
            with outside_the_test_folder("proving it closes on the way out"):
                1 / 0
        self.assertTrue(os.environ.get(PATHS_ONLY_UNDER_ENV))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
