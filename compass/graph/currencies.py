"""What a wallet currency is worth in gold, derived from the graph (scope spec
§5.5): every vendor offer paid in it, valued through the full model - sold,
opened, salvaged, redeemed, used, forged - quantity- and cap-aware.

**Passes until stable, all in one run.**  Gold is known; gems come from the
exchange ladder the recorder keeps.  An offer *resolves* a currency when
every other part of its price is known: gold, an item with a replacement
price, or a currency already rated.  Offers whose other parts are still
unrated wait; the passes repeat until one adds nothing.  A mixed offer is
never split between two unrated currencies by guesswork.  What remains
unresolved is listed by name with the offers that would have resolved it and
what each is waiting on - the dead-end log.

**A ladder, not a number.**  For 1,000 / 10,000 / 100,000 / 1,000,000 units
the derivation spends that much of the currency across the best-yielding
offers, best first, each valued at the quantity actually bought (walking the
book) and limited by the offer's caps, and records the route that produced
each rung.  When a plan spends N of a currency its cost is what the first N
would have earned, read from the bottom of the ladder up
(:meth:`CurrencyRates.value_of`).

**Unknown, never zero.**  A currency with no priced route has no rate; the
settings override (``graph.currency_values``) is per currency and nothing is
pre-filled.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping

from .curated import COIN, VendorOffer
from .model import format_gold

if TYPE_CHECKING:  # pragma: no cover
    from .valuation import Graph

COIN_ID = 1
GEM_ID = 4
LADDER = (1_000, 10_000, 100_000, 1_000_000)
TOP_OFFERS = 30                 # best-yielding offers kept per currency for the ladder
MAX_PASSES = 12


@dataclass(frozen=True)
class Rung:
    amount: int                 # units of the currency the rung spends
    spent: int                  # units actually spent through priced routes
    value: int                  # copper those units earn
    routes: tuple[str, ...]     # the offers that produced it, best first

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

    @property
    def known(self) -> bool:
        return bool(self.rungs) and any(r.spent for r in self.rungs)

    def value_of(self, amount: int) -> int | None:
        """What the first ``amount`` units earn, read from the bottom of the ladder up."""
        if amount <= 0:
            return 0
        rungs = [r for r in self.rungs if r.spent]
        if not rungs:
            return None
        previous_amount, previous_value = 0, 0
        for rung in rungs:
            if amount <= rung.spent:
                span = rung.spent - previous_amount
                marginal = (rung.value - previous_value) / span if span else 0.0
                return int(round(previous_value + marginal * (amount - previous_amount)))
            previous_amount, previous_value = rung.spent, rung.value
        # Beyond the top rung: the last marginal rate continues, honestly labelled by the caller.
        last = rungs[-1]
        before = rungs[-2] if len(rungs) > 1 else None
        marginal = ((last.value - before.value) / (last.spent - before.spent)) if before and last.spent > before.spent else last.rate
        return int(round(last.value + marginal * (amount - last.spent)))

    def to_dict(self) -> dict[str, Any]:
        return {"currency_id": self.currency_id, "name": self.name, "source": self.source,
                "rungs": [{"amount": r.amount, "spent": r.spent, "value": r.value, "routes": list(r.routes)} for r in self.rungs],
                "waiting": list(self.waiting), "offers_seen": self.offers_seen}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "CurrencyRate":
        return cls(int(raw["currency_id"]), str(raw.get("name") or ""), str(raw.get("source") or "unknown"),
                   [Rung(int(r["amount"]), int(r["spent"]), int(r["value"]), tuple(str(x) for x in r.get("routes", ())))
                    for r in raw.get("rungs", [])],
                   [str(w) for w in raw.get("waiting", [])], int(raw.get("offers_seen") or 0))


@dataclass
class CurrencyRates:
    """Every currency's ladder (or why it has none), as derived and saved."""

    rates: dict[int, CurrencyRate] = field(default_factory=dict)
    computed_at: str = ""
    notes: list[str] = field(default_factory=list)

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

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"computed_at": self.computed_at, "notes": self.notes,
                   "rates": {str(k): v.to_dict() for k, v in self.rates.items()}}
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        tmp.replace(path)
        return path

    @classmethod
    def load(cls, path: Path) -> "CurrencyRates | None":
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        rates = {int(k): CurrencyRate.from_dict(v) for k, v in raw.get("rates", {}).items()}
        return cls(rates, str(raw.get("computed_at") or ""), [str(n) for n in raw.get("notes", [])])


# ----------------------------------------------------------------------------- #
# Derivation                                                                     #
# ----------------------------------------------------------------------------- #

@dataclass
class _Candidate:
    offer: VendorOffer
    output_name: str
    price: int                  # units of the currency per purchase
    net_one: int                # copper one purchase nets (after the other costs)
    cap: int | None             # purchases the offer allows, when capped
    cap_note: str

    @property
    def rate(self) -> float:
        return self.net_one / self.price


def derive(graph: "Graph", *, only: Iterable[int] | None = None, ladder: tuple[int, ...] = LADDER,
           top: int = TOP_OFFERS, progress: Callable[[str], None] | None = None) -> CurrencyRates:
    """Rate every wallet currency the vendors take, in passes until stable."""
    say = progress or (lambda text: None)
    currencies = dict(graph.reference.currencies)
    wanted = set(int(c) for c in only) if only else set(currencies)
    result = CurrencyRates(computed_at=_dt.datetime.now(tz=_dt.timezone.utc).isoformat())
    known: dict[int, CurrencyRate] = {}
    # Gold and gems are known before the first pass.
    known[COIN_ID] = CurrencyRate(COIN_ID, currencies.get(COIN_ID, "Coin"), "coin",
                                  [Rung(a, a, a, ("gold is gold",)) for a in ladder])
    exchange = graph.market.exchange
    if exchange is not None:
        rungs = []
        for amount in ladder:
            coins = exchange.coins_for_gems(amount)
            if coins is not None:
                rungs.append(Rung(amount, amount, coins, (f"sold on the gem exchange at {format_gold(exchange.sell_rate(amount))} per gem "
                                                          f"(rate recorded {exchange.observed_at[:16].replace('T', ' ')})",)))
        known[GEM_ID] = CurrencyRate(GEM_ID, currencies.get(GEM_ID, "Gem"), "exchange", rungs)
    else:
        known[GEM_ID] = CurrencyRate(GEM_ID, currencies.get(GEM_ID, "Gem"), "unknown",
                                     waiting=["the gem exchange rate has not been recorded yet - start the market recorder"])
    for name, copper in graph.currency_overrides.items():
        cid = next((c for c, n in currencies.items() if n.lower() == name.lower()), None)
        if cid is not None:
            known[cid] = CurrencyRate(cid, currencies[cid], "override",
                                      [Rung(a, a, int(round(a * copper)), (f"manual override: {format_gold(copper)} per unit (settings graph.currency_values)",))
                                       for a in ladder])
    if graph.curated is None:
        result.notes.append("vendor offers are not loaded (run 'python -m compass refresh mysticcrafting'); nothing can be derived")
        result.rates = {c: r for c, r in known.items() if c in wanted}
        return result

    pending = [c for c in currencies if c not in known and c in wanted]
    offers_by_currency: dict[int, tuple[VendorOffer, ...]] = {}
    for cid in pending:
        offers_by_currency[cid] = graph.curated.offers_paid_in(cid)
    say(f"{len(pending)} currencies to rate from {sum(len(v) for v in offers_by_currency.values()):,} live offers")
    graph.preload_for_offers([o for offers in offers_by_currency.values() for o in offers])

    waiting: dict[int, list[str]] = {}
    for step in range(1, MAX_PASSES + 1):
        added = 0
        for cid in [c for c in pending if c not in known]:
            offers = offers_by_currency.get(cid, ())
            candidates, reasons = _candidates(graph, cid, offers, known)
            if candidates:
                rate = _ladder(graph, cid, currencies[cid], candidates, ladder, top, known)
                rate.offers_seen = len(offers)
                known[cid] = rate
                added += 1
                say(f"pass {step}: {currencies[cid]} rated from {len(candidates)} of {len(offers)} offers")
            else:
                waiting[cid] = reasons
        if not added:
            break
    for cid in pending:
        if cid not in known:
            reasons = waiting.get(cid, [])
            offers = offers_by_currency.get(cid, ())
            if not offers:
                reasons = ["no live vendor offer is paid in it"]
            known[cid] = CurrencyRate(cid, currencies[cid], "unknown", waiting=reasons[:12], offers_seen=len(offers))
    result.rates = {c: r for c, r in known.items() if c in wanted or c in (COIN_ID, GEM_ID)}
    return result


def _other_costs(graph: "Graph", cid: int, offer: VendorOffer, purchases: int,
                 known: Mapping[int, CurrencyRate]) -> tuple[int | None, list[str], list[str]]:
    """Gold-equivalent of everything an offer costs besides ``cid``; what it waits on."""
    total = 0
    parts: list[str] = []
    waits: list[str] = []
    for cost in offer.costs:
        amount = cost.amount * purchases
        if cost.kind == "currency" and cost.id == cid:
            continue
        if cost.kind == "currency":
            if cost.id == COIN:
                total += amount
                parts.append(format_gold(amount))
                continue
            rate = known.get(cost.id)
            value = rate.value_of(amount) if rate is not None and rate.known else None
            if value is None:
                waits.append(f"needs {amount:,} {graph.reference.currencies.get(cost.id, cost.id)} (unrated)")
                continue
            total += value
            parts.append(f"{amount:,} {rate.name} ({format_gold(value)})")
        else:
            item = graph.reference.items.get(cost.id)
            price = graph._replacement_price(item, amount) if item is not None else None
            if price is None or price.total is None:
                waits.append(f"needs {amount:,} {item.name if item else f'item {cost.id}'} (no price)")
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
    limit, note = min(caps, key=lambda c: c[0])
    return limit, note


def _candidates(graph: "Graph", cid: int, offers: Iterable[VendorOffer],
                known: Mapping[int, CurrencyRate]) -> tuple[list[_Candidate], list[str]]:
    found: list[_Candidate] = []
    grouped: dict[str, list[str]] = {}          # what an offer waits on -> example outputs
    worthless = 0
    for offer in offers:
        if offer.requirement and "festival" in offer.requirement.lower():
            continue
        price = sum(c.amount for c in offer.costs if c.kind == "currency" and c.id == cid)
        if price <= 0:
            continue
        output = graph.reference.items.get(offer.item_id)
        if output is None:
            continue
        others, _, waits = _other_costs(graph, cid, offer, 1, known)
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
            worthless += 1
            continue
        cap, cap_note = _cap(offer)
        found.append(_Candidate(offer, output.name, price, net, cap, cap_note))
    found.sort(key=lambda c: -c.rate)
    reasons = [f"{key}: {len(examples)} offer(s), e.g. {', '.join(examples[:3])}"
               for key, examples in sorted(grouped.items(), key=lambda kv: -len(kv[1]))]
    if worthless and not found:
        reasons.append(f"{worthless} offer(s) buy things worth nothing in gold (account-bound with no road to gold)")
    return found, reasons


HOW = {"tp_sell": "sold on the trading post", "vendor_sell": "vendored", "open": "opened", "salvage": "salvaged",
       "redeem": "redeemed", "use": "used", "forge": "forged", "craft": "crafted"}


def _ladder(graph: "Graph", cid: int, name: str, candidates: list[_Candidate], ladder: tuple[int, ...],
            top: int, known: Mapping[int, CurrencyRate] | None = None) -> CurrencyRate:
    """Spend each rung's amount where the *next* purchase earns most: the offer with
    the highest marginal rate takes purchases until its marginal falls below the
    next best offer's, then the next takes over.  Every figure is the value model
    at the quantity actually bought, so a book that runs out shows up as a falling
    marginal, not as a flat rate."""
    rungs: list[Rung] = []
    shortlist = candidates[:top]
    items = graph.reference.items
    nets: dict[tuple[int, int], tuple[int | None, Any, list[str]]] = {}
    known = known or {}

    def net(i: int, purchases: int) -> int | None:
        if purchases <= 0:
            return 0
        key = (i, purchases)
        if key not in nets:
            candidate = shortlist[i]
            output = items[candidate.offer.item_id]
            result = graph.value(output, purchases * candidate.offer.quantity)
            others, parts, _ = _other_costs(graph, cid, candidate.offer, purchases, known)
            total = None if result.total is None or others is None else result.total - others
            nets[key] = (total, result, parts)
        return nets[key][0]

    def marginal(i: int, purchases: int) -> float | None:
        """Rate per unit of currency of the ``purchases``-th purchase of offer i."""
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
            best_rate, i = current[0]
            floor = current[1][0] if len(current) > 1 else 0.0
            candidate = shortlist[i]
            low = taken[i] + 1
            high = taken[i] + remaining // candidate.price
            if candidate.cap is not None:
                high = min(high, candidate.cap)
            while low < high:                       # the last purchase whose marginal still beats the runner-up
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
            total, result, parts = nets[(i, purchases)]
            if total is None:
                continue
            value += total
            candidate = shortlist[i]
            output = items[candidate.offer.item_id]
            routes.append((total, f"{purchases:,}x {output.name}" + (f" ({candidate.offer.quantity} each)" if candidate.offer.quantity > 1 else "")
                           + f" for {purchases * candidate.price:,} {name} at {candidate.offer.vendor_name}"
                           + (f" plus {', '.join(parts)}" if parts else "") + f", {HOW.get(result.method, result.method)} for {format_gold(result.total)}"
                           + (f" ({candidate.cap_note})" if candidate.cap_note else "")))
        routes.sort(key=lambda r: -r[0])
        rungs.append(Rung(amount, amount - remaining, value, tuple(text for _, text in routes)))
    return CurrencyRate(cid, name, "derived", rungs)


def describe(rate: CurrencyRate, holding: int | None = None) -> list[str]:
    """Plain lines for one currency: the ladder with routes, or why there is none."""
    lines = [f"{rate.name}" + (f"  (you hold {holding:,}" + (f", worth about {format_gold(rate.value_of(holding))}" if rate.known and holding else "") + ")"
                             if holding is not None else "")]
    if rate.source == "override":
        lines.append(f"  manual override from settings: {rate.rungs[0].routes[0] if rate.rungs else ''}")
    if not rate.known:
        lines.append("  unknown - no priced route" + (f" ({rate.offers_seen:,} live offers looked at)" if rate.offers_seen else ""))
        for reason in rate.waiting:
            lines.append(f"    waiting on: {reason}")
        return lines
    for rung in rate.rungs:
        if not rung.spent:
            lines.append(f"  {rung.amount:>9,}: nothing more can be spent through priced routes")
            continue
        per_thousand = format_gold(rung.value / rung.spent * 1000)
        head = f"  {rung.amount:>9,}: worth about {format_gold(rung.value)} ({per_thousand} per 1,000)"
        if rung.spent < rung.amount:
            head += f" - only {rung.spent:,} can be spent through priced routes"
        lines.append(head)
        for route in rung.routes:
            lines.append(f"      via {route}")
    return lines


__all__ = ["CurrencyRates", "CurrencyRate", "Rung", "derive", "describe", "LADDER"]
