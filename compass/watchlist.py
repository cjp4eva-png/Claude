"""The manual watchlist: items the owner asked to keep in the fast lane.

A small JSON file the owner can read.  Holdings are *not* stored here - they
are folded in at run time from the latest holdings snapshot, so the list
never drifts from what the account actually has.  Project-driven additions
come later, once projects exist.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
from pathlib import Path
from typing import Any

from gw2api.storage import write_json_atomically


class Watchlist:
    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self.items: dict[int, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        self.items = {}
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for key, value in (raw.get("items") or {}).items():
            try:
                self.items[int(key)] = dict(value) if isinstance(value, dict) else {}
            except ValueError:
                continue

    def save(self) -> Path:
        return write_json_atomically(self.path, {
            "note": "Items to snapshot every few minutes, on top of your watch conditions, the flips list and your open orders and listings. "
                    "Edit with 'python -m compass watch add / remove'.",
            "items": {str(k): v for k, v in sorted(self.items.items())},
        })

    def ids(self) -> set[int]:
        return set(self.items)

    def add(self, item_id: int, *, name: str | None = None, note: str | None = None,
            now: _dt.datetime | None = None) -> bool:
        """True if the item was new."""
        item_id = int(item_id)
        existing = self.items.get(item_id)
        entry = dict(existing or {})
        if name:
            entry["name"] = name
        if note:
            entry["note"] = note
        entry.setdefault("added", (now or _dt.datetime.now(tz=_dt.timezone.utc)).isoformat())
        self.items[item_id] = entry
        self.save()
        return existing is None

    def remove(self, item_id: int) -> bool:
        removed = self.items.pop(int(item_id), None) is not None
        if removed:
            self.save()
        return removed

    def entries(self) -> list[tuple[int, dict[str, Any]]]:
        return sorted(self.items.items())


__all__ = ["Watchlist"]
