"""Peu Research Center: what the community has measured, section by section.

A site the owner already donates to, which publishes the thing no database
has: how much gold an hour a node farm actually returns, what a node is worth
per gather, what a hero's choice chest gives, what a currency is worth in gold.
Measured by players, over thousands of samples.

Nothing reads it on a screen yet, and nothing should be invented to.  It is a
cross-check and a seed list: the alt-parking work needs its node list, and the
"your own pace" work needs something to compare a measured pace against.

**How the endpoints were found.**  The site has no published API; it has one it
uses for itself.  Every URL below was taken from the site's own page requests
on 2026-09-13, watched in a browser one page at a time, and each is recorded in
the dataset's header so that what was asked is never a matter of memory.  The
route list in the project's own repository agrees with them.

Two of the names could not have been guessed from the page addresses - the page
is ``/exchangeables/writ-of-dragons-end`` and the request is ``Writ of
Dragon's End`` - which is why they are written down rather than derived.

**When.**  Once, and again at every game update - never on a weekly clock (block 41,
section 6; his 163, and his rule of 28 September: a site only for what the game does
not publish, read once and at a game update).  ONE place asks: the refresh job's own
source below, under the rule of every reference source a game update touches - due
when the game build differs from the one its copy was read under, and daily for the
seven days after an update, since the community's measured numbers can move in the
days after a patch.  A pull is thirty-three requests, so an update costs 33 at the
update and 33 a day for the seven days after it.  The puller's weekly lane went.

**How politely.**  One request every two seconds, and a stand-off the moment the
site says 429 or 5xx: the rest of that pass waits for the next.

**And when it does not answer at all** (block 42, section 1(b); question 226): a
pass gives up after three pages in a row that do not answer - refused or timed out,
each after its five tries - and says so; the next pass starts over.  A site that
refuses at once cost a pass 709 s of 165 tries, and one that takes the connection
and never answers would have held the refresh job about 2.8 hours; now 15 tries.
A page that answers, whatever it answers, starts the count again.

**And provably politely.**  Every request writes a line in the refresh job's log
- url, status, bytes, seconds, and which page it was for - so the pacing is
read off the clock in the log rather than taken on trust.  The first pull, on
2026-09-13, was made from a one-off script whose logging never reached a file,
and thirty-three requests to somebody else's site left no record anywhere; the
line is written by the reader itself, so it does not depend on who built the
downloader or how that process was started.

**The same bytes for the same data.**  Each page's file records when it was read and
the game build it was read under; the dataset assembled from them carries neither,
nor a request id, and writes its keys in order - so a read that brought the same
figures makes the same file, is "unchanged" to the refresh job, and is never adopted
or published as new (its manifest entry still takes the build it was read under).
"""

from __future__ import annotations

from ..words import counted, number_words

import datetime as _dt
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import quote

from gw2api.observability import fields, get_logger
from gw2api.settings import Settings
from gw2api.storage import write_json_atomically, replace_patiently

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows

BASE = "https://peuresearchcenter.com/api"
FILENAME = "peu-research.jsonl"
CACHE_DIRNAME = "peu-research"

#: What every row says about where it came from.  The site's figures are
#: community measurements, not the game's own numbers, and a plan that ever
#: quotes one must say so.
PROVENANCE = "Peu Research Center, measured by the community"

#: The site's own defaults, as its pages ask: value the drops at the sell price
#: less the 15% the trading post takes.
SELL = "sell_price"
TAX = "0.85"

#: The glyph set the node-farms page asks with by default.
GLYPHS = ["Scavenger", "Unbound", "Volatility", "Watchknight", "Forester", "Herbalist",
          "Leatherworker", "Prospector", "Tailor", "Bounty"]

#: A pass gives up after this many pages in a row that do not answer - refused or timed out, each after its tries
#: (block 42, section 1(b); question 226).  Not a setting: what a site that is down costs the refresh job's pass.
SILENT_PAGES_GIVE_UP = 3
#: ...and says so in its status words, after the pages it TRIED - "3 of 33 pages tried, none answered; gave up after
#: three in a row; tried again at the next pass" (block 43, section 1(g); his 247: it said "33 pages of 33 could not
#: be read" when 3 were tried); the next pass starts over.
GAVE_UP = f"gave up after {number_words(SILENT_PAGES_GIVE_UP)} in a row; tried again at the next pass"


@dataclass(frozen=True)
class Page:
    """One request: which section it belongs to, what it is about, and its URL."""

    section: str
    key: str
    url: str

    @property
    def filename(self) -> str:
        safe = "".join(c if c.isalnum() else "-" for c in self.key).strip("-").lower()
        return f"{safe or 'all'}.json"


def _listed(values: Iterable[str]) -> str:
    """A JSON array in the path, as the site's own requests write it."""
    return quote(json.dumps(list(values), separators=(",", ":")), safe="[],")


#: The currencies whose page asks the exchangeables endpoint: "what is this
#: worth in gold".  Fifteen of the seventeen currency pages; Spirit Shards and
#: Research Notes have endpoints of their own, below.
CURRENCIES: tuple[str, ...] = (
    "Airship Part", "Bandit Crest", "Calcified Gasp", "Imperial Favor", "Jade Sliver",
    "Laurel", "Ley Line Crystal", "Lump of Aurillium", "Pinch of Stardust", "Static Charge",
    "Trade Contract", "Tyrian Defense Seal", "Unbound Magic", "Ursus Oblige", "Volatile Magic",
)

#: The things a page offers to exchange for something else.
EXCHANGEABLES: tuple[str, ...] = (
    "Curious Lowland Honeycomb", "Curious Mursaat Currency", "Dragonite Ore",
    "Empyreal Fragment", "Fine Rift Essence", "Masterwork Rift Essence",
    "Pile of Bloodstone Dust", "Rare Rift Essence", "Writ of Dragon's End",
    "Writ of Echovald Wilds", "Writ of New Kaineng City", "Writ of Seitung Province",
)

#: What the research-note page filters by, exactly as it asks.
RESEARCH_NOTE_FILTERS = ["Crafting", "TP", "Armorsmith", "Artificer", "Chef", "Huntsman",
                         "Jeweler", "Leatherworker", "Scribe", "Tailor", "Weaponsmith",
                         "Consumable", "Armor", "Weapon", "Back", "Trinket"]


def pages() -> tuple[Page, ...]:
    """Every request one pull makes, in the order it makes them."""
    found: list[Page] = [
        Page("node-farms", "all", f"{BASE}/benchmarks/node-farms/{_listed(GLYPHS)}/[]/{SELL}/{TAX}"),
        Page("nodes", "all", f"{BASE}/benchmarks/nodes/[]/{SELL}/{TAX}"),
        Page("heros-choice-chests", "all", f"{BASE}/benchmarks/heros-choice-chests/[]/{SELL}/{TAX}"),
        Page("salvageables", "all", f"{BASE}/tools/salvageables/{SELL}/{TAX}"),
    ]
    for name in CURRENCIES:
        found.append(Page("currencies-to-gold", name,
                          f"{BASE}/exchangeables/{quote(name)}/[]/{SELL}/{TAX}"))
    found.append(Page("currencies-to-gold", "Spirit Shards",
                      f"{BASE}/currencies/spirit-shards/buy_price/{SELL}/{TAX}"))
    found.append(Page("currencies-to-gold", "Research Note",
                      f"{BASE}/currencies/research-note/buy_price/{_listed(RESEARCH_NOTE_FILTERS)}/null"))
    for name in EXCHANGEABLES:
        found.append(Page("exchangeables", name,
                          f"{BASE}/exchangeables/{quote(name)}/[]/{SELL}/{TAX}"))
    return tuple(found)


SECTIONS: tuple[str, ...] = ("node-farms", "nodes", "heros-choice-chests", "salvageables",
                             "currencies-to-gold", "exchangeables")


def _quiet_downloader() -> Any:
    """The downloader's own logger, turned down to warnings.

    The lane writes the request line itself, with the page it was for; leaving
    the downloader's identical line on would put every request in the log
    twice.  Warnings - a retry, a refusal - still come through.
    """
    quiet = get_logger("gw2app.peu.http")
    quiet.setLevel(logging.WARNING)
    return quiet


# ------------------------------------------------------------- the reader --

class PeuReader:
    """The one reader of the site: the refresh job's source, one page every two seconds.

    It asks every page in turn - the 33 of ``pages()`` - writes each answer to its own file with the moment it was
    read and the game build it was read under, and stands off for the rest of the pass the moment the site says 429
    or 5xx.  What could not be read is named, and the pass is then a failure the refresh job writes down: nothing is
    assembled out of half a read.
    """

    #: The site is one person's, and a whole pull is thirty-three requests.
    SECONDS_BETWEEN = 2.0

    def __init__(self, settings: Settings, *, http: HttpClient | None = None, logger: Any = None) -> None:
        self.settings = settings
        self.log = logger or get_logger("refresh")
        self.http = http or HttpClient.from_settings(settings, throttle_seconds=self.SECONDS_BETWEEN,
                                                    logger=_quiet_downloader())
        self.root = Path(settings.reference.directory) / CACHE_DIRNAME
        self.requests = 0
        self.errors = 0
        self.last_error: str | None = None
        #: Why the rest of the pass was not asked: the site said 429 or 5xx.
        self.stood_off = ""
        #: Pages in a row that got no answer at all - refused or timed out (block 42, section 1(b)).
        self.silent_in_a_row = 0
        #: Why the rest of the pass was not asked: SILENT_PAGES_GIVE_UP pages in a row did not answer (GAVE_UP).
        self.gave_up = ""
        #: The pages this pass asked for, and those of them it read and kept; the ones asked and not read, by name -
        #: what the status words count (block 43, section 1(g)).
        self.tried = 0
        self.answered = 0
        self.not_read: list[str] = []

    def path_of(self, page: Page) -> Path:
        return self.root / page.section / page.filename

    def fetch_one(self, page: Page, build: int | None) -> bool:
        """Ask for one page and keep it.  False when the site would not answer.

        Every outcome is logged, success or not, before anything is decided
        about it: the log is the record of what was asked of somebody else's
        site and how long they took to answer.
        """
        started = time.monotonic()
        try:
            response = self.http.get(page.url)
        except Exception as exc:  # noqa: BLE001 - one page's failure is not the pass's
            self._log_request(page, started, status="error", reason=str(exc))
            self.errors += 1
            self.last_error = f"{page.section}/{page.key}: {exc}"
            if any(code in str(exc) for code in ("429", "500", "502", "503", "504")):
                self.stood_off = str(exc)[:160]
                self.log.warning("peu standing off %s", fields(reason=str(exc)[:120],
                                                               note="the rest of this pass waits for the next"))
            elif getattr(exc, "status", None) is None:
                # No answer at all - refused or timed out, after the downloader's own tries.
                self.silent_in_a_row += 1
            else:
                # The site answered (a refusal, a page it does not have): it is there.
                self.silent_in_a_row = 0
            return False
        self.silent_in_a_row = 0
        self.requests += 1
        self._log_request(page, started, status=getattr(response, "status", None),
                          size=len(response.body or b""))
        try:
            body = json.loads(response.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            self.errors += 1
            self.last_error = f"{page.section}/{page.key}: not JSON ({exc})"
            self.log.warning("peu answer was not JSON %s", fields(url=page.url, reason=str(exc)[:120]))
            return False
        path = self.path_of(page)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomically(path, {
            "section": page.section, "key": page.key, "url": page.url,
            "fetched_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
            # The game build it was read under (block 41, section 6): what a read at the next update is measured by.
            "read_under_build": build,
            "source": PROVENANCE, "confidence": "estimated", "data": body,
        })
        return True

    def read_all(self, build: int | None) -> list[str]:
        """Every page, in order; the ones not read ("section/key"), or none.  The rest of the pass is not asked once
        the site stood us off, or once SILENT_PAGES_GIVE_UP pages in a row did not answer at all."""
        missed: list[str] = []
        self.log.info("peu reading %s", fields(pages=len(pages()), every=f"{self.SECONDS_BETWEEN:g}s", build=build))
        for page in pages():
            if self.stood_off or self.gave_up:
                missed.append(f"{page.section}/{page.key}")
                continue
            self.tried += 1
            if self.fetch_one(page, build):
                self.answered += 1
            else:
                missed.append(f"{page.section}/{page.key}")
                self.not_read.append(f"{page.section}/{page.key}")
                if self.silent_in_a_row >= SILENT_PAGES_GIVE_UP:
                    self.gave_up = GAVE_UP
                    self.log.warning("peu giving up %s", fields(pages=self.silent_in_a_row, note=GAVE_UP,
                                                                last=(self.last_error or "")[:120]))
        return missed

    def _log_request(self, page: Page, started: float, *, status: Any = None,
                     size: int | None = None, reason: str = "") -> None:
        """One line per request: url, status, bytes, seconds and which page it was for."""
        self.log.info("peu %s", fields(page=f"{page.section}/{page.key}", url=page.url,
                                       status=status if status is not None else "?",
                                       bytes=size, seconds=round(time.monotonic() - started, 3),
                                       reason=reason[:120]))


def tried_words(reader: PeuReader) -> str:
    """A pass that did not read every page, in the words the refresh job writes down and the health page shows - the
    pages TRIED counted, never the untried ones (block 43, section 1(g); his 247): "Peu Research Center: 3 of 33 pages
    tried, none answered; gave up after three in a row; tried again at the next pass - not read: node-farms/all,
    nodes/all, heros-choice-chests/all"."""
    answered = "none answered" if not reader.answered else f"{reader.answered:,} answered"
    why = reader.gave_up or (f"standing off: {reader.stood_off}" if reader.stood_off else
                             reader.last_error or "no answer")
    named = reader.not_read
    return (f"Peu Research Center: {reader.tried:,} of {len(pages())} pages tried, {answered}; {why}"
            + (f" - not read: {', '.join(named[:6])}{'...' if len(named) > 6 else ''}" if named else ""))


# ------------------------------------------------------------- the source --

class PeuResearchSource(ReferenceSource):
    """The site's 33 pages, read by the refresh job alone at a game update, assembled into one dataset."""

    name = "peu-research"
    kind = "http"
    group = "web"
    confidence = "estimated"
    description = "community benchmarks: node farms, nodes, chests, salvage, currency values (Peu Research Center)"
    live_filename = FILENAME
    #: Never on a clock (block 41, section 6; his 163): once, and again when the game build changes - and daily for
    #: the seven days after an update, the rule of every source an update touches (pipeline.py
    #: DAILY_AFTER_A_BUILD_CHANGE_DAYS) - the maps-without-tiles way.  Zero: only then, or with --force.
    default_cadence_days = 0
    refresh_on_game_build = True
    default_auto_adopt = True

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def cache_root(self, settings: Settings) -> Path:
        return Path(settings.reference.directory) / CACHE_DIRNAME

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        """Read the 33 pages - the one place Compass asks the site anything - then assemble them.

        Each page is read under the game build this computer last wrote down; a page that could not be read makes
        the pass a failure the refresh job writes down, and nothing is assembled out of half a read.
        """
        from ..pipeline import read_last_build

        build = read_last_build(settings)
        reader = PeuReader(settings, http=self.http)
        missed = reader.read_all(build)
        if missed:
            raise RefreshError(tried_words(reader))
        return self.assemble(staging, settings)

    def assemble(self, staging: Path, settings: Settings) -> Fetched:
        """The page files as one dataset, the same bytes for the same figures: no read time, no build, no request id,
        the keys in order.  Where a page file is missing it is named in the header rather than passed over."""
        staging.mkdir(parents=True, exist_ok=True)
        root = self.cache_root(settings)
        rows: list[dict[str, Any]] = []
        asked: list[str] = []
        missing: list[str] = []
        per_section: dict[str, int] = {}
        for page in pages():
            asked.append(page.url)
            path = root / page.section / page.filename
            if not path.is_file():
                missing.append(f"{page.section}/{page.key}")
                continue
            try:
                held = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                missing.append(f"{page.section}/{page.key}")
                continue
            rows.append({
                "section": page.section, "key": page.key,
                "rows": _count(held.get("data")),
                "data": held.get("data"),
                "url": page.url,
                "source": "peu_research", "provenance": PROVENANCE,
                "confidence": self.confidence,
            })
            per_section[page.section] = per_section.get(page.section, 0) + 1
        if not rows:
            raise RefreshError("no page of Peu Research Center is on this computer to assemble")
        target = staging / FILENAME
        header = {HEADER_KEY: {
            "endpoint": "Peu Research Center", "api_url": BASE, "requested": len(asked), "returned": len(rows),
            "missing_ids": missing, "invalid_ids": [],
            "provenance": PROVENANCE,
            # Every URL asked, so what was asked is never a matter of memory.
            # They were discovered from the site's own page requests on
            # 2026-09-13; the site publishes no API of its own.
            "urls": asked,
            "sections": per_section,
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8", newline="\n") as out:
            out.write(stable(header) + "\n")
            for row in rows:
                out.write(stable(row) + "\n")
        replace_patiently(tmp, target)
        return Fetched(path=target, origin=BASE, upstream_version=f"{len(rows):,} pages")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            header = read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        counts: dict[str, int] = {"pages": 0, "measurements": 0}
        empty: list[str] = []
        for row in read_rows(path):
            section = str(row.get("section") or "")
            counts["pages"] += 1
            counts[section] = counts.get(section, 0) + 1
            measured = int(row.get("rows") or 0)
            counts["measurements"] += measured
            if not measured:
                empty.append(f"{section}/{row.get('key')}")
        result.counts = counts
        result.version = f"{counts['pages']} pages"
        if empty:
            # A name the site does not know answers with nothing, and a page
            # that answers with nothing is a name that was guessed rather than
            # discovered.  Two or three is a section the site has emptied; a
            # dozen is a mistake in the list.
            result.problems.append(
                f"{counted(len(empty), 'page')} came back with no measurements at all: "
                + ", ".join(empty[:6]) + ("..." if len(empty) > 6 else ""))
        return result


def stable(value: Any) -> str:
    """One line of the dataset, the same bytes for the same figures: keys in order, no spaces to drift."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _count(data: Any) -> int:
    """How many measurements one answer carries, whatever shape it came in."""
    if isinstance(data, list):
        return len(data)
    if isinstance(data, Mapping):
        inner = data.get("data") if isinstance(data.get("data"), list) else None
        if inner is not None:
            return len(inner)
        return sum(len(v) for v in data.values() if isinstance(v, list)) or len(data)
    return 0


def load_peu(reference_dir: str | Path) -> dict[str, list[dict[str, Any]]]:
    """The adopted dataset, by section, for whoever comes to read it."""
    path = Path(reference_dir) / PeuResearchSource.name / FILENAME
    if not path.is_file():
        return {}
    found: dict[str, list[dict[str, Any]]] = {}
    for row in read_rows(path):
        found.setdefault(str(row.get("section") or ""), []).append(row)
    return found


__all__ = ["PeuResearchSource", "PeuReader", "Page", "pages", "load_peu", "stable",
           "SECTIONS", "PROVENANCE", "BASE", "FILENAME", "CACHE_DIRNAME", "CURRENCIES",
           "EXCHANGEABLES", "GLYPHS"]
