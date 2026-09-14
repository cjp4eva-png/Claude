"""What a row of the feed actually is, and what it takes to be called a drop.

The owner's rule, in his words: an item he already has is never a drop, above
all an infusion worth thousands of gold.  So a drop has to be two things - not
something Black Box classed as a move, and something the account's own reads
say there is more of than there was.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import unittest
from pathlib import Path

from compass.blackbox import (Event, KIND_COIN, KIND_CURRENCY, KIND_DROP, KIND_MOVE,
                              KIND_PURCHASE, KIND_SALE, KIND_SPENT, KIND_USED)
from compass.drops import Holdings, classify, classify_all

from tests.compass_support import temp_root

AT = "2026-09-14T06:00:00+00:00"


def an_event(**kw) -> Event:
    base = dict(id=1, dedup_key="k", occurred_at=AT, character="Babyrasta",
                entity_kind="item", entity_id=100, quantity=1, name="A Thing")
    base.update(kw)
    return Event(**base)


def holdings_with(root: Path, day: str, reads) -> Holdings:
    """A day of holdings reads, written as the recorder writes them."""
    folder = root / "market" / "holdings" / day
    folder.mkdir(parents=True, exist_ok=True)
    for number, (when, totals) in enumerate(reads):
        path = folder / f"{number:06d}-x.jsonl.gz"
        with gzip.open(path, "wt", encoding="utf-8") as out:
            out.write(json.dumps({"_compass": {"started_at": when}}) + "\n")
            for item_id, count in totals.items():
                out.write(json.dumps({"item_id": item_id, "count": count,
                                      "location": "bank"}) + "\n")
            out.write(json.dumps({"_trailer": {"records": len(totals)}}) + "\n")
    return Holdings.over(root, [day])


class AMoveIsNeverADropTests(unittest.TestCase):
    def test_what_black_box_classed_as_a_move_is_not_a_drop(self) -> None:
        moved = an_event(name="Queen Bee Infusion", classed="move",
                         class_reason="it left your bags again 4 seconds later")
        said = classify(moved)
        self.assertEqual(KIND_MOVE, said.kind)
        self.assertFalse(said.is_drop)
        self.assertFalse(said.sounds, "and it can never sound an alert")
        self.assertEqual("not a drop · moved", said.says)

    def test_a_move_stays_a_move_however_much_the_account_gained(self) -> None:
        """Even with the reads agreeing, a move is a move: it went and came back."""
        root = temp_root() / "archive"
        holdings = holdings_with(root, "2026-09-14", [
            ("2026-09-14T05:50:00+00:00", {100: 0}),
            ("2026-09-14T06:10:00+00:00", {100: 1})])
        said = classify(an_event(classed="move"), holdings=holdings)
        self.assertEqual(KIND_MOVE, said.kind)


class WhatMakesADropTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root() / "archive"

    def test_a_thing_he_held_nowhere_is_a_drop_the_moment_it_appears(self) -> None:
        holdings = holdings_with(self.root, "2026-09-14", [
            ("2026-09-14T05:50:00+00:00", {100: 0})])
        said = classify(an_event(), holdings=holdings)
        self.assertEqual(KIND_DROP, said.kind)
        self.assertTrue(said.confirmed, "he had none of it; its arrival is the proof")
        self.assertTrue(said.sounds)

    def test_a_thing_he_already_held_waits_for_the_read_that_agrees(self) -> None:
        holdings = holdings_with(self.root, "2026-09-14", [
            ("2026-09-14T05:50:00+00:00", {100: 12})])
        said = classify(an_event(), holdings=holdings)
        self.assertEqual(KIND_DROP, said.kind)
        self.assertFalse(said.confirmed)
        self.assertFalse(said.sounds, "an infusion he already owns must not sound")
        self.assertEqual("seen in game, not yet confirmed", said.waiting)

    def test_the_read_that_shows_more_of_it_confirms_it(self) -> None:
        holdings = holdings_with(self.root, "2026-09-14", [
            ("2026-09-14T05:50:00+00:00", {100: 12}),
            ("2026-09-14T06:10:00+00:00", {100: 13})])
        said = classify(an_event(), holdings=holdings)
        self.assertTrue(said.confirmed)
        self.assertTrue(said.sounds)

    def test_two_reads_that_never_agree_say_so_rather_than_hoping(self) -> None:
        holdings = holdings_with(self.root, "2026-09-14", [
            ("2026-09-14T05:50:00+00:00", {100: 12}),
            ("2026-09-14T06:10:00+00:00", {100: 12}),
            ("2026-09-14T06:20:00+00:00", {100: 12})])
        said = classify(an_event(), holdings=holdings)
        self.assertFalse(said.confirmed)
        self.assertIn("not in the API's reads", said.waiting)

    def test_with_no_read_at_all_it_is_not_confirmed_either_way(self) -> None:
        said = classify(an_event(), holdings=Holdings())
        self.assertEqual(KIND_DROP, said.kind)
        self.assertFalse(said.confirmed)
        self.assertIn("no account read", said.waiting)

    def test_the_last_read_of_the_night_before_counts(self) -> None:
        """The first drop of a morning is measured against last night's read,
        not against nothing."""
        holdings_with(self.root, "2026-09-13", [("2026-09-13T22:00:00+00:00", {100: 0})])
        holdings = Holdings.over(self.root, ["2026-09-14"])
        self.assertEqual(1, holdings.reads, "the night before's last read is kept")
        said = classify(an_event(), holdings=holdings)
        self.assertTrue(said.confirmed)


class WhatElseARowCanBeTests(unittest.TestCase):
    def test_a_container_used_up_says_what_it_gave(self) -> None:
        bag = an_event(id=1, entity_id=8932, name="Half-Eaten Backpack", quantity=-1)
        out = an_event(id=2, entity_id=100, name="Crystal Core", quantity=1, source_entity_id=8932)
        said = classify(bag, siblings=[bag, out], item_types={8932: "Container"})
        self.assertEqual(KIND_USED, said.kind)
        self.assertIn("Crystal Core", said.says)

    def test_a_trophy_beside_coin_is_a_sale_to_a_vendor(self) -> None:
        spike = an_event(id=1, entity_id=200, name="Spike", quantity=-1)
        coin = an_event(id=2, entity_kind="currency", entity_id=1, name="Coin",
                        quantity=144, source_entity_id=200)
        said = classify(spike, siblings=[spike, coin], item_types={200: "Trophy"})
        self.assertEqual(KIND_SALE, said.kind)
        self.assertIn("144", said.says)

    def test_a_coin_purse_beside_coin_was_opened_not_sold(self) -> None:
        """A container that gives only coin looks exactly like a sale.  The
        archive's own word for the thing is what tells them apart."""
        purse = an_event(id=1, entity_id=300, name="Embroidered Coin Purse", quantity=-1)
        coin = an_event(id=2, entity_kind="currency", entity_id=1, name="Coin",
                        quantity=121, source_entity_id=300)
        said = classify(purse, siblings=[purse, coin], item_types={300: "Container"})
        self.assertEqual(KIND_USED, said.kind)

    def test_a_currency_spent_beside_a_thing_arriving_is_a_purchase(self) -> None:
        karma = an_event(id=1, entity_kind="currency", entity_id=2, name="Karma", quantity=-4998)
        bag = an_event(id=2, entity_id=100, name="Bag of Obsidian", quantity=1)
        said = classify(karma, siblings=[karma, bag])
        self.assertEqual(KIND_PURCHASE, said.kind)
        self.assertEqual("bought Bag of Obsidian for 4,998 Karma", said.says)

    def test_one_currency_for_another_is_an_exchange(self) -> None:
        gone = an_event(id=1, entity_kind="currency", entity_id=3, name="Airship Part", quantity=-25)
        got = an_event(id=2, entity_kind="currency", entity_id=4, name="Ley Line Crystal", quantity=10)
        said = classify(gone, siblings=[gone, got])
        self.assertEqual(KIND_SPENT, said.kind)
        self.assertIn("exchanged for 10 Ley Line Crystal", said.says)

    def test_coin_out_of_a_container_says_where_it_came_from(self) -> None:
        coin = an_event(entity_kind="currency", entity_id=1, name="Coin", quantity=111,
                        source_name="Half-Eaten Backpack")
        said = classify(coin)
        self.assertEqual(KIND_COIN, said.kind)
        self.assertEqual("out of Half-Eaten Backpack", said.says)

    def test_a_currency_arriving_is_its_own_kind(self) -> None:
        said = classify(an_event(entity_kind="currency", entity_id=5, name="Astral Acclaim",
                                 quantity=10))
        self.assertEqual(KIND_CURRENCY, said.kind)

    def test_a_thing_that_left_with_nothing_to_explain_it_says_so(self) -> None:
        gone = an_event(quantity=-1)
        said = classify(gone, siblings=[gone])
        self.assertEqual(KIND_USED, said.kind)
        self.assertIn("the feed does not say", said.says)


class ReadingTheAccountTests(unittest.TestCase):
    def test_the_reads_are_the_recorders_own_snapshots(self) -> None:
        root = temp_root() / "archive"
        holdings = holdings_with(root, "2026-09-14", [
            ("2026-09-14T05:00:00+00:00", {100: 1, 200: 5}),
            ("2026-09-14T06:10:00+00:00", {100: 4, 200: 5})])
        at = _dt.datetime(2026, 9, 14, 6, 0, tzinfo=_dt.timezone.utc)
        self.assertEqual(2, holdings.reads)
        self.assertEqual(1, holdings.before(100, at))
        self.assertEqual(4, holdings.after(100, at))
        self.assertEqual(1, holdings.reads_after(at))

    def test_a_missing_archive_folder_is_no_reads_rather_than_a_crash(self) -> None:
        self.assertEqual(0, Holdings.over(temp_root() / "nowhere", ["2026-09-14"]).reads)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
