"""Compass listens to DRF itself (block 17, section 4; block B, piece 1).

Until this block a drop reached Compass only as a row of Black Box's archive,
read from the NAS copy or the live file.  Now Compass hears DRF's live feed
itself - in the recorder on DEDICATED-PC, always, and in the window on the PC he
plays on while it is open: two listeners on one token, which DRF serves (THE
list, item 66, measured on his own PCs on 20 September).

The feed, as Black Box's DrfLiveClient.cs and DrfMessage.cs found it:

* wss://drf.rs/ws.  After the socket opens the client sends ONE text frame,
  "Bearer <token>", and then only reads.
* Each text frame is one JSON message of two kinds.  "data": the character, the
  drop - its items and currencies as id -> signed amount, the magic find in
  force ("mf") and a UTC timestamp with a fraction.  "session_update": the
  character, level, map, start and end - the only place the feed names a map.
  The shape is no published contract: anything unexpected is refused, never
  guessed at.
* No identifier, no acknowledgement, no sequence, no replay.  A message lost
  between DRF and the listener leaves no trace, and a reconnect is the one
  place a repeat is possible - so every connection event is written down.

Compass has no runtime dependency on purpose (requirements.txt), and no
websocket library is installed on either PC, so the client below is the
standard library's socket and ssl: the opening handshake with a random key and
its accept check, masked client frames, text frames, fragments joined, a ping
answered with a pong, a close answered, and a size cap that drops the
connection the way Black Box's does.

THE RAW FILE.  Every text frame is written the moment it arrives, before any
parsing, by the listener thread itself: one line is the local ISO time, a tab,
and the frame's text exactly as it came (the bytes unchanged), to
``state/drf/raw/<MACHINE>/<UTC date>.log`` on the PC that heard it.  The
connection's own events ("connected", "closed by source", "reconnecting in 8s",
"no token", "message too large") go in the same file on lines marked "# ", so a
reconnect's boundary is visible in it.  A plain file, kept for ever: nothing
merges it and no screen reads it (his decision).

Nothing waits on anything else (section 4d): the raw line first, on this
thread; whatever reads the frame next (the drop record, the alert) is handed it
after, and must not hold the next frame up.  The token is his alone: it is never
logged, never written to the raw file, never put in a health file.

HEARING NEVER WAITS FOR JUDGING (block 29, section 1).  The listener's own thread
does only this: read the frame, write its raw line, put it on an in-order queue,
read the next.  A thread of its own takes the queue in order and hands each frame
to its reader (``on_frame``).  Under his festival hour the window's reader judged
each drop on the listener's thread, and DRF reached that PC only as fast as it
judged: 66 minutes late at the end, 16,027 of 39,758 messages heard (the flood
test of 27 September).
"""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import json
import os
import queue
import socket
import ssl
import struct
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit

#: DRF's live feed (Black Box's DrfLiveClient.cs, line 17).
ENDPOINT = "wss://drf.rs/ws"
#: A message that grows past this drops the connection (Black Box's MaxMessageBytes).
MAX_MESSAGE_BYTES = 256 * 1024
#: With no token set, how long before looking again (DrfLiveClient.cs 53-57).
NO_TOKEN_WAIT_SECONDS = 30.0
#: The reconnect waits: 2, 4, 8 ... capped at 60 seconds; a clean run resets them.
FIRST_WAIT_SECONDS = 2.0
LONGEST_WAIT_SECONDS = 60.0
#: How long one read waits before it looks whether it was asked to stop.
READ_TIMEOUT_SECONDS = 1.0
CONNECT_TIMEOUT_SECONDS = 30.0

DIRNAME = "drf"
RAW_DIRNAME = "raw"

KIND_DATA = "data"
KIND_SESSION = "session_update"

#: The listener's three states, and the health words each one carries.
LISTENING, NOT_LISTENING, UNREACHABLE = "listening", "not listening", "unreachable"
NO_TOKEN = "no DRF token in config.local.json"
NOT_LISTENING_NO_TOKEN = f"{NOT_LISTENING}, {NO_TOKEN}"

#: The connection's own lines in the raw file start with this, after the time.
EVENT_MARK = "# "
CONNECTED = "connected"
CLOSED_BY_SOURCE = "closed by source"
TOO_LARGE = "message too large"
NO_TOKEN_EVENT = "no token"
RECONNECTING = "reconnecting in {seconds}s"
DISCONNECTED = "disconnected: {why}"
STOPPED = "listening stopped"

_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_TEXT, _BINARY, _CONTINUATION, _CLOSE, _PING, _PONG = 0x1, 0x2, 0x0, 0x8, 0x9, 0xA


# ------------------------------------------------------------ the socket ----

class WebSocketError(Exception):
    """The connection cannot go on: a handshake refused, a frame the protocol forbids."""


class ClosedBySource(WebSocketError):
    """DRF closed the connection."""


class TooLarge(WebSocketError):
    """A message grew past MAX_MESSAGE_BYTES."""


class Stopped(Exception):
    """The listener was asked to stop while waiting on the socket."""


class WebSocket:
    """One client connection, on the standard library's socket and ssl.

    ``open()`` does the opening handshake; ``send_text()`` sends one masked text
    frame; ``receive()`` answers with the next whole message's bytes - pings
    answered with pongs on the way, fragments joined - or raises ClosedBySource,
    TooLarge or WebSocketError."""

    def __init__(self, url: str, *, timeout: float = READ_TIMEOUT_SECONDS,
                 connect_timeout: float = CONNECT_TIMEOUT_SECONDS, max_bytes: int = MAX_MESSAGE_BYTES,
                 stopped: Callable[[], bool] | None = None, ssl_context: ssl.SSLContext | None = None) -> None:
        self.url = url
        self.timeout = float(timeout)
        self.connect_timeout = float(connect_timeout)
        self.max_bytes = int(max_bytes)
        self.stopped = stopped or (lambda: False)
        self.ssl_context = ssl_context
        self.sock: socket.socket | None = None
        self._buffer = b""

    # -- the opening handshake ---------------------------------------------------

    def open(self) -> "WebSocket":
        parts = urlsplit(self.url)
        if parts.scheme not in ("ws", "wss") or not parts.hostname:
            raise WebSocketError(f"not a websocket address: {parts.scheme}://{parts.hostname}")
        secure = parts.scheme == "wss"
        port = parts.port or (443 if secure else 80)
        raw = socket.create_connection((parts.hostname, port), timeout=self.connect_timeout)
        try:
            if secure:
                context = self.ssl_context or ssl.create_default_context()
                raw = context.wrap_socket(raw, server_hostname=parts.hostname)
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            host = parts.hostname if parts.port is None else f"{parts.hostname}:{port}"
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            raw.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n"
                         f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                         f"Sec-WebSocket-Version: 13\r\n\r\n").encode("ascii"))
            answer = b""
            while b"\r\n\r\n" not in answer:
                piece = raw.recv(4096)
                if not piece:
                    raise WebSocketError("the server closed the connection during the handshake")
                answer += piece
                if len(answer) > 65536:
                    raise WebSocketError("the handshake's answer is too long")
            head, self._buffer = answer.split(b"\r\n\r\n", 1)
            lines = head.decode("latin-1").split("\r\n")
            if " 101 " not in f"{lines[0]} ":
                raise WebSocketError(f"the server refused the websocket: {lines[0][:80]}")
            headers = {}
            for line in lines[1:]:
                name, _, value = line.partition(":")
                headers[name.strip().lower()] = value.strip()
            expected = base64.b64encode(hashlib.sha1((key + _GUID).encode("ascii")).digest()).decode("ascii")
            if headers.get("sec-websocket-accept") != expected:
                raise WebSocketError("the server's handshake answer does not match the key")
            raw.settimeout(self.timeout)
        except BaseException:
            raw.close()
            raise
        self.sock = raw
        return self

    # -- frames ---------------------------------------------------------------------

    def _send(self, opcode: int, payload: bytes) -> None:
        if self.sock is None:
            raise WebSocketError("not open")
        mask = os.urandom(4)
        head = bytearray([0x80 | opcode])
        size = len(payload)
        if size < 126:
            head.append(0x80 | size)
        elif size < 1 << 16:
            head.append(0x80 | 126)
            head += struct.pack(">H", size)
        else:
            head.append(0x80 | 127)
            head += struct.pack(">Q", size)
        head += mask
        masked = bytes(b ^ mask[n % 4] for n, b in enumerate(payload))
        self.sock.sendall(bytes(head) + masked)

    def send_text(self, text: str) -> None:
        self._send(_TEXT, text.encode("utf-8"))

    def _read(self, many: int) -> bytes:
        while len(self._buffer) < many:
            if self.stopped():
                raise Stopped()
            try:
                piece = self.sock.recv(max(65536, many - len(self._buffer))) if self.sock else b""
            except (socket.timeout, TimeoutError):
                continue
            except ssl.SSLWantReadError:
                continue
            if not piece:
                raise WebSocketError("the connection was lost")
            self._buffer += piece
        taken, self._buffer = self._buffer[:many], self._buffer[many:]
        return taken

    def _frame(self) -> tuple[bool, int, bytes]:
        first, second = self._read(2)
        fin, opcode = bool(first & 0x80), first & 0x0F
        if second & 0x80:
            raise WebSocketError("the server masked a frame, which the protocol forbids")
        size = second & 0x7F
        if size == 126:
            size = struct.unpack(">H", self._read(2))[0]
        elif size == 127:
            size = struct.unpack(">Q", self._read(8))[0]
        if size > self.max_bytes:
            raise TooLarge(size)
        return fin, opcode, self._read(size) if size else b""

    def receive(self) -> bytes:
        """The next whole message's bytes."""
        message = bytearray()
        started = False
        while True:
            fin, opcode, payload = self._frame()
            if opcode == _PING:
                self._send(_PONG, payload)
                continue
            if opcode == _PONG:
                continue
            if opcode == _CLOSE:
                try:
                    self._send(_CLOSE, payload[:2])
                except OSError:
                    pass
                raise ClosedBySource()
            if opcode in (_TEXT, _BINARY):
                if started:
                    raise WebSocketError("a new message began before the last one ended")
                started = True
            elif opcode == _CONTINUATION:
                if not started:
                    raise WebSocketError("a continuation with no message to continue")
            else:
                raise WebSocketError(f"a frame of an unknown kind ({opcode})")
            message += payload
            if len(message) > self.max_bytes:
                raise TooLarge(len(message))
            if fin:
                return bytes(message)

    def close(self) -> None:
        sock, self.sock = self.sock, None
        if sock is None:
            return
        try:
            self.sock = sock
            self._send(_CLOSE, struct.pack(">H", 1000))
        except OSError:
            pass
        finally:
            self.sock = None
            try:
                sock.close()
            except OSError:
                pass


# ------------------------------------------------------------ the message ----

@dataclass(frozen=True)
class Drop:
    """A "data" message: one drop as DRF sent it."""

    character: str
    magic_find: int | None
    #: DRF's own UTC time of the drop, with its fraction, as a moment...
    at: _dt.datetime
    #: ...and as DRF wrote it.
    stamp: str
    items: tuple[tuple[int, int], ...] = ()
    currencies: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class Session:
    """A "session_update" message: the only place the feed names a map."""

    character: str
    level: int | None
    map_id: int | None
    start: _dt.datetime | None
    end: _dt.datetime | None


@dataclass(frozen=True)
class Message:
    kind: str
    drop: Drop | None = None
    session: Session | None = None


def _when(said: Any) -> _dt.datetime | None:
    if not isinstance(said, str) or not said.strip():
        return None
    try:
        found = _dt.datetime.fromisoformat(said.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo is not None else found.replace(tzinfo=_dt.timezone.utc)


def _whole(said: Any) -> int | None:
    if isinstance(said, bool) or not isinstance(said, int):
        return None
    return int(said)


def _deltas(said: Any) -> tuple[tuple[int, int], ...]:
    """An object of id -> signed amount, {"19721": -4, "88145": 16}; anything
    else in it is left out, never guessed at (DrfMessage.cs 88-104)."""
    if not isinstance(said, Mapping):
        return ()
    out = []
    for name, amount in said.items():
        if not isinstance(name, str) or not name.isdigit():
            continue
        if isinstance(amount, bool) or not isinstance(amount, int):
            continue
        out.append((int(name), int(amount)))
    return tuple(out)


def parse(frame: bytes | str) -> Message | None:
    """One frame as a message, or None: anything the observed shape does not
    have is refused (a kind and a payload; for data, payload.character and
    payload.drop with items, curr, mf and timestamp; for session_update,
    payload.character, level, map, start and end)."""
    try:
        root = json.loads(frame.decode("utf-8") if isinstance(frame, (bytes, bytearray)) else frame)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(root, Mapping):
        return None
    kind, payload = root.get("kind"), root.get("payload")
    if not isinstance(payload, Mapping):
        return None
    if kind == KIND_DATA:
        drop = payload.get("drop")
        if not isinstance(drop, Mapping):
            return None
        stamp = drop.get("timestamp")
        at = _when(stamp)
        if at is None:
            return None
        character = payload.get("character")
        return Message(kind=KIND_DATA, drop=Drop(
            character=character if isinstance(character, str) else "",
            magic_find=_whole(drop.get("mf")), at=at.astimezone(_dt.timezone.utc), stamp=str(stamp),
            items=_deltas(drop.get("items")), currencies=_deltas(drop.get("curr"))))
    if kind == KIND_SESSION:
        character = payload.get("character")
        return Message(kind=KIND_SESSION, session=Session(
            character=character if isinstance(character, str) else "", level=_whole(payload.get("level")),
            map_id=_whole(payload.get("map")), start=_when(payload.get("start")), end=_when(payload.get("end"))))
    return None


def seven_digits(at: _dt.datetime) -> str:
    """A moment the way Black Box's archive writes one: UTC, seven digits of
    fraction, "+00:00" - so a Compass time and an archive time compare as text."""
    at = at.astimezone(_dt.timezone.utc)
    return at.strftime("%Y-%m-%dT%H:%M:%S") + f".{at.microsecond:06d}0+00:00"


# ------------------------------------------------------------ the raw file ----

def raw_folder(state_dir: str | Path, machine: str) -> Path:
    return Path(state_dir) / DIRNAME / RAW_DIRNAME / str(machine).upper()


def raw_path(state_dir: str | Path, machine: str, at: _dt.datetime) -> Path:
    return raw_folder(state_dir, machine) / f"{at.astimezone(_dt.timezone.utc):%Y-%m-%d}.log"


def local_iso(at: _dt.datetime) -> str:
    """His clock, to the microsecond, with its offset: "2026-09-23T20:41:07.123456-04:00"."""
    return at.astimezone().isoformat(timespec="microseconds")


class RawFile:
    """Every frame as it came, one line each, for ever (section 4c).  The day's
    file is kept open and each line flushed as it is written."""

    def __init__(self, state_dir: str | Path, machine: str) -> None:
        self.state_dir = Path(state_dir)
        self.machine = str(machine).upper()
        self._lock = threading.Lock()
        self._handle: Any = None
        self._path: Path | None = None

    def path(self, at: _dt.datetime) -> Path:
        return raw_path(self.state_dir, self.machine, at)

    def _line(self, head: bytes, body: bytes, at: _dt.datetime) -> Path:
        path = self.path(at)
        with self._lock:
            if self._path != path:
                self._close()
                path.parent.mkdir(parents=True, exist_ok=True)
                self._handle = path.open("ab")
                self._path = path
            self._handle.write(head + b"\t" + body + b"\n")
            self._handle.flush()
        return path

    def frame(self, payload: bytes, at: _dt.datetime) -> Path:
        """The frame's bytes exactly as received, after his local time and a tab."""
        return self._line(local_iso(at).encode("ascii"), bytes(payload), at)

    def event(self, words: str, at: _dt.datetime) -> Path:
        """A line of the connection's own, marked "# " so it is never read as a frame."""
        return self._line(local_iso(at).encode("ascii"), (EVENT_MARK + words).encode("utf-8"), at)

    def _close(self) -> None:
        if self._handle is not None:
            try:
                self._handle.close()
            except OSError:
                pass
        self._handle, self._path = None, None

    def close(self) -> None:
        with self._lock:
            self._close()


# ------------------------------------------------------------ the listener ----

@dataclass(frozen=True)
class Hearing:
    """Where and when one frame was heard: the connection (a new identity on
    every reconnect, as Black Box's ConnectionId), its place in that connection,
    the moment it arrived, and whether the connection followed a lost one - the
    one place a repeat is possible."""

    machine: str
    connection: str
    ordinal: int
    arrived_at: _dt.datetime
    after_reconnect: bool = False
    connected_at: _dt.datetime | None = None
    #: time.perf_counter() when the whole frame had arrived, for the timings.
    arrived_counter: float = 0.0


def backoff(attempt: int) -> float:
    """The wait before reconnect number ``attempt`` (0 first): 2, 4, 8, 16, 32, 60, 60 ..."""
    return min(LONGEST_WAIT_SECONDS, FIRST_WAIT_SECONDS * (2 ** max(0, int(attempt))))


def token_reader(settings: Any) -> Callable[[], str | None]:
    """His token, read afresh from the settings file each time it is asked for -
    so a token he adds is heard within the thirty seconds, with no restart.  Never
    logged: the value goes to the socket and nowhere else."""
    def read() -> str | None:
        path = getattr(settings, "config_path", None)
        if path:
            try:
                raw = json.loads(Path(path).read_text(encoding="utf-8"))
                said = (raw.get("drf") or {}).get("token") if isinstance(raw, Mapping) else None
                if isinstance(said, str) and said.strip():
                    return said.strip()
                return None
            except (OSError, ValueError, AttributeError):
                pass
        said = getattr(getattr(settings, "drf", None), "token", None)
        return said.strip() if isinstance(said, str) and said.strip() else None
    return read


def utc_now() -> _dt.datetime:
    return _dt.datetime.now(tz=_dt.timezone.utc)


#: What a listener says in a test run that was pointed at anything but this PC.
A_TEST_RUN = "a test run never connects to DRF"


def _a_test_run() -> bool:
    from gw2api.settings import PATHS_ONLY_UNDER_ENV

    return bool(os.environ.get(PATHS_ONLY_UNDER_ENV))


def _this_pc(url: str) -> bool:
    return (urlsplit(url).hostname or "") in ("127.0.0.1", "localhost", "::1")


class Listener:
    """One listener on one PC: a thread of its own that connects, sends the
    token, and hands every frame on - raw line first.

    ``on_frame(payload, hearing)`` is called after the raw line is written, in the
    order the frames came, on the listener's hand-on thread - never on the thread
    that reads the socket (block 29, section 1): however long a reader of the frame
    takes, the next frame is read at the feed's pace."""

    def __init__(self, *, state_dir: str | Path, machine: str, token: Callable[[], str | None],
                 on_frame: Callable[[bytes, Hearing], None] | None = None, url: str = ENDPOINT,
                 log: Any = None, now: Callable[[], _dt.datetime] = utc_now,
                 sleep: Callable[[float], bool] | None = None,
                 connect: Callable[[str, Callable[[], bool]], Any] | None = None) -> None:
        self.state_dir = Path(state_dir)
        self.machine = str(machine).upper()
        self.token = token
        self.on_frame = on_frame
        self.url = url
        self.log = log
        self.now = now
        self._stop = threading.Event()
        #: Set when the token in the settings file changed (block 18, section 5): a
        #: wait for the token, or between connections, ends at once.
        self._wake = threading.Event()
        self.sleep = sleep or self._wait
        self.connect = connect or (lambda url, stopped: WebSocket(url, stopped=stopped).open())
        self.raw = RawFile(self.state_dir, self.machine)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._socket: Any = None
        # The health file's part (section 4e).
        self.state = NOT_LISTENING
        self.reason = ""
        self.since: _dt.datetime | None = None
        self.messages_today = 0
        self._today = ""
        self.last_message_at: _dt.datetime | None = None
        self.frames = 0
        self.attempt = 0
        self.connections = 0
        self.problem = ""
        #: The frames heard and not handed on yet, in order (block 29, section 1), the
        #: thread that hands them on, and how many it has handed.
        self._handing: queue.Queue = queue.Queue()
        self._hand_thread: threading.Thread | None = None
        self.handed = 0

    # -- running ------------------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self.run, name=f"compass-drf-{self.machine}", daemon=True)
        self._thread.start()

    def stop(self, wait: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        sock = self._socket
        if sock is not None:
            try:
                sock.close()
            except Exception:  # noqa: BLE001 - stopping never fails
                pass
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(wait)
        try:
            self.raw.event(STOPPED, self.now())
        except OSError:
            pass
        self.raw.close()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def _wait(self, seconds: float) -> bool:
        """Wait, ending early when stopped or woken.  True when stopped."""
        deadline = time.monotonic() + max(0.0, float(seconds))
        while not self._stop.is_set():
            left = deadline - time.monotonic()
            if left <= 0:
                return False
            if self._wake.wait(min(left, 0.5)):
                self._wake.clear()
                return self._stop.is_set()
        return True

    def token_changed(self) -> None:
        """The token was saved (or removed) through the window's Settings screen
        (block 18, section 5): it is taken at once rather than within the thirty
        seconds - a connection on a token that is no longer the one saved ends,
        and the next one starts on the new token without the backoff's wait."""
        self.attempt = 0
        sock, used = self._socket, getattr(self, "_token_in_use", None)
        if sock is not None and used != self.token():
            try:
                sock.close()
            except Exception:  # noqa: BLE001 - it ends either way
                pass
        self._wake.set()

    def run(self) -> None:
        self._start_handing()
        try:
            self._run()
        finally:
            self._finish_handing()
            self.raw.close()

    # -- handing the frames on (block 29, section 1) -------------------------------

    def _start_handing(self) -> None:
        if self._hand_thread is not None and self._hand_thread.is_alive():
            return
        self._hand_thread = threading.Thread(target=self._hand_on, name=f"compass-drf-hand-{self.machine}",
                                             daemon=True)
        self._hand_thread.start()

    def _hand_on(self) -> None:
        """Every frame heard, to its reader, in the order heard - until the listening
        ends and the last one heard has been handed on."""
        while True:
            one = self._handing.get()
            if one is None:
                return
            payload, hearing = one
            if self.on_frame is not None:
                try:
                    self.on_frame(payload, hearing)
                except Exception as exc:  # noqa: BLE001 - a reader of the frame never stops the listening
                    if self.log is not None:
                        self.log.warning("a DRF frame's reader failed: %s", exc)
            with self._lock:
                self.handed += 1

    def _finish_handing(self, wait: float = 30.0) -> None:
        """The listening has ended: every frame already heard is handed on before the
        hand-on thread goes, so a stop never loses one."""
        thread = self._hand_thread
        if thread is None:
            return
        self._handing.put(None)
        if thread is not threading.current_thread():
            thread.join(wait)
        self._hand_thread = None

    @property
    def waiting(self) -> int:
        """Frames heard and not handed on yet."""
        return self._handing.qsize()

    def _run(self) -> None:
        lost = False
        if _a_test_run() and not _this_pc(self.url):
            # No test ever reaches DRF: while the suite runs, only a server on
            # this PC may be listened to (block 17, section 0).
            self._set(NOT_LISTENING, A_TEST_RUN)
            return
        while not self.stopped:
            token = self.token()
            if not token:
                if (self.state, self.reason) != (NOT_LISTENING, NO_TOKEN):
                    self._event(NO_TOKEN_EVENT)
                self._set(NOT_LISTENING, NO_TOKEN)
                if self.sleep(NO_TOKEN_WAIT_SECONDS) or self.stopped:
                    break
                continue
            clean = self._one_connection(token, after_reconnect=lost)
            if self.stopped:
                break
            lost = True
            # A clean run resets the waits (DrfLiveClient.cs 64): a connection
            # that ended because the source closed it, or because a message was
            # too large, rather than one that failed.
            if clean:
                self.attempt = 0
            wait = backoff(self.attempt)
            self.attempt += 1
            self._event(RECONNECTING.format(seconds=f"{wait:.0f}"))
            if self.sleep(wait) or self.stopped:
                break

    def _one_connection(self, token: str, *, after_reconnect: bool) -> bool:
        """One connection, read until it ends.  True for a clean end."""
        try:
            sock = self.connect(self.url, lambda: self.stopped)
        except (OSError, WebSocketError, ssl.SSLError) as exc:
            self._unreachable(exc)
            return False
        self._socket = sock
        self._token_in_use = token
        connection = uuid.uuid4().hex
        connected_at = self.now()
        ordinal = 0
        try:
            sock.send_text(token if token.startswith("Bearer ") else f"Bearer {token}")
            self.connections += 1
            self._set(LISTENING, "", since=connected_at)
            self._event(CONNECTED)
            while not self.stopped:
                payload = sock.receive()
                counter = time.perf_counter()
                at = self.now()
                ordinal += 1
                self._heard(payload, Hearing(machine=self.machine, connection=connection, ordinal=ordinal,
                                             arrived_at=at, after_reconnect=after_reconnect,
                                             connected_at=connected_at, arrived_counter=counter))
            return True
        except Stopped:
            return True
        except ClosedBySource:
            self._event(CLOSED_BY_SOURCE)
            self._set(UNREACHABLE, "closed by source")
            return True
        except TooLarge:
            self._event(TOO_LARGE)
            self._set(UNREACHABLE, TOO_LARGE)
            return True
        except (OSError, WebSocketError, ssl.SSLError) as exc:
            self._unreachable(exc)
            return False
        finally:
            self._socket = None
            self._token_in_use = None
            try:
                sock.close()
            except Exception:  # noqa: BLE001
                pass

    def _heard(self, payload: bytes, hearing: Hearing) -> None:
        # The raw line first, before anything reads the frame (section 4c/4d).
        try:
            self.raw.frame(payload, hearing.arrived_at)
        except OSError as exc:
            self.problem = f"the raw file could not be written: {exc}"
            if self.log is not None:
                self.log.warning("DRF raw file not written: %s", exc)
        day = hearing.arrived_at.astimezone().date().isoformat()
        with self._lock:
            if day != self._today:
                self._today, self.messages_today = day, 0
            self.messages_today += 1
            self.frames += 1
            self.last_message_at = hearing.arrived_at
        # ...then on the in-order queue, and the next frame is read at once: its reader
        # runs on the hand-on thread, never here (block 29, section 1).
        self._handing.put((payload, hearing))

    # -- what it says ---------------------------------------------------------------

    def _event(self, words: str) -> None:
        try:
            self.raw.event(words, self.now())
        except OSError as exc:
            self.problem = f"the raw file could not be written: {exc}"
        if self.log is not None:
            self.log.info("DRF %s", words)

    def _unreachable(self, exc: BaseException) -> None:
        why = type(exc).__name__
        self._event(DISCONNECTED.format(why=why))
        self._set(UNREACHABLE, why)

    def _set(self, state: str, reason: str, *, since: _dt.datetime | None = None) -> None:
        with self._lock:
            if state != self.state or since is not None:
                self.since = since or self.now()
            self.state, self.reason = state, reason

    def status(self) -> dict[str, Any]:
        """The health file's "drf" part (section 4e)."""
        with self._lock:
            today = self.messages_today if self._today == self.now().astimezone().date().isoformat() else 0
            said = {"state": self.state, "reason": self.reason,
                    "since": self.since.isoformat() if self.since else None,
                    "messages_today": today,
                    "last_message_at": self.last_message_at.isoformat() if self.last_message_at else None,
                    "raw_path": str(self.raw.path(self.now())), "machine": self.machine,
                    "connections": self.connections, "problem": self.problem}
        if self.state == NOT_LISTENING and self.reason == NO_TOKEN:
            said["words"] = NOT_LISTENING_NO_TOKEN
        return said


__all__ = ["ENDPOINT", "MAX_MESSAGE_BYTES", "WebSocket", "WebSocketError", "ClosedBySource", "TooLarge",
           "Drop", "Session", "Message", "parse", "seven_digits", "RawFile", "raw_folder", "raw_path",
           "local_iso", "Hearing", "Listener", "backoff", "token_reader", "LISTENING", "NOT_LISTENING",
           "UNREACHABLE", "NO_TOKEN", "NOT_LISTENING_NO_TOKEN", "KIND_DATA", "KIND_SESSION", "EVENT_MARK"]
