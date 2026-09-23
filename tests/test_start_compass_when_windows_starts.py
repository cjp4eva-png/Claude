"""Start Compass when Windows starts (block 16, section 7; his words of 23 Sep:
"give me the option to have it run at windows start").

A switch in the window's settings, off by default, per PC.  On registers a logon
task for his user on that PC - "GW2 Compass Window", pythonw -m compass window
with that PC's settings, in the folder the program lives in; off deletes it.  A
window the task opened starts minimised and writes no "since you last looked"
mark until his first click or key.  Task Scheduler here is a fake that records
what it was asked: no test registers a real task on this PC.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass import logon
from compass.publish import ONLY_UNDER_ENV
from tests.compass_support import make_settings, temp_root

ROOT = Path(__file__).resolve().parents[1]


class FakeSchtasks:
    """Records every call; answers a query with the definition it was last given."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.held = ""

    def __call__(self, argv, **kw):  # noqa: ANN001, ANN003
        self.calls.append(list(argv))
        verb = argv[1]
        if verb == "/create":
            self.held = Path(argv[argv.index("/xml") + 1]).read_text(encoding="utf-16")
            return SimpleNamespace(returncode=0, stdout="SUCCESS: The scheduled task was created.", stderr="")
        if verb == "/delete":
            self.held = ""
            return SimpleNamespace(returncode=0, stdout="SUCCESS: deleted.", stderr="")
        if verb == "/query":
            if not self.held:
                return SimpleNamespace(returncode=1, stdout="",
                                       stderr="ERROR: The system cannot find the file specified.")
            return SimpleNamespace(returncode=0, stdout=self.held, stderr="")
        raise AssertionError(argv)

    def verbs(self) -> list[str]:
        return [call[1] for call in self.calls]


def a_python(folder: Path) -> Path:
    """A python.exe with a pythonw.exe beside it, as the install finds them."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "python.exe").write_bytes(b"")
    (folder / "pythonw.exe").write_bytes(b"")
    return folder / "python.exe"


class TheCommandTests(unittest.TestCase):
    def test_pythonw_the_settings_path_and_the_program_folder(self) -> None:
        root = temp_root()
        python = a_python(root / "Python312")
        config = root / "GW2Compass" / "config" / "config.local.json"
        found = logon.command_for(SimpleNamespace(config_path=str(config)), executable=str(python),
                                  program_folder="C:/Projects/Compass")
        folder = str(Path("C:/Projects/Compass"))
        self.assertEqual(str(root / "Python312" / "pythonw.exe"), found.program)
        self.assertEqual(f"-m compass --config {config.resolve()} window --at-logon", found.arguments)
        self.assertEqual(folder, found.start_in)
        self.assertEqual(f'cd /d "{folder}" && "{root / "Python312" / "pythonw.exe"}" '
                         f"-m compass --config {config.resolve()} window --at-logon", found.words())

    def test_a_settings_path_with_spaces_is_quoted(self) -> None:
        found = logon.command_for(SimpleNamespace(config_path="C:/Users/Some One/GW2Compass/config.local.json"),
                                  executable=str(a_python(temp_root() / "Py")), program_folder="C:/Projects/Compass")
        self.assertIn('--config "', found.arguments)
        self.assertTrue(found.arguments.endswith('config.local.json" window --at-logon'))

    def test_the_window_command_takes_the_flag(self) -> None:
        from compass.cli import build_parser

        args = build_parser().parse_args(["window", "--at-logon"])
        self.assertTrue(args.at_logon)
        self.assertFalse(build_parser().parse_args(["window"]).at_logon, "a window he opens himself")


class TheDefinitionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.command = logon.Command(program="C:/Python312/pythonw.exe",
                                     arguments="-m compass --config C:/GW2Compass/config.local.json window --at-logon",
                                     start_in="C:/Projects/Compass")
        self.xml = logon.definition(self.command, "CHINO-DESKTOP\\Alvar")

    def test_his_logon_only_his_own_rights_and_the_start_in_folder(self) -> None:
        self.assertIn("<LogonTrigger>", self.xml)
        self.assertEqual(2, self.xml.count("<UserId>CHINO-DESKTOP\\Alvar</UserId>"), "the trigger and the principal")
        self.assertIn("<RunLevel>LeastPrivilege</RunLevel>", self.xml)
        self.assertIn("<WorkingDirectory>C:/Projects/Compass</WorkingDirectory>", self.xml)
        self.assertIn("<Command>C:/Python312/pythonw.exe</Command>", self.xml)

    def test_closed_stays_closed_until_the_next_logon(self) -> None:
        self.assertIn("<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>", self.xml, "never ended after 72 hours")
        self.assertIn("<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>", self.xml)
        for never in ("RestartOnFailure", "Repetition", "TimeTrigger", "CalendarTrigger", "BootTrigger"):
            self.assertNotIn(never, self.xml, never)

    def test_read_back_it_is_the_same_command(self) -> None:
        self.assertEqual(self.command, logon.command_in(self.xml))

    def test_no_hidden_launcher(self) -> None:
        source = (ROOT / "compass" / "logon.py").read_text(encoding="utf-8").lower()
        for never in ("wscript", "cscript", ".vbs"):
            self.assertNotIn(never, source.replace("no vbs, no wscript", ""), never)


class TheSwitchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = make_settings(temp_root())
        self.fake = FakeSchtasks()
        self.command = logon.Command(program="C:/Python312/pythonw.exe",
                                     arguments="-m compass --config C:/GW2Compass/config.local.json window --at-logon",
                                     start_in="C:/Projects/Compass")
        self.task = logon.LogonTask(self.settings, run=self.fake, user="CHINO-DESKTOP\\Alvar", command=self.command)

    def test_off_by_default(self) -> None:
        said = self.task.state()
        self.assertEqual({"switch": "Start Compass when Windows starts", "on": False, "command": ""}, said)
        self.assertEqual(["/query"], self.fake.verbs(), "asked, nothing changed")

    def test_on_creates_once_and_off_deletes_once(self) -> None:
        with mock.patch.object(logon, "_only_under", return_value=""):
            on = self.task.switch(True)
            self.assertEqual(1, self.fake.verbs().count("/create"))
            self.assertEqual(0, self.fake.verbs().count("/delete"))
            create = next(call for call in self.fake.calls if call[1] == "/create")
            self.assertEqual(["schtasks", "/create", "/tn", "GW2 Compass Window", "/xml",
                              str(self.task.definition_path()), "/f"], create)
            self.assertTrue(on["ok"])
            self.assertTrue(on["on"])
            self.assertEqual(self.command.words(), on["command"], "the command Windows holds, read back")
            off = self.task.switch(False)
        self.assertEqual(1, self.fake.verbs().count("/create"))
        self.assertEqual(1, self.fake.verbs().count("/delete"))
        self.assertEqual(["schtasks", "/delete", "/tn", "GW2 Compass Window", "/f"],
                         next(call for call in self.fake.calls if call[1] == "/delete"))
        self.assertFalse(off["on"])

    def test_the_definition_handed_to_windows_is_utf_16(self) -> None:
        with mock.patch.object(logon, "_only_under", return_value=""):
            self.task.switch(True)
        raw = self.task.definition_path().read_bytes()
        self.assertEqual(b"\xff\xfe", raw[:2], "UTF-16, as Task Scheduler writes its own")
        self.assertIn("<Arguments>-m compass --config C:/GW2Compass/config.local.json window --at-logon</Arguments>",
                      raw.decode("utf-16"))

    def test_windows_refusing_is_said_in_its_own_words(self) -> None:
        def refuses(argv, **kw):  # noqa: ANN001, ANN003
            if argv[1] == "/create":
                return SimpleNamespace(returncode=1, stdout="", stderr="ERROR: Access is denied.")
            return SimpleNamespace(returncode=1, stdout="", stderr="ERROR: The system cannot find the file specified.")

        task = logon.LogonTask(self.settings, run=refuses, user="CHINO-DESKTOP\\Alvar", command=self.command)
        with mock.patch.object(logon, "_only_under", return_value=""):
            said = task.switch(True)
        self.assertEqual("Windows said: ERROR: Access is denied.", said["problem"])
        self.assertFalse(said["on"])

    def test_a_scratch_run_never_registers_or_deletes(self) -> None:
        with mock.patch.dict(os.environ, {ONLY_UNDER_ENV: str(temp_root())}):
            said = self.task.switch(True)
            self.task.switch(False)
        self.assertEqual("a scratch run never registers or deletes a task on this PC", said["problem"])
        self.assertNotIn("/create", self.fake.verbs())
        self.assertNotIn("/delete", self.fake.verbs())


class AWindowTheTaskOpenedTests(unittest.TestCase):
    """Drives the window's state with the flag: no mark until his first click or key."""

    def a_window(self, *, at_logon: bool):  # noqa: ANN201
        from compass.server import AppState

        state = AppState.__new__(AppState)
        state.settings = make_settings(temp_root())
        state.log = type("L", (), {"debug": lambda *a, **k: None, "info": lambda *a, **k: None})()
        state.graph = None
        state.waiting_for_him = at_logon
        return state

    def looks(self, state) -> None:  # noqa: ANN001
        with mock.patch.object(type(state), "store_view", side_effect=RuntimeError("no store here")):
            state.quiet_line(looked=True)

    def test_the_logon_window_writes_no_mark_until_he_clicks_or_types(self) -> None:
        state = self.a_window(at_logon=True)
        self.looks(state)
        self.looks(state)
        self.assertFalse(state.last_looked_path().exists(), "minimised at logon, he has not looked")
        self.assertEqual({"ok": True, "was_waiting": True}, state.he_is_here())
        self.looks(state)
        self.assertTrue(state.last_looked_path().exists(), "from his first click or key, as today")

    def test_a_window_he_opens_himself_behaves_as_today(self) -> None:
        state = self.a_window(at_logon=False)
        self.looks(state)
        self.assertTrue(state.last_looked_path().exists())
        self.assertEqual({"ok": True, "was_waiting": False}, state.he_is_here())

    def test_the_task_window_is_minimised_and_the_page_says_his_first_click_or_key(self) -> None:
        window = (ROOT / "compass" / "window.py").read_text(encoding="utf-8")
        self.assertIn("state.waiting_for_him = bool(at_logon)", window)
        self.assertIn("minimised=bool(at_logon)", window)
        webview = (ROOT / "compass" / "webview.py").read_text(encoding="utf-8")
        self.assertIn("SW_SHOWMINNOACTIVE if self.minimised else SW_SHOW", webview)
        page = (ROOT / "compass" / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn('document.addEventListener("pointerdown", hereAtLast, true);', page)
        self.assertIn('document.addEventListener("keydown", hereAtLast, true);', page)


class TheSettingsScreenTests(unittest.TestCase):
    def test_the_switch_and_the_command(self) -> None:
        from compass.alerts import Alerts
        from compass.screens import settings as screen

        off = screen.build(Alerts(), logon=None)["logon"]
        self.assertEqual({"switch": "Start Compass when Windows starts", "on": False, "command": "",
                          "problem": ""}, off)
        on = screen.build(Alerts(),
                          logon={"on": True, "command": 'cd /d "C:/Projects/Compass" && "C:/Python312/pythonw.exe" '
                                                        "-m compass window --at-logon"})["logon"]
        self.assertTrue(on["on"])
        self.assertIn("--at-logon", on["command"])

    def test_the_page_draws_it(self) -> None:
        page = (ROOT / "compass" / "web" / "alerts.js").read_text(encoding="utf-8")
        self.assertIn('post("/api/logon", { on: onoff.checked })', page)
        html = (ROOT / "compass" / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<div class="panel"><div id="set-logon"></div></div>', html)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
