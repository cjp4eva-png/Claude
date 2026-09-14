"""The Drops tab: what it shows, what it counts, and what it never puts where.

Every word on it is the owner's, from his board of 2026-09-13.
"""

from __future__ import annotations

import unittest

from compass.blackbox import (Event, KIND_COIN, KIND_CURRENCY, KIND_DROP, KIND_MOVE,
                              KIND_PURCHASE, KIND_SALE, KIND_SPENT, KIND_USED)
from compass.drops import Verdict
from compass.screens import drops as screen

AT = "2026-09-14T06:00:00+00:00"


def an_event(**kw) -> Event:
    base = dict(id=1, dedup_key="k", occurred_at=AT, character="Babyrasta",
                entity_kind="item", entity_id=100, quantity=1, name="A Thing",
                rarity="Exotic", map_name="Bastion of the Penitent",
                unit_price_copper=83452)
    base.update(kw)
    return Event(**base)


def a_feed():
    return [
        (an_event(id=1, name="Viper's Abomination Dagger"), Verdict(KIND_DROP, says="dropped")),
        (an_event(id=2, name="Queen Bee Infusion", classed="move"),
         Verdict(KIND_MOVE, says=screen.MOVED, confirmed=False)),
        (an_event(id=3, name="Spike", quantity=-9, rarity="Junk"),
         Verdict(KIND_SALE, says="sold to a vendor for 144 copper")),
        (an_event(id=4, name="Karma", entity_kind="currency", entity_id=2, quantity=-7777,
                  rarity="", unit_price_copper=None),
         Verdict(KIND_PURCHASE, says="bought Torn Page for 7,777 Karma")),
        (an_event(id=5, name="Coin", entity_kind="currency", entity_id=1, quantity=111,
                  rarity="", unit_price_copper=None), Verdict(KIND_COIN, says="out of a bag")),
        (an_event(id=6, name="Half-Eaten Backpack", quantity=-1),
         Verdict(KIND_USED, says="used: it gave Coin")),
    ]


class WhatItSaysTests(unittest.TestCase):
    def setUp(self) -> None:
        self.said = screen.build(a_feed(), day="2026-09-14", rows_that_day=6)

    def test_the_subline_is_the_owners_own(self) -> None:
        self.assertEqual(
            "everything Black Box recorded, newest first: drops, what you sold, what you spent · "
            "from Black Box's copy on this PC, up to a few hours behind until Compass runs "
            "where you play", self.said["subline"])

    def test_the_filters_are_the_four_he_chose_in_his_order(self) -> None:
        self.assertEqual(["all", "drops", "sales and purchases", "coins and currencies"],
                         [f["key"] for f in self.said["filters"]])

    def test_the_columns_are_the_boards(self) -> None:
        self.assertEqual(["time", "", "what", "how many", "worth", "from", "who, where"],
                         [c["label"] for c in self.said["columns"]])

    def test_a_row_says_who_and_where(self) -> None:
        row = self.said["rows"][0]
        self.assertEqual("Babyrasta · Bastion of the Penitent", row["who"])
        self.assertEqual("Exotic", row["rarity"])

    def test_a_currency_is_drawn_plain(self) -> None:
        coin = next(r for r in self.said["rows"] if r["name"] == "Coin")
        self.assertTrue(coin["currency"])
        self.assertEqual("", coin["rarity"], "a currency has no rarity and no border")


class WhatItCountsTests(unittest.TestCase):
    def test_the_count_line_says_recorded_and_drops(self) -> None:
        said = screen.build(a_feed(), day="2026-09-14", rows_that_day=634)
        self.assertIn("634 recorded", said["count"])
        self.assertIn("1 drops", said["count"])

    def test_the_counts_equal_the_rows_behind_each_filter(self) -> None:
        feed = a_feed()
        whole = screen.build(feed, day="2026-09-14")
        self.assertEqual(len(feed), whole["shown"])
        drops = screen.build(feed, day="2026-09-14", which=screen.DROPS)
        self.assertEqual(whole["drops"], drops["shown"])

    def test_a_folded_day_says_how_many_of_its_rows_were_drops(self) -> None:
        said = screen.build(a_feed(), day="2026-09-14",
                            days=[("2026-09-14", 6), ("2026-09-12", 554)],
                            drops_by_day={"2026-09-12": 325})
        self.assertEqual(1, len(said["earlier"]))
        self.assertIn("554 recorded · 325 drops", said["earlier"][0]["words"])
        self.assertIn("Saturday 12 September", said["earlier"][0]["words"])


class WhatItNeverDoesTests(unittest.TestCase):
    def test_a_move_is_never_under_drops(self) -> None:
        said = screen.build(a_feed(), day="2026-09-14", which=screen.DROPS)
        self.assertFalse(any(r["moved"] for r in said["rows"]))
        self.assertFalse(any(r["name"] == "Queen Bee Infusion" for r in said["rows"]))

    def test_a_move_is_under_all_greyed_and_says_why(self) -> None:
        said = screen.build(a_feed(), day="2026-09-14", which=screen.ALL)
        moved = next(r for r in said["rows"] if r["name"] == "Queen Bee Infusion")
        self.assertTrue(moved["moved"])
        self.assertEqual("not a drop · moved", said["moved_says"])

    def test_a_thing_nobody_priced_is_not_worth_nothing(self) -> None:
        said = screen.build(a_feed(), day="2026-09-14")
        karma = next(r for r in said["rows"] if r["name"] == "Karma")
        self.assertIsNone(karma["worth"])
        self.assertEqual("not priced", karma["worth_text"])
        for row in said["rows"]:
            if row["worth"] is not None:
                self.assertNotEqual(0, row["worth"], "nought is a price, not an absence")

    def test_a_thing_used_up_is_not_a_sale(self) -> None:
        """The container a drop came out of is the other half of that drop's own
        row; under "sales and purchases" it would be saying he sold it."""
        said = screen.build(a_feed(), day="2026-09-14", which=screen.SALES)
        self.assertEqual(["Spike", "Karma"], [r["name"] for r in said["rows"]])

    def test_with_no_archive_it_says_so_rather_than_showing_an_empty_list(self) -> None:
        said = screen.build([], day="2026-09-14", present=False)
        self.assertIn("not being read on this computer", said["none"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
