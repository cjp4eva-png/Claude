"""A press on a gem store star (block 13, section 5b).

The star flips ☆ and ★, ``aria-pressed`` and its title at once, and tells the
window once per press; a second click while the first is on its way does
nothing; a press the window refuses flips back and says why.  The real
star.js, copied by name from the page's own list, with the window's answer
made up inside the page.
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
import unittest
from pathlib import Path

from tests.page_files import WEB, page_files
from tests.test_the_map_engine_redraws import edge

WATCH = "watch this: Compass reminds you in Appointments"
STOP = "stop watching"

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="tokens.css"><link rel="stylesheet" href="app.css"></head><body>
<script>
  window.__posts = [];
  window.__refuse = false;
  window.fetch = function (url, options) {
    window.__posts.push({ url: String(url), method: options && options.method,
                          body: JSON.parse(options && options.body || "null") });
    var refuse = window.__refuse;
    return new Promise(function (resolve) {
      setTimeout(function () {
        var body = refuse ? { error: "his records could not be written" } : { ok: true };
        resolve({ ok: !refuse, status: refuse ? 500 : 200, json: function () { return Promise.resolve(body); } });
      }, 300);
    });
  };
</script>
<script src="star.js"></script>
<div id="mount"></div>
<script>
  function after(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }
  function look(b) { return { text: b.textContent, pressed: b.getAttribute("aria-pressed"), title: b.title,
                              on: b.classList.contains("on") }; }
  (async function () {
    var said = {}, heard = [];
    window.compassStar.heard(function (key, on) { heard.push([key, on]); });
    var b = window.compassStar.make({ key: "GUID-GLIDER", name: "Abaddon's Glider", starred: false });
    document.getElementById("mount").appendChild(b);
    said.before = look(b);
    b.click();
    said.at_once = look(b);
    said.posts_at_once = window.__posts.length;
    b.click();
    await after(800);
    said.after = look(b);
    said.posts = window.__posts.slice();
    b.click();
    await after(800);
    said.off = look(b);
    said.posts_after_off = window.__posts.length;
    window.__refuse = true;
    b.click();
    said.refused_at_once = look(b);
    await after(800);
    said.refused = look(b);
    said.all_posts = window.__posts.length;
    said.heard = heard;
    said.starred = look(window.compassStar.make({ key: "GUID-WITCH", name: "Witch's Outfit", starred: true }));
    document.getElementById("out").textContent = JSON.stringify(said);
  })();
</script>
<div id="out">running</div></body></html>
"""


@contextlib.contextmanager
def served(folder: Path):  # type: ignore[no-untyped-def]
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):  # noqa: ANN001, ANN201
            return

    class Threaded(socketserver.ThreadingMixIn, socketserver.TCPServer):
        daemon_threads = True
        allow_reuse_address = True

    with Threaded(("127.0.0.1", 0), functools.partial(Quiet, directory=str(folder))) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{httpd.server_address[1]}"
        finally:
            httpd.shutdown()
            thread.join(timeout=5)


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class AStarPressTests(unittest.TestCase):
    said: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        browser = edge()
        if browser is None:                     # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        root = Path(tempfile.mkdtemp(prefix="star-press-"))
        for name in ("tokens.css", "app.css", "star.js"):
            shutil.copyfile(WEB / name, root / name)
        (root / "page.html").write_text(PAGE, encoding="utf-8")
        with served(root) as where:
            out = subprocess.run(
                [str(browser), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
                 "--disable-extensions", "--virtual-time-budget=8000", f"--user-data-dir={root / 'profile'}",
                 "--dump-dom", where + "/page.html"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        shutil.rmtree(root, ignore_errors=True)
        if '<div id="out">' not in out.stdout:   # pragma: no cover - a browser that printed nothing
            raise unittest.SkipTest("the browser printed no page")
        body = out.stdout.split('<div id="out">')[1].split("</div>")[0]
        cls.said = json.loads(body.replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<")
                              .replace("&gt;", ">"))

    def test_the_page_names_the_file(self) -> None:
        self.assertIn("star.js", page_files(), "index.html loads the shared star")

    def test_a_press_flips_at_once(self) -> None:
        self.assertEqual({"text": "☆", "pressed": "false", "title": WATCH, "on": False}, self.said["before"])
        self.assertEqual({"text": "★", "pressed": "true", "title": STOP, "on": True}, self.said["at_once"],
                         "before the window has answered")
        self.assertEqual({"text": "★", "pressed": "true", "title": STOP, "on": True}, self.said["after"])
        self.assertEqual({"text": "☆", "pressed": "false", "title": WATCH, "on": False}, self.said["off"])
        self.assertEqual({"text": "★", "pressed": "true", "title": STOP, "on": True}, self.said["starred"],
                         "a thing already starred shows ★")

    def test_one_press_posts_once(self) -> None:
        self.assertEqual(1, self.said["posts_at_once"])
        self.assertEqual([{"url": "/api/gemstore/star", "method": "POST",
                           "body": {"key": "GUID-GLIDER", "name": "Abaddon's Glider", "on": True}}],
                         self.said["posts"], "the second click, while the first was on its way, sent nothing")
        self.assertEqual(2, self.said["posts_after_off"])
        self.assertEqual(3, self.said["all_posts"])
        self.assertEqual([["GUID-GLIDER", True], ["GUID-GLIDER", False]], self.said["heard"],
                         "the page hears only what the window kept")

    def test_a_refused_press_flips_back_and_says_why(self) -> None:
        self.assertEqual("★", self.said["refused_at_once"]["text"])
        refused = self.said["refused"]
        self.assertEqual(("☆", "false", False), (refused["text"], refused["pressed"], refused["on"]))
        self.assertEqual("not kept: his records could not be written · " + WATCH, refused["title"])


if __name__ == "__main__":
    unittest.main()
