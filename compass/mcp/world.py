"""The world a question is answered from: loaded once, kept warm, never his to write.

The question server answers from the same resident data the Compass window
holds - the item data, the prices, the account, his projects and the plans
worked out from them - so a question costs a read of something already in
memory, not a rebuild of the world.

What it must never do is write to his store.  Building a plan re-stamps the
projects file and re-prices the currency rates; the Command Center writes when
he last looked; a map read remembers the map asked for.  Every one of those is
a write, and a question server that asked those things of his own store would
move his files under him the way a served test window once did.  So the window's
state here is pointed at a **copy** of his state, in a folder under the system's
temporary folder that this process makes at start and removes at exit.  The
copy is topped up from his store as it changes, file by file, so an answer is
never older than the last top-up; his files are only ever opened for reading.

The door's copy is not in the temporary folder (block 44, section 1(b); his 272;
the block-43 check's Finding 5): Windows' Storage Sense deletes week-old files
there, and the door - running for days - would not notice a copied file gone
until it restarted.  It lives in the door's own folder, ``state\\door\\copy``,
kept between its starts: each start looks at every file of the copy against his
(its size and time), copies again what is missing or changed - a file the door
wrote into is his again - and takes away what his state no longer has; a file
copied carries his file's own time, so the next start knows it as his.

The reference data, the archive the recorder writes, and Black Box's drop
archive are read where they are: nothing here writes to any of them.
"""

from __future__ import annotations

import datetime as _dt
import os
import shutil
import tempfile
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from gw2api.observability import get_logger
from gw2api.settings import Settings
from gw2api.storage import replace_patiently

#: What every scratch folder this server makes is called, so a folder left
#: behind by a server that was killed can be found and removed by the next one.
PREFIX = "compass-questions-"

#: The file in a scratch folder naming the process that owns it.
OWNER_FILE = "owner.pid"

#: His state folders that are never copied.  The window's browser profiles are
#: a web engine's own cache, and the listings index is rebuilt here from the
#: archive (it is a cache of it): copying 226 MB of it at every top-up would
#: cost more than building it once.  The price history store (market\history,
#: THE list item 185) holds 9 to 14 GB in about 87,500 files once his run has
#: filled it: copied, it would fill the temporary folder at every start, and
#: walked, it would take 8 to 10 s of every 30-second top-up (block 35).  No
#: question reads it from this copy; a reader of it reads it where it is.
#: The judged drop days (block 43, section 4; the facts' PART 5) are derived files, never data a question reads
#: from this copy: a window's own (drops\judged, beside its state) and the door's (door\judged, kept between the
#: door's starts and read where they are).  And the door's own copy of his state (door\copy, block 44, section
#: 1(b)): copied into itself it would grow at every top-up.
SKIPPED_FOLDERS = (("window", "engine-profile"), ("window", "profile"),
                   ("window", "browser-profile"), ("market", "index"), ("market", "history"),
                   ("drops", "judged"), ("door", "judged"), ("door", "copy"))

#: Files that belong to a running program, never to the data: its lock, its
#: pid, and a write in progress (``.tmp``; ``.writing``, the history store's and
#: the key rows' name for a file still being written).
SKIPPED_SUFFIXES = (".lock", ".pid", ".tmp", ".writing")

#: A file set aside as damaged, ``<name>.damaged-<UTC time>`` (the history
#: store's way), is kept for him to look at, never data a question reads.
SKIPPED_MARKS = (".damaged-",)

#: How often the copy is topped up and the resident data asked whether it is
#: out of date.  The recorder's fastest job is every five minutes; the position
#: file changes every second, and is read fresh for the question that needs it.
TOP_UP_SECONDS = 30.0

#: The files of his state that only ever grow - a line appended, none rewritten, by
#: their writers (block 43, section 1(k); the facts' PART 7: a top-up re-copied the
#: 20 MB drops record and the day's two 5 MB position files whole, up to every 30 s
#: while he plays): the drops record (records.KINDS "drops", appended by each PC's
#: listener), the position day files and the game sessions (compass/maps/position.py,
#: records "game-sessions"), the playing PC's own track (compass/maps/own.py), the
#: karma day files (records.DAY_KINDS), the raw DRF day files (compass/drf.py) and the
#: alerts' log (compass/alerts.py: "Append-only: what the alerts did is a record").
#: A top-up takes only their new tail - once the copy is seen to be the start of his
#: file (its first bytes and its last bytes still where they were); a file written
#: anew (the map fill of 27 September rewrote the drops record once) is copied whole,
#: as every other file is.  The publisher's ledgers (published-*.jsonl) are appended
#: but compacted now and then: copied whole.
APPEND_ONLY = (("drops", "drops.jsonl"), ("positions", "*.jsonl"), ("positions", "own", "*", "*.jsonl"),
               ("karma", "*.jsonl"), ("drf", "raw", "*", "*.log"), ("alerts", "log.jsonl"))
#: How much of the copy's start and of its end must match his file before only the tail is taken.
GUARD_HEAD_BYTES = 4096
GUARD_TAIL_BYTES = 65536

#: The file in the door's judged-days folder naming the code that judged them (block 43, section 4): a judged day
#: counts only for that code, so the folder is made again, empty, when the code changes - after an install.
KEPT_CODE_FILE = "code.json"
#: What the door's health row says while it warms the drops record (block 43, section 4; the design's words).
WARMING_DROPS = "warming the drops record: {done} of {days}"
#: ...and while it judges again the kept days whose looked-at market price moved (block 44, section 1(e); the
#: block-43 check's Finding 4) - at a start, or for a question: "judging 6 days again: a price moved".
JUDGING_AGAIN = "judging {days} again: a price moved"


def keep_for_this_code(folder: Path, *, now: _dt.datetime | None = None) -> str:
    """The door's judged-days folder, ready for this code: "kept" when the days in it were judged by this code,
    "made" when there was no folder, "rebuilt" when they were judged by other code - those are removed, since
    none of them counts any more (``judged.code_mark``: an install judges every day again, once)."""
    import json

    from ..judged import code_mark
    from gw2api.storage import write_json_atomically

    folder = Path(folder)
    mark = code_mark()
    try:
        said = json.loads((folder / KEPT_CODE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        said = None
    if isinstance(said, dict) and said.get("code") == mark:
        return "kept"
    how = "rebuilt" if folder.exists() else "made"
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    write_json_atomically(folder / KEPT_CODE_FILE, {
        "what": "The door's judged drop days: kept between its starts, for this code only (block 43, section 4).",
        "code": mark, "made_at": (now or _dt.datetime.now(tz=_dt.timezone.utc)).isoformat(), "was": how})
    return how


def warming_words(done: int, days: int) -> str:
    """"warming the drops record: 4 of 23 days" - the door's health row while it warms."""
    from ..words import counted

    return WARMING_DROPS.format(done=f"{int(done):,}", days=counted(int(days), "day"))


def judging_again_words(days: int) -> str:
    """"judging 6 days again: a price moved" - the door's health row while kept days are judged again because a
    market price their judging looked at moved (block 44, section 1(e))."""
    from ..words import counted

    return JUDGING_AGAIN.format(days=counted(int(days), "day"))


def scratch_settings(settings: Settings, into: Path) -> Settings:
    """His settings, with every place the window writes moved into ``into``.

    The key is taken out as well: nothing a question does asks the game's API,
    and a server that cannot ask cannot spend his rate limit or leak the key.
    """
    state = into / "state"
    state.mkdir(parents=True, exist_ok=True)
    storage = replace(settings.storage, state_directory=str(state),
                      gap_database=str(into / "gaps.sqlite"), allow_delete=False)
    logging = replace(settings.logging, directory=str(into / "logs"), console=False)
    return replace(settings, storage=storage, logging=logging, api_key=None,
                   api_key_source="not used by the question server")


def _alive(pid: int) -> bool:
    """Whether a process with this id is running, without touching it."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel = ctypes.windll.kernel32                               # type: ignore[attr-defined]
        handle = kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def remove_abandoned(root: Path | None = None) -> list[Path]:
    """Remove scratch folders whose server is gone.

    A client that ends the server abruptly gives it no chance to tidy up, and
    each folder holds a rebuilt listings index of a couple of hundred megabytes.
    """
    root = Path(root or tempfile.gettempdir())
    removed: list[Path] = []
    for folder in root.glob(PREFIX + "*"):
        if not folder.is_dir():
            continue
        try:
            owner = int((folder / OWNER_FILE).read_text(encoding="utf-8").strip() or 0)
        except (OSError, ValueError):
            owner = 0
        if owner and _alive(owner):
            continue
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            removed.append(folder)
    return removed


class StateCopy:
    """His state directory, copied file by file into a scratch one and kept current.

    A file is copied when his copy has changed since it was last copied - its
    modified time or its size - and never because the scratch copy differs:
    the window's code writes into the scratch copy (a plan re-stamps the projects
    file), and comparing against that would copy the same file for ever.
    """

    def __init__(self, source: Path, target: Path) -> None:
        self.source = Path(source)
        self.target = Path(target)
        self._seen: dict[str, tuple[int, int]] = {}
        self._lock = threading.Lock()
        #: What the top-ups moved, counted (block 43, section 1(k)): every byte written into the copy, the files
        #: copied whole, and the append-only files that took only their new tail.
        self.bytes_copied = 0
        self.whole_copies = 0
        self.tails = 0

    @staticmethod
    def append_only(relative: tuple[str, ...]) -> bool:
        """Whether this file of his state only ever grows (APPEND_ONLY)."""
        from fnmatch import fnmatch

        return any(len(relative) == len(shape) and all(fnmatch(part, want) for part, want in zip(relative, shape))
                   for shape in APPEND_ONLY)

    @staticmethod
    def take_the_tail(source: Path, destination: Path, size: int) -> int | None:
        """Append his file's bytes after the copy's end, up to ``size``, when the copy is the start of his file - its
        first bytes and its last bytes where they were in his; returns how many bytes were added.  None when it is not
        (a file written anew, a copy the door wrote into, no copy yet): the caller copies the file whole."""
        try:
            have = destination.stat().st_size
        except OSError:
            return None
        if have <= 0 or have > size:
            return None
        with source.open("rb") as mine, destination.open("r+b") as copy:
            first = min(GUARD_HEAD_BYTES, have)
            if mine.read(first) != copy.read(first):
                return None
            last = min(GUARD_TAIL_BYTES, have)
            mine.seek(have - last)
            copy.seek(have - last)
            if mine.read(last) != copy.read(last):
                return None
            mine.seek(have)
            copy.seek(have)
            added = 0
            while added < size - have:
                chunk = mine.read(min(1 << 20, size - have - added))
                if not chunk:
                    break
                copy.write(chunk)
                added += len(chunk)
        return added

    def _skipped(self, relative: tuple[str, ...]) -> bool:
        if any(relative[:len(folder)] == folder for folder in SKIPPED_FOLDERS):
            return True
        name = relative[-1]
        return name.endswith(SKIPPED_SUFFIXES) or any(mark in name for mark in SKIPPED_MARKS)

    @staticmethod
    def skipping() -> str:
        """What the copy leaves out, in one line for the log."""
        folders = ", ".join("\\".join(folder) for folder in SKIPPED_FOLDERS)
        files = ", ".join([f"*{suffix}" for suffix in SKIPPED_SUFFIXES] + [f"*{mark}*" for mark in SKIPPED_MARKS])
        return f"folders={folders} files={files}"

    @staticmethod
    def _his_time(destination: Path, stat: os.stat_result) -> None:
        """The copy carries his file's own time (block 44, section 1(b)): a copy kept between starts is known as his at
        the next start by its size and time - and a file the door wrote into, by a time that is not his."""
        os.utime(destination, ns=(stat.st_atime_ns, stat.st_mtime_ns))

    def _copy_whole(self, path: Path, destination: Path, stat: os.stat_result) -> bool:
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            partial = destination.with_name(destination.name + ".copying")
            shutil.copyfile(path, partial)
            self._his_time(partial, stat)
            replace_patiently(partial, destination)
        except OSError:
            return False
        self.bytes_copied += stat.st_size
        self.whole_copies += 1
        return True

    def _tail(self, path: Path, destination: Path, stat: os.stat_result) -> bool:
        """His file's new tail alone, onto a copy that is the start of it (block 43, section 1(k))."""
        try:
            added = self.take_the_tail(path, destination, stat.st_size)
            if added is None:
                return False
            self._his_time(destination, stat)
        except OSError:
            return False
        self.bytes_copied += added
        self.tails += 1
        return True

    def _listing(self, root: Path) -> dict[str, tuple[tuple[str, ...], os.stat_result]]:
        """Every file under ``root`` the copy takes (the same folders and files left out), by its path in the state."""
        found: dict[str, tuple[tuple[str, ...], os.stat_result]] = {}
        if not root.is_dir():
            return found
        for folder, dirs, files in os.walk(root):
            here = Path(folder)
            relative_folder = here.relative_to(root).parts if here != root else ()
            dirs[:] = [d for d in dirs if not self._skipped(tuple(relative_folder) + (d,))]
            for name in files:
                relative = tuple(relative_folder) + (name,)
                if self._skipped(relative):
                    continue
                try:
                    found["/".join(relative)] = (relative, (here / name).stat())
                except OSError:
                    continue
        return found

    def resume(self) -> dict[str, int]:
        """At a start, over the copy kept from the start before (the door's, block 44, section 1(b); his 272): every
        file looked at against his - the same size and time, it is his as it was and nothing is copied; missing,
        copied again; changed (his moved, or the door wrote into the copy), copied again - a file that only grows, its
        new tail alone when the copy is the start of it; a file his state no longer has, taken away.  Afterwards the
        top-ups go on as ever.  Returns what it did: kept, missing, changed, tails (of the changed), taken away."""
        said = {"kept": 0, "missing": 0, "changed": 0, "tails": 0, "taken away": 0}
        with self._lock:
            if not self.source.is_dir():
                return said
            his = self._listing(self.source)
            mine = self._listing(self.target)
            for key, (relative, stat) in his.items():
                mark = (stat.st_mtime_ns, stat.st_size)
                have = mine.get(key)
                if have is not None and (have[1].st_mtime_ns, have[1].st_size) == mark:
                    self._seen[key] = mark
                    said["kept"] += 1
                    continue
                said["missing" if have is None else "changed"] += 1
                path, destination = self.source.joinpath(*relative), self.target.joinpath(*relative)
                if have is not None and self.append_only(relative) and have[1].st_size < stat.st_size \
                        and self._tail(path, destination, stat):
                    self._seen[key] = mark
                    said["tails"] += 1
                    continue
                if self._copy_whole(path, destination, stat):
                    self._seen[key] = mark
            for key, (relative, _) in mine.items():
                if key in his:
                    continue
                try:
                    self.target.joinpath(*relative).unlink()
                    said["taken away"] += 1
                except OSError:
                    continue
        return said

    def top_up(self, *only: str) -> int:
        """Copy what changed; ``only`` limits it to those top-level folders.

        Returns how many files were copied.  A file that vanishes or is held
        mid-write is skipped and tried again at the next top-up.
        """
        copied = 0
        with self._lock:
            if not self.source.is_dir():
                return 0
            tops = [self.source / name for name in only] if only else [self.source]
            for top in tops:
                if not top.exists() or (top != self.source and self._skipped(top.relative_to(self.source).parts)):
                    continue
                walker = [(str(top.parent), [], [top.name])] if top.is_file() else os.walk(top)
                for folder, dirs, files in walker:
                    here = Path(folder)
                    relative_folder = here.relative_to(self.source).parts if here != self.source else ()
                    dirs[:] = [d for d in dirs if not self._skipped(tuple(relative_folder) + (d,))]
                    for name in files:
                        relative = tuple(relative_folder) + (name,)
                        if self._skipped(relative):
                            continue
                        path = here / name
                        try:
                            stat = path.stat()
                        except OSError:
                            continue
                        key = "/".join(relative)
                        mark = (stat.st_mtime_ns, stat.st_size)
                        if self._seen.get(key) == mark:
                            continue
                        destination = self.target.joinpath(*relative)
                        # A file that only grows takes its new tail alone (block 43, section 1(k)).
                        if key in self._seen and self.append_only(relative) and self._tail(path, destination, stat):
                            self._seen[key] = mark
                            copied += 1
                            continue
                        if not self._copy_whole(path, destination, stat):
                            continue
                        self._seen[key] = mark
                        copied += 1
        return copied


class World:
    """The window's resident data, on a copy of his state, kept warm for questions."""

    def __init__(self, settings: Settings, *, logger: Any = None, scratch_root: Path | None = None,
                 top_up_seconds: float = TOP_UP_SECONDS,
                 state_factory: Callable[[Settings], Any] | None = None,
                 kept_days: Path | None = None, copy_folder: Path | None = None) -> None:
        self.his = settings
        #: The door's own folder for the drop days it judges, kept between its starts (block 43, section 4; his
        #: 248): None for a server that keeps nothing past its stop (the pipe).  With it, every start warms the drops
        #: record behind the scenes once the data is in (block 44, section 1(a)).
        self.kept_days = Path(kept_days) if kept_days is not None else None
        #: What became of that folder at this start: "kept", "made" or "rebuilt" (``keep_for_this_code``).
        self.kept_how = ""
        #: The warming while it runs ({"done", "days"}), and what the last one did once it is over.
        self._warming: dict[str, int] | None = None
        #: How many kept days whose looked-at price moved the warming has still to judge again (block 44, 1(e)).
        self._again = 0
        self.warmed: dict[str, Any] | None = None
        self._warming_lock = threading.Lock()
        self._warm_thread: threading.Thread | None = None
        self.log = logger or get_logger("questions")
        #: The door's copy of his state, kept between its starts in its own folder (block 44, section 1(b); his 272):
        #: looked at against his files at the start, never removed at the stop.  None (the pipe): a folder of the
        #: temporary folder's, made now and removed at the stop.  Nothing is written into a kept copy before
        #: ``start`` - a second door, refused its port, closes again without touching the first one's copy.
        self.kept_copy = copy_folder is not None
        #: What the start's look at a kept copy did (``StateCopy.resume``).
        self.resumed: dict[str, int] | None = None
        if self.kept_copy:
            self.folder = Path(copy_folder)
            self.folder.mkdir(parents=True, exist_ok=True)
        else:
            root = Path(scratch_root or tempfile.gettempdir())
            remove_abandoned(root)
            self.folder = Path(tempfile.mkdtemp(prefix=PREFIX, dir=root))
            (self.folder / OWNER_FILE).write_text(str(os.getpid()), encoding="utf-8")
        self.settings = scratch_settings(settings, self.folder)
        self.copy = StateCopy(Path(settings.storage.state_directory),
                              Path(self.settings.storage.state_directory))
        self.top_up_seconds = float(top_up_seconds)
        if state_factory is None:
            from ..server import AppState

            state_factory = lambda s: AppState(s, logger=self.log)          # noqa: E731
        self._state_factory = state_factory
        self.state: Any = None
        self.started_at = _dt.datetime.now(tz=_dt.timezone.utc)
        self.error = ""
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        #: The kept gem store view's "until" last worked out again at its turn: tried once per turn, never twice.
        self._store_turn_tried: Any = None

    # -- the life of it ------------------------------------------------------

    def start(self) -> None:
        """Copy his state, load the data, and keep both current, behind the caller."""
        self.log.info("the copy of his state skips %s note=never copied, never walked at a top-up",
                      StateCopy.skipping())
        if self.kept_copy:
            (self.folder / OWNER_FILE).write_text(str(os.getpid()), encoding="utf-8")
            # A copy an older door left in the temporary folder, its owner gone, is taken away (block 44, 1(b)).
            remove_abandoned(Path(tempfile.gettempdir()))
            started = time.monotonic()
            self.resumed = self.copy.resume()
            self.log.info("the door's copy of his state is kept in %s: %s in %.1f s", self.folder,
                          ", ".join(f"{count:,} {what}" for what, count in self.resumed.items()),
                          time.monotonic() - started)
        else:
            self.copy.top_up()
        self.state = self._state_factory(self.settings)
        if self.kept_days is not None:
            try:
                self.kept_how = keep_for_this_code(self.kept_days)
                self.state.judged_folder = self.kept_days
                self.log.info("the door's judged drop days are kept in %s (%s)", self.kept_days, self.kept_how)
            except OSError as exc:                   # a folder that cannot be made: the days are judged as before
                self.log.warning("the door's judged drop days cannot be kept in %s: %s", self.kept_days, exc)
                self.kept_days = None
        self._thread = threading.Thread(target=self._run, name="compass-questions-world", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            self.state.load()
        except Exception as exc:  # noqa: BLE001 - a question says it could not load, never a crash
            self.error = f"could not load the data: {exc}"
            self.log.warning("the question server's data failed to load: %s", exc, exc_info=True)
        # EVERY start warms the drops record behind the scenes (block 44, section 1(a); his 271): after an install
        # - the folder made or made again - every day is judged and kept (block 43, section 4); at any other start
        # the kept days are read into memory and the few whose prices moved are judged again, so the first question
        # is as fast as a later one (the block-43 check: 20.5 s, and 36.7 s once a price had moved, against about
        # 2.4 s for every later one).  The warming is planned and said BEFORE the data is said to be in: a question
        # asked between the two judged every day itself, beside the warming (205 s in block 43's own truth).
        days = self._days_to_warm() if (self.kept_days is not None and not self.error) else None
        self._ready.set()
        if days is not None:
            self._warm_thread = threading.Thread(target=self._warm_drops, args=(days,),
                                                 name="compass-door-warms-drops", daemon=True)
            self._warm_thread.start()
        self.warm()
        while not self._stop.wait(self.top_up_seconds):
            try:
                self.copy.top_up()
                if self.state.refresh_if_changed():
                    self.error = ""
                    self.warm()
                else:
                    self._warm_the_store_at_its_turn()
            except Exception as exc:  # noqa: BLE001 - the last good data keeps answering
                self.log.warning("the question server's top-up failed: %s", exc)

    def warm(self) -> None:
        """Start the slow things behind the scenes, so the first question is not the one that waits.

        The plans take about a minute after every new account read, and the
        flips list a few seconds after every sweep; both are started here the
        way the window starts them when a screen asks.
        """
        for start in (getattr(self.state, "build_plans_later", None),
                      getattr(self.state, "market_screen", None)):
            if start is None:
                continue
            try:
                start()
            except Exception as exc:  # noqa: BLE001 - warming is a courtesy
                self.log.debug("warming failed: %s", exc)
        # The parking spots' own items (block 57, section 4), worked out here and not by the first question (block 58,
        # section 5; his 432; the block-57 check's Finding 11): the door never runs the window's warm-up, so its first
        # whats_next_today after a start paid 0.63 s, and 7.3 s after an adopted dataset.  Behind the answers, at every
        # start and after every reference reload (this is called again then), in a thread of its own.
        work = getattr(self.state, "spots_own", None)
        if callable(work):
            threading.Thread(target=self._warm_spots, args=(work,), name="compass-door-warms-the-spots",
                             daemon=True).start()
        # The Command Center's own cold reads (block 59, section 2; his 436; the block-58 check's Finding 7): the first
        # whats_next_today after a start took 2.24-2.87 s of its own work, and 2.33 s after every adopted dataset - the
        # quiet line's gem store view (1.42-2.17 s), the rifts list (0.28 s) and the schedule pairing (0.18-0.29 s).
        # Worked out here instead, in a thread of their own; NOT by building the whole Command Center, whose quiet line
        # writes his "since you last looked" mark (AppState._looked_now).
        if callable(getattr(self.state, "store_view", None)):
            threading.Thread(target=self._warm_the_command_center, name="compass-door-warms-the-command-center",
                             daemon=True).start()

    def _warm_the_command_center(self) -> None:
        """The gem store view, the rifts list and the schedule pairing worked out behind the answers - the very calls
        the Command Center's build makes (AppState.command_center, quiet_line), each kept where it is read - and said
        in the log with how long they took."""
        from .. import gamelists

        started = time.monotonic()
        reference = Path(self.state.settings.reference.directory)
        took: list[str] = []
        for name, work in (("the gem store", self.state.store_view),
                           ("the rifts", lambda: gamelists.rifts(reference)),
                           ("the schedule pairing", lambda: self.state._schedule_pairing(reference))):
            began = time.monotonic()
            try:
                work()
            except Exception as exc:  # noqa: BLE001 - warming is a courtesy: the first question works it out
                self.log.debug("%s could not be warmed: %s", name, exc)
                continue
            took.append(f"{name} {time.monotonic() - began:.2f} s")
        self.log.info("warmed the Command Center's first reads: %s, in %.1f s", ", ".join(took) or "none",
                      time.monotonic() - started)

    def _warm_the_store_at_its_turn(self) -> None:
        """The gem store view worked out again behind the answers once the kept one's "until" has passed (block 60,
        section 2; his 441; the block-59 report's Finding 2): the view is kept only until the store's next turn (16:00
        UTC) or a new day (``gemstore.next_turn``), so the first question after either paid about 2-3 s again.  Asked
        by the door's own loop at every top-up (every 30 s), never inside an answer; one thread, once per turn."""
        lock = getattr(self.state, "lock", None)
        if lock is None or not callable(getattr(self.state, "store_view", None)):
            return
        with lock:
            kept = getattr(self.state, "_store_view", None)
        if not kept or _dt.datetime.now(tz=_dt.timezone.utc) < kept["until"] or kept["until"] == self._store_turn_tried:
            return
        self._store_turn_tried = kept["until"]
        threading.Thread(target=self._warm_the_gem_store, args=(kept["until"],),
                         name="compass-door-warms-the-gem-store-at-its-turn", daemon=True).start()

    def _warm_the_gem_store(self, passed: Any) -> None:
        """The gem store view worked out again, and said in the log with how long it took."""
        started = time.monotonic()
        try:
            self.state.store_view()
        except Exception as exc:  # noqa: BLE001 - warming is a courtesy: the first question works it out
            self.log.debug("the gem store could not be warmed at its turn: %s", exc)
            return
        self.log.info("warmed the gem store at its turn (the kept view's until %s passed): %.2f s",
                      passed.isoformat(timespec="seconds"), time.monotonic() - started)

    def _warm_spots(self, work: Any) -> None:
        """The parking spots' own items worked out behind the answers, and said in the log with how long they took."""
        started = time.monotonic()
        try:
            made = work()
        except Exception as exc:  # noqa: BLE001 - warming is a courtesy: the first question works them out
            self.log.debug("the parking spots' own items could not be warmed: %s", exc)
            return
        self.log.info("warmed the parking spots' own items: %d of %d spots answered by the bags, in %.1f s",
                      sum(1 for ids in (made or {}).values() if ids), len(made or {}), time.monotonic() - started)

    def _days_to_warm(self) -> list[str] | None:
        """The days the warming goes through - today first, then every recorded day newest first - with the warming
        said at once ("warming the drops record: 0 of 29 days"); None when they cannot be named."""
        from ..blackbox import today as _today

        try:
            today = _today()
            days = [today] + [day for day in self.state.recorded_drop_days() if day != today]
        except Exception as exc:  # noqa: BLE001 - warming is a courtesy: the first question judges as before
            self.log.warning("the drops record could not be warmed: %s", exc)
            return None
        with self._warming_lock:
            self._warming = {"done": 0, "days": len(days)}
        return days

    def _warm_drops(self, days: list[str]) -> None:
        """The drops record made ready before any question, at every start (block 43, section 4, his 248; block 44,
        section 1(a), his 271): today first, then every recorded day newest first - a day this code kept already is
        read into memory as it is, any other read and judged now and kept in the door's folder for the starts after
        it."""
        state = self.state
        started = time.monotonic()
        how: dict[str, int] = {}
        try:
            prices, shared = state.drops_warm_marks()
        except Exception as exc:  # noqa: BLE001 - the days are judged at their questions, as before
            self.log.warning("the drops record could not be warmed: %s", exc)
            with self._warming_lock:
                self._warming = None
            return
        # The kept days whose looked-at market price moved since they were judged are judged again - last, after the
        # days taken as they are, and the health row says so (block 44, section 1(e); the block-43 check's Finding 4:
        # 14 s for such a day, a third of a second for one taken as it is).
        moved: list[str] = []
        try:
            found = getattr(state, "drops_days_price_moved", None)
            moved = list(found(days, prices)) if callable(found) else []
        except Exception as exc:  # noqa: BLE001 - a word on the row, never the warming
            self.log.debug("the days whose price moved could not be named: %s", exc)
        if moved:
            days = [day for day in days if day not in moved] + [day for day in days if day in moved]
            self.log.info("judging %d kept days again: a price moved (%s)", len(moved), ", ".join(moved))
        left = len(moved)
        self.log.info("warming the drops record: %d days (the judged days %s)", len(days), self.kept_how)
        try:
            for day in days:
                if self._stop.is_set():
                    break
                again = day in moved
                if again:
                    with self._warming_lock:
                        self._again = left
                try:
                    said = state.warm_drops_day(day, prices, shared)
                except Exception as exc:  # noqa: BLE001 - a day that will not warm is judged at its question
                    said = "not warmed"
                    self.log.warning("%s could not be warmed: %s", day, exc)
                how[said] = how.get(said, 0) + 1
                with self._warming_lock:
                    if again:
                        left -= 1
                        self._again = left
                    if self._warming is not None:
                        self._warming["done"] += 1
        finally:
            with self._warming_lock:
                done = self._warming["done"] if self._warming is not None else 0
                self._warming = None
                self._again = 0
                self.warmed = {"days": len(days), "done": done, "seconds": round(time.monotonic() - started, 1),
                               "kept": self.kept_how, **how, **({"price moved": len(moved)} if moved else {})}
        self.log.info("warmed the drops record: %s", self.warmed)

    def drops_warming(self) -> dict[str, int] | None:
        """How far the warming of the drops record is ({"done", "days"}), or None when none runs."""
        with self._warming_lock:
            return dict(self._warming) if self._warming is not None else None

    def warming_said(self) -> str:
        """"warming the drops record: 4 of 23 days" while it runs; "judging 6 days again: a price moved" while it
        judges again the kept days whose looked-at price moved, and while a question does (block 44, section 1(e));
        "" otherwise."""
        with self._warming_lock:
            again = self._again
        if again > 0:
            return judging_again_words(again)
        warming = self.drops_warming()
        if warming is not None:
            return warming_words(warming["done"], warming["days"])
        judging = getattr(self.state, "judging_again", None)
        try:
            count = judging() if callable(judging) else 0
        except Exception:  # noqa: BLE001 - a word on the row
            count = 0
        return judging_again_words(count) if isinstance(count, int) and count > 0 else ""

    def wait_ready(self, seconds: float) -> bool:
        return self._ready.wait(max(0.0, seconds))

    @property
    def loaded(self) -> bool:
        """The data is in AND said to be in: the state's own flag goes up inside its load, a moment before the door
        has said what it warms (block 43, section 4) - a question let through in that moment saw no warming."""
        return bool(self._ready.is_set() and self.state is not None and getattr(self.state, "loaded", False))

    def plans_when_ready(self, seconds: float) -> Any:
        """The built plans, waiting up to ``seconds`` for a build that is running."""
        deadline = time.monotonic() + max(0.0, seconds)
        while True:
            built = self.state.plans_ready()
            if built is not None:
                return built
            self.state.build_plans_later()
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.5)

    def close(self) -> None:
        """Stop topping up and remove the scratch folder - or, for the door's kept copy (block 44, section 1(b)),
        leave it for the next start and take away only this process's owner note."""
        self._stop.set()
        state = self.state
        if state is not None and hasattr(state, "stop"):
            try:
                state.stop()
            except Exception:                                        # noqa: BLE001
                pass
        # A load in progress holds the listings index open, and Windows will not
        # remove an open file; so the load is let finish before the folder goes.
        if self._thread is not None:
            self._ready.wait(60)
            self._thread.join(timeout=5)
        # ...and a day the warming is judging finishes before its copy goes (it stops at the next day).
        if self._warm_thread is not None:
            self._warm_thread.join(timeout=30)
        reader = getattr(state, "_reader", None)
        for closing in (getattr(reader, "close", None),):
            if closing is not None:
                try:
                    closing()
                except Exception:                                    # noqa: BLE001
                    pass
        if self.kept_copy:
            owner = self.folder / OWNER_FILE
            try:
                if owner.read_text(encoding="utf-8").strip() == str(os.getpid()):
                    owner.unlink()
            except OSError:
                pass
            return
        for _ in range(10):
            shutil.rmtree(self.folder, ignore_errors=True)
            if not self.folder.exists():
                break
            time.sleep(0.5)
        # Whatever is still held is removed by the next server to start.


__all__ = ["World", "StateCopy", "scratch_settings", "remove_abandoned", "PREFIX", "OWNER_FILE",
           "SKIPPED_FOLDERS", "SKIPPED_SUFFIXES", "SKIPPED_MARKS", "TOP_UP_SECONDS", "APPEND_ONLY",
           "KEPT_CODE_FILE", "WARMING_DROPS", "JUDGING_AGAIN", "keep_for_this_code", "warming_words",
           "judging_again_words"]
