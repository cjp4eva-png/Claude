"""(Block 12, section 4) The price chart has a reading that follows the mouse.

His list, item 21; the picture's page 6, approved ("yes to page 6"): anywhere
inside the plot a thin line snaps to the nearest recorded moment, a dot sits on
each of the two lines, and a reading beside the line gives the date and time,
the lowest sell listing, the highest buy order, the quantity listed and the
quantity wanted, and where that point comes from.  It flips to the other side
near the right edge, never leaves the chart, and hides outside the plot.

The real index.html and the real modules, with a fake server in front of them
(the harness of tests/test_the_band_and_the_form_belong_to_the_item.py), and a
history whose every point is known, so each reading can be checked against the
point it should have found.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.page_files import page_files
from tests.test_the_band_and_the_form_belong_to_the_item import served
from tests.test_the_map_engine_redraws import WEB, edge

#: A whole Item screen payload, in the shape the server sends it, with made-up
#: figures: the screen renders it before it asks for the history.
ITEM_ONE = {
    "item": {"id": 19721, "name": "Glob of Ectoplasm", "rarity": "Rare", "type": "CraftingMaterial",
             "chat_link": "[&AgEBAAAA]", "icon": "", "tradable": True, "tradable_reason": ""},
    "freshness": {"prices_minutes": 1.0, "prices_text": "just now", "depth_text": "", "holdings_text": ""},
    "tiles": {"price": {"buy": 2100, "sell": 2200, "wanted": 1000, "listed": 2000}, "hold": 10,
              "hold_note": "", "average_cost": 2000.0, "average_note": "", "worth": 20000,
              "worth_note": "", "up_or_down": 100, "up_or_down_pct": 0.5, "up_or_down_note": ""},
    "book": {"buys": [], "sells": [], "buy_levels": 0, "sell_levels": 0, "observed_at": "", "lane": ""},
    "book_note": "",
    "walk": {"quantity": 0,
             "sell_now": {"net": 0, "filled": 0, "unfilled": 0, "tiers": 0, "each_net": 0.0, "worst_price": 0},
             "list_at": {"price": 0, "net_each": 0, "net": 0, "ahead": 0, "note": ""}},
    "safe_to_sell": 0,
    "position": {"held": 10, "listed": 0, "on_order": 0, "in_delivery": 0, "holdings_note": "",
                 "ledger_note": ""},
    "checked": False, "checked_at": "", "plans_reading": False,
    "trades": {"rows": [], "count": 0, "since": "",
               "summary": {"bought": {"units": 0, "gold": 0, "count": 0, "average": None},
                           "sold": {"units": 0, "gold": 0, "count": 0, "average": None},
                           "made": {"gold": None, "note": ""}, "fees": {"gold": 0, "on_waiting": 0},
                           "holding": {"units": 0, "worth": None, "cost": None, "priced_units": 0,
                                       "up_or_down": None}}},
    "basis_notes": [],
    "where_you_got_it": {"title": "Where you got it", "subline": "", "rows": [], "none": "nothing",
                         "since": ""},
    "projects": [],
    "position_tab": {"cost": {"tracked": 0, "held": 0, "priced": 0, "unpriced": 0, "average": None,
                              "total_paid": None, "break_even": None, "recorded_since": ""},
                     "places": [], "total": 0, "folded": {"characters_shown": 0, "characters_total": 0},
                     "holdings_age": "just now",
                     "committed": {"reserved": 0, "reserved_names": [], "reserved_note": "", "held_back": 0,
                                   "held_back_note": "", "safe_to_sell": 0, "safe_note": "",
                                   "reserved_older": False}},
}

#: Thirty days of the recorder at six-hourly points and the history store's
#: daily figures before it (block 41, section 4: gw2.app's line is gone), every
#: value different, so a wrong point cannot pass.
HISTORY = {
    "from": "2026-08-22T00:00:00+00:00", "to": "2026-09-21T00:00:00+00:00",
    "recorder": [{"t": f"2026-09-{10 + n // 4:02d}T{(n % 4) * 6:02d}:00:00+00:00",
                  "buy": 2000 + n * 3, "sell": 2300 + n * 5, "wanted": 70000 + n * 11,
                  "listed": 80000 - n * 13} for n in range(44)],
    "store": [{"t": f"2026-08-{22 + n:02d}T00:00:00+00:00", "buy": 1900 + n * 7, "sell": 2200 + n * 9,
               "wanted": 60000 + n * 101, "listed": 90000 - n * 97,
               "from": "from the history store's daily figure (DataWars2)"} for n in range(10)],
    "nothing": "", "covers": "the history store: 10 daily figures (DataWars2), 22 Aug 2026 to 31 Aug 2026 · "
                             "your recorder: 44 points, 10 Sep 00:00 to 21 Sep 00:00",
}

FAKE = """
<script>
  var ITEM = __ITEM__, HISTORY = __HISTORY__;
  window.fetch = function (url) {
    var path = String(url).split("?")[0], body = {};
    if (path === "/api/status") body = { loaded: true, stage: "", error: "", loaded_at: "", load_seconds: 1 };
    else if (path.indexOf("/history") > 0) body = HISTORY;
    else if (path.indexOf("/trades") > 0) body = ITEM.trades;
    else if (path.indexOf("/getmore") > 0) body = { working: true };
    else if (path === "/api/item/19721") body = ITEM;
    return Promise.resolve({ ok: true, status: 200, json: function () { return Promise.resolve(body); } });
  };
  window.__errors = [];
  window.addEventListener("error", function (e) { window.__errors.push(String(e.message)); });
  window.addEventListener("unhandledrejection", function (e) {
    window.__errors.push("rejected: " + String(e.reason && (e.reason.stack || e.reason.message) || e.reason));
  });
</script>
"""

DRIVE = """
<script>
  function after(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }
  function nearest(t) {
    // A scan of every point, not the page's own search: a second opinion.
    var best = null;
    HISTORY.recorder.forEach(function (p) {
      var d = Math.abs(Date.parse(p.t) - t);
      if (!best || d < best.d) best = { d: d, p: p, from: "from your recorder", t: Date.parse(p.t) };
    });
    HISTORY.store.forEach(function (p) {
      var d = Math.abs(Date.parse(p.t) - t);
      if (!best || d < best.d) best = { d: d, p: p, from: p.from, t: Date.parse(p.t) };
    });
    return best;
  }
  function point(where) {
    var canvas = document.getElementById("chart"), box = canvas.getBoundingClientRect();
    var c = window.compassChart.drawn();
    var x = where === "left" ? c.L + 10 : where === "right" ? c.W - c.R - 10 : c.L + (c.W - c.L - c.R) / 2;
    var y = where === "top padding" ? c.T / 2 : c.T + (c.H - c.T - c.B) / 2;
    var clientX = box.left + x, clientY = box.top + y;
    document.getElementById("chart-wrap").dispatchEvent(new PointerEvent("pointermove",
      { clientX: clientX, clientY: clientY, bubbles: true }));
    var said = document.getElementById("chart-reading"), hair = document.getElementById("chart-hair");
    var moment = c.t0 + (x - c.L) / (c.W - c.L - c.R) * (c.t1 - c.t0), want = nearest(moment);
    // An amount is drawn as coins (block 14, section 3); its letters are what a
    // screen reader hears.
    var values = Array.prototype.map.call(said.querySelectorAll(".v"), function (v) {
      var coins = v.querySelector(".money");
      return coins ? coins.getAttribute("aria-label") : v.textContent; });
    return { where: where, hidden: said.hidden, hair_hidden: hair.hidden,
             when: (said.querySelector(".when") || {}).textContent || "",
             values: values, from: (said.querySelector(".from") || {}).textContent || "",
             want: want ? { sell: want.p.sell, buy: want.p.buy, listed: want.p.listed, wanted: want.p.wanted,
                            from: want.from, t: want.t } : null,
             reading_left: parseFloat(said.style.left || "0"), hair_left: parseFloat(hair.style.left || "0"),
             reading_right: parseFloat(said.style.left || "0") + said.offsetWidth,
             chart_width: c.W };
  }
  (async function () {
    var out = { steps: [] };
    try {
      for (var i = 0; i < 60 && !(window.compassChart && window.compassChart.drawn()); i++) await after(100);
      out.drawn = !!window.compassChart.drawn();
      ["left", "middle", "right", "top padding"].forEach(function (where) { out.steps.push(point(where)); });
      document.getElementById("chart-wrap").dispatchEvent(new PointerEvent("pointerleave", { bubbles: false }));
      out.after_leave = document.getElementById("chart-reading").hidden;
    } catch (e) { out.threw = String(e); }
    out.errors = window.__errors;
    document.getElementById("out").textContent = JSON.stringify(out);
  })();
</script>
"""


def money(copper: int) -> str:
    """An amount's letters, as the page's coins say them (money.js words, which
    is Compass's own format_gold)."""
    from compass.graph.model import format_gold

    return format_gold(copper)


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class TheReadingFollowsThePointerTests(unittest.TestCase):
    said: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        found = edge()
        if found is None:                                    # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        folder = Path(tempfile.mkdtemp(prefix="chart-reading-"))
        for name in page_files():
            shutil.copyfile(WEB / name, folder / name)
        html = (WEB / "index.html").read_text(encoding="utf-8")
        html = html.replace('src="/static/', 'src="/').replace('href="/static/', 'href="/')
        html = html.replace("<body>", "<body>" + FAKE.replace("__ITEM__", json.dumps(ITEM_ONE))
                            .replace("__HISTORY__", json.dumps(HISTORY)), 1)
        html = html.replace("</body>", '<div id="out">running</div>' + DRIVE + "</body>")
        (folder / "item.html").write_text(html, encoding="utf-8")
        with served(folder) as where:
            out = subprocess.run(
                [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
                 "--disable-extensions", "--virtual-time-budget=20000", "--window-size=1600,1000",
                 f"--user-data-dir={folder / 'profile'}", "--dump-dom", f"{where}/item/19721"],
                capture_output=True, timeout=180)
        printed = out.stdout.decode("utf-8", "replace")
        if 'id="out"' not in printed:                        # pragma: no cover
            raise unittest.SkipTest(f"the browser printed no page: {out.stderr[:300]!r}")
        body = printed.split('<div id="out">')[1].split("</div>")[0]
        if body == "running":                                # pragma: no cover
            raise AssertionError("the page never finished")
        cls.said = json.loads(body.replace("&quot;", '"').replace("&amp;", "&")
                              .replace("&lt;", "<").replace("&gt;", ">"))
        cls.steps = {s["where"]: s for s in cls.said.get("steps", [])}

    def test_nothing_threw(self) -> None:
        self.assertNotIn("threw", self.said, self.said.get("threw"))
        self.assertEqual([], self.said.get("errors"))
        self.assertTrue(self.said.get("drawn"))

    def test_left_middle_and_right_read_the_nearest_point(self) -> None:
        for where in ("left", "middle", "right"):
            with self.subTest(where=where):
                step = self.steps[where]
                want = step["want"]
                self.assertFalse(step["hidden"])
                self.assertFalse(step["hair_hidden"])
                self.assertEqual([money(want["sell"]), money(want["buy"]), f"{want['listed']:,}",
                                  f"{want['wanted']:,}"], step["values"], "all four figures")
                self.assertEqual(want["from"], step["from"], "and where the point comes from")
                self.assertRegex(step["when"], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")

    def test_both_series_are_read(self) -> None:
        self.assertEqual("from the history store's daily figure (DataWars2)", self.steps["left"]["from"])
        self.assertEqual("from your recorder", self.steps["right"]["from"])

    def test_near_the_right_edge_it_flips_to_the_other_side(self) -> None:
        right = self.steps["right"]
        self.assertLess(right["reading_right"], right["hair_left"] + 1, "to the left of the line")
        self.assertGreater(self.steps["left"]["reading_left"], self.steps["left"]["hair_left"],
                           "and to the right of it elsewhere")
        for step in (self.steps["left"], self.steps["middle"], self.steps["right"]):
            self.assertGreaterEqual(step["reading_left"], 0, "never off the chart")

    def test_the_top_padding_and_leaving_hide_it(self) -> None:
        self.assertTrue(self.steps["top padding"]["hidden"])
        self.assertTrue(self.steps["top padding"]["hair_hidden"])
        self.assertTrue(self.said["after_leave"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
