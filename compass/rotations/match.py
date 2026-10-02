"""His build recognised from his own character (rotation 1, section 2; his 64: "the build recognised from his
character's bar and traits, a list to pick from only when nothing matches").

THE CHARACTERS RULE: every character of the account's newest characters record is answered for, by name,
never a count in the code.  For each, its ACTIVE build tab (the three trait lines; the elite
specialisation is the one Compass's specialisations list calls elite) and its ACTIVE equipment tab (the
weapons of sets A and B, their types from Compass's items list) are matched against Snow Crows'
benchmarks list:

* the same profession and elite specialisation, and every weapon set the build names is one of his sets
  (a set the page names by one weapon matches his set with that main hand);
* several match: first the one whose name agrees with his gear (his equipment's stats carry Condition
  Damage: a "Condition" build; Power without it: a "Power" build), then a damage build before a boon or
  special one (Quickness, Alacrity, Heal, Kite), then Snow Crows' own order (the benchmark's rank);
* none matches: the sentence of everywhere.py ("no benchmark build matches <name>'s bar: <profession>,
  <specialisation>, <weapons>").

HIS PICK DECIDES THE BUILD, NEVER THE MATCH (block 42, section 2(b); his 167: "compass should have the build
data but I should manually select the builds").  Every character gets its PICK LIST - the builds of his elite
specialisation (of his profession when the bar has none) - and the match only ORDERS it: the builds his bar
matches first, in the order above, then the rest in the gear's order - never excluding one.  "matched" keeps the
likeliest (the first of the list, when the bar matches any) for the status line and for the builds the source
reads; it decides nothing.  His pick is the add-on's (its settings file's "rotation_picks", on the PC the game
runs on); where the game runs on this PC, the pick is read here and written into builds.json.

Pure apart from the reads: the record, the reference and the add-on's settings in; builds.json's
characters out.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from ..everywhere import NO_BENCHMARK_MATCH, NO_ELITE_SPECIALISATION, NO_WEAPONS
from .shapes import full_name, weapon_sets
from .skills import Reference

#: Builds a damage bar is matched to after the damage builds of the same weapons.
BOON_OR_SPECIAL = ("quickness", "alacrity", "heal", "kite")
#: The equipment slots of the two land weapon sets.
SET_SLOTS = {"A": ("WeaponA1", "WeaponA2"), "B": ("WeaponB1", "WeaponB2")}
#: The add-on's settings file and its key for his picks (the add-on writes it; Compass only reads it).
ADDON_SETTINGS = "overlay.json"
PICKS_KEY = "rotation_picks"


def newest_characters(archive_dir: str | Path) -> tuple[list[dict[str, Any]], str, str]:
    """Every character of the newest account record that read them whole: (their records, when it was read,
    the file).  The game's own ``/v2/characters/:id`` per character (``compass.mcp.live.Records``)."""
    from ..mcp.live import ACCOUNT, Records

    def rows_of(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{"name": str(r.get("name")), "value": r.get("value")} for r in rows
                if r.get("kind") == "character_record" and isinstance(r.get("value"), Mapping)]

    found = Records(archive_dir).newest(ACCOUNT, "character_records", rows_of=rows_of)
    if not found or not found[0]:
        return [], "", ""
    return list(found[0]), str(found[1] or ""), str(found[2] or "")


def bar_of(record: Mapping[str, Any]) -> dict[str, Any]:
    """A character's active bar: its trait lines, its skills and its two weapon sets' items with their stats."""
    tab = next((t for t in record.get("build_tabs") or () if t.get("is_active")), None) or {}
    build = tab.get("build") or {}
    skills = build.get("skills") or {}
    equipment = next((t for t in record.get("equipment_tabs") or () if t.get("is_active")), None) or {}
    worn = {str(e.get("slot")): e for e in equipment.get("equipment") or () if isinstance(e, Mapping)}
    return {"profession": str(record.get("profession") or ""), "level": record.get("level"),
            "specializations": [{"id": s.get("id"), "traits": list(s.get("traits") or ())}
                                for s in build.get("specializations") or ()],
            "bar": {"heal": skills.get("heal"), "utilities": list(skills.get("utilities") or ()),
                    "elite": skills.get("elite")},
            "weapons": {slot: worn[slot].get("id") for set_slots in SET_SLOTS.values() for slot in set_slots
                        if slot in worn and worn[slot].get("id")},
            "stats": [((e.get("stats") or {}).get("id")) for e in worn.values() if (e.get("stats") or {}).get("id")]}


def sets_of(weapons: Mapping[str, Any], items: Mapping[int, Mapping[str, Any]], ref: Reference) -> dict[str, tuple[str, ...]]:
    """{"A": ("Pistol", "Pistol"), "B": ("Shortbow",)}: each land set's main hand and off hand, by type."""
    sets: dict[str, tuple[str, ...]] = {}
    for name, (main, off) in SET_SLOTS.items():
        hands = tuple(ref.weapon_type(items.get(int(weapons[slot]))) for slot in (main, off) if weapons.get(slot))
        hands = tuple(h for h in hands if h)
        if hands:
            sets[name] = hands
    return sets


def weapons_words(sets: Mapping[str, Sequence[str]]) -> str:
    """"Pistol & Pistol / Shortbow", as Snow Crows writes a build's weapons."""
    return " / ".join(" & ".join(hands) for _, hands in sorted(sets.items()))


def sets_match(site: Sequence[Sequence[str]], his: Mapping[str, Sequence[str]]) -> bool:
    """Every set the build names is one of his: by its main hand and off hand, or by its main hand alone when
    the page names one weapon; two sets of the page are two different sets of his."""
    if not site:
        return False
    free = dict(his)
    for hands in site:
        hit = None
        for name, mine in free.items():
            if (len(hands) == 1 and mine and mine[0] == hands[0]) or tuple(mine) == tuple(hands):
                hit = name
                break
        if hit is None:
            return False
        free.pop(hit)
    return True


def _order(row: Mapping[str, Any], kind: str) -> tuple[int, int, int]:
    name = str(row.get("name") or "").lower()
    agrees = 0 if kind and name.startswith(kind) else 1
    special = 1 if any(word in name for word in BOON_OR_SPECIAL) else 0
    return agrees, special, int(row.get("rank") or 0)


def read_picks(addon_dir: str | Path | None) -> dict[str, str]:
    """His picks from the add-on's own settings file (``rotation_picks``: character -> build slug), on the PC
    the game runs on; nothing when there is no add-on folder here."""
    if not addon_dir:
        return {}
    try:
        said = json.loads((Path(addon_dir) / ADDON_SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    picks = said.get(PICKS_KEY) if isinstance(said, Mapping) else None
    return {str(k): str(v) for k, v in (picks or {}).items() if k and v} if isinstance(picks, Mapping) else {}


def match(characters: Iterable[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]], ref: Reference,
          picks: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """Each character answered: its pick list, the builds its bar matches first - the likeliest as "matched" - or,
    when none matches, the sentence that says so; and his pick when it is one of the list."""
    characters = list(characters)
    bars = {str(c["name"]): bar_of(c["value"]) for c in characters}
    items = ref.items({int(i) for bar in bars.values() for i in bar["weapons"].values()})
    picks = dict(picks or {})
    answered: list[dict[str, Any]] = []
    for name, bar in bars.items():
        profession = bar["profession"]
        elite = ref.elite_of(s.get("id") for s in bar["specializations"])
        sets = sets_of(bar["weapons"], items, ref)
        kind = ref.stat_kind(bar["stats"])
        mine = [r for r in rows if str(r.get("profession")) == profession.lower()]
        # His pick list: the builds of his elite specialisation, of his profession when the bar has none.
        pool = [r for r in mine if elite is not None and str(r.get("specialisation")) == str(elite.get("name"))] \
            or (mine if elite is None else [])
        candidates = [r for r in pool if elite is not None
                      and sets_match(weapon_sets(str(r.get("weapons") or "")), sets)]
        candidates.sort(key=lambda r: _order(r, kind))
        # The match only orders it (his 167): the builds his bar matches first, then the rest in the gear's order.
        matching = {id(r) for r in candidates}
        rest = sorted((r for r in pool if id(r) not in matching), key=lambda r: _order(r, kind))
        entry: dict[str, Any] = {
            "character": name, "profession": profession, "level": bar["level"],
            "specialisation": str(elite.get("name")) if elite else None,
            "weapons": weapons_words(sets), "gear": kind or None, "bar": bar["bar"],
            "sets": {k: list(v) for k, v in sets.items()},
            "matched": None, "why": "", "sentence": "", "choices": [_build_of(r) for r in candidates + rest],
            "pick": None}
        if candidates:
            # The likeliest - first on the list; it decides nothing (his pick does).
            entry["matched"] = _build_of(candidates[0])
            others = [full_name(r) for r in candidates[1:]]
            entry["why"] = (f"{profession}, {elite.get('name')}, {weapons_words(sets)}"
                            + (f"; {kind} by the gear's stats" if kind else "")
                            + (f"; also matching, after it: {'; '.join(others)}" if others else ""))
        else:
            entry["sentence"] = NO_BENCHMARK_MATCH.format(
                name=name, profession=profession,
                specialisation=str(elite.get("name")) if elite else NO_ELITE_SPECIALISATION,
                weapons=weapons_words(sets) or NO_WEAPONS)
        picked = picks.get(name)
        if picked and any(c["slug"] == picked for c in entry["choices"]):
            entry["pick"] = picked
        answered.append(entry)
    return answered


def _build_of(row: Mapping[str, Any]) -> dict[str, Any]:
    return {"slug": row["slug"], "name": full_name(row), "profession": row["profession"],
            "specialisation": row.get("specialisation"), "url": row["url"], "log": row.get("log"),
            "rank": row.get("rank")}


__all__ = ["newest_characters", "bar_of", "sets_of", "sets_match", "weapons_words", "match", "read_picks",
           "ADDON_SETTINGS", "PICKS_KEY", "BOON_OR_SPECIAL"]
