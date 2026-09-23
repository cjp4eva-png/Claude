"""Every gem store thing's own wiki page: its dated "Gem Store history" table.

The wiki's list page says what is on sale on the day somebody last edited it
(17 September, when he found it wrong).  Each thing's OWN page carries a table
of every period it was in the store:

    {{Gem Store history table row|2026-09-04|2026-09-18|20%}}
    * [[Gem Store/Anniversary Sales#2014 Anniversary Sale|Anniversary Sale (2014)]]

``<to>`` is a date, or ``live`` (still in the store, no end date: Bag Slot
Expansion "2012-08-25|live"), or empty or words on old rows.  A page can hold
FUTURE rows: Code of Creation Supply Drop Requisition carried 22-29 Sep at 15 %,
29 Sep-6 Oct at 10 % and 6-13 Oct at full price on 20 September.  The page
carries no price; its ``{{Sold by}}`` is filled from the wiki's own data, which
Compass already holds in wiki-requirements.  A bundle's page starts
``{{Gem store combo infobox`` and its ``description`` line is the bundle's store
text.

Asked: every name of the game's catalogue and every name of the wiki's list, 50
titles to a request with ``redirects=1`` (a redirect is a RENAME: kept, the
store's state uses it), and a second try with " (container)" added for a name
whose page has no table.  In the same requests, for every thing that has no API
item of its own name, the wiki's own icon file ``File:<name>.png``.  On 20
September the design session asked 1,956 names in 41 requests, 0.6 s apart, and
1,255 had a dated table.

First a full read; after that a daily top-up of only the pages the wiki has
edited since the last read (its list of recent changes, one request for a quiet
day), and a full read again after a game build change.  Politely: the client's
own gap between requests to the wiki, and a User-Agent that names Compass.
"""

from __future__ import annotations

from ..words import counted

import datetime as _dt
import json
import re
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import urlencode

from gw2api.provenance import new_request_id
from gw2api.settings import Settings

from ..http import HttpClient
from ..manifest import parse_time
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows
from .wiki import DEFAULT_WIKI_API

DIRNAME = "wiki-gemstore-history"
FILENAME = "history.jsonl"
#: The shape of a stored row.  Raise it when the rows change, and the next run
#: reads everything again rather than topping up rows of the old shape.
#: 2: a bundle's store text is kept whole, its list of parts as lines (block 14, 5f).
RECORD_VERSION = "2"
#: Titles in one request: the most the wiki answers with page contents.
BATCH = 50
#: And no longer an address than this.  Measured on 21 September: the wiki
#: answered 41 batches of 50 page titles, then refused (HTTP 403, 118 bytes) a
#: batch of 50 icon-file titles whose address ran to about 2,300 characters -
#: and answered each half of that very batch.  So a batch also ends before its
#: titles pass this many characters, encoded.
MAX_TITLES_CHARS = 1500
#: How far back the wiki's list of recent changes reaches is its own business;
#: past this many days a top-up is not trusted and the whole store is read again.
TOP_UP_REACH_DAYS = 25
#: A little overlap, so a page edited in the minute of the last read is not missed.
TOP_UP_SLACK = _dt.timedelta(hours=1)
#: The namespaces a top-up watches: the pages themselves, and their icon files.
WATCHED_NAMESPACES = "0|6"

_ROW = re.compile(r"\{\{\s*Gem Store history table row\s*\|([^|}]*)\|([^|}]*)(?:\|([^|}]*))?[^}]*\}\}"
                  r"[ \t]*\n?((?:[ \t]*\*[^\n]*\n?)*)", re.I)
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_COMBO = re.compile(r"\{\{\s*Gem store combo infobox", re.I)
_DESCRIPTION = re.compile(r"\|\s*description\s*=\s*(.*?)(?:\n\s*\||\n\}\})", re.S | re.I)


def plain(text: str) -> str:
    """Wiki markup as a person reads it: [[a|b]] reads b, no templates, no quote marks."""
    said = str(text or "")
    said = re.sub(r"<ref[^>]*>.*?</ref>", "", said, flags=re.S)
    said = re.sub(r"<br\s*/?>", " ", said, flags=re.I)
    for _ in range(3):
        said = re.sub(r"\{\{[^{}]*\}\}", "", said)
    said = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", said)
    said = re.sub(r"\[(?:https?:)?//[^\s\]]+\s+([^\]]*)\]", r"\1", said)
    said = re.sub(r"'{2,}", "", said)
    said = re.sub(r"<[^>]*>", "", said)
    return re.sub(r"\s+", " ", said).strip()


def history_rows(wikitext: str) -> tuple[list[dict[str, str]], int]:
    """The dated periods of one page, and how many rows had no date to start from."""
    rows: list[dict[str, str]] = []
    undated = 0
    for match in _ROW.finditer(wikitext or ""):
        start = match.group(1).strip()
        if not _DATE.match(start):
            undated += 1
            continue
        notes = " · ".join(plain(line.strip().lstrip("*").strip())
                           for line in (match.group(4) or "").splitlines() if line.strip())
        rows.append({"from": start, "to": plain(match.group(2)).strip(), "off": (match.group(3) or "").strip(),
                     "note": notes[:200]})
    return rows, undated


def bundle_description(wikitext: str) -> str:
    """A bundle's store text, from its combo infobox; "" for anything else."""
    if not _COMBO.search(wikitext or ""):
        return ""
    found = _DESCRIPTION.search(wikitext)
    if not found:
        return ""
    # The page's text whole: its prose, then its list of parts as lines, the way
    # the page has them.  It was cut at 600 and its list run into " · X · Y" -
    # which the hover then said a second time under "what is in it" (block 14, 5f).
    prose, parts = [], []
    for line in found.group(1).splitlines():
        text = line.strip()
        if text.startswith("*"):
            parts.append("* " + plain(text.lstrip("*").strip()))
        elif text:
            prose.append(plain(text))
    return "\n".join([" ".join(prose)] + parts).strip()


def batches(titles: Sequence[str], *, most: int = BATCH, chars: int = MAX_TITLES_CHARS) -> list[list[str]]:
    """The titles in batches the wiki will answer: at most 50, and a short enough address."""
    from urllib.parse import quote

    out: list[list[str]] = []
    current: list[str] = []
    length = 0
    for title in titles:
        size = len(quote(title, safe="")) + 3                  # the encoded "|" between titles
        if current and (len(current) >= most or length + size > chars):
            out.append(current)
            current, length = [], 0
        current.append(title)
        length += size
    if current:
        out.append(current)
    return out


def api_item_names(reference_dir: str | Path) -> set[str]:
    """Every API item's name, for "has it an item of its own name?"."""
    path = Path(reference_dir) / "api-items" / "items.jsonl"
    names: set[str] = set()
    if not path.is_file():
        return names
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            row = row.get("data", row) if isinstance(row, Mapping) else row
            if isinstance(row, Mapping) and row.get("name"):
                names.add(str(row["name"]))
    return names


def names_to_ask(reference_dir: str | Path) -> list[str]:
    """Every name of the game's catalogue and every name of the wiki's list."""
    from .gemstore_catalogue import load as load_catalogue

    names: set[str] = set()
    catalogue = load_catalogue(reference_dir) or {}
    for thing in (catalogue.get("items") or {}).values():
        if isinstance(thing, Mapping) and str(thing.get("name") or "").strip():
            names.add(str(thing["name"]).strip())
    wiki_list = Path(reference_dir) / "gemstore" / "gemstore.json"
    if wiki_list.is_file():
        try:
            document = json.loads(wiki_list.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            document = {}
        for entry in (document.get("entries") or ()) if isinstance(document, Mapping) else ():
            name = plain(str(entry.get("item") or ""))
            if name:
                names.add(name)
    return sorted(names)


def load(reference_dir: str | Path) -> dict[str, dict[str, Any]]:
    """What each name's own page said, by name."""
    path = Path(reference_dir) / DIRNAME / FILENAME
    if not path.is_file():
        return {}
    found: dict[str, dict[str, Any]] = {}
    try:
        for row in read_rows(path):
            name = str(row.get("name") or "")
            if name:
                found[name] = dict(row)
    except (OSError, ValueError):
        return {}
    return found


def read_at(reference_dir: str | Path) -> dict[str, Any]:
    """The header of the copy in use: when it was read, how, at which build."""
    path = Path(reference_dir) / DIRNAME / FILENAME
    if not path.is_file():
        return {}
    try:
        return dict(read_header(path) or {})
    except (OSError, ValueError):
        return {}


class WikiPages:
    """The wiki's query API, as this load uses it: contents, redirects, icons, recent changes."""

    def __init__(self, http: HttpClient, api_url: str = DEFAULT_WIKI_API) -> None:
        self.http = http
        self.api_url = api_url
        self.requests = 0

    def _ask(self, **params: Any) -> dict[str, Any]:
        params.update(action="query", format="json", formatversion="2")
        self.requests += 1
        data = self.http.get_json(f"{self.api_url}?{urlencode(params)}")
        if not isinstance(data, dict):
            raise RefreshError("the wiki answered with something that is not a JSON object")
        if "error" in data:
            info = data["error"].get("info") if isinstance(data["error"], dict) else data["error"]
            raise RefreshError(f"the wiki refused the request: {info}")
        return data

    def pages(self, titles: Sequence[str]) -> dict[str, dict[str, Any]]:
        """Up to 50 titles: each title asked -> the page it landed on, its text, its icon."""
        data = self._ask(prop="revisions|imageinfo", rvprop="content|timestamp", rvslots="main",
                         iiprop="url", redirects="1", titles="|".join(titles))
        query = data.get("query") or {}
        normalised = {n.get("from"): n.get("to") for n in query.get("normalized") or ()}
        redirected = {r.get("from"): r.get("to") for r in query.get("redirects") or ()}
        pages = {p.get("title"): p for p in query.get("pages") or ()}
        out: dict[str, dict[str, Any]] = {}
        for asked in titles:
            title = normalised.get(asked, asked)
            landed = redirected.get(title, title)
            page = pages.get(landed) or {}
            revision = (page.get("revisions") or [{}])[0]
            info = (page.get("imageinfo") or [{}])[0]
            out[asked] = {
                "page": landed if page and not page.get("missing") else "",
                "redirect": landed if landed != title else "",
                "text": ((revision.get("slots") or {}).get("main") or {}).get("content") or "",
                "edited_at": revision.get("timestamp") or "",
                "icon": info.get("url") or "",
            }
        return out

    def edited_since(self, since: _dt.datetime, until: _dt.datetime) -> set[str]:
        """Every page and file the wiki has edited, created or moved in between."""
        titles: set[str] = set()
        more: dict[str, Any] = {}
        while True:
            data = self._ask(list="recentchanges", rcstart=until.strftime("%Y-%m-%dT%H:%M:%SZ"),
                             rcend=since.strftime("%Y-%m-%dT%H:%M:%SZ"), rcdir="older",
                             rcnamespace=WATCHED_NAMESPACES, rcprop="title|loginfo", rctype="edit|new|log",
                             rclimit="500", **more)
            for change in (data.get("query") or {}).get("recentchanges") or ():
                if change.get("title"):
                    titles.add(str(change["title"]))
                moved_to = ((change.get("logparams") or {}).get("target_title"))
                if moved_to:
                    titles.add(str(moved_to))
            more = data.get("continue") or {}
            if not more:
                return titles


class WikiGemStoreHistorySource(ReferenceSource):
    """Every store thing's own wiki page: its dated history, its rename, its icon file."""

    name = DIRNAME
    kind = "wiki"
    group = "web"
    confidence = "estimated"
    description = ("every gem store thing's own wiki page: each period it was in the store, with its "
                   "discount and sale, the page it was renamed to, and its icon file (GW2 Wiki)")
    live_filename = FILENAME
    #: A top-up of the pages edited since the last read, every day; a full
    #: read again after a game build change.
    default_cadence_days = 1
    default_auto_adopt = True
    refresh_on_game_build = True

    #: The contract's floors, checked here too.
    floors: dict[str, int] = {"names": 1900, "with_a_table": 1100}

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def wiki(self, settings: Settings) -> WikiPages:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return WikiPages(self.http, settings.reference.wiki_api_url or DEFAULT_WIKI_API)

    def _now(self) -> _dt.datetime:
        clock = getattr(self.http, "clock", None)
        return clock.now() if clock is not None else _dt.datetime.now(tz=_dt.timezone.utc)

    def _last_verified(self, settings: Settings) -> _dt.datetime | None:
        from ..manifest import MANIFEST_FILENAME, Manifest

        try:
            entry = Manifest.load(Path(settings.reference.directory) / MANIFEST_FILENAME).get(self.name)
        except Exception:                                   # noqa: BLE001 - no manifest: the copy's own time
            return None
        return parse_time(getattr(entry, "last_verified", None)) if entry is not None else None

    @staticmethod
    def _game_build(settings: Settings) -> int | None:
        from ..manifest import MANIFEST_FILENAME, Manifest

        try:
            return Manifest.load(Path(settings.reference.directory) / MANIFEST_FILENAME).game_build
        except Exception:                                   # noqa: BLE001 - unknown build: read it all
            return None

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        wiki = self.wiki(settings)
        reference = Path(settings.reference.directory)
        names = names_to_ask(reference)
        if not names:
            raise RefreshError("no gem store names to ask for: neither the catalogue nor the wiki's list is loaded")
        now = self._now()
        build = self._game_build(settings)
        header = read_at(reference)
        kept = load(reference)
        # When the wiki was last asked: the copy's own read, or a later read that
        # found nothing new and so kept the copy (the store writes that down).
        last = max((when for when in (parse_time(header.get("fetched_at")), self._last_verified(settings))
                    if when is not None), default=None)
        full = (not kept or last is None or header.get("record_version") != RECORD_VERSION
                or header.get("game_build") != build
                or (now - last) > _dt.timedelta(days=TOP_UP_REACH_DAYS))
        with_items = api_item_names(reference)
        if full:
            asking = names
            edited: set[str] = set()
            since = None
        else:
            since = last - TOP_UP_SLACK
            edited = wiki.edited_since(since, now)
            asking = [name for name in names if name not in kept or self._touched(kept[name], name, edited)]
        found = self._read(wiki, asking, with_items)
        wanted = set(names)
        rows = {name: row for name, row in kept.items() if name in wanted} if not full else {}
        rows.update(found)
        target = staging / self.live_filename
        staging.mkdir(parents=True, exist_ok=True)
        request_id = new_request_id()
        with target.open("w", encoding="utf-8") as out:
            out.write(json.dumps({HEADER_KEY: {
                "endpoint": "MediaWiki query: revisions, imageinfo, recentchanges",
                "api_url": wiki.api_url, "fetched_at": now.isoformat(), "request_id": request_id,
                "record_version": RECORD_VERSION, "game_build": build,
                "mode": "full" if full else "top-up", "requests": wiki.requests,
                "since": since.isoformat() if since else None, "pages_edited": len(edited),
                "names_read": len(asking), "names": len(rows),
                "full_read_at": now.isoformat() if full else header.get("full_read_at"),
            }}) + "\n")
            for name in sorted(rows):
                out.write(json.dumps(rows[name], ensure_ascii=False) + "\n")
        from gw2api.observability import get_logger

        get_logger("reference").info(
            "gem store histories: %s, %d request(s) to the wiki, %d page(s) edited since %s, %d name(s) read",
            "a full read" if full else "a top-up", wiki.requests, len(edited),
            since.isoformat() if since else "the start", len(asking))
        return Fetched(path=target, origin=f"{wiki.api_url} ({'full read' if full else 'top-up'}, "
                                            f"{counted(wiki.requests, 'request')})",
                       upstream_version=f"read {now:%Y-%m-%d %H:%M} UTC ({'full' if full else 'top-up'})")

    @staticmethod
    def _touched(row: Mapping[str, Any], name: str, edited: set[str]) -> bool:
        """Whether a page this name depends on was edited since the last read."""
        titles = {name, str(row.get("page") or ""), str(row.get("redirect") or ""),
                  f"{name} (container)", f"File:{name}.png"}
        return bool(titles & edited)

    def _read(self, wiki: WikiPages, names: Sequence[str], with_items: set[str]) -> dict[str, dict[str, Any]]:
        """Each name's page, a second try with " (container)", and the icon file where it is wanted."""
        wants_icon = {name for name in names if name not in with_items}
        titles: list[str] = list(names) + [f"File:{name}.png" for name in sorted(wants_icon)]
        answers: dict[str, dict[str, Any]] = {}
        for batch in batches(titles):
            answers.update(wiki.pages(batch))
        rows: dict[str, dict[str, Any]] = {}
        again: list[str] = []
        for name in names:
            got = answers.get(name) or {}
            table, undated = history_rows(got.get("text") or "")
            if not table:
                again.append(name)
            rows[name] = self._row(name, got, table, undated, answers.get(f"File:{name}.png"),
                                   name in wants_icon, container=False)
        seconds = [f"{name} (container)" for name in again]
        more: dict[str, dict[str, Any]] = {}
        for batch in batches(seconds):
            more.update(wiki.pages(batch))
        for name in again:
            got = more.get(f"{name} (container)") or {}
            table, undated = history_rows(got.get("text") or "")
            if table:
                rows[name] = self._row(name, got, table, undated, answers.get(f"File:{name}.png"),
                                       name in wants_icon, container=True)
        return rows

    @staticmethod
    def _row(name: str, got: Mapping[str, Any], table: list[dict[str, str]], undated: int,
             icon: Mapping[str, Any] | None, icon_asked: bool, *, container: bool) -> dict[str, Any]:
        return {"name": name, "page": got.get("page") or "", "redirect": got.get("redirect") or "",
                "container": container, "rows": table, "undated_rows": undated,
                "description": bundle_description(got.get("text") or ""),
                "edited_at": got.get("edited_at") or "",
                "icon": (icon or {}).get("icon") or "", "icon_asked": icon_asked,
                "record_version": RECORD_VERSION}

    def validate(self, path: Path) -> Validation:
        result = Validation()
        rows = list(read_rows(path))
        dated = all(_DATE.match(str(period.get("from") or ""))
                    for row in rows for period in (row.get("rows") or ()))
        result.counts = {
            "names": len(rows),
            "with_a_table": sum(1 for row in rows if row.get("rows")),
            "periods": sum(len(row.get("rows") or ()) for row in rows),
            "renamed": sum(1 for row in rows if row.get("redirect")),
            "bundle_descriptions": sum(1 for row in rows if row.get("description")),
            "icon_files": sum(1 for row in rows if row.get("icon")),
        }
        result.notes = {"icon_files"}
        if not dated:
            result.problems.append("a kept period starts with something that is not a date")
        for key, floor in self.floors.items():
            if result.counts.get(key, 0) < floor:
                result.problems.append(f"{key}: only {result.counts.get(key, 0):,}; at least {floor:,} expected")
        header = read_header(path) or {}
        result.version = str(header.get("fetched_at") or "")[:16] or None
        return result

    def content_hash(self, path: Path) -> str:
        """The rows, and the build they were fully read at: a top-up that found
        nothing new is "unchanged", and a full read after a new build is not."""
        import hashlib

        digest = hashlib.sha256()
        header = read_header(path) or {}
        digest.update(f"{header.get('game_build')}|{header.get('record_version')}|".encode("utf-8"))
        for row in sorted(read_rows(path), key=lambda r: str(r.get("name") or "")):
            digest.update(json.dumps(row, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        return f"sha256:{digest.hexdigest()}"

    def diff(self, old: Path, new: Path) -> list[str]:
        before = {str(r.get("name")): r for r in read_rows(old)}
        after = {str(r.get("name")): r for r in read_rows(new)}
        changed = [name for name in after if name in before
                   and before[name].get("rows") != after[name].get("rows")]
        lines = []
        if changed:
            lines.append(f"histories changed: {len(changed)} (e.g. {', '.join(changed[:5])})")
        added = sorted(set(after) - set(before))
        if added:
            lines.append(f"names added: {len(added)}")
        return lines


__all__ = ["WikiGemStoreHistorySource", "WikiPages", "history_rows", "bundle_description", "plain",
           "names_to_ask", "api_item_names", "load", "read_at", "DIRNAME", "FILENAME", "RECORD_VERSION"]
