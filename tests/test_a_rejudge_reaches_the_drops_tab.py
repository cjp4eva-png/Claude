"""The band's held question tells the Drops tab when today was judged again (block 28,
section 6; list item 164; the check of block 27, Finding 3; its report's Finding 12).

The held question /api/heard woke only when a drop was heard on this PC, and the Drops
tab's 2-second poll runs only where Black Box's own live file is - on neither PC now.  So
a re-judge of today (a new read of what he holds, the ledger, this PC's own read, a drop
heard elsewhere: every 1 to 3 minutes on his window) reached the page only when a landing
followed it; a row whose verdict it changed stayed as it was on the tab until the next
drop.  In the check's burst run on DEDICATED-PC's shape today was judged again at 05:54:18
and the page never learnt of it.

Now the held question also wakes when today is judged again: the page names the newest
judging it has heard of, and the answer carries the window's own.  The band hands a moved
one to the Drops tab, which takes it as an append answer with no rows - one ask, at once or
after the question that runs; the band itself is unchanged; a page on another tab asks
nothing.  An answer that carries a new judging never starts the quick-answer pause (block 29,
section 4: a re-judge in the middle of a burst kept the page deaf for 5 s); the pause stays
for an answer with nothing new at all.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from tests.page_files import WEB, page_files
from tests.test_a_reload_lands_on_its_tab import served
from tests.test_alerts_sound_at_once import DAGGER, DUST, a_line, a_window, message, now_stamp
from tests.test_the_map_engine_redraws import edge
from tests.test_the_page_asks_again_for_its_files import printed

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off


class TheHeldQuestionWakesForAReJudgeTests(unittest.TestCase):
    """The window: /api/heard's wait and answer."""

    def setUp(self) -> None:
        self.app = a_window()
        self.addCleanup(self.app._stop.set)
        self.app.heard_at_once(a_line(message(now_stamp(-2), {DUST: 3})))
        self.app.drops_screen()                  # today kept: judged once
        self.seq = self.app.heard_since(0, wait=0)["seq"]
        self.judged = self.app.heard_since(0, wait=0)["today_judged"]

    def held(self, **ask) -> tuple[dict, list[float], threading.Thread]:  # noqa: ANN003
        said: dict = {}
        took: list[float] = []

        def run() -> None:
            started = time.monotonic()
            said.update(self.app.heard_since(self.seq, **ask))
            took.append(time.monotonic() - started)

        waiting = threading.Thread(target=run)
        waiting.start()
        return said, took, waiting

    def test_the_answer_carries_todays_judging(self) -> None:
        self.assertGreaterEqual(self.judged, 1)
        self.assertEqual(self.app._today_builds, self.judged)
        from compass.blackbox import today

        fresh = self.app.drops_since(day=today(), after="2000-01-01T00:00:00+00:00")
        self.assertEqual(fresh["today_judged"], self.judged, "the number the append answer carries")

    def test_a_rejudge_with_no_landing_wakes_it(self) -> None:
        said, took, waiting = self.held(wait=10, judged=self.judged)
        time.sleep(0.3)
        started = time.monotonic()
        self.app.drops_today_stale("a new read of what he holds")
        waiting.join(8)
        self.assertFalse(said.get("landed"), "nothing landed: the band stays as it is")
        self.assertIsNone(said.get("band"))
        self.assertEqual(self.judged + 1, said.get("today_judged"))
        self.assertLess(time.monotonic() - started, 5.0, "within the held question's wait")

    def test_it_wakes_once_per_change(self) -> None:
        said, took, waiting = self.held(wait=10, judged=self.judged)
        time.sleep(0.2)
        self.app.drops_today_stale("the ledger")
        waiting.join(8)
        # The page names the judging it has heard of now: the next question holds.
        again, took, waiting = self.held(wait=0.8, judged=said["today_judged"])
        waiting.join(5)
        self.assertGreaterEqual(took[0], 0.75, "held its whole wait: no second wake for one change")
        self.assertFalse(again["landed"])
        self.assertEqual(said["today_judged"], again["today_judged"])

    def test_with_nothing_to_say_it_holds_its_wait(self) -> None:
        from compass.server import AppState

        self.assertEqual(25.0, AppState.HEARD_WAIT_SECONDS, "a quiet question is held 25 s")
        said, took, waiting = self.held(wait=1.0, judged=self.judged)
        waiting.join(5)
        self.assertGreaterEqual(took[0], 0.95)
        self.assertEqual({"seq": self.seq, "landed": False, "band": None, "today_judged": self.judged}, said)

    def test_a_landing_still_answers_at_once(self) -> None:
        said, took, waiting = self.held(wait=10, judged=self.judged)
        time.sleep(0.2)
        started = time.monotonic()
        self.app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1}), ordinal=2))
        waiting.join(5)
        self.assertTrue(said.get("landed"))
        self.assertEqual("Viper's Abomination Dagger", said["band"]["name"])
        self.assertLess(time.monotonic() - started, 2.0)

    def test_a_page_that_names_no_judging_waits_on_hearing_alone(self) -> None:
        said, took, waiting = self.held(wait=1.0)
        time.sleep(0.2)
        self.app.drops_today_stale("the ledger")
        waiting.join(5)
        self.assertGreaterEqual(took[0], 0.95, "an older page's question is not woken by a re-judge")
        self.assertFalse(said["landed"])


FAKE = """
<script>
  window.__asks = [];                 // every /api/drops question: its url, and what became of it
  window.__sinces = [];               // every /api/drops/since question
  window.__heard = [];                // every held question: its url, when, and how to answer it
  window.__judged = 1;                // today's judging, as the window numbers it
  window.__slow = 0;                  // ms before a whole-tab question answers
  function row(key, at) {
    return { time: at.slice(11, 19), time_full: "", day: "2026-09-26", icon: "", name: "Quartz Crystal",
             rarity: "Basic", currency: false, item_id: 43773, currency_id: 0, quantity: 1, worth: 12,
             worth_text: "", basis: "buy order", kind: "drop", key: key, at: at, from: "a Zephyrite Supply Box",
             who: "Remamis", magic_find: 327, magic_find_text: "327" };
  }
  function drops() {
    var rows = [row("r1", "2026-09-26T19:40:00+00:00")];
    return { title: "Drops", subline: "", live: false, every_seconds: 0,
      filters: [{ key: "all", label: "all", on: true }], columns: [{ key: "time", label: "time" }],
      since: "2026-09-26", until: "2026-09-26", from_label: "from", to_label: "to", search: "",
      search_label: "search the feed: an item's name", at_least: 0, worth_label: "worth at least", searched: "",
      which: "all", range_words: "", searching: "searching the feed for {q}", count: "1 shown today",
      fold_at: 300, more_word: "{count} more", folded_today: "{folded} folded today",
      folded_that_day: "{folded} folded that day", use_these_dates: "use these dates", today: "2026-09-26",
      days: [{ day: "2026-09-26", words: "today", rows: rows, shown: 1, recorded: 10, read: 10, drops: 1,
               heading: "today · 1 of 10 recorded · 1 drop among them", read_at: "" }],
      shown: 1, drops: 1, record_mark: "", moved_says: "moved", vendor_mark: "vendor",
      empty: "", none: "", today_judged: window.__judged };
  }
  window.fetch = function (url, o) {
    var full = String(url), path = full.split("?")[0];
    var asked = { url: full, done: false, calledOff: false };
    var body = {}, wait = 20;
    if (path === "/api/heard") {       // held until the test answers it
      return new Promise(function (go) {
        window.__heard.push({ url: full, at: Date.now(), answer: function (said) {
          go({ ok: true, status: 200, headers: { get: function () { return ""; } },
               json: function () { return Promise.resolve(said); } });
        } });
      });
    }
    if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "x", load_seconds: 1 };
    else if (path === "/api/band") body = { band: null };
    else if (path === "/api/drops") {
      window.__asks.push(asked);
      body = drops();
      wait = window.__slow || 20;
    } else if (path === "/api/drops/since") {
      window.__sinces.push(full);
      body = { day: "2026-09-26", rows: [], whole_day: null, today_judged: window.__judged,
               newest: "2026-09-26T19:40:00+00:00", heading: "", recorded: 10, count: "1 shown today" };
    } else if (path === "/api/stamps") body = { stamps: { drops: "s1" } };
    return new Promise(function (go, fail) {
      var timer = setTimeout(function () {
        asked.done = true;
        go({ ok: true, status: 200, headers: { get: function () { return ""; } },
             json: function () { return Promise.resolve(body); } });
      }, wait);
      if (o && o.signal) o.signal.addEventListener("abort", function () {
        clearTimeout(timer);
        asked.calledOff = true;
        asked.done = true;
        fail(new DOMException("called off", "AbortError"));
      });
    });
  };
  window.__errors = [];
  window.addEventListener("error", function (e) { window.__errors.push(String(e.message)); });
</script>
"""

DRIVE = """
<script>
  function after(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }
  function asked() { return window.__asks.length; }
  function calledOff() { return window.__asks.filter(function (a) { return a.calledOff; }).length; }
  function heard() { return window.__heard[window.__heard.length - 1]; }
  var seq = 0;
  function say(judged, landed) {      // the window answers the held question
    if (landed) seq += 1;
    window.__judged = judged;
    heard().answer({ seq: seq, landed: !!landed, band: null, today_judged: judged });
  }
  (async function () {
    var said = {};
    try {
      await after(1500);
      said.first_url = heard().url;
      say(1);                                     // the page's first question: the counter
      await after(1200);
      said.second_url = heard().url;
      document.getElementById("nav-drops").click();
      await after(1200);
      said.opened = asked();

      // (1) today judged again, nothing landed: one ask of the whole tab, no append ask.
      var before = asked(), sinces = window.__sinces.length, heardBefore = window.__heard.length;
      say(2);
      await after(300);
      said.rejudged = { asked: asked() - before, sinces: window.__sinces.length - sinces,
                        next: window.__heard.length - heardBefore, url: heard().url };

      // (2) two re-judges while a question runs: one more question, after its answer.
      window.__slow = 4000;
      before = asked();
      window.compassDrops.reload();
      await after(1200);
      say(3);
      await after(1200);
      say(4);
      await after(300);
      said.during = asked() - before;
      window.__slow = 20;
      await after(3000);
      said.after_it = { asked: asked() - before, calledOff: calledOff() };

      // (3) a landing still asks for what landed at once, and nothing whole.
      await after(1200);
      before = asked(); sinces = window.__sinces.length;
      say(4, true);
      await after(300);
      said.landed = { asked: asked() - before, sinces: window.__sinces.length - sinces };

      // (4) an answer that comes back at once with a new judging: the next question at once;
      // one that comes back at once with nothing new at all: the pause before the next.
      heardBefore = window.__heard.length;
      before = asked();
      say(5);                                     // asked a moment ago: a quick answer, judged again
      await after(1000);
      said.quick = { asked: asked() - before, nextWithin1s: window.__heard.length - heardBefore };
      heardBefore = window.__heard.length;
      say(5);                                     // ...and one with nothing new at all
      await after(1000);
      said.quick.emptyNextWithin1s = window.__heard.length - heardBefore;
      await after(4500);
      said.quick.emptyNextWithin55s = window.__heard.length - heardBefore;

      // (5) a page on another tab asks nothing.
      document.getElementById("nav-command").click();
      await after(1200);
      before = asked(); sinces = window.__sinces.length;
      say(6);
      await after(500);
      said.elsewhere = { asked: asked() - before, sinces: window.__sinces.length - sinces };
    } catch (e) { said.threw = String(e && e.stack || e); }
    said.errors = window.__errors;
    document.getElementById("out").textContent = JSON.stringify(said);
  })();
</script>
"""


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class ThePageTests(unittest.TestCase):
    said: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        browser = edge()
        if browser is None:                     # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        root = Path(tempfile.mkdtemp(prefix="drops-rejudge-"))
        folder = root / "page"
        folder.mkdir()
        for name in page_files():
            shutil.copyfile(WEB / name, folder / name)
        html = (WEB / "index.html").read_text(encoding="utf-8")
        html = html.replace('src="/static/', 'src="/').replace('href="/static/', 'href="/')
        html = html.replace("<body>", "<body>" + FAKE, 1)
        html = html.replace("</body>", DRIVE + '<div id="out">running</div></body>')
        (folder / "page.html").write_text(html, encoding="utf-8")
        with served(folder) as where:
            found = printed(browser, where + "/item", root / "profile")
        shutil.rmtree(root, ignore_errors=True)
        if not isinstance(found, dict):         # pragma: no cover
            raise unittest.SkipTest(f"the browser printed no page: {found!r}")
        cls.said = found

    def test_nothing_threw(self) -> None:
        self.assertNotIn("threw", self.said, self.said.get("threw"))
        self.assertEqual([], self.said["errors"])

    def test_the_page_names_the_judging_it_has_heard_of(self) -> None:
        self.assertIn("after=-1", self.said["first_url"])
        self.assertIn("judged=-1", self.said["first_url"])
        self.assertIn("judged=1", self.said["second_url"])
        self.assertEqual(1, self.said["opened"], "the tab opened: its one question")

    def test_a_rejudge_with_no_landing_asks_the_tab_once(self) -> None:
        said = self.said["rejudged"]
        self.assertEqual(1, said["asked"], said)
        self.assertEqual(0, said["sinces"], "nothing landed: no append ask")
        self.assertEqual(1, said["next"], "the held question asked again at once")
        self.assertIn("judged=2", said["url"])

    def test_rejudges_while_a_question_runs_ask_once_after_its_answer(self) -> None:
        self.assertEqual(1, self.said["during"], "only the running question")
        self.assertEqual({"asked": 2, "calledOff": 0}, self.said["after_it"])

    def test_a_landing_still_asks_at_once(self) -> None:
        self.assertEqual({"asked": 0, "sinces": 1}, self.said["landed"])

    def test_a_quick_answer_pauses_before_the_next_question_only_with_nothing_new(self) -> None:
        said = self.said["quick"]
        self.assertEqual(1, said["asked"], "the re-judge is handed on")
        self.assertEqual(1, said["nextWithin1s"], "a new judging: the next question at once (block 29, 4)")
        self.assertEqual(0, said["emptyNextWithin1s"], "nothing new at all: never at once, the page cannot spin")
        self.assertEqual(1, said["emptyNextWithin55s"])

    def test_a_page_on_another_tab_asks_nothing(self) -> None:
        self.assertEqual({"asked": 0, "sinces": 0}, self.said["elsewhere"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
