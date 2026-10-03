"""The ground height of a point, from his own recorded positions (block 43, section 2; THE list item 192, Compass's half).

A waypoint has no height in the game's map data, so the overlay's column for an appointment stood at HIS height: in a
place with several levels it went through the floor (item 192).  His recorded positions carry the height - Mumble's y,
up, in metres - and he arrives on waypoints: the facts of 2 October found a recorded position within 0.04 m of every
waypoint they measured, and 305 within 10 m of Bastion of the Natural Waypoint in Amnytas, their heights spread over
0.58 m.  So, ONE READING:

    the ground height near (x, z) on map M = the MEDIAN height of his recorded positions within 5 m of (x, z),
    else within 10 m; none within 10 m = no height - never a guess.

Never the mean, never further: past 10 m the heights spread over tens of metres (mounts in the air, other levels).

The positions record (:mod:`compass.maps.position`) is two kinds of day file under the state's ``positions`` folder:
``<UTC day>.jsonl`` (the rows the recorder heard) and ``own/<PC>/<UTC day>.jsonl`` (the playing PC's own track).  It
is READ ONCE - in the background, the first time a height is asked - one row per PC and second (a PC's own rows first,
as :func:`compass.maps.own.read_track` keeps them), and kept in memory per map in 10 m squares.  What is added after
that is read at most once a minute, its new tail only; a file written anew is read again whole.  Nothing here writes.
"""

from __future__ import annotations

import json
import math
import threading
import time
from array import array
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any, Callable

from .position import folder_of

#: The two circles a height is asked of, the nearer first.
NEAR_M: tuple[float, ...] = (5.0, 10.0)
#: The squares the positions are kept in: a 10 m circle lies within the 3 x 3 squares around its square.
SQUARE_M = 10.0
#: How often the lines added since the read are read.
TOP_UP_SECONDS = 60.0
_DAY = "????-??-??.jsonl"


@dataclass(frozen=True)
class Ground:
    """A ground height: the median of how many recorded positions, within how far, and how far apart their heights
    lie (the highest less the lowest)."""

    y_m: float
    positions: int
    within_m: float
    spread_m: float

    def to_dict(self) -> dict[str, Any]:
        return {"positions": self.positions, "within_m": self.within_m, "spread_m": round(self.spread_m, 2)}


def _a_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


class GroundReading:
    """His recorded positions, by map, for one question: :meth:`near`."""

    def __init__(self, state_dir: str | Path, *, clock: Callable[[], float] = time.monotonic,
                 top_up_seconds: float = TOP_UP_SECONDS) -> None:
        self.folder = folder_of(state_dir)
        self.clock = clock
        self.top_up_seconds = float(top_up_seconds)
        self._lock = threading.Lock()
        self._squares: dict[int, dict[tuple[int, int], array]] = {}
        #: Per file read: where its last whole line ended, and the file's size then.
        self._read_to: dict[Path, int] = {}
        #: The keys (PC, second) already held, for the days still being written (the newest two).
        self._held: dict[str, set[tuple[str, str]]] = {}
        self._started = False
        self._ready = threading.Event()
        self._topped_at = 0.0
        #: What reading it cost: files, bytes, rows kept, rows passed over (a PC's second held already), seconds.
        self.cost: dict[str, Any] = {}

    # -- reading -------------------------------------------------------------------------

    def start(self) -> None:
        """Read the record in the background (once); a height asked before it is read is no height."""
        with self._lock:
            if self._started:
                return
            self._started = True
        threading.Thread(target=self._read_all, name="compass-ground-reading", daemon=True).start()

    def read_now(self) -> None:
        """Read the record here and now (a truth, a test): the same reading :meth:`start` does."""
        with self._lock:
            self._started = True
        self._read_all()

    @property
    def ready(self) -> bool:
        return self._ready.is_set()

    def _files_of_day(self, day: str) -> list[tuple[Path, bool]]:
        """A day's files, a PC's own track first."""
        own = sorted((self.folder / "own").glob(f"*/{day}")) if (self.folder / "own").is_dir() else []
        heard = self.folder / day
        return [(path, True) for path in own] + ([(heard, False)] if heard.is_file() else [])

    def _days(self) -> list[str]:
        names = {path.name for path in self.folder.glob(_DAY)}
        if (self.folder / "own").is_dir():
            names |= {path.name for path in (self.folder / "own").glob(f"*/{_DAY}")}
        return sorted(names)

    def _read_all(self) -> None:
        started = self.clock()
        squares: dict[int, dict[tuple[int, int], array]] = {}
        read_to: dict[Path, int] = {}
        held: dict[str, set[tuple[str, str]]] = {}
        totals = {"files": 0, "bytes": 0, "rows": 0, "passed over": 0}
        days = self._days()
        try:
            for day in days:
                seen: set[tuple[str, str]] = set()
                for path, _ in self._files_of_day(day):
                    self._read_file(path, 0, seen, squares, read_to, totals)
                if day in days[-2:]:
                    held[day] = seen
        except OSError:
            pass
        with self._lock:
            self._squares, self._read_to, self._held = squares, read_to, held
            self._topped_at = self.clock()
            self.cost = {**totals, "days": len(days), "seconds": round(self.clock() - started, 3),
                         "maps": len(squares)}
        self._ready.set()

    @staticmethod
    def _read_file(path: Path, start: int, seen: set[tuple[str, str]],
                   squares: dict[int, dict[tuple[int, int], array]], read_to: dict[Path, int],
                   totals: dict[str, int]) -> None:
        try:
            with path.open("rb") as handle:
                handle.seek(start)
                data = handle.read()
        except OSError:
            return
        end = data.rfind(b"\n")
        if end < 0:
            read_to[path] = start
            return
        totals["files"] += 1 if start == 0 else 0
        totals["bytes"] += end + 1
        read_to[path] = start + end + 1
        for line in data[:end].split(b"\n"):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            spot = row.get("position") if isinstance(row, dict) else None
            if not isinstance(spot, dict):
                continue
            map_id, x, y, z = spot.get("map_id"), _a_number(spot.get("x")), _a_number(spot.get("y")), \
                _a_number(spot.get("z"))
            if not isinstance(map_id, int) or isinstance(map_id, bool) or x is None or y is None or z is None:
                continue
            key = (str(spot.get("machine") or "").upper(), str(spot.get("at") or row.get("arrived_at") or "")[:19])
            if key[1] and key in seen:
                totals["passed over"] += 1
                continue
            seen.add(key)
            square = (math.floor(x / SQUARE_M), math.floor(z / SQUARE_M))
            squares.setdefault(map_id, {}).setdefault(square, array("d")).extend((x, z, y))
            totals["rows"] += 1

    def _top_up(self) -> None:
        """The lines added since the read, their new tail only; a file written anew (shorter than what was read of
        it) is read again whole - and the reading with it, as every row of it may have moved."""
        if self.clock() - self._topped_at < self.top_up_seconds:
            return
        with self._lock:
            self._topped_at = self.clock()
            read_to = self._read_to
            if any(path.is_file() and path.stat().st_size < upto for path, upto in read_to.items()):
                rewritten = True
            else:
                rewritten = False
        if rewritten:
            self._read_all()
            return
        totals = {"files": 0, "bytes": 0, "rows": 0, "passed over": 0}
        days = self._days()
        with self._lock:
            for day in days[-2:]:
                seen = self._held.setdefault(day, set())
                for path, _ in self._files_of_day(day):
                    start = self._read_to.get(path, 0)
                    try:
                        size = path.stat().st_size
                    except OSError:
                        continue
                    if size > start:
                        self._read_file(path, start, seen, self._squares, self._read_to, totals)
            for day in list(self._held):
                if day not in days[-2:]:
                    del self._held[day]
            self.cost["rows added since"] = int(self.cost.get("rows added since") or 0) + totals["rows"]

    # -- the one question ----------------------------------------------------------------

    def near(self, map_id: int | None, x_m: float, z_m: float) -> Ground | None:
        """The ground height near (x, z) on this map, or None: not read yet (the read is started), no position of
        his within 10 m, or no map."""
        if map_id is None:
            return None
        if not self.ready:
            self.start()
            return None
        self._top_up()
        with self._lock:
            squares = self._squares.get(int(map_id)) or {}
            sx, sz = math.floor(x_m / SQUARE_M), math.floor(z_m / SQUARE_M)
            found: list[tuple[float, float]] = []
            for dx in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    kept = squares.get((sx + dx, sz + dz))
                    if not kept:
                        continue
                    for at in range(0, len(kept), 3):
                        far = math.hypot(kept[at] - x_m, kept[at + 1] - z_m)
                        if far <= NEAR_M[-1]:
                            found.append((far, kept[at + 2]))
        for within in NEAR_M:
            heights = [y for far, y in found if far <= within]
            if heights:
                return Ground(y_m=float(median(heights)), positions=len(heights), within_m=within,
                              spread_m=max(heights) - min(heights))
        return None

    def any_within(self, map_id: int | None, x_m: float, z_m: float, metres: float) -> bool:
        """Whether a position of his lies within ``metres`` across of (x, z) on this map (block 44, section 3: a
        waypoint is his once he has been within 30 m of it - since the network was built, too).  False before the
        record is read (the read is started)."""
        if map_id is None:
            return False
        if not self.ready:
            self.start()
            return False
        self._top_up()
        reach = int(metres / SQUARE_M) + 1
        sx, sz = math.floor(x_m / SQUARE_M), math.floor(z_m / SQUARE_M)
        with self._lock:
            squares = self._squares.get(int(map_id)) or {}
            for dx in range(-reach, reach + 1):
                for dz in range(-reach, reach + 1):
                    kept = squares.get((sx + dx, sz + dz))
                    if not kept:
                        continue
                    for at in range(0, len(kept), 3):
                        if math.hypot(kept[at] - x_m, kept[at + 1] - z_m) <= metres:
                            return True
        return False


__all__ = ["Ground", "GroundReading", "NEAR_M", "SQUARE_M", "TOP_UP_SECONDS"]
