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

from ..everywhere import NO_KILL_COUNTS, NO_SPECIES_NAME
from ..karma.study import (BAR_PX_PER_PCT, CREATURES_SHOWN, RUN_GAP_SECONDS, TABLE_SHOWN, Study, day_hhmm,
                           day_only, prep)

TITLE = "Diminishing returns"
SUBLINE = ("How much your kills are paying right now, going by how much {KR}they drop. "
           "Worked out on this PC while you play.")
FRESH = "Full is about one drop for each kill, before the rate wears down."
CAPTION = "This run, 25 kills at a time"
TABLE_SUBLINE = ("Every character that has had {KR}drop, or has killed anything since {since}: how its last run "
                 "ended and what it has done since.")
TABLE_HEADERS = ("Character", "Last run", "How it ended", "The whole run", "Since then")
DOT = " · "


def num(n: Any) -> str:
    """Thousands separators everywhere (1,390; 28,844)."""
    return f"{int(n):,}"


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
                    "title": f"kills {b['first']} to {b['last']}: {b['kr']} Karmic Retribution, {b['pct']}% of full"})
    return out


def the_map_line(character: str, map_name: str, pays: bool) -> str:
    return f"You are {character} {prep(map_name)} {map_name}. This map drops {'' if pays else 'no '}{{KR}}."


def farming(d: Mapping[str, Any]) -> dict[str, Any]:
    """P1: the tab while he farms - one character's run on a map that drops Karmic Retribution."""
    head = (f"Your {num(d['n_kills_if_under25'])} kills so far dropped " if d["under25"]
            else "Your last 25 kills dropped ")
    karma = (f"{num(d['double_clicked'])} double-clicked so far, for {num(d['totals_karma'])} {{karma}}."
             if d["double_clicked"] else
             f"None double-clicked yet; each one gives {num(d['kr_item_karma'] or 0)} {{karma}}.")
    drawn = bars(d["blocks"])
    return {"state": "farming", "head": True, "live": True,
            "line": the_map_line(d["character"], d["map"], d["map_gives_kr"]),
            "headline": f"{head}{num(d['headline_kr'])} {{KR}}. That is {d['headline_pct']}% of full.",
            "fresh": FRESH, "caption": CAPTION, "bars": drawn,
            "area_pct": max((b["pct"] for b in d["blocks"]), default=0), "px_per_pct": BAR_PX_PER_PCT,
            "totals": f"This run started at {d['run_start_hhmm']}: {num(d['totals_kills'])} kills, "
                      f"{num(d['totals_kr'])} {{KR}}. {karma}",
            "before": d["before_sentence"] or ""}


def between(d: Mapping[str, Any]) -> dict[str, Any]:
    """P1b: the character between runs - where it stands, how long, and its last run."""
    from ..karma.study import dur_words

    said: dict[str, Any] = {"state": "between", "head": True, "live": True}
    if d.get("map") is not None:
        said["line"] = the_map_line(d["character"], d["map"], d["map_gives_kr"])
        tail = (", fighting." if d["kills_here"] else ", without fighting.") if d["fights_known"] else "."
        said["here"] = f"Logged in here for {dur_words(d['logged_in_minutes_exact'])} so far{tail}"
    if d.get("last_run_start_dh"):
        last = (f"Its {num(d['last_run_n_kills_if_under25'])} kills dropped " if d["last_run_under25"]
                else "Its last 25 kills dropped ")
        said["last_run"] = (f"Last run: {d['last_run_start_dh']} {prep(d['last_run_map'])} {d['last_run_map']}. "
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
        name = study.map_name(on["map_id"])
        return {"state": "out", "head": False, "live": False,
                "line": f"You are not in the game. Last seen {day_hhmm(on['t'])} as {character} {prep(name)} {name}."}
    runs = study.runs_for(character, 0, now + 0.5)
    last = runs[-1] if runs else None
    if last is not None and now - last["end"] <= RUN_GAP_SECONDS and on["map_id"] == last["map_id"]:
        return farming(study.panel_data(character, last, now))
    return between(study.between_runs(character, now))


# ---------------------------------------------------------------- the characters table --

def table_row(r: Mapping[str, Any]) -> dict[str, Any]:
    if r["no_kill_data"]:
        if r["kind"] == "no_kr_kills":
            cell: list[Any] = [f"{num(r['kills_since_addon'])} kills since {r['addon_since_day']}, all on maps that drop "
                               f"no {{KR}}. No run to show."]
        else:
            head = f"Last {{KR}}{r['last_kr_day_hhmm']}{DOT}{num(r['kr_ever'])} ever"
            if r["kind"] == "old_kr_new_kills":
                cell = [f"{head}{DOT}{num(r['kills_since_addon'])} kills since {r['addon_since_day']}, none on a map "
                        f"that drops {{KR}}."]
            else:
                cell = [f"{head} ", {"t": NO_KILL_COUNTS.format(day=r["kill_counts_from_day"]), "c": "notknown"}]
        return {"character": r["character"], "run": False, "cell": cell}
    ended = (f"Only {num(r['n_kills_if_under25'])} kills: " if r["under25"] else "Last 25 kills: ")
    return {"character": r["character"], "run": True,
            "last": f"{r['last_run_day_hhmm']}{DOT}{r['last_run_map']}",
            "ended": [f"{ended}{num(r['ended_kr'])} {{KR}}, ", {"t": f"{r['ended_pct']}% of full", "c": "nowrap"}],
            "whole": [f"{num(r['run_kills'])} kills{DOT}", {"t": f"{num(r['run_kr'])} {{KR}}", "c": "keep"}],
            "since": [r["since_plain"], r["since_detail"]]}


def table(study: Study, now: float) -> dict[str, Any]:
    """Every character with a drop ever or a kill since the add-on's first day: how its last run
    ended and what it has done since - at most eight rows, the rest in a fold that opens in place."""
    rows = [table_row(r) for r in study.table_rows(now)]
    since = study.addon_since
    return {"subline": TABLE_SUBLINE.format(KR="{KR}", since=day_hhmm(since) if since is not None else ""),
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
    "By creature" (section 5)."""
    now = _dt.datetime.now().timestamp() if now is None else now
    said = {"title": TITLE, "subline": SUBLINE, "icons": icons(study), "top": top(study, now),
            "table": table(study, now), "as_of": now}
    said.update(by_map_and_creature(study, now))
    return said


def by_map_and_creature(study: Study, now: float) -> dict[str, Any]:
    """P4 - section 5 fills it."""
    return {}


__all__ = ["TITLE", "SUBLINE", "FRESH", "CAPTION", "TABLE_SUBLINE", "TABLE_HEADERS", "page", "top", "table",
           "table_row", "farming", "between", "bars", "icons", "num", "NO_SPECIES_NAME", "CREATURES_SHOWN"]
