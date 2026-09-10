"""The Pact Supply Network Agents from gw2.app (``gw2app-psna``): one call,
``GET https://gw2.app/api/v1/daily-psna?lang=en``, returning today's rotation
day, the location schedule for every rotation day (agent, region, point of
interest with map, coordinates and chat link) and the recipe pool as item
ids.  Fetched weekly and cached like the Estreya schedule; **curated**.  No
live source exists for the recipe each agent actually sells today, so
nothing is pulled daily: the pool and the schedule are all that is recorded.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from gw2api.settings import Settings

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation

DEFAULT_GW2APP_PSNA_URL = "https://gw2.app/api/v1/daily-psna?lang=en"
AGENT_KEYS = ("mehem", "fox", "yana", "derwena", "despina", "verma")


class Gw2AppPsnaSource(ReferenceSource):
    name = "gw2app-psna"
    kind = "http"
    group = "web"
    confidence = "curated"
    description = "the Pact Supply Network Agents' seven-day location schedule and recipe pool (gw2.app)"
    live_filename = "daily-psna.json"
    default_url = DEFAULT_GW2APP_PSNA_URL
    default_cadence_days = 7
    default_auto_adopt = True
    keep_history = True

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def client(self, settings: Settings) -> HttpClient:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http

    def url_for(self, settings: Settings) -> str:
        configured = settings.reference.urls.get(self.name)
        return self.default_url if configured is None else str(configured)

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        url = self.url_for(settings)
        if not url:
            raise RefreshError(f"no URL configured for {self.name} (reference.urls)")
        client = self.client(settings)
        data = client.get_json(url)
        if not isinstance(data, dict) or "schedule" not in data or "recipe_item_ids" not in data:
            raise RefreshError(f"{url} did not answer with a schedule and a recipe pool (keys: "
                               f"{', '.join(list(data.keys())[:6]) if isinstance(data, dict) else type(data).__name__})")
        now = client.clock.now()
        document: dict[str, Any] = {
            "url": url, "fetched_at": now.isoformat(), "source": "curated", "confidence": self.confidence,
            "rotation_day_at_fetch": data.get("rotation_day"), "data": data,
        }
        staging.mkdir(parents=True, exist_ok=True)
        target = staging / self.live_filename
        target.write_text(json.dumps(document, indent=1), encoding="utf-8")
        return Fetched(path=target, origin=url,
                       upstream_version=f"{len(data.get('recipe_item_ids') or [])} recipes, rotation day {data.get('rotation_day')} on {now.date().isoformat()}")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        document = json.loads(path.read_text(encoding="utf-8"))
        data = document.get("data") if isinstance(document, dict) else None
        if not isinstance(data, dict):
            result.problems.append("expected a document with the endpoint's answer under 'data'")
            return result
        schedule = data.get("schedule") or {}
        pool = data.get("recipe_item_ids") or []
        days = {str(k): v for k, v in schedule.items()} if isinstance(schedule, dict) else {}
        agents = min((len(v) for v in days.values()), default=0)
        result.counts = {"rotation_days": len(days), "agents": agents, "recipes": len(pool)}
        if len(days) != 7:
            result.problems.append(f"the schedule has {len(days)} rotation days, not 7")
        if agents < 6:
            result.problems.append(f"a rotation day lists {agents} agents, not 6")
        if len(pool) < 50:
            result.problems.append(f"the recipe pool has {len(pool)} recipes; at least 50 expected")
        if document.get("rotation_day_at_fetch") is None:
            result.problems.append("no rotation day in the answer")
        return result

    def content_hash(self, path: Path) -> str:
        document = json.loads(path.read_text(encoding="utf-8"))
        data = document.get("data") or {}
        slim = {"schedule": {str(k): [(e.get("vendor"), (e.get("location") or {}).get("id")) for e in v]
                             for k, v in (data.get("schedule") or {}).items()},
                "recipes": sorted(int(i) for i in data.get("recipe_item_ids") or [] if isinstance(i, int))}
        return f"sha256:{hashlib.sha256(json.dumps(slim, sort_keys=True).encode()).hexdigest()}"


__all__ = ["Gw2AppPsnaSource", "DEFAULT_GW2APP_PSNA_URL", "AGENT_KEYS"]
