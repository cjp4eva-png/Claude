"""The field-of-view fan on the map (block 26, section 6; list item 102).

His decisions: the fan points the way the CHARACTER faces (23 September, "it just makes
it easier for me to see which way the character is facing"); its width is the game's
own - his camera's vertical field of view from the shared block, widened by the shape
of the game's window: 2 * atan(tan(fov / 2) * width / height), 16:9 where the window is
not found, and said so.  For his 1.222 at 16:9 that is 102.5 degrees.  A soft wash in
the mark's own rim colour, fading out at 15 % of the map's width; no fan without a
facing or without a field of view.

Block 31, section 3 (his pick of 28 September, "i want fan E"): 8 % of the map's width,
the wash in the mark's own colour (--map-you) from 0.8 at the mark to 0.15 at the edge,
and a 1.5 px line of the same colour round it.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.maps.position import ASPECT_ASSUMED, NEW_FIELDS, Position, fan_degrees
from tests.page_files import WEB


class TheArithmeticTests(unittest.TestCase):
    def test_his_camera_at_sixteen_by_nine(self) -> None:
        self.assertEqual((102.5, ASPECT_ASSUMED), fan_degrees(SimpleNamespace(fov=1.222, width=None, height=None)))
        self.assertAlmostEqual(102.46, math.degrees(2 * math.atan(math.tan(0.611) * 16 / 9)), places=2)

    def test_the_game_windows_own_shape(self) -> None:
        self.assertEqual((102.5, ""), fan_degrees(SimpleNamespace(fov=1.222, width=2560, height=1440)))
        self.assertEqual((118.3, ""), fan_degrees(SimpleNamespace(fov=1.222, width=3440, height=1440)))
        self.assertEqual((70.0, ""), fan_degrees(SimpleNamespace(fov=1.222, width=1024, height=1024)),
                         "a square window: the vertical angle itself")

    def test_no_field_of_view_no_fan(self) -> None:
        self.assertEqual((None, ""), fan_degrees(SimpleNamespace(fov=None, width=1920, height=1080)))
        self.assertEqual((None, ""), fan_degrees(None))

    def test_the_packet_carries_the_windows_size_every_row_whole(self) -> None:
        self.assertIn("width", NEW_FIELDS)
        self.assertIn("height", NEW_FIELDS)
        said = Position.from_payload({"machine": "CHINO-DESKTOP", "character": "Remamis", "map_id": 15,
                                      "x": 1.0, "y": 2.0, "z": 3.0, "fov": 1.222, "width": 2560, "height": 1440})
        self.assertEqual((2560, 1440), (said.width, said.height))
        self.assertIn("width", said.payload())

    def test_the_dot_carries_the_fan_only_with_a_facing(self) -> None:
        from unittest import mock

        from compass.screens.map import position_card

        found = SimpleNamespace(id=15, name="Queensdale")
        now = _dt.datetime(2026, 9, 26, 20, 0, tzinfo=_dt.timezone.utc)
        position = SimpleNamespace(character="Remamis", machine="CHINO-DESKTOP", map_id=15, fov=1.222,
                                   width=None, height=None, facing=(0.0, 1.0), source="compass",
                                   seconds_since=lambda now: 1.0, on=lambda found: (5000.0, 5000.0),
                                   arrived_at=now.isoformat())
        with mock.patch("compass.maps.position.facing_angle", return_value=90.0),                 mock.patch("compass.maps.position.from_words", return_value=""):
            dot = position_card(position, found, now)["dot"]
        self.assertEqual((90.0, 102.5, ASPECT_ASSUMED, 1.222), (dot["angle"], dot["fan"], dot["fan_note"], dot["fov"]))
        with mock.patch("compass.maps.position.facing_angle", return_value=None),                 mock.patch("compass.maps.position.from_words", return_value=""):
            plain = position_card(position, found, now)["dot"]
        self.assertNotIn("angle", plain)
        self.assertNotIn("fan", plain)

    def test_the_light_read_says_it(self) -> None:
        from compass.server import AppState

        for key in ("fov", "fan", "fan_note"):
            self.assertIn(key, AppState.YOU_KEYS)


PAGE = """<!doctype html><meta charset="utf-8">
<style>#host { position: relative; width: 400px; height: 320px; }</style>
<link rel="stylesheet" href="tokens.css"><link rel="stylesheet" href="app.css">
<div id="host"></div>
<div id="out">running</div>
<script src="chip.js"></script>
<script src="map.js"></script>
<script>
  var WHOLE = __WHOLE__;
  var engine = new window.compassMap.Engine(document.getElementById("host"), {});
  engine.show(WHOLE);
  var result = {};
  function look(name) {
    var fan = document.querySelector("#host .mapfan");
    var path = fan ? fan.querySelector("path") : null;
    var stops = fan ? fan.querySelectorAll("stop") : [];
    var stop = stops.length ? stops[0] : null;
    result[name] = { fan: !!fan, shown: !!fan && fan.style.display !== "none", degrees: fan ? fan.dataset.fan : "",
                     d: path ? path.getAttribute("d") : "", transform: fan ? fan.style.transform : "",
                     note: fan ? (fan.getAttribute("data-note") || "") : "",
                     wash: stop ? stop.getAttribute("style") : "",
                     edge: stops.length > 1 ? stops[1].getAttribute("style") : "",
                     line: path ? (path.getAttribute("style") || "") : "",
                     under: !!fan && !!fan.nextElementSibling && fan.compareDocumentPosition(
                       document.querySelector("#host .mapyou")) === 4,
                     plain: document.querySelector("#host .mapyou").classList.contains("plain") };
  }
  engine.moveYou({ map_id: 15, x: 256, y: 256, angle: 90, stale: false, name: "Remamis", fan: 102.5,
                   fan_note: "aspect assumed 16:9", fov: 1.222 });
  look("east");
  engine.moveYou({ map_id: 15, x: 256, y: 256, angle: null, stale: false, name: "Remamis", fan: null });
  look("no_angle");
  engine.moveYou({ map_id: 15, x: 256, y: 256, angle: 45, stale: false, name: "Remamis", fan: null });
  look("no_fov");
  document.getElementById("out").textContent = JSON.stringify(result);
</script>
"""

WHOLE = {
    "map": {"id": 15, "name": "Queensdale", "places": [], "pin": None,
            "you": {"x": 256, "y": 256, "angle": 90, "stale": False, "name": "Remamis", "fan": 102.5,
                    "fan_note": "aspect assumed 16:9"}},
    "tiles": None,
    "picture": {"url": "", "words": "", "file": "", "places": True,
                "rect": {"left": 0, "top": 0, "right": 512, "bottom": 512}},
    "this_map": {"note": ""},
}


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class ThePageDrawsItTests(unittest.TestCase):
    said: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        from tests.test_the_map_engine_redraws import edge

        found = edge()
        if found is None:                       # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        folder = Path(tempfile.mkdtemp(prefix="the-fan-"))
        for name in ("map.js", "chip.js", "app.css", "tokens.css"):
            shutil.copyfile(WEB / name, folder / name)
        (folder / "page.html").write_text(PAGE.replace("__WHOLE__", json.dumps(WHOLE)), encoding="utf-8")
        out = subprocess.run(
            [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
             "--disable-extensions", "--virtual-time-budget=3000",
             f"--user-data-dir={folder / 'profile'}", "--dump-dom", (folder / "page.html").as_uri()],
            capture_output=True, text=True, timeout=180)
        shutil.rmtree(folder, ignore_errors=True)
        said = out.stdout.split('<div id="out">')[1].split("</div>")[0]
        cls.said = json.loads(said.replace("&quot;", '"').replace("&amp;", "&"))

    def test_the_fan_turns_with_the_facing_and_is_as_wide_as_the_game_shows(self) -> None:
        east = self.said["east"]
        self.assertTrue(east["fan"] and east["shown"], east)
        self.assertEqual("102.5", east["degrees"])
        self.assertIn("rotate(90deg)", east["transform"])
        self.assertEqual("aspect assumed 16:9", east["note"])
        # 8 % of the 400 px map: 32 px ahead, half of 102.5 degrees either side of straight up.
        half = math.radians(102.5 / 2)
        self.assertIn(f"L{-32 * math.sin(half):.1f},{-32 * math.cos(half):.1f}", east["d"])

    def test_in_the_marks_own_colour_under_the_mark(self) -> None:
        east = self.said["east"]
        self.assertIn("stop-color: var(--map-you); stop-opacity: 0.8", east["wash"])
        self.assertEqual("stop-color: var(--map-you); stop-opacity: 0.15", east["edge"])
        self.assertEqual("stroke: var(--map-you); stroke-width: 1.5px; stroke-linejoin: round", east["line"])
        self.assertNotIn("--map-you-rim", east["wash"] + east["edge"] + east["line"])
        self.assertTrue(self.said["east"]["under"], "drawn before the mark: under it and its name")

    def test_no_fan_without_a_facing_or_a_field_of_view(self) -> None:
        self.assertFalse(self.said["no_angle"]["shown"])
        self.assertTrue(self.said["no_angle"]["plain"], "the plain disc stays plain")
        self.assertFalse(self.said["no_fov"]["shown"])

    def test_no_new_colour(self) -> None:
        tokens = (WEB / "tokens.css").read_text(encoding="utf-8")
        self.assertNotIn("fan", tokens)


if __name__ == "__main__":
    unittest.main()
