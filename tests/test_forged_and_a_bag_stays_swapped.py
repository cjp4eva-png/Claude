"""Forged, and a bag stays swapped (block 19, section 3; list item 66, his "Forged
should be the word" of 24 September 12:04 and "keep it" of 14:3x).

The 18 Attuned rings of 18 September read "swapped": a ring, an Agonized Essence,
an infusion and a Philosopher's Stone went into the Mystic Forge and the attuned
ring came out - one gear piece down and one up, so the swap rule took it.  A
message where one item arrives and two or more different items leave is a
forge: "not a drop · forged", from "forged from {what went in}".  A bag for a
bag stays "swapped".
"""

from __future__ import annotations

import dataclasses
import unittest

from compass.alerts import Alerts, Rule, evaluate
from compass.drops import KIND_FORGED, KIND_SWAPPED, Makers, classify_all
from compass.screens import drops as screen

from tests.test_drops_what_it_is import an_event

AT = "2026-09-18T19:52:19+00:00"
SOLARIA, ATTUNED, ESSENCE, AGONY, STONE = 77474, 79978, 67829, 49424, 20796
GOSSAMER, LEATHER = 9574, 8932
TYPES = {SOLARIA: "Trinket", ATTUNED: "Trinket", ESSENCE: "CraftingMaterial", AGONY: "UpgradeComponent",
         STONE: "Trophy", GOSSAMER: "Bag", LEATHER: "Bag", 1: "Weapon", 2: "Weapon", 3: "Weapon", 4: "Weapon",
         5: "Weapon"}


#: Since block 20 (section 2) "forged" is said only where the Mystic Forge's own list
#: holds the recipe; without one the same message reads "made from".
FORGE = Makers(forge={frozenset({ESSENCE, AGONY, SOLARIA, STONE}): [
                   ("Attuned Solaria, Circle of the Sun (forge recipe 7997801)",
                    {ESSENCE: 1, AGONY: 1, SOLARIA: 1, STONE: 1})],
                      frozenset({1, 2, 3, 4}): [("Exotic (random) (forge recipe 1)", {1: 1, 2: 1, 3: 1, 4: 1})]})


def a_row(n: int, item: int, quantity: int, name: str, *, hearing: str = "drflive:aa:9"):  # noqa: ANN201
    return an_event(id=n, dedup_key=f"{hearing}:i:{item}", occurred_at=AT, character="Babyrasta",
                    entity_id=item, quantity=quantity, name=name, unit_price_copper=100000, tradable=True)


class ForgedTests(unittest.TestCase):
    def attunement(self) -> list:
        return [a_row(1, ATTUNED, 1, "Attuned Solaria, Circle of the Sun"),
                a_row(2, ESSENCE, -1, "Agonized Essence"),
                a_row(3, AGONY, -1, "+1 Agony Infusion"),
                a_row(4, SOLARIA, -1, "Solaria, Circle of the Sun"),
                a_row(5, STONE, -1, "Philosopher's Stone")]

    def test_an_attunement_reads_forged_with_what_went_in(self) -> None:
        rows = self.attunement()
        judged = dict((e.id, v) for e, v in classify_all(rows, item_types=TYPES, recipes=FORGE))
        self.assertEqual(KIND_FORGED, judged[1].kind)
        self.assertEqual("forged from Agonized Essence, +1 Agony Infusion, Solaria, Circle of the Sun, "
                         "Philosopher's Stone", judged[1].says)
        self.assertFalse(judged[1].is_drop)
        self.assertFalse(judged[1].sounds)
        row = screen.row_of(rows[0], judged[1])
        self.assertEqual(("not a drop · forged", None, "not a drop"),
                         (row["not_a_drop"], row["worth"], row["worth_text"]))

    def test_the_mystic_forge_four_in_one_out(self) -> None:
        rows = [a_row(n, n, -1, f"Rare {n}") for n in (1, 2, 3, 4)] + [a_row(9, 5, 1, "Exotic")]
        judged = dict((e.id, v) for e, v in classify_all(rows, item_types=TYPES, recipes=FORGE))
        self.assertEqual(("forged", "forged from Rare 1, Rare 2, Rare 3, Rare 4"), (judged[9].kind, judged[9].says))

    def test_one_kind_of_item_going_in_is_not_a_forge(self) -> None:
        rows = [a_row(1, 1, -4, "Rare 1"), a_row(2, 5, 1, "Exotic")]
        judged = dict((e.id, v) for e, v in classify_all(rows, item_types=TYPES))
        self.assertNotEqual(KIND_FORGED, judged[2].kind)

    def test_as_compass_s_own_record_gives_them_every_id_is_0(self) -> None:
        rows = [dataclasses.replace(r, id=0) for r in self.attunement()]
        judged = classify_all(rows, item_types=TYPES, recipes=FORGE)
        self.assertEqual(KIND_FORGED, judged[0][1].kind)

    def test_it_never_sounds(self) -> None:
        fired = evaluate(classify_all(self.attunement(), item_types=TYPES),
                         Alerts([Rule(1, on=True, threshold=0, sound="x.wav")]), have_sound=lambda rule: True)
        self.assertTrue(all(one.rule is None for one in fired))


class ABagStaysSwappedTests(unittest.TestCase):
    def test_a_bag_for_a_bag(self) -> None:
        rows = [a_row(1, GOSSAMER, -1, "20 Slot Gossamer Bag"), a_row(2, LEATHER, 1, "Leather Bag")]
        judged = dict((e.id, v) for e, v in classify_all(rows, item_types=TYPES))
        self.assertEqual((KIND_SWAPPED, "swapped"), (judged[2].kind, judged[2].says))

    def test_one_piece_of_gear_for_another(self) -> None:
        rows = [a_row(1, 1, -1, "Nika's Boots"), a_row(2, 2, 1, "Sneakthief Sandals")]
        judged = dict((e.id, v) for e, v in classify_all(rows, item_types=TYPES))
        self.assertEqual(KIND_SWAPPED, judged[2].kind)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
