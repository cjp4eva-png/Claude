"""His watches on the screens (block 34; item 177; the watches picture of 28 September).

A watch is an item and the condition he asked to be told about.  Since block 34 each
condition is said in the picture's plain words ("someone will buy at 35s 63c or more,
681 of them at once" - compass.conditions), a met watch sounds like a drop alert on
the PC he plays on, and the list is edited on the Settings tab: the Watches section
right under the five drop alerts (section 4, sheet C), one row per watch built like
the alert rows, as many as he likes.

The list LIVES on the Item tab (section 5; his "A it is" of 29 September): it is the
tab's resting content, under the search bar (sheet A1), and with an item opened it
folds to one line under the Item screen (sheet A2).  The Market tab has no watch box
any more (sheet E).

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


#: The Item tab's list, in the picture's words (sheets A1 and A2).
LIST_TITLE = "Your watch list"
LIST_SUBLINE = ("what you asked to be told about · met or not yet, from the latest prices · "
                "edit them on the Settings tab")
#: Its columns: the picture's four, then what the Market's rows carried - what decides it
#: today, the prices' age, check now and remove (the block's words; their routes as before).
LIST_COLUMNS: tuple[tuple[str, str], ...] = (
    ("item", "item"), ("condition", "condition"), ("now", "now"), ("since", "since"),
    ("decides", "what decides it today"), ("read", "prices read"), ("check", ""), ("remove", ""))
SINCE = "since {day}, when you set it"
#: ...a row written before rows carried their day (none today): never a blank.
SINCE_NO_DAY = "since you set it"
#: The muted line under each row: its sound.
SOUNDS = "sounds: {sound}"
#: With an item opened: the list folded to one line, the product's own fold (sheet A2).
FOLD_TITLE = "Your watch list:"
FOLD_COUNT = "{watches}, {met} met"
SHOW = "show"
HIDE = "hide"
#: The control on every row that reads that one item from the game this second.
CHECK_NOW = "check now"
LIST_EMPTY = ("Nothing watched yet: open an item and press Watch this item, or add one on the "
              "Settings tab.")
#: A watch he switched off on the Settings tab: its row stays, said so in place.
OFF = "OFF"
OFF_LINE = "switched off on the Settings tab: it never sounds and is not counted"


def _day(stamp: Any) -> str:
    """"19 Sep": the local day a row was set on."""
    import datetime as _dt

    try:
        at = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return ""
    if at.tzinfo is None:
        at = at.replace(tzinfo=_dt.timezone.utc)
    at = at.astimezone()
    return f"{at.day} {at:%b}"


def list_row(watch: Any, decision: Any, *, item: Any = None, now: Any = None, checked: bool = False) -> dict[str, Any]:
    """One row of the Item tab's list: the item with its icon, the condition in plain words, MET or
    NOT YET, since when, what decides it today, the prices' age, check now, remove - and under it,
    its sound."""
    from .market import read_words

    on = bool(getattr(watch, "on", True))
    met = bool(decision.met) and on
    day = _day(getattr(watch, "added_at", ""))
    sound = str(getattr(watch, "sound", "") or "")
    return {
        "id": str(getattr(watch, "id", "") or ""),
        "item_id": int(getattr(watch, "item_id", 0) or 0),
        "item": getattr(item, "name", "") or getattr(watch, "name", "") or "",
        "icon": getattr(item, "icon", "") or "",
        "rarity": (getattr(item, "rarity", "") or "").lower(),
        "condition": watch.words(),
        "now": decision.chip if on else OFF,
        "tone": ("met" if met else "notyet") if on else "off",
        "met": met,
        "on": on,
        "known": bool(decision.known),
        "since": SINCE.format(day=day) if day else SINCE_NO_DAY,
        "decides": decision.decides,
        "read": read_words(decision.read_at, now),
        "read_at": decision.read_at,
        "check": CHECK_NOW,
        "remove": REMOVE,
        "sound_line": SOUNDS.format(sound=sound or "off") if on else OFF_LINE,
        "added_at": str(getattr(watch, "added_at", "") or ""),
        "checked": bool(checked),
    }


def list_payload(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The Item tab's list: met rows first, then not yet, then those switched off; the oldest first
    inside each - a row set this morning has not had its turn yet.  Every row: no cap, no fold of
    rows (the fold is the whole list's, with an item opened)."""
    from ..words import counted

    ordered = sorted(rows, key=lambda r: (0 if r.get("met") else 1 if r.get("on", True) else 2,
                                          str(r.get("added_at") or "")))
    met = sum(1 for r in ordered if r.get("met"))
    return {"title": LIST_TITLE, "subline": LIST_SUBLINE,
            "columns": [{"key": k, "label": label} for k, label in LIST_COLUMNS],
            "rows": ordered, "count": len(ordered), "met": met,
            "count_words": FOLD_COUNT.format(watches=counted(len(ordered), "watch", "watches"), met=f"{met:,}"),
            "fold_title": FOLD_TITLE, "show": SHOW, "hide": HIDE,
            "empty": "" if ordered else LIST_EMPTY, "remove_asks": REMOVE_ASKS}


def form_words() -> dict[str, Any]:
    """The watch form's words, for the page (block 34, section 4)."""
    return {"heading": FORM_HEADING, "when": WHEN, "choose": CHOOSE_ONE,
            "kinds": [{"key": kind, "label": KIND_WORDS[kind]} for kind in MENU_ORDER],
            "at_least": AT_LEAST_LABEL, "at_most": AT_MOST_LABEL, "percent": PERCENT_LABEL,
            "how_many": HOW_MANY_LABEL, "save": WATCH_IT, "cancel": CANCEL, "you_paid": YOU_PAID,
            "no_price": NOT_A_PRICE, "no_quantity": NOT_A_QUANTITY}


__all__ = ["WHEN", "WATCH_IT", "CANCEL", "YOU_PAID", "form_words", "TITLE", "SUBLINE", "ADD", "SOUNDS_OFF",
           "REMOVE", "REMOVE_ASKS", "SEARCH", "NONE_YET", "FILE_MISSING", "settings_row", "settings_section",
           "LIST_TITLE", "LIST_SUBLINE", "LIST_COLUMNS", "SINCE", "SINCE_NO_DAY", "SOUNDS", "FOLD_TITLE",
           "FOLD_COUNT", "SHOW", "HIDE", "CHECK_NOW", "LIST_EMPTY", "OFF", "OFF_LINE", "list_row", "list_payload"]
