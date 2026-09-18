"""Step 6, block 8, section 7: the map fills its window again when it changes size.

``Engine.fit`` ran once, on the first draw, and nothing watched the box
afterwards: maximizing the map window left the tiles at the first fit's size in
the top-left corner and the rest of the window empty - the owner's second
screenshot of 18 September.  The Command Center's panel has the same shape when
its column changes width.

What it must not do is throw away where he has put the map.  A wheel or a drag
says the view is his; a resize after that widens the box and keeps his scale.  A
new map clears it, because its rectangle is its own.

This drives the real engine in headless Edge - the window runs on the same
engine - and reads the scale off it at each size.

One thing headless cannot do: deliver a ResizeObserver's callback.  Measured on
18 September, an observer under ``--virtual-time-budget`` fires once, for the
first observation, and never again however the box is changed - the rendering
lifecycle that delivers a resize record is suspended while virtual time is being
fast-forwarded, and without virtual time nothing after the first turn of the
event loop runs at all.  So the page changes the host's size with CSS and calls
the engine's own handler, which is precisely what the observer calls; that the
observer is wired to it is held by :class:`WhatTheEngineWatches` below, and the
page checks the engine really is observing its host.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"

EDGES = (
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge"
    / "Application" / "msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge"
    / "Application" / "msedge.exe",
)

#: A 1x1 transparent PNG, so the tiles really load and are really placed: a tile
#: whose picture fails is taken off the page now (block 8, section 6), and this
#: is about where the ones that are there are put.
A_TILE = ("data:image/png;base64,"
          "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")

#: One map, 2,048 continent pixels square, drawn as four tiles of 1,024.
TILED = {
    "map": {"id": 1206, "name": "Mistlock Sanctuary", "places": [], "you": None, "pin": None},
    "tiles": {
        "rect": {"left": 0, "top": 0, "right": 2048, "bottom": 2048},
        "covered": {"left": 0, "top": 0, "right": 2048, "bottom": 2048},
        "size": 1024,
        "tiles": [{"x": x, "y": y, "left": x * 1024, "top": y * 1024, "url": A_TILE}
                  for y in (0, 1) for x in (0, 1)],
    },
    "picture": None,
    "this_map": {"note": ""},
}

PAGE = """<!doctype html><meta charset="utf-8">
<style>
  body { margin: 0; }
  #host { position: relative; width: 1100px; height: 760px; }
</style>
<div id="host"></div>
<div id="out">running</div>
<script src="map.js"></script>
<script>
  var said = [];
  var host = document.getElementById("host");
  var engine = new window.compassMap.Engine(host, { interactive: true });

  function look(name) {
    var box = host.getBoundingClientRect();
    var picture = host.querySelector(".mappicture");
    var tiles = [].slice.call(picture.querySelectorAll("img.maptile"));
    var wide = 0, tall = 0;
    tiles.forEach(function (img) {
      var right = parseFloat(img.style.left) + parseFloat(img.style.width);
      var bottom = parseFloat(img.style.top) + parseFloat(img.style.height);
      if (right > wide) wide = right;
      if (bottom > tall) tall = bottom;
    });
    said.push({ step: name, scale: engine.scale, his_view: engine.hisView,
                watching: !!engine.watching,
                box_width: box.width, box_height: box.height,
                tiles: tiles.length, drawn_width: wide, drawn_height: tall });
  }

  function soon(then) { setTimeout(then, 120); }
  // What the observer calls.  Headless does not deliver its callback (see the
  // module's docstring), so the size is changed and the handler called.
  function resize(w, h) { host.style.width = w + "px"; host.style.height = h + "px";
                          engine.boxChanged(); }

  engine.show(__DATA__);
  soon(function () {
    look("opened at 1100x760");
    resize(1900, 1100);
    soon(function () {
      look("resized to 1900x1100");
      // One wheel step in: from here the view is his.
      host.dispatchEvent(new WheelEvent("wheel", { deltaY: -100, clientX: 950, clientY: 550,
                                                   bubbles: true, cancelable: true }));
      soon(function () {
        look("zoomed in once");
        resize(1500, 900);
        soon(function () {
          look("resized again to 1500x900");
          // A new map clears it and opens fitted, as it always has.
          var other = JSON.parse(JSON.stringify(__DATA__));
          other.map.id = 15;
          other.map.name = "Queensdale";
          engine.show(other);
          soon(function () {
            look("a new map");
            document.getElementById("out").textContent = JSON.stringify(said);
          });
        });
      });
    });
  });
</script>
"""


def edge() -> Path | None:
    for path in EDGES:
        if path.is_file():
            return path
    found = shutil.which("msedge")
    return Path(found) if found else None


class TheMapRefitsTests(unittest.TestCase):

    @unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
    def test_it_grows_with_the_box_and_keeps_his_view_when_he_has_one(self) -> None:
        found = edge()
        if found is None:                                  # pragma: no cover - a PC without Edge
            self.skipTest("Microsoft Edge is not installed here, so the engine cannot be driven")

        folder = Path(tempfile.mkdtemp(prefix="map-refit-"))
        shutil.copyfile(WEB / "map.js", folder / "map.js")
        (folder / "page.html").write_text(PAGE.replace("__DATA__", json.dumps(TILED)),
                                          encoding="utf-8")
        out = subprocess.run(
            [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
             "--disable-extensions", "--virtual-time-budget=8000",
             f"--user-data-dir={folder / 'profile'}", "--dump-dom",
             (folder / "page.html").as_uri()],
            capture_output=True, text=True, timeout=180)
        page = out.stdout
        self.assertIn('id="out"', page, f"Edge printed no page: {out.stderr[:400]}")
        said = page.split('<div id="out">')[1].split("</div>")[0]
        self.assertNotEqual("running", said, "the page never finished")
        steps = json.loads(said.replace("&quot;", '"').replace("&amp;", "&")
                           .replace("&lt;", "<").replace("&gt;", ">"))
        by_name = {step["step"]: step for step in steps}
        self.said = steps                                  # for the report

        opened = by_name["opened at 1100x760"]
        self.assertEqual(4, opened["tiles"], "all four tiles are on the page")
        self.assertFalse(opened["his_view"], "a fit is the map's view, not his")
        self.assertTrue(opened["watching"], "the engine is watching its own box")
        # 760 of 2,048 continent pixels: the short side is what fits.
        self.assertAlmostEqual(760 / 2048, opened["scale"], places=6)

        bigger = by_name["resized to 1900x1100"]
        self.assertGreater(bigger["scale"], opened["scale"],
                           "a bigger box must draw a bigger map")
        self.assertAlmostEqual(1100 / 2048, bigger["scale"], places=6)
        self.assertAlmostEqual(bigger["box_height"], bigger["drawn_height"], msg=(
            "the tiles fill the box's height"), delta=2)
        self.assertEqual(4, bigger["tiles"])

        zoomed = by_name["zoomed in once"]
        self.assertGreater(zoomed["scale"], bigger["scale"], "the wheel zoomed in")
        self.assertTrue(zoomed["his_view"], "a wheel says the view is his")

        kept = by_name["resized again to 1500x900"]
        self.assertEqual(zoomed["scale"], kept["scale"],
                         "his view is kept: a resize widens the box, it does not re-fit")
        self.assertTrue(kept["his_view"])

        fresh = by_name["a new map"]
        self.assertFalse(fresh["his_view"], "a new map opens fitted")
        self.assertAlmostEqual(900 / 2048, fresh["scale"], places=6)


class WhatTheEngineWatches(unittest.TestCase):
    """The same rule read off the engine, so a PC without Edge still holds it."""

    def setUp(self) -> None:
        self.said = (WEB / "map.js").read_text(encoding="utf-8")

    def test_the_engine_watches_its_own_box(self) -> None:
        self.assertIn("new ResizeObserver(", self.said)
        self.assertIn("this.watching.observe(this.host)", self.said)

    def test_a_box_that_changed_re_fits_unless_the_view_is_his(self) -> None:
        at = self.said.index("Engine.prototype.boxChanged = function ()")
        body = self.said[at:self.said.index("\n  };", at)]
        self.assertIn("if (!this.hisView) this.fitted = false;", body)
        self.assertIn("this.draw();", body, "his view still gets the wider box")

    def test_a_wheel_and_a_drag_make_the_view_his(self) -> None:
        self.assertIn("self.hisView = true;", self.said)
        self.assertIn("if (event.clientX !== dragging.x || event.clientY !== dragging.y) "
                      "self.hisView = true;", self.said,
                      "a click that did not move is not a drag")

    def test_a_new_map_clears_it(self) -> None:
        at = self.said.index("Engine.prototype.forget = function ()")
        body = self.said[at:self.said.index("\n  };", at)]
        self.assertIn("this.hisView = false;", body)

    def test_the_page_no_longer_forces_a_refit_on_every_window_resize(self) -> None:
        window = (WEB / "mapwindow.js").read_text(encoding="utf-8")
        self.assertNotIn('addEventListener("resize"', window)

    def test_the_map_column_lets_the_box_grow(self) -> None:
        """A percentage of a box that does not grow is why maximizing did nothing."""
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertIn(".mapcolumn { display: flex; flex-direction: column;", css)
        self.assertIn(".mapwindow .mapengine { flex: 1 1 auto;", css)
        self.assertIn('class="mapcolumn"', (WEB / "map.html").read_text(encoding="utf-8"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
