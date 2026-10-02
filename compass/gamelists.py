"""The names the game uses for the lists the API ticks.

The API answers in ids - ``bastion_of_the_penitent``, ``hodgins``,
``voice_in_the_void`` - and an id run through title case is not a name: it gives
"Bastion Of The Penitent", and for two of them it gives the wrong word
altogether.  ``rasalov`` is ArenaNet's own misspelling of Rasolov, and
``bandit_trio`` is not what the encounter is called in the game at all.

So the names are written down here, every one of them read off the wiki on
2026-09-13: the eight wings and their thirty encounters from each wing's own
page, the eight dungeons and their thirty-three paths from each dungeon's.  The
structure still comes from the API - which encounters a wing has, which paths a
dungeon has - and only the words come from here.  An id nobody has written down
falls back to its own id rather than to a guess, so a new wing shows up as
itself and says plainly that its name is not in yet.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

# --------------------------------------------------------------- the names --

#: The raid, which is the thing a wing belongs to.  Only Forsaken Thicket holds
#: more than one wing; the rest share their wing's name.
RAIDS: dict[str, str] = {
    "forsaken_thicket": "Forsaken Thicket",
    "bastion_of_the_penitent": "Bastion of the Penitent",
    "hall_of_chains": "Hall of Chains",
    "mythwright_gambit": "Mythwright Gambit",
    "the_key_of_ahdashim": "The Key of Ahdashim",
    "mount_balrior": "Mount Balrior",
}

WINGS: dict[str, str] = {
    "spirit_vale": "Spirit Vale",
    "salvation_pass": "Salvation Pass",
    "stronghold_of_the_faithful": "Stronghold of the Faithful",
    "bastion_of_the_penitent": "Bastion of the Penitent",
    "hall_of_chains": "Hall of Chains",
    "mythwright_gambit": "Mythwright Gambit",
    "the_key_of_ahdashim": "The Key of Ahdashim",
    "mount_balrior": "Mount Balrior",
}

#: Every encounter the account endpoint can tick, named as the game names it.
#: Four of the thirty are checkpoints rather than bosses, and the game writes
#: those as the events they are: "Siege the Stronghold", "Cleanse the camp".
ENCOUNTERS: dict[str, str] = {
    # Spirit Vale
    "vale_guardian": "Vale Guardian",
    "spirit_woods": "Spirit Woods",
    "gorseval": "Gorseval the Multifarious",
    "sabetha": "Sabetha the Saboteur",
    # Salvation Pass
    "slothasor": "Slothasor",
    "bandit_trio": "Protect the caged prisoners",
    "matthias": "Matthias Gabrel",
    # Stronghold of the Faithful
    "escort": "Siege the Stronghold",
    "keep_construct": "Keep Construct",
    "twisted_castle": "Twisted Castle",
    "xera": "Xera",
    # Bastion of the Penitent
    "cairn": "Cairn the Indomitable",
    "mursaat_overseer": "Mursaat Overseer",
    "samarog": "Samarog",
    "deimos": "Deimos",
    # Hall of Chains
    "soulless_horror": "Soulless Horror",
    "river_of_souls": "River of Souls",
    "statues_of_grenth": "Statues of Grenth",
    "voice_in_the_void": "The Voice in the Void",
    # Mythwright Gambit
    "conjured_amalgamate": "Conjured Amalgamate",
    "twin_largos": "Twin Largos",
    "qadim": "Qadim",
    # The Key of Ahdashim
    "gate": "Gates of Ahdashim",
    "adina": "Cardinal Adina",
    "sabir": "Cardinal Sabir",
    "qadim_the_peerless": "Qadim the Peerless",
    # Mount Balrior
    "camp": "Cleanse the camp",
    "greer": "Greer, the Blightbringer",
    "decima": "Decima, the Stormsinger",
    "ura": "Ura, the Steamshrieker",
}

DUNGEONS: dict[str, str] = {
    "ascalonian_catacombs": "Ascalonian Catacombs",
    "caudecus_manor": "Caudecus's Manor",
    "twilight_arbor": "Twilight Arbor",
    "sorrows_embrace": "Sorrow's Embrace",
    "citadel_of_flame": "Citadel of Flame",
    "honor_of_the_waves": "Honor of the Waves",
    "crucible_of_eternity": "Crucible of Eternity",
    "ruined_city_of_arah": "The Ruined City of Arah",
}

#: Each dungeon's story mode and its explorable paths, by the name of the person
#: whose path it is - which is how everybody asks for them.  ``rasalov`` keeps
#: ArenaNet's spelling as its id and the game's spelling as its name.
PATHS: dict[str, str] = {
    "ac_story": "Story mode", "hodgins": "Hodgins", "detha": "Detha", "tzark": "Tzark",
    "cm_story": "Story mode", "asura": "Asura", "seraph": "Seraph", "butler": "Butler",
    "ta_story": "Story mode", "leurent": "Leurent (Up)", "vevina": "Vevina (Forward)",
    "aetherpath": "Aetherpath",
    "se_story": "Story mode", "fergg": "Fergg", "rasalov": "Rasolov", "koptev": "Koptev",
    "cof_story": "Story mode", "ferrah": "Ferrah", "magg": "Magg", "rhiannon": "Rhiannon",
    "hotw_story": "Story mode", "butcher": "Butcher", "plunderer": "Plunderer",
    "zealot": "Zealot",
    "coe_story": "Story mode", "submarine": "Submarine", "teleporter": "Teleporter",
    "front_door": "Front door",
    "arah_story": "Story mode", "jotun": "Jotun", "mursaat": "Mursaat",
    "forgotten": "Forgotten", "seer": "Seer",
}

#: The daily chest of each map, named as the game names it.  Every one is
#: "<map>: Hero's Choice Chest" with a colon the ids do not carry, and one of
#: them is not the map it says: ArenaNet's id for Janthir Syntri's chest is
#: wild_island_heros_choice_chest, and no map has been called Wild Island since
#: the September 2024 update renamed it.  Read off the wiki 2026-09-13.
MAP_CHESTS: dict[str, str] = {
    "amnytas_heros_choice_chest": "Amnytas: Hero's Choice Chest",
    "auric_basin_heros_choice_chest": "Auric Basin: Hero's Choice Chest",
    "citadel_of_zakiros_heros_choice_chest": "Citadel of Zakiros: Hero's Choice Chest",
    "convergence_heros_choice_chest": "Convergence: Hero's Choice Chest",
    "crystal_oasis_heros_choice_chest": "Crystal Oasis: Hero's Choice Chest",
    "domain_of_vabbi_heros_choice_chest": "Domain of Vabbi: Hero's Choice Chest",
    "dragons_end_heros_choice_chest": "Dragon's End: Hero's Choice Chest",
    "dragons_stand_heros_choice_chest": "Dragon's Stand: Hero's Choice Chest",
    "echovald_wilds_heros_choice_chest": "Echovald Wilds: Hero's Choice Chest",
    "elon_riverlands_heros_choice_chest": "Elon Riverlands: Hero's Choice Chest",
    "gyala_delve_heros_choice_chest": "Gyala Delve: Hero's Choice Chest",
    "inner_nayos_heros_choice_chest": "Inner Nayos: Hero's Choice Chest",
    "new_kaineng_city_heros_choice_chest": "New Kaineng City: Hero's Choice Chest",
    "seitung_province_heros_choice_chest": "Seitung Province: Hero's Choice Chest",
    "skywatch_archipelago_heros_choice_chest": "Skywatch Archipelago: Hero's Choice Chest",
    "tangled_depths_heros_choice_chest": "Tangled Depths: Hero's Choice Chest",
    "the_desolation_heros_choice_chest": "The Desolation: Hero's Choice Chest",
    "verdant_brink_heros_choice_chest": "Verdant Brink: Hero's Choice Chest",
    "wild_island_heros_choice_chest": "Janthir Syntri: Hero's Choice Chest",
}

#: The world bosses.  Title case gets "Tequatl The Sunless" and "Claw Of Jormag"
#: wrong, and two of the ids are not names at all: mists_and_monsters_titans is
#: the meta "Of Mists and Monsters", and triple_trouble_wurm is "Triple Trouble".
WORLD_BOSSES: dict[str, str] = {
    "admiral_taidha_covington": "Admiral Taidha Covington",
    "claw_of_jormag": "Claw of Jormag",
    "drakkar": "Drakkar",
    "fire_elemental": "Fire Elemental",
    "great_jungle_wurm": "Great Jungle Wurm",
    "inquest_golem_mark_ii": "Inquest Golem Mark II",
    "karka_queen": "Karka Queen",
    "megadestroyer": "Megadestroyer",
    "mists_and_monsters_titans": "Of Mists and Monsters",
    "modniir_ulgoth": "Modniir Ulgoth",
    "shadow_behemoth": "Shadow Behemoth",
    "svanir_shaman_chief": "Svanir Shaman Chief",
    "tequatl_the_sunless": "Tequatl the Sunless",
    "the_shatterer": "The Shatterer",
    "triple_trouble_wurm": "Triple Trouble",
}


def named(table: dict[str, str], key: str) -> str:
    """The game's name for an id, or the id itself when nobody has written it
    down - never an id dressed up as a name."""
    return table.get(key, key)


#: What a wing's parts are called when they are all bosses, and when they are
#: not: four of the thirty encounters are checkpoints, and calling those bosses
#: would be the screen saying something that is not so.
BOSSES, ENCOUNTER_WORD = "bosses", "encounters"
PATH_WORD = "paths"

#: The two words a rift map answers to besides its own name.
RIFT_WORDS = ("rift", "incursion")


def _named(table: dict[str, str], key: str) -> str:
    """The game's name for an id, or the id itself when nobody has written it
    down - never an id dressed up as a name."""
    return table.get(key, key)


# ------------------------------------------------------- reading the lists --

def _rows(path: Path) -> Iterator[dict[str, Any]]:
    if not path.exists():
        return
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict) and row.get("id") is not None:
                yield row


@dataclass(frozen=True)
class Encounter:
    id: str
    name: str
    boss: bool


@dataclass(frozen=True)
class Wing:
    id: str
    name: str
    raid: str
    encounters: tuple[Encounter, ...] = ()

    @property
    def word(self) -> str:
        """"bosses" when every part of this wing is one, "encounters" when not."""
        return BOSSES if all(e.boss for e in self.encounters) else ENCOUNTER_WORD


@dataclass(frozen=True)
class Path_:
    id: str
    name: str
    story: bool


@dataclass(frozen=True)
class Dungeon:
    id: str
    name: str
    paths: tuple[Path_, ...] = ()


@dataclass
class Rift:
    achievement_id: int
    name: str
    map: str = ""
    waypoint: str = ""
    waypoint_name: str = ""
    tiers: int = 5


def wings(reference_dir: str | Path) -> list[Wing]:
    """Every raid wing and its encounters, the structure from the API and the
    words from the table above."""
    found: list[Wing] = []
    for raid in _rows(Path(reference_dir) / "api-raids" / "raids.jsonl"):
        for wing in raid.get("wings") or ():
            if not isinstance(wing, dict) or wing.get("id") is None:
                continue
            parts = tuple(Encounter(id=str(e["id"]), name=_named(ENCOUNTERS, str(e["id"])),
                                    boss=str(e.get("type") or "") == "Boss")
                          for e in wing.get("events") or ()
                          if isinstance(e, dict) and e.get("id") is not None)
            found.append(Wing(id=str(wing["id"]), name=_named(WINGS, str(wing["id"])),
                              raid=_named(RAIDS, str(raid["id"])), encounters=parts))
    return found


def dungeons(reference_dir: str | Path) -> list[Dungeon]:
    """Every dungeon and its paths."""
    found: list[Dungeon] = []
    for row in _rows(Path(reference_dir) / "api-dungeons" / "dungeons.jsonl"):
        parts = tuple(Path_(id=str(p["id"]), name=_named(PATHS, str(p["id"])),
                            story=str(p.get("type") or "") == "Story")
                      for p in row.get("paths") or ()
                      if isinstance(p, dict) and p.get("id") is not None)
        found.append(Dungeon(id=str(row["id"]), name=_named(DUNGEONS, str(row["id"])), paths=parts))
    return found


#: The game's own lists of the rift-hunting maps (the achievement categories): 365 Weekly Rift Hunting, whose list
#: moves; 423 and 464, the same four maps each day (block 40, section 5).
RIFT_CATEGORIES: tuple[int, ...] = (365, 423, 464)
#: The waypoint each rift map's hunt starts from, kept once with each code checked against the game's map data; a map
#: the table lacks starts from the map's first waypoint in the game's own map data (block 43, section 1(b)).
RIFT_WAYPOINTS = Path(__file__).resolve().parent / "curated" / "rift-waypoints.json"
_INCURSIONS = " Incursions"


def _kept_waypoints() -> dict[int, tuple[str, str, str]]:
    try:
        data = json.loads(RIFT_WAYPOINTS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {int(r["achievement"]): (str(r.get("map") or ""), str(r.get("code") or ""), str(r.get("waypoint") or ""))
            for r in data.get("rifts") or () if isinstance(r, dict) and r.get("achievement") is not None}


def rifts(reference_dir: str | Path) -> list[Rift]:
    """The rift-hunting maps, from the game's own lists on disk (block 40, section 5): every map the achievement
    categories name (365, 423, 464 - today's list and tomorrow's), each one a weekly achievement of its tiers, named
    by the achievement ("Mount Maelstrom Incursions" is on Mount Maelstrom), with the waypoint its hunt starts from:
    the kept table's where it has one, else the map's first waypoint in the game's own map data (block 43, section
    1(b); his 206: "those maps have waypoints") - so no rift map the game names is ever without one.  gw2.app's weekly
    feed named this week's three moving maps itself; the game's category 365 names others, and changes from one day to
    the next, so which three move this week is not proven either way (the facts' Finding 6): every map the game's
    lists name is offered, and none is said to be this week's."""
    from .maps.places import first_waypoint
    from .tasks import achievements, categories

    lists = categories(reference_dir)
    named = achievements(reference_dir)
    kept = _kept_waypoints()
    ids: list[int] = []
    for category in RIFT_CATEGORIES:
        row = lists.get(category) or {}
        for field in ("achievements", "tomorrow"):
            ids += [int(a["id"]) for a in row.get(field) or () if isinstance(a, dict) and a.get("id") is not None]
    out: list[Rift] = []
    for found in dict.fromkeys(ids):
        record = named.get(found)
        if record is None:
            continue
        name = record[0]
        if found in kept:
            chart, chat, spot = kept[found]
        else:
            chart = name[:-len(_INCURSIONS)] if name.endswith(_INCURSIONS) else ""
            first = first_waypoint(reference_dir, chart) if chart else None
            chat, spot = (first.chat_link, first.name) if first is not None else ("", "")
        out.append(Rift(achievement_id=found, name=name, map=chart, waypoint=chat, waypoint_name=spot,
                        tiers=(record[2] if len(record) > 2 else 0) or 5))
    out.sort(key=lambda r: r.name)
    return out


__all__ = ["RAIDS", "WINGS", "ENCOUNTERS", "DUNGEONS", "PATHS", "RIFT_WORDS",
           "MAP_CHESTS", "WORLD_BOSSES", "named",
           "BOSSES", "ENCOUNTER_WORD", "PATH_WORD",
           "Encounter", "Wing", "Path_", "Dungeon", "Rift", "wings", "dungeons", "rifts"]
