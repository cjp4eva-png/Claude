"""Block 31, section 1: the X always ends Compass (THE list item 173).

On CHINO-DESKTOP on 27 September the web engine got stuck; his X then held the window's
own thread inside the engine's Close (webview.py 336 at 7fa04ff), the program stayed
alive with no window and its server answering, and his next start showed only a white
window.  Now the X hides the window at once and starts a guard: if the window has not
closed 5 s later, the guard writes ONE line, ends this window's own engine, stops the
data (3 s at most) and ends the process.  And a window's start first waits for a window
still closing on the same engine folder, then ends an engine a closed window left.

Nothing here ends a real process: every process list, command line and ending is a
stand-in, and the guard's exit is recorded.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import webview
from tests.compass_support import temp_root

ROOT = Path(__file__).resolve().parent.parent
FOLDER = r"C:\Users\him\GW2Compass\state\window\engine-profile"
OTHER = r"C:\Users\him\AppData\Local\Packages\Search\LocalState\EBWebView"


def scratch(test: unittest.TestCase) -> Path:
    root = temp_root()
    test.addCleanup(shutil.rmtree, root, True)
    return root


def line(folder: str, kind: str = "") -> str:
    """An engine process's command line, as WebView2 writes it."""
    typed = f" --type={kind}" if kind else ""
    return (f'"C:\\Program Files (x86)\\Microsoft\\EdgeWebView\\Application\\153.0\\msedgewebview2.exe"{typed} '
            f'--embedded-browser-webview=1 --user-data-dir="{folder}\\EBWebView" --noerrdialogs')


class World:
    """A made process list: pid -> (parent, exe), command lines, and when each began."""

    def __init__(self) -> None:
        self.processes: dict[int, tuple[int, str]] = {}
        self.lines: dict[int, str] = {}
        self.began: dict[int, int] = {}

    def add(self, pid: int, parent: int, exe: str = "msedgewebview2.exe", said: str = "", began: int = 0) -> None:
        self.processes[pid] = (parent, exe)
        self.lines[pid] = said
        self.began[pid] = began or pid * 10

    def engine(self, browser: int, parent: int, folder: str = FOLDER, began: int = 0) -> None:
        """A browser process under ``parent`` and its four children."""
        self.add(browser, parent, said=line(folder), began=began or browser * 10)
        for n, kind in enumerate(("gpu-process", "renderer", "utility", "crashpad-handler"), start=1):
            self.add(browser + n, browser, said=line(folder, kind), began=(began or browser * 10) + n)

    def gone(self, pid: int) -> None:
        self.processes.pop(pid, None)
        self.began.pop(pid, None)

    def kwargs(self) -> dict:
        return {"processes": self.processes, "read": self.lines.get, "when": self.began.get}


class OwnEngineTests(unittest.TestCase):
    def test_only_the_engine_whose_parent_is_this_process_children_first(self) -> None:
        world = World()
        world.add(500, 1, exe="pythonw.exe", began=1)              # this window
        world.add(900, 1, exe="pythonw.exe", began=2)              # the Compass Recorder
        world.engine(510, 500)
        world.engine(910, 900)                                     # the same folder, another program's
        world.engine(610, 500, folder=OTHER)                       # another folder, even under this one
        found = [pid for pid, _ in webview.own_engine(FOLDER, me=500, **world.kwargs())]
        self.assertEqual({510, 511, 512, 513, 514}, set(found))
        self.assertEqual(510, found[-1], "the browser process is ended last, after its children")
        self.assertNotIn(910, found)
        self.assertNotIn(610, found)

    def test_a_process_is_found_by_its_folder_never_by_its_name_alone(self) -> None:
        world = World()
        world.add(500, 1, exe="pythonw.exe", began=1)
        world.add(510, 500, said="msedgewebview2.exe --no-user-data-dir-here")
        world.add(520, 500, exe="notepad.exe", said=line(FOLDER))
        self.assertEqual([], webview.own_engine(FOLDER, me=500, **world.kwargs()))

    def test_the_folder_is_matched_itself_or_the_ebwebview_inside_it(self) -> None:
        world = World()
        world.add(500, 1, exe="pythonw.exe", began=1)
        world.add(510, 500, said=f'msedgewebview2.exe --user-data-dir={FOLDER}')
        world.add(520, 500, said=line(FOLDER.upper()))
        self.assertEqual({510, 520}, {pid for pid, _ in webview.own_engine(FOLDER, me=500, **world.kwargs())})


class LeftBehindTests(unittest.TestCase):
    def test_an_engine_whose_parent_is_gone_is_left_behind(self) -> None:
        world = World()
        world.add(400, 1, exe="pythonw.exe", began=1)
        world.engine(410, 400)
        world.gone(400)                                            # the window was ended from outside
        found = [pid for pid, _ in webview.left_behind(FOLDER, **world.kwargs())]
        self.assertEqual({410, 411, 412, 413, 414}, set(found))
        self.assertEqual(410, found[-1])

    def test_the_compass_recorders_engine_is_never_left_behind(self) -> None:
        world = World()
        world.add(9128, 1, exe="pythonw.exe", began=5)
        world.engine(11952, 9128, began=100)
        self.assertEqual([], webview.left_behind(FOLDER, **world.kwargs()))

    def test_a_parent_pid_now_held_by_a_newer_process_is_no_parent(self) -> None:
        world = World()
        world.engine(410, 400, began=100)
        world.add(400, 1, exe="svchost.exe", began=500)            # Windows gave 400 to another process since
        self.assertIn(410, [pid for pid, _ in webview.left_behind(FOLDER, **world.kwargs())])

    def test_another_folders_engine_is_never_touched(self) -> None:
        world = World()
        world.engine(18332, 21928, folder=OTHER)                   # the Search engine, its parent gone or not
        self.assertEqual([], webview.left_behind(FOLDER, **world.kwargs()))


class GuardTests(unittest.TestCase):
    def guard(self, **kw):  # noqa: ANN003, ANN201
        said = {"lines": [], "ended": 0, "stopped": 0, "gone": 0, "exit": []}
        log = mock.MagicMock()
        log.warning.side_effect = lambda text, *a: said["lines"].append(text % a if a else text)

        def stop() -> None:
            said["stopped"] += 1

        guard = webview.CloseGuard(FOLDER, log=log, stop=kw.pop("stop", stop), seconds=kw.pop("seconds", 0.2),
                                   stop_seconds=kw.pop("stop_seconds", 0.3),
                                   end_engine=lambda: said.__setitem__("ended", said["ended"] + 1),
                                   gone=lambda: said.__setitem__("gone", said["gone"] + 1),
                                   exit=lambda code: said["exit"].append(code))
        return guard, said

    def test_a_normal_close_writes_no_line_and_ends_nothing(self) -> None:
        guard, said = self.guard(seconds=0.3)
        guard.start()
        time.sleep(0.05)
        guard.returned.set()                                       # run returned: the window closed
        time.sleep(0.5)
        self.assertEqual({"lines": [], "ended": 0, "stopped": 0, "gone": 0, "exit": []}, said)
        self.assertFalse(guard.fired.is_set())

    def test_a_stuck_close_ends_compass_with_one_line_and_its_own_exit_code(self) -> None:
        guard, said = self.guard(seconds=0.1)
        started = time.monotonic()
        guard.start()
        self.assertTrue(guard.done.wait(3))
        self.assertGreaterEqual(time.monotonic() - started, 0.07)          # Windows' clock ticks in 16 ms
        self.assertEqual(["the web engine did not close in 5 s: ending Compass"], said["lines"])
        self.assertEqual(1, said["ended"])
        self.assertEqual(1, said["stopped"])
        self.assertEqual(1, said["gone"])
        self.assertEqual([webview.EXIT_ENGINE_STUCK], said["exit"])
        self.assertNotEqual(0, webview.EXIT_ENGINE_STUCK)

    def test_stopping_the_data_gets_its_limit_and_no_more(self) -> None:
        hold = threading.Event()
        guard, said = self.guard(seconds=0.05, stop_seconds=0.2, stop=lambda: hold.wait(30))
        started = time.monotonic()
        guard.start()
        self.assertTrue(guard.done.wait(5))
        hold.set()
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual([webview.EXIT_ENGINE_STUCK], said["exit"])

    def test_a_second_x_starts_no_second_guard(self) -> None:
        guard, said = self.guard(seconds=0.1)
        guard.start()
        guard.start()
        self.assertTrue(guard.done.wait(3))
        time.sleep(0.3)
        self.assertEqual(1, len(said["lines"]))
        self.assertEqual(1, len(said["exit"]))

    def test_the_numbers_are_the_blocks(self) -> None:
        self.assertEqual(5.0, webview.CLOSE_GUARD_SECONDS)
        self.assertEqual(3.0, webview.GUARD_STOP_SECONDS)
        self.assertEqual(10.0, webview.CLOSING_WAIT_SECONDS)
        self.assertEqual("a web engine left by a closed Compass window was ended: pids 1, 2",
                         webview.LEFTOVER_LINE.format(pids="1, 2"))


class TheXTests(unittest.TestCase):
    def window(self, hide: bool, folder: Path):  # noqa: ANN201
        window = webview.WebViewWindow.__new__(webview.WebViewWindow)
        window.hide_on_close, window.controller, window.placement_file, window.hwnd = hide, None, None, 77
        window.user_data_dir = folder / "engine-profile"
        return window

    def test_the_x_starts_the_guard_first_then_hides_then_closes(self) -> None:
        folder = scratch(self)
        order: list[str] = []
        user32 = mock.MagicMock()
        user32.ShowWindow.side_effect = lambda h, how: order.append(f"show {how}")
        user32.DestroyWindow.side_effect = lambda h: order.append("destroy")
        guard = mock.MagicMock()
        guard.start.side_effect = lambda: order.append("guard")
        window = self.window(False, folder)
        window.close_guard = guard
        with mock.patch.object(webview, "_user32", return_value=user32):
            window._wndproc(77, webview.WM_CLOSE, 0, 0)
        self.assertEqual(["guard", f"show {webview.SW_HIDE}", "destroy"], order)
        said = json.loads(webview.closing_marker(window.user_data_dir, os.getpid()).read_text(encoding="utf-8"))
        self.assertEqual(os.getpid(), said["pid"])

    def test_the_compass_recorders_close_still_only_hides(self) -> None:
        folder = scratch(self)
        user32 = mock.MagicMock()
        window = self.window(True, folder)
        window.close_guard = mock.MagicMock()
        with mock.patch.object(webview, "_user32", return_value=user32):
            window._wndproc(77, webview.WM_CLOSE, 0, 0)
        user32.ShowWindow.assert_called_once_with(77, webview.SW_HIDE)
        user32.DestroyWindow.assert_not_called()
        window.close_guard.start.assert_not_called()
        self.assertFalse(webview.closing_marker(window.user_data_dir, os.getpid()).exists())

    def test_the_window_hands_the_guard_its_log_and_what_stops_the_data(self) -> None:
        body = (ROOT / "compass" / "window.py").read_text(encoding="utf-8")
        self.assertIn("log=state.log, stop_data=state.stop", body)
        source = (ROOT / "compass" / "webview.py").read_text(encoding="utf-8")
        run = source[source.index("    def run(self, url: str)"):source.index("    def _run(self)")]
        self.assertIn("clear_the_way(self.user_data_dir, log=self.log)", run)
        self.assertIn("if not self.hide_on_close:", run)
        self.assertLess(run.index("clear_the_way("), run.index("return self._run()"),
                        "the way is cleared before the engine starts")


class ClearTheWayTests(unittest.TestCase):
    def test_a_window_still_closing_is_waited_for_then_the_leftover_ended(self) -> None:
        closing = [[700], [700], [700], []]
        ended: list[int] = []
        log = mock.MagicMock()
        said = webview.clear_the_way(FOLDER, log=log, closing=lambda: closing.pop(0) if closing else [],
                                     left=lambda: [(711, 7111), (710, 7100)],
                                     end=lambda pid, when: ended.append(pid) or True, sleep=lambda s: None)
        self.assertEqual([711, 710], said)
        self.assertEqual([711, 710], ended)
        info = [c.args[0] for c in log.info.call_args_list]
        self.assertEqual(1, len(info))
        self.assertTrue(info[0].startswith("a Compass window still closing was waited for "), info)
        self.assertTrue(info[0].endswith(": pids 700"), info)
        warnings = [c.args[0] for c in log.warning.call_args_list]
        self.assertEqual(["a web engine left by a closed Compass window was ended: pids 711, 710"], warnings)

    def test_the_wait_has_its_limit(self) -> None:
        started = time.monotonic()
        webview.clear_the_way(FOLDER, wait=0.3, closing=lambda: [700], left=lambda: [],
                              end=lambda pid, when: True, sleep=time.sleep)
        self.assertLess(time.monotonic() - started, 2.0)

    def test_nothing_to_clear_says_nothing(self) -> None:
        log = mock.MagicMock()
        self.assertEqual([], webview.clear_the_way(FOLDER, log=log, closing=lambda: [], left=lambda: []))
        log.info.assert_not_called()
        log.warning.assert_not_called()

    def test_a_process_that_would_not_end_is_not_said_as_ended(self) -> None:
        log = mock.MagicMock()
        said = webview.clear_the_way(FOLDER, log=log, closing=lambda: [], left=lambda: [(711, 1), (710, 2)],
                                     end=lambda pid, when: pid == 710)
        self.assertEqual([710], said)
        self.assertEqual(["a web engine left by a closed Compass window was ended: pids 710"],
                         [c.args[0] for c in log.warning.call_args_list])

    def test_a_marker_of_a_live_closing_window_counts_and_a_dead_ones_goes(self) -> None:
        folder = scratch(self) / "window"
        profile = folder / "engine-profile"
        profile.mkdir(parents=True)
        live = webview.closing_marker(profile, 4242)
        live.write_text(json.dumps({"pid": 4242, "began": 99}), encoding="utf-8")
        dead = webview.closing_marker(profile, 4343)
        dead.write_text(json.dumps({"pid": 4343, "began": 55}), encoding="utf-8")
        reused = webview.closing_marker(profile, 4444)
        reused.write_text(json.dumps({"pid": 4444, "began": 10}), encoding="utf-8")
        when = {4242: 99, 4444: 20}.get                            # 4343 is gone; 4444 is another process now
        self.assertEqual([4242], webview.still_closing(profile, when=when))
        self.assertTrue(live.exists())
        self.assertFalse(dead.exists())
        self.assertFalse(reused.exists())


if __name__ == "__main__":
    unittest.main()
