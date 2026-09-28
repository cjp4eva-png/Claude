"""Block 32, section 3: the map stops checking for tiles while nobody looks (THE list item 165).

A tile still on its way ("no tile yet") is asked for again every TILE_AGAIN_MS up to TILE_TRIES
times, by a timer that went on after he left the Command Center: the check of block 27 counted 30
to 113 of the map's own tile answers in the Market and Drops stills, and a sealed window asked 1,563
tile addresses in 40 s.  Now a retry that comes due while its map is not shown waits, and is made
when the map is shown again.  Nothing else about tiles changes.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.page_files import WEB

PAGE = """<!doctype html><meta charset="utf-8">
<style>#host { position: relative; width: 320px; height: 320px; }</style>
<div id="host"></div>
<div id="out">running</div>
<script src="chip.js"></script>
<script src="map.js"></script>
<script>
  var engine = new window.compassMap.Engine(document.getElementById("host"), {});
  var said = {};
  var made = 0;
  engine.whenShown(function () { made += 1; });
  said.shown_at_once = made;                       // on the screen: made at once
  document.getElementById("host").style.display = "none";
  engine.whenShown(function () { made += 1; });
  engine.whenShown(function () { made += 1; });
  said.hidden = made;                              // not shown: they wait
  said.waiting = (engine.waiting || []).length;
  engine.retryWaiting();
  said.still_hidden = made;                        // still not shown: still waiting
  document.getElementById("host").style.display = "";
  engine.retryWaiting();
  said.shown_again = made;                         // shown again: both made
  said.waiting_after = (engine.waiting || []).length;
  document.getElementById("out").textContent = JSON.stringify(said);
</script>
"""


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class TheRetryWaitsTests(unittest.TestCase):
    said: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        from tests.test_the_map_engine_redraws import edge

        found = edge()
        if found is None:                       # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        folder = Path(tempfile.mkdtemp(prefix="the-tiles-"))
        for name in ("map.js", "chip.js"):
            shutil.copyfile(WEB / name, folder / name)
        (folder / "page.html").write_text(PAGE, encoding="utf-8")
        out = subprocess.run(
            [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox", "--disable-extensions",
             "--virtual-time-budget=2000", f"--user-data-dir={folder / 'profile'}", "--dump-dom",
             (folder / "page.html").as_uri()],
            capture_output=True, text=True, timeout=180)
        shutil.rmtree(folder, ignore_errors=True)
        said = out.stdout.split('<div id="out">')[1].split("</div>")[0]
        cls.said = json.loads(said.replace("&quot;", '"').replace("&amp;", "&"))

    def test_on_the_screen_it_is_made_at_once(self) -> None:
        self.assertEqual(1, self.said["shown_at_once"])

    def test_not_shown_it_waits(self) -> None:
        self.assertEqual(1, self.said["hidden"])
        self.assertEqual(2, self.said["waiting"])
        self.assertEqual(1, self.said["still_hidden"])

    def test_shown_again_the_waiting_ones_are_made(self) -> None:
        self.assertEqual(3, self.said["shown_again"])
        self.assertEqual(0, self.said["waiting_after"])


class TheTileLaneTests(unittest.TestCase):
    def source(self) -> str:
        return (WEB / "map.js").read_text(encoding="utf-8")

    def test_a_tile_on_its_way_is_asked_again_only_through_the_wait(self) -> None:
        source = self.source()
        body = source[source.index('img.addEventListener("error"'):source.index("img.src = tile.url;")]
        self.assertIn("self.whenShown(function () {", body)
        self.assertIn('if (self.tiles[key] === img) img.src = tile.url + "?again=" + tries;', body)
        self.assertIn("TILE_AGAIN_MS", body)
        self.assertIn("self.gone[key] = true;", body, '"no tile" is still gone for good')

    def test_shown_again_picks_them_up(self) -> None:
        source = self.source()
        self.assertIn('document.addEventListener("visibilitychange", function () {', source)
        self.assertIn("Engine.all.forEach(function (engine) { engine.retryWaiting(); });", source)
        box = source[source.index("Engine.prototype.boxChanged"):source.index("Engine.prototype.kindOf")]
        self.assertIn("this.retryWaiting();", box)

    def test_the_numbers_are_as_they_were(self) -> None:
        self.assertIn("var TILE_AGAIN_MS = 3000, TILE_TRIES = 20;", self.source())


if __name__ == "__main__":
    unittest.main()
