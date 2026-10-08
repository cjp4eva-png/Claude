"""What a wallet currency is worth in gold, derived from the graph (scope spec
§5.5): every vendor offer paid in it and every recipe that consumes it, valued
through the full model - sold, opened, salvaged, redeemed, used, crafted,
forged - quantity- and cap-aware.

**Routes and prices are kept apart.**  :func:`find_routes` searches once: it
walks the offers and recipes in passes until stable and keeps, per currency,
the routes that can be priced (the *route file*, stamped with the reference
data it was found from).  :func:`price_routes` re-prices the kept routes
against the market - the recorder does this after every prices sweep, so the
saved ladders follow the market at the recorder's pace; the search is redone
only when the reference data changes (a build change or an adopted refresh).

**Passes until stable, all in one run.**  Gold is known; gems come from the
exchange ladder the recorder keeps.  An offer *resolves* a currency when
every other part of its price is known: gold, an item with a replacement
price, or a currency already rated.  Offers whose other parts are still
unrated wait; the passes repeat until one adds nothing.  A mixed offer is
never split between two unrated currencies by guesswork.  What remains
unresolved is listed by name with the offers that would have resolved it and
what each is waiting on - the dead-end log - and "a road exists but loses
money at today's prices" is told apart from "no road to gold at all".

**A ladder, not a number.**  For 1,000 / 10,000 / 100,000 / 1,000,000 units
the pricing spends that much of the currency where the *next* purchase earns
most, each purchase valued at the quantity actually bought (walking the book)
and limited by the offer's caps, and records the route that produced each
rung.  A rung is what that amount is worth **spent today**: a route limited
per day counts once.  When a plan spends N of a currency its cost is what the
first N would have earned, read from the bottom of the ladder up
(:meth:`CurrencyRate.value_of`).

**The Pact Supply Network Agents** (curated rules): one item per agent per
day; the recipe each agent sells is drawn from its rarity pool daily and no
source records today's draw, so the six purchases are valued at their
expected best - the better of the fixed offers and the day's draws.

**Unknown, never zero.**  A currency with no priced route has no rate; the
settings override (``graph.currency_values``) is per currency and nothing is
pre-filled.
"""

from __future__ import annotations

from ..words import counted

import datetime as _dt
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping

from gw2api.storage import replace_patiently

from .curated import COIN, VendorOffer
from .model import format_gold

if TYPE_CHECKING:  # pragma: no cover
    from .valuation import Graph

COIN_ID = 1
GEM_ID = 4
LADDER = (1_000, 10_000, 100_000, 1_000_000)
TOP_OFFERS = 30                 # best-yielding routes priced per rung
KEPT_ROUTES = 60                # routes kept per currency by the search
MAX_PASSES = 12
HOW = {"tp_sell": "sold on the trading post", "vendor_sell": "vendored", "open": "opened", "salvage": "salvaged",
       "redeem": "redeemed", "use": "used", "forge": "forged", "craft": "crafted"}


# ----------------------------------------------------------------------------- #
# Rates (the priced ladders)                                                     #
# ----------------------------------------------------------------------------- #

@dataclass(frozen=True)
class Rung:
    amount: int                 # units of the currency the rung spends
    spent: int                  # units actually spent through priced routes
    value: int                  # copper those units earn, spent today
    routes: tuple[str, ...]     # the routes that produced it, best first

    @property
    def rate(self) -> float:
        return self.value / self.spent if self.spent else 0.0


@dataclass
class CurrencyRate:
    currency_id: int
    name: str
    source: str                 # derived | exchange | override | coin | unknown
    rungs: list[Rung] = field(default_factory=list)
    waiting: list[str] = field(default_factory=list)      # the dead-end log entries when unresolved
    offers_seen: int = 0
    #: The prices snapshot this one was worked out from.  Per currency, not per
    #: file, because a route walk prices only the currencies it pays in and the
    #: rest keep whatever they had - each figure says for itself how old it is.
    priced_from: str = ""
    #: The prices its value routes spent, by item id, as they were when it was worked
    #: out ([buy, sell]); and when that was.  A newer sweep makes it stale only when
    #: one of THESE moved (block 26, section 4).  None: never recorded (a figure from
    #: before this, or one not walked - coin, the exchange): it counts as moved.
    spent_prices: dict[int, list[Any]] | None = None
    worked_at: str = ""
    #: The other currencies its value routes spend, by id, as their ladders stood when it
    #: was worked out ([[amount, spent, value], ...]): a rate priced through another
    #: currency - through gems, through Karma - moves when that one does (block 31,
    #: section 5).  None: never recorded.
    spent_rates: dict[int, list[list[int]]] | None = None
    #: The order-book sweeps its value routes walked, by kind, with their times: a newer
    #: sweep of one of them can move it too (block 31, section 5).  None: never recorded.
    spent_books: dict[str, str] | None = None
    #: ...and each book its walk read, by item id, as a mark of its content (block 34, section 10e): a newer
    #: sweep moves it only when one of these changed.  None: never recorded - the sweeps' times decide.
    spent_book_marks: dict[str, str] | None = None
    #: The game data its routes were found from (the route file's fingerprint, short): a
    #: game update can move a rate that read no price and no book at all.
    spent_reference: str = ""
    #: The newest prices sweep the pass behind the screen checked this rate against and found it unmoved
    #: (block 53, section 1(a)): the figure agrees with those prices, so its age is theirs when they are newer
    #: than its own stamp.  "" - never checked: its own stamp stands.
    checked_against: str = ""

    @property
    def known(self) -> bool:
        return bool(self.rungs) and any(r.spent for r in self.rungs)

    @property
    def capacity(self) -> int:
        """The most of the currency that can be spent today through priced routes."""
        return max((r.spent for r in self.rungs), default=0)

    def value_of(self, amount: int) -> int | None:
        """What the first ``amount`` units earn, read from the bottom of the ladder up.
        Beyond the most that can actually be spent today the marginal value is
        unknown, not the average: None, never an extrapolation."""
        if amount <= 0:
            return 0
        rungs = [r for r in self.rungs if r.spent]
        if not rungs or amount > self.capacity:
            return None
        previous_amount, previous_value = 0, 0
        for rung in rungs:
            if amount <= rung.spent:
                span = rung.spent - previous_amount
                marginal = (rung.value - previous_value) / span if span else 0.0
                return int(round(previous_value + marginal * (amount - previous_amount)))
            previous_amount, previous_value = rung.spent, rung.value
        return rungs[-1].value

    def spend(self, amount: int) -> tuple[int, int | None]:
        """``(units that can be spent today, what they earn)`` for a holding or a plan."""
        covered = min(int(amount), self.capacity)
        return covered, (self.value_of(covered) if covered > 0 else 0)

    def to_dict(self) -> dict[str, Any]:
        return {"currency_id": self.currency_id, "name": self.name, "source": self.source,
                "rungs": [{"amount": r.amount, "spent": r.spent, "value": r.value, "routes": list(r.routes)} for r in self.rungs],
                "waiting": list(self.waiting), "offers_seen": self.offers_seen, "priced_from": self.priced_from,
                "spent_prices": ({str(k): list(v) for k, v in self.spent_prices.items()}
                                 if self.spent_prices is not None else None),
                "worked_at": self.worked_at,
                "spent_rates": ({str(k): [list(r) for r in v] for k, v in self.spent_rates.items()}
                                if self.spent_rates is not None else None),
                "spent_books": dict(self.spent_books) if self.spent_books is not None else None,
                "spent_book_marks": dict(self.spent_book_marks) if self.spent_book_marks is not None else None,
                "spent_reference": self.spent_reference, "checked_against": self.checked_against}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "CurrencyRate":
        return cls(int(raw["currency_id"]), str(raw.get("name") or ""), str(raw.get("source") or "unknown"),
                   [Rung(int(r["amount"]), int(r["spent"]), int(r["value"]), tuple(str(x) for x in r.get("routes", ())))
                    for r in raw.get("rungs", [])],
                   [str(w) for w in raw.get("waiting", [])], int(raw.get("offers_seen") or 0),
                   priced_from=str(raw.get("priced_from") or ""),
                   spent_prices=({int(k): list(v) for k, v in raw["spent_prices"].items()
                                  if str(k).lstrip("-").isdigit()}
                                 if isinstance(raw.get("spent_prices"), dict) else None),
                   worked_at=str(raw.get("worked_at") or ""),
                   spent_rates=({int(k): [[int(x) for x in r] for r in v] for k, v in raw["spent_rates"].items()
                                 if str(k).lstrip("-").isdigit()}
                                if isinstance(raw.get("spent_rates"), dict) else None),
                   spent_books=({str(k): str(v) for k, v in raw["spent_books"].items()}
                                if isinstance(raw.get("spent_books"), dict) else None),
                   spent_book_marks=({str(k): str(v) for k, v in raw["spent_book_marks"].items()}
                                     if isinstance(raw.get("spent_book_marks"), dict) else None),
                   spent_reference=str(raw.get("spent_reference") or ""),
                   checked_against=str(raw.get("checked_against") or ""))


def rungs_of(rate: "CurrencyRate | None") -> list[list[int]]:
    """A ladder in the few numbers that say whether it moved."""
    return [[r.amount, r.spent, r.value] for r in rate.rungs] if rate is not None else []


def mine(path: Path) -> Path:
    """A temporary file no other process can be writing at the same moment.

    Two windows open at once were both saving the rates through one
    ``…json.tmp``, so one could replace the file out from under the other's
    write.  The pid makes each writer's own, and the atomic rename after it
    still means a reader sees the whole file or the old one, never half.
    """
    return path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")


def _worked_later(theirs: "CurrencyRate", ours: "CurrencyRate") -> bool:
    """Whether the rate on disk was worked out after the one held here, by their own stamps; a rate with no
    stamp is never the newer one."""
    def at(rate: "CurrencyRate") -> _dt.datetime | None:
        try:
            said = _dt.datetime.fromisoformat(str(rate.worked_at or "").replace("Z", "+00:00"))
        except ValueError:
            return None
        return said if said.tzinfo is not None else said.replace(tzinfo=_dt.timezone.utc)

    theirs_at, ours_at = at(theirs), at(ours)
    return theirs_at is not None and (ours_at is None or theirs_at > ours_at)


@dataclass
class CurrencyRates:
    """Every currency's ladder (or why it has none), as priced and saved."""

    rates: dict[int, CurrencyRate] = field(default_factory=dict)
    computed_at: str = ""
    notes: list[str] = field(default_factory=list)
    #: The prices snapshot these were worked out from.  What makes "still current"
    #: an exact question rather than a guess about elapsed time.
    priced_from: str = ""

    def get(self, currency_id: int) -> CurrencyRate | None:
        return self.rates.get(int(currency_id))

    def value_of(self, currency_id: int, amount: int) -> int | None:
        rate = self.get(currency_id)
        return None if rate is None else rate.value_of(amount)

    def age_minutes(self, now: _dt.datetime | None = None) -> float | None:
        if not self.computed_at:
            return None
        try:
            stamp = _dt.datetime.fromisoformat(self.computed_at)
        except ValueError:
            return None
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        return (now - stamp).total_seconds() / 60.0

    def to_dict(self) -> dict[str, Any]:
        return {"computed_at": self.computed_at, "priced_from": self.priced_from, "notes": self.notes,
                "rates": {str(k): v.to_dict() for k, v in self.rates.items()}}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "CurrencyRates":
        rates = {int(k): CurrencyRate.from_dict(v) for k, v in (raw.get("rates") or {}).items()}
        return cls(rates, str(raw.get("computed_at") or ""), [str(n) for n in raw.get("notes", [])],
                   priced_from=str(raw.get("priced_from") or ""))

    def save(self, path: Path) -> Path:
        """Written whole - after reading the file again, under its lock: a rate on disk worked out after the
        one held here is kept, and taken into this copy too, so a save from an older copy in memory never
        wipes another program's re-pricing (block 34, section 10d; the check of 687be43, Finding 8: program
        B's save put three of A's rates back to 15 September's values)."""
        from ..records import FileLock

        path.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(path):
            disk = CurrencyRates.load(path)
            if disk is not None:
                for cid, theirs in disk.rates.items():
                    ours = self.rates.get(cid)
                    if ours is None or _worked_later(theirs, ours):
                        self.rates[cid] = theirs
            tmp = mine(path)
            tmp.write_text(json.dumps(self.to_dict(), indent=1), encoding="utf-8")
            replace_patiently(tmp, path)
        return path

    @classmethod
    def load(cls, path: Path) -> "CurrencyRates | None":
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return cls.from_dict(raw)


# ----------------------------------------------------------------------------- #
# Routes (found once, priced often)                                              #
# ----------------------------------------------------------------------------- #

@dataclass
class Route:
    """One way to turn a currency into gold, without a price attached."""

    kind: str                              # offer | pact | recipe
    currency_id: int
    price: int                             # units of the currency per purchase (pact: typical)
    output_id: int | None = None           # what a purchase gives (offer, recipe)
    quantity: int = 1                      # units of output per purchase
    vendor: str = ""
    offer_id: int | None = None
    recipe_id: int | None = None
    cap: int | None = None                 # purchases allowed today, when capped
    cap_note: str = ""
    extra: list[dict[str, Any]] = field(default_factory=list)   # other costs per purchase: {kind, id, amount}
    pools: dict[str, list[dict[str, Any]]] = field(default_factory=dict)   # pact: rarity -> [{item_id, price, quantity}]
    fixed: list[dict[str, Any]] = field(default_factory=list)              # pact: [{item_id, price, quantity}]
    agents: int = 6

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "Route":
        allowed = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in raw.items() if k in allowed})


@dataclass
class CurrencyRoutes:
    routes: dict[int, list[Route]] = field(default_factory=dict)
    waiting: dict[int, list[str]] = field(default_factory=dict)
    offers_seen: dict[int, int] = field(default_factory=dict)
    found_at: str = ""
    fingerprint: dict[str, Any] = field(default_factory=dict)
    #: How long the search took, so the refresh job's health row can say
    #: "currency routes worked out 06:12, 131 s" (block 13, section 1c).
    seconds: float = 0.0

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"found_at": self.found_at, "fingerprint": self.fingerprint, "seconds": round(self.seconds, 1),
                   "routes": {str(k): [r.to_dict() for r in v] for k, v in self.routes.items()},
                   "waiting": {str(k): v for k, v in self.waiting.items()},
                   "offers_seen": {str(k): v for k, v in self.offers_seen.items()}}
        tmp = mine(path)
        tmp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        replace_patiently(tmp, path)
        return path

    @classmethod
    def load(cls, path: Path) -> "CurrencyRoutes | None":
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        try:
            seconds = float(raw.get("seconds") or 0.0)
        except (TypeError, ValueError):
            seconds = 0.0
        return cls({int(k): [Route.from_dict(r) for r in v] for k, v in raw.get("routes", {}).items()},
                   {int(k): [str(x) for x in v] for k, v in raw.get("waiting", {}).items()},
                   {int(k): int(v) for k, v in raw.get("offers_seen", {}).items()},
                   str(raw.get("found_at") or ""), dict(raw.get("fingerprint") or {}), seconds)


def fingerprint_of(game_build: Any, versions: Mapping[str, str], mysticcrafting: str | None,
                   pact: Any) -> dict[str, Any]:
    """The one arithmetic of what the route search depended on.

    Both ways of asking go through here - from a built graph, and from the files
    on disk without building one (the refresh job asks the second way, every
    pass, and must get the very answer a window gets the first way) - so the two
    can never drift apart (block 13, section 1c).
    """
    fingerprint: dict[str, Any] = {"game_build": game_build, "versions": dict(versions)}
    if mysticcrafting is not None:
        fingerprint["mysticcrafting"] = mysticcrafting
    if pact is not None and pact.loaded:
        fingerprint["pact"] = {"agents": len(pact.agents), "pool": len(pact.pool_ids), "fetched": str(pact.fetched_at or "")[:10]}
    return fingerprint


def reference_fingerprint(graph: "Graph") -> dict[str, Any]:
    """What the route search depended on: the game build and every loaded dataset's version."""
    return fingerprint_of(graph.market.game_build, graph.reference.versions,
                          graph.curated.version if graph.curated is not None else None,
                          getattr(graph, "pact", None))


def fingerprint_key(fingerprint: Mapping[str, Any]) -> str:
    """A short name for one fingerprint, for a cache kept by it."""
    import hashlib

    return hashlib.sha1(json.dumps(fingerprint, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


# ----------------------------------------------------------------------------- #
# Search                                                                         #
# ----------------------------------------------------------------------------- #

def exchange_rate(graph: "Graph", currencies: Mapping[int, str] | None = None,
                  ladder: tuple[int, ...] = LADDER) -> CurrencyRate:
    """The gem's ladder from the gem exchange the recorder recorded last, stamped with
    that recording's time: the exchange is what it rests on (block 31, section 5)."""
    currencies = currencies if currencies is not None else dict(graph.reference.currencies)
    exchange = graph.market.exchange
    if exchange is None:
        return CurrencyRate(GEM_ID, currencies.get(GEM_ID, "Gem"), "unknown",
                            waiting=["the gem exchange rate has not been recorded yet - start the market recorder"])
    rungs = []
    for amount in ladder:
        coins = exchange.coins_for_gems(amount)
        if coins is not None:
            rungs.append(Rung(amount, amount, coins, (f"sold on the gem exchange at {format_gold(exchange.sell_rate(amount))} per gem "
                                                      f"(rate recorded {exchange.observed_at[:16].replace('T', ' ')})",)))
    return CurrencyRate(GEM_ID, currencies.get(GEM_ID, "Gem"), "exchange", rungs, priced_from=exchange.observed_at,
                        spent_prices={}, spent_rates={}, spent_books={})


def _known_at_start(graph: "Graph", currencies: Mapping[int, str], ladder: tuple[int, ...]) -> dict[int, CurrencyRate]:
    known: dict[int, CurrencyRate] = {}
    known[COIN_ID] = CurrencyRate(COIN_ID, currencies.get(COIN_ID, "Coin"), "coin",
                                  [Rung(a, a, a, ("gold is gold",)) for a in ladder], spent_prices={}, spent_rates={}, spent_books={})
    known[GEM_ID] = exchange_rate(graph, currencies, ladder)
    for name, copper in graph.currency_overrides.items():
        cid = next((c for c, n in currencies.items() if n.lower() == name.lower()), None)
        if cid is not None:
            known[cid] = CurrencyRate(cid, currencies[cid], "override",
                                      [Rung(a, a, int(round(a * copper)), (f"manual override: {format_gold(copper)} per unit (settings graph.currency_values)",))
                                       for a in ladder], spent_prices={}, spent_rates={}, spent_books={})
    return known


def find_routes(graph: "Graph", *, only: Iterable[int] | None = None, ladder: tuple[int, ...] = LADDER,
                progress: Callable[[str], None] | None = None,
                between: Callable[[], None] | None = None) -> CurrencyRoutes:
    """Search the offers and recipes for every currency's routes, in passes until stable.

    ``between`` is called before each currency's search, as ``price_routes`` does
    before each currency's price: after a game update the search is most of the
    walk (100 of 111 seconds on his copied data, 16 September), and a plan build
    that waited for all of it took 105 seconds instead of 48."""
    say = progress or (lambda text: None)
    currencies = dict(graph.reference.currencies)
    wanted = set(int(c) for c in only) if only else set(currencies)
    result = CurrencyRoutes(found_at=_dt.datetime.now(tz=_dt.timezone.utc).isoformat(), fingerprint=reference_fingerprint(graph))
    known = _known_at_start(graph, currencies, ladder)
    if graph.curated is None:
        return result
    pending = [c for c in currencies if c not in known and c in wanted]
    offers_by_currency = {cid: graph.curated.offers_paid_in(cid) for cid in pending}
    result.offers_seen = {cid: len(v) for cid, v in offers_by_currency.items()}
    say(f"{len(pending)} currencies to rate from {sum(len(v) for v in offers_by_currency.values()):,} live offers")
    graph.preload_for_offers([o for offers in offers_by_currency.values() for o in offers])
    for step in range(1, MAX_PASSES + 1):
        added = 0
        for cid in [c for c in pending if c not in known]:
            if between is not None:
                between()
            routes, reasons = _search_currency(graph, cid, offers_by_currency.get(cid, ()), known)
            if routes:
                result.routes[cid] = routes
                result.waiting.pop(cid, None)
                known[cid] = _price_currency(graph, cid, currencies[cid], routes, ladder, known)
                added += 1
                say(f"pass {step}: {currencies[cid]} - {counted(len(routes), 'route')} from {len(offers_by_currency.get(cid, ()))} offers")
            else:
                result.waiting[cid] = reasons
        if not added:
            break
    for cid in pending:
        if cid not in known and not result.waiting.get(cid):
            result.waiting[cid] = ["no live vendor offer is paid in it"] if not offers_by_currency.get(cid) else ["nothing it buys could be priced"]
    return result


def _other_costs(graph: "Graph", cid: int, extra: Iterable[Mapping[str, Any]], purchases: int,
                 known: Mapping[int, CurrencyRate]) -> tuple[int | None, list[str], list[str]]:
    """Gold-equivalent of everything a purchase costs besides ``cid``; what it waits on."""
    total = 0
    parts: list[str] = []
    waits: list[str] = []
    for cost in extra:
        amount = int(cost["amount"]) * purchases
        if cost["kind"] == "currency":
            if int(cost["id"]) == cid:
                continue
            if int(cost["id"]) == COIN:
                total += amount
                parts.append(format_gold(amount))
                continue
            rate = known.get(int(cost["id"]))
            value = rate.value_of(amount) if rate is not None and rate.known else None
            if value is None:
                name = graph.reference.currencies.get(int(cost["id"]), cost["id"])
                if rate is not None and rate.known:
                    waits.append(f"needs {amount:,} {name} (beyond the {rate.capacity:,} that can be spent today through priced routes)")
                else:
                    waits.append(f"needs {amount:,} {name} (unrated)")
                continue
            total += value
            parts.append(f"{amount:,} {rate.name} ({format_gold(value)})")
        else:
            item = graph.reference.items.get(int(cost["id"]))
            price = graph._replacement_price(item, amount) if item is not None else None
            if price is None or price.total is None:
                waits.append(f"needs {amount:,} {item.name if item else 'item ' + str(cost['id'])} (no price)")
                continue
            total += price.total
            parts.append(f"{amount:,} {item.name} ({format_gold(price.total)})")
    return (None if waits else total), parts, waits


def _cap(offer: VendorOffer) -> tuple[int | None, str]:
    caps = []
    if offer.total_cap is not None:
        caps.append((offer.total_cap, f"{offer.total_cap} per account"))
    if offer.daily_cap:
        caps.append((offer.daily_cap, f"{offer.daily_cap} a day"))
    if offer.weekly_cap:
        caps.append((offer.weekly_cap, f"{offer.weekly_cap} a week"))
    if not caps:
        return None, ""
    return min(caps, key=lambda c: c[0])


def _search_currency(graph: "Graph", cid: int, offers: Iterable[VendorOffer],
                     known: Mapping[int, CurrencyRate]) -> tuple[list[Route], list[str]]:
    scored: list[tuple[float, Route]] = []
    grouped: dict[str, list[str]] = {}
    worthless = 0
    losing: list[str] = []
    pact_offers: list[VendorOffer] = []
    for offer in offers:
        if offer.requirement and "festival" in offer.requirement.lower():
            continue
        price = sum(c.amount for c in offer.costs if c.kind == "currency" and c.id == cid)
        if price <= 0:
            continue
        output = graph.reference.items.get(offer.item_id)
        if output is None:
            continue
        if offer.pact_supply:
            pact_offers.append(offer)
            continue
        extra = [{"kind": c.kind, "id": c.id, "amount": c.amount} for c in offer.costs if not (c.kind == "currency" and c.id == cid)]
        others, _, waits = _other_costs(graph, cid, extra, 1, known)
        if others is None:
            key = "; ".join(re.sub(r"needs [\d,]+ ", "needs ", w) for w in waits)
            grouped.setdefault(key, []).append(f"{output.name} for {price:,}")
            continue
        value = graph.value(output, offer.quantity)
        if value.total is None:
            key = f"its value is unknown ({value.recommendation.rstrip('.')})"
            grouped.setdefault(key, []).append(f"{output.name} for {price:,}")
            continue
        net = value.total - others
        if net <= 0:
            if value.losing or value.total > 0:
                losing.append(f"{output.name} for {price:,}" + (f" ({value.losing})" if value.losing and len(losing) < 4 else ""))
            else:
                worthless += 1
            continue
        cap, cap_note = _cap(offer)
        scored.append((net / price, Route("offer", cid, price, output.id, offer.quantity, offer.vendor_name, offer.id, None,
                                          cap, cap_note, extra)))
    pact = _pact_route(graph, cid, pact_offers) if pact_offers else None
    if pact is not None:
        scored.append((float("inf"), pact))          # always kept; priced like the rest
    scored.extend(_recipes_paid_in(graph, cid))
    scored.extend(_wizard_vault_routes(graph, cid))
    scored.sort(key=lambda t: -t[0])
    routes = [route for _, route in scored[:KEPT_ROUTES]]
    reasons = [f"{key}: {counted(len(examples), 'offer')}, e.g. {', '.join(examples[:3])}"
               for key, examples in sorted(grouped.items(), key=lambda kv: -len(kv[1]))]
    if losing and not routes:
        reasons.append(f"a road to gold exists for {counted(len(losing), 'offer')} but loses money at today's prices "
                       f"(re-checked every run), e.g. {'; '.join(losing[:3])}")
    if worthless and not routes:
        reasons.append(f"{counted(worthless, 'offer')} buy things with no road to gold at all (account-bound, nothing to make or redeem)")
    return routes, reasons


def _wizard_vault_routes(graph: "Graph", cid: int) -> list[tuple[float, Route]]:
    """Astral acclaim: the Wizard's Vault's own listings (kept as offers; the game's since block 40)."""
    gw2app = getattr(graph, "gw2app", None)
    if gw2app is None or graph.reference.currencies.get(cid, "").lower() != "astral acclaim":
        return []
    found: list[tuple[float, Route]] = []
    for item_id, count, cost, kind in gw2app.wizard_vault_listings():
        output = graph.reference.items.get(item_id)
        if output is None or cost <= 0:
            continue
        value = graph.value(output, count)
        if value.total is None or value.total <= 0:
            continue
        found.append((value.total / cost, Route("offer", cid, cost, item_id, count, f"Wizard's Vault ({kind})",
                                                 None, None, None,
                                                 "the Wizard's Vault caps how many of these you may buy in a "
                                                 "season; the cap and the season's end are not in the data, so "
                                                 "this is not a way to get any number of them", [])))
    return found


def _recipes_paid_in(graph: "Graph", cid: int) -> list[tuple[float, Route]]:
    """Crafting recipes that spend the currency directly, their output sold."""
    found: list[tuple[float, Route]] = []
    for recipes in graph.reference.recipes_by_output.values():
        for recipe in recipes:
            amount = sum(i.count for i in recipe.ingredients if i.kind == "Currency" and i.id == cid)
            if not amount:
                continue
            output = graph.reference.items.get(recipe.output_item_id)
            if output is None or not graph.tradable(output)[0]:
                continue
            if any(i.kind not in ("Item", "Currency") for i in recipe.ingredients):
                continue
            extra = [{"kind": "item" if i.kind == "Item" else "currency", "id": i.id, "amount": i.count}
                     for i in recipe.ingredients if not (i.kind == "Currency" and i.id == cid)]
            others, _, _ = _other_costs(graph, cid, extra, 1, {})
            if others is None:
                continue
            value = graph.value(output, recipe.output_count)
            if value.total is None or value.total - others <= 0:
                continue
            who, blocked = graph._crafter(recipe)
            if blocked:
                continue
            found.append(((value.total - others) / amount,
                          Route("recipe", cid, amount, output.id, recipe.output_count, who or "any crafter", None, recipe.id,
                                None, "", extra)))
    found.sort(key=lambda t: -t[0])
    return found[:10]


def _pact_route(graph: "Graph", cid: int, offers: list[VendorOffer]) -> Route | None:
    """The Pact Supply Network Agents as one route: one purchase per agent per day."""
    pact = getattr(graph, "pact", None)
    pools: dict[str, list[dict[str, Any]]] = {}
    fixed: list[dict[str, Any]] = []
    pool_ids = set(pact.pool_ids) if pact is not None and pact.loaded else set()
    for offer in offers:
        price = sum(c.amount for c in offer.costs if c.kind == "currency" and c.id == cid)
        if any(not (c.kind == "currency" and c.id == cid) for c in offer.costs):
            continue                                  # mixed Pact offers are not modelled
        output = graph.reference.items.get(offer.item_id)
        if output is None:
            continue
        rarity = output.rarity.lower() if output.id in pool_ids else None
        entry = {"item_id": output.id, "price": price, "quantity": offer.quantity}
        if rarity:
            pools.setdefault(rarity, []).append(entry)
        else:
            fixed.append(entry)
    if not pools and not fixed:
        return None
    agents = len(pact.agents) if pact is not None and pact.agents else 6
    prices = [e["price"] for pool in pools.values() for e in pool] + [e["price"] for e in fixed]
    return Route("pact", cid, int(round(sum(prices) / len(prices))) if prices else 0, None, 1,
                 "Pact Supply Network Agent", None, None, agents, f"{agents} a day, one per agent", [], pools, fixed, agents)


# ----------------------------------------------------------------------------- #
# Pricing                                                                        #
# ----------------------------------------------------------------------------- #

@dataclass
class _Candidate:
    route: Route
    price: int
    cap: int | None
    net_at: Callable[[int], int | None]           # purchases -> net copper
    describe: Callable[[int], str]                # purchases -> route text

    def rate_one(self) -> float | None:
        net = self.net_at(1)
        return None if net is None or net <= 0 else net / self.price


def _offer_candidate(graph: "Graph", cid: int, route: Route, known: Mapping[int, CurrencyRate], name: str) -> _Candidate | None:
    output = graph.reference.items.get(route.output_id or 0)
    if output is None:
        return None
    memo: dict[int, tuple[int | None, str, list[str], int | None, str]] = {}

    def evaluate(purchases: int) -> tuple[int | None, str, list[str], int | None, str]:
        if purchases not in memo:
            result = graph.value(output, purchases * route.quantity)
            others, parts, _ = _other_costs(graph, cid, route.extra, purchases, known)
            total = None if result.total is None or others is None else result.total - others
            how = HOW.get(result.method, result.method)
            if result.method in ("forge", "craft", "open", "salvage", "redeem", "use") and result.steps:
                how += f" ({result.steps[0].note.split(';')[0]})"          # say into what, or how: the whole clause
            memo[purchases] = (total, how, parts, result.total, result.method)
        return memo[purchases]

    def describe(purchases: int) -> str:
        _, how, parts, gross, _ = evaluate(purchases)
        head = (f"{purchases:,}x {output.name}" + (f" ({route.quantity} each)" if route.quantity > 1 else "")
                + (f" crafted by {route.vendor} for {purchases * route.price:,} {name}" if route.kind == "recipe"
                   else f" for {purchases * route.price:,} {name} at {route.vendor}"))
        return (head + (f" plus {', '.join(parts)}" if parts else "") + f", {how} for {format_gold(gross)}"
                + (f" ({route.cap_note})" if route.cap_note else ""))
    return _Candidate(route, route.price, route.cap, lambda p: evaluate(p)[0], describe)


def _pact_candidate(graph: "Graph", cid: int, route: Route, name: str) -> _Candidate | None:
    """Six purchases a day.  Each agent's best buy is the better of the fixed offers and
    the day's draw from each rarity pool; with today's recipes known, those draws are
    the recorded ones."""
    items = graph.reference.items
    pact = getattr(graph, "pact", None)
    now = _dt.datetime.now(tz=_dt.timezone.utc)

    def net_of(entry: Mapping[str, Any]) -> int | None:
        output = items.get(int(entry["item_id"]))
        if output is None:
            return None
        result = graph.value(output, int(entry.get("quantity") or 1))
        return None if result.total is None else max(0, result.total - 0)

    fixed_values = [(net_of(e) or 0, e) for e in route.fixed]
    fixed_best, fixed_entry = max(fixed_values, key=lambda t: t[0], default=(0, None))
    fixed_name = items[int(fixed_entry["item_id"])].name if fixed_entry is not None and fixed_best > 0 else None
    draws: list[list[int]] = []
    pool_notes: list[str] = []
    for rarity, pool in route.pools.items():
        values = [net_of(e) or 0 for e in pool]
        if values:
            draws.append(values)
            pool_notes.append(f"{rarity} pool of {len(values)} (best {format_gold(max(values))}, average {format_gold(sum(values) / len(values))})")
    expected = _expected_max(fixed_best, draws)
    per_agent = [(int(round(expected)), "expected")] * route.agents
    summary = ("the day's draw from each pool or the fixed offers, whichever is better: " + "; ".join(pool_notes)
               + (f"; fixed best {fixed_name} {format_gold(fixed_best)}" if fixed_name else "")
               + " - no source exists for today's draw, so this is the expected value")
    if expected <= 0:
        return None
    locations = ""
    if pact is not None and pact.agents:
        spots = [f"{agent.name} at {location.describe()}" if location else agent.name for agent, location in pact.locations_on(now)]
        locations = "; agents today (they move at 08:00 UTC): " + ", ".join(spots)

    def net_at(purchases: int) -> int | None:
        return int(round(sum(v for v, _ in per_agent[:purchases])))

    def describe(purchases: int) -> str:
        return (f"{counted(purchases, 'Pact Supply Network Agent purchase')} for about {purchases * route.price:,} {name} "
                f"(one item per agent per day): {summary}, about {format_gold(expected)} each{locations}")
    return _Candidate(route, max(1, route.price), route.cap, net_at, describe)


def _expected_max(floor: int, draws: list[list[int]]) -> float:
    """E[max(floor, X1, X2, ...)] for independent uniform draws from the given lists."""
    if not draws:
        return float(floor)
    values = sorted({floor, *[v for pool in draws for v in pool]})
    expected = 0.0
    previous = 0.0
    for v in values:
        below = 1.0 if floor <= v else 0.0
        for pool in draws:
            below *= sum(1 for x in pool if x <= v) / len(pool)
        expected += v * (below - previous)
        previous = below
    return expected


def _price_currency(graph: "Graph", cid: int, name: str, routes: list[Route], ladder: tuple[int, ...],
                    known: Mapping[int, CurrencyRate]) -> CurrencyRate:
    candidates: list[_Candidate] = []
    for route in routes:
        candidate = (_pact_candidate(graph, cid, route, name) if route.kind == "pact"
                     else _offer_candidate(graph, cid, route, known, name))
        if candidate is not None and candidate.rate_one():
            candidates.append(candidate)
    candidates.sort(key=lambda c: -(c.rate_one() or 0))
    return _ladder(cid, name, candidates[:TOP_OFFERS], ladder)


def _ladder(cid: int, name: str, shortlist: list[_Candidate], ladder: tuple[int, ...]) -> CurrencyRate:
    """Spend each rung's amount where the *next* purchase earns most: the candidate with
    the highest marginal rate takes purchases until its marginal falls below the next
    best candidate's, then the next takes over."""
    rungs: list[Rung] = []
    nets: dict[tuple[int, int], int | None] = {}

    def net(i: int, purchases: int) -> int | None:
        if purchases <= 0:
            return 0
        key = (i, purchases)
        if key not in nets:
            nets[key] = shortlist[i].net_at(purchases)
        return nets[key]

    def marginal(i: int, purchases: int) -> float | None:
        after, before = net(i, purchases), net(i, purchases - 1)
        if after is None or before is None:
            return None
        gain = after - before
        return gain / shortlist[i].price if gain > 0 else None

    for amount in ladder:
        remaining = amount
        taken = [0] * len(shortlist)
        for _ in range(400):
            current: list[tuple[float, int]] = []
            for i, candidate in enumerate(shortlist):
                if remaining < candidate.price or (candidate.cap is not None and taken[i] >= candidate.cap):
                    continue
                rate = marginal(i, taken[i] + 1)
                if rate is not None:
                    current.append((rate, i))
            if not current:
                break
            current.sort(reverse=True)
            _, i = current[0]
            floor = current[1][0] if len(current) > 1 else 0.0
            candidate = shortlist[i]
            low = taken[i] + 1
            high = taken[i] + remaining // candidate.price
            if candidate.cap is not None:
                high = min(high, candidate.cap)
            while low < high:
                mid = (low + high + 1) // 2
                rate = marginal(i, mid)
                if rate is not None and rate >= floor:
                    low = mid
                else:
                    high = mid - 1
            remaining -= (low - taken[i]) * candidate.price
            taken[i] = low
        value = 0
        routes: list[tuple[int, str]] = []
        for i, purchases in enumerate(taken):
            if not purchases:
                continue
            total = net(i, purchases)
            if total is None:
                continue
            value += total
            routes.append((total, shortlist[i].describe(purchases)))
        routes.sort(key=lambda r: -r[0])
        rungs.append(Rung(amount, amount - remaining, value, tuple(text for _, text in routes)))
    return CurrencyRate(cid, name, "derived", rungs)


def spends(routes: CurrencyRoutes, wanted: Iterable[int]) -> set[int]:
    """``wanted`` plus every currency their routes spend, and so on down.

    Pricing one currency means pricing what its routes pay with, or the pass that
    needs it waits for ever.  Following that down is the difference between
    pricing three currencies and pricing all of them.
    """
    needed: set[int] = set()
    stack = [int(c) for c in wanted]
    while stack:
        cid = stack.pop()
        if cid in needed:
            continue
        needed.add(cid)
        for route in routes.routes.get(cid, ()):
            for extra in route.extra:
                if extra["kind"] == "currency":
                    stack.append(int(extra["id"]))
    return needed


def price_routes(graph: "Graph", routes: CurrencyRoutes, *, only: Iterable[int] | None = None,
                 ladder: tuple[int, ...] = LADDER,
                 progress: Callable[[str], None] | None = None,
                 between: Callable[[], None] | None = None) -> CurrencyRates:
    """Re-price kept routes against the market, in dependency passes (a route that
    spends another currency waits until that one is priced).

    ``only`` prices just those currencies and whatever their routes spend; the
    others are left out of the answer entirely, for the caller to merge with what
    it already had."""
    say = progress or (lambda text: None)
    currencies = dict(graph.reference.currencies)
    result = CurrencyRates(computed_at=_dt.datetime.now(tz=_dt.timezone.utc).isoformat())
    known = _known_at_start(graph, currencies, ladder)
    wanted = spends(routes, only) if only is not None else None
    pending = [cid for cid in routes.routes if cid not in known and (wanted is None or cid in wanted)]
    for _ in range(MAX_PASSES):
        added = 0
        for cid in [c for c in pending if c not in known]:
            needs = {int(e["id"]) for r in routes.routes[cid] for e in r.extra
                     if e["kind"] == "currency" and int(e["id"]) not in (COIN, cid)}
            if any(n not in known for n in needs):
                continue
            if between is not None:
                # A place to step aside: whoever holds the engine for this walk
                # lets a waiting plan build have it between two currencies.
                between()
            # Which prices this currency's routes read, kept with its figure: a newer
            # sweep makes it stale only when one of these moved (block 26, section 4).
            from .loaders import book_marks_read, books_read, prices_read, spent_prices

            with prices_read() as ids, books_read() as books, book_marks_read() as marks:
                known[cid] = _price_currency(graph, cid, currencies.get(cid, str(cid)), routes.routes[cid], ladder,
                                             known)
            known[cid].offers_seen = routes.offers_seen.get(cid, 0)
            known[cid].spent_prices = spent_prices(graph.market.prices, ids)
            known[cid].spent_books = dict(books)
            known[cid].spent_book_marks = dict(marks)
            known[cid].spent_reference = fingerprint_key(routes.fingerprint) if routes.fingerprint else ""
            # ...and the other currencies it is priced through, as they stood (block 31,
            # section 5): it moves when one of them does.
            known[cid].spent_rates = {n: rungs_of(known.get(n)) for n in sorted(needs)}
            added += 1
        if not added:
            break
    for cid, reasons in routes.waiting.items():
        if wanted is not None and cid not in wanted:
            continue
        if cid not in known:
            known[cid] = CurrencyRate(cid, currencies.get(cid, str(cid)), "unknown", waiting=reasons[:12],
                                      offers_seen=routes.offers_seen.get(cid, 0))
    for cid in pending:
        if cid not in known:
            known[cid] = CurrencyRate(cid, currencies.get(cid, str(cid)), "unknown",
                                      waiting=["its routes spend a currency that could not be priced"],
                                      offers_seen=routes.offers_seen.get(cid, 0))
    if wanted is not None:
        known = {cid: rate for cid, rate in known.items() if cid in wanted}
    result.rates = known
    say(f"priced {sum(1 for r in known.values() if r.known)} currencies; {sum(1 for r in known.values() if not r.known)} unknown")
    return result


def derive(graph: "Graph", *, only: Iterable[int] | None = None, ladder: tuple[int, ...] = LADDER,
           progress: Callable[[str], None] | None = None) -> tuple[CurrencyRoutes, CurrencyRates]:
    """Search, then price: the whole thing in one run."""
    routes = find_routes(graph, only=only, ladder=ladder, progress=progress)
    rates = price_routes(graph, routes, ladder=ladder, progress=progress)
    if only:
        keep = set(int(c) for c in only) | {COIN_ID, GEM_ID}
        rates.rates = {c: r for c, r in rates.rates.items() if c in keep}
    return routes, rates


def describe(rate: CurrencyRate, holding: int | None = None) -> list[str]:
    """Plain lines for one currency: the ladder with routes, or why there is none."""
    head = rate.name
    if holding is not None:
        head += f"  (you hold {holding:,}"
        if rate.known and holding:
            covered, value = rate.spend(holding)
            head += f", worth about {format_gold(value)} spent today"
            if covered < holding:
                head += f"; only {covered:,} of the {holding:,} can be spent today through priced routes, the rest is unknown"
        head += ")"
    lines = [head]
    if rate.source == "override":
        lines.append(f"  manual override from settings: {rate.rungs[0].routes[0] if rate.rungs else ''}")
    if not rate.known:
        lines.append("  unknown - no priced route" + (f" ({rate.offers_seen:,} live offers looked at)" if rate.offers_seen else ""))
        for reason in rate.waiting:
            lines.append(f"    waiting on: {reason}")
        return lines
    for rung in rate.rungs:
        if not rung.spent:
            lines.append(f"  {rung.amount:>9,} spent today: nothing can be spent through priced routes")
            continue
        per_thousand = format_gold(rung.value / rung.spent * 1000)
        head = f"  {rung.amount:>9,} spent today: worth about {format_gold(rung.value)} ({per_thousand} per 1,000)"
        if rung.spent < rung.amount:
            head += f" - only {rung.spent:,} can be spent today through priced routes"
        lines.append(head)
        for route in rung.routes:
            lines.append(f"      via {route}")
    return lines


HEADING = ("Each rung is what that amount is worth spent today, through the best-paying routes in order; "
           "a route limited per day or per account counts once.")

__all__ = ["CurrencyRates", "CurrencyRate", "CurrencyRoutes", "Route", "Rung", "derive", "find_routes", "price_routes",
           "reference_fingerprint", "fingerprint_of", "fingerprint_key", "describe", "HEADING", "LADDER"]
