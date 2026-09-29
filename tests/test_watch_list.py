"""His watch list: an item, a condition, and what decides it today.

The board of 2026-09-14 writes one row out in full, and these hold the words to
it: the condition as he reads it, the chip, and the sentence naming the numbers
that decide it.

The file is his.  Nothing Compass fetches adds a row and no recorder job writes
it - the note of what was true last time lives in a file of the recorder's own,
which is what lets the recorder notice a condition coming true without touching
his list.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import unittest
from pathlib import Path

from compass import conditions as c
from compass.screens import market as screen

from tests.compass_support import make_settings, temp_root

ECTO = 19721
NOW = _dt.datetime(2026, 9, 14, 22, 58, tzinfo=_dt.timezone.utc)
READ = "2026-09-14T22:50:00+00:00"


class Level:
    def __init__(self, unit_price: int, quantity: int) -> None:
        self.unit_price, self.quantity = unit_price, quantity


class Book:
    def __init__(self, *buys: tuple[int, int], at: str = READ) -> None:
        self.buys = tuple(Level(p, q) for p, q in buys)
        self.observed_at = at


class Price:
    def __init__(self, buy: int | None = None, sell: int | None = None, at: str = READ) -> None:
        self.buy_price, self.sell_price, self.observed_at = buy, sell, at


class TheFourKindsSayWhatTheyAreTests(unittest.TestCase):
    """His words, in the watches picture's (block 34, section 4; item 177)."""

    def test_a_plain_price_both_ways(self) -> None:
        self.assertEqual("someone will buy at 21s 00c or more",
                         c.Watch(item_id=ECTO, kind=c.AT_LEAST, price=2100).words())
        self.assertEqual("someone sells at 21s 74c or less",
                         c.Watch(item_id=ECTO, kind=c.AT_MOST, price=2174).words())

    def test_what_he_paid_plus_a_margin(self) -> None:
        self.assertEqual("buyers pay 15 percent more than I paid",
                         c.Watch(item_id=ECTO, kind=c.OVER_COST, margin=15).words())
        self.assertEqual("buyers pay 12.5 percent more than I paid",
                         c.Watch(item_id=ECTO, kind=c.OVER_COST, margin=12.5).words())

    def test_enough_buy_orders_reads_as_the_picture_writes_it(self) -> None:
        said = c.Watch(item_id=ECTO, kind=c.DEPTH, price=3563, units=2660,
                       price_from=c.YOUR_BREAK_EVEN).words()
        self.assertEqual("someone will buy at 35s 63c or more, 2,660 of them at once", said)

    def test_a_price_he_typed_himself_reads_the_same(self) -> None:
        self.assertEqual("someone will buy at 1g 00s 00c or more, 100 of them at once",
                         c.Watch(item_id=ECTO, kind=c.DEPTH, price=10000, units=100).words())


class WhatDecidesItTodayTests(unittest.TestCase):
    def test_the_depth_kind_counts_what_is_waiting_above_the_price(self) -> None:
        """The board's own sentence, and the whole reason this kind exists: a
        price with nobody behind it is not an opportunity."""
        watch = c.Watch(item_id=ECTO, kind=c.DEPTH, price=2000, units=1000)
        said = c.decide(watch, book=Book((2007, 1274), (2006, 500), (1999, 9999)))
        self.assertEqual("buy orders take 1,774 above that price; the highest is 20s 07c",
                         said.decides)
        self.assertTrue(said.met)
        self.assertEqual(c.MET, said.chip)

    def test_not_enough_of_them_is_not_yet(self) -> None:
        watch = c.Watch(item_id=ECTO, kind=c.DEPTH, price=3563, units=2660)
        said = c.decide(watch, book=Book((2007, 1274)))
        self.assertEqual("buy orders take 0 above that price; the highest is 20s 07c",
                         said.decides)
        self.assertEqual(c.NOT_YET, said.chip)

    def test_a_plain_price_names_the_price_that_decides_it(self) -> None:
        self.assertEqual("the highest buy order is 20s 07c",
                         c.decide(c.Watch(item_id=ECTO, kind=c.AT_LEAST, price=2100),
                                  price=Price(buy=2007)).decides)
        self.assertEqual("the lowest listing is 21s 74c",
                         c.decide(c.Watch(item_id=ECTO, kind=c.AT_MOST, price=2200),
                                  price=Price(sell=2174)).decides)

    def test_the_margin_kind_names_both_figures(self) -> None:
        said = c.decide(c.Watch(item_id=ECTO, kind=c.OVER_COST, margin=10),
                        price=Price(buy=2200), average_cost=2000)
        self.assertEqual("the highest buy order is 22s 00c; your average cost plus 10% is "
                         "22s 00c", said.decides)
        self.assertTrue(said.met)

    def test_nothing_on_record_is_not_the_same_as_a_no(self) -> None:
        """An absence says why, and says it is an absence."""
        for said in (c.decide(c.Watch(item_id=ECTO, kind=c.AT_LEAST, price=1)),
                     c.decide(c.Watch(item_id=ECTO, kind=c.DEPTH, price=1, units=1)),
                     c.decide(c.Watch(item_id=ECTO, kind=c.OVER_COST, margin=5),
                              price=Price(buy=2007))):
            self.assertFalse(said.known, said.decides)
            self.assertFalse(said.met)
            self.assertTrue(said.decides)

    def test_the_row_carries_the_read_its_numbers_came_from(self) -> None:
        said = c.decide(c.Watch(item_id=ECTO, kind=c.DEPTH, price=1, units=1),
                        book=Book((2007, 1274)))
        self.assertEqual(READ, said.read_at)


class HisFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.list = c.WatchList(self.root)

    def a_watch(self, **over) -> c.Watch:
        base = dict(item_id=ECTO, name="Glob of Ectoplasm", kind=c.DEPTH, price=3563, units=2660,
                    price_from=c.YOUR_BREAK_EVEN)
        base.update(over)
        return c.Watch(**base)

    def test_one_add_writes_the_list_and_the_log(self) -> None:
        added = self.list.add(self.a_watch())
        self.assertTrue(added.id and added.added_at)
        saved = json.loads(self.list.path.read_text(encoding="utf-8"))
        self.assertEqual([added.id], [w["id"] for w in saved["watching"]])
        self.assertEqual(["added"], [r["what"] for r in c.read_log(self.root)])

    def test_the_same_condition_twice_is_refused_with_a_sentence(self) -> None:
        self.list.add(self.a_watch())
        with self.assertRaises(ValueError) as caught:
            self.list.add(self.a_watch())
        self.assertEqual("You already watch Glob of Ectoplasm for that: "
                         "someone will buy at 35s 63c or more, 2,660 of them at once.", str(caught.exception))

    def test_the_same_item_with_a_different_condition_is_a_second_row(self) -> None:
        self.list.add(self.a_watch())
        self.list.add(self.a_watch(kind=c.AT_LEAST, price=2100, units=0, price_from=""))
        self.assertEqual(2, len(self.list.watches))

    def test_a_condition_with_no_price_is_refused(self) -> None:
        with self.assertRaises(ValueError) as caught:
            self.list.add(self.a_watch(price=0))
        self.assertEqual(c.NOT_A_PRICE, str(caught.exception))

    def test_a_depth_condition_with_no_quantity_is_refused(self) -> None:
        with self.assertRaises(ValueError) as caught:
            self.list.add(self.a_watch(units=0))
        self.assertEqual(c.NOT_A_QUANTITY, str(caught.exception))

    def test_removing_leaves_the_log_and_takes_the_row(self) -> None:
        added = self.list.add(self.a_watch())
        self.assertIsNotNone(self.list.remove(added.id))
        self.assertEqual([], self.list.watches)
        self.assertEqual(["removed", "added"], [r["what"] for r in c.read_log(self.root)])

    def test_a_row_that_is_not_there_removes_nothing(self) -> None:
        self.assertIsNone(self.list.remove("nothing"))

    def test_a_second_reader_sees_what_the_first_wrote(self) -> None:
        added = self.list.add(self.a_watch())
        self.assertEqual([added.id], [w.id for w in c.WatchList(self.root).watches])

    def test_a_file_that_cannot_be_read_is_an_empty_list_rather_than_a_crash(self) -> None:
        self.list.path.parent.mkdir(parents=True, exist_ok=True)
        self.list.path.write_text("not json", encoding="utf-8")
        self.assertEqual([], c.WatchList(self.root).watches)

    def test_his_file_says_whose_it_is(self) -> None:
        self.list.add(self.a_watch())
        said = json.loads(self.list.path.read_text(encoding="utf-8"))["what"]
        self.assertIn("no recorder job ever writes this file", said)


class AFlipIsTheEventNotTheStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()

    def test_a_condition_coming_true_is_a_flip_once(self) -> None:
        seen = c.Seen(self.root)
        self.assertEqual(["a"], seen.flips({"a": True}))
        self.assertEqual([], c.Seen(self.root).flips({"a": True}),
                         "true all week is not news every five minutes")

    def test_it_can_come_true_again_after_going_false(self) -> None:
        seen = c.Seen(self.root)
        seen.flips({"a": True})
        seen.flips({"a": False})
        self.assertEqual(["a"], seen.flips({"a": True}))

    def test_rows_he_has_removed_are_forgotten(self) -> None:
        seen = c.Seen(self.root)
        seen.flips({"a": True, "b": True})
        seen.flips({"b": True}, keep=["b"])
        self.assertEqual({"b"}, set(c.Seen(self.root).met))

    def test_it_is_not_his_file(self) -> None:
        seen = c.Seen(self.root)
        seen.flips({"a": True})
        self.assertNotEqual(seen.path, c.WatchList(self.root).path)
        self.assertFalse(c.WatchList(self.root).path.is_file(),
                         "writing down what it saw created his list")


class NoRecorderJobWritesHisListTests(unittest.TestCase):
    """The owner's truth, tested on the job that would have written it."""

    def setUp(self) -> None:
        from unittest import mock

        from compass.market import MarketRecorder
        from compass.watchlist import Watchlist

        self.root = temp_root()
        self.settings = make_settings(self.root)
        client = mock.Mock(requests_made=0, has_key=True,
                           limiter=mock.Mock(snapshot=lambda: {"level": 300, "capacity": 300,
                                                               "rate_limit_hits": 0}))
        self.recorder = MarketRecorder(client, self.settings,
                                       watchlist=Watchlist(self.settings.market.watchlist_file))
        self.list = c.WatchList(self.settings.storage.state_directory)
        self.watch = self.list.add(c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.DEPTH,
                                           price=2000, units=1000))

    def test_a_sweep_that_meets_a_condition_leaves_his_file_alone(self) -> None:
        before = (os.stat(self.list.path).st_mtime_ns, self.list.path.read_bytes())
        self.recorder._watched_rows["listings-watch"] = {ECTO: {
            "id": ECTO, "buys": [{"unit_price": 2007, "quantity": 1274},
                                 {"unit_price": 2001, "quantity": 900}],
            "observed_at": READ}}
        self.recorder._check_his_conditions("listings-watch")
        self.assertEqual(before, (os.stat(self.list.path).st_mtime_ns,
                                  self.list.path.read_bytes()),
                         "a recorder job wrote his watch list")

    def test_and_writes_the_flip_where_the_quiet_line_can_count_it(self) -> None:
        from compass.alerts import KIND_WATCH, read_log

        self.recorder._watched_rows["listings-watch"] = {ECTO: {
            "id": ECTO, "buys": [{"unit_price": 2007, "quantity": 1274},
                                 {"unit_price": 2001, "quantity": 900}],
            "observed_at": READ}}
        self.recorder._check_his_conditions("listings-watch")
        rows = read_log(self.settings.storage.state_directory, kind=KIND_WATCH)
        self.assertEqual(1, len(rows))
        self.assertEqual("Glob of Ectoplasm", rows[0]["name"])
        self.assertEqual("someone will buy at 20s 00c or more, 1,000 of them at once", rows[0]["condition"])
        self.assertIn("buy orders take 2,174 above that price", rows[0]["decided_by"])

    def test_the_same_condition_still_true_is_not_written_down_again(self) -> None:
        from compass.alerts import KIND_WATCH, read_log

        rows = {ECTO: {"id": ECTO, "buys": [{"unit_price": 2007, "quantity": 1274},
                                            {"unit_price": 2001, "quantity": 900}],
                       "observed_at": READ}}
        for _ in range(3):
            self.recorder._watched_rows["listings-watch"] = dict(rows)
            self.recorder._check_his_conditions("listings-watch")
        self.assertEqual(1, len(read_log(self.settings.storage.state_directory, kind=KIND_WATCH)))

    def test_what_he_is_watching_joins_the_fast_lane(self) -> None:
        self.assertIn(ECTO, self.recorder.condition_ids())

    def test_the_drop_alert_log_does_not_show_a_watch_among_its_own(self) -> None:
        from compass.alerts import read_log

        self.recorder._watched_rows["listings-watch"] = {ECTO: {
            "id": ECTO, "buys": [{"unit_price": 2007, "quantity": 1274}], "observed_at": READ}}
        self.recorder._check_his_conditions("listings-watch")
        self.assertEqual([], read_log(self.settings.storage.state_directory))


class TheRowTheScreenDrawsTests(unittest.TestCase):
    """The row as the Item tab's list draws it (block 34, section 5: the list moved there from the
    Market screen, sheets A1 and A2)."""

    def row(self, **over):
        from compass.screens import watches

        watch = c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.DEPTH, price=3563,
                        units=2660, price_from=c.YOUR_BREAK_EVEN, id="x", added_at="2026-09-19T12:00:00+00:00",
                        **over)
        decision = c.decide(watch, book=Book((2007, 1274)))
        return watches.list_row(watch, decision, now=NOW)

    def test_the_columns_of_the_list(self) -> None:
        """The picture's four, then the Market's: what decides it today, the prices' age, and the
        check-now and remove controls, which have no heading."""
        from compass.screens import watches

        self.assertEqual(["item", "condition", "now", "since", "what decides it today", "prices read", "", ""],
                         [label for _, label in watches.LIST_COLUMNS])

    def test_the_row_carries_every_one_of_them(self) -> None:
        row = self.row()
        self.assertEqual("Glob of Ectoplasm", row["item"])
        self.assertEqual("someone will buy at 35s 63c or more, 2,660 of them at once", row["condition"])
        self.assertEqual("NOT YET", row["now"])
        self.assertEqual("since 19 Sep, when you set it", row["since"])
        self.assertEqual("buy orders take 0 above that price; the highest is 20s 07c",
                         row["decides"])
        self.assertEqual(("check now", "remove"), (row["check"], row["remove"]))
        self.assertEqual("sounds: off", row["sound_line"])

    def test_its_sound_and_a_watch_switched_off(self) -> None:
        self.assertEqual("sounds: ding.wav", self.row(sound="ding.wav")["sound_line"])
        off = self.row(on=False)
        self.assertEqual(("OFF", "off", False), (off["now"], off["tone"], off["met"]))
        self.assertEqual("switched off on the Settings tab: it never sounds and is not counted", off["sound_line"])

    def test_met_rows_come_first_then_not_yet_then_off_oldest_first(self) -> None:
        from compass.screens import watches

        rows = [{"id": "a", "met": False, "on": True, "added_at": "2026-09-14T01"},
                {"id": "b", "met": True, "on": True, "added_at": "2026-09-14T03"},
                {"id": "c", "met": False, "on": False, "added_at": "2026-09-14T00"},
                {"id": "d", "met": True, "on": True, "added_at": "2026-09-14T02"},
                {"id": "e", "met": False, "on": True, "added_at": "2026-09-14T00"}]
        said = watches.list_payload(rows)
        self.assertEqual(["d", "b", "e", "a", "c"], [r["id"] for r in said["rows"]])
        self.assertEqual("5 watches, 2 met", said["count_words"])

    def test_every_row_no_cap(self) -> None:
        from compass.screens import watches

        rows = [{"id": str(n), "met": False, "on": True, "added_at": f"{n:04d}"} for n in range(25)]
        self.assertEqual(25, len(watches.list_payload(rows)["rows"]))

    def test_removing_asks_in_place(self) -> None:
        from compass.screens import watches

        self.assertEqual("Remove?", watches.list_payload([])["remove_asks"])
        page = (Path(__file__).resolve().parent.parent / "compass" / "web" / "market.js").read_text(encoding="utf-8")
        self.assertIn("function askToRemove(holder, row, box)", page)
        self.assertNotIn("confirm(", page, "never a pop-up")

    def test_with_nothing_on_it_the_sentence_says_how_to_start_one(self) -> None:
        from compass.screens import watches

        said = watches.list_payload([])
        self.assertEqual("Nothing watched yet: open an item and press Watch this item, or add one on the "
                         "Settings tab.", said["empty"])
        self.assertEqual("0 watches, 0 met", said["count_words"])

class AnEmptyReadJudgesNothingTests(unittest.TestCase):
    """The API answers a sweep with both sides empty now and then - 2,674 items
    in one read on 14 September - and a condition judged on one of those would
    turn on an absence."""

    def setUp(self) -> None:
        from unittest import mock

        from compass.market import MarketRecorder
        from compass.watchlist import Watchlist

        self.root = temp_root()
        self.settings = make_settings(self.root)
        client = mock.Mock(requests_made=0, has_key=True,
                           limiter=mock.Mock(snapshot=lambda: {"level": 300, "capacity": 300,
                                                               "rate_limit_hits": 0}))
        self.recorder = MarketRecorder(client, self.settings,
                                       watchlist=Watchlist(self.settings.market.watchlist_file))
        self.list = c.WatchList(self.settings.storage.state_directory)
        self.watch = self.list.add(c.Watch(item_id=ECTO, name="Glob of Ectoplasm", kind=c.DEPTH,
                                           price=2000, units=500))

    def feed(self, row: dict) -> None:
        self.recorder._watched_rows["listings-watch"] = {ECTO: row}
        self.recorder._check_his_conditions("listings-watch")

    def test_a_read_with_nothing_on_it_writes_nothing(self) -> None:
        from compass.alerts import KIND_WATCH, read_log

        self.feed({"id": ECTO, "buys": [], "sells": [], "observed_at": READ})
        self.assertEqual([], read_log(self.settings.storage.state_directory, kind=KIND_WATCH))
        self.assertEqual({}, c.Seen(self.settings.storage.state_directory).met,
                         "and nothing was written down about it either")

    def test_and_the_state_it_had_is_not_changed(self) -> None:
        met = {"id": ECTO, "buys": [{"unit_price": 2007, "quantity": 900}], "observed_at": READ}
        self.feed(met)
        was = dict(c.Seen(self.settings.storage.state_directory).met)
        self.feed({"id": ECTO, "buys": [], "sells": [], "observed_at": READ})
        self.assertEqual(was, c.Seen(self.settings.storage.state_directory).met)

    def test_it_is_judged_again_at_the_next_read_that_carries_a_price(self) -> None:
        from compass.alerts import KIND_WATCH, read_log

        self.feed({"id": ECTO, "buys": [], "sells": [], "observed_at": READ})
        self.feed({"id": ECTO, "buys": [{"unit_price": 2007, "quantity": 900}],
                   "observed_at": READ})
        rows = read_log(self.settings.storage.state_directory, kind=KIND_WATCH)
        self.assertEqual(1, len(rows))
        self.assertIn("buy orders take 900 above that price", rows[0]["decided_by"])

    def test_a_read_that_carries_a_price_is_a_read(self) -> None:
        self.assertTrue(c.carries_a_price(c.book_read(
            {"buys": [{"unit_price": 1, "quantity": 1}]})))
        self.assertFalse(c.carries_a_price(c.book_read({"buys": [], "sells": []})))
        self.assertTrue(c.carries_a_price(c.price_read(
            {"buys": {"unit_price": 1, "quantity": 1}})))
        self.assertFalse(c.carries_a_price(c.price_read({"buys": {}, "sells": {}})))
        self.assertFalse(c.carries_a_price(None))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
