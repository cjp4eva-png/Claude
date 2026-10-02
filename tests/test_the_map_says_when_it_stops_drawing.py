"""Block 31, section 2: the map says in the log when it stops drawing (THE list item 173).

The helper's look of 28 September (s3): with the window's own gpu-process frozen, the page
went on asking /api/map/you four times a second - 98 times in 29 s - and drew not one
frame, 33 a second again once let go.  So the questions cannot show a frozen map; only
the page's own frames can.  The light read now carries how long ago the page last drew
a frame (a frame loop of the page's own while a map is followed - block 33, section 1;
it was one frame asked per read, which made a slow answer and a visit to another tab
look like a stop) and whether it was shown for all that time; the window writes ONE
line when a shown map has drawn nothing for 10 s, and ONE when it draws again.  Nothing
while the page is hidden, nothing on the screen.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from compass.server import AppState
from tests.page_files import WEB

ROOT = Path(__file__).resolve().parent.parent
T0 = _dt.datetime(2026, 9, 28, 16, 0, 0, tzinfo=_dt.timezone.utc)


def at(seconds: float) -> _dt.datetime:
    return T0 + _dt.timedelta(seconds=seconds)


class Rule:
    """The server's rule on a bare state: every line it writes, recorded."""

    def __init__(self) -> None:
        self.state = AppState.__new__(AppState)
        self.state.log = mock.MagicMock()
        self.lines: list[str] = []
        self.state.log.warning.side_effect = lambda text, *a: self.lines.append(text)
        self.state.log.info.side_effect = lambda text, *a: self.lines.append(text)

    def ask(self, second: float, drew_ms: float, shown: int = 1, page: str = "cc") -> str | None:
        return self.state.map_drawing(drew_ms, shown, page, now=at(second))


def local(moment: _dt.datetime) -> str:
    return moment.astimezone().strftime("%H:%M:%S")


class TheRuleTests(unittest.TestCase):
    def test_a_shown_map_that_stops_drawing_says_so_once(self) -> None:
        rule = Rule()
        for n in range(40):                                     # drawing: a frame every read
            rule.ask(n * 0.25, 250)
        self.assertEqual([], rule.lines)
        # The engine stops: the page asks on, its last frame at 9.75 s.
        for n in range(40, 200):
            rule.ask(n * 0.25, (n * 0.25 - 9.75) * 1000)
        self.assertEqual([f"the map has not drawn for 10 s (since {local(at(9.75))})"], rule.lines,
                         "one line, never a line per question")

    def test_drawing_again_says_so_once_with_how_long(self) -> None:
        rule = Rule()
        rule.ask(0, 250)
        for n in range(1, 130):
            rule.ask(n * 0.25, n * 250)                         # nothing drawn since 0 s
        rule.lines.clear()
        rule.ask(32.5, 300)                                     # a frame at 32.2 s
        for n in range(131, 200):
            rule.ask(n * 0.25, 250)
        self.assertEqual(["the map is drawing again after 32 s"], rule.lines)

    def test_a_hidden_page_says_nothing(self) -> None:
        rule = Rule()
        rule.ask(0, 250)
        for n in range(1, 240):                                 # minimised for a minute: no frames by design
            rule.ask(n * 0.25, n * 250, shown=0)
        rule.ask(60.25, 60250, shown=0)                         # shown again, before it has had the time to draw
        rule.ask(60.5, 250)                                     # ...and it draws
        self.assertEqual([], rule.lines)

    def test_stops_and_starts_again_a_pair_each_time(self) -> None:
        rule = Rule()
        second = 0.0
        for stop in range(3):
            last = second
            for n in range(60):                                 # 15 s with no frame
                second += 0.25
                rule.ask(second, (second - last) * 1000)
            for n in range(8):
                second += 0.25
                rule.ask(second, 250)
        self.assertEqual(6, len(rule.lines))
        self.assertEqual(["stop", "again"] * 3,
                         ["stop" if x.startswith("the map has not drawn") else "again" for x in rule.lines])

    def test_one_page_drawing_is_the_map_drawing(self) -> None:
        rule = Rule()
        for n in range(80):
            rule.ask(n * 0.25, 250, page="cc")                  # the Command Center's panel draws
            rule.ask(n * 0.25, n * 250, page="map")             # the map window does not (it says it is shown)
        self.assertEqual([], rule.lines)
        # The panel's page goes quiet (its panel hidden): the map window alone now.
        for n in range(80, 120):
            rule.ask(n * 0.25, n * 250, page="map")
        self.assertEqual(1, len(rule.lines))
        self.assertTrue(rule.lines[0].startswith("the map has not drawn for 10 s (since "))

    def test_a_question_without_the_frames_is_not_counted(self) -> None:
        rule = Rule()
        self.assertIsNone(rule.ask(0, "not a number"))
        self.assertEqual([], rule.lines)

    def test_the_light_read_carries_it_to_the_rule(self) -> None:
        source = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        body = source[source.index('elif path == "/api/map/you":'):source.index('elif path == "/api/map/list":')]
        self.assertIn('if "drew" in query:', body)
        self.assertIn("state.map_drawing(", body)
        self.assertLess(body.index("state.map_drawing("), body.index("state.where_you_are(now)"))


#: The page asks until its OWN signal comes - a frame drawn, which takes the count back - and only then writes what it
#: asked (block 43, section 1(h); his 249: the check of block 42 saw this fail 3 of 8 times alone, because a headless
#: page on a virtual clock draws rarely and the page used to stop after 12 asks and write after 2 s whatever came).
#: At least 12 asks; at most 400 (40 s of its virtual clock), so a page that never draws still ends - and fails.
PAGE = """<!doctype html><meta charset="utf-8">
<div id="out">running</div>
<script>
  var asked = [], done = false;
  function drewOf(url) { return parseInt(String(url).split("drew=")[1], 10); }
  function fellBack() {
    for (var i = 1; i < asked.length; i++) { if (drewOf(asked[i]) < drewOf(asked[i - 1])) return true; }
    return false;
  }
  window.fetch = function (url) {
    asked.push(String(url));
    if (!done && ((asked.length >= 12 && fellBack()) || asked.length >= 400)) {
      done = true;
      document.getElementById("out").textContent = JSON.stringify(asked);
    }
    return Promise.resolve({ json: function () { return Promise.resolve({ pace_ms: 100, map_id: null }); } });
  };
</script>
<script src="chip.js"></script>
<script src="map.js"></script>
<script>
  window.compassMap.followHim(function () { return null; }, function () { return !done; }, null, null);
</script>
"""


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class ThePageAsksWithItsFramesTests(unittest.TestCase):
    asked: list = []

    @classmethod
    def setUpClass(cls) -> None:
        from tests.test_the_map_engine_redraws import edge

        found = edge()
        if found is None:                       # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        folder = Path(tempfile.mkdtemp(prefix="the-frames-"))
        for name in ("map.js", "chip.js"):
            shutil.copyfile(WEB / name, folder / name)
        (folder / "page.html").write_text(PAGE, encoding="utf-8")
        out = subprocess.run(
            [str(found), "--headless=new", "--no-first-run", "--no-sandbox", "--disable-extensions",
             "--virtual-time-budget=60000", f"--user-data-dir={folder / 'profile'}", "--dump-dom",
             (folder / "page.html").as_uri()],
            capture_output=True, text=True, timeout=180)
        shutil.rmtree(folder, ignore_errors=True)
        said = out.stdout.split('<div id="out">')[1].split("</div>")[0]
        cls.asked = json.loads(said.replace("&quot;", '"').replace("&amp;", "&"))

    def test_every_light_read_says_its_frames_shown_and_page(self) -> None:
        self.assertGreaterEqual(len(self.asked), 5, self.asked)
        for url in self.asked:
            self.assertRegex(url, r"^/api/map/you\?drew=\d+&shown=[01]&page=[a-z0-9]+$")
        self.assertEqual(1, len({url.rsplit("page=", 1)[1] for url in self.asked}), "one page, one name")

    def test_a_frame_drawn_takes_the_count_back(self) -> None:
        # A headless page on a virtual clock draws rarely; the real window's numbers are the
        # truths' (0.25 s reads, a frame each).  Here: the count grows while no frame comes
        # and falls back when one does.  (Removed by block 33 and restored by block 34,
        # section 11c: the check of 3ac3cd2, Finding 3 - it passes 3 of 3 on both codes.)
        # The page asks until that fall comes (block 43, section 1(h)), so it is waited for.
        drew = [int(url.split("drew=")[1].split("&")[0]) for url in self.asked]
        self.assertTrue(any(b < a for a, b in zip(drew, drew[1:])), drew)
        self.assertLess(len(self.asked), 400, "the page's own signal came before its ceiling")


if __name__ == "__main__":
    unittest.main()
