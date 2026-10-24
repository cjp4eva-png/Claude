"""The karma record (block DR1, section 1): the karma add-on's lines, carried home.

The karma add-on (arcdps_karma.dll, its own repository C:\\Projects\\Karma-add-on, installed on
CHINO-DESKTOP on 27 September) writes one JSON line per event into ``<Documents>\\Guild Wars
2\\addons\\karma\\<local date>.jsonl`` on the PC he plays on: start, self, creature, state, fight,
tagged (his hits on one creature summed, with the killing blow), arclog (ArcDPS's own fight start
and end) and stop.  Lines are only ever added; the date is that PC's own, and the first thing after
midnight starts the next day's file (its README).

Its road home is the one his own track takes (block 16, section 6):

* the window on the PC he plays on follows each day file with the one follower rule
  (``compass.follow``) and appends its whole new lines, byte for byte, to
  ``peers/<MACHINE>/karma/<day>.jsonl`` on the NAS - in the same pass that sends the track, by
  the same prefix rule: what the NAS holds is a prefix of the add-on's file
  (``compass.local_copy``);
* the recorder's merge on DEDICATED-PC takes those lines into the master,
  ``state/karma/<day>.jsonl`` (``compass.peers``): every line as the add-on wrote it, marked
  with the PC and the time it was taken, as the drop record marks each of its lines with the PC
  that heard it;
* the mirror carries the master to every PC (``compass.published_parts``), and a viewer's copy
  keeps it (``compass.local_copy``).  The window on DEDICATED-PC and every viewer read the
  master, never the files under peers/.

A master line of the add-on::

    {"kind": "addon", "machine": "CHINO-DESKTOP", "taken_at": "2026-09-29T05:01:02.345678+00:00",
     "line": "{\\"t\\":\\"2026-09-27T21:41:58.674Z\\",...}"}

The add-on's line is kept whole, as the text it wrote - never parsed and written out again, which
could change how a number or an accented name is spelled - so its bytes come back exactly
(``raw_of``), and a line that is not JSON is kept like any other and counted, never guessed at.
What the master holds of one PC's day file is therefore always known from the master itself
(``taken_place``): the merge never takes a line twice, whatever its own notes say.

Section 3 adds the kills of ArcDPS's saved logs, imported once, as lines of kinds of their own in
the same record (``compass.karma.arcdps``).
"""

from __future__ import annotations

import collections
import json
import os
from pathlib import Path
from typing import Any, Iterator, Mapping

#: The record's own name (compass.records.DAY_KINDS) and its folder under the state directory.
KIND = "karma"
DIRNAME = "karma"
#: A master line holding one line the add-on wrote.
ADDON = "addon"
#: The add-on's folder under his Documents, as its README names it.
UNDER_DOCUMENTS = ("Guild Wars 2", "addons", "karma")
#: The add-on's day files, and the master's: ``2026-09-27.jsonl``.
DAY_GLOB = "????-??-??.jsonl"
#: The words the window's log says once when the add-on's folder is not there.
NOT_FOUND = "the karma add-on's folder was not found: {where}"

#: Every master line of the add-on carries every one of these (the contract's "every line whole").
ADDON_FIELDS: tuple[str, ...] = ("kind", "machine", "taken_at", "line")
#: The lines of ArcDPS's saved logs (section 3), kinds of their own in the same record: one line
#: per log read - its file name and size, the character who recorded it, how many kills it gave
#: and every creature's name in it - and one line per kill in it.
SAVED_LOG = "saved_log"
SAVED_KILL = "saved_log_kill"
SAVED_LOG_FIELDS: tuple[str, ...] = ("kind", "machine", "taken_at", "log", "log_size", "character", "kills",
                                     "names")
SAVED_KILL_FIELDS: tuple[str, ...] = ("kind", "machine", "taken_at", "log", "character", "t", "at", "species",
                                      "name", "agent")


def master_folder(state_dir: str | os.PathLike[str]) -> Path:
    """Where the master's day files are: ``state/karma``."""
    return Path(state_dir) / DIRNAME


def master_path(state_dir: str | os.PathLike[str], day: str) -> Path:
    """One day of the master: ``state/karma/2026-09-27.jsonl`` (``day`` with or without ".jsonl")."""
    name = str(day)
    return master_folder(state_dir) / (name if name.endswith(".jsonl") else f"{name}.jsonl")


def lock_of(state_dir: str | os.PathLike[str]) -> Path:
    """What the one lock of the whole master is taken on (``state/karma.lock``, beside the folder,
    so the mirror never carries it): the merge and the typed import never append at once."""
    return master_folder(state_dir)


def day_files(folder: str | os.PathLike[str] | None) -> list[Path]:
    """The day files in a folder, oldest first; none when the folder is not there."""
    if folder is None:
        return []
    folder = Path(folder)
    try:
        return sorted(path for path in folder.glob(DAY_GLOB) if path.is_file())
    except OSError:
        return []


# ---------------------------------------------------------------- the add-on's folder --

#: FOLDERID_Documents: the known folder the add-on asks Windows for (its karma.cpp).
_FOLDERID_DOCUMENTS = "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"


def documents_folder() -> Path | None:
    """His Documents folder, found the way the add-on finds it - Windows' own known folder, so a
    Documents moved to another drive or to OneDrive is found where it is.  None when Windows
    does not say."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class _Guid(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                        ("Data4", ctypes.c_ubyte * 8)]

        guid = _Guid()
        ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(_FOLDERID_DOCUMENTS), ctypes.byref(guid))
        found = ctypes.c_wchar_p()
        ctypes.oledll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(found))
        try:
            said = found.value
        finally:
            ctypes.windll.ole32.CoTaskMemFree(found)
        return Path(said) if said else None
    except (OSError, AttributeError, ValueError):
        return None


def addon_folder(settings: Any) -> tuple[Path | None, str]:
    """Where the karma add-on writes its day files on this PC, and where it was looked for.

    ``karma.addon_directory`` when the settings name it; otherwise found the way the add-on's
    README names it, ``Guild Wars 2\\addons\\karma`` under his Documents.  While the tests run
    (the one path guard, gw2api.settings.PATHS_ONLY_UNDER_ENV) a folder the settings do not name
    is never looked for: it would be his own."""
    named = str(getattr(getattr(settings, "karma", None), "addon_directory", "") or "")
    if named:
        return Path(named), named
    from gw2api.settings import PATHS_ONLY_UNDER_ENV

    if os.environ.get(PATHS_ONLY_UNDER_ENV):
        return None, ""
    documents = documents_folder()
    if documents is None:
        return None, "his Documents folder could not be found"
    found = documents.joinpath(*UNDER_DOCUMENTS)
    return found, str(found)


# ---------------------------------------------------------------- a line of the master --

def marked(raw: bytes, machine: str, taken_at: str) -> bytes:
    """One line the add-on wrote, as the master keeps it: whole, as its own text, with the PC it
    came from and the time it was taken - one line of the master, with its line end.  ``raw`` is
    the add-on's line without its line end.  A byte that is not UTF-8 is kept as it was
    (surrogateescape), so ``raw_of`` gives back exactly these bytes."""
    text = raw.decode("utf-8", "surrogateescape")
    row = {"kind": ADDON, "machine": str(machine or "").upper(), "taken_at": str(taken_at), "line": text}
    return (json.dumps(row) + "\n").encode("ascii")


def raw_of(row: Mapping[str, Any]) -> bytes:
    """The add-on's own bytes of one master line, exactly as it wrote them."""
    return str(row.get("line") or "").encode("utf-8", "surrogateescape")


def read_master(path: str | os.PathLike[str]) -> Iterator[dict[str, Any]]:
    """Every whole line of one master day file, oldest first.  A line that does not read (a write
    cut part-way, ended by the next append) is left out; nothing is guessed."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return
    for text in data.split(b"\n"):
        if not text.strip():
            continue
        try:
            row = json.loads(text)
        except ValueError:
            continue
        if isinstance(row, dict):
            yield row


def taken_place(path: str | os.PathLike[str], machine: str) -> Any:
    """Where taking stands for one PC's day file, read off the master itself (compass.follow's
    ``Place``): the add-on's lines of that PC the master holds, in the order they were taken -
    their bytes, the file's first line as its copy on the NAS starts, and the last line taken.
    The master is what was taken, so a line is never taken twice whatever merged.json says."""
    from ..follow import HEAD_BYTES, Place

    where, first, last = 0, None, b""
    wanted = str(machine or "").upper()
    for row in read_master(path):
        if row.get("kind") != ADDON or str(row.get("machine") or "").upper() != wanted:
            continue
        raw = raw_of(row)
        if first is None:
            first = raw
        where += len(raw) + 1
        last = raw + b"\n"
    if first is None:
        return Place()
    # compass.follow._head: the first line with its line end, or the first HEAD_BYTES of a longer one.
    head = first + b"\n" if len(first) < HEAD_BYTES else first[:HEAD_BYTES]
    return Place(where=where, head=head, last=last)


def append_to_master(state_dir: str | os.PathLike[str], day: str, data: bytes) -> Path:
    """Whole marked lines at the end of one master day file, under the master's one lock.  A cut
    last line (a stop part-way through a write) is ended first, so it never swallows the next."""
    from ..maps.own import append_bytes
    from ..records import FileLock

    path = master_path(state_dir, day)
    with FileLock(lock_of(state_dir)):
        append_bytes(path, data)
    return path


class Taker:
    """The recorder's side of the road: the new whole lines of one PC's karma day file on the NAS,
    taken into the master, marked.  Where taking stands is read off the master and kept in
    memory while the master's size is what this taker last saw."""

    def __init__(self, state_dir: str | os.PathLike[str]) -> None:
        self.state = Path(state_dir)
        self._places: dict[tuple[str, str], tuple[int, Any]] = {}

    def place(self, machine: str, name: str) -> Any:
        path = master_path(self.state, name)
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        kept = self._places.get((machine.upper(), name))
        if kept is not None and kept[0] == size:
            return kept[1]
        place = taken_place(path, machine)
        self._places[(machine.upper(), name)] = (size, place)
        return place

    def take(self, machine: str, name: str, lines: list[bytes], now: Any, taken_at: str) -> int:
        """``lines`` (whole, without their line ends) into the master day ``name``; ``now`` is where
        the follower stands after them."""
        if not lines:
            return 0
        data = b"".join(marked(raw, machine, taken_at) for raw in lines)
        path = append_to_master(self.state, name, data)
        try:
            size = path.stat().st_size
        except OSError:
            size = 0
        self._places[(machine.upper(), name)] = (size, now)
        return len(lines)


# ---------------------------------------------------------------- what check counts --

#: The fields every line of each kind carries, by kind (the contract's "every line whole").
FIELDS_OF: dict[str, tuple[str, ...]] = {ADDON: ADDON_FIELDS, SAVED_LOG: SAVED_LOG_FIELDS,
                                         SAVED_KILL: SAVED_KILL_FIELDS}


def copy_lines(path: str | os.PathLike[str]) -> collections.Counter | None:
    """The whole lines of one PC's karma day file on the NAS, as the merge reads them
    (compass.follow: every line up to the last line end, split at each line end, nothing
    stripped), counted by their bytes; None when the file is not there (a day the window
    tidied away a week after the recorder took it whole) or could not be read."""
    from .. import nas

    def read(p: str) -> bytes:
        return Path(p).read_bytes()

    try:
        data = nas.look(path, read, seconds=30)
    except OSError:
        return None
    end = data.rfind(b"\n")
    return collections.Counter(data[:end].split(b"\n") if end >= 0 else [])


def measure(state_dir: str | os.PathLike[str], published_dir: str | os.PathLike[str] | None = None) -> dict[str, int]:
    """What ``python -m compass check`` counts of the karma record (the contract karma-record):
    its lines, the add-on's among them, its day files, and two things that must hold of every
    line, each 1 while it does: every line is of a kind the record knows and carries that
    kind's fields; and no line of the add-on was taken twice.

    "Taken twice" is judged against what the PC sent (block 58, section 1): a line is taken
    twice only when the master holds it MORE often than that PC's copy on the NAS holds it
    (``peers/<MACHINE>/karma/<day>.jsonl`` under ``published_dir``, read as the merge reads
    it) - the add-on itself may write a line twice, and then the master rightly holds it
    twice.  Where that copy is gone (tidied away) or there is no mirror, the master alone
    judges by the time each line was taken (block 59, section 1): one merge pass stamps every
    line it takes with one moment (compass.peers, one ``self.now()`` a pass), so the same bytes
    from the same PC in the same day held twice with ONE taken_at came from the copy itself;
    they are taken twice only when their taken_at differ - two passes.  How many of the PCs'
    day files were judged each way is counted too.  An empty record holds both."""
    from ..publish import PEERS_DIRNAME

    lines = addon = 0
    whole = True
    against = alone = 0
    twice = False
    files = day_files(master_folder(state_dir))
    for path in files:
        seen: dict[str, collections.Counter] = {}
        moments: dict[tuple[str, bytes], set[str]] = {}
        for row in read_master(path):
            lines += 1
            kind = str(row.get("kind") or "")
            fields = FIELDS_OF.get(kind)
            whole = whole and fields is not None and all(name in row for name in fields)
            if kind == ADDON:
                addon += 1
                machine = str(row.get("machine") or "").upper()
                raw = raw_of(row)
                seen.setdefault(machine, collections.Counter())[raw] += 1
                moments.setdefault((machine, raw), set()).add(str(row.get("taken_at") or ""))
        for machine, held in seen.items():
            sent = (copy_lines(Path(published_dir) / PEERS_DIRNAME / machine / DIRNAME / path.name)
                    if published_dir else None)
            if sent is None:
                alone += 1
                twice = twice or any(count > 1 and len(moments[(machine, raw)]) > 1 for raw, count in held.items())
            else:
                against += 1
                # A line held once is never taken twice, whatever the copy holds now.
                twice = twice or any(count > max(1, sent.get(raw, 0)) for raw, count in held.items())
    said = {"lines": lines, "add-on lines": addon, "days": len(files),
            "every line whole": int(whole), "no line taken twice": int(not twice),
            "day files judged against their copy on the NAS": against,
            "day files judged by the master alone": alone}
    return said


def judged_words(counts: Mapping[str, Any]) -> str:
    """How check's karma-record line says a line taken twice was judged (block 58, section 1): against the PCs'
    copies on the NAS, and - where a copy is gone - by the master by taken_at (block 59, section 1), named."""
    from ..words import counted

    against = int(counts.get("day files judged against their copy on the NAS") or 0)
    alone = int(counts.get("day files judged by the master alone") or 0)
    if not against and not alone:
        return "no line of the add-on to judge"
    if not alone:
        return (f"a line taken twice judged against what the PC sent: {counted(against, 'day file')} against "
                f"{'its' if against == 1 else 'their'} copy on the NAS")
    words = (f"{counted(alone, 'day file')} judged by the master by taken_at, {'its' if alone == 1 else 'their'} copy "
             f"on the NAS gone (there the same line twice counts as taken twice only when taken at two different "
             f"moments)")
    if against:
        words = (f"{counted(against, 'day file')} judged against {'its' if against == 1 else 'their'} copy on the NAS, "
                 f"{words}")
    return words


__all__ = ["KIND", "DIRNAME", "ADDON", "ADDON_FIELDS", "SAVED_LOG", "SAVED_KILL", "SAVED_LOG_FIELDS",
           "SAVED_KILL_FIELDS", "FIELDS_OF", "UNDER_DOCUMENTS", "DAY_GLOB", "NOT_FOUND",
           "master_folder", "master_path", "lock_of", "day_files", "documents_folder", "addon_folder",
           "marked", "raw_of", "read_master", "taken_place", "append_to_master", "Taker", "copy_lines",
           "measure", "judged_words"]
