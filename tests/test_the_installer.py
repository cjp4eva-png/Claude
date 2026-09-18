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
    return {"COMPASS_APP": str(root / "app"), "COMPASS_HOME": str(root / "home"),
            "COMPASS_SHARE": str(root / "share"), "COMPASS_DESKTOP": str(root / "desktop")}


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
            "7. Asking Windows to open the window when you log on (this user only).",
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
        self.assertIn('would register the logon task "GW2 Compass Window"', self.said)
        self.assertIn("-m compass window", self.said)

    def test_it_takes_the_newest_version_on_the_share(self) -> None:
        self.assertRegex(self.said, r"3\. Finding the newest version of Compass on N:\.\s*\n\s*ok - abc1234")

    def test_the_health_window_is_left_alone_unless_it_is_asked_for(self) -> None:
        self.assertIn("The health window's logon task is not registered", self.said)
        self.assertNotIn('would register the logon task "GW2 Compass Health"', self.said)
        with_health = run(INSTALL, "health", "--dry-run", where=self.where)
        self.assertIn('would register the logon task "GW2 Compass Health"', with_health)
        self.assertIn("-m compass health-window", with_health)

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
        self.assertIn('would remove the task "GW2 Compass Window"', self.said)
        self.assertIn('would remove the task "GW2 Compass Health"', self.said)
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


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
