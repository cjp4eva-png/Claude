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
import errno
import json
import os
import math
import socket
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from .places import to_continent

#: The one port, agreed with the Black Box block.
PORT = 41326
#: Compass's own port (block 16, section 5): the window on the PC he plays on
#: sends the game's block here once a second; 41326 stays Black Box's.  The
#: settings name it (window.position_port); this is the default.
COMPASS_PORT = 41327

#: Which feed a row was heard from, as the track and the health words say it.
COMPASS, BLACKBOX = "compass", "blackbox"
HEARD_WORDS = {COMPASS: "Compass", BLACKBOX: "Black Box"}
#: For one machine, Compass's own packets are kept while any arrived this recently.
PREFER_COMPASS_SECONDS = 5.0
#: The fields block 16 added to every row, in the order a row carries them.
NEW_FIELDS = ("map_type", "shard_id", "instance", "build_id", "ui", "mount", "camera_position",
              "camera_front", "fov", "team_color_id", "ui_tick", "width", "height")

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
    #: Where this came from, when it is not a packet: "this PC's game" when the
    #: window read the game's own MumbleLink here (block 4, section 2).  Empty for
    #: a packet, which says which machine sent it instead.
    source: str = ""
    #: Continent coordinates the source gave outright, rather than metres to convert:
    #: MumbleLink's context carries the numbers the game's own compass draws with,
    #: and they are preferred over any sum of ours.
    continent: tuple[float, float] | None = None
    #: Everything else the game's block says (block 16, section 5), None where the
    #: feed did not say it - Black Box's packets carry none of these.
    map_type: int | None = None
    shard_id: int | None = None
    instance: int | None = None
    build_id: int | None = None
    #: uiState's bits by name: map_open, in_combat and the rest.
    ui: Mapping[str, bool] | None = None
    mount: int | None = None
    camera_position: tuple[float, float, float] | None = None
    camera_front: tuple[float, float, float] | None = None
    #: The identity's vertical field of view, in radians (block C draws the fan from it).
    fov: float | None = None
    team_color_id: int | None = None
    ui_tick: int | None = None
    #: The game's own window on the playing PC, its client area in pixels: the shape
    #: of the screen the fan's width follows (block 26, section 6).  None where the
    #: game's window was not found - the fan then assumes 16:9, and says so.
    width: int | None = None
    height: int | None = None
    #: Which feed brought it: "compass" (the window on the playing PC) or "blackbox".
    heard_from: str = ""

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any], arrived_at: str = "",
                     heard_from: str = "") -> "Position | None":
        """A packet, or None when it is not one of ours.

        Anything at all can arrive on a broadcast port, so a packet without a
        map and a position is simply not a position: it is dropped, not
        complained about.
        """
        # Every field is checked before anything is kept.  On 16 September one
        # packet whose map id was "Lion's Arch" ended the listener thread for good,
        # and one carrying NaN made latest.json a file no JSON reader will take.
        if not isinstance(payload, Mapping):
            return None
        machine, character = payload.get("machine"), payload.get("character")
        if not isinstance(machine, str) or not machine.strip():
            return None                     # the machine's name travels with the position
        if not isinstance(character, str) or not character.strip():
            return None
        map_id = payload.get("map_id")
        if isinstance(map_id, bool) or not isinstance(map_id, (int, float)) or not math.isfinite(map_id) \
                or int(map_id) != map_id:
            return None
        try:
            x, z = _finite(payload["x"]), _finite(payload["z"])
            y = _finite(payload["y"]) if payload.get("y") is not None else 0.0
        except (KeyError, TypeError, ValueError):
            return None
        facing = payload.get("facing")
        try:
            pair = (_finite(facing[0]), _finite(facing[1])) if facing else None
        except (IndexError, KeyError, TypeError, ValueError):
            pair = None
        found = payload.get("continent")
        try:
            here = (_finite(found[0]), _finite(found[1])) if found else None
        except (IndexError, KeyError, TypeError, ValueError):
            here = None
        ui = payload.get("ui")
        # One spelling of one PC (block 17, section 3b): Black Box's packets say
        # CHINO-DESKTOP and the window's said Chino-Desktop until this block, so
        # the name is read in UPPER, whoever sent it.
        return cls(machine=machine.strip().upper(), character=character.strip(), map_id=int(map_id),
                   x=x, y=y, z=z, facing=pair,
                   at=str(payload.get("at") or ""),
                   arrived_at=str(arrived_at or ""),
                   source=str(payload.get("source") or ""), continent=here,
                   map_type=_whole_or_none(payload.get("map_type")),
                   shard_id=_whole_or_none(payload.get("shard_id")),
                   instance=_whole_or_none(payload.get("instance")),
                   build_id=_whole_or_none(payload.get("build_id")),
                   ui=({str(k): bool(v) for k, v in ui.items() if isinstance(v, bool)}
                       if isinstance(ui, Mapping) else None),
                   mount=_whole_or_none(payload.get("mount")),
                   camera_position=_three_or_none(payload.get("camera_position")),
                   camera_front=_three_or_none(payload.get("camera_front")),
                   fov=_number_or_none(payload.get("fov")),
                   team_color_id=_whole_or_none(payload.get("team_color_id")),
                   ui_tick=_whole_or_none(payload.get("ui_tick")),
                   width=_whole_or_none(payload.get("width")),
                   height=_whole_or_none(payload.get("height")),
                   heard_from=str(heard_from or payload.get("heard_from") or ""))

    def payload(self) -> dict[str, Any]:
        said = {"machine": self.machine, "character": self.character, "map_id": self.map_id,
                "x": self.x, "y": self.y, "z": self.z,
                "facing": list(self.facing) if self.facing else None, "at": self.at}
        if self.source:
            said["source"] = self.source
        if self.continent is not None:
            said["continent"] = list(self.continent)
        # Every row carries every field block 16 added, null where the feed did
        # not say it, so a reader never has to guess which kind of row it holds.
        for name in NEW_FIELDS:
            value = getattr(self, name)
            said[name] = (list(value) if isinstance(value, tuple)
                          else dict(value) if isinstance(value, Mapping) else value)
        return said

    def inches(self) -> tuple[float, float]:
        """Mumble's x and z in the game's inches, which the map data speaks.

        y is up in Mumble and the map is seen from above, so y plays no part.
        """
        return inches_of(self.x, self.z)

    def on(self, found: Any) -> tuple[float, float] | None:
        """This position in continent pixels, or None when it is not that map.

        Where the source already speaks continent coordinates - the game's own
        MumbleLink context does - they are used as they are: they are the numbers
        the game's compass draws with, and no sum of ours can be closer.
        """
        if found is None or self.map_id != getattr(found, "id", None):
            return None
        if self.continent is not None:
            return self.continent
        return metres_on_the_map(self.x, self.z, found)

    def seconds_since(self, now: _dt.datetime) -> float | None:
        """How long ago it arrived **here**, by this PC's clock.

        The packet's own stamp is the playing PC's clock, so it is kept and
        shown but never subtracted from ours.
        """
        when = _read_time(self.arrived_at)
        if when is None:
            return None
        return max(0.0, (now - when).total_seconds())


def inches_of(x: float, z: float) -> tuple[float, float]:
    """Mumble's ground metres in the game's inches: the one place the sign lives."""
    return x * INCHES_PER_METRE, z * INCHES_PER_METRE * Z_SIGN


def metres_on_the_map(x: float, z: float, found: Any) -> tuple[float, float]:
    """Mumble's ground metres as continent pixels on this map: the settled conversion."""
    across, down = inches_of(x, z)
    return to_continent(across, down, found.map_rect, found.continent_rect)


#: The screen's shape the fan assumes where the game's window was not found.
ASSUMED_ASPECT = 16 / 9
#: ...and what the row says when it did (block 26, section 6).
ASPECT_ASSUMED = "aspect assumed 16:9"


def fan_degrees(position: "Position | None") -> tuple[float | None, str]:
    """How wide the game shows him ahead, in degrees across the screen, and a note:
    2 * atan(tan(fov / 2) * width / height), the game's own vertical field of view
    (the identity's fov, radians - his camera setting) widened by the shape of the
    game's window; 16:9 where that window was not found, said in the note.  None
    where the game gave no fov (block 26, section 6; his words of 23 September: the
    width is the game's own, never a fixed number)."""
    import math

    fov = getattr(position, "fov", None) if position is not None else None
    if fov is None or not (0 < float(fov) < math.pi):
        return None, ""
    width, height = getattr(position, "width", None), getattr(position, "height", None)
    if width and height and int(width) > 0 and int(height) > 0:
        aspect, note = int(width) / int(height), ""
    else:
        aspect, note = ASSUMED_ASPECT, ASPECT_ASSUMED
    return round(math.degrees(2 * math.atan(math.tan(float(fov) / 2) * aspect)), 1), note


def facing_angle(position: "Position | None", found: Any) -> float | None:
    """Which way he faces on the map: degrees clockwise, 0 straight up the screen.

    Block 12, section 2.  Worked out from the position's own conversion and from
    nothing else: the direction the dot would move if he walked one metre along
    the facing pair - (x, z) and (x + fx, z + fz) turned into continent pixels
    the way every position is, and the angle between the two.  So no sign is
    written twice, and whatever the conversion says about which way is up, the
    arrow says too.

    Settled on his own data by the design session before it was built: over
    20,604 moving pairs of 18 to 21 September, the pair read as (x, z) in the
    position's own frame pointed the way he travelled within 20 degrees 64.1 % of
    the time, and every mirrored or swapped reading 10 to 13 %.

    None when there is no facing on record, when the position is on another map,
    or when the pair has no length on the ground.
    """
    if position is None or found is None or position.facing is None:
        return None
    if position.map_id != getattr(found, "id", None):
        return None
    fx, fz = position.facing
    if not (fx or fz):
        return None
    here = metres_on_the_map(position.x, position.z, found)
    ahead = metres_on_the_map(position.x + fx, position.z + fz, found)
    across, down = ahead[0] - here[0], ahead[1] - here[1]
    if not (across or down):
        return None
    # Screen y grows downwards, so "up the screen" is a negative down.
    return round(math.degrees(math.atan2(across, -down)) % 360.0, 1)


def _whole_or_none(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if math.isfinite(number) and number == int(number) else None


def _number_or_none(value: Any) -> float | None:
    try:
        return _finite(value)
    except (TypeError, ValueError):
        return None


def _three_or_none(value: Any) -> tuple[float, float, float] | None:
    try:
        return (_finite(value[0]), _finite(value[1]), _finite(value[2])) if value else None
    except (IndexError, KeyError, TypeError, ValueError):
        return None


def _finite(value: Any) -> float:
    """A number that is a number: not text, not a list, not NaN, not infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("not a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("not a finite number")
    return number


def ago_words(seconds: float | None, arrived_at: Any = "") -> str:
    """"12 s ago", "3 min ago", "10 h ago", "2 days ago": never seconds above a minute.

    "34563 s ago" was the health window's position clause for a packet nine and a
    half hours old.  A packet stamped after this PC's now - its clock behind the
    one that wrote it - reads "at 17:58 (ahead of this PC's clock)", never "0 s ago".
    """
    if arrived_at:
        from ..screens.ages import ahead_words

        ahead = ahead_words(arrived_at)
        if ahead:
            return ahead
    if seconds is None:
        return "at a time not recorded"
    if seconds < 60:
        return f"{seconds:.0f} s ago"
    minutes = seconds / 60
    if minutes < 90:
        from ..words import minutes_ago  # the one rounding: down (block 35, 7c)
        return minutes_ago(minutes)
    hours = minutes / 60
    if hours < 48:
        return f"{hours:.0f} h ago"
    return f"{hours / 24:.0f} days ago"


def map_words(name: str, map_id: int | None) -> str:
    """The map by name, or "an unknown map (999999)" when the reference does not know it."""
    if name:
        return name
    return f"an unknown map ({map_id})" if map_id is not None else "an unknown map"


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


#: What a cut latest.json reads as, with the time of the last whole line kept.
UNREADABLE = "the position file was unreadable; last good {clock}"
UNREADABLE_NOTHING = "the position file was unreadable, and no packet before it was kept"


def _row_position(row: Any) -> Position | None:
    if not isinstance(row, Mapping) or not isinstance(row.get("position"), Mapping):
        return None
    return Position.from_payload(row["position"], arrived_at=str(row.get("arrived_at") or ""),
                                 heard_from=str(row.get("heard_from") or ""))


def track_row(position: Position) -> dict[str, Any]:
    """One row of a track file: the position with every field, when it arrived
    here, and which feed brought it (block 16, section 5)."""
    return {"position": position.payload(), "arrived_at": position.arrived_at,
            "heard_from": position.heard_from}


class Chooser:
    """One machine's position from two feeds (block 16, section 5).

    Compass's own packets are kept while any arrived for that machine in the
    last five seconds, and Black Box's otherwise; never both for the same
    second.  One of these is shared by the recorder's two ears.
    """

    def __init__(self, prefer_seconds: float = PREFER_COMPASS_SECONDS) -> None:
        self.prefer_seconds = float(prefer_seconds)
        self._lock = threading.Lock()
        self._compass_at: dict[str, _dt.datetime] = {}
        self._second: dict[str, str] = {}

    def wanted(self, machine: str, heard_from: str, arrived: _dt.datetime) -> bool:
        second = arrived.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        with self._lock:
            if heard_from == COMPASS:
                self._compass_at[machine] = arrived
            else:
                last = self._compass_at.get(machine)
                if last is not None and 0 <= (arrived - last).total_seconds() < self.prefer_seconds:
                    return False
            if self._second.get(machine) == second:
                return False
            self._second[machine] = second
            return True


def _last_whole_line(state_dir: str | Path) -> Position | None:
    """The newest packet the day files hold whole, newest day first."""
    folder = folder_of(state_dir)
    try:
        days = sorted(folder.glob("????-??-??.jsonl"), reverse=True)
    except OSError:
        return None
    for day in days[:2]:
        try:
            with day.open("rb") as handle:
                handle.seek(0, 2)
                handle.seek(max(0, handle.tell() - 64 * 1024))
                tail = handle.read().decode("utf-8", "replace").splitlines()
        except OSError:
            continue
        for line in reversed(tail):
            try:
                position = _row_position(json.loads(line))
            except ValueError:
                continue
            if position is not None:
                return position
    return None


def read_latest_said(state_dir: str | Path) -> tuple[Position | None, str]:
    """``(position, problem)``: the newest packet, and what is wrong with the file, if anything.

    A cut latest.json used to read as "no position received yet" beside a day
    file full of packets.  Now the last whole line of the day file answers, and
    the problem says "the position file was unreadable; last good 01:34".
    """
    from .. import shared

    path = path_of(state_dir)
    if not path.is_file():
        return None, ""
    try:
        # Read so the recorder can still rename its new one over it: this file is
        # written every five seconds and read by every window (block 3, 7.3).
        found = shared.read_json(path)
    except (OSError, ValueError):
        kept = _last_whole_line(state_dir)
        if kept is None:
            return None, UNREADABLE_NOTHING
        return kept, UNREADABLE.format(clock=_clock_of(kept.arrived_at))
    return _row_position(found), ""


def read_latest(state_dir: str | Path) -> Position | None:
    """The newest packet, or None when none has ever arrived."""
    return read_latest_said(state_dir)[0]


def _clock_of(stamp: Any) -> str:
    when = _read_time(stamp)
    return when.astimezone().strftime("%H:%M") if when is not None else "?"


def keep(state_dir: str | Path, payload: Mapping[str, Any], arrived: _dt.datetime,
         heard_from: str = "") -> Position | None:
    """Write the newest packet down and add it to the day's line file.

    Both, every time: the newest is what the two screens read, and the day's
    file is the record the owner asked to keep on 15 September.  Only a packet
    whose every number is a number reaches either: NaN was once written into
    both, and neither was JSON after it.
    """
    position = Position.from_payload(payload, arrived_at=arrived.isoformat(), heard_from=heard_from)
    if position is None:
        return None
    return keep_position(state_dir, position, arrived)


def keep_position(state_dir: str | Path, position: Position, arrived: _dt.datetime) -> Position:
    """latest.json and the day's line file, for a position already read."""
    from gw2api.storage import replace_patiently

    folder = folder_of(state_dir)
    folder.mkdir(parents=True, exist_ok=True)
    row = track_row(position)
    line = json.dumps(row, allow_nan=False) + "\n"
    path = path_of(state_dir)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(line, encoding="utf-8")
    # A second and no more: a packet a second is arriving behind this one, and a
    # window reading latest.json lets go within that.
    replace_patiently(tmp, path, tries=4, seconds=0.6)
    day = day_path(state_dir, arrived)
    with day.open("ab") as lines:
        # A day line cut part-way is ended before this one is added, so the cut
        # one never swallows the next.
        size = lines.tell()
        if size:
            with day.open("rb") as check:
                check.seek(size - 1)
                if check.read(1) != b"\n":
                    lines.write(b"\n")
        lines.write(line.encode("utf-8"))
    return position


#: A port another program holds: Windows says 10013 or 10048, POSIX says in use.
HELD = {10013, 10048, errno.EADDRINUSE, errno.EACCES}
#: How often a held port is tried again.
RETRY_SECONDS = 60.0


class Listener:
    """The recorder's ear on port 41326.

    One thread, one socket, and nothing sent: it reads broadcast packets and
    writes them down.  A port already taken, a packet that is not ours, a
    folder that will not be written - none of them stop the recorder, which has
    a market to record, and none of them stop this thread either: on 16
    September one packet with a text map id ended it, and every packet after
    that was ignored until the recorder restarted.
    """

    def __init__(self, state_dir: str | Path, *, port: int = PORT, logger: Any = None,
                 now: Callable[[], _dt.datetime] | None = None,
                 retry_seconds: float = RETRY_SECONDS, share_port: bool = True,
                 heard_from: str = BLACKBOX, chooser: "Chooser | None" = None) -> None:
        self.state_dir = Path(state_dir)
        #: Which feed this ear hears (block 16, section 5): Black Box's port or
        #: Compass's own; the chooser, shared by the two, keeps one per second.
        self.heard_from = heard_from
        self.chooser = chooser
        #: Packets another feed already answered for that machine and second.
        self.skipped = 0
        #: False for a viewer's window: it must never share the port with a
        #: recorder on the same PC, or the two would split its packets.
        self.share_port = share_port
        self.port = int(port)
        # While the tests' guard names a folder (every test, every scratch recorder
        # the Compass Recorder's checks start), the real feed ports are never bound:
        # shared with his running recorder they would split its packets.  A free
        # port stands in (block 23, section 3).
        from gw2api.settings import PATHS_ONLY_UNDER_ENV

        if self.port in (PORT, COMPASS_PORT) and os.environ.get(PATHS_ONLY_UNDER_ENV):
            self.port = 0
        self.log = logger
        self.now = now or (lambda: _dt.datetime.now(tz=_dt.timezone.utc))
        self.retry_seconds = float(retry_seconds)
        self.kept = 0
        self.dropped = 0
        #: When the first packet in this run was dropped, for "since HH:MM".
        self.dropped_since: str | None = None
        #: The port held, or a write refused: said until the next listen or write works.
        self.problem: str | None = None
        #: True while the problem is a port the recorder cannot listen on.
        self.port_held = False
        self._problem_since: str | None = None
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        #: character (case folded) -> (the newest kept packet, when it arrived).
        self.latest_by_character: dict[str, tuple[Position, _dt.datetime]] = {}

    # -- what is wrong, said once and cleared by itself ----------------------

    def _fault(self, kind: str, sentence: str) -> None:
        if self._problem_since is None or not (self.problem or "").startswith(kind):
            self._problem_since = self.now().isoformat()
        self.problem = f"{sentence} since {_clock_of(self._problem_since)}"

    def _heal(self) -> None:
        self.problem = None
        self.port_held = False
        self._problem_since = None

    def _drop(self) -> None:
        self.dropped += 1
        if self.dropped_since is None:
            self.dropped_since = self.now().isoformat()

    def dropped_words(self) -> str:
        """"dropped 3 unreadable packets since 10:51", or "" when none was."""
        if not self.dropped:
            return ""
        noun = "packet" if self.dropped == 1 else "packets"
        return f"dropped {self.dropped:,} unreadable {noun} since {_clock_of(self.dropped_since)}"

    # -- the socket ---------------------------------------------------------

    def open(self) -> bool:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            if self.share_port:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            elif hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("", self.port))
            sock.settimeout(1.0)
        except OSError as exc:
            code = getattr(exc, "winerror", None) or exc.errno
            if code in HELD:
                self.port_held = True
                self._fault("position feed: port", f"position feed: port {self.port} is held by another program")
            else:
                self.port_held = True
                self._fault("position feed: port", f"position feed: could not listen on port {self.port} ({exc})")
            if self.log is not None:
                self.log.warning("%s; tried again every minute", self.problem)
            try:
                sock.close()
            except (OSError, UnboundLocalError):
                pass
            return False
        self._sock = sock
        if self.port_held:
            if self.log is not None:
                self.log.info("position feed listening on udp/%d again", self.port)
            self._heal()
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
        """What to do with one packet's bytes, apart from where they came from.

        Anything that is not a whole packet of ours is dropped and counted - bytes
        that are not JSON, a list, NaN or Infinity, a map id that is not a number,
        a packet with no machine or no character.  Nothing here raises.
        """
        try:
            payload = json.loads(data.decode("utf-8"), parse_constant=_no_constants)
        except (UnicodeDecodeError, ValueError, RecursionError):
            self._drop()
            return None
        if not isinstance(payload, Mapping):
            self._drop()
            return None
        arrived = self.now()
        try:
            position = Position.from_payload(payload, arrived_at=arrived.isoformat(), heard_from=self.heard_from)
            if position is not None and self.chooser is not None \
                    and not self.chooser.wanted(position.machine, self.heard_from, arrived):
                self.skipped += 1
                return None
            if position is not None:
                position = keep_position(self.state_dir, position, arrived)
        except OSError as exc:
            self._fault("could not write", f"could not write the position down: {exc}")
            return None
        except Exception:  # noqa: BLE001 - the ear never goes deaf over one packet
            self._drop()
            return None
        if position is None:
            self._drop()
            return None
        if self.problem and not self.port_held:
            self._heal()                     # the write that works takes the sentence away
        self.kept += 1
        # The newest packet of each character, for the drop record on this PC
        # (block 17, section 5): the position of a drop heard here is the last
        # packet from that character's machine within one second.
        if position.character:
            self.latest_by_character[position.character.casefold()] = (position, arrived)
        return position

    def latest_of(self, character: str) -> tuple[Position, _dt.datetime] | None:
        """The newest packet this ear kept for this character, and when it arrived."""
        return self.latest_by_character.get(str(character or "").casefold())

    @property
    def listening(self) -> bool:
        return self._sock is not None

    # -- the thread ---------------------------------------------------------

    def start(self) -> bool:
        """Listen, or keep trying every minute; either way the thread is running."""
        if self._thread is not None:
            return self._sock is not None
        listening = self.open()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="position-feed", daemon=True)
        self._thread.start()
        if listening and self.log is not None:
            self.log.info("position feed listening on udp/%d", self.port)
        return listening

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                if self._sock is None:
                    if self._stop.wait(self.retry_seconds):
                        return
                    self.open()
                    continue
                self.once()
            except Exception:  # noqa: BLE001 - a thread that ends here would hear nothing again
                self._drop()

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


def _no_constants(word: str) -> Any:
    raise ValueError(f"{word} is not a number a position can hold")


def from_words(position: Position) -> str:
    """"from this PC's game", or "from CHINO-DESKTOP by Compass" / "by Black Box"
    when a packet brought it (block 16, section 5: which feed it hears)."""
    if position.source:
        return f"from {position.source}"
    if not position.machine:
        return ""
    by = HEARD_WORDS.get(position.heard_from)
    return f"from {position.machine}" + (f" by {by}" if by else "")


def where_words(position: Position, found_name: str, now: _dt.datetime) -> str:
    """"Babyrasta on Mistlock Sanctuary, from CHINO-DESKTOP, 3 min ago"."""
    who = position.character or "someone"
    where = map_words(found_name, position.map_id)
    said = from_words(position)
    machine = f", {said}" if said else ""
    return f"{who} on {where}{machine}, {ago_words(position.seconds_since(now), position.arrived_at)}"


def health_clause(position: Position | None, found_name: str, now: _dt.datetime, *,
                  problem: str = "") -> str:
    """What the recorder's health says about the feed.

    "position feed: none yet" until a packet arrives, and after that "position:
    Babyrasta on Bava Nisos, from CHINO-DESKTOP, 3 min ago".  A cut latest.json
    says so with the last good time.
    """
    if position is None:
        return f"position: {problem}" if problem else NONE_YET
    said = f"position: {where_words(position, found_name, now)}"
    return f"{said} · {problem}" if problem else said


__all__ = ["PORT", "COMPASS_PORT", "COMPASS", "BLACKBOX", "HEARD_WORDS", "NEW_FIELDS", "Chooser", "track_row",
           "fan_degrees", "ASSUMED_ASPECT", "ASPECT_ASSUMED",
           "keep_position", "DIRNAME", "LATEST", "INCHES_PER_METRE", "Z_SIGN", "STALE_SECONDS", "GONE_SECONDS",
           "NONE_YET", "Position", "Listener", "folder_of", "path_of", "day_path",
           "inches_of", "metres_on_the_map", "facing_angle",
           "read_latest", "read_latest_said", "keep", "health_clause", "where_words", "from_words",
           "ago_words",
           "map_words", "UNREADABLE"]
