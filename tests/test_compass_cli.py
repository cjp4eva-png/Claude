"""The Compass command line: plain answers, no tracebacks, the right folders."""

from __future__ import annotations

import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from compass.cli import main
from compass.sources.estreya import EstreyaEventsSource
from compass.sources.mysticcrafting import MysticCraftingSource
from compass.sources.wardrobe import WardrobeAnalyserSource

from tests.compass_support import (outside_the_test_folder, temp_root, with_paths_inside,
                                   write_estreya, write_mystic_db, write_wardrobe)


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.nas = self.root / "nas"
        self.nas.mkdir()
        self.config = self.root / "config.local.json"
        self.config.write_text(json.dumps(with_paths_inside(self.root, {
            "features": [],
            "storage": {"directory": str(self.root / "archive"),
                        "gap_database": str(self.root / "archive" / "gaps.sqlite"),
                        "state_directory": str(self.root / "state")},
            "logging": {"directory": str(self.root / "logs"), "console": False},
            "reference": {"directory": str(self.root / "reference"),
                          "local_files_directory": str(self.nas),
                          # A test world holds a handful of rows on purpose; the
                          # contracts' floors come from the real account.
                          "check_contracts": False,
                          # The API datasets and most web sources need a network; the
                          # CLI tests cover the file-backed path and leave the rest to
                          # their own tests with fake transports.
                          "arenanet_sources": [],
                          "web_sources": ["estreya", "wardrobe"],
                          "urls": {"estreya": "", "wardrobe": ""}},
        })), encoding="utf-8")
        self.patches = [mock.patch.object(cls, "floors", {}) for cls in
                        (MysticCraftingSource, EstreyaEventsSource, WardrobeAnalyserSource)]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in self.patches:
            p.stop()

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--config", str(self.config), *argv])
        return code, out.getvalue(), err.getvalue()

    def populate_nas(self) -> None:
        write_mystic_db(self.nas / "mysticcrafting-data.db")
        write_wardrobe(self.nas / "wardrobe-unlock-analyser-content.json", list(range(8)))
        write_estreya(self.nas / "gw2-event-schedule-CURRENT-v3.3.0.json", ["a", "b", "c"])
        # His marker packs, where the install puts them (block 44, section 2): the two sources built from local files
        # beside Mystic Crafting - the packs, and the walked network made from them.
        from tests.test_the_packs_and_the_walked_network import a_pack

        a_pack(self.root / "reference" / "blish-packs" / "Made.taco")

    # -- init ------------------------------------------------------------------

    def test_init_writes_into_the_compass_config_folder(self) -> None:
        with mock.patch.dict(os.environ, {"USERPROFILE": str(self.root / "home")}):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(["init"])
        self.assertEqual(0, code, err.getvalue())
        created = self.root / "home" / "GW2Compass" / "config" / "config.local.json"
        self.assertTrue(created.is_file(), out.getvalue())
        self.assertIn("refresh", out.getvalue())
        self.assertEqual(None, json.loads(created.read_text())["api_key"],
                         "reference data needs no key, and the loader refuses the placeholder")
        # And the file it made is one the loader accepts as-is.
        with mock.patch.dict(os.environ, {"USERPROFILE": str(self.root / "home")}),                 outside_the_test_folder("the file init writes is a real install's: it names "
                                        "the NAS mirror and Black Box's archive.  This only "
                                        "loads it and prints the status"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = main(["--config", str(created), "status"])
        self.assertEqual(0, code, out.getvalue())

    def test_init_refuses_to_overwrite(self) -> None:
        code, out, _ = self.run_cli("init")
        self.assertEqual(0, code)
        self.assertIn("already exists", out)
        self.assertIn('"features": []', self.config.read_text())

    # -- status / refresh ---------------------------------------------------------

    def test_check_s_last_line_agrees_with_its_count(self) -> None:
        # Block 37, section 5 (the check of f5bae75, Finding 7): "1 need attention" and "2 needs attention".
        from compass.cli import check_summary

        self.assertTrue(check_summary(32, 52, 52, 0).endswith("32 contracts, 52 of 52 questions answered as written down."))
        self.assertTrue(check_summary(32, 51, 52, 1).endswith("answered as written down.  1 needs attention."))
        self.assertTrue(check_summary(32, 51, 52, 2).endswith("answered as written down.  2 need attention."))

    def test_status_before_any_refresh_says_never_loaded(self) -> None:
        code, out, _ = self.run_cli("status")
        self.assertEqual(0, code)
        # Mystic Crafting, his marker packs and the walked network (block 44), Estreya and the wardrobe.
        self.assertEqual(5, out.count("never loaded"))
        self.assertIn("need attention", out)

    def test_refresh_loads_everything_and_status_reports_it(self) -> None:
        self.populate_nas()
        code, out, err = self.run_cli("refresh")
        self.assertEqual(0, code, out + err)
        self.assertEqual(5, out.count("adopted"))
        self.assertIn("up to date", out)
        code, out, _ = self.run_cli("status")
        self.assertEqual(0, code)
        # Five sources, the summary line, and the log lines status now prints.
        self.assertEqual(5, out.count("[ ok ]") - 1 - out.count(".log:"))
        self.assertIn("All 5 reference sources are loaded and current", out)
        self.assertTrue((self.root / "reference" / "manifest.json").is_file())
        self.assertTrue((self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db").is_file())
        # One log file per kind of process, named for the command: sharing one
        # file is what stopped every log on the machine for five hours.
        self.assertTrue((self.root / "logs" / "compass-refresh.log").is_file())
        self.assertTrue((self.root / "logs" / "compass-status.log").is_file())

    def test_refresh_with_the_nas_unplugged_fails_plainly_and_keeps_the_copies(self) -> None:
        self.populate_nas()
        self.run_cli("refresh")
        for path in self.nas.iterdir():
            path.unlink()
        self.nas.rmdir()
        code, out, _ = self.run_cli("refresh", "--force")
        self.assertEqual(1, code)
        self.assertEqual(3, out.count("[fail]") - 1)          # three sources + the summary line
        self.assertIn("still in use", out)
        self.assertNotIn("Traceback", out)
        code, out, _ = self.run_cli("status")
        self.assertEqual(3, out.count("stale"))
        self.assertTrue((self.root / "reference" / "mysticcrafting" / "mysticcrafting-data.db").is_file())

    def test_refresh_accepts_a_single_source(self) -> None:
        self.populate_nas()
        code, out, _ = self.run_cli("refresh", "estreya")
        self.assertEqual(0, code)
        self.assertEqual(1, out.count("adopted"))
        self.assertNotIn("mysticcrafting", out)

    def test_an_unknown_source_is_a_plain_error(self) -> None:
        code, _, err = self.run_cli("refresh", "nonsense")
        self.assertEqual(1, code)
        self.assertIn("not a data source", err)
        self.assertNotIn("Traceback", err)

    # -- review / adopt --------------------------------------------------------------

    def test_review_adopt_flow_for_a_held_update(self) -> None:
        # Nothing is held for review by itself any more - under an automatic
        # refresh that would mean never adopted - so this asks for it, which is
        # what the review path is now for.
        self.populate_nas()
        self.run_cli("refresh")
        settings = json.loads(self.config.read_text(encoding="utf-8"))
        settings.setdefault("reference", {})["auto_adopt"] = {"mysticcrafting": False}
        self.config.write_text(json.dumps(settings), encoding="utf-8")
        write_mystic_db(self.nas / "mysticcrafting-data.db", vendors=8)   # changed upstream
        code, out, _ = self.run_cli("refresh", "mysticcrafting", "--force")
        self.assertEqual(0, code)
        self.assertIn("needs review", out)
        self.assertIn("review mysticcrafting", out)
        code, out, _ = self.run_cli("review", "mysticcrafting")
        self.assertEqual(0, code)
        self.assertIn("Vendor", out)
        self.assertIn("5 -> 8", out)
        self.assertIn("adopt mysticcrafting", out)
        code, out, _ = self.run_cli("adopt", "mysticcrafting")
        self.assertEqual(0, code, out)
        self.assertIn("adopted", out)
        code, out, _ = self.run_cli("review", "mysticcrafting")
        self.assertIn("nothing is waiting", out)

    def test_adopt_with_nothing_pending_is_not_a_crash(self) -> None:
        self.populate_nas()
        self.run_cli("refresh")
        code, out, _ = self.run_cli("adopt", "estreya")
        self.assertEqual(1, code)
        self.assertIn("nothing is waiting", out)

    # -- settings errors -------------------------------------------------------------

    def test_a_bad_setting_is_reported_with_a_remedy(self) -> None:
        self.config.write_text(
            json.dumps(with_paths_inside(self.root,
                                         {"reference": {"cadence_days": {"mysticcrafting": "monthly"}}})),
            encoding="utf-8")
        code, _, err = self.run_cli("status")
        self.assertEqual(1, code)
        self.assertIn("must be a number", err)
        self.assertIn("What to do", err)

    def test_an_unknown_source_in_settings_lists_the_real_ones(self) -> None:
        self.config.write_text(
            json.dumps(with_paths_inside(self.root, {"reference": {"auto_adopt": {"wiki": True}}})),
            encoding="utf-8")
        code, _, err = self.run_cli("status")
        self.assertEqual(1, code)
        self.assertIn("not a data source", err)
        self.assertIn("mysticcrafting", err)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
