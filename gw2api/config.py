"""Client configuration.

The schema version is the single most consequential setting here, so it is a
config value with a validated floor rather than a literal sprinkled through the
request builder.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field, replace
from typing import Mapping

from .errors import ConfigError, SchemaVersionTooOldError

#: Schema at which recipes with *currency* ingredients start appearing in the
#: recipe index.  Below this, legendary crafting recipes silently vanish - the
#: exact recipes a crafting planner cares about most.
MINIMUM_SCHEMA_VERSION = "2022-03-23T19:00:00.000Z"

#: What we pin unless told otherwise.  Bumping this is a data-provenance event:
#: every stored record carries the schema that produced it, so a bump means
#: previously stored rows and new rows are no longer strictly comparable.
DEFAULT_SCHEMA_VERSION = MINIMUM_SCHEMA_VERSION

DEFAULT_BASE_URL = "https://api.guildwars2.com"

#: Milestones worth naming, for error messages and documentation.
SCHEMA_MILESTONES: Mapping[str, str] = {
    "2019-02-21T00:00:00.000Z": "characters gain last_modified (account-sync gating)",
    "2019-12-19T00:00:00.000Z": "characters gain buildtabs/equipmenttabs; equipment gains location/count/tabs",
    "2022-03-23T19:00:00.000Z": "recipes with currency ingredients appear in the index",
}

_ISO_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})"
    r"(?:[T ](?P<time>\d{2}:\d{2}:\d{2})(?:\.(?P<ms>\d{1,6}))?(?P<tz>Z|[+-]\d{2}:?\d{2})?)?$"
)


def parse_schema_version(value: str) -> _dt.datetime:
    """Parse a ``?v=`` schema stamp into a comparable UTC datetime."""
    if not isinstance(value, str) or not _ISO_RE.match(value.strip()):
        raise ConfigError(
            f"schema version {value!r} is not an ISO-8601 timestamp; "
            f"expected something like {DEFAULT_SCHEMA_VERSION!r}"
        )
    text = value.strip().replace(" ", "T")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = _dt.datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_dt.timezone.utc)
    return parsed.astimezone(_dt.timezone.utc)


@dataclass(frozen=True)
class RateLimitConfig:
    """Token bucket shape.  Matches the documented per-IP limit."""

    capacity: int = 300           # burst
    refill_per_second: float = 5.0  # 300/minute sustained
    #: Tokens each priority class must leave in the bucket.  Lower-priority work
    #: refuses to spend the last of the burst so an interactive question never
    #: queues behind a market sweep.
    reserves: Mapping[str, int] = field(
        default_factory=lambda: {
            "interactive": 0,
            "account_sync": 30,
            "market_sweep": 60,
            "backfill": 120,
        }
    )
    #: Cap on how long a single acquisition will wait for a token.
    max_wait_seconds: float = 300.0


@dataclass(frozen=True)
class RetryConfig:
    """Exponential backoff with full jitter: 1s, 2s, 4s, 8s, 16s."""

    max_attempts: int = 5
    base_delay: float = 1.0
    factor: float = 2.0
    max_delay: float = 16.0
    jitter: bool = True


@dataclass(frozen=True)
class KeyHealthConfig:
    """A key is never disabled on one error."""

    #: Consecutive failures required before a key can be called failed.
    failure_threshold: int = 3
    #: ...and they must span at least this long, so three retries in five
    #: seconds cannot kill a key that is merely being flaky.
    window_seconds: float = 15 * 60
    #: How long a suspect key waits before the next probe.
    suspect_retry_seconds: float = 60.0


@dataclass(frozen=True)
class CacheConfig:
    """Static data is cached until the game build changes; market data never is."""

    #: How long a cached ``/v2/build`` reading is trusted before re-polling.
    build_poll_seconds: float = 60.0
    #: How long the server caches commerce/transactions.  Polling faster than
    #: this spends budget for guaranteed-identical bytes.
    transactions_server_cache_seconds: float = 300.0
    #: Re-probe cadence for endpoints on the known-disabled list.
    disabled_reprobe_seconds: float = 7 * 24 * 3600
    enabled: bool = True


@dataclass(frozen=True)
class Config:
    """Everything the client needs that is not a secret."""

    schema_version: str = DEFAULT_SCHEMA_VERSION
    base_url: str = DEFAULT_BASE_URL
    #: Hard API limit on ``?ids=`` - requests above this are chunked.
    max_ids_per_request: int = 200
    page_size: int = 200
    timeout: float = 30.0
    user_agent: str = "gw2api-client/0.1 (+https://github.com/cjp4eva-png/Claude)"
    language: str | None = None
    rate_limit: RateLimitConfig = field(default_factory=RateLimitConfig)
    retry: RetryConfig = field(default_factory=RetryConfig)
    key_health: KeyHealthConfig = field(default_factory=KeyHealthConfig)
    cache: CacheConfig = field(default_factory=CacheConfig)
    #: Escape hatch for deliberately reproducing old stored data.  Off by
    #: default: an under-pinned client has holes it will never report.
    allow_old_schema: bool = False

    def __post_init__(self) -> None:
        parsed = parse_schema_version(self.schema_version)
        floor = parse_schema_version(MINIMUM_SCHEMA_VERSION)
        if parsed < floor and not self.allow_old_schema:
            raise SchemaVersionTooOldError(
                f"schema version {self.schema_version!r} is older than "
                f"{MINIMUM_SCHEMA_VERSION!r}: recipes with currency ingredients are "
                f"missing from the recipe index entirely at that schema, which puts "
                f"holes in exactly the legendary-crafting recipes a planner needs. "
                f"Pass allow_old_schema=True only to reproduce previously stored data."
            )
        if self.max_ids_per_request < 1 or self.max_ids_per_request > 200:
            raise ConfigError("max_ids_per_request must be between 1 and 200 (API hard limit)")
        if self.page_size < 1 or self.page_size > 200:
            raise ConfigError("page_size must be between 1 and 200 (API hard limit)")
        object.__setattr__(self, "base_url", self.base_url.rstrip("/"))

    @property
    def schema_datetime(self) -> _dt.datetime:
        return parse_schema_version(self.schema_version)

    def with_schema(self, schema_version: str) -> "Config":
        """Return a copy pinned to a different schema (a provenance event)."""
        return replace(self, schema_version=schema_version)


__all__ = [
    "Config",
    "RateLimitConfig",
    "RetryConfig",
    "KeyHealthConfig",
    "CacheConfig",
    "MINIMUM_SCHEMA_VERSION",
    "DEFAULT_SCHEMA_VERSION",
    "DEFAULT_BASE_URL",
    "SCHEMA_MILESTONES",
    "parse_schema_version",
]
