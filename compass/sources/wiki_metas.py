"""Which meta pays a map's daily chest, and how one with no timer is brought on.

His words, 20 September: *"you should tell me WHAT TIME THE METAS HAPPEN AND HOW
LONG I HAVE UNTIL THEY START ... this is where we use this information"*, and
about a meta the timers feed says nothing about: *"it should say how you can
advance it ... same for other metas with no timer it should say why"*.

What is already on his disk, and what is not:

* ``api-mapchests`` names ArenaNet's nineteen daily map chests, and the account
  record says which he has taken today;
* ``gw2app/feeds/timers.json`` has the times - but by MAP, and only for the maps
  whose meta runs on a clock.  Measured on 20 September: fifteen of the nineteen
  chests' maps have an entry, and four have none (Citadel of Zakiros, Gyala
  Delve, Inner Nayos, Janthir Syntri);
* nothing anywhere says WHICH meta pays a given chest, and nothing says how a
  meta with no timer starts.

The wiki says both.  Its own facts answer the first in one query -
``[[Rewards item::Amnytas: Hero's Choice Chest]]`` gives *The Defense of
Amnytas* - and the meta's page answers the second in its own words: *"There is
no associated timer with it, and the meta depends on the readiness of the
map."*, *"Each event rewards 5% progress of the progress bar, meaning 20 events
need to be completed..."*, *"it starts once both previous meta events have been
successfully completed: The Road to Heitor and The Fangs That Gnash."*

So: one query and one page read per chest, nineteen of each, and the page's own
words are what is stored - the sentences are worked out at read time, so a
better reading costs no request.  Nothing here runs on a clock of its own; it
rides the game build like the rest of the wiki data.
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
from gw2api.storage import replace_patiently, write_json_atomically

from ..gamelists import MAP_CHESTS
from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows
from .wiki import DEFAULT_WIKI_API
from .wiki_requirements import SemanticAsk

FILENAME = "metas.jsonl"
PROGRESS_FILENAME = "progress.json"

#: The shape of a stored row.  Bumped when what is kept changes, so a copy that
#: holds less than the current code reads is fetched again rather than credited.
#: 2: the meta's last event is followed to its meta, and the "Event schedule"
#: section is kept - which is where a meta says it is not on a timer.
RECORD_VERSION = "2"

#: How much of a meta's page is kept.  Its lead and its notes are a few hundred
#: words; the tables of events under them are not what a row ever says.
MAX_PAGE = 8000

#: What a page says when the meta is not on a clock.  Measured against the four
#: metas whose maps the timers feed has no entry for (2026-09-20).
NO_TIMER = ("no associated timer", "not on a timer", "does not have a timer",
            "no fixed timer", "has no timer")

#: What a sentence about starting one sounds like.
STARTING = ("starts once", "starts when", "starts after", "begins when", "begins once",
            "is started", "depends on", "becomes available", "starts with", "triggered")

#: And what a sentence about pushing one along sounds like.
ADVANCING = ("progress bar", "% progress", "events need to be completed",
             "need to be completed", "preparation phase", "readiness")

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_NOTES = re.compile(r"==\s*Notes\s*==(.*?)(?=\n==[^=]|\Z)", re.S | re.I)
_LEAD = re.compile(r"\A(.*?)(?=\n==[^=]|\Z)", re.S)
#: Where a meta's page says it is not on a clock: "Into the Spider's Lair" says
#: so under this heading and nowhere else.
_SCHEDULE = re.compile(r"==\s*Event schedule\s*==(.*?)(?=\n==[^=]|\Z)", re.S | re.I)
#: The event infobox's own field naming the meta an event belongs to.  The
#: wiki records the chest against the meta's LAST EVENT as often as against the
#: meta: "Purge Lyhr's corruption" is the final event of "Unlocking the
#: Wizard's Tower", and it says so itself.
_META_FIELD = re.compile(r"^\s*\|\s*meta[ _]event\s*=\s*(.+?)\s*$", re.I | re.M)


def flatten(wikitext: str) -> str:
    """The wiki's markup as a person reads it."""
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", wikitext or "", flags=re.S)
    text = re.sub(r"\{\{\s*waypoint\s*\|\s*([^}|]+?)\s*(?:\|[^{}]*)?\}\}", r"\1", text, flags=re.I)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"\[\[([^\]|]*)\|([^\]]*)\]\]", r"\2", text)
    text = re.sub(r"\[\[([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"'''?", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"^[*#:;]+\s*", "", text, flags=re.M)
    return re.sub(r"\s+", " ", text).strip()


def _sentences(text: str, marks: tuple[str, ...]) -> str:
    said = [s.strip() for s in _SENTENCE.split(text) if any(m in s.lower() for m in marks)]
    return " ".join(said).strip()


@dataclass(frozen=True)
class MetaFacts:
    """What one meta's own page says about starting it."""

    chest: str
    slug: str = ""
    meta: str = ""
    map: str = ""
    #: The event the wiki records the chest against, when that is not the meta
    #: itself: a meta's last event pays it and says which meta it belongs to.
    event: str = ""
    on_a_timer: bool = True
    starts: str = ""
    advance: str = ""

    @property
    def said(self) -> str:
        """The row's own words about a meta with no clock, or ""."""
        if self.on_a_timer:
            return ""
        words = self.starts or ""
        if self.advance:
            words = f"{words} {self.advance}".strip()
        return words

    @classmethod
    def read(cls, row: Mapping[str, Any]) -> "MetaFacts":
        """One stored row, read as facts.

        The page's own words are what is stored, so a better reading of them
        costs no request at all.
        """
        page = flatten(str(row.get("lead") or ""))
        schedule = flatten(str(row.get("schedule") or ""))
        notes = flatten(str(row.get("notes") or ""))
        said = " ".join(part for part in (page, schedule, notes) if part).strip()
        low = said.lower()
        return cls(chest=str(row.get("chest") or ""), slug=str(row.get("slug") or ""),
                   meta=str(row.get("meta") or ""), map=str(row.get("map") or ""),
                   event=str(row.get("event") or ""),
                   on_a_timer=not any(mark in low for mark in NO_TIMER),
                   starts=_sentences(said, STARTING),
                   advance=_sentences(" ".join(part for part in (schedule, notes) if part) or said,
                                      ADVANCING))


def load(reference_dir: str | Path) -> dict[str, MetaFacts]:
    """Every chest's meta, by the chest's own slug.  Empty when nothing is loaded."""
    path = Path(reference_dir) / "wiki-metas" / FILENAME
    if not path.is_file():
        return {}
    found: dict[str, MetaFacts] = {}
    try:
        for row in read_rows(path):
            slug = str(row.get("slug") or "")
            if slug:
                found[slug] = MetaFacts.read(row)
    except (OSError, ValueError):
        return {}
    return found


def by_meta(reference_dir: str | Path) -> dict[str, MetaFacts]:
    """The same facts, by the meta's own name."""
    return {facts.meta: facts for facts in load(reference_dir).values() if facts.meta}


def _cut(pattern: "re.Pattern[str]", text: str) -> str:
    """One section of a page, or ""."""
    found = pattern.search(text or "")
    return found.group(1).strip() if found else ""


def _map_of(chest: str) -> str:
    """The map a chest is named after: "Inner Nayos: Hero's Choice Chest"."""
    return chest.split(":")[0].strip()


class WikiMetasSource(ReferenceSource):
    """Which meta pays each daily map chest, and how one with no timer starts."""

    name = "wiki-metas"
    description = "the meta that pays each daily map chest, and how an untimed one is brought on"
    provider = "GW2 Wiki"
    group = "web"
    confidence = "estimated"
    live_filename = FILENAME
    #: ArenaNet's list of chests changes with a map, and a meta's page changes
    #: with the game, so this rides the game build like the rest of the wiki
    #: data rather than a clock of its own.
    default_cadence_days = 7
    default_auto_adopt = True
    refresh_on_game_build = True

    def __init__(self, http: HttpClient | None = None, chests: Mapping[str, str] | None = None) -> None:
        self.http = http
        self.chests = dict(chests or MAP_CHESTS)

    def _api(self, settings: Settings) -> tuple[HttpClient, str]:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http, settings.reference.wiki_api_url or DEFAULT_WIKI_API

    # -- the two questions ---------------------------------------------------

    def who_pays_it(self, chest: str, settings: Settings) -> str:
        """The page of the meta whose reward this chest is, or "".

        The wiki keeps this as a fact of the meta's own page, on a sub-object:
        "The Defense of Amnytas#reward2".  The page is what is wanted.
        """
        http, api = self._api(settings)
        ask = SemanticAsk(http, api)
        found, _ = ask.page(f"[[Rewards item::{chest}]]|limit=20")
        for title in sorted(found):
            page = str(title).split("#")[0].strip()
            if page:
                return page
        return ""

    def page_of(self, page: str, settings: Settings) -> str:
        """One page's wikitext, as the wiki stores it.  One request."""
        http, api = self._api(settings)
        got = http.get_json(f"{api}?" + urlencode({"action": "parse", "page": page,
                                                   "prop": "wikitext", "format": "json",
                                                   "formatversion": "2"}))
        found = ((got or {}).get("parse") or {}).get("wikitext") or ""
        if isinstance(found, Mapping):
            found = found.get("*") or ""
        return str(found)[:MAX_PAGE]

    def read_one(self, slug: str, chest: str, settings: Settings) -> dict[str, Any]:
        """One chest: who pays it, and what that page says about starting.

        The wiki records the chest against whatever hands it over, which is the
        meta itself on some maps and the meta's last event on others.  Where it
        is an event, the event's own infobox names its meta and that page is
        read instead - the meta is what a row says, and the event is kept as
        what the wiki actually recorded.
        """
        page = self.who_pays_it(chest, settings)
        meta, event, text = page, "", ""
        if page:
            text = self.page_of(page, settings)
            found = _META_FIELD.search(text)
            named = flatten(found.group(1)) if found else ""
            if named and named.lower() != page.lower():
                event, meta = page, named
                text = self.page_of(named, settings)
        return {"slug": slug, "chest": chest, "meta": meta, "event": event,
                "map": _map_of(chest), "lead": _cut(_LEAD, text),
                "schedule": _cut(_SCHEDULE, text), "notes": _cut(_NOTES, text),
                "record_version": RECORD_VERSION}

    def seed_from(self, settings: Settings) -> dict[str, Any]:
        """What the copy in use already holds, so nothing is read twice."""
        live = Path(settings.reference.directory) / self.name / self.live_filename
        if not live.is_file():
            return {}
        found: dict[str, Any] = {}
        try:
            for row in read_rows(live):
                slug = str(row.get("slug") or "")
                if slug and str(row.get("record_version") or "") == RECORD_VERSION:
                    found[slug] = {k: row.get(k) for k in
                                   ("slug", "chest", "meta", "event", "map", "lead",
                                    "schedule", "notes", "record_version")}
        except (OSError, ValueError):
            return {}
        return found

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        """Every chest, resumable, seeded from the copy already in use."""
        staging.mkdir(parents=True, exist_ok=True)
        progress_path = staging / PROGRESS_FILENAME
        progress: dict[str, Any] = {}
        if progress_path.is_file():
            try:
                progress = json.loads(progress_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                progress = {}
        if not progress:
            progress = {"request_id": new_request_id(), "done": self.seed_from(settings)}
        request_id = progress.setdefault("request_id", new_request_id())
        done: dict[str, Any] = progress.setdefault("done", {})

        http, api = self._api(settings)
        asked = 0
        for slug, chest in sorted(self.chests.items()):
            if slug in done:
                continue
            try:
                done[slug] = self.read_one(slug, chest, settings)
            except Exception as exc:                 # noqa: BLE001 - keep what is read
                write_json_atomically(progress_path, progress)
                raise RefreshError(
                    f"wiki metas: '{chest}' failed ({exc}); everything already read is kept "
                    f"and the next run carries on from here") from exc
            asked += 1
            write_json_atomically(progress_path, progress)

        target = staging / FILENAME
        observed = http.clock.now().isoformat()
        rows = [row for row in done.values() if row.get("slug")]
        header = {HEADER_KEY: {
            "endpoint": "MediaWiki ask + parse", "api_url": api, "fetched_at": observed,
            "request_id": request_id, "requested": len(self.chests), "returned": len(rows),
            "missing_ids": sorted(str(r.get("slug")) for r in rows if not r.get("meta")),
            "invalid_ids": [], "asked_this_run": asked, "record_version": RECORD_VERSION,
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in sorted(rows, key=lambda r: str(r.get("slug"))):
                out.write(json.dumps({**row, "pulled_at": observed, "api_url": api,
                                      "request_id": request_id, "source": "gw2_wiki",
                                      "confidence": self.confidence}) + "\n")
        replace_patiently(tmp, target)
        return Fetched(path=target, origin=f"{api} ask+parse",
                       upstream_version=f"{len(rows):,} chests")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        chests = with_a_meta = untimed_with_words = 0
        for row in read_rows(path):
            if not row.get("slug"):
                continue
            chests += 1
            facts = MetaFacts.read(row)
            if facts.meta:
                with_a_meta += 1
            if not facts.on_a_timer and facts.said:
                untimed_with_words += 1
        result.counts = {"chests": chests, "with_a_meta": with_a_meta,
                         "untimed_with_words": untimed_with_words}
        return result


__all__ = ["WikiMetasSource", "MetaFacts", "load", "by_meta", "flatten",
           "FILENAME", "RECORD_VERSION", "NO_TIMER", "STARTING", "ADVANCING"]
