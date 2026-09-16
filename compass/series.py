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

from gw2api.storage import replace_patiently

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
    def __init__(self, root: str | Path, *, log: Any = None, nas_prices_dir: str | Path | None = None) -> None:
        self.root = Path(root)
        self.log = log
        #: Where prices days older than seven days have moved (storage.nas_directory),
        #: for re-folding a cut line from a day that is no longer on this PC.
        self.nas_prices_dir = Path(nas_prices_dir) if nas_prices_dir else None
        self._last: dict[int, tuple[int | None, int | None, int, int]] = {}
        self._last_day: str | None = None
        self._folded: set[str] | None = None
        #: Snapshots found without their trailer, by name, with the size they had:
        #: said once, not folded, and looked at again only if the file changes.
        self._incomplete: dict[str, int] = {}
        #: The prices folder of the last fold, for re-folding a cut bucket line.
        self._prices_dir: Path | None = None

    def _say(self, message: str, *args: Any) -> None:
        if self.log is not None:
            self.log.warning(message, *args)

    # ------------------------------------------------------------ folding --

    def folded(self) -> set[str]:
        """The snapshots already in the series.

        A list that does not read is never an empty one: that would fold a week
        of snapshots again.  The newest whole copy is used; with none, every
        snapshot up to the newest one the series itself holds counts as folded.
        """
        if self._folded is None:
            from .wholefile import read_whole

            read = read_whole(self.root / FOLDED_FILENAME, what="the price series' list of folded snapshots",
                              log=self.log)
            data = read.data if isinstance(read.data, dict) else {}
            if read.broken and not read.usable:
                self._folded = self._folded_from_the_series()
            else:
                self._folded = set(str(n) for n in data.get("snapshots", []))
                self._incomplete = {str(k): int(v) for k, v in (data.get("incomplete") or {}).items()}
        return self._folded

    def owed_in(self, folder: str | Path) -> list[str]:
        """The whole snapshots in one prices day the series has not folded yet.

        A prices day moves to the NAS only when this is empty: the fold only ever
        reads the days on this PC, so a day that left with a snapshot unfolded
        would leave its points out of the series for good.
        """
        done = self.folded()
        return sorted(p.name for p in Path(folder).rglob("*.jsonl*")
                      if p.is_file() and not p.name.endswith((".part", ".tmp"))
                      and p.name not in done and p.name not in self._incomplete)

    def _folded_from_the_series(self) -> set[str]:
        """Every snapshot no newer than the newest point the series holds."""
        newest: _dt.datetime | None = None
        for day in self.days()[-1:]:
            for bucket in range(BUCKETS):
                for line in self._lines(day, bucket):
                    at = parse_time(line.get("t"))
                    if at is not None and (newest is None or at > newest):
                        newest = at
        if newest is None or self._prices_dir is None:
            return set()
        from .archive import snapshot_time

        return {p.name for p in self._prices_dir.rglob("*.jsonl*")
                if (snapshot_time(p) or newest) <= newest.replace(microsecond=0)}

    def _save_folded(self) -> None:
        from .wholefile import save_whole

        save_whole(self.root / FOLDED_FILENAME, {"snapshots": sorted(self.folded()),
                                                 "incomplete": dict(sorted(self._incomplete.items()))},
                   log=self.log)

    def fold(self, prices_dir: str | Path, *, limit: int | None = None) -> list[Path]:
        """Fold every whole prices snapshot not yet folded, oldest first.  Returns what was folded.

        A snapshot without its trailer is not folded and not marked folded: on 16
        September a cut one was added to folded.json without a point of it in the
        series and without a word.  It is said once, and left for a whole copy.
        """
        prices_dir = Path(prices_dir)
        if not prices_dir.is_dir():
            return []
        self._prices_dir = prices_dir
        done = self.folded()
        candidates = sorted(p for p in prices_dir.rglob("*.jsonl*") if p.is_file() and not p.name.endswith(".part")
                            and not p.name.endswith(".tmp") and p.name not in done)
        folded: list[Path] = []
        changed_list = False
        for path in candidates[: limit] if limit else candidates:
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if self._incomplete.get(path.name) == size:
                continue
            outcome = self._fold_one(path)
            if outcome == "incomplete":
                self._incomplete[path.name] = size
                changed_list = True
                self._say("price series: %s is incomplete (no trailer); it is not folded", path.name)
                continue
            if outcome == "folded":
                folded.append(path)
            self._incomplete.pop(path.name, None)
            done.add(path.name)
            changed_list = True
        if folded or changed_list:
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

    def _fold_one(self, path: Path) -> str:
        """"folded", "incomplete", or "skipped" for a snapshot with no start time."""
        header, rows, trailer = iter_snapshot(path)
        stamp = parse_time(header.get("started_at"))
        if stamp is None:
            return "skipped"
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
            return "incomplete"
        if self._last_day is not None and day != self._last_day:
            self._compress_day(self._last_day)
        self._last = seen
        self._last_day = day
        said = stamp.isoformat()
        for bucket, items in changed.items():
            target = self.root / day / f"{bucket}.jsonl"
            target.parent.mkdir(parents=True, exist_ok=True)
            # The line carries its snapshot's time, so the series itself records
            # what it last folded, in the same write: a fold killed before
            # folded.json was saved used to add 14:40:51 a second time.  Lines
            # are appended in time order, so a snapshot no newer than the last
            # line is already in the file - however many a killed fold wrote.
            last = parse_time(self._last_time(target))
            if last is not None and last >= stamp:
                continue
            with target.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"t": said, "anchor": anchor, "i": {str(k): v for k, v in items.items()}},
                                        separators=(",", ":")) + "\n")
        return "folded"

    #: How much of a bucket file's end is read to find its last line: an anchor
    #: line holds a sixty-fourth of the market, about 17 KB.
    TAIL_BYTES = 256 * 1024

    def _last_time(self, target: Path) -> str | None:
        """The snapshot time on a bucket file's last line, after mending a cut one.

        A line cut part-way - a write that never finished - is taken off before
        anything is appended, and its snapshot's points for that bucket are folded
        again from the raw snapshot it came from.  Appended onto instead, the cut
        line swallowed the next one: 13:53 and 13:55 were both lost.
        """
        if not target.is_file():
            return None
        try:
            with target.open("rb+") as handle:
                handle.seek(0, 2)
                size = handle.tell()
                start = max(0, size - self.TAIL_BYTES)
                handle.seek(start)
                tail = handle.read()
                if tail and not tail.endswith(b"\n"):
                    cut_at = tail.rfind(b"\n")
                    keep = start + cut_at + 1 if cut_at >= 0 else start
                    cut = tail[cut_at + 1:] if cut_at >= 0 else tail
                    handle.truncate(keep)
                    tail = tail[: cut_at + 1] if cut_at >= 0 else b""
                    self._refold_cut(target, cut)
                    with target.open("rb") as again:
                        again.seek(max(0, target.stat().st_size - self.TAIL_BYTES))
                        tail = again.read()
        except OSError:
            return None
        last = tail.rstrip(b"\n").rsplit(b"\n", 1)[-1]
        if not last:
            return None
        try:
            return str(json.loads(last).get("t") or "") or None
        except ValueError:
            return None

    def _refold_cut(self, target: Path, cut: bytes) -> None:
        """Put back one bucket's points from the snapshot whose line was cut."""
        import re

        found = re.search(rb'"t":"([^"]+)"', cut)
        at = parse_time(found.group(1).decode("ascii", "replace")) if found else None
        self._say("price series: a cut line at the end of %s/%s was taken off (%d bytes)",
                  target.parent.name, target.name, len(cut))
        if at is None or self._prices_dir is None:
            return
        from . import nas
        from .archive import read_snapshot, snapshot_time

        def near(listed: list[Path]) -> Path | None:
            # Named by the second the sweep started, which can be a second or two
            # before the header's own stamp.
            found = [path for path in listed
                     if not path.name.endswith((".part", ".tmp", ".moving")) and snapshot_time(path) is not None
                     and abs((snapshot_time(path) - at).total_seconds()) <= 3]
            return found[0] if found else None

        day = self._prices_dir / _day(at)
        where = "the archive"
        snapshot = near(sorted(day.glob("*.jsonl*")) if day.is_dir() else [])
        if snapshot is None and self.nas_prices_dir is not None:
            # A day more than seven days old has moved to the NAS: it is read there.
            moved = self.nas_prices_dir / _day(at)
            where = "the archive or on the NAS"
            try:
                snapshot = near(nas.look(moved, lambda p: sorted(Path(p).glob("*.jsonl*")) if Path(p).is_dir() else [],
                                         seconds=30))
            except nas.NasNotAnswering as exc:
                self._say("price series: the snapshot of %s is not on this PC and %s; those points stay lost",
                          at.isoformat(), exc)
                return
            except OSError:
                snapshot = None
            if snapshot is not None:
                where = "the NAS"
        if snapshot is None:
            self._say("price series: the snapshot of %s is not in %s; those points stay lost", at.isoformat(), where)
            return
        bucket = int(target.name.split(".")[0])
        if where == "the NAS":
            try:
                header, whole_rows, trailer = nas.look(snapshot, lambda p: read_snapshot(Path(p)), seconds=120)
            except OSError as exc:
                self._say("price series: the snapshot of %s on the NAS could not be read (%s); those points stay lost",
                          at.isoformat(), exc)
                return
            rows = iter(whole_rows)
        else:
            header, rows, trailer = iter_snapshot(snapshot)
        items: dict[str, list[int | None]] = {}
        for row in rows:
            try:
                item_id = int(row["id"])
            except (KeyError, TypeError, ValueError):
                continue
            if _bucket(item_id) != bucket:
                continue
            buys, sells = row.get("buys") or {}, row.get("sells") or {}
            demand, supply = int(buys.get("quantity") or 0), int(sells.get("quantity") or 0)
            items[str(item_id)] = [int(buys["unit_price"]) if demand else None,
                                   int(sells["unit_price"]) if supply else None, demand, supply]
        if not trailer.get("complete") or not items:
            return
        with target.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"t": at.isoformat(), "anchor": True, "i": items},
                                    separators=(",", ":")) + "\n")
        self._say("price series: %d point(s) of %s folded again into %s/%s from %s in %s", len(items),
                  at.isoformat(), target.parent.name, target.name, snapshot.name, where)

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
        seen: set[_dt.datetime] = set()
        for day in days:
            for line in self._lines(day, bucket):
                at = parse_time(line.get("t"))
                if at is None:
                    continue
                values = (line.get("i") or {}).get(key)
                if values is None:
                    continue
                if at in seen:
                    continue                    # the same snapshot twice is one point
                seen.add(at)
                points.append(Point(at, values[0], values[1], int(values[2] or 0), int(values[3] or 0)))
        # A cut line folded again is appended after the lines that follow it.
        points.sort(key=lambda p: p.at)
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
            points = [p for i, p in enumerate(points) if i == 0 or points[i - 1].at != p.at]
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
