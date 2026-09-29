"""The price history store (THE list item 185): every price row that cannot be recreated.

GW2EI's eight weeks (28 Jul to 23 Sep 2026, at day, hour, minute and reading) and
DataWars2's daily rows since 12 Oct 2012, written once by two tools he runs and kept
per item, beside a NAS copy that is never removed (item 184).  The charts read it
later; the folded series (series.py) stays the source for the days Compass recorded
itself.

    python -m compass history status --into <root>

The store's shape is in ``store.py``.
"""

from .store import COMMON, KINDS, SOURCES, HistoryStore

__all__ = ["HistoryStore", "KINDS", "SOURCES", "COMMON"]
