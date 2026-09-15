"""The Market screen: where the opportunities are.

Three boxes, in the order the owner's board of 2026-09-14 puts them: what he
asked to be told about, what the market would pay him for today, and what moved
in the gem store.  No rare-items box: he took it out.

**Nothing here sounds and nothing pops up.**  It is a list to read when he sits
down, not an alarm.  A watch condition that comes true is written down and
counted on the Command Center's one quiet line; it never interrupts him.

**Every figure carries the age of the read it came from.**  The prices come off
the recorder's 5-minute sweep and the depth off its listings sweep, and those
two are not the same read: the API serves a book on its own schedule, so the
book's age is said separately whenever it differs from the prices'.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any

from .ages import age_words, clock

TITLE = "Market"

#: The intro, in the board's words.  The two clock readings are the two reads
#: the screen rests on, and they are different reads on purpose.
INTRO = ("where the opportunities are · prices from {prices}, the full book from {book} · "
         "nothing here sounds or pops up: a list to read when you sit down")
#: ...and what it says before the recorder has ever swept.
INTRO_NO_READS = ("where the opportunities are · nothing recorded yet, so there is nothing to "
                  "compare · nothing here sounds or pops up: a list to read when you sit down")

WATCH_TITLE = "Your watch list"
WATCH_SUB = ("items you named with a condition · met rows first · watch an item from its own "
             "screen, or search one above · a plain price, what you paid plus a margin, or "
             "enough buy orders to sell N units above your break-even")
WATCH_EMPTY = ("Nothing watched yet. The example row shows what a watched item looks like; "
               "it is not on your list.")

FLIPS_TITLE = "Worth flipping now"
FLIPS_SUB = ("buy low, sell high, only where the market can take it: real buy orders and real "
             "listings on both sides, and real movement · fees taken out · buy at = one copper "
             "over the highest buy order, sell at = one copper under the lowest listing")

GEMS_TITLE = "What changed in the gem store"
GEMS_SUB = ("new · back after a while · price down · sale ends · last 30 days, newest first · "
            "{rate} at today's rate ({clock})")
GEMS_SUB_NO_RATE = ("new · back after a while · price down · sale ends · last 30 days, "
                    "newest first")
GEMS_NOTE = ('"you own this" is shown only for skins, which the API can confirm; for outfits, '
             'emotes and the rest it says "cannot tell", never a guess.')

#: How many rows of a box are shown before the rest are folded.
SHOWN = 10


def intro(prices_at: Any = "", book_at: Any = "") -> str:
    """"prices from 22:55, the full book from 22:50", off the two reads' own stamps."""
    prices, book = clock(prices_at), clock(book_at)
    if not prices and not book:
        return INTRO_NO_READS
    return INTRO.format(prices=prices or "no read yet", book=book or "no read yet")


def read_words(stamp: Any, now: _dt.datetime | None = None) -> str:
    """How old one read is, for the "prices read" column of a row."""
    return age_words(minutes_old(stamp, now))


def minutes_old(stamp: Any, now: _dt.datetime | None = None) -> float | None:
    try:
        taken = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if taken.tzinfo is None:
        taken = taken.replace(tzinfo=_dt.timezone.utc)
    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    return max(0.0, (now - taken).total_seconds() / 60.0)


def gem_subline(rate_words: str = "", rate_at: Any = "") -> str:
    """"100 gems = 40g 00s 00c at today's rate (22:56)", or the half of it that is true."""
    if not rate_words:
        return GEMS_SUB_NO_RATE
    return GEMS_SUB.format(rate=rate_words, clock=clock(rate_at) or "not recorded")


def build(*, prices_at: Any = "", book_at: Any = "", now: _dt.datetime | None = None,
          watch: dict[str, Any] | None = None, flips: dict[str, Any] | None = None,
          gems: dict[str, Any] | None = None) -> dict[str, Any]:
    """The whole screen: a title, an intro line, and three boxes in his order.

    Each box is built by its own part of this module and handed in, so that a
    box which cannot be built - no archive, no store history - can say so by
    itself without taking the other two down with it.
    """
    return {
        "title": TITLE,
        "intro": intro(prices_at, book_at),
        "prices_at": str(prices_at or ""),
        "book_at": str(book_at or ""),
        "prices_read": read_words(prices_at, now),
        "book_read": read_words(book_at, now),
        "boxes": [
            watch or empty_watch(),
            flips or empty_flips(),
            gems or empty_gems(),
        ],
    }


def empty_watch() -> dict[str, Any]:
    return {"key": "watch", "title": WATCH_TITLE, "subline": WATCH_SUB,
            "columns": [], "rows": [], "empty": WATCH_EMPTY, "note": "", "more": 0}


def empty_flips() -> dict[str, Any]:
    return {"key": "flips", "title": FLIPS_TITLE, "subline": FLIPS_SUB,
            "columns": [], "rows": [], "empty": "", "note": "", "more": 0}


def empty_gems() -> dict[str, Any]:
    return {"key": "gems", "title": GEMS_TITLE, "subline": gem_subline(),
            "columns": [], "rows": [], "empty": "", "note": GEMS_NOTE, "more": 0}


__all__ = ["TITLE", "INTRO", "INTRO_NO_READS", "WATCH_TITLE", "WATCH_SUB", "WATCH_EMPTY",
           "FLIPS_TITLE", "FLIPS_SUB", "GEMS_TITLE", "GEMS_SUB", "GEMS_SUB_NO_RATE",
           "GEMS_NOTE", "SHOWN", "intro", "gem_subline", "read_words", "minutes_old", "build",
           "empty_watch", "empty_flips", "empty_gems"]
