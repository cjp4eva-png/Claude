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
  the game; on DEDICATED-PC the position packets from that character's machine.
  ONE rule for both (``place``, block 26, section 5): a reading within
  READING_SECONDS of the drop places it at once; a drop that fell in a hole
  between two readings of the same map gets that map, whatever the hole - a map
  cannot change without a loading screen the reader sees - with the nearer
  reading's position and its age said; a hole across a map change, or no reading
  within HOLD_SECONDS on either side, is not known.  The reading after the drop
  is not there when the message arrives, so such a line is HELD (``Builder.when_
  whole``) until it lands, then written whole, once - or written map-less at
  HOLD_SECONDS; the record stays one line per drop.  A fractal is named by its
  own name, from the wiki's map id (compass/curated/fractal_maps.json): the API
  calls all 25 "Fractals of the Mists".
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
#: How near the drop a reading must be to place it at once - on DEDICATED-PC a
#: packet from the playing PC, on the playing PC the window's own reading of the
#: game: one number for both (block 26, section 5; it was 1.0 for a packet and 2.0
#: for the playing PC's own reading, and both answered "not known" for a drop that
#: fell in the reader's hole of 2.6 s - the Celestial Rascal Coat of 26 September).
READING_SECONDS = 2.0
#: A drop in a hole waits this long for the reading after it; a reading further
#: than this from the drop, on either side, places nothing.
HOLD_SECONDS = 60.0
#: How often a held line looks for the reading after it.
LOOK_EVERY_SECONDS = 0.25
#: Coin's own currency id.
COIN_ID = 1
#: How far apart a coin movement and the trade that explains it may be.
TRADE_MINUTES = 15

#: Where a line's map and position came from.
FROM_THE_GAME = "the game on this PC"
FROM_A_PACKET = "a position packet {age:.1f} s old from {machine}"
#: ...and for a drop placed across a hole between two readings of the same map, the
#: nearer reading and its age (block 26, section 5).
FROM_THE_GAME_READING = FROM_THE_GAME + ", a reading {age:.1f} s old"
FROM_A_READING = "a reading {age:.1f} s old from {machine}"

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


@dataclass(frozen=True)
class Reading:
    """One reading of where a character was: the playing PC's own read of the game
    (``from_the_game``), or a packet DEDICATED-PC heard from that PC; ``at`` is when
    it was read (for a packet, when it arrived)."""

    map_id: int | None
    x: float | None
    y: float | None
    z: float | None
    at: _dt.datetime
    machine: str = ""
    from_the_game: bool = False

    def where(self, age: float, *, hole: bool) -> Where:
        if self.from_the_game:
            said = FROM_THE_GAME_READING.format(age=age) if hole else FROM_THE_GAME
        else:
            said = (FROM_A_READING if hole else FROM_A_PACKET).format(age=age, machine=self.machine)
        return Where(map_id=self.map_id, x=self.x, y=self.y, z=self.z, said=said)


#: What ``place`` answers for a drop in a hole whose reading after has not landed.
WAIT = "wait for the reading after"


#: Why a drop stayed not known, in the fill's counts (block 26, section 5).
NO_READING_BEFORE = "no reading within 60 s before it"
NO_READING_AFTER = "no reading within 60 s after it"
A_MAP_CHANGE = "the hole spans a map change"


def place(before: Reading | None, after: Reading | None, heard_at: _dt.datetime) -> Where | str | None:
    """Where a drop was: ONE rule, in one place, for DEDICATED-PC's packets and the
    playing PC's own readings alike (block 26, section 5).

    A reading within READING_SECONDS of the drop places it at once.  Otherwise a
    drop between two readings of the SAME map gets that map, whatever the hole - a
    map cannot change without a loading screen the reader sees - with the position
    of the nearer reading and its age said; ``WAIT`` while the reading after has not
    landed.  A hole across a map change, or no reading within HOLD_SECONDS on either
    side, places nothing (None)."""
    return placed(before, after, heard_at)[0]


def placed(before: Reading | None, after: Reading | None,
           heard_at: _dt.datetime) -> tuple[Where | str | None, str]:
    """``place``, with why a drop was not placed (the fill command counts them)."""
    if before is None:
        return None, NO_READING_BEFORE
    age = (heard_at - before.at).total_seconds()
    if abs(age) <= READING_SECONDS:
        return before.where(max(0.0, age), hole=False), ""
    if age > HOLD_SECONDS:
        return None, NO_READING_BEFORE
    if after is None:
        return WAIT, NO_READING_AFTER
    later = (after.at - heard_at).total_seconds()
    if later < 0 or later > HOLD_SECONDS:
        return None, NO_READING_AFTER
    if after.map_id is None or after.map_id != before.map_id:
        return None, A_MAP_CHANGE
    nearer, age = (before, age) if age <= later else (after, later)
    return nearer.where(age, hole=True), ""


# ------------------------------------------------------ the old lines' maps ----

#: What the fill command calls the copy it keeps of the record before it writes.
BEFORE_FILL = ".before-maps-filled-"


def _readings_on(state_dir: Path, machine: str, day: str, *, own: bool) -> dict[str, list[Reading]]:
    """Every reading of one day, by character (casefolded), oldest first: the playing
    PC's own track (``own``: positions/own/<machine>/) or the packets this PC heard
    (positions/<day>.jsonl)."""
    from .maps.own import own_folder
    from .maps.position import folder_of

    path = (own_folder(state_dir, machine) if own else folder_of(state_dir)) / f"{day}.jsonl"
    out: dict[str, list[Reading]] = {}
    if not path.is_file():
        return out
    with path.open(encoding="utf-8", errors="replace") as handle:
        for text in handle:
            try:
                row = json.loads(text)
                where = row.get("position") or {}
                at = _dt.datetime.fromisoformat(str(row.get("arrived_at") or where.get("at")))
            except (ValueError, TypeError, AttributeError):
                continue
            character = str(where.get("character") or "").casefold()
            if not character:
                continue
            if at.tzinfo is None:
                at = at.replace(tzinfo=_dt.timezone.utc)
            out.setdefault(character, []).append(Reading(
                map_id=where.get("map_id"), x=where.get("x"), y=where.get("y"), z=where.get("z"), at=at,
                machine=str(where.get("machine") or machine), from_the_game=own))
    for rows in out.values():
        rows.sort(key=lambda r: r.at)
    return out


def fill_maps(state_dir: str | Path, *, reference_dir: str | Path | None = None, write: bool = True,
              now: _dt.datetime | None = None, log: Any = None) -> dict[str, Any]:
    """The map of every map-less line of this PC's drop record, from the tracks this
    PC keeps, by ``place`` - the rule the listeners place a drop by now (block 26,
    section 5), from every reading of the character this PC keeps: each playing PC's
    own track (merged onto DEDICATED-PC; the hearing PC's own reads as "the game on
    this PC") and the packets this PC heard.  The file is written anew, under its
    lock, beside a copy of it as it was (the two newest copies kept); nothing outside
    the state folder is read or written.  The counts: lines, map-less, filled, and
    why each of the rest stayed not known - by day and by the PC that heard it."""
    import bisect
    import dataclasses
    import shutil

    from . import records

    state = Path(state_dir).resolve()
    path = record_path(state).resolve()
    if state not in path.parents:
        raise ValueError(f"{path} is not inside the store its settings name ({state})")
    name_of = map_namer(reference_dir)
    counts: dict[str, Any] = {"record": str(path), "lines": 0, "mapless": 0, "filled": 0, "left": {},
                              "by_day": {}, "written": False, "backup": ""}
    if not path.is_file():
        return counts
    cache: dict[tuple[str, str, bool], dict[str, list[Reading]]] = {}

    from .maps.own import OWN_DIRNAME
    from .maps.position import folder_of

    own_root = folder_of(state) / OWN_DIRNAME
    playing = sorted(p.name for p in own_root.iterdir() if p.is_dir()) if own_root.is_dir() else []

    def readings(machine: str, day: str, character: str) -> list[Reading]:
        """Every reading of the character around that day: each playing PC's own track
        (the hearing PC's own is the game on this PC; another's, a reading from it)
        and the packets this PC heard."""
        rows: list[Reading] = []
        stamp = _dt.date.fromisoformat(day)
        for one in (stamp - _dt.timedelta(days=1), stamp, stamp + _dt.timedelta(days=1)):
            for source, own in [(name, True) for name in playing] + [("", False)]:
                key = (source, one.isoformat(), own)
                if key not in cache:
                    cache[key] = _readings_on(state, source, one.isoformat(), own=own)
                for found in cache[key].get(character, []):
                    game = own and source.upper() == machine
                    rows.append(found if found.from_the_game == game
                                else dataclasses.replace(found, from_the_game=game))
        rows.sort(key=lambda r: r.at)
        return rows

    with records.FileLock(path):
        texts = path.read_text(encoding="utf-8", errors="replace").splitlines()
        out: list[str] = []
        for text in texts:
            try:
                row = json.loads(text)
            except ValueError:
                out.append(text)
                continue
            if not isinstance(row, dict) or row.get("kind") != DROP:
                out.append(text)
                continue
            counts["lines"] += 1
            if row.get("map_id") is not None:
                out.append(text)
                continue
            counts["mapless"] += 1
            machine = str(row.get("machine") or "").upper()
            try:
                heard = _dt.datetime.fromisoformat(str(row.get("heard_at")))
            except ValueError:
                out.append(text)
                continue
            day = heard.astimezone(_dt.timezone.utc).date().isoformat()
            tally = counts["by_day"].setdefault(f"{heard.astimezone().date().isoformat()} {machine}",
                                                {"mapless": 0, "filled": 0})
            tally["mapless"] += 1
            rows = readings(machine, day, str(row.get("character") or "").casefold())
            times = [r.at for r in rows]
            at = bisect.bisect_right(times, heard)
            before = rows[at - 1] if at > 0 else None
            after = rows[at] if at < len(rows) else None
            where, why = placed(before, after, heard)
            if not isinstance(where, Where):
                why = why or NO_READING_AFTER
                counts["left"][why] = counts["left"].get(why, 0) + 1
                out.append(text)
                continue
            row["map_id"] = where.map_id
            row["map_name"] = name_of(where.map_id) if where.map_id is not None else None
            row["position"] = {"x": where.x, "y": where.y, "z": where.z} if where.x is not None else None
            row["where_from"] = where.said
            counts["filled"] += 1
            tally["filled"] += 1
            out.append(json.dumps(row, default=str))
        if write and counts["filled"]:
            stamp = (now or _dt.datetime.now(tz=_dt.timezone.utc)).strftime("%Y%m%d-%H%M%S")
            backup = path.with_name(path.name + BEFORE_FILL + stamp)
            shutil.copy2(path, backup)
            counts["backup"] = str(backup)
            fresh = path.with_name(path.name + ".filling")
            fresh.write_text("\n".join(out) + "\n", encoding="utf-8")
            from gw2api.storage import replace_patiently

            replace_patiently(fresh, path)
            counts["written"] = True
            for old in sorted(path.parent.glob(path.name + BEFORE_FILL + "*"))[:-2]:
                old.unlink()
    if log is not None:
        log.info("drop record maps filled %s", {k: v for k, v in counts.items() if k != "by_day"})
    return counts


@dataclass(eq=False)
class _Held:
    """A line in a hole, waiting for the reading after it."""

    line: dict[str, Any]
    then: Callable[[dict[str, Any]], None]
    before: Reading
    heard_at: _dt.datetime
    character: str


class Builder:
    """A heard frame to a drop line, in memory (section 5).

    ``where(character, heard_at)`` answers the newest ``Reading`` of that character
    this PC has, or None; ``map_name(map_id)`` the map's name.  The line is placed
    by ``place``; one in a hole is held by ``when_whole`` until the reading after it
    lands.  One builder per listener: it remembers the messages heard lately, by
    connection, to tell a repeat after a reconnect."""

    def __init__(self, *, machine: str, where: Callable[[str, _dt.datetime], Reading | None] | None = None,
                 map_name: Callable[[int | None], str | None] | None = None,
                 reconnect_seconds: float = RECONNECT_SECONDS, hold_seconds: float = HOLD_SECONDS,
                 now: Callable[[], _dt.datetime] | None = None, look_every: float = LOOK_EVERY_SECONDS) -> None:
        self.machine = str(machine).upper()
        self.where = where or (lambda character, at: None)
        self.map_name = map_name or (lambda map_id: None)
        self.reconnect_seconds = float(reconnect_seconds)
        self.hold_seconds = float(hold_seconds)
        self.now = now or (lambda: _dt.datetime.now(tz=_dt.timezone.utc))
        self.look_every = float(look_every)
        self._heard: collections.deque[tuple[str, str, _dt.datetime]] = collections.deque(maxlen=REMEMBERED)
        #: Lines built in a hole, by key, until ``when_whole`` takes them; then held.
        self._waiting: dict[str, tuple[Reading, _dt.datetime, str]] = {}
        self._held: list[_Held] = []
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        #: What the held lines came to, for the tests and the report.
        self.placed_after = 0
        self.written_mapless = 0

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
        before = self._reading(drop.character, hearing.arrived_at)
        placed = place(before, None, hearing.arrived_at)
        line: dict[str, Any] = {
            "kind": DROP, "key": f"drflive:{hearing.connection}:{hearing.ordinal}", "drop_key": key,
            "at": at7, "character": drop.character, "magic_find": drop.magic_find,
            "items": items, "currencies": currencies,
            "container": container_of(items, currencies),
            "possibly_repeated": repeated,
            "map_id": None, "map_name": None, "position": None, "where_from": None,
            "seen_by": [self.machine], "machine": self.machine,
            "heard_at": hearing.arrived_at.astimezone(_dt.timezone.utc).isoformat(),
        }
        if isinstance(placed, Where):
            self._fill(line, placed)
        elif placed == WAIT and before is not None:
            with self._lock:
                self._waiting[line["key"]] = (before, hearing.arrived_at, drop.character)
        return line

    def _reading(self, character: str, at: _dt.datetime) -> Reading | None:
        try:
            found = self.where(character, at)
        except Exception:  # noqa: BLE001 - no position is the not-known value, never a lost drop
            return None
        return found if isinstance(found, Reading) else None

    def _fill(self, line: dict[str, Any], where: Where) -> None:
        line["map_id"] = where.map_id
        line["map_name"] = self.map_name(where.map_id) if where.map_id is not None else None
        line["position"] = {"x": where.x, "y": where.y, "z": where.z} if where.x is not None else None
        line["where_from"] = where.said

    # -- the lines in a hole (block 26, section 5) --------------------------------

    def when_whole(self, line: dict[str, Any], then: Callable[[dict[str, Any]], None]) -> bool:
        """``then(line)`` now, when the line is whole; for a line built in a hole, once
        the reading after it lands (its map filled in by ``place``) or, at the latest,
        HOLD_SECONDS after it was heard, map-less.  Called once per line, always.
        True when the line was held."""
        with self._lock:
            waiting = self._waiting.pop(str(line.get("key")), None)
            if waiting is not None:
                before, heard_at, character = waiting
                self._held.append(_Held(line, then, before, heard_at, character))
                if self._thread is None:
                    self._stop.clear()
                    self._thread = threading.Thread(target=self._run, name="compass-drop-holder", daemon=True)
                    self._thread.start()
        if waiting is None:
            then(line)
            return False
        return True

    @property
    def holding(self) -> int:
        with self._lock:
            return len(self._held)

    def _run(self) -> None:
        while not self._stop.wait(self.look_every):
            self.look()
            with self._lock:
                if not self._held:
                    self._thread = None
                    return

    def look(self, now: _dt.datetime | None = None) -> int:
        """Each held line: placed by the reading after it if that has landed, written
        map-less if it has waited HOLD_SECONDS.  How many were handed on."""
        now = now or self.now()
        with self._lock:
            held = list(self._held)
        done: list[tuple[_Held, Where | None]] = []
        for one in held:
            after = self._reading(one.character, now)
            if after is not None and after.at > one.heard_at:
                placed = place(one.before, after, one.heard_at)
                done.append((one, placed if isinstance(placed, Where) else None))
            elif (now - one.heard_at).total_seconds() >= self.hold_seconds:
                done.append((one, None))
        if not done:
            return 0
        with self._lock:
            for one, _ in done:
                if one in self._held:
                    self._held.remove(one)
        for one, where in done:
            if where is not None:
                self._fill(one.line, where)
                self.placed_after += 1
            else:
                self.written_mapless += 1
            one.then(one.line)
        return len(done)

    def stop(self) -> None:
        """Every line still held goes on map-less, now: a stop never loses one (the
        recorder and the window call this before their writer's own stop)."""
        self._stop.set()
        with self._lock:
            held, self._held = list(self._held), []
            thread, self._thread = self._thread, None
        for one in held:
            self.written_mapless += 1
            one.then(one.line)
        if thread is not None and thread is not threading.current_thread():
            thread.join(2.0)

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
        if str(line.get("where_from") or "").startswith(FROM_THE_GAME):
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


def repriced(event: Any, prices: Mapping[int, Any]) -> Any:
    """A row of Compass's own record priced again from the newest prices read, by the one pricing of a drop -
    as the record's rows are priced every time a day is read (block 34, section 8: a past day kept ready).  A
    row of Black Box's archive keeps Black Box's price (its archive's own, with the vendor's); a row priced as
    a thing that cannot be sold stays so (``tradable`` False: the vendor's price alone)."""
    from dataclasses import replace

    if getattr(event, "source", "") != COMPASS or event.entity_kind != "item" or event.entity_id is None:
        return event
    price = prices.get(int(event.entity_id)) if event.tradable else None
    priced = drop_price(tradable=event.tradable, buy=getattr(price, "buy_price", None),
                        sell=getattr(price, "sell_price", None), vendor=event.vendor_copper)
    return replace(event, unit_price_copper=priced.unit, price_basis=priced.basis, sell_copper=priced.sell)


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
           "explain_coin", "measure", "FROM_THE_GAME", "FROM_A_PACKET", "FROM_THE_GAME_READING", "FROM_A_READING",
           "RECONNECT_SECONDS", "READING_SECONDS", "HOLD_SECONDS", "Reading", "place", "placed", "WAIT",
           "fill_maps", "NO_READING_BEFORE", "NO_READING_AFTER", "A_MAP_CHANGE"]
