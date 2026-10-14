"""The in-game overlay's feed (overlay 1, section 1; THE list item 186).

The Compass overlay - ``compass_overlay.dll``, a Nexus add-on in its own repository
(``C:\\Projects\\Compass-overlay``) - draws one small window and a needle inside his game.  It
draws only what this window hands it, and it asks once a second, on 127.0.0.1 and nowhere else.
Two things here make that possible:

* THE PORT NOTE.  The window serves its screens on a port chosen at its start (the block-35 live
  check found it only with netstat).  It now writes ``state/window/window.json`` -
  ``{"pid", "port", "started_at", "machine"}``, the shape the Compass Recorder's own program.json
  has - the moment it serves, beside its other window files, and removes it when it closes.  The
  add-on reads the port there.  The port is chosen once per start, so "every port change" is every
  start; a note another window wrote is never removed by this one (``remove_note`` checks the pid).
  Since overlay 1b the same note is also written in the add-on's own folder,
  ``Documents\\Guild Wars 2\\addons\\compass-overlay\\compass-window.json``, and that is the one the
  add-on reads: it never opens Compass's settings file to find the state folder.  Since block 38 only
  where the game's own ``Documents\\Guild Wars 2`` folder is already there: a PC without the game
  (DEDICATED-PC) gets one line in the window's log and no folder.

* THE FEED.  ``GET /api/overlay`` answers from what this window already holds, kept once a second
  by a thread of its own (:class:`Feed`) and never worked out on the request: the request only
  hands over the kept answer, with the seconds to the appointment counted from its start at that
  moment.  What is kept:

  - ``character``: the name the game's own block says he is on - this window's newest reading of
    the game, the one the position sender takes each second; null where the game does not run here;
  - ``run``: that character's row of the Diminishing returns tab, in the tab's own words
    (``compass.screens.returns.table``): "Last 25 kills: 19 {KR}, 76% of full" and
    "175 kills · 159 {KR}", or ``none`` with the tab's own words when the character has no run;
  - ``appointment``: the Command Center's Appointments box's own first row (block 38, section 4) - the
    appointment a plan of his needs, by the box's own join (overlay 1b), and while it runs that run,
    kept until it ends ("seconds_to_start" 0: the add-on draws "now"); then his pinned appointment
    when no plan needs one; and only when none of the box's rows has a clock, the next timed event or
    boss of the schedule after the clock - with the Command Center's words for it ("next at 14:45,
    every 2 hours"; while its run is on, only "every 2 hours": block 39), its waypoint and link,
    whether it is on his map, and where on his map in the game's metres when it is (the needle's
    target: the build report's formula turned round);
  - ``kill``: the newest kill of today in the karma record, as the tab counts a kill (the add-on's
    "tagged" line with his killing blow), with its count today and whether no record held a kill of
    that creature before today;
  - ``drop``: the newest drop this window judged since it started, judged against his recorded
    unlock lists - keep when he has not unlocked what it unlocks, sell with what buyers pay otherwise;
  - ``warming``: only while the window warms up, the part it is on in its own words ("the plans") -
    the add-on is patient while it is there (overlay 1b);
  - ``ground`` (overlay 3): the map he is on, his saved trails of it in the game's metres - what the add-on
    draws on the ground - his marked places of it, and the needle's target in its order (his own target, the
    character's parking spot, the appointment); null where the game does not run here.

THE WORDS ARE THE PICTURE'S (prompts/mockups/overlay-picture/overlay-picture.html, approved 30 Sep
15:1x): "keep: Mini Blue Guardian · a mini · not unlocked yet", "sell: Glob of Ectoplasm · 17s 19c".
The add-on draws them; nothing here draws.

What this window hands the add-on is its own: the phone door and the Compass connector answer
nothing new (not their business).
"""

from __future__ import annotations

import base64
import collections
import datetime as _dt
import json
import math
import os
import queue as _queue
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .rotations.feed import rotation_for

# ---------------------------------------------------------------- the port note --

#: The note's name, under the state directory's ``window`` folder beside the window's placement files.
NOTE_FILENAME = "window.json"
#: The window's own folder under the state directory (compass.window: ``state_path(settings, "window", ...)``).
WINDOW_DIRNAME = "window"

#: THE NOTE IN THE ADD-ON'S OWN FOLDER (overlay 1b, section 3): the same note, also written where the add-on
#: keeps its log and its settings - ``Documents\Guild Wars 2\addons\compass-overlay\compass-window.json`` -
#: so the add-on reads only its own folder and never opens Compass's settings file (which holds his API key
#: and DRF token) to learn where the state folder is.
ADDON_UNDER_DOCUMENTS = ("Guild Wars 2", "addons", "compass-overlay")
ADDON_NOTE_FILENAME = "compass-window.json"
#: Names the add-on's folder instead (the add-on reads the same variable): the tests' and the truths' hook,
#: never set on his PCs.  The game's folder is then the one two above it (<game>\addons\compass-overlay).
ADDON_DIR_ENV = "COMPASS_OVERLAY_DIR"
#: ONLY WHERE THE GAME IS INSTALLED (block 38, section 6; his 108): the note goes into the add-ons folder only
#: when the game's own ``Documents\Guild Wars 2`` folder - which the game makes - is already there; the
#: compass-overlay folder inside it is made when missing.  Elsewhere the window's log says this, once, at its start.
NO_GAME_FOLDER = "no Guild Wars 2 folder under Documents here: the overlay's note is not written"


def note_path(settings: Any) -> Path:
    """Where the port note lives: ``<state directory>/window/window.json``."""
    return Path(settings.storage.state_directory) / WINDOW_DIRNAME / NOTE_FILENAME


def addon_note_path() -> tuple[Path | None, str]:
    """Where the add-on reads the port note - ``<its own folder>\\compass-window.json`` - and, when there is
    none, why.  Its own folder is ``COMPASS_OVERLAY_DIR`` when that is set, else
    ``Guild Wars 2\\addons\\compass-overlay`` under his Documents, found as the add-on finds it (Windows' own
    known folder, ``compass.karma.record.documents_folder``).  While the tests run (the one path guard,
    gw2api.settings.PATHS_ONLY_UNDER_ENV) only a folder the variable names inside the guard's folder is
    used: his own Documents is never written by a test.

    Only where the game is installed (block 38, section 6): the game's own ``Documents\\Guild Wars 2`` - for
    the variable's folder, the one two above it - must already be there; else ``NO_GAME_FOLDER``."""
    from gw2api.settings import PATHS_ONLY_UNDER_ENV

    named = os.environ.get(ADDON_DIR_ENV, "").strip()
    guard = os.environ.get(PATHS_ONLY_UNDER_ENV, "").strip()
    if named:
        folder = Path(named)
        if guard:
            inside = Path(guard).resolve()
            if folder.resolve() != inside and inside not in folder.resolve().parents:
                return None, f"{folder} is outside {inside}, the only folder written while the tests run"
        game = folder.parent.parent
    else:
        if guard:
            return None, "no folder of his is written while the tests run"
        from .karma.record import documents_folder

        documents = documents_folder()
        if documents is None:
            return None, "his Documents folder could not be found"
        game = documents / ADDON_UNDER_DOCUMENTS[0]
        folder = game.joinpath(*ADDON_UNDER_DOCUMENTS[1:])
    if not game.is_dir():
        return None, NO_GAME_FOLDER
    return folder / ADDON_NOTE_FILENAME, ""


def _say(line: str) -> None:
    """One line in the window's log (the window's own logger)."""
    from gw2api.observability import get_logger

    get_logger("window").info("%s", line)


def write_note(settings: Any, port: int, *, pid: int | None = None, started_at: str | None = None,
               machine: str | None = None) -> dict[str, Any]:
    """The note, written whole (a reader never sees half of it): the pid, the port, when this window
    started and the PC's name - beside the window's other files, and the same note in the add-on's own
    folder (made when it is missing) where the game's ``Documents\\Guild Wars 2`` folder is already there.
    Where it is not, the window's log says ``NO_GAME_FOLDER`` once; when the add-on's folder cannot be found
    or written, it says so in one line; either way the window goes on: the state note is written first and
    stays.  Returns what was written."""
    from gw2api.storage import write_json_atomically

    if machine is None:
        from .processes import machine_name

        machine = machine_name()
    said = {"pid": int(pid if pid is not None else os.getpid()), "port": int(port),
            "started_at": started_at or _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
            "machine": str(machine or "").upper()}
    path = note_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomically(path, said)
    there, why = addon_note_path()
    if there is None:
        _say(why if why == NO_GAME_FOLDER else f"the overlay's port note is not written in the add-on's folder: {why}")
        return said
    try:
        there.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomically(there, said)
    except Exception as exc:  # noqa: BLE001 - the add-on's copy is never why a window does not open
        _say(f"the overlay's port note could not be written in the add-on's folder {there.parent}: {exc}")
    return said


def _remove_if_mine(path: Path, mine: int) -> bool:
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(said, dict) or int(said.get("pid") or -1) != mine:
        return False
    try:
        path.unlink()
    except OSError:
        return False
    return True


def remove_note(settings: Any, *, pid: int | None = None) -> bool:
    """The note removed at the window's exit - only when it is this window's own (its pid): a second
    window opened later wrote its own note, and the first one closing must not take it away.  The copy in
    the add-on's folder goes the same way.  True when the state note was this window's and is gone."""
    mine = int(pid if pid is not None else os.getpid())
    removed = _remove_if_mine(note_path(settings), mine)
    there, _ = addon_note_path()
    if there is not None:
        try:
            _remove_if_mine(there, mine)
        except Exception:  # noqa: BLE001 - never why a window does not close
            pass
    return removed


# ---------------------------------------------------------------- the appointment --

#: Schedule categories that are not an event or a boss: the world's day-night clocks, the reset, the weekly
#: key, the PvP tournaments (compass/screens/command.py: never the day-night clock; the overlay picture's
#: numbers left the same ones out).
NOT_AN_APPOINTMENT: frozenset[str] = frozenset({
    "Day-Night Cycle", "Cantha: Day-Night Cycle", "Server Reset", "Weekly Black Lion Key", "PvP Automated Tournaments",
})
#: The festivals the schedule lists all year: left out, because nothing Compass keeps says when a festival
#: runs (the picture's numbers took the dates from the design's master list of timed things, which is not
#: Compass's data).  Named here so the report and a later block find them in one place.
FESTIVALS: frozenset[str] = frozenset({"Halloween", "Festival of the Four Winds", "Dragon Bash"})


def next_start(event: Mapping[str, Any], now: _dt.datetime) -> _dt.datetime | None:
    """When this event next STARTS after ``now`` (UTC-aware).

    The product's own clock (``compass.sources.estreya.next_window``: the offset from the daily
    reset, then every repeat), stepped past the moment so an event that is already running gives
    its next start; a thing that comes once a day at set times gives the first of them after now.
    An entry carrying its own anchor (``startingDate``: the seven-hour invasions) is counted from
    that anchor - the product's rule is right for those only on Mondays (the appointments facts
    file, F2.8), and the overlay picture's numbers counted them so.
    """
    from .sources.estreya import minutes_of, next_window

    repeat = minutes_of(event.get("repeat"))
    if event.get("startingDate"):
        if repeat <= 0:
            return None
        try:
            day = _dt.date.fromisoformat(str(event["startingDate"])[:10])
        except ValueError:
            return None
        anchor = _dt.datetime(day.year, day.month, day.day, tzinfo=_dt.timezone.utc) \
            + _dt.timedelta(minutes=minutes_of(event.get("offset")))
        steps = math.floor((now - anchor).total_seconds() / (repeat * 60)) + 1
        return anchor + _dt.timedelta(minutes=repeat * steps)
    if repeat <= 0:
        offsets = event.get("offsets") or ([event.get("offset")] if str(event.get("offset") or "").strip() else [])
        if not offsets or int(str(event.get("duration") or 0) or 0) <= 0:
            return None
        midnight = now.astimezone(_dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        starts = sorted(midnight + _dt.timedelta(days=day, minutes=minutes_of(offset))
                        for day in (0, 1) for offset in offsets)
        return next((s for s in starts if s > now), None)
    window = next_window(event, now)
    if window is None:
        return None
    start = window[0]
    while start <= now:
        start += _dt.timedelta(minutes=repeat)
    return start


def current_run(event: Mapping[str, Any], now: _dt.datetime) -> tuple[_dt.datetime, _dt.datetime] | None:
    """The run of this event that is on at ``now`` - (its start, its end) - or None.

    The schedule's own clock again (``next_start``), its duration the length of a run: the first start after
    ``now`` less one run's length is a run still going when it is not after ``now`` (block 38, section 4)."""
    minutes = int(str(event.get("duration") or 0) or 0)
    if minutes <= 0:
        return None
    length = _dt.timedelta(minutes=minutes)
    start = next_start(event, now - length)
    if start is None or start > now:
        return None
    return start, start + length


def run_or_next(event: Mapping[str, Any], now: _dt.datetime) -> tuple[_dt.datetime, bool] | None:
    """THE start the Command Center's Appointments box and the overlay's "Next" both count from (block 39,
    section 3; his 125 and 126): while a run of the event is on - from its start to its start plus the schedule's
    duration (``current_run``) - that run's start, and True; after it, the schedule's next start, and False; None
    where the schedule puts no clock on it.  So the box's "on now" ends with the run, whatever the age of the plans."""
    run = current_run(event, now)
    if run is not None:
        return run[0], True
    start = next_start(event, now)
    return None if start is None else (start, False)


def schedule_entry(events: Mapping[str, Mapping[str, Any]], what: str,
                   schedule: str = "") -> tuple[str, Mapping[str, Any]] | None:
    """The schedule's entry a row of the Appointments box is clocked by: the entry the row names ("schedule"), else
    the entry of its own name, else the meta a daily chest pays, by the wiki's name, which the product's own matcher
    pairs (``compass.schedule.for_meta``: "The " and the punctuation set aside, so "The Defense of Amnytas" is the
    schedule's "Defense of Amnytas").  One pairing for the box and the overlay's "Next" (block 39, section 3)."""
    from .schedule import for_meta

    for name in (schedule, what):
        if name and events.get(name) is not None:
            return name, events[name]
    return for_meta(events, what) if what else None


def when_words(event: Mapping[str, Any], start: _dt.datetime, now: _dt.datetime | None = None) -> str:
    """"next at 14:45, every 2 hours": the Command Center's words (``estreya.when_words``) for the start
    the overlay counts down to, in his own clock.  While that run is on (``start`` not after ``now``) only how
    often it comes round - "every 2 hours" - beside the add-on's "now": the run's own start is not a next one
    (block 39, section 3; his 126)."""
    from .sources.estreya import how_often

    often = how_often(event)
    if now is not None and start <= now:
        return often
    said = f"next at {start.astimezone():%H:%M}"
    return f"{said}, {often}" if often else said


def an_appointment(event: Mapping[str, Any]) -> bool:
    """Whether a schedule entry is a thing he is sent to: never a day-night clock, the reset, the weekly key,
    PvP, or a festival Compass has no dates for."""
    category = str(event.get("category") or "")
    return category not in NOT_AN_APPOINTMENT and category not in FESTIVALS


def next_appointment(events: Mapping[str, Mapping[str, Any]], now: _dt.datetime
                     ) -> tuple[str, Mapping[str, Any], _dt.datetime] | None:
    """The first timed event or boss to start after ``now``: events starting the same minute in the order
    the schedule lists them (the picture's tie rule)."""
    best: tuple[str, Mapping[str, Any], _dt.datetime] | None = None
    for name, event in events.items():
        if not an_appointment(event):
            continue
        start = next_start(event, now)
        if start is None:
            continue
        if best is None or start < best[2]:
            best = (name, event, start)
    return best


def box_appointment(rows: Iterable[Mapping[str, Any]], events: Mapping[str, Mapping[str, Any]],
                    now: _dt.datetime) -> tuple[Mapping[str, Any], Mapping[str, Any], _dt.datetime] | None:
    """The Command Center's first appointment row that the schedule puts a clock on (block 38, section 4): ``rows``
    are the Appointments box's own rows in the order it shows them - his pins, then what his plans need (block 41,
    section 1a; his "my pin first obviously"; ``compass.screens.command.rows_in_order``) - so with a pin of his that
    has a clock, this is his pin.

    A row names its schedule entry - "schedule", the entry the box worked its time out from, else the schedule's
    own name - or the meta a daily chest pays, by the wiki's name ("The Defense of Amnytas" for the schedule's
    "Defense of Amnytas"), which the product's own matcher pairs (``compass.schedule.for_meta``: "The " and the
    punctuation set aside).  A row the schedule has no clock for (a meta players start, a pin with no time on
    record) is passed over; so is a festival, as everywhere in the overlay; so is a pin the game says he has done
    today ("done", block 57, section 2; his 422: a pinned chest done today pointed him at a run that gives him
    nothing) - the next row is "Next".  The box's order itself is not touched.

    While its event runs, the start is this run's - the box says "on now" - and the row is kept until the run ends
    (``run_or_next``, the box's own clock since block 39; the seconds to it are handed over as 0, so the add-on draws
    "now"); after that, its next start."""
    for row in rows:
        if row.get("done"):
            continue
        entry = schedule_entry(events, str(row.get("what") or ""), str(row.get("schedule") or ""))
        event = entry[1] if entry is not None else None
        if event is None or not an_appointment(event):
            continue
        clock = run_or_next(event, now)
        if clock is not None:
            return row, event, clock[0]
    return None


def waypoints(reference_dir: str | Path) -> dict[str, tuple[Any, Any]]:
    """Every waypoint of ArenaNet's map data by its chat link: (the place, its map) - the maps' own table
    (``compass.maps.places.waypoints``, shared with the Command Center's box since block 38, section 5)."""
    from .maps.places import waypoints as the_table

    return the_table(reference_dir)


def target_in_metres(place_x: float, place_y: float, one_map: Any) -> tuple[float, float]:
    """A point of the continent (pixels) in the game's metres on its map - the Mumble frame the add-on
    reads his own place in (x and z, y up).  The needle formula of the overlay picture's build report,
    turned round: continent pixels to the map's inches (``maps.places.to_map_coords``), then inches to
    metres (``INCHES_PER_METRE``, ``Z_SIGN``)."""
    from .maps.places import to_map_coords
    from .maps.position import INCHES_PER_METRE, Z_SIGN

    inches_x, inches_y = to_map_coords(place_x, place_y, one_map.map_rect, one_map.continent_rect)
    return inches_x / INCHES_PER_METRE, inches_y / (INCHES_PER_METRE * Z_SIGN)


# ---------------------------------------------------------------- the run --

#: The tab's own words for a character with no row: the last sentence of its "no run" cells.
NO_RUN_TO_SHOW = "No run to show."


def cell_words(cell: Any) -> str:
    """A cell of the tab as one line: its parts' texts in order (a part is plain text or {"t": text, "c": class})."""
    if isinstance(cell, str):
        return cell
    parts = []
    for part in cell or ():
        parts.append(str(part.get("t") or "") if isinstance(part, Mapping) else str(part))
    return "".join(parts)


def run_of(table: Mapping[str, Any] | None, character: str, *, counted: bool = True) -> dict[str, Any]:
    """The character's row of the characters table, in the tab's words.  ``table`` is
    ``compass.screens.returns.table``'s answer; ``counted`` is whether any record holds a kill count."""
    from .everywhere import NO_KILL_COUNTED_YET

    if not counted:
        return {"character": character, "none": NO_KILL_COUNTED_YET}
    for row in (table or {}).get("rows") or ():
        if str(row.get("character") or "").casefold() != character.casefold():
            continue
        if row.get("run"):
            return {"character": row["character"], "ended": cell_words(row.get("ended")),
                    "whole": cell_words(row.get("whole")), "last": str(row.get("last") or "")}
        return {"character": row["character"], "none": cell_words(row.get("cell"))}
    return {"character": character, "none": NO_RUN_TO_SHOW}


# ---------------------------------------------------------------- the kill --

def local_midnight(now: float) -> float:
    """The start of this PC's own day of ``now`` (unix seconds), as the karma add-on's day files split."""
    day = _dt.datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return day.timestamp()


def newest_kill(kills: Mapping[str, Iterable[Any]], log_kills: Mapping[str, Iterable[Any]], now: float,
                name_of: Callable[[int, str], str]) -> dict[str, Any] | None:
    """The newest kill of today up to ``now``, of any character: the add-on's tagged lines with his killing
    blow (``Karma.addon_kills``), as the Diminishing returns tab counts a kill.  Its count is the kills of
    that creature today, every character; ``new_ever`` says no record held a kill of it before today - the
    add-on's own days and ArcDPS's saved logs (``Karma.log_kills``), the records' whole reach.
    ``name_of(species, the line's own name)`` names it."""
    midnight = local_midnight(now)
    newest = None
    for character, rows in kills.items():
        for kill in rows:
            if midnight <= kill.t <= now and (newest is None or kill.t > newest[0].t):
                newest = (kill, character)
    if newest is None:
        return None
    kill, character = newest
    today = 0
    before = False
    for rows in kills.values():
        for one in rows:
            if one.species != kill.species or one.t > now:
                continue
            if one.t >= midnight:
                today += 1
            else:
                before = True
    if not before:
        for rows in log_kills.values():
            if any(int(row[1]) == kill.species and float(row[0]) < midnight for row in rows):
                before = True
                break
    return {"species": int(kill.species), "name": name_of(int(kill.species), str(kill.name or "")),
            "count_today": today, "new_ever": not before, "character": character,
            "at": _dt.datetime.fromtimestamp(kill.t, tz=_dt.timezone.utc).isoformat(), "t": kill.t,
            "key": f"{character}|{kill.t:.3f}|{kill.species}"}


# ---------------------------------------------------------------- the drop --

#: What each unlock list is called on the line, with its article: "a mini", "an outfit".
KIND_WITH_ARTICLE: Mapping[str, str] = {
    "skins": "a skin", "outfits": "an outfit", "gliders": "a glider", "minis": "a mini",
    "mailcarriers": "a mail carrier", "finishers": "a finisher", "novelties": "a novelty", "emotes": "an emote",
    "jadebots": "a jade bot skin", "mount_skins": "a mount skin", "skiffs": "a skiff skin",
    "dyes": "a dye", "recipes": "a recipe",
}
#: The line's own words (the picture's): "keep: <name> · a mini · not unlocked yet", "sell: <name> · 17s 19c".
KEEP, SELL = "keep", "sell"
NOT_UNLOCKED_YET = "not unlocked yet"
DOT = " · "


def coins(copper: int) -> dict[str, int]:
    """An amount as the money control draws it: gold, silver and copper, whole."""
    left = abs(int(copper))
    return {"g": left // 10000, "s": (left % 10000) // 100, "c": left % 100}


class UnlockRows:
    """The raw rows of the items that unlock something - their ``details`` (skins, unlock type, dye colour,
    recipe ids) are what the unlock join reads, and the window's item data keeps none of them.  Read once
    from the reference's items file, on the feed's own thread, and only the rows that can unlock anything:
    10,838 of 74,283 on 30 Sep (a skin list, an unlock type, a mini, or named by an unlock list)."""

    def __init__(self, reference_dir: str | Path, index: Any) -> None:
        self.rows: dict[int, dict[str, Any]] = {}
        path = Path(reference_dir) / "api-items" / "items.jsonl"
        if not path.is_file():
            return
        named = set(getattr(index, "by_item", {}) or ())
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict):
                    continue
                row = row.get("data", row) if isinstance(row.get("data"), dict) else row
                if row.get("id") is None or "_compass" in row:
                    continue
                details = row.get("details") if isinstance(row.get("details"), dict) else {}
                item_id = int(row["id"])
                if (details.get("skins") or details.get("unlock_type") or row.get("type") == "MiniPet"
                        or item_id in named):
                    self.rows[item_id] = {"id": item_id, "name": row.get("name"), "type": row.get("type"),
                                          "rarity": row.get("rarity"), "icon": row.get("icon"),
                                          "flags": row.get("flags") or [], "details": {
                                              k: details[k] for k in ("skins", "unlock_type", "color_id", "recipe_id",
                                                                      "extra_recipe_ids", "type") if k in details}}

    def get(self, item_id: int) -> dict[str, Any] | None:
        return self.rows.get(int(item_id))


def unlock_answer(row: Mapping[str, Any] | None, account: Any, index: Any) -> tuple[str, bool] | None:
    """What an item unlocks and whether his recorded lists hold all of it: (his list's kind, owned), or None
    when it unlocks nothing or no list of his can tell.  The product's own join (``compass.unlocks.owns``:
    skins, outfits, gliders, minis, mail carriers, finishers, novelties, emotes, jade bots, mount skins,
    skiffs) and the two lists it does not read, as the overlay picture's numbers judged them: a dye by its
    colour against his dyes, a recipe sheet by its recipes against his recipes."""
    from .unlocks import owns

    if not row or account is None:
        return None
    answer = owns(row, account, index)
    if answer is not None:
        return answer.kind, answer.owned
    details = row.get("details") or {}
    if details.get("unlock_type") == "Dye" and details.get("color_id") is not None:
        dyes = (getattr(account, "unlocks", None) or {}).get("dyes")
        if dyes is None:
            return None
        return "dyes", int(details["color_id"]) in dyes
    if details.get("unlock_type") == "CraftingRecipe" and details.get("recipe_id") is not None:
        area = getattr(account, "area_observed", None)
        if area is not None and not area("recipes"):
            return None
        ids = [int(details["recipe_id"])] + [int(x) for x in details.get("extra_recipe_ids") or ()]
        known = getattr(account, "known_recipes", set()) or set()
        return "recipes", all(one in known for one in ids)
    return None


def judge_drop(line: Mapping[str, Any], *, item_of: Callable[[int], Any], row_of: Callable[[int], Any],
               account: Any, index: Any, tradable: Callable[[Any], bool],
               buyers_pay: Callable[[int], int | None]) -> dict[str, Any] | None:
    """One heard drop line judged: the first thing in it he has not unlocked yet is a keep; otherwise the
    first thing buyers pay for on the trading post is a sell, with what they pay.  A line with neither says
    nothing.  Things used up by the drop (a count below one) and currencies are passed over."""
    firsts: list[tuple[int, Any]] = []
    for pair in line.get("items") or ():
        try:
            item_id, count = int(pair[0]), int(pair[1])
        except (TypeError, ValueError, IndexError):
            continue
        if count < 1:
            continue
        item = item_of(item_id)
        if item is None:
            continue
        firsts.append((item_id, item))
        said = unlock_answer(row_of(item_id), account, index)
        if said is not None and not said[1]:
            what = KIND_WITH_ARTICLE.get(said[0], said[0])
            return {"verdict": KEEP, "item_id": item_id, "name": item.name, "rarity": item.rarity,
                    "icon_url": item.icon, "what": f"{what}{DOT}{NOT_UNLOCKED_YET}",
                    "words": f"{KEEP}: {item.name}{DOT}{what}{DOT}{NOT_UNLOCKED_YET}"}
    from .graph.model import format_gold

    for item_id, item in firsts:
        if not tradable(item):
            continue
        paid = buyers_pay(item_id)
        if not paid:
            continue
        return {"verdict": SELL, "item_id": item_id, "name": item.name, "rarity": item.rarity,
                "icon_url": item.icon, "coins": coins(paid), "copper": int(paid),
                "words": f"{SELL}: {item.name}{DOT}{format_gold(paid)}"}
    return None


# ---------------------------------------------------------------- the icons --

#: The pictures the add-on draws, kept on this PC: ``<state directory>/window/overlay-icons/<item id>.png``.
ICONS_DIRNAME = "overlay-icons"
#: How big the add-on draws an item's picture, in pixels: the picture's 26 px square with its rarity border.
ICON_PX = 26
#: Only the game's own render service is ever asked for a picture: the address the API gives an item.
RENDER_HOST = "https://render.guildwars2.com/"
PNG_START = b"\x89PNG\r\n\x1a\n"


class Icons:
    """Each item's picture as a data address the add-on turns into a texture: read from this PC's own
    folder, or - once per item, never on a request - asked of the game's render service at the address the
    API gives the item, on a thread of its own, and kept.  ``fetch`` is what asks (a test's own; None
    asks nothing at all)."""

    def __init__(self, folder: Path, fetch: Callable[[str], bytes | None] | None, *, log: Any = None) -> None:
        self.folder = Path(folder)
        self.fetch = fetch
        self.log = log
        self._kept: dict[int, str | None] = {}
        self._asked: set[int] = set()
        self._queue: _queue.Queue[tuple[int, str]] = _queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.fetched = 0
        self.failed = 0

    def data_uri(self, item_id: int, url: str) -> str | None:
        """The picture as ``data:image/png;base64,...``, or None while it is not on this PC yet."""
        item_id = int(item_id)
        with self._lock:
            if item_id in self._kept and self._kept[item_id] is not None:
                return self._kept[item_id]
        path = self.folder / f"{item_id}.png"
        try:
            data = path.read_bytes()
        except OSError:
            data = b""
        if data.startswith(PNG_START):
            said = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
            with self._lock:
                self._kept[item_id] = said
            return said
        self._ask(item_id, url)
        return None

    def _ask(self, item_id: int, url: str) -> None:
        if self.fetch is None or not str(url or "").startswith(RENDER_HOST):
            return
        with self._lock:
            if item_id in self._asked:
                return
            self._asked.add(item_id)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="compass-overlay-icons", daemon=True)
                self._thread.start()
        self._queue.put((item_id, str(url)))

    def _run(self) -> None:
        while True:
            item_id, url = self._queue.get()
            try:
                data = self.fetch(url) if self.fetch is not None else None
                if data and data.startswith(PNG_START):
                    from gw2api.storage import replace_patiently

                    self.folder.mkdir(parents=True, exist_ok=True)
                    temporary = self.folder / f"{item_id}.png.part"
                    temporary.write_bytes(data)
                    replace_patiently(temporary, self.folder / f"{item_id}.png")
                    self.fetched += 1
                else:
                    self.failed += 1
            except Exception as exc:  # noqa: BLE001 - a picture is never why the feed stops
                self.failed += 1
                if self.log is not None:
                    self.log.debug("the overlay's picture of item %s could not be fetched: %s", item_id, exc)


def fetch_from_the_render_service(url: str) -> bytes | None:
    """One picture from the game's render service: one request, a real User-Agent, 15 s at most.  Refused
    while the tests run (the one path guard's variable is set): a test hands its own ``fetch``."""
    from gw2api.settings import PATHS_ONLY_UNDER_ENV

    from .http import HttpClient

    if os.environ.get(PATHS_ONLY_UNDER_ENV) or not str(url).startswith(RENDER_HOST):
        return None
    return HttpClient(timeout=15.0, throttle_seconds=1.0, max_attempts=2).get(url).body


# ---------------------------------------------------------------- the ground (overlay 3) --
#
# THE GROUND PART (overlay 3, section 5; THE list item 186, his 183): what the add-on draws on the ground of the map
# he is on, in the game's own metres - the frame it reads his place in (Mumble's x and z, y up) - so the add-on never
# needs a map's rectangles:
#
#   "ground": {"map_id": 1288,
#              "trails": [{"id", "name", "colour", "loop", "points": [[x, z], ...]}],   his saved trails of that map
#              ...}
#
# A trail's points are continent pixels with no height (clicked on the map; Trail.read keeps two numbers), so a point
# is [x, z]; a point that carries a third number - a height in the game's metres, which no trail has today (a walked
# trail giving heights is a later block) - is [x, z, y]. Only the trails he shows on the map. Worked out again only when
# the map or his trails file changes, and carried in every answer (the add-on asks with no question; the route takes
# none): for his three trails on Domain of Kourna the part is about 0.8 KB.
#
# THE WAY (block 44, section 3; the shape shared word for word with the add-on's overlay 5): the part gains "way" -
#
#   "way": {"to": "<the target's name>", "seconds": <whole seconds>, "metres": <whole metres>,
#           "legs": [{"kind": "<foot|mount|zipline|launch|portal|teleport|air>", "mount": "<only for kind mount>",
#                     "waypoint": "<name> [&code]", "waypoint_at": [x, z, y] (only for kind teleport; no points),
#                     "metres": n, "seconds": n, "points": [[x, z, y], ...] (every 2 m; for kind air the two ends),
#                     "swap": "<mount>" (only where a swap marker stands at the leg's start)}, ...],
#           "near": [<leg>, <point>]}
#
# the cheapest way in seconds to the needle's target over the map's walked network (compass.route), every leg sent in
# travel order and its points cut to those within 300 m of him; worked out again when he moves 10 m, the target or
# the mount changes; "way": null where the target's map has no network (the add-on draws the straight way then).
# "near" is written [leg, point] - a list of two whole numbers (block 45, section 1(i); the add-on reads it so): the
# index of the first leg that starts within 300 m of him (a teleport starts at his feet) and the index of that leg's
# first near point among the points sent (0: the cut leaves no far point before it); null when no leg starts within
# 300 m of him, or the way has no leg - he stands on the target (block 45, section 1(c): "legs": [], "you are there").

#: A metre kept to the millimetre, as the needle's target is.
GROUND_DECIMALS = 3


def file_stamp(path: Path) -> tuple[int, int] | None:
    """A file's write time and size, to work a part out again only when it changed; None when it is not there."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size


def point_in_metres(point: Any, one_map: Any) -> list[float] | None:
    """A trail's point (continent pixels, and a height in metres where it has one) as [x, z] or [x, z, y] in the
    game's metres on its map; None for a point that is not numbers."""
    try:
        cx, cy = float(point[0]), float(point[1])
    except (IndexError, KeyError, TypeError, ValueError):
        return None
    if not (math.isfinite(cx) and math.isfinite(cy)):
        return None
    x_m, z_m = target_in_metres(cx, cy, one_map)
    said = [round(x_m, GROUND_DECIMALS), round(z_m, GROUND_DECIMALS)]
    if len(point) > 2:
        try:
            y_m = float(point[2])
        except (TypeError, ValueError):
            y_m = math.nan
        if math.isfinite(y_m):
            said.append(round(y_m, GROUND_DECIMALS))
    return said


def trails_on_the_ground(rows: Iterable[Mapping[str, Any]], one_map: Any) -> list[dict[str, Any]]:
    """His trails of one map - the rows of his trails file as written - in the game's metres: each with its id, name,
    colour and whether it is a loop; only the ones shown on the map, and only lines (two points or more)."""
    from .trails import Trail

    said: list[dict[str, Any]] = []
    for row in rows:
        try:
            trail = Trail.read(row)
        except (KeyError, TypeError, ValueError):
            continue
        if trail.map_id != int(one_map.id) or not trail.shown:
            continue
        points = [p for p in (point_in_metres(raw, one_map) for raw in row.get("points") or ()) if p is not None]
        if len(points) < 2:
            continue
        said.append({"id": trail.id, "name": trail.name, "colour": trail.colour, "loop": bool(trail.loop),
                     "points": points})
    return said


def his_trail_rows(state_dir: str | Path) -> list[Mapping[str, Any]]:
    """The rows of his trails file as written (``compass.trails``'s file, read whole or from its newest whole copy)."""
    from .trails import DIRNAME, FILENAME
    from .wholefile import read_whole

    read = read_whole(Path(state_dir) / DIRNAME / FILENAME, what="your trails")
    raw = read.data if isinstance(read.data, dict) else {}
    return [row for row in raw.get("trails") or () if isinstance(row, Mapping)]


# ---------------------------------------------------------------- the feed --

#: How often the feed is kept: the add-on asks once a second.
KEEP_SECONDS = 1.0
#: A reading of the game older than this is the game not running here (compass.maps.mumble.STOPPED_SECONDS).
GAME_FRESH_SECONDS = 5.0
#: The drops judged since the window started that the feed remembers having looked at.
SEEN_DROPS = 20_000


#: Held while a window makes its one feed.
FEED_MADE = threading.Lock()


class _NoPlansYet:
    """What the Command Center's box is given while the plans are read: no project served, so its pins and its
    own "Plans being read" words only (``compass.screens.command.appointments`` with ``reading``)."""

    active: tuple[Any, ...] = ()


def _utc_now() -> _dt.datetime:
    return _dt.datetime.now(tz=_dt.timezone.utc)


class Feed:
    """What the overlay draws, kept once a second on a thread of its own from what the window holds.

    ``keep(now)`` works one answer out; ``answer(now)`` hands the kept one over - the only thing a request
    does.  ``clock`` gives the moment (a truth pins it; the window's is the PC's clock)."""

    def __init__(self, state: Any, *, clock: Callable[[], _dt.datetime] | None = None,
                 fetch: Callable[[str], bytes | None] | None = fetch_from_the_render_service) -> None:
        self.state = state
        self.clock = clock or _utc_now
        self.log = getattr(state, "log", None)
        settings = state.settings
        self.icons = Icons(Path(settings.storage.state_directory) / WINDOW_DIRNAME / ICONS_DIRNAME, fetch,
                           log=self.log)
        self._lock = threading.Lock()
        self._kept: dict[str, Any] | None = None
        self._kept_at = 0.0
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._rows: UnlockRows | None = None
        self._drop: dict[str, Any] | None = None
        self._seen: collections.OrderedDict[str, None] = collections.OrderedDict()
        self._run_stamp: tuple[Any, ...] | None = None
        self._run: dict[str, Any] | None = None
        self._projects: tuple[float, Any] = (0.0, None)
        self._warming = ""
        self._ground_stamp: tuple[Any, ...] | None = None
        self._ground_kept: dict[str, Any] | None = None
        self._places: list[Any] = []
        # The ground height under an appointment's waypoint, from his recorded positions - read once, in the
        # background, the first time it is asked (block 43, section 2; item 192).
        from .maps.ground import GroundReading

        self.ground_reading = GroundReading(settings.storage.state_directory)
        #: The map box's word on the way (block 44, section 4): "" or a sentence of compass.everywhere's - the kept
        #: answer's, and the one being worked out.
        self._kept_way_note = ""
        self._way_note = ""
        self.kept_count = 0
        self.keep_ms: collections.deque[float] = collections.deque(maxlen=120)

    # -- the thread ------------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run_forever, name="compass-overlay-feed", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run_forever(self) -> None:
        said = ""
        while not self._stop.is_set():
            try:
                self.keep()
                said = ""
            except Exception as exc:  # noqa: BLE001 - one second's answer never stops the next
                # Said once for each new fault, never once a second.
                if self.log is not None and str(exc) != said:
                    self.log.warning("the overlay's feed could not be kept: %s", exc, exc_info=True)
                said = str(exc)
            self._stop.wait(KEEP_SECONDS)

    # -- the answer ------------------------------------------------------------

    def answer(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        """The kept answer, handed over: nothing is worked out here but the seconds to the appointment's
        start and how long ago the kill and the drop were, at this moment.  While the window is warming up
        (its first reads, the plans: up to 1.6 s an answer in its first minute and a half), the answer says
        so in the window's own words - "warming": "the plans" - and the add-on is patient (overlay 1b)."""
        started = time.perf_counter()
        with self._lock:
            kept = self._kept
        if kept is None:
            said: dict[str, Any] = {"compass": "open", "ready": False}
        else:
            now = now or self.clock()
            said = dict(kept)
            appointment = said.get("appointment")
            if appointment is not None:
                appointment = dict(appointment)
                starts = _dt.datetime.fromisoformat(appointment["starts_at"])
                # 0 while its run is on (block 38, section 4): the add-on draws "now" until the run ends.
                appointment["seconds_to_start"] = max(0.0, round((starts - now).total_seconds(), 1))
                said["appointment"] = appointment
            for part in ("kill", "drop"):
                if said.get(part) is not None:
                    one = dict(said[part])
                    one["seconds_ago"] = round((now - _dt.datetime.fromisoformat(one["at"])).total_seconds(), 1)
                    said[part] = one
        said.pop("warming", None)
        warming = self._warming
        if warming:
            said["warming"] = warming
        said["ms"] = round((time.perf_counter() - started) * 1000.0, 3)
        return said

    def _window_warming(self) -> str:
        """The part of its warm-up the window is on (``AppState.warming``: "starting", "the first reads",
        "the plans", ...), or "" once it has settled."""
        warming = getattr(self.state, "warming", None)
        if not callable(warming):
            return ""
        try:
            return str(warming() or "")
        except Exception:  # noqa: BLE001 - a word, never the feed
            return ""

    def keep(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        """One answer worked out from what the window holds, and kept."""
        started = time.perf_counter()
        # First, before anything slow: the answers handed over meanwhile say the window is warming.
        self._warming = self._window_warming()
        now = now or self.clock()
        reading = self._game(now)
        character = str(reading.get("character") or "") if reading else ""
        said: dict[str, Any] = {"compass": "open", "ready": True, "as_of": now.isoformat(),
                                "character": character or None,
                                "map_id": int(reading["map_id"]) if reading and reading.get("map_id") else None}
        kill, run = self._returns(character, now)
        said["run"] = run
        said["appointment"] = self._appointment(reading, now)
        said["kill"] = kill
        said["drop"] = self._newest_drop()
        said["icons"] = self._icons()
        said["rotation"] = rotation_for(self, character)
        said["ground"] = self._ground(reading, said["appointment"], character)
        with self._lock:
            self._kept = said
            self._kept_way_note = self._way_note if said["ground"] else ""
            self._kept_at = time.monotonic()
        self.kept_count += 1
        self.keep_ms.append((time.perf_counter() - started) * 1000.0)
        return said

    # -- its parts --------------------------------------------------------------

    def _game(self, now: _dt.datetime) -> dict[str, Any] | None:
        """This window's newest reading of the game (the packet its sender took), while it is fresh."""
        kept = getattr(self.state, "_last_own", None)
        if not kept:
            return None
        packet, at = kept
        try:
            age = (now - at).total_seconds()
        except TypeError:
            return None
        if age > GAME_FRESH_SECONDS:
            return None
        return packet if isinstance(packet, dict) else None

    def _returns(self, character: str, now: _dt.datetime) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """The kill line and the character's run, from the study the Diminishing returns tab keeps - read on
        under the tab's own lock, as the tab reads it."""
        state = self.state
        study_of = getattr(state, "returns_study", None)
        if study_of is None or getattr(state, "graph", None) is None:
            # Read once the window's data is in, never beside its first load.
            return None, None
        at = now.timestamp()

        def build(study: Any, _at: float) -> tuple[Any, Any]:
            def name_of(species: int, own: str) -> str:
                # The tab's rule (Study.species_name): ArcDPS's own name first, the add-on's after; the
                # kill's own line when neither record names the creature.
                karma = study.karma
                if species in karma.log_names or species in karma.addon_names or not own:
                    return study.species_name(species)
                return own

            kill = newest_kill(study.karma.addon_kills, study.karma.log_kills, at, name_of)
            run = None
            if character:
                # Worked out again when a kill or a Karmic Retribution of his lands, or the minute turns.
                stamp = (character, sum(len(v) for v in study.karma.addon_kills.values()),
                         len(study.drops.kr_of(study.record_name(character) or character)), int(at // 60))
                if stamp != self._run_stamp:
                    from .screens import returns as returns_screen

                    counted = study.kills_counted()
                    table = returns_screen.table(study, at) if counted else None
                    self._run = run_of(table, study.record_name(character) or character, counted=counted)
                    self._run_stamp = stamp
                run = self._run
            return kill, run

        return state._returns(build, at)

    def _appointment(self, reading: Mapping[str, Any] | None, now: _dt.datetime) -> dict[str, Any] | None:
        """The Command Center's own first appointment row (block 38, section 4; his 104 and 107): the
        appointment a plan of his needs - while it runs, that run, kept until it ends -, then his pinned
        appointment when no plan needs one, by the box's own rows in the box's own order; only when none of
        them has a clock, the schedule's first event to start.  The name, the waypoint and the sentence are
        the box's; the clock is the schedule's."""
        from .sources.estreya import where_words

        state = self.state
        events = state.events()
        rows, none_words = self._box(now)
        needs = [row for row in rows if row.get("part") == "needed"]
        found = box_appointment(rows, events, now)
        if found is not None:
            row, event, start = found
            name = str(row.get("what") or "")
            location, link = where_words(event)
            link = str(row.get("waypoint") or "") or link
            # A plan's need says the box's sentence for it; his pin stands where the box shows it, under
            # "None of your plans needs a timed meta today." when no plan needs any.
            words = row.get("why") if row.get("part") == "needed" else (none_words if not needs else None)
        else:
            found = next_appointment(events, now)
            if found is None:
                return None
            name, event, start = found
            location, link = where_words(event)
            # "None of your plans needs a timed meta today." only when none needs any; nothing when his
            # plans need appointments the schedule cannot put a clock on.
            words = none_words if not needs else None
        table = waypoints(state.settings.reference.directory)
        place, one_map = table.get(link, (None, None))
        here = int(reading["map_id"]) if reading and reading.get("map_id") else None
        same = bool(one_map is not None and here is not None and int(one_map.id) == here)
        from .maps.places import the_games_map_name

        said: dict[str, Any] = {
            # The game's own map name - the waypoint's map, the one the needle names (overlay 1b, section 4:
            # the schedule spells Mount Maelstrom "Mount Malestrom") - and the schedule's words only when no
            # waypoint of the game's map data is known for the event: the Command Center's box names it by the
            # same function (block 38, section 5).
            "name": name, "map": the_games_map_name(link, state.settings.reference.directory, location),
            # "every 2 hours" while the run is on - the add-on draws "now" before it (block 39, section 3; his 126).
            "when": when_words(event, start, now), "starts_at": start.isoformat(),
            "seconds_to_start": max(0.0, round((start - now).total_seconds(), 1)),
            "waypoint": place.name if place is not None else None, "link": link or None,
            "waypoint_map": one_map.name if one_map is not None else None,
            "map_id": int(one_map.id) if one_map is not None else None,
            "same_map": same, "target": None, "project_words": words}
        if same:
            x_m, z_m = target_in_metres(place.x, place.y, one_map)
            said["target"] = {"x_m": round(x_m, 3), "z_m": round(z_m, 3), "map_id": int(one_map.id)}
            # The floor under the waypoint (block 43, section 2; item 192): the median height of his recorded
            # positions within 5 m, else 10 m - the add-on stands the column on it (has_y).  None near: no height,
            # and the add-on stands the column at his own height, as before.
            ground = self.ground_reading.near(int(one_map.id), x_m, z_m)
            if ground is not None:
                said["target"]["y_m"] = round(ground.y_m, 3)
                said["target"]["y_from"] = ground.to_dict()
        return said

    #: How long the Command Center's box is kept before it is looked at again: a minute once the plans are
    #: worked out, a few seconds while they are still being read (so the overlay follows them soon after).
    NEEDS_KEPT_SECONDS = 60.0
    NEEDS_KEPT_WHILE_READING = 5.0

    def _box(self, now: _dt.datetime) -> tuple[list[Mapping[str, Any]], str]:
        """The Command Center's Appointments box: its rows in the order it shows them - his pins, then what his
        plans need (``compass.screens.command.rows_in_order``, block 41 section 1a), by its own join, its own name
        matching and its own pairing of a pin with the schedule (``compass.screens.command.appointments``) - and
        its sentence for no need.  From the plans already worked out, never a plan build started here; while they
        are worked out again after a reload, the last ones worked out (``plans_for_the_box``, block 41 section 1b),
        so the "Next" never flips while they are re-worked; only before the first work-out after a start does the
        box have his pins alone and its own "Plans being read" words."""
        from .screens import command as command_screen

        when, kept = self._projects
        if kept is not None:
            wait = self.NEEDS_KEPT_SECONDS if kept[2] else self.NEEDS_KEPT_WHILE_READING
            if time.monotonic() - when < wait:
                return kept[0], kept[1]
        state = self.state
        try:
            # The plans in hand, or the last ones worked out while they are re-worked (block 41, section 1b).
            built = getattr(state, "plans_for_the_box", state.plans_ready)()
        except Exception:  # noqa: BLE001 - the plans' words, never the feed
            built = None
        reference = state.settings.reference.directory
        # His account and the reset rule, as the Command Center's own box is given them: a pin's "done" today, which
        # the "Next" passes over (block 57, section 2).
        account, judged = self._account_judged(now)
        if built is None:
            box = command_screen.appointments(_NoPlansYet(), {}, state.mine(), events=state.events(), now=now,
                                              reading=True, lists=self._pairing(), reference_dir=reference,
                                              account=account, judged=judged)
            read = False
        else:
            box = command_screen.appointments(built["store"], built["plans"], state.mine(), events=state.events(),
                                              now=now, lists=self._pairing(), reference_dir=reference,
                                              account=account, judged=judged)
            read = True
        rows, words = command_screen.rows_in_order(box), str(box["none_needed"])
        self._projects = (time.monotonic(), (rows, words, read))
        return rows, words

    def _account_judged(self, now: _dt.datetime) -> tuple[Any, Any]:
        """The account the window holds and the reset rule over it (``compass.resets.account_judged``) - what the
        Command Center's build hands its box (block 57, section 2); (None, None) before the window has an account."""
        account = getattr(getattr(self.state, "graph", None), "account", None)
        if account is None:
            return None, None
        try:
            from .resets import account_judged

            return account, account_judged(account, self.state.settings.storage.directory, now)
        except Exception:  # noqa: BLE001 - a pin's tick is a courtesy, never the feed
            return account, None

    def _pairing(self) -> Mapping[str, Any] | None:
        """What pairs a pinned boss or map chest with its schedule entry, as the Command Center's own box is given
        it (``AppState._schedule_pairing``: the wiki's metas and the maps' names)."""
        pairing = getattr(self.state, "_schedule_pairing", None)
        if pairing is None:
            return None
        try:
            return pairing(Path(self.state.settings.reference.directory))
        except Exception:  # noqa: BLE001 - a pairing is a courtesy, never the feed
            return None

    def _newest_drop(self) -> dict[str, Any] | None:
        """The newest line this window judged since it started, as the overlay judges it."""
        state = self.state
        condition = getattr(state, "_heard_cond", None)
        if condition is None:
            return self._drop
        with condition:
            keys = list(getattr(state, "_heard_whole", ()))
            heard = getattr(state, "_heard", {})
            new = [(key, heard.get(key)) for key in keys if key not in self._seen]
        if not new:
            return self._drop
        graph = getattr(state, "graph", None)
        if graph is None:
            return self._drop                          # judged once the data is in: the keys wait
        for key, words in new:
            self._seen[key] = None
            while len(self._seen) > SEEN_DROPS:
                self._seen.popitem(last=False)
            if not words:
                continue
            try:
                line = json.loads(words)
            except ValueError:
                continue
            judged = self._judge(line, graph)
            if judged is not None:
                judged.update({"key": f"{key}|{judged['item_id']}", "at": str(line.get("at") or ""),
                               "character": str(line.get("character") or "")})
                icon = self.icons.data_uri(judged["item_id"], judged.pop("icon_url", ""))
                judged["icon"] = icon
                judged["icon_px"] = ICON_PX
                self._drop = judged
        if self._drop is not None and self._drop.get("icon") is None:
            item = graph.reference.items.get(int(self._drop["item_id"]))
            if item is not None:
                self._drop["icon"] = self.icons.data_uri(item.id, item.icon)
        return self._drop

    def _judge(self, line: Mapping[str, Any], graph: Any) -> dict[str, Any] | None:
        from .unlocks import index_for

        reference = self.state.settings.reference.directory
        index = index_for(reference)
        if self._rows is None:
            self._rows = UnlockRows(reference, index)
        items = graph.reference.items
        prices = getattr(graph.market, "prices", None) or {}

        def buyers_pay(item_id: int) -> int | None:
            price = prices.get(int(item_id))
            return int(price.buy_price) if price is not None and price.buy_price else None

        def tradable(item: Any) -> bool:
            try:
                return bool(graph.tradable(item)[0])
            except Exception:  # noqa: BLE001 - an item the market cannot judge is not sold here
                return False

        return judge_drop(line, item_of=lambda i: items.get(int(i)), row_of=self._rows.get, account=graph.account,
                          index=index, tradable=tradable, buyers_pay=buyers_pay)

    def _ground(self, reading: Mapping[str, Any] | None, appointment: Mapping[str, Any] | None = None,
                character: str = "") -> dict[str, Any] | None:
        """The ground part (overlay 3, sections 5 and 6): his saved trails of the map he is on in the game's metres,
        his marked places of that map (the add-on's places file in its folder, ``compass.overlay_places``) and the
        needle's target in its order - his own target, the character's parking spot when he is away from it, the
        appointment. The trails and places worked out again only when the map or one of the two files changes; the
        needle each second. Null where the game does not run here (no map)."""
        if not reading or not reading.get("map_id"):
            return None
        from .maps.places import maps_on_disk
        from .overlay_places import his_pick, on_the_ground, places_file, read_places, the_needles_target

        map_id = int(reading["map_id"])
        settings = self.state.settings
        state_dir = Path(settings.storage.state_directory)
        from .trails import DIRNAME, FILENAME

        places_path, _ = places_file()
        maps = maps_on_disk(str(settings.reference.directory))
        stamp = (map_id, file_stamp(state_dir / DIRNAME / FILENAME),
                 file_stamp(places_path) if places_path is not None else None)
        if stamp != self._ground_stamp or self._ground_kept is None:
            one_map = maps.get(map_id)
            rows = his_trail_rows(state_dir)
            trails = trails_on_the_ground(rows, one_map) if one_map is not None else []
            self._places, skipped = read_places(places_path)
            if skipped and self.log is not None:
                self.log.info("the overlay's places file: %s lines that are not places were passed over", skipped)
            self._ground_kept = {"map_id": map_id, "trails": trails,
                                 "places": on_the_ground(self._places, map_id, one_map)}
            # Every saved trail of his, any map, in metres by its id: one picked is the needle's target (block 44).
            from .routes.source import his_saved_trails

            self._trails_by_id = {str(t["id"]): {**t, "map_id": m}
                                  for m, kept in his_saved_trails(settings, maps, rows).items() for t in kept}
            self._ground_stamp = stamp
        said = dict(self._ground_kept)
        pick = his_pick(places_path.parent if places_path is not None else None)

        def number(key: str) -> float | None:
            try:
                return float(reading[key])
            except (KeyError, TypeError, ValueError):
                return None

        said["needle"] = the_needles_target(self._places, pick, character, map_id, number("x"), number("z"),
                                            appointment, maps, trails=getattr(self, "_trails_by_id", None))
        # THE WAY (block 44, section 3): the cheapest in seconds over the known ground to the needle's target - null
        # where the target's map has no walked network (the add-on draws the straight way then).
        try:
            said["way"] = self._way(reading, said["needle"], map_id, maps, number)
        except Exception as exc:  # noqa: BLE001 - a way that cannot be worked out is the straight line, never the feed
            if self.log is not None and str(exc) != getattr(self, "_way_fault", ""):
                self.log.warning("the overlay's way could not be worked out: %s", exc, exc_info=True)
            self._way_fault = str(exc)
            self._way_note = ""
            said["way"] = None
        return said

    def way_now(self) -> dict[str, Any] | None:
        """The way the feed keeps now, for the window's map box (block 44, section 4): {"way": the feed's way or None,
        "note": "" or a sentence of compass.everywhere's - the target's map has no network, or the target lies off
        every known path, "map_id": the map he stands on, where the way begins - its line sits under that map's name
        only (block 45, section 1(d))}.  None where the game does not run here or the needle points at nothing."""
        with self._lock:
            kept, note = self._kept, self._kept_way_note
        ground = (kept or {}).get("ground") or {}
        if not ground.get("needle"):
            return None
        return {"way": ground.get("way"), "note": note, "map_id": ground.get("map_id")}

    def _target_of(self, needle: Mapping[str, Any], maps: Mapping[int, Any]) -> tuple[float, float, float | None] | None:
        """Where the needle's target is on its own map, in the game's metres (x, z, y): its feed target on his map; on
        another map the appointment's waypoint, the marked place, or the trail's first point."""
        target = needle.get("target")
        if isinstance(target, Mapping) and target.get("x_m") is not None:
            y = target.get("y_m")
            return float(target["x_m"]), float(target["z_m"]), float(y) if y is not None else None
        kind = str(needle.get("kind") or "")
        from .overlay_places import APPOINTMENT, TRAIL

        if kind == TRAIL and needle.get("point"):
            point = needle["point"]
            return float(point[0]), float(point[1]), float(point[2]) if len(point) > 2 else None
        if kind == APPOINTMENT:
            found = waypoints(self.state.settings.reference.directory).get(str(needle.get("link") or ""))
            if found is None:
                return None
            place, one_map = found
            x_m, z_m = target_in_metres(place.x, place.y, one_map)
            return x_m, z_m, None
        place = next((p for p in self._places if p.id == needle.get("place_id")), None)
        if place is None:
            return None
        return float(place.x), float(place.z), float(place.y)

    def _unlocked_maps(self) -> set[int]:
        """The maps he marked "every waypoint here is yours" (his Command Center list, read again when it changes)."""
        from .command import Mine

        path = Mine.file(self.state.settings.storage.state_directory)
        stamp = file_stamp(path)
        kept = getattr(self, "_unlocked_kept", None)
        if kept is not None and kept[0] == stamp:
            return kept[1]
        try:
            found = Mine.load(self.state.settings.storage.state_directory).unlocked_maps()
        except Exception:  # noqa: BLE001 - his list not read: no map marked
            found = set()
        self._unlocked_kept = (stamp, found)
        return found

    def _way(self, reading: Mapping[str, Any], needle: Mapping[str, Any] | None, map_id: int, maps: Mapping[int, Any],
             number: Callable[[str], float | None]) -> dict[str, Any] | None:
        """The feed's way to the needle's target (block 44, section 3; ``compass.route``): worked out again when he
        moves 10 m, the target changes, the mount changes, or the network or his marked maps change - cut to the near
        stretch each second.  None where the target's map has no walked network."""
        from .everywhere import TARGET_OFF_THE_KNOWN_GROUND, no_routes_for
        from .overlay_places import APPOINTMENT
        from .route import (HIS_WAYPOINT_M, MOVED_M, Networks, arrived, find_way, his_waypoints,
                            off_the_known_ground, way_for_the_feed)

        self._way_note = ""
        if not needle or needle.get("map_id") is None:
            self._way_kept = None
            return None
        target_map = int(needle["map_id"])
        target = self._target_of(needle, maps)
        if target is None:
            return None
        networks = getattr(self, "_networks", None)
        if networks is None:
            networks = self._networks = Networks(self.state.settings.reference.directory)
        network = networks.get(target_map)
        if network is None:
            self._way_kept = None
            # The TARGET's map named (block 45, section 1(d)): "no routes known for Victory or Death yet".
            self._way_note = no_routes_for(getattr(maps.get(target_map), "name", ""))
            return None
        x, z, y = number("x"), number("z"), number("y")
        here = (x, z, y) if x is not None and z is not None else None
        same = target_map == map_id
        mount = reading.get("mount") if isinstance(reading.get("mount"), int) else 0
        name = str(needle.get("waypoint") or needle.get("name") or "") if needle.get("kind") == APPOINTMENT \
            else str(needle.get("name") or "")
        every = target_map in self._unlocked_maps()
        # His speeds as he rides (block 45, section 1(h)): measured from his rows in the background, kept in his state.
        speeds = self.speeds_now()
        key = (target_map, round(target[0], 1), round(target[1], 1), name, int(mount or 0), map_id, every,
               tuple(sorted(speeds.items())) if speeds else None)
        kept = getattr(self, "_way_kept", None)
        # From another map the way does not hang on where he stands: it begins with the teleport.
        moved = same and (here is None or kept is None or kept[2] is None
                          or math.hypot(here[0] - kept[2][0], here[1] - kept[2][1]) >= MOVED_M)
        # ...and arriving within 3 m of the target, or leaving it, is worked out at once, however few metres it took
        # (block 45, section 1(c): "you are there").
        there = same and here is not None and arrived(here, target)
        if kept is not None and kept[3] is not None and there != (not kept[3].legs):
            moved = True
        if kept is None or kept[0] != key or kept[1] is not network or moved:
            mine = his_waypoints(network, every=every, near_him=lambda wx, wz: self.ground_reading.any_within(
                target_map, wx, wz, HIS_WAYPOINT_M))
            way = find_way(network, here if same else None, target, to=name, mount=mount, waypoints=mine,
                           another_map=not same, speeds=speeds)
            # Standing on it, there is no last stretch to speak of.
            note = TARGET_OFF_THE_KNOWN_GROUND if way is not None and way.legs \
                and off_the_known_ground(network, target) else ""
            kept = self._way_kept = (key, network, here, way, note)
            self.ways_worked_out = getattr(self, "ways_worked_out", 0) + 1
        way = kept[3]
        self._way_note = kept[4]
        return way_for_the_feed(way, here) if way is not None else None

    def speeds_now(self) -> dict[int, float] | None:
        """His speeds as he rides (block 45, section 1(h); compass.routes.speeds): the table kept in his state, read
        once, and measured again from his rows in the background - at the first way this window works out, then once
        an hour - so a mount he rides for the first time has its own speed within the hour.  None while nothing was
        measured on this PC yet: the code's own table stands (compass.route.MEASURED_MPS)."""
        from .routes import speeds as speeds_module

        state_dir = self.state.settings.storage.state_directory
        if not getattr(self, "_speeds_read", False):
            self._speeds_read = True
            self._speeds = speeds_module.read(state_dir)
        due = getattr(self, "_speeds_measured_at", None)
        running = getattr(self, "_speeds_thread", None)
        if (due is None or time.monotonic() - due >= speeds_module.MEASURE_EVERY_S) \
                and (running is None or not running.is_alive()):
            self._speeds_measured_at = time.monotonic()

            def measure() -> None:
                try:
                    started = time.perf_counter()
                    # Nothing steady of his anywhere yet: the code's own table stands.
                    self._speeds = speeds_module.measure_and_keep(state_dir) or None
                    if self.log is not None:
                        self.log.info("his speeds measured from his rows in %.1f s: %s", time.perf_counter() - started,
                                      ", ".join(f"{speeds_module.NAMES.get(m, m)} {v:.2f}"
                                                for m, v in sorted((self._speeds or {}).items())))
                except Exception as exc:  # noqa: BLE001 - the speeds kept, or the code's own, stand
                    if self.log is not None:
                        self.log.warning("his speeds could not be measured: %s", exc)

            self._speeds_thread = threading.Thread(target=measure, name="compass-his-speeds", daemon=True)
            self._speeds_thread.start()
        return getattr(self, "_speeds", None)

    def _icons(self) -> dict[str, Any]:
        """Karmic Retribution's picture, for the "{KR}" of the run line."""
        study_of = getattr(self.state, "returns_study", None)
        graph = getattr(self.state, "graph", None)
        if graph is None:
            return {}
        item_id = None
        if study_of is not None:
            try:
                item_id = study_of().reference.kr_item().get("id")
            except Exception:  # noqa: BLE001 - a picture, never the feed
                item_id = None
        item = graph.reference.items.get(int(item_id or KR_ITEM_ID))
        if item is None:
            return {}
        return {"kr": {"item_id": item.id, "name": item.name, "rarity": item.rarity,
                       "icon": self.icons.data_uri(item.id, item.icon), "icon_px": ICON_PX}}


#: Karmic Retribution, when the study does not name it (compass.karma.sources.Reference.kr_item names it).
KR_ITEM_ID = 86374


__all__ = ["NOTE_FILENAME", "note_path", "write_note", "remove_note", "addon_note_path", "ADDON_NOTE_FILENAME",
           "ADDON_UNDER_DOCUMENTS", "ADDON_DIR_ENV", "NO_GAME_FOLDER", "next_start", "current_run", "run_or_next",
           "schedule_entry", "next_appointment", "an_appointment", "box_appointment", "when_words",
           "waypoints", "target_in_metres", "run_of", "cell_words", "newest_kill", "local_midnight", "judge_drop",
           "unlock_answer", "coins", "UnlockRows", "Icons", "Feed", "KEEP_SECONDS", "ICON_PX", "NOT_AN_APPOINTMENT",
           "FESTIVALS", "NO_RUN_TO_SHOW", "KIND_WITH_ARTICLE", "fetch_from_the_render_service", "KR_ITEM_ID",
           "FEED_MADE", "GROUND_DECIMALS", "file_stamp", "point_in_metres", "trails_on_the_ground",
           "his_trail_rows"]
