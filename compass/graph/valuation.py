"""Valuation and cost over the confirmed edges.

    value(node, quantity) = max over legal outgoing edges of net_gold(edge, quantity)
    cost(node, quantity)  = min over legal incoming edges of gold_in(edge, quantity)

Both are functions of quantity, not scalars - the quartz lesson.  ``tp_sell``
is a cumulative walk down the buy orders; at volume it converges toward the
vendor price and "vendor these, don't list them" falls out on its own.
``tp_buy`` is the mirror image, up the sell listings.  ``craft`` recurses
through the recipe tree with a depth bound and a memo.

Confidence propagates as the *minimum* along a route.  A route through an
unknown edge (a currency ingredient, an item the last sweep did not return)
is reported as unknown - never as zero, never as a recommendation.
"""

from __future__ import annotations

import datetime as _dt
import math
from dataclasses import dataclass, field
from typing import Any

from .loaders import MarketData, ReferenceData
from .model import Book, Item, Step, worst

#: The trading post takes 5% on listing and 10% on sale, each at least 1c.
#: Applied here, once, at the edge definition - never at a call site.
LISTING_FEE = 0.05
EXCHANGE_FEE = 0.10
COIN_CURRENCY_ID = 1
MAX_DEPTH = 8


def net_after_fees(unit_price: int) -> int:
    """What one unit sold at ``unit_price`` actually pays out."""
    listing = max(1, round(unit_price * LISTING_FEE))
    exchange = max(1, round(unit_price * EXCHANGE_FEE))
    return max(0, int(unit_price) - listing - exchange)


@dataclass
class ValueResult:
    item: Item
    quantity: int
    total: int | None
    confidence: str
    steps: list[Step]
    recommendation: str
    tradable: bool
    tradable_reason: str
    list_estimate: int | None = None     # projected: list at the current lowest sell, after fees
    vendor_total: int | None = None
    book: Book | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def per_unit(self) -> float | None:
        return None if self.total is None or not self.quantity else self.total / self.quantity


@dataclass
class CostResult:
    item: Item
    quantity: int
    total: int | None
    confidence: str
    method: str                     # tp_buy | craft | unknown
    steps: list[Step]
    alternatives: list[Step] = field(default_factory=list)
    craft_time_ms: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def per_unit(self) -> float | None:
        return None if self.total is None or not self.quantity else self.total / self.quantity


class Graph:
    def __init__(self, reference: ReferenceData, market: MarketData, *, max_depth: int = MAX_DEPTH) -> None:
        self.reference = reference
        self.market = market
        self.max_depth = max_depth
        self._cost_memo: dict[tuple[int, int], CostResult] = {}

    # ------------------------------------------------------------ legality --

    def tradable(self, item: Item) -> tuple[bool, str]:
        """Can this item legally cross the trading post, and if not, why."""
        if item.bound:
            return False, "account bound - it cannot be listed on the trading post"
        if item.id in self.reference.blacklist:
            return False, "the API lists it on the trading post, but it is not actually tradable (gw2efficiency blacklist)"
        if not self.market.has_prices:
            return False, "no market snapshot has been recorded yet - start the market recorder"
        if item.id not in self.market.tradable:
            return False, "not on the trading post"
        return True, "tradable"

    # --------------------------------------------------------------- value --

    def value(self, item: Item, quantity: int) -> ValueResult:
        """Max net gold for ``quantity`` units realised now."""
        quantity = max(1, int(quantity))
        ok, reason = self.tradable(item)
        steps: list[Step] = []
        notes: list[str] = []
        vendor_total = None if item.no_sell or item.vendor_value <= 0 else item.vendor_value * quantity
        book = self.market.book(item.id) if ok else None

        if ok and book is None:
            if self.market.book_missing(item.id):
                note = "order-book depth is unknown: the last sweep asked for this item and it did not come back"
            else:
                note = "order-book depth has not been recorded for this item yet"
            steps.append(Step("unknown", item.id, item.name, quantity, None, "unknown", note))
            fallback = self._vendor_or_unsellable(item, quantity)
            steps.append(fallback)
            return ValueResult(item, quantity, None, "unknown", steps,
                               f"Unknown until depth is recorded. Vendor floor: {self._money(vendor_total)}.",
                               ok, reason, vendor_total=vendor_total, notes=[note])

        if not ok:
            fallback = self._vendor_or_unsellable(item, quantity)
            steps.append(fallback)
            total = fallback.total
            rec = (f"Not tradable ({reason}). Vendor it for {self._money(total)}." if total
                   else f"Not tradable ({reason}) and it cannot be vendored: no gold value.")
            return ValueResult(item, quantity, total, fallback.confidence, steps, rec, ok, reason,
                               vendor_total=vendor_total)

        assert book is not None
        remaining = quantity
        proceeds = 0
        sold = 0
        for tier in book.buys:
            if remaining == 0:
                break
            take = min(remaining, tier.quantity)
            proceeds += take * net_after_fees(tier.unit_price)
            remaining -= take
            sold += take
        if sold:
            steps.append(Step("tp_sell", item.id, item.name, sold, proceeds, "confirmed",
                              f"sold into {len([t for t in book.buys if t.quantity])} buy-order tier(s) after the 15% fee, "
                              f"best {self._money(book.best_buy)} each",
                              unit_price=proceeds / sold))
        total = proceeds
        confidence = "confirmed"
        if remaining:
            fallback = self._vendor_or_unsellable(item, remaining)
            steps.append(fallback)
            if fallback.total is not None:
                total += fallback.total
            confidence = worst(confidence, fallback.confidence) if fallback.kind == "unsellable" else confidence

        list_estimate = None
        if book.best_sell is not None:
            list_estimate = net_after_fees(max(1, book.best_sell - 1)) * quantity
        elif book.buys:
            notes.append("no sell listings at all - a rare item or a thin market")

        if sold and remaining and vendor_total is not None:
            rec = (f"Sell {sold:,} into buy orders ({self._money(proceeds)}), vendor the remaining "
                   f"{remaining:,} ({self._money(item.vendor_value * remaining)}). The buy orders run out.")
        elif sold and remaining:
            rec = f"Sell {sold:,} into buy orders ({self._money(proceeds)}); the remaining {remaining:,} have no bid and cannot be vendored."
        elif sold:
            rec = f"Sell all {sold:,} into buy orders now for {self._money(proceeds)}."
        else:
            rec = (f"No buy orders at all. Vendor for {self._money(vendor_total)}." if vendor_total
                   else "No buy orders and no vendor value: nothing realisable now.")
        if list_estimate is not None and total is not None and list_estimate > total:
            rec += (f" Listing at {self._money(book.best_sell - 1)} would net about {self._money(list_estimate)} "
                    f"if it sells - not guaranteed, and slower.")
        return ValueResult(item, quantity, total, confidence, steps, rec, ok, reason,
                           list_estimate=list_estimate, vendor_total=vendor_total, book=book, notes=notes)

    def _vendor_or_unsellable(self, item: Item, quantity: int) -> Step:
        if item.no_sell or item.vendor_value <= 0:
            return Step("unsellable", item.id, item.name, quantity, 0, "confirmed",
                        "cannot be sold to a vendor (NoSell flag / no vendor value)")
        return Step("vendor_sell", item.id, item.name, quantity, item.vendor_value * quantity, "confirmed",
                    f"vendor pays {self._money(item.vendor_value)} each", unit_price=float(item.vendor_value))

    # ---------------------------------------------------------------- cost --

    def cost(self, item: Item, quantity: int) -> CostResult:
        """Cheapest known way to obtain ``quantity`` units."""
        quantity = max(1, int(quantity))
        self._preload_books(item, quantity)
        return self._cost(item, quantity, depth=0, stack=frozenset())

    def _preload_books(self, item: Item, quantity: int) -> None:
        """One pass over the listings for every item the recipe tree can touch."""
        wanted: set[int] = set()
        stack = [(item.id, 0)]
        seen: set[int] = set()
        while stack:
            item_id, depth = stack.pop()
            if item_id in seen or depth > self.max_depth:
                continue
            seen.add(item_id)
            wanted.add(item_id)
            for recipe in self.reference.recipes_by_output.get(item_id, ()):
                for ingredient in recipe.ingredients:
                    if ingredient.kind == "Item":
                        stack.append((ingredient.id, depth + 1))
        self.market.ensure_books(wanted)

    def _cost(self, item: Item, quantity: int, *, depth: int, stack: frozenset[int]) -> CostResult:
        key = (item.id, quantity)
        if key in self._cost_memo:
            return self._cost_memo[key]

        options: list[tuple[Step, int]] = []      # (step, craft_time_ms)
        notes: list[str] = []

        buy = self._buy_step(item, quantity)
        if buy is not None:
            options.append((buy, 0))
        else:
            ok, reason = self.tradable(item)
            notes.append(f"cannot be bought on the trading post: {reason}")

        if item.id in stack:
            notes.append("crafting loop detected; not followed")
        elif depth >= self.max_depth:
            notes.append(f"recipe tree deeper than {self.max_depth} steps; not followed")
        else:
            for recipe in self.reference.recipes_by_output.get(item.id, ()):
                step, time_ms = self._craft_step(item, quantity, recipe, depth=depth, stack=stack | {item.id})
                options.append((step, time_ms))

        if not options:
            step = Step("unknown", item.id, item.name, quantity, None, "unknown",
                        "no known way to obtain this (vendor purchases and Mystic Forge recipes are not loaded yet)")
            result = CostResult(item, quantity, None, "unknown", "unknown", [step], notes=notes)
            self._cost_memo[key] = result
            return result

        known = [o for o in options if o[0].total is not None and o[0].confidence != "unknown"]
        if known:
            best, time_ms = min(known, key=lambda o: o[0].total)  # type: ignore[arg-type]
        else:
            best, time_ms = min(options, key=lambda o: (o[0].total is None, o[0].total or 0))
        alternatives = [o[0] for o in options if o[0] is not best]
        result = CostResult(item, quantity, best.total, best.confidence, best.kind, [best],
                            alternatives=alternatives, craft_time_ms=time_ms, notes=notes)
        self._cost_memo[key] = result
        return result

    def _buy_step(self, item: Item, quantity: int) -> Step | None:
        ok, _ = self.tradable(item)
        if not ok:
            return None
        book = self.market.book(item.id)
        if book is None:
            note = ("depth unknown: the last sweep asked for this item and it did not come back"
                    if self.market.book_missing(item.id) else "depth not recorded yet")
            price = self.market.prices.get(item.id)
            if price is not None and price.sell_price is not None:
                return Step("tp_buy", item.id, item.name, quantity, price.sell_price * quantity, "estimated",
                            f"{note}; using the lowest listing price of {self._money(price.sell_price)} "
                            f"without knowing how many are there", unit_price=float(price.sell_price))
            return Step("unknown", item.id, item.name, quantity, None, "unknown", note)
        remaining = quantity
        spent = 0
        bought = 0
        for tier in book.sells:
            if remaining == 0:
                break
            take = min(remaining, tier.quantity)
            spent += take * tier.unit_price
            remaining -= take
            bought += take
        if bought == 0:
            return Step("unknown", item.id, item.name, quantity, None, "unknown", "nothing is listed for sale")
        if remaining:
            return Step("tp_buy", item.id, item.name, quantity, None, "unknown",
                        f"only {bought:,} are listed at any price ({self._money(spent)} for those); "
                        f"the other {remaining:,} cannot be bought right now", unit_price=spent / bought)
        return Step("tp_buy", item.id, item.name, quantity, spent, "confirmed",
                    f"bought up the sell listings, lowest {self._money(book.best_sell)} each",
                    unit_price=spent / bought)

    def _craft_step(self, item: Item, quantity: int, recipe: Any, *, depth: int, stack: frozenset[int]) -> tuple[Step, int]:
        runs = math.ceil(quantity / recipe.output_count)
        children: list[Step] = []
        total = 0
        confidence = "confirmed"
        time_ms = recipe.time_ms * runs
        for ingredient in recipe.ingredients:
            needed = ingredient.count * runs
            if ingredient.kind == "Item":
                child_item = self.reference.items.get(ingredient.id)
                if child_item is None:
                    child = Step("unknown", ingredient.id, f"item {ingredient.id}", needed, None, "unknown",
                                 "not in the item data")
                else:
                    sub = self._cost(child_item, needed, depth=depth + 1, stack=stack)
                    child = Step(sub.method, child_item.id, child_item.name, needed, sub.total, sub.confidence,
                                 sub.steps[0].note if sub.steps else "", children=list(sub.steps[0].children) if sub.steps else [])
                    child.unit_price = sub.per_unit
                    time_ms += sub.craft_time_ms
            elif ingredient.kind == "Currency":
                if ingredient.id == COIN_CURRENCY_ID:
                    child = Step("currency", None, "Coin", needed, needed, "confirmed", "paid in gold")
                else:
                    name = self.reference.currencies.get(ingredient.id, f"currency {ingredient.id}")
                    child = Step("currency", None, name, needed, None, "unknown",
                                 f"needs {needed:,} {name}; how to value that currency is not decided yet")
            else:
                child = Step("unknown", ingredient.id, f"{ingredient.kind} {ingredient.id}", needed, None, "unknown",
                             "guild upgrades are not modelled")
            children.append(child)
            if child.total is None:
                confidence = "unknown"
            else:
                total += child.total
            confidence = worst(confidence, child.confidence)
        produced = runs * recipe.output_count
        note = (f"craft {runs:,}x ({recipe.type}, {', '.join(recipe.disciplines) or 'any'} {recipe.min_rating})"
                + (f", makes {produced:,}" if produced != quantity else ""))
        if "LearnedFromItem" in recipe.flags:
            note += "; recipe must be learned first"
        step = Step("craft", item.id, item.name, quantity, None if confidence == "unknown" else total, confidence,
                    note, children=children)
        if step.total is not None and quantity:
            step.unit_price = step.total / quantity
        return step, time_ms

    # ---------------------------------------------------------------- misc --

    @staticmethod
    def _money(copper: int | float | None) -> str:
        from .model import format_gold
        return format_gold(copper)

    def freshness(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        return {**self.market.ages(now), "game_build": self.market.game_build, "versions": self.reference.versions}


__all__ = ["Graph", "ValueResult", "CostResult", "net_after_fees", "LISTING_FEE", "EXCHANGE_FEE"]
