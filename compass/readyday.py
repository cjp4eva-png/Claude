"""A past day's rows, kept ready (block 34, section 8; THE list item 175, his words of 28 September: "It
bothers me just knowing about it now. So let's fix this.").

Block 32 kept each past day's verdicts on disk (``compass.judged``), so a search of every recorded day
stopped judging every day again.  The FIRST such search of a fresh window still read every past day: its
rows out of Black Box's archive and Compass's record, the reads it was judged by named again, every row
compared, every row made - 10.8 s for his 25 past days on 29 September, and more with every day recorded.

A past day is over.  So, beside its kept verdicts, the day is kept READY: every row's event and verdict,
one line each, and a small index - each row's name and kind, where its line starts, the day's counts.  A
search asks the index which rows it matches and reads only those lines; each is priced again from the
newest prices read - one read per search, never one per day - and made a row as ever
(``screens.drops.row_of``).  So the first search takes a few seconds however many days are recorded, and
the answer is the one a whole read would give, row for row.

The day is ready while everything it was judged by is as it was - the same marks the kept verdicts rest on
(Compass's code, the game data, Black Box's archive files, every read of what he held and of the ledger up
to the day's settling), the day's own lines of Compass's record, and each market price its judging looked
at - and read whole again (and kept ready anew) the moment one of them moves.  Derived, never a record: the
files live beside the kept verdicts, ``<state>/drops/judged/<day>.ready`` and ``.ready.lines``; removing
the folder costs one slow search.  Plain JSON: nothing but data is read back.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import fields, replace
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

#: The files' own shape: another shape is read whole again and kept anew.  2 since block 40 (section 1b): each
#: row's "it gave" names beside its name, for a search that matches them too.
VERSION = 2
INDEX = ".ready"
LINES = ".ready.lines"


def record_mark(lines: Iterable[bytes]) -> str:
    """The day's own lines of Compass's record, as one name: a line merged late moves it."""
    digest = hashlib.sha1()
    count = 0
    for raw in lines:
        digest.update(raw.rstrip(b"\r\n"))
        digest.update(b"\n")
        count += 1
    return f"{count}:{digest.hexdigest()}"


def key_of(marks: Mapping[str, Any], record: str) -> str:
    said = {"marks": dict(marks), "record": record, "version": VERSION}
    return hashlib.sha1(json.dumps(said, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _plain(value: Any) -> Any:
    return list(value) if isinstance(value, tuple) else value


def _event_values(event: Any) -> list[Any]:
    return [_plain(getattr(event, f.name)) for f in fields(event)]


def _verdict_values(verdict: Any) -> list[Any]:
    return [_plain(getattr(verdict, f.name)) for f in fields(verdict)]


_MADE: dict[str, Any] = {}


def _event(values: Sequence[Any]) -> Any:
    if "event" not in _MADE:
        from .blackbox import Event

        _MADE["event"] = (Event, len(fields(Event)))
    made, count = _MADE["event"]
    if len(values) != count:
        raise ValueError("an event of another shape")
    return made(*values)


def _verdict(values: Sequence[Any]) -> Any:
    from .judged import _verdict as made

    return made(values)


def repriced(event: Any, prices: Mapping[int, Any]) -> Any:
    """A row of Compass's own record priced again from the newest prices read (``droprecord.repriced``: the
    one pricing of a drop lives there); a row of Black Box's archive keeps Black Box's price."""
    from .droprecord import repriced as priced_again

    return priced_again(event, prices)


class Ready:
    """One past day kept ready: its index in memory, its lines read only where a search asks."""

    def __init__(self, path: Path, index: Mapping[str, Any]) -> None:
        self.path = path
        self.index = index
        self.names: list[str] = index["names"]
        #: The names each row's "it gave" words show, lower case ("" for a row that gave nothing).
        self.gave: list[str] = index["gave"]
        self.kinds: list[str] = index["kinds"]
        self.starts: list[int] = index["starts"]
        self.read: int = int(index["read"])
        self.folded: int = int(index["folded"])
        self.folds: set[str] = set(index["folds"])
        self.said: dict[str, Any] = dict(index["said"])
        #: The market prices its judging looked at, by item, as it was kept with them.
        self.looked: dict[str, Any] = dict(index.get("prices") or {})
        #: The rows read so far, by their place in the day: a window's later searches read them once.
        self._read: dict[int, tuple[Any, Any]] = {}

    def prices_hold(self, prices: Mapping[int, Any]) -> bool:
        """Whether every market price its judging looked at is as it was."""
        from .judged import price_of

        return all(price_of(prices.get(int(item))) == was for item, was in self.looked.items())

    def pairs(self, which: Any, search: str) -> list[tuple[Any, Any]]:
        """The (event, verdict) of each row the kind and the search keep, in the day's order; the prices
        are the day's as it was read (``repriced`` gives the newest).  A search finds a row by its name or by the
        names its "it gave" words show - the rule of the tab's own search (``screens.drops.found_by``)."""
        wanted = search.lower() if search else ""
        chosen = [n for n, (name, gave, kind) in enumerate(zip(self.names, self.gave, self.kinds))
                  if which(kind) and (not wanted or wanted in name or wanted in gave)]
        if not chosen:
            return []
        missing = [n for n in chosen if n not in self._read]
        if missing:
            with self.path.with_name(self.path.name + ".lines").open("rb") as lines:
                for n in missing:
                    lines.seek(self.starts[n])
                    values = json.loads(lines.readline().decode("utf-8"))
                    self._read[n] = (_event(values[0]), _verdict(values[1]))
        return [self._read[n] for n in chosen]


def folder_of(state_dir: str | Path) -> Path:
    from .judged import folder_of as judged_folder

    return judged_folder(state_dir)


def path_of(state_dir: str | Path, day: str, folder: str | Path | None = None) -> Path:
    """The day's index: beside the kept verdicts under the state folder, or in ``folder`` - the door's own,
    kept between its starts (block 43, section 4)."""
    return (Path(folder) if folder is not None else folder_of(state_dir)) / f"{day}{INDEX}"


def keep(state_dir: str | Path, day: str, key: str, pairs: Sequence[tuple[Any, Any]], said: Mapping[str, Any],
         prices: Mapping[str, Any], *, folder: str | Path | None = None) -> bool:
    """The day, kept ready: every row's event and verdict a line, and its index.  ``prices``: each market
    price its judging looked at (as the kept verdicts name them).  Written beside its place and put in it
    whole; a day that cannot be kept is simply read again next time."""
    from .drops import KIND_FOLDED, what_it_gave
    from .screens.drops import row_name

    path = path_of(state_dir, day, folder)
    lines_path = path.with_name(path.name + ".lines")
    names, gave, kinds, starts, folds = [], [], [], [], set()
    folded = 0
    body = bytearray()
    for event, verdict in pairs:
        folds.update(verdict.folds)
        if verdict.kind == KIND_FOLDED:
            folded += 1
            continue
        starts.append(len(body))
        names.append(row_name(event).lower())
        gave.append(what_it_gave(verdict.says).lower())
        kinds.append(verdict.kind)
        body += json.dumps([_event_values(event), _verdict_values(verdict)], separators=(",", ":"),
                           default=str).encode("utf-8") + b"\n"
    index = {"version": VERSION, "day": day, "key": key, "read": len(starts), "folded": folded,
             "folds": sorted(folds), "prices": dict(prices), "said": dict(said),
             "names": names, "gave": gave, "kinds": kinds, "starts": starts}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        spare = lines_path.with_name(f"{lines_path.name}.{os.getpid()}.part")
        spare.write_bytes(bytes(body))
        os.replace(spare, lines_path)
        spare = path.with_name(f"{path.name}.{os.getpid()}.part")
        spare.write_text(json.dumps(index, separators=(",", ":"), default=str), encoding="utf-8")
        os.replace(spare, path)
        return True
    except OSError:
        return False


def prices_moved(state_dir: str | Path, day: str, prices: Mapping[int, Any], *,
                 folder: str | Path | None = None) -> bool:
    """Whether the day is kept ready but a market price its judging looked at has moved since - so it is judged
    again (block 44, section 1(e): the door's health row says "judging 6 days again: a price moved").  False for a
    day kept by no one, or kept in another shape."""
    from .judged import price_of

    try:
        index = json.loads(path_of(state_dir, day, folder).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(index, dict) or index.get("version") != VERSION:
        return False
    return any(price_of(prices.get(int(item))) != was for item, was in (index.get("prices") or {}).items())


def take(state_dir: str | Path, day: str, key: str, prices: Mapping[int, Any], *,
         folder: str | Path | None = None) -> Ready | None:
    """The day kept ready, while it was kept under this key and no price its judging looked at has moved;
    else None, and the day is read as ever."""
    from .judged import price_of

    path = path_of(state_dir, day, folder)
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(index, dict) or index.get("version") != VERSION or index.get("key") != key:
        return None
    for item, was in (index.get("prices") or {}).items():
        if price_of(prices.get(int(item))) != was:
            return None                              # a price its judging looked at has moved
    if not path.with_name(path.name + ".lines").is_file():
        return None
    try:
        return Ready(path, index)
    except (KeyError, TypeError, ValueError):
        return None


__all__ = ["VERSION", "Ready", "keep", "take", "key_of", "record_mark", "repriced", "path_of", "folder_of",
           "prices_moved"]
