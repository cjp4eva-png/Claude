"""Trading post families.  Never cached - the snapshot is the point."""

from __future__ import annotations

from typing import Any, Iterable, TYPE_CHECKING

from ..provenance import Record
from ..ratelimit import Priority
from .base import BulkEndpoint, EndpointFamily

if TYPE_CHECKING:  # pragma: no cover
    from ..client import BulkResult


class Prices(BulkEndpoint):
    """``/v2/commerce/prices`` - the cheap one; a full sweep is ~135 requests."""

    path = "commerce/prices"
    default_priority = Priority.MARKET_SWEEP

    def sweep(self, item_ids: Iterable[Any], *, request_id: str | None = None) -> "BulkResult":
        """Snapshot prices for a set of items, recording every id that fell out.

        ~27,000 tradable items at 200 ids per request is ~135 requests, about
        27 seconds at 5/s, so a full snapshot every few minutes is comfortable.
        """
        return self.get(item_ids, priority=Priority.MARKET_SWEEP, request_id=request_id)


class Listings(BulkEndpoint):
    """``/v2/commerce/listings`` - order-book depth, far heavier per item.

    Heavy enough that "watchlist or full market?" is a real decision: the
    payload is every buy and sell rung, not two numbers.
    """

    path = "commerce/listings"
    default_priority = Priority.MARKET_SWEEP


class Exchange(EndpointFamily):
    """``/v2/commerce/exchange`` - gem/coin conversion rates."""

    path = "commerce/exchange"

    def coins_to_gems(self, quantity: int, *, priority: Priority = Priority.INTERACTIVE) -> Record:
        return self.client.get_one(
            "commerce/exchange/coins", params={"quantity": quantity},
            priority=priority, use_cache=False,
        )

    def gems_to_coins(self, quantity: int, *, priority: Priority = Priority.INTERACTIVE) -> Record:
        return self.client.get_one(
            "commerce/exchange/gems", params={"quantity": quantity},
            priority=priority, use_cache=False,
        )


class Transactions(EndpointFamily):
    """``/v2/commerce/transactions`` - authenticated, and server-cached for 5 minutes.

    Polling faster than the server cache spends budget on bytes that cannot
    have changed, so this wrapper refuses to re-poll inside the window unless
    explicitly forced, and says so rather than silently returning stale rows.
    """

    path = "commerce/transactions"
    default_priority = Priority.ACCOUNT_SYNC

    def __init__(self, client: Any) -> None:
        super().__init__(client)
        self._last_fetch_mono: dict[str, float] = {}
        self._last_result: dict[str, "BulkResult"] = {}

    def _window(self) -> float:
        return self.client.config.cache.transactions_server_cache_seconds

    def seconds_until_fresh(self, kind: str = "current/buys") -> float:
        last = self._last_fetch_mono.get(kind)
        if last is None:
            return 0.0
        return max(0.0, self._window() - (self.client.clock.monotonic() - last))

    def get(
        self,
        kind: str = "current/buys",
        *,
        priority: Priority | None = None,
        force: bool = False,
        page_size: int | None = None,
        max_pages: int | None = None,
    ) -> "BulkResult":
        """``kind`` is one of ``current/buys``, ``current/sells``, ``history/buys``,
        ``history/sells``."""
        if not force and self.seconds_until_fresh(kind) > 0 and kind in self._last_result:
            return self._last_result[kind]
        result = self.client.get_paged(
            f"{self.path}/{kind}", priority=priority or self.default_priority,
            page_size=page_size, max_pages=max_pages, use_cache=False,
        )
        self._last_fetch_mono[kind] = self.client.clock.monotonic()
        self._last_result[kind] = result
        return result


class Delivery(EndpointFamily):
    """``/v2/commerce/delivery`` - what is waiting in the pickup box."""

    path = "commerce/delivery"
    default_priority = Priority.ACCOUNT_SYNC

    def get(self, *, priority: Priority | None = None) -> Record:
        return self.client.get_one(
            self.path, priority=priority or self.default_priority, use_cache=False
        )


class Commerce:
    """Namespace grouping the trading post families."""

    def __init__(self, client: Any) -> None:
        self.prices = Prices(client)
        self.listings = Listings(client)
        self.exchange = Exchange(client)
        self.transactions = Transactions(client)
        self.delivery = Delivery(client)


__all__ = ["Commerce", "Prices", "Listings", "Exchange", "Transactions", "Delivery"]
