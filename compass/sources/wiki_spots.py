"""Parking spots: somewhere a character stands so that tomorrow it can loot.

A spot is a node or a chest that resets once a day for each character, so a
character left standing beside one is worth a daily click and nothing else.
Which spots exist is not something any database publishes: the list comes from
Fast Farming's alt parking page, read by hand and typed in below, because that
page is bot-protected and reading it with a program is neither polite nor
reliable.  Nothing here is scraped and nothing links to it as data.

What each spot gives is not typed in.  It comes from the wiki's own facts about
that page - the items it is gathered from or contains - and what those are worth
comes from our own prices, worked out when the screen asks rather than stored,
because prices move.

Two spots are seeded.  That is not the whole of Fast Farming's page: it is what
the owner's design session checked against the wiki on 2026-09-14, and a name
nobody has checked is worse than a short list.  The rest of the list reads "not
on record yet" on the screen until its names arrive.  Fast's names are not always
the wiki's - "Large Chest of Essence" has no page at all, and the chests in Bjora
Marches are of Vigilance, Resilience and Valor - so every name here is mapped to
a page that exists or is left off with its reason.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from gw2api.provenance import new_request_id
from gw2api.settings import Settings

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows
from .wiki import DEFAULT_WIKI_API
from .wiki_events import MAX_LEAD, flatten

FILENAME = "spots.jsonl"

#: What a spot gives per character per day, unless its own page says otherwise.
ONCE_A_DAY = "once a day per character"

#: A spot whose page nobody has read yet.
NOT_ON_RECORD = "not on record yet"


@dataclass(frozen=True)
class Seed:
    """One name off Fast Farming's page, mapped to something real.

    ``page`` empty means the name could not be mapped to a wiki page, and the
    spot is left off the list rather than guessed at.
    """

    what: str
    page: str = ""
    map_name: str = ""
    area: str = ""
    #: The waypoint the page names, when it names one.
    waypoint_name: str = ""
    #: Where it stands on the map, when no waypoint is named: the nearest one is
    #: then worked out from the map data, exactly as a vendor's is.
    x: float | None = None
    y: float | None = None
    how_often: str = ONCE_A_DAY
    needs: str = ""
    note: str = ""
    why_not: str = ""


#: Read by hand on 2026-09-14 and checked against the wiki page named beside
#: each one.  Every figure here is on that page; nothing is remembered.
SEEDS: tuple[Seed, ...] = (
    Seed(what="Rich Orichalcum Vein", page="Rich Orichalcum Vein",
         map_name="Crystal Oasis", area="Amnoon Southern Outskirts",
         waypoint_name="Amnoon Waypoint",
         note="three hits, and a hit has a chance of a second ore; guaranteed veins in Crystal "
              "Oasis at Amnoon Southern Outskirts, Diviner's Passage and Glint's Legacy"),
    #: Neither the chest's page nor the shrine's names a waypoint, so the shrine's
    #: own coordinates are used and the nearest waypoint comes off the map data -
    #: the same rule every vendor's waypoint is found by.
    Seed(what="Large Chest of Vigilance", page="Large Chest of Vigilance",
         map_name="Bjora Marches", area="Shrine of the Vigilant Eagle",
         x=56762.4, y=18778.42,
         needs="Essence of Valor, tier 2",
         note="also at Asgeir's Legacy after Storms of Winter, and at the Den of Whispers "
              "after Drakkar"),
    #: On Fast Farming's page and not on the wiki's: there is no such chest.
    #: Left off rather than pointed at the wrong one.
    Seed(what="Large Chest of Essence",
         why_not="no wiki page: the chests in Bjora Marches are of Vigilance, Resilience and Valor"),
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
    how_often: str = ONCE_A_DAY
    needs: str = ""
    note: str = ""
    #: What the wiki says it gives, by item name, with the id where the item
    #: data knows one.
    gives: list[dict[str, Any]] = field(default_factory=list)

    @property
    def where(self) -> str:
        """"Crystal Oasis, Amnoon Southern Outskirts"."""
        return ", ".join(p for p in (self.map_name, self.area) if p)

    def to_dict(self) -> dict[str, Any]:
        return {"what": self.what, "page": self.page, "map": self.map_name, "area": self.area,
                "waypoint_name": self.waypoint_name, "waypoint": self.waypoint,
                "how_often": self.how_often, "needs": self.needs, "note": self.note,
                "gives": list(self.gives)}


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
                               how_often=str(row.get("how_often") or ONCE_A_DAY),
                               needs=str(row.get("needs") or ""), note=str(row.get("note") or ""),
                               gives=list(row.get("gives") or ()))
    except (OSError, ValueError):
        return {}
    return found


def gives_of(page: str, requirements: Any, items: Mapping[int, Any] | None = None) -> list[dict[str, Any]]:
    """What the wiki says this page gives: its gathered and contained items.

    The facts are filed under the item they name, with the source beside them,
    so they are found by walking the facts once rather than by asking the wiki
    again.  Names are kept as the wiki writes them, with the item id where our
    own item data knows one, so a price can be looked up later.
    """
    if requirements is None or not page:
        return []
    by_name: dict[str, int] = {}
    for item_id, item in (items or {}).items():
        name = str(getattr(item, "name", "") or "")
        if name and name not in by_name:
            by_name[name] = int(item_id)
    seen: dict[str, dict[str, Any]] = {}
    for facts in getattr(requirements, "by_page", {}).values():
        for fact in facts:
            if fact.property not in ("Gathered item", "Contains item"):
                continue
            if str(fact.source_page or "").split("#", 1)[0] != page:
                continue
            name = str(fact.page or "")
            if not name or name in seen:
                continue
            seen[name] = {"item": name, "item_id": by_name.get(name),
                          "how": "gathered" if fact.property == "Gathered item" else "contained"}
    return [seen[name] for name in sorted(seen)]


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

    def lead_of(self, page: str, settings: Settings) -> str:
        http, api = self._api(settings)
        got = http.get_json(f"{api}?action=parse&page={page.replace(' ', '%20')}"
                            f"&prop=wikitext&section=0&format=json&formatversion=2")
        found = ((got or {}).get("parse") or {}).get("wikitext") or ""
        if isinstance(found, Mapping):
            found = found.get("*") or ""
        return str(found)[:MAX_LEAD]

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
                lead = self.lead_of(seed.page, settings)
            except Exception as exc:                 # noqa: BLE001 - one page failing is the pull failing
                raise RefreshError(f"wiki spots: '{seed.page}' failed ({exc})") from exc
            if not lead.strip():
                raise RefreshError(f"wiki spots: '{seed.page}' has no page on the wiki")
            found = places.find_named(seed.waypoint_name) if seed.waypoint_name else None
            if found is None and seed.x is not None and seed.y is not None:
                where = places.resolve_map([seed.area, seed.map_name], seed.x, seed.y)
                near = (places.nearest(seed.x, seed.y, kind="waypoint", map_info=where)
                        if where is not None else None)
                found = near[0] if near else None
            rows.append({
                "what": seed.what, "page": seed.page, "map": seed.map_name, "area": seed.area,
                "waypoint_name": seed.waypoint_name or (found.name if found is not None else ""),
                "waypoint": found.chat_link if found is not None else "",
                "how_often": seed.how_often, "needs": seed.needs, "note": seed.note,
                "gives": gives_of(seed.page, requirements, items),
                "lead": flatten(lead)[:MAX_LEAD],
            })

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
        tmp.replace(target)
        return Fetched(path=target, origin=f"{api} parse", upstream_version=f"{len(rows):,} spots")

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
        for row in read_rows(path):
            if not row.get("what"):
                continue
            spots += 1
            if row.get("waypoint"):
                with_a_waypoint += 1
            gives += len(row.get("gives") or ())
        result.counts = {"spots": spots, "with_a_waypoint": with_a_waypoint, "gives": gives}
        return result


__all__ = ["WikiSpotsSource", "Spot", "Seed", "SEEDS", "load", "gives_of", "unmapped",
           "FILENAME", "ONCE_A_DAY", "NOT_ON_RECORD"]
