"""A tile on its way draws plain ground (block 27, section 4; list item 154; the check of
block 26, Finding 6).

Since block 26 the window's tile lane answers "no tile yet" for a tile it is still
fetching, and the page asks for it again three seconds later.  Between the error and the
retry the tile's picture stayed on the page, and the browser drew its broken-picture frame
there: a column and a row of them along the map's edges in the check's stills.  Now a
tile on its way is not drawn until its picture is up.

Driven for real: the engine, the stylesheet and a served tile lane that answers "no tile
yet" twice and then the picture, in headless Edge; the page reads the tile every 100 ms.
"""

from __future__ import annotations

import base64
import http.server
import json
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from compass.maps.tiles import NOT_YET
from tests.test_the_map_engine_redraws import WEB, edge

#: One 2 x 2 px picture: what the lane hands over on the third ask.
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAFElEQVR4nGP8z8DwnwEIGBmgAAAhxQH/"
                       "7bZ5JgAAAABJRU5ErkJggg==")
TILE = "/tiles/1/1/7/0/0.jpg"

PAGE = """<!doctype html><meta charset="utf-8">
<link rel="stylesheet" href="/app.css">
<style>#host { position: relative; width: 480px; height: 320px; }</style>
<div id="host"></div>
<div id="out">running</div>
<script src="/map.js"></script>
<script>
  var engine = new window.compassMap.Engine(document.getElementById("host"), {});
  engine.show(__DATA__);
  var seen = [];
  var started = Date.now();
  var timer = setInterval(function () {
    var img = document.querySelector("#host img.maptile");
    seen.push(img ? { ms: Date.now() - started, shown: getComputedStyle(img).display !== "none",
                      complete: img.complete, width: img.naturalWidth } : { ms: Date.now() - started, gone: true });
    if (Date.now() - started > 9000) {
      clearInterval(timer);
      document.getElementById("out").textContent = JSON.stringify(seen);
    }
  }, 100);
</script>
"""


class ALaneThatAnswersNotYetTwice(http.server.SimpleHTTPRequestHandler):
    asked: list = []

    def log_message(self, *args):  # noqa: ANN001, ANN201 - a test server says nothing
        return

    def do_GET(self):  # noqa: ANN201
        path = self.path.split("?")[0]
        if path == TILE:
            ALaneThatAnswersNotYetTwice.asked.append(self.path)
            if len(ALaneThatAnswersNotYetTwice.asked) <= 4:           # two img asks + two page asks
                body = json.dumps({"error": NOT_YET}).encode()
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
            else:
                body = PNG
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        return super().do_GET()


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class ATileOnItsWayTests(unittest.TestCase):
    seen: list = []

    @classmethod
    def setUpClass(cls) -> None:
        browser = edge()
        if browser is None:                                   # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        folder = Path(tempfile.mkdtemp(prefix="tile-on-its-way-"))
        shutil.copyfile(WEB / "map.js", folder / "map.js")
        shutil.copyfile(WEB / "app.css", folder / "app.css")
        data = {"map": {"id": 15, "name": "Queensdale", "places": [], "you": None, "pin": None},
                "tiles": {"rect": {"left": 0, "top": 0, "right": 256, "bottom": 256}, "size": 256,
                          "not_yet": NOT_YET,
                          "tiles": [{"x": 0, "y": 0, "left": 0, "top": 0, "url": TILE}]},
                "picture": None, "this_map": {"note": ""}}
        (folder / "page.html").write_text(PAGE.replace("__DATA__", json.dumps(data)), encoding="utf-8")
        ALaneThatAnswersNotYetTwice.asked = []

        class Served(socketserver.ThreadingMixIn, socketserver.TCPServer):
            daemon_threads = True
            allow_reuse_address = True

        handler = lambda *a, **kw: ALaneThatAnswersNotYetTwice(*a, directory=str(folder), **kw)  # noqa: E731
        with Served(("127.0.0.1", 0), handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                out = subprocess.run(
                    [str(browser), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
                     "--disable-extensions", "--virtual-time-budget=20000",
                     f"--user-data-dir={folder / 'profile'}", "--dump-dom",
                     f"http://127.0.0.1:{server.server_address[1]}/page.html"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
            finally:
                server.shutdown()
        shutil.rmtree(folder, ignore_errors=True)
        if 'id="out"' not in out.stdout:                        # pragma: no cover
            raise unittest.SkipTest(f"the browser printed no page: {out.stderr[:300]}")
        said = out.stdout.split('<div id="out">')[1].split("</div>")[0]
        if said == "running":                                   # pragma: no cover
            raise AssertionError("the page never finished")
        cls.seen = json.loads(said.replace("&quot;", '"').replace("&amp;", "&"))
        cls.asked = list(ALaneThatAnswersNotYetTwice.asked)

    def test_the_lane_was_asked_three_times_for_the_picture(self) -> None:
        pictures = [a for a in self.asked if "again=" in a or a == TILE]
        self.assertGreaterEqual(len(pictures), 3, self.asked)

    def test_never_a_broken_picture_on_the_page(self) -> None:
        broken = [s for s in self.seen if not s.get("gone") and s["shown"] and not (s["complete"] and s["width"] > 0)
                  and s["complete"]]
        self.assertEqual([], broken, "a tile shown while its picture is not up is the broken-picture frame")

    def test_hidden_while_on_its_way_then_shown_with_its_picture(self) -> None:
        hidden = [s for s in self.seen if not s.get("gone") and not s["shown"]]
        shown = [s for s in self.seen if not s.get("gone") and s["shown"] and s["complete"] and s["width"] > 0]
        self.assertTrue(hidden, "not drawn while the lane said no tile yet")
        self.assertTrue(shown, "drawn once the picture came")
        self.assertLess(max(s["ms"] for s in hidden), min(s["ms"] for s in shown),
                        "hidden first, then shown - never the other way round")
        self.assertTrue(self.seen[-1]["shown"] and self.seen[-1]["width"] == 2, self.seen[-1])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
