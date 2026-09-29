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


__all__ = ["counted", "agreeing"]
