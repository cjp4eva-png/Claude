"""The four build sites, in one shape (block 49; THE list items 197 and 198).

Since block 49 a character's pick list offers every build of its profession from FOUR sites: Snow Crows (its
benchmark builds as rotation 1 read them, and its AccessiBuilds - its low intensity builds), MetaBattle, GuildJen and
aw2.help.  Each site is a source of its own (:mod:`compass.rotations.site_source`), read once at the install's first
pass and again only at a game update; what each reads is kept in ONE SHAPE here:

* THE BUILD (:func:`entry`): its site, its mode ("raid" - his raid builds serve in fractals and strikes -, "open
  world" or "wvw"), its name, profession, specialisation (the elite one of its three trait lines, or the profession's
  own name for a core build), role, THE SITE'S "UPDATED" WORDS VERBATIM (his 336: shown as the site writes them, even
  when the sites differ), the low intensity mark, the APM where the site states it, the chat code, the page's bar and
  weapon sets, and what Compass read of its rotation ("ready", or why not);
* THE BUILD FILE (:func:`make_file`): ``<profession>/<slug>.json`` beside the Snow Crows ones, in the shape the
  overlay's feed reads - its ``kind`` ("loop": an opener walked before combat, then the loop; "priority": the opener,
  then "use these off cooldown, in this order" - his 335), ``precast`` (the opener) and ``loop`` (the loop's or the
  priority's steps), every step a skill number with its key slot tied to the page's own bar as block 48 (d) ties it
  (:meth:`compass.rotations.skills.Reference.slot_of`: the number, the flip, the name).

A build's slug is its file's name and his pick's key: the site's own slug behind the site's mark ("metabattle-",
"guildjen-", "aw2-"; Snow Crows' AccessiBuilds "accessibuilds-"), so no two sites' builds ever share one and the
benchmark builds' slugs - his picks of before - stay as they were.  Pure.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence

from ..everywhere import NO_ROTATION_COMPASS_CAN_READ
from .skills import Reference

SNOW_CROWS = "Snow Crows"
METABATTLE = "MetaBattle"
GUILDJEN = "GuildJen"
AW2 = "aw2.help"
#: Within a specialisation the sources in this fixed order (his 337: "just be consistent").
SITE_ORDER = (SNOW_CROWS, METABATTLE, GUILDJEN, AW2)
#: The mark before a site's own slug.
SLUG_MARK = {METABATTLE: "metabattle-", GUILDJEN: "guildjen-", AW2: "aw2-", SNOW_CROWS: "accessibuilds-"}
RAID, OPEN_WORLD, WVW = "raid", "open world", "wvw"
MODES = (RAID, OPEN_WORLD, WVW)
LOOP, PRIORITY = "loop", "priority"
#: A weapon swap written as a step (compass.rotations.shapes.SWAP).
SWAP = -1
WEAPON_SWAP = "Weapon Swap"
#: Raise by one whenever how a site's build file is made changes: every file made by older code is made again from
#: the pages kept on this PC at the next pass - no request (the Snow Crows source's MADE_BY, for the three sites).
SITE_MADE_BY = 1
#: The fewest steps a rotation read has to be offered on the strip.
FEWEST_STEPS = 2


def specialisation_of(ref: Reference, spec_ids: Iterable[int], profession: str = "") -> tuple[str, str]:
    """(the profession, the specialisation) of three trait lines: the elite one's name, or the profession's own name
    for a core build ("Guardian"); ("", "") when the reference knows none of them."""
    rows = [ref.specializations.get(int(s)) for s in spec_ids if s]
    rows = [r for r in rows if r]
    found = profession or next((str(r.get("profession") or "") for r in rows if r.get("profession")), "")
    elite = next((r for r in rows if r.get("elite")), None)
    if elite is not None:
        return str(elite.get("profession") or found).lower(), str(elite.get("name") or "")
    return found.lower(), found.title() if found else ""


def profession_of_words(ref: Reference, words: str) -> tuple[str, str]:
    """(the profession, the specialisation) a list's own word names ("willbender", "Dragonhunter", "guardian");
    ("", "") for a word that is neither."""
    key = str(words or "").strip().lower()
    if not key:
        return "", ""
    for row in ref.specializations.values():
        if str(row.get("name") or "").lower() == key:
            profession = str(row.get("profession") or "")
            return profession.lower(), (str(row["name"]) if row.get("elite") else profession.title())
    if key in ref.professions:
        return key, key.title()
    return "", ""


def weapon_flags(ref: Reference, profession: str) -> dict[str, set[str]]:
    prof = ref.professions.get(profession.lower()) or {}
    return {name.lower(): set(entry.get("flags") or ()) for name, entry in (prof.get("weapons") or {}).items()}


def sets_from_hands(hands: Sequence[str], ref: Reference, profession: str) -> list[tuple[str, ...]]:
    """Weapons named one after the other ("Scepter", "Dagger", "Scepter", "Pistol") as the sets they make: a
    two-handed weapon is a set; a main hand takes the off hand after it."""
    flags = weapon_flags(ref, profession)
    sets: list[tuple[str, ...]] = []
    at = 0
    names = [str(h).strip().title() for h in hands if str(h).strip()]
    while at < len(names):
        here = names[at]
        own = flags.get(here.lower(), set())
        if "TwoHand" in own or at + 1 >= len(names):
            sets.append((here,))
            at += 1
            continue
        after = flags.get(names[at + 1].lower(), set())
        if "Offhand" in after and "Mainhand" in own:
            sets.append((here, names[at + 1]))
            at += 2
        else:
            sets.append((here,))
            at += 1
    return sets


def named_sets(sets: Sequence[Sequence[str]]) -> dict[str, tuple[str, ...]]:
    """[("Pistol", "Pistol"), ("X", "Torch")] -> {"A": ("Pistol", "Pistol"), "B": ("Torch",)}: the first two sets as
    the game's A and B ("X", the other set's main hand, is no weapon of its own)."""
    named: dict[str, tuple[str, ...]] = {}
    for index, hands in enumerate(list(sets)[:2]):
        kept = tuple(h for h in hands if h and h.upper() != "X")
        if kept:
            named["AB"[index]] = kept
    return named


def weapons_words(sets: Sequence[Sequence[str]]) -> str:
    """"Pistol & Pistol / X & Torch" - the build's sets as Snow Crows writes a build's weapons."""
    return " / ".join(" & ".join(hands) for hands in sets if hands)


def step(ref: Reference, skill_id: int, *, profession: str, bar: Mapping[str, Any] | None,
         sets: Mapping[str, tuple[str, ...]], part: str = "") -> dict[str, Any]:
    """One step of a site's build file: the skill, its name and picture from Compass's reference, its key slot on
    the page's own bar (block 48 (d): by number, by flip, by name), no time (no site but Snow Crows has a log)."""
    if int(skill_id) == SWAP:
        said = {"skill_id": SWAP, "name": WEAPON_SWAP, "icon": "", "slot": "swap", "set": ""}
    else:
        row = ref.skill(int(skill_id)) or {}
        slot, weapon_set = ref.slot_of(int(skill_id), profession=profession, bar=dict(bar or {}), sets=sets)
        said = {"skill_id": int(skill_id), "name": str(row.get("name") or ""), "icon": str(row.get("icon") or ""),
                "slot": slot, "set": weapon_set}
    said.update({"ms": None, "duration": None, "cast_ms": None, "note": ""})
    if part:
        said["part"] = part
    return said


def entry(*, site: str, slug: str, url: str, name: str, mode: str, profession: str, specialisation: str,
          updated: str, low_intensity: bool, role: str = "", modes: Sequence[str] = (), low_marks: Sequence[str] = (),
          apm: int | None = None, apm_words: str = "", chat_code: str = "", bar: Mapping[str, Any] | None = None,
          weapons: Sequence[Sequence[str]] = (), rank: int = 0) -> dict[str, Any]:
    """One build of a site's list, in the shape every site keeps (the module's words); its rotation's fields are
    filled when its page is read (:func:`read_into`)."""
    return {"slug": slug, "site": site, "url": url, "name": name, "mode": mode, "modes": list(modes or [mode]),
            "profession": profession.lower(), "specialisation": specialisation, "role": role, "updated": updated,
            "low_intensity": bool(low_intensity), "low_marks": list(low_marks), "apm": apm,
            "apm_words": apm_words or (str(apm) if apm is not None else ""), "chat_code": chat_code,
            "bar": dict(bar) if bar else None, "weapons": [list(h) for h in weapons],
            "weapons_words": weapons_words(weapons), "rank": rank,
            "rotation_form": "", "kind": "", "steps": 0, "file": None, "says": ""}


#: A build no reader of Compass reads a rotation from: listed, offered with these words, never on the strip.
NO_ROTATION = NO_ROTATION_COMPASS_CAN_READ


def read_into(build: dict[str, Any], rotation: Mapping[str, Any], ref: Reference, *, read_at: str,
              game_build: int | None) -> dict[str, Any] | None:
    """The build's rotation as read: its file's document (None when nothing reads - the build keeps "no rotation
    Compass can read" and the reader's own words why)."""
    build["rotation_form"] = str(rotation.get("form") or "")
    steps = [s for s in rotation.get("steps") or () if isinstance(s, int)]
    opener = [s for s in rotation.get("opener") or () if isinstance(s, int)]
    kind = str(rotation.get("kind") or "")
    if kind not in (LOOP, PRIORITY) or len([s for s in steps if s != SWAP]) < FEWEST_STEPS:
        why = str(rotation.get("why") or "fewer than two steps of it name a skill")
        build.update({"kind": "", "steps": 0, "file": None, "says": f"{NO_ROTATION}: {why}"})
        return None
    profession = build["profession"]
    sets = named_sets(build.get("weapons") or ())
    bar = build.get("bar") or {}
    document = make_file(build, kind=kind, opener=[step(ref, s, profession=profession, bar=bar, sets=sets,
                                                        part="opener") for s in opener],
                         steps=[step(ref, s, profession=profession, bar=bar, sets=sets) for s in steps],
                         read_at=read_at, game_build=game_build, sets=sets)
    build.update({"kind": kind, "steps": len(steps), "file": f"{profession}/{build['slug']}.json", "says": ""})
    return document


def make_file(build: Mapping[str, Any], *, kind: str, opener: list[dict[str, Any]], steps: list[dict[str, Any]],
              read_at: str, game_build: int | None, sets: Mapping[str, tuple[str, ...]] | None = None,
              extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """A site build's file, in the shape the overlay's feed reads (the module's words)."""
    return {
        "what": ("One build of a build site, read once at a game update: its page's own words and parts, its "
                 "rotation as the page writes it - each step a skill of Compass's own reference, its key slot on "
                 "the page's bar. No site but Snow Crows times its steps by a log."),
        "made_by": SITE_MADE_BY, "slug": build["slug"], "name": build["name"], "site": build["site"],
        "mode": build["mode"], "profession": build["profession"], "specialisation": build["specialisation"],
        "low_intensity": bool(build.get("low_intensity")), "updated": build.get("updated") or "",
        "apm": build.get("apm"), "apm_words": build.get("apm_words") or "", "chat_code": build.get("chat_code") or "",
        "read_at": read_at, "game_build": game_build, "sources": {"page": build.get("url")},
        "kind": kind, "loop_kind": kind, "gear": {"bar": build.get("bar")},
        "sets": {k: list(v) for k, v in (sets or {}).items()},
        "precast": opener, "loop": steps, "food": None, "utility": None, "log": None,
        **dict(extra or {})}


def counts_of(builds: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    """"builds", "read" (a rotation on the strip), "cannot be read" (listed with its words) of a site's builds."""
    read = sum(1 for b in builds.values() if b.get("file"))
    return {"builds": len(builds), "read": read, "cannot be read": len(builds) - read}


def slug_for(site: str, own: str) -> str:
    return SLUG_MARK[site] + re.sub(r"[^a-z0-9]+", "-", own.lower()).strip("-")


__all__ = ["SNOW_CROWS", "METABATTLE", "GUILDJEN", "AW2", "SITE_ORDER", "SLUG_MARK", "RAID", "OPEN_WORLD", "WVW",
           "MODES", "LOOP", "PRIORITY", "SWAP", "SITE_MADE_BY", "NO_ROTATION", "FEWEST_STEPS", "specialisation_of",
           "sets_from_hands", "named_sets", "weapons_words", "step", "entry", "read_into", "make_file", "counts_of",
           "slug_for", "weapon_flags", "profession_of_words"]
