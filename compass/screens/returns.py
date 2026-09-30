"""The Diminishing returns tab, in the approved pages' words (block DR1, sections 4 and 5).

THE WORDS ARE THE PAGES' EXACTLY: prompts/mockups/diminishing-returns-picture/p1.html, p1b.html,
p2.html, p3.html, p4.html and dr.js as they stood at the fifth pass (approved 28 Sep 19:5x), their
rules in the fourth pass's words and the fifth pass's sums, and his decision of 19:45 (the "By map"
table lists the paying maps only).  Every word is written here and comes down in the payload; the
page (compass/web/returns.js) arranges them.

A sentence names Karmic Retribution or Karma by a marker the page draws as the name with its icon,
exactly as the product draws an item - "{KR}" for "Karmic Retribution [icon]", "{karma}" and
"{Karma}" for the currency - and a cell whose parts the page draws in spans of their own is a list
of parts: plain text, or {"t": text, "c": the span's class}.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Mapping, Sequence

from ..everywhere import (NO_KILL_COUNTED_YET, NO_KILL_COUNTS, NO_KILL_OF_YOURS, NO_KILLS_OR_POSITIONS,
                          NO_POSITION_FOR_THE_MAP, NO_SPECIES_NAME)
from ..words import counted
from ..karma.study import (BAR_PX_PER_PCT, CREATURES_SHOWN, RUN_GAP_SECONDS, TABLE_SHOWN, Study, day_hhmm,
                           day_only)

TITLE = "Diminishing returns"
SUBLINE = ("How much your kills are paying right now, going by how much {KR}they drop. "
           "Worked out on this PC while you play.")
FRESH = "Full is about one drop for each kill, before the rate wears down."
CAPTION = "This run, 25 kills at a time"
TABLE_SUBLINE = ("Every character that has had {KR}drop, or has killed anything since {since}: how its last run "
                 "ended and what it has done since.")
#: ...with no kill count on any record: never an empty date (block 36, section 4; the check of cef1e4f, Finding 13:
#: "... or has killed anything since : how its last run ended ...").
TABLE_SUBLINE_NO_KILLS = "Every character that has had {KR}drop: how its last run ended and what it has done since."
TABLE_HEADERS = ("Character", "Last run", "How it ended", "The whole run", "Since then")
DOT = " · "


def num(n: Any) -> str:
    """Thousands separators everywhere (1,390; 28,844)."""
    return f"{int(n):,}"


def kills(n: Any) -> str:
    """"1 kill", "2 kills", "1,390 kills": every count of one singular (block DR2, section 3)."""
    return counted(int(n), "kill")


def _moment_words(t: float) -> str:
    return day_hhmm(t)


# ---------------------------------------------------------------- the top panel --

def bars(blocks: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The bars of a run, one scale everywhere: each block's percent, the height it is drawn at (a
    block still filling at its share of 25), its label and its hover."""
    out = []
    for b in blocks:
        filling = bool(b["filling"])
        out.append({"pct": b["pct"], "drawn": b["pct_of_25"] if filling else b["pct"], "filling": filling,
                    "zero": not filling and b["pct"] == 0,
                    "label": f"{b['n']} of 25 so far" if filling else f"{b['pct']}%",
                    "title": (f"kill {b['first']}" if b["first"] == b["last"] else f"kills {b['first']} to {b['last']}")
                             + f": {b['kr']} Karmic Retribution, {b['pct']}% of full"})
    return out


def the_map_line(character: str, at_map: str, pays: bool) -> str:
    """"You are Roba Vieja on Sandswept Isles. This map drops Karmic Retribution." - ``at_map`` the map
    with the word its kind asks for (block DR2, section 4)."""
    return f"You are {character} {at_map}. This map drops {'' if pays else 'no '}{{KR}}."


def farming(d: Mapping[str, Any]) -> dict[str, Any]:
    """P1: the tab while he farms - one character's run on a map that drops Karmic Retribution."""
    head = (f"Your {kills(d['n_kills_if_under25'])} so far dropped " if d["under25"]
            else "Your last 25 kills dropped ")
    karma = (f"{num(d['double_clicked'])} double-clicked so far, for {num(d['totals_karma'])} {{karma}}."
             if d["double_clicked"] else
             f"None double-clicked yet; each one gives {num(d['kr_item_karma'] or 0)} {{karma}}.")
    drawn = bars(d["blocks"])
    return {"state": "farming", "head": True, "live": True,
            "line": the_map_line(d["character"], d["map_at"], d["map_gives_kr"]),
            "headline": f"{head}{num(d['headline_kr'])} {{KR}}. That is {d['headline_pct']}% of full.",
            "fresh": FRESH, "caption": CAPTION, "bars": drawn,
            "area_pct": max((b["pct"] for b in d["blocks"]), default=0), "px_per_pct": BAR_PX_PER_PCT,
            "totals": f"This run started at {d['run_start_hhmm']}: {kills(d['totals_kills'])}, "
                      f"{num(d['totals_kr'])} {{KR}}. {karma}",
            "before": d["before_sentence"] or ""}


def between(d: Mapping[str, Any]) -> dict[str, Any]:
    """P1b: the character between runs - where it stands, how long, and its last run."""
    from ..karma.study import dur_words

    said: dict[str, Any] = {"state": "between", "head": True, "live": True}
    if d.get("map") is not None:
        said["line"] = the_map_line(d["character"], d["map_at"], d["map_gives_kr"])
        tail = (", fighting." if d["kills_here"] else ", without fighting.") if d["fights_known"] else "."
        said["here"] = f"Logged in here for {dur_words(d['logged_in_minutes_exact'])} so far{tail}"
    if d.get("last_run_start_dh"):
        last = (f"Its {kills(d['last_run_n_kills_if_under25'])} dropped " if d["last_run_under25"]
                else "Its last 25 kills dropped ")
        said["last_run"] = (f"Last run: {d['last_run_start_dh']} {d['last_run_map_at']}. "
                            f"{last}{num(d['last_run_headline_kr'])} {{KR}}, {d['last_run_headline_pct']}% of full.")
    return said


def top(study: Study, now: float) -> dict[str, Any]:
    """The top of the tab in its three states: farming on a map that drops Karmic Retribution (P1),
    logged in elsewhere or between runs (P1b), not in the game (P2: one muted line, no heading)."""
    on = study.character_on_now(now)
    if on is None:
        return {"state": "none", "head": True, "live": False}
    character = on["character"]
    if not on["live"]:
        return {"state": "out", "head": False, "live": False,
                "line": f"You are not in the game. Last seen {day_hhmm(on['t'])} as {character} "
                        f"{study.at_map(on['map_id'])}."}
    runs = study.runs_for(character, 0, now + 0.5)
    last = runs[-1] if runs else None
    if last is not None and now - last["end"] <= RUN_GAP_SECONDS and on["map_id"] == last["map_id"]:
        return farming(study.panel_data(character, last, now))
    return between(study.between_runs(character, now))


# ---------------------------------------------------------------- the characters table --

def table_row(r: Mapping[str, Any]) -> dict[str, Any]:
    if r["no_kill_data"]:
        if r["kind"] == "no_kr_kills":
            cell: list[Any] = [f"{kills(r['kills_since_addon'])} since {r['addon_since_day']}, all on maps that drop "
                               f"no {{KR}}. No run to show."]
        else:
            head = f"Last {{KR}}{r['last_kr_day_hhmm']}{DOT}{num(r['kr_ever'])} ever"
            if r["kind"] == "old_kr_new_kills":
                cell = [f"{head}{DOT}{kills(r['kills_since_addon'])} since {r['addon_since_day']}, none on a map "
                        f"that drops {{KR}}."]
            elif r["kind"] == "kr_before_kill_counts":
                cell = [f"{head} ", {"t": NO_KILL_COUNTS.format(day=r["kill_counts_from_day"]), "c": "notknown"}]
            elif r["kind"] == "kr_no_kills_or_positions":
                # Its drops since kills were counted had no kill and no position around them (block
                # DR2, section 2) - never "not counted before 23 Sep" for a drop after it.
                cell = [f"{head} ", {"t": NO_KILLS_OR_POSITIONS, "c": "notknown"}]
            else:
                # A drop a position places, with no kill of his around it (block 34, section 2).
                cell = [f"{head} ", {"t": NO_KILL_OF_YOURS, "c": "notknown"}]
        return {"character": r["character"], "run": False, "cell": cell}
    ended = (f"Only {kills(r['n_kills_if_under25'])}: " if r["under25"] else "Last 25 kills: ")
    return {"character": r["character"], "run": True,
            "last": f"{r['last_run_day_hhmm']}{DOT}{r['last_run_map']}",
            "ended": [f"{ended}{num(r['ended_kr'])} {{KR}}, ", {"t": f"{r['ended_pct']}% of full", "c": "nowrap"}],
            "whole": [f"{kills(r['run_kills'])}{DOT}", {"t": f"{num(r['run_kr'])} {{KR}}", "c": "keep"}],
            "since": [r["since_plain"], r["since_detail"]]}


def table(study: Study, now: float) -> dict[str, Any]:
    """Every character with a drop ever or a kill since the add-on's first day: how its last run
    ended and what it has done since - at most eight rows, the rest in a fold that opens in place."""
    rows = [table_row(r) for r in study.table_rows(now)]
    since = study.kill_counts_since
    return {"subline": (TABLE_SUBLINE.format(KR="{KR}", since=day_hhmm(since)) if since is not None
                        else TABLE_SUBLINE_NO_KILLS.format(KR="{KR}")),
            "headers": list(TABLE_HEADERS), "rows": rows, "shown": TABLE_SHOWN,
            "fold": more(len(rows) - TABLE_SHOWN, "character") if len(rows) > TABLE_SHOWN else ""}


def more(n: int, what: str) -> str:
    """"N more characters" (the fourth pass's words), "1 more character" for one."""
    return f"{num(n)} more {what}{'' if n == 1 else 's'}"


# ---------------------------------------------------------------- the icons --

def icons(study: Study) -> dict[str, Any]:
    """Karmic Retribution as the product draws an item (its icon, its rarity border) and Karma as the
    Drops tab draws a currency."""
    item = study.reference.kr_item()
    karma = study.reference.karma_currency()
    return {"kr": {"item_id": item.get("id"), "name": item.get("name") or "", "icon": item.get("icon") or "",
                   "rarity": item.get("rarity") or ""},
            "karma": {"currency_id": karma.get("id"), "name": karma.get("name") or "", "icon": karma.get("icon") or "",
                      "currency": True}}


def page(study: Study, now: float | None = None) -> dict[str, Any]:
    """The whole tab: its heading, the top panel, the characters table, and under it "By map" and
    "By creature" (section 5).

    With no kill count on any record - between an install and the saved-logs import or the add-on's
    first day file - there is no run to show: the tab is its heading and ONE sentence, no table, no
    empty boxes (block 35, section 7a; it answered 500 and drew two empty boxes)."""
    now = _dt.datetime.now().timestamp() if now is None else now
    if not study.kills_counted():
        return {"title": TITLE, "subline": SUBLINE, "icons": icons(study), "empty": NO_KILL_COUNTED_YET,
                "top": {"state": "empty", "head": True, "live": False}, "table": None,
                "by_map": None, "by_creature": None, "as_of": now}
    said = {"title": TITLE, "subline": SUBLINE, "icons": icons(study), "top": top(study, now),
            "table": table(study, now), "as_of": now}
    said.update(by_map_and_creature(study, now))
    return said


# ---------------------------------------------------------------- by map, by creature (P4) --

BY_MAP = "By map"
BY_MAP_SUBLINE = "All your characters since {since} ({names}): {kills}, {kr} {{KR}}."
BY_MAP_HEADERS = ("Map", "Kills", "{KR}", "Drops for each kill", "{Karma}for each hour of runs")
NO_RUNS = "no runs"
UNTIED = ("{n} {{KR}}dropped too long before the next kill to be tied to it. They count for the map but for no "
          "creature.")
#: ...and for one (block DR2, section 3).
UNTIED_ONE = "1 {KR}dropped too long before the next kill to be tied to it. It counts for the map but for no creature."
NO_KARMA_YET = "No karma yet: none of them has been double-clicked. Each one gives {karma} {{karma}}."
BY_CREATURE = "By creature"
BY_CREATURE_SUBLINE = "Kills counted by the add-on since {since}: {kills}, {kr} {{KR}}tied to a kill."
BY_CREATURE_HEADERS = ("Creature", "Kills", "{KR}", "Drops for each kill")
NO_SPECIES_ONE = "1 kill, {names}, came without a species number, so it is not in this list."
NO_SPECIES_MANY = "{n} kills came without a species number, so they are not in this list."


def percent(x: float) -> str:
    """A share as the pages round it: to the nearest whole percent, a half up."""
    import math

    return f"{int(math.floor(float(x) * 100 + 0.5))}%"


def creature_name(c: Mapping[str, Any]) -> list[Any]:
    """ArcDPS's real name first, then the add-on's; a species neither names by its number; two
    creatures of one name told apart by their numbers."""
    if c["unnamed"]:
        return [f"species {c['species']} ", {"t": NO_SPECIES_NAME, "c": "muted"}]
    if c["show_id"]:
        return [f"{c['name']} ", {"t": str(c["species"]), "c": "muted"}]
    return [str(c["name"])]


def by_map_and_creature(study: Study, now: float) -> dict[str, Any]:
    """P4: every character since the add-on's first day, by map - the maps that pay only (his
    decision of 28 Sep 19:45) - and by creature, the fold opening in place."""
    d = study.by_map_and_creature(now)
    if not d["since"]:
        return {}
    t = d["totals"]
    paying = [m for m in d["by_map"] if m["map_gives_kr"]]
    run_maps = [m for m in d["by_map"] if m["has_runs"]]
    notes = []
    if t["kr_placeless"]:
        # The drops no position places on a map: in neither the line nor the rows (block DR2, 2).
        notes.append(NO_POSITION_FOR_THE_MAP.format(n=num(t["kr_placeless"]), kr="{KR}"))
    if t["kr_unmatched"]:
        notes.append(UNTIED_ONE if t["kr_unmatched"] == 1 else UNTIED.format(n=num(t["kr_unmatched"])))
    if run_maps and all(m["run_karma"] == 0 for m in run_maps):
        notes.append(NO_KARMA_YET.format(karma=num(d["kr_item_karma"] or 0)))
    by_map = {"title": BY_MAP,
              "subline": BY_MAP_SUBLINE.format(since=d["since"], names=", ".join(d["characters"]),
                                               kills=kills(t["kills"]), kr=num(t["kr_all"])),
              "headers": list(BY_MAP_HEADERS),
              "rows": [{"map": m["map"], "kills": num(m["kills"]), "kr": num(m["kr"]), "per": percent(m["per_kill"]),
                        "karma": num(m["karma_per_hour"]) if m["has_runs"] else {"t": NO_RUNS, "c": "muted"}}
                       for m in paying],
              "notes": notes}
    rows = [{"name": creature_name(c), "kills": num(c["kills"]), "kr": num(c["kr"]), "per": percent(c["per_kill"])}
            for c in d["by_creature"]]
    notes = []
    if t["no_species_kills"]:
        notes.append(NO_SPECIES_ONE.format(names=", ".join(d["no_species_names"])) if t["no_species_kills"] == 1
                     else NO_SPECIES_MANY.format(n=num(t["no_species_kills"])))
    by_creature = {"title": BY_CREATURE,
                   "subline": BY_CREATURE_SUBLINE.format(since=d["since"], kills=kills(t["creature_kills"]),
                                                         kr=num(t["creature_kr"])),
                   "headers": list(BY_CREATURE_HEADERS), "rows": rows, "shown": CREATURES_SHOWN,
                   "fold": more(len(rows) - CREATURES_SHOWN, "creature") if len(rows) > CREATURES_SHOWN else "",
                   "notes": notes}
    return {"by_map": by_map, "by_creature": by_creature}


# ---------------------------------------------------------------- one character's runs (P3) --

RUNS_SUBLINE = ("{n} newest first. A run is one stretch of kills on a map that drops {{KR}}, with no break longer "
                "than 10 minutes.")
RUNS_HEADERS = ("When", "Map", "Before it", "Kills", "{KR}", "First 25", "Last 25", "25 kills at a time")
FROM_THE_LOGS = ("This run is from before {since}, so its kills come from the ArcDPS saved logs, which count only "
                 "the creatures on your ArcDPS list.")


def character_page(study: Study, name: str, now: float | None = None) -> dict[str, Any]:
    """P3: one character's runs, newest first - its "before it", its first and last 25 kills, and its
    blocks of 25 on the one scale; the saved logs' note under a run from before the add-on."""
    now = _dt.datetime.now().timestamp() if now is None else now
    found = study.record_name(name) or name
    d = study.character_runs(found, now)
    since = study.addon_since
    runs = []
    for r in d["runs"]:
        run = {"when": f"{r['start_day_hhmm']}-{r['end_hhmm']}", "map": r["map"],
               "before": [r["before_plain"], r["before_detail"]], "kills": num(r["n_kills"]), "kr": num(r["kr_total"]),
               "bars": bars(r["blocks"])}
        if r["under25"]:
            run["small"] = r["small_run_text"]
        else:
            run["first"], run["last"] = f"{r['first25_pct']}%", f"{r['last25_pct']}%"
        if r["before_addon_cutover"] and since is not None:
            run["note"] = FROM_THE_LOGS.format(since=day_hhmm(since))
        runs.append(run)
    area = max((b["pct"] for r in d["runs"] for b in r["blocks"]), default=0)
    n = d["n_runs"]
    return {"character": found, "title": found,
            "subline": RUNS_SUBLINE.format(n=f"{num(n)} run{'' if n == 1 else 's'},"),
            "headers": list(RUNS_HEADERS), "runs": runs, "area_pct": area, "px_per_pct": BAR_PX_PER_PCT,
            "icons": icons(study), "as_of": now}


__all__ = ["TITLE", "SUBLINE", "FRESH", "CAPTION", "TABLE_SUBLINE", "TABLE_SUBLINE_NO_KILLS", "TABLE_HEADERS", "page",
           "top", "table",
           "table_row", "farming", "between", "bars", "icons", "num", "kills", "more", "percent", "creature_name",
           "by_map_and_creature", "character_page", "NO_SPECIES_NAME", "CREATURES_SHOWN"]
