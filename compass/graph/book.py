"""The order-book engine: what actually happens to N units against the live
depth, and what price a target needs.

GW2EI's Order Book tab was its best-built part and the tab review kept it
whole: cumulative columns both sides, a quantity that re-walks the book, the
projected flip beside immediate execution, competitive-order guidance that
never crosses the spread, and the caveats said out loud.  The Exit Planner's
"what price hits my target" merges in here (tab review decision), on top of
the same walk - quantity is a walk, never a multiplier.

Everything is copper, integers, and the fees are applied through
:func:`net_after_fees` - once, at the edge, never at a call site.
"""

from __future__ import annotations

from ..words import counted

from dataclasses import dataclass, field
from typing import Sequence

from .model import Book, Tier
from .valuation import net_after_fees

CAVEATS: tuple[str, ...] = (
    "A buy order fills only when someone sells down to it; a listing sells only when someone buys up to it. Neither is guaranteed.",
    "Orders at the same price fill in the order they were placed: units already queued at your price go first.",
    "The depth shown is the recorder's last snapshot, not the market this second.",
    "Immediate execution walks the levels as recorded; other people's orders can arrive or vanish in between.",
)


@dataclass(frozen=True)
class Level:
    unit_price: int
    quantity: int
    cumulative: int            # units at this level or better
    cumulative_value: int      # copper for all of them, before fees


def cumulative(tiers: Sequence[Tier]) -> list[Level]:
    out = []
    units = value = 0
    for tier in tiers:
        units += tier.quantity
        value += tier.quantity * tier.unit_price
        out.append(Level(tier.unit_price, tier.quantity, units, value))
    return out


@dataclass
class Walk:
    """What taking ``wanted`` units off one side of the book does."""

    wanted: int
    filled: int
    gross: int                              # copper changing hands, before fees
    fills: list[tuple[int, int]] = field(default_factory=list)    # (unit_price, units) in walk order

    @property
    def unfilled(self) -> int:
        return self.wanted - self.filled

    @property
    def worst_price(self) -> int | None:
        return self.fills[-1][0] if self.fills else None

    @property
    def best_price(self) -> int | None:
        return self.fills[0][0] if self.fills else None

    @property
    def average(self) -> float | None:
        return None if not self.filled else self.gross / self.filled


def walk(tiers: Sequence[Tier], wanted: int) -> Walk:
    result = Walk(wanted=wanted, filled=0, gross=0)
    remaining = wanted
    for tier in tiers:
        if remaining <= 0:
            break
        take = min(remaining, tier.quantity)
        if take <= 0:
            continue
        result.fills.append((tier.unit_price, take))
        result.filled += take
        result.gross += take * tier.unit_price
        remaining -= take
    return result


@dataclass
class SellNow:
    """Selling ``quantity`` into the buy orders right now."""

    walk: Walk
    net: int                                # after fees, for the units that fill

    @property
    def net_each(self) -> float | None:
        return None if not self.walk.filled else self.net / self.walk.filled


def sell_now(book: Book, quantity: int) -> SellNow:
    w = walk(book.buys, quantity)
    net = sum(units * net_after_fees(price) for price, units in w.fills)
    return SellNow(w, net)


@dataclass
class BuyNow:
    """Buying ``quantity`` off the listings right now."""

    walk: Walk

    @property
    def cost(self) -> int:
        return self.walk.gross


def buy_now(book: Book, quantity: int) -> BuyNow:
    return BuyNow(walk(book.sells, quantity))


@dataclass(frozen=True)
class Competitive:
    """Where to place an order so it is first in the queue without crossing the spread."""

    price: int
    ahead: int                  # units already queued at this price (0 when beating the top)
    note: str


def competitive_buy(book: Book) -> Competitive | None:
    top, ask = book.best_buy, book.best_sell
    if top is None and ask is None:
        return None
    if top is None:
        return Competitive(max(1, (ask or 2) - 1), 0, "no buy orders at all: any order is first in the queue")
    if ask is not None and top + 1 >= ask:
        queued = sum(t.quantity for t in book.buys if t.unit_price == top)
        return Competitive(top, queued, f"the top bid is 1c under the lowest listing, so it cannot be beaten without buying outright; "
                                        f"match it and queue behind {counted(queued, 'unit')}")
    return Competitive(top + 1, 0, "1c over the top bid: first in the queue")


def competitive_sell(book: Book) -> Competitive | None:
    top, ask = book.best_buy, book.best_sell
    if ask is None and top is None:
        return None
    if ask is None:
        return Competitive((top or 0) + 2, 0, "nothing listed at all: any listing is the lowest")
    if top is not None and ask - 1 <= top:
        queued = sum(t.quantity for t in book.sells if t.unit_price == ask)
        return Competitive(ask, queued, f"the lowest listing is 1c over the top bid, so it cannot be undercut without selling outright; "
                                        f"match it and queue behind {counted(queued, 'unit')}")
    return Competitive(ask - 1, 0, "1c under the lowest listing: first to sell")


@dataclass
class Flip:
    """Buy with an order, sell with a listing: the patient trade.  Versus buying
    off the listings and selling into the orders now: the impatient one."""

    quantity: int
    buy_at: Competitive | None
    sell_at: Competitive | None
    projected_cost: int | None
    projected_net: int | None
    immediate: tuple[BuyNow, SellNow] | None

    @property
    def projected_profit(self) -> int | None:
        return None if self.projected_cost is None or self.projected_net is None else self.projected_net - self.projected_cost

    @property
    def projected_roi(self) -> float | None:
        p = self.projected_profit
        return None if p is None or not self.projected_cost else p / self.projected_cost

    @property
    def immediate_profit(self) -> int | None:
        if self.immediate is None:
            return None
        bought, sold = self.immediate
        if bought.walk.filled < self.quantity or sold.walk.filled < self.quantity:
            return None
        return sold.net - bought.cost

    @property
    def immediate_roi(self) -> float | None:
        p = self.immediate_profit
        return None if p is None or self.immediate is None or not self.immediate[0].cost else p / self.immediate[0].cost


def flip(book: Book, quantity: int) -> Flip:
    buy_at, sell_at = competitive_buy(book), competitive_sell(book)
    cost = quantity * buy_at.price if buy_at else None
    net = quantity * net_after_fees(sell_at.price) if sell_at else None
    immediate = (buy_now(book, quantity), sell_now(book, quantity)) if book.sells and book.buys else None
    return Flip(quantity, buy_at, sell_at, cost, net, immediate)


@dataclass
class Target:
    """What listing price hits a return on the FIFO basis, and how much of that clears today."""

    quantity: int
    cost_each: float
    roi: float
    required_price: int
    net_each: int
    clears_now: int                         # units the buy orders take at or above the required price
    clears_now_net: int
    beats_market: bool | None               # required price at or under the lowest listing?
    lowest_listing: int | None

    @property
    def net_total(self) -> int:
        return self.quantity * self.net_each

    @property
    def profit(self) -> int:
        return int(round(self.net_total - self.quantity * self.cost_each))


def price_for_net(target_net: float) -> int:
    """The smallest listing price whose payout after fees is at least ``target_net``."""
    target_net = round(target_net, 6)         # 200 * 1.1 is 220.00000000000003 in floating point
    if target_net <= 0:
        return 0
    price = max(1, int(target_net / 0.85))
    while net_after_fees(price) < target_net:
        price += 1
    while price > 1 and net_after_fees(price - 1) >= target_net:
        price -= 1
    return price


def target(book: Book | None, quantity: int, cost_each: float, roi: float) -> Target:
    required = price_for_net(cost_each * (1.0 + roi))
    net_each = net_after_fees(required)
    clears = clears_net = 0
    lowest = None
    beats = None
    if book is not None:
        lowest = book.best_sell
        beats = None if lowest is None else required <= lowest
        remaining = quantity
        for tier in book.buys:
            if tier.unit_price < required or remaining <= 0:
                break
            take = min(remaining, tier.quantity)
            clears += take
            clears_net += take * net_after_fees(tier.unit_price)
            remaining -= take
    return Target(quantity, cost_each, roi, required, net_each, clears, clears_net, beats, lowest)


__all__ = ["CAVEATS", "Level", "cumulative", "Walk", "walk", "SellNow", "sell_now", "BuyNow", "buy_now",
           "Competitive", "competitive_buy", "competitive_sell", "Flip", "flip", "Target", "target", "price_for_net"]
