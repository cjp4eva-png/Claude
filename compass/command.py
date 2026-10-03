"""The Command Center's own two things: what he pinned, and what he listed.

Everything else on that screen is read from somewhere that already exists - the
plans, the account, the Estreya schedule.  These two are his:

``pins``
    Appointments he always runs: a meta, a world boss, a convergence, a festival
    event, today's fractals, a dungeon.  Pinned by searching over what the data
    already knows, never typed free.
``activities``
    Today's checklist, his half of it.  Map chests, world bosses, fractals,
    dungeons and raids are searchable and the API ticks them once chosen;
    anything in his own words is his to tick, because the API cannot see it.

One file, under state, permanent: nothing a refresh does can touch it, and the
only thing that ever changes it is him.
"""

from __future__ import annotations

import datetime as _dt
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from gw2api.storage import replace_patiently

DIRNAME = "command-center"
FILENAME = "mine.json"

#: How often a thing on his list comes round.
CADENCES: tuple[str, ...] = ("daily", "weekly", "once")

#: What a listed activity can be, and who ticks it.  The first five are things
#: the API can see once he has chosen them; his own words it cannot.
API_KINDS: tuple[str, ...] = ("map chest", "world boss", "fractal", "dungeon", "raid", "rift")
OWN_WORDS = "your own words"

WHAT = ("What you pinned to the Command Center, and the activities you listed. Yours: nothing "
        "Compass fetches ever changes this file.")

#: A map he marked "every waypoint here is yours" on the Command Center's map box (block 44, section 3): a pin of its
#: own kind, keyed "map:<id>" - his own word, kept with his pins and travelling between his PCs as they do (no new
#: record kind) - never an appointment.  The route counts every waypoint of such a map as his.
WAYPOINTS_KIND = "waypoints"
#: ...and the pin's own name: one per map.
WAYPOINTS_WHAT = "every waypoint here is yours: {map}"


#: The game's resets, which his own list follows (his decision, 16 September):
#: the daily at 00:00 UTC and the weekly on Monday at 07:30 UTC.  They were this
#: PC's midnight and its ISO week, which is not when the game's day turns over.
#: The rule itself lives in compass.resets alone since block 40 (section 2): this
#: file kept a second copy of it.


def today(now: _dt.datetime | None = None) -> str:
    """The game's day: the UTC date, which turns over at the daily reset (``resets.day_key``)."""
    from .resets import day_key

    return day_key(now)


def _week(now: _dt.datetime | None = None) -> str:
    """The game's week: it turns over on Monday at 07:30 UTC (``resets.week_key``)."""
    from .resets import week_key

    return week_key(now)


@dataclass
class Activity:
    """One thing on his list, and when it comes round."""

    id: str
    what: str
    kind: str = OWN_WORDS          # one of API_KINDS, or his own words
    cadence: str = "daily"         # daily | weekly | once
    at: str = ""                   # "20:00", when it has a time
    key: str = ""                  # the API's own id for it, when it has one
    added_at: str = ""
    #: The days (or weeks, or the one time) he has ticked it himself.
    ticks: list[str] = field(default_factory=list)

    @property
    def by_the_api(self) -> bool:
        return self.kind in API_KINDS and bool(self.key)

    def period(self, now: _dt.datetime | None = None) -> str:
        return _week(now) if self.cadence == "weekly" else ("once" if self.cadence == "once"
                                                            else today(now))

    def ticked(self, now: _dt.datetime | None = None) -> bool:
        return self.period(now) in self.ticks

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "what": self.what, "kind": self.kind, "cadence": self.cadence,
                "at": self.at, "key": self.key, "added_at": self.added_at, "ticks": list(self.ticks)}


@dataclass
class Pin:
    """An appointment he always runs."""

    id: str
    what: str
    kind: str = "event"            # event | boss | fractal | dungeon
    key: str = ""
    added_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "what": self.what, "kind": self.kind, "key": self.key,
                "added_at": self.added_at}


class Mine:
    """His pins and his list, in one file he can read."""

    def __init__(self, pins: Iterable[Pin] = (), activities: Iterable[Activity] = (),
                 path: Path | None = None) -> None:
        self.pins: list[Pin] = list(pins)
        self.activities: list[Activity] = list(activities)
        self.path = path
        #: "your own list is unreadable since 10:07; the copy from 10:06 is being used".
        self.unreadable = ""
        #: The file did not read and no whole copy was found: never saved over it.
        self.from_a_broken_file = False

    # -- the file -----------------------------------------------------------

    @classmethod
    def file(cls, state_dir: str | Path) -> Path:
        return Path(state_dir) / DIRNAME / FILENAME

    @classmethod
    def load(cls, state_dir: str | Path) -> "Mine":
        """His list, or its newest whole copy; never an empty list for a file that did not read."""
        from .wholefile import read_whole

        path = cls.file(state_dir)
        read = read_whole(path, what="your own list")
        if read.missing:
            return cls(path=path)
        raw = read.data if isinstance(read.data, Mapping) else {}
        from . import records

        seen = records.note_loaded(path, raw, "mine")
        pins = [Pin(**{k: v for k, v in row.items() if k in Pin.__dataclass_fields__})
                for row in raw.get("pins") or () if isinstance(row, Mapping) and row.get("id")]
        activities = [Activity(**{k: v for k, v in row.items() if k in Activity.__dataclass_fields__})
                      for row in raw.get("activities") or ()
                      if isinstance(row, Mapping) and row.get("id")]
        mine = cls(pins, activities, path=path)
        mine.records_seen = seen
        mine.unreadable = read.words("your own list")
        mine.from_a_broken_file = bool(read.broken) and not read.usable
        return mine

    def save(self) -> Path | None:
        from . import records
        from .wholefile import RefusedOverABrokenFile

        if self.path is None:
            return None
        if self.from_a_broken_file:
            raise RefusedOverABrokenFile(f"{self.unreadable}; nothing is saved over it")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"what": WHAT,
                   "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
                   "pins": [p.to_dict() for p in self.pins],
                   "activities": [a.to_dict() for a in self.activities]}
        records.save_merged(self.path, payload, kind="mine", before=getattr(self, "records_seen", None))
        self.unreadable = ""
        return self.path

    # -- changing it --------------------------------------------------------

    def pin(self, what: str, *, kind: str = "event", key: str = "",
            now: _dt.datetime | None = None) -> Pin:
        if not str(what or "").strip():
            raise ValueError("say what to pin")
        found = next((p for p in self.pins if p.what.lower() == what.strip().lower()), None)
        if found is not None:
            return found
        made = Pin(id=uuid.uuid4().hex[:12], what=what.strip(), kind=kind, key=str(key or ""),
                   added_at=(now or _dt.datetime.now(tz=_dt.timezone.utc)).isoformat())
        self.pins.append(made)
        self.save()
        return made

    def unpin(self, pin_id: str) -> bool:
        before = len(self.pins)
        self.pins = [p for p in self.pins if p.id != str(pin_id)]
        if len(self.pins) != before:
            self.save()
        return len(self.pins) != before

    def add(self, what: str, *, kind: str = OWN_WORDS, cadence: str = "daily", at: str = "",
            key: str = "", now: _dt.datetime | None = None) -> Activity:
        if not str(what or "").strip():
            raise ValueError("say what the activity is")
        if cadence not in CADENCES:
            raise ValueError(f"how often must be one of: {', '.join(CADENCES)}")
        found = next((a for a in self.activities if a.what.lower() == what.strip().lower()), None)
        if found is not None:
            return found
        made = Activity(id=uuid.uuid4().hex[:12], what=what.strip(), kind=kind, cadence=cadence,
                        at=str(at or ""), key=str(key or ""),
                        added_at=(now or _dt.datetime.now(tz=_dt.timezone.utc)).isoformat())
        self.activities.append(made)
        self.save()
        return made

    def remove(self, activity_id: str) -> bool:
        before = len(self.activities)
        self.activities = [a for a in self.activities if a.id != str(activity_id)]
        if len(self.activities) != before:
            self.save()
        return len(self.activities) != before

    def unlocked_maps(self) -> set[int]:
        """The maps he marked "every waypoint here is yours" (block 44, section 3)."""
        found: set[int] = set()
        for pin in self.pins:
            number = str(pin.key or "").partition(":")[2]
            if pin.kind == WAYPOINTS_KIND and str(pin.key).startswith("map:") and number.isdigit():
                found.add(int(number))
        return found

    def mark_unlocked(self, map_id: int, map_name: str, on: bool) -> bool:
        """Mark a map "every waypoint here is yours", or take the mark away; True when something changed."""
        key = f"map:{int(map_id)}"
        found = [p for p in self.pins if p.kind == WAYPOINTS_KIND and p.key == key]
        if on and not found:
            self.pin(WAYPOINTS_WHAT.format(map=map_name or map_id), kind=WAYPOINTS_KIND, key=key)
            return True
        if not on and found:
            for pin in found:
                self.unpin(pin.id)
            return True
        return False

    def tick(self, activity_id: str, *, done: bool = True, now: _dt.datetime | None = None) -> Activity | None:
        found = next((a for a in self.activities if a.id == str(activity_id)), None)
        if found is None:
            return None
        period = found.period(now)
        if done and period not in found.ticks:
            found.ticks.append(period)
        if not done:
            found.ticks = [t for t in found.ticks if t != period]
        self.save()
        return found


__all__ = ["Mine", "Activity", "Pin", "CADENCES", "API_KINDS", "OWN_WORDS", "DIRNAME", "FILENAME",
           "WHAT", "today", "WAYPOINTS_KIND", "WAYPOINTS_WHAT"]
