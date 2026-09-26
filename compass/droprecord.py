"""The drop record: every drop DRF told Compass (block 17, section 5; block B,
pieces 2, 4 and 10).

The one new record kind of this block, "drops" (compass/records.py): one line
per DRF data message per PC that heard it, only ever added, never edited.  Each
machine writes only the lines it heard, the window's lines travel to
DEDICATED-PC by the journal as the game sessions do, and a reader folds the two
hearings of one message into one drop.

The rules are Black Box's own, from its notes (DECISIONS.md) and the item-66
lay-out:

* No identifier comes with a message, so two identical drops in the same second
  are both real - opening thousands of boxes does that all day - and are never
  merged.  A line is keyed by its hearing, the way Black Box keys its live rows:
  "drflive:<connection>:<frame>", a new connection on every reconnect.
* Only around a reconnect is a repeat possible.  A message on a new connection
  that repeats one heard on the connection before, within RECONNECT_SECONDS, is
  marked "possibly repeated" - never silently kept as new, never dropped.
* One thing going down while others come up in the same message is the
  container they came out of.  When that is not certain - a kill (nothing went
  down), a stack salvaged or a forge combine (more than one, or more than one of
  it) - the field stays empty.  No guess: once written, a guess reads like a
  record.  Coin going down never names a container: the listing fee that read
  "came from a Trebuchet Blueprint".
* A coin movement is explained only by a matching trading-post record, never by
  arithmetic, and two candidates with nothing to tell them apart claim nothing
  (``explain_coin``, asked by a reader - a record is never edited to add it).
* The map and the position: on the PC he plays on, the window's own reading of
  the game at that moment; on DEDICATED-PC the last position packet from that
  character's machine within one second; else not known.  A fractal is named
  by its own name, from the wiki's map id (compass/curated/fractal_maps.json):
  the API calls all 25 "Fractals of the Mists".
* Every line says which PC heard it.  What it was worth is Compass's price - the
  higher of what buyers pay and what the vendor pays (``drop_price``, block 24)
  - worked out at the screen, never stamped into the record.

Nothing here waits on the next frame (section 4d): ``Builder.build`` works in
memory on the listener's thread, and ``Writer`` appends the lines on a thread
of its own.
"""

from __future__ import annotations

import collections
import datetime as _dt
import json
import queue
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

KIND = "drops"
#: The line's own kind, inside the record.
DROP = "drop"
#: How long after a reconnect a message may be a repeat of one heard before it.
RECONNECT_SECONDS = 120.0
#: How far back the messages heard are remembered, for telling a repeat.
REMEMBERED = 5000
#: On DEDICATED-PC, how old the last position packet may be (the block's second).
PACKET_SECONDS = 1.0
#: On the playing PC, how old the window's own last reading may be: it sends one
#: a second while the game ticks.
OWN_READING_SECONDS = 2.0
#: Coin's own currency id.
COIN_ID = 1
#: How far apart a coin movement and the trade that explains it may be.
TRADE_MINUTES = 15

#: Where a line's map and position came from.
FROM_THE_GAME = "the game on this PC"
FROM_A_PACKET = "a position packet {age:.1f} s old from {machine}"

#: Every line carries every one of these (the contract's "every row whole").
FIELDS: tuple[str, ...] = ("kind", "key", "drop_key", "at", "character", "magic_find", "items", "currencies",
                           "container", "possibly_repeated", "map_id", "map_name", "position", "where_from",
                           "seen_by", "machine", "heard_at")

_STAMP = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]00:?00)?$")


def stamp7(said: str, at: _dt.datetime | None = None) -> str:
    """DRF's time the way Black Box's archive writes it: UTC, seven digits of
    fraction, "+00:00".  Taken from the text, not from a Python time, which keeps
    only six digits - so the same drop reads the same in both, digit for digit."""
    found = _STAMP.match(str(said or "").strip())
    if found:
        return f"{found.group(1)}.{((found.group(2) or '') + '0000000')[:7]}+00:00"
    from .drf import seven_digits

    return seven_digits(at) if at is not None else str(said or "")


def event_key(character: str, at7: str, kind: str, entity_id: int, delta: int) -> str:
    """One delta of one drop, in words an archive row can be put in too: who, when
    (to the seventh digit), which thing and how many."""
    return f"{character}|{at7}|{'c' if kind == 'currency' else 'i'}:{int(entity_id)}:{int(delta)}"


def drop_key(character: str, at7: str, items: Iterable[Sequence[int]],
             currencies: Iterable[Sequence[int]]) -> str:
    """What one message said, whole: the key two hearings of it share."""
    parts = sorted(f"i:{int(i)}:{int(d)}" for i, d in items) + sorted(f"c:{int(i)}:{int(d)}" for i, d in currencies)
    return f"{character}|{at7}|" + ",".join(parts)


def container_of(items: Sequence[Sequence[int]], currencies: Sequence[Sequence[int]]) -> int | None:
    """The one item that went down by one while others came up; else None.

    A kill (nothing went down), a stack salvaged (more than one of it), a forge
    combine (several things down) and any coin or currency going down name no
    container: not certain, so no guess (Black Box's rule, DECISIONS.md)."""
    down = [(k, i, d) for k, rows in (("item", items), ("currency", currencies)) for i, d in rows if int(d) < 0]
    up = [1 for rows in (items, currencies) for _, d in rows if int(d) > 0]
    if len(down) != 1 or not up:
        return None
    kind, entity, delta = down[0]
    if kind != "item" or int(delta) != -1:
        return None
    return int(entity)


# ------------------------------------------------------------ the map names ----

_FRACTALS: dict[int, str] | None = None


def fractal_names() -> dict[int, str]:
    """The 25 fractal maps by their own names, from the wiki's map ids."""
    global _FRACTALS
    if _FRACTALS is None:
        path = Path(__file__).resolve().parent / "curated" / "fractal_maps.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            _FRACTALS = {int(k): str(v) for k, v in (raw.get("maps") or {}).items()}
        except (OSError, ValueError, AttributeError):
            _FRACTALS = {}
    return _FRACTALS


def map_namer(reference_dir: str | Path | None) -> Callable[[int | None], str | None]:
    """A map's name: a fractal's own, else the game's map data's; None where neither
    names it.  The game's names are read once, when first asked for."""
    kept: dict[str, dict[int, str]] = {}

    def name(map_id: int | None) -> str | None:
        if map_id is None:
            return None
        fractal = fractal_names().get(int(map_id))
        if fractal:
            return fractal
        if "names" not in kept:
            try:
                from .maps.places import map_names

                kept["names"] = map_names(str(reference_dir)) if reference_dir else {}
            except Exception:  # noqa: BLE001 - no map data is no name, never a failed drop
                kept["names"] = {}
        return kept["names"].get(int(map_id)) or None

    return name


# ------------------------------------------------------------ the builder ----

@dataclass(frozen=True)
class Where:
    """Where the character was when the drop was heard."""

    map_id: int | None
    x: float | None = None
    y: float | None = None
    z: float | None = None
    said: str = ""


class Builder:
    """A heard frame to a drop line, in memory (section 5).

    ``where(character, heard_at)`` answers the map and the position, or None;
    ``map_name(map_id)`` the map's name.  One builder per listener: it remembers
    the messages heard lately, by connection, to tell a repeat after a
    reconnect."""

    def __init__(self, *, machine: str, where: Callable[[str, _dt.datetime], Where | None] | None = None,
                 map_name: Callable[[int | None], str | None] | None = None,
                 reconnect_seconds: float = RECONNECT_SECONDS) -> None:
        self.machine = str(machine).upper()
        self.where = where or (lambda character, at: None)
        self.map_name = map_name or (lambda map_id: None)
        self.reconnect_seconds = float(reconnect_seconds)
        self._heard: collections.deque[tuple[str, str, _dt.datetime]] = collections.deque(maxlen=REMEMBERED)

    def build(self, message: Any, hearing: Any) -> dict[str, Any] | None:
        """The line for one data message, or None for anything else."""
        drop = getattr(message, "drop", None)
        if drop is None:
            return None
        at7 = stamp7(drop.stamp, drop.at)
        items = [[int(i), int(d)] for i, d in drop.items]
        currencies = [[int(i), int(d)] for i, d in drop.currencies]
        key = drop_key(drop.character, at7, items, currencies)
        repeated = self._a_repeat(key, hearing)
        self._heard.append((key, str(hearing.connection), hearing.arrived_at))
        found = None
        try:
            found = self.where(drop.character, hearing.arrived_at)
        except Exception:  # noqa: BLE001 - no position is the not-known value, never a lost drop
            found = None
        map_id = found.map_id if found is not None else None
        return {
            "kind": DROP, "key": f"drflive:{hearing.connection}:{hearing.ordinal}", "drop_key": key,
            "at": at7, "character": drop.character, "magic_find": drop.magic_find,
            "items": items, "currencies": currencies,
            "container": container_of(items, currencies),
            "possibly_repeated": repeated,
            "map_id": map_id, "map_name": self.map_name(map_id) if map_id is not None else None,
            "position": ({"x": found.x, "y": found.y, "z": found.z}
                         if found is not None and found.x is not None else None),
            "where_from": found.said if found is not None else None,
            "seen_by": [self.machine], "machine": self.machine,
            "heard_at": hearing.arrived_at.astimezone(_dt.timezone.utc).isoformat(),
        }

    def _a_repeat(self, key: str, hearing: Any) -> bool:
        """Heard on a connection that followed a lost one, soon after it opened,
        and the same as a message heard on an earlier connection lately."""
        if not getattr(hearing, "after_reconnect", False):
            return False
        opened = getattr(hearing, "connected_at", None) or hearing.arrived_at
        if (hearing.arrived_at - opened).total_seconds() > self.reconnect_seconds:
            return False
        since = opened - _dt.timedelta(seconds=self.reconnect_seconds)
        return any(seen == key and connection != str(hearing.connection) and at >= since
                   for seen, connection, at in self._heard)


# ------------------------------------------------------------ the writer ----

def record_path(state_dir: str | Path) -> Path:
    from . import records

    return records.KINDS[KIND].path(state_dir)


class Writer:
    """The lines, appended on a thread of their own so the listener never waits
    on a disk (section 4d).  Whatever is queued when a pass starts is written in
    one append."""

    def __init__(self, settings: Any, *, log: Any = None, machine: str = "") -> None:
        self.settings = settings
        self.log = log
        self.machine = str(machine).upper()
        self.path = record_path(settings.storage.state_directory)
        self._queue: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.written = 0
        self.problem = ""

    def put(self, line: Mapping[str, Any]) -> None:
        self._queue.put(dict(line))
        if self._thread is None:
            self.start()

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="compass-drop-writer", daemon=True)
        self._thread.start()

    def stop(self, wait: float = 5.0) -> None:
        self._stop.set()
        self._queue.put(None)
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(wait)
        self.flush()

    def flush(self) -> int:
        """Everything queued, written now (the stop, and the tests)."""
        lines = []
        while True:
            try:
                one = self._queue.get_nowait()
            except queue.Empty:
                break
            if one is not None:
                lines.append(one)
        return self._write(lines)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                first = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue
            if first is None:
                continue
            lines = [first]
            while True:
                try:
                    one = self._queue.get_nowait()
                except queue.Empty:
                    break
                if one is not None:
                    lines.append(one)
            self._write(lines)

    def _write(self, lines: list[dict[str, Any]]) -> int:
        if not lines:
            return 0
        from . import records

        try:
            added = records.append_records(self.path, lines, kind=KIND, settings=self.settings, log=self.log,
                                           machine=self.machine or None)
        except Exception as exc:  # noqa: BLE001 - said, and the lines are kept for the next pass
            self.problem = f"the drop record could not be written: {exc}"
            if self.log is not None:
                self.log.warning("%s", self.problem)
            for line in lines:
                self._queue.put(line)
            return 0
        self.problem = ""
        self.written += len(added.changed)
        return len(added.changed)


# ------------------------------------------------------------ the reader ----

def read_lines(state_dir: str | Path) -> list[dict[str, Any]]:
    """Every line of the record, oldest first as written."""
    path = record_path(state_dir)
    if not path.is_file():
        return []
    out = []
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("kind") == DROP:
                out.append(row)
    return out


def fold(lines: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The two hearings of one message as one drop (section 5).

    Lines that say the same thing (their drop_key) are paired across machines in
    the order each machine heard them: the first on one PC with the first on the
    other, and so on - so two identical drops in one second stay two, and a
    repeat one PC heard after a reconnect stays apart with its mark.  The
    folded drop is seen by every PC that heard it, and takes its map and
    position from the hearing that read them from the game itself (the window),
    else from any hearing that has one."""
    groups: dict[str, dict[str, list[Mapping[str, Any]]]] = collections.OrderedDict()
    for line in lines:
        by_machine = groups.setdefault(str(line.get("drop_key") or line.get("key")), collections.OrderedDict())
        by_machine.setdefault(str(line.get("machine") or "").upper(), []).append(line)
    out = []
    for by_machine in groups.values():
        deepest = max(len(rows) for rows in by_machine.values())
        for n in range(deepest):
            hearings = [rows[n] for rows in by_machine.values() if n < len(rows)]
            out.append(_one(hearings))
    out.sort(key=lambda row: (str(row.get("at") or ""), str(row.get("heard_at") or "")))
    return out


def _one(hearings: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    def rank(line: Mapping[str, Any]) -> int:
        if line.get("where_from") == FROM_THE_GAME:
            return 0
        return 1 if line.get("map_id") is not None else 2

    best = min(hearings, key=rank)
    first = min(hearings, key=lambda line: str(line.get("heard_at") or ""))
    said = dict(first)
    for name in ("map_id", "map_name", "position", "where_from"):
        said[name] = best.get(name)
    said["seen_by"] = sorted({str(m).upper() for line in hearings for m in (line.get("seen_by") or [line.get("machine")])
                              if m})
    said["keys"] = [str(line.get("key")) for line in hearings]
    said["possibly_repeated"] = all(bool(line.get("possibly_repeated")) for line in hearings)
    return said


def events_of(drop: Mapping[str, Any]) -> list[dict[str, Any]]:
    """One row per delta, the shape of an archive event, keyed so an archive row
    of the same drop can be found (character, time to the seventh digit, thing,
    amount)."""
    out = []
    for kind, rows in (("item", drop.get("items") or ()), ("currency", drop.get("currencies") or ())):
        for entity, delta in rows:
            out.append({"kind": kind, "entity_id": int(entity), "quantity": int(delta),
                        "event_key": event_key(str(drop.get("character") or ""), str(drop.get("at") or ""),
                                               kind, int(entity), int(delta)),
                        "container": drop.get("container") if int(delta) > 0 else None})
    return out


#: What a drop's worth is from: Compass's price, worked out at the screen - never
#: one seller's listing, never stamped.  What buyers pay (the best buy order)...
PRICE_BASIS = "what buyers pay"
#: ...or what the vendor pays, where that is higher or stands alone (block 24,
#: section 1, his words of 25 September: the higher of the two, "but it would
#: need to say that the price is from a vendor").
VENDOR_BASIS = "what the vendor pays"
#: A thing that can be sold, with no buy order up that minute and nothing the
#: vendor pays: no worth, and the row says what sellers ask instead.
NO_BUYER_BASIS = "no buyer waiting"


@dataclass(frozen=True)
class DropPrice:
    """One item's price for the drops: the unit (None when nothing prices it), the
    basis words, what sellers ask (a no-buyer row only) and what the vendor pays."""

    unit: int | None
    basis: str = ""
    sell: int | None = None
    vendor: int | None = None


def vendor_pays(item: Any) -> int | None:
    """What the vendor pays for one of this thing, or None where it buys nothing:
    a NoSell flag, or no vendor value (the +1 Agony Infusion's 330 is NoSell)."""
    if item is None or bool(getattr(item, "no_sell", False)):
        return None
    value = int(getattr(item, "vendor_value", 0) or 0)
    return value if value > 0 else None


def drop_price(*, tradable: Any, buy: Any = None, sell: Any = None, vendor: Any = None) -> DropPrice:
    """THE pricing of one item of a drop (block 24, section 1) - the Drops tab, its
    "worth at least" box, the alerts and "Where you got it" all read what this
    gives, and nothing else prices a drop.

    The buy order counts only for a thing that can be sold; the vendor's price
    for anything the vendor buys, tradable or not.  The unit is the higher of the
    two where both exist (a tie is the buy order's), the one that exists
    otherwise.  A thing that can be sold with neither, but a sell listing up, is
    "no buyer waiting" and carries what sellers ask; anything else is not priced."""
    buy = int(buy) if tradable and buy else None
    vendor = int(vendor) if vendor and int(vendor) > 0 else None
    if buy is not None and (vendor is None or buy >= vendor):
        return DropPrice(buy, PRICE_BASIS, vendor=vendor)
    if vendor is not None:
        return DropPrice(vendor, VENDOR_BASIS, vendor=vendor)
    if tradable and sell:
        return DropPrice(None, NO_BUYER_BASIS, sell=int(sell))
    return DropPrice(None)


def as_unsellable(event: Any) -> Any:
    """A row of a thing that cannot be sold - it arrived bound, or Compass knows it
    can never be listed - priced as one, by the same function: what the vendor
    pays, or nothing (block 17, section 7; block 24, section 1).  Black Box's own
    rows carry the vendor's price too since block 25 (``archive_priced``)."""
    from dataclasses import replace

    priced = drop_price(tradable=False, vendor=getattr(event, "vendor_copper", None))
    return replace(event, tradable=False, unit_price_copper=priced.unit, price_basis=priced.basis,
                   sell_copper=priced.sell)


def archive_priced(event: Any, vendor: Any) -> Any:
    """A row of Black Box's archive through the same pricing, ``drop_price`` (block 25,
    section 2, his "Yes" of 25 September): Black Box's own unit stands as what buyers pay
    where it priced the row, ``vendor`` is what the vendor pays for one (``vendor_pays``
    of the reference's item), and the unit is the higher of the two.  Where Black Box's
    is the higher (or a tie) the row keeps Black Box's price and basis; where the
    vendor's wins or stands alone the row reads it, with the vendor's basis.  Black Box's
    rows carry no sell listing, so an archive row never reads "no buyer waiting".  The
    vendor's price travels on the row either way, for a thing later found unsellable
    (``as_unsellable``)."""
    from dataclasses import replace

    if getattr(event, "entity_kind", "") != "item" or getattr(event, "entity_id", None) is None:
        return event
    priced = drop_price(tradable=True, buy=event.unit_price_copper, vendor=vendor)
    if priced.basis == VENDOR_BASIS:
        return replace(event, unit_price_copper=priced.unit, price_basis=VENDOR_BASIS, vendor_copper=priced.vendor)
    return replace(event, vendor_copper=priced.vendor) if priced.vendor is not None else event


def to_events(drop: Mapping[str, Any], graph: Any = None) -> list[Any]:
    """One archive-shaped Event per delta of a (folded) drop, named from the game's
    own data and priced by ``drop_price`` with today's prices: the higher of what
    buyers pay and what the vendor pays; a thing that cannot be sold carries only
    what the vendor pays (block 17, sections 6 and 7; block 24, section 1).  The
    key is Black Box's own shape for a live row: the hearing's key, then i or c
    and the id."""
    from .blackbox import Event

    reference = getattr(graph, "reference", None)
    items = getattr(reference, "items", None) or {}
    currencies = getattr(reference, "currencies", None) or {}
    icons = getattr(reference, "currency_icons", None) or {}
    prices = getattr(getattr(graph, "market", None), "prices", None) or {}
    container = drop.get("container")
    holder = items.get(int(container)) if container is not None else None
    seen_by = " + ".join(drop.get("seen_by") or [str(drop.get("machine") or "")])
    out = []
    for kind, rows in (("item", drop.get("items") or ()), ("currency", drop.get("currencies") or ())):
        for entity, delta in rows:
            entity, delta = int(entity), int(delta)
            name, rarity, icon, tradable, priced = "", "", "", None, DropPrice(None)
            if kind == "item":
                item = items.get(entity)
                if item is not None:
                    name, rarity, icon = item.name, item.rarity, item.icon
                    try:
                        tradable = bool(graph.tradable(item)[0])
                    except Exception:  # noqa: BLE001 - a question that cannot be asked counts no market price
                        tradable = None
                    price = prices.get(entity) if tradable else None
                    priced = drop_price(tradable=tradable, buy=getattr(price, "buy_price", None),
                                        sell=getattr(price, "sell_price", None), vendor=vendor_pays(item))
            else:
                name, icon = str(currencies.get(entity) or ""), str(icons.get(entity) or "")
            out.append(Event(
                id=0, dedup_key=f"{drop.get('key')}:{'c' if kind == 'currency' else 'i'}:{entity}",
                occurred_at=str(drop.get("at") or ""), machine=seen_by,
                character=str(drop.get("character") or ""), entity_kind=kind, entity_id=entity, quantity=delta,
                map_id=drop.get("map_id"), map_name=str(drop.get("map_name") or ""), name=name, rarity=rarity,
                icon_url=icon, tradable=tradable, unit_price_copper=priced.unit, price_basis=priced.basis,
                sell_copper=priced.sell, vendor_copper=priced.vendor,
                source_entity_id=int(container) if container is not None and delta > 0 else None,
                source_name=holder.name if holder is not None and delta > 0 else "", source=COMPASS,
                magic_find=int(drop["magic_find"]) if drop.get("magic_find") is not None else None))
    return out


#: What an Event of Compass's own record says it is.
COMPASS = "compass"


def lines_on(lines: Iterable[Mapping[str, Any]], day: str) -> list[Mapping[str, Any]]:
    """The lines of one local day (his clock), by DRF's own time."""
    out = []
    for line in lines:
        try:
            at = _dt.datetime.fromisoformat(str(line.get("at") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if at.astimezone().date().isoformat() == day:
            out.append(line)
    return out


# ------------------------------------------------------------ coin ----------

def explain_coin(drop: Mapping[str, Any], trades: Iterable[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The trading-post record a coin movement of this drop is, or None.

    Only a record of the same amount, within TRADE_MINUTES, explains it - never
    arithmetic - and two such records with nothing to tell them apart explain
    nothing.  ``trades`` are {"coins": signed copper, "at": ISO time, ...}."""
    coin = sum(int(d) for i, d in (drop.get("currencies") or ()) if int(i) == COIN_ID)
    if not coin:
        return None
    try:
        at = _dt.datetime.fromisoformat(str(drop.get("at") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    found = []
    for trade in trades:
        try:
            when = _dt.datetime.fromisoformat(str(trade.get("at") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if int(trade.get("coins") or 0) == coin and abs((when - at).total_seconds()) <= TRADE_MINUTES * 60:
            found.append(trade)
    return found[0] if len(found) == 1 else None


# ------------------------------------------------------------ the contract ----

def measure(state_dir: str | Path) -> dict[str, int]:
    """What `check` counts of the record (the contract drops-record): its events -
    a delta each, not a line each - its lines, and three things that must hold of
    every line, each 1 when it does and 0 when it does not."""
    lines = []
    ids: collections.Counter = collections.Counter()
    path = record_path(state_dir)
    if path.is_file():
        with path.open(encoding="utf-8", errors="replace") as handle:
            for text in handle:
                try:
                    row = json.loads(text)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("kind") == DROP:
                    lines.append(row)
                    ids[str(row.get("id") or "")] += 1
    whole = all(all(name in row for name in FIELDS) for row in lines)
    edited = any(count > 1 for key, count in ids.items() if key)
    coin_down = any(row.get("container") is not None and any(int(i) == COIN_ID and int(d) < 0
                                                             for i, d in (row.get("currencies") or ()))
                    for row in lines)
    return {"events": sum(len(row.get("items") or ()) + len(row.get("currencies") or ()) for row in lines),
            "lines": len(lines), "every line whole": int(whole), "no line edited": int(not edited),
            "no container on a coin going down": int(not coin_down)}


__all__ = ["KIND", "DROP", "FIELDS", "Builder", "Writer", "Where", "stamp7", "event_key", "drop_key", "archive_priced",
           "container_of", "fractal_names", "map_namer", "record_path", "read_lines", "fold", "events_of",
           "explain_coin", "measure", "FROM_THE_GAME", "FROM_A_PACKET", "RECONNECT_SECONDS"]
