"""A reload lands on the tab he was on (block 13, section 1d; list item 75).

Reloading while on Projects left the page on "Loading your data": the
/projects address built the plan into a hidden screen and never showed it.
And the Market, Drops and Settings tabs had no address at all, so a reload
there opened the Command Center.  Now every tab has an address of its own, the
address follows the screen, and a reload on each address shows that tab.

The real index.html and the real modules, with the server's answers made up
inside the page; one headless browser per address, as a reload is.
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

#: The server, made up inside the page: every address answers something small.
FAKE = """
<script>
  window.fetch = function (url) {
    var path = String(url).split("?")[0];
    var body = {};
    if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "", load_seconds: 1 };
    else if (path === "/api/projects") body = { tabs: [], header: { name: "Conflux" }, lines: [], total: 0,
      shown: 0, summary: {}, subtitle: "", footnote: "", account: {} };
    else if (path === "/api/command") body = { reading: false, quiet: { parts: [], lead: "", note: "" },
      do_next: { title: "Do next", subline: "", columns: [], actions: [], shown: 6, rest: "" },
      map: {}, gauges: { title: "", subline: "", bars: [] },
      appointments: { title: "", subline: "", rows: [] },
      checklist: { title: "", subline: "", rows: [], parking: {} } };
    else if (path.indexOf("/api/item/") === 0 && path.split("/").length === 4) body = {
      item: { id: 19721, name: "Glob of Ectoplasm", rarity: "Rare", type: "CraftingMaterial", icon: "",
              chat_link: "[&AgEBAAAA]", tradable: true },
      tiles: {}, freshness: { prices_text: "just now" }, book: { buys: [], sells: [] }, projects: [],
      safe_to_sell: 1, position_tab: { cost: {}, committed: {} } };
    return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve(body); } });
  };
  window.__errors = [];
  window.addEventListener("error", function (e) { window.__errors.push(String(e.message)); });
</script>
"""

#: After the page has settled: which screen is shown, at which address.
LOOK = """
<script>
  setTimeout(function () {
    document.getElementById("out").textContent = JSON.stringify({
      screen: window.compassScreens.showing(), path: location.pathname,
      loading_hidden: !!document.getElementById("loading").hidden });
  }, 2500);
</script>
"""

#: Clicking through the tabs: the address follows each one, and back goes back.
JOURNEY = """
<script>
  function after(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }
  (async function () {
    var said = [];
    function look(step) { said.push({ step: step, screen: window.compassScreens.showing(),
                                      path: location.pathname }); }
    await after(1500);
    look("opened");
    for (var nav of ["nav-market", "nav-gemstore", "nav-drops", "nav-settings", "nav-projects", "nav-command",
                     "nav-item"]) {
      document.getElementById(nav).click();
      await after(300);
      look(nav);
    }
    history.back();
    await after(400);
    look("back once");
    history.back();
    await after(400);
    look("back twice");
    document.getElementById("out").textContent = JSON.stringify(said);
  })();
</script>
"""

#: Each tab's address and the screen a reload on it must show.
ADDRESSES = {
    "/": "command", "/command": "command", "/projects": "projects", "/market": "market",
    "/gem-store": "gemstore", "/drops": "drops", "/settings": "settings", "/item": "welcome",
    "/item/19721": "item",
}


def a_page(folder: Path, tail: str) -> None:
    for name in page_files():
        shutil.copyfile(WEB / name, folder / name)
    html = (WEB / "index.html").read_text(encoding="utf-8")
    html = html.replace('src="/static/', 'src="/').replace('href="/static/', 'href="/')
    html = html.replace("<body>", "<body>" + FAKE, 1)
    html = html.replace("</body>", tail + '<div id="out">running</div></body>')
    (folder / "page.html").write_text(html, encoding="utf-8")


@contextlib.contextmanager
def served(folder: Path):  # type: ignore[no-untyped-def]
    """The folder over http; every one of the window's own addresses is the page."""
    pages = tuple(ADDRESSES)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):  # noqa: ANN001, ANN201
            return

        def do_GET(self):  # noqa: ANN201
            where = self.path.split("?")[0]
            if where in pages or where.startswith("/item/"):
                self.path = "/page.html"
            return super().do_GET()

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


def _printed(browser: Path, url: str, profile: Path) -> object:
    out = subprocess.run(
        [str(browser), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
         "--disable-extensions", "--virtual-time-budget=6000", f"--user-data-dir={profile}",
         "--dump-dom", url],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    if 'id="out"' not in out.stdout:            # pragma: no cover - a browser that printed nothing
        return None
    body = out.stdout.split('<div id="out">')[1].split("</div>")[0]
    if body == "running":                       # pragma: no cover
        return "running"
    return json.loads(body.replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class AReloadLandsOnItsTabTests(unittest.TestCase):
    landed: dict = {}
    journey: object = None

    @classmethod
    def setUpClass(cls) -> None:
        browser = edge()
        if browser is None:                     # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        root = Path(tempfile.mkdtemp(prefix="reload-lands-"))
        reloads, clicks = root / "reloads", root / "clicks"
        reloads.mkdir()
        clicks.mkdir()
        a_page(reloads, LOOK)
        a_page(clicks, JOURNEY)
        with served(reloads) as where, served(clicks) as journey_at:
            # One browser at a time: four side by side printed each other's
            # pages now and then, and a truth that lies once in ten is no truth.
            cls.landed = {address: _printed(browser, where + address, root / f"p{n}")
                          for n, address in enumerate(ADDRESSES)}
            cls.journey = _printed(browser, journey_at + "/command", root / "pj")
        shutil.rmtree(root, ignore_errors=True)
        if all(found is None for found in cls.landed.values()):   # pragma: no cover
            raise unittest.SkipTest("the browser printed no page")

    def test_a_reload_on_each_address_shows_that_tab(self) -> None:
        for address, screen in ADDRESSES.items():
            with self.subTest(address=address):
                found = self.landed[address]
                self.assertIsInstance(found, dict, f"{address}: {found!r}")
                self.assertEqual(screen, found["screen"], f"{address}: {found}")
                self.assertTrue(found["loading_hidden"], f"{address} stayed on 'Loading your data'")

    def test_the_address_follows_every_tab_and_back_goes_back(self) -> None:
        said = {one["step"]: one for one in self.journey}   # type: ignore[union-attr]
        self.assertEqual(("command", "/command"), (said["opened"]["screen"], said["opened"]["path"]))
        for nav, (screen, path) in {"nav-market": ("market", "/market"),
                                    "nav-gemstore": ("gemstore", "/gem-store"),
                                    "nav-drops": ("drops", "/drops"),
                                    "nav-settings": ("settings", "/settings"),
                                    "nav-projects": ("projects", "/projects"),
                                    "nav-command": ("command", "/command"),
                                    "nav-item": ("welcome", "/item")}.items():
            self.assertEqual((screen, path), (said[nav]["screen"], said[nav]["path"]), nav)
        self.assertEqual(("command", "/command"), (said["back once"]["screen"], said["back once"]["path"]))
        self.assertEqual(("projects", "/projects"), (said["back twice"]["screen"], said["back twice"]["path"]))


if __name__ == "__main__":
    unittest.main()
