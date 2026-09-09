"""Reproduce the "recipes vanish" experiment against the live API.

    python3 examples/schema_canary.py

Two requests, no key. If the counts ever converge, ArenaNet changed something
and the schema floor is worth revisiting.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gw2api import Config, GW2Client


def main() -> int:
    pinned = GW2Client()
    old = GW2Client(
        config=Config(schema_version="2019-12-19T00:00:00.000Z", allow_old_schema=True)
    )

    with_currency = set(pinned.get_index("recipes"))
    without = set(old.get_index("recipes"))
    hidden = sorted(with_currency - without)

    print(f"recipe index @{pinned.config.schema_version}: {len(with_currency)}")
    print(f"recipe index @{old.config.schema_version}: {len(without)}")
    print(f"invisible to an under-pinned client: {len(hidden)}")

    if hidden:
        sample = pinned.get_ids("recipes", hidden[:5])
        for record in sample:
            types = [i.get("type") for i in record.get("ingredients", [])]
            print(f"  recipe {record['id']}: ingredients {types}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
