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
import socket
import threading
from typing import Any, Callable

#: The default destination: the home network's broadcast address.
BROADCAST = "255.255.255.255"
EVERY_SECONDS = 1.0


def packet_of(block: Any, machine: str, at: _dt.datetime) -> dict[str, Any]:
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
        "continent": list(here) if here else None,
        "at": at.astimezone(_dt.timezone.utc).isoformat(),
    }


class Sender:
    """One thread: once a second, while the game ticks here, one packet out.

    ``reader`` is a compass.maps.mumble.Reader (a test hands in one reading a
    fixture block); ``on_packet`` is told every packet sent, for the window's
    own track and the game-session records (block 16, section 6).
    """

    def __init__(self, *, reader: Any, send_to: str = BROADCAST, port: int = 41327, machine: str = "",
                 logger: Any = None, now: Callable[[], _dt.datetime] | None = None,
                 every_seconds: float = EVERY_SECONDS,
                 on_packet: Callable[[dict[str, Any], Any], None] | None = None,
                 on_quiet: Callable[[_dt.datetime], None] | None = None) -> None:
        self.reader = reader
        self.send_to = str(send_to or BROADCAST)
        self.port = int(port)
        self._machine = machine
        self.log = logger
        self.now = now or (lambda: _dt.datetime.now(tz=_dt.timezone.utc))
        self.every = float(every_seconds)
        self.on_packet = on_packet
        self.on_quiet = on_quiet
        self.sent = 0
        self.problem = ""
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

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
        return packet_of(block, self.machine(), self.now()), block

    def _socket(self) -> socket.socket:
        if self._sock is None:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            self._sock = sock
        return self._sock

    def once(self) -> dict[str, Any] | None:
        """Send one packet if the game is ticking; never raises."""
        try:
            packet, block = self.packet()
        except Exception as exc:  # noqa: BLE001 - a block that will not read is a quiet second
            self.problem = f"the game's block could not be read: {exc}"
            return None
        if packet is None:
            if self.on_quiet is not None:
                try:
                    self.on_quiet(self.now())
                except Exception:  # noqa: BLE001
                    pass
            return None
        try:
            data = json.dumps(packet, allow_nan=False).encode("utf-8")
            self._socket().sendto(data, (self.send_to, self.port))
            self.sent += 1
            self.problem = ""
        except (OSError, ValueError) as exc:
            self.problem = f"the position could not be sent to {self.send_to}:{self.port}: {exc}"
        if self.on_packet is not None:
            try:
                self.on_packet(packet, block)
            except Exception as exc:  # noqa: BLE001 - the record is never why a packet is not sent
                if self.log is not None:
                    self.log.warning("the window's own position record failed: %s", exc)
        return packet

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="compass-position-sender", daemon=True)
        self._thread.start()
        if self.log is not None:
            self.log.info("position sender ready: to %s udp/%d while the game runs here", self.send_to, self.port)

    def _run(self) -> None:
        while not self._stop.wait(self.every):
            self.once()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


__all__ = ["Sender", "packet_of", "BROADCAST", "EVERY_SECONDS"]
