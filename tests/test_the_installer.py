"""(Step 6, block 4, section 4) The two files the owner double-clicks.

``Install Compass.cmd`` and ``Remove Compass.cmd`` are what he runs on the
laptop: no PowerShell of his own, no administrator, and every line saying what
it is about to do before it does it.

Everything here runs the **dry run**, which prints every step and changes
nothing: no task is registered, no shortcut is made and nothing is copied by
this suite, ever.  The real run is his.
"""

from __future__ import annotations

import os
import re
import subprocess
import unittest
from pathlib import Path

from tests.compass_support import temp_root

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "Install Compass.cmd"
REMOVE = ROOT / "Remove Compass.cmd"


def a_world(root: Path) -> dict[str, str]:
    """A scratch N:, a scratch desktop and a scratch home, as the .cmd sees them."""
    share = root / "share" / "abc1234"
    (share / "compass").mkdir(parents=True)
    (share / "gw2api").mkdir(parents=True)
    (share / "config.viewer.json").write_text('{"api_key": null}\n', encoding="utf-8")
    (root / "desktop").mkdir(parents=True, exist_ok=True)
    (root / "startup").mkdir(parents=True, exist_ok=True)
    return {"COMPASS_APP": str(root / "app"), "COMPASS_HOME": str(root / "home"),
            "COMPASS_SHARE": str(root / "share"), "COMPASS_DESKTOP": str(root / "desktop"),
            # Never his own Startup folder, not even in a line that says
            # "would make" (block 10, section 10).
            "COMPASS_STARTUP": str(root / "startup")}


def run(script: Path, *args: str, where: dict[str, str]) -> str:
    """One dry run, with stdin closed so the "press any key" at the end returns."""
    env = {**os.environ, **where}
    said = subprocess.run(["cmd", "/c", str(script), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                          env=env, cwd=str(ROOT), timeout=180)
    return said.stdout


@unittest.skipUnless(os.name == "nt", "the installer is a Windows .cmd")
class TheInstallerSaysEveryStepTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.where = a_world(self.root)
        self.said = run(INSTALL, "--dry-run", where=self.where)

    def test_it_says_it_is_a_dry_run_and_that_it_changed_nothing(self) -> None:
        self.assertIn("This is a dry run: it will say every step and change nothing.", self.said)
        self.assertIn("Dry run finished: nothing on this PC was changed.", self.said)

    def test_the_seven_steps_are_all_there_in_order(self) -> None:
        wanted = [
            "1. Looking for Python 3.12 or newer on this PC.",
            "2. Looking for the N: drive, where Compass and its data live.",
            "3. Finding the newest version of Compass on N:.",
            "4. Copying it to ",
            "5. Writing your settings file, if you have not got one already.",
            '6. Putting "GW2 Compass" on your desktop.',
            '7. Putting "GW2 Compass" in your Startup folder, so it opens when you log on.',
        ]
        at = -1
        for step in wanted:
            found = self.said.find(step)
            self.assertNotEqual(-1, found, f"{step!r} is not in the printed plan:\n{self.said}")
            self.assertGreater(found, at, f"{step!r} is out of order")
            at = found

    def test_it_says_what_it_would_do_to_each_thing(self) -> None:
        self.assertIn("would copy", self.said)
        self.assertIn(self.where["COMPASS_APP"], self.said)
        self.assertIn("would write", self.said)
        self.assertIn(str(Path(self.where["COMPASS_HOME"]) / "config" / "config.local.json"), self.said)
        self.assertIn("would make", self.said)
        self.assertIn("GW2 Compass.lnk", self.said)
        self.assertIn(str(Path(self.where["COMPASS_STARTUP"]) / "GW2 Compass.lnk"), self.said)
        self.assertIn("-m compass window", self.said)

    def test_it_makes_a_startup_shortcut_and_registers_no_task_for_the_window(self) -> None:
        # Windows refuses schtasks from a double-clicked file without an
        # administrator, and the task it would have made ran pythonw with no
        # start-in folder, from where compass cannot be imported at all.
        self.assertNotIn('would register the logon task "GW2 Compass Window"', self.said)
        said = INSTALL.read_text(encoding="utf-8")
        window = said[said.index("rem ---------------------------------------------------------- 7."):
                      said.index("if defined WITH_HEALTH")]
        self.assertNotIn("schtasks", window)
        self.assertIn("Startup", window)
        self.assertIn("$s.WorkingDirectory=", window, "a shortcut with nowhere to start is no use")

    def test_the_startup_shortcut_starts_in_the_program_folder(self) -> None:
        line = [one for one in self.said.splitlines()
                if "would make" in one and "Startup" in one or
                ("would make" in one and self.where["COMPASS_STARTUP"] in one)]
        self.assertTrue(line, self.said)
        self.assertIn(self.where["COMPASS_APP"], line[0])

    def test_it_takes_the_newest_version_on_the_share(self) -> None:
        self.assertRegex(self.said, r"3\. Finding the newest version of Compass on N:\.\s*\n\s*ok - abc1234")

    def test_the_health_window_is_left_alone_unless_it_is_asked_for(self) -> None:
        self.assertIn("The health window's logon task is not registered", self.said)
        self.assertNotIn('would register the logon task "GW2 Compass Health"', self.said)
        with_health = run(INSTALL, "health", "--dry-run", where=self.where)
        self.assertIn('would register the logon task "GW2 Compass Health"', with_health)
        # The command is "health" (compass/cli.py), the word the installer says
        # now; the one it said since 5835fe5 answered "invalid choice" (block 24, 4).
        self.assertRegex(with_health, r"-m compass health\r?\n")
        self.assertNotIn("-m compass health-", with_health)

    def test_the_dry_run_makes_nothing_at_all(self) -> None:
        for gone in ("app", "home", "desktop/GW2 Compass.lnk"):
            with self.subTest(path=gone):
                self.assertFalse((self.root / gone).exists(), f"{gone} was made by a dry run")

    def test_with_no_version_on_the_share_it_says_so_and_stops(self) -> None:
        empty = temp_root()
        (empty / "share").mkdir(parents=True)
        (empty / "desktop").mkdir(parents=True)
        said = run(INSTALL, "--dry-run",
                   where={"COMPASS_APP": str(empty / "app"), "COMPASS_HOME": str(empty / "home"),
                          "COMPASS_SHARE": str(empty / "share"), "COMPASS_DESKTOP": str(empty / "desktop")})
        self.assertIn("STOPPED - there is no version of Compass in", said)

    def test_the_python_stop_names_the_one_installer_that_exists(self) -> None:
        # 3.12.11 and 3.12.12 have no Windows installer at all; 3.12.10 is the
        # last that has one, and is what both PCs run.
        said = INSTALL.read_text(encoding="utf-8")
        self.assertIn("https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe", said)
        self.assertIn('tick "Add python.exe to PATH"', said)

    def test_with_no_n_drive_it_says_the_one_line_that_maps_it(self) -> None:
        nowhere = temp_root()
        said = run(INSTALL, "--dry-run",
                   where={"COMPASS_APP": str(nowhere / "app"), "COMPASS_HOME": str(nowhere / "home"),
                          "COMPASS_SHARE": str(nowhere / "not there"),
                          "COMPASS_DESKTOP": str(nowhere / "desktop")})
        self.assertIn("STOPPED - the N: drive is not there.", said)
        self.assertIn("net use N: \\\\192.168.1.88\\NAZ /persistent:yes", said)


@unittest.skipUnless(os.name == "nt", "the remover is a Windows .cmd")
class TheRemoverSaysEveryStepTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.where = a_world(self.root)
        self.said = run(REMOVE, "--dry-run", where=self.where)

    def test_it_says_what_it_would_take_off(self) -> None:
        self.assertIn('would remove "', self.said)
        self.assertIn(str(Path(self.where["COMPASS_STARTUP"]) / "GW2 Compass.lnk"), self.said)
        self.assertIn('would remove the task "GW2 Compass Window"', self.said)
        self.assertIn('would remove the task "GW2 Compass Health"', self.said)

    def test_it_takes_off_both_the_shortcut_and_any_old_task(self) -> None:
        # The task was never registered on his PCs - Windows refused it - but a
        # PC where it was must not be left with it.
        at = self.said.index("GW2 Compass - remove")
        said = self.said[at:]
        self.assertLess(said.index("Startup folder"), said.index('the task "GW2 Compass Window"'),
                        "the shortcut first, then the task nobody may have")
        self.assertIn("GW2 Compass.lnk", self.said)
        self.assertIn(self.where["COMPASS_APP"], self.said)
        self.assertIn("Dry run finished: nothing on this PC was changed.", self.said)

    def test_it_says_out_loud_that_his_own_folder_is_not_touched(self) -> None:
        self.assertIn("nothing below touches them", self.said)
        self.assertIn(self.where["COMPASS_HOME"], self.said)

    def test_the_dry_run_removes_nothing(self) -> None:
        self.assertTrue((self.root / "share" / "abc1234" / "compass").is_dir())


class NeitherFileHidesAnythingTests(unittest.TestCase):
    """The owner's rule, and Defender's: no wscript, no hidden windows, nothing
    that runs behind his back."""

    def test_no_hidden_launcher_anywhere_in_either_file(self) -> None:
        for path in (INSTALL, REMOVE):
            said = path.read_text(encoding="utf-8").lower()
            with self.subTest(file=path.name):
                for banned in ("wscript.exe", "cscript", "createobject(\"wscript.shell\").run",
                               "-windowstyle hidden", "windowstyle=hidden", "/b start"):
                    self.assertNotIn(banned, said, f"{path.name} carries {banned!r}")

    def test_every_step_says_what_it_does_before_it_does_it(self) -> None:
        said = INSTALL.read_text(encoding="utf-8")
        steps = re.findall(r"^echo (\d)\. (.+)$", said, re.MULTILINE)
        self.assertGreaterEqual(len(steps), 7, "each numbered step says what it is about to do")
        self.assertEqual([str(n) for n in range(1, 8)], [n for n, _ in steps][:7])

    def test_the_installer_never_asks_for_an_administrator(self) -> None:
        for path in (INSTALL, REMOVE):
            said = path.read_text(encoding="utf-8").lower()
            with self.subTest(file=path.name):
                self.assertNotIn("runas", said)
                self.assertNotIn("/ru system", said)
                self.assertNotIn("requireadministrator", said)

    def test_the_remover_never_names_his_own_folder_as_something_to_remove(self) -> None:
        said = REMOVE.read_text(encoding="utf-8")
        for line in said.splitlines():
            if line.strip().startswith(("rmdir", "del ", "rd ")):
                with self.subTest(line=line.strip()):
                    self.assertNotIn("%MINE%", line)
                    self.assertNotIn("GW2Compass", line)


class AWindowThatCannotOpenSaysSoTests(unittest.TestCase):
    """The desktop shortcut and the Startup one both run pythonw, which has no
    console: a window that would not open printed its reason into nothing at
    all, and he double-clicked and got an empty screen (block 10, section 10)."""

    def a_window(self, error: str):  # type: ignore[no-untyped-def]
        import argparse
        from unittest import mock

        from compass import cli

        from tests.compass_support import make_settings, temp_root

        settings = make_settings(temp_root())
        with mock.patch.object(cli, "load_settings", return_value=settings), \
                mock.patch.object(cli, "configure_logging"), \
                mock.patch.object(cli, "run_window", return_value=error), \
                mock.patch.object(cli, "say_it_on_screen") as box:
            with self.assertLogs("gw2api.window", level="ERROR") as logged:
                code = cli.cmd_window(argparse.Namespace(config=None, item=None))
        return code, box, logged

    def test_it_shows_a_box_with_the_errors_own_words_and_logs_the_same_line(self) -> None:
        said = "the web engine (WebView2) is not installed on this PC"
        code, box, logged = self.a_window(said)
        self.assertEqual(1, code)
        box.assert_called_once()
        self.assertIn(said, box.call_args[0][0])
        self.assertIn("The Compass window could not open.", box.call_args[0][0])
        self.assertTrue(any(said in line for line in logged.output), logged.output)

    def test_with_a_console_nothing_is_drawn_on_the_screen(self) -> None:
        from unittest import mock

        from compass import cli

        with mock.patch.object(cli, "no_console", return_value=False):
            self.assertFalse(cli.say_it_on_screen("anything at all"))

    def test_a_stdout_that_is_not_there_is_no_console(self) -> None:
        from unittest import mock

        from compass import cli

        with mock.patch.object(cli.sys, "stdout", None):
            self.assertTrue(cli.no_console())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
