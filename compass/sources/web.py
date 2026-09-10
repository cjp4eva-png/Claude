"""Sources downloaded from a website.

``HttpFileSource`` downloads one URL into staging.  The URL comes from
``reference.urls`` (empty string = do not download); the first load may fall
back to a hand-obtained copy in ``reference.local_files_directory`` so a
fresh install still works offline.  The fallback is *first load only*: once a
live copy exists, a download failure marks it stale rather than quietly
replacing it with whatever older file happens to be on the NAS.
"""

from __future__ import annotations

import datetime as _dt
import email.utils
from pathlib import Path

from gw2api.settings import Settings

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource
from .localfile import LocalFileSource


class HttpFileSource(LocalFileSource):
    kind = "http"
    group = "web"
    #: Overridden by ``reference.urls[name]`` when present.
    default_url: str = ""

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def client(self, settings: Settings) -> HttpClient:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http

    def url_for(self, settings: Settings) -> str:
        configured = settings.reference.urls.get(self.name)
        return self.default_url if configured is None else str(configured)

    @staticmethod
    def version_from_headers(headers) -> str | None:  # type: ignore[no-untyped-def]
        modified = headers.get("Last-Modified") if headers else None
        if modified:
            try:
                stamp = email.utils.parsedate_to_datetime(modified)
                return f"modified {stamp.astimezone(_dt.timezone.utc):%Y-%m-%d}"
            except (TypeError, ValueError):
                return f"modified {modified}"
        etag = headers.get("ETag") if headers else None
        return f"etag {etag.strip(chr(34))}" if etag else None

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        url = self.url_for(settings)
        target = staging / self.live_filename
        staging.mkdir(parents=True, exist_ok=True)
        if url:
            try:
                response = self.client(settings).get(url)
            except Exception as exc:  # noqa: BLE001 - fall back only on a first load
                if self.has_live_copy or not self.patterns:
                    raise
                fallback = super().fetch(staging, settings)
                fallback.origin = f"{fallback.origin} (download failed: {exc})"
                return fallback
            target.write_bytes(response.body)
            return Fetched(path=target, origin=url,
                           upstream_version=self.version_of(target) or self.version_from_headers(response.headers))
        if not self.patterns:
            raise RuntimeError(f"no URL configured for {self.name} (reference.urls) and no local file to use")
        return super().fetch(staging, settings)


__all__ = ["HttpFileSource"]
