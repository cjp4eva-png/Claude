"""Step 6, block 6, section 1: a change in one part reloads only what that part feeds.

On the PC he plays on the window logged "window data loaded seconds=N" almost
every minute - 7.3, 9.0, 8.7, 12.0, 30.6 seconds - because any one mark that
moved rebuilt the whole world: the item data, the order books, the trades and
every plan.  Each part is read on its own now, and says so in the log.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path

from compass.archive import SnapshotWriter
from compass.server import PART_OF_MARK, PLAN_MARKS, AppState

from tests.compass_support import make_settings, temp_root
from tests.test_graph import NOW, build_world
from tests.test_series import write_prices


def write_holdings(archive: Path, at: _dt.datetime, rows: list[dict], *, run: str = "h") -> None:
    writer = SnapshotWriter.start(archive, "holdings", run * 32, at)
    writer.write_header({"kind": "holdings", "scope": "holdings", "started_at": at.isoformat()})
    writer.write_rows(rows)
    writer.finish({"records": len(rows)})


def write_books(archive: Path, at: _dt.datetime, rows: dict[int, tuple[int, int]], *,
                kind: str = "listings", run: str = "b") -> None:
    writer = SnapshotWriter.start(archive, kind, run * 32, at)
    writer.write_header({"kind": kind, "endpoint": "commerce/listings", "started_at": at.isoformat()})
    writer.write_rows([{"id": i, "buys": [{"unit_price": buy, "quantity": 100, "listings": 1}],
                        "sells": [{"unit_price": sell, "quantity": 100, "listings": 1}],
                        "observed_at": at.isoformat()}
                       for i, (buy, sell) in rows.items()])
    writer.finish({"records": len(rows), "missing_ids": []})


class OnePartAtATime(unittest.TestCase):
    """A test per part: each mark reloads its own part, named in the log."""

    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        self.archive = self.root / "archive" / "market"
        self.settings = make_settings(self.root)
        self.state = AppState(self.settings)
        self.state.load()
        self.parts: list[str] = []
        self.state.reload_part = self._watched(self.state.reload_part)     # type: ignore[method-assign]

    def _watched(self, real):  # type: ignore[no-untyped-def]
        def reload_part(part: str, why=()):                    # noqa: ANN001, ANN202
            self.parts.append(part)
            return real(part, why)
        return reload_part

    def test_nothing_moved_reloads_nothing(self) -> None:
        self.assertFalse(self.state.refresh_if_changed())
        self.assertEqual([], self.parts)

    def test_a_newer_prices_sweep_reloads_the_prices_and_not_the_item_data(self) -> None:
        items = self.state.graph.reference.items          # the same objects, not read again
        books = self.state.graph.market._books
        write_prices(self.archive, NOW - _dt.timedelta(minutes=1), {1: (999, 10, 1200, 5)}, run="z")
        self.assertTrue(self.state.refresh_if_changed())
        self.assertEqual(["prices"], self.parts)
        self.assertIs(items, self.state.graph.reference.items, "the item data was not read again")
        self.assertIs(books, self.state.graph.market._books, "the books already read were kept")
        self.assertEqual(999, self.state.graph.market.prices[1].buy_price)

    def test_a_newer_book_sweep_reloads_the_books_and_keeps_the_prices(self) -> None:
        self.state.graph.market.ensure_books([1])
        before = self.state.graph.market.prices[1].buy_price
        write_books(self.archive, NOW - _dt.timedelta(minutes=1), {1: (321, 654)}, run="c")
        self.assertTrue(self.state.refresh_if_changed())
        self.assertEqual(["listings"], self.parts)
        self.assertEqual(before, self.state.graph.market.prices[1].buy_price, "the prices were not read again")
        book = self.state.graph.market.book(1)
        self.assertEqual(321, book.buys[0].unit_price, "the new sweep's book answers")

    def test_a_newer_gem_exchange_touches_the_exchange_alone(self) -> None:
        """It is written seconds after the prices sweep and not always in that
        order, and it used to re-read the whole prices file and throw away every
        costed answer for a ladder of a few hundred bytes."""
        prices = self.state.graph.market.prices
        at = NOW - _dt.timedelta(minutes=1)
        writer = SnapshotWriter.start(self.archive, "exchange", "e" * 32, at)
        writer.write_header({"kind": "exchange", "started_at": at.isoformat()})
        writer.write_rows([{"direction": "coins_to_gems", "quantity_in": 10000,
                            "coins_per_gem": 400, "quantity_out": 25}])
        writer.finish({"records": 1})
        self.assertTrue(self.state.refresh_if_changed())
        self.assertEqual(["exchange"], self.parts)
        self.assertIs(prices, self.state.graph.market.prices, "the prices were not read again")
        self.assertEqual(400, self.state.graph.market.exchange.coins_to_gems[0].coins_per_gem)

    def test_a_newer_holdings_read_reloads_the_account(self) -> None:
        write_holdings(self.archive, NOW - _dt.timedelta(minutes=1),
                       [{"kind": "area", "area": "bank", "observed": True},
                        {"item_id": 1, "count": 7, "area": "bank"}])
        self.assertTrue(self.state.refresh_if_changed())
        self.assertEqual(["account"], self.parts)
        self.assertEqual(7, self.state.graph.account.owned_anywhere(1))

    def test_a_hand_recorded_trade_reloads_the_trades_alone(self) -> None:
        from compass.transactions import add_manual

        add_manual(self.state.manual_path, item_id=1, kind="arrived", quantity=3, unit_price=None,
                   when=NOW - _dt.timedelta(minutes=1))
        self.assertTrue(self.state.refresh_if_changed())
        self.assertEqual(["trades"], self.parts)

    def test_a_recipe_of_his_reloads_the_recipes_alone(self) -> None:
        from compass.recipes import RecipeBook

        path = RecipeBook.file(self.settings.storage.state_directory)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"recipes": []}) + "\n", encoding="utf-8")
        self.assertTrue(self.state.refresh_if_changed())
        self.assertEqual(["recipes"], self.parts)

    def test_his_projects_landing_reloads_the_projects_alone(self) -> None:
        path = self.state.projects_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"projects": [], "finished": []}) + "\n", encoding="utf-8")
        self.assertTrue(self.state.refresh_if_changed())
        self.assertEqual(["projects"], self.parts)

    def test_an_adoption_reloads_the_reference_data_and_everything_on_it(self) -> None:
        manifest = Path(self.settings.reference.directory) / "manifest.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({"generated_at": NOW.isoformat(), "sources": {
            "api-items": {"file": "api-items/items.jsonl", "content_hash": "abc",
                          "adopted_at": NOW.isoformat()}}}), encoding="utf-8")
        before = self.state.loaded_at
        self.assertTrue(self.state.refresh_if_changed())
        self.assertEqual([], self.parts, "the whole world is read, not one part of it")
        self.assertGreater(self.state.loaded_at, before)

    def test_two_parts_that_moved_together_are_both_read_in_order(self) -> None:
        write_prices(self.archive, NOW - _dt.timedelta(minutes=1), {1: (111, 10, 222, 5)}, run="y")
        write_holdings(self.archive, NOW - _dt.timedelta(minutes=1),
                       [{"kind": "area", "area": "bank", "observed": True},
                        {"item_id": 1, "count": 2, "area": "bank"}])
        self.assertTrue(self.state.refresh_if_changed())
        self.assertEqual(["prices", "account"], self.parts)


class Heard:
    """A log that keeps what it was told."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def info(self, message: str, *args: object) -> None:
        self.lines.append(message % args if args else message)

    def warning(self, message: str, *args: object, **kw: object) -> None:
        self.lines.append(message % args if args else message)

    def debug(self, message: str, *args: object) -> None:
        pass


class WhatTheLogSays(unittest.TestCase):
    """Every reload names the part that caused it and how long it took."""

    def test_the_line_names_the_part_and_its_seconds(self) -> None:
        root = temp_root()
        build_world(root)
        state = AppState(make_settings(root))
        state.load()
        heard = Heard()
        state.log = heard                                     # type: ignore[assignment]
        write_prices(root / "archive" / "market", NOW - _dt.timedelta(minutes=1),
                     {1: (100, 10, 200, 5)}, run="q")
        state.refresh_if_changed()
        said = [line for line in heard.lines if line.startswith("reloaded prices in ")]
        self.assertTrue(said, heard.lines)
        # ...and says which mark moved, because three marks belong to this part.
        self.assertRegex(said[0], r"^reloaded prices in \d+\.\d s \(prices \S+ -> \S+\)$")

    def test_the_reference_data_says_so_too(self) -> None:
        root = temp_root()
        build_world(root)
        settings = make_settings(root)
        state = AppState(settings)
        state.load()
        heard = Heard()
        state.log = heard                                     # type: ignore[assignment]
        manifest = Path(settings.reference.directory) / "manifest.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({"sources": {"api-items": {"content_hash": "zzz"}}}),
                            encoding="utf-8")
        state.refresh_if_changed()
        self.assertTrue(any(line.startswith("reloaded reference in ") for line in heard.lines),
                        heard.lines)


class WhatAPlanRestsOn(unittest.TestCase):
    """Section 1: the plans are rebuilt for the parts they are built from, and for
    nothing else.  A health file and a series bucket are not marks at all."""

    def test_a_health_file_and_a_series_bucket_move_no_mark(self) -> None:
        root = temp_root()
        build_world(root)
        settings = make_settings(root)
        state = AppState(settings)
        state.load()
        held = dict(state.marks())
        health = Path(settings.storage.state_directory) / "market" / "market-health.json"
        health.parent.mkdir(parents=True, exist_ok=True)
        health.write_text(json.dumps({"written_at": NOW.isoformat()}), encoding="utf-8")
        series = Path(settings.storage.state_directory) / "market" / "series" / "0" / "1.jsonl"
        series.parent.mkdir(parents=True, exist_ok=True)
        series.write_text("{}\n", encoding="utf-8")
        self.assertEqual(held, state.marks(), "neither is a mark, so neither reloads anything")
        self.assertFalse(state.refresh_if_changed())

    def test_the_plans_are_keyed_on_the_parts_they_are_built_from(self) -> None:
        root = temp_root()
        build_world(root)
        state = AppState(make_settings(root))
        state.load()
        graph, _ = state.snapshot()
        store = state.project_store()
        before = state._mark_of(graph, store)
        # The window's own reload time is not in it any more: a reload of a part
        # no plan rests on must leave the mark where it was.
        state.loaded_at = state.loaded_at + _dt.timedelta(minutes=5)
        self.assertEqual(before, state._mark_of(graph, store))
        write_prices(root / "archive" / "market", NOW - _dt.timedelta(minutes=1),
                     {1: (7, 1, 8, 1)}, run="w")
        state.refresh_if_changed()
        graph, _ = state.snapshot()
        self.assertNotEqual(before, state._mark_of(graph, store), "a newer sweep is a newer plan")

    def test_every_part_a_plan_rests_on_is_a_mark_of_a_part(self) -> None:
        for kind in PLAN_MARKS:
            self.assertIn(kind, PART_OF_MARK, f"{kind} is a plan's input and must have a part")

    def test_every_mark_the_window_watches_belongs_to_a_part(self) -> None:
        """A mark with no part in the table is a mark that reloads nothing at all,
        and it would go unnoticed - the shape of a guard that names its files one
        by one and misses the next one."""
        root = temp_root()
        build_world(root)
        state = AppState(make_settings(root))
        state.load()
        for kind in state.marks():
            self.assertIn(kind, PART_OF_MARK, f"{kind} is watched but belongs to no part")


class TheManifestIsReadForWhatItSays(unittest.TestCase):
    """Its timestamp moves for a look that changed nothing, and on the PC he plays
    on every time the copy is brought over; neither is an adoption."""

    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        self.settings = make_settings(self.root)
        self.manifest = Path(self.settings.reference.directory) / "manifest.json"
        self.manifest.parent.mkdir(parents=True, exist_ok=True)
        self.entry = {"file": "api-items/items.jsonl", "content_hash": "aaa", "bytes": 12,
                      "upstream_version": "1", "adopted_at": NOW.isoformat()}
        self.write({"api-items": dict(self.entry)})
        self.state = AppState(self.settings)
        self.state.load()

    def write(self, sources: dict) -> None:
        self.manifest.write_text(json.dumps({"generated_at": NOW.isoformat(), "sources": sources}),
                                 encoding="utf-8")

    def test_a_look_that_adopted_nothing_is_not_a_reload(self) -> None:
        mark = self.state.reference_mark()
        self.write({"api-items": {**self.entry, "last_checked": NOW.isoformat(),
                                  "last_verified": NOW.isoformat()}})
        self.assertEqual(mark, self.state.reference_mark(), "only a look, not an adoption")
        self.assertFalse(self.state.refresh_if_changed())

    def test_the_same_file_copied_over_again_is_not_a_reload(self) -> None:
        mark = self.state.reference_mark()
        said = self.manifest.read_text(encoding="utf-8")
        self.manifest.unlink()
        self.manifest.write_text(said, encoding="utf-8")       # a new timestamp, the same words
        self.assertEqual(mark, self.state.reference_mark())
        self.assertFalse(self.state.refresh_if_changed())

    def test_a_dataset_adopted_is_a_reload(self) -> None:
        mark = self.state.reference_mark()
        self.write({"api-items": {**self.entry, "content_hash": "bbb"}})
        self.assertNotEqual(mark, self.state.reference_mark())
        self.assertTrue(self.state.refresh_if_changed())

    def test_a_dataset_the_manifest_did_not_name_before_is_a_reload(self) -> None:
        mark = self.state.reference_mark()
        self.write({"api-items": dict(self.entry),
                    "maps-without-tiles": {"file": "maps-without-tiles/maps-without-tiles.jsonl",
                                           "content_hash": "ccc", "adopted_at": NOW.isoformat()}})
        self.assertNotEqual(mark, self.state.reference_mark(), "a new dataset is new data")
        self.assertTrue(self.state.refresh_if_changed())

    def test_a_manifest_that_will_not_read_falls_back_to_its_time(self) -> None:
        self.manifest.write_text("not json", encoding="utf-8")
        self.assertEqual(str(self.manifest.stat().st_mtime_ns), self.state.reference_mark())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
