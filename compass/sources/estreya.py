"""The Estreya meta-event schedule: offsets, repeats, durations, waypoints,
and the ``apiCode`` that links an event to the account's daily map chests
(spec §3.3).

Downloaded weekly from files.estreya.de; the copy on the NAS serves as the
first-load fallback.  The file may contain ``//`` comments in some versions,
so it is parsed with the comment-tolerant reader.  ``version`` inside the
file is the upstream version recorded in the manifest.
"""

from __future__ import annotations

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
        if not name or name in found:
            continue
        found[name] = {**event, "category": str(category.get("name") or "")}
    return found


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


__all__ = ["EstreyaEventsSource", "walk_events"]
