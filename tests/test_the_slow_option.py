"""The slow option, in the same table (block 15, section 3; list item 97).

His decisions of 22 and 23 September: not a second list - "Worth flipping now"
gets a choice, fast flips / slow flips; the slow option counts movement over the
last 7 days, asks no minimum sold, filled or depth, keeps the guard that the
listing is at most three times the buy order, shows what sold and what was
filled over the week on every row, and lists only what the fast test leaves out.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import flips
from compass.moves import Moved
from compass.screens import market as screen
from tests.compass_support import temp_root

NOW = _dt.datetime(2026, 9, 23, 13, 9, tzinfo=_dt.timezone.utc)


class Moves:
    def __init__(self, moved=None, counting: str = "") -> None:
        self.moved, self.counting = dict(moved or {}), counting

    def moved_over(self, since, until):
        return dict(self.moved)

    def counting_words(self) -> str:
        return self.counting


def a_prices_file(folder: Path, rows: dict[int, tuple[int | None, int | None, int, int]]) -> Path:
    """A 5-minute prices sweep: best buy, best sell, wanted, listed per item."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "130458-146b0a8d.jsonl.gz"
    lines = [json.dumps({"_compass": {"kind": "prices", "started_at": NOW.isoformat()}})]
    for item_id, (buy, sell, demand, supply) in rows.items():
        lines.append(json.dumps({"id": item_id,
                                 "buys": {"unit_price": buy or 0, "quantity": demand if buy else 0},
                                 "sells": {"unit_price": sell or 0, "quantity": supply if sell else 0}}))
    lines.append(json.dumps({"_compass_end": {"complete": True}}))
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return path


def a_books_file(folder: Path, rows: dict[int, tuple[list, list]]) -> Path:
    """An hourly full book: (buys, sells) as (price, quantity) levels per item."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "123051-122c0847.jsonl.gz"
    lines = [json.dumps({"_compass": {"kind": "listings", "started_at": NOW.isoformat()}})]
    for item_id, (buys, sells) in rows.items():
        lines.append(json.dumps({"id": item_id,
                                 "buys": [{"listings": 1, "unit_price": p, "quantity": q} for p, q in buys],
                                 "sells": [{"listings": 1, "unit_price": p, "quantity": q} for p, q in sells]}))
    lines.append(json.dumps({"_compass_end": {"complete": True}}))
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return path


class TheSlowGateTests(unittest.TestCase):
    def test_both_prices_a_gain_and_inside_three_times(self) -> None:
        self.assertEqual((True, 101, 199, flips.gain_of(101, 199)), flips.slow_prices_pass(100, 200))
        self.assertFalse(flips.slow_prices_pass(None, 200)[0])
        self.assertFalse(flips.slow_prices_pass(100, 102)[0], "no gain after the fees")
        self.assertFalse(flips.slow_prices_pass(100, 301)[0], "over three times the buy order")
        self.assertTrue(flips.slow_prices_pass(100, 300)[0], "exactly three times still passes")

    def test_no_silver_floor_and_no_tenth(self) -> None:
        # 6s 24c of gain on 1g is a silver but not a tenth: the fast gate refuses it, the slow one does not.
        self.assertFalse(flips.prices_pass(10000, 12500)[0])
        self.assertTrue(flips.slow_prices_pass(10000, 12500)[0])
        self.assertEqual(623, flips.slow_prices_pass(10000, 12500)[3])


class TheSlowListTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.prices = a_prices_file(self.root / "prices" / "2026-09-23", {
            1: (100, 200, 500, 900),        # on the fast list: left out
            2: (100, 200, 5, 9),            # a slow one, moved a little
            3: (1000, 3000, 1, 1),          # a slow one, exactly three times, nothing moved: could 0, still a row
            4: (100, 400, 50, 50),          # over three times: not a slow one
            5: (100, 200, 0, 0),            # no buy orders at all: not priced on that side
            6: (None, 200, 0, 50),          # no buy side
        })
        self.books = a_books_file(self.root / "listings" / "2026-09-23", {
            1: ([(100, 500)], [(200, 900)]),
            2: ([(100, 5), (60, 100)], [(200, 9)]),
            3: ([(1000, 1)], [(3000, 1)]),
            4: ([(100, 50)], [(400, 50)]),
        })
        self.items = {2: SimpleNamespace(name="Chak Infusion", icon="i2", rarity="Legendary"),
                      3: SimpleNamespace(name="Preserved Queen Bee", icon="i3", rarity="Exotic")}

    def find(self, moved, fast_ids=(1,), counting: str = ""):
        return flips.find_slow(archive_dir=self.root, moves=Moves(moved, counting), reference_dir=self.root,
                               items=self.items, now=NOW, fast_ids=fast_ids,
                               prices_file=self.prices, books_file=self.books)

    def test_only_what_the_fast_test_leaves_out_with_the_weeks_counts(self) -> None:
        rows, looked = self.find({2: Moved(sold=2, filled=3), 1: Moved(sold=500, filled=600)})
        self.assertEqual([2, 3], [r.item_id for r in rows])
        self.assertEqual(3, looked["with_gain"], "items 1, 2 and 3 make a gain inside three times")
        self.assertEqual(2, looked["slow"])
        chak = rows[0]
        self.assertTrue(chak.slow)
        self.assertEqual((2, 3), (chak.sold, chak.filled))
        self.assertEqual(2, chak.could, "the smallest of the near-top depth (5, 9) and the week (2, 3)")
        self.assertEqual(101 * 2, chak.tied_up)
        self.assertEqual("Chak Infusion", chak.name)

    def test_a_row_that_moved_nothing_stays_with_could_nought(self) -> None:
        rows, _ = self.find({})
        bee = [r for r in rows if r.item_id == 3][0]
        self.assertEqual((0, 0, 0, 0), (bee.sold, bee.filled, bee.could, bee.tied_up))

    def test_compass_order_is_each_times_could_then_each(self) -> None:
        each = {r.item_id: r.each for r in self.find({})[0]}
        self.assertLess(each[2], each[3], "3 makes more each: 1,001 -> 2,999 against 101 -> 199")
        # Nothing moved: both could do 0, so by what they would make each.
        self.assertEqual([3, 2], [r.item_id for r in self.find({})[0]])
        # 2 could do 5 and 3 could do 1: 5 x 68 against 1 x 1,548.
        rows, _ = self.find({2: Moved(sold=5, filled=5), 3: Moved(sold=1, filled=1)})
        self.assertEqual([3, 2], [r.item_id for r in rows])
        self.assertEqual([each[3] * 1, each[2] * 5], [r.rank for r in rows])
        # 2 could do 5 and 3 nothing: 340 against 0.
        rows, _ = self.find({2: Moved(sold=5, filled=5)})
        self.assertEqual([2, 3], [r.item_id for r in rows])

    def test_while_the_fold_cannot_count_the_list_is_the_sentence(self) -> None:
        rows, looked = self.find({}, counting="counting the week's books, 40 of 166 done")
        self.assertEqual([], rows)
        self.assertEqual("counting the week's books, 40 of 166 done", looked["counting"])
        box = screen.slow_box([], looked)
        self.assertEqual("counting the week's books, 40 of 166 done", box["empty"])

    def test_the_window_is_the_week(self) -> None:
        _, looked = self.find({})
        self.assertEqual(168.0, looked["hours"])
        self.assertEqual((NOW - _dt.timedelta(days=7)).isoformat(), looked["since"])


class TheRowsWordsTests(unittest.TestCase):
    def flip(self, **over) -> SimpleNamespace:
        said = dict(item_id=81616, name="Chak Infusion", icon="", rarity="legendary", buy_at=35163205,
                    sell_at=62989998, each=18378295, percent=0.5227, a_day=2.0, filled_a_day=3.0, could=1,
                    tied_up=35163205, book_at="2026-09-23T12:30:51+00:00", still_passes=True, sold=2, filled=3,
                    slow=True)
        said.update(over)
        return SimpleNamespace(**said)

    def test_the_seven_columns_in_the_pictures_words(self) -> None:
        self.assertEqual(["item", "buy at", "sell at", "you would make, each", "how many a week", "you could do",
                          "money tied up", ""], [label for _, label in screen.SLOW_COLUMNS])

    def test_a_slow_row_shows_what_sold_and_what_was_filled(self) -> None:
        row = screen.slow_row(self.flip(), NOW)
        self.assertEqual("sold 2 · filled 3", row["aweek"])
        self.assertEqual((2, 3, 2), (row["sold_n"], row["filled_n"], row["aweek_n"]))
        self.assertEqual("1", row["could"])
        self.assertEqual(35163205, row["tied"])
        self.assertTrue(row["slow"])
        self.assertEqual("sold 1,234 · filled 5,678", screen.slow_row(self.flip(sold=1234, filled=5678))["aweek"])

    def test_the_box_the_line_and_the_footnote(self) -> None:
        rows = [screen.slow_row(self.flip(item_id=n)) for n in range(1, 13)]
        box = screen.slow_box(rows, {"priced": 27997, "slow": 12337, "since": "a", "until": "b"})
        self.assertEqual("slow", box["key"])
        self.assertEqual(2, box["more"])
        self.assertEqual("2 more that pass the same test · show", box["more_words"])
        self.assertEqual("{count} slow flips today, none of them on the fast list", box["controls"]["slow_passed"])
        self.assertEqual("how many a week: sold and buy orders filled, counted level by level from the recorder's "
                         "hourly books over the last 7 days · you could do: the smallest of the buy orders, the "
                         "listings and the week's movement · 12,337 slow ones today out of 27,997 priced", box["note"])
        self.assertEqual(("show", "fast flips", "slow flips"),
                         (box["controls"]["show"], box["controls"]["fast"], box["controls"]["slow"]))

    def test_the_fast_box_carries_the_choice_words_too(self) -> None:
        box = screen.flips_box([], {"priced": 1, "passed": 0})
        self.assertEqual(("show", "fast flips", "slow flips"),
                         (box["controls"]["show"], box["controls"]["fast"], box["controls"]["slow"]))
        self.assertTrue(box["note"].startswith("how many a day: sold, from the recorder's last 24 hours"))


class CheckNowOnASlowRowTests(unittest.TestCase):
    def test_the_movement_is_not_measured_again_and_no_floor_is_asked(self) -> None:
        flip = flips.Flip(item_id=81616, name="Chak Infusion", buy_at=100, sell_at=200, each=70, percent=0.7,
                          could=1, tied_up=100, sold=2, filled=3, slow=True)
        price = SimpleNamespace(buy_price=110, sell_price=210)
        book = SimpleNamespace(buys=[SimpleNamespace(unit_price=110, quantity=1)],
                               sells=[SimpleNamespace(unit_price=210, quantity=1)], observed_at="2026-09-23T13:20:00+00:00")
        fresh = flips.again(flip, price, book)
        self.assertTrue(fresh.slow)
        self.assertEqual((2, 3), (fresh.sold, fresh.filled), "the week is not measured again")
        self.assertEqual((111, 209), (fresh.buy_at, fresh.sell_at))
        self.assertEqual(1, fresh.could)
        self.assertTrue(fresh.still_passes, "one unit each side, no floor asked")
        gone = flips.again(flip, SimpleNamespace(buy_price=100, sell_price=301), book)
        self.assertFalse(gone.still_passes, "over three times the buy order now")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
