"""Spec test 1: a 206 processes what returned and records the rest as gaps.

206 is the dangerous status because it looks like success.  If the ids that did
not come back simply become absent rows, downstream values them at zero and
flips a recommendation on a hole.
"""

from __future__ import annotations

import unittest

from gw2api import GapReason
from gw2api.testing import Stub
from tests.support import make_client, price_body


class PartialContentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client()

    def test_206_processes_present_ids_and_records_missing_ones(self) -> None:
        # Asked for five, the API answers with three and a 206.
        self.transport.queue(
            "commerce/prices",
            [Stub(status=206, body=price_body([1, 2, 4]))],
        )

        result = self.client.get_ids("commerce/prices", [1, 2, 3, 4, 5])

        self.assertEqual([1, 2, 4], sorted(int(r["id"]) for r in result.records))
        self.assertEqual(("3", "5"), tuple(sorted(result.missing_ids)))
        self.assertFalse(result.complete, "a partial response must not report as complete")

    def test_missing_ids_become_gaps_not_absent_rows(self) -> None:
        self.transport.queue("commerce/prices", [Stub(status=206, body=price_body([1]))])

        result = self.client.get_ids("commerce/prices", [1, 2, 3])

        open_gaps = self.client.gaps.open_gaps("commerce/prices")
        self.assertEqual({"2", "3"}, {i for gap in open_gaps for i in gap.ids})
        for gap in open_gaps:
            self.assertEqual(GapReason.PARTIAL_206, gap.reason)
            self.assertEqual(206, gap.http_status)
            self.assertEqual(result.request_id, gap.request_id)
            self.assertIsNone(gap.resolved_at)
        # And the distinction downstream depends on: gap, not "never looked".
        self.assertTrue(self.client.gaps.is_gap("commerce/prices", 2))
        self.assertFalse(self.client.gaps.is_gap("commerce/prices", 99))

    def test_gaps_share_the_request_id_of_the_sweep(self) -> None:
        self.transport.queue(
            "commerce/prices",
            [Stub(status=206, body=price_body([1])), Stub(status=206, body=price_body([3]))],
        )

        result = self.client.get_ids("commerce/prices", [1, 2, 3, 4], chunk_size=2)

        ids_in_sweep = {i for gap in result.gaps for i in gap.ids}
        self.assertEqual({"2", "4"}, ids_in_sweep)
        self.assertEqual({result.request_id}, {gap.request_id for gap in result.gaps})
        self.assertEqual({result.request_id}, {r.provenance.request_id for r in result.records})

    def test_a_200_that_quietly_drops_ids_is_still_a_gap(self) -> None:
        # Not documented behaviour, but the caller cannot tell the difference,
        # and "missing never means zero" has to hold either way.
        self.transport.queue("commerce/prices", [Stub(status=200, body=price_body([1]))])

        result = self.client.get_ids("commerce/prices", [1, 2])

        self.assertEqual(("2",), result.missing_ids)
        self.assertEqual(1, len(self.client.gaps.open_gaps("commerce/prices")))

    def test_all_ids_invalid_is_data_not_a_gap(self) -> None:
        # 404 "all ids provided are invalid" means the API looked and there is
        # nothing there.  That is an observation, not a hole in our coverage.
        self.transport.queue(
            "commerce/prices",
            [Stub(status=404, body={"text": "all ids provided are invalid"})],
        )

        result = self.client.get_ids("commerce/prices", [99999, 99998])

        self.assertEqual((), result.missing_ids)
        self.assertEqual(("99999", "99998"), result.invalid_ids)
        self.assertEqual([], self.client.gaps.open_gaps("commerce/prices"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
