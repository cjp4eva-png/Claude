"""Block 33, section 1: the map's stop lines count only while the map is followed, and one
slow answer is not a stop (the check's Findings 1 and 2 on 687be43).

The check of 28 September, on a real window: a 20.0 s visit to the Drops tab (16:05:26 to
16:05:46) wrote "WARNING the map has not drawn for 10 s (since 16:05:26)" and "INFO the map
is drawing again after 20 s" - the page's last frame was left behind when the following
stopped, and the first question after the return said the whole absence (drew=20357).  And
one 9.5 s answer at the packet pace wrote the same pair while the page drew all along: a
frame was asked for with each question, so "drew" was the time since the previous question,
not since a frame.  Now the following keeps a frame loop of its own while it runs, the clock
is the following's and ends with it, and a following speaks only once it has drawn (or after
10 s with nothing).  The server's rule (map_drawing) is unchanged.

Under virtual time the browser's own frames are no clock (one callback in 14 s of virtual
time was measured), so the page here supplies them: a stub of requestAnimationFrame delivers
the frames asked for from a 16 ms ticker while they are on, and holds them while they are off
- as the real engine holds them through a freeze and draws them at the let-go.  One page
run, five phases; every question is replayed through the server's own rule.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.page_files import WEB
from tests.test_the_map_says_when_it_stops_drawing import Rule, at, local

QUESTION = re.compile(r"^/api/map/you\?drew=(\d+)&shown=([01])&page=([a-z0-9]+)$")

PAGE = """<!doctype html><meta charset="utf-8">
<div id="out">running</div>
<script>
  var held = [], nextId = 1, requested = 0, frames = { on: true }, lastDelivered = null, note = null;
  var marks = [], asked = [], phase = "P1", hold = null;
  window.requestAnimationFrame = function (cb) {
    requested += 1;
    var id = nextId++;
    held.push({ id: id, cb: cb });
    return id;
  };
  window.cancelAnimationFrame = function (id) { held = held.filter(function (h) { return h.id !== id; }); };
  setInterval(function () {
    if (!frames.on || !held.length) return;
    var due = held; held = [];
    var t = performance.now();
    lastDelivered = t;
    if (note) { mark(note, { frame: t }); note = null; }
    due.forEach(function (h) { h.cb(t); });
  }, 16);
  function mark(name, more) {
    var m = { name: name, t: Math.round(performance.now()), requested: requested, lastDelivered: lastDelivered };
    if (more) Object.keys(more).forEach(function (k) { m[k] = more[k]; });
    marks.push(m);
  }
  window.fetch = function (url) {
    asked.push({ t: Math.round(performance.now()), url: String(url), phase: phase });
    var answer = { json: function () { return Promise.resolve({ pace_ms: 1000, map_id: null }); } };
    if (hold && ++hold.seen === hold.n) {
      var ms = hold.ms;
      return new Promise(function (resolve) {
        setTimeout(function () { mark("landed", { held_ms: ms }); resolve(answer); }, ms);
      });
    }
    return Promise.resolve(answer);
  };
</script>
<script src="chip.js"></script>
<script src="map.js"></script>
<script>
  function follow(keepGoing) {
    return window.compassMap.followHim(function () { return null; }, keepGoing || function () { return true; }, null, null);
  }
  var A, B, C, D, E, F, G, bAlive = true;
  // P1: A follows, is stopped (the panel's stop on a tab change), 12 s of nothing, B follows
  // and ends by itself (the panel's other ending: keepGoing says no), 12 s of nothing.
  A = follow();
  setTimeout(function () { A.stop(); mark("A.stop"); }, 2605);
  setTimeout(function () { mark("B.start"); B = follow(function () { return bAlive; }); }, 14605);
  setTimeout(function () { bAlive = false; }, 18105);
  setTimeout(function () { mark("B.gone"); }, 19105);
  // P2: C follows; its third answer is held 9.5 s.
  setTimeout(function () { mark("C.start"); phase = "P2"; hold = { n: 3, ms: 9500, seen: 0 }; C = follow(); }, 30605);
  // P3: the engine freezes for 15 s under C, then draws again.
  setTimeout(function () { mark("frozen"); frames.on = false; phase = "P3"; }, 50105);
  setTimeout(function () { mark("let go"); frames.on = true; note = "thawed"; }, 65105);
  setTimeout(function () { C.stop(); mark("C.stop"); }, 68605);
  // P4: D's second answer is held 12 s; D is stopped and E started at once; D's answer lands
  // while E has run 11.5 s.
  setTimeout(function () { mark("D.start"); phase = "P4"; hold = { n: 2, ms: 12000, seen: 0 }; D = follow(); }, 80605);
  setTimeout(function () { D.stop(); hold = null; mark("E.start"); E = follow(); }, 82105);
  setTimeout(function () { E.stop(); mark("E.stop"); }, 96605);
  // P5: F follows, the engine freezes, the stop line is written, F is stopped (a visit to
  // another tab), 20 s of nothing, G follows onto the still frozen engine, which then draws.
  setTimeout(function () { mark("F.start"); phase = "P5"; F = follow(); }, 108605);
  setTimeout(function () { mark("frozen again"); frames.on = false; }, 113105);
  setTimeout(function () { F.stop(); mark("F.stop"); }, 124105);
  setTimeout(function () { mark("G.start"); G = follow(); }, 144105);
  setTimeout(function () { mark("let go again"); frames.on = true; note = "thawed again"; }, 157105);
  setTimeout(function () { G.stop(); mark("G.stop"); }, 160105);
  setTimeout(function () {
    document.getElementById("out").textContent = JSON.stringify(
      { asked: asked, marks: marks, visibility: document.visibilityState });
  }, 161105);
</script>
"""


def drew_of(question: dict) -> int:
    return int(QUESTION.match(question["url"]).group(1))


def shown_of(question: dict) -> int:
    return int(QUESTION.match(question["url"]).group(2))


def replay(questions: list[dict], rule: Rule | None = None) -> list[str]:
    """Every question through the server's own rule, at its own virtual second."""
    rule = rule or Rule()
    for q in questions:
        m = QUESTION.match(q["url"])
        rule.ask(q["t"] / 1000.0, int(m.group(1)), int(m.group(2)), m.group(3))
    return rule.lines


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class TheClockFollowsTheFollowingTests(unittest.TestCase):
    asked: list = []
    marks: list = []

    @classmethod
    def setUpClass(cls) -> None:
        from tests.test_the_map_engine_redraws import edge

        found = edge()
        if found is None:                       # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        folder = Path(tempfile.mkdtemp(prefix="the-followed-frames-"))
        for name in ("map.js", "chip.js"):
            shutil.copyfile(WEB / name, folder / name)
        (folder / "page.html").write_text(PAGE, encoding="utf-8")
        out = subprocess.run(
            [str(found), "--headless=new", "--no-first-run", "--no-sandbox", "--disable-extensions",
             "--virtual-time-budget=170000", f"--user-data-dir={folder / 'profile'}", "--dump-dom",
             (folder / "page.html").as_uri()],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        shutil.rmtree(folder, ignore_errors=True)
        if '<div id="out">' not in out.stdout:   # pragma: no cover
            raise unittest.SkipTest("the browser printed no page")
        said = out.stdout.split('<div id="out">')[1].split("</div>")[0]
        record = json.loads(said.replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))
        cls.asked = record["asked"]
        cls.marks = record["marks"]
        cls.visibility = record["visibility"]

    def mark(self, name: str) -> dict:
        found = [m for m in self.marks if m["name"] == name]
        self.assertEqual(1, len(found), (name, self.marks))
        return found[0]

    def between(self, start: float, end: float) -> list[dict]:
        return [q for q in self.asked if start <= q["t"] < end]

    def phase(self, name: str) -> list[dict]:
        return [q for q in self.asked if q["phase"] == name]

    def test_the_page_ran_whole_and_shown(self) -> None:
        self.assertEqual("visible", self.visibility)
        self.assertEqual("G.stop", self.marks[-1]["name"], self.marks)
        self.assertGreaterEqual(len(self.asked), 60, len(self.asked))    # about 85: seven followings at pace 1000

    def test_every_question_keeps_its_form(self) -> None:
        for q in self.asked:
            self.assertRegex(q["url"], QUESTION)
        self.assertEqual(1, len({QUESTION.match(q["url"]).group(3) for q in self.asked}), "one document, one id")

    def test_a_following_speaks_only_once_it_has_drawn(self) -> None:
        # The first question of every following says drew=0 (1 by rounding, now and then)
        # and shown=0 - nothing drawn yet; the second, one frame later, drew small and shown=1.
        for start in ("B.start", "C.start", "D.start", "E.start", "F.start"):
            first, second = self.between(self.mark(start)["t"], self.mark(start)["t"] + 1500)[:2]
            self.assertLessEqual(drew_of(first), 1, (start, first))
            self.assertEqual(0, shown_of(first), (start, first))
            self.assertLessEqual(drew_of(second), 50, (start, second))
            self.assertEqual(1, shown_of(second), (start, second))
        first = self.asked[0]
        self.assertLessEqual(drew_of(first), 1, first)
        self.assertEqual(0, shown_of(first), first)

    def test_the_following_stopped_twelve_seconds_and_started_again_counts_from_the_return(self) -> None:
        a = self.between(0, self.mark("A.stop")["t"])
        b = self.between(self.mark("B.start")["t"], self.mark("B.gone")["t"])
        self.assertEqual(3, len(a), a)
        self.assertEqual(4, len(b), b)
        self.assertGreaterEqual(b[0]["t"] - a[-1]["t"], 12000, "the case is real: 12 s away")
        self.assertLessEqual(drew_of(b[0]), 50, b[0])                 # counts from the return...
        self.assertLessEqual(drew_of(b[1]), 50, b[1])
        self.assertEqual(1, shown_of(b[1]), b[1])                     # ...and is counted from its first frame
        for q in self.phase("P1"):
            self.assertLessEqual(drew_of(q), 1100, q)                 # the pace and a tick, never the absence
        self.assertEqual([], replay(self.phase("P1")))

    def test_the_following_that_ended_because_no_map_is_shown_also_clears_the_clock(self) -> None:
        b = self.between(self.mark("B.start")["t"], self.mark("B.gone")["t"])
        c = self.between(self.mark("C.start")["t"], self.mark("C.start")["t"] + 1500)
        self.assertGreaterEqual(c[0]["t"] - b[-1]["t"], 12000, "12 s after B's own ending")
        self.assertLessEqual(drew_of(c[0]), 50, c[0])
        self.assertLessEqual(drew_of(c[1]), 50, c[1])

    def test_no_frame_is_asked_for_while_nothing_is_followed(self) -> None:
        # The guard the behaviour tests cannot give: a leaked loop would also keep drew small.
        self.assertEqual(self.mark("A.stop")["requested"], self.mark("B.start")["requested"], "A stopped, B not begun")
        self.assertEqual(self.mark("B.gone")["requested"], self.mark("C.start")["requested"], "B ended by itself")
        self.assertEqual(self.mark("C.stop")["requested"], self.mark("D.start")["requested"])
        self.assertEqual(self.mark("E.stop")["requested"], self.mark("F.start")["requested"])
        # ...and the loop really ran while A was followed: a frame asked for from every frame,
        # 60 a second on the 16 ms ticker, for 2.6 s.
        self.assertGreaterEqual(self.mark("A.stop")["requested"], 100, self.mark("A.stop"))

    def test_one_answer_held_nine_and_a_half_seconds_writes_no_line(self) -> None:
        c = self.phase("P2")
        landed = [m for m in self.marks if m["name"] == "landed" and m["held_ms"] == 9500][0]
        after = [q for q in c if q["t"] > landed["t"]]
        before = [q for q in c if q["t"] <= landed["t"]]
        self.assertGreaterEqual(after[0]["t"] - before[-1]["t"], 10000, "the case is real: 10 s between questions")
        self.assertLessEqual(drew_of(after[0]), 50, after[0])
        self.assertEqual(1, shown_of(after[0]), after[0])
        self.assertEqual([], replay(c))

    def test_a_frozen_engine_still_writes_its_stop_line_and_its_again_line(self) -> None:
        frozen, thawed = self.mark("frozen"), self.mark("thawed")
        # The freeze ends with the first frame drawn again (the ticker's first delivery after
        # the let-go, up to 16 ms later); a question in the same few ms as that frame reads
        # either way, so it is left out of both sides.
        while_frozen = self.between(frozen["t"], thawed["t"])
        after = self.between(thawed["t"] + 20, self.mark("C.stop")["t"])
        # 15 s frozen; the last question while frozen comes up to a pace before the thaw.
        self.assertGreaterEqual(drew_of(while_frozen[-1]), 13900, while_frozen[-1])
        self.assertLess(drew_of(after[0]), drew_of(while_frozen[-1]), "a frame drawn takes the count back")
        self.assertLessEqual(drew_of(after[0]), 50, after[0])                # frames every 16 ms again
        lines = replay(self.phase("P3"))
        self.assertEqual(2, len(lines), lines)
        stop = [q for q in while_frozen if drew_of(q) >= 10000][0]
        self.assertLessEqual(abs((stop["t"] - drew_of(stop)) - frozen["lastDelivered"]), 2, "since the last real frame")
        self.assertEqual(f"the map has not drawn for 10 s (since {local(at((stop['t'] - drew_of(stop)) / 1000.0))})",
                         lines[0])
        again = re.fullmatch(r"the map is drawing again after (\d+) s", lines[1])
        self.assertIsNotNone(again, lines[1])
        # 15 s from the last real frame to the first drawn again; the line counts to the
        # first question after that frame, which comes within a pace of it: 15 or 16.
        self.assertEqual(15, round((thawed["frame"] - frozen["lastDelivered"]) / 1000.0), (thawed, frozen))
        self.assertIn(int(again.group(1)), (15, 16), lines[1])

    def test_an_old_followings_late_answer_touches_nothing_the_new_one_reads(self) -> None:
        # D's held answer lands while E has run 11.5 s: with one clock for the document,
        # D's ending would null E's last frame and E's next question would say 12 s.
        e_start, e_stop = self.mark("E.start"), self.mark("E.stop")
        landed = [m for m in self.marks if m["name"] == "landed" and m["held_ms"] == 12000][0]
        self.assertGreaterEqual(landed["t"] - e_start["t"], 10500, "the race is real")
        self.assertLess(landed["t"], e_stop["t"])
        after = self.between(landed["t"], e_stop["t"])
        self.assertGreaterEqual(len(after), 2, after)
        for q in after:
            self.assertLessEqual(drew_of(q), 50, q)
            self.assertEqual(1, shown_of(q), q)
        self.assertEqual([], replay(self.phase("P4")))

    def test_a_return_while_the_engine_is_frozen_writes_no_line_until_a_frame_comes(self) -> None:
        f_stop, g_start, let_go, thawed = self.mark("F.stop"), self.mark("G.start"), self.mark("let go again"), self.mark("thawed again")
        frozen = self.mark("frozen again")
        rule = Rule()
        replay(self.between(self.mark("F.start")["t"], f_stop["t"]), rule)
        self.assertEqual(1, len(rule.lines), rule.lines)                       # F's stop line, before the visit
        self.assertTrue(rule.lines[0].startswith("the map has not drawn for 10 s (since "), rule.lines)
        self.assertGreaterEqual(g_start["t"] - f_stop["t"], 19990, "20 s away (the marks are rounded to the ms)")
        g_first_ten = self.between(g_start["t"], g_start["t"] + 10500)
        self.assertGreaterEqual(len(g_first_ten), 10, g_first_ten)
        replay(g_first_ten, rule)
        self.assertEqual(1, len(rule.lines), "no line for 10 s: nothing drawn, so nothing said")
        self.assertEqual(0, drew_of(g_first_ten[0]), g_first_ten[0])          # counts from the return
        self.assertTrue(all(shown_of(q) == 0 for q in g_first_ten if drew_of(q) < 10000), g_first_ten)
        replay(self.between(g_start["t"] + 10500, let_go["t"]), rule)
        self.assertEqual(1, len(rule.lines), "still frozen: no second stop line while one is open")
        replay(self.between(let_go["t"], self.mark("G.stop")["t"]), rule)
        self.assertEqual(2, len(rule.lines), rule.lines)
        again = re.fullmatch(r"the map is drawing again after (\d+) s", rule.lines[1])
        self.assertIsNotNone(again, rule.lines[1])
        # From the last real frame under F to the first drawn again under G (about 44 s here),
        # counted to the first question after that frame - within a pace of it.
        expected = round((thawed["frame"] - frozen["lastDelivered"]) / 1000.0)
        self.assertIn(int(again.group(1)), (expected, expected + 1), (rule.lines[1], expected))

    def test_the_whole_run_writes_exactly_the_frozen_pairs(self) -> None:
        rule = Rule()
        replay(self.phase("P1") + self.phase("P2") + self.phase("P3"), rule)
        self.assertEqual(2, len(rule.lines), rule.lines)
        replay(self.phase("P4"), rule)
        self.assertEqual(2, len(rule.lines), "nothing from the race")
        replay(self.phase("P5"), rule)
        self.assertEqual(4, len(rule.lines), rule.lines)
        self.assertEqual(["stop", "again", "stop", "again"],
                         ["stop" if x.startswith("the map has not drawn") else "again" for x in rule.lines])


class TheLoopIsTheClockTests(unittest.TestCase):
    """The shape of the fix, read from the page's files."""

    def setUp(self) -> None:
        self.map = (WEB / "map.js").read_text(encoding="utf-8")
        start = self.map.index("  function followHim(")
        self.following = self.map[start:self.map.index("\n  }\n", start) + 4]
        start = self.map.index("  function drawing(")
        self.drawing = self.map[start:self.map.index("\n  }\n", start) + 4]

    def test_drawing_asks_for_no_frame_of_its_own(self) -> None:
        self.assertNotIn("requestAnimationFrame", self.drawing)
        self.assertIn("&& (lastDrawn !== null || since >= SHOWN_FOR_MS)", self.drawing, "speaks only once it has drawn")

    def test_the_following_owns_the_loop_and_the_clock(self) -> None:
        self.assertIn("var lastFrame = null, frame = null;", self.following)
        self.assertIn("frame = requestAnimationFrame(drew);", self.following)
        self.assertIn("cancelAnimationFrame(frame)", self.following)
        self.assertIn("drawing(began, lastFrame)", self.following)
        self.assertIn("return { stop: end };", self.following)
        self.assertEqual(2, self.following.count("{ end(); return; }"), "both of tick's checks end the same way")
        self.assertEqual(self.map.count("lastFrame"), self.following.count("lastFrame"), "the clock is the following's alone")
        self.assertNotIn("var lastFrame", self.map[self.map.index("var PAGE_ID"):self.map.index("  function followHim(")])

    def test_no_timer_loop_anywhere_in_the_map(self) -> None:
        self.assertNotIn("setInterval", self.map)

    def test_the_map_window_follows_once_as_before(self) -> None:
        window = (WEB / "mapwindow.js").read_text(encoding="utf-8")
        self.assertEqual(1, window.count("window.compassMap.followHim("))
        self.assertIn("function () { return true; }", window)


if __name__ == "__main__":
    unittest.main()
