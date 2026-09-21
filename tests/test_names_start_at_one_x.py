"""Every name in a column starts at the same x (block 12, sections 5c and 5d).

His list, items 68 and 41, measured by the design session on 3a1050f at 2000 x
1090: the Drops tab's item names at x = 453 and its currency names at 447 (the
item name is a link, and ``.linkish`` pads a link on the left); the steps behind
"show the steps" put the icon at 471 after BUY and at 480 after ALREADY HAVE IT;
the amber clock in front of the icon pushed a plan row's name from 570 to 590,
and Do next's the same; the START NOW chip sat beside a short name and dropped
under a long one; and the gem store box's columns were each sized by their own
words (headings at 345 / 468 / 797 / 1146, cells at 345 / 546-550 / 837-859 /
1154-1187).

The real stylesheet, the real shared icon and the real START NOW chip, in
headless Edge at his width; the rows are built the way the screens build them,
each kind of row that used to stand apart (a link beside plain words, a row with
the clock beside one without, a short label beside the longest one, short words
beside long ones) side by side, and every x measured.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"

PAGE = """<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="app.css"></head>
<body style="width:1900px">
<div id="plans"></div><div id="donext"></div><div id="drops"></div>
<div class="steps" id="steps"></div><div id="gemstore-grid"></div>
<div id="out">running</div>
<script src="icon.js"></script><script src="app.js"></script>
<script>
(function () {
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text; return e; }
  var ICON = "data:image/gif;base64,R0lGODlhAQABAAAAACw=";
  var thing = { item_id: 1, name: "x", icon: ICON, rarity: "Fine" };
  var nothing = {};
  function textX(node) {
    var w = document.createTreeWalker(node, NodeFilter.SHOW_TEXT,
      { acceptNode: function (n) { return n.textContent.trim() ? 1 : 3; } });
    var t = w.nextNode(); var r = document.createRange(); r.selectNodeContents(t);
    return Math.round(r.getClientRects()[0].left * 10) / 10;
  }
  var out = {};

  // The plan's rows: one with the clock and its chip, one without, one with no
  // picture, one whose name and links run onto a second line.
  var plans = document.getElementById("plans");
  var rows = [
    { step: "Case of Captured Lightning", thing: thing, start_now_at: "22:30" },
    { step: "Mystic Coin", thing: thing },
    { step: "Gift of Nothing Pictured", thing: nothing, start_now: 3 },
    { step: "A Very Long Name That Runs On And On Past The Width Of Its Column", thing: thing }
  ];
  out.plan = rows.map(function (line) {
    var row = el("div", "planrow"); var cell = el("div", "cell stepcell");
    cell.style.width = "271px"; cell.style.flex = "none";
    window.compassIcon.before(cell, line.thing);
    var name = el("span", null, line.step); cell.appendChild(name);
    cell.appendChild(el("button", "fold linkish", "3 ways ▾"));
    cell.appendChild(el("button", "linkish", "other ways ↗"));
    if (line.start_now || line.start_now_at) cell.appendChild(window.compassMarks.startNow(line));
    row.appendChild(cell); plans.appendChild(row);
    var chip = cell.querySelector(".startnowline > *");
    var links = cell.querySelectorAll(":scope > .linkish");
    var last = links[links.length - 1].getClientRects();
    return { name: textX(name), chip: chip ? textX(chip) : null,
             chipBox: chip ? Math.round(chip.getBoundingClientRect().left) : null,
             chipUnder: chip ? chip.getBoundingClientRect().top >= name.getBoundingClientRect().bottom : null,
             clockFirst: chip ? chip.firstChild.tagName.toLowerCase() === "svg" : null,
             lastLinkLineStart: Math.round(last[last.length - 1].left) };
  });

  // Do next: the same two kinds of row.
  var donext = document.getElementById("donext");
  out.donext = [{ what: "Earn 1,486 WvW Skirmish Claim Ticket", start_now: 29 },
                { what: "Buy Certificate of Honor" }].map(function (a) {
    var row = el("div", "ccrow"); row.appendChild(el("span", "c-n", "1"));
    var proj = el("span", "c-project"); proj.appendChild(el("span", null, "Conflux")); row.appendChild(proj);
    var what = el("span", "c-what"); window.compassIcon.before(what, thing);
    var name = el("span", null, a.what); what.appendChild(name);
    if (a.start_now) what.appendChild(window.compassMarks.startNow(a));
    row.appendChild(what); row.appendChild(el("span", "c-time", "instant")); donext.appendChild(row);
    var chip = what.querySelector(".startnowline > *");
    return { name: textX(name), chip: chip ? textX(chip) : null,
             chipUnder: chip ? chip.getBoundingClientRect().top >= name.getBoundingClientRect().bottom : null };
  });

  // Drops: an item's name is a link, a currency's is plain words.
  var drops = document.getElementById("drops");
  out.drops = ["item", "currency"].map(function (kind) {
    var row = el("div", "drow"); row.appendChild(el("span", "gicon"));
    var what = el("span", "d-what");
    what.appendChild(kind === "item" ? el("button", "linkish", "Ancient Bone") : el("span", null, "Karma"));
    row.appendChild(what); drops.appendChild(row);
    return textX(what);
  });

  // The steps: the shortest label and the longest, at two depths.
  var steps = document.getElementById("steps");
  var LABELS = ["Buy", "Already have it", "No known way", "Mystic Forge"];
  function legs(depth) {
    return "<ul>" + LABELS.map(function (label) {
      return "<li><div class='leg'><span class='kind'>" + label + "</span><span>" +
        window.compassIcon.html(thing) + "1 × Thing</span><span class='amount'>1c</span></div>" +
        (depth < 2 && label === "Buy" ? legs(depth + 1) : "") + "</li>";
    }).join("") + "</ul>";
  }
  steps.innerHTML = legs(1);
  var icons = {};
  steps.querySelectorAll(".leg").forEach(function (leg) {
    var depth = 0, p = leg.parentElement;
    while (p && p !== steps) { if (p.tagName === "UL") depth++; p = p.parentElement; }
    var x = Math.round(leg.querySelector(".gicon").getBoundingClientRect().left);
    (icons["depth " + depth] = icons["depth " + depth] || []).push(x);
  });
  out.steps = icons;

  // The gem store tab (block 13, 6d; the old box went in 6h): one grid for every
  // fold and every week - a table in a fold and a table in a week inside
  // "Coming back" - short words beside long ones in every column.
  var gems = document.getElementById("gemstore-grid");
  var KEYS = ["star", "item", "state", "kind", "gems", "gold", "yours"];
  var ROWS = [["", "item", "in the store", "kind", "gems", "today's gold", "yours?"],
              ["☆", "Rebel Long and Short Boots Package", "until Fri 25 Sep · 5 days left", "bundle", "400", "15g", "not unlocked"],
              ["★", "Stone", "always in the store", "mini", "5", "1c", ""]];
  function aTable(holder) {
    var table = el("div", "gstable");
    ROWS.forEach(function (words, at) {
      var row = el("div", "gsrow" + (at === 0 ? " gshead" : ""));
      KEYS.forEach(function (key, i) { row.appendChild(el("div", "gscell gs-" + key, words[i])); });
      table.appendChild(row);
    });
    var scroll = el("div", "gsscroll");
    scroll.appendChild(table);
    holder.appendChild(scroll);
  }
  var fold = el("details", "foldbox"); fold.open = true; fold.appendChild(el("summary", null, "In the store now"));
  aTable(fold); gems.appendChild(fold);
  var coming = el("details", "foldbox"); coming.open = true; coming.appendChild(el("summary", null, "Coming back"));
  var week = el("details", "foldbox nested"); week.open = true; week.appendChild(el("summary", null, "Fri 25 Sep"));
  aTable(week); coming.appendChild(week); gems.appendChild(coming);
  out.gems = KEYS.map(function (key) {
    return [].map.call(gems.querySelectorAll(".gs-" + key), function (c) {
      return Math.round(c.getBoundingClientRect().left); });
  });
  document.getElementById("out").textContent = JSON.stringify(out);
})();
</script></body></html>"""


def run_page() -> dict:
    from tests.test_the_map_engine_redraws import edge

    found = edge()
    if found is None:
        raise unittest.SkipTest("no browser of the window's own engine on this machine")
    folder = Path(tempfile.mkdtemp(prefix="names-one-x-"))
    try:
        for name in ("app.css", "icon.js", "app.js"):
            shutil.copyfile(WEB / name, folder / name)
        (folder / "page.html").write_text(PAGE, encoding="utf-8")
        out = subprocess.run(
            [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
             "--disable-extensions", "--window-size=2000,1090", "--virtual-time-budget=3000",
             f"--user-data-dir={folder / 'profile'}", "--dump-dom", (folder / "page.html").as_uri()],
            capture_output=True, timeout=180)
        page = out.stdout.decode("utf-8", "replace")
        if 'id="out"' not in page:
            raise AssertionError(f"Edge printed no page: {out.stderr[:400]!r}")
        said = page.split('<div id="out">')[1].split("</div>")[0]
        if said == "running":
            raise AssertionError("the page never finished")
        return json.loads(said.replace("&quot;", '"').replace("&amp;", "&")
                          .replace("&lt;", "<").replace("&gt;", ">"))
    finally:
        shutil.rmtree(folder, ignore_errors=True)


class EveryNameStartsAtOneXTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.said = run_page()

    def test_the_plans_names_start_at_one_x_with_the_clock_or_without(self) -> None:
        names = {row["name"] for row in self.said["plan"]}
        self.assertEqual(1, len(names), self.said["plan"])

    def test_the_start_now_chip_is_on_its_own_line_under_the_name_with_the_clock_first(self) -> None:
        name_x = self.said["plan"][0]["name"]
        for row in self.said["plan"]:
            if row["chip"] is None:
                continue
            self.assertTrue(row["chipUnder"], row)
            self.assertTrue(row["clockFirst"], row)
            self.assertEqual(name_x, row["chipBox"], "the chip's line starts where the names start")

    def test_what_runs_onto_a_second_line_starts_under_the_name(self) -> None:
        long_row = self.said["plan"][3]
        self.assertEqual(round(self.said["plan"][0]["name"]), long_row["lastLinkLineStart"], long_row)

    def test_do_next_names_start_at_one_x_and_the_chip_goes_under(self) -> None:
        first, second = self.said["donext"]
        self.assertEqual(first["name"], second["name"])
        self.assertTrue(first["chipUnder"])
        self.assertIsNone(second["chip"])

    def test_a_linked_name_starts_where_a_plain_one_does(self) -> None:
        item, currency = self.said["drops"]
        self.assertEqual(item, currency)

    def test_the_steps_icon_stands_at_one_x_per_depth_whatever_the_label(self) -> None:
        for depth, xs in self.said["steps"].items():
            self.assertEqual(1, len(set(xs)), f"{depth}: {xs}")
        self.assertEqual({"depth 1", "depth 2"}, set(self.said["steps"]))

    def test_every_gem_store_cell_starts_where_its_heading_starts(self) -> None:
        """Rewritten onto the store's own grid (block 13, 6d and 6h): every cell of a
        column at its heading's x, in a fold and in a week inside a fold alike."""
        for key, xs in zip(("star", "item", "state", "kind", "gems", "gold", "yours"), self.said["gems"]):
            self.assertEqual(6, len(xs), key)
            self.assertEqual(1, len(set(xs)), f"{key}: {xs}")


class TheRulesThatDoItTests(unittest.TestCase):
    css = (WEB / "app.css").read_text(encoding="utf-8")

    def test_the_icon_and_its_empty_place_are_32_px_with_their_gap(self) -> None:
        self.assertIn(".gicon{display:inline-block;vertical-align:middle;flex:0 0 26px;width:26px;height:26px;", self.css)
        # The top-level rule, not ".results .gicon" above it.
        self.assertIn("margin-right:6px}", self.css.split("\n.gicon{", 1)[1].split("}", 1)[0] + "}")
        self.assertIn(".planrow .cell.stepcell,.ccrow .c-what{padding-left:32px;text-indent:-32px}", self.css)

    def test_a_link_that_is_the_name_is_not_padded(self) -> None:
        self.assertIn(".linkish:first-child,.gicon+.linkish,.nopic+.linkish{padding-left:0}", self.css)

    def test_the_label_is_a_column_of_one_width(self) -> None:
        self.assertIn("flex:0 0 100px;width:100px;white-space:nowrap}", self.css)
        self.assertIn(".steps .detail{font-size:12px;color:var(--muted);margin-left:108px}", self.css)

    def test_both_screens_draw_the_one_chip_and_no_loose_clock(self) -> None:
        for name in ("projects.js", "command.js"):
            said = (WEB / name).read_text(encoding="utf-8")
            self.assertIn("window.compassMarks.startNow(", said, name)
            self.assertNotIn("compassMarks.clock", said, name)
            self.assertNotIn('"chip startnow"', said, name)


if __name__ == "__main__":
    unittest.main()
