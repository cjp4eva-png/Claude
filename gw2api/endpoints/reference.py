"""Static reference families: cached until the game build changes."""

from __future__ import annotations

from typing import Any, Mapping, Sequence, TYPE_CHECKING

from ..ratelimit import Priority
from .base import BulkEndpoint, SingletonEndpoint

if TYPE_CHECKING:  # pragma: no cover
    from ..client import BulkResult


class Build(SingletonEndpoint):
    """``/v2/build`` - one cheap request that dates every other one."""

    path = "build"

    def current(self) -> int | None:
        """The build id, via the client's poll-limited cache."""
        return self.client.game_build()


class Items(BulkEndpoint):
    path = "items"
    default_priority = Priority.BACKFILL


class Skins(BulkEndpoint):
    path = "skins"
    default_priority = Priority.BACKFILL


class Currencies(BulkEndpoint):
    path = "currencies"


class Professions(BulkEndpoint):
    path = "professions"


class Traits(BulkEndpoint):
    path = "traits"
    default_priority = Priority.BACKFILL


class Achievements(BulkEndpoint):
    path = "achievements"
    default_priority = Priority.BACKFILL


class Recipes(BulkEndpoint):
    """``/v2/recipes``.

    Currency ingredients only appear at schema 2022-03-23 or later, which the
    config enforces: below it, recipes that consume a currency are absent from
    the index entirely, and legendary crafting is exactly where those live.
    """

    path = "recipes"
    default_priority = Priority.BACKFILL

    def search_by_output(self, item_id: Any, *, priority: Priority | None = None) -> list[Any]:
        result = self.client.fetch(
            "recipes/search", params={"output": item_id},
            priority=priority or self.default_priority,
        )
        return list(result.payload or [])

    def search_by_input(self, item_id: Any, *, priority: Priority | None = None) -> list[Any]:
        result = self.client.fetch(
            "recipes/search", params={"input": item_id},
            priority=priority or self.default_priority,
        )
        return list(result.payload or [])

    def with_currency_ingredients(self, result: "BulkResult") -> list[Mapping[str, Any]]:
        """Recipes in ``result`` that consume a currency.

        Useful as a canary: if this is empty across a full recipe sweep, the
        schema pin is probably older than it should be.
        """
        found = []
        for record in result.records:
            ingredients: Sequence[Mapping[str, Any]] = record.get("ingredients") or ()
            if any(str(i.get("type", "")).lower() == "currency" for i in ingredients):
                found.append(record.payload)
        return found


__all__ = [
    "Build", "Items", "Skins", "Currencies", "Professions",
    "Traits", "Achievements", "Recipes",
]
