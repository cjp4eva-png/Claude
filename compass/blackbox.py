"""Reading GW2 Black Box's drop archive.

Black Box is the recorder on the computer he plays on: it listens to ArenaNet's
drop feed and writes every item, coin and currency that moved, with the
character, the map, the time and what it came out of.  Compass never records a
drop of its own and never writes to that archive - it reads it, and only ever
read-only.

**Read-only, always.** The connection is opened ``mode=ro``, which cannot write
even a journal beside the file, and the archive is never copied and never
locked.  Black Box's own merge writes that file every few hours while Compass
is reading it; a reader that took a lock would be a reader that stopped the
recorder.

**Which copy - both of them.** ``drops.archive_path`` is the combined archive
Black Box publishes to the NAS: every computer's rows, a few hours behind.
``drops.live_archive_path`` is the file Black Box is writing on THIS computer
right now, and where it exists this PC's own rows come from it as they land,
while everything other computers recorded still comes from the combined copy.
The two are joined on the events' own ``dedup_key``, so a row that is in both
is one row (block 10, section 9).

His words on 19 September, after the switch was set by hand: "the drops window
is still like 10 to 15 seconds behind the actual drops if not more".  It was
reading a file nobody re-read for a minute, on a page with no timer at all.

With the NAS not answering, the live file alone is the feed and the tab says
so.  With no live file, nothing changes: the combined copy is the whole feed,
as it always was.

**What a move is.** Black Box classes some events itself, in ``event_class``: an
infusion taken out of one character's gear and put into another's left his bags
and came back, and it is not a drop however it looks in the feed.  A row classed
as a move is never returned as a drop by anything here.
"""

from __future__ import annotations

import datetime as _dt
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

from . import nas

#: Where the combined archive is published.  A default in the code, overridden
#: by ``drops.archive_path`` when Compass runs where he plays.
DEFAULT_ARCHIVE = r"\\192.168.1.88\NAZ\GW2BlackBox-rebuild\archives\DEDICATED-PC\archive.db"

#: How often the page asks for rows newer than the newest it holds, while it is
#: showing and the source is live.  Three seconds is the target he set; two is
#: the ask, and one small indexed query is what it costs.
LIVE_EVERY_SECONDS = 2.0

#: The schema this code was written against, read from the archive's own
#: ``schema_version`` table.  A different number is not refused - the tables
#: this reads may be untouched - but it is said out loud.
KNOWN_SCHEMA = 1

#: How often the window's reader looks again.  Black Box's backup publishes the
#: combined archive every two hours, so ten minutes is far more often than the
#: file can change; it costs one small query.
EVERY_MINUTES = 10.0

#: What Black Box calls a row it has classed itself.
MOVE, DROP = "move", "drop"

#: The kinds a row can be on the Drops tab.
KIND_DROP = "drop"
KIND_SALE = "sale"
KIND_PURCHASE = "purchase"
KIND_COIN = "coin"
KIND_CURRENCY = "currency"
KIND_SPENT = "spent"
KIND_MOVE = "move"
KIND_USED = "used"

#: Coin's own currency id in the game's data.
COIN_ID = 1


@dataclass(frozen=True, slots=True)
class Event:
    """One row of the archive, with the names already looked up.  Slotted: a day of
    150,000 rows keeps two of these each (block 29, section 2)."""

    id: int
    dedup_key: str
    occurred_at: str
    machine: str = ""
    character: str = ""
    entity_kind: str = "item"          # item | currency
    entity_id: int | None = None
    quantity: int = 0
    map_id: int | None = None
    map_name: str = ""
    name: str = ""
    rarity: str = ""
    icon_url: str = ""
    tradable: bool | None = None
    unit_price_copper: int | None = None
    price_basis: str = ""
    source_entity_id: int | None = None
    source_name: str = ""
    activity: str = ""
    #: What Black Box classed it as, when it classed it: "move" or "drop".
    classed: str = ""
    class_reason: str = ""
    #: "compass" for a row of Compass's own drop record (block 17), "" for
    #: Black Box's archive.
    source: str = ""
    #: The account's magic find at the moment of the drop, as DRF said it: the
    #: archive's own field, and the record's (block 17, section 8).  Shown, and
    #: never used as the explanation of anything.  None when nothing recorded it.
    magic_find: int | None = None
    #: Beside the unit, from the one pricing of a drop (droprecord.drop_price;
    #: block 24, section 1): what sellers ask for one, on a row no buyer is
    #: waiting for, and what the vendor pays for one where it buys it.  A row of
    #: Black Box's goes through the same pricing on its way to the Drops tab
    #: (droprecord.archive_priced; block 25, section 2): it carries what the vendor
    #: pays, never what sellers ask.
    sell_copper: int | None = None
    vendor_copper: int | None = None

    @property
    def is_move(self) -> bool:
        return self.classed == MOVE

    @property
    def gained(self) -> bool:
        return self.quantity > 0

    @property
    def is_coin(self) -> bool:
        return self.entity_kind == "currency" and self.entity_id == COIN_ID

    @property
    def worth(self) -> int | None:
        """What the row is worth - one item's price times how many came - or None
        when nothing priced it.

        Never nought for unknown: a thing nobody could price is not a thing
        worth nothing.
        """
        if self.unit_price_copper is None:
            return None
        return int(self.unit_price_copper) * abs(int(self.quantity))

    def at(self) -> _dt.datetime | None:
        try:
            return _dt.datetime.fromisoformat(str(self.occurred_at).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None

    def local_time(self) -> str:
        """"23:15:29": to the second, on his clock (block 16, section 2)."""
        from gw2api.clock import drop_clock

        return drop_clock(self.occurred_at) or "?"

    def full_time(self) -> str:
        """The time's hover: the whole stamp with its fraction, his clock and UTC."""
        from gw2api.clock import full_stamp

        return full_stamp(self.occurred_at)

    def local_day(self) -> str:
        from gw2api.clock import local_day

        found = self.at()
        return local_day(found) if found is not None else ""


#: Everything a feed row needs, in one query.  The joins are by id against the
#: archive's own name tables, so nothing here invents a name for anything.
_SELECT = """
SELECT e.id, e.dedup_key, e.occurred_at, e.machine, e.character, e.entity_kind, e.entity_id,
       e.quantity, e.map_id, e.activity, e.unit_price_copper, e.price_basis, e.source_entity_id,
       e.magic_find,
       i.name AS item_name, i.rarity AS item_rarity, i.icon_url AS item_icon, i.tradable,
       c.name AS currency_name, c.icon_url AS currency_icon,
       s.name AS source_name, m.name AS map_name,
       k.class AS classed, k.reason AS class_reason
FROM events e
LEFT JOIN items i ON i.id = e.entity_id AND e.entity_kind = 'item'
LEFT JOIN currencies c ON c.id = e.entity_id AND e.entity_kind = 'currency'
LEFT JOIN items s ON s.id = e.source_entity_id
LEFT JOIN maps m ON m.id = e.map_id
LEFT JOIN event_class k ON k.dedup_key = e.dedup_key
"""


def _event(row: sqlite3.Row) -> Event:
    kind = str(row["entity_kind"] or "item")
    return Event(
        id=int(row["id"]), dedup_key=str(row["dedup_key"] or ""),
        occurred_at=str(row["occurred_at"] or ""), machine=str(row["machine"] or ""),
        character=str(row["character"] or ""), entity_kind=kind,
        entity_id=row["entity_id"], quantity=int(row["quantity"] or 0),
        map_id=row["map_id"], map_name=str(row["map_name"] or ""),
        name=str((row["item_name"] if kind == "item" else row["currency_name"]) or ""),
        rarity=str(row["item_rarity"] or "") if kind == "item" else "",
        icon_url=str((row["item_icon"] if kind == "item" else row["currency_icon"]) or ""),
        tradable=None if row["tradable"] is None else bool(row["tradable"]),
        unit_price_copper=row["unit_price_copper"], price_basis=str(row["price_basis"] or ""),
        source_entity_id=row["source_entity_id"], source_name=str(row["source_name"] or ""),
        activity=str(row["activity"] or ""),
        classed=str(row["classed"] or ""), class_reason=str(row["class_reason"] or ""),
        magic_find=int(row["magic_find"]) if row["magic_find"] is not None else None)


class Archive:
    """Black Box's archive, opened read-only and never written to."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(str(path or DEFAULT_ARCHIVE))

    @property
    def present(self) -> bool:
        """Whether the file is there to read.  A NAS that does not answer is not
        waited for twice: the first look costs five seconds at most, and the next
        five minutes of looks cost nothing."""
        try:
            return nas.exists(self.path)
        except OSError:                              # a NAS that is not answering
            return False

    @property
    def unreachable(self) -> str:
        """"the NAS is not answering since 10:12; last read at 10:02", or ""."""
        return nas.words(self.path)

    def uri(self) -> str:
        """The read-only URI for this path, network share included.

        ``Path.as_uri`` writes a share as ``file://192.168.1.88/NAZ/...`` and
        SQLite refuses that: it reads the machine name as a URI authority, which
        it does not allow.  A share is spelled with four slashes instead.
        """
        said = str(self.path)
        if said.startswith("\\\\") or said.startswith("//"):
            return "file:////" + said.lstrip("\\/").replace("\\", "/") + "?mode=ro"
        return self.path.resolve().as_uri() + "?mode=ro"

    def open(self) -> sqlite3.Connection:
        """A read-only connection.  Nothing can write through it, not even a journal.

        ``mode=ro`` and nothing else: ``immutable`` would tell SQLite the file
        never changes, and this one is republished every couple of hours.
        """
        nas.look(self.path)                          # at most five seconds, once in five minutes
        conn = sqlite3.connect(self.uri(), uri=True, timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def reading(self) -> Iterator[sqlite3.Connection]:
        """One read: open, ask, close.  Nothing is held between requests.

        ``with sqlite3.connect(...)`` does not close the connection - it only ends a
        transaction - so every read used to leave the file open until the garbage
        collector came by.  After one Drops read on 16 September a replace of the
        archive was refused with [WinError 32] until the window closed, which is
        the shape of Black Box's combine failing while a window is open.
        """
        conn = self.open()
        try:
            yield conn
        finally:
            conn.close()

    # -- what it holds -------------------------------------------------------

    def schema_version(self) -> int | None:
        with self.reading() as conn:
            try:
                row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
            except sqlite3.Error:
                return None
        return None if row is None or row[0] is None else int(row[0])

    def table_counts(self) -> dict[str, int]:
        """How many rows each table Compass depends on holds."""
        found: dict[str, int] = {}
        with self.reading() as conn:
            for table in ("events", "event_class", "items", "maps", "currencies", "sources"):
                try:
                    found[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                except sqlite3.Error:
                    continue
            try:
                for row in conn.execute("SELECT class, COUNT(*) n FROM event_class GROUP BY class"):
                    found[f"classed_{row['class']}"] = int(row["n"])
            except sqlite3.Error:
                pass
        return found

    def item_types(self, item_ids: Iterable[int]) -> dict[int, str]:
        """What the archive calls each of these things: Container, Trophy, and so on."""
        wanted = sorted({int(i) for i in item_ids if i is not None})
        if not wanted:
            return {}
        found: dict[int, str] = {}
        with self.reading() as conn:
            for start in range(0, len(wanted), 500):
                some = wanted[start:start + 500]
                marks = ",".join("?" * len(some))
                for row in conn.execute(
                        f"SELECT id, item_type FROM items WHERE id IN ({marks})", some):
                    found[int(row["id"])] = str(row["item_type"] or "")
        return found

    def item_events(self, item_ids: Iterable[int]) -> list[Event]:
        """Every arrival and every going of these items, oldest first, moves
        included (the caller decides what a move means).  One query per 500
        ids: the gem store's "yours?" asks once per screen build (block 16,
        section 1), never once per row."""
        wanted = sorted({int(i) for i in item_ids if i is not None})
        if not wanted:
            return []
        found: list[Event] = []
        with self.reading() as conn:
            for start in range(0, len(wanted), 500):
                some = wanted[start:start + 500]
                marks = ",".join("?" * len(some))
                sql = (_SELECT + f" WHERE e.entity_kind = 'item' AND e.entity_id IN ({marks})"
                       " ORDER BY e.occurred_at, e.id")
                found += [_event(row) for row in conn.execute(sql, some)]
        return sorted(found, key=lambda e: (e.occurred_at, e.id))

    def currency_events(self, currency_ids: Iterable[int]) -> list[Event]:
        """Every row of these wallet currencies, oldest first, moves included - the Karma
        a Karmic Retribution gives when he double-clicks it, for the diminishing-returns
        study (block DR1, section 2).  One query per 500 ids, as ``item_events``."""
        wanted = sorted({int(i) for i in currency_ids if i is not None})
        if not wanted:
            return []
        found: list[Event] = []
        with self.reading() as conn:
            for start in range(0, len(wanted), 500):
                some = wanted[start:start + 500]
                marks = ",".join("?" * len(some))
                sql = (_SELECT + f" WHERE e.entity_kind = 'currency' AND e.entity_id IN ({marks})"
                       " ORDER BY e.occurred_at, e.id")
                found += [_event(row) for row in conn.execute(sql, some)]
        return sorted(found, key=lambda e: (e.occurred_at, e.id))

    def newest(self) -> Event | None:
        with self.reading() as conn:
            row = conn.execute(_SELECT + " ORDER BY e.occurred_at DESC, e.id DESC LIMIT 1").fetchone()
        return _event(row) if row is not None else None

    def first_day(self) -> str:
        """The day the archive begins, for the empty state on the Item screen."""
        with self.reading() as conn:
            row = conn.execute("SELECT MIN(occurred_at) FROM events").fetchone()
        return str(row[0])[:10] if row and row[0] else ""

    # -- the feed ------------------------------------------------------------

    def feed(self, *, day: str = "", since_id: int = 0, since_at: str = "",
             limit: int = 500) -> list[Event]:
        """The rows of one local day, newest first.

        A local day, not a UTC one: what he means by "today" is his own clock,
        and the archive stamps in UTC.  The window is worked out here and the
        query is given plain bounds, so the index does the work.

        ``since_at`` is the cursor the window's own poll uses: a time, not an
        id, because two archives read as one have ids of their own and only the
        clock means the same thing in both (block 10, section 9).
        """
        where: list[str] = []
        args: list[Any] = []
        if day:
            start, end = _day_bounds(day)
            where.append("e.occurred_at >= ? AND e.occurred_at < ?")
            args += [start, end]
        if since_id:
            where.append("e.id > ?")
            args.append(since_id)
        if since_at:
            where.append("e.occurred_at >= ?")
            args.append(str(since_at))
        sql = _SELECT + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY e.occurred_at DESC, e.id DESC LIMIT ?"
        args.append(int(limit))
        with self.reading() as conn:
            return [_event(row) for row in conn.execute(sql, args)]

    def of_the_second(self, stamp: str) -> list[Event]:
        """Every row recorded in the second ``stamp`` falls in, oldest first: one
        message, for judging a row the day's read does not hold (block 23, 4)."""
        start = str(stamp)[:19]
        try:
            end = (_dt.datetime.fromisoformat(start) + _dt.timedelta(seconds=1)).isoformat()[:19]
        except ValueError:
            return []
        sql = _SELECT + " WHERE e.occurred_at >= ? AND e.occurred_at < ? ORDER BY e.occurred_at, e.id LIMIT 500"
        with self.reading() as conn:
            return [_event(row) for row in conn.execute(sql, (start, end))]

    def history_for(self, item_id: int, *, limit: int = 200) -> list[Event]:
        """Every time this item arrived, newest first.  Moves are left out."""
        sql = (_SELECT + " WHERE e.entity_kind = 'item' AND e.entity_id = ? AND e.quantity > 0"
               " ORDER BY e.occurred_at DESC, e.id DESC LIMIT ?")
        with self.reading() as conn:
            rows = [_event(row) for row in conn.execute(sql, (int(item_id), int(limit)))]
        return [row for row in rows if not row.is_move]

    def count(self, day: str = "") -> int:
        """How many rows one local day holds.  The feed is capped; this is not."""
        sql = "SELECT COUNT(*) FROM events"
        args: list[Any] = []
        if day:
            start, end = _day_bounds(day)
            sql += " WHERE occurred_at >= ? AND occurred_at < ?"
            args += [start, end]
        with self.reading() as conn:
            return int(conn.execute(sql, args).fetchone()[0])

    def keys_on(self, day: str = "") -> set[str]:
        """The dedup keys of one local day, for counting two copies without doubles."""
        sql = "SELECT dedup_key, id FROM events"
        args: list[Any] = []
        if day:
            start, end = _day_bounds(day)
            sql += " WHERE occurred_at >= ? AND occurred_at < ?"
            args += [start, end]
        with self.reading() as conn:
            return {str(row["dedup_key"] or f"id:{row['id']}") for row in conn.execute(sql, args)}

    def days(self, *, limit: int = 14) -> list[tuple[str, int]]:
        """The days with rows in them, newest first, and how many each holds."""
        sql = ("SELECT substr(occurred_at, 1, 10) AS d, COUNT(*) AS n FROM events "
               "GROUP BY d ORDER BY d DESC LIMIT ?")
        with self.reading() as conn:
            return [(str(row["d"]), int(row["n"])) for row in conn.execute(sql, (int(limit),))]


class Both:
    """Black Box's live file on this PC and the combined copy, read as one archive.

    The same questions an :class:`Archive` answers, asked of both and joined on
    the events' own ``dedup_key``: a row the live file and the combined copy
    both hold is one row, and the live one wins because it is this PC's own.

    The live file is asked first and always: it is a local file and a read of it
    costs nothing.  The combined copy is on the NAS behind a five-second
    timeout, and when it does not answer the live rows are still the feed -
    ``unreachable`` says so in the same sentence every screen uses.
    """

    def __init__(self, live: "Archive", combined: "Archive") -> None:
        self.live = live
        self.combined = combined

    # -- what a caller asks of any archive ----------------------------------

    @property
    def path(self) -> Path:
        """The combined copy's, because that is the one that can stop answering."""
        return self.combined.path

    @property
    def live_here(self) -> bool:
        """Whether Black Box's own file is on this PC to read."""
        return self.live.path.is_file()

    @property
    def present(self) -> bool:
        return self.live_here or self.combined.present

    @property
    def unreachable(self) -> str:
        return self.combined.unreachable

    def _both(self, ask: str, *args: Any, **kw: Any) -> tuple[Any, Any]:
        """Ask the live file, then the combined copy; neither one's trouble stops the other."""
        out: list[Any] = []
        for archive in (self.live, self.combined):
            try:
                out.append(getattr(archive, ask)(*args, **kw))
            except Exception:                    # noqa: BLE001 - a copy that will not answer
                out.append(None)
        return out[0], out[1]

    def feed(self, *, day: str = "", since_id: int = 0, since_at: str = "",
             limit: int = 500) -> list[Event]:
        mine, theirs = self._both("feed", day=day, since_id=since_id, since_at=since_at,
                                  limit=limit)
        return _joined(mine or [], theirs or [])[:int(limit)]

    def history_for(self, item_id: int, *, limit: int = 200) -> list[Event]:
        mine, theirs = self._both("history_for", int(item_id), limit=limit)
        return _joined(mine or [], theirs or [])[:int(limit)]

    def of_the_second(self, stamp: str) -> list[Event]:
        mine, theirs = self._both("of_the_second", stamp)
        return sorted(_joined(mine or [], theirs or []), key=lambda e: (e.occurred_at, e.id))

    def count(self, day: str = "") -> int:
        """How many rows that day holds across the two, counted without doubles."""
        mine, theirs = self._both("keys_on", day)
        return len((mine or set()) | (theirs or set()))

    def days(self, *, limit: int = 14) -> list[tuple[str, int]]:
        mine, theirs = self._both("days", limit=limit)
        found: dict[str, int] = {}
        for day, rows in list(mine or ()) + list(theirs or ()):
            found[day] = max(found.get(day, 0), int(rows))
        return sorted(found.items(), reverse=True)[:int(limit)]

    def first_day(self) -> str:
        mine, theirs = self._both("first_day")
        said = [d for d in (mine, theirs) if d]
        return min(said) if said else ""

    def newest(self) -> Event | None:
        mine, theirs = self._both("newest")
        found = [e for e in (mine, theirs) if e is not None]
        return max(found, key=lambda e: (e.occurred_at, e.id)) if found else None

    def item_types(self, item_ids: Iterable[int]) -> dict[int, str]:
        wanted = list(item_ids)
        mine, theirs = self._both("item_types", wanted)
        return {**(theirs or {}), **(mine or {})}

    def item_events(self, item_ids: Iterable[int]) -> list[Event]:
        wanted = list(item_ids)
        mine, theirs = self._both("item_events", wanted)
        return sorted(_joined(mine or [], theirs or []), key=lambda e: (e.occurred_at, e.id))

    def schema_version(self) -> int | None:
        mine, theirs = self._both("schema_version")
        return mine if mine is not None else theirs

    def table_counts(self) -> dict[str, int]:
        mine, theirs = self._both("table_counts")
        return mine or theirs or {}


def _joined(mine: Sequence[Event], theirs: Sequence[Event]) -> list[Event]:
    """Two feeds as one, newest first, with no event counted twice.

    The live file's row wins: it is this PC's own, and the combined copy's copy
    of it is hours older by definition.  A row with no dedup key of its own is
    kept on its id, so nothing is ever dropped for want of one.
    """
    found: dict[str, Event] = {}
    for event in list(theirs) + list(mine):
        found[event.dedup_key or f"id:{event.id}"] = event
    return sorted(found.values(), key=lambda e: (e.occurred_at, e.id), reverse=True)


def _day_bounds(day: str) -> tuple[str, str]:
    """The UTC stamps that bracket one local day."""
    try:
        start = _dt.datetime.strptime(day, "%Y-%m-%d").astimezone()
    except ValueError:
        return day, day + "z"
    finish = start + _dt.timedelta(days=1)
    return (start.astimezone(_dt.timezone.utc).isoformat(),
            finish.astimezone(_dt.timezone.utc).isoformat())


def today(now: _dt.datetime | None = None) -> str:
    at = (now or _dt.datetime.now(tz=_dt.timezone.utc)).astimezone()
    return f"{at:%Y-%m-%d}"


class Reader:
    """The window's own reader: the archive, looked at on a timer.

    It keeps the newest event it has seen so the alerts know what is new, and
    the last feed it read so a tab switch does not go back to the NAS.  Nothing
    is copied: every answer is a query against the file where it lies.
    """

    def __init__(self, path: str | Path | None = None, *,
                 live_path: str | Path | None = None,
                 every_minutes: float = EVERY_MINUTES) -> None:
        # Where Black Box is writing on this PC, when it is: the feed is that
        # file plus the combined copy, joined (block 10, section 9).
        live = Archive(live_path) if live_path else None
        self.archive: Any = Both(live, Archive(path)) if live is not None and live.path.is_file() \
            else Archive(path)
        self.every = _dt.timedelta(minutes=float(every_minutes))
        self.lock = threading.Lock()
        self.looked_at: _dt.datetime | None = None
        self.newest_seen: str = ""
        self.newest_id: int = 0
        self.problem: str = ""
        self._feed: list[Event] = []
        self._day: str = ""

    @property
    def live_here(self) -> bool:
        """Whether this PC's own rows are read live, as Black Box writes them."""
        return bool(getattr(self.archive, "live_here", False))

    def due(self, now: _dt.datetime | None = None) -> bool:
        """Whether it is time to read again.

        A live source is never held: the file is on this disk, the query is
        small, and the whole point of it is that a drop is on the screen within
        a few seconds of landing.
        """
        if self.live_here:
            return True
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        return self.looked_at is None or (now - self.looked_at) >= self.every

    def look(self, *, day: str = "", now: _dt.datetime | None = None,
             force: bool = False) -> list[Event]:
        """Read again if it is time, or now if asked.  Never raises."""
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        day = day or today(now)
        with self.lock:
            fresh = not force and not self.due(now) and day == self._day
            if fresh:
                return list(self._feed)
        try:
            found = self.archive.feed(day=day)
            newest = self.archive.newest()
            problem = ""
        except nas.NasNotAnswering:
            with self.lock:
                # The rows already read stay, with the time they were read.
                self.problem = nas.words(self.archive.path, last_read=self.looked_at)
                return list(self._feed)
        except (sqlite3.Error, OSError) as exc:
            with self.lock:
                self.problem = f"the drop archive could not be read ({exc.__class__.__name__})"
                return list(self._feed)
        with self.lock:
            self._feed, self._day, self.looked_at, self.problem = found, day, now, problem
            if newest is not None:
                self.newest_seen, self.newest_id = newest.occurred_at, newest.id
            return list(found)

    def since(self, event_id: int, *, limit: int = 200) -> list[Event]:
        """Everything newer than an id, oldest first: what the alerts ask for."""
        try:
            found = self.archive.feed(since_id=int(event_id), limit=limit)
        except (sqlite3.Error, OSError):
            return []
        return sorted(found, key=lambda e: (e.occurred_at, e.id))

    def newer_than(self, stamp: str, *, day: str = "", limit: int = 200) -> list[Event]:
        """Everything recorded at or after ``stamp``, newest first.

        What the Drops page asks for every couple of seconds while it is showing
        and the source is live: one small indexed query, and nothing at all when
        nothing has landed.
        """
        if not stamp:
            return []
        try:
            return self.archive.feed(day=day, since_at=str(stamp), limit=limit)
        except (sqlite3.Error, OSError):
            return []


__all__ = ["Archive", "Both", "Event", "Reader", "DEFAULT_ARCHIVE", "KNOWN_SCHEMA",
           "EVERY_MINUTES", "LIVE_EVERY_SECONDS",
           "MOVE", "DROP", "COIN_ID", "today",
           "KIND_DROP", "KIND_SALE", "KIND_PURCHASE", "KIND_COIN", "KIND_CURRENCY",
           "KIND_SPENT", "KIND_MOVE", "KIND_USED"]
