"""Block 29, section 4, in the page: 1,000 landings in 10 s bring a handful of append questions,
never one per landing; every row reaches the page; an answer that carries a new judging of
today is followed by the next held question at once, never after the quick-answer pause.

The real index.html and scripts, in Edge's engine, against a made window: the held question
answered at once while drops keep landing (as the window answers it under a flood), the
append question answered with what changed since the number the page names.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from tests.page_files import WEB, page_files
from tests.test_a_reload_lands_on_its_tab import served
from tests.test_the_map_engine_redraws import edge
from tests.test_the_page_asks_again_for_its_files import printed

FAKE = """
<script>
  window.__rows = [];               // today's rows as the window keeps them, oldest first, each with its number
  window.__seq = 0;                 // the kept day's number
  window.__heard = 0;               // the held question's counter
  window.__judged = 1;              // today's judging
  window.__since = [];              // every append question: when, and the number it named
  window.__held = [];               // every held question: when it was asked, when answered
  function row(n) {
    var at = "2026-09-27T12:" + String(10 + Math.floor(n / 600)).padStart(2, "0") + ":" +
             String(Math.floor(n / 10) % 60).padStart(2, "0") + "." + String(n % 10) + "000000+00:00";
    return { time: at.slice(11, 19), time_full: "", day: "2026-09-27", icon: "", name: "Quartz Crystal",
             rarity: "Basic", currency: false, item_id: 43773, currency_id: 0, quantity: 1, worth: 12,
             worth_text: "", basis: "buy order", kind: "drop", key: "k" + n, at: at, from: "opened", who: "Remamis",
             magic_find: 405, magic_find_text: "405", waiting: "", not_a_drop: "", record: "" };
  }
  window.__land = function () {
    var n = window.__rows.length;
    window.__seq += 1;
    window.__rows.push({ seq: window.__seq, row: row(n) });
    window.__heard += 1;
  };
  function words(n) { return n + " shown today"; }
  function drops() {
    var rows = window.__rows.map(function (x) { return x.row; }).reverse();
    return { title: "Drops", subline: "", live: false, every_seconds: 0,
      filters: [{ key: "all", label: "all", on: true }], columns: [{ key: "time", label: "time" }],
      since: "2026-09-27", until: "2026-09-27", from_label: "from", to_label: "to", search: "",
      search_label: "search", at_least: 0, worth_label: "worth at least", searched: "", which: "all",
      range_words: "", searching: "searching the feed for {q}", count: words(rows.length),
      fold_at: 300, more_word: "{count} more", folded_today: "{folded} folded today",
      folded_that_day: "{folded} folded that day", use_these_dates: "use these dates", today: "2026-09-27",
      // A day with nothing in it has no heading, as the window builds the tab: the first
      // landing then comes as the day whole (have=0), and the page is numbered after it.
      days: rows.length ? [{ day: "2026-09-27", words: "today", rows: rows, shown: rows.length, recorded: rows.length,
                             read: rows.length, drops: rows.length, heading: "today", read_at: "" }] : [],
      shown: rows.length, drops: rows.length, record_mark: "", moved_says: "moved", vendor_mark: "vendor",
      empty: "", none: "", today_judged: window.__judged, today_seq: window.__seq };
  }
  function since(full) {
    var arg = function (name) { var m = new RegExp("[?&]" + name + "=([^&]*)").exec(full); return m ? decodeURIComponent(m[1]) : ""; };
    var changed = Number(arg("changed") || -1), have = arg("have") !== "0";
    window.__since.push({ at: Date.now(), changed: changed, have: have });
    var n = window.__rows.length;
    if (!have) {                     // the day whole, as the window answers a page without it
      var all = window.__rows.map(function (x) { return x.row; }).reverse();
      return { day: "2026-09-27", rows: all, seq: window.__seq, today_judged: window.__judged,
               newest: n ? window.__rows[n - 1].row.at : "", heading: "today", count: words(n),
               whole_day: n ? { day: "2026-09-27", words: "today", heading: "today", shown: n, read: n,
                                recorded: n, drops: n, read_at: "" } : null };
    }
    var rows = window.__rows.filter(function (x) { return x.seq > changed; }).map(function (x) { return x.row; }).reverse();
    return { day: "2026-09-27", rows: rows, gone: [], seq: window.__seq, today_judged: window.__judged,
             newest: n ? window.__rows[n - 1].row.at : "", heading: "today", count: words(n), shown: n, drops: n,
             day_counts: { shown: n, read: n, recorded: n, drops: n } };
  }
  function heard(full) {
    var arg = function (name) { var m = new RegExp("[?&]" + name + "=([^&]*)").exec(full); return m ? decodeURIComponent(m[1]) : ""; };
    var after = Number(arg("after")), judged = Number(arg("judged"));
    var asked = { at: Date.now(), answered: 0 };
    window.__held.push(asked);
    return new Promise(function (go) {
      (function look() {
        if (window.__heard > after || (judged >= 0 && window.__judged > judged)) {
          asked.answered = Date.now();
          asked.judgedOnly = !(window.__heard > after);
          return go({ seq: window.__heard, landed: window.__heard > after, band: null, today_judged: window.__judged });
        }
        setTimeout(look, 5);
      })();
    });
  }
  window.fetch = function (url, o) {
    var full = String(url), path = full.split("?")[0];
    var body = null;
    if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "x", load_seconds: 1 };
    else if (path === "/api/drops") body = drops();
    else if (path === "/api/drops/since") body = since(full);
    else if (path === "/api/stamps") body = { stamps: { drops: "s1" } };
    else if (path === "/api/band") body = { band: null };
    var promise = path === "/api/heard" ? heard(full) : Promise.resolve(body || {});
    return promise.then(function (answer) {
      return new Promise(function (go) {
        setTimeout(function () {
          go({ ok: true, status: 200, headers: { get: function () { return ""; } },
               json: function () { return Promise.resolve(answer); } });
        }, 20);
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
  (async function () {
    var said = {};
    try {
      await after(1500);
      document.getElementById("nav-drops").click();
      await after(800);
      said.opened = count();
      var asked = window.__since.length, started = Date.now();
      for (var n = 0; n < 1000; n++) { window.__land(); await after(10); }
      said.flood_seconds = (Date.now() - started) / 1000;
      said.asked_during = window.__since.length - asked;
      await after(3000);
      said.asked = window.__since.length - asked;
      said.count = count();
      said.whole_first = window.__since.length > asked && !window.__since[asked].have;
      said.numbered_after = window.__since.slice(asked + 1).every(function (x) { return x.have && x.changed >= 0; });
      // A new judging of today with nothing landed: the next held question at once.
      window.__judged = 2;
      await after(2000);
      var i = window.__held.findIndex(function (h) { return h.judgedOnly; });
      var answered = i >= 0 ? window.__held[i].answered : 0;
      var next = i >= 0 && window.__held[i + 1] ? window.__held[i + 1].at : 0;
      said.rejudge_next_ms = answered && next ? next - answered : null;
    } catch (e) { said.threw = String(e && e.stack || e); }
    said.errors = window.__errors;
    document.getElementById("out").textContent = JSON.stringify(said);
  })();
</script>
"""


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class ThePageAsksInBatchesTests(unittest.TestCase):
    said: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        browser = edge()
        if browser is None:                     # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        root = Path(tempfile.mkdtemp(prefix="drops-batches-"))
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

    def test_a_thousand_landings_are_a_handful_of_append_questions(self) -> None:
        print(f"[batches] 1,000 landings in {self.said['flood_seconds']:.1f} s: {self.said['asked_during']} append "
              f"questions during, {self.said['asked']} in all")
        self.assertLessEqual(self.said["asked"], 15, "about one a second, never one per landing")
        self.assertGreater(self.said["asked"], 3)

    def test_every_row_reached_the_page(self) -> None:
        self.assertEqual("1000 shown today", self.said["count"])

    def test_the_first_landing_brings_the_day_whole_and_the_rest_are_numbered(self) -> None:
        self.assertTrue(self.said["whole_first"], "an empty today has no day on the page: it comes whole")
        self.assertTrue(self.said["numbered_after"], "then every question names where the kept day stood")

    def test_a_new_judging_is_followed_by_the_next_held_question_at_once(self) -> None:
        self.assertIsNotNone(self.said["rejudge_next_ms"])
        self.assertLess(self.said["rejudge_next_ms"], 200, "never the 5-second pause")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
