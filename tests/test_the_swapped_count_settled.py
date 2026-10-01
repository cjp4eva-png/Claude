"""The swapped count settled row by row (block 19, section 4; list item 66, his
"Agreed we need to find out which is right").

Block 18's script counted 84 "swapped" rows; the check, reading the Drops tab,
found 18 Sep 26, 17 Sep 0, 11 Aug 0.  Row by row the two read every row they
both had the same way; the whole difference was that the tab read only the
newest 5,000 rows of a day (18 September holds 11,421).  It now reads a day
whole up to 20,000 rows, each row looked at beside its own second only, so the
day is one pass.  And found on the way: every row of Compass's own record
carries id 0, and "another row of the same second" left all of them out.
"""

from __future__ import annotations

import dataclasses
import unittest

from compass import drops
from compass.drops import DAY_ROWS, KIND_SALE, KIND_SWAPPED, KIND_USED, classify_all, read_day

from tests.test_drops_what_it_is import an_event

TYPES = {1: "Armor", 2: "Armor", 30: "Container", 31: "CraftingMaterial", 40: "Trophy"}


def a_row(n: int, item: int, quantity: int, at: str, *, name: str = "", kind: str = "item",
          source: int | None = None, record: bool = False, message: int | None = None):  # noqa: ANN201
    heard = n if message is None else message
    event = an_event(id=0 if record else n, dedup_key=f"drflive:c0:{heard}:{'c' if kind == 'currency' else 'i'}:{item}",
                     occurred_at=at, entity_kind=kind, entity_id=item, quantity=quantity, name=name or f"thing {item}",
                     source_entity_id=source, source_name="A Box" if source else "")
    return event


class CompassOwnRecordRowsSeeEachOtherTests(unittest.TestCase):
    """Every row of the record carries id 0: the same-second rules were blind to it."""

    AT = "2026-09-24T18:55:11.1234567+00:00"

    def test_a_box_opened(self) -> None:
        rows = [a_row(1, 30, -1, self.AT, name="A Box", record=True),
                a_row(2, 31, 3, self.AT, name="Dust", source=30, record=True)]
        judged = classify_all(rows, item_types=TYPES)
        # A Container's own row is opened (block 39, section 2).
        self.assertEqual((KIND_USED, "opened: it gave Dust"), (judged[0][1].kind, judged[0][1].says))

    def test_a_trophy_sold_to_a_vendor(self) -> None:
        rows = [a_row(1, 40, -1, self.AT, name="A Trophy", record=True),
                a_row(2, 1, 52, self.AT, name="Coin", kind="currency", record=True)]
        rows[1] = dataclasses.replace(rows[1], entity_id=1)
        judged = classify_all(rows, item_types=TYPES)
        self.assertEqual(KIND_SALE, judged[0][1].kind)

    def test_seven_pieces_for_seven_provisioner_tokens(self) -> None:
        rows = [a_row(1, 2, -7, self.AT, name="Apothecary's Gladiator Helm", record=True),
                a_row(2, 29, 7, self.AT, name="Provisioner Token", kind="currency", record=True)]
        judged = classify_all(rows, item_types=TYPES)
        self.assertEqual((KIND_SALE, "sold for 7 Provisioner Token"), (judged[0][1].kind, judged[0][1].says))

    def test_a_salvage_kit_s_three_copper_is_a_fee_not_a_purchase(self) -> None:
        rows = [a_row(1, 2, -1, self.AT, name="Cleric's Iron Axe", record=True),
                a_row(2, 1, -3, self.AT, name="Coin", kind="currency", record=True),
                a_row(3, 31, 1, self.AT, name="Elder Wood Log", record=True)]
        judged = classify_all(rows, item_types=TYPES)
        self.assertEqual("spent 3 Coin", judged[1][1].says)

    def test_the_same_row_is_the_same_id_and_the_same_key(self) -> None:
        one = a_row(1, 30, -1, self.AT, record=True)
        self.assertTrue(drops.same_row(one, dataclasses.replace(one)))
        self.assertFalse(drops.same_row(one, a_row(2, 30, -1, self.AT, record=True)), "id 0 and 0, keys differ")


class ADayIsReadWholeTests(unittest.TestCase):
    def test_an_old_swap_in_a_day_of_more_than_5000_rows_is_read(self) -> None:
        early = "2026-09-18T09:00:00+00:00"
        rows = [a_row(1, 1, -1, early, name="Nika's Boots", message=1),
                a_row(2, 2, 1, early, name="Sneakthief Sandals", message=1)]
        rows += [a_row(10 + n, 31, 1, f"2026-09-18T{12 + n // 3600:02d}:{n // 60 % 60:02d}:{n % 60:02d}+00:00")
                 for n in range(7000)]

        class Archive:
            asked: list = []

            def feed(self, *, day: str = "", limit: int = 500, **_: object) -> list:
                self.asked.append(limit)
                return sorted(rows, key=lambda e: e.occurred_at, reverse=True)[:limit]

            def item_types(self, ids: object) -> dict:
                return TYPES

        archive = Archive()
        judged, _ = read_day(archive, "", day="2026-09-18")
        self.assertEqual([DAY_ROWS], archive.asked)
        self.assertEqual(20_000, DAY_ROWS)
        self.assertEqual(7002, len(judged))
        self.assertEqual(1, sum(1 for _, v in judged if v.kind == KIND_SWAPPED), "the swap at 09:00 is read")

    def test_one_second_at_a_time_reads_as_the_whole_list_did(self) -> None:
        at = "2026-09-18T09:00:00+00:00"
        rows = [a_row(1, 1, -1, at), a_row(2, 2, 1, at), a_row(3, 30, -1, "2026-09-18T09:00:01+00:00"),
                a_row(4, 31, 2, "2026-09-18T09:00:01+00:00", source=30)]
        grouped = [v for _, v in classify_all(rows, item_types=TYPES)]
        alone = [drops.classify(r, siblings=rows, item_types=TYPES) for r in rows]
        self.assertEqual([(v.kind, v.says) for v in alone], [(v.kind, v.says) for v in grouped])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
