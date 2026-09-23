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

**How politely.**  One request every two seconds, in a lane of the puller's
process beside the gw2.app one, resumable page by page, and a stand-off the
moment the site says 429 or 5xx.  A whole pull is thirty-three requests; it
takes about a minute of the site's time once a week.

**And provably politely.**  Every request writes a line in the puller's own log
- url, status, bytes, seconds, and which page it was for - so the pacing is
read off the clock in the log rather than taken on trust.  The first pull, on
2026-09-13, was made from a one-off script whose logging never reached a file,
and thirty-three requests to somebody else's site left no record anywhere; the
line is written by the lane itself now, so it does not depend on who built the
downloader or how that process was started.
"""

from __future__ import annotations

from ..words import counted

import datetime as _dt
import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping
from urllib.parse import quote

from gw2api.observability import fields, get_logger
from gw2api.provenance import new_request_id
from gw2api.settings import Settings
from gw2api.storage import write_json_atomically, replace_patiently

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows

BASE = "https://peuresearchcenter.com/api"
FILENAME = "peu-research.jsonl"
CACHE_DIRNAME = "peu-research"
STATUS_FILENAME = "peu.json"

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


# --------------------------------------------------------------- the lane --

class PeuLane:
    """The puller's second lane: one Peu page at a time, one every two seconds.

    Resumable in the only way that matters - the cache *is* the progress.  A
    page whose file is younger than the week is skipped, so a run that stops
    half way costs nothing but the pages it had not reached.
    """

    #: The site is one person's, and a whole pull is thirty-three requests.
    SECONDS_BETWEEN = 2.0
    #: How long a cached page is believed before it is asked for again.
    EVERY_DAYS = 7.0
    #: A stand-off when the site says it has had enough, doubling to an hour.
    BACKOFF_SECONDS = 300.0
    MAX_BACKOFF_SECONDS = 3600.0

    def __init__(self, settings: Settings, *, http: HttpClient | None = None, logger: Any = None) -> None:
        self.settings = settings
        self.log = logger or get_logger("gw2app")
        self.http = http or HttpClient.from_settings(settings, throttle_seconds=self.SECONDS_BETWEEN,
                                                    logger=_quiet_downloader())
        self.root = Path(settings.reference.directory) / CACHE_DIRNAME
        self.state_dir = Path(settings.storage.state_directory) / "gw2app"
        self.requests = 0
        self.errors = 0
        self.last_error: str | None = None
        self.working = False
        self.done_this_pass = 0
        self.backoff_until = 0.0
        self._backoff = self.BACKOFF_SECONDS

    # -- where a page lives -------------------------------------------------

    def path_of(self, page: Page) -> Path:
        return self.root / page.section / page.filename

    def due(self, now: _dt.datetime | None = None) -> list[Page]:
        """The pages worth asking for: never read, or read more than a week ago."""
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        wanted = []
        for page in pages():
            path = self.path_of(page)
            if not path.is_file():
                wanted.append(page)
                continue
            age = now - _dt.datetime.fromtimestamp(path.stat().st_mtime, tz=_dt.timezone.utc)
            if age.total_seconds() >= self.EVERY_DAYS * 86400:
                wanted.append(page)
        return wanted

    # -- one page -----------------------------------------------------------

    def fetch_one(self, page: Page) -> bool:
        """Ask for one page and keep it.  False when the site would not answer.

        Every outcome is logged, success or not, before anything is decided
        about it: the log is the record of what was asked of somebody else's
        site and how long they took to answer.
        """
        started = time.monotonic()
        try:
            response = self.http.get(page.url)
        except Exception as exc:  # noqa: BLE001 - one page's failure is not the lane's
            self._log_request(page, started, status="error", reason=str(exc))
            self.errors += 1
            self.last_error = f"{page.section}/{page.key}: {exc}"
            if any(code in str(exc) for code in ("429", "500", "502", "503", "504")):
                self._stand_off(str(exc))
            return False
        self.requests += 1
        self._log_request(page, started, status=getattr(response, "status", None),
                          size=len(response.body or b""))
        try:
            body = json.loads(response.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            self.errors += 1
            self.last_error = f"{page.section}/{page.key}: not JSON ({exc})"
            self.log.warning("peu answer was not JSON %s",
                             fields(url=page.url, reason=str(exc)[:120]))
            return False
        path = self.path_of(page)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomically(path, {
            "section": page.section, "key": page.key, "url": page.url,
            "fetched_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
            "source": PROVENANCE, "confidence": "estimated", "data": body,
        })
        self._backoff = self.BACKOFF_SECONDS
        return True

    def _log_request(self, page: Page, started: float, *, status: Any = None,
                     size: int | None = None, reason: str = "") -> None:
        """One line per request, the same facts the gw2.app lane's lines carry."""
        self.log.info("peu %s", fields(page=f"{page.section}/{page.key}", url=page.url,
                                       status=status if status is not None else "?",
                                       bytes=size, seconds=round(time.monotonic() - started, 3),
                                       reason=reason[:120]))

    def _stand_off(self, reason: str) -> None:
        self.backoff_until = time.monotonic() + self._backoff
        self.log.warning("peu lane standing off %s", fields(seconds=self._backoff, reason=reason[:120]))
        self._backoff = min(self._backoff * 2, self.MAX_BACKOFF_SECONDS)

    # -- the loop -----------------------------------------------------------

    def run(self, stop: threading.Event) -> None:
        """Wake, ask for whatever is due, one page every two seconds, sleep."""
        self.log.info("peu lane starting %s", fields(pages=len(pages()),
                                                     every=f"{self.SECONDS_BETWEEN:g}s"))
        while not stop.is_set():
            try:
                self._one_pass(stop)
            except Exception as exc:  # noqa: BLE001 - the lane outlives one bad pass
                self.errors += 1
                self.last_error = str(exc)
                self.log.warning("peu lane pass failed: %s", exc)
            self.write_status()
            if stop.wait(3600.0):
                return

    def _one_pass(self, stop: threading.Event) -> None:
        due = self.due()
        self.done_this_pass = 0
        if not due:
            self.working = False
            self.write_status()
            return
        self.working = True
        self.write_status()
        self.log.info("peu lane %s", fields(due=len(due)))
        for page in due:
            if stop.is_set():
                break
            wait = self.backoff_until - time.monotonic()
            if wait > 0:
                if stop.wait(min(wait, 60.0)):
                    break
                continue
            if self.fetch_one(page):
                self.done_this_pass += 1
            self.write_status()
            if stop.wait(self.SECONDS_BETWEEN):
                break
        self.working = False
        self.write_status()

    # -- what the health window shows --------------------------------------

    def status(self) -> dict[str, Any]:
        total = len(pages())
        cached = sum(1 for page in pages() if self.path_of(page).is_file())
        newest = max((self.path_of(p).stat().st_mtime for p in pages() if self.path_of(p).is_file()),
                     default=None)
        return {
            "working": self.working,
            "pages": total,
            "done": cached,
            "fetched_this_pass": self.done_this_pass,
            "seconds_between": self.SECONDS_BETWEEN,
            "requests": self.requests,
            "errors": self.errors,
            "last_error": self.last_error,
            "checked_at": (_dt.datetime.fromtimestamp(newest, tz=_dt.timezone.utc).isoformat()
                           if newest else None),
            "standing_off": max(0.0, self.backoff_until - time.monotonic()) or None,
        }

    def write_status(self) -> Path:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        return write_json_atomically(self.state_dir / STATUS_FILENAME, self.status())


def read_status(settings: Settings) -> dict[str, Any] | None:
    path = Path(settings.storage.state_directory) / "gw2app" / STATUS_FILENAME
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------- the source --

class PeuResearchSource(ReferenceSource):
    """The cache the lane fills, assembled into one dataset and adopted weekly."""

    name = "peu-research"
    kind = "http"
    group = "web"
    confidence = "estimated"
    description = "community benchmarks: node farms, nodes, chests, salvage, currency values (Peu Research Center)"
    live_filename = FILENAME
    #: A week, matching the lane's own clock: the site's figures move when
    #: somebody submits more samples, not by the hour.
    default_cadence_days = 7
    default_auto_adopt = True

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def cache_root(self, settings: Settings) -> Path:
        return Path(settings.reference.directory) / CACHE_DIRNAME

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        """Assemble what the lane has cached.  This asks the site for nothing.

        The lane in the puller does the asking, one page every two seconds; by
        the time this runs the answers are on disk.  Where a page has never been
        fetched it is named in the header rather than passed over in silence.
        """
        staging.mkdir(parents=True, exist_ok=True)
        root = self.cache_root(settings)
        request_id = new_request_id()
        observed = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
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
                "pulled_at": held.get("fetched_at") or observed,
                "request_id": request_id,
                "source": "peu_research", "provenance": PROVENANCE,
                "confidence": self.confidence,
            })
            per_section[page.section] = per_section.get(page.section, 0) + 1
        if not rows:
            raise RefreshError(
                "nothing from Peu Research Center is cached yet; the puller's lane fetches it one "
                "page every two seconds, and this assembles what it has")
        target = staging / FILENAME
        header = {HEADER_KEY: {
            "endpoint": "Peu Research Center", "api_url": BASE, "fetched_at": observed,
            "request_id": request_id, "requested": len(asked), "returned": len(rows),
            "missing_ids": missing, "invalid_ids": [],
            "provenance": PROVENANCE,
            # Every URL asked, so what was asked is never a matter of memory.
            # They were discovered from the site's own page requests on
            # 2026-09-13; the site publishes no API of its own.
            "urls": asked,
            "sections": per_section,
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in rows:
                out.write(json.dumps(row, default=str) + "\n")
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
        result.version = str(header.get("fetched_at") or "")[:10]
        if empty:
            # A name the site does not know answers with nothing, and a page
            # that answers with nothing is a name that was guessed rather than
            # discovered.  Two or three is a section the site has emptied; a
            # dozen is a mistake in the list.
            result.problems.append(
                f"{counted(len(empty), 'page')} came back with no measurements at all: "
                + ", ".join(empty[:6]) + ("..." if len(empty) > 6 else ""))
        return result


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


__all__ = ["PeuResearchSource", "PeuLane", "Page", "pages", "load_peu", "read_status",
           "SECTIONS", "PROVENANCE", "BASE", "FILENAME", "CACHE_DIRNAME", "CURRENCIES",
           "EXCHANGEABLES", "GLYPHS"]
