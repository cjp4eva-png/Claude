"""What the three sites send, read - and refused when it changed shape (rotation 1, section 1).

Pure: text or JSON in, plain dicts out.  Every reader names what it expects and raises
:class:`ShapeChanged` with the sentence of what it did not find, so a page or a log that changed
shape is refused and the build's old file is kept (the source catches it).  The shape checks:

* THE BENCHMARKS LIST (snowcrows.com/benchmarks): at least ``LIST_FLOOR`` rows, each with its build
  page (``/builds/<mode>/<profession>/<slug>``), the build's name and its specialisation;
* THE BUILD PAGE (snowcrows.com/builds/...): its benchmark log's link (dps.report), the skill bar of
  five (heal, three utilities, elite), three trait lines, a weapon set, and at least one skill
  sequence in its rotation (skills joined by arrows) - Snow Crows writes skills and items as GW2
  Armory embeds (``data-armory-embed="skills" data-armory-ids="72927"``), read by number;
* THE LOG (dps.report/getJson?permalink=...): Elite Insights' JSON with a game build, a duration, a
  first player with a rotation of casts (``castTime`` and ``duration`` in ms) and a skill map;
* THE SIMULATOR'S PRESETS (Kadenar/gw2-combat-simulator, data/gw2/...): a manifest of sections with
  presets (label, build, rotation, snowCrowsUrl, upToDate), a build file with its profession and
  chosen skills, a rotation file with its ordered list.
"""

from __future__ import annotations

import html as _html
import re
from typing import Any, Mapping

#: Fewer rows than this and the benchmarks list changed shape (188 on 29 Sep 2026).
LIST_FLOOR = 50


class ShapeChanged(ValueError):
    """What a site sent is not the shape this reader was written for."""


def _text(fragment: str) -> str:
    """Tags out, entities read, spaces folded."""
    without = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", _html.unescape(without)).strip()


def _no_blocks(page: str) -> str:
    """Livewire's ``<!--[if BLOCK]><![endif]-->`` markers out: they sit between every tag."""
    return re.sub(r"<!--\[if (?:BLOCK|ENDBLOCK)\]><!\[endif\]-->", "", page)


# ---------------------------------------------------------------- the benchmarks list --

_ROW_START = re.compile(r"""x-bind:class="!list \? 'bg-neutral-800/30 p-4'""")
_PAGE = re.compile(r'href="(/builds/([a-z-]+)/([a-z-]+)/([a-z0-9-]+))"')
_SPEC = re.compile(r'<div class="uppercase text-xs font-bold text-[a-z-]+">\s*([^<]+?)\s*</div>')
_NAME = re.compile(r'class="font-medium line-clamp-1">\s*([^<]+?)\s*<')
_WEAPONS = re.compile(r'<span class="mr-1">([^<]*)</span>')
_BEST = re.compile(r'style="width: [0-9.]+%">\s*<i[^>]*></i>\s*([0-9,]+)')
_AVERAGE = re.compile(r'fa-tilde[^>]*></i>\s*([0-9,]+)')
_LOG = re.compile(r'href="https://(?:b\.)?dps\.report/([A-Za-z0-9_-]+)"')


def _number(text: str | None) -> int | None:
    if not text:
        return None
    digits = text.replace(",", "").strip()
    return int(digits) if digits.isdigit() else None


def benchmarks(page: str) -> list[dict[str, Any]]:
    """Every row of Snow Crows' benchmarks list, in its own order (the rank is the order)."""
    page = _no_blocks(page)
    starts = [m.start() for m in _ROW_START.finditer(page)]
    rows: list[dict[str, Any]] = []
    for index, start in enumerate(starts):
        chunk = page[start: starts[index + 1] if index + 1 < len(starts) else len(page)]
        where, spec, name = _PAGE.search(chunk), _SPEC.search(chunk), _NAME.search(chunk)
        if where is None or spec is None or name is None:
            continue
        weapons = _WEAPONS.search(chunk)
        log = _LOG.search(chunk)
        rows.append({"rank": len(rows) + 1, "url": "https://snowcrows.com" + where.group(1),
                     "mode": where.group(2), "profession": where.group(3), "slug": where.group(4),
                     "specialisation": _html.unescape(spec.group(1)).strip(),
                     "name": _html.unescape(name.group(1)).strip(),
                     "weapons": _html.unescape(weapons.group(1)).strip() if weapons else "",
                     "best": _number(m.group(1)) if (m := _BEST.search(chunk)) else None,
                     "average": _number(m.group(1)) if (m := _AVERAGE.search(chunk)) else None,
                     "log": log.group(1) if log else None})
    if len(rows) < LIST_FLOOR:
        raise ShapeChanged(f"the benchmarks list holds {len(rows)} builds with a page, a name and a "
                           f"specialisation; at least {LIST_FLOOR} were expected")
    return rows


def full_name(row: Mapping[str, Any]) -> str:
    """"Condition Antiquary - Spear": the build's name as Snow Crows' own pages title it."""
    return f"{row['name']} - {row['weapons']}" if row.get("weapons") else str(row["name"])


#: Snow Crows' weapon words to the game's own (the professions list's and the skills' ``weapon_type``).
SITE_WEAPON = {"shortbow": "Shortbow", "short bow": "Shortbow", "longbow": "Longbow", "harpoon gun": "Speargun",
               "speargun": "Speargun"}


def weapon_sets(words: str) -> list[tuple[str, ...]]:
    """"Made - Rifle / Dagger & Dagger" -> [("Rifle",), ("Dagger", "Dagger")]: the sets after the variant's name,
    each its main hand and its off hand."""
    words = _html.unescape(words or "")
    if " - " in words:
        words = words.rsplit(" - ", 1)[1]
    sets: list[tuple[str, ...]] = []
    for one in words.split("/"):
        hands = tuple(SITE_WEAPON.get(h.strip().lower(), h.strip().title()) for h in one.split("&") if h.strip())
        if hands:
            sets.append(hands)
    return sets


# ---------------------------------------------------------------- the build page --

_SKILLS_EMBED = re.compile(r'data-armory-embed="skills" data-armory-ids="([0-9,]+)"')
#: A trait line's embed; its traits may be written with spaces after the commas ("1914, 1923, 526" - an AccessiBuild's
#: page, block 49).
_SPEC_EMBED = re.compile(r'data-armory-embed="specializations" data-armory-ids="(\d+)" data-armory-\1-traits="([0-9, ]*)"')
_ITEM_EMBED = re.compile(r'<div data-armory-embed="items"([^>]*)>')
_IDS = re.compile(r'data-armory-ids="(\d+)"')
_TABLE_HEAD = re.compile(r'<th colspan="2">([^<]+)</th>')
_ROW = re.compile(r"<tr>(.*?)</tr>", re.S)
_LABEL = re.compile(r'<p class="mb-1">(.*?)</p>', re.S)
_LI = re.compile(r"<li>(.*?)</li>", re.S)
_ARROW = "fa-arrow-right"
_ARROW_TAG = re.compile(r'<i class="fas fa-arrow-right[^"]*"></i>')
#: A named part of the loop: an expander whose title ends with "Loop" ("Shroud Loop", "Spear Loop"), its list after it.
_SUBLOOP = re.compile(r'font-medium cursor-pointer"><i[^>]*></i>\s*([^<]*?Loop)\s*</div>(.*?)(?=font-medium cursor-pointer"|\Z)',
                      re.S)
#: A weapon swap the page writes as a step of its loop ("Weapon Swap to Greatsword").
SWAP = -1


def _skill_ids(fragment: str) -> list[int]:
    found: list[int] = []
    for match in _SKILLS_EMBED.finditer(fragment):
        found.extend(int(x) for x in match.group(1).split(",") if x)
    return found


def _item_row(fragment: str) -> dict[str, Any] | None:
    """One gear row: the item, its stat and its upgrades from the embed's own attributes."""
    embed = _ITEM_EMBED.search(fragment)
    if embed is None:
        return None
    attributes = embed.group(1)
    ids = _IDS.search(attributes)
    if ids is None:
        return None
    item = int(ids.group(1))
    stat = re.search(rf'data-armory-{item}-stat="(\d+)"', attributes)
    upgrades = re.search(rf'data-armory-{item}-upgrades="([0-9,]+)"', attributes)
    label = _LABEL.search(fragment)
    return {"item_id": item, "stat_id": int(stat.group(1)) if stat else None,
            "upgrades": [int(x) for x in upgrades.group(1).split(",") if x] if upgrades else [],
            "label": _text(label.group(1)) if label else ""}


def _region(page: str, start_markers: tuple[str, ...], end_markers: tuple[str, ...], begin: int = 0) -> tuple[int, int]:
    starts = [page.find(m, begin) for m in start_markers]
    starts = [s for s in starts if s >= 0]
    if not starts:
        return -1, -1
    start = min(starts)
    ends = [page.find(m, start + 1) for m in end_markers]
    ends = [e for e in ends if e > start]
    return start, (min(ends) if ends else len(page))


def build_page(page: str, *, benchmark: bool = True) -> dict[str, Any]:
    """Snow Crows' build page by number: the log, the bar, the traits, the gear, the precast, the loop - and its own
    words, "Updated <date>" and the balance it was written for (block 49, section 1(a)).  ``benchmark`` False: an
    AccessiBuild's page (block 49), which has no benchmark log and no loop - its bar, traits, gear and words only
    (its rotation: :func:`compass.rotations.accessibuilds.rotation`)."""
    from .accessibuilds import page_words

    page = _no_blocks(page)
    said: dict[str, Any] = {}
    title = re.search(r"<title>(.*?)</title>", page, re.S)
    said["title"] = _text(title.group(1)) if title else ""
    said["words"] = page_words(page)
    log = _LOG.search(page)
    if log is None and benchmark:
        raise ShapeChanged("the build page links no benchmark log on dps.report")
    said["log"] = log.group(1) if log else None
    bar = next((ids for ids in (_skill_ids(m.group(0)) for m in _SKILLS_EMBED.finditer(page)) if len(ids) == 5), None)
    if bar is not None:
        said["bar"] = {"heal": bar[0], "utilities": bar[1:4], "elite": bar[4]}
    else:
        # A revenant's page writes its bar as its two LEGENDS (block 43, section 3; the facts' PART 4): their stance
        # skills, read into each legend's heal, utilities and elite with the game's legends list (api-legends) when
        # the build is made (compass.rotations.skills.Reference.legend_bar).
        skills_at = page.find('id="skills"')
        first = _SKILLS_EMBED.search(page, skills_at) if skills_at >= 0 else None
        legends = _skill_ids(first.group(0)) if first is not None else []
        if len(legends) != 2:
            raise ShapeChanged("the build page has no skill bar of five (heal, three utilities, elite), and no two "
                               "legends either")
        said["bar"] = {"legends": legends}
    lines = [{"id": int(m.group(1)), "traits": [int(x) for x in m.group(2).replace(" ", "").split(",") if x]}
             for m in _SPEC_EMBED.finditer(page)]
    if len(lines) != 3:
        raise ShapeChanged(f"the build page has {len(lines)} trait lines, not 3")
    said["specializations"] = lines

    # The gear tables: every row under its table's head ("Primary Weapon Set", "Other Items", ...).
    heads = [(m.start(), _text(m.group(1))) for m in _TABLE_HEAD.finditer(page)]
    first_gear = page.find('data-armory-embed="items"')
    gear_end = page.find('id="skills"')
    if first_gear < 0 or gear_end < 0:
        raise ShapeChanged("the build page has no gear table")
    gear: list[dict[str, Any]] = []
    for match in _ROW.finditer(page, first_gear - 2000 if first_gear > 2000 else 0, gear_end):
        row = _item_row(match.group(1))
        if row is None:
            continue
        section = ""
        for at, name in heads:
            if at < match.start():
                section = name
        row["section"] = section or "Armour and trinkets"
        gear.append(row)
    weapons = [r for r in gear if "Weapon Set" in r["section"]]
    if not weapons:
        raise ShapeChanged("the build page's gear has no weapon set")
    said["gear"] = gear
    said["food"] = next((r["item_id"] for r in gear if r["label"] == "Food"), None)
    said["utility"] = next((r["item_id"] for r in gear if r["label"] == "Utility"), None)
    if not benchmark:
        return said

    # The opener: the "Precast" paragraph's skills, then the first list's steps in order.
    start, end = _region(page, ('id="opener"',), ("Rotation Concept", 'id="rotation', "Rotation Notes",
                                                   'id="crowd-control"'))
    precast: list[int] = []
    opener: list[list[int]] = []
    if start >= 0:
        region = page[start:end]
        for paragraph in re.findall(r"<p>(.*?)</p>", region, re.S):
            if "precast" in _text(paragraph).lower():
                precast.extend(_skill_ids(paragraph))
        first_list = re.search(r"<(ol|ul)>(.*?)</\1>", region, re.S)
        if first_list is not None:
            for item in _LI.findall(first_list.group(2)):
                ids = _skill_ids(item)
                if ids:
                    opener.append(ids)
    # The page's rotation part, from its own id to its crowd-control table: where block 43's readers look.
    from . import layouts

    part_start, part_end = _region(page, ('id="rotation',), ('id="crowd-control"', "Crowd Control</h3>",
                                                             "Have a comment or question"))
    rotation_part = page[part_start:part_end] if part_start >= 0 else ""
    if not opener and rotation_part:
        # An opener written as a part of its own, an expander titled "Opener" (block 43, section 3).
        opener = layouts.opener_part(rotation_part)
    said["precast"] = precast
    said["opener"] = opener

    # The loop, in one of the two ways rotation 1 read (``loop_of``) - and only when neither finds it, the ways block
    # 43 added (compass.rotations.layouts): loop parts, loop tables, a priority table, priority lists.
    start, end = _region(page, ("Rotation Concept", 'id="rotation', 'id="loop"'), ("Rotation Notes", 'id="crowd-control"'),
                         begin=start if start >= 0 else 0)
    sequences = loop_of(page[start:end]) if start >= 0 else []
    kind = "loop"
    if not sequences and rotation_part:
        sequences, kind = layouts.read(rotation_part)
    if not sequences:
        raise ShapeChanged("the build page's rotation has no loop Compass can read: no skills joined by arrows, no "
                           "named loops, no loop part or loop table, no priority table or list")
    said["sequences"] = sequences
    said["loop_kind"] = kind
    # Which artifacts or kits the page sorts as offensive and defensive (Antiquary's F2 and F3), by its tables.
    said["offensive"] = _skill_ids(page[slice(*_region(page, ("Offensive Artifact",), ("Defensive Artifact",)))]) \
        if "Offensive Artifact" in page else []
    said["defensive"] = _skill_ids(page[slice(*_region(page, ("Defensive Artifact",), ("Equipment Notes", "Rotation")))]) \
        if "Defensive Artifact" in page else []
    return said


def loop_of(region: str) -> list[list[int]]:
    """The loop of a build page's rotation part, as the page writes it:

    * NAMED LOOPS (the Reaper's page: a "Loop" list - "Spear -> Weapon Swap to Greatsword", "Shroud", ... - and an
      expander per named loop, "Shroud Loop", "Spear Loop", each an ordered list of skills): the list's parts in
      its order, each part the named loop's skills (a list item's skills in order) or a weapon swap (``SWAP``);
      with no such list, the named loops in the page's order;
    * SEQUENCES (the Antiquary's page, "Rotation Concept"): every list item that joins skills with arrows.
    """
    named: dict[str, list[int]] = {}
    for match in _SUBLOOP.finditer(region):
        title = _text(match.group(1)).lower()
        first_list = re.search(r"<ol>(.*?)</ol>", match.group(2), re.S)
        if first_list is None:
            continue
        ids = [skill for item in _LI.findall(first_list.group(1)) for skill in _skill_ids(item)]
        body = match.group(2)
        if body.count("<ol") + body.count("<ul") > 1 or "<table" in body:
            # A named loop written in several lists or in a table, a legend a column (the revenant pages, block 43,
            # section 3): every step of it (compass.rotations.layouts.steps), never its first list alone.
            from .layouts import steps

            fuller = steps(body)
            if len(fuller) > len(ids):
                ids = fuller
        if ids:
            named[title[: -len(" loop")].strip() if title.endswith(" loop") else title] = ids
    if named:
        first_expander = region.find('font-medium cursor-pointer"')
        top = re.search(r"<ol>(.*?)</ol>", region[: first_expander if first_expander > 0 else len(region)], re.S)
        sequences: list[list[int]] = []
        if top is not None:
            for item in _LI.findall(top.group(1)):
                for part in _ARROW_TAG.split(item):
                    words = _text(part).lower()
                    if "weapon swap" in words:
                        sequences.append([SWAP])
                    elif words in named:
                        sequences.append(list(named[words]))
                    elif _skill_ids(part):
                        sequences.append(_skill_ids(part))
        return sequences or [ids for ids in named.values()]
    sequences = []
    for item in _LI.findall(region):
        ids = _skill_ids(item)
        if len(ids) >= 2 and _ARROW in item:
            sequences.append(ids)
    return sequences


# ---------------------------------------------------------------- the log --

def log(data: Any) -> dict[str, Any]:
    """Elite Insights' JSON of a benchmark log: every cast of the first player in time order, its DPS, the
    game build it was played on, the food and utility as buff numbers, and the weapon sets."""
    if not isinstance(data, Mapping):
        raise ShapeChanged("the log is not a JSON object")
    players = data.get("players")
    if not isinstance(players, list) or not players or not isinstance(players[0], Mapping):
        raise ShapeChanged("the log has no players")
    player = players[0]
    rotation = player.get("rotation")
    skill_map = data.get("skillMap")
    if not isinstance(rotation, list) or not rotation or not isinstance(skill_map, Mapping):
        raise ShapeChanged("the log's first player has no rotation, or the log has no skill map")
    build = data.get("gW2Build")
    if not isinstance(build, int):
        raise ShapeChanged("the log names no game build (gW2Build)")
    def number(key: str) -> int | None:
        text = key[1:]
        return int(text) if text.lstrip("-").isdigit() else None

    casts: list[dict[str, Any]] = []
    for entry in rotation:
        if not isinstance(entry, Mapping) or not isinstance(entry.get("id"), int):
            raise ShapeChanged("a rotation entry of the log has no skill id")
        for one in entry.get("skills") or ():
            if not isinstance(one, Mapping) or not isinstance(one.get("castTime"), (int, float)) \
                    or not isinstance(one.get("duration"), (int, float)):
                raise ShapeChanged("a cast of the log has no castTime or duration in ms")
            casts.append({"id": int(entry["id"]), "ms": int(one["castTime"]), "duration": int(one["duration"]),
                          "quickness": one.get("quickness")})
    casts.sort(key=lambda c: (c["ms"], c["id"]))
    dps_all = player.get("dpsAll") or [{}]
    swaps = sorted(n for key, value in skill_map.items()
                   if isinstance(value, Mapping) and value.get("isSwap") and (n := number(key)) is not None)
    buffs = data.get("buffMap") or {}
    consumables = [{"buff_id": int(c["id"]), "name": str((buffs.get(f"b{c['id']}") or {}).get("name") or ""),
                    "ms": c.get("time")} for c in player.get("consumables") or () if isinstance(c, Mapping) and "id" in c]
    return {"game_build": int(build), "elite_insights": data.get("eliteInsightsVersion"),
            "fight": data.get("fightName"), "started": data.get("timeStartStd"),
            "duration_ms": data.get("durationMS"), "log_start_offset_ms": data.get("logStartOffset"),
            "profession": player.get("profession"), "dps": (dps_all[0] or {}).get("dps"), "casts": casts,
            "names": {n: str(v.get("name") or "") for k, v in skill_map.items()
                      if isinstance(v, Mapping) and (n := number(k)) is not None},
            "auto_attacks": sorted(int(k[1:]) for k, v in skill_map.items()
                                   if isinstance(v, Mapping) and v.get("autoAttack") and k[1:].isdigit()),
            "swaps": swaps, "consumables": consumables, "weapon_sets": player.get("weaponSets") or []}


# ---------------------------------------------------------------- the simulator's presets --

def preset_manifest(data: Any) -> list[dict[str, Any]]:
    """The manifest of a profession: every preset with its section (the specialisation), its label, its two
    files, the Snow Crows page it is tied to, its benchmark number and its up-to-date flag."""
    if not isinstance(data, list) or not data:
        raise ShapeChanged("the simulator's manifest is not a list of sections")
    presets: list[dict[str, Any]] = []
    for section in data:
        if not isinstance(section, Mapping) or not isinstance(section.get("presets"), list):
            raise ShapeChanged("a section of the simulator's manifest has no presets")
        for one in section["presets"]:
            if not isinstance(one, Mapping) or not one.get("build") or not one.get("rotation"):
                raise ShapeChanged("a preset of the simulator's manifest names no build or rotation file")
            presets.append({"section": section.get("section"), "label": one.get("label"),
                            "build": str(one["build"]), "rotation": str(one["rotation"]),
                            "snowcrows_url": str(one.get("snowCrowsUrl") or ""),
                            "benchmark_dps": one.get("benchmarkDps"), "up_to_date": one.get("upToDate")})
    return presets


def preset_build(data: Any) -> dict[str, Any]:
    if not isinstance(data, Mapping) or not data.get("profession") or not isinstance(data.get("selectedSkills"), Mapping):
        raise ShapeChanged("the simulator's build file has no profession or no chosen skills")
    return dict(data)


def preset_rotation(data: Any) -> list[Any]:
    if not isinstance(data, Mapping) or not isinstance(data.get("rotation"), list) or not data["rotation"]:
        raise ShapeChanged("the simulator's rotation file has no ordered list")
    return list(data["rotation"])


__all__ = ["ShapeChanged", "loop_of", "SWAP", "benchmarks", "full_name", "weapon_sets", "build_page", "log", "preset_manifest",
           "preset_build", "preset_rotation", "LIST_FLOOR", "SITE_WEAPON"]
