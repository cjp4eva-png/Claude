"""The Estreya meta-event schedule: offsets, repeats, durations, waypoints,
and the ``apiCode`` that links an event to the account's daily map chests
(spec §3.3).

Downloaded weekly from files.estreya.de; the copy on the NAS serves as the
first-load fallback.  The file may contain ``//`` comments in some versions,
so it is parsed with the comment-tolerant reader.  ``version`` inside the
file is the upstream version recorded in the manifest.
"""

from __future__ import annotations

import datetime as _dt
import math
from pathlib import Path
from typing import Any, Iterator, Mapping

from .. import jsonc
from ..pipeline import Validation
from .web import HttpFileSource


def walk_events(data: Mapping[str, Any]) -> Iterator[tuple[Mapping[str, Any], Mapping[str, Any]]]:
    for category in data.get("eventCategories", []) or []:
        if not isinstance(category, Mapping):
            continue
        for event in category.get("events", []) or []:
            if isinstance(event, Mapping):
                yield category, event


#: Compass's own additions to the schedule (block 40, section 4): the eleven timers of the facts' PART 2 the schedule
#: file lacks, in its own entry shape, shipped with the program beside the other curated files and read by this same
#: loader - the game's fixed clocks, written once; nothing refreshes them.
ADDITIONS = Path(__file__).resolve().parent.parent / "curated" / "schedule-additions.json"
#: The first, second and third of one name in one place (Preparations on Dragon's End: three windows every 2 hours).
_ORDINALS = ("First", "Second", "Third", "Fourth", "Fifth", "Sixth")


def additions(path: str | Path | None = None) -> list[tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """The additions file's (category, entry) pairs; none when it does not read."""
    try:
        data = jsonc.load_path(Path(path) if path is not None else ADDITIONS)
    except Exception:  # noqa: BLE001 - no additions is the schedule alone
        return []
    return list(walk_events(data))


def load_events(reference_dir: str | Path) -> dict[str, dict[str, Any]]:
    """Every event in the schedule, by name, with the category it belongs to.

    For whoever needs to know when a thing next happens: the Command Center's
    appointments, and the search he pins one from.  Empty when the schedule is
    not loaded, which reads as "nothing is on at a set time" rather than as an
    error - the schedule is a convenience, not the account.

    Compass's own additions are read after the schedule's entries (``ADDITIONS``).  Two entries of one name that
    are not one thing at its set times are kept apart, each under its own name - the file's two Preparations windows
    on Dragon's End are "First Preparations on Dragon's End" and "Second Preparations on Dragon's End", Dragon
    Bash's Snowden Drifts and the Fractal Incursion there "Dragon Bash in Snowden Drifts" and "Fractal Incursions in
    Snowden Drifts" - where the second used to be dropped (block 40, section 4; the facts' F2.7: four entries were
    lost).  Each such entry keeps the name it had as ``was``, so a pin made by the old name still finds it.
    """
    path = Path(reference_dir) / "estreya" / "events.json"
    if not path.is_file():
        return {}
    try:
        data = jsonc.load_path(path)
    except Exception:  # noqa: BLE001 - a schedule that will not parse is no schedule
        return {}
    found: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    apart: dict[str, list[dict[str, Any]]] = {}
    for category, event in list(walk_events(data)) + additions():
        name = str(event.get("name") or "").strip()
        if not name:
            continue
        said = str(category.get("name") or "")
        kept = found.get(name)
        if kept is None and name not in apart:
            found[name] = {**event, "category": said}
            order.append(name)
            if _once_a_day(event):
                found[name]["offsets"] = [str(event.get("offset") or "")]
            continue
        # A thing that comes once a day at set times is listed once per time:
        # Tequatl at 00:00, 03:00, 07:00, 11:30, 16:00 and 19:00, each with no
        # repeat.  Only the first used to be kept, and no time was worked out
        # from it, so a pin of Tequatl said "no time on record" (block 12,
        # section 5b).  Every time is kept, on the one entry.
        if kept is not None and _once_a_day(event) and "offsets" in kept and kept.get("category") == said:
            kept["offsets"].append(str(event.get("offset") or ""))
            continue
        group = apart.setdefault(name, [found.pop(name)] if kept is not None else [])
        group.append({**event, "category": said})
    named: dict[str, dict[str, Any]] = {}
    for name in order:
        if name not in apart:
            named[name] = found[name]
            continue
        for new_name, entry in _kept_apart(name, apart[name]):
            named[new_name] = {**entry, "was": name}
    return named


def _kept_apart(name: str, group: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Each entry of one name its own name: by category across places ("Dragon Bash in Snowden Drifts"), by order
    in one place ("First Preparations on Dragon's End")."""
    if len({str(e.get("category") or "") for e in group}) == len(group):
        return [(f"{e.get('category')} in {name}", e) for e in group]
    return [(f"{_ORDINALS[n] if n < len(_ORDINALS) else n + 1} {name} on {e.get('location') or e.get('category')}", e)
            for n, e in enumerate(group)]


def renamed(events: Mapping[str, Mapping[str, Any]], old: str) -> tuple[str, Mapping[str, Any]] | None:
    """The entry a name used to stand for before it was kept apart (block 40, section 4) - the first of them - so a
    pin made by the old name still finds its time."""
    for name, event in events.items():
        if event.get("was") == old:
            return name, event
    return None


def _once_a_day(event: Mapping[str, Any]) -> bool:
    """An entry with a start and a length and no repeat: it comes once a day at
    its offset from the daily reset, as the schedule's own table reads it."""
    return (minutes_of(event.get("repeat")) <= 0 and bool(str(event.get("offset") or "").strip())
            and int(str(event.get("duration") or 0) or 0) > 0)


# ------------------------------------------------- the schedule's own clock --
#
# The offset, the repeat and the duration are the only three numbers there are,
# and every time anybody shows - the Command Center's appointments, a plan line
# that waits for a meta - is worked out from them here.  Nothing keeps a clock
# of its own.


def minutes_of(text: str) -> int:
    """The schedule's own clock: "02:00" is two hours, "01.00:00" is a day."""
    said = str(text or "").strip()
    if not said:
        return 0
    days, _, rest = said.partition(".")
    if not rest:
        days, rest = "0", said
    parts = [int(p) for p in rest.split(":") if p.isdigit()]
    hours = parts[0] if parts else 0
    minutes = parts[1] if len(parts) > 1 else 0
    return int(days) * 1440 + hours * 60 + minutes


def next_window(event: Mapping[str, Any], now: _dt.datetime) -> tuple[_dt.datetime, _dt.datetime] | None:
    """When this event next starts and ends.

    The schedule gives an offset from the daily reset, how often it repeats and
    how long it runs; everything here is worked out from those three and never
    from a clock of our own.
    """
    repeat = minutes_of(event.get("repeat"))
    duration = int(str(event.get("duration") or 0) or 0)
    midnight = now.astimezone(_dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    if repeat <= 0 and duration > 0 and event.get("offsets"):
        # Once a day at each of its set times: the next one that has not ended.
        length = _dt.timedelta(minutes=duration)
        starts = sorted(midnight + _dt.timedelta(days=day, minutes=minutes_of(offset))
                        for day in (-1, 0, 1) for offset in event["offsets"])
        start = next((s for s in starts if s + length > now), None)
        return None if start is None else (start, start + length)
    if repeat <= 0 or duration <= 0:
        return None
    length, step = _dt.timedelta(minutes=duration), _dt.timedelta(minutes=repeat)
    anchor = _anchor(event)
    if anchor is not None:
        # Counted from its own first day (block 40, section 4; the facts' F2.8): a 7-hour invasion cycle and the
        # 7-day key are right on any day, not only on Mondays.
        start = anchor + step * (math.floor((now - anchor - length) / step) + 1)
        return start, start + length
    start = midnight + _dt.timedelta(minutes=minutes_of(event.get("offset")))
    while start - step + length > now:
        start -= step                     # a run that began before the reset and is still on (block 40, section 4)
    while start + length <= now:
        start += step
    return start, start + length


def _anchor(event: Mapping[str, Any]) -> _dt.datetime | None:
    """The first start of an entry the schedule counts from a day of its own (``startingDate``: the Awakened
    invasions every 7 hours from 20 February 2023, the weekly key from 9 May 2022) - that day's 00:00 UTC plus the
    offset - or None.  ``startingDate`` was read nowhere before block 40 (section 4)."""
    said = str(event.get("startingDate") or "").strip()
    if not said:
        return None
    try:
        day = _dt.date.fromisoformat(said[:10])
    except ValueError:
        return None
    return (_dt.datetime(day.year, day.month, day.day, tzinfo=_dt.timezone.utc)
            + _dt.timedelta(minutes=minutes_of(event.get("offset"))))


#: The pin search's note for a timed thing (block 40, section 4; the picture's P2: "Dusk in Castora | Next at
#: 01:35."): the start of its run that is on, or of its next one; a day or more away, the day too.
NEXT_AT = "Next at {clock}."
NEXT_ON = "Next on {day} at {clock}."
#: A thing whose run is on as the pin search is asked (block 41, section 1d).
ON_NOW = "On now."


def next_said(event: Mapping[str, Any], now: _dt.datetime) -> tuple[_dt.datetime | None, str]:
    """(the start the note names, the note): "Next at 01:35.", "Next on Monday at 03:30." - a thing that is always
    on (the weekly key: a week long, every week) named by its next start; (None, "") where the schedule puts no
    clock on it.

    While a run is on - from its start to its start plus the schedule's duration - "On now.", and the start that
    run's: the very clock the Appointments box and the overlay's "Next" count from (``compass.overlay.run_or_next``;
    block 41, section 1d - the block-40 check's Finding 15: the search said "Night in Castora | Next at 23:40." at
    23:53, during the run, while the box said "on now")."""
    window = next_window(event, now)
    if window is None:
        return None, ""
    start = window[0]
    repeat = minutes_of(event.get("repeat"))
    always_on = repeat > 0 and int(str(event.get("duration") or 0) or 0) >= repeat
    if not always_on:
        from ..overlay import run_or_next

        clock = run_or_next(event, now)
        if clock is not None and clock[1]:
            return clock[0], ON_NOW
    if (always_on and start <= now) or (repeat > 0 and start <= now - _dt.timedelta(days=1)):
        start += _dt.timedelta(minutes=repeat)
    local = start.astimezone()
    if start - now < _dt.timedelta(days=1):
        return start, NEXT_AT.format(clock=f"{local:%H:%M}")
    return start, NEXT_ON.format(day=f"{local:%A}", clock=f"{local:%H:%M}")


def how_often(event: Mapping[str, Any]) -> str:
    """"every 2 hours", "every 30 minutes", "once a day" - how often it comes round.

    Not how long it lasts.  The owner cut durations from every event line and
    every appointment row on 2026-09-13: what he needs is when to be there.
    """
    repeat = minutes_of(event.get("repeat"))
    if repeat <= 0:
        times = len(event.get("offsets") or ())
        if times <= 0:
            return ""
        return "once a day" if times == 1 else f"{times} times a day"
    if repeat % 1440 == 0:
        days = repeat // 1440
        return "once a day" if days == 1 else f"every {days} days"
    if repeat % 60 == 0:
        hours = repeat // 60
        return "every hour" if hours == 1 else f"every {hours} hours"
    return f"every {repeat} minutes"


def when_words(event: Mapping[str, Any], now: _dt.datetime) -> str:
    """"next at 22:30, every 2 hours", in his own clock and with no duration."""
    window = next_window(event, now)
    if window is None:
        return NO_TIME
    said = f"next at {window[0].astimezone():%H:%M}"
    often = how_often(event)
    return f"{said}, {often}" if often else said


#: An event the schedule carries with no repeat or no length: it says so rather
#: than showing a time nobody worked out.  The words live in the one lookup
#: (block 14, section 6b).
from ..everywhere import NO_TIME  # noqa: E402


def where_words(event: Mapping[str, Any]) -> tuple[str, str]:
    """Where to go, and the chat code for it, as the schedule records them."""
    return str(event.get("location") or "").strip(), str(event.get("waypoint") or "").strip()


class EstreyaEventsSource(HttpFileSource):
    name = "estreya"
    confidence = "curated"
    description = "meta event schedule with waypoints and map-chest codes (Estreya event table)"
    live_filename = "events.json"
    default_url = "https://files.estreya.de/blish-hud/event-table/v1/events.json"
    patterns = ("gw2-event-schedule-CURRENT*.json", "gw2-event-schedule*.json", "events.json")
    default_cadence_days = 7
    default_auto_adopt = True

    floors: dict[str, int] = {"categories": 20, "events": 60}

    def version_of(self, path: Path) -> str | None:
        try:
            version = jsonc.load_path(path).get("version")
        except Exception:  # noqa: BLE001 - validate() will report the real problem
            version = None
        return str(version) if version else None

    def validate(self, path: Path) -> Validation:
        result = Validation()
        data = jsonc.load_path(path)
        if not isinstance(data, Mapping) or not isinstance(data.get("eventCategories"), list):
            result.problems.append("expected a top-level object with an 'eventCategories' list")
            return result
        events = list(walk_events(data))
        result.version = str(data.get("version")) if data.get("version") else None
        result.counts = {
            "categories": len(data["eventCategories"]),
            "events": len(events),
            "with_waypoint": sum(1 for _, e in events if e.get("waypoint")),
            "with_api_code": sum(1 for _, e in events if e.get("apiCode")),
        }
        for key, floor in self.floors.items():
            if result.counts.get(key, 0) < floor:
                result.problems.append(f"{key}: only {result.counts.get(key, 0)}; at least {floor} expected")
        return result

    def diff(self, old: Path, new: Path) -> list[str]:
        def keys(path: Path) -> dict[str, str]:
            return {
                f"{c.get('key')}/{e.get('key')}": str(e.get("name"))
                for c, e in walk_events(jsonc.load_path(path))
            }

        before, after = keys(old), keys(new)
        lines = []
        added = sorted(set(after) - set(before))
        removed = sorted(set(before) - set(after))
        if added:
            lines.append(f"events added: {len(added)} (e.g. {', '.join(after[k] for k in added[:5])})")
        if removed:
            lines.append(f"events removed: {len(removed)} (e.g. {', '.join(before[k] for k in removed[:5])})")
        old_v = jsonc.load_path(old).get("version")
        new_v = jsonc.load_path(new).get("version")
        if old_v != new_v:
            lines.append(f"version: {old_v} -> {new_v}")
        return lines


__all__ = ["EstreyaEventsSource", "walk_events", "load_events", "minutes_of",
           "next_window", "how_often", "when_words", "where_words", "NO_TIME", "additions", "renamed", "next_said",
           "NEXT_AT", "NEXT_ON", "ON_NOW", "ADDITIONS"]
