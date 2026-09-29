"""What the owner makes, record by record: an id, when it changed, and on which PC.

Step 6, block 3.  Until now each of his files was saved whole: the program read it,
changed something in memory, and wrote the lot back.  With two PCs that cannot work -
whoever saves last wipes the other's change - and even on one PC the window and the
recorder now write the same files.

So every record in the files below carries three fields:

* ``id`` - a random id, given once and never changed;
* ``changed_at`` - UTC, when its content last changed;
* ``changed_on`` - the machine that changed it, upper case.

A record he removes is not deleted: it becomes a tombstone ``{id, removed_at,
removed_on}`` under ``removed`` in the same file, so the other PC removes it too
instead of putting it back.  A tombstone is dropped once both PCs have seen it and
30 days have passed.

And every write is **lock, read, merge, write**:

1. take the file's lock (a lock file beside it, held only for the write);
2. read the file as it is on disk now;
3. merge the records the program wants to write into it, record by record - the
   newer ``changed_at`` wins; equal stamps, the record from the recording PC wins;
   a tombstone newer than the record removes it;
4. write beside and rename, then release the lock.

Nothing writes a whole in-memory copy over one of these files any more.

Inside a project, the picks, the pinned steps and the steps he ticked off are
records of their own: each key of those maps carries its own stamp under
``stamps``, so a pick made on one PC and a priority changed on the other both
survive.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from gw2api.storage import replace_patiently, write_json_atomically

#: How long a tombstone stays after both PCs have seen it.
TOMBSTONE_DAYS = 30
#: Where tombstones live inside the file.
REMOVED = "removed"
#: The per-key stamps inside a record (a project's picks, pins and ticks).
STAMPS = "stamps"
#: The copy kept once, the first time a file is given ids.
BEFORE_IDS = ".before-ids"


class UnknownKind(Exception):
    """A change naming a record file this version of Compass has never heard of.

    Not the same thing as a change that is broken.  A broken line is broken for
    ever and is skipped; this one is a change the OTHER PC understands and this
    one does not - a newer Compass over there - and it will apply perfectly well
    once this PC is on that version too.  So it is never skipped: the merge
    stops at it and waits, and the lines behind it wait with it (block 9,
    section 1).

    On 18 September at 18:22 two trails went the other way: the recorder on the
    morning's code met them, said "names a file this version does not know",
    moved its cursor past them, and they were never read again - the owner had
    to change both trails by hand to send them a second time.
    """

    def __init__(self, kind: str, file: str = "", machine: str = "") -> None:
        self.kind = kind
        self.file = file or kind
        self.machine = machine
        super().__init__(f"{self.file} is a record file this version of Compass does not know")


@dataclass(frozen=True)
class RecordFile:
    """One of his files: where it lives, and where its records are inside it."""

    kind: str
    #: Under the state directory.
    parts: tuple[str, ...]
    #: The keys holding lists of records; ``()`` for a file that is a map of records.
    lists: tuple[str, ...] = ()
    #: A file whose whole content is ``{id: record}`` (holdbacks).
    as_map: bool = False
    #: How a record is known when it carries no id of its own yet.
    named_by: Callable[[Mapping[str, Any]], str] = lambda row: str(row.get("id") or "")
    #: Maps inside a record whose keys are records in their own right.
    inner: tuple[str, ...] = ()
    #: A file of one record per line, appended and never rewritten (his recipes).
    jsonl: bool = False
    #: What the file is called in a sentence.
    what: str = ""
    #: A line file that grows all day (the drops Compass hears, block 17, section
    #: 5): a line already there is told by an index kept in memory, rebuilt only
    #: when another program wrote to the file, never by reading it all again.
    fast: bool = False

    def path(self, state_dir: str | os.PathLike[str]) -> Path:
        return Path(state_dir).joinpath(*self.parts)


KINDS: dict[str, RecordFile] = {
    "projects": RecordFile("projects", ("projects", "projects.json"), ("projects",),
                           named_by=lambda row: f"name:{str(row.get('name') or '').lower()}",
                           inner=("pinned", "said_done", "chosen"), what="your projects"),
    "earned": RecordFile("earned", ("projects", "earned-by-playing.json"), ("rows",),
                         named_by=lambda row: f"item:{str(row.get('item') or '').lower()}",
                         what="what you earn by playing"),
    "mine": RecordFile("mine", ("command-center", "mine.json"), ("pins", "activities"), what="your own list"),
    "watch": RecordFile("watch", ("market", "watch.json"), ("watching",), what="your watch list"),
    "holdbacks": RecordFile("holdbacks", ("ledger", "holdbacks.json"), as_map=True, what="what you hold back"),
    "alerts": RecordFile("alerts", ("alerts", "alerts.json"), ("rules",),
                         named_by=lambda row: f"rule:{row.get('number')}", what="your alerts"),
    "questions": RecordFile("questions", ("recipes", "seen-questions.json"), ("questions",),
                            what="the forge questions you answered"),
    # One line per record, appended and never rewritten: a recipe he told Compass, a
    # forge Compass matched to a recipe already on record, and what he decided when
    # somebody else's recipe disagreed with his.  The file travels line by line
    # (block 4, section 1.1): a viewer journals each new line, and the merge on the
    # recording PC appends the lines it has not got - union by id, nothing rewritten.
    "recipes": RecordFile("recipes", ("recipes", "you-told-me.jsonl"), ("lines",), jsonl=True,
                          named_by=lambda row: _name_a_recipe_line(row),
                          what="the recipes you told Compass"),
    # A line he drew on one map or recorded by walking it (block 8, section 1).
    # Before it has an id it is known by its map and its name, so the same trail
    # saved on two PCs in the same minute stays one trail.
    "trails": RecordFile("trails", ("trails", "trails.json"), ("trails",),
                         named_by=lambda row: f"trail:{row.get('map_id')}:"
                                              f"{str(row.get('name') or '').lower()}",
                         what="your trails"),
    # The gem store things he starred (block 13, section 5): one record per
    # thing, its id made from the thing's key, a star taken off kept as "off"
    # rather than removed, so the latest press on either PC wins.
    "stars": RecordFile("stars", ("market", "gemstore-stars.json"), ("stars",),
                        named_by=lambda row: f"star:{row.get('key')}",
                        what="the gem store things you watch"),
    # The game opening, closing and changing character on the PC he plays on
    # (block 16, section 6): one line per moment, written at the source by the
    # window there (compass.maps.own) and never by the recorder, appended and
    # never rewritten, travelling line by line as his recipes do.
    "game-sessions": RecordFile("game-sessions", ("positions", "game-sessions.jsonl"), ("lines",), jsonl=True,
                                named_by=lambda row: f"{row.get('kind')}:{row.get('machine')}:{row.get('at')}",
                                what="the game's sessions on each PC"),
    # Every drop DRF told Compass (block 17, section 5): one line per data message
    # per PC that heard it, written by that PC's own listener and never by
    # another, appended and never rewritten, travelling line by line as the
    # game sessions do.  A line is known by the hearing's own key - the
    # connection and its frame, the way Black Box keys its live rows - so two
    # identical drops in one second are two lines, as they are two drops.
    "drops": RecordFile("drops", ("drops", "drops.jsonl"), ("lines",), jsonl=True, fast=True,
                        named_by=lambda row: f"drop:{row.get('key')}",
                        what="the drops Compass heard"),
}


def _name_a_recipe_line(row: Mapping[str, Any]) -> str:
    """What names one line of his recipes file before it has an id.

    A recipe is the same recipe when it makes the same thing, in the same place,
    from the same ingredients, said the same way, at the same moment - the moment
    included, because two forges of one recipe are two things that happened.
    """
    kind = str(row.get("kind") or "")
    if kind == "recipe":
        inputs = ",".join(f"{i.get('item_id')}x{i.get('quantity')}"
                          for i in row.get("inputs") or () if isinstance(i, Mapping))
        when = str(row.get("seen_at") or row.get("recorded_at") or "")
        return f"recipe:{row.get('output_item_id')}:{row.get('where')}:{row.get('source')}:{inputs}:{when}"
    return f"{kind}:{row.get('output_item_id')}:{row.get('at')}"
#: The files a viewer and DEDICATED-PC keep in step, in a stable order.
KIND_NAMES = tuple(KINDS)


@dataclass(frozen=True)
class DayRecord:
    """A record kind kept as one file a day under the state directory, whose lines never
    travel by the journal: they come home by the peers road - appended byte for byte on
    the PC that writes them to ``peers/<MACHINE>/<folder>/<day>.jsonl`` on the NAS
    (compass.local_copy), folded into the master here by the recorder's merge
    (compass.peers), and carried to every PC by the mirror (compass.publish)."""

    kind: str
    #: Under the state directory; the day files sit in it, ``<day>.jsonl``.
    folder: tuple[str, ...]
    #: What the record is called in a sentence.
    what: str = ""

    def path(self, state_dir: str | os.PathLike[str], day: str) -> Path:
        return Path(state_dir).joinpath(*self.folder) / f"{day}.jsonl"


#: The record kinds kept one file a day and carried by the peers road (block DR1,
#: section 1): the karma add-on's lines from the PC he plays on - every line as the add-on
#: wrote it, marked with the PC and the time the merge took it - and the kills of ArcDPS's
#: saved logs, imported once (compass.karma).
DAY_KINDS: dict[str, DayRecord] = {
    "karma": DayRecord("karma", ("karma",), what="the karma record: the karma add-on's lines and the "
                                                  "kills of ArcDPS's saved logs"),
}


def kind_of(path: str | os.PathLike[str]) -> str | None:
    """Which of his files this is, by its folder and name."""
    said = Path(path)
    for kind, described in KINDS.items():
        if said.name == described.parts[-1] and said.parent.name == described.parts[0]:
            return kind
    return None


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _now() -> _dt.datetime:
    from gw2api.clock import utc_now

    return utc_now()


def machine_now() -> str:
    from .processes import machine_name

    return machine_name().upper()


def master_machine(settings: Any = None) -> str:
    """The PC whose record wins a tie: the one that records and publishes."""
    if settings is not None:
        try:
            from .viewer import is_viewer, source_machine

            if is_viewer(settings):
                return source_machine(settings)
        except Exception:                          # noqa: BLE001 - a tie rule never raises
            pass
    return machine_now()


def _at(stamp: Any) -> _dt.datetime | None:
    try:
        return _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _newer(mine: Any, theirs: Any) -> int:
    """1 when mine is newer, -1 when theirs is, 0 when they are the same moment."""
    a, b = _at(mine), _at(theirs)
    if a is None and b is None:
        return 0
    if a is None:
        return -1
    if b is None:
        return 1
    return 0 if a == b else (1 if a > b else -1)


# ------------------------------------------------------------ the records --

def records_in(payload: Any, kind: str) -> dict[str, dict[str, Any]]:
    """Every record in one file's content, by its id (or by what names it)."""
    described = KINDS[kind]
    found: dict[str, dict[str, Any]] = {}
    if described.as_map:
        for key, value in (payload or {}).items():
            if key in ("what", "written_at", REMOVED) or not isinstance(value, Mapping):
                continue
            found[str(key)] = dict(value)
        return found
    for name in described.lists:
        for row in (payload or {}).get(name) or ():
            if not isinstance(row, Mapping):
                continue
            row = dict(row)
            row.setdefault("__list__", name)
            found[record_key(row, kind)] = row
    return found


def record_key(row: Mapping[str, Any], kind: str) -> str:
    """How a record is matched with the same record in another copy of the file."""
    said = str(row.get("id") or "")
    if said:
        return said
    return KINDS[kind].named_by(row)


def tombstones_in(payload: Any) -> dict[str, dict[str, Any]]:
    found = {}
    for row in (payload or {}).get(REMOVED) or ():
        if isinstance(row, Mapping) and row.get("id"):
            found[str(row["id"])] = dict(row)
    return found


def _content(row: Mapping[str, Any], kind: str) -> dict[str, Any]:
    """What a record says, without its stamps - so an unchanged record keeps its time."""
    skip = {"id", "changed_at", "changed_on", STAMPS, "__list__"}
    return {k: v for k, v in row.items() if k not in skip}


def _inner_key(name: str, key: str) -> str:
    return f"{name}.{key}"


def stamp_record(mine: dict[str, Any], theirs: Mapping[str, Any] | None, kind: str, *,
                 now: _dt.datetime, machine: str, first_stamp: str = "") -> dict[str, Any]:
    """One record on its way to disk: its id, and a new time only where it changed."""
    described = KINDS[kind]
    row = dict(mine)
    row["id"] = str(theirs.get("id") if theirs and theirs.get("id") else (row.get("id") or new_id()))
    was = dict(theirs or {})
    stamps = dict(was.get(STAMPS) or {})
    # The maps inside a record are records of their own: each key keeps its own time.
    for name in described.inner:
        before = (was.get(name) or {}) if isinstance(was.get(name), Mapping) else {}
        after = (row.get(name) or {}) if isinstance(row.get(name), Mapping) else {}
        for key in set(before) | set(after):
            stamp = dict(stamps.get(_inner_key(name, key)) or {})
            there, here = key in before, key in after
            if here and (not there or before.get(key) != after.get(key)):
                stamps[_inner_key(name, key)] = {"at": now.isoformat(), "on": machine}
            elif there and not here:
                stamps[_inner_key(name, key)] = {"at": now.isoformat(), "on": machine, "gone": True}
            elif stamp:
                stamps[_inner_key(name, key)] = stamp
            else:
                stamps[_inner_key(name, key)] = {"at": str(was.get("changed_at") or now.isoformat()),
                                                 "on": str(was.get("changed_on") or machine)}
    if stamps:
        row[STAMPS] = stamps
    outside = _content(row, kind)
    for name in described.inner:
        outside.pop(name, None)
    before_outside = _content(was, kind)
    for name in described.inner:
        before_outside.pop(name, None)
    if not theirs or outside != before_outside:
        row["changed_at"] = now.isoformat()
        row["changed_on"] = machine
    else:
        # A record that was already in the file and has not changed: its old stamp, or -
        # the first time a file is given stamps at all - when the file itself was last
        # written.  Never "now": a change the other PC made since would lose to it.
        row["changed_at"] = str(was.get("changed_at") or first_stamp or now.isoformat())
        row["changed_on"] = str(was.get("changed_on") or machine)
    return row


def merge_record(mine: Mapping[str, Any], theirs: Mapping[str, Any], kind: str, *,
                 master: str) -> dict[str, Any]:
    """Two versions of one record: the newer wins, and the maps inside merge key by key."""
    described = KINDS[kind]
    side = _newer(mine.get("changed_at"), theirs.get("changed_at"))
    if side == 0:
        # The same second on both PCs: the recording PC's version wins (decided).
        side = 1 if str(mine.get("changed_on") or "").upper() == master.upper() else (
            -1 if str(theirs.get("changed_on") or "").upper() == master.upper() else 1)
    winner, loser = (dict(mine), dict(theirs)) if side >= 0 else (dict(theirs), dict(mine))
    if not described.inner:
        return winner
    stamps = dict(loser.get(STAMPS) or {})
    stamps.update({})                                  # the winner's own stamps go in below
    merged = dict(winner)
    for name in described.inner:
        keys: dict[str, Any] = {}
        marks: dict[str, Any] = {}
        for side_row in (loser, winner):
            row_stamps = dict(side_row.get(STAMPS) or {})
            values = side_row.get(name) or {}
            values = values if isinstance(values, Mapping) else {}
            for key in set(values) | {k.split(".", 1)[1] for k in row_stamps if k.startswith(f"{name}.")}:
                stamp = row_stamps.get(_inner_key(name, key)) or {"at": side_row.get("changed_at"),
                                                                  "on": side_row.get("changed_on")}
                known = marks.get(key)
                if known is None or _newer(stamp.get("at"), known.get("at")) > 0 or (
                        _newer(stamp.get("at"), known.get("at")) == 0
                        and str(stamp.get("on") or "").upper() == master.upper()):
                    marks[key] = stamp
                    if stamp.get("gone"):
                        keys.pop(key, None)
                    elif key in values:
                        keys[key] = values[key]
        merged[name] = keys
        for key, stamp in marks.items():
            stamps[_inner_key(name, key)] = stamp
    if stamps:
        merged[STAMPS] = stamps
    return merged


# --------------------------------------------------------------- the lock --

class FileLock:
    """One writer at a time for one file, on this PC.

    A lock file beside it, held for the write only.  The OS drops it however the
    program ends, so a stopped window never leaves a file locked.
    """

    def __init__(self, path: str | os.PathLike[str], *, seconds: float = 20.0) -> None:
        self.path = Path(str(path) + ".lock")
        self.seconds = seconds
        self._handle: Any = None

    def __enter__(self) -> "FileLock":
        import time

        self.path.parent.mkdir(parents=True, exist_ok=True)
        ends = time.monotonic() + self.seconds
        while True:
            handle = self.path.open("a+", encoding="utf-8")
            try:
                _take(handle)
                self._handle = handle
                return self
            except OSError:
                handle.close()
                if time.monotonic() >= ends:
                    raise TimeoutError(f"{self.path.name} is held by another program") from None
                time.sleep(0.05)

    def __exit__(self, *_: Any) -> None:
        if self._handle is None:
            return
        try:
            _drop(self._handle)
        finally:
            self._handle.close()
            self._handle = None


def _take(handle: Any) -> None:
    try:
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except ImportError:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _drop(handle: Any) -> None:
    try:
        try:
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except ImportError:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


# ------------------------------------------------- what this program loaded --

#: The settings the program that loaded this module runs on, so a save on a viewer
#: can write its journal without every store having to carry them.
_SETTINGS: Any = None


def use(settings: Any) -> None:
    """Told once by each program (the window, the recorder, the CLI) at its start."""
    global _SETTINGS
    _SETTINGS = settings


def settings_here() -> Any:
    return _SETTINGS


_LOADED: dict[str, set[str]] = {}
_LOADED_LOCK = threading.Lock()


def note_loaded(path: str | os.PathLike[str], payload: Any, kind: str | None = None) -> set[str]:
    """What a program found in the file when it read it, so a save can tell a record
    he removed from one another program added while he was looking.

    The set comes back for the reader to keep and hand to its own save: two readers of
    the same file in one program each removed what the other had just added when the
    last read was all that was remembered.
    """
    kind = kind or kind_of(path)
    if kind is None:
        return set()
    found = set(records_in(payload, kind))
    with _LOADED_LOCK:
        _LOADED[str(Path(path))] = set(found)
    return found


def loaded_keys(path: str | os.PathLike[str]) -> set[str] | None:
    with _LOADED_LOCK:
        found = _LOADED.get(str(Path(path)))
    return set(found) if found is not None else None


# --------------------------------------------------------------- the write --

@dataclass
class Merged:
    """What one save did."""

    path: Path
    payload: dict[str, Any]
    #: Records this save changed or added, as they were written.
    changed: list[dict[str, Any]] = field(default_factory=list)
    #: Records this save removed, as tombstones.
    removed: list[dict[str, Any]] = field(default_factory=list)
    #: Records another program had written since this one read the file.
    kept: list[str] = field(default_factory=list)
    gave_ids: bool = False

    @property
    def lines(self) -> list[str]:
        return [f"{'removed' if row.get('removed_at') else 'changed'} {row.get('id')}"
                for row in self.changed + self.removed]


def read_payload(path: str | os.PathLike[str], kind: str | None = None) -> dict[str, Any]:
    """The file as it is on disk, or its newest whole copy; never an empty file for one
    that did not read (compass.wholefile)."""
    from .wholefile import read_whole

    kind = kind or kind_of(path)
    if kind and KINDS[kind].jsonl:
        return read_lines(path)
    read = read_whole(path, what=KINDS[kind].what if kind else "")
    if read.missing or read.data is None:
        return {}
    return dict(read.data) if isinstance(read.data, Mapping) else {}


def payload_of(text: str, kind: str) -> dict[str, Any]:
    """One of his files as it arrived over the network, whichever shape it has."""
    if KINDS[kind].jsonl:
        return lines_in(text)
    found = json.loads(text)
    return dict(found) if isinstance(found, Mapping) else {}


def lines_in(text: str) -> dict[str, Any]:
    """A one-line-per-record file's content as a payload: its heading, then its records."""
    what, lines = "", []
    for said in text.splitlines():
        said = said.strip()
        if not said:
            continue
        try:
            row = json.loads(said)
        except ValueError:
            continue
        if not isinstance(row, Mapping):
            continue
        if set(row) == {"what"}:
            what = str(row["what"])
            continue
        lines.append(dict(row))
    return {"what": what, "lines": lines}


def read_lines(path: str | os.PathLike[str]) -> dict[str, Any]:
    """A one-line-per-record file as a payload: its heading, then its records.

    A line nobody can read is left out rather than stopping the read: the file is
    appended to while it is being read, so the last line can be half-written.
    """
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    return lines_in(text)


def append_records(path: str | os.PathLike[str], rows: Iterable[Mapping[str, Any]], *,
                   kind: str | None = None, settings: Any = None, log: Any = None,
                   now: Callable[[], _dt.datetime] | None = None, machine: str | None = None,
                   journal: bool = True, heading: str = "") -> Merged:
    """Add lines to an append-only record file: nothing in it is ever rewritten.

    A line this file already has - by its id, or by what names it when it has none -
    is not added again, so the same line arriving twice from the other PC is one line
    here.  This is the whole of the merge for such a file: union by id.
    """
    path = Path(path)
    kind = kind or kind_of(path)
    if kind is None or not KINDS[kind].jsonl:
        raise ValueError(f"{path.name} is not one of the owner's line-by-line record files")
    described = KINDS[kind]
    settings = settings if settings is not None else _SETTINGS
    machine = machine or machine_now()
    at = (now or _now)()                   # read here, never a default fixed when this module loaded
    result = Merged(path=path, payload={})
    if described.fast:
        return _append_fast(path, rows, kind, described, result, settings=settings, log=log, at=at,
                            machine=machine, journal=journal, heading=heading)
    with FileLock(path):
        disk = read_payload(path, kind)
        there = records_in(disk, kind)
        named = {described.named_by(row) for row in there.values()}
        add: list[dict[str, Any]] = []
        for row in rows:
            row = {k: v for k, v in dict(row).items() if k != "__list__"}
            if str(row.get("id") or "") in there or described.named_by(row) in named:
                continue                                  # this file already has this line
            row.setdefault("id", new_id())
            row.setdefault("changed_at", at.isoformat())
            row.setdefault("changed_on", machine)
            add.append(row)
            named.add(described.named_by(row))
        if add:
            _append_lines(path, add, heading or described.what)
            result.changed.extend(add)
            if journal:
                _journal(settings, kind, path, result, at, machine, log=log)
        result.payload = {"what": disk.get("what") or heading,
                          "lines": [dict(row) for row in there.values()] + add}
    note_loaded(path, result.payload, kind)
    if log is not None and add:
        log.debug("%s: %d line(s) added", path.name, len(add))
    return result


#: For a fast line file: (size, mtime) when last seen, and the ids and names in it.
_FAST_KNOWN: dict[str, tuple[tuple[int, int], set[str], set[str]]] = {}
_FAST_LOCK = threading.Lock()


def _fast_index(path: Path, described: "RecordFile") -> tuple[set[str], set[str]]:
    """The ids and names already in a fast line file: from memory while nothing
    else has written to it, else read once and kept."""
    try:
        stat = path.stat()
        stamp = (stat.st_size, stat.st_mtime_ns)
    except OSError:
        stamp = (0, 0)
    with _FAST_LOCK:
        kept = _FAST_KNOWN.get(str(path))
        if kept is not None and kept[0] == stamp:
            return kept[1], kept[2]
    ids: set[str] = set()
    names: set[str] = set()
    if stamp[0]:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or "what" in row and len(row) == 1:
                    continue
                if row.get("id"):
                    ids.add(str(row["id"]))
                names.add(described.named_by(row))
    with _FAST_LOCK:
        _FAST_KNOWN[str(path)] = (stamp, ids, names)
    return ids, names


def _append_fast(path: Path, rows: Iterable[Mapping[str, Any]], kind: str, described: "RecordFile",
                 result: "Merged", *, settings: Any, log: Any, at: _dt.datetime, machine: str,
                 journal: bool, heading: str) -> "Merged":
    """append_records for a file that grows all day: the same rule - union by id,
    nothing rewritten, a viewer's lines journalled - without reading the file again
    on every line (block 17, section 5)."""
    with FileLock(path):
        ids, names = _fast_index(path, described)
        add: list[dict[str, Any]] = []
        for row in rows:
            row = {k: v for k, v in dict(row).items() if k != "__list__"}
            name = described.named_by(row)
            if str(row.get("id") or "") in ids or name in names:
                continue
            row.setdefault("id", new_id())
            row.setdefault("changed_at", at.isoformat())
            row.setdefault("changed_on", machine)
            add.append(row)
            ids.add(str(row["id"]))
            names.add(name)
        if add:
            _append_lines(path, add, heading or described.what)
            result.changed.extend(add)
            if journal:
                _journal(settings, kind, path, result, at, machine, log=log)
        try:
            stat = path.stat()
            with _FAST_LOCK:
                _FAST_KNOWN[str(path)] = ((stat.st_size, stat.st_mtime_ns), ids, names)
        except OSError:
            pass
        result.payload = {"what": heading or described.what, "lines": list(add)}
    if log is not None and add:
        log.debug("%s: %d line(s) added", path.name, len(add))
    return result


def _append_lines(path: Path, rows: Iterable[Mapping[str, Any]], heading: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    first = not path.is_file() or not path.stat().st_size
    with path.open("a", encoding="utf-8") as out:
        if first and heading:
            out.write(json.dumps({"what": heading}) + "\n")
        for row in rows:
            out.write(json.dumps(row, default=str) + "\n")
        out.flush()
        os.fsync(out.fileno())


def save_merged(path: str | os.PathLike[str], payload: Mapping[str, Any], *, kind: str | None = None,
                settings: Any = None, log: Any = None, now: Callable[[], _dt.datetime] | None = None,
                machine: str | None = None, journal: bool = True,
                before: Iterable[str] | None = None) -> Merged:
    """Lock, read, merge, write - the one way any of his files is written."""
    path = Path(path)
    kind = kind or kind_of(path)
    if kind is None:
        raise ValueError(f"{path.name} is not one of the owner's record files")
    described = KINDS[kind]
    settings = settings if settings is not None else _SETTINGS
    machine = machine or machine_now()
    master = master_machine(settings)
    at = (now or _now)()                   # read here, never a default fixed when this module loaded
    with FileLock(path):
        disk = read_payload(path, kind)
        theirs = records_in(disk, kind)
        stones = tombstones_in(disk)
        mine = records_in(payload, kind)
        knew = set(before) if before is not None else loaded_keys(path)
        # A program hands back records without the ids its store does not carry, so a
        # record is matched by its id where it has one and by its name where it has not.
        by_name = {} if described.as_map else {
            described.named_by(row): key for key, row in theirs.items()}

        merged: dict[str, dict[str, Any]] = {}
        matched: set[str] = set()
        result = Merged(path=path, payload={}, gave_ids=any(_unstamped(row) for row in theirs.values()))
        for key, row in mine.items():
            here = key if key in theirs else by_name.get(described.named_by(row), "")
            keeper = theirs.get(here)
            stamped = stamp_record(row, keeper, kind, now=at, machine=machine,
                                   first_stamp=str(disk.get("written_at") or ""))
            if keeper is not None:
                stamped = merge_record(stamped, keeper, kind, master=master)
                matched.add(here)
            merged[here or key] = stamped
            if keeper is None or _content(stamped, kind) != _content(keeper, kind):
                result.changed.append(stamped)
        gone = sorted((knew - matched) & set(theirs)) if knew is not None else []
        for key, row in theirs.items():
            if key in merged or key in gone:
                continue
            merged[key] = dict(row)                      # another program's record: kept as it is
            if knew is not None and key not in knew:
                result.kept.append(str(row.get("id") or key))
        for key in gone:
            row = theirs[key]
            stone = {"id": str(row.get("id") or key), "removed_at": at.isoformat(), "removed_on": machine}
            stones[stone["id"]] = stone
            result.removed.append(stone)
        merged = {key: row for key, row in merged.items()
                  if not _removed_by(stones.get(str(row.get("id") or key)), row)}
        stones = _keep_tombstones(stones, at)
        result.payload = _payload_from(payload, disk, merged, stones, kind, at)
        if result.gave_ids:
            _keep_before_ids(path, log)
        if journal:
            _journal(settings, kind, path, result, at, machine, log=log)
        # The same rule as apply_line: a save that would change nothing leaves the
        # file - and its time - alone (block 7, section 6).
        if _would_change(result.payload, disk, kind):
            _write(path, result.payload, described, log)
        else:
            result.payload = dict(disk)
    note_loaded(path, result.payload, kind)
    if log is not None and (result.changed or result.removed):
        log.debug("%s: %d changed, %d removed", path.name, len(result.changed), len(result.removed))
    return result


def _removed_by(stone: Mapping[str, Any] | None, row: Mapping[str, Any]) -> bool:
    return bool(stone) and _newer(stone.get("removed_at"), row.get("changed_at")) > 0


def _keep_tombstones(stones: Mapping[str, Mapping[str, Any]], at: _dt.datetime) -> dict[str, dict[str, Any]]:
    keep = {}
    for key, stone in stones.items():
        when = _at(stone.get("removed_at"))
        if when is None or (at - when).days < TOMBSTONE_DAYS:
            keep[key] = dict(stone)
    return keep


def _payload_from(payload: Mapping[str, Any], disk: Mapping[str, Any], merged: Mapping[str, dict[str, Any]],
                  stones: Mapping[str, dict[str, Any]], kind: str, at: _dt.datetime) -> dict[str, Any]:
    described = KINDS[kind]
    out: dict[str, Any] = {}
    if described.as_map:
        out = {key: {k: v for k, v in row.items() if k != "__list__"} for key, row in merged.items()}
    else:
        out = {k: v for k, v in payload.items() if k not in described.lists and k != REMOVED}
        for name in described.lists:
            rows = [row for row in merged.values() if str(row.get("__list__") or described.lists[0]) == name]
            out[name] = [{k: v for k, v in row.items() if k != "__list__"} for row in rows]
    out["written_at"] = at.isoformat()
    if not described.as_map and "what" not in out:
        out["what"] = disk.get("what") or described.what
    if stones:
        out[REMOVED] = sorted(stones.values(), key=lambda row: str(row.get("id")))
    return out


def _as_written(said: Mapping[str, Any], kind: str) -> tuple[Any, ...]:
    """Everything in one of his files that a reader can see, without its time.

    ``written_at`` moves on every write by design, so a comparison of whole
    payloads always differs.  Everything else is compared - every record whole,
    its id and its stamps included, every tombstone, and whatever else the file
    carries - so "would this write change anything" has an honest answer
    (block 7, section 6).
    """
    described = KINDS[kind]
    records = {key: {k: v for k, v in row.items() if k != "__list__"}
               for key, row in records_in(said, kind).items()}
    stones = {key: dict(row) for key, row in tombstones_in(said).items()}
    rest = ({} if described.as_map else
            {k: v for k, v in said.items()
             if k not in described.lists and k not in (REMOVED, "written_at")})
    return records, stones, rest


def _would_change(payload: Mapping[str, Any], disk: Mapping[str, Any], kind: str) -> bool:
    """Whether writing this payload would change what the file says."""
    if not disk:
        return True
    return _as_written(payload, kind) != _as_written(disk, kind)


def _write(path: Path, payload: Mapping[str, Any], described: RecordFile, log: Any) -> None:
    from .wholefile import save_whole

    path.parent.mkdir(parents=True, exist_ok=True)
    save_whole(path, payload, log=log)


def _keep_before_ids(path: Path, log: Any) -> None:
    """One copy of the file as it was before it had ids, kept once."""
    kept = Path(str(path) + BEFORE_IDS)
    if kept.exists() or not path.is_file():
        return
    try:
        kept.write_bytes(path.read_bytes())
        if log is not None:
            log.info("%s: a copy from before it had ids is kept as %s", path.name, kept.name)
    except OSError:
        pass


# ------------------------------------------------------------- the journal --

JOURNAL_DIRNAME = "journal"
JOURNAL_FILENAME = "changes.jsonl"
#: The last seq this PC gave out, kept beside the journal: after lines the other PC has
#: merged are dropped, the count must not start again where they were.
SEQ_FILENAME = "seq.json"


def journal_path(settings: Any) -> Path:
    return Path(settings.storage.state_directory) / JOURNAL_DIRNAME / JOURNAL_FILENAME


def _journal(settings: Any, kind: str, path: Path, result: Merged, at: _dt.datetime, machine: str,
             *, log: Any = None) -> None:
    """On a viewer, every change is written down before the file is."""
    if settings is None:
        return
    try:
        from .viewer import is_viewer

        if not is_viewer(settings):
            return
    except Exception:                                  # noqa: BLE001 - a journal is never why a save fails
        return
    lines = [{"kind": kind, "file": "/".join(KINDS[kind].parts), "id": str(row.get("id")),
              "record": row, "changed_at": str(row.get("changed_at") or at.isoformat()), "changed_on": machine}
             for row in result.changed]
    lines += [{"kind": kind, "file": "/".join(KINDS[kind].parts), "id": str(row.get("id")),
               "tombstone": row, "changed_at": str(row.get("removed_at") or at.isoformat()), "changed_on": machine}
              for row in result.removed]
    if lines:
        append_journal(settings, lines, log=log)


_SEQ_LOCK = threading.Lock()
#: The last seq this process gave out, by journal, with the journal's size and write
#: time just after it wrote (block 29, section 1): while the file is as it left it, the
#: next append takes the number from here instead of reading and parsing the whole
#: journal again - on the PC he plays on the journal grows a line per drop heard, and
#: that read was 81 % of the writer's time under his festival hour.  A file another
#: writer has touched since (its size or its time moved) is read again, as before.
_SEQ_KEPT: dict[str, tuple[int, int, int]] = {}


def _last_given(path: Path) -> int:
    """The last seq given out on this journal: kept, or read from the file and seq.json."""
    try:
        stat = path.stat()
        now = (stat.st_size, stat.st_mtime_ns)
    except OSError:
        now = None
    kept = _SEQ_KEPT.get(str(path))
    if kept is not None and now is not None and kept[:2] == now:
        return kept[2]
    return max(last_seq(path), _seq_given(path))


def append_journal(settings: Any, lines: Iterable[Mapping[str, Any]], *, log: Any = None) -> int:
    """Append lines to this PC's journal, each with the next seq; returns the last seq."""
    path = journal_path(settings)
    last = 0
    lines = list(lines)
    with _SEQ_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        last = _last_given(path)
        with path.open("a", encoding="utf-8") as out:
            for line in lines:
                last += 1
                out.write(json.dumps({"seq": last, **line}, separators=(",", ":"), default=str) + "\n")
            out.flush()
            os.fsync(out.fileno())
        _seq_given(path, last)
        try:
            stat = path.stat()
            _SEQ_KEPT[str(path)] = (stat.st_size, stat.st_mtime_ns, last)
        except OSError:
            _SEQ_KEPT.pop(str(path), None)
    if log is not None:
        log.info("wrote down %d change(s) for the other PC, up to seq %d", len(lines), last)
    return last


def _seq_given(path: Path, seq: int | None = None) -> int:
    """The last seq this PC gave out, whatever is left in the journal."""
    kept = path.with_name(SEQ_FILENAME)
    if seq is not None:
        try:
            write_json_atomically(kept, {"what": "The last change this PC numbered.", "seq": int(seq)})
        except OSError:
            pass
        return int(seq)
    try:
        return int(json.loads(kept.read_text(encoding="utf-8")).get("seq") or 0)
    except (OSError, ValueError, TypeError):
        return 0


def last_seq(path: Path) -> int:
    seq = 0
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    seq = max(seq, int(json.loads(line).get("seq") or 0))
                except (ValueError, AttributeError):
                    continue
    except OSError:
        return 0
    return seq


def read_journal(path: str | os.PathLike[str], *, after: int = 0) -> list[dict[str, Any]]:
    """Every line of a journal with a seq above ``after``, in order.  A line that does
    not read is skipped, never the file.

    Opened so the PC that writes it can still replace it while this reads (7.3)."""
    from . import shared

    found: list[dict[str, Any]] = []
    try:
        with shared.open_shared(path) as raw:
            for line in raw.read().decode("utf-8", "replace").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    said = json.loads(line)
                except ValueError:
                    continue
                if isinstance(said, Mapping) and int(said.get("seq") or 0) > after:
                    found.append(dict(said))
    except OSError:
        return found
    return sorted(found, key=lambda row: int(row.get("seq") or 0))


def trim_journal(settings: Any, *, merged_seq: int, days: int = TOMBSTONE_DAYS,
                 now: Callable[[], _dt.datetime] | None = None) -> int:
    """Lines the other PC has merged and that are older than 30 days are dropped."""
    path = journal_path(settings)
    lines = read_journal(path)
    if not lines:
        return 0
    at = (now or _now)()
    keep = [line for line in lines
            if int(line.get("seq") or 0) > merged_seq
            or (_at(line.get("changed_at")) or at) > at - _dt.timedelta(days=days)]
    if len(keep) == len(lines):
        return 0
    with _SEQ_LOCK:
        tmp = path.with_name(path.name + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            for line in keep:
                out.write(json.dumps(line, separators=(",", ":"), default=str) + "\n")
        replace_patiently(tmp, path)
    return len(lines) - len(keep)


# ------------------------------------------- applying somebody else's record --

def _unstamped(row: Mapping[str, Any]) -> bool:
    """A record that has no id, or no time, or no machine: not ready to travel."""
    return not row.get("id") or not row.get("changed_at") or not row.get("changed_on")


def give_ids(settings: Any, *, log: Any = None, journal: bool = True) -> dict[str, int]:
    """Every record of his that has no id or no stamp yet gets one - **per file, at
    every start**, wherever it runs.

    It used to be "done once, the first time the recorder loads his files", and on a
    viewer it was behind one note saying the master had been taken.  CHINO-DESKTOP had
    that note from block 3, so when block 4 gave it a recipes file with three recipes
    in it, the pass never looked: the file sat there with no ids, nothing was written
    in the journal, and DEDICATED-PC never heard of them (block 5, section 2).  Each
    file is now asked on its own, every time, and a file that already has its ids
    costs one read.

    On a viewer, what is stamped here is written in the journal as well: the recording
    PC has no copy of those records, so the journal is the only way they travel.
    """
    state = Path(settings.storage.state_directory)
    given: dict[str, int] = {}
    for kind, described in KINDS.items():
        path = described.path(state)
        if not path.is_file():
            continue
        payload = read_payload(path, kind)
        rows = records_in(payload, kind)
        without = [row for row in rows.values() if _unstamped(row)]
        if not without:
            continue
        note_loaded(path, payload, kind)
        if described.jsonl:
            _ids_line_by_line(path, payload, kind, machine=machine_now(), log=log)
        else:
            save_merged(path, payload, kind=kind, settings=settings, log=log, journal=False)
        given[kind] = len(without)
        if log is not None:
            log.info("%s: %d record(s) were given an id and a stamp", "/".join(described.parts), len(without))
        if journal:
            _journal_the_ids(settings, kind, path, {described.named_by(row) for row in without}, log=log)
    return given


def _journal_the_ids(settings: Any, kind: str, path: Path, named: set[str], *,
                     log: Any = None) -> int:
    """On a viewer: the records this pass stamped, written down for the other PC.

    ``save_merged`` writes down what *changed*, and a record that was only given an
    id has not changed anything it says - so nothing would travel without this.  On
    the recording PC it does nothing: its files are the master.
    """
    if settings is None:
        return 0
    try:
        from .viewer import is_viewer

        if not is_viewer(settings):
            return 0
    except Exception:                                  # noqa: BLE001 - never why a save fails
        return 0
    described = KINDS[kind]
    rows = records_in(read_payload(path, kind), kind)
    lines = [{"kind": kind, "file": "/".join(described.parts), "id": str(row.get("id") or ""),
              "record": row, "changed_at": str(row.get("changed_at") or ""),
              "changed_on": str(row.get("changed_on") or "")}
             for row in rows.values() if described.named_by(row) in named and row.get("id")]
    if not lines:
        return 0
    append_journal(settings, lines, log=log)
    if log is not None:
        log.info("%s: %d record(s) of this PC's own were written down for %s",
                 "/".join(described.parts), len(lines), master_machine(settings))
    return len(lines)


def _ids_line_by_line(path: Path, payload: Mapping[str, Any], kind: str, *, machine: str,
                      log: Any = None) -> None:
    """The one rewrite an append-only file ever has: the day it is given ids.

    Each line keeps its own time - a recipe says when it was recorded, a forge when it
    was seen - so a line written in July does not arrive stamped today and outrank a
    change the other PC made this morning.  The file as it was is kept beside it.
    """
    when = _at_the_file(path)
    lines = []
    for row in records_in(payload, kind).values():
        row = {k: v for k, v in dict(row).items() if k != "__list__"}
        row.setdefault("id", new_id())
        said = str(row.get("seen_at") or row.get("recorded_at") or row.get("at") or "")
        row["changed_at"] = str(row.get("changed_at") or said or when)
        row["changed_on"] = str(row.get("changed_on") or machine)
        lines.append(row)
    _keep_before_ids(path, log)
    heading = str(payload.get("what") or KINDS[kind].what)
    tmp = path.with_name(path.name + ".ids.tmp")
    with tmp.open("w", encoding="utf-8") as out:
        out.write(json.dumps({"what": heading}) + "\n")
        for row in lines:
            out.write(json.dumps(row, default=str) + "\n")
    replace_patiently(tmp, path)
    note_loaded(path, {"what": heading, "lines": lines}, kind)


def _at_the_file(path: Path) -> str:
    """When the file itself was last written, for a line that carries no time at all."""
    try:
        return _dt.datetime.fromtimestamp(path.stat().st_mtime, tz=_dt.timezone.utc).isoformat()
    except OSError:
        return _now().isoformat()


def catch_up_from_the_journal(settings: Any, *, log: Any = None) -> int:
    """At a viewer's start: every change written down here that its file has not got.

    The journal line is written before the file is, so a stop between the two loses
    nothing: the file catches up from the journal here.  Applying a line twice changes
    nothing - the record is merged by its stamp, not appended.
    """
    lines = read_journal(journal_path(settings))
    caught = 0
    for line in lines:
        try:
            if apply_line(settings.storage.state_directory, line, settings=settings, log=log):
                caught += 1
        except UnknownKind as exc:
            # This PC's own journal, naming a file this version does not know: the
            # window was downgraded under it.  Left where it is, so the version
            # that wrote it can still catch it up.
            if log is not None:
                log.warning("a change of this PC's own waits for a newer Compass here (%s)", exc.file)
        except Exception as exc:  # noqa: BLE001 - one line is never why a window does not open
            if log is not None:
                log.warning("a change of this PC's own could not be caught up: %s", exc)
    if caught and log is not None:
        log.info("caught %d change(s) of this PC's up from the journal", caught)
    return caught


def apply_line(state_dir: str | os.PathLike[str], line: Mapping[str, Any], *, settings: Any = None,
               log: Any = None, now: Callable[[], _dt.datetime] | None = None) -> str:
    """One journal line into this PC's file, by the same rule as any other write.

    Returns what it did, in plain words, or "" when the line was skipped.

    Raises :class:`UnknownKind` for a line naming a record file this version has
    never heard of.  It used to warn and return "" - which read as "skipped" to
    the merge job, and a skipped line moves the cursor past it for ever (block 9,
    section 1).  The caller decides what waiting means; nothing is logged here,
    because the merge says it once an hour rather than once a minute.
    """
    kind = str(line.get("kind") or "")
    if kind not in KINDS:
        raise UnknownKind(kind, str(line.get("file") or kind), str(line.get("changed_on") or ""))
    described = KINDS[kind]
    path = described.path(state_dir)
    record = line.get("record")
    stone = line.get("tombstone")
    if not isinstance(record, Mapping) and not isinstance(stone, Mapping):
        if log is not None:
            log.warning("a change from %s carried no record; skipped", line.get("changed_on"))
        return ""
    at = (now or _now)()
    settings = settings if settings is not None else _SETTINGS
    master = master_machine(settings)
    if described.jsonl:
        # Append-only: his recipes file takes the other PC's line if it has not got it,
        # and nothing already in it is ever rewritten.
        if not isinstance(record, Mapping):
            return ""                                    # a tombstone has no meaning here
        added = append_records(path, [record], kind=kind, settings=settings, log=log,
                               now=now, journal=False)
        return _words(kind, dict(record)) if added.changed else ""
    with FileLock(path):
        disk = read_payload(path, kind)
        theirs = records_in(disk, kind)
        stones = tombstones_in(disk)
        by_id = {str(row.get("id") or key): key for key, row in theirs.items()}
        said = ""
        if isinstance(stone, Mapping):
            key = by_id.get(str(stone.get("id")))
            stones[str(stone.get("id"))] = dict(stone)
            if key is not None and _removed_by(stone, theirs[key]):
                theirs.pop(key)
                said = _words(kind, dict(stone), removed=True)
        else:
            incoming = dict(record)
            by_name = {} if described.as_map else {described.named_by(row): key for key, row in theirs.items()}
            # By its id, and by its name when that finds nothing: a record that was given
            # its id on the other PC is the same record as the one of that name here, and
            # adding it beside would double it and then tombstone one of the two.
            key = by_id.get(str(incoming.get("id"))) or by_name.get(described.named_by(incoming)) \
                or record_key(incoming, kind)
            keeper = theirs.get(key)
            if keeper is not None and keeper.get("id") and not incoming.get("id"):
                incoming["id"] = keeper["id"]
            if keeper is not None:
                merged = merge_record(incoming, keeper, kind, master=master)
            else:
                merged = incoming
            if _removed_by(stones.get(str(incoming.get("id"))), merged):
                return ""                                  # removed here after it was changed there
            if keeper is None or _content(merged, kind) != _content(keeper, kind):
                said = _words(kind, merged, was=keeper)
            theirs[key] = merged
        payload = _payload_from(disk or {}, disk or {}, theirs, _keep_tombstones(stones, at), kind, at)
        # Written only when it would say something different.  It used to be
        # written on every line of every published file, once a minute, whether
        # or not a record had changed - which moved the file's time, and the
        # window keys its plans on that: CHINO-DESKTOP logged "reloaded projects"
        # and rebuilt every plan every minute of 18 September while nothing of
        # his had changed since 17 September 18:18 (block 7, section 6).
        if _would_change(payload, disk or {}, kind):
            _write(path, payload, described, log)
        else:
            payload = dict(disk or {})
    note_loaded(path, payload, kind)
    return said


def _words(kind: str, row: Mapping[str, Any], *, was: Mapping[str, Any] | None = None,
           removed: bool = False) -> str:
    """"project Aurora priority High -> Low (changed 14:31)"."""
    # A kind with no word of its own is called by its own name rather than
    # raising: a new record file used to make every merge of it skip the line
    # with "a change could not be applied: KeyError" (block 8, section 1).
    what = {"projects": "project", "earned": "row", "mine": "list entry", "watch": "watch condition",
            "holdbacks": "held back", "alerts": "alert", "questions": "forge answer",
            "recipes": "recipe", "trails": "trail", "game-sessions": "game"}.get(kind, kind)
    name = str(row.get("name") or row.get("item") or row.get("output") or row.get("what")
               or row.get("id") or "")
    when = _at(row.get("changed_at") or row.get("removed_at"))
    clock = when.astimezone().strftime("%H:%M") if when else "?"
    if removed:
        return f"{what} {name} removed (at {clock})"
    if was is None:
        return f"{what} {name} added (changed {clock})"
    changes = [f"{key} {was.get(key)!r} -> {row.get(key)!r}" for key in _content(row, kind)
               if was.get(key) != row.get(key)]
    return f"{what} {name} {', '.join(changes[:3]) or 'changed'} (changed {clock})"


__all__ = ["RecordFile", "KINDS", "KIND_NAMES", "DayRecord", "DAY_KINDS", "Merged", "FileLock", "UnknownKind", "kind_of", "new_id", "records_in",
           "read_lines", "lines_in", "payload_of", "append_records",
           "catch_up_from_the_journal", "give_ids", "use", "settings_here",
           "record_key", "tombstones_in", "stamp_record", "merge_record", "save_merged", "read_payload",
           "note_loaded", "loaded_keys", "append_journal", "read_journal", "trim_journal", "journal_path",
           "apply_line", "last_seq", "machine_now", "master_machine", "REMOVED", "STAMPS", "BEFORE_IDS",
           "JOURNAL_DIRNAME", "JOURNAL_FILENAME", "TOMBSTONE_DAYS"]
