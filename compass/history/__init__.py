"""The price history store (THE list item 185): every price row that cannot be recreated.

GW2EI's eight weeks (28 Jul to 23 Sep 2026, at day, hour, minute and reading) and
DataWars2's daily rows since 12 Oct 2012, written once by two tools he runs and kept
per item, beside a NAS copy that is never removed (item 184).  Every price over time
is read through ``price_over_time`` (over_time.py, block 41, section 4): the folded
series (series.py) for the days Compass recorded itself, this store before them.

    python -m compass history status --into <root>
    python -m compass history import-gw2ei --db <market.db> --into <root> [--nas <folder>]
    python -m compass history pull-datawars2 --all --into <root> [--nas <folder>]

The store's shape is in ``store.py``; the two sources in ``gw2ei.py`` and ``datawars2.py``.
"""

from .over_time import price_over_time
from .reader import read
from .store import COMMON, KINDS, SOURCES, HistoryStore

__all__ = ["read", "price_over_time", "HistoryStore", "KINDS", "SOURCES", "COMMON"]
