"""The Drops tab: what it shows, what it counts, and what it never puts where.

Every word on it is the owner's, from his boards of 2026-09-13 and 2026-09-14.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass.blackbox import (Event, KIND_COIN, KIND_CURRENCY, KIND_DROP, KIND_MOVE,
                              KIND_PURCHASE, KIND_SALE, KIND_SPENT, KIND_USED)
from compass.drops import Verdict
from compass.screens import drops as screen
from compass.transactions import Transaction
from tests.compass_support import rows_of

DAY = "2026-09-14"
AT = "2026-09-14T06:00:00+00:00"

#: The two shapes of archive path, so the subline can be held to naming the one
#: actually in use.  His is the first of them.
NAS_COPY = r"\\192.168.1.88\NAZ\GW2BlackBox-rebuild\archives\DEDICATED-PC\archive.db"
LOCAL_COPY = r"C:\Users\Alvar\AppData\Local\BlackBoxArchive\archive.db"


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


def one_day(feed=None, day: str = DAY):
    return [(day, a_feed() if feed is None else feed)]


def a_sale(item_id: int = 100, quantity: int = 20, price: int = 522,
           when: str = "2026-09-14T09:30:00+00:00") -> Transaction:
    return Transaction(kind="history_sell", item_id=item_id, quantity=quantity,
                       unit_price=price, at=_dt.datetime.fromisoformat(when), source="api",
                       key="t1")


def a_purchase(item_id: int = 200, quantity: int = 3, price: int = 1000,
               when: str = "2026-09-14T08:00:00+00:00") -> Transaction:
    return Transaction(kind="history_buy", item_id=item_id, quantity=quantity,
                       unit_price=price, at=_dt.datetime.fromisoformat(when), source="api",
                       key="t2")


class Named:
    def __init__(self, name: str, rarity: str = "Exotic") -> None:
        self.name, self.rarity, self.icon = name, rarity, ""


class WhatItSaysTests(unittest.TestCase):
    def setUp(self) -> None:
        self.said = screen.build(one_day(), since=DAY, until=DAY, recorded_by_day={DAY: 6})

    def test_the_subline_is_the_owners_own(self) -> None:
        """His words of 23 September 20:4x, letter for letter (block 17, section 7)."""
        self.assertEqual(
            "everything you picked up and your trading-post trades, newest first: drops, what you "
            "sold, what you spent · Compass hears your drops the moment they land · everything "
            "from before the switch is Black Box's archive, kept for ever",
            self.said["subline"])

    def test_the_subline_is_the_same_whichever_copy_is_read(self) -> None:
        """Before block 17 the second half named the copy Black Box's rows came
        from; now Compass hears the drops itself and the archive is the past, so
        the words are one sentence whatever path is configured, live or not."""
        nas = screen.build(one_day(), since=DAY, until=DAY, archive_path=NAS_COPY)
        here = screen.build(one_day(), since=DAY, until=DAY, archive_path=LOCAL_COPY, live=True)
        self.assertEqual(self.said["subline"], nas["subline"])
        self.assertEqual(self.said["subline"], here["subline"])

    def test_the_filters_are_the_four_he_chose_in_his_order(self) -> None:
        self.assertEqual(["all", "drops", "sales and purchases", "coins and currencies"],
                         [f["key"] for f in self.said["filters"]])

    def test_the_columns_are_the_boards(self) -> None:
        # ...and, since block 17 (section 8), "magic find" last.
        self.assertEqual(["time", "", "what", "how many", "worth", "from", "who, where", "magic find"],
                         [c["label"] for c in self.said["columns"]])

    def test_a_row_says_who_and_where(self) -> None:
        row = rows_of(self.said)[0]
        self.assertEqual("Babyrasta · Bastion of the Penitent", row["who"])
        self.assertEqual("Exotic", row["rarity"])

    def test_a_currency_is_drawn_plain(self) -> None:
        coin = next(r for r in rows_of(self.said) if r["name"] == "Coin")
        self.assertTrue(coin["currency"])
        self.assertEqual("", coin["rarity"], "a currency has no rarity and no border")

    def test_the_four_controls_are_labelled_in_his_words(self) -> None:
        self.assertEqual("from", self.said["from_label"])
        self.assertEqual("to", self.said["to_label"])
        self.assertEqual("search the feed: an item's name", self.said["search_label"])
        self.assertEqual("worth at least", self.said["worth_label"])

    def test_both_dates_are_today_until_he_changes_them(self) -> None:
        now = _dt.datetime(2026, 9, 14, 12, 0).astimezone()
        said = screen.build(one_day(), now=now)
        self.assertEqual(said["since"], said["until"])
        self.assertEqual("today", said["range_words"])


class OurOwnTradesTests(unittest.TestCase):
    """Compass's record of the trading post, beside Black Box's of the game."""

    def rows(self, **kw):
        return screen.build(one_day([]), since=DAY, until=DAY,
                            trades=[screen.trade_row(a_sale(), Named("Mystic Coin")),
                                    screen.trade_row(a_purchase(), Named("Glob of Ectoplasm"))],
                            **kw)

    def test_a_sale_reads_as_the_owner_wrote_it(self) -> None:
        said = self.rows()
        sale = next(r for r in rows_of(said) if r["name"] == "Mystic Coin")
        self.assertEqual("sold 20 · 5s 22c each · 1g 04s 40c, 88s 74c after fees", sale["from"])

    def test_a_sales_net_is_its_gross_less_the_fixed_fees(self) -> None:
        """5% when it was listed and 10% when it sold, both off the whole sale."""
        from compass.graph.valuation import net_of_a_sale

        gross = 522 * 20
        self.assertEqual(gross - round(gross * 0.05) - round(gross * 0.10),
                         net_of_a_sale(522, 20))
        self.assertEqual(8874, net_of_a_sale(522, 20))

    def test_a_purchase_says_what_was_paid(self) -> None:
        bought = next(r for r in rows_of(self.rows()) if r["name"] == "Glob of Ectoplasm")
        self.assertEqual("bought 3 · 10s 00c each · 30s 00c paid", bought["from"])

    def test_a_delivery_box_pickup_reads_as_one(self) -> None:
        picked = Transaction(kind="manual", item_id=1, quantity=4, unit_price=None,
                             at=_dt.datetime.fromisoformat(AT), source="manual",
                             manual_kind="arrived", key="m1")
        row = screen.trade_row(picked, Named("Mystic Coin"))
        self.assertEqual("picked up out of the delivery box: 4", row["from"])
        self.assertEqual("recorded by hand", row["who"])

    def test_every_row_of_ours_is_marked_and_none_of_black_boxs_is(self) -> None:
        said = screen.build(one_day(), since=DAY, until=DAY,
                            trades=[screen.trade_row(a_sale(), Named("Mystic Coin"))])
        marked = [r for r in rows_of(said) if r["record"]]
        self.assertEqual(["Mystic Coin"], [r["name"] for r in marked])
        self.assertEqual("Compass's record", marked[0]["record"])
        for row in rows_of(said):
            if row["name"] != "Mystic Coin":
                self.assertEqual("", row["record"], "Black Box's rows carry no mark")

    def test_our_trades_are_under_all_and_under_sales(self) -> None:
        for which in (screen.ALL, screen.SALES):
            said = self.rows(which=which)
            self.assertEqual({"Mystic Coin", "Glob of Ectoplasm"},
                             {r["name"] for r in rows_of(said)}, which)
        self.assertEqual([], rows_of(self.rows(which=screen.DROPS)))

    def test_a_trade_on_a_day_black_box_recorded_nothing_still_shows(self) -> None:
        said = screen.build([], since=DAY, until=DAY,
                            trades=[screen.trade_row(a_sale(), Named("Mystic Coin"))])
        self.assertEqual(["Mystic Coin"], [r["name"] for r in rows_of(said)])


class TheFourControlsComposeTests(unittest.TestCase):
    def feed(self):
        return [("2026-09-14", a_feed()),
                ("2026-09-13", [(an_event(id=7, occurred_at="2026-09-13T06:00:00+00:00",
                                          name="Chak Infusion", classed="move"),
                                 Verdict(KIND_MOVE, says=screen.MOVED, confirmed=False))])]

    def test_the_count_equals_the_rows_shown(self) -> None:
        for which in screen.FILTERS:
            said = screen.build(self.feed(), since="2026-09-13", until="2026-09-14", which=which)
            self.assertIn(f"{said['shown']:,} shown", said["count"])
            self.assertEqual(said["shown"], len(rows_of(said)), which)

    def test_each_day_keeps_its_heading_and_its_counts(self) -> None:
        said = screen.build(self.feed(), since="2026-09-13", until="2026-09-14",
                            recorded_by_day={"2026-09-14": 6, "2026-09-13": 1})
        self.assertEqual(["2026-09-14", "2026-09-13"], [d["day"] for d in said["days"]])
        self.assertIn("Sunday 13 September · 1 recorded · 0 drops",
                      said["days"][1]["heading"])

    def test_a_day_with_rows_hidden_says_how_many_of_how_many(self) -> None:
        said = screen.build(one_day(), since=DAY, until=DAY, which=screen.DROPS,
                            recorded_by_day={DAY: 6})
        self.assertIn("1 of 6 recorded", said["days"][0]["heading"])

    def test_a_day_too_big_to_read_whole_says_how_much_of_it_was_read(self) -> None:
        """One day of Black Box's first import holds most of a million rows and
        the feed reads the newest few thousand. A heading reading "0 of 979,541"
        would be claiming a search nobody ran."""
        said = screen.build(one_day(), since=DAY, until=DAY,
                            recorded_by_day={DAY: 979541})
        self.assertIn("6 of the newest 6 read, out of 979,541 recorded that day",
                      said["days"][0]["heading"])

    def test_a_day_with_nothing_left_gets_no_heading(self) -> None:
        said = screen.build(self.feed(), since="2026-09-13", until="2026-09-14",
                            search="viper")
        self.assertEqual(["2026-09-14"], [d["day"] for d in said["days"]])

    def test_a_search_finds_an_item_across_the_range(self) -> None:
        said = screen.build(self.feed(), since="2026-09-13", until="2026-09-14",
                            search="chak infusion")
        self.assertEqual(["Chak Infusion"], [r["name"] for r in rows_of(said)])

    def test_a_searched_move_is_greyed_as_a_move_and_never_a_drop(self) -> None:
        """The one the owner asked for by name: 13 September's Chak Infusions
        moved between characters, and a search must not promote them."""
        said = screen.build(self.feed(), since="2026-09-13", until="2026-09-14",
                            search="Chak Infusion")
        found = rows_of(said)[0]
        self.assertTrue(found["moved"])
        self.assertEqual("not a drop · moved", found["from"])
        self.assertEqual(0, said["drops"])
        under_drops = screen.build(self.feed(), since="2026-09-13", until="2026-09-14",
                                   search="Chak Infusion", which=screen.DROPS)
        self.assertEqual([], rows_of(under_drops))

    def test_a_floor_on_worth_hides_what_is_under_it(self) -> None:
        # A row's worth is what the whole stack was worth: nine Spikes at
        # 8g 34s 52c each is 75g 10s 68c, and the dagger alone is 8g 34s 52c.
        said = screen.build(one_day(), since=DAY, until=DAY, at_least=100000)
        self.assertEqual(["Spike"], [r["name"] for r in rows_of(said)])
        said = screen.build(one_day(), since=DAY, until=DAY, at_least=80000)
        self.assertEqual({"Spike", "Viper's Abomination Dagger", "Half-Eaten Backpack",
                          "Queen Bee Infusion"}, {r["name"] for r in rows_of(said)})
        self.assertEqual([], rows_of(screen.build(one_day(), since=DAY, until=DAY,
                                                  at_least=99999999)))

    def test_a_thing_nobody_priced_never_clears_a_floor(self) -> None:
        """It is not worth nothing, so it is not worth "at least" anything."""
        said = screen.build(one_day(), since=DAY, until=DAY, at_least=1)
        self.assertNotIn("Karma", [r["name"] for r in rows_of(said)])

    def test_all_four_at_once(self) -> None:
        said = screen.build(self.feed(), since="2026-09-14", until="2026-09-14",
                            which=screen.DROPS, search="viper", at_least=80000)
        self.assertEqual(["Viper's Abomination Dagger"], [r["name"] for r in rows_of(said)])
        # A search's count line says what was searched and found (block 26, section 7).
        self.assertTrue(said["count"].startswith("1 row matches viper"), said["count"])

    def test_nothing_matching_is_said_rather_than_shown_empty(self) -> None:
        said = screen.build(one_day(), since=DAY, until=DAY, search="nothing like this")
        self.assertEqual("nothing in this range matches", said["empty"])


class FiftyThenTheFoldTests(unittest.TestCase):
    """His own 17 September: 274 drops in one day, all of them listed.  Every
    other list in Compass shows a few rows and folds the rest, and he asked for
    the same shape here (block 5, section 5)."""

    NOW = _dt.datetime(2026, 9, 14, 23, 0).astimezone()

    def many(self, how_many: int):                     # noqa: ANN201
        return [(an_event(id=n, name=f"Thing {n}"), Verdict(KIND_DROP, says="dropped"))
                for n in range(1, how_many + 1)]

    def test_a_day_of_674_shows_300_and_folds_the_rest(self) -> None:
        """Block 24, section 7: the newest 300, then "300 more" and how many are folded."""
        said = screen.build(one_day(self.many(674)), since=DAY, until=DAY, now=self.NOW)
        day = said["days"][0]
        self.assertEqual(300, day["at_first"])
        self.assertEqual(374, day["more"])
        self.assertEqual("300 more", day["more_words"])
        self.assertEqual("374 folded today", day["folded_words"])
        self.assertEqual(674, len(day["rows"]), "every row still travels: the fold opens in place")

    def test_another_day_says_folded_that_day(self) -> None:
        said = screen.build(one_day(self.many(674)), since=DAY, until=DAY,
                            now=_dt.datetime(2026, 9, 25, 23, 0).astimezone())
        self.assertEqual("374 folded that day", said["days"][0]["folded_words"])

    def test_the_last_press_says_how_many_are_left(self) -> None:
        self.assertEqual("108 more", screen.more_words(108))
        self.assertEqual("300 more", screen.more_words(5808))
        self.assertEqual("6,108 folded today", screen.folded_words(6108, is_today=True))
        said = screen.build(one_day(self.many(10)), since=DAY, until=DAY, now=self.NOW)
        self.assertEqual((300, "{count} more", "{folded} folded today", "{folded} folded that day", "use these dates"),
                         (said["fold_at"], said["more_word"], said["folded_today"], said["folded_that_day"],
                          said["use_these_dates"]))

    def test_and_the_heading_keeps_the_days_total(self) -> None:
        said = screen.build(one_day(self.many(274)), since=DAY, until=DAY, now=self.NOW)
        self.assertIn("274 recorded", said["days"][0]["heading"])
        self.assertIn("274 drops", said["days"][0]["heading"])
        self.assertIn("274 shown", said["count"])

    def test_a_day_with_fewer_than_300_has_no_fold_at_all(self) -> None:
        said = screen.build(one_day(self.many(12)), since=DAY, until=DAY, now=self.NOW)
        day = said["days"][0]
        self.assertEqual(12, day["at_first"])
        self.assertEqual(0, day["more"])
        self.assertEqual("", day["more_words"])

    def test_exactly_300_is_not_folded_either(self) -> None:
        day = screen.build(one_day(self.many(300)), since=DAY, until=DAY, now=self.NOW)["days"][0]
        self.assertEqual(300, day["at_first"])
        self.assertEqual(0, day["more"])

    def test_the_fold_counts_what_is_shown_not_what_was_recorded(self) -> None:
        """With a filter on, the fold is about the rows on the screen: 60 drops
        filtered down to 3 is three rows and no fold, whatever the day holds."""
        feed = self.many(60) + [(an_event(id=999, name="Spike", quantity=-9, rarity="Junk"),
                                 Verdict(KIND_SALE, says="sold to a vendor"))]
        said = screen.build(one_day(feed), since=DAY, until=DAY, which=screen.SALES, now=self.NOW)
        day = said["days"][0]
        self.assertEqual(1, day["shown"])
        self.assertEqual(0, day["more"])


class AnEmptyAnswerSaysSinceWhenTests(unittest.TestCase):
    """"Nothing in this range matches" never said whether nothing happened or
    nothing was recorded, which are different answers to his question."""

    def empty(self, since, until, **kw):
        return screen.build([], since=since, until=until,
                            black_box_from="2026-08-11", trades_from="2026-06-16", **kw)["empty"]

    def test_a_range_before_anything_was_recorded(self) -> None:
        self.assertEqual("Nothing recorded between 2020-01-01 and 2020-06-01. Black Box's "
                         "recording begins on 2026-08-11, and Compass's own trades on "
                         "2026-06-16.", self.empty("2020-01-01", "2020-06-01"))

    def test_a_range_that_has_not_happened_yet_says_so(self) -> None:
        said = self.empty("2027-01-01", "2027-06-01")
        self.assertTrue(said.endswith("That is after today."), said)

    def test_with_neither_record_read_it_says_that_rather_than_a_date(self) -> None:
        said = screen.build([], since="2020-01-01", until="2020-06-01")["empty"]
        self.assertIn("Black Box's archive is not being read here", said)
        self.assertIn("Compass has recorded no trades yet", said)

    def test_a_filter_that_matched_nothing_is_still_about_the_filter(self) -> None:
        """The range holds rows; the search is what emptied it."""
        said = screen.build(one_day(), since=DAY, until=DAY, search="nothing like this")["empty"]
        self.assertEqual("nothing in this range matches", said)

    def test_a_date_that_is_not_a_date_is_refused_in_the_count(self) -> None:
        said = screen.build(one_day(), since=DAY, until=DAY, bad_date="banana")["count"]
        self.assertIn("'banana' is not a date; showing today", said)

    def test_a_backwards_range_says_it_was_the_wrong_way_round(self) -> None:
        """It used to be swapped in silence, so the answer was about a range he
        never asked for."""
        said = screen.build(one_day(), since=DAY, until=DAY, swapped=True)["count"]
        self.assertIn("the dates were the wrong way round", said)


class WhatItNeverDoesTests(unittest.TestCase):
    def test_a_move_is_never_under_drops(self) -> None:
        said = screen.build(one_day(), since=DAY, until=DAY, which=screen.DROPS)
        self.assertFalse(any(r["moved"] for r in rows_of(said)))
        self.assertFalse(any(r["name"] == "Queen Bee Infusion" for r in rows_of(said)))

    def test_a_move_is_under_all_greyed_and_says_why(self) -> None:
        said = screen.build(one_day(), since=DAY, until=DAY, which=screen.ALL)
        moved = next(r for r in rows_of(said) if r["name"] == "Queen Bee Infusion")
        self.assertTrue(moved["moved"])
        self.assertEqual("not a drop · moved", said["moved_says"])

    def test_a_thing_nobody_priced_is_not_worth_nothing(self) -> None:
        said = screen.build(one_day(), since=DAY, until=DAY)
        karma = next(r for r in rows_of(said) if r["name"] == "Karma")
        self.assertIsNone(karma["worth"])
        # A wallet currency has no price by nature, which is not "not priced"
        # (block 14, section 3e); "not priced" stays for an item nothing prices.
        self.assertEqual("a wallet currency", karma["worth_text"])
        for row in rows_of(said):
            if row["worth"] is None and not row["currency"]:
                self.assertEqual("not priced", row["worth_text"], row["name"])
        for row in rows_of(said):
            if row["worth"] is not None:
                self.assertNotEqual(0, row["worth"], "nought is a price, not an absence")

    def test_a_thing_used_up_is_not_a_sale(self) -> None:
        """The container a drop came out of is the other half of that drop's own
        row; under "sales and purchases" it would be saying he sold it."""
        said = screen.build(one_day(), since=DAY, until=DAY, which=screen.SALES)
        self.assertEqual({"Spike", "Karma"}, {r["name"] for r in rows_of(said)})

    def test_with_no_archive_it_says_so_rather_than_showing_an_empty_list(self) -> None:
        said = screen.build([], since=DAY, until=DAY, present=False)
        self.assertIn("not being read on this computer", said["none"])

    def test_the_rows_it_does_have_are_kept_when_the_other_record_is_gone(self) -> None:
        """Black Box unreachable: the payload held thirteen of his own
        trading-post rows and the screen threw all thirteen away."""
        said = screen.build([], since=DAY, until=DAY, present=False,
                            trades=[screen.trade_row(a_sale(), Named("Mystic Coin"))])
        self.assertEqual(["Mystic Coin"], [r["name"] for r in rows_of(said)])
        self.assertIn("not being read on this computer", said["none"])
        self.assertEqual("", said["empty"], "there is something to show")

    def test_the_count_says_what_is_shown_and_what_is_missing(self) -> None:
        # Left to the real clock this passed on 14 September and failed on the
        # 15th, because the day it names stopped being today.  Which day it is
        # read on is part of what it says, so it is said here.
        now = _dt.datetime(2026, 9, 14, 12, 0).astimezone()
        said = screen.build([], since=DAY, until=DAY, present=False, now=now,
                            trades=[screen.trade_row(a_sale(), Named("Mystic Coin"))])
        self.assertEqual("1 shown today · 0 drops among them · Black Box's rows missing", said["count"])

    def test_with_both_records_read_the_count_says_nothing_is_missing(self) -> None:
        said = screen.build(one_day(), since=DAY, until=DAY)
        self.assertNotIn("missing", said["count"])


class TheHeaderSaysWhatItCountsTests(unittest.TestCase):
    """Block 6, section 3.2.  The tab said "274 drops" to him on 17 September while
    the archive held 2,284 drops of 5,506 events that day, and the two read like two
    different days.  274 was right for what it counted - the drops among the rows
    this tab read and the four controls let through - and the header now says so."""

    NOW = _dt.datetime(2026, 9, 17, 23, 0).astimezone()
    DAY_17 = "2026-09-17"

    def a_day_like_his(self, drops: int = 274, read: int = 5000, recorded: int = 5506):
        """His 17 September in shape: a day too big to read whole, most of whose
        rows are not drops."""
        feed = [(an_event(id=n, occurred_at=f"{self.DAY_17}T06:00:00+00:00", name=f"Thing {n}"),
                 Verdict(KIND_DROP, says="dropped")) for n in range(1, drops + 1)]
        feed += [(an_event(id=drops + n, occurred_at=f"{self.DAY_17}T06:00:00+00:00", name="Coin",
                           entity_kind="currency", entity_id=1, quantity=3, rarity="",
                           unit_price_copper=None), Verdict(KIND_COIN, says="out of a bag"))
                 for n in range(1, read - drops + 1)]
        return screen.build([(self.DAY_17, feed)], since=self.DAY_17, until=self.DAY_17,
                            now=self.NOW, recorded_by_day={self.DAY_17: recorded})

    def test_the_count_says_what_the_drops_are_of(self) -> None:
        said = self.a_day_like_his()
        self.assertEqual("5,000 shown today · 274 drops among them", said["count"])
        self.assertEqual(274, said["drops"])

    def test_the_day_heading_says_it_the_same_way(self) -> None:
        heading = self.a_day_like_his()["days"][0]["heading"]
        self.assertEqual("today · 5,000 of the newest 5,000 read, out of 5,506 recorded "
                         "that day · 274 drops among them", heading)
        # The two lines are about the same rows, and say so in the same words.
        self.assertIn("274 drops among them", self.a_day_like_his()["count"])

    def test_a_day_read_whole_still_says_the_days_drops(self) -> None:
        """Nothing was left out, so the drops are the day's drops and need no
        qualifier - "12 recorded · 12 drops"."""
        feed = [(an_event(id=n, occurred_at=f"{self.DAY_17}T06:00:00+00:00", name=f"Thing {n}"),
                 Verdict(KIND_DROP, says="dropped")) for n in range(1, 13)]
        said = screen.build([(self.DAY_17, feed)], since=self.DAY_17, until=self.DAY_17,
                            now=self.NOW, recorded_by_day={self.DAY_17: 12})
        self.assertEqual("today · 12 recorded · 12 drops", said["days"][0]["heading"])
        self.assertEqual("12 shown today · 12 drops among them", said["count"])

    def test_a_filter_narrows_what_the_drops_are_among(self) -> None:
        """With a search on, "among them" is the rows the search left, which is the
        whole point of saying what the number is of."""
        said = screen.build(one_day(), since=DAY, until=DAY, search="viper")
        self.assertEqual(1, said["shown"])
        self.assertEqual(1, said["drops"])
        # ...and the line says the search and what it found (block 26, section 7).
        self.assertTrue(said["count"].startswith("1 row matches viper"), said["count"])


class TheFoldLooksLikeEveryOtherFoldTests(unittest.TestCase):
    """The fold is a shared control, so it is drawn like the shared control.

    Left to the base rule it came out in the body's own colour with no padding,
    which is not what "224 more" looks like anywhere else in Compass.
    """

    STYLE = Path(__file__).resolve().parents[1] / "compass" / "web" / "app.css"

    def test_the_drops_fold_is_the_accent_colour_and_fills_the_row(self) -> None:
        style = self.STYLE.read_text(encoding="utf-8")
        self.assertIn("#drops .fold{", style, "the Drops tab styles its own fold")
        rule = style[style.index("#drops .fold{"):]
        rule = rule[:rule.index("}") + 1]
        self.assertIn("color:var(--accent)", rule)
        self.assertIn("cursor:pointer", rule)
        self.assertIn("width:100%", rule)

    def test_the_words_are_the_shared_words(self) -> None:
        self.assertEqual("224 more", screen.more_words(224))
        self.assertEqual("300 more", screen.more_words(1224), "one press opens 300 more")

    def test_the_page_opens_300_more_and_a_landing_drop_counts_inside_them(self) -> None:
        page = (Path(__file__).resolve().parent.parent / "compass" / "web" / "drops.js").read_text(encoding="utf-8")
        self.assertIn("state.shownOf[one.day] = first + d.fold_at;", page)
        self.assertNotIn("day.at_first += mine.length", page, "what lands never grows what is shown")
        self.assertIn('d.more_word.replace("{count}"', page)
        # The line moves on every view: the server writes it for the page's view (block 26, 7).
        self.assertIn("if (fresh.count && mine.length === fresh.rows.length) d.count = fresh.count;", page)

    def test_only_the_answer_to_the_newest_question_is_drawn(self) -> None:
        """Found by the block's own truths: moving "from" then "to" asked twice, and the
        slower, older answer landed last and was drawn.  An older answer is dropped now,
        and the tick box greys or frees the boxes at once."""
        page = (Path(__file__).resolve().parent.parent / "compass" / "web" / "drops.js").read_text(encoding="utf-8")
        self.assertIn("var mine = ++state.asked;", page)
        self.assertIn("if (mine !== state.asked) return state.data;", page)
        body = page[page.index('ticked.addEventListener("change"'):page.index("box.appendChild(tick);")]
        self.assertIn('p.el.classList.toggle("off", !state.useDates);', body)

    def test_the_tick_box_rules_the_dates(self) -> None:
        page = (Path(__file__).resolve().parent.parent / "compass" / "web" / "drops.js").read_text(encoding="utf-8")
        self.assertIn('if (state.useDates) q.push("dates=set");', page)
        self.assertIn('if (state.useDates && state.since) q.push("from="', page)
        # Greyed, never out of reach: a date picked ticks the box (block 26, section 7).
        self.assertIn('p.el.classList.toggle("off", !state.useDates);', page)
        self.assertIn('ticked.id = "use-these-dates";', page)
        self.assertIn("useDates: false", page, "off when the tab opens")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
