"""A drop's worth takes the vendor's price where it is higher, and says so
(block 24, section 1; list item 126, his decisions of 25 September 14:2x).

One function prices a drop (``droprecord.drop_price``): the higher of what buyers
pay (the best buy order, for a thing that can be sold) and what the vendor pays
(for anything the vendor buys - no NoSell flag, a vendor value above 0 - tradable
or not), "but it would need to say that the price is from a vendor".  A tradable
thing with no buy order up and nothing the vendor pays says no buyer is waiting
and what sellers ask; a thing nobody buys stays "not priced".  The Drops tab, its
"worth at least" box, the alerts and "Where you got it" read that one number.

The things are his, from his day of 25 September (the design chat's numbers of
14:49): the Glob of Ectoplasm on its buy order, Shaman's Cabalist Legs of
Scavenging with no buy order and the vendor's 1s 85c, a junk Manuscript the
vendor pays 60s for, the +1 Agony Infusion (NoSell: its buy order stays), the
Bead of Liquid Karma nobody buys.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import droprecord
from compass.blackbox import KIND_DROP, Event
from compass.drops import Verdict, classify, classify_all, unpriced_if
from compass.graph.model import Item
from compass.screens import drops as screen
from tests.compass_support import temp_root
from tests.test_the_drops_tab_joins_new_and_old import a_line, reads

DAY = "2026-09-25"
ECTO, LEGS, BOOK, AGONY, BEAD = 19721, 2657, 75653, 49424, 86181


def his_graph() -> SimpleNamespace:
    """His things, their flags and vendor values as the reference holds them, and
    the buy and sell of the 14:46 sweep."""
    items = {
        ECTO: Item(id=ECTO, name="Glob of Ectoplasm", type="CraftingMaterial", rarity="Exotic", level=0,
                   vendor_value=256, flags=frozenset(), icon="https://render/ecto.png"),
        LEGS: Item(id=LEGS, name="Shaman's Cabalist Legs of Scavenging", type="Armor", rarity="Masterwork",
                   level=80, vendor_value=185, flags=frozenset({"SoulBindOnUse"}), icon="https://render/legs.png"),
        BOOK: Item(id=BOOK, name="Manuscript of 'This Book Is False'", type="Trophy", rarity="Junk", level=0,
                   vendor_value=6000, flags=frozenset({"NoSalvage", "SoulbindOnAcquire", "SoulBindOnUse"}),
                   icon="https://render/book.png"),
        AGONY: Item(id=AGONY, name="+1 Agony Infusion", type="UpgradeComponent", rarity="Fine", level=0,
                    vendor_value=330, flags=frozenset({"NoSalvage", "NoSell"}), icon="https://render/agony.png"),
        BEAD: Item(id=BEAD, name="Bead of Liquid Karma", type="Consumable", rarity="Rare", level=0,
                   vendor_value=0, flags=frozenset({"AccountBound", "NoSell"}), icon="https://render/bead.png"),
    }
    prices = {ECTO: SimpleNamespace(buy_price=1720, sell_price=1856),
              LEGS: SimpleNamespace(buy_price=None, sell_price=217),
              AGONY: SimpleNamespace(buy_price=24, sell_price=30)}
    reference = SimpleNamespace(items=items, currencies={1: "Coin"}, currency_icons={})
    return SimpleNamespace(reference=reference, market=SimpleNamespace(prices=prices),
                           tradable=lambda item: (not item.bound, "tradable" if not item.bound else "bound"))


def legs_with(vendor_value: int) -> Item:
    return Item(id=LEGS, name="Shaman's Cabalist Legs of Scavenging", type="Armor", rarity="Masterwork",
                level=80, vendor_value=vendor_value, flags=frozenset({"SoulBindOnUse"}), icon="")


def one(item: int, quantity: int = 1, graph: SimpleNamespace | None = None) -> Event:
    lines = [a_line(f"{DAY}T18:01:36.0150910Z", {item: quantity})]
    return droprecord.to_events(droprecord.fold(lines)[0], graph or his_graph())[0]


def row(event: Event) -> dict:
    return screen.row_of(event, classify(event))


class TheOnePriceTests(unittest.TestCase):
    """drop_price, case by case."""

    def test_the_higher_of_the_two(self) -> None:
        self.assertEqual(droprecord.DropPrice(1720, droprecord.PRICE_BASIS, vendor=256),
                         droprecord.drop_price(tradable=True, buy=1720, sell=1856, vendor=256))
        self.assertEqual(droprecord.DropPrice(6000, droprecord.VENDOR_BASIS, vendor=6000),
                         droprecord.drop_price(tradable=True, buy=5000, sell=7000, vendor=6000))

    def test_a_tie_is_the_buy_orders(self) -> None:
        self.assertEqual(droprecord.PRICE_BASIS,
                         droprecord.drop_price(tradable=True, buy=256, vendor=256).basis)

    def test_a_buy_order_counts_only_for_a_thing_that_can_be_sold(self) -> None:
        self.assertEqual(droprecord.DropPrice(6000, droprecord.VENDOR_BASIS, vendor=6000),
                         droprecord.drop_price(tradable=False, buy=90000, vendor=6000))
        self.assertEqual(droprecord.DropPrice(None), droprecord.drop_price(tradable=False, buy=90000, sell=99000))

    def test_no_buyer_carries_what_sellers_ask(self) -> None:
        self.assertEqual(droprecord.DropPrice(None, droprecord.NO_BUYER_BASIS, sell=217),
                         droprecord.drop_price(tradable=True, buy=None, sell=217, vendor=None))

    def test_nothing_prices_it(self) -> None:
        self.assertEqual(droprecord.DropPrice(None), droprecord.drop_price(tradable=True))
        self.assertEqual("", droprecord.drop_price(tradable=True).basis)

    def test_what_the_vendor_pays_needs_a_vendor_value_and_no_nosell(self) -> None:
        graph = his_graph()
        self.assertEqual(256, droprecord.vendor_pays(graph.reference.items[ECTO]))
        self.assertIsNone(droprecord.vendor_pays(graph.reference.items[AGONY]), "NoSell: 330 is never paid")
        self.assertIsNone(droprecord.vendor_pays(graph.reference.items[BEAD]), "no vendor value")
        self.assertIsNone(droprecord.vendor_pays(None))


class HisRowsTests(unittest.TestCase):
    """The picture's four rows of 25 September, and the +1 Agony Infusion."""

    def test_the_ectoplasm_stays_on_its_buy_order(self) -> None:
        ecto = one(ECTO, 6)
        self.assertEqual((1720, 6 * 1720, droprecord.PRICE_BASIS),
                         (ecto.unit_price_copper, ecto.worth, ecto.price_basis))
        said = row(ecto)
        self.assertEqual((10320, "", screen.BASIS_BUY_ORDER, None),
                         (said["worth"], said["worth_text"], said["basis"], said["sell"]))

    def test_the_cabalist_legs_read_the_vendors_1s_85c(self) -> None:
        legs = one(LEGS)
        self.assertEqual((True, 185, droprecord.VENDOR_BASIS), (legs.tradable, legs.worth, legs.price_basis))
        said = row(legs)
        self.assertEqual((185, "", screen.BASIS_VENDOR), (said["worth"], said["worth_text"], said["basis"]))

    def test_a_manuscript_reads_60s_vendor_each(self) -> None:
        book = one(BOOK, 2)
        self.assertEqual((False, 6000, 12000, droprecord.VENDOR_BASIS),
                         (book.tradable, book.unit_price_copper, book.worth, book.price_basis))
        self.assertEqual(screen.BASIS_VENDOR, row(book)["basis"])

    def test_the_agony_infusion_stays_on_its_buy_order(self) -> None:
        agony = one(AGONY)
        self.assertEqual((24, droprecord.PRICE_BASIS, None), (agony.worth, agony.price_basis, agony.vendor_copper))
        self.assertEqual(screen.BASIS_BUY_ORDER, row(agony)["basis"])

    def test_a_bead_of_liquid_karma_is_not_priced(self) -> None:
        bead = one(BEAD)
        self.assertIsNone(bead.worth)
        said = row(bead)
        self.assertEqual((None, screen.NOT_PRICED, screen.BASIS_NOT_PRICED, None),
                         (said["worth"], said["worth_text"], said["basis"], said["sell"]))

    def test_the_made_no_buyer_case_says_what_sellers_ask(self) -> None:
        """The picture's made case: the legs' buy side gone, its 2s 17c listing kept,
        its vendor value 0 in a scratch reference."""
        graph = his_graph()
        graph.reference.items[LEGS] = legs_with(0)
        said = row(one(LEGS, graph=graph))
        self.assertEqual((None, screen.BASIS_NO_BUYER, 217), (said["worth"], said["basis"], said["sell"]))
        self.assertEqual("no buyer waiting · sellers ask 2s 17c", said["worth_text"])


class EveryReaderReadsTheSameNumberTests(unittest.TestCase):
    """The "worth at least" box, the alerts, a thing that arrived bound and
    Compass's cannot-be-sold rule read the one price."""

    def test_worth_at_least_50s_keeps_a_manuscript_and_drops_an_agony_infusion(self) -> None:
        book, agony = row(one(BOOK)), row(one(AGONY))
        self.assertTrue(screen.matches(book, at_least=5000), "60s vendor")
        self.assertFalse(screen.matches(agony, at_least=5000), "24c")

    def test_a_no_buyer_row_is_never_worth_at_least_anything(self) -> None:
        graph = his_graph()
        graph.reference.items[LEGS] = legs_with(0)
        self.assertFalse(screen.matches(row(one(LEGS, graph=graph)), at_least=1))

    def test_a_thing_that_arrived_bound_keeps_only_what_the_vendor_pays(self) -> None:
        """A tradable thing whose buy order beat the vendor, given bound (the boost's
        Leather Bags of 18 September, block 17): the vendor's price, said."""
        graph = his_graph()
        graph.market.prices[LEGS] = SimpleNamespace(buy_price=5000, sell_price=9000)
        stamp = f"{DAY}T18:01:36.0150910Z"
        record = droprecord.to_events(droprecord.fold([a_line(stamp, {LEGS: 1})])[0], graph)
        self.assertEqual((5000, droprecord.PRICE_BASIS), (record[0].worth, record[0].price_basis))
        root = temp_root() / "archive"
        held = reads(root, bags=[(f"{DAY}T18:00:00+00:00", {}), (f"{DAY}T18:05:00+00:00", {})],
                     bound={f"{DAY}T18:05:00+00:00": {LEGS: 1}}, day=DAY)
        event, verdict = classify_all(record, holdings=held)[0]
        self.assertEqual((False, 185, droprecord.VENDOR_BASIS), (event.tradable, event.worth, event.price_basis))
        self.assertEqual(screen.BASIS_VENDOR, screen.row_of(event, verdict)["basis"])

    def test_cannot_sell_keeps_the_vendors_price_on_compasss_row_and_takes_black_boxs(self) -> None:
        book = one(BOOK)
        self.assertIs(book, unpriced_if(book, lambda item_id: True))
        theirs = Event(id=7, dedup_key="bb", occurred_at=f"{DAY}T18:01:36.0150910+00:00", entity_kind="item",
                       entity_id=BOOK, quantity=1, tradable=True, unit_price_copper=7000, price_basis="live")
        wiped = unpriced_if(theirs, lambda item_id: True)
        self.assertEqual((False, None, ""), (wiped.tradable, wiped.worth, wiped.price_basis))

    def test_the_alerts_read_the_vendors_price(self) -> None:
        from compass.alerts import Alerts, Rule, evaluate

        book = one(BOOK)
        confirmed = Verdict(kind=KIND_DROP, says="opened: Cracked Fractal Encryption", confirmed=True)
        fired = evaluate([(book, confirmed)], Alerts([Rule(1, True, 5000, sound="bell.wav")]),
                         have_sound=lambda rule: True)
        self.assertEqual((1, 6000), (fired[0].rule, fired[0].worth))


class NothingElsePricesADropTests(unittest.TestCase):
    """drop_price is called in droprecord.py alone (to_events and as_unsellable)."""

    def test_droprecord_is_the_one_caller(self) -> None:
        root = Path(__file__).resolve().parent.parent / "compass"
        callers = sorted(p.relative_to(root).as_posix() for p in root.rglob("*.py")
                         if "drop_price(" in p.read_text(encoding="utf-8"))
        self.assertEqual(["droprecord.py"], callers)


if __name__ == "__main__":
    unittest.main()
