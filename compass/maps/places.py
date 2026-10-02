"""The fixed places on a map, from the map data already on this PC.

``api-continents`` carries, for every map of every floor, the waypoints, vistas
and landmarks, the hero challenges, the mastery points, the hearts, the
adventures and the sector names, each at a coordinate in **continent pixels** -
the same pixels the tiles are measured in.  So a waypoint goes on the picture
with no conversion at all: one continent pixel is one tile pixel at the closest
zoom.

Nothing here reaches the network.  Every copy of Compass has this folder, which
is what makes the map work on a PC away from home.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

DATASET = "api-continents"
FILENAME = "continents.jsonl"

#: What the board draws, and the shape it draws it as.  The words are the
#: board's; the shapes are the legend under the map window.
WAYPOINT, VISTA, LANDMARK, HERO, MASTERY, HEART, ADVENTURE, SECTOR = (
    "waypoint", "vista", "landmark", "hero challenge", "mastery point", "heart",
    "adventure", "sector")
SHAPES: dict[str, str] = {WAYPOINT: "dot", VISTA: "triangle", LANDMARK: "small dot",
                          HERO: "small dot", MASTERY: "diamond", HEART: "small dot",
                          ADVENTURE: "small dot", SECTOR: "name"}
#: The legend under the map, in the board's own order and words.
LEGEND: tuple[tuple[str, str], ...] = ((WAYPOINT, "dot"), (VISTA, "triangle"),
                                       (LANDMARK, "small dot"), (MASTERY, "diamond"),
                                       (SECTOR, "SECTOR names"))
#: What the Places card says when a map has none of something.
NONE_HERE = "none on this map"


@dataclass(frozen=True)
class Place:
    """One thing on the map, where the map data puts it."""

    kind: str
    name: str
    x: float
    y: float
    chat_link: str = ""
    id: Any = None
    extra: Mapping[str, Any] = field(default_factory=dict)

    @property
    def shape(self) -> str:
        return SHAPES.get(self.kind, "small dot")

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "x": self.x, "y": self.y,
                "chat_link": self.chat_link, "id": self.id, "shape": self.shape,
                **({"extra": dict(self.extra)} if self.extra else {})}


@dataclass
class MapPlaces:
    """One map: what it is, where it is, and everything drawn on it."""

    id: int
    name: str
    region: str
    continent: int
    floor: int
    continent_rect: tuple[tuple[float, float], tuple[float, float]]
    map_rect: tuple[tuple[float, float], tuple[float, float]]
    places: list[Place] = field(default_factory=list)
    label: tuple[float, float] | None = None

    def of(self, kind: str) -> list[Place]:
        return [p for p in self.places if p.kind == kind]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for place in self.places:
            out[place.kind] = out.get(place.kind, 0) + 1
        return out

    def payload(self) -> dict[str, Any]:
        """What the panel and the window draw from."""
        from ..sources.map_icons import key_for_place

        (left, top), (right, bottom) = self.continent_rect
        places = []
        for place in self.places:
            said = place.to_dict()
            # Which of the game's own icons this place is drawn with (block 4,
            # section 3.1).  A sector has none: it is a name across the zone.
            said["icon"] = key_for_place(place.kind, region=str((place.extra or {}).get("region") or ""),
                                         map_region=self.region)
            places.append(said)
        return {
            "id": self.id, "name": self.name, "region": self.region,
            "continent": self.continent, "floor": self.floor,
            "rect": {"left": left, "top": top, "right": right, "bottom": bottom},
            "label": list(self.label) if self.label else None,
            "places": places,
            "counts": self.counts(),
            "legend": [{"kind": kind, "shape": shape,
                        "icon": key_for_place(kind, map_region=self.region)}
                       for kind, shape in LEGEND],
        }


def to_continent(x: float, y: float, map_rect: Iterable[Iterable[float]],
                 continent_rect: Iterable[Iterable[float]]) -> tuple[float, float]:
    """Map coordinates (inches, the game's own) to continent pixels.

    The standard conversion from the wiki's API:2/continents page.  The map
    rectangle's *top* is its larger y, and continent y grows downwards, so the
    y term is subtracted rather than added - which is the sign a person gets
    wrong once and never again.
    """
    (mleft, mbottom), (mright, mtop) = ((float(a), float(b)) for a, b in map_rect)
    (cleft, ctop), (cright, cbottom) = ((float(a), float(b)) for a, b in continent_rect)
    across = (cright - cleft) / (mright - mleft) if mright != mleft else 0.0
    down = (cbottom - ctop) / (mtop - mbottom) if mtop != mbottom else 0.0
    return cleft + (float(x) - mleft) * across, ctop + (mtop - float(y)) * down


def to_map_coords(x: float, y: float, map_rect: Iterable[Iterable[float]],
                  continent_rect: Iterable[Iterable[float]]) -> tuple[float, float]:
    """Continent pixels back to map coordinates.  The same sum, the other way."""
    (mleft, mbottom), (mright, mtop) = ((float(a), float(b)) for a, b in map_rect)
    (cleft, ctop), (cright, cbottom) = ((float(a), float(b)) for a, b in continent_rect)
    across = (mright - mleft) / (cright - cleft) if cright != cleft else 0.0
    down = (mtop - mbottom) / (cbottom - ctop) if cbottom != ctop else 0.0
    return mleft + (float(x) - cleft) * across, mtop - (float(y) - ctop) * down


def _pair(value: Any) -> tuple[float, float] | None:
    try:
        return float(value[0]), float(value[1])
    except (TypeError, ValueError, IndexError):
        return None


def _rect(value: Any) -> tuple[tuple[float, float], tuple[float, float]] | None:
    try:
        first, second = _pair(value[0]), _pair(value[1])
    except (TypeError, IndexError):
        return None
    return (first, second) if first and second else None


def _name(value: Any) -> str:
    """A name as the reference gives it, trimmed: in WvW the game fills a
    colour in before " Hill Waypoint" and " Alpine Borderlands", and the
    reference keeps the space (block 15, section 5c; list item 89)."""
    return str(value or "").strip()


def _places_of(raw: Mapping[str, Any]) -> list[Place]:
    """Everything the map data draws on one map, in the order the board draws it."""
    found: list[Place] = []

    for entry in (raw.get("points_of_interest") or {}).values():
        at = _pair(entry.get("coord"))
        if at is None:
            continue
        kind = str(entry.get("type") or LANDMARK)
        kind = kind if kind in (WAYPOINT, VISTA, LANDMARK) else LANDMARK
        found.append(Place(kind=kind, name=_name(entry.get("name")), x=at[0], y=at[1],
                           chat_link=str(entry.get("chat_link") or ""), id=entry.get("id")))

    for entry in (raw.get("skill_challenges") or ()):
        at = _pair(entry.get("coord"))
        if at is not None:
            found.append(Place(kind=HERO, name="", x=at[0], y=at[1], id=entry.get("id")))

    for entry in (raw.get("mastery_points") or ()):
        at = _pair(entry.get("coord"))
        if at is not None:
            found.append(Place(kind=MASTERY, name=_name(entry.get("region")),
                               x=at[0], y=at[1], id=entry.get("id"),
                               extra={"region": entry.get("region")}))

    for entry in (raw.get("tasks") or {}).values():
        at = _pair(entry.get("coord"))
        if at is not None:
            found.append(Place(kind=HEART, name=_name(entry.get("objective")),
                               x=at[0], y=at[1], chat_link=str(entry.get("chat_link") or ""),
                               id=entry.get("id"), extra={"level": entry.get("level")}))

    for entry in (raw.get("adventures") or ()):
        at = _pair(entry.get("coord"))
        if at is not None:
            found.append(Place(kind=ADVENTURE, name=_name(entry.get("name")),
                               x=at[0], y=at[1], id=entry.get("id"),
                               extra={"description": entry.get("description")}))

    for entry in (raw.get("sectors") or {}).values():
        at = _pair(entry.get("coord"))
        if at is not None:
            found.append(Place(kind=SECTOR, name=_name(entry.get("name")),
                               x=at[0], y=at[1], chat_link=str(entry.get("chat_link") or ""),
                               id=entry.get("id"), extra={"level": entry.get("level")}))
    return found


def _floors(reference_dir: str | Path) -> list[dict[str, Any]]:
    path = Path(reference_dir) / DATASET / FILENAME
    if not path.is_file():
        return []
    out = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("compass_kind") == "floor":
                out.append(row)
    return out


def _read(reference_dir: str | Path) -> dict[int, MapPlaces]:
    """Every map on this PC, by its game id.

    A map appears on several floors - Bava Nisos is on four - and they carry the
    same rectangle.  The map's own ``default_floor`` is the one the game draws
    it on, so that is the floor whose tiles are fetched; the first floor that
    names the map is the one read, and the rest say the same thing.
    """
    maps: dict[int, MapPlaces] = {}
    for floor in _floors(reference_dir):
        continent = int(floor.get("continent_id") or 0)
        for region in (floor.get("regions") or {}).values():
            for key, raw in (region.get("maps") or {}).items():
                try:
                    map_id = int(raw.get("id") or key)
                except (TypeError, ValueError):
                    continue
                if map_id in maps:
                    continue
                continent_rect, map_rect = _rect(raw.get("continent_rect")), _rect(raw.get("map_rect"))
                if continent_rect is None or map_rect is None:
                    continue
                maps[map_id] = MapPlaces(
                    id=map_id, name=_name(raw.get("name")),
                    region=_name(region.get("name")), continent=continent,
                    floor=int(raw.get("default_floor") if raw.get("default_floor") is not None
                              else floor.get("id") or 0),
                    continent_rect=continent_rect, map_rect=map_rect,
                    places=_places_of(raw), label=_pair(raw.get("label_coord")))
    return maps


@lru_cache(maxsize=4)
def maps_on_disk(reference_dir: str) -> dict[int, MapPlaces]:
    """Every map, read once per folder.  183 floors is a second of parsing."""
    return _read(reference_dir)


@lru_cache(maxsize=4)
def map_names(reference_dir: str) -> dict[int, str]:
    """Just the ids and the names.

    For a program that needs a name and not a map: the recorder says which map
    the position feed last heard about, and has no business holding every
    waypoint in Tyria to do it.
    """
    names: dict[int, str] = {}
    for floor in _floors(reference_dir):
        for region in (floor.get("regions") or {}).values():
            for key, raw in (region.get("maps") or {}).items():
                try:
                    map_id = int(raw.get("id") or key)
                except (TypeError, ValueError):
                    continue
                names.setdefault(map_id, _name(raw.get("name")))
    return names


def map_named(reference_dir: str | Path, name: str) -> MapPlaces | None:
    """One map by its name, for a person typing it or a test naming one."""
    wanted = str(name).strip().casefold()
    for found in maps_on_disk(str(reference_dir)).values():
        if found.name.casefold() == wanted:
            return found
    return None


def first_waypoint(reference_dir: str | Path, map_name: str) -> Place | None:
    """A map's first waypoint, by the map's name: the waypoint with the lowest point-of-interest id in ArenaNet's map
    data (block 43, section 1(b); his 206) - the rule holds for 13 of the 14 waypoints gw2.app's rift table kept, and
    it gives every map the game names a waypoint, never a blank.  None when no map of that name has one."""
    wanted = str(map_name or "").strip().casefold()
    if not wanted:
        return None
    found: tuple[int, Place] | None = None
    for one_map in maps_on_disk(str(reference_dir)).values():
        if one_map.name.casefold() != wanted:
            continue
        for place in one_map.of(WAYPOINT):
            try:
                ident = int(place.id)
            except (TypeError, ValueError):
                continue
            if place.chat_link and (found is None or ident < found[0]):
                found = (ident, place)
    return found[1] if found else None


_WAYPOINTS: dict[str, tuple[tuple[Any, ...], dict[str, tuple[Place, MapPlaces]]]] = {}


def waypoints(reference_dir: str | Path) -> dict[str, tuple[Place, MapPlaces]]:
    """Every waypoint of ArenaNet's map data by its chat link: (the place, its map).  Kept until the maps file
    changes (overlay 1; here since block 38, section 5, for the Command Center as well)."""
    root = str(reference_dir)
    continents = Path(root) / DATASET
    try:
        stamp = tuple(sorted((p.name, p.stat().st_mtime_ns) for p in continents.glob("*.jsonl")))
    except OSError:
        stamp = ()
    kept = _WAYPOINTS.get(root)
    if kept is not None and kept[0] == stamp:
        return kept[1]
    found: dict[str, tuple[Place, MapPlaces]] = {}
    for one_map in maps_on_disk(root).values():
        for place in one_map.of(WAYPOINT):
            if place.chat_link and place.chat_link not in found:
                found[place.chat_link] = (place, one_map)
    _WAYPOINTS.clear()
    _WAYPOINTS[root] = (stamp, found)
    return found


def the_games_map_name(link: str, reference_dir: str | Path | None, schedule_words: str = "") -> str:
    """Where an appointment is, as the game names it: the map of its waypoint in ArenaNet's map data - "Lowland
    Shore" for Harvest Den Waypoint [&BK4OAAA=], where the schedule says "Mount Balrior"; "Mount Maelstrom" where
    it spells "Mount Malestrom" - and the schedule's own words only when no waypoint of the map data is known.

    One function for the Command Center's Appointments box and the in-game overlay's "Next" (block 38, section 5;
    his 106), so the two never name one place two ways."""
    if link and reference_dir:
        found = waypoints(reference_dir).get(str(link))
        if found is not None:
            return found[1].name
    return schedule_words


__all__ = ["MapPlaces", "Place", "maps_on_disk", "map_named", "map_names", "waypoints", "the_games_map_name",
           "first_waypoint", "to_continent", "to_map_coords",
           "LEGEND", "SHAPES", "NONE_HERE", "DATASET", "FILENAME",
           "WAYPOINT", "VISTA", "LANDMARK", "HERO", "MASTERY", "HEART", "ADVENTURE", "SECTOR"]
