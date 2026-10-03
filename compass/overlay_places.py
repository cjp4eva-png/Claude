"""His marked places (overlay 3, section 6; THE list item 186, his 144 and 147): "Compass: mark this place".

The overlay (compass_overlay.dll) has a key, "Compass: mark this place": on its press a text box in the game for the
name, with a box to tick "this is <character>'s parking spot"; on Enter the add-on writes the place into ITS OWN
folder (``Documents\\Guild Wars 2\\addons\\compass-overlay\\places.jsonl``), one line per place, lines only ever added -
the file is never written again shorter. A line, as the add-on writes it::

    {"kind": "place", "id": "CHINO-DESKTOP-1759363800123", "at": "2026-10-02T00:10:00.123Z", "machine": "CHINO-DESKTOP",
     "map_id": 1288, "x": 104.571, "y": 12.0, "z": 316.329, "name": "the crab beach", "character": "Remamis",
     "parking": false}

x, y and z are the game's metres where he stood (the Mumble link: y up, x east, z north) - a place, unlike a trail or a
waypoint, HAS its height. The add-on cannot turn metres into continent pixels (it has no map rectangles): Compass does,
here, when it reads the file (``continent_of``). A line with an id met before is the newer word on that place.

THIS IS A FILE KEPT, NOT A RECORD KIND (the block's rule: no new record kind). Its road home is the karma add-on's
(``compass.karma.record``), without a merge:

* the window on the PC he plays on reads the file in the add-on's folder for the overlay's feed (the ground part
  carries the places of the map he is on back to the add-on, and the needle's order uses them);
* its local copy pass appends the file's new whole lines, byte for byte, to ``peers/<MACHINE>/places/places.jsonl`` on
  the NAS - the track's and the karma lines' road (``compass.local_copy``); nobody merges it, as nobody merges the raw
  DRF file kept there;
* the keeper on DEDICATED-PC keeps that NAS file for ever in its archive, ``places/<MACHINE>/places.jsonl``
  (``compass.published_parts.keeper_listings``, the kind ``places`` in ``compass.keeper.KINDS``): nothing on the
  recorder's merge changes, so nothing must restart before a viewer sends it.

THE NEEDLE'S ORDER (186): his own target - a place he picked in the overlay's settings ("needle_target" in the add-on's
overlay.json, read here as the rotation picks are) - over the character's parking spot when he is on that character and
away from it (another map, or more than 10 m from it), over the appointment the Command Center shows first.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

#: The add-on's places file in its own folder, and its folder on the NAS under peers/<MACHINE>/.
FILENAME = "places.jsonl"
DIRNAME = "places"
#: The add-on's own settings file, where his pick of a target is ("needle_target": a place's id).
ADDON_SETTINGS = "overlay.json"
PICK_KEY = "needle_target"
#: Standing this near his parking spot (metres, on the ground), he is not "away from it".
AT_THE_SPOT_METRES = 10.0
#: The kinds of the needle's target, in its order.
OWN_TARGET, PARKING, APPOINTMENT = "his target", "parking spot", "appointment"
#: ...and one of his saved trails picked as his target (block 44, section 3; his 268: "if I have it selected then yes
#: we can point towards it"): its nearest point to him.
TRAIL = "his trail"
#: The most of the file read: a place is a short line, and a hundred thousand of them is not his.
MOST_BYTES = 8 << 20


@dataclass(frozen=True)
class MarkedPlace:
    """One place he marked in the game, as the add-on wrote it."""

    id: str
    name: str
    map_id: int
    x: float
    y: float
    z: float
    character: str = ""
    parking: bool = False
    at: str = ""
    machine: str = ""


def places_file() -> tuple[Path | None, str]:
    """The add-on's places file on this PC - in its own folder, found as the port note's is (``COMPASS_OVERLAY_DIR``,
    else ``Documents\\Guild Wars 2\\addons\\compass-overlay``, only where the game is installed; while the tests run
    only a folder the variable names inside the guard's) - and, when there is none, why."""
    from .overlay import addon_note_path

    there, why = addon_note_path()
    if there is None:
        return None, why
    return there.parent / FILENAME, ""


def place_of(row: Mapping[str, Any]) -> MarkedPlace | None:
    """One line of the file as a place; None for a line that is not one (it is counted, never guessed at)."""
    if not isinstance(row, Mapping) or row.get("kind") != "place":
        return None
    try:
        x, y, z = float(row["x"]), float(row["y"]), float(row["z"])
        map_id = int(row["map_id"])
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (x, y, z)) or map_id <= 0 or not str(row.get("id") or ""):
        return None
    return MarkedPlace(id=str(row["id"]), name=" ".join(str(row.get("name") or "").split())[:120], map_id=map_id,
                       x=x, y=y, z=z, character=str(row.get("character") or ""), parking=bool(row.get("parking")),
                       at=str(row.get("at") or ""), machine=str(row.get("machine") or ""))


def read_places(path: Path | None) -> tuple[list[MarkedPlace], int]:
    """Every place of the file, in the order marked (a later line with the same id is the newer word on it), and how
    many lines were not places (a half-written last line among them)."""
    if path is None:
        return [], 0
    try:
        with path.open("rb") as handle:
            raw = handle.read(MOST_BYTES)
    except OSError:
        return [], 0
    found: dict[str, MarkedPlace] = {}
    skipped = 0
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            skipped += 1
            continue
        place = place_of(row)
        if place is None:
            skipped += 1
            continue
        found.pop(place.id, None)
        found[place.id] = place
    return list(found.values()), skipped


def continent_of(place: MarkedPlace, one_map: Any) -> tuple[float, float]:
    """The place's continent pixels on its map - the add-on cannot work this out (it has no rectangles): the needle's
    sum the right way round (``compass.maps.position``: metres to the map's inches, then ``to_continent``)."""
    from .maps.places import to_continent
    from .maps.position import INCHES_PER_METRE, Z_SIGN

    return to_continent(place.x * INCHES_PER_METRE, place.z * INCHES_PER_METRE * Z_SIGN, one_map.map_rect,
                        one_map.continent_rect)


def on_the_ground(places: Iterable[MarkedPlace], map_id: int, one_map: Any) -> list[dict[str, Any]]:
    """The places of one map for the overlay's ground part: the game's metres (with their height), the name, whose
    parking spot, when marked, and the continent pixels where the map data can say."""
    said = []
    for place in places:
        if place.map_id != int(map_id):
            continue
        one = {"id": place.id, "name": place.name, "x": round(place.x, 3), "y": round(place.y, 3),
               "z": round(place.z, 3), "character": place.character, "parking": place.parking, "at": place.at}
        if one_map is not None:
            cx, cy = continent_of(place, one_map)
            one["continent"] = [round(cx, 2), round(cy, 2)]
        said.append(one)
    return said


def his_pick(folder: Path | None, files: Any = None) -> str:
    """His own target: the place id he picked in the overlay's settings ("needle_target" in its overlay.json), or ""."""
    if folder is None:
        return ""
    path = folder / ADDON_SETTINGS
    if files is not None:
        said = files.read(path)
    else:
        try:
            said = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            said = None
    pick = said.get(PICK_KEY) if isinstance(said, Mapping) else None
    return str(pick) if isinstance(pick, str) else ""


def parking_spot(places: Iterable[MarkedPlace], character: str) -> MarkedPlace | None:
    """The character's parking spot: the newest place marked as that character's."""
    found = None
    for place in places:
        if place.parking and character and place.character.casefold() == character.casefold():
            found = place
    return found


def away_from(place: MarkedPlace, map_id: int | None, x: float | None, z: float | None) -> bool:
    """Whether he is away from a place: on another map, or more than 10 m from it on the ground (no place of his
    known: away)."""
    if map_id is None or int(map_id) != place.map_id or x is None or z is None:
        return True
    return math.hypot(place.x - float(x), place.z - float(z)) > AT_THE_SPOT_METRES


def nearest_waypoint(place: MarkedPlace, one_map: Any) -> Any:
    """The map's waypoint nearest the place (continent pixels): what the window names and the key copies when the
    place is on another map."""
    if one_map is None:
        return None
    cx, cy = continent_of(place, one_map)
    best = None
    for wp in one_map.of("waypoint"):
        if not wp.chat_link:
            continue
        d = math.hypot(wp.x - cx, wp.y - cy)
        if best is None or d < best[0]:
            best = (d, wp)
    return best[1] if best is not None else None


def needle_to_place(kind: str, place: MarkedPlace, here_map: int | None, maps: Mapping[int, Any]) -> dict[str, Any]:
    """The needle pointed at a place, in the appointment's own shape (what the add-on's needle reads): its name, its
    map, the nearest waypoint and its link, whether it is on his map, and where in metres - with its height."""
    one_map = maps.get(place.map_id)
    waypoint = nearest_waypoint(place, one_map)
    same = here_map is not None and int(here_map) == place.map_id
    return {"kind": kind, "name": place.name, "map": one_map.name if one_map is not None else "",
            "waypoint": waypoint.name if waypoint is not None else None,
            "link": waypoint.chat_link if waypoint is not None else None,
            "waypoint_map": one_map.name if one_map is not None else None, "map_id": place.map_id,
            "same_map": same, "place_id": place.id,
            "target": {"x_m": round(place.x, 3), "z_m": round(place.z, 3), "y_m": round(place.y, 3),
                       "map_id": place.map_id} if same else None}


def needle_to_trail(trail: Mapping[str, Any], here_map: int | None, here_x: float | None, here_z: float | None,
                    maps: Mapping[int, Any]) -> dict[str, Any]:
    """The needle pointed at one of his saved trails (block 44, section 3): its point nearest him on his map (the first
    point on another map), in the appointment's own shape - the trail's name, its map, the map's waypoint nearest that
    point and its link."""
    map_id = int(trail["map_id"])
    one_map = maps.get(map_id)
    points = [p for p in trail.get("points") or () if len(p) >= 2]
    same = here_map is not None and int(here_map) == map_id
    point = points[0] if points else None
    if same and here_x is not None and here_z is not None and points:
        point = min(points, key=lambda p: math.hypot(p[0] - float(here_x), p[1] - float(here_z)))
    waypoint = None
    if one_map is not None and point is not None:
        from .overlay import target_in_metres

        best = None
        for wp in one_map.of("waypoint"):
            if not wp.chat_link:
                continue
            wx, wz = target_in_metres(wp.x, wp.y, one_map)
            far = math.hypot(wx - point[0], wz - point[1])
            if best is None or far < best[0]:
                best = (far, wp)
        waypoint = best[1] if best is not None else None
    target = None
    if same and point is not None:
        target = {"x_m": round(float(point[0]), 3), "z_m": round(float(point[1]), 3), "map_id": map_id}
        if len(point) > 2:
            target["y_m"] = round(float(point[2]), 3)
    return {"kind": TRAIL, "name": str(trail.get("name") or ""), "map": one_map.name if one_map is not None else "",
            "waypoint": waypoint.name if waypoint is not None else None,
            "link": waypoint.chat_link if waypoint is not None else None,
            "waypoint_map": one_map.name if one_map is not None else None, "map_id": map_id, "same_map": same,
            "trail_id": str(trail.get("id") or ""), "target": target,
            "point": [round(float(v), 3) for v in point] if point is not None else None}


def the_needles_target(places: list[MarkedPlace], pick: str, character: str, here_map: int | None,
                       here_x: float | None, here_z: float | None, appointment: Mapping[str, Any] | None,
                       maps: Mapping[int, Any], trails: Mapping[str, Mapping[str, Any]] | None = None
                       ) -> dict[str, Any] | None:
    """THE NEEDLE'S ORDER (186): his own target - a marked place, or one of his saved trails (block 44, section 3) - >
    the character's parking spot when he is on that character and away from it > the appointment. None when there is
    nothing to point at."""
    if pick:
        target = next((p for p in places if p.id == pick), None)
        if target is not None:
            return needle_to_place(OWN_TARGET, target, here_map, maps)
        trail = (trails or {}).get(pick)
        if trail is not None:
            return needle_to_trail(trail, here_map, here_x, here_z, maps)
    spot = parking_spot(places, character)
    if spot is not None and away_from(spot, here_map, here_x, here_z):
        return needle_to_place(PARKING, spot, here_map, maps)
    if appointment is None:
        return None
    said = {k: v for k, v in appointment.items() if k in ("name", "map", "waypoint", "link", "waypoint_map", "map_id",
                                                           "same_map", "target")}
    said["kind"] = APPOINTMENT
    return said


__all__ = ["FILENAME", "DIRNAME", "ADDON_SETTINGS", "PICK_KEY", "AT_THE_SPOT_METRES", "OWN_TARGET", "PARKING",
           "APPOINTMENT", "TRAIL", "MarkedPlace", "places_file", "place_of", "read_places", "continent_of",
           "on_the_ground", "his_pick", "parking_spot", "away_from", "nearest_waypoint", "needle_to_place",
           "needle_to_trail", "the_needles_target"]
