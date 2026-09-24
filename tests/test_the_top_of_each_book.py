"""The top of each book only (block 18, section 2; THE list item 105).

The recorder keeps each side of a book to its best market.book_levels levels,
sorted by itself, and says what lay deeper; the totals and the level counts
read as the whole book's did; a walk that reaches the recorded edge with units
still to place says "the book is recorded to its top {N} levels; {q} more units
are listed deeper" where each of the four screens shows its walk - never when
nothing was cut; the fold cuts both books of a pair, so the one pair that spans
the change counts nothing from the cut alone; and `check` holds the books to it.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
import random
import unittest
from pathlib import Path
from unittest import mock

from gw2api.testing import bulk_echo

from compass import booktop
from compass.archive import PART_SUFFIX, SnapshotWriter, iter_snapshot
from compass.booktop import cut_row
from compass.conditions import DEPTH, Watch, book_read, decide
from compass.flips import Sides, cut_short, read_books, sides_of
from compass.graph import Graph
from compass.graph.model import BEYOND_WORDS, Beyond, Book, Tier
from compass.moves import MovesFolder, MovesStore, fold_pair
from compass.projects.plan import past_the_recorded_top, why_not_priced
from compass.screens.market import flip_row
from tests.compass_support import temp_root
from tests.test_graph import build_world
from tests.test_market import MarketBase

N_SAYS = "the book is recorded to its top {n} levels; {q} more units are listed deeper"


def tiers(*pairs: tuple[int, int]) -> list[dict]:
    return [{"unit_price": p, "quantity": q, "listings": 1} for p, q in pairs]


def recut(path: Path, levels: int) -> Path:
    """The same book file written again by the recorder's writer, cut."""
    header, rows, trailer = iter_snapshot(path)
    rows = list(rows)
    path.unlink()
    writer = SnapshotWriter(path.with_name(path.name[: -len(".jsonl.gz")] + PART_SUFFIX), compress=True)
    writer.write_header({**header, "book_levels": levels})
    writer.write_rows(cut_row(dict(row), levels) for row in rows)
    return writer.finish(dict(trailer))


class TheCutTests(unittest.TestCase):
    def test_each_side_is_sorted_best_first_never_in_the_apis_order(self) -> None:
        row = {"id": 1, "buys": tiers((250, 2), (300, 1), (200, 3)), "sells": tiers((450, 4), (400, 5), (500, 6))}
        cut_row(row, 2)
        self.assertEqual([300, 250], [t["unit_price"] for t in row["buys"]])
        self.assertEqual([400, 450], [t["unit_price"] for t in row["sells"]])
        self.assertEqual({"levels": 1, "quantity": 3}, row["buys_beyond"])
        self.assertEqual({"levels": 1, "quantity": 6}, row["sells_beyond"])

    def test_a_book_within_its_levels_says_nought_and_nought(self) -> None:
        row = cut_row({"id": 1, "buys": tiers((300, 1)), "sells": []}, 5)
        self.assertEqual({"levels": 0, "quantity": 0}, row["buys_beyond"])
        self.assertEqual({"levels": 0, "quantity": 0}, row["sells_beyond"])

    def test_no_levels_set_leaves_the_book_whole(self) -> None:
        for levels in (None, 0):
            row = {"id": 1, "buys": tiers((250, 2), (300, 1)), "sells": tiers((450, 4))}
            whole = json.loads(json.dumps(row))
            self.assertEqual(whole, cut_row(row, levels))

    def test_the_whole_book_order_is_the_loaders_order(self) -> None:
        """The same sort the Book has always had: highest buy first, lowest sell first."""
        found = [(p, q) for p, q in ((random.randint(1, 500), random.randint(1, 9)) for _ in range(300))]
        row = cut_row({"id": 1, "buys": tiers(*found), "sells": tiers(*found)}, 300)
        self.assertEqual(sorted((t["unit_price"] for t in row["buys"]), reverse=True),
                         [t["unit_price"] for t in row["buys"]])
        self.assertEqual(sorted(t["unit_price"] for t in row["sells"]), [t["unit_price"] for t in row["sells"]])


class TheRecorderCutsTests(MarketBase):
    def a_book(self, i: int) -> dict:
        return {"id": i, "buys": tiers((10 * i - 3, 5), (10 * i, 40), (10 * i - 1, 7), (10 * i - 4, 2), (10 * i - 2, 9)),
                "sells": tiers((12 * i + 2, 4), (12 * i, 25), (12 * i + 3, 1), (12 * i + 1, 8))}

    def recorder_with(self, levels):  # noqa: ANN001, ANN201
        recorder = self.recorder()
        recorder.settings = dataclasses.replace(
            recorder.settings, market=dataclasses.replace(recorder.settings.market, book_levels=levels))
        return recorder

    def test_the_full_book_is_written_to_its_top_levels_with_what_lay_deeper(self) -> None:
        self.transport.handle("/v2/commerce/listings?ids=", bulk_echo({i: self.a_book(i) for i in self.tradable}),
                              instead=True)
        recorder = self.recorder_with(2)
        seen: list[int] = []
        mark = recorder._book_mark
        with mock.patch.object(recorder, "_book_mark", side_effect=lambda row: seen.append(len(row["buys"])) or mark(row)):
            run = recorder.run_job(recorder.jobs["listings"])
        self.assertTrue(run.ok, run.error)
        header, rows, _ = iter_snapshot(self.snapshots("listings")[-1])
        rows = list(rows)
        self.assertEqual(2, header["book_levels"])
        self.assertEqual(len(self.tradable), len(rows))
        first = next(r for r in rows if r["id"] == 3)
        self.assertEqual([30, 29], [t["unit_price"] for t in first["buys"]])
        self.assertEqual([36, 37], [t["unit_price"] for t in first["sells"]])
        self.assertEqual({"levels": 3, "quantity": 5 + 2 + 9}, first["buys_beyond"])
        self.assertEqual({"levels": 2, "quantity": 4 + 1}, first["sells_beyond"])
        self.assertTrue(seen and set(seen) == {5}, "the book pace compares the whole book, before the cut")

    def test_with_no_levels_set_the_book_is_written_whole_as_before(self) -> None:
        self.transport.handle("/v2/commerce/listings?ids=", bulk_echo({i: self.a_book(i) for i in self.tradable}),
                              instead=True)
        recorder = self.recorder_with(None)
        self.assertTrue(recorder.run_job(recorder.jobs["listings"]).ok)
        header, rows, _ = iter_snapshot(self.snapshots("listings")[-1])
        rows = list(rows)
        self.assertNotIn("book_levels", header)
        self.assertEqual(5, len(rows[0]["buys"]))
        self.assertNotIn("buys_beyond", rows[0])

    def test_prices_are_never_cut(self) -> None:
        recorder = self.recorder_with(2)
        self.assertTrue(recorder.run_job(recorder.jobs["prices"]).ok)
        header, _, _ = iter_snapshot(self.snapshots("prices")[-1])
        self.assertNotIn("book_levels", header)


def a_book(buys, sells, buys_beyond=Beyond(), sells_beyond=Beyond()):  # noqa: ANN001, ANN201
    return Book(1, tuple(Tier(p, q) for p, q in buys), tuple(Tier(p, q) for p, q in sells), "2026-09-24T12:00:00+00:00",
                "listings", buys_beyond, sells_beyond)


class TheBookTests(unittest.TestCase):
    def test_totals_and_level_counts_read_as_the_whole_books(self) -> None:
        book = a_book([(300, 10), (290, 5)], [(400, 3)], Beyond(4, 100), Beyond(2, 7))
        self.assertEqual((115, 10, 6, 3), (book.demand, book.supply, book.buy_levels, book.sell_levels))

    def test_the_words_letter_for_letter_and_never_when_nothing_was_cut(self) -> None:
        self.assertEqual(N_SAYS, BEYOND_WORDS)
        cut = a_book([(300, 10), (290, 5)], [], Beyond(4, 1100))
        self.assertEqual("the book is recorded to its top 2 levels; 1,100 more units are listed deeper",
                         cut.deeper("buys", 3))
        self.assertEqual("", cut.deeper("buys", 0), "every unit placed: nothing to say")
        self.assertEqual("", a_book([(300, 10)], []).deeper("buys", 50), "a whole book that ran out: nothing cut")

    def test_the_loader_reads_what_lay_deeper(self) -> None:
        root = temp_root()
        ref, _ = build_world(root)
        recut(next((root / "archive" / "market" / "listings").rglob("*.jsonl.gz")), 1)
        from compass.graph import MarketData

        market = MarketData.load(root / "archive")
        market.ensure_books([1])
        book = market.book(1)
        self.assertEqual(((300, 1000),), tuple((t.unit_price, t.quantity) for t in book.buys))
        self.assertEqual((Beyond(2, 4000), Beyond(1, 4000)), (book.buys_beyond, book.sells_beyond))
        self.assertEqual((5000, 12000, 3, 2), (book.demand, book.supply, book.buy_levels, book.sell_levels))


class TheFourScreensSayItTests(unittest.TestCase):
    """Where each screen shows the walk, the sentence with N and q - never with 0."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, _ = build_world(self.root)
        recut(next((self.root / "archive" / "market" / "listings").rglob("*.jsonl.gz")), 1)
        from compass.graph import MarketData

        self.market = MarketData.load(self.root / "archive")
        self.graph = Graph(self.ref, self.market)
        self.quartz = self.ref.find("Quartz Crystal")

    def test_the_item_screen_walk_and_its_book(self) -> None:
        from compass.server import _book_rows, walk

        self.market.ensure_books([1])
        book = self.market.book(1)
        said = walk(book, 3000)
        self.assertEqual("the book is recorded to its top 1 levels; 4,000 more units are listed deeper", said["deeper"])
        self.assertEqual("", walk(book, 500)["deeper"], "every unit placed in the recorded levels")
        rows = _book_rows(book)
        self.assertEqual((3, 2), (rows["buy_levels"], rows["sell_levels"]), "every level, the cut ones too")
        self.assertEqual({"levels": 2, "quantity": 4000,
                          "words": "the book is recorded to its top 1 levels; 4,000 more units are listed deeper"},
                         rows["buys_beyond"])

    def test_the_text_item_screen_line(self) -> None:
        from compass.screens import item as screen
        from compass.series import SeriesStore
        from compass.transactions import Ledger

        view = screen.build(self.graph, self.quartz, ledger=Ledger.load(self.root / "archive", self.root / "manual.jsonl"),
                            series=SeriesStore(self.root / "state" / "market" / "series"),
                            reference_dir=self.root / "reference", quantity=3000)
        line = next(l for l in screen.render(view) if l.startswith("BUY ORDERS AND SELL LISTINGS"))
        self.assertTrue(line.endswith("; the book is recorded to its top 1 levels; 4,000 more units are listed deeper"),
                        line)

    def test_a_plan_rows_cost_hover(self) -> None:
        step = self.graph._buy_step(self.quartz, 10_000)
        self.assertIsNone(step.total, "unpriced, as a book that ran out is today")
        self.assertEqual("the book is recorded to its top 1 levels; 4,000 more units are listed deeper", step.note)
        self.assertTrue(past_the_recorded_top(step))
        self.assertEqual(step.note, why_not_priced(step), "never 'no price on record' - there is one")
        placed = self.graph._buy_step(self.quartz, 5_000)
        self.assertEqual(5_000 * 400, placed.total, "every unit placed in the recorded level: priced as before")
        self.assertFalse(past_the_recorded_top(placed))

    def test_a_held_stacks_sale(self) -> None:
        result = self.graph.value(self.quartz, 6000)
        sold = next(s for s in result.steps if s.kind == "tp_sell")
        self.assertIn("sold into 3 buy-order tiers", sold.note, "the tier count is the whole side's")
        self.assertIn("the book is recorded to its top 1 levels; 4,000 more units are listed deeper", result.notes)

    def test_a_flips_rows_you_could_do_hover(self) -> None:
        near = a_book([(300, 10), (299, 5)], [(400, 3)], Beyond(4, 1100), Beyond())
        sides = sides_of(near)
        self.assertEqual("the book is recorded to its top 2 levels; 1,100 more units are listed deeper", sides.deeper)
        far = a_book([(300, 10), (200, 5)], [(400, 3)], Beyond(4, 1100), Beyond())
        self.assertEqual("", sides_of(far).deeper, "the recorded top already left the 5% band")
        self.assertEqual("", sides_of(a_book([(300, 10)], [(400, 3)])).deeper)
        flip = mock.Mock(item_id=1, name="Quartz Crystal", icon="", rarity="fine", buy_at=301, sell_at=399, each=40,
                         percent=0.13, a_day=10, could=5, tied_up=1505, book_at="", sides=sides)
        self.assertEqual(sides.deeper, flip_row(flip)["could_hover"])

    def test_the_flips_list_reads_it_off_the_file(self) -> None:
        path = next((self.root / "archive" / "market" / "listings").rglob("*.jsonl.gz"))
        _, sides = read_books(path, {1})
        self.assertEqual(1000, sides[1].buy)
        # The one recorded level is within 5% of the top, and the book goes on:
        # nothing recorded says the levels past it are outside the band.
        self.assertEqual("the book is recorded to its top 1 levels; 4,000 more units are listed deeper",
                         sides[1].deeper)

    def test_a_watch_conditions_answer(self) -> None:
        watch = Watch(id="w", item_id=1, name="Quartz Crystal", kind=DEPTH, price=100, units=3000)
        book = book_read({"id": 1, "buys": tiers((300, 1000)), "buys_beyond": {"levels": 2, "quantity": 4000}})
        said = decide(watch, book=book)
        self.assertFalse(said.met)
        self.assertEqual("buy orders take 1,000 above that price; the highest is 3s 00c; "
                         "the book is recorded to its top 1 levels; 4,000 more units are listed deeper", said.decides)
        enough = decide(dataclasses.replace(watch, units=500), book=book)
        self.assertNotIn("recorded to its top", enough.decides)
        above = decide(dataclasses.replace(watch, price=301), book=book)
        self.assertNotIn("recorded to its top", above.decides, "the kept levels already fell below his price")


class TheFoldTests(unittest.TestCase):
    def test_a_whole_book_against_its_own_cut_copy_counts_nothing(self) -> None:
        root = temp_root()
        build_world(root)
        whole = next((root / "archive" / "market" / "listings").rglob("*.jsonl.gz"))
        copy = root / "copy" / whole.name
        copy.parent.mkdir(parents=True)
        copy.write_bytes(whole.read_bytes())
        cut = recut(copy, 1)
        self.assertEqual({}, fold_pair(whole, cut, cut=1).moved)
        uncut = fold_pair(whole, cut)
        self.assertTrue(any(m.withdrawn or m.cancelled for m in (uncut.moved or {}).values()),
                        "without the cut the levels cut away would read as withdrawn")

    def test_the_folder_cuts_both_books(self) -> None:
        folder = MovesFolder(MovesStore(temp_root() / "series"), temp_root(), cut=200)
        seen = {}
        with mock.patch("compass.moves.fold_pair", side_effect=lambda a, b, cut=None: seen.setdefault("cut", cut)):
            with mock.patch.object(folder, "pairs", return_value=([(Path("a"), Path("b"))], 1)):
                folder.store.write_pair = lambda pair: None
                folder.fold_now()
        self.assertEqual(200, seen["cut"])


class TheCheckTests(unittest.TestCase):
    def market(self, levels, rows):  # noqa: ANN001, ANN201
        root = temp_root() / "market"
        for kind in ("listings", "listings-watch"):
            writer = SnapshotWriter.start(root, kind, "r" * 32, _dt.datetime(2026, 9, 24, 12, tzinfo=_dt.timezone.utc))
            writer.write_header({"kind": kind, **({"book_levels": levels} if levels else {})})
            writer.write_rows(rows)
            writer.finish({"records": len(rows)})
        return root

    def test_books_held_to_their_levels(self) -> None:
        rows = [cut_row({"id": i, "buys": tiers((5, 1), (4, 1), (3, 1)), "sells": tiers((6, 1))}, 2) for i in range(3)]
        said = booktop.measure(self.market(2, rows))
        self.assertEqual({"books": 6, "files recorded before block 18": 0, "every book within its levels": 1,
                          "every book says what lies deeper": 1}, said)

    def test_a_book_over_its_levels_or_without_its_fields_fails(self) -> None:
        rows = [{"id": 1, "buys": tiers((5, 1), (4, 1), (3, 1)), "sells": []}]
        said = booktop.measure(self.market(2, rows))
        self.assertEqual((0, 0), (said["every book within its levels"], said["every book says what lies deeper"]))

    def test_silent_on_books_recorded_before_block_18(self) -> None:
        rows = [{"id": 1, "buys": tiers(*((p, 1) for p in range(500))), "sells": []}]
        said = booktop.measure(self.market(None, rows))
        self.assertEqual({"books": 0, "files recorded before block 18": 2, "every book within its levels": 1,
                          "every book says what lies deeper": 1}, said)


class HisOrdersAheadTests(unittest.TestCase):
    def test_an_order_past_the_recorded_top_counts_what_lies_deeper_too(self) -> None:
        from compass.server import _ahead

        book = a_book([(300, 10), (290, 5)], [(400, 3)], Beyond(4, 100), Beyond())
        mine = mock.Mock(kind="current_buy", unit_price=100)
        self.assertEqual(115, _ahead(book, mine), "up to every unit above him: the kept 15 and the 100 deeper")
        near = mock.Mock(kind="current_buy", unit_price=295)
        self.assertEqual(10, _ahead(book, near), "inside the recorded top: exact, as before")


if __name__ == "__main__":
    unittest.main()
