"""How deep the order books are really walked (block 18, section 1).

    python tools/measure_book_walk.py --config <settings> [--plans <settings> ...] [--now <ISO time>]

Before the recorder keeps only the top N levels of every book, this measures how
many levels Compass's own readers walk on his own data, with the product's own
functions - never a walk written again here:

(a) every tradable stack he holds (bags, bank, materials, shared slots and worn,
    summed): the BUY levels the valuation walks to sell it - every sale the
    valuation prices while valuing his holdings is recorded, the roads it only
    compares included, because a road priced differently can change the answer;
(b) every step of his plans (and of the plans of any --plans settings) that
    buys on the trading post: the SELL levels walked for the quantity the step
    is priced for;
(c) every row of the fast flips list (flips.find on the same snapshots): the
    levels within 5 per cent of the top on each side;
(d) every watch condition of the depth kind: the buy levels its answer reads
    (every level at or above his price; the walk for his quantity is shown too).

N is twice the deepest of (a)-(d), rounded up to the next ten, never under 20;
past 200 it is 200 and the item that asked for more is named.  Beside the four,
the roads the product prices and only compares are measured too (every sale the
valuation prices on the way, every buy the cost engine tries): they are not in
N, and they are what the cut's copper-for-copper check has to look at.  The
settings must point at a copy of his store, never at his store itself.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as _dt
import math
import statistics
import sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

#: The rule for N: twice the deepest walk, rounded up to the next ten.
FLOOR, CAP, TIMES = 20, 200, 2


@dataclasses.dataclass
class Walked:
    """One walk: how many levels, of what, for how many."""

    levels: int
    item_id: int
    name: str
    quantity: int = 0
    side: str = ""
    what: str = ""


def spread(walks: list[Walked]) -> dict[str, Any]:
    """The count, the median, the 95th and the deepest walk, with its item."""
    if not walks:
        return {"count": 0}
    levels = sorted(w.levels for w in walks)
    deepest = max(walks, key=lambda w: (w.levels, w.quantity))
    return {"count": len(levels), "median": statistics.median(levels),
            "p95": levels[min(len(levels) - 1, int(math.ceil(0.95 * len(levels))) - 1)],
            "max": deepest.levels, "at": deepest}


def the_rule(deepest: int) -> int:
    return max(FLOOR, min(CAP, int(math.ceil(TIMES * deepest / 10.0)) * 10))


def recording(cls: type, name: str, into: list[tuple[Any, ...]], pick: Callable[..., tuple[Any, ...]]) -> Callable[[], None]:
    """Record every call of ``cls.name`` (what ``pick`` takes from its arguments);
    returns the function that puts the original back."""
    original = getattr(cls, name)

    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        said = original(self, *args, **kwargs)
        into.append(pick(*args, **kwargs) + (said,))
        return said

    setattr(cls, name, wrapper)
    return lambda: setattr(cls, name, original)


def held_stacks(graph: Any) -> tuple[list[Walked], list[Walked]]:
    """(a): the stacks themselves, and every sale the valuation priced on the way."""
    from compass.graph.book import sell_now
    from compass.graph.valuation import Graph

    account = graph.account
    if account is None:
        raise SystemExit("no account read in these settings: nothing he holds to measure")
    ids = sorted({int(i) for i in account.holdings} | {int(i) for i in account.equipped})
    stacks: list[tuple[Any, int]] = []
    for item_id in ids:
        item = graph.reference.items.get(item_id)
        if item is None or not graph.tradable(item)[0]:
            continue
        quantity = account.owned_anywhere(item_id)
        if quantity > 0:
            stacks.append((item, quantity))
    graph.market.ensure_books([item.id for item, _ in stacks])
    valued: list[tuple[Any, ...]] = []
    put_back = recording(Graph, "_value_uncached", valued, lambda item, quantity, **_: (item, int(quantity)))
    try:
        for item, quantity in stacks:
            graph.value(item, quantity)
    finally:
        put_back()

    def levels(item: Any, quantity: int, what: str) -> Walked | None:
        book = graph.market.book(item.id)
        if book is None or quantity <= 0:
            return None
        return Walked(len(sell_now(book, quantity).walk.fills), item.id, item.name, quantity, "buys", what)

    own = [w for w in (levels(item, q, "the stack he holds") for item, q in stacks) if w is not None]
    every = [w for w in (levels(item, q, "a sale the valuation priced")
                         for item, q in dict.fromkeys((one[0], one[1]) for one in valued)) if w is not None]
    return own, every


def plan_buys(config: str) -> tuple[list[Walked], list[Walked], list[str]]:
    """(b): every step of these settings' plans that buys on the trading post, and
    every trading-post buy the cost engine priced while building them (the roads
    it only compared included)."""
    from compass.cli import _project_world
    from compass.graph.book import buy_now
    from compass.graph.valuation import Graph

    world = _project_world(argparse.Namespace(config=config))
    bought: list[tuple[Any, ...]] = []
    put_back = recording(Graph, "_buy_step", bought, lambda item, quantity, *a, **k: (item, int(quantity)))
    try:
        plans, _ = world.plans()
    finally:
        put_back()
    graph = world.graph

    def levels(item_id: int, name: str, quantity: int, what: str) -> Walked | None:
        book = graph.market.book(item_id)
        if book is None or quantity <= 0:
            return None
        return Walked(len(buy_now(book, quantity).walk.fills), item_id, name, quantity, "sells", what)

    roads = [w for w in (levels(item.id, item.name, q, "a buy the plans compared")
                         for item, q in dict.fromkeys((one[0], one[1]) for one in bought)) if w is not None]
    # The plan's own steps: each row that buys on the trading post, walked for the
    # quantity whose price is the row's money (the priced call of that item).
    steps = []
    for plan_name, plan in plans.items():
        for row in plan.lines:
            if row.source != "tp_buy" or row.item_id is None:
                continue
            calls = [(q, step) for item, q, step in bought if item.id == row.item_id and step is not None]
            priced = [q for q, step in calls if step.total is not None and step.total == row.get_copper]
            quantity = max(priced) if priced else max((q for q, _ in calls), default=0)
            found = levels(int(row.item_id), row.step, quantity, f"a step of {plan_name} bought on the trading post")
            if found is not None:
                steps.append(found)
    return steps, roads, sorted(plans)


def flips_rows(settings: Any, graph: Any, now: _dt.datetime) -> tuple[list[Walked], int]:
    """(c): the levels within 5% of the top on each side, for every fast flips row."""
    from compass.archive import iter_snapshot
    from compass.flips import _levels, find, latest_snapshot, near_the_top
    from compass.moves import MovesStore

    archive = Path(settings.storage.directory) / "market"
    moves = MovesStore(Path(settings.storage.state_directory) / "market" / "series")
    books_file = latest_snapshot(archive, "listings")
    rows, looked = find(archive_dir=archive, moves=moves, reference_dir=settings.reference.directory,
                        items=graph.reference.items, now=now, books_file=books_file)
    if looked.get("counting"):
        raise SystemExit(f"the fold cannot answer yet: {looked['counting']}")
    wanted = {f.item_id: f for f in rows}
    out: list[Walked] = []
    _, found, _ = iter_snapshot(books_file)
    for row in found:
        try:
            item_id = int(row["id"])
        except (KeyError, TypeError, ValueError):
            continue
        flip = wanted.get(item_id)
        if flip is None:
            continue
        for side, best_first in (("buys", True), ("sells", False)):
            tiers = _levels(row.get(side), best_first)
            whole = near_the_top(tiers, best_first=best_first)
            reach = next(k for k in range(len(tiers) + 1)
                         if near_the_top(tiers[:k], best_first=best_first) == whole)
            out.append(Walked(reach, item_id, flip.name, whole, side, "levels within 5% of the top"))
    return out, len(rows)


def conditions(settings: Any, graph: Any) -> tuple[list[Walked], list[str]]:
    """(d): the buy levels each depth condition's answer reads."""
    from compass.conditions import DEPTH, WatchList, decide
    from compass.graph.book import walk

    watches = [w for w in WatchList(settings.storage.state_directory).watches if w.kind == DEPTH]
    graph.market.ensure_books([w.item_id for w in watches])
    out, notes = [], []
    for watch in watches:
        book = graph.market.book(int(watch.item_id))
        if book is None:
            notes.append(f"{watch.name}: no book")
            continue
        whole = decide(watch, book=book)
        reach = next(k for k in range(len(book.buys) + 1)
                     if decide(watch, book=dataclasses.replace(book, buys=book.buys[:k])) == whole)
        above = [t for t in book.buys if int(t.unit_price) >= watch.price]
        for_units = len(walk(above, watch.units).fills)
        out.append(Walked(reach, watch.item_id, watch.name, watch.units, "buys", "the answer's levels"))
        notes.append(f"{watch.name}: {watch.units:,} units at or above {watch.price:,}c - the answer reads "
                     f"{reach} levels ({whole.decides}); the walk for {watch.units:,} units takes {for_units}")
    return out, notes


def line(label: str, walks: list[Walked], deepest: int = 5) -> str:
    said = spread(walks)
    if not said["count"]:
        return f"{label}: no walks"
    at: Walked = said["at"]
    head = (f"{label}: {said['count']:,} walks; median {said['median']:g}, 95th {said['p95']}, "
            f"max {said['max']} - {at.name} ({at.item_id}), {at.quantity:,} units, {at.side}, {at.what}")
    top = sorted(walks, key=lambda w: (-w.levels, -w.quantity))[:deepest]
    return head + "".join(f"\n        {w.levels:>4} levels  {w.name} ({w.item_id}), {w.quantity:,} units, {w.side}"
                          for w in top)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, help="settings pointing at a scratch copy of his store")
    parser.add_argument("--plans", action="append", default=[], help="more settings whose plans are measured")
    parser.add_argument("--now", default="", help="the moment the flips list is worked out for (ISO)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from compass.cli import _graph

    settings, graph = _graph(argparse.Namespace(config=args.config))
    market = graph.market
    now = (_dt.datetime.fromisoformat(args.now) if args.now
           else _dt.datetime.fromisoformat(str(market.prices_at).replace("Z", "+00:00")))
    print(f"measured {_dt.datetime.now().astimezone():%Y-%m-%d %H:%M} on settings {args.config}")
    print(f"prices {market.prices_at}; the flips list worked out for {now.isoformat()}")

    own, every = held_stacks(graph)
    print(f"the full book {market.listings_at}; the listings-watch book {market.watch_at}")
    plans: list[Walked] = []
    roads: list[Walked] = []
    names: list[str] = []
    for config in [args.config] + args.plans:
        found, compared, built = plan_buys(config)
        plans += found
        roads += compared
        names += [f"{name} ({Path(config).name})" for name in built]
    flips, rows = flips_rows(settings, graph, now)
    watches, notes = conditions(settings, graph)

    print()
    print(line("(a) the stacks he holds, sold into the buy orders", own))
    print(line("(b) the plan steps bought on the trading post in " + ", ".join(names), plans))
    print(line(f"(c) the fast flips list ({rows} rows), levels within 5% of the top, both sides", flips))
    print(line("(d) the depth watch conditions, the levels the answer reads", watches))
    for note in notes:
        print(f"    {note}")
    print()
    print("Beyond the four, for the cut's truth - roads the product prices and only compares:")
    print(line("    every sale the valuation priced while valuing his stacks", every))
    print(line("    every trading-post buy the cost engine priced while building the plans", roads))

    everything = own + plans + flips + watches
    deepest = max(everything, key=lambda w: (w.levels, w.quantity))
    wanted = TIMES * deepest.levels
    n = the_rule(deepest.levels)
    print()
    print(f"the deepest walk: {deepest.levels} levels - {deepest.name} ({deepest.item_id}), "
          f"{deepest.quantity:,} units, {deepest.side}, {deepest.what}")
    print(f"N = twice that ({wanted}), rounded up to the next ten, never under {FLOOR}"
          + (f", capped at {CAP}" if wanted > CAP else "") + f": {n}")
    if wanted > CAP:
        print(f"asked for more than {CAP}: {deepest.name} ({deepest.item_id}) wanted {wanted}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
