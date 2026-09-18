"""(block 8, section 2) Drawing a trail by clicking, driven in headless Edge.

The real engine and the real toolbar: six clicks on the map become six points,
two of them are marked as stops and named, Undo takes one back, Reverse turns
the order round, Loop closes it, and Save sends the trail the window would save.

The map still drags and wheel-zooms while he draws, so a drag must not leave a
point behind - that is driven here too.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_the_map_engine_redraws import WEB, edge
import sys

#: Sandswept Isles, with a rectangle and four tiles like any other zone.
A_TILE = ("data:image/png;base64,"
          "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
SANDSWEPT = 1271
PAYLOAD = {
    "map": {"id": SANDSWEPT, "name": "Sandswept Isles", "places": [], "you": None, "pin": None},
    "this_map": {"name": "Sandswept Isles", "note": ""},
    "tiles": {"rect": {"left": 0, "top": 0, "right": 2048, "bottom": 2048},
              "covered": {"left": 0, "top": 0, "right": 2048, "bottom": 2048},
              "size": 1024,
              "tiles": [{"x": x, "y": y, "left": x * 1024, "top": y * 1024, "url": A_TILE}
                        for y in (0, 1) for x in (0, 1)]},
    "picture": None,
    "trails": {
        "title": "Trails", "rows": [], "empty": "No trail on this map yet.",
        "colours": ["teal", "amber", "green", "violet", "rose"],
        "can_record": False, "why_not_record": "the game is not running on this PC",
        "source": "yours",
        "words": {"draw": "Draw a trail", "record": "Record a trail", "undo": "Undo",
                  "reverse": "Reverse", "loop": "Loop", "numbers": "Numbers",
                  "erase": "Erase", "save": "Save", "mark": "Mark a stop",
                  "name": "name this trail", "hint": "click to add a point · double-click to finish",
                  "stop": "Stop", "recording_hint": "recording as you walk · Stop when you are done",
                  "stop_name": "what is here", "stop_note": "anything worth remembering",
                  "left_the_map": "recording stopped: you left the trail's map",
                  "delete_asks": "delete {name}? it cannot be undone"},
    },
}

PAGE = """<!doctype html><meta charset="utf-8">
<style>
  body { margin: 0; }
  #host { position: relative; width: 1024px; height: 512px; }
  [hidden] { display: none; }
</style>
<div class="trailbar" id="trail-bar">
  <button type="button" id="trail-draw"></button>
  <button type="button" id="trail-record"></button>
  <button type="button" id="trail-mark" hidden></button>
  <button type="button" id="trail-undo"></button>
  <button type="button" id="trail-reverse"></button>
  <button type="button" id="trail-loop"></button>
  <button type="button" id="trail-numbers"></button>
  <button type="button" id="trail-erase"></button>
  <input id="trail-name">
  <button type="button" id="trail-save"></button>
  <span id="trail-hint"></span>
</div>
<div id="trail-stop-box" hidden>
  <input id="trail-stop-name">
  <input id="trail-stop-note">
</div>
<div id="host"></div>
<div id="out">running</div>
<script src="map.js"></script>
<script src="trails.js"></script>
<script>
  var sent = [];
  // The window's own door, answered here so nothing is served: what the page
  // would POST is what the trail is.
  window.fetch = function (path, options) {
    sent.push({ path: path, body: JSON.parse((options && options.body) || "{}") });
    return Promise.resolve({ json: function () { return Promise.resolve({ ok: true, id: "abc123" }); } });
  };

  var host = document.getElementById("host");
  var engine = new window.compassMap.Engine(host, { interactive: true });
  engine.show(__DATA__);
  window.compassTrails.show(__DATA__, engine, function () {});

  function press(id) { document.getElementById(id).click(); }
  function type(id, text) { document.getElementById(id).value = text; }
  function enter(id) {
    document.getElementById(id).dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
  }
  // A click on the map: down and up in the same place.  A drag is down, move,
  // up somewhere else - and must leave no point behind.
  function clickAt(x, y) {
    var box = host.getBoundingClientRect();
    host.dispatchEvent(new MouseEvent("mousedown", { clientX: box.left + x, clientY: box.top + y,
                                                     bubbles: true }));
    window.dispatchEvent(new MouseEvent("mouseup", { clientX: box.left + x, clientY: box.top + y,
                                                     bubbles: true }));
  }
  function dragFrom(x, y, toX, toY) {
    var box = host.getBoundingClientRect();
    host.dispatchEvent(new MouseEvent("mousedown", { clientX: box.left + x, clientY: box.top + y,
                                                     bubbles: true }));
    window.dispatchEvent(new MouseEvent("mousemove", { clientX: box.left + toX, clientY: box.top + toY,
                                                       bubbles: true }));
    window.dispatchEvent(new MouseEvent("mouseup", { clientX: box.left + toX, clientY: box.top + toY,
                                                     bubbles: true }));
  }
  function look() {
    var made = window.compassTrails.making();
    return { points: made ? made.points.length : 0,
             stops: made ? made.stops.slice() : [],
             loop: made ? !!made.loop : null,
             numbers: made ? !!made.numbers : null,
             drawn: document.querySelectorAll("#host .maptrails .maptrail").length,
             chevrons: document.querySelectorAll("#host .maptrails .trailchevron").length,
             starts: document.querySelectorAll("#host .maptrails .trailstart").length,
             ends: document.querySelectorAll("#host .maptrails .trailend").length,
             discs: document.querySelectorAll("#host .maptrails .trailstop").length,
             hint: document.getElementById("trail-hint").textContent };
  }

  var steps = {};
  press("trail-draw");
  steps.drawing = look();
  // Six points.
  [[100, 100], [200, 120], [300, 100], [400, 160], [500, 140], [600, 200]]
    .forEach(function (p) { clickAt(p[0], p[1]); });
  steps.six = look();
  // Two stops, each named, on points that are already there.
  press("trail-mark");
  clickAt(200, 120);
  type("trail-stop-name", "The rich vein");
  type("trail-stop-note", "up the ramp");
  enter("trail-stop-note");
  steps.one_stop = look();
  press("trail-mark");
  clickAt(500, 140);
  type("trail-stop-name", "Back to the waypoint");
  enter("trail-stop-name");
  steps.two_stops = look();
  // A drag moves the map and leaves nothing behind - and back again, so what is
  // saved below is the line where he drew it.
  dragFrom(700, 300, 760, 340);
  steps.after_a_drag = look();
  dragFrom(760, 340, 700, 300);
  // The chevrons keep their spacing on SCREEN, so zooming in shows more of them
  // rather than bigger ones (block 8, section 4).
  steps.at_fit = look();
  function wheelIn() {
    host.dispatchEvent(new WheelEvent("wheel", { deltaY: -100, clientX: 300, clientY: 200,
                                                 bubbles: true, cancelable: true }));
  }
  wheelIn(); wheelIn();
  steps.zoomed_in = look();
  press("trail-undo");
  steps.undone = look();
  press("trail-reverse");
  steps.reversed = look();
  press("trail-loop");
  steps.looped = look();
  type("trail-name", "Ore run");
  press("trail-save");
  steps.sent = sent;
  document.getElementById("out").textContent = JSON.stringify(steps);
</script>
"""


class DrawingATrailTests(unittest.TestCase):

    @unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
    def test_six_clicks_two_stops_undo_reverse_loop_and_save(self) -> None:
        found = edge()
        if found is None:                                  # pragma: no cover - a PC without Edge
            self.skipTest("Microsoft Edge is not installed here, so the page cannot be driven")
        folder = Path(tempfile.mkdtemp(prefix="trail-draw-"))
        for name in ("map.js", "trails.js"):
            shutil.copyfile(WEB / name, folder / name)
        (folder / "page.html").write_text(PAGE.replace("__DATA__", json.dumps(PAYLOAD)),
                                          encoding="utf-8")
        out = subprocess.run(
            [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
             "--disable-extensions", "--virtual-time-budget=8000",
             f"--user-data-dir={folder / 'profile'}", "--dump-dom",
             (folder / "page.html").as_uri()],
            capture_output=True, timeout=180)
        # Decoded as UTF-8 by name: the words carry a middle dot, and the console's
        # own code page turns it into a question mark.
        page = out.stdout.decode("utf-8", "replace")
        self.assertIn('id="out"', page,
                      f"Edge printed no page: {out.stderr.decode('utf-8', 'replace')[:400]}")
        said = page.split('<div id="out">')[1].split("</div>")[0]
        self.assertNotEqual("running", said, "the page never finished")
        steps = json.loads(said.replace("&quot;", '"').replace("&amp;", "&")
                           .replace("&lt;", "<").replace("&gt;", ">"))
        self.said = steps                                  # for the report

        self.assertEqual("click to add a point · double-click to finish", steps["drawing"]["hint"])

        six = steps["six"]
        self.assertEqual(6, six["points"], "six clicks, six points")
        self.assertEqual(1, six["drawn"], "one trail is drawn under his hand")
        self.assertEqual(1, six["starts"], "a ring where it starts")
        self.assertEqual(1, six["ends"], "a dot where it ends")
        self.assertGreater(six["chevrons"], 0, "chevrons say which way it is walked")

        self.assertEqual([{"at": 1, "name": "The rich vein", "note": "up the ramp"}],
                         steps["one_stop"]["stops"])
        self.assertEqual(6, steps["one_stop"]["points"],
                         "a stop on a point that is already there adds no point")
        self.assertEqual(2, len(steps["two_stops"]["stops"]))
        self.assertEqual({"at": 4, "name": "Back to the waypoint", "note": ""},
                         steps["two_stops"]["stops"][1])
        self.assertEqual(2, steps["two_stops"]["discs"], "each stop carries its number")

        self.assertEqual(6, steps["after_a_drag"]["points"],
                         "a drag moves the map and leaves no point behind")
        self.assertEqual(2, len(steps["after_a_drag"]["stops"]))

        # Section 4: the chevrons are spaced in screen pixels, so zooming in puts
        # more of them on the same line rather than making them bigger.
        self.assertGreater(steps["zoomed_in"]["chevrons"], steps["at_fit"]["chevrons"],
                           "more chevrons when he zooms in, not bigger ones")

        self.assertEqual(5, steps["undone"]["points"], "Undo takes the last point back")
        self.assertEqual(2, len(steps["undone"]["stops"]), "and leaves the stops that remain")

        # Reversed: the stops keep the points they were on, counted from the
        # other end - 1 and 4 of six points become 3 and 0 of five.
        self.assertEqual([0, 3], [s["at"] for s in steps["reversed"]["stops"]])
        self.assertEqual("Back to the waypoint", steps["reversed"]["stops"][0]["name"])

        self.assertTrue(steps["looped"]["loop"])

        sent = steps["sent"]
        self.assertEqual(1, len(sent), "Save sends it once")
        self.assertEqual("/api/trails", sent[0]["path"])
        trail = sent[0]["body"]
        self.assertEqual(SANDSWEPT, trail["map_id"])
        self.assertEqual("Ore run", trail["name"])
        self.assertEqual(5, len(trail["points"]))
        self.assertEqual([0, 3], [s["at"] for s in trail["stops"]])
        self.assertTrue(trail["loop"])
        self.assertTrue(trail["numbers"])
        self.assertEqual("clicked", trail["made_by"])
        self.assertEqual("teal", trail["colour"], "the mockup's colour, by default")


class TheToolbarIsTheBoardsTests(unittest.TestCase):
    """These controls and no others, and the words are the design session's."""

    def test_the_toolbar_carries_exactly_the_words_the_block_names(self) -> None:
        from compass.screens import map as screen

        self.assertEqual(
            ["Draw a trail", "Record a trail", "Undo", "Reverse", "Loop", "Numbers", "Erase",
             "Save", "Mark a stop"],
            [screen.DRAW, screen.RECORD, screen.UNDO, screen.REVERSE, screen.LOOP,
             screen.NUMBERS, screen.ERASE, screen.SAVE, screen.MARK_A_STOP])

    def test_and_the_page_has_a_control_for_each_and_nothing_else(self) -> None:
        html = (WEB / "map.html").read_text(encoding="utf-8")
        bar = html.split('id="trail-bar"')[1].split("</div>")[0]
        ids = sorted(part.split('id="')[1].split('"')[0] for part in bar.split("<")
                     if part.startswith(("button", "input")) and 'id="' in part)
        self.assertEqual(["trail-draw", "trail-erase", "trail-loop", "trail-mark", "trail-name",
                          "trail-numbers", "trail-record", "trail-reverse", "trail-save",
                          "trail-undo"], ids,
                         "these controls and no others (the hint beside them is not one)")

    def test_no_word_of_the_toolbar_is_written_in_the_page(self) -> None:
        """Every one of them comes down in the payload."""
        said = (WEB / "trails.js").read_text(encoding="utf-8")
        for word in ("Draw a trail", "Record a trail", "Mark a stop", "Undo", "Reverse", "Erase"):
            self.assertNotIn(word, said, f"{word!r} must come from the payload")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
