"""The legendary list, as a cross-check that the walk covers every one of them.

gw2efficiency publishes a hand-maintained list of every legendary in the game -
id, type, skin, generation, precursor and where it comes from - under the MIT
licence.  It is loaded once, with its fetch date, and refreshed only when the
owner asks: no timer runs it.

It is not used to plan anything.  Its one job is to answer a question the walk
cannot answer about itself: did the goal list actually cover every legendary of
every kind?  A legendary in this list that the walk never visited is a defect in
the walk, not a gap in the data.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from gw2api.provenance import new_request_id
from gw2api.settings import Settings

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows

SOURCE_URL = "https://raw.githubusercontent.com/gw2efficiency/static-data/master/src/legendaries.js"

#: ``{id: 30698, name: 'The Bifrost', type: 'weapon', ...}`` - a JavaScript object
#: literal with unquoted keys and single-quoted strings, so it is read field by
#: field rather than pretended to be JSON.
ENTRY = re.compile(r"\{([^{}]*)\}")
FIELD = re.compile(r"(\w+)\s*:\s*(?:'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"|([\-\d]+)|(null|true|false))")


def parse_legendaries(text: str) -> list[dict[str, Any]]:
    """Every entry in the published list, as plain rows."""
    rows: list[dict[str, Any]] = []
    for block in ENTRY.finditer(text):
        entry: dict[str, Any] = {}
        for field in FIELD.finditer(block.group(1)):
            key = field.group(1)
            single, double, number, literal = field.group(2), field.group(3), field.group(4), field.group(5)
            if single is not None:
                entry[key] = single.replace("\\'", "'")
            elif double is not None:
                entry[key] = double.replace('\\"', '"')
            elif number is not None:
                entry[key] = int(number)
            else:
                entry[key] = {"null": None, "true": True, "false": False}[literal]
        if entry.get("id") is not None and entry.get("name"):
            rows.append(entry)
    return rows


class Gw2EfficiencyLegendariesSource(ReferenceSource):
    """The published legendary list, for checking the walk's goal list against."""

    name = "gw2efficiency-legendaries"
    kind = "web"
    group = "web"
    confidence = "curated"
    description = "every legendary with its type, generation and precursor (gw2efficiency static data, MIT)"
    live_filename = "legendaries.jsonl"
    #: Loaded once and refreshed by hand.  Nothing here runs on a timer.
    #: A list of legendaries: a new one arrives with a game update, so this
    #: follows the build as well as a weekly clock.  Not named in the owner's
    #: clock list of 2026-09-12; left at ten years it would never move again,
    #: and Tuesday's patch adds a legendary.
    default_cadence_days = 7
    default_auto_adopt = True
    refresh_on_game_build = True
    floor = 100

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def client(self, settings: Settings) -> HttpClient:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        http = self.client(settings)
        staging.mkdir(parents=True, exist_ok=True)
        try:
            response = http.get(SOURCE_URL)
        except Exception as exc:  # noqa: BLE001 - the pipeline records it
            raise RefreshError(f"could not download the legendary list: {exc}") from exc
        rows = parse_legendaries(response.text)
        if not rows:
            raise RefreshError("the legendary list downloaded but nothing could be read out of it")
        observed = http.clock.now().isoformat()
        request_id = new_request_id()
        target = staging / self.live_filename
        header = {HEADER_KEY: {
            "endpoint": SOURCE_URL, "api_url": SOURCE_URL, "fetched_at": observed,
            "request_id": request_id, "requested": 1, "returned": len(rows),
            "missing_ids": [], "invalid_ids": [], "licence": "MIT (gw2efficiency/static-data)",
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in rows:
                # The list has its own "source" column (PvE, PvP, WvW); the provenance
                # goes under its own name rather than over the top of it.
                out.write(json.dumps({**row, "pulled_at": observed, "request_id": request_id,
                                      "dataset": "gw2efficiency", "confidence": self.confidence}) + "\n")
        tmp.replace(target)
        return Fetched(path=target, origin=SOURCE_URL, upstream_version=f"{len(rows)} legendaries")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        rows = [r for r in read_rows(path) if r.get("id") is not None]
        kinds: dict[str, int] = {}
        for row in rows:
            kinds[str(row.get("type"))] = kinds.get(str(row.get("type")), 0) + 1
        result.counts = {"legendaries": len(rows), **{f"{k}s": n for k, n in sorted(kinds.items())}}
        if len(rows) < self.floor:
            result.problems.append(f"only {len(rows)} legendaries; at least {self.floor} expected")
        return result

    def content_hash(self, path: Path) -> str:
        digest = hashlib.sha256()
        for row in sorted(read_rows(path), key=lambda r: str(r.get("id"))):
            digest.update(f"{row.get('id')}\x00{row.get('name')}\n".encode())
        return f"sha256:{digest.hexdigest()}"

    def diff(self, old: Path, new: Path) -> list[str]:
        def names(path: Path) -> set[str]:
            return {str(r.get("name")) for r in read_rows(path) if r.get("id") is not None}
        before, after = names(old), names(new)
        lines = []
        if after - before:
            lines.append(f"added: {', '.join(sorted(after - before)[:8])}")
        if before - after:
            lines.append(f"gone: {', '.join(sorted(before - after)[:8])}")
        return lines or ["the legendary list is unchanged"]


def load_legendaries(reference_dir: str | Path) -> list[dict[str, Any]]:
    """The published list as rows, or nothing when it has not been loaded."""
    path = Path(reference_dir) / "gw2efficiency-legendaries" / "legendaries.jsonl"
    return [r for r in read_rows(path) if r.get("id") is not None] if path.is_file() else []


__all__ = ["Gw2EfficiencyLegendariesSource", "parse_legendaries", "load_legendaries", "SOURCE_URL"]
