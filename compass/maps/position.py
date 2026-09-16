"""Where he is, sent by Black Box from the PC that runs the game.

The game's own position (MumbleLink) can only be read on the machine the game
runs on, CHINO-DESKTOP.  Black Box is already there and already reading Mumble
Link, so Black Box broadcasts it once a second on the home network - it was
shipped before this was built - as one UDP packet to the subnet broadcast
address on port 41326, carrying Mumble's own values and nothing computed::

    {"machine": "CHINO-DESKTOP", "character": "Babyrasta", "map_id": 1574,
     "x": 12.3, "y": 4.5, "z": -67.8, "facing": [0.1, -0.9],
     "at": "2026-09-15T20:00:00+00:00"}

The recorder is already always on, so the recorder is what listens.  It keeps
the newest packet in ``state/positions/latest.json`` - the packet plus the time
it arrived, because a packet's own clock is the playing PC's - and appends every
packet to ``state/positions/<date>.jsonl``, which the owner asked for on 15
September: about a line a second while he plays, a few megabytes a day.

Metres become continent pixels here, not in the packet: the sender says what
Mumble said, and every reader does the same sum from the map data it already
has.  Nothing here reaches the network in the other direction, and nothing here
needs the NAS or DEDICATED-PC.
"""

from __future__ import annotations

import datetime as _dt
import json
import socket
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from .places import to_continent

#: The one port, agreed with the Black Box block.
PORT = 41326

#: Under the state folder, beside everything else the recorder keeps.
DIRNAME = "positions"
LATEST = "latest.json"

#: Mumble measures in metres; the map data measures in the game's inches.
INCHES_PER_METRE = 39.3701

#: Which way round Mumble's z runs against the game's map y.
#:
#: Mumble's own convention is y up, so Mumble's x and z are the ground plane and
#: the game's map y is Mumble's z; the wiki's API:1/event details says the
#: continent's y axis is the inverse of the map's, and that inversion is done in
#: ``to_continent`` where it belongs.  This is the remaining question: whether
#: Mumble's z runs the same way as the game's map y or against it.  The block's
#: formula of 15 September says the same way, so that is what is built, and it
#: is one number here rather than a sign buried in a sum.
#:
#: Checked against real packets on 16 September, which is what the block asked
#: for: 298 of them, from CHINO-DESKTOP on Leyspring Hollows, where one
#: continent pixel is 24 game inches - about 0.6 m.  For 32 packets running he
#: sat 1 pixel from the "Magic" mastery point, which is a player standing on a
#: mastery point; mirrored, he never came within 18 pixels - 11 m - of anything
#: on the map at all.  So this reading is right to under a metre and the other
#: one is wrong, and it is one number here if that is ever in doubt again.
Z_SIGN = 1.0

#: The dot greys after ten seconds without a packet, and after five minutes the
#: line stops pretending it is live and says when he was last seen.
STALE_SECONDS = 10.0
GONE_SECONDS = 300.0

#: What the recorder's health says until the Black Box block ships.
NONE_YET = "position feed: none yet"

#: A packet larger than this is not one of ours.
MOST_BYTES = 8192


@dataclass(frozen=True)
class Position:
    """One packet, and the moment it arrived here."""

    machine: str
    character: str
    map_id: int | None
    x: float
    y: float
    z: float
    facing: tuple[float, float] | None
    at: str
    arrived_at: str

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any], arrived_at: str = "") -> "Position | None":
        """A packet, or None when it is not one of ours.

        Anything at all can arrive on a broadcast port, so a packet without a
        map and a position is simply not a position: it is dropped, not
        complained about.
        """
        try:
            map_id = payload.get("map_id")
            x, y, z = float(payload["x"]), float(payload.get("y") or 0.0), float(payload["z"])
        except (AttributeError, KeyError, TypeError, ValueError):
            return None
        facing = payload.get("facing")
        try:
            pair = (float(facing[0]), float(facing[1])) if facing else None
        except (IndexError, TypeError, ValueError):
            pair = None
        return cls(machine=str(payload.get("machine") or ""),
                   character=str(payload.get("character") or ""),
                   map_id=int(map_id) if map_id is not None else None,
                   x=x, y=y, z=z, facing=pair,
                   at=str(payload.get("at") or ""),
                   arrived_at=str(arrived_at or ""))

    def payload(self) -> dict[str, Any]:
        return {"machine": self.machine, "character": self.character, "map_id": self.map_id,
                "x": self.x, "y": self.y, "z": self.z,
                "facing": list(self.facing) if self.facing else None, "at": self.at}

    def inches(self) -> tuple[float, float]:
        """Mumble's x and z in the game's inches, which the map data speaks.

        y is up in Mumble and the map is seen from above, so y plays no part.
        """
        return self.x * INCHES_PER_METRE, self.z * INCHES_PER_METRE * Z_SIGN

    def on(self, found: Any) -> tuple[float, float] | None:
        """This position in continent pixels, or None when it is not that map."""
        if found is None or self.map_id != getattr(found, "id", None):
            return None
        across, down = self.inches()
        return to_continent(across, down, found.map_rect, found.continent_rect)

    def seconds_since(self, now: _dt.datetime) -> float | None:
        """How long ago it arrived **here**, by this PC's clock.

        The packet's own stamp is the playing PC's clock, so it is kept and
        shown but never subtracted from ours.
        """
        when = _read_time(self.arrived_at)
        if when is None:
            return None
        return max(0.0, (now - when).total_seconds())


def _read_time(stamp: Any) -> _dt.datetime | None:
    text = str(stamp or "").strip().replace("Z", "+00:00")
    if not text:
        return None
    try:
        when = _dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=_dt.timezone.utc)


def folder_of(state_dir: str | Path) -> Path:
    return Path(state_dir) / DIRNAME


def path_of(state_dir: str | Path) -> Path:
    return folder_of(state_dir) / LATEST


def day_path(state_dir: str | Path, when: _dt.datetime) -> Path:
    return folder_of(state_dir) / f"{when.astimezone(_dt.timezone.utc):%Y-%m-%d}.jsonl"


def read_latest(state_dir: str | Path) -> Position | None:
    """The newest packet, or None when none has ever arrived."""
    path = path_of(state_dir)
    if not path.is_file():
        return None
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    packet = found.get("position")
    if not isinstance(packet, Mapping):
        return None
    return Position.from_payload(packet, arrived_at=str(found.get("arrived_at") or ""))


def keep(state_dir: str | Path, payload: Mapping[str, Any], arrived: _dt.datetime) -> Position | None:
    """Write the newest packet down and add it to the day's line file.

    Both, every time: the newest is what the two screens read, and the day's
    file is the record the owner asked to keep on 15 September.
    """
    position = Position.from_payload(payload, arrived_at=arrived.isoformat())
    if position is None:
        return None
    folder = folder_of(state_dir)
    folder.mkdir(parents=True, exist_ok=True)
    row = {"position": position.payload(), "arrived_at": position.arrived_at}
    path = path_of(state_dir)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(row) + "\n", encoding="utf-8")
    tmp.replace(path)
    with day_path(state_dir, arrived).open("a", encoding="utf-8") as lines:
        lines.write(json.dumps(row) + "\n")
    return position


class Listener:
    """The recorder's ear on port 41326.

    One thread, one socket, and nothing sent: it reads broadcast packets and
    writes them down.  A port already taken, a packet that is not ours, a
    folder that will not be written - none of them stop the recorder, which has
    a market to record.
    """

    def __init__(self, state_dir: str | Path, *, port: int = PORT, logger: Any = None,
                 now: Callable[[], _dt.datetime] | None = None) -> None:
        self.state_dir = Path(state_dir)
        self.port = int(port)
        self.log = logger
        self.now = now or (lambda: _dt.datetime.now(tz=_dt.timezone.utc))
        self.kept = 0
        self.dropped = 0
        self.problem: str | None = None
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    # -- the socket ---------------------------------------------------------

    def open(self) -> bool:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("", self.port))
            sock.settimeout(1.0)
        except OSError as exc:
            self.problem = f"could not listen on port {self.port}: {exc}"
            if self.log is not None:
                self.log.warning("position feed: %s", self.problem)
            return False
        self._sock = sock
        return True

    def once(self) -> Position | None:
        """Read one packet if one is waiting.  A quiet second is not a fault."""
        if self._sock is None:
            return None
        try:
            data, _ = self._sock.recvfrom(MOST_BYTES)
        except (socket.timeout, TimeoutError):
            return None
        except OSError:
            return None
        return self.take(data)

    def take(self, data: bytes) -> Position | None:
        """What to do with one packet's bytes, apart from where they came from."""
        try:
            payload = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self.dropped += 1
            return None
        if not isinstance(payload, Mapping):
            self.dropped += 1
            return None
        try:
            position = keep(self.state_dir, payload, self.now())
        except OSError as exc:
            self.problem = f"could not write the position down: {exc}"
            return None
        if position is None:
            self.dropped += 1
            return None
        self.kept += 1
        return position

    # -- the thread ---------------------------------------------------------

    def start(self) -> bool:
        if self._thread is not None:
            return True
        if not self.open():
            return False
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="position-feed", daemon=True)
        self._thread.start()
        if self.log is not None:
            self.log.info("position feed listening on udp/%d", self.port)
        return True

    def _run(self) -> None:
        while not self._stop.is_set():
            self.once()

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None


def health_clause(position: Position | None, found_name: str, now: _dt.datetime) -> str:
    """What the recorder's health says about the feed.

    "position feed: none yet" until the Black Box block ships, and after that
    "position: Babyrasta on Bava Nisos, 1 s ago".
    """
    if position is None:
        return NONE_YET
    ago = position.seconds_since(now)
    who = position.character or position.machine or "someone"
    where = found_name or (f"map {position.map_id}" if position.map_id else "an unknown map")
    when = f"{ago:.0f} s ago" if ago is not None else "just now"
    return f"position: {who} on {where}, {when}"


__all__ = ["PORT", "DIRNAME", "LATEST", "INCHES_PER_METRE", "Z_SIGN", "STALE_SECONDS", "GONE_SECONDS",
           "NONE_YET", "Position", "Listener", "folder_of", "path_of", "day_path",
           "read_latest", "keep", "health_clause"]
