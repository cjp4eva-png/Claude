"""What needs what, from the wiki's own structured facts.

A plan is only as good as its knowledge of what needs what, so this is loaded in
bulk up front and never fetched while a plan is being worked out.

The wiki runs Semantic MediaWiki, which means the requirement fields are real
queryable facts rather than prose to be scraped: ``[[Has requirement::+]]`` asks
for every page that has one.  That is the interface used here, through the same
``api.php`` the drop-rate pages come through, one request a second, paginated
and resumable.

Each fact is stored as one row - the page it came from, the property, the value,
and when it was pulled - so a plan can always say where a requirement came from
and how old it is.  Values are stored as delivered: a value that names another
page keeps that page's title, and free text stays free text, to be read at the
time the question is asked rather than flattened now.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterator, Mapping
from urllib.parse import urlencode

from gw2api.provenance import new_request_id
from gw2api.settings import Settings
from gw2api.storage import write_json_atomically

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows
from .wiki import DEFAULT_WIKI_API, PROGRESS_FILENAME, _load_json

#: The most one ask request returns; the wiki caps it there.
ASK_LIMIT = 500

#: The properties a plan reads, grouped by the question they answer.  Names are
#: the wiki's own, taken from its property list rather than guessed.
REQUIREMENT_PROPERTIES: dict[str, tuple[str, ...]] = {
    "requires": ("Has requirement", "Requires discipline", "Requires rating", "Requires minimum rating",
                 "Requires guild level", "Requires guild upgrade", "Has tool requirement",
                 "Has mastery requirement", "Has training hero point cost"),
    "prerequisite": ("Has prerequisite", "Has personal story choice requirement",
                     "Has personal story order requirement", "Has story chapter", "Has story step number"),
    "unlock": ("Has unlock item", "Unlocks skin", "Learned from recipe sheet", "Learned from guild upgrade"),
    "collection": ("Is part of collection", "Has achievement collection", "Is dropped during collection",
                   "Is purchasable during collection", "Has achievement objectives"),
    "acquisition": ("Has vendor", "Contained in", "Dropped by", "Gathered from", "Salvages into",
                    "Rewarded by", "Contains item in reward track", "Has recipe source"),
}
ALL_PROPERTIES: tuple[str, ...] = tuple(p for group in REQUIREMENT_PROPERTIES.values() for p in group)
PROPERTY_GROUP: dict[str, str] = {p: group for group, props in REQUIREMENT_PROPERTIES.items() for p in props}


def ask_query(prop: str, offset: int = 0) -> str:
    """One page of every subject that has ``prop``, with the value asked back."""
    return f"[[{prop}::+]]|?{prop}|limit={ASK_LIMIT}|offset={offset}"


def flatten(value: Any) -> str:
    """One value as text, keeping the page title when the value names a page."""
    if isinstance(value, Mapping):
        for key in ("fulltext", "value", "name"):
            if value.get(key):
                return str(value[key])
        return json.dumps(value, sort_keys=True)
    return str(value)


class SemanticAsk:
    """The wiki's ask endpoint, one page of results at a time."""

    def __init__(self, http: HttpClient, api_url: str = DEFAULT_WIKI_API) -> None:
        self.http = http
        self.api_url = api_url

    def page(self, prop: str, offset: int) -> tuple[dict[str, Any], int | None]:
        params = {"action": "ask", "query": ask_query(prop, offset), "format": "json", "formatversion": "2"}
        body = self.http.get_json(f"{self.api_url}?{urlencode(params)}")
        if "error" in body:
            raise RefreshError(f"the wiki refused the query for {prop}: {body['error'].get('info', body['error'])}")
        results = (body.get("query") or {}).get("results") or {}
        more = body.get("query-continue-offset")
        return results, int(more) if more is not None else None

    def facts(self, prop: str) -> Iterator[dict[str, Any]]:
        """Every (page, value) pair for one property, following the wiki's paging."""
        offset = 0
        seen_pages = 0
        while True:
            results, more = self.page(prop, offset)
            if not results:
                return
            for title, row in results.items():
                seen_pages += 1
                values = (row.get("printouts") or {}).get(prop) or []
                if not values:
                    yield {"page": title, "property": prop, "value": None}
                    continue
                for value in values:
                    yield {"page": title, "property": prop, "value": flatten(value)}
            if more is None or more <= offset:
                return
            offset = more


class WikiRequirementsSource(ReferenceSource):
    """Every requirement, prerequisite, unlock, collection and acquisition fact
    the wiki holds as a structured value."""

    name = "wiki-requirements"
    kind = "wiki"
    group = "web"
    confidence = "estimated"
    description = "what needs what: requirements, prerequisites, unlocks, collections, acquisition (GW2 Wiki)"
    live_filename = "requirements.jsonl"
    default_cadence_days = 30
    default_auto_adopt = True
    #: A sanity floor for a first load; roughly a third of what a healthy pull
    #: returns, so a truncated answer is refused without a real one ever being.
    floor = 40_000

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def ask(self, settings: Settings) -> SemanticAsk:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return SemanticAsk(self.http, settings.reference.wiki_api_url)

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        asker = self.ask(settings)
        staging.mkdir(parents=True, exist_ok=True)
        part = staging / (self.live_filename + ".part")
        progress_path = staging / PROGRESS_FILENAME
        fingerprint = hashlib.sha256("\n".join(ALL_PROPERTIES).encode()).hexdigest()[:20]

        progress = _load_json(progress_path)
        if progress and progress.get("fingerprint") == fingerprint and part.is_file():
            resumed = True
        else:
            resumed = False
            progress = {"fingerprint": fingerprint, "request_id": new_request_id(), "done": [],
                        "empty": [], "facts": 0, "requests_made": 0}
            part.write_text("", encoding="utf-8")
        done = set(progress["done"])
        request_id = progress["request_id"]

        for prop in ALL_PROPERTIES:
            if prop in done:
                continue
            observed = self.http.clock.now().isoformat()          # type: ignore[union-attr]
            count = 0
            try:
                with part.open("a", encoding="utf-8") as out:
                    for fact in asker.facts(prop):
                        out.write(json.dumps({
                            **fact,
                            "group": PROPERTY_GROUP.get(prop, "requires"),
                            "source_page": fact["page"],
                            "pulled_at": observed,
                            "api_url": settings.reference.wiki_api_url,
                            "request_id": request_id,
                            "source": "gw2_wiki",
                            "confidence": self.confidence,
                        }) + "\n")
                        count += 1
                        progress["requests_made"] += (1 if count % ASK_LIMIT == 1 else 0)
            except Exception as exc:  # noqa: BLE001 - save what is done, then let the pipeline record it
                progress["done"] = sorted(done)
                write_json_atomically(progress_path, progress)
                raise RefreshError(
                    f"wiki requirements: the query for '{prop}' failed ({exc}); "
                    f"{len(done)} of {len(ALL_PROPERTIES)} properties saved, the next run resumes from there"
                ) from exc
            if count == 0:
                progress["empty"].append(prop)
            progress["facts"] += count
            done.add(prop)
            progress["done"] = sorted(done)
            write_json_atomically(progress_path, progress)

        target = staging / self.live_filename
        header = {HEADER_KEY: {
            "endpoint": "Semantic MediaWiki ask", "api_url": settings.reference.wiki_api_url,
            "fetched_at": self.http.clock.now().isoformat(),      # type: ignore[union-attr]
            "request_id": request_id, "requested": len(ALL_PROPERTIES),
            "returned": len(ALL_PROPERTIES) - len(progress["empty"]),
            "missing_ids": list(progress["empty"]), "invalid_ids": [],
            "facts": progress["facts"], "requests_made": progress["requests_made"], "resumed": resumed,
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            out.write(part.read_text(encoding="utf-8"))
        tmp.replace(target)
        part.unlink(missing_ok=True)
        progress_path.unlink(missing_ok=True)
        return Fetched(path=target, origin=f"{settings.reference.wiki_api_url} ask",
                       upstream_version=f"{progress['facts']:,} facts")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            header = read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        facts = 0
        by_group: dict[str, int] = {}
        pages: set[str] = set()
        for row in read_rows(path):
            facts += 1
            by_group[str(row.get("group"))] = by_group.get(str(row.get("group")), 0) + 1
            pages.add(str(row.get("page")))
        result.counts = {"facts": facts, "pages": len(pages),
                         **{f"{g} facts": n for g, n in sorted(by_group.items())}}
        empty = header.get("missing_ids") or []
        if empty:
            result.notes.append(f"{len(empty)} propert(ies) returned nothing: {', '.join(str(e) for e in empty[:6])}")
        if facts < self.floor:
            result.problems.append(f"only {facts:,} facts; at least {self.floor:,} expected")
        return result

    def content_hash(self, path: Path) -> str:
        digest = hashlib.sha256()
        for row in read_rows(path):
            digest.update(f"{row.get('page')}\x00{row.get('property')}\x00{row.get('value')}\n".encode())
        return f"sha256:{digest.hexdigest()}"

    def diff(self, old: Path, new: Path) -> list[str]:
        def facts_of(path: Path) -> set[tuple[str, str, str]]:
            return {(str(r.get("page")), str(r.get("property")), str(r.get("value"))) for r in read_rows(path)}
        before, after = facts_of(old), facts_of(new)
        added, gone = after - before, before - after
        lines = []
        if added:
            lines.append(f"{len(added):,} fact(s) added")
        if gone:
            lines.append(f"{len(gone):,} fact(s) gone")
        return lines or ["no requirement facts changed"]


__all__ = ["WikiRequirementsSource", "SemanticAsk", "REQUIREMENT_PROPERTIES", "ALL_PROPERTIES",
           "PROPERTY_GROUP", "ask_query", "flatten", "ASK_LIMIT"]
