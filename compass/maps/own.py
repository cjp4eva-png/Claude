"""The playing PC's own track, and the game-session records (block 16, section 6;
the karma study's holes 2 and 3).

Until this block the track lived only on DEDICATED-PC, written from the packets
it heard - so a recorder or a network outage while he played looked like rest -
and nothing said when the game opened, closed or changed character: the health
words guessed it from packets.  Now the window on the PC he plays on keeps:

* its OWN track, one row a second while the game ticks, the same shape as the
  recorder's rows (compass.maps.position.track_row), under
  ``state/positions/own/<machine>/<UTC date>.jsonl``.  The same layout on both
  PCs: on the playing PC ``state/positions/<date>.jsonl`` is already written by
  that window's own ear from Black Box's packets, and the two are kept apart.
  It travels to DEDICATED-PC through the NAS (compass.local_copy publishes the
  new lines to ``peers/<machine>/positions/``; compass.peers appends them to the
  same path under the recorder's state), and ``read_track`` prefers a machine's
  own rows for the seconds it has and the heard rows otherwise;
* the GAME-SESSION records, a record kind of their own ("game-sessions"):
  "opened" when the block starts ticking, "closed" when it has stopped for 30
  seconds or the game's process is gone, "character" when the identity's name
  changes - each with the machine, the time (UTC, to the second), the character
  and the map at that moment.  Written here and nowhere else, one writer per
  source; they travel the journal's road like every other record of his.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
from pathlib import Path
from typing import Any, Callable, Mapping

from .position import COMPASS, DIRNAME, Position, folder_of, track_row

OWN_DIRNAME = "own"
#: Where a window publishes its own track on the NAS: peers/<MACHINE>/positions/.
TRACK_DIRNAME = "positions"
SESSIONS_FILENAME = "game-sessions.jsonl"
KIND = "game-sessions"
#: A game whose block has not ticked for this long is closed.
CLOSED_AFTER_SECONDS = 30.0
OPENED, CLOSED, CHARACTER = "opened", "closed", "character"
STOPPED = "it stopped for 30 seconds"
PROCESS_GONE = "the game's process is gone"


def own_folder(state_dir: str | Path, machine: str) -> Path:
    return folder_of(state_dir) / OWN_DIRNAME / machine


def own_day_path(state_dir: str | Path, machine: str, when: _dt.datetime) -> Path:
    return own_folder(state_dir, machine) / f"{when.astimezone(_dt.timezone.utc):%Y-%m-%d}.jsonl"


def sessions_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / DIRNAME / SESSIONS_FILENAME


def _second(at: _dt.datetime) -> str:
    return at.astimezone(_dt.timezone.utc).replace(microsecond=0).isoformat()


def append_line(path: Path, row: Mapping[str, Any]) -> None:
    """One whole line at the end of an append-only file; a cut last line is ended first."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(row, allow_nan=False) + "\n").encode("utf-8")
    with path.open("ab") as out:
        size = out.tell()
        if size:
            with path.open("rb") as check:
                check.seek(size - 1)
                if check.read(1) != b"\n":
                    out.write(b"\n")
        out.write(line)


def append_bytes(path: Path, whole: bytes) -> None:
    """Whole lines, already cut to a newline, at the end of an append-only file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as out:
        size = out.tell()
        if size:
            with path.open("rb") as check:
                check.seek(size - 1)
                if check.read(1) != b"\n":
                    out.write(b"\n")
        out.write(whole)


def _when(stamp: Any) -> _dt.datetime | None:
    try:
        taken = _dt.datetime.fromisoformat(str(stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return taken if taken.tzinfo is not None else taken.replace(tzinfo=_dt.timezone.utc)


class OwnRecord:
    """The window's own record of the game on this PC: the track and the sessions."""

    def __init__(self, settings: Any, machine: str, *, log: Any = None,
                 now: Callable[[], _dt.datetime] | None = None,
                 process_alive: Callable[[int], bool] | None = None,
                 started_tick: int | None = None,
                 on_closed: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.settings = settings
        self.state_dir = Path(settings.storage.state_directory)
        self.machine = str(machine or "").upper()
        self.log = log
        self.now = now or (lambda: _dt.datetime.now(tz=_dt.timezone.utc))
        self.process_alive = process_alive or _alive
        #: The game block's tick when the window started, as the window read it
        #: (block 17, section 3c).  A block that still holds that tick is the
        #: last session's, left in the shared memory while the game is shut.
        self.started_tick = started_tick
        #: Told when a session is closed - the game gone by the window's own rule - with the
        #: "closed" record (block DR1, section 6: new creatures onto ArcDPS's list then).
        self.on_closed = on_closed
        self._lock = threading.Lock()
        self.open = False
        self.character = ""
        self.map_id: int | None = None
        self.last_seen: _dt.datetime | None = None
        self.pid = 0
        self.rows = 0
        self._last_second = ""

    def _stale(self, block: Any) -> bool:
        """A block that opens no session: its tick has not moved since the window
        started, or the game's process it names is gone (block 17, section 3c).

        On 23 September at 19:27:08 the window started while the game was shut;
        the shared block still held the last session's values, and an "opened"
        and a "closed: the game's process is gone" were written five seconds
        apart.  Never again: "opened" needs the process alive AND the tick moved.
        """
        if block is None:
            return False
        tick = getattr(block, "ui_tick", None)
        if self.started_tick is not None and tick is not None and int(tick) == int(self.started_tick):
            return True
        pid = int(getattr(block, "process_id", 0) or 0)
        return bool(pid) and not self.process_alive(pid)

    # -- a second the game ticked ----------------------------------------------

    def packet(self, packet: Mapping[str, Any], block: Any = None, at: _dt.datetime | None = None) -> None:
        at = at or _when(packet.get("at")) or self.now()
        position = Position.from_payload(packet, arrived_at=at.isoformat(), heard_from=COMPASS)
        if position is None:
            return
        with self._lock:
            if not self.open and self._stale(block):
                return                              # a stale block writes nothing at all
            second = _second(at)
            if second != self._last_second:
                append_line(own_day_path(self.state_dir, self.machine, at), track_row(position))
                self._last_second = second
                self.rows += 1
            if block is not None:
                self.pid = int(getattr(block, "process_id", 0) or 0) or self.pid
            if not self.open:
                self.open = True
                self.character = position.character
                self._record(OPENED, at, position.character, position.map_id)
            elif position.character != self.character:
                was, self.character = self.character, position.character
                self._record(CHARACTER, at, position.character, position.map_id, was=was)
            self.map_id = position.map_id
            self.last_seen = at

    # -- a second it did not ----------------------------------------------------

    def quiet(self, now: _dt.datetime | None = None) -> None:
        now = now or self.now()
        with self._lock:
            if not self.open or self.last_seen is None:
                return
            gone = bool(self.pid) and not self.process_alive(self.pid)
            if not gone and (now - self.last_seen).total_seconds() < CLOSED_AFTER_SECONDS:
                return
            self.open = False
            row = self._record(CLOSED, self.last_seen, self.character, self.map_id,
                               because=PROCESS_GONE if gone else STOPPED)
        if self.on_closed is not None and row is not None:
            try:
                self.on_closed(row)
            except Exception as exc:  # noqa: BLE001 - what the closing sets going is never a crash here
                if self.log is not None:
                    self.log.warning("what follows the game's closing could not start: %s", exc)

    # -- the record ---------------------------------------------------------------

    def _record(self, kind: str, at: _dt.datetime, character: str, map_id: int | None, *,
                was: str = "", because: str = "") -> dict[str, Any] | None:
        from .. import records

        row: dict[str, Any] = {"kind": kind, "machine": self.machine, "at": _second(at),
                               "character": character, "map_id": map_id}
        if kind == CHARACTER:
            row["from"], row["to"] = was, character
        if because:
            row["because"] = because
        try:
            records.append_records(sessions_path(self.state_dir), [row], kind=KIND, settings=self.settings,
                                   log=self.log, machine=self.machine)
        except Exception as exc:  # noqa: BLE001 - a record that will not write is said, never a crash
            if self.log is not None:
                self.log.warning("the game-session record could not be written: %s", exc)
            return row
        if self.log is not None:
            self.log.info("game %s %s", kind, json.dumps(row))
        return row


def _alive(pid: int) -> bool:
    from ..processes import look_at

    try:
        return look_at(pid) is not None
    except Exception:  # noqa: BLE001 - a process that cannot be asked is taken as there
        return True


def read_sessions(state_dir: str | Path) -> list[dict[str, Any]]:
    """Every game-session record, oldest first."""
    path = sessions_path(state_dir)
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("kind") in (OPENED, CLOSED, CHARACTER):
            rows.append(row)
    return sorted(rows, key=lambda r: str(r.get("at") or ""))


def read_track(state_dir: str | Path, day: str) -> list[dict[str, Any]]:
    """One UTC day of the track, every machine, one row per machine and second.

    A machine's OWN rows (the window on that PC wrote them from the game's own
    block) are preferred for the seconds they cover, and the rows the recorder
    heard fill the rest: nothing merged away, nothing counted twice.  ``day`` is
    "2026-09-23".  Oldest first.
    """
    from .position import folder_of

    def rows_in(path: Path) -> list[dict[str, Any]]:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        found = []
        for line in text.splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and isinstance(row.get("position"), dict):
                found.append(row)
        return found

    def key(row: Mapping[str, Any]) -> tuple[str, str]:
        second = str(row.get("position", {}).get("at") or row.get("arrived_at") or "")[:19]
        # One PC under either spelling (block 17, section 3b).
        return str(row.get("position", {}).get("machine") or "").upper(), second

    own_root = folder_of(state_dir) / OWN_DIRNAME
    kept: dict[tuple[str, str], dict[str, Any]] = {}
    if own_root.is_dir():
        for machine_dir in sorted(own_root.iterdir()):
            for row in rows_in(machine_dir / f"{day}.jsonl"):
                kept.setdefault(key(row), row)
    for row in rows_in(folder_of(state_dir) / f"{day}.jsonl"):
        kept.setdefault(key(row), row)
    return sorted(kept.values(), key=lambda row: key(row)[1])


#: The health words the records answer, when there are any.
RUNNING = "game running on {machine} since {clock}"
LAST_SEEN = "game last seen on {machine} at {clock}"


def _without_false_pairs(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One machine's records, oldest first, without any "opened" that a "closed"
    follows within CLOSED_AFTER_SECONDS - a game that never ticked is no session."""
    out: list[dict[str, Any]] = []
    skip: set[int] = set()
    for n, row in enumerate(rows):
        if row.get("kind") != OPENED or n + 1 >= len(rows) or rows[n + 1].get("kind") != CLOSED:
            continue
        opened, closed = _when(row.get("at")), _when(rows[n + 1].get("at"))
        if opened is not None and closed is not None and \
                0 <= (closed - opened).total_seconds() < CLOSED_AFTER_SECONDS:
            skip |= {n, n + 1}
    for n, row in enumerate(rows):
        if n not in skip:
            out.append(row)
    return out


def game_words(state_dir: str | Path) -> str:
    """"game running on CHINO-DESKTOP since 19:02" or "game last seen on
    CHINO-DESKTOP at 23:40", from the newest record of each machine; "" with none."""
    from gw2api.clock import local_clock

    # One PC under either spelling (block 17, section 3b), and an "opened"
    # followed by a "closed" within thirty seconds is no session (section 3c):
    # the window that starts while the game is shut saw a stale block and wrote
    # such a pair (23 Sep 19:27:08-19:27:13).  The records are never edited;
    # the words step over the pair.
    by_machine: dict[str, list[dict[str, Any]]] = {}
    for row in read_sessions(state_dir):
        by_machine.setdefault(str(row.get("machine") or "").upper(), []).append(row)
    newest: dict[str, dict[str, Any]] = {}
    opened_at: dict[str, str] = {}
    for machine, rows in by_machine.items():
        kept = _without_false_pairs(rows)
        for row in kept:
            newest[machine] = row
            if row.get("kind") == OPENED:
                opened_at[machine] = str(row.get("at") or "")
    said = []
    for machine, row in sorted(newest.items()):
        if row.get("kind") == CLOSED:
            said.append(LAST_SEEN.format(machine=machine, clock=local_clock(row.get("at"))))
        else:
            said.append(RUNNING.format(machine=machine, clock=local_clock(opened_at.get(machine) or row.get("at"))))
    return " · ".join(said)


__all__ = ["OwnRecord", "own_folder", "own_day_path", "sessions_path", "read_sessions", "game_words",
           "append_line", "append_bytes", "read_track", "OWN_DIRNAME", "TRACK_DIRNAME", "SESSIONS_FILENAME", "KIND", "OPENED", "CLOSED", "CHARACTER",
           "CLOSED_AFTER_SECONDS", "RUNNING", "LAST_SEEN"]
