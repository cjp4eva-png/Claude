"""What a Compass window on another PC needs, kept on the NAS.

Step 6: the owner plays on CHINO-DESKTOP and Compass lives on DEDICATED-PC.  Audit
B's two-PC test showed a second window writing into the first PC's reference
folder, catching up on its own, and showing neither price history nor a position.
So the programs that produce data keep a mirror of it on the NAS, one way, and a
window on another PC reads it there (see ``compass.viewer``).

The mirror, under ``storage.published_directory``, has the same layout as the
store it comes from:

* ``reference/`` - every dataset and the manifest (the refresh job), and the
  gw2.app pages (the puller);
* ``archive/market/<kind>/<day>/`` - the newest snapshots: prices, listings,
  listings-watch and the account streams for the last two days, and every
  transactions snapshot, because the trade history is folded from all of them;
* ``state/market/series/``, ``state/market/index/``, ``state/positions/latest.json``
  and the three programs' health files with ``state/refresh/last-build.json``;
* ``state/market/history/daily/`` and ``items.json`` - the price history store's
  daily part (block 41, section 5), which a viewer's Item chart reads one item's
  file of when asked; the store's hourly, minute and raw kinds stay on DEDICATED-PC;
* ``owner/`` - the owner's own files a new PC starts from;
* ``published.json`` - what was published when, per part, and which machine;
  ``parts/`` - one file per part, which published.json is made from;
* ``peers/<machine>/health.json`` - written by the viewers, never by this.

Never published: locks, pids, window placement, engine profiles, logs, the refresh
marker, the gap database, the door, anything under config.

Every file lands whole (copied beside, then renamed).  Only changed files are
copied: each program keeps, in its own state folder, the size and modified time
of every file it published, so the mirror is never listed over the network.  A
NAS that does not answer is waited for and said: "publishing: waiting for the NAS
since 10:12; last published 10:02".
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from gw2api.observability import fields
from gw2api.settings import PATHS_ONLY_UNDER_ENV
from gw2api.storage import replace_patiently, write_json_atomically

from . import nas, shared

PUBLISHED_FILENAME = "published.json"
PARTS_DIRNAME = "parts"
PEERS_DIRNAME = "peers"
#: How many days of snapshots the mirror keeps, today included.
SNAPSHOT_DAYS = 2
#: How long one file's copy may take before the NAS counts as not answering.
FILE_SECONDS = 180.0
#: How long a publisher waits for a NAS that did not answer before it tries again.
WAIT_SECONDS = 60.0
#: How often small parts (health, position) write their line in published.json.
INDEX_SECONDS = 60.0
#: What a copy is called until it has landed.
LANDING = ".publishing"
#: Files that are never published, whoever asks: a lock, a pid, a save part-way.
NEVER_SUFFIXES = (".lock", ".pid", ".tmp", ".part", ".moving", LANDING)
#: While this names a folder, a mirror outside it is refused: set by the test suite
#: so that no test can ever publish onto the real NAS.  It is the same guard the
#: settings themselves carry, under the same name: one folder, named once.
ONLY_UNDER_ENV = PATHS_ONLY_UNDER_ENV


class PublishRefused(RuntimeError):
    """A mirror this process may not write to."""


def published_root(settings: Any) -> Path | None:
    """The mirror, or None when publishing is off."""
    said = str(getattr(settings.storage, "published_directory", "") or "").strip()
    return Path(said) if said else None


def _utc_now() -> _dt.datetime:
    from gw2api.clock import utc_now

    return utc_now()


def _clock(stamp: str | None) -> str:
    if not stamp:
        return ""
    try:
        return _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone().strftime("%H:%M")
    except ValueError:
        return ""


def publishable(path: Path) -> bool:
    name = path.name
    return not name.endswith(NEVER_SUFFIXES) and ".broken-" not in name and not name.startswith(".write-probe")


# --------------------------------------------------------------- the record --

class PublishRecord:
    """What this program has published: for each path in the mirror, the size and
    modified time the local file had when it was copied.

    An append-only file of JSON lines in the program's own state folder, folded
    into a dict when read; rewritten whole when it has grown to twice what it holds.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.entries: dict[str, tuple[int, int]] = {}
        self._lines = 0
        self._lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        try:
            with self.path.open(encoding="utf-8") as handle:
                for line in handle:
                    self._lines += 1
                    try:
                        said = json.loads(line)
                    except ValueError:
                        continue                   # a line cut by a kill: that file is copied again
                    rel = str(said.get("p") or "")
                    if not rel:
                        continue
                    if said.get("gone"):
                        self.entries.pop(rel, None)
                    else:
                        self.entries[rel] = (int(said.get("s") or 0), int(said.get("m") or 0))
        except OSError:
            pass

    def same(self, rel: str, size: int, mtime_ns: int) -> bool:
        return self.entries.get(rel) == (size, mtime_ns)

    def mark(self, done: Iterable[tuple[str, int, int]]) -> None:
        lines = [json.dumps({"p": rel, "s": size, "m": mtime}, separators=(",", ":")) for rel, size, mtime in done]
        with self._lock:
            for rel, size, mtime in done:
                self.entries[rel] = (size, mtime)
            self._append(lines)

    def forget(self, rels: Iterable[str]) -> None:
        rels = list(rels)
        with self._lock:
            for rel in rels:
                self.entries.pop(rel, None)
            self._append([json.dumps({"p": rel, "gone": True}, separators=(",", ":")) for rel in rels])

    def _append(self, lines: list[str]) -> None:
        if not lines:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        self._lines += len(lines)
        if self._lines > 2 * len(self.entries) + 1000:
            self._compact()

    def _compact(self) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        with tmp.open("w", encoding="utf-8") as handle:
            for rel, (size, mtime) in self.entries.items():
                handle.write(json.dumps({"p": rel, "s": size, "m": mtime}, separators=(",", ":")) + "\n")
        replace_patiently(tmp, self.path)
        self._lines = len(self.entries)


# ---------------------------------------------------------------- the parts --

@dataclass
class Part:
    """One thing a program publishes: which local files, under which names."""

    name: str
    #: (local file, path in the mirror) for everything this part holds right now.
    files: Callable[[], list[tuple[Path, str]]]
    #: Mirror paths under these prefixes that this program published and that are no
    #: longer in the listing are removed from the mirror (a day older than two).
    prune: tuple[str, ...] = ()
    #: Paths copied after everything else: the manifest, so a reader never sees a
    #: manifest that names a dataset before the dataset.
    last: tuple[str, ...] = ()
    #: Whether it waits while a sweep runs.  Health and the position never do.
    yields: bool = True
    #: How often it is looked at without being asked; None: only when asked.
    every: float | None = None
    #: Pages written since the last publish.  A part with a full listing leaves it None.
    since: Callable[[], list[tuple[Path, str]]] | None = None
    #: Which worker thread publishes it: "big" and "small" by ``yields``, or a lane of
    #: its own, so it never waits behind another part's long first copy.
    lane: str = ""
    #: Who keeps it, when not the mirror's publisher: the NAS archive's keeper (block 34,
    #: section 12; ``compass.keeper``), with the publisher's own ``publish`` and ``waiting``.
    keeper: Any = None

    @property
    def lane_name(self) -> str:
        return self.lane or ("big" if self.yields else "small")


@dataclass
class PartState:
    state: str = "not published yet"
    published_at: str | None = None
    files: int = 0
    bytes: int = 0
    copied: int = 0
    removed: int = 0
    done: int = 0
    total: int = 0
    seconds: float = 0.0
    first_pass_seconds: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


class Publisher:
    """Copies changed files into the mirror, whole, and says what it did."""

    def __init__(self, root: str | Path, state_dir: str | Path, *, program: str, log: Any,
                 machine: str | None = None, now: Callable[[], _dt.datetime] = _utc_now,
                 may_go_on: Callable[[], bool] = lambda: True, stop: threading.Event | None = None) -> None:
        self.root = Path(root)
        guard = os.environ.get(ONLY_UNDER_ENV)
        if guard and not _inside(self.root, Path(guard)):
            raise PublishRefused(f"a mirror outside {guard} is refused here: {self.root}")
        self.state_dir = Path(state_dir)
        self.program = program
        self.log = log
        if machine is None:
            from .processes import machine_name

            machine = machine_name()
        self.machine = machine
        self.now = now
        self.may_go_on = may_go_on
        self.stop = stop or threading.Event()
        self.records: dict[str, PublishRecord] = {}
        self.parts: dict[str, PartState] = {}
        self.waiting_since: str | None = None
        self.waiting_reason: str = ""
        self.last_published: str | None = None
        self._index_written: dict[str, float] = {}
        self._lock = threading.Lock()

    # -- the record ------------------------------------------------------------

    def record(self, part: str) -> PublishRecord:
        if part not in self.records:
            self.records[part] = PublishRecord(self.state_dir / f"published-{part}.jsonl")
        return self.records[part]

    # -- one part ----------------------------------------------------------------

    def publish(self, part: Part, *, listing: list[tuple[Path, str]] | None = None) -> PartState:
        """Copy what changed, remove what fell out; raises OSError when the NAS does not answer."""
        started = time.monotonic()
        record = self.record(part.name)
        state = self.parts.setdefault(part.name, PartState())
        listing = part.files() if listing is None else listing
        pending: list[tuple[Path, str, int, int]] = []
        listed: set[str] = set()
        total_bytes = 0
        for source, rel in listing:
            if not publishable(source):
                continue
            try:
                stat = source.stat()
            except OSError:
                continue                           # gone between the listing and now
            listed.add(rel)
            total_bytes += stat.st_size
            if not record.same(rel, stat.st_size, stat.st_mtime_ns):
                pending.append((source, rel, stat.st_size, stat.st_mtime_ns))
        last = set(part.last)
        pending.sort(key=lambda item: item[1] in last)
        removed = sorted(rel for rel in record.entries
                         if part.prune and rel.startswith(part.prune) and rel not in listed)
        if not pending and not removed:
            if state.published_at is None and listed:
                state.state, state.published_at = "done", self.now().isoformat()
                state.files, state.bytes = len(listed), total_bytes
                self._write_part(part.name, force=True)
            return state
        first = state.published_at is None and len(pending) >= 1000
        state.state, state.done, state.total = "publishing", 0, len(pending)
        if first:
            self.log.info("publishing %s", fields(part=part.name, files=len(pending), to=str(self.root),
                                                  note="the first copy of this part; only changes after it"))
            self._write_part(part.name, force=True)
        batch: list[tuple[str, int, int]] = []
        said_at = time.monotonic()
        for index, (source, rel, size, mtime) in enumerate(pending):
            if part.yields:
                while not self.may_go_on() and not self.stop.is_set():
                    time.sleep(1.0)
            if self.stop.is_set():
                break
            self._copy(source, rel)
            batch.append((rel, size, mtime))
            state.done = index + 1
            if len(batch) >= 200:
                record.mark(batch)
                batch = []
            if time.monotonic() - said_at >= 30.0:
                self._write_part(part.name, force=True)
                said_at = time.monotonic()
        record.mark(batch)
        if self.stop.is_set() and state.done < state.total:
            self._write_part(part.name, force=True)
            return state
        for rel in removed:
            target = self.root / rel
            nas.look(target, lambda p: Path(p).unlink(missing_ok=True), seconds=FILE_SECONDS)
        record.forget(removed)
        seconds = time.monotonic() - started
        state.state = "done"
        state.published_at = self.now().isoformat()
        state.files, state.bytes = len(listed), total_bytes
        state.copied, state.removed, state.seconds = len(pending), len(removed), round(seconds, 1)
        if first:
            state.first_pass_seconds = round(seconds, 1)
            self.log.info("published %s", fields(part=part.name, files=len(pending), seconds=round(seconds),
                                                 note="the first copy of this part is complete"))
        with self._lock:
            self.waiting_since, self.waiting_reason = None, ""
            self.last_published = state.published_at
        self._write_part(part.name, force=first or len(pending) >= 20 or bool(removed) or part.yields)
        return state

    def _copy(self, source: Path, rel: str) -> None:
        target = self.root / rel
        landing = target.with_name(target.name + LANDING)

        def put(_: str) -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            # Opened so that whoever writes this file can still rename their new one
            # over it while this reads (7.3, and block 6 section 3.1): the recorder
            # writes state/positions/latest.json about once a second and this part is
            # looked at every five, and a plain copy made 25 of its saves retry
            # between midnight and 03:10 on 18 September.
            shared.copy_from(source, landing)
            replace_patiently(landing, target, tries=4, seconds=2.0)

        nas.look(target, put, seconds=FILE_SECONDS)

    # -- what was published, on the NAS ------------------------------------------

    def _write_part(self, name: str, *, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._index_written.get(name, 0.0) < INDEX_SECONDS:
            return
        self._index_written[name] = now
        state = self.parts.get(name) or PartState()
        said = {"part": name, "program": self.program, "machine": self.machine,
                "written_at": self.now().isoformat(), **state.to_dict()}
        parts = self.root / PARTS_DIRNAME

        def write(_: str) -> None:
            parts.mkdir(parents=True, exist_ok=True)
            write_json_atomically(parts / f"{name}.json", said)
            found = {}
            for path in sorted(parts.glob("*.json")):
                try:
                    # Every program on this PC publishes its own parts here and reads
                    # all of them to write published.json, so each of these is a file
                    # another program replaces: "save retried file=position.json" at
                    # 02:44:02 on 18 September was this read holding it (3.1).
                    found[path.stem] = json.loads(shared.read_text(path))
                except (OSError, ValueError):
                    continue
            write_json_atomically(self.root / PUBLISHED_FILENAME, {
                "what": "What DEDICATED-PC's programs published here, when, per part, and which machine wrote each.",
                "written_at": self.now().isoformat(), "written_by": f"{self.machine} {self.program}",
                "parts": found})

        nas.look(self.root, write, seconds=FILE_SECONDS)

    # -- waiting, and the words ------------------------------------------------------

    def waiting(self, exc: BaseException) -> None:
        with self._lock:
            first = self.waiting_since is None
            if first:
                self.waiting_since = self.now().isoformat()
            self.waiting_reason = str(exc) or exc.__class__.__name__
        for state in self.parts.values():
            if state.state == "publishing":
                state.state = "waiting"
        if first:
            self.log.warning("publishing waiting %s", fields(to=str(self.root), reason=self.waiting_reason,
                                                             note="nothing is lost; it carries on when the NAS answers"))

    def words(self) -> str:
        """"published 10:02", "publishing: 12,304 of 103,000 files", or the wait."""
        if self.waiting_since:
            last = _clock(self.last_published)
            return (f"publishing: waiting for the NAS since {_clock(self.waiting_since)}; "
                    + (f"last published {last}" if last else "nothing published yet"))
        busy = [s for s in self.parts.values() if s.state in ("publishing", "waiting") and s.total >= 1000]
        if busy:
            done = sum(s.done for s in busy)
            total = sum(s.total for s in busy)
            return f"publishing: {done:,} of {total:,} files"
        if self.last_published:
            return f"published {_clock(self.last_published)}"
        return "not published yet"

    def to_health(self) -> dict[str, Any]:
        return {"words": self.words(), "to": str(self.root), "waiting_since": self.waiting_since,
                "waiting_reason": self.waiting_reason or None, "last_published": self.last_published,
                "parts": {name: state.to_dict() for name, state in self.parts.items()}}


def _inside(path: Path, folder: Path) -> bool:
    """By the paths as written: never a look at the disk, which on a NAS that does
    not answer could wait for as long as Windows likes."""
    inner = os.path.normcase(os.path.abspath(str(path))).rstrip("\\/")
    outer = os.path.normcase(os.path.abspath(str(folder))).rstrip("\\/")
    return inner == outer or inner.startswith(outer + os.sep)


# ----------------------------------------------------------- the worker thread --

class PublishWorker:
    """Publishes a program's parts beside its work: when asked, and on their own clock.

    Two lanes, each its own thread: the big parts that wait while a sweep runs, and
    the small ones that never do - health and the position.  On 16 September the
    puller's first copy of its pages took the better part of an hour on one lane,
    and its health file, due every minute, was not published once in that time.
    """

    def __init__(self, publisher: Publisher, parts: Iterable[Part], *, log: Any) -> None:
        self.publisher = publisher
        self.parts = {part.name: part for part in parts}
        self.log = log
        self._dirty: set[str] = set(self.parts)          # everything once, at start
        self._looked: dict[str, float] = {}
        self._wake = threading.Event()
        self._threads: list[threading.Thread] = []
        self._retry_at: dict[str | None, float] = {}
        self._lock = threading.Lock()

    def dirty(self, *names: str) -> None:
        with self._lock:
            for name in names:
                if name in self.parts:
                    self._dirty.add(name)
        self._wake.set()

    def start(self) -> None:
        if self._threads:
            return
        for lane in sorted({part.lane_name for part in self.parts.values()}):
            name = f"compass-publish-{self.publisher.program}-{lane}"
            thread = threading.Thread(target=self._run, args=(lane,), name=name, daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self, timeout: float = 5.0) -> None:
        self.publisher.stop.set()
        self._wake.set()
        for thread in self._threads:
            thread.join(timeout)

    def due(self, lane: str | None = None) -> list[str]:
        now = time.monotonic()
        found = []
        with self._lock:
            for name, part in self.parts.items():
                if lane is not None and part.lane_name != lane:
                    continue
                if name in self._dirty or (part.every is not None and now - self._looked.get(name, 0.0) >= part.every):
                    found.append(name)
        return found

    def run_once(self, lane: str | None = None) -> list[str]:
        """Publish every part that is due, on one lane or both; returns the names published.  Raises nothing."""
        if time.monotonic() < self._retry_at.get(lane, 0.0):
            return []
        done = []
        for name in self.due(lane):
            part = self.parts[name]
            with self._lock:
                self._dirty.discard(name)
                self._looked[name] = time.monotonic()
            hand = part.keeper or self.publisher
            try:
                listing = None
                if part.since is not None and hand.parts.get(name, PartState()).published_at:
                    listing = part.since()
                hand.publish(part, listing=listing)
                done.append(name)
            except OSError as exc:
                with self._lock:
                    self._dirty.add(name)
                hand.waiting(exc)
                self._retry_at[lane] = time.monotonic() + WAIT_SECONDS
                break
            except Exception as exc:  # noqa: BLE001 - publishing is never why a program stops
                self.log.warning("publishing failed %s", fields(part=name, error=f"{exc.__class__.__name__}: {exc}"),
                                 exc_info=True)
            if self.publisher.stop.is_set():
                break
        return done

    def _run(self, lane: str) -> None:
        while not self.publisher.stop.is_set():
            self.run_once(lane)
            self._wake.wait(1.0)
            self._wake.clear()


# ------------------------------------------------------------ listing helpers --

def tree(root: Path, rel_root: str, *, skip_dirs: Iterable[str] = (), skip_files: Iterable[str] = ()) -> list[tuple[Path, str]]:
    """Every publishable file under a local folder, with its path in the mirror."""
    skip_dirs, skip_files = set(skip_dirs), set(skip_files)
    found: list[tuple[Path, str]] = []
    if not root.is_dir():
        return found
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip_dirs)
        base = Path(folder)
        for name in sorted(files):
            if name in skip_files:
                continue
            path = base / name
            if not publishable(path):
                continue
            rel = path.relative_to(root).as_posix()
            found.append((path, f"{rel_root}/{rel}" if rel_root else rel))
    return found


def one(path: Path, rel: str) -> list[tuple[Path, str]]:
    return [(path, rel)] if path.is_file() else []


def recent_days(kind_dir: Path, today: _dt.date, days: int = SNAPSHOT_DAYS) -> list[Path]:
    """The day folders of the last ``days`` days, today included."""
    if not kind_dir.is_dir():
        return []
    keep = []
    for folder in sorted(kind_dir.iterdir()):
        try:
            day = _dt.date.fromisoformat(folder.name)
        except ValueError:
            continue
        if folder.is_dir() and (today - day).days < days:
            keep.append(folder)
    return keep


__all__ = ["Publisher", "PublishWorker", "Part", "PartState", "PublishRecord", "PublishRefused", "published_root",
           "tree", "one", "recent_days", "PUBLISHED_FILENAME", "PARTS_DIRNAME", "PEERS_DIRNAME", "SNAPSHOT_DAYS",
           "ONLY_UNDER_ENV", "publishable"]
