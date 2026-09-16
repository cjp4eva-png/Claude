"""Files that are rewritten whole: half of one is never read as the whole of it.

projects.json, market-schedule.json, latest.json, watch.json, mine.json, the
reference manifest, folded.json - each is saved by writing a temporary file and
renaming it over the old one, and each was read with ``json.loads`` inside a
``try`` that answered an unreadable file with an empty one.  The audit cut
projects.json short on a scratch copy on 16 September: the Projects tab said "No
projects yet" beside a whole copy sitting in projects.json.tmp, and the next
project he added was saved over Aurora, Bolt, Vision, Conflux and Coalescence.

One rule for all of them, here:

* a file that does not parse is never empty.  The reader takes the newest copy
  that reads whole - a temporary file beside it, the ``.previous`` or ``.before``
  copy, or the ``.last-good`` copy every save keeps - says so in the log, and
  hands back the sentence the health file and the screen show: "your projects
  file is unreadable since 10:07; the copy from 10:06 is being used";
* with no whole copy anywhere, the reader says that instead, and whatever was
  built from it is marked so that it is never saved over the broken file;
* a save while the file is unreadable first moves the broken one aside, as
  ``projects.json.broken-20260916-100742``, so nothing is ever lost by saving.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gw2api.storage import replace_patiently, write_json_atomically

LAST_GOOD = ".last-good"
#: The names a whole copy of ``x.json`` may have, beside the temporary ones.
COPY_SUFFIXES = (LAST_GOOD, ".previous", ".before")


def _at(path: Path) -> _dt.datetime | None:
    try:
        return _dt.datetime.fromtimestamp(path.stat().st_mtime, tz=_dt.timezone.utc)
    except OSError:
        return None


def _clock(at: _dt.datetime | None) -> str:
    return at.astimezone().strftime("%H:%M") if at is not None else "an unknown time"


@dataclass
class WholeRead:
    """What reading one whole file found, and the sentence that says so."""

    path: Path
    data: Any = None
    missing: bool = False
    #: Why the file itself did not read; "" when it did.
    broken: str = ""
    broken_at: _dt.datetime | None = None
    copy: Path | None = None
    copy_at: _dt.datetime | None = None

    @property
    def whole(self) -> bool:
        return not self.broken

    @property
    def usable(self) -> bool:
        """Something whole to go on: the file, or a copy of it."""
        return self.data is not None

    def words(self, what: str) -> str:
        """"your projects file is unreadable since 10:07; the copy from 10:06 is being used"."""
        if not self.broken:
            return ""
        since = f"{what} is unreadable since {_clock(self.broken_at)}"
        if self.copy is not None:
            return f"{since}; the copy from {_clock(self.copy_at)} is being used"
        return f"{since}, and no whole copy of it was found"


class Unreadable:
    """Every whole file this process found unreadable, by path, until it reads again."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._said: dict[str, str] = {}

    def note(self, read: WholeRead, what: str) -> None:
        with self._lock:
            if read.broken:
                self._said[str(read.path)] = read.words(what)
            else:
                self._said.pop(str(read.path), None)

    def healed(self, path: Path) -> None:
        with self._lock:
            self._said.pop(str(path), None)

    def words(self) -> list[str]:
        with self._lock:
            return sorted(self._said.values())

    def clear(self) -> None:
        with self._lock:
            self._said.clear()


#: For the health files: every whole file this process is working around.
UNREADABLE = Unreadable()


def copies_of(path: Path) -> list[Path]:
    """Every file that may be a whole copy of ``path``, newest first."""
    folder = path.parent
    found: list[Path] = []
    try:
        found += [p for p in folder.glob(f"{path.name}.*.tmp") if p.is_file()]
        found += [p for p in (path.with_name(path.name + ".tmp"),) if p.is_file()]
        found += [p for p in (path.with_name(path.name + s) for s in COPY_SUFFIXES) if p.is_file()]
        found += [p for p in folder.glob(f"{path.name}.before-*") if p.is_file()]
    except OSError:
        return []
    return sorted(set(found), key=lambda p: (_at(p) or _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)),
                  reverse=True)


def read_whole(path: str | Path, *, what: str = "", log: Any = None) -> WholeRead:
    """The file, or its newest whole copy, and never an empty answer for a broken file."""
    path = Path(path)
    what = what or f"{path.name}"
    if not path.is_file():
        return WholeRead(path, missing=True)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        read = WholeRead(path, data=data)
        UNREADABLE.note(read, what)
        return read
    except (OSError, ValueError) as exc:
        read = WholeRead(path, broken=f"{exc.__class__.__name__}: {exc}", broken_at=_at(path))
    for copy in copies_of(path):
        try:
            read.data = json.loads(copy.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        read.copy, read.copy_at = copy, _at(copy)
        break
    UNREADABLE.note(read, what)
    if log is not None:
        if read.copy is not None:
            log.warning("unreadable file %s: %s; using %s from %s", path.name, read.broken,
                        read.copy.name, _clock(read.copy_at))
        else:
            log.error("unreadable file %s: %s; no whole copy of it was found", path.name, read.broken)
    return read


def set_aside(path: Path, *, log: Any = None, now: _dt.datetime | None = None) -> Path | None:
    """Move a file that does not read out of the way, keeping every byte of it."""
    if not path.is_file():
        return None
    try:
        json.loads(path.read_text(encoding="utf-8"))
        return None                                   # it reads: nothing to set aside
    except (OSError, ValueError):
        pass
    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    aside = path.with_name(f"{path.name}.broken-{now.astimezone():%Y%m%d-%H%M%S}")
    replace_patiently(path, aside)
    if log is not None:
        log.warning("moved the unreadable %s aside as %s before saving", path.name, aside.name)
    return aside


def save_whole(path: str | Path, payload: Any, *, log: Any = None, keep_last_good: bool = True) -> Path:
    """Save the whole file, with a last good copy beside it.

    The broken file, if the one on disk is broken, is moved aside first.  The copy
    is written after the file, so the two are only ever different by the save in
    progress, and a cut file always has a whole one beside it.
    """
    path = Path(path)
    set_aside(path, log=log)
    write_json_atomically(path, payload)
    if keep_last_good:
        write_json_atomically(path.with_name(path.name + LAST_GOOD), payload)
    UNREADABLE.healed(path)
    return path


class RefusedOverABrokenFile(ValueError):
    """A store built from a file that did not read, with no whole copy, is never saved over it."""


__all__ = ["WholeRead", "read_whole", "save_whole", "set_aside", "copies_of", "UNREADABLE",
           "Unreadable", "RefusedOverABrokenFile", "LAST_GOOD"]
