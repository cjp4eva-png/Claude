"""Backoff policy, transient classification, and key health.

Two ideas do most of the work here:

* **Transient is a property of the failure, not of the endpoint.**  429/500/502/
  504, network resets, and - importantly - a 403 whose body says *invalid key*
  and a 400 whose body says *ErrTimeout* (the API's own time-out) are worth
  retrying.  Any other 400, 404 and 503 never are, for three different reasons.
* **Keys have health, not a death switch.**  The wiki documents that valid keys
  intermittently report invalid.  A single 403 makes a key *suspect*; only
  repeated failures spread over a long window, confirmed against
  ``/v2/tokeninfo``, make it *failed*.
"""

from __future__ import annotations

import datetime as _dt
import random
import re
import threading
from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping, Sequence

from .clock import Clock, SystemClock
from .config import KeyHealthConfig, RetryConfig
from .gaps import GapReason

#: Failures worth another attempt.
TRANSIENT_STATUSES = frozenset({429, 500, 502, 504})
#: Failures where retrying is either useless or actively wrong.
NEVER_RETRY_STATUSES = frozenset({400, 404})

_INVALID_KEY_PATTERNS = (
    "invalid key",
    "invalid access token",
    "invalid token",
    "endpoint requires authentication",
)
_ALL_IDS_INVALID_PATTERNS = ("all ids provided are invalid",)
#: A 400 that is the server's fault, not the caller's.  The API answers its own
#: time-out as HTTP 400 with the text "ErrTimeout", after about 25 seconds: every
#: 400 in his recorder's logs from 15 to 21 September said exactly that, and the
#: next read ten minutes later came back.  On 21 September at 02:02 one such
#: answer cost ten minutes of material storage.  It is retried like a 5xx; a 400
#: without this text is still the caller's fault (block 14, section 2b).
_SERVER_TIMEOUT_PATTERNS = ("errtimeout",)
_SCOPE_RE = re.compile(r"requires (?:the )?scope[s]?\s+([a-z_,\s]+)", re.IGNORECASE)


class Outcome(str, Enum):
    SUCCESS = "success"                    # 200
    NOT_MODIFIED = "not_modified"          # 304 - cached copy is still good
    PARTIAL = "partial"                    # 206 - process, then record the holes
    RETRY = "retry"                        # transient; try again with backoff
    FATAL = "fatal"                        # bug or hard refusal; surface it
    DISABLED = "disabled"                  # 503; persistent, do not retry-loop
    ALL_IDS_INVALID = "all_ids_invalid"    # 404 for ids; that is data, not an error


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    message: str = ""
    status: int | None = None
    retry_after: float | None = None
    gap_reason: GapReason | None = None
    missing_scopes: tuple[str, ...] = ()

    @property
    def should_retry(self) -> bool:
        return self.outcome is Outcome.RETRY

    @property
    def is_success(self) -> bool:
        return self.outcome in (Outcome.SUCCESS, Outcome.NOT_MODIFIED, Outcome.PARTIAL)


def _body_text(body: Any) -> str:
    if body is None:
        return ""
    if isinstance(body, Mapping):
        return str(body.get("text") or body.get("error") or body.get("message") or "")
    if isinstance(body, bytes):
        return body.decode("utf-8", "replace")
    return str(body)


def looks_like_invalid_key(body: Any) -> bool:
    """The documented flaky-403: a valid key intermittently reported invalid."""
    text = _body_text(body).lower()
    return any(pattern in text for pattern in _INVALID_KEY_PATTERNS)


def looks_like_a_server_timeout(body: Any) -> bool:
    """The API's own time-out, which it answers as a 400."""
    text = _body_text(body).lower()
    return any(pattern in text for pattern in _SERVER_TIMEOUT_PATTERNS)


def looks_like_all_ids_invalid(body: Any) -> bool:
    text = _body_text(body).lower()
    return any(pattern in text for pattern in _ALL_IDS_INVALID_PATTERNS)


def missing_scopes_from(body: Any) -> tuple[str, ...]:
    match = _SCOPE_RE.search(_body_text(body))
    if not match:
        return ()
    return tuple(s.strip() for s in match.group(1).replace(",", " ").split() if s.strip())


def parse_retry_after(headers: Mapping[str, str] | None) -> float | None:
    if not headers:
        return None
    raw = headers.get("Retry-After") or headers.get("retry-after")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        try:  # HTTP-date form
            when = _dt.datetime.strptime(str(raw), "%a, %d %b %Y %H:%M:%S %Z")
            return max(0.0, (when.replace(tzinfo=_dt.timezone.utc) - _dt.datetime.now(_dt.timezone.utc)).total_seconds())
        except ValueError:
            return None


def classify(
    *,
    status: int | None = None,
    body: Any = None,
    headers: Mapping[str, str] | None = None,
    exception: BaseException | None = None,
    has_ids: bool = False,
) -> Decision:
    """Map a response (or a transport failure) onto what to do next."""
    if exception is not None:
        return Decision(
            outcome=Outcome.RETRY,
            message=f"transport failure: {exception}",
            gap_reason=GapReason.TIMEOUT,
        )

    if status is None:  # pragma: no cover - defensive
        return Decision(Outcome.RETRY, "no status", gap_reason=GapReason.TIMEOUT)

    if status == 200:
        return Decision(Outcome.SUCCESS, status=status)
    if status == 304:
        return Decision(Outcome.NOT_MODIFIED, "not modified", status=status)
    if status == 206:
        # Looks like success and is not.  The caller must diff requested against
        # returned and record the difference as gaps.
        return Decision(
            Outcome.PARTIAL,
            "partial content: some requested ids did not come back",
            status=status,
            gap_reason=GapReason.PARTIAL_206,
        )
    if status == 400 and looks_like_a_server_timeout(body):
        return Decision(
            Outcome.RETRY,
            f"the API timed out on its own side ({_body_text(body)}, sent as a 400) - "
            f"its fault, not the caller's, so it is tried again",
            status=status,
            gap_reason=GapReason.TIMEOUT,
        )
    if status == 400:
        return Decision(
            Outcome.FATAL,
            f"bad request - fix the caller, do not retry: {_body_text(body) or 'no detail'}",
            status=status,
            gap_reason=GapReason.BAD_REQUEST,
        )
    if status in (401, 403):
        # The live API answers a bad or expired key with 401 ("Invalid access
        # token") and a scope problem with 403.  Both are about the key, so both
        # land here; the body decides which kind of problem it is.
        scopes = missing_scopes_from(body)
        if scopes:
            return Decision(
                Outcome.FATAL,
                f"key lacks required scope(s): {', '.join(scopes)}. Scopes cannot be "
                f"added to an existing key - generate a new one.",
                status=status,
                gap_reason=GapReason.AUTH,
                missing_scopes=scopes,
            )
        if looks_like_invalid_key(body) or not _body_text(body):
            # Documented behaviour: valid keys intermittently return invalid.
            return Decision(
                Outcome.RETRY,
                f"the API reported the key invalid ({_body_text(body) or 'no detail'}); "
                f"this is documented as intermittent, retrying rather than "
                f"marking the key dead",
                status=status,
                gap_reason=GapReason.AUTH,
            )
        return Decision(
            Outcome.FATAL,
            f"forbidden: {_body_text(body)}",
            status=status,
            gap_reason=GapReason.AUTH,
        )
    if status == 404:
        if has_ids and looks_like_all_ids_invalid(body):
            return Decision(
                Outcome.ALL_IDS_INVALID,
                "every requested id is invalid - that is data, not an error",
                status=status,
            )
        return Decision(
            Outcome.FATAL,
            f"not found: {_body_text(body) or 'endpoint or ids do not exist'}",
            status=status,
            gap_reason=GapReason.NOT_FOUND,
        )
    if status == 429:
        return Decision(
            Outcome.RETRY,
            "rate limited - the token bucket was not honoured or the IP is shared",
            status=status,
            retry_after=parse_retry_after(headers),
            gap_reason=GapReason.RATE_LIMITED,
        )
    if status == 503:
        return Decision(
            Outcome.DISABLED,
            "endpoint disabled - persistent state, not a blip; mark unavailable "
            "and re-probe rarely instead of retry-looping",
            status=status,
            gap_reason=GapReason.DISABLED,
        )
    if status in TRANSIENT_STATUSES or 500 <= status < 600:
        return Decision(
            Outcome.RETRY,
            f"server error {status}",
            status=status,
            retry_after=parse_retry_after(headers),
            gap_reason=GapReason.SERVER_ERROR,
        )
    return Decision(
        Outcome.FATAL,
        f"unexpected status {status}: {_body_text(body)}",
        status=status,
        gap_reason=GapReason.SERVER_ERROR,
    )


class BackoffPolicy:
    """Exponential backoff with equal jitter: ~1s, 2s, 4s, 8s, 16s.

    Equal jitter (half the delay fixed, half random) keeps the documented ladder
    recognisable in logs while still decorrelating retries across workers.
    """

    def __init__(self, config: RetryConfig | None = None, *, rng: random.Random | None = None) -> None:
        self.config = config or RetryConfig()
        self._rng = rng or random.Random()

    @property
    def max_attempts(self) -> int:
        return self.config.max_attempts

    def delay_for(self, attempt: int, *, retry_after: float | None = None) -> float:
        """Delay before attempt number ``attempt`` + 1 (``attempt`` is 1-based)."""
        if retry_after is not None and retry_after > 0:
            return float(retry_after)  # the server told us; do not argue
        capped = min(self.config.max_delay, self.config.base_delay * (self.config.factor ** max(0, attempt - 1)))
        if not self.config.jitter:
            return capped
        half = capped / 2.0
        return half + self._rng.uniform(0.0, half)

    def should_retry(self, attempt: int) -> bool:
        return attempt < self.config.max_attempts


class KeyState(str, Enum):
    HEALTHY = "healthy"
    SUSPECT = "suspect"
    FAILED = "failed"


@dataclass
class KeyFailure:
    at: _dt.datetime
    monotonic: float
    status: int | None
    message: str


class KeyHealth:
    """Tracks whether an API key is worth using.  Never kills one on one error."""

    def __init__(
        self,
        config: KeyHealthConfig | None = None,
        *,
        clock: Clock | None = None,
    ) -> None:
        self.config = config or KeyHealthConfig()
        self._clock = clock or SystemClock()
        self._state = KeyState.HEALTHY
        self._failures: list[KeyFailure] = []
        self._last_failure_mono: float | None = None
        self._lock = threading.RLock()
        self.verified_scopes: tuple[str, ...] = ()

    @property
    def state(self) -> KeyState:
        with self._lock:
            return self._state

    @property
    def failures(self) -> Sequence[KeyFailure]:
        with self._lock:
            return tuple(self._failures)

    @property
    def usable(self) -> bool:
        """A suspect key is still used - that is the whole point."""
        return self.state is not KeyState.FAILED

    def record_success(self, scopes: Sequence[str] | None = None) -> None:
        with self._lock:
            self._failures.clear()
            self._last_failure_mono = None
            self._state = KeyState.HEALTHY
            if scopes is not None:
                self.verified_scopes = tuple(scopes)

    def record_failure(self, status: int | None, message: str = "") -> KeyState:
        """A failure moves the key to suspect; only a sustained run kills it."""
        with self._lock:
            now_mono = self._clock.monotonic()
            self._failures.append(
                KeyFailure(at=self._clock.now(), monotonic=now_mono, status=status, message=message)
            )
            self._last_failure_mono = now_mono
            if self._state is KeyState.HEALTHY:
                self._state = KeyState.SUSPECT
            return self._state

    def failure_criteria_met(self) -> bool:
        """Enough consecutive failures, spread over a long enough window.

        Both halves matter: three retries five seconds apart are one bad minute,
        not a dead key.
        """
        with self._lock:
            if len(self._failures) < self.config.failure_threshold:
                return False
            span = self._failures[-1].monotonic - self._failures[0].monotonic
            return span >= self.config.window_seconds

    def ready_to_probe(self) -> bool:
        """Has the suspect-key cool-off elapsed?"""
        with self._lock:
            if self._state is not KeyState.SUSPECT or self._last_failure_mono is None:
                return True
            return (self._clock.monotonic() - self._last_failure_mono) >= self.config.suspect_retry_seconds

    def seconds_until_probe(self) -> float:
        with self._lock:
            if self._state is not KeyState.SUSPECT or self._last_failure_mono is None:
                return 0.0
            elapsed = self._clock.monotonic() - self._last_failure_mono
            return max(0.0, self.config.suspect_retry_seconds - elapsed)

    def mark_failed(self, *, verified: bool) -> KeyState:
        """Declare the key dead.  Requires a /v2/tokeninfo verification.

        ``verified=False`` is refused on purpose: "the key is broken" is a claim
        that costs the user a new key, so it must be checked, not inferred.
        """
        if not verified:
            raise ValueError(
                "refusing to mark a key failed without verifying it against "
                "/v2/tokeninfo first - see GW2Client.verify_key()"
            )
        with self._lock:
            self._state = KeyState.FAILED
            return self._state

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": self._state.value,
                "consecutive_failures": len(self._failures),
                "last_failure": self._failures[-1].at.isoformat() if self._failures else None,
                "seconds_until_probe": round(self.seconds_until_probe(), 1),
                "verified_scopes": list(self.verified_scopes),
            }


__all__ = [
    "Outcome",
    "Decision",
    "classify",
    "BackoffPolicy",
    "KeyState",
    "KeyHealth",
    "KeyFailure",
    "TRANSIENT_STATUSES",
    "NEVER_RETRY_STATUSES",
    "looks_like_invalid_key",
    "looks_like_all_ids_invalid",
    "missing_scopes_from",
    "parse_retry_after",
]
