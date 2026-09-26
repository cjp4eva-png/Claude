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
import sys
import urllib.request
import zipfile
from ctypes import wintypes
from pathlib import Path
from typing import Any, Callable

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
                 size: tuple[int, int] = FIRST_SIZE) -> None:
        if sys.platform != "win32":
            raise RuntimeError("the Compass window needs Windows")
        self.loader = loader
        self.user_data_dir = Path(user_data_dir)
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
           "LOADER_SHA256", "RUNTIME_DOWNLOAD", "BROWSER_ARGUMENTS"]
