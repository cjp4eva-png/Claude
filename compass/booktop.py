"""The top of each recorded book only (block 18, section 2; THE list item 105).

The recorder used to write every order book exactly as the API sent it: 1.1 GB a
day, 95 per cent of the five-minute lane's levels beyond the top twenty, read by
nobody once the fold had compared them.  Since block 18 each side of a
``commerce/listings`` row is sorted best first here - the buy side highest
first, the sell side lowest first, never trusting the API's order - and only
the first ``market.book_levels`` levels are kept.  What was cut is not lost
from sight: the row carries ``buys_beyond`` and ``sells_beyond``, each how many
more levels and how many units were in them (0 and 0 when nothing was cut), so
a total, a level count and a walk that reaches the edge all still read true.

A cut row has the shape a whole row has, with those two fields more, so the
index, the local copy, the mirror, the book pace and every older window read it
unchanged.
"""

from __future__ import annotations

from typing import Any, MutableMapping

#: The two sides of a book row, and whether each is read best-price-first by
#: sorting its prices from the highest down (the buy side) or up (the sells).
SIDES: tuple[tuple[str, bool], ...] = (("buys", True), ("sells", False))
#: The fields a cut row carries beside its sides.
BEYOND_FIELDS: tuple[str, ...] = ("buys_beyond", "sells_beyond")
#: The endpoint whose rows are books.
BOOK_ENDPOINT = "commerce/listings"


def _price(tier: Any, best_first: bool) -> float:
    """A level's price for sorting; a level without one sorts last on its side."""
    try:
        return float(int(tier["unit_price"]))
    except (KeyError, TypeError, ValueError):
        return float("-inf") if best_first else float("inf")


def _quantity(tier: Any) -> int:
    try:
        return max(0, int(tier.get("quantity") or 0))
    except (AttributeError, TypeError, ValueError):
        return 0


def cut_row(row: MutableMapping[str, Any], levels: int | None) -> MutableMapping[str, Any]:
    """Keep the best ``levels`` levels of each side of one book row, and say what
    lay deeper.  ``levels`` empty or 0 leaves the row whole and adds nothing."""
    if not levels or int(levels) <= 0:
        return row
    for side, best_first in SIDES:
        tiers = [t for t in (row.get(side) or ()) if isinstance(t, dict)]
        # Stable: two levels at one price keep the order the API gave them.
        tiers.sort(key=lambda t: _price(t, best_first), reverse=best_first)
        kept, rest = tiers[: int(levels)], tiers[int(levels):]
        if side in row or kept:
            row[side] = kept
        row[f"{side}_beyond"] = {"levels": len(rest), "quantity": sum(_quantity(t) for t in rest)}
    return row


def measure(market_dir: Any) -> dict[str, int]:
    """What `check` counts for the contract book-levels: the book rows of the
    newest full book and the newest five-minute book whose header carries
    ``book_levels``, and whether every one of them keeps to it and says what lay
    deeper (1 while it does).  A file from before block 18 is counted apart and
    held to nothing: it was written whole on purpose."""
    from pathlib import Path

    from .archive import iter_snapshot, newest_whole

    books = before = over = unsaid = 0
    for kind in ("listings", "listings-watch"):
        latest, _ = newest_whole(Path(market_dir) / kind)
        if latest is None:
            continue
        header, rows, _ = iter_snapshot(latest)
        levels = header.get("book_levels")
        if not levels:
            before += 1
            continue
        for row in rows:
            books += 1
            if any(len(row.get(side) or ()) > int(levels) for side, _ in SIDES):
                over += 1
            if not all(isinstance(row.get(field), dict) for field in BEYOND_FIELDS):
                unsaid += 1
    return {"books": books, "files recorded before block 18": before,
            "every book within its levels": int(over == 0), "every book says what lies deeper": int(unsaid == 0)}


__all__ = ["cut_row", "measure", "SIDES", "BEYOND_FIELDS", "BOOK_ENDPOINT"]
