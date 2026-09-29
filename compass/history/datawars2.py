"""DataWars2's daily history of every item since 12 October 2012, pulled once into the store.

DataWars2 (api.datawars2.ie, by Brendan Golden, "Silver") documents a key-less API whose
``/gw2/v2/history/csv?itemID=<id>[,<id>]`` gives every daily row of the items named.
Its columns grew over the years.  Measured on the saved answers for Glob of Ectoplasm and
Mystic Coin (the same dates on both; the CSV carries every column on every row, empty
where the day has none):

    from 2012-10-12  count, date, itemID, buy_price_min/max, buy_quantity_min/max,
                     sell_price_min/max, sell_quantity_min/max  (one reading a day; from
                     2018-05-29 many days rest on more, and min and max differ)
    from 2018-07-23  buy_value and sell_value
    from 2019-03-21  buy_sold, buy_listed, buy_delisted, sell_sold, sell_listed, sell_delisted
    from 2019-07-13  the day's averages and spreads: buy_price_avg, buy_price_stdev,
                     buy_quantity_avg, buy_quantity_stdev and the same for sell
                     ("type" = "day" on the rows of 2019-07-13 to 2021-05-15 only)

A line keeps every column the row filled, under its own name, as a number where it is
one; an empty cell is a column the day did not have and is not written.  The chart's
words are chosen by what the row holds (the report says why, era by era):

    "buy"      buy_price_avg where the day has an average, else buy_price_max
    "sell"     sell_price_avg, else sell_price_max
    "buy_qty"  buy_quantity_avg, else buy_quantity_max
    "sell_qty" sell_quantity_avg, else sell_quantity_max
    "sold"     sell_sold    (listings bought off the sell side that day)
    "bought"   buy_sold     (buy orders filled that day)

DataWars2 sometimes answers one day twice, stamped 00:00:00 and 00:00:01 (the check,
Finding 5).  A day is one line: the row read more often (its "count") is the line, and
the others ride on it under "twins", whole.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from .gw2ei import price
from .store import COMMON, TWINS, moment, richness

SOURCE = "datawars2"

#: The order the chart's words are looked for, first found wins.
CHOSEN = {
    "buy": ("buy_price_avg", "buy_price_max", "buy_price"),
    "sell": ("sell_price_avg", "sell_price_max", "sell_price"),
    "buy_qty": ("buy_quantity_avg", "buy_quantity_max", "buy_quantity"),
    "sell_qty": ("sell_quantity_avg", "sell_quantity_max", "sell_quantity"),
    "sold": ("sell_sold",),
    "bought": ("buy_sold",),
}


def value_of(text: Any) -> Any:
    """A CSV cell as the number it is, or the text where it is not one."""
    if not isinstance(text, str):
        return text
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def row_from_csv(record: Mapping[str, Any]) -> dict[str, Any]:
    """The cells the row filled, in the answer's column order; an empty cell is not a value."""
    return {str(name): value_of(cell) for name, cell in record.items()
            if name is not None and cell is not None and cell != ""}


def _first(row: Mapping[str, Any], names: Iterable[str]) -> Any:
    for name in names:
        if row.get(name) is not None:
            return row[name]
    return None


def line_from_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """One DataWars2 row as a line of the store."""
    clash = [name for name in row if name in COMMON or name == TWINS]
    if clash:
        raise ValueError(f"a DataWars2 column named like the store's own words: {clash}")
    line: dict[str, Any] = {"at": moment(str(row["date"]), day=True), "source": SOURCE}
    for word, names in CHOSEN.items():
        chosen = _first(row, names)
        line[word] = price(chosen) if word in ("buy", "sell") else chosen
    line.update(row)
    return line


def _readings(row: Mapping[str, Any]) -> tuple[float, int, str]:
    count = row.get("count")
    return (float(count) if isinstance(count, (int, float)) else -1.0, richness(row), str(row.get("date")))


def lines_from_rows(rows: Iterable[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """One item's rows as its lines, a day to a line.  (lines, twins set aside).

    The row a day was read from most often is the line (the higher "count"; then the
    one with more columns; then the later stamp); the day's other rows go under "twins".
    """
    by_day: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        by_day.setdefault(moment(str(row["date"]), day=True), []).append(row)
    lines: list[dict[str, Any]] = []
    twins = 0
    for day in sorted(by_day):
        rows_of_day = sorted(by_day[day], key=_readings, reverse=True)
        line = line_from_row(rows_of_day[0])
        if len(rows_of_day) > 1:
            line[TWINS] = [dict(other) for other in rows_of_day[1:]]
            twins += len(rows_of_day) - 1
        lines.append(line)
    return lines, twins


__all__ = ["SOURCE", "CHOSEN", "value_of", "row_from_csv", "line_from_row", "lines_from_rows"]
