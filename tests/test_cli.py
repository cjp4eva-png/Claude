"""§12 documentation and operations: the commands an operator actually types,
and what they see when something is wrong."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from gw2api import GW2Client
from gw2api.cli import humanise, main
from gw2api.errors import AuthError, TransportError
from gw2api.testing import FakeTransport, Stub
from tests.compass_support import with_paths_inside
from tests.support import price_body


class CliTestCase(unittest.TestCase):
    """Runs each command in its own directory, with a fake API behind it."""

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.config = self.dir / "config.local.json"
        self.transport = FakeTransport()
        self.transport.respond("/v2/build", body={"id": 170_000}, times=200)
        self.transport.handle(
            "commerce/prices",
            lambda call: Stub(status=200, body=price_body(call.ids or [1])),
        )
        self.transport.respond("/v2/commerce/prices?v", body=[1, 2, 3, 4], times=5)

    def write_config(self, **overrides) -> None:
        payload = {
            "features": ["account_sync"],
            "sweep": {"watchlist": [1, 2, 3], "ids_per_request": 2},
            "storage": {
                "directory": str(self.dir / "data"),
                "gap_database": str(self.dir / "data" / "gaps.sqlite"),
                "state_directory": str(self.dir / "state"),
            },
            "logging": {"directory": str(self.dir / "logs"), "console": False},
        }
        payload.update(overrides)
        # And every path this config does not name - the mirror, the NAS, Black Box's
        # archive, the watchlist - inside this test's folder too, never his own.
        self.config.write_text(json.dumps(with_paths_inside(self.dir, payload)), encoding="utf-8")

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        """Run a command with the fake transport wired into the real client."""
        out, err = io.StringIO(), io.StringIO()
        real = GW2Client.from_settings

        def fake_from_settings(settings, **kwargs):
            kwargs["transport"] = self.transport
            return real(settings, **kwargs)

        with mock.patch.object(GW2Client, "from_settings", staticmethod(fake_from_settings)), \
                mock.patch.dict(os.environ, {}, clear=False), \
                redirect_stdout(out), redirect_stderr(err):
            code = main(["--config", str(self.config), *args])
        return code, out.getvalue(), err.getvalue()


class InitTests(CliTestCase):
    def test_init_creates_a_config_and_says_what_to_do_next(self) -> None:
        code, out, _ = self.run_cli("init")
        self.assertEqual(0, code)
        self.assertTrue(self.config.is_file())
        self.assertIn("Get an API key", out)
        self.assertIn("excluded from version control", out)

    def test_init_refuses_to_overwrite_an_existing_config(self) -> None:
        self.write_config()
        original = self.config.read_text()
        code, out, _ = self.run_cli("init")
        self.assertEqual(0, code)
        self.assertIn("already exists", out)
        self.assertEqual(original, self.config.read_text(), "settings must not be lost")

    def test_the_created_config_contains_only_a_placeholder_key(self) -> None:
        self.run_cli("init")
        self.assertEqual("PASTE-YOUR-API-KEY-HERE", json.loads(self.config.read_text())["api_key"])


class FailureMessageTests(CliTestCase):
    def test_a_missing_config_prints_advice_and_no_stack_trace(self) -> None:
        code, out, err = self.run_cli("check")
        self.assertEqual(1, code)
        self.assertIn("No configuration file was found", err)
        self.assertIn("What to do:", err)
        self.assertNotIn("Traceback", err, "a stack trace is a message to a programmer")

    def test_a_broken_config_names_the_mistake(self) -> None:
        self.config.write_text('{"sweep": {"intervl_minutes": 5}}', encoding="utf-8")
        code, _, err = self.run_cli("status")
        self.assertEqual(1, code)
        self.assertIn("is not a setting in the 'sweep' group", err)
        self.assertIn("Did you mean 'interval_minutes'?", err)
        self.assertNotIn("Traceback", err)

    def test_debug_shows_the_technical_detail_when_asked(self) -> None:
        code, _, err = self.run_cli("--debug", "check")
        self.assertEqual(1, code)
        self.assertIn("technical detail", err)

    def test_every_common_failure_has_a_human_explanation(self) -> None:
        cases = [
            (TransportError("connection reset"), "Could not reach"),
            (AuthError("403"), "refused the API key"),
        ]
        for error, expected in cases:
            with self.subTest(error=type(error).__name__):
                problem, remedy = humanise(error)
                self.assertIn(expected, problem)
                self.assertTrue(remedy, "every failure needs a next step")
                self.assertNotIn("Traceback", problem)


class CheckTests(CliTestCase):
    def test_check_reports_each_step_and_succeeds(self) -> None:
        self.write_config()
        code, out, _ = self.run_cli("check")
        self.assertEqual(0, code)
        self.assertIn("configuration file is valid", out)
        self.assertIn("reached the Guild Wars 2 API (game build 170000)", out)
        self.assertIn("no API key set", out)
        self.assertIn("Everything looks healthy", out)

    def test_check_never_prints_the_api_key(self) -> None:
        secret = "ABCD-1234-5678-SECRETVALUE"
        self.write_config(api_key=secret)
        self.transport.respond(
            "/v2/tokeninfo",
            body={"id": "x", "name": "hub", "permissions": ["account"]}, times=3,
        )
        code, out, _ = self.run_cli("check")
        self.assertEqual(0, code)
        self.assertNotIn(secret, out)
        self.assertIn("****ALUE", out)

    def test_check_names_the_missing_permission(self) -> None:
        self.write_config(api_key="ABCD-1234-5678-WXYZ", features=["trading_post_history"])
        self.transport.respond(
            "/v2/tokeninfo",
            body={"id": "x", "name": "hub", "permissions": ["account"]}, times=3,
        )
        code, out, _ = self.run_cli("check")
        self.assertEqual(1, code)
        self.assertIn("tradingpost", out)
        self.assertIn("missing permissions", out)


class SweepAndStatusTests(CliTestCase):
    def test_sweep_collects_and_reports_where_the_data_went(self) -> None:
        self.write_config()
        code, out, _ = self.run_cli("sweep")
        self.assertEqual(0, code)
        self.assertIn("commerce/prices: finished", out)
        self.assertIn("collected 3 of 3", out)
        self.assertIn("written to", out)

    def test_status_before_anything_has_run_says_so(self) -> None:
        self.write_config()
        code, out, _ = self.run_cli("status")
        self.assertEqual(0, code)
        self.assertIn("Nothing has run yet", out)

    def test_status_after_a_sweep_shows_what_happened(self) -> None:
        self.write_config()
        self.run_cli("sweep")
        code, out, _ = self.run_cli("status")
        self.assertEqual(0, code)
        self.assertIn("commerce/prices: finished", out)
        self.assertIn("collected", out)

    def test_run_stops_after_the_requested_number_of_sweeps(self) -> None:
        self.write_config()
        code, out, _ = self.run_cli("run", "--cycles", "1")
        self.assertEqual(0, code)
        self.assertIn("Press Ctrl+C to stop", out)
        self.assertIn("Finished after 1 sweep", out)

    def test_gaps_explains_that_a_gap_is_not_a_zero(self) -> None:
        self.write_config()
        self.transport.replace("commerce/prices", [Stub(status=206, body=price_body([1]))])
        self.run_cli("sweep")
        code, out, _ = self.run_cli("gaps")
        self.assertEqual(0, code)
        self.assertIn("unfilled gap", out)
        self.assertIn("it is not a zero", out)
        self.assertIn("206_partial", out)


class PruneTests(CliTestCase):
    def _make_old_file(self) -> Path:
        import time
        old = self.dir / "data" / "commerce-prices" / "2020-01-01" / "old.jsonl"
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text('{"id": 1}\n')
        ancient = time.time() - 400 * 24 * 3600
        os.utime(old, (ancient, ancient))
        return old

    def test_without_a_retention_setting_nothing_is_ever_too_old(self) -> None:
        self.write_config()
        code, out, _ = self.run_cli("prune")
        self.assertEqual(0, code)
        self.assertIn("No retention limit is set", out)

    def test_prune_lists_without_deleting_by_default(self) -> None:
        old = self._make_old_file()
        self.write_config(storage={
            "directory": str(self.dir / "data"),
            "gap_database": str(self.dir / "data" / "gaps.sqlite"),
            "state_directory": str(self.dir / "state"),
            "retention_days": 30,
        })
        code, out, _ = self.run_cli("prune")
        self.assertEqual(0, code)
        self.assertIn("Nothing was deleted", out)
        self.assertTrue(old.exists())

    def test_prune_refuses_to_delete_until_the_config_allows_it(self) -> None:
        old = self._make_old_file()
        self.write_config(storage={
            "directory": str(self.dir / "data"),
            "gap_database": str(self.dir / "data" / "gaps.sqlite"),
            "state_directory": str(self.dir / "state"),
            "retention_days": 30,
        })
        code, _, err = self.run_cli("prune", "--delete", "--yes")
        self.assertEqual(1, code)
        self.assertIn("storage.allow_delete", err)
        self.assertTrue(old.exists(), "no unattended destructive operations")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
