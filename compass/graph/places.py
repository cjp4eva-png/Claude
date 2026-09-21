"""Waypoints and landmarks from ``/v2/continents`` - scope spec §7.6: every
located step carries a chat code that copies to the clipboard.

The vendor database names the *area* a vendor stands in (a sector such as
"District Promenade" or "Hall of Memories") and gives continent
coordinates.  Continent coordinates alone are not enough: instanced maps
(Super Adventure Box, story instances) overlap the open world's coordinate
space, so a nearest-by-distance search across every map hands back a
waypoint from the wrong map.  The search is therefore restricted to the
vendor's own map, found by its area name; when no map can be found the
answer is "map not on record", never a guess.

Fallback per the spec: coordinates within a known map -> nearest waypoint
and, when closer, the nearest point of interest; a known map without a
usable spot -> the map name; otherwise "map not on record".
"""

from __future__ import annotations

from ..everywhere import NO_MAP, NO_MAP_DATA, NO_SPOT, NO_WAYPOINT_ON_MAP  # the words live in the one lookup (block 14, 4d)

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from ..sources.arenanet import read_rows


@dataclass(frozen=True)
class Place:
    name: str
    type: str             # waypoint | landmark
    chat_link: str
    x: float
    y: float
    continent_id: int
    map_id: int
    map_name: str

    def distance_to(self, x: float, y: float) -> float:
        return math.hypot(self.x - x, self.y - y)


@dataclass(frozen=True)
class MapInfo:
    continent_id: int
    map_id: int
    name: str
    rect: tuple[float, float, float, float]      # x0, y0, x1, y1 in continent coordinates

    def contains(self, x: float, y: float) -> bool:
        x0, y0, x1, y1 = self.rect
        return x0 <= x <= x1 and y0 <= y <= y1

    @property
    def area(self) -> float:
        x0, y0, x1, y1 = self.rect
        return max(0.0, x1 - x0) * max(0.0, y1 - y0)


class Places:
    def __init__(self, places: Iterable[Place], maps: Iterable[MapInfo] = (), sectors: dict[str, set[tuple[int, int]]] | None = None) -> None:
        self.places = list(places)
        self.maps: dict[tuple[int, int], MapInfo] = {(m.continent_id, m.map_id): m for m in maps}
        self._by_map_name: dict[str, set[tuple[int, int]]] = {}
        for key, info in self.maps.items():
            self._by_map_name.setdefault(info.name.lower(), set()).add(key)
        self._by_sector: dict[str, set[tuple[int, int]]] = sectors or {}

    @classmethod
    def load(cls, reference_dir: str | Path) -> "Places":
        path = Path(reference_dir) / "api-continents" / "continents.jsonl"
        if not path.is_file():
            return cls([])
        seen: set[tuple[int, str]] = set()
        places: list[Place] = []
        maps: dict[tuple[int, int], MapInfo] = {}
        sectors: dict[str, set[tuple[int, int]]] = {}
        for row in read_rows(path):
            if row.get("compass_kind") != "floor":
                continue
            continent_id = int(row.get("continent_id") or 0)
            for region in (row.get("regions") or {}).values():
                for map_key, map_ in (region.get("maps") or {}).items():
                    try:
                        map_id = int(map_.get("id") or map_key)
                    except (TypeError, ValueError):
                        continue
                    key = (continent_id, map_id)
                    rect = map_.get("continent_rect")
                    if key not in maps and rect and len(rect) == 2:
                        maps[key] = MapInfo(continent_id, map_id, str(map_.get("name") or "?"),
                                            (float(rect[0][0]), float(rect[0][1]), float(rect[1][0]), float(rect[1][1])))
                    for sector in (map_.get("sectors") or {}).values():
                        if sector.get("name"):
                            sectors.setdefault(str(sector["name"]).lower(), set()).add(key)
                    for poi in (map_.get("points_of_interest") or {}).values():
                        kind = str(poi.get("type") or "")
                        if kind not in ("waypoint", "landmark") or not poi.get("chat_link") or not poi.get("coord"):
                            continue
                        dedupe = (continent_id, str(poi["chat_link"]))
                        if dedupe in seen:
                            continue                # the same waypoint appears on several floors
                        seen.add(dedupe)
                        places.append(Place(
                            name=str(poi.get("name") or "").strip() or "unnamed", type=kind,
                            chat_link=str(poi["chat_link"]), x=float(poi["coord"][0]), y=float(poi["coord"][1]),
                            continent_id=continent_id, map_id=map_id, map_name=str(map_.get("name") or "?"),
                        ))
        return cls(places, maps.values(), sectors)

    @property
    def loaded(self) -> bool:
        return bool(self.places)

    # -- resolving the map -------------------------------------------------

    def resolve_map(self, locations: Sequence[str], x: float | None = None, y: float | None = None) -> MapInfo | None:
        """The map a vendor's area names point at; coordinates disambiguate when several do."""
        candidates: set[tuple[int, int]] = set()
        for name in locations:
            key = str(name).lower().strip()
            candidates |= self._by_map_name.get(key, set())
            candidates |= self._by_sector.get(key, set())
        if not candidates:
            return None
        infos = [self.maps[k] for k in candidates if k in self.maps]
        if not infos:
            return None
        if x is not None and y is not None:
            inside = [m for m in infos if m.contains(x, y)]
            if inside:
                infos = inside
        # Several instanced copies of an area share its name; the open-world map is the large one.
        # And where copies are exactly as large - Lion's Arch and nine of its story
        # instances ("Reconnaissance", "Meeting my Mentor") share one rectangle - it is
        # the one with waypoints on it, then the lowest id: the set's own order named
        # Grandmaster Craftsman Hobbs's map "Reconnaissance" (block 14, section 4a).
        infos.sort(key=lambda m: (-m.area, -self._waypoints_on(m), m.map_id))
        return infos[0]

    def _waypoints_on(self, info: MapInfo) -> int:
        if not hasattr(self, "_waypoint_count"):
            counted: dict[tuple[int, int], int] = {}
            for place in self.places:
                if place.type == "waypoint":
                    key = (place.continent_id, place.map_id)
                    counted[key] = counted.get(key, 0) + 1
            self._waypoint_count = counted
        return self._waypoint_count.get((info.continent_id, info.map_id), 0)

    def nearest(self, x: float, y: float, *, kind: str, map_info: MapInfo) -> tuple[Place, float] | None:
        best: tuple[Place, float] | None = None
        for place in self.places:
            if place.type != kind or place.continent_id != map_info.continent_id or place.map_id != map_info.map_id:
                continue
            distance = place.distance_to(x, y)
            if best is None or distance < best[1]:
                best = (place, distance)
        return best

    def find_named(self, name: str) -> Place | None:
        """A waypoint or point of interest by its exact name (first match)."""
        wanted = name.strip().lower()
        for place in self.places:
            if place.name.lower() == wanted:
                return place
        return None

    def describe(self, locations: Sequence[str], x: float | None, y: float | None) -> str:
        """``nearest waypoint Trader's Forum Waypoint [&BB8OAAA=] (Lion's Arch); closer point of interest ...``"""
        if not self.loaded:
            return NO_MAP_DATA
        map_info = self.resolve_map(locations, x, y)
        if map_info is None:
            return NO_MAP
        if x is None or y is None:
            return NO_SPOT.format(map=map_info.name)
        parts = []
        waypoint = self.nearest(x, y, kind="waypoint", map_info=map_info)
        if waypoint:
            parts.append(f"nearest waypoint {waypoint[0].name} {waypoint[0].chat_link} ({map_info.name})")
        landmark = self.nearest(x, y, kind="landmark", map_info=map_info)
        if landmark and (not waypoint or landmark[1] < waypoint[1]):
            parts.append(f"closer point of interest {landmark[0].name} {landmark[0].chat_link}")
        return "; ".join(parts) if parts else NO_WAYPOINT_ON_MAP.format(map=map_info.name)


__all__ = ["Places", "Place", "MapInfo"]
