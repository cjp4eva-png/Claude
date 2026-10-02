"""Paging, in the one shared place every tool goes through (block 42, section 3; THE list item 190, his 156 and 159).

His words, 1 October: "what i care about is getting a correct question with full answer not some half assed wrong
answer".  An answer that left rows out used to say only "rows_not_shown" - a number Claude could not ask past.  Now:

* every tool takes two optional arguments, ``start`` (the first row's number, 1 by default) and ``rows`` (how many,
  the page size by default, never more than the page size) - added once, to every tool's schema, by
  :func:`with_paging`, and taken by :func:`paged` from the whole answer the tool made;
* every answer carries ``rows_shown``: {"from": N, "to": M, "of": T}, T counted over EVERY row the tool found;
* when rows are left after the page (T > M), the spoken part says so: "Rows N to M of T; ask again with start=M+1 for
  the next." - and a page asked past the end says that plainly;
* the page size is the setting ``door.rows_per_answer`` (gw2api.settings), its default the most trade rows that fit
  one answer, measured (DEFAULT_ROWS_PER_ANSWER there);
* ``compass.mcp.protocol.fitted`` stays the last guard: an answer still too big loses rows off the end of its page,
  and ``rows_shown`` and the spoken part follow (:func:`refitted`).

A total an answer says (the trades' grand total, the summary sentence) is worked out by the tool over every row before
any page is cut, so it is never a page's.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from . import words

#: The two arguments every tool takes, as its schema says them.
START = "start"
ROWS = "rows"


def schema_words(size: int) -> dict[str, dict[str, Any]]:
    """The two paging arguments of every tool's schema."""
    return {
        START: {"type": "integer", "minimum": 1, "default": 1,
                "description": ("optional: the number of the first row to return, 1 for the first; an answer that has "
                                "more rows says 'Rows N to M of T' - ask again with start=M+1 for the next, until "
                                "every row is read")},
        ROWS: {"type": "integer", "minimum": 1, "maximum": int(size), "default": int(size),
               "description": f"optional: how many rows to return, at most {int(size):,} (the page size)"},
    }


def with_paging(schema: Mapping[str, Any], size: int) -> dict[str, Any]:
    """A tool's arguments with ``start`` and ``rows`` beside its own."""
    said = dict(schema)
    said["properties"] = {**dict(schema.get("properties") or {}), **schema_words(size)}
    return said


def page_of(arguments: Mapping[str, Any], size: int) -> tuple[int, int]:
    """(start, rows) from a call's arguments: whole numbers of at least 1; rows never more than the page size."""
    def whole(name: str, default: int) -> int:
        raw = arguments.get(name, default)
        if raw is None:
            return default
        if isinstance(raw, bool) or (isinstance(raw, float) and not raw.is_integer()):
            raise ValueError(f"{name} must be a whole number, not {raw!r}")
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{name} must be a whole number, not {raw!r}") from None
        if value < 1:
            raise ValueError(f"{name} must be at least 1")
        return value

    return whole(START, 1), min(whole(ROWS, size), int(size))


def page_words(first: int, last: int, total: int) -> str:
    """"Rows 1 to 500 of 1,234; ask again with start=501 for the next" - said when rows are left after the page."""
    return f"Rows {first:,} to {last:,} of {total:,}; ask again with start={last + 1} for the next"


def past_the_end_words(start: int, total: int) -> str:
    """A page asked past the last row: "There are 1,234 rows, so start=2000 is past the last of them"."""
    if total == 0:
        return f"There are no rows, so start={start} is past the end"
    return f"There {'is' if total == 1 else 'are'} {total:,} row{'' if total == 1 else 's'}, so start={start} is " \
           f"past the last of them"


def respoken(spoken: str, sentence: str) -> tuple[str, int]:
    """The answer's spoken part with the paging sentence in it, fit to be heard (``words.speak``): at most six
    sentences, so a sixth of the tool's own is left out to make room - the last one kept, as that is where an answer
    says where it came from.  Returns (the words, how many of the tool's sentences were left out)."""
    said = words.sentences(spoken)
    left_out = 0
    if len(said) >= words.MOST_SENTENCES:
        left_out = len(said) - (words.MOST_SENTENCES - 1)
        said = said[:words.MOST_SENTENCES - 2] + said[-1:]
    parts = (said[:-1] + [sentence] + said[-1:]) if said else [sentence]
    try:
        return words.speak(parts), left_out
    except words.NotSayable:
        return words.fit([sentence] + said), left_out


#: A whole answer may hand the names of its rows' items over once, here, rather than on every row (the trades' tens of
#: thousands of rows): the page then carries ITEMS, the names of the items on that page alone.
NAMES = "_names"
ITEMS = "items"


def paged(answer: Mapping[str, Any], start: int, count: int) -> dict[str, Any]:
    """The rows ``start`` to ``start + count - 1`` of a whole answer, with ``rows_shown`` and, when rows are left
    after them, the sentence that says how to ask for the next; the names of the page's items once, when the answer
    handed them over (``_names``)."""
    said = dict(answer)
    rows = list(said.get("rows") or [])
    total = len(rows)
    page = rows[start - 1:start - 1 + count]
    said["rows"] = page
    last = start - 1 + len(page)
    said["rows_shown"] = {"from": start, "to": last, "of": total}
    said.pop("rows_not_shown", None)
    names = said.pop(NAMES, None)
    if isinstance(names, Mapping):
        on_the_page = {row.get("item_id") for row in page if isinstance(row, Mapping)}
        said[ITEMS] = {str(item): names[item] for item in sorted(i for i in on_the_page if i in names)}
    sentence = ""
    if start > 1 and start > total:
        sentence = past_the_end_words(start, total)
    elif total > last:
        sentence = page_words(start, last, total)
    if sentence:
        said["spoken"], left_out = respoken(str(said.get("spoken") or ""), sentence)
        if left_out:
            said["sentences_left_out"] = int(said.get("sentences_left_out") or 0) + left_out
    return said


def refitted(answer: Mapping[str, Any], cut: int) -> dict[str, Any]:
    """After ``protocol.fitted`` left ``cut`` rows off the end of a page: ``rows_shown`` and the spoken part follow,
    so the cut is said the same way as any page that leaves rows out."""
    said = dict(answer)
    shown = said.get("rows_shown")
    if not isinstance(shown, Mapping) or not cut:
        return said
    first, total = int(shown.get("from") or 1), int(shown.get("of") or 0)
    last = first - 1 + len(said.get("rows") or [])
    said["rows_shown"] = {"from": first, "to": last, "of": total}
    if isinstance(said.get(ITEMS), Mapping):
        kept_ids = {str(row.get("item_id")) for row in said.get("rows") or [] if isinstance(row, Mapping)}
        said[ITEMS] = {k: v for k, v in said[ITEMS].items() if k in kept_ids}
    spoken = str(said.get("spoken") or "")
    # The page's own sentence, if it had one, gives way to the one with the new last row.
    kept = [s for s in words.sentences(spoken) if not s.startswith(f"Rows {first:,} to ")]
    said["spoken"], left_out = respoken(" ".join(kept), page_words(first, last, total))
    if left_out:
        said["sentences_left_out"] = int(said.get("sentences_left_out") or 0) + left_out
    return said


def paging(handler: Callable[[Mapping[str, Any]], dict[str, Any]],
           size: Callable[[], int]) -> Callable[[Mapping[str, Any]], dict[str, Any]]:
    """A tool's handler that pages its whole answer: the arguments checked first (a wrong one is the asker's to fix,
    before any work), the tool's own arguments handed on without the two of paging."""
    def run(arguments: Mapping[str, Any]) -> dict[str, Any]:
        start, count = page_of(arguments, size())
        own = {k: v for k, v in arguments.items() if k not in (START, ROWS)}
        return paged(handler(own), start, count)

    return run


__all__ = ["with_paging", "schema_words", "page_of", "paged", "refitted", "paging", "page_words",
           "past_the_end_words", "respoken", "START", "ROWS"]
