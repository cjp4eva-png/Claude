"""The one plural: ``1 day`` / ``29 days`` (block 15, section 1c; list item 92).

His rule of 11 September: "22 more steps folded", never "step(s)".  Every string
a screen can show - the window's pages, the typed commands, ``check``'s lines -
writes a counted thing through :func:`counted`; a guard test scans compass/ for
"(s)" and fails on any.  It lives here, with no import of its own, so the
lowest module can use it; ``compass.graph.model`` offers it beside the money
words too.
"""

from __future__ import annotations


def counted(count: float | int, one: str, many: str | None = None) -> str:
    """``1 day`` / ``29 days`` / ``1,234 steps``: a counted thing, in words.

    ``many`` when the plural is not the word plus an s ("entry", "entries").
    A fraction reads as many: "1.5 days".
    """
    number = int(count) if float(count) == int(count) else float(count)
    said = f"{number:,}" if isinstance(number, int) else f"{number:g}"
    return f"{said} {one if number == 1 else (many or one + 's')}"


def agreeing(count: float | int, one: str, many: str) -> str:
    """The verb after a counted thing, agreeing with its count - "1 line was", "2 lines were" (block 34, section
    11f; the check of 687be43, Finding 15: "1 line already read were matched")."""
    return one if float(count) == 1 else many


#: One to ten in words, the way a sentence says a small count ("All five made today", "Two done today"); past ten,
#: the digits ("None of the 14 done yet this week").
_NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight",
                 9: "nine", 10: "ten"}


def number_words(count: int) -> str:
    """"five" for 5, "14" for 14: the one place a count in a sentence turns into a word (block 40, section 3 - the
    Command Center's daily crafts said "those two" from a table of their own)."""
    return _NUMBER_WORDS.get(int(count), f"{int(count):,}")


def whole_minutes(minutes: float) -> int:
    """The whole minutes gone by, rounded DOWN: the one floor every age's minutes go through - the windows' "4 min
    ago", the phone's "4 minutes ago" and "4 minutes old" (block 36, section 4; the check of cef1e4f, Finding 13:
    at 4 min 30 s the phone said "5 minutes" where the window said "4 min ago")."""
    import math

    return math.floor(max(0.0, float(minutes)))


def minutes_ago(minutes: float) -> str:
    """"4 min ago": the whole minutes gone by, rounded DOWN - "4 min ago" until 5:00, then "5 min ago" - wherever
    an age says its minutes (block 35, section 7c; the check of 5583e8a, Finding 11: rounded to the nearest, the
    map card said "5 min ago" from 4 min 30 s while its heading turned "where you were last seen" at 5 min)."""
    return f"{whole_minutes(minutes):,} min ago"


__all__ = ["counted", "agreeing", "minutes_ago", "whole_minutes", "number_words"]
