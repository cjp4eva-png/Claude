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
import re
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from ..everywhere import NO_BENCHMARK_MATCH, NO_ELITE_SPECIALISATION, NO_WEAPONS
from .shapes import full_name, weapon_sets
from .sites import SITE_ORDER, SNOW_CROWS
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
    # Snow Crows' names open with the build's kind ("Condition Willbender"); the other sites' carry it as a word
    # ("Willbender - Condi DPS"): either agrees with his gear's kind.
    words = set(re.findall(r"[a-z]+", name))
    agrees = 0 if kind and (name.startswith(kind) or (row.get("site") not in (None, "", SNOW_CROWS) and (
        kind in words or (kind == "condition" and "condi" in words)))) else 1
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


def _site_sets_match(site: Sequence[Sequence[str]], his: Mapping[str, Sequence[str]]) -> bool:
    """A site's weapon sets against his: as :func:`sets_match`, a set the page names with "X" (the other set's main
    hand) matched by its off hand alone."""
    named = [tuple(h for h in hands if h) for hands in site if hands]
    if not named:
        return False
    free = dict(his)
    for hands in named:
        hit = None
        for name, mine in free.items():
            mine = tuple(mine)
            if hands[0].upper() == "X":
                ok = len(hands) > 1 and len(mine) > 1 and mine[1] == hands[1]
            else:
                ok = (len(hands) == 1 and bool(mine) and mine[0] == hands[0]) or mine == hands
            if ok:
                hit = name
                break
        if hit is None:
            return False
        free.pop(hit)
    return True


def _sets_of_row(row: Mapping[str, Any]) -> list[tuple[str, ...]]:
    if row.get("site") in (None, "", SNOW_CROWS) and not row.get("accessibuild"):
        return weapon_sets(str(row.get("weapons") or ""))
    return [tuple(h) for h in row.get("weapons") or () if h]


def place(row: Mapping[str, Any], profession: str) -> tuple[int, int, str, int]:
    """Where a build stands in a pick list (block 49, section 3; his 337 - "low intensity builds and then the
    specialisations in no particular order, just be consistent"): the low intensity builds first (any source, any
    specialisation), then the specialisations alphabetically by name - the core profession's own builds last -, within
    each the sources in a fixed order (Snow Crows, MetaBattle, GuildJen, aw2.help)."""
    spec = str(row.get("specialisation") or "")
    core = 1 if not spec or spec.lower() == profession.lower() else 0
    site = SITE_ORDER.index(row["site"]) if row.get("site") in SITE_ORDER else 0
    return (0 if row.get("low_intensity") else 1, core, spec.lower(), site)


def match(characters: Iterable[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]], ref: Reference,
          picks: Mapping[str, str] | None = None, *, others: Sequence[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """Each character answered (block 49, section 3; his 337): its pick list - EVERY build of its profession from the
    four sites (Snow Crows' benchmark ``rows`` and ``others``: its AccessiBuilds and the other sites' builds), the
    raid and open world builds in ``choices`` and the WvW builds apart in ``choices_wvw`` (never in the same list),
    each in the order of :func:`place`, the builds its bar matches first within their own specialisation and site;
    the likeliest of them all as "matched" - or, when none matches, the sentence that says so; and his pick when it
    is one of the lists.  His pick decides the build, never the match (block 42, section 2(b))."""
    characters = list(characters)
    bars = {str(c["name"]): bar_of(c["value"]) for c in characters}
    items = ref.items({int(i) for bar in bars.values() for i in bar["weapons"].values()})
    picks = dict(picks or {})
    # Snow Crows' benchmark builds are raid builds (its list names its section "raids").
    every = [dict(r, site=r.get("site") or SNOW_CROWS, mode="raid", modes=["raid"]) for r in rows] + \
        [dict(r) for r in others]
    answered: list[dict[str, Any]] = []
    for name, bar in bars.items():
        profession = bar["profession"]
        elite = ref.elite_of(s.get("id") for s in bar["specializations"])
        sets = sets_of(bar["weapons"], items, ref)
        kind = ref.stat_kind(bar["stats"])
        # His pick list: every build of his profession (not only his elite specialisation's - block 49, section 3).
        mine = [r for r in every if str(r.get("profession") or "").lower() == profession.lower()]
        matching = {id(r) for r in mine if elite is not None and not _is_wvw_only(r)
                    and str(r.get("specialisation")) == str(elite.get("name"))
                    and (sets_match(_sets_of_row(r), sets) if r["site"] == SNOW_CROWS and not r.get("accessibuild")
                         else _site_sets_match(_sets_of_row(r), sets))}
        # The likeliest kept as today (block 49, section 3): Snow Crows' benchmark builds first, as rotation 1 chose
        # among them - the gear's kind, damage before boons, its rank -; another site's (or an AccessiBuild) only where
        # none of them matches, the sites in their order (each site names its builds its own way: "[aDPS]" is no word
        # the gear's or the boon's order reads, so the sites are never mixed in one order).
        candidates = sorted((r for r in mine if id(r) in matching),
                            key=lambda r: (SITE_ORDER.index(r["site"]) if r["site"] in SITE_ORDER else 0,
                                           1 if r.get("accessibuild") else 0, *_order(r, kind)))

        def key(r: Mapping[str, Any]) -> tuple:
            return (*place(r, profession), 0 if id(r) in matching else 1, *_order(r, kind))

        pve = sorted((r for r in mine if _modes(r) & {"raid", "open world"}), key=key)
        wvw = sorted((r for r in mine if "wvw" in _modes(r)), key=key)
        entry: dict[str, Any] = {
            "character": name, "profession": profession, "level": bar["level"],
            "specialisation": str(elite.get("name")) if elite else None,
            "weapons": weapons_words(sets), "gear": kind or None, "bar": bar["bar"],
            "sets": {k: list(v) for k, v in sets.items()},
            "matched": None, "why": "", "sentence": "", "choices": [_build_of(r) for r in pve],
            "choices_wvw": [_build_of(r) for r in wvw], "pick": None}
        if candidates:
            # The likeliest across the four sites; it decides nothing (his pick does).
            entry["matched"] = _build_of(candidates[0])
            also = [str(_build_of(r)["name"]) for r in candidates[1:]]
            entry["why"] = (f"{profession}, {elite.get('name')}, {weapons_words(sets)}"
                            + (f"; {kind} by the gear's stats" if kind else "")
                            + (f"; also matching, after it: {'; '.join(also)}" if also else ""))
        else:
            entry["sentence"] = NO_BENCHMARK_MATCH.format(
                name=name, profession=profession,
                specialisation=str(elite.get("name")) if elite else NO_ELITE_SPECIALISATION,
                weapons=weapons_words(sets) or NO_WEAPONS)
        picked = picks.get(name)
        if picked and any(c["slug"] == picked for c in entry["choices"] + entry["choices_wvw"]):
            entry["pick"] = picked
        answered.append(entry)
    return answered


def _modes(row: Mapping[str, Any]) -> set[str]:
    return {str(m) for m in (row.get("modes") or [row.get("mode") or "raid"])}


def _is_wvw_only(row: Mapping[str, Any]) -> bool:
    return _modes(row) == {"wvw"}


def _build_of(row: Mapping[str, Any]) -> dict[str, Any]:
    """A pick list's entry: who the build is and where its file is - its words, readiness and reason are written in
    by the pass that reads the builds (compass.rotations.source)."""
    site = row.get("site") or SNOW_CROWS
    benchmark = site == SNOW_CROWS and not row.get("accessibuild")
    return {"slug": row["slug"], "name": full_name(row) if benchmark else str(row.get("name") or row["slug"]),
            "profession": str(row["profession"]).lower(), "specialisation": row.get("specialisation"),
            "url": row.get("url"), "log": row.get("log"), "rank": row.get("rank"), "site": site,
            "mode": str(row.get("mode") or "raid"), "low_intensity": bool(row.get("low_intensity")),
            "updated": str(row.get("updated") or ""), "apm": row.get("apm"),
            "apm_words": str(row.get("apm_words") or "")}


__all__ = ["newest_characters", "bar_of", "sets_of", "sets_match", "weapons_words", "match", "read_picks", "place",
           "ADDON_SETTINGS", "PICKS_KEY", "BOON_OR_SPECIAL"]
