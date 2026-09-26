"""The map panel asks only when it moved, and only while it is showing (block 26,
section 3; list item 148, cause 1).

Measured on 26 September: the Command Center's map panel read the whole map once a
second - 204 ms of the window's processor each, 124 ms of it decoding 7.76 MB of
continents to find two numbers - and never stopped: nothing told it another screen was
showing, so it read on the Drops tab too, a fifth of a core all day.  Now the switcher
tells the map too; its light read (his mark, once a second) carries the map's stamp and
the whole map is read only when that moved; and the continents are read once with the
reference.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.page_files import WEB, page_files
from tests.test_a_reload_lands_on_its_tab import served
from tests.test_the_map_engine_redraws import edge
from tests.test_the_page_asks_again_for_its_files import printed

FAKE = """
<script>
  window.__asks = {};
  window.__stamp = "s1";
  function asked(path) { window.__asks[path] = (window.__asks[path] || 0) + 1; }
  window.fetch = function (url) {
    var path = String(url).split("?")[0];
    asked(path);
    var body = {};
    if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "x", load_seconds: 1 };
    else if (path === "/api/command") body = { reading: false, quiet: { parts: [], lead: "", note: "" },
      do_next: { title: "Do next", subline: "", columns: [], actions: [], shown: 6, rest: "" },
      map: { title: "Map", subline: "", button: "open the map" }, gauges: { title: "", subline: "", bars: [] },
      appointments: { title: "", subline: "", rows: [] },
      checklist: { title: "", subline: "", rows: [], parking: {} } };
    else if (path === "/api/map") body = { title: "Map", subline: "", button: "open", stamp: window.__stamp,
      this_map: { note: "", line: "Queensdale", source: "" }, position: { title: "You", line: "here", source: "" },
      timed: { rows: [], empty: "", source: "" }, pin: { line: "no pin", source: "" }, follow: {},
      trails: { rows: [] }, map: null, tiles: null };
    else if (path === "/api/map/you") body = { map_id: 15, x: 1, y: 2, angle: 90, stale: false, name: "Remamis",
      from: "compass", pace_ms: 1000, stamp: window.__stamp };
    else if (path === "/api/drops") body = { title: "Drops", subline: "", filters: [], columns: [], days: [],
      count: "", today: "2026-09-26", empty: "nothing", none: "", searching: "searching the feed for {q}" };
    else if (path === "/api/stamps") body = { stamps: {} };
    return Promise.resolve({ ok: true, status: 200, headers: { get: function () { return ""; } },
                             json: function () { return Promise.resolve(body); } });
  };
  window.__errors = [];
  window.addEventListener("error", function (e) { window.__errors.push(String(e.message)); });
</script>
"""

DRIVE = """
<script>
  function after(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }
  function n(path) { return window.__asks[path] || 0; }
  (async function () {
    var said = {};
    try {
      await after(6000);
      said.command = { map: n("/api/map"), you: n("/api/map/you") };
      window.__stamp = "s2";                    // a pin, a trail, the map, a follow, the minute
      await after(2500);
      said.moved = { map: n("/api/map"), you: n("/api/map/you") };
      document.getElementById("nav-drops").click();
      await after(500);
      var before = { map: n("/api/map"), you: n("/api/map/you") };
      await after(60000);
      said.drops_minute = { map: n("/api/map") - before.map, you: n("/api/map/you") - before.you };
      document.getElementById("nav-command").click();
      await after(3000);
      said.back = { map: n("/api/map") - before.map, you: n("/api/map/you") - before.you };
    } catch (e) { said.threw = String(e && e.stack || e); }
    said.errors = window.__errors;
    document.getElementById("out").textContent = JSON.stringify(said);
  })();
</script>
"""


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class ThePanelOnThePageTests(unittest.TestCase):
    said: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        browser = edge()
        if browser is None:                     # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        root = Path(tempfile.mkdtemp(prefix="map-panel-"))
        folder = root / "page"
        folder.mkdir()
        for name in page_files():
            shutil.copyfile(WEB / name, folder / name)
        html = (WEB / "index.html").read_text(encoding="utf-8")
        html = html.replace('src="/static/', 'src="/').replace('href="/static/', 'href="/')
        html = html.replace("<body>", "<body>" + FAKE, 1)
        html = html.replace("</body>", DRIVE + '<div id="out">running</div></body>')
        (folder / "page.html").write_text(html, encoding="utf-8")
        with served(folder) as where:
            import subprocess

            out = subprocess.run(
                [str(browser), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
                 "--disable-extensions", "--virtual-time-budget=90000", f"--user-data-dir={root / 'profile'}",
                 "--dump-dom", where + "/command"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
        shutil.rmtree(root, ignore_errors=True)
        if 'id="out"' not in out.stdout:         # pragma: no cover
            raise unittest.SkipTest("the browser printed no page")
        body = out.stdout.split('<div id="out">')[1].split("</div>")[0]
        cls.said = json.loads(body.replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))

    def test_nothing_threw(self) -> None:
        self.assertNotIn("threw", self.said, self.said.get("threw"))

    def test_on_the_command_center_one_whole_read_and_the_light_one_each_second(self) -> None:
        self.assertEqual(1, self.said["command"]["map"], self.said)
        self.assertGreaterEqual(self.said["command"]["you"], 4)

    def test_the_whole_map_again_only_when_its_stamp_moved(self) -> None:
        self.assertEqual(2, self.said["moved"]["map"], self.said)

    def test_on_the_drops_tab_nothing_at_all_for_a_minute(self) -> None:
        self.assertEqual({"map": 0, "you": 0}, self.said["drops_minute"])

    def test_back_on_the_command_center_it_asks_again(self) -> None:
        self.assertGreaterEqual(self.said["back"]["map"], 1)
        self.assertGreaterEqual(self.said["back"]["you"], 1)


class TheSwitcherAndTheServerTests(unittest.TestCase):
    def test_the_switcher_tells_the_map_too(self) -> None:
        app = (WEB / "app.js").read_text(encoding="utf-8")
        at = app.index("var SHOWN_TO = [")
        self.assertIn('"compassMap"', app[at:app.index("];", at)])
        self.assertIn("SHOWN_TO.forEach(function (mod) {", app)
        engine = (WEB / "map.js").read_text(encoding="utf-8")
        self.assertNotIn("setInterval", engine[engine.index("  function open()"):], "no whole read on a timer")
        window = (WEB / "mapwindow.js").read_text(encoding="utf-8")
        self.assertNotIn("setInterval(function () { draw(chosen); }, 1000);", window)

    def test_the_continents_are_read_once_with_the_reference(self) -> None:
        from compass.server import AppState
        from tests.compass_support import make_settings, temp_root

        app = AppState(make_settings(temp_root()))
        self.addCleanup(app._stop.set)
        rows = [{"id": 1, "max_zoom": 8, "compass_kind": "continent"}]
        with mock.patch("compass.server._continent_rows", return_value=rows) as read:
            for _ in range(5):
                self.assertEqual(8, app._highest_zoom(type("M", (), {"continent": 1})()))
            self.assertEqual(1, read.call_count)
            app.forget_what_the_reference_data_fed()          # a reference reload
            app._highest_zoom(type("M", (), {"continent": 1})())
            self.assertEqual(2, read.call_count)

    def test_the_maps_stamp_moves_with_what_the_map_rests_on(self) -> None:
        from compass.server import AppState
        from tests.compass_support import make_settings, temp_root

        app = AppState(make_settings(temp_root()))
        self.addCleanup(app._stop.set)
        now = _dt.datetime(2026, 9, 26, 20, 0, 5, tzinfo=_dt.timezone.utc)
        first = app.map_stamp(None, now)
        self.assertEqual(first, app.map_stamp(None, now + _dt.timedelta(seconds=30)), "within the minute")
        self.assertNotEqual(first, app.map_stamp(None, now + _dt.timedelta(minutes=1)), "the minute")
        trails = Path(app.settings.storage.state_directory) / "trails" / "trails.json"
        trails.parent.mkdir(parents=True, exist_ok=True)
        trails.write_text("{}", encoding="utf-8")
        self.assertNotEqual(first, app.map_stamp(None, now), "a trail")
        with app.lock:
            app._chosen = 1206
        self.assertIn("1206", app.map_stamp(None, now), "the map he asked for")
        self.assertIn("stamp", app.YOU_KEYS)


if __name__ == "__main__":
    unittest.main()
