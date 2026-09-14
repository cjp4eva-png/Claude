"""The Drops tab: everything Black Box recorded, newest first.

Its own screen rather than a fold on another one, because it answers its own
question - what actually happened while I was playing - and because the answer
is thousands of rows a week.

Every word on it comes from the owner's board of 2026-09-13.  What each row is
was decided in ``compass.drops``; this arranges it, counts it, and says what
the counts are of.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Iterable, Mapping, Sequence

from ..blackbox import (KIND_COIN, KIND_CURRENCY, KIND_DROP, KIND_MOVE, KIND_PURCHASE,
                        KIND_SALE, KIND_SPENT, KIND_USED, Event, today)
from ..drops import MOVED, Verdict

TITLE = "Drops"
SUBLINE = ("everything Black Box recorded, newest first: drops, what you sold, what you spent · "
           "from Black Box's copy on this PC, up to a few hours behind until Compass runs "
           "where you play")

#: The filters, in the board's order and the board's words.
ALL, DROPS, SALES, COINS = "all", "drops", "sales and purchases", "coins and currencies"
FILTERS: tuple[str, ...] = (ALL, DROPS, SALES, COINS)

#: Which kinds each filter lets through.  Two kinds are under "all" and nowhere
#: else: a move, which is not a drop and is not something he sold or spent; and
#: a thing used up, which is the other half of a drop row - the container that
#: the drop came out of - and would double the list it appeared in.
UNDER: Mapping[str, tuple[str, ...]] = {
    DROPS: (KIND_DROP,),
    SALES: (KIND_SALE, KIND_PURCHASE),
    COINS: (KIND_COIN, KIND_CURRENCY, KIND_SPENT),
}

COLUMNS: tuple[tuple[str, str], ...] = (
    ("time", "time"), ("icon", ""), ("what", "what"), ("qty", "how many"),
    ("worth", "worth"), ("from", "from"), ("who", "who, where"))

NOT_PRICED = "not priced"
#: What the count beside the filters says.
COUNT = "{rows:,} recorded {when} · {drops:,} drops"
#: A day that is not the one being read, folded to one line.
EARLIER = "{day} · {rows:,} recorded · {drops:,} drops"
SHOW = "show"
#: When the archive is not there at all.
NO_ARCHIVE = ("Black Box's archive is not being read on this computer, so there is nothing "
              "to show yet.")


def _day_words(day: str, now: _dt.datetime | None = None) -> str:
    """"Sunday 13 September", or "today" for the day he is looking at."""
    try:
        when = _dt.datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        return day
    if day == today(now):
        return "today"
    return f"{when:%A} {when.day} {when:%B}"


def row_of(event: Event, verdict: Verdict) -> dict[str, Any]:
    """One row, in the words the board uses."""
    return {
        "time": event.local_time(),
        "icon": event.icon_url,
        "name": event.name or f"{event.entity_kind} {event.entity_id}",
        # A currency has no rarity, and the board draws it with no border.
        "rarity": event.rarity,
        "currency": event.entity_kind == "currency",
        "item_id": event.entity_id if event.entity_kind == "item" else None,
        "quantity": event.quantity,
        # Never nought for unknown: a thing nobody priced is not worth nothing.
        "worth": event.worth,
        "worth_text": NOT_PRICED if event.worth is None else "",
        "from": verdict.says or "",
        "who": " · ".join(p for p in (event.character, event.map_name) if p),
        "kind": verdict.kind,
        "moved": verdict.kind == KIND_MOVE,
        "waiting": "" if verdict.confirmed or verdict.kind != KIND_DROP else verdict.waiting,
    }


def under(kind: str, which: str) -> bool:
    """Whether a row of this kind belongs under this filter."""
    if which == ALL:
        return True
    return kind in UNDER.get(which, ())


def build(verdicts: Sequence[tuple[Event, Verdict]], *, day: str = "", which: str = ALL,
          days: Iterable[tuple[str, int]] = (), now: _dt.datetime | None = None,
          rows_that_day: int | None = None, present: bool = True,
          drops_by_day: Mapping[str, int] | None = None) -> dict[str, Any]:
    """The whole screen for one day and one filter."""
    day = day or today(now)
    rows = [row_of(event, verdict) for event, verdict in verdicts]
    drops = sum(1 for row in rows if row["kind"] == KIND_DROP)
    shown = [row for row in rows if under(row["kind"], which)]
    recorded = len(rows) if rows_that_day is None else int(rows_that_day)
    # Every folded day says how many of its rows were drops, worked out the same
    # way this day's were.  A count that was only "rows recorded" would put the
    # moved infusions back in by the side door.
    counted = dict(drops_by_day or {})
    earlier = [{"day": other,
                "words": EARLIER.format(day=_day_words(other, now), rows=count,
                                        drops=int(counted.get(other, 0))),
                "rows": count, "drops": int(counted.get(other, 0)), "show": SHOW}
               for other, count in days if other != day]
    return {
        "title": TITLE, "subline": SUBLINE,
        "filters": [{"key": name, "label": name, "on": name == which} for name in FILTERS],
        "columns": [{"key": key, "label": label} for key, label in COLUMNS],
        "day": day, "day_words": _day_words(day, now),
        "count": COUNT.format(rows=recorded, when=_day_words(day, now), drops=drops),
        "rows": shown, "shown": len(shown), "recorded": recorded, "drops": drops,
        "earlier": earlier, "moved_says": MOVED,
        "none": "" if present else NO_ARCHIVE,
    }


__all__ = ["build", "row_of", "under", "TITLE", "SUBLINE", "FILTERS", "COLUMNS", "UNDER",
           "ALL", "DROPS", "SALES", "COINS", "NOT_PRICED", "COUNT", "EARLIER", "NO_ARCHIVE"]
