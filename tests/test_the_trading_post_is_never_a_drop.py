"""Bought and sold on the trading post are never drops (block 19, section 5; list
item 108, his "keep it", 24 September 14:4x).

At 14:32 on 24 September twelve buy orders of his filled one after another (the
coin went in twelve coin-only messages) and at 14:32:55 he took the twelve
stacks of seven out of the delivery box in one message.  The Drops tab read the
twelve +7 rows "dropped", the account's read confirmed them, and alert 1 sounded
for an Apothecary's Krait Ripper.  The ledger's fills explain every one.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.alerts import Alerts, Rule, evaluate
from compass.drops import KIND_DROP, KIND_FOLDED, KIND_PURCHASE, KIND_SALE, TradingPost, classify_all
from compass.screens import drops as screen
from compass.transactions import Transaction

from tests.compass_support import temp_root
from tests.test_drops_what_it_is import an_event
from tests.test_the_drops_tab_joins_new_and_old import a_snapshot

DAY = "2026-09-24"
RIPPER, KRAIT, DYE = 46281, 13974, 20370


def at(hh: int, mm: int, ss: int = 0) -> str:
    return f"{DAY}T{hh:02d}:{mm:02d}:{ss:02d}+00:00"


def when(stamp: str) -> _dt.datetime:
    return _dt.datetime.fromisoformat(stamp)


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root() / "archive"

    def ledger(self, read_at: str, rows: list[dict]) -> None:
        a_snapshot(self.root / "market" / "transactions" / DAY, read_at, rows, "transactions")

    def post(self, asked: str | None = None) -> TradingPost:
        return TradingPost.over(self.root, [DAY], asked_at=when(asked) if asked else None)

    def row(self, n: int, item: int, quantity: int, stamp: str, *, name: str = "Apothecary's Krait Ripper",
            kind: str = "item"):  # noqa: ANN201
        return an_event(id=0, dedup_key=f"drflive:ab:{n}:{'c' if kind == 'currency' else 'i'}:{item}",
                        occurred_at=stamp, entity_kind=kind, entity_id=item, quantity=quantity, name=name,
                        unit_price_copper=3255, tradable=True)


class APickupTests(Base):
    def setUp(self) -> None:
        super().setUp()
        self.ledger(at(18, 34, 6), [
            {"kind": "history_buy", "id": 8315451818, "item_id": RIPPER, "price": 3255, "quantity": 7,
             "created": at(17, 23, 3), "purchased": at(18, 32, 9)},
            {"kind": "history_buy", "id": 8315452022, "item_id": KRAIT, "price": 2991, "quantity": 5,
             "created": at(5, 57, 15), "purchased": at(18, 32, 30)},
            {"kind": "history_buy", "id": 8315452021, "item_id": KRAIT, "price": 3085, "quantity": 2,
             "created": at(5, 57, 9), "purchased": at(18, 32, 30)}])
        self.coin = self.row(1, 1, -22785, at(18, 32, 9), name="Coin", kind="currency")
        self.coin2 = self.row(2, 1, -21125, at(18, 32, 30), name="Coin", kind="currency")
        self.ripper = self.row(3, RIPPER, 7, at(18, 32, 55))
        self.krait = self.row(3, KRAIT, 7, at(18, 32, 55), name="Krait Shell")

    def judged(self, asked: str = at(18, 34, 6)) -> dict:
        rows = [self.coin, self.coin2, self.ripper, self.krait]
        return {e.dedup_key: v for e, v in classify_all(rows, trading_post=self.post(asked))}

    def test_the_pickup_is_one_row_of_what_was_paid(self) -> None:
        verdict = self.judged()[self.ripper.dedup_key]
        self.assertEqual(KIND_PURCHASE, verdict.kind)
        self.assertEqual("bought 7 on the trading post · 32s 55c each · 2g 27s 85c paid · from the delivery box",
                         verdict.says)
        self.assertEqual((22785, ("8315451818",)), (verdict.worth, verdict.folds))
        self.assertFalse(verdict.is_drop)
        row = screen.row_of(self.ripper, verdict)
        self.assertEqual((22785, ""), (row["worth"], row["worth_text"]))

    def test_two_fills_at_two_prices(self) -> None:
        self.assertEqual("bought 7 on the trading post · 29s 91c to 30s 85c each · 2g 11s 25c paid · from the "
                         "delivery box", self.judged()[self.krait.dedup_key].says)

    def test_the_coin_a_fill_cost_folds_into_the_row(self) -> None:
        judged = self.judged()
        self.assertEqual(KIND_FOLDED, judged[self.coin.dedup_key].kind)
        self.assertEqual(("8315452021", "8315452022"), tuple(sorted(judged[self.coin2.dedup_key].folds)))

    def test_on_the_tab_one_row_the_coin_and_the_ledgers_row_folded_away(self) -> None:
        rows = [self.coin, self.coin2, self.ripper, self.krait]
        verdicts = classify_all(rows, trading_post=self.post(at(18, 34, 6)))
        trade = Transaction(kind="history_buy", item_id=RIPPER, quantity=7, unit_price=3255,
                            at=when(at(18, 32, 9)), source="api", key="8315451818")
        other = Transaction(kind="history_buy", item_id=DYE, quantity=1, unit_price=100,
                            at=when(at(18, 40, 0)), source="api", key="999")
        built = screen.build([(DAY, verdicts)], since=DAY, until=DAY, trades=[screen.trade_row(trade),
                                                                             screen.trade_row(other)],
                             recorded_by_day={DAY: 4}, now=when(at(20, 0)))
        shown = [r["from"] for d in built["days"] for r in d["rows"]]
        self.assertEqual(3, len(shown), shown)
        self.assertTrue(any(s.startswith("bought 1 · ") for s in shown), "a fill no pickup stands for stays")
        self.assertEqual(0, built["days"][0]["drops"])
        self.assertEqual(3, built["days"][0]["recorded"])

    def test_it_never_sounds(self) -> None:
        verdicts = classify_all([self.coin, self.coin2, self.ripper, self.krait],
                                trading_post=self.post(at(18, 34, 6)))
        fired = evaluate(verdicts, Alerts([Rule(1, on=True, threshold=0, sound="x.wav")]),
                         have_sound=lambda rule: True)
        self.assertTrue(all(one.rule is None for one in fired))

    def test_before_the_fills_are_on_record_the_coin_tells_it_at_once(self) -> None:
        # Block 20, section 1b (it waited in block 19): at the moment it was heard the
        # last read of the trades was before it and holds no fill - the coin paid 46
        # seconds before it, 22,785 = 7 x 3,255 (the best sell price), tells it.
        post = TradingPost(asked_at=when(at(18, 28, 6)),
                           prices={RIPPER: SimpleNamespace(sell_price=3255, buy_price=2962)})
        judged = {e.dedup_key: v for e, v in classify_all([self.coin, self.coin2, self.ripper], trading_post=post)}
        verdict = judged[self.ripper.dedup_key]
        self.assertEqual((KIND_PURCHASE, "bought 7 on the trading post · 32s 55c each · 2g 27s 85c paid", 22785),
                         (verdict.kind, verdict.says, verdict.worth))
        self.assertFalse(verdict.sounds)
        self.assertEqual(KIND_FOLDED, judged[self.coin.dedup_key].kind, "the coin it paid folds into it")
        self.assertNotEqual(KIND_FOLDED, judged[self.coin2.dedup_key].kind, "the other coin is not its price")


class ASaleTests(Base):
    def test_a_listing_and_a_sale(self) -> None:
        self.ledger(at(18, 46, 7), [
            {"kind": "history_sell", "id": 8315458675, "item_id": 43823, "price": 157, "quantity": 1,
             "created": at(18, 40, 0), "purchased": at(18, 43, 6)}])
        listed = self.row(1, 43823, -1, at(18, 40, 20), name="Glass Fish")
        takings = self.row(2, 1, 141, at(18, 53, 2), name="Coin", kind="currency")
        judged = {e.dedup_key: v for e, v in classify_all([listed, takings], trading_post=self.post(at(19, 0)))}
        self.assertEqual("listed on the trading post", judged[listed.dedup_key].says)
        self.assertEqual((KIND_SALE, "sold 1 on the trading post · 1s 57c each · 1s 41c after fees", 141),
                         (judged[takings.dedup_key].kind, judged[takings.dedup_key].says,
                          judged[takings.dedup_key].worth))


class ARealDropOfAThingHeAlsoBuysTests(Base):
    def test_the_quantities_differ_it_is_not_folded(self) -> None:
        self.ledger(at(18, 34, 6), [
            {"kind": "history_buy", "id": 1, "item_id": RIPPER, "price": 3255, "quantity": 7,
             "created": at(17, 0), "purchased": at(18, 20, 0)}])
        drop = self.row(1, RIPPER, 1, at(18, 32, 55))
        verdict = classify_all([drop], trading_post=self.post(at(18, 34, 6)))[0][1]
        self.assertEqual(KIND_DROP, verdict.kind)
        self.assertEqual((), verdict.folds)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
