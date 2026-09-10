"""The Pact Supply Network Agents as data (from ``gw2app-psna``): six agents, a
seven-day location schedule with waypoints, and the recipe pool as item ids.

Rules (the owner's, 2026-09-10): one item per agent per day; the recipe each
agent sells is drawn at random from the pool daily, one per agent, six
agents, and no source exists for today's draw, so a recipe route is valued at
its expected availability; the locations rotate at 08:00 UTC.  The rotation
day for any date is counted from the day the schedule was fetched, anchored
on the rotation day the endpoint reported then.
"""

from __future__ import annotations

import datetime as _dt
import json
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

    @property
    def loaded(self) -> bool:
        return bool(self.agents) or bool(self.pool_ids)

    def rotation_day_on(self, when: _dt.datetime | None = None) -> int | None:
        """The rotation day for ``when``: counted from the fetch, day boundary 08:00 UTC."""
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
        path = Path(reference_dir) / "gw2app-psna" / "daily-psna.json"
        data = cls()
        if not path.is_file():
            return data
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return data
        payload = document.get("data") if isinstance(document, dict) else None
        if not isinstance(payload, dict):
            return data
        data.agents = tuple(parse_schedule(payload.get("schedule") or {}))
        data.pool_ids = tuple(int(i) for i in payload.get("recipe_item_ids") or [] if isinstance(i, int))
        rotation = document.get("rotation_day_at_fetch", payload.get("rotation_day"))
        data.rotation_day_at_fetch = int(rotation) if rotation is not None else None
        data.fetched_at = parse_time(document.get("fetched_at"))
        data.source = f"gw2.app ({str(document.get('fetched_at') or '')[:10]})"
        return data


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


__all__ = ["PactSupply", "Agent", "Location", "AGENT_NAMES", "VENDOR_NAME", "parse_schedule"]
