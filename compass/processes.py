"""Is that process alive, since when, and how much memory is it holding.

The health window's first question about every background program is whether
it is running, and the only honest answer is the operating system's.  A log
line says what happened once; a health file says what the program believed
when it last wrote; neither says the process still exists.

Asked through the Windows API directly rather than by running a command: this
is asked every minute, for three processes, and starting a shell to find out
would cost more than everything else the window does put together.  ``tasklist``
is not used at all - it has been unreliable here before.

Nothing in this module can change a process.  It opens each one with the
smallest right Windows has (``PROCESS_QUERY_LIMITED_INFORMATION``), which
permits asking and nothing else.
"""

from __future__ import annotations

import ctypes
import datetime as _dt
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: The smallest access right that answers all three questions.  Notably not
#: PROCESS_TERMINATE: this module cannot end a process even by accident.
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259

#: Windows counts time in 100-nanosecond ticks from 1601.
_EPOCH = _dt.datetime(1601, 1, 1, tzinfo=_dt.timezone.utc)

_PID_LINE = re.compile(r"pid=(\d+)")


@dataclass(frozen=True)
class Running:
    """What the operating system says about one process."""

    pid: int
    started_at: _dt.datetime | None = None
    memory_mb: float | None = None

    def running_for(self, now: _dt.datetime) -> _dt.timedelta | None:
        return None if self.started_at is None else now - self.started_at


class _FILETIME(ctypes.Structure):
    _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_uint32)]

    @property
    def ticks(self) -> int:
        return (self.high << 32) | self.low


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_uint32), ("PageFaultCount", ctypes.c_uint32),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def pid_in(path: Path) -> int | None:
    """The pid out of a lock's sidecar file: ``Dedicated-PC pid=7100 run``."""
    try:
        found = _PID_LINE.search(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return int(found.group(1)) if found else None


def look_at(pid: int | None) -> Running | None:
    """What the operating system says, or None when there is no such process.

    None is the answer to "is it running" as much as a Running is: a pid file
    left behind by a process that has gone answers None, which is exactly what
    the window needs to turn a line red.
    """
    if not pid or sys.platform != "win32":
        return None
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        code = ctypes.c_uint32()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return None
        if code.value != STILL_ACTIVE:
            return None                       # it has ended and Windows still holds the handle
        return Running(pid=int(pid), started_at=_started(kernel32, handle),
                       memory_mb=_memory_mb(kernel32, handle))
    finally:
        kernel32.CloseHandle(handle)


def _started(kernel32: Any, handle: Any) -> _dt.datetime | None:
    creation, exited, kernel, user = (_FILETIME() for _ in range(4))
    if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in (creation, exited, kernel, user))):
        return None
    if not creation.ticks:
        return None
    return _EPOCH + _dt.timedelta(microseconds=creation.ticks / 10)


def _memory_mb(kernel32: Any, handle: Any) -> float | None:
    counters = _PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(counters)
    # K32GetProcessMemoryInfo lives in kernel32 from Windows 7 on, so there is
    # no psapi.dll to load and no version to check.
    if not kernel32.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
        return None
    return counters.WorkingSetSize / (1024 * 1024)


#: A second window's name on the same PC, as the two-copy checks of step 6 run it:
#: a viewer on DEDICATED-PC must not write its peer file under DEDICATED-PC's name.
MACHINE_NAME_ENV = "COMPASS_MACHINE_NAME"


def machine_name() -> str:
    """This computer's name, as Windows knows it - never typed anywhere - in UPPER,
    the way he says them: DEDICATED-PC, CHINO-DESKTOP (block 17, section 3b).

    Windows calls his playing PC "Chino-Desktop", Black Box's packets say
    "CHINO-DESKTOP", and the window wrote the first spelling into its track
    folder, its game-session rows and its packets while the health file wrote the
    second: two spellings of one PC in his files.  Every writer takes the name
    from here; every reader folds case, so rows written the old way are still
    the same PC."""
    import os
    import platform

    name = os.environ.get(MACHINE_NAME_ENV) or platform.node()
    return name.upper() if name else "this computer"


def same_machine(one: Any, other: Any) -> bool:
    """Whether two spellings name one PC: "Chino-Desktop" is CHINO-DESKTOP."""
    return str(one or "").strip().upper() == str(other or "").strip().upper()


__all__ = ["Running", "look_at", "pid_in", "machine_name", "same_machine", "PROCESS_QUERY_LIMITED_INFORMATION"]
