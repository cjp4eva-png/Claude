"""Sentences about the game that no file on his disk holds.

One table today: what a lantern collection actually makes him do.  ArenaNet's
own requirement says "Transfer power to lanterns at points of interest in
<map>. These lanterns will only appear after 100% map exploration." and no more;
the lantern's name, that it works while mounted, and that he must leave the map
and come back in after finishing it are the wiki's, read by the design session
on 20 September 2026 and written down by hand.

It lives in ``compass/curated/`` beside the Black Lion Chest's odds, for the
same reason: he can read it and edit it, and it is checked against the data
before it is used.  The check here is ArenaNet's own requirement sentence - if
it stops saying "lantern", the table is refused and the row falls back to what
ArenaNet says.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

CURATED_DIR = Path(__file__).resolve().parent.parent / "curated"

_LANTERNS: dict[str, Any] | None = None


def lantern_words(path: Path | None = None) -> dict[str, Any]:
    """The curated sentences, or ``{}`` when the file is not there."""
    global _LANTERNS
    if _LANTERNS is None or path is not None:
        found = path or CURATED_DIR / "lantern_collections.json"
        try:
            words = json.loads(found.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            words = {}
        if path is not None:
            return words if isinstance(words, dict) else {}
        _LANTERNS = words if isinstance(words, dict) else {}
    return _LANTERNS


def words_for(record: Mapping[str, Any], path: Path | None = None) -> dict[str, Any]:
    """The curated sentences for this collection, or ``{}``.

    Only for a collection ArenaNet's own words still describe the way the table
    says: the word under ``applies_when`` has to be in the requirement.
    """
    words = lantern_words(path)
    when = str(words.get("applies_when") or "").strip().lower()
    if not words or not when:
        return {}
    said = str(record.get("requirement") or "").lower()
    return dict(words) if when in said else {}


__all__ = ["lantern_words", "words_for", "CURATED_DIR"]
