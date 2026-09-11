"""A log that stops is worse than a log that grows.

Every Compass process wrote to one compass.log.  At the five-megabyte cap the
rollover tried to rename a file that the market recorder, the gw2.app puller, a
wiki refresh and two servers all held open.  Windows refuses that; the logging
module let the error out, the message went to a stderr that a windowless process
does not have, and because the stream had already been closed every record after
it was lost.  Five hours, silently.
"""

from __future__ import annotations

import logging
import os
import unittest
from pathlib import Path
from unittest import mock

from gw2api.observability import SharedRotatingFileHandler, configure_logging
from gw2api.settings import LoggingSettings

from tests.compass_support import temp_root


class RollingWhileAnotherProcessHoldsItTests(unittest.TestCase):
    """The rename is refused; the records must keep landing."""

    def setUp(self) -> None:
        self.root = Path(temp_root())
        self.path = self.root / "compass.log"
        self.handler = SharedRotatingFileHandler(self.path, maxBytes=200, backupCount=2,
                                                 encoding="utf-8")
        self.handler.setFormatter(logging.Formatter("%(message)s"))
        self.log = logging.getLogger(f"rollover-test-{id(self)}")
        self.log.propagate = False
        self.log.setLevel(logging.INFO)
        self.log.addHandler(self.handler)

    def tearDown(self) -> None:
        self.handler.close()
        self.log.removeHandler(self.handler)

    def lines(self) -> list[str]:
        return [l for l in self.path.read_text(encoding="utf-8").splitlines() if l]

    def test_a_refused_rollover_does_not_stop_the_log(self) -> None:
        # Exactly what Windows does when another process holds the file: the
        # rename raises, and nothing above it catches anything.
        with mock.patch.object(os, "replace", side_effect=OSError(13, "in use")), \
             mock.patch.object(os, "rename", side_effect=OSError(13, "in use")):
            for i in range(40):
                self.log.info("while the rename is refused %02d", i)
        said = self.path.read_text(encoding="utf-8")
        self.assertIn("while the rename is refused 39", said,
                      "the last record must still be in the file")
        self.assertEqual(40, len([l for l in said.splitlines() if l]),
                         "every record lands; the file grows past its cap instead of stopping")

    def test_it_says_which_rollover_was_refused(self) -> None:
        with mock.patch.object(os, "replace", side_effect=OSError(13, "in use")), \
             mock.patch.object(os, "rename", side_effect=OSError(13, "in use")):
            for i in range(40):
                self.log.info("filling it up %02d", i)
        self.assertIn("in use", self.handler.rollover_refused)

    def test_it_does_not_try_the_rename_on_every_record(self) -> None:
        # A refused rename retried per record would be a syscall storm.  Once a
        # minute is enough: whoever holds the file will not let go sooner.
        attempts = 0

        def refuse(*args, **kw):
            nonlocal attempts
            attempts += 1
            raise OSError(13, "in use")

        with mock.patch.object(os, "replace", side_effect=refuse), \
             mock.patch.object(os, "rename", side_effect=refuse):
            for i in range(60):
                self.log.info("filling it up %02d", i)
        self.assertLessEqual(attempts, 3, f"{attempts} rename attempts for 60 records")

    def test_it_rolls_over_normally_when_nothing_is_holding_it(self) -> None:
        for i in range(40):
            self.log.info("an ordinary rollover %02d", i)
        self.assertTrue((self.root / "compass.log.1").is_file(), "the backup was written")
        self.assertIn("an ordinary rollover 39", self.path.read_text(encoding="utf-8"))
        self.assertEqual("", self.handler.rollover_refused)

    def test_a_second_open_handle_never_costs_a_record(self) -> None:
        # The real shape of it on Windows, without pretending: a second handle
        # on the same file while the first one rolls over.
        with self.path.open("a", encoding="utf-8") as held:
            held.write("another process is writing here\n")
            held.flush()
            for i in range(40):
                self.log.info("with a second handle open %02d", i)
        written = "".join(p.read_text(encoding="utf-8", errors="replace")
                          for p in sorted(self.root.glob("compass.log*")))
        for i in range(40):
            self.assertIn(f"with a second handle open {i:02d}", written)


class OneLogFilePerProcessTests(unittest.TestCase):
    """The rename can only be refused when two processes share the file."""

    def test_each_kind_of_process_gets_its_own_file(self) -> None:
        from compass.cli import log_file_for

        self.assertEqual("compass-recorder.log", log_file_for(role="recorder"))
        self.assertEqual("compass-gw2app.log", log_file_for(role="gw2app"))
        self.assertEqual("compass-serve-8731.log", log_file_for(role="serve-8731"))

    def test_the_name_comes_from_the_command_when_no_role_is_given(self) -> None:
        import argparse

        from compass.cli import log_file_for

        self.assertEqual("compass-refresh.log",
                         log_file_for(argparse.Namespace(command="refresh")))
        self.assertEqual("compass.log", log_file_for(argparse.Namespace(command="")))

    def test_the_handler_in_use_is_the_one_that_tolerates_a_refusal(self) -> None:
        root = Path(temp_root())
        logger = configure_logging(LoggingSettings(directory=str(root), console=False),
                                   filename="compass-test.log")
        handlers = [h for h in logger.handlers if isinstance(h, logging.FileHandler)]
        self.assertTrue(handlers, "a file handler is configured")
        self.assertTrue(all(isinstance(h, SharedRotatingFileHandler) for h in handlers))


if __name__ == "__main__":                      # pragma: no cover
    unittest.main()
