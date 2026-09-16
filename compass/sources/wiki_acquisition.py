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
from gw2api.storage import write_json_atomically, replace_patiently

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from gw2api.observability import get_logger

from .arenanet import HEADER_KEY, read_header, read_rows
from .wiki import DEFAULT_WIKI_API, PROGRESS_FILENAME, _load_json
from .wiki_requirements import SemanticAsk, pages_changed_since, since_date

FILENAME = "acquisition.jsonl"

#: Where the walk leaves the list of things it could not place.
UNRESOLVED_FILENAME = "unresolved.json"

#: The section headings worth reading, in the order they are preferred.  A page
#: that has none of them contributes nothing rather than a guess.
WANTED_SECTIONS: tuple[str, ...] = ("Acquisition", "Acquisitions", "Obtaining", "Source", "Sources")

#: Read only when a page has none of the above.  An achievement or collection
#: page has no Acquisition section at all, and what it needs before it counts is
#: written in its Notes: "To unlock this collection, you need to loot a victory
#: chest from any of the available Raid encounters."  On an item page Notes is
#: trivia, which is why it is the fallback and never the first choice.
FALLBACK_SECTIONS: tuple[str, ...] = ("Notes",)

#: How much of the section to keep.  The whole of it, near enough: the
#: principle here is record raw and interpret at read time, and six hundred
#: characters broke it - Elegy Mosaic's section is 2,388, of which the first six
#: hundred are a table of ten chests and the part saying what to go and do
#: begins at 1,100.  What a plan line *shows* is cut down at read time, where it
#: can be improved without asking the wiki again.
MAX_CHARS = 3000

#: Bumped when what is kept per page changes, so a pull is not seeded from a
#: copy gathered under the old rule and left as it was.
#: 1 - the first six hundred characters of the section.
#: 2 - the section, near enough whole (2026-09-12).
RECORD_VERSION = "2"

_TAGS = re.compile(r"<[^>]+>")
#: A script or style element's *body* is not words.  Stripping the tags and
#: keeping what is between them put four hundred characters of the game-link
#: widget's JavaScript into the middle of every waypoint the wiki mentions.
_SCRIPTS = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.I | re.S)
#: The page's own table of contents, which is navigation and not content.
_TOC = re.compile(r"<div[^>]+(id|class)=\"[^\"]*toc[^\"]*\"[^>]*>.*?</div>", re.I | re.S)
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
    text = _SCRIPTS.sub(" ", raw)
    text = _TOC.sub(" ", text)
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
    #: A top-up of the pages edited since the last pull: weekly, at every game
    #: update, and daily for the fortnight after one, because the wiki is
    #: filled in over days rather than in the first hour.
    default_cadence_days = 7
    default_auto_adopt = True
    refresh_on_game_build = True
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
        for wanted in WANTED_SECTIONS + FALLBACK_SECTIONS:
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

    def changed_since(self, live: Path, settings: Settings) -> set[str]:
        """Pages the wiki has edited since the copy in use was pulled.

        They are the ones worth reading again; the other three thousand are
        the same words they were last week.  An empty answer - no copy, no
        date, or a wiki that would not say - means read everything, which is
        what this did before.
        """
        try:
            since = since_date(read_header(live).get("fetched_at"))
        except (OSError, ValueError, json.JSONDecodeError):
            return set()
        if not since:
            return set()
        http, api = self._api(settings)
        return pages_changed_since(SemanticAsk(http, api), since)

    def seed_from(self, live: Path, staging: Path, skip: set[str] | None = None) -> int:
        """Take the pages the copy in use already holds, so they are not re-read.

        Progress lives in the staging folder, and every successful adoption
        clears it.  Without this, adding eight names to the list costs the whole
        pull again - three thousand pages and an hour and a half of the wiki's
        time to fetch what is already on disk.  Returns how many were taken.

        ``skip`` is the top-up: a page the wiki has edited is not credited, so
        the fetch below reads it again and its words replace the old ones.
        """
        skip = skip or set()
        if not live.is_file():
            return 0
        try:
            header = read_header(live)
        except (OSError, ValueError, json.JSONDecodeError):
            return 0
        if str(header.get("record_version") or "1") != RECORD_VERSION:
            # The copy in use keeps less of each page than this code now does.
            # Crediting it would leave every page short for good.
            return 0
        progress_path = staging / PROGRESS_FILENAME
        progress = _load_json(progress_path) or {"request_id": new_request_id(), "done": {}}
        done: dict[str, Any] = progress.setdefault("done", {})
        taken = 0
        #: The pages of this copy the wiki has edited since, which the fetch asks
        #: for again - not every page the wiki edited in that time.
        edited: set[str] = set()
        self.edited_in_copy = 0
        try:
            rows = list(read_rows(live))
        except (OSError, ValueError):
            return 0
        for row in rows:
            if str(row.get("page") or "") in skip:
                edited.add(str(row.get("page")))
            page = str(row.get("page") or "")
            if not page or page in done or page in skip:
                continue
            done[page] = {"page": page, "section": str(row.get("section") or ""),
                          "text": str(row.get("text") or ""), "seeded": True}
            taken += 1
        # A page the copy holds nothing for was asked and answered with nothing;
        # the header is where that is recorded, and it is worth keeping too.
        for page in header.get("missing_ids") or ():
            page = str(page)
            if page and page not in done and page not in skip:
                done[page] = {"page": page, "section": "", "text": "", "seeded": True}
                taken += 1
        self.edited_in_copy = len(edited - set(done))
        if taken:
            write_json_atomically(progress_path, progress)
        return taken

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        """Read every page on the list, keeping what is already read.

        Resumable page by page: an interrupted run carries on rather than asking
        the wiki for the same two hundred pages again.  When nothing at all is
        staged - the ordinary case after a successful adoption cleared it - the
        copy already in use is read back first, so the same rule holds across
        runs and not only within one.
        """
        staging.mkdir(parents=True, exist_ok=True)
        progress_path = staging / PROGRESS_FILENAME
        changed: set[str] = set()
        if not progress_path.is_file():
            live = Path(settings.reference.directory) / self.name / self.live_filename
            changed = self.changed_since(live, settings) if live.is_file() else set()
            taken = self.seed_from(live, staging, skip=changed)
            if taken:
                get_logger("reference").info(
                    "wiki acquisition: %d page(s) taken from the copy in use, %d re-read "
                    "because the wiki has edited them; asking only for the rest",
                    taken, getattr(self, "edited_in_copy", 0))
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
            "record_version": RECORD_VERSION, "max_chars": MAX_CHARS,
            "re_read_because_edited": sorted(p for p in changed if p in done),
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in sorted(rows, key=lambda r: str(r.get("page"))):
                out.write(json.dumps({**row, "pulled_at": observed, "api_url": api,
                                      "request_id": request_id, "source": "gw2_wiki",
                                      "confidence": self.confidence}) + "\n")
        replace_patiently(tmp, target)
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


#: The subsection that says what he does, as against what a thing drops out of.
#: Both are true; only one of them is an instruction.
_ACTIVITY_FIRST: tuple[str, ...] = ("Rewarded by", "Rewarded from", "Earned by", "Obtained from")

#: Column headings from the recipe and vendor tables the section renders.  They
#: are headings, not sentences, and flattened they read as stutter - but only
#: where a heading actually sits: at the start, or after a full stop or a
#: semicolon, and followed by another heading.  Deleting them wherever they
#: appear turned "The main source of Pristine Fractal Relics" into "The main of
#: Pristine Fractal Relics".
_HEADING = r"Source|Output qty|Ingredients|Type|Rarity|Req\. level|Discipline|Rating"
_TABLE_LABELS = re.compile(
    rf"(?:(?<=^)|(?<=\. )|(?<=; ))(?:(?:{_HEADING})\.?\s+){{2,}}", re.I)

#: The page's table of contents, as it comes out flattened.  189 of the 3,020
#: sentences on disk begin with one, and the rotation that puts the activity
#: first cuts inside it in seventeen of them.
_TOC_TEXT = re.compile(
    r"^\s*Contents\.?\s*(?:\d+(?:\.\d+)*\s+[^.;]{1,60}[.;]?\s*){2,}", re.I)

#: The same table of contents after the activity-first rotation has moved it
#: into the middle: "Rewarded by; 1.4 Sold by; 1.5 Achievements; Acquisition."
#: A numbered heading is navigation wherever it sits.
_TOC_ENTRIES = re.compile(r"(?:(?:^|[;.])\s*\d+(?:\.\d+)+\s+[^.;]{1,60})+\s*[;.]?", re.I)

#: And the run of them a page opens with, where the numbers are separated by
#: nothing at all: "1 Acquisition 1.1 Overview Acquisition. Overview. Up to 77".
#: Two or more numbered headings in a row, at the very start, are a contents
#: list; one number at the start of a sentence is a quantity and is left alone.
_TOC_LEAD = re.compile(r"^\s*(?:\d+(?:\.\d+)*\s+[A-Za-z][\w' -]{0,40}\s*){2,}", re.I)

#: What the wiki's editors say to each other, which is not an answer to
#: "where does this come from".
_EDITOR_NOTES = re.compile(
    r"\[\s*(verification requested|citation needed|clarification needed|dead link|sic)\s*\]",
    re.I)

#: The body of the game-link widget's script, for everything stored before it
#: was dropped at fetch time.
_SCRIPT_TEXT = re.compile(r"!function\(\).*?(?=\s(?:in|and|at|to|near|,)\s|$)", re.S)


def tidy(text: str) -> str:
    """The stored sentence, read out for a person.

    The section is stored as the wiki rendered it - record raw, interpret at
    read time - so this can be improved without asking the wiki again.  Mostly
    it is turning a flattened table back into a sentence: the column headings
    ("Source", "Output qty", "Ingredients") are headings, not words anyone says,
    and the same recipe listed once per variant is one recipe to a reader.
    """
    said = _TOC_TEXT.sub('', text or '')
    said = _TOC_ENTRIES.sub(' ', said)
    said = _TOC_LEAD.sub('', said)
    said = _SCRIPT_TEXT.sub('', said)
    said = _EDITOR_NOTES.sub(' ', said)
    said = _TABLE_LABELS.sub('', said)
    # "Rewarded by." on its own is a heading, and a heading introduces something.
    said = re.sub(r'\b(Rewarded by|Contained in|Gathered from|Dropped by)[\s.:]*[.:]\s*',
                  r'\1: ', said)
    # What he does comes before what it drops out of.  An Elegy Mosaic's section
    # opens with ten chests he has never seen and says "Legendary bounty targets
    # award 4-6" eleven hundred characters later; only the second of those is
    # something he can act on, and a plan line has room for one of them.
    for heading in _ACTIVITY_FIRST:
        at = said.find(heading)
        if at > 0:
            said = said[at:].rstrip(' .;') + '. ' + said[:at].strip(' .;')
            break
    said = re.sub(r'\s*\.\s*\.', '.', said)
    said = re.sub(r'\s{2,}', ' ', said)
    seen: list[str] = []
    for part in said.split('. '):
        part = part.strip()
        if part and part not in seen:
            seen.append(part)
    return '. '.join(seen).strip(' .;:,')


def shorten(said: str, limit: int) -> str:
    """As much of it as fits, cut at a sentence end and never mid-word."""
    said = (said or "").strip()
    if len(said) <= limit:
        return said
    window = said[:limit]
    for end in (". ", "; "):
        at = window.rfind(end)
        if at > limit // 3:
            return window[:at].rstrip(" .;,") + "."
    at = window.rfind(" ")
    return (window[:at] if at > 0 else window).rstrip(" .;,") + "..."


#: How the wiki writes a cap on earning something, in the shapes it actually
#: uses.  Measured against the three pages a plan needs on 2026-09-12:
#:   "Up to 77 Legendary Insights can be acquired per week ..."
#:   "The maximum number of ... obtained from pips in one week ... is 365"
#:   "... which give a total of 15 per day if all dailies ..."
_CAP_SHAPES: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"\bup to ([\d,]+)\b[^.;]{0,90}?\bper (day|week)\b", re.I), "amount", "period"),
    (re.compile(r"\ba total of ([\d,]+) per (day|week)\b", re.I), "amount", "period"),
    (re.compile(r"\bmaximum number of [^.;]{0,80}?\bin one (day|week)\b[^.;]{0,60}?\bis ([\d,]+)",
                re.I), "period", "amount"),
)

#: What a period is worth in days, for turning a cap into a wait.
_PERIOD_DAYS = {"day": 1, "week": 7}


def cap_from(prose: str) -> tuple[int, int, str] | None:
    """The most generous cap a page states, as (amount, days, the sentence).

    A page often states several - the pip track and the weekly matchup chest are
    two different caps on Skirmish Claim Tickets - and the one that matters to
    somebody working towards a total is the largest, because he can have them
    all.  Returns nothing when no sentence states a cap, which leaves the line
    saying his pace has not been measured: true, and better than a number
    nobody wrote down.
    """
    best: tuple[int, int, str] | None = None
    for pattern, first, second in _CAP_SHAPES:
        for found in pattern.finditer(prose or ""):
            groups = {first: found.group(1), second: found.group(2)}
            try:
                amount = int(str(groups["amount"]).replace(",", ""))
            except ValueError:
                continue
            days = _PERIOD_DAYS.get(str(groups["period"]).lower())
            if not amount or not days:
                continue
            sentence = _sentence_around(prose, found.start())
            rate = amount / days
            if best is None or rate > best[0] / best[1]:
                best = (amount, days, sentence)
    return best


#: A table or section heading sitting immediately before the sentence it labels:
#: "Per Week The maximum number of ...", "Overview. Up to 77 ...".
_A_HEADING = re.compile(r"^(?:Per (?:Day|Week|Month)|Overview|Notes|Acquisition|Summary)\b[.:]?\s*",
                        re.I)


def _sentence_around(text: str, at: int) -> str:
    """The one sentence a match sits in, so the line can quote it."""
    start = max(text.rfind(". ", 0, at), text.rfind("; ", 0, at)) + 1
    ends = [e for e in (text.find(". ", at), text.find("; ", at)) if e != -1]
    end = min(ends) if ends else len(text)
    said = text[start:end].strip(" .;")
    # A heading is not part of the sentence it introduces.
    while True:
        shorter = _A_HEADING.sub("", said)
        if shorter == said:
            return said
        said = shorter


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


__all__ = ["WikiAcquisitionSource", "flatten_html", "tidy", "shorten", "cap_from",
           "load_acquisition_text", "FILENAME", "RECORD_VERSION", "PROGRESS_FILENAME",
           "UNRESOLVED_FILENAME",
           "WANTED_SECTIONS", "MAX_CHARS"]
