"""A window on the Windows web engine (the WebView2 runtime), hosted from Python
with nothing but ctypes.

Why this exists: the owner decided (2026-09-10) that Compass screens are pages
served locally and opened in an app-style window - no address bar, no tabs -
through the web engine Windows itself keeps updated, never through the Edge
browser (which he removes).  The runtime is installed on every current
Windows; what an application needs on top is the small loader library
Microsoft publishes with the SDK (BSD licence).  It is fetched once into the
reference folder, checked against a pinned hash, and loaded here.

The engine is driven through its COM interfaces by vtable position.  The
positions come from the SDK header of the same version as the loader
(``WebView2.h``), so the two never drift apart.
"""

from __future__ import annotations

import ctypes
import datetime as _dt
import hashlib
import io
import json
import os
import re
import struct
import sys
import threading
import time
import urllib.request
import zipfile
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from gw2api.storage import replace_patiently

LOADER_VERSION = "1.0.2903.40"
LOADER_SHA256 = "462b36fd1be6ca9f7563466a89e57c41ef4a4def3e0a84fa885d203aea4a3aaf"
LOADER_PACKAGE_URL = f"https://www.nuget.org/api/v2/package/Microsoft.Web.WebView2/{LOADER_VERSION}"
LOADER_MEMBER = "runtimes/win-x64/native/WebView2Loader.dll"
RUNTIME_FOLDER = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "EdgeWebView" / "Application"
RUNTIME_DOWNLOAD = "https://developer.microsoft.com/microsoft-edge/webview2/"

#: Chromium switches the engine is started with: sounds may play without a click,
#: and the page keeps ticking while the game has focus.
BROWSER_ARGUMENTS = "--autoplay-policy=no-user-gesture-required --disable-background-timer-throttling --disable-renderer-backgrounding"

# vtable positions, from WebView2.h 1.0.2903.40 (IUnknown occupies 0-2)
ENV_CREATE_CONTROLLER = 3
CTRL_PUT_IS_VISIBLE = 4
CTRL_PUT_BOUNDS = 6
CTRL_MOVE_FOCUS = 12
CTRL_NOTIFY_PARENT_MOVED = 23
CTRL_CLOSE = 24
CTRL_GET_COREWEBVIEW2 = 25
WV_GET_SETTINGS = 3
WV_NAVIGATE = 5
WV_RELOAD = 31
#: COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC: the page takes the keyboard, as it
#: does when he clicks into it.
MOVE_FOCUS_PROGRAMMATIC = 0
SETTINGS_PUT_STATUS_BAR = 10
SETTINGS_PUT_DEV_TOOLS = 12
SETTINGS_PUT_CONTEXT_MENUS = 14

S_OK = 0
E_NOINTERFACE = ctypes.c_long(-2147467262).value
COINIT_APARTMENTTHREADED = 0x2
WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_VISIBLE = 0x10000000
CW_USEDEFAULT = ctypes.c_int(0x80000000).value
WM_SIZE, WM_MOVE, WM_CLOSE, WM_DESTROY = 0x0005, 0x0003, 0x0010, 0x0002
WM_SETFOCUS, WM_KEYDOWN = 0x0007, 0x0100
VK_F5, VK_R, VK_CONTROL = 0x74, 0x52, 0x11
SW_SHOW = 5
#: Minimised to the taskbar, without taking the focus from what he is doing.
SW_SHOWMINNOACTIVE = 7
#: The Compass Recorder's window hidden by its close button, and shown again
#: (block 23, section 3c): WM_APP + 1 is the window's own "show yourself".
SW_HIDE, SW_RESTORE = 0, 9
WM_SHOW_AGAIN = 0x8000 + 1
MONITOR_DEFAULTTONULL = 0


#: The close guard (block 31, section 1): how long the X gives the engine's own Close
#: before Compass ends itself, how long the data then has to stop, and the exit code
#: that says it had to.  On CHINO-DESKTOP on 27 September a stuck engine held the
#: window's thread inside its Close; the program stayed alive with no window and its
#: server answering, and his next start showed only a white window.
CLOSE_GUARD_SECONDS = 5.0
GUARD_STOP_SECONDS = 3.0
EXIT_ENGINE_STUCK = 3
ENGINE_STUCK_LINE = "the web engine did not close in 5 s: ending Compass"
#: ...and at a window's start: how long a Compass window still closing with the same
#: engine folder is waited for, and what is said of an engine a closed window left.
CLOSING_WAIT_SECONDS = 10.0
LEFTOVER_LINE = "a web engine left by a closed Compass window was ended: pids {pids}"
CLOSING_WAITED_LINE = "a Compass window still closing was waited for {seconds:.1f} s: pids {pids}"
#: The engine's process, by its file name; never ended by its name alone.
ENGINE_EXE = "msedgewebview2.exe"


class RuntimeMissing(RuntimeError):
    """The Windows web engine is not installed on this computer."""


# ----------------------------------------------------------------- loader --

def runtime_installed() -> str | None:
    """The installed runtime's version folder name, or None."""
    if not RUNTIME_FOLDER.is_dir():
        return None
    versions = [p.name for p in RUNTIME_FOLDER.iterdir() if p.is_dir() and (p / "msedgewebview2.exe").is_file()]
    return sorted(versions)[-1] if versions else None


def loader_path(reference_dir: str | Path) -> Path:
    return Path(reference_dir) / "webview2" / "WebView2Loader.dll"


def ensure_loader(reference_dir: str | Path, *, fetch: Callable[[str], bytes] | None = None) -> Path:
    """The loader library, downloaded once from the published SDK package and
    checked against the pinned hash.  Never overwritten once it is right."""
    target = loader_path(reference_dir)
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == LOADER_SHA256:
        return target
    fetch = fetch or _download
    package = fetch(LOADER_PACKAGE_URL)
    with zipfile.ZipFile(io.BytesIO(package)) as archive:
        blob = archive.read(LOADER_MEMBER)
        licence = archive.read("LICENSE.txt") if "LICENSE.txt" in archive.namelist() else b""
    digest = hashlib.sha256(blob).hexdigest()
    if digest != LOADER_SHA256:
        raise RuntimeError(f"the downloaded WebView2 loader does not match the pinned hash ({digest[:12]}...); not installed")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".dll.tmp")
    tmp.write_bytes(blob)
    replace_patiently(tmp, target)
    if licence:
        (target.parent / "LICENSE.txt").write_bytes(licence)
    (target.parent / "manifest.json").write_text(json.dumps({
        "version": LOADER_VERSION, "sha256": digest, "source": LOADER_PACKAGE_URL, "member": LOADER_MEMBER,
        "fetched_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
        "licence": "BSD-3-Clause, Microsoft Corporation (LICENSE.txt beside this file)",
    }, indent=2), encoding="utf-8")
    return target


def _download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "GW2Compass (window setup)"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


# --------------------------------------------------------------- COM glue --

class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def _user32() -> Any:
    """user32 with the argument types the 64-bit handles need (a bare int overflows)."""
    u = ctypes.windll.user32
    if not getattr(u, "_compass_typed", False):
        H, U, W, L = ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t
        u.DefWindowProcW.argtypes = [H, U, W, L]; u.DefWindowProcW.restype = L
        u.PostMessageW.argtypes = [H, U, W, L]; u.PostMessageW.restype = ctypes.c_int
        u.DestroyWindow.argtypes = [H]; u.ShowWindow.argtypes = [H, ctypes.c_int]
        u.GetClientRect.argtypes = [H, ctypes.c_void_p]; u.GetWindowRect.argtypes = [H, ctypes.c_void_p]
        u.IsIconic.argtypes = [H]; u.MonitorFromRect.argtypes = [ctypes.c_void_p, ctypes.c_uint]; u.MonitorFromRect.restype = H
        u.LoadCursorW.argtypes = [H, H]; u.LoadCursorW.restype = H          # the arrow cursor is resource 32512
        u.GetMessageW.argtypes = [ctypes.c_void_p, H, U, U]
        u._compass_typed = True
    return u


def _method(this: int, index: int, *argtypes: Any) -> Any:
    """The callable at vtable slot ``index`` of the COM object at ``this``."""
    vtable = ctypes.cast(ctypes.cast(this, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    prototype = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)
    return prototype(vtable[index])


class _Handler:
    """A COM object with IUnknown plus one ``Invoke(HRESULT, IUnknown*)`` - the shape
    of every WebView2 completed-handler.  Lives as long as the window does."""

    _QI = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
    _REF = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    _INVOKE = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p)

    def __init__(self, on_invoke: Callable[[int, int], int]) -> None:
        def query(this: int, iid: int, out: Any) -> int:
            out[0] = this                     # every interface asked for is this one
            return S_OK

        self._callbacks = (self._QI(query), self._REF(lambda this: 2), self._REF(lambda this: 1),
                           self._INVOKE(lambda this, hr, created: on_invoke(hr, created)))
        self._vtable = (ctypes.c_void_p * 4)(*(ctypes.cast(cb, ctypes.c_void_p).value for cb in self._callbacks))
        self._object = ctypes.c_void_p(ctypes.addressof(self._vtable))
        self.pointer = ctypes.addressof(self._object)


# ------------------------------------------------- the engine's processes --
#
# Block 31, section 1.  The engine runs as a tree of msedgewebview2 processes: its
# browser process (the parent of the rest, itself the child of the program that
# started it) and its gpu-process, renderer and utilities.  Every one of them names
# the engine folder it was started on (--user-data-dir).  A process is only ever
# ended here by that folder AND its parent - never by its name alone - and only
# while it is still the process that was looked at (the time it began).

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_TERMINATE = 0x0001
_USER_DATA_DIR = re.compile(r'--user-data-dir=(?:"([^"]*)"|(\S+))')


@dataclass(frozen=True)
class EngineProcess:
    """One process of an engine: its pid, its parent's, when it began (Windows' 100 ns
    ticks), and whether it is the engine's browser process (it has no --type)."""

    pid: int
    parent: int
    began: int | None
    browser: bool


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32), ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", ctypes.c_uint32), ("szExeFile", ctypes.c_wchar * 260)]


def _kernel32() -> Any:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    k.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    k.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.c_void_p] * 4
    k.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    return k


def all_processes() -> dict[int, tuple[int, str]]:
    """pid -> (parent pid, file name): every process on this PC, from one snapshot."""
    if sys.platform != "win32":
        return {}
    k = _kernel32()
    found: dict[int, tuple[int, str]] = {}
    snap = k.CreateToolhelp32Snapshot(0x2, 0)                          # TH32CS_SNAPPROCESS
    if not snap or snap == ctypes.c_void_p(-1).value:
        return found
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        more = k.Process32FirstW(snap, ctypes.byref(entry))
        while more:
            found[int(entry.th32ProcessID)] = (int(entry.th32ParentProcessID), str(entry.szExeFile))
            more = k.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k.CloseHandle(snap)
    return found


def began(pid: int) -> int | None:
    """When a process began, in Windows' 100 ns ticks; None when it is gone (or ended and
    still held by Windows)."""
    if sys.platform != "win32" or not pid:
        return None
    k = _kernel32()
    handle = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        code = ctypes.c_uint32()
        k.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        if not k.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:     # STILL_ACTIVE
            return None
        times = [ctypes.c_uint64() for _ in range(4)]
        if not k.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return None
        return int(times[0].value) or None
    finally:
        k.CloseHandle(handle)


def command_line(pid: int) -> str | None:
    """A process's command line (NtQueryInformationProcess, class 60), asked with the
    smallest right Windows has; None where it cannot be read."""
    if sys.platform != "win32":
        return None
    k = _kernel32()
    handle = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtQueryInformationProcess.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p,
                                                    ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
        ntdll.NtQueryInformationProcess.restype = ctypes.c_long
        size = 1 << 16
        buffer = ctypes.create_string_buffer(size)
        got = ctypes.c_ulong(0)
        if ntdll.NtQueryInformationProcess(handle, 60, buffer, size, ctypes.byref(got)) != 0:
            return None
        length = struct.unpack_from("<H", buffer.raw, 0)[0]
        pointer = struct.unpack_from("<Q", buffer.raw, 8)[0]
        return ctypes.wstring_at(pointer, length // 2) if pointer else ""
    finally:
        k.CloseHandle(handle)


def _folder(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(path))).rstrip("\\/")


def engine_processes(user_data_dir: str | Path, *, processes: dict[int, tuple[int, str]] | None = None,
                     read: Callable[[int], str | None] = command_line,
                     when: Callable[[int], int | None] = began) -> list[EngineProcess]:
    """Every engine process started on this engine folder: its --user-data-dir is the
    folder, or the EBWebView folder the engine keeps inside it."""
    folder = _folder(user_data_dir)
    names = {folder, _folder(Path(folder) / "EBWebView")}
    processes = all_processes() if processes is None else processes
    out: list[EngineProcess] = []
    for pid, (parent, exe) in processes.items():
        if exe.lower() != ENGINE_EXE:
            continue
        said = read(pid)
        found = _USER_DATA_DIR.search(said or "")
        if not found or _folder(found.group(1) or found.group(2)) not in names:
            continue
        out.append(EngineProcess(pid, int(parent), when(pid), "--type=" not in (said or "")))
    return out


def under(roots: Iterable[int], processes: dict[int, tuple[int, str]]) -> list[int]:
    """The roots and every engine process below them, the deepest first: a child is
    ended before its parent."""
    children: dict[int, list[int]] = {}
    for pid, (parent, exe) in processes.items():
        if exe.lower() == ENGINE_EXE:
            children.setdefault(parent, []).append(pid)
    order: list[int] = []
    todo = [int(r) for r in roots]
    while todo:
        pid = todo.pop()
        if pid in order:
            continue
        order.append(pid)
        todo.extend(children.get(pid, []))
    return list(reversed(order))


def end_if_still(pid: int, when: int | None, *, code: int = EXIT_ENGINE_STUCK) -> bool:
    """End one process, only while it is still the one looked at (the same time it began)."""
    if sys.platform != "win32" or not pid:
        return False
    if when is not None and began(pid) != when:
        return False
    k = _kernel32()
    handle = k.OpenProcess(PROCESS_TERMINATE, False, int(pid))
    if not handle:
        return False
    try:
        return bool(k.TerminateProcess(handle, int(code)))
    finally:
        k.CloseHandle(handle)


def own_engine(user_data_dir: str | Path, *, me: int | None = None,
               processes: dict[int, tuple[int, str]] | None = None,
               read: Callable[[int], str | None] = command_line,
               when: Callable[[int], int | None] = began) -> list[tuple[int, int | None]]:
    """This window's own engine: every engine process on its folder whose parent is this
    process, and the engine processes below them - (pid, began), children first."""
    me = os.getpid() if me is None else me
    processes = all_processes() if processes is None else processes
    roots = [p.pid for p in engine_processes(user_data_dir, processes=processes, read=read, when=when)
             if p.parent == me]
    return [(pid, when(pid)) for pid in under(roots, processes)]


def left_behind(user_data_dir: str | Path, *, processes: dict[int, tuple[int, str]] | None = None,
                read: Callable[[int], str | None] = command_line,
                when: Callable[[int], int | None] = began) -> list[tuple[int, int | None]]:
    """The engine processes on this folder whose parent is no running program - gone, or
    its pid now held by a process that began after the engine did - and the engine
    processes below them, children first.  An engine whose parent runs (the Compass
    Recorder, another open window) is never one of them."""
    processes = all_processes() if processes is None else processes
    roots = []
    for one in engine_processes(user_data_dir, processes=processes, read=read, when=when):
        parent_began = when(one.parent) if one.parent in processes else None
        if parent_began is not None and (one.began is None or parent_began <= one.began):
            continue                                # its parent runs, and began before it
        roots.append(one.pid)
    return [(pid, when(pid)) for pid in under(roots, processes)]


class CloseGuard:
    """The X always ends Compass (block 31, section 1).

    Started at the WM_CLOSE that closes a window: if ``run`` has not returned
    ``seconds`` later, it writes ONE log line, ends this window's own engine processes,
    stops the data (``stop``) with ``stop_seconds`` to do it, and ends the process with
    ``EXIT_ENGINE_STUCK``.  A normal close sets ``returned`` long before and the guard
    does nothing - no line.  Its every action is a parameter, so a test ends nothing."""

    def __init__(self, user_data_dir: str | Path, *, log: Any = None, stop: Callable[[], None] | None = None,
                 seconds: float = CLOSE_GUARD_SECONDS, stop_seconds: float = GUARD_STOP_SECONDS,
                 end_engine: Callable[[], Any] | None = None, gone: Callable[[], None] | None = None,
                 exit: Callable[[int], Any] = os._exit) -> None:
        self.user_data_dir = Path(user_data_dir)
        self.log = log
        self.stop = stop
        self.seconds = float(seconds)
        self.stop_seconds = float(stop_seconds)
        self.end_engine = end_engine or self._end_own_engine
        self.gone = gone
        self.exit = exit
        self.returned = threading.Event()
        self.fired = threading.Event()
        #: Set only if ``exit`` came back (a test's): the real one never does.
        self.done = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Counted from now: the WM_CLOSE.  A second X changes nothing."""
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._watch, name="compass-close-guard", daemon=True)
        self._thread.start()

    def _watch(self) -> None:
        if self.returned.wait(self.seconds):
            return
        self.fire()

    def fire(self) -> None:
        self.fired.set()
        if self.log is not None:
            try:
                self.log.warning(ENGINE_STUCK_LINE)
            except Exception:  # noqa: BLE001 - the line is never why Compass stays alive
                pass
        try:
            self.end_engine()
        except Exception:  # noqa: BLE001
            pass
        if self.stop is not None:
            stopping = threading.Thread(target=self._stop_quietly, name="compass-guard-stop", daemon=True)
            stopping.start()
            stopping.join(self.stop_seconds)
        if self.gone is not None:
            try:
                self.gone()
            except Exception:  # noqa: BLE001
                pass
        try:
            self.exit(EXIT_ENGINE_STUCK)
        finally:
            self.done.set()

    def _stop_quietly(self) -> None:
        try:
            self.stop()
        except Exception:  # noqa: BLE001
            pass

    def _end_own_engine(self) -> list[int]:
        ended = []
        for pid, when in own_engine(self.user_data_dir):
            if end_if_still(pid, when):
                ended.append(pid)
        return ended


def closing_marker(user_data_dir: str | Path, pid: int) -> Path:
    """Beside the engine folder: this process is closing a window on it."""
    return Path(user_data_dir).parent / f"engine-closing-{int(pid)}.json"


def still_closing(user_data_dir: str | Path, *, when: Callable[[int], int | None] = began) -> list[int]:
    """The Compass window processes closing a window on this engine folder right now: a
    marker whose process is still the one that wrote it.  A marker left by a process
    that has gone is removed."""
    out = []
    for marker in Path(user_data_dir).parent.glob("engine-closing-*.json"):
        try:
            said = json.loads(marker.read_text(encoding="utf-8"))
            pid, wrote = int(said["pid"]), said.get("began")
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if pid == os.getpid():
            continue
        now = when(pid)
        if now is not None and (wrote is None or int(wrote) == now):
            out.append(pid)
            continue
        try:
            marker.unlink()
        except OSError:
            pass
    return out


def clear_the_way(user_data_dir: str | Path, *, log: Any = None, wait: float = CLOSING_WAIT_SECONDS,
                  closing: Callable[[], list[int]] | None = None,
                  left: Callable[[], list[tuple[int, int | None]]] | None = None,
                  end: Callable[[int, int | None], bool] = end_if_still,
                  sleep: Callable[[float], None] = time.sleep) -> list[int]:
    """Before a window's engine starts (block 31, section 1b): a Compass window still
    closing on the same engine folder is waited for (up to ``wait`` seconds), then an
    engine a closed window left behind is ended - so a new window never joins a stuck
    engine.  Returns the pids ended."""
    closing = closing or (lambda: still_closing(user_data_dir))
    left = left or (lambda: left_behind(user_data_dir))
    started = time.monotonic()
    waited = closing()
    while waited and closing() and time.monotonic() - started < wait:
        sleep(0.2)
    if waited and log is not None:
        log.info(CLOSING_WAITED_LINE.format(seconds=time.monotonic() - started,
                                            pids=", ".join(str(p) for p in waited)))
    ended = [pid for pid, when in left() if end(pid, when)]
    if ended and log is not None:
        log.warning(LEFTOVER_LINE.format(pids=", ".join(str(p) for p in ended)))
    return ended


# ------------------------------------------------------------------ window --

class FLASHWINFO(ctypes.Structure):
    """What FlashWindowEx is told: which window, how, how many times."""

    _fields_ = [("cbSize", ctypes.c_uint32), ("hwnd", ctypes.c_void_p),
                ("dwFlags", ctypes.c_uint32), ("uCount", ctypes.c_uint32),
                ("dwTimeout", ctypes.c_uint32)]


#: A window's size the first time it opens, before it has a placement of its own to
#: come back to: the one place a window's size is set.
FIRST_SIZE = (1280, 860)


class WebViewWindow:
    """One top-level window showing one URL in the web engine.  ``run`` blocks
    until the window is closed."""

    def __init__(self, *, loader: Path, user_data_dir: Path, placement_file: Path | None = None,
                 title: str = "GW2 Compass", on_ready: Callable[[], None] | None = None,
                 minimised: bool = False, hide_on_close: bool = False,
                 size: tuple[int, int] = FIRST_SIZE, log: Any = None,
                 stop_data: Callable[[], None] | None = None) -> None:
        if sys.platform != "win32":
            raise RuntimeError("the Compass window needs Windows")
        self.loader = loader
        self.user_data_dir = Path(user_data_dir)
        #: Where the close guard and the start's clearing write their lines, and what
        #: stops the window's data when the guard has to end Compass (block 31, 1).
        self.log = log
        self.stop_data = stop_data
        self.close_guard: CloseGuard | None = None
        self.placement_file = placement_file
        self.title = title
        self.on_ready = on_ready
        #: Opened by the logon task: on the taskbar, not in front of him (block 16, section 7).
        self.minimised = minimised
        #: The Compass Recorder's window (block 23, section 3c): the close button hides
        #: it - its taskbar button goes with it - and the program runs on; ``show``
        #: brings it back.  The process ends with the Windows session.
        self.hide_on_close = hide_on_close
        #: Width and height the first time it opens (the Compass Recorder asks for
        #: what its side-by-side page needs; block 24, section 5).
        self.size = (int(size[0]), int(size[1]))
        self.hwnd = 0
        self.controller: int | None = None
        self.webview: int | None = None
        self.url = ""
        self._keep: list[Any] = []

    # -- placement ------------------------------------------------------------

    def _saved_placement(self) -> tuple[int, int, int, int] | None:
        if self.placement_file is None or not self.placement_file.is_file():
            return None
        try:
            data = json.loads(self.placement_file.read_text(encoding="utf-8"))
            x, y, w, h = (int(data[k]) for k in ("x", "y", "width", "height"))
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            return None
        if w < 300 or h < 200:
            return None
        rect = RECT(x, y, x + w, y + h)
        if not _user32().MonitorFromRect(ctypes.byref(rect), MONITOR_DEFAULTTONULL):
            return None                        # that monitor is not connected right now
        return x, y, w, h

    def _save_placement(self) -> None:
        if self.placement_file is None or not self.hwnd:
            return
        rect = RECT()
        if not _user32().GetWindowRect(self.hwnd, ctypes.byref(rect)):
            return
        if _user32().IsIconic(self.hwnd):
            return
        try:
            self.placement_file.parent.mkdir(parents=True, exist_ok=True)
            self.placement_file.write_text(json.dumps({"x": rect.left, "y": rect.top, "width": rect.right - rect.left,
                                                       "height": rect.bottom - rect.top}), encoding="utf-8")
        except OSError:
            pass

    # -- engine ---------------------------------------------------------------

    def _bounds(self) -> RECT:
        rect = RECT()
        _user32().GetClientRect(self.hwnd, ctypes.byref(rect))
        return rect

    def _on_environment(self, hr: int, environment: int) -> int:
        if hr != S_OK or not environment:
            self.error = f"the web engine could not start (code {hr & 0xFFFFFFFF:#010x})"
            _user32().PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
            return S_OK
        create = _method(environment, ENV_CREATE_CONTROLLER, ctypes.c_void_p, ctypes.c_void_p)
        self._controller_handler = _Handler(self._on_controller)
        create(environment, self.hwnd, self._controller_handler.pointer)
        return S_OK

    def _on_controller(self, hr: int, controller: int) -> int:
        if hr != S_OK or not controller:
            self.error = f"the web engine could not open a view (code {hr & 0xFFFFFFFF:#010x})"
            _user32().PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
            return S_OK
        _method(controller, 1)(controller)                                  # AddRef: we keep it
        self.controller = controller
        webview = ctypes.c_void_p()
        _method(controller, CTRL_GET_COREWEBVIEW2, ctypes.POINTER(ctypes.c_void_p))(controller, ctypes.byref(webview))
        self.webview = webview.value
        settings = ctypes.c_void_p()
        _method(self.webview, WV_GET_SETTINGS, ctypes.POINTER(ctypes.c_void_p))(self.webview, ctypes.byref(settings))
        if settings.value:
            _method(settings.value, SETTINGS_PUT_STATUS_BAR, ctypes.c_int)(settings.value, 0)
            _method(settings.value, SETTINGS_PUT_CONTEXT_MENUS, ctypes.c_int)(settings.value, 0)
            _method(settings.value, 2)(settings.value)                      # Release
        _method(controller, CTRL_PUT_BOUNDS, RECT)(controller, self._bounds())
        _method(controller, CTRL_PUT_IS_VISIBLE, ctypes.c_int)(controller, 1)
        _method(self.webview, WV_NAVIGATE, wintypes.LPCWSTR)(self.webview, self.url)
        if self.on_ready is not None:
            self.on_ready()
        return S_OK

    # -- the window -------------------------------------------------------------

    def _wndproc(self, hwnd: int, message: int, wparam: int, lparam: int) -> int:
        if message == WM_SETFOCUS and self.controller:
            # The keyboard goes to the page whenever the window takes it - by a
            # click on its title, the taskbar or Alt+Tab - not only by a click
            # inside the page.  Without this the window came to the front with the
            # keyboard on its own frame, and F5 went nowhere (block 26, section 1).
            _method(self.controller, CTRL_MOVE_FOCUS, ctypes.c_int)(self.controller, MOVE_FOCUS_PROGRAMMATIC)
            return 0
        if message == WM_KEYDOWN and self.webview and self._reload_key(wparam):
            # ...and a key that still lands on the frame reloads the page all the same.
            self.reload()
            return 0
        if message == WM_SIZE and self.controller:
            _method(self.controller, CTRL_PUT_BOUNDS, RECT)(self.controller, self._bounds())
            return 0
        if message == WM_MOVE and self.controller:
            _method(self.controller, CTRL_NOTIFY_PARENT_MOVED)(self.controller)
            return 0
        if message == WM_CLOSE and self.hide_on_close:
            self._save_placement()
            _user32().ShowWindow(hwnd, SW_HIDE)
            return 0
        if message == WM_SHOW_AGAIN:
            user32 = _user32()
            user32.ShowWindow(hwnd, SW_RESTORE if user32.IsIconic(hwnd) else SW_SHOW)
            user32.SetForegroundWindow(hwnd)
            return 0
        if message == WM_CLOSE:
            # The X always ends Compass (block 31, section 1): the guard is counted from
            # this moment and started before anything that could wait; the window goes
            # from the screen at once, whatever the engine does next; then the engine's
            # Close as before - which a stuck engine held for 35 s and more.
            guard = getattr(self, "close_guard", None)
            if guard is not None:
                self._say_closing()
                guard.start()
            _user32().ShowWindow(hwnd, SW_HIDE)
            self._save_placement()
            if self.controller:
                _method(self.controller, CTRL_CLOSE)(self.controller)
                self.controller = None
            _user32().DestroyWindow(hwnd)
            return 0
        if message == WM_DESTROY:
            _user32().PostQuitMessage(0)
            return 0
        return _user32().DefWindowProcW(hwnd, message, wparam, lparam)

    def _say_closing(self) -> None:
        """This process is closing a window on its engine folder: a window started
        meanwhile on the same folder waits for it (block 31, section 1b)."""
        try:
            closing_marker(self.user_data_dir, os.getpid()).write_text(
                json.dumps({"pid": os.getpid(), "began": began(os.getpid()),
                            "at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat()}), encoding="utf-8")
        except OSError:
            pass

    def _said_closed(self) -> None:
        try:
            closing_marker(self.user_data_dir, os.getpid()).unlink()
        except OSError:
            pass

    @staticmethod
    def _reload_key(key: int) -> bool:
        """F5, or Ctrl+R: the two keys a browser reloads a page on."""
        if key == VK_F5:
            return True
        return key == VK_R and bool(_user32().GetKeyState(VK_CONTROL) & 0x8000)

    def reload(self) -> None:
        """The page loaded again, as F5 does inside it."""
        if self.webview:
            _method(self.webview, WV_RELOAD)(self.webview)

    #: FlashWindowEx: flash the taskbar button and stop as soon as the window
    #: comes to the front.  No sound, and no repeat - a window that flashes
    #: every minute is one nobody looks at.
    FLASHW_TRAY = 0x00000002
    FLASHW_TIMERNOFG = 0x0000000C

    def flash(self) -> bool:
        """Flash the taskbar button once, for a problem just shown."""
        if not self.hwnd:
            return False
        info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), ctypes.c_void_p(self.hwnd),
                          self.FLASHW_TRAY | self.FLASHW_TIMERNOFG, 3, 0)
        return bool(_user32().FlashWindowEx(ctypes.byref(info)))

    def close(self) -> None:
        """Ask the window to close from any thread."""
        if self.hwnd:
            _user32().PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    def show(self) -> bool:
        """Show the window and bring it to the front, from any thread: the window's
        own thread does it, when its message comes round."""
        if not self.hwnd:
            return False
        return bool(_user32().PostMessageW(self.hwnd, WM_SHOW_AGAIN, 0, 0))

    def visible(self) -> bool:
        """Whether Windows shows the window now (IsWindowVisible)."""
        return bool(self.hwnd and _user32().IsWindowVisible(self.hwnd))

    def run(self, url: str) -> str | None:
        """Open the window on ``url`` and pump messages until it closes.  Returns an
        error description when the engine could not start, else None."""
        self.url = url
        self.error: str | None = None
        user32, kernel32, ole32 = _user32(), ctypes.windll.kernel32, ctypes.windll.ole32
        try:
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))     # per-monitor v2: crisp on every screen
        except (AttributeError, OSError):
            pass
        ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = BROWSER_ARGUMENTS
        self.user_data_dir.mkdir(parents=True, exist_ok=True)
        # Before this window's engine starts: never join an engine a closed window left
        # behind (block 31, section 1b).  Clearing the way is never why a window does
        # not open.
        try:
            clear_the_way(self.user_data_dir, log=self.log)
        except Exception as exc:  # noqa: BLE001
            if self.log is not None:
                self.log.debug("could not look for a web engine left behind: %s", exc)
        if not self.hide_on_close:
            self.close_guard = CloseGuard(self.user_data_dir, log=self.log, stop=self.stop_data,
                                          gone=self._said_closed)
        try:
            return self._run()
        finally:
            guard = self.close_guard
            if guard is not None:
                guard.returned.set()
                if guard.fired.is_set():
                    # The guard is ending Compass: the engine's Close came back only
                    # because its processes were ended.  Its exit, and its exit code,
                    # are the end - not a normal return from here.
                    guard.done.wait(guard.stop_seconds + 5.0)
            self._said_closed()

    def _run(self) -> str | None:
        user32, kernel32 = _user32(), ctypes.windll.kernel32

        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)
        wndproc = WNDPROC(lambda h, m, w, l: self._wndproc(h, m, w, l))
        self._keep.append(wndproc)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", ctypes.c_uint), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", ctypes.c_void_p), ("hIcon", ctypes.c_void_p),
                        ("hCursor", ctypes.c_void_p), ("hbrBackground", ctypes.c_void_p), ("lpszMenuName", wintypes.LPCWSTR),
                        ("lpszClassName", wintypes.LPCWSTR)]

        instance = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW(0, wndproc, 0, 0, instance, None, user32.LoadCursorW(None, 32512), None, None,
                       "GW2CompassWindow")
        self._keep.append(wc)
        user32.RegisterClassW(ctypes.byref(wc))
        placement = self._saved_placement()
        x, y, w, h = placement if placement else (CW_USEDEFAULT, CW_USEDEFAULT, *self.size)
        user32.CreateWindowExW.restype = ctypes.c_void_p
        user32.CreateWindowExW.argtypes = [ctypes.c_uint, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_uint, ctypes.c_int,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                                           ctypes.c_void_p, ctypes.c_void_p]
        style = WS_OVERLAPPEDWINDOW if self.minimised else WS_OVERLAPPEDWINDOW | WS_VISIBLE
        self.hwnd = user32.CreateWindowExW(0, "GW2CompassWindow", self.title, style,
                                           x, y, w, h, None, None, instance, None)
        if not self.hwnd:
            return "Windows refused to create the window"
        user32.ShowWindow(self.hwnd, SW_SHOWMINNOACTIVE if self.minimised else SW_SHOW)

        library = ctypes.WinDLL(str(self.loader))
        create = library.CreateCoreWebView2EnvironmentWithOptions
        create.restype = ctypes.c_long
        create.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
        self._environment_handler = _Handler(self._on_environment)
        hr = create(None, str(self.user_data_dir), None, self._environment_handler.pointer)
        if hr != S_OK:
            user32.DestroyWindow(self.hwnd)
            return f"the web engine could not be started (code {hr & 0xFFFFFFFF:#010x}); is the WebView2 runtime installed?"

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        return self.error


__all__ = ["WebViewWindow", "ensure_loader", "loader_path", "runtime_installed", "RuntimeMissing", "LOADER_VERSION",
           "LOADER_SHA256", "RUNTIME_DOWNLOAD", "BROWSER_ARGUMENTS", "CloseGuard", "EngineProcess", "clear_the_way",
           "engine_processes", "left_behind", "own_engine", "still_closing", "ENGINE_STUCK_LINE", "LEFTOVER_LINE",
           "EXIT_ENGINE_STUCK"]
