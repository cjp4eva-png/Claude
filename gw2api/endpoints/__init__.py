"""Endpoint wrappers.

Import :class:`Endpoints` to get every family hanging off one client:

    api = GW2Client(key)
    endpoints = Endpoints(api)
    prices = endpoints.commerce.prices.sweep(item_ids)
"""

from __future__ import annotations

from typing import Any

from .account import Account, Characters, Wallet
from .base import BulkEndpoint, EndpointFamily, SingletonEndpoint
from .commerce import Commerce, Delivery, Exchange, Listings, Prices, Transactions
from .reference import (
    Achievements,
    Build,
    Currencies,
    Items,
    Professions,
    Recipes,
    Skins,
    Traits,
)


class Endpoints:
    """Every family, bound to one client."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.build = Build(client)
        self.items = Items(client)
        self.recipes = Recipes(client)
        self.skins = Skins(client)
        self.currencies = Currencies(client)
        self.professions = Professions(client)
        self.traits = Traits(client)
        self.achievements = Achievements(client)
        self.commerce = Commerce(client)
        self.account = Account(client)
        self.characters = Characters(client)
        self.wallet = Wallet(client)


__all__ = [
    "Endpoints", "EndpointFamily", "BulkEndpoint", "SingletonEndpoint",
    "Build", "Items", "Recipes", "Skins", "Currencies", "Professions", "Traits",
    "Achievements", "Commerce", "Prices", "Listings", "Exchange", "Transactions",
    "Delivery", "Account", "Characters", "Wallet",
]
