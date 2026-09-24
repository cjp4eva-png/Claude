"""Worth flipping now: buy into the buy orders, sell under the listings.

Buy at one copper over the highest buy order, sell at one copper under the
lowest listing, and keep what is left after the trading post's 5% listing fee
and 10% exchange fee on the whole sale.

**The gate is four tests and not one of them is decoration.**  That is the old
app's failure written down (scope 6.4): it showed a spread and called it a
profit, and the spread was on an item nobody was buying, or nobody was selling,
or nobody had touched for a week.  All four have to pass:

1. the gain is at least a silver *and* at least a tenth of what he pays;
2. the listing is no more than three times the buy order - above that the two
   sides are not one market, they are a wish and a different wish;
3. at least fifty units sit within 5% of the top price on *both* sides, so
   there is really something to buy and really somebody to sell to;
4. something really moved on *both* sides: at least twenty units a day.

**"You could do" is the smallest of four figures** - the depth on each side and
the day's movement on each side - because the smallest of them is what actually
stops him.

**Movement is counted, not guessed.**  Level by level, from the recorder's
hourly full books, by the fold (compass.moves; block 15, section 2): units gone
from the best level of a side are sold or filled, units gone below a level that
is still there are pulled, a level that grew counts nothing, and an empty side
is no evidence.  The 5-minute totals it once read counted every pulled order and
listing as a trade.

There is no second measure.  gw2.app publishes no traded volume - its daily
columns are what is listed once a day - so comparing our figure with a fall in
its counts was comparing a measurement with a lower bound, and it fired on
almost every row it could speak about.  The owner dropped it on 15 September.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .graph.valuation import net_of_a_sale

#: The gate, in copper, per cent and units.  Every one of these is the owner's
#: own number from the board of 2026-09-14.
GAIN_FLOOR = 100                 # a silver
GAIN_SHARE = 0.10                # ...and a tenth of what he pays
SPREAD_CAP = 3.0                 # the listing, over the buy order
NEAR_TOP = 0.05                  # "within 5% of the top price"
DEPTH_FLOOR = 50                 # units, on both sides
MOVEMENT_FLOOR = 20              # units a day, on both sides
#: The window movement is measured over.
WINDOW = _dt.timedelta(hours=24)
#: ...and the slow option's (block 15, section 3; list item 97): the last 7 days.
SLOW_WINDOW = _dt.timedelta(days=7)


@dataclass(frozen=True)
class Movement:
    """What really left each side of one item's book, and over how long."""

    sold: int = 0                # units that left the listings without the price falling
    filled: int = 0              # units that left the buy orders without the price falling
    withdrawn: int = 0           # listings pulled: counted, and never counted as sales
    cancelled: int = 0           # buy orders pulled
    hours: float = 0.0

    def a_day(self, units: int) -> float:
        """A count over this window, as a rate per day."""
        if self.hours <= 0:
            return 0.0
        return units * 24.0 / self.hours

    @property
    def sold_a_day(self) -> float:
        return self.a_day(self.sold)

    @property
    def filled_a_day(self) -> float:
        return self.a_day(self.filled)


def movement_over(moves: Any, since: _dt.datetime, until: _dt.datetime) -> dict[int, Movement]:
    """How much really moved on each side of every item, over one window: the
    fold's points for the pairs of books that ended inside it, summed.

    One pass per bucket rather than one per item: 28,000 separate reads of the
    same files is what made this question unaffordable.
    """
    hours = max(0.0, (until - since).total_seconds() / 3600.0)
    out: dict[int, Movement] = {}
    for item_id, one in moves.moved_over(since, until).items():
        if one.any:
            out[int(item_id)] = Movement(sold=one.sold, filled=one.filled, withdrawn=one.withdrawn,
                                         cancelled=one.cancelled, hours=hours)
    return out


# ---------------------------------------------------------------- the gate --

@dataclass(frozen=True)
class Sides:
    """How many units sit within 5% of the top price, on each side."""

    buy: int = 0
    sell: int = 0
    #: When a side's recorded top is within 5% all the way down and the book goes
    #: deeper (block 18, section 2), the count may be short: the sentence that
    #: says so, for the "you could do" hover; "" when nothing was cut short.
    deeper: str = ""


def near_the_top(tiers: Iterable[Any], *, best_first: bool, share: float = NEAR_TOP) -> int:
    """How many units are within ``share`` of the best price on that side.

    The best price is the first one: the buy side is sorted highest first and
    the sell side lowest first, which is how the book is read everywhere else.
    """
    rows = list(tiers)
    if not rows:
        return 0
    top = int(rows[0].unit_price)
    if best_first:                        # buy side: down to 5% below the top
        floor = top * (1.0 - share)
        return sum(int(t.quantity) for t in rows if int(t.unit_price) >= floor)
    cap = top * (1.0 + share)             # sell side: up to 5% above the lowest
    return sum(int(t.quantity) for t in rows if int(t.unit_price) <= cap)


def sides_of(book: Any) -> Sides:
    if book is None:
        return Sides()
    buys, sells = getattr(book, "buys", ()) or (), getattr(book, "sells", ()) or ()
    return Sides(buy=near_the_top(buys, best_first=True), sell=near_the_top(sells, best_first=False),
                 deeper=cut_short(buys, getattr(book, "buys_beyond", None), best_first=True)
                 or cut_short(sells, getattr(book, "sells_beyond", None), best_first=False))


def cut_short(tiers: Any, beyond: Any, *, best_first: bool, share: float = NEAR_TOP) -> str:
    """The sentence when every recorded level of a side is within ``share`` of its
    top and the book goes deeper: the near-top count stops at the recorded edge."""
    from .graph.model import Beyond, deeper_words

    rows = list(tiers or ())
    if not rows or beyond is None:
        return ""
    top, last = int(rows[0].unit_price), int(rows[-1].unit_price)
    within = last >= top * (1.0 - share) if best_first else last <= top * (1.0 + share)
    return deeper_words(rows, beyond if isinstance(beyond, Beyond) else Beyond.read(beyond), 1) if within else ""


def gain_of(buy_at: int, sell_at: int) -> int:
    """What one unit pays after the fees, on the whole-sale rule.

    One unit is a whole sale, so the one arithmetic of prompt 8 section 2 is
    the arithmetic here: the fees are taken on the sale, each with its minimum
    of a copper, and what is left over the price paid is the gain.
    """
    return net_of_a_sale(int(sell_at), 1) - int(buy_at)


def prices_pass(buy_price: int | None, sell_price: int | None) -> tuple[bool, int, int, int]:
    """The first two gates, which need only the 5-minute prices row.

    Returns whether it passes, and the three figures the row is built from.
    """
    if not buy_price or not sell_price:
        return False, 0, 0, 0
    buy_at = int(buy_price) + 1
    sell_at = int(sell_price) - 1
    if sell_at <= buy_at:
        return False, buy_at, sell_at, 0
    gain = gain_of(buy_at, sell_at)
    if gain < GAIN_FLOOR or gain < buy_at * GAIN_SHARE:
        return False, buy_at, sell_at, gain
    if int(sell_price) > int(buy_price) * SPREAD_CAP:
        return False, buy_at, sell_at, gain
    return True, buy_at, sell_at, gain


def could_do(sides: Sides, moved: Movement) -> int:
    """The smallest of the four: the depth each side, the day's movement each side."""
    return int(min(sides.buy, sides.sell, int(moved.filled_a_day), int(moved.sold_a_day)))


# ------------------------------------------------------- the whole answer --

@dataclass(frozen=True)
class Flip:
    """One item that passes the whole gate, with every figure the row shows."""

    item_id: int
    name: str = ""
    icon: str = ""
    rarity: str = ""
    buy_at: int = 0
    sell_at: int = 0
    each: int = 0
    percent: float = 0.0
    a_day: float = 0.0
    #: What the buy side took over the same window, kept so a row read again by
    #: hand can be worked out afresh without measuring the day twice.
    filled_a_day: float = 0.0
    could: int = 0
    tied_up: int = 0
    sides: Sides = Sides()
    book_at: str = ""
    #: Whether it still passes the gate.  Only a row read again by hand can say
    #: no: the list itself is only ever built from rows that pass.
    still_passes: bool = True
    #: What really left each side over the window the row was counted on: the
    #: day's for a fast row, the week's for a slow one ("sold 12 · filled 53").
    sold: int = 0
    filled: int = 0
    #: A slow row (block 15, section 3): counted over the week, no floor asked.
    slow: bool = False

    @property
    def rank(self) -> int:
        """What he would make if he did all of it: the gain times the count."""
        return int(self.each) * int(self.could)


def again(flip: Flip, price: Any, book: Any) -> Flip:
    """One row, worked out again from a read he asked for by hand.

    The movement is not measured again - a minute later it is the same day, or
    the same week - but everything the read itself decides is: the two prices,
    the gain, how deep each side is now, and therefore how much he could do.  A
    slow row asks no floor: it still passes while its prices make a gain inside
    three times the buy order (block 15, section 3d).
    """
    if flip.slow:
        ok, buy_at, sell_at, gain = slow_prices_pass(getattr(price, "buy_price", None),
                                                     getattr(price, "sell_price", None))
    else:
        ok, buy_at, sell_at, gain = prices_pass(getattr(price, "buy_price", None),
                                                getattr(price, "sell_price", None))
    sides = Sides(buy=near_the_top(getattr(book, "buys", ()) or (), best_first=True),
                  sell=near_the_top(getattr(book, "sells", ()) or (), best_first=False))
    if flip.slow:
        count = int(min(sides.buy, sides.sell, int(flip.sold), int(flip.filled)))
    else:
        moved = Movement(sold=int(flip.a_day), filled=int(flip.filled_a_day), hours=24.0)
        count = could_do(sides, moved)
    return Flip(item_id=flip.item_id, name=flip.name, icon=flip.icon, rarity=flip.rarity,
                buy_at=buy_at, sell_at=sell_at, each=gain,
                percent=gain / buy_at if buy_at else 0.0, a_day=flip.a_day,
                filled_a_day=flip.filled_a_day, could=max(0, count),
                tied_up=buy_at * max(0, count),
                sides=sides, book_at=str(getattr(book, "observed_at", "") or ""),
                still_passes=bool(ok if flip.slow else
                                  (ok and sides.buy >= DEPTH_FLOOR and sides.sell >= DEPTH_FLOOR and count > 0)),
                sold=flip.sold, filled=flip.filled, slow=flip.slow)


def slow_prices_pass(buy_price: int | None, sell_price: int | None) -> tuple[bool, int, int, int]:
    """The slow option's own price test (block 15, section 3): both prices, a
    gain after fees, and the listing at most three times the buy order - no
    silver floor, no tenth.  Returns whether it passes and the three figures."""
    if not buy_price or not sell_price:
        return False, 0, 0, 0
    buy_at = int(buy_price) + 1
    sell_at = int(sell_price) - 1
    if sell_at <= buy_at:
        return False, buy_at, sell_at, 0
    gain = gain_of(buy_at, sell_at)
    if gain <= 0:
        return False, buy_at, sell_at, gain
    if int(sell_price) > int(buy_price) * SPREAD_CAP:
        return False, buy_at, sell_at, gain
    return True, buy_at, sell_at, gain


def latest_snapshot(archive_dir: str | Path, kind: str) -> Path | None:
    """The newest finished sweep of one kind, or nothing."""
    from .archive import newest_whole

    # Whole ones only: flips once came from 17,498 items of a cut 28,000-row file.
    return newest_whole(Path(archive_dir) / kind)[0]


def read_prices(path: Path) -> tuple[str, dict[int, tuple[int | None, int | None, int, int]]]:
    """Every item's best prices and totals, off one 5-minute sweep."""
    from .archive import iter_snapshot

    header, rows, _ = iter_snapshot(path)
    out: dict[int, tuple[int | None, int | None, int, int]] = {}
    for row in rows:
        try:
            item_id = int(row["id"])
        except (KeyError, TypeError, ValueError):
            continue
        buys, sells = row.get("buys") or {}, row.get("sells") or {}
        out[item_id] = (int(buys["unit_price"]) if buys.get("quantity") else None,
                        int(sells["unit_price"]) if sells.get("quantity") else None,
                        int(buys.get("quantity") or 0), int(sells.get("quantity") or 0))
    return str(header.get("started_at") or ""), out


def read_books(path: Path, wanted: set[int]) -> tuple[str, dict[int, Sides]]:
    """How deep each wanted item's book is near the top, off one full sweep.

    Only the depth near the top is kept: the whole file is 28,000 books and
    holding them all would be a hundred and fifty megabytes for one question.
    """
    from .archive import iter_snapshot

    header, rows, _ = iter_snapshot(path)
    out: dict[int, Sides] = {}
    for row in rows:
        try:
            item_id = int(row["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if item_id not in wanted:
            continue
        buys, sells = _levels(row.get("buys"), True), _levels(row.get("sells"), False)
        out[item_id] = Sides(buy=near_the_top(buys, best_first=True), sell=near_the_top(sells, best_first=False),
                             deeper=cut_short(buys, row.get("buys_beyond"), best_first=True)
                             or cut_short(sells, row.get("sells_beyond"), best_first=False))
    return str(header.get("started_at") or ""), out


@dataclass(frozen=True)
class _Level:
    unit_price: int
    quantity: int


def _levels(raw: Any, best_first: bool) -> list[_Level]:
    found = [_Level(int(t["unit_price"]), int(t["quantity"])) for t in (raw or ())
             if t.get("unit_price") is not None]
    found.sort(key=lambda t: -t.unit_price if best_first else t.unit_price)
    return found


def find(*, archive_dir: str | Path, moves: Any, reference_dir: str | Path, items: Mapping[int, Any],
         now: _dt.datetime, prices_file: Path | None = None,
         books_file: Path | None = None) -> tuple[list[Flip], dict[str, Any]]:
    """Every item that passes the whole gate, and what was looked at to say so.

    In the cheap order: the prices sweep rules out all but a few hundred in a
    tenth of a second, the movement pass costs one read of the day's fold, and
    only then is the 20 MB book read opened - for the survivors alone.  While
    the fold cannot answer - nothing folded yet, or the week's backfill still
    running - the list is not worked out at all and ``looked["counting"]`` says
    so (block 15, section 2c): never a zero, never the old numbers.  The two
    files may be named, for a check by hand on one and the same snapshot.
    """
    prices_file = prices_file or latest_snapshot(archive_dir, "prices")
    books_file = books_file or latest_snapshot(archive_dir, "listings")
    looked = {"priced": 0, "passed": 0, "prices_at": "", "book_at": "", "hours": 0.0, "counting": ""}
    if prices_file is None or books_file is None:
        return [], looked
    counting = str(moves.counting_words() or "")
    if counting:
        looked["counting"] = counting
        return [], looked
    prices_at, prices = read_prices(prices_file)
    looked["priced"] = len(prices)
    looked["prices_at"] = prices_at
    since = now - WINDOW
    moved = movement_over(moves, since, now)
    looked["hours"] = WINDOW.total_seconds() / 3600.0
    # The window the day's movement was measured over, written down with the
    # figures: a list worked out once per pair of sweeps is read minutes later,
    # and "the last 24 hours" has to mean the same 24 hours to whoever checks it.
    looked["since"] = since.isoformat()
    looked["until"] = now.isoformat()

    first: list[tuple[int, int, int, int, Movement]] = []
    for item_id, (buy, sell, demand, supply) in prices.items():
        ok, buy_at, sell_at, gain = prices_pass(buy, sell)
        if not ok or demand < DEPTH_FLOOR or supply < DEPTH_FLOOR:
            continue
        one = moved.get(item_id)
        if one is None or one.sold_a_day < MOVEMENT_FLOOR or one.filled_a_day < MOVEMENT_FLOOR:
            continue
        first.append((item_id, buy_at, sell_at, gain, one))

    book_at, sides = read_books(books_file, {i for i, *_ in first})
    looked["book_at"] = book_at
    out: list[Flip] = []
    for item_id, buy_at, sell_at, gain, one in first:
        side = sides.get(item_id)
        if side is None or side.buy < DEPTH_FLOOR or side.sell < DEPTH_FLOOR:
            continue
        count = could_do(side, one)
        if count <= 0:
            continue
        item = items.get(item_id)
        out.append(Flip(item_id=item_id, name=getattr(item, "name", "") or f"item {item_id}",
                        icon=getattr(item, "icon", "") or "",
                        rarity=(getattr(item, "rarity", "") or "").lower(),
                        buy_at=buy_at, sell_at=sell_at, each=gain,
                        percent=gain / buy_at if buy_at else 0.0,
                        a_day=one.sold_a_day, filled_a_day=one.filled_a_day,
                        could=count, tied_up=buy_at * count,
                        sides=side, book_at=book_at, sold=int(one.sold), filled=int(one.filled)))
    looked["passed"] = len(out)
    out.sort(key=lambda f: -f.rank)
    return out, looked


def find_slow(*, archive_dir: str | Path, moves: Any, reference_dir: str | Path, items: Mapping[int, Any],
              now: _dt.datetime, fast_ids: Iterable[int], prices_file: Path | None = None,
              books_file: Path | None = None) -> tuple[list[Flip], dict[str, Any]]:
    """The slow option (block 15, section 3; list item 97): what the fast test
    leaves out.

    A slow row is an item with both prices, a gain after fees, the listing at
    most three times the buy order, and NOT on the fast list.  It asks no
    minimum sold, no minimum filled and no minimum depth: the row shows what
    sold and what was filled over the last 7 days, counted level by level by the
    fold, and "you could do" is the smallest of the near-top depth on each side
    and the week's sold and filled - it may be 0, and the row still shows.
    Compass's order is what he would make times what he could do, then what he
    would make each.
    """
    prices_file = prices_file or latest_snapshot(archive_dir, "prices")
    books_file = books_file or latest_snapshot(archive_dir, "listings")
    looked = {"priced": 0, "with_gain": 0, "slow": 0, "prices_at": "", "book_at": "", "hours": 0.0,
              "counting": ""}
    if prices_file is None or books_file is None:
        return [], looked
    counting = str(moves.counting_words() or "")
    if counting:
        looked["counting"] = counting
        return [], looked
    fast = {int(i) for i in fast_ids}
    prices_at, prices = read_prices(prices_file)
    looked["priced"] = len(prices)
    looked["prices_at"] = prices_at
    since = now - SLOW_WINDOW
    moved = movement_over(moves, since, now)
    looked["hours"] = SLOW_WINDOW.total_seconds() / 3600.0
    looked["since"] = since.isoformat()
    looked["until"] = now.isoformat()
    first: list[tuple[int, int, int, int]] = []
    for item_id, (buy, sell, _demand, _supply) in prices.items():
        ok, buy_at, sell_at, gain = slow_prices_pass(buy, sell)
        if not ok:
            continue
        looked["with_gain"] += 1
        if item_id in fast:
            continue
        first.append((item_id, buy_at, sell_at, gain))
    book_at, sides = read_books(books_file, {i for i, *_ in first})
    looked["book_at"] = book_at
    out: list[Flip] = []
    for item_id, buy_at, sell_at, gain in first:
        side = sides.get(item_id) or Sides()
        one = moved.get(item_id) or Movement(hours=looked["hours"])
        count = int(min(side.buy, side.sell, int(one.sold), int(one.filled)))
        item = items.get(item_id)
        out.append(Flip(item_id=item_id, name=getattr(item, "name", "") or f"item {item_id}",
                        icon=getattr(item, "icon", "") or "",
                        rarity=(getattr(item, "rarity", "") or "").lower(),
                        buy_at=buy_at, sell_at=sell_at, each=gain,
                        percent=gain / buy_at if buy_at else 0.0,
                        a_day=one.sold_a_day, filled_a_day=one.filled_a_day,
                        could=count, tied_up=buy_at * count,
                        sides=side, book_at=book_at, sold=int(one.sold), filled=int(one.filled), slow=True))
    looked["slow"] = len(out)
    out.sort(key=lambda f: (-f.rank, -f.each))
    return out, looked


__all__ = ["Movement", "Sides", "Flip", "movement_over", "near_the_top",
           "latest_snapshot", "read_prices", "read_books", "find", "find_slow", "again",
           "sides_of", "gain_of", "prices_pass", "slow_prices_pass", "could_do",
           "GAIN_FLOOR", "GAIN_SHARE", "SPREAD_CAP", "NEAR_TOP", "DEPTH_FLOOR",
           "MOVEMENT_FLOOR", "WINDOW", "SLOW_WINDOW"]
