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
  for the whole walk so the same stack is never counted twice - and it is
  priced twice: **gold** (nothing) and **opportunity** (what those materials
  would fetch if sold, from the value model), because the owner asked for
  both numbers, with the recommendation ranked on the second;
* a crafting step names who can do it - active discipline first, then one
  who could swap it in at a crafting station, then who is closest and how far;
* a recipe that must be learned is checked against the account's unlocks;
* a currency ingredient is covered from the wallet where it can be;
* daily-limited crafts say how many days they take and which item sets it.

An account area that was not observed is *unknown*, never zero: "wallet not
recorded since 09:51, cannot say".  Constraints that fail never delete an
edge - the step stays, marked ``blocked`` with its remedy, and is chosen only
when nothing unblocked exists.  Confidence propagates as the minimum.
"""

from __future__ import annotations

from ..words import counted

from decimal import Decimal as _Decimal, ROUND_HALF_UP as _ROUND_HALF_UP

import datetime as _dt
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from gw2api.observability import get_logger

from ..account import AccountState
from .curated import COIN, ForgeRecipe, MysticCraftingData, VendorOffer, pace_of
from .currencies import CurrencyRates
from .drops import ContainerDistribution, DropResearch, UNLOCK_NOTE
from .gates import read as read_gate, shut_now
from .pact import PactSupply
from .gw2app_data import Gw2AppData
from .loaders import MarketData, ReferenceData, book_marks_read, books_read, noted, prices_read
from ..everywhere import NOT_KNOWN_COST  # the words live in the one lookup (block 14, 4d)
from .model import Book, Item, Recipe, Step, worst
from .places import Places
from .research import ForgeResearch
from .salvage import SalvageDistribution, SalvageResearch

#: The trading post takes 5% on listing and 10% on sale, each at least 1c.
#: Applied here, once, at the edge definition - never at a call site.
#: Rounding a fee: to the nearest copper, half up, because banker's rounding
#: on money surprises anybody who checks a figure by hand.
_decimal = _Decimal
_ONE = _Decimal(1)
_HALF_UP = _ROUND_HALF_UP

LISTING_FEE = 0.05
EXCHANGE_FEE = 0.10
COIN_CURRENCY_ID = 1
GEM_CURRENCY_ID = 4
MAX_DEPTH = 8
#: Containers inside containers inside containers: how far the value walk follows.
OPEN_DEPTH = 3
#: On the cost side an "open" route is offered only near the top of the tree,
#: and only for the few best-yielding obtainable containers.
OPEN_COST_DEPTH = 1
OPEN_CANDIDATES = 6
#: On the value side, how many recipes that consume an item are tried (best-priced outputs first).
CRAFT_CANDIDATES = 6
#: ...and how many recipes are tried at most to find that many that can be priced.
CRAFT_TRIES = 24


def _fee(gross: int, rate: float) -> int:
    """One fee off a whole sale, rounded to the nearest copper, never under one.

    The wiki gives the two percentages, says they are "based on the total sale
    price", and says each "has a minimum of 1 copper".  It says nothing about
    which way a fraction of a copper goes, so it is rounded to the nearest and
    said here rather than assumed somewhere else.  Half is rounded up, not to
    the even copper, because banker's rounding on money surprises everybody who
    checks it by hand.
    """
    return max(1, int(_decimal(gross * rate).quantize(_ONE, rounding=_HALF_UP)))


def net_of_a_sale(unit_price: int, quantity: int = 1) -> int:
    """What a whole sale pays out: the one arithmetic for a recorded sale.

    The trading post takes 5% when the thing is listed and 10% more when it
    sells, and the wiki says both are "based on the total sale price" - the
    whole listing, not each unit in it.  Twenty at 5s 22c is 1g 04s 40c, less
    5s 22c and 10s 44c, so 88s 74c arrives.

    Every recorded sale goes through here, on the Drops tab and on the Item
    screen alike, which is the point of it: the same sale used to print
    88s 74c on one screen and 88s 80c on the other, because one netted the
    whole sale and the other netted a unit and multiplied.

    ``net_after_fees`` below is the other question and keeps its own arithmetic:
    walking a book of buy orders, where each level really is a separate sale at
    its own price, so each level is netted on its own.
    """
    gross = max(0, int(unit_price)) * max(0, int(quantity))
    if gross <= 0:
        return 0
    return max(0, gross - _fee(gross, LISTING_FEE) - _fee(gross, EXCHANGE_FEE))


def listing_fee(unit_price: int, quantity: int = 1) -> int:
    """What was taken from the wallet the moment this listing went up.

    Off the whole listing, like the rest: the wiki says the fee is "immediately
    taken from your wallet when you list or instantly sell an item".
    """
    gross = max(0, int(unit_price)) * max(0, int(quantity))
    return _fee(gross, LISTING_FEE) if gross > 0 else 0


def net_after_fees(unit_price: int) -> int:
    """What one unit sold at ``unit_price`` pays out, netted on its own.

    For an estimate that walks a book of buy orders: each price level is its own
    sale, so each is netted on its own and the levels are added up.  A recorded
    sale is not this - it is one sale at one price, and it goes through
    ``net_of_a_sale`` above.
    """
    return max(0, int(unit_price) - _fee(int(unit_price), LISTING_FEE)
               - _fee(int(unit_price), EXCHANGE_FEE))


def share_of_a_sale(total: int, units: int, taken_before: int, take: int) -> int:
    """One slice's share of a whole-sale figure, so the slices add back to it.

    A sale of twenty may be matched against three different lots it was bought
    in, and each lot wants its share of what the sale netted.  Worked out as the
    difference between two running totals, so the shares always sum to the whole
    and never to a copper more or less.
    """
    if units <= 0 or total == 0:
        return 0
    before = total * taken_before // units
    after = total * (taken_before + take) // units
    return after - before


@dataclass
class OpenValue:
    """What opening a container is expected to give, priced through the value model."""

    openings: int
    total: int | None            # gold from every priced content (keys netted off when priced)
    confidence: str
    lines: list[Step]            # one per content, biggest first; an unpriced one has total None
    in_kind: list[str]           # account-bound outputs, per opening, with their redemption value
    unpriced: list[str]          # what could not be priced, and why
    sample: int                  # recorded openings behind the estimate (0 for a published table)
    source: str
    level_note: str
    key_steps: list[Step]
    notes: list[str]
    usable: bool                 # can stand as the item's value (nothing required is unpriced)
    blocking: list[str] = field(default_factory=list)   # why it cannot stand as the value

    @property
    def per_opening(self) -> float | None:
        return None if self.total is None or not self.openings else self.total / self.openings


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
    method: str = "tp_sell"              # tp_sell | vendor_sell | unsellable | open | redeem | unknown
    opened: OpenValue | None = None      # what opening would give, whether or not it won
    alternatives: list[Step] = field(default_factory=list)
    salvage_held: Step | None = None     # the best salvage result with a kit the account holds, when the best kit is not held
    losing: str | None = None            # a road to gold exists but loses money at today's prices (its note)

    @property
    def per_unit(self) -> float | None:
        return None if self.total is None or not self.quantity else self.total / self.quantity


@dataclass
class Fastest:
    """The quickest known route when it is not the cheapest: shown beneath it."""

    step: Step
    time_ms: int
    days: int
    extra: int | None          # true cost above the cheapest route's

    @property
    def describe_time(self) -> str:
        if self.days:
            return f"about {counted(self.days, 'day')}"
        minutes = self.time_ms / 60000
        return "under a minute" if minutes < 1 else f"about {counted(round(minutes), 'minute')}"


@dataclass
class CostResult:
    item: Item
    quantity: int
    total: int | None                    # gold to pay
    confidence: str
    method: str                          # tp_buy | craft | owned | unknown
    steps: list[Step]
    alternatives: list[Step] = field(default_factory=list)
    craft_time_ms: int = 0
    gated_days: int = 0
    gated_by: str | None = None
    fastest: Fastest | None = None
    owned_vendored: bool = False         # the owned units can only be vendored, not sold
    owned_verb: str = "if sold"          # how the owned units would be realised: if sold / vendored / opened / used
    pays_for_itself: bool = False        # true cost below zero: the by-products outweigh the inputs
    have: int = 0
    opportunity: int | None = None       # owned materials the route uses up, valued as if sold
    owned_opportunity: int | None = None # the finished units you already have, valued as if sold
    owned_unsellable: bool = False       # ...or that cannot be sold at all
    opportunity_unknown: bool = False    # some used-up materials could not be valued
    recovered: int | None = None         # value that comes back along the route (forge failures)
    notes: list[str] = field(default_factory=list)

    @property
    def economic(self) -> int | None:
        """Gold plus what the route uses up, minus what comes back - the true cost of the shortfall."""
        if self.total is None:
            return None
        return self.total + (self.opportunity or 0) - (self.recovered or 0)

    @property
    def per_unit(self) -> float | None:
        shortfall = self.quantity - self.have
        return None if self.total is None or shortfall <= 0 else self.total / shortfall

    @property
    def blocked(self) -> str | None:
        return self.steps[0].blocked if self.steps else None


class _Ledger:
    """What is still available to set against needs during one walk."""

    def __init__(self, account: AccountState | None,
                 spoken_for: Mapping[int, int] | None = None) -> None:
        held = {i: h.total for i, h in account.holdings.items()} if account else {}
        if account is not None:
            # A ring on a character's finger and a legendary in the armory are
            # things he has: he can take them off and throw them in the forge.
            # Holdings leave them out because they cannot be *sold*, which is a
            # different question from whether a route can use them.
            for item_id in set(account.armory) | set(account.equipped):
                worn = account.owned_anywhere(int(item_id))
                if worn > held.get(int(item_id), 0):
                    held[int(item_id)] = worn
        if spoken_for:
            # Units another project is already holding are not on this project's
            # shelf.  Without this the same 1,396 Large Bones are promised twice
            # and both plans call the step done.
            held = {i: max(0, n - int(spoken_for.get(i, 0))) for i, n in held.items()}
        self.items: dict[int, int] = held
        self.wallet: dict[int, int] = dict(account.wallet) if account else {}
        #: key -> (days, label): every time-gated step met on the route.
        self.gated: dict[Any, tuple[int, str]] = {}

    def snapshot(self) -> tuple[dict[int, int], dict[int, int], dict[Any, tuple[int, str]]]:
        return dict(self.items), dict(self.wallet), dict(self.gated)

    def restore(self, saved: tuple[dict[int, int], dict[int, int], dict[Any, tuple[int, str]]]) -> None:
        self.items, self.wallet, self.gated = dict(saved[0]), dict(saved[1]), dict(saved[2])

    def available(self, item_id: int) -> int:
        return self.items.get(int(item_id), 0)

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


def _join_notes(*parts: str) -> str:
    """Two half-sentences into one, skipping whichever is missing."""
    return "; ".join(p for p in parts if p)


class Graph:
    def __init__(self, reference: ReferenceData, market: MarketData, account: AccountState | None = None,
                 *, curated: MysticCraftingData | None = None, places: Places | None = None,
                 research: ForgeResearch | None = None, drops: DropResearch | None = None,
                 promotions: Mapping[str, Mapping[str, Any]] | None = None,
                 salvage: SalvageResearch | None = None, currency_rates: CurrencyRates | None = None,
                 currency_overrides: Mapping[str, float] | None = None, pact: PactSupply | None = None,
                 gw2app: Gw2AppData | None = None,
                 vault: "VaultSeason | None" = None, yours: Any = None, disagreements: Any = None,
                 max_depth: int = MAX_DEPTH, journal: Path | None = None) -> None:
        self.salvage = salvage
        self.pact = pact
        #: The Wizard's Vault season, for the line that says "up to 20 a season".
        self.vault = vault
        self.gw2app = gw2app
        self.currency_rates = currency_rates
        self.currency_overrides = dict(currency_overrides or {})
        self._value_memo: dict[tuple[int, int, frozenset[int]], ValueResult] = {}
        self.journal = journal
        self.log = get_logger("graph")
        self.reference = reference
        self.market = market
        self.account = account if (account is not None and account.loaded) else None
        self.curated = curated
        #: Recipes the owner told Compass himself (compass/recipes.py).  Walked
        #: beside the addon database's, never instead of it.
        self.yours = yours
        #: Where the wiki or the addon now list something different from one of
        #: his, worked out when they were last adopted.  Shown, never acted on.
        self.disagreements = disagreements
        self.places = places
        self.research = research
        #: Output item name -> the floor, ceiling and expected yield of its
        #: Mystic Forge promotion.  Every other source carries the floor alone.
        self.promotions = dict(promotions or {})
        self.drops = drops
        self.max_depth = max_depth
        #: Units already claimed by a project served before this one.  Set by
        #: whoever is planning, cleared when it is done.  Only results that never
        #: touched the ledger are memoised, so this cannot leak between plans.
        self.spoken_for: dict[int, int] = {}
        self._cost_memo: dict[tuple[int, int], CostResult] = {}
        self._ledger = _Ledger(None)
        self._offers_costing: dict[int, tuple[VendorOffer, ...]] = {}
        self._value_books_for: set[int] = set()

    def again_with(self, *, market: MarketData | None = None,
                   account: "AccountState | None" = None) -> "Graph":
        """This graph with one part read again, and every other part the same object.

        A new graph rather than a change in place (step 6, block 6, section 1): a
        cost walk or a plan build holds the graph it started on, and swapping a
        part underneath it would leave half its answer worked out from prices
        that have gone.  The reference data, the research tables and the curated
        ones are read only and are shared; nothing costed is, because every memo
        was worked out from the part that has just moved.
        """
        made = Graph(self.reference, market if market is not None else self.market,
                     account if account is not None else self.account,
                     curated=self.curated, places=self.places, research=self.research,
                     promotions=self.promotions, drops=self.drops, salvage=self.salvage,
                     pact=self.pact, vault=self.vault, gw2app=self.gw2app,
                     currency_rates=self.currency_rates,
                     currency_overrides=self.currency_overrides,
                     yours=self.yours, disagreements=self.disagreements,
                     max_depth=self.max_depth, journal=self.journal)
        # The folder its reference data was read from goes with it (block 40, section 1c).
        if getattr(self, "reference_dir", ""):
            made.reference_dir = self.reference_dir
        return made

    def account_changed(self, account: "AccountState | None") -> None:
        """A newer read of the account.

        Every costed answer counted what he holds, so all of them go: a plan
        that still says "buy 250 mithril" after he has just mined them is worse
        than one that takes a moment to work out again.
        """
        self.account = account if (account is not None and account.loaded) else None
        self._cost_memo.clear()
        self._value_memo.clear()
        self.__dict__.get("_value_reads", {}).clear()
        self._ledger = _Ledger(self.account, self.spoken_for)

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
        """Max net gold for ``quantity`` units realised now: sold, vendored, opened
        (a container's expected contents through this same model) or redeemed (an
        account-bound token spent at a vendor for something that sells)."""
        self._preload_value_books(item)
        return self._value(item, max(1, int(quantity)), depth=0, stack=frozenset())

    def _value(self, item: Item, quantity: int, *, depth: int, stack: frozenset[int]) -> ValueResult:
        key = (item.id, quantity, stack)
        cached = self._value_memo.get(key)
        if cached is not None:
            # What it read when it was worked out, counted for whoever tracks now: a
            # currency walk that met a kept value said it spent no price (block 31, 5).
            reads = self.__dict__.get("_value_reads", {}).get(key)
            if reads is not None:
                noted(*reads)
            return cached
        with prices_read() as ids, books_read() as books, book_marks_read() as marks:
            result = self._value_uncached(item, quantity, depth=depth, stack=stack)
        self._value_memo[key] = result
        self.__dict__.setdefault("_value_reads", {})[key] = (frozenset(ids), dict(books), dict(marks))
        return result

    def _value_uncached(self, item: Item, quantity: int, *, depth: int, stack: frozenset[int]) -> ValueResult:
        ok, reason = self.tradable(item)
        steps: list[Step] = []
        notes: list[str] = []
        vendor_total = None if item.no_sell or item.vendor_value <= 0 else item.vendor_value * quantity
        owned, owned_note = self._owned(item)
        book = self.market.book(item.id) if ok else None
        opened = self._open_value(item, quantity, depth=depth, stack=stack)
        salvaged = self._salvage_value(item, quantity, depth=depth, stack=stack)

        if ok and book is None:
            if self.market.book_missing(item.id):
                note = "order-book depth is unknown: the last sweep asked for this item and it did not come back"
            else:
                note = "order-book depth has not been recorded for this item yet"
            steps.append(Step("unknown", item.id, item.name, quantity, None, "unknown", note))
            fallback = self._vendor_or_unsellable(item, quantity)
            steps.append(fallback)
            result = ValueResult(item, quantity, None, "unknown", steps,
                                 f"Unknown until depth is recorded. Vendor floor: {self._money(vendor_total)}.",
                                 ok, reason, vendor_total=vendor_total, owned=owned, owned_note=owned_note, notes=[note],
                                 method="unknown", opened=opened)
            return self._prefer_opening(result, opened, salvaged)

        if not ok:
            fallback = self._vendor_or_unsellable(item, quantity)
            steps.append(fallback)
            total = fallback.total
            rec = (f"Not tradable ({reason}). Vendor it for {self._money(total)}." if total
                   else f"Not tradable ({reason}) and it cannot be vendored: no gold value.")
            result = ValueResult(item, quantity, total, fallback.confidence, steps, rec, ok, reason,
                                 vendor_total=vendor_total, owned=owned, owned_note=owned_note,
                                 method=fallback.kind, opened=opened)
            ways = [w for w in (self._redeem_value(item, quantity, depth=depth, stack=stack),
                                self._use_value(item, quantity, depth=depth, stack=stack),
                                self._craft_value(item, quantity, depth=depth, stack=stack),
                                self._forge_value(item, quantity, depth=depth, stack=stack)) if w is not None]
            losing = [w for w in ways if "loses money at today's prices" in (w.note or "")]
            ways = [w for w in ways if w not in losing]
            if losing:
                result.losing = losing[0].note
                result.notes.append(f"a road to gold exists but loses money at today's prices: {losing[0].note}")
            ways.sort(key=lambda w: (w.blocked is not None, -(w.total or 0)))
            if ways and ways[0].blocked is None and (result.total is None or (ways[0].total or 0) > result.total):
                best_way = ways[0]
                result.alternatives = result.steps + ways[1:]
                result.steps = [best_way]
                result.total = best_way.total
                result.confidence = best_way.confidence
                result.method = best_way.kind
                result.recommendation = f"Not tradable ({reason}). Best use: {best_way.note}."
            elif ways:
                result.alternatives = ways
            return self._prefer_opening(result, opened, salvaged)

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
        # The whole side's tiers: the recorded ones with units, and the ones past
        # the recorded top (block 18, section 2), so the count reads as it did.
        tiers = len([t for t in book.buys if t.quantity]) + book.buys_beyond.levels
        deeper = book.deeper("buys", remaining)
        if deeper:
            notes.append(deeper)
        if sold:
            steps.append(Step("tp_sell", item.id, item.name, sold, proceeds, "confirmed",
                              f"sold into {counted(tiers, 'buy-order tier')} after the 15% fee, "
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
                   f"{remaining:,} ({self._money(item.vendor_value * remaining)}). "
                   + (f"{deeper[0].upper()}{deeper[1:]}." if deeper else "The buy orders run out."))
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
        result = ValueResult(item, quantity, total, confidence, steps, rec, ok, reason,
                             list_estimate=list_estimate, vendor_total=vendor_total, book=book,
                             owned=owned, owned_note=owned_note, notes=notes,
                             method="tp_sell" if sold else steps[-1].kind, opened=opened)
        return self._prefer_opening(result, opened, salvaged)

    def _prefer_opening(self, result: ValueResult, opened: OpenValue | None, salvaged: Step | None = None) -> ValueResult:
        """Opening or salvaging wins when what comes out beats selling or vendoring as is."""
        result = self._prefer_salvaging(result, salvaged)
        if opened is None:
            return result
        if opened.total is not None and opened.usable and (result.total is None or opened.total > result.total):
            sold = result.total
            step = Step("open", result.item.id, result.item.name, result.quantity, opened.total, opened.confidence,
                        f"opened: contents worth about {self._money(opened.total)}"
                        + (f" ({self._money(opened.per_opening)} per opening)" if result.quantity > 1 else "")
                        + f", {opened.source}", children=list(opened.lines) + list(opened.key_steps))
            result.alternatives = result.steps + result.alternatives
            result.steps = [step]
            result.total = opened.total
            result.confidence = worst(result.confidence if sold is not None else "confirmed", opened.confidence)
            result.method = "open"
            against = (f" against {self._money(sold)} sold unopened" if sold else "")
            result.recommendation = (f"Open {'it' if result.quantity == 1 else 'them'}: contents worth about "
                                     f"{self._money(opened.total)}{against}.")
            if opened.unpriced:
                result.recommendation += " Some contents are not priced (listed below)."
        elif opened.total is not None and opened.usable and opened.total < 0:
            result.notes.append(f"opening would lose about {self._money(-opened.total)} once what it needs is paid for "
                                f"({'; '.join(k.note for k in opened.key_steps)[:160]}), so keep it closed")
        elif opened.total is not None and opened.usable:
            result.notes.append(f"opening instead would give about {self._money(opened.total)} - less than "
                                f"{self._money(result.total)}, so keep it closed")
        elif opened.total is not None:
            result.notes.append(f"opening would give contents worth about {self._money(opened.total)}, "
                                f"but {'; '.join(opened.blocking) or 'something it needs is not priced'}")
        else:
            result.notes.append("opening it: " + ("; ".join(opened.unpriced[:3]) if opened.unpriced else "nothing could be priced"))
        return result

    def _prefer_salvaging(self, result: ValueResult, salvaged: Step | None) -> ValueResult:
        if salvaged is None:
            return result
        held_step = next((c for c in salvaged.children if c.kind == "salvage_held"), None)
        if held_step is not None:
            salvaged.children = [c for c in salvaged.children if c.kind != "salvage_held"]
            result.salvage_held = held_step
        if salvaged.total is not None and (result.total is None or salvaged.total > result.total):
            sold = result.total
            result.alternatives = result.steps + result.alternatives
            result.steps = [salvaged]
            result.total = salvaged.total
            result.confidence = worst(result.confidence if sold is not None else "confirmed", salvaged.confidence)
            result.method = "salvage"
            against = f" against {self._money(sold)} {'sold' if result.tradable else 'vendored'} as it is" if sold else ""
            result.recommendation = (f"Salvage {'it' if result.quantity == 1 else 'them'}: "
                                     f"{salvaged.note.split(';')[0]}, worth about {self._money(salvaged.total)}{against}.")
        elif salvaged.total is not None:
            result.notes.append(f"salvaging instead ({salvaged.note.split(';')[0]}) would give about "
                                f"{self._money(salvaged.total)} - less than {self._money(result.total)}")
            result.alternatives.append(salvaged)
        else:
            result.notes.append(f"salvage research exists but cannot be priced: {salvaged.note}")
        return result

    def _kit_cost(self, kit_name: str | None, uses: int) -> tuple[int | None, str]:
        """What ``uses`` salvages cost in kit, from the curated kit table, the vendors,
        or the kit's own Mystic Forge recipe (a Mystic Salvage Kit)."""
        if self.salvage is None:
            return None, "no salvage data loaded"
        if not kit_name:
            return 0, "kit not recorded, its cost not counted"
        kit = self.salvage.kit(kit_name)
        if kit is None:
            return None, f"{kit_name} is not in the kit table - its use is not priced"
        if kit.per_use_copper is not None:
            return kit.per_use_copper * uses, f"{kit.name} at {self._money(kit.per_use_copper)} a use"
        ids = self.reference._by_name.get(kit.item.lower(), [])
        if kit.charges and self.curated is not None:
            for kit_id in ids:
                for offer in self.curated.vendor_offers(kit_id):
                    if all(c.kind == "currency" and c.id == COIN for c in offer.costs):
                        per_use = offer.gold_per_purchase / (kit.charges * offer.quantity)
                        return int(round(per_use * uses)), f"{kit.name} at {self._money(per_use)} a use ({self._money(offer.gold_per_purchase)} for {kit.charges} uses)"
            for kit_id in ids:
                for forge in self.curated.forge_recipes(kit_id):
                    if forge.random or not forge.output_count:
                        continue
                    total = 0
                    parts: list[str] = []
                    priced = True
                    for ingredient in forge.ingredients:
                        part = self.reference.items.get(ingredient.item_id or 0)
                        price = self._replacement_price(part, ingredient.quantity) if part is not None else None
                        if price is None or price.total is None:
                            priced = False
                            break
                        total += price.total
                        parts.append(f"{ingredient.quantity}x {part.name} {self._money(price.total)}")
                    if priced:
                        per_use = total / (kit.charges * forge.output_count)
                        return int(round(per_use * uses)), (f"{kit.name} at {self._money(per_use)} a use (made in the Mystic Forge: "
                                                            + ", ".join(parts) + f" = {self._money(total)} for {kit.charges} uses)")
        return None, f"{kit.name}: {kit.note or 'no coin price on record'} - its use is not priced"

    def _replacement_price(self, item: Item, quantity: int) -> Step | None:
        """What it costs to buy ``quantity`` outright: the trading post, else a vendor
        paid in coin or gems.  No account, no ledger: a replacement price."""
        step = self._buy_step(item, quantity)
        if step is not None and step.total is not None:
            return step
        return self._gem_store_price(item, quantity)

    def _kit_holding(self, kit_name: str | None) -> tuple[bool | None, str]:
        """Whether the account holds the kit, and if not where to get it and for what."""
        if self.salvage is None or not kit_name:
            return None, ""
        kit = self.salvage.kit(kit_name)
        if kit is None or self.account is None:
            return None, ""
        ids = self.reference._by_name.get(kit.item.lower(), [])
        for kit_id in ids:
            if self.account.owned(kit_id) > 0:
                detail = re.search(r"\((.*)\)", self.account.holdings_note(kit_id))
                return True, f"held ({detail.group(1) if detail else self.account.owned(kit_id)})"
        if not self.account.area_observed("bank") and not self.account.area_observed("materials"):
            return None, f"holdings not recorded, cannot say whether you hold a {kit.name}"
        for kit_id in ids:
            price = self._replacement_price(self.reference.items[kit_id], 1)
            if price is not None and price.total is not None:
                return False, f"not held - {kit.name} costs {self._money(price.total)}: {price.note}"
            for forge in self.curated.forge_recipes(kit_id) if self.curated is not None else ():
                return False, (f"not held - {kit.name} is made in the Mystic Forge from "
                               + ", ".join(f"{i.quantity}x {i.name}" for i in forge.ingredients))
        return False, f"not held - no priced way to get a {kit.name} on record"

    def _salvage_value(self, item: Item, quantity: int, *, depth: int, stack: frozenset[int]) -> Step | None:
        """Expected salvage output of ``quantity`` units through the value model, the
        best priced kit's use deducted.  Kits with no priced use are followed only
        when nothing else is on record, and then the result is unknown."""
        if self.salvage is None or "NoSalvage" in item.flags or item.id in stack or depth >= OPEN_DEPTH:
            return None
        best: tuple[int, Step] | None = None
        best_held: tuple[int, Step] | None = None
        unpriced_kit: Step | None = None
        for dist in self.salvage.get(item.id):
            kit_cost, kit_note = self._kit_cost(dist.kit, quantity)
            held, held_note = self._kit_holding(dist.kit)
            lines: list[Step] = []
            unpriced: list[str] = []
            total = 0
            priced = False
            confidence = "estimated"
            for outcome in sorted(dist.outcomes, key=lambda o: -o.expected):
                expected_total = outcome.expected * quantity
                per = f"about {outcome.expected:.3g} per salvage"
                if outcome.kind == "item" and outcome.id in self.reference.items:
                    child = self.reference.items[outcome.id]
                    units = int(round(expected_total))
                    scale = 1.0
                    if units < 1:
                        units, scale = 1, expected_total
                    sub = self._value(child, units, depth=depth + 1, stack=stack | {item.id})
                    if sub.total is None:
                        unpriced.append(f"{outcome.expected:.3g} {child.name} ({sub.recommendation.rstrip('.')})")
                        continue
                    line_total = int(round(sub.total * scale))
                    total += line_total
                    priced = True
                    confidence = worst(confidence, sub.confidence)
                    how = {"tp_sell": "sold", "vendor_sell": "vendored", "open": "opened", "redeem": "redeemed",
                           "use": "used", "salvage": "salvaged again", "unsellable": "worth nothing"}.get(sub.method, sub.method)
                    lines.append(Step("content", child.id, child.name, units, line_total, sub.confidence, f"{per}; {how}",
                                      unit_price=sub.total / units if units else None))
                else:
                    unpriced.append(f"{outcome.expected:.3g} {outcome.name}" + (f" ({outcome.note})" if outcome.note else ""))
            if not priced:
                continue
            where = (f"salvage with {dist.kit}" if dist.kit else "salvage (the page does not say which kit)") + (f" {dist.method}" if dist.method else "")
            note = where + (f"; {kit_note}" if dist.kit else "; kit cost not counted") + (f"; {dist.samples:,} recorded salvages" if dist.samples else "")
            if unpriced:
                note += "; not priced: " + "; ".join(unpriced[:4])
            if kit_cost is None:
                step = Step("salvage", item.id, item.name, quantity, None, "unknown", note, children=lines[:10])
                if unpriced_kit is None:
                    unpriced_kit = step
                continue
            net = total - kit_cost
            children = lines[:10]
            if kit_cost:
                children.append(Step("currency", None, "kit use", quantity, kit_cost, "curated", kit_note))
            if held_note:
                note += f"; kit {held_note}"
            step = Step("salvage", item.id, item.name, quantity, net, confidence, note, children=children,
                        unit_price=net / quantity if quantity else None)
            if best is None or net > best[0]:
                best = (net, step)
            if held and (best_held is None or net > best_held[0]):
                best_held = (net, step)
        if best is not None:
            if best_held is not None and best_held[1] is not best[1]:
                best[1].children = list(best[1].children) + [Step("salvage_held", item.id, item.name, quantity, best_held[1].total,
                                                                  best_held[1].confidence, best_held[1].note,
                                                                  children=list(best_held[1].children),
                                                                  unit_price=best_held[1].unit_price)]
            return best[1]
        return unpriced_kit

    def _preload_value_books(self, item: Item) -> None:
        """One pass over the listings for the item, everything it can contain, and
        everything its untradable contents can be redeemed for."""
        if item.id in self._value_books_for:
            return
        wanted: set[int] = set()
        self._collect_value_ids(item.id, wanted)
        self._value_books_for |= wanted
        self.market.ensure_books(wanted)

    def _collect_value_ids(self, root: int, wanted: set[int]) -> None:
        """Every item the value walk from ``root`` can ask a book for - the same
        depth bound and the same branching as :meth:`_value`, so the walk never
        has to go back to the listings file one item at a time."""
        stack = [(root, 0)]
        seen: dict[int, int] = {}
        while stack:
            item_id, depth = stack.pop()
            if seen.get(item_id, OPEN_DEPTH + 1) <= depth:
                continue
            seen[item_id] = depth
            wanted.add(item_id)
            if depth >= OPEN_DEPTH:
                continue
            dist = self.drops.get(item_id) if self.drops is not None else None
            if dist is not None:
                for content in dist.contents:
                    if content.kind == "item" and content.id is not None:
                        stack.append((content.id, depth + 1))
                for key_id, _ in dist.requires:
                    wanted.add(key_id)
            if self.salvage is not None:
                for sdist in self.salvage.get(item_id):
                    for outcome in sdist.outcomes:
                        if outcome.kind == "item" and outcome.id is not None:
                            stack.append((outcome.id, depth + 1))
            child = self.reference.items.get(item_id)
            if child is not None and not self.tradable(child)[0]:
                if self.curated is not None:
                    for offer in self._redemption_offers(item_id):
                        stack.append((offer.item_id, depth + 1))
                if self.drops is not None:
                    for opened_by in self.drops.requiring(item_id):
                        stack.append((opened_by.container_id, depth + 1))
                ranked = []
                for recipe in self.reference.recipes_by_ingredient.get(item_id, ()):
                    price = self.market.prices.get(recipe.output_item_id)
                    ranked.append(((price.buy_price or 0) if price else 0, recipe))
                ranked.sort(key=lambda t: -t[0])
                for _, recipe in ranked[:CRAFT_CANDIDATES]:
                    stack.append((recipe.output_item_id, depth + 1))
                    for ingredient in recipe.ingredients:
                        if ingredient.kind == "Item":
                            wanted.add(ingredient.id)
                if self.curated is not None:
                    for forge in self.curated.forge_recipes_using(item_id)[:CRAFT_CANDIDATES]:
                        stack.append((forge.output_item_id, depth + 1))
                        for ingredient in forge.ingredients:
                            if ingredient.item_id:
                                wanted.add(ingredient.item_id)

    def _redemption_offers(self, item_id: int) -> tuple[VendorOffer, ...]:
        if item_id not in self._offers_costing:
            offers = list(self.curated.offers_costing(item_id)) if self.curated is not None else []
            if self.gw2app is not None:
                # gw2.app's catalogue (the Black Lion Chest Merchant's 1,100-odd statuette offers) fills
                # what the vendor database lacks; identical offers are not counted twice.
                seen = {(o.item_id, o.quantity, o.costs) for o in offers}
                for offer in self.gw2app.offers_costing(item_id):
                    if (offer.item_id, offer.quantity, offer.costs) not in seen:
                        offers.append(offer)
                        seen.add((offer.item_id, offer.quantity, offer.costs))
            self._offers_costing[item_id] = tuple(offers)
        return self._offers_costing[item_id]

    def _open_value(self, item: Item, quantity: int, *, depth: int, stack: frozenset[int],
                    ignore_requires: bool = False) -> OpenValue | None:
        """Expected contents of ``quantity`` openings, each content valued at the
        quantity actually expected (walking the book), account-bound ones through
        their redemption path, and everything else listed in kind."""
        dist = self.drops.get(item.id) if self.drops is not None else None
        if dist is None or item.id in stack or depth >= OPEN_DEPTH:
            return None
        lines: list[Step] = []
        in_kind: list[str] = []
        unpriced: list[str] = []
        notes = list(dist.notes)
        total = 0
        priced_any = False
        confidence = dist.confidence
        for content in sorted(dist.contents, key=lambda c: -c.expected):
            expected_total = content.expected * quantity
            per = f"about {content.expected:.3g} per opening"
            if content.kind == "coin":
                gold = int(round(expected_total))
                total += gold
                priced_any = True
                lines.append(Step("content", None, "coin", gold, gold, dist.confidence,
                                  f"{self._money(content.expected)} per opening" + (f"; {content.note}" if content.note else "")))
                continue
            if content.kind == "item" and content.id in self.reference.items:
                child = self.reference.items[content.id]
                units = int(round(expected_total))
                if content.note == UNLOCK_NOTE:
                    unpriced.append(f"{content.expected:.3g} {child.name} per opening ({UNLOCK_NOTE})")
                    lines.append(Step("content", child.id, child.name, units, None, "unknown", f"{per}; {UNLOCK_NOTE}"))
                    continue
                scale = 1.0
                if units < 1:
                    units, scale = 1, expected_total
                sub = self._value(child, units, depth=depth + 1, stack=stack | {item.id})
                if sub.total is None:
                    unpriced.append(f"{content.expected:.3g} {child.name} per opening ({sub.recommendation.rstrip('.')})")
                    lines.append(Step("content", child.id, child.name, units, None, "unknown", f"{per}; {sub.recommendation}"))
                    continue
                line_total = int(round(sub.total * scale))
                total += line_total
                priced_any = True
                confidence = worst(confidence, sub.confidence)
                how = {"tp_sell": "sold on the trading post", "vendor_sell": "vendored", "open": "opened",
                       "redeem": "redeemed at a vendor", "unsellable": "worth nothing"}.get(sub.method, sub.method)
                note = f"{per}; {how}" + (f" ({self._money(sub.total)} for {units:,}, scaled to the expected {expected_total:.2f})"
                                          if scale < 1 else "")
                if sub.method == "redeem" and sub.steps:
                    note += f": {sub.steps[0].note}"
                if content.note and content.note not in (UNLOCK_NOTE,) and "wallet currency" not in content.note:
                    note += f"; {content.note}"
                lines.append(Step("content", child.id, child.name, units, line_total, sub.confidence, note,
                                  unit_price=(sub.total / units) if units else None))
                if not sub.tradable and sub.method != "unsellable":
                    in_kind.append(f"{content.expected:.3g} {child.name} per opening, worth about "
                                   f"{self._money(sub.total / units)} each {how}")
                continue
            if content.kind == "currency":
                unpriced.append(f"{content.expected:.3g} {content.name} per opening (a wallet currency - how to value it is not decided yet)")
                lines.append(Step("content", None, content.name, int(round(expected_total)), None, "unknown",
                                  f"{per}; a wallet currency - not valued yet"))
                continue
            label = content.name if content.expected else content.name
            reason = content.note or "not priced"
            unpriced.append(f"{content.expected:.3g} {label} per opening ({reason})" if content.expected else f"{label}: {reason}")
            lines.append(Step("content", None, label, int(round(expected_total)), None, "unknown", f"{per}; {reason}"))
        key_steps: list[Step] = []
        blocking: list[str] = []
        usable = priced_any
        for key_id, per_opening in (() if ignore_requires else dist.requires):
            key = self.reference.items.get(key_id)
            needed = per_opening * quantity
            if key is None:
                key_steps.append(Step("unknown", key_id, f"item {key_id}", needed, None, "unknown", "needed per opening; not in the item data"))
                blocking.append(f"needs item {key_id} per opening, which is not in the item data")
                usable = False
                continue
            buy = self._buy_step(key, needed)
            if buy is None or buy.total is None:
                buy = self._gem_store_price(key, needed)
            if buy is not None and buy.total is not None:
                total -= buy.total
                buy.note = f"needed, {per_opening} per opening: {buy.note}; deducted"
                key_steps.append(buy)
                confidence = worst(confidence, buy.confidence)
            else:
                key_steps.append(Step("unknown", key.id, key.name, needed, None, "unknown",
                                      f"needed, {per_opening} per opening; no priced route in gold - not deducted"))
                blocking.append(f"needs {needed:,} {key.name}, which has no priced route - the figure is before keys")
                usable = False
        return OpenValue(quantity, total if priced_any else None, confidence, lines, in_kind, unpriced, dist.openings,
                         dist.source + (f", {dist.level_note}" if dist.level_note else "")
                         + (f" ({dist.openings:,} recorded openings)" if dist.openings else ""),
                         dist.level_note, key_steps, notes + blocking, usable, blocking)

    def _use_value(self, item: Item, quantity: int, *, depth: int, stack: frozenset[int]) -> Step | None:
        """A key: what opening the containers it unlocks yields, net of buying those
        containers.  Only containers that can be bought are followed."""
        if self.drops is None or item.id in stack or depth >= OPEN_DEPTH:
            return None
        best: tuple[int, Step] | None = None
        for dist in self.drops.requiring(item.id):
            per = dist.satisfies(item.id) or 1
            container = self.reference.items.get(dist.container_id)
            if container is None or container.id in stack:
                continue
            batches, fraction = quantity // per, (quantity % per) / per

            def net_at(count: int, container=container) -> int | None:
                buy = self._buy_step(container, count)
                opened = self._open_value(container, count, depth=depth + 1, stack=stack | {item.id}, ignore_requires=True)
                if buy is None or buy.total is None or opened is None or opened.total is None:
                    return None
                return opened.total - buy.total
            net, openings = self._batched(net_at, batches, fraction)
            if net is None or openings == 0:
                continue
            buy = self._buy_step(container, openings)
            opened = self._open_value(container, openings, depth=depth + 1, stack=stack | {item.id}, ignore_requires=True)
            if buy is None or buy.total is None or opened is None or opened.total is None:
                continue
            scale = 1.0 if fraction <= 0 else quantity / (openings * per)
            if best is None or net > best[0]:
                note = (f"opens {openings:,}x {container.name} bought at {self._money(buy.unit_price)} each: contents worth about "
                        f"{self._money(opened.total)}, less {self._money(buy.total)} for the containers"
                        + (f" (scaled to {quantity:,} of the {per * openings:,} needed)" if scale < 1 else "")
                        + (f"; not priced: {'; '.join(u.split(' (')[0] for u in opened.unpriced[:3])}" if opened.unpriced else ""))
                step = Step("use", item.id, item.name, quantity, net, worst(buy.confidence, opened.confidence), note,
                            children=[buy] + list(opened.lines)[:8], unit_price=net / quantity if quantity else None)
                best = (net, step)
        return best[1] if best else None

    def _gem_store_price(self, item: Item, quantity: int) -> Step | None:
        """What ``quantity`` of an untradable item costs to buy outright at a vendor
        paid in gems or coin, gems at the recorded exchange rate (the wallet is not
        consulted: this is a replacement price, not a route through what you hold)."""
        if self.curated is None:
            return None
        best: tuple[int, Step] | None = None
        for offer in self.curated.vendor_offers(item.id):
            if offer.requirement and "festival" in offer.requirement.lower():
                continue
            purchases = math.ceil(quantity / offer.quantity)
            gold = 0
            parts: list[str] = []
            ok = True
            for cost in offer.costs:
                amount = cost.amount * purchases
                if cost.kind == "currency" and cost.id == COIN:
                    gold += amount
                    parts.append(self._money(amount))
                elif cost.kind == "currency" and cost.id == GEM_CURRENCY_ID and self.market.exchange is not None:
                    coins = self.market.exchange.coins_to_buy_gems(amount)
                    if coins is None:
                        ok = False
                        break
                    gold += coins
                    parts.append(f"{amount:,} gems = {self._money(coins)} at the recorded rate")
                else:
                    ok = False
                    break
            if not ok or (offer.total_cap is not None and purchases > offer.total_cap):
                continue
            if best is None or gold < best[0]:
                note = f"{counted(purchases, 'purchase')} at {offer.vendor_name}: " + " + ".join(parts)
                best = (gold, Step("vendor_buy", item.id, item.name, quantity, gold, "curated", note,
                                   unit_price=gold / quantity if quantity else None))
        return best[1] if best else None

    def _craft_value(self, item: Item, quantity: int, *, depth: int, stack: frozenset[int]) -> Step | None:
        """What the item is worth made into something that sells: the recipes that
        consume it, best-priced outputs first, the other ingredients at their
        replacement price.  A recipe no character can craft is blocked, not hidden."""
        recipes = self.reference.recipes_by_ingredient.get(item.id, ())
        if not recipes or depth >= OPEN_DEPTH or item.id in stack:
            return None
        ranked: list[tuple[float, Recipe, int]] = []
        for recipe in recipes:
            need = next((i.count for i in recipe.ingredients if i.kind == "Item" and i.id == item.id), 0)
            if not need or recipe.output_item_id in stack:
                continue
            # Cheap estimate first: what the output fetches less what the other ingredients cost,
            # from the prices snapshot alone.  The full model then runs on the best few.
            estimate = self._cheap_estimate(recipe.output_item_id, recipe.output_count,
                                            [(i.id, i.count) for i in recipe.ingredients if i.kind == "Item" and i.id != item.id],
                                            [(i.id, i.count) for i in recipe.ingredients if i.kind == "Currency"])
            if estimate is None:
                continue
            ranked.append((estimate / need, recipe, need))
        ranked.sort(key=lambda t: -t[0])
        best: tuple[int, Step] | None = None
        blocked_best: tuple[int, Step] | None = None
        losing_best: tuple[int, Step] | None = None
        priced = 0
        for _, recipe, need in ranked[:CRAFT_TRIES]:
            if priced >= CRAFT_CANDIDATES:
                break
            output = self.reference.items.get(recipe.output_item_id)
            if output is None:
                continue
            batches, fraction = quantity // need, (quantity % need) / need

            def net_at(count: int, recipe=recipe, output=output) -> int | None:
                sub = self._value(output, count * recipe.output_count, depth=depth + 1, stack=stack | {item.id})
                others, _ = self._other_ingredients(recipe.ingredients, item.id, count)
                return None if sub.total is None or others is None else sub.total - others
            net, crafts = self._batched(net_at, batches, fraction)
            if net is None or crafts == 0:
                continue
            sub = self._value(output, crafts * recipe.output_count, depth=depth + 1, stack=stack | {item.id})
            others, parts = self._other_ingredients(recipe.ingredients, item.id, crafts)
            if sub.total is None or others is None:
                continue
            scale = 1.0 if fraction <= 0 else quantity / (crafts * need)
            priced += 1
            loses = net < 0
            net = max(0, net)                      # an ingredient gets what is left after the others are paid, floored at zero
            who, blocked = self._crafter(recipe)
            how = {"tp_sell": "sold on the trading post", "vendor_sell": "vendored", "open": "opened", "salvage": "salvaged",
                   "redeem": "redeemed", "use": "used"}.get(sub.method, sub.method)
            discipline = "/".join(recipe.disciplines) or "no discipline"
            note = (f"craft {crafts:,}x {output.name} ({discipline} {recipe.min_rating})"
                    + (f" with {', '.join(parts)}" if parts else "") + f", {how} for {self._money(sub.total)}"
                    + (f"; by {who}" if who else "") + (f" ({quantity:,} of the {crafts * need:,} for {counted(crafts, 'craft')}: the partial batch at its share)" if scale < 1 else ""))
            step = Step("craft", item.id, item.name, quantity, net, worst("estimated", sub.confidence), note,
                        blocked=blocked, crafter=who, unit_price=net / quantity if quantity else None,
                        children=[Step("content", output.id, output.name, crafts * recipe.output_count, sub.total, sub.confidence,
                                       sub.steps[0].note if sub.steps else "")])
            if loses:
                step.note += f"; loses money at today's prices ({self._money(sub.total)} out, {self._money(others)} in)"
                if losing_best is None or (sub.total - others) > losing_best[0]:
                    losing_best = (sub.total - others, step)
            elif blocked:
                if blocked_best is None or net > blocked_best[0]:
                    blocked_best = (net, step)
            elif best is None or net > best[0]:
                best = (net, step)
        return best[1] if best else (blocked_best[1] if blocked_best else (losing_best[1] if losing_best else None))

    def _cheap_estimate(self, output_id: int, output_count: int, items: list[tuple[int, int]],
                        currencies: list[tuple[int, int]]) -> float | None:
        """Output at its best buy price less every other input at its lowest sell price (or
        currency rate).  None when the output has no price at all."""
        price = self.market.prices.get(output_id)
        if price is None or not price.buy_price:
            return None
        total = float(net_after_fees(price.buy_price) * output_count)
        for item_id, count in items:
            other = self.market.prices.get(item_id)
            if other is not None and other.sell_price:
                total -= other.sell_price * count
                continue
            item = self.reference.items.get(item_id)
            price = self._replacement_price(item, count) if item is not None else None
            if price is None or price.total is None:
                return None                       # nothing to pay for it with: the full model would fail too
            total -= price.total
        for currency_id, count in currencies:
            copper, _ = self._currency_price(currency_id, count)
            if copper is not None:
                total -= copper
        return total

    def _forge_value(self, item: Item, quantity: int, *, depth: int, stack: frozenset[int]) -> Step | None:
        """What the item is worth put through a deterministic Mystic Forge recipe."""
        if self.curated is None or depth >= OPEN_DEPTH or item.id in stack:
            return None
        best: tuple[int, Step] | None = None
        losing_best: tuple[int, Step] | None = None
        ranked_forge: list[tuple[float, ForgeRecipe]] = []
        for forge in self.curated.forge_recipes_using(item.id):
            if any(not i.item_id for i in forge.ingredients):
                continue                          # an ingredient the database could not resolve: never priceable
            need = sum(i.quantity for i in forge.ingredients if i.item_id == item.id) or 1
            estimate = self._cheap_estimate(forge.output_item_id, forge.output_count,
                                            [(i.item_id, i.quantity) for i in forge.ingredients if i.item_id != item.id], [])
            if estimate is None:
                continue
            ranked_forge.append((estimate / need, forge))
        ranked_forge.sort(key=lambda t: -t[0])
        priced = 0
        for _, forge in ranked_forge[:CRAFT_TRIES]:
            if priced >= CRAFT_CANDIDATES:
                break
            need = sum(i.quantity for i in forge.ingredients if i.item_id == item.id)
            output = self.reference.items.get(forge.output_item_id)
            if not need or output is None or output.id in stack:
                continue
            batches, fraction = quantity // need, (quantity % need) / need

            def forge_others(count: int, forge=forge) -> tuple[int | None, list[str]]:
                total = 0
                parts: list[str] = []
                for ingredient in forge.ingredients:
                    if ingredient.item_id == item.id:
                        continue
                    other = self.reference.items.get(ingredient.item_id or 0)
                    price = self._replacement_price(other, ingredient.quantity * count) if other is not None else None
                    if price is None or price.total is None:
                        return None, parts
                    total += price.total
                    parts.append(f"{ingredient.quantity * count:,} {other.name} {self._money(price.total)}")
                return total, parts

            def net_at(count: int, forge=forge, output=output) -> int | None:
                sub = self._value(output, count * forge.output_count, depth=depth + 1, stack=stack | {item.id})
                others, _ = forge_others(count)
                return None if sub.total is None or others is None else sub.total - others
            net, runs = self._batched(net_at, batches, fraction)
            if net is None or runs == 0:
                continue
            sub = self._value(output, runs * forge.output_count, depth=depth + 1, stack=stack | {item.id})
            others, parts = forge_others(runs)
            if sub.total is None or others is None:
                continue
            scale = 1.0 if fraction <= 0 else quantity / (runs * need)
            priced += 1
            loses = net < 0
            net = max(0, net)
            how = {"tp_sell": "sold on the trading post", "vendor_sell": "vendored", "open": "opened", "salvage": "salvaged",
                   "redeem": "redeemed", "use": "used"}.get(sub.method, sub.method)
            note = (f"Mystic Forge {runs:,}x into {output.name}" + (f" with {', '.join(parts)}" if parts else "")
                    + f", {how} for {self._money(sub.total)}" + (f" ({quantity:,} of the {runs * need:,} for {counted(runs, 'run')}: the partial batch at its share)" if scale < 1 else ""))
            step = Step("forge", item.id, item.name, quantity, net, worst("curated", sub.confidence), note,
                        unit_price=net / quantity if quantity else None, where="any Mystic Forge (Lion's Arch, Mystic Plaza)",
                        children=[Step("content", output.id, output.name, runs * forge.output_count, sub.total, sub.confidence,
                                       sub.steps[0].note if sub.steps else "")])
            if loses:
                step.note += f"; loses money at today's prices ({self._money(sub.total)} out, {self._money(others)} in)"
                if losing_best is None or (sub.total - others) > losing_best[0]:
                    losing_best = (sub.total - others, step)
            elif best is None or net > best[0]:
                best = (net, step)
        return best[1] if best else (losing_best[1] if losing_best else None)

    def _other_ingredients(self, ingredients: Iterable[Any], skip_item: int, crafts: int) -> tuple[int | None, list[str]]:
        """Replacement cost of a recipe's other ingredients; None when one cannot be priced."""
        total = 0
        parts: list[str] = []
        for ingredient in ingredients:
            if ingredient.kind == "Item" and ingredient.id == skip_item:
                continue
            amount = ingredient.count * crafts
            if ingredient.kind == "Item":
                other = self.reference.items.get(ingredient.id)
                price = self._replacement_price(other, amount) if other is not None else None
                if price is None or price.total is None:
                    return None, parts
                total += price.total
                parts.append(f"{amount:,} {other.name} {self._money(price.total)}")
            elif ingredient.kind == "Currency":
                copper, source = self._currency_price(ingredient.id, amount)
                if copper is None:
                    return None, parts
                total += copper
                parts.append(f"{amount:,} {self.reference.currencies.get(ingredient.id, ingredient.id)} {self._money(copper)} ({source})")
            else:
                return None, parts
        return total, parts

    def _batched(self, net_at: Any, batches: int, fraction: float) -> tuple[int | None, int]:
        """Value of ``batches`` whole batches plus ``fraction`` of the next: the partial
        batch is worth its share of what completing it would add, so a stack that is
        one short of a batch is not worth nothing.  ``(net, batches shown)``."""
        full = net_at(batches) if batches else 0
        if full is None:
            return None, batches
        if fraction <= 0:
            return full, batches
        following = net_at(batches + 1)
        if following is None:
            return (full if batches else None), batches
        return int(round(full + fraction * (following - full))), batches + 1

    def _override_for(self, currency_id: int) -> float | None:
        name = self.reference.currencies.get(currency_id, "").lower()
        for key, copper in self.currency_overrides.items():
            if key.lower() == name:
                return float(copper)
        return None

    def _currency_price(self, currency_id: int, amount: int) -> tuple[int | None, str]:
        """Gold-equivalent of ``amount`` of a currency, and where the figure comes from."""
        if currency_id == COIN_CURRENCY_ID:
            return amount, "gold"
        if currency_id == GEM_CURRENCY_ID:
            exchange = self.market.exchange
            return (exchange.coins_to_buy_gems(amount) if exchange is not None else None), "gems at the recorded exchange rate"
        override = self._override_for(currency_id)
        if override is not None:
            return int(round(amount * override)), "manual override in settings"
        if self.currency_rates is not None:
            rate = self.currency_rates.get(currency_id)
            if rate is not None and rate.known:
                value = rate.value_of(amount)
                age = self.currency_rates.age_minutes()
                if value is not None:
                    return value, "derived rate" + (f", {age / 60:.1f} h old" if age is not None and age >= 90 else "")
                return None, (f"only {rate.capacity:,} can be spent today through priced routes; "
                              f"the value of {amount:,} is unknown, not extrapolated")
        return None, "no gold value on record"

    def preload_for_offers(self, offers: Iterable[VendorOffer]) -> None:
        """One listings pass for everything a set of vendor offers can lead to."""
        wanted: set[int] = set()
        for offer in offers:
            self._collect_value_ids(offer.item_id, wanted)
            for cost in offer.costs:
                if cost.kind == "item":
                    wanted.add(cost.id)
        self._value_books_for |= wanted
        self.market.ensure_books(wanted)

    def _redeem_value(self, item: Item, quantity: int, *, depth: int, stack: frozenset[int]) -> Step | None:
        """An account-bound token spent at a vendor: the best thing it buys that
        sells, net of any coin the vendor also wants.  Quantity-aware through the
        output's own value; fewer tokens than one purchase scale that purchase."""
        if self.curated is None or item.id in stack or depth >= OPEN_DEPTH:
            return None
        best: tuple[int, Step] | None = None
        for offer in self._redemption_offers(item.id):
            price = sum(c.amount for c in offer.costs if c.kind == "item" and c.id == item.id)
            if price <= 0:
                continue
            others = [c for c in offer.costs if not (c.kind == "item" and c.id == item.id)]
            if any(c.kind == "item" or c.id != COIN for c in others):
                continue                                   # mixed currencies: not followed here
            if offer.requirement and "festival" in offer.requirement.lower():
                continue
            output = self.reference.items.get(offer.item_id)
            if output is None or output.id == item.id or output.id in stack:
                continue
            batches, fraction = quantity // price, (quantity % price) / price
            per_extra = sum(c.amount for c in others)

            def net_at(count: int, offer=offer, output=output) -> int | None:
                sub = self._value(output, count * offer.quantity, depth=depth + 1, stack=stack | {item.id})
                return None if sub.total is None else sub.total - per_extra * count
            net, purchases = self._batched(net_at, batches, fraction)
            if net is None or purchases == 0:
                continue
            sub = self._value(output, purchases * offer.quantity, depth=depth + 1, stack=stack | {item.id})
            if sub.total is None:
                continue
            extra = per_extra * purchases
            scale = 1.0 if fraction <= 0 else quantity / (purchases * price)
            if best is None or net > best[0]:
                how = {"tp_sell": "sold on the trading post", "vendor_sell": "vendored", "open": "opened",
                       "redeem": "redeemed again"}.get(sub.method, sub.method)
                note = (f"buy {purchases:,}x {output.name} for {price * purchases:,} {item.name} at {offer.vendor_name}"
                        + (f" plus {self._money(extra)}" if extra else "") + f", {how} for {self._money(sub.total)}"
                        + (f" (scaled to {quantity:,} of the {price * purchases:,} needed)" if scale < 1 else ""))
                step = Step("redeem", item.id, item.name, quantity, net, worst("curated", sub.confidence), note,
                            children=[Step("content", output.id, output.name, purchases * offer.quantity, sub.total,
                                           sub.confidence, sub.steps[0].note if sub.steps else "")],
                            unit_price=net / quantity if quantity else None)
                best = (net, step)
        return best[1] if best else None

    def _owned(self, item: Item) -> tuple[int, str]:
        if self.account is None:
            return 0, ""
        return self.account.owned(item.id), self.account.holdings_note(item.id).replace("you have", "you hold", 1)

    def _vendor_or_unsellable(self, item: Item, quantity: int) -> Step:
        if item.no_sell or item.vendor_value <= 0:
            return Step("unsellable", item.id, item.name, quantity, 0, "confirmed",
                        "cannot be sold to a vendor (NoSell flag / no vendor value)")
        return Step("vendor_sell", item.id, item.name, quantity, item.vendor_value * quantity, "confirmed",
                    f"vendor pays {self._money(item.vendor_value)} each", unit_price=float(item.vendor_value))

    # ---------------------------------------------------------------- cost --

    def cost(self, item: Item, quantity: int, *, count_owned: bool = True) -> CostResult:
        """Cheapest known way to obtain ``quantity`` units, what you own set against it first.

        ``count_owned=False`` answers "how do I get this many *more*": the finished
        units already held are not set against the need, so the route is priced as if
        the shelf were empty.  Everything else you own still counts, because a route
        that eats your materials really does use them up.
        """
        quantity = max(1, int(quantity))
        self._preload_books(item, quantity)
        self._ledger = _Ledger(self.account, self.spoken_for)
        if not count_owned:
            self._ledger.items.pop(item.id, None)
        result = self._cost(item, quantity, depth=0, stack=frozenset())
        result.gated_days, result.gated_by = self._gated_days()
        economic = result.economic
        if economic is not None and economic < 0 and result.confidence != "unknown" and not result.blocked:
            result.pays_for_itself = True
            self._journal(item, quantity, result)
        return result

    def cost_more(self, item: Item, quantity: int) -> CostResult:
        """Another thing the same plan needs, priced against what is left.

        ``cost`` opens a fresh ledger every time, because on its own it answers
        "what does this cost" and the whole shelf is available to it.  A plan
        asks the question over and over - the goal, then every part of every
        collection the goal needs - and the shelf is handed out once across all
        of them: the fifty Mystic Clovers spent on the goal are not there again
        for a collection part.  So these share the ledger the first call opened,
        and the gates found here join the gates already found.
        """
        quantity = max(1, int(quantity))
        self._preload_books(item, quantity)
        if self._ledger is None:
            self._ledger = _Ledger(self.account, self.spoken_for)
        result = self._cost(item, quantity, depth=0, stack=frozenset())
        result.gated_days, result.gated_by = self._gated_days()
        return result

    def _journal(self, item: Item, quantity: int, result: CostResult) -> None:
        """A route whose by-products outweigh its inputs is what the market scanner
        will look for later: log it, and append it to the journal file when there is one."""
        entry = {"at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(), "item_id": item.id, "name": item.name,
                 "quantity": quantity, "method": result.method, "gold": result.total, "opportunity": result.opportunity,
                 "recovered": result.recovered, "economic": result.economic,
                 "route": result.steps[0].note[:200] if result.steps else ""}
        self.log.info("pays for itself item=%s qty=%s method=%s economic=%s", item.name, quantity, result.method, result.economic)
        if self.journal is None:
            return
        try:
            self.journal.parent.mkdir(parents=True, exist_ok=True)
            with self.journal.open("a", encoding="utf-8") as out:
                out.write(json.dumps(entry) + "\n")
        except OSError as exc:
            self.log.warning("could not write the pays-for-itself journal: %s", exc)

    def _gated_days(self, gated: dict[Any, tuple[int, str]] | None = None) -> tuple[int, str | None]:
        """Per account per day: each gate on its own clock; the plan needs the largest."""
        best, by = 0, None
        for days, label in (self._ledger.gated if gated is None else gated).values():
            if days > best:
                best, by = days, label
        return best, by

    def gates(self) -> dict[str, int]:
        """Every daily or weekly gate the last ``cost`` walk met, by what it gates.

        ``cost`` reports the largest of them as the whole route's wait.  A plan
        needs them one by one as well, because the step a gate sits on is the
        step that has to be started first.
        """
        found: dict[str, int] = {}
        for days, label in self._ledger.gated.values():
            # A vendor gate is labelled "<item> at <vendor>"; a daily craft gate
            # is labelled with the item alone.
            name = label.split(" at ")[0] if " at " in label else label
            found[name] = max(found.get(name, 0), int(days))
        return found

    def _preload_books(self, item: Item, quantity: int) -> None:
        """One pass over the listings for every item the route tree can touch."""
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
            if self.curated is not None:
                for forge in self.curated.forge_recipes(item_id):
                    for ingredient in forge.ingredients:
                        if ingredient.item_id:
                            stack.append((ingredient.item_id, depth + 1))
                for offer in self.curated.vendor_offers(item_id):
                    for cost in offer.costs:
                        if cost.kind == "item":
                            stack.append((cost.id, depth + 1))
            if self.drops is not None and depth <= OPEN_COST_DEPTH:
                for dist, _ in self.drops.containers_for(item_id)[:OPEN_CANDIDATES * 2]:
                    stack.append((dist.container_id, depth + 1))
                    for key_id, _ in dist.requires:
                        wanted.add(key_id)
                    for content in dist.contents:
                        if content.kind == "item" and content.id is not None:
                            wanted.add(content.id)
            if self.salvage is not None and depth <= OPEN_COST_DEPTH:
                for source_id, sdist, _ in self.salvage.sources_for(item_id)[:OPEN_CANDIDATES * 3]:
                    stack.append((source_id, depth + 1))
                    for outcome in sdist.outcomes:
                        if outcome.kind == "item" and outcome.id is not None:
                            wanted.add(outcome.id)
        # Anything in the cost tree may be owned (its value is the opportunity cost) or
        # come back from a container; walk the value side for all of it in the same pass.
        for item_id in list(wanted):
            self._collect_value_ids(item_id, wanted)
        self._value_books_for |= wanted
        self.market.ensure_books(wanted)

    def _opportunity(self, item: Item, quantity: int) -> tuple[int | None, str]:
        """``(value, phrase)``: what ``quantity`` owned units would fetch if sold - the value model."""
        if quantity <= 0:
            return 0, ""
        result = self.value(item, quantity)
        if result.total is None:
            return None, f"uses up {quantity:,} of yours, value unknown ({result.recommendation.rstrip('.')})"
        if result.total == 0 and result.method in ("unsellable", "unknown"):
            return 0, f"uses up {quantity:,} of yours (cannot be sold, so nothing is given up)"
        verb = {"tp_sell": "if sold", "vendor_sell": "if vendored", "open": "if opened", "redeem": "if redeemed at a vendor",
                "use": "if used", "salvage": "if salvaged", "craft": "if crafted into something that sells",
                "forge": "if forged into something that sells"}.get(result.method, "if realised")
        return result.total, f"uses up {quantity:,} of yours, worth about {self._money(result.total)} {verb}"

    def _owned_step(self, item: Item, need: int, have: int, owned_note: str, opportunity: int | None,
                    phrase: str) -> Step:
        """The step for a need what he holds covers: where his are, and that using them costs nothing in gold
        but what they would fetch - "costs nothing in gold, uses up 1 of yours (cannot be sold, so nothing is
        given up)".  The one place that sentence is made: the cost tree's own owned step, and the step a plan
        row he holds enough of is said by whatever road priced it (``held_step``; block 39, section 1)."""
        note = f"{owned_note}; costs nothing in gold, {phrase}"
        # An owned input whose value is unknown makes the route unknown: it can
        # never rank on a cost that pretends that input is free.
        certainty = "unknown" if have > 0 and opportunity is None else "confirmed"
        return Step("owned", item.id, item.name, need, 0, certainty, note, have=have,
                    opportunity=0, owned_opportunity=opportunity)

    def held_step(self, item: Item, quantity: int) -> Step:
        """The owned step for ``quantity`` units he holds, as ``cost`` makes it when what he holds covers the
        need.  A plan row he holds enough of that another road priced asks for it, so the row says what the
        owned road says (block 39, section 1; his 113)."""
        quantity = max(1, int(quantity))
        owned_note = self.account.holdings_note(item.id) if self.account is not None else ""
        opportunity, phrase = self._opportunity(item, quantity)
        return self._owned_step(item, quantity, quantity, owned_note, opportunity, phrase)

    def _cost(self, item: Item, need: int, *, depth: int, stack: frozenset[int]) -> CostResult:
        key = (item.id, need)
        # A subtree that never touched the ledger (nothing owned, no wallet, no gate) is the
        # same wherever it appears in the tree, so it is computed once.
        if key in self._cost_memo:
            return self._cost_memo[key]
        gates_before = len(self._ledger.gated)

        have = self._ledger.take_item(item.id, need)
        shortfall = need - have
        owned_note = self.account.holdings_note(item.id) if self.account is not None else ""
        opportunity, phrase = self._opportunity(item, have) if have else (0, "")
        opportunity_unknown = have > 0 and opportunity is None
        unsellable = have > 0 and "cannot be sold" in phrase

        if shortfall == 0:
            step = self._owned_step(item, need, have, owned_note, opportunity, phrase)
            certainty = step.confidence
            return CostResult(item, need, 0, certainty, "owned", [step], have=have,
                              opportunity=0, owned_opportunity=opportunity, owned_unsellable=unsellable,
                              opportunity_unknown=opportunity_unknown, owned_vendored="if vendored" in phrase,
                              owned_verb=_owned_verb(phrase))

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
            notes.append("loop detected; not followed")
        elif depth >= self.max_depth:
            notes.append(f"route tree deeper than {self.max_depth} steps; not followed")
        else:
            for group in self._recipe_groups(item.id):
                self._ledger.restore(before)
                step, time_ms = self._craft_step(item, shortfall, group[0], depth=depth, stack=stack | {item.id},
                                                 disciplines=_merged_disciplines(group),
                                                 recipe_ids=[r.id for r in group],
                                                 learned_from_item=all("LearnedFromItem" in r.flags for r in group))
                options.append((step, time_ms))
                states.append(self._ledger.snapshot())
            # His own recipes first among the forge-shaped roads: they are the
            # only ones that can exist for a thing the data has never carried.
            for forge in self.yours.forge_recipes(item.id) if self.yours is not None else ():
                self._ledger.restore(before)
                options.append((self._forge_step(item, shortfall, forge, depth=depth, stack=stack | {item.id}), 0))
                states.append(self._ledger.snapshot())
            if self.curated is not None:
                for forge in self.curated.forge_recipes(item.id):
                    self._ledger.restore(before)
                    options.append((self._forge_step(item, shortfall, forge, depth=depth, stack=stack | {item.id}), 0))
                    states.append(self._ledger.snapshot())
            # And the ways only gw2.app's own page knows: double-click four
            # fragments, charge a thing, salvage it (block 11, section 1).  The
            # same walk, so its ingredients become rows like any recipe's.
            if self.gw2app is not None:
                for made in self.gw2app.custom_recipes(item.id):
                    self._ledger.restore(before)
                    options.append((self._forge_step(item, shortfall, made, depth=depth,
                                                     stack=stack | {item.id}), 0))
                    states.append(self._ledger.snapshot())
            if self.curated is not None:
                for offer in self.curated.vendor_offers(item.id):
                    self._ledger.restore(before)
                    options.append((self._vendor_step(item, shortfall, offer, depth=depth, stack=stack | {item.id}), 0))
                    states.append(self._ledger.snapshot())
            if self.drops is not None and depth <= OPEN_COST_DEPTH:
                candidates, skipped = self._open_candidates(item)
                for dist, expected in candidates:
                    self._ledger.restore(before)
                    options.append((self._open_step(item, shortfall, dist, expected, depth=depth, stack=stack | {item.id}), 0))
                    states.append(self._ledger.snapshot())
                if skipped:
                    notes.append(f"{counted(skipped, 'other container')} give this item; only the {OPEN_CANDIDATES} best-yielding "
                                 f"obtainable ones were considered")
            if self.salvage is not None and depth <= OPEN_COST_DEPTH:
                candidates, skipped = self._salvage_candidates(item)
                for source, dist, expected in candidates:
                    self._ledger.restore(before)
                    options.append((self._salvage_step(item, shortfall, source, dist, expected, depth=depth, stack=stack | {item.id}), 0))
                    states.append(self._ledger.snapshot())
                if skipped:
                    notes.append(f"{counted(skipped, 'other salvageable item')} give this; only the {OPEN_CANDIDATES} best-yielding "
                                 f"obtainable ones were considered")
        self._ledger.restore(before)

        if not options:
            if item.id in stack:
                why = "this route needs the item itself (a loop), so it cannot be followed here"
            else:
                hint = ("" if self.curated is not None
                        else " (vendor purchases and Mystic Forge recipes are not loaded - run 'python -m compass refresh mysticcrafting')")
                why = f"{NOT_KNOWN_COST}{hint}"
            step = Step("unknown", item.id, item.name, need, None, "unknown", why, have=have, opportunity=opportunity)
            return CostResult(item, need, None, "unknown", "unknown", [step], have=have,
                              opportunity=opportunity, opportunity_unknown=opportunity_unknown, notes=notes)

        def still_to_earn(step: Step) -> int:
            """How much of what he cannot buy this road still wants of him.

            Two roads with no gold price rank the same on money, which left the
            choice to whichever happened to come first.  The one that asks less
            of him is the better road.
            """
            return sum(max(0, child.shortfall) for child in step.children
                       if child.kind == "currency" and child.name != "Coin")

        def waiting_days(index: int) -> int:
            """How long the game makes him wait on this road, by its own caps.

            The gates a road met were written into the ledger while it was
            costed, and the snapshot taken for it is where they still are.
            """
            days, _ = self._gated_days(states[index][2])
            return days

        def rank(index: int) -> tuple[int, int, int, int, int]:
            step, time_ms = options[index]
            known = step.total is not None and step.confidence != "unknown"
            economic = (step.total or 0) + (step.opportunity or 0) - (step.recovered or 0)
            # For a road he cannot simply pay for: how long the game makes him
            # wait comes first, then how much it still asks of him, and only
            # then what the engine can put a gold value on - a currency with no
            # gold value looks free, which made the longer walk win.  A vendor
            # who sells them unlimited beats one with a cap, which is what
            # players do and what the wiki's own tip says.
            return (0 if known and not step.blocked else 1 if known else 2,
                    waiting_days(index) if step.blocked else 0,
                    still_to_earn(step) if step.blocked else 0, economic, time_ms)

        best_index = min(range(len(options)), key=rank)
        best, time_ms = options[best_index]
        fastest: Fastest | None = None
        if depth == 0:
            # The quickest known, unblocked route - shown beneath the cheapest when it differs.
            def duration(i: int) -> tuple[int, int]:
                days, _ = self._gated_days(states[i][2])
                return days, options[i][1]
            candidates = [i for i, (step, _) in enumerate(options)
                          if step.total is not None and step.confidence != "unknown" and not step.blocked]
            if candidates:
                quickest = min(candidates, key=duration)
                if quickest != best_index and duration(quickest) < duration(best_index):
                    q_step = options[quickest][0]
                    q_economic = (q_step.total or 0) + (q_step.opportunity or 0) - (q_step.recovered or 0)
                    b_economic = (best.total or 0) + (best.opportunity or 0) - (best.recovered or 0)
                    fastest = Fastest(q_step, options[quickest][1], duration(quickest)[0], q_economic - b_economic)
        # When the choice came down to how much he still has to earn, say so:
        # the road not taken is one click away under "other ways", and he should
        # know why this one is in front of him.
        asked = still_to_earn(best)
        if asked and best.blocked:
            others = [still_to_earn(step) for i, (step, _) in enumerate(options)
                      if i != best_index and step.blocked and still_to_earn(step)]
            if others and min(others) > asked:
                best.note = f"{best.note}; fewer to earn than the other {counted(len(others), 'way')}"

        self._ledger.restore(states[best_index])
        best.quantity = need
        best.have = have
        if have:
            best.note = (f"{owned_note}; {phrase}; obtaining the other {shortfall:,}: {best.note}"
                         if (best.note or "").strip()
                         else f"{owned_note}; {phrase}; obtaining the other {shortfall:,}")
            best.owned_opportunity = opportunity
        if opportunity_unknown:
            best.confidence = "unknown"
        alternatives = [o[0] for i, o in enumerate(options) if i != best_index]
        result = CostResult(item, need, best.total, best.confidence, best.kind, [best],
                            alternatives=alternatives, craft_time_ms=time_ms, have=have,
                            opportunity=best.opportunity, owned_opportunity=opportunity if have else None,
                            owned_unsellable=unsellable, opportunity_unknown=opportunity_unknown,
                            recovered=best.recovered, notes=notes, fastest=fastest,
                            owned_vendored=have > 0 and "if vendored" in phrase, owned_verb=_owned_verb(phrase))
        if self.account is None or (not _uses_ledger(result) and len(self._ledger.gated) == gates_before):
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
                            f"without knowing how many are there", unit_price=float(price.sell_price), opportunity=0)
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
            deeper = book.deeper("sells", remaining)
            if deeper:
                return Step("tp_buy", item.id, item.name, quantity, None, "unknown", deeper,
                            unit_price=spent / bought)
            return Step("tp_buy", item.id, item.name, quantity, None, "unknown",
                        f"only {bought:,} are listed at any price ({self._money(spent)} for those); "
                        f"the other {remaining:,} cannot be bought right now", unit_price=spent / bought)
        return Step("tp_buy", item.id, item.name, quantity, spent, "confirmed",
                    f"bought up the sell listings, lowest {self._money(book.best_sell)} each",
                    unit_price=spent / bought, opportunity=0)

    def _recipe_groups(self, item_id: int) -> list[list[Recipe]]:
        """Recipes for an item, grouped when they are the same route with different disciplines."""
        groups: dict[tuple[Any, ...], list[Recipe]] = {}
        for recipe in self.reference.recipes_by_output.get(item_id, ()):
            key = (tuple(sorted((i.kind, i.id, i.count) for i in recipe.ingredients)),
                   recipe.output_count, recipe.min_rating, recipe.type)
            groups.setdefault(key, []).append(recipe)
        return list(groups.values())

    def _crafter(self, recipe: Recipe, disciplines: tuple[str, ...] | None = None) -> tuple[str | None, str | None]:
        """``(who, blocked)``: active first, then inactive with a swap note, then the closest."""
        disciplines = disciplines or recipe.disciplines
        if self.account is None or not disciplines:
            return None, None
        requirement = f"{'/'.join(disciplines)} {recipe.min_rating}"
        if not self.account.area_observed("characters"):
            return None, None
        able = self.account.crafters(disciplines, recipe.min_rating)
        if able:
            character, discipline, rating, active = able[0]
            if active:
                return f"{character.name} ({discipline} {rating})", None
            return (f"{character.name} ({discipline} {rating}, not active - swap it in at a crafting station)", None)
        closest = self.account.closest_crafter(disciplines)
        if closest is None:
            return None, f"no character has {requirement}"
        character, discipline, rating = closest
        return None, (f"no character has {requirement}; closest is {character.name} "
                      f"({discipline} {rating}, {recipe.min_rating - rating} short)")

    def _craft_step(self, item: Item, quantity: int, recipe: Recipe, *, depth: int,
                    stack: frozenset[int], disciplines: tuple[str, ...] | None = None,
                    recipe_ids: list[int] | None = None, learned_from_item: bool | None = None) -> tuple[Step, int]:
        disciplines = disciplines or recipe.disciplines
        recipe_ids = recipe_ids or [recipe.id]
        learned_from_item = ("LearnedFromItem" in recipe.flags) if learned_from_item is None else learned_from_item
        runs = math.ceil(quantity / recipe.output_count)
        children: list[Step] = []
        total = 0
        opportunity = 0
        recovered = 0
        confidence = "confirmed"
        time_ms = recipe.time_ms * runs
        blocked: list[str] = []
        extra: list[str] = []
        requirement = f"{'/'.join(disciplines) or 'any discipline'} {recipe.min_rating}"

        crafter, crafter_block = self._crafter(recipe, disciplines)
        if crafter_block:
            blocked.append(crafter_block)
        elif self.account is not None and disciplines and not self.account.area_observed("characters"):
            extra.append(self.account.not_recorded("characters", "characters") + ", cannot say who can craft it")

        if learned_from_item:
            if self.account is None:
                extra.append("recipe must be learned first")
            elif not self.account.area_observed("recipes"):
                extra.append(self.account.not_recorded("recipes", "unlocked recipes") + ", cannot say whether it is learned")
            elif not any(r in self.account.known_recipes for r in recipe_ids):
                blocked.append("the recipe is not unlocked on this account - it must be learned from its recipe sheet first")
            else:
                extra.append("recipe must be learned (it is)")

        each_run: list[tuple[str, int]] = []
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
                                 each_run=first.each_run if first else (), runs=first.runs if first else 0,
                                 # Whose recipe it is travels with the row: a recipe of his is
                                 # never shown as the wiki's, at any depth (block 11, section 10).
                                 told_by=first.told_by if first else None,
                                 gives=first.gives if first else None,
                                 have=sub.have, blocked=first.blocked if first else None,
                                 crafter=first.crafter if first else None, where=first.where if first else None,
                                 # to the parent, both are materials its route uses up
                                 opportunity=(sub.opportunity or 0) + (sub.owned_opportunity or 0),
                                 recovered=sub.recovered)
                    child.unit_price = sub.per_unit
                    time_ms += sub.craft_time_ms
            elif ingredient.kind == "Currency":
                child = self._currency_step(ingredient.id, needed)
            else:
                child = Step("unknown", ingredient.id, f"{ingredient.kind} {ingredient.id}", needed, None, "unknown",
                             "guild upgrades are not modelled")
            children.append(child)
            # What he puts in each time (block 11, section 7).
            each_run.append((child.name, int(ingredient.count)))
            if child.total is None:
                confidence = "unknown"
            else:
                total += child.total
            opportunity += child.opportunity or 0
            recovered += child.recovered or 0
            confidence = worst(confidence, child.confidence)
            if child.blocked and not blocked:
                blocked.append(f"{child.name}: {child.blocked}")

        produced = runs * recipe.output_count
        # What a person needs: which discipline and what level.  How many times
        # to press the button, and what goes in each time, is the row's own
        # sentence now (block 11, section 7).
        # And where somebody on his account can already do it, the requirement
        # says nothing he does not know (his item 26): the row names the
        # character and the discipline it found.
        note = ("" if crafter else requirement) + (f", makes {produced:,}" if produced != quantity else "")
        if crafter:
            note += f"; {crafter} can do it"
        for line in extra:
            note += f"; {line}"
        if self.reference.daily_gated(item):
            previous = self._ledger.gated.get(("daily", item.id), (0, item.name))[0]
            done = self.account.daily_done_for(item.id) if self.account is not None else None
            days = previous + runs + (1 if done is True and previous == 0 else 0)
            self._ledger.gated[("daily", item.id)] = (days, item.name)
            note += f"; daily-limited: {counted(runs, 'craft')}, one per day"
            if done is True:
                note += " (today's is already done)"
            elif done is None and self.account is not None:
                note += f" ({self.account.not_recorded('dailycrafting', 'today''s dailies')}, cannot say if done)"
        step = Step("craft", item.id, item.name, quantity, None if confidence == "unknown" else total, confidence,
                    note, children=children, blocked="; ".join(blocked) or None, crafter=crafter,
                    opportunity=opportunity, recovered=recovered or None,
                    each_run=tuple(each_run), runs=runs)
        if step.total is not None and quantity:
            step.unit_price = step.total / quantity
        return step, time_ms

    # ------------------------------------------------------- curated edges --

    def _open_candidates(self, item: Item) -> tuple[list[tuple[ContainerDistribution, float]], int]:
        """Containers that give the item and can actually be obtained: bought on the
        trading post, bought from a vendor, or already owned.  Best yield first."""
        assert self.drops is not None
        found: list[tuple[ContainerDistribution, float]] = []
        for dist, expected in self.drops.containers_for(item.id):
            container = self.reference.items.get(dist.container_id)
            if container is None or dist.container_id == item.id:
                continue
            obtainable = (container.id in self.market.tradable and container.id not in self.reference.blacklist)
            if not obtainable and self.account is not None and self.account.owned(container.id) > 0:
                obtainable = True
            if not obtainable and self.curated is not None and self.curated.vendor_offers(container.id):
                obtainable = True
            if obtainable:
                found.append((dist, expected))
        return found[:OPEN_CANDIDATES], max(0, len(found) - OPEN_CANDIDATES)

    def _salvage_candidates(self, item: Item) -> tuple[list[tuple[Item, SalvageDistribution, float]], int]:
        """Salvageable items that give the item and can be obtained, every recorded
        kit and method of each, best expected yield first."""
        assert self.salvage is not None
        seen: set[int] = set()
        found: list[tuple[Item, SalvageDistribution, float]] = []
        for source_id, dist, expected in self.salvage.sources_for(item.id):
            if source_id == item.id:
                continue                          # every kit and method stays a candidate: the cheapest wins on cost
            source = self.reference.items.get(source_id)
            if source is None:
                continue
            obtainable = (source.id in self.market.tradable and source.id not in self.reference.blacklist)
            if not obtainable and self.account is not None and self.account.owned(source.id) > 0:
                obtainable = True
            if not obtainable and self.curated is not None and self.curated.vendor_offers(source.id):
                obtainable = True
            if obtainable:
                seen.add(source_id)
                found.append((source, dist, expected))
        return found[:OPEN_CANDIDATES * 2], max(0, len(found) - OPEN_CANDIDATES * 2)

    def _salvage_step(self, item: Item, quantity: int, source: Item, dist: SalvageDistribution, expected: float, *,
                      depth: int, stack: frozenset[int]) -> Step:
        """Obtain the item by salvaging ``source``: enough salvages for the expected
        yield, the sources costed through the tree, the kit's use added, and
        everything else the salvages give valued and netted off as recovered."""
        salvages = math.ceil(quantity / expected)
        sub = self._cost(source, salvages, depth=depth + 1, stack=stack)
        first = sub.steps[0] if sub.steps else None
        child = Step(sub.method, source.id, source.name, salvages, sub.total, sub.confidence,
                     first.note if first else "", children=list(first.children) if first else [],
                     each_run=first.each_run if first else (), runs=first.runs if first else 0,
                     # Whose recipe it is travels with the row: a recipe of his is
                     # never shown as the wiki's, at any depth (block 11, section 10).
                     told_by=first.told_by if first else None,
                     gives=first.gives if first else None,
                     have=sub.have, blocked=first.blocked if first else None,
                     crafter=first.crafter if first else None, where=first.where if first else None,
                     opportunity=(sub.opportunity or 0) + (sub.owned_opportunity or 0), recovered=sub.recovered)
        child.unit_price = sub.per_unit
        children = [child]
        confidence = worst("estimated", sub.confidence)
        total = sub.total or 0
        if sub.total is None:
            confidence = "unknown"
        kit_cost, kit_note = self._kit_cost(dist.kit, salvages)
        if kit_cost is None:
            confidence = "unknown"
            children.append(Step("unknown", None, "kit use", salvages, None, "unknown", kit_note))
        elif kit_cost:
            total += kit_cost
            children.append(Step("currency", None, "kit use", salvages, kit_cost, "curated", kit_note))
        back = 0
        unpriced: list[str] = []
        for outcome in dist.outcomes:
            if outcome.kind == "item" and outcome.id == item.id:
                continue
            expected_total = outcome.expected * salvages
            if outcome.kind != "item" or outcome.id not in self.reference.items or expected_total < 0.5:
                if outcome.kind != "item" or expected_total >= 0.5:
                    unpriced.append(outcome.name)
                continue
            other = self.reference.items[outcome.id]
            units = int(round(expected_total))
            value = self._value(other, units, depth=0, stack=frozenset({item.id})).total
            if value:
                back += value
                children.append(Step("recovered", other.id, other.name, units, value, "estimated",
                                     f"about {outcome.expected:.3g} per salvage: comes back, worth about {self._money(value)}"))
            elif value is None:
                unpriced.append(other.name)
        recovered = (child.recovered or 0) + back
        note = (f"salvage {salvages:,}x {source.name} with {dist.kit or 'any kit'}" + (f" {dist.method}" if dist.method else "")
                + f": about {expected:.3g} per salvage" + (f" ({dist.samples:,} recorded salvages)" if dist.samples else "")
                + f"; {kit_note}")
        if back:
            note += f"; the rest of what comes out is worth about {self._money(back)}, netted off"
        if unpriced:
            note += f"; not priced: {', '.join(sorted(set(unpriced))[:6])}"
        step = Step("salvage", item.id, item.name, quantity, None if confidence == "unknown" else total, confidence,
                    note, children=children, blocked=child.blocked, opportunity=child.opportunity,
                    recovered=recovered or None)
        if step.total is not None and quantity:
            step.unit_price = step.total / quantity
        return step

    def _requirement_lots(self, dist: ContainerDistribution, openings: int) -> list[tuple[Item, int]]:
        """What ``openings`` need beyond the container, split across equivalent items
        (two ids of the same key): the ones the account holds first, the rest on the
        canonical id."""
        lots: list[tuple[Item, int]] = []
        for index, (key_id, per) in enumerate(dist.requires):
            needed = per * openings
            ids = list(dist.requires_any[index]) if index < len(dist.requires_any) else [key_id]
            if self.account is not None:
                ids.sort(key=lambda i: -self.account.owned(i))
                for any_id in ids:
                    item = self.reference.items.get(any_id)
                    if item is None or needed <= 0:
                        continue
                    take = min(needed, self._ledger.available(any_id))
                    if take > 0 and any_id != key_id:
                        lots.append((item, take))
                        needed -= take
            canonical = self.reference.items.get(key_id)
            if canonical is not None and needed > 0:
                lots.append((canonical, needed))
        return lots

    def _open_step(self, item: Item, quantity: int, dist: ContainerDistribution, expected: float, *,
                   depth: int, stack: frozenset[int]) -> Step:
        """Obtain the item by opening containers: enough openings for the expected
        yield, the containers (and any key) costed through the tree, everything
        else they give valued and netted off as recovered."""
        container = self.reference.items[dist.container_id]
        openings = math.ceil(quantity / expected)
        children: list[Step] = []
        total = 0
        opportunity = 0
        recovered = 0
        confidence = worst("curated", dist.confidence)
        blocked: list[str] = []
        for needed_item, needed in [(container, openings)] + self._requirement_lots(dist, openings):
            sub = self._cost(needed_item, needed, depth=depth + 1, stack=stack)
            first = sub.steps[0] if sub.steps else None
            child = Step(sub.method, needed_item.id, needed_item.name, needed, sub.total, sub.confidence,
                         first.note if first else "", children=list(first.children) if first else [],
                         each_run=first.each_run if first else (), runs=first.runs if first else 0,
                         # Whose recipe it is travels with the row: a recipe of his is
                         # never shown as the wiki's, at any depth (block 11, section 10).
                         told_by=first.told_by if first else None,
                         gives=first.gives if first else None,
                         have=sub.have, blocked=first.blocked if first else None,
                         crafter=first.crafter if first else None, where=first.where if first else None,
                         opportunity=(sub.opportunity or 0) + (sub.owned_opportunity or 0), recovered=sub.recovered)
            child.unit_price = sub.per_unit
            children.append(child)
            if child.total is None:
                confidence = "unknown"
            else:
                total += child.total
            opportunity += child.opportunity or 0
            recovered += child.recovered or 0
            confidence = worst(confidence, child.confidence)
            if child.blocked and not blocked:
                blocked.append(f"{child.name}: {child.blocked}")
        unpriced: list[str] = []
        back = 0
        for content in dist.contents:
            if content.kind == "item" and content.id == item.id:
                continue
            expected_total = content.expected * openings
            if content.kind == "coin":
                back += int(round(expected_total))
                continue
            if content.kind != "item" or content.id not in self.reference.items or expected_total < 0.5:
                if content.kind != "item" or expected_total >= 0.5:
                    unpriced.append(content.name)
                continue
            other = self.reference.items[content.id]
            units = int(round(expected_total))
            value = self._value(other, units, depth=0, stack=frozenset({item.id})).total if content.note != UNLOCK_NOTE else None
            if value:
                back += value
                children.append(Step("recovered", other.id, other.name, units, value, "estimated",
                                     f"about {content.expected:.3g} per opening: comes back, worth about {self._money(value)}"))
            elif value is None:
                unpriced.append(other.name)
        recovered += back
        produced = openings * expected
        note = (f"open {openings:,}x {container.name}: about {expected:.3g} per opening"
                + (f" ({dist.openings:,} recorded openings" + (f", {dist.level_note}" if dist.level_note else "") + ")"
                   if dist.openings else f" ({dist.source})")
                + (f", expect about {produced:,.1f}" if produced > quantity * 1.05 else ""))
        if back:
            note += f"; the rest of the contents come back worth about {self._money(back)}, netted off"
        if unpriced:
            note += f"; not priced: {', '.join(sorted(set(unpriced))[:6])}"
        step = Step("open", item.id, item.name, quantity, None if confidence == "unknown" else total, confidence,
                    note, children=children, blocked="; ".join(blocked) or None, opportunity=opportunity,
                    recovered=recovered or None)
        if step.total is not None and quantity:
            step.unit_price = step.total / quantity
        return step

    def _forge_step(self, item: Item, quantity: int, forge: ForgeRecipe, *, depth: int, stack: frozenset[int]) -> Step:
        runs = math.ceil(quantity / forge.output_count)
        attempts = runs
        chance_note = ""
        #: What a random one gives: floor, ceiling and the average the number of
        #: throws was worked out from (block 11, section 7).
        gives: tuple[int, int, float] | None = None
        distribution = None
        # A promotion gives a range, and every other source carries only its
        # floor: the addon database says 5 Ancient Bones a throw and marks the
        # recipe not random, where the wiki's recipe box says 5 - 12.  Costing at
        # the floor buys about forty per cent more of the tier below than an
        # average run needs.
        promotion = self.promotions.get(item.name)
        if promotion and promotion.get("random") and promotion.get("expected"):
            average = float(promotion["expected"])
            runs = attempts = math.ceil(quantity / average)
            # The row says "gives 5 to 12 (about 8.5)" in its own words, and no
            # row says where a number came from (his item 30).
            gives = (int(promotion["floor"]), int(promotion["ceiling"]), average)
        if forge.random:
            distribution = self.research.get(item.id, forge.output_count) if self.research is not None else None
            if distribution is not None and distribution.success_probability > 0:
                attempts = math.ceil(runs / distribution.success_probability)
                chance_note = (f"; random result, about {distribution.success_probability:.0%} per attempt "
                               f"({distribution.attempts:,} recorded attempts): expect about {attempts:,} attempts "
                               f"for {runs:,} success(es)")
            else:
                chance_note = "; random result with no research on record - cannot price it"
        children: list[Step] = []
        each_run: list[tuple[str, int]] = []
        total = 0
        opportunity = 0
        recovered = 0
        confidence = "curated"
        blocked: list[str] = []
        for ingredient in forge.ingredients:
            needed = ingredient.quantity * attempts
            if ingredient.currency_id:
                # The same road ArenaNet's own recipes take: the wallet pays
                # first, and what is left is valued at the currency's rate
                # (block 11, section 10).
                child = self._currency_step(ingredient.currency_id, needed)
            elif not ingredient.item_id:
                child = Step("unknown", None, ingredient.name or "unnamed ingredient", needed, None, "unknown",
                             "the vendor database could not resolve this ingredient to an item")
            else:
                child_item = self.reference.items.get(ingredient.item_id)
                if child_item is None:
                    child = Step("unknown", ingredient.item_id, ingredient.name or f"item {ingredient.item_id}", needed,
                                 None, "unknown", "not in the item data")
                else:
                    sub = self._cost(child_item, needed, depth=depth + 1, stack=stack)
                    first = sub.steps[0] if sub.steps else None
                    child = Step(sub.method, child_item.id, child_item.name, needed, sub.total, sub.confidence,
                                 first.note if first else "", children=list(first.children) if first else [],
                                 each_run=first.each_run if first else (), runs=first.runs if first else 0,
                                 # Whose recipe it is travels with the row: a recipe of his is
                                 # never shown as the wiki's, at any depth (block 11, section 10).
                                 told_by=first.told_by if first else None,
                                 gives=first.gives if first else None,
                                 have=sub.have, blocked=first.blocked if first else None,
                                 crafter=first.crafter if first else None, where=first.where if first else None,
                                 opportunity=(sub.opportunity or 0) + (sub.owned_opportunity or 0),
                                 recovered=sub.recovered)
                    child.unit_price = sub.per_unit
            children.append(child)
            each_run.append((child.name, int(ingredient.quantity)))
            if child.total is None:
                confidence = "unknown"
            else:
                total += child.total
            opportunity += child.opportunity or 0
            recovered += child.recovered or 0
            confidence = worst(confidence, child.confidence)
            if child.blocked and not blocked:
                blocked.append(f"{child.name}: {child.blocked}")
        produced = runs * forge.output_count
        if distribution is not None and self.gw2app is not None:
            ours = distribution.success_probability * forge.output_count
            wanted = frozenset((i.item_id, i.quantity) for i in forge.ingredients if i.item_id)
            for ingredients, expected in self.gw2app.forge_expected(item.id):
                if ingredients == wanted and ours > 0 and abs(expected - ours) / ours > 0.10:
                    chance_note += f"; gw2.app expects about {expected:g} per attempt against our {ours:.2f} - logged, not adopted"
                    self.gw2app.log_difference("forge-yield", f"{item.id}:{forge.id}",
                                               {"item_id": item.id, "item": item.name, "recipe": forge.name,
                                                "ours": round(ours, 3), "gw2app": expected, "recorded_attempts": distribution.attempts})
        where_words = forge.where_words or "Mystic Forge"
        # A way that is not the forge says its own words once: "double-click 4
        # Mist Core Fragments", not that sentence followed by "1x" (block 11,
        # section 1).  How many turns it takes is the row's own arithmetic.
        plainly = bool(forge.step_kind) and forge.step_kind not in ("forge", "craft")
        # How many turns and what goes into each is the row's own sentence now,
        # written from each_run and runs; what is left here is where it happens
        # (block 11, section 7).
        note = where_words + chance_note
        if forge.random:
            if distribution is not None and distribution.success_probability > 0:
                confidence = worst(confidence, "estimated")
                # Failed attempts hand back materials: every outcome, valued at the quantity
                # actually expected over the attempts, walking the book - not just the success.
                back = 0
                unpriced: list[str] = []
                for outcome in distribution.outcomes:
                    if outcome.success:
                        continue
                    expected = attempts * outcome.probability * outcome.quantity
                    if expected < 0.5:
                        continue
                    if outcome.item_id is None or outcome.item_id not in self.reference.items:
                        unpriced.append(outcome.name)
                        continue
                    value = self.value(self.reference.items[outcome.item_id], int(round(expected))).total
                    if value:
                        back += value
                        children.append(Step("recovered", outcome.item_id, outcome.name, int(round(expected)), value,
                                             "estimated", f"about {outcome.probability:.1%} of attempts, "
                                             f"{outcome.quantity:g} each: comes back, worth about {self._money(value)}"))
                recovered += back
                if back:
                    note += f"; failed attempts return materials worth about {self._money(back)}, netted off"
                if unpriced:
                    note += f"; not priced: {', '.join(unpriced)}"
            else:
                confidence = "unknown"
        step = Step(forge.step_kind or "forge", item.id, item.name, quantity,
                    None if confidence == "unknown" else total, confidence,
                    note, children=children, blocked="; ".join(blocked) or None, opportunity=opportunity,
                    recovered=recovered or None, told_by=forge.told_by or None,
                    each_run=tuple(each_run), runs=attempts, gives=gives,
                    where=("any Mystic Forge (Lion's Arch, Mystic Plaza)" if not forge.where_words
                           or forge.where_words == "Mystic Forge" else forge.where_words))
        if step.total is not None and quantity:
            step.unit_price = step.total / quantity
        return step

    #: How the Wizard's Vault appears as a vendor.  Its own section and its
    #: historical section are both it.
    _THE_VAULT = "wizard's vault"

    def _vault_note(self, item: Item, offer: VendorOffer, purchases: int) -> str:
        """"up to 20 a season; this season ends 15 September", when the Vault sells it.

        The cap is on the account's own listings and nowhere else: the public
        ones do not carry it and the addon database records none for the clover
        offer.  How many he has already bought is never shown - the wiki's API
        page documents that field as always zero (gw2-api issue 84), so it
        would read as "none yet" for ever.
        """
        if self._THE_VAULT not in str(offer.vendor_name or "").lower():
            return ""
        limit = self.account.vault_limits.get(int(item.id)) if self.account is not None else None
        season = self.vault.ending_words() if (self.vault is not None and self.vault.loaded) else ""
        if limit is None:
            if self.account is not None and not self.account.area_observed("wizardsvault"):
                return _join_notes("how many a season has not been read from the account yet", season)
            return season
        said = f"up to {limit:,} a season"
        if purchases > limit:
            said += f", and {purchases:,} are needed - more than one season"
        return _join_notes(said, season)

    def _vendor_step(self, item: Item, quantity: int, offer: VendorOffer, *, depth: int, stack: frozenset[int]) -> Step:
        purchases = math.ceil(quantity / offer.quantity)
        produced = purchases * offer.quantity
        children: list[Step] = []
        gold = 0
        opportunity = 0
        recovered = 0
        confidence = "curated"
        blocked: list[str] = []
        notes: list[str] = []
        for cost in offer.costs:
            amount = cost.amount * purchases
            if cost.kind == "currency":
                if cost.id == COIN:
                    gold += amount
                    child = Step("currency", None, "Coin", amount, amount, "curated", "paid to the vendor")
                else:
                    child = self._currency_step(cost.id, amount)
                    child.confidence = worst(child.confidence, "curated")
                    if child.total:
                        gold += child.total              # gems bought with gold
            else:
                cost_item = self.reference.items.get(cost.id)
                if cost_item is None:
                    child = Step("unknown", cost.id, f"item {cost.id}", amount, None, "unknown", "not in the item data")
                else:
                    sub = self._cost(cost_item, amount, depth=depth + 1, stack=stack)
                    first = sub.steps[0] if sub.steps else None
                    child = Step(sub.method, cost_item.id, cost_item.name, amount, sub.total, sub.confidence,
                                 first.note if first else "", children=list(first.children) if first else [],
                                 each_run=first.each_run if first else (), runs=first.runs if first else 0,
                                 # Whose recipe it is travels with the row: a recipe of his is
                                 # never shown as the wiki's, at any depth (block 11, section 10).
                                 told_by=first.told_by if first else None,
                                 gives=first.gives if first else None,
                                 have=sub.have, blocked=first.blocked if first else None,
                                 crafter=first.crafter if first else None, where=first.where if first else None,
                                 opportunity=(sub.opportunity or 0) + (sub.owned_opportunity or 0),
                                 recovered=sub.recovered)
                    child.unit_price = sub.per_unit
                    if sub.total is not None:
                        gold += sub.total
            children.append(child)
            if child.total is None:
                confidence = "unknown"
            opportunity += child.opportunity or 0
            recovered += child.recovered or 0
            confidence = worst(confidence, child.confidence)
            if child.blocked and not blocked:
                blocked.append(f"{child.name}: {child.blocked}")

        if offer.total_cap is not None and purchases > offer.total_cap:
            blocked.append(f"only {counted(offer.total_cap, 'purchase')} per account at this vendor; {purchases:,} needed")
        if offer.character_cap is not None and purchases > offer.character_cap:
            notes.append(f"{counted(offer.character_cap, 'purchase')} per character - needs {math.ceil(purchases / offer.character_cap)} characters")
        if offer.pact_supply:
            notes.append("one item per agent per day; which recipe an agent sells is drawn daily and no source records it")
        vault = self._vault_note(item, offer, purchases)
        if vault:
            notes.append(vault)
        # The cap is per vendor, and the same offer often stands at several:
        # one Funerary Incense a day at each of eleven renown hearts is a round
        # of twenty-three days, not two hundred and fifty.  The arithmetic is
        # ``pace_of``, which the plan line's fold asks the same question of.
        pace = pace_of(offer, purchases)
        if pace is not None and pace.every == "day":
            self._ledger.gated[("vendor", offer.id)] = (pace.days, f"{item.name} at {offer.vendor_name}")
            notes.append(f"one a day at each of {pace.sellers}: {counted(pace.periods, 'day')}" if pace.sellers > 1
                         else f"daily cap {pace.many}: {counted(pace.periods, 'day')}")
        elif pace is not None:
            self._ledger.gated[("vendor", offer.id)] = (pace.days, f"{item.name} at {offer.vendor_name}")
            notes.append(f"weekly cap {pace.many}: {counted(pace.periods, 'week')}")
        if offer.requirement:
            # Three shapes the account can answer itself: an expansion, a WvW
            # rank, a fractal level.  Everything else is somebody else's job.
            gate = read_gate(offer.requirement, self.account)
            mastery = None if gate is not None else self.reference.find_mastery(offer.requirement)
            if gate is not None:
                if gate.met is False and gate.kind == "expansion":
                    blocked.append(gate.says)
                elif gate.says:
                    # A rank is not shut: it is something he can go and do, and
                    # the line says how far off he is.  A gate he has met says
                    # nothing at all (block 11, section 7).
                    notes.append(gate.says)
            elif shut_now(offer.requirement):
                blocked.append(shut_now(offer.requirement))
            elif mastery is not None:
                mastery_id, level_index, label = mastery
                unlocked = self.account.mastery_unlocked(mastery_id, level_index) if self.account is not None else None
                if unlocked is True:
                    notes.append(f"requires the {label} (you have it)")
                elif unlocked is False:
                    blocked.append(f"needs the {label} - not trained on this account")
                elif self.account is not None:
                    notes.append(f"requires the {label} ({self.account.not_recorded('masteries')}, cannot say)")
                else:
                    notes.append(f"requires the {label} (not checked)")
            else:
                # Whether he has done it is not the cost model's question to
                # answer - it has no achievement data - so it says what the
                # offer asks for and the plan checks it against the account.
                notes.append(f"requires {offer.requirement}")

        where = f"{offer.vendor_name}" + (f", {offer.locations[0]}" if offer.locations else "")
        if offer.also_at:
            where += f" (and {offer.also_at} other vendor{'s' if offer.also_at > 1 else ''})"
        if offer.pact_supply and self.pact is not None and self.pact.agents:
            spots = [f"{agent.name} at {location.describe()}" if location else agent.name
                     for agent, location in self.pact.locations_on()]
            where += "; today (they move at 08:00 UTC): " + ", ".join(spots)
        else:
            ours = self.places.describe(offer.locations, offer.x, offer.y) if self.places is not None else ""
            theirs = self.gw2app.vendor_waypoint(item.id, offer.vendor_name) if self.gw2app is not None else None
            if theirs is not None:
                where += f"; waypoint {theirs.describe()} (per gw2.app)"
                match = re.search(r"nearest waypoint .*?(\[&[^\]]+\])", ours)
                if match and match.group(1) != theirs.chat_link:
                    where += f" - the map data pointed at {match.group(1)}"
                    self.gw2app.log_difference("vendor-waypoint", f"{offer.id}",
                                               {"item_id": item.id, "item": item.name, "vendor": offer.vendor_name,
                                                "gw2app": theirs.describe(), "map_data": ours})
            elif ours:
                where += f"; {ours}"
        note = f"buy {purchases:,}x" + (f" (makes {produced:,})" if produced != quantity else "") + " from the vendor"
        if notes:
            note += "; " + "; ".join(notes)
        step = Step("vendor_buy", item.id, item.name, quantity, None if confidence == "unknown" else gold, confidence,
                    note, children=children, blocked="; ".join(blocked) or None, opportunity=opportunity,
                    recovered=recovered or None, where=where)
        if step.total is not None and quantity:
            step.unit_price = step.total / quantity
        return step

    def _currency_step(self, currency_id: int, needed: int) -> Step:
        if currency_id == COIN_CURRENCY_ID:
            return Step("currency", None, "Coin", needed, needed, "confirmed", "paid in gold", opportunity=0)
        if currency_id == GEM_CURRENCY_ID:
            return self._gem_step(needed)
        name = self.reference.currencies.get(currency_id, f"currency {currency_id}")
        copper, source = self._currency_price(currency_id, needed)
        if self.account is None:
            if copper is None:
                return Step("currency", None, name, needed, None, "unknown",
                            f"needs {needed:,} {name}; no gold value on record for it - run 'python -m compass currencies'")
            return Step("currency", None, name, needed, 0, "estimated",
                        f"needs {needed:,} {name} (no account loaded, so none counted from a wallet); "
                        f"they would have earned about {self._money(copper)} ({source})", opportunity=copper, blocked=f"{needed:,} {name} cannot be bought with gold")
        if not self.account.area_observed("wallet"):
            return Step("currency", None, name, needed, None, "unknown",
                        f"needs {needed:,} {name}; {self.account.not_recorded('wallet')}, cannot say")
        covered = self._ledger.take_currency(currency_id, needed)
        held = self.account.wallet.get(currency_id, 0)
        if copper is None:
            if "not extrapolated" in source:
                return Step("currency", None, name, needed, None, "unknown",
                            f"needs {needed:,} {name}; you have {held:,}; {source}", have=covered)
            return Step("currency", None, name, needed, None, "unknown",
                        f"needs {needed:,} {name}; you have {held:,}; no gold value on record for {name} "
                        f"- run 'python -m compass currencies' (or set graph.currency_values)", have=covered)
        confidence = "curated" if "override" in source else "estimated"
        if covered == needed:
            return Step("currency", None, name, needed, 0, confidence,
                        f"paid from your wallet ({held:,} {name} there); those {needed:,} would have earned about "
                        f"{self._money(copper)} ({source})", have=covered, opportunity=copper)
        earned, _ = self._currency_price(currency_id, covered)
        # The wallet is handed out once across the whole plan, so a later step
        # can be told it has none of something he plainly holds.  Saying "you
        # have 0" of the 65 Elegy Mosaic in his wallet contradicts the line
        # above it, so this says what he holds and where the rest of them went.
        spoken_for = max(0, held - covered)
        if spoken_for:
            where = ("all of them already reserved to the steps above" if covered == 0 else
                     f"{covered:,} of them free here and the other {spoken_for:,} already "
                     f"reserved to the steps above")
            short = (f"short of {name}: you have {held:,}, {where}; "
                     f"{needed - covered:,} more to earn")
            note = (f"needs {needed:,} {name}; you have {held:,}, {where}; "
                    f"the other {needed - covered:,} cannot be bought with gold")
        else:
            short = f"short of {name}: needs {needed:,}, you have {covered:,} - earn the rest in game"
            note = (f"needs {needed:,} {name}; you have {covered:,} (worth about "
                    f"{self._money(earned)}, {source}); the other {needed - covered:,} "
                    f"cannot be bought with gold")
        return Step("currency", None, name, needed, 0, confidence, note,
                    have=covered, opportunity=earned or 0, blocked=short)

    def _gem_step(self, needed: int) -> Step:
        """Gems: the wallet first (those gems are worth gold - the opportunity), the
        rest bought with gold at the live exchange rate the recorder last saw."""
        exchange = self.market.exchange
        covered = 0
        notes: list[str] = []
        if self.account is not None and self.account.area_observed("wallet"):
            covered = self._ledger.take_currency(GEM_CURRENCY_ID, needed)
        elif self.account is not None:
            notes.append(f"{self.account.not_recorded('wallet')}, so none counted from it")
        shortfall = needed - covered
        if exchange is None:
            return Step("currency", None, "Gem", needed, None, "unknown",
                        f"needs {needed:,} gems; the gem exchange rate has not been recorded yet - start the market recorder",
                        have=covered)
        opportunity = exchange.coins_for_gems(covered) if covered else 0
        gold = exchange.coins_to_buy_gems(shortfall) if shortfall else 0
        if covered:
            notes.append(f"{covered:,} from your wallet ({self.account.wallet.get(GEM_CURRENCY_ID, 0):,} there), "
                         f"worth about {self._money(opportunity)} if sold for gold")
        if shortfall:
            notes.append(f"buy {shortfall:,} with gold at {self._money(exchange.buy_rate(shortfall))} per gem "
                         f"(rate recorded {exchange.observed_at[:16].replace('T', ' ')})")
        if opportunity is None or gold is None:
            return Step("currency", None, "Gem", needed, None, "unknown",
                        f"needs {needed:,} gems; the recorded exchange ladder is incomplete", have=covered)
        return Step("currency", None, "Gem", needed, gold, "confirmed", "; ".join(notes), have=covered,
                    opportunity=opportunity, unit_price=gold / shortfall if shortfall else None)

    # ---------------------------------------------------------------- misc --

    def find(self, text: str) -> tuple[Item, str | None]:
        """An id, or a name.  When a name matches several items, prefer the one that has a
        recipe or a trading-post listing, then the crafting material; say which was chosen."""
        return self.reference.find_preferring(text, tradable=self.market.tradable)

    @staticmethod
    def _money(copper: int | float | None) -> str:
        from .model import format_gold
        return format_gold(copper)

    def freshness(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        out: dict[str, Any] = {**self.market.ages(now), "game_build": self.market.game_build,
                               "versions": dict(self.reference.versions)}
        if self.account is not None:
            out.update(self.account.ages(now))
        if self.curated is not None:
            out["versions"]["mysticcrafting"] = self.curated.version or "loaded"
        return out


def _uses_ledger(result: CostResult) -> bool:
    """Did this result set anything owned or held against a need?"""
    def touches(step: Step) -> bool:
        return bool(step.have) or any(touches(child) for child in step.children)
    return result.have > 0 or any(touches(step) for step in result.steps + result.alternatives)


def _owned_verb(phrase: str) -> str:
    """The 'if sold' / 'if used' tail of an opportunity phrase, for the owner-facing lines."""
    for verb in ("if sold", "if vendored", "if opened", "if redeemed at a vendor", "if used", "if salvaged",
                 "if crafted into something that sells", "if forged into something that sells", "if realised"):
        if phrase.endswith(verb):
            return verb
    return "if sold"


def _merged_disciplines(group: list[Recipe]) -> tuple[str, ...]:
    seen: list[str] = []
    for recipe in group:
        for discipline in recipe.disciplines:
            if discipline not in seen:
                seen.append(discipline)
    return tuple(seen)


__all__ = ["Graph", "ValueResult", "CostResult", "net_after_fees", "LISTING_FEE", "EXCHANGE_FEE"]
