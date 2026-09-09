"""A Guild Wars 2 API client that never lets a failed fetch look like a zero.

    from gw2api import GW2Client, Endpoints, Priority

    api = GW2Client(api_key=os.environ["GW2_API_KEY"])
    api.validate_permissions(["account_sync", "trading_post_history"])  # fail at startup, not later

    gw2 = Endpoints(api)
    prices = gw2.commerce.prices.sweep(item_ids)          # chunked, rate limited, retried
    for record in prices:                                  # payload + provenance
        store(record.to_dict())
    for gap in prices.gaps:                                # holes, recorded as facts
        store_gap(gap.to_dict())

Four guarantees the layers below ``endpoints/`` provide, so no caller has to
think about them:

1. the schema version is pinned on every request, as ``?v=``;
2. a fetch that fails - including the 206 that *looks* like success - produces a
   recorded gap, never an absent row;
3. one token bucket, priority-ordered, because the rate limit is per IP;
4. every stored record carries provenance: when, which build, which schema,
   which source, how confident, and which sweep.
"""

from __future__ import annotations

from .availability import KNOWN_DISABLED, AvailabilityRegistry
from .cache import STATIC_ENDPOINTS, CacheEntry, StaticCache, is_static
from .client import BulkResult, FetchResult, GW2Client, TokenInfo, chunked
from .clock import Clock, ManualClock, SystemClock
from .config import (
    DEFAULT_SCHEMA_VERSION,
    MINIMUM_SCHEMA_VERSION,
    CacheConfig,
    Config,
    KeyHealthConfig,
    RateLimitConfig,
    RetryConfig,
)
from .endpoints import Endpoints
from .enums import EnumRegistry, EnumValue, normalize_enums
from .errors import (
    APIError,
    AuthError,
    BadRequestError,
    ConfigError,
    EndpointDisabledError,
    GW2Error,
    KeyFailedError,
    MissingPermissionError,
    NotFoundError,
    RateLimitedError,
    RetriesExhaustedError,
    SchemaVersionTooOldError,
    ServerError,
    TransportError,
)
from .gaps import Gap, GapReason, GapStore, InMemoryGapStore, SQLiteGapStore
from .observability import configure_logging, get_logger
from .permissions import FEATURE_SCOPES, missing_scopes
from .provenance import Confidence, Provenance, Record, Source
from .ratelimit import Priority, RateLimiter, TokenBucket
from .retry import BackoffPolicy, Decision, KeyHealth, KeyState, Outcome, classify
from .settings import (
    LoggingSettings,
    Settings,
    SettingsError,
    StorageSettings,
    SweepSettings,
    load_settings,
    redact,
)
from .storage import ObservationWriter, StateStore, SweepState
from .sweep import SweepReport, SweepRunner, build_runner
from .transport import HTTPResponse, Transport, UrllibTransport

__version__ = "0.2.0"

__all__ = [
    "__version__",
    # client
    "GW2Client", "Endpoints", "BulkResult", "FetchResult", "TokenInfo", "chunked",
    # config
    "Config", "RateLimitConfig", "RetryConfig", "KeyHealthConfig", "CacheConfig",
    "DEFAULT_SCHEMA_VERSION", "MINIMUM_SCHEMA_VERSION",
    # provenance
    "Record", "Provenance", "Source", "Confidence",
    # gaps
    "Gap", "GapReason", "GapStore", "InMemoryGapStore", "SQLiteGapStore",
    # rate limiting
    "Priority", "RateLimiter", "TokenBucket",
    # retry
    "BackoffPolicy", "Decision", "Outcome", "classify", "KeyHealth", "KeyState",
    # cache / availability
    "StaticCache", "CacheEntry", "is_static", "STATIC_ENDPOINTS",
    "AvailabilityRegistry", "KNOWN_DISABLED",
    # enums
    "EnumRegistry", "EnumValue", "normalize_enums",
    # permissions
    "FEATURE_SCOPES", "missing_scopes",
    # transport
    "Transport", "UrllibTransport", "HTTPResponse",
    # clock
    "Clock", "SystemClock", "ManualClock",
    # configuration and operations
    "Settings", "SettingsError", "LoggingSettings", "StorageSettings", "SweepSettings",
    "load_settings", "redact", "configure_logging", "get_logger",
    "SweepRunner", "SweepReport", "build_runner",
    "ObservationWriter", "StateStore", "SweepState",
    # errors
    "GW2Error", "ConfigError", "SchemaVersionTooOldError", "TransportError",
    "APIError", "BadRequestError", "AuthError", "MissingPermissionError",
    "NotFoundError", "RateLimitedError", "ServerError", "EndpointDisabledError",
    "RetriesExhaustedError", "KeyFailedError",
]
