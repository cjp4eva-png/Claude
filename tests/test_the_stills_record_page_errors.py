"""Block 25, section 3: the stills harness records every page error (list item 142).

The check of block 24 once saw the Drops tab drawn half - the filter row, the tick box
and two empty date boxes, then nothing - in a harness that recorded no page error, and
could not say why.  The stills tool now puts a recorder into every page before the
page's own scripts run: every window.onerror (a script or picture that did not load
among them), every unhandled rejection, every console.error, and every fetch that fails
or answers not-ok; each still's line in stills-run.txt says "page errors: 0" or lists
them.

Block 28, section 1: a map tile the service has not got ("no tile") is counted on its own
line - "tiles with no picture: N" - never a page error, as a tile on its way ("no tile yet")
is since block 27.  The recorder itself is run in Edge against a tile lane's three answers.
The tests keep no copy of this rule of their own: the recorder is the tool's."""

from __future__ import annotations

import base64
import http.server
import json
import shutil
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests.compass_support import temp_root
from tools import take_the_stills as stills


class FakePage:
    asked: list = []

    def __init__(self, url: str) -> None:
        self.sock = mock.Mock()

    def ask(self, method: str, **params):  # noqa: ANN201
        FakePage.asked.append(method)
        if method == "Page.captureScreenshot":
            return {"data": base64.b64encode(b"a png").decode()}
        return {}

    called_off = 0
    tiles = 0
    no_picture = 0

    def js(self, script: str):  # noqa: ANN201
        if "__pageErrors" in script:
            return FakePage.errors
        if "__calledOff" in script:
            return FakePage.called_off
        if "__tilesOnTheirWay" in script:
            return FakePage.tiles
        if "__tilesWithNoPicture" in script:
            return FakePage.no_picture
        return True


def answered(request, timeout=None):  # noqa: ANN001, ANN201
    url = request.full_url if hasattr(request, "full_url") else str(request)
    body = json.dumps({"id": "t1", "webSocketDebuggerUrl": "ws://127.0.0.1:1/devtools/page/t1"}) \
        if "/json/new" in url else "{}"
    return mock.Mock(read=lambda: body.encode())


class TheStillsRecordPageErrorsTests(unittest.TestCase):
    def take(self, errors: list, called_off: int = 0, tiles: int = 0, no_picture: int = 0) -> str:
        FakePage.asked, FakePage.errors, FakePage.called_off, FakePage.tiles = [], errors, called_off, tiles
        FakePage.no_picture = no_picture
        into = temp_root()
        with mock.patch.object(stills, "Devtools", FakePage), \
                mock.patch.object(stills.urllib.request, "urlopen", side_effect=answered), \
                mock.patch.object(stills.time, "sleep"), mock.patch("builtins.print"):
            self.assertEqual(0, stills.take("http://127.0.0.1:1", into, [("6-drops.png", "/", "", "true")]))
        return (into / "stills-run.txt").read_text(encoding="utf-8")

    def test_the_recorder_is_in_before_the_page_is_opened(self) -> None:
        self.take([])
        self.assertLess(FakePage.asked.index("Page.addScriptToEvaluateOnNewDocument"),
                        FakePage.asked.index("Page.navigate"))

    def test_each_stills_line_says_page_errors_0(self) -> None:
        self.assertRegex(self.take([]), r"^6-drops\.png: 5 bytes; page errors: 0; tiles on their way: 0; "
                                        r"tiles with no picture: 0\n$")

    def test_or_lists_them(self) -> None:
        said = self.take([{"kind": "did not load", "text": "SCRIPT http://127.0.0.1:1/static/money.js"},
                          {"kind": "unhandledrejection", "text": "TypeError: compassMoney is undefined"}])
        self.assertIn("page errors: 2: did not load: SCRIPT http://127.0.0.1:1/static/money.js; "
                      "unhandledrejection: TypeError: compassMoney is undefined", said)

    def test_a_question_the_page_called_off_is_counted_apart(self) -> None:
        # Block 26, section 1: the Drops tab calls off a question a newer one replaces
        # (its AbortController) - the page working, not a page error.
        self.assertRegex(self.take([], called_off=2),
                         r"^6-drops\.png: 5 bytes; page errors: 0; tiles on their way: 0; "
                         r"tiles with no picture: 0; questions the page called off itself: 2\n$")
        self.assertIn('err.name === "AbortError"', stills.PAGE_ERRORS)

    def test_the_recorder_hears_the_four_kinds(self) -> None:
        for kind in ('"error"', '"unhandledrejection"', "console.error", '"fetch not ok"', '"fetch failed"',
                     '"did not load"'):
            self.assertIn(kind, stills.PAGE_ERRORS)

    def test_a_tile_on_its_way_is_counted_apart(self) -> None:
        # Block 27, section 4: the tile lane's "no tile yet" - the page asks for that
        # tile again itself - is no page error; it has its own count on the line.
        self.assertRegex(self.take([], tiles=260), r"^6-drops\.png: 5 bytes; page errors: 0; tiles on their way: 260; "
                                                   r"tiles with no picture: 0\n$")

    def test_a_tile_the_service_has_not_got_is_counted_on_its_own_line(self) -> None:
        # Block 28, section 1 (his "Count them apart"): "no tile" - plain ground there by
        # design since block 8 - is never a page error; the number is written always.
        self.assertRegex(self.take([], no_picture=1), r"^6-drops\.png: 5 bytes; page errors: 0; tiles on their way: 0; "
                                                      r"tiles with no picture: 1\n$")

    def test_the_recorder_judges_a_tile_404_by_the_lane_s_own_words(self) -> None:
        from compass.maps.tiles import NO_TILE, NOT_YET

        self.assertIn(f"j.error === {json.dumps(NOT_YET)}", stills.PAGE_ERRORS)
        self.assertIn("__tilesOnTheirWay", stills.PAGE_ERRORS)
        self.assertIn(f"j.error === {json.dumps(NO_TILE)}", stills.PAGE_ERRORS)
        self.assertIn("__tilesWithNoPicture", stills.PAGE_ERRORS)
        # A tile's own picture that did not load is judged by the page's own ask of it...
        self.assertIn('String(t.src || "").indexOf("/tiles/") >= 0) return;', stills.PAGE_ERRORS)
        # ...and anything else not ok is still a page error.
        self.assertIn('said("fetch not ok", r.status + " " + String(u));', stills.PAGE_ERRORS)


PAGE = """<!doctype html><html><head><script>__RECORDER__</script></head><body>
<img src="/tiles/1/2/none.png">
<div id="out">running</div>
<script>
  Promise.all(["/tiles/1/2/none.png", "/tiles/1/2/soon.png", "/tiles/1/2/bad", "/api/gone"].map(function (u) {
    return fetch(u).then(function () {}, function () {});
  })).then(function () {
    setTimeout(function () {
      document.getElementById("out").textContent = JSON.stringify({
        errors: window.__pageErrors || [], coming: window.__tilesOnTheirWay || 0,
        no_picture: window.__tilesWithNoPicture || 0 });
    }, 500);
  });
</script></body></html>"""


def a_tile_lane(folder: Path):  # type: ignore[no-untyped-def]
    """The window's tile route's three answers - "no tile", "no tile yet", "not a tile" - and
    one other route that is not there."""
    from compass.maps.tiles import NO_TILE, NOT_YET

    page = PAGE.replace("__RECORDER__", stills.PAGE_ERRORS)

    class Lane(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):  # noqa: ANN001, ANN002, ANN201
            return

        def do_GET(self):  # noqa: ANN201, N802
            if self.path.startswith("/page"):
                body, status, kind = page.encode("utf-8"), 200, "text/html; charset=utf-8"
            else:
                said = {"/tiles/1/2/none.png": NO_TILE, "/tiles/1/2/soon.png": NOT_YET,
                        "/tiles/1/2/bad": "not a tile"}.get(self.path, "no such thing")
                body, status, kind = json.dumps({"error": said}).encode(), 404, "application/json"
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    class Threaded(socketserver.ThreadingMixIn, socketserver.TCPServer):
        daemon_threads = True
        allow_reuse_address = True

    return Threaded(("127.0.0.1", 0), Lane)


@unittest.skipUnless(sys.platform == "win32", "the tool runs Edge, on Windows")
class TheRecorderInABrowserTests(unittest.TestCase):
    said: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        from tests.test_the_map_engine_redraws import edge
        from tests.test_the_page_asks_again_for_its_files import printed

        browser = edge()
        if browser is None:                     # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        root = Path(tempfile.mkdtemp(prefix="stills-tiles-"))
        httpd = a_tile_lane(root)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            found = printed(browser, f"http://127.0.0.1:{httpd.server_address[1]}/page", root / "profile")
        finally:
            httpd.shutdown()
            httpd.server_close()
            shutil.rmtree(root, ignore_errors=True)
        if not isinstance(found, dict):         # pragma: no cover
            raise unittest.SkipTest(f"the browser printed no page: {found!r}")
        cls.said = found

    def test_no_tile_is_counted_apart_and_never_twice(self) -> None:
        # The picture that did not load and the page's own ask of the same tile: one count.
        self.assertEqual(1, self.said["no_picture"])

    def test_a_tile_on_its_way_is_counted_apart(self) -> None:
        self.assertEqual(1, self.said["coming"])

    def test_every_other_answer_that_is_not_ok_stays_a_page_error(self) -> None:
        self.assertEqual(["fetch not ok: 404 /api/gone", "fetch not ok: 404 /tiles/1/2/bad"],
                         sorted(f"{e['kind']}: {e['text']}" for e in self.said["errors"]))


if __name__ == "__main__":
    unittest.main()
