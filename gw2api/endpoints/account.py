"""Authenticated account and character families."""

from __future__ import annotations

import datetime as _dt
from typing import Any, Iterable, Mapping, TYPE_CHECKING
from urllib.parse import quote

from ..provenance import Record
from ..ratelimit import Priority
from .base import EndpointFamily, SingletonEndpoint

if TYPE_CHECKING:  # pragma: no cover
    from ..client import BulkResult


class Account(SingletonEndpoint):
    """``/v2/account`` plus its sub-resources."""

    path = "account"
    default_priority = Priority.ACCOUNT_SYNC

    def sub(self, name: str, *, priority: Priority | None = None) -> Record:
        """Any ``/v2/account/<name>`` resource (bank, materials, wallet, ...)."""
        return self.client.get_one(
            f"account/{name.strip('/')}", priority=priority or self.default_priority, use_cache=False
        )

    def bank(self, **kw: Any) -> Record:
        return self.sub("bank", **kw)

    def materials(self, **kw: Any) -> Record:
        return self.sub("materials", **kw)

    def wallet(self, **kw: Any) -> Record:
        return self.sub("wallet", **kw)

    def inventory(self, **kw: Any) -> Record:
        return self.sub("inventory", **kw)


class Characters(EndpointFamily):
    """``/v2/characters``.

    ``/v2/characters/<name>`` returns an aggregated summary - one request
    instead of a dozen sub-endpoint calls.  It excludes quests, heropoints, sab
    and the ``/active`` variants; fetch those separately only when you need them.

    ``last_modified`` (schema 2019-02-21+) is what makes account sync cheap:
    skip characters that have not changed rather than refetching everything.
    """

    path = "characters"
    id_field = "name"
    default_priority = Priority.ACCOUNT_SYNC

    #: Not included in the aggregated summary.
    EXCLUDED_FROM_SUMMARY = ("quests", "heropoints", "sab", "buildtabs/active", "equipmenttabs/active")

    def names(self, *, priority: Priority | None = None) -> list[str]:
        return [str(n) for n in self.client.get_index(
            self.path, priority=priority or self.default_priority, use_cache=False
        )]

    def summary(self, name: str, *, priority: Priority | None = None) -> Record:
        """The aggregated character summary - one call, not a dozen."""
        return self.client.get_one(
            f"{self.path}/{quote(name, safe='')}",
            priority=priority or self.default_priority, use_cache=False,
        )

    def sub(self, name: str, resource: str, *, priority: Priority | None = None) -> Record:
        """One of the sub-resources the summary leaves out."""
        return self.client.get_one(
            f"{self.path}/{quote(name, safe='')}/{resource.strip('/')}",
            priority=priority or self.default_priority, use_cache=False,
        )

    def get(
        self,
        names: Iterable[str],
        *,
        priority: Priority | None = None,
        request_id: str | None = None,
    ) -> "BulkResult":
        return self.client.get_ids(
            self.path, names, priority=priority or self.default_priority,
            id_field=self.id_field, request_id=request_id, use_cache=False,
        )

    @staticmethod
    def _parse_ts(value: Any) -> _dt.datetime | None:
        if not value:
            return None
        text = str(value).replace("Z", "+00:00")
        try:
            parsed = _dt.datetime.fromisoformat(text)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)

    def changed_since(
        self,
        summaries: Iterable[Record],
        known: Mapping[str, Any],
    ) -> list[str]:
        """Names whose ``last_modified`` is newer than what we already stored.

        Feed this the cheap bulk fetch and it tells you which characters are
        worth spending detailed requests on.
        """
        changed: list[str] = []
        for record in summaries:
            name = str(record.get("name") or record.id)
            remote = self._parse_ts(record.get("last_modified"))
            local = self._parse_ts(known.get(name))
            if remote is None:
                # No last_modified means the schema pin is too old to gate on;
                # treat it as changed rather than silently skipping real edits.
                changed.append(name)
            elif local is None or remote > local:
                changed.append(name)
        return changed


class Wallet(EndpointFamily):
    path = "account/wallet"
    default_priority = Priority.ACCOUNT_SYNC

    def get(self, *, priority: Priority | None = None) -> Record:
        return self.client.get_one(
            self.path, priority=priority or self.default_priority, use_cache=False
        )


__all__ = ["Account", "Characters", "Wallet"]
