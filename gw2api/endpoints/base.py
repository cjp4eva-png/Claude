"""Thin typed wrappers, one per endpoint family.

Everything below this package - rate limits, retries, gaps, cache - is already
handled.  A wrapper's whole job is to name the path, name the id field, and
default the priority sensibly.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, TYPE_CHECKING

from ..provenance import Record
from ..ratelimit import Priority

if TYPE_CHECKING:  # pragma: no cover
    from ..client import BulkResult, GW2Client


class EndpointFamily:
    """Base for a ``/v2/<path>`` family."""

    path: str = ""
    id_field: str = "id"
    default_priority: Priority = Priority.INTERACTIVE

    def __init__(self, client: "GW2Client") -> None:
        self.client = client

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return f"<{type(self).__name__} /v2/{self.path}>"


class BulkEndpoint(EndpointFamily):
    """A family supporting ``?ids=`` and, usually, ``?ids=all``."""

    supports_ids_all: bool = True

    def ids(self, *, priority: Priority | None = None) -> list[Any]:
        """The full id index for this family."""
        return self.client.get_index(self.path, priority=priority or self.default_priority)

    def get(
        self,
        ids: Iterable[Any],
        *,
        priority: Priority | None = None,
        request_id: str | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> "BulkResult":
        """Fetch these ids, chunked, with every missing id recorded as a gap."""
        return self.client.get_ids(
            self.path, ids, priority=priority or self.default_priority,
            id_field=self.id_field, request_id=request_id, params=params,
        )

    def one(self, id_: Any, *, priority: Priority | None = None) -> Record | None:
        """A single id.  ``None`` means it did not come back - check ``gaps``."""
        result = self.get([id_], priority=priority)
        return result.records[0] if result.records else None

    def all(self, *, priority: Priority | None = None, request_id: str | None = None) -> "BulkResult":
        """Everything, via ``?ids=all`` when the endpoint allows it."""
        chosen = priority or self.default_priority
        if self.supports_ids_all:
            return self.client.get_all(
                self.path, priority=chosen, id_field=self.id_field, request_id=request_id
            )
        return self.get(self.ids(priority=chosen), priority=chosen, request_id=request_id)

    def page(
        self,
        *,
        priority: Priority | None = None,
        page_size: int | None = None,
        max_pages: int | None = None,
    ) -> "BulkResult":
        """Walk the family by pages instead of by ids."""
        return self.client.get_paged(
            self.path, priority=priority or self.default_priority,
            page_size=page_size, max_pages=max_pages,
        )


class SingletonEndpoint(EndpointFamily):
    """A family that returns one object rather than a list."""

    def get(self, *, priority: Priority | None = None, use_cache: bool = True) -> Record:
        return self.client.get_one(
            self.path, priority=priority or self.default_priority, use_cache=use_cache
        )


__all__ = ["EndpointFamily", "BulkEndpoint", "SingletonEndpoint"]
