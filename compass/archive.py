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
    """
    header: dict[str, Any] = {}
    trailer: dict[str, Any] = {"complete": False}
    handle = open_text(path)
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
        except EOFError:
            trailer["truncated"] = True     # a compressed file cut short mid-write
        finally:
            handle.close()

    return header, rows(), trailer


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
