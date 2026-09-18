"""His trails: a line on one map, drawn by clicking or recorded by walking it.

Step 6, block 8.  A trail is one of his records, like his watch list and his
projects: it carries an id, when it changed and the PC it changed on, it is
written lock-read-merge-write through :mod:`compass.records`, it is published
under ``owner/trails`` and it travels both ways between DEDICATED-PC and a
viewer.  Nothing Compass fetches ever adds one.

One trail is one walk on one map.  The points are continent pixels in walking
order - the same pixels the tiles and the map data are measured in, so a trail
drawn on one PC lands in the same place on the other - and a stop is a point he
named.

The length is said in minutes on foot, because "1,700 pixels" answers nothing.
A continent pixel is a different number of game units on different maps, so the
map's own rectangles are what convert it: never a constant, never a guess.
"""

from __future__ import annotations

import datetime as _dt
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

#: Under the state directory, beside projects and the watch list.
DIRNAME = "trails"
FILENAME = "trails.json"
#: Which record file this is, in compass.records.
KIND = "trails"

#: The colours a trail can be drawn in.  The names travel; the stylesheet turns
#: a name into a colour, so no hex code is ever written down outside tokens.css.
#: Teal first: it is the one the owner picked off the mockup on 18 September.
COLOURS: tuple[str, ...] = ("teal", "amber", "green", "violet", "rose")
DEFAULT_COLOUR = COLOURS[0]

#: How a trail was made.
CLICKED, WALKED = "clicked", "walked"
MADE_BY: tuple[str, ...] = (CLICKED, WALKED)

#: Two points are a line; one point is a place, and places are the map data's job.
FEWEST_POINTS = 2

#: How fast he runs, out of combat, with no swiftness and no mount: the game's
#: own number, game units per second.  A trail's minutes are what a walk of it
#: would take, so this is the walking speed and not a mount's.
UNITS_PER_SECOND = 294.0

#: What the file says about itself, at the top, where he can read it.
WHAT = ("The trails you drew on the map or recorded by walking them. Yours: nothing "
        "Compass fetches ever adds one, and no recorder job ever writes this file.")


def _clean(text: Any, most: int = 120) -> str:
    return " ".join(str(text or "").split())[:most]


@dataclass
class Stop:
    """A point he named, by its place in the trail's own list of points."""

    at: int
    name: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"at": int(self.at), "name": self.name, "note": self.note}

    @classmethod
    def read(cls, row: Mapping[str, Any]) -> "Stop":
        return cls(at=int(row["at"]), name=_clean(row.get("name")),
                   note=_clean(row.get("note"), 400))


@dataclass
class Trail:
    """One trail: where it is, what it is called, and the line itself."""

    map_id: int
    name: str = ""
    points: list[list[float]] = field(default_factory=list)
    stops: list[Stop] = field(default_factory=list)
    colour: str = DEFAULT_COLOUR
    loop: bool = False
    numbers: bool = True
    shown: bool = True
    made_by: str = CLICKED
    #: The stamps every record carries.  records.save_merged fills them in.
    id: str = ""
    changed_at: str = ""
    changed_on: str = ""

    # -- reading and writing -------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        said: dict[str, Any] = {
            "map_id": int(self.map_id), "name": self.name, "colour": self.colour,
            "points": [[float(x), float(y)] for x, y in self.points],
            "stops": [s.to_dict() for s in self.stops],
            "loop": bool(self.loop), "numbers": bool(self.numbers),
            "shown": bool(self.shown), "made_by": self.made_by,
        }
        for stamp in ("id", "changed_at", "changed_on"):
            if getattr(self, stamp):
                said[stamp] = getattr(self, stamp)
        return said

    @classmethod
    def read(cls, row: Mapping[str, Any]) -> "Trail":
        points: list[list[float]] = []
        for point in row.get("points") or ():
            try:
                x, y = float(point[0]), float(point[1])
            except (IndexError, KeyError, TypeError, ValueError):
                continue
            if math.isfinite(x) and math.isfinite(y):
                points.append([x, y])
        stops: list[Stop] = []
        for stop in row.get("stops") or ():
            try:
                read = Stop.read(stop)
            except (KeyError, TypeError, ValueError):
                continue
            # A stop past the end of the line is not a stop; a file half-written
            # by an older Compass must never make the map draw off the edge.
            if 0 <= read.at < len(points):
                stops.append(read)
        colour = str(row.get("colour") or DEFAULT_COLOUR)
        made = str(row.get("made_by") or CLICKED)
        return cls(
            map_id=int(row["map_id"]),
            name=_clean(row.get("name")),
            points=points,
            stops=stops,
            colour=colour if colour in COLOURS else DEFAULT_COLOUR,
            loop=bool(row.get("loop")),
            numbers=bool(row.get("numbers", True)),
            shown=bool(row.get("shown", True)),
            made_by=made if made in MADE_BY else CLICKED,
            id=str(row.get("id") or ""),
            changed_at=str(row.get("changed_at") or ""),
            changed_on=str(row.get("changed_on") or ""),
        )

    # -- what it is worth ----------------------------------------------------

    @property
    def enough(self) -> bool:
        """Two points or it is not a trail, and it is not saved."""
        return len(self.points) >= FEWEST_POINTS

    def pixels(self) -> float:
        """How long the line is, in continent pixels; the closing leg counts when
        it is a loop."""
        legs = list(zip(self.points, self.points[1:]))
        if self.loop and len(self.points) >= FEWEST_POINTS:
            legs.append((self.points[-1], self.points[0]))
        return sum(math.dist(a, b) for a, b in legs)

    def seconds(self, units_per_pixel: float) -> float:
        """How long walking it would take, at the game's own out-of-combat speed."""
        return self.pixels() * float(units_per_pixel) / UNITS_PER_SECOND

    def first_point(self) -> list[float] | None:
        return list(self.points[0]) if self.points else None


def units_per_pixel(map_rect: Iterable[Iterable[float]],
                    continent_rect: Iterable[Iterable[float]]) -> float:
    """How many game units one continent pixel is, on THIS map.

    It is 24 on Queensdale and on Sandswept Isles and 12 on Mistlock Sanctuary,
    so it is worked out per map from the map's own two rectangles and never
    assumed.  The width is used rather than the height because they agree, and
    a rectangle of no width would be a map with no map in it.
    """
    (mleft, _mbottom), (mright, _mtop) = ((float(a), float(b)) for a, b in map_rect)
    (cleft, _ctop), (cright, _cbottom) = ((float(a), float(b)) for a, b in continent_rect)
    wide = abs(cright - cleft)
    return abs(mright - mleft) / wide if wide else 0.0


def minutes_on_foot(seconds: float) -> int:
    """Rounded up: half a minute of walking is a minute of his time."""
    return int(math.ceil(max(0.0, seconds) / 60.0))


# ------------------------------------------------------------------ the file --

class Trails:
    """His trails, and the ways they change.

    The same shape as his watch list: read whole or not at all, never an empty
    list for a file that failed to read, and every write lock-read-merge-write.
    """

    def __init__(self, state_dir: str | Path) -> None:
        self.state_dir = Path(state_dir)
        self.trails: list[Trail] = []
        #: "your trails are unreadable since 10:07; the copy from 10:06 is being used".
        self.unreadable = ""
        self.from_a_broken_file = False
        self.records_seen: Any = None
        self.load()

    # -- where it lives ------------------------------------------------------

    @property
    def path(self) -> Path:
        return self.state_dir / DIRNAME / FILENAME

    def load(self) -> None:
        from .wholefile import read_whole

        self.trails = []
        read = read_whole(self.path, what="your trails")
        if read.missing:
            return
        self.unreadable = read.words("your trails")
        self.from_a_broken_file = bool(read.broken) and not read.usable
        raw = read.data if isinstance(read.data, dict) else {}
        from . import records

        self.records_seen = records.note_loaded(self.path, raw, KIND)
        for row in raw.get("trails") or ():
            try:
                self.trails.append(Trail.read(row))
            except (KeyError, TypeError, ValueError):
                continue

    def save(self) -> Path:
        from . import records
        from .wholefile import RefusedOverABrokenFile

        if self.from_a_broken_file:
            raise RefusedOverABrokenFile(f"{self.unreadable}; nothing is saved over it")
        return records.save_merged(self.path, {
            "what": WHAT,
            "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
            "trails": [t.to_dict() for t in self.trails],
        }, kind=KIND, before=self.records_seen).path

    # -- what he does to them ------------------------------------------------

    def on_map(self, map_id: Any) -> list[Trail]:
        """Every trail of one map, oldest first: the order he made them in."""
        return [t for t in self.trails if t.map_id == int(map_id)]

    def find(self, trail_id: str) -> Trail | None:
        return next((t for t in self.trails if t.id == str(trail_id)), None)

    def add(self, trail: Trail) -> Trail:
        """One trail.  Fewer than two points is not a trail and is refused."""
        if not trail.enough:
            raise ValueError(TOO_SHORT)
        if trail.colour not in COLOURS:
            raise ValueError(NOT_A_COLOUR.format(colour=trail.colour))
        if not trail.name:
            trail.name = self.a_name_for(trail.map_id)
        # Its id is given here rather than by the write, so what the window hands
        # back names the trail it just saved - the watch list does the same.
        from . import records

        trail.id = trail.id or records.new_id()
        self.trails.append(trail)
        self.save()
        return trail

    def replace(self, trail_id: str, trail: Trail) -> Trail:
        """The same trail, drawn again: its id and its place in the list are kept."""
        found = self.find(trail_id)
        if found is None:
            raise ValueError(NO_SUCH_TRAIL)
        if not trail.enough:
            raise ValueError(TOO_SHORT)
        trail.id = found.id
        trail.name = trail.name or found.name
        self.trails[self.trails.index(found)] = trail
        self.save()
        return trail

    def rename(self, trail_id: str, name: str) -> Trail:
        found = self.find(trail_id)
        if found is None:
            raise ValueError(NO_SUCH_TRAIL)
        found.name = _clean(name) or found.name
        self.save()
        return found

    def show(self, trail_id: str, shown: bool) -> Trail:
        found = self.find(trail_id)
        if found is None:
            raise ValueError(NO_SUCH_TRAIL)
        found.shown = bool(shown)
        self.save()
        return found

    def remove(self, trail_id: str) -> Trail:
        """Gone, and gone on the other PC too: what is left behind is a tombstone."""
        found = self.find(trail_id)
        if found is None:
            raise ValueError(NO_SUCH_TRAIL)
        self.trails.remove(found)
        self.save()
        return found

    def a_name_for(self, map_id: Any, map_name: str = "") -> str:
        """"Trail 3 on Sandswept Isles" - the next number on that map."""
        taken = len(self.on_map(map_id)) + 1
        where = map_name or f"map {int(map_id)}"
        return NAMED.format(number=taken, map=where)


#: A trail he did not name.
NAMED = "Trail {number} on {map}"
#: What is refused, and why, in the words the window shows.
TOO_SHORT = "a trail needs at least two points"
NOT_A_COLOUR = "{colour} is not one of the trail colours"
NO_SUCH_TRAIL = "that trail is not on this computer"


__all__ = ["Trail", "Stop", "Trails", "COLOURS", "DEFAULT_COLOUR", "CLICKED", "WALKED",
           "MADE_BY", "FEWEST_POINTS", "UNITS_PER_SECOND", "DIRNAME", "FILENAME", "KIND",
           "units_per_pixel", "minutes_on_foot", "WHAT", "NAMED", "TOO_SHORT",
           "NOT_A_COLOUR", "NO_SUCH_TRAIL"]
