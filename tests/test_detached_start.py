"""Starting the background processes so that nothing about the caller can reach them.

Why: on 2026-09-10 the recorder was started from inside another program's process
tree; when that program updated itself at 20:47 Windows reported a cross-process
hang against the recorder and closed it.  A start must leave no such tie.
"""

from __future__ import annotations

import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from compass import cli


class DetachedStartTests(unittest.TestCase):
    def launch(self, which: str, *, breakaway_allowed: bool = True):
        seen: list[dict] = []

        class FakeProcess:
            pid = 4242

        def popen(command, **kwargs):
            seen.append({"command": command, **kwargs})
            if not breakaway_allowed and kwargs["creationflags"] & cli.CREATE_BREAKAWAY_FROM_JOB:
                raise OSError("this job forbids breakaway")
            return FakeProcess()

        # The command says what it started; that belongs in its own window, not in
        # the middle of a test run's output.
        self.printed = io.StringIO()
        with mock.patch("subprocess.Popen", side_effect=popen), contextlib.redirect_stdout(self.printed):
            code = cli._start_detached(which)
        return code, seen

    def test_it_detaches_breaks_away_and_takes_no_handles(self) -> None:
        code, seen = self.launch("market")
        self.assertEqual(0, code)
        self.assertEqual(1, len(seen))
        flags = seen[0]["creationflags"]
        self.assertTrue(flags & cli.DETACHED_PROCESS, "no console, ever")
        self.assertTrue(flags & cli.CREATE_BREAKAWAY_FROM_JOB, "out of the caller's job object")
        self.assertTrue(flags & cli.CREATE_NEW_PROCESS_GROUP, "a Ctrl+C in the caller is not passed on")
        self.assertTrue(seen[0]["close_fds"])
        import subprocess
        for stream in ("stdin", "stdout", "stderr"):
            self.assertEqual(subprocess.DEVNULL, seen[0][stream], f"{stream} is not inherited")

    def test_it_still_starts_when_the_job_forbids_breaking_away(self) -> None:
        code, seen = self.launch("market", breakaway_allowed=False)
        self.assertEqual(0, code)
        self.assertEqual(2, len(seen), "tried with breakaway, then without")
        self.assertFalse(seen[1]["creationflags"] & cli.CREATE_BREAKAWAY_FROM_JOB)
        self.assertTrue(seen[1]["creationflags"] & cli.DETACHED_PROCESS)
        self.assertIn("could not leave", self.printed.getvalue(), "and the person who ran it is told")

    def test_it_says_what_it_started(self) -> None:
        self.launch("market")
        said = self.printed.getvalue()
        self.assertIn("4242", said, "the pid, so it can be found again")
        self.assertIn("no window", said)

    def test_it_starts_the_windowless_launcher_with_the_windowless_runtime(self) -> None:
        _, seen = self.launch("gw2app")
        runtime, launcher = seen[0]["command"]
        self.assertTrue(runtime.endswith("pythonw.exe"), "no console runtime")
        self.assertTrue(launcher.endswith(".pyw"))
        self.assertIn("gw2app", Path(launcher).name)

    def test_both_launchers_exist_beside_the_program(self) -> None:
        here = Path(cli.__file__).resolve().parent.parent
        for name in cli.LAUNCHERS.values():
            self.assertTrue((here / name).is_file(), f"{name} is missing")


if __name__ == "__main__":
    unittest.main()
