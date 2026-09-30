"""Block 31, section 6c: a wallet currency row says where it came from (THE list item 170).

The block-29 festival hour: a message that opened three Zephyrite Supply Boxes gave three
Festival Supplies and 27 Festival Tokens; the item rows read "opened: Zephyrite Supply Box"
and the Festival Token row "+27 · a wallet currency ·" and nothing after it (18:02:09 and
18:31:36 in the replay).  The feed names no source for a currency, and a currency row never
asked its message.  Now it says the box, in the item rows' own words; where nothing in its
message says, it says that, never a blank.
"""

from __future__ import annotations

import unittest

from compass.blackbox import Event
from compass.drops import CURRENCY_FROM_NOT_SAID, KIND_COIN, KIND_CURRENCY, classify

BOX, SUPPLIES, TOKEN = 88145, 43773, 50
AT = "2026-09-27T22:02:08.9640000+00:00"
TYPES = {BOX: "Container", SUPPLIES: "Consumable"}


def row(n: int, kind: str, entity: int, quantity: int, name: str, *, at: str = AT, source: str = "") -> Event:
    return Event(id=0, dedup_key=f"drflive:c:{n // 100}:{kind[0]}:{entity}", occurred_at=at,
                 character="Supply Side Jesuz", entity_kind=kind, entity_id=entity, quantity=quantity, name=name,
                 source_name=source)


def says(event: Event, message: list[Event]) -> str:
    return classify(event, siblings=message, item_types=TYPES).says


class FromTheBoxTests(unittest.TestCase):
    def test_the_festival_tokens_say_the_box_the_item_rows_say(self) -> None:
        # 1832.464 s into the hour: {'50': 27} with {'43773': 3, '88145': -3}.
        tokens = row(100, "currency", TOKEN, 27, "Festival Token")
        supplies = row(101, "item", SUPPLIES, 3, "Festival Supplies")
        boxes = row(102, "item", BOX, -3, "Zephyrite Supply Box")
        message = [tokens, supplies, boxes]
        self.assertEqual("opened: Zephyrite Supply Box", says(supplies, message))
        self.assertEqual(says(supplies, message), says(tokens, message))
        self.assertEqual(KIND_CURRENCY, classify(tokens, siblings=message, item_types=TYPES).kind)

    def test_a_box_that_gave_only_a_currency_is_still_named(self) -> None:
        tokens = row(200, "currency", TOKEN, 4, "Festival Token")
        boxes = row(201, "item", BOX, -1, "Zephyrite Supply Box")
        self.assertEqual("opened: Zephyrite Supply Box", says(tokens, [tokens, boxes]))

    def test_nothing_in_its_message_says_so_never_a_blank(self) -> None:
        karma = row(300, "currency", 2, 260, "Karma")
        self.assertEqual(CURRENCY_FROM_NOT_SAID, says(karma, [karma]))
        self.assertTrue(CURRENCY_FROM_NOT_SAID)

    def test_black_boxs_rows_that_name_a_source_read_as_before(self) -> None:
        tokens = row(400, "currency", TOKEN, 5, "Festival Token", source="Zephyrite Supply Box")
        self.assertEqual("out of Zephyrite Supply Box", says(tokens, [tokens]))

    def test_coin_out_of_a_box_names_it_and_other_coin_says_the_feed_does_not_say(self) -> None:
        coin = row(500, "currency", 1, 125, "Coin")
        boxes = row(501, "item", BOX, -1, "Zephyrite Supply Box")
        verdict = classify(coin, siblings=[coin, boxes], item_types=TYPES)
        self.assertEqual((KIND_COIN, "opened: Zephyrite Supply Box"), (verdict.kind, verdict.says))
        # A plain coin pickup: never a blank "from" cell, as a Karma row says it (block 35, section 6).
        alone = row(600, "currency", 1, 125, "Coin")
        self.assertEqual(CURRENCY_FROM_NOT_SAID, says(alone, [alone]))


if __name__ == "__main__":
    unittest.main()
