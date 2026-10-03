"""Block 40, section 1(j) (the block-36 check's Finding 3): a recorder whose settings name a keeper folder but no mirror
keeps its records.

The keeper's parts rode on the recorder's publishing worker, which is not started without a mirror: such a recorder
said "the keeper has not been to the NAS yet" for four minutes - for ever - and its keeper folder stayed empty.  Now,
with no mirror named, the keeper's parts go on a worker of their own; the keeper publishes each part itself as before,
and no mirror health is said for a mirror there is not.  With both named, nothing changes.
"""

from __future__ import annotations

import unittest
from unittest import mock

from compass.published_parts import KeeperOnly, keeper_parts, start_keeping, start_publishing

from tests.test_the_nas_keeps_every_record import AStore


class TheKeeperKeepsWithoutAMirrorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = AStore()
        self.keeper = self.store.keeper()
        self.parts = keeper_parts(self.store.settings, self.keeper)
        from dataclasses import replace

        said = self.store.settings
        self.settings = replace(said, storage=replace(said.storage, published_directory=""))   # no mirror named

    def test_no_mirror_no_publishing_worker_as_before(self) -> None:
        self.assertIsNone(start_publishing(self.settings, "recorder", self.parts, log=mock.MagicMock()))

    def test_the_keepers_parts_on_a_worker_of_their_own(self) -> None:
        worker = start_keeping(self.settings, self.parts, keeper=self.keeper, log=mock.MagicMock())
        self.addCleanup(worker.stop)
        self.assertIsInstance(worker.publisher, KeeperOnly)
        self.assertIs(self.keeper.stop, worker.publisher.stop, "one stop for the keeper and its worker")
        self.assertIsNone(worker.publisher.to_health(), "no mirror health for a mirror there is not")
        self.assertEqual(["keeper"], sorted({part.lane_name for part in worker.parts.values()}))

    def test_its_first_round_keeps_every_record(self) -> None:
        import time

        worker = start_keeping(self.settings, self.parts, keeper=self.keeper, log=mock.MagicMock())
        self.addCleanup(worker.stop)
        ends = time.monotonic() + 20
        while time.monotonic() < ends and not self.keeper.words().startswith("the NAS holds every record"):
            time.sleep(0.05)
        self.assertRegex(self.keeper.words(), r"^the NAS holds every record up to \d\d:\d\d$",
                         "its own worker's first round, every part")
        # ...the sixth, "kept-places", since overlay 3's section 6 (merged with block 42's section 2): with no mirror
        # named it lists nothing, and its round is had all the same; the seventh, "kept-markers" (block 44, 2(b)), too.
        self.assertEqual({"kept-positions", "kept-drops", "kept-karma", "kept-own", "kept-market", "kept-places",
                          "kept-markers"}, set(self.keeper.first_rounds))
        kept = sorted(p.relative_to(self.store.nas).as_posix() for p in self.store.nas.rglob("*") if p.is_file())
        self.assertIn("drops/drops.jsonl", kept)
        self.assertIn("market/account/2026-09-29/120000-abcd.jsonl.gz", kept)
        self.assertTrue(any(name.startswith("own/command-center-mine") for name in kept))

    def test_nothing_to_keep_no_worker(self) -> None:
        self.assertIsNone(start_keeping(self.settings, [], keeper=self.keeper, log=mock.MagicMock()))
        self.assertIsNone(start_keeping(self.settings, self.parts, keeper=None, log=mock.MagicMock()))

    def test_a_viewer_keeps_nothing(self) -> None:
        with mock.patch("compass.viewer.is_viewer", return_value=True):
            self.assertIsNone(start_keeping(self.settings, self.parts, keeper=self.keeper, log=mock.MagicMock()))


if __name__ == "__main__":
    unittest.main()
