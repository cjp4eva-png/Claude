"""The game's own daily and weekly tasks, and its clocks that are not events: the Appointments box's rows that the
schedule file does not hold (block 40, section 3; the appointments picture's P1 rows 1, 2, 3, 4 and 6 and P3 rows 1
and 4, his "Yes to p1 p2 p3 my own row words move into appointments too" of 29 Sep 02:30, the map bonus rewards out
altogether, 02:21).

Each is pinned through the pin search (section 4) as kind "task", key "task:<slug>", and drawn in one of the
picture's two row shapes:

``clock``
    renderAppointments' pinned row: the name, when it next changes, then plain sentences - an item named with its
    icon before it, a waypoint as the code chip - the game's tick, where it keeps one, inside them ("None done yet
    today.");
``tick``
    the task row: the same cells, its detail starting with the tick - the game's words in the checklist's ok /
    not-yet colours, or his own tick chip where only he can tick it.

Every number comes from the game's own data on disk and his record: the raid bounties from the achievement
categories (475, today's and tomorrow's) named by the achievements; the weekly strikes from achievement 9125's parts
and his bits; the agents from the wiki's own table with the game's map data (``compass.graph.pact``); daily crafting
from api-dailycrafting and the items; his WvW match from his record (block 40, section 5).  Every tick goes through
THE RESET CHECK (``compass.resets.list_judged``), every time is the game's UTC rule on his own clock.  No gw2.app feed.
"""

from __future__ import annotations

import datetime as _dt
import math
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from .words import number_words

KIND = "task"
PREFIX = "task:"
CLOCK, TICK = "clock", "tick"


@dataclass(frozen=True)
class Task:
    """One of the game's tasks or clocks, as the box and the pin search name it."""

    slug: str
    name: str
    shape: str
    #: What the pin search also answers to beside the name: "strike" finds the raid bounties (the picture's P2).
    also: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        return PREFIX + self.slug


RAID_BOUNTIES = Task("raid-bounties", "Raid bounties today", CLOCK, ("strike", "raid bounty", "raid bounties"))
WEEKLY_STRIKES = Task("weekly-strikes", "Weekly strike missions", TICK, ("strike", "raid encounters"))
PSNA = Task("psna", "Pact Supply Network Agents", CLOCK, ("psna",))
WVW_SKIRMISH = Task("wvw-skirmish", "WvW skirmish", CLOCK, ("world vs world",))
WVW_MATCHUP = Task("wvw-matchup", "WvW matchup reset", CLOCK, ("world vs world",))
WEEKLY_RESET = Task("weekly-reset", "Weekly reset", CLOCK, ("server reset",))
DAILY_CRAFTING = Task("daily-crafting", "Daily crafting", CLOCK, ())
#: Comes with the agents' pin (the picture's P3 row 4): one thing from each agent a day, ticked by him.
PSNA_GOODS = Task("psna-goods", "Pact Supply Network Agents: buy the day's goods", TICK)

#: What the pin search offers, in the picture's order.
OFFERED: tuple[Task, ...] = (RAID_BOUNTIES, WEEKLY_STRIKES, PSNA, WVW_SKIRMISH, WVW_MATCHUP, WEEKLY_RESET,
                             DAILY_CRAFTING)
BY_KEY: dict[str, Task] = {t.key: t for t in OFFERED + (PSNA_GOODS,)}

# -- the words: the picture's PART 6 sentences exactly, the numbers from data ------------------------------------

CHANGE_AT = "change at {clock}"
NEXT_AT = "next at {clock}"
BACK_AT = "back at {clock}"
BACK_ON = "back on {day} at {clock}"
DAY_AT = "{day} at {clock}"
UNTIL = "until {clock}"
AT = "at {clock}"
ONCE = "once"
#: The bounties' names in the game's list: "Raid Bounty: Old Lion's Court" is said "Old Lion's Court".
BOUNTY_LEAD = "Raid Bounty: "
NONE_DONE_TODAY = "None done yet today."
ALL_DONE_TODAY = "All {count} done today."
SOME_DONE_TODAY = "{count} done today: {names}."
SKIRMISH_EVERY = "A new skirmish every 2 hours."
MATCHUP_RESETS = "Your matchup resets on {day} at {clock}."
MATCHUP_EVERY = "A new matchup starts once a week."
WEEKLY_RESET_BRINGS = ("It brings back your Wizard's Vault week, raid rewards, the weekly Black Lion key, the weekly "
                       "achievements and the vendors' weekly limits.")
AGENT_IS_AT = "{agent} is at {place}"
AGENT_AT = "{agent} at {place}"
ON_MAP = " on {map}"
THEY_MOVE = "They move at {move}, and what they sell changes at {sell}."
CRAFTS_ALL = "All {count} made today: "
CRAFTS_NONE = "None made yet today: "
CRAFTS_SOME = "{count} made today: "
CRAFTS_NOT_YET = " Not yet: "
READ_AT = "Read at {clock}."
STRIKES_NONE = "None of the {total} done yet this week."
STRIKES_SOME = "{count} of the {total} done this week."
STRIKES_ALL = "All {total} done this week."
GOODS = "One thing from each of the {count} agents, once a day."
OWN_WORDS = "Written in your own words."
THE_GAME_TICKS_IT = "The game ticks it for you."
TICK_IT_YOURSELF = "☐ tick it yourself"
TICKED_BY_YOU = {"daily": "☑ done today, you said", "weekly": "☑ done this week, you said",
                 "once": "☑ done, you said"}
#: The pin search's notes (section 4; the picture's P2).
NOTE_BOUNTIES = "Today's {count} raid encounters. They change at {clock}."
NOTE_STRIKES = "All {total} strike encounters, once a week. The game ticks them for you."
NOTE_PSNA = "Where the {count} agents stand today. They move at {clock}."
NOTE_SKIRMISH = "Every 2 hours. The next one starts at {clock}."
NOTE_MATCHUP = "Once a week, on {day} at {clock}."
NOTE_CRAFTING = "The {count} crafts you can make once a day. The game ticks them for you."

#: The game's lists these rows read.
BOUNTY_CATEGORY = 475
WEEKLY_STRIKES_ACHIEVEMENT = 9125
SKIRMISH_HOURS = 2


def clock(moment: _dt.datetime) -> str:
    """"20:00": a UTC moment on his own clock."""
    return f"{moment.astimezone():%H:%M}"


def weekday(moment: _dt.datetime) -> str:
    return f"{moment.astimezone():%A}"


def _utc(moment: _dt.datetime) -> _dt.datetime:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    return moment.astimezone(_dt.timezone.utc)


def _parse(stamp: Any) -> _dt.datetime | None:
    if isinstance(stamp, _dt.datetime):
        return _utc(stamp)
    try:
        return _utc(_dt.datetime.fromisoformat(str(stamp or "").replace("Z", "+00:00"))) if stamp else None
    except ValueError:
        return None


def capital(words: str) -> str:
    return words[:1].upper() + words[1:]


def listed(names: Sequence[str]) -> str:
    """"A, B and C"."""
    names = [n for n in names if n]
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


# -- the pieces a row's sentences are drawn from ------------------------------------------------------------------

def text(words: str) -> dict[str, Any]:
    return {"t": words}


def chip(code: str) -> dict[str, Any]:
    return {"w": code}


def icon(item: Any) -> dict[str, Any] | None:
    """An item's icon with its rarity border, drawn before its name (compassIcon)."""
    if item is None or not getattr(item, "icon", ""):
        return None
    return {"i": {"item_id": int(item.id), "icon": str(item.icon), "rarity": str(getattr(item, "rarity", "") or "")}}


def plain(pieces: Iterable[Mapping[str, Any]]) -> str:
    """The pieces as one line of plain words - a chip as its code, an icon as nothing (the phone's reading)."""
    return "".join(str(p.get("t") or p.get("w") or "") for p in pieces)


def _join(pieces: list[dict[str, Any]], words: str) -> None:
    """Words after the pieces, run into the last text piece."""
    if pieces and "t" in pieces[-1]:
        pieces[-1] = text(pieces[-1]["t"] + words)
    else:
        pieces.append(text(words))


def named_items(items: Sequence[Any], lead: str = "") -> list[dict[str, Any]]:
    """"A, B and C" with each item's icon before its name."""
    pieces: list[dict[str, Any]] = [text(lead)] if lead else []
    for n, item in enumerate(items):
        if n:
            _join(pieces, " and " if n == len(items) - 1 else ", ")
        drawn = icon(item)
        if drawn is not None:
            pieces.append(drawn)
        _join(pieces, str(getattr(item, "name", "") or ""))
    return pieces


# -- the game's lists on disk, each read once while its file is unchanged -----------------------------------------

_KEPT: dict[tuple[str, str], tuple[tuple[int, int], Any]] = {}
_KEPT_LOCK = threading.Lock()


def _kept(path: Path, read: Callable[[Path], Any]) -> Any:
    try:
        stat = path.stat()
    except OSError:
        return None
    mark = (stat.st_mtime_ns, stat.st_size)
    key = (str(path), read.__name__)
    with _KEPT_LOCK:
        held = _KEPT.get(key)
    if held is not None and held[0] == mark:
        return held[1]
    try:
        found = read(path)
    except (OSError, ValueError):
        found = None
    with _KEPT_LOCK:
        _KEPT[key] = (mark, found)
    return found


def _rows(path: Path) -> Iterable[dict[str, Any]]:
    from .sources.arenanet import read_rows

    for row in read_rows(path):
        if isinstance(row, dict) and row.get("id") is not None:
            yield row


def _categories(path: Path) -> dict[int, dict[str, Any]]:
    return {int(r["id"]): r for r in _rows(path) if str(r["id"]).isdigit()}


def _achievements(path: Path) -> dict[int, tuple[str, tuple[str, ...], int]]:
    """Every achievement's name, the parts of the few rows the box counts by part, and how many tiers it has (a rift
    map's hunt: block 40, section 5)."""
    found: dict[int, tuple[str, tuple[str, ...], int]] = {}
    for row in _rows(path):
        try:
            ident = int(row["id"])
        except (TypeError, ValueError):
            continue
        parts = tuple(str(b.get("text") or "") for b in row.get("bits") or () if isinstance(b, Mapping)) \
            if ident == WEEKLY_STRIKES_ACHIEVEMENT else ()
        found[ident] = (str(row.get("name") or ""), parts, len(row.get("tiers") or ()))
    return found


def _dailycrafting(path: Path) -> tuple[str, ...]:
    return tuple(str(r["id"]) for r in _rows(path))


def categories(reference_dir: str | Path | None) -> dict[int, dict[str, Any]]:
    if not reference_dir:
        return {}
    return _kept(Path(reference_dir) / "api-achievement-categories" / "achievements-categories.jsonl",
                 _categories) or {}


def achievements(reference_dir: str | Path | None) -> dict[int, tuple[str, tuple[str, ...], int]]:
    if not reference_dir:
        return {}
    return _kept(Path(reference_dir) / "api-achievements" / "achievements.jsonl", _achievements) or {}


def daily_craft_slugs(reference_dir: str | Path | None) -> tuple[str, ...]:
    if not reference_dir:
        return ()
    return _kept(Path(reference_dir) / "api-dailycrafting" / "dailycrafting.jsonl", _dailycrafting) or ()


def today_s_list(category: Mapping[str, Any] | None, now: _dt.datetime) -> tuple[list[int] | None, str]:
    """A daily category's achievements for the game's day of ``now``: its own list on the UTC day it was read, its
    ``tomorrow`` on the day after; ``(None, "30 September")`` on any other day - the day the list on disk is for."""
    from .resets import last_daily_reset

    if not category:
        return None, ""
    read = _parse(category.get("observed_at"))
    if read is None:
        return None, ""
    today = last_daily_reset(now).date()
    for day, field in ((read.date(), "achievements"), (read.date() + _dt.timedelta(days=1), "tomorrow")):
        if today == day and isinstance(category.get(field), list):
            return [int(a["id"]) for a in category[field] if isinstance(a, Mapping) and a.get("id") is not None], ""
    return None, f"{read.day} {read:%B}"


def bounties(reference_dir: str | Path | None, now: _dt.datetime) -> tuple[list[tuple[int, str]] | None, str]:
    """Today's raid bounties, (achievement id, the encounter's name) each; None and the day the list on disk is for
    when it is not today's."""
    ids, other_day = today_s_list(categories(reference_dir).get(BOUNTY_CATEGORY), now)
    if ids is None:
        return None, other_day
    names = achievements(reference_dir)
    said = []
    for ident in ids:
        name = (names.get(ident) or ("", ()))[0]
        said.append((ident, name[len(BOUNTY_LEAD):] if name.startswith(BOUNTY_LEAD) else name or f"#{ident}"))
    return said, ""


# -- the rows ------------------------------------------------------------------------------------------------------

@dataclass
class Seen:
    """What a row is worked out from: the reference on disk, his account and the reset check's judgement of it, the
    items (for names and icons) and the moment."""

    reference_dir: str | Path | None
    account: Any
    judged: Mapping[str, Any] | None
    items: Mapping[int, Any]
    now: _dt.datetime

    def judged_list(self, area: str, track: str) -> Any:
        from .resets import list_judged

        return list_judged(self.judged, self.account, area, track)

    def read_at(self, area: str) -> str:
        """"Read at 01:14.": when this list itself was read (the area's own read, F1.12), or nothing."""
        from .resets import list_read_at

        when = list_read_at(self.account, area)
        return READ_AT.format(clock=clock(when)) if when is not None else ""

    def observed(self, area: str) -> bool:
        return bool(self.account is not None and self.account.area_observed(area))


def _not_read(area_words: str) -> str:
    from .everywhere import NOT_READ_YET

    return NOT_READ_YET.format(what=area_words)


def _row(task: Task, when: str, pieces: list[dict[str, Any]], *, tick: dict[str, Any] | None = None,
         ident: str = "") -> dict[str, Any]:
    said = plain(pieces)
    if tick is not None:
        said = f"{tick['text']} {said}".strip()
    return {"id": ident, "what": task.name, "kind": KIND, "key": task.key, "shape": task.shape, "when": when,
            "pieces": pieces, "said": said, "tick": tick, "where": "", "waypoint": "", "schedule": ""}


def raid_bounties(seen: Seen, ident: str = "") -> dict[str, Any]:
    from .everywhere import BOUNTIES_NOT_ON_RECORD
    from .resets import next_daily_reset

    when = CHANGE_AT.format(clock=clock(next_daily_reset(seen.now)))
    found, other_day = bounties(seen.reference_dir, seen.now)
    if found is None:
        from .everywhere import NOT_ON_DISK

        words = (BOUNTIES_NOT_ON_RECORD.format(day=other_day) if other_day
                 else NOT_ON_DISK.format(what="the raid bounties"))
        return _row(RAID_BOUNTIES, when, [text(words)], ident=ident)
    names = [name for _, name in found]
    sentence = f"{listed(names)}. "
    stale = seen.judged_list("achievements", "daily")
    if not seen.observed("achievements"):
        tick = _not_read("your achievements")
    elif stale is not None and stale.stale:
        tick = stale.sentence()
    else:
        done = [name for ident_, name in found if getattr(seen.account.achievement(ident_), "done", False)]
        tick = (NONE_DONE_TODAY if not done else
                ALL_DONE_TODAY.format(count=number_words(len(found))) if len(done) == len(found) else
                SOME_DONE_TODAY.format(count=capital(number_words(len(done))), names=listed(done)))
    # When the list behind the tick was itself read (block 40, section 6: every ticked row says it).
    read = seen.read_at("achievements")
    return _row(RAID_BOUNTIES, when, [text(f"{sentence}{tick} {read}".rstrip())], ident=ident)


def weekly_strikes(seen: Seen, ident: str = "") -> dict[str, Any]:
    from .everywhere import NOT_ON_DISK
    from .resets import next_weekly_reset

    reset = next_weekly_reset(seen.now)
    when = BACK_ON.format(day=weekday(reset), clock=clock(reset))
    parts = (achievements(seen.reference_dir).get(WEEKLY_STRIKES_ACHIEVEMENT) or ("", ()))[1]
    if not parts:
        return _row(WEEKLY_STRIKES, when, [], ident=ident,
                    tick={"text": NOT_ON_DISK.format(what="the weekly strike missions"), "ok": False,
                          "by_api": True})
    total = len(parts)
    stale = seen.judged_list("achievements", "weekly")
    if not seen.observed("achievements"):
        tick = {"text": _not_read("your achievements"), "ok": False, "by_api": True}
    elif stale is not None and stale.stale:
        tick = {"text": stale.sentence(), "ok": False, "by_api": True}
    else:
        progress = seen.account.achievement(WEEKLY_STRIKES_ACHIEVEMENT)
        count = len([b for b in getattr(progress, "bits", ()) or () if 0 <= int(b) < total])
        if count >= total:
            words = STRIKES_ALL.format(total=total)
        elif count:
            words = STRIKES_SOME.format(count=capital(number_words(count)), total=total)
        else:
            words = STRIKES_NONE.format(total=total)
        tick = {"text": words, "ok": count >= total or bool(getattr(progress, "done", False)), "by_api": True}
    read = seen.read_at("achievements")
    return _row(WEEKLY_STRIKES, when, [text(read)] if read else [], tick=tick, ident=ident)


def psna(seen: Seen, ident: str = "") -> dict[str, Any]:
    from .everywhere import NOT_ON_DISK
    from .graph.pact import wiki_places, wiki_table
    from .resets import next_daily_reset

    table = wiki_table(seen.reference_dir)
    places = wiki_places(seen.reference_dir, seen.now) if table is not None else None
    if table is None or not places:
        return _row(PSNA, "", [text(NOT_ON_DISK.format(what="the Pact Supply Network Agents' places"))], ident=ident)
    move = table.next_move(seen.now)
    pieces: list[dict[str, Any]] = []
    for n, (agent, place) in enumerate(places):
        if n:
            _join(pieces, " and " if n == len(places) - 1 else ", ")
        said = (AGENT_IS_AT if n == 0 else AGENT_AT).format(agent=agent, place=place.name)
        if place.map_name:
            said += ON_MAP.format(map=place.map_name)
        _join(pieces, said)
        if place.chat_link:
            _join(pieces, " ")
            pieces.append(chip(place.chat_link))
    _join(pieces, ". " + THEY_MOVE.format(move=clock(move), sell=clock(next_daily_reset(seen.now))))
    return _row(PSNA, UNTIL.format(clock=clock(move)), pieces, ident=ident)


def agents_count(reference_dir: str | Path | None) -> int:
    from .graph.pact import wiki_table

    table = wiki_table(reference_dir)
    return len(table.agents) if table is not None else 6


def wvw_match(account: Any) -> Mapping[str, Any] | None:
    """His WvW match as the recorder last read it (block 40, section 5: /v2/wvw/matches/overview?world=<his world>),
    or None before any read."""
    match = getattr(account, "wvw_match", None) if account is not None else None
    return match if isinstance(match, Mapping) and _parse(match.get("start_time")) is not None else None


def next_skirmish(match: Mapping[str, Any], now: _dt.datetime) -> _dt.datetime:
    """The next skirmish's start: every 2 hours from the match's own start."""
    start = _parse(match.get("start_time"))
    step = _dt.timedelta(hours=SKIRMISH_HOURS)
    return start + step * (math.floor((_utc(now) - start) / step) + 1)


def next_matchup(match: Mapping[str, Any], now: _dt.datetime) -> _dt.datetime:
    """The next matchup reset: a week from the match's start (and every week after, for a match read long ago)."""
    start = _parse(match.get("start_time"))
    week = _dt.timedelta(days=7)
    return start + week * (math.floor((_utc(now) - start) / week) + 1)


def wvw_skirmish(seen: Seen, ident: str = "") -> dict[str, Any]:
    from .everywhere import NO_TIME, NO_WVW_MATCH

    match = wvw_match(seen.account)
    if match is None:
        return _row(WVW_SKIRMISH, NO_TIME, [text(f"{SKIRMISH_EVERY} {NO_WVW_MATCH}")], ident=ident)
    reset = next_matchup(match, seen.now)
    return _row(WVW_SKIRMISH, NEXT_AT.format(clock=clock(next_skirmish(match, seen.now))),
                [text(f"{SKIRMISH_EVERY} {MATCHUP_RESETS.format(day=weekday(reset), clock=clock(reset))}")],
                ident=ident)


def wvw_matchup(seen: Seen, ident: str = "") -> dict[str, Any]:
    from .everywhere import NO_TIME, NO_WVW_MATCH

    match = wvw_match(seen.account)
    if match is None:
        return _row(WVW_MATCHUP, NO_TIME, [text(f"{MATCHUP_EVERY} {NO_WVW_MATCH}")], ident=ident)
    reset = next_matchup(match, seen.now)
    return _row(WVW_MATCHUP, DAY_AT.format(day=weekday(reset), clock=clock(reset)), [text(MATCHUP_EVERY)],
                ident=ident)


def weekly_reset(seen: Seen, ident: str = "") -> dict[str, Any]:
    from .resets import next_weekly_reset

    reset = next_weekly_reset(seen.now)
    return _row(WEEKLY_RESET, DAY_AT.format(day=weekday(reset), clock=clock(reset)), [text(WEEKLY_RESET_BRINGS)],
                ident=ident)


def the_daily_crafts(seen: Seen) -> list[tuple[str, Any]]:
    """The game's daily crafts (api-dailycrafting), each with its item (names, icons, rarity); the five Compass has
    always known when the list is not on disk."""
    from .account import DAILY_CRAFT_ITEMS

    slugs = [s for s in daily_craft_slugs(seen.reference_dir) if s in DAILY_CRAFT_ITEMS] or list(DAILY_CRAFT_ITEMS)
    found = [(slug, (seen.items or {}).get(int(DAILY_CRAFT_ITEMS[slug]))) for slug in slugs]
    return sorted(found, key=lambda pair: str(getattr(pair[1], "name", "") or pair[0]))


def craft_names(reference_dir: str | Path | None) -> dict[int, str]:
    """The daily crafts' own names from the game's item list on disk, for a row worked out before the items are
    loaded - the reference's daily crafting list holds ids, not names (block 40, section 6: the door asked in its
    first minute said "None made yet today:." with no names).  graph.loaders.items_names_and_rarities, about 0.6 s
    once, kept while the file is unchanged."""
    if not reference_dir:
        return {}
    return _kept(Path(reference_dir) / "api-items" / "items.jsonl", _craft_names) or {}


def _craft_names(path: Path) -> dict[int, str]:
    from .account import DAILY_CRAFT_ITEMS
    from .graph.loaders import items_names_and_rarities

    every = items_names_and_rarities(path.parent.parent)
    return {item_id: every[item_id][0] for item_id in DAILY_CRAFT_ITEMS.values() if every.get(item_id, ("",))[0]}


def craft_name(slug: str, names: Mapping[int, str]) -> str:
    """A daily craft's name: the game's item list's, else its id's words."""
    from .account import DAILY_CRAFT_ITEMS

    return str(names.get(DAILY_CRAFT_ITEMS.get(slug, 0)) or "") or slug.replace("_", " ").title()


class _Named:
    """An item the loaded items do not hold: its name from the game's item list on disk, else its slug's words."""

    def __init__(self, slug: str, names: Mapping[int, str] | None = None) -> None:
        self.id, self.icon, self.rarity = 0, "", ""
        self.name = craft_name(slug, names or {})


def daily_crafting(seen: Seen, ident: str = "") -> dict[str, Any]:
    from .resets import next_daily_reset

    when = BACK_AT.format(clock=clock(next_daily_reset(seen.now)))
    found = the_daily_crafts(seen)
    on_disk = craft_names(seen.reference_dir) if any(item is None for _, item in found) else {}
    crafts = [(slug, item if item is not None else _Named(slug, on_disk)) for slug, item in found]
    every = [item for _, item in crafts]
    read = seen.read_at("dailycrafting")
    if not seen.observed("dailycrafting"):
        pieces = named_items(every)
        _join(pieces, ". " + _not_read("your daily crafting"))
        return _row(DAILY_CRAFTING, when, pieces, ident=ident)
    stale = seen.judged_list("dailycrafting", "daily")
    if stale is not None and stale.stale:
        pieces = named_items(every)
        _join(pieces, f". {stale.sentence()} {read}".rstrip())
        return _row(DAILY_CRAFTING, when, pieces, ident=ident)
    pieces = crafts_pieces(crafts, set(getattr(seen.account, "daily_done", ()) or ()))
    _join(pieces, f". {read}".rstrip())
    return _row(DAILY_CRAFTING, when, pieces, ident=ident)


def crafts_pieces(crafts: Sequence[tuple[str, Any]], made: Iterable[str]) -> list[dict[str, Any]]:
    """"All five made today: A, B, C, D and E" - the made and the not yet, each with its icon: the box's Daily
    crafting row and the phone's answer say this one sentence (block 40, section 6)."""
    made = set(made)
    done = [item for slug, item in crafts if slug in made]
    left = [item for slug, item in crafts if slug not in made]
    if not left:
        return named_items(done, CRAFTS_ALL.format(count=number_words(len(done))))
    if not done:
        return named_items(left, CRAFTS_NONE)
    pieces = named_items(done, CRAFTS_SOME.format(count=capital(number_words(len(done)))))
    _join(pieces, "." + CRAFTS_NOT_YET)
    return pieces + named_items(left)


def read_at_words(moment: Any) -> str:
    """"Read at 19:51.": when a list was itself read (an ISO stamp or a moment), on his clock; "" when not known."""
    when = _parse(moment)
    return READ_AT.format(clock=clock(when)) if when is not None else ""


ROWS: dict[str, Callable[[Seen, str], dict[str, Any]]] = {
    RAID_BOUNTIES.key: raid_bounties, WEEKLY_STRIKES.key: weekly_strikes, PSNA.key: psna,
    WVW_SKIRMISH.key: wvw_skirmish, WVW_MATCHUP.key: wvw_matchup, WEEKLY_RESET.key: weekly_reset,
    DAILY_CRAFTING.key: daily_crafting,
}


def pinned_row(key: str, seen: Seen, ident: str = "") -> dict[str, Any] | None:
    """The row of a pinned task, or None for a key that is not one."""
    made = ROWS.get(str(key or ""))
    return made(seen, ident) if made is not None else None


# -- the pin search's options (section 4; the picture's P2, label | note exactly) -----------------------------------

#: The weekly reset's note - the picture has no search state for it; its row is P1's row 3.
NOTE_WEEKLY_RESET = "Once a week, on {day} at {clock}."


def _counted(template: str, count: int | None, **words: str) -> str:
    """A note with its count in words ("Today's four raid encounters."), or without one where none is on record."""
    said = template.format(count=number_words(count) if count else "", total=count or "", **words)
    return re.sub(r"\s{2,}", " ", said)


def search_note(task: Task, seen: Seen) -> str:
    """What the pin search says under a task's name."""
    from .everywhere import NO_WVW_MATCH
    from .resets import next_daily_reset, next_weekly_reset

    if task is RAID_BOUNTIES:
        found, _ = bounties(seen.reference_dir, seen.now)
        listed_today = (categories(seen.reference_dir).get(BOUNTY_CATEGORY) or {}).get("achievements") or ()
        return _counted(NOTE_BOUNTIES, len(found) if found else len(listed_today) or None,
                        clock=clock(next_daily_reset(seen.now)))
    if task is WEEKLY_STRIKES:
        parts = (achievements(seen.reference_dir).get(WEEKLY_STRIKES_ACHIEVEMENT) or ("", ()))[1]
        return _counted(NOTE_STRIKES, len(parts) or None)
    if task is PSNA:
        from .graph.pact import wiki_table

        table = wiki_table(seen.reference_dir)
        moves = table.next_move(seen.now) if table is not None else None
        said = _counted(NOTE_PSNA, len(table.agents) if table is not None else None, clock=clock(moves) if moves else "")
        return said if moves else said.split(" They move")[0]
    if task in (WVW_SKIRMISH, WVW_MATCHUP):
        match = wvw_match(seen.account)
        if match is None:
            return f"Every 2 hours. {NO_WVW_MATCH}" if task is WVW_SKIRMISH else NO_WVW_MATCH
        if task is WVW_SKIRMISH:
            return NOTE_SKIRMISH.format(clock=clock(next_skirmish(match, seen.now)))
        reset = next_matchup(match, seen.now)
        return NOTE_MATCHUP.format(day=weekday(reset), clock=clock(reset))
    if task is WEEKLY_RESET:
        reset = next_weekly_reset(seen.now)
        return NOTE_WEEKLY_RESET.format(day=weekday(reset), clock=clock(reset))
    if task is DAILY_CRAFTING:
        return _counted(NOTE_CRAFTING, len(the_daily_crafts(seen)) or None)
    return ""


def offered(seen: Seen) -> list[dict[str, Any]]:
    """Every task the pin search offers - its name, its note, what it answers to - in the picture's order."""
    return [{"what": task.name, "kind": KIND, "key": task.key, "note": search_note(task, seen),
             "answers_to": [task.name, *task.also]} for task in OFFERED]


# -- his own rows: what he listed, ticked by him or by the game ---------------------------------------------------

def back_when(cadence: str, now: _dt.datetime, at: str = "") -> str:
    """When a listed thing comes round again: "back at 20:00", "back on Monday at 03:30", "once" - or the time he
    gave it ("at 14:00")."""
    from .resets import next_daily_reset, next_weekly_reset

    if at:
        return AT.format(clock=at)
    if cadence == "weekly":
        reset = next_weekly_reset(now)
        return BACK_ON.format(day=weekday(reset), clock=clock(reset))
    if cadence == "once":
        return ONCE
    return BACK_AT.format(clock=clock(next_daily_reset(now)))


def his_tick(cadence: str, ticked: bool) -> str:
    return TICKED_BY_YOU.get(cadence, TICKED_BY_YOU["daily"]) if ticked else TICK_IT_YOURSELF


# -- an item named in his own words gets its icon ------------------------------------------------------------------

_NAMES_KEPT: dict[str, tuple[Any, dict[str, Any]]] = {}
_NAMES_LOCK = threading.Lock()
#: The longest item name looked for, in words; and the shortest, in letters (a word like "Egg" is left as it is).
LONGEST_NAME_WORDS, SHORTEST_NAME = 8, 4
_WORD = re.compile(r"\S+")
_TRAILING = ".,;:!?)"


def _names_of(items: Mapping[int, Any]) -> dict[str, list[Any]]:
    """Every item with a picture by its name, the items of one name in the game's id order."""
    with _NAMES_LOCK:
        held = _NAMES_KEPT.get("items")
        if held is not None and held[0] is items:
            return held[1]
    table: dict[str, list[Any]] = {}
    for ident in sorted(items):
        item = items[ident]
        name = str(getattr(item, "name", "") or "").strip()
        if len(name) >= SHORTEST_NAME and getattr(item, "icon", ""):
            table.setdefault(name.casefold(), []).append(item)
    with _NAMES_LOCK:
        _NAMES_KEPT["items"] = (items, table)
    return table


def in_his_words(words: str, items: Mapping[int, Any] | None,
                 held: Callable[[int], int] | None = None) -> list[dict[str, Any]]:
    """His own words as pieces, an item he names drawn with its icon before it ("Kill 25 for [icon] Karmic
    Retribution"): the longest run of his words that is an item's whole name.  Of the items of that name (thirteen
    are called Karmic Retribution) the one he holds most of (``held``: an item id's count in his holdings), else the
    first by the game's id."""
    if not items or not words:
        return [text(words)]
    names = _names_of(items)

    def the_one(found: list[Any]) -> Any:
        counts = [(int(held(int(i.id)) or 0) if held is not None else 0, -int(i.id), n) for n, i in enumerate(found)]
        return found[max(counts)[2]]

    found = list(_WORD.finditer(words))
    pieces: list[dict[str, Any]] = []
    done_to, n = 0, 0
    while n < len(found):
        hit = None
        for m in range(min(len(found), n + LONGEST_NAME_WORDS), n, -1):
            start, end = found[n].start(), found[m - 1].end()
            while end > start and words[end - 1] in _TRAILING:
                end -= 1
            named = names.get(words[start:end].casefold())
            if named:
                hit = (start, end, the_one(named), m)
                break
        if hit is None:
            n += 1
            continue
        start, end, item, n = hit
        if start > done_to:
            pieces.append(text(words[done_to:start]))
        pieces.append(icon(item))
        pieces.append(text(words[start:end]))
        done_to = end
    if done_to < len(words):
        pieces.append(text(words[done_to:]))
    return [p for p in pieces if p is not None]


__all__ = ["Task", "KIND", "PREFIX", "CLOCK", "TICK", "OFFERED", "BY_KEY", "ROWS", "Seen", "pinned_row",
           "RAID_BOUNTIES", "WEEKLY_STRIKES", "PSNA", "PSNA_GOODS", "WVW_SKIRMISH", "WVW_MATCHUP", "WEEKLY_RESET",
           "DAILY_CRAFTING", "bounties", "today_s_list", "categories", "achievements", "daily_craft_slugs",
           "wvw_match", "next_skirmish", "next_matchup", "back_when", "his_tick", "in_his_words", "plain", "clock",
           "agents_count", "the_daily_crafts", "TICK_IT_YOURSELF", "TICKED_BY_YOU", "OWN_WORDS",
           "THE_GAME_TICKS_IT", "GOODS", "search_note", "offered", "NOTE_WEEKLY_RESET", "crafts_pieces",
           "read_at_words", "READ_AT", "craft_names", "craft_name"]
