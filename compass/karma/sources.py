"""What the diminishing-returns study reads (block DR1, section 2), read as the files grow.

* the positions record and the own tracks, by compass.maps.own.read_track's rule - a machine's own
  rows first for the seconds they cover, the rows the recorder heard for the rest - every day on
  this PC's disk;
* the karma record (section 1): the master - DEDICATED-PC's own state, or a viewer's copy of it -
  and, on the PC he plays on, the add-on's own day files for this PC's own lines, so a kill is on
  the tab the moment the add-on writes it;
* the drop record - this PC's own lines and the merged one DEDICATED-PC publishes, the Drops tab's
  rule - and Black Box's archive before it: every Karmic Retribution and every Karma that came in,
  one row per drop (compass.drops.joined_with_the_record's rule);
* the game's own lists in his reference: the maps, item 86374 and the Karma currency; and his
  characters record for the names as the game spells them.

Every file is followed by the one follower rule (compass.follow): a file that grows is read from
where the reading stopped, and a file written anew is read again whole.  Nothing here writes.
"""

from __future__ import annotations

import bisect
import collections
import datetime as _dt
import gzip
import json
import os
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..follow import Place, follow
from .record import ADDON, DAY_GLOB, day_files, raw_of

#: Karmic Retribution: the Masterwork one, the item that drops on the five maps; the other seven
#: items of that name are the map bonuses and the 50 and 100 karma kinds (the block's FACT).
KR_ITEM = 86374
#: The wallet's Karma.
KARMA = 2
#: What a placeholder name the add-on writes for a species it has no name for looks like: "ch27033-5399".
PLACEHOLDER = "ch"


def _ts(stamp: Any) -> float | None:
    """A UTC stamp ("2026-09-27T21:41:58.674Z", seven digits of fraction and "+00:00", or none) as unix
    seconds; None when it does not read."""
    text = str(stamp or "").strip()
    if not text:
        return None
    text = text.replace("Z", "+00:00")
    if len(text) > 32 and "." in text:
        # Seven digits of fraction (the drop record's): Python reads six.
        head, _, rest = text.partition(".")
        digits = "".join(ch for ch in rest if ch.isdigit())
        zone = rest[len(digits):]
        text = f"{head}.{digits[:6]}{zone}"
    try:
        found = _dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if found.tzinfo is None:
        found = found.replace(tzinfo=_dt.timezone.utc)
    return found.timestamp()


def is_placeholder(name: Any) -> bool:
    """A name the add-on made up for a species it has no name for ("ch27033-5399"), or none at all."""
    said = str(name or "")
    return not said or said.startswith(PLACEHOLDER)


class _Followed:
    """One append-only file, read as it grows: its new whole lines each time."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self.place = Place()

    def read(self) -> tuple[list[bytes], bool]:
        """(the new whole lines, whether the file was written anew and these are all of it)."""
        self.place, taken = follow(self.path, self.place, whole_when_replaced=True)
        return taken.lines, taken.replaced


# ---------------------------------------------------------------- positions --

@dataclass(frozen=True, slots=True)
class Reading:
    t: float
    map_id: int | None
    in_combat: bool
    own: bool


class _Track:
    """One folder of positions: its day files (``<folder>/<day>.jsonl``, what was heard) and the own
    tracks under it (``<folder>/own/<MACHINE>/<day>.jsonl``), one reading per machine and second -
    the own row where there is one (compass.maps.own.read_track's rule)."""

    def __init__(self, folder: str | os.PathLike[str]) -> None:
        from ..maps.own import OWN_DIRNAME

        self.folder = Path(folder)
        self.own_root = self.folder / OWN_DIRNAME
        self._files: dict[Path, _Followed] = {}
        self._by_key: dict[tuple[str, str], tuple[str, Reading]] = {}
        self._chars: dict[str, dict[tuple[str, str], Reading]] = collections.defaultdict(dict)
        self._arrays: dict[str, tuple[list[float], list[int | None], list[bool]]] = {}
        self._dirty: set[str] = set()
        #: How often each character's readings changed, and how often everything was read again: what
        #: tells ``Positions`` its joined arrays are old.
        self.changed: dict[str, int] = collections.defaultdict(int)
        self.rebuilt = 0
        #: The newest reading's time, of any character (unix seconds): the copy's last line.
        self.last: float | None = None
        self._lock = threading.Lock()

    def _paths(self) -> list[tuple[Path, bool]]:
        found = [(path, False) for path in day_files(self.folder)]
        if self.own_root.is_dir():
            for machine_dir in sorted(p for p in self.own_root.iterdir() if p.is_dir()):
                found += [(path, True) for path in day_files(machine_dir)]
        return found

    def refresh(self) -> int:
        """Read what grew; returns how many readings were taken in."""
        taken = 0
        with self._lock:
            again = False
            for path, own in self._paths():
                followed = self._files.get(path)
                if followed is None:
                    followed = self._files[path] = _Followed(path)
                lines, replaced = followed.read()
                if replaced and followed.place.where and self._by_key:
                    again = True                       # a day file written anew: everything again
                    break
                taken += self._take(lines, own)
            if again:
                self._files.clear()
                self._by_key.clear()
                self._chars.clear()
                self._arrays.clear()
                self._dirty.clear()
                self.last = None
                self.rebuilt += 1
                for path, own in self._paths():
                    followed = self._files[path] = _Followed(path)
                    lines, _ = followed.read()
                    taken += self._take(lines, own)
        return taken

    def _take(self, lines: Iterable[bytes], own: bool) -> int:
        taken = 0
        for raw in lines:
            if b'"position"' not in raw:
                continue
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            said = row.get("position") if isinstance(row, dict) else None
            if not isinstance(said, dict):
                continue
            character = str(said.get("character") or "")
            stamp = said.get("at") or row.get("arrived_at")
            t = _ts(stamp)
            if not character or t is None:
                continue
            key = (str(said.get("machine") or "").upper(), str(stamp)[:19])
            reading = Reading(t, said.get("map_id"), bool((said.get("ui") or {}).get("in_combat")), own)
            held = self._by_key.get(key)
            if held is not None and (held[1].own or not own):
                continue                                  # the first row of a second stays; own over heard
            if held is not None and held[0] != character:
                self._chars[held[0]].pop(key, None)
                self._dirty.add(held[0])
                self.changed[held[0]] += 1
            self._by_key[key] = (character, reading)
            self._chars[character][key] = reading
            self._dirty.add(character)
            self.changed[character] += 1
            if self.last is None or t > self.last:
                self.last = t
            taken += 1
        return taken

    def arrays(self, character: str) -> tuple[list[float], list[int | None], list[bool]]:
        """(times, maps, in combat) of one character's readings, oldest first."""
        with self._lock:
            if character in self._dirty or character not in self._arrays:
                rows = sorted(self._chars.get(character, {}).values(), key=lambda r: r.t)
                self._arrays[character] = ([r.t for r in rows], [r.map_id for r in rows], [r.in_combat for r in rows])
                self._dirty.discard(character)
            return self._arrays[character]

    def characters(self) -> list[str]:
        with self._lock:
            return sorted(name for name, rows in self._chars.items() if rows)


class Positions:
    """Every reading of every character this PC reads.

    DEDICATED-PC reads its own state: the positions record (``state/positions/<day>.jsonl``, what
    its recorder heard) and the tracks its merge took from the other PCs
    (``state/positions/own/<MACHINE>/<day>.jsonl``), one reading per machine and second - the own
    row where there is one (compass.maps.own.read_track's rule).

    The PC he plays on reads the same track (block DR2, section 1): DEDICATED-PC's, as the mirror
    carries it and its local copy keeps it (``record``: the copy's ``state/positions``, today and
    the last 14 days), and its own live track only for the readings newer than the copy's last
    line.  Its own readings are in the copy too, once merged, so a reading is counted once: the
    copy's line wins, and its own track fills only after the copy's last moment - away from home
    (the mirror out of reach) the copy stays as it was and its own track goes on."""

    def __init__(self, state_dir: str | os.PathLike[str], *, record: str | os.PathLike[str] | None = None) -> None:
        from ..maps.position import folder_of

        self.folder = folder_of(state_dir)
        self.live = _Track(self.folder)
        self.own_root = self.live.own_root
        self.record = _Track(record) if record is not None else None
        self._joined: dict[str, tuple[Any, tuple[list[float], list[int | None], list[bool]]]] = {}
        self._lock = threading.Lock()

    def refresh(self) -> int:
        """Read what grew; returns how many readings were taken in."""
        taken = self.live.refresh()
        if self.record is not None:
            taken += self.record.refresh()
        return taken

    def copy_last(self) -> float | None:
        """The copy's last line (unix seconds); None where this PC reads no copy, or it holds none."""
        return self.record.last if self.record is not None else None

    def arrays(self, character: str) -> tuple[list[float], list[int | None], list[bool]]:
        """(times, maps, in combat) of one character's readings, oldest first."""
        if self.record is None:
            return self.live.arrays(character)
        record, live = self.record, self.live
        mark = (record.rebuilt, record.changed.get(character, 0), record.last,
                live.rebuilt, live.changed.get(character, 0))
        with self._lock:
            held = self._joined.get(character)
            if held is not None and held[0] == mark:
                return held[1]
        times, maps, combat = record.arrays(character)
        own_times, own_maps, own_combat = live.arrays(character)
        start = bisect.bisect_right(own_times, record.last) if record.last is not None else 0
        joined = (times + own_times[start:], maps + own_maps[start:], combat + own_combat[start:])
        with self._lock:
            self._joined[character] = (mark, joined)
        return joined

    def characters(self) -> list[str]:
        names = set(self.live.characters())
        if self.record is not None:
            names |= set(self.record.characters())
        return sorted(names)

    def newest(self, as_of: float) -> tuple[str, float, int | None] | None:
        """The newest reading at or before ``as_of``, whoever it belongs to: (character, t, map)."""
        best: tuple[str, float, int | None] | None = None
        for character in self.characters():
            times, maps, _ = self.arrays(character)
            i = bisect.bisect_right(times, as_of) - 1
            if i >= 0 and (best is None or times[i] > best[1]):
                best = (character, times[i], maps[i])
        return best


# ---------------------------------------------------------------- the karma record --

@dataclass(frozen=True, slots=True)
class Kill:
    t: float
    species: int
    name: str


class Karma:
    """The karma record as this PC reads it (section 1): the master's day files and, on the PC he
    plays on, the add-on's own day files for this PC's own lines - the master holds a prefix of
    them, taken a minute or more ago, so the add-on's own file is read in its place for every
    day it still has.  Section 3's lines of ArcDPS's saved logs come from the master."""

    def __init__(self, master: str | os.PathLike[str] | None, *, addon: str | os.PathLike[str] | None = None,
                 machine: str = "") -> None:
        self.master = Path(master) if master else None
        self.addon = Path(addon) if addon else None
        self.machine = str(machine or "").upper()
        self._files: dict[Path, _Followed] = {}
        self._lock = threading.Lock()
        self._clear()

    def _clear(self) -> None:
        #: The add-on's kills (tagged lines with the killing blow), by character.
        self.addon_kills: dict[str, list[Kill]] = collections.defaultdict(list)
        #: ArcDPS's saved-log kills, by character, in the order the logs were read.
        self.log_kills: dict[str, list[tuple[float, int, str, str, int]]] = collections.defaultdict(list)
        #: Species names: ArcDPS's (from every creature in a saved log), the add-on's.
        self.log_names: dict[int, str] = {}
        self.addon_names: dict[int, str] = {}
        #: The first line the add-on wrote, anywhere (unix seconds).
        self.addon_first: float | None = None
        #: The saved logs read, by name: (size, character).
        self.logs: dict[str, tuple[int, str]] = {}
        self.unreadable = 0
        self._dirty: set[str] = set()

    def _own_days(self) -> set[str]:
        return {path.name for path in day_files(self.addon)} if self.addon is not None else set()

    def refresh(self) -> int:
        with self._lock:
            own_days = self._own_days()
            paths: list[tuple[Path, str]] = [(path, "master") for path in day_files(self.master)]
            paths += [(path, "own") for path in day_files(self.addon)]
            again = False
            reads: list[tuple[Path, str, list[bytes]]] = []
            for path, what in paths:
                followed = self._files.get(path)
                if followed is None:
                    followed = self._files[path] = _Followed(path)
                lines, replaced = followed.read()
                if replaced and followed.place.where and self._seen_any:
                    again = True
                    break
                reads.append((path, what, lines))
            if again:
                self._files.clear()
                self._clear()
                reads = []
                for path, what in paths:
                    followed = self._files[path] = _Followed(path)
                    reads.append((path, what, followed.read()[0]))
            taken = 0
            for path, what, lines in reads:
                taken += self._take(lines, what == "own", path.name in own_days)
            for character in self._dirty:
                self.addon_kills[character].sort(key=lambda k: k.t)
            self._dirty.clear()
            return taken

    @property
    def _seen_any(self) -> bool:
        return bool(self.addon_kills or self.log_kills or self.addon_first is not None or self.logs)

    def _take(self, lines: Iterable[bytes], own: bool, day_is_own: bool) -> int:
        from .record import SAVED_KILL, SAVED_LOG

        taken = 0
        for raw in lines:
            if own:
                self._addon(raw)
                taken += 1
                continue
            try:
                row = json.loads(raw)
            except ValueError:
                self.unreadable += 1
                continue
            if not isinstance(row, dict):
                continue
            kind = row.get("kind")
            if kind == ADDON:
                if day_is_own and str(row.get("machine") or "").upper() == self.machine:
                    continue                         # this PC's own line: its own file is read instead
                self._addon(raw_of(row))
            elif kind == SAVED_LOG:
                self.logs[str(row.get("log") or "")] = (int(row.get("log_size") or 0), str(row.get("character") or ""))
                for sid, name in (row.get("names") or {}).items():
                    sid = int(sid)
                    held = self.log_names.get(sid)
                    if held is None or (held.startswith(PLACEHOLDER) and not str(name).startswith(PLACEHOLDER)):
                        self.log_names[sid] = str(name)
            elif kind == SAVED_KILL:
                character = str(row.get("character") or "")
                t = row.get("t")
                if character and isinstance(t, (int, float)):
                    self.log_kills[character].append((float(t), int(row.get("species") or 0), str(row.get("name") or ""),
                                                      str(row.get("log") or ""), int(row.get("agent") or 0)))
            taken += 1
        return taken

    def _addon(self, raw: bytes) -> None:
        if b'"kind"' not in raw:
            self.unreadable += 1
            return
        try:
            line = json.loads(raw)
        except ValueError:
            self.unreadable += 1                        # counted, never guessed at
            return
        if not isinstance(line, dict):
            return
        t = _ts(line.get("t"))
        if t is not None and (self.addon_first is None or t < self.addon_first):
            self.addon_first = t
        kind = line.get("kind")
        if kind == "tagged" and line.get("killing_blow") and line.get("character") and t is not None:
            character = str(line["character"])
            self.addon_kills[character].append(Kill(t, int(line.get("species") or 0), str(line.get("name") or "")))
            self._dirty.add(character)
        elif kind == "creature" and line.get("species") is not None:
            sid = int(line["species"])
            if sid not in self.addon_names and not is_placeholder(line.get("name")):
                self.addon_names[sid] = str(line["name"])


# ---------------------------------------------------------------- the drops --

@dataclass(frozen=True, slots=True, order=True)
class Drop:
    t: float
    character: str
    q: int


def _event_key(character: str, at7: str, kind: str, entity_id: int, delta: int) -> str:
    from ..droprecord import event_key

    return event_key(character, at7, kind, entity_id, delta)


class Drops:
    """Every Karmic Retribution and every Karma that came into his account, one row per drop:
    the drop record - this PC's own lines and the merged record DEDICATED-PC publishes, a line
    in both being this PC's own (the Drops tab's rule) - folded the drop record's way
    (compass.droprecord.fold), and Black Box's archive before it, its rows beyond as many as the
    record holds of the same drop (compass.drops.joined_with_the_record's rule); a move is never
    a drop, and only what came in counts."""

    def __init__(self, record_paths: Sequence[str | os.PathLike[str]], archive_path: str | os.PathLike[str] | None) -> None:
        self.paths = [Path(p) for p in record_paths if p]
        self.archive_path = Path(archive_path) if archive_path else None
        self._files: dict[Path, _Followed] = {}
        self._lines: dict[Path, list[dict[str, Any]]] = {}
        self._archive_mark: Any = None
        self._archive: tuple[list[Any], list[Any]] = ([], [])
        self.archive_problem = ""
        self._lock = threading.Lock()
        self.kr: list[Drop] = []
        self.karma: list[Drop] = []
        self._by_character: dict[str, list[Drop]] = {}
        self._karma_by_character: dict[str, list[Drop]] = {}

    def refresh(self) -> bool:
        """Read what grew; True when anything did."""
        from ..droprecord import DROP

        moved = False
        with self._lock:
            for path in self.paths:
                followed = self._files.get(path)
                if followed is None:
                    followed = self._files[path] = _Followed(path)
                lines, replaced = followed.read()
                if replaced:
                    self._lines[path] = []
                    moved = True
                kept = self._lines.setdefault(path, [])
                for raw in lines:
                    if b"[86374," not in raw and b"[2," not in raw:
                        continue
                    try:
                        row = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(row, dict) and row.get("kind") == DROP:
                        kept.append(row)
                        moved = True
            mark = self._archive_stat()
            if mark != self._archive_mark:
                self._archive_mark = mark
                self._archive = self._read_archive()
                moved = True
            if moved or not self.kr:
                self._join()
        return moved

    def _archive_stat(self) -> Any:
        if self.archive_path is None:
            return None
        try:
            stat = self.archive_path.stat()
        except OSError:
            return None
        return (stat.st_size, stat.st_mtime_ns)

    def _read_archive(self) -> tuple[list[Any], list[Any]]:
        if self.archive_path is None or self._archive_mark is None:
            return [], []
        from ..blackbox import Archive

        try:
            archive = Archive(self.archive_path)
            self.archive_problem = ""
            return archive.item_events([KR_ITEM]), archive.currency_events([KARMA])
        except Exception as exc:                        # noqa: BLE001 - an archive that will not read is said
            self.archive_problem = f"Black Box's archive could not be read ({exc})"
            return [], []

    def _join(self) -> None:
        from ..droprecord import fold

        own = self._lines.get(self.paths[0], []) if self.paths else []
        keys = {str(line.get("key")) for line in own}
        lines = list(own)
        for path in self.paths[1:]:
            lines += [line for line in self._lines.get(path, []) if str(line.get("key")) not in keys]
        folded = fold(lines)
        record_kr: list[tuple[str, str, int]] = []
        record_karma: list[tuple[str, str, int]] = []
        for drop in folded:
            at = str(drop.get("at") or "")
            character = str(drop.get("character") or "")
            for entity, delta in drop.get("items") or ():
                if int(entity) == KR_ITEM:
                    record_kr.append((at, character, int(delta)))
            for entity, delta in drop.get("currencies") or ():
                if int(entity) == KARMA:
                    record_karma.append((at, character, int(delta)))
        items, currencies = self._archive
        self.kr = self._joined(record_kr, [e for e in items if e.entity_id == KR_ITEM], "item", KR_ITEM)
        self.karma = self._joined(record_karma, [e for e in currencies if e.entity_id == KARMA], "currency", KARMA)
        self._by_character = _by_character(self.kr)
        self._karma_by_character = _by_character(self.karma)

    @staticmethod
    def _joined(record: list[tuple[str, str, int]], archive: list[Any], kind: str, entity: int) -> list[Drop]:
        held = collections.Counter(_event_key(ch, at, kind, entity, d) for at, ch, d in record)
        seen: collections.Counter = collections.Counter()
        out: list[Drop] = []
        for event in archive:
            key = _event_key(event.character, event.occurred_at, kind, entity, int(event.quantity))
            seen[key] += 1
            if seen[key] > held.get(key, 0) and not event.is_move and int(event.quantity) > 0:
                t = _ts(event.occurred_at)
                if t is not None:
                    out.append(Drop(t, event.character, int(event.quantity)))
        for at, character, delta in record:
            t = _ts(at)
            if delta > 0 and t is not None:
                out.append(Drop(t, character, delta))
        return sorted(out)

    def kr_of(self, character: str) -> list[Drop]:
        return self._by_character.get(character, [])

    def karma_of(self, character: str) -> list[Drop]:
        return self._karma_by_character.get(character, [])


def _by_character(drops: Iterable[Drop]) -> dict[str, list[Drop]]:
    out: dict[str, list[Drop]] = collections.defaultdict(list)
    for drop in drops:
        out[drop.character].append(drop)
    return dict(out)


# ---------------------------------------------------------------- the game's lists --

class Reference:
    """The game's own lists in his reference: every map's name and type, item 86374 as the game
    describes it, the Karma currency; read again when the map list changes (a game update)."""

    def __init__(self, reference_dir: str | os.PathLike[str] | None, *,
                 item: Callable[[int], Any] | None = None, currency: Callable[[int], Any] | None = None) -> None:
        self.dir = Path(reference_dir) if reference_dir else None
        self._item = item
        self._currency = currency
        self._maps_mark: Any = None
        self.map_names: dict[int, str] = {}
        self.map_types: dict[int, str] = {}
        self._kr: dict[str, Any] | None = None
        self._karma: dict[str, Any] | None = None

    def maps_path(self) -> Path | None:
        return self.dir / "api-maps" / "maps.jsonl" if self.dir is not None else None

    def refresh(self) -> bool:
        """The map list read again when it changed; True when it did."""
        path = self.maps_path()
        try:
            stat = path.stat() if path is not None else None
        except OSError:
            stat = None
        mark = (stat.st_size, stat.st_mtime_ns) if stat is not None else None
        if mark == self._maps_mark:
            return False
        self._maps_mark = mark
        names: dict[int, str] = {}
        types: dict[int, str] = {}
        if path is not None and mark is not None:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("id") is not None:
                    # The game's list carries two WvW names with a leading space (" Alpine
                    # Borderlands"): a name is printed without a leading, trailing or double space
                    # (block 34, section 2).
                    names[int(row["id"])] = " ".join(str(row.get("name") or "").split())
                    types[int(row["id"])] = str(row.get("type") or "")
        self.map_names, self.map_types = names, types
        return True

    def kr_item(self) -> dict[str, Any]:
        """Item 86374 as the game says it: its name, description, icon and rarity."""
        if self._kr is None:
            self._kr = self._row("api-items", "items.jsonl", KR_ITEM, self._item)
        return self._kr

    def karma_currency(self) -> dict[str, Any]:
        if self._karma is None:
            self._karma = self._row("api-currencies", "currencies.jsonl", KARMA, self._currency)
        return self._karma

    def _row(self, folder: str, name: str, wanted: int, asked: Callable[[int], Any] | None) -> dict[str, Any]:
        if asked is not None:
            found = asked(wanted)
            if found is not None:
                if isinstance(found, Mapping):
                    return dict(found)
                return {key: getattr(found, key, None) for key in ("id", "name", "description", "icon", "rarity")}
        if self.dir is None:
            return {}
        path = self.dir / folder / name
        mark = str(wanted).encode()
        try:
            with path.open("rb") as handle:
                for raw in handle:
                    if mark not in raw:
                        continue
                    try:
                        row = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(row, dict) and row.get("id") == wanted:
                        return row
        except OSError:
            return {}
        return {}


def fold_accents(name: str) -> str:
    """A name without its accents, lower case: "Don Rámón" -> "don ramon"."""
    return "".join(c for c in unicodedata.normalize("NFKD", str(name)) if not unicodedata.combining(c)).lower()


def _account_reads(account_dir: str | os.PathLike[str] | None) -> Iterable[Path]:
    """His account reads, the latest first: day folder by day folder, file by file."""
    if not account_dir:
        return
    root = Path(account_dir)
    try:
        days = sorted((d for d in root.iterdir() if d.is_dir()), key=lambda d: d.name, reverse=True)
    except OSError:
        return
    for day in days:
        try:
            files = sorted(day.glob("*.jsonl.gz"), key=lambda p: p.name, reverse=True)
        except OSError:
            continue
        yield from files


def latest_account_read(account_dir: str | os.PathLike[str] | None) -> str:
    """The name of his latest account read ("2026-09-29/152415-d9cfaa4b.jsonl.gz"), "" when there is none:
    what tells the study his characters record may have moved (a directory listing or two)."""
    for path in _account_reads(account_dir):
        return f"{path.parent.name}/{path.name}"
    return ""


def _characters_row(path: Path) -> list[str] | None:
    """The names of a read's own "characters" row (``{"kind": "area", "area": "characters", "observed": true,
    "names": [...], "count": N}``), or None when the read carries no such row - an account read between
    two reads of his characters, or one whose characters could not be read."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            for line in handle:
                if '"area"' not in line or '"characters"' not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("kind") == "area" and row.get("area") == "characters":
                    names = row.get("names")
                    if row.get("observed") and isinstance(names, list):
                        return [str(name) for name in names]
                    return None
    except (OSError, EOFError):
        return None
    return None


def character_names(account_dir: str | os.PathLike[str] | None) -> list[str]:
    """His characters record (THE CHARACTERS RULE, block 34 section 1; his word of 29 Sep 11:01): every name
    of the "characters" row of his latest account read that carries one - the read holds the whole list
    of his characters, even when one of its character rows is missing - and nothing else.  The reads
    are walked from the latest back only until the first that carries the row: no count of days, no
    count of names, no rule of its own.  No read carries it: no names."""
    for path in _account_reads(account_dir):
        names = _characters_row(path)
        if names is not None:
            return names
    return []


__all__ = ["KR_ITEM", "KARMA", "Positions", "Reading", "Karma", "Kill", "Drops", "Drop", "Reference",
           "fold_accents", "character_names", "latest_account_read", "is_placeholder"]
