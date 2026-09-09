"""Spec test 8: a gap that later succeeds is marked resolved, both records kept.

The three states a naive store collapses into one - observed value, known gap,
never looked - have to stay distinguishable, including across time.
"""

from __future__ import annotations

import unittest

from gw2api import GapReason, InMemoryGapStore, SQLiteGapStore
from gw2api.gaps import Gap
from gw2api.testing import Stub
from tests.support import make_client, price_body


class GapResolutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client()

    def test_gap_then_success_resolves_and_retains_both_records(self) -> None:
        self.transport.queue("commerce/prices", [Stub(status=206, body=price_body([1]))])
        first = self.client.get_ids("commerce/prices", [1, 2])
        self.assertEqual(("2",), first.missing_ids)

        self.clock.advance(300)
        self.transport.queue("commerce/prices", [Stub(status=200, body=price_body([1, 2]))])
        second = self.client.get_ids("commerce/prices", [1, 2])

        self.assertTrue(second.complete)
        self.assertEqual(1, len(second.resolved_gaps))
        self.assertEqual([], self.client.gaps.open_gaps("commerce/prices"))

        history = self.client.gaps.all_gaps("commerce/prices")
        self.assertEqual(1, len(history), "the gap row is kept, not deleted")
        self.assertIsNotNone(history[0].resolved_at, "and it is stamped with when it closed")
        self.assertLess(history[0].attempted_at, history[0].resolved_at)

    def test_a_repeated_failure_bumps_attempts_instead_of_duplicating(self) -> None:
        self.transport.queue(
            "commerce/prices",
            [Stub(status=206, body=price_body([1]))] * 3,
        )
        for _ in range(3):
            self.client.get_ids("commerce/prices", [1, 2])

        gaps = self.client.gaps.open_gaps("commerce/prices")
        self.assertEqual(1, len(gaps))
        self.assertEqual(3, gaps[0].attempts)

    def test_resolving_one_id_leaves_the_others_open(self) -> None:
        self.transport.queue("commerce/prices", [Stub(status=206, body=price_body([1]))])
        self.client.get_ids("commerce/prices", [1, 2, 3])

        self.transport.queue("commerce/prices", [Stub(status=206, body=price_body([1, 2]))])
        self.client.get_ids("commerce/prices", [1, 2, 3])

        self.assertEqual({"3"}, self.client.gaps.open_ids("commerce/prices"))

    def test_provenance_ties_records_and_gaps_to_the_same_sweep(self) -> None:
        self.transport.queue("commerce/prices", [Stub(status=206, body=price_body([1]))])
        result = self.client.get_ids("commerce/prices", [1, 2])

        row = result.rows()[0]
        gap = result.gaps[0].to_dict()
        self.assertEqual(row["request_id"], gap["request_id"])
        self.assertEqual(row["schema_version"], gap["schema_version"])
        self.assertEqual("gw2_api", row["source"])
        self.assertEqual("confirmed", row["confidence"])
        self.assertEqual(170_000, row["game_build"])


class GapStoreParityTests(unittest.TestCase):
    """Both stores must behave identically; only durability differs."""

    def _exercise(self, store) -> None:
        import datetime as dt
        t0 = dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc)
        store.record_ids("items", [1, 2], reason=GapReason.SERVER_ERROR,
                         attempted_at=t0, http_status=500, request_id="r1",
                         schema_version="2022-03-23T19:00:00.000Z")
        store.record_ids("items", [2], reason=GapReason.TIMEOUT, attempted_at=t0,
                         http_status=None, request_id="r2")

        self.assertEqual(2, len(store.open_gaps("items")))
        self.assertEqual({"1", "2"}, store.open_ids("items"))
        self.assertTrue(store.is_gap("items", 1))
        self.assertFalse(store.is_gap("items", 7))

        by_ids = {g.ids: g for g in store.open_gaps("items")}
        self.assertEqual(2, by_ids[("2",)].attempts, "a second failure bumps attempts")
        self.assertEqual(GapReason.TIMEOUT, by_ids[("2",)].reason, "and updates the reason")

        resolved = store.resolve("items", ["1", "2"], t0 + dt.timedelta(minutes=5))
        self.assertEqual(2, len(resolved))
        self.assertEqual([], store.open_gaps("items"))
        self.assertEqual(2, len(store.all_gaps("items")), "resolved gaps are retained")

        store.record(Gap(endpoint="recipes", reason=GapReason.DISABLED,
                         attempted_at=t0, query={"page": 3}))
        self.assertEqual(1, len(store.open_gaps("recipes")))
        self.assertEqual({"page": 3}, store.open_gaps("recipes")[0].query)

    def test_in_memory_store(self) -> None:
        self._exercise(InMemoryGapStore())

    def test_sqlite_store(self) -> None:
        store = SQLiteGapStore(":memory:")
        try:
            self._exercise(store)
        finally:
            store.close()

    def test_sqlite_survives_reopening(self) -> None:
        import datetime as dt
        import tempfile
        import os
        path = os.path.join(tempfile.mkdtemp(), "gaps.sqlite")
        store = SQLiteGapStore(path)
        store.record_ids("items", [42], reason=GapReason.PARTIAL_206,
                         attempted_at=dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc),
                         http_status=206, request_id="r1")
        store.close()

        reopened = SQLiteGapStore(path)
        try:
            self.assertTrue(reopened.is_gap("items", 42),
                            "a gap that does not survive a restart is not a fact")
        finally:
            reopened.close()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
