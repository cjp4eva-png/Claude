"""Defensive enum parsing.

ArenaNet does not consider adding an enum value a breaking change, so new
values arrive without a schema bump.  A strict parser turns that into a crash
on a Tuesday; a lax one turns it into a silently dropped field, which is worse.

Both are avoided the same way: unknown values parse to the ``unknown`` bucket
with the raw string preserved, and the sighting is recorded so it surfaces in
operations instead of hiding in a log line.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, MutableMapping, Sequence

UNKNOWN = "unknown"


@dataclass(frozen=True)
class EnumValue:
    """A parsed enum value that never loses the original."""

    enum: str
    value: str          # canonical known value, or "unknown"
    raw: Any            # exactly what the API sent
    known: bool

    @property
    def is_unknown(self) -> bool:
        return not self.known

    def __str__(self) -> str:
        return self.value

    def to_json(self) -> Any:
        """Storable form: the raw string, because raw is the durable fact."""
        return self.raw


#: Known values as of schema 2022-03-23.  Deliberately not exhaustive-by-faith:
#: the point of the registry is that being wrong here is harmless.
KNOWN_ENUMS: Mapping[str, frozenset[str]] = {
    "ItemType": frozenset({
        "Armor", "Back", "Bag", "Consumable", "Container", "CraftingMaterial",
        "Gathering", "Gizmo", "JadeTechModule", "Key", "MiniPet", "PowerCore",
        "Relic", "Tool", "Trait", "Trinket", "Trophy", "UpgradeComponent", "Weapon",
    }),
    "Rarity": frozenset({
        "Junk", "Basic", "Fine", "Masterwork", "Rare", "Exotic", "Ascended", "Legendary",
    }),
    "WeightClass": frozenset({"Clothing", "Light", "Medium", "Heavy"}),
    "ArmorSlot": frozenset({
        "Boots", "Coat", "Gloves", "Helm", "HelmAquatic", "Leggings", "Shoulders",
    }),
    "WeaponType": frozenset({
        "Axe", "Dagger", "Mace", "Pistol", "Scepter", "Sword", "Focus", "Shield",
        "Torch", "Warhorn", "Greatsword", "Hammer", "LongBow", "Rifle", "ShortBow",
        "Staff", "Harpoon", "Speargun", "Trident", "LargeBundle", "SmallBundle",
        "Toy", "ToyTwoHanded",
    }),
    "TrinketType": frozenset({"Accessory", "Amulet", "Ring"}),
    "DamageType": frozenset({"Fire", "Ice", "Lightning", "Physical", "Choking"}),
    "Binding": frozenset({"Account", "Character"}),
    "ItemFlag": frozenset({
        "AccountBindOnUse", "AccountBound", "Attuned", "BulkConsume", "DeleteWarning",
        "HideSuffix", "Infused", "MonsterOnly", "NoMysticForge", "NoSalvage", "NoSell",
        "NotUpgradeable", "NoUnderwater", "SoulbindOnAcquire", "SoulBindOnUse",
        "Tonic", "Unique",
    }),
    "GameType": frozenset({"Activity", "Dungeon", "Pve", "Pvp", "PvpLobby", "Wvw"}),
    "Restriction": frozenset({
        "Asura", "Charr", "Human", "Norn", "Sylvari", "Elementalist", "Engineer",
        "Guardian", "Mesmer", "Necromancer", "Ranger", "Revenant", "Thief", "Warrior",
        "Female",
    }),
    "Profession": frozenset({
        "Elementalist", "Engineer", "Guardian", "Mesmer", "Necromancer", "Ranger",
        "Revenant", "Thief", "Warrior",
    }),
    "Race": frozenset({"Asura", "Charr", "Human", "Norn", "Sylvari"}),
    "CraftingDiscipline": frozenset({
        "Armorsmith", "Artificer", "Chef", "Huntsman", "Jeweler", "Leatherworker",
        "Scribe", "Tailor", "Weaponsmith",
    }),
    # The 2022 schema is what makes "Currency" reachable at all: below it,
    # recipes carrying currency ingredients are absent from the index.
    "IngredientType": frozenset({"Item", "Currency", "GuildUpgrade"}),
    "RecipeFlag": frozenset({"AutoLearned", "LearnedFromItem"}),
    # /v2/recipes "type": what the recipe makes, not the discipline that makes it.
    "RecipeType": frozenset({
        "Axe", "Dagger", "Focus", "Greatsword", "Hammer", "Harpoon", "LongBow", "Mace", "Pistol",
        "Rifle", "Scepter", "Shield", "ShortBow", "Speargun", "Staff", "Sword", "Torch", "Trident",
        "Warhorn", "Boots", "Coat", "Gloves", "Helm", "Leggings", "Shoulders", "Amulet", "Earring",
        "Ring", "Backpack", "Bag", "Bulk", "Component", "Consumable", "Dessert", "Dye", "Feast",
        "Food", "IngredientCooking", "Inscription", "Insignia", "Meal", "Potion", "Refinement",
        "RefinementEctoplasm", "RefinementObsidian", "Seasoning", "Snack", "Soup", "UpgradeComponent",
        "GuildConsumable", "GuildDecoration", "GuildConsumableWvw", "LegendaryComponent",
        "Relic", "Jadetech", "Gizmo", "Trinket",
    }),
    "EquipmentSlot": frozenset({
        "HelmAquatic", "Backpack", "Coat", "Boots", "Gloves", "Helm", "Leggings",
        "Shoulders", "Accessory1", "Accessory2", "Ring1", "Ring2", "Amulet",
        "WeaponAquaticA", "WeaponAquaticB", "WeaponA1", "WeaponA2", "WeaponB1",
        "WeaponB2", "Sickle", "Axe", "Pick", "Relic", "PowerCore",
    }),
    "EquipmentLocation": frozenset({
        "Equipped", "Armory", "EquippedFromLegendaryArmory",
        "LegendaryArmory", "Inventory",
    }),
    "UpgradeComponentType": frozenset({"Default", "Gem", "Rune", "Sigil"}),
    "TokenType": frozenset({"APIKey", "Subtoken"}),
}


class EnumRegistry:
    """Parses enum-ish strings and keeps a census of values it did not know."""

    def __init__(self, known: Mapping[str, Iterable[str]] | None = None) -> None:
        source = KNOWN_ENUMS if known is None else known
        self._known: MutableMapping[str, frozenset[str]] = {
            name: frozenset(values) for name, values in source.items()
        }
        self._unknown: MutableMapping[tuple[str, str], int] = {}
        self._lock = threading.Lock()

    def register(self, enum: str, values: Iterable[str]) -> None:
        with self._lock:
            self._known[enum] = frozenset(self._known.get(enum, frozenset())) | frozenset(values)

    def known_values(self, enum: str) -> frozenset[str]:
        return self._known.get(enum, frozenset())

    def parse(self, enum: str, raw: Any) -> EnumValue:
        """Never raises.  Unknown in, ``unknown`` out, raw preserved."""
        if raw is None:
            return EnumValue(enum=enum, value=UNKNOWN, raw=None, known=False)
        text = raw if isinstance(raw, str) else str(raw)
        if text in self._known.get(enum, frozenset()):
            return EnumValue(enum=enum, value=text, raw=raw, known=True)
        with self._lock:
            key = (enum, text)
            self._unknown[key] = self._unknown.get(key, 0) + 1
        return EnumValue(enum=enum, value=UNKNOWN, raw=raw, known=False)

    def parse_list(self, enum: str, raws: Sequence[Any] | None) -> list[EnumValue]:
        return [self.parse(enum, raw) for raw in (raws or ())]

    def unknown_sightings(self) -> dict[tuple[str, str], int]:
        """Everything we bucketed as unknown, with counts.  Surface this."""
        with self._lock:
            return dict(self._unknown)

    def reset_sightings(self) -> None:
        with self._lock:
            self._unknown.clear()


#: Which payload fields carry which enum, per endpoint family.  Used by
#: ``normalize_enums`` so endpoint wrappers do not each re-implement this.
FIELD_ENUMS: Mapping[str, Mapping[str, str]] = {
    "items": {"type": "ItemType", "rarity": "Rarity", "flags": "ItemFlag",
              "game_types": "GameType", "restrictions": "Restriction"},
    "recipes": {"type": "RecipeType", "flags": "RecipeFlag",
                "disciplines": "CraftingDiscipline"},
    "characters": {"profession": "Profession", "race": "Race"},
    "professions": {"id": "Profession"},
}


def normalize_enums(
    payload: MutableMapping[str, Any],
    fields: Mapping[str, str],
    registry: EnumRegistry,
) -> MutableMapping[str, Any]:
    """Bucket unknown enum values in-place, JSON-safely.

    A known value is left exactly as it was.  An unknown value is replaced by
    ``"unknown"`` and recorded under ``unknown_enums`` as
    ``{"field": ..., "enum": ..., "raw": ...}`` so the original survives into
    storage.  Lists are handled element-wise.
    """
    unknowns: list[dict[str, Any]] = []
    for field_name, enum_name in fields.items():
        if field_name not in payload:
            continue
        value = payload[field_name]
        if isinstance(value, list):
            parsed = registry.parse_list(enum_name, value)
            payload[field_name] = [p.value for p in parsed]
            unknowns.extend(
                {"field": field_name, "enum": enum_name, "raw": p.raw}
                for p in parsed
                if p.is_unknown
            )
        elif isinstance(value, str):
            parsed_one = registry.parse(enum_name, value)
            payload[field_name] = parsed_one.value
            if parsed_one.is_unknown:
                unknowns.append({"field": field_name, "enum": enum_name, "raw": parsed_one.raw})
    if unknowns:
        existing = list(payload.get("unknown_enums") or [])
        payload["unknown_enums"] = existing + unknowns
    return payload


__all__ = [
    "UNKNOWN",
    "EnumValue",
    "EnumRegistry",
    "KNOWN_ENUMS",
    "FIELD_ENUMS",
    "normalize_enums",
]
