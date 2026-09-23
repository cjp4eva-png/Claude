"""The slow option in the page (block 15, section 3): "show  fast flips  slow
flips" in the table's own bar, the slow rows fetched on demand, and the choice
remembered through a redraw after a sweep and a window opened again.
"""

from __future__ import annotations

import json
import sys
import unittest

from compass.screens import market as screen
from tests.test_the_flips_table_sorts_and_filters import _edge, a_flip, run_page


def a_slow_flip(n: int, **over):
    return a_flip(n, sold=3 * n, filled=2 * n, slow=True, could=n, **over)


def slow_page(fast_rows: list, slow_rows: list, kept: dict | None, script: str) -> str:
    fast = screen.flips_box(fast_rows, {"priced": 500, "passed": len(fast_rows)})
    slow = screen.slow_box(slow_rows, {"priced": 500, "slow": len(slow_rows), "with_gain": 700})
    payload = {"title": "Market", "intro": "", "prices_at": "2026-09-23T13:04:58+00:00",
               "book_at": "2026-09-23T12:30:51+00:00", "boxes": [fast]}
    seed = f"localStorage.setItem('compass.flips', {json.dumps(json.dumps(kept))});" if kept else \
        "localStorage.removeItem('compass.flips');"
    return """<!doctype html><meta charset="utf-8">
<div id="market-intro"></div><div id="market-boxes"></div><button id="nav-market"></button>
<div id="out">running</div>
<script>
  __SEED__
  window.compassScreens = { show: function () {} };
  window.compassStamps = { whenMoved: function (name, drawn, redraw) { return Promise.resolve(redraw("", null)); } };
  var PAYLOAD = __PAYLOAD__, SLOW = __SLOW__, asked = { market: 0, slow: 0 };
  window.fetch = function (url) {
    var body = /slow/.test(String(url)) ? SLOW : PAYLOAD;
    asked[/slow/.test(String(url)) ? "slow" : "market"] += 1;
    return Promise.resolve({ json: function () { return Promise.resolve(JSON.parse(JSON.stringify(body))); } });
  };
</script>
<script src="icon.js"></script><script src="money.js"></script><script src="market.js"></script>
<script>
  function names() {
    return Array.prototype.map.call(document.querySelectorAll("#market-flips .fliptable .mrow:not(.head)"),
      function (row) { return row.querySelector(".m-item").textContent.trim(); });
  }
  function heads() {
    return Array.prototype.map.call(document.querySelectorAll("#market-flips .mrow.head .m-cell"),
      function (cell) { return cell.textContent.replace(/[▾▴]/g, "").trim(); });
  }
  function option(which) {
    return document.querySelector('#market-flips .flipbar button.opt[data-option="' + which + '"]');
  }
  function line() {
    var copy = document.querySelector("#market-flips .flipsline").cloneNode(true);
    copy.querySelectorAll(".money").forEach(function (m) { m.replaceWith(m.getAttribute("aria-label")); });
    return copy.textContent;
  }
  function note() { return (document.querySelector("#market-flips .footnote") || {}).textContent || ""; }
  function week() {
    return Array.prototype.map.call(document.querySelectorAll("#market-flips .fliptable .mrow:not(.head) .m-aweek"),
      function (cell) { return cell.textContent.trim(); });
  }
  var said = {};
  window.compassMarket.shown("market");
  window.compassMarket.open();
  setTimeout(function () {
    __SCRIPT__
  }, 300);
</script>
""".replace("__SEED__", seed).replace("__PAYLOAD__", json.dumps(payload)).replace("__SLOW__", json.dumps(slow)) \
       .replace("__SCRIPT__", script)


CHOOSE_SLOW = """
    said.opening = { names: names(), heads: heads(), pressed: option("fast").getAttribute("aria-pressed"),
                     bar: option("fast").previousSibling.textContent };
    option("slow").click();
    setTimeout(function () {
      said.slow = { names: names(), heads: heads(), pressed: option("slow").getAttribute("aria-pressed"),
                    fast_pressed: option("fast").getAttribute("aria-pressed"), line: line(), note: note(),
                    week: week(), kept: localStorage.getItem("compass.flips"), asked: JSON.parse(JSON.stringify(asked)) };
      // A redraw after a sweep: the choice survives it.
      window.compassMarket.reload().then(function () {
        setTimeout(function () {
          said.after_redraw = { names: names(), pressed: option("slow").getAttribute("aria-pressed"), asked: JSON.parse(JSON.stringify(asked)) };
          Array.prototype.filter.call(document.querySelectorAll("#market-flips button"),
            function (b) { return /Compass/.test(b.textContent); })[0].click();
          said.after_reset = { names: names(), pressed: option("slow").getAttribute("aria-pressed"), kept: localStorage.getItem("compass.flips") };
          option("fast").click();
          said.back = { names: names(), heads: heads(), pressed: option("fast").getAttribute("aria-pressed") };
          document.getElementById("out").textContent = JSON.stringify(said);
        }, 200);
      });
    }, 200);
"""

REOPENED = """
    setTimeout(function () {
      said.reopened = { names: names(), heads: heads(), pressed: option("slow").getAttribute("aria-pressed"), line: line() };
      document.getElementById("out").textContent = JSON.stringify(said);
    }, 200);
"""


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class TheChoiceInThePageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if _edge() is None:                                      # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        cls.fast = [screen.flip_row(a_flip(n)) for n in range(1, 4)]
        # In Compass's order, as the window sends them: what he would make times what he could do.
        flips = sorted((a_slow_flip(n, name=f"Slow {n:02d}") for n in range(1, 15)), key=lambda f: -f.each * f.could)
        cls.slow = [screen.slow_row(f) for f in flips]
        cls.said = run_page(slow_page(cls.fast, cls.slow, None, CHOOSE_SLOW), ("icon.js", "money.js", "market.js"),
                            budget_ms=8000)
        cls.again = run_page(slow_page(cls.fast, cls.slow, {"sort": None, "down": True, "roi": None, "each": None,
                                                              "option": "slow"}, REOPENED),
                             ("icon.js", "money.js", "market.js"), budget_ms=8000)

    def test_the_bar_offers_the_choice_with_fast_pressed_at_first(self) -> None:
        opening = self.said["opening"]
        self.assertEqual(["Item 01", "Item 02", "Item 03"], opening["names"])
        self.assertEqual("true", opening["pressed"])
        self.assertEqual("show", opening["bar"])
        self.assertIn("how many a day", opening["heads"])

    def test_slow_flips_pressed_draws_the_slow_rows_in_the_same_table(self) -> None:
        slow = self.said["slow"]
        self.assertEqual(("true", "false"), (slow["pressed"], slow["fast_pressed"]))
        self.assertEqual([f"Slow {n:02d}" for n in range(14, 4, -1)], slow["names"], "ten, in Compass's order")
        self.assertIn("how many a week", slow["heads"])
        self.assertNotIn("how many a day", slow["heads"])
        self.assertEqual("sold 42 · filled 28", slow["week"][0])
        self.assertTrue(slow["line"].startswith("14 slow flips today, none of them on the fast list"), slow["line"])
        self.assertTrue(slow["note"].startswith("how many a week: sold and buy orders filled"), slow["note"])
        self.assertIn("14 slow ones today out of 500 priced", slow["note"])
        self.assertEqual("slow", json.loads(slow["kept"])["option"])
        self.assertEqual(1, slow["asked"]["slow"], "the slow rows are asked for once")

    def test_the_choice_survives_a_redraw_and_the_reset_button_leaves_it(self) -> None:
        after = self.said["after_redraw"]
        self.assertEqual("true", after["pressed"])
        self.assertEqual(self.said["slow"]["names"], after["names"])
        self.assertEqual(1, after["asked"]["slow"], "the same pair of sweeps: not asked for again")
        reset = self.said["after_reset"]
        self.assertEqual("true", reset["pressed"])
        self.assertEqual("slow", json.loads(reset["kept"])["option"])
        back = self.said["back"]
        self.assertEqual(("true", ["Item 01", "Item 02", "Item 03"]), (back["pressed"], back["names"]))
        self.assertIn("how many a day", back["heads"])

    def test_a_window_opened_again_shows_the_choice_he_left(self) -> None:
        reopened = self.again["reopened"]
        self.assertEqual("true", reopened["pressed"])
        self.assertIn("how many a week", reopened["heads"])
        self.assertEqual([f"Slow {n:02d}" for n in range(14, 4, -1)], reopened["names"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
