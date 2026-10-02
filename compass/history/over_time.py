"""The price of one item over time: ONE reading for every reader (block 41, section 4; THE list item 185).

    compass.history.price_over_time(item_id, series=..., history_root=..., since=..., until=..., now=...)

The Item tab's chart, the phone's averages and the CLI item screen all call this, and nothing else reads a price
over time.  It joins the two records Compass keeps of its own, by one rule:

* **the recorder's series wherever it reaches** - from its first point for the item (the recorder began on 10
  September 2026) to now, every two to five minutes: the finest grain there is;
* **the history store before that** (``compass.history``: GW2EI's eight weeks and DataWars2's days back to 12
  October 2012) - its MINUTE lines for a window of two days or less and its HOURLY lines for a window of ninety days
  or less, where they exist (GW2EI's, 28 July to 23 September 2026), and its DAILY lines for the rest.  On a day both
  sources hold, DataWars2's line - the one the store gives first (``reader.py``) - and GW2EI's alone on a day only
  it holds.  A daily line stands at its UTC day's midnight.

A PC that only views holds the store's daily part alone, read one item's file at a time from the NAS mirror
(``kinds=("daily",)`` and an ``opener``; block 41, section 5), and a window the hourly or minute figures would answer
on DEDICATED-PC says so in its covers words - as does a window whose file the NAS could not give now (``Unread``;
block 42, section 1(a)).

gw2.app's price pages are read by nothing (block 41, sections 3 and 4).  Every reading says which source answers
which part of the window and the period each really covers (``covers_words``), and a window with nothing in it says
so in place (``empty_words``), in compass/everywhere.py's sentences: never a blank, never a zero.

An average over a window (``mean``) is the mean over what the joined series really holds, weighted by time: each
figure counts for as long as it stood, until the next one - a daily figure for its day, a recorder point for its
minutes - so the dense recorder never outweighs the days before it.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import io
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from .reader import read

UTC = _dt.timezone.utc

#: A window this short or shorter is drawn from the store's minute lines where they exist...
MINUTE_UP_TO = _dt.timedelta(days=2)
#: ...and one this short or shorter from its hourly lines; anything longer from its daily lines.
HOURLY_UP_TO = _dt.timedelta(days=90)

#: How long one of the store's figures stands for: the figure whose own day, hour or minute holds the window's start is
#: the value in force when the window opens, as the recorder's last point before it is.
STANDS = {"daily": _dt.timedelta(days=1), "hourly": _dt.timedelta(hours=1), "minute": _dt.timedelta(minutes=1)}
#: The recorder's part of a window.
RECORDER = "recorder"
#: The store's two sources, by the names the reading says.
NAMES = {"datawars2": "DataWars2", "gw2ei": "GW2EI"}
#: Where one of the store's points comes from, as the chart's reading says it ("from your recorder" is the page's).
FROM_THE_STORE = "from the history store's {grain} figure ({source})"


class Unread(Exception):
    """The opener could not reach where the store's file lies - on a PC that only views, the NAS not answering or the
    mirror's folder not there (block 42, section 1(a)): not the same as an item the store holds no file of."""


@dataclass(frozen=True)
class Part:
    """One part of a window, one kind of figure: which source answers it and the period it really covers."""

    kind: str                       # "recorder" | "daily" | "hourly" | "minute"
    sources: tuple[str, ...]        # ("recorder",) or ("DataWars2",), ("GW2EI",), ("DataWars2", "GW2EI")
    first: _dt.datetime
    last: _dt.datetime
    points: int


@dataclass
class OverTime:
    """One item's price over one window: the recorder's points and the store's, each in time order."""

    item_id: int
    since: _dt.datetime | None
    until: _dt.datetime
    #: {"t", "buy", "sell", "wanted", "listed"}: the recorder's points, the value in force when the window opens first.
    recorder: list[dict[str, Any]] = field(default_factory=list)
    #: {"t", "buy", "sell", "wanted", "listed", "kind", "source", "from"}: the store's, before the recorder began.
    store: list[dict[str, Any]] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)
    #: For an empty window only: the first moment any record of Compass's holds a price of it (None: none does).
    first_known: _dt.datetime | None = None
    #: A sentence for a history file that cannot be read (compass.history.read).
    said: list[str] = field(default_factory=list)
    #: A window the store's hourly or minute figures would answer drawn by the day: this PC holds the daily part alone.
    daily_only: bool = False
    #: The store was asked and its file could not be read from where it lies (``Unread``): the history before the
    #: recorder's first day is on the NAS, not read now - said in the covers words, never left silent.
    unread: bool = False

    @property
    def points(self) -> list[dict[str, Any]]:
        """Both, in time order: the store's before the recorder's."""
        return sorted(self.store + self.recorder, key=lambda p: p["t"])

    @property
    def empty(self) -> bool:
        return not self.store and not self.recorder


def _moment(at: str) -> _dt.datetime | None:
    """The store's "at" as a moment: a day ("2026-07-28") at its UTC midnight, or an ISO moment with up to seven
    decimals ("2026-08-01T03:15:54.6709377Z")."""
    try:
        if len(at) == 10:
            return _dt.datetime.fromisoformat(at).replace(tzinfo=UTC)
        text = at.replace("Z", "+00:00")
        if "." in text:
            head, rest = text.split(".", 1)
            digits = "".join(c for c in rest if c.isdigit())
            text = f"{head}.{digits[:6].ljust(6, '0')}{rest[len(digits):] or '+00:00'}"
        moment = _dt.datetime.fromisoformat(text)
        return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    except ValueError:
        return None


def _whole(value: Any) -> int | None:
    try:
        return None if value is None else int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _store_point(line: dict[str, Any], kind: str) -> dict[str, Any] | None:
    at = _moment(str(line.get("at") or ""))
    if at is None:
        return None
    source = NAMES.get(str(line.get("source")), str(line.get("source")))
    return {"t": at, "buy": _whole(line.get("buy")) or None, "sell": _whole(line.get("sell")) or None,
            "wanted": _whole(line.get("buy_qty")) or 0, "listed": _whole(line.get("sell_qty")) or 0,
            "kind": kind, "source": source, "from": FROM_THE_STORE.format(grain=kind, source=source)}


def _one_a_day(lines: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The daily lines, one a day: DataWars2's where both sources hold the day (the store gives it first), GW2EI's
    alone where DataWars2 has none."""
    chosen: dict[str, dict[str, Any]] = {}
    for line in lines:
        day = str(line.get("at") or "")
        if day not in chosen or (chosen[day].get("source") != "datawars2" and line.get("source") == "datawars2"):
            chosen[day] = line
    return [chosen[day] for day in sorted(chosen)]


def _lines_of(raw: bytes, kind: str, item_id: int, said: list[str]) -> list[dict[str, Any]]:
    """A file of the store from its bytes (a PC that only views reads it from the NAS): the lines before any damage,
    and the reader's sentence for the rest."""
    lines: list[dict[str, Any]] = []
    try:
        with gzip.open(io.BytesIO(raw), "rt", encoding="utf-8") as handle:
            for text in handle:
                if text.strip():
                    lines.append(json.loads(text))
    except (OSError, EOFError, ValueError, UnicodeDecodeError):
        said.append(f"The history file {kind}/{int(item_id)} cannot be read: "
                    f"{'these are the lines before the damage' if lines else 'none of its lines can be read'}.")
    return lines


def _points(root: Path | None, item_id: int, kind: str, said: list[str],
            opener: Callable[[Path], bytes | None] | None = None,
            unread: list[str] | None = None) -> list[dict[str, Any]]:
    """One kind of the store's figures for the item, in order; none where the store holds no file of it - or where
    the opener could not reach it (``unread`` gains the kind)."""
    if root is None:
        return []
    path = root / kind / f"{int(item_id)}.jsonl.gz"
    if opener is not None:
        try:
            raw = opener(path)
        except Unread:
            if unread is not None:
                unread.append(kind)
            return []
        lines = _lines_of(raw, kind, item_id, said) if raw is not None else []
    elif path.is_file():
        lines = read(root, item_id, kind, said=said)
    else:
        return []
    if kind == "daily":
        lines = _one_a_day(lines)
    return [p for p in (_store_point(line, kind) for line in lines) if p is not None]


def price_over_time(item_id: int, *, series: Any, history_root: str | os.PathLike[str] | None,
                    since: _dt.datetime | None, until: _dt.datetime | None = None, now: _dt.datetime | None = None,
                    kinds: Sequence[str] = ("daily", "hourly", "minute"),
                    opener: Callable[[Path], bytes | None] | None = None) -> OverTime:
    """The price of ``item_id`` from ``since`` (None: from its first figure) to ``until`` (None: ``now``).

    ``series``: the recorder's (compass.series.SeriesStore); ``history_root``: the history store's folder, or None.
    ``kinds``: the store's kinds this PC holds; ``opener``: how a file of it is read, where not from this PC's disk
    (compass.viewer.history_for_reading)."""
    now = now or _dt.datetime.now(tz=UTC)
    until = until or now
    reading = OverTime(int(item_id), since, until)
    points = [p for p in series.read(int(item_id), since) if p.at <= until]
    reading.recorder = [{"t": p.at, "buy": p.buy, "sell": p.sell, "wanted": p.demand, "listed": p.supply}
                        for p in points]
    # Where the recorder answers from: a point before the window (the value in force when it opens) means it answers
    # the whole of it, and the store is not asked at all.
    reached = points[0].at if points else None
    root = Path(history_root) if history_root else None
    unread: list[str] = []
    if reached is None or since is None or reached > since:
        low, high = since, (reached if reached is not None else until)
        daily = _points(root, item_id, "daily", reading.said, opener, unread) if "daily" in kinds else []
        store = [p for p in daily if (low is None or p["t"] + STANDS["daily"] > low) and p["t"] < high]
        span = (until - since) if since is not None else None
        for kind, up_to in (("hourly", HOURLY_UP_TO), ("minute", MINUTE_UP_TO)):
            if span is None or span > up_to:
                continue
            if kind not in kinds:
                reading.daily_only = reading.daily_only or bool(store)
                continue
            finer = [p for p in _points(root, item_id, kind, reading.said, opener, unread)
                     if (low is None or p["t"] + STANDS[kind] > low) and p["t"] < high]
            if finer:
                # The coarser figures give way wherever the finer ones stand, the one whose own day holds the first
                # finer figure too.
                store = [p for p in store
                         if p["t"] + STANDS[p["kind"]] <= finer[0]["t"] or p["t"] > finer[-1]["t"]] + finer
        reading.store = sorted(store, key=lambda p: p["t"])
        if reading.empty:
            firsts = [daily[0]["t"]] if daily else []
            whole = series.read(int(item_id)) if since is not None else []
            if whole:
                firsts.append(whole[0].at)
            reading.first_known = min(firsts) if firsts else None
    reading.unread = bool(unread)
    reading.parts = _parts(reading)
    return reading


def _parts(reading: OverTime) -> list[Part]:
    parts: list[Part] = []
    run: list[dict[str, Any]] = []
    for point in reading.store:
        if run and run[-1]["kind"] != point["kind"]:
            parts.append(_part(run))
            run = []
        run.append(point)
    if run:
        parts.append(_part(run))
    if reading.recorder:
        # Every point drawn, the value in force when the window opens among them: an hour in which the price did not
        # move still has the one that stood through it.
        first = reading.recorder[0]["t"] if reading.since is None else max(reading.recorder[0]["t"], reading.since)
        parts.append(Part(RECORDER, (RECORDER,), first, reading.until, len(reading.recorder)))
    return parts


def _part(run: list[dict[str, Any]]) -> Part:
    sources = tuple(name for name in ("DataWars2", "GW2EI") if any(p["source"] == name for p in run))
    return Part(run[0]["kind"], sources, run[0]["t"], run[-1]["t"], len(run))


# ------------------------------------------------------------------ the words --

def _when(moment: _dt.datetime, kind: str) -> str:
    if kind == "daily":
        return f"{moment.day} {moment:%b %Y}"
    local = moment.astimezone()
    return f"{local.day} {local:%b %H:%M}"


def covers_words(reading: OverTime) -> str:
    """Which source answers which part of the window and the period each really covers, oldest first: "the history
    store: 336 daily figures (DataWars2), 3 Oct 2025 to 9 Sep 2026 · your recorder: 6,076 points, 10 Sep 06:19 to 2
    Oct 07:40"."""
    said = []
    for part in reading.parts:
        many = "" if part.points == 1 else "s"
        if part.kind == RECORDER:
            said.append(f"your recorder: {part.points:,} point{many}, "
                        f"{_when(part.first, part.kind)} to {_when(part.last, part.kind)}")
        else:
            said.append(f"the history store: {part.points:,} {part.kind} figure{many} ({' and '.join(part.sources)}), "
                        f"{_when(part.first, part.kind)} to {_when(part.last, part.kind)}")
    if reading.daily_only and reading.store:
        from ..everywhere import DAILY_ONLY_HERE

        said.append(DAILY_ONLY_HERE.format(first=_when(reading.store[0]["t"], "daily"),
                                           last=_when(reading.store[-1]["t"], "daily")))
    if reading.unread:
        said.append(unread_words(reading))
    return " · ".join(said)


def unread_words(reading: OverTime) -> str:
    """"the history before 10 Sep 2026 lies on the NAS and could not be read now" - the store was asked and its file
    could not be read (a PC that only views: the NAS not answering, or the mirror's folder not there), or "".

    The day is the recorder's first in the window, in the chart's own words; with no recorder point in it, the window's
    end - everything before it lies on the NAS (block 42, section 1(a))."""
    if not reading.unread:
        return ""
    from ..everywhere import NAS_HISTORY_UNREAD

    first = reading.recorder[0]["t"] if reading.recorder else reading.until
    return NAS_HISTORY_UNREAD.format(day=_when(first, "daily"))


def empty_words(reading: OverTime) -> str:
    """What a window with nothing in it says, in place (compass/everywhere.py's sentences) - nothing, where the store
    could not be read: the covers words say so, and "no prices" would claim what was never asked."""
    from ..everywhere import NO_PRICE_BEFORE, NO_PRICES_BETWEEN, NO_PRICES_YET

    if not reading.empty or reading.unread:
        return ""
    if reading.first_known is None:
        return NO_PRICES_YET
    if reading.until < reading.first_known:
        return NO_PRICE_BEFORE.format(day=f"{reading.first_known:%Y-%m-%d}")
    return NO_PRICES_BETWEEN.format(since=f"{reading.since:%Y-%m-%d}" if reading.since else "the beginning",
                                    until=f"{reading.until:%Y-%m-%d}")


def mean(reading: OverTime, key: str) -> float | None:
    """The time-weighted mean of ``key`` ("sell" or "buy") over the window: each figure counts for as long as it
    stood, until the next; a figure with no value (nothing listed) counts for nothing."""
    points = reading.points
    start = held_from(reading)
    if start is None:
        return None
    total = weight = 0.0
    for index, point in enumerate(points):
        begin = max(point["t"], start)
        end = min(points[index + 1]["t"] if index + 1 < len(points) else reading.until, reading.until)
        seconds = (end - begin).total_seconds()
        value = point.get(key)
        if seconds <= 0 or value is None:
            continue
        total += value * seconds
        weight += seconds
    return total / weight if weight else None


def held_from(reading: OverTime) -> _dt.datetime | None:
    """The first moment the joined series holds a figure for inside the window: the window's own start when a figure
    stood before it."""
    points = reading.points
    if not points:
        return None
    first = points[0]["t"]
    return max(first, reading.since) if reading.since is not None else first


__all__ = ["price_over_time", "OverTime", "Part", "Unread", "covers_words", "unread_words", "empty_words", "mean",
           "held_from", "MINUTE_UP_TO", "HOURLY_UP_TO", "FROM_THE_STORE", "STANDS"]
