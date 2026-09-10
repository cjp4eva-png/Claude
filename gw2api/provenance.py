"""What every stored record carries.

A bare payload is not storable.  Six extra fields turn it into a fact with a
history: when we saw it, what game build and schema produced it, where it came
from, how much we trust it, and which sweep it belonged to.

``request_id`` is the one people skip and then wish they had: it is what lets
you reconstruct which ids were in a given sweep, and therefore which ids were
*missing* from it.
"""

from __future__ import annotations

import datetime as _dt
import uuid
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any, Iterator, Mapping


class Source(str, Enum):
    """Where a record came from.  Keeps third-party backfill visibly seamed."""

    GW2_API = "gw2_api"
    GW2BLTC = "gw2bltc"
    GW2EFFICIENCY = "gw2efficiency"
    CURATED = "curated"
    USER_OBSERVED = "user_observed"
    # The scope spec (§7.1) widens the set for the reference store.
    MYSTICCRAFTING = "mysticcrafting"
    ESTREYA = "estreya"
    WARDROBE_ANALYSER = "wardrobe_analyser"
    WIKI = "wiki"
    MUMBLELINK = "mumblelink"
    DRF = "drf"
    USER_STATED = "user_stated"


class Confidence(str, Enum):
    """How much weight downstream valuation may put on this row.

    ``UNKNOWN`` is what a gap resolves to.  It is never zero.
    """

    CONFIRMED = "confirmed"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"


def new_request_id() -> str:
    """One id per logical operation (a whole sweep), not per HTTP request."""
    return uuid.uuid4().hex


@dataclass(frozen=True)
class Provenance:
    observed_at: _dt.datetime
    game_build: int | None
    schema_version: str
    source: Source = Source.GW2_API
    confidence: Confidence = Confidence.CONFIRMED
    request_id: str = ""
    #: Endpoint the row came from - not in the spec's minimum set, but free and
    #: it saves a join every time you ask "where did this number come from?".
    endpoint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "observed_at": self.observed_at.isoformat(),
            "game_build": self.game_build,
            "schema_version": self.schema_version,
            "source": self.source.value,
            "confidence": self.confidence.value,
            "request_id": self.request_id,
            "endpoint": self.endpoint,
        }

    def downgraded(self, confidence: Confidence) -> "Provenance":
        """Return a copy at lower confidence (used when a path crosses a gap)."""
        return replace(self, confidence=confidence)


@dataclass(frozen=True)
class Record:
    """An API payload plus its provenance.

    Behaves enough like a mapping (``record["id"]``, ``in``, ``.get``) that
    endpoint wrappers stay thin, while keeping the payload and its provenance
    distinguishable instead of merged into one soup of keys.
    """

    payload: Mapping[str, Any]
    provenance: Provenance

    @property
    def id(self) -> Any:
        return self.payload.get("id", self.payload.get("name"))

    def __getitem__(self, key: str) -> Any:
        return self.payload[key]

    def __contains__(self, key: object) -> bool:
        return key in self.payload

    def __iter__(self) -> Iterator[str]:
        return iter(self.payload)

    def get(self, key: str, default: Any = None) -> Any:
        return self.payload.get(key, default)

    def to_dict(self) -> dict[str, Any]:
        """Flat storable form: payload fields plus the provenance envelope.

        Provenance keys win on collision - an ``observed_at`` field invented by
        ArenaNet must not be able to overwrite ours.  The shadowed original is
        preserved under ``payload_<key>`` rather than dropped.
        """
        prov = self.provenance.to_dict()
        out: dict[str, Any] = {}
        for key, value in self.payload.items():
            if key in prov:
                out[f"payload_{key}"] = value
            else:
                out[key] = value
        out.update(prov)
        return out


__all__ = ["Source", "Confidence", "Provenance", "Record", "new_request_id"]
