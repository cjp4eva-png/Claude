"""Step 6, block 7, section 2: the book is indexed when it is first asked for.

The hourly full sweep is 20 MB, and the window indexed it the moment it landed:
"reloaded listings in 5.3 s" on DEDICATED-PC and 6.2 s on a viewer, for a book
nobody had asked about yet.  The reload now only writes down which snapshot is
newest; the index is made - or DEDICATED-PC's taken, on a viewer - by the first
lookup that walks the book, once, and kept.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from pathlib import Path

from compass.graph.loaders import MarketData, SnapshotIndex
from compass.server import AppState

from tests.compass_support import make_settings, temp_root
from tests.test_graph import NOW, build_world
from tests.test_the_window_reloads_only_what_changed import write_books


class TheReloadDoesNotIndex(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        self.archive = self.root / "archive" / "market"
        self.settings = make_settings(self.root)
        self.state = AppState(self.settings)
        self.state.load()
        self.index = Path(self.settings.storage.state_directory) / "market" / "index"

    def indexed(self) -> list[str]:
        return sorted(p.name for p in self.index.rglob("*.index.json"))

    def test_opening_the_window_indexes_nothing(self) -> None:
        self.assertEqual([], self.indexed(), "a window that was never asked about a book indexes none")

    def test_a_newer_sweep_reloads_without_indexing(self) -> None:
        made: list[str] = []
        real = SnapshotIndex.ensure

        def watched(snapshot, index_dir, **kw):                # noqa: ANN001, ANN202
            made.append(Path(snapshot).name)
            return real(snapshot, index_dir, **kw)

        SnapshotIndex.ensure = staticmethod(watched)           # type: ignore[assignment]
        try:
            write_books(self.archive, NOW - _dt.timedelta(minutes=1), {1: (321, 654)}, run="c")
            self.assertTrue(self.state.refresh_if_changed())
        finally:
            SnapshotIndex.ensure = real                        # type: ignore[assignment]
        self.assertEqual([], made, "the reload asked for no index")
        self.assertEqual([], self.indexed())

    def test_the_first_lookup_makes_the_index_and_the_second_keeps_it(self) -> None:
        write_books(self.archive, NOW - _dt.timedelta(minutes=1), {1: (321, 654)}, run="c")
        self.state.refresh_if_changed()
        book = self.state.graph.market.book(1)
        self.assertEqual(321, book.buys[0].unit_price, "the new sweep answers")
        self.assertEqual(1, len(self.indexed()), f"one index, made by the lookup: {self.indexed()}")
        made_at = (self.index / "listings" / self.indexed()[0]).stat().st_mtime_ns
        self.state.graph.market.book(2)
        self.assertEqual(made_at, (self.index / "listings" / self.indexed()[0]).stat().st_mtime_ns,
                         "the second lookup used the index that was there, and made no other")

    def test_the_old_snapshots_index_does_not_stay_behind(self) -> None:
        write_books(self.archive, NOW - _dt.timedelta(minutes=2), {1: (111, 222)}, run="c")
        self.state.refresh_if_changed()
        self.state.graph.market.book(1)
        first = self.indexed()
        self.assertEqual(1, len(first))
        write_books(self.archive, NOW - _dt.timedelta(minutes=1), {1: (333, 444)}, run="d")
        self.state.refresh_if_changed()
        self.assertEqual(333, self.state.graph.market.book(1).buys[0].unit_price)
        self.assertEqual(1, len(self.indexed()), f"the older index was taken away: {self.indexed()}")
        self.assertNotEqual(first, self.indexed())


class TheBookNeverAnswersFromTheOldSweep(unittest.TestCase):
    def test_a_lookup_after_a_reload_waits_for_the_new_book(self) -> None:
        root = temp_root()
        build_world(root)
        archive = root / "archive" / "market"
        settings = make_settings(root)
        state = AppState(settings)
        state.load()
        state.graph.market.book(1)                             # the old sweep, read and kept
        write_books(archive, NOW - _dt.timedelta(minutes=1), {1: (777, 888)}, run="c")
        state.refresh_if_changed()
        # Not "the old one until the index is ready": the books were dropped with
        # the sweep they came from, and the lookup reads the new one.
        self.assertEqual(777, state.graph.market.book(1).buys[0].unit_price)

    def test_the_market_screen_says_it_is_working_rather_than_showing_an_old_list(self) -> None:
        from compass.screens import market as screen

        said = screen.flips_box([], {}, working=True)
        self.assertEqual([], said["rows"])
        self.assertTrue(said["working"])
        self.assertIn("the whole order book", said["empty"])


class OneWayOfLoadingTheMarket(unittest.TestCase):
    """The window and the typed commands load the market the same way, and no
    caller is left pre-indexing behind the others."""

    def test_nothing_indexes_a_book_outside_the_lookup(self) -> None:
        for name in ("compass/server.py", "compass/cli.py", "compass/graph/factory.py"):
            source = Path(name).read_text(encoding="utf-8")
            self.assertNotIn("SnapshotIndex.ensure", source,
                             f"{name}: the index is made by the lookup that needs it, nowhere else")

    def test_the_market_is_loaded_through_one_function(self) -> None:
        source = Path("compass/server.py").read_text(encoding="utf-8")
        self.assertIn("load_market(self.settings)", source)
        self.assertNotIn("MarketData.load(", source)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
