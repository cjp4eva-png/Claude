"""A worked example of the intended shape of a hub process.

Run it against the fake transport (no network, no key needed):

    python3 examples/hub_sweep.py

Or against the real API:

    GW2_API_KEY=XXXX-... python3 examples/hub_sweep.py --live
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gw2api import Config, Endpoints, GW2Client, MissingPermissionError, SQLiteGapStore
from gw2api.testing import FakeTransport, bulk_echo


def build_client(live: bool) -> GW2Client:
    config = Config()  # schema pinned at 2022-03-23 by default
    if live:
        return GW2Client(
            api_key=os.environ.get("GW2_API_KEY"),
            config=config,
            gap_store=SQLiteGapStore("gw2_gaps.sqlite"),
        )

    transport = FakeTransport()
    transport.respond("/v2/build", body={"id": 170_000}, times=100)
    transport.respond(
        "/v2/tokeninfo",
        body={"id": "DEMO", "name": "demo key",
              "permissions": ["account", "tradingpost", "characters", "builds", "wallet"]},
        times=10,
    )
    items = {i: {"id": i, "buys": {"unit_price": 10 * i}, "sells": {"unit_price": 12 * i}}
             for i in range(1, 251)}
    # Two ids will not come back: the point of the exercise.
    transport.handle("commerce/prices", bulk_echo(items, missing=[7, 42]))
    return GW2Client(api_key="DEMO-KEY", config=config, transport=transport)


def main(live: bool = False) -> int:
    api = build_client(live)
    gw2 = Endpoints(api)

    # 1. Fail at startup, specifically, rather than 403-ing three hours in.
    try:
        info = api.validate_permissions(["account_sync", "trading_post_history"])
        print(f"key {info.name!r} carries: {', '.join(info.permissions)}")
    except MissingPermissionError as exc:
        print(exc)
        return 2

    # 2. A price sweep. Chunked at 200 ids, rate limited, retried, gap-recorded.
    item_ids = list(range(1, 251))
    print(f"sweeping {len(item_ids)} items "
          f"(~{api.estimate_requests(len(item_ids))} requests at 5/s)")
    prices = gw2.commerce.prices.sweep(item_ids)

    print(f"  observed : {len(prices.records)}")
    print(f"  missing  : {list(prices.missing_ids)}  <- gaps, not zeroes")
    print(f"  requests : {prices.requests_made}")
    print(f"  complete : {prices.complete}")

    # 3. Every row is storable as-is: payload plus provenance.
    if prices.records:
        row = prices.rows()[0]
        print("\nfirst row:")
        for key in ("id", "observed_at", "game_build", "schema_version",
                    "source", "confidence", "request_id"):
            print(f"  {key:15} {row.get(key)}")

    # 4. And so is every hole.
    for gap in api.gaps.open_gaps("commerce/prices"):
        print(f"\ngap: {gap.to_dict()}")

    print(f"\nstatus: {api.status()['rate_limit']['by_priority']['market_sweep']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(live="--live" in sys.argv))
