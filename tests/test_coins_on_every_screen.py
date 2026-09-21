"""Gold is drawn as coins, on every screen (block 14, section 3; list items 84 and 80).

His decision, 21 September, on seeing the Gem store's coins beside the Market's
letters: "I actually like the coins, we'll do that for every screen".  There was
no shared display: eight private formatters, four of them writing letters
("4g52s07c").  Now ONE display in compass/web/money.js draws every amount in a
cell, and ONE pass in the same file draws the amounts the payload writes inside
its sentences - which keep their words exactly as they are for the typed
commands, check, the door and the hook.  Letters stay only where a coin cannot
be drawn: a title, an aria-label, an <option>, an input's value, a chart's axis,
what a chip copies.

And the Drops tab (item 80): a Coin row is worth its own amount; another wallet
currency says "a wallet currency"; "not priced" stays for an item nothing prices.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "compass" / "web"
KEPT = Path(__file__).resolve().parent / "data" / "sentences-with-amounts-2026-09-21.json"


class OneDisplayTests(unittest.TestCase):
    def test_no_private_formatter_is_left(self) -> None:
        """A search of compass/web for `function money` and `moneyText` outside money.js."""
        found = []
        for path in sorted(WEB.glob("*.js")):
            if path.name == "money.js":
                continue
            text = path.read_text(encoding="utf-8")
            for line_number, line in enumerate(text.splitlines(), start=1):
                if re.search(r"function money\b|\bmoneyText\b", line):
                    found.append(f"{path.name}:{line_number}: {line.strip()}")
        self.assertEqual([], found)

    def test_every_screen_that_draws_money_uses_the_one_display(self) -> None:
        for name in ("app.js", "market.js", "drops.js", "command.js", "alerts.js", "gemstore.js"):
            text = (WEB / name).read_text(encoding="utf-8")
            self.assertRegex(text, r"window\.compassMoney\.(coins|html)\(", name)
            self.assertIn("window.compassMoney.coinsIn(", text, f"{name} never draws its sentences' amounts")
        self.assertIn("window.compassMoney.coinsIn(", (WEB / "projects.js").read_text(encoding="utf-8"))

    def test_an_amount_never_wraps_away_from_its_coin(self) -> None:
        self.assertIn(".money{white-space:nowrap}", (WEB / "app.css").read_text(encoding="utf-8"))


class TheDropsWorthTests(unittest.TestCase):
    def _row(self, kind: str, entity: int, quantity: int, price: int | None) -> dict:
        from compass import blackbox
        from compass.drops import KIND_DROP, Verdict
        from compass.screens import drops as screen

        event = blackbox.Event(id=1, dedup_key="k", occurred_at="2026-09-20T12:00:00+00:00", machine="CHINO-DESKTOP",
                               character="Babyrasta", entity_kind=kind, entity_id=entity, quantity=quantity,
                               map_id=1330, map_name="Hearth's Glow", name="x", rarity="Basic", tradable=True,
                               unit_price_copper=price, source_entity_id=None, source_name="")
        return screen.row_of(event, Verdict(KIND_DROP, says="", confirmed=True))

    def test_a_coin_row_is_worth_its_own_amount(self) -> None:
        self.assertEqual((52, ""), (self._row("currency", 1, 52, None)["worth"], self._row("currency", 1, 52, None)["worth_text"]))
        self.assertEqual(-487, self._row("currency", 1, -487, None)["worth"], "minus 4 silver 87")
        self.assertEqual(-487, self._row("currency", 1, -487, 1)["worth"], "whatever the archive priced a coin at")

    def test_another_wallet_currency_says_what_it_is(self) -> None:
        from compass.screens.drops import A_WALLET_CURRENCY

        row = self._row("currency", 2, 1200, None)
        self.assertEqual((None, "a wallet currency"), (row["worth"], row["worth_text"]))
        self.assertEqual("a wallet currency", A_WALLET_CURRENCY)

    def test_an_item_nothing_prices_is_still_not_priced(self) -> None:
        self.assertEqual((None, "not priced"), (self._row("item", 24295, 1, None)["worth"],
                                                self._row("item", 24295, 1, None)["worth_text"]))
        self.assertEqual(8000, self._row("item", 24295, 2, 4000)["worth"])


PAGE = """<!doctype html><meta charset="utf-8">
<div id="host"><p id="said"></p><p id="walked">the other 1,182 cost 4s 56c each, and 3 more cost 96g
  <input id="box" value="1g 02s 03c"><select><option>1g 02s 03c</option></select>
  <span class="chip">[&amp;BMULAAA=] 5c</span><span data-letters="1">17g</span>
  <b title="12g 00s 00c">12g 00s 00c</b></p></div>
<div id="out">running</div>
<script src="money.js"></script>
<script>
  var KEPT = __KEPT__, NOT = __NOT__;
  var M = window.compassMoney, result = {};
  result.kept = KEPT.map(function (k) { return M.amounts(k.sentence).map(function (a) { return a.copper; }); });
  result.not = NOT.map(function (t) { return M.amounts(t).map(function (a) { return a.said; }); });
  result.forms = ["8,771g 34s 95c", "45s 07c", "7c", "0c", "-4s 87c", "96g", "1g 05s", "45s", "1g 00s 05c"]
    .map(function (t) { return M.amounts(t).map(function (a) { return a.copper; }); });
  var coin = M.coins(-487);
  result.minus = { text: coin.textContent, label: coin.getAttribute("aria-label"),
                   parts: Array.prototype.map.call(coin.querySelectorAll("span"), function (s) { return s.className; }) };
  var plus = M.coins(1203, { plus: true });
  result.plus = { text: plus.textContent, label: plus.getAttribute("aria-label") };
  var none = M.coins(null, { none: "not priced" });
  result.none = { text: none.textContent, cls: none.className };
  result.gold = M.coins(87713495).textContent;
  result.words = [M.words(87713495), M.words(-487), M.words(null), M.words(7)];
  var made = M.sentence("buy it now for 1g 05s <b>not markup</b>");
  result.sentence = Array.prototype.map.call(made.childNodes, function (n) {
    return n.nodeType === 3 ? "text:" + n.nodeValue : n.className + ":" + n.getAttribute("aria-label"); });
  M.fill(document.getElementById("said"), "worth about 3g 37s 40c if sold");
  result.filled = document.getElementById("said").querySelectorAll(".money").length;
  M.coinsIn(document.getElementById("walked"));
  var walked = document.getElementById("walked");
  result.walked = { coins: walked.querySelectorAll(".money").length,
                    input: document.getElementById("box").value,
                    option: walked.querySelector("option").textContent,
                    chip: walked.querySelector(".chip").textContent,
                    kept: walked.querySelector("[data-letters]").textContent,
                    title: walked.querySelector("b").getAttribute("title") };
  M.coinsIn(walked);
  result.again = walked.querySelectorAll(".money").length;
  document.getElementById("out").textContent = JSON.stringify(result);
</script>
"""

#: Texts that hold no amount: times, counts, chat codes and near misses (the
#: names on disk are swept whole by the truth run, 154,609 of them, none changed).
NOT_AMOUNTS = [
    "currency routes worked out 07:32, 131 s", "4 d", "24 h", "in 2 h 30 min", "about 8 h each",
    "1,486 WvW Skirmish Claim Ticket", "[&BMULAAA=]", "[&AgH1WQAA]", "12345g", "x5c", "5cm", "3s-6s",
    "2026-09-21", "10:12", "Research Note 15,650", "the read at 02:02 failed",
]


@unittest.skipUnless(sys.platform == "win32", "the window runs on Edge's engine, on Windows")
class ThePassInThePageTests(unittest.TestCase):
    said: dict = {}

    @classmethod
    def setUpClass(cls) -> None:
        from tests.test_the_flips_table_sorts_and_filters import _edge, run_page

        if _edge() is None:                                      # pragma: no cover
            raise unittest.SkipTest("Microsoft Edge is not installed here")
        kept = json.loads(KEPT.read_text(encoding="utf-8"))["sentences"]
        cls.kept = kept
        page = PAGE.replace("__KEPT__", json.dumps(kept)).replace("__NOT__", json.dumps(NOT_AMOUNTS))
        cls.said = run_page(page, ("money.js",))

    def test_forty_real_sentences_every_amount_found_none_invented(self) -> None:
        self.assertEqual(40, len(self.kept))
        self.assertEqual([k["amounts"] for k in self.kept], self.said["kept"])

    def test_times_counts_codes_and_names_are_left_alone(self) -> None:
        self.assertEqual([[] for _ in NOT_AMOUNTS], self.said["not"], list(zip(NOT_AMOUNTS, self.said["not"])))

    def test_exactly_the_forms_the_two_python_writers_produce(self) -> None:
        self.assertEqual([[87713495], [4507], [7], [0], [-487], [960000], [10500], [4500], [10005]], self.said["forms"])

    def test_the_one_display(self) -> None:
        self.assertEqual({"text": "−4" + "87", "label": "-4s 87c", "parts": ["s", "c"]}, self.said["minus"])
        self.assertEqual({"text": "+1203", "label": "+12s 03c"}, self.said["plus"])
        self.assertEqual({"text": "not priced", "cls": "muted"}, self.said["none"])
        self.assertEqual("8,7713495", self.said["gold"])
        self.assertEqual(["8,771g 34s 95c", "-4s 87c", "none", "7c"], self.said["words"])

    def test_a_sentence_is_built_as_nodes_never_pasted_as_markup(self) -> None:
        self.assertEqual(["text:buy it now for ", "money:1g 05s 00c", "text: <b>not markup</b>"], self.said["sentence"])
        self.assertEqual(1, self.said["filled"])

    def test_where_a_coin_cannot_be_drawn_the_letters_stay(self) -> None:
        walked = self.said["walked"]
        self.assertEqual(3, walked["coins"], "4s 56c, 96g and the bold 12g")
        self.assertEqual("1g 02s 03c", walked["input"])
        self.assertEqual("1g 02s 03c", walked["option"])
        self.assertEqual("[&BMULAAA=] 5c", walked["chip"])
        self.assertEqual("17g", walked["kept"])
        self.assertEqual("12g 00s 00c", walked["title"])
        self.assertEqual(3, self.said["again"], "a second pass draws nothing twice")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
