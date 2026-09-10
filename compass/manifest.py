"""``reference/manifest.json`` - the single source of truth for what is loaded.

Every screen that depends on a dataset must be able to say which version it
is using and when it was fetched.  The manifest is that answer, one entry per
source, written atomically so a crash mid-write can never leave it half
there.  It is also the health signal: a source that is ``stale`` or
``needs_review`` says so here first.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from gw2api.errors import GW2Error
from gw2api.storage import write_json_atomically

MANIFEST_FILENAME = "manifest.json"

#: The four states the spec names.  A source that has never been loaded has
#: no entry at all - "never looked" stays distinguishable from "looked and
#: failed".
STATUSES: tuple[str, ...] = ("current", "stale", "needs_review", "failed")


class ManifestError(GW2Error):
    """The manifest could not be read.  Carries a remedy, like SettingsError."""

    def __init__(self, problem: str, remedy: str) -> None:
        self.problem = problem
        self.remedy = remedy
        super().__init__(f"{problem}\n\nWhat to do: {remedy}")


def _iso(value: _dt.datetime | None) -> str | None:
    return value.isoformat() if value else None


def parse_time(value: str | None) -> _dt.datetime | None:
    if not value:
        return None
    try:
        parsed = _dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)


@dataclass
class SourceEntry:
    """What the manifest knows about one source."""

    name: str
    status: str = "failed"
    confidence: str = "curated"
    kind: str = ""                       # local_file | http | ...
    origin: str = ""                     # where the live copy was fetched from
    file: str | None = None              # live copy, relative to the reference folder
    upstream_version: str | None = None
    #: For ArenaNet datasets: the game build and schema that produced the copy.
    game_build: int | None = None
    schema_version: str | None = None
    content_hash: str | None = None
    bytes: int | None = None
    fetched_at: str | None = None        # when the live copy was fetched
    last_verified: str | None = None     # last time a fetch confirmed it current
    adopted_at: str | None = None
    record_counts: dict[str, int] = field(default_factory=dict)
    #: A refreshed copy held back for review: file, content_hash,
    #: upstream_version, bytes, record_counts, fetched_at, changes[].
    pending: dict[str, Any] | None = None
    failure_reason: str | None = None
    failed_at: str | None = None

    @property
    def has_copy(self) -> bool:
        return bool(self.file)

    def age_days(self, now: _dt.datetime) -> float | None:
        """Days since the live copy was last confirmed current."""
        stamp = parse_time(self.last_verified) or parse_time(self.fetched_at)
        if stamp is None:
            return None
        return max(0.0, (now - stamp).total_seconds() / 86400.0)

    def to_dict(self) -> dict[str, Any]:
        out = dict(self.__dict__)
        out["record_counts"] = dict(self.record_counts)
        out["pending"] = dict(self.pending) if self.pending else None
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "SourceEntry":
        known = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
        data = {k: v for k, v in raw.items() if k in known}
        data.setdefault("name", "")
        if data.get("record_counts") is None:
            data["record_counts"] = {}
        return cls(**data)


class Manifest:
    """The manifest file: load, look up, update, save atomically."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        sources: Mapping[str, SourceEntry] | None = None,
        *,
        generated_at: str | None = None,
    ) -> None:
        self.path = Path(path)
        self.sources: dict[str, SourceEntry] = dict(sources or {})
        self.generated_at = generated_at

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> "Manifest":
        """A missing manifest is an empty one.  A corrupt one is an error with a remedy."""
        target = Path(path)
        if not target.is_file():
            return cls(target)
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ManifestError(
                f"The reference manifest at {target} could not be read ({exc}).",
                f"Rename it aside (for example to manifest.broken.json) and run "
                f"'python -m compass refresh --force' to rebuild it from the sources.",
            ) from exc
        if not isinstance(raw, dict) or not isinstance(raw.get("sources", {}), dict):
            raise ManifestError(
                f"The reference manifest at {target} does not have the expected shape.",
                "Rename it aside and run 'python -m compass refresh --force' to rebuild it.",
            )
        sources = {
            name: SourceEntry.from_dict({**entry, "name": name})
            for name, entry in raw.get("sources", {}).items()
            if isinstance(entry, dict)
        }
        return cls(target, sources, generated_at=raw.get("generated_at"))

    def get(self, name: str) -> SourceEntry | None:
        return self.sources.get(name)

    def set(self, entry: SourceEntry) -> SourceEntry:
        self.sources[entry.name] = entry
        return entry

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "sources": {name: entry.to_dict() for name, entry in sorted(self.sources.items())},
        }

    def save(self, now: _dt.datetime | None = None) -> Path:
        self.generated_at = _iso(now) or self.generated_at
        return write_json_atomically(self.path, self.to_dict())


__all__ = ["Manifest", "SourceEntry", "ManifestError", "STATUSES", "MANIFEST_FILENAME", "parse_time"]
