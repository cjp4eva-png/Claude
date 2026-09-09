"""Shared fixtures: a client wired to fakes and a virtual clock."""

from __future__ import annotations

import random
import sys
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gw2api import Config, GW2Client, InMemoryGapStore, ManualClock, RetryConfig  # noqa: E402
from gw2api.retry import BackoffPolicy  # noqa: E402
from gw2api.testing import FakeTransport, Stub  # noqa: E402

BUILD_ID = 170_000


def make_client(
    *,
    api_key: str | None = None,
    config: Config | None = None,
    build_id: int | None = BUILD_ID,
    jitter: bool = False,
    max_attempts: int = 5,
    transport: FakeTransport | None = None,
) -> tuple[GW2Client, FakeTransport, ManualClock]:
    """A client whose every dependency is deterministic.

    Backoff jitter is off by default so delays are exactly 1s, 2s, 4s, 8s, 16s
    and can be asserted; :func:`ManualClock.sleep` makes them cost nothing.
    """
    clock = ManualClock()
    transport = transport or FakeTransport()
    if build_id is not None:
        transport.respond("/v2/build", body={"id": build_id}, times=200)
    base = config or Config(retry=RetryConfig(max_attempts=max_attempts, jitter=jitter))
    client = GW2Client(
        api_key=api_key,
        config=base,
        transport=transport,
        clock=clock,
        gap_store=InMemoryGapStore(),
        backoff=BackoffPolicy(base.retry, rng=random.Random(1234)),
    )
    return client, transport, clock


def set_build(transport: FakeTransport, build_id: int, *, times: int = 200) -> None:
    """Point /v2/build at a new build id, discarding anything still queued."""
    transport.replace("/v2/build", [Stub(status=200, body={"id": build_id})] * times)


def price_body(ids: Iterable[Any]) -> list[dict[str, Any]]:
    return [
        {"id": int(i), "whitelisted": True,
         "buys": {"quantity": 100, "unit_price": 10 * int(i)},
         "sells": {"quantity": 50, "unit_price": 12 * int(i)}}
        for i in ids
    ]


def item_body(ids: Iterable[Any], **overrides: Any) -> list[dict[str, Any]]:
    out = []
    for i in ids:
        row = {"id": int(i), "name": f"Item {i}", "type": "Weapon",
               "rarity": "Exotic", "flags": ["NoSell"], "level": 80}
        row.update(overrides)
        out.append(row)
    return out


__all__ = ["make_client", "set_build", "price_body", "item_body", "FakeTransport", "Stub", "BUILD_ID"]
