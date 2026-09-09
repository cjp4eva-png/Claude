"""Injectable time source.

Every module that waits (rate limiter, retry backoff, cache TTLs, key health
windows) takes a :class:`Clock` instead of calling :mod:`time` directly.  That
is what makes the test suite deterministic and instant: swap in
:class:`ManualClock` and a five-step backoff ladder costs no wall-clock time.
"""

from __future__ import annotations

import datetime as _dt
import threading
import time
from typing import Protocol, runtime_checkable

UTC = _dt.timezone.utc


@runtime_checkable
class Clock(Protocol):
    """Time source: a monotonic reading for durations, a wall clock for records."""

    def monotonic(self) -> float:
        """Seconds from an arbitrary origin; only differences are meaningful."""

    def now(self) -> _dt.datetime:
        """Timezone-aware UTC wall-clock time, used for ``observed_at`` stamps."""

    def sleep(self, seconds: float) -> None:
        """Block for ``seconds`` (virtual time under :class:`ManualClock`)."""

    def wait(self, seconds: float, event: "threading.Event | None" = None) -> bool:
        """Sleep, but wake early if ``event`` is set.  True if it was set.

        This is what a long-running loop waits on: a plain sleep would ignore a
        stop request until it finished, and a plain ``Event.wait`` would ignore
        the injected clock and make the loop untestable."""


class SystemClock:
    """Real time."""

    __slots__ = ()

    def monotonic(self) -> float:
        return time.monotonic()

    def now(self) -> _dt.datetime:
        return _dt.datetime.now(tz=UTC)

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)

    def wait(self, seconds: float, event: threading.Event | None = None) -> bool:
        if event is None:
            self.sleep(seconds)
            return False
        return event.wait(max(0.0, seconds))


class ManualClock:
    """Virtual time under test control.

    ``sleep`` advances the clock instead of blocking, so code that waits for a
    token or a backoff delay runs at full speed while still exercising the real
    waiting logic.  Thread-safe, because the rate limiter is.
    """

    def __init__(self, start: _dt.datetime | None = None, monotonic: float = 0.0) -> None:
        self._wall = start or _dt.datetime(2024, 1, 1, tzinfo=UTC)
        self._mono = float(monotonic)
        self._lock = threading.RLock()
        self.slept: list[float] = []

    def monotonic(self) -> float:
        with self._lock:
            return self._mono

    def now(self) -> _dt.datetime:
        with self._lock:
            return self._wall

    def sleep(self, seconds: float) -> None:
        if seconds <= 0:
            return
        with self._lock:
            self.slept.append(seconds)
        self.advance(seconds)

    def wait(self, seconds: float, event: threading.Event | None = None) -> bool:
        """Virtual time passes instantly; an already-set event still wins."""
        if event is not None and event.is_set():
            return True
        self.sleep(seconds)
        return bool(event is not None and event.is_set())

    def advance(self, seconds: float) -> None:
        """Move both the monotonic and wall clocks forward."""
        with self._lock:
            self._mono += seconds
            self._wall += _dt.timedelta(seconds=seconds)


__all__ = ["Clock", "SystemClock", "ManualClock", "UTC"]
