"""Names on the live map never sit on top of each other (block 14, section 6a; list item 67).

His order, 21 September: "1. Your own mark and your pins, never hidden. 2.
Waypoints, because you travel by them and copy their codes. 3. Area names. 4.
Everything else."  One pass in the engine, after every draw: a name whose box
would overlap one already placed is hidden (not removed) and shown again as soon
as it fits; only names are ever hidden.  Driven here in headless Edge on a map
crowded on purpose, with the real stylesheet.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"

#: A crowded map: twelve waypoints and six area names in a small corner of it,
#: and him standing in the middle of them.
PLACES = ([{"kind": "waypoint", "name": f"Crowded Corner Waypoint {n}", "x": 1000 + 160 * (n % 4),
            "y": 1000 + 45 * (n // 4), "chat_link": f"[&BA{n:02d}AAA=]"} for n in range(12)]
          + [{"kind": "sector", "name": f"Scorched Area Number {n}", "x": 1080 + 160 * (n % 3), "y": 1020 + 60 * (n // 3)}
             for n in range(6)])
PAYLOAD = {
    "map": {"id": 1317, "name": "Dragonfall", "places": PLACES, "pin": None,
            "you": {"x": 1100, "y": 1012, "name": "Babyrasta", "angle": 315, "map_id": 1317, "stale": False}},
    # The shape the server sends (compass/maps/tiles.py payload): the wheel
    # needs the covered box to know how far out it may go.
    "tiles": {"covered": {"left": 0, "top": 0, "right": 4096, "bottom": 4096},
              "rect": {"left": 0, "top": 0, "right": 4096, "bottom": 4096}, "size": 256,
              "tiles": [{"x": 0, "y": 0, "left": 0, "top": 0, "url": "no-such-tile.png"}]},
    "picture": None,
    "this_map": {"note": ""},
}

PAGE = """<!doctype html><meta charset="utf-8">
<link rel="stylesheet" href="tokens.css"><link rel="stylesheet" href="app.css">
<style>#host { position: relative; width: 800px; height: 500px; overflow: hidden; }</style>
<div id="host"></div>
<div id="out">running</div>
<script src="map.js"></script>
<script>
  var engine = new window.compassMap.Engine(document.getElementById("host"), { interactive: true });
  var host = document.getElementById("host");
  function names() {
    return Array.prototype.slice.call(host.querySelectorAll(".maplabel, .mapsector, .mapyouname"));
  }
  // Only what is in the view counts: a name the zoom has pushed past the edge is
  // not seen, and it takes no room from one that is.
  function inView(el) {
    var r = el.getBoundingClientRect(), h = host.getBoundingClientRect();
    return r.right > h.left && r.left < h.right && r.bottom > h.top && r.top < h.bottom;
  }
  function look(step) {
    var shown = names().filter(function (el) { return inView(el) && el.style.visibility !== "hidden" && !el.hidden; });
    var boxes = shown.map(function (el) { return el.getBoundingClientRect(); });
    var overlaps = 0;
    for (var i = 0; i < boxes.length; i++) for (var j = i + 1; j < boxes.length; j++) {
      var a = boxes[i], b = boxes[j];
      if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) overlaps += 1;
    }
    var you = host.querySelector(".mapyouname");
    var hiddenWaypoints = Array.prototype.filter.call(host.querySelectorAll(".mapmark.waypoint .maplabel"),
      function (el) { return el.style.visibility === "hidden"; });
    return { step: step, names: names().length, in_view: names().filter(inView).length, shown: shown.length,
             overlaps: overlaps,
             you_shown: !!you && you.style.visibility !== "hidden" && !you.hidden,
             marks: host.querySelectorAll(".mapmark").length,
             icons_hidden: Array.prototype.filter.call(host.querySelectorAll(".mapmark"),
               function (el) { return el.style.visibility === "hidden"; }).length,
             hidden_waypoints_keep_their_title: hiddenWaypoints.every(function (el) {
               return !!el.parentNode.title; }) };
  }
  var said = [];
  engine.show(__PAYLOAD__);
  said.push(look("the opening zoom"));
  // Into the crowd: the wheel turns over his own mark, as he would zoom in on it.
  function wheel() {
    var at = host.querySelector(".mapyou").getBoundingClientRect();
    host.dispatchEvent(new WheelEvent("wheel", { deltaY: -100, clientX: at.left + at.width / 2,
                                                 clientY: at.top + at.height / 2, bubbles: true, cancelable: true }));
  }
  wheel(); said.push(look("one wheel step in"));
  wheel(); said.push(look("two wheel steps in"));
  for (var w = 0; w < 10; w++) wheel();
  said.push(look("all the way in"));
  var started = performance.now();
  for (var n = 0; n < 100; n++) engine.placeNames();
  said.push({ step: "timing", mean_ms: (performance.now() - started) / 100 });
  document.getElementById("out").textContent = JSON.stringify(said);
</script>
"""


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class NoTwoNamesOverlapTests(unittest.TestCase):
    said: list = []

    @classmethod
    def setUpClass(cls) -> None:
        from tests.test_the_map_engine_redraws import edge

        found = edge()
        if found is None:                                       # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        folder = Path(tempfile.mkdtemp(prefix="map-names-"))
        for name in ("map.js", "app.css", "tokens.css"):
            shutil.copyfile(WEB / name, folder / name)
        (folder / "page.html").write_text(PAGE.replace("__PAYLOAD__", json.dumps(PAYLOAD)), encoding="utf-8")
        out = subprocess.run(
            [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
             "--disable-extensions", "--virtual-time-budget=4000",
             f"--user-data-dir={folder / 'profile'}", "--dump-dom", (folder / "page.html").as_uri()],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        page = out.stdout
        if 'id="out"' not in page:                              # pragma: no cover
            raise AssertionError(f"Edge printed no page: {out.stderr[:400]}")
        body = page.split('<div id="out">')[1].split("</div>")[0]
        cls.said = json.loads(body.replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))
        cls.steps = {one["step"]: one for one in cls.said}

    def test_no_two_names_overlap_at_any_zoom(self) -> None:
        for step in ("the opening zoom", "one wheel step in", "two wheel steps in"):
            self.assertEqual(0, self.steps[step]["overlaps"], self.steps[step])

    def test_the_crowd_really_was_a_crowd(self) -> None:
        opening = self.steps["the opening zoom"]
        self.assertEqual(19, opening["names"], "twelve waypoints, six areas and his name")
        self.assertLess(opening["shown"], opening["names"], "some names had to be hidden")

    def test_his_name_is_always_drawn(self) -> None:
        for step in ("the opening zoom", "one wheel step in", "two wheel steps in"):
            self.assertTrue(self.steps[step]["you_shown"], step)

    def test_zooming_in_never_hides_more_names(self) -> None:
        steps = ("the opening zoom", "one wheel step in", "two wheel steps in", "all the way in")
        hidden = [self.steps[step]["in_view"] - self.steps[step]["shown"] for step in steps]
        self.assertEqual(sorted(hidden, reverse=True), hidden, hidden)
        self.assertLess(hidden[-1], hidden[0], "zooming in makes room: names come back")
        self.assertGreater(self.steps["all the way in"]["shown"], self.steps["the opening zoom"]["shown"])
        self.assertEqual(0, self.steps["all the way in"]["overlaps"])

    def test_only_names_are_hidden_never_a_mark(self) -> None:
        for step in ("the opening zoom", "one wheel step in", "two wheel steps in"):
            self.assertEqual(0, self.steps[step]["icons_hidden"])
            self.assertTrue(self.steps[step]["hidden_waypoints_keep_their_title"])

    def test_the_pass_is_quick(self) -> None:
        self.assertLess(self.steps["timing"]["mean_ms"], 20, self.steps["timing"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
