"""Which entry of the event schedule is the same thing another list names.

Three lists name the timed things of the game, and none of them knows the
others: the event schedule Compass keeps (``reference/estreya``: it knows WHEN),
ArenaNet's own world bosses and map chests (``api-worldbosses``,
``api-mapchests``: what the game TICKS when he has done it today), and the
wiki's answer to which meta pays each map's daily chest (``wiki-metas``).  The
pin search offered "Inquest Golem Mark II · World Bosses" and "Inquest Golem
Mark II · world boss" side by side, each knowing half (his list, item 63; block
12, section 5b), and Appointments said "no time on record" for "Night and the
Enemy", which the schedule has under that very name (block 12, section 6d).

This is the one place that says two entries are the same thing, and it says so
only from what the lists themselves carry: first the ArenaNet id the schedule
entry names itself (``apiType`` and ``apiCode``: "Evolved Jungle Wurm" is
triple_trouble_wurm), then the entry's name, the title of the wiki page it links
to, its own key ("drakkar"), and - when every name differs - the map, where the
map has exactly one entry.  A pairing it cannot make is none, never a guess.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any, Iterable, Mapping

#: What a name is compared as: small letters and digits, "The " and "(meta event)" gone.
_NOT_WORDS = re.compile(r"[^0-9a-z]+")


def norm(name: Any) -> str:
    said = str(name or "").strip().lower()
    said = re.sub(r"\s*\(meta event\)\s*$", "", said)
    said = re.sub(r"^the\s+", "", said)
    return _NOT_WORDS.sub("", said)


def wiki_title(event: Mapping[str, Any]) -> str:
    """The title of the wiki page a schedule entry links to, as a name."""
    link = str(event.get("wiki") or "")
    if "/wiki/" not in link:
        return ""
    return urllib.parse.unquote(link.rsplit("/wiki/", 1)[1]).replace("_", " ")


def answers_to(name: str, event: Mapping[str, Any]) -> set[str]:
    """Every name a schedule entry answers to, compared as :func:`norm` does."""
    said = {norm(name), norm(wiki_title(event)), norm(event.get("key"))}
    said.discard("")
    return said


def _by_name(events: Mapping[str, Mapping[str, Any]], *names: str) -> tuple[str, Mapping[str, Any]] | None:
    wanted = {norm(n) for n in names if n}
    wanted.discard("")
    if not wanted:
        return None
    for name, event in events.items():
        if answers_to(name, event) & wanted:
            return name, event
    return None


def _by_map(events: Mapping[str, Mapping[str, Any]], map_ids: Iterable[int]) -> tuple[str, Mapping[str, Any]] | None:
    """The one schedule entry on this map, or none where there are several or none."""
    ids = {int(i) for i in map_ids if i}
    if not ids:
        return None
    on_it = [(name, event) for name, event in events.items()
             if not is_a_cycle(event)
             and ids & {int(i) for i in (event.get("mapIds") or ()) if str(i).lstrip("-").isdigit()}]
    return on_it[0] if len(on_it) == 1 else None


def _by_code(events: Mapping[str, Mapping[str, Any]], api_type: str, key: str,
             meta: str = "") -> tuple[str, Mapping[str, Any]] | None:
    """The schedule's entry that names this boss or chest by ArenaNet's own id."""
    coded = [(name, event) for name, event in events.items()
             if str(event.get("apiType") or "") == api_type and str(event.get("apiCode") or "") == key]
    if len(coded) <= 1:
        return coded[0] if coded else None
    if meta:
        named = [(name, event) for name, event in coded if norm(meta) in answers_to(name, event)]
        if len(named) == 1:
            return named[0]
    own = [(name, event) for name, event in coded if norm(name) == norm(wiki_title(event))]
    return own[0] if len(own) == 1 else None


def map_ids_named(names_by_id: Mapping[int, str], map_name: str) -> list[int]:
    """The map ids that carry this name."""
    wanted = norm(map_name)
    return [int(i) for i, said in names_by_id.items() if wanted and norm(said) == wanted]


def for_meta(events: Mapping[str, Mapping[str, Any]], meta: str, *, map_name: str = "",
             names_by_id: Mapping[int, str] | None = None) -> tuple[str, Mapping[str, Any]] | None:
    """The schedule's entry for a meta: by its name, or, when the names differ, by its map."""
    found = _by_name(events, meta)
    if found is not None:
        return found
    if map_name and names_by_id:
        return _by_map(events, map_ids_named(names_by_id, map_name))
    return None


#: The world's own clock - dawn, day, dusk, night, in Tyria and in Cantha - is
#: not a thing anybody is sent to.  Matched as words, "1 a day from the Verdant
#: Brink meta chest" named the schedule's "Day" and made it an appointment and a
#: START NOW on a row that needs the chest of a NIGHT meta (block 12, 6d).
_A_CYCLE = re.compile(r"day-night cycle", re.I)

#: The clause that names a meta only as another way of getting the thing: the
#: row does not wait for it (block 12, section 6e).
_THE_OTHER_WAY = re.compile(r"the other way:[^;]*", re.I)


def is_a_cycle(event: Mapping[str, Any]) -> bool:
    return bool(_A_CYCLE.search(str(event.get("category") or "")))


def named_in(text: str, events: Mapping[str, Mapping[str, Any]]) -> tuple[str, Mapping[str, Any]] | None:
    """The schedule entry a sentence names, as a whole name, or None.

    Never a name inside another word or phrase's letters, never the world's
    day-night clock, and never a meta named only as "the other way"; where two
    names are said, the longer one ("Night and the Enemy", not "Night").
    """
    said = _THE_OTHER_WAY.sub("", str(text or ""))
    best: tuple[str, Mapping[str, Any]] | None = None
    for name, event in events.items():
        if not name or is_a_cycle(event):
            continue
        if re.search(r"(?<![\w'])" + re.escape(name) + r"(?![\w'])", said, re.I):
            if best is None or len(name) > len(best[0]):
                best = (name, event)
    return best


def for_api(events: Mapping[str, Mapping[str, Any]], *, kind: str, key: str, name: str,
            metas: Mapping[str, Any] | None = None,
            names_by_id: Mapping[int, str] | None = None) -> tuple[str, Mapping[str, Any]] | None:
    """The schedule's entry for one of ArenaNet's world bosses or map chests.

    First by the schedule's own word: an entry that carries ArenaNet's id as its
    ``apiCode`` says it is that boss, or that it pays that chest (all fifteen
    world bosses and thirteen of the nineteen chests on 21 September).  Where
    several entries pay one chest (Auric Basin: Defending Tarir, Trial by Fire,
    Battle in Tarir) the one the wiki names as the chest's meta, else the one
    that is its own wiki page's subject.  Then, for what carries no code: a
    world boss by its name or its id ("drakkar", the schedule's own key); a map
    chest by the meta the wiki says pays it, and then by that meta's map.  A
    chest the wiki names no meta for (Janthir Syntri on 21 September) is paired
    by its own map - the rule block 12's 6d gave plan rows - where the map has
    exactly one entry (block 14, section 6b; list item 79); two or none is none.
    """
    meta = (metas or {}).get(key) if kind == "map chest" else None
    coded = _by_code(events, "worldboss" if kind == "world boss" else "mapchest", key,
                     str(getattr(meta, "meta", "") or ""))
    if coded is not None:
        return coded
    if kind == "world boss":
        return _by_name(events, name, key.replace("_", " "))
    if kind == "map chest":
        called = str(getattr(meta, "meta", "") or "").strip()
        where = str(getattr(meta, "map", "") or "").strip() or chest_map(name)
        if not called:
            if where and names_by_id:
                return _by_map(events, map_ids_named(names_by_id, where))
            return None
        return for_meta(events, called, map_name=where, names_by_id=names_by_id)
    return None


def chest_map(name: str) -> str:
    """The map a daily chest is named for: "Janthir Syntri" of "Janthir Syntri:
    Hero's Choice Chest"."""
    said = str(name or "")
    return said.split(":", 1)[0].strip() if ":" in said else ""


__all__ = ["norm", "wiki_title", "answers_to", "for_meta", "for_api", "map_ids_named", "named_in",
           "is_a_cycle", "chest_map"]
