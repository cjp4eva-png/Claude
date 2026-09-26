"""The Compass window SENDS the game's position (block 16, section 5; item 66).

Until this block nothing in Compass sent a packet: the recorder on DEDICATED-PC
heard only Black Box's, once a second on udp 41326, carrying the machine, the
character, the map, the metres and the facing.  Now the window on the PC he
plays on reads the game's own block itself (compass.maps.mumble) and sends
everything it says, once a second while the game is ticking, on Compass's own
port - 41327 by default, window.position_port in the settings - to the address
window.position_send_to names (the home network's broadcast address by default,
as Black Box does).  41326 stays Black Box's until the switch (block B).

On a PC where the game does not run there is no block to read, and nothing is
sent: the same window on DEDICATED-PC stays silent.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import queue
import socket
import threading
import time
from typing import Any, Callable

#: The default destination: the home network's broadcast address.
BROADCAST = "255.255.255.255"
EVERY_SECONDS = 1.0


def game_window_size(process_id: int) -> tuple[int | None, int | None]:
    """The game's own window on this PC - the biggest visible top-level window of the
    process the shared block names - and its client area in pixels; (None, None)
    where there is none (block 26, section 6: the fan's width follows the screen's
    shape)."""
    if not process_id or os.name != "nt":
        return None, None
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        found: list[tuple[int, int, int]] = []
        each = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def look(hwnd, _):  # noqa: ANN001, ANN202
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == int(process_id) and user32.IsWindowVisible(hwnd):
                rect = wintypes.RECT()
                if user32.GetClientRect(hwnd, ctypes.byref(rect)):
                    found.append((rect.right - rect.left, rect.bottom - rect.top, int(hwnd or 0)))
            return True

        user32.EnumWindows(each(look), 0)
    except Exception:  # noqa: BLE001 - a window not found is the assumed shape, never a lost packet
        return None, None
    best = max(found, default=None, key=lambda f: f[0] * f[1])
    if best is None or best[0] <= 0 or best[1] <= 0:
        return None, None
    return int(best[0]), int(best[1])


def packet_of(block: Any, machine: str, at: _dt.datetime,
              size: tuple[int | None, int | None] = (None, None)) -> dict[str, Any]:
    """Everything the game's block says, as one packet: what Black Box's carried,
    and the rest - the map type, the shard, the instance, the build, the ui
    state's bits by name, the mount, the camera's position and direction, the
    field of view, the team colour and the game's own tick."""
    x, y, z = block.metres
    facing = block.facing
    camera, looks = block.camera_position, block.camera_front
    here = block.continent
    return {
        "machine": machine, "character": block.character, "map_id": block.map_id,
        "map_type": block.map_type, "shard_id": block.shard_id, "instance": block.instance,
        "build_id": block.build_id, "ui": block.ui, "mount": block.mount,
        "x": float(x), "y": float(y), "z": float(z),
        "facing": list(facing) if facing else None,
        "camera_position": list(camera) if camera else None,
        "camera_front": list(looks) if looks else None,
        "fov": block.fov, "team_color_id": block.team_color_id, "ui_tick": block.ui_tick,
        # The game's window, the fan's shape (block 26, section 6).
        "width": size[0], "height": size[1],
        "continent": list(here) if here else None,
        "at": at.astimezone(_dt.timezone.utc).isoformat(),
    }


class Sender:
    """One thread that does nothing else: once a second, on the second, while the
    game ticks here, one reading and one packet out (block 26, section 5).

    ``reader`` is a compass.maps.mumble.Reader (a test hands in one reading a
    fixture block).  ``on_read`` is told each reading at once, on this thread, and
    must be quick (the drop record's newest reading); ``on_packet`` - the window's
    own track and the game-session records (block 16, section 6), which write to
    disk - and ``on_quiet`` are told on a thread of their own, so a slow disk or a
    busy window never holds the next reading up: the playing PC skipped a beat
    about every 11 seconds (331 holes of 1.5 to 30 s on 25 September), and a drop
    that fell in one had no map.
    """

    def __init__(self, *, reader: Any, send_to: str = BROADCAST, port: int = 41327, machine: str = "",
                 logger: Any = None, now: Callable[[], _dt.datetime] | None = None,
                 every_seconds: float = EVERY_SECONDS,
                 on_packet: Callable[[dict[str, Any], Any], None] | None = None,
                 on_quiet: Callable[[_dt.datetime], None] | None = None,
                 on_read: Callable[[dict[str, Any]], None] | None = None) -> None:
        self.reader = reader
        self.send_to = str(send_to or BROADCAST)
        self.port = int(port)
        self._machine = machine
        self.log = logger
        self.now = now or (lambda: _dt.datetime.now(tz=_dt.timezone.utc))
        self.every = float(every_seconds)
        self.on_packet = on_packet
        self.on_quiet = on_quiet
        self.on_read = on_read
        self.sent = 0
        self.problem = ""
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        #: What the reading thread hands on, for the thread that writes it down.
        self._after: "queue.Queue[tuple[str, Any, Any] | None]" = queue.Queue()
        self._after_thread: threading.Thread | None = None
        #: The beats this sender's own schedule missed (a reading later than the next second).
        self.late = 0
        # While the tests' guard names a folder (every test, every scratch window), no
        # packet goes to the real feed ports: his recorder listens there, and a scratch
        # window's packet would be a position in his store (block 26, section 5).
        from gw2api.settings import PATHS_ONLY_UNDER_ENV

        if self.port in (41326, 41327) and os.environ.get(PATHS_ONLY_UNDER_ENV):
            self.port = 9
            self.send_to = "127.0.0.1"

    def machine(self) -> str:
        if not self._machine:
            from ..processes import machine_name

            self._machine = machine_name()
        return self._machine

    def packet(self) -> tuple[dict[str, Any] | None, Any]:
        """(the packet, the block), or (None, None) when the game is not ticking here."""
        block = self.reader.block()
        if block is None or not block.playing or not self.reader.ticking(block):
            return None, None
        return packet_of(block, self.machine(), self.now(), self.window_size(block)), block

    #: How often the game's window is looked for again (its size can change).
    WINDOW_EVERY_SECONDS = 10.0

    def window_size(self, block: Any) -> tuple[int | None, int | None]:
        """The game's window's client area, looked up every WINDOW_EVERY_SECONDS."""
        pid = int(getattr(block, "process_id", 0) or 0)
        kept = getattr(self, "_window", None)
        if kept is not None and kept[0] == pid and time.monotonic() - kept[1] < self.WINDOW_EVERY_SECONDS:
            return kept[2]
        size = game_window_size(pid)
        self._window = (pid, time.monotonic(), size)
        return size

    def _socket(self) -> socket.socket:
        if self._sock is None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self._sock = sock
        return self._sock

    def once(self, *, handed_on: bool = False) -> dict[str, Any] | None:
        """Read the game once and send one packet if it is ticking; never raises.
        What writes it down is told at once here, or on its own thread (``handed_on``,
        as the running sender does)."""
        try:
            packet, block = self.packet()
        except Exception as exc:  # noqa: BLE001 - a block that will not read is a quiet second
            self.problem = f"the game's block could not be read: {exc}"
            return None
        if packet is None:
            self._hand_on("quiet", self.now(), None, handed_on)
            return None
        try:
            data = json.dumps(packet, allow_nan=False).encode("utf-8")
            self._socket().sendto(data, (self.send_to, self.port))
            self.sent += 1
            self.problem = ""
        except (OSError, ValueError) as exc:
            self.problem = f"the position could not be sent to {self.send_to}:{self.port}: {exc}"
        if self.on_read is not None:
            try:
                self.on_read(packet)
            except Exception:  # noqa: BLE001 - the drop record's reading is never why a packet is not sent
                pass
        self._hand_on("packet", packet, block, handed_on)
        return packet

    def _hand_on(self, what: str, first: Any, second: Any, later: bool) -> None:
        if later:
            self._after.put((what, first, second))
        else:
            self._tell(what, first, second)

    def _tell(self, what: str, first: Any, second: Any) -> None:
        if what == "quiet":
            if self.on_quiet is not None:
                try:
                    self.on_quiet(first)
                except Exception:  # noqa: BLE001
                    pass
            return
        if self.on_packet is not None:
            try:
                self.on_packet(first, second)
            except Exception as exc:  # noqa: BLE001 - the record is never why a packet is not sent
                if self.log is not None:
                    self.log.warning("the window's own position record failed: %s", exc)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._after_thread = threading.Thread(target=self._write_down, name="compass-position-record", daemon=True)
        self._after_thread.start()
        self._thread = threading.Thread(target=self._run, name="compass-position-sender", daemon=True)
        self._thread.start()
        if self.log is not None:
            self.log.info("position sender ready: to %s udp/%d while the game runs here", self.send_to, self.port)

    def _run(self) -> None:
        """On the second, whatever the last reading cost: the next one is due one
        second after the last was due, never one second after it ended."""
        due = time.monotonic() + self.every
        while not self._stop.wait(max(0.0, due - time.monotonic())):
            self.once(handed_on=True)
            due += self.every
            now = time.monotonic()
            if due < now:
                self.late += 1
                due = now + self.every

    def _write_down(self) -> None:
        while True:
            said = self._after.get()
            if said is None:
                return
            self._tell(*said)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        if self._after_thread is not None:
            self._after.put(None)
            self._after_thread.join(timeout=3.0)
            self._after_thread = None
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


__all__ = ["Sender", "packet_of", "game_window_size", "BROADCAST", "EVERY_SECONDS"]
