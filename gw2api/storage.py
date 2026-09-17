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
import logging
import os
import tempfile
import threading
import time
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


# --------------------------------------------------------------------------- #
# A save that is refused                                                      #
# --------------------------------------------------------------------------- #

#: How many times a refused rename is tried, and over how long.  On Windows a
#: rename over a file somebody is reading is refused outright - [WinError 5] -
#: and the reader is usually a window that lets go within a second.  On 16
#: September that refusal ended the recorder at 07:56:19 and the puller at
#: 09:34:41, each on its first try.
RENAME_TRIES = 10
RENAME_SECONDS = 5.0


def why_not(exc: BaseException) -> str:
    """The reason a write failed, short: "[WinError 5] Access is denied"."""
    if isinstance(exc, OSError):
        winerror = getattr(exc, "winerror", None)
        said = exc.strerror or str(exc)
        return f"[WinError {winerror}] {said}" if winerror else said
    return str(exc) or exc.__class__.__name__


@dataclass
class Trouble:
    """One place a program cannot write, since when, and why."""

    place: str
    file: str
    reason: str
    since: _dt.datetime
    last: _dt.datetime
    tries: int = 1

    def words(self) -> str:
        """"cannot write sweep-prices.json: [WinError 5] Access is denied, since 10:18"."""
        return f"cannot write {self.file}: {self.reason}, since {self.since.astimezone():%H:%M}"

    def to_dict(self) -> dict[str, Any]:
        return {"place": self.place, "file": self.file, "reason": self.reason,
                "since": self.since.isoformat(), "last": self.last.isoformat(),
                "tries": self.tries, "words": self.words()}


class WriteTroubles:
    """Every place this process could not write, until a write there works again.

    Kept per folder rather than per file: the archive writes a new file every
    five minutes, and "the archive folder is read-only" is one fault however many
    files it refuses.  A write that succeeds in the same folder is what heals it,
    so the next pass that can write takes the sentence away by itself.

    It never logs.  The logging handler reports its own failures here, and a
    registry that logged would be a loop.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: dict[str, Trouble] = {}

    @staticmethod
    def _key(place: str | os.PathLike[str]) -> str:
        return os.path.normcase(os.path.abspath(str(place)))

    def failed(self, path: str | os.PathLike[str], exc: BaseException, *,
               place: str | os.PathLike[str] | None = None,
               now: _dt.datetime | None = None) -> Trouble:
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        where = Path(place) if place is not None else Path(path).parent
        key = self._key(where)
        with self._lock:
            held = self._open.get(key)
            if held is None:
                held = self._open[key] = Trouble(str(where), Path(path).name, why_not(exc), now, now)
            else:
                held.file, held.reason, held.last = Path(path).name, why_not(exc), now
                held.tries += 1
            return held

    def written(self, place: str | os.PathLike[str]) -> bool:
        """A write in this folder worked.  True when that healed something."""
        key = self._key(place)
        with self._lock:
            if not self._open:
                return False
            return self._open.pop(key, None) is not None

    def blocked(self, place: str | os.PathLike[str]) -> Trouble | None:
        with self._lock:
            return self._open.get(self._key(place))

    def open(self) -> list[Trouble]:
        with self._lock:
            return sorted(self._open.values(), key=lambda t: t.since)

    def to_health(self) -> list[dict[str, Any]]:
        return [t.to_dict() for t in self.open()]

    def clear(self) -> None:
        with self._lock:
            self._open.clear()


#: The one registry for this process.  Every program's health file carries it.
TROUBLES = WriteTroubles()


def _replace_past_a_reader(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> bool:
    """Windows' ReplaceFileW: the one rename that goes through while another program is
    reading the target, as long as that program allowed deletes when it opened it.

    Measured on 17 September: with a reader that allows deletes, os.replace is refused
    ([WinError 5]) and ReplaceFileW succeeds; with an ordinary reader both are refused.
    A viewer reading the mirror once a minute made 33 of the publisher's saves retry in
    one night, so both halves are needed: compass.shared for the read, this for the save.
    """
    if os.name != "nt":
        return False
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        # WRITE_THROUGH, and never mind a merge or an ACL it could not carry over.
        if kernel32.ReplaceFileW(str(target), str(source), None, 0x1 | 0x2 | 0x4, None, None):
            return True
    except Exception:                                    # noqa: BLE001 - never worse than the retry below
        return False
    # It can do the swap and still report a failure (the copy it keeps could not be
    # removed).  If the file beside is gone and the target is there, the save landed.
    try:
        return not Path(source).exists() and Path(target).exists()
    except OSError:
        return False


def replace_patiently(source: str | os.PathLike[str], target: str | os.PathLike[str], *,
                      tries: int = RENAME_TRIES, seconds: float = RENAME_SECONDS,
                      log: Any = None) -> None:
    """``os.replace``, tried again while somebody else holds the target.

    Only a refusal is worth waiting for.  A folder that has gone read-only or a
    disk that is full refuses the write before it ever reaches the rename, and
    waiting does not change either; a missing source is a bug and says so at
    once.  Each retry is a line in the log, so a slow save is visible; the last
    refusal is raised for the caller to write down.
    """
    log = log or logging.getLogger("gw2api.storage")
    pause = seconds / max(1, tries - 1)
    for attempt in range(1, tries + 1):
        try:
            os.replace(source, target)
        except PermissionError as exc:
            if _replace_past_a_reader(source, target):
                return                                   # a reader had it open; the save still landed
            if attempt == tries:
                log.error("save refused %s", _fields(file=Path(target).name, tries=tries,
                                                     reason=why_not(exc)))
                raise
            log.info("save retried %s", _fields(file=Path(target).name, attempt=attempt, of=tries,
                                                 reason=why_not(exc)))
            time.sleep(pause)
            continue
        if attempt > 1:
            log.info("save landed %s", _fields(file=Path(target).name, attempt=attempt, of=tries))
        return


def _fields(**values: Any) -> str:
    return " ".join(f"{k}={v}" for k, v in values.items() if v not in (None, ""))


def temporary_beside(path: Path, suffix: str = ".tmp") -> Path:
    """A temporary name that says which file it belongs to.

    ``projects.json.8f2k1c.tmp``, never ``tmp8f2k1c.tmp``: a leftover that names
    its file can be read back when the file itself is cut short, and one that
    does not can only be thrown away.
    """
    handle = tempfile.NamedTemporaryFile("wb", dir=str(path.parent), prefix=f"{path.name}.",
                                         suffix=suffix, delete=False)
    handle.close()
    return Path(handle.name)


def write_json_atomically(path: Path, payload: Mapping[str, Any]) -> Path:
    """Write via a temporary file and rename, so a crash cannot truncate it.

    A refused rename is tried again for five seconds.  A write that still fails
    is written down in :data:`TROUBLES` - the program's health file carries it -
    and raised, with the temporary file taken away so nothing half is left
    lying beside the real one.
    """
    path = Path(path)
    tmp: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = temporary_beside(path)
        with tmp.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, default=str)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        replace_patiently(tmp, path)
    except OSError as exc:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        TROUBLES.failed(path, exc)
        raise
    TROUBLES.written(path.parent)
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
    #: How long the output file was when this progress was saved.  A sweep killed
    #: after writing a chunk and before saving that it had is resumed from here:
    #: the chunk is fetched again, so what was written of it is cut off first.
    part_bytes: int = 0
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
    "replace_patiently", "temporary_beside", "why_not", "Trouble", "WriteTroubles", "TROUBLES",
    "RENAME_TRIES", "RENAME_SECONDS",
    "write_health", "read_health", "health_path",
    "retention_candidates", "delete_files", "HEALTH_FILENAME",
]
