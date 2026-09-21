"""Curated edges from the Mystic Crafting database: Mystic Forge recipes and
vendor purchases (scope spec build-order step 5; document 01 §4).

Read straight from the extracted SQLite file in the reference store, opened
read-only, one query per item as the cost walk touches it.  Confidence is
``curated`` throughout - the data was assembled by the addon's author from
the wiki, not published by ArenaNet - and a forge recipe the database marks
"(random)" is ``estimated`` at best, its outcome distribution coming from the
wiki research page (see ``research.py``).
"""

from __future__ import annotations

from ..everywhere import NO_VENDOR_NAME  # the words live in the one lookup (block 14, 4d)

import json
import math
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
_PLACEHOLDER_NAME = re.compile(r"^(BUY|SELL|VENDOR)-\d+$", re.IGNORECASE)


def vendor_display_name(name: str) -> str:
    """The database names some vendors by a placeholder; say so instead of showing it."""
    return NO_VENDOR_NAME if _PLACEHOLDER_NAME.match(name or "") else (name or NO_VENDOR_NAME)


def strip_wiki(text: str) -> str:
    """``the festival [[Wintersday]]`` -> ``the festival Wintersday``."""
    return _WIKI_LINK.sub(lambda m: m.group(2) or m.group(1), text or "").strip()


@dataclass(frozen=True)
class ForgeIngredient:
    item_id: int          # 0 when the database could not resolve it (a "Symbol", a token)
    quantity: int
    name: str
    #: A wallet currency instead of an item, the way ArenaNet's own recipes take
    #: karma.  Only his own recipes set it today (block 11, section 10).
    currency_id: int = 0


@dataclass(frozen=True)
class ForgeRecipe:
    id: int
    name: str
    output_item_id: int
    output_count: int
    ingredients: tuple[ForgeIngredient, ...]
    random: bool          # "(random)" in the database's name: the output is a chance
    #: Set only when the recipe is not this database's: the owner's own, told or
    #: confirmed, with the words the line shows - "you told me - 13 September".
    #: Empty means what it has always meant: the addon database said so.
    told_by: str = ""
    #: Where it happens, when that is not the Mystic Forge: a discipline, or a
    #: vendor's name.  The addon database's forge recipes are all the forge.
    where_words: str = ""
    #: Which kind of road the screen should call it: forge, craft or vendor_buy.
    step_kind: str = ""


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
    pact_supply: bool = False   # a Pact Supply Network Agent: one item per agent per day (curated rule)

    @property
    def gold_per_purchase(self) -> int:
        return sum(c.amount for c in self.costs if c.kind == "currency" and c.id == COIN)


@dataclass(frozen=True)
class Pace:
    """How fast a capped vendor offer can be walked.

    One arithmetic, in one place, because two screens say it in two
    vocabularies: the route note says "weekly cap 10: 32 week(s)" to explain
    a price, and a plan line's fold says "10 a week" beside "32 weeks".  When
    those two disagreed nobody could tell which was right.
    """

    #: ``day`` or ``week``: the period the cap is set on.
    every: str
    #: How many the offer allows in that period, at one vendor.
    many: int
    #: How many vendors have the identical offer: one Funerary Incense a day at
    #: each of eleven renown hearts is eleven a day, not one.
    sellers: int
    #: How many periods the purchases take, and the same in days.
    periods: int
    days: int


def pace_of(offer: "VendorOffer", purchases: int) -> Pace | None:
    """How long ``purchases`` at this offer would take, or None when nothing caps it.

    Daily first, as the cost model has always done: an offer with both caps is
    held by whichever comes round sooner.
    """
    if purchases <= 0:
        return None
    if offer.daily_cap:
        sellers = 1 + max(0, offer.also_at)
        days = math.ceil(purchases / (offer.daily_cap * sellers))
        return Pace(every="day", many=offer.daily_cap, sellers=sellers, periods=days, days=days)
    if offer.weekly_cap:
        weeks = math.ceil(purchases / offer.weekly_cap)
        return Pace(every="week", many=offer.weekly_cap, sellers=1, periods=weeks, days=weeks * 7)
    return None


def curated_version(reference_dir: str | Path) -> str | None:
    """The add-on database's version as the route search records it, or None
    when there is no database (block 13, section 1c: read without opening it)."""
    root = Path(reference_dir)
    if not (root / "mysticcrafting" / "mysticcrafting-data.db").is_file():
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
    return version


class MysticCraftingData:
    """Forge recipes and vendor offers, queried per item from the extracted database."""

    def __init__(self, db_path: Path, *, version: str = "") -> None:
        self.db_path = db_path
        self.version = version
        self._conn = open_readonly(db_path)
        self._conn.row_factory = sqlite3.Row

    @classmethod
    def load(cls, reference_dir: str | Path) -> "MysticCraftingData | None":
        root = Path(reference_dir)
        db_path = root / "mysticcrafting" / "mysticcrafting-data.db"
        version = curated_version(root)
        if version is None:
            return None
        return cls(db_path, version=version)

    # -- forge -----------------------------------------------------------------

    @lru_cache(maxsize=4096)
    def forge_recipes(self, item_id: int) -> tuple[ForgeRecipe, ...]:
        rows = self._conn.execute(
            "SELECT Id, Name, OutputItemId, OutputQuantity FROM Recipe "
            "WHERE IsMysticForgeRecipe = 1 AND OutputItemId = ? AND OutputQuantity > 0 ORDER BY Id",
            (int(item_id),),
        ).fetchall()
        return self._forge_rows(rows)

    @lru_cache(maxsize=4096)
    def other_recipes(self, item_id: int) -> tuple[ForgeRecipe, ...]:
        """The addon's recipes for this item that are NOT forge recipes.

        A crafting recipe is a way of making the thing just as a forge recipe is,
        and the forge watch asks "does anything on record make this" rather than
        "does the forge make this" (block 10, section 1).  The shape is the same
        so one caller can read both.
        """
        rows = self._conn.execute(
            "SELECT Id, Name, OutputItemId, OutputQuantity FROM Recipe "
            "WHERE IsMysticForgeRecipe = 0 AND OutputItemId = ? AND OutputQuantity > 0 ORDER BY Id",
            (int(item_id),),
        ).fetchall()
        return tuple(r for r in self._forge_rows(rows) if not r.random)

    @lru_cache(maxsize=8192)
    def forge_recipes_using(self, item_id: int) -> tuple[ForgeRecipe, ...]:
        """Deterministic forge recipes that consume ``item_id``: what it can be turned into."""
        rows = self._conn.execute(
            "SELECT DISTINCT r.Id, r.Name, r.OutputItemId, r.OutputQuantity FROM Recipe r "
            "JOIN Ingredient i ON i.RecipeId = r.Id "
            "WHERE r.IsMysticForgeRecipe = 1 AND i.ItemId = ? AND r.OutputQuantity > 0 ORDER BY r.Id",
            (int(item_id),),
        ).fetchall()
        return tuple(r for r in self._forge_rows(rows) if not r.random)

    def _forge_rows(self, rows: list[Any]) -> tuple[ForgeRecipe, ...]:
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

    @lru_cache(maxsize=1)
    def vendor_names(self) -> tuple[str, ...]:
        """Every vendor the database knows, by name, for a field that must never
        be typed free.  The placeholders ("BUY-1234") are left out: a name nobody
        can read is not a name he can pick."""
        rows = self._conn.execute("SELECT DISTINCT Name FROM Vendor ORDER BY Name").fetchall()
        found = {str(r["Name"] or "").strip() for r in rows}
        return tuple(sorted(n for n in found if n and not _PLACEHOLDER_NAME.match(n)))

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
            pact = str(row["VendorName"] or "").startswith("Pact Supply Network Agent")
            offer = VendorOffer(
                id=int(row["Id"]), vendor_id=int(row["VendorId"]), vendor_name=vendor_display_name(str(row["VendorName"] or "")),
                item_id=int(item_id), quantity=max(1, int(row["ItemQuantity"] or 1)), costs=costs,
                # The database carries no cap for the Pact Supply Network Agents; the game allows one item per agent per day.
                daily_cap=(1 if pact else row["DailyPurchaseCap"]), weekly_cap=row["WeeklyPurchaseCap"],
                total_cap=row["TotalPurchaseCap"], character_cap=row["CharacterPurchaseCap"],
                requirement=strip_wiki(str(row["Requirement"] or "")), locations=locations, x=x, y=y, pact_supply=pact,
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


    def offers_paid_in(self, currency_id: int) -> tuple[VendorOffer, ...]:
        """Live offers that cost ``currency_id`` (among other things), folded like vendor_offers."""
        rows = self._conn.execute(
            "SELECT DISTINCT vsi.ItemId FROM VendorSellsItemCost c "
            "JOIN VendorSellsItem vsi ON vsi.Id = c.VendorSellsItemId "
            "JOIN Vendor v ON v.Id = vsi.VendorId "
            "WHERE c.CurrencyId = ? AND vsi.ItemId IS NOT NULL AND vsi.IsHistorical = 0 AND v.IsHistorical = 0 "
            "AND (vsi.Availability = 'Current' OR vsi.Availability = '') "
            "AND (v.Availability = 'Current' OR v.Availability = '')",
            (int(currency_id),),
        ).fetchall()
        out: list[VendorOffer] = []
        for row in rows:
            if row["ItemId"] is None:
                continue                          # an offer whose item the database could not resolve
            for offer in self.vendor_offers(int(row["ItemId"])):
                if any(c.kind == "currency" and c.id == int(currency_id) for c in offer.costs):
                    out.append(offer)
        return tuple(out)

    def offers_costing(self, item_id: int) -> tuple[VendorOffer, ...]:
        """Live offers that are *paid* with ``item_id`` (a claim ticket, a statuette):
        the redemption path an account-bound token has, folded like vendor_offers."""
        rows = self._conn.execute(
            "SELECT DISTINCT vsi.ItemId FROM VendorSellsItemCost c "
            "JOIN VendorSellsItem vsi ON vsi.Id = c.VendorSellsItemId "
            "JOIN Vendor v ON v.Id = vsi.VendorId "
            "WHERE c.ItemId = ? AND vsi.ItemId IS NOT NULL AND vsi.IsHistorical = 0 AND v.IsHistorical = 0 "
            "AND (vsi.Availability = 'Current' OR vsi.Availability = '') "
            "AND (v.Availability = 'Current' OR v.Availability = '')",
            (int(item_id),),
        ).fetchall()
        out: list[VendorOffer] = []
        for row in rows:
            if row["ItemId"] is None:
                continue
            for offer in self.vendor_offers(int(row["ItemId"])):
                if any(c.kind == "item" and c.id == int(item_id) for c in offer.costs):
                    out.append(offer)
        return tuple(out)


__all__ = ["MysticCraftingData", "ForgeRecipe", "ForgeIngredient", "VendorOffer", "VendorCost",
           "Pace", "pace_of", "strip_wiki", "vendor_display_name", "CURATED_DIR"]
