"""Node and edge shapes for the conversion graph, plus money formatting.

Everything is in copper, as the API reports it: 1 gold = 100 silver =
10,000 copper.  Formatting happens at the edge of the program, never inside
the arithmetic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence, Iterable

from ..words import counted  # noqa: F401 - the one plural, beside the money words (block 15, 1c)

GOLD = 10_000
SILVER = 100

#: Ordered from most to least trustworthy.  A path is as good as its worst edge.
CONFIDENCE_ORDER: tuple[str, ...] = ("confirmed", "curated", "estimated", "unknown")

#: Flags from /v2/items that mean "cannot be listed on the trading post".
BOUND_FLAGS: frozenset[str] = frozenset({"AccountBound", "SoulbindOnAcquire", "MonsterOnly"})


def worst(*levels: str) -> str:
    """The lowest confidence among ``levels`` - what a path inherits."""
    ranked = [CONFIDENCE_ORDER.index(l) if l in CONFIDENCE_ORDER else len(CONFIDENCE_ORDER) for l in levels]
    return CONFIDENCE_ORDER[min(max(ranked), len(CONFIDENCE_ORDER) - 1)] if ranked else "unknown"


def format_gold(copper: float | int | None) -> str:
    """``1234567`` -> ``123g 45s 67c``; ``None`` -> ``unknown``."""
    if copper is None:
        return "unknown"
    value = int(round(copper))
    sign = "-" if value < 0 else ""
    value = abs(value)
    gold, rest = divmod(value, GOLD)
    silver, copper_part = divmod(rest, SILVER)
    parts = []
    if gold:
        parts.append(f"{gold:,}g")
    if silver or gold:
        parts.append(f"{silver:02d}s" if gold else f"{silver}s")
    parts.append(f"{copper_part:02d}c" if (gold or silver) else f"{copper_part}c")
    return sign + " ".join(parts)


@dataclass(frozen=True)
class Item:
    id: int
    name: str
    type: str
    rarity: str
    level: int
    vendor_value: int
    flags: frozenset[str]
    icon: str = ""
    chat_link: str = ""
    #: An upgrade component's details.infusion_upgrade_flags - "Infusion",
    #: "Enrichment" - what says it sits in a gear slot's infusion socket (block 21).
    infusion_flags: frozenset[str] = frozenset()

    @property
    def bound(self) -> bool:
        return bool(self.flags & BOUND_FLAGS)

    @property
    def no_sell(self) -> bool:
        return "NoSell" in self.flags

    @classmethod
    def from_payload(cls, row: Mapping[str, Any]) -> "Item":
        details = row.get("details")
        return cls(
            id=int(row["id"]),
            name=str(row.get("name") or f"item {row['id']}"),
            type=str(row.get("type") or "unknown"),
            rarity=str(row.get("rarity") or "unknown"),
            level=int(row.get("level") or 0),
            vendor_value=int(row.get("vendor_value") or 0),
            flags=frozenset(str(f) for f in (row.get("flags") or ())),
            icon=str(row.get("icon") or ""),
            chat_link=str(row.get("chat_link") or ""),
            infusion_flags=frozenset(str(f) for f in (details.get("infusion_upgrade_flags") or ()))
            if isinstance(details, Mapping) else frozenset(),
        )


@dataclass(frozen=True)
class Ingredient:
    kind: str        # Item | Currency | GuildUpgrade
    id: int
    count: int


@dataclass(frozen=True)
class Recipe:
    id: int
    output_item_id: int
    output_count: int
    ingredients: tuple[Ingredient, ...]
    disciplines: tuple[str, ...]
    min_rating: int
    time_ms: int
    flags: tuple[str, ...]
    type: str

    @classmethod
    def from_payload(cls, row: Mapping[str, Any]) -> "Recipe":
        # The client buckets enum values it does not know as "unknown" and keeps
        # the raw string beside them; prefer the raw string for display.
        recipe_type = str(row.get("type") or "unknown")
        if recipe_type == "unknown":
            for unknown in row.get("unknown_enums") or ():
                if isinstance(unknown, Mapping) and unknown.get("field") == "type" and unknown.get("raw"):
                    recipe_type = str(unknown["raw"])
                    break
        ingredients = []
        for raw in row.get("ingredients") or ():
            if "type" in raw:                       # 2022 schema
                ingredients.append(Ingredient(str(raw["type"]), int(raw["id"]), int(raw.get("count") or 0)))
            elif "item_id" in raw:                  # older schema, items only
                ingredients.append(Ingredient("Item", int(raw["item_id"]), int(raw.get("count") or 0)))
        return cls(
            id=int(row["id"]),
            output_item_id=int(row["output_item_id"]),
            output_count=max(1, int(row.get("output_item_count") or 1)),
            ingredients=tuple(ingredients),
            disciplines=tuple(str(d) for d in (row.get("disciplines") or ())),
            min_rating=int(row.get("min_rating") or 0),
            time_ms=int(row.get("time_to_craft_ms") or 0),
            flags=tuple(str(f) for f in (row.get("flags") or ())),
            type=recipe_type,
        )


@dataclass(frozen=True)
class Tier:
    """One rung of an order book: ``quantity`` units at ``unit_price``."""

    unit_price: int
    quantity: int


@dataclass(frozen=True)
class Beyond:
    """What one side of a recorded book holds past the levels kept (block 18,
    section 2): how many more levels, and how many units in them."""

    levels: int = 0
    quantity: int = 0

    @classmethod
    def read(cls, raw: Any) -> "Beyond":
        """A book row's ``buys_beyond`` / ``sells_beyond``; nothing for a whole book."""
        if not isinstance(raw, dict):
            return cls()
        try:
            return cls(max(0, int(raw.get("levels") or 0)), max(0, int(raw.get("quantity") or 0)))
        except (TypeError, ValueError):
            return cls()


#: What a walk that reaches the last recorded level with units still to place
#: says, wherever a screen shows the walk (block 18, section 2), letter for letter.
BEYOND_WORDS = "the book is recorded to its top {n} levels; {q} more units are listed deeper"


@dataclass(frozen=True)
class Book:
    """An item's order book as recorded: buys highest-first, sells lowest-first.

    Since block 18 a recorded book keeps its top levels only; ``buys_beyond``
    and ``sells_beyond`` say how many levels and units lie deeper, so the totals
    and the level counts read the same as the whole book's did."""

    item_id: int
    buys: tuple[Tier, ...]
    sells: tuple[Tier, ...]
    observed_at: str
    snapshot: str            # which sweep it came from (full or watch lane)
    buys_beyond: Beyond = Beyond()
    sells_beyond: Beyond = Beyond()

    @property
    def best_buy(self) -> int | None:
        return self.buys[0].unit_price if self.buys else None

    @property
    def best_sell(self) -> int | None:
        return self.sells[0].unit_price if self.sells else None

    @property
    def demand(self) -> int:
        return sum(t.quantity for t in self.buys) + self.buys_beyond.quantity

    @property
    def supply(self) -> int:
        return sum(t.quantity for t in self.sells) + self.sells_beyond.quantity

    @property
    def buy_levels(self) -> int:
        """Every price level of the buy side, the ones past the recorded top included."""
        return len(self.buys) + self.buys_beyond.levels

    @property
    def sell_levels(self) -> int:
        return len(self.sells) + self.sells_beyond.levels

    def deeper(self, side: str, unplaced: int) -> str:
        """The block's sentence when a walk of ``side`` ("buys" or "sells") ran off
        the last recorded level with ``unplaced`` units still to place and the
        book goes deeper; "" otherwise - never when nothing was cut."""
        return deeper_words(self.buys if side == "buys" else self.sells,
                            self.buys_beyond if side == "buys" else self.sells_beyond, unplaced)


def deeper_words(kept: Sequence[Any], beyond: Beyond, unplaced: int) -> str:
    """The sentence for a walk over ``kept`` levels that still had ``unplaced``
    units to place where ``beyond`` says the book goes on; "" when it does not."""
    if unplaced <= 0 or beyond.levels <= 0:
        return ""
    return BEYOND_WORDS.format(n=len(kept), q=f"{beyond.quantity:,}")


@dataclass
class Step:
    """One leg of a route, in the words the screen shows."""

    kind: str                 # tp_sell | vendor_sell | unsellable | tp_buy | craft | currency | unknown
    item_id: int | None
    name: str
    quantity: int
    total: int | None         # copper; None when unknown
    confidence: str
    note: str = ""
    unit_price: float | None = None
    children: list["Step"] = field(default_factory=list)
    #: Units already owned and set against this need (never counted twice).
    have: int = 0
    #: Why this step cannot be done as things stand, with the remedy - or None.
    blocked: str | None = None
    #: Who can do it, e.g. "Babyrasta (Armorsmith 500)".
    crafter: str | None = None
    #: What the owned materials this step's route uses up would fetch if sold
    #: instead (the value model, after fees).  None when that cannot be known.
    opportunity: int | None = None
    #: The finished units of this item already owned, valued the same way.
    #: Kept apart from ``opportunity``: they are used up whichever route is taken.
    owned_opportunity: int | None = None
    #: Where this happens, with a chat code: "Abram, Lion's Arch; nearest waypoint ... [&...]".
    where: str | None = None
    #: Value that comes back along the way (a forge's failure outputs), netted
    #: off the true cost.  Always shown as its own number.
    recovered: int | None = None
    #: What ONE run of this step takes, in the recipe's own order, and how many
    #: runs the plan wants: ("Armored Scale", 100), ("Large Scale", 250) ... and
    #: 2.  The children hold the totals, which is what a plan's other rows are
    #: about; these are what the row says he puts in each time (block 11,
    #: section 7).  A currency ingredient is in here like any other.
    each_run: tuple[tuple[str, int], ...] = ()
    runs: int = 0
    #: What a random result gives, when it is random: the floor, the ceiling and
    #: the average that the number of runs was worked out from.
    gives: tuple[int, int, float] | None = None
    #: Set when this step rests on something the owner told Compass himself:
    #: "you told me - 13 September", or "forged on 13 September at 14:20, you
    #: confirmed".  Every screen shows it beside the line, because a recipe of
    #: his must never be shown as the wiki's.
    told_by: str | None = None

    @property
    def shortfall(self) -> int:
        return max(0, self.quantity - self.have)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind, "item_id": self.item_id, "name": self.name, "quantity": self.quantity,
            "have": self.have, "total": self.total, "unit_price": self.unit_price, "confidence": self.confidence,
            "note": self.note, "blocked": self.blocked, "crafter": self.crafter, "where": self.where,
            "told_by": self.told_by,
            "opportunity": self.opportunity, "owned_opportunity": self.owned_opportunity, "recovered": self.recovered,
            "children": [c.to_dict() for c in self.children],
        }


def ingredients_words(each: "Iterable[tuple[str, int]]") -> str:
    """One run of a recipe in words: "1 Pile of Crystalline Dust + 9 Gold Doubloon
    (3 in each of 3 slots)".

    ONE writer for the plan's rows and the Item screen's Get more (block 14,
    section 4b-iv; list item 60).  The add-on database's forge recipe really
    has three slots of 3 Gold Doubloon, and both wrote "3 Gold Doubloon + 3 Gold
    Doubloon + 3 Gold Doubloon".  At the forge he fills those slots, so the same
    thing in several slots is summed and says so; the order is the recipe's own.
    """
    order: list[str] = []
    slots: dict[str, list[int]] = {}
    for name, count in each:
        if name not in slots:
            order.append(name)
            slots[name] = []
        slots[name].append(int(count))
    said = []
    for name in order:
        counts = slots[name]
        if len(counts) == 1:
            said.append(f"{counts[0]:,} {name}")
        elif len(set(counts)) == 1:
            said.append(f"{sum(counts):,} {name} ({counts[0]:,} in each of {len(counts)} slots)")
        else:
            said.append(f"{sum(counts):,} {name} ({' + '.join(f'{c:,}' for c in counts)} in {len(counts)} slots)")
    return " + ".join(said)


__all__ = [
    "GOLD", "SILVER", "CONFIDENCE_ORDER", "BOUND_FLAGS", "worst", "format_gold", "ingredients_words",
    "Item", "Ingredient", "Recipe", "Tier", "Book", "Beyond", "BEYOND_WORDS", "deeper_words", "Step",
]
