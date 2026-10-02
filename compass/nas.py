"""A NAS that does not answer, remembered.

On 16 September the audit pointed Compass at a share that never answers.  Every
screen that touched it waited about 21 seconds - the health page, the alert band
on every screen, the Item screen, the Drops tab, 46 seconds for Projects - and
waited the same again on the next request, because a failed look was never
remembered.

So a look at anything on a network share goes through here:

* the first look that gets no answer costs at most five seconds;
* for the next five minutes every look at that share is answered at once with
  "the NAS is not answering since 10:12; last read at 10:02";
* then one look again, and a share that answers is forgotten as a fault.

A missing file on a share that answers is not a NAS fault, and is raised as the
missing file it is.
"""

from __future__ import annotations

import datetime as _dt
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

#: The longest one look may take before the share counts as not answering.  Four
#: seconds, so a page that makes one look and some work of its own still answers
#: inside five.
LOOK_SECONDS = 4.0
#: How long a share that did not answer is remembered as down.
REMEMBER_SECONDS = 300.0

#: What Windows says when the machine or the share is not there, as opposed to
#: the file.  53 network path not found, 64 network name no longer available,
#: 67 network name cannot be found, 1231/1232 not reachable, 59 unexpected
#: network error, 121 semaphore timeout, 1236 connection aborted, 2 "system
#: cannot find the file" is deliberately not among them.
NETWORK_ERRORS = {53, 59, 64, 67, 121, 1231, 1232, 1236}


class NasNotAnswering(OSError):
    """The share did not answer.  An OSError, so every reader that already copes
    with a folder it cannot open copes with this too."""


@dataclass
class _Share:
    down_since: float | None = None      # wall clock
    looked_at: float = 0.0               # monotonic
    last_good: float | None = None       # wall clock


_SHARES: dict[str, _Share] = {}
_LOCK = threading.Lock()


def share_of(path: str | os.PathLike[str]) -> str:
    """``\\\\192.168.1.88\\NAZ`` for a share path, ``N:`` for a drive; "" for neither."""
    said = str(path).replace("/", "\\")
    if said.startswith("\\\\"):
        parts = [p for p in said.split("\\") if p]
        return "\\\\" + "\\".join(parts[:2]) if len(parts) >= 2 else ""
    drive = os.path.splitdrive(said)[0]
    return drive.upper() if drive else ""


def is_remote(path: str | os.PathLike[str]) -> bool:
    """A share, or a drive letter Windows says is a network drive."""
    share = share_of(path)
    if share.startswith("\\\\"):
        return True
    if not share or os.name != "nt":
        return False
    try:
        import ctypes

        return ctypes.windll.kernel32.GetDriveTypeW(share + "\\") == 4      # DRIVE_REMOTE
    except Exception:                                   # noqa: BLE001 - unknown is local
        return False


def folder_under(root: str | os.PathLike[str], *names: str) -> Path:
    """``root/names...``, made where it is missing - but never ``root`` itself.

    A viewing PC writes under the mirror (its heartbeat, its journal, its track),
    and a mirror folder that is not there is not made again by it (block 43,
    section 1(c); the block-42 check's Finding 3): opening the health page while
    the folder was gone made it again, holding that PC's heartbeat alone, and a
    minute later the band's "the mirror folder is not there" went quiet over a
    mirror nothing was published to.  Raises FileNotFoundError - an OSError, so
    every writer that copes with a share it cannot reach copes with this too -
    when ``root`` is not a folder."""
    base = Path(root)
    if not base.is_dir():
        raise FileNotFoundError(2, "the mirror folder is not there", str(base))
    folder = base.joinpath(*names)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _clock(stamp: float | None) -> str:
    return _dt.datetime.fromtimestamp(stamp).strftime("%H:%M") if stamp else ""


def words(path: str | os.PathLike[str], *, last_read: _dt.datetime | str | None = None) -> str:
    """"the NAS is not answering since 10:12; last read at 10:02", or "" when it answers."""
    with _LOCK:
        held = _SHARES.get(share_of(path))
        if held is None or held.down_since is None:
            return ""
        since, last_good = held.down_since, held.last_good
    last = ""
    if isinstance(last_read, str) and last_read:
        try:
            last = _dt.datetime.fromisoformat(last_read.replace("Z", "+00:00")).astimezone().strftime("%H:%M")
        except ValueError:
            last = ""
    elif isinstance(last_read, _dt.datetime):
        last = last_read.astimezone().strftime("%H:%M")
    last = last or _clock(last_good)
    said = f"the NAS is not answering since {_clock(since)}"
    return f"{said}; last read at {last}" if last else f"{said}; not read since this program started"


def answering(path: str | os.PathLike[str]) -> bool:
    return not words(path)


def look(path: str | os.PathLike[str], what: Callable[[str], Any] | None = None, *,
         seconds: float | None = None, again: bool = False) -> Any:
    """``what(path)``, but never longer than ``seconds`` on a share, and never again for
    five minutes on a share that did not answer.

    ``again``: look now even inside those five minutes.  Only for the one
    background reader whose job is to notice the share is back - a viewer's local
    copy, which tries each minute - never for a screen, which must answer at once.
    """
    what = what or os.stat
    seconds = LOOK_SECONDS if seconds is None else seconds
    if not is_remote(path):
        return what(str(path))
    share = share_of(path)
    now_mono = time.monotonic()
    with _LOCK:
        held = _SHARES.setdefault(share, _Share())
        if not again and held.down_since is not None and now_mono - held.looked_at < REMEMBER_SECONDS:
            down = True
        else:
            down = False
            held.looked_at = now_mono
    if down:
        raise NasNotAnswering(words(path))

    box: dict[str, Any] = {}

    def run() -> None:
        try:
            box["value"] = what(str(path))
        except BaseException as exc:                    # noqa: BLE001 - handed back below
            box["error"] = exc

    worker = threading.Thread(target=run, name="nas-look", daemon=True)
    worker.start()
    worker.join(seconds)
    if worker.is_alive():
        _mark_down(share)
        raise NasNotAnswering(words(path))
    error = box.get("error")
    if isinstance(error, OSError) and getattr(error, "winerror", None) in NETWORK_ERRORS:
        _mark_down(share)
        raise NasNotAnswering(words(path)) from error
    _mark_up(share)
    if error is not None:
        raise error
    return box.get("value")


def _mark_down(share: str) -> None:
    with _LOCK:
        held = _SHARES.setdefault(share, _Share())
        if held.down_since is None:
            held.down_since = time.time()
        held.looked_at = time.monotonic()


def _mark_up(share: str) -> None:
    with _LOCK:
        held = _SHARES.setdefault(share, _Share())
        held.down_since = None
        held.last_good = time.time()


def exists(path: str | os.PathLike[str]) -> bool:
    """Whether the file is there; a share that does not answer raises NasNotAnswering."""
    try:
        look(path)
        return True
    except NasNotAnswering:
        raise
    except OSError:
        return False


def forget() -> None:
    """For tests: every share answering, nothing remembered."""
    with _LOCK:
        _SHARES.clear()


__all__ = ["look", "exists", "words", "answering", "share_of", "is_remote", "NasNotAnswering", "folder_under",
           "LOOK_SECONDS", "REMEMBER_SECONDS", "forget"]
