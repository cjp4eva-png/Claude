"""HTTP transport.

Deliberately thin and swappable.  The default implementation uses only the
standard library, so the package has no install-time dependencies; anyone who
would rather use ``requests``/``httpx``/a connection-pooling client only has to
satisfy the :class:`Transport` protocol.

The transport knows nothing about schema pinning, rate limits, retries or gaps.
It turns a URL into a status, headers and bytes - or raises
:class:`~gw2api.errors.TransportError` if it could not get that far.
"""

from __future__ import annotations

import gzip
import json
import socket
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, field
from typing import Any, Iterator, Mapping, Protocol, runtime_checkable

from .errors import TransportError


class Headers(Mapping[str, str]):
    """Case-insensitive read-only header mapping."""

    __slots__ = ("_items",)

    def __init__(self, items: Mapping[str, str] | None = None) -> None:
        self._items: dict[str, tuple[str, str]] = {}
        for key, value in (items or {}).items():
            self._items[key.lower()] = (key, value)

    def __getitem__(self, key: str) -> str:
        return self._items[key.lower()][1]

    def __iter__(self) -> Iterator[str]:
        return (original for original, _ in self._items.values())

    def __len__(self) -> int:
        return len(self._items)

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return f"Headers({ {k: v for k, v in self.items()} !r})"

    def get_int(self, key: str, default: int | None = None) -> int | None:
        try:
            return int(self[key])
        except (KeyError, TypeError, ValueError):
            return default


@dataclass
class HTTPResponse:
    status: int
    url: str
    headers: Headers = field(default_factory=Headers)
    body: bytes = b""
    elapsed: float = 0.0

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")

    def json(self) -> Any:
        """Parsed body, or ``None`` when there is nothing parseable.

        A malformed body is not allowed to crash the retry layer - it needs the
        status far more than it needs the payload.
        """
        if not self.body:
            return None
        try:
            return json.loads(self.text)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None

    # Paging headers, read on every index/page request.
    @property
    def page_total(self) -> int | None:
        return self.headers.get_int("X-Page-Total")

    @property
    def result_total(self) -> int | None:
        return self.headers.get_int("X-Result-Total")

    @property
    def last_modified(self) -> str | None:
        return self.headers.get("Last-Modified")


@runtime_checkable
class Transport(Protocol):
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: float = 30.0,
    ) -> HTTPResponse:
        """Perform one HTTP request.  Raise TransportError for network failures."""


def _decode(raw: bytes, encoding: str | None) -> bytes:
    if not encoding:
        return raw
    encoding = encoding.lower()
    try:
        if encoding == "gzip":
            return gzip.decompress(raw)
        if encoding == "deflate":
            return zlib.decompress(raw)
    except (OSError, zlib.error):
        return raw
    return raw


class UrllibTransport:
    """Standard-library transport.  No third-party dependencies."""

    def __init__(self, opener: urllib.request.OpenerDirector | None = None) -> None:
        self._opener = opener or urllib.request.build_opener()

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: float = 30.0,
    ) -> HTTPResponse:
        request = urllib.request.Request(url, method=method.upper())
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        request.add_header("Accept-Encoding", "gzip, deflate")
        try:
            with self._opener.open(request, timeout=timeout) as response:
                raw = response.read()
                return HTTPResponse(
                    status=response.status,
                    url=response.url,
                    headers=Headers(dict(response.headers.items())),
                    body=_decode(raw, response.headers.get("Content-Encoding")),
                )
        except urllib.error.HTTPError as exc:
            # 4xx/5xx (and 304) are answers, not transport failures: the retry
            # layer decides what they mean.
            body = b""
            try:
                body = exc.read()
            except Exception:  # pragma: no cover - body already consumed
                pass
            hdrs = Headers(dict(exc.headers.items()) if exc.headers else {})
            return HTTPResponse(
                status=exc.code,
                url=url,
                headers=hdrs,
                body=_decode(body, hdrs.get("Content-Encoding")),
            )
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
            raise TransportError(f"{type(exc).__name__}: {exc}", url=url, cause=exc) from exc


__all__ = ["Transport", "UrllibTransport", "HTTPResponse", "Headers"]
