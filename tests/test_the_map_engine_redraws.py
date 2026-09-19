"""Step 6, block 7, section 5: the map engine draws every change of kind.

CHINO-DESKTOP's open map page went blank at 04:26 on 18 September when the game
moved him from a tiled map to a pictured one; a fresh load drew it.  The engine
kept the nodes it had drawn - the tiles by key, the wiki picture - and cleared
the page they were on without forgetting them, so the next draw positioned
things that were no longer there.

This drives the real engine through all four changes of kind in one page, in
headless Edge, and reads what is on the page after each one.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"

#: Where a browser of the window's own engine is, in the order they are tried.
#: Edge first, because the window itself runs on the WebView2 runtime and that is
#: Edge's engine; then Chrome, which is the same engine again.
EDGES = (
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge"
    / "Application" / "msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge"
    / "Application" / "msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome"
    / "Application" / "chrome.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google" / "Chrome"
    / "Application" / "chrome.exe",
)

#: The one that really prints a page, worked out once for the whole run.
_WORKS: "Path | None | str" = "not asked yet"


def _prints_a_page(browser: Path) -> bool:
    """Whether this browser really prints what it is asked to print.

    Measured on 18 September: with the owner's own Edge open - fourteen
    processes of it - headless Edge hands every url to the running instance and
    exits at once, printing nothing and writing no screenshot, with no error of
    any kind.  A test that took that for a fault would call the code broken
    because a browser window was open, so the harness asks first, and falls
    through to the next browser of the same engine.  Closing his browser to run
    a test is not something to do.
    """
    import tempfile

    folder = Path(tempfile.mkdtemp(prefix="browser-check-"))
    try:
        out = subprocess.run(
            [str(browser), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
             "--disable-extensions", f"--user-data-dir={folder}", "--virtual-time-budget=2000",
             "--dump-dom", "data:text/html,<p id=here>yes</p>"],
            capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return False
    return b'id="here"' in out.stdout or b"id=here" in out.stdout


def edge() -> Path | None:
    """A browser of the window's own engine that this machine will really drive."""
    global _WORKS
    if _WORKS != "not asked yet":
        return _WORKS                                        # type: ignore[return-value]
    found: Path | None = None
    for path in EDGES:
        if path.is_file() and _prints_a_page(path):
            found = path
            break
    if found is None:
        where = shutil.which("msedge") or shutil.which("chrome")
        if where and _prints_a_page(Path(where)):
            found = Path(where)
    _WORKS = found
    return found


#: The four payloads, in the order the page is driven through them: a tiled map,
#: a pictured map, another pictured map, and a map nobody has a picture of.
TILED = {
    "map": {"id": 15, "name": "Queensdale", "places": [], "you": None, "pin": None},
    "tiles": {"rect": {"left": 0, "top": 0, "right": 512, "bottom": 512}, "size": 256,
              "tiles": [{"x": 0, "y": 0, "left": 0, "top": 0, "url": "tile-a.png"},
                        {"x": 1, "y": 0, "left": 256, "top": 0, "url": "tile-b.png"}]},
    "picture": None,
    "this_map": {"note": ""},
}
PICTURED = {
    "map": {"id": 1206, "name": "Mistlock Sanctuary", "places": [], "you": None, "pin": None},
    "tiles": None,
    "picture": {"url": "picture-one.png", "words": "the wiki's own picture of this map",
                "file": "Mistlock Sanctuary map.jpg", "places": False,
                "rect": {"left": 46368, "top": 33520, "right": 48416, "bottom": 35568}},
    "this_map": {"note": ""},
}
ANOTHER = {
    "map": {"id": 1309, "name": "Fractals of the Mists", "places": [], "you": None, "pin": None},
    "tiles": None,
    "picture": {"url": "picture-two.png", "words": "the wiki's own picture of this map",
                "file": "Fractals of the Mists map.jpg", "places": False,
                "rect": {"left": 100, "top": 100, "right": 600, "bottom": 600}},
    "this_map": {"note": ""},
}
GROUND = {
    "map": {"id": 1315, "name": "Armistice Bastion",
            "places": [{"kind": "waypoint", "name": "Mist Portals Waypoint", "x": 120, "y": 120,
                        "shape": "dot", "code": "[&BMULAAA=]"}],
            "you": None, "pin": None},
    "tiles": None,
    "picture": {"url": "", "words": "ArenaNet's tile service has no picture of this map",
                "file": "", "places": True,
                "rect": {"left": 0, "top": 0, "right": 512, "bottom": 512}},
    "this_map": {"note": ""},
}

PAGE = """<!doctype html><meta charset="utf-8">
<style>#host { position: relative; width: 480px; height: 320px; }</style>
<div id="host"></div>
<div id="out">running</div>
<script src="map.js"></script>
<script>
  var said = [];
  var engine = new window.compassMap.Engine(document.getElementById("host"), {});
  function look(name) {
    var host = document.getElementById("host");
    var picture = host.querySelector(".mappicture");
    var img = picture.querySelector("img.mapwiki");
    said.push({
      step: name,
      kind: engine.kind,
      tiles: picture.querySelectorAll("img.maptile").length,
      pictures: picture.querySelectorAll("img.mapwiki").length,
      picture_src: img ? (img.getAttribute("src") || "") : "",
      picture_attached: img ? (img.parentNode === picture) : false,
      picture_sized: img ? ((img.style.width || "") + (img.style.height || "")) : "",
      sentence: (picture.querySelector("p.mapnopicture") || {}).textContent || "",
      note: (picture.querySelector("p.mapsaid") || {}).textContent || "",
      marks: host.querySelectorAll(".mapmarks > *").length,
      empty_hidden: host.querySelector("p.mapempty").hidden
    });
  }
  var steps = __STEPS__;
  steps.forEach(function (step) { engine.show(step.data); look(step.name); });
  document.getElementById("out").textContent = JSON.stringify(said);
</script>
"""


class TheEngineDrawsEveryChangeOfKind(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
    def test_it_draws_all_four_in_one_page(self) -> None:
        found = edge()
        if found is None:                                      # pragma: no cover - a PC without Edge
            self.skipTest("Microsoft Edge is not installed here, so the engine cannot be driven")
        import tempfile

        folder = Path(tempfile.mkdtemp(prefix="map-engine-"))
        shutil.copyfile(WEB / "map.js", folder / "map.js")
        steps = [{"name": "tiles", "data": TILED}, {"name": "picture", "data": PICTURED},
                 {"name": "another picture", "data": ANOTHER}, {"name": "ground", "data": GROUND},
                 {"name": "tiles again", "data": TILED}]
        (folder / "page.html").write_text(PAGE.replace("__STEPS__", json.dumps(steps)),
                                          encoding="utf-8")
        out = subprocess.run(
            [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
             "--disable-extensions", "--virtual-time-budget=4000",
             f"--user-data-dir={folder / 'profile'}", "--dump-dom",
             (folder / "page.html").as_uri()],
            capture_output=True, text=True, timeout=180)
        page = out.stdout
        self.assertIn('id="out"', page, f"Edge printed no page: {out.stderr[:400]}")
        said = page.split('<div id="out">')[1].split("</div>")[0]
        self.assertNotEqual("running", said, "the engine never finished drawing")
        steps = json.loads(said.replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<")
                           .replace("&gt;", ">"))
        by_name = {step["step"]: step for step in steps}
        self.said = steps                                      # for the report

        tiled = by_name["tiles"]
        self.assertEqual("tiles", tiled["kind"])
        self.assertEqual(2, tiled["tiles"], "both tiles on the page")
        self.assertEqual(0, tiled["pictures"])

        first = by_name["picture"]
        self.assertEqual("picture", first["kind"])
        self.assertEqual(0, first["tiles"], "the tiles the last kind drew are gone")
        self.assertEqual(1, first["pictures"])
        self.assertTrue(first["picture_attached"], "a detached picture draws nothing")
        self.assertEqual("picture-one.png", first["picture_src"])
        self.assertEqual("", first["picture_sized"],
                         "drawn at its own size, not stretched over the rectangle")
        self.assertIn("the wiki's own picture", first["note"])
        self.assertEqual(0, first["marks"], "nothing is drawn on top of a picture")

        second = by_name["another picture"]
        self.assertEqual(1, second["pictures"], "one picture, not two")
        self.assertEqual("picture-two.png", second["picture_src"], "the new map's picture")
        self.assertTrue(second["picture_attached"])

        ground = by_name["ground"]
        self.assertEqual("ground", ground["kind"])
        self.assertEqual(0, ground["pictures"], "the picture the last kind drew is gone")
        self.assertEqual("ArenaNet's tile service has no picture of this map", ground["sentence"])
        self.assertEqual(1, ground["marks"], "with no picture the places are drawn on the ground")

        again = by_name["tiles again"]
        self.assertEqual("tiles", again["kind"])
        self.assertEqual(2, again["tiles"], "the tiles are drawn again from nothing")
        self.assertEqual(0, again["pictures"])
        self.assertEqual("", again["sentence"])
        for step in steps:
            self.assertTrue(step["empty_hidden"], f'{step["step"]}: the page said it was empty')


class WhatTheEngineForgets(unittest.TestCase):
    """The same rule, read off the engine rather than driven: what the last kind
    drew is forgotten, and a picture is never positioned over the rectangle."""

    def test_a_change_of_kind_forgets_what_was_drawn(self) -> None:
        said = (WEB / "map.js").read_text(encoding="utf-8")
        self.assertIn("Engine.prototype.forget = function ()", said)
        for name in ("this.tiles = {}", "this.mapPicture = null", "this.noPicture = null",
                     "this.pictureNote = null", "this.picture.textContent = \"\""):
            self.assertIn(name, said, f"forget() must drop {name}")
        self.assertIn("if (wasMap !== data.map.id || wasKind !== this.kind) { this.forget(); }", said)

    def test_the_picture_is_not_laid_over_the_rectangle(self) -> None:
        said = (WEB / "map.js").read_text(encoding="utf-8")
        self.assertNotIn("this.place(img, rect.left, rect.top", said)
        self.assertIn("img.parentNode !== this.picture", said,
                      "the DOM decides whether the picture is there, not only its url")

    def test_the_stylesheet_never_blows_a_picture_up(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        block = css.split(".mapwiki {")[1].split("}")[0]
        self.assertIn("max-width: 100%", block)
        self.assertIn("max-height: 100%", block)
        self.assertIn("transform: translate(-50%, -50%)", block)
        self.assertNotIn("max-width: none", block)
        self.assertEqual(1, block.count("max-width"), block)
        self.assertNotIn("object-position", block)
        # A picture stretched to the window is what this replaced: nothing here
        # may set a plain width or height on it.
        for line in block.splitlines():
            said = line.strip()
            self.assertFalse(said.startswith("width:") or said.startswith("height:"), said)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
