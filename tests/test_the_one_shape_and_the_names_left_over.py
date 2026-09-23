"""One shape for his mark, the small map zooms, what is left of names (block 15,
section 5; list items 101, 88 and 89).

His words on the mark: "The player's icon with the little pointy thing, it
looks like it's two separate things.  It looks horrible.  It should be one,
more like the official icon.  Keep the same colors and everything.  It's just
the shape of it."  Driven in headless Edge with the real stylesheet, so what is
measured is what the page draws.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compass.maps.places import _places_of, map_names, maps_on_disk

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "compass" / "web"

TEAR = "M0,-10 L4.33,-2.5 A5,5 0 1,1 -4.33,-2.5 Z"
DISC = "M0,-5 A5,5 0 1,1 0,5 A5,5 0 1,1 0,-5 Z"


def run_page(page: str, budget_ms: int = 6000) -> dict:
    from tests.test_the_map_engine_redraws import edge

    found = edge()
    if found is None:                                            # pragma: no cover
        raise unittest.SkipTest("Microsoft Edge is not installed here")
    folder = Path(tempfile.mkdtemp(prefix="one-shape-"))
    for name in ("map.js", "chip.js", "app.css", "tokens.css"):
        shutil.copyfile(WEB / name, folder / name)
    (folder / "page.html").write_text(page, encoding="utf-8")
    out = subprocess.run(
        [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
         "--disable-extensions", f"--virtual-time-budget={budget_ms}",
         f"--user-data-dir={folder / 'profile'}", "--dump-dom", (folder / "page.html").as_uri()],
        capture_output=True, timeout=180)
    text = out.stdout.decode("utf-8", "replace")
    if 'id="out"' not in text:                                   # pragma: no cover
        raise AssertionError(f"Edge printed no page: {out.stderr[:400]!r}")
    said = text.split('<div id="out">')[1].split("</div>")[0]
    if said == "running":                                        # pragma: no cover
        raise AssertionError("the page never finished")
    return json.loads(said.replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))


#: A plain ground of 800 x 500 continent pixels in an 800 x 500 box: one
#: continent pixel is one screen pixel, so the places land where they are put.
def a_ground(places: list, you: dict | None) -> dict:
    return {
        "map": {"id": 1317, "name": "Dragonfall", "places": places, "pin": None, "you": you},
        "tiles": None,
        "picture": {"url": "", "words": "no picture", "file": "", "places": True,
                    "rect": {"left": 0, "top": 0, "right": 800, "bottom": 500}},
        "this_map": {"note": ""},
    }


PAGE = """<!doctype html><meta charset="utf-8">
<link rel="stylesheet" href="tokens.css"><link rel="stylesheet" href="app.css">
<style>#host { position: relative; width: 800px; height: 500px; overflow: hidden; }</style>
<div id="host"></div>
<div id="out">running</div>
<script src="chip.js"></script><script src="map.js"></script>
<script>
  var host = document.getElementById("host");
  var engine = new window.compassMap.Engine(host, { interactive: true });
  var PAYLOAD = __PAYLOAD__;
  function shown(el) { return !!el && el.style.visibility !== "hidden" && !el.hidden; }
  function labelOf(name) {
    return Array.prototype.filter.call(host.querySelectorAll(".maplabel, .mapsector"),
      function (el) { return el.textContent === name; })[0] || null;
  }
  var said = {};
  __SCRIPT__
</script>
"""


def page(payload: dict, script: str) -> str:
    return PAGE.replace("__PAYLOAD__", json.dumps(payload)).replace("__SCRIPT__", script)


THE_SHAPE = r"""
  engine.show(PAYLOAD);
  var you = host.querySelector(".mapyou"), tear = you.querySelector(".tear");
  var paths = tear.querySelectorAll("path");
  function styles(el) {
    var s = getComputedStyle(el);
    return { fill: s.fill, stroke: s.stroke, width: s.strokeWidth, order: s.paintOrder };
  }
  said.markup = you.outerHTML;
  said.svgs = you.querySelectorAll("svg").length;
  said.paths = paths.length;
  said.d = Array.prototype.map.call(paths, function (p) { return p.getAttribute("d"); });
  said.classes = Array.prototype.map.call(paths, function (p) { return p.getAttribute("class"); });
  said.edge = styles(paths[0]);
  said.body = styles(paths[1]);
  said.box = { width: you.getBoundingClientRect().width, height: you.getBoundingClientRect().height };
  said.ring = getComputedStyle(you, "::after").animationName;
  said.turns = {};
  said.drawn = {};
  [0, 90, 139, 225].forEach(function (angle) {
    engine.moveYou({ map_id: 1317, x: 400, y: 250, angle: angle, stale: false, name: "Babyrasta" });
    said.turns[angle] = tear.style.getPropertyValue("--turn");
    // What is really drawn: headless virtual time never advances a transition,
    // so it is cancelled and the end value read (the page glides for real).
    tear.style.transition = "none"; void tear.offsetWidth;
    var m = getComputedStyle(tear).transform.match(/matrix\(([^)]+)\)/);
    var p = m ? m[1].split(",").map(parseFloat) : [1, 0];
    said.drawn[angle] = (Math.round(Math.atan2(p[1], p[0]) * 180 / Math.PI) + 360) % 360;
    tear.style.transition = "";
  });
  var centre = you.getBoundingClientRect(), svg = tear.getBoundingClientRect();
  said.turns_about_its_middle = Math.abs(centre.left + centre.width / 2 - (svg.left + svg.width / 2)) < 0.01 &&
                                Math.abs(centre.top + centre.height / 2 - (svg.top + svg.height / 2)) < 0.01;
  // The short way round: from 350 to 10 is twenty degrees on, not 340 back.
  engine.moveYou({ map_id: 1317, x: 400, y: 250, angle: 350, stale: false, name: "Babyrasta" });
  engine.moveYou({ map_id: 1317, x: 400, y: 250, angle: 10, stale: false, name: "Babyrasta" });
  said.short_way = tear.style.getPropertyValue("--turn");
  engine.moveYou({ map_id: 1317, x: 400, y: 250, angle: 10, stale: true, name: "Babyrasta" });
  said.stale = { cls: you.className, fill: styles(paths[1]).fill, edge_fill: styles(paths[0]).fill,
                 ring: getComputedStyle(you, "::after").animationName, turn: tear.style.getPropertyValue("--turn") };
  engine.moveYou({ map_id: 1317, x: 400, y: 250, angle: null, stale: false, name: "Babyrasta" });
  said.plain = { cls: you.className, d: Array.prototype.map.call(tear.querySelectorAll("path"),
                 function (p) { return p.getAttribute("d"); }), fill: styles(paths[1]).fill };
  said.name = host.querySelector(".mapyouname").textContent;
  said.tip_nodes = host.querySelectorAll(".mapyoutip").length;
  document.getElementById("out").textContent = JSON.stringify(said);
"""


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class OneShapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        you = {"x": 400, "y": 250, "name": "Babyrasta", "angle": 139, "stale": False, "map_id": 1317}
        cls.said = run_page(page(a_ground([], you), THE_SHAPE))

    def test_one_svg_in_the_marks_own_node_one_path_drawn_twice(self) -> None:
        self.assertEqual(1, self.said["svgs"])
        self.assertEqual(2, self.said["paths"])
        self.assertEqual([TEAR, TEAR], self.said["d"])
        self.assertEqual(["edge", "body"], self.said["classes"])
        self.assertEqual(0, self.said["tip_nodes"], "the tip that was a second thing is gone")
        self.assertIn('viewBox="-24 -24 48 48"', self.said["markup"])

    def test_the_colours_are_the_tokens_the_body_is_10_px(self) -> None:
        # --map-you #ff4fd8, --map-you-rim #ffffff, --map-mark-edge #0d1116.
        self.assertEqual({"fill": "rgb(255, 79, 216)", "stroke": "rgb(255, 255, 255)", "width": "4px",
                          "order": "stroke"}, self.said["body"])
        self.assertEqual({"fill": "rgb(255, 79, 216)", "stroke": "rgb(13, 17, 22)", "width": "6px",
                          "order": "stroke"}, self.said["edge"])
        self.assertEqual({"width": 10, "height": 10}, self.said["box"])
        self.assertEqual("mapyoupulse", self.said["ring"], "the pulse ring as today")

    def test_it_turns_by_the_facing_the_short_way_round(self) -> None:
        self.assertEqual({"0": "0.0deg", "90": "90.0deg", "139": "139.0deg", "225": "225.0deg"}, self.said["turns"])
        self.assertEqual({"0": 0, "90": 90, "139": 139, "225": 225}, self.said["drawn"], "what is really drawn")
        self.assertTrue(self.said["turns_about_its_middle"])
        self.assertEqual("370.0deg", self.said["short_way"])

    def test_stale_is_grey_without_a_pulse_and_keeps_its_direction(self) -> None:
        stale = self.said["stale"]
        self.assertIn("stale", stale["cls"].split())
        self.assertEqual("rgb(152, 164, 177)", stale["fill"])           # --map-you-stale #98a4b1
        self.assertEqual("rgb(152, 164, 177)", stale["edge_fill"])
        self.assertEqual("none", stale["ring"])
        self.assertEqual("370.0deg", stale["turn"])

    def test_no_facing_is_the_plain_disc(self) -> None:
        plain = self.said["plain"]
        self.assertIn("plain", plain["cls"].split())
        self.assertEqual([DISC, DISC], plain["d"])
        self.assertEqual("rgb(255, 79, 216)", plain["fill"])
        self.assertEqual("Babyrasta", self.said["name"])


THE_NAMES = """
  engine.show(PAYLOAD);
  function look() {
    var out = {};
    Array.prototype.forEach.call(host.querySelectorAll(".maplabel, .mapsector"), function (el) {
      out[el.textContent] = shown(el);
    });
    return out;
  }
  said.opening = look();
  var hb = host.getBoundingClientRect();
  var cut = labelOf("Cut Off Waypoint");
  said.cut_box = cut ? { right: cut.getBoundingClientRect().right, edge: hb.right } : null;
  // A drag to the left brings the cut-off name inside: it comes back.
  host.dispatchEvent(new MouseEvent("mousedown", { clientX: 400, clientY: 250, bubbles: true }));
  window.dispatchEvent(new MouseEvent("mousemove", { clientX: 300, clientY: 250, bubbles: true }));
  window.dispatchEvent(new MouseEvent("mouseup", { clientX: 300, clientY: 250, bubbles: true }));
  said.after_drag = look();
  said.after_drag_cut_right = cut ? cut.getBoundingClientRect().right : null;
  document.getElementById("out").textContent = JSON.stringify(said);
"""


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class WhatIsLeftOfNamesTests(unittest.TestCase):
    """5c: a name never runs under another mark's icon box, one that would
    cross the map's edge is hidden whole and comes back on a drag, and an
    emergency waypoint loses the room to a plain one however near him it is."""

    @classmethod
    def setUpClass(cls) -> None:
        you = {"x": 400, "y": 250, "name": "Babyrasta", "angle": 0, "stale": False, "map_id": 1317}
        places = [
            # Its name runs to the right from x 306; a landmark's 4 px dot sits at
            # x 340 in the name's own line: the name is hidden for it.
            {"kind": "waypoint", "name": "Alpha Waypoint", "x": 300, "y": 120, "chat_link": "[&BAAAAAA=]"},
            {"kind": "landmark", "name": "A Tower", "x": 340, "y": 118},
            # Nothing near it: shown.
            {"kind": "waypoint", "name": "Clear Waypoint", "x": 100, "y": 400, "chat_link": "[&BAEAAAA=]"},
            # Its name would run past the right edge of the box: hidden whole.
            {"kind": "waypoint", "name": "Cut Off Waypoint", "x": 760, "y": 300, "chat_link": "[&BAIAAAA=]"},
            # The emergency one is nearer him, and still loses the room.
            {"kind": "waypoint", "name": "Overlook Emergency Waypoint A", "x": 420, "y": 262, "chat_link": "[&BAMAAAA=]"},
            {"kind": "waypoint", "name": "Overlook Waypoint", "x": 420, "y": 272, "chat_link": "[&BAQAAAA=]"},
        ]
        cls.said = run_page(page(a_ground(places, you), THE_NAMES))

    def test_a_name_never_runs_under_another_marks_box(self) -> None:
        self.assertFalse(self.said["opening"]["Alpha Waypoint"], self.said["opening"])
        self.assertTrue(self.said["opening"]["Clear Waypoint"])

    def test_a_name_that_would_cross_the_edge_is_hidden_and_comes_back_on_a_drag(self) -> None:
        self.assertGreater(self.said["cut_box"]["right"], self.said["cut_box"]["edge"], "it really would be cut")
        self.assertFalse(self.said["opening"]["Cut Off Waypoint"])
        self.assertLess(self.said["after_drag_cut_right"], self.said["cut_box"]["edge"])
        self.assertTrue(self.said["after_drag"]["Cut Off Waypoint"])

    def test_an_emergency_waypoint_loses_the_room_to_a_plain_one(self) -> None:
        self.assertTrue(self.said["opening"]["Overlook Waypoint"])
        self.assertFalse(self.said["opening"]["Overlook Emergency Waypoint A"])


class TheSmallMapZoomsTests(unittest.TestCase):
    """5b: the Command Center's panel is built by the one engine with the wheel
    and the drag on, as the map window is; nothing is copied."""

    def test_the_panel_is_interactive_like_the_window(self) -> None:
        source = (WEB / "map.js").read_text(encoding="utf-8")
        self.assertIn("state.engine = new Engine(host, { interactive: true, stopNumbers: false,", source)
        self.assertNotIn("interactive: false", source)
        self.assertEqual(1, source.count("Engine.prototype.listen = function"), "one engine, one listener")
        window = (WEB / "mapwindow.js").read_text(encoding="utf-8")
        self.assertIn("new window.compassMap.Engine(host, { interactive: true })", window)

    def test_the_tip_is_gone_from_every_file(self) -> None:
        for path in WEB.iterdir():
            if path.suffix in (".js", ".css", ".html"):
                self.assertNotIn("mapyoutip", path.read_text(encoding="utf-8"), path.name)


class NamesAreTrimmedWhereTheyAreReadTests(unittest.TestCase):
    """5c: in WvW the game fills a colour in before " Hill Waypoint", and the
    reference keeps the space; the reader takes it off."""

    def test_a_place_and_a_sector_lose_their_leading_space(self) -> None:
        raw = {"points_of_interest": {"1": {"name": " Hill Waypoint", "type": "waypoint", "coord": [10, 20]},
                                      "2": {"name": " Keep", "type": "landmark", "coord": [30, 40]}},
               "sectors": {"3": {"name": " Hill", "coord": [50, 60]}},
               "adventures": [{"name": " A Race ", "coord": [1, 2]}]}
        names = {place.kind: place.name for place in _places_of(raw)}
        self.assertEqual({"waypoint": "Hill Waypoint", "landmark": "Keep", "sector": "Hill", "adventure": "A Race"},
                         names)

    def test_a_map_name_too(self) -> None:
        from tests.test_map_places import a_folder

        folder = a_folder({"id": 95, "name": " Alpine Borderlands", "default_floor": 1,
                           "continent_rect": [[0, 0], [1000, 1000]], "map_rect": [[0, 0], [1000, 1000]],
                           "points_of_interest": {"1": {"name": " Hill Waypoint", "type": "waypoint",
                                                        "coord": [10, 20]}}})
        maps_on_disk.cache_clear()
        map_names.cache_clear()
        self.assertEqual("Alpine Borderlands", maps_on_disk(str(folder))[95].name)
        self.assertEqual("Alpine Borderlands", map_names(str(folder))[95])
        self.assertEqual(["Hill Waypoint"], [p.name for p in maps_on_disk(str(folder))[95].places])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
