"""Parking spots: somewhere a character stands so that tomorrow it can loot.

A spot is a node or a chest that comes back for each character, so a character
left standing beside one is worth a daily click and nothing else.  Which spots
exist is not something any database publishes: the list comes from Fast
Farming's alt parking page, read by hand off the owner's own screenshots and
typed in below, because that page is bot-protected and reading it with a
program is neither polite nor reliable.  Nothing here is scraped and nothing
links to it as data.

**Fast's names are not the wiki's.**  Every name below is mapped to a wiki page
that exists, or left off with the reason it could not be.  What the spot gives,
how often it can be had, and where it is all come off that page and out of the
wiki's own facts.

**The gold beside a spot is Fast's own figure, and it is labelled as his.**  The
owner decided on 2026-09-14 that Compass does not price these: it would be
fifty-three value walks for a fold he opens now and then, and his own reference
figure is the one he already trusts.  So the figure is copied out of his seed
list, shown beside the spot with Fast's name on it, and nothing is computed from
it and no conclusion drawn from it.

**How often is the page's word or nobody's.**  Most of these pages simply do
not say how often their spot comes back.  A spot whose page is silent reads
"how often: not on the page", because inventing "once a day per character" for
fifty spots that never claimed it would be putting our guess in the game's
mouth.
"""

from __future__ import annotations

from ..everywhere import NO_SPOT_PAGE  # the words live in the one lookup (block 14, 4d)

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from gw2api.provenance import new_request_id
from gw2api.settings import Settings

from gw2api.storage import replace_patiently

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows
from .wiki import DEFAULT_WIKI_API
from .wiki_events import MAX_LEAD, flatten

FILENAME = "spots.jsonl"

#: What a spot's page says when it never says how often.  Said out loud rather
#: than filled in with a plausible number.
NOT_ON_THE_PAGE = "how often: not on the page"

#: A node type that spawns all over the world rather than standing in one place.
#: Said rather than left blank, because a blank column is a question.
NO_ONE_PLACE = "wherever one spawns: the page names no single place"

#: Kept for reading an older spot file, where this was what every row said.
ONCE_A_DAY = "once a day per character"

#: A spot whose page nobody has read yet.
NOT_ON_RECORD = NO_SPOT_PAGE     # the words live in the one lookup (block 14, 4d)


#: Fast Farming's own profit figure for every row of his page, in copper,
#: typed in by hand from the owner's seed list on 2026-09-14 - the same way
#: the names were, and out of the same file.  Compass computes nothing from
#: these and draws no conclusion from them: they are his own reference
#: figure, shown beside the spot and labelled as his.
FAST_PROFIT: dict[str, int] = {
    'Magic Mirror': 18880,                                                      # row 1
    'Verdant Brink - Wyvern Matriarch': 17088,                                  # row 2
    'Large Chest of Essence': 16557,                                            # row 3
    'Orichalcum Ore': 15758,                                                    # row 4
    'Greater Arcane Chest': 14860,                                              # row 5
    'New Kaineng City - Old Kaineng Vault': 12973,                              # row 6
    'Mount Maelstrom - Hidden Garden': 10519,                                   # row 7
    'Grand Chest (End of Dragons)': 9752,                                       # row 8
    "Lowland Shore - Queen's Confidence JP": 9206,                              # row 9
    'New Kaineng City - Wind through the Walls': 9170,                          # row 10
    'Hero Point': 8007,                                                         # row 11
    'Bava Nisos - Traversing the Titan JP': 6998,                               # row 12
    'Medium Chest of Essence': 6638,                                            # row 13
    'Small Chest of Essence': 5797,                                             # row 14
    'Crystal Oasis - Sanctum of Nabkha': 5708,                                  # row 15
    'Seitung Province - Seitung Harbor': 5642,                                  # row 16
    'Pile of Flax Seeds': 5165,                                                 # row 17
    'Varietal Cilantro Seed': 5165,                                             # row 18
    'Artichoke': 5160,                                                          # row 19
    'Handful of Red Lentils': 5160,                                             # row 20
    'Head of Cabbage': 5160,                                                    # row 21
    'Iron Ore': 4602,                                                           # row 22
    'Carrot': 4556,                                                             # row 23
    'Head of Lettuce': 4556,                                                    # row 24
    'Potato': 4019,                                                             # row 25
    'Varietal Peppercorn Seed': 4019,                                           # row 26
    'Butternut Squash': 3985,                                                   # row 27
    'Head of Cauliflower': 3985,                                                # row 28
    'Desert Highlands - Tombs of the Primeval Kings': 3940,                     # row 29
    'Clam': 2979,                                                               # row 30
    'Seaweed': 2900,                                                            # row 31
    'Grand Chest': 2886,                                                        # row 32
    'Draconis Mons - Searing Ascent JP': 2851,                                  # row 33
    'Platinum Ore': 2742,                                                       # row 34
    'Strawberry': 2495,                                                         # row 35
    'Sugar Pumpkin': 2495,                                                      # row 36
    'Spinach Leaf': 2482,                                                       # row 37
    'Splendid Chest': 2191,                                                     # row 38
    'Grape': 2182,                                                              # row 39
    "Siren's Landing - Abbadon's Ascent JP": 1907,                              # row 40
    'Starlit Weald - Inquest Hologram JP': 1853,                                # row 41
    'Shipwreck Strand - Orb Cavern JP': 1853,                                   # row 42
    'Grothmar Valley - Gauntlet of the Khan-Ur - 5 Chests': 1785,               # row 43
    'Blackberry': 1734,                                                         # row 44
    'Quartz Crystal': 1599,                                                     # row 45
    'Magnificent Chest': 1404,                                                  # row 46
    'Elder Wood Log': 1298,                                                     # row 47
    'Saffron Thread': 1225,                                                     # row 48
    'Ancient Wood Log': 962,                                                    # row 49
    'Snow Truffle': 962,                                                        # row 50
    'Raspberry': 934,                                                           # row 51
    "Jahai Bluffs - Displaced Vizier's Tower JP": 697,                          # row 52
    'Mithril Ore': 534,                                                         # row 53
    'Copper Ore': 458,                                                          # row 54
    'Silver Ore': 304,                                                          # row 55
    'Grothmar Valley - Gauntlet of the Khan-Ur (Key Instant Buy)': -6813,       # row 56
    'Grothmar Valley - Gauntlet of the Khan-Ur (Key Listing)': -16821,          # row 57
}


#: Where each of his rows sits on his page, which is the order he reads them
#: in.  Carried so the list can be shown in Fast's own order without doing
#: any arithmetic on his gold at all.
FAST_ROW: dict[str, int] = {
    'Magic Mirror': 1,
    'Verdant Brink - Wyvern Matriarch': 2,
    'Large Chest of Essence': 3,
    'Orichalcum Ore': 4,
    'Greater Arcane Chest': 5,
    'New Kaineng City - Old Kaineng Vault': 6,
    'Mount Maelstrom - Hidden Garden': 7,
    'Grand Chest (End of Dragons)': 8,
    "Lowland Shore - Queen's Confidence JP": 9,
    'New Kaineng City - Wind through the Walls': 10,
    'Hero Point': 11,
    'Bava Nisos - Traversing the Titan JP': 12,
    'Medium Chest of Essence': 13,
    'Small Chest of Essence': 14,
    'Crystal Oasis - Sanctum of Nabkha': 15,
    'Seitung Province - Seitung Harbor': 16,
    'Pile of Flax Seeds': 17,
    'Varietal Cilantro Seed': 18,
    'Artichoke': 19,
    'Handful of Red Lentils': 20,
    'Head of Cabbage': 21,
    'Iron Ore': 22,
    'Carrot': 23,
    'Head of Lettuce': 24,
    'Potato': 25,
    'Varietal Peppercorn Seed': 26,
    'Butternut Squash': 27,
    'Head of Cauliflower': 28,
    'Desert Highlands - Tombs of the Primeval Kings': 29,
    'Clam': 30,
    'Seaweed': 31,
    'Grand Chest': 32,
    'Draconis Mons - Searing Ascent JP': 33,
    'Platinum Ore': 34,
    'Strawberry': 35,
    'Sugar Pumpkin': 36,
    'Spinach Leaf': 37,
    'Splendid Chest': 38,
    'Grape': 39,
    "Siren's Landing - Abbadon's Ascent JP": 40,
    'Starlit Weald - Inquest Hologram JP': 41,
    'Shipwreck Strand - Orb Cavern JP': 42,
    'Grothmar Valley - Gauntlet of the Khan-Ur - 5 Chests': 43,
    'Blackberry': 44,
    'Quartz Crystal': 45,
    'Magnificent Chest': 46,
    'Elder Wood Log': 47,
    'Saffron Thread': 48,
    'Ancient Wood Log': 49,
    'Snow Truffle': 50,
    'Raspberry': 51,
    "Jahai Bluffs - Displaced Vizier's Tower JP": 52,
    'Mithril Ore': 53,
    'Copper Ore': 54,
    'Silver Ore': 55,
    'Grothmar Valley - Gauntlet of the Khan-Ur (Key Instant Buy)': 56,
    'Grothmar Valley - Gauntlet of the Khan-Ur (Key Listing)': 57,
}


def fast_profit_for(seed: "Seed") -> int | None:
    """Fast's figure for the row this spot's name came from.

    Three of his rows fold into one spot - row 43's Gauntlet of the Khan-Ur with
    its key bought two other ways - so one spot can stand for several of his.
    The row whose name is the spot's own is the one taken where there is one,
    and otherwise the first row the spot was mapped from, which is the one it is
    really about.  Nothing is added up: two of his rows added together would be
    a figure he never wrote.
    """
    return _his_row(seed, FAST_PROFIT)


def fast_row_for(seed: "Seed") -> int | None:
    """Which row of his page this spot's name came from."""
    return _his_row(seed, FAST_ROW)


def _his_row(seed: "Seed", table: dict) -> int | None:
    if seed.what in table:
        return table[seed.what]
    for name in seed.also_called:
        if name in table:
            return table[name]
    return None


@dataclass(frozen=True)
class Seed:
    """One name off Fast Farming's page, mapped to something real.

    ``page`` empty means the name could not be mapped to a wiki page, and the
    spot is left off the list rather than guessed at.  Everything else here is
    either Fast's own (``also_called``, ``code``) or a place the owner's design
    session checked against the wiki by hand; the page fills in the rest.
    """

    what: str
    page: str = ""
    #: What Fast Farming calls it, which is often the material rather than the
    #: node.  Kept so his own list and this one can be read side by side.
    also_called: tuple[str, ...] = ()
    #: Fast's chat code, used only when the page itself names nowhere, and only
    #: when api-continents agrees the code is real and sits in the right map.
    code: str = ""
    map_name: str = ""
    area: str = ""
    #: The waypoint the page names, when it names one.
    waypoint_name: str = ""
    #: Where it stands on the map, when no waypoint is named: the nearest one is
    #: then worked out from the map data, exactly as a vendor's is.
    x: float | None = None
    y: float | None = None
    note: str = ""
    why_not: str = ""


#: All 57 rows off Fast Farming's alt parking page as the owner showed them on
#: 2026-09-14, mapped name by name to the wiki.  Rows 56 and 57 are row 43's
#: spot with its key bought two different ways, so they are that one spot and
#: not three.  Rows 8 and 32 are two different chests with the same name, and
#: they are two spots here: his row 8 is the four Echovald Wilds chests, which
#: the wiki keeps on their own page, and his row 32 the jumping-puzzle chest of
#: the core world.
SEEDS: tuple[Seed, ...] = (
    # -- the chests and the one-off spots -------------------------------------
    Seed(what="Magic Mirror", page="Magic Mirror", also_called=("Magic Mirror",),
         note="Wild Castoran Magic opens it; it spawns Long-Lost Keepsake Boxes and "
              "Obscured Chests around Castora"),
    Seed(what="Legendary Wyvern Matriarch", page="Legendary Wyvern Matriarch",
         also_called=("Verdant Brink - Wyvern Matriarch",), code="[&BAgIAAA=]",
         note="the Night and the Enemy meta; Fast parks at the Pact Encampment"),
    Seed(what="Large Chest of Vigilance", page="Large Chest of Vigilance",
         also_called=("Large Chest of Essence",), code="[&BDkMAAA=]",
         map_name="Bjora Marches", area="Shrine of the Vigilant Eagle",
         x=56762.4, y=18778.42,
         note="also at Asgeir's Legacy after Storms of Winter, and at the Den of Whispers "
              "after Drakkar"),
    Seed(what="Medium Chest of Vigilance", page="Medium Chest of Vigilance",
         also_called=("Medium Chest of Essence",), code="[&BCcMAAA=]"),
    Seed(what="Small Chest of Vigilance", page="Small Chest of Vigilance",
         also_called=("Small Chest of Essence",), code="[&BCcMAAA=]"),
    Seed(what="Greater Arcane Chest", page="Greater Arcane Chest",
         also_called=("Greater Arcane Chest",)),
    Seed(what="Old Kaineng Vault Chest", page="Old Kaineng Vault Chest",
         also_called=("New Kaineng City - Old Kaineng Vault",), code="[&BCANAAA=]"),
    Seed(what="Grand Chest (The Echovald Wilds)", page="Grand Chest (The Echovald Wilds)",
         also_called=("Grand Chest (End of Dragons)",), map_name="The Echovald Wilds",
         note="Fast's End of Dragons row: the four chests standing in the Echovald "
              "Wilds, which is where his four a day comes from"),
    Seed(what="Grand Chest", page="Grand Chest", also_called=("Grand Chest",),
         note="the chest at the end of a jumping puzzle, in the core world and the "
              "Heart of Maguuma; Fast's other Grand Chest row"),
    Seed(what="Splendid Chest", page="Splendid Chest", also_called=("Splendid Chest",)),
    Seed(what="Magnificent Chest", page="Magnificent Chest", also_called=("Magnificent Chest",)),
    Seed(what="Hero challenge", page="Hero challenge", also_called=("Hero Point",),
         note="Fast means the repeatable combat challenges in the expansion maps, which "
              "give a bonus chest rather than another hero point"),

    # -- the jumping puzzles and the places you climb to ----------------------
    Seed(what="Hidden Garden", page="Hidden Garden",
         also_called=("Mount Maelstrom - Hidden Garden",)),
    Seed(what="Queen's Confidence", page="Queen's Confidence",
         also_called=("Lowland Shore - Queen's Confidence JP",), code="[&BMkOAAA=]"),
    Seed(what="Wind through the Walls", page="Wind through the Walls",
         also_called=("New Kaineng City - Wind through the Walls",), code="[&BCANAAA=]"),
    Seed(what="Traversing the Titan", page="Traversing the Titan",
         also_called=("Bava Nisos - Traversing the Titan JP",), code="[&BGEPAAA=]"),
    Seed(what="Sanctum of Nabkha", page="Sanctum of Nabkha",
         also_called=("Crystal Oasis - Sanctum of Nabkha",), code="[&BEAKAAA=]"),
    Seed(what="Seitung Harbor", page="Seitung Harbor",
         also_called=("Seitung Province - Seitung Harbor",), code="[&BJ4MAAA=]"),
    Seed(what="Tomb of the Primeval Kings", page="Tomb of the Primeval Kings",
         also_called=("Desert Highlands - Tombs of the Primeval Kings",), code="[&BGoKAAA=]"),
    Seed(what="Searing Ascent", page="Searing Ascent",
         also_called=("Draconis Mons - Searing Ascent JP",), code="[&BM0JAAA=]"),
    Seed(what="Abaddon's Ascent", page="Abaddon's Ascent",
         also_called=("Siren's Landing - Abbadon's Ascent JP",), code="[&BO8JAAA=]"),
    Seed(what="Inquest Hologram", page="Inquest Hologram",
         also_called=("Starlit Weald - Inquest Hologram JP",), code="[&BIoPAAA=]"),
    Seed(what="Orb Cavern", page="Orb Cavern",
         also_called=("Shipwreck Strand - Orb Cavern JP",), code="[&BJEPAAA=]"),
    Seed(what="Gauntlet of the Khan-Ur", page="Gauntlet of the Khan-Ur",
         also_called=("Grothmar Valley - Gauntlet of the Khan-Ur - 5 Chests",
                      "Grothmar Valley - Gauntlet of the Khan-Ur (Key Instant Buy)",
                      "Grothmar Valley - Gauntlet of the Khan-Ur (Key Listing)"),
         code="[&BA4MAAA=]",
         note="one spot: Fast lists it three times, once for the run and twice more for "
              "the two ways of buying the key"),
    Seed(what="Displaced Vizier's Tower", page="Displaced Vizier's Tower",
         also_called=("Jahai Bluffs - Displaced Vizier's Tower JP",), code="[&BH4LAAA=]"),

    # -- the ore veins --------------------------------------------------------
    Seed(what="Rich Orichalcum Vein", page="Rich Orichalcum Vein", also_called=("Orichalcum Ore",),
         map_name="Crystal Oasis", area="Amnoon Southern Outskirts",
         waypoint_name="Amnoon Waypoint",
         note="three hits, and a hit has a chance of a second ore; guaranteed veins in Crystal "
              "Oasis at Amnoon Southern Outskirts, Diviner's Passage and Glint's Legacy"),
    Seed(what="Rich Iron Vein", page="Rich Iron Vein", also_called=("Iron Ore",)),
    Seed(what="Rich Platinum Vein", page="Rich Platinum Vein", also_called=("Platinum Ore",)),
    Seed(what="Rich Mithril Vein", page="Rich Mithril Vein", also_called=("Mithril Ore",)),
    Seed(what="Rich Copper Vein", page="Rich Copper Vein", also_called=("Copper Ore",)),
    Seed(what="Rich Silver Vein", page="Rich Silver Vein", also_called=("Silver Ore",)),
    Seed(what="Quartz Crystal Formation", page="Quartz Crystal Formation",
         also_called=("Quartz Crystal",)),

    # -- the wood -------------------------------------------------------------
    Seed(what="Ancient Sapling", page="Ancient Sapling", also_called=("Ancient Wood Log",)),
    #: On Fast Farming's page as a material, and the wiki has no one node for it:
    #: our own facts show fourteen different saplings and driftwoods giving it.
    #: Left off rather than pointed at one of them.
    Seed(what="Elder Wood Log", also_called=("Elder Wood Log",),
         why_not="no one node page: the wiki gives Elder Wood Log from fourteen different "
                 "trees and driftwoods, so it is a material and not a spot"),

    # -- the plants, the seeds and the food -----------------------------------
    Seed(what="Flax", page="Flax", also_called=("Pile of Flax Seeds",)),
    Seed(what="Varietal Cilantro", page="Varietal Cilantro",
         also_called=("Varietal Cilantro Seed",)),
    Seed(what="Varietal Peppercorn", page="Varietal Peppercorn",
         also_called=("Varietal Peppercorn Seed",)),
    Seed(what="Artichoke (node)", page="Artichoke (node)", also_called=("Artichoke",)),
    Seed(what="Lentils", page="Lentils", also_called=("Handful of Red Lentils",)),
    Seed(what="Cabbage", page="Cabbage", also_called=("Head of Cabbage",)),
    Seed(what="Carrots", page="Carrots", also_called=("Carrot",)),
    Seed(what="Lettuce", page="Lettuce", also_called=("Head of Lettuce",)),
    Seed(what="Potato (node)", page="Potato (node)", also_called=("Potato",)),
    Seed(what="Butternut Squash (node)", page="Butternut Squash (node)",
         also_called=("Butternut Squash",)),
    Seed(what="Cauliflower", page="Cauliflower", also_called=("Head of Cauliflower",)),
    Seed(what="Clam (node)", page="Clam (node)", also_called=("Clam",)),
    Seed(what="Seaweed (node)", page="Seaweed (node)", also_called=("Seaweed",)),
    Seed(what="Strawberry Patch", page="Strawberry Patch", also_called=("Strawberry",)),
    Seed(what="Sugar Pumpkin (node)", page="Sugar Pumpkin (node)", also_called=("Sugar Pumpkin",)),
    Seed(what="Spinach", page="Spinach", also_called=("Spinach Leaf",)),
    Seed(what="Grapes", page="Grapes", also_called=("Grape",)),
    Seed(what="Blackberries", page="Blackberries", also_called=("Blackberry",)),
    Seed(what="Raspberries", page="Raspberries", also_called=("Raspberry",)),
    Seed(what="Snow Truffle (node)", page="Snow Truffle (node)", also_called=("Snow Truffle",)),
    Seed(what="Black Crocus", page="Black Crocus", also_called=("Saffron Thread",)),
)


@dataclass
class Spot:
    """One parking spot, as the screen reads it."""

    what: str
    page: str = ""
    map_name: str = ""
    area: str = ""
    waypoint_name: str = ""
    waypoint: str = ""
    how_often: str = NOT_ON_THE_PAGE
    needs: str = ""
    note: str = ""
    #: What Fast Farming calls it, so his own list and this one read together.
    also_called: list[str] = field(default_factory=list)
    #: Fast's own profit figure for this row, in copper.  His, not ours: shown
    #: beside the spot with his name on it, never computed from.
    fast_profit: int | None = None
    #: Where that row sits on his page, so the list can be shown in his order.
    fast_row: int | None = None
    #: What the wiki says it gives, by item name, with the id where the item
    #: data knows one.
    gives: list[dict[str, Any]] = field(default_factory=list)

    @property
    def where(self) -> str:
        """"Crystal Oasis, Amnoon Southern Outskirts", or that there is no one place."""
        said = ", ".join(p for p in (self.map_name, self.area) if p)
        return said or NO_ONE_PLACE

    def to_dict(self) -> dict[str, Any]:
        return {"what": self.what, "page": self.page, "map": self.map_name, "area": self.area,
                "waypoint_name": self.waypoint_name, "waypoint": self.waypoint,
                "how_often": self.how_often, "needs": self.needs, "note": self.note,
                "also_called": list(self.also_called), "fast_profit": self.fast_profit,
                "fast_row": self.fast_row, "gives": list(self.gives)}


# -- reading a wiki page ------------------------------------------------------

def infobox(text: str) -> tuple[str, dict[str, str]]:
    """The page's infobox: which one it is, and the fields in it.

    Walked by hand rather than matched with a pattern, because these boxes nest
    - a value can hold a whole other template - and a pattern that stops at the
    first ``}}`` cuts the box in half.
    """
    found = re.search(r"\{\{\s*[A-Za-z][A-Za-z0-9 _-]*infobox\b", text or "", re.I)
    if found is None:
        return "", {}
    kind = re.sub(r"\s+", " ", found.group(0)[2:]).strip().lower()
    start, depth, end, at = found.start(), 0, -1, found.start()
    while at < len(text):
        if text.startswith("{{", at):
            depth += 1
            at += 2
            continue
        if text.startswith("}}", at):
            depth -= 1
            at += 2
            if depth == 0:
                end = at - 2
                break
            continue
        at += 1
    if end < 0:
        return kind, {}
    body, parts, part, depth, at = text[start + 2:end], [], "", 0, 0
    while at < len(body):
        two = body[at:at + 2]
        if two in ("{{", "[["):
            depth += 1
            part += two
            at += 2
            continue
        if two in ("}}", "]]"):
            depth -= 1
            part += two
            at += 2
            continue
        if body[at] == "|" and depth == 0:
            parts.append(part)
            part = ""
        else:
            part += body[at]
        at += 1
    parts.append(part)
    fields: dict[str, str] = {}
    for one in parts[1:]:
        if "=" in one:
            key, value = one.split("=", 1)
            fields[key.strip().lower()] = value.strip()
    return kind, fields


def plain(value: Any) -> str:
    """A wiki value as a person reads it: no links, no templates, no markup."""
    if not value:
        return ""
    said = re.sub(r"\{\{[^{}]*\}\}", "", str(value))
    said = re.sub(r"\[\[[^\]|]*\|([^\]]*)\]\]", r"\1", said)
    said = re.sub(r"\[\[([^\]]*)\]\]", r"\1", said)
    said = re.sub(r"<[^>]+>", "", said)
    return re.sub(r"\s+", " ", said.replace("'''", "").replace("''", "")).strip()


def coordinates(value: Any) -> tuple[float | None, float | None]:
    """``[41749.4, 22941.4]`` as two numbers; a third, where there is one, is height."""
    numbers = re.findall(r"-?\d+(?:\.\d+)?", str(value or ""))
    if len(numbers) < 2:
        return None, None
    return float(numbers[0]), float(numbers[1])


#: The words a page uses on the rare occasion it does say how often.
HOW_OFTEN_WORDS = re.compile(
    r"\b(once per day|once a day|once per account|once every|per day|daily reset|each day|"
    r"per character per day|resets daily|once per character)\b", re.I)


def prose(text: str) -> list[str]:
    """The lines a person would read: no infobox, no bullets, no headings."""
    out: list[str] = []
    depth = 0
    for raw in (text or "").splitlines():
        line = raw.strip()
        was = depth
        depth += raw.count("{{") - raw.count("}}")
        if was > 0 or not line or line[0] in "{|}*#:;=!":
            continue
        out.append(line)
    return out


def how_often_of(text: str) -> str:
    """What the page says about how often, or that it says nothing.

    Nothing is filled in here.  Most of these pages never mention a reset, and
    a spot list that answered "once a day per character" for all of them would
    be quoting us while crediting the wiki.
    """
    for line in prose(text):
        for sentence in re.split(r"(?<=[.!?])\s+", plain(line)):
            if HOW_OFTEN_WORDS.search(sentence) and sentence.strip():
                return sentence.strip()
    return NOT_ON_THE_PAGE


def where_of(seed: Seed, box: Mapping[str, str]) -> tuple[str, str, float | None, float | None]:
    """The place the page names, and the coordinates it gives.

    A location infobox says which area it is ``within``; an object or an NPC box
    says its ``location``, which is sometimes the map and sometimes an area
    inside it.  Both are handed to the map data afterwards, which knows the
    difference between the two.
    """
    within = plain(box.get("within"))
    location = plain(box.get("location"))
    x, y = coordinates(box.get("coordinates"))
    if x is None:
        x, y = seed.x, seed.y
    return location, (seed.area or within), x, y


def unmapped() -> list[Seed]:
    """The names off Fast Farming's page that could not be mapped to a wiki one."""
    return [s for s in SEEDS if not s.page]


def load(reference_dir: str | Path) -> dict[str, Spot]:
    """Every spot read so far, by name.  Empty when nothing is loaded."""
    path = Path(reference_dir) / "wiki-spots" / FILENAME
    if not path.is_file():
        return {}
    found: dict[str, Spot] = {}
    try:
        for row in read_rows(path):
            what = str(row.get("what") or "")
            if not what:
                continue
            found[what] = Spot(what=what, page=str(row.get("page") or ""),
                               map_name=str(row.get("map") or ""), area=str(row.get("area") or ""),
                               waypoint_name=str(row.get("waypoint_name") or ""),
                               waypoint=str(row.get("waypoint") or ""),
                               how_often=str(row.get("how_often") or NOT_ON_THE_PAGE),
                               needs=str(row.get("needs") or ""), note=str(row.get("note") or ""),
                               also_called=list(row.get("also_called") or ()),
                               fast_profit=(int(row["fast_profit"])
                                            if row.get("fast_profit") is not None else None),
                               fast_row=(int(row["fast_row"])
                                         if row.get("fast_row") is not None else None),
                               gives=list(row.get("gives") or ()))
    except (OSError, ValueError):
        return {}
    return found


#: The wiki's facts by which a spot's page gives an item, and the word kept for each.  "Drops item" since block 58
#: (section 6; his 433; the block-57 check's Finding 7): Legendary Wyvern Matriarch's page names two drops (Noxious Seed
#: Pouch, Tasty Wyvern Wing) the reader did not take.
GIVING_FACTS: dict[str, str] = {"Gathered item": "gathered", "Contains item": "contained", "Drops item": "dropped"}


def gives_of(page: str, requirements: Any,
             items: Mapping[int, Any] | None = None) -> list[dict[str, Any]]:
    """What the wiki says this page gives: its gathered, contained and dropped items.

    The facts are filed under the item they name, with the source beside them,
    so they are found by walking the facts once rather than by asking the wiki
    again.  Names are kept as the wiki writes them, with the item id where our
    own item data knows one, so a price can be looked up later.
    """
    if requirements is None or not page:
        return []
    by_name = _by_name(items)
    seen: dict[str, dict[str, Any]] = {}
    for facts in getattr(requirements, "by_page", {}).values():
        for fact in facts:
            if fact.property not in GIVING_FACTS:
                continue
            if str(fact.source_page or "").split("#", 1)[0] != page:
                continue
            name = str(fact.page or "")
            if not name or name in seen:
                continue
            seen[name] = {"item": name, "item_id": by_name.get(name), "how": GIVING_FACTS[fact.property]}
    return [seen[name] for name in sorted(seen)]


def from_the_infobox(box: Mapping[str, str],
                     items: Mapping[int, Any] | None = None) -> list[dict[str, Any]]:
    """What a node's own infobox says it gives, for the pages the facts miss.

    A node page names what it gives right at the top.  The semantic facts are
    richer where they exist, so this only ever fills a gap; it never overrides
    them.
    """
    said = plain(box.get("gives"))
    if not said:
        return []
    by_name = _by_name(items)
    out: list[dict[str, Any]] = []
    for name in (p.strip() for p in re.split(r",| and ", said)):
        if name and not any(o["item"] == name for o in out):
            out.append({"item": name, "item_id": by_name.get(name), "how": "gathered"})
    return out


def _by_name(items: Mapping[int, Any] | None) -> dict[str, int]:
    by_name: dict[str, int] = {}
    for item_id, item in (items or {}).items():
        name = str(getattr(item, "name", "") or "")
        if name and name not in by_name:
            by_name[name] = int(item_id)
    return by_name


def find_code(places: Any, code: str) -> Any:
    """The place a chat code names, or nothing when api-continents has no such code.

    A code Compass cannot resolve never goes on a row: a chip he clicks that
    pastes a dead code into the game is worse than no chip at all.
    """
    if not code:
        return None
    for place in getattr(places, "places", ()):
        if place.chat_link == code:
            return place
    return None


class WikiSpotsSource(ReferenceSource):
    """What each parking spot gives, and where it is."""

    name = "wiki-spots"
    description = "parking spots: what each one gives, where it is, and how often"
    provider = "GW2 Wiki"
    group = "web"
    confidence = "estimated"
    live_filename = FILENAME
    default_cadence_days = 7
    default_auto_adopt = True
    refresh_on_game_build = True

    def __init__(self, http: HttpClient | None = None, seeds: Iterable[Seed] | None = None) -> None:
        self.http = http
        self.seeds = tuple(seeds) if seeds is not None else SEEDS

    def _api(self, settings: Settings) -> tuple[HttpClient, str]:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http, settings.reference.wiki_api_url or DEFAULT_WIKI_API

    def page_of(self, page: str, settings: Settings) -> str:
        """The whole page, because how often is as likely to be halfway down it."""
        http, api = self._api(settings)
        got = http.get_json(f"{api}?action=parse&page={page.replace(' ', '%20')}"
                            f"&prop=wikitext&format=json&formatversion=2")
        found = ((got or {}).get("parse") or {}).get("wikitext") or ""
        if isinstance(found, Mapping):
            found = found.get("*") or ""
        return str(found)

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        """One request per mapped spot, plus the facts already on disk."""
        from ..graph.places import Places
        from ..projects.requirements import RequirementData
        from .arenanet import read_rows as read_reference_rows

        staging.mkdir(parents=True, exist_ok=True)
        places = Places.load(settings.reference.directory)
        requirements = RequirementData.load(settings.reference.directory)
        items_path = Path(settings.reference.directory) / "api-items" / "items.jsonl"
        items: dict[int, Any] = {}
        if items_path.is_file():
            for row in read_reference_rows(items_path):
                if row.get("id") is not None and row.get("name"):
                    items[int(row["id"])] = type("I", (), {"name": str(row["name"])})()

        http, api = self._api(settings)
        rows: list[dict[str, Any]] = []
        for seed in self.seeds:
            if not seed.page:
                continue
            try:
                text = self.page_of(seed.page, settings)
            except Exception as exc:              # noqa: BLE001 - one page failing is the pull failing
                raise RefreshError(f"wiki spots: '{seed.page}' failed ({exc})") from exc
            if not text.strip():
                raise RefreshError(f"wiki spots: '{seed.page}' has no page on the wiki")
            rows.append(self._row(seed, text, places, requirements, items))

        target = staging / FILENAME
        observed = http.clock.now().isoformat()
        request_id = new_request_id()
        header = {HEADER_KEY: {
            "endpoint": "MediaWiki parse", "api_url": api, "fetched_at": observed,
            "request_id": request_id, "requested": len(self.seeds), "returned": len(rows),
            "missing_ids": sorted(s.what for s in self.seeds if not s.page),
            "invalid_ids": [], "seeded_by_hand": len(self.seeds),
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in sorted(rows, key=lambda r: str(r["what"])):
                out.write(json.dumps({**row, "pulled_at": observed, "api_url": api,
                                      "request_id": request_id, "source": "gw2_wiki",
                                      "confidence": self.confidence}) + "\n")
        replace_patiently(tmp, target)
        return Fetched(path=target, origin=f"{api} parse", upstream_version=f"{len(rows):,} spots")

    def _row(self, seed: Seed, text: str, places: Any, requirements: Any,
             items: Mapping[int, Any]) -> dict[str, Any]:
        """One spot, out of its own page and nothing else."""
        _, box = infobox(text)
        location, area, x, y = where_of(seed, box)
        where = places.resolve_map([n for n in (area, location, seed.map_name) if n], x, y)
        # A chat code is ground truth about which map; an area name is not.  Three
        # of these areas share their name with a story instance, and the instance
        # is what the name alone resolves to - the Gauntlet of the Khan-Ur lands
        # in A Race to Arms rather than in Grothmar Valley.  Where Fast's code and
        # the name disagree about the map, the code wins.
        by_code = find_code(places, seed.code)
        if by_code is not None and (where is None or where.map_id != by_code.map_id):
            where = places.maps.get((by_code.continent_id, by_code.map_id)) or where
        map_name = where.name if where is not None else (seed.map_name or location)
        if area == map_name:
            area = ""
        found = places.find_named(seed.waypoint_name) if seed.waypoint_name else None
        if found is None and x is not None and y is not None and where is not None:
            near = places.nearest(x, y, kind="waypoint", map_info=where)
            found = near[0] if near else None
        if found is None and by_code is not None and (where is None
                                                      or by_code.map_id == where.map_id):
            # Fast's own code, taken only once api-continents agrees it is a real
            # waypoint standing in the map the page named.
            found = by_code
            map_name = map_name or by_code.map_name
        return {
            "what": seed.what, "page": seed.page, "map": map_name, "area": area,
            "waypoint_name": seed.waypoint_name or (found.name if found is not None else ""),
            "waypoint": found.chat_link if found is not None else "",
            "how_often": how_often_of(text), "needs": plain(box.get("req")), "note": seed.note,
            "also_called": list(seed.also_called),
            # Fast's own figure for the row this spot's name came from, copied
            # across rather than worked out.  His number, labelled as his.
            "fast_profit": fast_profit_for(seed), "fast_row": fast_row_for(seed),
            "gives": gives_of(seed.page, requirements, items) or from_the_infobox(box, items),
            "lead": flatten(text)[:MAX_LEAD],
        }

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        spots = 0
        with_a_waypoint = 0
        gives = 0
        how_often = 0
        fasts = 0
        for row in read_rows(path):
            if not row.get("what"):
                continue
            spots += 1
            if row.get("waypoint"):
                with_a_waypoint += 1
            if row.get("how_often") and row["how_often"] != NOT_ON_THE_PAGE:
                how_often += 1
            if row.get("fast_profit") is not None:
                fasts += 1
            gives += len(row.get("gives") or ())
        result.counts = {"spots": spots, "with_a_waypoint": with_a_waypoint, "gives": gives,
                         "how_often_on_the_page": how_often,
                         "with_fasts_profit": fasts}
        return result


__all__ = ["WikiSpotsSource", "Spot", "Seed", "SEEDS", "FAST_PROFIT", "FAST_ROW",
           "fast_profit_for", "fast_row_for",
           "load", "gives_of", "GIVING_FACTS", "from_the_infobox",
           "unmapped", "infobox", "plain", "coordinates", "prose", "how_often_of", "where_of",
           "find_code", "FILENAME", "ONCE_A_DAY", "NOT_ON_RECORD", "NOT_ON_THE_PAGE",
           "NO_ONE_PLACE"]
