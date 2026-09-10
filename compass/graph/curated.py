"""Curated edges from the Mystic Crafting database: Mystic Forge recipes and
vendor purchases (scope spec build-order step 5; document 01 §4).

Read straight from the extracted SQLite file in the reference store, opened
read-only, one query per item as the cost walk touches it.  Confidence is
``curated`` throughout - the data was assembled by the addon's author from
the wiki, not published by ArenaNet - and a forge recipe the database marks
"(random)" is ``estimated`` at best, with the chance coming from a small
curated table that names its source.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..manifest import Manifest
from ..sources.mysticcrafting import open_readonly

CURATED_DIR = Path(__file__).resolve().parent.parent / "curated"
COIN = 1
_WIKI_LINK = re.compile(r"\[\[([^\]|]*)(?:\|([^\]]*))?\]\]")
MISTS_HINTS = ("Eternal Battlegrounds", "Borderlands", "Edge of the Mists", "Obsidian Sanctum", "Armistice Bastion")


def strip_wiki(text: str) -> str:
    """``the festival [[Wintersday]]`` -> ``the festival Wintersday``."""
    return _WIKI_LINK.sub(lambda m: m.group(2) or m.group(1), text or "").strip()


@dataclass(frozen=True)
class ForgeIngredient:
    item_id: int          # 0 when the database could not resolve it (a "Symbol", a token)
    quantity: int
    name: str


@dataclass(frozen=True)
class ForgeRecipe:
    id: int
    name: str
    output_item_id: int
    output_count: int
    ingredients: tuple[ForgeIngredient, ...]
    random: bool          # "(random)" in the database's name: the output is a chance


@dataclass(frozen=True)
class VendorCost:
    kind: str             # currency | item
    id: int
    amount: int           # per purchase


@dataclass(frozen=True)
class VendorOffer:
    id: int
    vendor_id: int
    vendor_name: str
    item_id: int
    quantity: int         # units per purchase
    costs: tuple[VendorCost, ...]
    daily_cap: int | None
    weekly_cap: int | None
    total_cap: int | None
    character_cap: int | None
    requirement: str
    locations: tuple[str, ...]
    x: float | None
    y: float | None
    also_at: int = 0      # other vendors with the identical offer

    @property
    def gold_per_purchase(self) -> int:
        return sum(c.amount for c in self.costs if c.kind == "currency" and c.id == COIN)

    @property
    def in_the_mists(self) -> bool:
        return any(any(h in loc for h in MISTS_HINTS) for loc in self.locations)


class MysticCraftingData:
    """Forge recipes and vendor offers, queried per item from the extracted database."""

    def __init__(self, db_path: Path, *, chances: dict[int, dict[str, Any]] | None = None, version: str = "") -> None:
        self.db_path = db_path
        self.version = version
        self.chances = chances or {}
        self._conn = open_readonly(db_path)
        self._conn.row_factory = sqlite3.Row

    @classmethod
    def load(cls, reference_dir: str | Path) -> "MysticCraftingData | None":
        root = Path(reference_dir)
        db_path = root / "mysticcrafting" / "mysticcrafting-data.db"
        if not db_path.is_file():
            return None
        version = ""
        manifest_path = root / "manifest.json"
        if manifest_path.is_file():
            try:
                entry = Manifest.load(manifest_path).get("mysticcrafting")
                if entry is not None:
                    version = f"{entry.upstream_version or '?'} (loaded {str(entry.fetched_at or '')[:10]})"
            except Exception:  # noqa: BLE001 - the version is a courtesy
                pass
        return cls(db_path, chances=load_forge_chances(), version=version)

    # -- forge -----------------------------------------------------------------

    @lru_cache(maxsize=4096)
    def forge_recipes(self, item_id: int) -> tuple[ForgeRecipe, ...]:
        rows = self._conn.execute(
            "SELECT Id, Name, OutputItemId, OutputQuantity FROM Recipe "
            "WHERE IsMysticForgeRecipe = 1 AND OutputItemId = ? AND OutputQuantity > 0 ORDER BY Id",
            (int(item_id),),
        ).fetchall()
        recipes = []
        for row in rows:
            ingredients = tuple(
                ForgeIngredient(int(i["ItemId"] or 0), int(i["Quantity"] or 0), str(i["Name"] or ""))
                for i in self._conn.execute(
                    'SELECT ItemId, Quantity, Name FROM Ingredient WHERE RecipeId = ? ORDER BY "Index"', (row["Id"],)
                )
            )
            name = str(row["Name"] or "")
            if name.endswith("Average"):
                continue                       # the addon's own averaged pseudo-recipe
            recipes.append(ForgeRecipe(
                id=int(row["Id"]), name=name, output_item_id=int(row["OutputItemId"]),
                output_count=int(row["OutputQuantity"]), ingredients=ingredients,
                random="(random)" in name.lower(),
            ))
        return tuple(recipes)

    def chance(self, item_id: int) -> tuple[float | None, str]:
        entry = self.chances.get(int(item_id))
        if not entry:
            return None, "chance per attempt not known"
        return float(entry["chance"]), f"about {float(entry['chance']):.0%} per attempt (community research)"

    # -- vendors ---------------------------------------------------------------

    @lru_cache(maxsize=4096)
    def vendor_offers(self, item_id: int) -> tuple[VendorOffer, ...]:
        """Live offers for an item, identical offers at many vendors folded into one."""
        rows = self._conn.execute(
            "SELECT vsi.Id, vsi.VendorId, vsi.ItemQuantity, vsi.Requirement, vsi.DailyPurchaseCap, "
            "vsi.WeeklyPurchaseCap, vsi.TotalPurchaseCap, vsi.CharacterPurchaseCap, "
            "v.Name AS VendorName, v.LocationsBlobbed, v.CoordinatesBlobbed "
            "FROM VendorSellsItem vsi JOIN Vendor v ON v.Id = vsi.VendorId "
            "WHERE vsi.ItemId = ? AND vsi.IsHistorical = 0 AND v.IsHistorical = 0 "
            "AND (vsi.Availability = 'Current' OR vsi.Availability = '') "
            "AND (v.Availability = 'Current' OR v.Availability = '') ORDER BY vsi.Id",
            (int(item_id),),
        ).fetchall()
        offers: dict[tuple[Any, ...], VendorOffer] = {}
        for row in rows:
            cost_rows = self._conn.execute(
                "SELECT CurrencyId, ItemId, UnitPrice FROM VendorSellsItemCost WHERE VendorSellsItemId = ?", (row["Id"],)
            ).fetchall()
            costs = tuple(sorted(
                (VendorCost("currency", int(c["CurrencyId"]), int(c["UnitPrice"] or 0)) if int(c["CurrencyId"] or 0)
                 else VendorCost("item", int(c["ItemId"]), int(c["UnitPrice"] or 0))
                 for c in cost_rows if int(c["CurrencyId"] or 0) or int(c["ItemId"] or 0)),
                key=lambda c: (c.kind, c.id),
            ))
            if not costs:
                continue
            try:
                locations = tuple(str(l) for l in json.loads(row["LocationsBlobbed"] or "[]"))
            except ValueError:
                locations = ()
            x = y = None
            try:
                coords = json.loads(row["CoordinatesBlobbed"] or "{}")
                if coords.get("X") or coords.get("Y"):         # {0,0} means unknown, not a place
                    x, y = float(coords["X"]), float(coords["Y"])
            except (ValueError, TypeError, KeyError):
                pass
            offer = VendorOffer(
                id=int(row["Id"]), vendor_id=int(row["VendorId"]), vendor_name=str(row["VendorName"] or "?"),
                item_id=int(item_id), quantity=max(1, int(row["ItemQuantity"] or 1)), costs=costs,
                daily_cap=row["DailyPurchaseCap"], weekly_cap=row["WeeklyPurchaseCap"],
                total_cap=row["TotalPurchaseCap"], character_cap=row["CharacterPurchaseCap"],
                requirement=strip_wiki(str(row["Requirement"] or "")), locations=locations, x=x, y=y,
            )
            key = (offer.quantity, offer.costs, offer.daily_cap, offer.weekly_cap, offer.total_cap,
                   offer.character_cap, offer.requirement)
            existing = offers.get(key)
            if existing is None:
                offers[key] = offer
            else:
                # Keep the representative that has a location; count the rest.
                keep = existing if (existing.x is not None or offer.x is None) else offer
                offers[key] = VendorOffer(**{**keep.__dict__, "also_at": existing.also_at + 1})
        return tuple(offers.values())


def load_forge_chances(path: Path | None = None) -> dict[int, dict[str, Any]]:
    path = path or CURATED_DIR / "forge_chances.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {int(k): v for k, v in raw.items() if k.isdigit() and isinstance(v, dict) and "chance" in v}


__all__ = ["MysticCraftingData", "ForgeRecipe", "ForgeIngredient", "VendorOffer", "VendorCost",
           "load_forge_chances", "strip_wiki", "CURATED_DIR"]
