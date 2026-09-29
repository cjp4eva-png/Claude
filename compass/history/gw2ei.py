"""GW2EI's price history, read once into the history store.

GW2EI recorded the whole market itself from the game's API from 28 July 2026 until
it last ran on 23 September 2026, into four tables of its market.db, all keyed
(ItemId, RecordedAt), RecordedAt an ISO text with seven decimals and +00:00:

    PriceHistoryDaily    one row per item per UTC day           -> daily
    PriceHistoryHourly   one row per item per hour              -> hourly
    PriceHistoryMinute   one row per item per minute (3,456)    -> minute
    PriceHistory         every reading of every item            -> raw

A line keeps every column under its own name; "buy" and "sell" are BuyUnitPrice
and SellUnitPrice (a price of 0 is the API's "no orders on that side" and reads as
null), "buy_qty" and "sell_qty" are BuyQuantity and SellQuantity, and GW2EI kept
no sold or bought counts, so those are null.
"""

from __future__ import annotations

from typing import Any, Mapping

from .store import COMMON, moment

SOURCE = "gw2ei"

#: The store's kind for each of GW2EI's tables.
TABLES = {"daily": "PriceHistoryDaily", "hourly": "PriceHistoryHourly", "minute": "PriceHistoryMinute",
          "raw": "PriceHistory"}


def price(value: Any) -> Any:
    """A best price, or None where the side had no orders (the API's 0)."""
    if value is None or (isinstance(value, (int, float)) and value <= 0):
        return None
    return value


def line_from_row(kind: str, row: Mapping[str, Any]) -> dict[str, Any]:
    """One GW2EI row as a line of the store: the chart's words first, then every column as it came."""
    clash = [name for name in row if name in COMMON]
    if clash:
        raise ValueError(f"GW2EI's {TABLES[kind]} has a column named like the store's own words: {clash}")
    line: dict[str, Any] = {
        "at": moment(row["RecordedAt"], day=kind == "daily"),
        "source": SOURCE,
        "buy": price(row.get("BuyUnitPrice")),
        "sell": price(row.get("SellUnitPrice")),
        "buy_qty": row.get("BuyQuantity"),
        "sell_qty": row.get("SellQuantity"),
        "sold": None,
        "bought": None,
    }
    line.update(row)
    return line


__all__ = ["SOURCE", "TABLES", "line_from_row", "price"]
