"""Helpers for the Compass tests: settings in a temp folder, tiny datasets,
and a clock that moves only when told to."""

from __future__ import annotations

import datetime as _dt
import contextlib
import json
import os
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


#: The built-in datetime class, whatever ``datetime.datetime`` is made to be at this module's import.
_BUILTIN_DATETIME: Any = next(c for c in _dt.datetime.__mro__ if type(c) is type and c.__name__ == "datetime")


class _RealDatetime(type):
    """isinstance and issubclass answer for the built-in datetime under the midday clock."""

    def __instancecheck__(cls, obj: Any) -> bool:
        return isinstance(obj, _BUILTIN_DATETIME)

    def __subclasscheck__(cls, sub: Any) -> bool:
        return issubclass(sub, _BUILTIN_DATETIME)


class MiddayDatetime(_BUILTIN_DATETIME, metaclass=_RealDatetime):
    """``datetime.datetime`` while the midday clock is on: its now is today's noon on this PC, running on from
    the moment the clock was put on.  Every moment it gives is a plain datetime."""

    _under: Any = _BUILTIN_DATETIME
    _offset = _dt.timedelta(0)

    @classmethod
    def now(cls, tz: Any = None) -> Any:  # type: ignore[override]
        moment = cls._under.now(tz=_dt.timezone.utc) + cls._offset
        return moment.astimezone().replace(tzinfo=None) if tz is None else moment.astimezone(tz)

    @classmethod
    def utcnow(cls) -> Any:  # type: ignore[override]
        return (cls._under.now(tz=_dt.timezone.utc) + cls._offset).replace(tzinfo=None)

    @classmethod
    def today(cls) -> Any:  # type: ignore[override]
        return cls.now()


_MIDDAY_UNDER: list[Any] = []


def midday_clock_on() -> None:
    """The clock a fixture lands its lines by: today's noon on this PC, running on from there - never the wall
    clock, so a line landed "minutes ago" is today's at any hour (block 34, section 11e; the check of 3ac3cd2,
    Finding 6: at a clock of 00:10, 15 tests of the files that land lines "minutes ago" failed).  A module's
    ``setUpModule``; ``midday_clock_off`` is its ``tearDownModule``."""
    under = _dt.datetime
    _MIDDAY_UNDER.append(under)
    if under is MiddayDatetime:
        return                                       # on already: a module of it asks again
    here = under.now(tz=_dt.timezone.utc).astimezone()
    MiddayDatetime._under = under
    MiddayDatetime._offset = here.replace(hour=12, minute=0, second=0, microsecond=0) - here
    _dt.datetime = MiddayDatetime  # type: ignore[misc]


def midday_clock_off() -> None:
    if _MIDDAY_UNDER:
        _dt.datetime = _MIDDAY_UNDER.pop()  # type: ignore[misc]


def make_settings(root: Path, *, archive_path: str = "", live_archive_path: str = "",
                  backups_directory: str = "", **reference_overrides: Any) -> Settings:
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
                  # Black Box's live file on this PC has its own setting since
                  # block 10, and its default is a real path under AppData: a
                  # test that left it alone would read the owner's own drops.
                  "live_archive_path": live_archive_path or str(root / "blackbox" / "live.db"),
                  "backups_directory": backups_directory or str(root / "blackbox" / "archives")},
        # Every other path the settings carry, inside this test's own folder too, or the
        # guard in gw2api.settings refuses to load them at all (block 4, section 0).
        "market": {"watchlist_file": str(root / "config" / "watchlist.json")},
        "viewer": {"local_copy_directory": ""},
        "storage": {
            "directory": str(root / "archive"),
            "gap_database": str(root / "archive" / "gaps.sqlite"),
            "state_directory": str(root / "state"),
            # Never the real NAS: a test that moves the archive moves it here.
            "nas_directory": str(root / "nas-archive"),
            # Never the real NAS: a test that publishes publishes here.
            "published_directory": str(root / "published"),
            # Never the real NAS archive: a test's keeper keeps here (block 34, section 12).
            "keeper_directory": str(root / "nas-kept"),
        },
        "logging": {"directory": str(root / "logs"), "console": False},
        "reference": {
            "directory": str(root / "reference"),
            # The tile cache has its own setting since block 8, and its default is
            # the owner's own folder: a test that left it alone would fetch tiles
            # into his store, which is the accident the setting exists to stop.
            "tiles_directory": str(root / "reference" / "tiles"),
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


def rows_of(said: dict) -> list[dict]:
    """Every row of a Drops tab answer, newest day first, each once - read through
    its days, which is where the rows are (block 24, section 4: the flat second
    copy of every row left the answer)."""
    return [row for day in said.get("days") or () for row in day.get("rows") or ()]


def page_headers(state: Any, port: int) -> dict:
    """What this window's own page sends with a POST (block 26, section 8): JSON, its own
    origin and the token its window made - the one guard every POST route is behind."""
    return {"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{int(port)}",
            "X-Compass-Token": str(getattr(state, "page_token", ""))}


def temp_root() -> Path:
    """A test's own folder in the run's folder: "t" and five random letters (block 42, section 2(c)) where it was
    "compass-test-" and eight - a long Temp folder must still leave a test's deepest path under Windows' 260."""
    from tests import short_folder

    return Path(short_folder(tempfile.gettempdir(), "t", 5))


def paths_inside(root: Path) -> dict:
    """Every path a settings file carries, inside this test's own folder.

    Block 4, section 0.  A test that writes its own config file starts from this and
    overrides what it cares about; without it the defaults are the owner's own - his
    archive, his state, the NAS, Black Box's real drop archive - and the guard in
    gw2api.settings refuses to load such settings at all while the tests run.
    """
    root = Path(root)
    return {
        "storage": {"directory": str(root / "archive"),
                    "gap_database": str(root / "archive" / "gaps.sqlite"),
                    "state_directory": str(root / "state"),
                    "nas_directory": str(root / "nas-archive"),
                    "published_directory": str(root / "published"),
                    "keeper_directory": str(root / "nas-kept")},
        "logging": {"directory": str(root / "logs"), "console": False},
        "reference": {"directory": str(root / "reference"),
                      # Its own setting since block 8, and its default is his own
                      # folder: a test that left it alone would fetch tiles into
                      # his store, which is what the setting exists to stop.
                      "tiles_directory": str(root / "reference" / "tiles"),
                      "local_files_directory": str(root / "nas")},
        "drops": {"archive_path": str(root / "blackbox" / "archive.db"),
                  "live_archive_path": str(root / "blackbox" / "live.db"),
                  "backups_directory": str(root / "blackbox" / "archives")},
        "market": {"watchlist_file": str(root / "config" / "watchlist.json")},
        "viewer": {"local_copy_directory": ""},
    }


def settings_inside(root: Path, payload: dict | None = None) -> Settings:
    """Settings built from ``payload`` with every path inside ``root``: what a test uses
    instead of ``load_settings(require_file=False)``, whose defaults are his own folders."""
    return settings_from_values(_validate(with_paths_inside(root, payload or {}), "(test)"),
                                env={}, source="(test)")


def with_paths_inside(root: Path, payload: dict) -> dict:
    """``payload`` on top of :func:`paths_inside`, one level deep - what a test means
    always wins, and every path it did not name stays inside its own folder."""
    made = paths_inside(root)
    for key, value in (payload or {}).items():
        if isinstance(value, dict) and isinstance(made.get(key), dict):
            made[key] = {**made[key], **value}
        else:
            made[key] = value
    return made


@contextlib.contextmanager
def outside_the_test_folder(why: str):  # noqa: ANN201
    """The one door out of the path guard, and every use of it says why in ``why``.

    Two reasons are allowed and no others: a test that reads his own data on purpose
    (the plan truths and the map-data truths read his real reference folder - that is
    the point of them - and they only ever read), and a test that names a share which
    is deliberately not there (the NAS-off truths).  Everything else stays inside the
    test's own folder.
    """
    from gw2api.settings import PATHS_ONLY_UNDER_ENV

    before = os.environ.pop(PATHS_ONLY_UNDER_ENV, None)
    try:
        yield why
    finally:
        if before is not None:
            os.environ[PATHS_ONLY_UNDER_ENV] = before


# --------------------------------------------------------------------------- #
# The currency routes, found once per run                                     #
# --------------------------------------------------------------------------- #

#: Where a test that built his real plans leaves the currency routes it found,
#: inside this run's own temporary folder, for the next one.
ROUTES_OF_THIS_RUN = "currency-routes-found-in-this-run.json"


def keep_the_routes(state_directory: str | Path) -> None:
    """Keep the currency routes his real plans were just built with, for this run.

    Two modules build his real plans on a throwaway copy of his store - the plan
    truths and the every-source truth - and each copy carried the routes file of
    his store, found at game build 207032 while his reference is at 207318.  So
    each of them walked the whole graph again to find them: 139 s, twice a run
    (block 12, section 1).  Within one run the code and the reference are the same
    for both, so the second is handed what the first found.  The file carries the
    fingerprint of the reference it was found from, and the graph checks it as it
    always does: a file that does not match is searched again, not trusted.
    """
    # Since block 13, section 1c, a plan never writes the routes: what it had to
    # work out is kept in this process's memory, and that is what is handed on.
    from compass.graph import factory

    kept = list(factory._WORKED_OUT_HERE.values())      # noqa: SLF001 - this process's own memory
    if kept:
        try:
            kept[-1].save(Path(tempfile.gettempdir()) / ROUTES_OF_THIS_RUN)
        except OSError:                                  # a courtesy between two tests
            pass
        return
    found = Path(state_directory) / "graph" / "currency-routes.json"
    if found.is_file():
        try:
            _copy_file(found, Path(tempfile.gettempdir()) / ROUTES_OF_THIS_RUN)
        except OSError:                                  # a courtesy between two tests
            pass


def seed_the_routes(state_directory: str | Path) -> bool:
    """Put the routes this run already found into a fresh scratch store; True if it did."""
    kept = Path(tempfile.gettempdir()) / ROUTES_OF_THIS_RUN
    if not kept.is_file():
        return False
    try:
        _copy_file(kept, Path(state_directory) / "graph" / "currency-routes.json")
    except OSError:
        return False
    return True


def _copy_file(source: Path, target: Path) -> None:
    import shutil

    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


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
