"""Test doubles, shipped with the package.

A client whose failure modes are only reachable against the live API is a
client whose failure modes are never tested.  :class:`FakeTransport` makes 206,
429, flaky 403s and build changes ordinary things to write a test about - for
this package's own suite and for anything built on top of it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
from urllib.parse import parse_qs, urlparse

from .errors import TransportError
from .transport import Headers, HTTPResponse


@dataclass
class RecordedCall:
    """One request the client made, decomposed for assertions."""

    method: str
    url: str
    headers: Mapping[str, str]
    path: str
    params: Mapping[str, list[str]]

    @property
    def endpoint(self) -> str:
        return self.path.split("/v2/", 1)[-1]

    @property
    def ids(self) -> list[str]:
        raw = self.params.get("ids", [])
        return [i for value in raw for i in value.split(",") if i]

    @property
    def schema_version(self) -> str | None:
        values = self.params.get("v")
        return values[0] if values else None

    @property
    def authorization(self) -> str | None:
        for key, value in self.headers.items():
            if key.lower() == "authorization":
                return value
        return None


@dataclass
class Stub:
    """A canned response."""

    status: int = 200
    body: Any = None
    headers: Mapping[str, str] = field(default_factory=dict)
    raises: BaseException | None = None

    def to_response(self, url: str) -> HTTPResponse:
        if self.raises is not None:
            raise self.raises
        raw = b"" if self.body is None else json.dumps(self.body).encode()
        return HTTPResponse(status=self.status, url=url, headers=Headers(dict(self.headers)), body=raw)


Handler = Callable[[RecordedCall], Stub]


class FakeTransport:
    """Pattern-matched fake with queued and dynamic responses.

    Routes are matched in registration order by substring against the URL, so
    ``"commerce/prices"`` matches any prices request.  Queued stubs are consumed
    one per call, which is what makes "429 then 200" a two-line test.
    """

    def __init__(self, default: Stub | None = None) -> None:
        self._queues: list[tuple[str, list[Stub]]] = []
        self._handlers: list[tuple[str, Handler]] = []
        self.default = default
        self.calls: list[RecordedCall] = []

    # -- registration -------------------------------------------------------

    def respond(self, pattern: str, *, status: int = 200, body: Any = None,
                headers: Mapping[str, str] | None = None, times: int = 1) -> "FakeTransport":
        return self.queue(pattern, [Stub(status=status, body=body, headers=headers or {})] * times)

    def fail(self, pattern: str, exc: BaseException, *, times: int = 1) -> "FakeTransport":
        return self.queue(pattern, [Stub(raises=exc)] * times)

    def timeout(self, pattern: str, *, times: int = 1) -> "FakeTransport":
        return self.fail(pattern, TransportError("timed out"), times=times)

    def replace(self, pattern: str, stubs: Iterable[Stub]) -> "FakeTransport":
        """Discard anything queued for ``pattern`` and queue these instead.

        Useful for "and now the game build changes": queued stubs are consumed
        in order, so appending would sit behind whatever is still pending.
        """
        self._queues = [(p, q) for p, q in self._queues if p != pattern]
        return self.queue(pattern, stubs)

    def queue(self, pattern: str, stubs: Iterable[Stub]) -> "FakeTransport":
        for existing_pattern, queue in self._queues:
            if existing_pattern == pattern:
                queue.extend(stubs)
                return self
        self._queues.append((pattern, list(stubs)))
        return self

    def handle(self, pattern: str, handler: Handler, *, instead: bool = False) -> "FakeTransport":
        """Dynamic response, e.g. echo back whichever ids were requested.

        Handlers are matched in registration order, so a second one for the same
        pattern never gets a look in.  ``instead=True`` drops the ones already
        registered for that pattern: "and now the account holds something else".
        """
        if instead:
            self._handlers = [(p, h) for p, h in self._handlers if p != pattern]
        self._handlers.append((pattern, handler))
        return self

    # -- transport protocol -------------------------------------------------

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: float = 30.0,
    ) -> HTTPResponse:
        parsed = urlparse(url)
        call = RecordedCall(
            method=method, url=url, headers=dict(headers or {}),
            path=parsed.path, params=parse_qs(parsed.query),
        )
        self.calls.append(call)
        for pattern, queue in self._queues:
            if pattern in url and queue:
                return queue.pop(0).to_response(url)
        for pattern, handler in self._handlers:
            if pattern in url:
                return handler(call).to_response(url)
        if self.default is not None:
            return self.default.to_response(url)
        return Stub(status=404, body={"text": "no route registered in FakeTransport"}).to_response(url)

    # -- assertions ---------------------------------------------------------

    def calls_to(self, pattern: str) -> list[RecordedCall]:
        return [c for c in self.calls if pattern in c.url]

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def reset(self) -> None:
        self.calls.clear()


def bulk_echo(items_by_id: Mapping[Any, Mapping[str, Any]], *, missing: Sequence[Any] = ()) -> Handler:
    """Handler that returns the requested ids, minus ``missing``, with 206 if partial."""
    absent = {str(m) for m in missing}

    def handler(call: RecordedCall) -> Stub:
        requested = call.ids
        body = [
            dict(items_by_id[key])
            for key in (
                k for k in items_by_id
                if str(k) in requested and str(k) not in absent
            )
        ]
        partial = len(body) < len(requested)
        return Stub(status=206 if partial else 200, body=body)

    return handler


__all__ = ["FakeTransport", "Stub", "RecordedCall", "bulk_echo", "Handler"]
