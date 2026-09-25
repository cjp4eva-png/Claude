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
from typing import Any, Sequence

from .ages import AS_OF_AGAIN, age_words, clock

TITLE = "Market"

#: The intro, in the board's words.  The two clock readings are the two reads
#: the screen rests on, and they are different reads on purpose.
INTRO = ("where the opportunities are · prices from {prices}, the full book from {book} · "
         "nothing here sounds or pops up: a list to read when you sit down")
#: ...and what it says before the recorder has ever swept.
INTRO_NO_READS = ("where the opportunities are · nothing recorded yet, so there is nothing to "
                  "compare · nothing here sounds or pops up: a list to read when you sit down")

WATCH_TITLE = "Your watch list"
#: The board said "watch an item from its own screen, or search one above";
#: the owner took the second door out on 15 September, so it says the one way
#: onto this list and how to get there.
WATCH_SUB = ("items you named with a condition · met rows first · watch an item from its own "
             "screen: search it above, open it, press Watch this item · a plain price, what you "
             "paid plus a margin, or enough buy orders to sell N units above your break-even")
WATCH_EMPTY = ("Nothing watched yet. The example row shows what a watched item looks like; "
               "it is not on your list.")
#: ...and the same thing said without one, on a machine whose recorder has not
#: read the example item yet.  A sentence pointing at a row that is not there
#: would be worse than no example.
WATCH_EMPTY_PLAIN = ("Nothing watched yet. Search an item above, open it, and press Watch this "
                     "item.")
#: The columns of a watch row, in the board's order and its words.
WATCH_COLUMNS: tuple[tuple[str, str], ...] = (
    ("item", "item"),
    ("condition", "condition"),
    ("now", "now"),
    ("decides", "what decides it today"),
    ("read", "prices read"),
    ("check", ""),
    ("remove", ""),
)
#: What the remove control says, and what it asks when he presses it.  In place,
#: never a pop-up: a dialog over the list hides the row he is deciding about.
REMOVE = "remove"
REMOVE_ASKS = "Remove?"
#: The control on every row that reads that one item from the game this second.
#: Small, because it costs two requests and he presses it when he means it.
CHECK_NOW = "check now"
#: The example row's tag, so it can never be mistaken for one of his.
EXAMPLE = "example"
EXAMPLE_ITEM = 19721            # Glob of Ectoplasm, as on his board

FLIPS_TITLE = "Worth flipping now"
FLIPS_SUB = ("buy low, sell high, only where the market can take it: real buy orders and real "
             "listings on both sides, and real movement · fees taken out · buy at = one copper "
             "over the highest buy order, sell at = one copper under the lowest listing")

#: The columns of a flip row, in the board's order and its words.
FLIP_COLUMNS: tuple[tuple[str, str], ...] = (
    ("item", "item"),
    ("buy", "buy at"),
    ("sell", "sell at"),
    ("each", "you would make, each"),
    ("aday", "how many a day"),
    ("could", "you could do"),
    ("tied", "money tied up"),
    ("check", ""),
)
#: The footnote, in the board's shape with the proper measure in place of its
#: rough first draft.
FLIPS_NOTE = ("how many a day: sold, from the recorder's last 24 hours · you could do: the "
              "smallest of the buy orders, the listings and a day's movement · {passed:,} items "
              "pass today out of {priced:,} priced")
FLIPS_EMPTY = ("Nothing passes the whole test right now. All four parts have to hold at once: a "
               "gain worth having, two sides of one market, real depth on both of them, and real "
               "movement on both of them.")
FLIPS_NO_READS = ("Nothing to work from yet: this needs a prices sweep and a full book sweep, "
                  "and one of them has not landed on this computer.")
#: What it says while it is working the list out.  Never a blank: the gate reads
#: 28,000 prices, a day of the recorder's own snapshots and a 20 MB book, and
#: that takes a few seconds the first time after each sweep.
FLIPS_WORKING = ("Working out what the market would take today. This reads every priced item, a "
                 "day of the recorder's own snapshots and the whole order book, so it takes a "
                 "few seconds after each sweep.")
#: The fold, in the board's words.
FLIPS_MORE = "{count:,} more that pass the same test · show"

#: The slow option, in the same table (block 15, section 3; list item 97; the
#: picture's page 2): what the fast test leaves out, counted over the week, no
#: minimum asked.  Its columns are the fast row's seven with "how many a week".
SLOW_COLUMNS: tuple[tuple[str, str], ...] = (
    ("item", "item"),
    ("buy", "buy at"),
    ("sell", "sell at"),
    ("each", "you would make, each"),
    ("aweek", "how many a week"),
    ("could", "you could do"),
    ("tied", "money tied up"),
    ("check", ""),
)
SLOW_WEEK = "sold {sold:,} · filled {filled:,}"
SLOW_LINE = "{count} slow flips today, none of them on the fast list"
SLOW_NOTE = ("how many a week: sold and buy orders filled, counted level by level from the recorder's "
             "hourly books over the last 7 days · you could do: the smallest of the buy orders, the "
             "listings and the week's movement · {slow:,} slow ones today out of {priced:,} priced")
SLOW_EMPTY = ("No slow flip today: nothing with a gain inside three times the buy order that the fast "
              "list leaves out.")

#: The table's own controls, in the words of the page he tried and approved (the
#: block-11 picture, page 5; block 12, section 3).  The page fills in the counts,
#: the money and the column; every word comes down from here.
FLIPS_CONTROLS: dict[str, str] = {
    # The choice, before the two boxes: "show  fast flips  slow flips" (block 15, 3a).
    "show": "show",
    "fast": "fast flips",
    "slow": "slow flips",
    "slow_passed": SLOW_LINE,
    "roi_before": "at least",
    "roi_after": "% return",
    "each_before": "at least",
    "each_after": "made each",
    "reset": "Compass's order, no boxes",
    # The head of its own beside "you would make, each", and its name in a sentence.
    "percent": "%",
    "percent_words": "% return",
    "passed": "{count} pass today",
    "clear": "{count} clear your boxes",
    "clear_each": "(made each: at least {money})",
    "sorted": "sorted by {what}, {way}",
    "highest": "highest first",
    "lowest": "lowest first",
    "a_to_z": "A to Z",
    "z_to_a": "Z to A",
    "none_clear": "No row clears both boxes today. Lower one of them.",
    "more": "{count} more that pass the same test · show",
    "fewer": "show the first 10 only",
}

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
    from gw2api.clock import utc_now

    now = now or utc_now()
    return max(0.0, (now - taken).total_seconds() / 60.0)


def build(*, prices_at: Any = "", book_at: Any = "", now: _dt.datetime | None = None,
          watch: dict[str, Any] | None = None, flips: dict[str, Any] | None = None) -> dict[str, Any]:
    """The whole screen: a title, an intro line, and two boxes in his order.

    Each box is built by its own part of this module and handed in, so that a
    box which cannot be built - no archive - can say so by itself without
    taking the other down with it.  The gem store has a tab of its own since
    block 13 (section 6); its old box here went with it.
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
        ],
    }


def empty_watch() -> dict[str, Any]:
    return watch_box([])


def watch_row(watch: Any, decision: Any, *, item: Any = None,
              now: _dt.datetime | None = None) -> dict[str, Any]:
    """One row of his list, in the board's six columns."""
    from ..conditions import MET

    return {
        "id": getattr(watch, "id", ""),
        "item_id": int(getattr(watch, "item_id", 0) or 0),
        "item": getattr(item, "name", "") or getattr(watch, "name", "") or "",
        "icon": getattr(item, "icon", "") or "",
        "rarity": (getattr(item, "rarity", "") or "").lower(),
        "condition": watch.words(),
        "now": decision.chip,
        "tone": "met" if decision.chip == MET else "notyet",
        "decides": decision.decides,
        "read": read_words(decision.read_at, now),
        "read_at": decision.read_at,
        "remove": REMOVE,
        "check": CHECK_NOW,
        "met": bool(decision.met),
        "known": bool(decision.known),
        "added_at": getattr(watch, "added_at", ""),
        "example": False,
    }


def watch_box(rows: Sequence[dict[str, Any]], *, example: dict[str, Any] | None = None,
              shown: int = SHOWN) -> dict[str, Any]:
    """His watch list: met rows first, then not-yet, newest last.

    "Newest last" inside each half: a row he added this morning has not had its
    turn yet, and the ones that have been sitting there for a week are the ones
    he is really watching.
    """
    ordered = sorted(rows, key=lambda r: (0 if r.get("met") else 1, str(r.get("added_at") or "")))
    empty = ""
    if not ordered:
        ordered = [example] if example else []
        empty = WATCH_EMPTY if example else WATCH_EMPTY_PLAIN
    more = max(0, len(ordered) - shown)
    return {"key": "watch", "title": WATCH_TITLE, "subline": WATCH_SUB,
            "columns": [{"key": k, "label": l} for k, l in WATCH_COLUMNS],
            "rows": ordered, "shown": shown, "empty": empty, "note": "", "more": more,
            "more_words": f"{more:,} more · show" if more else "",
            "remove_asks": REMOVE_ASKS}


def example_watch(item: Any, decision: Any, condition: str,
                  now: _dt.datetime | None = None) -> dict[str, Any]:
    """The board's labelled example, built from a real read of a real item.

    Labelled, and it says so twice: the tag on the row and the sentence under
    it.  A made-up row on a screen of real ones is the one thing this list must
    never carry.
    """
    return {"id": "", "item_id": int(getattr(item, "id", 0) or 0),
            "item": f"if you watched {getattr(item, 'name', '')}",
            "icon": getattr(item, "icon", "") or "",
            "rarity": (getattr(item, "rarity", "") or "").lower(),
            "condition": condition, "now": decision.chip,
            "tone": "example", "decides": decision.decides,
            "read": read_words(decision.read_at, now), "read_at": decision.read_at,
            "remove": "", "check": "", "met": bool(decision.met),
            "known": bool(decision.known),
            "added_at": "", "example": True, "tag": EXAMPLE}


def empty_flips() -> dict[str, Any]:
    return flips_box([], {})


def flip_row(flip: Any, now: _dt.datetime | None = None) -> dict[str, Any]:
    """One row of the flips list, in the board's seven columns."""
    return {
        "item_id": int(flip.item_id),
        "item": flip.name,
        "icon": flip.icon,
        "rarity": flip.rarity,
        "buy": flip.buy_at,
        "sell": flip.sell_at,
        "each": flip.each,
        "each_note": f"({flip.percent * 100:.0f}%)",
        "aday": f"about {int(flip.a_day):,}",
        "could": f"{flip.could:,}",
        # The book recorded to its top levels cut a side's depth short (block
        # 18, section 2): the "you could do" figure says so on its hover.
        "could_hover": str(getattr(getattr(flip, "sides", None), "deeper", "") or ""),
        "tied": flip.tied_up,
        # The same figures as numbers, for the table to sort and filter on every
        # row that passes, not only the ten on the screen (block 12, section 3).
        "roi": round(float(flip.percent) * 100.0, 2),
        "aday_n": int(flip.a_day),
        "could_n": int(flip.could),
        "tone": "",
        "read": read_words(flip.book_at, now),
        "book_at": flip.book_at,
        "check": CHECK_NOW,
        "still_passes": bool(getattr(flip, "still_passes", True)),
    }


def slow_row(flip: Any, now: _dt.datetime | None = None) -> dict[str, Any]:
    """One row of the slow option: the fast row's cells with the week's counts
    where the day's would be, and the numbers the table sorts on."""
    row = flip_row(flip, now)
    row["aweek"] = SLOW_WEEK.format(sold=int(flip.sold), filled=int(flip.filled))
    row["aweek_n"] = int(flip.sold)
    row["sold_n"] = int(flip.sold)
    row["filled_n"] = int(flip.filled)
    row["slow"] = True
    return row


def _again(box: dict[str, Any], again: str) -> dict[str, Any]:
    """A kept list served while it is worked out again behind the screen (block 23,
    section 2): its time, in the words the plans use since block 22, after the
    subline - and the page asks again until the new list is in."""
    if again:
        box["subline"] = f"{box['subline']} · {AS_OF_AGAIN.format(clock=again)}"
        box["again"] = True
    return box


def slow_box(rows: Sequence[dict[str, Any]], looked: Any = None,
             shown: int = SHOWN, working: bool = False, again: str = "") -> dict[str, Any]:
    """The slow option's rows for the same table: ten shown, the rest folded, its
    own line and footnote (block 15, section 3b and 3c)."""
    looked = dict(looked or {})
    if working:
        return {"key": "slow", "title": FLIPS_TITLE, "subline": FLIPS_SUB, "columns": [],
                "rows": [], "shown": shown, "empty": FLIPS_WORKING, "note": "", "more": 0,
                "more_words": "", "working": True}
    note = ""
    if looked.get("priced"):
        note = SLOW_NOTE.format(slow=int(looked.get("slow") or 0), priced=int(looked.get("priced") or 0))
    empty = ""
    if looked.get("counting"):
        empty = str(looked["counting"])
    elif not rows:
        empty = SLOW_EMPTY if looked.get("priced") else FLIPS_NO_READS
    more = max(0, len(rows) - shown)
    return _again({"key": "slow", "title": FLIPS_TITLE, "subline": FLIPS_SUB,
                   "columns": [{"key": k, "label": l, "money": k in ("buy", "sell", "each", "tied")}
                               for k, l in SLOW_COLUMNS],
                   "rows": list(rows), "shown": shown, "empty": empty, "note": note, "more": more,
                   "more_words": FLIPS_MORE.format(count=more) if more else "", "working": False,
                   "controls": dict(FLIPS_CONTROLS),
                   "measured_since": str(looked.get("since") or ""),
                   "measured_until": str(looked.get("until") or "")}, again)


def flips_box(rows: Sequence[dict[str, Any]], looked: Any = None,
              shown: int = SHOWN, working: bool = False, again: str = "") -> dict[str, Any]:
    """What is worth flipping now: ten rows, the rest folded, and what was looked at."""
    looked = dict(looked or {})
    if working:
        return {"key": "flips", "title": FLIPS_TITLE, "subline": FLIPS_SUB, "columns": [],
                "rows": [], "shown": shown, "empty": FLIPS_WORKING, "note": "", "more": 0,
                "more_words": "", "working": True}
    note = ""
    if looked.get("priced"):
        note = FLIPS_NOTE.format(passed=int(looked.get("passed") or 0),
                                 priced=int(looked.get("priced") or 0))
    empty = ""
    if looked.get("counting"):
        # The fold is not there to count from yet: the sentence, in place of the
        # rows, and never the old numbers (block 15, section 2c).
        empty = str(looked["counting"])
    elif not rows:
        empty = FLIPS_EMPTY if looked.get("priced") else FLIPS_NO_READS
    more = max(0, len(rows) - shown)
    return _again({"key": "flips", "title": FLIPS_TITLE, "subline": FLIPS_SUB,
                   "columns": [{"key": k, "label": l, "money": k in ("buy", "sell", "each", "tied")}
                               for k, l in FLIP_COLUMNS],
                   "rows": list(rows), "shown": shown, "empty": empty, "note": note, "more": more,
                   "more_words": FLIPS_MORE.format(count=more) if more else "", "working": False,
                   "controls": dict(FLIPS_CONTROLS),
                   # The window the movement figures were measured over, so anybody
                   # checking them by hand can measure the same day.
                   "measured_since": str(looked.get("since") or ""),
                   "measured_until": str(looked.get("until") or "")}, again)


__all__ = ["TITLE", "INTRO", "INTRO_NO_READS", "WATCH_TITLE", "WATCH_SUB", "WATCH_EMPTY",
           "WATCH_EMPTY_PLAIN", "WATCH_COLUMNS", "REMOVE", "REMOVE_ASKS", "EXAMPLE",
           "EXAMPLE_ITEM", "CHECK_NOW", "watch_row", "watch_box", "example_watch",
           "FLIP_COLUMNS", "FLIPS_NOTE", "FLIPS_EMPTY", "FLIPS_CONTROLS",
           "FLIPS_NO_READS", "FLIPS_MORE", "FLIPS_WORKING", "flip_row", "flips_box",
           "SLOW_COLUMNS", "SLOW_WEEK", "SLOW_LINE", "SLOW_NOTE", "SLOW_EMPTY", "slow_row", "slow_box",
           "FLIPS_TITLE", "FLIPS_SUB",
           "SHOWN", "intro", "read_words", "minutes_old", "build",
           "empty_watch", "empty_flips"]
