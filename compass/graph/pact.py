"""The Pact Supply Network Agents as data: six agents, a seven-day location
schedule with waypoints, and the recipe pool as item ids - from the wiki's own
table on disk and the game's map data since block 40 (section 5; they were
gw2.app's weekly ``gw2app-psna`` pull, gone with the rest of its feeds).

Rules (the owner's, 2026-09-10): one item per agent per day; the recipe each
agent sells is drawn at random from the pool daily, one per agent, six
agents, and no source exists for today's draw, so a recipe route is valued at
its expected availability; the locations rotate at 08:00 UTC.  The rotation
day for any date is the wiki's own count: whole days since 29 October 2015
08:00 UTC, modulo seven.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from ..manifest import parse_time

ROTATION_HOUR_UTC = 8
VENDOR_NAME = "Pact Supply Network Agent"
AGENT_NAMES = {
    "mehem": "Mehem the Traveled", "fox": "The Fox", "yana": "Specialist Yana",
    "derwena": "Lady Derwena", "despina": "Despina Katelyn", "verma": "Verma Giftrender",
}


@dataclass(frozen=True)
class Location:
    name: str
    map_name: str
    chat_link: str
    x: float | None = None
    y: float | None = None

    def describe(self) -> str:
        text = self.name
        if self.chat_link:
            text += f" {self.chat_link}"
        if self.map_name:
            text += f" ({self.map_name})"
        return text


@dataclass(frozen=True)
class Agent:
    key: str
    name: str
    region: str
    schedule: tuple[Location | None, ...]      # by rotation day 0..6

    def location_on_day(self, rotation_day: int) -> Location | None:
        if not self.schedule:
            return None
        return self.schedule[rotation_day % len(self.schedule)]


@dataclass
class PactSupply:
    agents: tuple[Agent, ...] = ()
    pool_ids: tuple[int, ...] = ()
    rotation_day_at_fetch: int | None = None
    fetched_at: _dt.datetime | None = None
    source: str = ""
    #: The wiki table's own day 0 (block 40, section 5): the rotation day for any moment is counted from it.
    epoch: _dt.datetime | None = None

    @property
    def loaded(self) -> bool:
        return bool(self.agents) or bool(self.pool_ids)

    def rotation_day_on(self, when: _dt.datetime | None = None) -> int | None:
        """The rotation day for ``when``: the wiki's own count from its day 0 - else, for a table read with a day
        of its own, counted from that read - with the day boundary at 08:00 UTC."""
        if self.epoch is not None:
            when = (when or _dt.datetime.now(tz=_dt.timezone.utc)).astimezone(_dt.timezone.utc)
            return math.floor((when - self.epoch).total_seconds() / 86400) % 7
        if self.rotation_day_at_fetch is None or self.fetched_at is None:
            return None
        when = (when or _dt.datetime.now(tz=_dt.timezone.utc)).astimezone(_dt.timezone.utc)
        fetched = self.fetched_at.astimezone(_dt.timezone.utc)
        shift = _dt.timedelta(hours=ROTATION_HOUR_UTC)
        days = (when - shift).date().toordinal() - (fetched - shift).date().toordinal()
        return (self.rotation_day_at_fetch + days) % 7

    def locations_on(self, when: _dt.datetime | None = None) -> list[tuple[Agent, Location | None]]:
        day = self.rotation_day_on(when)
        if day is None:
            return [(agent, None) for agent in self.agents]
        return [(agent, agent.location_on_day(day)) for agent in self.agents]

    def pools_by_rarity(self, items: Mapping[int, Any]) -> dict[str, tuple[int, ...]]:
        pools: dict[str, list[int]] = {}
        for item_id in self.pool_ids:
            item = items.get(item_id)
            if item is not None:
                pools.setdefault(item.rarity.lower(), []).append(item_id)
        return {k: tuple(v) for k, v in pools.items()}

    @classmethod
    def load(cls, reference_dir: str | Path) -> "PactSupply":
        """The six agents, their seven days and the recipe pool from the game's data and the wiki on disk (block 40,
        section 5): the wiki's own table of where each stands each day, each place's map and chat code from the
        game's map data, and the pool from the wiki's recipe unlocks page, each sheet named to its item.  Never a
        gw2.app pull.  Empty when the wiki's read is not on disk."""
        data = cls()
        table = wiki_table(reference_dir)
        if table is None:
            return data
        keys = {name: key for key, name in AGENT_NAMES.items()}
        agents = []
        for region, name in zip(table.regions, table.agents):
            days = table.places.get(region) or {}
            schedule: list[Location | None] = []
            for day in range(7):
                place = days.get(day)
                spot = located(reference_dir, place) if place else None
                schedule.append(spot if spot is not None else (Location(place, "", "") if place else None))
            agents.append(Agent(keys.get(name, name.lower().split()[-1]), name, region.title(), tuple(schedule)))
        data.agents = tuple(agents)
        data.epoch = table.epoch
        data.pool_ids = recipe_pool(reference_dir)
        read = _wiki_read_at(reference_dir)
        data.fetched_at = read
        data.source = f"the wiki ({read:%Y-%m-%d})" if read is not None else "the wiki"
        return data


# -- the wiki's own table (block 40, section 3) --------------------------------------------------------------------
#
# Template:Pact Supply Network Agent row, read once from the wiki by the refresh job (reference\wiki-pact-supply,
# its fourth line): the day's index - whole days since 29 October 2015 08:00 UTC, modulo seven - and, for each of
# the six regions, the place an agent stands on each of the seven days; its example table names the agent of each
# column.  The game's own map data (api-continents) gives each place its map and its chat code.  No gw2.app feed.

WIKI_DATASET, WIKI_FILE = "wiki-pact-supply", "pact-supply.jsonl"
WIKI_TEMPLATE = "Template:Pact Supply Network Agent row"
_WIKI_REGION = re.compile(r"\{\{#vardefine:([a-z ]+)\|\{\{#switch: \{\{#var:index\}\}(.*?)\}\}\}\}", re.S)
_WIKI_DAY = re.compile(r"\|\s*(\d)\s*=\s*([^\n|]+)")
_WIKI_ORDER = re.compile(r"\{\{\{locations\|([^}]+)\}\}\}")
_WIKI_EPOCH = re.compile(r"#time: U \| (\d{4})/(\d{2})/(\d{2}) (\d{2}):(\d{2})")
_WIKI_NPCS = re.compile(r"\|\s*NPCs:\s*\n((?:\|\s*\[\[[^\]]+\]\]\s*\n)+)")


@dataclass(frozen=True)
class WikiTable:
    """The wiki's seven days of the six agents: which region each agent works, where it stands on each day."""

    epoch: _dt.datetime                          # the template's day 0, 08:00 UTC
    regions: tuple[str, ...]                     # the template's own column order
    agents: tuple[str, ...]                      # the agent of each column, the example table's NPCs row
    places: Mapping[str, Mapping[int, str]]      # region -> day 0..6 -> the place's name
    revid: Any = None

    def day(self, when: _dt.datetime) -> int:
        """The template's index for ``when``: whole days since the epoch, modulo seven."""
        return math.floor((_utc(when) - self.epoch).total_seconds() / 86400) % 7

    def next_move(self, when: _dt.datetime) -> _dt.datetime:
        """When the agents next move: the next 08:00 UTC after ``when``."""
        days = math.floor((_utc(when) - self.epoch).total_seconds() / 86400)
        return self.epoch + _dt.timedelta(days=days + 1)

    def on(self, when: _dt.datetime) -> list[tuple[str, str]]:
        """(agent, place) for each column on the day of ``when``."""
        today = self.day(when)
        return [(agent, str((self.places.get(region) or {}).get(today) or ""))
                for region, agent in zip(self.regions, self.agents)]


def _utc(moment: _dt.datetime) -> _dt.datetime:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    return moment.astimezone(_dt.timezone.utc)


def parse_wiki_table(wikitext: str, revid: Any = None) -> WikiTable | None:
    """The template's wikitext as a table; None when it does not read as the template."""
    places: dict[str, dict[int, str]] = {}
    for found in _WIKI_REGION.finditer(wikitext or ""):
        days = {int(day): name.strip() for day, name in _WIKI_DAY.findall(found.group(2))}
        if days:
            places[found.group(1).strip()] = days
    order = _WIKI_ORDER.search(wikitext or "")
    epoch = _WIKI_EPOCH.search(wikitext or "")
    npcs = _WIKI_NPCS.search(wikitext or "")
    if not places or order is None or epoch is None:
        return None
    regions = tuple(r.strip() for r in order.group(1).split(",") if r.strip())
    agents = tuple(re.findall(r"\[\[([^\]|]+)", npcs.group(1))) if npcs else ()
    if len(agents) != len(regions):
        # The example's NPCs row is the only place the template names the agents; without it, the names Compass
        # has always used for the six, in the same column order.
        agents = tuple(AGENT_NAMES.values())[:len(regions)]
    year, month, day, hour, minute = (int(x) for x in epoch.groups())
    return WikiTable(epoch=_dt.datetime(year, month, day, hour, minute, tzinfo=_dt.timezone.utc),
                     regions=regions, agents=agents, places=places, revid=revid)


_WIKI_KEPT: dict[str, tuple[tuple[int, int], WikiTable | None]] = {}


def wiki_table(reference_dir: str | Path | None) -> WikiTable | None:
    """The template from reference\\wiki-pact-supply, read once while its file is unchanged; None when not on disk."""
    if not reference_dir:
        return None
    path = Path(reference_dir) / WIKI_DATASET / WIKI_FILE
    try:
        stat = path.stat()
    except OSError:
        return None
    mark = (stat.st_mtime_ns, stat.st_size)
    held = _WIKI_KEPT.get(str(path))
    if held is not None and held[0] == mark:
        return held[1]
    found: WikiTable | None = None
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("title") == WIKI_TEMPLATE:
                    found = parse_wiki_table(str(row.get("wikitext") or ""), row.get("revid"))
                    break
    except OSError:
        found = None
    _WIKI_KEPT[str(path)] = (mark, found)
    return found


#: The kinds of the map data a place of the table is looked up among, in order: the points of interest (a
#: waypoint, a landmark, a vista), then the sectors.
_PLACE_KINDS = (("waypoint", "landmark", "vista"), ("sector",))
_PLACES_KEPT: dict[int, tuple[Any, dict[str, Location]]] = {}


def located(reference_dir: str | Path | None, name: str) -> Location | None:
    """A place of the table in the game's map data: its map and its chat code.  A name on several maps (Hawkgates
    Waypoint is on Fields of Ruin and on its two story copies) is the first map's by the game's id - the same code
    on each."""
    if not reference_dir or not name:
        return None
    from ..maps.places import maps_on_disk

    maps = maps_on_disk(str(reference_dir))
    held = _PLACES_KEPT.get(id(maps))
    if held is None or held[0] is not maps:
        table: dict[str, Location] = {}
        for kinds in _PLACE_KINDS:
            for map_id in sorted(maps):
                one_map = maps[map_id]
                for place in one_map.places:
                    if place.kind in kinds and place.name and place.name.casefold() not in table:
                        table[place.name.casefold()] = Location(place.name, one_map.name, place.chat_link,
                                                                place.x, place.y)
        _PLACES_KEPT.clear()
        _PLACES_KEPT[id(maps)] = (maps, table)
        held = _PLACES_KEPT[id(maps)]
    return held[1].get(name.casefold())


WIKI_RECIPES = "Pact Supply Network Agent/recipe unlocks"
_RECIPE_SECTION = re.compile(r"==\s*(\w+) recipes\s*==\s*\{\{recipe sheet unlock table\|[^\n]*recipe sheets=\n(.*?)\}\}",
                             re.S)
_RARITY_SAID = re.compile(r"\s*\((fine|masterwork|rare|exotic|ascended)\)\s*$", re.I)
_RECIPES_KEPT: dict[str, tuple[tuple[int, int], dict[str, list[tuple[int, str]]]]] = {}


def _wiki_row(reference_dir: str | Path | None, title: str) -> Mapping[str, Any] | None:
    """One page of the refresh job's one read of the wiki (reference\\wiki-pact-supply), by its title."""
    if not reference_dir:
        return None
    path = Path(reference_dir) / WIKI_DATASET / WIKI_FILE
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if title not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("title") == title:
                    return row
    except OSError:
        return None
    return None


def _wiki_read_at(reference_dir: str | Path | None) -> _dt.datetime | None:
    row = _wiki_row(reference_dir, WIKI_TEMPLATE)
    return parse_time(row.get("observed_at")) if row else None


def _recipe_items(reference_dir: str | Path) -> dict[str, list[tuple[int, str]]]:
    """Every recipe sheet of the item data by its name - (id, rarity) each - read once while the file is unchanged."""
    path = Path(reference_dir) / "api-items" / "items.jsonl"
    try:
        stat = path.stat()
    except OSError:
        return {}
    mark = (stat.st_mtime_ns, stat.st_size)
    held = _RECIPES_KEPT.get(str(path))
    if held is not None and held[0] == mark:
        return held[1]
    found: dict[str, list[tuple[int, str]]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if '"Recipe: ' not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            name = str(row.get("name") or "")
            if name.startswith("Recipe: ") and row.get("id") is not None:
                found.setdefault(name, []).append((int(row["id"]), str(row.get("rarity") or "")))
    _RECIPES_KEPT[str(path)] = (mark, found)
    return found


def recipe_pool(reference_dir: str | Path | None) -> tuple[int, ...]:
    """The recipe sheets the agents draw from, as item ids: the wiki's recipe unlocks page, each sheet named to the
    item of that name and of its section's rarity ("== Masterwork recipes ==", or the line's own "(rare)"), the
    first by the game's id where two are one."""
    row = _wiki_row(reference_dir, WIKI_RECIPES)
    if not row or not reference_dir:
        return ()
    items = _recipe_items(reference_dir)
    ids: set[int] = set()
    for section, block in _RECIPE_SECTION.findall(str(row.get("wikitext") or "")):
        for line in block.splitlines():
            name = line.strip()
            if not name:
                continue
            rarity = section
            said = _RARITY_SAID.search(name)
            if said is not None:
                rarity, name = said.group(1), name[:said.start()].strip()
            found = items.get(name)
            if found is None and "�" in name:
                # A letter the wiki's read could not keep (Carrot Souffl�): any one letter there.
                pattern = re.compile("^" + re.escape(name).replace("�", ".") + "$")
                found = next((v for k, v in items.items() if pattern.match(k)), None)
            if not found:
                continue
            of_it = [i for i, r in found if r.lower() == rarity.lower()] or [i for i, _ in found]
            ids.add(min(of_it))
    return tuple(sorted(ids))


def wiki_places(reference_dir: str | Path | None, when: _dt.datetime) -> list[tuple[str, Location]] | None:
    """Where each agent stands on the day of ``when``, by the wiki's table and the game's map data; None when the
    table is not on disk.  A place the map data does not have keeps its name, with no map and no code."""
    table = wiki_table(reference_dir)
    if table is None:
        return None
    found: list[tuple[str, Location]] = []
    for agent, place in table.on(when):
        spot = located(reference_dir, place)
        found.append((agent, spot if spot is not None else Location(place, "", "")))
    return found


def parse_schedule(schedule: Mapping[str, Any]) -> list[Agent]:
    """``{rotation day: [{vendor, region, location: {name, map: {name}, chat_link, coord}}]}``."""
    by_agent: dict[str, dict[int, Location]] = {}
    regions: dict[str, str] = {}
    for day_key, entries in schedule.items():
        try:
            day = int(day_key)
        except (TypeError, ValueError):
            continue
        for entry in entries or []:
            key = str(entry.get("vendor") or "").lower()
            if not key:
                continue
            location = entry.get("location") or {}
            coord = location.get("coord") or [None, None]
            place = Location(str(location.get("name") or ""), str((location.get("map") or {}).get("name") or ""),
                             str(location.get("chat_link") or ""),
                             float(coord[0]) if coord and coord[0] is not None else None,
                             float(coord[1]) if coord and len(coord) > 1 and coord[1] is not None else None)
            by_agent.setdefault(key, {})[day % 7] = place
            regions.setdefault(key, str(entry.get("region") or "").replace("_", " ").title())
    agents = []
    for key in list(AGENT_NAMES) + [k for k in by_agent if k not in AGENT_NAMES]:
        if key not in by_agent:
            continue
        days = by_agent[key]
        agents.append(Agent(key, AGENT_NAMES.get(key, key.title()), regions.get(key, ""),
                            tuple(days.get(i) for i in range(7))))
    return agents


__all__ = ["PactSupply", "Agent", "Location", "AGENT_NAMES", "VENDOR_NAME", "parse_schedule",
           "WikiTable", "parse_wiki_table", "wiki_table", "wiki_places", "located"]
