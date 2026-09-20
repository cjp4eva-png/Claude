"""(Block 11, section 8) The Get more tab, in plain words.

Decided by him on 20 September: *"The 'Cheapest' box shows the cheapest way you
can finish today, wherever you open it from"*, and *"i pick option 1, because
the table below will still show the time gated versions"*.

Tonight's example is Ancient Bone: the cheapest road on record opens 349 Heavy
Crafting Bags and earns 127 gold doing it - one bag a day, so at least 354
days.  That is a real way and it belongs on the screen; it is not the answer to
"how do I finish this today".
"""

from __future__ import annotations

import unittest

from compass.graph.model import Step
from compass.server import _days_of, _recipe_words, _route_row


def a_step(**fields) -> Step:
    row = {"kind": "open", "item_id": 24358, "name": "Ancient Bone", "quantity": 133,
           "total": 100, "confidence": "estimated", "note": ""}
    row.update(fields)
    return Step(**row)


class HowManyDaysTests(unittest.TestCase):
    def test_a_road_the_game_rations_says_how_many_days(self) -> None:
        step = a_step(note="open 354x Heavy Crafting Bag; daily limits make it at least 354 day(s), "
                           "set by Heavy Crafting Bag")
        self.assertEqual(354, _days_of(step))
        self.assertFalse(_route_row(step, yields=None)["today"])

    def test_a_daily_craft_counts_its_days_too(self) -> None:
        self.assertEqual(12, _days_of(a_step(note="daily-limited: 12 craft(s), one per day")))

    def test_a_road_with_no_ration_can_be_done_today(self) -> None:
        row = _route_row(a_step(note="bought up the sell listings"), yields=None)
        self.assertEqual(0, row["days"])
        self.assertTrue(row["today"])

    def test_a_blocked_road_is_never_today(self) -> None:
        row = _route_row(a_step(blocked="the boxes cost 8,675 Tyrian Defense Seals, you have 1,024"),
                         yields=None)
        self.assertFalse(row["today"])


class TheRecipeOnGetMoreTests(unittest.TestCase):
    def test_a_forge_says_its_throws_and_what_goes_in(self) -> None:
        step = a_step(kind="forge", each_run=(("Large Bone", 50), ("Ancient Bone", 1)),
                      runs=16, gives=(5, 12, 8.5))
        self.assertEqual("16 throws: each 50 Large Bone + 1 Ancient Bone, gives 5 to 12 (about 8.5)",
                         _recipe_words(step))

    def test_a_road_that_makes_nothing_says_nothing(self) -> None:
        self.assertEqual("", _recipe_words(a_step()))


class TheCheapestBoxTests(unittest.TestCase):
    """The swap: what he can finish today on top, the rationed road below."""

    def a_payload(self):
        from compass.graph.model import Item
        from compass.server import getmore_payload

        class Result:
            method = "open"
            total = -1266748
            economic = -1266748
            per_unit = None
            opportunity = None
            recovered = None
            confidence = "estimated"
            blocked = None
            pays_for_itself = True
            craft_time_ms = 0
            gated_days = 354
            gated_by = "Heavy Crafting Bag"
            notes: list = []
            fastest = None
            steps = [a_step(note="open 354x Heavy Crafting Bag; daily limits make it at least "
                                 "354 day(s), set by Heavy Crafting Bag")]
            alternatives = [a_step(kind="forge", total=139387, note="Mystic Forge",
                                   each_run=(("Large Bone", 50),), runs=16)]

        class Value:
            total = 1000

        class Graph:
            account = None
            yours = None
            disagreements = None
            reference = type("R", (), {"directory": ""})()

            def cost(self, item, quantity, count_owned=True):
                return Result()

            def value(self, item, quantity):
                return Value()

        item = Item(id=24358, name="Ancient Bone", type="CraftingMaterial", rarity="Basic",
                    level=0, vendor_value=0, flags=frozenset(), icon="", chat_link="")
        return getmore_payload(Graph(), item, 133)

    def test_the_box_is_what_he_can_finish_today(self) -> None:
        said = self.a_payload()
        self.assertEqual("Mystic Forge", said["cheapest"]["label"])
        self.assertTrue(said["cheapest"]["today"])

    def test_the_rationed_road_is_still_on_the_screen_with_its_days(self) -> None:
        said = self.a_payload()
        rationed = [row for row in said["others"] if row.get("days") == 354]
        self.assertEqual(1, len(rationed), said["others"])
        self.assertIn("rations it into 354", rationed[0]["note"])

    def test_the_box_says_what_it_passed_over(self) -> None:
        said = self.a_payload()["cheapest"]
        self.assertEqual(354, said["instead_of"]["days"])
        self.assertEqual(-1266748, said["instead_of"]["cost"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
