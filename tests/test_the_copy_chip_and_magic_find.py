"""The copy chip and the magic find column on the Drops tab (block 17, section 8;
his decision of 23 September 20:38, the words approved 20:5x).

Right after an item's name on a Drops row, the shared chip reading "copy": it
puts the name on the clipboard and says "copied" for two seconds, and its
tooltip reads "click to copy the name".  A click on the name still opens the
item's screen.  A new last column, "magic find": the number at the moment of the
drop - the archive's field for Black Box's rows, the record's for Compass's -
and "not recorded" where there is none.  The number is shown and never used as
the explanation of anything.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import blackbox, droprecord
from compass.blackbox import Event
from compass.drops import Verdict, classify
from compass.everywhere import NO_MAGIC_FIND
from compass.screens import drops as screen
from tests.compass_support import temp_root
from tests.test_blackbox_reader import SCHEMA

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "compass" / "web"
DAY = "2026-09-14"


def an_event(**kw) -> Event:
    base = dict(id=1, dedup_key="k1", occurred_at=f"{DAY}T16:00:01.1234567+00:00", character="Babyrasta",
                entity_kind="item", entity_id=24277, quantity=3, name="Pile of Crystalline Dust", rarity="Rare",
                unit_price_copper=2104)
    base.update(kw)
    return Event(**base)


class TheColumnTests(unittest.TestCase):
    def test_magic_find_is_the_new_last_column(self) -> None:
        self.assertEqual(("mf", "magic find"), screen.COLUMNS[-1])
        said = screen.build()
        self.assertEqual({"key": "mf", "label": "magic find"}, said["columns"][-1])

    def test_a_row_says_its_number(self) -> None:
        row = screen.row_of(an_event(magic_find=427), classify(an_event(magic_find=427)))
        self.assertEqual((427, "427"), (row["magic_find"], row["magic_find_text"]))

    def test_a_row_without_one_reads_not_recorded(self) -> None:
        row = screen.row_of(an_event(), classify(an_event()))
        self.assertEqual((None, "not recorded"), (row["magic_find"], row["magic_find_text"]))
        self.assertEqual("not recorded", NO_MAGIC_FIND)

    def test_a_trade_reads_not_recorded(self) -> None:
        trade = SimpleNamespace(item_id=24277, quantity=5, price=2000, at=_dt.datetime(2026, 9, 14, 16, tzinfo=_dt.timezone.utc),
                                kind="sell", source="api")
        row = screen.trade_row(trade, SimpleNamespace(name="Pile of Crystalline Dust", icon="", rarity="Rare"))
        self.assertEqual((None, "not recorded"), (row["magic_find"], row["magic_find_text"]))

    def test_the_number_explains_nothing(self) -> None:
        """The same row with and without a magic find says the same everywhere
        else: the verdict, the worth, the from column."""
        with_it = screen.row_of(an_event(magic_find=602), Verdict("drop", says="dropped"))
        without = screen.row_of(an_event(), Verdict("drop", says="dropped"))
        for key in with_it:
            if key not in ("magic_find", "magic_find_text"):
                self.assertEqual(without[key], with_it[key], key)


class WhereTheNumberComesFromTests(unittest.TestCase):
    def test_black_boxs_rows_carry_the_archives_field(self) -> None:
        root = temp_root()
        path = root / "archive.db"
        conn = sqlite3.connect(path)
        conn.executescript(SCHEMA)
        conn.execute("INSERT INTO schema_version VALUES (1, '2026-09-08T08:26:34Z')")
        conn.execute("INSERT INTO events VALUES (1,'k',1,'CHINO-DESKTOP','2026-09-14T16:00:00+00:00','','Babyrasta',"
                     "431,'item',24277,1,1330,'drf-live',2104,'live',NULL,NULL,0,0,0)")
        conn.commit()
        conn.close()
        feed = blackbox.Archive(path).feed(day=DAY, limit=10)
        self.assertEqual([431], [e.magic_find for e in feed])

    def test_compasss_rows_carry_the_records(self) -> None:
        line = {"key": "drflive:c:1", "at": f"{DAY}T16:00:01.1234567+00:00", "character": "Babyrasta",
                "magic_find": 427, "items": [[24277, 3]], "currencies": [], "container": None,
                "map_id": None, "map_name": None, "seen_by": ["CHINO-DESKTOP"], "machine": "CHINO-DESKTOP"}
        self.assertEqual([427], [e.magic_find for e in droprecord.to_events(line)])
        self.assertEqual([None], [e.magic_find for e in droprecord.to_events(dict(line, magic_find=None))])


def run_page(page: str, budget_ms: int = 8000) -> dict:
    from tests.test_the_map_engine_redraws import edge

    found = edge()
    if found is None:                                            # pragma: no cover
        raise unittest.SkipTest("Microsoft Edge is not installed here")
    folder = Path(tempfile.mkdtemp(prefix="copy-chip-"))
    for name in ("chip.js", "drops.js", "app.css", "tokens.css"):
        shutil.copyfile(WEB / name, folder / name)
    (folder / "page.html").write_text(page, encoding="utf-8")
    out = subprocess.run(
        [str(found), "--headless=new", "--disable-gpu", "--no-first-run", "--no-sandbox",
         "--disable-extensions", f"--virtual-time-budget={budget_ms}",
         f"--user-data-dir={folder / 'profile'}", "--dump-dom", (folder / "page.html").as_uri()],
        capture_output=True, timeout=180)
    text = out.stdout.decode("utf-8", "replace")
    if 'id="out"' not in text:                                   # pragma: no cover
        raise AssertionError(f"Edge printed no page: {out.stderr[:400]!r}")
    said = text.split('<div id="out">')[1].split("</div>")[0]
    if said == "running":                                        # pragma: no cover
        raise AssertionError("the page never finished")
    return json.loads(said.replace("&quot;", '"').replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))


PAGE = """<!doctype html><meta charset="utf-8">
<link rel="stylesheet" href="tokens.css"><link rel="stylesheet" href="app.css">
<button id="nav-drops">Drops</button>
<section id="drops"><h2 id="drops-title"></h2><div id="drops-sub"></div><div id="drops-filters"></div>
<div id="drops-controls"></div><div class="drow head" id="drops-head"></div><div id="drops-rows"></div></section>
<div id="out">running</div>
<script>
  window.compassIcon = { make: function () { return null; }, before: function () {} };
  window.compassMoney = { coins: function () { return document.createTextNode(""); }, coinsIn: function () {},
                          make: function () { return document.createElement("span"); } };
  window.compassScreens = { show: function () {} };
  window.compassStamps = { whenMoved: function (name, stamp, fn) { fn(""); } };
  var PAYLOAD = __PAYLOAD__;
  window.fetch = function () { return Promise.resolve({ json: function () { return Promise.resolve(PAYLOAD); } }); };
  var copied = [];
  Object.defineProperty(navigator, "clipboard", { configurable: true,
    value: { writeText: function (t) { copied.push(t); return Promise.resolve(); } } });
</script>
<script src="chip.js"></script><script src="drops.js"></script>
<script>
  var said = {};
  var rowClicks = 0;
  window.compassDrops.open();
  setTimeout(function () {
    var rows = Array.prototype.slice.call(document.querySelectorAll("#drops-rows .drow"));
    said.rows = rows.length;
    said.head = Array.prototype.map.call(document.querySelectorAll("#drops-head span"), function (s) { return s.textContent; });
    said.mf = rows.map(function (r) { var c = r.querySelector(".d-mf"); return c ? c.textContent : null; });
    said.last = rows.map(function (r) { return r.lastElementChild.className; });
    var what = rows[0].querySelector(".d-what");
    var name = what.children[0], chip = what.children[1];
    said.order = [name.textContent, chip.textContent];
    said.nameTitle = name.title;
    said.chipTitle = chip.title;
    said.chips = rows.map(function (r) { return r.querySelectorAll(".namecopy").length; });
    rows[0].addEventListener("click", function () { rowClicks += 1; });
    chip.click();
    setTimeout(function () {
      said.copied = copied.slice();
      said.saysAtOnce = chip.textContent;
      said.rowClicks = rowClicks;
      setTimeout(function () {
        said.saysAfter = chip.textContent;
        document.getElementById("out").textContent = JSON.stringify(said);
      }, 2300);
    }, 200);
  }, 500);
</script>
"""


class TheChipTests(unittest.TestCase):
    """The chip's own test, on the Drops tab's own code in the window's engine."""

    @classmethod
    def setUpClass(cls) -> None:
        drop = an_event(name="Viper's Abomination Dagger", entity_id=49424, quantity=1, magic_find=431)
        coin = an_event(id=2, dedup_key="k2", entity_kind="currency", entity_id=1, name="Coin", quantity=125,
                        unit_price_copper=None)
        payload = screen.build([(DAY, [(drop, Verdict("drop", says="dropped")),
                                       (coin, Verdict("coin", says=""))])], since=DAY, until=DAY)
        cls.said = run_page(PAGE.replace("__PAYLOAD__", json.dumps(payload)))

    def test_copy_sits_right_after_the_name(self) -> None:
        self.assertEqual(["Viper's Abomination Dagger", "copy"], self.said["order"])
        self.assertEqual("open this item", self.said["nameTitle"], "the name is still the button that opens the item")

    def test_its_tooltip(self) -> None:
        self.assertEqual("click to copy the name", self.said["chipTitle"])

    def test_it_copies_the_name_and_says_copied_for_two_seconds(self) -> None:
        self.assertEqual(["Viper's Abomination Dagger"], self.said["copied"])
        self.assertEqual("copied", self.said["saysAtOnce"])
        self.assertEqual("copy", self.said["saysAfter"], "and then it reads copy again, never the name")

    def test_its_click_is_its_own(self) -> None:
        self.assertEqual(0, self.said["rowClicks"], "a click on the chip never reaches the row")

    def test_an_item_row_has_the_chip_and_a_currency_row_does_not(self) -> None:
        self.assertEqual([1, 0], self.said["chips"])

    def test_the_column_is_drawn_last_on_every_row(self) -> None:
        self.assertEqual("magic find", self.said["head"][-1])
        self.assertEqual(["431", "not recorded"], self.said["mf"])
        self.assertTrue(all(c.startswith("d-mf") for c in self.said["last"]))


if __name__ == "__main__":
    unittest.main()
