"""The wiki's own Acquisition section, in words, for the things nothing else explains.

The structured facts answer most questions, and where they answer, they are
better: a vendor with a price and a waypoint beats a sentence.  But a few hundred
things have no structured road at all - a Mordrem Bloom comes from three named
invasion events and the wiki says so in prose and nowhere else.

Until now a plan line for one of those said "nothing in the data says where this
comes from", which is true of the structured data and untrue of the wiki.  This
reads the page's Acquisition section as the wiki renders it - templates expanded,
so an achievement list comes out as achievement names - flattens it to a sentence
or two, and hands it to the plan marked "check in game", because prose is not a
measurement.

Only pages the walk could not resolve are fetched, and the walk keeps that list
itself in the earned-by-playing table.  So this is small, and it shrinks as the
structured data improves.

Nothing here runs on a timer.  It is loaded once, stamped with its fetch date,
and refreshed only when the owner runs the refresh command by hand.
"""

from __future__ import annotations

import html
import json
import re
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

FILENAME = "acquisition.jsonl"

#: Where the walk leaves the list of things it could not place.
UNRESOLVED_FILENAME = "unresolved.json"

#: The section headings worth reading, in the order they are preferred.  A page
#: that has none of them contributes nothing rather than a guess.
WANTED_SECTIONS: tuple[str, ...] = ("Acquisition", "Acquisitions", "Obtaining", "Source", "Sources")

#: How much of the section to keep.  Enough for the sentence and the list under
#: it; not so much that a plan line turns into an essay.
MAX_CHARS = 600

_TAGS = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"[ \t\r\f\v]+")
_EDIT = re.compile(r"\[\s*edit\s*\]", re.I)
_REFS = re.compile(r"\[\d+\]")


def _url(api: str, params: Mapping[str, str]) -> str:
    return api + "?" + urlencode(params)


def flatten_html(raw: str) -> str:
    """Rendered section HTML as one readable line.

    List items become "; " separated clauses, because that is how a person reads
    "either this, or this, or this" off a page.
    """
    text = raw
    text = re.sub(r"</li>\s*", "; ", text)
    text = re.sub(r"</(p|tr|h2|h3|dd|dt)>\s*", ". ", text)
    text = _TAGS.sub(" ", text)
    text = html.unescape(text)
    text = _EDIT.sub(" ", text)
    text = _REFS.sub(" ", text)
    text = _SPACE.sub(" ", text)
    text = re.sub(r"\s*\n\s*", " ", text)
    text = re.sub(r"(?:\s*;\s*)+", "; ", text)
    text = re.sub(r"\s*\.\s*\.", ".", text)
    text = re.sub(r"\s+([.;,])", r"\1", text)
    text = re.sub(r":\s*\.", ":", text)          # "completion:. The Mordrem" reads as a stutter
    text = re.sub(r"\.\s*;", ";", text)
    text = text.strip(" ;.\n\t")
    # The heading is repeated at the top of its own section; whatever reads this
    # already knows what it is looking at.
    for heading in WANTED_SECTIONS:
        if text.lower().startswith(heading.lower()):
            text = text[len(heading):].lstrip(" .;:")
            break
    return text[:MAX_CHARS].strip()


class WikiAcquisitionSource(ReferenceSource):
    """The Acquisition section of the pages the walk could not resolve."""

    name = "wiki-acquisition"
    description = "the wiki's Acquisition section, in words, for things with no structured road"
    provider = "GW2 Wiki"
    group = "web"
    confidence = "estimated"
    live_filename = FILENAME
    #: Loaded once and refreshed by hand.  Nothing here runs on a timer.
    default_cadence_days = 3650
    default_auto_adopt = True
    floor = 0

    def __init__(self, http: HttpClient | None = None, wanted: Any = None) -> None:
        self.http = http
        #: Where the list of pages to read comes from.  A callable so the list is
        #: read at fetch time, not at start-up: it changes with every walk.
        self._wanted = wanted

    # -- what to ask for -----------------------------------------------------

    def pages_to_read(self, settings: Settings) -> list[str]:
        """The things the walk could not place, which is what this is for.

        Every dead end, not only the ones big enough to earn a row in the
        earned-by-playing table: Slumbering Conflux blocks two goals and the
        wiki says plainly in prose that it comes out of the Mystic Forge, which
        is exactly the sentence a plan line wants.  The walk writes the list,
        so nothing has to be kept in step by hand.
        """
        if self._wanted is not None:
            return list(self._wanted() if callable(self._wanted) else self._wanted)
        names: set[str] = set()
        state = Path(settings.storage.state_directory) / "projects"
        try:
            raw = json.loads((state / UNRESOLVED_FILENAME).read_text(encoding="utf-8"))
            for entry in (raw.get("unresolved") if isinstance(raw, Mapping) else raw) or ():
                if isinstance(entry, Mapping) and entry.get("what"):
                    names.add(str(entry["what"]))
                elif isinstance(entry, str):
                    names.add(entry)
            for entry in (raw.get("earned") if isinstance(raw, Mapping) else ()) or ():
                if isinstance(entry, str):
                    names.add(entry)
        except (OSError, ValueError):
            pass
        try:
            raw = json.loads((state / "earned-by-playing.json").read_text(encoding="utf-8"))
            rows = raw.get("rows") if isinstance(raw, Mapping) else raw
            for row in rows or ():
                if isinstance(row, Mapping) and row.get("item") and not row.get("activity"):
                    names.add(str(row["item"]))
        except (OSError, ValueError):
            pass
        return sorted(names)

    # -- reading one page ----------------------------------------------------

    def _api(self, settings: Settings) -> tuple[HttpClient, str]:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http, settings.reference.wiki_api_url or DEFAULT_WIKI_API

    def section_for(self, page: str, settings: Settings) -> tuple[str, str] | None:
        """The Acquisition section of one page, as (heading, words).

        Two requests: which sections the page has, then that one section
        rendered.  Rendered rather than raw, so ``{{Achievement list}}`` comes
        out as the achievements it lists instead of as the template's name.
        """
        http, api = self._api(settings)
        listing = http.get_json(_url(api, {"action": "parse", "page": page, "prop": "sections",
                                           "format": "json", "formatversion": "2"}))
        sections = ((listing or {}).get("parse") or {}).get("sections") or []
        index = None
        heading = ""
        for wanted in WANTED_SECTIONS:
            for section in sections:
                if str(section.get("line") or "").strip().lower() == wanted.lower():
                    index, heading = section.get("index"), str(section.get("line"))
                    break
            if index is not None:
                break
        if index is None:
            return None
        body = http.get_json(_url(api, {"action": "parse", "page": page, "prop": "text",
                                        "section": str(index), "format": "json",
                                        "formatversion": "2"}))
        raw = ((body or {}).get("parse") or {}).get("text") or ""
        if isinstance(raw, Mapping):
            raw = raw.get("*") or ""
        words = flatten_html(str(raw))
        return (heading, words) if words else None

    # -- the pipeline --------------------------------------------------------

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        """Read every page on the list, keeping what is already read.

        Resumable page by page: an interrupted run carries on rather than asking
        the wiki for the same two hundred pages again.
        """
        staging.mkdir(parents=True, exist_ok=True)
        progress_path = staging / PROGRESS_FILENAME
        progress = _load_json(progress_path) or {"request_id": new_request_id(), "done": {}}
        request_id = progress.setdefault("request_id", new_request_id())
        done: dict[str, Any] = progress.setdefault("done", {})

        wanted = self.pages_to_read(settings)
        http, api = self._api(settings)
        asked = 0
        for page in wanted:
            if page in done:
                continue
            try:
                found = self.section_for(page, settings)
            except Exception as exc:                   # noqa: BLE001 - keep what is read
                write_json_atomically(progress_path, progress)
                raise RefreshError(
                    f"wiki acquisition: '{page}' failed ({exc}); everything already read is kept "
                    f"and the next run carries on from here") from exc
            asked += 1
            done[page] = ({"page": page, "section": found[0], "text": found[1]} if found
                          else {"page": page, "section": "", "text": ""})
            write_json_atomically(progress_path, progress)

        target = staging / FILENAME
        observed = http.clock.now().isoformat()
        rows = [row for row in done.values() if row.get("text")]
        header = {HEADER_KEY: {
            "endpoint": "MediaWiki parse", "api_url": api, "fetched_at": observed,
            "request_id": request_id, "requested": len(wanted), "returned": len(rows),
            "missing_ids": sorted(p for p, r in done.items() if not r.get("text")),
            "invalid_ids": [], "asked_this_run": asked,
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in sorted(rows, key=lambda r: str(r.get("page"))):
                out.write(json.dumps({**row, "pulled_at": observed, "api_url": api,
                                      "request_id": request_id, "source": "gw2_wiki",
                                      "confidence": self.confidence}) + "\n")
        tmp.replace(target)
        return Fetched(path=target, origin=f"{api} parse", upstream_version=f"{len(rows):,} pages")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        pages = 0
        words = 0
        for row in read_rows(path):
            if not row.get("page"):
                continue
            pages += 1
            words += len(str(row.get("text") or "").split())
        result.counts = {"pages": pages, "words": words}
        return result


#: Column headings from the recipe and vendor tables the section renders.  They
#: are headings, not sentences, and flattened they read as stutter.
_TABLE_LABELS = re.compile(
    r"\b(Source|Output qty|Ingredients|Type|Rarity|Req\. level|Discipline|Rating)\.?\s+", re.I)


def tidy(text: str) -> str:
    """The stored sentence, read out for a person.

    The section is stored as the wiki rendered it - record raw, interpret at
    read time - so this can be improved without asking the wiki again.  Mostly
    it is turning a flattened table back into a sentence: the column headings
    ("Source", "Output qty", "Ingredients") are headings, not words anyone says,
    and the same recipe listed once per variant is one recipe to a reader.
    """
    said = _TABLE_LABELS.sub('', text or '')
    said = re.sub(r'\s*\.\s*\.', '.', said)
    said = re.sub(r'\s{2,}', ' ', said)
    seen: list[str] = []
    for part in said.split('. '):
        part = part.strip()
        if part and part not in seen:
            seen.append(part)
    return '. '.join(seen).strip(' .;')


def load_acquisition_text(reference_dir: str | Path) -> dict[str, str]:
    """Page name -> the wiki's sentence, for the plan to read."""
    path = Path(reference_dir) / WikiAcquisitionSource.name / FILENAME
    if not path.is_file():
        return {}
    found: dict[str, str] = {}
    for row in read_rows(path):
        page, text = str(row.get("page") or ""), tidy(str(row.get("text") or ""))
        if page and text:
            found[page] = text
    return found


__all__ = ["WikiAcquisitionSource", "flatten_html", "tidy", "load_acquisition_text", "FILENAME",
           "UNRESOLVED_FILENAME",
           "WANTED_SECTIONS", "MAX_CHARS"]
