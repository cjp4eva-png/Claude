"""A drop sounds the moment it lands; the delivery box is tested without waiting; a
forge result is never a purchase (block 20, section 1; list items 112 and 114).

His words of 24 September: "I absolutely cannot accept that ... when I'm playing and
I'm opening a lot of containers, I need to know if something valuable drops before I
salvage the items from my bags."  Block 19 made every thing without a source name
wait for the next read of his trades; nothing waits now.  A pickup only ever adds: a
message where anything left the bags is never one.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from types import SimpleNamespace

from compass.drops import KIND_DROP, KIND_FOLDED, KIND_PURCHASE, NOT_YET, TradingPost, classify_all

from tests.compass_support import temp_root
from tests.test_drops_what_it_is import an_event
from tests.test_the_drop_record import message  # noqa: F401 - the same feed's shape
from tests.test_the_drops_tab_joins_new_and_old import a_snapshot

DAY = "2026-09-24"
SCALE, CRYSTAL, MYSTIC_COIN, OBSIDIAN, ECTO = 24289, 20799, 19976, 19925, 19721
SHELL = 15394


def at(hh: int, mm: int, ss: int = 0) -> str:
    return f"{DAY}T{hh:02d}:{mm:02d}:{ss:02d}+00:00"


def when(stamp: str) -> _dt.datetime:
    return _dt.datetime.fromisoformat(stamp)


def a_row(n: int, item: int, quantity: int, stamp: str, name: str = "Valkyrie Krait Shell", *,
          kind: str = "item", frame: int | None = None):  # noqa: ANN201
    return an_event(id=0, dedup_key=f"drflive:ab:{frame if frame is not None else n}:"
                                    f"{'c' if kind == 'currency' else 'i'}:{item}:{n}",
                    occurred_at=stamp, entity_kind=kind, entity_id=item, quantity=quantity, name=name,
                    unit_price_copper=2440, tradable=True)


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root() / "archive"

    def ledger(self, read_at: str, rows: list[dict], day: str = DAY) -> None:
        a_snapshot(self.root / "market" / "transactions" / day, read_at, rows, "transactions")

    def post(self, asked: str, **prices: SimpleNamespace) -> TradingPost:
        return TradingPost.over(self.root, [DAY], asked_at=when(asked),
                                prices={int(k.lstrip("_")): v for k, v in prices.items()})


class AForgeResultIsNeverAPurchaseTests(Base):
    """17 September 22:34:24: four forge ingredients x10 left and +37 Armored Scale
    arrived, while a fill of exactly 37 Armored Scale lay six minutes back in the
    ledger - block 19 read it "bought 37 on the trading post"."""

    def setUp(self) -> None:
        super().setUp()
        self.ledger(at(2, 40), [{"kind": "history_buy", "id": 77, "item_id": SCALE, "price": 2232, "quantity": 37,
                                 "created": at(2, 20), "purchased": at(2, 28, 12)}])
        stamp = at(2, 34, 24)
        self.forge = [a_row(1, CRYSTAL, -10, stamp, "Mystic Crystal", frame=9),
                      a_row(2, MYSTIC_COIN, -10, stamp, "Mystic Coin", frame=9),
                      a_row(3, OBSIDIAN, -10, stamp, "Obsidian Shard", frame=9),
                      a_row(4, ECTO, -10, stamp, "Glob of Ectoplasm", frame=9),
                      a_row(5, SCALE, 37, stamp, "Armored Scale", frame=9)]

    def test_never_a_pickup_and_the_fill_stays_unmatched(self) -> None:
        post = self.post(at(2, 40))
        judged = dict((e.dedup_key, v) for e, v in classify_all(self.forge, trading_post=post))
        verdict = judged[self.forge[-1].dedup_key]
        self.assertNotEqual(KIND_PURCHASE, verdict.kind)
        self.assertNotIn("trading post", verdict.says)
        self.assertEqual(set(), post.taken, "the fill of 37 is folded into nothing")

    def test_the_same_fill_is_still_there_for_a_pickup_of_its_own(self) -> None:
        pickup = a_row(6, SCALE, 37, at(2, 35, 30), "Armored Scale", frame=10)
        judged = dict((e.dedup_key, v) for e, v in classify_all([*self.forge, pickup], trading_post=self.post(at(2, 40))))
        self.assertEqual(KIND_PURCHASE, judged[pickup.dedup_key].kind)


class NothingWaitsTests(Base):
    def test_a_thing_alone_with_nothing_on_record_is_judged_now(self) -> None:
        post = TradingPost(asked_at=when(at(18, 28, 6)))
        verdict = classify_all([a_row(1, SHELL, 7, at(18, 32, 55))], trading_post=post)[0][1]
        self.assertEqual(KIND_DROP, verdict.kind)
        self.assertNotEqual(NOT_YET, verdict.waiting, "no wait for the ledger")

    def test_a_later_read_of_the_ledger_settles_it_to_the_purchase(self) -> None:
        shell = a_row(1, SHELL, 7, at(18, 32, 55))
        first = classify_all([shell], trading_post=TradingPost(asked_at=when(at(18, 28, 6))))[0][1]
        self.assertEqual(KIND_DROP, first.kind)
        self.ledger(at(18, 34, 6), [{"kind": "history_buy", "id": 5, "item_id": SHELL, "price": 2755, "quantity": 7,
                                     "created": at(18, 32, 52), "purchased": at(18, 32, 52)}])
        later = classify_all([shell], trading_post=self.post(at(18, 34, 6)))[0][1]
        self.assertEqual((KIND_PURCHASE, "bought 7 on the trading post · 27s 55c each · 1g 92s 85c paid · from the "
                                         "delivery box"), (later.kind, later.says))


class TheCoinTellsItTests(Base):
    def rows(self, coin: int, seconds_before: int):  # noqa: ANN201
        spend = a_row(1, 1, -coin, (when(at(18, 32, 55)) - _dt.timedelta(seconds=seconds_before)).isoformat(),
                      "Coin", kind="currency", frame=1)
        return spend, a_row(2, SHELL, 7, at(18, 32, 55), frame=2)

    def judged(self, coin: int, seconds_before: int) -> tuple:
        spend, shell = self.rows(coin, seconds_before)
        post = TradingPost(asked_at=when(at(18, 28, 6)),
                           prices={SHELL: SimpleNamespace(sell_price=2755, buy_price=2440)})
        judged = dict((e.dedup_key, v) for e, v in classify_all([spend, shell], trading_post=post))
        return judged[spend.dedup_key], judged[shell.dedup_key]

    def test_his_valkyrie_krait_shells_of_14_32_55(self) -> None:
        coin, shell = self.judged(19285, 2)
        self.assertEqual((KIND_PURCHASE, "bought 7 on the trading post · 27s 55c each · 1g 92s 85c paid", 19285),
                         (shell.kind, shell.says, shell.worth))
        self.assertEqual(KIND_FOLDED, coin.kind)

    def test_within_a_tenth_of_any_price_it_knows(self) -> None:
        self.assertEqual(KIND_PURCHASE, self.judged(int(7 * 2440 * 0.95), 30)[1].kind, "about the best buy price")
        self.assertEqual(KIND_DROP, self.judged(int(7 * 2755 * 1.12), 30)[1].kind, "12 % over every price")

    def test_only_in_the_minute_before_it(self) -> None:
        self.assertEqual(KIND_DROP, self.judged(19285, 61)[1].kind)
        self.assertEqual(KIND_PURCHASE, self.judged(19285, 60)[1].kind)

    def test_one_coin_pays_for_one_thing(self) -> None:
        spend, shell = self.rows(19285, 5)
        again = a_row(3, SHELL, 7, at(18, 32, 58), frame=3)
        post = TradingPost(asked_at=when(at(18, 28, 6)), prices={SHELL: SimpleNamespace(sell_price=2755)})
        judged = dict((e.dedup_key, v) for e, v in classify_all([spend, shell, again], trading_post=post))
        self.assertEqual([KIND_PURCHASE, KIND_DROP], [judged[shell.dedup_key].kind, judged[again.dedup_key].kind])


class TheLedgerTellsItTests(Base):
    def test_his_open_buy_order_for_it(self) -> None:
        self.ledger(at(18, 28, 6), [{"kind": "area", "area": "current_buy", "observed": True},
                                    {"kind": "current_buy", "id": 9, "item_id": SHELL, "price": 2600, "quantity": 7,
                                     "created": at(10, 0)}])
        verdict = classify_all([a_row(1, SHELL, 7, at(18, 32, 55))], trading_post=self.post(at(18, 28, 6)))[0][1]
        self.assertEqual((KIND_PURCHASE, "bought 7 on the trading post · 26s 00c each · 1g 82s 00c paid"),
                         (verdict.kind, verdict.says))

    def test_it_lying_in_the_delivery_box(self) -> None:
        self.ledger(at(18, 28, 6), [{"kind": "delivery", "item_id": SHELL, "quantity": 7},
                                    {"kind": "delivery_coins", "coins": 0}])
        verdict = classify_all([a_row(1, SHELL, 7, at(18, 32, 55))],
                               trading_post=self.post(at(18, 28, 6), _15394=SimpleNamespace(sell_price=2755)))[0][1]
        self.assertEqual(KIND_PURCHASE, verdict.kind)

    def test_an_order_closed_before_it_says_nothing(self) -> None:
        self.ledger(at(10, 0), [{"kind": "area", "area": "current_buy", "observed": True},
                                {"kind": "current_buy", "id": 9, "item_id": SHELL, "price": 2600, "quantity": 7,
                                 "created": at(9, 0)}])
        self.ledger(at(18, 28, 6), [{"kind": "area", "area": "current_buy", "observed": True}])
        verdict = classify_all([a_row(1, SHELL, 7, at(18, 32, 55))], trading_post=self.post(at(18, 28, 6)))[0][1]
        self.assertEqual(KIND_DROP, verdict.kind, "the newest read before it holds no order")


class AFillIsMatchedOnceTests(Base):
    def test_two_pickups_one_fill(self) -> None:
        self.ledger(at(18, 34, 6), [{"kind": "history_buy", "id": 5, "item_id": SHELL, "price": 2755, "quantity": 7,
                                     "created": at(18, 32, 52), "purchased": at(18, 32, 52)}])
        first, second = a_row(1, SHELL, 7, at(18, 32, 55), frame=1), a_row(2, SHELL, 7, at(18, 33, 30), frame=2)
        judged = dict((e.dedup_key, v) for e, v in classify_all([second, first], trading_post=self.post(at(18, 34, 6))))
        self.assertEqual(KIND_PURCHASE, judged[first.dedup_key].kind, "the earlier takes it")
        self.assertEqual(KIND_DROP, judged[second.dedup_key].kind)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
