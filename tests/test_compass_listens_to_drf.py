"""Compass listens to DRF itself, and keeps every message as it arrived (block 17,
section 4).

No live connection to DRF is made here, ever (block 17, section 0): the client
is proven against the suite's own scratch websocket server on 127.0.0.1, written
with the standard library below, which sends both kinds of message, a message
in three fragments, a ping and a close - and, for the size cap, one message
larger than the cap.  The token is a made-up word.
"""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import json
import socket
import statistics
import struct
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass import drf
from tests.compass_support import temp_root

TOKEN = "scratch-token-for-the-suite"
UTC = _dt.timezone.utc

DATA = (b'{"kind":"data","payload":{"character":"Babyrasta","drop":{"items":{"19721":-1,"88145":16},'
        b'"curr":{"1":250},"mf":312,"timestamp":"2026-09-23T23:41:07.1234567Z"}}}')
SESSION = (b'{"kind":"session_update","payload":{"character":"Babyrasta","level":80,"map":1206,'
           b'"start":"2026-09-23T23:00:00Z","end":""}}')
PARTS = [b'{"kind":"data","payload":{"character":"\xc3\x91engo","drop":{"items":{"70093":1},',
         b'"curr":{},"mf":305,',
         b'"timestamp":"2026-09-23T23:41:08.5000000Z"}}}']


def _frame(opcode: int, payload: bytes, *, fin: bool = True) -> bytes:
    head = bytearray([(0x80 if fin else 0) | opcode])
    if len(payload) < 126:
        head.append(len(payload))
    elif len(payload) < 1 << 16:
        head.append(126)
        head += struct.pack(">H", len(payload))
    else:
        head.append(127)
        head += struct.pack(">Q", len(payload))
    return bytes(head) + payload


class ScratchDrf(threading.Thread):
    """A websocket server on this PC that plays one scenario per connection and
    writes down what the client sent it."""

    def __init__(self, scenarios: list[list[tuple]]) -> None:
        super().__init__(daemon=True)
        self.scenarios = list(scenarios)
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(4)
        self.port = self.server.getsockname()[1]
        self.bearers: list[str] = []
        self.pongs: list[bytes] = []
        self.done = threading.Event()

    @property
    def url(self) -> str:
        return f"ws://127.0.0.1:{self.port}/ws"

    def _read_frame(self, conn: socket.socket) -> tuple[int, bytes]:
        def exact(n: int) -> bytes:
            got = b""
            while len(got) < n:
                piece = conn.recv(n - len(got))
                if not piece:
                    raise ConnectionError("closed")
                got += piece
            return got
        first, second = exact(2)
        size = second & 0x7F
        if size == 126:
            size = struct.unpack(">H", exact(2))[0]
        elif size == 127:
            size = struct.unpack(">Q", exact(8))[0]
        assert second & 0x80, "a client frame must be masked"
        mask = exact(4)
        payload = bytes(b ^ mask[n % 4] for n, b in enumerate(exact(size)))
        return first & 0x0F, payload

    def run(self) -> None:
        try:
            for scenario in self.scenarios:
                conn, _ = self.server.accept()
                conn.settimeout(10)
                with conn:
                    request = b""
                    while b"\r\n\r\n" not in request:
                        request += conn.recv(4096)
                    key = [line.split(b":", 1)[1].strip() for line in request.split(b"\r\n")
                           if line.lower().startswith(b"sec-websocket-key:")][0]
                    accept = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11")
                                              .digest())
                    conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                                 b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
                    opcode, bearer = self._read_frame(conn)
                    self.bearers.append(bearer.decode("utf-8"))
                    for step in scenario:
                        if step[0] == "text":
                            conn.sendall(_frame(0x1, step[1]))
                        elif step[0] == "parts":
                            pieces = step[1]
                            for n, piece in enumerate(pieces):
                                conn.sendall(_frame(0x1 if n == 0 else 0x0, piece, fin=n == len(pieces) - 1))
                        elif step[0] == "ping":
                            conn.sendall(_frame(0x9, step[1]))
                            opcode, payload = self._read_frame(conn)
                            if opcode == 0xA:
                                self.pongs.append(payload)
                        elif step[0] == "close":
                            conn.sendall(_frame(0x8, struct.pack(">H", 1000)))
                            try:
                                self._read_frame(conn)
                            except (ConnectionError, OSError):
                                pass
                        elif step[0] == "wait":
                            time.sleep(step[1])
        finally:
            self.done.set()
            self.server.close()


class StopAfter:
    """The listener's sleep, faked: writes the waits down and stops the listener
    after as many as asked."""

    def __init__(self, many: int) -> None:
        self.many = many
        self.waits: list[float] = []
        self.listener: drf.Listener | None = None

    def __call__(self, seconds: float) -> bool:
        self.waits.append(seconds)
        if len(self.waits) >= self.many and self.listener is not None:
            self.listener._stop.set()
            return True
        return False


def lines_of(path: Path) -> list[bytes]:
    return path.read_bytes().split(b"\n")[:-1]


class TheRawFileHoldsEveryFrameByteForByteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = temp_root() / "state"
        self.server = ScratchDrf([[("text", DATA), ("text", SESSION), ("parts", PARTS), ("ping", b"are you there"),
                                   ("close",)]])
        self.server.start()
        self.heard: list[tuple[bytes, drf.Hearing]] = []
        self.sleep = StopAfter(1)
        self.listener = drf.Listener(state_dir=self.state, machine="Chino-Desktop", token=lambda: TOKEN,
                                     url=self.server.url, sleep=self.sleep,
                                     on_frame=lambda payload, hearing: self.heard.append((payload, hearing)))
        self.sleep.listener = self.listener
        self.listener.run()
        self.server.done.wait(10)

    def test_the_token_goes_first_with_bearer_in_front(self) -> None:
        self.assertEqual([f"Bearer {TOKEN}"], self.server.bearers)

    def test_every_frame_is_in_the_raw_file_exactly_as_it_came(self) -> None:
        files = list(drf.raw_folder(self.state, "CHINO-DESKTOP").glob("*.log"))
        self.assertEqual(1, len(files))
        lines = lines_of(files[0])
        frames = [line.split(b"\t", 1)[1] for line in lines if not line.split(b"\t", 1)[1].startswith(b"# ")]
        self.assertEqual([DATA, SESSION, b"".join(PARTS)], frames, "the bytes, unchanged, fragments joined")
        events = [line.split(b"\t", 1)[1].decode() for line in lines if line.split(b"\t", 1)[1].startswith(b"# ")]
        self.assertEqual(["# connected", "# closed by source", "# reconnecting in 2s"], events)
        for line in lines:
            stamp = line.split(b"\t", 1)[0].decode()
            self.assertIsNotNone(_dt.datetime.fromisoformat(stamp).tzinfo, "his local time, with its offset")
        self.assertNotIn(TOKEN.encode(), files[0].read_bytes(), "the token is never in the raw file")

    def test_the_ping_is_answered_with_a_pong(self) -> None:
        self.assertEqual([b"are you there"], self.server.pongs)

    def test_each_frame_is_handed_on_after_its_raw_line_with_where_and_when(self) -> None:
        self.assertEqual([DATA, SESSION, b"".join(PARTS)], [payload for payload, _ in self.heard])
        hearings = [hearing for _, hearing in self.heard]
        self.assertEqual([1, 2, 3], [h.ordinal for h in hearings])
        self.assertEqual(1, len({h.connection for h in hearings}))
        self.assertEqual({"CHINO-DESKTOP"}, {h.machine for h in hearings})
        self.assertFalse(any(h.after_reconnect for h in hearings))

    def test_both_kinds_parse_and_the_unexpected_is_refused(self) -> None:
        data = drf.parse(DATA)
        self.assertEqual(("Babyrasta", 312, ((19721, -1), (88145, 16)), ((1, 250),)),
                         (data.drop.character, data.drop.magic_find, data.drop.items, data.drop.currencies))
        self.assertEqual("2026-09-23T23:41:07.1234560+00:00", drf.seven_digits(data.drop.at))
        session = drf.parse(SESSION).session
        self.assertEqual(("Babyrasta", 80, 1206, None), (session.character, session.level, session.map_id,
                                                         session.end))
        self.assertEqual("Ñengo", drf.parse(b"".join(PARTS)).drop.character)
        for bad in (b"not json", b"[]", b'{"kind":"data"}', b'{"kind":"news","payload":{}}',
                    b'{"kind":"data","payload":{"drop":{"timestamp":"yesterday"}}}'):
            self.assertIsNone(drf.parse(bad), bad)


class TheWaitsBetweenTriesTests(unittest.TestCase):
    def test_2_4_8_16_32_60_60_and_a_clean_run_starts_again_at_2(self) -> None:
        tries = []

        class CleanRun:
            def send_text(self, text):   # noqa: ANN001, ANN202
                pass

            def receive(self):          # noqa: ANN202
                raise drf.ClosedBySource()

            def close(self):            # noqa: ANN202
                pass

        def connect(url, stopped):     # noqa: ANN001, ANN202
            tries.append(url)
            if len(tries) == 8:
                return CleanRun()
            raise ConnectionRefusedError("nobody there")

        sleep = StopAfter(9)
        listener = drf.Listener(state_dir=temp_root() / "state", machine="DEDICATED-PC", token=lambda: TOKEN,
                                url="ws://127.0.0.1:9/ws", sleep=sleep, connect=connect)
        sleep.listener = listener
        listener.run()
        self.assertEqual([2, 4, 8, 16, 32, 60, 60, 2, 4], sleep.waits)
        self.assertEqual([drf.backoff(n) for n in range(8)], [2, 4, 8, 16, 32, 60, 60, 60])

    def test_unreachable_since_the_first_failure_trying_again(self) -> None:
        clock = [_dt.datetime(2026, 9, 24, 0, 12, tzinfo=UTC)]

        def connect(url, stopped):     # noqa: ANN001, ANN202
            clock[0] += _dt.timedelta(seconds=10)
            raise ConnectionRefusedError("nobody there")

        sleep = StopAfter(3)
        listener = drf.Listener(state_dir=temp_root() / "state", machine="DEDICATED-PC", token=lambda: TOKEN,
                                url="ws://127.0.0.1:9/ws", sleep=sleep, connect=connect, now=lambda: clock[0])
        sleep.listener = listener
        listener.run()
        said = listener.status()
        self.assertEqual((drf.UNREACHABLE, "2026-09-24T00:12:10+00:00"), (said["state"], said["since"]))


class TheSizeCapTests(unittest.TestCase):
    def test_a_message_past_the_cap_drops_the_connection_and_says_so_in_the_raw_file(self) -> None:
        state = temp_root() / "state"
        server = ScratchDrf([[("text", DATA), ("text", b"x" * (drf.MAX_MESSAGE_BYTES + 1)), ("wait", 0.5)]])
        server.start()
        sleep = StopAfter(1)
        listener = drf.Listener(state_dir=state, machine="DEDICATED-PC", token=lambda: TOKEN, url=server.url,
                                sleep=sleep)
        sleep.listener = listener
        listener.run()
        server.done.wait(10)
        raw = next(drf.raw_folder(state, "DEDICATED-PC").glob("*.log"))
        events = [line.split(b"\t", 1)[1] for line in lines_of(raw)]
        self.assertEqual([b"# connected", DATA, b"# message too large", b"# reconnecting in 2s"], events)


class NoTokenTests(unittest.TestCase):
    def test_the_words_on_the_scratch_health_file_and_a_look_every_30_seconds(self) -> None:
        from compass.market import HEALTH_FILENAME, MarketRecorder
        from compass.watchlist import Watchlist
        from tests.compass_support import make_settings

        root = temp_root()
        settings = make_settings(root)
        client = mock.Mock(requests_made=0, has_key=True,
                           limiter=mock.Mock(snapshot=lambda: {"level": 300, "capacity": 300, "rate_limit_hits": 0}))
        recorder = MarketRecorder(client, settings, watchlist=Watchlist(settings.market.watchlist_file))
        recorder.key_words = lambda: ""            # the fake client has no key history to put in words
        sleep = StopAfter(2)
        recorder.drf = drf.Listener(state_dir=settings.storage.state_directory, machine=recorder.machine,
                                    token=drf.token_reader(settings), sleep=sleep, url="ws://127.0.0.1:9/ws")
        sleep.listener = recorder.drf
        recorder.drf.run()
        self.assertEqual([30.0, 30.0], sleep.waits)
        said = json.loads(recorder.write_health().read_text(encoding="utf-8"))["drf"]
        self.assertEqual("not listening, no DRF token in config.local.json", said["words"])
        self.assertEqual(("not listening", "no DRF token in config.local.json", 0),
                         (said["state"], said["reason"], said["messages_today"]))
        raw = next(drf.raw_folder(settings.storage.state_directory, recorder.machine).glob("*.log"))
        self.assertEqual([b"# no token"], [line.split(b"\t", 1)[1] for line in lines_of(raw)],
                         "said once, not every thirty seconds")
        self.assertTrue((Path(settings.storage.state_directory) / "market" / HEALTH_FILENAME).is_file())

    def test_the_settings_carry_the_token_and_never_print_it(self) -> None:
        from gw2api.settings import DrfSettings

        self.assertNotIn("secret-word", repr(DrfSettings(token="secret-word")))


from tests.test_the_two_pcs_merge import NOW, TwoPCs  # noqa: E402


class TheWindowsRawFileTravelsTests(TwoPCs):
    def test_appended_to_peers_machine_drf_raw_on_the_nas_whole_lines_only_and_kept(self) -> None:
        from compass import records

        with self.as_b():
            machine = records.machine_now()
            raw = drf.RawFile(self.b_state, machine)
            raw.event("connected", NOW)
            raw.frame(DATA, NOW)
        self.refresh_b(minutes=2)
        nas_copy = self.mirror / "peers" / machine / "drf" / "raw" / f"{NOW:%Y-%m-%d}.log"
        mine = drf.raw_path(self.b_state, machine, NOW)
        self.assertEqual(mine.read_bytes(), nas_copy.read_bytes(), "byte for byte")
        with self.as_b():
            raw.frame(SESSION, NOW)
            raw.close()
        with mine.open("ab") as out:
            out.write(b"2026-09-23T19:41:09.000000-04:00\t{\"kind\":\"da")    # a line still being written
        self.refresh_b(minutes=3)
        self.assertEqual(3, len(lines_of(nas_copy)), "only whole lines travel")
        self.assertTrue(nas_copy.read_bytes().endswith(SESSION + b"\n"))
        self.merge_on_a(minutes=3)
        self.assertTrue(nas_copy.is_file(), "kept on the NAS: nobody merges it, nothing removes it")


class NoTestEverReachesDrfTests(unittest.TestCase):
    def test_a_listener_pointed_at_drf_in_a_test_run_never_connects(self) -> None:
        asked = []
        listener = drf.Listener(state_dir=temp_root() / "state", machine="DEDICATED-PC", token=lambda: TOKEN,
                                connect=lambda url, stopped: asked.append(url))
        self.assertEqual("wss://drf.rs/ws", listener.url)
        listener.run()
        self.assertEqual([], asked)
        self.assertEqual((drf.NOT_LISTENING, drf.A_TEST_RUN), (listener.state, listener.reason))


class TheRawLineIsWrittenAtOnceTests(unittest.TestCase):
    def test_milliseconds_from_a_frames_arrival_to_its_raw_line(self) -> None:
        state = temp_root() / "state"
        many = 300
        server = ScratchDrf([[("text", DATA)] * many + [("close",)]])
        server.start()
        took: list[float] = []

        def on_frame(payload, hearing):  # noqa: ANN001, ANN202 - called after the raw line is flushed
            took.append((time.perf_counter() - hearing.arrived_counter) * 1000.0)

        sleep = StopAfter(1)
        listener = drf.Listener(state_dir=state, machine="DEDICATED-PC", token=lambda: TOKEN, url=server.url,
                                sleep=sleep, on_frame=on_frame)
        sleep.listener = listener
        listener.run()
        server.done.wait(10)
        self.assertEqual(many, len(took))
        took.sort()
        said = (f"[raw line timing] {many} frames: median {statistics.median(took):.3f} ms, "
                f"95th {took[int(many * 0.95)]:.3f} ms, most {took[-1]:.3f} ms")
        print(said, file=sys.stderr)
        self.assertLess(statistics.median(took), 50.0)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
