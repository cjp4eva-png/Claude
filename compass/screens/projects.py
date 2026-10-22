"""The Projects screen: a goal, everything it needs, and what to do next.

The layout is the owner's, from his design session on 2026-09-11, and is written
down in ``docs/projects-screen-layout.md``.  This module fills it in and nothing
more: it decides no shapes and invents no boxes.

It also prints the same plan as text, because a plan you can paste into a message
is worth having and because the printed form is what the tests read.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from ..graph.model import format_gold
from . import command
from ..projects import places, ways
from ..projects.model import PLAN_FOR, PRIORITIES, Project, ProjectStore
from ..projects.plan import COLUMNS, DONE, SHOWN, Line, Plan, is_a_reason
from ..projects.sharing import RULE, Overlap, Reservations
from .ages import when as price_age

#: How many project tabs the row shows before the rest fold into "+N more".
TABS = 10

#: The words under each summary box, which never change with the numbers.
UNDER_PROGRESS = "work done, out of work to do"
UNDER_SPEND = "cheapest routes, after what you hold"

PLAN_SUBTITLE = ("every requirement resolved to a step you can do; what to start now first, "
                 "then what is shut, then what you can do today with the longest job leading, "
                 "then what is waiting on the rest")
PLAN_FOOTNOTE = ("Blocked steps say what unblocks them.  Time gates count days across the whole "
                 "plan.")

#: Where the plans' money says how old it is, while the kept plans are served and
#: worked out again behind the screen (block 22, section 3b).  One sentence, kept
#: with the other time words: the Market's flips say it too (block 23, section 2).
from .ages import AS_OF_AGAIN  # noqa: E402

#: The plan table's money cell for a line nothing prices (block 51, section 1).
#: The column is narrow: "not priced: nothing on this plan has a gold figure"
#: wrapped on three lines there, so the cell says this much and the whole
#: sentence, its reason with it, goes on the cell's hover.
NOT_PRICED_CELL = "not priced"


def _money_cell(line: Line) -> tuple[str, str]:
    """The money cell's words and its hover, as the plan's table shows them.

    A line whose get is a reason ("not priced: <why>") shows "not priced" and
    carries the whole sentence on its hover - every such line, the goal's and
    any other.  A hover the line already has is kept when it holds the
    sentence ("waits on Gift of Stormy Skies; not priced: ..."), and is put in
    front of it when it says something else; one that is only the reason (a
    buy past the recorded top of the book) gives way to the sentence.
    """
    get, hover = line.get or "", line.get_hover or ""
    if not is_a_reason(get):
        return get, hover
    sentence = get.strip()
    if not hover or hover in sentence:
        hover = sentence
    elif sentence not in hover:
        hover = f"{hover}; {sentence}"
    return NOT_PRICED_CELL, hover


#: The account line beside the Refresh control in the plan panel's title row, on every PC (block 53, sections 3 and 5):
#: which PC read what the plans stand on and when, and how fresh the answer can be, whoever asks - pressing Refresh
#: twice in a minute reads the same bags twice.  "your account as read on CHINO-DESKTOP at 22:41; the game's API is
#: up to about five minutes behind the game, and the bank and material storage can take longer; next read at 22:51" /
#: "your account as read on DEDICATED-PC at 22:30, published 22:31; ...".  The bank and material storage: on 10 October
#: they listed his deposit three and a half to twelve and a half minutes after his bags dropped it (block 55, section 2;
#: his 408).
ACCOUNT_LINE = "your account as read on {pc} at {clock}"
ACCOUNT_PUBLISHED = ", published {clock}"
ACCOUNT_FLOOR = ("the game's API is up to about five minutes behind the game, and the bank and material storage can "
                 "take longer")
ACCOUNT_NEXT = "next read at {clock}"
ACCOUNT_NOT_READ = "your account has not been read yet"
#: The Refresh control on a PC whose settings hold no key (block 53, section 2).
NO_KEY_HERE = "no API key is set on this PC, so it cannot read the account"

def footnote(plan: Plan) -> str:
    """The line under the plan, finished with what is true of this plan.

    The board's own sentence ends by naming the wait: "16 days left, set by
    Druid Stone fragments, one per day, which is why that step is marked start
    now".  A plan with nothing to wait for stops at the general part.
    """
    summary = plan.summary
    if not summary.days_left:
        return PLAN_FOOTNOTE
    said = (f"{PLAN_FOOTNOTE[:-1]}: {summary.days_left:,} day"
            f"{'' if summary.days_left == 1 else 's'} left")
    if summary.days_set_by:
        said += f", set by {summary.days_set_by}"
    starts = next((line for line in plan.lines if line.start_now_days), None)
    if starts is not None:
        said += f", which is why {starts.step} is marked start now"
    return said + "."


@dataclass
class ProjectsView:
    """Everything the screen shows, in the order it shows it."""

    tabs: list[dict[str, Any]] = field(default_factory=list)
    folded: list[dict[str, Any]] = field(default_factory=list)
    open_project: str = ""
    header: dict[str, Any] = field(default_factory=dict)
    #: Making it against buying it, one line above the boxes.
    comparison: dict[str, Any] = field(default_factory=dict)
    summary: list[dict[str, Any]] = field(default_factory=list)
    columns: list[dict[str, Any]] = field(default_factory=list)
    lines: list[dict[str, Any]] = field(default_factory=list)
    shown: int = SHOWN
    total: int = 0
    shared: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    unconfirmed: list[str] = field(default_factory=list)
    empty: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "tabs": self.tabs, "folded": self.folded, "open": self.open_project,
            "header": self.header, "comparison": self.comparison,
            "summary": self.summary, "columns": self.columns,
            "lines": self.lines, "shown": self.shown, "total": self.total,
            "shared": self.shared, "notes": self.notes, "unconfirmed": self.unconfirmed,
            "empty": self.empty, "priorities": list(PRIORITIES),
            "plan_for_choices": list(PLAN_FOR),
        }


def _has_passkey(account: Any) -> bool:
    """The forge row's waypoint follows the same passkey the Do next line does."""
    if account is None:
        return False
    return any(account.owned_anywhere(key) > 0 for key in command.MISTLOCK_PASSKEYS)


def _steps(count: int) -> str:
    """``1 step`` / ``22 steps``.  Never "step(s)": nobody says that."""
    return f"{count:,} step" + ("" if count == 1 else "s")


def his_day(stamp: str | None, tz: _dt.tzinfo | None = None) -> str:
    """The day a project's stored moment (UTC, ISO) falls on by his PC's own calendar, "2026-10-14" - as every other
    clock Compass shows (block 58, section 4; his 431): a project added at 21:30 his clock (01:30 UTC the next day)
    started today, not tomorrow.  The stored moment is never changed; "" for none; a stamp that does not read keeps its
    first ten characters, as before.  ``tz``: a test's calendar; his PC's own when None."""
    if not stamp:
        return ""
    try:
        moment = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return str(stamp)[:10]
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    return moment.astimezone(tz).date().isoformat()


# ------------------------------------------------------------------- pieces --

def _tab(project: Project, plan: Plan | None, *, open_name: str) -> dict[str, Any]:
    done = plan.summary.steps_done if plan else 0
    total = plan.summary.steps_total if plan else 0
    return {
        "name": project.name, "priority": project.priority, "open": project.name == open_name,
        "done": project.done, "done_at": project.done_at,
        "label": project.name if not project.done else f"Done: {project.name}",
        "note": (f"finished {his_day(project.done_at)}" if project.done
                 else f"{project.priority}, {int(100 * (done / total)) if total else 0}%"),
    }


def _summary_boxes(plan: Plan, prices_from: str = "", now: Any = None,
                   working: bool = False, again_as_of: str = "") -> list[dict[str, Any]]:
    """The four boxes, in the design's order, each with what sets its number.

    Every one of them says where its number comes from, and says "not known"
    rather than showing a zero it has made up.
    """
    summary = plan.summary
    spend_sub = UNDER_SPEND
    if summary.vendors_text():
        spend_sub += f" \u00b7 {summary.vendors_text()}"
    # The note's own counts, in its words (block 52, section 2): "4 steps could not be priced" stood here
    # beside a note that said the four are paid in something other than gold.
    if summary.unpriced_words():
        spend_sub += f"; {summary.unpriced_words()}"
    # How old the money is.  Gold prices and currency rates together, the oldest
    # of the two, because a figure is only as fresh as the oldest thing under it.
    # While these plans are being worked out again, when they were (block 22, 3b).
    spend_sub += " · " + (AS_OF_AGAIN.format(clock=again_as_of) if again_as_of
                          else price_age(prices_from, now, working))

    # The plan's own words, shared with the Command Center's Do next (block 27, section 6).
    time_sub = summary.waiting_words() or "nothing in this plan has to wait for a reset"
    if summary.play_seconds:
        time_sub += "; play time is the sum of the steps"
    if summary.play_unmeasured:
        time_sub += (f"; {_steps(summary.play_unmeasured)} "
                     f"{'is' if summary.play_unmeasured == 1 else 'are'} open-ended and your pace "
                     f"has not been measured yet")

    # "nothing is blocked" was true of a plan holding a row nobody knew how to
    # get, which is what the fifth box is for (block 11, section 2).
    blocked_sub = summary.blocked_first or "the game stops nothing today"
    not_known_sub = summary.not_known_words() or "Compass knows a way for every step"
    return [
        {"key": "progress", "tint": "t3", "title": "Progress",
         "value": summary.progress_text(), "bar": round(summary.fraction, 4), "sub": UNDER_PROGRESS},
        {"key": "spend", "tint": "t1", "title": "Left to spend",
         "value": summary.spend_text(), "sub": spend_sub},
        {"key": "time", "tint": "t4", "title": "Time left",
         "value": summary.time_text(), "sub": time_sub},
        {"key": "blocked", "tint": "t5", "title": "Blocked",
         "value": summary.blocked_text(), "sub": blocked_sub},
        {"key": "not-known", "tint": "t6", "title": "Not known",
         "value": summary.not_known_text(), "sub": not_known_sub},
    ]


def _ways_of(line: Line) -> list[dict[str, Any]]:
    """The ways this line could be done, for its own fold.

    Worked out where the plan is built, not here: the way in use is the way the
    line is planned with, and a screen that worked it out a second time could
    disagree with the line it sits under.  Only where there is more than one: a
    line with a single road on record has nothing to fold, and a fold that opens
    onto one row is a fold that wasted his click.
    """
    return list(line.ways)


def _line_row(line: Line, ways_open: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    get, get_hover = _money_cell(line)
    return {
        "ways": list(ways_open),
        "ways_label": (f"{len(ways_open)} ways" if ways_open else ""),
        "ways_sub": (ways.fold_words(max(0, line.need - line.have),
                                     int((ways_open[0] or {}).get("of_many") or 0))
                     if ways_open else ""),
        "state": line.state, "kind": line.kind, "step": line.step, "item_id": line.item_id,
        # The game's own picture, drawn by the one shared control (block 11,
        # section 11).
        "icon": line.icon, "rarity": line.rarity, "currency_id": line.currency_id,
        "need": line.need, "have": line.have, "short": line.short,
        "get": get, "get_hover": get_hover, "time": line.time, "how": line.how,
        # The plan line's own words, whole, for a reader with no hover: the phone's answers (block 51, section 1).
        "get_whole": line.get,
        "start_now": line.start_now_days, "start_now_at": line.start_now_at,
        "start_now_because": line.start_now_because,
        "unblock": line.unblock, "chain_days": line.chain_days, "chain_from": line.chain_from,
        "other_ways": line.other_ways, "pinned": line.pinned, "taken_by": line.taken_by,
        "waypoints": line.waypoints,
        "group": line.group, "heading": line.heading,
        "achievement_id": line.achievement_id,
        "marked": line.marked, "can_tick": line.can_tick, "said_done_at": line.said_done_at,
        "unconfirmed": line.unconfirmed,
        "told_by": line.told_by, "disagrees": line.disagrees, "no_recipe": line.no_recipe,
        "explain": line.explain,
        "meta": line.meta, "meta_at": line.meta_at, "meta_waypoint": line.meta_waypoint,
        "chest_taken": line.chest_taken,
        "seen_in_game": line.seen_in_game,
    }


def _shared(overlaps: Sequence[Overlap], reservations: Reservations,
            store: ProjectStore | None = None, plans: Mapping[str, Plan] | None = None,
            forge_waypoint: str = "") -> dict[str, Any]:
    found = (places.shared_places(store, plans, forge_waypoint=forge_waypoint)
             if store is not None and plans is not None else [])
    return {
        "title": places.TITLE,
        "subtitle": places.SUBTITLE,
        "sentences": [o.sentence() for o in overlaps[:3]],
        "rule": RULE,
        "none": "no two projects want the same thing at the moment",
        "places": [p.to_dict() for p in found],
        "places_columns": [places.PLACES_TITLE, places.WHAT_FOR, places.PROJECTS],
        "places_none": places.NONE,
    }


# ------------------------------------------------------------------- build ---

def build(store: ProjectStore, plans: Mapping[str, Plan], reservations: Reservations,
          overlaps: Sequence[Overlap] = (), *, open_name: str = "",
          data: Any = None, account: Any = None,
          currencies: Mapping[int, Any] | None = None,
          prices_from: str = "", now: Any = None,
          pricing: bool = False, again_as_of: str = "") -> ProjectsView:
    """The whole screen for one open project."""
    view = ProjectsView()
    active = store.active
    if not store.projects:
        # No project to open a tab for.  Never "No projects yet" over a file that did not
        # read: that is what the screen said on 16 September with his five projects in a
        # copy beside it.  The words by the one judge of what the store holds, as Do next
        # and the gauges word theirs (block 28, section 3); a file that did not read whose
        # last whole copy holds projects shows those projects here.
        view.empty = (command.unread_words(store) if command.store_state(store) == command.STORE_UNREADABLE
                      else "No projects yet.  Use + New project and name a legendary, a collection, "
                           "a skin or an item, and its plan appears here.")
        return view

    open_name = open_name or (active[0].name if active else store.finished[0].name)
    view.open_project = open_name
    front, rest = active[:TABS], active[TABS:]
    view.tabs = [_tab(p, plans.get(p.name), open_name=open_name) for p in front]
    view.folded = ([_tab(p, plans.get(p.name), open_name=open_name) for p in rest]
                   + [_tab(p, None, open_name=open_name) for p in store.finished])

    project = store.get(open_name)
    plan = plans.get(open_name)
    if project is None or plan is None:
        view.empty = f"{open_name} is not one of your projects."
        return view

    view.header = {
        "name": project.name, "priority": project.priority,
        "plan_for": project.plan_for,
        "chip": project.priority.upper(),
        "what": _what_it_is(project),
        "started": his_day(project.started_at),
        "done": project.done, "done_at": his_day(project.done_at),
        "remove_asks": f"Remove {project.name}?",
    }
    view.comparison = {"text": plan.comparison.text(),
                       "making_gold": plan.comparison.making_gold,
                       "making_days": plan.comparison.making_days,
                       "buying_gold": plan.comparison.buying_gold,
                       "only_buying": plan.comparison.only_buying,
                       "only_making": plan.comparison.only_making}
    view.summary = _summary_boxes(plan, prices_from, now, pricing, again_as_of)
    view.columns = [{"key": c.key, "label": c.label, "width": c.width, "numeric": c.numeric}
                    for c in COLUMNS]
    view.lines = [_line_row(l, _ways_of(l)) for l in plan.lines]
    view.total = len(plan.lines)
    view.shown = SHOWN
    view.shared = _shared(overlaps, reservations, store, plans,
                          forge_waypoint=command.MISTLOCK_WAYPOINT if _has_passkey(account)
                          else command.TRADERS_FORUM_WAYPOINT)
    view.notes = list(plan.notes)
    view.unconfirmed = list(plan.unconfirmed)
    return view


def _what_it_is(project: Project) -> str:
    words = {"item": "item", "skin": "skin", "collection": "collection", "achievement": "achievement"}
    return words.get(project.kind, project.kind)


def subtitle(plan: Plan) -> str:
    """The muted sentence under the plan's title."""
    total = len(plan.lines)
    shown = min(total, SHOWN)
    if total <= SHOWN:
        return PLAN_SUBTITLE
    return f"{PLAN_SUBTITLE}; {shown} of {total} shown, the rest folded"


# ----------------------------------------------------------------- printing --

def print_plan(plan: Plan, *, width: int = 118) -> str:
    """The same plan as text, for pasting into a message or a note.

    Same columns, same order, same words - it is the screen without the colours,
    so that what the screen says can be checked without opening a window.
    """
    lines: list[str] = []
    summary = plan.summary
    lines.append(plan.title())
    lines.append("=" * min(width, len(plan.title())))
    lines.append(subtitle(plan))
    lines.append("")
    if plan.comparison.text():
        lines.append(f"  {plan.comparison.text()}")
        lines.append("")
    lines.append(f"  Progress        {summary.progress_text()}   ({UNDER_PROGRESS})")
    lines.append(f"  Left to spend   {summary.spend_text()}   ({UNDER_SPEND}"
                 + (f" \u00b7 {summary.vendors_text()}" if summary.vendors_text() else "") + ")")
    time_box = next((b for b in _summary_boxes(plan) if b["key"] == "time"), None)
    lines.append(f"  Time left       {summary.time_text()}"
                 + (f"   ({time_box['sub']})" if time_box else ""))
    lines.append(f"  Blocked         {summary.blocked_text()}"
                 + (f"   ({summary.blocked_first})" if summary.blocked_first else ""))
    lines.append(f"  Not known       {summary.not_known_text()}"
                 + (f"   ({summary.not_known_first})" if summary.not_known_first else ""))
    lines.append("")

    #: How wide each column may grow in the printed form.  The how-where-who
    #: column carries the vendor, the map and the waypoint code, so it gets the
    #: room the design gives it on screen.  The money column has no cap: it is
    #: as wide as its longest cell (block 52, section 5) - at 20 it cut "1 now:
    #: 250 Pinch of Stardust" to "1 now: 250 Pinch of", every cell's currency
    #: with it.
    caps = {"step": 30, "how": 62, "marked": 22, "time": 22}
    whole = ("get",)
    headers = [c.label or "state" for c in COLUMNS]
    widths = [max(len(headers[i]), *(len(_cell(l, c.key)) for l in plan.lines)) if plan.lines
              else len(headers[i]) for i, c in enumerate(COLUMNS)]
    widths = [w if c.key in whole else min(w, caps.get(c.key, 12)) for w, c in zip(widths, COLUMNS)]
    lines.append("  ".join(h[:w].ljust(w) for h, w in zip(headers, widths)))
    lines.append("  ".join("-" * w for w in widths))
    for line in plan.lines:
        cells = [_cell(line, c.key) for c in COLUMNS]
        lines.append("  ".join(text[:w].ljust(w) for text, w in zip(cells, widths)))

    if plan.notes:
        lines.append("")
        for note in plan.notes:
            lines.append(f"* {note}")
    # ...and, after them, the reason beside every "not priced" in the money column: one line per such step, in the
    # table's order, its whole sentence - what the screen's cell carries on hover (block 53, section 1(c)).  A
    # print has no hover; nothing when no cell says it.  With the notes' own bullet: a sentence under the table, never
    # a row of it.
    reasons = not_priced_reasons(plan)
    if reasons:
        if not plan.notes:
            lines.append("")
        lines.extend(f"* {reason}" for reason in reasons)
    if plan.unconfirmed:
        lines.append("")
        lines.append("Unconfirmed, so their lines say check in game: "
                     + ", ".join(plan.unconfirmed))
    lines.append("")
    lines.append(footnote(plan))
    return "\n".join(lines)


def not_priced_reasons(plan: Plan) -> list[str]:
    """"<step>: <the whole sentence>" for every line whose money cell says "not priced", in the table's order (block
    53, section 1(c)): the printed plan's stand-in for the screen's hover."""
    return [f"{line.step}: {(line.get or '').strip()}" for line in plan.lines if is_a_reason(line.get or "")]


def _cell(line: Line, key: str) -> str:
    if key == "get":
        # The money cell as the screen's table shows it (block 52, section 5): "not
        # priced" where the line has no price, the whole sentence in the note under
        # the table and on the screen's hover.
        return _money_cell(line)[0]
    text = line.cells()[key]
    if key == "how" and line.waypoints:
        text = f"{text}  {' '.join(line.waypoints)}".strip()
    if key == "step" and line.group:
        # Beneath its collection, in a table that has no other way to say so.
        text = f"  {text}"
    if key == "step" and line.start_now_days:
        text += f"  [START NOW - {line.start_now_days} DAYS]"
    if key == "step" and line.pinned:
        text += f"  [pinned {line.pinned}]"
    return text


__all__ = ["ProjectsView", "build", "print_plan", "subtitle", "footnote", "TABS",
           "PLAN_SUBTITLE", "PLAN_FOOTNOTE", "UNDER_PROGRESS", "UNDER_SPEND"]
