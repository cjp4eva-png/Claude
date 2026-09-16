"""Which map is on the screen, and why.

Three answers, in order: where he is now, the map his pin is on when he has
asked for it, and - before any position has ever arrived - the map of his last
recorded drop, read from Black Box's archive.

Black Box's archive is read-only for Compass, always: opened with ``mode=ro``
and ``immutable=1``, never written, never locked.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..screens import map as words


@dataclass(frozen=True)
class LastDrop:
    """The newest thing Black Box recorded that says which map he was on."""

    map_id: int
    at: str
    character: str = ""
    machine: str = ""


def last_drop(archive: str | Path | None) -> LastDrop | None:
    """The archive's newest event with a map, or None.

    One query, read-only.  A NAS that is not there, a file that is not a
    database, a schema that has moved - all of them are "nothing to say", not a
    map that will not open.
    """
    if not archive:
        return None
    from .. import nas

    path = Path(archive)
    try:
        if not nas.exists(path):
            return None
    except OSError:                                  # a NAS that is not answering
        return None
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    except sqlite3.Error:
        return None
    try:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT map_id, occurred_at, character, machine FROM events "
            "WHERE map_id IS NOT NULL ORDER BY occurred_at DESC LIMIT 1").fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    if row is None or row["map_id"] is None:
        return None
    return LastDrop(map_id=int(row["map_id"]), at=str(row["occurred_at"] or ""),
                    character=str(row["character"] or ""), machine=str(row["machine"] or ""))


def which_map(maps: dict[int, Any], *, position: Any = None, pin: Any = None,
              chosen: int | None = None, drop: LastDrop | None = None,
              now: Any = None) -> tuple[Any, str, str]:
    """The map to show, why it is showing, and anything to say beside it.

    His position wins whenever it has one: the map he is standing on is the map
    he wants.  A map he asked for by hand comes next - the window's "show this
    map" control, and the pin's "show" - and last of all the map of his newest
    recorded drop, which is the only thing this PC knows before Black Box ever
    sends a packet.
    """
    if position is not None and getattr(position, "map_id", None) in maps:
        return maps[position.map_id], words.BECAUSE_POSITION, ""
    if chosen is not None and int(chosen) in maps:
        return maps[int(chosen)], words.BECAUSE_CHOSEN, ""
    if pin is not None and (pin.get("map_id") if hasattr(pin, "get") else None) in maps:
        return maps[pin["map_id"]], words.BECAUSE_PIN, ""
    if drop is not None and drop.map_id in maps:
        note = words.drop_words(drop.character, drop.at, now) if now is not None else ""
        return maps[drop.map_id], words.BECAUSE_DROP, note
    return None, "", ""


__all__ = ["LastDrop", "last_drop", "which_map"]
