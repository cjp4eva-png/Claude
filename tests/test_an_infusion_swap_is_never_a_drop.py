"""An infusion swapped in a gear slot is never a drop (block 21, section 1; list item
119).

17 September 21:57:52 his time, Monitored: -1 Polysaturating Reverberating Infusion
(Red) and +1 (Purple), the feed naming the Red as the Purple's source.  His words: "I
didn't change the color of the infusion, they were different infusions of different
color, separate items."  An infusion put into a slot that held one pops the one that
was there back into the bags.  Block 20 read the Purple "out of" the Red, a drop worth
158 gold that could sound alert 1.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from types import SimpleNamespace

from compass.alerts import Alerts, Rule, evaluate
from compass.drops import (BOUGHT_ON_TP, KIND_DROP, KIND_PURCHASE, KIND_SWAPPED, KIND_TAKEN_OUT, KIND_USED,
                           SWAPPED_VERDICT, Holdings, Makers, TradingPost, classify_all)
from compass.graph.model import Item
from compass.screens import drops as screen

from tests.compass_support import temp_root
from tests.test_drops_what_it_is import an_event
from tests.test_the_drops_tab_joins_new_and_old import a_snapshot

DAY = "2026-09-18"
RED, PURPLE, GRAY, BLACK, RUNE, BOX, THING = 89071, 89005, 89007, 81877, 24714, 20316, 19721
NAMES = {RED: "Polysaturating Reverberating Infusion (Red)", PURPLE: "Polysaturating Reverberating Infusion (Purple)",
         GRAY: "Polysaturating Reverberating Infusion (Gray)", BLACK: "Polyluminescent Undulating Infusion (Black)",
         RUNE: "Superior Rune of Strength", BOX: "Black Lion Chest", THING: "Glob of Ectoplasm"}
TYPES = {RED: "UpgradeComponent", PURPLE: "UpgradeComponent", GRAY: "UpgradeComponent", BLACK: "UpgradeComponent",
         RUNE: "UpgradeComponent", BOX: "Container", THING: "CraftingMaterial"}
MAKERS = Makers(slotted={RED, PURPLE, GRAY, BLACK})
PRICES = {RED: 354995, PURPLE: 1580000, GRAY: 494795, BLACK: 868000}


def at(hh: int, mm: int, ss: int = 0) -> str:
    return f"{DAY}T{hh:02d}:{mm:02d}:{ss:02d}+00:00"


def a_row(frame: int, item: int, quantity: int, stamp: str, *, source: int | None = None, kind: str = "item",
          who: str = "Monitored"):  # noqa: ANN201
    return an_event(id=0, dedup_key=f"drflive:eb2d:{frame}:{'c' if kind == 'currency' else 'i'}:{item}",
                    occurred_at=stamp, character=who, entity_kind=kind, entity_id=item, quantity=quantity,
                    name="Coin" if kind == "currency" else NAMES[item], source_entity_id=source,
                    source_name=NAMES.get(source, "") if source else "",
                    unit_price_copper=PRICES.get(item) if kind == "item" else None, tradable=kind == "item")


def the_swap(frame: int, went_in: int, came_out: int, stamp: str) -> list:
    """One message: the one that went in left the bags, the one it replaced arrived."""
    return [a_row(frame, came_out, 1, stamp, source=went_in), a_row(frame, went_in, -1, stamp)]


def judged(rows: list, holdings: Holdings | None = None, makers: Makers | None = MAKERS, **kw) -> dict:
    return {(e.entity_id, e.quantity, e.occurred_at): v
            for e, v in classify_all(rows, holdings=holdings, item_types=TYPES, recipes=makers, **kw)}


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root() / "archive"

    def reads(self, stamp: str, socketed: dict[int, str] | list[tuple[int, str, str, str]],
              bank: dict[int, int] | None = None) -> None:
        """A holdings read and a gear read of the same moment; ``socketed`` as {item: slot}
        in Monitored's own pieces, or as (item, slot, location, character) rows."""
        a_snapshot(self.root / "market" / "holdings" / DAY, stamp,
                   [{"item_id": i, "count": c, "location": "bank"} for i, c in (bank or {}).items()], "holdings")
        rows = (socketed if isinstance(socketed, list)
                else [(i, slot, "Equipped", "Monitored") for i, slot in socketed.items()])
        a_snapshot(self.root / "market" / "account" / DAY, stamp,
                   [{"kind": "socketed", "item_id": i, "count": 1, "character": who, "slot": slot, "location": where,
                     "what": "infusion", "in_item": 107022} for i, slot, where, who in rows]
                   + [{"kind": "equipped", "item_id": 107022, "count": 1, "character": "Monitored", "slot": "Ring2",
                       "location": "EquippedFromLegendaryArmory"}], "account")

    def holdings(self) -> Holdings:
        return Holdings.over(self.root, [DAY])


class TheSwapTests(Base):
    def test_his_red_for_purple_with_no_gear_read_says_your_gear(self) -> None:
        said = judged(the_swap(6248, RED, PURPLE, at(1, 57, 52)))
        came_out, went_in = said[(PURPLE, 1, at(1, 57, 52))], said[(RED, -1, at(1, 57, 52))]
        self.assertEqual((KIND_SWAPPED, "taken out of your gear when Polysaturating Reverberating Infusion (Red) "
                                        "went in", SWAPPED_VERDICT), (came_out.kind, came_out.says, came_out.waiting))
        self.assertFalse(came_out.is_drop, "never a drop")
        self.assertFalse(came_out.sounds, "never sounds")
        self.assertEqual((KIND_USED, "put into your gear in place of Polysaturating Reverberating Infusion (Purple)"),
                         (went_in.kind, went_in.says))

    def test_the_alert_log_says_taken_out_of_your_gear_and_nothing_sounds(self) -> None:
        rows = the_swap(6248, RED, PURPLE, at(1, 57, 52))
        fired = evaluate(classify_all(rows, item_types=TYPES, recipes=MAKERS),
                         Alerts([Rule(1, on=True, threshold=10000, sound="levelup.wav")]), have_sound=lambda rule: True)
        self.assertEqual([None, None], [one.rule for one in fired])
        self.assertEqual({"not a drop: taken out of your gear",
                          "not a drop: put into your gear in place of Polysaturating Reverberating Infusion (Purple)"},
                         {one.silent_because for one in fired})

    def test_the_row_has_no_worth_and_says_it_is_not_a_drop(self) -> None:
        rows = the_swap(6248, RED, PURPLE, at(1, 57, 52))
        event, verdict = next((e, v) for e, v in classify_all(rows, item_types=TYPES, recipes=MAKERS) if e.quantity > 0)
        row = screen.row_of(event, verdict)
        self.assertEqual((None, "not a drop", SWAPPED_VERDICT), (row["worth"], row["worth_text"], row["not_a_drop"]))

    def test_the_slot_is_named_when_the_gear_reads_show_it(self) -> None:
        self.reads(at(1, 53, 46), {PURPLE: "Ring2"})
        self.reads(at(2, 3, 39), {RED: "Ring2"})
        said = judged(the_swap(6248, RED, PURPLE, at(1, 57, 52)), self.holdings())
        self.assertEqual("taken out of your ring when Polysaturating Reverberating Infusion (Red) went in",
                         said[(PURPLE, 1, at(1, 57, 52))].says)
        self.assertEqual("taken out of your ring", said[(PURPLE, 1, at(1, 57, 52))].reason)
        self.assertEqual("put into your ring in place of Polysaturating Reverberating Infusion (Purple)",
                         said[(RED, -1, at(1, 57, 52))].says)

    def test_a_slot_the_reads_do_not_show_stays_your_gear(self) -> None:
        # The first read after it was taken before the swap reached the API: both still in the bank.
        self.reads(at(1, 53, 46), {}, bank={PURPLE: 1, RED: 1})
        self.reads(at(2, 3, 39), {}, bank={PURPLE: 1, RED: 1})
        said = judged(the_swap(6248, RED, PURPLE, at(1, 57, 52)), self.holdings())
        self.assertEqual("taken out of your gear when Polysaturating Reverberating Infusion (Red) went in",
                         said[(PURPLE, 1, at(1, 57, 52))].says)
        self.assertEqual("put into your gear in place of Polysaturating Reverberating Infusion (Purple)",
                         said[(RED, -1, at(1, 57, 52))].says)

    def test_two_kinds_of_piece_holding_it_name_none(self) -> None:
        # A read showing the Red in a ring and in a back item names neither: never the first it met.
        self.reads(at(1, 53, 46), [(PURPLE, "Ring2", "EquippedFromLegendaryArmory", "Monitored"),
                                   (RED, "Backpack", "EquippedFromLegendaryArmory", "Babyrasta")])
        self.reads(at(2, 3, 39), [(RED, "Ring2", "EquippedFromLegendaryArmory", "Monitored"),
                                  (RED, "Backpack", "EquippedFromLegendaryArmory", "Babyrasta")])
        said = judged(the_swap(6248, RED, PURPLE, at(1, 57, 52)), self.holdings())
        self.assertEqual("put into your gear in place of Polysaturating Reverberating Infusion (Purple)",
                         said[(RED, -1, at(1, 57, 52))].says)
        self.assertEqual("taken out of your ring when Polysaturating Reverberating Infusion (Red) went in",
                         said[(PURPLE, 1, at(1, 57, 52))].says, "the Purple sat in rings only")


class WhatIsNotASwapTests(Base):
    def test_a_container_with_a_named_source_is_still_opened(self) -> None:
        rows = [a_row(9, BOX, -1, at(1, 0)), a_row(9, PURPLE, 1, at(1, 0), source=BOX)]
        said = judged(rows)
        self.assertEqual((KIND_DROP, "opened: Black Lion Chest"),
                         (said[(PURPLE, 1, at(1, 0))].kind, said[(PURPLE, 1, at(1, 0))].says))

    def test_a_rune_is_no_infusion(self) -> None:
        # Superior runes are upgrade components too, with no infusion flag.
        rows = [a_row(9, RUNE, -1, at(1, 0)), a_row(9, PURPLE, 1, at(1, 0), source=RUNE)]
        self.assertEqual(KIND_DROP, judged(rows)[(PURPLE, 1, at(1, 0))].kind)

    def test_two_arrivals_are_no_swap(self) -> None:
        rows = [a_row(9, RED, -1, at(1, 0)), a_row(9, PURPLE, 1, at(1, 0), source=RED),
                a_row(9, BLACK, 1, at(1, 0), source=RED)]
        self.assertEqual(KIND_DROP, judged(rows)[(PURPLE, 1, at(1, 0))].kind)

    def test_without_the_reference_nothing_is_called_a_swap(self) -> None:
        said = judged(the_swap(6248, RED, PURPLE, at(1, 57, 52)), makers=None)
        self.assertEqual(KIND_DROP, said[(PURPLE, 1, at(1, 57, 52))].kind)

    def test_his_coin_then_the_red_is_still_a_purchase(self) -> None:
        # 01:57:45 coin -354,995, then 01:57:47 +1 Red alone: the fill of 01:57:44 in the ledger.
        a_snapshot(self.root / "market" / "transactions" / DAY, at(2, 1, 51),
                   [{"kind": "history_buy", "id": 8305, "item_id": RED, "price": 354995, "quantity": 1,
                     "created": at(1, 57, 44), "purchased": at(1, 57, 44)}], "transactions")
        coin, red = a_row(6246, 1, -354995, at(1, 57, 45), kind="currency"), a_row(6247, RED, 1, at(1, 57, 47))
        post = TradingPost.over(self.root, [DAY], asked_at=_dt.datetime.fromisoformat(at(2, 1, 51)))
        said = judged([coin, red, *the_swap(6248, RED, PURPLE, at(1, 57, 52))], trading_post=post)
        bought = said[(RED, 1, at(1, 57, 47))]
        self.assertEqual((KIND_PURCHASE, BOUGHT_ON_TP.format(quantity=1, each="35g 49s 95c", paid="35g 49s 95c")),
                         (bought.kind, bought.says))
        self.assertEqual(KIND_SWAPPED, said[(PURPLE, 1, at(1, 57, 52))].kind)

    def test_his_coin_then_the_red_with_no_fill_yet_is_a_purchase_at_once(self) -> None:
        coin, red = a_row(6246, 1, -354995, at(1, 57, 45), kind="currency"), a_row(6247, RED, 1, at(1, 57, 47))
        post = TradingPost(asked_at=_dt.datetime.fromisoformat(at(1, 50)),
                           prices={RED: SimpleNamespace(sell_price=354995, buy_price=300000)})
        said = judged([coin, red], trading_post=post)
        self.assertEqual(KIND_PURCHASE, said[(RED, 1, at(1, 57, 47))].kind)
        self.assertIn("1 on the trading post · 35g 49s 95c each · 35g 49s 95c paid", said[(RED, 1, at(1, 57, 47))].says)


class AnInfusionInAnArmoryPieceTests(Base):
    """18 September 19:26:15 his time: a Gray infusion arrived alone in Roba Vieja's bags.
    His reads: in Roba Vieja's legendary ring and Monitored's at 23:25:02Z, in Monitored's
    alone and the bank at 23:35:02Z - taken out of the ring.  Until this block nothing in an
    armory piece was counted, and it read "dropped"."""

    def test_the_gray_taken_out_of_the_ring(self) -> None:
        armory = "EquippedFromLegendaryArmory"
        self.reads(at(23, 25, 2), [(GRAY, "Ring1", armory, "Roba Vieja"), (GRAY, "Ring2", armory, "Monitored")])
        self.reads(at(23, 35, 2), [(GRAY, "Ring2", armory, "Monitored")], bank={GRAY: 1})
        gray = a_row(11094, GRAY, 1, at(23, 26, 15), who="Roba Vieja")
        verdict = judged([gray], self.holdings())[(GRAY, 1, at(23, 26, 15))]
        self.assertEqual((KIND_TAKEN_OUT, "taken out of your ring"), (verdict.kind, verdict.says))
        self.assertFalse(verdict.is_drop)

    def test_the_armory_piece_and_a_rune_in_it_stay_the_armory_s(self) -> None:
        a_snapshot(self.root / "market" / "account" / DAY, at(1, 0), [
            {"kind": "equipped", "item_id": 107022, "count": 1, "character": "Monitored", "slot": "Ring2",
             "location": "EquippedFromLegendaryArmory"},
            {"kind": "socketed", "item_id": RUNE, "count": 1, "character": "Monitored", "slot": "Leggings",
             "location": "EquippedFromLegendaryArmory", "what": "upgrade", "in_item": 80000},
            {"kind": "socketed", "item_id": GRAY, "count": 1, "character": "Monitored", "slot": "Ring2",
             "location": "EquippedFromLegendaryArmory", "what": "infusion", "in_item": 107022}], "account")
        a_snapshot(self.root / "market" / "holdings" / DAY, at(1, 0), [], "holdings")
        held = self.holdings()
        moment = _dt.datetime.fromisoformat(at(1, 5))
        self.assertEqual((0, 0, 1), (held.before(107022, moment), held.before(RUNE, moment), held.before(GRAY, moment)))


class TheReferenceSaysWhatSitsInASocketTests(unittest.TestCase):
    def test_the_flags_are_read_and_the_makers_hold_the_infusions_and_enrichments(self) -> None:
        payloads = [{"id": PURPLE, "name": "Purple", "type": "UpgradeComponent",
                     "details": {"type": "Default", "infusion_upgrade_flags": ["Infusion"]}},
                    {"id": 39332, "name": "Karmic Enrichment", "type": "UpgradeComponent",
                     "details": {"type": "Default", "infusion_upgrade_flags": ["Enrichment"]}},
                    {"id": RUNE, "name": "Rune", "type": "UpgradeComponent",
                     "details": {"type": "Rune", "infusion_upgrade_flags": []}},
                    {"id": THING, "name": "Ecto", "type": "CraftingMaterial"}]
        items = {p["id"]: Item.from_payload(p) for p in payloads}
        self.assertEqual(frozenset({"Infusion"}), items[PURPLE].infusion_flags)
        graph = SimpleNamespace(reference=SimpleNamespace(items=items, recipes_by_output={}))
        self.assertEqual(frozenset({PURPLE, 39332}), Makers.from_graph(graph).slotted)


if __name__ == "__main__":
    unittest.main()
