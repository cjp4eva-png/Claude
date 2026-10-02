"""(block 42, section 4; THE list item 190, his 157 - the write-up's "BUILD THIS FIRST") The trades added up by item,
over EVERY trade - never a page.

The facts of 1 October: the trades tool summed its summary sentence over every row ("In the last N days you bought X
for Y in all"), but asking how much he spent on one thing over two years meant 28,645 raw rows, cut at 300.  Now
trades_totals answers ONE LINE PER ITEM - its name and id, how many trades, the quantity, the coins in all and the
average each (the money sentence and the number) - largest coins first, over every trade of the range (days back, or
from and to dates) and the side; the grand total over every item always present, never paged, and equal to the trades
tool's summary for the same range and side; the item lines paged by the shared rule; the range the trades really
cover and where they came from said.
"""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.mcp import words

from tests.compass_support import temp_root
from tests.test_phone_1_live_layer import NOW
from tests.test_the_door_pages_every_answer import a_trading_look, made_trades


class TheTotals(unittest.TestCase):
    def setUp(self) -> None:
        self.look, questions = a_trading_look(temp_root(), 1234, 300)
        tools = {t.name: t for t in questions.tools()}
        self.totals, self.trades = tools["trades_totals"], tools["trades"]
        self.buys = [t for t in made_trades(1234, 300) if t["kind"] == "history_buy"]

    def test_one_day_is_the_last_day_never_the_last_1_days(self) -> None:
        """Block 43, section 1(g) (his 247): "In the last 1 days you bought 45 of 1 different item ..." - "In the last
        day" now, on both trades tools; more days keep their number."""
        for tool in (self.totals, self.trades):
            said = tool.handler({"side": "bought", "days": 1})
            self.assertNotIn("last 1 days", said["spoken"])
            self.assertIn("the last day", said["spoken"].replace("The last day", "the last day"))
        self.assertIn("In the last 730 days", self.totals.handler({"side": "bought", "days": 730})["spoken"])

    def test_one_line_per_item_largest_coins_first(self) -> None:
        said = self.totals.handler({"side": "bought", "days": 730})
        lines = said["rows"]
        self.assertEqual(3, len(lines))
        self.assertEqual(sorted((l["coins"] for l in lines), reverse=True), [l["coins"] for l in lines])
        top = lines[0]
        mine = [t for t in self.buys if t["item_id"] == top["item_id"]]
        self.assertEqual(len(mine), top["trades"])
        self.assertEqual(sum(t["quantity"] for t in mine), top["quantity"])
        self.assertEqual(sum(t["quantity"] * t["price"] for t in mine), top["coins"])
        self.assertEqual(round(top["coins"] / top["quantity"]), top["each"])
        self.assertEqual(words.exact_gold(top["coins"]), top["coins_words"])
        self.assertEqual(words.exact_gold(top["each"]), top["each_words"])
        self.assertIn(top["item"], ("Glob of Ectoplasm", "Vial of Weak Blood", "Piece of Rare Unidentified Gear"))

    def test_the_grand_total_is_over_every_trade_and_equals_the_trades_summary(self) -> None:
        said = self.totals.handler({"side": "bought", "days": 730, "rows": 1})
        total = said["totals"]["bought"]
        self.assertEqual((1234, 3), (total["trades"], total["items"]))
        self.assertEqual(sum(t["quantity"] for t in self.buys), total["quantity"])
        self.assertEqual(sum(t["quantity"] * t["price"] for t in self.buys), total["coins"])
        self.assertEqual(1, len(said["rows"]), "the lines are paged")
        self.assertEqual({"from": 1, "to": 1, "of": 3}, said["rows_shown"], "the grand total is not")
        summary = self.trades.handler({"side": "bought", "days": 730})["spoken"]
        self.assertIn(f"you bought {total['quantity']:,} of 3 different items for {words.gold(total['coins'])} in all",
                      summary)
        self.assertIn(f"you bought {total['quantity']:,} of 3 different items for {words.gold(total['coins'])} in all",
                      said["spoken"])

    def test_the_totals_equal_the_sum_of_the_rows_read_page_by_page(self) -> None:
        start, rows = 1, []
        while True:
            page = self.trades.handler({"side": "bought", "days": 730, "start": start, "rows": 97})
            rows += page["rows"]
            if page["rows_shown"]["to"] >= page["rows_shown"]["of"]:
                break
            start = page["rows_shown"]["to"] + 1
        said = self.totals.handler({"side": "bought", "days": 730})
        for line in said["rows"]:
            mine = [r for r in rows if r["item_id"] == line["item_id"]]
            self.assertEqual((len(mine), sum(r["quantity"] for r in mine), sum(r["quantity"] * r["each"] for r in mine)),
                             (line["trades"], line["quantity"], line["coins"]), line["item"])
        whole = said["totals"]["bought"]
        self.assertEqual((sum(r["quantity"] for r in rows), sum(r["quantity"] * r["each"] for r in rows)),
                         (whole["quantity"], whole["coins"]))

    def test_the_range_by_dates_and_what_it_really_covers(self) -> None:
        first_day = (NOW - _dt.timedelta(days=20)).astimezone().strftime("%Y-%m-%d")
        last_day = (NOW - _dt.timedelta(days=10)).astimezone().strftime("%Y-%m-%d")
        said = self.totals.handler({"side": "bought", "from": first_day, "to": last_day})
        covered = said["covers"]
        self.assertTrue(covered["first"] >= (NOW - _dt.timedelta(days=21)).strftime("%Y-%m-%d"))
        self.assertTrue(covered["last"] <= (NOW - _dt.timedelta(days=9)).strftime("%Y-%m-%dT23:59:59Z"))
        self.assertEqual({"from": first_day, "to": last_day}, said["range"])
        self.assertIn("Compass's own record", said["rows_from"])

    def test_a_range_with_no_trades_says_so_plainly(self) -> None:
        said = self.totals.handler({"side": "sold", "from": "2020-01-01", "to": "2020-01-31"})
        self.assertEqual([], said["rows"])
        self.assertTrue(said["spoken"].startswith("No trades sold from 1 January 2020 to 31 January 2020"), said["spoken"])
        self.assertEqual({"trades": 0, "items": 0, "quantity": 0, "coins": 0, "coins_words": "no coin at all"},
                         said["totals"]["sold"])

    def test_both_answers_say_aloud_the_days_the_trades_really_cover(self) -> None:
        oldest = min(_dt.datetime.fromisoformat(t["purchased"]) for t in self.buys).astimezone()
        newest = max(_dt.datetime.fromisoformat(t["purchased"]) for t in self.buys).astimezone()
        said = f"The trades found run from {oldest.day} {oldest:%B %Y} to {newest.day} {newest:%B %Y}"
        self.assertNotEqual(oldest.date(), (NOW - _dt.timedelta(days=730)).astimezone().date(),
                            "730 days asked, fewer days of trades on record")
        for tool in (self.totals, self.trades):
            self.assertIn(said, tool.handler({"side": "bought", "days": 730})["spoken"], tool.name)
        self.assertIn(said, self.trades.handler({"side": "bought", "days": 730, "rows": 10})["spoken"],
                      "said on a page that leaves rows out too")
        both = self.totals.handler({"side": "both", "days": 730, "rows": 1})["spoken"]
        self.assertIn("The trades found run from", both, "with both sides, the most coins and the page sentence")
        self.assertIn("Rows 1 to 1 of", both)

    def test_both_sides_each_their_own_total(self) -> None:
        said = self.totals.handler({"side": "both", "days": 730})
        self.assertEqual({"bought", "sold"}, set(said["totals"]))
        self.assertEqual(300, said["totals"]["sold"]["trades"])
        self.assertTrue(all(l["section"] in ("bought", "sold") for l in said["rows"]))

    def test_the_range_is_asked_one_way(self) -> None:
        with self.assertRaises(ValueError):
            self.totals.handler({"days": 30, "from": "2026-09-01"})
        with self.assertRaises(ValueError):
            self.totals.handler({"from": "1 September"})


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
