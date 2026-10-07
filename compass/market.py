"""The market recorder: build-order step 2.

Runs continuously from day one, because an unrecorded day is gone forever.
Four repeating jobs share one rate-limit budget, and the fast lane goes
first:

| job              | what                                   | how often | priority     |
|------------------|----------------------------------------|-----------|--------------|
| listings-watch   | order-book depth for watchlist+holdings| ~5 min    | ACCOUNT_SYNC |
| prices           | best buy/sell for the whole market     | ~5 min    | MARKET_SWEEP |
| listings         | order-book depth for the whole market  | hourly    | MARKET_SWEEP |
| holdings         | what the account holds (feeds the watchlist) | ~30 min | ACCOUNT_SYNC |
| transactions     | own buys, sells, open orders, delivery box | ~6 min  | ACCOUNT_SYNC |

After every prices sweep the snapshot is folded into the per-item price
series (``compass.series``), so the item screen never reads the archive.

The owner's decision (2026-09-10): depth for the *full* market, not just a
watchlist - it cannot be backfilled, and disk is cheap.  Snapshots are
compressed.  After a week the growth report says what it actually costs.

Every sweep is resumable (progress saved per chunk), every hole is recorded
(the trailer's ``missing_ids`` and the gap database), and a sweep that
overruns its interval says so in the health file - a silent slowdown must
never look like fresh data.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import platform
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from gw2api.client import GW2Client, chunked
from gw2api.clock import Clock, SystemClock
from gw2api.errors import GW2Error, MissingPermissionError
from gw2api.observability import fields, get_logger, lost_log_lines, working_set_mb
from gw2api.provenance import new_request_id
from gw2api.ratelimit import Priority
from gw2api.settings import Settings
from gw2api.storage import TROUBLES, SweepState, StateStore, fingerprint, why_not, write_json_atomically

from . import shared
from .account import FAST_AREAS, SLOW_AREAS, fetch_account_rows, fetch_characters
from .archive import SnapshotWriter, growth_report, iter_snapshot
from .maps import position as position_feed
from .maps.places import map_names
from .maps.position import Listener as PositionListener
from .holdings import HOLDINGS_FEATURES, fetch_holdings, item_ids
from .watchlist import Watchlist
from .moves import MovesFolder, MovesStore
from .series import SeriesStore
from .transactions import TRANSACTION_FEATURES, current_fingerprint, fetch_transactions, prune_known
from .manifest import parse_time
from .version import running_commit
from .wholefile import UNREADABLE


def api_words(message: Any) -> str:
    """The API's own words out of the client's message about them: "invalid access token".

    The client says "the API reported the key invalid (Invalid access token); this is
    documented as intermittent..." or "bad request - fix the caller, do not retry:
    invalid key"; the key line wants only what the API said.
    """
    text = str(message or "").strip()
    if "(" in text and ")" in text:
        inside = text[text.index("(") + 1:text.index(")")].strip()
        if inside:
            return inside.lower()
    return (text.rsplit(": ", 1)[-1].strip() or "no reason given").lower()


def _clock_health() -> dict[str, Any] | None:
    from gw2api.clock import CLOCK_GUARD

    return CLOCK_GUARD.to_health()


def parse_clock(stamp: Any) -> str:
    """An ISO stamp as this PC's clock reads it: 10:18."""
    try:
        return _dt.datetime.fromisoformat(str(stamp)).astimezone().strftime("%H:%M")
    except (TypeError, ValueError):
        return "?"

#: The gem exchange moves and its rate depends on the amount, so each prices
#: sweep records a small ladder in both directions: what this much gold buys
#: in gems, and what this many gems sell for in gold.
EXCHANGE_COIN_LADDER = (100_000, 1_000_000, 10_000_000, 100_000_000)      # 10g, 100g, 1,000g, 10,000g
EXCHANGE_GEM_LADDER = (100, 1_000, 10_000)

HEALTH_FILENAME = "market-health.json"
#: The five-minute lane (block 18, section 3): its file, a plain file of this PC
#: (never merged, never published), what its job says it reads, and when the
#: flips list on it counts as old.
LANE_FILENAME = "five-minute-lane.json"
LANE_WORDS = "order-book depth for the items you watch, the flips list and your open orders and listings"
LANE_STALE_HOURS = 3
LANE_STALE_WORDS = "the flips list on the five-minute lane was worked out at {when}, more than {hours} hours ago"
LANE_NO_FLIPS_YET = "the flips list has not been worked out for the five-minute lane yet"
SCHEDULE_FILENAME = "market-schedule.json"
KNOWN_TRANSACTIONS_FILENAME = "transactions-known.json"
#: How long the list of tradable item ids is reused before being re-fetched.
TRADABLE_TTL_SECONDS = 3600.0


@dataclass(frozen=True)
class Job:
    name: str
    kind: str                 # archive folder
    endpoint: str | None      # None for holdings
    scope: str                # full | watch | holdings
    interval_minutes: float
    priority: Priority
    description: str

    @property
    def interval_seconds(self) -> float:
        return self.interval_minutes * 60.0


@dataclass
class JobRun:
    """What one run of a job did, in the words the health file needs."""

    name: str
    run_id: str
    started_at: str
    finished_at: str | None = None
    seconds: float = 0.0
    ids: int = 0
    records: int = 0
    missing: int = 0
    requests: int = 0
    resumed: bool = False
    interrupted: bool = False
    overran: bool = False
    output: str | None = None
    error: str | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.error is None and not self.interrupted

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


#: What each job is called while it runs, in the words the health window shows.
DOING_WORDS = {"prices": "prices", "listings": "full depth", "listings-watch": "watched depth",
               "holdings": "holdings", "account": "account areas", "transactions": "trades"}


class MarketRecorder:
    #: How often the heartbeat is written while a job runs.  The health window
    #: calls three minutes of quiet frozen, and the hourly full-depth sweep takes
    #: three to four minutes; a job writes every minute so it is never quiet.
    HEARTBEAT_SECONDS = 60.0

    def __init__(
        self,
        client: GW2Client,
        settings: Settings,
        *,
        watchlist: Watchlist,
        clock: Clock | None = None,
        logger: Any = None,
    ) -> None:
        self.client = client
        # A key the API has refused is given one try per request: the account
        # job must never hold the five-minute price sweep back behind retries.
        client.max_attempts_when_rejected = 1
        #: The cycle a suspect key was first seen in: "suspect" lasts one cycle.
        self._suspect_since_cycle: int | None = None
        self.settings = settings
        self.watchlist = watchlist
        #: What the recorder is on this minute, "" between jobs.
        self.doing = ""
        self._health_lock = threading.Lock()
        self.clock = clock or client.clock or SystemClock()
        self.log = logger or get_logger("market")
        self.archive_root = Path(settings.storage.directory) / "market"
        self.state_dir = Path(settings.storage.state_directory) / "market"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.progress = StateStore(self.state_dir)
        # This PC's name in the one spelling every writer uses (block 17, 3b).
        from .processes import machine_name

        self.machine = machine_name()
        market = settings.market
        # Order matters when several jobs are due at once: holdings feeds the
        # watchlist, so it runs before the watch sweep; the fast lane runs
        # before the full-market sweeps.
        self.jobs: dict[str, Job] = {j.name: j for j in (
            Job("holdings", "holdings", None, "holdings",
                market.holdings_interval_minutes, Priority.ACCOUNT_SYNC,
                "what the account holds (feeds the watchlist), plus characters' crafting and gear, and the wallet"),
            Job("account", "account", None, "account",
                market.account_interval_minutes, Priority.ACCOUNT_SYNC,
                "everything the game says about the account: story, hero points, masteries, "
                "achievements and collections, known recipes, the Legendary Armory, and since "
                "20 September every other address the key can reach - outfits, gliders, dyes, "
                "minis, titles, mounts, novelties, the homestead, the guilds, PvP, and the whole "
                "of each character"),
            Job("transactions", "transactions", "commerce/transactions", "transactions",
                market.transactions_interval_minutes, Priority.ACCOUNT_SYNC,
                "your own trading-post buys, sells, open orders and delivery box (feeds the cost basis)"),
            Job("listings-watch", "listings-watch", "commerce/listings", "watch",
                market.watchlist_interval_minutes, Priority.ACCOUNT_SYNC,
                LANE_WORDS),
            Job("prices", "prices", "commerce/prices", "full",
                market.prices_interval_minutes, Priority.MARKET_SWEEP,
                "best buy and sell for every tradable item"),
            Job("listings", "listings", "commerce/listings", "full",
                market.listings_interval_minutes, Priority.MARKET_SWEEP,
                "order-book depth for every tradable item"),
        )}
        if not market.record_holdings:
            # One switch for both: they are two speeds of reading the same
            # account, and turning the holdings off never meant "read the rest".
            del self.jobs["holdings"]
            del self.jobs["account"]
        if not market.record_transactions:
            del self.jobs["transactions"]
        self.series = SeriesStore(self.state_dir / "series", log=self.log,
                                  nas_prices_dir=Path(settings.storage.nas_directory) / "prices")
        #: The fold: what really left each side of every book, counted level by
        #: level from each hourly full book against the one before it (block 15,
        #: section 2).  Its points live in the series store's own folders and
        #: travel with them; the folding runs on its own thread after every
        #: full-book sweep, and at the first start folds every pair on this PC.
        self.moves = MovesStore(self.state_dir / "series", log=self.log)
        self.moves_folder = MovesFolder(self.moves, self.archive_root / "listings", log=self.log,
                                        on_folded=lambda: self._publish("series"),
                                        cut=getattr(settings.market, "book_levels", None),
                                        after_fold=self.work_out_the_lane)
        # Raw books and prices more than seven days old move to the NAS, hourly,
        # between sweeps.  Nothing is removed from this PC without a checked copy.
        from .archive_move import ArchiveMover

        self.mover = ArchiveMover(self.archive_root, settings.storage.nas_directory, self.state_dir,
                                  log=self.log, now=lambda: self.clock.now(),
                                  may_go_on=self._room_for_a_move, unfolded=self.series.owed_in,
                                  unfolded_books=self.moves_folder.owed_in)
        # Since block 18 (section 4): with storage.raw_days set, raw days older than
        # it are removed from this PC once folded, and the mover moves nothing.
        from .archive_diet import ArchiveDiet

        self.diet = ArchiveDiet(settings, self.archive_root, self.state_dir, mover=self.mover,
                                log=self.log, now=lambda: self.clock.now(),
                                may_go_on=self._room_for_a_move, unfolded=self.series.owed_in,
                                unfolded_books=self.moves_folder.owed_in)
        self._stop_event: threading.Event | None = None
        #: The mirror on the NAS a window on another PC reads.  Started in
        #: run_forever, like the position listener: making a recorder publishes nothing.
        self.publishing: Any = None
        #: The NAS archive's keeper, once publishing starts (block 34, section 12).
        self.keeper: Any = None
        #: The merge job: what the other PCs wrote down, folded into his files (block 3).
        self.merging: Any = None
        #: DRF's live feed, heard by the recorder itself (block 17, section 4).
        #: Started in run_forever: making a recorder listens to nothing.
        self.drf: Any = None
        #: Ids a sweep that stopped still owes its snapshot, by job: how many, and since when.
        self.owed: dict[str, dict[str, Any]] = {}
        # The recorder is the one program that is always on, so the recorder is
        # what listens for the position Black Box broadcasts from the PC that
        # plays.  It is opened in run_forever, not here: making a recorder must
        # not take a port.
        self._choose_position = position_feed.Chooser()
        self.positions = PositionListener(settings.storage.state_directory, logger=self.log,
                                          heard_from=position_feed.BLACKBOX, chooser=self._choose_position)
        # And Compass's own port (block 16, section 5): the window on the PC he
        # plays on sends the game's whole block there.  One chooser for the two:
        # a machine's Compass packets while any arrived in the last five
        # seconds, its Black Box packets otherwise, never both for one second.
        self.compass_positions = PositionListener(
            settings.storage.state_directory, port=int(getattr(settings.window, "position_port", 0)
                                                        or position_feed.COMPASS_PORT),
            logger=self.log, heard_from=position_feed.COMPASS, chooser=self._choose_position)
        self._transactions_reason: str | None = None
        self._transactions_checked = False
        self.schedule: dict[str, dict[str, Any]] = self._load_schedule()
        self.last_runs: dict[str, JobRun] = {}
        self.cycles = 0
        self._tradable: tuple[list[int], float] | None = None
        self._holdings_ids: set[int] = set(self.schedule.get("_holdings", {}).get("ids", []))
        #: The five-minute lane's file is written by the fold's thread (the flips
        #: list, hourly) and by the lane's own run (the rest): one at a time.
        self._lane_lock = threading.Lock()
        #: His open orders as last read: the snapshot they came from (its name,
        #: size and time) and the items, so an unchanged snapshot is not read again.
        self._orders_seen: tuple[Any, set[int]] = (None, set())
        #: The rows of the last sweep for the items he is watching, kept as they
        #: went past so his conditions can be decided without re-reading a file.
        self._watched_rows: dict[str, dict[int, dict[str, Any]]] = {}
        #: The last read of each depth lane, as one small number per item, so
        #: the next read can be told apart from it.
        self._book_marks: dict[str, dict[int, int]] = {}
        #: What each item had on each side at the last prices sweep, so a sweep
        #: that comes back empty for a crowd of them can be seen for what it is.
        self._price_marks: dict[int, tuple[int, int]] = {}
        self._book_said: dict[str, str] = {}
        self._sweep_marks: dict[str, dict[int, int]] = {}
        self._sweep_counts: dict[int, tuple[int, int]] = {}
        self._holdings_reason: str | None = None
        self._holdings_checked = False

    # ------------------------------------------------------------- ids ----

    def tradable_ids(self) -> list[int]:
        """Every id ``commerce/prices`` lists, re-fetched at most hourly."""
        now = self.clock.monotonic()
        if self._tradable is not None and now - self._tradable[1] < TRADABLE_TTL_SECONDS:
            return self._tradable[0]
        ids = sorted(int(i) for i in self.client.get_index("commerce/prices", priority=Priority.MARKET_SWEEP,
                                                           use_cache=False))
        self._tradable = (ids, now)
        return ids

    def watch_ids(self) -> list[int]:
        """The five-minute lane: exactly the ids of the lane's file.

        Since block 18 (section 3) the lane is the items he watches - his manual
        list and his watch conditions - the fast flips list and the items of his
        open buy orders and sell listings, cut to what the trading post lists.
        Everything else he holds rides the hourly full book.  The flips list is
        worked out by this recorder after every hourly book (``work_out_the_lane``);
        until the first one, the lane is the other three.
        """
        return list(self.lane_now()["ids"])

    @property
    def lane_path(self) -> Path:
        return self.state_dir / LANE_FILENAME

    def read_lane(self) -> dict[str, Any]:
        """The lane's file as written, or nothing: a plain file of this PC."""
        from .wholefile import read_whole

        found = read_whole(self.lane_path, what="the five-minute lane", log=self.log)
        return dict(found.data) if isinstance(found.data, dict) else {}

    def open_order_ids(self) -> set[int]:
        """The items of his open buy orders and sell listings, off the newest
        finished transactions snapshot on this PC that read them - what is open
        is that snapshot's alone, as the ledger has it.  Only the newest files
        are opened (newest first, until one answers), never his whole history."""
        from .shared import whole_files
        from .transactions import CURRENT_AREAS

        try:
            for path in reversed(whole_files(self.archive_root / "transactions")):
                stat = path.stat()
                stamp = (str(path), stat.st_size, stat.st_mtime_ns)
                if stamp == self._orders_seen[0]:
                    return set(self._orders_seen[1])
                _, rows, trailer = iter_snapshot(path)
                ids: set[int] = set()
                answered = False
                for row in rows:
                    kind = row.get("kind")
                    if kind in CURRENT_AREAS:
                        answered = True
                        ids.add(int(row["item_id"]))
                    elif kind == "area" and str(row.get("area")) in CURRENT_AREAS and row.get("observed"):
                        answered = True
                if trailer.get("complete", False) and answered:
                    self._orders_seen = (stamp, ids)
                    return set(ids)
        except Exception as exc:                     # noqa: BLE001 - never a reason the lane stops
            self.log.warning("open orders could not be read for the lane: %s", exc)
        return set(self._orders_seen[1])

    def lane_now(self, *, flips: Iterable[int] | None = None, at: str | None = None) -> dict[str, Any]:
        """The lane as it stands, written to its file when it changed: his manual
        list, his conditions and his open orders read now, the flips list from
        the last time it was worked out (or ``flips`` when it just was)."""
        with self._lane_lock:
            held = self.read_lane()
            tradable = set(self.tradable_ids())
            manual = sorted(int(i) for i in self.watchlist.ids() if int(i) in tradable)
            conditions = sorted(int(i) for i in self.condition_ids() if int(i) in tradable)
            orders = sorted(int(i) for i in self.open_order_ids() if int(i) in tradable)
            if flips is not None:
                listed, flips_at = sorted({int(i) for i in flips if int(i) in tradable}), at
            else:
                listed, flips_at = [int(i) for i in held.get("flips") or ()], held.get("at")
            lane = {"at": flips_at, "manual": manual, "conditions": conditions, "flips": listed,
                    "orders": orders, "ids": sorted(set(manual) | set(conditions) | set(listed) | set(orders))}
            if {k: held.get(k) for k in lane} != lane:
                from .wholefile import save_whole

                try:
                    save_whole(self.lane_path, lane, log=self.log)
                except OSError as exc:
                    self.log.warning("the five-minute lane could not be written: %s", exc)
            return lane

    def work_out_the_lane(self) -> None:
        """The fast flips list, worked out here after the fold (block 18, section
        3), onto the lane.  While the fold cannot answer yet the lane keeps the
        list it had; the window's own flips box is not touched."""
        from .flips import find

        try:
            rows, looked = find(archive_dir=self.archive_root, moves=self.moves,
                                reference_dir=self.settings.reference.directory, items={}, now=self.clock.now())
        except Exception as exc:                     # noqa: BLE001 - the lane keeps what it had
            self.log.warning("the flips list could not be worked out for the lane: %s", exc)
            return
        if looked.get("counting"):
            self.log.info("flips list for the lane waits %s", fields(why=looked["counting"]))
            return
        lane = self.lane_now(flips=[f.item_id for f in rows], at=self.clock.now().isoformat())
        self.log.info("five-minute lane %s", fields(flips=len(lane["flips"]), lane=len(lane["ids"])))

    def lane_health(self) -> dict[str, Any]:
        """The lane's counts for the health file, and whether its flips list is stale."""
        lane = self.read_lane()
        said = {part: len(lane.get(part) or ()) for part in ("manual", "conditions", "flips", "orders")}
        said["lane"] = len(lane.get("ids") or ())
        said["lane_at"] = lane.get("at")
        stale = ""
        if lane.get("at"):
            at = parse_time(str(lane["at"]))
            if at is not None and (self.clock.now() - at).total_seconds() > LANE_STALE_HOURS * 3600:
                stale = LANE_STALE_WORDS.format(when=at.astimezone().strftime("%H:%M"), hours=LANE_STALE_HOURS)
        elif lane:
            stale = LANE_NO_FLIPS_YET
        said["lane_stale"] = stale
        return said

    def condition_ids(self) -> set[int]:
        """The items on his Market watch list.  Read, never written."""
        from .conditions import WatchList

        try:
            return WatchList(self.settings.storage.state_directory).ids()
        except Exception:                # noqa: BLE001 - his list is never a reason to stop
            return set()

    def holdings_available(self) -> tuple[bool, str | None]:
        """Whether holdings can be read with this key, checked once against /v2/tokeninfo."""
        if "holdings" not in self.jobs:
            return False, "holdings recording is turned off (market.record_holdings)"
        if not self.client.has_key:
            return False, "no API key is set - the watchlist is the manual list only"
        if self._holdings_checked:
            return self._holdings_reason is None, self._holdings_reason
        try:
            self.client.validate_permissions(HOLDINGS_FEATURES)
            self._holdings_reason = None
            self._holdings_checked = True
        except MissingPermissionError as exc:
            self._holdings_reason = f"the API key cannot read holdings: {exc}"
            self._holdings_checked = True
        except GW2Error as exc:
            # Could not verify (network?).  Try again next time rather than deciding.
            return False, f"could not verify the key yet: {exc}"
        return self._holdings_reason is None, self._holdings_reason

    def transactions_available(self) -> tuple[bool, str | None]:
        """Whether the account's trading-post transactions can be read with this key."""
        if "transactions" not in self.jobs:
            return False, "transactions recording is turned off (market.record_transactions)"
        if not self.client.has_key:
            return False, "no API key is set"
        if self._transactions_checked:
            return self._transactions_reason is None, self._transactions_reason
        try:
            self.client.validate_permissions(TRANSACTION_FEATURES)
            self._transactions_reason = None
            self._transactions_checked = True
        except MissingPermissionError as exc:
            self._transactions_reason = f"the API key cannot read trading-post transactions: {exc}"
            self._transactions_checked = True
        except GW2Error as exc:
            return False, f"could not verify the key yet: {exc}"
        return self._transactions_reason is None, self._transactions_reason

    # -------------------------------------------------------- schedule ----

    def _schedule_path(self) -> Path:
        return self.state_dir / SCHEDULE_FILENAME

    def _load_schedule(self) -> dict[str, dict[str, Any]]:
        """When each job last ran and is next due - never "every job, now" for a cut file.

        On 16 September a cut schedule read as empty with no line in the log, so
        the recorder ran every job at once, the hourly full-depth sweep included:
        140 requests nobody had asked for.  Now the newest whole copy is used; with
        none, the times are rebuilt from the health file the recorder writes every
        minute; with neither, each job waits its own interval from now.
        """
        from .wholefile import read_whole

        read = read_whole(self._schedule_path(), what="the recorder's schedule", log=self.log)
        if read.missing:
            return {}
        if read.usable and isinstance(read.data, dict):
            return read.data
        rebuilt: dict[str, dict[str, Any]] = {}
        said = read_health(self.settings) or {}
        for name, job in (said.get("jobs") or {}).items():
            if isinstance(job, dict) and (job.get("next_due") or job.get("last")):
                rebuilt[name] = {"next_due": job.get("next_due"), "last": job.get("last")}
        if rebuilt:
            self.log.warning("schedule rebuilt %s", fields(jobs=len(rebuilt), note="from the health file's last run times"))
            return rebuilt
        now = self.clock.now()
        self.log.warning("schedule rebuilt %s", fields(note="nothing to rebuild it from; each job waits its own interval"))
        return {job.name: {"next_due": (now + _dt.timedelta(seconds=job.interval_seconds)).isoformat()}
                for job in self.jobs.values()} if hasattr(self, "jobs") else {}

    def _save_schedule(self) -> None:
        from .wholefile import save_whole

        save_whole(self._schedule_path(), self.schedule, log=self.log)

    def next_due(self, name: str) -> _dt.datetime | None:
        raw = self.schedule.get(name, {}).get("next_due")
        if not raw:
            return None
        try:
            return _dt.datetime.fromisoformat(raw)
        except ValueError:
            return None

    def due_jobs(self, now: _dt.datetime | None = None, *, force: bool = False) -> list[Job]:
        """Jobs whose time has come, fast lane first."""
        now = now or self.clock.now()
        due = []
        for job in self.jobs.values():
            when = self.next_due(job.name)
            if force or when is None or when <= now:
                due.append(job)
        # Priority first, then the registration order (holdings before the watch
        # sweep it feeds) - never "whichever was due first", which would let
        # the watch sweep run on stale holdings.
        order = list(self.jobs)
        due.sort(key=lambda j: (int(j.priority), order.index(j.name)))
        return due

    def seconds_until_next(self, now: _dt.datetime | None = None) -> float:
        now = now or self.clock.now()
        waits = []
        for job in self.jobs.values():
            when = self.next_due(job.name)
            waits.append(0.0 if when is None else max(0.0, (when - now).total_seconds()))
        return min(waits) if waits else 60.0

    # ------------------------------------------------------------ runs ----

    def run_job(self, job: Job, *, stop: threading.Event | None = None) -> JobRun:
        _started_at = self.clock.now()
        with self._beating(job):
            if job.scope == "holdings":
                run = self._run_holdings(job)
            elif job.scope == "account":
                run = self._run_account(job)
            elif job.scope == "transactions":
                run = self._run_transactions(job)
            else:
                run = self._run_sweep(job, stop=stop)
            if job.name == "prices" and run.ok:
                self._note_empty_prices(self._sweep_counts, run.run_id)
                self._sweep_counts = {}
                self._fold_series(run)
                self._record_exchange(run)
            if job.name in ("prices", "listings-watch") and run.ok:
                self._check_his_conditions(job.name)
            if job.name in ("listings", "listings-watch") and run.ok:
                self._note_book_pace(job.name, self._sweep_marks.pop(job.name, {}),
                                     run.started_at)
            if job.name == "listings" and run.ok:
                # The new book against the one before it, on the fold's own
                # thread: a sweep never waits for it (block 15, section 2a).
                self.moves_folder.wake()
        finished = self.clock.now()
        run.finished_at = finished.isoformat()
        run.overran = run.seconds > job.interval_seconds
        if run.overran:
            self.log.warning(
                "job overran %s",
                fields(job=job.name, seconds=round(run.seconds, 1), interval=job.interval_seconds,
                       note="took longer than its interval; the next snapshot is later than planned"),
            )
        entry = self.schedule.setdefault(job.name, {})
        entry["last"] = run.to_dict()
        if run.ok:
            # When it last read what it is for: the cell's age counts from here.
            entry["last_good"] = run.finished_at
        # Measured from the start, so "every 5 minutes" is the spacing between
        # snapshots rather than 5 minutes plus however long the sweep took - a
        # prices sweep of 27,987 items takes about a minute, which was turning a
        # 5-minute job into a 6-minute one.  Never earlier than now, so a run that
        # overran its own interval is followed by one run, not a burst of them.
        due = _started_at + _dt.timedelta(seconds=job.interval_seconds)
        entry["next_due"] = max(due, finished).isoformat()
        self._save_schedule()
        self.last_runs[job.name] = run
        # A snapshot written is a snapshot another PC can read, a minute later at most.
        self._publish("archive")
        return run

    @contextmanager
    def _beating(self, job: Job) -> Any:
        """A heartbeat every minute while one job runs, saying what it is on.

        The heartbeat used to be written only between jobs.  The hourly
        full-depth sweep takes three to four minutes and wrote nothing in that
        time - 10:02 to 10:06 on 16 September, 21:55 to 22:00 the night before -
        so every hour the health window called a working recorder frozen and
        told the owner to end it in Task Manager.  The same fault the refresh job
        had before it learned to beat during a long pull.

        On the wall clock rather than the recorder's, because the point is to be
        seen from outside while the thread doing the work is busy.
        """
        self.doing = DOING_WORDS.get(job.name, job.name)
        stop = threading.Event()

        def beat() -> None:
            while not stop.wait(self.HEARTBEAT_SECONDS):
                try:
                    self.write_health()
                    self.log.info("heartbeat %s", self.heartbeat())
                except Exception:  # noqa: BLE001 - a heartbeat is never what fails the work
                    pass

        thread = threading.Thread(target=beat, name=f"recorder-heartbeat-{job.name}", daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=5.0)
            self.doing = ""

    def _run_holdings(self, job: Job) -> JobRun:
        started = self.clock.monotonic()
        run_id = new_request_id()
        run = JobRun(name=job.name, run_id=run_id, started_at=self.clock.now().isoformat())
        available, reason = self.holdings_available()
        if not available:
            run.error = reason
            run.seconds = self.clock.monotonic() - started
            self.log.warning("holdings skipped %s", fields(reason=reason))
            return run
        # One characters request feeds both snapshots: holdings (items) and
        # the fast half of the account (crafting levels, gear, the wallet).
        try:
            characters = fetch_characters(self.client, priority=job.priority)
        except GW2Error as exc:
            characters = None
            run.problems.append(f"characters: {exc}")
        rows, problems = fetch_holdings(self.client, priority=job.priority, characters=characters)
        run.problems.extend(problems)
        writer = SnapshotWriter.start(self.archive_root, job.kind, run_id, self.clock.now(),
                                      compress=self.settings.market.compress)
        writer.write_header(self._header(job, run_id, ids=None))
        writer.write_rows(rows)
        run.output = str(writer.finish({"records": len(rows), "problems": problems,
                                        "finished_at": self.clock.now().isoformat()}))
        run.records = len(rows)

        account_rows, account_problems = fetch_account_rows(self.client, characters=characters,
                                                            priority=job.priority, areas=FAST_AREAS)
        run.problems.extend(account_problems)
        account_writer = SnapshotWriter.start(self.archive_root, "account", run_id, self.clock.now(),
                                              compress=self.settings.market.compress)
        account_writer.write_header({**self._header(job, run_id, ids=None), "kind": "account"})
        account_writer.write_rows(account_rows)
        account_writer.finish({"records": len(account_rows), "problems": account_problems,
                               "finished_at": self.clock.now().isoformat()})
        run.records += len(account_rows)
        self._watch_for_a_forge(rows)
        run.seconds = self.clock.monotonic() - started
        self._holdings_ids = item_ids(rows)
        self.schedule["_holdings"] = {"ids": sorted(self._holdings_ids), "at": self.clock.now().isoformat()}
        if problems:
            run.error = "; ".join(problems) if not rows else None
        self.log.info("holdings %s", fields(items=len(rows), distinct=len(self._holdings_ids),
                                             problems=len(problems) or None, seconds=round(run.seconds, 1)))
        return run

    def _watch_for_a_forge(self, rows: list[dict[str, Any]]) -> None:
        """Did a legendary arrive while other things left?

        Two consecutive reads of what he holds, ten minutes apart, are all this
        is.  It never decides anything: where it sees a forge nothing on record
        explains, it writes down a question for the window to put in front of
        him, and his answer is the recipe.  A fault here is a warning in the log
        and nothing else - the recorder's job is recording, and this rides along.

        The equipped rows that come down the account cycle are not passed in any
        more: what a character wears is no part of this watch (block 10, section
        1).
        """
        try:
            from .forgewatch import ForgeWatch, Matched, Quiet, armory_counts, counts_from, write_down
            from .projects import ProjectStore

            state_dir = Path(self.settings.storage.state_directory)
            # What he holds: the bags, the bank, material storage and the shared
            # slots, and nothing else.  What his characters are WEARING is no
            # part of this watch (block 10, section 1) - a legendary worn out of
            # the armory was counted twice and read as a forge on every gear
            # change.  The armory goes in beside it, on its own terms.
            held = counts_from(rows)
            armory = armory_counts(self.settings.storage.directory)
            store = ProjectStore.load(state_dir)
            with self._ways_on_record(state_dir) as (recipes_for, sold_for):
                watch = ForgeWatch(state_dir, archive_root=self.settings.storage.directory,
                                   reference_dir=self.settings.reference.directory,
                                   goals={p.item_id for p in store.projects if p.item_id},
                                   recipes_for=recipes_for, sold_for=sold_for)
                seen = watch.look(held, armory=armory, now=self.clock.now())
                if isinstance(seen, Matched):
                    # The data already knew how it is made, so he is not asked: the
                    # forge is written down and the Command Center says it once.
                    write_down(state_dir, seen, now=self.clock.now())
                    self.log.info("forge matched %s", fields(item=seen.item, id=seen.item_id,
                                                             inputs=len(seen.left), by=seen.whose,
                                                             note="written down; he was not asked"))
                elif isinstance(seen, Quiet):
                    # A way on record makes it: nobody is asked and nothing is
                    # written.  One line says what was seen and why.
                    self.log.info("forge not asked %s", fields(item=seen.item, id=seen.item_id,
                                                               left=len(seen.left),
                                                               because=seen.because,
                                                               said=seen.words))
                elif seen is not None:
                    self.log.info("forge seen %s", fields(item=seen.item, id=seen.item_id,
                                                          left=len(seen.left),
                                                          named_by="what left",
                                                          note="nothing on record makes it"))
                # The rule changed under the questions that were already waiting:
                # one it would not ask today is closed rather than left in front
                # of him to answer on the old rule.
                self._close_the_ones_nobody_asks(watch, state_dir)
        except Exception as exc:  # noqa: BLE001 - never the reason a holdings cycle fails
            self.log.warning("could not look for a forge on the account: %s", exc, exc_info=True)

    @contextmanager
    def _ways_on_record(self, state_dir: Path) -> Any:
        """Every way of getting a thing that anybody has written down.

        Two callables: what makes it, and who sells it.  Between them they are
        the whole of "nothing on record makes this", which is the only case he
        is ever asked about (block 10, section 1).

        What makes it: his own recorded recipes first, because they are his,
        then the Mystic Crafting addon's recipes - the forge ones and the rest -
        and then ArenaNet's own crafting recipes.  Who sells it: the addon's
        live vendor offers and gw2.app's page for the thing, both of which leave
        out a vendor who is not there any more.

        The addon's database is opened for this one look and closed after it:
        one connection, on one thread, which is the only way that library is
        safe to use.  ArenaNet's recipes are 8 MB on disk and are read once, the
        first time something actually appears - never on a quiet cycle.
        """
        from .forgewatch import api_recipes_by_output
        from .graph.curated import MysticCraftingData
        from .graph.gw2app_data import Gw2AppData
        from .recipes import RecipeBook

        book = RecipeBook.load(state_dir)
        addon = None
        try:
            addon = MysticCraftingData.load(self.settings.reference.directory)
        except Exception as exc:                 # noqa: BLE001 - his own recipes still count
            self.log.warning("could not read the addon's recipes: %s", exc)
        gw2app = Gw2AppData(self.settings.reference.directory)
        theirs: dict[str, Any] = {}

        def arenanet(item_id: int) -> tuple[Any, ...]:
            if "recipes" not in theirs:
                theirs["recipes"] = api_recipes_by_output(self.settings.reference.directory)
            return tuple(theirs["recipes"].get(int(item_id)) or ())

        def on_record(item_id: int) -> tuple[Any, ...]:
            found = tuple(book.for_output(int(item_id)))
            if addon is not None:
                try:
                    found += tuple(r for r in addon.forge_recipes(int(item_id)) if not r.random)
                    found += tuple(addon.other_recipes(int(item_id)))
                except Exception:                # noqa: BLE001
                    pass
            try:
                found += arenanet(item_id)
            except Exception as exc:             # noqa: BLE001 - the others still count
                self.log.warning("could not read ArenaNet's recipes: %s", exc)
            return found

        def sold_by(item_id: int) -> tuple[str, ...]:
            names: list[str] = []
            if addon is not None:
                try:
                    names += [o.vendor_name for o in addon.vendor_offers(int(item_id))]
                except Exception:                # noqa: BLE001
                    pass
            try:
                names += [o.vendor_name for o in gw2app.vendor_offers(int(item_id))]
            except Exception:                    # noqa: BLE001
                pass
            return tuple(dict.fromkeys(n for n in names if n))

        try:
            yield on_record, sold_by
        finally:
            if addon is not None:
                try:
                    addon._conn.close()
                except Exception:                # noqa: BLE001 - closing is a courtesy
                    pass

    def _close_the_ones_nobody_asks(self, watch: Any, state_dir: Path) -> None:
        """Questions still waiting that the rule as it is now would not ask."""
        from .forgewatch import Questions

        questions = Questions.load(state_dir)
        closed = []
        for question in questions.waiting:
            because = watch.not_asked_any_more(question)
            if because:
                question.not_asked_any_more = because
                closed.append(question)
        if not closed:
            return
        questions.save()
        for question in closed:
            self.log.info("forge question closed %s", fields(
                item=question.item, because=question.not_asked_any_more,
                note="not asked any more"))

    def _run_account(self, job: Job) -> JobRun:
        """What he has unlocked, trained and finished.

        The slow half of the account, on its own cycle: these move a few times a
        week, and story and hero points cost two requests per character.  It
        writes the same kind of snapshot as the fast half, carrying only the
        areas it asked about - the loader keeps the rest from the last snapshot
        that did ask, with that snapshot's date.
        """
        started = self.clock.monotonic()
        run_id = new_request_id()
        run = JobRun(name=job.name, run_id=run_id, started_at=self.clock.now().isoformat())
        if not self.client.has_key:
            run.error = "no API key is set"
            run.seconds = self.clock.monotonic() - started
            self.log.warning("account skipped %s", fields(reason=run.error))
            return run
        rows, problems = fetch_account_rows(self.client, priority=job.priority, areas=SLOW_AREAS)
        run.problems.extend(problems)
        observed = [r for r in rows if r.get("kind") == "area" and r.get("observed")]
        writer = SnapshotWriter.start(self.archive_root, job.kind, run_id, self.clock.now(),
                                      compress=self.settings.market.compress)
        writer.write_header({**self._header(job, run_id, ids=None), "kind": "account"})
        writer.write_rows(rows)
        run.output = str(writer.finish({"records": len(rows), "problems": problems,
                                        "finished_at": self.clock.now().isoformat()}))
        run.records = len(rows)
        run.seconds = self.clock.monotonic() - started
        if problems and not observed:
            # Every area failed.  The snapshot is still written - each area says
            # it was not observed - but this is a failed read, and the health
            # cell said "Account read · just now" over one on 16 September.
            run.error = problems[0]
        self.log.info("account %s", fields(rows=len(rows), problems=len(problems) or None,
                                           seconds=round(run.seconds, 1)))
        return run

    def _known_transactions_path(self) -> Path:
        return self.state_dir / KNOWN_TRANSACTIONS_FILENAME

    def _load_known_transactions(self) -> dict[str, dict[str, str]]:
        path = self._known_transactions_path()
        if not path.is_file():
            return {}
        try:
            data = json.loads(shared.read_text(path))
            return {str(k): {str(i): str(s) for i, s in v.items()} for k, v in data.items() if isinstance(v, dict)}
        except (OSError, json.JSONDecodeError, AttributeError):
            return {}

    def _run_transactions(self, job: Job) -> JobRun:
        """The account's own trades: new history rows, plus the open orders and the
        delivery box as they stand.  Nothing new and nothing changed: no file."""
        started = self.clock.monotonic()
        run_id = new_request_id()
        run = JobRun(name=job.name, run_id=run_id, started_at=self.clock.now().isoformat())
        available, reason = self.transactions_available()
        if not available:
            run.error = reason
            run.seconds = self.clock.monotonic() - started
            self.log.warning("transactions skipped %s", fields(reason=reason))
            return run
        known = self._load_known_transactions()
        rows, newly, problems = fetch_transactions(self.client, known=known, priority=job.priority, request_id=run_id)
        run.problems.extend(problems)
        new_history = sum(len(v) for v in newly.values())
        print_id = current_fingerprint(rows)
        entry = self.schedule.setdefault(job.name, {})
        changed = new_history > 0 or entry.get("fingerprint") != print_id or bool(problems)
        if changed:
            writer = SnapshotWriter.start(self.archive_root, job.kind, run_id, self.clock.now(),
                                          compress=self.settings.market.compress)
            writer.write_header(self._header(job, run_id, ids=None))
            writer.write_rows(rows)
            run.output = str(writer.finish({"records": len(rows), "new_history": new_history, "problems": problems,
                                            "finished_at": self.clock.now().isoformat()}))
            run.records = len(rows)
            entry["fingerprint"] = print_id
            merged = {kind: {**known.get(kind, {}), **ids} for kind, ids in newly.items()}
            for kind, ids in known.items():
                merged.setdefault(kind, dict(ids))
            write_json_atomically(self._known_transactions_path(), prune_known(merged, self.clock.now()))
        run.seconds = self.clock.monotonic() - started
        if problems and not rows:
            run.error = "; ".join(problems)
        # Counts only: transaction ids never reach the log (scope spec §7.8).
        self.log.info("transactions %s", fields(new_history=new_history, open_orders=sum(1 for r in rows if str(r.get("kind", "")).startswith("current_")),
                                                 written="yes" if changed else "nothing new", problems=len(problems) or None,
                                                 seconds=round(run.seconds, 1)))
        return run

    # --------------------------------------------- a sweep that came back empty --

    #: How much of a prices sweep may come back with nothing on either side -
    #: for items that had units in the read before - before it is worth a line
    #: in the log.  One item losing every buy order and every listing in five
    #: minutes happens; a fortieth of the market doing it at once does not.
    EMPTY_SHARE = 0.01
    EMPTY_SWEEP = ("the prices sweep answered every id and carried no buy orders and no listings "
                   "for {count:,} of {total:,} items ({share:.1%}) that had units in the read "
                   "before; nothing is rewritten and the rows stand as the API sent them")

    def _note_empty_prices(self, marks: dict, run_id: str) -> None:
        """Say so when a sweep comes back empty for a crowd of items at once.

        On 14 September at 19:54:42Z one sweep did this for 2,674 of 27,987
        items - 17,473,787 listed units that were there five minutes before and
        back five minutes later.  Nothing here changes the archive: the row is
        what the API said, and this is the note that says it was strange.
        """
        before = self._price_marks
        self._price_marks = marks
        if not before or not marks:
            return
        both = marks.keys() & before.keys()
        if not both:
            return
        gone = [i for i in both if marks[i] == (0, 0) and before[i] != (0, 0)]
        if len(gone) <= len(both) * self.EMPTY_SHARE:
            return
        self.log.warning("empty prices sweep %s", fields(
            run=run_id[:8], items=len(gone), swept=len(both),
            note=self.EMPTY_SWEEP.format(count=len(gone), total=len(both),
                                         share=len(gone) / len(both))))

    # ------------------------------------------------- the book's real pace --

    #: Where the measurement is kept.  Its own small file: it is a measurement
    #: about the recorder, not a record of the market.
    BOOK_CADENCE = "book-cadence.json"
    #: How many reads of each lane are kept.  A day of the fast lane is 288.
    CADENCE_KEEPS = 400

    def _book_mark(self, row: Mapping[str, Any]) -> int:
        """A small stand-in for one item's whole book, for telling two reads apart.

        The whole book, not its top: a read that moved a tier three deep is a
        read that changed, and counting only the top would say the book stood
        still while somebody's order moved.
        """
        def side(raw: Any) -> tuple[tuple[int, int], ...]:
            return tuple((int(t.get("unit_price") or 0), int(t.get("quantity") or 0))
                         for t in (raw or ()))

        return hash((side(row.get("buys")), side(row.get("sells"))))

    def _note_book_pace(self, job_name: str, marks: dict, at: str) -> None:
        """How much of this lane's book actually changed since its last read.

        The owner's question, measured rather than assumed: the API served four
        identical 5-minute reads of commerce/listings on 15 September while
        commerce/prices moved the lowest listing five times in the same window.
        Nothing is changed by this - the lane's clock is his to set - it is
        written down so there is something to decide from.
        """
        before = self._book_marks.get(job_name)
        self._book_marks[job_name] = marks
        if not marks:
            return
        read: dict[str, Any] = {"at": at, "items": len(marks)}
        if before:
            both = marks.keys() & before.keys()
            changed = sum(1 for i in both if marks[i] != before[i])
            read["compared"] = len(both)
            read["changed"] = changed
            read["share"] = round(changed / len(both), 4) if both else None
        try:
            self._save_book_pace(job_name, read)
        except OSError as exc:                  # noqa: BLE001 - never stops a sweep
            self.log.warning("could not write the book cadence: %s", exc)
            return
        if read.get("share") is not None and self._say_pace(job_name, at):
            share = "{:.1%}".format(read["share"])
            self.log.info("book pace %s", fields(
                lane=job_name, items=read["compared"], changed=read["changed"], share=share))

    def _say_pace(self, job_name: str, at: str) -> bool:
        """Once an hour per lane: a line every five minutes is not a measurement."""
        said = self._book_said.get(job_name)
        if said and str(at)[:13] == said[:13]:
            return False
        self._book_said[job_name] = str(at)
        return True

    def _save_book_pace(self, job_name: str, read: dict) -> None:
        path = Path(self.settings.storage.state_directory) / "market" / self.BOOK_CADENCE
        found: dict[str, Any] = {}
        if path.is_file():
            try:
                found = json.loads(shared.read_text(path))
            except (OSError, ValueError):
                found = {}
        lanes = found.get("lanes") or {}
        lane = lanes.get(job_name) or {"reads": []}
        lane.setdefault("measuring_since", read["at"])
        reads = list(lane.get("reads") or []) + [read]
        lane["reads"] = reads[-self.CADENCE_KEEPS:]
        shares = [r["share"] for r in lane["reads"] if r.get("share") is not None]
        lane["reads_compared"] = len(shares)
        lane["share_average"] = round(sum(shares) / len(shares), 4) if shares else None
        lane["share_last"] = shares[-1] if shares else None
        lane["unchanged_reads"] = sum(1 for s in shares if s == 0)
        lanes[job_name] = lane
        write_json_atomically(path, {
            "what": "How much of the order book really changes between one read of it and the "
                    "next, per lane. Measured, not assumed: nothing here changes how often "
                    "anything is read.",
            "written_at": self.clock.now().isoformat(),
            "lanes": lanes,
        })

    def _check_his_conditions(self, job_name: str) -> None:
        """His watch list, against the read that has just landed.

        Nothing sounds here: the window on the PC he plays on sounds a met watch
        (block 34, section 4).  A condition that has just come true is written to
        the alert log with the numbers that decided it, so the Command Center's
        one quiet line can count it; a condition that was already true is not
        news again five minutes later.  A watch he switched off is not checked.

        His own file is read and never written: the note of what was true last
        time lives beside it, in a file this program owns.
        """
        from .conditions import (DEPTH, OVER_COST, Seen, WatchList, book_read, carries_a_price,
                                 decide, price_read)

        try:
            watches = WatchList(self.settings.storage.state_directory).watches
        except Exception as exc:                 # noqa: BLE001 - never stops a sweep
            self.log.warning("could not read the watch list: %s", exc)
            return
        if not watches:
            return
        prices = self._watched_rows.get("prices") or {}
        books = self._watched_rows.get("listings-watch") or {}
        met: dict[str, bool] = {}
        numbers: dict[str, Any] = {}
        empty: list[str] = []
        for watch in watches:
            if not watch.on:
                continue                          # switched off: kept, never checked (block 34, 4)
            price_row = prices.get(int(watch.item_id))
            book_row = books.get(int(watch.item_id))
            if watch.kind == DEPTH and book_row is None:
                continue                          # no new book: nothing has changed for it
            if watch.kind != DEPTH and price_row is None:
                continue
            if watch.kind == OVER_COST:
                continue                          # what he paid is the Item screen's question
            price = price_read(price_row) if price_row else None
            book = book_read(book_row) if book_row else None
            # A read that carries nothing at all is not a read: the API answers
            # a sweep with both sides empty now and then, and a condition judged
            # on one of those would flip on an absence.  Left alone until the
            # next read that carries a price.
            wanted = book if watch.kind == DEPTH else price
            if not carries_a_price(wanted):
                empty.append(watch.name or str(watch.item_id))
                continue
            decision = decide(watch, price=price, book=book)
            met[watch.id] = bool(decision.met)
            numbers[watch.id] = (watch, decision)
        if empty:
            self.log.info("watch conditions left alone %s",
                          fields(read=job_name, items=", ".join(sorted(empty)[:5]),
                                 why="that read carried no price for them"))
        if not met:
            return
        try:
            seen = Seen(self.settings.storage.state_directory)
            flipped = seen.flips(met, keep=[w.id for w in watches])
        except Exception as exc:                 # noqa: BLE001
            self.log.warning("could not write down what the conditions did: %s", exc)
            return
        if not flipped:
            return
        from .alerts import write_watch_met

        rows = []
        for key in flipped:
            watch, decision = numbers[key]
            rows.append({"watch_id": watch.id, "item_id": watch.item_id, "name": watch.name,
                         "condition": watch.words(), "decided_by": decision.decides,
                         "read_at": decision.read_at, "from": job_name})
        try:
            write_watch_met(self.settings.storage.state_directory, rows)
        except OSError as exc:
            self.log.warning("could not write down a watch condition: %s", exc)
            return
        for row in rows:
            self.log.info("watch met %s", fields(item=row["name"], condition=row["condition"],
                                                 decided=row["decided_by"]))

    def _fold_series(self, prices_run: JobRun) -> None:
        """Fold every prices snapshot not yet in the per-item series (normally just the one
        that finished).  A failure is logged and never fails the prices job."""
        started = self.clock.monotonic()
        try:
            folded = self.series.fold(self.archive_root / "prices")
        except Exception as exc:  # noqa: BLE001 - a derived store must never take the recorder down
            self.log.warning("price series not updated: %s", exc)
            prices_run.problems.append(f"price series not updated: {exc}")
            return
        if folded:
            self.log.info("price series %s", fields(folded=len(folded), seconds=round(self.clock.monotonic() - started, 1)))
            self._publish("series")

    def _record_exchange(self, prices_run: JobRun) -> None:
        """The gem exchange rate ladder, one small snapshot beside each prices sweep.
        A failure here is logged and never fails the prices job."""
        rows: list[dict[str, Any]] = []
        problems: list[str] = []
        run_id = new_request_id()
        for direction, endpoint, ladder in (("coins_to_gems", "commerce/exchange/coins", EXCHANGE_COIN_LADDER),
                                            ("gems_to_coins", "commerce/exchange/gems", EXCHANGE_GEM_LADDER)):
            for quantity in ladder:
                try:
                    result = self.client.fetch(endpoint, params={"quantity": quantity}, priority=Priority.MARKET_SWEEP,
                                               request_id=run_id, use_cache=False, record_gaps=False)
                except GW2Error as exc:
                    problems.append(f"{endpoint}?quantity={quantity}: {exc}")
                    continue
                payload = result.payload if isinstance(result.payload, dict) else {}
                try:
                    rows.append({"direction": direction, "quantity_in": quantity,
                                 "coins_per_gem": int(payload["coins_per_gem"]), "quantity_out": int(payload["quantity"]),
                                 "observed_at": self.clock.now().isoformat()})
                except (KeyError, TypeError, ValueError):
                    problems.append(f"{endpoint}?quantity={quantity}: unexpected answer {str(payload)[:80]}")
        if not rows:
            self.log.warning("exchange not recorded %s", fields(problems="; ".join(problems)[:200]))
            prices_run.problems.append("gem exchange rate not recorded: " + "; ".join(problems)[:200])
            return
        writer = SnapshotWriter.start(self.archive_root, "exchange", run_id, self.clock.now(),
                                      compress=self.settings.market.compress)
        writer.write_header({"kind": "exchange", "job": "exchange", "endpoint": "commerce/exchange",
                             "request_id": run_id, "started_at": self.clock.now().isoformat(),
                             "game_build": self.client.game_build(), "source": "gw2_api", "confidence": "confirmed",
                             "machine": self.machine, "prices_run": prices_run.run_id})
        writer.write_rows(rows)
        final = writer.finish({"finished_at": self.clock.now().isoformat(), "records": len(rows), "problems": problems})
        self.log.info("exchange recorded %s", fields(rows=len(rows), problems=len(problems) or None, file=final.name))

    def _header(self, job: Job, run_id: str, *, ids: Sequence[int] | None) -> dict[str, Any]:
        said = {
            "kind": job.kind,
            "job": job.name,
            "endpoint": job.endpoint,
            "scope": job.scope,
            "request_id": run_id,
            "started_at": self.clock.now().isoformat(),
            "game_build": self.client.game_build(),
            "schema_version": self.client.config.schema_version,
            "source": "gw2_api",
            "confidence": "confirmed",
            "machine": self.machine,
            "ids_requested": len(ids) if ids is not None else None,
        }
        levels = self._book_levels(job)
        if levels:
            # Every book in this file keeps its top so many levels a side
            # (block 18, section 2); `check` holds the rows to it.
            said["book_levels"] = levels
        return said

    def _book_levels(self, job: Job) -> int | None:
        """How many levels a side the books of this job keep; None for a job that
        writes no books, or with market.book_levels empty (every level)."""
        from .booktop import BOOK_ENDPOINT

        if job.endpoint != BOOK_ENDPOINT:
            return None
        return getattr(self.settings.market, "book_levels", None) or None

    def _run_sweep(self, job: Job, *, stop: threading.Event | None) -> JobRun:
        started = self.clock.monotonic()
        assert job.endpoint is not None
        ids = self.tradable_ids() if job.scope == "full" else self.watch_ids()
        size = self.client.config.max_ids_per_request
        chunks = list(chunked(ids, size))
        print_id = fingerprint(ids, size)

        watched = self.condition_ids() if job.name in ("prices", "listings-watch") else set()
        if watched:
            self._watched_rows[job.name] = {}
        # How much of this lane's book changed since its last read, measured as
        # the rows go past rather than by opening the file again afterwards.
        marks = {} if job.name in ("listings", "listings-watch") else None
        # And what each item had on each side, for the prices lane alone.
        counts = {} if job.name == "prices" else None
        state = self.progress.load(job.name)
        part = Path(state.output_file) if state and state.output_file else None
        resumed = bool(state and not state.complete and state.fingerprint == print_id
                       and state.completed_chunks and part and part.is_file())
        if resumed:
            assert state is not None and part is not None
            self._cut_back_to_the_saved_chunk(job, state, part)
            writer = SnapshotWriter(part, compress=self.settings.market.compress)
        else:
            state = SweepState(endpoint=job.name, run_id=new_request_id(),
                               started_at=self.clock.now().isoformat(), fingerprint=print_id,
                               chunk_size=size, total_chunks=len(chunks), total_ids=len(ids))
            writer = SnapshotWriter.start(self.archive_root, job.kind, state.run_id, self.clock.now(),
                                          compress=self.settings.market.compress)
            state.output_file = str(writer.part)
            writer.write_header(self._header(job, state.run_id, ids=ids))
            state.part_bytes = writer.part.stat().st_size
        assert state is not None
        # The top of each book only (block 18, section 2): None writes it whole.
        from .booktop import cut_row

        levels = self._book_levels(job)
        run = JobRun(name=job.name, run_id=state.run_id, started_at=state.started_at, ids=len(ids),
                     resumed=resumed, records=state.records_written, missing=state.missing_ids,
                     requests=state.requests_spent)
        missing: list[str] = list(self.schedule.get(job.name, {}).get("in_flight_missing", [])) if resumed else []
        self.log.info("sweep start %s", fields(job=job.name, items=len(ids), chunks=len(chunks) - len(state.completed_chunks),
                                               resumed="yes" if resumed else None, run=state.run_id[:8]))
        done = set(state.completed_chunks)
        try:
            for index, chunk in enumerate(chunks):
                if index in done:
                    continue
                if stop is not None and stop.is_set():
                    run.interrupted = True
                    break
                self.doing = f"{DOING_WORDS.get(job.name, job.name)}, chunk {index + 1} of {len(chunks)}"
                result = self.client.get_ids(job.endpoint, chunk, priority=job.priority,
                                             request_id=state.run_id, use_cache=False)
                rows = []
                for record in result.records:
                    row = dict(record.payload)
                    row["observed_at"] = record.provenance.observed_at.isoformat()
                    # The book pace compares the whole book, as the API sent it,
                    # before the top of it is all that is kept.
                    if marks is not None and row.get("id") is not None:
                        marks[int(row["id"])] = self._book_mark(row)
                    if levels:
                        cut_row(row, levels)
                    rows.append(row)
                    # Kept as it goes past, so his conditions can be decided
                    # against this read without re-opening a 28,000-row file.
                    if watched and int(row.get("id") or 0) in watched:
                        self._watched_rows.setdefault(job.name, {})[int(row["id"])] = row
                    if counts is not None and row.get("id") is not None:
                        buys, sells = row.get("buys") or {}, row.get("sells") or {}
                        counts[int(row["id"])] = (int(buys.get("quantity") or 0),
                                                  int(sells.get("quantity") or 0))
                writer.write_rows(rows)
                state.part_bytes = writer.part.stat().st_size
                missing.extend(result.missing_ids)
                state.completed_chunks.append(index)
                state.records_written += len(rows)
                state.missing_ids += len(result.missing_ids)
                state.requests_spent += result.requests_made
                self.progress.save(state)
                # The ids that fell out so far travel with the progress, so a
                # resumed sweep still reports every hole in its trailer.
                self.schedule.setdefault(job.name, {})["in_flight_missing"] = missing
                self._save_schedule()
                run.records, run.missing, run.requests = state.records_written, state.missing_ids, state.requests_spent
                if result.errors:
                    run.problems.extend(str(e) for e in result.errors)
        except KeyboardInterrupt:
            run.interrupted = True
            self.progress.save(state)
            self.log.warning("sweep interrupted %s", fields(job=job.name, done=f"{len(state.completed_chunks)}/{len(chunks)}",
                                                            note="progress saved; the next run continues from here"))
            raise
        except GW2Error as exc:
            run.error = str(exc)
            run.interrupted = True
            self.log.error("sweep stopped job=%s error=%s", job.name, exc)
            self._owe(job, state, chunks, exc)
        except OSError as exc:
            self._owe(job, state, chunks, exc)
            raise

        run.seconds = self.clock.monotonic() - started
        if marks is not None:
            self._sweep_marks[job.name] = marks
        if counts is not None:
            self._sweep_counts = counts
        if not run.interrupted and len(state.completed_chunks) == len(chunks):
            final = writer.finish({
                "finished_at": self.clock.now().isoformat(),
                "records": state.records_written,
                "missing_ids": missing,
                "requests_made": state.requests_spent,
                "resumed": resumed,
            })
            state.finished_at = self.clock.now().isoformat()
            self.progress.save(state)
            self.schedule.setdefault(job.name, {}).pop("in_flight_missing", None)
            self._paid(job, ids)
            run.output = str(final)
            self.log.info("sweep done %s", fields(job=job.name, items=len(ids), collected=run.records,
                                                  missing=run.missing or None, requests=run.requests,
                                                  seconds=round(run.seconds, 1), file=final.name))
        else:
            run.output = str(writer.part)
            self.log.warning("sweep incomplete %s", fields(job=job.name, done=f"{len(state.completed_chunks)}/{len(chunks)}",
                                                           error=run.error))
        return run

    def _cut_back_to_the_saved_chunk(self, job: Job, state: SweepState, part: Path) -> None:
        """Take off what was written after the last chunk the progress knows about.

        A sweep killed between writing a chunk's rows and saving that it had them
        fetches that chunk again when it resumes, and used to write it again: his
        115554-eb475a31 holds 28,193 rows for 27,993 ids, id 99959 at 11:56:19Z and
        again at 12:01:19Z, under a trailer that says 27,993.
        """
        if not state.part_bytes:
            return
        try:
            size = part.stat().st_size
            if size <= state.part_bytes:
                return
            with part.open("rb+") as handle:
                handle.truncate(state.part_bytes)
        except OSError as exc:
            self.log.warning("could not cut back the resumed sweep's file: %s", exc)
            return
        self.log.warning("sweep resumed %s", fields(
            job=job.name, cut=f"{size - state.part_bytes} bytes",
            note="written after the last saved chunk; that chunk is fetched and written once"))

    def _owe(self, job: Job, state: SweepState, chunks: Sequence[Sequence[int]], exc: BaseException) -> None:
        """A sweep that stopped owes its snapshot every id it did not reach.

        The gap database names them, and the health file says "owes N ids since
        HH:MM", until a sweep of that job finishes whole.
        """
        from gw2api.gaps import Gap, GapReason

        done = set(state.completed_chunks)
        owed = [str(i) for index, chunk in enumerate(chunks) if index not in done for i in chunk]
        if not owed or job.endpoint is None:
            return
        now = self.clock.now()
        held = self.owed.get(job.name) or {"since": now.isoformat()}
        self.owed[job.name] = {"ids": len(owed), "since": held["since"], "run": state.run_id,
                               "words": f"{DOING_WORDS.get(job.name, job.name)} owes {len(owed):,} ids "
                                        f"since {parse_clock(held['since'])}"}
        try:
            status = getattr(exc, "status", None)
            self.client.gaps.record(Gap(
                endpoint=job.endpoint, reason=GapReason.from_status(status) if status else GapReason.TIMEOUT,
                attempted_at=now, ids=tuple(owed), http_status=status, request_id=state.run_id,
                detail=f"the {job.name} sweep stopped at chunk {len(done) + 1} of {len(chunks)}: {exc}"))
        except Exception as problem:  # noqa: BLE001 - the health file still says it
            self.log.warning("could not write the owed ids down: %s", problem)

    def _paid(self, job: Job, ids: Sequence[int]) -> None:
        if self.owed.pop(job.name, None) is None or job.endpoint is None:
            return
        try:
            self.client.gaps.resolve(job.endpoint, [str(i) for i in ids], self.clock.now())
        except Exception as problem:  # noqa: BLE001
            self.log.warning("could not mark the owed ids paid: %s", problem)

    # ----------------------------------------------------------- loop ----

    def run_once(self, *, stop: threading.Event | None = None, force: bool = False) -> list[JobRun]:
        """Run every job that is due, fast lane first, then update the health file."""
        runs = []
        for job in self.due_jobs(force=force):
            if stop is not None and stop.is_set():
                break
            run = self._run_guarded(job, stop=stop)
            if run is not None:
                runs.append(run)
            self.write_health()
        self.cycles += 1
        self.write_health()
        return runs

    #: How long a job that could not write waits before it looks again.  A
    #: minute: a folder that comes back is written to within one, and a folder
    #: that does not costs one small probe a minute and no requests at all.
    WRITE_RETRY_SECONDS = 60.0
    #: The probe: big enough that a disk with no room says so.  A byte or two
    #: fits inside the file table and would pass on a full disk.
    PROBE_BYTES = 64 * 1024

    def _places(self, job: Job) -> list[Path]:
        """The folders a job writes into: its archive folder, and the recorder's state."""
        return [self.archive_root / job.kind, self.state_dir]

    def _still_cannot_write(self, job: Job) -> Any:
        """The trouble that stops this job, or None when every folder it needs takes a write.

        Only a folder that has already refused is probed, so the normal case costs
        nothing.  A probe that works heals the folder; one that fails keeps the
        sentence, with the time it first failed.
        """
        for place in self._places(job):
            trouble = TROUBLES.blocked(place)
            if trouble is None:
                continue
            probe = place / f".write-probe-{os.getpid()}.tmp"
            try:
                place.mkdir(parents=True, exist_ok=True)
                with probe.open("wb") as handle:
                    handle.write(b"\0" * self.PROBE_BYTES)
                    handle.flush()
                    os.fsync(handle.fileno())
                probe.unlink()
            except OSError as exc:
                try:
                    probe.unlink(missing_ok=True)
                except OSError:
                    pass
                return TROUBLES.failed(trouble.file, exc, place=place)
            TROUBLES.written(place)
            self.log.info("writes work again %s", fields(folder=str(place), since=trouble.words()))
        return None

    def _run_guarded(self, job: Job, *, stop: threading.Event | None) -> JobRun | None:
        """One job, and a write that fails is written down rather than the end of the recorder.

        On 16 September a refused rename of sweep-prices.json ended the recorder
        at 07:56:19, and in the audit a full disk ended it at its first write.
        The task started it again into the same wall.  Now the job stops, the
        health file says "cannot write <file>: <reason>, since HH:MM", and the job
        waits a minute and looks again - without spending a request on a sweep
        it could not keep.
        """
        blocked = self._still_cannot_write(job)
        if blocked is not None:
            self._wait_to_write(job)
            self.log.warning("job skipped %s", fields(job=job.name, reason=blocked.words(),
                                                      note="no requests spent; looks again in a minute"))
            return None
        try:
            return self.run_job(job, stop=stop)
        except OSError as exc:
            where = getattr(exc, "filename", None) or str(self.state_dir)
            place = self.archive_root / job.kind if str(where).lower().startswith(
                str(self.archive_root).lower()) else Path(where).parent
            trouble = TROUBLES.blocked(place) or TROUBLES.failed(where, exc, place=place)
            self.doing = ""
            self._wait_to_write(job)
            self.log.error("job could not write %s", fields(job=job.name, reason=trouble.words(),
                                                             note="the recorder carries on"))
            return None

    def _wait_to_write(self, job: Job) -> None:
        entry = self.schedule.setdefault(job.name, {})
        entry["next_due"] = (self.clock.now() + _dt.timedelta(seconds=self.WRITE_RETRY_SECONDS)).isoformat()
        try:
            self._save_schedule()
        except OSError:
            pass                                    # already written down; the next save tries again

    def run_forever(self, *, stop: threading.Event | None = None, max_cycles: int | None = None) -> int:
        stop = stop or threading.Event()
        self.log.info("market recorder starting %s", fields(
            jobs=",".join(f"{j.name}@{j.interval_minutes:g}min" for j in self.jobs.values()),
            archive=str(self.archive_root)))
        self.remove_leftovers()
        self.positions.start()
        self.compass_positions.start()
        self._stop_event = stop
        self._start_publishing()
        self._start_merging()
        self._start_listening_to_drf()
        # Every pair of full books still on this PC that is not folded yet - at
        # the first start with this code, about seven days of them - oldest first.
        self.moves_folder.wake()
        while not stop.is_set():
            try:
                self.run_once(stop=stop)
            except Exception as exc:  # noqa: BLE001 - one bad cycle is a line in the log, not the end
                self.log.error("cycle failed %s", fields(error=f"{exc.__class__.__name__}: {exc}",
                                                        note="the recorder carries on"), exc_info=True)
                self.cycles += 1
            self._merge_from_the_other_pcs()
            self._move_old_days()
            if max_cycles is not None and self.cycles >= max_cycles:
                break
            wait = min(max(1.0, self.seconds_until_next()), 60.0)
            # Beside the heartbeat in the log, and for the same reason: the
            # health file says the recorder is alive, not that it did work.
            self.write_health()
            self.log.info("heartbeat %s", self.heartbeat())
            if self.clock.wait(wait, stop):
                break
        self.positions.stop()
        self.compass_positions.stop()
        if self.drf is not None:
            self.drf.stop()
        if getattr(self, "drop_builder", None) is not None:
            self.drop_builder.stop()                # a line held for its map goes to the writer map-less
        if getattr(self, "drop_writer", None) is not None:
            self.drop_writer.stop()                 # every line heard, written before it goes
        self.moves_folder.stop()
        if self.publishing is not None:
            self.publishing.stop()
        self.write_health()
        self.log.info("market recorder stopped after %d cycle(s)", self.cycles)
        return self.cycles

    def _start_listening_to_drf(self) -> None:
        """The recorder listens to DRF from its start, always (block 17, section 4b):
        a thread of its own, with his token read from the settings file each time
        it looks, so a token he adds is heard without a restart.  What it hears is
        handed on by ``_heard_from_drf``."""
        from . import drf, droprecord

        try:
            self.drop_builder = droprecord.Builder(machine=self.machine, where=self._drop_where,
                                                   map_name=droprecord.map_namer(self.settings.reference.directory))
            self.drop_writer = droprecord.Writer(self.settings, log=self.log, machine=self.machine)
            self.drf = drf.Listener(state_dir=self.settings.storage.state_directory, machine=self.machine,
                                    token=drf.token_reader(self.settings), on_frame=self._heard_from_drf,
                                    log=self.log)
            self.drf.start()
        except Exception as exc:  # noqa: BLE001 - listening is never why the recorder does not start
            self.log.warning("could not start listening to DRF: %s", exc)
            self.drf = None

    def _heard_from_drf(self, payload: bytes, hearing: Any) -> None:
        """A frame the recorder heard, after its raw line is written: a data
        message becomes a line of the drop record (block 17, section 5), built in
        memory here and written by the writer's own thread."""
        from . import drf

        message = drf.parse(payload)
        if message is None or message.kind != drf.KIND_DATA:
            return
        line = self.drop_builder.build(message, hearing)
        if line is not None:
            # Written now - or, for a drop in the reader's hole, once the packet after
            # it lands, or map-less after a minute (block 26, section 5).
            self.drop_builder.when_whole(line, self.drop_writer.put)

    def _drop_where(self, character: str, heard_at: _dt.datetime) -> Any:
        """The newest position packet from that character's machine, as a reading
        (``droprecord.place`` decides what it places - block 26, section 5); None
        where no packet of that character has come."""
        from .droprecord import Reading

        best = None
        for ear in (self.compass_positions, self.positions):
            found = ear.latest_of(character) if ear is not None else None
            if found is None:
                continue
            position, arrived = found
            if best is None or arrived > best[1]:
                best = (position, arrived)
        if best is None:
            return None
        position, arrived = best
        return Reading(map_id=position.map_id, x=position.x, y=position.y, z=position.z, at=arrived,
                       machine=position.machine)

    def _start_merging(self) -> None:
        """What the other PCs wrote down is folded into his files here, once a minute."""
        from . import records
        from .peers import PeerMerge

        try:
            records.use(self.settings)
            # Every record of his gets its id here, before any viewer takes his files.
            records.give_ids(self.settings, log=self.log)
            self.merging = PeerMerge(self.settings, log=self.log, now=lambda: self.clock.now())
        except Exception as exc:  # noqa: BLE001 - merging is never why the recorder does not start
            self.log.warning("the merge job did not start %s", fields(error=f"{exc.__class__.__name__}: {exc}"))

    def _merge_from_the_other_pcs(self) -> None:
        """One pass of the merge job, between cycles: never while a sweep runs."""
        if self.merging is None or self.doing:
            return
        from . import records

        try:
            said = self.merging.look()
        except Exception as exc:  # noqa: BLE001 - the merge job is never why the recorder stops
            self.log.warning("the merge job failed %s", fields(error=f"{exc.__class__.__name__}: {exc}",
                                                              note="tried again next minute"), exc_info=True)
            return
        if said.get("applied"):
            # His files changed here: the owner part publishes them within the minute.
            self._publish("owner")
        records.use(self.settings)

    def _start_publishing(self) -> None:
        """Beside the sweeps, never in their way: a big copy waits while a sweep runs."""
        from .published_parts import recorder_parts, start_keeping, start_publishing

        try:
            # The last two days on the recorder's own clock, the one its snapshot folders are named by.
            parts = recorder_parts(self.settings, today=lambda: self.clock.now().astimezone(_dt.timezone.utc).date())
            keeping = self._keeper_parts()
            self.publishing = start_publishing(self.settings, "recorder", parts + keeping,
                                               log=self.log, may_go_on=lambda: not self.doing)
            if self.publishing is None:
                # No mirror is named: the keeper's parts on a worker of their own (block 40, section 1j; the block-36
                # check's Finding 3) - the recorder keeps its records whether or not it publishes a mirror.
                self.publishing = start_keeping(self.settings, keeping, keeper=self.keeper, log=self.log)
            if self.publishing is not None and self.keeper is not None:
                self.keeper.stop = self.publishing.publisher.stop
        except Exception as exc:  # noqa: BLE001 - publishing is never why the recorder does not start
            self.log.warning("publishing not started %s", fields(error=f"{exc.__class__.__name__}: {exc}"))

    def _keeper_parts(self) -> list[Any]:
        """The keeper (block 34, section 12): every record Compass cannot make again, kept on the NAS archive
        for ever, a part of this publish on its own lane.  None where it is turned off."""
        from .keeper import Keeper
        from .published_parts import keeper_parts

        root = str(getattr(self.settings.storage, "keeper_directory", "") or "").strip()
        if not root:
            # No keeper unless the settings name its folder (block 36, section 5; the check of cef1e4f, Finding
            # 15): said once, here at the start - and by the health file's row, and by `check`.
            self.log.warning("no NAS keeper folder is named in the settings %s",
                             fields(note="nothing is kept on the NAS", setting="storage.keeper_directory"))
            return []
        try:
            self.keeper = Keeper(root, Path(self.settings.storage.state_directory) / "market", log=self.log,
                                 may_go_on=lambda: not self.doing)
        except Exception as exc:  # noqa: BLE001 - the keeper is never why the recorder does not start
            self.log.warning("the keeper not started %s", fields(error=f"{exc.__class__.__name__}: {exc}"))
            return []
        return keeper_parts(self.settings, self.keeper)

    def _publish(self, *parts: str) -> None:
        if self.publishing is not None:
            self.publishing.dirty(*parts)

    #: How long before the next sweep a move stops, so the sweep is never late for it.
    MOVE_MARGIN_SECONDS = 30.0

    def _room_for_a_move(self) -> bool:
        """Between sweeps: no job running, none due within half a minute, not stopping."""
        if self._stop_event is not None and self._stop_event.is_set():
            return False
        return not self.doing and self.seconds_until_next() > self.MOVE_MARGIN_SECONDS

    def _archive_move_health(self) -> dict[str, Any]:
        try:
            if self.diet.on:
                return self.diet.to_health()
            return self.mover.to_health()
        except Exception as exc:                 # noqa: BLE001 - a line of the health file is never what fails
            return {"words": f"archive: could not be counted ({exc.__class__.__name__}: {exc})", "problem": False}

    def _move_old_days(self) -> None:
        """Once an hour, after a cycle's sweeps and never inside one: raw books older
        than storage.raw_days are removed from this PC once folded (block 18) - or,
        with raw_days empty, older than seven days go to the NAS as before."""
        if not self._room_for_a_move():
            return
        try:
            if self.diet.on:
                self.diet.look()
                return
            self.mover.look()
        except Exception as exc:  # noqa: BLE001 - moving the archive is never why the recorder stops
            self.log.warning("archive move failed %s", fields(error=f"{exc.__class__.__name__}: {exc}",
                                                            note="looked at again in an hour"), exc_info=True)

    def remove_leftovers(self) -> list[str]:
        """Its own temporary files and the archive's orphan parts, taken away at start.

        A part that a sweep's saved progress still names is the resume point and
        stays; every other ``.jsonl.part`` belongs to a run that is gone.
        """
        from .leftovers import orphan_parts, remove_leftovers

        keep = []
        for path in self.state_dir.glob("sweep-*.json"):
            try:
                raw = json.loads(shared.read_text(path))
            except (OSError, ValueError):
                continue
            if raw.get("output_file") and not raw.get("finished_at"):
                keep.append(Path(raw["output_file"]))
        try:
            return remove_leftovers([self.state_dir, self.state_dir / "series", position_feed.folder_of(
                self.settings.storage.state_directory)], log=self.log,
                parts=orphan_parts(self.archive_root), keep_parts=keep)
        except Exception as exc:  # noqa: BLE001 - tidying up is never why the recorder does not start
            self.log.warning("could not look for leftovers: %s", exc)
            return []

    # --------------------------------------------------------- health ----

    def heartbeat(self) -> str:
        limiter = self.client.limiter.snapshot()
        memory = working_set_mb()
        return fields(alive="yes", cycles=self.cycles, requests=self.client.requests_made,
                      budget=f"{limiter['level']:.0f}/{limiter['capacity']:.0f}",
                      rate_limited=limiter["rate_limit_hits"] or None,
                      watch=len(self.watch_ids()) if self._tradable else None,
                      memory=f"{memory:.0f}MB" if memory is not None else None,
                      next_in=f"{self.seconds_until_next():.0f}s" if not self.doing else None,
                      doing=self.doing or None,
                      position=self.position_clause())

    def health_payload(self) -> dict[str, Any]:
        now = self.clock.now()
        holdings_ok, holdings_reason = (True, None)
        if "holdings" in self.jobs:
            holdings_ok = self._holdings_checked and self._holdings_reason is None
            holdings_reason = self._holdings_reason
        return {
            "alive": True,
            "checked_at": now.isoformat(),
            "doing": self.doing,
            "machine": self.machine,
            # The commit it runs, read once at its start (block 51, section 3).
            "commit": running_commit(),
            "cycles": self.cycles,
            "requests_made": self.client.requests_made,
            "rate_limit": self.client.limiter.snapshot(),
            "api_key": self.client.key_health.state.value if self.client.has_key else "not set",
            "api_key_words": self.key_words(),
            "game_build": self.client.cache.game_build,
            "watchlist": {
                # The five-minute lane (block 18, section 3): each part and the
                # lane; "holdings" stays for the holdings job.
                **self._lane_health_safely(),
                "holdings": len(self._holdings_ids),
                "holdings_available": holdings_ok,
                "holdings_reason": holdings_reason,
            },
            "jobs": {
                name: {
                    "description": job.description,
                    "interval_minutes": job.interval_minutes,
                    "priority": job.priority.name,
                    "next_due": self.schedule.get(name, {}).get("next_due"),
                    "last": self.schedule.get(name, {}).get("last"),
                    "last_good": self.schedule.get(name, {}).get("last_good"),
                }
                for name, job in self.jobs.items()
            },
            "archive": str(self.archive_root),
            # Where the raw books are: this PC's seven days, the NAS's older ones,
            # or the days waiting for a NAS that does not answer.
            "archive_move": self._archive_move_health(),
            "series": self.series.usage(),
            # The fold: pairs folded, the newest, and how far the backfill is.
            "moves": self._moves_health(),
            "position": {
                "clause": self.position_clause(),
                "port": position_feed.PORT,
                "kept": self.positions.kept,
                "dropped": self.positions.dropped,
                "dropped_words": self.positions.dropped_words(),
                "problem": self.positions.problem,
                # A port another program holds turns the row red until it listens.
                "port_held": self.positions.port_held,
                # Compass's own port (block 16, section 5), and the packets each
                # feed lost to the other for the same machine and second.
                "compass_port": self.compass_positions.port,
                "compass_kept": self.compass_positions.kept,
                "compass_problem": self.compass_positions.problem,
                "compass_port_held": self.compass_positions.port_held,
                "skipped": self.positions.skipped + self.compass_positions.skipped,
            },
            # Every folder it could not write, in one sentence each, until a
            # write there works again; and the log lines it could not write.
            "cannot_write": TROUBLES.to_health(),
            # Whole files it is working around, a newer snapshot that was cut, and
            # ids a stopped sweep still owes.
            "unreadable": UNREADABLE.words(),
            # This PC's clock against the API's: the skew in use and since when.
            "clock": _clock_health(),
            "incomplete": self.incomplete_words(),
            "owes": {name: dict(owed) for name, owed in self.owed.items()},
            "log_lines_lost": lost_log_lines(),
            # The mirror on the NAS: "published 10:02", the first copy's progress, or the wait.
            "publishing": self._publishing_health(),
            # The NAS archive, the permanent record (block 34, section 12): "the NAS holds every record up to
            # 17:05", or what waits and since when, and what was refused.
            "keeper": self._keeper_health(),
            # What the other PCs wrote down and this one folded in - and what it
            # could not, because their Compass is newer than this one (block 9, 1).
            "merging": self._merging_health(),
            # DRF's live feed as this recorder hears it (block 17, section 4e):
            # listening since / not listening and why / unreachable since, the
            # messages today, the last one's time and the raw file's path.
            "drf": self._drf_health(),
        }

    def _lane_health_safely(self) -> dict[str, Any]:
        try:
            return self.lane_health()
        except Exception:                        # noqa: BLE001 - a line of the health file is never what fails
            return {"manual": len(self.watchlist.ids())}

    def _drf_health(self) -> dict[str, Any]:
        try:
            if self.drf is not None:
                return self.drf.status()
        except Exception:                        # noqa: BLE001 - a line of the health file is never what fails
            pass
        return {"state": "not listening", "reason": "the recorder has not started listening yet",
                "messages_today": 0, "last_message_at": None, "since": None, "raw_path": None,
                "machine": self.machine}

    def _moves_health(self) -> dict[str, Any] | None:
        try:
            return self.moves_folder.health()
        except Exception:                        # noqa: BLE001 - a line of the health file is never what fails
            return None

    def _merging_health(self) -> dict[str, Any] | None:
        try:
            return self.merging.to_health() if self.merging is not None else None
        except Exception:                        # noqa: BLE001 - a line of the health file is never what fails
            return None

    def _keeper_health(self) -> dict[str, Any] | None:
        try:
            keeper = getattr(self, "keeper", None)
            if keeper is None and not str(getattr(self.settings.storage, "keeper_directory", "") or "").strip():
                # No keeper folder named (block 36, section 5): the health window's row says so, in red.
                from .everywhere import KEEPER_NONE_NAMED

                return {"words": KEEPER_NONE_NAMED, "none_named": True}
            return keeper.to_health() if keeper is not None else None
        except Exception:                        # noqa: BLE001 - a line of the health file is never what fails
            return None

    def _publishing_health(self) -> dict[str, Any] | None:
        from .published_parts import publishing_health

        try:
            return publishing_health(self.publishing)
        except Exception:                        # noqa: BLE001 - a line of the health file is never what fails
            return None

    def key_words(self) -> str:
        """What the API said about the key, in one line.

        "no API key set"; "API key healthy"; "API key suspect since 09:43 (the API
        said: invalid access token)" for one cycle at most; then "API key rejected
        since 09:43 (the API said: invalid access token)".  A 400 "invalid key"
        is a rejection too; it used to read "API key healthy".  The next good read
        heals it.
        """
        from gw2api.retry import KeyState

        if not self.client.has_key:
            self._suspect_since_cycle = None
            return "no API key set"
        health = self.client.key_health
        failures = health.failures
        if health.state is KeyState.HEALTHY or not failures:
            self._suspect_since_cycle = None
            return "API key healthy"
        if self._suspect_since_cycle is None:
            self._suspect_since_cycle = self.cycles
        said = api_words(failures[-1].message)
        since = failures[0].at.astimezone().strftime("%H:%M")
        rejected = (health.state is KeyState.FAILED or self.cycles > self._suspect_since_cycle + 1
                    or any(f.status == 400 for f in failures))
        word = "rejected" if rejected else "suspect"
        return f"API key {word} since {since} (the API said: {said})"

    def incomplete_words(self) -> str:
        """"the 13:01 snapshot is incomplete; using 12:56", about the prices the screens read."""
        from .archive import incomplete_words, newest_whole

        try:
            used, skipped = newest_whole(self.archive_root / "prices", look_back=3)
        except Exception:                        # noqa: BLE001 - a clause is never what fails
            return ""
        return incomplete_words(skipped, used)

    def position_clause(self) -> str:
        """"position feed: none yet", until Black Box starts sending.

        After that, "position: Babyrasta on Bava Nisos, 1 s ago".  Only the
        name of the map is looked up, never the map.
        """
        try:
            where, problem = position_feed.read_latest_said(self.settings.storage.state_directory)
        except Exception:                        # noqa: BLE001 - never a fault of the market
            return position_feed.NONE_YET
        name = ""
        if where is not None and where.map_id is not None:
            try:
                name = map_names(str(self.settings.reference.directory)).get(where.map_id, "")
            except Exception:                    # noqa: BLE001 - a nameless map is still a map
                name = ""
        said = position_feed.health_clause(where, name, self.clock.now(), problem=problem)
        # The game's own records, when there are any (block 16, section 6): "game
        # running on CHINO-DESKTOP since 19:02" rather than a guess from packets.
        try:
            from .maps.own import game_words

            game = game_words(self.settings.storage.state_directory)
        except Exception:                        # noqa: BLE001 - never a fault of the market
            game = ""
        return f"{said} · {game}" if game else said

    def write_health(self) -> Path:
        # Two writers now - the loop between jobs and the heartbeat during one -
        # and one file: the lock keeps them from replacing it at the same moment.
        # Never the thing that ends the recorder: a health file that cannot be
        # written is written down with the rest, and the next beat tries again.
        path = self.state_dir / HEALTH_FILENAME
        with self._health_lock:
            try:
                return write_json_atomically(path, self.health_payload())
            except OSError:
                return path

    def write_ended(self, reason: str) -> None:
        """The last words in the health file: "ended: <reason>", and when."""
        path = self.state_dir / HEALTH_FILENAME
        try:
            payload = self.health_payload()
        except Exception:                        # noqa: BLE001 - the reason matters more than the rest
            payload = {"checked_at": self.clock.now().isoformat(), "machine": self.machine}
        payload.update(alive=False, ended=reason, ended_at=self.clock.now().isoformat())
        with self._health_lock:
            try:
                write_json_atomically(path, payload)
            except OSError:
                pass

    def disk_report(self) -> dict[str, Any]:
        return growth_report(self.archive_root, self.clock.now())


class RecorderAlreadyRunning(GW2Error):
    """A second recorder would double the rate-limit usage and duplicate snapshots."""


class InstanceLock:
    """One recorder per machine.

    An exclusive OS lock on a small file; the OS releases it when the process
    ends, however it ends, so a crash never leaves a stale lock behind.  (No
    pid-liveness checks: on Windows ``os.kill(pid, 0)`` would *terminate* the
    process, which is not a check.)
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._handle = None

    def acquire(self, *, note: str = "") -> "InstanceLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+", encoding="utf-8")
        try:
            try:
                import msvcrt  # Windows
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except ImportError:
                import fcntl  # POSIX
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            raise RecorderAlreadyRunning(
                "the market recorder is already running on this computer (another window, or the "
                "scheduled task); a second copy would double the rate-limit usage, so this one is not starting"
            ) from None
        self._handle = handle
        # The locked file itself cannot be read by anyone else while the lock is
        # held (Windows byte-range locks are mandatory), so the pid goes in a
        # sidecar that anything - a status command, a restart - can read.
        try:
            self.path.with_suffix(".pid").write_text(
                f"{platform.node()} pid={os.getpid()} {note}\n", encoding="utf-8")
        except OSError:
            pass
        return self

    @property
    def pid_path(self) -> Path:
        return self.path.with_suffix(".pid")

    def release(self) -> None:
        if self._handle is None:
            return
        try:
            try:
                import msvcrt
                self._handle.seek(0)
                msvcrt.locking(self._handle.fileno(), msvcrt.LK_UNLCK, 1)
            except ImportError:
                import fcntl
                fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        self._handle.close()
        self._handle = None


def read_health(settings: Settings) -> dict[str, Any] | None:
    from .viewer import state_for_reading

    path = state_for_reading(settings, "market", HEALTH_FILENAME)
    if not path.is_file():
        return None
    try:
        return json.loads(shared.read_text(path))
    except (OSError, json.JSONDecodeError):
        return None


__all__ = ["MarketRecorder", "Job", "JobRun", "read_health", "InstanceLock", "RecorderAlreadyRunning",
           "HEALTH_FILENAME", "SCHEDULE_FILENAME"]
