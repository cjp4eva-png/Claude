"""What really left each side of every item's book, counted level by level from
the recorder's hourly full books (block 15, section 2; list item 98).

The old count read only the TOTAL listed and wanted quantities of the 5-minute
price points: a fall in the total wanted while the highest buy order stayed was
"orders filled", a fall in the total listed while the lowest listing stayed was
"sold".  So an order cancelled, or a listing pulled, anywhere below the top
counted as a trade - Permanent Bank Access Contract "1,395 buy orders filled" in
a week, at about 4,500 gold each.

THE RULE (the owner's, 22 September; the design session's script is the
reference).  Between two consecutive full books of one item, on the sell side
sorted lowest first: units gone from the lowest level are SOLD; if that whole
level is gone, the next level is walked the same way; units gone from a level
below one that is still there (the walk has stopped) are WITHDRAWN, not sold.
The buy side the same shape from the highest buy order: FILLED and CANCELLED.  A
level that grew hides sales behind new listings and counts nothing.  An item
missing from either book, or a side empty in either, is no evidence for that
side.  Sides are compared by price level, never by the total.

THE FOLD, a record kind of its own, written by the recorder: after every hourly
full-book sweep lands, the new book is compared with the one before it, item by
item, and one point per item that moved goes into the series store - the same
store, bucketed and read one pass per bucket like the price points:

    state/market/series/<day of the later book>/<bucket>.moves.jsonl(.gz)

with the pair's two stamps and the four counts.  At the recorder's first start
with this code it folds every pair of full books still on this PC (about seven
days, 166 pairs), oldest first, in the background; the health line says how far
it is, and every window that counts movement says so in place until it is done.
The points travel to the other PC the way the series store's files travel: the
recorder's "series" publish part, every five minutes, and the viewer's copy.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Sequence

from .archive import iter_snapshot, open_text, snapshot_time
from .manifest import parse_time
from .series import BUCKETS, _bucket, _day

#: The fold's files, beside the price points in the same day folder.
MOVES_SUFFIX = ".moves.jsonl"
#: The list of books folded, beside the price points' own list.
FOLDED_FILENAME = "moves-folded.json"

#: What a window that counts movement says while the fold is not there to count
#: from (block 15, section 2a and 2c).  Never a blank, never a zero.
COUNTING = "counting the week's books, {done:,} of {of:,} done"
COUNTING_NOTHING_YET = "counting the week's books: nothing has arrived from the recorder yet"
#: ...and the recorder's own health line while it backfills.
FOLDING = "folding the week's books: {done:,} of {of:,}"


@dataclass(frozen=True)
class Moved:
    """What really left each side of one item's book between two full books."""

    sold: int = 0
    filled: int = 0
    withdrawn: int = 0
    cancelled: int = 0

    @property
    def any(self) -> bool:
        return bool(self.sold or self.filled or self.withdrawn or self.cancelled)

    def plus(self, other: "Moved") -> "Moved":
        return Moved(self.sold + other.sold, self.filled + other.filled,
                     self.withdrawn + other.withdrawn, self.cancelled + other.cancelled)


Level = tuple[int, int]


def levels(raw: Any, *, best_first: bool, cut: int | None = None) -> list[Level]:
    """One side of a book as ``(price, quantity)`` levels, best price first: the
    sell side lowest first, the buy side highest first.  ``cut`` keeps only the
    best so many levels: since block 18 the fold cuts both books of a pair to
    market.book_levels, the levels the recorder keeps."""
    out: list[Level] = []
    for tier in raw or ():
        try:
            price = tier.get("unit_price")
            if price is None:
                continue
            out.append((int(price), int(tier.get("quantity") or 0)))
        except (AttributeError, TypeError, ValueError):
            continue
    out.sort(key=(lambda level: -level[0]) if best_first else (lambda level: level[0]))
    return out[:cut] if cut else out


def fold_side(before: Sequence[Level], after: Sequence[Level]) -> tuple[int, int]:
    """``(taken, pulled)`` for one side: the units gone from the best levels,
    walked down while whole levels vanish, and the units gone from levels below
    one that is still there.  Both sides best price first.

    A level that grew counts nothing.  Either side empty is no evidence.
    """
    if not before or not after:
        return 0, 0
    now: dict[int, int] = {}
    for price, quantity in after:
        now[price] = now.get(price, 0) + quantity
    taken = pulled = 0
    walking = True
    for price, quantity in before:
        left = now.get(price, 0)
        if walking:
            if left == 0:
                taken += quantity                # the whole level went: keep walking
                continue
            if left < quantity:
                taken += quantity - left         # part of the level went: the walk stops here
            walking = False
            continue
        if left < quantity:
            pulled += quantity - left            # gone below a level still there: pulled, not traded
    return taken, pulled


def fold_item(before_sells: Sequence[Level], before_buys: Sequence[Level],
              after_sells: Sequence[Level], after_buys: Sequence[Level]) -> Moved:
    sold, withdrawn = fold_side(before_sells, after_sells)
    filled, cancelled = fold_side(before_buys, after_buys)
    return Moved(sold=sold, filled=filled, withdrawn=withdrawn, cancelled=cancelled)


def _books(rows: Iterable[dict[str, Any]], cut: int | None) -> Iterator[tuple[int, list[Level], list[Level]]]:
    """Every item of one full book in file order: ``(id, sells, buys)``."""
    for row in rows:
        try:
            item_id = int(row["id"])
        except (KeyError, TypeError, ValueError):
            continue
        yield item_id, levels(row.get("sells"), best_first=False, cut=cut), levels(row.get("buys"), best_first=True, cut=cut)


class _Unsorted(Exception):
    """A book whose rows are not in ascending id order: read into memory instead."""


def _ascending(books: Iterator[tuple[int, list[Level], list[Level]]]) -> Iterator[tuple[int, list[Level], list[Level]]]:
    last = -1
    for one in books:
        if one[0] <= last:
            raise _Unsorted(one[0])
        last = one[0]
        yield one


@dataclass
class Pair:
    """Two consecutive full books, and what the fold made of them."""

    before: Path
    after: Path
    started: str = ""                 # the earlier book's stamp
    ended: str = ""                   # the later book's stamp
    moved: dict[int, Moved] | None = None
    complete: bool = True
    seconds: float = 0.0


def fold_pair(before: Path, after: Path, *, cut: int | None = None, only: set[int] | None = None) -> Pair:
    """Fold one pair of full books: every item that moved, by the rule.

    The two files are streamed side by side - the recorder writes its rows in
    ascending id order - so nothing but two items is in memory at once; a book
    that turns out unsorted is read whole and matched by id instead.  ``only``
    narrows the fold to some ids, for a check by hand.
    """
    started = time.perf_counter()
    pair = Pair(before=before, after=after)
    b_head, b_rows, b_trail = iter_snapshot(before)
    a_head, a_rows, a_trail = iter_snapshot(after)
    pair.started = str(b_head.get("started_at") or "")
    pair.ended = str(a_head.get("started_at") or "")
    moved: dict[int, Moved] = {}
    try:
        b_iter, a_iter = _ascending(_books(b_rows, cut)), _ascending(_books(a_rows, cut))
        b, a = next(b_iter, None), next(a_iter, None)
        while b is not None and a is not None:
            if b[0] == a[0]:
                if only is None or b[0] in only:
                    one = fold_item(b[1], b[2], a[1], a[2])
                    if one.any:
                        moved[b[0]] = one
                b, a = next(b_iter, None), next(a_iter, None)
            elif b[0] < a[0]:
                b = next(b_iter, None)                    # in the earlier book only: no evidence
            else:
                a = next(a_iter, None)
        for _ in b_iter:
            pass
        for _ in a_iter:
            pass
    except _Unsorted:
        moved = _fold_pair_by_id(before, after, cut=cut, only=only)
        b_trail, a_trail = _trailer_of(before), _trailer_of(after)
    pair.moved = moved
    pair.complete = bool(b_trail.get("complete")) and bool(a_trail.get("complete"))
    pair.seconds = time.perf_counter() - started
    return pair


def _trailer_of(path: Path) -> dict[str, Any]:
    """A book's trailer, which is only there once its rows have been read."""
    _, rows, trailer = iter_snapshot(path)
    for _ in rows:
        pass
    return trailer


def _fold_pair_by_id(before: Path, after: Path, *, cut: int | None, only: set[int] | None) -> dict[int, Moved]:
    """The slow road for a book not in id order: the earlier book held in memory."""
    earlier: dict[int, tuple[list[Level], list[Level]]] = {}
    _, rows, _ = iter_snapshot(before)
    for item_id, sells, buys in _books(rows, cut):
        if only is None or item_id in only:
            earlier[item_id] = (sells, buys)
    moved: dict[int, Moved] = {}
    _, rows, _ = iter_snapshot(after)
    for item_id, sells, buys in _books(rows, cut):
        was = earlier.get(item_id)
        if was is None:
            continue
        one = fold_item(was[0], was[1], sells, buys)
        if one.any:
            moved[item_id] = one
    return moved


# ------------------------------------------------------------------ the store --

class MovesStore:
    """The fold's points, in the series store's own day folders and buckets."""

    def __init__(self, root: str | Path, *, log: Any = None) -> None:
        self.root = Path(root)
        self.log = log
        self._folded: dict[str, Any] | None = None

    # -- what has been folded ------------------------------------------------

    def folded(self) -> dict[str, Any]:
        """The books folded (as the later one of a pair), and the backfill's state."""
        if self._folded is None:
            from .wholefile import read_whole

            read = read_whole(self.root / FOLDED_FILENAME, what="the fold's list of folded books", log=self.log)
            data = read.data if isinstance(read.data, dict) else {}
            self._folded = {"books": [str(n) for n in (data.get("books") or [])],
                            "incomplete": {str(k): int(v) for k, v in (data.get("incomplete") or {}).items()},
                            "backfill": dict(data.get("backfill") or {}),
                            "newest": str(data.get("newest") or ""), "pairs": int(data.get("pairs") or 0)}
        return self._folded

    def _save_folded(self) -> None:
        from .wholefile import save_whole

        state = self.folded()
        self.root.mkdir(parents=True, exist_ok=True)
        save_whole(self.root / FOLDED_FILENAME, {"books": sorted(set(state["books"])),
                                                 "incomplete": dict(sorted(state["incomplete"].items())),
                                                 "backfill": state["backfill"], "newest": state["newest"],
                                                 "pairs": state["pairs"]}, log=self.log)

    def is_folded(self, later: Path) -> bool:
        return later.name in self.folded()["books"]

    def mark_backfill(self, done: int, of: int, finished: bool) -> None:
        state = self.folded()
        state["backfill"] = {"done": int(done), "of": int(of), "finished": bool(finished),
                             "at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat()}
        self._save_folded()

    # -- writing ---------------------------------------------------------------

    def write_pair(self, pair: Pair) -> int:
        """One line per bucket holding the items that moved, in the later book's
        day; the later book is then marked folded.  Returns the items written."""
        state = self.folded()
        if not pair.complete:
            try:
                state["incomplete"][pair.after.name] = pair.after.stat().st_size
            except OSError:
                pass
            self._save_folded()
            return 0
        ended = parse_time(pair.ended)
        if ended is None:
            state["books"].append(pair.after.name)
            self._save_folded()
            return 0
        day = _day(ended)
        by_bucket: dict[int, dict[str, list[int]]] = {}
        for item_id, one in (pair.moved or {}).items():
            by_bucket.setdefault(_bucket(item_id), {})[str(item_id)] = [one.sold, one.filled, one.withdrawn, one.cancelled]
        written = 0
        for bucket, items in by_bucket.items():
            target = self.root / day / f"{bucket}{MOVES_SUFFIX}"
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"t0": pair.started, "t1": pair.ended, "i": items},
                                        separators=(",", ":")) + "\n")
            written += len(items)
        state["books"].append(pair.after.name)
        state["incomplete"].pop(pair.after.name, None)
        state["pairs"] = int(state["pairs"]) + 1
        if not state["newest"] or pair.ended > state["newest"]:
            state["newest"] = pair.ended
        self._save_folded()
        return written

    # -- reading ---------------------------------------------------------------

    def days(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.name for p in self.root.iterdir() if p.is_dir() and len(p.name) == 10)

    def _files(self, day: str, bucket: int) -> list[Path]:
        folder = self.root / day
        return [p for p in (folder / f"{bucket}{MOVES_SUFFIX}", folder / f"{bucket}{MOVES_SUFFIX}.gz") if p.is_file()]

    def _lines(self, day: str, bucket: int) -> Iterator[dict[str, Any]]:
        for path in self._files(day, bucket):
            try:
                with open_text(path) as handle:
                    for line in handle:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            yield json.loads(line)
                        except json.JSONDecodeError:
                            continue
            except (OSError, EOFError):
                continue

    def moved_in(self, bucket: int, since: _dt.datetime, until: _dt.datetime) -> dict[int, Moved]:
        """Every item of one bucket that moved in the pairs ending inside
        ``(since, until]``, summed.  One pass over the bucket's files."""
        first, last = _day(since), _day(until)
        out: dict[int, Moved] = {}
        seen: set[str] = set()
        for day in self.days():
            if day < first or day > last:
                continue
            for line in self._lines(day, bucket):
                ended = parse_time(line.get("t1"))
                if ended is None or not (since < ended <= until):
                    continue
                key = f"{line.get('t0')}|{line.get('t1')}"
                if key in seen:
                    continue                      # the same pair twice is one pair
                seen.add(key)
                for raw_id, counts in (line.get("i") or {}).items():
                    try:
                        item_id = int(raw_id)
                        one = Moved(int(counts[0]), int(counts[1]), int(counts[2]), int(counts[3]))
                    except (TypeError, ValueError, IndexError):
                        continue
                    out[item_id] = out[item_id].plus(one) if item_id in out else one
        return out

    def moved_over(self, since: _dt.datetime, until: _dt.datetime) -> dict[int, Moved]:
        """Every item that moved in the pairs ending inside the window, all buckets."""
        out: dict[int, Moved] = {}
        for bucket in range(BUCKETS):
            out.update(self.moved_in(bucket, since, until))
        return out

    def pairs_in(self, since: _dt.datetime, until: _dt.datetime) -> int:
        """How many folded pairs end inside the window (one bucket is enough to
        count them: every pair writes every bucket it moved... or none; so the
        list of folded books is the count)."""
        return sum(1 for name in self.folded()["books"]
                   if (stamp := _stamp_of(name)) is not None and since < stamp <= until)

    # -- what the windows say ----------------------------------------------

    def counting_words(self) -> str:
        """The sentence a window shows in place of counts while there is nothing
        honest to count from: nothing folded yet, or the backfill still running.
        Empty when the store can answer."""
        state = self.folded()
        backfill = state.get("backfill") or {}
        if not state["books"]:
            if backfill.get("of"):
                return COUNTING.format(done=int(backfill.get("done") or 0), of=int(backfill["of"]))
            return COUNTING_NOTHING_YET
        if backfill and not backfill.get("finished", False):
            return COUNTING.format(done=int(backfill.get("done") or 0), of=int(backfill.get("of") or 0))
        return ""

    def health(self) -> dict[str, Any]:
        state = self.folded()
        backfill = state.get("backfill") or {}
        return {"pairs": int(state["pairs"]), "newest": state["newest"], "backfill": dict(backfill),
                "counting": self.counting_words()}


def _stamp_of(name: str) -> _dt.datetime | None:
    """A book's stamp off its name alone is not there (the day is the folder's):
    the folded list keeps names, so this is answered from the newest stamp kept."""
    return None


# ---------------------------------------------------------------- the folder --

class MovesFolder:
    """Folds each new hourly book against the one before it, in the background,
    and at first start every pair still on this PC, oldest first.

    One thread, one pair at a time, never in the way of a sweep: the recorder
    wakes it after every full-book sweep and it stops between pairs when the
    recorder stops.
    """

    def __init__(self, store: MovesStore, listings_dir: str | Path, *, log: Any = None,
                 on_folded: Callable[[], None] | None = None,
                 clock: Callable[[], float] = time.monotonic, cut: int | None = None,
                 after_fold: Callable[[], None] | None = None) -> None:
        self.store = store
        #: Run on the fold's own thread right after each fold: the recorder works
        #: the five-minute lane's flips list out here (block 18, section 3).
        self.after_fold = after_fold
        #: Both books of a pair are cut to this many levels a side before they are
        #: compared (block 18, section 2): the recorder keeps only the top of each
        #: book now, and the pair that spans that change - a whole book before, a
        #: cut one after - must not read the levels that were cut as withdrawn.
        self.cut = cut or None
        self.listings_dir = Path(listings_dir)
        self.log = log
        self.on_folded = on_folded
        self.clock = clock
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.doing: str = ""
        self.last_seconds: float = 0.0
        self.folded_this_run = 0
        self.problem: str = ""

    def books(self) -> list[Path]:
        """Every whole full book on this PC, in time order."""
        from .shared import whole_files

        found = [p for p in whole_files(self.listings_dir) if snapshot_time(p) is not None]
        found.sort(key=lambda p: (snapshot_time(p), p.name))
        return found

    def pairs(self) -> tuple[list[tuple[Path, Path]], int]:
        """The consecutive pairs not folded yet, oldest first, and how many pairs
        there are on this PC in all."""
        books = self.books()
        state = self.store.folded()
        done, incomplete = set(state["books"]), state["incomplete"]
        pending: list[tuple[Path, Path]] = []
        for before, after in zip(books, books[1:]):
            if after.name in done:
                continue
            try:
                if incomplete.get(after.name) == after.stat().st_size:
                    continue                      # said once; looked at again only if it changes
            except OSError:
                continue
            pending.append((before, after))
        return pending, max(0, len(books) - 1)

    def owed_in(self, folder: str | Path) -> list[str]:
        """The full books in one listings day a pair the fold has not folded yet
        still needs - as its later book or as its earlier one.  A day leaves this
        PC (for the NAS, or since block 18 for good) only when this is empty.

        Until block 18 only the later book counted, so a day whose last book was
        the earlier book of a pair still to fold could leave, and that pair - its
        later book now the first book of all - was never folded: its moves were
        lost.  The diet's truth on a scratch archive found it (section 4)."""
        folder = Path(folder)
        books = self.books()
        pending = {book for pair in self.pairs()[0] for book in pair}
        return sorted(p.name for p in books if p.parent == folder and p in pending)

    def wake(self) -> None:
        """Fold whatever is pending, on the thread; nothing if it is already at it."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="compass-moves", daemon=True)
            self._thread.start()

    def stop(self, wait: float = 30.0) -> None:
        """Stop between pairs, and wait for the pair in hand."""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(wait)

    def wait(self, seconds: float = 30.0) -> bool:
        """Wait for the thread to finish what is pending (the tests).  True when it has."""
        thread = self._thread
        if thread is None:
            return True
        thread.join(seconds)
        return not thread.is_alive()

    def fold_now(self, limit: int | None = None) -> int:
        """Fold the pending pairs on this thread (the tests, and a check by hand).
        Returns how many pairs were folded."""
        pending, of = self.pairs()
        state = self.store.folded()
        backfill = state.get("backfill") or {}
        done_before = of - len(pending)
        # A first start with this code, or a restart with pairs left over from
        # one: the backfill is what is pending now, and the health line counts it.
        if pending and not backfill.get("finished", False) or (pending and len(pending) > 1):
            self.store.mark_backfill(done_before, of, finished=False)
        folded = 0
        for before, after in pending[: limit] if limit else pending:
            if self._stop.is_set():
                break
            self.doing = FOLDING.format(done=done_before + folded, of=of)
            try:
                pair = fold_pair(before, after, cut=self.cut)
                self.store.write_pair(pair)
                self.last_seconds = pair.seconds
                self.problem = ""
            except Exception as exc:                 # noqa: BLE001 - one pair, never the recorder
                self.problem = f"could not fold {before.name} and {after.name}: {exc}"
                if self.log is not None:
                    self.log.warning("moves fold failed pair=%s/%s error=%s", before.name, after.name, exc)
                break
            folded += 1
            if self.log is not None:
                self.log.info("moves folded pair=%s/%s items=%d seconds=%.1f", before.name, after.name,
                              len(pair.moved or {}), pair.seconds)
            if self.on_folded is not None:
                try:
                    self.on_folded()
                except Exception:                    # noqa: BLE001 - publishing is a courtesy
                    pass
        self.folded_this_run += folded
        left, of = self.pairs()
        self.store.mark_backfill(of - len(left), of, finished=not left)
        self.doing = "" if not left else FOLDING.format(done=of - len(left), of=of)
        return folded

    def _run(self) -> None:
        try:
            self.fold_now()
        except Exception as exc:                     # noqa: BLE001 - the thread ends quietly
            self.problem = f"the fold stopped: {exc}"
            if self.log is not None:
                self.log.warning("moves fold stopped: %s", exc)
        finally:
            self.doing = ""
        if self.after_fold is not None and not self._stop.is_set():
            try:
                self.after_fold()
            except Exception as exc:                 # noqa: BLE001 - never the fold's problem
                if self.log is not None:
                    self.log.warning("after the fold: %s", exc)

    def health(self) -> dict[str, Any]:
        said = self.store.health()
        said.update({"doing": self.doing, "seconds_per_pair": round(self.last_seconds, 1),
                     "problem": self.problem, "running": bool(self._thread and self._thread.is_alive())})
        return said


__all__ = ["Moved", "Pair", "MovesStore", "MovesFolder", "levels", "fold_side", "fold_item", "fold_pair",
           "MOVES_SUFFIX", "FOLDED_FILENAME", "COUNTING", "COUNTING_NOTHING_YET", "FOLDING"]
