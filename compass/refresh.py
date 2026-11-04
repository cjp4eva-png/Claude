"""The refresh job: the reference data keeps itself current, by itself.

Everything the app knows that is not the market - what items exist, what
recipes make them, who sells what, what the wiki says about getting it - was
refreshed by somebody typing a command.  On the day the game updates that is
the day the plans are wrong, and nobody types anything at four in the morning.

So: a job that wakes every hour, asks ``/v2/build`` once, and refreshes
whatever the answer or the calendar says is due.  Its own process, its own
lock, its own health file and its own log, started by the puller's scheduled
task so no new task has to be registered.  Never inside the recorder: the
five-minute price sweep is the one thing that must not slip, and a chunked
item load takes minutes.

Gentleness is the whole design:

* a slower refill than the recorder's, so a sweep never waits behind it;
* one source at a time, with a pause between them;
* a back-off the moment the API says 429 or 5xx, rather than pressing on;
* the lowest request priority, so anything else with a key goes first.

What it never does is decide anything.  A dataset is adopted only if its
contract and the golden questions pass, exactly as when a person ran it; a
failure leaves the copy in use alone and is recorded as the reason it failed.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from gw2api.clock import Clock, SystemClock
from gw2api.errors import GW2Error, RateLimitedError, ServerError
from gw2api.observability import fields, get_logger, lost_log_lines, working_set_mb
from gw2api.settings import Settings
from gw2api.storage import TROUBLES, write_json_atomically

from . import shared
from .manifest import parse_time
from .pipeline import (DAILY_AFTER_A_BUILD_CHANGE_DAYS, RETIRED, ReferenceStore,
                       RefreshOutcome)
from .processes import machine_name
from .sources.wiki import PROGRESS_FILENAME as WIKI_PROGRESS_FILENAME
from .version import running_commit

HEALTH_FILENAME = "health.json"
LOCK_FILENAME = "refresh.lock"
STATE_DIRNAME = "refresh"
#: The job's own mark, beside the data it owns rather than in its state folder.
#: Whoever is looking at a reference directory can see who is working on it,
#: whatever state directory the looker happens to be pointed at.
MARKER_FILENAME = "refresh-job.json"

#: How long to stand off after the API says it has had enough.  Doubled on each
#: further refusal, up to an hour: whatever is wrong, hammering it is not the fix.
BACKOFF_SECONDS = 300.0
MAX_BACKOFF_SECONDS = 3600.0

#: A breath between sources.  The recorder's sweeps run every five minutes and
#: must never queue behind this; a second between datasets costs nothing here.
PAUSE_BETWEEN_SOURCES = 1.0


@dataclass
class SourceRun:
    """What one source did on one pass."""

    source: str
    action: str
    message: str
    seconds: float = 0.0
    counts: dict[str, int] = field(default_factory=dict)
    changes: list[str] = field(default_factory=list)


@dataclass
class Pass:
    """One hourly check, from the build question to the last adoption."""

    started_at: str
    finished_at: str | None = None
    game_build: int | None = None
    build_changed: bool = False
    due: list[str] = field(default_factory=list)
    runs: list[SourceRun] = field(default_factory=list)
    seconds: float = 0.0
    error: str | None = None

    @property
    def adopted(self) -> list[str]:
        return [r.source for r in self.runs if r.action == "adopted"]

    @property
    def failed(self) -> list[str]:
        return [r.source for r in self.runs if r.action in ("failed", "rejected")]

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["adopted"] = self.adopted
        out["failed"] = self.failed
        return out


class RefreshJob:
    """The hourly check, and the loop that runs it."""

    #: How often the health file is written while nothing is happening.  It says
    #: "still here", not "something happened": an hour of quiet must not make a
    #: live process look dead.
    HEARTBEAT_SECONDS = 60.0

    def __init__(
        self,
        settings: Settings,
        *,
        clock: Clock | None = None,
        logger: Any = None,
        store_provider: Callable[[], ReferenceStore] | None = None,
        build_provider: Callable[[], int | None] | None = None,
        routes_runner: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self.settings = settings
        #: How the currency routes are searched: a process of its own, unless a
        #: runner is given.  A job built on a store of its own (the tests) works
        #: them out only through the runner it was handed, never by starting one.
        self._routes_runner = routes_runner
        self._routes_by_process = store_provider is None and routes_runner is None
        #: What the last look at the currency routes found, for the log and the
        #: health row: "currency routes worked out 06:12, 131 s" (block 13, 1c).
        self.currency_routes: dict[str, Any] = {}
        self.clock = clock or SystemClock()
        self.log = logger or get_logger("refresh")
        self.state_dir = Path(settings.storage.state_directory) / STATE_DIRNAME
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._store_provider = store_provider
        self._build_provider = build_provider
        self._client: Any = None
        self.started_at: str | None = None
        #: The datasets whose clock includes a game update, learned from the
        #: store on every pass.  None until the first pass has started.
        self.follows_the_build: set[str] | None = None
        self.passes = 0
        self.adoptions = 0
        self.last_pass: Pass | None = None
        self.last_error: str | None = None
        self.last_adoption: dict[str, Any] | None = None
        self.doing: str = "starting"
        self.working_on: str | None = None
        #: Which step of that source is running, and when it started, so a long
        #: pull says what it is doing rather than going quiet for eight minutes.
        self.step: str = ""
        self.working_since: str | None = None
        self.backoff_until: float = 0.0
        #: Two writers now: the pass, and the heartbeat behind a long pull.
        self._health_lock = threading.Lock()
        self._backoff_seconds = BACKOFF_SECONDS
        self.next_check_at: str | None = None
        #: "api-minis restored from its previous copy at 10:34", one per dataset
        #: put back at start.
        self.restored: list[str] = []
        #: The mirror on the NAS: the reference datasets and this job's health.
        self.publishing: Any = None

    def _start_publishing(self) -> None:
        from .published_parts import refresh_parts, start_publishing

        try:
            self.publishing = start_publishing(self.settings, "refresh", refresh_parts(self.settings), log=self.log)
        except Exception as exc:  # noqa: BLE001 - publishing is never why the job does not start
            self.log.warning("publishing not started %s", fields(error=f"{exc.__class__.__name__}: {exc}"))

    def _publish(self, *parts: str) -> None:
        if self.publishing is not None:
            self.publishing.dirty(*parts)

    # ------------------------------------------------------------ the parts --

    @property
    def interval_seconds(self) -> float:
        return float(self.settings.reference.refresh_interval_minutes) * 60.0

    def client(self) -> Any:
        """The API client, built slower than the recorder's on purpose.

        Same key, same budget, a gentler refill: whatever this job is doing, a
        five-minute price sweep must not find the bucket empty when it starts.
        """
        if self._client is None:
            from dataclasses import replace

            from gw2api.client import GW2Client

            rate = replace(self.settings.client.rate_limit,
                           refill_per_second=float(self.settings.reference.refresh_requests_per_second))
            gentle = replace(self.settings, client=replace(self.settings.client, rate_limit=rate))
            self._client = GW2Client.from_settings(gentle)
        return self._client

    def game_build(self) -> int | None:
        """One request, for the whole pass."""
        if self._build_provider is not None:
            return self._build_provider()
        try:
            return self.client().game_build()
        except GW2Error as exc:
            self.log.warning("could not ask the game build: %s", exc)
            return None

    def say_step(self, name: str, step: str) -> None:
        """The store, telling us which step of a refresh has begun."""
        if name != self.working_on:
            return
        self.step = step
        self.write_health()

    def store(self) -> ReferenceStore:
        """A store built fresh for each pass.

        The manifest is read at construction, and something else may have
        adopted since - the owner running a refresh by hand, or this job's own
        previous pass.  Building it fresh is how the job sees that.
        """
        if self._store_provider is not None:
            store = self._store_provider()
            store.on_step = self.say_step
            return store
        from .http import HttpClient
        from .sources import all_sources

        from .verify import verifier

        http = HttpClient.from_settings(self.settings)
        store = ReferenceStore(self.settings, all_sources(self.settings, self.client, http),
                               clock=self.clock, logger=self.log,
                               verify=(verifier(self.settings, logger=self.log)
                                       if self.settings.reference.check_contracts else None))
        store.on_step = self.say_step
        return store

    # ------------------------------------------------------------- one pass --

    def check(self) -> Pass:
        """Ask what has changed, and refresh whatever is due.

        The build question is asked once and handed to the store, so twenty-
        seven datasets do not each ask for themselves.  Everything due is then
        refreshed one at a time; a failure is recorded and the rest carry on,
        because one unreachable website is not a reason to leave the other
        thirty-nine stale.
        """
        started = self.clock.monotonic()
        result = Pass(started_at=self.clock.now().isoformat())
        self.last_pass = result
        self.doing = "asking the game build"
        self.write_health()
        try:
            store = self.store()
        except Exception as exc:  # noqa: BLE001 - a pass that cannot start says why
            result.error = f"could not read the reference folder: {exc}"
            self.last_error = result.error
            self.log.warning("refresh job could not start a pass: %s", exc)
            self._finish(result, started)
            return result

        # Which datasets a game update is a reason to refresh.  Only the store
        # knows - it holds the source definitions - and the health file is
        # written every minute by a thread that must not build one, so the
        # answer is kept here as each pass learns it.
        try:
            self.follows_the_build = {name for name in store.sources
                                      if store.follows_the_build(name)}
        except AttributeError:                   # noqa: PERF203 - a store that cannot say
            pass                                 # leaves the last answer standing
        result.game_build = self.game_build()
        result.build_changed = store.note_game_build(result.game_build)
        if result.build_changed:
            update = store.manifest.game_update or {}
            self.log.warning("the game updated %s",
                             fields(previous=update.get("previous"), build=update.get("build"),
                                    behind=len(store.behind_the_update())))

        self.doing = "working out what is due"
        self.write_health()
        # This both decides and writes down the looks: a source stat'd on the
        # NAS and found unchanged is finished here and never reaches a refresh,
        # and without the note it would read as older every day for ever.
        due = [name for name, _ in store.what_is_due()]
        result.due = due
        self.log.info("refresh pass %s", fields(build=result.game_build, due=len(due),
                                                changed=result.build_changed or None))

        for name in due:
            if self._in_backoff():
                result.error = "stood off after the API asked for less"
                break
            self.doing = f"refreshing {name}"
            self.working_on = name
            self.step = ""
            self.working_since = self.clock.now().isoformat()
            self.write_health()
            with self._beating(name):
                run = self._refresh_one(store, name)
            result.runs.append(run)
            if run.action == "adopted":
                # The dataset, then the manifest last, on the NAS for another PC.
                self._publish("reference")
                self.adoptions += 1
                self.last_adoption = {"source": name, "at": self.clock.now().isoformat(),
                                      "counts": run.counts, "changes": run.changes[:5]}
            self.working_on = None
            self.step = ""
            self.working_since = None
            self.write_health()
            self.clock.wait(PAUSE_BETWEEN_SOURCES, threading.Event())

        # The currency routes, when what was adopted changed the reference they
        # rest on - or when they were behind before this pass (block 13, 1c).
        self.work_out_routes("after a pass that adopted " + ", ".join(result.adopted)
                             if result.adopted else "the saved ones rest on an older reference")
        # What moved in the gem store since the last pass, from every thing's
        # state - never from two copies of the wiki's list (block 13, 3i).
        self.note_store_changes()

        self.doing = "waiting for the next hour"
        self._finish(result, started)
        return result

    #: What "the API has asked for less" looks like, by the name of the thing
    #: raised.  Anything else - an unreachable NAS, a parse that failed - is one
    #: source's problem and no reason to stop refreshing the others.
    ASKS_FOR_LESS = ("RateLimitedError", "ServerError", "RetriesExhaustedError")

    def _refresh_one(self, store: ReferenceStore, name: str) -> SourceRun:
        started = self.clock.monotonic()
        try:
            outcome: RefreshOutcome = store.refresh(name)
        except (RateLimitedError, ServerError) as exc:
            self._stand_off(f"{name}: {exc}")
            return SourceRun(name, "failed", str(exc), self.clock.monotonic() - started)
        except Exception as exc:  # noqa: BLE001 - every failure is a recorded outcome
            self.last_error = f"{name}: {exc}"
            self.log.warning("refresh failed %s", fields(source=name, error=str(exc)))
            return SourceRun(name, "failed", str(exc), self.clock.monotonic() - started)
        if outcome.problem:
            self.last_error = f"{name}: {outcome.message}"
            if outcome.cause in self.ASKS_FOR_LESS:
                self._stand_off(f"{name}: {outcome.message}")
        elif outcome.action == "adopted":
            self._backoff_seconds = BACKOFF_SECONDS      # it is answering again
        return SourceRun(name, outcome.action, outcome.message, outcome.seconds,
                         dict(outcome.counts), list(outcome.changes))

    def _finish(self, result: Pass, started: float) -> None:
        result.seconds = self.clock.monotonic() - started
        result.finished_at = self.clock.now().isoformat()
        self.passes += 1
        # Every pass rewrites the manifest - what it looked at, what failed and when -
        # adopted or not: on the NAS for another PC's band as soon as the pass ends.
        self._publish("reference")
        self.next_check_at = (self.clock.now() + _dt.timedelta(seconds=self.interval_seconds)).isoformat()
        self.write_health()

    # ----------------------------------------------------- currency routes --

    #: What the step is called on the health row while it runs.
    ROUTES = "currency routes"
    #: A search took 131 s on his data; ten times that is a fault, not a slow day.
    ROUTES_TIMEOUT_SECONDS = 1800

    def work_out_routes(self, why: str) -> dict[str, Any]:
        """Search the currency routes once, when the reference they rest on changed.

        The refresh job is their one owner on the recording PC (block 13,
        section 1c): it asks cheaply, from the files, whether the saved routes
        still match the reference, and only when they do not does it search -
        in a process of its own that ends, so this job's memory stays flat.
        """
        if not (self._routes_by_process or self._routes_runner is not None):
            return self.currency_routes
        from .graph.factory import routes_due

        try:
            due, _, saved = routes_due(self.settings)
        except Exception as exc:  # noqa: BLE001 - a question that cannot be asked is said
            self.currency_routes = {"state": "failed", "error": f"could not compare: {exc}",
                                    "checked_at": self.clock.now().isoformat()}
            return self.currency_routes
        if not due:
            self.currency_routes = {"state": "current", "worked_out_at": saved.found_at,
                                    "seconds": round(float(saved.seconds or 0.0), 1),
                                    "checked_at": self.clock.now().isoformat()}
            return self.currency_routes
        self.currency_routes = {"state": "working", "since": self.clock.now().isoformat(), "why": why}
        self.doing = "working out the currency routes"
        self.working_on = self.ROUTES
        self.step = ""
        self.working_since = self.clock.now().isoformat()
        self.write_health()
        started = self.clock.monotonic()
        try:
            with self._beating(self.ROUTES):
                said = dict(self._run_routes())
        except Exception as exc:  # noqa: BLE001 - one failed search is said, never fatal
            said = {"state": "failed", "error": f"{exc.__class__.__name__}: {exc}"}
        finally:
            self.working_on = None
            self.working_since = None
        said["took"] = round(self.clock.monotonic() - started, 1)
        said["checked_at"] = self.clock.now().isoformat()
        said["why"] = why
        self.currency_routes = said
        if said.get("state") in ("worked out", "current"):
            self.log.info("%s", routes_words(said))
            # The routes are one of his owner files: the recorder publishes them
            # for a viewer, which reads them instead of searching (block 13, 1c).
        else:
            self.last_error = f"currency routes: {said.get('error') or 'not worked out'}"
            self.log.warning("currency routes not worked out %s", fields(error=said.get("error"), why=why))
        self.write_health()
        return said

    def note_store_changes(self) -> list[Any]:
        """Compare every gem store thing's state with the last pass's and write down
        what moved - arrived, back, cheaper, on sale, gone - by the thing's own key,
        so a rename on the wiki or a move between its sections is no change at all.
        On the recording PC only: a viewer reads the copy this job publishes."""
        from .gemstore import note_what_changed
        from .viewer import is_viewer

        try:
            changes = note_what_changed(self.settings.storage.state_directory, self.settings.reference.directory,
                                        self.clock.now(), viewer=is_viewer(self.settings))
        except Exception as exc:  # noqa: BLE001 - one unreadable source is said, never fatal
            self.log.warning("gem store changes not worked out %s", fields(error=f"{exc.__class__.__name__}: {exc}"))
            return []
        if changes:
            self.log.info("gem store changes %s", fields(count=len(changes),
                                                        kinds=",".join(sorted({c.kind for c in changes}))))
            self._publish("gemstore")
        return changes

    def _run_routes(self) -> dict[str, Any]:
        if self._routes_runner is not None:
            return self._routes_runner()
        return run_routes_process(self.settings, timeout=self.ROUTES_TIMEOUT_SECONDS)

    # ------------------------------------------------------------- backoff --

    def _in_backoff(self) -> bool:
        return self.clock.monotonic() < self.backoff_until

    def _stand_off(self, reason: str) -> None:
        """The API has asked for less.  Whatever is wrong, pressing on is not the fix."""
        self.backoff_until = self.clock.monotonic() + self._backoff_seconds
        self.last_error = reason
        self.log.warning("standing off %s", fields(seconds=self._backoff_seconds, reason=reason))
        self._backoff_seconds = min(self._backoff_seconds * 2, MAX_BACKOFF_SECONDS)

    # ---------------------------------------------------------------- loop --

    @contextmanager
    def _beating(self, name: str) -> Any:
        """A heartbeat while one source is pulled, so a long pull is not silence.

        The heartbeat used to be written only between sources.  wiki-events took
        8 minutes 49 seconds to adopt on 14 September and wrote nothing at all in
        that time, so the health window - which calls three minutes of quiet a
        frozen program - called a working one frozen.  The file moves every
        minute now, and says which source and which step it is on.

        On the wall clock rather than the job's, because the point of it is to
        be seen from outside while the thread doing the work is busy.
        """
        stop = threading.Event()

        def beat() -> None:
            while not stop.wait(self.HEARTBEAT_SECONDS):
                try:
                    self.write_health()
                except Exception as exc:  # noqa: BLE001 - health is never what fails the work: said, and the
                    # next beat a minute later tries again (block 61, section 3; his 444) - never a silent pass.
                    self.log.warning("the heartbeat could not write the health file %s",
                                     fields(error=f"{exc.__class__.__name__}: {exc}"))

        thread = threading.Thread(target=beat, name=f"refresh-heartbeat-{name}", daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=5.0)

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

    def run(self, stop: threading.Event | None = None, *, max_passes: int | None = None) -> int:
        stop = stop or threading.Event()
        self.started_at = self.clock.now().isoformat()
        self.log.info("refresh job starting %s",
                      fields(every=f"{self.settings.reference.refresh_interval_minutes:g} min",
                             rate=self.settings.reference.refresh_requests_per_second))
        self.remove_leftovers()
        self._start_publishing()
        # At start, when the saved routes do not match the reference: nobody has
        # opened a window on his real store since 15 September, and every
        # window, check and commit paid the search again (block 13, 1c).
        self.work_out_routes("at start")
        done = 0
        while not stop.is_set():
            try:
                self.check()
            except Exception as exc:  # noqa: BLE001 - the loop outlives one bad pass
                self.last_error = str(exc)
                self.log.warning("refresh pass failed: %s", exc, exc_info=True)
            done += 1
            if max_passes is not None and done >= max_passes:
                break
            if self._heartbeat_wait(self.interval_seconds, stop):
                break
        self.doing = "stopped"
        if self.publishing is not None:
            self.publishing.stop()
        self.write_health()
        self.remove_marker()
        self.log.info("refresh job stopped %s", fields(passes=self.passes, adoptions=self.adoptions))
        return done

    def remove_leftovers(self) -> list[str]:
        """Its own leftovers, taken away at start: temporary files from a save that
        never finished, and a mark in the reference folder that nobody has touched
        for five minutes."""
        from .leftovers import remove_leftovers, stale_marker

        self.restore_previous_copies()
        try:
            removed = remove_leftovers([self.state_dir, Path(self.settings.reference.directory)],
                                       log=self.log, now=self.clock.now())
            if stale_marker(self.marker_path, log=self.log, now=self.clock.now()):
                removed.append(self.marker_path.name)
            return removed
        except Exception as exc:  # noqa: BLE001 - tidying up is never why the job does not start
            self.log.warning("could not look for leftovers: %s", exc)
            return []

    def restore_previous_copies(self) -> list[str]:
        """Put back a dataset whose file is gone and whose previous copy is there.

        Adopting moves the copy in use aside as ``.previous`` and then puts the new
        one in place.  A job killed between the two renames - the audit did it on
        16 September at 10:34:32 - left api-minis with no file at all, and the
        window loaded without it and said nothing.
        """
        root = Path(self.settings.reference.directory)
        said: list[str] = []
        try:
            folders = [p for p in root.iterdir() if p.is_dir()]
        except OSError:
            return said
        for folder in folders:
            try:
                previous = [p for p in folder.glob("*.previous") if p.is_file()]
            except OSError:
                continue
            for copy in previous:
                live = copy.with_name(copy.name[: -len(".previous")])
                if live.exists():
                    continue
                at = _dt.datetime.fromtimestamp(copy.stat().st_mtime, tz=_dt.timezone.utc)
                try:
                    os.replace(copy, live)
                except OSError as exc:
                    self.log.warning("could not restore %s from its previous copy: %s", folder.name, exc)
                    continue
                sentence = f"{folder.name} restored from its previous copy at {at.astimezone():%H:%M}"
                self.log.warning("%s", sentence)
                said.append(sentence)
        self.restored = said
        return said

    # -------------------------------------------------------------- health --

    def _progress_of(self, name: str) -> str | None:
        """How far through the source being fetched right now, in words.

        The chunked ArenaNet loads and the wiki pulls both save progress into
        their staging folder after every step, which is what makes them
        resumable; it is also the only honest answer to "what is it doing".
        """
        staging = Path(self.settings.reference.directory) / name / "staging"
        for filename in ("progress.json", WIKI_PROGRESS_FILENAME):
            path = staging / filename
            if not path.is_file():
                continue
            try:
                raw = json.loads(shared.read_text(path))
            except (OSError, ValueError):
                continue
            done = raw.get("completed")
            chunks = raw.get("chunks")
            if isinstance(done, list) and chunks:
                return f"{len(done)} of {chunks} chunks"
            queries = raw.get("queries")
            if isinstance(queries, dict) and queries:
                walked = sum(1 for q in queries.values() if q.get("prefixes"))
                return f"{walked} of {len(queries)} queries"
            pages = raw.get("done")
            if isinstance(pages, dict):
                return f"{len(pages):,} pages read"
        return None

    def _doing_now(self) -> str:
        """"refreshing wiki-events: verifying, 3 min", while it is happening."""
        if not self.working_on:
            return self.doing
        said = f"refreshing {self.working_on}"
        if self.step:
            said += f": {self.step}"
        minutes = int(minutes_since(self.working_since, self.clock.now()) or 0)
        return said + (f", {minutes} min" if minutes else "")

    def health_payload(self) -> dict[str, Any]:
        """Everything the status screen and the health window need, in one file."""
        store_rows: dict[str, Any] = {}
        manifest_build: int | None = None
        game_update: dict[str, Any] | None = None
        behind: list[str] = []
        manifest_problem = ""
        try:
            from .manifest import MANIFEST_FILENAME, Manifest, ManifestError

            try:
                manifest = Manifest.load(Path(self.settings.reference.directory) / MANIFEST_FILENAME)
            except ManifestError as exc:
                manifest_problem = exc.problem
                raise
            manifest_problem = manifest.problem
            manifest_build = manifest.game_build
            game_update = manifest.game_update
            for name, entry in manifest.sources.items():
                if name in RETIRED:
                    continue
                store_rows[name] = {
                    "status": entry.status,
                    "fetched_at": entry.fetched_at,
                    "last_verified": entry.last_verified,
                    "game_build": entry.game_build,
                    "failure_reason": entry.failure_reason,
                }
            if manifest_build is not None and self.follows_the_build is not None:
                # "Behind the update" is not "older than the current build".
                # The gem store rotates on a daily clock and the wardrobe is a
                # file on the NAS read every thirty days; neither has ever
                # cared what ArenaNet shipped, and both sat in this list under
                # the words "still from before the update" where they would
                # have stayed for ever.  A source is behind only if a game
                # update is a reason to refresh it and its own recorded build
                # is older than the current one.
                behind = sorted(n for n, e in manifest.sources.items()
                                if n in self.follows_the_build and e.game_build
                                and int(e.game_build) != int(manifest_build))
        except Exception:  # noqa: BLE001 - health must never be the thing that fails
            pass
        return {
            "written_at": self.clock.now().isoformat(),
            "machine": machine_name(),
            "started_at": self.started_at,
            # The commit it runs, read once at its start (block 51, section 3).
            "commit": running_commit(),
            "alive": self.doing != "stopped",
            "doing": self._doing_now(),
            "source": self.working_on,
            "step": self.step or None,
            "source_since": self.working_since,
            "progress": self._progress_of(self.working_on) if self.working_on else None,
            "passes": self.passes,
            "adoptions": self.adoptions,
            "last_error": self.last_error,
            "last_adoption": self.last_adoption,
            "currency_routes": self.currency_routes or None,
            "game_build": manifest_build,
            "game_update": game_update,
            "behind_the_update": behind,
            "next_due": self.next_check_at,
            "interval_minutes": float(self.settings.reference.refresh_interval_minutes),
            "requests_per_second": float(self.settings.reference.refresh_requests_per_second),
            "backoff_until": (self.backoff_until - self.clock.monotonic()) if self._in_backoff() else None,
            "memory_mb": round(working_set_mb() or 0.0, 1) or None,
            "last_pass": self.last_pass.to_dict() if self.last_pass else None,
            "sources": store_rows,
            "cannot_write": TROUBLES.to_health(),
            "log_lines_lost": lost_log_lines(),
            "publishing": self.publishing.publisher.to_health() if self.publishing is not None else None,
            # A manifest read from its last good copy, or not read at all, and the
            # datasets put back from their previous copy at start.
            "manifest_problem": manifest_problem,
            "unreadable": _unreadable_words(),
            "restored": list(self.restored),
        }

    @property
    def marker_path(self) -> Path:
        return Path(self.settings.reference.directory) / MARKER_FILENAME

    def write_marker(self) -> None:
        """Leave a mark in the reference folder saying who is working on it.

        The health file lives in the *state* directory, and the folder being
        written to is the *reference* directory.  A window pointed at a scratch
        state and at his real reference found no job in its own state, decided
        nobody was looking after the data, and caught up into his live reference
        while the real job was in the middle of the same work: on 15 September
        at 12:32:45 that happened for 34 datasets while pid 14704 was alive
        throughout.  The data came out right and the mechanism raced the job
        that owns the folder.

        Never the thing that ends a pass: a folder that cannot be written is a
        debug line and nothing more.
        """
        try:
            path = self.marker_path
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomically(path, {
                "what": "The refresh job working on this folder. Written every minute while it "
                        "runs, and removed when it stops. Anything else that might refresh this "
                        "data reads this first and leaves it alone.",
                "machine": machine_name(),
                "pid": os.getpid(),
                "written_at": self.clock.now().isoformat(),
                "doing": self._doing_now(),
            })
        except OSError as exc:
            self.log.debug("could not write the refresh marker: %s", exc)

    def remove_marker(self) -> None:
        """Take the mark away when the job stops cleanly.

        A job that is killed leaves it behind; that is what the five minutes
        are for.
        """
        try:
            self.marker_path.unlink()
        except OSError:
            pass

    #: How long a health write that failed waits before its one more try (block 61, section 3).
    HEALTH_RETRY_SECONDS = 1.0

    def write_health(self) -> Path:
        """Say "still here", and never be the thing that ends a pass.

        Two writers now - the pass itself and the heartbeat behind a long pull -
        so they take a lock rather than racing each other's rename.  And on
        Windows a rename over a file somebody is reading fails outright, which
        the health window does every second: losing that race is worth another
        try, and then a warning, because the next beat is a minute away.

        Any failure - a refused rename, or anything the payload raised - is a
        warning in the log and one more try a second later (block 61, section 3;
        his 444): it was a debug line, below his log's level, and anything but
        an OSError went up into the pass or ended the heartbeat's wait.
        """
        path = self.state_dir / HEALTH_FILENAME
        with self._health_lock:
            for attempt in (1, 2):
                try:
                    self.state_dir.mkdir(parents=True, exist_ok=True)
                    self.write_marker()
                    # Tried again for five seconds when refused, like every save now.
                    return write_json_atomically(path, self.health_payload())
                except Exception as exc:  # noqa: BLE001 - health is never what fails the work
                    self.log.warning("could not write the health file %s",
                                     fields(error=f"{exc.__class__.__name__}: {exc}",
                                            note="tried again in a second" if attempt == 1 else "the next beat tries again"))
                    if attempt == 1:
                        time.sleep(self.HEALTH_RETRY_SECONDS)
            return path

    def write_ended(self, reason: str) -> None:
        """The last words in the health file: "ended: <reason>", and when."""
        try:
            payload = self.health_payload()
        except Exception:                        # noqa: BLE001 - the reason matters more than the rest
            payload = {"written_at": self.clock.now().isoformat(), "machine": machine_name()}
        payload.update(alive=False, ended=reason, ended_at=self.clock.now().isoformat())
        try:
            write_json_atomically(self.state_dir / HEALTH_FILENAME, payload)
        except OSError:
            pass


def _unreadable_words() -> list[str]:
    from .wholefile import UNREADABLE

    return UNREADABLE.words()


def run_routes_process(settings: Settings, *, timeout: float = 1800) -> dict[str, Any]:
    """``python -m compass currency-routes`` on these settings, as a process of its
    own that ends, and what it said (block 13, section 1c)."""
    import subprocess
    import sys

    command = [sys.executable, "-m", "compass"]
    if settings.config_path:
        command += ["--config", str(settings.config_path)]
    command.append("currency-routes")
    done = subprocess.run(command, cwd=str(Path(__file__).resolve().parent.parent), capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = [line for line in (done.stdout or "").splitlines() if line.strip().startswith("{")]
    if lines:
        return json.loads(lines[-1])
    return {"state": "failed",
            "error": ((done.stderr or done.stdout or "").strip().splitlines() or ["no answer"])[-1][:300]}


def routes_words(said: Any) -> str:
    """"currency routes worked out 06:12, 131 s", or why not - one sentence for the
    refresh job's log and the health window's refresh row (block 13, 1c)."""
    if not isinstance(said, dict) or not said:
        return ""
    state = str(said.get("state") or "")
    if state in ("worked out", "current"):
        at = parse_time(said.get("worked_out_at"))
        clock = at.astimezone().strftime("%H:%M") if at is not None else "?"
        day = "" if at is None or at.astimezone().date() == _dt.datetime.now().astimezone().date() \
            else f" on {at.astimezone():%d %b}".replace(" 0", " ")
        seconds = float(said.get("seconds") or 0.0)
        return f"currency routes worked out {clock}{day}, {seconds:,.0f} s" + ("" if state == "worked out"
                                                                                else " (still current)")
    if state == "working":
        return "currency routes behind the reference: being worked out now"
    return f"currency routes behind the reference: {said.get('error') or 'not worked out'}"


def read_health(settings: Settings) -> dict[str, Any] | None:
    """The refresh job's health file, or None if it has never run here (on a viewer:
    the one DEDICATED-PC published)."""
    from .viewer import state_for_reading

    path = state_for_reading(settings, STATE_DIRNAME, HEALTH_FILENAME)
    if not path.is_file():
        return None
    try:
        return json.loads(shared.read_text(path))
    except (OSError, ValueError):
        return None


def read_marker(settings: Settings) -> dict[str, Any] | None:
    """The mark left in the reference folder by whoever is refreshing it."""
    path = Path(settings.reference.directory) / MARKER_FILENAME
    if not path.is_file():
        return None
    try:
        return json.loads(shared.read_text(path))
    except (OSError, ValueError):
        return None


def minutes_since(stamp: Any, now: _dt.datetime) -> float | None:
    """How long since a moment, in minutes, or None if there is no moment."""
    written = parse_time(str(stamp)) if stamp else None
    if written is None:
        return None
    return max(0.0, (now - written).total_seconds() / 60.0)


def health_age_minutes(health: dict[str, Any] | None, now: _dt.datetime) -> float | None:
    """How long since the job last said anything.  A heartbeat is every minute."""
    written = parse_time((health or {}).get("written_at"))
    return None if written is None else max(0.0, (now - written).total_seconds() / 60.0)


#: Silence longer than this means the job is gone, not quiet: it writes a
#: heartbeat every minute whether or not anything is happening.
DEAD_AFTER_MINUTES = 5.0


def looks_alive(settings: Settings, now: _dt.datetime | None = None) -> bool:
    """Whether the job has said anything lately, for a screen to read.

    The heartbeat, not the lock: reading is all a screen may do, and "running,
    last said something just now" is what a person wants to see.  It lags - a
    job that died a minute ago still reads as alive - which is right for a
    sentence on a screen and wrong for deciding whether to start one.  That is
    what ``is_running`` is for.
    """
    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    # The folder first.  The question being asked is "is somebody already
    # refreshing this reference data", and the only honest place to ask it is
    # beside the data: a state directory is the asker's, and a scratch one knows
    # nothing about the job that owns his reference folder.
    marker = read_marker(settings)
    if marker is not None:
        age = minutes_since(marker.get("written_at"), now)
        if age is not None and age < DEAD_AFTER_MINUTES:
            return True
    health = read_health(settings)
    if not health or not health.get("alive"):
        return False
    # And the health file only speaks for the computer that wrote it.  An older
    # job wrote no name; then this is the only answer there is, and the rule is
    # the one it has always been.
    said = str(health.get("machine") or "")
    # Case folded: a file an older job wrote says the name as Windows spells it,
    # and machine_name() now says it in UPPER (block 17, section 3b).
    if said and said.upper() != machine_name().upper():
        return False
    age = health_age_minutes(health, now)
    return age is not None and age < DEAD_AFTER_MINUTES


def is_running(settings: Settings) -> bool:
    """Whether a refresh job holds the lock on this computer, right now.

    The exact question, asked of the operating system: the job holds an
    exclusive lock that is released the instant its process ends, however it
    ends.  Nothing here waits for silence, so a job part-way through a long
    fetch - which writes no heartbeat for minutes - is never mistaken for a
    dead one, and a job that was killed a second ago is never mistaken for a
    live one.

    Taking the lock to find out means holding it for the instant of the test.
    A job starting in exactly that instant would see it held and exit; the next
    check starts one a minute later, so the cost of losing that race is a
    minute, and the cost of not asking this way was seven.
    """
    from .market import InstanceLock, RecorderAlreadyRunning

    path = Path(settings.storage.state_directory) / STATE_DIRNAME / LOCK_FILENAME
    try:
        lock = InstanceLock(path).acquire(note="checking")
    except RecorderAlreadyRunning:
        return True
    except OSError:
        # The folder is unreachable or the file cannot be opened.  Say nothing
        # is running rather than nothing at all: a refused start is one line in
        # a log, and a job that never starts is silence.
        return False
    lock.release()
    return False


def _plainly(name: str) -> str:
    """A dataset's name as a person says it: api-items -> items."""
    return name.replace("api-", "").replace("-", " ")


def daily_words(settings: Settings, *, now: _dt.datetime | None = None) -> str:
    """"daily until 22 September, after the update of the 15th", while it lasts.

    The game is patched and then filled in over the days that follow - the
    wiki's pages by people, ArenaNet's own lists by ArenaNet - so for a week
    after a build change everything a game update touches is refreshed daily as
    well as on its own clock.  A screen that does not say so leaves him
    wondering why a source he saw yesterday was read again today.
    """
    from .manifest import MANIFEST_FILENAME, Manifest

    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    try:
        manifest = Manifest.load(Path(settings.reference.directory) / MANIFEST_FILENAME)
    except Exception:  # noqa: BLE001 - a line on a screen is not worth a crash
        return ""
    # From the update he saw first, while its catch-up is still under way: two
    # builds in an hour are one week of daily refreshes, not two.
    first = manifest.first_change_seen_at
    seen = parse_time(first) if first else None
    if seen is None:
        return ""
    until = seen + _dt.timedelta(days=DAILY_AFTER_A_BUILD_CHANGE_DAYS)
    if now >= until:
        return ""
    return (f"daily until {_day_and_month(until)}, after the update of "
            f"{_the_nth(seen)}")


def _day_and_month(at: _dt.datetime) -> str:
    local = at.astimezone()
    return f"{local.day} {local:%B}"


def _the_nth(at: _dt.datetime) -> str:
    """"the 15th", the way a person says a day of this month."""
    day = at.astimezone().day
    suffix = "th" if 11 <= day % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return f"the {day}{suffix}"


def failure_words(reason: str | None) -> str:
    """What went wrong with a dataset, in a few words a person reads.

    "the API answered 500", "the wiki answered 500", "refused: only 99 records
    came back", "the folder for hand-loaded files was not reachable".  The whole
    reason stays in the manifest and the log; the screen gets the part that says
    what to expect.
    """
    import re

    text = str(reason or "").strip()
    if not text:
        return "not refreshed yet"
    who = "the API" if "/v2/" in text else "the wiki" if "wiki" in text.lower() else "the source"
    code = re.search(r"server error (\d{3})", text) or re.search(r"\bHTTP (\d{3})", text)
    if code:
        return f"{who} answered {code.group(1)}"
    if "rate limited" in text or " 429" in text:
        return f"{who} asked for less (429)"
    count = re.search(r"only (\d[\d,]*) records?", text)
    if count:
        return f"refused: only {count.group(1)} records came back"
    if "not reachable" in text:
        return "the folder for hand-loaded files was not reachable"
    if "golden questions" in text:
        return "refused by the golden questions"
    head = text.split(";")[0].replace("could not fetch: ", "").replace("rejected as invalid: ", "refused: ")
    return head if len(head) <= 80 else head[:77].rstrip() + "..."


def behind_sentences(settings: Settings, names: Sequence[str], *,
                     manifest: Any = None) -> list[str]:
    """One sentence per dataset still from before the update, with what failed and when.

    "wizardsvault: the API answered 500 at 12:53; still from before the update".
    The band on every screen and the refresh job's row on the health window both
    say it, and both call this, so they cannot say it two ways.
    """
    from .manifest import MANIFEST_FILENAME, Manifest

    if manifest is None:
        try:
            manifest = Manifest.load(Path(settings.reference.directory) / MANIFEST_FILENAME)
        except Exception:  # noqa: BLE001 - a line on a screen is not worth a crash
            return []
    said: list[str] = []
    waiting: list[str] = []
    for name in names:
        entry = manifest.sources.get(name)
        if entry is None:
            continue
        if not entry.failure_reason:
            # Not tried yet under this build.  Named, all in one clause: right
            # after an update that is thirty datasets, and thirty sentences
            # saying "not refreshed yet" would bury the one that failed.
            waiting.append(_plainly(name))
            continue
        what = failure_words(entry.failure_reason)
        at = parse_time(entry.failed_at) if entry.failed_at else None
        when = f" at {at.astimezone():%H:%M}" if at is not None else ""
        said.append(f"{_plainly(name)}: {what}{when}; still from before the update")
    if waiting:
        said.append("still to load: " + ", ".join(waiting))
    return said


def update_words(settings: Settings, *, now: _dt.datetime | None = None) -> str | None:
    """"The game updated on Tuesday. Loading what's new: items done, maps done,
    achievements 3 of 5" - or None when there is nothing to say.

    The owner's words, decided 2026-09-12.  It says what is loading rather than
    that something is loading, because "please wait" is not information, and it
    goes on the page: a pop-up would have to be dismissed before he could read
    the screen it is covering.
    """
    from .manifest import MANIFEST_FILENAME, Manifest

    try:
        manifest = Manifest.load(Path(settings.reference.directory) / MANIFEST_FILENAME)
    except Exception:  # noqa: BLE001 - a line on a screen is not worth a crash
        return None
    update = manifest.game_update or {}
    if not update.get("seen_at") or manifest.game_build is None:
        return None
    seen = parse_time(update["seen_at"])
    if seen is None:
        return None
    touched = sorted(name for name, entry in manifest.sources.items()
                     if entry.game_build and name.startswith("api-"))
    behind = [n for n in touched if int(manifest.sources[n].game_build) != int(manifest.game_build)]
    health = read_health(settings) or {}
    # The refresh job knows every dataset an update touches, the wiki's included;
    # without its file this is the ArenaNet datasets, which is all the manifest
    # alone can say.
    if isinstance(health.get("behind_the_update"), list) and health.get("game_build") == manifest.game_build:
        behind = sorted(set(behind) | {str(n) for n in health["behind_the_update"]})
    if not behind:
        return None                       # everything has caught up; nothing to say

    doing, progress = health.get("source"), health.get("progress")
    # What is finished first, then the one being loaded: "items done, maps done,
    # achievements 3 of 5" reads as progress; the other order reads as a list.
    # Then every one still behind that is not being loaded, with what failed and
    # when: a band that listed only what was done left the Vault's 500 off every
    # screen for as long as it lasted.
    parts = [f"{_plainly(n)} done" for n in touched if n not in behind]
    parts += [f"{_plainly(n)} {progress or 'loading'}" for n in behind if n == doing]
    if not parts:
        parts.append("nothing loaded yet")
    when = seen.astimezone().strftime("%A")
    from .viewer import is_viewer, source_machine

    # On a viewer the catch-up is DEDICATED-PC's, and the band says whose.
    on = f" on {source_machine(settings)}" if is_viewer(settings) else ""
    said = f"The game updated on {when}. Loading what's new{on}: " + ", ".join(parts)
    for sentence in behind_sentences(settings, [n for n in behind if n != doing], manifest=manifest):
        if sentence.startswith("still to load"):
            sentence = "S" + sentence[1:]
        said += ". " + sentence
    return said


__all__ = ["RefreshJob", "Pass", "SourceRun", "read_health", "health_age_minutes", "looks_alive",
           "is_running", "update_words", "daily_words", "failure_words", "behind_sentences",
           "HEALTH_FILENAME", "LOCK_FILENAME", "STATE_DIRNAME",
           "MARKER_FILENAME", "read_marker",
           "DEAD_AFTER_MINUTES"]
