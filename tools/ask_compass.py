"""Ask the question server a question, the way the Claude app would, and print the answer.

A short client for checking ``python -m compass mcp`` by hand: it starts the
server over pipes, asks what tools there are, calls the ones named, and prints
each spoken answer followed by its rows.  It speaks the current revision of the
protocol by default and the handshake revision with ``--handshake``.

    python tools/ask_compass.py --list
    python tools/ask_compass.py whats_next_today
    python tools/ask_compass.py next_steps project=Conflux count=3
    python tools/ask_compass.py plan_goal "goal=Orrax Manifested" --again 60

Every tool only reads, so pointing it at the owner's own settings is safe.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

MODERN = "2026-07-28"
HANDSHAKE = "2025-11-25"
ROOT = Path(__file__).resolve().parent.parent


class Client:
    def __init__(self, command: list[str], *, handshake: bool = False, cwd: Path = ROOT) -> None:
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, cwd=str(cwd))
        self.handshake = handshake
        self._next = 0
        self._answers: dict[Any, Any] = {}
        self._cond = threading.Condition()
        self.stderr: list[str] = []
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_errors, daemon=True).start()
        if handshake:
            self.request("initialize", {"protocolVersion": HANDSHAKE, "capabilities": {},
                                        "clientInfo": {"name": "ask_compass", "version": "1"}})
            self.notify("notifications/initialized")

    def _read(self) -> None:
        for raw in iter(self.process.stdout.readline, b""):
            message = json.loads(raw.decode("utf-8"))
            with self._cond:
                self._answers[message.get("id")] = message
                self._cond.notify_all()

    def _read_errors(self) -> None:
        for raw in iter(self.process.stderr.readline, b""):
            self.stderr.append(raw.decode("utf-8", "replace").rstrip())

    def _send(self, message: dict[str, Any]) -> None:
        self.process.stdin.write(json.dumps(message).encode("utf-8") + b"\n")
        self.process.stdin.flush()

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def request(self, method: str, params: dict[str, Any] | None = None, timeout: float = 600) -> dict[str, Any]:
        self._next += 1
        id_ = self._next
        params = dict(params or {})
        if not self.handshake:
            params["_meta"] = {"io.modelcontextprotocol/protocolVersion": MODERN,
                               "io.modelcontextprotocol/clientCapabilities": {},
                               "io.modelcontextprotocol/clientInfo": {"name": "ask_compass", "version": "1"}}
        self._send({"jsonrpc": "2.0", "id": id_, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        with self._cond:
            while id_ not in self._answers:
                left = deadline - time.monotonic()
                if left <= 0 or self.process.poll() is not None:
                    raise TimeoutError(f"no answer to {method}; server said: {self.stderr[-5:]}")
                self._cond.wait(min(left, 1.0))
            return self._answers.pop(id_)

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return self.request("tools/call", {"name": name, "arguments": arguments})

    def close(self) -> int:
        self.process.stdin.close()
        try:
            return self.process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.process.kill()
            return -1


def _argument(text: str) -> tuple[str, Any]:
    key, _, value = text.partition("=")
    return key, int(value) if value.isdigit() else value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tool", nargs="?", help="the tool to call")
    parser.add_argument("arguments", nargs="*", help="key=value arguments")
    parser.add_argument("--config", default=None, help="settings file for the server")
    parser.add_argument("--list", action="store_true", help="list the tools")
    parser.add_argument("--handshake", action="store_true", help=f"open with initialize ({HANDSHAKE})")
    parser.add_argument("--again", type=float, default=0, help="call again after this many seconds")
    parser.add_argument("--rows", type=int, default=12, help="how many rows to print")
    args = parser.parse_args(argv)

    command = [sys.executable, "-m", "compass"] + (["--config", args.config] if args.config else []) + ["mcp"]
    client = Client(command, handshake=args.handshake)
    try:
        if args.list or not args.tool:
            listed = client.request("tools/list")
            for tool in listed["result"]["tools"]:
                print(tool["name"])
            if not args.tool:
                return 0
        arguments = dict(_argument(a) for a in args.arguments)
        rounds = 2 if args.again else 1
        for round_ in range(rounds):
            if round_:
                time.sleep(args.again)
            started = time.monotonic()
            reply = client.call(args.tool, arguments)
            seconds = time.monotonic() - started
            if "error" in reply:
                print(f"[error after {seconds:.1f} s] {reply['error']}")
                continue
            result = reply["result"]
            answer = result.get("structuredContent") or {}
            print(f"--- {args.tool} {arguments} ({seconds:.1f} s){' isError' if result.get('isError') else ''}")
            print(answer.get("spoken"))
            for row in (answer.get("rows") or [])[:args.rows]:
                print("   ", json.dumps(row, ensure_ascii=False))
            extra = {k: v for k, v in answer.items() if k not in ("spoken", "rows")}
            print("   ", json.dumps(extra, ensure_ascii=False))
    finally:
        code = client.close()
        print(f"server exited with {code}")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    raise SystemExit(main())
