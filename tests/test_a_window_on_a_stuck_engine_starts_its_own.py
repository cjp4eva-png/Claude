"""A window on a stuck shared engine starts an engine of its own (block 34, section 10a; the check of
687be43, Finding 3).

A window started beside a still-open Compass program joins that program's engine - they share the engine
folder - and when that engine is stuck the new window stays white: in the check, window B got no engine of
its own, drew no frame, and was white in 96 of 96 sampled points; block 31's rule ends only engines whose
program has gone.  Now a window that joins another program's engine waits for its page's first frame (the
page says it through /api/drawn), counting only the seconds it is on the screen, and after 5 starts an
engine of its own on a folder of its own - one line in the log, the other program's engine never ended.
"""

from __future__ import annotations

import inspect
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from compass import webview
from compass.webview import EngineProcess

from tests.compass_support import temp_root

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "compass" / "web"
ME = os.getpid()


def engine(pid: int, parent: int, browser: bool) -> EngineProcess:
    return EngineProcess(pid, parent, 100, browser)


class WhetherItJoinsAnother(unittest.TestCase):
    def ask(self, found: list[EngineProcess]) -> bool:
        with mock.patch.object(webview, "engine_processes", return_value=found):
            return webview.joins_another("F", me=ME)

    def test_another_programs_engine_is_joined(self) -> None:
        self.assertTrue(self.ask([engine(10, 4242, True), engine(11, 10, False)]))

    def test_its_own_engine_or_none_is_not(self) -> None:
        self.assertFalse(self.ask([engine(10, ME, True), engine(11, 10, False)]))
        self.assertFalse(self.ask([]))


class Window:
    """A window as far as the wait for its first frame needs one, with nothing on the screen."""

    @staticmethod
    def made(folder: Path, *, visible: bool = True, iconic: bool = False):  # noqa: ANN205
        window = webview.WebViewWindow.__new__(webview.WebViewWindow)
        window.hwnd, window.hide_on_close, window.placement_file = 77, False, None
        window.user_data_dir = window.engine_dir = folder / "engine-profile"
        window.controller, window.webview = 501, 502
        window.drawn = webview.threading.Event()
        window._attempt, window._waited, window._keep, window._set_aside_views = 0, 0, [], []
        window.log = mock.MagicMock()
        window.close_guard = mock.MagicMock()
        window.close_guard.user_data_dir = window.user_data_dir
        user32 = mock.MagicMock()
        user32.IsWindowVisible.return_value = visible
        user32.IsIconic.return_value = iconic
        return window, user32


class TheWaitForTheFirstFrame(unittest.TestCase):
    def tick(self, window, user32, times: int) -> list:  # noqa: ANN001
        started = []
        with mock.patch.object(webview, "_user32", return_value=user32), \
                mock.patch.object(webview.WebViewWindow, "_start_engine",
                                  side_effect=lambda folder: started.append(folder) or 0), \
                mock.patch.object(webview.WebViewWindow, "_set_aside",
                                  side_effect=lambda controller: window._set_aside_views.append(controller)):
            for _ in range(times):
                window._engine_tick()
        return started

    def test_five_seconds_on_the_screen_without_a_frame_start_its_own_engine_once(self) -> None:
        window, user32 = Window.made(temp_root())
        self.assertEqual([], self.tick(window, user32, 4))
        started = self.tick(window, user32, 3)
        own = webview.own_folder(window.user_data_dir)
        self.assertEqual([own], started, "one engine of its own, on its own folder")
        self.assertEqual(f"engine-profile-own-{ME}", own.name)
        self.assertEqual(1, window._attempt)
        self.assertEqual([501], window._set_aside_views, "the view on the shared engine set aside, never closed")
        self.assertIsNone(window.controller)
        self.assertEqual(own, window.close_guard.user_data_dir, "the X may end its own engine, never the other")
        window.log.warning.assert_called_once_with(webview.OWN_ENGINE_LINE.format(seconds=5, folder=own))
        note = json.loads((own / webview.OWN_NOTE).read_text(encoding="utf-8"))
        self.assertEqual(ME, note["pid"])
        user32.KillTimer.assert_called_with(77, webview.ENGINE_TIMER)

    def test_a_frame_drawn_stops_the_wait(self) -> None:
        window, user32 = Window.made(temp_root())
        self.tick(window, user32, 3)
        window.frame_drawn()
        self.assertEqual([], self.tick(window, user32, 10))
        window.log.warning.assert_not_called()
        user32.KillTimer.assert_called_with(77, webview.ENGINE_TIMER)

    def test_only_the_seconds_on_the_screen_count(self) -> None:
        for how in ({"visible": False}, {"iconic": True}):
            window, user32 = Window.made(temp_root(), **how)
            self.assertEqual([], self.tick(window, user32, 30), how)
            self.assertEqual(0, window._waited)

    def test_the_line_and_the_numbers(self) -> None:
        self.assertEqual(5, webview.FIRST_FRAME_SECONDS)
        self.assertEqual("the web engine another Compass program started drew no frame in 5 s: this window starts "
                         "an engine of its own (X)", webview.OWN_ENGINE_LINE.format(seconds=5, folder="X"))


class AnAnswerFromAnEngineGivenUpOn(unittest.TestCase):
    def test_is_set_aside_and_never_made_the_windows_view(self) -> None:
        window, _ = Window.made(temp_root())
        window._attempt, window.controller = 1, 900
        with mock.patch.object(webview, "_method", return_value=lambda *a: 0), \
                mock.patch.object(webview.WebViewWindow, "_set_aside") as aside:
            window._on_controller(webview.S_OK, 555, 0)
            self.assertEqual(webview.S_OK, window._on_environment(webview.S_OK, 556, 0))
        aside.assert_called_once_with(555)
        self.assertEqual(900, window.controller)


class TheFoldersOfEnginesOfTheirOwn(unittest.TestCase):
    def test_a_gone_windows_folder_goes_its_engine_first_and_nothing_else_is_touched(self) -> None:
        root = temp_root()
        shared = root / "engine-profile"
        shared.mkdir()
        gone, live, unnoted = (webview.own_folder(shared, pid) for pid in (111, 222, 333))
        for folder, said in ((gone, {"pid": 111, "began": 5}), (live, {"pid": 222, "began": 7}), (unnoted, None)):
            folder.mkdir()
            (folder / "EBWebView").mkdir()
            if said is not None:
                (folder / webview.OWN_NOTE).write_text(json.dumps(said), encoding="utf-8")
        other = root / "engine-profile-kept"
        other.mkdir()
        ended: list[int] = []
        removed = webview.clear_own_folders(shared, when=lambda pid: {222: 7}.get(pid),
                                            left=lambda folder: [(9001, 1)] if folder == gone else [],
                                            end=lambda pid, when: ended.append(pid) or True)
        self.assertEqual([gone], removed)
        self.assertEqual([9001], ended, "its engine, whose program is gone, ended before the folder goes")
        self.assertFalse(gone.exists())
        for kept in (live, unnoted, other, shared):
            self.assertTrue(kept.exists(), kept.name)

    def test_a_pid_now_another_programs_is_gone(self) -> None:
        root = temp_root()
        folder = webview.own_folder(root / "engine-profile", 444)
        folder.mkdir(parents=True)
        (folder / webview.OWN_NOTE).write_text(json.dumps({"pid": 444, "began": 5}), encoding="utf-8")
        self.assertEqual([folder], webview.clear_own_folders(root / "engine-profile", when=lambda pid: 6,
                                                             left=lambda f: [], end=lambda p, w: True))


class ThePagesSayTheirFrame(unittest.TestCase):
    def snippet(self, page: str) -> str:
        html = (WEB / page).read_text(encoding="utf-8")
        start = html.index("<script>\n/* The page's first frame")
        return html[start:html.index("</script>", start)]

    def test_every_window_page_says_it_the_same_way_in_its_head(self) -> None:
        pages = ("index.html", "map.html", "health.html")
        said = {page: self.snippet(page) for page in pages}
        self.assertEqual(1, len(set(said.values())), "one wording of it, in every page a window opens")
        for page in pages:
            html = (WEB / page).read_text(encoding="utf-8")
            self.assertLess(html.index("/api/drawn"), html.index("</head>"), page)
        self.assertIn('fetch("/api/drawn"', said["index.html"])
        self.assertIn("requestAnimationFrame(function () { requestAnimationFrame(", said["index.html"])

    def test_the_server_tells_the_window_and_a_viewer_always_answers_it(self) -> None:
        from compass.server import CompassHandler

        self.assertIn("/api/drawn", CompassHandler.VIEWER_ALWAYS)
        body = inspect.getsource(CompassHandler.do_GET)
        route = body[body.index('elif path == "/api/drawn"'):body.index('elif path == "/api/health"')]
        self.assertIn('getattr(state, "frame_drawn", None)', route)
        self.assertIn("state.frame_drawn = window.frame_drawn", (ROOT / "compass" / "window.py").read_text(encoding="utf-8"))

    def test_the_route_answers_with_no_window_and_tells_one_there_is(self) -> None:
        import threading
        import urllib.request

        from compass.server import AppState, make_server
        from tests.compass_support import make_settings

        settings = make_settings(temp_root())
        state = AppState(settings)
        server = make_server(settings, state, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}/api/drawn"
        with urllib.request.urlopen(url, timeout=30) as answer:
            self.assertEqual({"ok": True}, json.loads(answer.read().decode("utf-8")))
        told = webview.threading.Event()
        state.frame_drawn = told.set
        with urllib.request.urlopen(url, timeout=30):
            pass
        self.assertTrue(told.is_set())


class TheWindowWatchesOnlyWhenItJoinsAnother(unittest.TestCase):
    def test_the_start(self) -> None:
        run = inspect.getsource(webview.WebViewWindow.run)
        self.assertLess(run.index("clear_the_way("), run.index("clear_own_folders(self.user_data_dir)"))
        self.assertIn("self._joins_another = joins_another(self.user_data_dir)", run)
        body = inspect.getsource(webview.WebViewWindow._run)
        timer = body.index("user32.SetTimer(self.hwnd, ENGINE_TIMER, 1000, None)")
        self.assertIn("if self._joins_another:", body[timer - 200:timer])


if __name__ == "__main__":
    unittest.main()
