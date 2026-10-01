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

    python -m compass history import-gw2ei --db <market.db> --into <root> [--nas <folder>]
                                           [--kinds daily,hourly,minute,raw] [--items <ids>]

The database is opened read only and immutable: no lock is taken and nothing is ever
written beside it.  That is only right while nothing else changes the file, so the
import refuses while a GW2EI program runs or a -wal file lies beside the database.
Each table is read item by item through its (ItemId, RecordedAt) index.
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping

from ..words import counted
from .store import COMMON, KINDS, HistoryStore, _now, moment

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


# ------------------------------------------------------------------ the read --

#: GW2EI's programs - the app, its market worker, its assistant, its MCP bridge, its
#: drive sync - all start with this (GW2EI.App.exe, GW2EI.MarketWorker.exe, ...).
PROGRAM_PREFIX = "gw2ei"
#: Beside a database whose last session did not end cleanly, part of its data is in
#: one of these, not in the file itself: an immutable read would miss it.
UNFINISHED = ("-wal", "-journal")


class Refused(RuntimeError):
    """The import will not read the database as it stands; the sentence says why and what to do."""


def running_programs() -> list[str]:
    """The names of the programs running now whose name starts with GW2EI (Windows only)."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)            # TH32CS_SNAPPROCESS
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        raise OSError(ctypes.get_last_error(), "could not list the running programs")
    found: list[str] = []
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(Entry)
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            if entry.szExeFile.lower().startswith(PROGRAM_PREFIX):
                found.append(entry.szExeFile)
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return sorted(set(found))


def beside(db: Path) -> dict[str, tuple[int, int]]:
    """The database's folder: every name with its size and write time (ns)."""
    found: dict[str, tuple[int, int]] = {}
    for entry in os.scandir(db.parent):
        stat = entry.stat()
        found[entry.name] = (stat.st_size, stat.st_mtime_ns)
    return found


def refusal(db: Path, *, running: Callable[[], list[str]] = running_programs) -> str:
    """Why the database cannot be read now, or "" when it can."""
    if not db.is_file():
        return f"there is no database at {db}"
    names = running()
    if names:
        return (f"GW2EI is running ({', '.join(names)}): close it first. The import reads market.db as a file "
                f"nothing changes, and a running GW2EI changes it.")
    for suffix in UNFINISHED:
        left = db.with_name(db.name + suffix)
        if left.exists():
            return (f"{left.name} lies beside the database: GW2EI's last session did not end cleanly and part of "
                    f"its data is still in that file. Open GW2EI once and close it so it folds that in, then run "
                    f"this again.")
    return ""


def open_read_only(db: Path) -> sqlite3.Connection:
    """market.db as a file nothing changes: read only, no lock taken, nothing written beside it."""
    connection = sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    connection.execute("PRAGMA cache_size=-1048576")               # a 1 GB page cache: pages shared by items
    return connection


def item_ids(connection: sqlite3.Connection, table: str) -> Iterator[int]:
    """Every item the table holds, in order, each found through the (ItemId, RecordedAt) index."""
    last = -(2 ** 62)
    while True:
        (found,) = connection.execute(f"SELECT MIN(ItemId) FROM {table} WHERE ItemId > ?", (last,)).fetchone()
        if found is None:
            return
        yield int(found)
        last = found


@dataclass
class Imported:
    """What one table's import did."""

    kind: str
    items: int = 0
    skipped: int = 0
    rows: int = 0
    lines: int = 0
    seconds: float = 0.0
    bytes: int = 0
    at: str = ""


def import_gw2ei(db: str | os.PathLike[str], store: HistoryStore, *, kinds: Iterable[str] = KINDS,
                 items: Iterable[int] | None = None, say: Callable[[str], None] = print,
                 running: Callable[[], list[str]] = running_programs, clock: Callable[[], float] = time.monotonic,
                 every: int = 500) -> dict[str, Imported]:
    """GW2EI's tables into the store, item by item through their index; resumable.

    An item whose manifest shows the table's own row count for it is skipped.  A line of
    progress every ``every`` items; the folder beside the database listed before and after,
    and said if anything in it changed.
    """
    db = Path(db)
    why = refusal(db, running=running)
    if why:
        raise Refused(why)
    wanted = set(kinds)
    kinds = [kind for kind in KINDS if kind in wanted]
    asked = [int(i) for i in items] if items is not None else None
    folder_before = beside(db)
    done: dict[str, Imported] = {}
    connection = open_read_only(db)
    try:
        for kind in kinds:
            table = TABLES[kind]
            said = Imported(kind)
            started = clock()
            ids = asked if asked is not None else list(item_ids(connection, table))
            say(f"GW2EI import, {kind}: {counted(len(ids), 'item')} in {table}")
            for n, item in enumerate(ids, 1):
                (count,) = connection.execute(f"SELECT COUNT(*) FROM {table} WHERE ItemId=?", (item,)).fetchone()
                if store.done(kind, item, SOURCE, rows=count):
                    said.skipped += 1
                else:
                    cursor = connection.execute(f"SELECT * FROM {table} WHERE ItemId=? ORDER BY RecordedAt",
                                                (item,))
                    columns = [d[0] for d in cursor.description]
                    lines = [line_from_row(kind, dict(zip(columns, row))) for row in cursor]
                    written = store.write(kind, item, SOURCE, lines, rows=count)
                    said.items += 1
                    said.rows += count
                    said.lines += written.lines
                    said.bytes += int((store.manifest.entry(item, kind) or {}).get("bytes") or 0)
                if n % every == 0 or n == len(ids):
                    spent = clock() - started
                    left = spent / n * (len(ids) - n)
                    say(f"GW2EI import, {kind}: {n:,} of {len(ids):,} items ({said.skipped:,} already there), "
                        f"{counted(said.rows, 'row')} read, {spent:,.0f} s so far"
                        + (f", about {_minutes(left)} left" if n < len(ids) else ""))
            said.seconds = round(clock() - started, 1)
            said.at = _now()
            done[kind] = said
            runs = store.manifest.run(SOURCE)
            runs[kind] = asdict(said)
            store.manifest.set_run(SOURCE, runs)
            store.checkpoint()
            say(f"GW2EI import, {kind}: done in {said.seconds:,.0f} s - {counted(said.items, 'item')} written, "
                f"{said.skipped:,} already there, {counted(said.rows, 'row')}, {said.bytes / 1e6:,.1f} MB")
    finally:
        connection.close()
    # After the last done line, status's own lines for a file set aside, with the line to run (block 38, section 3;
    # his 59).  Nothing when nothing is.
    from .status import not_whole_lines

    for line in not_whole_lines(store):
        say(line)
    if store.nas is not None:
        caught = store.catch_up_the_nas()
        waiting = store.waiting_for_the_nas()
        say(f"The NAS copy at {store.nas.root}: " + (f"{counted(caught, 'file')} caught up; " if caught else "")
            + ("it holds every file of the store" if not waiting else f"{counted(waiting, 'file')} not there yet"
               + (f" ({store.nas.down})" if store.nas.down else "")))
        # Each already in the tool's log, written the moment it happened: the screen gets it once
        # too (history 1c: a refusal was said twice).
        for sentence in store.nas.refused + store.nas.failed:
            print(f"  {sentence}", flush=True)
    folder_after = beside(db)
    if folder_after == folder_before:
        say(f"Beside market.db: the same {counted(len(folder_after), 'file')} before and after, sizes and times "
            f"unchanged.")
    else:
        changed = sorted(name for name in set(folder_before) | set(folder_after)
                         if folder_before.get(name) != folder_after.get(name))
        say(f"PROBLEM: beside market.db, {', '.join(changed)} changed while the import read it.")
    return done


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:,.0f} min" if seconds >= 90 else f"{seconds:,.0f} s"


__all__ = ["SOURCE", "TABLES", "line_from_row", "price", "import_gw2ei", "Imported", "Refused", "refusal",
           "running_programs", "open_read_only", "item_ids", "beside"]
