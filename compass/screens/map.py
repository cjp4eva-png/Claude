"""The live map's words: the Command Center's panel, and the map's own window.

Two places and one map.  The panel is 320 pixels square in the Command Center's
right column, where the space has been reserved since 13 September; the window
is the same engine and the same data, big enough to drag onto another monitor.
Everything either of them says about a fact names where the fact came from, as
the board does.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Iterable, Mapping

#: The panel, in the board's own words.
TITLE = "Live map"
SUBLINE = ("the map you are on, your position, the timed things on it, the fixed places, "
           "WvW objectives live when you are there")
BUTTON = "Open the map in its own window"

#: The window's title bar and taskbar button.
WINDOW_TITLE = "Compass map"

#: The cards down the right of the window, in the board's order.  Trails is the
#: seventh, added in block 8 and first because it is the one he acts on.
THIS_MAP, YOUR_POSITION, TIMED_HERE, PLACES, WVW, PIN = (
    "This map", "Your position", "Timed here", "Places", "WvW", "Pin")
TRAILS = "Trails"
CARDS: tuple[str, ...] = (TRAILS, THIS_MAP, YOUR_POSITION, TIMED_HERE, PLACES, WVW, PIN)

#: Where each card's facts come from, said on the card as the board says it.
THIS_MAP_SOURCE = ("switches by itself when you change map · the picture is the game's own map, "
                   "from ArenaNet's tile service at its closest zoom, kept on this PC after the "
                   "first view")
#: ...and on a map whose tiles are only the world-map art, drawn on the wiki's picture (block 34, section 6):
#: the card says where that picture comes from and that it is lined up by a measurement.
THIS_MAP_SOURCE_WIKI = ("switches by itself when you change map · the picture is the wiki's own picture of the "
                        "game's map - ArenaNet's tile service has only the world-map art here - lined up with "
                        "the map's waypoints by a measured fit, kept on this PC")
#: ...and on the six maps the tile service has no picture of at all, drawn on the wiki's picture WITHOUT a
#: measured fit (block 35, section 7b; the report of block 34, Finding 7: their card still named the tile
#: service while the note under the map said the picture was the wiki's).
THIS_MAP_SOURCE_WIKI_UNFITTED = ("switches by itself when you change map · the picture is the wiki's map, placed as "
                                 "the wiki drew it.")
PLACES_SOURCE = "from the game's own map data, refreshed with the build"
#: The note under a line the game itself gave us (block 5, section 4).  On
#: CHINO-DESKTOP at 23:23 the line read "from this PC's game" while the note
#: underneath still said the window was listening for Black Box: right line,
#: wrong note.  The note follows the line now.
FROM_THE_GAME_SOURCE = "read from the game on this PC, once a second"
#: His words (block 17, section 3a).  Since block 16 the position comes from the
#: Compass window on the PC he plays on as well as from Black Box, so the old
#: sentence ("from Black Box on the PC that plays, once a second over the home
#: network; ...") was out of date under a line that read "by Compass".
POSITION_SOURCE = "from the PC that plays"
TIMED_SOURCE = "the game's clock, from the Estreya schedule"
WVW_SOURCE = "owner and last flip from the match feed, read once a minute while a WvW map is shown"
PIN_SOURCE = "the waypoint chip you clicked on the Command Center"
TRAILS_SOURCE = "yours: drawn on this map or recorded by walking it, and shared with your other PC"

#: The trail toolbar, word for word, and nothing else on it (block 8, section 2).
DRAW = "Draw a trail"
RECORD = "Record a trail"
UNDO = "Undo"
REVERSE = "Reverse"
LOOP = "Loop"
NUMBERS = "Numbers"
ERASE = "Erase"
SAVE = "Save"
MARK_A_STOP = "Mark a stop"
NAME_BOX = "name this trail"
#: While he is drawing.
DRAW_HINT = "click to add a point · double-click to finish"
#: ...and while he is walking one (section 3).
RECORDING = "Stop"
RECORDING_HINT = "recording as you walk · Stop when you are done"
#: What ends a recording by itself, and why.
LEFT_THE_MAP = "recording stopped: you left the trail's map"
#: Why "Record a trail" is not there to press on a PC the game is not running on.
NOT_PLAYING_HERE = "the game is not running on this PC"
#: What a stop is asked for, in two short boxes.
STOP_NAME = "what is here"
STOP_NOTE = "anything worth remembering"
#: With no trail on this map yet.
NO_TRAILS = "No trail on this map yet. Draw one, or record one by walking it."
#: How long walking it would take, which is the only length worth saying: a
#: trail is 1,700 continent pixels long, and that answers nothing.
LENGTH = "about {minutes} min on foot"
LENGTH_SHORT = "under a minute on foot"
#: The waypoint of its map nearest the point it starts from.
START = "start: {name}"
#: The two other things a row can do, beside its switch.
RENAME = "rename"
DELETE = "delete"
#: The switch itself, both ways round.
SHOWN, HIDDEN = "shown", "hidden"
#: How a trail says where it came from, in its row.
DRAWN_BY = {"clicked": "drawn by clicking", "walked": "walked"}
#: And what deleting one asks, once.
DELETE_ASKS = "delete {name}? it cannot be undone"
#: Erase, when nothing is being drawn (block 15, section 4b; list item 95): with
#: a trail picked it offers that trail's delete, the same two-press ask; with
#: nothing picked it says what it would take.
ERASE_NOTHING = "nothing to erase: pick a trail and press Delete, or start drawing"

#: The empty words.  Nothing here sounds and nothing pops up.  A tile the
#: service does not have used to be one of them; it has no words at all now and
#: draws nothing, so the map ground shows (block 8, section 6).
NO_POSITION = "no position received yet"
#: What it says on the PC he plays on when the game is shut and Black Box has gone
#: quiet too (block 4, section 2).  The time is the last packet that did arrive.
NOTHING_LIVE = ("no position: the game is not running on this PC, and nothing heard "
                "from Black Box since {clock}")
NOTHING_LIVE_EVER = ("no position: the game is not running on this PC, and nothing has "
                     "been heard from Black Box")


def nothing_live(last_heard: Any = "") -> str:
    """The sentence for a PC with no game running and no packet arriving."""
    return NOTHING_LIVE.format(clock=_clock(last_heard)) if last_heard else NOTHING_LIVE_EVER
NOT_WVW = ("Not a WvW map. On a WvW map the objectives show live: owner and when each last "
           "flipped, from the match feed.")
NOTHING_TIMED = "no timed thing on this map"
NO_PIN = "No pin. Click a waypoint chip on the Command Center and it is marked here."
NO_MAP = "No map to show yet: nothing on this PC says where you are or where you were."
#: A floor whose closest zoom is still being asked of the tile service: the window
#: never waits on that (block 26, section 1), and the map is drawn when it knows.
PICTURE_ON_ITS_WAY = "the map's picture is on its way"
#: The map box's row for the route (block 44, section 3; the design's words): one click says every waypoint of the
#: map shown is his - the game publishes no list of the waypoints he has, and Compass knows one is his only once his
#: positions came within 30 m of it.
EVERY_WAYPOINT_IS_YOURS = "every waypoint here is yours"
EVERY_WAYPOINT_WHY = ("one click: the way to anything on this map may begin with a teleport to any of its waypoints - "
                      "Compass knows a waypoint is yours only once you have stood within 30 m of it")


def unlocked_row(found: Any, marked: Iterable[int]) -> dict[str, Any] | None:
    """The map box's "every waypoint here is yours" row for the map it shows (block 44, section 3)."""
    if found is None:
        return None
    return {"map_id": found.id, "words": EVERY_WAYPOINT_IS_YOURS, "why": EVERY_WAYPOINT_WHY,
            "on": int(found.id) in set(marked)}


#: Where the way line's numbers come from, on the line itself to rest on (block 44, section 4).
WAY_TITLE = ("the in-game overlay's way to {to}, worked out over the known ground: your marker packs and your own "
             "walks")
WAY_TITLE_NO_TARGET = "the in-game overlay's way, worked out over the known ground: your marker packs and your own walks"


def way_line(found: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The map box's way line (block 44, section 4): the in-game overlay's way as its feed keeps it, in the add-on's
    own words - "the way: 323 m, about 50 s - 17 m in the air, then 305 m on foot" - and, after a dot, the word on a
    target off every known path; "no routes known for Victory or Death yet" where the target's map has no network.
    "map_id": the map he stands on - the page draws the line only under that map's name (block 45, section 1(d)).
    None where the game does not run on this PC or the needle points at nothing (``found`` is ``Feed.way_now()``)."""
    if not found:
        return None
    from ..route import way_words

    way, note = found.get("way"), str(found.get("note") or "")
    here = found.get("map_id")
    if way:
        words = way_words(way)
        to = str(way.get("to") or "")
        return {"words": f"{words} · {note}" if note else words, "to": to,
                "title": WAY_TITLE.format(to=to) if to else WAY_TITLE_NO_TARGET, "map_id": here}
    if note:
        return {"words": note, "to": "", "title": WAY_TITLE_NO_TARGET, "map_id": here}
    return None

#: The way back to his own position, when something else is holding the screen.
#: His words, 16 September.
FOLLOW = "follow me"
FOLLOW_WHY = "show the map you are on again, and keep following you"

#: Why this map is the one being shown.
BECAUSE_POSITION = "where you are now"
BECAUSE_DROP = "the map of your last recorded drop"
BECAUSE_PIN = "the map your pin is on"
BECAUSE_CHOSEN = "the map you asked for"


def _clock(stamp: Any) -> str:
    """A time of day in his own clock, or "?"."""
    text = str(stamp or "").strip().replace("Z", "+00:00")
    if not text:
        return "?"
    try:
        at = _dt.datetime.fromisoformat(text)
    except ValueError:
        return "?"
    if at.tzinfo is None:
        at = at.replace(tzinfo=_dt.timezone.utc)
    return at.astimezone().strftime("%H:%M")


def _day(stamp: Any, now: _dt.datetime) -> str:
    text = str(stamp or "").strip().replace("Z", "+00:00")
    if not text:
        return ""
    try:
        at = _dt.datetime.fromisoformat(text)
    except ValueError:
        return ""
    if at.tzinfo is None:
        at = at.replace(tzinfo=_dt.timezone.utc)
    local, today = at.astimezone(), now.astimezone()
    if local.date() == today.date():
        return "today"
    if (today.date() - local.date()).days == 1:
        return "yesterday"
    return f"{local.day} {local:%B}"


def this_map(found: Any, why: str, note: str = "") -> dict[str, Any]:
    """The map's name and region, and why this one is on the screen.

    "Bava Nisos · Janthir · the map of your last recorded drop, today 01:33
    (Babyrasta)" - the board's line, with the reason it is showing.
    """
    if found is None:
        return {"title": THIS_MAP, "name": "", "region": "", "why": "", "note": NO_MAP,
                "source": THIS_MAP_SOURCE, "line": NO_MAP}
    parts = [found.name, found.region] if found.region else [found.name]
    tail = " · ".join(p for p in ([why] if why else []) + ([note] if note else []))
    return {"title": THIS_MAP, "name": found.name, "region": found.region,
            "why": why, "note": note, "source": THIS_MAP_SOURCE,
            "line": " · ".join(parts + ([tail] if tail else []))}


def drop_words(character: str, at: Any, now: _dt.datetime) -> str:
    """"today 01:33:07 (Babyrasta)" - when the drop that chose this map landed,
    to the second like every drop's time (block 16, section 2)."""
    from gw2api.clock import drop_clock

    day = _day(at, now)
    who = f" ({character})" if character else ""
    return f"{day} {drop_clock(at) or '?'}{who}".strip()


def position_card(position: Any, found: Any, now: _dt.datetime, *,
                  on_map: str = "", problem: str = "") -> dict[str, Any]:
    """Where he is, how long ago that was said, and the dot to draw.

    Three ages, as the board has them: live, then grey after ten seconds with
    "last seen 12 s ago", and after five minutes a line that stops pretending -
    "last seen at 21:04 on Bava Nisos" - with the map left where he was.

    ``found`` is the map on the screen and ``on_map`` is the name of the map he
    is actually standing on, which are not always the same map: he can ask for
    another one, and his pin can be on another one.  The line names the map he
    is on, never the one being looked at, because a line that says he is
    somewhere he is not is worse than a line that says nothing.
    """
    from ..maps.position import (GONE_SECONDS, STALE_SECONDS, ago_words, facing_angle, fan_degrees,
                                 from_words, map_words)

    if position is None:
        # A cut latest.json is not "no position received yet": that is what it
        # said on 16 September beside a day file full of packets.
        return {"title": YOUR_POSITION, "line": problem or NO_POSITION, "dot": None,
                "source": POSITION_SOURCE}
    who = position.character or position.machine or "someone"
    here = getattr(found, "id", None)
    where = on_map or (found.name if found is not None and position.map_id == here else "")
    # A map the reference does not know is still a map, said with its number.
    where = map_words(where, position.map_id)
    # The game on this PC, or a packet from whichever PC he plays on: the line
    # says which, because they are not the same thing (block 4, section 2).
    said = from_words(position)
    if said:
        where = f"{where}, {said}"
    ago = position.seconds_since(now)
    at = position.on(found)
    dot = None
    if at is not None:
        dot = {"x": at[0], "y": at[1], "name": who,
               "stale": ago is not None and ago >= STALE_SECONDS}
        # Which way he faces, when the game or the packet said (block 12,
        # section 2): degrees clockwise, 0 straight up the screen.  No facing on
        # record is no key at all, and the mark is the plain dot it always was.
        angle = facing_angle(position, found)
        if angle is not None:
            dot["angle"] = angle
            # ...and how wide the game shows him ahead: the fan (block 26, section 6),
            # only with a facing, from the game's own field of view.
            fan, note = fan_degrees(position)
            if fan is not None:
                dot["fov"] = position.fov
                dot["fan"] = fan
                dot["fan_note"] = note
    if ago is None:
        line = f"{who} on {where}"
    elif ago >= GONE_SECONDS:
        line = f"last seen at {_clock(position.arrived_at)} on {where}"
    elif ago >= STALE_SECONDS:
        line = f"{who} on {where} · last seen {ago_words(ago, position.arrived_at)}"
    else:
        line = f"{who} on {where} · {ago_words(ago, position.arrived_at)}"
    if problem:
        line = f"{line} · {problem}"
    return {"title": YOUR_POSITION, "line": line, "dot": dot, "source": POSITION_SOURCE}


def places_card(found: Any) -> dict[str, Any]:
    """The waypoints with their codes, and a count of everything else.

    The board's words: the waypoints named and copyable, the rest counted, and
    a kind the map has none of said rather than left out.
    """
    from ..maps.places import (ADVENTURE, HEART, HERO, LANDMARK, MASTERY, SECTOR, VISTA,
                               WAYPOINT)

    if found is None:
        return {"title": PLACES, "waypoints": [], "counts": [], "source": PLACES_SOURCE}
    counts = found.counts()
    rest = []
    # Each kind's one and many, both written (block 35, section 4c: a singular is never a letter cut off).
    for kind, one, many in ((VISTA, "vista", "vistas"), (LANDMARK, "landmark", "landmarks"),
                            (MASTERY, "mastery point", "mastery points"), (SECTOR, "sector", "sectors"),
                            (HEART, "heart", "hearts"), (HERO, "hero challenge", "hero challenges"),
                            (ADVENTURE, "adventure", "adventures")):
        n = counts.get(kind, 0)
        if n:
            rest.append(f"{n} {many if n != 1 else one}")
        elif kind in (HERO,):
            rest.append(f"{many}: none on this map")
    return {
        "title": PLACES, "source": PLACES_SOURCE,
        "waypoints": [{"name": p.name, "chat_link": p.chat_link}
                      for p in found.of(WAYPOINT)],
        "counts": rest,
    }


def timed_card(rows: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """"A Titanic Voyage · next at 17:20 · every 2 hours · at <waypoint>".

    The words the owner decided on 13 September: the game's clock, no
    durations, and nothing sounds.
    """
    rows = list(rows)
    return {"title": TIMED_HERE, "source": TIMED_SOURCE, "rows": rows,
            "empty": "" if rows else NOTHING_TIMED}


def wvw_card(rows: Iterable[Mapping[str, Any]] | None) -> dict[str, Any]:
    """The objectives on a WvW map, or the board's sentence on a PvE one."""
    if rows is None:
        return {"title": WVW, "rows": [], "empty": NOT_WVW, "source": WVW_SOURCE}
    rows = list(rows)
    return {"title": WVW, "rows": rows, "empty": "" if rows else NOTHING_TIMED,
            "source": WVW_SOURCE}


def pin_card(pin: Mapping[str, Any] | None, showing: Any = None) -> dict[str, Any]:
    """The one pin, where it is, and how to get to it.

    One at a time: a second click on another chip moves it, and a click on the
    pin's own line clears it.
    """
    if not pin:
        return {"title": PIN, "name": "", "line": NO_PIN, "elsewhere": "", "clear": "",
                "source": PIN_SOURCE}
    name = str(pin.get("name") or "")
    where = str(pin.get("from") or "")
    line = f"placed when you clicked its chip on the Command Center ({where})" if where else \
        "placed from the Command Center"
    elsewhere = ""
    if showing is not None and pin.get("map_id") not in (None, showing.id):
        elsewhere = f"pin on {pin.get('map_name') or 'another map'} · show"
    return {"title": PIN, "name": name, "line": f"{line} · one pin at a time",
            "elsewhere": elsewhere, "clear": "clear the pin", "source": PIN_SOURCE,
            "chat_link": str(pin.get("chat_link") or ""),
            "map_id": pin.get("map_id"), "map_name": pin.get("map_name") or ""}


def follow_card(away: bool) -> dict[str, Any]:
    """The "follow me" control, and whether it is there at all.

    Shown only while the map on the screen is not the map he is on: with
    nothing to go back from there is nothing to press, and with no position
    received yet there is nowhere to go back to.
    """
    return {"show": bool(away), "words": FOLLOW, "why": FOLLOW_WHY}


def length_words(seconds: float) -> str:
    """"about 2 min on foot", or "under a minute on foot"."""
    from ..trails import minutes_on_foot

    minutes = minutes_on_foot(seconds)
    return LENGTH_SHORT if minutes <= 1 else LENGTH.format(minutes=minutes)


def trail_row(trail: Any, *, machine_names: bool = True) -> dict[str, Any]:
    """One trail as the window draws it and as its row reads.

    "6 points · drawn by clicking on CHINO-DESKTOP, 18 Sep 14:20" - what it is,
    how it was made, where and when, which is everything a row of his needs to
    say before the length and the waypoint go beside it.
    """
    made = DRAWN_BY.get(trail.made_by, trail.made_by)
    where = trail.changed_on if machine_names else ""
    when = _day_and_clock(trail.changed_at)
    said = f"{len(trail.points):,} point{'' if len(trail.points) == 1 else 's'} · {made}"
    if where:
        said += f" on {where}"
    if when:
        said += f", {when}"
    return {
        "id": trail.id, "name": trail.name, "colour": trail.colour,
        "points": [[x, y] for x, y in trail.points],
        "stops": [s.to_dict() for s in trail.stops],
        "loop": bool(trail.loop), "numbers": bool(trail.numbers), "shown": bool(trail.shown),
        "made_by": trail.made_by, "line": said,
    }


def with_its_length(row: dict[str, Any], trail: Any, units_per_pixel: float,
                    waypoint: Any = None) -> dict[str, Any]:
    """The row, and the two things beside it: how long a walk it is, and where
    it starts from."""
    row["length"] = length_words(trail.seconds(units_per_pixel))
    row["start"] = ({"words": START.format(name=waypoint.name), "name": waypoint.name,
                     "chat_link": getattr(waypoint, "chat_link", "")}
                    if waypoint is not None else None)
    return row


def _day_and_clock(stamp: Any) -> str:
    """"18 Sep 14:20" in his own clock, or ""."""
    text = str(stamp or "").strip().replace("Z", "+00:00")
    if not text:
        return ""
    try:
        at = _dt.datetime.fromisoformat(text)
    except ValueError:
        return ""
    if at.tzinfo is None:
        at = at.replace(tzinfo=_dt.timezone.utc)
    local = at.astimezone()
    return f"{local.day} {local:%b} {local:%H:%M}"


def trails_card(rows: Iterable[Mapping[str, Any]], *, colours: Iterable[str] = (),
                playing_here: bool = False, units_per_pixel: float = 0.0) -> dict[str, Any]:
    """The Trails card: his trails of the map on screen, and the toolbar's words."""
    from ..trails import UNITS_PER_SECOND

    rows = list(rows)
    return {
        "title": TRAILS, "source": TRAILS_SOURCE, "rows": rows,
        "empty": "" if rows else NO_TRAILS,
        "colours": list(colours),
        # What the toolbar needs to say the length of a trail he has not saved:
        # the map's own units per continent pixel, which is 24 on Queensdale and
        # 12 on Mistlock Sanctuary, and the game's own running speed.
        "units_per_pixel": float(units_per_pixel),
        "units_per_second": UNITS_PER_SECOND,
        "words": {"draw": DRAW, "record": RECORD, "undo": UNDO, "reverse": REVERSE,
                  "loop": LOOP, "numbers": NUMBERS, "erase": ERASE, "save": SAVE,
                  "mark": MARK_A_STOP, "name": NAME_BOX, "hint": DRAW_HINT,
                  "stop": RECORDING, "recording_hint": RECORDING_HINT,
                  "stop_name": STOP_NAME, "stop_note": STOP_NOTE,
                  "left_the_map": LEFT_THE_MAP, "delete_asks": DELETE_ASKS,
                  "erase_nothing": ERASE_NOTHING,
                  "rename": RENAME, "delete": DELETE, "shown": SHOWN, "hidden": HIDDEN,
                  "length": LENGTH, "length_short": LENGTH_SHORT},
        # "Record a trail" is greyed where the game is not running: the position
        # only reaches the PC the game runs on (block 8, section 3).
        "can_record": bool(playing_here),
        "why_not_record": "" if playing_here else NOT_PLAYING_HERE,
    }


def panel(**parts: Any) -> dict[str, Any]:
    """The Command Center's 320-pixel square, and the lines under it."""
    return {"title": TITLE, "subline": SUBLINE, "button": BUTTON, **parts}


__all__ = ["TITLE", "SUBLINE", "BUTTON", "WINDOW_TITLE", "CARDS", "THIS_MAP", "YOUR_POSITION", "PICTURE_ON_ITS_WAY",
           "EVERY_WAYPOINT_IS_YOURS", "EVERY_WAYPOINT_WHY", "unlocked_row", "WAY_TITLE", "WAY_TITLE_NO_TARGET", "way_line",
           "TIMED_HERE", "PLACES", "WVW", "PIN", "THIS_MAP_SOURCE", "THIS_MAP_SOURCE_WIKI",
           "THIS_MAP_SOURCE_WIKI_UNFITTED", "PLACES_SOURCE",
           "TIMED_SOURCE", "WVW_SOURCE", "PIN_SOURCE", "FROM_THE_GAME_SOURCE",
           "NO_POSITION", "NOTHING_LIVE",
           "NOTHING_LIVE_EVER", "nothing_live", "NOT_WVW", "NOTHING_TIMED",
           "NO_PIN", "NO_MAP", "POSITION_SOURCE", "position_card",
           "BECAUSE_POSITION", "BECAUSE_DROP", "BECAUSE_PIN",
           "BECAUSE_CHOSEN", "FOLLOW", "FOLLOW_WHY", "follow_card", "this_map", "drop_words", "places_card", "timed_card", "wvw_card",
           "pin_card", "panel",
           "TRAILS", "TRAILS_SOURCE", "DRAW", "RECORD", "UNDO", "REVERSE", "LOOP", "NUMBERS",
           "ERASE", "SAVE", "MARK_A_STOP", "NAME_BOX", "DRAW_HINT", "RECORDING",
           "RECORDING_HINT", "LEFT_THE_MAP", "NOT_PLAYING_HERE", "STOP_NAME", "STOP_NOTE",
           "NO_TRAILS", "DRAWN_BY", "DELETE_ASKS", "trail_row", "trails_card",
           "LENGTH", "LENGTH_SHORT", "START", "RENAME", "DELETE", "SHOWN", "HIDDEN",
           "length_words", "with_its_length"]
