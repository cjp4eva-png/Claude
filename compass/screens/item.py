"""The Item screen: "what is this and what's my position" (scope spec §8.2).

One view, built from what is already on this PC (§7.7: nothing recomputes
the market to answer one item):

* the market now - best buy with demand, lowest listing with supply;
* the position - owned account-wide by location, listed, on order, in the
  delivery box, reserved for projects, safe to sell;
* the cost basis - units tracked, average cost, the cost of what you hold
  (oldest lots counted as used first), break-even
  listing after fees, realised so far; reconciled against the account;
* history - the one reading of its price over time (compass.history.over_time,
  block 41, section 4): the recorder's series wherever it reaches, the history
  store before it, each window saying which source answers it and the period
  it really covers;
* the merged order-book and exit view - depth both sides with cumulative
  columns, a quantity that re-walks the book, the projected flip beside
  immediate execution, competitive-order guidance, the price a target ROI
  needs and how much of it clears today, and the caveats;
* what it is worth realised (the value model) and the cheapest way to get
  more (the cost model), plus where it is used;
* the transactions behind the summary.
"""

from __future__ import annotations

from ..words import agreeing, counted

from ..everywhere import NOTHING_BEYOND_THE_TP

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..account import place_words
from ..graph.book import CAVEATS, Flip, Level, SellNow, Target, cumulative, flip, sell_now, target
from ..graph.model import Book, Item, format_gold
from ..graph.valuation import CostResult, Graph, ValueResult
from ..position import CostBasis, Position, fifo
from ..history.over_time import covers_words, empty_words, price_over_time
from ..series import Range, SeriesStore
from ..transactions import Ledger, Transaction

DEPTH_ROWS = 10
RECENT_TRANSACTIONS = 8


@dataclass
class ItemView:
    item: Item
    chosen: str | None
    freshness: str
    quantity: int                              # the quantity the book is walked for
    roi: float
    tradable: bool
    tradable_reason: str
    best_buy: int | None = None
    demand: int = 0
    best_sell: int | None = None
    supply: int = 0
    prices_at: str | None = None
    book: Book | None = None
    book_note: str = ""
    position: Position | None = None
    basis: CostBasis | None = None
    ledger_since: str = ""
    #: Its price over time, window by window (block 41, section 4).
    history: list["HistoryLine"] = field(default_factory=list)
    buys: list[Level] = field(default_factory=list)
    sells: list[Level] = field(default_factory=list)
    sell_now: SellNow | None = None
    flip: Flip | None = None
    target: Target | None = None
    target_note: str = ""
    value: ValueResult | None = None
    cost: CostResult | None = None
    used_in: list[str] = field(default_factory=list)
    obtained_from: list[str] = field(default_factory=list)
    transactions: list[Transaction] = field(default_factory=list)
    transactions_total: int = 0
    caveats: tuple[str, ...] = CAVEATS
    notes: list[str] = field(default_factory=list)


def build(graph: Graph, item: Item, *, ledger: Ledger, series: SeriesStore, reference_dir: str | Path,
          quantity: int | None = None, roi: float = 0.10, chosen: str | None = None, freshness: str = "",
          now: _dt.datetime | None = None, with_routes: bool = True,
          reservations: Any = None) -> ItemView:
    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    ok, reason = graph.tradable(item)
    view = ItemView(item, chosen, freshness, quantity or 0, roi, ok, reason)

    # -- market now -------------------------------------------------------------
    price = graph.market.prices.get(item.id)
    if price is not None:
        view.best_buy, view.demand = price.buy_price, price.buy_quantity
        view.best_sell, view.supply = price.sell_price, price.sell_quantity
        view.prices_at = price.observed_at
    view.book = graph.market.book(item.id) if ok else None
    if ok and view.book is None:
        view.book_note = ("the last depth sweep asked for this item and it did not come back" if graph.market.book_missing(item.id)
                          else "order-book depth has not been recorded for this item yet")

    # -- position ---------------------------------------------------------------
    account = graph.account
    owned = account.owned(item.id) if account is not None else 0
    holding = account.holdings.get(item.id) if account is not None else None
    holdings_note = account.holdings_note(item.id) if account is not None and account.loaded else "holdings never recorded"
    listed, on_order, delivery = ledger.listed(item.id), ledger.on_order(item.id), ledger.in_delivery(item.id)
    ledger_note = ledger.since_text() if ledger.loaded else "trading-post transactions not recorded yet (the recorder's transactions job needs the tradingpost permission)"
    for area in ("current_sell", "current_buy", "delivery"):
        observed = ledger.area_observed(area)
        if observed is False:
            ledger_note += f"; {area.replace('_', ' ')} not read in the last run"
    # What the saved projects have claimed.  Free is what no plan is holding, and
    # that is the number a sale is safe against.
    claims = list((reservations.claims.get(item.id) if reservations is not None else None) or ())
    reserved = sum(c.units for c in claims)
    if reservations is None:
        reserved_note = "your projects have not been planned yet"
    elif not claims:
        from ..projects.sharing import none_words

        reserved_note = none_words(reservations)
    else:
        reserved_note = "; ".join(c.describe() for c in claims)
    view.position = Position(owned, dict(holding.by_location) if holding else {}, listed, on_order, delivery,
                             reserved, reserved_note, holdings_note, ledger_note)
    view.ledger_since = ledger.since_text()

    # -- cost basis -------------------------------------------------------------
    transactions = ledger.transactions(item.id)
    view.transactions_total = len(transactions)
    view.transactions = list(reversed(transactions))[:RECENT_TRANSACTIONS]
    held_now = view.position.held if (account is not None and account.loaded) else None
    view.basis = fifo(transactions, held_now=held_now) if (transactions or held_now) else CostBasis()

    # -- history ----------------------------------------------------------------
    view.history = history_lines(series, Path(series.root).parent / "history", item.id, now)

    # -- the book, walked -------------------------------------------------------
    walk_quantity = quantity or (view.position.safe_to_sell if view.position.safe_to_sell > 0 else 1)
    view.quantity = walk_quantity
    if view.book is not None:
        view.buys = cumulative(view.book.buys)[:DEPTH_ROWS]
        view.sells = cumulative(view.book.sells)[:DEPTH_ROWS]
        view.sell_now = sell_now(view.book, walk_quantity)
        view.flip = flip(view.book, walk_quantity)
    if view.basis.average is not None:
        view.target = target(view.book, walk_quantity, view.basis.average, roi)
        if walk_quantity > view.basis.tracked:
            view.target_note = (f"the target uses the average cost of the {counted(view.basis.tracked, 'tracked unit')}; "
                                f"the other {walk_quantity - view.basis.tracked:,} have no recorded cost")
    else:
        view.target_note = "no cost basis on record, so no target price can be worked out; enter purchases with 'python -m compass ledger add'"

    # -- the graph: worth realised, cheapest to get more, where used ---------------
    if with_routes:
        view.value = graph.value(item, walk_quantity)
        view.cost = graph.cost(item, walk_quantity)
    view.used_in = _used_in(graph, item)
    view.obtained_from = _obtained_from(graph, item)
    return view


def _used_in(graph: Graph, item: Item) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for recipe in graph.reference.recipes_by_ingredient.get(item.id, ()):
        output = graph.reference.items.get(recipe.output_item_id)
        name = output.name if output else f"item {recipe.output_item_id}"
        if name not in seen:
            seen.add(name)
            out.append(f"crafted into {name} ({', '.join(recipe.disciplines) or 'no discipline'})")
    if graph.curated is not None:
        for forge in graph.curated.forge_recipes_using(item.id):
            output = graph.reference.items.get(forge.output_item_id)
            name = output.name if output else forge.name
            if name not in seen:
                seen.add(name)
                out.append(f"forged into {name}" + (" (random)" if forge.random else ""))
    if graph.gw2app is not None and graph.gw2app.loaded:
        page = graph.gw2app.page(item.id)
        if page:
            kinds: dict[str, int] = {}
            for entry in (page.get("data") or {}).get("usedIn") or []:
                if isinstance(entry, dict):
                    for kind in entry:
                        kinds[kind] = kinds.get(kind, 0) + 1
            if kinds:
                out.append("gw2.app lists: " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())))
    return out


def _obtained_from(graph: Graph, item: Item) -> list[str]:
    out: list[str] = []
    if graph.curated is not None:
        offers = graph.curated.vendor_offers(item.id)
        for offer in offers[:4]:
            costs = ", ".join(_cost_text(graph, c.kind, c.id, c.amount) for c in offer.costs) or "free"
            out.append(f"sold by {offer.vendor_name} for {costs}" + (f" (and {offer.also_at} more vendors)" if offer.also_at else ""))
        if len(offers) > 4:
            out.append(f"... and {len(offers) - 4} more vendor offers")
        recipes = graph.curated.forge_recipes(item.id)
        if recipes:
            out.append(f"{counted(len(recipes), 'Mystic Forge recipe')} make it")
    recipes = graph.reference.recipes_by_output.get(item.id, ()) if hasattr(graph.reference, "recipes_by_output") else ()
    if recipes:
        out.append(f"{counted(len(recipes), 'crafting recipe')} make it")
    if graph.gw2app is not None and graph.gw2app.loaded:
        page = graph.gw2app.page(item.id)
        if page:
            kinds: dict[str, int] = {}
            for entry in (page.get("data") or {}).get("acquisitionMethods") or []:
                if isinstance(entry, dict):
                    for kind in entry:
                        kinds[kind] = kinds.get(kind, 0) + 1
            if kinds:
                out.append("gw2.app lists: " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())))
    return out


def _cost_text(graph: Graph, kind: str, ident: int, amount: int) -> str:
    if kind == "currency":
        if ident == 1:
            return format_gold(amount)
        return f"{amount:,} {graph.reference.currencies.get(ident, f'currency {ident}')}"
    thing = graph.reference.items.get(ident)
    return f"{amount:,} {thing.name if thing else f'item {ident}'}"


# ---------------------------------------------------------------- rendering --

def _when(stamp: _dt.datetime | str | None) -> str:
    if stamp is None:
        return "-"
    if isinstance(stamp, str):
        from ..manifest import parse_time
        parsed = parse_time(stamp)
        if parsed is None:
            return "-"
        stamp = parsed
    return stamp.astimezone().strftime("%Y-%m-%d %H:%M")


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:+.1f}%"


def render(view: ItemView) -> list[str]:
    item, lines = view.item, []
    lines.append(f"{item.name} (id {item.id}, {item.rarity} {item.type})")
    if view.chosen:
        lines.append(f"  {view.chosen}")
    if view.freshness:
        lines.append(f"  {view.freshness}")
    lines.append("")

    # Market now
    lines.append("MARKET NOW" + (f"   (prices as of {_when(view.prices_at)})" if view.prices_at and view.tradable else ""))
    if not view.tradable:
        lines.append(f"  not tradable: {view.tradable_reason}")
    elif view.best_buy is None and view.best_sell is None and view.supply == 0 and view.demand == 0:
        lines.append("  no price on record for this item")
    else:
        lines.append(f"  best buy order   {format_gold(view.best_buy):>14}   demand {view.demand:>12,}")
        lines.append(f"  lowest listing   {format_gold(view.best_sell):>14}   supply {view.supply:>12,}")
        if view.best_buy and view.best_sell:
            spread = view.best_sell - view.best_buy
            lines.append(f"  spread           {format_gold(spread):>14}   ({spread / view.best_sell * 100:.1f}% of the listing)")
    lines.append("")

    # Position
    position = view.position
    lines.append("POSITION")
    if position is not None:
        where = ", ".join(place_words(loc, n) for loc, n in sorted(position.by_location.items(), key=lambda kv: -kv[1]))
        lines.append(f"  owned            {position.owned:>14,}   {where or position.holdings_note}")
        if where and ";" in position.holdings_note:        # "not recorded since", or "as of" a failed read
            lines.append(f"  {'':16} {'':>14}   {position.holdings_note.split(';', 1)[-1].strip()}")
        lines.append(f"  listed to sell   {position.listed:>14,}   buy orders open {position.on_order:,}   delivery box {position.in_delivery:,}")
        lines.append(f"  reserved         {position.reserved:>14,}   {position.reserved_note}")
        lines.append(f"  {'safe to sell' if view.tradable else 'safe to use ':<16} {position.safe_to_sell:>14,}"
                     + ("" if view.tradable else "   (not tradable: free to use, not to sell)"))
        lines.append(f"  {'':16} {'':>14}   {position.ledger_note}")
    lines.append("")

    # Cost basis
    basis = view.basis
    lines.append("COST OF WHAT YOU HOLD (from your recorded trades)")
    if basis is None or (not basis.tracked and not basis.bought_units and not basis.sold_units):
        lines.append("  no recorded purchases for this item")
    else:
        lines.append(f"  units tracked    {basis.tracked:>14,}   of which priced {basis.priced:,}")
        if basis.average is not None:
            lines.append(f"  average cost     {format_gold(basis.average):>14}   "
                         f"cost of what you hold {format_gold(basis.basis)}")
            lines.append(f"  break-even       {format_gold(basis.break_even):>14}   the listing price that returns the average cost after the 15% fee")
        if basis.realised_units:
            lines.append(f"  realised so far  {format_gold(basis.realised):>14}   on {counted(basis.realised_units, 'unit')} sold with a recorded cost")
        lines.append(f"  bought / sold    {basis.bought_units:>14,} / {basis.sold_units:,}   {format_gold(basis.bought_total)} paid, "
                     f"{format_gold(basis.sold_net)} received after fees")
    for note in (basis.notes if basis else ()):
        lines.append(f"  note: {note}")
    lines.append("")

    # History
    lines.append("HISTORY   the recorder's series wherever it reaches, the history store before it")
    for line in view.history:
        if line.range is None:
            lines.append(f"  {line.label:<10} {line.nothing}")
            continue
        lines.append(_range_line(line.range))
        lines.append(f"  {'':<10} {line.covers}")
    lines.append("")

    # Order book
    deeper = (view.book.deeper("buys", view.sell_now.walk.unfilled)
              if view.book is not None and view.sell_now is not None else "")
    lines.append(f"BUY ORDERS AND SELL LISTINGS   walked for {counted(view.quantity, 'unit')}" + (f"   depth from the {'fast lane' if view.book.snapshot == 'listings-watch' else 'hourly full sweep'}, {_when(view.book.observed_at)}" if view.book else "")
                 # A walk that reached the recorded top of the book (block 18, section 2).
                 + (f"; {deeper}" if deeper else ""))
    if view.book is None:
        lines.append(f"  {view.book_note or 'not tradable, so no buy orders or sell listings'}")
    else:
        lines.append(f"  {'BUY ORDERS':>14} {'units':>9} {'running':>11}      {'SELL LISTINGS':>14} {'units':>9} {'running':>11}")
        for index in range(max(len(view.buys), len(view.sells))):
            left = view.buys[index] if index < len(view.buys) else None
            right = view.sells[index] if index < len(view.sells) else None
            l = f"{format_gold(left.unit_price):>14} {left.quantity:>9,} {left.cumulative:>11,}" if left else " " * 36
            r = f"{format_gold(right.unit_price):>14} {right.quantity:>9,} {right.cumulative:>11,}" if right else ""
            lines.append(f"  {l}      {r}")
        # Every level, the ones past the recorded top included (block 18, section 2).
        more_b, more_s = view.book.buy_levels - len(view.buys), view.book.sell_levels - len(view.sells)
        if more_b > 0 or more_s > 0:
            lines.append(f"  ... {counted(max(more_b, 0), 'more buy level')}, {counted(max(more_s, 0), 'more sell level')}")
        lines.append("")
        lines.append(f"SELL {view.quantity:,} NOW (into the buy orders)")
        sn = view.sell_now
        if sn is not None:
            if sn.walk.filled:
                lines.append(f"  fills {sn.walk.filled:,} from {format_gold(sn.walk.best_price)} down to {format_gold(sn.walk.worst_price)}: "
                             f"{format_gold(sn.net)} after fees ({format_gold(sn.net_each)} each)")
            if sn.walk.unfilled:
                lines.append(f"  {counted(sn.walk.unfilled, 'unit')} find no buy order at all")
        lines.append("")
        fl = view.flip
        if fl is not None:
            lines.append(f"FLIP {view.quantity:,}   projected (buy order, then listing)  vs  immediate (walk the listings, then the orders)")
            if fl.buy_at:
                lines.append(f"  buy order at     {format_gold(fl.buy_at.price):>14}   {fl.buy_at.note}")
            if fl.sell_at:
                lines.append(f"  list at          {format_gold(fl.sell_at.price):>14}   {fl.sell_at.note}")
            if fl.projected_profit is not None:
                lines.append(f"  projected        cost {format_gold(fl.projected_cost)}, net {format_gold(fl.projected_net)}, "
                             f"profit {format_gold(fl.projected_profit)} ({_pct(fl.projected_roi)})")
            if fl.immediate is not None:
                bought, sold = fl.immediate
                if fl.immediate_profit is not None:
                    lines.append(f"  immediate        cost {format_gold(bought.cost)} (up to {format_gold(bought.walk.worst_price)} each), "
                                 f"net {format_gold(sold.net)} (down to {format_gold(sold.walk.worst_price)} each), "
                                 f"profit {format_gold(fl.immediate_profit)} ({_pct(fl.immediate_roi)})")
                else:
                    lines.append(f"  immediate        not possible in full: {bought.walk.unfilled:,} cannot be bought and "
                                 f"{sold.walk.unfilled:,} cannot be sold at any price on the book")
            lines.append("")
    tg = view.target
    if not view.tradable:
        tg = None
    lines.append(f"TARGET {view.roi * 100:.0f}% RETURN on what you hold")
    if not view.tradable:
        lines.append("  not tradable, so there is no listing price to aim for")
    elif tg is None:
        lines.append(f"  {view.target_note}")
    else:
        lines.append(f"  required listing {format_gold(tg.required_price):>14}   nets {format_gold(tg.net_each)} each after fees; "
                     f"profit {format_gold(tg.profit)} on {tg.quantity:,}")
        if tg.beats_market is not None:
            lines.append(f"  vs the market    {'at or under' if tg.beats_market else 'above'} the lowest listing ({format_gold(tg.lowest_listing)})"
                         + ("" if tg.beats_market else ": it waits for the market to come up"))
        if tg.clears_now:
            lines.append(f"  clears today     {counted(tg.clears_now, 'unit')} {agreeing(tg.clears_now, 'has', 'have')} "
                         f"buy orders at or above the required price: "
                         f"{format_gold(tg.clears_now_net)} after fees if sold into them now")
        else:
            lines.append("  clears today     none: no buy order reaches the required price")
        if view.target_note:
            lines.append(f"  note: {view.target_note}")
    lines.append("")

    # Worth and cost, from the graph
    if view.value is not None:
        v = view.value
        how = {"open": " opened", "redeem": " redeemed at a vendor", "salvage": " salvaged", "use": " used",
               "vendor_sell": " vendored", "craft": " crafted", "forge": " forged"}.get(v.method, "")
        lines.append(f"WORTH REALISED   {format_gold(v.total)}{how} for {v.quantity:,}"
                     + (f"  [{v.confidence}]" if v.confidence != "confirmed" else ""))
        lines.append(f"  {v.recommendation}")
    if view.cost is not None:
        c = view.cost
        lines.append(f"CHEAPEST TO GET  {format_gold(c.total)} for {c.quantity:,}"
                     + (f" ({c.method})" if c.method else "") + (f"  [{c.confidence}]" if c.confidence != "confirmed" else ""))
        if c.steps:
            lines.append(f"  {c.steps[0].note}" if c.steps[0].note else f"  {c.steps[0].kind} {c.steps[0].name}")
        if c.blocked:
            lines.append(f"  blocked: {c.blocked}")
    if view.value is not None or view.cost is not None:
        lines.append("")

    lines.append("HOW TO GET IT")
    for text in view.obtained_from or [NOTHING_BEYOND_THE_TP]:
        lines.append(f"  {text}")
    lines.append("WHERE IT IS USED")
    for text in (view.used_in[:8] or ["no recipe or forge use on record"]):
        lines.append(f"  {text}")
    if len(view.used_in) > 8:
        lines.append(f"  ... and {len(view.used_in) - 8} more")
    lines.append("")

    lines.append(f"TRANSACTIONS   {view.transactions_total:,} on record ({view.ledger_since})" + (f", latest {RECENT_TRANSACTIONS}:" if view.transactions_total > RECENT_TRANSACTIONS else ""))
    for t in view.transactions:
        verb = {"history_buy": "bought", "history_sell": "sold"}.get(t.kind, t.manual_kind or t.kind)
        each = format_gold(t.unit_price) if t.unit_price is not None else "no price"
        src = "trading post" if t.source == "api" else f"manual{': ' + t.note if t.note else ''}"
        lines.append(f"  {_when(t.at):16} {verb:8} {t.quantity:>9,} at {each:>12} each   {src}")
    lines.append("")
    lines.append("CAVEATS")
    for text in view.caveats:
        lines.append(f"  - {text}")
    for note in view.notes:
        lines.append(f"  note: {note}")
    return lines


#: The windows of the HISTORY block, as the chart's ranges (None: all of it).
HISTORY_WINDOWS: tuple[tuple[str, _dt.timedelta | None], ...] = (
    ("1 h", _dt.timedelta(hours=1)), ("6 h", _dt.timedelta(hours=6)), ("24 h", _dt.timedelta(days=1)),
    ("7 d", _dt.timedelta(days=7)), ("30 d", _dt.timedelta(days=30)), ("1 y", _dt.timedelta(days=365)),
    ("all time", None))


@dataclass(frozen=True)
class HistoryLine:
    """One window of the HISTORY block: its figures summed up, which source answers it and the period it really
    covers - or, with nothing in it, the sentence that says so."""

    label: str
    range: Range | None
    covers: str
    nothing: str


def history_lines(series: SeriesStore, history_root: Path | None, item_id: int,
                  now: _dt.datetime) -> list[HistoryLine]:
    """Every window from the ONE reading of the item's price over time (block 41, section 4)."""
    out = []
    for label, span in HISTORY_WINDOWS:
        reading = price_over_time(item_id, series=series, history_root=history_root,
                                  since=(now - span) if span else None, until=now, now=now)
        points = reading.points
        if not points:
            out.append(HistoryLine(label, None, "", empty_words(reading)))
            continue
        sells = [p["sell"] for p in points if p["sell"] is not None]
        buys = [p["buy"] for p in points if p["buy"] is not None]
        summed = Range(label, len(points), sells[0] if sells else None, sells[-1] if sells else None,
                       min(sells) if sells else None, max(sells) if sells else None,
                       buys[0] if buys else None, buys[-1] if buys else None,
                       min(buys) if buys else None, max(buys) if buys else None, "")
        out.append(HistoryLine(label, summed, covers_words(reading), ""))
    return out


def _range_line(rng: Range) -> str:
    sells = (f"listing {format_gold(rng.first_sell)} -> {format_gold(rng.last_sell)} (low {format_gold(rng.low_sell)}, high {format_gold(rng.high_sell)})"
             if rng.last_sell is not None else "no listings")
    buys = (f"buy {format_gold(rng.first_buy)} -> {format_gold(rng.last_buy)}" if rng.last_buy is not None else "no buy orders")
    return f"  {rng.label:<10} {sells}; {buys}"


__all__ = ["ItemView", "HistoryLine", "HISTORY_WINDOWS", "build", "history_lines", "render"]
