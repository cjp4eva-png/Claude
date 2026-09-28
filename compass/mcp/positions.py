"""Where each character has stood, from Compass's positions (phone 1, section 2g).

The recorder keeps one line a second while he plays, one file a UTC day, under
``state/positions/<day>.jsonl`` (on DEDICATED-PC from the position packets of
the PC he plays on).  This reads them for two questions: where each character
was last seen, and - for the story chapters the game keeps no steps for - which
character has stood in a chapter's own instance maps.  Nothing here writes.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any


_CHARACTER = re.compile(r'"character":\s*"((?:[^"\\]|\\.)*)"')
_MAP = re.compile(r'"map_id":\s*(\d+)')
_AT = re.compile(r'"at":\s*"([^"]+)"')


class Positions:
    """Where each character has stood, from Compass's positions (state/positions/<day>.jsonl).

    Each day's file is read once and kept; today's, which grows every second
    while he plays, is read again from where the last read stopped - and a day file
    written anew is read whole again (block 31, section 4).
    """

    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)
        self._days: dict[str, tuple[Any, dict[str, dict[int, list[str]]]]] = {}
        self._lock = threading.Lock()

    def _read(self, path: Path) -> dict[str, dict[int, list[str]]]:
        """{character: {map id: [first seen, last seen]}} for one day's file.

        Followed by the one rule every follower of a growing file shares (block 31,
        section 4): only the new whole lines are read, and a file written anew is
        noticed by what it is, not by its size - its summary is then worked out again
        from the whole of it."""
        from ..follow import Place, follow

        key = path.name
        with self._lock:
            held = self._days.get(key)
        place, found = (held[0], held[1]) if held is not None else (Place(), {})
        try:
            now, taken = follow(path, place, whole_when_replaced=True)
        except OSError:
            return found
        if held is not None and not taken.lines and not taken.replaced:
            return found
        found = {} if taken.replaced else {c: {m: list(v) for m, v in maps.items()} for c, maps in found.items()}
        for raw in (line.decode("utf-8", "replace") for line in taken.lines):
            who = _CHARACTER.search(raw)
            where = _MAP.search(raw)
            when = _AT.search(raw)
            if not who or not where:
                continue
            try:
                name = json.loads('"' + who.group(1) + '"')
            except ValueError:
                name = who.group(1)
            stamp = when.group(1) if when else ""
            seen = found.setdefault(name, {}).setdefault(int(where.group(1)), [stamp, stamp])
            if stamp and (not seen[0] or stamp < seen[0]):
                seen[0] = stamp
            if stamp and stamp > seen[1]:
                seen[1] = stamp
        with self._lock:
            self._days[key] = (now, found)
        return found

    def everywhere(self) -> dict[str, dict[int, list[str]]]:
        """Every character, every map it has stood on, first and last seen, over every day on record."""
        merged: dict[str, dict[int, list[str]]] = {}
        if not self.folder.is_dir():
            return merged
        for path in sorted(self.folder.glob("????-??-??.jsonl")):
            for name, maps in self._read(path).items():
                mine = merged.setdefault(name, {})
                for map_id, (first, last) in maps.items():
                    seen = mine.setdefault(map_id, [first, last])
                    seen[0] = min(seen[0], first) if seen[0] and first else (seen[0] or first)
                    seen[1] = max(seen[1], last)
        return merged

    def days(self) -> list[str]:
        return sorted(p.stem for p in self.folder.glob("????-??-??.jsonl")) if self.folder.is_dir() else []

    def last_of_each(self) -> list[dict[str, Any]]:
        """Each character's newest position on record: the map and when."""
        out = []
        for name, maps in self.everywhere().items():
            map_id, (first, last) = max(maps.items(), key=lambda kv: kv[1][1])
            out.append({"character": name, "map_id": map_id, "last_seen": last})
        out.sort(key=lambda r: r["last_seen"], reverse=True)
        return out


__all__ = ["Positions"]
