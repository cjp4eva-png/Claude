"""The gem store on 20 September 2026, as a reference folder a test can read.

tests/data/gemstore-2026-09-20 is the kept files of that day, trimmed (its NOTE.md
says from where).  The add-on database's Gem Store sellers are kept as JSON and
put back into a small SQLite file of the database's own shape here.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
import sqlite3
from pathlib import Path

from tests.compass_support import temp_root

KEPT = Path(__file__).parent / "data" / "gemstore-2026-09-20"
#: The block's fixed day: 20 September 2026, 12:00 UTC.
FIXED_DAY = _dt.datetime(2026, 9, 20, 12, 0, tzinfo=_dt.timezone.utc)


def a_store(root: Path | None = None) -> Path:
    """A reference folder holding the store of 20 September; returns its path."""
    reference = (root or temp_root()) / "reference"
    shutil.copytree(KEPT, reference, ignore=shutil.ignore_patterns("NOTE.md", "addon-gem-store-sellers.json"))
    sellers = json.loads((KEPT / "addon-gem-store-sellers.json").read_text(encoding="utf-8"))
    database = reference / "mysticcrafting" / "mysticcrafting-data.db"
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database)
    try:
        connection.executescript(
            "create table Vendor (Id integer primary key, Name varchar);"
            "create table VendorSellsItem (Id integer primary key, ItemId integer, ItemQuantity integer, VendorId integer);"
            "create table VendorSellsItemCost (Id integer primary key, VendorSellsItemId integer, CurrencyId integer,"
            " UnitPrice integer);")
        vendors = {name: n for n, name in enumerate(sorted({s["vendor"] for s in sellers}), start=1)}
        connection.executemany("insert into Vendor values (?, ?)", [(n, name) for name, n in vendors.items()])
        for n, seller in enumerate(sellers, start=1):
            connection.execute("insert into VendorSellsItem values (?, ?, ?, ?)",
                               (n, seller["item_id"], seller.get("quantity") or 1, vendors[seller["vendor"]]))
            connection.execute("insert into VendorSellsItemCost values (?, ?, ?, ?)",
                               (n, n, seller["currency_id"], seller["price"]))
        connection.commit()
    finally:
        connection.close()
    return reference
