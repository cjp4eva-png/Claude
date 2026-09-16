"""The one pin: where he clicked a waypoint chip, marked on the map.

One at a time.  A second click on another chip moves it; a click on the pin's
own line clears it.  It is kept in the state folder so the Command Center's
panel and the map's own window always agree about it, and so it is still there
when he comes back.

A chip carries a chat code and nothing else, so the code is what is looked up:
every waypoint on every map this PC knows has one, and finding it gives the
pin its name, its map and its place in continent pixels.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Mapping

from gw2api.storage import replace_patiently

#: Beside the window's placement, because that is what it is: a thing about the
#: window rather than about his account.
DIRNAME = "window"
FILENAME = "map-pin.json"


def path_of(state_dir: str | Path) -> Path:
    return Path(state_dir) / DIRNAME / FILENAME


def read(state_dir: str | Path) -> dict[str, Any] | None:
    """The pin, or None when there is not one."""
    path = path_of(state_dir)
    if not path.is_file():
        return None
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found.get("pin") or None


def write(state_dir: str | Path, pin: Mapping[str, Any] | None) -> Path:
    """Put one pin down, or take the one there away."""
    path = path_of(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"what": "The one pin on the live map: where you clicked a waypoint chip on the "
                       "Command Center. One at a time; clicking another chip moves it.",
               "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
               "pin": dict(pin) if pin else None}
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    replace_patiently(tmp, path)
    return path


def find(maps: Mapping[int, Any], chat_link: str) -> dict[str, Any] | None:
    """The waypoint a chat code names, with its map and its place.

    Every waypoint on every map carries its own code, so the code is enough:
    nothing has to be typed, matched by name or guessed at.
    """
    wanted = str(chat_link or "").strip()
    if not wanted:
        return None
    for found in maps.values():
        for place in found.places:
            if place.chat_link == wanted and place.kind == "waypoint":
                return {"name": place.name, "chat_link": place.chat_link,
                        "map_id": found.id, "map_name": found.name,
                        "x": place.x, "y": place.y}
    return None


def make(maps: Mapping[int, Any], chat_link: str, *, came_from: str = "",
         now: _dt.datetime | None = None) -> dict[str, Any] | None:
    """A pin from a chip's chat code, or None when nothing on record has it."""
    found = find(maps, chat_link)
    if found is None:
        return None
    at = now or _dt.datetime.now(tz=_dt.timezone.utc)
    return {**found, "from": str(came_from or ""), "at": at.isoformat()}


__all__ = ["read", "write", "find", "make", "path_of", "DIRNAME", "FILENAME"]
