"""Waypoints and landmarks from ``/v2/continents`` - scope spec §7.6: every
located step carries a chat code that copies to the clipboard.

The vendor database gives a vendor's continent coordinates; the nearest
waypoint (and the nearest point of interest, which is often closer to the
actual spot) come from here.  Resolution fallback per the spec: coordinates
-> nearest waypoint / landmark -> just the map name; the caller can tell
which it got.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from ..sources.arenanet import read_rows

WVW_CONTINENT = 2


@dataclass(frozen=True)
class Place:
    name: str
    type: str             # waypoint | landmark | vista | unlock
    chat_link: str
    x: float
    y: float
    map_name: str
    continent_id: int

    def distance_to(self, x: float, y: float) -> float:
        return math.hypot(self.x - x, self.y - y)


class Places:
    def __init__(self, places: Iterable[Place]) -> None:
        self.places = list(places)

    @classmethod
    def load(cls, reference_dir: str | Path) -> "Places":
        path = Path(reference_dir) / "api-continents" / "continents.jsonl"
        if not path.is_file():
            return cls([])
        seen: set[tuple[int, str]] = set()
        places: list[Place] = []
        for row in read_rows(path):
            if row.get("compass_kind") != "floor":
                continue
            continent_id = int(row.get("continent_id") or 0)
            for region in (row.get("regions") or {}).values():
                for map_ in (region.get("maps") or {}).values():
                    for poi in (map_.get("points_of_interest") or {}).values():
                        kind = str(poi.get("type") or "")
                        if kind not in ("waypoint", "landmark") or not poi.get("chat_link") or not poi.get("coord"):
                            continue
                        key = (continent_id, str(poi["chat_link"]))
                        if key in seen:
                            continue                # the same waypoint appears on several floors
                        seen.add(key)
                        places.append(Place(
                            name=str(poi.get("name") or "?"), type=kind, chat_link=str(poi["chat_link"]),
                            x=float(poi["coord"][0]), y=float(poi["coord"][1]),
                            map_name=str(map_.get("name") or "?"), continent_id=continent_id,
                        ))
        return cls(places)

    @property
    def loaded(self) -> bool:
        return bool(self.places)

    def nearest(self, x: float, y: float, *, kind: str = "waypoint", continent_id: int = 1) -> tuple[Place, float] | None:
        best: tuple[Place, float] | None = None
        for place in self.places:
            if place.type != kind or place.continent_id != continent_id:
                continue
            distance = place.distance_to(x, y)
            if best is None or distance < best[1]:
                best = (place, distance)
        return best

    def describe(self, x: float | None, y: float | None, *, in_the_mists: bool = False) -> str | None:
        """``nearest waypoint Trader's Forum Waypoint [&BB8OAAA=] (Lion's Arch); landmark ...``"""
        if x is None or y is None or not self.loaded:
            return None
        continent = WVW_CONTINENT if in_the_mists else 1
        parts = []
        waypoint = self.nearest(x, y, kind="waypoint", continent_id=continent)
        if waypoint:
            parts.append(f"nearest waypoint {waypoint[0].name} {waypoint[0].chat_link} ({waypoint[0].map_name})")
        landmark = self.nearest(x, y, kind="landmark", continent_id=continent)
        if landmark and (not waypoint or landmark[1] < waypoint[1]):
            parts.append(f"closer point of interest {landmark[0].name} {landmark[0].chat_link}")
        return "; ".join(parts) or None


__all__ = ["Places", "Place"]
