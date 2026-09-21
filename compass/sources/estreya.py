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


def load_events(reference_dir: str | Path) -> dict[str, dict[str, Any]]:
    """Every event in the schedule, by name, with the category it belongs to.

    For whoever needs to know when a thing next happens: the Command Center's
    appointments, and the search he pins one from.  Empty when the schedule is
    not loaded, which reads as "nothing is on at a set time" rather than as an
    error - the schedule is a convenience, not the account.
    """
    path = Path(reference_dir) / "estreya" / "events.json"
    if not path.is_file():
        return {}
    try:
        data = jsonc.load_path(path)
    except Exception:  # noqa: BLE001 - a schedule that will not parse is no schedule
        return {}
    found: dict[str, dict[str, Any]] = {}
    for category, event in walk_events(data):
        name = str(event.get("name") or "").strip()
        if not name:
            continue
        kept = found.get(name)
        if kept is None:
            found[name] = {**event, "category": str(category.get("name") or "")}
            if _once_a_day(event):
                found[name]["offsets"] = [str(event.get("offset") or "")]
            continue
        # A thing that comes once a day at set times is listed once per time:
        # Tequatl at 00:00, 03:00, 07:00, 11:30, 16:00 and 19:00, each with no
        # repeat.  Only the first used to be kept, and no time was worked out
        # from it, so a pin of Tequatl said "no time on record" (block 12,
        # section 5b).  Every time is kept, on the one entry.
        if (_once_a_day(event) and "offsets" in kept
                and kept.get("category") == str(category.get("name") or "")):
            kept["offsets"].append(str(event.get("offset") or ""))
    return found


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
    start = midnight + _dt.timedelta(minutes=minutes_of(event.get("offset")))
    while start + _dt.timedelta(minutes=duration) <= now:
        start += _dt.timedelta(minutes=repeat)
    return start, start + _dt.timedelta(minutes=duration)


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
           "next_window", "how_often", "when_words", "where_words", "NO_TIME"]
