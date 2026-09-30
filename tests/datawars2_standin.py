"""DataWars2's history CSV, served on 127.0.0.1 from the saved answers: the pull's tests never reach the site.

tests/data/datawars2 holds the check's saved answers (prompts/gw2ei-history/sites, 29 Sep 2026
21:30-21:32 UTC): 19721.csv.gz is the CSV answer for Glob of Ectoplasm byte for byte;
19976.csv.gz is Mystic Coin's rows from the saved JSON answer, written in the CSV's own columns
by the same conversion that turns Ectoplasm's JSON rows into its real CSV with no line
different.  An item with no saved answer is answered with the header alone.

A request for several items gets their rows a day at a time, the order the JSON answer for two
items has.  ``fail(n, how)`` makes the next n requests fail: "503" (a refusal), "timeout" (no
answer for longer than the client waits), "html" (a page that is not the CSV) or "404"; or
"slow" - the real answer, after ``hold_seconds``.  ``not_found(item, times)`` answers 404 to the
next ``times`` requests naming that item, and its rows after that.
"""

from __future__ import annotations

import gzip
import http.server
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DATA = Path(__file__).resolve().parent / "data" / "datawars2"


def saved_rows() -> tuple[str, dict[int, list[str]]]:
    """(the header line, every saved row line by item)."""
    header = ""
    rows: dict[int, list[str]] = {}
    for path in sorted(DATA.glob("*.csv.gz")):
        lines = gzip.decompress(path.read_bytes()).decode("utf-8").splitlines()
        header = lines[0]
        rows[int(path.name.split(".")[0])] = lines[1:]
    return header, rows


class StandIn:
    """The stand-in server; ``with StandIn() as site: site.url``."""

    def __init__(self) -> None:
        self.header, self.rows = saved_rows()
        self.asked: list[tuple[float, str]] = []
        self.agents: list[str] = []
        #: Items answered "not found" (HTTP 404) the next so many times a request names them.
        self.missing: dict[int, int] = {}
        self._fail: list[str] = []
        self.hold_seconds = 3.0
        self._server: http.server.ThreadingHTTPServer | None = None

    # -- what it answers --

    def answer_for(self, items: list[int]) -> str:
        column = self.header.split(",").index("date")
        picked = [(line.split(",")[column][:10], item, line) for item in items for line in self.rows.get(item, [])]
        picked.sort(key=lambda t: (t[0], t[1]))
        return "\n".join([self.header, *(line for _, _, line in picked)]) + "\n"

    def fail(self, n: int, how: str = "503") -> None:
        self._fail.extend([how] * n)

    def not_found(self, item: int, times: int = 1) -> None:
        """Answer HTTP 404 to the next ``times`` requests that name this item, then its rows (history 1b)."""
        self.missing[int(item)] = times

    # -- the server --

    def __enter__(self) -> "StandIn":
        site = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:                 # noqa: ANN002 - quiet
                pass

            def do_GET(self) -> None:                             # noqa: N802
                site.asked.append((time.monotonic(), self.path))
                site.agents.append(self.headers.get("User-Agent") or "")
                how = site._fail.pop(0) if site._fail else ""
                if how == "timeout":
                    time.sleep(site.hold_seconds)
                    return self._send(200, b"too late")
                if how == "slow":
                    time.sleep(site.hold_seconds)             # then the real answer: a window closed meanwhile
                if how == "503":
                    return self._send(503, b"<html>unavailable</html>", "text/html")
                if how == "html":
                    return self._send(200, b"<html>not the history</html>", "text/html")
                if how == "404":
                    return self._send(404, b"not found", "text/plain")
                query = parse_qs(urlparse(self.path).query)
                if urlparse(self.path).path != "/gw2/v2/history/csv" or "itemID" not in query:
                    return self._send(404, b"not found", "text/plain")
                items = [int(i) for i in query["itemID"][0].split(",") if i]
                missing = [i for i in items if site.missing.get(i, 0) > 0]
                if missing:
                    for item in missing:
                        site.missing[item] -= 1
                    return self._send(404, b"not found", "text/plain")
                return self._send(200, site.answer_for(items).encode("utf-8"))

            def _send(self, status: int, body: bytes, kind: str = "text/csv; charset=utf-8") -> None:
                packed = "gzip" in (self.headers.get("Accept-Encoding") or "")
                data = gzip.compress(body) if packed else body
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", kind)
                    if packed:
                        self.send_header("Content-Encoding", "gzip")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except (ConnectionError, OSError):
                    pass                                      # the client gave up waiting

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    @property
    def url(self) -> str:
        assert self._server is not None
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def __exit__(self, *exc) -> None:                            # noqa: ANN002
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()


__all__ = ["StandIn", "saved_rows", "DATA"]
