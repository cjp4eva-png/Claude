"""Per-item price history, derived from the recorder's prices snapshots.

The prices archive is the truth: one compressed file of ~28,000 rows every
five minutes.  Answering "what did this item do today" from it would mean
reading 288 whole files, which is exactly the slow-tab-on-open the scope spec
forbids (§7.7).  So the recorder folds every finished prices snapshot into a
small derived store, and the item screen reads that:

    state/market/series/<day>/<bucket>.jsonl(.gz)

An item lives in bucket ``id % BUCKETS``.  Each folded snapshot adds one line
per bucket holding only the items whose best buy, best sell, demand or supply
*changed* since the previous snapshot (about 4% of the market per five
minutes), and the first fold of each day writes every item as an anchor, so a
day can be read on its own.  A finished day is compressed when the next day
starts.

Everything here can be rebuilt from the archive at any time (``fold`` skips
what it has already folded), so nothing is lost if the store is deleted.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator

from gw2api.storage import write_json_atomically, replace_patiently

from .archive import iter_snapshot, open_text
from .manifest import parse_time

BUCKETS = 64
FOLDED_FILENAME = "folded.json"


@dataclass(frozen=True)
class Point:
    """The market for one item as one snapshot saw it."""

    at: _dt.datetime
    buy: int | None            # best buy order (what a seller gets before fees); None: no buy orders
    sell: int | None           # lowest listing; None: nothing listed
    demand: int
    supply: int


def _bucket(item_id: int) -> int:
    return int(item_id) % BUCKETS


def _day(stamp: _dt.datetime) -> str:
    return stamp.astimezone(_dt.timezone.utc).strftime("%Y-%m-%d")


class SeriesStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._last: dict[int, tuple[int | None, int | None, int, int]] = {}
        self._last_day: str | None = None
        self._folded: set[str] | None = None

    # ------------------------------------------------------------ folding --

    def folded(self) -> set[str]:
        if self._folded is None:
            path = self.root / FOLDED_FILENAME
            try:
                data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
                self._folded = set(str(n) for n in data.get("snapshots", []))
            except (OSError, json.JSONDecodeError):
                self._folded = set()
        return self._folded

    def _save_folded(self) -> None:
        write_json_atomically(self.root / FOLDED_FILENAME, {"snapshots": sorted(self.folded())})

    def fold(self, prices_dir: str | Path, *, limit: int | None = None) -> list[Path]:
        """Fold every complete prices snapshot not yet folded, oldest first.  Returns what was folded."""
        prices_dir = Path(prices_dir)
        if not prices_dir.is_dir():
            return []
        done = self.folded()
        candidates = sorted(p for p in prices_dir.rglob("*.jsonl*") if p.is_file() and not p.name.endswith(".part")
                            and not p.name.endswith(".tmp") and p.name not in done)
        folded: list[Path] = []
        for path in candidates[: limit] if limit else candidates:
            if self._fold_one(path):
                folded.append(path)
            done.add(path.name)
        if folded or candidates:
            self._save_folded()
        if folded:
            self._compress_older_than(self._last_day)
        return folded

    def _compress_older_than(self, day: str | None) -> None:
        """Finished days still lying about uncompressed (a restart on a new day skips
        the in-line compression) are packed now."""
        for older in self.days():
            if day is not None and older < day and any((self.root / older).glob("*.jsonl")):
                self._compress_day(older)

    def _fold_one(self, path: Path) -> bool:
        header, rows, trailer = iter_snapshot(path)
        stamp = parse_time(header.get("started_at"))
        if stamp is None:
            return False
        day = _day(stamp)
        anchor = day != self._last_day or not self._last
        changed: dict[int, dict[int, list[int | None]]] = {}
        seen: dict[int, tuple[int | None, int | None, int, int]] = {}
        for row in rows:
            try:
                item_id = int(row["id"])
            except (KeyError, TypeError, ValueError):
                continue
            buys, sells = row.get("buys") or {}, row.get("sells") or {}
            demand, supply = int(buys.get("quantity") or 0), int(sells.get("quantity") or 0)
            now = (int(buys["unit_price"]) if demand else None, int(sells["unit_price"]) if supply else None, demand, supply)
            seen[item_id] = now
            if anchor or self._last.get(item_id) != now:
                changed.setdefault(_bucket(item_id), {})[item_id] = list(now)
        if not trailer.get("complete", False):
            return False
        if self._last_day is not None and day != self._last_day:
            self._compress_day(self._last_day)
        self._last = seen
        self._last_day = day
        for bucket, items in changed.items():
            target = self.root / day / f"{bucket}.jsonl"
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"t": stamp.isoformat(), "anchor": anchor, "i": {str(k): v for k, v in items.items()}},
                                        separators=(",", ":")) + "\n")
        return True

    def _compress_day(self, day: str) -> None:
        folder = self.root / day
        if not folder.is_dir():
            return
        for plain in folder.glob("*.jsonl"):
            packed = plain.with_suffix(".jsonl.gz")
            tmp = packed.with_name(packed.name + ".tmp")
            try:
                with plain.open("rb") as src, gzip.open(tmp, "wb", compresslevel=6) as dst:
                    for block in iter(lambda: src.read(1024 * 1024), b""):
                        dst.write(block)
                replace_patiently(tmp, packed)
                plain.unlink()
            except OSError:
                tmp.unlink(missing_ok=True)

    # ------------------------------------------------------------ reading --

    def days(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.name for p in self.root.iterdir() if p.is_dir() and len(p.name) == 10)

    def _bucket_files(self, day: str, bucket: int) -> list[Path]:
        folder = self.root / day
        return [p for p in (folder / f"{bucket}.jsonl", folder / f"{bucket}.jsonl.gz") if p.is_file()]

    def _lines(self, day: str, bucket: int) -> Iterator[dict[str, Any]]:
        for path in self._bucket_files(day, bucket):
            try:
                with open_text(path) as handle:
                    for line in handle:
                        line = line.strip()
                        if line:
                            try:
                                yield json.loads(line)
                            except json.JSONDecodeError:
                                continue
            except (OSError, EOFError):
                continue

    def read(self, item_id: int, since: _dt.datetime | None = None) -> list[Point]:
        """Every snapshot in which ``item_id`` changed (plus the daily anchors), oldest
        first; between two points nothing changed.  With ``since``, the last point
        before the window is kept as the value in force when the window opens."""
        item_id = int(item_id)
        key = str(item_id)
        bucket = _bucket(item_id)
        days = self.days()
        if since is not None:
            first = _day(since)
            earlier = [d for d in days if d < first]
            days = ([earlier[-1]] if earlier else []) + [d for d in days if d >= first]
        points: list[Point] = []
        for day in days:
            for line in self._lines(day, bucket):
                at = parse_time(line.get("t"))
                if at is None:
                    continue
                values = (line.get("i") or {}).get(key)
                if values is None:
                    continue
                points.append(Point(at, values[0], values[1], int(values[2] or 0), int(values[3] or 0)))
        if since is not None:
            before = [p for p in points if p.at < since]
            points = ([before[-1]] if before else []) + [p for p in points if p.at >= since]
        return points

    def points_in(self, bucket: int, since: _dt.datetime) -> dict[int, list[Point]]:
        """Every item in one bucket, with its points from ``since``, oldest first.

        One pass over the bucket's files for all of its items at once.  Asking
        item by item would re-read the same file 400 times, which is what made
        "what moved today" a question nobody could afford to ask.

        The last point before the window is kept for each item, because between
        two points nothing changed: it is the value in force when the window
        opens, and a fall is only a fall against something.
        """
        first = _day(since)
        days = self.days()
        earlier = [d for d in days if d < first]
        wanted = ([earlier[-1]] if earlier else []) + [d for d in days if d >= first]
        found: dict[int, list[Point]] = {}
        for day in wanted:
            for line in self._lines(day, bucket):
                at = parse_time(line.get("t"))
                if at is None:
                    continue
                for key, values in (line.get("i") or {}).items():
                    try:
                        item_id = int(key)
                    except (TypeError, ValueError):
                        continue
                    found.setdefault(item_id, []).append(
                        Point(at, values[0], values[1], int(values[2] or 0), int(values[3] or 0)))
        out: dict[int, list[Point]] = {}
        for item_id, points in found.items():
            points.sort(key=lambda p: p.at)
            before = [p for p in points if p.at < since]
            out[item_id] = ([before[-1]] if before else []) + [p for p in points if p.at >= since]
        return out

    def usage(self) -> dict[str, Any]:
        total = 0
        files = 0
        for path in self.root.rglob("*.jsonl*") if self.root.is_dir() else ():
            if path.is_file():
                total += path.stat().st_size
                files += 1
        return {"bytes": total, "files": files, "days": len(self.days())}


# ----------------------------------------------------------------- summaries --

@dataclass(frozen=True)
class Range:
    label: str
    points: int
    first_sell: int | None
    last_sell: int | None
    low_sell: int | None
    high_sell: int | None
    first_buy: int | None
    last_buy: int | None
    low_buy: int | None
    high_buy: int | None
    source: str

    @property
    def empty(self) -> bool:
        return self.points == 0


def summarise(points: Iterable[Point], label: str, source: str) -> Range:
    pts = list(points)
    sells = [p.sell for p in pts if p.sell is not None]
    buys = [p.buy for p in pts if p.buy is not None]
    return Range(label, len(pts),
                 sells[0] if sells else None, sells[-1] if sells else None,
                 min(sells) if sells else None, max(sells) if sells else None,
                 buys[0] if buys else None, buys[-1] if buys else None,
                 min(buys) if buys else None, max(buys) if buys else None, source)


WINDOWS: tuple[tuple[str, _dt.timedelta], ...] = (
    ("1 h", _dt.timedelta(hours=1)), ("6 h", _dt.timedelta(hours=6)), ("24 h", _dt.timedelta(days=1)),
    ("7 d", _dt.timedelta(days=7)), ("30 d", _dt.timedelta(days=30)), ("1 y", _dt.timedelta(days=365)),
)


def local_ranges(store: SeriesStore, item_id: int, now: _dt.datetime) -> list[Range]:
    """The recorder's own history (five-minute snapshots) over each window it can cover."""
    days = store.days()
    if not days:
        return []
    points = store.read(item_id)
    if not points:
        return []
    out = []
    for label, span in WINDOWS:
        since = now - span
        window = [p for p in points if p.at >= since]
        opening = [p for p in points if p.at < since]
        if opening:
            window = [opening[-1]] + window
        if not window:
            continue
        out.append(summarise(window, label, "recorder"))
        if points[0].at >= since:
            break                 # the recorder has not been running longer than this window
    return out


def gw2app_ranges(reference_dir: str | Path, item_id: int, now: _dt.datetime) -> list[Range]:
    """gw2.app's daily history (third-party-derived, never merged with our own) as ranges."""
    path = Path(reference_dir) / "gw2app" / "prices" / f"{int(item_id)}.json.gz"
    if not path.is_file():
        return []
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, EOFError, json.JSONDecodeError):
        return []
    columns = document.get("columns") or {}
    dates, buys, sells = columns.get("date") or [], columns.get("buy_price") or [], columns.get("sell_price") or []
    points = []
    for index, raw in enumerate(dates):
        try:
            at = _dt.datetime.fromtimestamp(int(raw), tz=_dt.timezone.utc)
        except (TypeError, ValueError, OverflowError):
            continue
        buy = buys[index] if index < len(buys) else None
        sell = sells[index] if index < len(sells) else None
        points.append(Point(at, int(buy) if buy else None, int(sell) if sell else None, 0, 0))
    if not points:
        return []
    out = []
    for label, span in (("30 d", _dt.timedelta(days=30)), ("1 y", _dt.timedelta(days=365))):
        window = [p for p in points if p.at >= now - span]
        if window:
            out.append(summarise(window, label, "gw2.app daily"))
    out.append(summarise(points, f"all time (since {points[0].at:%Y-%m-%d})", "gw2.app daily"))
    return out


__all__ = ["SeriesStore", "Point", "Range", "summarise", "local_ranges", "gw2app_ranges", "BUCKETS", "WINDOWS"]
