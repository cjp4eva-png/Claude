"""The Command Center: what to do next, and what today holds.

The Projects screen answers "what does this goal need".  This one answers the
question he actually asks when he sits down: *what do I do now*.  It reads the
same plan lines the Projects screen shows - never its own version of them - and
arranges them by two rules and one exception:

* every High project's ready work before every Medium project's before every
  Low project's.  A hard wall: no Medium line ever sits above a High one.
* within a project, the order of its own tab: what to start now first, then the
  longest job.
* the one exception: a line whose clock is already running - a start-now line -
  comes first whatever project it belongs to, because its clock runs whether he
  looks at the screen or not.  That line carries a clock mark so the exception
  is visible rather than mysterious.

And one shape rule: **one trip is one line**.  Six things bought from the same
vendor is one journey to that vendor, and the screen says so: "Buy 6 things from
Legendary Retired Commander Burn Razor", with the six behind "show the 6".  The
same for one Mystic Forge visit and one crafting station.

Every word on a line comes from the plan line it was built from.  Nothing here
invents a cost, a time or a place.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from ..projects import READY
from ..projects.model import PRIORITIES, Project, ProjectStore
from .ages import when as price_age
from ..forge import (FORGE_WHERE, MISTLOCK_PASSKEYS, MISTLOCK_WAYPOINT,
                     TRADERS_FORUM_WAYPOINT, forge_waypoint)
from ..projects.plan import earn_words  # noqa: F401 - the one place these words are built
from ..projects.plan import Line, Plan, what_shuts
from ..everywhere import NO_TIME, NO_TIMER, NOT_KNOWN_THINGS, no_time
from ..sources.estreya import next_window, when_words, where_words

#: How many actions the panel shows before the rest fold behind one control.
SHOWN = 6

#: The panel's own words, from the owner's board.
TITLE = "Do next"
SUBLINE = ("every High step before every Medium one; what to start now first, then what you can do "
           "today with the longest job leading; one trip is one line; a start-now line from any "
           "project comes first, the one exception to the wall")
COLUMNS: tuple[tuple[str, str], ...] = (("n", ""), ("project", "project"), ("what", "what"),
                                        ("time", "time"), ("marked", "marked done by"))
#: Where the rows go when there are none (block 27, section 6; his "5 yes to all four" of
#: 26 September 21:2x), in the pattern of the Projects screen's own sentence: "6 shown"
#: stood over an empty box on both PCs from the moment he removed his last project.
NO_PROJECTS = ("No projects yet.  Use + New project on the Projects screen and name a legendary, a "
               "collection, a skin or an item, and what to do next appears here.")
#: ...and with projects, none of whose steps is his to do now: the plans' own reasons.
NOTHING_TO_DO = "Nothing to do next: {why}"
EVERY_PROJECT_DONE = "every project is done"
#: The subline's count, where "6 shown" stood over nothing.
NOTHING_TO_SHOW_YET = "nothing to show yet"
NOTHING_TO_SHOW = "nothing to show"
VIEW_THE_REST = "view the rest"
PLAN_LINK = "plan ↗"
TICK = "☐ I did this in game"

#: What a group of one trip is called, in the board's words.
FORGE_STEPS = "{n} Mystic Forge steps"
VENDOR_TRIP = "Buy {n} things from {who}"
CRAFT_TRIP = "Craft {n} {what} with {who}"
SHOW_THE = "show the {n}"


# ------------------------------------------------------------ small words --

def _clauses(how: str) -> list[str]:
    return [c.strip() for c in str(how or "").split("; ") if c.strip()]


def _vendor(line: Line) -> str:
    """``Legendary Retired Commander Burn Razor, Armistice Bastion`` - the
    vendor and where he stands, which is what makes it one trip."""
    found = _clauses(line.how)
    return found[0] if found else ""


def _vendor_name(clause: str) -> str:
    return clause.split(", ")[0].strip() if clause else ""


def _crafter(line: Line) -> str:
    """``Babyrasta, Weaponsmith 500`` - who can make it and at what rating."""
    first = _clauses(line.how)[:1]
    return first[0].split(", any crafting station")[0].strip() if first else ""


def _held(text: str) -> bool:
    return "uses what you hold" in str(text or "")


def _copper(line: Line) -> int | None:
    return line.get_copper if line.get_copper is not None else None


def _plainly(copper: int) -> str:
    from ..graph.model import format_gold

    return format_gold(copper)


#: The wiki's cap sentence, as short as a person says it: "at most 365 a week
#: from pips".  The wiki writes it three or four different ways, so the number
#: is taken from whichever shape this one is.
_WIKI = re.compile(r"the wiki says:\s*(.+)$", re.I | re.S)
_UP_TO = re.compile(r"\bup to\s+([\d,]+)\b", re.I)
_IS_N = re.compile(r"\bis\s+([\d,]+)\b", re.I)
_A_WEEK = re.compile(r"\b(?:per|in one|in a|each|a)\s+week\b|\bweekly\b", re.I)
_A_DAY = re.compile(r"\b(?:per|in one|in a|each|a)\s+day\b|\bdaily\b", re.I)
_FROM_PIPS = re.compile(r"\bfrom pips\b", re.I)


def short_cap(how: str, activity: str = "") -> str:
    """"at most 365 a week from pips" - the wiki's cap in one breath.

    Empty when the wiki says nothing about a cap: a gauge with no cap says what
    it does know instead, and never a number nobody wrote down.
    """
    said = _WIKI.search(str(how or ""))
    if not said:
        return ""
    text = said.group(1)
    number = _UP_TO.search(text) or _IS_N.search(text)
    if not number:
        return ""
    period = "a week" if _A_WEEK.search(text) else ("a day" if _A_DAY.search(text) else "")
    where = "from pips" if _FROM_PIPS.search(text) else (f"from {activity}" if activity else "")
    return " ".join(p for p in (f"at most {number.group(1)}", period, where) if p)


def _activity(line: Line) -> str:
    """The first thing the plan says about how it is earned: "raids"."""
    found = _clauses(line.how)
    first = found[0] if found else ""
    return first if first and len(first.split()) <= 3 else ""


# ------------------------------------------------------------- the action --

@dataclass
class Action:
    """One thing to do: a plan line, or one trip that covers several of them."""

    number: int
    project: str
    priority: str
    what: str
    time: str
    marked: str
    step: str
    where: str = ""
    cost: str = ""
    why: str = ""
    waypoints: list[str] = field(default_factory=list)
    behind: list[dict[str, Any]] = field(default_factory=list)
    can_tick: bool = False
    said_done_at: str = ""
    start_now_days: int = 0
    #: Set when the line waits for a clock rather than for days: "22:30".
    start_now_at: str = ""
    #: True when this line jumped the wall: a start-now line from a project that
    #: is not the one being served first.  The clock mark says so on the screen.
    clock_mark: bool = False
    kind: str = ""
    #: The game's own picture for what this action names, when it names one
    #: thing.  A trip folding six steps names no single item, so it carries
    #: none (block 11, section 11).
    item_id: int | None = None
    icon: str = ""
    rarity: str = ""
    currency_id: int = 0
    #: Set on the line that stands for a project whose plan is not built yet:
    #: "working out Conflux's plan" (block 10, section 6).  It is not something
    #: he can do, so it can never be ticked and nothing hangs behind it.
    working_out: bool = False
    #: The plan lines this action was built from.  Kept so the words on the
    #: screen can be checked against them, and never re-found by name.
    lines: list[Any] = field(default_factory=list, repr=False)

    @property
    def count(self) -> int:
        return len(self.behind)

    def to_dict(self) -> dict[str, Any]:
        return {"number": self.number, "project": self.project, "priority": self.priority,
                "what": self.what, "time": self.time, "marked": self.marked, "step": self.step,
                "where": self.where, "cost": self.cost, "why": self.why,
                "waypoints": list(self.waypoints), "behind": list(self.behind),
                "count": self.count, "can_tick": self.can_tick, "said_done_at": self.said_done_at,
                "start_now": self.start_now_days, "start_now_at": self.start_now_at,
                "clock_mark": self.clock_mark, "kind": self.kind,
                "item_id": self.item_id, "icon": self.icon, "rarity": self.rarity,
                "currency_id": self.currency_id,
                "working_out": self.working_out,
                # Only the "loot your parked spots" line draws its rows' "how" when opened: each spot's own
                # words, as Your list's row has them (block 60, section 1); every other line's fold is unchanged.
                "behind_words": self.step == LOOT_YOUR_SPOTS,
                "show_the": SHOW_THE.format(n=self.count) if self.count > 1 else ""}


def _behind(line: Line) -> dict[str, Any]:
    """One of the lines folded into an action, as the fold lists them."""
    return {"step": line.step, "need": line.need, "have": line.have, "get": line.get,
            "time": line.time, "how": line.how, "item_id": line.item_id,
            "icon": getattr(line, "icon", "") or "", "rarity": getattr(line, "rarity", "") or "",
            "currency_id": getattr(line, "currency_id", 0) or 0,
            "waypoints": list(line.waypoints)}


# ------------------------------------------------------------- the groups --

def group_key(line: Line) -> tuple[str, str] | None:
    """What makes this line the same trip as another one, or nothing.

    A vendor, a crafting station, or the Mystic Forge.  The trading post is not
    a trip: it is a click from anywhere, and two buys there are two buys.
    """
    if line.source == "vendor_buy":
        return ("vendor", _vendor(line))
    if line.source == "forge":
        return ("forge", "")
    if line.source == "craft":
        return ("craft", _crafter(line))
    return None


def _trip_words(key: tuple[str, str], lines: Sequence[Line]) -> str:
    kind, who = key
    if kind == "forge":
        return FORGE_STEPS.format(n=len(lines))
    if kind == "vendor":
        return VENDOR_TRIP.format(n=len(lines), who=_vendor_name(who))
    return CRAFT_TRIP.format(n=len(lines), what=_craft_noun(lines), who=who)


def _craft_noun(lines: Sequence[Line]) -> str:
    """What a crafting trip makes, in one word."""
    return "gifts" if all(l.step.startswith("Gift of ") for l in lines) else "things"


def _one_words(line: Line) -> str:
    """A step on its own, in the plan's words.

    An earn line says what is still to earn, because that is what its own column
    says; anything else is named by its step and how many are still wanted.
    """
    short = max(0, line.need - line.have)
    if line.kind == "earn":
        # Asked of the plan, never worked out here.  This screen used to read the
        # plan's get cell and guess from its exact spelling, so the day that cell
        # started saying why a thing has no price - "not priced: it is earned,
        # not bought" - the guard stopped matching and the line read "Earn not
        # priced: it is earned, not bought" where it had read "Earn 3 Gift of
        # Battle".  One place decides these words now, and it is not this one.
        return earn_words(line)
    verb = {"buy": "Buy", "craft": "Craft", "forge": "Forge", "collect": "Collect"}.get(line.kind, "")
    if not verb:
        return line.step
    return f"{verb} {short:,} {line.step}" if short > 1 else f"{verb} {line.step}"


#: The Mystic Forge he actually walks to.  One rule, in compass/forge.py, so
#: this panel and the Projects tab cannot drift apart about it - which they did,
#: this one carrying the Mistlock chip while twenty-one rows of the Conflux plan
#: named Lion's Arch and carried no chip at all.
_forge_waypoint = forge_waypoint


def _where_of(key: tuple[str, str] | None, lines: Sequence[Line],
              account: Any = None) -> tuple[str, list[str]]:
    """Where the trip goes, and the waypoints the plan gave for it."""
    first = lines[0]
    waypoints: list[str] = []
    for line in lines:
        for code in line.waypoints:
            if code not in waypoints:
                waypoints.append(code)
    clauses = _clauses(first.how)
    if key and key[0] == "vendor":
        place = clauses[0].split(", ", 1)[1] if ", " in clauses[0] else clauses[0]
        near = next((c for c in clauses if c.lower().startswith("nearest waypoint ")), "")
        name = re.sub(r"\s*\(.*\)$", "", near[len("nearest waypoint "):]).strip() if near else ""
        return (f"{place}, {name}" if name else place), waypoints
    if key and key[0] == "forge":
        return FORGE_WHERE, [_forge_waypoint(account)]
    if key and key[0] == "craft":
        after = clauses[0].split(", any crafting station")
        return ("any crafting station" if len(after) > 1 else clauses[0]), waypoints
    return (clauses[0] if clauses else ""), waypoints


def _cost_of(lines: Sequence[Line], grouped: bool) -> str:
    """What the trip costs, in the plan's own words.

    One line says what its own column says.  A trip adds up the ones that have a
    price and says plainly how many of the rest come out of what he holds and
    how many nobody could price - a total that quietly dropped those would be a
    number he cannot act on.
    """
    if not grouped:
        return lines[0].get
    priced = [l for l in lines if _copper(l) is not None and _copper(l) > 0]
    held = [l for l in lines if _held(l.get)]
    unpriced = [l for l in lines if l.get == "not priced"]
    if not priced:
        return "uses what you hold" if held else "not priced"
    amounts = {int(_copper(l) or 0) for l in priced}
    total = sum(int(_copper(l) or 0) for l in priced)
    # The forge is the same button pressed again and again, so what it costs is
    # what a step costs, not what the whole visit adds up to.
    a_step = lines[0].source == "forge" and len(amounts) > 1
    said = f"up to {_plainly(max(amounts))} a step" if a_step else _plainly(total)
    parts = [said if a_step or len(priced) == len(lines) else f"{said} for {len(priced)}"]
    if held:
        parts.append(f"{len(held)} from what you hold")
    if unpriced:
        parts.append(f"{len(unpriced)} not priced")
    return ", ".join(parts)


# -------------------------------------------------------------- why now ---

_OWNS = re.compile(r"you own ([A-Z][\w' ]+?)(?:[;,]|$)")

#: How a line points back at one above it that goes to the same place.  The word
#: says what kind of place it is, because "same place as" is wrong about a
#: crafting station he carries with him and about a vendor he walks to.
SAME_AS = {"vendor_buy": "same vendor as", "craft": "same crafter as"}
SAME_PLACE = "same place as"
#: World versus World is one place however he got there, so the reward track and
#: the skirmish pips are the same trip.  The board's words.
SAME_WVW = "same place as the tickets; the track fills while you play there"
WVW = "WvW"
#: The trading post is not a place: it is a click from anywhere, and two buys
#: there are two buys, not one journey.
NOT_A_PLACE = ("tp_buy",)


def _same_as(action: Action) -> str:
    """The words that introduce a back-reference to this action."""
    source = action.lines[0].source if action.lines else ""
    return SAME_AS.get(source, SAME_PLACE)


def _in_wvw(action: Action) -> bool:
    return WVW in (action.where or "")


def why_now(action: Action, lines: Sequence[Line], *, jumped: str = "",
            places: Mapping[str, Any] | None = None) -> str:
    """Why this is here, now, in the words of the game rather than the engine."""
    said: list[str] = []
    if action.start_now_at:
        # A window on a clock: the reason is the clock, and it is the same
        # reason whether this line jumped the wall or not.
        said.append(f"it starts at {action.start_now_at}, and it runs on the game's clock")
    elif action.start_now_days and action.clock_mark:
        said.append(f"the clock mark means a time gate: this {_title(action.priority)} line is ahead "
                    f"of {jumped} work because its clock runs whether you look or not")
    elif action.start_now_days:
        said.append(f"sets {action.project}'s {action.start_now_days} days")
    elif _in_wvw(action) and action.kind == "earn" and (places or {}).get(WVW):
        said.append(SAME_WVW)
    elif _a_place(action) and (places or {}).get(action.where or ""):
        lead, thing = (places or {})[action.where or ""]
        said.append(f"{lead} {thing}")
    else:
        if len(lines) > 1:
            said.append(f"all {len(lines)} are ready")
        else:
            said.append("nothing waits on it")
    cap = short_cap(lines[0].how, _activity(lines[0]))
    if cap:
        said.append(cap)
    if len(lines) > 1:
        holding = [l for l in lines if l.have > 0]
        if holding:
            said.append("you hold the inputs for most of them" if len(holding) * 2 >= len(lines)
                        else f"you hold some of the inputs for {len(holding)} of them")
        owns: dict[str, int] = {}
        for line in lines:
            for what in _OWNS.findall(line.how or ""):
                owns[what] = owns.get(what, 0) + 1
        for what, count in owns.items():
            said.append(f"you own {what}, which {count} require" if count > 1
                        else f"you own {what}, which one requires")
        random = [l for l in lines if "random result" in (l.how or "")]
        if random:
            said.append(f"{len(random)} are random results, said on each line")
    return "; ".join(said)


# --------------------------------------------------------------- the list --

def _ready(plan: Plan) -> list[Line]:
    """The ready lines of a plan, in the order its own tab shows them.

    Waiting and blocked lines are not actions: he cannot do them today, and a
    list of what to do now that holds things he cannot do is a list he stops
    reading.  A collection heading is not an action either - its parts are.
    """
    return [l for l in plan.lines if l.state == READY and not l.heading]


def _served(store: ProjectStore, plans: Mapping[str, Plan]) -> list[tuple[Project, Plan]]:
    """The active projects in the order they are served: priority, then oldest."""
    return [(p, plans[p.name]) for p in store.active if p.name in plans]


#: The line a project whose plan is not built yet has of its own, so that a
#: project he has just added or re-ordered is on the screen at once rather than
#: missing from it while the plans are worked out again (block 10, section 6).
WORKING_OUT = "working out {project}'s plan"
WORKING_OUT_SECONDS = "about {seconds:.0f} s last time"
WORKING_OUT_UNMEASURED = "how long is not on record yet"


def _being_worked_out(store: ProjectStore, plans: Mapping[str, Plan],
                      seconds: float | None = None) -> list[Action]:
    """One line for each active project whose plan is not built yet.

    Above everything else, in the store's own order.  A project with no plan has
    no lines at all, and leaving it out altogether is how the Command Center came
    to show Obsidian Light Pants as HIGH and no Conflux for three minutes after
    he had changed both - with no word that anything was being worked out.
    """
    waiting = [p for p in store.active if p.name not in plans]
    said = (WORKING_OUT_SECONDS.format(seconds=seconds) if seconds
            else WORKING_OUT_UNMEASURED)
    return [Action(number=0, project=project.name, priority=project.priority.upper(),
                   what=WORKING_OUT.format(project=project.name), time=said, marked="",
                   step="", working_out=True)
            for project in waiting]


def unread_words(store: ProjectStore) -> str:
    """"Your projects file is unreadable since 10:07; ..." (``projects.model.unread_words``,
    the one sentence); "" when it read."""
    from ..projects.model import unread_words as said

    return said(store)


#: What the projects store holds, as ``store_state`` says it.
STORE_UNREADABLE = "unreadable"
STORE_NO_PROJECT = "no project"
STORE_ALL_DONE = "every project done"
STORE_PROJECTS = "projects"


def store_state(store: ProjectStore) -> str:
    """The one judge of what the projects store holds (block 28, section 3; the check of
    block 27, Finding 2): a file that did not read (whatever its last whole copy holds),
    no project, every project done, or projects under way.  Every panel that words its
    emptiness reads it - Do next's words where its rows go and its count, the gauges'
    sentence and the Projects screen's.  The gauges had a copy of their own that never
    looked at a file that did not read: "No projects yet: a bar appears here ..." under
    Do next's "Your projects file is unreadable since 10:07."."""
    if store.unreadable:
        return STORE_UNREADABLE
    if not store.active and not store.finished:
        return STORE_NO_PROJECT
    if not store.active:
        return STORE_ALL_DONE
    return STORE_PROJECTS


def nothing_to_do(store: ProjectStore, plans: Mapping[str, Plan]) -> str:
    """What Do next says where its rows go when there are none (block 27, section 6):
    no project yet, a projects file that did not read, every project done - or, with
    projects, why none of their steps is his to do now, each plan in its own words
    (what the game stops, what nobody knows a way to, what a reset holds)."""
    state = store_state(store)
    if state == STORE_UNREADABLE:
        return unread_words(store)
    if state == STORE_NO_PROJECT:
        return NO_PROJECTS
    if state == STORE_ALL_DONE:
        return NOTHING_TO_DO.format(why=EVERY_PROJECT_DONE)
    why = [f"{project.name}: {plan.summary.nothing_ready_words()}" for project, plan in _served(store, plans)]
    return NOTHING_TO_DO.format(why="; ".join(why)) if why else ""


def actions_for(store: ProjectStore, plans: Mapping[str, Plan],
                account: Any = None, reading_seconds: float | None = None) -> list[Action]:
    """Everything he could do now, in the order to do it."""
    served = _served(store, plans)
    first_priority = served[0][0].priority if served else ""
    start_now: list[Action] = []
    rest: list[Action] = []

    for project, plan in served:
        lines = _ready(plan)
        taken: set[int] = set()
        made: list[Action] = []
        for index, line in enumerate(lines):
            if index in taken:
                continue
            key = group_key(line)
            same = [(index, line)]
            if key is not None:
                same = [(i, l) for i, l in enumerate(lines) if i >= index and group_key(l) == key]
            taken.update(i for i, _ in same)
            group = [l for _, l in same]
            grouped = len(group) > 1
            where, waypoints = _where_of(key if grouped else None, group, account)
            action = Action(
                number=0, project=project.name, priority=project.priority.upper(),
                what=_trip_words(key, group) if grouped else _one_words(line),
                time=line.time, marked=line.marked or "", step=line.step,
                where=where, waypoints=waypoints, cost=_cost_of(group, grouped),
                behind=[_behind(l) for l in group],
                # Whether a line is his to tick is the plan's answer, not this
                # screen's, so the two can never differ.  The one thing this
                # screen knows better: a folded trip is many steps, and one tick
                # cannot stand for six.
                can_tick=bool(line.can_tick) and not grouped,
                said_done_at=line.said_done_at,
                start_now_days=line.start_now_days, start_now_at=line.start_now_at,
                clock_mark=bool(line.start_now_days or line.start_now_at)
                and project.priority != first_priority,
                kind=line.kind, lines=list(group),
                # One thing named, one picture; a folded trip names the place
                # rather than a thing, so it shows none (block 11, section 11).
                item_id=(None if grouped else line.item_id),
                icon=("" if grouped else getattr(line, "icon", "") or ""),
                rarity=("" if grouped else getattr(line, "rarity", "") or ""),
                currency_id=(0 if grouped else getattr(line, "currency_id", 0) or 0))
            made.append(action)
        for action in made:
            (start_now if (action.start_now_days or action.start_now_at) else rest).append(action)

    start_now.sort(key=lambda a: (PRIORITIES.index(_title(a.priority)) if _title(a.priority) in PRIORITIES else 9,
                                  -a.start_now_days))
    ordered = _being_worked_out(store, plans, reading_seconds) + start_now + rest
    # "Same vendor as Conflux's Philosopher's Stones": said only of a place
    # already named above, and only of a place - the trading post is not one.
    places: dict[str, Any] = {}
    for number, action in enumerate(ordered, start=1):
        action.number = number
        if action.working_out:
            continue                      # not a thing to do: a plan being read
        action.why = why_now(action, action.lines, jumped=_higher(first_priority), places=places)
        if not _a_place(action):
            continue
        if action.where and action.where not in places:
            places[action.where] = (_same_as(action), _short(action))
        if _in_wvw(action) and WVW not in places:
            places[WVW] = True
    return ordered


def _a_place(action: Action) -> bool:
    """Whether this line happens somewhere he has to go."""
    source = action.lines[0].source if action.lines else ""
    return source not in NOT_A_PLACE


def _title(priority: str) -> str:
    return str(priority or "").title()


def _higher(priority: str) -> str:
    return _title(priority) or "higher priority"


def _short(action: Action) -> str:
    """How another line refers back to this one: "Conflux's Philosopher's Stones".

    The project and the thing as the screen writes them, never a lower-cased
    item and never a bare discipline: "same place as weaponsmith 500" names the
    rating of a crafter rather than the work he would be repeating.
    """
    source = action.lines[0].source if action.lines else ""
    if source == "forge":
        return f"{action.project}'s forge steps"
    if len(action.lines) > 1:
        if source == "craft":
            return f"{action.project}'s {_craft_noun(action.lines)}"
        return f"{action.project}'s {len(action.lines)} buys"
    step = action.step or action.what
    plural = step if step.endswith("s") else step + "s"
    return f"{action.project}'s {plural if action.lines and action.lines[0].need > 1 else step}"


def the_rest(actions: Sequence[Action], shown: int = SHOWN) -> str:
    """One sentence for what is not on the screen, by project, in its words."""
    left = list(actions[shown:])
    if not left:
        return ""
    by_project: dict[str, list[Action]] = {}
    for action in left:
        by_project.setdefault(action.project, []).append(action)
    said = []
    for project, group in by_project.items():
        # Steps, not lines: one folded action is a trip, and what is left of the
        # work is what the trip covers.
        counts: dict[str, int] = {}
        for action in group:
            for line in action.lines or [None]:
                where = getattr(line, "source", "") or action.kind
                counts[where] = counts.get(where, 0) + 1
        parts = [f"{n} {_kind_words(kind, n)}" for kind, n in counts.items()]
        said.append(f"{project}'s " + ", ".join(parts))
    return "The rest: " + "; then ".join(said) + "."


def _kind_words(kind: str, count: int) -> str:
    one = {"tp_buy": "trading-post buy", "vendor_buy": "vendor buy", "craft": "craft",
           "forge": "Mystic Forge step", "currency": "thing to earn", "unknown": "thing to earn",
           "buy": "buy", "earn": "thing to earn", "collect": "collection"}.get(kind, "step")
    return one if count == 1 else one + "s"


# --------------------------------------------------------------- gauges ---

#: The panel's own words.
GAUGES_TITLE = "Gauges"
GAUGES_SUBLINE = "what your long jobs run on, read every ten minutes"
#: With no bar to draw, said where the bars go (block 27, section 6): the box stood
#: blank under its heading with no project on his store.
GAUGES_NO_PROJECTS = "No projects yet: a bar appears here for each long job a project waits on."
GAUGES_NONE = "None of your projects waits on a long job today."
NOT_MEASURED = "pace not measured yet"


def gauges_none(store: ProjectStore) -> str:
    """The gauges' sentence with no bar to draw, by the one judge of the store: over a
    projects file that did not read, Do next's own sentence (block 28, section 3)."""
    state = store_state(store)
    if state == STORE_UNREADABLE:
        return unread_words(store)
    return GAUGES_NO_PROJECTS if state == STORE_NO_PROJECT else GAUGES_NONE


@dataclass
class Gauge:
    """One long job's bar: what he has, what the plan wants, and at what pace."""

    what: str
    have: int
    need: int
    sub: str

    @property
    def fraction(self) -> float:
        return max(0.0, min(1.0, self.have / self.need)) if self.need else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"what": self.what, "have": self.have, "need": self.need,
                "fraction": round(self.fraction, 4), "sub": self.sub}


def _activity_words(line: Line) -> str:
    """What the plan says this is earned by, short enough for a gauge."""
    first = (_clauses(line.how) or [""])[0]
    return first.split(":")[0].strip()


def gauges_for(store: ProjectStore, plans: Mapping[str, Plan],
               actions: Sequence[Action] | None = None) -> list[Gauge]:
    """A bar for every long job an active plan is waiting on.

    In the order of the Do next list, top to bottom, never grouped by project: a
    gauge's position is the rank of its line, so the bar for the first thing to
    do is the first bar.  The count is the one the recorder read from the wallet
    or the holdings - the same number the plan line shows, so a gauge and its Do
    next line can never disagree.
    """
    found: list[Gauge] = []
    for action in (actions if actions is not None else actions_for(store, plans)):
        for line in action.lines:
            if line.kind != "earn" or line.need <= line.have:
                continue
            cap = short_cap(line.how, _activity(line))
            pace = (f"{line.lead_days} days at that pace" if line.lead_days
                    else (NOT_MEASURED if line.time == NOT_MEASURED else line.time))
            said = " · ".join(p for p in (action.project, cap or _activity_words(line), pace) if p)
            found.append(Gauge(what=line.step, have=line.have, need=line.need, sub=said))
    return found


# ------------------------------------------------------------- the map ----

#: The map panel's own words live with the map, so the panel and the map's own
#: window say the same things.  The space in the right column was reserved on
#: 13 September and the map filled it on 15 September.
from .map import BUTTON as MAP_BUTTON  # noqa: E402 - the words belong to the map
from .map import SUBLINE as MAP_SUBLINE
from .map import TITLE as MAP_TITLE

MAP_PIN = "Click a waypoint chip on the left and a pin marks it here."


def map_panel() -> dict[str, Any]:
    """What the Command Center says about the panel; the map draws the rest."""
    return {"title": MAP_TITLE, "subline": MAP_SUBLINE, "pin": MAP_PIN, "button": MAP_BUTTON}


# ------------------------------------------------------- appointments ----

APPOINTMENTS_TITLE = "Appointments"
APPOINTMENTS_SUBLINE = ("things done at a set time or once a day: metas, timed bosses, "
                        "convergences, festival events, fractals, dungeons · the ones your plans "
                        "need, and the ones you pinned · and what you watch in the gem store")
#: The third part, shown only when it has lines (block 13, section 5d).
WATCHED_IN_THE_STORE = "Watched in the gem store:"
NO_TIMED_META = "None of your plans needs a timed meta today."
#: ...and what that line says before the plans exist, because "none of your
#: plans needs one" is a claim about plans nobody has read yet.
NO_TIMED_META_UNREAD = "Plans being read; what they need at a set time is filled in after that."
NO_PINS = "Pinned by you: none yet."
#: A meta nobody can put a clock on: players start it (NO_TIMER, from the one
#: lookup since block 14, section 6b).
PIN_BOX = "pin something you always run: search"


def _no_time_for(pin: Any, lists: Any) -> str:
    """A pinned daily chest no schedule on disk has: the meta the wiki says pays
    it, and "no time on record" or "no timer: players start it" (block 14, 6b)."""
    if getattr(pin, "kind", "") != "map chest":
        return NO_TIME
    slug = str(getattr(pin, "key", "") or "").partition(":")[2]
    facts = ((lists or {}).get("metas") or {}).get(slug)
    if facts is None:
        return NO_TIME
    return no_time(str(getattr(facts, "meta", "") or ""), bool(getattr(facts, "on_a_timer", True)))


def _the_meta_s_clock(line: Any, now: _dt.datetime,
                      events: Mapping[str, Mapping[str, Any]] | None = None) -> tuple[str, str]:
    """"on now" or "next at 22:30", and the schedule's entry it is worked out from.

    From the schedule's own clock wherever the schedule has the meta - the function the overlay's "Next"
    counts from (``compass.overlay.run_or_next``, the box's entry paired as the overlay pairs it): "on now"
    exactly while a run is on, its start plus the schedule's duration, then "next at" the next start, whatever
    the age of the plans (block 39, section 3; his 125: a window whose plans were worked out at 15:58 said
    "The Defense of Amnytas · on now" at 16:30, after the 25-minute run).  From the time the row carries
    only where the schedule has no entry for it."""
    from ..overlay import run_or_next, schedule_entry

    entry = schedule_entry(events or {}, str(getattr(line, "meta", "") or ""))
    clock = run_or_next(entry[1], now) if entry is not None else None
    if clock is not None:
        start, on = clock
        return ("on now" if on else f"next at {start.astimezone():%H:%M}"), entry[0]
    said = str(getattr(line, "meta_at", "") or "")
    if not said:
        return NO_TIME, ""
    try:
        start = _dt.datetime.fromisoformat(said)
    except ValueError:
        return NO_TIME, ""
    return ("on now" if start <= now else f"next at {start.astimezone():%H:%M}"), ""


def _when_the_meta_runs(line: Any, now: _dt.datetime, events: Mapping[str, Mapping[str, Any]] | None = None) -> str:
    """"on now" or "next at 22:30" (``_the_meta_s_clock``)."""
    return _the_meta_s_clock(line, now, events)[0]


def _the_entry_s_clock(event: Mapping[str, Any], now: _dt.datetime) -> str:
    """"on now, every 3 hours" while a run of the entry is on, then "next at 20:00, every 3 hours": a pinned row's
    words, and a plan row's that names its event - through the rule the meta rows and the overlay's "Next" count
    from (``compass.overlay.run_or_next``: the run is on from its start to its start plus the schedule's duration),
    never a clock of their own.  His pinned Convergence said "next at 17:00, every 3 hours" at 17:05, in its run,
    while the overlay drew "now" (block 40, section 1a; the check of f77132c, Finding 2)."""
    from ..overlay import run_or_next
    from ..sources.estreya import how_often

    clock = run_or_next(event, now)
    if clock is None:
        return NO_TIME
    start, on = clock
    said = "on now" if on else f"next at {start.astimezone():%H:%M}"
    often = how_often(event)
    return f"{said}, {often}" if often else said


def _by_its_start(event: Mapping[str, Any] | None, now: _dt.datetime, order: int) -> tuple[int, float, int]:
    """A pinned row's place among his pins (block 41, section 1a; his "my pin first obviously" of 1 Oct 22:08): a run
    that is on first, then the soonest start - the very clock the row's words come from (``overlay.run_or_next``,
    through ``_the_entry_s_clock``) - then a pin the schedule puts no time on; within each, the order he pinned."""
    from ..overlay import run_or_next

    clock = run_or_next(event, now) if event else None
    if clock is None:
        return (2, 0.0, order)
    start, on = clock
    return (0 if on else 1, start.timestamp(), order)


def appointments(store: ProjectStore, plans: Mapping[str, Plan], mine: Any,
                 events: Mapping[str, Mapping[str, Any]] | None = None,
                 now: _dt.datetime | None = None, reading: bool = False,
                 account: Any = None, lists: Any = None,
                 watched: Sequence[Mapping[str, Any]] | None = None,
                 judged: Mapping[str, Any] | None = None,
                 reference_dir: str | Path | None = None,
                 names: Mapping[int, Any] | None = None) -> dict[str, Any]:
    """What today asks of him at a set time: his pins, and his plans' needs.

    His pins first, since block 41 (section 1a; his "my pin first obviously" of 1 Oct 22:08): a pin is his own word
    about where he is going, a plan's need is Compass's suggestion.  Among his pins, the ones the schedule clocks
    come by their run or their next start (``_by_its_start``: a run that is on first), then the game's clocked
    tasks in the order he pinned them, then the ticked ones; ``rows_in_order`` gives the box's order.

    A pinned world boss or map chest carries both halves: the time from the
    schedule's entry for the same thing, and the game's own tick for today -
    ``judged`` (compass.resets) says when that tick is still yesterday's.  Done
    today, its time is the first run after the next daily reset, as a listed
    one's (``_the_when``, block 57, section 2); its place in the box stays the
    schedule's clock within its group, and it carries "done", which the overlay's
    "Next" passes over (``compass.overlay.box_appointment``); since block 58
    (section 2) the pins done today follow every pin not done, each group in
    today's order.

    A place is named the game's own way - the map of the row's waypoint in the
    map data under ``reference_dir`` ("Lowland Shore", not the schedule's "Mount
    Balrior"), the schedule's words only when no waypoint is known - by the very
    function the in-game overlay's "Next" uses (block 38, section 5; his 106).

    All in one place since block 40 (section 3; his "all in one place" of 29 Sep 01:46 and the picture's P1 and
    P3): a pinned game task (``compass.tasks``) is a row in the picture's own shape - the clocked ones among his
    pins, the ticked ones after them - and what he listed himself comes after his pins ("yours"), with the add
    row that was the checklist's; ``names`` (the items) give an item he names its icon.
    """
    from ..maps.places import the_games_map_name
    from ..command import WAYPOINTS_KIND
    from ..tasks import KIND as TASK, TICK as TICKED_ROW, Seen, back_when, pinned_row

    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    events = events or {}
    needed: list[dict[str, Any]] = []
    from ..schedule import named_in

    for project, plan in _served(store, plans):
        for line in _ready(plan):
            if line.kind != "earn":
                continue
            # A whole name, never the world's day-night clock, never a meta the
            # row names only as its other way: "Day · next at 16:30" came from
            # the words "1 a day from the Verdant Brink meta chest" (6d).
            found = named_in(f"{line.step}; {line.how}", events)
            if found is None:
                continue
            name, event = found
            where, code = where_words(event)
            where = the_games_map_name(code, reference_dir, where)
            # "schedule": the schedule's entry the row's time is worked out from (the overlay's "Next" counts from
            # the same one, block 38, section 4); "" where the time is the plan's own.
            needed.append({"what": name, "project": project.name,
                           "when": _the_entry_s_clock(event, now),
                           "where": where, "waypoint": code,
                           "why": f"{project.name} needs {line.step}", "schedule": name})
    # The metas his plans actually need, from the rows themselves: a material
    # that comes out of a map's daily chest carries which meta pays it and when
    # it next runs (block 11, section 6).  A chest he has already taken today
    # drops off the list until the reset - it is not an appointment any more.
    already = {one["what"] for one in needed}
    for project, plan in _served(store, plans):
        for line in plan.lines:
            if not getattr(line, "meta", "") or line.state == "DONE" or line.chest_taken:
                continue
            if line.state != "WAITING":
                # His wallet buys it this minute: the chest is only its other
                # way, and today does not ask him to be there (block 12, 6e).
                continue
            if line.meta in already:
                continue
            already.add(line.meta)
            # The schedule's own clock where the schedule has the meta - "on now" ends with the run (block 39,
            # section 3) - and its entry named, as the overlay's "Next" counts from it.
            when, timed_by = ((NO_TIMER, "") if getattr(line, "meta_no_timer", False)
                              else _the_meta_s_clock(line, now, events))
            needed.append({"what": line.meta, "project": project.name, "when": when,
                           "where": "", "waypoint": line.meta_waypoint or "",
                           "why": f"{project.name} needs {line.step}", "schedule": timed_by})
    seen = Seen(reference_dir, account, judged, names or {}, now)
    # His pins in the order he goes to them (block 41, section 1a): a pin the schedule clocks by its run or its next
    # start (``_by_its_start``), then the game's clocked tasks in the order he pinned them, then the ticked ones.
    clocked, task_rows, ticked_rows = [], [], []
    for order, pin in enumerate(getattr(mine, "pins", ())):
        if pin.kind == WAYPOINTS_KIND:
            continue                        # a map he marked "every waypoint here is yours" (block 44): not a time
        if pin.kind == TASK:
            made = pinned_row(pin.key, seen, pin.id)
            if made is not None:
                (ticked_rows if made["shape"] == TICKED_ROW else task_rows).append(made)
                continue
        event, timed_by = _the_schedule_s_entry(pin, events, lists)
        where, code = where_words(event)
        where = the_games_map_name(code, reference_dir, where)
        row = {"id": pin.id, "what": pin.what, "kind": pin.kind,
               "when": _the_pin_s_when(pin, event, now, lists),
               "where": where, "waypoint": code, "schedule": timed_by}
        # ...and the game's own tick for it, read the way the checklist reads it.
        if pin.kind in ("world boss", "map chest") and ":" in str(pin.key or ""):
            row["tick"], row["done"] = api_progress(account, pin, lists, judged)
            read = list_read_words(account, _AREA_OF_KIND.get(str(pin.key or "").partition(":")[0], ""))
            if read:
                row["tick"] = f"{row['tick']} · {read}"
            # Done today: its next run after the reset - the listed rows' words once done (block 57, section 2; his
            # 422): "on now" sent him to a chest he had already taken.  Below, a done pin follows the pins not done.
            row["when"] = _the_when(pin, event, bool(row["done"]), now, lists, back_when("daily", now))
        clocked.append((_by_its_start(event, now, order), row))
    pinned = [row for _, row in sorted(clocked, key=lambda pair: pair[0])]
    # A pin the game says is done today follows the pins not done (block 58, section 2; his 428): the box reads in the
    # order he will go, as the overlay's "Next" already does.  Each group keeps today's order.
    done_pins = [row for row in pinned if row.get("done")]
    pinned = [row for row in pinned if not row.get("done")]
    yours = [_listed_by_him(activity, seen, lists, judged, events) for activity in getattr(mine, "activities", ())
             if activity.kind != PARKING_KIND]
    return {"title": APPOINTMENTS_TITLE, "subline": APPOINTMENTS_SUBLINE,
            "needed": needed, "pinned": pinned + task_rows + ticked_rows + done_pins, "yours": yours,
            "none_needed": NO_TIMED_META_UNREAD if reading else NO_TIMED_META,
            "none_pinned": NO_PINS, "pin_box": PIN_BOX,
            # The add row, moved here from the checklist with his own rows (block 40, section 3).
            "note": OWN_WORDS_NOTE, "add_box": ADD_BOX,
            # What he watches in the gem store, in the very lines the store's own
            # "What Appointments will say" shows - one function makes both
            # (compass.gemstore.watched, block 13, section 5d).
            "watched_title": WATCHED_IN_THE_STORE, "watched": [dict(one) for one in (watched or ())]}


def _held_by(account: Any) -> Any:
    """How many of an item his holdings have, by id - for the item his own words name (``tasks.in_his_words``)."""
    holdings = getattr(account, "holdings", None) if account is not None else None
    if not isinstance(holdings, Mapping):
        return None
    return lambda item_id: int(getattr(holdings.get(item_id), "total", 0) or 0)


#: The kinds the schedule puts a clock on, a pin's and a listed row's alike (block 12, section 5b; block 56, section 3).
CLOCKED_KINDS = ("world boss", "map chest")


def _the_schedule_s_entry(thing: Any, events: Mapping[str, Mapping[str, Any]],
                          lists: Any) -> tuple[dict[str, Any], str]:
    """The schedule's entry a pin - or a boss or chest he listed (block 56, section 3) - is clocked by, and the entry's
    name; ({}, "") where the schedule has none.  The entry of its own name; else, made by a name the schedule now keeps
    apart under two, the first of them (block 40, section 4); else, for a boss or a chest of ArenaNet's list, the entry
    ``schedule.for_api`` pairs with the same thing (block 12, section 5b)."""
    event = dict(events.get(thing.what) or {})
    timed_by = thing.what if event else ""
    if not event:
        from ..sources.estreya import renamed

        found = renamed(events, thing.what)
        event, timed_by = (dict(found[1]), found[0]) if found is not None else ({}, "")
    if not event and thing.kind in CLOCKED_KINDS:
        from ..schedule import for_api

        slug = str(thing.key or "").partition(":")[2] or thing.key
        pair = for_api(events, kind=thing.kind, key=slug,
                       name=thing.what, metas=(lists or {}).get("metas"),
                       names_by_id=(lists or {}).get("map_names"))
        event = dict(pair[1]) if pair else {}
        timed_by = pair[0] if pair else ""
    return event, timed_by


def _the_pin_s_when(thing: Any, event: Mapping[str, Any] | None, now: _dt.datetime, lists: Any) -> str:
    """A pinned boss's or chest's "when" - and, through this one function, a boss or chest he listed that is not done
    today (block 57, section 1; his 421): the schedule entry's own clock (``_the_entry_s_clock``: "on now" / "next at
    22:30, every 2 hours"), or, where the schedule has no entry, the words for no clock (``_no_time_for``: "The Road to
    Heitor · no timer: players start it")."""
    return _the_entry_s_clock(event, now) if event else _no_time_for(thing, lists)


def _the_when(thing: Any, event: Mapping[str, Any] | None, done: bool, now: _dt.datetime, lists: Any,
              back: str) -> str:
    """When a boss or chest comes round for him, pinned or listed alike (block 57, sections 1 and 2; his 421 and 422):
    while not done today the pin's words (``_the_pin_s_when``); once done today "next at" the first run of its schedule
    entry after the next daily reset (``_after_the_reset``), or ``back`` - "back at" the reset - where the schedule has
    no clock for it."""
    if not done:
        return _the_pin_s_when(thing, event, now, lists)
    clock = _after_the_reset(event, now) if event else NO_TIME
    return back if clock == NO_TIME else clock


def _after_the_reset(event: Mapping[str, Any], now: _dt.datetime) -> str:
    """"next at 20:05": the first run of the entry that starts at or after the next daily reset - a boss or chest he
    has done today comes round for him only then (block 56, section 3; THE list item 202)."""
    from ..overlay import next_start
    from ..resets import next_daily_reset

    start = next_start(event, next_daily_reset(now) - _dt.timedelta(microseconds=1))
    return NO_TIME if start is None else f"next at {start.astimezone():%H:%M}"


def _listed_by_him(activity: Any, seen: Any, lists: Any, judged: Any,
                   events: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """One thing he listed himself, as a row of the box (block 40, section 3; the picture's P3 rows 4 and 5): his
    words - an item he names with its icon - when it comes round, the tick (the game's words where the API sees it,
    else his own chip), then its sentence.

    When it comes round (block 56, section 3; THE list item 202): a boss or a map chest - paired with the schedule as
    a pin of it is (``_the_schedule_s_entry``) - says, while it is not done today, the very words a pin of it says
    (``_the_pin_s_when``: the schedule's own clock, "on now" / "next at 22:30, every 2 hours", or where the schedule has
    no clock for it the pin's words for that, "The Road to Heitor · no timer: players start it" - block 57, section 1;
    his 421), and once done today "next at" the first run after the next daily reset, or "back at" the reset where the
    schedule has no clock; anything else, or a time he gave it himself, says "back at" the reset (or his time) as
    before.  The box's order and the overlay's "Next" do not move: they are his pins and his plans' rows
    (``rows_in_order``)."""
    from .. import tasks

    now = seen.now
    ticked = activity.ticked(now)
    name = [tasks.text(activity.what)]
    if activity.by_the_api:
        words, ok = api_progress(seen.account, activity, lists, judged)
        tick = {"text": words, "ok": ok, "by_api": True, "ticked": ok}
        read = seen.read_at(_AREA_OF_KIND.get(str(activity.key or "").partition(":")[0], ""))
        pieces = [tasks.text(f"{tasks.THE_GAME_TICKS_IT} {read}".rstrip())]
    else:
        tick = {"text": tasks.his_tick(activity.cadence, ticked), "ok": ticked, "by_api": False, "ticked": ticked,
                # What the chip says the moment he presses it, before the post has answered (block 55, section 3).
                "pressed": {"text": tasks.his_tick(activity.cadence, not ticked), "ticked": not ticked}}
        if activity.key == tasks.PSNA_GOODS.key:
            pieces = [tasks.text(tasks.GOODS.format(count=_count_words(tasks.agents_count(seen.reference_dir))))]
        else:
            name = tasks.in_his_words(activity.what, seen.items, _held_by(seen.account))
            pieces = [tasks.text(tasks.OWN_WORDS)]
    when, timed_by = tasks.back_when(activity.cadence, now, activity.at), ""
    if activity.kind in CLOCKED_KINDS and not activity.at:
        event, entry = _the_schedule_s_entry(activity, events or {}, lists)
        when = _the_when(activity, event, bool(tick["ticked"]), now, lists, when)
        timed_by = entry if event else ""
    return {"id": activity.id, "what": activity.what, "name": name, "kind": activity.kind, "key": activity.key,
            "cadence": activity.cadence, "shape": tasks.TICK,
            "when": when, "tick": tick, "pieces": pieces,
            "said": f"{tick['text']} {tasks.plain(pieces)}".strip(), "where": "", "waypoint": "", "schedule": timed_by}


def rows_in_order(box: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The Appointments box's rows in the order the box shows them: what he pinned, then what his plans need (block
    41, section 1a; his "my pin first obviously" of 1 Oct 22:08 - command.js draws them so, the sentence for none
    in each part's place), each with the part it is in ("pinned", "needed").

    The in-game overlay's "Next" is the first of these the schedule puts a clock on (block 38, section 4): this
    function, so the overlay never keeps a copy of the box's order - and whenever he has a pin with a clock, the
    overlay's "Next" is his pin."""
    return ([{**row, "part": "pinned"} for row in box.get("pinned") or ()]
            + [{**row, "part": "needed"} for row in box.get("needed") or ()])


# ------------------------------------------------------ what is shut -----

BLOCKED_TITLE = "What the game is stopping"
BLOCKED_SUBLINE = ("per project: what is shut today, the one thing that opens it, and how many "
                   "steps are waiting behind it \u00b7 what is waiting on the rest of a plan is "
                   "not here")
NOTHING_SHUT = "Nothing on your projects is shut today."
#: And the line under it, when a plan holds a row nobody knows a way to.
NOT_KNOWN_LINE = NOT_KNOWN_THINGS     # the words live in the one lookup (block 14, 4d)


#: The cause a row is shut by, and the count of them, are the plan's own
#: (compass.projects.plan.what_shuts): ONE count for this strip and the plan's
#: Blocked box, so the two name the same cause (block 14, section 4b-ii).
def what_is_shut(store: ProjectStore, plans: Mapping[str, Plan]) -> dict[str, Any]:
    """Per project: what the game stops, said once, and what waits behind it.

    The root cause is named once per project - "Coalescence I: Unbridled is not
    unlocked: loot a victory chest from any raid encounter" - with the number of
    steps behind it, rather than ninety-six rows each repeating the sentence.
    WAITING is not BLOCKED and is not here (block 11, section 9).
    """
    rows: list[dict[str, Any]] = []
    unknown: list[str] = []
    for project, plan in _served(store, plans):
        shut = [l for l in plan.lines if l.state == "BLOCKED"]
        nobody_knows = [l for l in plan.lines if l.state == "NOT KNOWN"]
        unknown.extend(f"{l.step} ({project.name})" for l in nobody_knows)
        if not shut:
            continue
        shuts = what_shuts(plan.lines)
        first = shuts[0]
        rows.append({
            "project": project.name,
            "steps": len(shut),
            "cause": first.cause,
            "what": first.what,
            # The strip names one step per project: it gets its picture, drawn
            # by the one shared control (block 11, section 11).
            "item_id": first.line.item_id,
            "icon": getattr(first.line, "icon", "") or "",
            "rarity": getattr(first.line, "rarity", "") or "",
            "currency_id": getattr(first.line, "currency_id", 0) or 0,
            "behind": first.rows - 1,
            "others": [one.cause for one in shuts[1:3]],
        })
    said = ""
    if unknown:
        said = NOT_KNOWN_LINE.format(many=len(unknown), s="" if len(unknown) == 1 else "s",
                                     named=", ".join(unknown[:3]))
    return {"title": BLOCKED_TITLE, "subline": BLOCKED_SUBLINE, "rows": rows,
            "none": NOTHING_SHUT, "not_known": said}


# --------------------------------------------------------- the checklist --

CHECKLIST_TITLE = "Today's checklist"
#: When the game's own lists were last read.  A list read before a reset is not
#: today's list, and the only way to tell is to say when it was read - the same
#: thing the plan's own tab says about the account it works from.
READ_AGO = "read {when}"
NEVER_READ = "not read yet"
#: The recorder skipped the account because no key is set.
NO_KEY_NOT_READ = "no key; not read"


def _read_ago(minutes: float | None) -> str:
    """"read 12 minutes ago", in the checklist's own words."""
    if minutes is None:
        return NEVER_READ
    if minutes < 1.5:
        return READ_AGO.format(when="just now")
    if minutes < 90:
        count = round(minutes)
        return READ_AGO.format(when=f"{count} minute{'' if count == 1 else 's'} ago")
    if minutes < 48 * 60:
        return READ_AGO.format(when=f"{minutes / 60:.1f} hours ago")
    return READ_AGO.format(when=f"{minutes / 1440:.1f} days ago")
CHECKLIST_SUBLINE = ("{day} · ticked by the API where it can see, by you where it cannot · "
                     "a row says when a project needs it")
GAME_LISTS = "The game's lists"
YOUR_LIST = "Your list"
YOUR_TICK = "☐ I did this today"
YOUR_TICKED = "☑ done today, you said"
OWN_WORDS_NOTE = ("Map chests, world bosses, fractals, dungeons and raids are ticked by the API "
                  "once chosen; anything in your own words, you tick.")
ADD_BOX = ("add an activity: search, or type your own words · daily, weekly or once · "
           "a time if it has one")

# ------------------------------------------------------------ parking spots --
#
# A spot is somewhere a character stands so that tomorrow it can loot.  Compass
# never says which character: he decides who stands where, and a program that
# assigned his alts would be telling him how to play.

PARKING_TITLE = "Parking spots"
PARKING_SUB = ("spots that feed a project first, then the rest in Fast Farming's order · "
               "you choose which character stands where · \"park here\" adds the spot to Your "
               "list, daily, ticked when the loot lands in your bags · the names come from Fast "
               "Farming's parking page, read by hand and never scraped; everything beside them "
               "is off the spot's own wiki page")
#: Whose gold it is.  Fast Farming's own figure, copied out of the owner's seed
#: list and shown with Fast's name on it: Compass does not price these spots and
#: works nothing out from his number.  Said on the list rather than left to look
#: like a figure of ours.
WORTH_MEANS = ("the gold is Fast Farming's own figure for that row of his page, copied across "
               "for your reference: Compass does not price these spots and works nothing out "
               "from it")
PARKING_COLUMNS: tuple[tuple[str, str], ...] = (
    ("name", "spot"), ("where", "where"), ("gives", "gives"), ("often", "how often"),
    ("worth", "Fast's profit"), ("feeds", "feeds"), ("park", ""))
SHOW_THE_LIST = "show the list"
HIDE_THE_LIST = "hide the list"
PARK_HERE = "park here"
PARKED = "parked · take it off"
FEEDS_NOTHING = "none of your projects"
#: ...and what it says before the plans are read, when nothing has been matched
#: to a project yet.  "None of your projects" would be a claim; this is the
#: truth about a column that cannot be filled in yet.
FEEDS_UNREAD = "plans being read"
#: A spot whose page never says what it holds.  Said out loud: an empty column
#: reads like a spot that gives nothing, which is a different claim.
GIVES_NOT_ON_THE_PAGE = "what it gives is not on its wiki page"
#: The one line the parked spots make on Do next, however many there are.
LOOT_YOUR_SPOTS = "loot your parked spots"
#: What a parked spot is on his list.
PARKING_KIND = "parking spot"
#: What a parked spot's row says when the bags answered for him.
LOOT_LANDED = "☑ the loot landed today"
#: ...and when they have not, yet.  He may still tick it himself.
LOOT_NOT_YET = "☐ nothing of it in your bags yet"
#: The recorder has not written two readings today, so the bags cannot say.
BAGS_CANNOT_SAY = "☐ I did this today"
NOT_READ = "not read yet"
VAULT_NOT_READ = "the recorder reads these every 30 minutes; nothing read yet"
#: The Vault's meta counts every objective completed, not only the ones the meta
#: asks for, so a finished week reads 7 of 6 on the account's own answer.  Past
#: the bar it says done - and still says the count, because which of the extra
#: objectives to do is his choice and the number is how he makes it.
VAULT_META = "the {which} meta is {current} of {complete}"
VAULT_META_DONE = "the {which} meta is done, {current} of {complete}"

#: What the Daily crafts row says when no plan wants the crafts not done yet: today's list names today's...
NONE_NEEDS_TODAYS = "none of your projects needs today's {count}"
#: ...and yesterday's list - before his first login since the reset - names the ones it holds, never
#: today's (block 36, section 3; the check of cef1e4f, Finding 5; his 46): "yesterday's list: 3 of 5 done
#: · ... · none of your projects needs those two" - and of one left, "that one".
NONE_NEEDS_THOSE = "none of your projects needs those {count}"
NONE_NEEDS_THAT_ONE = "none of your projects needs that one"


def _count_words(n: int) -> str:
    """The one number-words table (``compass.words.number_words``, block 40, section 3)."""
    from ..words import number_words

    return number_words(n)


def _needs_it(plans: Mapping[str, Plan], store: ProjectStore, what: str) -> str:
    """Which project wants this thing, in one clause, or nothing."""
    wanted = str(what or "").strip().lower()
    for project, plan in _served(store, plans):
        for line in plan.lines:
            if line.step.strip().lower() == wanted and line.state != "DONE":
                return f"{project.name} needs {line.step}"
    return ""


def before_the_reset(row: dict[str, Any], judged: Any) -> dict[str, Any]:
    """A row of the game's lists before his first login since the reset (block 35, section 4b; the check of
    5583e8a, Finding 4): the reset sentence where the ticks were - its short form on the row, the whole sentence the
    phone says on hover (block 41, section 1g), through the one rule (compass.resets.judge) and the one lookup - and
    the list itself as yesterday's or last week's."""
    if judged is None or not getattr(judged, "stale", False):
        return row
    from ..everywhere import NOT_COUNTED_YET

    older = f"{judged.older} list: {row.get('state')}" + (f" · {row['detail']}" if row.get("detail") else "")
    # On one line of the row's narrow state column, the short form; the whole sentence on hover ("state_whole") and
    # in the phone's answer (the checklist's "reset"), unchanged (block 41, section 1g).
    return {**row, "state": NOT_COUNTED_YET.format(older=judged.older), "state_whole": judged.sentence(), "ok": False,
            "detail": older, "reset": True}


def all_done(done: int, of: int) -> bool:
    """Whether a list of the game's is done whole: the row's count is drawn in the checklist's ok colour only then,
    in its not-yet colour otherwise - none done, or some (block 41, section 1e; the block-40 check's Finding 17)."""
    return of > 0 and done >= of


def daily_crafts(account: Any, names: Mapping[int, Any], store: ProjectStore,
                 plans: Mapping[str, Plan], judged: Any = None) -> dict[str, Any]:
    """The five the game limits to one a day, and which of them a plan wants.  The row knows which list
    it shows before it words it (block 36, section 3): yesterday's names "those two", today's "today's two"."""
    from ..account import DAILY_CRAFT_ITEMS

    if account is None or not account.area_observed("dailycrafting"):
        return {"name": "Daily crafts", "state": NOT_READ, "ok": False,
                "detail": "the account read has not carried the daily crafting list yet"}
    yesterdays = judged is not None and bool(getattr(judged, "stale", False))
    done, not_yet = [], []
    for slug, item_id in DAILY_CRAFT_ITEMS.items():
        item = names.get(int(item_id))
        what = getattr(item, "name", None) or slug.replace("_", " ").title()
        (done if slug in account.daily_done else not_yet).append(what)
    said = []
    if done:
        said.append("done: " + ", ".join(sorted(done)))
    if not_yet:
        said.append("not yet: " + ", ".join(sorted(not_yet)))
        wanted = [w for w in (_needs_it(plans, store, n) for n in not_yet) if w]
        said.append("; ".join(dict.fromkeys(wanted)) if wanted
                    else NONE_NEEDS_THAT_ONE if yesterdays and len(not_yet) == 1
                    else (NONE_NEEDS_THOSE if yesterdays else NONE_NEEDS_TODAYS).format(
                        count=_count_words(len(not_yet))))
    # The count in the ok colour only when all are done; else the not-yet colour (block 41, section 1e: "0 of 5
    # done" was drawn green - the colour said the list was read, not that it was done).
    return before_the_reset({"name": "Daily crafts", "state": f"{len(done)} of {len(DAILY_CRAFT_ITEMS)} done",
                             "ok": all_done(len(done), len(DAILY_CRAFT_ITEMS)), "detail": " · ".join(said)}, judged)


def vault_row(account: Any, which: str, judged: Any = None) -> dict[str, Any]:
    """The Wizard's Vault's own daily or weekly panel, as it reads it."""
    name = f"Wizard's Vault, {which}"
    panel = getattr(account, f"wizardsvault_{which}", None) if account is not None else None
    observed = bool(account is not None and account.area_observed(f"wizardsvault_{which}"))
    if not observed or not isinstance(panel, Mapping):
        return {"name": name, "state": NOT_READ, "ok": False, "detail": VAULT_NOT_READ}
    objectives = [o for o in (panel.get("objectives") or ()) if isinstance(o, Mapping)]
    done = [o for o in objectives if int(o.get("progress_current") or 0) >= int(o.get("progress_complete") or 0)
            and int(o.get("progress_complete") or 0) > 0]
    left = [str(o.get("title") or "") for o in objectives if o not in done]
    said = []
    if left:
        said.append("not yet: " + ", ".join(t for t in left if t))
    current = int(panel.get("meta_progress_current") or 0)
    complete = int(panel.get("meta_progress_complete") or 0)
    meta = ""
    if complete:
        words = VAULT_META_DONE if current >= complete else VAULT_META
        meta = words.format(which=which, current=current, complete=complete)
        said.append(meta)
    # "left" and "meta": the row's own words, apart, for the phone to say the box's sentences (block 41, section 1f).
    return before_the_reset({"name": name, "state": f"{len(done)} of {len(objectives)} done",
                             "ok": all_done(len(done), len(objectives)), "detail": " · ".join(said),
                             "left": [t for t in left if t], "meta": meta}, judged)


#: What an activity the API ticks says instead of a tick box.  A wing is many
#: encounters and a dungeon many paths, so the row counts them rather than
#: answering yes or no to a thing he half did.
#: No noun: "1 of 4 done this week" is what he is counting, and naming the parts
#: only raises the question of whether a checkpoint is a boss.
DONE_OF = "{done} of {total} done {when}"
RIFT_PROGRESS = "{done} of {total} this week"
RIFT_UNSTARTED = "not started this week"
DONE_WHEN = "done {when}"
NOT_DONE_WHEN = "not done {when}"
THIS_WEEK, TODAY = "this week", "today"


def _seen(account: Any, area: str) -> set[str] | None:
    """What the API says he has done in one area, or None when nobody has read
    it - which is never the same as having done none of it."""
    if account is None or not account.area_observed(area):
        return None
    return set(getattr(account, area, ()) or ())


#: Which reset starts each API-ticked kind's list again (compass.resets): the raids and the rifts weekly, the rest
#: daily - and the account's area each is read from (its own read time is the reset check's second guard).
_TRACK_OF_KIND = {"wing": "weekly", "encounter": "weekly", "dungeon": "daily", "path": "daily",
                  "worldboss": "daily", "mapchest": "daily", "rift": "weekly"}
_AREA_OF_KIND = {"wing": "raids", "encounter": "raids", "dungeon": "dungeons", "path": "dungeons",
                 "worldboss": "worldbosses", "mapchest": "mapchests", "rift": "achievements"}


#: The account's areas the checklist's three game rows are read from, in the rows' order.
GAME_LIST_AREAS: tuple[str, ...] = ("dailycrafting", "wizardsvault_daily", "wizardsvault_weekly")
#: When a ticked row's own list was read, in the dotted details of the checklist and the pinned rows (block 40,
#: section 6; the box's sentences say "Read at 19:51.").
READ_AT_DETAIL = "read at {clock}"


def list_read_words(account: Any, area: str) -> str:
    """"read at 19:51": when one of the account's lists was itself read, on his clock; "" when never read."""
    from ..resets import list_read_at

    when = list_read_at(account, area) if area else None
    return READ_AT_DETAIL.format(clock=f"{when.astimezone():%H:%M}") if when is not None else ""


def the_list_judged(judged: Mapping[str, Any] | None, account: Any, area: str, track: str) -> Any:
    """THE RESET CHECK for one of the account's lists (compass.resets, block 40, section 2): the track's judgement -
    last_modified after the reset, and not every list the same as before it - and the list's own read after the
    reset (``resets.area_judged``)."""
    from ..resets import list_judged

    return list_judged(judged, account, area, track)


def api_progress(account: Any, activity: Any, lists: Any = None,
                 judged: Mapping[str, Any] | None = None) -> tuple[str, bool]:
    """What an API-ticked activity says in the state column, and whether it
    is finished, from the account.

    Never a zero standing in for an unread area: an area the recorder has not
    reached says so, here as everywhere else.  Before his first login since the
    reset that starts its list again, the reset sentence, never yesterday's tick
    (block 35, section 4b).
    """
    key = str(getattr(activity, "key", "") or "")
    what, _, which = key.partition(":")
    track = the_list_judged(judged, account, _AREA_OF_KIND.get(what, ""), _TRACK_OF_KIND.get(what, ""))
    if track is not None and getattr(track, "stale", False) and account is not None:
        return track.sentence(), False
    if what == "wing":
        wing = next((w for w in (lists or {}).get("wings", ()) if w.id == which), None)
        done = _seen(account, "raids")
        if wing is None or done is None:
            return NOT_READ, False
        count = sum(1 for e in wing.encounters if e.id in done)
        return (DONE_OF.format(done=count, total=len(wing.encounters), when=THIS_WEEK),
                count == len(wing.encounters))
    if what == "dungeon":
        dungeon = next((d for d in (lists or {}).get("dungeons", ()) if d.id == which), None)
        done = _seen(account, "dungeons")
        if dungeon is None or done is None:
            return NOT_READ, False
        count = sum(1 for p in dungeon.paths if p.id in done)
        return (DONE_OF.format(done=count, total=len(dungeon.paths), when=TODAY),
                count == len(dungeon.paths))
    for what_it_is, area, when in (("encounter", "raids", THIS_WEEK), ("path", "dungeons", TODAY),
                                   ("worldboss", "worldbosses", TODAY),
                                   ("mapchest", "mapchests", TODAY)):
        if what == what_it_is:
            done = _seen(account, area)
            if done is None:
                return NOT_READ, False
            return ((DONE_WHEN if which in done else NOT_DONE_WHEN).format(when=when),
                    which in done)
    if what == "rift":
        if account is None or not account.area_observed("achievements"):
            return NOT_READ, False
        progress = account.achievement(int(which)) if which.isdigit() else None
        if progress is None or not getattr(progress, "started", False):
            return RIFT_UNSTARTED, False
        rift = next((r for r in (lists or {}).get("rifts", ()) if str(r.achievement_id) == which), None)
        total = int(getattr(progress, "maximum", 0) or (rift.tiers if rift else 5))
        count = int(getattr(progress, "current", 0) or 0)
        return RIFT_PROGRESS.format(done=count, total=total), count >= total
    return NOT_READ, False


#: Compass does not price a parking spot.  The owner decided on 2026-09-14
#: that the gold beside one is Fast Farming's own figure, copied out of his
#: seed list and labelled as his: pricing fifty-three spots was fifty-three
#: value walks, half a minute of them, for a fold he opens now and then.
#: The figure rides on the spot itself, from compass.sources.wiki_spots.


def _feeds(spot: Any, plans: Mapping[str, Plan], store: ProjectStore) -> str:
    """Which active project this spot's loot is wanted by, if any."""
    wanted: list[str] = []
    for project in store.active:
        plan = plans.get(project.name)
        if plan is None:
            continue
        needs = {line.step for line in plan.lines if line.state != "DONE"}
        for gives in spot.gives:
            if gives.get("item") in needs:
                wanted.append(f"feeds {project.name}: {gives['item']}")
                break
    return " · ".join(wanted)


def _plain_place(place: Any) -> str:
    """A place as a way names it, without the wiki's "#gather1" sub-object, its spaces and case set aside."""
    return " ".join(str(place or "").split("#", 1)[0].split()).lower()


def is_the_spot(place: Any, spot: Any) -> bool:
    """Whether a way's place is the parking spot itself: its wiki page, its own name, or a name Fast Farming gives it."""
    said = _plain_place(place)
    names = (getattr(spot, "page", ""), getattr(spot, "what", ""), *(getattr(spot, "also_called", ()) or ()))
    return bool(said) and said in {_plain_place(n) for n in names if n}


def own_items(spot: Any, ways_of: Any) -> tuple[int, ...]:
    """The items a parking spot gives that nothing else in the game's data gives (block 57, section 4; his 425): those
    whose every way on record - ``ways_of(item_id, name)``, the one lookup's ``every_way`` (the wiki's item-keyed
    facts, gw2.app's item pages, the recipes, the vendors, the achievements, the trading post, the drop and salvage
    research) - is the spot itself (``is_the_spot``).  Large Chest of Vigilance has none: each of its 15 items comes from
    elsewhere too (Cotton Scrap, Iron Ingot, unidentified gear...), and they rose on any day he played."""
    found = []
    for give in getattr(spot, "gives", ()) or ():
        item_id = give.get("item_id")
        if item_id is None:
            continue
        others = [way for way in ways_of(int(item_id), str(give.get("item") or ""))
                  if not is_the_spot(getattr(way, "place", ""), spot)]
        if not others:
            found.append(int(item_id))
    return tuple(found)


#: A bags' spot's row names the items the bags watch first (block 58, section 3; his 430): "watched: Garden Potato
#: Eye, Purple Potato · also Dandelion Blossom, Potato, Pouch of Green Pigment".
WATCHED_ITEMS = "watched: {watched}"
ALSO_ITEMS = "also {also}"


def spot_item_words(spot: Any, own: Sequence[int] | None) -> str:
    """The item words of a parked spot's row: on a spot the bags answer for (``own``, its own items - the 12 bags'
    spots) the watched items first, in the spot's order, then up to three of its other items; on a spot that is his own
    tick (no own items) its first three items, as before (block 58, section 3)."""
    gives = list(getattr(spot, "gives", ()) or ())
    ids = {int(i) for i in (own or ())}
    watched = [g["item"] for g in gives if g.get("item_id") is not None and int(g["item_id"]) in ids]
    if not watched:
        return ", ".join(g["item"] for g in gives[:3])
    rest = [g["item"] for g in gives if not (g.get("item_id") is not None and int(g["item_id"]) in ids)][:3]
    words = WATCHED_ITEMS.format(watched=", ".join(watched))
    return f"{words} · {ALSO_ITEMS.format(also=', '.join(rest))}" if rest else words


def own_items_by_spot(spots: Mapping[str, Any] | None, ways_of: Any) -> dict[str, tuple[int, ...]]:
    """``own_items`` for every parking spot, by its name (``AppState.spots_own``)."""
    return {what: own_items(spot, ways_of) for what, spot in (spots or {}).items()}


def landed_by_spot(mine: Any, spots: Mapping[str, Any] | None, archive: Any,
                   now: _dt.datetime | None = None,
                   own: Mapping[str, Sequence[int]] | None = None) -> dict[str, bool | None]:
    """Whether what each parked spot gives has reached his bags since the day began, by the spot's name - worked out
    ONCE per screen build for every parked spot together (block 56, section 1): the Do next line and Your list read
    the same answer, where each used to ask it for itself, twice per spot, 22 s a time.  A spot not here: cannot say.

    ``own``: the items each spot alone gives (``own_items_by_spot``, the window's ``AppState.spots_own``) - the bags
    answer for a spot only by those, and a spot with none is not asked: its chip is his own tick (block 57, section 4;
    his 425).  None: every item the spot gives, as before (a caller that has no sources to measure with)."""
    if archive is None:
        return {}
    wanted = {activity.what: ([g.get("item_id") for g in spot.gives if g.get("item_id") is not None] if own is None
                              else list(own.get(activity.what) or ()))
              for activity, spot in parked_spots(mine, spots) if spot is not None}
    wanted = {what: ids for what, ids in wanted.items() if ids}
    if not wanted:
        return {}
    from ..account import landed_today_for

    try:
        return landed_today_for(archive, wanted, now)
    except Exception:                                # noqa: BLE001 - unreadable is "cannot say"
        return {}


def parking(mine: Any, store: ProjectStore, plans: Mapping[str, Plan],
            spots: Mapping[str, Any] | None = None, graph: Any = None,
            reading: bool = False) -> dict[str, Any]:
    """The spot list, folded under Your list.

    Spots that feed a project come first, because that is why he would park at
    one today; the rest follow by what a visit is worth.  Nothing is parked
    until he parks it, and no row ever names a character.
    """
    from ..sources.wiki_spots import unmapped

    parked = {a.what.lower() for a in getattr(mine, "activities", ())
              if a.kind == PARKING_KIND}
    rows: list[dict[str, Any]] = []
    for spot in (spots or {}).values():
        feeds = _feeds(spot, plans, store)
        # Fast's own figure, carried on the spot.  Nothing here prices anything:
        # fifty-three spots was fifty-three value walks, half a minute of them,
        # for a fold he opens now and then.
        gives = ", ".join(g["item"] for g in spot.gives[:4])
        if len(spot.gives) > 4:
            gives += f", and {len(spot.gives) - 4:,} more"
        if not gives:
            gives = GIVES_NOT_ON_THE_PAGE
        if spot.needs:
            gives = f"{gives} · needs {spot.needs}"
        rows.append({"name": spot.what, "where": spot.where, "waypoint": spot.waypoint,
                     "gives": gives, "often": spot.how_often,
                     "feeds": feeds or (FEEDS_UNREAD if reading else FEEDS_NOTHING),
                     "worth": spot.fast_profit, "parked": spot.what.lower() in parked,
                     "action": PARKED if spot.what.lower() in parked else PARK_HERE,
                     "also_called": ", ".join(spot.also_called), "note": spot.note,
                     "order": spot.fast_row if spot.fast_row is not None else 999})
    # What feeds a project first, because that is why he would park at one today;
    # then Fast's own order, which is the order of the rows on his page.  His
    # row number, not his gold: nothing here does arithmetic on his figure.
    rows.sort(key=lambda r: (0 if r["feeds"] not in (FEEDS_NOTHING, FEEDS_UNREAD) else 1,
                             r["order"], r["name"]))
    for row in rows:
        row.pop("order", None)
    return {"title": PARKING_TITLE, "subline": f"{PARKING_SUB} · {WORTH_MEANS}",
            "columns": [{"key": k, "label": l} for k, l in PARKING_COLUMNS],
            "rows": rows, "show": SHOW_THE_LIST, "hide": HIDE_THE_LIST,
            # What the button says the moment he presses it, before the post has answered (block 55, section 3).
            "actions": {"park": PARK_HERE, "parked": PARKED},
            "unmapped": [{"what": u.what, "why": u.why_not} for u in unmapped()]}


def parked_spots(mine: Any, spots: Mapping[str, Any] | None = None,
                 graph: Any = None) -> list[tuple[Any, Any]]:
    """The spots he has parked at, with what each one knows about itself."""
    found: list[tuple[Any, Any]] = []
    for activity in getattr(mine, "activities", ()):
        if activity.kind != PARKING_KIND:
            continue
        found.append((activity, (spots or {}).get(activity.what)))
    return found


def loot_your_spots(mine: Any, spots: Mapping[str, Any] | None = None, graph: Any = None,
                    now: _dt.datetime | None = None, archive: Any = None,
                    landed: Mapping[str, bool | None] | None = None,
                    own: Mapping[str, Sequence[int]] | None = None) -> Action | None:
    """One line for every parked spot, or none when he has parked at none.

    However many spots he parks at, they are one line: a round of daily clicks
    is one thing to go and do, and a Do next list with nine of them in it is a
    list about parking rather than about his projects.  The spots themselves are
    behind the fold, each with its waypoint.

    ``landed``: the bags' answers the screen worked out once (``landed_by_spot``); asked here when not given.
    ``own``: the items each parking spot alone gives (``AppState.spots_own``) - each row names its items in the very
    words of Your list's row (``spot_item_words``: the watched items on the 12 bags' spots; block 59, section 3).
    """
    parked = parked_spots(mine, spots, graph)
    if not parked:
        return None
    if landed is None:
        landed = landed_by_spot(mine, spots, archive, now)
    behind: list[dict[str, Any]] = []
    total = 0
    priced = 0
    waypoints: list[str] = []
    done = 0
    for activity, spot in parked:
        # Done today means the same thing here as on his list: his own tick, or
        # the bags having answered for him.
        bags = landed.get(activity.what) if spot is not None else None
        if activity.ticked(now) or bags:
            done += 1
        worth = spot.fast_profit if spot is not None else None
        if worth is not None:
            total += worth
            priced += 1
        code = spot.waypoint if spot is not None else ""
        if code and code not in waypoints:
            waypoints.append(code)
        behind.append({"step": activity.what, "need": 1,
                       "have": 1 if (activity.ticked(now) or bags) else 0,
                       "get": _plainly(worth) if worth is not None else "not priced",
                       "time": "a click", "item_id": None,
                       "how": " · ".join(p for p in (
                           spot.where if spot is not None else "",
                           spot_item_words(spot, (own or {}).get(activity.what))
                           if spot is not None else "")
                           if p),
                       "waypoints": [code] if code else []})
    what = f"{LOOT_YOUR_SPOTS}: {len(parked):,} spot" + ("" if len(parked) == 1 else "s")
    if priced:
        what += f", about {_plainly(total)}"
    why = "you parked these; they reset once a day for each character"
    if priced:
        why = f"{why} · {WORTH_MEANS}"
    return Action(number=0, project="", priority="Low", what=what,
                  time="a click each", marked=f"{done} of {len(parked):,} today",
                  step=LOOT_YOUR_SPOTS, where="", cost=_plainly(total) if priced else "",
                  why=why, waypoints=waypoints, behind=behind, kind="earn")


def checklist(account: Any, mine: Any, store: ProjectStore, plans: Mapping[str, Plan],
              names: Mapping[int, Any] | None = None, now: _dt.datetime | None = None,
              lists: Mapping[str, Any] | None = None,
              spots: Mapping[str, Any] | None = None, graph: Any = None,
              archive: Any = None, reading: bool = False,
              judged: Mapping[str, Any] | None = None,
              landed: Mapping[str, bool | None] | None = None,
              own: Mapping[str, Sequence[int]] | None = None) -> dict[str, Any]:
    """Today, in two halves: what the game keeps a list of, and the spots he parks at - his own rows and their
    add row live in the Appointments box since block 40 (section 3; the picture's P3, "all in one place").

    Before his first login since a reset the game's lists of that reset are
    yesterday's (or last week's): their rows say the reset sentence instead of
    the ticks, by the one rule the phone uses (compass.resets, block 35,
    section 4b), and ``reset`` carries each sentence once for the phone.

    ``landed``: the bags' answers for the parked spots the screen worked out once (``landed_by_spot``); asked here
    when not given."""
    from ..resets import account_judged

    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    judged = judged if judged is not None else account_judged(account, archive, now)
    if landed is None:
        landed = landed_by_spot(mine, spots, archive, now)
    # "Saturday 13 September": the day without a leading zero, which Windows
    # and Linux spell differently, so it is trimmed rather than formatted.
    local = now.astimezone()
    day = f"{local:%A} {local.day} {local:%B}"
    rows = [daily_crafts(account, names or {}, store, plans,
                         the_list_judged(judged, account, "dailycrafting", "daily")),
            vault_row(account, "daily", the_list_judged(judged, account, "wizardsvault_daily", "daily")),
            vault_row(account, "weekly", the_list_judged(judged, account, "wizardsvault_weekly", "weekly"))]
    # Each row says when ITS list was read - the area's own read, never the newest file of any job (block 40,
    # section 6; the facts' F1.12: the ten-minute holdings read made "read 4 minutes ago" up to ten minutes fresher
    # than the lists).
    for row, area in zip(rows, GAME_LIST_AREAS):
        read = list_read_words(account, area)
        if read:
            row["detail"] = f"{row['detail']} · {read}" if row.get("detail") else read
    yours = []
    for activity in getattr(mine, "activities", ()):
        if activity.kind != PARKING_KIND:
            continue                     # his own rows are the Appointments box's since block 40 (section 3)
        ticked = activity.ticked(now)
        by_api = activity.by_the_api
        detail = [activity.cadence]
        detail.append(f"{activity.kind}, ticked by the API" if by_api
                      else "your own words, typed by you; the API cannot see it, so you tick it")
        if activity.at:
            detail.append(f"at {activity.at}")
        needs = _needs_it(plans, store, activity.what)
        if needs:
            detail.append(needs)
        state, ok = (api_progress(account, activity, lists, judged) if by_api
                     else ((YOUR_TICKED if ticked else YOUR_TICK), ticked))
        row = {"id": activity.id, "name": activity.what, "state": state, "ok": ok,
               "by_api": by_api, "ticked": ticked, "detail": " · ".join(detail)}
        # A parked spot says where to go and what it gives, which is the whole
        # of why it is on the list.
        if activity.kind == PARKING_KIND:
            spot = (spots or {}).get(activity.what)
            row["waypoint"] = spot.waypoint if spot is not None else ""
            row["where"] = spot.where if spot is not None else ""
            row["detail"] = " · ".join(
                [p for p in (spot.where if spot is not None else "",
                             spot_item_words(spot, (own or {}).get(activity.what)) if spot is not None else "",
                             "parked by you") if p])
            # The bags answer for him when they can: more of what the spot gives
            # than there was this morning is the loot having landed.  When they
            # cannot say - one reading today, or none - he ticks it himself, and
            # his own tick always wins.
            bags = landed.get(activity.what) if spot is not None else None
            if not ticked and bags is not None:
                row["state"] = LOOT_LANDED if bags else LOOT_NOT_YET
                row["ok"] = bags
                row["ticked"] = bags
            elif not ticked and bags is None:
                row["state"] = BAGS_CANNOT_SAY
            if ticked:
                # His tick taken back: what the bags say, as for a row he never ticked.
                untick = ((LOOT_LANDED if bags else LOOT_NOT_YET, bool(bags)) if bags is not None
                          else (BAGS_CANNOT_SAY, False))
                row["pressed"] = {"state": untick[0], "ticked": untick[1]}
            elif row["ticked"]:
                # The bags answered for him: the chip is not a button (block 56, section 5; the block-55 check's
                # Finding 3) - a press took back a tick he never gave, changed nothing and saved his list again.
                row["by_the_bags"] = True
            else:
                row["pressed"] = {"state": YOUR_TICKED, "ticked": True}
        yours.append(row)
    # When the game's lists themselves were read - the newest of their own reads (block 40, section 6), not the
    # newest file of any job.
    from ..resets import list_read_at

    lists_read = [t for t in (list_read_at(account, area) for area in GAME_LIST_AREAS) if t is not None]
    read = _read_ago((now - max(lists_read)).total_seconds() / 60.0 if lists_read else None)
    from .ages import ahead_words

    if account is not None and ahead_words(getattr(account, "account_at", ""), now):
        read = f"read {ahead_words(account.account_at, now)}"
    failed = getattr(account, "account_failed", "") if account is not None else ""
    if failed:
        read = failed
    if getattr(account, "not_read_for_want_of_a_key", False):
        read = NO_KEY_NOT_READ
    stale = [one for one in (judged.get("daily"), judged.get("weekly")) if one is not None and one.stale]
    return {"title": CHECKLIST_TITLE,
            "subline": f"{CHECKLIST_SUBLINE.format(day=day)} · {read}",
            "game_lists": GAME_LISTS, "your_list": YOUR_LIST, "rows": rows, "yours": yours,
            # Each reset sentence once, for a reader that says the rows in a sentence (the phone's Do next).
            "reset": [one.sentence() for one in stale] if account is not None else [],
            "parking": parking(mine, store, plans, spots, graph, reading)}


# ---------------------------------------------------------- the screen ----

SCREEN_TITLE = "Command Center"


#: What the intro says while the plans are being worked out.  With a measured
#: number, never a typed one: "a few seconds" was sixty-nine on his machine.
STILL_READING = "Working out what to do next. This reads every project's plan"
STILL_READING_SECONDS = "; last time it took {seconds:.0f} seconds."
STILL_READING_UNMEASURED = "; this is the first time, so how long is not on record yet."
#: ...and what the Do next panel itself says meanwhile.
READING_PLAN = "Reading {project}'s plan, {done} of {total}"
READING_PLANS = "Reading your projects' plans"
#: The two panels that cannot be filled in until the plans exist say so, rather
#: than standing empty and looking like an answer.
WAITING_FOR_PLANS = "filled in when the plans are read"


def reading_words(seconds: float | None = None) -> str:
    """The intro sentence, with the last measured duration or without one."""
    if seconds is None:
        return STILL_READING + STILL_READING_UNMEASURED
    return STILL_READING + STILL_READING_SECONDS.format(seconds=seconds)


def reading_which(project: str = "", done: int = 0, total: int = 0) -> str:
    """What the Do next panel says while it waits."""
    if project and total:
        return READING_PLAN.format(project=project, done=max(1, done), total=total)
    return READING_PLANS


# ------------------------------------------------------- the quiet line --
# One line under the intro, from his board of 2026-09-14.  It counts what
# happened while he was not looking and it does nothing else: nothing sounds
# from it, nothing pops up, and each part opens its own screen - the watch part
# the Item tab, resting on his watch list (block 34, section 5: the list lives on
# the Item tab now; it was a box on the Market screen), the store part the Gem
# store tab.  (A met watch sounds on the PC he plays on since block 34, section
# 4 - the window's player, not this line; the note's words are his board's.)

SINCE = "Since you last looked, {clock}:"
#: ...and what it says on a window that has never had this screen open.
SINCE_FIRST = "Since Compass started:"
NOTHING_WATCHED = "nothing on your watch list"
#: The store part speaks of what he watches only (block 13, 5e; his "Agreed.").
NO_STORE_CHANGES = "nothing new on what you watch in the gem store"
MET = "{count:,} watch condition met"
MET_MANY = "{count:,} watch conditions met"
STORE_CHANGE = "{count:,} thing you watch changed in the gem store"
STORE_CHANGES = "{count:,} things you watch changed in the gem store"
#: Since block 35 a met watch sounds on the PC he plays on, so the line no longer says nothing sounds (block
#: 36, section 3; the check of cef1e4f, Finding 4; his approval of these words, 30 September 03:4x).
QUIET_NOTE = "each part opens its own screen · nothing pops up"
#: What the store part opens: the Gem store tab with the "watched" filter on.
OPENS_THE_WATCHED = "gemstore:watched"
#: ...and the watch part: the Item tab, resting on his watch list (block 34, section 5).
OPENS_THE_LIST = "item:watch-list"
#: How many forges are said before the rest are folded into "and N more".
FORGES_SHOWN = 3


def met_words(count: int) -> str:
    if not count:
        return NOTHING_WATCHED
    return (MET if count == 1 else MET_MANY).format(count=count)


def store_words(count: int) -> str:
    if not count:
        return NO_STORE_CHANGES
    return (STORE_CHANGE if count == 1 else STORE_CHANGES).format(count=count)


def forged_words(said: Sequence[str]) -> str:
    """"Gift of Darkness forged at 18:26, matched the known recipe", and the rest folded."""
    shown = list(said[:FORGES_SHOWN])
    hidden = len(said) - len(shown)
    if hidden > 0:
        shown.append(f"{hidden:,} more")
    return " · ".join(shown)


def quiet_line(*, last_looked: str = "", met: int = 0, store: int = 0,
               forged: Sequence[str] = ()) -> dict[str, Any]:
    """"Since you last looked, 23:00: 2 watch conditions met · 1 store change".

    Both halves are links - the watch half to the Item tab, resting on his watch
    list, the store half to the Gem store tab - and both say so when there is
    nothing: an empty line would read as a screen that had forgotten to say
    anything.

    A forge Compass matched to a recipe already on record is said here too, once,
    and then never again: "Gift of Darkness forged at 18:26, matched the known
    recipe" (block 4, section 1.3).  Nothing was asked and nothing is waiting, so
    it is a sentence rather than a count, and when there was none it is not shown
    at all - the two halves above always say themselves, this one has nothing to
    report when nothing was forged.
    """
    from .ages import clock

    said = clock(last_looked)
    forged = [str(s) for s in forged if str(s).strip()]
    parts = [
        {"key": "watch", "words": met_words(int(met)), "count": int(met), "opens": OPENS_THE_LIST},
        {"key": "gems", "words": store_words(int(store)), "count": int(store),
         "opens": OPENS_THE_WATCHED},
    ]
    if forged:
        parts.append({"key": "forged", "words": forged_words(forged), "count": len(forged),
                      "opens": ""})
    return {
        "lead": SINCE.format(clock=said) if said else SINCE_FIRST,
        "since": str(last_looked or ""),
        "parts": parts,
        "note": QUIET_NOTE,
        "anything": bool(met or store or forged),
    }


def build(store: ProjectStore, plans: Mapping[str, Plan], *, account: Any = None, mine: Any = None,
          names: Mapping[int, Any] | None = None, events: Mapping[str, Mapping[str, Any]] | None = None,
          lists: Mapping[str, Any] | None = None, spots: Mapping[str, Any] | None = None,
          graph: Any = None, archive: Any = None, prices_from: str = "",
          pricing: bool = False, reading: bool = False, reading_seconds: float | None = None,
          reading_project: str = "", reading_done: int = 0,
          quiet: dict[str, Any] | None = None,
          watched: Sequence[Mapping[str, Any]] | None = None,
          now: _dt.datetime | None = None, reference_dir: str | Path | None = None,
          box_plans: Mapping[str, Plan] | None = None,
          own: Mapping[str, Sequence[int]] | None = None) -> dict[str, Any]:
    """Everything the screen shows, in the order it shows it.

    With ``reading`` set the plans are not built yet.  The three panels that do
    not need one - the checklist, the appointments and the gauges - are answered
    from the account snapshot and the event data straight away, and Do next says
    what it is doing instead of standing empty.  A plan is a minute's work and
    he watched it as five blank boxes.

    ``box_plans``: the plans the Appointments box is drawn from while the plans are worked out again - the last
    ones worked out (``AppState.plans_for_the_box``) - so its rows never empty and the overlay's "Next", its first
    row, never flips; its "Plans being read" words only when there are none yet (block 41, section 1b).

    ``own``: the items each parking spot alone gives (``landed_by_spot``; block 57, section 4).
    """
    from ..resets import account_judged

    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    quiet = quiet if quiet is not None else quiet_line()
    # The reset rule once for the screen: the checklist's rows and the pins' ticks (block 35, section 4b).
    judged = account_judged(account, archive, now)
    actions = actions_for(store, plans, account, reading_seconds if reading else None)
    # The bags' answer for every parked spot, once for the screen: the Do next line and Your list both read it
    # (block 56, section 1).
    landed = landed_by_spot(mine, spots, archive, now, own)
    looting = loot_your_spots(mine, spots, graph, now, archive, landed=landed, own=own)
    if looting is not None:
        actions = actions + [looting]
        for number, action in enumerate(actions, start=1):
            action.number = number
    # Nothing to show is said where the rows go, never "6 shown" over an empty box
    # (block 27, section 6): no project yet, or the plans' own reasons.
    none = "" if actions or reading else nothing_to_do(store, plans)
    count = (f"{SHOWN} shown" if actions or reading else
             NOTHING_TO_SHOW_YET if store_state(store) == STORE_NO_PROJECT else NOTHING_TO_SHOW)
    bars = [g.to_dict() for g in gauges_for(store, plans, actions)]
    return {
        "title": SCREEN_TITLE,
        # What the screen is doing, in words that were measured rather than
        # typed, and empty while there is nothing to wait for.
        "reading": bool(reading),
        "intro": reading_words(reading_seconds) if reading else "",
        # The one quiet line, under the intro: what happened while he was not
        # looking, counted and never announced.
        "quiet": quiet,
        "reading_what": (reading_which(reading_project, reading_done, len(store.active))
                         if reading else ""),
        # Every cost on this panel is gold prices and currency rates together,
        # and the panel says how old the oldest of them is rather than leaving
        # him to assume they are of this minute.
        "do_next": {"title": TITLE,
                    # While the plans are first read the prices age would be the sweep's alone, fresher
                    # than the truth (the check of 687be43, Finding 12): "being worked out" instead (block 34, 10c).
                    "subline": f"{SUBLINE} · {count} · {price_age(prices_from, now, pricing or reading)}",
                    "columns": [{"key": k, "label": l} for k, l in COLUMNS],
                    "actions": [a.to_dict() for a in actions], "shown": SHOWN, "none": none,
                    "rest": the_rest(actions), "view_the_rest": VIEW_THE_REST,
                    "plan_link": PLAN_LINK, "tick": TICK},
        "map": map_panel(),
        "gauges": {"title": GAUGES_TITLE,
                   "subline": (f"{GAUGES_SUBLINE} · {WAITING_FOR_PLANS}" if reading
                               else GAUGES_SUBLINE),
                   "bars": bars,
                   # Never a blank box under the heading (block 27, section 6).
                   "none": "" if bars or reading else gauges_none(store)},
        # What the game is stopping, and what nobody knows a way to: a High
        # project with ninety-six shut steps used to look fine here (block 11,
        # section 9).
        "shut": what_is_shut(store, plans),
        "appointments": appointments(store, plans if box_plans is None else box_plans, mine, events, now,
                                     reading and box_plans is None,
                                     account=account, lists=lists, watched=watched, judged=judged,
                                     reference_dir=reference_dir, names=names),
        "checklist": checklist(account, mine, store, plans, names, now, lists, spots, graph,
                               archive, reading, judged=judged, landed=landed, own=own),
    }


def print_do_next(store: ProjectStore, plans: Mapping[str, Plan], account: Any = None,
                  shown: int = SHOWN) -> str:
    """The Do next panel as text: the lines shown, and how many follow.

    The same words the screen draws, out of the same ``actions_for``, so a
    commit can show this panel beside the plans it already prints.  These two
    screens share the plan's words, and the one time only one of them was
    re-read after those words changed, "Earn 3 Gift of Battle" became "Earn not
    priced: it is earned, not bought" and nothing caught it.
    """
    actions = actions_for(store, plans, account)
    lines = [f"{TITLE}: {len(actions):,} in all, {min(shown, len(actions))} shown"]
    for action in actions[:shown]:
        chips = " ".join(action.waypoints)
        lines.append(f"  {action.number}. {action.what}")
        where = action.where or "(nowhere named)"
        lines.append(f"     {where}{(' ' + chips) if chips else ''}")
    rest = max(0, len(actions) - shown)
    lines.append(f"  and {rest:,} more" if rest else "  and nothing after them")
    return chr(10).join(lines)


__all__ = ["Action", "actions_for", "print_do_next", "the_rest", "why_now", "short_cap", "group_key",
           "WORKING_OUT", "WORKING_OUT_SECONDS", "WORKING_OUT_UNMEASURED",
           "Gauge", "gauges_for", "map_panel", "appointments", "rows_in_order", "checklist", "daily_crafts",
           "what_is_shut", "BLOCKED_TITLE", "BLOCKED_SUBLINE", "NOTHING_SHUT", "NOT_KNOWN_LINE",
           "vault_row", "next_window", "build",
           "SHOWN", "TITLE", "SUBLINE", "COLUMNS", "VIEW_THE_REST", "PLAN_LINK", "TICK",
           "GAUGES_TITLE", "GAUGES_SUBLINE", "MAP_TITLE", "MAP_SUBLINE", "MAP_PIN",
           "MAP_BUTTON", "NOT_MEASURED", "SCREEN_TITLE",
           "APPOINTMENTS_TITLE", "APPOINTMENTS_SUBLINE", "NO_TIMED_META", "NO_TIMED_META_UNREAD", "NO_PINS", "PIN_BOX",
           "CHECKLIST_TITLE", "CHECKLIST_SUBLINE", "GAME_LISTS", "YOUR_LIST", "YOUR_TICK",
           "YOUR_TICKED", "OWN_WORDS_NOTE", "ADD_BOX", "NOT_READ", "VAULT_NOT_READ",
           "VAULT_META", "VAULT_META_DONE", "FORGE_WHERE", "MISTLOCK_PASSKEYS",
           "api_progress", "RIFT_UNSTARTED", "reading_words", "reading_which",
           "STILL_READING", "STILL_READING_SECONDS", "STILL_READING_UNMEASURED",
           "READING_PLAN", "READING_PLANS", "WAITING_FOR_PLANS",
           "NO_PROJECTS", "NOTHING_TO_DO", "EVERY_PROJECT_DONE", "NOTHING_TO_SHOW_YET", "NOTHING_TO_SHOW",
           "GAUGES_NO_PROJECTS", "GAUGES_NONE", "nothing_to_do", "unread_words",
           "store_state", "gauges_none", "STORE_UNREADABLE", "STORE_NO_PROJECT", "STORE_ALL_DONE", "STORE_PROJECTS"]
