"""The Guild Wars 2 wiki, through the MediaWiki API - never by scraping pages.

Three things come from here (spec §3.5, §3.7):

* ``Category:Drop rates`` - 1,150-odd community research pages on what
  containers give.  **Estimated**, always: sample sizes vary and some pages
  are thin.  The wikitext is stored as delivered so the rates *and* the
  sample sizes behind them can be parsed when the conversion graph needs
  them - record raw, interpret at read time.
* ``Category:Salvage rates`` - the same for salvage.
* ``Gem Store/data`` - the wiki's structured list of what the gem store sells
  right now: one ``{{Gem store entry}}`` per item with price, availability and
  section.  Read daily; every adopted version is kept, because the useful
  part is the *change* (new / returned / price change / removed).

Politeness: one request per second, 50 pages per content request, and a
resumable walk so an interrupted pull continues rather than restarting.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence
from urllib.parse import urlencode

from gw2api.provenance import new_request_id
from gw2api.settings import Settings
from gw2api.storage import write_json_atomically, replace_patiently

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows

DEFAULT_WIKI_API = "https://wiki.guildwars2.com/api.php"
PROGRESS_FILENAME = "progress.json"
CONTENT_BATCH = 50
#: Titles go in the query string; the wiki refuses very long addresses.  Fifty
#: strongbox titles with quotes and apostrophes blew past its limit, so batches
#: are sized by encoded length as well as by count.
MAX_TITLES_CHARS = 1200


def title_batches(titles: Sequence[str], *, max_titles: int = CONTENT_BATCH,
                  max_chars: int = MAX_TITLES_CHARS) -> Iterator[list[str]]:
    """Split titles into request-sized groups by count and by encoded length."""
    batch: list[str] = []
    length = 0
    for title in titles:
        cost = len(urlencode({"t": title})) + 3          # roughly what it adds to the address
        if batch and (len(batch) >= max_titles or length + cost > max_chars):
            yield batch
            batch, length = [], 0
        batch.append(title)
        length += cost
    if batch:
        yield batch


class WikiClient:
    """The two MediaWiki calls the reference store needs."""

    def __init__(self, http: HttpClient, api_url: str = DEFAULT_WIKI_API) -> None:
        self.http = http
        self.api_url = api_url

    def _query(self, **params: Any) -> dict[str, Any]:
        params.update(action="query", format="json", formatversion="2")
        url = f"{self.api_url}?{urlencode(params)}"
        data = self.http.get_json(url)
        if not isinstance(data, dict):
            raise RefreshError(f"the wiki API returned something that is not a JSON object for {url}")
        if "error" in data:
            info = data["error"].get("info") if isinstance(data["error"], dict) else data["error"]
            raise RefreshError(f"the wiki API refused the request: {info}")
        return data

    def category_members(self, category: str) -> list[dict[str, Any]]:
        """Every page in ``category`` (pages only, not subcategories), paginated."""
        members: list[dict[str, Any]] = []
        continuation: dict[str, Any] = {}
        while True:
            data = self._query(list="categorymembers", cmtitle=category, cmlimit="500",
                               cmtype="page", cmprop="ids|title", **continuation)
            members.extend(data.get("query", {}).get("categorymembers", []) or [])
            continuation = data.get("continue") or {}
            if not continuation:
                break
        seen: set[int] = set()
        unique = []
        for member in members:
            if member.get("pageid") in seen:
                continue
            seen.add(member.get("pageid"))
            unique.append(member)
        return unique

    def page_contents(self, titles: Sequence[str]) -> dict[str, dict[str, Any] | None]:
        """Latest revision text for up to 50 titles.  ``None`` for a missing page."""
        if len(titles) > CONTENT_BATCH:
            raise ValueError(f"at most {CONTENT_BATCH} titles per request")
        data = self._query(prop="revisions", rvprop="content|ids|timestamp", rvslots="main",
                           titles="|".join(titles))
        normalised = {n["to"]: n["from"] for n in data.get("query", {}).get("normalized", []) or []}
        out: dict[str, dict[str, Any] | None] = {t: None for t in titles}
        for page in data.get("query", {}).get("pages", []) or []:
            title = page.get("title", "")
            key = normalised.get(title, title)
            if key not in out:
                key = title
            if page.get("missing") or not page.get("revisions"):
                out[key] = None
                continue
            revision = page["revisions"][0]
            out[key] = {
                "pageid": page.get("pageid"),
                "title": title,
                "revid": revision.get("revid"),
                "timestamp": revision.get("timestamp"),
                "wikitext": (revision.get("slots") or {}).get("main", {}).get("content", ""),
            }
        return out


def _stamp(row: dict[str, Any], *, request_id: str, observed_at: str, api_url: str,
           confidence: str) -> dict[str, Any]:
    row.update(observed_at=observed_at, game_build=None, schema_version=None, source="wiki",
               confidence=confidence, request_id=request_id, endpoint=api_url)
    return row


class WikiCategorySource(ReferenceSource):
    """Every page of one wiki category, as raw wikitext with provenance."""

    kind = "wiki"
    group = "web"
    confidence = "estimated"
    default_cadence_days = 30
    default_auto_adopt = True
    category: str = ""
    floor: int = 0

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def wiki(self, settings: Settings) -> WikiClient:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return WikiClient(self.http, settings.reference.wiki_api_url)

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        wiki = self.wiki(settings)
        staging.mkdir(parents=True, exist_ok=True)
        members = wiki.category_members(self.category)
        titles = sorted({str(m.get("title")) for m in members if m.get("title")})
        fingerprint = hashlib.sha256("\n".join(titles).encode()).hexdigest()[:20]
        part = staging / (self.live_filename + ".part")
        progress_path = staging / PROGRESS_FILENAME

        progress = _load_json(progress_path)
        if progress and progress.get("fingerprint") == fingerprint and part.is_file():
            resumed = True
        else:
            resumed = False
            progress = {"fingerprint": fingerprint, "request_id": new_request_id(), "done": [],
                        "missing": [], "requests_made": 0}
            part.write_text("", encoding="utf-8")
        done = set(progress["done"])
        request_id = progress["request_id"]
        remaining = [t for t in titles if t not in done]

        for batch in title_batches(remaining):
            try:
                contents = wiki.page_contents(batch)
            except Exception as exc:  # noqa: BLE001 - save progress, then let the pipeline record it
                write_json_atomically(progress_path, progress)
                raise RefreshError(
                    f"{self.category}: fetching pages {len(done) + 1}-{len(done) + len(batch)} of {len(titles)} "
                    f"failed ({exc}); {len(done)} saved, the next run resumes from there"
                ) from exc
            observed = self.http.clock.now().isoformat()  # type: ignore[union-attr]
            with part.open("a", encoding="utf-8") as out:
                for title in batch:
                    page = contents.get(title)
                    if page is None:
                        progress["missing"].append(title)
                        continue
                    out.write(json.dumps(_stamp(page, request_id=request_id, observed_at=observed,
                                                api_url=settings.reference.wiki_api_url,
                                                confidence=self.confidence)) + "\n")
            progress["done"].extend(batch)
            progress["requests_made"] += 1
            done.update(batch)
            write_json_atomically(progress_path, progress)

        target = staging / self.live_filename
        header = {HEADER_KEY: {
            "endpoint": self.category, "api_url": settings.reference.wiki_api_url,
            "fetched_at": self.http.clock.now().isoformat(),  # type: ignore[union-attr]
            "request_id": request_id, "requested": len(titles),
            "returned": len(titles) - len(progress["missing"]),
            "missing_ids": list(progress["missing"]), "invalid_ids": [],
            "requests_made": progress["requests_made"] + 1, "resumed": resumed,
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            out.write(part.read_text(encoding="utf-8"))
        replace_patiently(tmp, target)
        part.unlink(missing_ok=True)
        progress_path.unlink(missing_ok=True)
        latest = max((r.get("timestamp") or "" for r in read_rows(target)), default="")
        return Fetched(path=target, origin=f"{settings.reference.wiki_api_url} {self.category}",
                       upstream_version=f"latest edit {latest[:10]}" if latest else None)

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            header = read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        pages = 0
        empty = 0
        for row in read_rows(path):
            pages += 1
            if not row.get("wikitext"):
                empty += 1
        result.counts = {"pages": pages, "missing": len(header.get("missing_ids") or []), "empty": empty}
        if pages < self.floor:
            result.problems.append(f"only {pages} pages; at least {self.floor} expected")
        return result

    def content_hash(self, path: Path) -> str:
        digest = hashlib.sha256()
        for title, revid in sorted(_revisions(path).items()):
            digest.update(f"{title}\x00{revid}\n".encode())
        return f"sha256:{digest.hexdigest()}"

    def diff(self, old: Path, new: Path) -> list[str]:
        before, after = _revisions(old), _revisions(new)
        added = sorted(set(after) - set(before))
        removed = sorted(set(before) - set(after))
        changed = sorted(t for t in before if t in after and before[t] != after[t])
        lines = []
        if added:
            lines.append(f"pages added: {len(added)} (e.g. {', '.join(added[:5])})")
        if removed:
            lines.append(f"pages removed: {len(removed)} (e.g. {', '.join(removed[:5])})")
        if changed:
            lines.append(f"pages edited: {len(changed)} (e.g. {', '.join(changed[:5])})")
        return lines


class DropRatesSource(WikiCategorySource):
    name = "wiki-drop-rates"
    description = "community drop-rate research for containers and loot bags (GW2 Wiki)"
    live_filename = "drop-rates.jsonl"
    category = "Category:Drop rates"
    floor = 500


class SalvageRatesSource(WikiCategorySource):
    name = "wiki-salvage-rates"
    description = "community salvage-rate research (GW2 Wiki)"
    live_filename = "salvage-rates.jsonl"
    category = "Category:Salvage rates"
    floor = 15


# --------------------------------------------------------------------------- #
# Gem store                                                                   #
# --------------------------------------------------------------------------- #

_ENTRY_START = re.compile(r"\{\{\s*Gem store entry\b", re.IGNORECASE)


def parse_gem_store_entries(wikitext: str) -> list[dict[str, str]]:
    """Every ``{{Gem store entry |item=... |cost=... }}`` block, as a dict of its fields."""
    entries: list[dict[str, str]] = []
    for match in _ENTRY_START.finditer(wikitext):
        depth = 0
        i = match.start()
        end = None
        while i < len(wikitext) - 1:
            pair = wikitext[i:i + 2]
            if pair == "{{":
                depth += 1
                i += 2
                continue
            if pair == "}}":
                depth -= 1
                i += 2
                if depth == 0:
                    end = i
                    break
                continue
            i += 1
        if end is None:
            break
        body = wikitext[match.end():end - 2]
        fields: dict[str, str] = {}
        for part in _split_fields(body):
            if "=" not in part:
                continue
            key, value = part.split("=", 1)
            fields[key.strip().lower()] = value.strip()
        if fields.get("item"):
            entries.append(fields)
    return entries


def _split_fields(body: str) -> Iterator[str]:
    """Split on ``|`` at template depth zero (links like ``[[a|b]]`` stay whole)."""
    depth_t = depth_l = 0
    current: list[str] = []
    i = 0
    while i < len(body):
        pair = body[i:i + 2]
        if pair == "{{":
            depth_t += 1; current.append(pair); i += 2; continue
        if pair == "}}":
            depth_t -= 1; current.append(pair); i += 2; continue
        if pair == "[[":
            depth_l += 1; current.append(pair); i += 2; continue
        if pair == "]]":
            depth_l -= 1; current.append(pair); i += 2; continue
        ch = body[i]
        if ch == "|" and depth_t == 0 and depth_l == 0:
            yield "".join(current)
            current = []
        else:
            current.append(ch)
        i += 1
    yield "".join(current)


def _entry_key(entry: Mapping[str, str]) -> str:
    return f"{entry.get('item', '')}|{entry.get('section', '')}|{entry.get('subsection', '')}"


class GemStoreSource(ReferenceSource):
    name = "gemstore"
    kind = "wiki"
    group = "web"
    confidence = "curated"
    description = "what the gem store sells right now, with prices and availability (GW2 Wiki 'Gem Store/data')"
    live_filename = "gemstore.json"
    default_cadence_days = 1
    default_auto_adopt = True
    keep_history = True
    page_title = "Gem Store/data"
    floor = 50

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def wiki(self, settings: Settings) -> WikiClient:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return WikiClient(self.http, settings.reference.wiki_api_url)

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        wiki = self.wiki(settings)
        page = wiki.page_contents([self.page_title]).get(self.page_title)
        if page is None:
            raise RefreshError(f"the wiki page '{self.page_title}' does not exist (renamed?)")
        entries = parse_gem_store_entries(page["wikitext"])
        request_id = new_request_id()
        now = self.http.clock.now().isoformat()  # type: ignore[union-attr]
        document = {
            HEADER_KEY: {
                "endpoint": self.page_title, "api_url": settings.reference.wiki_api_url,
                "fetched_at": now, "request_id": request_id,
                "pageid": page["pageid"], "revid": page["revid"], "page_timestamp": page["timestamp"],
            },
            "entries": [
                _stamp(dict(e), request_id=request_id, observed_at=now,
                       api_url=settings.reference.wiki_api_url, confidence=self.confidence)
                for e in entries
            ],
            "wikitext": page["wikitext"],
        }
        target = staging / self.live_filename
        staging.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document, indent=1), encoding="utf-8")
        return Fetched(path=target, origin=f"{settings.reference.wiki_api_url} {self.page_title}",
                       upstream_version=f"revision {page['revid']} ({str(page['timestamp'])[:10]})")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        document = json.loads(path.read_text(encoding="utf-8"))
        entries = document.get("entries") if isinstance(document, dict) else None
        if not isinstance(entries, list):
            result.problems.append("expected a document with an 'entries' list")
            return result
        available = sum(1 for e in entries if str(e.get("availability", "")).lower() == "available")
        result.counts = {"entries": len(entries), "available": available,
                         "sections": len({e.get("section") for e in entries})}
        if len(entries) < self.floor:
            result.problems.append(f"only {len(entries)} entries; at least {self.floor} expected")
        return result

    def content_hash(self, path: Path) -> str:
        digest = hashlib.sha256()
        for key, canonical in sorted(_gem_entries(path).items()):
            digest.update(f"{key}\x00{canonical}\n".encode())
        return f"sha256:{digest.hexdigest()}"

    def after_adopt(self, store: Any, live: Path, previous: Path | None,
                    now: Any) -> None:
        """Write down what moved between the copy that was in use and this one.

        The list itself only ever says what is on sale today, so "new", "back
        after a while" and "gone" are questions only two copies can answer.
        """
        from ..gemstore import note_adoption

        note_adoption(store.settings.storage.state_directory, store.settings.reference.directory,
                      live=live, previous=previous, at=now.isoformat())

    def diff(self, old: Path, new: Path) -> list[str]:
        """The change feed: new, removed, price changes, availability changes."""
        before, after = _gem_entries_raw(old), _gem_entries_raw(new)
        lines = []
        for key in sorted(set(after) - set(before)):
            e = after[key]
            lines.append(f"new: {e.get('item')} ({e.get('cost', '?')} gems, {e.get('availability', '?')})")
        for key in sorted(set(before) - set(after)):
            lines.append(f"removed: {before[key].get('item')}")
        for key in sorted(set(before) & set(after)):
            a, b = before[key], after[key]
            if a.get("cost") != b.get("cost"):
                lines.append(f"price change: {b.get('item')} {a.get('cost', '?')} -> {b.get('cost', '?')} gems")
            if a.get("availability") != b.get("availability"):
                lines.append(f"availability: {b.get('item')} {a.get('availability', '?')} -> {b.get('availability', '?')}")
        return lines


def _gem_entries_raw(path: Path) -> dict[str, dict[str, Any]]:  # noqa: E302
    document = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    for entry in document.get("entries", []):
        payload = {k: v for k, v in entry.items()
                   if k not in ("observed_at", "game_build", "schema_version", "source", "confidence",
                                "request_id", "endpoint")}
        out[_entry_key(payload)] = payload
    return out


def _gem_entries(path: Path) -> dict[str, str]:
    return {k: json.dumps(v, sort_keys=True, separators=(",", ":")) for k, v in _gem_entries_raw(path).items()}


def _revisions(path: Path) -> dict[str, Any]:
    return {str(row.get("title")): row.get("revid") for row in read_rows(path)}


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


__all__ = [
    "WikiClient", "WikiCategorySource", "DropRatesSource", "SalvageRatesSource",
    "GemStoreSource", "parse_gem_store_entries", "DEFAULT_WIKI_API",
]
