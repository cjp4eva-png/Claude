"""§12 logging: every request recorded, gaps and retries visible in normal
operation, bodies withheld by default, and the API key never written down."""

from __future__ import annotations

import contextlib
import io
import logging
import tempfile
import unittest
from pathlib import Path

from gw2api.observability import SecretFilter, configure_logging, request_line
from gw2api.settings import LoggingSettings
from gw2api.testing import Stub
from tests.support import make_client, price_body


class LogCapture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def lines(self, level: int | None = None) -> list[str]:
        return [r.getMessage() for r in self.records if level is None or r.levelno == level]


class RequestLoggingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.capture = LogCapture()
        logger = logging.getLogger("gw2api.test")
        logger.handlers = [self.capture]
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        self.client, self.transport, self.clock = make_client()
        self.client.log = logger

    def test_every_request_logs_endpoint_status_duration_and_ids(self) -> None:
        self.transport.queue("commerce/prices", [Stub(status=200, body=price_body([1, 2]))])
        self.client.get_ids("commerce/prices", [1, 2])

        line = next(l for l in self.capture.lines() if "commerce/prices" in l)
        self.assertIn("endpoint=commerce/prices", line)
        self.assertIn("status=200", line)
        self.assertIn("ids=2/2", line, "requested vs returned, the number that matters")
        self.assertIn("seconds=", line)

    def test_a_partial_response_is_logged_as_a_warning_with_the_shortfall(self) -> None:
        self.transport.queue("commerce/prices", [Stub(status=206, body=price_body([1]))])
        self.client.get_ids("commerce/prices", [1, 2, 3])

        warnings = self.capture.lines(logging.WARNING)
        self.assertTrue(any("ids=1/3" in l and "partial=yes" in l for l in warnings))

    def test_gaps_are_logged_at_a_level_that_stays_on(self) -> None:
        self.transport.queue("commerce/prices", [Stub(status=206, body=price_body([1]))])
        self.client.get_ids("commerce/prices", [1, 2])

        gap_lines = [l for l in self.capture.lines(logging.WARNING) if l.startswith("gap ")]
        self.assertEqual(1, len(gap_lines))
        self.assertIn("reason=206_partial", gap_lines[0])
        self.assertIn("endpoint=commerce/prices", gap_lines[0])

    def test_retries_are_logged_with_the_reason_and_the_wait(self) -> None:
        self.transport.queue(
            "commerce/prices",
            [Stub(status=500, body={"text": "boom"}), Stub(status=200, body=price_body([1]))],
        )
        self.client.get_ids("commerce/prices", [1])

        retry_lines = [l for l in self.capture.lines(logging.WARNING) if l.startswith("retrying")]
        self.assertEqual(1, len(retry_lines))
        self.assertIn("1 of 5", retry_lines[0])
        self.assertIn("server error 500", retry_lines[0])

    def test_response_bodies_are_not_logged_by_default(self) -> None:
        self.transport.queue("commerce/prices", [Stub(status=200, body=price_body([1]))])
        self.client.get_ids("commerce/prices", [1])
        self.assertEqual([], [l for l in self.capture.lines() if l.startswith("body ")])

    def test_response_bodies_can_be_turned_on_deliberately(self) -> None:
        self.client.log_response_bodies = True
        self.transport.queue("commerce/prices", [Stub(status=200, body=price_body([1]))])
        self.client.get_ids("commerce/prices", [1])
        bodies = [r for r in self.capture.records if r.getMessage().startswith("body ")]
        self.assertTrue(bodies)
        self.assertEqual(logging.DEBUG, bodies[0].levelno, "still only at debug level")


class LogFileTests(unittest.TestCase):
    def test_logs_go_to_a_rotating_file_as_well_as_the_console(self) -> None:
        directory = Path(tempfile.mkdtemp())
        # The console half is what this one is about.  The handler keeps whatever
        # stream it was built with, so the catch has to be in place before it is
        # built, or the line lands in the middle of a test run's output.
        said = io.StringIO()
        with contextlib.redirect_stderr(said), contextlib.redirect_stdout(said):
            logger = configure_logging(LoggingSettings(directory=str(directory), console=True))
        try:
            with contextlib.redirect_stderr(said), contextlib.redirect_stdout(said):
                logger.info("hello from the test")
                for handler in logger.handlers:
                    handler.flush()
            self.assertIn("hello from the test", said.getvalue(), "it really did reach the console")
            handlers = {type(h).__name__ for h in logger.handlers}
            self.assertIn("SharedRotatingFileHandler", handlers,
                          "an overnight failure must still be readable in the morning")
            self.assertIn("StreamHandler", handlers)
            self.assertIn("hello from the test", (directory / "gw2api.log").read_text())
        finally:
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
                handler.close()

    def test_the_api_key_is_redacted_even_if_something_tries_to_log_it(self) -> None:
        directory = Path(tempfile.mkdtemp())
        secret = "ABCD-1234-5678-EFGH-SECRETKEY"
        logger = configure_logging(
            LoggingSettings(directory=str(directory), console=False), secrets=[secret]
        )
        try:
            logger.error("request failed with Authorization: Bearer %s", secret)
            written = (directory / "gw2api.log").read_text()
            self.assertNotIn(secret, written)
            self.assertIn("****TKEY", written)
        finally:
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
                handler.close()

    def test_short_values_are_not_treated_as_secrets(self) -> None:
        # Redacting "true" everywhere would make the logs useless.
        secret_filter = SecretFilter(["ab"])
        record = logging.LogRecord("x", logging.INFO, "f", 1, "about", None, None)
        secret_filter.filter(record)
        self.assertEqual("about", record.getMessage())

    def test_importing_the_library_prints_nothing_on_its_own(self) -> None:
        # An unconfigured logger normally sends warnings to stderr. The
        # NullHandler added at import is what stops a library from doing that
        # to somebody else's program.
        import os
        import subprocess
        import sys

        root = str(Path(__file__).resolve().parents[1])
        result = subprocess.run(
            [sys.executable, "-c",
             "import gw2api, logging;"
             "logging.getLogger('gw2api').warning('should not appear');"
             "logging.getLogger('gw2api.client').error('nor this')"],
            capture_output=True, env={**os.environ, "PYTHONPATH": root}, timeout=60,
        )
        self.assertEqual(0, result.returncode, result.stderr.decode())
        self.assertEqual(b"", result.stdout)
        self.assertEqual(b"", result.stderr)


class RequestLineTests(unittest.TestCase):
    def test_empty_fields_are_left_out_rather_than_shown_as_none(self) -> None:
        line = request_line(endpoint="build", status=200, duration=0.5, attempt=1)
        self.assertNotIn("None", line)
        self.assertNotIn("ids=", line)

    def test_a_cache_hit_says_so_instead_of_showing_a_status(self) -> None:
        line = request_line(endpoint="items", status=200, duration=0.0, attempt=1, from_cache=True)
        self.assertIn("status=cache", line)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
