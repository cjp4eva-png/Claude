"""A landing never calls a running question off (block 27, section 1; list items 146 and
152; the check of block 26, Finding 1).

His case of 26 September 15:45: 250 Zephyrite Supply Boxes opened while the Drops tab
held "Quartz Crystal" across 24 to 26 September - a view with no 26 September day on it.
Every landing was the first row of a day the page did not have, so the page asked the
whole tab again, once per landing, and each question called off the one before (block
26's AbortController): 170 asked, 168 called off, none answered after the first - 0 of
248 landings shown, in four replays.  The same with a search across every day when today
was judged again during it: 185 asked in 420 s, 184 called off, 0 answered.

Now only his own new question calls the old one off (Enter or the clear cross, a date,
the tick box, the filter, the worth boxes).  A landing adds its rows to the view it is
on: for a day the page does not have, the append answer brings that day whole, its
heading and counts in the server's words, and the page puts it at its place.  Today
judged again while a question runs asks once more after its answer - three re-judges,
one ask - and at once when none runs.  An answer never loses a row that landed while
it ran.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from compass.blackbox import today
from tests.compass_support import rows_of
from tests.page_files import WEB, page_files
from tests.test_a_reload_lands_on_its_tab import served
from tests.test_alerts_sound_at_once import DAGGER, DUST, a_line, a_window, message, now_stamp
from tests.test_the_map_engine_redraws import edge
from tests.test_the_page_asks_again_for_its_files import printed

from tests.compass_support import midday_clock_off, midday_clock_on

#: Its lines land "minutes ago" on the clock of today's noon, whatever the hour it runs at (block 34,
#: section 11e; the check of 3ac3cd2, Finding 6: at 00:10, 15 tests of these files failed).
setUpModule, tearDownModule = midday_clock_on, midday_clock_off


class TheAppendAnswerBringsANewDayWholeTests(unittest.TestCase):
    """The server: a page that says it does not have the day (have=0) gets the day whole."""

    def setUp(self) -> None:
        self.app = a_window()
        self.addCleanup(self.app._stop.set)

    def test_a_day_the_page_lacks_comes_with_its_heading_and_counts(self) -> None:
        self.app.heard_at_once(a_line(message(now_stamp(-2), {DUST: 3})))
        self.app.drops_screen()
        self.app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1}), ordinal=2))
        whole = self.app.drops_screen(search="Dagger")
        day = whole["days"][0]
        # The page held the day before the dagger landed as a view with no today on it:
        # asked after a stamp older than both rows, the whole day comes, as the tab builds it.
        fresh = self.app.drops_since(day=today(), after="2000-01-01T00:00:00+00:00", search="Dagger", have=False,
                                     view={"from": today(), "to": today(), "shown": "0", "drops": "0"})
        self.assertEqual(["Viper's Abomination Dagger"], [r["name"] for r in fresh["rows"]])
        said = fresh["whole_day"]
        self.assertEqual(day["heading"], said["heading"], "the heading the whole tab would write")
        for key in ("day", "shown", "read", "recorded", "drops"):
            self.assertEqual(day[key], said[key], key)
        self.assertEqual(whole["count"], fresh["count"], "the count line for the view, from the one function")

    def test_a_page_that_has_the_day_gets_only_what_landed(self) -> None:
        self.app.heard_at_once(a_line(message(now_stamp(-2), {DUST: 3})))
        held = self.app.drops_screen()
        newest = max(row["at"] for row in rows_of(held))
        self.app.heard_at_once(a_line(message(now_stamp(), {DAGGER: 1}), ordinal=2))
        fresh = self.app.drops_since(day=today(), after=newest)
        self.assertEqual(["Viper's Abomination Dagger"], [r["name"] for r in fresh["rows"]])
        self.assertIsNone(fresh["whole_day"])

    def test_a_landing_the_view_does_not_hold_changes_nothing(self) -> None:
        self.app.heard_at_once(a_line(message(now_stamp(), {DUST: 3})))
        fresh = self.app.drops_since(day=today(), after="", search="Dagger", have=False)
        self.assertEqual([], fresh["rows"])
        self.assertIsNone(fresh["whole_day"], "nothing of the day matches: no day to put on the page")


def the_words() -> dict:
    """The headings and count lines of the made window, by the server's one rule: 26 September
    ("today" at the made moment) with 0 to 40 rows, the two past days with one row each, and
    the search's count line for 0 to 40 rows."""
    import datetime as _dt

    from compass.screens import drops as screen

    now = _dt.datetime(2026, 9, 26, 19, 45, tzinfo=_dt.timezone.utc)
    return {"today": [screen.day_heading("2026-09-26", shown=n, read=4998 + n, recorded=4998 + n, drops=n, now=now)
                      for n in range(41)],
            "past": {day: screen.day_heading(day, shown=1, read=recorded, recorded=recorded, drops=1, now=now)
                     for day, recorded in (("2026-09-25", 900), ("2026-09-24", 800))},
            "said": [screen.count_words(rows=n, drops=n, since="2026-09-24", until="2026-09-26", now=now,
                                        search="Quartz Crystal") for n in range(41)]}


FAKE = """
<script>
  window.__asks = [];                 // every /api/drops question: its url, and what became of it
  window.__sinces = [];
  window.__judged = 1;                // today's judging, as the window numbers it
  window.__slow = 0;                  // ms before a whole-tab question answers
  window.__today = [];                // the rows that landed on 26 September, oldest first
  function row(key, day, at, name) {
    return { time: at.slice(11, 19), time_full: "", day: day, icon: "", name: name || "Quartz Crystal",
             rarity: "Basic", currency: false, item_id: 43773, currency_id: 0, quantity: 1, worth: 12,
             worth_text: "", basis: "buy order", kind: "drop", key: key, at: at, from: "a Zephyrite Supply Box",
             who: "Remamis", magic_find: 327, magic_find_text: "327" };
  }
  window.__row = row;
  window.__words = __WORDS__;       // the server's own words (the_words, below)
  var PAST = [
    { day: "2026-09-25", words: "Friday 25 September", rows: [row("q25", "2026-09-25", "2026-09-25T17:48:54+00:00")],
      shown: 1, recorded: 900, read: 900, drops: 1, heading: window.__words.past["2026-09-25"], read_at: "" },
    { day: "2026-09-24", words: "Thursday 24 September", rows: [row("q24", "2026-09-24", "2026-09-24T12:00:00+00:00")],
      shown: 1, recorded: 800, read: 800, drops: 1, heading: window.__words.past["2026-09-24"], read_at: "" }];
  // Every word the made window says is the server's own, written by its one rule
  // (screens.drops.day_heading and count_words) for each count the test reaches.
  function today(rows) {            // 26 September as the window builds it, from these rows
    return { day: "2026-09-26", words: "today", rows: rows.slice().reverse(), shown: rows.length,
             recorded: 4998 + rows.length, read: 4998 + rows.length, drops: rows.length, read_at: "",
             heading: window.__words.today[rows.length] };
  }
  function said(n) { return window.__words.said[n]; }
  function drops(q, landed) {        // the whole tab, as the window answered it when asked
    var days = JSON.parse(JSON.stringify(PAST));
    if (landed.length) days.unshift(today(landed));
    var shown = days.reduce(function (n, d) { return n + d.rows.length; }, 0);
    return { title: "Drops", subline: "", live: false, every_seconds: 0,
      filters: [{ key: "all", label: "all", on: true }], columns: [{ key: "time", label: "time" }],
      since: "2026-09-24", until: "2026-09-26", from_label: "from", to_label: "to", search: q,
      search_label: "search the feed: an item's name", at_least: 0, worth_label: "worth at least", searched: "",
      which: "all", range_words: "", searching: "searching the feed for {q}", count: said(shown),
      fold_at: 300, more_word: "{count} more", folded_today: "{folded} folded today",
      folded_that_day: "{folded} folded that day", use_these_dates: "use these dates", today: "2026-09-26",
      days: days, shown: shown, drops: shown, record_mark: "", moved_says: "moved", vendor_mark: "vendor",
      empty: "", none: "", today_judged: window.__judged };
  }
  function since(full) {             // what landed after the page's newest, for its view
    var arg = function (name) { var m = new RegExp("[?&]" + name + "=([^&]*)").exec(full); return m ? decodeURIComponent(m[1]) : ""; };
    var have = arg("have") !== "0", after = arg("after");
    var rows = window.__today.filter(function (r) { return !have || r.at > after; }).reverse();
    var whole = have || !rows.length ? null : today(window.__today);
    return { day: "2026-09-26", rows: rows, whole_day: whole, today_judged: window.__judged,
             newest: window.__today.length ? window.__today[window.__today.length - 1].at : after,
             heading: today(window.__today).heading, recorded: 4998 + window.__today.length,
             count: said(Number(arg("shown")) + rows.length) };
  }
  window.fetch = function (url, o) {
    var full = String(url), path = full.split("?")[0];
    var asked = { url: full, done: false, calledOff: false };
    var body = {}, wait = 20;
    if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "x", load_seconds: 1 };
    else if (path === "/api/drops") {
      window.__asks.push(asked);
      var m = /[?&]q=([^&]*)/.exec(full);
      body = drops(m ? decodeURIComponent(m[1]) : "", window.__today.slice());   // today as it was when asked
      wait = window.__slow || 20;
    } else if (path === "/api/drops/since") {
      window.__sinces.push(full);
      body = since(full);
    } else if (path === "/api/stamps") body = { stamps: { drops: "s1" } };
    else if (path === "/api/heard") return new Promise(function () {});   // never: the test tells the page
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
  function count() { var c = document.getElementById("drops-count"); return c ? c.textContent : ""; }
  function heads() { return Array.prototype.map.call(document.querySelectorAll("#drops-rows .dayhead"),
                                                     function (h) { return h.textContent; }); }
  function rows() { return document.querySelectorAll("#drops-rows .drow").length; }
  function asked() { return window.__asks.length; }
  function calledOff() { return window.__asks.filter(function (a) { return a.calledOff; }).length; }
  function lastSince() { return window.__sinces[window.__sinces.length - 1] || ""; }
  var n = 0;
  function land() {                  // one drop heard on 26 September, and the band telling the page
    n += 1;
    var at = "2026-09-26T19:45:" + (n < 10 ? "0" : "") + n + "+00:00";
    window.__today.push(window.__row("n" + n, "2026-09-26", at));
    window.compassDrops.landedNow();
  }
  (async function () {
    var said = {};
    try {
      await after(1500);
      document.getElementById("nav-drops").click();
      await after(600);
      var box = document.querySelector("#drops-controls .searchbox");
      box.value = "Quartz Crystal";
      box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      await after(300);
      said.held = { heads: heads(), rows: rows(), count: count(), asked: asked() };

      // (1) the first landing of a day the page does not have: the day whole, no question.
      var before = asked();
      land();
      await after(300);
      said.new_day = { heads: heads(), rows: rows(), count: count(), asked: asked() - before,
                       have: lastSince().indexOf("have=0") >= 0 };
      land();
      await after(300);
      said.next_on_the_day = { heads: heads(), rows: rows(), count: count(), asked: asked() - before,
                               have: lastSince().indexOf("have=1") >= 0 };

      // (2) landings while a question runs: never called off, and joined with its answer.
      window.__slow = 3000;
      before = asked();
      window.compassDrops.reload();                 // a question of the same view, running 3 s
      await after(200);
      land(); await after(300);
      land(); await after(300);
      land(); await after(300);
      var runningOff = calledOff();
      await after(3500);
      said.while_a_question_runs = { asked: asked() - before, calledOff: calledOff(), calledOffDuring: runningOff,
                                     rows: rows(), heads: heads(), count: count() };

      // (3) three re-judges while a question runs: one more question, after its answer.
      before = asked();
      window.compassDrops.reload();
      await after(200);
      window.__judged = 2; land(); await after(200);
      window.__judged = 3; land(); await after(200);
      window.__judged = 4; land(); await after(200);
      said.rejudged_during = asked() - before;
      window.__slow = 20;
      await after(4000);
      said.rejudged_after = { asked: asked() - before, calledOff: calledOff(), rows: rows() };

      // (4) a re-judge with no question running: asked at once.
      before = asked();
      window.__judged = 5; land();
      await after(300);
      said.rejudged_idle = { asked: asked() - before, rows: rows() };

      // (5) his new question calls the old one off.
      window.__slow = 3000;
      before = calledOff();
      window.compassDrops.reload();
      await after(200);
      box.value = "Quartz";
      box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      await after(3500);
      said.his_new_question = { calledOff: calledOff() - before, count: count() };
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
        root = Path(tempfile.mkdtemp(prefix="drops-landing-"))
        folder = root / "page"
        folder.mkdir()
        for name in page_files():
            shutil.copyfile(WEB / name, folder / name)
        html = (WEB / "index.html").read_text(encoding="utf-8")
        html = html.replace('src="/static/', 'src="/').replace('href="/static/', 'href="/')
        html = html.replace("<body>", "<body>" + FAKE.replace("__WORDS__", json.dumps(the_words())), 1)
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

    def test_the_held_view_has_no_day_of_the_landing(self) -> None:
        held = self.said["held"]
        self.assertEqual(2, len(held["heads"]), held)
        self.assertNotIn("today", " ".join(held["heads"]))

    def test_a_landing_on_a_day_not_on_the_page_adds_the_heading_and_the_row_with_no_question(self) -> None:
        said = self.said["new_day"]
        self.assertEqual(0, said["asked"], "no /api/drops for a new day")
        self.assertTrue(said["have"], "the page said it did not have the day")
        self.assertEqual("today · 1 of 4,999 recorded · 1 drop among them", said["heads"][0], "at its place: first")
        self.assertEqual(3, len(said["heads"]))
        self.assertEqual(3, said["rows"])
        self.assertEqual("3 rows match Quartz Crystal, 24 to 26 September", said["count"])

    def test_the_next_landing_goes_on_top_of_that_day(self) -> None:
        said = self.said["next_on_the_day"]
        self.assertEqual(0, said["asked"])
        self.assertTrue(said["have"], "the page says it has the day now")
        self.assertEqual(4, said["rows"])
        self.assertEqual("today · 2 of 5,000 recorded · 2 drops among them", said["heads"][0])
        self.assertEqual("4 rows match Quartz Crystal, 24 to 26 September", said["count"])

    def test_landings_while_a_question_runs_never_call_it_off_and_are_kept(self) -> None:
        said = self.said["while_a_question_runs"]
        self.assertEqual(0, said["calledOffDuring"])
        self.assertEqual(0, said["calledOff"])
        self.assertEqual(1, said["asked"], "the one question, answered")
        # Its answer read today before the three landed: they are joined to it, with
        # the server's heading and count line.
        self.assertEqual(7, said["rows"], said)
        self.assertEqual("today · 5 of 5,003 recorded · 5 drops among them", said["heads"][0])
        self.assertEqual("7 rows match Quartz Crystal, 24 to 26 September", said["count"])

    def test_three_rejudges_while_a_question_runs_ask_once_after_its_answer(self) -> None:
        self.assertEqual(1, self.said["rejudged_during"], "only the running question")
        after = self.said["rejudged_after"]
        self.assertEqual(2, after["asked"], "the running one, then one more")
        self.assertEqual(0, after["calledOff"])
        self.assertEqual(10, after["rows"], "every landing on the page")

    def test_a_rejudge_with_no_question_running_asks_at_once(self) -> None:
        said = self.said["rejudged_idle"]
        self.assertEqual(1, said["asked"])
        self.assertEqual(11, said["rows"])

    def test_his_new_question_calls_the_old_one_off(self) -> None:
        said = self.said["his_new_question"]
        self.assertEqual(1, said["calledOff"])
        self.assertIn("Quartz", said["count"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
