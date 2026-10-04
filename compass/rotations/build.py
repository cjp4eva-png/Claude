"""One pulled build, made from what the three sources said (rotation 1, section 1).

WHICH SOURCE WINS, AND WHY (the survey of 29 Sep, its section 3.4 and Finding 7):

* THE GEAR, THE FOOD AND THE UTILITY from Snow Crows' page - by item number; the simulator names
  them, and on the survey's thief build it named a different utility (Tuning Icicle where the page
  and the log say Master Tuning Crystal);
* THE TIMES from the benchmark log - every cast's own ms and animation length; the simulator's file
  carries no times (its program works them out);
* THE ORDER from the simulator's preset - the whole fight written out with its precast, its wait and
  its combat start, each name matched to a skill of Compass's own list, a name that fits two skills
  settled by the log's own order.  It is kept with the sources on this PC (``order.json``), never in
  the file a viewer reads: the strip draws the page's precast and loop, timed by the log;
* THE LOOP as the page writes it - its rotation's skill sequences, in the page's order, one after the
  other; timed by the FIRST FULL REPETITION of that loop among the log's casts;
* THE NUMBER the log's own (40,694 on the survey's build, where Snow Crows shows 45,559 beside it).

Pure: the parsed sources and Compass's reference in, two documents out.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

from ..everywhere import BEFORE_THE_LOG, NO_CAST_IN_THE_LOG
from .shapes import SWAP, full_name, weapon_sets
from .sites import PRIORITY, RAID, SNOW_CROWS, make_file, step as site_step
from .skills import Reference

#: Raise by one whenever how a build file is made changes: every file made by older code is made again from
#: the sources kept on this PC at the next pass - no request.  4 (block 43, section 3): the loop's kind ("loop" or
#: "priority"), a revenant's two legends on its bar, the page layouts rotation 1 refused - and every page refused
#: by older code read again from the page kept here.  5 (block 48, (d); list item 195): a step tied to the page's
#: bar by the skill's name when its number and the flip miss (Sword of Justice 55027 -> the bar's 9168, utility2).
#: 6 (block 49; list items 197 and 198): the page's own words ("Updated <date>", "<section> - <month year> Balance"),
#: the site, the mode, the low intensity mark and the strip's kind on every file - and Snow Crows' AccessiBuilds.
MADE_BY = 6
#: The longest the first repetition of the loop may stretch over the log, in ms: past it, a "match" is chance.
LOOP_SPAN_MS = 120_000
#: A weapon swap's name on a step (the game's own control is "Swap Weapons"; the pages write "Weapon Swap").
WEAPON_SWAP = "Weapon Swap"


def _step(ref: Reference, skill_id: int, *, profession: str, bar: Mapping[str, Any],
          sets: Mapping[str, tuple[str, ...]], swaps: Iterable[int], log_names: Mapping[int, str]) -> dict[str, Any]:
    if skill_id == SWAP or skill_id in set(swaps):
        return {"skill_id": int(skill_id), "name": WEAPON_SWAP, "icon": "", "slot": "swap", "set": ""}
    row = ref.skill(skill_id) or {}
    slot, weapon_set = ref.slot_of(skill_id, profession=profession, bar=bar, sets=sets, swaps=swaps)
    return {"skill_id": int(skill_id), "name": str(row.get("name") or log_names.get(int(skill_id)) or ""),
            "icon": str(row.get("icon") or ""), "slot": slot, "set": weapon_set}


def first_repetition(loop: Sequence[int], casts: Sequence[Mapping[str, Any]],
                     names: Mapping[int, str] | None = None) -> tuple[list[int | None], int]:
    """Where each step of the loop falls among the log's casts (time order) in the loop's first full
    repetition: from a cast of the loop's first skill, each later step is the next cast of that skill (other
    casts in between are passed over), within ``LOOP_SPAN_MS`` of the start; a step the log never casts there
    is passed over too (it says "no cast in the log") and the steps after it are still looked for.  A cast is
    the step's skill by its number or by its name in the log (a page may write a skill under one number and the
    log cast it under another: Well of Darkness).  The start whose repetition finds every step, else the one that
    finds the most.  Returns (each step's cast index or None, the steps found)."""
    names = dict(names or {})
    by_name: dict[str, set[int]] = {}
    for skill_id, name in names.items():
        by_name.setdefault(name.casefold(), set()).add(int(skill_id))

    def same(wanted: int) -> set[int]:
        found = {int(wanted)}
        name = names.get(int(wanted))
        if name:
            found |= by_name.get(name.casefold(), set())
        return found

    wanted_ids = [same(w) for w in loop]
    best: tuple[list[int | None], int] = ([None] * len(loop), 0)
    if not loop:
        return best
    for start, cast in enumerate(casts):
        if cast["id"] not in wanted_ids[0]:
            continue
        found: list[int | None] = [start]
        at = start + 1
        for ids in wanted_ids[1:]:
            hit = None
            look = at
            while look < len(casts) and casts[look]["ms"] - cast["ms"] <= LOOP_SPAN_MS:
                if casts[look]["id"] in ids:
                    hit = look
                    break
                look += 1
            found.append(hit)
            if hit is not None:
                at = hit + 1
        matched = sum(1 for f in found if f is not None)
        if matched == len(loop):
            return found, matched
        if matched > best[1]:
            best = (found, matched)
    return best


def order_from_the_preset(rotation: Sequence[Any], casts: Sequence[Mapping[str, Any]], ref: Reference,
                          profession: str, log_names: Mapping[int, str]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """The simulator's ordered list matched to the log: each name to a skill id (Compass's skills of the
    profession by that name, and the log's own names), a name that fits two skills settled by which of them
    the log casts next; each matched cast's ms and animation length.  Returns the rows and the counts."""
    by_name: dict[str, set[int]] = {}
    for skill_id, name in log_names.items():
        by_name.setdefault(name.strip().casefold(), set()).add(int(skill_id))
    used = [False] * len(casts)
    cursor = 0
    rows: list[dict[str, Any]] = []
    counts = {"names": 0, "matched": 0, "two_skills": 0, "not_in_the_log": 0}

    def next_cast(ids: set[int]) -> int | None:
        for index in range(cursor, len(casts)):
            if not used[index] and casts[index]["id"] in ids:
                return index
        for index in range(0, cursor):
            if not used[index] and casts[index]["id"] in ids:
                return index
        return None

    # What the preset lists before its combat-start marker is its precast: cast before the log began, so it takes
    # none of the log's casts.
    before = "__combat_start" in rotation
    for entry in rotation:
        if isinstance(entry, str):
            if entry == "__combat_start":
                rows.append({"combat_start": True})
                before = False
                continue
            counts["names"] += 1
            ids = set(ref.skill_ids_named(entry, profession)) | by_name.get(entry.strip().casefold(), set())
            if len(ids) > 1:
                counts["two_skills"] += 1
            if before:
                counts["precast"] = counts.get("precast", 0) + 1
                rows.append({"name": entry, "skill_id": min(ids) if len(ids) == 1 else None,
                             "skills_by_that_name": sorted(ids), "ms": None, "duration": None,
                             "note": BEFORE_THE_LOG})
                continue
            index = next_cast(ids) if ids else None
            if index is None:
                counts["not_in_the_log"] += 1
                rows.append({"name": entry, "skill_id": min(ids) if len(ids) == 1 else None,
                             "skills_by_that_name": sorted(ids), "ms": None, "duration": None})
                continue
            used[index] = True
            cursor = index + 1
            counts["matched"] += 1
            rows.append({"name": entry, "skill_id": casts[index]["id"], "ms": casts[index]["ms"],
                         "duration": casts[index]["duration"], "skills_by_that_name": sorted(ids)})
        elif isinstance(entry, Mapping) and entry.get("type") == "wait":
            rows.append({"wait_ms": entry.get("durationMs")})
        elif isinstance(entry, Mapping) and entry.get("type") == "cast" and entry.get("skillId"):
            skill_id = int(entry["skillId"])
            counts["names"] += 1
            index = next_cast({skill_id})
            if index is not None:
                used[index] = True
                counts["matched"] += 1
            rows.append({"name": ref.skill_name(skill_id, log_names.get(skill_id, "")), "skill_id": skill_id,
                         "offset_ms": entry.get("concurrentOffsetMs"),
                         "ms": casts[index]["ms"] if index is not None else None,
                         "duration": casts[index]["duration"] if index is not None else None})
            if index is None:
                counts["not_in_the_log"] += 1
    return rows, counts


def sets_of_the_gear(gear: Sequence[Mapping[str, Any]], items: Mapping[int, Mapping[str, Any]], ref: Reference,
                     row: Mapping[str, Any]) -> tuple[dict[str, tuple[str, ...]], list[dict[str, Any]]]:
    """The page's weapon sets ("A", "B") from its gear, and each weapon with its sigils."""
    sets: dict[str, tuple[str, ...]] = {}
    weapons: list[dict[str, Any]] = []
    for g in gear:
        if "Weapon Set" not in g["section"]:
            continue
        name = "A" if g["section"].startswith("Primary") else "B"
        kind = ref.weapon_type(items.get(g["item_id"]))
        sets[name] = sets.get(name, ()) + ((kind,) if kind else ())
        weapons.append({"set": name, "item_id": g["item_id"], "name": _name_of(items, g["item_id"]), "type": kind,
                        "hand": g["label"].split(kind)[-1].strip() if kind and kind in g["label"] else "",
                        "sigils": [{"item_id": u, "name": _name_of(items, u)} for u in g.get("upgrades") or ()]})
    if not sets:
        # The page's own words when the item list cannot say the weapon's type (the list's name of the build).
        for index, hands in enumerate(weapon_sets(str(row.get("weapons") or ""))):
            sets["AB"[index] if index < 2 else "B"] = hands
    return sets, weapons


def _name_of(items: Mapping[int, Mapping[str, Any]], item_id: int | None) -> str:
    return str((items.get(int(item_id)) or {}).get("name") or "") if item_id else ""


def _agrees(preset_name: str, page_name: str) -> bool:
    a, b = preset_name.strip().casefold(), page_name.strip().casefold()
    return bool(a) and bool(b) and (a in b or b in a)


def make(row: Mapping[str, Any], page: Mapping[str, Any], log: Mapping[str, Any], ref: Reference, *,
         read_at: str, game_build: int | None, preset: Mapping[str, Any] | None = None,
         sources: Mapping[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """(the build's file, the order kept on this PC).  ``row`` is the benchmarks list's row of the build;
    ``preset`` the simulator's manifest entry with its "build" and "rotation" files, or None."""
    profession = str(row["profession"])
    bar = page["bar"]
    gear = list(page.get("gear") or ())
    ids = {g["item_id"] for g in gear} | {u for g in gear for u in g.get("upgrades") or ()}
    items = ref.items(ids)
    sets, weapons = sets_of_the_gear(gear, items, ref, row)
    armour = [g for g in gear if g["section"] == "Armour and trinkets" and g.get("stat_id")]
    rune = next((u for g in armour for u in g.get("upgrades") or ()), None)
    relic = next((g for g in gear if g["label"].endswith("Relic")), None)
    infusion = next((g for g in gear if g["label"].startswith("Infusion")), None)
    stats = sorted({ref.stat_name(g.get("stat_id")) for g in gear if g.get("stat_id")} - {""})
    log_names = dict(log.get("names") or {})
    swaps = list(log.get("swaps") or ())

    def step(skill_id: int) -> dict[str, Any]:
        return _step(ref, skill_id, profession=profession, bar=bar, sets=sets, swaps=swaps, log_names=log_names)

    casts = list(log.get("casts") or ())
    # A weapon swap the page writes as a step is the log's own swap (Elite Insights' id for it).
    swap_id = swaps[0] if swaps else SWAP
    loop_ids = [swap_id if skill == SWAP else skill for sequence in page["sequences"] for skill in sequence]
    # Names to match a step to the log's cast of the same skill: the reference's for the page's numbers, the log's own.
    match_names = {**{sid: ref.skill_name(sid) for sid in loop_ids if sid > 0}, **log_names}
    found, matched = first_repetition(loop_ids, casts, match_names)
    start_ms = casts[found[0]]["ms"] if found and found[0] is not None else None
    loop: list[dict[str, Any]] = []
    for index, skill_id in enumerate(loop_ids):
        one = step(skill_id)
        hit = found[index] if index < len(found) else None
        if hit is None or start_ms is None:
            one.update({"ms": None, "duration": None, "cast_ms": None, "note": NO_CAST_IN_THE_LOG})
        else:
            one.update({"ms": casts[hit]["ms"] - start_ms, "duration": casts[hit]["duration"],
                        "cast_ms": casts[hit]["ms"], "note": ""})
        loop.append(one)
    first_cast = {}
    for cast in casts:
        first_cast.setdefault(cast["id"], cast)
    precast: list[dict[str, Any]] = []
    for kind, ids_ in (("precast", list(page.get("precast") or ())),
                       ("opener", [s for group in page.get("opener") or () for s in group])):
        for skill_id in ids_:
            one = step(skill_id)
            cast = first_cast.get(skill_id)
            one.update({"part": kind, "cast_ms": cast["ms"] if cast else None,
                        "duration": cast["duration"] if cast else None,
                        "note": "" if cast else (BEFORE_THE_LOG if kind == "precast" else NO_CAST_IN_THE_LOG)})
            precast.append(one)

    by_buff = {str(c.get("name") or "").casefold(): c for c in log.get("consumables") or ()}

    def consumable(item_id: int | None) -> dict[str, Any] | None:
        if not item_id:
            return None
        name = _name_of(items, item_id)
        buff = by_buff.get(name.casefold())
        return {"item_id": int(item_id), "name": name, "log_buff_id": buff["buff_id"] if buff else None,
                "log_buff_name": buff["name"] if buff else None}

    names = {s["id"]: ref.specializations.get(s["id"], {}).get("name") for s in page["specializations"]}
    document: dict[str, Any] = {
        "what": ("One Snow Crows benchmark build, read once per game build: the gear, the food and the utility "
                 "from its page by item number, its precast and its loop as the page writes them, each step timed "
                 "from the benchmark log's own casts. Compass's own reference names every skill by its number."),
        "made_by": MADE_BY, "slug": row["slug"], "name": full_name(row), "profession": profession,
        "specialisation": row.get("specialisation"), "rank": row.get("rank"),
        # The build's place among the four sites' (block 49): Snow Crows' benchmark builds are raid builds, the strip
        # walks their loop ("kind" "loop" whatever the page's loop_kind - as rotation 1 drew it), and the page's own
        # words say when it was updated and for which balance (his 336).
        "site": SNOW_CROWS, "mode": RAID, "low_intensity": False, "kind": "loop", "apm": None,
        "updated": str((page.get("words") or {}).get("words") or ""),
        "read_at": read_at, "game_build": game_build, "log_game_build": log.get("game_build"),
        "sources": dict(sources or {}),
        "log": {"permalink": page["log"], "dps": log.get("dps"), "elite_insights": log.get("elite_insights"),
                "fight": log.get("fight"), "started": log.get("started"), "duration_ms": log.get("duration_ms"),
                "casts": len(casts)},
        "snowcrows_shows": {"best": row.get("best"), "average": row.get("average")},
        "gear": {"stats": stats, "weapons": weapons,
                 "rune": {"item_id": rune, "name": _name_of(items, rune)} if rune else None,
                 "relic": {"item_id": relic["item_id"], "name": _name_of(items, relic["item_id"])} if relic else None,
                 "infusions": ({"item_id": infusion["item_id"], "name": _name_of(items, infusion["item_id"]),
                                "count": int(infusion["label"].split("x")[-1]) if "x" in infusion["label"]
                                and infusion["label"].split("x")[-1].isdigit() else None} if infusion else None),
                 "traits": [{"specialization": s["id"], "name": names.get(s["id"]), "traits": s["traits"]}
                            for s in page["specializations"]],
                 "bar": {"heal": bar["heal"], "utilities": list(bar["utilities"]), "elite": bar["elite"],
                         # A revenant's two legends, each with its own skills (block 43, section 3).
                         **({"legends": [dict(one) for one in bar["legends"]]} if bar.get("legends") else {})}},
        "sets": {k: list(v) for k, v in sets.items()},
        "food": consumable(page.get("food")), "utility": consumable(page.get("utility")),
        "precast": precast, "loop": loop,
        # "loop": a loop the page writes in order; "priority": the order the page says to press its skills in when
        # they are ready (a priority table or list - block 43, section 3), which the strip draws as its loop.
        "loop_kind": str(page.get("loop_kind") or "loop"),
        "loop_in_the_log": {"steps": len(loop_ids), "matched": matched, "from_ms": start_ms,
                            "sequences": [list(s) for s in page["sequences"]]},
        "simulator": None, "disagreements": [],
    }
    order: dict[str, Any] = {"what": ("The Combat Simulator's preset for this build, its ordered list matched to the "
                                      "benchmark log's casts - read for him alone, kept on this PC, never published."),
                             "slug": row["slug"], "read_at": read_at, "order": [], "counts": {}}
    if preset is not None:
        rows, counts = order_from_the_preset(preset.get("rotation_list") or (), casts, ref, profession, log_names)
        order.update({"label": preset.get("label"), "up_to_date": preset.get("up_to_date"),
                      "benchmark_dps": preset.get("benchmark_dps"), "order": rows, "counts": counts})
        document["simulator"] = {"read": True, "label": preset.get("label"), "up_to_date": preset.get("up_to_date"),
                                 "benchmark_dps": preset.get("benchmark_dps"), "matched_to_the_log": counts,
                                 "kept": "on this PC only (rotation-sources), never published"}
        chosen = preset.get("build_file") or {}
        for what, said, page_item in (("food", chosen.get("food"), document["food"]),
                                      ("utility", chosen.get("utility"), document["utility"])):
            if said and page_item and not _agrees(str(said), page_item["name"]):
                document["disagreements"].append(
                    f"the simulator's {what} is {said}; the page's {page_item['name']} is used "
                    f"(the gear, the food and the utility come from the page)")
        if chosen.get("rune") and document["gear"]["rune"] and not _agrees(str(chosen["rune"]),
                                                                            document["gear"]["rune"]["name"]):
            document["disagreements"].append(f"the simulator's rune is {chosen['rune']}; the page's "
                                             f"{document['gear']['rune']['name']} is used")
        if chosen.get("relic") and document["gear"]["relic"] and not _agrees(str(chosen["relic"]),
                                                                              document["gear"]["relic"]["name"]):
            document["disagreements"].append(f"the simulator's relic is {chosen['relic']}; the page's "
                                             f"{document['gear']['relic']['name']} is used")
    if row.get("best") and log.get("dps") and int(row["best"]) != int(log["dps"]):
        document["disagreements"].append(f"Snow Crows shows {int(row['best']):,} beside the log; the log's own "
                                         f"{int(log['dps']):,} is shown")
    return document, order


def make_accessibuild(build: Mapping[str, Any], page: Mapping[str, Any], rotation: Mapping[str, Any], ref: Reference, *,
                      read_at: str, game_build: int | None) -> dict[str, Any]:
    """An AccessiBuild's file (block 49, section 2(c)): the four sites' shape (compass.rotations.sites.make_file) -
    kind "priority", its opener and its steps tied to the page's bar - with the page's gear, food and utility as a
    benchmark build's file has them."""
    profession = str(build["profession"])
    gear = list(page.get("gear") or ())
    items = ref.items({g["item_id"] for g in gear} | {u for g in gear for u in g.get("upgrades") or ()})
    sets, weapons = sets_of_the_gear(gear, items, ref, build)
    bar = page["bar"]

    def steps(ids: Sequence[int], part: str = "") -> list[dict[str, Any]]:
        return [site_step(ref, s, profession=profession, bar=bar, sets=sets, part=part) for s in ids]

    def consumable(item_id: int | None) -> dict[str, Any] | None:
        return {"item_id": int(item_id), "name": _name_of(items, item_id),
                "log_buff_id": None, "log_buff_name": None} if item_id else None

    items.update(ref.items({i for i in (page.get("food"), page.get("utility")) if i}))
    names = {s["id"]: ref.specializations.get(s["id"], {}).get("name") for s in page["specializations"]}
    return make_file(build, kind=PRIORITY, opener=steps(rotation.get("opener") or (), "opener"),
                     steps=steps(rotation.get("steps") or ()), read_at=read_at, game_build=game_build, sets=sets,
                     extra={"made_by": MADE_BY, "food": consumable(page.get("food")),
                            "utility": consumable(page.get("utility")),
                            "gear": {"weapons": weapons,
                                     "traits": [{"specialization": s["id"], "name": names.get(s["id"]),
                                                 "traits": s["traits"]} for s in page["specializations"]],
                                     "bar": {"heal": bar.get("heal"), "utilities": list(bar.get("utilities") or ()),
                                             "elite": bar.get("elite")}}})


__all__ = ["make", "make_accessibuild", "sets_of_the_gear", "first_repetition", "order_from_the_preset", "MADE_BY",
           "LOOP_SPAN_MS"]
