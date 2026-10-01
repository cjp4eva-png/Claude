"""A made source for the history store's tests: three items with rows in every era of
DataWars2's columns and in each of GW2EI's four tables.

The column names are the real ones: GW2EI's read off market.db's own table_info on 29
September 2026 (read only), DataWars2's off the header of its saved CSV answer
(prompts/gw2ei-history/sites/dw2-v2-history-19721.csv).
"""

from __future__ import annotations

import csv
import io
import sqlite3
from pathlib import Path
from typing import Any

ITEMS = (101, 202, 303)

#: PriceHistoryDaily, PriceHistoryHourly and PriceHistoryMinute share these columns.
SUMMARY_COLUMNS = (
    "ItemId", "RecordedAt", "BuyUnitPrice", "BuyQuantity", "SellUnitPrice", "SellQuantity", "SampleCount",
    "BuyOpen", "BuyHigh", "BuyLow", "BuySum", "SellOpen", "SellHigh", "SellLow", "SellSum", "DemandOpen",
    "DemandHigh", "DemandLow", "DemandSum", "SupplyOpen", "SupplyHigh", "SupplyLow", "SupplySum", "SpreadOpen",
    "SpreadHigh", "SpreadLow", "SpreadClose", "SpreadSum", "Source", "PollTier", "IsLegacyCloseOnly")
#: PriceHistory, every reading.
RAW_COLUMNS = ("ItemId", "RecordedAt", "BuyUnitPrice", "BuyQuantity", "SellUnitPrice", "SellQuantity", "Spread",
               "Source", "PollTier", "CollectionRunId")
TABLE_COLUMNS = {"PriceHistoryDaily": SUMMARY_COLUMNS, "PriceHistoryHourly": SUMMARY_COLUMNS,
                 "PriceHistoryMinute": SUMMARY_COLUMNS, "PriceHistory": RAW_COLUMNS}
KIND_TABLE = {"daily": "PriceHistoryDaily", "hourly": "PriceHistoryHourly", "minute": "PriceHistoryMinute",
              "raw": "PriceHistory"}

#: DataWars2's CSV header, as its answer gives it.
DW2_HEADER = (
    "count,date,itemID,type,buy_delisted,buy_listed,buy_sold,buy_value,buy_price,buy_price_avg,buy_price_max,"
    "buy_price_min,buy_price_stdev,buy_quantity,buy_quantity_avg,buy_quantity_max,buy_quantity_min,"
    "buy_quantity_stdev,sell_delisted,sell_listed,sell_sold,sell_value,sell_price,sell_price_avg,sell_price_max,"
    "sell_price_min,sell_price_stdev,sell_quantity,sell_quantity_avg,sell_quantity_max,sell_quantity_min,"
    "sell_quantity_stdev").split(",")


def _summary_row(item: int, at: str, base: int, n: int) -> dict[str, Any]:
    price = base + n
    return {"ItemId": item, "RecordedAt": at, "BuyUnitPrice": price, "BuyQuantity": 1000 + n,
            "SellUnitPrice": price + 20, "SellQuantity": 500 + n, "SampleCount": 3 + n % 5,
            "BuyOpen": price, "BuyHigh": price + 2, "BuyLow": price - 1, "BuySum": price * 3,
            "SellOpen": price + 20, "SellHigh": price + 22, "SellLow": price + 19, "SellSum": (price + 20) * 3,
            "DemandOpen": 1000, "DemandHigh": 1010, "DemandLow": 990, "DemandSum": 3000,
            "SupplyOpen": 500, "SupplyHigh": 505, "SupplyLow": 495, "SupplySum": 1500,
            "SpreadOpen": 20, "SpreadHigh": 23, "SpreadLow": 18, "SpreadClose": 20, "SpreadSum": 60,
            "Source": "official-gw2-api", "PollTier": 3, "IsLegacyCloseOnly": 0}


def gw2ei_rows(kind: str, item: int) -> list[dict[str, Any]]:
    """GW2EI's rows of one table for one item, the way market.db stores them."""
    base = item * 10
    if kind == "daily":
        stamps = [f"2026-07-{d:02d}T00:00:00.0000000+00:00" for d in (28, 29, 30, 31)] + \
                 ["2026-09-23T00:00:00.0000000+00:00"]
        rows = [_summary_row(item, at, base, n) for n, at in enumerate(stamps)]
        rows[1]["BuyUnitPrice"] = 0                     # a day with no buy orders at the close
        rows[1]["BuyQuantity"] = 0
        return rows
    if kind == "hourly":
        stamps = [f"2026-07-28T{h:02d}:00:00.0000000+00:00" for h in (18, 19, 20, 21)]
        return [_summary_row(item, at, base, n) for n, at in enumerate(stamps)]
    if kind == "minute":
        stamps = [f"2026-07-28T18:{m:02d}:00.0000000+00:00" for m in (21, 22, 23)]
        return [_summary_row(item, at, base, n) for n, at in enumerate(stamps)]
    # raw: fractions of different lengths, which a plain string sort would put out of order
    stamps = ["2026-08-01T03:15:54.6709377+00:00", "2026-08-01T03:15:54.6700000+00:00",
              "2026-08-01T03:15:55.0000000+00:00", "2026-08-01T03:16:24.1000001+00:00"]
    return [{"ItemId": item, "RecordedAt": at, "BuyUnitPrice": base + n, "BuyQuantity": 700 + n,
             "SellUnitPrice": base + 30 + n, "SellQuantity": 300 + n, "Spread": 30,
             "Source": "official-gw2-api", "PollTier": 3, "CollectionRunId": None if n == 0 else 1000 + n}
            for n, at in enumerate(stamps)]


def _cells(**filled: Any) -> dict[str, str]:
    row = {name: "" for name in DW2_HEADER}
    for name, value in filled.items():
        row[name] = str(value)
    return row


def dw2_records(item: int, *, doubled: bool = False) -> list[dict[str, str]]:
    """DataWars2's rows for one item as its CSV gives them: every column, empty where the day has none.

    One row in each era of its columns, the three date stamps it uses, a day with no buy
    orders, and (``doubled``) a day answered twice, the way 16 Aug 2025 is for Ectoplasm.
    """
    base = item * 10
    same = lambda side, p, q: {f"{side}_price_max": p, f"{side}_price_min": p,  # noqa: E731
                               f"{side}_quantity_max": q, f"{side}_quantity_min": q}
    records = [
        _cells(count=1, date="2012-10-12T00:00:00.000Z", itemID=item, **same("buy", base, 62327),
               **same("sell", base + 35, 16441)),
        _cells(count=1, date="2012-10-13T00:00:00.000Z", itemID=item, **same("buy", 0, 0),
               **same("sell", base + 36, 16000)),
        _cells(count=5, date="2018-05-29T00:00:00.000Z", itemID=item, buy_price_max=base + 5, buy_price_min=base,
               buy_quantity_max=70000, buy_quantity_min=65000, sell_price_max=base + 40, sell_price_min=base + 33,
               sell_quantity_max=17000, sell_quantity_min=15000),
        _cells(count=40, date="2018-07-23T00:00:01.000Z", itemID=item, buy_value=564644486, sell_value=1593310042,
               **same("buy", base + 6, 71000), **same("sell", base + 41, 17100)),
        _cells(count=444, date="2019-03-21T00:00:00.000Z", itemID=item, buy_delisted=300185, buy_listed=442638,
               buy_sold=142968, buy_value=266698071, buy_price_max=1992, buy_price_min=1822,
               buy_quantity_max=303476, buy_quantity_min=229954, sell_delisted=917813, sell_listed=1099797,
               sell_sold=156820, sell_value=309743811, sell_price_max=2049, sell_price_min=1836,
               sell_quantity_max=1184456, sell_quantity_min=1082716),
        _cells(count=104, date="2019-07-13T00:00:01.000Z", itemID=item, type="day", buy_delisted=1949,
               buy_listed=165894, buy_sold=157666, buy_value=256223978, buy_price_avg=1620, buy_price_max=1700,
               buy_price_min=1606, buy_price_stdev=14.26, buy_quantity_avg=253799, buy_quantity_max=258391,
               buy_quantity_min=248102, buy_quantity_stdev=2675.82, sell_delisted=133190, sell_listed=211565,
               sell_sold=50024, sell_value=86665467, sell_price_avg=1739, sell_price_max=1787, sell_price_min=1613,
               sell_price_stdev=38.35, sell_quantity_avg=1489079, sell_quantity_max=1517061,
               sell_quantity_min=1473850, sell_quantity_stdev=8911.13),
        _cells(count=312, date="2026-09-27T00:00:00Z", itemID=item, buy_delisted=59778, buy_listed=88677,
               buy_sold=33568, buy_value=57623904, buy_price_avg=1708, buy_price_max=1836, buy_price_min=1695,
               buy_price_stdev=13.22081429245398, buy_quantity_avg=287889, buy_quantity_max=303983,
               buy_quantity_min=275886, buy_quantity_stdev=6584.190093511882, sell_delisted=823614,
               sell_listed=1413112, sell_sold=371263, sell_value=665770437, sell_price_avg=1802,
               sell_price_max=1838, sell_price_min=1697, sell_price_stdev=25.10975905897944,
               sell_quantity_avg=2211907, sell_quantity_max=2256413, sell_quantity_min=2168600,
               sell_quantity_stdev=6763.190580753821),
    ]
    if doubled:
        for count, stamp in ((74, "2025-08-16T00:00:00.000Z"), (281, "2025-08-16T00:00:01.000Z")):
            records.insert(-1, _cells(count=count, date=stamp, itemID=item, buy_sold=100 + count,
                                      sell_sold=200 + count, buy_price_avg=1500 + count, buy_price_max=1600,
                                      buy_price_min=1400, sell_price_avg=1650, sell_price_max=1700,
                                      sell_price_min=1600, buy_quantity_avg=1, buy_quantity_max=2,
                                      buy_quantity_min=1, sell_quantity_avg=3, sell_quantity_max=4,
                                      sell_quantity_min=3))
    return records


def dw2_csv(records_by_item: dict[int, list[dict[str, str]]]) -> str:
    """The CSV DataWars2 answers for these items, a day at a time the way its JSON orders them."""
    rows = [(r["date"][:10], item, r) for item, records in records_by_item.items() for r in records]
    rows.sort(key=lambda t: (t[0], t[1]))
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=DW2_HEADER, lineterminator="\n")
    writer.writeheader()
    for _, _, record in rows:
        writer.writerow(record)
    return out.getvalue()


def make_market_db(path: Path, items: tuple[int, ...] = ITEMS) -> Path:
    """A market.db of GW2EI's shape: the four tables, their (ItemId, RecordedAt) indexes, the rows above."""
    con = sqlite3.connect(path)
    for table, columns in TABLE_COLUMNS.items():
        con.execute(f"CREATE TABLE {table} ({', '.join(columns)}, PRIMARY KEY(ItemId, RecordedAt))")
        con.execute(f"CREATE INDEX IX_{table}_Item_Time ON {table}(ItemId, RecordedAt)")
    for kind, table in KIND_TABLE.items():
        columns = TABLE_COLUMNS[table]
        for item in items:
            for row in gw2ei_rows(kind, item):
                con.execute(f"INSERT INTO {table} VALUES ({', '.join('?' for _ in columns)})",
                            [row[c] for c in columns])
    con.commit()
    con.close()
    return path


def outside_the_tests() -> Path:
    """A store folder beside the tests' own folder, unique to this call and never made: the guard refuses it as it
    refuses his own store's path, and a test can see that nothing was made there.  His own state\\market\\history
    holds his price history since 30 September 2026: it is refused by its name alone and never looked at (block 38,
    section 1 - two tests asserted it did not exist, which held only until his run filled it)."""
    import os
    import uuid

    return Path(os.environ["COMPASS_PATHS_ONLY_UNDER"]).parent / f"outside-the-tests-{uuid.uuid4().hex[:12]}" / "history"


__all__ = ["ITEMS", "SUMMARY_COLUMNS", "RAW_COLUMNS", "TABLE_COLUMNS", "KIND_TABLE", "DW2_HEADER", "gw2ei_rows",
           "dw2_records", "dw2_csv", "make_market_db", "outside_the_tests"]
