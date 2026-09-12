"""gw2efficiency's commerce blacklist (spec §3.8): items the trading post API
lists that are not actually tradable.  Without it, phantom valuations.

Published as the npm package ``@gw2efficiency/game-data``.  The registry
tells us the current version and where its tarball is; inside, the list is a
small JavaScript file of ``{ id, name }`` pairs.  Pinned: ``cadence 0`` and
``auto_adopt`` off, so a new version is fetched only on ``--force`` and then
held for review - their README warns of breaking changes before 1.0.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
from pathlib import Path
from typing import Any

from gw2api.settings import Settings

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation

DEFAULT_REGISTRY_URL = "https://registry.npmjs.org/@gw2efficiency/game-data/latest"
BLACKLIST_MEMBER = "package/commerce/blacklist/index.js"
_ENTRY = re.compile(r"\{\s*id:\s*(\d+)\s*,\s*name:\s*(['\"])((?:\\.|(?!\2).)*)\2\s*\}")


def parse_blacklist_js(text: str) -> list[dict[str, Any]]:
    """``{ id: 21319, name: 'Deer Reward Chest' }`` pairs out of the module source."""
    return [{"id": int(m.group(1)), "name": m.group(3).replace("\\'", "'")} for m in _ENTRY.finditer(text)]


class CommerceBlacklistSource(ReferenceSource):
    name = "gw2efficiency-blacklist"
    kind = "http"
    group = "web"
    confidence = "curated"
    description = "items on the trading post that are not really tradable (gw2efficiency game-data)"
    live_filename = "commerce-blacklist.json"
    default_url = DEFAULT_REGISTRY_URL
    #: The published package version is checked weekly.  It used to be pinned
    #: for ever (cadence 0), which under automation would mean never.
    default_cadence_days = 7
    default_auto_adopt = True
    floor = 20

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
        http = self.client(settings)
        metadata = http.get_json(url)
        version = str(metadata.get("version") or "")
        tarball = ((metadata.get("dist") or {}).get("tarball")) if isinstance(metadata, dict) else None
        if not version or not tarball:
            raise RefreshError(f"{url} did not describe a package version and tarball")
        archive = http.get(tarball).body
        try:
            with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
                member = tar.extractfile(BLACKLIST_MEMBER)
                if member is None:
                    raise RefreshError(f"{tarball} has no {BLACKLIST_MEMBER}; the package layout changed")
                source = member.read().decode("utf-8")
        except tarfile.TarError as exc:
            raise RefreshError(f"{tarball} is not a readable package archive: {exc}") from exc
        items = parse_blacklist_js(source)
        now = http.clock.now().isoformat()
        document = {
            "package": "@gw2efficiency/game-data",
            "version": version,
            "tarball": tarball,
            "fetched_at": now,
            "source": "gw2efficiency",
            "confidence": self.confidence,
            "items": items,
        }
        target = staging / self.live_filename
        staging.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document, indent=1), encoding="utf-8")
        return Fetched(path=target, origin=tarball, upstream_version=version)

    def validate(self, path: Path) -> Validation:
        result = Validation()
        document = json.loads(path.read_text(encoding="utf-8"))
        items = document.get("items") if isinstance(document, dict) else None
        if not isinstance(items, list):
            result.problems.append("expected a document with an 'items' list")
            return result
        result.counts = {"items": len(items)}
        result.version = document.get("version")
        if len(items) < self.floor:
            result.problems.append(f"only {len(items)} blacklisted items; at least {self.floor} expected")
        if any("id" not in i for i in items):
            result.problems.append("some entries have no item id")
        return result

    def content_hash(self, path: Path) -> str:
        digest = hashlib.sha256()
        for item_id, name in sorted(_items(path).items()):
            digest.update(f"{item_id}\x00{name}\n".encode())
        return f"sha256:{digest.hexdigest()}"

    def diff(self, old: Path, new: Path) -> list[str]:
        before, after = _items(old), _items(new)
        lines = []
        added = sorted(set(after) - set(before))
        removed = sorted(set(before) - set(after))
        if added:
            lines.append(f"items added: {len(added)} (e.g. {', '.join(after[i] for i in added[:5])})")
        if removed:
            lines.append(f"items removed: {len(removed)} (e.g. {', '.join(before[i] for i in removed[:5])})")
        return lines


def _items(path: Path) -> dict[int, str]:
    document = json.loads(path.read_text(encoding="utf-8"))
    return {int(i["id"]): str(i.get("name", "")) for i in document.get("items", []) if "id" in i}


__all__ = ["CommerceBlacklistSource", "parse_blacklist_js", "DEFAULT_REGISTRY_URL", "BLACKLIST_MEMBER"]
