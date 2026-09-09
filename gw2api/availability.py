"""Known-disabled endpoints and their re-probe schedule.

Some endpoints have been off for years.  Calling them costs a request from a
shared per-IP budget and returns 503 every time, so the client refuses locally
and re-probes on a slow cadence instead of retry-looping.

A 503 seen at runtime feeds back into the same registry: the endpoint is marked
unavailable, and the next call short-circuits until the re-probe window opens.
"""

from __future__ import annotations

import fnmatch
import threading
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, MutableMapping

from .clock import Clock, SystemClock
from .config import CacheConfig

#: Documented as disabled.  Patterns use fnmatch so path parameters are covered.
KNOWN_DISABLED: tuple[str, ...] = (
    "vendors",
    "gemstore/catalog",
    "events",
    "events-state",
    "account/mail",
    "pvp/rewardtracks",
    "wvw/rewardtracks",
    "adventures",
    "adventures/*",
    "characters/*/dungeons",
    "achievements/daily",
    "achievements/daily/tomorrow",
)


@dataclass
class DisabledState:
    endpoint: str
    since_monotonic: float
    last_probe_monotonic: float
    probes: int = 0
    source: str = "observed"  # "known" | "observed"


class AvailabilityRegistry:
    """Tracks which endpoints are disabled and when to try them again."""

    def __init__(
        self,
        config: CacheConfig | None = None,
        *,
        clock: Clock | None = None,
        known: Iterable[str] = KNOWN_DISABLED,
    ) -> None:
        self.config = config or CacheConfig()
        self._clock = clock or SystemClock()
        self._known = tuple(known)
        self._states: MutableMapping[str, DisabledState] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _normalise(endpoint: str) -> str:
        return endpoint.strip("/")

    def is_known_disabled(self, endpoint: str) -> bool:
        target = self._normalise(endpoint)
        return any(fnmatch.fnmatch(target, pattern) for pattern in self._known)

    def matched_pattern(self, endpoint: str) -> str | None:
        target = self._normalise(endpoint)
        for pattern in self._known:
            if fnmatch.fnmatch(target, pattern):
                return pattern
        return None

    def mark_disabled(self, endpoint: str, *, source: str = "observed") -> DisabledState:
        target = self._normalise(endpoint)
        now = self._clock.monotonic()
        with self._lock:
            state = self._states.get(target)
            if state is None:
                state = DisabledState(target, since_monotonic=now, last_probe_monotonic=now, source=source)
                self._states[target] = state
            else:
                state.last_probe_monotonic = now
                state.probes += 1
            return state

    def mark_available(self, endpoint: str) -> None:
        """It answered.  Stop refusing it, even if it is on the known list."""
        with self._lock:
            self._states.pop(self._normalise(endpoint), None)

    def should_skip(self, endpoint: str) -> bool:
        """True when calling would just burn a token on a certain 503."""
        target = self._normalise(endpoint)
        with self._lock:
            state = self._states.get(target)
            if state is None:
                if not self.is_known_disabled(target):
                    return False
                # First encounter with a documented-dead endpoint: register it
                # so the weekly re-probe clock starts now.
                now = self._clock.monotonic()
                self._states[target] = DisabledState(
                    target, since_monotonic=now, last_probe_monotonic=now, source="known"
                )
                return True
            elapsed = self._clock.monotonic() - state.last_probe_monotonic
            return elapsed < self.config.disabled_reprobe_seconds

    def unavailable(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {
                name: {
                    "source": s.source,
                    "probes": s.probes,
                    "seconds_disabled": round(self._clock.monotonic() - s.since_monotonic, 1),
                }
                for name, s in self._states.items()
            }


__all__ = ["AvailabilityRegistry", "DisabledState", "KNOWN_DISABLED"]
