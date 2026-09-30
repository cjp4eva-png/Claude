"""The game's own position, read on the PC where the game runs.

Block 4, section 2.  Guild Wars 2 writes a block of shared memory called
"MumbleLink" while it runs - the same block Mumble itself reads - and on the PC
where the game runs the window reads it directly.  No network, no Black Box, no
second of delay: it is the game telling this window where he is.

The block's standard layout, and the only parts of it that are read here::

    uiVersion        uint32
    uiTick           uint32          the game moved: it counts up while he plays
    fAvatarPosition  float[3]        metres, y up
    fAvatarFront     float[3]        which way he faces: x and z are the ground
    fAvatarTop       float[3]
    name             wchar[256]      "Guild Wars 2"
    fCameraPosition  float[3]
    fCameraFront     float[3]
    fCameraTop       float[3]
    identity         wchar[256]      JSON: the character's name, map_id and the rest
    context_len      uint32
    context          byte[256]       mapId, mapType, shardId, buildId, uiState,
                                     compassWidth/Height/Rotation, playerX, playerY,
                                     mapCenterX/Y, mapScale, processId, mountIndex
    description      wchar[2048]

``playerX`` and ``playerY`` in the context are **continent coordinates** - the
same numbers the game's own compass draws with, and the same ones every map in
Compass is drawn in - so they are used as they are.  The metres in
``fAvatarPosition`` are the fallback for a block whose context is too short to
hold them, and that conversion (``Z_SIGN``, inches per metre, the map rectangle)
is the settled one in ``compass.maps.position``; nothing here changes it.

**The facing is read** (block 12, section 2).  His words, 20 September 20:21:
"lets do add to the compass map the way my character is facing at all times, i
found out i need it when im farming and trying to follow a trail".  Its x and z
are the pair Black Box's packets already carry as ``facing``, in the same frame
as the position's own metres - settled on his own data, 95,578 packets of 18 to
21 September - so the one conversion in ``compass.maps.position`` turns both.  A
vector of nothing (the game has not said) is no facing at all.

**The reading is the packet** (block 30; list item 172).  The window on the PC he
plays on read the game here into a Position of its own making - the metres, the
facing and the continent, and none of what block 16 and block 26 added to the
packet - so his CHINO-DESKTOP window answered ``"fov": null, "fan": null`` with
the game running (27 September, 22:4x) while a window fed by packets drew the
fan.  Now ``look`` makes the packet the window sends (compass.maps.sender's
``packet_of``, the game window's size from the same ``GameWindow``) and reads it
as the recorder reads a packet: one rule for what a game block is, wherever it
is read.

Nothing in this module writes anything, and on a PC where the game is not
running there is simply no block to read: ``look`` answers None and the screens
fall back to Black Box's packets exactly as before.
"""

from __future__ import annotations

import datetime as _dt
import json
import struct
import time
from typing import Any, Callable

#: What the whole block is, in bytes.  Windows hands out a page at a time, so a
#: mapping of this size is what the game makes and what is opened here.
BLOCK_BYTES = 5460

#: The name the game gives the shared memory.  One name, on every Windows PC.
TAG = "MumbleLink"

#: Where each part starts inside the block.
UI_VERSION_AT = 0
UI_TICK_AT = 4
AVATAR_AT = 8                       # 3 floats: metres, y up
FRONT_AT = 20                       # 3 floats: which way he faces, y up
NAME_AT = 44                        # after avatar position, front and top
CAMERA_AT = 556                     # fCameraPosition: 3 floats, after the name
CAMERA_FRONT_AT = 568               # fCameraFront: which way the camera looks
CAMERA_TOP_AT = 580
IDENTITY_AT = 592                   # after the name and the three camera vectors
CONTEXT_LEN_AT = 1104
CONTEXT_AT = 1108
DESCRIPTION_AT = 1364

#: Inside the context, after the 28 bytes of server address::
#:
#:     28 mapId  32 mapType  36 shardId  40 instance  44 buildId  48 uiState
#:     52 compassWidth  54 compassHeight  56 compassRotation
#:     60 playerX  64 playerY  68 mapCenterX  72 mapCenterY  76 mapScale
#:     80 processId  84 mountIndex
CONTEXT_MAP_ID_AT = 28
CONTEXT_MAP_TYPE_AT = 32
CONTEXT_SHARD_AT = 36
CONTEXT_INSTANCE_AT = 40
CONTEXT_BUILD_AT = 44
CONTEXT_UI_STATE_AT = 48
#: Where the game's own compass says he is: playerX, then playerY.
CONTEXT_PLAYER_AT = 60
#: processId: the game's own process, read past context_len as uiState is
#: (block 16, section 6: a game-session closes when its process is gone).
CONTEXT_PROCESS_AT = 80
CONTEXT_MOUNT_AT = 84

#: How long after its last change the tick counts as stopped: the game is not
#: running, or it is sitting at a loading screen.  Two seconds of a game that
#: ticks every frame is a long time.
STOPPED_SECONDS = 5.0
#: How long a look that cannot trust the tick it remembers waits before it reads
#: the block again (block 36, section 2): a game that runs ticks every frame, so a
#: tenth of a second is several ticks; a closed game's block does not move at all.
SECOND_READ_SECONDS = 0.1

#: uiState's bits by name, numbered as the wiki's API:MumbleLink page numbers
#: them (read 23 September 2026): "Bitmask: Bit 1 = IsMapOpen, Bit 2 =
#: IsCompassTopRight, Bit 3 = DoesCompassHaveRotationEnabled, Bit 4 = Game has
#: focus, Bit 5 = Is in Competitive game mode, Bit 6 = Textbox has focus, Bit 7 =
#: Is in Combat".  Bit 1 is the lowest, so bit n is the value 1 << (n - 1): in
#: combat is 64 (block 16, section 5).
UI_BITS: tuple[tuple[str, int], ...] = (
    ("map_open", 1), ("compass_top_right", 2), ("compass_rotation_enabled", 3),
    ("game_has_focus", 4), ("competitive", 5), ("textbox_has_focus", 6), ("in_combat", 7))

#: What the card says this position came from.
FROM_THIS_PC = "this PC's game"

#: How often the game's window is looked for again: its size can change, and a look
#: walks every window on the PC (block 26, section 6).
WINDOW_EVERY_SECONDS = 10.0


def _utc_now() -> _dt.datetime:
    from gw2api.clock import utc_now

    return utc_now()


def game_window_size(process_id: int) -> tuple[int | None, int | None]:
    """The game's own window on this PC - the biggest visible top-level window of the
    process the shared block names - and its client area in pixels; (None, None)
    where there is none (block 26, section 6: the fan's width follows the screen's
    shape)."""
    import os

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


class GameWindow:
    """The game's window's client area, looked up again every WINDOW_EVERY_SECONDS or
    when the block names another process: the one rule the packet the window sends
    (compass.maps.sender) and the window's own reading (``Reader.look``) both take
    the fan's width and height from (block 26, section 6; block 30)."""

    def __init__(self, *, clock: Callable[[], float] | None = None) -> None:
        self.clock = clock or time.monotonic
        self._kept: tuple[int, float, tuple[int | None, int | None]] | None = None

    def size(self, block: Any) -> tuple[int | None, int | None]:
        pid = int(getattr(block, "process_id", 0) or 0)
        kept = self._kept
        if kept is not None and kept[0] == pid and self.clock() - kept[1] < WINDOW_EVERY_SECONDS:
            return kept[2]
        size = game_window_size(pid)
        self._kept = (pid, self.clock(), size)
        return size


def position_of(block: Any, machine: str, at: _dt.datetime,
                size: tuple[int | None, int | None] = (None, None)) -> Any:
    """The game's block as a Position read on this PC: the packet the window sends of
    it (``packet_of``: every field, the field of view and the window's size among
    them), read as the recorder reads a packet, and saying it came from this PC's
    game (block 30).  None where the packet would not be a position either."""
    from .position import Position
    from .sender import packet_of

    packet = packet_of(block, machine, at, size)
    packet["source"] = FROM_THIS_PC
    return Position.from_payload(packet, arrived_at=packet["at"])


class Block:
    """What one read of the shared memory said, unpacked and nothing more."""

    def __init__(self, raw: bytes) -> None:
        self.raw = raw

    # -- the plain numbers ---------------------------------------------------

    @property
    def ui_version(self) -> int:
        return self._u32(UI_VERSION_AT)

    @property
    def ui_tick(self) -> int:
        return self._u32(UI_TICK_AT)

    @property
    def metres(self) -> tuple[float, float, float]:
        """fAvatarPosition, as the game gives it: x, y (up), z."""
        try:
            return struct.unpack_from("<3f", self.raw, AVATAR_AT)
        except struct.error:
            return (0.0, 0.0, 0.0)

    @property
    def facing(self) -> tuple[float, float] | None:
        """fAvatarFront's x and z: which way he faces on the ground, or None.

        The same pair, in the same frame, as the ``facing`` a Black Box packet
        carries.  All nought is the game saying nothing, and a number that is not
        a number is no facing either.
        """
        import math

        try:
            fx, _up, fz = struct.unpack_from("<3f", self.raw, FRONT_AT)
        except struct.error:
            return None
        if not (math.isfinite(fx) and math.isfinite(fz)) or (fx == 0.0 and fz == 0.0):
            return None
        return float(fx), float(fz)

    @property
    def name(self) -> str:
        return self._text(NAME_AT, 256)

    # -- the camera, and the rest block 16 records (section 5) ----------------

    def _vector(self, at: int) -> tuple[float, float, float] | None:
        import math

        try:
            found = struct.unpack_from("<3f", self.raw, at)
        except struct.error:
            return None
        if not all(math.isfinite(v) for v in found):
            return None
        return float(found[0]), float(found[1]), float(found[2])

    @property
    def camera_position(self) -> tuple[float, float, float] | None:
        """fCameraPosition: where the camera is, in metres, y up."""
        return self._vector(CAMERA_AT)

    @property
    def camera_front(self) -> tuple[float, float, float] | None:
        """fCameraFront: which way the camera looks."""
        return self._vector(CAMERA_FRONT_AT)

    @property
    def fov(self) -> float | None:
        """The identity's vertical field of view, in radians (the fan of block C)."""
        found = self.identity.get("fov")
        return float(found) if isinstance(found, (int, float)) and not isinstance(found, bool) else None

    @property
    def team_color_id(self) -> int | None:
        found = self.identity.get("team_color_id")
        return int(found) if isinstance(found, int) and not isinstance(found, bool) else None

    @property
    def instance(self) -> int:
        return self._context_u32(CONTEXT_INSTANCE_AT)

    @property
    def ui(self) -> dict[str, bool]:
        """uiState's bits by name: map_open, in_combat and the rest."""
        state = self.ui_state
        return {name: bool(state & (1 << (bit - 1))) for name, bit in UI_BITS}

    @property
    def identity(self) -> dict[str, Any]:
        """The identity JSON: the character's name, map_id, profession and the rest."""
        said = self._text(IDENTITY_AT, 256)
        if not said:
            return {}
        try:
            found = json.loads(said)
        except ValueError:
            return {}
        return found if isinstance(found, dict) else {}

    @property
    def context_length(self) -> int:
        return self._u32(CONTEXT_LEN_AT)

    # -- the context ---------------------------------------------------------

    @property
    def map_id(self) -> int | None:
        found = self._context_u32(CONTEXT_MAP_ID_AT)
        return found or None

    @property
    def continent(self) -> tuple[float, float] | None:
        """playerX and playerY: where the game's own compass says he is.

        These are continent coordinates already, which is why they are preferred
        over converting the metres.  A context too short to hold them answers
        None and the metres are used instead.
        """
        if self.context_length < CONTEXT_PLAYER_AT + 8:
            return None
        try:
            across, down = struct.unpack_from("<2f", self.raw, CONTEXT_AT + CONTEXT_PLAYER_AT)
        except struct.error:
            return None
        if not (across or down):
            return None
        return float(across), float(down)

    @property
    def map_type(self) -> int:
        return self._context_u32(CONTEXT_MAP_TYPE_AT)

    @property
    def shard_id(self) -> int:
        return self._context_u32(CONTEXT_SHARD_AT)

    @property
    def build_id(self) -> int:
        return self._context_u32(CONTEXT_BUILD_AT)

    @property
    def ui_state(self) -> int:
        """The bits the game sets: the map open, in combat, and the rest.

        Read whatever context_len says (block 16, section 5).  The wiki's
        API:MumbleLink page: "context_len; // Despite the actual context
        containing more data, this value is currently 48", and uiState is the
        first of the "Additional data beyond the <context_len> bytes".  Held to
        context_len, every packet would say "not in combat" for good.
        """
        return self._u32(CONTEXT_AT + CONTEXT_UI_STATE_AT)

    @property
    def process_id(self) -> int:
        """The game's process id, 0 when the block does not say."""
        return self._u32(CONTEXT_AT + CONTEXT_PROCESS_AT)

    @property
    def mount(self) -> int:
        """Which mount he is on, 0 for none - read past context_len, as uiState is."""
        try:
            return int(self.raw[CONTEXT_AT + CONTEXT_MOUNT_AT])
        except IndexError:
            return 0

    def _context_u32(self, at: int) -> int:
        if self.context_length < at + 4:
            return 0
        return self._u32(CONTEXT_AT + at)

    @property
    def character(self) -> str:
        return str(self.identity.get("name") or "")

    def _u32(self, at: int) -> int:
        try:
            return int(struct.unpack_from("<I", self.raw, at)[0])
        except struct.error:
            return 0

    def _text(self, at: int, length: int) -> str:
        """One of the block's wide-character strings, up to its first NUL."""
        try:
            said = self.raw[at:at + length * 2].decode("utf-16-le", "replace")
        except (UnicodeDecodeError, IndexError):
            return ""
        return said.split("\x00", 1)[0].strip()

    @property
    def playing(self) -> bool:
        """Whether this block is a game at all: a name, a tick and a map."""
        return bool(self.ui_tick and self.map_id and self.character)


class Opened:
    """A view of the game's own block: seek, read, close, and nothing else."""

    def __init__(self, handle: Any, address: int, kernel32: Any) -> None:
        self.handle = handle
        self.address = address
        self.kernel32 = kernel32
        self.at = 0

    def seek(self, at: int) -> None:
        self.at = max(0, int(at))

    def read(self, count: int) -> bytes:
        import ctypes

        left = max(0, BLOCK_BYTES - self.at)
        if not left or self.address == 0:
            return b""
        return ctypes.string_at(self.address + self.at, min(int(count), left))

    def close(self) -> None:
        if self.address:
            self.kernel32.UnmapViewOfFile(self.address)
            self.address = 0
        if self.handle:
            self.kernel32.CloseHandle(self.handle)
            self.handle = None


def open_block(tag: str = TAG) -> Any:
    """The game's own block, **opened and never created**.

    The obvious way to read a named piece of shared memory in Python is
    ``mmap.mmap(-1, size, tagname=...)``, and it is wrong here: mmap *creates*
    the mapping when it is not there, read-only, and Windows will then refuse the
    game its own read-write one when it starts.  Measured on 18 September on this
    PC: a writer alone succeeds, a reader beside a writer succeeds, and a writer
    after a read-only open fails with "[WinError 87] The parameter is incorrect".
    A window left open on the PC he plays on would have taken MumbleLink away
    from the game - and from Black Box, which reads it to broadcast his position.

    So the section is opened by name with OpenFileMapping, which creates nothing:
    no mapping means the game is not running on this PC, and that is all it means.
    """
    import os

    if os.name != "nt":
        return None
    import ctypes
    import ctypes.wintypes as wintypes

    FILE_MAP_READ = 0x0004
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenFileMappingW.restype = wintypes.HANDLE
        kernel32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.MapViewOfFile.restype = ctypes.c_void_p
        kernel32.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                           wintypes.DWORD, ctypes.c_size_t]
        kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenFileMappingW(FILE_MAP_READ, False, tag)
        if not handle:
            return None                       # nothing of that name: no game here
        address = kernel32.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, BLOCK_BYTES)
        if not address:
            kernel32.CloseHandle(handle)
            return None
        return Opened(handle, int(address), kernel32)
    except (OSError, ValueError, TypeError, AttributeError):
        return None


class Reader:
    """Reads the block, and remembers whether it is still ticking.

    One of these is kept by the window, and ``look`` is what a screen asks.  A
    game that has been closed leaves its last block behind with the tick frozen,
    so the tick is watched rather than trusted: when it has not moved for
    ``STOPPED_SECONDS`` this PC has no live position and the packets answer.

    A tick that differs from the one remembered is proof only when the last look
    was a moment ago (block 36, section 2; the check of cef1e4f, Finding 2): a
    reader that has never looked, or last looked ``STOPPED_SECONDS`` or more ago,
    remembers a tick the frozen block of a game closed since has moved past - the
    window's reader, asked only when a screen or a watch asks, said "the game runs
    here" 10 s after a made game had ended.  Such a look reads the block again
    ``SECOND_READ_SECONDS`` later, and the game is moving only if the tick moved
    between the two reads.  ``pause`` is how it waits (a test's game ticks in it).
    """

    def __init__(self, *, tag: str = TAG, now: Callable[[], _dt.datetime] | None = None,
                 open_it: Callable[[str], Any] | None = None, machine: str = "",
                 pause: Callable[[float], None] | None = None) -> None:
        self.tag = tag
        self.now = now or _utc_now
        self.open_it = open_it or open_block
        self.pause = pause or time.sleep
        self._machine = machine
        self._map: Any = None
        self._tick: int | None = None
        self._tick_at: _dt.datetime | None = None
        #: When ``ticking`` last looked: a tick newer than a look this old is not proof.
        self._looked_at: _dt.datetime | None = None
        #: The two reads of the last look that could not trust the tick it remembered.
        self.second_read: tuple[int, int] | None = None
        #: The game's window, for the fan's shape: the packet's own rule (block 30).
        self.game_window = GameWindow()
        #: What the last read said, for a screen that asks twice in one pass.
        self.last: Any = None

    # -- one read ------------------------------------------------------------

    def block(self) -> Block | None:
        if self._map is None:
            self._map = self.open_it(self.tag)
            if self._map is None:
                return None
        try:
            self._map.seek(0)
            raw = self._map.read(BLOCK_BYTES)
        except (OSError, ValueError):
            self._forget()
            return None
        if not raw or len(raw) < DESCRIPTION_AT:
            return None
        return Block(raw)

    def _forget(self) -> None:
        try:
            if self._map is not None:
                self._map.close()
        except (OSError, ValueError, BufferError):
            pass
        self._map = None

    def ticking(self, block: Block | None = None) -> bool:
        """Whether the game is moving on this PC right now."""
        block = block if block is not None else self.block()
        if block is None or not block.playing:
            return False
        now = self.now()
        looked, self._looked_at = self._looked_at, now
        if block.ui_tick != self._tick:
            if looked is None or (now - looked).total_seconds() >= STOPPED_SECONDS:
                return self._read_again(block)
            self._tick, self._tick_at = block.ui_tick, now
            return True
        if self._tick_at is None:
            self._tick_at = now
            return True
        return (now - self._tick_at).total_seconds() < STOPPED_SECONDS

    def _read_again(self, first: Block) -> bool:
        """A look that cannot trust the tick it remembers (block 36, section 2): the block read
        again ``SECOND_READ_SECONDS`` later - moving only if the tick moved between the two."""
        self.pause(SECOND_READ_SECONDS)
        again = self.block()
        now = self.now()
        self._looked_at = now
        if again is None or not again.playing:
            self.second_read = (first.ui_tick, -1)
            self._tick, self._tick_at = first.ui_tick, now - _dt.timedelta(seconds=STOPPED_SECONDS)
            return False
        self.second_read = (first.ui_tick, again.ui_tick)
        if again.ui_tick == first.ui_tick:
            # Frozen: remembered as stopped, so a look a moment from now that finds the
            # same tick says so too, and one that finds it moved says the game is back.
            self._tick, self._tick_at = again.ui_tick, now - _dt.timedelta(seconds=STOPPED_SECONDS)
            return False
        self._tick, self._tick_at = again.ui_tick, now
        return True

    def machine(self) -> str:
        if not self._machine:
            from ..processes import machine_name

            self._machine = machine_name()
        return self._machine

    def look(self) -> Any:
        """Where the game says he is, or None when it is not running here.

        The answer is an ordinary :class:`compass.maps.position.Position`, so every
        screen and every sum that already reads a packet reads this the same way -
        with ``source`` saying it came from the game on this PC.  It is the packet
        itself (``position_of``): the facing he asked for on 20 September, and the
        field of view and the game window's size the fan is drawn from (block 30).
        """
        block = self.block()
        if block is None or not block.playing or not self.ticking(block):
            self.last = None
            return None
        self.last = position_of(block, self.machine(), self.now(), self.game_window.size(block))
        return self.last

    def close(self) -> None:
        self._forget()


__all__ = ["TAG", "BLOCK_BYTES", "STOPPED_SECONDS", "SECOND_READ_SECONDS", "FROM_THIS_PC", "UI_BITS", "WINDOW_EVERY_SECONDS", "Block",
           "Reader", "Opened", "GameWindow", "open_block", "game_window_size", "position_of"]
