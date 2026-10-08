"""Block 23, section 3: the Compass Recorder (list item 123; his decision of 25 September
09:2x - "Compass" is the window with the tabs, "Compass Recorder" is ONE program on
DEDICATED-PC: the health window grown into the launcher).

It starts the three background jobs if they are not running and every 30 s after,
restarts one that dies, replaces one that is frozen, hides its window when it is closed,
brings the same window back when it is double-clicked again, stops the recording only
from its menu, and has one logon task.  No test here starts a real job, registers a real
task or binds a real port: the jobs are held locks, schtasks is a fake, and the window's
calls to Windows are recorded.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass import logon, recorder_program as rp
from compass.market import InstanceLock
from tests.compass_support import make_settings, temp_root
from tests.test_start_compass_when_windows_starts import FakeSchtasks

ROOT = Path(__file__).resolve().parent.parent
UTC = _dt.timezone.utc


class Jobs:
    """Stand-ins for the three processes: a job "runs" while this holds its lock."""

    def __init__(self, state: Path) -> None:
        self.state = state
        self.held: dict[str, InstanceLock] = {}
        self.started: list[str] = []
        self.ended: list[int] = []
        self.pids = {"recorder": 9001, "puller": 9002, "refresh": 9003}

    def start(self, job: rp.Job) -> int:
        lock = InstanceLock(job.lock_path(self.state)).acquire(note="run")
        job.pid_path(self.state).write_text(f"TEST pid={self.pids[job.key]} run\n", encoding="utf-8")
        self.held[job.key] = lock
        self.started.append(job.key)
        self.healthy(job)
        return self.pids[job.key]

    def healthy(self, job: rp.Job, *, minutes_ago: float = 0.0) -> None:
        at = _dt.datetime.now(tz=UTC) - _dt.timedelta(minutes=minutes_ago)
        job.health_path(self.state).write_text(json.dumps({job.stamp: at.isoformat()}), encoding="utf-8")

    def die(self, key: str) -> None:
        self.held.pop(key).release()

    def end(self, pid: int) -> bool:
        self.ended.append(pid)
        key = next(k for k, p in self.pids.items() if p == pid)
        if key in self.held:
            self.die(key)
        return True

    def alive(self, pid: int) -> bool:
        return any(self.pids[k] == pid for k in self.held)

    def release_all(self) -> None:
        for key in list(self.held):
            self.die(key)


class KeeperTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        self.jobs = Jobs(self.state)
        self.addCleanup(self.jobs.release_all)
        import logging

        self.log = logging.getLogger("test-the-compass-recorder")
        self.program = rp.RecorderProgram(self.settings, start=self.jobs.start, end=self.jobs.end,
                                          alive=self.jobs.alive, log=self.log)

    def health(self) -> dict:
        return json.loads((self.state / "recorder-program" / "health.json").read_text(encoding="utf-8"))

    def test_nothing_running_the_three_are_started_recorder_first(self) -> None:
        did = self.program.look()
        self.assertEqual(["recorder", "puller", "refresh"], self.jobs.started)
        self.assertEqual(["recorder not running; started", "puller not running; started",
                          "refresh job not running; started"], did)
        self.assertEqual(3, len(self.health()["events"]))
        self.assertEqual([], self.program.look(), "all three hold their locks: nothing to do")

    def test_a_job_that_died_is_started_again_with_one_line(self) -> None:
        self.program.look()
        self.jobs.die("puller")
        with self.assertLogs(self.log, level="INFO") as said:
            did = self.program.look()
        self.assertEqual(["puller not running; started"], did)
        self.assertEqual(["INFO:test-the-compass-recorder:puller not running; started (pid 9002)"], said.output)
        last = self.health()["events"][-1]
        self.assertEqual(("puller", "started", "puller not running; started", 9002),
                         (last["job"], last["did"], last["words"], last["pid"]))

    def test_a_frozen_job_is_ended_and_started_again(self) -> None:
        for job in rp.START_ORDER:                     # found running: no grace (block 24, 3)
            self.jobs.start(job)
        job = next(j for j in rp.JOBS if j.key == "recorder")
        self.jobs.healthy(job, minutes_ago=6)
        did = self.program.look()
        self.assertEqual([9001], self.jobs.ended)
        self.assertEqual(1, len(did))
        self.assertRegex(did[0], r"^recorder frozen, nothing heard since \d\d:\d\d; ended pid 9001 and started again$")

    def test_a_job_quiet_for_less_than_the_freeze_rule_is_left_alone(self) -> None:
        self.program.look()
        job = next(j for j in rp.JOBS if j.key == "refresh")
        self.jobs.healthy(job, minutes_ago=4)
        self.assertEqual([], self.program.look())
        self.assertEqual([], self.jobs.ended)

    def test_the_keeper_never_ends_itself(self) -> None:
        self.program.look()
        job = next(j for j in rp.JOBS if j.key == "puller")
        job.pid_path(self.state).write_text(f"TEST pid={os.getpid()} run\n", encoding="utf-8")
        self.jobs.healthy(job, minutes_ago=30)
        self.assertEqual([], self.program.look())
        self.assertEqual([], self.jobs.ended)

    def test_stop_recording_ends_the_three_in_order_and_starts_nothing_after(self) -> None:
        self.program.look()
        said = self.program.stop_recording()
        self.assertEqual([9003, 9002, 9001], self.jobs.ended, "the refresh job, the puller, the recorder")
        self.assertFalse(said["recording"])
        self.assertRegex(said["stopped"], r"^stopped by you at \d\d:\d\d$")
        self.jobs.started.clear()
        self.assertEqual([], self.program.look())
        self.assertEqual([], self.jobs.started, "the keeper starts nothing while he has stopped it")
        items = {i["key"]: i["enabled"] for i in said["menu"]["items"]}
        self.assertEqual({"start": True}, items, "the one item that applies (block 24, section 5)")

    def test_start_recording_starts_the_three_at_once(self) -> None:
        self.program.look()
        self.program.stop_recording()
        self.jobs.started.clear()
        said = self.program.start_recording()
        self.assertTrue(said["recording"])
        self.assertEqual(["recorder", "puller", "refresh"], self.jobs.started)
        self.assertIsNone(rp.stopped(self.settings))

    def test_the_keeper_looks_every_30_seconds(self) -> None:
        self.assertEqual(30.0, rp.KEEPER_SECONDS)


class Clock:
    """The keeper's clock, moved by hand."""

    def __init__(self) -> None:
        self.at = _dt.datetime(2026, 9, 25, 23, 0, tzinfo=UTC)

    def __call__(self) -> _dt.datetime:
        return self.at

    def forward(self, seconds: float) -> None:
        self.at += _dt.timedelta(seconds=seconds)


class TheGraceTests(unittest.TestCase):
    """A job the program has just started gets 5 minutes before it can be judged
    frozen; one it found already running gets none (block 24, section 3; items 131
    and 132, his "Yes")."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        self.jobs = Jobs(self.state)
        self.addCleanup(self.jobs.release_all)
        self.clock = Clock()
        self.quiet: set[str] = set()
        self.started_clock = self.clock.at
        self.program = rp.RecorderProgram(self.settings, start=self.start, end=self.jobs.end,
                                          alive=self.jobs.alive, now=self.clock)

    def start(self, job: rp.Job) -> int:
        pid = self.jobs.start(job)
        if job.key in self.quiet:                    # a slow first stamp: the old one stays
            self.stamp(job, minutes_ago=6, of=self.started_clock)
        else:
            self.stamp(job)
        return pid

    def stamp(self, job: rp.Job, *, minutes_ago: float = 0.0, of: _dt.datetime | None = None) -> None:
        at = (of or self.clock.at) - _dt.timedelta(minutes=minutes_ago)
        job.health_path(self.state).write_text(json.dumps({job.stamp: at.isoformat()}), encoding="utf-8")

    def the(self, key: str) -> rp.Job:
        return next(j for j in rp.JOBS if j.key == key)

    def test_a_job_started_here_that_writes_no_stamp_is_left_alone_for_5_minutes(self) -> None:
        """Started at 0 s over a stamp 6 minutes old (a long stop): the looks at 30 s to
        4 min 30 s end nothing; the look at 5 minutes ends it, in the frozen words."""
        self.quiet, self.started_clock = {"recorder"}, self.clock.at
        self.assertEqual(3, len(self.program.look()), "the three started at 0 s")
        looks = 0
        for _ in range(9):                             # 30 s ... 4 min 30 s
            self.clock.forward(rp.KEEPER_SECONDS)
            self.stamp(self.the("puller"))
            self.stamp(self.the("refresh"))
            self.assertEqual([], self.program.look())
            looks += 1
        self.assertEqual((9, []), (looks, self.jobs.ended))
        self.clock.forward(rp.KEEPER_SECONDS)          # 5 min
        self.stamp(self.the("puller"))
        self.stamp(self.the("refresh"))
        self.quiet = set()
        did = self.program.look()
        self.assertEqual([9001], self.jobs.ended)
        self.assertEqual([rp.FROZEN_ENDED.format(name="recorder", heard=rp._clock(self.started_clock.isoformat()),
                                                 pid=9001)], did)

    def test_a_job_started_here_with_no_health_file_at_all_counts_from_its_start(self) -> None:
        def no_file(job: rp.Job) -> int:
            pid = self.jobs.start(job)
            job.health_path(self.state).unlink()
            return pid

        self.program._start = no_file
        self.program.look()
        self.clock.forward(270)
        self.assertEqual([], self.program.look())
        self.clock.forward(30)
        self.program._start = self.start
        did = self.program.look()
        self.assertEqual([9001, 9002, 9003], self.jobs.ended)
        heard = rp._clock(self.started_clock.isoformat())
        self.assertTrue(all(f" frozen, nothing heard since {heard}; ended pid " in d for d in did), did)

    def test_a_job_found_running_with_a_stamp_6_minutes_old_is_ended_at_the_first_look(self) -> None:
        for job in rp.START_ORDER:
            self.jobs.start(job)
            self.stamp(job)
        self.stamp(self.the("recorder"), minutes_ago=6)
        did = self.program.look()
        self.assertEqual([9001], self.jobs.ended)
        heard = rp._clock((self.clock.at - _dt.timedelta(minutes=6)).isoformat())
        self.assertEqual([f"recorder frozen, nothing heard since {heard}; ended pid 9001 and started again"], did)

    def test_a_job_found_running_with_no_health_file_is_left_alone_as_before(self) -> None:
        for job in rp.START_ORDER:
            self.jobs.start(job)
            job.health_path(self.state).unlink()
        self.clock.forward(3600)
        self.assertEqual([], self.program.look())
        self.assertEqual([], self.jobs.ended)

    def test_start_recordings_starts_get_the_grace_too(self) -> None:
        self.program.look()
        self.program.stop_recording()
        self.clock.forward(360)                        # stopped for 6 minutes
        self.quiet, self.started_clock = {"recorder", "puller", "refresh"}, self.clock.at
        self.program.start_recording()
        for _ in range(9):
            self.clock.forward(rp.KEEPER_SECONDS)
            self.assertEqual([], self.program.look())
        self.assertEqual([9003, 9002, 9001], self.jobs.ended, "only the three Stop recording ended")

    def test_the_grace_is_5_minutes(self) -> None:
        self.assertEqual(300.0, rp.GRACE_SECONDS)


class ThePageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)

    def test_the_heading_the_footer_and_the_menu(self) -> None:
        from compass.health import picture
        from compass.processes import machine_name
        from compass.version import running_commit

        said = picture(self.settings, fresh=True, recorder=True)
        # Its own commit after the machine (block 52, section 3).
        self.assertEqual(f"Compass Recorder on {machine_name().upper()} · {running_commit()}", said["title"])
        # Both sentences, the Compass Recorder's first (block 24, section 5).
        self.assertEqual("Closing this window hides it; the recording goes on. Double-click Compass Recorder "
                         "to bring it back. Reads the health files every minute. A line turns red the moment a "
                         "program stops answering, with the time it stopped, and the taskbar button flashes.",
                         said["footer"])
        # The picture's "···" button, named "menu", and its one item.
        self.assertEqual(("···", "menu", "stop the recording"),
                         (said["menu"]["button"], said["menu"]["label"], said["menu"]["title"]))
        self.assertEqual([("stop", "Stop recording", True)],
                         [(i["key"], i["label"], i["enabled"]) for i in said["menu"]["items"]])
        self.assertEqual("side", said["layout"])
        plain = picture(self.settings, fresh=True)
        self.assertNotIn("menu", plain)
        self.assertNotIn("layout", plain, "a viewer's health window stays one column")
        self.assertEqual(f"Compass on {machine_name().upper()} · {running_commit()}", plain["title"])

    def test_stopped_rows_are_muted_never_red(self) -> None:
        from compass.health import picture

        program = rp.RecorderProgram(self.settings, start=lambda job: None, end=lambda pid: True)
        program.stop_recording()
        said = picture(self.settings, fresh=True, recorder=True)
        rows = {r["key"]: r for r in said["programs"]}
        for key in ("recorder", "puller", "refresh"):
            self.assertRegex(rows[key]["saying"], r"^stopped by you at \d\d:\d\d$", key)
            self.assertEqual(("stopped", "muted", True, False),
                             (rows[key]["chip"], rows[key]["tone"], rows[key]["muted"], rows[key]["problem"]))
        # The picture's view B: the recorder adds a second muted line; every row keeps its notes.
        self.assertEqual("nothing is recorded until you start it again", rows["recorder"]["also"])
        self.assertEqual("", rows["puller"]["also"])
        before = {r["key"]: r for r in picture(self.settings, fresh=True)["programs"]}
        for key in ("recorder", "puller", "refresh"):
            self.assertEqual(before[key]["notes"], rows[key]["notes"], key)

    def test_the_header_line_and_the_drf_card_say_the_recording_is_stopped(self) -> None:
        from compass.health import picture

        program = rp.RecorderProgram(self.settings, start=lambda job: None, end=lambda pid: True)
        program.stop_recording()
        said = picture(self.settings, fresh=True, recorder=True)
        clock = rp.stopped_clock(self.settings)
        self.assertRegex(clock, r"^\d\d:\d\d$")
        self.assertEqual((f"recording stopped by you at {clock}", "muted"), (said["header"], said["header_tone"]))
        drf = next(r for r in said["drops"] if r["key"] == "drf")
        self.assertEqual(("stopped", "muted", True), (drf["chip"], drf["tone"], drf["muted"]))
        self.assertEqual(f"stopped with the recorder at {clock} · nothing is heard until you start it again",
                         drf["saying"])
        self.assertEqual(("···", "menu", "start the recording again", [("start", "Start recording", True)]),
                         (said["menu"]["button"], said["menu"]["label"], said["menu"]["title"],
                          [(i["key"], i["label"], i["enabled"]) for i in said["menu"]["items"]]))
        program.start_recording()
        again = picture(self.settings, fresh=True, recorder=True)
        self.assertNotIn("header_tone", again)
        self.assertNotEqual("stopped", next(r for r in again["drops"] if r["key"] == "drf")["chip"])

    def test_the_page_draws_the_menu_and_the_muted_line_from_the_server(self) -> None:
        page = (ROOT / "compass" / "web" / "health.js").read_text(encoding="utf-8")
        self.assertIn("$(\"h-title\").textContent = d.title;", page)
        self.assertIn("menuFor(d.menu || null);", page)
        self.assertIn('fetch("/api/recorder/" + item.key, { method: "POST", body: "{}" })', page)
        self.assertIn('(r.muted ? " muted" : "")', page)
        css = (ROOT / "compass" / "web" / "app.css").read_text(encoding="utf-8")
        menu_css = css[css.index(".hsaying.muted"):css.index("#health.side .hfoot")]
        self.assertNotRegex(menu_css, r"#[0-9a-fA-F]{3,6}", "no new colour: the tokens only")

    def test_the_three_sections_side_by_side_on_the_recorders_page_only(self) -> None:
        css = (ROOT / "compass" / "web" / "app.css").read_text(encoding="utf-8")
        self.assertIn("#health.side .hcols{display:grid;grid-template-columns:1.2fr 1fr 1fr;gap:16px", css)
        self.assertIn("#health.side .hcells{grid-template-columns:1fr}", css)
        page = (ROOT / "compass" / "web" / "health.js").read_text(encoding="utf-8")
        self.assertIn('$("health").className = d.layout === "side" ? "side" : "";', page)
        self.assertIn('button.setAttribute("aria-label", m.label || "");', page)

    def test_the_window_opens_as_big_as_the_page_needs(self) -> None:
        from compass import webview

        self.assertEqual((1280, 860), webview.FIRST_SIZE, "every other window as before")
        self.assertEqual("recorder-placement.json", rp.PLACEMENT)
        width, height = rp.WINDOW_SIZE
        self.assertGreaterEqual(width, 1400)
        self.assertGreaterEqual(height, 860)


class OneCopyTests(unittest.TestCase):
    def test_a_second_copy_asks_the_first_to_show_itself_and_goes(self) -> None:
        from compass.server import AppState, make_server

        settings = make_settings(temp_root())
        first = rp.RecorderProgram(settings, start=lambda job: None)
        first.claim()
        self.addCleanup(first.lock_.release)
        shown = []
        first.show_window = lambda: shown.append(True)
        state = AppState(settings)
        state.recorder_program = first
        server = make_server(settings, state, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with mock.patch.object(threading.Thread, "start"):
            first.opened_on(server.server_address[1])            # the keeper's thread is not started here
        second = rp.RecorderProgram(settings)
        with self.assertRaises(rp.AlreadyOpen):
            second.claim()
        started = time.monotonic()
        self.assertTrue(second.ask_the_first_to_show())
        self.assertLess(time.monotonic() - started, 5.0)
        self.assertEqual([True], shown)

    def test_the_recorder_routes_answer_only_the_recorders_page(self) -> None:
        import urllib.error
        import urllib.request

        from compass.server import AppState, make_server

        from tests.compass_support import page_headers

        settings = make_settings(temp_root())
        state = AppState(settings)
        server = make_server(settings, state, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        # From this window's own page (block 26, section 8), and still not found here.
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/api/recorder/stop",
                                         data=b"{}", method="POST",
                                         headers=page_headers(state, server.server_address[1]))
        with self.assertRaises(urllib.error.HTTPError) as said:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(404, said.exception.code)


class TheWindowTests(unittest.TestCase):
    def window(self, hide: bool):  # noqa: ANN201
        from compass import webview

        window = webview.WebViewWindow.__new__(webview.WebViewWindow)
        window.hide_on_close, window.controller, window.placement_file, window.hwnd = hide, None, None, 77
        return window

    def test_closing_hides_it_and_the_program_runs_on(self) -> None:
        from compass import webview

        user32 = mock.MagicMock()
        with mock.patch.object(webview, "_user32", return_value=user32):
            self.window(True)._wndproc(77, webview.WM_CLOSE, 0, 0)
        user32.ShowWindow.assert_called_once_with(77, webview.SW_HIDE)
        user32.DestroyWindow.assert_not_called()
        user32.PostQuitMessage.assert_not_called()

    def test_the_compass_window_still_closes(self) -> None:
        from compass import webview

        user32 = mock.MagicMock()
        with mock.patch.object(webview, "_user32", return_value=user32):
            self.window(False)._wndproc(77, webview.WM_CLOSE, 0, 0)
        user32.DestroyWindow.assert_called_once_with(77)

    def test_shown_again_and_brought_to_the_front(self) -> None:
        from compass import webview

        user32 = mock.MagicMock()
        user32.IsIconic.return_value = 0
        with mock.patch.object(webview, "_user32", return_value=user32):
            window = self.window(True)
            self.assertTrue(window.show())
            user32.PostMessageW.assert_called_once_with(77, webview.WM_SHOW_AGAIN, 0, 0)
            window._wndproc(77, webview.WM_SHOW_AGAIN, 0, 0)
        user32.ShowWindow.assert_called_once_with(77, webview.SW_SHOW)
        user32.SetForegroundWindow.assert_called_once_with(77)

    def test_the_title_bar_says_compass_recorder(self) -> None:
        source = (ROOT / "compass" / "cli.py").read_text(encoding="utf-8")
        body = source[source.index("def _the_compass_recorder"):source.index("def cmd_recorder_task")]
        self.assertIn('run_window(settings, path="/health", title=PROGRAM, load_data=False,', body)
        self.assertIn("hide_on_close=True", body)
        self.assertEqual("Compass Recorder", rp.PROGRAM)


class TheLaunchersTests(unittest.TestCase):
    def test_compass_recorder_pyw_opens_the_program(self) -> None:
        said = (ROOT / "Compass Recorder.pyw").read_text(encoding="utf-8")
        self.assertIn('code = main(["health", "--quiet"], from_launcher=True)', said)

    def test_the_old_health_window_pyw_starts_the_same_thing_in_two_lines(self) -> None:
        said = (ROOT / "Health Window.pyw").read_text(encoding="utf-8")
        code = [line for line in said.splitlines() if line.strip() and not line.startswith('"""')]
        self.assertEqual(2, len(code), code)
        self.assertIn('"Compass Recorder.pyw"', code[-1])

    def test_a_job_is_started_on_the_programs_settings_file(self) -> None:
        from compass import cli

        seen = {}

        def popen(command, **kw):  # noqa: ANN001, ANN003, ANN202
            seen.update(command=command, env=kw.get("env"), cwd=kw.get("cwd"))
            return SimpleNamespace(pid=4242)

        config = str(temp_root() / "scratch.json")
        with mock.patch("subprocess.Popen", popen):
            pid, _, problem = cli.start_job("gw2app", config=config)
        self.assertEqual((4242, ""), (pid, problem))
        self.assertTrue(seen["command"][-1].endswith("gw2app Puller (no window).pyw"))
        self.assertEqual(str(Path(config).resolve()), seen["env"]["GW2_CONFIG"])


class TheRealStartTests(unittest.TestCase):
    def test_the_keepers_own_start_hands_back_the_pid_alone(self) -> None:
        settings = make_settings(temp_root())
        program = rp.RecorderProgram(settings, config="scratch.json")
        job = rp.JOBS[0]
        with mock.patch("compass.cli.start_job", return_value=(4242, True, "")) as start:
            self.assertEqual(4242, program._start_detached(job))
        start.assert_called_once_with(job.launcher, config="scratch.json")
        with mock.patch("compass.cli.start_job", return_value=(None, False, "Cannot find it.")):
            said = program._start_one(job, "refresh job not running; started")
        self.assertEqual("refresh job not running; could not start it: RuntimeError: Cannot find it.", said)


class TheLogonTaskTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = make_settings(temp_root())
        self.fake = FakeSchtasks()
        command = logon.Command(program="C:\\Python312\\pythonw.exe",
                                arguments='"C:\\Projects\\Claude\\Compass Recorder.pyw"',
                                start_in="C:\\Projects\\Claude")
        self.task = logon.RecorderTask(self.settings, run=self.fake, user="DEDICATED-PC\\Alvar", command=command)

    def test_install_registers_one_task_and_removes_the_three_it_replaces(self) -> None:
        with mock.patch.object(logon, "_only_under", return_value=""):
            said = self.task.install()
        self.assertTrue(said["ok"], said)
        created = [c for c in self.fake.calls if c[1] == "/create"]
        self.assertEqual([["schtasks", "/create", "/tn", "GW2 Compass Recorder", "/xml",
                           str(self.task.definition_path()), "/f"]], created)
        deleted = [c[3] for c in self.fake.calls if c[1] == "/delete"]
        self.assertEqual(["GW2 Compass Market Recorder", "GW2 Compass gw2app Puller", "GW2 Compass Health Window"],
                         deleted)
        self.assertNotIn("GW2 Compass Window", [c[3] for c in self.fake.calls if len(c) > 3])
        xml = self.task.definition_path().read_text(encoding="utf-16")
        for piece in ("<LogonTrigger>", "<UserId>DEDICATED-PC\\Alvar</UserId>", "<LogonType>InteractiveToken</LogonType>",
                      # Started again every 5 minutes while he is logged on (block 24, section 3).
                      "<Repetition>", "<Interval>PT5M</Interval>", "<StopAtDurationEnd>false</StopAtDurationEnd>",
                      "<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>",
                      "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>",
                      "<Command>C:\\Python312\\pythonw.exe</Command>",
                      "<Arguments>\"C:\\Projects\\Claude\\Compass Recorder.pyw\"</Arguments>",
                      "<WorkingDirectory>C:\\Projects\\Claude</WorkingDirectory>"):
            self.assertIn(piece, xml)

    def test_the_repeat_sits_inside_the_logon_trigger_in_the_schemas_order(self) -> None:
        import re

        with mock.patch.object(logon, "_only_under", return_value=""):
            self.task.install()
        xml = self.task.definition_path().read_text(encoding="utf-16")
        trigger = re.search(r"<LogonTrigger>(.*?)</LogonTrigger>", xml, re.S).group(1)
        order = re.findall(r"<(Enabled|Repetition|UserId)>", trigger)
        self.assertEqual(["Enabled", "Repetition", "UserId"], order)
        self.assertEqual(1, xml.count("<Repetition>"), "one repeat, on the one trigger")

    def test_the_windows_own_task_holds_no_repeat(self) -> None:
        """The Compass window's task, "GW2 Compass Window", is what it was: no repeat."""
        command = logon.Command(program="C:\\Python312\\pythonw.exe",
                                arguments='"C:\\Projects\\Claude\\Compass Window.pyw"',
                                start_in="C:\\Projects\\Claude")
        xml = logon.definition(command, "DEDICATED-PC\\Alvar")
        self.assertNotIn("Repetition", xml)
        self.assertNotIn("Interval", xml)

    def test_the_old_three_are_kept_when_windows_refuses_the_new_one(self) -> None:
        def refuses(argv, **kw):  # noqa: ANN001, ANN003, ANN202
            self.fake.calls.append(list(argv))
            return SimpleNamespace(returncode=1, stdout="", stderr="ERROR: Access is denied.")

        task = logon.RecorderTask(self.settings, run=refuses, user="DEDICATED-PC\\Alvar", command=self.task.command)
        with mock.patch.object(logon, "_only_under", return_value=""):
            said = task.install()
        self.assertFalse(said["ok"])
        self.assertEqual(["/create"], [c[1] for c in self.fake.calls])

    def test_remove_removes_only_the_recorders_task(self) -> None:
        with mock.patch.object(logon, "_only_under", return_value=""):
            said = self.task.remove()
        self.assertEqual([["schtasks", "/delete", "/tn", "GW2 Compass Recorder", "/f"]], self.fake.calls)
        self.assertTrue(said["ok"])

    def test_a_scratch_run_never_touches_a_task(self) -> None:
        said = self.task.install()
        self.assertFalse(said["ok"])
        self.assertEqual([], self.fake.calls)
        self.assertEqual(logon.SCRATCH_REFUSES, said["lines"][0]["words"])


class TheRealPortsTests(unittest.TestCase):
    def test_a_scratch_recorder_never_binds_the_real_position_ports(self) -> None:
        from compass.maps import position

        self.assertTrue(os.environ.get("COMPASS_PATHS_ONLY_UNDER"))
        for port in (position.PORT, position.COMPASS_PORT):
            self.assertEqual(0, position.Listener(temp_root(), port=port).port)
        self.assertEqual(45678, position.Listener(temp_root(), port=45678).port)
        with mock.patch.dict(os.environ, {"COMPASS_PATHS_ONLY_UNDER": ""}):
            self.assertEqual(position.PORT, position.Listener(temp_root()).port, "his own recorder: as ever")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
