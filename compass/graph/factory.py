"""One place that builds the graph from settings, so the command line and the
recorder load the same data the same way."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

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


def build_graph(settings: Settings) -> Graph:
    reference = ReferenceData.load(settings.reference.directory)
    market = MarketData.load(settings.storage.directory, state_path(settings, "market", "index"))
    account = AccountState.load(settings.storage.directory)
    curated = MysticCraftingData.load(settings.reference.directory)
    places = Places.load(settings.reference.directory)
    promotions = by_output_name(settings.reference.directory)
    research = ForgeResearch.load(settings.reference.directory,
                                  {name: ids[0] for name, ids in reference._by_name.items() if len(ids) == 1})
    gw2app = Gw2AppData(settings.reference.directory, settings.storage.state_directory)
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
                 force: bool = False) -> tuple[CurrencyRates, bool]:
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
        routes = find_routes(graph)
        routes.save(routes_path(settings))
    priced = price_routes(graph, routes, only=wanted)
    stamp = graph.market.prices_at or ""
    for rate in priced.rates.values():
        rate.priced_from = stamp
    merged = graph.currency_rates if (wanted is not None and graph.currency_rates is not None) else CurrencyRates()
    merged.rates.update(priced.rates)
    merged.computed_at = priced.computed_at
    if wanted is None:
        merged.priced_from = stamp
        merged.notes = priced.notes
    merged.save(rates_path(settings))
    graph.currency_rates = merged
    return merged, True


__all__ = ["build_graph", "ensure_rates", "rates_are_current", "stale_currencies", "rates_path", "routes_path",
           "state_path"]
