"""Two guards against slow questions: ledger-free cost subtrees are computed once, and a
second lookup in the same listings snapshot uses an index instead of a second scan."""

from __future__ import annotations

import unittest

from compass.account import AccountState
from compass.graph import Graph, MarketData
from compass.graph.loaders import SnapshotIndex, _latest_complete

from tests.compass_support import temp_root
from tests.test_graph import build_world
from tests.test_graph_account import character, write_account


class CostMemoTests(unittest.TestCase):
    def test_a_subtree_that_touches_nothing_owned_is_computed_once(self) -> None:
        root = temp_root()
        ref, market = build_world(root)
        write_account(root, characters=[character("Babyrasta", Weaponsmith=500, Armorsmith=500)], holdings={12: {"materials": 3}})
        graph = Graph(ref, market, AccountState.load(root / "archive"))
        calls = []
        original = graph._buy_step

        def counting(item, quantity):  # type: ignore[no-untyped-def]
            calls.append((item.id, quantity))
            return original(item, quantity)
        graph._buy_step = counting  # type: ignore[method-assign]
        graph.cost(ref.find("Dusty Ingot"), 2)
        first = len(calls)
        graph.cost(ref.find("Dusty Ingot"), 2)
        self.assertEqual(first, len(calls), "the ingot subtree used nothing owned, so the second question reused it")
        self.assertIn((4, 2), graph._cost_memo)
        graph.cost(ref.find("Unpriced Widget"), 2)
        self.assertNotIn((12, 2), graph._cost_memo, "three widgets are owned: that result depends on the ledger and is not kept")


class SnapshotIndexTests(unittest.TestCase):
    def test_the_first_lookup_in_a_snapshot_builds_and_uses_the_index(self) -> None:
        """Block 7, section 2: the index is made by the first lookup that walks
        this snapshot, not by the reload that noticed it and not by the second
        lookup.  It used to be made when the sweep landed, which put 5.3 s on
        DEDICATED-PC's reload and 6.2 s on a viewer's for a book nobody had asked
        about; before that the first lookup scanned the whole file and only the
        second one indexed it, so the file was read twice."""
        root = temp_root()
        _, _ = build_world(root, book_missing=[12])
        index_dir = root / "state" / "market" / "index"
        market = MarketData.load(root / "archive", index_dir)
        market.ensure_books([1])
        self.assertTrue(index_dir.exists(), "the first lookup made it")
        market.ensure_books([4])
        latest = _latest_complete(root / "archive" / "market" / "listings")
        stem = latest.name.split(".jsonl")[0]
        self.assertTrue((index_dir / "listings" / f"{stem}.rows.jsonl").is_file())
        self.assertTrue((index_dir / "listings" / f"{stem}.index.json").is_file())
        book = market.book(4)
        self.assertIsNotNone(book)
        self.assertEqual(2500, book.best_buy)
        market.ensure_books([12])
        self.assertTrue(market.book_missing(12), "missing ids come from the index's table")
        index = SnapshotIndex.ensure(latest, index_dir / "listings")
        rows = list(index.rows([5, 99999]))
        self.assertEqual([5], [r["id"] for r in rows])

    def test_without_an_index_directory_nothing_is_written(self) -> None:
        root = temp_root()
        _, market = build_world(root)
        market.ensure_books([1])
        market.ensure_books([4])
        self.assertFalse((root / "state").exists())
        self.assertEqual(2500, market.book(4).best_buy)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
