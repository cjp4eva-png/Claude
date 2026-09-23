"""The timed things on one map, and the WvW objectives when it is one of theirs.

Timed here is the Estreya schedule read through its own clock - the offset, the
repeat and the duration are the only three numbers there are, and nothing here
keeps a clock of its own.  The words are the owner's, decided 13 September: the
game's clock, how often it comes round, where it starts, and **no durations**.
Nothing sounds.

WvW is the only live thing on the map.  The objectives themselves never move,
so they are fetched once and kept; who holds one and when it last flipped comes
from the match feed, read once a minute **while a WvW map is shown and never
otherwise**.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
from pathlib import Path
from typing import Any, Iterable, Mapping

from ..sources.estreya import how_often, load_events, next_window, where_words

#: The maps a WvW match is played on: the borderlands and the Eternal
#: Battlegrounds.  A map that is not one of these never asks the match feed.
WVW_MAPS: dict[int, str] = {38: "Eternal Battlegrounds", 95: "Green Borderlands",
                            96: "Blue Borderlands", 1099: "Red Borderlands"}

#: Where the objectives are kept once they have been fetched.  They are
#: reference data: a keep does not move.
OBJECTIVES_FILE = "wvw-objectives.json"

#: How often the match feed is read while a WvW map is on the screen.
EVERY_SECONDS = 60.0


def timed_on(reference_dir: str | Path, found: Any, now: _dt.datetime) -> list[dict[str, Any]]:
    """Every scheduled thing that starts on this map, soonest first.

    Two ways to belong to a map, and the schedule carries both: its own
    ``mapIds``, and the waypoint it starts at - which is one of this map's
    waypoints.  The second is the one the block names; the first is better where
    it is there, and both are said.
    """
    if found is None:
        return []
    codes = {p.chat_link: p.name for p in found.places if p.kind == "waypoint" and p.chat_link}
    rows: list[dict[str, Any]] = []
    for name, event in load_events(reference_dir).items():
        where, code = where_words(event)
        by_map = int(found.id) in {int(i) for i in (event.get("mapIds") or ())
                                   if str(i).lstrip("-").isdigit()}
        if not by_map and code not in codes:
            continue
        window = next_window(event, now)
        if window is None:
            continue
        often = how_often(event)
        at = f"next at {window[0].astimezone():%H:%M}"
        waypoint = codes.get(code, "")
        parts = [name, at] + ([often] if often else [])
        if waypoint:
            parts.append(waypoint)
        rows.append({
            "name": name, "when": " · ".join([at] + ([often] if often else [])),
            "at": window[0].isoformat(), "until": window[1].isoformat(), "often": often,
            "where": waypoint or where, "chat_link": code,
            "because": "the schedule names this map" if by_map else "it starts at a waypoint here",
            "line": " · ".join(parts) + (f" {code}" if code else ""),
        })
    rows.sort(key=lambda r: (r["at"], r["name"]))
    return rows


def is_wvw(map_id: Any) -> bool:
    try:
        return int(map_id) in WVW_MAPS
    except (TypeError, ValueError):
        return False


class WvwFeed:
    """The match, read once a minute while a WvW map is shown and never otherwise.

    The objectives are fetched once and kept - a keep does not move - and the
    match itself is the only thing asked again.
    """

    def __init__(self, settings: Any, *, http: Any = None, clock: Any = None,
                 logger: Any = None) -> None:
        self.settings = settings
        from ..viewer import cache_root

        self.root = cache_root(settings, "wvw")
        self._http = http
        self.clock = clock
        self.log = logger
        self._lock = threading.Lock()
        self._objectives: dict[str, dict[str, Any]] | None = None
        self._match: dict[str, Any] | None = None
        self._read_at: float = 0.0
        self.reads = 0

    # -- the objectives, once ------------------------------------------------

    def _path(self) -> Path:
        return self.root / OBJECTIVES_FILE

    def objectives(self) -> dict[str, dict[str, Any]]:
        if self._objectives is not None:
            return self._objectives
        kept = self._path()
        if kept.is_file():
            try:
                self._objectives = json.loads(kept.read_text(encoding="utf-8"))
                return self._objectives
            except (OSError, ValueError):
                pass
        rows = self._get("https://api.guildwars2.com/v2/wvw/objectives?ids=all") or []
        found = {str(r.get("id")): r for r in rows if isinstance(r, Mapping) and r.get("id")}
        if found:
            try:
                self.root.mkdir(parents=True, exist_ok=True)
                kept.write_text(json.dumps(found, indent=1), encoding="utf-8")
            except OSError as exc:
                self._say("could not keep the WvW objectives: %s", exc)
        self._objectives = found
        return found

    # -- the match, once a minute -------------------------------------------

    def match(self, world: int | None) -> dict[str, Any] | None:
        if not world:
            return None
        nowish = self.clock.monotonic() if self.clock is not None else _monotonic()
        with self._lock:
            fresh = self._match is not None and (nowish - self._read_at) < EVERY_SECONDS
        if fresh:
            return self._match
        found = self._get(f"https://api.guildwars2.com/v2/wvw/matches?world={int(world)}")
        if isinstance(found, list):
            found = found[0] if found else None
        with self._lock:
            if found is not None:
                self._match = found
            self._read_at = nowish
            self.reads += 1
        return self._match

    # -- the card ------------------------------------------------------------

    def rows_for(self, found: Any, world: int | None, now: _dt.datetime) -> list[dict[str, Any]] | None:
        """The objectives on this map with their owner and last flip, or None.

        None means "not a WvW map", which is a different thing from "a WvW map
        with nothing on it".
        """
        if found is None or not is_wvw(found.id):
            return None
        match = self.match(world)
        held = {}
        for entry in ((match or {}).get("maps") or []):
            for objective in entry.get("objectives") or []:
                held[str(objective.get("id"))] = objective
        rows = []
        for key, objective in self.objectives().items():
            if int(objective.get("map_id") or 0) != int(found.id):
                continue
            mine = held.get(key) or {}
            owner = str(mine.get("owner") or "").lower()
            since = _since_words(mine.get("last_flipped"), now)
            kind = str(objective.get("type") or "")
            at = objective.get("coord") or objective.get("label_coord") or []
            rows.append({
                "id": key, "name": str(objective.get("name") or "").strip(), "kind": kind,
                "owner": owner, "since": since, "marker": str(objective.get("marker") or ""),
                "x": float(at[0]) if len(at) > 0 else None,
                "y": float(at[1]) if len(at) > 1 else None,
                "line": " · ".join(p for p in (str(objective.get("name") or "").strip(), kind,
                                               f"{owner} since {since}" if owner and since
                                               else owner or "") if p),
            })
        rows.sort(key=lambda r: (r["kind"], r["name"]))
        return rows

    # -- plumbing ------------------------------------------------------------

    def _get(self, url: str) -> Any:
        try:
            return self.http().get_json(url)
        except Exception as exc:                 # noqa: BLE001 - a card is never a crash
            self._say("could not read %s: %s", url, exc)
            return None

    def http(self) -> Any:
        if self._http is None:
            from ..http import HttpClient

            self._http = HttpClient.from_settings(self.settings)
        return self._http

    def _say(self, message: str, *args: Any) -> None:
        if self.log is not None:
            self.log.info(message, *args)


def _monotonic() -> float:
    import time

    return time.monotonic()


def _since_words(stamp: Any, now: _dt.datetime) -> str:
    """"14:02" - when an objective last changed hands, in his own clock."""
    text = str(stamp or "").strip().replace("Z", "+00:00")
    if not text:
        return ""
    try:
        at = _dt.datetime.fromisoformat(text)
    except ValueError:
        return ""
    if at.tzinfo is None:
        at = at.replace(tzinfo=_dt.timezone.utc)
    return f"{at.astimezone():%H:%M}"


__all__ = ["timed_on", "is_wvw", "WvwFeed", "WVW_MAPS", "OBJECTIVES_FILE", "EVERY_SECONDS"]
