"""What a program that died part-way through a save left behind, taken away at start.

A save writes a temporary file and renames it over the real one.  A program
killed between the two - or refused the rename, which ended the recorder at
07:56:19 and the puller at 09:34:41 on 16 September - leaves the temporary file
where it was, and nothing ever looked at it again: tmp9b9h33lf.tmp sat beside
the recorder's state for the rest of the day.  An archive sweep killed part-way
leaves a ``.jsonl.part`` that no resume will ever pick up.

So each program, when it starts, takes away its own leftovers and says so, one
line each: "removed leftover tmp9b9h33lf.tmp from 07:56".  At start nothing of
its own is in flight - it holds its lock - and anything younger than a minute is
left alone anyway, because a window may be saving into the same folder.

One exception.  A temporary file that names its file (``projects.json.x1y2.tmp``)
and reads whole, beside a file of that name that does not, is the only whole copy
there is: it is kept for the reader, which takes it and says so.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Iterable

#: Anything younger than this may be somebody's save in progress.
YOUNGER_THAN_SECONDS = 60.0


def _stamp(path: Path) -> str:
    try:
        at = _dt.datetime.fromtimestamp(path.stat().st_mtime, tz=_dt.timezone.utc)
    except OSError:
        return "an unknown time"
    return at.astimezone().strftime("%H:%M")


def _reads_whole(path: Path) -> bool:
    try:
        json.loads(path.read_text(encoding="utf-8"))
        return True
    except (OSError, ValueError):
        return False


def _owner(tmp: Path) -> Path | None:
    """``projects.json.x1y2.tmp`` -> ``projects.json``; ``tmp9b9h33lf.tmp`` -> None."""
    name = tmp.name
    for marker in (".json.", ".jsonl."):
        at = name.find(marker)
        if at > 0:
            return tmp.with_name(name[: at + len(marker) - 1])
    return None


def is_temporary(path: Path) -> bool:
    return path.name.endswith(".tmp")


def remove_leftovers(folders: Iterable[Path], *, log: Any, now: _dt.datetime | None = None,
                     parts: Iterable[Path] = (), keep_parts: Iterable[Path] = (),
                     recursive: bool = False) -> list[str]:
    """Take away the temporary files in these folders, and the orphan parts named.

    ``parts`` are ``.jsonl.part`` files the caller has found; ``keep_parts`` are
    the ones a resumable sweep still names, which stay.  Returns the names taken,
    in the order they were logged.
    """
    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    removed: list[str] = []
    keep = {str(p).lower() for p in keep_parts}

    def take(path: Path) -> None:
        try:
            age = now.timestamp() - path.stat().st_mtime
        except OSError:
            return
        if age < YOUNGER_THAN_SECONDS:
            return
        owner = _owner(path) if path.name.endswith(".tmp") else None
        if owner is not None and owner.suffix == ".json" and not _reads_whole(owner) \
                and _reads_whole(path):
            log.warning("kept leftover %s from %s: %s does not read whole and this copy does",
                        path.name, _stamp(path), owner.name)
            return
        when = _stamp(path)
        try:
            path.unlink()
        except OSError as exc:
            log.warning("could not remove leftover %s from %s: %s", path.name, when, exc)
            return
        log.info("removed leftover %s from %s", path.name, when)
        removed.append(path.name)

    for folder in folders:
        folder = Path(folder)
        if not folder.is_dir():
            continue
        try:
            found = folder.rglob("*.tmp") if recursive else folder.glob("*.tmp")
            for path in sorted(found):
                if path.is_file():
                    take(path)
        except OSError as exc:
            log.warning("could not look for leftovers in %s: %s", folder, exc)
    for part in parts:
        if str(part).lower() not in keep and Path(part).is_file():
            take(Path(part))
    return removed


def orphan_parts(archive_root: Path) -> list[Path]:
    """Every ``.jsonl.part`` under the archive, and every compressed copy left half-made."""
    if not archive_root.is_dir():
        return []
    try:
        return sorted(p for p in archive_root.rglob("*.part") if p.is_file())
    except OSError:
        return []


def stale_marker(path: Path, *, log: Any, now: _dt.datetime | None = None,
                 minutes: float = 5.0) -> bool:
    """The refresh job's mark in the reference folder, when nobody has touched it for a while.

    Written every minute by whoever is refreshing; a mark five minutes old belongs
    to a job that is gone.
    """
    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    try:
        age = now.timestamp() - path.stat().st_mtime
    except OSError:
        return False
    if age < minutes * 60.0:
        return False
    when = _stamp(path)
    try:
        path.unlink()
    except OSError as exc:
        log.warning("could not remove leftover %s from %s: %s", path.name, when, exc)
        return False
    log.info("removed leftover %s from %s", path.name, when)
    return True


__all__ = ["remove_leftovers", "orphan_parts", "stale_marker", "YOUNGER_THAN_SECONDS"]
