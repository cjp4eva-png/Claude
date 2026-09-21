"""The stars he puts on gem store things: a watch list of his (block 13, section 5).

His pick, 20 September: "i definitely want the star to add them to a 'watch
list' and compass will remind me in the appointment section", and on how long
before: "make it a month please".

One thing per record, known by the catalogue's GUID (by its name for a thing the
catalogue does not have), with the name as it read when he starred it, on or
off, when, and on which PC.  Taking a star off is a record too - never a
deletion - so the two PCs agree: the latest act on a thing wins.  And the
record's id is made from the thing's key, so a star pressed on each PC for the
same thing is one record, not two.

It is a record kind like the price watch ("watch"): saved through
``records.save_merged`` (lock, read, merge, write), journalled on a viewer,
merged on the recording PC, published back with his owner files.  A PC whose
Compass does not know the kind waits at its line and loses nothing (block 9,
section 1) - which is why the recorder is restarted first.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

DIRNAME = "market"
FILENAME = "gemstore-stars.json"
KIND = "stars"


def star_id(key: str) -> str:
    """The record's id, the same on every PC for the same thing."""
    return "star-" + hashlib.sha1(str(key).encode("utf-8")).hexdigest()[:12]


@dataclass
class Star:
    key: str
    name: str
    on: bool = True
    at: str = ""
    machine: str = ""

    @property
    def id(self) -> str:
        return star_id(self.key)

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "key": self.key, "name": self.name, "on": bool(self.on), "at": self.at,
                "machine": self.machine}

    @classmethod
    def read(cls, row: dict[str, Any]) -> "Star":
        return cls(key=str(row.get("key") or ""), name=str(row.get("name") or ""), on=bool(row.get("on")),
                   at=str(row.get("at") or ""), machine=str(row.get("machine") or ""))


class Stars:
    """His stars, from his file; every press goes through the one door his files use."""

    def __init__(self, state_dir: str | Path) -> None:
        self.state_dir = Path(state_dir)
        self.stars: dict[str, Star] = {}
        self.records_seen: Any = None
        self.load()

    @property
    def path(self) -> Path:
        return self.state_dir / DIRNAME / FILENAME

    def load(self) -> None:
        from . import records

        self.stars = {}
        if not self.path.is_file():
            return
        raw = records.read_payload(self.path, KIND)
        self.records_seen = records.note_loaded(self.path, raw, KIND)
        for row in records.records_in(raw, KIND).values():
            star = Star.read(row)
            if not star.key:
                continue
            kept = self.stars.get(star.key)
            # Two records of one thing (a file from before the ids were made from
            # the key): the latest act wins.
            if kept is None or str(row.get("changed_at") or star.at) >= kept.at:
                self.stars[star.key] = star

    def set(self, key: str, name: str, on: bool, *, now: _dt.datetime | None = None,
            machine: str | None = None) -> Star:
        """A press on the star: on or off, now, on this PC."""
        from . import records

        if not str(key or "").strip():
            raise ValueError("a star needs the thing it is on")
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        kept = self.stars.get(key)
        star = Star(key=key, name=name or (kept.name if kept else key), on=bool(on), at=now.isoformat(),
                    machine=machine or records.machine_now())
        self.stars[key] = star
        records.save_merged(self.path, {
            "what": "The gem store things you starred, on or off, and when: Compass reminds you of them in "
                    "Appointments from a month before they arrive. Yours: nothing Compass fetches writes here.",
            "written_at": now.isoformat(),
            "stars": [one.to_dict() for one in self.stars.values()],
        }, kind=KIND, before=self.records_seen)
        self.load()
        return star

    def watched(self) -> list[Star]:
        """The stars that are on."""
        return [star for star in self.stars.values() if star.on]

    def keys(self) -> set[str]:
        return {star.key for star in self.watched()}


def watched_keys(stars: Iterable[Star]) -> set[str]:
    return {star.key for star in stars if star.on}


__all__ = ["Star", "Stars", "star_id", "watched_keys", "DIRNAME", "FILENAME", "KIND"]
