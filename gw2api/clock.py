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


#: How far this PC's clock may drift from the API's before the API's is used.
SKEW_ALLOWED_SECONDS = 300.0


def local_clock(stamp: object) -> str:
    """"22:55" on this PC's clock, off a stamp the data carries itself - the one
    place a stamp becomes clock words on a screen (block 15, section 1b).

    A stamp is UTC and he is not: the alerts panel once cut "10:10" straight out
    of the stamp of a drop the Drops tab listed at 06:10.  Empty when there is no
    stamp: a screen that invented a time would be the worst kind of wrong.
    """
    if isinstance(stamp, _dt.datetime):
        taken = stamp
    else:
        try:
            taken = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return ""
    if taken.tzinfo is None:
        taken = taken.replace(tzinfo=UTC)
    return f"{taken.astimezone():%H:%M}"


def _taken(stamp: object) -> _dt.datetime | None:
    if isinstance(stamp, _dt.datetime):
        taken = stamp
    else:
        try:
            taken = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    return taken if taken.tzinfo is not None else taken.replace(tzinfo=UTC)


def drop_clock(stamp: object) -> str:
    """"23:15:29": a drop's time on this PC's clock, to the second (block 16,
    section 2; his words: "i NEED the seconds").  Black Box keeps the fraction;
    every screen that shows when a drop landed shows the seconds.  Empty for no
    stamp."""
    taken = _taken(stamp)
    return f"{taken.astimezone():%H:%M:%S}" if taken is not None else ""


def full_stamp(stamp: object) -> str:
    """The hover of a drop's time: the whole stamp with its fraction, on his
    clock and in UTC - "2026-09-09 23:15:29.4409832 your time · 2026-09-10
    03:15:29.4409832 UTC".  The fraction is the stamp's own digits (Black Box
    writes seven; a datetime keeps six)."""
    import re

    text = stamp.isoformat() if isinstance(stamp, _dt.datetime) else str(stamp or "")
    taken = _taken(stamp)
    if taken is None:
        return ""
    found = re.search(r"T\d\d:\d\d:\d\d(\.\d+)", text)
    fraction = found.group(1) if found else ""
    local, utc = taken.astimezone(), taken.astimezone(UTC)
    return (f"{local:%Y-%m-%d %H:%M:%S}{fraction} your time · "
            f"{utc:%Y-%m-%d %H:%M:%S}{fraction} UTC")


def local_day(stamp: object) -> str:
    """"2026-09-20": the day that stamp falls on, on this PC's clock; "" for none."""
    if isinstance(stamp, _dt.datetime):
        taken = stamp
    else:
        try:
            taken = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return ""
    if taken.tzinfo is None:
        taken = taken.replace(tzinfo=UTC)
    return f"{taken.astimezone():%Y-%m-%d}"


class ClockGuard:
    """This PC's clock against the API's, from the Date header every answer carries.

    Within five minutes they are taken to agree and nothing changes.  Beyond
    that, the API's time is the one used: a recorder three hours fast named its
    snapshots and stamped its rows three hours into the future on 16 September,
    and every age on every screen was worked out from the wrong clock.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.skew_seconds = 0.0
        self.since: _dt.datetime | None = None

    def note(self, server_time: _dt.datetime, local_time: _dt.datetime | None = None) -> None:
        local_time = local_time or _dt.datetime.now(tz=UTC)
        difference = (server_time - local_time).total_seconds()
        with self._lock:
            if abs(difference) > SKEW_ALLOWED_SECONDS:
                if self.since is None:
                    self.since = server_time
                self.skew_seconds = difference
            else:
                self.skew_seconds, self.since = 0.0, None

    def note_header(self, value: str | None) -> None:
        if not value:
            return
        try:
            from email.utils import parsedate_to_datetime

            said = parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return
        if said.tzinfo is None:
            said = said.replace(tzinfo=UTC)
        self.note(said)

    def adopt(self, skew_seconds: float, since: _dt.datetime | None) -> None:
        """What another program on this PC measured, for one that asks the API nothing."""
        with self._lock:
            if abs(skew_seconds) > SKEW_ALLOWED_SECONDS:
                self.skew_seconds, self.since = float(skew_seconds), since
            else:
                self.skew_seconds, self.since = 0.0, None

    def now(self) -> _dt.datetime:
        with self._lock:
            skew = self.skew_seconds
        return _dt.datetime.now(tz=UTC) + _dt.timedelta(seconds=skew)

    def words(self) -> str:
        """"this PC's clock is 180 minutes behind the API since 14:58", or ""."""
        with self._lock:
            skew, since = self.skew_seconds, self.since
        if not skew:
            return ""
        minutes = round(abs(skew) / 60)
        way = "behind" if skew > 0 else "ahead of"
        at = since.astimezone().strftime("%H:%M") if since is not None else "?"
        return f"this PC's clock is {minutes:,} minutes {way} the API since {at}"

    def to_health(self) -> dict[str, object] | None:
        with self._lock:
            if not self.skew_seconds:
                return None
            return {"skew_seconds": round(self.skew_seconds, 1),
                    "since": self.since.isoformat() if self.since else None, "words": self.words()}


#: The one guard in this process.  Every GW2 API answer feeds it.
CLOCK_GUARD = ClockGuard()


def utc_now() -> _dt.datetime:
    """UTC now, on the API's clock when this PC's is known to be more than five minutes off."""
    return CLOCK_GUARD.now()


class SystemClock:
    """Real time - set right by the API's clock when this PC's is off by more than five minutes."""

    __slots__ = ()

    def monotonic(self) -> float:
        return time.monotonic()

    def now(self) -> _dt.datetime:
        return CLOCK_GUARD.now()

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
