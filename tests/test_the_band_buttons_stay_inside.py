"""The alert band's buttons stay inside it (block 27, section 3; list item 153; the check
of block 26, still 03 and Finding 5 (m)).

On the viewing PC's page the band strip holds the viewer's copy line beside the alert
band, and the two shared the row equally whatever their words: at 2000 x 1090 the band
ran from 1006 to 1680 while "2 more today" ended at 1717 and "dismiss" sat wholly outside
it, 1741 to 1805.  Now the alert band takes the width its words and its two buttons need
and the band beside it what is left; wider than the row itself, the item's name and
"who · when" give way, never the buttons.

The real page, its stylesheet and its scripts, with the window's answers made in the page,
in headless Edge at 2000 x 1090; the rects read off the page.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.page_files import WEB, page_files
from tests.test_a_reload_lands_on_its_tab import served
from tests.test_the_map_engine_redraws import edge

VIEWER_WORDS = "showing the copy from 16:16; refreshing from the NAS"

FAKE = """
<script>
  window.__band = __BAND__;
  window.__viewer = __VIEWER__;
  window.fetch = function (url) {
    var path = String(url).split("?")[0];
    var body = {};
    if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "x", load_seconds: 1 };
    else if (path === "/api/band") body = { band: window.__band };
    else if (path === "/api/heard") return new Promise(function () {});
    if (window.__viewer) body.mirror = window.__viewer;
    return new Promise(function (go) {
      setTimeout(function () {
        go({ ok: true, status: 200, headers: { get: function () { return "application/json"; } },
             json: function () { return Promise.resolve(body); },
             clone: function () { return { json: function () { return Promise.resolve(body); } }; } });
      }, 20);
    });
  };
</script>
"""

MEASURE = """
<script>
  function rect(e) { var q = e.getBoundingClientRect(); return [Math.round(q.left), Math.round(q.right)]; }
  setTimeout(function () {
    var band = document.getElementById("alert-band");
    var viewer = document.getElementById("viewer-band");
    var named = band ? band.querySelector(".bandname") : null;
    var said = { up: !!band && !band.hidden, band: band ? rect(band) : null,
                 buttons: Array.prototype.map.call(band.querySelectorAll("button"),
                   function (b) { return { text: b.textContent.trim(), rect: rect(b) }; }),
                 name: named ? rect(named) : null,
                 name_cut: !!named && named.scrollWidth > named.clientWidth,
                 viewer: viewer && !viewer.hidden ? { rect: rect(viewer), text: viewer.textContent,
                   shows: viewer.clientWidth, needs: viewer.scrollWidth } : null,
                 strip: rect(document.getElementById("band-strip")), width: window.innerWidth };
    document.getElementById("out").textContent = JSON.stringify(said);
  }, 6000);
</script>
"""


def a_band(name: str = "Dokkaebi Hammer Skin", who: str = "Remamis · Mistlock Sanctuary") -> dict:
    return {"label": "Alert 1", "name": name, "rarity": "Exotic", "icon": "", "item_id": 88888,
            "quantity": 1, "worth": 60059, "who": who, "when": "today 19:47:39", "more": "2 more today",
            "others": [], "dismiss": "dismiss", "key": "k1", "sound": ""}


def measured(browser: Path, band: dict, viewer: str) -> dict:
    root = Path(tempfile.mkdtemp(prefix="band-inside-"))
    folder = root / "page"
    folder.mkdir()
    for name in page_files():
        shutil.copyfile(WEB / name, folder / name)
    html = (WEB / "index.html").read_text(encoding="utf-8")
    html = html.replace('src="/static/', 'src="/').replace('href="/static/', 'href="/')
    html = html.replace("<body>", "<body>" + FAKE.replace("__BAND__", json.dumps(band))
                        .replace("__VIEWER__", json.dumps(viewer)), 1)
    html = html.replace("</body>", MEASURE + '<div id="out">running</div></body>')
    (folder / "page.html").write_text(html, encoding="utf-8")
    with served(folder) as where:
        out = subprocess.run(
            [str(browser), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
             "--disable-extensions", "--virtual-time-budget=15000", "--window-size=2000,1090",
             f"--user-data-dir={root / 'profile'}", "--dump-dom", where + "/item"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    shutil.rmtree(root, ignore_errors=True)
    if 'id="out"' not in out.stdout:                            # pragma: no cover
        raise unittest.SkipTest(f"the browser printed no page: {out.stderr[:300]}")
    body = out.stdout.split('<div id="out">')[1].split("</div>")[0]
    if body == "running":                                       # pragma: no cover
        raise AssertionError("the page never measured")
    return json.loads(body.replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class TheButtonsStayInsideTests(unittest.TestCase):
    said: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        browser = edge()
        if browser is None:                                     # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        cls.said = {"viewer": measured(browser, a_band(), VIEWER_WORDS),
                    "dedicated": measured(browser, a_band(), ""),
                    "too wide": measured(browser, a_band(name="A Remarkably Long Name " * 8,
                                                         who="Remamis · " + "Mistlock Sanctuary " * 6), VIEWER_WORDS)}

    def inside(self, shape: str) -> None:
        said = self.said[shape]
        self.assertTrue(said["up"], said)
        self.assertEqual(2, len(said["buttons"]), said)
        left, right = said["band"]
        for button in said["buttons"]:
            self.assertGreaterEqual(button["rect"][0], left, f"{shape}: {button}")
            self.assertLessEqual(button["rect"][1], right, f"{shape}: {button} past the band's right edge {right}")

    def test_both_buttons_inside_the_band_beside_the_viewer_band(self) -> None:
        self.inside("viewer")

    def test_both_buttons_inside_the_band_on_dedicated_pc_s_page(self) -> None:
        self.inside("dedicated")

    def test_alone_the_band_spans_the_row_as_before(self) -> None:
        said = self.said["dedicated"]
        self.assertEqual(said["strip"], said["band"])

    def test_the_viewer_band_takes_what_is_left_and_still_reads_the_copy_s_time(self) -> None:
        said = self.said["viewer"]
        self.assertEqual(VIEWER_WORDS, said["viewer"]["text"])
        self.assertGreaterEqual(said["viewer"]["shows"], said["viewer"]["needs"], "the whole line fits here")
        self.assertLess(said["viewer"]["rect"][1], said["band"][0], "side by side, the viewer band first")

    def test_wider_than_the_row_the_name_gives_way_never_the_buttons(self) -> None:
        self.inside("too wide")
        said = self.said["too wide"]
        self.assertTrue(said["name_cut"], "the name ends in an ellipsis")
        self.assertGreaterEqual(said["viewer"]["rect"][1] - said["viewer"]["rect"][0], 16 * 13,
                                "the viewer band keeps room for 'showing the copy from 16:16'")
        self.assertLessEqual(said["band"][1], said["strip"][1], "the band ends inside the strip")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
