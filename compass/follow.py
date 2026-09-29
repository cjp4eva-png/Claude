"""Following a file that only grows: its new whole lines, as they are written.

Block 31, section 4 (THE list item 168).  On 27 September at 15:04:03 the map fill
(block 26's ``drops fill-maps``) wrote DEDICATED-PC's drop record anew, 95,948 bytes
larger, while his window followed it.  The window took a SMALLER file for a new one
but read a larger one on from where it had stopped - so the rewritten file's last
96 KB, lines of 26 September 19:52-19:55, were read as new: 430 rows showed on
today's Drops tab and 525 lines went into the alert log again.  The record itself was
right.  The same size-only rule lived in four more places.

One rule now, for every follower of an append-only file:

- A REPLACED file is noticed by what it is, never by its size alone: its identity on
  its volume (a file written anew and put in its place is another file), its first
  line, and the last line read still standing where it was read.
- None of a replaced file's old lines is taken as new.  The last line already read
  is found in the new file by what names it (a record line's own id, else the line
  itself); only the lines after it are new.  When it is not there, nothing in the
  file can be matched to what was read, so none of it is taken: the follower goes
  on from its end, and says so.
- A line truly appended is read at once, replaced file or not.

Nothing here writes; it reads and says where it stands (``Place``).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

#: How much of a file's start is its "first line" for telling one file from another.
HEAD_BYTES = 4096
#: How far back from a file's end its last whole line is looked for.
TAIL_BYTES = 256 * 1024


def line_key(raw: bytes) -> bytes:
    """What names a line: a record line's own "id" (every line the owner's record files
    hold has one, and a rewrite that adds a field keeps it), else the line itself."""
    text = raw.rstrip(b"\r\n")
    try:
        row = json.loads(text)
    except ValueError:
        return text
    if isinstance(row, dict) and row.get("id") not in (None, ""):
        return b"id:" + str(row["id"]).encode("utf-8", "replace")
    return text


@dataclass(frozen=True)
class Place:
    """Where a follower stands in its file: how many of its bytes are held, the file's
    first line as it was then, the last whole line held, and the file's identity.  A
    byte-for-byte copy can hold part of a line after it (``cut``: a pass cut part-way,
    finished by the next one)."""

    where: int = 0
    head: bytes = b""
    last: bytes = b""
    ident: tuple = ()
    cut: bytes = b""


@dataclass
class Taken:
    """The new whole lines (each without its line end), and the bytes that add them to a
    copy (``data``: they finish a cut line first).  On a replaced file: how many of its
    lines were already held (not taken again), and whether the last line held was found
    in it."""

    lines: list[bytes] = field(default_factory=list)
    replaced: bool = False
    held: int = 0
    matched: bool = True
    data: bytes = b""


def _identity(stat: os.stat_result) -> tuple:
    return (stat.st_dev, stat.st_ino) if stat.st_ino else ()


def _head(handle) -> bytes:  # noqa: ANN001
    handle.seek(0)
    data = handle.read(HEAD_BYTES)
    cut = data.find(b"\n")
    return data[:cut + 1] if cut >= 0 else data


def _last_whole(handle, size: int) -> tuple[int, bytes]:  # noqa: ANN001
    """(the end of the file's last whole line, that line with its line end)."""
    # A little first: a copy on the NAS is looked at this way on every pass.
    for span in (4096, 65536, TAIL_BYTES):
        start = max(0, size - span)
        handle.seek(start)
        tail = handle.read(size - start)
        end = tail.rfind(b"\n")
        before = tail.rfind(b"\n", 0, end) if end >= 0 else -1
        if start == 0 or (end >= 0 and before >= 0):
            if end < 0:
                return 0, b""
            return start + end + 1, tail[before + 1:end + 1]
    handle.seek(0)                              # a line longer than the tail: the whole file
    return _whole_last(handle.read(size))


def _whole_last(data: bytes) -> tuple[int, bytes]:
    end = data.rfind(b"\n")
    if end < 0:
        return 0, b""
    return end + 1, data[data.rfind(b"\n", 0, end) + 1:end + 1]


def the_end(path: str | Path) -> Place:
    """Standing at the end of the file's last whole line: a follower that starts from now
    (a line still being written is read whole when it is)."""
    path = Path(path)
    try:
        stat = path.stat()
        with path.open("rb") as handle:
            where, last = _last_whole(handle, stat.st_size)
            return Place(where=where, head=_head(handle), last=last, ident=_identity(stat))
    except OSError:
        return Place()


def as_copied(target: str | Path) -> Place:
    """Where a byte-for-byte copy of a growing file stands: the copy's size, its first
    line, its last whole line and any part of a line after it.  The copy is what was
    taken of the source, so its lines are the source's lines already held."""
    target = Path(target)
    try:
        stat = target.stat()
        with target.open("rb") as handle:
            end, last = _last_whole(handle, stat.st_size)
            handle.seek(end)
            cut = handle.read(stat.st_size - end)
            return Place(where=stat.st_size, head=_head(handle), last=last, cut=cut)
    except OSError:
        return Place()


def follow(path: str | Path, place: Place, *, key: Callable[[bytes], bytes] = line_key,
           whole_when_replaced: bool = False) -> tuple[Place, Taken]:
    """The new whole lines of ``path`` since ``place``, and where the follower stands now.

    ``whole_when_replaced``: for a follower that keeps a summary rather than events (it is
    worked out again from the whole file): a replaced file's every line comes back, with
    ``replaced`` set, and the summary starts again from them."""
    path = Path(path)
    try:
        stat = path.stat()
        handle = path.open("rb")
    except OSError:
        return place, Taken()
    with handle:
        size = stat.st_size
        ident = _identity(stat)
        head = _head(handle)
        replaced = size < place.where
        if place.ident and ident and ident != place.ident:
            replaced = True
        if place.head and not head.startswith(place.head):
            replaced = True
        if not replaced and (place.last or place.cut):
            # The last line held, and any part of a line after it, still where they were.
            held = place.last + place.cut
            handle.seek(place.where - len(held))
            if handle.read(len(held)) != held:
                replaced = True
        if not replaced:
            if size <= place.where:
                return replace(place, head=head, ident=ident), Taken()
            handle.seek(place.where)
            chunk = handle.read(size - place.where)
            end = chunk.rfind(b"\n")
            if end < 0:
                return replace(place, head=head, ident=ident), Taken()
            data = chunk[:end + 1]
            lines = (place.cut + data[:-1]).split(b"\n")
            return (Place(where=place.where + end + 1, head=head, last=lines[-1] + b"\n", ident=ident),
                    Taken(lines=lines, data=data))
        handle.seek(0)
        whole = handle.read(size)
    end = whole.rfind(b"\n")
    lines = whole[:end].split(b"\n") if end >= 0 else []
    now = Place(where=end + 1 if end >= 0 else 0, head=head, last=(lines[-1] + b"\n") if lines else b"",
                ident=ident)
    if whole_when_replaced or not (place.last or place.cut):
        # A summary is worked out again from the whole; a follower that held nothing
        # takes everything.
        return now, Taken(lines=lines, replaced=True, held=0, matched=True, data=_as_data(lines, place.cut))
    held_key = key(place.last) if place.last else None
    for at in range(len(lines) - 1, -1, -1):
        if held_key is not None and key(lines[at]) == held_key:
            new = lines[at + 1:]
            return now, Taken(lines=new, replaced=True, held=at + 1, matched=True, data=_as_data(new, place.cut))
    return now, Taken(lines=[], replaced=True, held=len(lines), matched=False)


def _as_data(lines: list[bytes], cut: bytes) -> bytes:
    """The bytes that add these whole lines to a copy.  A copy that ends in part of a line
    has that part finished when the first new line is the rest of it, and ended where it
    is otherwise (a reader skips a line it cannot read; it never swallows the next)."""
    if not lines:
        return b""
    body = b"".join(line + b"\n" for line in lines)
    if not cut:
        return body
    if lines[0].startswith(cut):
        return body[len(cut):]
    return b"\n" + body


class Follower:
    """One file followed from now: ``read()`` gives its new whole lines each time."""

    def __init__(self, path: str | Path, *, key: Callable[[bytes], bytes] = line_key,
                 from_start: bool = False) -> None:
        self.path = Path(path)
        self.key = key
        self.place = Place() if from_start else the_end(self.path)

    def read(self) -> Taken:
        self.place, taken = follow(self.path, self.place, key=self.key)
        return taken


def replaced_words(what: str, taken: Taken) -> str:
    """The one line a follower writes when its file was replaced."""
    from .words import agreeing, counted

    if taken.matched:
        return (f"{what} was written again: {counted(taken.held, 'line')} already read "
                f"{agreeing(taken.held, 'was', 'were')} matched and not taken again; {len(taken.lines):,} new")
    return (f"{what} was written again and the last line read is not in it: none of its "
            f"{counted(taken.held, 'line')} taken; following it from its end")


__all__ = ["Follower", "Place", "Taken", "as_copied", "follow", "line_key", "replaced_words", "the_end"]
