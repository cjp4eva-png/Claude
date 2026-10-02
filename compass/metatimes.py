"""When a meta next starts, out of the timers feed already on his disk.

Not read since block 40 (section 5): the puller pulls the feed no more, and when a meta runs comes from
the event schedule with Compass's own additions (``compass.everywhere.Everywhere.meta_window``).  What is
kept here is ``Window``, the shape a meta's run is told in, and the rules below, read by no program.

His words, 20 September: *"you should tell me WHAT TIME THE METAS HAPPEN AND HOW
LONG I HAVE UNTIL THEY START ... this is where we use this information"*, and:
*"we already have them somewhere but havent understood what the information
means."*

``reference/gw2app/feeds/timers.json`` holds the schedule as rules rather than
times::

    {"name": "Amnytas", "events": [{"occurrence": [{"every": {"hour": 2},
                                                    "startAt": {}}],
                                    "phases": [{"name": "Defense of Amnytas",
                                                "offset": {},
                                                "duration": {"minute": 25},
                                                "waypoint": "[&BDQOAAA=]"}]}]}

which reads: the map's meta starts every two hours on the hour, the phase
called "Defense of Amnytas" starts with it and runs twenty-five minutes, and
its waypoint is that code.  Nothing in Compass turned those rules into a time
before this; this does, and nothing else here knows about metas at all - which
meta pays which chest is ``compass.sources.wiki_metas``, and what a row says
about it is the plan's business.

Every time here is in UTC, like the feed.  Whoever shows one turns it into his
own clock, the way every other screen does.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

#: A day, in minutes: the longest period the feed uses.
A_DAY = 24 * 60


@dataclass(frozen=True)
class Window:
    """One run of one meta: when it starts, how long it lasts, and where."""

    meta: str
    map: str
    starts: _dt.datetime
    minutes: int = 0
    every_minutes: int = 0
    waypoint: str = ""

    @property
    def ends(self) -> _dt.datetime:
        return self.starts + _dt.timedelta(minutes=self.minutes or 0)

    def on_now(self, now: _dt.datetime) -> bool:
        return self.starts <= now < self.ends

    def when(self, now: _dt.datetime) -> str:
        """"on now" or "next at 22:30", in his own clock."""
        return "on now" if self.on_now(now) else f"next at {self.starts.astimezone():%H:%M}"

    def how_long_until(self, now: _dt.datetime) -> str:
        """"in 1 h 12 m", "starting now" inside its last minute, or "" while
        it is on.  "(in 0 m)" was the old words for a meta starting this minute
        (block 12, section 6g)."""
        if self.on_now(now):
            return ""
        left = int((self.starts - now).total_seconds() // 60)
        if left < 0:
            return ""
        if left < 1:
            return "starting now"
        if left < 60:
            return f"in {left} m"
        return f"in {left // 60} h {left % 60:02d} m"

    def how_often(self) -> str:
        """"every 2 hours", in a few words."""
        if not self.every_minutes:
            return ""
        if self.every_minutes % 60 == 0:
            hours = self.every_minutes // 60
            return f"every {hours} hour" + ("" if hours == 1 else "s")
        return f"every {self.every_minutes} minutes"


def _minutes(raw: Mapping[str, Any] | None) -> int:
    """``{"hour": 2, "minute": 30}`` as minutes."""
    if not isinstance(raw, Mapping):
        return 0
    return int(raw.get("hour") or 0) * 60 + int(raw.get("minute") or 0)


def _next_start(period: int, anchor: int, now: _dt.datetime) -> _dt.datetime:
    """The next time on a series that runs every ``period`` minutes from ``anchor``."""
    midnight = now.astimezone(_dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    start = midnight + _dt.timedelta(minutes=anchor)
    if period <= 0:
        return start if start >= now else start + _dt.timedelta(days=1)
    # Back up a day first: a series anchored at 01:00 has a run at 23:00 of the
    # day before when it repeats every two hours.
    start -= _dt.timedelta(days=1)
    ahead = int((now - start).total_seconds() // 60)
    return start + _dt.timedelta(minutes=((ahead // period) + 1) * period)


def _running_now(period: int, anchor: int, now: _dt.datetime, minutes: int) -> _dt.datetime | None:
    """The start of a run that is on right now, if one is."""
    if minutes <= 0:
        return None
    nxt = _next_start(period, anchor, now)
    before = nxt - _dt.timedelta(minutes=period or A_DAY)
    return before if before <= now < before + _dt.timedelta(minutes=minutes) else None


def windows(feed: Mapping[str, Any] | None, now: _dt.datetime) -> list[Window]:
    """Every meta the feed knows, with the run it is in or the one coming."""
    found: list[Window] = []
    sections = (feed or {}).get("sections") if isinstance(feed, Mapping) else None
    for section in sections or ():
        for timer in (section or {}).get("timers") or ():
            where = str((timer or {}).get("name") or "")
            for event in (timer or {}).get("events") or ():
                for rule in (event or {}).get("occurrence") or ():
                    period = _minutes((rule or {}).get("every"))
                    anchor = _minutes((rule or {}).get("startAt"))
                    for phase in (event or {}).get("phases") or ():
                        name = str((phase or {}).get("name") or "")
                        if not name:
                            continue
                        offset = _minutes((phase or {}).get("offset"))
                        length = _minutes((phase or {}).get("duration"))
                        on = _running_now(period, anchor + offset, now, length)
                        start = on or _next_start(period, anchor + offset, now)
                        found.append(Window(meta=name, map=where, starts=start, minutes=length,
                                            every_minutes=period,
                                            waypoint=str((phase or {}).get("waypoint") or "")))
    return found


def _key(name: str) -> str:
    said = re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).strip()
    return said[4:] if said.startswith("the ") else said


def for_meta(feed: Mapping[str, Any] | None, name: str, now: _dt.datetime) -> Window | None:
    """The next run of one meta, by its own name.

    The names do not always match to the letter - the wiki calls it "The
    Defense of Amnytas" and the feed calls the phase "Defense of Amnytas" - so
    a leading "the" and the punctuation are ignored, and nothing else is.
    """
    wanted = _key(name)
    if not wanted:
        return None
    for window in windows(feed, now):
        if _key(window.meta) == wanted:
            return window
    return None


def for_map(feed: Mapping[str, Any] | None, name: str, now: _dt.datetime) -> Window | None:
    """The next run on one map, where the meta's own name is not known."""
    wanted = _key(name)
    if not wanted:
        return None
    for window in windows(feed, now):
        if _key(window.map) == wanted:
            return window
    return None


__all__ = ["Window", "windows", "for_meta", "for_map"]
