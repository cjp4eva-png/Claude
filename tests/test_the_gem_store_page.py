"""The Gem store tab in the window's own engine (block 13, section 6).

The real index.html and every file it loads (by its own list, tests/page_files.py),
the payload the window builds on the fixed day of the kept files of 20 September,
and the window's answers made up inside the page: the hover's GET, the star's
POST, and a clipboard that writes down what it was given.  One headless browser,
one journey through the tab: its folds and weeks as they open, the search, the
filters combining, the chip copying THAT row's code, a star, the hover, "show 60
more", and what is remembered on the PC.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from compass import gemstore as G
from compass.screens import gemstore as S

from tests.gemstore_fixture import FIXED_DAY, a_store
from tests.page_files import WEB, page_files
from tests.test_a_reload_lands_on_its_tab import _printed, served
from tests.test_the_map_engine_redraws import edge


def the_payload() -> dict:
    sources = G.load(a_store())
    found = G.things(sources)
    by_guid = {thing.guid: thing for thing in found if thing.guid}
    states = {thing.key: G.state_of(thing, sources, FIXED_DAY, by_guid=by_guid) for thing in found}
    rows = [S.row(state, now=FIXED_DAY) for state in states.values()]
    # Seventy more things out of rotation, so the long fold has more than sixty.
    rows += [{"key": f"GUID-OLD-{n:02d}", "name": f"An Old Cape {n:02d}", "fold": "out", "icon": "x.png",
              "state": "last seen 1 Jan 2020", "muted": True, "kind": "skin", "gems": 400,
              "last": "2020-01-01"} for n in range(70)]
    boxes = G.watched(states, [], FIXED_DAY)
    return S.build(states, sources, rows=rows, boxes=boxes, starred=[], rate_words="100 gems = 38g 75s 00c",
                   rate_at="2026-09-20T02:42:00+00:00", now=FIXED_DAY)


FAKE = """
<script>
  window.__payload = __PAYLOAD__;
  window.__posts = [];
  window.__copied = [];
  window.__errors = [];
  window.addEventListener("error", function (e) { window.__errors.push(String(e.message)); });
  try {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: function (text) { window.__copied.push(String(text)); return Promise.resolve(); } } });
  } catch (e) { window.__errors.push("no clipboard stub: " + e); }
  window.fetch = function (url, options) {
    var path = String(url).split("?")[0], body = {};
    if (options && options.method === "POST") {
      var sent = JSON.parse(options.body);
      window.__posts.push({ url: path, body: sent });
      var starred = sent.on ? [sent.key] : [];
      body = { ok: true, key: sent.key, on: sent.on, starred: starred,
               watched: { title: "Watched", subline: "the things you starred, soonest first",
                          rows: sent.on ? [{ key: sent.key, name: sent.name, words: "starred in the test",
                                             rarity: "", icon: "" }] : [],
                          empty: window.__payload.watched.empty },
               says: window.__payload.says };
    } else if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "", load_seconds: 1 };
    else if (path === "/api/gemstore") body = window.__payload;
    else if (path === "/api/gemstore/thing") {
      var key = decodeURIComponent(String(url).split("key=")[1] || "");
      var row = window.__payload.rows.filter(function (r) { return r.key === key; })[0] || {};
      body = { key: key, name: row.name, rarity: row.rarity || "", picture: "", description: "said by the test",
               contents: [], store_title: "in the store", store: "Now (the test).", earlier: [], ways: [] };
    } else if (path === "/api/command") body = { reading: false, quiet: { parts: [], lead: "", note: "" },
      do_next: { title: "", subline: "", columns: [], actions: [], shown: 6, rest: "" }, map: {},
      gauges: { title: "", subline: "", bars: [] }, appointments: { title: "", subline: "", rows: [] },
      checklist: { title: "", subline: "", rows: [], parking: {} } };
    return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve(body); } });
  };
</script>
"""

JOURNEY = """
<script>
  function after(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }
  function folds() {
    return [].map.call(document.querySelectorAll("#gs-folds > .foldbox"), function (f) {
      return { key: f.dataset.fold, open: f.open, count: f.querySelector(".fc").textContent }; });
  }
  function shownKeys() {
    return [].map.call(document.querySelectorAll("#gs-folds .gsrow[data-key]"), function (r) { return r.dataset.key; });
  }
  function click(filter) { document.querySelector('#gs-chips button[data-f="' + filter + '"]').click(); }
  (async function () {
    var said = {};
    for (var i = 0; i < 40 && !document.querySelector("#gs-folds .foldbox"); i++) await after(100);
    said.screen = window.compassScreens.showing();
    said.path = location.pathname;
    said.title = document.getElementById("gs-title").textContent;
    // Its amount is drawn as coins (block 14, section 3): read back as letters.
    var sub = document.getElementById("gs-sub").cloneNode(true);
    sub.querySelectorAll(".money").forEach(function (m) { m.replaceWith(m.getAttribute("aria-label")); });
    said.sub = sub.textContent;
    said.sub_coins = document.getElementById("gs-sub").querySelectorAll(".money").length;
    said.count = document.getElementById("gs-count").textContent;
    said.folds = folds();
    said.weeks = [].map.call(document.querySelectorAll("#gs-folds .foldbox.nested"), function (w) {
      return { day: w.querySelector(".ft").textContent, open: w.open, count: w.querySelector(".fc").textContent }; });
    said.foot = document.getElementById("gs-foot").textContent;
    said.watched = document.getElementById("gs-watched").textContent;

    var box = document.querySelector("#gs-bar .searchbox");
    box.value = "gLiDeR";
    box.dispatchEvent(new Event("input"));
    await after(50);
    said.glider = { count: document.getElementById("gs-count").textContent, folds: folds(), keys: shownKeys() };
    box.value = "";
    box.dispatchEvent(new Event("input"));

    click("sale");
    await after(50);
    said.sale = { count: document.getElementById("gs-count").textContent, keys: shownKeys(), folds: folds() };
    click("ending");
    await after(50);
    said.saleEnding = { count: document.getElementById("gs-count").textContent, keys: shownKeys() };
    said.kept = localStorage.getItem("compass.gemstore");
    click("ending");
    click("sale");
    click("notyours");
    await after(50);
    said.hintShown = !document.getElementById("gs-hint").hidden;
    click("notyours");

    // "show 60 more" in the long fold.
    var out = document.querySelector('#gs-folds > .foldbox[data-fold="out"]');
    out.open = true;
    await after(200);
    out = document.querySelector('#gs-folds > .foldbox[data-fold="out"]');
    said.outRows = out.querySelectorAll(".gsrow[data-key]").length;
    said.more = out.querySelector("button[data-more]") ? out.querySelector("button[data-more]").textContent : "";
    out.querySelector("button[data-more]").click();
    await after(100);
    said.outRowsAfter = document.querySelector('#gs-folds > .foldbox[data-fold="out"]').querySelectorAll(".gsrow[data-key]").length;

    // The chip of one row copies THAT row's code.
    var rows = document.querySelectorAll("#gs-folds .gsrow[data-key]");
    var withChip = [].filter.call(rows, function (r) { return r.querySelector("button.wp[data-chip]"); });
    var second = withChip[1];
    var chip = second.querySelector("button.wp[data-chip]");
    said.chipCode = chip.dataset.code;
    said.chipKey = second.dataset.key;
    chip.click();
    await after(100);
    said.copied = window.__copied.slice();
    said.chipSays = chip.textContent;

    // A star in a row.
    var star = rows[0].querySelector("button.star");
    said.starKey = rows[0].dataset.key;
    star.click();
    said.starAtOnce = star.textContent + " " + star.getAttribute("aria-pressed");
    await after(200);
    said.posts = window.__posts.slice();
    said.watchedAfter = document.getElementById("gs-watched").textContent;
    said.rowStarAfter = document.querySelector('#gs-folds .gsrow[data-key="' + said.starKey + '"] button.star').textContent;

    // The hover on a name, from the keyboard.
    var name = document.querySelector("#gs-folds .hovername");
    name.focus();
    await after(300);
    var hover = name.parentNode.querySelector(".hoverbox");
    said.hover = { key: name.dataset.hover, text: hover.textContent,
                   shown: getComputedStyle(hover).display };
    said.errors = window.__errors;
    document.getElementById("out").textContent = JSON.stringify(said);
  })();
</script>
"""


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class TheGemStoreTabTests(unittest.TestCase):
    said: dict = {}
    payload: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        browser = edge()
        if browser is None:                     # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        cls.payload = the_payload()
        root = Path(tempfile.mkdtemp(prefix="gem-store-tab-"))
        folder = root / "page"
        folder.mkdir()
        for name in page_files():
            shutil.copyfile(WEB / name, folder / name)
        html = (WEB / "index.html").read_text(encoding="utf-8")
        html = html.replace('src="/static/', 'src="/').replace('href="/static/', 'href="/')
        fake = FAKE.replace("__PAYLOAD__", json.dumps(cls.payload).replace("</", "<\\/"))
        html = html.replace("<body>", "<body>" + fake, 1)
        html = html.replace("</body>", JOURNEY + '<div id="out">running</div></body>')
        (folder / "page.html").write_text(html, encoding="utf-8")
        with served(folder) as where:
            cls.said = _printed(browser, where + "/gem-store", root / "profile")
        shutil.rmtree(root, ignore_errors=True)
        if not isinstance(cls.said, dict):          # pragma: no cover
            raise unittest.SkipTest(f"the browser printed no page: {cls.said!r}")

    def rows(self) -> dict:
        return {row["key"]: row for row in self.payload["rows"]}

    def test_the_page_names_every_shared_file(self) -> None:
        for name in ("fold.js", "hover.js", "search.js", "star.js", "chip.js", "icon.js", "gemstore.js"):
            self.assertIn(name, page_files(), name)

    def test_it_opens_on_its_own_address_with_nothing_thrown(self) -> None:
        self.assertEqual(("gemstore", "/gem-store"), (self.said["screen"], self.said["path"]))
        self.assertEqual([], self.said["errors"])
        self.assertEqual("Gem store", self.said["title"])
        self.assertEqual(self.payload["subline"], self.said["sub"])
        self.assertEqual(self.payload["foot"], self.said["foot"])
        self.assertIn("Nothing watched yet.", self.said["watched"])

    def test_the_four_folds_closed_at_first_but_coming_back(self) -> None:
        folds = {f["key"]: f for f in self.said["folds"]}
        self.assertEqual({"now": False, "coming": True, "always": False, "out": False},
                         {key: f["open"] for key, f in folds.items()})
        counts = {key: sum(1 for r in self.payload["rows"] if r["fold"] == key) for key in folds}
        for key, fold in folds.items():
            self.assertTrue(fold["count"].startswith(f"{counts[key]:,}"), (key, fold["count"]))
        self.assertIn(" · the first leaves ", folds["now"]["count"])
        self.assertEqual(f"{len(self.payload['rows']):,} things", self.said["count"])

    def test_the_next_four_weeks_open(self) -> None:
        weeks = self.said["weeks"]
        self.assertGreater(len(weeks), 4)
        self.assertEqual([True] * 4 + [False] * (len(weeks) - 4), [w["open"] for w in weeks])
        self.assertIn(" · in ", weeks[0]["count"])

    def test_the_search_is_any_part_of_the_name_whatever_the_case(self) -> None:
        wanted = {key for key, row in self.rows().items() if "glider" in row["name"].lower()}
        found = self.said["glider"]
        self.assertEqual(f"{len(wanted):,} of {len(self.payload['rows']):,} match", found["count"])
        self.assertEqual(wanted, set(found["keys"]) & wanted)
        for fold in found["folds"]:
            many = int(fold["count"].split(" ")[0].replace(",", ""))
            if 1 <= many <= 60:
                self.assertTrue(fold["open"], f"a fold with {many} matches opens by itself: {fold}")

    def test_the_filters_combine_and_are_remembered(self) -> None:
        sale = {key for key, row in self.rows().items() if row.get("on_sale")}
        self.assertEqual(sale, set(self.said["sale"]["keys"]), "on sale: every row, checked against the payload")
        import datetime as _dt

        now = _dt.datetime.fromisoformat(self.payload["now"].replace("Z", "+00:00"))
        ending = {key for key in sale if self.rows()[key].get("ends") and _dt.datetime.fromisoformat(
            self.rows()[key]["ends"].replace("Z", "+00:00")) - now < _dt.timedelta(days=7)}
        self.assertEqual(ending, set(self.said["saleEnding"]["keys"]))
        self.assertLess(len(ending), len(sale))
        self.assertEqual({"q": "", "kind": "", "on": ["sale", "ending"]}, json.loads(self.said["kept"]))
        self.assertTrue(self.said["hintShown"], "the hint shows while 'not unlocked yet' is on")

    def test_sixty_at_a_time(self) -> None:
        out = sum(1 for r in self.payload["rows"] if r["fold"] == "out")
        self.assertEqual(60, self.said["outRows"])
        self.assertEqual(f"show 60 more of the {out - 60:,} left", self.said["more"])
        self.assertEqual(min(out, 120), self.said["outRowsAfter"])

    def test_a_chip_copies_that_rows_code_and_says_copied(self) -> None:
        self.assertEqual(self.rows()[self.said["chipKey"]]["code"], self.said["chipCode"])
        self.assertEqual([self.said["chipCode"]], self.said["copied"])
        self.assertEqual("copied", self.said["chipSays"])

    def test_a_star_in_a_row_posts_once_and_fills_the_box(self) -> None:
        self.assertEqual("★ true", self.said["starAtOnce"])
        key = self.said["starKey"]
        self.assertEqual([{"url": "/api/gemstore/star",
                           "body": {"key": key, "name": self.rows()[key]["name"], "on": True}}], self.said["posts"])
        self.assertIn(self.rows()[key]["name"], self.said["watchedAfter"])
        self.assertEqual("★", self.said["rowStarAfter"], "the row is drawn again from what the window kept")

    def test_the_hover_opens_from_the_keyboard_and_asks_for_its_words(self) -> None:
        hover = self.said["hover"]
        self.assertEqual("block", hover["shown"])
        self.assertIn(self.rows()[hover["key"]]["name"], hover["text"])
        self.assertIn("Now (the test).", hover["text"])


if __name__ == "__main__":
    unittest.main()
