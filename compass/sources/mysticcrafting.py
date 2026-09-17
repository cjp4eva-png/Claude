"""The Mystic Crafting database: vendors, vendor prices in the right currency,
purchase caps, Mystic Forge recipes, collection items.

Extracted once from the Blish HUD module's DLL (spec §3.2).  The module's
source is private, so the database can be used but never regenerated - which
is why ``auto_adopt`` is off for it by default: a changed copy is reviewed by
a person before it alters any valuation.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..pipeline import Validation
from .localfile import LocalFileSource

EXPECTED_TABLES: tuple[str, ...] = (
    "Vendor", "VendorSellsItem", "VendorSellsItemCost", "Recipe", "Ingredient",
    "Item", "ItemLocalization", "ItemCategory", "Currency", "CurrencyLocalization",
    "Achievement", "AchievementCollectionItem", "RecipeSheet",
)


def open_readonly(path: Path) -> sqlite3.Connection:
    """Open without ever writing - not even a journal file next to it.

    Shared across threads on purpose: the window loads this on one thread and
    walks routes on another.  Nothing can write through a ``mode=ro`` handle,
    and Python's sqlite3 is built serialized (``threadsafety == 3``), so it
    serialises the reads itself.
    """
    return sqlite3.connect(read_only_uri(path), uri=True, check_same_thread=False)


def read_only_uri(path: Path) -> str:
    r"""``file:...?mode=ro`` for this database, on a network share too.

    A mapped drive resolves to its share - N: is \\192.168.1.88\NAZ - and
    ``Path.as_uri`` writes a share as ``file://192.168.1.88/NAZ/...``, which SQLite
    refuses: it reads the machine name as a URI authority.  A share is spelled with
    four slashes instead, the rule Black Box's reader already keeps.  A window on
    another PC reads this database from the mirror on the NAS.
    """
    from urllib.parse import quote

    resolved = str(Path(path).resolve())
    if resolved.startswith("\\\\") or resolved.startswith("//"):
        return "file:////" + quote(resolved.lstrip("\\/").replace("\\", "/"), safe="/:") + "?mode=ro"
    return Path(resolved).as_uri() + "?mode=ro"


class MysticCraftingSource(LocalFileSource):
    name = "mysticcrafting"
    confidence = "curated"
    description = "vendors, vendor prices, purchase caps, Mystic Forge recipes (Mystic Crafting addon)"
    live_filename = "mysticcrafting-data.db"
    patterns = ("mysticcrafting-data.db", "mysticcrafting*.db")
    #: The file on the NAS is looked at every day and copied only when its date
    #: has changed: thirty-nine megabytes is not worth copying to find out it is
    #: the same file.  Adopted by itself since 2026-09-12 - it is guarded by the
    #: thirteen-table contract and by the golden questions that read it.
    default_cadence_days = 1
    default_auto_adopt = True

    #: Sanity floors for a *first* load, when there is no previous copy to
    #: compare against.  Roughly half the counts known in September 2026, so
    #: a truncated or wrong file is refused without a real update ever being.
    floors: dict[str, int] = {
        "Vendor": 1000, "VendorSellsItem": 30000, "VendorSellsItemCost": 40000,
        "Recipe": 4000, "Item": 30000, "MysticForgeRecipe": 1000, "Currency": 40,
    }

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            conn = open_readonly(path)
        except sqlite3.Error as exc:
            result.problems.append(f"not a readable SQLite database: {exc}")
            return result
        try:
            present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            missing = [t for t in EXPECTED_TABLES if t not in present]
            if missing:
                result.problems.append(f"missing tables: {', '.join(missing)}")
            for table in EXPECTED_TABLES:
                if table in present:
                    result.counts[table] = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            if "Recipe" in present:
                result.counts["MysticForgeRecipe"] = conn.execute(
                    "SELECT COUNT(*) FROM Recipe WHERE IsMysticForgeRecipe = 1"
                ).fetchone()[0]
            if "Vendor" in present:
                result.counts["VendorCurrent"] = conn.execute(
                    "SELECT COUNT(*) FROM Vendor WHERE IsHistorical = 0"
                ).fetchone()[0]
            if "VendorSellsItem" in present:
                result.counts["PurchaseCapRows"] = conn.execute(
                    "SELECT COUNT(*) FROM VendorSellsItem WHERE DailyPurchaseCap IS NOT NULL "
                    "OR WeeklyPurchaseCap IS NOT NULL OR TotalPurchaseCap IS NOT NULL "
                    "OR CharacterPurchaseCap IS NOT NULL"
                ).fetchone()[0]
        except sqlite3.Error as exc:
            result.problems.append(f"could not read the database: {exc}")
        finally:
            conn.close()
        for key, floor in self.floors.items():
            have = result.counts.get(key)
            if have is not None and have < floor:
                result.problems.append(f"{key} has only {have} rows; at least {floor} expected")
        return result

    def diff(self, old: Path, new: Path) -> list[str]:
        def vendor_names(path: Path) -> set[str]:
            conn = open_readonly(path)
            try:
                return {str(r[0]) for r in conn.execute("SELECT Name FROM Vendor")}
            finally:
                conn.close()

        before, after = vendor_names(old), vendor_names(new)
        lines = []
        added, removed = sorted(after - before), sorted(before - after)
        if added:
            lines.append(f"vendors added: {len(added)} (e.g. {', '.join(added[:5])})")
        if removed:
            lines.append(f"vendors removed: {len(removed)} (e.g. {', '.join(removed[:5])})")
        return lines


__all__ = ["MysticCraftingSource", "EXPECTED_TABLES", "open_readonly"]
