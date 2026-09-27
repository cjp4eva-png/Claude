"""The Drops search says what it searched and what it found, typing never stutters, a
date picked ticks the box, a pressed tab stays pressed through the load, and the count
line moves on every view (block 26, section 7; list items 152 and 145; his words of 26
September 15:3x: "when i press enter i have no fucking idea weather it worked or not,
there is no acknowledgement").
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from compass.screens import drops as screen
from compass.server import AppState
from tests.page_files import WEB, page_files
from tests.test_a_reload_lands_on_its_tab import served
from tests.test_the_page_asks_again_for_its_files import printed
from tests.test_the_map_engine_redraws import edge

NOW = _dt.datetime(2026, 9, 26, 20, 0, tzinfo=_dt.timezone.utc)


class TheCountLineSaysTheSearchTests(unittest.TestCase):
    def test_the_sentences_are_the_blocks_own(self) -> None:
        words = screen.count_words
        self.assertEqual("76 rows match karmic retribution, 24 to 26 September",
                         words(rows=76, drops=76, since="2026-09-24", until="2026-09-26", now=NOW,
                               search="karmic retribution"))
        self.assertEqual("1 row matches karmic retribution today",
                         words(rows=1, drops=1, since="2026-09-26", until="2026-09-26", now=NOW,
                               search="karmic retribution"))
        self.assertEqual("nothing matches karmic retribution today",
                         words(rows=0, drops=0, since="2026-09-26", until="2026-09-26", now=NOW,
                               search="karmic retribution"))
        self.assertEqual("3 rows match Mithril yesterday",
                         words(rows=3, drops=3, since="2026-09-25", until="2026-09-25", now=NOW, search="Mithril"))
        self.assertEqual("3 rows match Mithril, Thursday 24 September",
                         words(rows=3, drops=3, since="2026-09-24", until="2026-09-24", now=NOW, search="Mithril"))
        self.assertEqual("1,204 rows match Ore, 30 August to 26 September",
                         words(rows=1204, drops=9, since="2026-08-30", until="2026-09-26", now=NOW, search="Ore"))
        self.assertEqual("1,204 rows match Ore, every recorded day",
                         words(rows=1204, drops=9, since="2026-08-30", until="2026-09-26", now=NOW, search="Ore",
                               every_day=True))

    def test_his_words_exactly_as_he_typed_them(self) -> None:
        self.assertIn("KaRmIc retribution",
                      screen.count_words(rows=2, drops=2, since="2026-09-26", until="2026-09-26", now=NOW,
                                         search="KaRmIc retribution"))

    def test_no_search_is_the_count_as_ever(self) -> None:
        self.assertEqual("6,408 shown today · 3,933 drops among them",
                         screen.count_words(rows=6408, drops=3933, since="2026-09-26", until="2026-09-26", now=NOW))

    def test_the_tab_carries_the_searching_words_and_not_the_old_three(self) -> None:
        said = screen.build([], since="2026-09-24", until="2026-09-26", search="Queen", now=NOW)
        self.assertEqual("searching the feed for {q}", said["searching"])
        self.assertEqual("nothing matches Queen, 24 to 26 September", said["count"])
        for gone in ("rows_match", "one_matches", "nothing_matches"):
            self.assertNotIn(gone, said)

    def test_the_line_moves_on_every_view(self) -> None:
        """The answer that appends what landed writes the line for the view the page
        shows: one day, several, a search across every recorded day."""
        landed = [{"kind": "drop"}, {"kind": "coin"}]
        # On the day the view is of: the line says "today" by the window's own clock, and
        # the suite run past midnight read "Saturday 26 September" (block 27's whole run).
        clock = mock.patch("compass.server.utc_now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        one_day = AppState._count_for_the_view({"from": "2026-09-26", "to": "2026-09-26", "shown": "10",
                                                "drops": "4"}, landed, day="2026-09-26", search="",
                                               present=True, built={})
        several = AppState._count_for_the_view({"from": "2026-09-24", "to": "2026-09-26", "shown": "900",
                                                "drops": "400"}, landed, day="2026-09-26", search="",
                                               present=True, built={})
        every = AppState._count_for_the_view({"from": "2026-08-30", "to": "2026-09-26", "shown": "76",
                                              "drops": "76", "every": "1"}, landed[:1], day="2026-09-26",
                                             search="karmic retribution", present=True, built={})
        self.assertTrue(one_day.startswith("12 shown today · 5 drops among them"), one_day)
        self.assertIn("902 shown", several)
        self.assertIn("401 drops among them", several)
        self.assertIn(" to today", several)
        self.assertEqual("77 rows match karmic retribution, every recorded day", every)

    def test_a_page_that_does_not_say_its_view_gets_the_days_own_line(self) -> None:
        said = AppState._count_for_the_view(None, [], day="2026-09-26", search="", present=True,
                                            built={"shown": 3, "drops": 1})
        self.assertIn("3 shown", said)


#: The window's answers, made up inside the page.  /api/status says "loading" four
#: times, then loaded; /api/drops answers from window.__drops (the test swaps it).
FAKE = """
<script>
  window.__asks = [];
  window.__status = 0;
  function row(n, name) {
    return { time: "12:0" + n + ":00", time_full: "", day: "2026-09-26", icon: "", name: name || ("Thing " + n),
             rarity: "Rare", currency: false, item_id: 19700 + n, currency_id: 0, quantity: 1, worth: 100 * n,
             worth_text: "", basis: "buy order", kind: "drop", key: "k" + n,
             at: "2026-09-26T16:0" + n + ":00+00:00", from: "a kill", who: "Remamis", magic_find: 327,
             magic_find_text: "327" };
  }
  window.__rows = [row(1), row(2), row(3)];
  function drops(q) {
    var rows = q ? window.__rows.filter(function (r) { return r.name.toLowerCase().indexOf(q.toLowerCase()) >= 0; })
                 : window.__rows;
    return { title: "Drops", subline: "", live: false, every_seconds: 0,
      filters: [{ key: "all", label: "all", on: true }, { key: "drops", label: "drops", on: false }],
      columns: [{ key: "time", label: "time" }], since: "2026-09-26", until: "2026-09-26",
      from_label: "from", to_label: "to", search: q, search_label: "search the feed: an item's name",
      at_least: 0, worth_label: "worth at least", searched: "", which: "all", range_words: "today",
      searching: "searching the feed for {q}",
      count: q ? (rows.length + " rows match " + q + " today") : (rows.length + " shown today · 3 drops among them"),
      fold_at: 300, more_word: "{count} more", folded_today: "{folded} folded today",
      folded_that_day: "{folded} folded that day", use_these_dates: "use these dates", today: "2026-09-26",
      days: [{ day: "2026-09-26", words: "today", rows: rows, shown: rows.length, recorded: 3, read: 3, drops: 3,
               heading: "today · 3 recorded · 3 drops", read_at: "" }],
      shown: rows.length, drops: rows.length, record_mark: "", moved_says: "moved", vendor_mark: "vendor",
      empty: rows.length ? "" : "nothing in this range matches", none: "", today_judged: 1 };
  }
  window.fetch = function (url) {
    var full = String(url), path = full.split("?")[0];
    window.__asks.push(full);
    var body = {};
    if (path === "/api/status") {
      window.__status += 1;
      body = window.__status > 4 ? { loaded: true, stage: "", error: "", loaded_at: "x", load_seconds: 1 }
                                 : { loaded: false, stage: "reading item data", error: "", loaded_at: "" };
    } else if (path === "/api/drops") {
      var m = /[?&]q=([^&]*)/.exec(full);
      body = drops(m ? decodeURIComponent(m[1]) : "");
    } else if (path === "/api/stamps") body = { stamps: { drops: "s" + window.__asks.length } };
    var answer = { ok: true, status: 200, headers: { get: function () { return ""; } },
                   json: function () { return Promise.resolve(body); } };
    return new Promise(function (go) { setTimeout(function () { go(answer); }, 50); });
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
      await after(1000);
      said.pressed_while_loading = window.compassScreens.showing();
      await after(4000);
      said.status_asks = window.__status;
      said.when_loaded = window.compassScreens.showing();
      said.span_beside_the_box = document.querySelectorAll("#drops-controls .matchwords").length;
      // Enter, acknowledged where he looks.
      var box = document.querySelector("#drops-controls .searchbox");
      box.focus();
      box.value = "Thing 2";
      box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      said.at_once = count();
      await after(900);
      said.found = count();
      // Cleared: back to the count.
      box.value = "";
      box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      await after(900);
      said.cleared = count();
      // A row that shows the same thing is the same node.
      var first = document.querySelector("#drops-rows .drow");
      first.__mark = "kept";
      window.compassDrops.reload();
      await after(600);
      said.same_node = document.querySelector("#drops-rows .drow").__mark === "kept";
      // An answer that lands while he types waits until he stops.
      window.__rows = [row(1), row(2), row(3), row(4)];
      box.focus();
      box.value = "Thi";
      box.dispatchEvent(new KeyboardEvent("keydown", { key: "i", bubbles: true }));
      window.compassDrops.reload();
      await after(200);
      said.rows_while_typing = document.querySelectorAll("#drops-rows .drow").length;
      said.box_kept = box.value + "|" + (document.activeElement === box);
      await after(700);
      said.rows_after_typing = document.querySelectorAll("#drops-rows .drow").length;
      said.box_after = box.value + "|" + (document.activeElement === box);
      // A date picked with the tick off ticks it.
      var tick = document.getElementById("use-these-dates");
      said.tick_before = tick.checked;
      var from = document.querySelectorAll("#drops-controls .datebox")[0];
      said.date_greyed_but_open = from.classList.contains("off") && !from.disabled;
      from.value = "2026-09-24";
      from.dispatchEvent(new Event("change"));
      await after(300);
      said.tick_after = tick.checked;
      said.asked_with_dates = window.__asks.filter(function (u) {
        return u.indexOf("/api/drops?") === 0 && u.indexOf("dates=set") >= 0 && u.indexOf("from=2026-09-24") >= 0;
      }).length;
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
        root = Path(tempfile.mkdtemp(prefix="drops-search-"))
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

    def test_a_tab_pressed_while_loading_stays_pressed_and_is_the_screen_at_the_load(self) -> None:
        self.assertEqual("drops", self.said["pressed_while_loading"])
        self.assertGreaterEqual(self.said["status_asks"], 5, "the load came after the press")
        self.assertEqual("drops", self.said["when_loaded"])

    def test_enter_is_said_on_the_count_line_at_once_then_what_was_found(self) -> None:
        self.assertEqual("searching the feed for Thing 2", self.said["at_once"])
        self.assertEqual("1 rows match Thing 2 today", self.said["found"])
        self.assertEqual("3 shown today · 3 drops among them", self.said["cleared"])

    def test_the_muted_words_beside_the_box_are_gone(self) -> None:
        self.assertEqual(0, self.said["span_beside_the_box"])

    def test_a_row_that_shows_the_same_is_the_same_node(self) -> None:
        self.assertTrue(self.said["same_node"])

    def test_an_answer_that_lands_while_he_types_waits_and_the_box_keeps_his_letters(self) -> None:
        self.assertEqual(3, self.said["rows_while_typing"])
        self.assertEqual("Thi|true", self.said["box_kept"])
        self.assertEqual(4, self.said["rows_after_typing"])
        self.assertEqual("Thi|true", self.said["box_after"])

    def test_a_date_picked_with_the_tick_off_ticks_it_and_loads(self) -> None:
        self.assertFalse(self.said["tick_before"])
        self.assertTrue(self.said["date_greyed_but_open"])
        self.assertTrue(self.said["tick_after"])
        self.assertGreaterEqual(self.said["asked_with_dates"], 1)


class TheCodeSaysSoTests(unittest.TestCase):
    def test_the_filter_row_is_drawn_again_only_when_its_buttons_change(self) -> None:
        page = (WEB / "drops.js").read_text(encoding="utf-8")
        body = page[page.index("  function render(d)"):page.index("  function countLine")]
        self.assertIn("if (state.filtersDrawn !== buttons", body)
        self.assertIn("if (typing())", body)
        self.assertNotIn('body.innerHTML = ""', body, "rows are kept by what they show, not thrown away")


if __name__ == "__main__":
    unittest.main()
