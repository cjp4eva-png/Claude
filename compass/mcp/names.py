"""What the game calls things, from the reference data on disk (phone 1, section 2).

Every look-up names what it reads: a currency id is "Karma", a skin id is its
skin's name, a story is "Path of Fire".  The names come from ArenaNet's own lists
Compass keeps under the reference folder (``api-*``), each read once, when first
asked for, and kept for the life of the process.

``find`` is the one search by name over all of them: items (the item search the
window uses), wallet currencies, achievements, masteries and their levels,
stories and their chapters, story seasons, quests, maps, skins, mounts, outfits,
gliders, minis, titles, novelties, mail carriers, finishers, emotes, jade bots,
skiffs, dyes, world bosses, map chests, raids, dungeons.  Names that repeat are
split by id: every match is its own row.
"""

from __future__ import annotations

import threading
import unicodedata
from pathlib import Path
from typing import Any, Iterable, Mapping

#: kind -> (reference folder, file, what a person calls one).
LISTS: dict[str, tuple[str, str, str]] = {
    "achievement": ("api-achievements", "achievements.jsonl", "achievement"),
    "achievement category": ("api-achievement-categories", "achievements-categories.jsonl", "achievement category"),
    "mastery": ("api-masteries", "masteries.jsonl", "mastery"),
    "story": ("api-stories", "stories.jsonl", "story"),
    "story season": ("api-story-seasons", "stories-seasons.jsonl", "story season"),
    "quest": ("api-quests", "quests.jsonl", "story step"),
    "map": ("api-maps", "maps.jsonl", "map"),
    "skin": ("api-skins", "skins.jsonl", "skin"),
    "mount": ("api-mount-types", "mounts-types.jsonl", "mount"),
    "mount skin": ("api-mount-skins", "mounts-skins.jsonl", "mount skin"),
    "outfit": ("api-outfits", "outfits.jsonl", "outfit"),
    "glider": ("api-gliders", "gliders.jsonl", "glider"),
    "mini": ("api-minis", "minis.jsonl", "miniature"),
    "title": ("api-titles", "titles.jsonl", "title"),
    "novelty": ("api-novelties", "novelties.jsonl", "novelty"),
    "mail carrier": ("api-mailcarriers", "mailcarriers.jsonl", "mail carrier"),
    "finisher": ("api-finishers", "finishers.jsonl", "finisher"),
    "emote": ("api-emotes", "emotes.jsonl", "emote"),
    "jade bot": ("api-jadebots", "jadebots.jsonl", "jade bot skin"),
    "skiff": ("api-skiffs", "skiffs.jsonl", "skiff skin"),
    "dye": ("api-colors", "colors.jsonl", "dye"),
    "world boss": ("api-worldbosses", "worldbosses.jsonl", "world boss"),
    "map chest": ("api-mapchests", "mapchests.jsonl", "map chest"),
    "raid": ("api-raids", "raids.jsonl", "raid"),
    "dungeon": ("api-dungeons", "dungeons.jsonl", "dungeon"),
    "home cat": ("api-home-cats", "home-cats.jsonl", "home instance cat"),
    "home node": ("api-home-nodes", "home-nodes.jsonl", "home instance node"),
    "homestead decoration": ("api-homestead-decorations", "homestead-decorations.jsonl", "homestead decoration"),
    "homestead glyph": ("api-homestead-glyphs", "homestead-glyphs.jsonl", "homestead glyph"),
    "pvp hero": ("api-pvp-heroes", "pvp-heroes.jsonl", "PvP hero"),
    "daily craft": ("api-dailycrafting", "dailycrafting.jsonl", "daily craft"),
    "profession": ("api-professions", "professions.jsonl", "profession"),
    "specialization": ("api-specializations", "specializations.jsonl", "specialization"),
    "wizard's vault objective": ("api-wizardsvault-objectives", "wizardsvault-objectives.jsonl",
                                 "Wizard's Vault objective"),
}

#: The kinds a name search looks through, besides items and currencies.  Home
#: nodes, cats and daily crafts are ids that read as names already.
SEARCHED: tuple[str, ...] = (
    "achievement", "mastery", "story", "story season", "quest", "map", "skin", "mount", "mount skin",
    "outfit", "glider", "mini", "title", "novelty", "mail carrier", "finisher", "emote", "jade bot", "skiff",
    "dye", "world boss", "map chest", "raid", "dungeon", "homestead decoration", "pvp hero",
)


def plain_key(text: Any) -> str:
    """A name as it is compared: no accents, no case, single spaces.

    His characters are called "Ñengo" and "Supply Side Jesùs"; a voice says
    "nengo" and "supply side jesus".
    """
    said = unicodedata.normalize("NFKD", str(text or ""))
    said = "".join(c for c in said if not unicodedata.combining(c))
    return " ".join(said.lower().replace("’", "'").split())


def _name_of(kind: str, row: Mapping[str, Any]) -> str:
    name = row.get("name") or row.get("title")
    if not name and kind == "mount":
        name = str(row.get("id") or "").replace("_", " ").title()
    return str(name or "")


class Names:
    """The reference lists by id and by name, each read once when first asked."""

    def __init__(self, reference_directory: str | Path) -> None:
        self.root = Path(reference_directory)
        self._lists: dict[str, dict[Any, dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def rows(self, kind: str) -> dict[Any, dict[str, Any]]:
        """Every record of one list, by its id ({} when the list is not on disk)."""
        with self._lock:
            held = self._lists.get(kind)
        if held is not None:
            return held
        folder, file, _ = LISTS[kind]
        found: dict[Any, dict[str, Any]] = {}
        path = self.root / folder / file
        if path.is_file():
            from ..sources.arenanet import read_rows

            try:
                for row in read_rows(path):
                    if isinstance(row, dict) and row.get("id") is not None:
                        found[row["id"]] = row
            except (OSError, ValueError):
                found = {}
        with self._lock:
            self._lists[kind] = found
        return found

    def get(self, kind: str, thing_id: Any) -> dict[str, Any] | None:
        rows = self.rows(kind)
        if thing_id in rows:
            return rows[thing_id]
        try:
            return rows.get(int(thing_id))
        except (TypeError, ValueError):
            return rows.get(str(thing_id))

    def name(self, kind: str, thing_id: Any, default: str = "") -> str:
        row = self.get(kind, thing_id)
        return _name_of(kind, row) if row else (default or f"{LISTS[kind][2]} {thing_id}")

    def named(self, kind: str, ids: Iterable[Any]) -> list[dict[str, Any]]:
        """Each id with its name, in the order given; an id the list lacks says so."""
        out = []
        for thing_id in ids:
            row = self.get(kind, thing_id)
            out.append({"id": thing_id, "name": _name_of(kind, row) if row else "",
                        "note": "" if row else f"not in Compass's copy of the game's {LISTS[kind][2]} list"})
        return out

    def matching(self, kind: str, text: str, *, limit: int | None = 20) -> list[dict[str, Any]]:
        """Records of one list whose name carries the text: exact first, then starting with it; ``limit`` None is
        every one (the find tool, block 43, section 1(f))."""
        wanted = plain_key(text)
        if not wanted:
            return []
        found = []
        for thing_id, row in self.rows(kind).items():
            name = _name_of(kind, row)
            key = plain_key(name)
            if wanted in key:
                found.append((key != wanted, not key.startswith(wanted), len(key), name, thing_id, row))
        found.sort(key=lambda t: t[:4])
        return [{"kind": kind, "id": t[4], "name": t[3], "exact": not t[0]} for t in found[:limit]]

    def mastery_levels(self, text: str) -> list[dict[str, Any]]:
        """Mastery LEVELS whose name carries the text ("High Vault" is a level of the springer's track)."""
        wanted = plain_key(text)
        out = []
        for mastery_id, row in self.rows("mastery").items():
            for index, level in enumerate(row.get("levels") or ()):
                key = plain_key(level.get("name"))
                if wanted and wanted in key:
                    out.append({"kind": "mastery level", "id": mastery_id, "level_index": index,
                                "name": str(level.get("name")), "track": str(row.get("name")),
                                "exact": key == wanted})
        out.sort(key=lambda m: (not m["exact"], m["name"]))
        return out


__all__ = ["Names", "LISTS", "SEARCHED", "plain_key"]
