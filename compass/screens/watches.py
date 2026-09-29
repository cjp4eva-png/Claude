"""His watches on the screens (block 34; item 177; the watches picture of 28 September).

A watch is an item and the condition he asked to be told about.  Since block 34 each
condition is said in the picture's plain words ("someone will buy at 35s 63c or more,
681 of them at once" - compass.conditions), a met watch sounds like a drop alert on
the PC he plays on, and the list is edited on the Settings tab: the Watches section
right under the five drop alerts (section 4, sheet C), one row per watch built like
the alert rows, as many as he likes.

Every word of those parts is here, and the page draws them as they come down.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from ..conditions import (AT_LEAST_LABEL, AT_MOST_LABEL, CHOOSE_ONE, FORM_HEADING, HOW_MANY_LABEL, KIND_WORDS,
                          MENU_ORDER, NOT_A_PRICE, NOT_A_QUANTITY, PERCENT_LABEL)

#: The watch form (sheets D1 and D2): its heading, the "when" menu in the picture's words and
#: order, the boxes' labels, its two buttons.  They come down with the item's payload, so the
#: page says no kind of its own.
WHEN = "when"
WATCH_IT = "Watch it"
CANCEL = "Cancel"
#: Beside the percent box: what he paid, the figure the percent is added to.
YOU_PAID = "you paid {money}"

#: The Settings tab's section, in the picture's words (sheet C).
TITLE = "Watches"
SUBLINE = "one row per watch · a met watch sounds like a drop alert · as many as you like"
ADD = "add another watch"
#: A watch with no sound of its own, until he imports one; then the file's name.
SOUNDS_OFF = "sounds: off"
#: The row's remove control, and what it asks in place - never a pop-up over the row.
REMOVE = "remove"
REMOVE_ASKS = "Remove?"
#: The add form's item search: the top bar's own control, with its own words.
SEARCH = "search the item to watch"
#: The section with no watch on it: never a blank.
NONE_YET = "Nothing watched yet: add one below, or press Watch this item on an item's own screen."
#: A sound he imported that is not in the sounds folder any more: the alert rows' words.
FILE_MISSING = "{sound} · the file is missing"


def settings_row(watch: Any, *, item: Any = None, sounds: Mapping[str, bool] | None = None) -> dict[str, Any]:
    """One watch as the Settings tab edits it: the item with its icon and rarity border,
    on/off, the condition with its coins, remove, and its sound."""
    sound = str(getattr(watch, "sound", "") or "")
    missing = bool(sound) and (sounds or {}).get(sound) is False
    return {"id": str(getattr(watch, "id", "") or ""),
            "item_id": int(getattr(watch, "item_id", 0) or 0),
            "name": getattr(item, "name", "") or getattr(watch, "name", "") or f"item {getattr(watch, 'item_id', '')}",
            "icon": getattr(item, "icon", "") or "",
            "rarity": (getattr(item, "rarity", "") or "").lower(),
            "on": bool(getattr(watch, "on", True)),
            "words": watch.words(),
            "sound": sound,
            "sound_text": (FILE_MISSING.format(sound=sound) if missing else sound or SOUNDS_OFF),
            "sound_missing": missing}


def settings_section(watches: Iterable[Any], *, items: Mapping[int, Any] | None = None,
                     sounds: Mapping[str, bool] | None = None) -> dict[str, Any]:
    """The Watches section: every watch, in the order he set them - no cap, no scroll box."""
    rows = [settings_row(w, item=(items or {}).get(int(w.item_id)), sounds=sounds) for w in watches]
    return {"title": TITLE, "subline": SUBLINE, "rows": rows, "add": ADD, "remove": REMOVE,
            "remove_asks": REMOVE_ASKS, "search": SEARCH, "empty": "" if rows else NONE_YET}


def form_words() -> dict[str, Any]:
    """The watch form's words, for the page (block 34, section 4)."""
    return {"heading": FORM_HEADING, "when": WHEN, "choose": CHOOSE_ONE,
            "kinds": [{"key": kind, "label": KIND_WORDS[kind]} for kind in MENU_ORDER],
            "at_least": AT_LEAST_LABEL, "at_most": AT_MOST_LABEL, "percent": PERCENT_LABEL,
            "how_many": HOW_MANY_LABEL, "save": WATCH_IT, "cancel": CANCEL, "you_paid": YOU_PAID,
            "no_price": NOT_A_PRICE, "no_quantity": NOT_A_QUANTITY}


__all__ = ["WHEN", "WATCH_IT", "CANCEL", "YOU_PAID", "form_words", "TITLE", "SUBLINE", "ADD", "SOUNDS_OFF",
           "REMOVE", "REMOVE_ASKS", "SEARCH", "NONE_YET", "FILE_MISSING", "settings_row", "settings_section"]
