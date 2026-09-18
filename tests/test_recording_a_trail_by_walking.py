"""(block 8, section 3) Recording a trail by walking it.

The window reads his position from the game once a second, on the PC the game
runs on.  While a trail is being recorded, a point is kept every time he has
moved at least four continent pixels from the last one - about a hundred game
units - so a character standing still adds nothing at all.

A jump of more than three hundred pixels between two readings is a waypoint or a
portal, and a change of map is a change of map: either ends the recording, with
the words that say why.  A trail is one walk on one map.

What has been walked is written every thirty seconds as well as at Stop, so a
window that is closed loses at most half a minute.

A fake position reader here: fifty readings, two stretches standing still, and
one waypoint jump.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compass.screens import map as screen

from tests.test_drawing_a_trail_by_clicking import PAYLOAD
from tests.test_the_map_engine_redraws import WEB, edge

#: Fifty readings, one a second.  He walks north-east ten continent pixels a
#: second, stands still for eight of them twice, and takes a waypoint once - and
#: goes on walking after it, which must be recorded nowhere.
def a_walk() -> list[dict]:
    readings: list[dict] = []
    x, y = 38000.0, 29000.0
    for i in range(50):
        if 10 <= i < 18 or 30 <= i < 38:         # two stretches standing still
            pass
        elif i == 39:                            # a waypoint: 500 pixels in one second
            x, y = x + 400.0, y + 300.0
        else:
            x, y = x + 8.0, y + 6.0              # 10 pixels a second
        readings.append({"x": x, "y": y, "name": "Babyrasta", "stale": False})
    return readings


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
  <span id="trail-length"></span>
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
  window.fetch = function (path, options) {
    var body = JSON.parse((options && options.body) || "{}");
    sent.push({ path: path, at: clock, points: (body.points || []).length,
                made_by: body.made_by, name: body.name, stops: (body.stops || []).length });
    return Promise.resolve({ json: function () {
      return Promise.resolve({ ok: true, id: "walked-1", name: body.name }); } });
  };
  // The clock the 30-second write is measured on: one second a reading.
  var clock = 0;
  Date.now = function () { return clock; };

  var host = document.getElementById("host");
  var engine = new window.compassMap.Engine(host, { interactive: true });
  var base = __DATA__;
  base.trails.can_record = true;
  base.trails.why_not_record = "";
  engine.show(base);
  window.compassTrails.show(base, engine, function () {});

  function read(position, mapId) {
    var payload = JSON.parse(JSON.stringify(base));
    payload.map.id = mapId;
    payload.map.you = position;
    window.compassTrails.show(payload, engine, function () {});
  }

  var walk = __WALK__;
  var steps = {};
  document.getElementById("trail-name").value = "The ore round";
  document.getElementById("trail-record").click();
  steps.started = { label: document.getElementById("trail-record").textContent };

  walk.forEach(function (position, i) {
    clock = (i + 1) * 1000;
    read(position, 1271);
    if (i === 5) {
      steps.after_six = points();
    }
    if (i === 17) { steps.after_the_first_stand = points(); }
    if (i === 38) { steps.before_the_waypoint = points(); }
    if (i === 39) { steps.after_the_waypoint = points(); }
  });
  steps.at_the_end = points();
  steps.hint = document.getElementById("trail-hint").textContent;
  steps.label = document.getElementById("trail-record").textContent;
  steps.sent = sent;

  function points() {
    var made = window.compassTrails.making();
    return { points: made ? made.points.length : 0,
             recording: document.getElementById("trail-record").classList.contains("on") };
  }
  document.getElementById("out").textContent = JSON.stringify(steps);
</script>
"""


class RecordingAWalkTests(unittest.TestCase):

    @unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
    def test_fifty_readings_two_stands_and_one_waypoint(self) -> None:
        found = edge()
        if found is None:                                  # pragma: no cover - a PC without Edge
            self.skipTest("Microsoft Edge is not installed here, so the page cannot be driven")
        folder = Path(tempfile.mkdtemp(prefix="trail-walk-"))
        for name in ("map.js", "trails.js"):
            shutil.copyfile(WEB / name, folder / name)
        page = PAGE.replace("__DATA__", json.dumps(PAYLOAD)).replace("__WALK__", json.dumps(a_walk()))
        (folder / "page.html").write_text(page, encoding="utf-8")
        out = subprocess.run(
            [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
             "--disable-extensions", "--virtual-time-budget=8000",
             f"--user-data-dir={folder / 'profile'}", "--dump-dom",
             (folder / "page.html").as_uri()],
            capture_output=True, timeout=180)
        text = out.stdout.decode("utf-8", "replace")
        self.assertIn('id="out"', text,
                      f"Edge printed no page: {out.stderr.decode('utf-8', 'replace')[:400]}")
        said = text.split('<div id="out">')[1].split("</div>")[0]
        self.assertNotEqual("running", said, "the page never finished")
        steps = json.loads(said.replace("&quot;", '"').replace("&amp;", "&")
                           .replace("&lt;", "<").replace("&gt;", ">"))
        self.said = steps                                  # for the report

        self.assertEqual("Stop", steps["started"]["label"], "Record becomes Stop while it records")

        # Six readings, six points: ten pixels a second is more than four.
        self.assertEqual(6, steps["after_six"]["points"])
        # Readings 11 to 18 are a character standing still: they add nothing.
        self.assertEqual(10, steps["after_the_first_stand"]["points"],
                         "a standing character adds no point at all")
        self.assertEqual(23, steps["before_the_waypoint"]["points"],
                         "ten walked, eight stood, twelve walked, eight stood, one walked")

        # The waypoint ends it, with the words that say why.
        self.assertEqual(23, steps["after_the_waypoint"]["points"],
                         "the jump itself is never kept as a step of the walk")
        self.assertFalse(steps["after_the_waypoint"]["recording"], "the recording is over")
        self.assertEqual(23, steps["at_the_end"]["points"],
                         "and the ten readings after the jump are recorded nowhere")
        self.assertEqual(screen.LEFT_THE_MAP, steps["hint"])
        self.assertEqual("Record a trail", steps["label"])

        writes = [w for w in steps["sent"] if w["path"] == "/api/trails"]
        self.assertGreaterEqual(len(writes), 2,
                                "written while he walks, and again when it ends")
        # The 30-second write: the first one lands at 30 seconds, not at the end.
        self.assertEqual(30000, writes[0]["at"], "written down at the thirty-second mark")
        self.assertEqual(22, writes[0]["points"], "what had been walked by then")
        self.assertEqual("walked", writes[0]["made_by"])
        self.assertEqual("The ore round", writes[0]["name"], "named from the box")
        self.assertEqual(23, writes[-1]["points"], "and the whole walk when it ends")

    @unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
    def test_a_change_of_map_ends_it_the_same_way(self) -> None:
        found = edge()
        if found is None:                                  # pragma: no cover
            self.skipTest("Microsoft Edge is not installed here")
        folder = Path(tempfile.mkdtemp(prefix="trail-walk-map-"))
        for name in ("map.js", "trails.js"):
            shutil.copyfile(WEB / name, folder / name)
        walk = a_walk()[:10]
        page = PAGE.replace("__DATA__", json.dumps(PAYLOAD)).replace("__WALK__", json.dumps(walk))
        # The tenth reading is on another map.
        page = page.replace("read(position, 1271);",
                            "read(position, i === 9 ? 15 : 1271);")
        page = page.replace("if (i === 17) { steps.after_the_first_stand = points(); }",
                            "if (i === 8) { steps.before_the_other_map = points(); }")
        page = page.replace("if (i === 38) { steps.before_the_waypoint = points(); }",
                            "if (i === 9) { steps.on_the_other_map = points(); }")
        page = page.replace("if (i === 39) { steps.after_the_waypoint = points(); }", "")
        (folder / "page.html").write_text(page, encoding="utf-8")
        out = subprocess.run(
            [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
             "--disable-extensions", "--virtual-time-budget=8000",
             f"--user-data-dir={folder / 'profile'}", "--dump-dom",
             (folder / "page.html").as_uri()],
            capture_output=True, timeout=180)
        text = out.stdout.decode("utf-8", "replace")
        said = text.split('<div id="out">')[1].split("</div>")[0]
        steps = json.loads(said.replace("&quot;", '"').replace("&amp;", "&"))
        self.assertTrue(steps["before_the_other_map"]["recording"])
        self.assertFalse(steps["on_the_other_map"]["recording"],
                         "a trail is one walk on one map")
        self.assertEqual(screen.LEFT_THE_MAP, steps["hint"])


class WhatItSaysAndWhenTests(unittest.TestCase):

    def test_the_words_that_end_it_are_the_block_s(self) -> None:
        self.assertEqual("recording stopped: you left the trail's map", screen.LEFT_THE_MAP)

    def test_and_the_reason_it_cannot_be_pressed_on_a_pc_that_is_not_playing(self) -> None:
        self.assertEqual("the game is not running on this PC", screen.NOT_PLAYING_HERE)
        card = screen.trails_card([], playing_here=False)
        self.assertFalse(card["can_record"])
        self.assertEqual(screen.NOT_PLAYING_HERE, card["why_not_record"])
        self.assertTrue(screen.trails_card([], playing_here=True)["can_record"])

    def test_the_window_greys_it_rather_than_hiding_it(self) -> None:
        said = (WEB / "trails.js").read_text(encoding="utf-8")
        self.assertIn('at("trail-record").disabled = !said.can_record', said)
        self.assertIn('at("trail-record").title = said.why_not_record', said)

    def test_the_card_knows_whether_the_game_is_running_here(self) -> None:
        """Only the PC the game runs on can record: the position is read there."""
        said = (Path(__file__).resolve().parent.parent / "compass" / "server.py").read_text(
            encoding="utf-8")
        at = said.index("def trails_card(self, found")
        body = said[at:said.index("\n    def ", at + 10)]
        self.assertIn("playing_here=self.from_the_game() is not None", body)

    def test_the_distances_are_the_block_s(self) -> None:
        said = (WEB / "trails.js").read_text(encoding="utf-8")
        self.assertIn("var MOVED = 4, JUMPED = 300;", said)
        self.assertIn("var WRITE_EVERY_MS = 30000;", said)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
