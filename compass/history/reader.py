"""The charts' door into the price history store: one item's lines of one kind, in order.

    compass.history.read(root, item_id, kind, since=None, until=None)

The lines come in the order of their moment; where both sources hold the same moment
(GW2EI's and DataWars2's days from 28 July to 23 September 2026) both lines are given,
DataWars2's first - nothing is merged into one line, so a chart can show either source or
lay them side by side.  ``since`` and ``until`` take a day ("2026-07-28"), a moment
("2026-07-28T18:00:00Z"), a date or a datetime, and both ends are kept; a day given as
``until`` for the hourly, minute or raw kind keeps the whole of that day.

A file that cannot be read never stops the reader (history 1c): it answers the lines before the
damage (none for a file of zeros) and says why once (history 1d): into ``said`` when the caller
passes a list, so a chart shows it, or else to Compass's log - never both, so ``status`` prints it
once: "The history file daily/2394 cannot be read (it ends too soon): these are the lines before
the damage. No run sets it aside by itself yet: that comes with the read-back check of a later
block."  (A writer sets aside only a file it meets, and a finished item is met by no run.)

Nothing here writes, and nothing is drawn yet: the charts block reads through this.
"""

from __future__ import annotations

import datetime as _dt
import logging
import os
from pathlib import Path
from typing import Any

from .store import KINDS, at_key, moment, read_what_it_can


def _bound(value: Any, kind: str, *, end: bool) -> tuple[str, str] | None:
    if value is None:
        return None
    if isinstance(value, _dt.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=_dt.timezone.utc)
        text = value.astimezone(_dt.timezone.utc).isoformat()
    elif isinstance(value, _dt.date):
        text = value.isoformat()
    else:
        text = str(value)
    if kind == "daily":
        return at_key(moment(text, day=True))
    if len(text) == 10:                                   # a whole day: its first or its last moment
        return (f"{text}T23:59:59", "9" * 9) if end else (f"{text}T00:00:00", "0" * 9)
    return at_key(moment(text))


def read(root: str | os.PathLike[str], item_id: int | str, kind: str, since: Any = None,
         until: Any = None, *, said: list[str] | None = None) -> list[dict[str, Any]]:
    """One item's lines of one kind, in order of moment, both sources kept; ``said`` gets a sentence
    for a file that cannot be read (the lines before the damage are answered).  Without ``said`` the
    sentence goes to the log, its only voice; with it, the caller shows it and nothing is logged."""
    if kind not in KINDS:
        raise ValueError(f"not a kind of the history store: {kind} (the kinds are {', '.join(KINDS)})")
    lines, why = read_what_it_can(Path(root) / kind / f"{int(item_id)}.jsonl.gz")
    if why:
        sentence = (f"The history file {kind}/{int(item_id)} cannot be read ({why}): "
                    f"{'these are the lines before the damage' if lines else 'none of its lines can be read'}. "
                    f"No run sets it aside by itself yet: that comes with the read-back check of a later block.")
        if said is not None:
            said.append(sentence)
        else:
            logging.getLogger("compass.history").warning("%s", sentence)
    low, high = _bound(since, kind, end=False), _bound(until, kind, end=True)
    if low is None and high is None:
        return lines
    return [line for line in lines
            if (low is None or at_key(line["at"]) >= low) and (high is None or at_key(line["at"]) <= high)]


__all__ = ["read"]
