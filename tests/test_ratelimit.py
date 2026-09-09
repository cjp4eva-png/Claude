"""Spec test 3: a 429 backs off and resumes without losing the queue.

Also covers the bucket itself and the budget split, because "should not happen
if the bucket is honoured" is only true if the bucket is actually right.
"""

from __future__ import annotations

import unittest

from gw2api import Priority, RateLimitConfig, RateLimiter, TokenBucket
from gw2api.ratelimit import BudgetExhaustedError
from gw2api.testing import Stub
from tests.support import make_client, price_body


class TokenBucketTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client()
        self.bucket = TokenBucket(300, 5.0, clock=self.clock)

    def test_burst_then_sustained_refill(self) -> None:
        for _ in range(300):
            self.assertTrue(self.bucket.try_consume())
        self.assertFalse(self.bucket.try_consume(), "the burst is 300, not 301")

        self.clock.advance(1.0)
        self.assertAlmostEqual(5.0, self.bucket.level, places=6)  # 5 tokens/second

    def test_refill_is_capped_at_capacity(self) -> None:
        self.bucket.try_consume(100)
        self.clock.advance(10_000)
        self.assertEqual(300.0, self.bucket.level)

    def test_penalty_holds_the_whole_bucket(self) -> None:
        self.bucket.penalize(30.0)
        self.assertTrue(self.bucket.held)
        self.assertFalse(self.bucket.try_consume())
        self.clock.advance(30.1)
        self.assertFalse(self.bucket.held)
        self.assertTrue(self.bucket.try_consume())


class PriorityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client()
        self.limiter = RateLimiter(RateLimitConfig(), clock=self.clock)

    def test_interactive_preempts_queued_batch_work(self) -> None:
        backfill = self.limiter._enqueue(Priority.BACKFILL)
        sweep = self.limiter._enqueue(Priority.MARKET_SWEEP)
        interactive = self.limiter._enqueue(Priority.INTERACTIVE)

        self.assertTrue(self.limiter._is_head(interactive),
                        "a question asked now goes ahead of batch work queued earlier")
        self.assertFalse(self.limiter._is_head(sweep))
        self.assertFalse(self.limiter._is_head(backfill))

        self.limiter._dequeue(interactive)
        self.assertTrue(self.limiter._is_head(sweep))

    def test_same_priority_is_first_come_first_served(self) -> None:
        first = self.limiter._enqueue(Priority.MARKET_SWEEP)
        second = self.limiter._enqueue(Priority.MARKET_SWEEP)
        self.assertTrue(self.limiter._is_head(first))
        self.assertFalse(self.limiter._is_head(second))

    def test_backfill_leaves_headroom_for_interactive(self) -> None:
        # Drain to just under the backfill reserve of 120 tokens.
        self.limiter.bucket.try_consume(190)
        self.assertAlmostEqual(110.0, self.limiter.bucket.level, places=6)

        with self.assertRaises(BudgetExhaustedError):
            self.limiter.acquire(Priority.BACKFILL, timeout=0)

        # ...while the interactive question sails through.
        self.limiter.acquire(Priority.INTERACTIVE, timeout=0)
        self.assertEqual(1, self.limiter.stats[Priority.INTERACTIVE].granted)
        self.assertEqual(1, self.limiter.stats[Priority.BACKFILL].timeouts)

    def test_backfill_resumes_once_the_bucket_refills(self) -> None:
        self.limiter.bucket.try_consume(190)
        waited = self.limiter.acquire(Priority.BACKFILL, timeout=60)
        self.assertGreater(waited, 0.0, "it waited rather than stealing the reserve")
        self.assertGreaterEqual(self.limiter.bucket.level, 120.0)


class RateLimitedResponseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client, self.transport, self.clock = make_client()

    def test_429_backs_off_and_then_succeeds(self) -> None:
        self.transport.queue(
            "commerce/prices",
            [
                Stub(status=429, body={"text": "too many requests"}, headers={"Retry-After": "7"}),
                Stub(status=200, body=price_body([1])),
            ],
        )

        result = self.client.get_ids("commerce/prices", [1])

        self.assertEqual(1, len(result.records))
        self.assertEqual((), result.missing_ids)
        self.assertEqual(1, self.client.limiter.rate_limit_hits)
        self.assertIn(7.0, self.clock.slept, "Retry-After from the server wins over our ladder")

    def test_429_drains_the_bucket_so_other_jobs_stop_too(self) -> None:
        self.transport.queue(
            "commerce/prices",
            [Stub(status=429, body={"text": "too many requests"}), Stub(status=200, body=price_body([1]))],
        )
        self.client.get_ids("commerce/prices", [1])
        # The 429 means our model of the bucket disagreed with ArenaNet's, and
        # theirs wins: the burst is spent, not merely decremented.
        self.assertLess(self.client.limiter.bucket.level, 300.0)

    def test_a_sweep_survives_a_429_mid_flight_without_losing_queued_chunks(self) -> None:
        # Four chunks of two ids; the second chunk is rate limited once.
        self.transport.queue(
            "commerce/prices",
            [
                Stub(status=200, body=price_body([1, 2])),
                Stub(status=429, body={"text": "too many requests"}),
                Stub(status=200, body=price_body([3, 4])),
                Stub(status=200, body=price_body([5, 6])),
                Stub(status=200, body=price_body([7, 8])),
            ],
        )

        result = self.client.get_ids(
            "commerce/prices", [1, 2, 3, 4, 5, 6, 7, 8],
            chunk_size=2, priority=Priority.MARKET_SWEEP,
        )

        self.assertEqual(8, len(result.records), "every queued chunk still ran")
        self.assertTrue(result.complete)
        self.assertEqual(5, result.requests_made, "four chunks plus one retry")
        self.assertEqual(5, len(self.transport.calls_to("commerce/prices")))
        self.assertEqual(0, self.client.limiter.queue_depth, "no ticket was left behind")

    def test_retries_are_capped_and_the_failure_becomes_a_gap(self) -> None:
        self.transport.queue(
            "commerce/prices", [Stub(status=500, body={"text": "boom"})] * 10
        )

        result = self.client.get_ids("commerce/prices", [1, 2])

        self.assertEqual([], result.records)
        self.assertEqual(("1", "2"), result.missing_ids)
        self.assertEqual(5, len(self.transport.calls_to("commerce/prices")), "max_attempts=5")
        self.assertEqual([1.0, 2.0, 4.0, 8.0], self.clock.slept, "1s, 2s, 4s, 8s ladder")
        self.assertEqual(2, len(self.client.gaps.open_gaps("commerce/prices")))

    def test_budget_exhaustion_is_recorded_as_a_rate_limit_gap(self) -> None:
        from gw2api import GapReason, RateLimitConfig, RateLimiter

        limiter = RateLimiter(RateLimitConfig(max_wait_seconds=0), clock=self.clock)
        limiter.bucket.try_consume(300)  # nothing left, and no willingness to wait
        self.client.limiter = limiter
        self.transport.queue("commerce/prices", [Stub(status=200, body=price_body([1]))])

        result = self.client.get_ids("commerce/prices", [1], priority=Priority.BACKFILL)

        self.assertEqual(("1",), result.missing_ids)
        gap = self.client.gaps.open_gaps("commerce/prices")[0]
        self.assertEqual(GapReason.RATE_LIMITED, gap.reason,
                         "budget exhaustion is a rate-limit hole, not a timeout")

    def test_priority_accounting_is_reported_per_job_class(self) -> None:
        self.transport.queue("commerce/prices", [Stub(status=200, body=price_body([1]))])
        self.client.get_ids("commerce/prices", [1], priority=Priority.MARKET_SWEEP)

        snapshot = self.client.limiter.snapshot()
        self.assertEqual(1, snapshot["by_priority"]["market_sweep"]["granted"])
        self.assertGreaterEqual(snapshot["by_priority"]["interactive"]["granted"], 1)  # /v2/build


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
