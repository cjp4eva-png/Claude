"""A browser that drops a connection gets one quiet line, not a stack.

The standard library prints a whole socketserver traceback into the window's log
when a browser navigates away mid-response.  It is not a fault of ours and there
is nothing to do about it.

Both ways of dropping one are the same thing to us: Windows raises
ConnectionResetError (10054) when the peer resets, and ConnectionAbortedError
(10053) when the connection is aborted.  Prompt 8 quieted the first; the second
still printed.
"""

from __future__ import annotations

import io
import unittest
from unittest import mock

from compass.server import CompassServer

from tests.compass_support import temp_root

#: One plain request.  Built from parts rather than written as one literal,
#: so the blank line that ends a set of HTTP headers cannot be lost in an edit.
CRLF = bytes((13, 10))              # spelled by code, so no edit can eat it
ONE_REQUEST = CRLF.join([b"GET / HTTP/1.1", b"Host: x", b"", b""])


class Log:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def debug(self, message: str, *args) -> None:
        self.lines.append(message % args if args else message)

    warning = info = debug


class ASilentServer(CompassServer):
    """The server without its socket: only its error handling is under test."""

    def __init__(self) -> None:                      # noqa: D107 - no bind, no listen
        self.log = Log()


class BothWaysOfDroppingOneTests(unittest.TestCase):
    def dropped(self, error: BaseException) -> tuple[list[str], str]:
        server = ASilentServer()
        stderr = io.StringIO()
        with mock.patch("sys.stderr", stderr):
            try:
                raise error
            except type(error):
                server.handle_error(None, ("127.0.0.1", 50000))
        return server.log.lines, stderr.getvalue()

    def test_a_reset_connection_is_one_line_and_no_traceback(self) -> None:
        said, printed = self.dropped(ConnectionResetError(10054, "reset by peer"))
        self.assertEqual(1, len(said), said)
        self.assertIn("closed a connection", said[0])
        self.assertIn("ConnectionResetError", said[0])
        self.assertEqual("", printed, "a stack reached the log")

    def test_an_aborted_connection_is_one_line_and_no_traceback(self) -> None:
        """The one prompt 8 missed: 10053, not 10054."""
        said, printed = self.dropped(ConnectionAbortedError(10053, "aborted"))
        self.assertEqual(1, len(said), said)
        self.assertIn("closed a connection", said[0])
        self.assertIn("ConnectionAbortedError", said[0])
        self.assertEqual("", printed, "a stack reached the log")

    def test_a_broken_pipe_too(self) -> None:
        said, printed = self.dropped(BrokenPipeError(32, "broken pipe"))
        self.assertEqual(1, len(said), said)
        self.assertEqual("", printed)

    def test_anything_else_still_gets_its_stack(self) -> None:
        """Quieting the wrong thing is how a real fault goes unseen."""
        said, printed = self.dropped(ValueError("something actually wrong"))
        self.assertEqual([], said, "a real fault was quietly logged instead of raised")
        self.assertIn("ValueError", printed)
        self.assertIn("Traceback", printed)


class ARealConnectionDroppedMidResponseTests(unittest.TestCase):
    """Not a raised exception handed to the handler: a real socket, really cut.

    The synthetic case above proves what the handler does with an error; this
    proves the error actually reaches it, which is the part that could be wrong
    without anybody noticing.
    """

    def drop(self, reset: bool) -> tuple[list[str], str]:
        import socket
        import struct
        import threading
        import time
        from contextlib import redirect_stderr
        from http.server import BaseHTTPRequestHandler

        class Slow(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args) -> None:
                return

            def do_GET(self) -> None:          # noqa: N802 - the base class's name
                body = b"x" * 4_000_000
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                for at in range(0, len(body), 8192):
                    self.wfile.write(body[at:at + 8192])
                    time.sleep(0.001)

        server = CompassServer(("127.0.0.1", 0), Slow)
        server.log = Log()
        server.daemon_threads = True
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        caught = io.StringIO()
        try:
            with redirect_stderr(caught):
                sock = socket.create_connection(("127.0.0.1", port))
                if reset:
                    # SO_LINGER 0 makes close() send a RST rather than a FIN.
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                                    struct.pack("ii", 1, 0))
                sock.sendall(ONE_REQUEST)
                sock.recv(100)
                sock.close()
                time.sleep(1.5)
        finally:
            server.shutdown()
            server.server_close()
        return server.log.lines, caught.getvalue()

    def test_a_connection_reset_mid_response(self) -> None:
        said, printed = self.drop(reset=True)
        self.assertEqual(1, len(said), said)
        self.assertIn("closed a connection", said[0])
        self.assertNotIn("Traceback", printed)

    def test_a_connection_aborted_mid_response(self) -> None:
        said, printed = self.drop(reset=False)
        self.assertEqual(1, len(said), said)
        self.assertIn("closed a connection", said[0])
        self.assertNotIn("Traceback", printed)


class TheStaticPagePathTests(unittest.TestCase):
    """The path the real window is on when he navigates away.

    do_GET wraps everything in a try whose generic except logs with a stack, so
    a write that failed while a page was being sent never reached the server's
    quiet handler: it printed a whole socketserver traceback into the log for
    every browser that moved on.
    """

    def drop(self, reset: bool) -> tuple[list[str], str]:
        import socket
        import struct
        import threading
        import time
        from contextlib import redirect_stderr
        from unittest import mock

        from compass import server as server_module

        big = temp_root() / "web"
        big.mkdir(parents=True, exist_ok=True)
        (big / "big.js").write_bytes(b"x" * 8_000_000)

        class State:
            log = Log()
            lock = threading.Lock()
            loaded = True
            stage = ""
            error = ""
            loaded_at = None
            load_seconds = 0.0

        state = State()
        handler = type("BoundHandler", (server_module.CompassHandler,), {"state": state})
        served = server_module.CompassServer(("127.0.0.1", 0), handler)
        served.log = state.log
        served.daemon_threads = True
        port = served.server_address[1]
        threading.Thread(target=served.serve_forever, daemon=True).start()
        caught = io.StringIO()
        try:
            with mock.patch.object(server_module, "WEB_DIR", big), redirect_stderr(caught):
                sock = socket.create_connection(("127.0.0.1", port))
                if reset:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                                    struct.pack("ii", 1, 0))
                sock.sendall(CRLF.join([b"GET /static/big.js HTTP/1.1", b"Host: x", b"", b""]))
                sock.recv(100)
                sock.close()
                time.sleep(1.5)
        finally:
            served.shutdown()
            served.server_close()
        return state.log.lines, caught.getvalue()

    def test_a_page_dropped_mid_write_is_one_line_and_no_stack(self) -> None:
        said, printed = self.drop(reset=True)
        # The page path names the path it was sending, which is the line this
        # section is about.  Tearing the socket down afterwards can raise once
        # more and the server quiets that too, so a reset leaves two plain lines
        # and never a stack.
        self.assertIn("the browser closed a connection while /static/big.js was being sent "
                      "(ConnectionResetError)", said)
        self.assertNotIn("Traceback", printed)
        for line in said:
            self.assertNotIn("request failed", line, "it was logged as a fault of ours")
        self.assertTrue(all("closed a connection" in line for line in said), said)

    def test_the_same_when_it_is_aborted_rather_than_reset(self) -> None:
        said, printed = self.drop(reset=False)
        self.assertTrue(any("was being sent" in line for line in said), said)
        self.assertTrue(all("closed a connection" in line for line in said), said)
        self.assertNotIn("Traceback", printed)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
