"""Take a still of each Compass screen from a served window.

Block 11.1, section 5: "LOOK AT IT".  Block 11's truths measured the boxes'
edges and counted the icons, and both were right, while the Command Center was
unreadable - because nobody had looked at the screen.  This is how to look.

Headless Edge is driven over its own DevTools protocol with nothing but the
standard library: no window opens on the desktop, nothing is installed, and the
page is the real one, on real data, at 2000 x 1090 - his own window's size.
Each screen is opened, waited for until it is really drawn (never a "Loading
your data", never a "working out ... plan"), and written as a PNG.

    python -m compass --config <scratch settings> serve --port 8791
    python tools/take_the_stills.py http://127.0.0.1:8791 "C:/.../stills"

Always a scratch settings file, never his own store.
"""
import base64
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
WIDTH, HEIGHT = 2000, 1090


class Devtools:
    """The smallest WebSocket client that can drive a page."""

    def __init__(self, url: str) -> None:
        rest = url.split("://", 1)[1]
        hostport, self.path = rest.split("/", 1)
        self.path = "/" + self.path
        host, port = hostport.split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=60)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {self.path} HTTP/1.1\r\nHost: {hostport}\r\n"
                           f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        answer = b""
        while b"\r\n\r\n" not in answer:
            answer += self.sock.recv(4096)
        assert b"101" in answer.split(b"\r\n")[0], answer[:200]
        self.rest = answer.split(b"\r\n\r\n", 1)[1]
        self.next_id = 0

    # -- frames ---------------------------------------------------------------
    def _send(self, text: str) -> None:
        data = text.encode("utf-8")
        head = bytearray([0x81])
        mask = os.urandom(4)
        if len(data) < 126:
            head.append(0x80 | len(data))
        elif len(data) < 1 << 16:
            head.append(0x80 | 126)
            head += struct.pack(">H", len(data))
        else:
            head.append(0x80 | 127)
            head += struct.pack(">Q", len(data))
        head += mask
        self.sock.sendall(bytes(head) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _read(self, many: int) -> bytes:
        while len(self.rest) < many:
            block = self.sock.recv(65536)
            if not block:
                raise ConnectionError("the browser closed the connection")
            self.rest += block
        out, self.rest = self.rest[:many], self.rest[many:]
        return out

    def _frame(self) -> str:
        first, second = self._read(2)
        length = second & 0x7F
        if length == 126:
            length = struct.unpack(">H", self._read(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", self._read(8))[0]
        return self._read(length).decode("utf-8", "replace")

    # -- commands -------------------------------------------------------------
    def ask(self, method: str, **params):
        self.next_id += 1
        mine = self.next_id
        self._send(json.dumps({"id": mine, "method": method, "params": params}))
        while True:
            said = json.loads(self._frame())
            if said.get("id") == mine:
                if "error" in said:
                    raise RuntimeError(f"{method}: {said['error']}")
                return said.get("result", {})

    def js(self, script: str):
        said = self.ask("Runtime.evaluate", expression=f"(async () => {{ {script} }})()",
                        awaitPromise=True, returnByValue=True, timeout=120000)
        return (said.get("result") or {}).get("value")


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8791"
    into = Path(sys.argv[2] if len(sys.argv) > 2 else ".")
    into.mkdir(parents=True, exist_ok=True)
    # The browser's own profile goes to the machine's temp folder, never beside
    # the code and never into his store.
    profile = Path(tempfile.gettempdir()) / "compass-stills-profile"
    edge = subprocess.Popen([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                             "--remote-debugging-port=9223", f"--user-data-dir={profile}",
                             f"--window-size={WIDTH},{HEIGHT}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen("http://127.0.0.1:9223/json/version", timeout=2).read()
                break
            except Exception:
                time.sleep(0.5)
        else:
            print("the browser never answered")
            return 1

        #: (file name, url, what to do once it is open, what says it is ready)
        shots = [
            ("1-command-center.png", "/", """
                window.compassScreens.show("command");
                if (window.compassCommand && window.compassCommand.open) window.compassCommand.open();
             """, "document.querySelectorAll('#command .ccrow').length > 3"
                  " && !/working out|Loading your data/.test(document.body.innerText)"),
            ("2-projects-conflux.png", "/projects", """
                window.compassScreens.show("projects");
                if (window.compassProjects && window.compassProjects.open) window.compassProjects.open();
             """,
             "document.querySelectorAll('#projects .planrow').length > 3"
             " && !/Loading your data/.test(document.body.innerText)"),
            ("3-projects-obsidian-light-pants.png", "/projects", """
                const t = Array.from(document.querySelectorAll('#projects button'))
                    .filter(b => /Obsidian/i.test(b.textContent || ''));
                if (t.length) t[0].click();
             """, "(document.querySelector('#plan-title')||{}).textContent === 'The plan for Obsidian Light Pants'" " && document.querySelectorAll('#projects .planrow').length > 3"),
            ("4-item-get-more-ancient-bone.png", "/item/24358", """
                const g = Array.from(document.querySelectorAll('#tabbar button'))
                    .find(b => /get more/i.test(b.textContent));
                if (g) g.click();
             """, "!document.getElementById('g-answers').hidden" " && !/Loading your data/.test(document.body.innerText)"),
            ("5-market.png", "/", """
                window.compassScreens.show("market");
                if (window.compassMarket && window.compassMarket.open) window.compassMarket.open();
             """, "document.querySelectorAll('#market .mrow').length > 3" " && !/Loading your data/.test(document.body.innerText)"),
            ("6-drops.png", "/", """
                window.compassScreens.show("drops");
                if (window.compassDrops && window.compassDrops.open) window.compassDrops.open();
             """, "document.querySelectorAll('#drops .drow').length > 3" " && !/Loading your data/.test(document.body.innerText)"),
        ]
        for name, path, doing, ready in shots:
            ask = urllib.request.Request(f"http://127.0.0.1:9223/json/new?{base}{path}",
                                         method="PUT")
            target = json.loads(urllib.request.urlopen(ask, timeout=30).read())
            page = Devtools(target["webSocketDebuggerUrl"])
            try:
                page.ask("Page.enable")
                page.ask("Runtime.enable")
                page.ask("Emulation.setDeviceMetricsOverride", width=WIDTH, height=HEIGHT,
                         deviceScaleFactor=1, mobile=False)
                time.sleep(3)
                if doing.strip():
                    page.js(doing + " return true;")
                waited = 0.0
                while waited < 420:
                    if page.js(f"return !!({ready});"):
                        break
                    time.sleep(2)
                    waited += 2
                    if doing.strip() and int(waited) % 20 == 0:
                        page.js(doing + " return true;")
                time.sleep(2.5)
                shot = page.ask("Page.captureScreenshot", format="png", captureBeyondViewport=False)
                (into / name).write_bytes(base64.b64decode(shot["data"]))
                print(f"{name}: {(into / name).stat().st_size:,} bytes"
                      f"{'' if waited < 420 else '  (IT NEVER SAID IT WAS READY)'}")
            finally:
                page.sock.close()
                urllib.request.urlopen(f"http://127.0.0.1:9223/json/close/{target['id']}", timeout=10).read()
        return 0
    finally:
        edge.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
