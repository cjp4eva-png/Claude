"""Block 40, section 1(i) (the block-35 check's Finding 16): the listings index is built by one builder at a time,
and its leftovers are cleared.

Two parts of one window built the same index at the same moment, every builder wrote the same half-written path, and a
save gave up after ten tries ("[WinError 32] ... being used by another process"); a 161 MB ".rows.tmp" stayed in a
scratch state, because the clean-up of older index files passed every ".tmp" by.  Now a second asker waits for the
first and reads what it built; each builder's half-written files are named for it; and a half-written file no running
builder owns - untouched for an hour - is cleared, a fresh one kept.
"""

from __future__ import annotations

import os
import threading
import time
import unittest
from unittest import mock

from compass.graph import loaders
from compass.graph.loaders import SnapshotIndex, _latest_complete

from tests.compass_support import temp_root
from tests.test_graph import build_world


class OneBuilderAtATimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        build_world(self.root)
        self.snapshot = _latest_complete(self.root / "archive" / "market" / "listings")
        self.index_dir = self.root / "state" / "market" / "index" / "listings"

    def test_two_askers_at_once_make_one_build_and_both_read_it(self) -> None:
        real = loaders.iter_snapshot
        started = threading.Event()

        def slow(path):  # noqa: ANN001, ANN202 - the first builder is still writing when the second asks
            started.set()
            time.sleep(0.3)
            return real(path)

        before = SnapshotIndex.builds
        found: list = [None, None]

        def ask(n: int) -> None:
            found[n] = SnapshotIndex.ensure(self.snapshot, self.index_dir)

        with mock.patch.object(loaders, "iter_snapshot", slow):
            first = threading.Thread(target=ask, args=(0,))
            first.start()
            started.wait(5)
            second = threading.Thread(target=ask, args=(1,))
            second.start()
            first.join(10)
            second.join(10)
        self.assertEqual(1, SnapshotIndex.builds - before, "one build for the two askers")
        self.assertIsNotNone(found[0])
        self.assertIsNotNone(found[1])
        self.assertEqual(found[0].rows_path, found[1].rows_path)
        self.assertEqual([5], [row["id"] for row in found[1].rows([5])], "the second reads the first's index")
        self.assertEqual([], [p.name for p in self.index_dir.iterdir() if p.suffix == ".tmp"], "no half-written file left")

    def test_each_builders_half_written_files_are_its_own(self) -> None:
        written: list[str] = []
        real = loaders.replace_patiently

        def seen(source, target):  # noqa: ANN001, ANN202
            written.append(source.name)
            return real(source, target)

        with mock.patch.object(loaders, "replace_patiently", seen):
            SnapshotIndex.ensure(self.snapshot, self.index_dir)
        mine = f"{os.getpid()}-{threading.get_ident()}"
        self.assertEqual(2, len(written))
        for name in written:
            self.assertTrue(name.endswith(f".{mine}.tmp"), name)


class TheLeftoversTests(unittest.TestCase):
    def test_a_stale_half_written_file_goes_and_a_fresh_one_stays(self) -> None:
        index_dir = temp_root() / "index" / "listings"
        index_dir.mkdir(parents=True)
        stale = index_dir / "050330-7f6a725e.rows.tmp"          # the leftover the check found, by its name
        fresh = index_dir / "060330-8a8b8c8d.rows.jsonl.4242-17.tmp"
        current_rows, current_table = index_dir / "060330-8a8b8c8d.rows.jsonl", index_dir / "060330-8a8b8c8d.index.json"
        older = index_dir / "040330-1a2b3c4d.rows.jsonl"
        for path in (stale, fresh, current_rows, current_table, older):
            path.write_text("x", encoding="utf-8")
        an_hour_and_a_minute_ago = time.time() - loaders.LEFTOVER_SECONDS - 60
        os.utime(stale, (an_hour_and_a_minute_ago, an_hour_and_a_minute_ago))
        removed = SnapshotIndex.clear_leftovers(index_dir, keep=(current_rows, current_table))
        self.assertEqual(sorted([stale.name, older.name]), sorted(removed))
        self.assertTrue(fresh.exists(), "a builder may be writing it now")
        self.assertTrue(current_rows.exists() and current_table.exists())

    def test_an_hour_is_the_rule(self) -> None:
        self.assertEqual(3600.0, loaders.LEFTOVER_SECONDS)


if __name__ == "__main__":
    unittest.main()
