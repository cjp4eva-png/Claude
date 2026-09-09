"""Token bucket, priority queue, budget accounting.

The documented limit is a 300-token burst refilling at 5/second, scoped **per
IP**.  That scope is why only the hub talks to ArenaNet: a laptop and a gaming
PC calling directly are spending the same budget without knowing it, and the
first symptom is a 429 storm on the hub in the middle of a sweep.

Within the hub the budget is split by job class.  Priority is strict - an
interactive question preempts queued batch work - and the low-priority classes
additionally refuse to spend the last of the burst, so a market sweep leaves
headroom for the question a user has not asked yet.

Waiting goes through the injected clock rather than ``time.sleep`` so the whole
scheduler runs in virtual time under test.
"""

from __future__ import annotations

import heapq
import itertools
import threading
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Mapping, MutableMapping

from .clock import Clock, SystemClock
from .config import RateLimitConfig
from .errors import GW2Error


class Priority(IntEnum):
    """Lower sorts first.  Names match the reserve keys in RateLimitConfig."""

    INTERACTIVE = 0    # a user asked a question - preempts batch work
    ACCOUNT_SYNC = 1   # gate on last_modified before spending these
    MARKET_SWEEP = 2   # ~135 requests, runs to completion
    BACKFILL = 3       # yields to everything

    @property
    def key(self) -> str:
        return self.name.lower()


class BudgetExhaustedError(GW2Error):
    """Waited longer than the caller was willing to for a token."""


@dataclass
class PriorityStats:
    granted: int = 0
    tokens_spent: int = 0
    wait_seconds: float = 0.0
    timeouts: int = 0

    def to_dict(self) -> dict[str, float]:
        return {
            "granted": self.granted,
            "tokens_spent": self.tokens_spent,
            "wait_seconds": round(self.wait_seconds, 3),
            "timeouts": self.timeouts,
        }


class TokenBucket:
    """Lazily-refilled token bucket with a floor and a penalty hold."""

    def __init__(
        self,
        capacity: int = 300,
        refill_per_second: float = 5.0,
        *,
        clock: Clock | None = None,
        initial: float | None = None,
    ) -> None:
        if capacity <= 0 or refill_per_second <= 0:
            raise ValueError("capacity and refill_per_second must be positive")
        self.capacity = float(capacity)
        self.refill_per_second = float(refill_per_second)
        self._clock = clock or SystemClock()
        self._tokens = float(capacity if initial is None else initial)
        self._updated = self._clock.monotonic()
        self._hold_until = 0.0
        self._lock = threading.RLock()

    # -- internals ----------------------------------------------------------

    def _refill_locked(self) -> None:
        now = self._clock.monotonic()
        elapsed = now - self._updated
        if elapsed > 0:
            self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_per_second)
            self._updated = now

    # -- public -------------------------------------------------------------

    @property
    def level(self) -> float:
        with self._lock:
            self._refill_locked()
            return self._tokens

    @property
    def held(self) -> bool:
        """True while a 429 penalty is still in force."""
        with self._lock:
            return self._clock.monotonic() < self._hold_until

    def time_until(self, tokens: float = 1.0, floor: float = 0.0) -> float:
        """Seconds until ``tokens`` can be taken while leaving ``floor`` behind."""
        with self._lock:
            self._refill_locked()
            hold = max(0.0, self._hold_until - self._clock.monotonic())
            needed = tokens + floor - self._tokens
            if needed <= 0:
                return hold
            if tokens + floor > self.capacity:
                # Would never be satisfiable; caller's floor is too aggressive.
                raise ValueError(
                    f"cannot take {tokens} tokens above a floor of {floor} "
                    f"from a bucket of capacity {self.capacity}"
                )
            return max(hold, needed / self.refill_per_second)

    def try_consume(self, tokens: float = 1.0, floor: float = 0.0) -> bool:
        with self._lock:
            self._refill_locked()
            if self._clock.monotonic() < self._hold_until:
                return False
            if self._tokens - tokens < floor:
                return False
            self._tokens -= tokens
            return True

    def penalize(self, seconds: float, *, drain: bool = True) -> None:
        """React to a 429: stop issuing tokens for ``seconds``.

        Queued work is not discarded - waiters keep their place and resume when
        the hold expires.  ``drain`` empties the burst as well, because a 429
        means our model of the bucket disagreed with ArenaNet's and theirs wins.
        """
        with self._lock:
            self._refill_locked()
            self._hold_until = max(self._hold_until, self._clock.monotonic() + max(0.0, seconds))
            if drain:
                self._tokens = 0.0


@dataclass(order=True)
class _Ticket:
    priority: int
    seq: int
    cancelled: bool = field(default=False, compare=False)


class RateLimiter:
    """Priority-ordered admission control in front of a shared token bucket."""

    #: Ceiling on a single poll, so a newly-arrived interactive ticket is noticed
    #: promptly by a waiter that had computed a long sleep.
    poll_ceiling = 0.25

    def __init__(
        self,
        config: RateLimitConfig | None = None,
        *,
        clock: Clock | None = None,
        bucket: TokenBucket | None = None,
    ) -> None:
        self.config = config or RateLimitConfig()
        self._clock = clock or SystemClock()
        self.bucket = bucket or TokenBucket(
            self.config.capacity, self.config.refill_per_second, clock=self._clock
        )
        self._queue: list[_Ticket] = []
        self._lock = threading.RLock()
        self._counter = itertools.count()
        self.stats: MutableMapping[Priority, PriorityStats] = {p: PriorityStats() for p in Priority}
        self.rate_limit_hits = 0

    # -- budget -------------------------------------------------------------

    def floor_for(self, priority: Priority) -> float:
        """Tokens this class must leave in the bucket for higher-priority work."""
        return float(self.config.reserves.get(priority.key, 0))

    @property
    def queue_depth(self) -> int:
        with self._lock:
            return sum(1 for t in self._queue if not t.cancelled)

    def queued_by_priority(self) -> dict[Priority, int]:
        with self._lock:
            out = {p: 0 for p in Priority}
            for ticket in self._queue:
                if not ticket.cancelled:
                    out[Priority(ticket.priority)] += 1
            return out

    # -- admission ----------------------------------------------------------

    def _enqueue(self, priority: Priority) -> _Ticket:
        ticket = _Ticket(int(priority), next(self._counter))
        with self._lock:
            heapq.heappush(self._queue, ticket)
        return ticket

    def _dequeue(self, ticket: _Ticket) -> None:
        with self._lock:
            ticket.cancelled = True
            while self._queue and self._queue[0].cancelled:
                heapq.heappop(self._queue)

    def _is_head(self, ticket: _Ticket) -> bool:
        with self._lock:
            while self._queue and self._queue[0].cancelled:
                heapq.heappop(self._queue)
            return bool(self._queue) and self._queue[0] is ticket

    def acquire(
        self,
        priority: Priority = Priority.INTERACTIVE,
        *,
        tokens: int = 1,
        timeout: float | None = None,
    ) -> float:
        """Block until this job may spend ``tokens``.  Returns seconds waited.

        Raises :class:`BudgetExhaustedError` if the wait exceeds ``timeout``
        (default ``RateLimitConfig.max_wait_seconds``).
        """
        limit = self.config.max_wait_seconds if timeout is None else timeout
        floor = self.floor_for(priority)
        started = self._clock.monotonic()
        deadline = started + limit
        ticket = self._enqueue(priority)
        try:
            while True:
                if self._is_head(ticket) and self.bucket.try_consume(tokens, floor=floor):
                    waited = self._clock.monotonic() - started
                    stat = self.stats[priority]
                    stat.granted += 1
                    stat.tokens_spent += tokens
                    stat.wait_seconds += waited
                    return waited
                now = self._clock.monotonic()
                if now >= deadline:
                    self.stats[priority].timeouts += 1
                    raise BudgetExhaustedError(
                        f"waited {now - started:.1f}s for a rate-limit token at "
                        f"priority {priority.name} (queue depth {self.queue_depth}); "
                        f"giving up rather than queueing indefinitely"
                    )
                wait = self.bucket.time_until(tokens, floor=floor)
                self._clock.sleep(max(0.0, min(wait, self.poll_ceiling, deadline - now)))
        finally:
            self._dequeue(ticket)

    def note_rate_limited(self, retry_after: float | None) -> float:
        """Record a 429 and hold the bucket.  Returns the hold length."""
        hold = retry_after if retry_after and retry_after > 0 else 60.0 / self.config.refill_per_second
        with self._lock:
            self.rate_limit_hits += 1
        self.bucket.penalize(hold)
        return hold

    def snapshot(self) -> dict[str, object]:
        """Budget accounting, for the hub's own metrics."""
        return {
            "level": round(self.bucket.level, 2),
            "capacity": self.bucket.capacity,
            "refill_per_second": self.bucket.refill_per_second,
            "held": self.bucket.held,
            "queue_depth": self.queue_depth,
            "rate_limit_hits": self.rate_limit_hits,
            "by_priority": {p.key: s.to_dict() for p, s in self.stats.items()},
        }


__all__ = ["Priority", "TokenBucket", "RateLimiter", "PriorityStats", "BudgetExhaustedError"]
