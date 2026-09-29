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
"""

from __future__ import annotations

import collections
import datetime as _dt
import json
import os
import struct
import zipfile
from pathlib import Path
from typing import Any, Callable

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


__all__ = ["read_log", "import_logs", "already_imported", "LOG_GLOB"]
