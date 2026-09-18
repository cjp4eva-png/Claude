"""One place that builds the graph from settings, so the command line and the
recorder load the same data the same way."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from gw2api.settings import Settings

from ..account import AccountState
from ..recipes import Disagreements, RecipeBook
from .curated import MysticCraftingData
from .currencies import CurrencyRates
from .drops import DropResearch
from .gw2app_data import Gw2AppData
from .loaders import MarketData, ReferenceData
from .pact import PactSupply
from .places import Places
from .research import ForgeResearch
from ..sources.wiki_promotions import by_output_name
from .salvage import SalvageResearch
from .valuation import Graph
from .vault import VaultSeason


def state_path(settings: Settings, *parts: str) -> Path:
    return Path(settings.storage.state_directory).joinpath(*parts)


def rates_path(settings: Settings) -> Path:
    return state_path(settings, "graph", "currency-rates.json")


def routes_path(settings: Settings) -> Path:
    return state_path(settings, "graph", "currency-routes.json")


def load_market(settings: Settings) -> MarketData:
    """The recorder's latest prices and order books, as every reader of them loads them.

    One place, because the window reads them again on their own when a newer
    sweep lands (step 6, block 6, section 1) and a second spelling of this would
    drift from the one the graph was built with.
    """
    from ..viewer import is_viewer, state_for_reading

    return MarketData.load(settings.storage.directory, state_path(settings, "market", "index"),
                           published_index_dir=state_for_reading(settings, "market", "index")
                           if is_viewer(settings) else None)


def build_graph(settings: Settings) -> Graph:
    reference = ReferenceData.load(settings.reference.directory)
    from ..viewer import is_viewer

    market = load_market(settings)
    account = AccountState.load(settings.storage.directory)
    curated = MysticCraftingData.load(settings.reference.directory)
    places = Places.load(settings.reference.directory)
    promotions = by_output_name(settings.reference.directory)
    research = ForgeResearch.load(settings.reference.directory,
                                  {name: ids[0] for name, ids in reference._by_name.items() if len(ids) == 1})
    gw2app = Gw2AppData(settings.reference.directory, settings.storage.state_directory,
                        bundled=is_viewer(settings))
    drops = DropResearch.load(settings.reference.directory, reference.items, reference.currencies, gw2app=gw2app)
    salvage = SalvageResearch.load(settings.reference.directory, reference.items, reference.currencies)
    pact = PactSupply.load(settings.reference.directory)
    vault = VaultSeason.load(settings.reference.directory)
    rates = CurrencyRates.load(rates_path(settings))
    yours = RecipeBook.load(settings.storage.state_directory)
    disagreements = Disagreements.load(settings.storage.state_directory)
    return Graph(reference, market, account, curated=curated, places=places, research=research, promotions=promotions, drops=drops,
                 salvage=salvage, pact=pact, vault=vault, gw2app=gw2app, currency_rates=rates, yours=yours, disagreements=disagreements,
                 currency_overrides=settings.graph.currency_values,
                 journal=state_path(settings, "graph", "pays-for-itself.jsonl"))


def stale_currencies(graph: Graph, wanted: Iterable[int] | None = None) -> set[int]:
    """Which of ``wanted`` were worked out from older prices than this graph holds.

    Asked per currency rather than per file: a route walk prices only the currencies
    it pays in, so the rest keep whatever they had, each with its own age.  With no
    ``wanted`` the question is asked of every currency that has a rate.
    """
    rates = graph.currency_rates
    prices_at = graph.market.prices_at
    if wanted is not None and not wanted:
        return set()
    if rates is None or not prices_at:
        return set(int(c) for c in wanted) if wanted is not None else set()
    asking = set(int(c) for c in wanted) if wanted is not None else set(rates.rates)
    return {cid for cid in asking
            if rates.rates.get(cid) is None or rates.rates[cid].priced_from != prices_at}


def rates_are_current(settings: Settings, graph: Graph) -> bool:
    """Was every saved rate worked out from the prices this graph is holding?"""
    rates = graph.currency_rates
    return bool(rates is not None and rates.rates and graph.market.prices_at and not stale_currencies(graph))


def ensure_rates(settings: Settings, graph: Graph, *, only: Iterable[int] | None = None,
                 force: bool = False, save: bool = True,
                 between: Any = None) -> tuple[CurrencyRates, bool]:
    """What the wallet currencies are worth, worked out from the prices this graph
    already holds.

    On demand, never on a timer.  Each figure is kept until a newer prices snapshot
    lands, and written to the rates file so every reader - this window, the typed
    commands, the scanner later - sees the same figure, with its age.  The route
    search itself is redone only when the reference data changed.

    ``only`` prices just those currencies and whatever their routes spend, merging
    them into what is already saved.  That is what a route walk asks for: pricing
    all of them walks a value route for each and costs a couple of minutes, while a
    road usually pays in one or two, or none.  Without it every currency is priced,
    which is what the typed command does when run by hand.

    ``save`` off works the figures out into this graph and writes nothing at
    all.  That is for a reader who is only asking - the golden questions - and
    must not leave a mark on the owner's store for having asked.

    Returns the rates and whether anything was worked out afresh.
    """
    from .currencies import CurrencyRoutes, find_routes, price_routes, reference_fingerprint

    wanted = None if only is None else set(int(c) for c in only)
    if not force:
        if wanted is None and rates_are_current(settings, graph):
            return graph.currency_rates, False           # type: ignore[return-value]
        if wanted is not None and not stale_currencies(graph, wanted):
            return graph.currency_rates or CurrencyRates(), False
    routes = CurrencyRoutes.load(routes_path(settings))
    if routes is None or routes.fingerprint != reference_fingerprint(graph):
        routes = find_routes(graph, between=between)
        if save:
            routes.save(routes_path(settings))
    priced = price_routes(graph, routes, only=wanted, between=between)
    stamp = graph.market.prices_at or ""
    for rate in priced.rates.values():
        rate.priced_from = stamp
    merged = graph.currency_rates if (wanted is not None and graph.currency_rates is not None) else CurrencyRates()
    merged.rates.update(priced.rates)
    merged.computed_at = priced.computed_at
    if wanted is None:
        merged.priced_from = stamp
        merged.notes = priced.notes
    if save:
        merged.save(rates_path(settings))
    graph.currency_rates = merged
    return merged, True


#: What a money line says while a currency the plan pays in has no rate yet.
#: Never a blank, and never nought: nought is a price and this is an absence.
BEING_WORKED_OUT = "currency values being worked out"


def currencies_a_plan_pays_in(plans: Iterable[Any], graph: Graph) -> set[int]:
    """Which wallet currencies these plans' routes actually pay in.

    A currency step becomes a line of its own, carrying the currency's own name,
    and a vendor way in a line's fold names the currency it charges.  Both are
    turned back into ids off the reference list, so a leg that is not a wallet
    currency at all - a salvage kit's charges, already priced in gold - matches
    nothing and is skipped.  Coin and gems are left out: coin is gold, and the
    gem rate comes from the exchange, so neither is ever worked out from a route.

    This is the plan's half of what ``currencies_paid_in`` does for a Get more
    walk, and it exists for the same reason: pricing all seventy-nine costs a
    couple of minutes, and a plan usually pays in one or two, or none.
    """
    from .currencies import COIN_ID, GEM_ID

    by_name = {str(name).lower(): int(cid)
               for cid, name in (graph.reference.currencies or {}).items()
               if int(cid) not in (COIN_ID, GEM_ID)}
    found: set[int] = set()
    for plan in plans:
        for line in getattr(plan, "lines", ()) or ():
            if getattr(line, "source", "") == "currency" or getattr(line, "kind", "") == "currency":
                cid = by_name.get(str(getattr(line, "step", "")).lower())
                if cid is not None:
                    found.add(cid)
            for way in getattr(line, "ways", ()) or ():
                cid = by_name.get(str((way or {}).get("currency") or "").lower())
                if cid is not None:
                    found.add(cid)
    return found


def price_what_the_plans_spend(settings: Settings, graph: Graph, plans: Iterable[Any],
                               *, save: bool = True, between: Any = None) -> tuple[set[int], bool]:
    """Work out what these plans pay in, where the saved figure is older than the
    prices in hand.

    The same path a Get more walk takes, asked by whoever built a plan: the rates
    file is made when it is missing and a currency is re-priced when a newer
    prices snapshot has landed.  On demand, never on a timer, kept until the next
    snapshot.

    Returns the currencies it worked on and whether anything was worked out
    afresh, so the caller can decide whether the plan is worth rebuilding.  A
    failure here is never raised: the last saved figure with its age beats no
    answer at all, and no screen waits on this.

    ``save`` off keeps the figures in this graph and writes nothing: asking a
    question about the owner's data must not change the owner's data.
    """
    rates = graph.currency_rates
    first_run = rates is None or not rates.rates
    wanted = currencies_a_plan_pays_in(plans, graph)
    stale = stale_currencies(graph, wanted)
    if not first_run and not stale:
        return set(), False
    try:
        # The very first time, when there is no rates file at all, every currency
        # is worked out - the same thing the typed command does by hand.  The
        # cost model weighs routes against currency values it never ends up
        # spending, so a plan built with only its own currencies priced chooses
        # a different route from one built on a full file, and two machines
        # would disagree about the same project.  After that first minute it is
        # only ever the ones this plan pays in, and only the stale ones.
        _, worked_out = ensure_rates(settings, graph, only=None if first_run else stale,
                                     save=save, between=between)
    except Exception:                    # noqa: BLE001 - an old rate with its age beats none
        return stale, False
    return (set(graph.currency_rates.rates) if first_run else stale), worked_out


def prices_behind_the_rates(graph: Graph, wanted: Iterable[int] | None = None) -> str:
    """When the prices behind these rates were taken, oldest first.

    The money on a plan is gold prices and currency rates together, and the rates
    rest on a prices snapshot of their own.  The oldest of the two is the honest
    age to show, because that is the oldest thing the figure depends on.
    """
    rates = graph.currency_rates
    stamps = [graph.market.prices_at or ""]
    if rates is not None and rates.rates:
        asking = set(int(c) for c in wanted) if wanted is not None else set(rates.rates)
        for cid in asking:
            rate = rates.rates.get(cid)
            if rate is not None:
                stamps.append(rate.priced_from or rates.priced_from or "")
    real = [s for s in stamps if s]
    return min(real) if real else ""


__all__ = ["build_graph", "load_market", "ensure_rates", "rates_are_current", "stale_currencies", "rates_path", "routes_path",
           "state_path", "currencies_a_plan_pays_in", "price_what_the_plans_spend",
           "prices_behind_the_rates", "BEING_WORKED_OUT"]
