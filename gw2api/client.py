"""The client: auth, schema pinning, headers, bulk chunking, response handling.

Everything above this layer is unaware of rate limits, retries and gaps.  That
is the deal: get the bottom four modules right once, and no caller ever has to
remember that 206 means "some of your ids quietly did not come back".

Request shape, in one place so it cannot drift:

* ``?v=`` on every request - never the ``X-Schema-Version`` header, which
  triggers CORS and has a documented bug returning the wrong version.
* ``Authorization: Bearer <key>`` for authenticated endpoints (native app, so
  no CORS concern).
* ``?ids=`` in chunks of at most 200, never a loop of single ids.
* ``?page=N&page_size=200`` with ``X-Page-Total`` read back to know when to stop.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence
from urllib.parse import urlencode, quote, unquote

from .availability import AvailabilityRegistry
from .cache import StaticCache, cache_key, is_static
from .clock import CLOCK_GUARD, Clock, SystemClock
from .config import Config
from .enums import FIELD_ENUMS, EnumRegistry, normalize_enums
from .errors import (
    APIError,
    AuthError,
    BadRequestError,
    EndpointDisabledError,
    GW2Error,
    KeyFailedError,
    MissingPermissionError,
    NotFoundError,
    RateLimitedError,
    RetriesExhaustedError,
    ServerError,
    TransportError,
)
from .gaps import Gap, GapReason, GapStore, InMemoryGapStore, SQLiteGapStore
from .observability import get_logger, request_line
from .permissions import explain_missing, missing_scopes
from .provenance import Confidence, Provenance, Record, Source, new_request_id
from .ratelimit import BudgetExhaustedError, Priority, RateLimiter
from .retry import BackoffPolicy, Decision, KeyHealth, KeyState, Outcome, classify, looks_like_invalid_key
from .settings import Settings
from .transport import HTTPResponse, Transport, UrllibTransport

#: Endpoint families that require a key.  Used to decide whether to attach the
#: Authorization header and whether a 403 is about key health at all.
AUTHENTICATED_PREFIXES: tuple[str, ...] = (
    "account", "characters", "commerce/delivery", "commerce/transactions",
    "createsubtoken", "guild/", "pvp/games", "pvp/standings", "pvp/stats",
    "tokeninfo", "wvw/rewardtracks",
)


def _normalise_endpoint(endpoint: str) -> str:
    """Accept ``items``, ``/items`` or ``/v2/items``; store one canonical form."""
    endpoint = endpoint.strip().strip("/")
    for prefix in ("v2/", "api/v2/"):
        if endpoint.startswith(prefix):
            endpoint = endpoint[len(prefix):]
    return endpoint


def _encode_path(endpoint: str) -> str:
    """Percent-encode each segment that needs it, and leave the rest alone.

    Character names go in the path - ``characters/<name>/quests`` - and this
    account has names with accents in them.  Unencoded they are not a legal URL
    at all and the request fails before it is sent.

    Decoding first makes this safe to apply twice: an endpoint written with the
    name already encoded comes out the same rather than encoded again.
    """
    return "/".join(quote(unquote(segment), safe="") for segment in endpoint.split("/"))


def needs_auth(endpoint: str) -> bool:
    endpoint = _normalise_endpoint(endpoint)
    return endpoint.startswith(AUTHENTICATED_PREFIXES)


def chunked(values: Sequence[Any], size: int) -> Iterator[tuple[Any, ...]]:
    """Split ids into request-sized chunks.  201 ids is two requests, not 201."""
    for start in range(0, len(values), size):
        yield tuple(values[start:start + size])


@dataclass
class FetchResult:
    """One HTTP exchange, after retries and cache handling."""

    endpoint: str
    status: int | None
    payload: Any
    decision: Decision
    request_id: str
    url: str = ""
    headers: Mapping[str, str] = field(default_factory=dict)
    attempts: int = 1
    from_cache: bool = False
    stale: bool = False
    page_total: int | None = None
    result_total: int | None = None

    @property
    def ok(self) -> bool:
        return self.decision.is_success


@dataclass
class BulkResult:
    """The result of a logical operation, holes included.

    ``missing_ids`` is the field this whole package exists for: ids that were
    requested and did not come back.  They are recorded as gaps, and they are
    *not* zero.
    """

    endpoint: str
    request_id: str
    records: list[Record] = field(default_factory=list)
    requested_ids: tuple[str, ...] = ()
    missing_ids: tuple[str, ...] = ()
    invalid_ids: tuple[str, ...] = ()
    gaps: list[Gap] = field(default_factory=list)
    resolved_gaps: list[Gap] = field(default_factory=list)
    errors: list[GW2Error] = field(default_factory=list)
    #: HTTP requests actually spent, retries included and cache hits excluded.
    requests_made: int = 0
    #: Chunk fetches served from the static cache without spending a request.
    from_cache: int = 0
    result_total: int | None = None

    @property
    def complete(self) -> bool:
        """True only when nothing was missing and nothing errored."""
        return not self.missing_ids and not self.errors

    @property
    def returned_ids(self) -> tuple[str, ...]:
        return tuple(str(r.id) for r in self.records)

    def payloads(self) -> list[Mapping[str, Any]]:
        return [r.payload for r in self.records]

    def by_id(self) -> dict[str, Record]:
        return {str(r.id): r for r in self.records}

    def rows(self) -> list[dict[str, Any]]:
        """Flat storable rows: payload plus provenance envelope."""
        return [r.to_dict() for r in self.records]

    def __iter__(self) -> Iterator[Record]:
        return iter(self.records)

    def __len__(self) -> int:
        return len(self.records)


@dataclass(frozen=True)
class TokenInfo:
    id: str
    name: str
    permissions: tuple[str, ...]
    type: str = "APIKey"
    expires_at: str | None = None
    issued_at: str | None = None
    urls: tuple[str, ...] = ()

    def has(self, scope: str) -> bool:
        return scope.lower() in {p.lower() for p in self.permissions}


class GW2Client:
    """Rate-limited, retrying, gap-recording client for the Guild Wars 2 API.

    Only the hub should hold one of these.  The rate limit is per IP, so edges
    (gaming PC, laptop) must ask the hub rather than calling ArenaNet directly -
    otherwise three machines each think they own a 300-token bucket that in
    reality they share.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        config: Config | None = None,
        transport: Transport | None = None,
        clock: Clock | None = None,
        limiter: RateLimiter | None = None,
        gap_store: GapStore | None = None,
        cache: StaticCache | None = None,
        availability: AvailabilityRegistry | None = None,
        enums: EnumRegistry | None = None,
        key_health: KeyHealth | None = None,
        backoff: BackoffPolicy | None = None,
        source: Source = Source.GW2_API,
        logger: Any = None,
        log_response_bodies: bool = False,
    ) -> None:
        self.config = config or Config()
        self.clock = clock or SystemClock()
        self.transport = transport or UrllibTransport()
        self.limiter = limiter or RateLimiter(self.config.rate_limit, clock=self.clock)
        self.gaps = gap_store or InMemoryGapStore()
        self.cache = cache or StaticCache(self.config.cache, clock=self.clock)
        self.availability = availability or AvailabilityRegistry(self.config.cache, clock=self.clock)
        self.enums = enums or EnumRegistry()
        self.key_health = key_health or KeyHealth(self.config.key_health, clock=self.clock)
        #: How many tries a request gets once the API has refused the key (401 or
        #: 403).  None: the full retry ladder.  The recorder sets 1: sixteen account
        #: areas times five tries held its five-minute price sweep back three
        #: minutes on 16 September, for a key the API had rejected every time.
        self.max_attempts_when_rejected: int | None = None
        self.backoff = backoff or BackoffPolicy(self.config.retry)
        self.source = source
        self.log = logger or get_logger("client")
        #: Bodies are large and can contain account data; opt in deliberately.
        self.log_response_bodies = log_response_bodies
        self._api_key = api_key
        self._token_info: TokenInfo | None = None
        self._lock = threading.RLock()
        self._in_build_fetch = False
        self._in_verify = False
        self.requests_made = 0

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        transport: Transport | None = None,
        clock: Clock | None = None,
        gap_store: GapStore | None = None,
        logger: Any = None,
    ) -> "GW2Client":
        """Build a client from a validated config file.

        The key comes from ``settings`` - which read it from the config file,
        an environment variable or a key file - and never from source code.
        """
        if gap_store is None:
            database = Path(settings.storage.gap_database)
            database.parent.mkdir(parents=True, exist_ok=True)
            gap_store = SQLiteGapStore(str(database))
        return cls(
            api_key=settings.api_key,
            config=settings.client,
            transport=transport,
            clock=clock,
            gap_store=gap_store,
            logger=logger,
            log_response_bodies=settings.logging.log_response_bodies,
        )

    # ------------------------------------------------------------------ auth

    @property
    def has_key(self) -> bool:
        return bool(self._api_key)

    def set_api_key(self, api_key: str | None) -> None:
        with self._lock:
            self._api_key = api_key
            self._token_info = None
            self.key_health.record_success()

    # --------------------------------------------------------------- request

    def build_url(self, endpoint: str, params: Mapping[str, Any] | None = None) -> str:
        """Compose a URL with the schema version pinned as a query parameter."""
        endpoint = _normalise_endpoint(endpoint)
        query: dict[str, Any] = {}
        for key, value in (params or {}).items():
            if value is None:
                continue
            query[key] = ",".join(str(v) for v in value) if isinstance(value, (list, tuple, set)) else value
        # Always last-word: the pinned schema is not overridable by a caller
        # passing v= by accident.
        query["v"] = self.config.schema_version
        if self.config.language and "lang" not in query:
            query["lang"] = self.config.language
        return f"{self.config.base_url}/v2/{_encode_path(endpoint)}?{urlencode(query, safe=',')}"

    def _headers(self, endpoint: str, authenticated: bool, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json", "User-Agent": self.config.user_agent}
        if authenticated and self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        headers.update(extra or {})
        return headers

    def fetch(
        self,
        endpoint: str,
        *,
        params: Mapping[str, Any] | None = None,
        priority: Priority = Priority.INTERACTIVE,
        authenticated: bool | None = None,
        ids: Sequence[Any] | None = None,
        request_id: str | None = None,
        use_cache: bool = True,
        record_gaps: bool = True,
        timeout: float | None = None,
        extra_headers: Mapping[str, str] | None = None,
        max_attempts: int | None = None,
    ) -> FetchResult:
        """One logical request: rate-limited, retried, cached, gap-recorded.

        Raises on failure; the caller that wants a sweep to survive one bad
        chunk should use :meth:`get_ids`, which records gaps and keeps going.
        """
        endpoint = _normalise_endpoint(endpoint)
        request_id = request_id or new_request_id()
        params = dict(params or {})
        if ids:
            params["ids"] = ",".join(str(i) for i in ids)
        authenticated = needs_auth(endpoint) if authenticated is None else authenticated

        self._preflight(endpoint, authenticated, ids, request_id, record_gaps)

        key = cache_key(f"{endpoint}@{self.config.schema_version}", params)
        cacheable = use_cache and self.config.cache.enabled and is_static(endpoint)
        if cacheable:
            # Establish the build *before* trusting or storing static data: a
            # cache entry whose build is unknown cannot be revalidated later,
            # and an unknown build is not the same as an unchanged one.  The
            # reading is poll-limited, so this costs about one request a minute.
            self.game_build()
            entry = self.cache.fresh_entry(key)
            if entry is not None:
                return FetchResult(
                    endpoint=endpoint, status=200, payload=entry.payload,
                    decision=Decision(Outcome.SUCCESS, "served from static cache", status=200),
                    request_id=request_id, from_cache=True, attempts=0,
                )

        conditional = self.cache.conditional_headers(key) if cacheable else {}
        headers = self._headers(endpoint, authenticated, {**conditional, **(extra_headers or {})})
        url = self.build_url(endpoint, params)

        attempt = 0
        while True:
            attempt += 1
            waited = self.limiter.acquire(priority)
            response: HTTPResponse | None = None
            body: Any = None
            started = self.clock.monotonic()
            try:
                response = self.transport.request(
                    "GET", url, headers=headers, timeout=timeout or self.config.timeout
                )
                body = response.json()
                if isinstance(self.clock, SystemClock):
                    # Every answer carries the API's own time; this PC's clock is
                    # held against it (correction 12, section 7).
                    CLOCK_GUARD.note_header(response.headers.get("Date"))
                decision = classify(
                    status=response.status,
                    body=body,
                    headers=response.headers,
                    has_ids=bool(ids),
                )
            except TransportError as exc:
                decision = classify(exception=exc)
            duration = self.clock.monotonic() - started
            with self._lock:
                self.requests_made += 1
            self._log_request(
                endpoint=endpoint, decision=decision, body=body, ids=ids,
                duration=duration, waited=waited, attempt=attempt, request_id=request_id,
            )

            if decision.outcome is Outcome.NOT_MODIFIED and cacheable:
                entry = self.cache.note_not_modified(key)
                if entry is not None:
                    return FetchResult(
                        endpoint=endpoint, status=304, payload=entry.payload, decision=decision,
                        request_id=request_id, url=url, attempts=attempt, from_cache=True,
                    )

            if decision.is_success:
                if authenticated:
                    self.key_health.record_success()
                self.availability.mark_available(endpoint)
                payload = body if response is not None else None
                if cacheable and response is not None and decision.outcome is Outcome.SUCCESS:
                    self.cache.put(
                        key, payload,
                        game_build=self.cache.game_build,
                        last_modified=response.last_modified,
                        schema_version=self.config.schema_version,
                    )
                return FetchResult(
                    endpoint=endpoint, status=response.status if response else 200,
                    payload=payload, decision=decision, request_id=request_id, url=url,
                    headers=dict(response.headers) if response else {}, attempts=attempt,
                    page_total=response.page_total if response else None,
                    result_total=response.result_total if response else None,
                )

            if decision.outcome is Outcome.ALL_IDS_INVALID:
                # Not an error and not a gap: the API looked and there is
                # nothing there.  That is data.
                return FetchResult(
                    endpoint=endpoint, status=404, payload=[], decision=decision,
                    request_id=request_id, url=url, attempts=attempt,
                )

            if decision.outcome is Outcome.DISABLED:
                self.availability.mark_disabled(endpoint)
                if record_gaps:
                    self._record_gap(endpoint, ids, GapReason.DISABLED, 503, request_id, decision.message)
                raise EndpointDisabledError(
                    f"/v2/{endpoint} is disabled: {decision.message}",
                    endpoint=endpoint, url=url, request_id=request_id, attempts=attempt,
                )

            if decision.outcome is Outcome.RETRY:
                if decision.status == 429:
                    hold = self.limiter.note_rate_limited(decision.retry_after)
                    delay = decision.retry_after or hold
                elif decision.status in (401, 403) and authenticated:
                    # Documented flaky key rejection.  Suspect, not dead.
                    self.key_health.record_failure(decision.status, decision.message)
                    delay = self.backoff.delay_for(attempt, retry_after=decision.retry_after)
                else:
                    delay = self.backoff.delay_for(attempt, retry_after=decision.retry_after)
                allowed = max_attempts or self.backoff.max_attempts
                if decision.status in (401, 403) and authenticated and self.max_attempts_when_rejected:
                    allowed = min(allowed, self.max_attempts_when_rejected)
                if attempt < allowed:
                    self.log.warning(
                        "retrying %s",
                        request_line(
                            endpoint=endpoint, status=decision.status,
                            attempt=attempt, request_id=request_id,
                            note=f"in {delay:.1f}s ({attempt} of "
                                 f"{allowed}): {decision.message}",
                        ),
                    )
                    self.clock.sleep(delay)
                    continue
                if record_gaps:
                    self._record_gap(
                        endpoint, ids, decision.gap_reason or GapReason.RETRIES_EXHAUSTED,
                        decision.status, request_id, decision.message,
                    )
                raise self._error_for(decision, endpoint, url, attempt, request_id, exhausted=True)

            # FATAL
            if authenticated and decision.status in (401, 403) and not decision.missing_scopes:
                # A *scope* 403 says the key is fine and the permissions are
                # not; counting it against key health would blame the wrong
                # thing and eventually quarantine a perfectly good key.
                self.key_health.record_failure(decision.status, decision.message)
            elif authenticated and decision.status == 400 and looks_like_invalid_key(body):
                # "invalid key" arrives as a 400.  It was never counted, so a key
                # the API had rejected read "API key healthy".
                self.key_health.record_failure(decision.status, decision.message)
            if record_gaps:
                self._record_gap(
                    endpoint, ids, decision.gap_reason or GapReason.SERVER_ERROR,
                    decision.status, request_id, decision.message,
                )
            raise self._error_for(decision, endpoint, url, attempt, request_id)

    def _log_request(
        self,
        *,
        endpoint: str,
        decision: Decision,
        body: Any,
        ids: Sequence[Any] | None,
        duration: float,
        waited: float,
        attempt: int,
        request_id: str,
    ) -> None:
        """One line per request: endpoint, status, duration, ids in vs out."""
        returned = len(body) if isinstance(body, list) else (1 if isinstance(body, Mapping) else None)
        line = request_line(
            endpoint=endpoint,
            status=decision.status,
            duration=duration,
            attempt=attempt,
            ids_requested=len(ids) if ids else None,
            ids_returned=returned,
            request_id=request_id,
            note=f"queued {waited:.1f}s" if waited >= 1.0 else "",
        )
        if decision.outcome in (Outcome.SUCCESS, Outcome.NOT_MODIFIED):
            self.log.info("%s", line)
        elif decision.outcome is Outcome.PARTIAL:
            self.log.warning("%s partial=yes", line)
        elif decision.outcome is Outcome.ALL_IDS_INVALID:
            self.log.info("%s note=no such ids", line)
        elif decision.outcome is Outcome.RETRY:
            self.log.warning("%s failed=%s", line, decision.message)
        else:
            self.log.error("%s failed=%s", line, decision.message)
        if self.log_response_bodies:
            # Off by default: bodies are large and can contain account data.
            self.log.debug("body endpoint=%s payload=%s", endpoint, body)

    # ------------------------------------------------------------- preflight

    def _preflight(
        self,
        endpoint: str,
        authenticated: bool,
        ids: Sequence[Any] | None,
        request_id: str,
        record_gaps: bool,
    ) -> None:
        if self.availability.should_skip(endpoint):
            if record_gaps:
                self._record_gap(
                    endpoint, ids, GapReason.DISABLED, 503, request_id,
                    "known-disabled endpoint; not called",
                )
            pattern = self.availability.matched_pattern(endpoint) or endpoint
            raise EndpointDisabledError(
                f"/v2/{endpoint} matches the known-disabled list ({pattern}) and was not "
                f"called. It is re-probed every "
                f"{self.config.cache.disabled_reprobe_seconds / 3600:.0f}h rather than retried.",
                endpoint=endpoint, request_id=request_id,
            )
        if authenticated:
            if not self._api_key:
                raise AuthError(
                    f"/v2/{endpoint} requires an API key and none is configured",
                    endpoint=endpoint, request_id=request_id,
                )
            if self.key_health.state is KeyState.FAILED:
                raise KeyFailedError(
                    "API key is marked failed after repeated verified failures; "
                    "generate a new key rather than retrying"
                )

    def _record_gap(
        self,
        endpoint: str,
        ids: Sequence[Any] | None,
        reason: GapReason,
        status: int | None,
        request_id: str,
        detail: str | None = None,
    ) -> list[Gap]:
        now = self.clock.now()
        self.log.warning(
            "gap endpoint=%s ids=%s reason=%s status=%s request=%s %s",
            endpoint,
            len(ids) if ids else "-",
            reason.value,
            status if status is not None else "-",
            request_id[:8],
            detail or "",
        )
        if ids:
            return self.gaps.record_ids(
                endpoint, ids, reason=reason, attempted_at=now, http_status=status,
                request_id=request_id, schema_version=self.config.schema_version, detail=detail,
            )
        return [
            self.gaps.record(
                Gap(
                    endpoint=endpoint, reason=reason, attempted_at=now, http_status=status,
                    request_id=request_id, schema_version=self.config.schema_version,
                    detail=detail, query={"endpoint": endpoint},
                )
            )
        ]

    @staticmethod
    def _error_for(
        decision: Decision,
        endpoint: str,
        url: str,
        attempts: int,
        request_id: str,
        *,
        exhausted: bool = False,
    ) -> APIError:
        kwargs = dict(status=decision.status, endpoint=endpoint, url=url,
                      attempts=attempts, request_id=request_id)
        message = f"/v2/{endpoint}: {decision.message}"
        if exhausted:
            return RetriesExhaustedError(f"{message} (gave up after {attempts} attempts)", **kwargs)
        if decision.status == 400:
            return BadRequestError(message, **kwargs)
        if decision.status in (401, 403):
            if decision.missing_scopes:
                return MissingPermissionError(message, missing=decision.missing_scopes)
            return AuthError(message, **kwargs)
        if decision.status == 404:
            return NotFoundError(message, **kwargs)
        if decision.status == 429:
            return RateLimitedError(message, retry_after=decision.retry_after, **kwargs)
        return ServerError(message, **kwargs)

    # ------------------------------------------------------------ provenance

    def game_build(self, *, force: bool = False, priority: Priority = Priority.INTERACTIVE) -> int | None:
        """Current build id, polled at most once per ``build_poll_seconds``.

        Returns ``None`` if the build cannot be determined - and that is not
        treated as "unchanged".  Unknown build fails closed: static entries go
        stale and records minted meanwhile are downgraded to *estimated*.
        """
        if self._in_build_fetch:
            return self.cache.game_build
        if not force and not self.cache.build_check_due():
            return self.cache.game_build
        self._in_build_fetch = True
        try:
            result = self.fetch("build", priority=priority, use_cache=False, record_gaps=False)
            build_id = result.payload.get("id") if isinstance(result.payload, Mapping) else None
            self.cache.note_build(build_id)
            return self.cache.game_build
        except GW2Error:
            # Fail closed: mark the reading unknown rather than assuming stability.
            self.cache.note_build(None)
            return None
        finally:
            self._in_build_fetch = False

    def _provenance(
        self,
        endpoint: str,
        request_id: str,
        *,
        confidence: Confidence | None = None,
        from_cache: bool = False,
    ) -> Provenance:
        build = self.game_build()
        if confidence is None:
            confidence = Confidence.CONFIRMED if build is not None else Confidence.ESTIMATED
            if from_cache and build is None:
                confidence = Confidence.ESTIMATED
        return Provenance(
            observed_at=self.clock.now(),
            game_build=build,
            schema_version=self.config.schema_version,
            source=self.source,
            confidence=confidence,
            request_id=request_id,
            endpoint=endpoint,
        )

    def _stamp(
        self,
        payload: Any,
        endpoint: str,
        request_id: str,
        *,
        confidence: Confidence | None = None,
        from_cache: bool = False,
    ) -> Record:
        provenance = self._provenance(endpoint, request_id, confidence=confidence, from_cache=from_cache)
        if isinstance(payload, Mapping):
            body = dict(payload)  # never mutate a cached payload
            fields = FIELD_ENUMS.get(endpoint.split("/", 1)[0])
            if fields:
                normalize_enums(body, fields, self.enums)
        else:
            body = {"value": payload}
        return Record(payload=body, provenance=provenance)

    # ----------------------------------------------------------------- bulk

    def get_ids(
        self,
        endpoint: str,
        ids: Iterable[Any],
        *,
        priority: Priority = Priority.INTERACTIVE,
        id_field: str = "id",
        chunk_size: int | None = None,
        request_id: str | None = None,
        params: Mapping[str, Any] | None = None,
        use_cache: bool = True,
        raise_on_error: bool = False,
    ) -> BulkResult:
        """Fetch many ids in chunks of at most 200, recording every hole.

        The 206 case is handled here, and it is the reason this method exists:
        a partial response looks like success, so the requested set is diffed
        against the returned set and the difference becomes gaps rather than
        absent rows that downstream will read as zero.
        """
        endpoint = _normalise_endpoint(endpoint)
        request_id = request_id or new_request_id()
        ordered = list(dict.fromkeys(str(i) for i in ids))  # dedupe, keep order
        result = BulkResult(endpoint=endpoint, request_id=request_id, requested_ids=tuple(ordered))
        if not ordered:
            return result

        size = min(chunk_size or self.config.max_ids_per_request, self.config.max_ids_per_request)
        missing: list[str] = []
        invalid: list[str] = []

        for chunk in chunked(ordered, size):
            try:
                fetched = self.fetch(
                    endpoint, ids=chunk, priority=priority, request_id=request_id,
                    params=params, use_cache=use_cache, record_gaps=False,
                )
            except GW2Error as exc:
                status = getattr(exc, "status", None)
                if isinstance(exc, BudgetExhaustedError):
                    reason = GapReason.RATE_LIMITED
                elif status:
                    reason = GapReason.from_status(status)
                else:
                    reason = GapReason.TIMEOUT
                result.gaps.extend(
                    self._record_gap(endpoint, chunk, reason, status, request_id, str(exc))
                )
                result.requests_made += getattr(exc, "attempts", 1)
                missing.extend(chunk)
                result.errors.append(exc)
                if raise_on_error:
                    raise
                continue

            result.requests_made += fetched.attempts
            if fetched.from_cache:
                result.from_cache += 1
            if fetched.result_total is not None:
                result.result_total = fetched.result_total

            if fetched.decision.outcome is Outcome.ALL_IDS_INVALID:
                invalid.extend(chunk)
                continue

            payloads = fetched.payload if isinstance(fetched.payload, list) else [fetched.payload]
            returned: set[str] = set()
            for item in payloads:
                if not isinstance(item, Mapping):
                    continue
                record = self._stamp(item, endpoint, request_id, from_cache=fetched.from_cache)
                identity = item.get(id_field, item.get("id", item.get("name")))
                if identity is not None:
                    returned.add(str(identity))
                result.records.append(record)

            chunk_missing = [i for i in chunk if i not in returned]
            if chunk_missing:
                # Reached on a real 206, and also on a 200 that quietly dropped
                # ids - both are the same hole from the caller's point of view.
                result.gaps.extend(
                    self._record_gap(
                        endpoint, chunk_missing, GapReason.PARTIAL_206, fetched.status, request_id,
                        f"requested {len(chunk)} ids, {len(returned)} returned "
                        f"(HTTP {fetched.status})",
                    )
                )
                missing.extend(chunk_missing)
            if returned:
                # A later success closes an earlier hole; both rows are kept.
                result.resolved_gaps.extend(
                    self.gaps.resolve(endpoint, returned, self.clock.now())
                )

        result.missing_ids = tuple(missing)
        result.invalid_ids = tuple(invalid)
        return result

    def get_one(
        self,
        endpoint: str,
        *,
        priority: Priority = Priority.INTERACTIVE,
        params: Mapping[str, Any] | None = None,
        request_id: str | None = None,
        use_cache: bool = True,
    ) -> Record:
        """A single non-bulk resource (``/v2/build``, ``/v2/account``, ...)."""
        request_id = request_id or new_request_id()
        fetched = self.fetch(
            endpoint, priority=priority, params=params, request_id=request_id, use_cache=use_cache
        )
        return self._stamp(fetched.payload, _normalise_endpoint(endpoint), request_id,
                           from_cache=fetched.from_cache)

    def get_index(
        self,
        endpoint: str,
        *,
        priority: Priority = Priority.INTERACTIVE,
        use_cache: bool = True,
    ) -> list[Any]:
        """The bare id list an endpoint exposes with no parameters."""
        fetched = self.fetch(endpoint, priority=priority, use_cache=use_cache)
        return list(fetched.payload or [])

    def get_all(
        self,
        endpoint: str,
        *,
        priority: Priority = Priority.MARKET_SWEEP,
        id_field: str = "id",
        request_id: str | None = None,
        use_cache: bool = True,
    ) -> BulkResult:
        """``?ids=all`` where supported, falling back to index + chunked ids."""
        endpoint = _normalise_endpoint(endpoint)
        request_id = request_id or new_request_id()
        try:
            fetched = self.fetch(
                endpoint, ids=["all"], priority=priority, request_id=request_id,
                use_cache=use_cache, record_gaps=False,
            )
        except (BadRequestError, NotFoundError):
            # Not every endpoint allows ids=all; chunk the index instead.
            index = self.get_index(endpoint, priority=priority, use_cache=use_cache)
            return self.get_ids(
                endpoint, index, priority=priority, id_field=id_field,
                request_id=request_id, use_cache=use_cache,
            )
        payloads = fetched.payload if isinstance(fetched.payload, list) else []
        result = BulkResult(endpoint=endpoint, request_id=request_id, requests_made=1)
        for item in payloads:
            if isinstance(item, Mapping):
                result.records.append(self._stamp(item, endpoint, request_id, from_cache=fetched.from_cache))
        result.requested_ids = result.returned_ids
        result.result_total = fetched.result_total
        if fetched.from_cache:
            result.from_cache = 1
        return result

    def get_paged(
        self,
        endpoint: str,
        *,
        priority: Priority = Priority.MARKET_SWEEP,
        page_size: int | None = None,
        max_pages: int | None = None,
        request_id: str | None = None,
        params: Mapping[str, Any] | None = None,
        use_cache: bool = True,
    ) -> BulkResult:
        """Walk ``?page=N&page_size=200`` using ``X-Page-Total`` to know when done."""
        endpoint = _normalise_endpoint(endpoint)
        request_id = request_id or new_request_id()
        size = min(page_size or self.config.page_size, self.config.page_size)
        result = BulkResult(endpoint=endpoint, request_id=request_id)
        page = 0
        page_total: int | None = None
        while True:
            query = dict(params or {})
            query.update({"page": page, "page_size": size})
            try:
                fetched = self.fetch(
                    endpoint, params=query, priority=priority, request_id=request_id,
                    use_cache=use_cache, record_gaps=False,
                )
            except GW2Error as exc:
                status = getattr(exc, "status", None)
                result.gaps.append(
                    self.gaps.record(
                        Gap(
                            endpoint=endpoint,
                            reason=GapReason.from_status(status),
                            attempted_at=self.clock.now(),
                            http_status=status,
                            request_id=request_id,
                            schema_version=self.config.schema_version,
                            query=dict(query),
                            detail=str(exc),
                        )
                    )
                )
                result.errors.append(exc)
                break
            result.requests_made += fetched.attempts
            page_total = fetched.page_total if fetched.page_total is not None else page_total
            result.result_total = fetched.result_total or result.result_total
            for item in (fetched.payload or []):
                if isinstance(item, Mapping):
                    result.records.append(self._stamp(item, endpoint, request_id))
            page += 1
            if page_total is not None and page >= page_total:
                break
            if page_total is None and not fetched.payload:
                break
            if max_pages is not None and page >= max_pages:
                break
        result.requested_ids = result.returned_ids
        return result

    # ------------------------------------------------------- key validation

    def token_info(self, *, force: bool = False, attempts: int = 2) -> TokenInfo:
        """``/v2/tokeninfo``: what this key actually is and what it carries."""
        with self._lock:
            cached = self._token_info
        if cached is not None and not force:
            return cached
        fetched = self.fetch(
            "tokeninfo", priority=Priority.INTERACTIVE, authenticated=True,
            use_cache=False, record_gaps=False,
            # A key check is a diagnostic: report quickly rather than working
            # through the full ladder.  Key *death* still needs the long window.
            max_attempts=attempts,
        )
        payload = fetched.payload or {}
        info = TokenInfo(
            id=str(payload.get("id", "")),
            name=str(payload.get("name", "")),
            permissions=tuple(payload.get("permissions", ()) or ()),
            type=str(payload.get("type", "APIKey")),
            expires_at=payload.get("expires_at"),
            issued_at=payload.get("issued_at"),
            urls=tuple(payload.get("urls", ()) or ()),
        )
        with self._lock:
            self._token_info = info
        self.key_health.record_success(info.permissions)
        return info

    def verify_key(self) -> TokenInfo:
        """Confirm a suspect key against ``/v2/tokeninfo`` before declaring it dead.

        A key is only ever marked failed from here, and only when the failure
        criteria (N consecutive failures spread over the configured window) are
        already met.  Anything less leaves it suspect and retryable.
        """
        if self._in_verify:
            raise KeyFailedError("key verification is already in progress")
        self._in_verify = True
        try:
            info = self.token_info(force=True)
            self.key_health.record_success(info.permissions)
            return info
        except GW2Error as exc:
            self.key_health.record_failure(getattr(exc, "status", None), str(exc))
            if self.key_health.failure_criteria_met():
                self.key_health.mark_failed(verified=True)
                raise KeyFailedError(
                    f"API key failed verification against /v2/tokeninfo after "
                    f"{len(self.key_health.failures)} consecutive failures: {exc}",
                    failures=[f.message for f in self.key_health.failures],
                ) from exc
            raise
        finally:
            self._in_verify = False

    def validate_permissions(self, features: Iterable[str]) -> TokenInfo:
        """Startup check: fail loudly and specifically, naming feature and scope.

        Call this before doing any work.  A feature that quietly 403s three
        hours into a sync is a much worse error message than this one.
        """
        info = self.token_info(force=True)
        shortfall = missing_scopes(info.permissions, features)
        if shortfall:
            raise MissingPermissionError(
                explain_missing(shortfall),
                missing=sorted({s for scopes in shortfall.values() for s in scopes}),
                features=sorted(shortfall),
            )
        return info

    # ------------------------------------------------------------ diagnostics

    def status(self) -> dict[str, Any]:
        """One dict for the hub's health endpoint."""
        return {
            "schema_version": self.config.schema_version,
            "requests_made": self.requests_made,
            "rate_limit": self.limiter.snapshot(),
            "cache": self.cache.snapshot(),
            "key": self.key_health.snapshot(),
            "open_gaps": len(self.gaps.open_gaps()),
            "unavailable_endpoints": self.availability.unavailable(),
            "unknown_enum_values": {
                f"{enum}:{raw}": count
                for (enum, raw), count in self.enums.unknown_sightings().items()
            },
        }

    @staticmethod
    def estimate_requests(id_count: int, chunk_size: int = 200) -> int:
        """~27,000 tradable items / 200 per request = ~135 requests = ~27s at 5/s."""
        return -(-id_count // chunk_size)


__all__ = [
    "GW2Client",
    "BulkResult",
    "FetchResult",
    "TokenInfo",
    "chunked",
    "needs_auth",
    "AUTHENTICATED_PREFIXES",
]
