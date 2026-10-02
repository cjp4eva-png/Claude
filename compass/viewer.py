"""A Compass window on a PC that only views: it reads DEDICATED-PC's mirror on the NAS.

A settings file makes a PC a viewer when ``storage.published_directory`` names the
mirror and ``reference.directory`` lies inside it - which is how the viewer's
settings template (config.viewer.json) sets them.  The rule is the settings rather
than which programs happen to be running, so a recorder that is stopped for a
minute never turns DEDICATED-PC's own window into a viewer.

A viewer:

* reads the reference, the newest snapshots, the series, the index, the position,
  the health files and the build from the mirror, and writes only under its own
  state directory - never into the mirror, never a refresh or a catch-up;
* starts its own state from the published copy of the owner's files the first time
  it opens; after that what he changes on this PC stays on this PC until the two
  PCs are merged (block 2), and the window says so once;
* listens for the position itself when no recorder holds the port on this PC;
* says "the NAS is not answering since 10:12; showing what was published at 10:02"
  on every screen when the mirror does not answer, within five seconds.

With ``viewer.local_copy_directory`` set (block 2), the settings point the reference
and the archive into a copy on this PC's own disk, kept from the mirror once a minute
(``compass.local_copy``), and everything above reads the copy instead of the NAS.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import threading
from pathlib import Path
from typing import Any

from . import nas, shared
from .publish import PUBLISHED_FILENAME, published_root

#: The viewer's own notes, under its state directory.
VIEWER_DIRNAME = "viewer"
SEEDED_FILENAME = "seeded.json"
#: Owner files only the recording PC's programs write: a viewer takes each new
#: copy that is published, whatever its own copy is.  The currency routes are the
#: refresh job's (block 13, section 1c); a viewer's window worked them out and
#: wrote its own until then, and a file changed here was never taken again - so
#: CHINO-DESKTOP searched them afresh at every start.
PRODUCER_OWNED = ("graph/currency-routes.json",)
LAST_READ_FILENAME = "last-read.json"
#: Written once, the first time this PC starts on the version whose records carry ids.
TOOK_THE_MASTER = "took-the-master.json"
#: What this PC's own copy of one of his files is called after that first take.
BEFORE_MERGE = ".before-merge"
#: What the window caches on a producing PC inside the reference folder, and on a
#: viewer under its own state: map tiles, WvW objectives, the web engine's loader.
CACHE_DIRNAME = "cache"


def _inside(path: Path, folder: Path) -> bool:
    """By the paths as written: never a look at the disk, which on a NAS that does
    not answer could wait for as long as Windows likes."""
    inner = os.path.normcase(os.path.abspath(str(path))).rstrip("\\/")
    outer = os.path.normcase(os.path.abspath(str(folder))).rstrip("\\/")
    return inner == outer or inner.startswith(outer + os.sep)


def is_viewer(settings: Any) -> bool:
    """Whether this PC reads another PC's mirror instead of producing its own data."""
    root = published_root(settings)
    if root is None:
        return False
    if reads_copy(settings):
        return True                  # the settings named the mirror; the copy stands in for it
    return _inside(Path(settings.reference.directory), root)


def reads_copy(settings: Any) -> bool:
    """Whether this viewer reads a copy on its own disk rather than the mirror on the NAS."""
    from .local_copy import reads_copy as _reads_copy

    return _reads_copy(settings)


def read_root(settings: Any) -> Path:
    """What a viewer reads DEDICATED-PC's files from: its local copy, or the mirror."""
    if reads_copy(settings):
        return Path(settings.viewer.local_copy_directory)
    return published_root(settings)                                      # type: ignore[return-value]


def state_for_reading(settings: Any, *parts: str) -> Path:
    """Where a producer's state file is read from: the mirror (or its copy) on a viewer,
    this PC otherwise."""
    if is_viewer(settings):
        return read_root(settings).joinpath("state", *parts)
    return Path(settings.storage.state_directory).joinpath(*parts)


def history_for_reading(settings: Any) -> tuple[Path, tuple[str, ...], Any]:
    """Where the one reading of a price over time finds the history store (block 41, sections 4 and 5), the kinds it
    holds there, and how a file of it is read: (folder, kinds, opener).

    On DEDICATED-PC its own state/market/history, every kind, read from the disk (opener None).  On a PC that only
    views, the mirror's copy of the daily part alone (the recorder publishes it; the hourly, minute and raw kinds stay
    on DEDICATED-PC), the one item's file read from the NAS when the chart asks for it - never copied to this PC:
    4.84 GB - and through ``nas.look``, so a NAS that does not answer never holds a screen: the chart draws the
    recorder's series alone.  An item the mirror holds no file of answers None; a file that could not be read - the NAS
    not answering, or the mirror's folder not there at all - raises ``Unread``, and the chart's covers line says the
    history before the recorder's first day lies on the NAS and could not be read now (block 42, section 1(a))."""
    if not is_viewer(settings):
        return Path(settings.storage.state_directory) / "market" / "history", ("daily", "hourly", "minute"), None
    from .history.over_time import Unread

    mirror: Path = published_root(settings)                                      # type: ignore[assignment]
    root = mirror.joinpath("state", "market", "history")

    def read_if_there(path: str) -> bytes | None:
        if Path(path).is_file():
            return Path(path).read_bytes()
        if not mirror.is_dir():
            # The mirror's own folder is not there (a drive letter not mapped): nothing on it could be read, which is
            # not the same as an item the mirror holds no file of.
            raise FileNotFoundError(2, "the mirror folder is not there", str(mirror))
        return None

    def opener(path: Path) -> bytes | None:
        try:
            return nas.look(path, read_if_there)
        except OSError as exc:
            raise Unread(str(exc) or exc.__class__.__name__) from exc

    return root, ("daily",), opener


def cache_root(settings: Any, name: str) -> Path:
    """WvW objectives and the web engine's loader: never written into a mirror."""
    if is_viewer(settings):
        return Path(settings.storage.state_directory) / CACHE_DIRNAME / name
    return Path(settings.reference.directory) / name


def tiles_root(settings: Any) -> Path:
    """Where this PC keeps ArenaNet's tiles: its own setting and nothing else.

    It used to be a folder inside ``reference.directory``, which is fine while
    that folder is this PC's own and wrong the moment it is not: a window pointed
    at another PC's reference data - which is what a check or a screenshot on the
    real data needs - wrote its tiles into that PC's store, twice (block 8,
    section 8).  The setting's default is the same folder as before, so a PC that
    produces its own reference data is unchanged; a viewer's template names a
    folder of its own.
    """
    said = str(getattr(settings.reference, "tiles_directory", "") or "").strip()
    if said:
        return Path(said)
    return cache_root(settings, "tiles")


def _notes(settings: Any) -> Path:
    return Path(settings.storage.state_directory) / VIEWER_DIRNAME


def _read(path: Path) -> dict[str, Any]:
    try:
        # Through shared: the copy's own published.json is replaced by this PC's
        # copy refresher while the window reads it, and a plain read would make
        # that save retry (block 3, 7.3; block 6, section 3.1).
        found = json.loads(shared.read_text(path))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, payload: dict[str, Any]) -> None:
    from gw2api.storage import write_json_atomically

    path.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomically(path, payload)


# ------------------------------------------------------------- the mirror --

_LAST_PUBLISHED: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()


def published(settings: Any) -> dict[str, Any]:
    """published.json, read through the NAS memory; the last good read when it does not answer.
    A viewer with a local copy reads the copy's, which is what its screens show."""
    root = published_root(settings)
    if root is None:
        return {}
    if reads_copy(settings):
        found = _read(read_root(settings) / PUBLISHED_FILENAME)
        if not found:
            from .local_copy import read_record

            machine = read_record(settings).get("machine")
            found = {"parts": {"any": {"machine": machine}}} if machine else {}
        return found
    key = str(root)
    try:
        found = nas.look(root / PUBLISHED_FILENAME, shared.read_json)
    except (OSError, ValueError):
        with _LOCK:
            return dict(_LAST_PUBLISHED.get(key) or _read(_notes(settings) / LAST_READ_FILENAME))
    if isinstance(found, dict):
        with _LOCK:
            _LAST_PUBLISHED[key] = found
        try:
            _write(_notes(settings) / LAST_READ_FILENAME, {**found, "read_at": _now().isoformat()})
        except OSError:
            pass
        return found
    return {}


def _now() -> _dt.datetime:
    from gw2api.clock import utc_now

    return utc_now()


def _clock(stamp: Any) -> str:
    try:
        return _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone().strftime("%H:%M")
    except (TypeError, ValueError):
        return ""


def source_machine(settings: Any) -> str:
    """Which PC published the mirror, as it named itself: "DEDICATED-PC"."""
    said = published(settings)
    machines = [str(p.get("machine") or "") for p in (said.get("parts") or {}).values() if isinstance(p, dict)]
    machines = [m for m in machines if m]
    return (max(set(machines), key=machines.count) if machines else "the recording PC").upper()


def published_at(settings: Any) -> str:
    """When the mirror was last written, as HH:MM, or ""."""
    return _clock(published(settings).get("written_at"))


def mirror_answers(settings: Any) -> bool:
    root = published_root(settings)
    if root is None:
        return True
    if reads_copy(settings):
        # Never a look from a screen: what the copy's refresher found, and what this
        # program already knows of the share.
        from .local_copy import read_record

        return not read_record(settings).get("nas_down_since") and nas.answering(root)
    try:
        nas.look(root, os.stat)
        return True
    except OSError:
        return False


def mirror_words(settings: Any) -> str:
    """"the NAS is not answering since 10:12; showing what was published at 10:02", or "".
    With a local copy: "...; showing the copy from 10:02"."""
    if reads_copy(settings):
        from .local_copy import nas_down_words, read_record

        return nas_down_words(read_record(settings))
    if not is_viewer(settings) or mirror_answers(settings):
        return ""
    root = published_root(settings)
    said = nas.words(root) or "the NAS is not answering"
    down = said.split(";")[0]
    last = published_at(settings)
    return f"{down}; showing what was published at {last}" if last else f"{down}; nothing was published to this PC yet"


def not_published_words(settings: Any, what: str) -> str:
    """"price history is not published yet; last published 10:02"."""
    last = published_at(settings)
    return f"{what} is not published yet" + (f"; last published {last}" if last else "")


# ---------------------------------------------------- the owner's own files --

def seed_from_the_mirror(settings: Any, *, log: Any = None) -> list[str]:
    """Start this PC's own files from the published copy, and keep them current.

    The first time: every published owner file is copied under this PC's state.
    After that, a published file that is newer is taken only where this PC's copy
    is still exactly as it was taken - so what he changed here stays here, and what
    DEDICATED-PC's programs changed (the currency rates, the events named) follows.
    Returns the paths taken, relative to the state directory.
    """
    if not is_viewer(settings):
        return []
    root = published_root(settings) / "owner"                            # type: ignore[operator]
    state = Path(settings.storage.state_directory)
    record_path = _notes(settings) / SEEDED_FILENAME
    record = _read(record_path)
    taken_before: dict[str, int] = {str(k): int(v) for k, v in (record.get("files") or {}).items()}
    #: The published time of each producer-owned file when it was last taken.
    published_before: dict[str, int] = {str(k): int(v) for k, v in (record.get("published") or {}).items()}
    try:
        listing = nas.look(root, lambda p: [(f, f.relative_to(Path(p)).as_posix())
                                            for f in Path(p).rglob("*") if f.is_file()], seconds=30)
    except OSError as exc:
        if log is not None:
            log.warning("could not read the published owner files: %s", exc)
        return []
    from . import records

    record_files = {"/".join(described.parts) for described in records.KINDS.values()}
    taken: list[str] = []
    for source, rel in listing:
        if rel == "merged.json" or rel in record_files:
            # His own records merge one by one (merge_from_the_master); DEDICATED-PC's
            # memory of what it merged is not his file at all.
            continue
        target = state / rel
        mine = target.stat().st_mtime_ns if target.is_file() else None
        theirs: int | None = None
        if rel in PRODUCER_OWNED:
            try:
                theirs = source.stat().st_mtime_ns
            except OSError:
                continue
            if mine is not None and published_before.get(rel) == theirs:
                continue                               # this very copy was taken already
        elif mine is not None:
            if rel not in taken_before or taken_before[rel] != mine:
                continue                               # changed on this PC, or never taken from the mirror
            try:
                if source.stat().st_mtime_ns <= target.stat().st_mtime_ns:
                    continue                           # nothing newer published
            except OSError:
                continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".seeding.tmp")
            nas.look(source, lambda p: shared.copy_from(p, tmp), seconds=60)
            os.replace(tmp, target)
        except OSError:
            continue
        taken_before[rel] = target.stat().st_mtime_ns
        if theirs is not None:
            published_before[rel] = theirs
        taken.append(rel)
    first = not record
    _write(record_path, {"what": "The owner's files this PC took from the mirror, with the time each had when taken. "
                                 "A file whose time differs was changed on this PC and is left alone - except "
                                 "the ones only the recording PC writes, taken whenever a new copy is published.",
                         "seeded_at": record.get("seeded_at") or _now().isoformat(),
                         "last_look": _now().isoformat(), "files": taken_before,
                         "published": published_before})
    if log is not None and taken:
        log.info("viewer took %d file(s) from the mirror%s", len(taken), " (the first time)" if first else "")
    return taken


def merge_from_the_master(settings: Any, *, log: Any = None) -> dict[str, int]:
    """The published master files, merged into this PC's own, record by record.

    Block 1 took a published file whole where this PC had not touched it, and left it
    alone where it had - so a change made here kept everything the recording PC changed
    in the same file out.  Now every record is merged on its own (compass.records): what
    he changed here stays until it comes back merged, and what the other PC changed
    beside it lands at once.
    """
    from . import records

    if not is_viewer(settings):
        return {}
    root = published_root(settings) / "owner"                            # type: ignore[operator]
    state = Path(settings.storage.state_directory)
    said: dict[str, int] = {}
    for kind, described in records.KINDS.items():
        rel = "/".join(described.parts)
        try:
            raw = nas.look(root / rel, shared.read_bytes, seconds=30)
        except OSError:
            continue                                     # not published yet, or the NAS is not answering
        try:
            payload = records.payload_of(raw.decode("utf-8"), kind)
        except (ValueError, UnicodeDecodeError):
            if log is not None:
                log.warning("the published %s did not read; it is left for the next minute", rel)
            continue
        lines = [{"kind": kind, "file": rel, "id": str(row.get("id") or ""), "record": row,
                  "changed_at": row.get("changed_at"), "changed_on": row.get("changed_on")}
                 for row in records.records_in(payload, kind).values()]
        lines += [{"kind": kind, "file": rel, "id": str(row.get("id") or ""), "tombstone": row,
                   "changed_at": row.get("removed_at"), "changed_on": row.get("removed_on")}
                  for row in records.tombstones_in(payload).values()]
        took = 0
        for line in lines:
            try:
                if records.apply_line(state, line, settings=settings, log=log):
                    took += 1
            except Exception as exc:  # noqa: BLE001 - one record is never why a window stops
                if log is not None:
                    log.warning("a record of %s could not be taken: %s", rel, exc)
        if took:
            said[kind] = took
            if log is not None:
                log.info("took %d change(s) of %s from %s", took, rel, source_machine(settings))
    return said


def _name_of(row: Any, key: str) -> str:
    """What a record is called in a sentence he reads: "Aurora", not its id."""
    for field in ("name", "item", "what", "title"):
        if str(row.get(field) or "").strip():
            return str(row[field])
    return str(row.get("id") or key)


def keep_our_own_records(settings: Any, *, log: Any = None) -> dict[str, Any]:
    """This PC's own records keep their place: they get their ids, and his merge in.

    Block 3 took the master whole here, because a viewer's records had no ids and
    there was nothing to merge them by.  That threw away anything made on this PC
    while it was on the older version, which is the wrong way round: his answers are
    his wherever he gave them.

    So (block 4, section 1.2) this PC's own records are given their ids first,
    stamped with the time the file itself was last written - never "now", or a
    record from July would outrank a change made on the other PC this morning - and
    then the master merges into them by the ordinary rule: the newer stamp wins, and
    a record that is only here stays.

    **The id pass runs at every start, file by file** (block 5, section 2).  It used
    to sit behind one note saying the master had been taken, and CHINO-DESKTOP had
    that note from block 3 - so when block 4 gave it a recipes file with three
    recipes in it, nothing ever looked at that file: no ids, no journal, and
    DEDICATED-PC never heard of them.  A file that already has its ids costs one
    read; a file that has not is stamped and written down for the other PC.

    The copy of each file as it was - ``.before-merge`` - is still kept once, the
    first time this runs, and the note is what says it was.
    """
    from . import records

    if not is_viewer(settings):
        return {}
    done_path = _notes(settings) / TOOK_THE_MASTER
    first = not _read(done_path).get("taken_at")
    state = Path(settings.storage.state_directory)
    if first:
        # A copy of each file as it was, once, before anything merges into it.
        for kind, described in records.KINDS.items():
            target = described.path(state)
            kept = Path(str(target) + BEFORE_MERGE)
            if target.is_file() and not kept.exists():
                try:
                    kept.write_bytes(target.read_bytes())
                except OSError:
                    pass
    given = records.give_ids(settings, log=log)
    said: dict[str, Any] = {"taken_at": _now().isoformat(), "given_ids": given,
                            "first_start": first, "files": {}}
    if first:
        said["merged"] = merge_from_the_master(settings, log=log)
    for kind, described in records.KINDS.items():
        rel = "/".join(described.parts)
        target = described.path(state)
        if not target.is_file():
            continue
        here = records.records_in(records.read_payload(target, kind), kind)
        said["files"][rel] = {"records_here": len(here), "given_ids": given.get(kind, 0)}
    if log is not None and (first or given):
        log.info("this PC's own records: %s",
                 ", ".join(f"{rel} {what['records_here']} record(s)"
                           + (f", {what['given_ids']} given an id" if what["given_ids"] else "")
                           for rel, what in said["files"].items()) or "nothing here yet")
    if first:
        _write(done_path, {"what": "The first start on the version where every record has an id: this "
                                   "PC's own records were kept, a copy of each file as it was is beside "
                                   "it, and the recording PC's records were merged in. The ids "
                                   "themselves are asked for at every start, file by file.",
                           **said})
    return said


#: Where the mirror is on the owner's NAS, as a PC on his network sees it.
TEMPLATE_PUBLISHED = "N:/GW2 Compass/published"
#: A name nobody sets, so a key can never arrive on a viewer through the environment.
NO_KEY_ENV = "COMPASS_VIEWER_HAS_NO_KEY"


#: Where a viewer keeps its copy of what it reads from the mirror.
TEMPLATE_LOCAL_COPY = "%UserProfile%/GW2Compass/copy"
#: ...and where it keeps the map's tiles: this PC's own folder, the one a viewer
#: has always used, now a setting rather than a rule buried in cache_root.  Its
#: reference.directory is the mirror, so the tiles cannot follow it.
TEMPLATE_TILES = f"%UserProfile%/GW2Compass/state/{CACHE_DIRNAME}/tiles"


def viewer_template(published: str = TEMPLATE_PUBLISHED) -> dict[str, Any]:
    """config.viewer.json: the settings a PC that only views starts from.

    Everything DEDICATED-PC produces is read from the mirror, through a copy of it
    on this PC's own disk; everything this PC writes - its own state, its logs, the
    copy - stays in its own GW2Compass folder; and there is no API key, nor any way
    for one to arrive.
    """
    return {
        "api_key": None,
        "api_key_file": None,
        "api_key_env": NO_KEY_ENV,
        "features": [],
        "storage": {
            "published_directory": published,
            "directory": f"{published}/archive",
            "state_directory": "%UserProfile%/GW2Compass/state",
            "gap_database": "%UserProfile%/GW2Compass/gaps.sqlite",
        },
        "logging": {"directory": "%UserProfile%/GW2Compass/logs"},
        # The tiles are this PC's own and must never go near the mirror: this is
        # where a viewer has always kept them, now said out loud (block 8, 8).
        "reference": {"directory": f"{published}/reference",
                      "tiles_directory": TEMPLATE_TILES},
        "viewer": {"local_copy_directory": TEMPLATE_LOCAL_COPY},
    }


REFUSED = ("this PC only views what {machine} publishes (storage.published_directory and reference.directory "
           "point at the mirror); the {program} runs on {machine}, never here")


def refused(settings: Any, program: str) -> str:
    return REFUSED.format(machine=source_machine(settings), program=program)


__all__ = ["is_viewer", "reads_copy", "read_root", "state_for_reading", "keep_our_own_records", "BEFORE_MERGE", "cache_root", "tiles_root", "published", "published_at", "source_machine",
           "mirror_answers", "mirror_words", "not_published_words", "seed_from_the_mirror",
           "merge_from_the_master", "refused", "viewer_template", "NO_KEY_ENV"]
