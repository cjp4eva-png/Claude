"""How old a number is, in the words every screen uses for it.

The money on a plan is not one price: it is the gold prices the recorder last
swept and the currency rates worked out from some earlier sweep.  A figure is
only as fresh as the oldest thing under it, so that is what is shown, and it is
shown rather than left to be assumed.  "Three days old and unlabelled" was the
state the audit found the plan's money in.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any

#: A kept answer served while it is worked out again behind the screen: the plans'
#: money (block 22, section 3b) and the Market's flips (block 23, section 2).
AS_OF_AGAIN = "as of {clock}, being worked out again"
#: What a money line says while a currency it spends is still being worked out.
#: Never a blank and never nought: nought is a price, and this is an absence.
BEING_WORKED_OUT = "currency values being worked out"
#: What a money line says when nothing on record says when its prices were taken.
NO_PRICES = "prices: nothing on record says when these were taken"
#: ...and what it says when there are prices, with when they were taken.
FROM = "prices from {clock}, {age}"


#: A stamp later than this PC's clock.  Never a negative age, and never "just
#: now" for something whose time has not come on this PC.
AHEAD = "at {clock} (ahead of this PC's clock)"
#: How far ahead a stamp may be before it is said as ahead: a second or two is
#: two clocks agreeing.
AHEAD_SECONDS = 60.0


def ahead_words(stamp: Any, now: _dt.datetime | None = None) -> str:
    """"at 17:58 (ahead of this PC's clock)" for a stamp in this PC's future, else ""."""
    try:
        taken = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return ""
    if taken.tzinfo is None:
        taken = taken.replace(tzinfo=_dt.timezone.utc)
    now = now or _now()
    if (taken - now).total_seconds() <= AHEAD_SECONDS:
        return ""
    return AHEAD.format(clock=f"{taken.astimezone():%H:%M}")


def _now() -> _dt.datetime:
    from gw2api.clock import utc_now

    return utc_now()


def age_words(minutes: float | None) -> str:
    """"just now", "12 min ago", "3.1 h ago" - the same ladder the rest uses."""
    if minutes is None:
        return "not recorded"
    if minutes < 1.5:
        return "just now"
    if minutes < 90:
        from ..words import minutes_ago  # the one rounding: down (block 35, 7c)
        return minutes_ago(minutes)
    if minutes < 48 * 60:
        return f"{minutes / 60:.1f} h ago"
    return f"{minutes / 1440:.1f} days ago"


def clock(stamp: Any) -> str:
    """"22:55", on his own clock, off a stamp the data carries itself.

    Empty when there is no stamp: a screen that invented a time for a read that
    never happened would be the worst kind of wrong.  The one clock every
    screen uses lives in gw2api.clock (block 15, section 1b).
    """
    from gw2api.clock import local_clock

    return local_clock(stamp)


def when(stamp: str, now: _dt.datetime | None = None, working: bool = False) -> str:
    """"prices from 12:05, 3 minutes ago", off a stamp the data carries itself.

    The clock is his own, because the stamp is UTC and he is not.  A stamp that
    cannot be read says so: a money line that quietly dropped its age would be
    the thing this exists to prevent.
    """
    if working:
        return BEING_WORKED_OUT
    if not stamp:
        return NO_PRICES
    try:
        taken = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return NO_PRICES
    if taken.tzinfo is None:
        taken = taken.replace(tzinfo=_dt.timezone.utc)
    now = now or _now()
    ahead = ahead_words(stamp, now)
    if ahead:
        return f"prices {ahead}"
    minutes = max(0.0, (now - taken).total_seconds() / 60)
    return FROM.format(clock=f"{taken.astimezone():%H:%M}", age=age_words(minutes))


__all__ = ["age_words", "clock", "when", "ahead_words", "NO_PRICES", "FROM", "BEING_WORKED_OUT", "AHEAD",
           "AS_OF_AGAIN"]
