"""A polite downloader for the websites the reference store reads from.

Nothing clever: one request at a time, a real User-Agent, a minimum gap
between requests to the same host, and the retry policy from document 03
(transient = 429/5xx/timeouts with backoff; 400 and 404 never retried; 503
treated as "the site says it is unavailable", not as a blip to hammer).

Injectable transport and clock, so tests run against a fake and in virtual
time - the same fakes the API client uses.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Mapping
from urllib.parse import urlparse

from gw2api.clock import Clock, SystemClock
from gw2api.config import RetryConfig
from gw2api.errors import GW2Error, TransportError
from gw2api.observability import fields, get_logger
from gw2api.retry import BackoffPolicy, Outcome, classify
from gw2api.settings import Settings
from gw2api.transport import HTTPResponse, Transport, UrllibTransport

DEFAULT_USER_AGENT = "GW2Compass/0.1 (+https://github.com/cjp4eva-png/Claude)"


class HttpError(GW2Error):
    """A download that did not succeed after every allowed attempt."""

    def __init__(self, message: str, *, url: str, status: int | None = None, attempts: int = 1) -> None:
        super().__init__(message)
        self.url = url
        self.status = status
        self.attempts = attempts


class HttpClient:
    """GET with throttling, retries and logging.  Returns the raw response."""

    def __init__(
        self,
        *,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: float = 60.0,
        throttle_seconds: float = 1.0,
        max_attempts: int = 5,
        transport: Transport | None = None,
        clock: Clock | None = None,
        backoff: BackoffPolicy | None = None,
        logger: Any = None,
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self.throttle_seconds = throttle_seconds
        self.max_attempts = max_attempts
        self.transport = transport or UrllibTransport()
        self.clock = clock or SystemClock()
        self.backoff = backoff or BackoffPolicy(RetryConfig(max_attempts=max_attempts))
        self.log = logger or get_logger("http")
        self._last_by_host: dict[str, float] = {}
        self.requests_made = 0

    @classmethod
    def from_settings(cls, settings: Settings, **overrides: Any) -> "HttpClient":
        options: dict[str, Any] = dict(
            user_agent=settings.reference.user_agent,
            timeout=settings.reference.http_timeout_seconds,
            throttle_seconds=settings.reference.throttle_seconds,
            max_attempts=settings.client.retry.max_attempts,
            backoff=BackoffPolicy(settings.client.retry),
        )
        options.update(overrides)
        return cls(**options)

    # -- politeness -----------------------------------------------------------

    def _throttle(self, url: str) -> None:
        host = urlparse(url).netloc.lower()
        last = self._last_by_host.get(host)
        if last is not None:
            gap = self.throttle_seconds - (self.clock.monotonic() - last)
            if gap > 0:
                self.clock.sleep(gap)
        self._last_by_host[host] = self.clock.monotonic()

    # -- requests ---------------------------------------------------------------

    def get(self, url: str, *, headers: Mapping[str, str] | None = None,
            max_attempts: int | None = None,
            on_attempt: Callable[[int | None, int, Any, str], None] | None = None) -> HTTPResponse:
        """``on_attempt(status, bytes, headers, problem)``: told after EVERY attempt, retries included - status None
        for no answer at all, problem "" for an answer kept (a caller that writes each request down: the rotation
        puller's requests.log, block 42 section 2(f))."""
        allowed = max_attempts or self.max_attempts
        request_headers = {"User-Agent": self.user_agent, "Accept": "*/*", **(headers or {})}
        attempt = 0
        while True:
            attempt += 1
            self._throttle(url)
            started = self.clock.monotonic()
            try:
                response: HTTPResponse | None = self.transport.request(
                    "GET", url, headers=request_headers, timeout=self.timeout
                )
                decision = classify(status=response.status, headers=response.headers)
            except TransportError as exc:
                response = None
                decision = classify(exception=exc)
            self.requests_made += 1
            seconds = self.clock.monotonic() - started
            self.log.info("%s", fields(
                url=url, status=decision.status if response else "error",
                bytes=len(response.body) if response else None,
                seconds=round(seconds, 3), attempt=attempt if attempt > 1 else None,
            ))
            kept = decision.outcome in (Outcome.SUCCESS, Outcome.NOT_MODIFIED) and response is not None
            if on_attempt is not None:
                on_attempt(response.status if response is not None else None,
                           len(response.body or b"") if response is not None else 0,
                           response.headers if response is not None else None,
                           "" if kept else (decision.message or f"HTTP {decision.status}"))
            if kept:
                return response
            if response is not None and response.status in (401, 403):
                # The classifier's "invalid key" reading is for the game API.  A
                # website's 401/403 is a refusal - say so, and do not retry it.
                raise HttpError(
                    f"could not download {url}: the site refused the request (HTTP {response.status})",
                    url=url, status=response.status, attempts=attempt,
                )
            if decision.outcome is Outcome.RETRY and attempt < allowed:
                delay = self.backoff.delay_for(attempt, retry_after=decision.retry_after)
                self.log.warning("retrying %s", fields(url=url, attempt=attempt, of=allowed,
                                                        wait=round(delay, 1), reason=decision.message))
                self.clock.sleep(delay)
                continue
            status = decision.status
            if decision.outcome is Outcome.DISABLED:
                reason = "the site reports it is unavailable (HTTP 503)"
            elif decision.outcome is Outcome.RETRY:
                reason = f"gave up after {attempt} attempts: {decision.message}"
            else:
                reason = decision.message
            raise HttpError(f"could not download {url}: {reason}", url=url, status=status, attempts=attempt)

    def get_json(self, url: str, **kw: Any) -> Any:
        response = self.get(url, headers={"Accept": "application/json"}, **kw)
        try:
            return json.loads(response.text)
        except json.JSONDecodeError as exc:
            raise HttpError(f"{url} did not return valid JSON: {exc.msg}", url=url, status=response.status) from exc


__all__ = ["HttpClient", "HttpError", "DEFAULT_USER_AGENT"]
