"""How an event starts, and where to go for it, out of the event's own wiki page.

A plan line that says "one of 30 events and bounties: rewarded by Defeat the
Legendary bounty" has named something he cannot go and do, because it does not
say how the thing begins.  The wiki's event pages do say, in their opening
paragraph and nowhere else: *"The bounty can be picked up at the Bonestrand
Bounty Board near Bonestrand Waypoint."*  That sentence is what a plan line
wants, and no structured fact carries it - the semantic properties on an event
page are its level, its type and the area it starts in.

So this reads the lead section of every event page a plan has named, keeps the
sentence that says how it starts, the map the infobox gives, and the waypoint
the page names - resolved to its chat code against ``api-continents``, which is
the only place a chat code ever comes from.

Never a guess.  A page whose opening paragraph says nothing about starting is
stored with an empty sentence, and the line then reads "how it starts: not on
the page" rather than inventing an instruction.  A waypoint the map data does
not know keeps its name and gets no code.

Nothing here runs on a clock of its own: the list changes when his plans change,
and the pages change when the game does, so it refreshes on a game build like
the rest of the wiki data.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlencode

from gw2api.provenance import new_request_id
from gw2api.settings import Settings
from gw2api.storage import write_json_atomically

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows
from .wiki import DEFAULT_WIKI_API

FILENAME = "events.jsonl"
PROGRESS_FILENAME = "progress.json"

#: Where the plans leave the events they named.  Written every time the plans
#: are built, so the list is never kept in step by hand.
NAMED_FILENAME = "events-named.json"

#: What a sentence about starting sounds like, measured against the event pages
#: the owner's plans name (2026-09-14).  Anything else in the lead paragraph is
#: what the event is, not how it begins, and is left out.
STARTING: tuple[str, ...] = (
    "can be picked up", "picked up at", "is started", "starts when", "starts at",
    "begins when", "begins at", "talk to", "speak to", "interact with",
    "triggered", "escort", "is initiated", "starts after", "becomes available",
)

#: What the line says when the page does not say.  The owner's rule: never a
#: blank, never a guess - say that the page is silent.
NOT_ON_THE_PAGE = "how it starts: not on the page"

#: How much of the page's own sentence is kept.  Two sentences is the whole of
#: what any of the pages measured actually says.
MAX_CHARS = 400

#: How much of the page's opening section is stored.  The whole of it, near
#: enough: it is a paragraph, and storing what the wiki wrote rather than what
#: this file made of it means a better reading costs no request at all.
MAX_LEAD = 4000

#: The shape of a stored row.  Bumped when what is kept changes, so a copy that
#: holds less than the current code reads is fetched again rather than credited:
#: version 1 stored the sentence instead of the page, and a fix to the reading
#: could not reach the rows already on disk.
RECORD_VERSION = "2"

#: ``{{waypoint|Bonestrand Waypoint}}`` and its longer forms.  The whole
#: template is matched, closing braces included: leaving one behind put a stray
#: "}" in the middle of the first sentence this ever read.
_WAYPOINT_TEMPLATE = re.compile(r"\{\{\s*waypoint\s*\|\s*([^}|]+?)\s*(?:\|[^{}]*)?\}\}", re.I)
_INFOBOX_LOCATION = re.compile(r"^\s*\|\s*location\s*=\s*(.+?)\s*$", re.I | re.M)
_INFOBOX = re.compile(r"\{\{\s*event infobox.*?\n\}\}", re.S | re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
#: The wiki writes "at the [[The Bonestrand]] Bounty Board", and flattened that
#: reads "at the The Bonestrand".  Its own words, minus the stutter.
_DOUBLE_THE = re.compile(r"\bthe the\b", re.I)
#: How long the event runs.  The owner cut durations from every event line on
#: 2026-09-13: what he needs is how it starts and where.
_A_DURATION = re.compile(
    r"[^.;]*\b(?:lasts?|last for|duration|takes about|for \d+ minutes?)\b[^.;]*[.;]?", re.I)


def flatten(wikitext: str) -> str:
    """The lead paragraph as a person reads it, out of the wiki's own markup."""
    text = _WAYPOINT_TEMPLATE.sub(lambda m: m.group(1), wikitext or "")
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"\[\[([^\]|]*)\|([^\]]*)\]\]", r"\2", text)
    text = re.sub(r"\[\[([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"'''?", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = _DOUBLE_THE.sub("the", text)
    return re.sub(r"\s+", " ", text).strip()


def how_it_starts(wikitext: str) -> str:
    """The page's own sentence about how the event begins, or "" when it has none."""
    body = _INFOBOX.sub("", wikitext or "")
    flat = flatten(body)
    said = [s for s in _SENTENCE.split(flat) if any(k in s.lower() for k in STARTING)]
    if not said:
        return ""
    words = _A_DURATION.sub("", " ".join(said)).strip()
    words = re.sub(r"\s{2,}", " ", words).strip(" ;,")
    return words[:MAX_CHARS]


def where_it_is(wikitext: str) -> tuple[str, str]:
    """The map the infobox names, and the first waypoint the lead names."""
    found = _INFOBOX_LOCATION.search(wikitext or "")
    where = flatten(found.group(1)) if found else ""
    named = _WAYPOINT_TEMPLATE.search(wikitext or "")
    return where, (named.group(1).strip() if named else "")


# ------------------------------------------------------------------ reading --

@dataclass(frozen=True)
class EventFacts:
    """What one event page says about starting it."""

    page: str
    starts: str = ""
    where: str = ""
    waypoint_name: str = ""
    waypoint: str = ""

    @property
    def said(self) -> str:
        """The line's own words: how it starts, or that the page does not say."""
        return self.starts or NOT_ON_THE_PAGE

    @classmethod
    def read(cls, row: Mapping[str, Any]) -> "EventFacts":
        """One stored row, read as facts.

        The page's own words are what is stored; the sentence and the map are
        worked out here, so improving either costs no request.  A row from
        before that rule kept the sentence instead, and is read as it stands.
        """
        lead = str(row.get("lead") or "")
        if lead:
            where, waypoint_name = where_it_is(lead)
            starts = how_it_starts(lead)
        else:
            where = str(row.get("where") or "")
            waypoint_name = str(row.get("waypoint_name") or "")
            starts = str(row.get("starts") or "")
        return cls(page=str(row.get("page") or ""), starts=starts, where=where,
                   waypoint_name=waypoint_name or str(row.get("waypoint_name") or ""),
                   waypoint=str(row.get("waypoint") or ""))


def load(reference_dir: str | Path) -> dict[str, EventFacts]:
    """Every event read so far, by page name.  Empty when nothing is loaded."""
    path = Path(reference_dir) / "wiki-events" / FILENAME
    if not path.is_file():
        return {}
    found: dict[str, EventFacts] = {}
    try:
        for row in read_rows(path):
            page = str(row.get("page") or "")
            if not page:
                continue
            found[page] = EventFacts.read(row)
    except (OSError, ValueError):
        return {}
    return found


def events_named(state_directory: str | Path) -> list[str]:
    """The event pages the plans have named, as the plans last left them."""
    path = Path(state_directory) / "projects" / NAMED_FILENAME
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    names = raw.get("events") if isinstance(raw, Mapping) else raw
    return sorted({str(n) for n in (names or ()) if n})


def write_named(state_directory: str | Path, names: Any) -> None:
    """Leave the list where the source will find it."""
    path = Path(state_directory) / "projects" / NAMED_FILENAME
    write_json_atomically(path, {
        "what": ("The events the plans named, which is the list of wiki pages worth "
                 "reading for how each one starts.  Written whenever the plans are built."),
        "events": sorted({str(n) for n in (names or ()) if n}),
    })


def _url(api: str, params: Mapping[str, str]) -> str:
    return f"{api}?{urlencode(params)}"


class WikiEventsSource(ReferenceSource):
    """How each event a plan names actually starts, in the page's own words."""

    name = "wiki-events"
    description = "how an event starts and where to go, from the event's own wiki page"
    provider = "GW2 Wiki"
    group = "web"
    confidence = "estimated"
    live_filename = FILENAME
    #: The list changes with his plans and the pages change with the game, so
    #: this rides the game build like the rest of the wiki data rather than a
    #: clock of its own.
    default_cadence_days = 7
    default_auto_adopt = True
    refresh_on_game_build = True
    daily_for_days_after_a_build_change = 14

    def __init__(self, http: HttpClient | None = None, wanted: Any = None) -> None:
        self.http = http
        #: A callable, so the list is read when the pull runs rather than when
        #: the program starts: it changes with every plan.
        self._wanted = wanted

    def pages_to_read(self, settings: Settings) -> list[str]:
        if self._wanted is not None:
            return list(self._wanted() if callable(self._wanted) else self._wanted)
        return events_named(settings.storage.state_directory)

    def _api(self, settings: Settings) -> tuple[HttpClient, str]:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http, settings.reference.wiki_api_url or DEFAULT_WIKI_API

    def lead_of(self, page: str, settings: Settings) -> str:
        """The page's opening section, as the wiki stores it.  One request."""
        http, api = self._api(settings)
        got = http.get_json(_url(api, {"action": "parse", "page": page, "prop": "wikitext",
                                       "section": "0", "format": "json", "formatversion": "2"}))
        found = ((got or {}).get("parse") or {}).get("wikitext") or ""
        if isinstance(found, Mapping):
            found = found.get("*") or ""
        return str(found)

    def _waypoints(self, settings: Settings) -> Any:
        """The map data, which is the only place a chat code comes from."""
        from ..graph.places import Places

        if not hasattr(self, "_places"):
            self._places = Places.load(settings.reference.directory)
        return self._places

    def read_one(self, page: str, settings: Settings) -> dict[str, Any]:
        """One page, stored as the wiki wrote it.

        The chat code is the exception: it is not on the page at all, it comes
        from the map data, and resolving it here records which waypoint name was
        looked up and what came back.
        """
        lead = self.lead_of(page, settings)[:MAX_LEAD]
        _, waypoint_name = where_it_is(lead)
        code = ""
        if waypoint_name:
            found = self._waypoints(settings).find_named(waypoint_name)
            code = found.chat_link if found is not None else ""
        return {"page": page, "lead": lead, "waypoint_name": waypoint_name,
                "waypoint": code, "record_version": RECORD_VERSION}

    def seed_from(self, settings: Settings) -> dict[str, Any]:
        """The pages the copy in use already holds, so they are not read again.

        Only rows of the current shape are credited: one stored by older code
        holds less than this reads, and crediting it would keep that page short
        for good.
        """
        live = Path(settings.reference.directory) / self.name / self.live_filename
        if not live.is_file():
            return {}
        found: dict[str, Any] = {}
        try:
            for row in read_rows(live):
                page = str(row.get("page") or "")
                if page and str(row.get("record_version") or "1") == RECORD_VERSION:
                    found[page] = {"page": page, "lead": str(row.get("lead") or ""),
                                   "waypoint_name": str(row.get("waypoint_name") or ""),
                                   "waypoint": str(row.get("waypoint") or ""),
                                   "record_version": RECORD_VERSION}
        except (OSError, ValueError):
            return {}
        return found

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        """Read every page on the list, keeping what has already been read.

        Resumable page by page, and seeded from the copy in use, so adding two
        events to a plan costs two requests rather than the whole list again.
        """
        staging.mkdir(parents=True, exist_ok=True)
        progress_path = staging / PROGRESS_FILENAME
        progress = {}
        if progress_path.is_file():
            try:
                progress = json.loads(progress_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                progress = {}
        if not progress:
            progress = {"request_id": new_request_id(), "done": self.seed_from(settings)}
        request_id = progress.setdefault("request_id", new_request_id())
        done: dict[str, Any] = progress.setdefault("done", {})

        wanted = self.pages_to_read(settings)
        http, api = self._api(settings)
        asked = 0
        for page in wanted:
            if page in done:
                continue
            try:
                done[page] = self.read_one(page, settings)
            except Exception as exc:                   # noqa: BLE001 - keep what is read
                write_json_atomically(progress_path, progress)
                raise RefreshError(
                    f"wiki events: '{page}' failed ({exc}); everything already read is kept "
                    f"and the next run carries on from here") from exc
            asked += 1
            write_json_atomically(progress_path, progress)

        target = staging / FILENAME
        observed = http.clock.now().isoformat()
        rows = [row for row in done.values() if row.get("page")]
        header = {HEADER_KEY: {
            "endpoint": "MediaWiki parse", "api_url": api, "fetched_at": observed,
            "request_id": request_id, "requested": len(wanted), "returned": len(rows),
            "missing_ids": sorted(p for p, r in done.items()
                                  if not EventFacts.read(r).starts),
            "invalid_ids": [], "asked_this_run": asked, "max_chars": MAX_CHARS,
            "record_version": RECORD_VERSION,
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in sorted(rows, key=lambda r: str(r.get("page"))):
                out.write(json.dumps({**row, "pulled_at": observed, "api_url": api,
                                      "request_id": request_id, "source": "gw2_wiki",
                                      "confidence": self.confidence}) + "\n")
        tmp.replace(target)
        return Fetched(path=target, origin=f"{api} parse", upstream_version=f"{len(rows):,} events")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        events = 0
        with_a_start = 0
        with_a_waypoint = 0
        for row in read_rows(path):
            if not row.get("page"):
                continue
            events += 1
            if EventFacts.read(row).starts:
                with_a_start += 1
            if row.get("waypoint"):
                with_a_waypoint += 1
        result.counts = {"events": events, "with_a_start": with_a_start,
                         "with_a_waypoint": with_a_waypoint}
        return result


__all__ = ["WikiEventsSource", "EventFacts", "load", "events_named", "write_named",
           "how_it_starts", "where_it_is", "flatten", "FILENAME", "NAMED_FILENAME",
           "RECORD_VERSION", "MAX_LEAD",
           "NOT_ON_THE_PAGE", "STARTING"]
