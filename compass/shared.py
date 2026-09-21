"""Reading a file without stopping the program that writes it.

Step 6, block 3, 7.3.  On Windows a file cannot be renamed over while another program
has it open, unless that program said, when it opened it, that a delete may go through
(``FILE_SHARE_DELETE``).  Python's own ``open()`` does not say so, so a viewer reading
the mirror once a minute made DEDICATED-PC's publisher retry its saves: 33 "save retried
file=published.json ... Access is denied" lines in one night, and 87 for latest.json.

Every read of a file somebody else may be replacing goes through here instead.  Off
Windows, and if the handle cannot be opened this way, it falls back to ``open()`` - the
sharing is an improvement on a read, never a condition of it.
"""

from __future__ import annotations

#: What a file is called in the local copy until it has landed whole, and the
#: recorder's own two endings for a file it is still writing.  They live here,
#: in the module with no imports of its own, because every loader has to leave
#: them out and there must be exactly one of each name (block 11, section 13).
COPYING = ".copying"
PART = ".part"
TMP = ".tmp"
#: All three: what an unfinished data file is called, whoever is writing it.
UNFINISHED: tuple[str, ...] = (PART, TMP, COPYING)


def whole(path) -> bool:
    """Whether this name is a finished file rather than one being written."""
    return not str(getattr(path, "name", path)).endswith(UNFINISHED)


def whole_files(folder, pattern: str = "*.jsonl*", *, recurse: bool = True) -> list:
    """Every finished data file under a folder, in name order.

    A folder that is not there is no files.  A name still carrying one of the
    unfinished endings is not a file anybody may read: the recorder is still
    writing it, or the copy from the NAS has not finished landing it.
    """
    from pathlib import Path as _Path

    root = _Path(folder)
    if not root.is_dir():
        return []
    found = root.rglob(pattern) if recurse else root.glob(pattern)
    return sorted(p for p in found if p.is_file() and whole(p))

import os
from pathlib import Path
from typing import Any, BinaryIO

#: What CreateFileW is told: read, and everyone else may read, write or delete.
_GENERIC_READ = 0x80000000
_SHARE_ALL = 0x00000001 | 0x00000002 | 0x00000004        # read | write | delete
_OPEN_EXISTING = 3
_FLAG_BACKUP_SEMANTICS = 0x02000000
_INVALID = -1


_CREATE: Any = None


def _create_file() -> Any:
    """CreateFileW, bound so that its own error code is kept for us.

    ``ctypes.get_last_error()`` is only the error of the last call made through a
    binding that asked for it (``use_last_error=True``); through ``ctypes.windll``
    it is whatever such a call left behind, long ago.  So a missing file, opened
    after any real "in use" refusal anywhere in the program, read back the stale
    32 - "being used by another process" - and was taken for a file in use and
    tried again, four times, with a pause between: 52 s of the suite's waiting,
    and a local copy that could call a file missing from the NAS "in use"
    (block 12, section 1).  Bound this way, the error is this call's own.
    """
    global _CREATE
    if _CREATE is None:
        import ctypes
        from ctypes import wintypes

        create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
        create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        create.restype = wintypes.HANDLE
        _CREATE = create
    return _CREATE


def open_shared(path: str | os.PathLike[str]) -> BinaryIO:
    """The file open for reading, with a delete or a rename over it still allowed."""
    if os.name != "nt":
        return open(path, "rb")                          # noqa: SIM115 - the caller closes it
    try:
        import ctypes
        import msvcrt

        create = _create_file()
        handle = create(str(path), _GENERIC_READ, _SHARE_ALL, None, _OPEN_EXISTING, _FLAG_BACKUP_SEMANTICS, None)
        if handle in (_INVALID, ctypes.c_void_p(-1).value, None):
            raise ctypes.WinError(ctypes.get_last_error())
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        return os.fdopen(fd, "rb")
    except OSError:
        raise
    except Exception:                                     # noqa: BLE001 - never worse than a plain open
        return open(path, "rb")                           # noqa: SIM115 - the caller closes it


def read_bytes(path: str | os.PathLike[str], *, tries: int = 4, seconds: float = 0.3) -> bytes:
    """The file, tried again for a moment while somebody is replacing it.

    ReplaceFileW - what a save uses when a reader has the file open - is not one
    instant the way a rename is: for a moment the old file is going and the new one is
    not yet there, and an open in that moment is refused.  A reader that waits 0.1 s
    never sees it; one that does not would say a whole file was unreadable.
    """
    import time

    pause = seconds / max(1, tries - 1)
    for attempt in range(1, tries + 1):
        try:
            with open_shared(path) as handle:
                return handle.read()
        except PermissionError:
            if attempt == tries:
                raise
            time.sleep(pause)
    raise PermissionError(str(path))                      # pragma: no cover - the loop returns or raises


def read_text(path: str | os.PathLike[str], encoding: str = "utf-8") -> str:
    return read_bytes(path).decode(encoding)


def read_json(path: str | os.PathLike[str]) -> Any:
    import json

    return json.loads(read_text(path))


def copy_from(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
    """Copy a file somebody else may be replacing, without ever holding up their save."""
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    with open_shared(source) as incoming, open(target, "wb") as out:
        while True:
            chunk = incoming.read(1 << 20)
            if not chunk:
                return
            out.write(chunk)


__all__ = ["open_shared", "read_bytes", "read_text", "read_json", "copy_from"]
