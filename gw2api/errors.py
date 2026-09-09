"""Exception hierarchy.

Callers above ``endpoints/`` should only ever need to catch :class:`GW2Error`.
The distinctions below exist so the retry layer can classify without parsing
strings twice, and so a caller that *does* care can tell "your code is wrong"
(:class:`BadRequestError`) from "ArenaNet is having a moment"
(:class:`ServerError`) from "this endpoint has been off for three years"
(:class:`EndpointDisabledError`).
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence


class GW2Error(Exception):
    """Base class for everything this package raises."""


class ConfigError(GW2Error):
    """The client was configured in a way that would silently corrupt data."""


class SchemaVersionTooOldError(ConfigError):
    """Pinned schema predates the currency-ingredient recipe fix (2022-03-23)."""


class TransportError(GW2Error):
    """Network-level failure: DNS, connection reset, read timeout, TLS."""

    def __init__(self, message: str, *, url: str | None = None, cause: BaseException | None = None) -> None:
        super().__init__(message)
        self.url = url
        self.cause = cause


class APIError(GW2Error):
    """The API answered, but not with success."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        endpoint: str | None = None,
        url: str | None = None,
        body: Any = None,
        attempts: int = 1,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.endpoint = endpoint
        self.url = url
        self.body = body
        self.attempts = attempts
        self.request_id = request_id

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        base = super().__str__()
        bits = [b for b in (f"status={self.status}" if self.status else None,
                            f"endpoint={self.endpoint}" if self.endpoint else None) if b]
        return f"{base} ({', '.join(bits)})" if bits else base


class BadRequestError(APIError):
    """400 - malformed request.  A bug in the caller; never retried."""


class AuthError(APIError):
    """403 - bad key, or a key missing the scope this endpoint needs."""


class MissingPermissionError(AuthError):
    """The key is valid but lacks a scope a configured feature requires.

    Raised by startup validation with the feature *and* the scope named, because
    scopes cannot be added to an existing key: the fix is always "generate a new
    key", never "wait and retry".
    """

    def __init__(self, message: str, *, missing: Iterable[str] = (), features: Iterable[str] = ()) -> None:
        super().__init__(message, status=None)
        self.missing = tuple(missing)
        self.features = tuple(features)


class NotFoundError(APIError):
    """404 - endpoint gone.  Not raised when it merely means "all ids invalid"."""


class RateLimitedError(APIError):
    """429 - the token bucket was not honoured, or someone shares our IP."""

    def __init__(self, message: str, *, retry_after: float | None = None, **kwargs: Any) -> None:
        super().__init__(message, **kwargs)
        self.retry_after = retry_after


class ServerError(APIError):
    """500 / 502 / 504 - transient upstream failure, retried with backoff."""


class EndpointDisabledError(APIError):
    """503, or a call to an endpoint on the known-disabled list.

    Persistent state rather than a blip: the caller should mark the feature
    unavailable and let the weekly re-probe find out when it comes back.
    """

    def __init__(self, message: str, *, endpoint: str | None = None, **kwargs: Any) -> None:
        kwargs.setdefault("status", 503)
        super().__init__(message, endpoint=endpoint, **kwargs)


class RetriesExhaustedError(APIError):
    """A transient failure stayed transient for every attempt we were allowed."""


class KeyFailedError(GW2Error):
    """The API key failed verification against /v2/tokeninfo."""

    def __init__(self, message: str, *, failures: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.failures = tuple(failures)


__all__ = [
    "GW2Error",
    "ConfigError",
    "SchemaVersionTooOldError",
    "TransportError",
    "APIError",
    "BadRequestError",
    "AuthError",
    "MissingPermissionError",
    "NotFoundError",
    "RateLimitedError",
    "ServerError",
    "EndpointDisabledError",
    "RetriesExhaustedError",
    "KeyFailedError",
]
