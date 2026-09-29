"""Block 32, section 1: a wallet currency on the Drops tab is worth the gold the plans give it,
and the word "vendor" stands before the coins (THE list items 174 and 176).

His words, 28 September: "2. Yes" to the same gold value the plans give that currency, then
"Just the value in gold and that's it."; "Keep the vendor wording", "But you should put the
vendor word on the left side of the coin so all the coins line up."

Block 33, section 3 made the value the plans' own - the whole ladder through
``CurrencyRate.value_of``, never the smallest rung's rate times the quantity - so every
expected number here is ``value_of`` on the fixture, and the fixture's ladders are written
ASCENDING as his real file is (``value_of`` walks the rungs in file order; the Festival Token
ladder here listed its 10,000 rung first and answered 2,700 for 27 where the plans say 3,333).
"""

from __future__ import annotations

import unittest
from pathlib import Path

from compass.blackbox import Event
from compass.drops import KIND_CURRENCY, KIND_DROP, KIND_SPENT, Verdict
from compass.graph.currencies import CurrencyRate, CurrencyRates, Rung
from compass.screens import drops as screen
from tests.page_files import WEB

ROOT = Path(__file__).resolve().parent.parent


def rates() -> CurrencyRates:
    return CurrencyRates({
        1: CurrencyRate(1, "Coin", "coin", [Rung(1000, 1000, 1000, ("gold is gold",))]),
        50: CurrencyRate(50, "Festival Token", "derived", [Rung(1000, 1000, 123456, ("a",)),
                                                            Rung(10000, 9000, 900000, ("b",))]),
        2: CurrencyRate(2, "Karma", "derived", [Rung(1000, 987, 21586, ("k",)), Rung(10000, 9870, 200000, ("k",))]),
        30: CurrencyRate(30, "PvP League Ticket", "unknown", [], waiting=["no route"]),
    })


def a_row(entity: int, quantity: int, name: str, kind: str = "currency") -> Event:
    return Event(id=0, dedup_key=f"k:{entity}:{quantity}", occurred_at="2026-09-27T22:02:08.9640000+00:00",
                 character="Supply Side Jesuz", entity_kind=kind, entity_id=entity, quantity=quantity, name=name)


class TheValuesTests(unittest.TestCase):
    def test_every_known_ladder_and_no_coin_and_no_unknown(self) -> None:
        values = screen.currency_values(rates())
        self.assertEqual({50, 2}, set(values.rates))
        self.assertEqual(123456, values.worth(50, 1000), "the 1,000 rung whole")
        self.assertEqual(rates().get(50).value_of(27), values.worth(50, 27))

    def test_it_is_what_the_plans_value_that_many_at(self) -> None:
        karma = rates().get(2)
        values = screen.currency_values(rates())
        for quantity in (1, 260, 987, 5000, 9870):
            self.assertEqual(karma.value_of(quantity), values.worth(2, quantity), quantity)
        self.assertEqual(102187, values.worth(2, 5000), "the ladder read up, not 5,000 times the 1,000 rung's rate")


class TheRowTests(unittest.TestCase):
    def test_a_festival_token_row_is_its_coins_and_nothing_after(self) -> None:
        row = screen.row_of(a_row(50, 27, "Festival Token"), Verdict(KIND_CURRENCY, says="opened: Zephyrite Supply Box"),
                            screen.currency_values(rates()))
        self.assertEqual(rates().get(50).value_of(27), row["worth"])
        self.assertEqual(3333, row["worth"])
        self.assertEqual("", row["worth_text"])
        self.assertEqual(screen.BASIS_BUY_ORDER, row["basis"])

    def test_no_figure_on_record_keeps_a_wallet_currency(self) -> None:
        values = screen.currency_values(rates())
        for event in (a_row(30, 2, "PvP League Ticket"), a_row(50, 27, "Festival Token")):
            row = screen.row_of(event, Verdict(KIND_CURRENCY, says=""), values if event.entity_id == 30 else None)
            self.assertIsNone(row["worth"])
            self.assertEqual("a wallet currency", row["worth_text"])
            self.assertEqual(screen.BASIS_NOT_PRICED, row["basis"])

    def test_a_currency_spent_is_worth_its_gold_below_nought_as_coin_is(self) -> None:
        row = screen.row_of(a_row(2, -4998, "Karma"), Verdict(KIND_SPENT, says="spent 4,998 Karma"),
                            screen.currency_values(rates()))
        self.assertEqual(-rates().get(2).value_of(4998), row["worth"])
        self.assertEqual(-102146, row["worth"])

    def test_coin_and_items_are_as_they_were(self) -> None:
        values = screen.currency_values(rates())
        coin = screen.row_of(a_row(1, 125, "Coin"), Verdict(KIND_CURRENCY, says=""), values)
        self.assertEqual((125, "", screen.BASIS_BUY_ORDER), (coin["worth"], coin["worth_text"], coin["basis"]))
        item = a_row(19721, 1, "Glob of Ectoplasm", kind="item")
        self.assertEqual(screen.row_of(item, Verdict(KIND_DROP, says="")),
                         screen.row_of(item, Verdict(KIND_DROP, says=""), values))

    def test_the_worth_floor_counts_the_currency(self) -> None:
        row = screen.row_of(a_row(50, 27, "Festival Token"), Verdict(KIND_CURRENCY, says=""),
                            screen.currency_values(rates()))
        self.assertTrue(screen.matches(row, which=screen.ALL, search="", at_least=3000))
        self.assertFalse(screen.matches(row, which=screen.ALL, search="", at_least=4000))

    def test_the_alerts_do_not_change_a_currency_never_sounds(self) -> None:
        from compass.alerts import Alerts, Rule, evaluate

        event = a_row(50, 27, "Festival Token")
        screen.row_of(event, Verdict(KIND_CURRENCY, says=""), screen.currency_values(rates()))
        fired = evaluate([(event, Verdict(KIND_CURRENCY, says=""))], Alerts([Rule(1, True, 1)]))
        self.assertFalse(fired[0].sounded)
        self.assertIsNone(fired[0].worth, "the log keeps the row as the feed gave it")


class TheWindowAndThePageTests(unittest.TestCase):
    def test_every_drops_row_the_window_builds_is_valued(self) -> None:
        source = (ROOT / "compass" / "server.py").read_text(encoding="utf-8")
        # The day built whole is worth by the values pinned before its rows; every row
        # landing after it by the window's values as they stand (block 33, section 3b).
        self.assertIn("row_of=lambda e, v: screen.row_of(e, v, values)", source)
        self.assertIn("kept.row_of = self.drops_row_of", source)
        self.assertNotIn("row_of=screen.row_of", source)
        self.assertEqual(2, source.count("values=self.currency_values())") + source.count("values=values,"))

    def test_vendor_stands_before_the_coins(self) -> None:
        source = (WEB / "drops.js").read_text(encoding="utf-8")
        body = source[source.index("  function worthCell(d, r) {"):source.index("  function open() {")]
        mark = body.index('el("span", "muted", d.vendor_mark + " ")')
        coins = body.index("window.compassMoney.coins(r.worth")
        self.assertLess(mark, coins, "the word first, then the coins, which end at the column's edge")
        self.assertNotIn('" " + d.vendor_mark', body)


if __name__ == "__main__":
    unittest.main()
