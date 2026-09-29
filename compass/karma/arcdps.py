"""ArcDPS's saved logs: the runs before the add-on, read once (block DR1, section 3).

Before 27 Sep 17:41 his kills are known only from ArcDPS's saved fight logs
(``Documents\\Guild Wars 2\\addons\\arcdps\\arcdps.cbtlogs`` on the PC he plays on, one ``.zevtc``
per fight), which hold only the creatures on his ArcDPS list.  ``python -m compass karma
import-arcdps <folder>`` reads every one under a folder and writes its kills into the karma record
as lines of kinds of their own (compass.karma.record: SAVED_LOG, SAVED_KILL), once: a log already
imported is skipped by its name and size.  It runs at the install, on his word.

The reader is the study tool's (tools/kr/kr.py read_log, and the picture's drlib._read_log_full,
which also names the character that recorded the log), copied here, never imported: a ``.zevtc``
is a zip of one EVTC file - a header, the agents (each with its kind, species and name), the
skills, then 64-byte events; the log's own player is the point-of-view agent (state change 13),
its start is state change 9 (the server's unix time at an event time), a death is state change 4,
and "his" creatures are the ones the log's own player hit (a direct hit, not a buff).  A kill is a
creature's death that the log's own player hit.

Section 6: ArcDPS saves a log only of a fight with a creature on its list, so every new species he
kills belongs on it - the saved logs are where the study learns the real names of species the
add-on knows only by number.  When the window on the PC he plays on sees the game gone, and never
before, it adds the species of the day's kills that are not on the list to ``arcdps.ini`` the way
the study tool's ``add`` does (tools/kr/kr.py cmd_add): the list is ``boss_encounter_ids2=`` in
base64, 12 bytes an entry (the species as an 8-byte little-endian number and a fixed 4-byte tail);
a backup with the time in its name, the newest two kept; the file read back and compared after the
write.  Never while the game runs: ArcDPS would write its own settings over the change when it
closed.

Block DR2, section 5: the new list is written beside the old one and put in its place first; only
when that worked is the backup made (of the list as it was), so a list this PC may not write leaves
no file behind, makes no backup and throws none away - it says so in ONE line for the life of the
window, "the ArcDPS list could not be written: <the error as Python gives it>", and is tried again
only when the window starts again.  The kills read at a game close are those of the add-on's files
named for today and yesterday, by the date at the close, whatever else lies in its folder.
"""

from __future__ import annotations

import base64
import collections
import datetime as _dt
import json
import os
import re
import struct
import threading
import zipfile
from pathlib import Path
from typing import Any, Callable, Iterable

from .record import SAVED_KILL, SAVED_LOG, append_to_master, day_files, master_folder, read_master

#: A saved log's own suffix.
LOG_GLOB = "*.zevtc"


def read_log(path: str | os.PathLike[str]) -> tuple[str | None, dict[int, tuple[str, int | None, str]], list[tuple]]:
    """(the character who recorded it, every agent - (kind, species, name) by address - and every
    death: (wall time, agent's (kind, species, name), whether the log's own player hit it, address)).
    Raises what a broken file raises: OSError, zipfile.BadZipFile, struct.error, IndexError."""
    with zipfile.ZipFile(path) as z:
        b = z.read(z.namelist()[0])
    p = 16
    (n,) = struct.unpack_from("<I", b, p)
    p += 4
    agents: dict[int, tuple[str, int | None, str]] = {}
    for _ in range(n):
        addr, prof, elite = struct.unpack_from("<QII", b, p)
        name = b[p + 28:p + 92].split(b"\0")[0].decode("utf-8", "replace")
        p += 96
        if elite == 0xFFFFFFFF:
            agents[addr] = ("gadget" if prof >> 16 == 0xFFFF else "npc", prof & 0xFFFF, name)
        else:
            agents[addr] = ("player", None, name)
    (ns,) = struct.unpack_from("<I", b, p)
    p += 4 + 68 * ns
    me = start = None
    mine: set[int] = set()
    deaths: list[tuple[int, int]] = []
    for off in range(p, len(b) - 63, 64):
        t, src, dst = struct.unpack_from("<QQQ", b, off)
        sc = b[off + 56]
        if sc == 13:                      # point of view: the player who recorded
            me = src
        elif sc == 9:                     # the log's start: the server's unix time at this event time
            start = (struct.unpack_from("<i", b, off + 24)[0], t)
        elif sc == 4:                     # a death
            deaths.append((t, src))
        elif sc == 0 and b[off + 51] == 0 and b[off + 52] == 0 and me is not None and src == me:
            mine.add(dst)
    who = agents.get(me, (None, None, None))[2] if me is not None else None
    out = [(start[0] + (t - start[1]) / 1000, agents.get(a, ("?", None, "?")), a in mine, a)
           for t, a in deaths] if start else []
    return who, agents, out


def _names_of(agents: dict[int, tuple[str, int | None, str]]) -> dict[int, str]:
    """Every creature's name in one log, by species: a real name over a placeholder ("ch27033-5399")."""
    names: dict[int, str] = {}
    for kind, sid, name in agents.values():
        if kind == "npc" and sid is not None:
            if sid not in names or (names[sid].startswith("ch") and not name.startswith("ch")):
                names[sid] = name
    return names


def _local_day(t: float) -> str:
    return _dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d")


def _day_of_the_name(name: str) -> str:
    """ArcDPS names a log by when it saved it, on his clock: "20260923-164512.zevtc" -> "2026-09-23"."""
    digits = name[:8]
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}" if len(digits) == 8 and digits.isdigit() else ""


def _utc(t: float) -> str:
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).isoformat(timespec="milliseconds")


def already_imported(state_dir: str | os.PathLike[str]) -> dict[str, int]:
    """The saved logs the karma record holds already, by name: their size when read."""
    found: dict[str, int] = {}
    for path in day_files(master_folder(state_dir)):
        for row in read_master(path):
            if row.get("kind") == SAVED_LOG:
                found[str(row.get("log") or "")] = int(row.get("log_size") or 0)
    return found


def import_logs(state_dir: str | os.PathLike[str], folder: str | os.PathLike[str], *, machine: str,
                now: Callable[[], _dt.datetime] | None = None,
                say: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Every saved log under ``folder`` not in the karma record yet, into it: one "saved_log" line
    per log read (its name, size, character, how many kills, and every creature's name in it) and
    one "saved_log_kill" line per kill, each in the day file of its own local day.  A log already
    in the record - the same name and size - is skipped; a log that cannot be read is counted and
    named, never guessed at.  Returns what it did."""
    from gw2api.clock import utc_now

    root = Path(folder)
    taken_at = (now or utc_now)().isoformat()
    held = already_imported(state_dir)
    logs = sorted(path for path in root.rglob(LOG_GLOB) if path.is_file())
    said: dict[str, Any] = {"found": len(logs), "read": 0, "skipped": 0, "unreadable": [], "kills": 0,
                            "by_character": collections.Counter(), "earliest": None, "latest": None}
    by_day: dict[str, list[bytes]] = collections.defaultdict(list)
    for path in logs:
        name = path.relative_to(root).as_posix()
        size = path.stat().st_size
        if held.get(name) == size:
            said["skipped"] += 1
            continue
        try:
            who, agents, deaths = read_log(path)
        except (OSError, zipfile.BadZipFile, struct.error, IndexError, KeyError) as exc:
            said["unreadable"].append(f"{name}: {exc}")
            continue
        kills = []
        if who and deaths:
            for w, (kind, sid, creature), mine, agent in deaths:
                if kind == "npc" and mine:
                    kills.append({"kind": SAVED_KILL, "machine": machine, "taken_at": taken_at, "log": name,
                                  "character": who, "t": w, "at": _utc(w), "species": int(sid or 0),
                                  "name": creature, "agent": int(agent)})
        first = min((w for w, *_ in deaths), default=None)
        day = _local_day(first) if first is not None else _day_of_the_name(path.name) or _local_day(path.stat().st_mtime)
        log_line = {"kind": SAVED_LOG, "machine": machine, "taken_at": taken_at, "log": name, "log_size": size,
                    "character": who or "", "kills": len(kills),
                    "names": {str(sid): n for sid, n in sorted(_names_of(agents).items())}}
        by_day[day].append((json.dumps(log_line) + "\n").encode("ascii"))
        for kill in kills:
            by_day[_local_day(kill["t"])].append((json.dumps(kill) + "\n").encode("ascii"))
            said["by_character"][kill["character"]] += 1
            said["earliest"] = kill["t"] if said["earliest"] is None else min(said["earliest"], kill["t"])
            said["latest"] = kill["t"] if said["latest"] is None else max(said["latest"], kill["t"])
        said["read"] += 1
        said["kills"] += len(kills)
        if say is not None and said["read"] % 50 == 0:
            say(f"  {said['read']:,} of {len(logs) - said['skipped']:,} logs read")
    for day, lines in sorted(by_day.items()):
        append_to_master(state_dir, day, b"".join(lines))
    said["days"] = sorted(by_day)
    return said


# ---------------------------------------------------------------- ArcDPS's creature list (section 6) --

#: The fixed tail of every entry of ``boss_encounter_ids2`` (the study tool's SUFFIX).
SUFFIX = bytes([0, 1, 0, 0])
#: Where the game usually sits: ArcDPS's settings file under it (the study tool's ARC_DIR).
USUAL_INI = Path(r"C:\Program Files\Guild Wars 2\addons\arcdps\arcdps.ini")
#: The game's own programs: while one of them runs, the list is never touched.
GAME_PROGRAMS = ("gw2-64.exe", "gw2.exe")
#: What a backup of the list is called: ``arcdps.ini.backup-2026-09-29-013000``.
BACKUP = "{name}.backup-{stamp}"
#: How many backups are kept, the newest.
BACKUPS_KEPT = 2
#: The window's log, in these words.
ADDED = "{count} added to the ArcDPS list: {names}"
HAS_EVERY = "the ArcDPS list already has every creature of today"
COULD_NOT_READ = "the ArcDPS list could not be read: {why}"
#: ...said once for the life of the window, which tries again only when it starts again (block DR2, 5).
COULD_NOT_WRITE = "the ArcDPS list could not be written: {why}"
#: The file the new list is written into before it is put in the list's place.
LANDING = ".compass-new"
WHILE_IT_RUNS = "the game is running, so the ArcDPS list was not touched"


class ListNotRead(ValueError):
    """The list could not be read - its line is not there, or not in the shape the list has."""


def ini_ids(raw: bytes) -> tuple[Any, list[int]]:
    """The list's line and the species on it, in its order (the study tool's ini_ids)."""
    found = re.search(rb"^boss_encounter_ids2=([^\r\n]*)", raw, re.M)
    if found is None:
        raise ListNotRead("it has no boss_encounter_ids2 line")
    try:
        value = base64.b64decode(found.group(1), validate=True)
    except ValueError as exc:
        raise ListNotRead(f"its boss_encounter_ids2 is not base64 ({exc})") from exc
    if len(value) % 12 or any(value[i + 8:i + 12] != SUFFIX for i in range(0, len(value), 12)):
        raise ListNotRead("its boss_encounter_ids2 is not in the list's shape (12 bytes an entry)")
    return found, [struct.unpack_from("<Q", value, i)[0] for i in range(0, len(value), 12)]


def with_added(raw: bytes, species: Iterable[int]) -> tuple[bytes, list[int]]:
    """The file with these species added at the end of the list (the ones not on it yet, in the
    order given), and which were added."""
    found, ids = ini_ids(raw)
    new = [int(s) for s in dict.fromkeys(species) if int(s) not in set(ids) and int(s) > 0]
    if not new:
        return raw, []
    value = base64.b64encode(base64.b64decode(found.group(1)) + b"".join(struct.pack("<Q", s) + SUFFIX for s in new))
    return raw[:found.start(1)] + value + raw[found.end(1):], new


def game_running() -> bool:
    """Whether one of the game's own programs runs on this PC, by the names Windows lists them under."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    class _Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    if snapshot in (None, wintypes.HANDLE(-1).value):
        raise OSError("the list of programs could not be read")
    try:
        entry = _Entry()
        entry.dwSize = ctypes.sizeof(_Entry)
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            if entry.szExeFile.lower() in GAME_PROGRAMS:
                return True
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        return False
    finally:
        kernel32.CloseHandle(snapshot)


def killed_today(folder: str | os.PathLike[str] | None, today: _dt.date | None = None) -> dict[int, str]:
    """Every species he killed in the add-on's day files of today and yesterday - the files named for
    those two dates (the add-on names a file by its PC's own date), whatever else lies in the folder
    (block DR2, section 5) - in the order he first killed it, with the add-on's name for it ("" for a
    placeholder).  ``today``: the date at the game's close, the clock's by default."""
    from .sources import is_placeholder

    if folder is None:
        return {}
    day = today or _dt.datetime.now().date()
    found: dict[int, str] = {}
    for date in (day - _dt.timedelta(days=1), day):
        path = Path(folder) / f"{date.isoformat()}.jsonl"
        if not path.is_file():
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        for raw in data.split(b"\n"):
            if b'"tagged"' not in raw or b'"killing_blow":true' not in raw.replace(b" ", b""):
                continue
            try:
                line = json.loads(raw)
            except ValueError:
                continue
            species = int(line.get("species") or 0) if isinstance(line, dict) else 0
            if line.get("kind") == "tagged" and line.get("killing_blow") and species > 0:
                name = str(line.get("name") or "")
                if species not in found or (not found[species] and not is_placeholder(name)):
                    found[species] = "" if is_placeholder(name) else name
    return found


def ini_path(settings: Any) -> Path | None:
    """ArcDPS's settings file on this PC: ``karma.arcdps_ini``, else the game's usual place - never,
    while the tests run (the one path guard), a file the settings do not name."""
    named = str(getattr(getattr(settings, "karma", None), "arcdps_ini", "") or "")
    if named:
        return Path(named)
    from gw2api.settings import PATHS_ONLY_UNDER_ENV

    return None if os.environ.get(PATHS_ONLY_UNDER_ENV) else USUAL_INI


def switched_on(settings: Any) -> bool:
    """``karma.add_new_creatures``; left empty: on where he plays (a PC that views), off on DEDICATED-PC."""
    said = getattr(getattr(settings, "karma", None), "add_new_creatures", None)
    if said is not None:
        return bool(said)
    from ..viewer import is_viewer

    return is_viewer(settings)


def add_to_the_list(ini: str | os.PathLike[str], killed: dict[int, str], *,
                    running: Callable[[], bool] = game_running,
                    now: Callable[[], _dt.datetime] | None = None) -> dict[str, Any]:
    """The species killed and not on ArcDPS's list, added to it - the study tool's add, on this PC:
    never while the game runs; a backup with the time in its name, the newest two kept; the file
    written beside and put in place, then read back and compared.  Returns what it did and the
    sentence for the log ("words")."""
    path = Path(ini)
    guard = os.environ.get("COMPASS_PATHS_ONLY_UNDER")
    if guard and not os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(os.path.abspath(guard))):
        raise PermissionError(f"an ArcDPS list outside {guard} is refused while the tests run: {path}")
    if running():
        return {"done": "running", "added": [], "words": WHILE_IT_RUNS}
    try:
        raw = path.read_bytes()
        updated, added = with_added(raw, killed)
    except (OSError, ListNotRead) as exc:
        return {"done": "unread", "added": [], "words": COULD_NOT_READ.format(why=exc)}
    if not added:
        return {"done": "nothing", "added": [], "words": HAS_EVERY}
    if running():                                        # it opened while the list was read
        return {"done": "running", "added": [], "words": WHILE_IT_RUNS}
    # The new list first, beside the old one, then put in its place (block DR2, section 5): a folder or
    # a list this PC may not write refuses here, before any backup is made or thrown away, and the
    # file written beside it goes again.
    landing = path.with_name(path.name + LANDING)
    try:
        landing.write_bytes(updated)
        os.replace(landing, path)
    except OSError as exc:
        try:
            landing.unlink(missing_ok=True)
        except OSError:
            pass
        return {"done": "unwritten", "added": [], "words": COULD_NOT_WRITE.format(why=exc)}
    # Written: now the backup of the list as it was, and only then the oldest one goes.
    stamp = (now or _dt.datetime.now)().strftime("%Y-%m-%d-%H%M%S")
    backup = path.with_name(BACKUP.format(name=path.name, stamp=stamp))
    backed = ""
    kept: list[Path] = []
    try:
        backup.write_bytes(raw)
        kept = sorted(path.parent.glob(BACKUP.format(name=path.name, stamp="*")), key=lambda b: b.name)
        for old in kept[:-BACKUPS_KEPT]:
            old.unlink()
    except OSError as exc:
        backed = f"; the backup of the list before could not be written: {exc}"
    back = path.read_bytes()
    if back != updated:
        return {"done": "differs", "added": added, "backup": str(backup),
                "words": f"the ArcDPS list read back differs from what was written; the list before is in {backup.name}"
                         + backed}
    names = ", ".join(killed.get(s) or f"species {s}" for s in added)
    count = f"{len(added)} creature{'s' if len(added) != 1 else ''}"
    return {"done": "added", "added": added, "backup": str(backup), "backups": [b.name for b in kept[-BACKUPS_KEPT:]],
            "words": ADDED.format(count=count, names=names) + backed}


_SAID_UNREAD: dict[str, str] = {}
#: The lists this window could not write, and why: never tried again while it runs (block DR2, 5).
_REFUSED: dict[str, str] = {}
_LIST_LOCK = threading.Lock()


def when_the_game_closed(settings: Any, *, log: Any, running: Callable[[], bool] = game_running) -> dict[str, Any] | None:
    """The window saw the game gone (its own rule: the game's block stopped, or its process went):
    the new creatures of today's and yesterday's kills onto ArcDPS's list, said in the log.  "Could not
    be read" is said once for each reason; "could not be written" once for the life of the window,
    which then leaves the list alone until it starts again.  Nothing when the switch is off, or no
    list or no add-on folder is found here."""
    from .record import addon_folder

    if not switched_on(settings):
        return None
    ini = ini_path(settings)
    folder, _ = addon_folder(settings)
    if ini is None or folder is None or not folder.is_dir():
        return None
    with _LIST_LOCK:
        if str(ini) in _REFUSED:
            return {"done": "unwritten before", "added": [], "words": _REFUSED[str(ini)]}
        try:
            said = add_to_the_list(ini, killed_today(folder), running=running)
        except OSError as exc:
            said = {"done": "unread", "added": [], "words": COULD_NOT_READ.format(why=exc)}
        if said["done"] == "unwritten":
            _REFUSED[str(ini)] = said["words"]
            log.warning("%s", said["words"])
            return said
        if said["done"] == "unread":
            if _SAID_UNREAD.get(str(ini)) != said["words"]:
                _SAID_UNREAD[str(ini)] = said["words"]
                log.warning("%s", said["words"])
            return said
        _SAID_UNREAD.pop(str(ini), None)
        if said["done"] == "differs":
            log.warning("%s", said["words"])
        else:
            log.info("%s", said["words"])
        return said


__all__ = ["read_log", "import_logs", "already_imported", "LOG_GLOB", "ini_ids", "with_added", "game_running",
           "killed_today", "ini_path", "switched_on", "add_to_the_list", "when_the_game_closed", "ListNotRead",
           "SUFFIX", "USUAL_INI", "ADDED", "HAS_EVERY", "COULD_NOT_READ", "COULD_NOT_WRITE", "WHILE_IT_RUNS",
           "BACKUPS_KEPT", "LANDING"]
