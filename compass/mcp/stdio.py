"""The pipe: the protocol over standard input and output, one JSON message a line.

The Claude app starts ``python -m compass mcp`` itself and talks to it through
its standard streams.  Standard output belongs to the protocol alone - a stray
print would be read as a broken message - so anything the rest of Compass would
print is sent to standard error instead, which the protocol leaves for logging.

Each request is answered on a thread of its own, so a question that takes a few
seconds does not hold up a ping behind it; the answers are written one whole
line at a time.
"""

from __future__ import annotations

import json
import sys
import threading
from typing import Any, BinaryIO

from .protocol import PARSE_ERROR, Protocol, Session, error


class Pipe:
    """Reads requests from one stream and writes answers to another until the input ends."""

    def __init__(self, protocol: Protocol, reader: BinaryIO, writer: BinaryIO, *, logger: Any = None) -> None:
        self.protocol = protocol
        self.reader = reader
        self.writer = writer
        self.log = logger
        self.session = Session()
        self._write_lock = threading.Lock()
        self._threads: list[threading.Thread] = []

    def send(self, message: dict[str, Any]) -> None:
        line = json.dumps(message, ensure_ascii=False, default=str, separators=(",", ":"))
        data = line.replace("\n", "\\n").encode("utf-8") + b"\n"
        with self._write_lock:
            self.writer.write(data)
            self.writer.flush()

    def _answer(self, message: Any) -> None:
        answer = self.protocol.handle(message, self.session)
        if answer is not None:
            try:
                self.send(answer)
            except (OSError, ValueError):                    # the client has gone; nothing to tell it
                pass

    def run(self) -> None:
        """Serve until standard input closes, then let the answers in flight finish."""
        for raw in iter(self.reader.readline, b""):
            text = raw.strip()
            if not text:
                continue
            try:
                message = json.loads(text.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self.send(error(None, PARSE_ERROR, f"not JSON: {exc}"))
                continue
            if isinstance(message, dict) and message.get("method") == "initialize":
                # The handshake settles the session the requests after it rely
                # on, so it is answered before the next line is read.
                self._answer(message)
                continue
            thread = threading.Thread(target=self._answer, args=(message,), name="compass-question", daemon=True)
            thread.start()
            self._threads = [t for t in self._threads if t.is_alive()] + [thread]
        for thread in self._threads:
            thread.join(timeout=30)


def protect_stdout() -> BinaryIO:
    """Hand the real standard output to the protocol and point ``print`` at standard error."""
    channel = sys.stdout.buffer
    sys.stdout = sys.stderr
    return channel


__all__ = ["Pipe", "protect_stdout"]
