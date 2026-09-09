"""Where observations, sweep progress and the health signal are kept.

Three deliberately boring choices:

* observations are written as **append-only JSONL**, one file per sweep run, so
  an interrupted run leaves valid data behind rather than a half-written blob;
* sweep progress lives in a small JSON file per endpoint, so a sweep that is
  interrupted halfway continues instead of starting over;
* nothing here deletes anything on its own.  Retention is a *listing* by
  default; deletion happens only when the operator turns it on in the config
  **and** confirms on the command line.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .clock import Clock, SystemClock
from .settings import Settings

HEALTH_FILENAME = "health.json"


def _slug(endpoint: str) -> str:
    return endpoint.strip("/").replace("/", "-")


def fingerprint(ids: Sequence[Any], chunk_size: int) -> str:
    """Identifies a unit of work, so a resume never reuses the wrong progress."""
    digest = hashlib.sha256()
    digest.update(str(chunk_size).encode())
    for value in ids:
        digest.update(b"\x00")
        digest.update(str(value).encode())
    return digest.hexdigest()[:16]


def write_json_atomically(path: Path, payload: Mapping[str, Any]) -> Path:
    """Write via a temporary file and rename, so a crash cannot truncate it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=str(path.parent), delete=False, suffix=".tmp"
    )
    try:
        json.dump(payload, handle, indent=2, default=str)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    finally:
        handle.close()
    os.replace(handle.name, path)
    return path


def ensure_directories(settings: Settings) -> None:
    """Create the folders the config asks for, before anything needs them."""
    for directory in (
        settings.storage.directory,
        settings.storage.state_directory,
        settings.logging.directory,
        str(Path(settings.storage.gap_database).parent),
    ):
        Path(directory).mkdir(parents=True, exist_ok=True)


class ObservationWriter:
    """Append-only JSONL sink for one sweep run."""

    def __init__(
        self,
        directory: str | os.PathLike[str],
        endpoint: str,
        run_id: str,
        *,
        clock: Clock | None = None,
    ) -> None:
        self._clock = clock or SystemClock()
        day = self._clock.now().strftime("%Y-%m-%d")
        self.path = Path(directory) / _slug(endpoint) / day / f"{run_id[:12]}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.rows_written = 0

    def write(self, rows: Iterable[Mapping[str, Any]]) -> int:
        written = 0
        with self.path.open("a", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, default=str) + "\n")
                written += 1
        self.rows_written += written
        return written


@dataclass
class SweepState:
    """Progress through one sweep, saved after every chunk."""

    endpoint: str
    run_id: str
    started_at: str
    fingerprint: str
    chunk_size: int
    total_chunks: int
    total_ids: int
    completed_chunks: list[int] = field(default_factory=list)
    records_written: int = 0
    missing_ids: int = 0
    requests_spent: int = 0
    output_file: str | None = None
    finished_at: str | None = None

    @property
    def complete(self) -> bool:
        return self.finished_at is not None

    @property
    def remaining(self) -> int:
        return max(0, self.total_chunks - len(self.completed_chunks))

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "SweepState":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in raw.items() if k in known})


class StateStore:
    """One progress file per endpoint, so resuming is a file read."""

    def __init__(self, directory: str | os.PathLike[str]) -> None:
        self.directory = Path(directory)

    def path_for(self, endpoint: str) -> Path:
        return self.directory / f"sweep-{_slug(endpoint)}.json"

    def load(self, endpoint: str) -> SweepState | None:
        path = self.path_for(endpoint)
        if not path.is_file():
            return None
        try:
            return SweepState.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, TypeError, ValueError):
            # A corrupt progress file must not stop a sweep; the worst case is
            # that we redo work we had already done.
            return None

    def save(self, state: SweepState) -> Path:
        return write_json_atomically(self.path_for(state.endpoint), state.to_dict())

    def clear(self, endpoint: str) -> None:
        self.path_for(endpoint).unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# Health signal                                                               #
# --------------------------------------------------------------------------- #

def health_path(settings: Settings) -> Path:
    return Path(settings.storage.state_directory) / HEALTH_FILENAME


def write_health(settings: Settings, payload: Mapping[str, Any]) -> Path:
    return write_json_atomically(health_path(settings), payload)


def read_health(settings: Settings) -> dict[str, Any] | None:
    path = health_path(settings)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


# --------------------------------------------------------------------------- #
# Retention - listing by default, deleting only on request                    #
# --------------------------------------------------------------------------- #

@dataclass
class RetentionReport:
    older_than_days: int | None
    files: list[Path]
    total_bytes: int
    deleted: list[Path] = field(default_factory=list)

    @property
    def would_free_mb(self) -> float:
        return round(self.total_bytes / (1024 * 1024), 2)


def retention_candidates(
    settings: Settings, *, now: _dt.datetime | None = None
) -> RetentionReport:
    """Files older than the retention window.  Finds them; does not touch them."""
    days = settings.storage.retention_days
    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    if days is None:
        return RetentionReport(None, [], 0)
    cutoff = now - _dt.timedelta(days=days)
    root = Path(settings.storage.directory)
    found: list[Path] = []
    total = 0
    if root.is_dir():
        for path in sorted(root.rglob("*.jsonl")):
            stat = path.stat()
            modified = _dt.datetime.fromtimestamp(stat.st_mtime, tz=_dt.timezone.utc)
            if modified < cutoff:
                found.append(path)
                total += stat.st_size
    return RetentionReport(days, found, total)


def delete_files(report: RetentionReport, settings: Settings, *, confirmed: bool) -> RetentionReport:
    """Delete the listed files - only with config permission *and* confirmation.

    Two locks on the same door on purpose: an operator who has not thought
    about deletion cannot lose data by running the wrong command once.
    """
    if not settings.storage.allow_delete:
        raise PermissionError(
            "Deleting stored data is switched off. Set storage.allow_delete to true "
            "in the config file first, then run this command again."
        )
    if not confirmed:
        raise PermissionError(
            "Deleting stored data needs explicit confirmation. Add --yes to the command."
        )
    for path in report.files:
        path.unlink(missing_ok=True)
        report.deleted.append(path)
    return report


__all__ = [
    "ObservationWriter", "SweepState", "StateStore", "RetentionReport",
    "ensure_directories", "fingerprint", "write_json_atomically",
    "write_health", "read_health", "health_path",
    "retention_candidates", "delete_files", "HEALTH_FILENAME",
]
