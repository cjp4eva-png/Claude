"""The Gem store tab: the whole store as he approved it (block 13, section 6).

The picture he approved is page 8, version 24 of the block-11 picture ("page 8
approved", 20 September 16:11); its words are binding except where block 13
gives other words.  From top to bottom: the Watched box and "What Appointments
will say" side by side (section 5), then the panel "Gem store" - its bar (the
search, the kind menu, five filters that combine, the count), four folds
("In the store now, with an end date", "Coming back, week by week", "Always in
the store", "Out of rotation"), one row with one set of columns for every fold
and every week, the hover on a name, and the foot line.

Every word of the screen comes down in this payload.  gemstore.js arranges
them, fills in the counts its own filters make, and writes none of its own.
The state of each thing is compass.gemstore's (section 3); "yours?" is the one
function on the account's side (section 4); the stars are section 5's.
"""

from __future__ import annotations

import datetime as _dt
import re
from typing import Any, Iterable, Mapping, Sequence

from .. import gemstore as G
from ..everywhere import NO_DISCOUNT, NO_STORE_PRICE
from .ages import clock

TITLE = "Gem store"
#: The panel's sub-line, every figure live: the count, the last month the
#: game's schedule reaches, the rate and its time.
SUBLINE = "the whole store · {count:,} things · rotation dates from the game’s own schedule, through {reaches}"
SUBLINE_NO_SCHEDULE = "the whole store · {count:,} things · the game’s own schedule is not loaded"
RATE = " · {rate} at today’s rate ({clock})"
#: When the game's catalogue has not been refreshed for more than ten days, the
#: sub-line says since when.
STALE_DAYS = 10
STALE = " · the game’s store data was last read {day}, {days:,} days ago"

SEARCH = "Search the whole store: a name, or part of one"
EVERY_KIND = "every kind"
FILTERS: tuple[tuple[str, str], ...] = (
    ("sale", "on sale"),
    ("ending", "leaving or sale ending within 7 days"),
    ("soon", "coming within 4 weeks"),
    ("notyours", "not unlocked yet"),
    ("watched", "watched"),
)
#: How far ahead "leaving or sale ending" and "coming" look, in days.
ENDING_DAYS = 7
SOON_DAYS = 28
#: Under the bar, only while "not unlocked yet" is on: the product's words, not
#: the picture's (the picture's hint spoke of the picture's own limits).
HINT = ("“Not unlocked yet” is answered from your account as the recorder last read it ({time}): skins, "
        "outfits, gliders, minis, mail carriers, finishers, novelties, emotes, jade bot skins and the mount "
        "skins Compass can match, and what Black Box saw. Things that are used up are left out.")
FOOT = ("“Yours?” comes from your account as the recorder last read it ({time}), or from what Black Box saw "
        "arrive and go where the game’s API does not list the unlock; hover an answer to see which.")
#: What the time in those two says when the recorder has never read his unlocks.
NEVER_READ = "it has not read them yet"

FOLDS: tuple[dict[str, str], ...] = (
    {"key": G.FOLD_NOW, "title": "In the store now, with an end date", "sub": "the first leaves {day}"},
    {"key": G.FOLD_COMING, "title": "Coming back, week by week", "sub": "the game’s own dates"},
    {"key": G.FOLD_ALWAYS, "title": "Always in the store", "sub": "no end date"},
    {"key": G.FOLD_OUT, "title": "Out of rotation", "sub": "no return date known · last seen first"},
)
#: One set of columns for every fold and every week, headed as on the picture.
COLUMNS: tuple[tuple[str, str], ...] = (
    ("star", ""), ("item", "item"), ("state", "in the store"), ("kind", "kind"), ("gems", "gems"),
    ("gold", "today’s gold"), ("yours", "yours?"),
)
#: The words the page fills in with its own counts.
WORDS: Mapping[str, str] = {
    "week": "{count} {things} · in {days}",
    "thing": "thing",
    "things": "things",
    "more": "show {step} more of the {left} left",
    "all": "{total} things",
    "match": "{shown} of {total} match",
    "empty": "Nothing matches here.",
    "was": "was {gems}",
    "for_many": "{gems} for {many}",
    "no_price": NO_STORE_PRICE,
    "no_price_cell": "–",
}
#: Sixty at a time in the two long folds; the next four weeks open; a fold with
#: one to sixty matches opens by itself while a search, the menu or a filter is on.
STEP = 60
WEEKS_OPEN = 4
OPENS_ITSELF = 60

# The hover's words.
NO_DESCRIPTION = "The game gives this one no description."
CONTENTS = "what is in it"
IN_THE_STORE = "in the store"
EARLIER = "earlier in the store · {times:,} time{s}{since}"
EARLIER_MORE = "and {count:,} earlier"
#: 3f: the prices of earlier periods are today's regular price less each period's discount.
EARLIER_NOTE = "earlier prices are worked out from today's regular price and each period's discount"
FULL_PRICE = "full price"
OFF = "{off}% off"
HABIT = "its habit"
HABIT_WORDS = ("It has most often come back in {month} ({count} of its {times} times). "
               "That is its past, not a promise.")
#: A thing always in the store never came and went: its other periods are its
#: sales and promotions (block 14, section 5e; list item 81).
SALES = "its sales and promotions · {times:,} time{s}{since}"
SALES_HABIT_WORDS = ("It has most often been on sale in {month} ({count} of its {times} times). "
                     "That is its past, not a promise.")
#: A bundle's store text stops where its own list begins, and "what is in it" says
#: the list; a lead-in left with nothing after it goes (block 14, section 5f).
LEAD_IN = re.compile(r"(?:^|(?<=[.!?]))\s*[^.!?]*\b(?:the following|following items?)\s*:?\s*$", re.I)
NEVER = "Never on record: it may be new."
EARLIER_NONE = "earlier in the store"
#: "3 × " in front of a part that comes more than once in a bundle.
TIMES = "{count:,} × "
WAYS = "other ways to get it"
#: The newest this many earlier periods, then "and N earlier".
EARLIER_SHOWN = 7


def _iso(moment: _dt.datetime | None) -> str:
    return moment.astimezone(_dt.timezone.utc).isoformat().replace("+00:00", "Z") if moment else ""


def _date(moment: _dt.datetime | None) -> str:
    return moment.astimezone(_dt.timezone.utc).date().isoformat() if moment else ""


def in_days(moment: _dt.datetime, now: _dt.datetime) -> str:
    """"5 days", "1 day", "today" - by the calendar, as the store counts."""
    days = G.days_until(moment, now)
    return "today" if days <= 0 else "1 day" if days == 1 else f"{days:,} days"


def state_cell(state: G.State, now: _dt.datetime) -> dict[str, Any]:
    """The "in the store" cell: its words, the muted part after them, and whether
    the whole cell is muted - all cut from the one sentence compass.gemstore makes."""
    said = G.state_words(state, now)
    if state.fold in (G.FOLD_NOW, G.FOLD_COMING) and " · " in said:
        head, tail = said.split(" · ", 1)
        return {"words": head, "sub": "· " + tail, "muted": False}
    return {"words": said, "sub": "", "muted": state.fold in (G.FOLD_ALWAYS, G.FOLD_OUT)}


def row(state: G.State, *, yours: Any = None, gold: int | None = None, now: _dt.datetime) -> dict[str, Any]:
    """One thing, in one row of the one set of columns."""
    cell = state_cell(state, now)
    leaves = state.until if state.until is not None else state.sale_until
    was = state.regular if (state.in_store and state.on_sale and state.regular
                            and state.price_now is not None and state.regular > state.price_now) else None
    out: dict[str, Any] = {
        "key": state.key, "name": state.name, "rarity": state.rarity, "icon": state.icon,
        "item_id": state.item_id, "fold": state.fold,
        # A bundle, or a thing with no chat code of its own, shows no chip.
        "code": "" if state.kind == G.BUNDLE else state.chat_link,
        # Two rows share this name: what tells this one apart (block 15, section 6a).
        "apart": state.apart,
        "state": cell["words"], "state_sub": cell["sub"], "muted": cell["muted"],
        "sale": G.sale_words(state, now), "on_sale": bool(state.in_store and state.on_sale),
        "kind": state.kind, "gems": state.price_now, "was": was, "many": state.per if state.per > 1 else None,
        "gold": gold, "yours": getattr(yours, "words", "") if yours is not None else "",
        # Which source answered, for the hover, and which of the four states it
        # is (block 16, section 1): api, holdings, blackbox, not_known, used_up.
        "yours_from": getattr(yours, "source", "") if yours is not None else "",
        "yours_state": getattr(yours, "state", "") if yours is not None else "",
        # "not unlocked yet" is every thing whose "yours?" is not "you own it".
        "owned": (bool(yours.owned) if getattr(yours, "owned", None) is not None else None)
                 if yours is not None else None,
        "leaves": _iso(leaves) if state.in_store else "",
        "leaves_day": G.day_words(leaves, now) if (state.in_store and leaves) else "",
        "ends": _iso(state.ends) if state.in_store else "",
        "back": _iso(state.back_from) if state.fold == G.FOLD_COMING else "",
        "back_day": G.day_words(state.back_from, now) if (state.fold == G.FOLD_COMING and state.back_from) else "",
        "back_in": in_days(state.back_from, now) if (state.fold == G.FOLD_COMING and state.back_from) else "",
        # Always in the store and on the rotation again on a day to come: "coming
        # within 4 weeks" counts it - "That date is often the cheapest moment to
        # buy" (block 14, section 5b).  A rotation's end is not a leaving.
        "rotation": (_iso(state.rotation_from)
                     if (state.rotation_from is not None and not state.rotation_running) else ""),
        "last": _date(state.last_seen),
    }
    if state.price_now is None:
        out["no_price"] = state.no_price or NO_STORE_PRICE
    # 2,036 rows: a field with nothing to say is left out rather than sent empty
    # (the page reads a missing field as empty, and the payload is a third smaller).
    return {key: value for key, value in out.items() if not (value is None or value is False or value == "")}


def subline(count: int, sources: Any, *, rate_words: str = "", rate_at: Any = "",
            now: _dt.datetime) -> str:
    reaches = getattr(sources, "schedule_reaches", None)
    said = (SUBLINE.format(count=count, reaches=f"{G.MONTH_NAMES[reaches.month - 1]} {reaches.year}")
            if reaches else SUBLINE_NO_SCHEDULE.format(count=count))
    if rate_words:
        said += RATE.format(rate=rate_words, clock=clock(rate_at) or "time not recorded")
    fetched = getattr(sources, "catalogue_fetched_at", None)
    if fetched is not None and (now - fetched) > _dt.timedelta(days=STALE_DAYS):
        said += STALE.format(day=G.day_words(fetched, now), days=(now - fetched).days)
    return said


def read_time(stamp: Any, now: _dt.datetime) -> str:
    """When the recorder last read his unlocks, on his own clock: "06:12" today,
    "Sun 20 Sep, 18:29" another day."""
    at = G._utc(stamp)
    if at is None:
        return NEVER_READ
    local, today = at.astimezone(), now.astimezone()
    if local.date() == today.date():
        return f"{local:%H:%M}"
    return f"{G._WEEKDAYS[local.weekday()]} {local.day} {G._MONTHS[local.month - 1]}, {local:%H:%M}"


def build(states: Mapping[str, G.State], sources: Any, *, rows: Sequence[dict[str, Any]],
          boxes: Mapping[str, Any], starred: Iterable[str], read_at: Any = "", rate_words: str = "",
          rate_at: Any = "", now: _dt.datetime) -> dict[str, Any]:
    """The whole tab, in the order it is shown."""
    kinds = sorted({str(r.get("kind") or "") for r in rows if r.get("kind")})
    when = read_time(read_at, now)
    return {
        "title": TITLE,
        "subline": subline(len(rows), sources, rate_words=rate_words, rate_at=rate_at, now=now),
        "missing": list(getattr(sources, "missing", []) or []),
        "watched": boxes.get("watched"), "says": boxes.get("says"),
        "starred": sorted(set(starred)),
        "bar": {"search": SEARCH, "every_kind": EVERY_KIND, "kinds": kinds,
                "filters": [{"key": key, "label": label} for key, label in FILTERS],
                "hint": HINT.format(time=when), "ending_days": ENDING_DAYS, "soon_days": SOON_DAYS},
        "folds": [dict(fold) for fold in FOLDS],
        "columns": [{"key": key, "label": label} for key, label in COLUMNS],
        "words": dict(WORDS),
        "step": STEP, "weeks_open": WEEKS_OPEN, "opens_itself": OPENS_ITSELF,
        "rows": list(rows),
        "foot": FOOT.format(time=when),
        "now": _iso(now),
    }


# ---------------------------------------------------------------- the hover --

_TAGS = re.compile(r"<[^>]+>")


def _readable(text: str) -> str:
    """A description as the game shows it, without its colour tags and breaks."""
    said = _TAGS.sub(" ", str(text or "").replace("<br>", " ").replace("<br/>", " ").replace("\n", " "))
    return re.sub(r"\s+", " ", G.plain(said)).strip()


def _period_dates(one: Mapping[str, Any]) -> str:
    def said(raw: Any) -> str:
        text = str(raw or "").strip()
        try:
            return G.date_words(_dt.datetime.fromisoformat(text).replace(tzinfo=_dt.timezone.utc))
        except ValueError:
            return G.plain(text)
    return f"{said(one.get('from'))} – {said(one.get('to'))}".strip(" –")


def up_to_the_list(text: str) -> str:
    """A bundle's store text up to its own list of parts, without a lead-in left
    dangling: "This package contains a Flower Corsage Shoulder Skin and Flower
    Eyepatch Skin." rather than that sentence, "This pack contains the following
    items:" and the two names again (block 14, section 5f).

    The load keeps the page's list as lines ("* Flower Eyepatch Skin"); a copy
    written by the earlier load has it as " · Flower Eyepatch Skin".
    """
    said = str(text or "")
    cuts = [at for at in (said.find("\n*"), said.find("\n\u00b7"), said.find(" \u00b7 ")) if at >= 0]
    if not cuts:
        return said
    said = said[:min(cuts)].rstrip()
    return LEAD_IN.sub("", said).strip()


def hover(state: G.State, sources: Any, *, now: _dt.datetime, ways: Sequence[str] = ()) -> dict[str, Any]:
    """Everything the hover on a name says, asked for when it first opens."""
    contents = [{"name": part.get("name"), "count": int(part.get("count") or 1),
                 "times": TIMES.format(count=int(part.get("count") or 1)) if int(part.get("count") or 1) > 1 else "",
                 "icon": part.get("icon") or "", "rarity": part.get("rarity") or "", "item_id": part.get("item_id"),
                 "code": part.get("chat_link") or ""} for part in state.contents]
    description = _readable(up_to_the_list(state.description) if contents else state.description)
    # Always in the store: the live period is the stay, and every other one is a
    # sale or a promotion - never "earlier in the store" (block 14, section 5e).
    always = (state.in_store and state.until is None
              and any(str(one.get("to") or "").strip().lower() == "live" for one in state.earlier))
    periods = ([one for one in state.earlier if str(one.get("to") or "").strip().lower() != "live"]
               if always else list(state.earlier))
    times = len(periods) if always else state.times
    since = str(periods[0].get("from") or "")[:4] if (always and periods) else state.since
    earlier = list(reversed(periods))
    shown = earlier[:EARLIER_SHOWN]
    out: dict[str, Any] = {
        "key": state.key, "name": state.name, "rarity": state.rarity, "picture": state.picture,
        "description": description or ("" if contents else NO_DESCRIPTION),
        "no_description": not description and not contents,
        "contents_title": CONTENTS if contents else "", "contents": contents,
        "store_title": IN_THE_STORE, "store": G.in_the_store_words(state, sources, now),
        "earlier_title": "", "earlier": [], "earlier_more": "", "earlier_note": "",
        "habit_title": "", "habit": "", "never": "",
        "ways_title": WAYS if ways else "", "ways": list(ways),
    }
    if shown:
        out["earlier_title"] = (SALES if always else EARLIER).format(
            times=times, s="" if times == 1 else "s", since=f" since {since}" if since else "")
        out["earlier"] = [{"dates": _period_dates(one),
                           "gems": f"{one['gems']:,} gems" if one.get("gems") else "",
                           "off": OFF.format(off=one["off"]) if one.get("off") else (NO_DISCOUNT if always else FULL_PRICE),
                           "note": G.plain(str(one.get("note") or ""))} for one in shown]
        left = times - len(shown)
        out["earlier_more"] = EARLIER_MORE.format(count=left) if left > 0 else ""
        out["earlier_note"] = EARLIER_NOTE if any(one.get("gems") for one in shown) else ""
        if always:
            habit = _sales_habit(periods)
            if habit:
                out["habit_title"] = HABIT
                out["habit"] = SALES_HABIT_WORDS.format(month=G.MONTH_NAMES[habit[0] - 1], count=habit[1],
                                                        times=len(periods))
        elif state.habit:
            month, count, times = state.habit
            out["habit_title"] = HABIT
            out["habit"] = HABIT_WORDS.format(month=G.MONTH_NAMES[month - 1], count=count, times=times)
    elif state.fold == G.FOLD_COMING and not state.returning:
        # Coming, with no past period anywhere - not even an undated earlier price.
        out["earlier_title"] = EARLIER_NONE
        out["never"] = NEVER
    return out


def _sales_habit(periods: Sequence[Mapping[str, Any]]) -> tuple[int, int] | None:
    """(month, how many) of the month most of a thing's sales began in, by the
    same rule the store's habits use (G.HABIT_PERIODS, G.HABIT_SAME_MONTH)."""
    from collections import Counter

    months = Counter()
    for one in periods:
        try:
            months[int(str(one.get("from") or "")[5:7].strip("-") or 0)] += 1
        except ValueError:
            continue
    months.pop(0, None)
    if len(periods) < G.HABIT_PERIODS or not months:
        return None
    month, count = months.most_common(1)[0]
    return (month, count) if count >= G.HABIT_SAME_MONTH else None


__all__ = ["TITLE", "SUBLINE", "SEARCH", "EVERY_KIND", "FILTERS", "HINT", "FOOT", "FOLDS", "COLUMNS", "WORDS",
           "STEP", "WEEKS_OPEN", "OPENS_ITSELF", "ENDING_DAYS", "SOON_DAYS", "STALE_DAYS", "NO_DESCRIPTION",
           "EARLIER_NOTE", "NEVER", "WAYS", "state_cell", "row", "subline", "read_time", "build", "hover",
           "in_days"]
