"""A window on a PC that only views keeps its own copy of what it reads.

Step 6, block 2.  Block 1's window on another PC read DEDICATED-PC's mirror on the
NAS file by file: about 100 s to open, 100 to 200 s for the first Projects build,
43 s for the Market and 78 s for Drops, with the NAS answering 7 to 9 small files a
second.  So a viewer keeps, on its own disk under ``viewer.local_copy_directory``,
a copy of exactly what it reads from the mirror, laid out as the mirror is, and
reads only the copy (the settings point ``reference.directory`` and
``storage.directory`` into it):

* the reference datasets and the manifest - ``reference/``, never ``gw2app/``;
* the gw2.app bundles and their one-file summary, never the separate pages (and no
  feed: the puller pulls none since block 40);
* the price series with folded.json, and the published market index for the
  snapshots the copy keeps (an index for an older book is never read);
* the newest snapshots: three prices, two full listings, three listings-watch and
  the newest exchange; and every holdings, account and transactions snapshot the
  mirror keeps, because the trade history, the Drops tab's check against his bags
  and the account areas a ten-minute read did not ask about are read from all of
  them;
* the published health files, last-build.json, the position, and published.json;
* the merged drop record, the karma record, and the positions record with the tracks
  merged into it, today and the last 14 days (block DR2, section 1).

The owner's own files are not kept here: they go straight into this PC's own state,
as block 1 already takes them (``compass.viewer.seed_from_the_mirror``).

How it stays current.  published.json is read from the NAS once a minute, and only
the parts whose published time moved are looked at, so a quiet NAS costs one small
read a minute.  A changed file is copied whole, beside its final name, then
renamed; a file that has left the mirror - an older snapshot - leaves the copy, but a
record this PC keeps for ever (the positions and the karma record, block 34, section 2) stays.
One program on the PC refreshes at a time (a lock); any other reads what it wrote
down.  What it writes down lives under the viewer's own state
(``viewer/local-copy.json``): each file's size and time in the mirror when it was
copied, each part's published time, when a refresh last landed, the first fill's
progress, and anything wrong - the NAS not answering since when, or a copy folder
that cannot be written.
"""

from __future__ import annotations

from .words import counted

import datetime as _dt
import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from gw2api.observability import fields, get_logger
from gw2api.storage import replace_patiently, why_not, write_json_atomically

from . import nas, shared
from .publish import ONLY_UNDER_ENV, PUBLISHED_FILENAME, publishable, published_root

RECORD_FILENAME = "local-copy.json"
LOCK_FILENAME = "local-copy.lock"
#: What a file is called in the copy until it has landed whole.  The name
#: itself lives in shared.py, because every loader has to leave it out and two
#: copies of the same string is how 03:50 on 20 September happened.
COPYING = shared.COPYING
#: How often published.json is read from the NAS.
REFRESH_SECONDS = 60.0
#: How long one folder's listing may take on the NAS.
LIST_SECONDS = 60.0
#: His marker packs on the NAS, under peers/<MACHINE>/ (block 44, section 2(b)): carried whole, one changed a pass.
MARKERS_DIRNAME = "markers"
#: A copy slower than this counts as a NAS that does not answer.
SLOWEST_BYTES_PER_SECOND = 250_000
#: How often the record is saved during a long copy, so a stop never starts it over.
SAVE_EVERY_FILES = 50
SAVE_EVERY_SECONDS = 15.0

#: The newest snapshots of each kind the screens read; None: every one the mirror keeps.
KEEP_SNAPSHOTS: dict[str, int | None] = {
    "prices": 3, "listings": 2, "listings-watch": 3, "exchange": 1,
    "holdings": None, "account": None, "transactions": None,
}
#: The kinds whose market index the window reads.
INDEXED_KINDS = ("listings", "listings-watch")
#: Nothing is said about a change of his until it has waited this long (decided).
WAITING_SECONDS = 120.0
#: The record kinds that are his own edits - the only changes "waiting for
#: DEDICATED-PC" is ever about (block 19, section 6; his words: "why do i even
#: need to see this though?").  His projects, his own list and dismissals on the
#: Command Center, his watch conditions, what he holds back, his alert settings,
#: his answers to the forge question, the recipes he told Compass, his trails and
#: his gem store stars.  The routine kinds the window writes by itself - the drops
#: it hears, the game's sessions, what he earned by playing - never count.
HIS_OWN_KINDS = ("projects", "mine", "watch", "holdbacks", "alerts", "questions", "recipes", "trails", "stars")


class CopyRefused(RuntimeError):
    """A copy folder this process may not write to (outside the test folder while tests run)."""


class InUse(Exception):
    """A file a program on this PC has open: it cannot be replaced now, and is tried
    again next minute while every other part carries on (block 3, 7.2)."""

    def __init__(self, rel: str, exc: BaseException) -> None:
        super().__init__(f"{rel}: {why_not(exc)}")
        self.rel = rel
        self.reason = why_not(exc)


class CannotWrite(Exception):
    """This PC's copy folder refused a write.  Not an OSError, so it is never taken for
    the NAS not answering on its way back through ``nas.look``."""

    def __init__(self, rel: str, exc: BaseException) -> None:
        super().__init__(f"{rel}: {why_not(exc)}")
        self.rel = rel
        self.reason = why_not(exc)


@dataclass(frozen=True)
class CopyPart:
    """One part of published.json, and which of the mirror's files the copy keeps for it."""

    name: str
    folders: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    #: Folders directly under ``folders`` that belong to someone else.
    skip_dirs: tuple[str, ...] = ()
    #: Copied after the rest, as the publisher does: a reader never sees a manifest
    #: that names a dataset before the dataset is there.
    last: tuple[str, ...] = ()
    #: Files directly under ``folders`` that another part keeps.
    skip_files: tuple[str, ...] = ()
    #: A record this PC keeps for ever (block 34, section 2): a file that leaves the mirror stays in
    #: the copy, and the part's own record says which ones it keeps.
    keeps: bool = False

    def owns(self, rel: str) -> bool:
        if rel in self.files:
            return True
        for folder in self.folders:
            if rel.startswith(folder + "/"):
                inner = rel[len(folder) + 1:]
                if inner in self.skip_files:
                    return False
                return not any(inner.startswith(skipped + "/") for skipped in self.skip_dirs)
        return False


#: In the order a first fill copies them: the small files first, then what the window
#: loads from, then the series, which is read a line at a time when a screen asks.
PARTS: tuple[CopyPart, ...] = (
    CopyPart("recorder-health", files=("state/market/market-health.json",)),
    CopyPart("puller-health", files=("state/gw2app/health.json",)),
    CopyPart("refresh-health", files=("state/refresh/health.json", "state/refresh/last-build.json")),
    CopyPart("gemstore", files=("state/market/gemstore-changes.jsonl",)),
    CopyPart("position", files=("state/positions/latest.json",)),
    CopyPart("reference", folders=("reference",), skip_dirs=("gw2app",), last=("reference/manifest.json",)),
    CopyPart("archive", folders=("archive/market",)),
    CopyPart("index", folders=("state/market/index",)),
    CopyPart("gw2app-packs", folders=("reference/gw2app/packs",)),
    CopyPart("gw2app-summary", files=("reference/gw2app/sources.json",)),
    # The puller's "gw2app" part is the 103,000 separate pages, never kept here; the small daily feeds it
    # also carried were kept until block 40 (section 5): nothing reads them now, the game's own data answers them.
    CopyPart("series", folders=("state/market/series",)),
    # The merged drop record (block 18, section 6): the window reads it beside its own.
    CopyPart("drops", files=("state/drops/drops.jsonl",)),
    # The karma record DEDICATED-PC keeps (block DR1, section 1): the Diminishing returns
    # tab reads it beside the add-on's own files on this PC.  Every day of it is published, so
    # nothing leaves the mirror today; were one to leave, this PC keeps it (block 34, section 2).
    CopyPart("karma", folders=("state/karma",), keeps=True),
    # DEDICATED-PC's positions, today and the last 14 days (block DR2, section 1): the
    # Diminishing returns tab reads them, and this PC's own track after their last line.
    # latest.json beside them is the "position" part's.  The mirror holds 15 days; this PC
    # keeps every day it once copied (block 34, section 2: his pick of 29 Sep 13:23), so a run
    # older than two weeks never leaves the tab here.
    CopyPart("positions", folders=("state/positions",), skip_files=("latest.json",), keeps=True),
)
PARTS_BY_NAME = {part.name: part for part in PARTS}
#: What the window loads from: it opens once each of these has landed at least once.
LOAD_PARTS = ("reference", "archive", "index", "gw2app-packs", "gw2app-summary")
#: The owner's own files: taken into this PC's state, not into the copy.
OWNER_PART = "owner"


def _utc_now() -> _dt.datetime:
    from gw2api.clock import utc_now

    return utc_now()


def _parse(stamp: Any) -> _dt.datetime | None:
    try:
        return _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _hm(stamp: Any) -> str:
    parsed = _parse(stamp)
    return parsed.astimezone().strftime("%H:%M") if parsed else ""


def _inside(path: Path, folder: Path) -> bool:
    inner = os.path.normcase(os.path.abspath(str(path))).rstrip("\\/")
    outer = os.path.normcase(os.path.abspath(str(folder))).rstrip("\\/")
    return inner == outer or inner.startswith(outer + os.sep)


def reads_copy(settings: Any) -> bool:
    viewer = getattr(settings, "viewer", None)
    return bool(viewer is not None and getattr(viewer, "reads_copy", False) and published_root(settings) is not None)


def copy_root(settings: Any) -> Path | None:
    return Path(settings.viewer.local_copy_directory) if reads_copy(settings) else None


def record_path(settings: Any) -> Path:
    return Path(settings.storage.state_directory) / "viewer" / RECORD_FILENAME


# ------------------------------------------------------------- the record --

_READ: dict[str, tuple[int, dict[str, Any]]] = {}
_READ_LOCK = threading.Lock()


def read_record(settings: Any) -> dict[str, Any]:
    """What the refresher wrote down; re-read only when the file changed."""
    path = record_path(settings)
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return {}
    key = str(path)
    with _READ_LOCK:
        held = _READ.get(key)
        if held is not None and held[0] == stamp:
            return held[1]
    try:
        # The refresher on this PC replaces this file every minute while the window
        # and the health window read it, so it is read the way the mirror is (3.1).
        found = json.loads(shared.read_text(path))
    except (OSError, ValueError):
        with _READ_LOCK:
            held = _READ.get(key)
        return held[1] if held is not None else {}
    found = found if isinstance(found, dict) else {}
    with _READ_LOCK:
        _READ[key] = (stamp, found)
    return found


def copy_ready(record: dict[str, Any]) -> bool:
    """Whether what the window loads from has landed at least once - the owner's own
    files with it, so no screen is ever built while they are still being taken (7.1)."""
    parts = record.get("parts") or {}
    published = record.get("published_parts")
    if not parts or published is None:
        return False
    wanted = [name for name in (*LOAD_PARTS, OWNER_PART) if name in published]
    return all(name in parts for name in wanted)


def copy_time(record: dict[str, Any]) -> str | None:
    """When the copy was last known current: the last refresh that landed."""
    if record.get("refreshed_at"):
        return str(record["refreshed_at"])
    stamps = [str(p.get("copied_at")) for p in (record.get("parts") or {}).values()
              if isinstance(p, dict) and p.get("copied_at")]
    return max(stamps) if stamps else None


def copy_bytes(record: dict[str, Any]) -> int:
    return sum(int(entry[0]) for entry in (record.get("files") or {}).values()
               if isinstance(entry, (list, tuple)) and entry)


def _machine(record: dict[str, Any]) -> str:
    return str(record.get("machine") or "the recording PC").upper()


# -------------------------------------------------------------- the words --

def band_words(settings: Any, *, opened_at: _dt.datetime | None = None) -> str:
    """The band on every screen of a window that reads a copy, or "".

    "copying from the NAS: 412 of 900 files", "the NAS is not answering since 10:12;
    showing the copy from 10:02", or at open "showing the copy from 10:02; refreshing
    from the NAS" until a refresh lands.
    """
    if not reads_copy(settings):
        return ""
    record = read_record(settings)
    down = record.get("nas_down_since")
    ready = copy_ready(record)
    if not ready and down:
        return no_copy_words(record)
    fill = record.get("fill") or {}
    if record.get("filled_at") is None and fill.get("total"):
        return f"copying from the NAS: {int(fill.get('done') or 0):,} of {int(fill['total']):,} files"
    caught = record.get("catching_up") or {}
    if caught.get("total"):
        return catching_up_words(record)
    if not ready:
        return "copying from the NAS"
    if down:
        return nas_down_words(record)
    if record.get("mirror_missing_since"):
        return mirror_missing_words(settings, record)
    refreshed = _parse(record.get("refreshed_at"))
    if opened_at is not None and (refreshed is None or refreshed < opened_at):
        return f"showing the copy from {_hm(copy_time(record))}; refreshing from the NAS"
    return waiting_words(settings)


def catching_up_words(record: dict[str, Any]) -> str:
    """"fetching 165 files from the NAS", while a refresh is still landing.

    Not a failure and not a wait he has to understand: it is what the window is
    doing, said in files (block 11, section 13).
    """
    caught = record.get("catching_up") or {}
    total = int(caught.get("total") or 0)
    if not total:
        return ""
    done = int(caught.get("done") or 0)
    left = max(0, total - done)
    if done:
        return f"fetching {counted(left, 'more file')} from the NAS ({done:,} of {total:,} done)"
    return f"fetching {counted(total, 'file')} from the NAS"


def is_catching_up(settings: Any) -> bool:
    """Whether the copy is in the middle of fetching files right now."""
    if not reads_copy(settings):
        return False
    return bool((read_record(settings).get("catching_up") or {}).get("total"))


def no_copy_words(record: dict[str, Any]) -> str:
    return (f"the NAS is not answering since {_hm(record.get('nas_down_since'))}, and this PC has no copy of "
            f"{_machine(record)}'s data yet; Compass opens when the NAS answers")


def mirror_missing_words(settings: Any, record: dict[str, Any]) -> str:
    """"showing the copy from 10:02; the mirror folder is not there (N:\\GW2 Compass)" - the mirror's folder itself is
    missing on a path that is not a share (a drive letter not mapped), so the NAS's not-answering words never come
    (block 42, section 1(e)); or "" while it is there."""
    if not record.get("mirror_missing_since"):
        return ""
    return f"showing the copy from {_hm(copy_time(record))}; the mirror folder is not there ({published_root(settings)})"


def nas_down_words(record: dict[str, Any]) -> str:
    """"the NAS is not answering since 10:12; showing the copy from 10:02", or ""."""
    if not record.get("nas_down_since"):
        return ""
    if not copy_ready(record):
        return no_copy_words(record)
    return f"the NAS is not answering since {_hm(record['nas_down_since'])}; showing the copy from {_hm(copy_time(record))}"


def his_edits_waiting(rows: Any, now: _dt.datetime) -> list[Mapping[str, Any]]:
    """The lines that count as "changes waiting", for the Drops band and the health
    window alike (block 19; block 23, section 5 - one rule in one place): his own edits
    only, the kinds in HIS_OWN_KINDS, and only once one has waited two minutes.  The
    routine kinds - the drops heard, the positions, this PC's own reads - never."""
    return [row for row in rows
            if isinstance(row, Mapping) and row.get("kind") in HIS_OWN_KINDS
            and _parse(row.get("changed_at")) is not None
            and (now - _parse(row.get("changed_at"))).total_seconds() >= WAITING_SECONDS]


def waiting_words(settings: Any, *, now: _dt.datetime | None = None) -> str:
    """"1 change waiting for DEDICATED-PC since 14:31", or "" while nothing has waited
    two minutes (decided: nothing is said under two minutes).

    Where the recording PC has said WHY it has not merged them - a change of a
    kind its Compass has never heard of - the band says that instead, in the
    words that PC wrote down: "1 change waiting for DEDICATED-PC since 18:22 -
    it needs a newer Compass there".  Nothing here is worked out twice; the
    recording PC is the one that knows (block 9, section 1).
    """
    if not reads_copy(settings):
        return ""
    record = read_record(settings)
    now = now or _utc_now()
    held = record.get("waiting_there") or {}
    if isinstance(held, Mapping) and int(held.get("count") or 0) > 0:
        from .peers import waiting_words as said

        return said(held, _machine(record))
    waiting = his_edits_waiting(record.get("waiting") or [], now)
    if not waiting:
        return ""
    since = min(str(row.get("changed_at")) for row in waiting)
    return (f"{len(waiting)} change{'s' if len(waiting) > 1 else ''} waiting for {_machine(record)} "
            f"since {_hm(since)}")


def health_words(settings: Any) -> tuple[str, str, bool]:
    """The health window's line: "Local copy: 1.1 GB · refreshed from the NAS at 10:02"."""
    from .archive import human_bytes

    record = read_record(settings)
    root = str(settings.viewer.local_copy_directory)
    cannot = record.get("cannot_write") or {}
    if cannot:
        return (f"Local copy: cannot write {cannot.get('file')}: {cannot.get('reason')}, "
                f"since {_hm(cannot.get('since'))}", root, True)
    held = record.get("in_use") or {}
    if held:
        # A file a program here has open: said plainly, and red only on the third try.
        tries = max(int(row.get("tries") or 0) for row in held.values())
        return (f"Local copy: {len(held)} file{'s' if len(held) > 1 else ''} in use, tried again at "
                f"{_hm(record.get('refreshed_at'))}", root, tries >= 3)
    fill = record.get("fill") or {}
    if record.get("filled_at") is None and fill.get("total"):
        return (f"Local copy: copying from the NAS: {int(fill.get('done') or 0):,} of {int(fill['total']):,} files",
                root, False)
    size = human_bytes(copy_bytes(record))
    if record.get("mirror_missing_since"):
        # The band's own words, on the health page too (block 43, section 1(c); the block-42 check's Finding 3).
        return f"Local copy: {size} · {mirror_missing_words(settings, record)}", root, True
    if record.get("refreshed_at"):
        return f"Local copy: {size} · refreshed from the NAS at {_hm(record['refreshed_at'])}", root, False
    if record.get("nas_down_since"):
        return f"Local copy: {size} · {nas_down_words(record)}", root, True
    return "Local copy: not filled yet", root, False


# -------------------------------------------------------------- listing --

def _list_tree(folder: str, skip_dirs: tuple[str, ...] = ()) -> list[tuple[str, int, int]]:
    """(path under the folder, size, modified time) for every file, a folder at a time."""
    found: list[tuple[str, int, int]] = []

    def walk(path: str, rel: str) -> None:
        with os.scandir(path) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    if not rel and entry.name in skip_dirs:
                        continue
                    walk(entry.path, f"{rel}{entry.name}/")
                elif entry.is_file(follow_symlinks=False) and publishable(Path(entry.name)):
                    stat = entry.stat(follow_symlinks=False)
                    found.append((rel + entry.name, stat.st_size, stat.st_mtime_ns))

    try:
        walk(folder, "")
    except FileNotFoundError:
        return []
    return found


def _list_archive(folder: str) -> list[tuple[str, int, int]]:
    """The snapshots the copy keeps, newest first per kind, a day folder at a time."""
    found: list[tuple[str, int, int]] = []
    try:
        kinds = sorted(entry.name for entry in os.scandir(folder) if entry.is_dir(follow_symlinks=False))
    except FileNotFoundError:
        return []
    for kind in kinds:
        if kind not in KEEP_SNAPSHOTS:
            continue
        keep = KEEP_SNAPSHOTS[kind]
        kind_dir = os.path.join(folder, kind)
        days = sorted((entry.name for entry in os.scandir(kind_dir) if entry.is_dir(follow_symlinks=False)),
                      reverse=True)
        taken = 0
        for day in days:
            day_dir = os.path.join(kind_dir, day)
            files = []
            for entry in os.scandir(day_dir):
                if entry.is_file(follow_symlinks=False) and ".jsonl" in entry.name and publishable(Path(entry.name)):
                    stat = entry.stat(follow_symlinks=False)
                    files.append((entry.name, stat.st_size, stat.st_mtime_ns))
            for name, size, mtime in sorted(files, reverse=True):
                if keep is not None and taken >= keep:
                    break
                found.append((f"{kind}/{day}/{name}", size, mtime))
                taken += 1
            if keep is not None and taken >= keep:
                break
    return found


def _stem(name: str) -> str:
    return name.split(".jsonl")[0].split(".rows")[0].split(".index")[0]


# ------------------------------------------------------------ the copy --

class LocalCopy:
    """Brings the copy up to date with the mirror, one pass at a time."""

    def __init__(self, settings: Any, *, log: Any = None,
                 now: Callable[[], _dt.datetime] = _utc_now) -> None:
        if not reads_copy(settings):
            raise ValueError("these settings read no local copy")
        self.settings = settings
        self.root = Path(settings.viewer.local_copy_directory)
        guard = os.environ.get(ONLY_UNDER_ENV)
        if guard and not _inside(self.root, Path(guard)):
            raise CopyRefused(f"a local copy outside {guard} is refused here: {self.root}")
        self.mirror: Path = published_root(settings)                      # type: ignore[assignment]
        self.log = log or get_logger("window")
        self.now = now
        self.path = record_path(settings)
        # A copy of what was read, never the cached one other readers in this process hold.
        self.record: dict[str, Any] = json.loads(json.dumps(read_record(settings)))
        self.passes = 0
        self._saved_at = time.monotonic()

    # -- the record ---------------------------------------------------------------

    def save(self) -> None:
        self.record["what"] = ("This PC's copy of what its Compass window reads from the mirror on the NAS: "
                               "each file's size and time in the mirror when copied, each part's published "
                               "time, and when a refresh last landed.")
        self.record["copy"] = str(self.root)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomically(self.path, self.record)
        self._saved_at = time.monotonic()

    def _save_quietly(self) -> None:
        try:
            self.save()
        except OSError as exc:
            self.log.warning("local copy record not saved %s", fields(reason=why_not(exc)))

    # -- one pass ------------------------------------------------------------------

    def refresh(self) -> dict[str, Any]:
        """Read published.json; copy what moved; returns what it did.  Raises nothing."""
        started = time.monotonic()
        first_pass = self.passes == 0
        self.passes += 1
        if first_pass:
            self._remove_landings()
        said = {"landed": False, "copied": 0, "removed": 0, "bytes": 0, "parts": []}
        try:
            raw = nas.look(self.mirror / PUBLISHED_FILENAME, shared.read_bytes,
                           seconds=nas.LOOK_SECONDS, again=True)
            published = json.loads(raw.decode("utf-8"))
            if not isinstance(published, dict):
                raise ValueError("published.json is not a group of parts")
        except nas.NasNotAnswering as exc:
            self._nas_down(exc)
            said["problem"] = nas_down_words(self.record) or str(exc)
            return said
        except (OSError, ValueError) as exc:
            self._nas_up()
            if isinstance(exc, FileNotFoundError) and not self._mirror_is_there():
                # The mirror's folder itself is not there - a drive letter not mapped, a local path that is not a
                # share - so the share-that-times-out words never come: said plainly in the band, and the next pass
                # tries again (block 42, section 1(e); the block-41 check's T38).
                if not self.record.get("mirror_missing_since"):
                    self.record["mirror_missing_since"] = self.now().isoformat()
                    self.log.warning("local copy: the mirror folder is not there %s", fields(
                        mirror=str(self.mirror), note="the window works from the copy; tried each minute"))
                self._save_quietly()
                said["problem"] = mirror_missing_words(self.settings, self.record)
                return said
            # A mirror nothing was published to yet, or published.json caught mid-write.
            self.record.pop("mirror_missing_since", None)
            self.log.info("local copy: published.json not read %s", fields(reason=why_not(exc)))
            self._save_quietly()
            said["problem"] = f"nothing readable was published yet ({why_not(exc)})"
            return said
        self._nas_up()
        self.record.pop("mirror_missing_since", None)
        parts = {name: info for name, info in (published.get("parts") or {}).items() if isinstance(info, dict)}
        machines = [str(info.get("machine") or "") for info in parts.values() if info.get("machine")]
        if machines:
            self.record["machine"] = max(set(machines), key=machines.count).upper()
        self.record["published_parts"] = sorted(parts)
        mine = self.record.setdefault("parts", {})
        due = [part for part in PARTS
               if (parts.get(part.name) or {}).get("published_at")
               and ((mine.get(part.name) or {}).get("published_at") != parts[part.name]["published_at"]
                    or (first_pass and self._missing_here(part)))]
        if any(part.name == "archive" for part in due) and "index" in parts \
                and not any(part.name == "index" for part in due):
            due.insert([p.name for p in due].index("archive") + 1, PARTS_BY_NAME["index"])
        filling = self.record.get("filled_at") is None
        try:
            listings: dict[str, dict[str, tuple[int, int]]] = {}
            for part in due:
                listings[part.name] = self._listing(part, listings)
            wanted_now = sum(len(self._to_copy(part, listings[part.name])) for part in due)
            if filling:
                self.record["fill"] = {"started_at": (self.record.get("fill") or {}).get("started_at")
                                       or self.now().isoformat(), "done": 0, "total": wanted_now}
                if wanted_now:
                    self.log.info("local copy filling %s", fields(files=wanted_now, to=str(self.root),
                                                                  note="the first copy from the NAS"))
                self._save_quietly()
            elif wanted_now:
                # A pass that is not the first fill, with files to fetch: the
                # window says what it is doing rather than reading a folder the
                # copy is halfway through (block 11, section 13).
                self.record["catching_up"] = {"started_at": self.now().isoformat(),
                                              "done": 0, "total": wanted_now}
                self._save_quietly()
            for part in due:
                copied, removed, size = self._copy_part(part, listings[part.name],
                                                        str(parts[part.name]["published_at"]), filling)
                said["copied"] += copied
                said["removed"] += removed
                said["bytes"] += size
                said["parts"].append(part.name)
            self.record.pop("catching_up", None)
            said["removed"] += self._remove_pending()
            owner = (parts.get(OWNER_PART) or {}).get("published_at")
            if owner and (first_pass or (mine.get(OWNER_PART) or {}).get("published_at") != owner):
                from .viewer import keep_our_own_records, seed_from_the_mirror

                # The first start on the version where records carry ids: this PC's own
                # records get ids and are kept, and the master merges into them
                # (block 4, section 1.2).
                keep_our_own_records(self.settings, log=self.log)
                seed_from_the_mirror(self.settings, log=self.log)
                if nas.answering(self.mirror):                   # else taken again next minute
                    mine[OWNER_PART] = {"published_at": owner, "copied_at": self.now().isoformat()}
            self._take_his_changes_back()
            self._land_published(raw)
            self._say_this_pc_is_here()
            said["journal"] = self._publish_the_journal(published)
            try:
                said["track"] = self._publish_the_track()
            except nas.NasNotAnswering:
                raise
            except OSError as exc:
                # The track is never why his copy stops: the next pass sends
                # what this one could not (block 16, section 6).
                self.log.warning("the track could not be published %s", fields(error=str(exc)))
            try:
                said["drf_raw"] = self._publish_the_raw_drf()
            except nas.NasNotAnswering:
                raise
            except OSError as exc:
                # Nor is the raw DRF file (block 17, section 4c).
                self.log.warning("the raw DRF file could not be published %s", fields(error=str(exc)))
            try:
                said["karma"] = self._publish_the_karma()
            except nas.NasNotAnswering:
                raise
            except OSError as exc:
                # Nor are the karma add-on's lines (block DR1, section 1).
                self.log.warning("the karma add-on's lines could not be published %s", fields(error=str(exc)))
            try:
                said["places"] = self._publish_the_places()
            except nas.NasNotAnswering:
                raise
            except OSError as exc:
                # Nor is the overlay's places file (overlay 3, section 6).
                self.log.warning("the overlay's places could not be published %s", fields(error=str(exc)))
            try:
                said["markers"] = self._publish_the_markers()
            except nas.NasNotAnswering:
                raise
            except OSError as exc:
                # Nor are his marker packs (block 44, section 2(b)).
                self.log.warning("a marker pack could not be published %s", fields(error=str(exc)))
        except nas.NasNotAnswering as exc:
            self._nas_down(exc)
            said["problem"] = nas_down_words(self.record)
            return said
        except CannotWrite as exc:
            held = self.record.get("cannot_write") or {}
            since = held.get("since") if held.get("file") == exc.rel else None
            self.record["cannot_write"] = {"file": exc.rel, "reason": exc.reason,
                                           "since": since or self.now().isoformat()}
            if not since:
                self.log.warning("local copy cannot write %s", fields(file=exc.rel, reason=exc.reason,
                                                                      note="tried again each minute"))
            self._save_quietly()
            said["problem"] = f"cannot write {exc.rel}: {exc.reason}"
            return said
        now = self.now().isoformat()
        if self.record.get("cannot_write"):
            self.log.info("local copy writes again %s", fields(file=self.record["cannot_write"].get("file")))
        self.record["cannot_write"] = None
        self.record["refreshed_at"] = now
        seconds = round(time.monotonic() - started, 1)
        if filling:
            fill = self.record.get("fill") or {}
            fill.update({"finished_at": now, "seconds": seconds, "bytes": copy_bytes(self.record),
                         "files": len(self.record.get("files") or {})})
            self.record["fill"] = fill
            self.record["filled_at"] = now
            self.log.info("local copy filled %s", fields(files=fill["files"], bytes=fill["bytes"], seconds=seconds,
                                                         copied=said["copied"]))
        elif said["copied"] or said["removed"]:
            self.log.info("local copy refreshed %s", fields(parts=",".join(said["parts"]), copied=said["copied"],
                                                            removed=said["removed"], seconds=seconds))
        self._save_quietly()
        said.update({"landed": True, "seconds": seconds})
        return said

    # -- the parts -------------------------------------------------------------------

    def _listing(self, part: CopyPart, earlier: dict[str, dict[str, tuple[int, int]]]) -> dict[str, tuple[int, int]]:
        """What the mirror holds of this part now, as the copy keeps it."""
        found: dict[str, tuple[int, int]] = {}
        for rel in part.files:
            try:
                stat = nas.look(self.mirror / rel, os.stat, seconds=LIST_SECONDS, again=True)
            except FileNotFoundError:
                continue
            found[rel] = (int(stat.st_size), int(stat.st_mtime_ns))
        for folder in part.folders:
            if part.name == "archive":
                rows = nas.look(self.mirror / folder, _list_archive, seconds=LIST_SECONDS, again=True)
            else:
                rows = nas.look(self.mirror / folder, lambda p, skip=part.skip_dirs: _list_tree(p, skip),
                                seconds=LIST_SECONDS, again=True)
            for rel, size, mtime in rows:
                if rel in part.skip_files:
                    continue
                found[f"{folder}/{rel}"] = (int(size), int(mtime))
        if part.name == "index":
            kept = earlier.get("archive")
            if kept is None:
                kept = {rel: tuple(v) for rel, v in (self.record.get("files") or {}).items()
                        if rel.startswith("archive/market/")}
            stems = {(rel.split("/")[2], _stem(rel.rsplit("/", 1)[-1])) for rel in kept
                     if rel.split("/")[2] in INDEXED_KINDS}
            found = {rel: v for rel, v in found.items()
                     if len(rel.split("/")) >= 5 and (rel.split("/")[3], _stem(rel.rsplit("/", 1)[-1])) in stems}
        return found

    def _to_copy(self, part: CopyPart, wanted: dict[str, tuple[int, int]]) -> list[str]:
        files = self.record.get("files") or {}
        todo = [rel for rel, stat in wanted.items()
                if tuple(files.get(rel) or ()) != tuple(stat) or not (self.root / rel).is_file()]
        last = set(part.last)
        return sorted(todo, key=lambda rel: (rel in last, rel))

    def _copy_part(self, part: CopyPart, wanted: dict[str, tuple[int, int]], published_at: str,
                   filling: bool) -> tuple[int, int, int]:
        files = self.record.setdefault("files", {})
        held = dict(self.record.get("in_use") or {})
        copied = size = 0
        for handled, rel in enumerate(self._to_copy(part, wanted), start=1):
            if rel in part.last and held:
                continue                  # the manifest waits until every dataset beside it has landed
            try:
                landed = self._copy_one(rel, wanted[rel][0])
            except InUse as exc:
                was = held.get(rel) or {}
                held[rel] = {"since": was.get("since") or self.now().isoformat(),
                             "tries": int(was.get("tries") or 0) + 1, "reason": exc.reason}
                self.record["in_use"] = held
                self.log.info("local copy waiting for a file in use %s",
                              fields(file=rel, tries=held[rel]["tries"], note="every other part carries on"))
                continue
            held.pop(rel, None)
            self.record["in_use"] = held
            if landed:
                files[rel] = list(wanted[rel])
                copied += 1
                size += wanted[rel][0]
            if filling:
                fill = self.record.setdefault("fill", {})
                fill["done"] = int(fill.get("done") or 0) + 1
            elif self.record.get("catching_up"):
                caught = self.record["catching_up"]
                caught["done"] = int(caught.get("done") or 0) + 1
            if handled % SAVE_EVERY_FILES == 0 or time.monotonic() - self._saved_at >= SAVE_EVERY_SECONDS:
                self._save_quietly()
        pending = set(self.record.get("to_remove") or [])
        gone = [rel for rel in files if part.owns(rel) and rel not in wanted]
        if part.keeps:
            # A record this PC keeps: what left the mirror stays here, named in the part's record.
            kept = sorted(rel for rel in gone if (self.root / rel).is_file())
        else:
            kept = []
            for rel in gone:
                files.pop(rel, None)
                pending.add(rel)
        self.record["to_remove"] = sorted(pending)
        removed = self._remove_pending()
        waiting = [rel for rel in held if part.owns(rel)]
        said = {
            # A part with a file still in use keeps its old published time, so it is
            # looked at again next minute; everything else is already up to date.
            "published_at": published_at if not waiting else
            (self.record.get("parts", {}).get(part.name, {}) or {}).get("published_at"),
            "copied_at": self.now().isoformat(), "in_use": waiting,
            "files": len(wanted), "bytes": sum(stat[0] for stat in wanted.values())}
        if part.keeps:
            said["kept"] = kept
        self.record.setdefault("parts", {})[part.name] = said
        self._save_quietly()
        return copied, removed, size

    def _say_this_pc_is_here(self) -> None:
        """This PC's own row under the mirror, once a minute while anything of it runs (7.7)."""
        from .health import peer_beat

        try:
            peer_beat(self.settings, self.now(), read_mirror_at=self.now().isoformat())
        except Exception as exc:  # noqa: BLE001 - never why a refresh stops
            self.log.debug("the peer file was not written: %s", exc)

    def _take_his_changes_back(self) -> None:
        """What the recording PC has merged and published, back into this PC's files,
        record by record (block 3, section 5).  Once a minute, with the refresh."""
        from .viewer import merge_from_the_master

        try:
            merge_from_the_master(self.settings, log=self.log)
        except Exception as exc:  # noqa: BLE001 - never why a refresh stops
            self.log.warning("his files could not be taken back %s", fields(error=str(exc)))

    # -- what this PC changed ------------------------------------------------------

    def _publish_the_journal(self, published: Mapping[str, Any]) -> int:
        """This PC's journal to peers/<MACHINE>/changes.jsonl: the second and last thing a
        viewer writes under the mirror.  Lines the recording PC has merged are trimmed.

        Returns how many changes are still waiting to be merged.
        """
        from . import records
        from .publish import PEERS_DIRNAME

        path = records.journal_path(self.settings)
        machine = records.machine_now()
        merged = self._merged_seq(machine)
        if merged:
            records.trim_journal(self.settings, merged_seq=merged)
        if not path.is_file():
            return 0
        raw = path.read_bytes()
        if raw != self.record.get("journal_bytes_hint"):
            target = self.mirror / PEERS_DIRNAME / machine / records.JOURNAL_FILENAME

            def put(_: str) -> None:
                self._folder_in_the_mirror(target.parent)
                landing = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}{COPYING}")
                landing.write_bytes(raw)
                replace_patiently(landing, target, tries=4, seconds=2.0, log=self.log)

            nas.look(target.parent, put, seconds=LIST_SECONDS, again=True)
            self.record["journal_bytes_hint"] = len(raw)
        self.record["journal_seq"] = records.last_seq(path)
        self.record["journal_merged_seq"] = merged
        waiting = [line for line in records.read_journal(path, after=merged)]
        self.record["waiting"] = [{"seq": line.get("seq"), "changed_at": line.get("changed_at"),
                                   "kind": line.get("kind")}
                                  for line in waiting]
        return len(waiting)

    def _publish_the_track(self) -> int:
        """This PC's own track (block 16, section 6) to peers/<MACHINE>/positions/<day>.jsonl.

        The third and last thing a viewer writes under the mirror, beside its
        journal.  Not journal lines: a row a second would be 3,600 journal lines
        and 3,600 "merged from" log lines an hour.  The day files are appended
        instead, byte for byte: what the NAS copy holds is a prefix of this PC's
        file, so its size is where the next pass starts - a pass cut part-way
        through a line is finished by the next one - and only whole lines are
        sent.  Today and yesterday (UTC) are looked at; a day file the recorder
        has taken whole is removed from the NAS a week after its day.

        Returns how many rows were sent.
        """
        from . import records
        from .maps.own import TRACK_DIRNAME, own_folder
        from .publish import PEERS_DIRNAME

        machine = records.machine_now()
        folder = own_folder(self.settings.storage.state_directory, machine)
        if not folder.is_dir():
            return 0
        target_dir = self.mirror / PEERS_DIRNAME / machine / TRACK_DIRNAME
        sent = 0
        for day in sorted(folder.glob("????-??-??.jsonl"))[-2:]:
            target = target_dir / day.name

            def put(_: str, day: Path = day, target: Path = target) -> int:
                return self._append_what_is_new(day, target, "this PC's track")

            sent += int(nas.look(target_dir, put, seconds=LIST_SECONDS, again=True) or 0)
        self._forget_the_old_track(target_dir)
        self.record["track_sent"] = int(self.record.get("track_sent") or 0) + sent
        return sent

    def _publish_the_raw_drf(self) -> int:
        """What this PC's window heard of DRF, as it came (block 17, section 4c), to
        peers/<MACHINE>/drf/raw/<day>.log on the NAS - the track's road, appended
        byte for byte, whole lines only, a cut pass finished by the next.  Kept
        there for ever: nobody merges it and no screen reads it.

        Returns how many lines were sent."""
        from . import drf, records
        from .publish import PEERS_DIRNAME

        machine = records.machine_now()
        folder = drf.raw_folder(self.settings.storage.state_directory, machine)
        if not folder.is_dir():
            return 0
        target_dir = self.mirror / PEERS_DIRNAME / machine / drf.DIRNAME / drf.RAW_DIRNAME
        sent = 0
        for day in sorted(folder.glob("????-??-??.log"))[-2:]:
            target = target_dir / day.name

            def put(_: str, day: Path = day, target: Path = target) -> int:
                return self._append_what_is_new(day, target, "this PC's DRF raw file")

            sent += int(nas.look(target_dir, put, seconds=LIST_SECONDS, again=True) or 0)
        self.record["drf_raw_sent"] = int(self.record.get("drf_raw_sent") or 0) + sent
        return sent

    def _publish_the_karma(self) -> int:
        """The karma add-on's lines on this PC (block DR1, section 1) to
        peers/<MACHINE>/karma/<day>.jsonl on the NAS: the track's road - the same pass, the
        same prefix rule, whole lines only, a cut pass finished by the next.  Today and
        yesterday (the add-on's two newest day files) are looked at on every pass; an older
        day file is sent once, when this PC has not sent it whole yet (the days the add-on
        wrote before this Compass ran, at the install), and a day file the recorder has
        taken whole goes from the NAS a week after its day, as the track's does.

        The folder is found the way the add-on's README names it, under his Documents, or
        where ``karma.addon_directory`` says; one that is not there is said in the log once,
        never a crash.  Returns how many lines were sent."""
        from . import records
        from .karma.record import DIRNAME, NOT_FOUND, addon_folder, day_files
        from .publish import PEERS_DIRNAME

        folder, where = addon_folder(self.settings)
        if folder is None or not folder.is_dir():
            if where and self.record.get("karma_not_found") != where:
                self.log.info("%s", NOT_FOUND.format(where=where))
                self.record["karma_not_found"] = where
            return 0
        if self.record.pop("karma_not_found", None) is not None:
            self.log.info("the karma add-on's folder is there now: %s", folder)
        machine = records.machine_now()
        target_dir = self.mirror / PEERS_DIRNAME / machine / DIRNAME
        files = day_files(folder)
        whole = dict(self.record.get("karma_sent_whole") or {})
        newest = {path.name for path in files[-2:]}
        sent = 0
        for day in files:
            try:
                size = day.stat().st_size
            except OSError:
                continue
            if day.name not in newest and int(whole.get(day.name) or -1) == size:
                continue                           # an older day this PC has sent whole already
            target = target_dir / day.name

            def put(_: str, day: Path = day, target: Path = target) -> int:
                return self._append_what_is_new(day, target, "the karma add-on's file")

            sent += int(nas.look(target_dir, put, seconds=LIST_SECONDS, again=True) or 0)
            if day.name not in newest:
                whole[day.name] = size
        self.record["karma_sent_whole"] = {name: n for name, n in whole.items()
                                           if name in {path.name for path in files}}
        self._forget_the_old_karma(target_dir)
        self.record["karma_sent"] = int(self.record.get("karma_sent") or 0) + sent
        return sent

    def _publish_the_places(self) -> int:
        """The overlay's places file on this PC (overlay 3, section 6: "Compass: mark this place") to
        peers/<MACHINE>/places/places.jsonl on the NAS: the karma lines' road - the same pass, the same prefix
        rule, whole lines only, a cut pass finished by the next. Kept there for ever, nobody merges it (as the raw
        DRF file): the keeper on DEDICATED-PC keeps it in its archive. No file (no game here, no place marked yet):
        nothing. Returns how many lines were sent."""
        from . import records
        from .overlay_places import DIRNAME, places_file
        from .publish import PEERS_DIRNAME

        path, _ = places_file()
        if path is None or not path.is_file():
            return 0
        machine = records.machine_now()
        target_dir = self.mirror / PEERS_DIRNAME / machine / DIRNAME
        target = target_dir / path.name

        def put(_: str) -> int:
            return self._append_what_is_new(path, target, "the overlay's places file")

        sent = int(nas.look(target_dir, put, seconds=LIST_SECONDS, again=True) or 0)
        self.record["places_sent"] = int(self.record.get("places_sent") or 0) + sent
        return sent

    def _publish_the_markers(self) -> int:
        """His Blish HUD marker packs on this PC (block 44, section 2(b); the route facts' part 4.4: Blish's folders
        markers and gw2ei-markers) to peers/<MACHINE>/markers/<pack> on the NAS, WHOLE: a pack is an archive Blish's
        updater rewrites whole - new bytes everywhere, never new lines at the end - so it travels as the journal does,
        written beside and renamed in, with its own date.  Only a pack whose size or date moved since it was sent;
        ONE a pass (a pass a minute: the first send of his 18 packs, 168 MB, takes 18 passes; Tekkit's update is one).
        The keeper on DEDICATED-PC keeps every version; the refresh job's blish-packs source reads the newest.  No
        game here (no Blish folder): nothing.  Returns how many packs were sent (0 or 1).

        And the list of the packs Blish's folders hold, beside them (``packs-in-blish.json``, written when it changed):
        the PC that builds the network follows it - a pack he deletes from Blish leaves Compass's copy and the network
        (block 45, section 1(k); his 292's 11) - and such a pack is taken off the NAS here (the keeper keeps its
        versions)."""
        from . import records
        from .keeper import SLOWEST_BYTES_PER_SECOND
        from .publish import FILE_SECONDS, PEERS_DIRNAME
        from .routes import PACKS_LIST_FILENAME, is_a_pack
        from .routes.source import blish_folders

        folders = blish_folders()
        if not folders:
            return 0
        sent = dict(self.record.get("markers_sent") or {})
        waiting: list[tuple[Path, os.stat_result, list[int]]] = []
        names: set[str] = set()
        held: dict[str, list[int]] = {}
        for folder in folders:
            for path in sorted(folder.iterdir()):
                if not path.is_file() or not is_a_pack(path) or path.name in names:
                    continue
                names.add(path.name)
                stat = path.stat()
                held[path.name] = [stat.st_size, int(stat.st_mtime)]
                mark = [stat.st_size, stat.st_mtime_ns]
                if sent.get(path.name) != mark:
                    waiting.append((path, stat, mark))
        target_dir = self.mirror / PEERS_DIRNAME / records.machine_now() / MARKERS_DIRNAME
        if self.record.get("markers_listed") != held:
            listed = target_dir / PACKS_LIST_FILENAME

            def put_the_list(_: str) -> None:
                self._folder_in_the_mirror(target_dir)
                landing = listed.with_name(f"{listed.name}.{uuid.uuid4().hex[:8]}{COPYING}")
                landing.write_text(json.dumps({"what": "the packs Blish's folders hold on this PC (block 45, 1(k))",
                                               "machine": records.machine_now(),
                                               "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
                                               "packs": held}, indent=1), encoding="utf-8")
                replace_patiently(landing, listed, tries=4, seconds=2.0, log=self.log)

            def take_off_the_gone(_: str) -> list[str]:
                gone = sorted(path.name for path in target_dir.iterdir()
                              if path.is_file() and is_a_pack(path) and path.name not in held) \
                    if target_dir.is_dir() else []
                for name in gone:
                    (target_dir / name).unlink(missing_ok=True)
                return gone

            nas.look(target_dir, put_the_list, seconds=FILE_SECONDS, again=True)
            gone = list(nas.look(target_dir, take_off_the_gone, seconds=FILE_SECONDS, again=True) or [])
            for name in gone:
                sent.pop(name, None)
                self.log.info("a marker pack gone from Blish's folders taken off the NAS %s", fields(pack=name))
            self.record["markers_sent"] = sent
            self.record["markers_listed"] = held
        self.record["markers_waiting"] = len(waiting)
        if not waiting:
            return 0
        path, stat, mark = waiting[0]
        target = target_dir / path.name

        def put(_: str) -> None:
            self._folder_in_the_mirror(target_dir)
            landing = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}{COPYING}")
            # Read shared: Blish's updater may be replacing the pack this very moment, and a copy never holds it up.
            shared.copy_from(path, landing)
            os.utime(landing, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            replace_patiently(landing, target, tries=4, seconds=2.0, log=self.log)

        nas.look(target_dir, put, seconds=FILE_SECONDS + stat.st_size / SLOWEST_BYTES_PER_SECOND, again=True)
        sent[path.name] = mark
        self.record["markers_sent"] = sent
        self.record["markers_waiting"] = len(waiting) - 1
        self.log.info("a marker pack sent whole to the NAS %s", fields(pack=path.name, bytes=stat.st_size,
                                                                       waiting=len(waiting) - 1))
        return 1

    def _forget_the_old_karma(self, target_dir: Path) -> None:
        """A NAS karma day file older than a week that the recorder has taken whole goes."""
        taken = self.record.get("karma_merged") or {}
        cutoff = (self.now() - _dt.timedelta(days=TRACK_KEPT_DAYS)).strftime("%Y-%m-%d")

        def tidy(_: str) -> None:
            if not target_dir.is_dir():
                return
            for path in target_dir.glob("????-??-??.jsonl"):
                if path.stem < cutoff and int(taken.get(path.name) or 0) >= path.stat().st_size:
                    path.unlink()

        try:
            nas.look(target_dir, tidy, seconds=LIST_SECONDS, again=True)
        except OSError as exc:
            self.log.debug("the old karma lines could not be tidied %s", fields(error=str(exc)))

    def _folder_in_the_mirror(self, folder: Path) -> Path:
        """A folder under the mirror, made where missing - never the mirror folder itself (block 43, section 1(c)):
        nas.folder_under.  A folder outside the mirror is made as it always was."""
        try:
            parts = folder.relative_to(self.mirror).parts
        except ValueError:
            folder.mkdir(parents=True, exist_ok=True)
            return folder
        return nas.folder_under(self.mirror, *parts)

    def _append_what_is_new(self, day: Path, target: Path, what: str) -> int:
        """The source's new whole lines appended to its copy on the NAS, byte for byte.

        The copy is what was taken of the source, so it says where taking stands: its
        size, its first line and its last.  Followed by the one rule every follower of a
        growing file shares (block 31, section 4; THE list item 168): a source written
        anew is noticed by what it is, not by its size - it used to be read on from the
        copy's size, so a rewritten, larger source would have put its own tail on the
        NAS a second time - and none of its lines the copy holds is sent again."""
        from .follow import as_copied, follow, replaced_words

        self._folder_in_the_mirror(target.parent)
        _, taken = follow(day, as_copied(target))
        if taken.replaced and (taken.lines or not taken.matched):
            self.log.info("%s", replaced_words(f"{what} {day.name}", taken))
        if not taken.data:
            return 0
        with target.open("ab") as out:
            out.write(taken.data)                  # a cut line on the NAS is finished first
        return taken.data.count(b"\n")

    def _forget_the_old_track(self, target_dir: Path) -> None:
        """A NAS day file older than a week that the recorder has taken whole goes."""
        taken = self.record.get("track_merged") or {}
        cutoff = (self.now() - _dt.timedelta(days=TRACK_KEPT_DAYS)).strftime("%Y-%m-%d")

        def tidy(_: str) -> None:
            if not target_dir.is_dir():
                return
            for path in target_dir.glob("????-??-??.jsonl"):
                if path.stem < cutoff and int(taken.get(path.name) or 0) >= path.stat().st_size:
                    path.unlink()

        try:
            nas.look(target_dir, tidy, seconds=LIST_SECONDS, again=True)
        except OSError as exc:
            self.log.debug("the old track could not be tidied %s", fields(error=str(exc)))

    def _merged_seq(self, machine: str) -> int:
        """What the recording PC says it has merged of this PC's journal.

        ...and what it says it could NOT merge, and why: a change of a kind its
        Compass has never heard of waits there rather than being lost, and the
        band on this window says so in that PC's own words (block 9, section 1).
        """
        from .publish import PUBLISHED_FILENAME                      # noqa: F401 - the shape below

        try:
            said = nas.look(self.mirror / "owner" / "merged.json", shared.read_json, seconds=10, again=True)
        except (OSError, ValueError):
            return int(self.record.get("journal_merged_seq") or 0)
        row = (said.get("machines") or {}).get(machine) or {}
        self.record["waiting_there"] = dict(row.get("waiting") or {})
        # How much of each day of this PC's own track the recorder has taken
        # (block 16, section 6): what lets an old NAS day file go.
        self.record["track_merged"] = dict(row.get("track") or {})
        # ...and of each day of the karma add-on's lines (block DR1, section 1).
        self.record["karma_merged"] = dict(row.get("karma") or {})
        return int(row.get("seq") or 0)

    def _copy_one(self, rel: str, size: int) -> bool:
        """One file, whole: poured beside its name from the NAS, then renamed.  False when
        the mirror no longer has it (a snapshot the recorder's day moved on from)."""
        source = self.mirror / rel
        target = self.root / rel
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            landing = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}{COPYING}")
            handle = open(landing, "wb")                                    # noqa: SIM115 - closed below
        except OSError as exc:
            raise CannotWrite(rel, exc) from exc

        def pour(path: str) -> None:
            # Opened so that DEDICATED-PC's publisher can still rename over it while this
            # reads: a viewer's read made 33 of its saves retry in one night (7.3).
            with shared.open_shared(path) as incoming:
                while True:
                    chunk = incoming.read(1 << 20)
                    if not chunk:
                        return
                    try:
                        handle.write(chunk)
                    except OSError as exc:
                        raise CannotWrite(rel, exc) from exc

        try:
            try:
                nas.look(source, pour, seconds=max(LIST_SECONDS, size / SLOWEST_BYTES_PER_SECOND), again=True)
            finally:
                try:
                    handle.close()
                except OSError as exc:
                    raise CannotWrite(rel, exc) from exc
        except FileNotFoundError:
            _remove_quietly(landing)
            return False
        except (nas.NasNotAnswering, CannotWrite):
            _remove_quietly(landing)
            raise
        except OSError as exc:
            _remove_quietly(landing)
            self.log.info("local copy skipped %s", fields(file=rel, reason=why_not(exc)))
            return False
        try:
            replace_patiently(landing, target, tries=4, seconds=2.0, log=self.log)
        except PermissionError as exc:
            # A window on this PC has it open - the Mystic Crafting database is open for
            # as long as the window runs.  Everything else carries on; this is tried again.
            _remove_quietly(landing)
            raise InUse(rel, exc) from exc
        except OSError as exc:
            _remove_quietly(landing)
            raise CannotWrite(rel, exc) from exc
        return True

    def _remove_pending(self) -> int:
        """Files that left the mirror leave the copy; one in use is tried again next time."""
        left = []
        removed = 0
        for rel in self.record.get("to_remove") or []:
            try:
                (self.root / rel).unlink(missing_ok=True)
                removed += 1
            except OSError:
                left.append(rel)
        self.record["to_remove"] = left
        return removed

    def _missing_here(self, part: CopyPart) -> bool:
        return any(part.owns(rel) and not (self.root / rel).is_file() for rel in self.record.get("files") or {})

    def _remove_landings(self) -> None:
        """Copies a stopped program left part-way: never whole, never read."""
        if not self.root.is_dir():
            return
        for path in self.root.rglob(f"*{COPYING}"):
            _remove_quietly(path)

    def _land_published(self, raw: bytes) -> None:
        target = self.root / PUBLISHED_FILENAME
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            landing = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}{COPYING}")
            landing.write_bytes(raw)
            replace_patiently(landing, target, tries=4, seconds=2.0, log=self.log)
        except OSError as exc:
            raise CannotWrite(PUBLISHED_FILENAME, exc) from exc

    # -- the NAS ------------------------------------------------------------------------

    def _nas_down(self, exc: BaseException) -> None:
        if not self.record.get("nas_down_since"):
            self.record["nas_down_since"] = self.now().isoformat()
            self.log.warning("local copy waiting for the NAS %s", fields(
                reason=str(exc) or exc.__class__.__name__, note="the window works from the copy; tried each minute"))
        self._save_quietly()

    def _nas_up(self) -> None:
        if self.record.get("nas_down_since"):
            self.log.info("local copy: the NAS answers again %s", fields(since=self.record["nas_down_since"]))
        self.record["nas_down_since"] = None

    def _mirror_is_there(self) -> bool:
        """Whether the mirror's own folder exists - asked only when published.json was not found.  A share that does
        not answer is the NAS's words, not these: it counts as there."""
        try:
            return bool(nas.look(self.mirror, os.path.isdir, seconds=nas.LOOK_SECONDS, again=True))
        except OSError:
            return True


def _remove_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


# ------------------------------------------------------------ the keeper --

#: How long a day of this PC's own track stays on the NAS after the recorder took it.
TRACK_KEPT_DAYS = 7


class CopyKeeper:
    """Refreshes the copy once a minute in the background, when this program holds the lock.

    Every Compass program on a viewer starts one - the window, the health window - and
    whichever takes the lock first does the copying; the others read its record, and
    take over within a minute when it closes.
    """

    def __init__(self, settings: Any, *, log: Any = None, seconds: float = REFRESH_SECONDS) -> None:
        self.settings = settings
        self.log = log or get_logger("window")
        self.copy = LocalCopy(settings, log=self.log)
        self.seconds = seconds
        self.opened_at = _utc_now()
        self._lock: Any = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self.last: dict[str, Any] = {}

    @property
    def holds_the_lock(self) -> bool:
        return self._lock is not None

    def take_the_lock(self) -> bool:
        if self._lock is not None:
            return True
        from .market import InstanceLock, RecorderAlreadyRunning

        lock = InstanceLock(record_path(self.settings).with_name(LOCK_FILENAME))
        try:
            lock.acquire(note="local copy")
        except (RecorderAlreadyRunning, OSError):
            return False
        self._lock = lock
        return True

    def run_once(self) -> dict[str, Any]:
        if not self.take_the_lock():
            return {}
        self.last = self.copy.refresh()
        return self.last

    def start(self) -> None:
        if self._thread is not None:
            return

        def run() -> None:
            while not self._stop.is_set():
                try:
                    self.run_once()
                except Exception as exc:  # noqa: BLE001 - a copy is never why a window stops
                    self.log.warning("local copy refresh failed %s", fields(error=f"{exc.__class__.__name__}: {exc}"),
                                     exc_info=True)
                self._wake.wait(self.seconds)
                self._wake.clear()

        self._thread = threading.Thread(target=run, name="compass-local-copy", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        self._wake.set()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
        if self._lock is not None:
            self._lock.release()
            self._lock = None


__all__ = ["LocalCopy", "CopyKeeper", "CopyPart", "CopyRefused", "CannotWrite", "PARTS", "LOAD_PARTS",
           "waiting_words", "WAITING_SECONDS", "HIS_OWN_KINDS", "his_edits_waiting",
           "KEEP_SNAPSHOTS", "reads_copy", "copy_root", "read_record", "copy_ready", "copy_time", "copy_bytes",
           "band_words", "nas_down_words", "no_copy_words", "health_words", "REFRESH_SECONDS", "MARKERS_DIRNAME"]
