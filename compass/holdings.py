"""What the account holds right now: material storage, the bank, the shared
inventory slots, and every character's bags.

Used two ways: snapshotted into the archive (a position over time is worth
having), and folded into the watchlist so anything you own is in the fast
lane of the market recorder.  Legendary armory and equipped gear are left
out on purpose - they are not things you would sell.

Every area is recorded as observed or not, so a failed bank read produces
"bank not recorded" downstream - never "you have nothing in the bank".
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from gw2api.client import GW2Client
from gw2api.errors import GW2Error
from gw2api.ratelimit import Priority

#: Feature names from gw2api.permissions that holdings need the key to carry.
HOLDINGS_FEATURES: tuple[str, ...] = ("materials", "bank", "shared_inventory", "character_inventory")


def area_row(area: str, observed: bool, error: str | None = None) -> dict[str, Any]:
    """The row that says whether an area was seen in this snapshot."""
    row: dict[str, Any] = {"kind": "area", "area": area, "observed": observed}
    if error:
        row["error"] = error
    return row


def _slot_rows(slots: Iterable[Any], location: str, **extra: Any) -> list[dict[str, Any]]:
    rows = []
    for slot in slots or ():
        if not isinstance(slot, Mapping) or slot.get("id") is None:
            continue
        count = slot.get("count", 1)
        if not count:
            continue
        row: dict[str, Any] = {"item_id": slot["id"], "count": count, "location": location}
        if slot.get("binding"):
            row["binding"] = slot["binding"]
        if slot.get("bound_to"):
            row["bound_to"] = slot["bound_to"]
        row.update(extra)
        rows.append(row)
    return rows


def fetch_holdings(client: GW2Client, *, priority: Priority = Priority.ACCOUNT_SYNC,
                   characters: Any = None) -> tuple[list[dict[str, Any]], list[str]]:
    """``(rows, problems)``.  Each area is fetched on its own so one failure
    does not lose the others; every failure is named in ``problems`` and
    recorded as an unobserved area row.

    ``characters`` may be a bulk result already fetched (the account snapshot
    uses the same request), so the characters are asked for once per cycle.
    """
    rows: list[dict[str, Any]] = []
    problems: list[str] = []

    def area(name: str, endpoint: str, location: str) -> None:
        try:
            record = client.get_one(endpoint, priority=priority, use_cache=False)
            rows.extend(_slot_rows(record.get("value") or (), location))
            rows.append(area_row(location, True))
        except GW2Error as exc:
            problems.append(f"{name}: {exc}")
            rows.append(area_row(location, False, str(exc)))

    area("material storage", "account/materials", "materials")
    area("bank", "account/bank", "bank")
    area("shared inventory", "account/inventory", "shared")

    try:
        if characters is None:
            names = [str(n) for n in client.get_index("characters", priority=priority, use_cache=False)]
            result = client.get_ids("characters", names, priority=priority, id_field="name", use_cache=False)
        else:
            result = characters
        rows.append(area_row("characters", True))
        for record in result.records:
            character = str(record.get("name") or record.id)
            for bag in record.get("bags") or ():
                if isinstance(bag, Mapping):
                    rows.extend(_slot_rows(bag.get("inventory") or (), "character", character=character))
            rows.append(area_row(f"character:{character}", True))
        for name in result.missing_ids:
            problems.append(f"character {name}: did not come back")
            rows.append(area_row(f"character:{name}", False, "did not come back"))
        for exc in result.errors:
            problems.append(f"characters: {exc}")
    except GW2Error as exc:
        problems.append(f"characters: {exc}")
        rows.append(area_row("characters", False, str(exc)))

    return rows, problems


def item_ids(rows: Iterable[Mapping[str, Any]]) -> set[int]:
    out: set[int] = set()
    for row in rows:
        try:
            out.add(int(row["item_id"]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


__all__ = ["fetch_holdings", "item_ids", "area_row", "HOLDINGS_FEATURES"]
