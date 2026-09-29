"""The page asks again for any file it did not get, and a tile never holds the window
(block 26, section 1; list item 146; the check of block 25, Finding 1).

After a long search the window's server refused 5 to 15 of the page's 18 files at once
(net::ERR_CONNECTION_REFUSED, 24 s after a reload): without money.js the Drops tab drew
its filter row and nothing under it, without app.js or app.css the page said "starting"
for good, and nothing asked again.  Now every stylesheet and script is asked for again
after 1, 2, 4 and 8 seconds, the scripts go on the page in their order, and the page
opens a screen only once all of them are in.

And the map's tiles: a tile that is not on this PC is fetched in the tile lane - a few
threads of its own - never in a thread of the window's server, which answers at once
"no tile yet"; the page asks for that tile again a few seconds later.
"""

from __future__ import annotations

import contextlib
import functools
import http.server
import json
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from compass.maps import tiles as tiles_module
from compass.maps.tiles import LANE_THREADS, NOT_YET, NO_TILE, Tile, TileCache
from tests.compass_support import make_settings, temp_root
from tests.page_files import WEB, page_files
from tests.test_the_map_engine_redraws import edge

#: The window's answers, made up inside the page: the Drops tab with one row.
FAKE = """
<script>
  var ROW = { time: "12:00:00", time_full: "", day: "2026-09-26", icon: "", name: "Glob of Ectoplasm",
              rarity: "Rare", currency: false, item_id: 19721, currency_id: 0, quantity: 1, worth: 2000,
              worth_text: "", basis: "buy order", kind: "drop", key: "k1", at: "2026-09-26T16:00:00+00:00",
              from: "a kill", who: "Remamis", magic_find: 327, magic_find_text: "327" };
  var DROPS = { title: "Drops", subline: "", live: false, every_seconds: 0,
    filters: [{ key: "all", label: "all", on: true }, { key: "drops", label: "drops", on: false },
              { key: "sales", label: "sales", on: false }, { key: "coins", label: "coins", on: false }],
    columns: [{ key: "time", label: "time" }], since: "2026-09-26", until: "2026-09-26",
    from_label: "from", to_label: "to", search: "", search_label: "search the feed: an item's name",
    at_least: 0, worth_label: "worth at least", searched: "", which: "all", range_words: "today",
    count: "1 shown today · 1 drop among them", fold_at: 300, more_word: "{count} more",
    folded_today: "{folded} folded today", folded_that_day: "{folded} folded that day",
    use_these_dates: "use these dates", today: "2026-09-26",
    days: [{ day: "2026-09-26", words: "today", rows: [ROW], shown: 1, recorded: 1, read: 1, drops: 1,
             heading: "today · 1 recorded · 1 drop", read_at: "" }],
    shown: 1, drops: 1, record_mark: "Compass's record", moved_says: "moved", vendor_mark: "vendor",
    empty: "", none: "", today_judged: 1 };
  window.fetch = function (url) {
    var path = String(url).split("?")[0];
    var body = {};
    if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "", load_seconds: 1 };
    else if (path === "/api/drops") body = DROPS;
    else if (path === "/api/stamps") body = { stamps: { drops: "s1" } };
    return Promise.resolve({ ok: true, status: 200, headers: { get: function () { return ""; } },
                             json: function () { return Promise.resolve(body); } });
  };
  window.__errors = [];
  window.addEventListener("error", function (e) {
    var t = e.target;
    window.__errors.push(t && t !== window && (t.src || t.href) ? "did not load " + (t.src || t.href)
                                                                 : String(e.message));
  }, true);
</script>
"""

#: Once the page has settled: the screen, and the Drops tab's own pieces.
LOOK = """
<script>
  setTimeout(function () {
    var bar = document.getElementById("drops-filters");
    document.getElementById("out").textContent = JSON.stringify({
      screen: window.compassScreens ? window.compassScreens.showing() : "",
      up: !!(window.compassPage && window.compassPage.up), asked_again: window.compassPage.asked,
      missing: window.compassPage.missing,
      filters: bar ? bar.querySelectorAll("button").length : 0,
      worth_boxes: document.querySelectorAll("#drops-controls .moneyboxes .coinbox").length,
      search: document.querySelectorAll("#drops-controls .searchbox").length,
      rows: document.querySelectorAll("#drops-rows .drow").length,
      styled: getComputedStyle(document.getElementById("loading")).textAlign,
      loading_hidden: !!document.getElementById("loading").hidden,
      stage: document.getElementById("stage").textContent,
      errors: window.__errors });
  }, 20000);
</script>
"""


def a_page(folder: Path) -> None:
    for name in page_files():
        shutil.copyfile(WEB / name, folder / name)
    html = (WEB / "index.html").read_text(encoding="utf-8")
    html = html.replace('src="/static/', 'src="/').replace('href="/static/', 'href="/')
    html = html.replace("<body>", "<body>" + FAKE, 1)
    html = html.replace("</body>", LOOK + '<div id="out">running</div></body>')
    (folder / "page.html").write_text(html, encoding="utf-8")


@contextlib.contextmanager
def served(folder: Path, refuse: dict[str, int]):  # type: ignore[no-untyped-def]
    """The folder over http; each file named in ``refuse`` has its first N asks dropped
    unanswered (the connection closed, as a refused one ends); every ask is counted."""
    asked: dict[str, int] = {}
    lock = threading.Lock()

    class Refusing(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):  # noqa: ANN001, ANN201
            return

        def do_GET(self):  # noqa: ANN201
            where = self.path.split("?")[0]
            name = where.lstrip("/")
            with lock:
                asked[name] = asked.get(name, 0) + 1
                drop = asked[name] <= refuse.get(name, 0)
            if drop:
                self.close_connection = True
                self.connection.close()
                return None
            if where == "/drops":
                self.path = "/page.html"
            return super().do_GET()

    class Threaded(socketserver.ThreadingMixIn, socketserver.TCPServer):
        daemon_threads = True
        allow_reuse_address = True

    with Threaded(("127.0.0.1", 0), functools.partial(Refusing, directory=str(folder))) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{httpd.server_address[1]}", asked
        finally:
            httpd.shutdown()
            thread.join(timeout=5)


def printed(browser: Path, url: str, profile: Path) -> Any:
    out = subprocess.run(
        [str(browser), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
         "--disable-extensions", "--virtual-time-budget=30000", f"--user-data-dir={profile}",
         "--dump-dom", url],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    if 'id="out"' not in out.stdout:            # pragma: no cover - a browser that printed nothing
        return None
    body = out.stdout.split('<div id="out">')[1].split("</div>")[0]
    if body == "running":                       # pragma: no cover
        return "running"
    return json.loads(body.replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class ThePageAsksAgainTests(unittest.TestCase):
    """The real index.html and modules; money.js (and app.css, and app.js) dropped the
    first time they are asked for, then served."""

    landed: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        browser = edge()
        if browser is None:                     # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        root = Path(tempfile.mkdtemp(prefix="asks-again-"))
        cls.landed = {}
        for n, refuse in enumerate(({"money.js": 1}, {"app.js": 1, "app.css": 1}, {"drops.js": 2}, {})):
            folder = root / f"f{n}"
            folder.mkdir()
            a_page(folder)
            with served(folder, refuse) as (where, asked):
                cls.landed[json.dumps(refuse)] = (printed(browser, where + "/drops", root / f"p{n}"), dict(asked))
        shutil.rmtree(root, ignore_errors=True)

    def the(self, refuse: dict) -> tuple[dict, dict]:
        found, asked = self.landed[json.dumps(refuse)]
        self.assertIsInstance(found, dict, found)
        return found, asked

    def test_money_js_refused_once_then_served_the_tab_is_whole(self) -> None:
        found, asked = self.the({"money.js": 1})
        self.assertEqual(2, asked.get("money.js"), asked)
        self.assertTrue(found["up"], found)
        self.assertEqual("drops", found["screen"], found)
        self.assertEqual((4, 3, 1, 1), (found["filters"], found["worth_boxes"], found["search"], found["rows"]), found)
        self.assertTrue(found["loading_hidden"], found)
        self.assertEqual(1, found["asked_again"], found)

    def test_app_js_and_app_css_refused_once_the_page_is_styled_and_opens(self) -> None:
        found, asked = self.the({"app.js": 1, "app.css": 1})
        self.assertEqual((2, 2), (asked.get("app.js"), asked.get("app.css")), asked)
        self.assertEqual("drops", found["screen"], found)
        self.assertEqual("center", found["styled"], "app.css asked again and applied")
        self.assertEqual((4, 3, 1), (found["filters"], found["worth_boxes"], found["rows"]), found)
        self.assertTrue(found["loading_hidden"], "never \"starting\" for good")

    def test_a_file_refused_twice_is_asked_a_third_time(self) -> None:
        found, asked = self.the({"drops.js": 2})
        self.assertEqual(3, asked.get("drops.js"), asked)
        self.assertEqual("drops", found["screen"], found)
        self.assertEqual(1, found["rows"], found)

    def test_every_file_once_when_nothing_is_refused(self) -> None:
        found, asked = self.the({})
        self.assertEqual("drops", found["screen"], found)
        self.assertEqual(0, found["asked_again"], found)
        for name in page_files():
            self.assertEqual(1, asked.get(name), f"{name}: {asked}")

    def test_the_scripts_go_on_the_page_in_their_order_and_boot_waits_for_them(self) -> None:
        html = (WEB / "index.html").read_text(encoding="utf-8")
        # 18 since block DR1, section 4: the Diminishing returns tab's returns.js.
        self.assertEqual(18, html.count('<script type="compass/page" src="/static/'))
        self.assertIn("compassPage.start();", html)
        self.assertEqual(2, html.count('onerror="compassPage.again(this)"'))
        app = (WEB / "app.js").read_text(encoding="utf-8")
        self.assertIn("window.compassPage.whenUp(boot)", app)


class _Blocked:
    """An HTTP client whose every fetch waits until released, as a fetch against an
    internet that does not answer does; it counts the fetches running at once."""

    def __init__(self, body: bytes | None = b"tile") -> None:
        self.go = threading.Event()
        self.body = body
        self.running = 0
        self.most = 0
        self.asked: list[str] = []
        self.lock = threading.Lock()

    def get(self, url: str) -> Any:
        with self.lock:
            self.running += 1
            self.most = max(self.most, self.running)
            self.asked.append(url)
        try:
            self.go.wait(30)
            if self.body is None:
                raise RuntimeError("no answer from the internet")
            return type("Answer", (), {"body": self.body})()
        finally:
            with self.lock:
                self.running -= 1


class TheTileLaneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_a_tile_that_never_comes_holds_no_handler_thread(self) -> None:
        http = _Blocked()
        cache = TileCache(self.settings, http=http)
        took: list[float] = []
        answers: list[tuple] = []

        def handler(n: int) -> None:
            started = time.perf_counter()
            answers.append(cache.bytes_or_coming(Tile(1, 1, 7, n, 0)))
            took.append(time.perf_counter() - started)

        threads = [threading.Thread(target=handler, args=(n,)) for n in range(40)]
        for one in threads:
            one.start()
        for one in threads:
            one.join(5)
        try:
            self.assertEqual(40, len(answers))
            self.assertTrue(all(a == (None, True) for a in answers), answers[:3])
            self.assertLess(max(took), 0.5, "every handler answered at once")
            time.sleep(0.3)
            self.assertLessEqual(http.most, LANE_THREADS, "the lane's cap")
            self.assertLessEqual(cache.counts["lane_threads"], LANE_THREADS)
            # Asked again while on its way: still "on its way", and fetched once.
            self.assertEqual((None, True), cache.bytes_or_coming(Tile(1, 1, 7, 0, 0)))
        finally:
            http.go.set()
        ends = time.time() + 10
        while cache.counts["coming"] and time.time() < ends:
            time.sleep(0.05)
        self.assertEqual(0, cache.counts["coming"])
        self.assertEqual(40, len(http.asked), "each tile fetched once")
        self.assertEqual((b"tile", False), cache.bytes_or_coming(Tile(1, 1, 7, 5, 0)))

    def test_a_tile_the_internet_did_not_give_is_no_tile_for_a_while(self) -> None:
        http = _Blocked(body=None)
        http.go.set()
        cache = TileCache(self.settings, http=http)
        self.assertEqual((None, True), cache.bytes_or_coming(Tile(1, 1, 7, 1, 1)))
        ends = time.time() + 10
        while cache.counts["coming"] and time.time() < ends:
            time.sleep(0.05)
        self.assertEqual((None, False), cache.bytes_or_coming(Tile(1, 1, 7, 1, 1)))
        self.assertEqual(1, len(http.asked), "not asked again within FAILED_AGAIN_SECONDS")

    def test_one_probe_of_a_floor_at_a_time(self) -> None:
        http = _Blocked(body=b"tile")
        cache = TileCache(self.settings, http=http)
        found: list[int] = []
        threads = [threading.Thread(target=lambda: found.append(cache.closest_zoom(1, 1, probe=(3, 3))))
                   for _ in range(8)]
        for one in threads:
            one.start()
        time.sleep(0.3)
        self.assertEqual(1, http.most, "eight asks of the map, one probe")
        http.go.set()
        for one in threads:
            one.join(10)
        self.assertEqual([8] * 8, found)
        self.assertEqual(1, len(http.asked))

    def test_the_map_read_never_waits_on_the_probe(self) -> None:
        http = _Blocked(body=b"tile")
        cache = TileCache(self.settings, http=http)
        started = time.perf_counter()
        self.assertIsNone(cache.zoom_or_start(1, 2, probe=(3, 3)))
        self.assertIsNone(cache.zoom_or_start(1, 2, probe=(3, 3)), "asked again while probing: still None")
        self.assertLess(time.perf_counter() - started, 0.5)
        time.sleep(0.3)
        self.assertEqual(1, http.most, "one probe")
        learned = cache.learned
        http.go.set()
        ends = time.time() + 10
        while cache.learned == learned and time.time() < ends:
            time.sleep(0.05)
        self.assertEqual(8, cache.zoom_or_start(1, 2, probe=(3, 3)))
        self.assertEqual(learned + 1, cache.learned)

    def test_the_window_answers_its_page_while_every_tile_is_on_its_way(self) -> None:
        from compass.server import AppState, make_server

        http = _Blocked()
        state = AppState(self.settings)
        cache = TileCache(self.settings, http=http)
        state._tiles = cache
        server = make_server(self.settings, state, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        said: list[tuple[int, str]] = []

        def ask(n: int) -> None:
            try:
                urllib.request.urlopen(f"{base}/tiles/1/1/7/{n}/2.jpg", timeout=10)
                said.append((200, ""))
            except urllib.error.HTTPError as exc:
                said.append((exc.code, json.loads(exc.read().decode("utf-8")).get("error", "")))

        try:
            asks = [threading.Thread(target=ask, args=(n,)) for n in range(30)]
            started = time.perf_counter()
            for one in asks:
                one.start()
            for one in asks:
                one.join(10)
            took = time.perf_counter() - started
            page = urllib.request.urlopen(f"{base}/static/money.js", timeout=5).read()
            self.assertEqual(30, len(said))
            self.assertEqual({(404, NOT_YET)}, set(said))
            self.assertLess(took, 5.0)
            self.assertIn(b"compassMoney", page)
            self.assertLessEqual(http.most, LANE_THREADS)
        finally:
            http.go.set()
            server.shutdown()
            server.server_close()
            state.stop()

    def test_the_words_are_the_tile_modules_own(self) -> None:
        self.assertEqual("no tile yet", NOT_YET)
        self.assertEqual("no tile", NO_TILE)
        self.assertIn("not_yet", tiles_module.Tiles(1, 1, [[0, 0], [256, 256]], 7, 7).payload())


class TheWindowServerTests(unittest.TestCase):
    def test_the_listen_backlog_is_set_on_purpose(self) -> None:
        from compass.server import CompassServer

        self.assertEqual(128, CompassServer.request_queue_size)


class TheReloadKeyTests(unittest.TestCase):
    """F5 and Ctrl+R reload the page inside the window, and the keyboard goes to the
    page whenever the window takes it (block 26, section 1c)."""

    def test_f5_is_a_reload_key(self) -> None:
        from compass import webview

        self.assertTrue(webview.WebViewWindow._reload_key(webview.VK_F5))
        self.assertFalse(webview.WebViewWindow._reload_key(0x41))

    @unittest.skipUnless(sys.platform == "win32", "the window is a Windows window")
    def test_the_window_taking_the_keyboard_gives_it_to_the_page(self) -> None:
        from compass import webview

        calls: list[tuple] = []

        def method(this: int, index: int, *argtypes: Any) -> Any:
            return lambda *args: calls.append((index, args[1:] if len(args) > 1 else ()))

        window = webview.WebViewWindow.__new__(webview.WebViewWindow)
        window.controller, window.webview, window.hide_on_close = 1234, 5678, False
        was = webview._method
        webview._method = method
        try:
            self.assertEqual(0, window._wndproc(1, webview.WM_SETFOCUS, 0, 0))
            self.assertEqual(0, window._wndproc(1, webview.WM_KEYDOWN, webview.VK_F5, 0))
        finally:
            webview._method = was
        self.assertIn((webview.CTRL_MOVE_FOCUS, (webview.MOVE_FOCUS_PROGRAMMATIC,)), calls)
        self.assertIn((webview.WV_RELOAD, ()), calls)


if __name__ == "__main__":
    unittest.main()
