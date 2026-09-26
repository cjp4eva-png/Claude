"""(Block 12, section 3) "Worth flipping now" can be sorted and filtered, and money
is typed in three boxes by one control everywhere.

The table as he tried and approved it (the block-11 picture, page 5): any head
sorts, a second click turns it round, "%" is a head of its own; "at least [ ] %
return" and "at least [ ] g [ ] s [ ] c made each"; "Compass's order, no boxes";
the line under the table says what is going on; his sort and boxes are kept.

The money control, his rule of 20 September: "why not be consistent and do what we
currently do now where we have 3 boxes? 1 for gold 1 for silver, 1 for copper".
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
from types import SimpleNamespace

from compass.screens import market as screen

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"


def a_flip(n: int, **over) -> SimpleNamespace:
    said = dict(item_id=1000 + n, name=f"Item {n:02d}", icon="", rarity="fine", buy_at=100 * n,
                sell_at=150 * n, each=40 * n, percent=0.1 + n / 100, a_day=10 * n, could=5 * n,
                tied_up=1000 * n, book_at="2026-09-20T22:00:00+00:00", still_passes=True)
    said.update(over)
    return SimpleNamespace(**said)


class ThePayloadCarriesNumbersAndWordsTests(unittest.TestCase):
    def test_every_row_carries_its_figures_as_numbers(self) -> None:
        row = screen.flip_row(a_flip(3, percent=0.2391, a_day=1234.7, could=56))
        self.assertEqual(23.91, row["roi"])
        self.assertEqual(1234, row["aday_n"])
        self.assertEqual(56, row["could_n"])
        self.assertEqual("(24%)", row["each_note"], "the words on the row are as they were")
        self.assertEqual("about 1,234", row["aday"])

    def test_the_box_carries_the_controls_words(self) -> None:
        box = screen.flips_box([screen.flip_row(a_flip(n)) for n in range(1, 4)], {"priced": 10, "passed": 3})
        words = box["controls"]
        self.assertEqual("Compass's order, no boxes", words["reset"])
        self.assertEqual("No row clears both boxes today. Lower one of them.", words["none_clear"])
        for key in ("roi_before", "roi_after", "each_before", "each_after", "percent", "passed", "clear",
                    "clear_each", "sorted", "highest", "lowest", "a_to_z", "z_to_a", "more", "fewer"):
            self.assertTrue(words[key], key)

    def test_a_box_still_working_has_no_controls_to_draw(self) -> None:
        self.assertNotIn("controls", screen.flips_box([], working=True))


class OneMoneyControlTests(unittest.TestCase):
    def test_every_place_he_types_money_draws_the_one_control(self) -> None:
        for name, times in (("drops.js", 1), ("market.js", 2), ("app.js", 1), ("alerts.js", 1)):
            said = (WEB / name).read_text(encoding="utf-8")
            self.assertEqual(times, said.count("window.compassMoney.make("), name)

    def test_no_second_way_of_reading_money_is_left(self) -> None:
        for path in WEB.glob("*.js"):
            said = path.read_text(encoding="utf-8")
            self.assertNotIn("parseMoney", said, path.name)
            self.assertNotIn('el("input", "coinbox")', said, f"{path.name} makes its own money box")

    def test_the_page_loads_it_before_the_screens_that_use_it(self) -> None:
        page = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script type="compass/page" src="/static/money.js"></script>', page)
        self.assertLess(page.index("/static/money.js"), page.index("/static/app.js"))
        self.assertIn('<span id="record-price"></span>', page)
        self.assertNotIn('name="price"', page, "the trade form's typed price box is gone")


def _edge():
    from tests.test_the_map_engine_redraws import edge

    return edge()


def run_page(body: str, files: tuple[str, ...], budget_ms: int = 6000) -> dict:
    """A page in headless Edge; what it writes into #out, as JSON."""
    folder = Path(tempfile.mkdtemp(prefix="flips-table-"))
    for name in files:
        shutil.copyfile(WEB / name, folder / name)
    (folder / "page.html").write_text(body, encoding="utf-8")
    found = _edge()
    out = subprocess.run(
        [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
         "--disable-extensions", f"--virtual-time-budget={budget_ms}",
         f"--user-data-dir={folder / 'profile'}", "--dump-dom", (folder / "page.html").as_uri()],
        capture_output=True, timeout=180)
    # The page is UTF-8 ("▾", "·"), whatever this PC's own code page is.
    page = out.stdout.decode("utf-8", "replace")
    if 'id="out"' not in page:
        raise AssertionError(f"Edge printed no page: {out.stderr[:400]!r}")
    said = page.split('<div id="out">')[1].split("</div>")[0]
    if said == "running":
        raise AssertionError("the page never finished")
    return json.loads(said.replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))


MONEY_PAGE = """<!doctype html><meta charset="utf-8">
<div id="host"></div><div id="out">running</div>
<script src="money.js"></script>
<script>
  var heard = [];
  var boxes = window.compassMoney.make({ copper: null, label: "test", onChange: function (c) { heard.push(c); } });
  document.getElementById("host").appendChild(boxes);
  var inputs = boxes.querySelectorAll("input");
  var result = { empty: window.compassMoney.read(boxes), units: Array.prototype.map.call(inputs, function (i) { return i.dataset.unit; }) };
  inputs[1].value = "150";
  inputs[1].dispatchEvent(new Event("change"));
  result.after_150_silver = window.compassMoney.read(boxes);
  result.shown = Array.prototype.map.call(inputs, function (i) { return i.value; });
  result.heard = heard.slice();
  inputs[0].value = "1"; inputs[1].value = "2"; inputs[2].value = "3";
  inputs[2].dispatchEvent(new Event("change"));
  result.one_two_three = window.compassMoney.read(boxes);
  window.compassMoney.show(boxes, 3563);
  result.shown_3563 = Array.prototype.map.call(inputs, function (i) { return i.value; });
  window.compassMoney.show(boxes, 0);
  result.shown_nothing = Array.prototype.map.call(inputs, function (i) { return i.value; });
  result.words = window.compassMoney.words(10203);
  document.getElementById("out").textContent = JSON.stringify(result);
</script>
"""


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class TheMoneyControlInThePageTests(unittest.TestCase):
    def setUp(self) -> None:
        if _edge() is None:                                      # pragma: no cover
            self.skipTest("Microsoft Edge is not installed here")

    def test_three_boxes_summed_as_typed_and_shown_carried_over(self) -> None:
        said = run_page(MONEY_PAGE, ("money.js",))
        self.assertIsNone(said["empty"], "all three empty is no figure")
        self.assertEqual(["g", "s", "c"], said["units"])
        self.assertEqual(15000, said["after_150_silver"], "150 in the silver box is 1g 50s")
        self.assertEqual(["1", "50", "0"], said["shown"], "shown carried over once taken")
        self.assertEqual([15000], said["heard"])
        self.assertEqual(10203, said["one_two_three"], "1 g 2 s 3 c is 10,203 copper")
        self.assertEqual(["0", "35", "63"], said["shown_3563"])
        self.assertEqual(["", "", ""], said["shown_nothing"])
        self.assertEqual("1g 02s 03c", said["words"])


def market_page(rows: list, kept: dict | None = None) -> str:
    box = screen.flips_box(rows, {"priced": 500, "passed": len(rows)})
    payload = {"title": "Market", "intro": "", "boxes": [box]}
    seed = f"localStorage.setItem('compass.flips', {json.dumps(json.dumps(kept))});" if kept else \
        "localStorage.removeItem('compass.flips');"
    return """<!doctype html><meta charset="utf-8">
<div id="market-intro"></div><div id="market-boxes"></div><button id="nav-market"></button>
<div id="out">running</div>
<script>
  __SEED__
  window.compassScreens = { show: function () {} };
  window.compassStamps = { whenMoved: function (name, drawn, redraw) { return Promise.resolve(redraw("", null)); } };
  var PAYLOAD = __PAYLOAD__;
  window.fetch = function (url) {
    return Promise.resolve({ json: function () { return Promise.resolve(JSON.parse(JSON.stringify(PAYLOAD))); } });
  };
</script>
<script src="icon.js"></script><script src="money.js"></script><script src="market.js"></script>
<script>
  function names() {
    return Array.prototype.map.call(document.querySelectorAll("#market-flips .fliptable .mrow:not(.head)"),
      function (row) { return row.querySelector(".m-item").textContent.trim(); });
  }
  function head(key) { return document.querySelector('#market-flips .sorthead[data-sort="' + key + '"]'); }
  function showAll() {
    var fold = document.querySelector("#market-flips .fold");
    if (fold && /more/.test(fold.textContent)) fold.click();
  }
  // The line's amount is drawn as coins (block 14, section 3): read back with
  // each amount's letters, the words the payload wrote.
  function line() {
    var copy = document.querySelector("#market-flips .flipsline").cloneNode(true);
    copy.querySelectorAll(".money").forEach(function (m) { m.replaceWith(m.getAttribute("aria-label")); });
    return copy.textContent;
  }
  var said = {};
  window.compassMarket.shown("market");
  window.compassMarket.open();
  setTimeout(function () {
    said.first_ten = names();
    said.fold = document.querySelector("#market-flips .fold").textContent;
    showAll();
    said.arrives = names();
    said.orders = {};
    ["item", "buy", "sell", "each", "roi", "aday", "could", "tied"].forEach(function (key) {
      head(key).click(); showAll();
      var one = names(), headWords = head(key).textContent;
      head(key).click(); showAll();
      said.orders[key] = { first: one, turned: names(), head: headWords, head_turned: head(key).textContent };
    });
    said.line_sorted = line();
    // The two boxes.
    var roi = document.querySelector("#market-flips .roibox");
    roi.value = "30"; roi.dispatchEvent(new Event("input")); showAll();
    said.roi_30 = names();
    said.line_roi = line();
    var money = document.querySelectorAll("#market-flips .moneyboxes input");
    money[1].value = "10"; money[1].dispatchEvent(new Event("change")); showAll();
    said.both = names();
    said.line_both = line();
    said.kept = localStorage.getItem("compass.flips");
    // A redraw, as after a sweep: the sort and the boxes survive it.
    window.compassMarket.reload().then(function () {
      showAll();
      said.after_redraw = names();
      said.roi_after_redraw = document.querySelector("#market-flips .roibox").value;
      roi = document.querySelector("#market-flips .roibox");
      roi.value = "999"; roi.dispatchEvent(new Event("input"));
      said.none = (document.querySelector("#market-flips .fliptable .empty") || {}).textContent || "";
      Array.prototype.filter.call(document.querySelectorAll("#market-flips button"),
        function (b) { return /Compass/.test(b.textContent); })[0].click();
      said.after_reset = names();
      said.kept_after_reset = localStorage.getItem("compass.flips");
      said.line_reset = line();
      document.getElementById("out").textContent = JSON.stringify(said);
    });
  }, 300);
</script>
""".replace("__SEED__", seed).replace("__PAYLOAD__", json.dumps(payload))


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class TheTableInThePageTests(unittest.TestCase):
    """Twenty-five rows whose figures do not all run the same way, so every key
    has an order of its own."""

    @classmethod
    def setUpClass(cls) -> None:
        if _edge() is None:                                      # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        # Figures that disagree with one another: n drives some up and some down.
        cls.rows = [screen.flip_row(a_flip(n, buy_at=10_000 - 97 * n, sell_at=500 + (n * 37) % 911,
                                           each=(n * 53) % 400 + 1, percent=((n * 7) % 25) / 50.0,
                                           a_day=(n * 11) % 17 * 10, could=(n * 13) % 29,
                                           tied_up=(n * 71) % 1000 + 5))
                    for n in range(1, 26)]
        cls.said = run_page(market_page(cls.rows), ("icon.js", "money.js", "market.js"), budget_ms=8000)

    def expected(self, key: str, down: bool) -> list:
        field = {"aday": "aday_n", "could": "could_n"}.get(key, key)

        def by(row):
            return (row[field], row["item"])

        ordered = sorted(self.rows, key=lambda r: r["item"]) if key == "item" else \
            sorted(self.rows, key=by)
        if down:
            ordered = list(reversed(ordered))
        return [r["item"] for r in ordered]

    def test_ten_at_a_time_in_compasss_own_order(self) -> None:
        self.assertEqual([r["item"] for r in self.rows[:10]], self.said["first_ten"])
        self.assertEqual("15 more that pass the same test · show", self.said["fold"])
        self.assertEqual([r["item"] for r in self.rows], self.said["arrives"])

    def test_every_key_both_ways_over_every_row(self) -> None:
        for key, first_down in (("item", False), ("buy", True), ("sell", True), ("each", True),
                                ("roi", True), ("aday", True), ("could", True), ("tied", True)):
            with self.subTest(key=key):
                seen = self.said["orders"][key]
                self.assertEqual(self.expected(key, first_down), seen["first"])
                self.assertEqual(self.expected(key, not first_down), seen["turned"])
                self.assertIn("▾" if first_down else "▴", seen["head"])
                self.assertIn("▴" if first_down else "▾", seen["head_turned"])

    def test_the_line_names_the_sort(self) -> None:
        self.assertIn("25 pass today", self.said["line_sorted"])
        self.assertIn("sorted by money tied up, lowest first", self.said["line_sorted"])

    def test_at_least_thirty_per_cent(self) -> None:
        wanted = [r for r in self.rows if r["roi"] >= 30]
        self.assertEqual(len(wanted), len(self.said["roi_30"]))
        self.assertIn(f"{len(wanted)} clear your boxes", self.said["line_roi"])

    def test_and_ten_silver_made_each_as_well(self) -> None:
        wanted = [r for r in self.rows if r["roi"] >= 30 and r["each"] >= 1000]
        self.assertEqual(len(wanted), len(self.said["both"]))
        self.assertIn("(made each: at least 10s 00c)", self.said["line_both"])
        self.assertEqual({"sort": "tied", "down": False, "roi": 30, "each": 1000, "option": "fast"},
                         json.loads(self.said["kept"]), "kept on this PC")

    def test_a_redraw_keeps_the_sort_and_the_boxes(self) -> None:
        self.assertEqual(self.said["both"], self.said["after_redraw"])
        self.assertEqual("30", self.said["roi_after_redraw"])

    def test_no_row_clears_says_so(self) -> None:
        self.assertEqual("No row clears both boxes today. Lower one of them.", self.said["none"])

    def test_the_button_puts_it_back_and_forgets(self) -> None:
        self.assertEqual([r["item"] for r in self.rows[:10]], self.said["after_reset"])
        self.assertEqual({"sort": None, "down": True, "roi": None, "each": None, "option": "fast"},
                         json.loads(self.said["kept_after_reset"]))
        self.assertEqual("25 pass today", self.said["line_reset"])


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class RememberedWhenTheWindowOpensAgainTests(unittest.TestCase):
    def test_a_kept_sort_and_boxes_are_there_on_opening(self) -> None:
        if _edge() is None:                                      # pragma: no cover
            self.skipTest("Microsoft Edge is not installed here")
        rows = [screen.flip_row(a_flip(n)) for n in range(1, 13)]
        page = market_page(rows, kept={"sort": "each", "down": True, "roi": None, "each": None, "option": "fast"})
        said = run_page(page, ("icon.js", "money.js", "market.js"), budget_ms=8000)
        self.assertEqual(f"Item {12:02d}", said["first_ten"][0], "sorted by made each, highest first")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
