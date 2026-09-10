"""Valuation and cost over the confirmed edges, made personal by account state.

    value(node, quantity) = max over legal outgoing edges of net_gold(edge, quantity)
    cost(node, quantity)  = min over legal incoming edges of gold_in(edge, quantity)

Both are functions of quantity, not scalars - the quartz lesson.  ``tp_sell``
is a cumulative walk down the buy orders; at volume it converges toward the
vendor price and "vendor these, don't list them" falls out on its own.
``tp_buy`` is the mirror image, up the sell listings.  ``craft`` recurses
through the recipe tree with a depth bound and a memo.

With an :class:`AccountState` the graph becomes personal (scope spec §7.5):

* what you already own is set against every need first, through one ledger
  for the whole walk so the same stack is never counted twice;
* a crafting step names who can do it, or says who is closest and how far;
* a recipe that must be learned is checked against the account's unlocks;
* a currency ingredient is covered from the wallet where it can be;
* daily-limited crafts say how many days they take.

Constraints that fail never delete an edge - the step stays, marked
``blocked`` with its remedy, and is chosen only when nothing unblocked exists.
Confidence propagates as the *minimum* along a route.
"""

from __future__ import annotations

import datetime as _dt
import math
from dataclasses import dataclass, field
from typing import Any

from ..account import AccountState, slug
from .loaders import MarketData, ReferenceData
from .model import Book, Item, Recipe, Step, worst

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
    owned: int = 0
    owned_note: str = ""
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
    method: str                     # tp_buy | craft | owned | unknown
    steps: list[Step]
    alternatives: list[Step] = field(default_factory=list)
    craft_time_ms: int = 0
    gated_days: int = 0
    have: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def per_unit(self) -> float | None:
        shortfall = self.quantity - self.have
        return None if self.total is None or shortfall <= 0 else self.total / shortfall

    @property
    def blocked(self) -> str | None:
        return self.steps[0].blocked if self.steps else None


class _Ledger:
    """What is still available to set against needs during one walk."""

    def __init__(self, account: AccountState | None) -> None:
        self.items: dict[int, int] = {i: h.total for i, h in account.holdings.items()} if account else {}
        self.wallet: dict[int, int] = dict(account.wallet) if account else {}
        self.gated: dict[int, int] = {}

    def snapshot(self) -> tuple[dict[int, int], dict[int, int], dict[int, int]]:
        return dict(self.items), dict(self.wallet), dict(self.gated)

    def restore(self, saved: tuple[dict[int, int], dict[int, int], dict[int, int]]) -> None:
        self.items, self.wallet, self.gated = dict(saved[0]), dict(saved[1]), dict(saved[2])

    def take_item(self, item_id: int, need: int) -> int:
        available = self.items.get(item_id, 0)
        taken = min(need, available)
        if taken:
            self.items[item_id] = available - taken
        return taken

    def take_currency(self, currency_id: int, need: int) -> int:
        available = self.wallet.get(currency_id, 0)
        taken = min(need, available)
        if taken:
            self.wallet[currency_id] = available - taken
        return taken


class Graph:
    def __init__(self, reference: ReferenceData, market: MarketData, account: AccountState | None = None,
                 *, max_depth: int = MAX_DEPTH) -> None:
        self.reference = reference
        self.market = market
        self.account = account if (account is not None and account.loaded) else None
        self.max_depth = max_depth
        self._cost_memo: dict[tuple[int, int], CostResult] = {}
        self._ledger = _Ledger(None)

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
        owned, owned_note = self._owned(item)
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
                               ok, reason, vendor_total=vendor_total, owned=owned, owned_note=owned_note, notes=[note])

        if not ok:
            fallback = self._vendor_or_unsellable(item, quantity)
            steps.append(fallback)
            total = fallback.total
            rec = (f"Not tradable ({reason}). Vendor it for {self._money(total)}." if total
                   else f"Not tradable ({reason}) and it cannot be vendored: no gold value.")
            return ValueResult(item, quantity, total, fallback.confidence, steps, rec, ok, reason,
                               vendor_total=vendor_total, owned=owned, owned_note=owned_note)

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
                           list_estimate=list_estimate, vendor_total=vendor_total, book=book,
                           owned=owned, owned_note=owned_note, notes=notes)

    def _owned(self, item: Item) -> tuple[int, str]:
        if self.account is None:
            return 0, ""
        holding = self.account.holdings.get(item.id)
        if holding is None or holding.total <= 0:
            return 0, "you hold none"
        return holding.total, f"you hold {holding.describe()}"

    def _vendor_or_unsellable(self, item: Item, quantity: int) -> Step:
        if item.no_sell or item.vendor_value <= 0:
            return Step("unsellable", item.id, item.name, quantity, 0, "confirmed",
                        "cannot be sold to a vendor (NoSell flag / no vendor value)")
        return Step("vendor_sell", item.id, item.name, quantity, item.vendor_value * quantity, "confirmed",
                    f"vendor pays {self._money(item.vendor_value)} each", unit_price=float(item.vendor_value))

    # ---------------------------------------------------------------- cost --

    def cost(self, item: Item, quantity: int) -> CostResult:
        """Cheapest known way to obtain ``quantity`` units, what you own set against it first."""
        quantity = max(1, int(quantity))
        self._preload_books(item, quantity)
        self._ledger = _Ledger(self.account)
        result = self._cost(item, quantity, depth=0, stack=frozenset())
        result.gated_days = max(self._ledger.gated.values(), default=0)
        return result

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

    def _cost(self, item: Item, need: int, *, depth: int, stack: frozenset[int]) -> CostResult:
        key = (item.id, need)
        if self.account is None and key in self._cost_memo:
            return self._cost_memo[key]

        have = self._ledger.take_item(item.id, need)
        shortfall = need - have
        owned_note = ""
        if self.account is not None:
            holding = self.account.holdings.get(item.id)
            owned_note = f"you have {holding.describe()}" if holding and holding.total else "you have none"
        if shortfall == 0:
            step = Step("owned", item.id, item.name, need, 0, "confirmed",
                        f"{owned_note}; nothing to obtain", have=have)
            result = CostResult(item, need, 0, "confirmed", "owned", [step], have=have)
            return result

        options: list[tuple[Step, int]] = []      # (step, craft_time_ms)
        states: list[Any] = []
        notes: list[str] = []
        before = self._ledger.snapshot()

        buy = self._buy_step(item, shortfall)
        if buy is not None:
            options.append((buy, 0))
            states.append(self._ledger.snapshot())
        else:
            ok, reason = self.tradable(item)
            notes.append(f"cannot be bought on the trading post: {reason}")
        self._ledger.restore(before)

        if item.id in stack:
            notes.append("crafting loop detected; not followed")
        elif depth >= self.max_depth:
            notes.append(f"recipe tree deeper than {self.max_depth} steps; not followed")
        else:
            for recipe in self.reference.recipes_by_output.get(item.id, ()):
                self._ledger.restore(before)
                step, time_ms = self._craft_step(item, shortfall, recipe, depth=depth, stack=stack | {item.id})
                options.append((step, time_ms))
                states.append(self._ledger.snapshot())
        self._ledger.restore(before)

        if not options:
            step = Step("unknown", item.id, item.name, need, None, "unknown",
                        "no known way to obtain this (vendor purchases and Mystic Forge recipes are not loaded yet)",
                        have=have)
            return CostResult(item, need, None, "unknown", "unknown", [step], have=have, notes=notes)

        def rank(option: tuple[Step, int]) -> tuple[int, int, int]:
            step = option[0]
            known = step.total is not None and step.confidence != "unknown"
            return (0 if known and not step.blocked else 1 if known else 2, step.total or 0, option[1])

        best_index = min(range(len(options)), key=lambda i: rank(options[i]))
        best, time_ms = options[best_index]
        self._ledger.restore(states[best_index])
        best.quantity = need
        best.have = have
        if have:
            best.note = f"{owned_note}; obtaining the other {shortfall:,}: {best.note}"
        alternatives = [o[0] for i, o in enumerate(options) if i != best_index]
        result = CostResult(item, need, best.total, best.confidence, best.kind, [best],
                            alternatives=alternatives, craft_time_ms=time_ms, have=have, notes=notes)
        if self.account is None:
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

    def _craft_step(self, item: Item, quantity: int, recipe: Recipe, *, depth: int,
                    stack: frozenset[int]) -> tuple[Step, int]:
        runs = math.ceil(quantity / recipe.output_count)
        children: list[Step] = []
        total = 0
        confidence = "confirmed"
        time_ms = recipe.time_ms * runs
        blocked: list[str] = []
        crafter: str | None = None

        # Who can craft it - scope spec §7.5: never a requirement without how to meet it.
        requirement = f"{'/'.join(recipe.disciplines) or 'any discipline'} {recipe.min_rating}"
        if self.account is not None and recipe.disciplines:
            able = self.account.crafters(recipe.disciplines, recipe.min_rating)
            if able:
                character, discipline, rating = able[0]
                crafter = f"{character.name} ({discipline} {rating})"
            else:
                closest = self.account.closest_crafter(recipe.disciplines)
                if closest is None:
                    blocked.append(f"no character has {requirement}")
                else:
                    character, discipline, rating = closest
                    blocked.append(f"no character has {requirement}; closest is {character.name} "
                                   f"({discipline} {rating}, {recipe.min_rating - rating} short)")
        if "LearnedFromItem" in recipe.flags:
            if self.account is None:
                pass
            elif recipe.id not in self.account.known_recipes:
                blocked.append("the recipe is not unlocked on this account - it must be learned from its recipe sheet first")

        for ingredient in recipe.ingredients:
            needed = ingredient.count * runs
            if ingredient.kind == "Item":
                child_item = self.reference.items.get(ingredient.id)
                if child_item is None:
                    child = Step("unknown", ingredient.id, f"item {ingredient.id}", needed, None, "unknown",
                                 "not in the item data")
                else:
                    sub = self._cost(child_item, needed, depth=depth + 1, stack=stack)
                    first = sub.steps[0] if sub.steps else None
                    child = Step(sub.method, child_item.id, child_item.name, needed, sub.total, sub.confidence,
                                 first.note if first else "", children=list(first.children) if first else [],
                                 have=sub.have, blocked=first.blocked if first else None,
                                 crafter=first.crafter if first else None)
                    child.unit_price = sub.per_unit
                    time_ms += sub.craft_time_ms
            elif ingredient.kind == "Currency":
                if ingredient.id == COIN_CURRENCY_ID:
                    child = Step("currency", None, "Coin", needed, needed, "confirmed", "paid in gold")
                else:
                    name = self.reference.currencies.get(ingredient.id, f"currency {ingredient.id}")
                    covered = self._ledger.take_currency(ingredient.id, needed) if self.account is not None else 0
                    if covered == needed:
                        child = Step("currency", None, name, needed, 0, "confirmed",
                                     f"paid from your wallet ({self.account.wallet.get(ingredient.id, 0):,} {name} there)",
                                     have=covered)
                    elif self.account is not None:
                        child = Step("currency", None, name, needed, None, "unknown",
                                     f"needs {needed:,} {name}; you have {covered:,}; how to value the other "
                                     f"{needed - covered:,} is not decided yet", have=covered)
                    else:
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
            if child.blocked and not blocked:
                blocked.append(f"{child.name}: {child.blocked}")

        produced = runs * recipe.output_count
        note = f"craft {runs:,}x ({recipe.type}, {requirement})" + (f", makes {produced:,}" if produced != quantity else "")
        if crafter:
            note += f"; {crafter} can do it"
        if "LearnedFromItem" in recipe.flags and not any("not unlocked" in b for b in blocked):
            note += "; recipe must be learned (it is)" if self.account is not None else "; recipe must be learned first"
        if self.reference.daily_gated(item):
            self._ledger.gated[item.id] = self._ledger.gated.get(item.id, 0) + runs
            note += f"; daily-limited: {runs:,} day(s)"
            if self.account is not None and slug(item.name) in self.account.daily_done:
                note += " (today's is already done)"
        step = Step("craft", item.id, item.name, quantity, None if confidence == "unknown" else total, confidence,
                    note, children=children, blocked="; ".join(blocked) or None, crafter=crafter)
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
        out: dict[str, Any] = {**self.market.ages(now), "game_build": self.market.game_build,
                               "versions": self.reference.versions}
        if self.account is not None:
            out.update(self.account.ages(now))
        return out


__all__ = ["Graph", "ValueResult", "CostResult", "net_after_fees", "LISTING_FEE", "EXCHANGE_FEE"]
