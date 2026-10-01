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
    python tools/take_the_stills.py http://127.0.0.1:8791 "C:/.../stills" 7-     (only the stills named so)

Always a scratch settings file, never his own store.

Every page carries the page-error recorder (block 25, section 3; list item 142),
put in before the page's own scripts run: every window.onerror - a script or a
picture that did not load among them - every unhandled rejection, every
console.error, and every fetch that fails or answers not-ok.  Each still's line,
printed and written to stills-run.txt beside the stills, says "page errors: 0"
or lists them.  The check of block 24 once saw the Drops tab drawn half, in a
harness that recorded none of these, and could not say why.  A map tile is never a
page error: one on its way ("no tile yet") and one the service has not got ("no
tile": plain ground there, by design) are counted on the line apart - "page errors:
0; tiles on their way: 24; tiles with no picture: 54" (block 27, section 4; block 28,
section 1).

It closes what it started (block 12, section 1).  Seventeen minutes after a run
had printed its last line, three msedge.exe processes with its profile were
still alive on port 9223, and the next run would have handed its pages to that
old browser: a second Edge on the same profile passes its work to the first and
leaves.  So the browser is asked to close, its processes are waited for until
none is left, anything still there is ended, and the last line says how many
are left.

Each run is its own (block 35, section 8; the check of 5583e8a, Finding 16): a
fresh profile folder, a port Edge chooses and writes in that folder, and its
processes found by that folder's exact path - so two runs at once each drive
their own browser and end only their own, never another's.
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

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from compass.maps.tiles import NO_TILE as TILE_NONE  # noqa: E402 - the tile lane's own words
from compass.maps.tiles import NOT_YET as TILE_NOT_YET  # noqa: E402

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
WIDTH, HEIGHT = 2000, 1090
#: The browser's own port for being driven - this run's, Edge's own choice read back from the run's profile
#: folder (``port_of``) - and the start of every run's profile folder's name; a run's processes are found by
#: its own folder's whole path (``ours_left``).
PORT = 9223
PROFILE = "compass-stills-profile"
#: The browser's own way to the network: a closed port on this PC (block 34, section 11j; the DR2 check,
#: Finding 15).  Edge does not take the HTTP(S)_PROXY variables, so a still's browser fetched the icons the
#: reference names from the game's image server; with this, nothing leaves the PC but the served window's own
#: address (the browser never sends a loopback address to a proxy).  An icon the reference only names is drawn
#: as the product draws a missing one.
SEALED = "--proxy-server=http://127.0.0.1:9"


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


# -- what is running, and closing it --------------------------------------------

def _powershell(script: str) -> str:
    """One question to Windows about its processes, answered as text."""
    try:
        done = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout or ""


def names_the_profile(command: str, profile: str | Path) -> bool:
    """Whether a command line runs on exactly this profile folder: its --user-data-dir is the folder's own
    path, whole - never another run's folder whose name only begins the same."""
    folder = str(Path(profile))
    for form in (f"--user-data-dir={folder}", f'--user-data-dir="{folder}"'):
        at = command.find(form)
        while at >= 0:
            end = at + len(form)
            if end == len(command) or command[end] in ' "':
                return True
            at = command.find(form, end)
    return False


def ours_left(profile: str | Path | None = None) -> list:
    """Every msedge process of THIS run's own profile folder - its exact path in the command line - as (pid,
    command); never another run's browser (block 35, section 8; the check of 5583e8a, Finding 16: two stills
    runs at once ended each other's browsers, found by the profile folders' shared name)."""
    if profile is None:
        return []
    said = _powershell(
        "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | "
        f"Where-Object {{ $_.CommandLine -like '*{PROFILE}*' }} | "
        "ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }")
    found = []
    for line in said.splitlines():
        pid, _, command = line.partition("\t")
        if pid.strip().isdigit() and names_the_profile(command, profile):
            found.append((int(pid), command.strip()))
    return found


def port_of(profile: str | Path, wait: float = 30.0) -> int | None:
    """The port Edge chose for this run's browser (--remote-debugging-port=0), read back from the file it
    writes in the run's own profile: never a fixed port another run holds."""
    marker = Path(profile) / "DevToolsActivePort"
    until = time.monotonic() + wait
    while time.monotonic() < until:
        try:
            first = marker.read_text(encoding="utf-8").splitlines()[0].strip()
            if first.isdigit():
                return int(first)
        except (OSError, IndexError):
            pass
        time.sleep(0.25)
    return None


def who_holds(port: int) -> str:
    """Whose process is listening on the port, in words; "" when nobody is."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            pass
    except OSError:
        return ""
    said = _powershell(
        f"$c = Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | "
        "Select-Object -First 1; if ($c) { $p = Get-CimInstance Win32_Process -Filter "
        "\"ProcessId=$($c.OwningProcess)\"; \"$($c.OwningProcess)`t$($p.Name)`t$($p.CommandLine)\" }")
    pid, _, rest = said.strip().partition("\t")
    name, _, command = rest.partition("\t")
    if not pid:
        return f"something this tool cannot name is listening on port {port}"
    return f"{name or 'a process'} (pid {pid}) is listening on port {port}: {command.strip()[:160]}"


def close_what_we_started(edge: subprocess.Popen, wait: float = 30.0, *, profile: str | Path | None = None) -> int:
    """Close the browser this run started, and wait until none of it is left - its own processes only, by its
    own profile folder (``ours_left``), never another run's (block 35, section 8).

    Answers how many of its processes are still there at the end: 0, unless
    Windows refused to end one.
    """
    try:
        version = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version",
                                                    timeout=5).read())
        browser = Devtools(version["webSocketDebuggerUrl"])
        try:
            browser._send(json.dumps({"id": 1, "method": "Browser.close", "params": {}}))
        finally:
            browser.sock.close()
    except Exception:                                   # noqa: BLE001 - it is ended below instead
        pass
    try:
        edge.wait(timeout=wait / 2)
    except subprocess.TimeoutExpired:
        pass
    until = time.monotonic() + wait
    left = ours_left(profile)
    while left and time.monotonic() < until:
        time.sleep(1)
        left = ours_left(profile)
    for pid, _ in left:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    if edge.poll() is None:                             # the one process it started, whatever its folder says
        subprocess.run(["taskkill", "/PID", str(edge.pid), "/T", "/F"], capture_output=True)
    if left:
        time.sleep(2)
        left = ours_left(profile)
    return len(left)


def remove_the_profile(profile: Path, wait: float = 10.0) -> bool:
    """The run's own profile folder, removed once its browser has let go of it."""
    import shutil

    until = time.monotonic() + wait
    while True:
        shutil.rmtree(profile, ignore_errors=True)
        if not profile.exists() or time.monotonic() >= until:
            return not profile.exists()
        time.sleep(0.5)


# -- the stills ------------------------------------------------------------------

#: What a settled screen never says.  Either case: the Market's flips box says
#: "Working out what the market would take today", and a still taken while it did
#: (block 12, looking at the first run's Market) was a still of a box not yet there.
SETTLED = "!/working out|loading your data/i.test(document.body.innerText)"

#: Do next with no row to show says why where the rows go (block 27, section 6): a
#: store with no project is ready with its words, never "it never said it was ready".
DO_NEXT_SAYS_WHY = ("Array.from(document.querySelectorAll('#cc-actions .placeholder'))"
                    ".some(p => !/^reading/i.test(p.textContent))")

#: Where the Projects stills go in SHOTS, one per plan the store holds (the_shots).
PROJECTS = ("projects", "", "", "")

#: The Drops tab is drawn when its own line above the days says how many rows it shows - "2 shown today · ..." - and
#: that many are on the page, or the 300 its fold shows of a longer day (block 40, section 1h; the block-35 check's
#: Finding 9: the tool waited 7 minutes, 427.7 s, on a day of fewer than 4 rows, for a fourth row that never came).
DROPS_DRAWN = ("(() => { const c = document.getElementById('drops-count');"
               " const m = c && /^([0-9,]+) shown /.exec(c.textContent || ''); if (!m) return false;"
               " const n = parseInt(m[1].replace(/,/g, ''), 10);"
               " return document.querySelectorAll('#drops-rows .drow').length >= Math.min(n, 300); })()")

#: (file name, url, what to do once it is open, what says it is ready)
SHOTS = [
    ("1-command-center.png", "/", """
        window.compassScreens.show("command");
        if (window.compassCommand && window.compassCommand.open) window.compassCommand.open();
     """, "(document.querySelectorAll('#command .ccrow').length > 3 || " + DO_NEXT_SAYS_WHY + ") && " + SETTLED),
    # The Projects screen's stills are named for the plans the scratch store holds -
    # the_shots() puts them in here (block 26, section 8: "2-projects-conflux.png"
    # was named for a plan his store no longer had).
    PROJECTS,
    ("4-item-get-more-ancient-bone.png", "/item/24358", """
        const g = Array.from(document.querySelectorAll('#tabbar button'))
            .find(b => /get more/i.test(b.textContent));
        if (g) g.click();
     """, "!document.getElementById('g-answers').hidden && " + SETTLED),
    ("5-market.png", "/", """
        window.compassScreens.show("market");
        if (window.compassMarket && window.compassMarket.open) window.compassMarket.open();
     """, "document.querySelectorAll('#market-flips .mrow').length > 3 && " + SETTLED),
    ("6-drops.png", "/", """
        window.compassScreens.show("drops");
        if (window.compassDrops && window.compassDrops.open) window.compassDrops.open();
     """, DROPS_DRAWN + " && " + SETTLED),
    # The Diminishing returns tab (block DR1, section 4): its top panel and the characters table.
    ("7-diminishing-returns.png", "/diminishing-returns", """
        window.compassScreens.show("returns");
        if (window.compassReturns && window.compassReturns.open) window.compassReturns.open();
     """, "document.querySelectorAll('#returns #dr-rows .drow').length > 1 && " + SETTLED),
    # ...under the table, by map and by creature (section 5): the fold closed, then open in place.
    ("8-diminishing-returns-by-map.png", "/diminishing-returns", """
        window.compassScreens.show("returns");
        if (window.compassReturns && window.compassReturns.open) window.compassReturns.open();
        const m = document.getElementById("dr-by-map");
        if (m && !m.hidden) m.scrollIntoView();
     """, "!document.getElementById('dr-by-map').hidden && window.scrollY > 0 && " + SETTLED),
    ("8b-diminishing-returns-creatures-open.png", "/diminishing-returns", """
        window.compassScreens.show("returns");
        if (window.compassReturns && window.compassReturns.open) window.compassReturns.open();
        const f = document.querySelector("#dr-creature-fold details");
        if (f && !f.open) f.open = true;
        const c = document.getElementById("dr-by-creature");
        if (c && !c.hidden) c.scrollIntoView();
     """, "document.querySelectorAll('#dr-creature-fold .foldbox .drow').length > 0 && " + SETTLED),
    # ...and one character's runs, opened by its name (section 5).
    ("9-diminishing-returns-roba-vieja.png", "/diminishing-returns/character/Roba%20Vieja", "",
     "document.querySelectorAll('#runs-mount .drow.p3').length > 1 && " + SETTLED),
    ("9b-diminishing-returns-don-ramon.png", "/diminishing-returns/character/Don%20Ramon", "",
     "document.querySelectorAll('#runs-mount .drow.p3').length > 1 && " + SETTLED),
]


def slug(name: str) -> str:
    """"Obsidian Light Pants" -> "obsidian-light-pants"."""
    import re

    return re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-") or "plan"


def the_plans(base: str) -> list[str]:
    """The plans the served window's store holds, first first: its Projects answer."""
    try:
        said = json.loads(urllib.request.urlopen(f"{base}/api/projects", timeout=900).read().decode("utf-8"))
    except Exception:                                   # noqa: BLE001 - no plan is no Projects still
        return []
    names = [str(t.get("name") or "") for t in (said.get("tabs") or []) if isinstance(t, dict) and t.get("name")]
    if not names and (said.get("header") or {}).get("name"):
        names = [str(said["header"]["name"])]
    return names


def the_shots(base: str) -> list:
    """SHOTS, with the Projects stills named for the first two plans the store holds."""
    plans = the_plans(base)
    out = []
    for shot in SHOTS:
        if shot is not PROJECTS:
            out.append(shot)
            continue
        if not plans:
            # No plan: the Projects screen's own sentence (block 27, section 6).
            out.append(("2-projects-none.png", "/projects", """
        window.compassScreens.show("projects");
        if (window.compassProjects && window.compassProjects.open) window.compassProjects.open();
     """, "/No projects yet/.test((document.getElementById('proj-head') || {}).textContent || '') && " + SETTLED))
        for n, name in enumerate(plans[:2]):
            pick = json.dumps(name)
            out.append((f"{2 + n}-projects-{slug(name)}.png", "/projects", f"""
        window.compassScreens.show("projects");
        const t = Array.from(document.querySelectorAll('#projects button'))
            .filter(b => (b.textContent || '').trim() === {pick});
        if (t.length) t[0].click();
        else if (window.compassProjects && window.compassProjects.open) window.compassProjects.open();
     """, f"(document.querySelector('#plan-title')||{{}}).textContent === 'The plan for ' + {pick}"
         " && document.querySelectorAll('#projects .planrow').length > 3 && " + SETTLED))
    return out


#: The page-error recorder, put into every page before its own scripts run.
PAGE_ERRORS = r"""
(function () {
  window.__pageErrors = [];
  function said(kind, text) { window.__pageErrors.push({ kind: kind, text: String(text).slice(0, 400) }); }
  window.addEventListener("error", function (e) {
    var t = e.target;
    if (t && t !== window && (t.src || t.href)) {
      // A map tile's picture that did not load is answered by the page itself: it asks the
      // tile's address to learn why, and that answer is judged below (block 27, section 4).
      if (String(t.src || "").indexOf("/tiles/") >= 0) return;
      said("did not load", (t.tagName || "") + " " + (t.src || t.href)); return;
    }
    said("window.onerror", (e.message || e.type) + (e.filename ? " @ " + e.filename + ":" + e.lineno : ""));
  }, true);
  window.addEventListener("unhandledrejection", function (e) {
    said("unhandledrejection", e.reason && (e.reason.stack || e.reason.message) || e.reason);
  });
  var cerr = console.error;
  console.error = function () {
    said("console.error", Array.prototype.map.call(arguments, String).join(" "));
    return cerr.apply(console, arguments);
  };
  var f = window.fetch;
  window.fetch = function (u) {
    var p = f.apply(this, arguments);
    p.then(function (r) {
             if (r.ok) return;
             // A tile on its way - the tile lane's "no tile yet" (block 26, section 1) - is
             // counted apart: the page asks for it again itself (block 27, section 4).  A
             // tile the service has not got - "no tile": the page draws plain ground there by
             // design since block 8 - is counted on its own line too, never a page error
             // (block 28, section 1; his "Count them apart", and "I want to make sure we are
             // not telling ourselves that some maps have errors when they actually don't").
             // Any other answer that is not ok stays a page error.
             if (r.status === 404 && String(u).indexOf("/tiles/") >= 0) {
               r.clone().json().then(function (j) {
                 if (j && j.error === __TILE_NOT_YET__) { window.__tilesOnTheirWay = (window.__tilesOnTheirWay || 0) + 1; return; }
                 if (j && j.error === __TILE_NONE__) { window.__tilesWithNoPicture = (window.__tilesWithNoPicture || 0) + 1; return; }
                 said("fetch not ok", r.status + " " + String(u));
               }, function () { said("fetch not ok", r.status + " " + String(u)); });
               return;
             }
             said("fetch not ok", r.status + " " + String(u));
           },
           function (err) {
             // A question the page called off itself (its AbortController, block 26,
             // section 1) is counted apart: it is the page working, not an error.
             if (err && err.name === "AbortError") { window.__calledOff = (window.__calledOff || 0) + 1; return; }
             said("fetch failed", String(u) + " " + err);
           });
    return p;
  };
})();
""".replace("__TILE_NOT_YET__", json.dumps(TILE_NOT_YET)).replace("__TILE_NONE__", json.dumps(TILE_NONE))


def errors_words(errors: list) -> str:
    """"page errors: 0", or how many and each one."""
    if not errors:
        return "page errors: 0"
    return f"page errors: {len(errors)}: " + "; ".join(f"{e.get('kind')}: {e.get('text')}" for e in errors)


def take(base: str, into: Path, shots: list) -> int:
    """Every still, one page at a time, in the browser this run started; each still's
    line in stills-run.txt beside them, with its page errors."""
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=2).read()
            break
        except Exception:
            time.sleep(0.5)
    else:
        print("the browser never answered")
        return 1
    lines: list[str] = []
    for name, path, doing, ready in shots:
        # A blank page first, so the recorder is in before the screen's own scripts run.
        ask = urllib.request.Request(f"http://127.0.0.1:{PORT}/json/new?about:blank", method="PUT")
        target = json.loads(urllib.request.urlopen(ask, timeout=30).read())
        page = Devtools(target["webSocketDebuggerUrl"])
        try:
            page.ask("Page.enable")
            page.ask("Runtime.enable")
            page.ask("Emulation.setDeviceMetricsOverride", width=WIDTH, height=HEIGHT,
                     deviceScaleFactor=1, mobile=False)
            page.ask("Page.addScriptToEvaluateOnNewDocument", source=PAGE_ERRORS)
            page.ask("Page.navigate", url=f"{base}{path}")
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
            called_off = int(page.js("return window.__calledOff || 0;") or 0)
            coming = int(page.js("return window.__tilesOnTheirWay || 0;") or 0)
            no_picture = int(page.js("return window.__tilesWithNoPicture || 0;") or 0)
            line = (f"{name}: {(into / name).stat().st_size:,} bytes"
                    f"{'' if waited < 420 else '  (IT NEVER SAID IT WAS READY)'}; "
                    f"{errors_words(page.js('return window.__pageErrors || [];') or [])}"
                    f"; tiles on their way: {coming}; tiles with no picture: {no_picture}"
                    f"{f'; questions the page called off itself: {called_off}' if called_off else ''}")
            lines.append(line)
            print(line)
        finally:
            page.sock.close()
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/close/{target['id']}", timeout=10).read()
    (into / "stills-run.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8791"
    into = Path(sys.argv[2] if len(sys.argv) > 2 else ".")
    # Only the stills whose names start with these, when any are named (block DR1): "7-" is the
    # Diminishing returns tab alone.
    only = tuple(sys.argv[3:])
    into.mkdir(parents=True, exist_ok=True)
    # The browser's own profile goes to the machine's temp folder, never beside
    # the code and never into his store - a fresh one each run, removed after (block
    # 34, section 11j): a kept profile drew pictures a sealed run could not have
    # fetched, out of its cache.  Its port is Edge's own choice, read back from that
    # folder, and its processes are found by that folder's exact path: two runs at
    # once each drive and end only their own browser (block 35, section 8; the check
    # of 5583e8a, Finding 16 - a fixed port and the folders' shared name let one run
    # end the other's).
    global PORT
    profile = Path(tempfile.mkdtemp(prefix=f"{PROFILE}-"))
    edge = subprocess.Popen([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars", SEALED,
                             "--remote-debugging-port=0", f"--user-data-dir={profile}",
                             f"--window-size={WIDTH},{HEIGHT}", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        port = port_of(profile)
        if port is None:
            print("the browser this run started never said its port; no still was taken")
            return 1
        PORT = port
        shots = the_shots(base) if not only else [shot for shot in SHOTS if shot is not PROJECTS
                                                   and shot[0].startswith(only)]
        return take(base, into, shots)
    finally:
        left = close_what_we_started(edge, profile=profile)
        gone = remove_the_profile(profile)
        print(f"the browser this run started is closed: {left} msedge process(es) left on its own profile "
              f"folder" + ("" if not left else "  (WINDOWS WOULD NOT END THEM)")
              + f"; its profile folder {'removed' if gone else 'NOT removed: ' + str(profile)}")


if __name__ == "__main__":
    raise SystemExit(main())
