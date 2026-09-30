"""The Drops tab: "used:" for what he consumes, and the coin rows' "from" (block 35, section 6; the check of
5583e8a, Findings 8 and 14; his 22 and 25).

Block 34 made a box's coin and currency rows say "opened: <box>" - and the same word then named things he uses,
not opens: Karmic Retribution, the Liquid Karma, a Tome of Knowledge, a Transmutation Charge (all Consumables in
the API's item record).  The word is now the thing's own type's: a Container is opened, gear salvaged, anything
else of a known type used.  And a plain coin pickup said nothing in its "from" cell, where a Karma row says "the
feed does not say where it came from" - the same sentence now, through the one lookup.
"""

from __future__ import annotations

import unittest

from compass.blackbox import Event
from compass.drops import CURRENCY_FROM_NOT_SAID, KIND_COIN, KIND_CURRENCY, KIND_DROP, classify
from compass.everywhere import NOT_SAID_WHERE_FROM, SENTENCES

AT = "2026-09-28T02:11:31.0000000+00:00"
KR, SIP, TOME, CHARGE, BOX, AXE, GLOB = 79514, 36450, 43741, 64736, 88145, 30684, 19721
TYPES = {KR: "Consumable", SIP: "Consumable", TOME: "Consumable", CHARGE: "Consumable", BOX: "Container",
         AXE: "Weapon", GLOB: "CraftingMaterial"}


def row(n: int, kind: str, entity: int, quantity: int, name: str, *, source: str = "", source_id: int | None = None
        ) -> Event:
    return Event(id=0, dedup_key=f"drflive:c:{n // 100}:{kind[0]}:{entity}", occurred_at=AT,
                 character="Sal De Frutas", entity_kind=kind, entity_id=entity, quantity=quantity, name=name,
                 source_name=source, source_entity_id=source_id)


def verdict(event: Event, message: list[Event] | None = None):  # noqa: ANN201
    return classify(event, siblings=message or [event], item_types=TYPES)


class TheWordIsTheThingsOwnType(unittest.TestCase):
    def test_what_he_consumes_reads_used(self) -> None:
        for source, source_id in (("Karmic Retribution", KR), ("Sip of Liquid Karma", SIP),
                                  ("Tome of Knowledge", TOME), ("Transmutation Charge", CHARGE)):
            karma = row(100, "currency", 2, 250, "Karma", source=source, source_id=source_id)
            said = verdict(karma)
            self.assertEqual((KIND_CURRENCY, f"used: {source}"), (said.kind, said.says), source)

    def test_a_box_is_still_opened_and_gear_still_salvaged(self) -> None:
        glob = row(200, "item", GLOB, 1, "Glob of Ectoplasm", source="Zephyrite Supply Box", source_id=BOX)
        self.assertEqual("opened: Zephyrite Supply Box", verdict(glob).says)
        ecto = row(300, "item", GLOB, 2, "Glob of Ectoplasm", source="Axe of the Unseen", source_id=AXE)
        self.assertEqual("salvaged: Axe of the Unseen", verdict(ecto).says)
        coin = row(400, "currency", 1, 125, "Coin", source="Zephyrite Supply Box", source_id=BOX)
        self.assertEqual((KIND_COIN, "opened: Zephyrite Supply Box"), (verdict(coin).kind, verdict(coin).says))

    def test_a_thing_of_no_known_type_says_only_what_it_came_out_of(self) -> None:
        karma = row(500, "currency", 2, 10, "Karma", source="Something New", source_id=999999)
        self.assertEqual("out of Something New", verdict(karma).says)

    def test_an_item_out_of_a_consumable_reads_used_too(self) -> None:
        glob = row(600, "item", GLOB, 1, "Glob of Ectoplasm", source="Sip of Liquid Karma", source_id=SIP)
        self.assertEqual((KIND_DROP, "used: Sip of Liquid Karma"), (verdict(glob).kind, verdict(glob).says))


class TheCoinRowsFrom(unittest.TestCase):
    def test_a_plain_coin_pickup_says_the_feed_does_not_say(self) -> None:
        coin = row(700, "currency", 1, 5, "Coin")
        said = verdict(coin)
        self.assertEqual((KIND_COIN, NOT_SAID_WHERE_FROM), (said.kind, said.says))

    def test_the_same_sentence_as_the_karma_rows_through_the_one_lookup(self) -> None:
        karma = row(800, "currency", 2, 260, "Karma")
        self.assertEqual(verdict(karma).says, verdict(row(900, "currency", 1, 5, "Coin")).says)
        self.assertEqual("the feed does not say where it came from", NOT_SAID_WHERE_FROM)
        self.assertIs(NOT_SAID_WHERE_FROM, CURRENCY_FROM_NOT_SAID)
        self.assertIn(NOT_SAID_WHERE_FROM, SENTENCES)

    def test_coin_that_left_is_not_given_the_sentence(self) -> None:
        paid = row(1000, "currency", 1, -300, "Coin")
        self.assertNotEqual(NOT_SAID_WHERE_FROM, verdict(paid).says)


if __name__ == "__main__":
    unittest.main()
