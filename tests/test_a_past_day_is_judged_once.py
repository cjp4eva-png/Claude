"""Block 32, section 2: a search of every recorded day answers in seconds (THE list item 175).

Every past day was judged again for each search - 8 to 16 s a day on his data, two thirds of it
judging - so a search of every day took 103 to 112 s for his 31 days and grew with each one.  A
past day's verdicts are kept now (``compass.judged``: <state>/drops/judged/<day>.judged) and
taken again while everything the day was judged by is as it was; the rows themselves are read
and priced fresh every time.  Anything different and the day is judged whole again.

Block 33, section 2: a past day's key ignores reads made after that day ended.  The puller lands
a read of what he holds every ten minutes, all day, in the UTC folder his local day runs into
until eight in the evening - and every one of them was named in the past day's key, so 27
September was judged whole again 8 times in three windows (17 to 29 s each) on the check of block
32.  A past day is now judged by the reads until it has settled - the second read five minutes
or more after its end (the day's last row judged as any other), the reads of gear to the pair's
minute after it, the ledger to its first read five minutes or more after the end - and named by
exactly those, off the folder and the file name.  A later read changes nothing of the day.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import shutil
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from compass import blackbox, drops, judged
from compass.blackbox import Event
from compass.drops import Holdings, TradingPost, Verdict, judged_by, read_day
from tests.compass_support import temp_root

DAY = "2026-09-17"


def row(n: int, item: int = 19721, quantity: int = 1, price: int | None = 1720, name: str = "Glob of Ectoplasm") -> Event:
    return Event(id=n, dedup_key=f"bb:{n}", occurred_at=f"{DAY}T18:01:{n:02d}.0150910+00:00", character="Roba Vieja",
                 entity_kind="item", entity_id=item, quantity=quantity, tradable=True,
                 unit_price_copper=price, price_basis="daily" if price else "", name=name)


class AnArchive:
    def __init__(self, rows: list[Event]) -> None:
        self.rows = rows

    def feed(self, *, day: str = "", limit: int = 500, **_: object) -> list[Event]:
        return list(self.rows)

    def item_types(self, ids):  # noqa: ANN001, ANN201
        return {}


class APrice:
    def __init__(self, sell: int, buy: int) -> None:
        self.sell_price, self.buy_price = sell, buy


#: A day settled as his are, as shifts from the day's end (the machine's zone sets the end,
#: never a written hour): a read before the end, one 11 s after it, then the two five minutes
#: or more after it - the second, at 20:18, is the moment the day settled (READS_BEFORE_GIVING_UP
#: reads GIVE_UP_AFTER_SECONDS after the end; his 28 September: 040011, 041009, 042018).
SETTLED = (dt.timedelta(minutes=-10), dt.timedelta(seconds=11), dt.timedelta(minutes=10, seconds=9),
           dt.timedelta(minutes=20, seconds=18))


def a_read(path: Path, when: dt.datetime, rows: list[dict], kind: str) -> Path:
    """One read as the recorder writes it: the header's moment, the rows, the trailer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as out:
        out.write(json.dumps({"_compass": {"kind": kind, "started_at": when.isoformat()}}) + "\n")
        for one in rows:
            out.write(json.dumps(one) + "\n")
        out.write(json.dumps({"_compass_end": {"records": len(rows), "problems": []}}) + "\n")
    return path


def bags_read(archive: Path, when: dt.datetime, held: int, tag: str = "x") -> Path:
    """A real read of the bags in the archive, named as the recorder names it (the UTC date's
    folder, HHMMSS-<run>): so many Globs of Ectoplasm."""
    return a_read(archive / "market" / "holdings" / f"{when:%Y-%m-%d}" / f"{when:%H%M%S}-{tag}.jsonl.gz", when,
                  [{"item_id": 19721, "count": held, "location": "bank"}], "holdings")


class TheKeeperTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.feed = [row(1), row(2, item=24295, name="Vial of Powerful Blood")]
        self.verdicts = [Verdict("drop", says="dropped"), Verdict("used", says="opened", folds=("a", "b"))]

    def keeper(self, marks: dict | None = None, prices: dict | None = None) -> judged.Keeper:
        return judged.Keeper(self.root / "judged", DAY, marks or {"code": "c", "holdings": [["x", 1, 2]]}, prices)

    def test_nothing_kept_is_judged(self) -> None:
        self.assertIsNone(self.keeper().take(self.feed))

    def test_kept_then_taken_the_same_verdicts_and_which_arrived_bound(self) -> None:
        bound = replace(self.feed[1], tradable=False)
        self.keeper().keep(self.feed, [(self.feed[0], self.verdicts[0]), (bound, self.verdicts[1])])
        taken = self.keeper().take(self.feed)
        self.assertEqual([(self.verdicts[0], False), (self.verdicts[1], True)], taken)
        self.assertEqual(("a", "b"), taken[1][0].folds)
        self.assertTrue((self.root / "judged" / f"{DAY}.judged").is_file())

    def test_the_file_holds_data_only(self) -> None:
        self.keeper().keep(self.feed, list(zip(self.feed, self.verdicts)))
        head, _, body = (self.root / "judged" / f"{DAY}.judged").read_bytes().partition(b"\n")
        import zlib

        self.assertEqual(2, json.loads(head)["rows"])
        self.assertEqual(["drop", "dropped", True, "", None, [], ""], json.loads(zlib.decompress(body))["verdicts"][0])

    def test_a_row_changed_judges_the_day_again(self) -> None:
        self.keeper().keep(self.feed, list(zip(self.feed, self.verdicts)))
        self.assertIsNone(self.keeper().take([self.feed[0], replace(self.feed[1], quantity=2)]))
        self.assertIsNone(self.keeper().take(self.feed[:1]))

    def test_a_row_added_judges_the_day_again(self) -> None:
        # A drop line of the day that reaches the record late (block 33, section 4): the day
        # has a row more, so its key is another and the day is judged whole again.
        self.keeper().keep(self.feed, list(zip(self.feed, self.verdicts)))
        self.assertIsNone(self.keeper().take(self.feed + [row(3)]))

    def test_a_rows_price_is_not_what_it_was_judged_by(self) -> None:
        # A row of Compass's own record is priced with today's prices: they go on the rows fresh.
        self.keeper().keep(self.feed, list(zip(self.feed, self.verdicts)))
        repriced = [replace(self.feed[0], unit_price_copper=1650, sell_copper=1700), self.feed[1]]
        self.assertIsNotNone(self.keeper().take(repriced))

    def test_anything_else_it_rests_on_changed_judges_it_again(self) -> None:
        self.keeper().keep(self.feed, list(zip(self.feed, self.verdicts)))
        self.assertIsNone(self.keeper({"code": "c", "holdings": [["x", 1, 3]]}).take(self.feed))
        self.assertIsNone(self.keeper({"code": "d", "holdings": [["x", 1, 2]]}).take(self.feed))

    def test_a_price_it_looked_at_moved_judges_it_again_one_it_did_not_does_not(self) -> None:
        prices = {19721: APrice(1800, 1720), 24295: APrice(300, 290)}
        keeper = self.keeper(prices=prices)
        watched = keeper.watching(prices)
        watched.get(19721)
        keeper.keep(self.feed, list(zip(self.feed, self.verdicts)))
        self.assertIsNotNone(self.keeper(prices={19721: APrice(1800, 1720), 24295: APrice(310, 280)}).take(self.feed))
        self.assertIsNone(self.keeper(prices={19721: APrice(1801, 1720), 24295: APrice(300, 290)}).take(self.feed))

    def test_no_prices_then_prices_judges_it_again(self) -> None:
        self.keeper(prices={}).keep(self.feed, list(zip(self.feed, self.verdicts)))
        self.assertIsNone(self.keeper(prices={19721: APrice(1800, 1720)}).take(self.feed))

    def test_a_broken_file_is_judged_again(self) -> None:
        self.keeper().keep(self.feed, list(zip(self.feed, self.verdicts)))
        path = self.root / "judged" / f"{DAY}.judged"
        path.write_bytes(path.read_bytes()[:-5])
        self.assertIsNone(self.keeper().take(self.feed))
        path.write_bytes(b"not json\n")
        self.assertIsNone(self.keeper().take(self.feed))

    def test_the_code_names_itself(self) -> None:
        self.assertRegex(judged.code_mark(), r"^[0-9a-f]{16}$")
        self.assertEqual(judged.code_mark(), judged.code_mark())


class ReadDayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.archive = AnArchive([row(1), row(2, item=24295, name="Vial of Powerful Blood")])

    def read(self, keeper: judged.Keeper | None, **kw):  # noqa: ANN003, ANN201
        return read_day(self.archive, self.root / "archive", day=DAY, trading_post=True, kept=keeper, **kw)

    def keeper(self) -> judged.Keeper:
        return judged.Keeper(self.root / "judged", DAY, {"code": "c"}, {})

    def test_judged_once_then_taken_the_same_without_judging_or_reading_the_reads(self) -> None:
        first, _ = self.read(self.keeper())
        with mock.patch.object(drops, "classify_all", side_effect=AssertionError("judged again")), \
                mock.patch.object(Holdings, "over", side_effect=AssertionError("read again")), \
                mock.patch.object(TradingPost, "over", side_effect=AssertionError("read again")):
            keeper = self.keeper()
            second, holdings = self.read(keeper)
        self.assertTrue(keeper.taken)
        self.assertEqual(first, second)
        self.assertEqual(0, holdings.reads)

    def test_the_rows_are_read_fresh_every_time(self) -> None:
        self.read(self.keeper())
        self.archive.rows = [replace(self.archive.rows[0], unit_price_copper=1500), self.archive.rows[1]]
        second, _ = self.read(self.keeper())
        self.assertEqual(1500, second[0][0].unit_price_copper)

    def test_cannot_sell_is_applied_to_the_taken_rows_too(self) -> None:
        self.read(self.keeper(), cannot_sell=lambda item: False)
        second, _ = self.read(self.keeper(), cannot_sell=lambda item: item == 19721)
        self.assertEqual(False, second[0][0].tradable)
        self.assertIsNone(second[0][0].unit_price_copper)

    def test_without_a_keeper_nothing_is_kept(self) -> None:
        self.read(None)
        self.assertFalse((self.root / "judged").exists())

    def named(self) -> judged.Keeper:
        """A keeper named as the window names one: by what the day is judged by (``judged_by``)."""
        return judged.Keeper(self.root / "judged", DAY, {"code": "c", **judged_by(self.root / "archive", DAY)}, {})

    def test_a_read_after_the_day_settled_takes_the_kept_verdicts(self) -> None:
        end = drops.day_end(DAY)
        for shift in SETTLED:
            bags_read(self.root / "archive", end + shift, 12)
        self.read(self.named())
        # The puller's next read, and every one after it: after the day settled.
        bags_read(self.root / "archive", end + dt.timedelta(minutes=30), 15)
        with mock.patch.object(drops, "classify_all", side_effect=AssertionError("judged again")):
            keeper = self.named()
            self.read(keeper)
        self.assertTrue(keeper.taken)


class JudgedByTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.archive = self.root / "archive"
        self.own = self.root / "state" / "own-reads" / "PC"          # a viewer's own reads (block 18, section 5)
        self.end = drops.day_end(DAY)

    def snapshot(self, kind: str, folder: str, name: str, body: str = "{}") -> Path:
        path = self.archive / "market" / kind / folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return path

    def at(self, **shift: int) -> dt.datetime:
        """A moment so far from the day's end."""
        return self.end + dt.timedelta(**shift)

    def read_at(self, kind: str, when: dt.datetime, tag: str = "x", body: str = "{}") -> Path:
        """A read of the archive's road, named as the recorder names it: the UTC date's folder, HHMMSS-<run>."""
        return self.snapshot(kind, f"{when:%Y-%m-%d}", f"{when:%H%M%S}-{tag}.jsonl", body)

    def own_read_at(self, kind: str, when: dt.datetime, tag: str = "x", body: str = "{}") -> Path:
        """The same read on this PC's own road."""
        path = self.own / kind / f"{when:%Y-%m-%d}" / f"{when:%H%M%S}-{tag}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return path

    def settled(self) -> None:
        for shift in SETTLED:
            self.read_at("holdings", self.end + shift)

    def key(self) -> dict:
        return judged_by(self.archive, DAY, own=self.own)

    def test_a_new_read_of_the_day_changes_it_a_read_of_a_later_day_does_not(self) -> None:
        self.snapshot("holdings", "2026-09-17", "a.jsonl")
        was = judged_by(self.archive, DAY)
        self.snapshot("holdings", "2026-09-20", "b.jsonl")
        self.snapshot("transactions", "2026-09-20", "b.jsonl")
        self.assertEqual(was, judged_by(self.archive, DAY))
        self.snapshot("holdings", "2026-09-18", "c.jsonl")         # his 17th runs to 04:00 UTC on the 18th
        self.assertNotEqual(was, judged_by(self.archive, DAY))

    def test_a_read_rewritten_changes_it(self) -> None:
        self.snapshot("holdings", "2026-09-17", "a.jsonl")         # no reads of holdings: none of the account either
        path = self.snapshot("account", "2026-09-17", "a.jsonl")
        was = judged_by(self.archive, DAY)
        path.write_text('{"more": 1}', encoding="utf-8")
        self.assertNotEqual(was, judged_by(self.archive, DAY))

    def test_the_ledger_around_the_day_counts_the_day_before_too(self) -> None:
        was = judged_by(self.archive, DAY)
        self.snapshot("transactions", "2026-09-16", "a.jsonl")
        self.assertNotEqual(was, judged_by(self.archive, DAY))

    def test_asked_after_the_days_end_is_all_one_to_the_day(self) -> None:
        end = drops.day_end(DAY)
        later = judged_by(self.archive, DAY, asked_at=end + dt.timedelta(hours=1))
        much_later = judged_by(self.archive, DAY, asked_at=end + dt.timedelta(days=9))
        self.assertEqual(later, much_later)
        self.assertEqual("after the day", later["asked"])
        within = judged_by(self.archive, DAY, asked_at=end - dt.timedelta(hours=1))
        self.assertNotEqual(later, within)

    def test_his_fills_up_to_the_days_end_count_later_ones_do_not(self) -> None:
        end = drops.day_end(DAY)
        history = {19721: [(end - dt.timedelta(hours=2), 1700)]}
        was = drops._fills_until(history, end)
        later = {19721: [(end - dt.timedelta(hours=2), 1700), (end + dt.timedelta(hours=1), 1800)]}
        self.assertEqual(was, drops._fills_until(later, end))
        sooner = {19721: [(end - dt.timedelta(hours=2), 1700), (end - dt.timedelta(minutes=1), 1800)]}
        self.assertNotEqual(was, drops._fills_until(sooner, end))
        other = {24295: [(end - dt.timedelta(hours=2), 1700)]}
        self.assertNotEqual(was, drops._fills_until(other, end))

    def test_the_days_end_is_his_midnight(self) -> None:
        self.assertEqual(dt.datetime(2026, 9, 18).astimezone(dt.timezone.utc), drops.day_end(DAY))

    # ---- block 33, section 2: the reads until the day has settled, and no later one ----

    def test_a_holdings_read_after_the_day_settled_changes_nothing(self) -> None:
        self.settled()
        was = self.key()
        self.read_at("holdings", self.at(minutes=30))                 # the puller's next read
        self.assertEqual(was, self.key())

    def test_a_holdings_read_inside_the_day_changes_it(self) -> None:
        self.settled()
        was = self.key()
        self.read_at("holdings", self.at(hours=-1))
        inside = self.key()
        self.assertNotEqual(was, inside)
        self.read_at("holdings", self.end, tag="end")                 # "at or before": the end itself is the day's
        self.assertNotEqual(inside, self.key())

    def test_the_reads_until_the_second_five_minutes_after_the_end_count(self) -> None:
        self.read_at("holdings", self.at(minutes=-10))
        self.read_at("holdings", self.at(seconds=11))
        was = self.key()
        self.read_at("holdings", self.at(minutes=10, seconds=9))      # the first read five minutes or more after
        first = self.key()
        self.assertNotEqual(was, first)
        self.read_at("holdings", self.at(minutes=20, seconds=18))     # the second: the day has settled
        second = self.key()
        self.assertNotEqual(first, second)
        self.read_at("holdings", self.at(minutes=30))
        self.assertEqual(second, self.key())

    def test_before_the_day_settles_every_later_read_counts(self) -> None:
        self.read_at("holdings", self.at(minutes=-10))
        self.read_at("holdings", self.at(seconds=11))
        was = self.key()
        self.read_at("holdings", self.at(minutes=3))
        self.assertNotEqual(was, self.key())

    def test_a_read_landing_late_inside_the_window_still_counts(self) -> None:
        self.settled()
        was = self.key()
        self.read_at("holdings", self.at(minutes=3))                  # landed late (the copy from the NAS), named inside
        self.assertNotEqual(was, self.key())

    def test_gear_counts_up_to_a_minute_after_the_last_counted_read(self) -> None:
        self.settled()
        was = self.key()
        self.read_at("account", self.at(minutes=20, seconds=18), tag="twin")     # the settling read's own gear half
        twin = self.key()
        self.assertNotEqual(was, twin)
        self.read_at("account", self.at(minutes=21, seconds=18), tag="pair")     # the pair's minute after it, exactly
        minute = self.key()
        self.assertNotEqual(twin, minute)
        self.read_at("account", self.at(minutes=21, seconds=19))                 # one second past it
        self.assertEqual(minute, self.key())

    def test_with_no_settled_read_of_the_bags_every_read_of_gear_counts(self) -> None:
        self.read_at("holdings", self.at(minutes=-10))
        self.read_at("holdings", self.at(seconds=11))
        was = self.key()
        self.read_at("account", self.at(hours=9))
        self.assertNotEqual(was, self.key())

    def test_a_gear_read_with_no_gear_rows_is_only_a_name(self) -> None:
        # His 2026-09-28/040900-57e343d7: an "account"-job read inside the window with no worn rows.
        for shift in SETTLED:
            bags_read(self.archive, self.end + shift, 12)
        was = self.key()
        when = self.at(minutes=9)
        a_read(self.archive / "market" / "account" / f"{when:%Y-%m-%d}" / f"{when:%H%M%S}-x.jsonl.gz", when,
               [{"kind": "wallet", "id": 1, "value": 5}], "account")
        self.assertNotEqual(was, self.key())
        held = Holdings.over(self.archive, [DAY])
        self.assertEqual(4, held.reads)
        self.assertEqual([], held.gear_times)

    def test_the_ledgers_first_read_five_minutes_after_the_end_counts_later_ones_do_not(self) -> None:
        self.read_at("transactions", self.at(minutes=-30))
        was = self.key()
        self.read_at("transactions", self.at(minutes=1))
        soon = self.key()
        self.assertNotEqual(was, soon)
        self.read_at("transactions", self.at(minutes=6))              # the first five minutes or more after: settled
        settled = self.key()
        self.assertNotEqual(soon, settled)
        self.read_at("transactions", self.at(minutes=30))
        self.assertEqual(settled, self.key())

    def test_before_the_ledger_settles_every_later_read_counts(self) -> None:
        self.read_at("transactions", self.at(minutes=1))
        was = self.key()
        self.read_at("transactions", self.at(minutes=2))
        self.assertNotEqual(was, self.key())

    def test_a_viewers_own_reads_settle_the_day_too(self) -> None:
        self.read_at("holdings", self.at(minutes=-10))
        self.read_at("holdings", self.at(seconds=11))
        self.own_read_at("holdings", self.at(minutes=6))
        self.own_read_at("holdings", self.at(minutes=12))             # the second five minutes or more after, by both roads together
        was = self.key()
        self.read_at("holdings", self.at(minutes=30))
        self.own_read_at("holdings", self.at(minutes=30))
        self.assertEqual(was, self.key())
        self.own_read_at("holdings", self.at(minutes=3))
        self.assertNotEqual(was, self.key())

    def test_a_read_with_no_time_in_its_name_counts_as_the_days(self) -> None:
        self.settled()
        was = self.key()
        self.snapshot("holdings", f"{self.at(hours=9):%Y-%m-%d}", "a.jsonl")     # the next UTC date's folder
        self.assertNotEqual(was, self.key())

    def test_a_one_shot_iterable_of_days_is_bounded_the_same(self) -> None:
        self.settled()
        self.read_at("holdings", self.at(minutes=30))
        self.read_at("transactions", self.at(minutes=6))
        self.read_at("transactions", self.at(minutes=30))
        files, gear = Holdings.files_over(self.archive, [DAY])
        self.assertEqual(4, len(files))
        self.assertEqual((files, gear), Holdings.files_over(self.archive, iter([DAY])))
        ledger = TradingPost.files_over(self.archive, [DAY])
        self.assertEqual(1, len(ledger))
        self.assertEqual(ledger, TradingPost.files_over(self.archive, iter([DAY])))

    def test_the_reader_takes_exactly_the_reads_the_key_names(self) -> None:
        for shift in SETTLED:
            bags_read(self.archive, self.end + shift, 12)
        bags_read(self.archive, self.at(minutes=30), 15)
        files, _ = Holdings.files_over(self.archive, [DAY])
        held = Holdings.over(self.archive, [DAY])
        self.assertEqual(4, len(files))
        self.assertEqual(len(files), held.reads)
        self.assertNotIn(self.at(minutes=30), held.times)
        for shift in (dt.timedelta(minutes=-30), dt.timedelta(minutes=6), dt.timedelta(minutes=30)):
            when = self.end + shift
            a_read(self.archive / "market" / "transactions" / f"{when:%Y-%m-%d}" / f"{when:%H%M%S}-x.jsonl.gz",
                   when, [], "transactions")
        self.assertEqual(2, len(TradingPost.files_over(self.archive, [DAY])))
        # The newest read the ledger took is the settling read, not the one after it.
        self.assertEqual(self.at(minutes=6), TradingPost.over(self.archive, [DAY]).asked_at)

    def test_a_rise_a_day_later_no_longer_confirms_a_drop_of_the_days_last_minutes(self) -> None:
        for shift in SETTLED:
            bags_read(self.archive, self.end + shift, 12)
        bags_read(self.archive, self.at(hours=9), 15)                 # more of it, the next morning
        drop = replace(row(1), occurred_at=self.at(minutes=-2).isoformat())
        verdict = drops.classify(drop, holdings=Holdings.over(self.archive, [DAY]))
        self.assertFalse(verdict.confirmed)
        self.assertEqual(drops.NOT_IN_THE_READS.format(when=drop.local_time()), verdict.waiting)

    def test_a_rise_within_the_settling_reads_confirms_it(self) -> None:
        for shift, held in zip(SETTLED, (12, 12, 13, 13)):
            bags_read(self.archive, self.end + shift, held)
        drop = replace(row(1), occurred_at=self.at(minutes=-2).isoformat())
        self.assertTrue(drops.classify(drop, holdings=Holdings.over(self.archive, [DAY])).confirmed)

    def test_todays_reads_are_all_taken(self) -> None:
        now = dt.datetime.now(tz=dt.timezone.utc).replace(microsecond=0)
        bags_read(self.archive, now - dt.timedelta(minutes=5), 12)
        bags_read(self.archive, now, 12)
        self.assertEqual(2, Holdings.over(self.archive, [blackbox.today()]).reads)


class ThePricesLookedAtTests(unittest.TestCase):
    """The prices a thing alone in its message may have been bought at are looked up only
    where a payment or the delivery box can use them - the same verdicts, fewer prices to
    check a kept day against (his 17 September: 176 things looked up, before)."""

    def test_a_thing_alone_with_no_payment_and_no_box_looks_up_no_price(self) -> None:
        post = TradingPost(prices={19721: APrice(1800, 1720)})
        with mock.patch.object(TradingPost, "known_prices", side_effect=AssertionError("looked up")):
            post.settle([row(1)])
        self.assertEqual({}, post.matched)

    def test_in_the_delivery_box_it_is_looked_up_and_priced_as_before(self) -> None:
        at = row(5).at()
        post = TradingPost(deliveries=[(at - dt.timedelta(minutes=1), {19721: 1}, 0)],
                           prices={19721: APrice(1800, 1720)})
        seen: dict = {}
        post.prices = judged.Watched(post.prices, seen)
        post.settle([row(5)])
        self.assertEqual(("box", 1800), post.matched[drops._key(row(5))])
        self.assertEqual({19721: [1800, 1720]}, seen)


if __name__ == "__main__":
    unittest.main()
