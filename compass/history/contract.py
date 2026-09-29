"""What `python -m compass check` counts of the price history store, off its manifest.

The store lives at <state>/market/history.  Its contract (compass/contracts/history.json)
names, for every kind and source, the items that hold lines, the lines, and every field
the lines carry - each field counted as the items whose lines carry it.  The manifest
already says all of it, so no file of the store is opened: 28,000 items in four kinds are
100,000 files.

A PC whose store has never been filled has no manifest: nothing is counted, and `check`
says "no data yet".  A manifest that does not read is a count of its own, so the check
fails on it rather than calling the store empty.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .store import JOURNAL, KINDS, MANIFEST, Manifest

SOURCE_WORDS = {"datawars2": "DataWars2", "gw2ei": "GW2EI"}


def root_of(state_dir: str | Path) -> Path:
    return Path(state_dir) / "market" / "history"


def measure(state_dir: str | Path) -> dict[str, int]:
    """The contract's names and their counts."""
    root = root_of(state_dir)
    if not (root / MANIFEST).is_file() and not (root / JOURNAL).is_file() \
            and not (root / (MANIFEST + ".last-good")).is_file():
        return {}
    manifest = Manifest(root)
    if manifest.broken:
        return {"the manifest reads": 0}
    counts: dict[str, int] = {"the manifest reads": 1}
    for kinds in manifest.data["items"].values():
        for kind in KINDS:
            entry = kinds.get(kind)
            if not entry:
                continue
            for source, said in (entry.get("sources") or {}).items():
                lines = int(said.get("lines") or 0)
                if not lines:
                    continue
                head = f"{kind} from {SOURCE_WORDS.get(source, source)}"
                counts[f"{head}: items"] = counts.get(f"{head}: items", 0) + 1
                counts[f"{head}: lines"] = counts.get(f"{head}: lines", 0) + lines
                for name in manifest.fields_of(said.get("field_set")):
                    key = f"{head}: field {name}"
                    counts[key] = counts.get(key, 0) + 1
    return counts


def names_and_floors(counts: dict[str, Any]) -> list[dict[str, Any]]:
    """The contract's requirements from a measured store: every name, its count the floor."""
    return [{"name": name, "minimum": int(value)} for name, value in sorted(counts.items())]


__all__ = ["measure", "root_of", "names_and_floors"]
