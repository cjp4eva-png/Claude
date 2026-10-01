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

    python -m compass history pull-datawars2 --into <root> [--nas <folder>] [--items <ids> | --all]
                                             [--per-request 2] [--seconds-between 1.0]

A one-time load, never a daily pull (keep-it-internal).  The item list is the game's own:
every item of the newest prices snapshot Compass's recorder wrote, so no site is asked for
it.  Two items a request (the check's measured shape), one request a second at most, a
User-Agent that says what it is.  Every item is written the moment its answer is read, so
a stopped run - Ctrl+C, a closed window - continues at the next item when the same line is
run again.  An error or a timeout is asked again after 5, 30 and 120 seconds; five in a row
stop the run with a plain line, and nothing more is asked of the site.  An item the site
answers "not found" (HTTP 404) for is written down as having no rows, never counted as an
error: asked alone, it would otherwise stop the run on the same item every time.
"""

from __future__ import annotations

import csv
import gzip
import io
import socket
import time
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from ..words import counted
from .gw2ei import price
from .store import COMMON, TWINS, HistoryStore, _now, moment, richness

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


# ------------------------------------------------------------------ the pull --

BASE = "https://api.datawars2.ie"
HISTORY = "/gw2/v2/history/csv"
USER_AGENT = "GW2 Compass one-time history load (personal use)"
#: The waits after the first, second and third error in a row (the third wait again after a fourth).
BACKOFF = (5.0, 30.0, 120.0)
#: Errors in a row that stop the run.
STOP_AFTER = 5
#: The fastest the pull may ask: one request a second.
SLOWEST_GAP = 1.0
TIMEOUT = 60.0


class AnswerError(RuntimeError):
    """A request that did not give a readable answer: no connection, a timeout, a refusal, not CSV."""


@dataclass
class Answer:
    """What one request came back with."""

    status: int
    body: bytes
    #: The bytes that crossed the wire (the answer is sent packed).
    wire: int
    seconds: float


def fetch(url: str, *, timeout: float = TIMEOUT, user_agent: str = USER_AGENT) -> Answer:
    """One GET, its packed size measured, the body unpacked."""
    request = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": "text/csv",
                                                   "Accept-Encoding": "gzip"})
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            status = response.status
            encoding = (response.headers.get("Content-Encoding") or "").lower()
    except urllib.error.HTTPError as exc:
        raw, status = exc.read() or b"", exc.code
        encoding = ((exc.headers.get("Content-Encoding") if exc.headers else "") or "").lower()
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
        raise AnswerError(f"{type(exc).__name__}: {exc}") from exc
    try:
        body = gzip.decompress(raw) if encoding == "gzip" else raw
    except (OSError, EOFError, zlib.error) as exc:
        raise AnswerError(f"the answer did not unpack: {exc}") from exc
    return Answer(status, body, len(raw), time.monotonic() - started)


def rows_by_item(body: bytes) -> dict[int, list[dict[str, Any]]]:
    """The CSV answer's rows, by item.  An empty answer is no rows; anything but CSV is an error."""
    text = body.decode("utf-8-sig", errors="replace")
    if not text.strip():
        return {}
    reader = csv.DictReader(io.StringIO(text))
    names = reader.fieldnames or []
    if "date" not in names or "itemID" not in names:
        raise AnswerError(f"the answer is not the history CSV (it begins {text[:80]!r})")
    found: dict[int, list[dict[str, Any]]] = {}
    for record in reader:
        row = row_from_csv(record)
        if "date" not in row or "itemID" not in row:
            continue
        found.setdefault(int(row["itemID"]), []).append(row)
    return found


def item_list(prices_dir: str | Path) -> tuple[list[int], str]:
    """Every item of the newest whole prices snapshot Compass's recorder wrote, and its name."""
    from ..archive import iter_snapshot, newest_whole

    newest, _ = newest_whole(Path(prices_dir))
    if newest is None:
        raise FileNotFoundError(f"there is no whole prices snapshot under {prices_dir}")
    _, rows, _ = iter_snapshot(newest)
    items = sorted({int(row["id"]) for row in rows if row.get("id") is not None})
    return items, f"{newest.parent.name}/{newest.name}"


@dataclass
class Pulled:
    """What one run of the pull did."""

    items_total: int = 0
    items_done: int = 0
    already: int = 0
    requests: int = 0
    errors: int = 0
    wire_bytes: int = 0
    body_bytes: int = 0
    seconds: float = 0.0
    stopped: str = ""
    #: The items with no rows asked once more at the end of the run, and those still empty then.
    asked_again: int = 0
    still_empty: int = 0


#: How many times an item with no rows has been asked (kept on its manifest entry).
ASKED = "asked"


def pull_datawars2(store: HistoryStore, items: Iterable[int], *, per_request: int = 2,
                   seconds_between: float = SLOWEST_GAP, get: Callable[[str], Answer] = fetch,
                   sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                   say: Callable[[str], None] = print, base: str = BASE, every: int = 100,
                   note: Callable[[str], None] | None = None) -> Pulled:
    """DataWars2's daily rows for these items into the store, resumable; see the module's words.

    At the end of a run that reached the end of its list - never a stopped one - every item
    of the list written down with no rows and asked only once so far is asked once more,
    alone, a second apart as always (history 1b, section 3: a 404 was final, and a site
    answering 404 for a while would have left items empty for good).  That is this run's
    empty items and those of an earlier run that was stopped before its end; an item still
    empty is named, and is not asked a third time.

    ``say`` gets the lines for the screen and the log (a progress line every ``every`` items);
    ``note`` a line for the log alone after every answer: the items, their rows, the bytes.
    Every answer is counted in the run's requests and bytes, a 404 as much as a 200.
    """
    if seconds_between < SLOWEST_GAP:
        raise ValueError(f"the pull never asks faster than one request a second (asked: {seconds_between:g} s)")
    if per_request < 1:
        raise ValueError("at least one item a request")
    wanted = [int(i) for i in items]
    pending = [i for i in wanted if not store.done("daily", i, SOURCE)]
    said = Pulled(items_total=len(wanted), already=len(wanted) - len(pending))
    before = store.manifest.run(SOURCE)
    say(f"DataWars2 pull: {counted(len(wanted), 'item')} on the list, {said.already:,} already pulled, "
        f"{len(pending):,} to go; {per_request} a request, a request at most every {seconds_between:g} s")
    started = clock()
    last_answer: float | None = None
    in_a_row = 0
    #: Items a 404 split out of their pair, asked alone from then on.
    alone: set[int] = set()

    def record(stopped: str = "") -> None:
        spent = clock() - started
        store.manifest.set_run(SOURCE, {
            "items_total": len(wanted), "items_done": said.already + said.items_done,
            "requests": int(before.get("requests") or 0) + said.requests,
            "wire_bytes": int(before.get("wire_bytes") or 0) + said.wire_bytes,
            "body_bytes": int(before.get("body_bytes") or 0) + said.body_bytes,
            "errors": int(before.get("errors") or 0) + said.errors,
            "seconds": round(float(before.get("seconds") or 0.0) + spent, 1),
            "seconds_per_item": round(spent / said.items_done, 3) if said.items_done
            else before.get("seconds_per_item"),
            "asked_again": said.asked_again, "still_empty": said.still_empty,
            "per_request": per_request, "seconds_between": seconds_between, "at": _now(), "stopped": stopped})

    def ask_through(queue: list[int], size: int, *, again: bool) -> None:
        """Every item of the queue asked, ``size`` a request, a second apart; stops on five errors in a row."""
        nonlocal last_answer, in_a_row
        position = 0
        while position < len(queue):
            batch = queue[position:position + size]
            if any(item in alone for item in batch):
                batch = batch[:1]
            if last_answer is not None:
                gap = seconds_between - (clock() - last_answer)
                if gap > 0:
                    sleep(gap)
            url = f"{base}{HISTORY}?itemID={','.join(str(i) for i in batch)}"
            try:
                answer = get(url)
                last_answer = clock()
                said.requests += 1
                said.wire_bytes += answer.wire
                said.body_bytes += len(answer.body)
                if note is not None:
                    note(f"DataWars2 pull: the answer for {', '.join(map(str, batch))}: HTTP {answer.status}, "
                         f"{answer.wire:,} bytes over the wire, {len(answer.body):,} unpacked, {answer.seconds:.2f} s")
                grouped: dict[int, list[dict[str, Any]]] = {}
                if answer.status == 404 and len(batch) > 1:
                    alone.update(batch)
                    say(f"DataWars2 pull: HTTP 404 for {', '.join(map(str, batch))}; asking each of them alone")
                    continue
                if answer.status == 404:
                    if not again:
                        say(f"DataWars2 pull: item {batch[0]} is not on DataWars2 (HTTP 404); written down as no "
                            f"rows")
                elif answer.status != 200:
                    raise AnswerError(f"HTTP {answer.status}")
                else:
                    grouped = rows_by_item(answer.body)
                    strangers = sorted(set(grouped) - set(batch))
                    if strangers:
                        raise AnswerError(f"the answer holds items that were not asked for: {strangers[:5]}")
            except AnswerError as exc:
                last_answer = clock()
                in_a_row += 1
                said.errors += 1
                say(f"DataWars2 pull: the request for {', '.join(map(str, batch))} failed: {exc} "
                    f"({counted(in_a_row, 'error')} in a row)")
                if in_a_row >= STOP_AFTER:
                    said.stopped = (f"stopped after {STOP_AFTER} errors in a row (the last: {exc}); nothing more "
                                    f"was asked of DataWars2. Run the same line again later to continue.")
                    say(f"DataWars2 pull: {said.stopped}")
                    return
                wait = BACKOFF[min(in_a_row, len(BACKOFF)) - 1]
                say(f"DataWars2 pull: waiting {wait:g} s before asking again")
                sleep(wait)
                continue
            in_a_row = 0
            for item in batch:
                rows = grouped.get(item, [])
                lines, _ = lines_from_rows(rows)
                store.write("daily", item, SOURCE, lines, rows=len(rows),
                            extra=None if rows else {ASKED: 2 if again else 1})
                days = f", {lines[0]['at']} to {lines[-1]['at']}" if lines else ""
                if note is not None:
                    note(f"DataWars2 pull: item {item} written, {counted(len(rows), 'row')}{days}")
                if again:
                    if rows:
                        say(f"DataWars2 pull: item {item} answered when asked again: {counted(len(rows), 'row')}"
                            f"{days}.")
                    else:
                        said.still_empty += 1
                        say(f"DataWars2 had nothing for item {item} (asked twice).")
                    continue
                said.items_done += 1
                done = said.already + said.items_done
                if done % every == 0 or done == len(wanted):
                    spent = clock() - started
                    pace = spent / said.items_done
                    left = (len(wanted) - done) * pace
                    say(f"DataWars2 pull: {done:,} of {len(wanted):,} items done, {pace:.2f} s an item"
                        + (f", about {left / 3600:.1f} hours left" if done < len(wanted) else "")
                        + f"; {said.wire_bytes / 1e6:,.1f} MB over the wire in this run")
            position += len(batch)
            record()

    try:
        ask_through(pending, per_request, again=False)
        if not said.stopped:
            empty = [item for item in wanted if _asked_once_and_empty(store, item)]
            if empty:
                said.asked_again = len(empty)
                say(f"DataWars2 pull: {counted(len(empty), 'item')} came back with no rows; each is asked once "
                    f"more, alone")
                ask_through(empty, 1, again=True)
    finally:
        said.seconds = round(clock() - started, 1)
        record(said.stopped)
        store.checkpoint()
    if not said.stopped:
        again = (f"; {counted(said.asked_again, 'item')} with no rows asked again, {said.still_empty:,} of them "
                 f"still empty" if said.asked_again else "; no item needed asking again")
        say(f"DataWars2 pull: done - {counted(said.items_done, 'item')} pulled in {said.seconds:,.0f} s, "
            f"{counted(said.requests, 'request')}, {said.wire_bytes / 1e6:,.1f} MB over the wire "
            f"({said.body_bytes / 1e6:,.1f} MB unpacked){again}")
        # After the done line, status's own lines for a file set aside, with the line to run (block 38, section 3;
        # his 59): the moment it was set aside can be hours up the screen of a pull of eight.  Nothing when nothing is.
        from .status import not_whole_lines

        for line in not_whole_lines(store):
            say(line)
    return said


def _asked_once_and_empty(store: HistoryStore, item: int) -> bool:
    """An item written down with no rows and asked only once (History 1's entries say nothing: once)."""
    said = store.manifest.source(item, "daily", SOURCE)
    return said is not None and int(said.get("rows", -1)) == 0 and int(said.get(ASKED) or 1) < 2


__all__ = ["SOURCE", "CHOSEN", "value_of", "row_from_csv", "line_from_row", "lines_from_rows", "BASE", "HISTORY",
           "USER_AGENT", "BACKOFF", "STOP_AFTER", "Answer", "AnswerError", "fetch", "rows_by_item", "item_list",
           "Pulled", "pull_datawars2"]
