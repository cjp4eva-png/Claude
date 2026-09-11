"""One place that builds the graph from settings, so the command line and the
recorder load the same data the same way."""

from __future__ import annotations

from pathlib import Path

from gw2api.settings import Settings

from ..account import AccountState
from .curated import MysticCraftingData
from .currencies import CurrencyRates
from .drops import DropResearch
from .gw2app_data import Gw2AppData
from .loaders import MarketData, ReferenceData
from .pact import PactSupply
from .places import Places
from .research import ForgeResearch
from .salvage import SalvageResearch
from .valuation import Graph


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
    research = ForgeResearch.load(settings.reference.directory,
                                  {name: ids[0] for name, ids in reference._by_name.items() if len(ids) == 1})
    gw2app = Gw2AppData(settings.reference.directory, settings.storage.state_directory)
    drops = DropResearch.load(settings.reference.directory, reference.items, reference.currencies, gw2app=gw2app)
    salvage = SalvageResearch.load(settings.reference.directory, reference.items, reference.currencies)
    pact = PactSupply.load(settings.reference.directory)
    rates = CurrencyRates.load(rates_path(settings))
    return Graph(reference, market, account, curated=curated, places=places, research=research, drops=drops,
                 salvage=salvage, pact=pact, gw2app=gw2app, currency_rates=rates, currency_overrides=settings.graph.currency_values,
                 journal=state_path(settings, "graph", "pays-for-itself.jsonl"))


def rates_are_current(settings: Settings, graph: Graph) -> bool:
    """Were the saved rates worked out from the prices this graph is holding?"""
    rates = graph.currency_rates
    return bool(rates is not None and rates.rates and graph.market.prices_at
                and rates.priced_from == graph.market.prices_at)


def ensure_rates(settings: Settings, graph: Graph, *, force: bool = False) -> tuple[CurrencyRates, bool]:
    """What the wallet currencies are worth, worked out from the prices this graph
    already holds.

    On demand, never on a timer.  The answer is kept until a newer prices snapshot
    lands, and is written to the rates file so every reader - this window, the typed
    commands, the scanner later - sees the same figure, with its age.  The route
    search itself is redone only when the reference data changed.

    Returns the rates and whether they were worked out afresh.  Pricing walks a
    value route for every currency and takes a couple of minutes on a cold graph,
    so a caller that cannot wait should do this off its own thread; readers that
    do not wait keep using the saved figure and show how old it is.
    """
    from .currencies import CurrencyRoutes, find_routes, price_routes, reference_fingerprint

    if not force and rates_are_current(settings, graph):
        return graph.currency_rates, False               # type: ignore[return-value]
    routes = CurrencyRoutes.load(routes_path(settings))
    if routes is None or routes.fingerprint != reference_fingerprint(graph):
        routes = find_routes(graph)
        routes.save(routes_path(settings))
    rates = price_routes(graph, routes)
    rates.priced_from = graph.market.prices_at or ""
    rates.save(rates_path(settings))
    graph.currency_rates = rates
    return rates, True


__all__ = ["build_graph", "ensure_rates", "rates_are_current", "rates_path", "routes_path", "state_path"]
