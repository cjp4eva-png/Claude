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
    #: Last time anything actually consulted the upstream about this source and
    #: found nothing to do - the file on the NAS stat'd and unchanged, the game
    #: build asked and the same.  Kept apart from ``last_verified``, which means
    #: a whole copy was fetched and compared.  Without it a source that is
    #: looked at daily reads as older every day and never stops being overdue.
    last_checked: str | None = None
    adopted_at: str | None = None
    #: For a dataset Compass builds out of other data: which version of the
    #: building code made this copy.  A copy built by older code is due at the
    #: next pass whatever the clocks say - otherwise a change to the rules waits
    #: for the calendar, which is how correction 9's legendary list sat a day on
    #: disk under the rules it had just replaced.  None for a dataset that is
    #: simply fetched: nothing of ours decides what is in it.
    builder_version: int | None = None
    record_counts: dict[str, int] = field(default_factory=dict)
    #: Sub-counts that fell away at the last refresh - "on the wiki with no item
    #: yet 1 -> 0" - kept beside the copy because a count that goes is worth
    #: seeing even when its going is the data getting better (block 5, section 3).
    notes: list[str] = field(default_factory=list)
    #: A refreshed copy held back for review: file, content_hash,
    #: upstream_version, bytes, record_counts, fetched_at, changes[].
    pending: dict[str, Any] | None = None
    failure_reason: str | None = None
    failed_at: str | None = None
    #: The last failure's game build, the code that failed (its builder version) and how - "refused" or "failed" -
    #: so a source can wait for the next game update instead of trying every hour (block 44, section 1(h)).
    failed_under: dict[str, Any] | None = None

    @property
    def has_copy(self) -> bool:
        return bool(self.file)

    def age_days(self, now: _dt.datetime) -> float | None:
        """Days since anyone last looked, by whatever means.

        A look that found nothing to do counts: a file stat'd on the NAS and
        found unchanged says as much about how current this is as a whole copy
        fetched and compared, and costs a thousandth as much.
        """
        stamps = [parse_time(self.last_checked), parse_time(self.last_verified),
                  parse_time(self.fetched_at)]
        latest = max((s for s in stamps if s is not None), default=None)
        if latest is None:
            return None
        return max(0.0, (now - latest).total_seconds() / 86400.0)

    def to_dict(self) -> dict[str, Any]:
        out = dict(self.__dict__)
        out["record_counts"] = dict(self.record_counts)
        out["notes"] = list(self.notes)
        out["pending"] = dict(self.pending) if self.pending else None
        return out

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "SourceEntry":
        known = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
        data = {k: v for k, v in raw.items() if k in known}
        data.setdefault("name", "")
        if data.get("record_counts") is None:
            data["record_counts"] = {}
        if data.get("notes") is None:
            data["notes"] = []
        return cls(**data)


class Manifest:
    """The manifest file: load, look up, update, save atomically."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        sources: Mapping[str, SourceEntry] | None = None,
        *,
        generated_at: str | None = None,
        game_build: int | None = None,
        game_update: Mapping[str, Any] | None = None,
    ) -> None:
        self.path = Path(path)
        self.sources: dict[str, SourceEntry] = dict(sources or {})
        self.generated_at = generated_at
        #: The game build the refresh last saw.  Compared with each entry's own
        #: build to say which datasets are from before the update.
        self.game_build = game_build
        #: The last build change seen: ``{"build", "previous", "seen_at"}``.
        #: Kept after every dataset has caught up, because "the game updated on
        #: Tuesday" is worth knowing for longer than the refresh takes.
        self.game_update: dict[str, Any] | None = dict(game_update) if game_update else None

    def note_game_build(self, build: int | None, now: _dt.datetime, *, catching_up: bool = False) -> bool:
        """Record the build, and whether this is the first sight of a change.

        The build a dataset was taken under is on its own entry, so the first
        time this is ever called there is a build to compare against even though
        nothing has been written here yet.

        ``catching_up``: the last change's datasets have not all caught up yet.
        Then the first change's time stays on record as ``first_seen_at``, so the
        week of daily refreshes counts from the update the owner saw first - two
        builds in an hour used to restart it from the second.
        """
        if build is None:
            return False
        known = self.game_build
        if known is None:
            builds = [e.game_build for e in self.sources.values() if e.game_build]
            known = max(builds) if builds else None
        self.game_build = int(build)
        if known is None or int(build) == int(known):
            return False
        before = self.game_update or {}
        first = (before.get("first_seen_at") or before.get("seen_at")) if catching_up else None
        self.game_update = {"build": int(build), "previous": int(known), "seen_at": _iso(now),
                            "first_seen_at": first or _iso(now)}
        return True

    @property
    def first_change_seen_at(self) -> str | None:
        """When the update whose catch-up is under way was first seen."""
        update = self.game_update or {}
        return update.get("first_seen_at") or update.get("seen_at")

    @property
    def updated_on(self) -> str | None:
        """When the game last updated, as the screens word it."""
        return (self.game_update or {}).get("seen_at")

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> "Manifest":
        """A missing manifest is an empty one.  A cut one is read from its last good copy.

        On 16 September a manifest cut in half stopped every refresh pass with
        "rename it aside and run refresh --force" - a remedy that re-fetches every
        dataset, for a file that had a whole version an hour before.  Every save
        now keeps ``manifest.json.last-good`` beside it; a manifest that does not
        read is taken from that copy, and ``problem`` says so for the refresh
        job's row.  Only with no whole copy anywhere is it an error.
        """
        from gw2api.observability import get_logger

        from .wholefile import read_whole

        target = Path(path)
        if not target.is_file():
            return cls(target)
        read = read_whole(target, what="the reference manifest", log=get_logger("reference"))
        raw = read.data
        if read.broken and not read.usable:
            raise ManifestError(
                f"The reference manifest at {target} could not be read ({read.broken}), and no "
                f"whole copy of it was found beside it.",
                "Nothing refreshes until it reads.  From now on a whole copy is kept beside it "
                "(manifest.json.last-good) after every save.",
            )
        if not isinstance(raw, dict) or not isinstance(raw.get("sources", {}), dict):
            raise ManifestError(
                f"The reference manifest at {target} does not have the expected shape.",
                "Nothing refreshes until it reads; the last good copy beside it is used when there is one.",
            )
        sources = {
            name: SourceEntry.from_dict({**entry, "name": name})
            for name, entry in raw.get("sources", {}).items()
            if isinstance(entry, dict)
        }
        manifest = cls(target, sources, generated_at=raw.get("generated_at"),
                       game_build=raw.get("game_build"), game_update=raw.get("game_update"))
        manifest.problem = read.words("the reference manifest")
        return manifest

    #: "the reference manifest is unreadable since 09:55; the copy from 09:41 is
    #: being used", when it was read from a copy; "" when it read.
    problem: str = ""

    def get(self, name: str) -> SourceEntry | None:
        return self.sources.get(name)

    def set(self, entry: SourceEntry) -> SourceEntry:
        self.sources[entry.name] = entry
        return entry

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "game_build": self.game_build,
            "game_update": dict(self.game_update) if self.game_update else None,
            "sources": {name: entry.to_dict() for name, entry in sorted(self.sources.items())},
        }

    def save(self, now: _dt.datetime | None = None) -> Path:
        """Save it whole, with ``manifest.json.last-good`` beside it."""
        from .wholefile import save_whole

        self.generated_at = _iso(now) or self.generated_at
        path = save_whole(self.path, self.to_dict())
        self.problem = ""
        return path


__all__ = ["Manifest", "SourceEntry", "ManifestError", "STATUSES", "MANIFEST_FILENAME", "parse_time"]
