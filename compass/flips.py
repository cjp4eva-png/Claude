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

**Movement is measured, not guessed.**  From the recorder's own 5-minute
snapshots: a fall in the listed quantity while the lowest listing did not fall
is units sold; a fall together with a lower price is somebody withdrawing a
listing and is not a sale.  The buy side the same way against the highest buy
order.  Where a second measure disagrees by more than a factor of two the row
says so and is left out of the ranking rather than being ranked on a number
nobody can stand behind.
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
#: How far two measures of the same movement may differ before the number is
#: not worth showing.
DISAGREE = 2.0
#: ...and what the row says instead.  Never a guess dressed as a figure.
UNCERTAIN = "movement uncertain"

#: The window movement is measured over.
WINDOW = _dt.timedelta(hours=24)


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


def movement_over(store: Any, since: _dt.datetime, until: _dt.datetime) -> dict[int, Movement]:
    """How much really moved on each side of every item, over one window.

    One pass per bucket rather than one per item: 28,000 separate reads of the
    same files is what made this question unaffordable.
    """
    from .series import BUCKETS

    hours = max(0.0, (until - since).total_seconds() / 3600.0)
    out: dict[int, Movement] = {}
    for bucket in range(BUCKETS):
        for item_id, points in store.points_in(bucket, since).items():
            moved = _walk(points, hours)
            if moved.sold or moved.filled or moved.withdrawn or moved.cancelled:
                out[int(item_id)] = moved
    return out


def _walk(points: Sequence[Any], hours: float) -> Movement:
    """One item's points, in order, turned into what left each side.

    The rule, both sides the same shape:

    * the supply falls and the lowest listing did **not** fall -> those units
      sold;
    * the supply falls and the lowest listing fell with it -> somebody
      undercut by pulling their listing, which is not a sale;
    * the demand falls and the highest buy order did not fall -> those orders
      were filled;
    * the demand falls with a lower highest buy order -> an order was pulled.

    **And an empty side is no evidence about that side at all.**  The prices
    sweep of 14 September 19:54:42Z answered every one of its 27,987 ids and
    carried nothing on both sides for 2,674 of them - 17,473,787 listed units
    that were there five minutes before and back five minutes later.  Read as a
    fall with no price to compare, that one read "sold" the whole listed supply
    of 2,674 items: Nightmare Coil showed "about 131 a day" against 3 units
    really sold, and Rabid Pearl Bludgeoner "about 2,262" against 20.  So a
    pair of reads where either one carries no price on that side is skipped for
    that side, in both directions and for pulls as well as sales.
    """
    sold = filled = withdrawn = cancelled = 0
    for before, after in zip(points, points[1:]):
        if after.supply < before.supply and _both_priced(before.sell, after.sell):
            gone = before.supply - after.supply
            if _fell(before.sell, after.sell):
                withdrawn += gone
            else:
                sold += gone
        if after.demand < before.demand and _both_priced(before.buy, after.buy):
            gone = before.demand - after.demand
            if _fell(before.buy, after.buy):
                cancelled += gone
            else:
                filled += gone
    return Movement(sold=sold, filled=filled, withdrawn=withdrawn, cancelled=cancelled,
                    hours=hours)


def _both_priced(before: Any, after: Any) -> bool:
    """Whether both reads carry a price on that side, so the two can be compared.

    Either one empty and there is nothing to compare: an absence is not a low
    price, and it is not a sale.
    """
    return before is not None and after is not None


def _fell(before: Any, after: Any) -> bool:
    """Whether the price on that side went down between two reads."""
    if before is None or after is None:
        return False
    return int(after) < int(before)


def gw2app_a_day(reference_dir: str | Path, item_id: int, now: _dt.datetime,
                 days: int = 7) -> float | None:
    """A second measure of how much sells a day, out of gw2.app's daily history.

    gw2.app publishes no traded volume at all: its daily columns are the counts
    still outstanding on each side.  So this is the same measure at a day's
    resolution - a fall in the count without a fall in the price - which is a
    real second opinion about the same thing and is not pretending to be more.
    """
    path = Path(reference_dir) / "gw2app" / "prices" / f"{int(item_id)}.json.gz"
    if not path.is_file():
        return None
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            columns = (json.load(handle).get("columns") or {})
    except (OSError, EOFError, ValueError):
        return None
    dates = columns.get("date") or []
    counts = columns.get("sell_count") or []
    prices = columns.get("sell_price") or []
    if len(dates) < 2 or len(counts) < 2:
        return None
    since = (now - _dt.timedelta(days=days)).timestamp()
    rows = [(int(d), counts[i], prices[i] if i < len(prices) else None)
            for i, d in enumerate(dates)
            if i < len(counts) and int(d) >= since]
    if len(rows) < 2:
        return None
    sold = 0
    for (_, count_before, price_before), (_, count_after, price_after) in zip(rows, rows[1:]):
        if count_after is None or count_before is None or count_after >= count_before:
            continue
        if _fell(price_before, price_after):
            continue
        sold += int(count_before) - int(count_after)
    if sold <= 0:
        # Its count grew over the window.  A reading once a day cannot tell
        # "nothing sold" from "more was listed than sold", so this is not a
        # measurement of nothing: it is no measurement at all, and saying so is
        # the difference between a second opinion and a made-up zero.
        return None
    return sold / max(1, len(rows) - 1)


def agree(ours: float, theirs: float | None) -> bool:
    """Whether two measures of the same movement are close enough to show one.

    A factor of two either way.  Two numbers further apart than that are two
    different claims, and showing either of them as the answer would be picking
    one for no reason.
    """
    if theirs is None:
        return True                       # nothing to disagree with
    if ours <= 0 or theirs <= 0:
        return ours <= 0 and theirs <= 0
    ratio = ours / theirs if ours > theirs else theirs / ours
    return ratio <= DISAGREE


# ---------------------------------------------------------------- the gate --

@dataclass(frozen=True)
class Sides:
    """How many units sit within 5% of the top price, on each side."""

    buy: int = 0
    sell: int = 0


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
    return Sides(buy=near_the_top(getattr(book, "buys", ()) or (), best_first=True),
                 sell=near_the_top(getattr(book, "sells", ()) or (), best_first=False))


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
    #: The second measure, and whether the two agree.  A row they disagree about
    #: says so instead of showing a number, and is left out of the ranking.
    theirs: float | None = None
    uncertain: bool = False
    book_at: str = ""
    #: Whether it still passes the gate.  Only a row read again by hand can say
    #: no: the list itself is only ever built from rows that pass.
    still_passes: bool = True

    @property
    def rank(self) -> int:
        """What he would make if he did all of it: the gain times the count."""
        return int(self.each) * int(self.could)


def again(flip: Flip, price: Any, book: Any) -> Flip:
    """One row, worked out again from a read he asked for by hand.

    The day's movement is not measured again - a minute later it is the same
    day - but everything the read itself decides is: the two prices, the gain,
    how deep each side is now, and therefore how much he could do.
    """
    ok, buy_at, sell_at, gain = prices_pass(getattr(price, "buy_price", None),
                                            getattr(price, "sell_price", None))
    sides = Sides(buy=near_the_top(getattr(book, "buys", ()) or (), best_first=True),
                  sell=near_the_top(getattr(book, "sells", ()) or (), best_first=False))
    moved = Movement(sold=int(flip.a_day), filled=int(flip.filled_a_day), hours=24.0)
    count = could_do(sides, moved)
    return Flip(item_id=flip.item_id, name=flip.name, icon=flip.icon, rarity=flip.rarity,
                buy_at=buy_at, sell_at=sell_at, each=gain,
                percent=gain / buy_at if buy_at else 0.0, a_day=flip.a_day,
                filled_a_day=flip.filled_a_day, could=max(0, count),
                tied_up=buy_at * max(0, count), sides=sides, theirs=flip.theirs,
                uncertain=flip.uncertain, book_at=str(getattr(book, "observed_at", "") or ""),
                still_passes=bool(ok and sides.buy >= DEPTH_FLOOR and sides.sell >= DEPTH_FLOOR
                                  and count > 0))


def latest_snapshot(archive_dir: str | Path, kind: str) -> Path | None:
    """The newest finished sweep of one kind, or nothing."""
    root = Path(archive_dir) / kind
    if not root.is_dir():
        return None
    found = sorted(p for p in root.rglob("*.jsonl*") if p.is_file() and ".part" not in p.name)
    return found[-1] if found else None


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
        out[item_id] = Sides(buy=near_the_top(_levels(row.get("buys"), True), best_first=True),
                             sell=near_the_top(_levels(row.get("sells"), False), best_first=False))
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


def find(*, archive_dir: str | Path, series: Any, reference_dir: str | Path, items: Mapping[int, Any],
         now: _dt.datetime) -> tuple[list[Flip], dict[str, Any]]:
    """Every item that passes the whole gate, and what was looked at to say so.

    In the cheap order: the prices sweep rules out all but a few hundred in a
    tenth of a second, the movement pass costs one read of the day's series,
    and only then is the 20 MB book read opened - for the survivors alone.
    """
    prices_file = latest_snapshot(archive_dir, "prices")
    books_file = latest_snapshot(archive_dir, "listings")
    looked = {"priced": 0, "passed": 0, "uncertain": 0, "prices_at": "", "book_at": "",
              "hours": 0.0}
    if prices_file is None or books_file is None:
        return [], looked
    prices_at, prices = read_prices(prices_file)
    looked["priced"] = len(prices)
    looked["prices_at"] = prices_at
    since = now - WINDOW
    moved = movement_over(series, since, now)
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
        theirs = gw2app_a_day(reference_dir, item_id, now)
        item = items.get(item_id)
        out.append(Flip(item_id=item_id, name=getattr(item, "name", "") or f"item {item_id}",
                        icon=getattr(item, "icon", "") or "",
                        rarity=(getattr(item, "rarity", "") or "").lower(),
                        buy_at=buy_at, sell_at=sell_at, each=gain,
                        percent=gain / buy_at if buy_at else 0.0,
                        a_day=one.sold_a_day, filled_a_day=one.filled_a_day,
                        could=count, tied_up=buy_at * count,
                        sides=side, theirs=theirs,
                        uncertain=not agree(one.sold_a_day, theirs), book_at=book_at))
    looked["passed"] = len(out)
    looked["uncertain"] = sum(1 for f in out if f.uncertain)
    # A row nobody can put a number on is not ranked on one: it is shown after
    # the ones that can be, in the order of what is known about it.
    out.sort(key=lambda f: (1 if f.uncertain else 0, -f.rank))
    return out, looked


__all__ = ["Movement", "Sides", "Flip", "movement_over", "gw2app_a_day", "agree", "near_the_top",
           "latest_snapshot", "read_prices", "read_books", "find", "again",
           "sides_of", "gain_of", "prices_pass", "could_do",
           "GAIN_FLOOR", "GAIN_SHARE", "SPREAD_CAP", "NEAR_TOP", "DEPTH_FLOOR",
           "MOVEMENT_FLOOR", "DISAGREE", "UNCERTAIN", "WINDOW", "_both_priced"]
