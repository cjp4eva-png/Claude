"""The X leaves the screen at once, whatever Python is doing (block 34, section 10b; the check of 687be43,
Finding 4: 0.80 s to leave the screen while the first plan walk ran, against 0.02 s idle).

Every message the window got went through Python - the loop that fetched it and the procedure that
answered it - and each waited its turn for the interpreter.  Now the loop and the procedure's first step
are machine instructions of their own: every message Python has no part in goes to DefWindowProcW
directly, and WM_CLOSE hides the window before Python is asked anything.  The real thing is run here, in
a child process whose interpreter another thread holds in long C calls.
"""

from __future__ import annotations

import ctypes
import inspect
import json
import re
import subprocess
import sys
import sysconfig
import time
import unittest
from ctypes import wintypes
from pathlib import Path
from unittest import mock

from compass import webview

from tests.compass_support import temp_root

ROOT = Path(__file__).resolve().parents[1]
NATIVE = sys.platform == "win32" and sysconfig.get_platform() == "win-amd64"

#: The child: a window on the native parts, off every screen and out of the taskbar, a thread holding the
#: interpreter in one C call after another; its hwnd first, and what its Python procedure saw at the end.
CHILD = r'''
import ctypes, json, sys, threading
from ctypes import wintypes
sys.path.insert(0, sys.argv[1])
from compass import webview as w
u = w._user32()
u.RegisterClassW.restype = ctypes.c_uint16
u.CreateWindowExW.restype = ctypes.c_void_p
u.CreateWindowExW.argtypes = [ctypes.c_uint, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_uint, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                              ctypes.c_void_p, ctypes.c_void_p]
u.PostQuitMessage.argtypes = [ctypes.c_int]
seen, visible_at_close = [], []
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)
def proc(h, m, wp, lp):
    seen.append(int(m))
    if m == w.WM_CLOSE:
        visible_at_close.append(bool(u.IsWindowVisible(h)))
        u.DestroyWindow(h)
        return 0
    if m == w.WM_DESTROY:
        u.PostQuitMessage(0)
        return 0
    return u.DefWindowProcW(h, m, wp, lp)
callback = WNDPROC(proc)
native = w.native_parts(callback)
class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", ctypes.c_uint), ("lpfnWndProc", ctypes.c_void_p), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", ctypes.c_void_p), ("hIcon", ctypes.c_void_p),
                ("hCursor", ctypes.c_void_p), ("hbrBackground", ctypes.c_void_p),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]
kernel32 = ctypes.windll.kernel32
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
instance = kernel32.GetModuleHandleW(None)
wc = WNDCLASSW(0, native.procedure, 0, 0, instance, None, None, None, None, "CompassXTest")
assert u.RegisterClassW(ctypes.byref(wc))
hwnd = u.CreateWindowExW(0x80 | 0x08000000, "CompassXTest", "compass x test", 0x80000000 | 0x10000000,
                         -32000, -32000, 200, 100, None, None, instance, None)
stop, hogging = threading.Event(), threading.Event()
def hog():
    while not stop.is_set():
        hogging.set()
        sum(range(30_000_000))
threading.Thread(target=hog, daemon=True).start()
hogging.wait()
print(json.dumps({"hwnd": int(hwnd)}), flush=True)
said = native.loop()
stop.set()
print(json.dumps({"loop_said": said, "seen": sorted(set(seen)), "visible_at_close": visible_at_close}), flush=True)
'''


@unittest.skipUnless(NATIVE, "the native parts are made only for a 64-bit x86 Python on Windows")
class TheRealThingWithTheInterpreterHeld(unittest.TestCase):
    def closed(self, message: int, wparam: int) -> tuple[float, dict]:
        script = temp_root() / "x_child.py"
        script.write_text(CHILD, encoding="utf-8")
        user32 = ctypes.WinDLL("user32")
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.IsWindowVisible.argtypes = user32.IsWindow.argtypes = [wintypes.HWND]
        child = subprocess.Popen([sys.executable, str(script), str(ROOT)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        hwnd = json.loads(child.stdout.readline())["hwnd"]
        time.sleep(0.5)
        started = time.perf_counter()
        self.assertTrue(user32.PostMessageW(hwnd, message, wparam, 0))
        hidden = None
        while time.perf_counter() - started < 5:
            if not (user32.IsWindow(hwnd) and user32.IsWindowVisible(hwnd)):
                hidden = time.perf_counter() - started
                break
            time.sleep(0.0005)
        out, _ = child.communicate(timeout=60)
        self.assertEqual(0, child.returncode, out)
        return hidden, json.loads(out.strip().splitlines()[-1])

    #: What the hide may take here: the block's 0.1 s with room for a busy machine (block 35, section 8; the
    #: check of 5583e8a, Finding 12: 5583e8a had widened it to 2.0 s).  On a quiet machine it is 1 to 2 ms (block
    #: 34's truths: 1.4 to 1.6 ms on real windows during the first plan walk, 1.0 to 1.5 ms here); a whole suite
    #: running beside other work measured 0.94 s once - the machine's own scheduling, not the interpreter, which
    #: the order below proves.  Python's own loop took 2.6 to 3.7 s with the interpreter held so: 0.5 s still tells
    #: the two apart five times over.
    QUIET_ENOUGH = 0.5

    def test_a_close_hides_before_python_is_asked(self) -> None:
        hidden, said = self.closed(webview.WM_CLOSE, 0)
        self.assertIsNotNone(hidden)
        self.assertLess(hidden, self.QUIET_ENOUGH, "the window leaves the screen while the interpreter is held")
        self.assertEqual([False], said["visible_at_close"], "already off the screen when Python is asked")
        self.assertEqual(0, said["loop_said"], "the loop ends at WM_QUIT")

    def test_the_xs_own_message_hides_the_same_way(self) -> None:
        hidden, said = self.closed(0x0112, 0xF060)               # WM_SYSCOMMAND, SC_CLOSE: what the X sends
        self.assertLess(hidden, self.QUIET_ENOUGH)
        self.assertEqual([False], said["visible_at_close"])

    def test_only_its_own_messages_reach_python(self) -> None:
        _, said = self.closed(webview.WM_CLOSE, 0)
        self.assertTrue(set(said["seen"]) <= set(webview.PYTHON_MESSAGES), said["seen"])
        self.assertIn(webview.WM_CLOSE, said["seen"])


class TheInstructions(unittest.TestCase):
    def test_the_close_is_asked_first_and_every_python_message_after(self) -> None:
        code = webview.procedure_code(0x1111111111111111, 0x2222222222222222, 0x3333333333333333)
        self.assertTrue(code.startswith(b"\x83\xfa\x10\x0f\x84"), "cmp edx, WM_CLOSE; je: the hide first")
        for message in webview.PYTHON_MESSAGES:
            said = (b"\x83\xfa" + bytes([message])) if message < 128 else (b"\x81\xfa" + message.to_bytes(4, "little"))
            self.assertIn(said, code, hex(message))
        for address in (0x1111111111111111, 0x2222222222222222, 0x3333333333333333):
            self.assertIn(b"\x48\xb8" + address.to_bytes(8, "little"), code)
        self.assertTrue(code.endswith(b"\x48\xb8" + (0x1111111111111111).to_bytes(8, "little") + b"\xff\xe0"),
                        "the last step hands the message to Python, as if Python were called itself")

    def test_the_loop_fetches_translates_and_hands_out(self) -> None:
        code = webview.loop_code(0xA, 0xB, 0xC)
        at = [code.index(b"\x48\xb8" + n.to_bytes(8, "little")) for n in (0xA, 0xB, 0xC)]
        self.assertEqual(sorted(at), at, "GetMessageW, then TranslateMessage, then DispatchMessageW")
        self.assertTrue(code.startswith(b"\x48\x83\xec\x58") and code.endswith(b"\x48\x83\xc4\x58\xc3"))

    def test_every_message_the_python_procedure_answers_reaches_it(self) -> None:
        body = inspect.getsource(webview.WebViewWindow._wndproc)
        answered = {getattr(webview, name) for name in re.findall(r"message == (WM_[A-Z_]+)", body)}
        self.assertTrue(answered)
        self.assertEqual(set(), answered - set(webview.PYTHON_MESSAGES))

    def test_another_python_keeps_the_python_loop(self) -> None:
        with mock.patch.object(webview.sysconfig, "get_platform", return_value="win-arm64"):
            self.assertIsNone(webview.native_parts(object()))

    def test_the_window_runs_on_them(self) -> None:
        body = inspect.getsource(webview.WebViewWindow._run)
        self.assertIn("native = native_parts(wndproc)", body)
        self.assertIn("procedure = native.procedure if native is not None else", body)
        self.assertIn("native.loop()", body)
        self.assertIn('("lpfnWndProc", ctypes.c_void_p)', body)


if __name__ == "__main__":
    unittest.main()
