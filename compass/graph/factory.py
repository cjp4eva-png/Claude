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


__all__ = ["build_graph", "rates_path", "routes_path", "state_path"]
