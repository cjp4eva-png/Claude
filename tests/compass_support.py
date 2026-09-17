"""Helpers for the Compass tests: settings in a temp folder, tiny datasets,
and a clock that moves only when told to."""

from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from gw2api.settings import Settings, settings_from_values, _validate  # noqa: PLC2701 - test helper

from compass.sources.mysticcrafting import EXPECTED_TABLES


class FakeClock:
    """``now()`` and ``monotonic()`` that advance only via ``advance``."""

    def __init__(self, start: _dt.datetime | None = None) -> None:
        self.current = start or _dt.datetime(2026, 9, 10, 12, 0, tzinfo=_dt.timezone.utc)
        self._mono = 1000.0

    def now(self) -> _dt.datetime:
        return self.current

    def monotonic(self) -> float:
        return self._mono

    def sleep(self, seconds: float) -> None:
        self.advance(seconds=seconds)

    def wait(self, seconds: float, stop: Any = None) -> bool:
        self.advance(seconds=seconds)
        return bool(stop and stop.is_set())

    def advance(self, *, days: float = 0, seconds: float = 0) -> None:
        delta = _dt.timedelta(days=days, seconds=seconds)
        self.current += delta
        self._mono += delta.total_seconds()


def make_settings(root: Path, *, archive_path: str = "", backups_directory: str = "",
                  **reference_overrides: Any) -> Settings:
    """Settings whose every folder lives under ``root``.

    ``archive_path`` is Black Box's archive: one setting for the whole of
    Compass, read by the Drops tab and by the health window alike, so a test
    that wants them to agree names it once here.
    """
    raw = {
        "features": [],
        # Never the real NAS copy: the default is his, and a test that writes one byte
        # of it breaks his Drops tab until Black Box's backup runs again.
        "drops": {"archive_path": archive_path or str(root / "blackbox" / "archive.db"),
                  "backups_directory": backups_directory or str(root / "blackbox" / "archives")},
        "storage": {
            "directory": str(root / "archive"),
            "gap_database": str(root / "archive" / "gaps.sqlite"),
            "state_directory": str(root / "state"),
            # Never the real NAS: a test that moves the archive moves it here.
            "nas_directory": str(root / "nas-archive"),
            # Never the real NAS: a test that publishes publishes here.
            "published_directory": str(root / "published"),
        },
        "logging": {"directory": str(root / "logs"), "console": False},
        "reference": {
            "directory": str(root / "reference"),
            "local_files_directory": str(root / "nas"),
            # A test world holds a handful of rows on purpose, so the contracts -
            # whose floors come from the real account - do not apply to it.  That
            # the guard is on by default, and does refuse, is its own test.
            "check_contracts": False,
            # No downloads unless a test asks for them: the NAS copy is used.
            "urls": {"estreya": "", "wardrobe": ""},
            **reference_overrides,
        },
    }
    return settings_from_values(_validate(raw, "(test)"), env={}, source="(test)")


def temp_root() -> Path:
    return Path(tempfile.mkdtemp(prefix="compass-test-"))


# --------------------------------------------------------------------------- #
# Tiny datasets that satisfy the parsers                                      #
# --------------------------------------------------------------------------- #

def write_mystic_db(path: Path, *, vendors: int = 5, recipes: int = 4, forge: int = 2,
                    items: int = 6, historical: int = 1) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    for table in EXPECTED_TABLES:
        if table == "Vendor":
            conn.execute("CREATE TABLE Vendor (Id INTEGER PRIMARY KEY, Name TEXT, IsHistorical INTEGER)")
        elif table == "Recipe":
            conn.execute("CREATE TABLE Recipe (Id INTEGER PRIMARY KEY, OutputItemId INTEGER, IsMysticForgeRecipe INTEGER)")
        elif table == "VendorSellsItem":
            conn.execute("CREATE TABLE VendorSellsItem (Id INTEGER PRIMARY KEY, ItemId INTEGER, VendorId INTEGER, "
                         "DailyPurchaseCap INTEGER, WeeklyPurchaseCap INTEGER, TotalPurchaseCap INTEGER, "
                         "CharacterPurchaseCap INTEGER)")
        else:
            conn.execute(f'CREATE TABLE "{table}" (Id INTEGER PRIMARY KEY, Name TEXT)')
    conn.executemany("INSERT INTO Vendor (Name, IsHistorical) VALUES (?, ?)",
                     [(f"Vendor {i}", 1 if i < historical else 0) for i in range(vendors)])
    conn.executemany("INSERT INTO Recipe (OutputItemId, IsMysticForgeRecipe) VALUES (?, ?)",
                     [(i, 1 if i < forge else 0) for i in range(recipes)])
    conn.executemany("INSERT INTO VendorSellsItem (ItemId, VendorId, DailyPurchaseCap) VALUES (?, ?, ?)",
                     [(i, 1, 5 if i == 0 else None) for i in range(3)])
    conn.executemany('INSERT INTO "Item" (Name) VALUES (?)', [(f"Item {i}",) for i in range(items)])
    conn.executemany('INSERT INTO "Currency" (Name) VALUES (?)', [(f"Coin {i}",) for i in range(3)])
    conn.commit()
    conn.close()
    return path


def wardrobe_document(record_ids: list[int], *, gwu_every: int = 2) -> dict[str, Any]:
    content = [
        {"id": str(i), "name": f"Skin {i}", "type": "Axe", "rarity": "Basic",
         "sources": ["tp"] + (["gwu"] if i % gwu_every == 0 else []),
         "vendors": [{"vendorName": f"Vendor {i % 3}", "cost": [{"type": "gold", "value": 40}]}]}
        for i in record_ids
    ]
    return {"iconHeight": 1, "iconWidth": 1, "images": [],
            "items": [{"name": "Wardrobe: Weapons", "categories": [{"name": "Axe", "groups": [{"content": content}]}]}]}


def write_wardrobe(path: Path, record_ids: list[int]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(wardrobe_document(record_ids)), encoding="utf-8")
    return path


def estreya_document(event_keys: list[str], *, version: str = "3.3.0") -> dict[str, Any]:
    return {
        "version": version,
        "eventCategories": [{
            "key": "cat", "name": "Category", "events": [
                {"key": k, "name": f"Event {k}", "offset": "00:00", "repeat": "02:00", "duration": 15,
                 "waypoint": "[&BB8OAAA=]" if i % 2 == 0 else None,
                 "apiType": "mapchest" if i % 3 == 0 else None, "apiCode": f"chest_{k}" if i % 3 == 0 else None}
                for i, k in enumerate(event_keys)
            ]}],
    }


def write_estreya(path: Path, event_keys: list[str], *, version: str = "3.3.0", comments: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(estreya_document(event_keys, version=version), indent=2)
    if comments:
        text = "// generated by a tool\n" + text.replace('"version"', '// the version\n  "version"')
    path.write_text(text, encoding="utf-8")
    return path


__all__ = [
    "FakeClock", "make_settings", "temp_root", "write_mystic_db", "write_wardrobe",
    "wardrobe_document", "write_estreya", "estreya_document",
]
