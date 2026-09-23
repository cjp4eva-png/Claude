"""The gw2.app puller: a background job that copies, slowly, what gw2.app knows
and the reference store lacks - price history back to 2014, every item's
acquisition and use lists, and a set of small daily feeds.

gw2.app is one person's project with its own rate limiting and no published
terms, so everything goes through this one queue: about one to two requests
a second (``market.gw2app_rate_per_second``), backing off at once on a 429 or
any 5xx, resuming where it left off, never re-fetching what is cached.  It
runs beside the market recorder in its own thread and never blocks it; the
graph uses whatever has arrived and treats the rest as "not pulled yet".

Order of work: items the account holds or watches first, then every tradable
item, then every remaining item; within a group the price history, then the
item page (and, for the first group only, a once-off hourly history of the
last days to check against the recorder).  The small feeds are checked at
the start of every cycle on their own cadence.  A full pass is sized to
finish within about a day.

Every record carries ``source: gw2app``, ``confidence: curated``,
``fetched_at`` and the request id.  Price history is a **third-party-derived
table** kept apart from the recorder's own snapshots (external-data spec
§3.9): different files, different envelope, never merged.
"""

from __future__ import annotations

from .words import counted

import datetime as _dt
import gzip
import json
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from gw2api.clock import Clock, SystemClock
from gw2api.observability import fields, get_logger, lost_log_lines, working_set_mb
from gw2api.provenance import new_request_id
from gw2api.settings import Settings
from gw2api.storage import TROUBLES, write_json_atomically, replace_patiently

from . import shared
from .http import HttpClient, HttpError

BASE_URL = "https://gw2.app/api/v1"
HISTORY_START = 1388534400            # 2014-01-01: the earliest day gw2.app's history reaches
HOURLY_DAYS = 4
#: The small feeds: name -> (path, cadence in days).
FEEDS: dict[str, tuple[str, float]] = {
    "timers": ("/timers?lang=en", 1),
    "wizards-vault-normal": ("/wizards-vault/listings?type=Normal", 1),
    "wizards-vault-featured": ("/wizards-vault/listings?type=Featured", 1),
    "wizards-vault-objectives": ("/wizards-vault/objectives", 1),
    "daily-fractals": ("/daily-fractals", 1),
    "daily-raid-bounties": ("/daily-raid-bounties", 1),
    "daily-map-objectives": ("/daily-map-objectives", 1),
    "daily-festival-objectives": ("/daily-festival-objectives", 1),
    "weekly-rift-hunting": ("/weekly-rift-hunting", 1),
    "daily-crafting": ("/daily-crafting", 1),
    "daily-psna": ("/daily-psna?lang=en", 7),
    "masteries": ("/masteries", 7),
    "currencies": ("/currencies", 7),
    "story": ("/story", 7),
    "maps-browse": ("/maps/browse", 7),
}
#: Item pages refreshed every day regardless of the cache: the Black Lion Chest, whose
#: ``usedIn`` names the current Guaranteed Rotating Item.
DAILY_ITEMS: tuple[int, ...] = (20316,)
BLACK_LION_STATUETTE = 86694
BACKOFF_FIRST = 30.0
BACKOFF_MAX = 1800.0

#: What the puller is on while it starts, in the health row's own words.  Its
#: start-up work is minutes long and used to be silent, so the health window
#: called a working program frozen and told him to end it in Task Manager
#: (block 9, section 3).  One word for each piece of it.
READING_THE_CACHE = "reading its cache"
PREPARING_THE_REREAD = "preparing the re-read for build {build}"
BUNDLING = "bundling {pages} pages"

HEALTH_FILENAME = "health.json"
PROGRESS_FILENAME = "progress.json"
#: Where the refresh job writes down the game build it last saw.  The puller
#: reads it rather than asking ArenaNet itself: one program asks the build on
#: this computer, and it is the one whose whole job is noticing updates.
LAST_BUILD_FILE = ("refresh", "last-build.json")


@dataclass(frozen=True)
class Task:
    kind: str          # feed | prices | hourly | item
    key: str           # feed name or item id
    url: str
    target: Path


@dataclass
class Progress:
    """Counters and the backoff, saved between runs (the cache itself is the resume point)."""

    requests: int = 0
    errors: int = 0
    last_error: str | None = None
    missing: dict[str, list[int]] = field(default_factory=dict)      # kind -> ids the site has nothing for
    passes: int = 0
    started_at: str | None = None
    last_request_at: str | None = None
    backoff_seconds: float = 0.0
    backoff_until: str | None = None
    recent: list[float] = field(default_factory=list)                 # monotonic stamps of the last requests
    #: The game build whose re-read is under way, the item pages left to re-read
    #: for it in the order they will be done, how many there were to begin with,
    #: and the last build whose re-read finished.  Saved between runs, so a
    #: re-read that takes hours survives a restart and carries on where it was.
    reread_build: int | None = None
    reread_left: list[int] = field(default_factory=list)
    reread_total: int = 0
    reread_done_build: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if k != "recent"}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Progress":
        allowed = {f for f in cls.__dataclass_fields__ if f != "recent"}
        return cls(**{k: v for k, v in raw.items() if k in allowed})


class SourcesSummary:
    """What every cached item page says about where the item comes from, in one file.

    Built from the pages when the puller starts, kept current as it writes them,
    and saved beside them at most every five minutes - so a window on another PC
    reads one file from the NAS instead of some 74,000.
    """

    SAVE_SECONDS = 300.0

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.path = self.root / "sources.json"
        self._found: dict[int, str] = {}
        self._noted: dict[int, str] = {}
        self._built = False
        self._dirty = False
        self._saved_at = 0.0
        self._lock = threading.Lock()

    def build(self) -> None:
        from .projects.walk import load_gw2app_sources

        found = load_gw2app_sources(self.root.parent)
        with self._lock:
            for item_id, words in self._noted.items():
                if words:
                    found[item_id] = words
                else:
                    found.pop(item_id, None)
            self._found, self._built, self._dirty = found, True, True

    def note(self, item_id: int, body: Any) -> None:
        from .projects.walk import gw2app_sources_of

        words = gw2app_sources_of(body)
        with self._lock:
            target = self._found if self._built else self._noted
            if words:
                changed = target.get(item_id) != words
                target[item_id] = words
            else:
                changed = item_id in target
                target.pop(item_id, None)
            if not self._built:
                self._noted[item_id] = words
            self._dirty = self._dirty or changed

    def save_if_due(self, now: float | None = None) -> Path | None:
        import time as _time

        now = _time.monotonic() if now is None else now
        with self._lock:
            if not self._built or not self._dirty or now - self._saved_at < self.SAVE_SECONDS:
                return None
            payload = {"what": "What each gw2.app item page says about where the item comes from, "
                               "one line per item, kept by the puller beside the pages.",
                       "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
                       "sources": {str(k): v for k, v in sorted(self._found.items())}}
            self._dirty, self._saved_at = False, now
        self.root.mkdir(parents=True, exist_ok=True)
        write_json_atomically(self.path, payload)
        return self.path


class Gw2AppPuller:
    def __init__(self, settings: Settings, *, http: HttpClient | None = None, clock: Clock | None = None,
                 logger: Any = None, item_ids: Callable[[], Iterable[int]] | None = None,
                 tradable_ids: Callable[[], Iterable[int]] | None = None,
                 priority_ids: Callable[[], Iterable[int]] | None = None,
                 plan_ids: Callable[[], Iterable[int]] | None = None,
                 base_url: str = BASE_URL) -> None:
        self.settings = settings
        self.clock = clock or SystemClock()
        self.log = logger or get_logger("gw2app")
        rate = max(0.1, float(getattr(settings.market, "gw2app_rate_per_second", 1.5)))
        self.http = http or HttpClient.from_settings(settings, throttle_seconds=1.0 / rate, max_attempts=1, clock=self.clock)
        self.base_url = base_url.rstrip("/")
        self.root = Path(settings.reference.directory) / "gw2app"
        self.state_dir = Path(settings.storage.state_directory) / "gw2app"
        self.item_ids = item_ids or (lambda: ())
        self.tradable_ids = tradable_ids or (lambda: ())
        self.priority_ids = priority_ids or (lambda: ())
        #: What his current plans need.  Asked once, when a re-read starts,
        #: because working it out means building every plan.
        self.plan_ids = plan_ids or (lambda: ())
        #: When it will look again once everything is cached.  None while there
        #: is anything left to fetch: then the queue is what there is to say.
        self.next_check_at: str | None = None
        #: Other slow lanes sharing this process, by name -> what they are doing.
        #: The health window shows them on this program's row.
        self.lanes: dict[str, Any] = {}
        #: The pages written since the last publish to the NAS, and the publisher.
        from .published_parts import WrittenPages

        self.written = WrittenPages(Path(settings.reference.directory))
        self.publishing: Any = None
        #: What every item page says about where the item comes from, in one file.
        self.sources = SourcesSummary(self.root)
        #: The pages in 256 bundles, which a window on another PC reads.
        from .gw2app_packs import PagePacks

        self.packs = PagePacks(self.root, log=self.log)
        self.progress = self._load_progress()
        #: What it is on right now, for the health row: "reading its cache",
        #: "preparing the re-read for build 207318", "bundling 74,175 pages".
        #: Empty between jobs, when the queue itself is what there is to say.
        self.doing = ""
        self._done: dict[str, set[int]] = {kind: self._scan(kind) for kind in ("prices", "hourly", "items")}
        self._plan: list[Task] = []
        self._plan_built_at: float | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------ storage --

    def _dir(self, kind: str) -> Path:
        return self.root / kind

    def _scan(self, kind: str) -> set[int]:
        folder = self._dir(kind)
        if not folder.is_dir():
            return set()
        done = set()
        for path in folder.iterdir():
            stem = path.name.split(".")[0]
            if stem.isdigit():
                done.add(int(stem))
        return done

    @staticmethod
    def _without_repeats(missing: dict[str, list[int]]) -> dict[str, list[int]]:
        """The missing lists as they should always have been: each id once, in
        the order it was first seen.  Cleans the file it was loaded from, once."""
        cleaned: dict[str, list[int]] = {}
        for kind, ids in (missing or {}).items():
            seen: list[int] = []
            for key in ids or ():
                if key not in seen:
                    seen.append(key)
            cleaned[kind] = seen
        return cleaned

    def _load_progress(self) -> Progress:
        path = self.state_dir / PROGRESS_FILENAME
        if path.is_file():
            try:
                progress = Progress.from_dict(json.loads(shared.read_text(path)))
            except (OSError, ValueError, TypeError):
                return Progress()
            # The file it came from is cleaned the first time it is read with
            # this code: the repeats are already in there, and the health window
            # reads its "items gw2.app does not have" off the length.
            progress.missing = self._without_repeats(progress.missing)
            return progress
        return Progress()

    def _save_progress(self) -> bool:
        """Save the counters and the re-read queue.  Never the end of the puller.

        A refused rename of this file ended the puller at 09:34:41 on 16
        September and left tmpkn_6rwh2.tmp beside it.  The save is tried again for
        five seconds; one that still fails is written down for the health file,
        and the next save carries the same queue.
        """
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            write_json_atomically(self.state_dir / PROGRESS_FILENAME, self.progress.to_dict())
            return True
        except OSError as exc:
            self.log.error("could not save the progress %s", fields(reason=str(exc)))
            return False

    def _envelope(self, url: str, request_id: str, data: Any, **extra: Any) -> dict[str, Any]:
        return {"source": "gw2app", "confidence": "curated", "fetched_at": self.clock.now().isoformat(),
                "request_id": request_id, "url": url, **extra, "data": data}

    @staticmethod
    def _write(target: Path, document: dict[str, Any]) -> None:
        tmp = target.with_suffix(target.suffix + ".tmp")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.suffix == ".gz":
                with gzip.open(tmp, "wt", encoding="utf-8") as out:
                    json.dump(document, out, separators=(",", ":"))
            else:
                compact = target.parent.name == "items"          # tens of thousands of pages: no indentation
                tmp.write_text(json.dumps(document, indent=None if compact else 1,
                                          separators=(",", ":") if compact else None), encoding="utf-8")
            replace_patiently(tmp, target)
        except OSError as exc:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            TROUBLES.failed(target, exc, place=target.parent.parent)
            raise
        TROUBLES.written(target.parent.parent)

    @staticmethod
    def read(path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        try:
            if path.suffix == ".gz":
                with gzip.open(path, "rt", encoding="utf-8") as handle:
                    return json.load(handle)
            return json.loads(shared.read_text(path))
        except (OSError, ValueError):
            return None

    # --------------------------------------------------------------- plan --

    def feed_path(self, name: str) -> Path:
        return self._dir("feeds") / f"{name}.json"

    def item_path(self, item_id: int) -> Path:
        return self._dir("items") / f"{int(item_id)}.json"

    def prices_path(self, item_id: int, hourly: bool = False) -> Path:
        return self._dir("hourly" if hourly else "prices") / f"{int(item_id)}.json.gz"

    def _feed_due(self, name: str) -> bool:
        path, cadence = FEEDS[name]
        document = self.read(self.feed_path(name))
        if document is None:
            return True
        fetched = _parse(document.get("fetched_at"))
        return fetched is None or (self.clock.now() - fetched).total_seconds() >= cadence * 86400 - 60

    def _item_due(self, item_id: int) -> bool:
        if item_id in DAILY_ITEMS:
            document = self.read(self.item_path(item_id))
            fetched = _parse(document.get("fetched_at")) if document else None
            return fetched is None or (self.clock.now() - fetched).total_seconds() >= 86400 - 60
        return item_id not in self._done["items"]

    def _prices_due(self, item_id: int) -> bool:
        return item_id not in self._done["prices"]

    def build_plan(self) -> list[Task]:
        """The queue in order of work: held/watched, tradable, the rest; prices then page."""
        now = int(self.clock.now().timestamp())
        tradable = set(int(i) for i in self.tradable_ids())
        everything = [int(i) for i in self.item_ids()]
        # The chest (its page names the rotating item) and the statuette (its page holds the
        # merchant's catalogue) go first: the graph reads them on every question.
        special = [i for i in (*DAILY_ITEMS, BLACK_LION_STATUETTE) if i in set(everything)]
        priority = special + [int(i) for i in self.priority_ids()]
        seen: set[int] = set()
        groups: list[tuple[str, list[int], bool]] = [
            ("held or watched", [i for i in priority if not (i in seen or seen.add(i))], True),
            ("tradable", [i for i in sorted(tradable) if not (i in seen or seen.add(i))], False),
            ("remaining", [i for i in everything if not (i in seen or seen.add(i))], False),
        ]
        plan: list[Task] = []
        for _, ids, with_hourly in groups:
            for item_id in ids:
                if item_id in tradable and self._prices_due(item_id):
                    plan.append(Task("prices", str(item_id), f"{self.base_url}/items/{item_id}/prices?from={HISTORY_START}&to={now}",
                                     self.prices_path(item_id)))
                if with_hourly and item_id in tradable and item_id not in self._done["hourly"]:
                    plan.append(Task("hourly", str(item_id),
                                     f"{self.base_url}/items/{item_id}/prices?from={now - HOURLY_DAYS * 86400}&to={now}&resolution=hourly",
                                     self.prices_path(item_id, hourly=True)))
                if self._item_due(item_id):
                    plan.append(Task("item", str(item_id), f"{self.base_url}/items/{item_id}?lang=en", self.item_path(item_id)))
        self._plan = plan
        self._plan_built_at = self.clock.monotonic()
        return plan

    # ------------------------------------------------ after a game update --

    def last_build_seen(self) -> int | None:
        """The game build the refresh job last wrote down, or None."""
        path = Path(self.settings.storage.state_directory).joinpath(*LAST_BUILD_FILE)
        if not path.is_file():
            return None
        try:
            raw = json.loads(shared.read_text(path))
        except (OSError, ValueError):
            return None
        build = raw.get("game_build")
        try:
            return int(build) if build is not None else None
        except (TypeError, ValueError):
            return None

    def _reread_order(self, build: int) -> list[int]:
        """Every cached item page, in the order he would want them read again.

        What his plans need first, then what he holds or watches, then the rest.
        A page is only worth re-reading if it is already cached: anything else
        is fetched for the first time by the ordinary queue anyway.

        Asking what the plans need means building every plan, which is a minute
        of work.  It happens once per game update, in a program that is
        otherwise asleep, and a plan that will not build is not a reason to
        skip the re-read: then it is holdings first and the rest after.
        """
        cached = set(self._done["items"])
        order: list[int] = []
        seen: set[int] = set()

        def take(ids: Iterable[int]) -> None:
            for item_id in ids:
                item_id = int(item_id)
                if item_id in cached and item_id not in seen:
                    seen.add(item_id)
                    order.append(item_id)

        try:
            take(sorted(self.plan_ids()))
        except Exception as exc:                 # noqa: BLE001 - never a reason to skip the re-read
            self.log.warning("could not ask what the plans need for the build %s re-read: %s",
                             build, exc)
        take(sorted(self.priority_ids()))
        take(sorted(cached))
        return order

    def start_reread(self, build: int | None = None) -> bool:
        """Queue every cached item page for a re-read, once per game update.

        gw2.app's pages are its own reading of the game's data; after a patch
        they say something different, and nothing here had any notion of a game
        build.  After the 12:32 update on 15 September the 13:43 idle check
        re-read no item page at all and only noticed that gw2.app was missing
        forty-one more items than before.
        """
        build = build if build is not None else self.last_build_seen()
        if build is None:
            return False
        if self.progress.reread_done_build == build:
            return False                         # this build has been read for; never queued again
        if self.progress.reread_build == build and self.progress.reread_left:
            return False                         # already under way, and resumable
        if self.progress.reread_build == build and self.progress.reread_total:
            # Its queue ran out without being marked done - the fault of 16
            # September, when a queue that ended by skipping started the whole
            # 74,262-page re-read again a minute after it finished.
            self._reread_done(skipped=0)
            return False
        # Every plan built, which is a minute of work, and every cached page put
        # in order behind it: minutes in a program that is otherwise asleep, and
        # silent until this block (section 3).
        with self._beating(PREPARING_THE_REREAD.format(build=build)):
            order = self._reread_order(build)
        self.progress.reread_build = build
        self.progress.reread_left = order
        self.progress.reread_total = len(order)
        if not order:
            self.progress.reread_done_build = build
            self._save_progress()
            return False
        self.log.info("gw2app re-read %s", fields(
            build=build, pages=len(order),
            first=", ".join(str(i) for i in order[:3]),
            note="the game updated; every cached item page is read again, plans first"))
        self._save_progress()
        return True

    def change_seen_at(self, build: int) -> float | None:
        """When this computer saw the game change to ``build``, as a file time, or None.

        Read from the reference manifest, where the refresh job writes the change
        the moment it sees it.  None when the manifest has moved on to another
        build: then nothing is skipped, which costs time and never correctness.
        """
        held = getattr(self, "_change_seen", None)
        if held is not None and held[0] == build:
            return held[1]
        seen: float | None = None
        try:
            raw = json.loads(shared.read_text(
                Path(self.settings.reference.directory) / "manifest.json"))
            update = raw.get("game_update") or {}
            if update.get("build") is not None and int(update["build"]) == int(build):
                at = _parse(update.get("seen_at"))
                seen = at.timestamp() if at is not None else None
        except (OSError, ValueError, TypeError):
            seen = None
        self._change_seen = (build, seen)
        return seen

    def _read_since_the_change(self, item_id: int, seen: float | None) -> bool:
        """Whether this page's cached copy was fetched after the update was seen."""
        if seen is None:
            return False
        try:
            return self.item_path(item_id).stat().st_mtime > seen
        except OSError:
            return False

    def _next_reread(self) -> Task | None:
        """The head of the re-read queue, skipping what needs no second read.

        A page no longer cached is skipped, and so is a page whose cached copy
        was fetched after the update was seen: it already says what the new build
        says.  However the queue ends - by reading or by skipping - the build is
        marked done, and one line says so.
        """
        build = self.progress.reread_build
        seen = self.change_seen_at(build) if build is not None else None
        left = self.progress.reread_left
        skipped = 0
        # Walked by position and cut once: popping the head sixty thousand
        # times moves the whole list sixty thousand times.
        while skipped < len(left):
            item_id = int(left[skipped])
            if item_id not in self._done["items"] or self._read_since_the_change(item_id, seen):
                skipped += 1
                continue
            del left[:skipped]
            if skipped:
                self._reread_skipped = getattr(self, "_reread_skipped", 0) + skipped
            return Task("item", str(item_id), f"{self.base_url}/items/{item_id}?lang=en",
                        self.item_path(item_id))
        del left[:skipped]
        if build is not None and self.progress.reread_done_build != build and self.progress.reread_total:
            self._reread_done(skipped=getattr(self, "_reread_skipped", 0) + skipped)
        return None

    def _reread_done(self, *, skipped: int) -> None:
        """The one line that ends a re-read, and the mark that it never starts again."""
        build = self.progress.reread_build
        self.progress.reread_left = []
        self.progress.reread_done_build = build
        self._reread_skipped = 0
        seen = self.change_seen_at(build) if build is not None else None
        note = None
        if skipped and seen is not None:
            when = _dt.datetime.fromtimestamp(seen, tz=_dt.timezone.utc).astimezone()
            note = (f"{counted(skipped, 'page')} were already read after the update was seen on "
                    f"{when.day} {when:%B} at {when:%H:%M}")
        self.log.info("gw2app re-read done %s", fields(
            build=build, pages=self.progress.reread_total, skipped=skipped or None, note=note))
        self._save_progress()

    def _reread_note(self) -> str | None:
        """"re-read for build 207032: 412 of 11,904 pages", for the health row."""
        if self.progress.reread_build is None or not self.progress.reread_total:
            return None
        left = len(self.progress.reread_left)
        done = max(0, self.progress.reread_total - left)
        if not left and self.progress.reread_done_build == self.progress.reread_build:
            return (f"re-read for build {self.progress.reread_build}: "
                    f"{self.progress.reread_total:,} of {self.progress.reread_total:,} pages, done")
        return (f"re-read for build {self.progress.reread_build}: "
                f"{done:,} of {self.progress.reread_total:,} pages")

    def _reread_finished(self, item_id: int) -> None:
        """One page done.  The queue is the record, so it is saved as it shrinks."""
        left = self.progress.reread_left
        if left and int(left[0]) == int(item_id):
            left.pop(0)
        elif int(item_id) in left:
            left.remove(int(item_id))
        else:
            return
        if not left and self.progress.reread_build is not None:
            self._reread_done(skipped=getattr(self, "_reread_skipped", 0))
            return
        self._save_progress()

    def next_task(self) -> Task | None:
        for name in FEEDS:
            if self._feed_due(name):
                path, _ = FEEDS[name]
                return Task("feed", name, f"{self.base_url}{path}", self.feed_path(name))
        # After the daily feeds - those are unchanged - and before the ordinary
        # queue, which is first-time fetching and can wait for a patch to be
        # read through.
        reread = self._next_reread()
        if reread is not None:
            return reread
        if not self._plan or (self._plan_built_at is not None and self.clock.monotonic() - self._plan_built_at > 3600):
            # Every item the graph knows, sorted into the order of work: a scan
            # of the cache and of his holdings, and the first thing a puller that
            # has just started does (block 9, section 3).
            with self._beating(READING_THE_CACHE):
                self.build_plan()
        while self._plan:
            task = self._plan[0]
            if task.kind == "item" and int(task.key) in self._done["items"] and int(task.key) not in DAILY_ITEMS:
                self._plan.pop(0)
                continue
            if task.kind in ("prices", "hourly") and int(task.key) in self._done[task.kind]:
                self._plan.pop(0)
                continue
            return task
        return None

    # --------------------------------------------------------------- work --

    def _in_backoff(self) -> float:
        until = _parse(self.progress.backoff_until)
        if until is None:
            return 0.0
        return max(0.0, (until - self.clock.now()).total_seconds())

    def _backoff(self, reason: str) -> None:
        self.progress.backoff_seconds = min(BACKOFF_MAX, (self.progress.backoff_seconds or BACKOFF_FIRST / 2) * 2)
        self.progress.backoff_until = (self.clock.now() + _dt.timedelta(seconds=self.progress.backoff_seconds)).isoformat()
        self.progress.errors += 1
        self.progress.last_error = reason
        self.log.warning("gw2app backing off %s", fields(seconds=round(self.progress.backoff_seconds), reason=reason[:160]))
        self._save_progress()

    def step(self) -> Task | None:
        """One request, or nothing when in backoff or idle.  Returns the task done."""
        if self._in_backoff() > 0:
            return None
        task = self.next_task()
        if task is None:
            return None
        request_id = new_request_id()
        try:
            data = self.http.get_json(task.url, max_attempts=1)
        except HttpError as exc:
            status = exc.status
            if status in (404, 400, 410):
                # Once, not once per run.  The list is rebuilt from the cache at
                # every start, so every id gw2.app does not have was asked for
                # and appended again: 101 real ones had become 808 entries, and
                # the health window read the line off the length of the list.
                self._note_missing(task.kind, int(task.key) if task.key.isdigit() else -1)
                self.progress.errors += 1
                self.progress.last_error = f"{task.url}: HTTP {status}"
                self._note_request()
                self._mark_done(task)
                self._save_progress()
                return task
            self._backoff(f"{task.url}: {exc}")
            self._note_request()
            return None
        except Exception as exc:  # noqa: BLE001 - the site's own faults are backoff, never a crash
            self._backoff(f"{task.url}: {exc}")
            self._note_request()
            return None
        self.progress.backoff_seconds = 0.0
        self.progress.backoff_until = None
        self._note_request()
        try:
            self._store(task, request_id, data)
        except OSError as exc:
            # The page came back and could not be kept.  It stays in the queue,
            # and the puller waits a minute rather than spending gw2.app's
            # patience on pages it cannot keep.
            self.write_blocked_until = self.clock.monotonic() + self.WRITE_RETRY_SECONDS
            self.log.error("gw2app could not keep a page %s", fields(
                url=task.url, reason=str(exc), note="kept in the queue; tried again in a minute"))
            self.write_health()
            return None
        self._mark_done(task)
        if self.progress.requests % 25 == 0:
            self._save_progress()
            self.write_health()
        return task

    def _note_missing(self, kind: str, key: int) -> None:
        """Write down that gw2.app does not have this, if it is not written down."""
        missing = self.progress.missing.setdefault(kind, [])
        if key not in missing:
            missing.append(key)

    def _note_request(self) -> None:
        self.progress.requests += 1
        self.progress.last_request_at = self.clock.now().isoformat()
        stamp = self.clock.monotonic()
        self.progress.recent = [s for s in self.progress.recent if stamp - s < 300] + [stamp]

    def _mark_done(self, task: Task) -> None:
        if task.kind in ("prices", "hourly", "item") and task.key.isdigit():
            self._done["items" if task.kind == "item" else task.kind].add(int(task.key))
        if task.kind == "item" and task.key.isdigit():
            self._reread_finished(int(task.key))
        if self._plan and self._plan[0] is task:
            self._plan.pop(0)

    def _store(self, task: Task, request_id: str, data: Any) -> None:
        if task.kind in ("prices", "hourly"):
            points = data.get("prices") if isinstance(data, dict) else None
            columns = {"date": [], "buy_price": [], "buy_count": [], "sell_price": [], "sell_count": []}
            for point in points or []:
                if not isinstance(point, dict):
                    continue
                for column in columns:
                    columns[column].append(point.get(column))
            document = self._envelope(task.url, request_id, None, item_id=int(task.key), resolution=str((data or {}).get("resolution") or "daily"),
                                      window={"from": (data or {}).get("from"), "to": (data or {}).get("to")},
                                      table="third-party-derived price history (gw2.app); never merged with the recorder's snapshots",
                                      points=len(columns["date"]), columns=columns)
            document.pop("data", None)
            self._write(task.target, document)
        elif task.kind == "item":
            self._write(task.target, self._envelope(task.url, request_id, data, item_id=int(task.key)))
        else:
            self._write(task.target, self._envelope(task.url, request_id, data, feed=task.key))
        self.written.note(task.target)
        if task.kind == "item" and task.key.isdigit():
            self.sources.note(int(task.key), {"data": data})
            self.packs.note(int(task.key))

    # --------------------------------------------------------------- loop --

    #: How long the puller sleeps once everything is cached.  Written into the
    #: health file as a clock time the moment it goes idle, because "checking
    #: again within the hour" is not something a person can hold you to.
    IDLE_SECONDS = 3600.0

    #: How often the health file is written while nothing is happening.  It
    #: says "still here", not "something happened", so an hour of quiet must not
    #: make it look like a dead process.
    HEARTBEAT_SECONDS = 60.0

    def _heartbeat_wait(self, seconds: float, stop: threading.Event) -> bool:
        """Wait, writing the health file as it goes.  True when asked to stop."""
        left = float(seconds)
        while left > 0:
            self.write_health()
            slice_seconds = min(self.HEARTBEAT_SECONDS, left)
            if self.clock.wait(slice_seconds, stop):
                return True
            left -= slice_seconds
        self.write_health()
        return False

    #: How often the health file is written while a piece of START-UP work runs.
    #: Half the minute the health window waits before it calls a program frozen,
    #: so a working puller is never once called dead.
    WORKING_BEAT_SECONDS = 30.0

    @contextmanager
    def _beating(self, doing: str) -> Any:
        """A heartbeat every half minute while a long piece of work runs, saying
        what it is on.

        On 18 September the owner powered DEDICATED-PC off and on by mistake.
        Every program came back by itself at 18:46; the puller fetched pages
        until 18:48:33 and then said nothing until 18:56:21, while it worked out
        the re-read queue for build 207318 and bundled 74,175 pages.  Its health
        file still carried the OLD process's 18:45:03, so for ten minutes the
        health window said "gw2.app puller frozen - Alive since 18:46, but
        nothing heard since 18:45" and told him to end pythonw.exe in Task
        Manager.  It was not frozen; it was working, silently.

        The same shape the recorder was given in correction 11, and on the wall
        clock rather than this program's, because the point is to be seen from
        outside while the thread doing the work is busy.
        """
        self.doing = doing
        # Said before the work, not after it - and without the lanes, because one
        # of the things this beats through IS a lane saving.
        self.write_health(save_lanes=False)
        stop = threading.Event()

        def beat() -> None:
            while not stop.wait(self.WORKING_BEAT_SECONDS):
                try:
                    self.write_health(save_lanes=False)
                except Exception:  # noqa: BLE001 - a heartbeat is never what fails the work
                    pass

        thread = threading.Thread(target=beat, name="gw2app-heartbeat", daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=5.0)
            self.doing = ""
            # ...and said again the moment it is done, so the row does not go on
            # naming work that has finished until the next beat.
            try:
                self.write_health(save_lanes=False)
            except Exception:  # noqa: BLE001 - a health file is never what fails the work
                pass

    #: How long it waits after a page it could not keep before trying again.
    WRITE_RETRY_SECONDS = 60.0
    write_blocked_until = 0.0

    def remove_leftovers(self) -> list[str]:
        """Its own temporary files, from a save that never finished, taken away at start."""
        from .leftovers import remove_leftovers

        try:
            return remove_leftovers([self.state_dir, *(self._dir(kind) for kind in
                                                       ("feeds", "items", "prices", "hourly"))],
                                    log=self.log)
        except Exception as exc:  # noqa: BLE001 - tidying up is never why the puller does not start
            self.log.warning("could not look for leftovers: %s", exc)
            return []

    def run(self, stop: threading.Event | None = None) -> None:
        stop = stop or threading.Event()
        if not self.progress.started_at:
            self.progress.started_at = self.clock.now().isoformat()
        self.log.info("gw2app puller starting %s", fields(cache=str(self.root)))
        # Before anything else: a health file of THIS process's own.  The one on
        # disk is the last process's, and after a restart the health window read
        # it for ten minutes and called a program that had just started frozen
        # (block 9, section 3).
        self.doing = READING_THE_CACHE
        self.write_health(save_lanes=False)
        self.remove_leftovers()
        self._start_publishing()
        threading.Thread(target=self._summarise, name="gw2app-sources", daemon=True).start()
        idle_logged = False
        while not stop.is_set():
            blocked = self.write_blocked_until - self.clock.monotonic()
            if blocked > 0:
                self.write_health()
                if self.clock.wait(min(blocked, 60.0), stop):
                    break
                continue
            wait = self._in_backoff()
            if wait > 0:
                self.write_health()
                if self.clock.wait(min(wait, 60.0), stop):
                    break
                continue
            task = self.step()
            if task is None and (self.write_blocked_until > self.clock.monotonic() or self._in_backoff() > 0):
                continue                         # not idle: waiting to write, or standing off
            if task is None:
                # The idle check: has the game updated since the last re-read?
                if self.start_reread():
                    idle_logged = False
                    self.next_check_at = None
                    continue
                due = self.clock.now() + _dt.timedelta(seconds=self.IDLE_SECONDS)
                self.next_check_at = due.isoformat()
                if not idle_logged:
                    self.progress.passes += 1
                    self._save_progress()
                    self.log.info("gw2app puller idle: everything cached; checking again at %s",
                                  due.astimezone().strftime("%H:%M"))
                    idle_logged = True
                if self._heartbeat_wait(self.IDLE_SECONDS, stop):
                    break
                self._plan = []
                continue
            self.next_check_at = None
            idle_logged = False
        self._save_progress()
        if self.publishing is not None:
            self.publishing.stop()
        self.write_health()
        self.log.info("gw2app puller stopped %s", fields(requests=self.progress.requests, errors=self.progress.errors))

    def _summarise(self) -> None:
        """The pages' one-file summary, then their bundles: both for a window on another PC."""
        try:
            self.sources.build()
            self.packs.build()
        except Exception as exc:  # noqa: BLE001 - never why the puller stops
            self.log.warning("could not summarise or bundle the pages: %s", exc)

    def _start_publishing(self) -> None:
        """The pages on the NAS for another PC: one walk of this PC's copy at start,
        then the pages written since, in batches, never page by page."""
        from .published_parts import puller_parts, start_publishing

        try:
            self.publishing = start_publishing(self.settings, "puller", puller_parts(self.settings, self.written),
                                               log=self.log)
        except Exception as exc:  # noqa: BLE001 - publishing is never why the puller does not start
            self.log.warning("publishing not started %s", fields(error=f"{exc.__class__.__name__}: {exc}"))

    # ------------------------------------------------------------- health --

    def health_payload(self) -> dict[str, Any]:
        """What this process is doing, its own lane and any other it carries."""
        now = self.clock.monotonic()
        recent = [s for s in self.progress.recent if now - s < 300]
        remaining = len(self._plan)
        window = max(1.0, min(300.0, now - recent[0])) if recent else 300.0
        rate = len(recent) / window if recent else 0.0
        return {
            "written_at": self.clock.now().isoformat(),
            "started_at": self.progress.started_at,
            "requests": self.progress.requests,
            "errors": self.progress.errors,
            "last_error": self.progress.last_error,
            "requests_per_second_last_5_min": round(rate, 3),
            "memory_mb": round(working_set_mb() or 0.0, 1) or None,
            "backoff_until": self.progress.backoff_until,
            "cached": {"items": len(self._done["items"]), "prices": len(self._done["prices"]), "hourly": len(self._done["hourly"]),
                       "feeds": sum(1 for name in FEEDS if self.feed_path(name).is_file())},
            "missing": {k: len(set(v)) for k, v in self.progress.missing.items()},
            "queued": remaining,
            "re_read": self._reread_note(),
            "re_read_build": self.progress.reread_build,
            "re_read_left": len(self.progress.reread_left),
            "re_read_total": self.progress.reread_total,
            "eta_hours": round(remaining / max(rate, 0.01) / 3600.0, 1) if remaining else 0.0,
            "passes": self.progress.passes,
            "next_check_at": self.next_check_at,
            # What it is on this minute, from the heartbeat it writes while its
            # start-up work runs: "reading its cache", "preparing the re-read for
            # build 207318", "bundling 74,175 pages" (block 9, section 3).
            "doing": self.doing,
            "cache": str(self.root),
            "cannot_write": TROUBLES.to_health(),
            "log_lines_lost": lost_log_lines(),
            "unreadable": _unreadable_words(),
            "publishing": self.publishing.publisher.to_health() if self.publishing is not None else None,
            # Any other lane running in this process - Peu Research Center - so
            # the health window has one row per program rather than per lane.
            **{name: report() for name, report in self.lanes.items()},
        }

    def write_health(self, *, save_lanes: bool = True) -> Path:
        """The health file, and the two small lanes that save with it.

        ``save_lanes`` is False for the heartbeat that beats WHILE one of those
        lanes is saving: bundling 74,175 pages takes a minute, and a heartbeat
        that waited for it would be the silence it is there to prevent.
        """
        if save_lanes:
            try:
                self.sources.save_if_due()       # published on its own small lane
                self._bundle_if_due()            # and the bundles on theirs
            except OSError:
                pass                             # the next beat tries again
        path = self.state_dir / HEALTH_FILENAME
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            return write_json_atomically(path, self.health_payload())
        except OSError:
            return path                          # written down with the rest; the next beat tries again

    def _bundle_if_due(self) -> None:
        """The 256 bundles a window on another PC reads, saved when they are due.

        It took 60 seconds on 18 September, inside the call that writes the
        health file - so the health file was not written for a minute at the
        very moment the health window was deciding whether this program was
        alive.  It says what it is doing now, and beats while it does it.
        """
        if not self.packs.due():
            return
        pages = len(self._done["items"])
        with self._beating(BUNDLING.format(pages=f"{pages:,}")):
            self.packs.save_if_due()

    def write_ended(self, reason: str) -> None:
        """The last words in the health file: "ended: <reason>", and when."""
        try:
            payload = self.health_payload()
        except Exception:                        # noqa: BLE001 - the reason matters more than the rest
            payload = {"written_at": self.clock.now().isoformat()}
        payload.update(alive=False, ended=reason, ended_at=self.clock.now().isoformat())
        try:
            write_json_atomically(self.state_dir / HEALTH_FILENAME, payload)
        except OSError:
            pass


def _unreadable_words() -> list[str]:
    from .wholefile import UNREADABLE

    return UNREADABLE.words()


def read_health(settings: Settings) -> dict[str, Any] | None:
    path = Path(settings.storage.state_directory) / "gw2app" / HEALTH_FILENAME
    if not path.is_file():
        return None
    try:
        return json.loads(shared.read_text(path))
    except (OSError, ValueError):
        return None


def _parse(stamp: Any) -> _dt.datetime | None:
    if not stamp:
        return None
    try:
        parsed = _dt.datetime.fromisoformat(str(stamp))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)


__all__ = ["Gw2AppPuller", "Task", "Progress", "FEEDS", "DAILY_ITEMS", "BASE_URL", "read_health"]
