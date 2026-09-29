"""A past day's verdicts, kept beside the day (block 32, section 2; THE list item 175).

A search of every recorded day judged every past day again: 8 to 16 s a day on his data,
two thirds of it judging (``drops.classify_all``) and most of the rest reading what he held
(``drops.Holdings.over``) - 103 to 112 s for his 31 days on 28 September, and more with
every day recorded.  A past day is over: its rows do not change, and neither does what they
are judged by.  So its verdicts are kept on disk, one small file a day, and taken again
while everything the day was judged by is as it was:

* the day's rows themselves - read again every time (cheap) and compared field by field,
  their prices aside: a row of Compass's own record is priced with today's prices, and those
  are put on the rows fresh, never kept;
* every read of what he held and wore up to the day's settling, and every read of the
  ledger up to its own (``drops.judged_by``: names, sizes, write times) - a read taken
  after the day settled changes nothing of it, so it is not named (block 33, section 2);
* when the ledger was last asked, as far as the day can tell (after the day's end it is all
  the same to the day), and his fills up to the day's end;
* each market price the judging looked at (a thing bought alone in its message);
* the game data (the reference's fingerprint), Black Box's archive files, and Compass's own
  code.

Anything different and the day is judged whole again, as before, and its file written anew.
The file is derived, not a record kind: ``<state>/drops/judged/<day>.judged``, written by
whichever Compass window (or answering process) judged the day; removing the folder costs
one slow search.  Today is never kept here - it is the kept day (``keptday``).
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import operator
import os
import zlib
from collections.abc import Mapping
from dataclasses import fields
from pathlib import Path
from typing import Any, Iterator, Sequence

#: Where the kept verdicts are, under the state folder.
FOLDER = ("drops", "judged")
SUFFIX = ".judged"
#: The file's own shape: a file of another shape is judged again and written anew.
VERSION = 1

_CODE: list[str] = []


def folder_of(state_dir: str | Path) -> Path:
    return Path(state_dir).joinpath(*FOLDER)


def code_mark() -> str:
    """Compass's own code as one short name, worked out once: a kept verdict never outlives
    the code that judged it (an install judges each day again, once)."""
    if not _CODE:
        digest = hashlib.sha1()
        root = Path(__file__).resolve().parent
        for path in sorted(root.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            digest.update(path.relative_to(root).as_posix().encode("utf-8"))
            digest.update(path.read_bytes())
        _CODE.append(digest.hexdigest()[:16])
    return _CODE[0]


#: A row's prices: put on the rows fresh every time, never compared.
_PRICES = frozenset({"unit_price_copper", "price_basis", "sell_copper", "vendor_copper"})


def rows_mark(feed: Sequence[Any]) -> str:
    """The day's rows, every field but their prices, as one name."""
    if not feed:
        return hashlib.sha1(b"").hexdigest()
    names = [f.name for f in fields(feed[0]) if f.name not in _PRICES]
    values = operator.attrgetter(*names)
    said = json.dumps([values(event) for event in feed], separators=(",", ":"), default=str, ensure_ascii=False)
    return hashlib.sha1(said.encode("utf-8")).hexdigest()


def price_of(price: Any) -> list[int] | None:
    """What a market price is to a verdict: its best sell and buy."""
    if price is None:
        return None
    return [getattr(price, "sell_price", None), getattr(price, "buy_price", None)]


class Watched(Mapping):
    """The market prices, handed to the day's judging, noting each one it looks at."""

    def __init__(self, prices: Mapping[int, Any], seen: dict[int, Any]) -> None:
        self._prices, self._seen = prices, seen

    def __getitem__(self, key: Any) -> Any:
        value = self._prices[key]
        self._seen[int(key)] = price_of(value)
        return value

    def get(self, key: Any, default: Any = None) -> Any:
        value = self._prices.get(key, default)
        self._seen[int(key)] = price_of(value)
        return value

    def __iter__(self) -> Iterator[Any]:
        return iter(self._prices)

    def __len__(self) -> int:
        return len(self._prices)


def _values(verdict: Any) -> list[Any]:
    """A verdict as plain values, in its fields' order (JSON: nothing but data is read back)."""
    return [list(value) if isinstance(value, tuple) else value
            for value in (getattr(verdict, f.name) for f in fields(verdict))]


_MADE: list[Any] = []


def _verdict(values: Sequence[Any]) -> Any:
    """A verdict back from its plain values - its fields' number checked, its lists tuples again."""
    if not _MADE:
        from .drops import Verdict

        names = [f.name for f in fields(Verdict)]
        _MADE.extend([Verdict, len(names), [n for n, name in enumerate(names) if name == "folds"]])
    made, count, tuples = _MADE
    if len(values) != count:
        raise ValueError("a verdict of another shape")
    values = list(values)
    for n in tuples:
        values[n] = tuple(values[n])
    return made(*values)


class Keeper:
    """One past day's kept verdicts, for ``drops.read_day``: ``take`` them while everything
    the day was judged by is as it was, ``keep`` them when the day has been judged."""

    def __init__(self, folder: str | Path, day: str, marks: Mapping[str, Any],
                 prices: Mapping[int, Any] | None = None, *, now: Any = None) -> None:
        self.path = Path(folder) / f"{day}{SUFFIX}"
        self.marks = {**marks, "priced": bool(prices)}
        self.prices = prices or {}
        self.now = now
        #: Whether the verdicts were taken from the file.
        self.taken = False
        #: The market prices the judging looked at.
        self.seen: dict[int, Any] = {}
        #: ...and, when the verdicts were taken from the file, the ones it names (block 34, section 8).
        self.named: dict[str, Any] = {}
        self._keys: dict[int, str] = {}

    def key(self, feed: Sequence[Any]) -> str:
        found = self._keys.get(id(feed))
        if found is None:
            said = {**self.marks, "rows": rows_mark(feed), "version": VERSION}
            found = hashlib.sha1(json.dumps(said, sort_keys=True, default=str).encode("utf-8")).hexdigest()
            self._keys[id(feed)] = found
        return found

    def take(self, feed: Sequence[Any]) -> list[tuple[Any, bool]] | None:
        """The day's verdicts in the order of its rows, each with whether its thing arrived
        bound - or None, and the day is judged whole."""
        try:
            raw = self.path.read_bytes()
        except OSError:
            return None
        head, _, body = raw.partition(b"\n")
        try:
            said = json.loads(head.decode("utf-8"))
            if said.get("key") != self.key(feed) or said.get("rows") != len(feed):
                return None
            for item, was in (said.get("prices") or {}).items():
                if price_of(self.prices.get(int(item))) != was:
                    return None                      # a price it looked at has moved
            kept = json.loads(zlib.decompress(body).decode("utf-8"))
            verdicts, bound = [_verdict(values) for values in kept["verdicts"]], set(kept["bound"])
        except Exception:                            # noqa: BLE001 - a file that will not read is judged again
            return None
        if len(verdicts) != len(feed):
            return None
        self.taken = True
        self.named = dict(said.get("prices") or {})
        return [(verdict, n in bound) for n, verdict in enumerate(verdicts)]

    def looked_at(self) -> dict[str, Any]:
        """The market prices the day's verdicts rest on, by item: the ones the judging looked at, or the
        ones the kept file names (block 34, section 8: a day kept ready names them too)."""
        if self.taken:
            return dict(self.named)
        return {str(k): v for k, v in sorted(self.seen.items())}

    def watching(self, prices: Mapping[int, Any] | None) -> Mapping[int, Any] | None:
        """The prices to judge the day by, noting each one looked at."""
        return Watched(prices, self.seen) if prices else prices

    def keep(self, feed: Sequence[Any], judged: Sequence[tuple[Any, Any]]) -> None:
        """The day as just judged, kept: a row whose event came back other than it went in
        arrived bound (``drops.classify_all``)."""
        if len(judged) != len(feed):
            return
        bound = [n for n, ((event, _), row) in enumerate(zip(judged, feed)) if event is not row]
        head = {"key": self.key(feed), "rows": len(feed), "prices": {str(k): v for k, v in sorted(self.seen.items())},
                "judged_at": (self.now or _dt.datetime.now(_dt.timezone.utc)).isoformat(), "version": VERSION}
        said = {"verdicts": [_values(verdict) for _, verdict in judged], "bound": bound}
        body = zlib.compress(json.dumps(said, separators=(",", ":")).encode("utf-8"), 1)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            spare = self.path.with_name(f"{self.path.name}.{os.getpid()}.part")
            spare.write_bytes(json.dumps(head).encode("utf-8") + b"\n" + body)
            os.replace(spare, self.path)
        except OSError:
            pass                                     # not kept: the next search judges it again


__all__ = ["FOLDER", "Keeper", "Watched", "code_mark", "folder_of", "price_of", "rows_mark"]
