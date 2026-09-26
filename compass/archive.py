"""The archive: observations that cannot be re-fetched.

A market snapshot is one file: a header line with everything the rows share
(request id, game build, schema, source, confidence, which sweep), then one
row per item with its own ``observed_at``, then a trailer line saying how
the sweep ended - which ids never came back, how many requests it cost.
Missing never means zero: an id absent from the rows is either in the
trailer's ``missing_ids`` (we asked, it did not come back) or was never
asked for (not in the sweep's id list), and the file says which.

Files are written as plain ``.jsonl.part`` while a sweep runs - so an
interrupted sweep can continue - and compressed to ``.jsonl.gz`` in one
piece when it finishes.  Nothing here ever deletes a finished file.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import zlib
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from gw2api.storage import TROUBLES, replace_patiently

HEADER_KEY = "_compass"
TRAILER_KEY = "_compass_end"
PART_SUFFIX = ".jsonl.part"


class SnapshotWriter:
    """Append rows to one snapshot file; compress it when the sweep completes."""

    def __init__(self, part: Path, *, compress: bool = True) -> None:
        self.part = part
        self.compress = compress
        self.rows_written = 0
        if part.is_file():
            with part.open(encoding="utf-8") as handle:
                self.rows_written = sum(
                    1 for line in handle if line.strip() and not line.startswith('{"' + HEADER_KEY)
                )
        else:
            with self._noting():
                part.parent.mkdir(parents=True, exist_ok=True)

    @property
    def place(self) -> Path:
        """The kind's folder - archive/market/prices - which is where a fault is said to be.

        One sentence for the folder however many snapshots it refuses, and the
        next snapshot that lands in it, on whatever day, takes the sentence away.
        """
        return self.part.parent.parent

    @contextmanager
    def _noting(self) -> Iterator[None]:
        try:
            yield
        except OSError as exc:
            TROUBLES.failed(self.part, exc, place=self.place)
            raise
        TROUBLES.written(self.place)

    @classmethod
    def start(cls, root: Path, kind: str, run_id: str, now: _dt.datetime, *, compress: bool = True) -> "SnapshotWriter":
        day = now.strftime("%Y-%m-%d")
        stamp = now.strftime("%H%M%S")
        return cls(root / kind / day / f"{stamp}-{run_id[:8]}{PART_SUFFIX}", compress=compress)

    @property
    def final_path(self) -> Path:
        name = self.part.name[: -len(PART_SUFFIX)] + (".jsonl.gz" if self.compress else ".jsonl")
        return self.part.with_name(name)

    def write_header(self, header: Mapping[str, Any]) -> None:
        with self._noting(), self.part.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({HEADER_KEY: dict(header)}, default=str) + "\n")

    def write_rows(self, rows: Iterable[Mapping[str, Any]]) -> int:
        written = 0
        with self._noting(), self.part.open("a", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, default=str) + "\n")
                written += 1
        self.rows_written += written
        return written

    def finish(self, trailer: Mapping[str, Any]) -> Path:
        """Write the trailer, compress in one piece, swap into place, drop the part."""
        final = self.final_path
        tmp = final.with_name(final.name + ".tmp")
        with self._noting():
            with self.part.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({TRAILER_KEY: dict(trailer)}, default=str) + "\n")
            try:
                if self.compress:
                    with self.part.open("rb") as src, gzip.open(tmp, "wb", compresslevel=6) as dst:
                        for block in iter(lambda: src.read(1024 * 1024), b""):
                            dst.write(block)
                else:
                    tmp.write_bytes(self.part.read_bytes())
                replace_patiently(tmp, final)
            except OSError:
                tmp.unlink(missing_ok=True)
                raise
        self.part.unlink(missing_ok=True)
        return final


def open_text(path: Path):  # type: ignore[no-untyped-def]
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open(encoding="utf-8")


def iter_snapshot(path: Path) -> tuple[dict[str, Any], Iterator[dict[str, Any]], dict[str, Any]]:
    """``(header, rows, trailer)``.  The trailer is filled once ``rows`` is exhausted.

    A ``.part`` file (sweep still running or interrupted) has no trailer;
    ``trailer['complete']`` is False for it.

    A file that has gone between the listing and the open is an empty snapshot
    with ``trailer['gone']`` set, not a fault.  Every caller here reads a path
    it has just listed, and on a PC that reads the local copy that listing races
    the copy: the copy renames a file into place while the screen is being
    built, and the window used to fail its whole load over it (block 11,
    section 13).
    """
    header: dict[str, Any] = {}
    trailer: dict[str, Any] = {"complete": False}
    try:
        handle = open_text(path)
    except FileNotFoundError:
        trailer["gone"] = True
        return header, iter(()), trailer
    first = handle.readline()
    if first.strip():
        row = json.loads(first)
        if isinstance(row, dict) and HEADER_KEY in row:
            header = dict(row[HEADER_KEY])
        else:
            handle.close()
            handle = open_text(path)  # no header: re-read from the top

    def rows() -> Iterator[dict[str, Any]]:
        try:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                if isinstance(row, dict) and TRAILER_KEY in row:
                    trailer.update(row[TRAILER_KEY])
                    trailer["complete"] = True
                    continue
                if isinstance(row, dict) and HEADER_KEY in row:
                    continue
                yield row
        except (EOFError, OSError, zlib.error, ValueError):
            # A file cut short: a compressed one ends mid-block, a plain one
            # mid-row.  What was read stands, and the missing trailer says the
            # rest is missing - never that the rows it did not reach are empty.
            trailer["truncated"] = True
        finally:
            handle.close()

    return header, rows(), trailer


#: Whether a finished snapshot ends with its trailer, by file, size and time.
_WHOLE: dict[tuple[str, int, int], bool] = {}


def is_whole(path: Path) -> bool:
    """A snapshot is whole when its last line is its trailer.

    Read to the end once and remembered: a prices snapshot is 430 KB packed, and
    the answer never changes while the file does not.  A cut one - on 16
    September the audit cut one at 258 KB - read as 17,498 items, and the other
    10,495 read as "not on the trading post".
    """
    try:
        stat = path.stat()
    except OSError:
        return False
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    held = _WHOLE.get(key)
    if held is not None:
        return held
    tail = b""
    whole = False
    try:
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                tail = (tail + block)[-(256 * 1024):]
        last = tail.rstrip(b"\r\n").rsplit(b"\n", 1)[-1]
        whole = TRAILER_KEY.encode() in last and isinstance(json.loads(last), dict)
    except (OSError, EOFError, zlib.error, ValueError):
        whole = False
    _WHOLE[key] = whole
    return whole


def snapshot_time(path: Path) -> _dt.datetime | None:
    """When a snapshot started, off its folder and name: ``2026-09-16/130119-67bebdb9``."""
    try:
        return _dt.datetime.strptime(f"{path.parent.name} {path.name[:6]}", "%Y-%m-%d %H%M%S").replace(
            tzinfo=_dt.timezone.utc)
    except ValueError:
        return None


def newest_whole(kind_dir: Path, *, look_back: int = 12) -> tuple[Path | None, list[Path]]:
    """The newest finished snapshot of one kind that is whole, and the newer ones that were not.

    The archive keeps a kind's files in day folders (``market/<kind>/<YYYY-MM-DD>/
    <HHMMSS>-<run>.jsonl.gz``): the newest day folder is looked in first, and the day
    before only when it holds nothing whole - never a walk and a stat of every file of
    the kind (block 26, section 4: 15,311 files, asked for 7 kinds every 30 s, 1.7 to
    2.6 s of the window's processor a minute, and again inside the pricing walk and
    every plan build).  The answer is the old walk's, file for file: the newest
    ``look_back`` finished files of the kind, newest first, the first whole one."""
    if not kind_dir.is_dir():
        return None, []
    skipped: list[Path] = []
    looked = 0
    for path in _newest_first(kind_dir):
        if looked >= look_back:
            return None, skipped
        looked += 1
        if is_whole(path):
            return path, skipped
        skipped.append(path)
    return None, skipped


#: A folder's listing, kept while the folder's own write time has not moved: a file
#: added, renamed or removed in it moves that time (block 26, section 4).
_LISTED: dict[str, tuple[int, list[tuple[str, bool]]]] = {}


def _newest_first(folder: Path) -> Iterator[Path]:
    """The finished data files under a folder, newest name first, a folder at a time:
    a day folder is listed only when every newer one has been gone through.  A folder
    is listed once (os.scandir, whose entries already know whether they are files) and
    listed again only when its own write time moved - never a stat per file."""
    import fnmatch
    import os

    from .shared import whole

    key = str(folder)
    try:
        stamp = os.stat(folder).st_mtime_ns
    except OSError:
        return
    held = _LISTED.get(key)
    if held is not None and held[0] == stamp:
        entries = held[1]
    else:
        try:
            with os.scandir(folder) as found:
                entries = sorted(((entry.path, entry.is_dir()) for entry in found
                                  if entry.is_dir() or (entry.is_file() and fnmatch.fnmatch(entry.name, "*.jsonl*")
                                                        and whole(entry.name))),
                                 reverse=True)
        except OSError:
            return
        _LISTED[key] = (stamp, entries)
    for path, is_dir in entries:
        if is_dir:
            yield from _newest_first(Path(path))
        else:
            yield Path(path)


def incomplete_words(skipped: Iterable[Path], used: Path | None) -> str:
    """"the 13:01 snapshot is incomplete; using 12:56", or "" when nothing was skipped."""
    skipped = list(skipped)
    if not skipped:
        return ""

    def clock(path: Path | None) -> str:
        at = snapshot_time(path) if path is not None else None
        return at.astimezone().strftime("%H:%M") if at is not None else "?"

    names = ", ".join(clock(p) for p in skipped)
    said = f"the {names} snapshot{'s are' if len(skipped) > 1 else ' is'} incomplete"
    return f"{said}; using {clock(used)}" if used is not None else f"{said}; no whole one to use"


def read_snapshot(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    header, rows, trailer = iter_snapshot(path)
    materialised = list(rows)
    return header, materialised, trailer


def archive_usage(root: Path) -> dict[str, dict[str, Any]]:
    """Bytes on disk per snapshot kind, broken down by day folder."""
    usage: dict[str, dict[str, Any]] = {}
    if not root.is_dir():
        return usage
    for kind_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        days: dict[str, int] = {}
        files = 0
        for day_dir in sorted(p for p in kind_dir.iterdir() if p.is_dir()):
            total = 0
            for file in day_dir.iterdir():
                if file.is_file():
                    total += file.stat().st_size
                    files += 1
            days[day_dir.name] = total
        usage[kind_dir.name] = {"bytes": sum(days.values()), "files": files, "days": days}
    return usage


def growth_report(root: Path, now: _dt.datetime) -> dict[str, Any]:
    """What the archive costs per day and what a year would cost at that rate.

    Today's folder is excluded from the per-day average - it is still
    filling up - unless it is the only day there is.
    """
    usage = archive_usage(root)
    today = now.strftime("%Y-%m-%d")
    report: dict[str, Any] = {"kinds": {}, "total_bytes": 0, "per_day_bytes": 0, "projected_year_bytes": 0}
    for kind, info in usage.items():
        full_days = {d: b for d, b in info["days"].items() if d != today} or dict(info["days"])
        per_day = sum(full_days.values()) / max(1, len(full_days))
        report["kinds"][kind] = {
            "bytes": info["bytes"],
            "files": info["files"],
            "days_recorded": len(info["days"]),
            "per_day_bytes": per_day,
            "latest_day": max(info["days"]) if info["days"] else None,
            "latest_day_bytes": info["days"][max(info["days"])] if info["days"] else 0,
            "projected_year_bytes": per_day * 365,
        }
        report["total_bytes"] += info["bytes"]
        report["per_day_bytes"] += per_day
    report["projected_year_bytes"] = report["per_day_bytes"] * 365
    return report


def human_bytes(value: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(value) < 1024 or unit == "TB":
            return f"{value:,.0f} {unit}" if unit == "B" else f"{value:,.1f} {unit}"
        value /= 1024
    return f"{value:,.1f} TB"


__all__ = [
    "SnapshotWriter", "iter_snapshot", "read_snapshot", "archive_usage", "growth_report",
    "human_bytes", "HEADER_KEY", "TRAILER_KEY", "PART_SUFFIX",
]
