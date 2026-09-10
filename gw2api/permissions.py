"""Feature -> scope mapping and startup validation.

A missing scope is not a runtime error worth discovering three hours into a
sync.  ``/v2/tokeninfo`` is one unauthenticated-cheap call that says exactly
which permissions a key carries, so the client checks it at startup and fails
with the feature *and* the scope named.

Scopes cannot be added to an existing key, so the remedy is always "generate a
new key with these boxes ticked" - never "retry" and never "file a bug".
"""

from __future__ import annotations

from typing import Iterable, Mapping

#: Every scope the API can grant.
ALL_SCOPES: frozenset[str] = frozenset({
    "account", "builds", "characters", "guilds", "inventories", "progression",
    "pvp", "tradingpost", "unlocks", "wallet", "wvw",
})

#: What each feature actually needs.  Extend freely - the check is data-driven.
FEATURE_SCOPES: Mapping[str, frozenset[str]] = {
    "account_sync": frozenset({"account"}),
    "bank": frozenset({"account", "inventories"}),
    "materials": frozenset({"account", "inventories"}),
    "shared_inventory": frozenset({"account", "inventories"}),
    "character_inventory": frozenset({"account", "characters", "inventories"}),
    "character_builds": frozenset({"account", "characters", "builds"}),
    "equipment_tabs": frozenset({"account", "characters", "builds"}),
    "wallet": frozenset({"account", "wallet"}),
    "trading_post_history": frozenset({"account", "tradingpost"}),
    "trading_post_current": frozenset({"account", "tradingpost"}),
    "delivery_box": frozenset({"account", "tradingpost"}),
    "unlocks": frozenset({"account", "unlocks"}),
    "skins_unlocked": frozenset({"account", "unlocks"}),
    "account_recipes": frozenset({"account", "unlocks"}),
    "daily_crafting": frozenset({"account", "progression"}),
    "achievements": frozenset({"account", "progression"}),
    "masteries": frozenset({"account", "progression"}),
    "guild_vault": frozenset({"account", "guilds"}),
    "pvp_stats": frozenset({"account", "pvp"}),
    "wvw_stats": frozenset({"account", "wvw"}),
}

#: Human-readable names for error messages.
FEATURE_LABELS: Mapping[str, str] = {
    "trading_post_history": "trading post history",
    "trading_post_current": "current trading post orders",
    "character_builds": "character build tabs",
    "equipment_tabs": "character equipment tabs",
    "character_inventory": "character inventories",
    "shared_inventory": "shared inventory slots",
    "guild_vault": "guild vault",
    "delivery_box": "trading post delivery box",
    "pvp_stats": "PvP statistics",
    "wvw_stats": "WvW statistics",
    "account_sync": "account sync",
    "account_recipes": "recipes unlocked on the account",
    "daily_crafting": "daily crafting progress",
}


def label_for(feature: str) -> str:
    return FEATURE_LABELS.get(feature, feature.replace("_", " "))


def scopes_for(features: Iterable[str]) -> dict[str, frozenset[str]]:
    """Resolve feature names to required scopes, rejecting unknown features."""
    resolved: dict[str, frozenset[str]] = {}
    unknown: list[str] = []
    for feature in features:
        if feature in FEATURE_SCOPES:
            resolved[feature] = FEATURE_SCOPES[feature]
        else:
            unknown.append(feature)
    if unknown:
        raise KeyError(
            f"unknown feature(s): {', '.join(sorted(unknown))}. "
            f"Known features: {', '.join(sorted(FEATURE_SCOPES))}"
        )
    return resolved


def missing_scopes(
    granted: Iterable[str], features: Iterable[str]
) -> dict[str, tuple[str, ...]]:
    """Per-feature scopes the key does not carry.  Empty dict means all good."""
    have = {s.lower() for s in granted}
    shortfall: dict[str, tuple[str, ...]] = {}
    for feature, needed in scopes_for(features).items():
        gap = tuple(sorted(s for s in needed if s not in have))
        if gap:
            shortfall[feature] = gap
    return shortfall


def explain_missing(shortfall: Mapping[str, Iterable[str]]) -> str:
    """The actionable error text: feature, scope, and what to do about it."""
    lines = []
    for feature in sorted(shortfall):
        scopes = ", ".join(f"`{s}`" for s in shortfall[feature])
        plural = "scopes" if len(tuple(shortfall[feature])) > 1 else "scope"
        lines.append(f"  - {label_for(feature)} needs the {scopes} {plural}, this key doesn't have it")
    needed = sorted({s for scopes in shortfall.values() for s in scopes})
    return (
        "API key is missing permissions required by enabled features:\n"
        + "\n".join(lines)
        + "\n\nPermissions cannot be added to an existing key. Generate a new key at "
        "https://account.arena.net/applications with these scopes ticked: "
        + ", ".join(needed)
    )


__all__ = [
    "ALL_SCOPES",
    "FEATURE_SCOPES",
    "FEATURE_LABELS",
    "scopes_for",
    "missing_scopes",
    "explain_missing",
    "label_for",
]
