"""Static-data cache with build-change invalidation.

Reference data - items, recipes, skins, currencies, professions, traits,
achievements - changes only when the game does.  ``/v2/build`` is one cheap
request that tells you whether that happened, so the cache policy is:

* cache static endpoints indefinitely,
* poll ``/v2/build``; when the build id changes, treat every static entry as
  **suspect** rather than deleting it - a stale answer plus a revalidation plan
  beats no answer,
* if the build id cannot be determined at all, fail *closed*: entries are
  suspect, and records minted while the build is unknown say so in their
  provenance rather than claiming confirmed.

Market data is never cached: the snapshot is the point.  ``commerce/transactions``
is the exception worth knowing - the server caches it for five minutes, so
polling faster spends budget on guaranteed-identical bytes.
"""

from __future__ import annotations

import datetime as _dt
import threading
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, MutableMapping

from .clock import Clock, SystemClock
from .config import CacheConfig

#: Endpoint families whose contents only change on a game build.
STATIC_ENDPOINTS: frozenset[str] = frozenset({
    "achievements", "achievements/categories", "achievements/groups", "colors",
    "currencies", "dungeons", "emblem", "finishers", "gliders", "guild/permissions",
    "guild/upgrades", "items", "itemstats", "legends", "mailcarriers", "maps",
    "masteries", "materials", "minis", "mounts/skins", "mounts/types", "novelties",
    "outfits", "pets", "professions", "pvp/amulets", "quaggans", "races", "raids",
    "recipes", "skills", "skins", "specializations", "titles", "traits", "worlds",
})

#: Never cached: the value *is* the timestamp.
VOLATILE_PREFIXES: tuple[str, ...] = (
    "commerce/", "account", "characters", "pvp/games", "pvp/standings", "wvw/matches",
)


def is_static(endpoint: str) -> bool:
    """True when a response may be reused until the game build changes."""
    endpoint = endpoint.strip("/")
    if endpoint.startswith(VOLATILE_PREFIXES):
        return False
    if endpoint in STATIC_ENDPOINTS:
        return True
    root = endpoint.split("/", 1)[0]
    return root in STATIC_ENDPOINTS


@dataclass
class CacheEntry:
    key: str
    payload: Any
    game_build: int | None
    stored_at: _dt.datetime
    validated_at: _dt.datetime
    last_modified: str | None = None
    stale: bool = False
    hits: int = 0
    schema_version: str = ""

    @property
    def fresh(self) -> bool:
        return not self.stale


class StaticCache:
    """Keyed store of static responses, invalidated by build id rather than TTL."""

    def __init__(self, config: CacheConfig | None = None, *, clock: Clock | None = None) -> None:
        self.config = config or CacheConfig()
        self._clock = clock or SystemClock()
        self._entries: MutableMapping[str, CacheEntry] = {}
        self._lock = threading.RLock()
        self.game_build: int | None = None
        self._build_checked_mono: float | None = None
        self.invalidations = 0
        self.hits = 0
        self.misses = 0
        self.revalidations = 0

    # -- build tracking -----------------------------------------------------

    @property
    def build_is_known(self) -> bool:
        return self.game_build is not None

    def build_check_due(self) -> bool:
        """Has the ``/v2/build`` reading aged out?"""
        with self._lock:
            if self._build_checked_mono is None:
                return True
            return (self._clock.monotonic() - self._build_checked_mono) >= self.config.build_poll_seconds

    def note_build(self, build_id: int | None) -> bool:
        """Record a ``/v2/build`` reading.  Returns True if the build changed.

        A changed build marks every cached entry suspect.  An *unknown* build
        (``None``, i.e. the build endpoint itself failed) also marks entries
        suspect: unknown build is not the same as unchanged build.
        """
        with self._lock:
            self._build_checked_mono = self._clock.monotonic()
            if build_id is None:
                if self.game_build is not None:
                    self.game_build = None
                    self._mark_all_stale_locked()
                    return True
                self._mark_all_stale_locked()
                return False
            changed = self.game_build is not None and build_id != self.game_build
            first_reading = self.game_build is None
            self.game_build = build_id
            if changed or (first_reading and self._entries):
                self._mark_all_stale_locked()
            return changed

    def _mark_all_stale_locked(self) -> None:
        if not self._entries:
            return
        for entry in self._entries.values():
            entry.stale = True
        self.invalidations += 1

    def invalidate_all(self) -> None:
        """Force revalidation of everything (e.g. after a schema bump)."""
        with self._lock:
            self._mark_all_stale_locked()

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    # -- entries ------------------------------------------------------------

    def get(self, key: str) -> CacheEntry | None:
        """Return the entry if any, stale or not.  The caller decides."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self.misses += 1
                return None
            entry.hits += 1
            self.hits += 1
            return entry

    def fresh_entry(self, key: str) -> CacheEntry | None:
        """Return the entry only if it is safe to serve without revalidating."""
        entry = self.get(key)
        if entry is None or entry.stale or not self.build_is_known:
            return None
        return entry

    def put(
        self,
        key: str,
        payload: Any,
        *,
        game_build: int | None,
        last_modified: str | None = None,
        schema_version: str = "",
    ) -> CacheEntry:
        now = self._clock.now()
        with self._lock:
            entry = CacheEntry(
                key=key,
                payload=payload,
                game_build=game_build,
                stored_at=now,
                validated_at=now,
                last_modified=last_modified,
                stale=False,
                schema_version=schema_version,
            )
            self._entries[key] = entry
            return entry

    def note_not_modified(self, key: str) -> CacheEntry | None:
        """A 304: cost one request, no parsing, and the entry is good again."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            entry.stale = False
            entry.validated_at = self._clock.now()
            entry.game_build = self.game_build
            self.revalidations += 1
            return entry

    def conditional_headers(self, key: str) -> dict[str, str]:
        """``If-Modified-Since`` for a stale entry we hope is still current."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None or not entry.last_modified:
                return {}
            return {"If-Modified-Since": entry.last_modified}

    def stale_keys(self) -> list[str]:
        with self._lock:
            return [k for k, e in self._entries.items() if e.stale]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "entries": len(self._entries),
                "stale": sum(1 for e in self._entries.values() if e.stale),
                "game_build": self.game_build,
                "build_known": self.build_is_known,
                "hits": self.hits,
                "misses": self.misses,
                "revalidations": self.revalidations,
                "invalidations": self.invalidations,
            }


def cache_key(endpoint: str, params: Mapping[str, Any] | None = None) -> str:
    """Stable key: endpoint plus sorted params, schema version included by caller."""
    if not params:
        return endpoint
    parts: Iterable[str] = (f"{k}={params[k]}" for k in sorted(params))
    return endpoint + "?" + "&".join(parts)


__all__ = [
    "StaticCache",
    "CacheEntry",
    "cache_key",
    "is_static",
    "STATIC_ENDPOINTS",
    "VOLATILE_PREFIXES",
]
