"""The refresh pipeline: plan -> fetch -> validate -> stage -> diff -> adopt -> record.

Implemented once; every source plugs in by saying how to *fetch* itself into
a staging folder and how to *validate* what arrived.  The pipeline owns the
parts that must never be skipped:

* a fetch that fails leaves the existing copy in place and marks it stale;
* a dataset whose record counts collapse is rejected, not adopted;
* the live copy is replaced by an atomic rename, never written in place;
* sources marked ``auto_adopt: false`` stop at ``needs_review`` and change
  nothing until a person says so;
* every outcome lands in the manifest and in the log.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import os
import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from gw2api.clock import Clock, SystemClock
from gw2api.errors import GW2Error
from gw2api.observability import fields, get_logger
from gw2api.settings import Settings

from .manifest import MANIFEST_FILENAME, Manifest, SourceEntry, parse_time

STAGING_DIRNAME = "staging"
PENDING_SUFFIX = ".pending"


class RefreshError(GW2Error):
    """A refresh could not proceed for a reason the operator must act on."""


@dataclass
class Fetched:
    """What a source's ``fetch`` hands back: a file in staging, and where it came from."""

    path: Path
    origin: str
    upstream_version: str | None = None


@dataclass
class Validation:
    """What a source's ``validate`` found: counts, version, and anything wrong."""

    counts: dict[str, int] = field(default_factory=dict)
    version: str | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


class ReferenceSource(ABC):
    """One dataset.  Subclasses say how to fetch and how to validate."""

    #: Must match an entry in ``gw2api.settings.KNOWN_REFERENCE_SOURCES``.
    name: str = ""
    #: local_file | http | wiki ...
    kind: str = ""
    #: confirmed | curated | estimated - the provenance stamped on every record.
    confidence: str = "curated"
    #: One line, for the status screen.
    description: str = ""
    #: Name of the live copy inside ``reference/<name>/``.
    live_filename: str = ""

    @abstractmethod
    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        """Obtain the dataset and write it under ``staging``.  Raise on failure."""

    @abstractmethod
    def validate(self, path: Path) -> Validation:
        """Parse the staged file and report counts.  Raise or return problems."""

    def diff(self, old: Path, new: Path) -> list[str]:
        """A short, human-readable sample of what changed.  Optional."""
        return []


@dataclass
class RefreshOutcome:
    """What one refresh did, in the words the operator needs."""

    source: str
    action: str            # adopted | unchanged | needs_review | rejected | failed | not_due
    message: str
    counts: dict[str, int] = field(default_factory=dict)
    previous_counts: dict[str, int] = field(default_factory=dict)
    changes: list[str] = field(default_factory=list)
    version: str | None = None
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        """False only when something needs the operator's attention."""
        return self.action in ("adopted", "unchanged", "needs_review", "not_due")

    @property
    def problem(self) -> bool:
        return self.action in ("rejected", "failed")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return f"sha256:{digest.hexdigest()}"


def count_changes(old: dict[str, int], new: dict[str, int]) -> list[str]:
    lines = []
    for key in sorted(set(old) | set(new)):
        before, after = old.get(key), new.get(key)
        if before != after:
            lines.append(f"{key}: {before if before is not None else '-'} -> {after if after is not None else '-'}")
    return lines


class ReferenceStore:
    """The reference folder, its manifest, and the refresh pipeline over them."""

    def __init__(
        self,
        settings: Settings,
        sources: Iterable[ReferenceSource],
        *,
        clock: Clock | None = None,
        logger: Any = None,
    ) -> None:
        self.settings = settings
        self.root = Path(settings.reference.directory)
        self.sources: dict[str, ReferenceSource] = {s.name: s for s in sources}
        self.clock = clock or SystemClock()
        self.log = logger or get_logger("reference")
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest = Manifest.load(self.root / MANIFEST_FILENAME)

    # ------------------------------------------------------------- layout --

    def source_dir(self, name: str) -> Path:
        return self.root / name

    def live_path(self, source: ReferenceSource) -> Path:
        return self.source_dir(source.name) / source.live_filename

    def pending_path(self, source: ReferenceSource) -> Path:
        return self.source_dir(source.name) / (source.live_filename + PENDING_SUFFIX)

    def staging_dir(self, name: str) -> Path:
        return self.source_dir(name) / STAGING_DIRNAME

    def source_named(self, name: str) -> ReferenceSource:
        try:
            return self.sources[name]
        except KeyError:
            raise RefreshError(
                f"'{name}' is not a data source. The sources are: {', '.join(sorted(self.sources))}."
            ) from None

    # --------------------------------------------------------------- plan --

    def cadence_days(self, name: str) -> float:
        return float(self.settings.reference.cadence_days.get(name, 0))

    def auto_adopt(self, name: str) -> bool:
        return bool(self.settings.reference.auto_adopt.get(name, False))

    def is_due(self, name: str, now: _dt.datetime | None = None) -> tuple[bool, str]:
        """Should this source be refreshed now, and why / why not."""
        now = now or self.clock.now()
        entry = self.manifest.get(name)
        if entry is None or not entry.has_copy:
            return True, "never loaded"
        if entry.status in ("stale", "failed"):
            return True, f"marked {entry.status}"
        cadence = self.cadence_days(name)
        if entry.status == "needs_review":
            stamp = parse_time((entry.pending or {}).get("fetched_at"))
            age = (now - stamp).total_seconds() / 86400.0 if stamp else None
            if cadence > 0 and age is not None and age >= cadence:
                return True, "held-back copy is itself due for a refresh"
            return False, "an update is waiting for review"
        if cadence <= 0:
            return False, "refreshes only with --force"
        age = entry.age_days(now)
        if age is None or age >= cadence:
            return True, f"{age:.0f} days old, refreshed every {cadence:g}" if age is not None else "age unknown"
        return False, f"{age:.0f} days old, refreshed every {cadence:g}"

    def overdue(self, entry: SourceEntry, now: _dt.datetime) -> bool:
        cadence = self.cadence_days(entry.name)
        age = entry.age_days(now)
        return entry.status == "current" and cadence > 0 and age is not None and age >= cadence

    # ------------------------------------------------------------ refresh --

    def refresh_all(self, names: Sequence[str] = (), *, force: bool = False) -> list[RefreshOutcome]:
        chosen = [self.source_named(n) for n in names] if names else list(self.sources.values())
        return [self.refresh(source, force=force) for source in chosen]

    def refresh(self, source: ReferenceSource | str, *, force: bool = False) -> RefreshOutcome:
        if isinstance(source, str):
            source = self.source_named(source)
        name = source.name
        now = self.clock.now()
        started = self.clock.monotonic()
        entry = self.manifest.get(name)
        if entry is None:
            entry = self.manifest.set(SourceEntry(name=name, kind=source.kind, confidence=source.confidence))
        entry.kind = entry.kind or source.kind
        entry.confidence = source.confidence

        # 1. plan
        due, why = self.is_due(name, now)
        if not due and not force:
            self.log.info("refresh skipped %s", fields(source=name, reason=why))
            return RefreshOutcome(name, "not_due", why, counts=dict(entry.record_counts))

        # 2. fetch - into staging, never anywhere near the live copy
        staging = self.staging_dir(name)
        self._reset_staging(staging)
        self.log.info("refresh start %s", fields(source=name, reason="forced" if force and not due else why))
        try:
            fetched = source.fetch(staging, self.settings)
        except Exception as exc:  # noqa: BLE001 - every failure is a recorded outcome
            return self._failure(entry, staging, f"could not fetch: {exc}", now, started)

        # 3. validate
        try:
            validation = source.validate(fetched.path)
        except Exception as exc:  # noqa: BLE001
            validation = Validation(problems=[f"could not read the fetched file: {exc}"])
        problems = list(validation.problems)
        threshold = self.settings.reference.collapse_threshold
        if entry.has_copy:
            for key, before in entry.record_counts.items():
                after = validation.counts.get(key)
                if after is not None and before > 0 and after < before * threshold:
                    problems.append(
                        f"record count collapsed: {key} {before} -> {after} "
                        f"(below {threshold:.0%} of the current copy)"
                    )
        if problems:
            return self._failure(
                entry, staging, "rejected as invalid: " + "; ".join(problems), now, started,
                rejected=True, counts=validation.counts,
            )

        # 4/5. stage + diff
        content_hash = sha256_of(fetched.path)
        size = fetched.path.stat().st_size
        version = fetched.upstream_version or validation.version
        live = self.live_path(source)
        seconds = self.clock.monotonic() - started

        if entry.has_copy and content_hash == entry.content_hash:
            entry.last_verified = now.isoformat()
            entry.status = "current"
            entry.failure_reason = None
            entry.failed_at = None
            if entry.pending:
                # Upstream now matches what we already serve: nothing to review.
                self._discard_pending(source, entry, "upstream matches the live copy again")
            self._reset_staging(staging, remove=True)
            self._save()
            self.log.info("refresh unchanged %s", fields(source=name, version=version, seconds=round(seconds, 1)))
            return RefreshOutcome(name, "unchanged", "already current", counts=dict(entry.record_counts),
                                  previous_counts=dict(entry.record_counts), version=version, seconds=seconds)

        changes = count_changes(entry.record_counts, validation.counts) if entry.has_copy else []
        if entry.has_copy and live.is_file():
            try:
                changes.extend(source.diff(live, fetched.path))
            except Exception as exc:  # noqa: BLE001 - a diff is a courtesy, not a gate
                changes.append(f"(could not compute a detailed diff: {exc})")
        for line in changes:
            self.log.info("refresh diff %s", fields(source=name, change=line))

        # 6. adopt - or hold for review
        if entry.has_copy and not self.auto_adopt(name):
            pending = self.pending_path(source)
            os.replace(fetched.path, pending)
            entry.pending = {
                "file": str(pending.relative_to(self.root)),
                "content_hash": content_hash,
                "upstream_version": version,
                "bytes": size,
                "record_counts": dict(validation.counts),
                "fetched_at": now.isoformat(),
                "origin": fetched.origin,
                "changes": changes,
            }
            entry.status = "needs_review"
            entry.failure_reason = None
            entry.failed_at = None
            self._reset_staging(staging, remove=True)
            self._save()
            self.log.warning(
                "refresh needs review %s",
                fields(source=name, version=version, changes=len(changes),
                       note="auto_adopt is off; run 'python -m compass review " + name + "'"),
            )
            return RefreshOutcome(name, "needs_review", "held back for review - run 'review' then 'adopt'",
                                  counts=validation.counts, previous_counts=dict(entry.record_counts),
                                  changes=changes, version=version, seconds=seconds)

        try:
            live.parent.mkdir(parents=True, exist_ok=True)
            os.replace(fetched.path, live)
        except OSError as exc:
            return self._failure(
                entry, staging,
                f"could not put the new copy in place ({exc}); is the current file open in another program?",
                now, started,
            )
        previous = dict(entry.record_counts)
        self._apply(entry, live, content_hash, size, version, validation.counts, fetched.origin, now)
        if entry.pending:
            self._discard_pending(source, entry, "a newer copy was adopted")
        self._reset_staging(staging, remove=True)
        self._save()
        self.log.info(
            "refresh adopted %s",
            fields(source=name, version=version, bytes=size, seconds=round(seconds, 1),
                   **{f"count_{k}": v for k, v in validation.counts.items()}),
        )
        return RefreshOutcome(name, "adopted", "loaded" if not previous else "updated",
                              counts=validation.counts, previous_counts=previous,
                              changes=changes, version=version, seconds=seconds)

    # ------------------------------------------------------------- review --

    def adopt_pending(self, name: str) -> RefreshOutcome:
        source = self.source_named(name)
        entry = self.manifest.get(name)
        if entry is None or not entry.pending:
            return RefreshOutcome(name, "failed", "nothing is waiting for review")
        pending = self.root / entry.pending["file"]
        if not pending.is_file():
            entry.pending = None
            entry.status = "current" if entry.has_copy else "failed"
            self._save()
            return RefreshOutcome(name, "failed", "the held-back file is missing; run refresh again")
        now = self.clock.now()
        live = self.live_path(source)
        previous = dict(entry.record_counts)
        changes = list(entry.pending.get("changes") or [])
        os.replace(pending, live)
        info = entry.pending
        self._apply(entry, live, info["content_hash"], info.get("bytes"), info.get("upstream_version"),
                    dict(info.get("record_counts") or {}), info.get("origin", entry.origin), now)
        entry.pending = None
        self._save()
        self.log.info("adopted %s", fields(source=name, version=entry.upstream_version, by="operator"))
        return RefreshOutcome(name, "adopted", "held-back copy is now in use",
                              counts=dict(entry.record_counts), previous_counts=previous,
                              changes=changes, version=entry.upstream_version)

    def reject_pending(self, name: str) -> RefreshOutcome:
        source = self.source_named(name)
        entry = self.manifest.get(name)
        if entry is None or not entry.pending:
            return RefreshOutcome(name, "failed", "nothing is waiting for review")
        self._discard_pending(source, entry, "rejected by the operator")
        entry.status = "current" if entry.has_copy else "failed"
        self._save()
        return RefreshOutcome(name, "unchanged", "held-back copy discarded; the current copy stays in use",
                              counts=dict(entry.record_counts))

    # ------------------------------------------------------------- status --

    def status_rows(self, now: _dt.datetime | None = None) -> list[dict[str, Any]]:
        """One row per known source, whether or not it has ever been loaded."""
        now = now or self.clock.now()
        rows = []
        for name, source in sorted(self.sources.items()):
            entry = self.manifest.get(name)
            live = self.live_path(source)
            row: dict[str, Any] = {
                "source": name,
                "description": source.description,
                "confidence": source.confidence,
                "cadence_days": self.cadence_days(name),
                "auto_adopt": self.auto_adopt(name),
            }
            if entry is None or not entry.has_copy:
                row.update(status="never loaded", overdue=False, file_present=False,
                           failure_reason=entry.failure_reason if entry else None)
                rows.append(row)
                continue
            row.update(
                status=entry.status,
                overdue=self.overdue(entry, now),
                file_present=live.is_file(),
                version=entry.upstream_version,
                fetched_at=entry.fetched_at,
                last_verified=entry.last_verified,
                age_days=entry.age_days(now),
                record_counts=dict(entry.record_counts),
                origin=entry.origin,
                failure_reason=entry.failure_reason,
                pending=dict(entry.pending) if entry.pending else None,
            )
            rows.append(row)
        return rows

    # ----------------------------------------------------------- internals --

    def _apply(self, entry: SourceEntry, live: Path, content_hash: str, size: int | None,
               version: str | None, counts: dict[str, int], origin: str, now: _dt.datetime) -> None:
        entry.file = str(live.relative_to(self.root))
        entry.content_hash = content_hash
        entry.bytes = size
        entry.upstream_version = version
        entry.record_counts = dict(counts)
        entry.origin = origin
        entry.fetched_at = now.isoformat()
        entry.last_verified = now.isoformat()
        entry.adopted_at = now.isoformat()
        entry.status = "current"
        entry.failure_reason = None
        entry.failed_at = None

    def _failure(self, entry: SourceEntry, staging: Path, reason: str, now: _dt.datetime,
                 started: float, *, rejected: bool = False, counts: dict[str, int] | None = None) -> RefreshOutcome:
        """Keep the existing copy, say why the new one was not used, carry on."""
        entry.failure_reason = reason
        entry.failed_at = now.isoformat()
        if entry.has_copy:
            entry.status = "needs_review" if entry.pending else "stale"
        else:
            entry.status = "failed"
        self._reset_staging(staging, remove=True)
        self._save()
        seconds = self.clock.monotonic() - started
        note = "existing copy kept" if entry.has_copy else "nothing loaded"
        self.log.warning("refresh %s %s", "rejected" if rejected else "failed",
                         fields(source=entry.name, reason=reason, note=note, seconds=round(seconds, 1)))
        message = f"{reason} ({note})"
        return RefreshOutcome(entry.name, "rejected" if rejected else "failed", message,
                              counts=dict(counts or {}), previous_counts=dict(entry.record_counts), seconds=seconds)

    def _discard_pending(self, source: ReferenceSource, entry: SourceEntry, why: str) -> None:
        pending = self.root / entry.pending["file"] if entry.pending else None
        if pending is not None and pending.is_file():
            pending.unlink()
        entry.pending = None
        self.log.info("pending copy discarded %s", fields(source=source.name, reason=why))

    @staticmethod
    def _reset_staging(staging: Path, *, remove: bool = False) -> None:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        if not remove:
            staging.mkdir(parents=True, exist_ok=True)

    def _save(self) -> None:
        self.manifest.save(self.clock.now())


__all__ = [
    "ReferenceSource", "ReferenceStore", "RefreshOutcome", "RefreshError",
    "Fetched", "Validation", "sha256_of", "count_changes",
]
