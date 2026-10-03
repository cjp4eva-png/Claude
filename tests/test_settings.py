"""§12 secrets and configuration: the key never lives in code, and a broken
config file stops startup with a sentence the operator can act on."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from gw2api.settings import (
    ARENANET_REFERENCE_SOURCES,
    DEFAULT_KEY_ENV,
    OPTIONS,
    WEB_REFERENCE_SOURCES,
    SettingsError,
    example_config,
    load_settings,
    options_table,
    redact,
)

from tests.compass_support import outside_the_test_folder, temp_root, with_paths_inside


class ConfigFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "config.local.json"

    def write(self, payload: dict) -> Path:
        # These are about the file and the key; every folder they do not name stays
        # inside this test's own, because the defaults are the owner's own folders.
        self.path.write_text(json.dumps(with_paths_inside(self.dir, payload)), encoding="utf-8")
        return self.path

    def test_a_missing_config_file_stops_startup_with_instructions(self) -> None:
        with self.assertRaises(SettingsError) as caught:
            load_settings(self.dir / "nope.json", env={})
        message = str(caught.exception)
        self.assertIn("No configuration file was found", message)
        self.assertIn("config.example.json", message)
        self.assertIn("What to do:", message, "an error without a remedy is half an error")

    def test_it_never_runs_on_silent_defaults(self) -> None:
        with self.assertRaises(SettingsError):
            load_settings(env={}, start=self.dir)

    def test_malformed_json_names_the_line_and_the_likely_cause(self) -> None:
        self.path.write_text('{\n  "api_key": "x"\n  "features": []\n}', encoding="utf-8")
        with self.assertRaises(SettingsError) as caught:
            load_settings(self.path, env={})
        message = str(caught.exception)
        self.assertIn("not valid JSON", message)
        self.assertIn("line 3", message)
        self.assertIn("missing or extra comma", message)

    def test_a_misspelled_setting_is_caught_and_corrected(self) -> None:
        self.write({"api": {"schema_verison": "2022-03-23T19:00:00.000Z"}})
        with self.assertRaises(SettingsError) as caught:
            load_settings(self.path, env={})
        message = str(caught.exception)
        self.assertIn("'schema_verison' is not a setting in the 'api' group", message)
        self.assertIn("Did you mean 'schema_version'?", message)

    def test_a_misspelled_section_is_caught(self) -> None:
        self.write({"ratelimit": {"burst": 300}})
        with self.assertRaises(SettingsError) as caught:
            load_settings(self.path, env={})
        self.assertIn("Did you mean 'rate_limit'?", str(caught.exception))

    def test_a_wrong_type_says_what_it_should_be(self) -> None:
        self.write({"retry": {"max_attempts": "five"}})
        with self.assertRaises(SettingsError) as caught:
            load_settings(self.path, env={})
        message = str(caught.exception)
        self.assertIn("'retry.max_attempts' must be a whole number, but it is \"five\"", message)
        self.assertIn("before it is recorded as a gap", message, "the remedy explains the setting")

    def test_a_bad_logging_level_lists_the_valid_ones(self) -> None:
        self.write({"logging": {"level": "chatty"}})
        with self.assertRaises(SettingsError) as caught:
            load_settings(self.path, env={})
        self.assertIn("DEBUG, INFO, WARNING, ERROR", str(caught.exception))

    def test_an_old_schema_version_is_still_refused_from_the_config_file(self) -> None:
        self.write({"api": {"schema_version": "2019-12-19T00:00:00.000Z"}})
        with self.assertRaises(Exception) as caught:
            load_settings(self.path, env={})
        self.assertIn("currency ingredients", str(caught.exception))


class SecretTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "config.local.json"

    def write(self, payload: dict) -> Path:
        # These are about the file and the key; every folder they do not name stays
        # inside this test's own, because the defaults are the owner's own folders.
        self.path.write_text(json.dumps(with_paths_inside(self.dir, payload)), encoding="utf-8")
        return self.path

    def test_the_key_comes_from_the_config_file(self) -> None:
        self.write({"api_key": "ABCD-1234-5678-WXYZ"})
        settings = load_settings(self.path, env={})
        self.assertEqual("ABCD-1234-5678-WXYZ", settings.api_key)
        self.assertEqual("the config file", settings.api_key_source)

    def test_the_key_can_come_from_an_environment_variable_instead(self) -> None:
        self.write({"features": ["account_sync"]})
        settings = load_settings(self.path, env={DEFAULT_KEY_ENV: "ENV-KEY-VALUE-9999"})
        self.assertEqual("ENV-KEY-VALUE-9999", settings.api_key)
        self.assertIn(DEFAULT_KEY_ENV, settings.api_key_source)

    def test_the_key_can_live_in_its_own_file(self) -> None:
        key_file = self.dir / "key.txt"
        key_file.write_text("FILE-KEY-VALUE-4321\n", encoding="utf-8")
        self.write({"api_key_file": str(key_file)})
        settings = load_settings(self.path, env={})
        self.assertEqual("FILE-KEY-VALUE-4321", settings.api_key)

    def test_a_missing_key_file_is_reported_clearly(self) -> None:
        self.write({"api_key_file": str(self.dir / "gone.txt")})
        with self.assertRaises(SettingsError) as caught:
            load_settings(self.path, env={})
        self.assertIn("does not exist", str(caught.exception))

    def test_the_example_placeholder_is_rejected_rather_than_sent_to_arenanet(self) -> None:
        self.write({"api_key": "PASTE-YOUR-API-KEY-HERE"})
        with self.assertRaises(SettingsError) as caught:
            load_settings(self.path, env={})
        self.assertIn("still the placeholder", str(caught.exception))

    def test_the_status_summary_never_contains_the_key(self) -> None:
        secret = "ABCD-1234-5678-WXYZ-SECRET"
        self.write({"api_key": secret})
        settings = load_settings(self.path, env={})
        rendered = json.dumps(settings.describe())
        self.assertNotIn(secret, rendered)
        self.assertIn("****CRET", rendered, "redacted to the last four characters")

    def test_redaction_handles_short_and_missing_values(self) -> None:
        self.assertEqual("(not set)", redact(None))
        self.assertEqual("(not set)", redact(""))
        self.assertEqual("****", redact("abc"))


class ExampleConfigTests(unittest.TestCase):
    def test_the_shipped_example_is_itself_a_valid_config(self) -> None:
        # If the example drifts out of sync with the validator, every new
        # operator's first run fails. Cheap to check, so check it.
        directory = Path(tempfile.mkdtemp())
        path = directory / "config.local.json"
        payload = example_config()
        payload.pop("api_key")  # the placeholder is deliberately rejected
        path.write_text(json.dumps(payload), encoding="utf-8")
        with outside_the_test_folder("the shipped example names the folders a new install "
                                     "will use; this only loads it, and writes nothing"):
            settings = load_settings(path, env={})
        self.assertEqual("2022-03-23T19:00:00.000Z", settings.client.schema_version)

    def test_the_repository_copy_matches_what_the_code_generates(self) -> None:
        shipped = Path(__file__).resolve().parents[1] / "config.example.json"
        self.assertTrue(shipped.is_file(), "config.example.json must be committed")
        self.assertEqual(example_config(), json.loads(shipped.read_text(encoding="utf-8")))

    def test_the_example_never_contains_a_real_looking_key(self) -> None:
        self.assertEqual("PASTE-YOUR-API-KEY-HERE", example_config()["api_key"])

    def test_every_option_is_documented_in_plain_english(self) -> None:
        for option in OPTIONS:
            with self.subTest(option=option.path):
                self.assertTrue(option.description.strip(), f"{option.path} has no description")
                self.assertGreater(len(option.description), 30,
                                   f"{option.path}'s description is too terse to help anyone")
        self.assertEqual(len(OPTIONS), len(options_table()))

    def test_the_readme_documents_every_setting_in_plain_english(self) -> None:
        # The spec asks for "a summary of every config option in ordinary
        # language, with its default and what changing it does". If a setting is
        # added without documenting it, this fails.
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        table = readme.split("<!-- settings-table:start -->")[1].split("<!-- settings-table:end -->")[0]
        for option in OPTIONS:
            with self.subTest(option=option.path):
                self.assertIn(f"`{option.name}`", table, f"{option.path} is undocumented")
                self.assertIn(" ".join(option.description.split()), table,
                              f"{option.path}'s description is out of date - "
                              f"run: python3 tools/render_docs.py")

class TheCodeIsTheTruthTests(unittest.TestCase):
    """Settled by the owner on 2026-09-12, when the refresh became automatic.

    A config file that omits the source lists and the per-source clocks means
    "everything, on the clocks the code carries".  Adding a source to the code
    must never mean editing a config file to switch it on - under automation
    that is a source that silently never loads.
    """

    def a_config(self, reference: dict | None = None) -> Path:
        folder = temp_root() / "config"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "config.local.json"
        body = {"api_key": "0123-4567-89AB-CDEF", "reference": reference or {}}
        path.write_text(json.dumps(with_paths_inside(folder.parent, body)), encoding="utf-8")
        return path

    def test_a_config_without_the_source_lists_loads_every_source(self) -> None:
        from compass.sources import all_sources, source_names
        from compass.sources.arenanet import ENDPOINTS

        settings = load_settings(self.a_config())
        self.assertEqual(list(ARENANET_REFERENCE_SOURCES), list(settings.reference.arenanet_sources))
        self.assertEqual(list(WEB_REFERENCE_SOURCES), list(settings.reference.web_sources))
        loaded = {s.name for s in all_sources(settings, lambda: None, None)}
        self.assertEqual(set(source_names()) | {e.name for e in ENDPOINTS}, loaded,
                         "every source the code knows about, with nothing named in the config")

    def test_the_clocks_come_from_the_source_classes_not_the_settings(self) -> None:
        # These two used to carry a per-source map as their default, and a map
        # with an entry in it beats the source class - so a clock decided in the
        # code was quietly overridden by a default written months earlier.
        settings = load_settings(self.a_config())
        self.assertEqual({}, dict(settings.reference.cadence_days))
        self.assertEqual({}, dict(settings.reference.auto_adopt))

        from compass.pipeline import ReferenceStore
        from compass.sources import all_sources
        store = ReferenceStore(settings, all_sources(settings, lambda: None, None))
        self.assertEqual(1, store.cadence_days("mysticcrafting"), "looked at daily, copied when it changed")
        self.assertEqual(7, store.cadence_days("wiki-requirements"))
        self.assertTrue(store.auto_adopt("blacklion-odds"), "no source waits for a person any more")
        self.assertTrue(store.auto_adopt("mysticcrafting"))

    def test_a_config_that_lists_them_is_still_a_deliberate_override(self) -> None:
        from compass.sources import all_sources

        settings = load_settings(self.a_config({
            "arenanet_sources": ["api-items"], "web_sources": ["estreya"],
            "cadence_days": {"estreya": 99}, "auto_adopt": {"estreya": False}}))
        loaded = {s.name for s in all_sources(settings, lambda: None, None)}
        # The local files are always loaded (block 44, section 2: his marker packs and the network built from them).
        self.assertEqual({"mysticcrafting", "blish-packs", "routes", "estreya", "api-items"}, loaded)
        from compass.pipeline import ReferenceStore
        store = ReferenceStore(settings, all_sources(settings, lambda: None, None))
        self.assertEqual(99, store.cadence_days("estreya"))
        self.assertFalse(store.auto_adopt("estreya"))

    def test_a_name_that_is_not_a_source_is_still_refused(self) -> None:
        with self.assertRaises(SettingsError) as caught:
            load_settings(self.a_config({"web_sources": ["estreya", "not-a-source"]}))
        self.assertIn("not-a-source", str(caught.exception))


class SettingsTableTests(unittest.TestCase):
    def test_the_readme_explains_how_to_start_stop_and_check_it(self) -> None:
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        for needed in ("python3 -m gw2api init", "python3 -m gw2api check",
                       "python3 -m gw2api run", "Ctrl+C", "Python 3.9 or newer"):
            self.assertIn(needed, readme, f"the README must cover: {needed}")

    def test_config_file_is_excluded_from_version_control(self) -> None:
        gitignore = (Path(__file__).resolve().parents[1] / ".gitignore").read_text()
        self.assertIn("config.local.json", gitignore)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
