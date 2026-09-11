"""The plan: every requirement of a goal, resolved to a step he can go and do.

One line per thing he must act on.  The line says what state it is in, what kind
of doing it is, what it is, how many are needed, how many he holds account-wide,
what the rest costs in the currency it is actually paid in, how long it takes,
and how, where and with whom it is done.

Three sources feed it and no others:

* the cost model, which already knows how to buy, craft, forge and redeem a
  thing, what the account holds, which crafts are limited to so many a day, who
  has the discipline and where the vendor stands;
* the requirement walk, which knows what a collection or an achievement asks for;
* the earned-by-playing table, for the things no database can answer - a reward
  track, world completion - where the owner's own knowledge is the source.

Where none of the three can answer, the line says so in those words.  It never
says "not done" and never shows a zero it has invented.

**Time.**  Only three kinds of time are ever shown:

1. a wait set by arithmetic - so many a day, so many crafts a day, a weekly
   reset - counted across the whole plan;
2. an activity of known length, from the earned-by-playing table, as "about N h";
3. open-ended earning, at the owner's own measured pace.

There is no fourth kind.  When a step is open-ended and his pace has not been
measured, the line says the pace is not measured yet rather than guessing.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from ..graph.model import Item, Step, format_gold
from ..graph.valuation import CostResult, Graph
from .earned import Earned, EarnedTable
from .model import Project

#: The states, in the order the plan is read.
READY, WAITING, BLOCKED, DONE = "READY", "WAITING", "BLOCKED", "DONE"

#: The kinds of doing.  Four, and no others reach the screen.
BUY, CRAFT, EARN, FORGE = "buy", "craft", "earn", "forge"

#: Steps whose inputs are themselves steps.  A vendor's price is walked as well
#: as a recipe's: 250 Orrian Pearls is a thing he has to get.
DESCEND_INTO: frozenset[str] = frozenset(
    {"craft", "forge", "open", "salvage", "redeem", "use", "vendor_buy"})

#: The cost model's own kinds, mapped onto those four.
KIND_OF: Mapping[str, str] = {
    "tp_buy": BUY, "vendor_buy": BUY, "currency": BUY, "redeem": BUY, "gem": BUY,
    "craft": CRAFT,
    "forge": FORGE,
    "open": EARN, "salvage": EARN, "salvage_held": EARN, "use": EARN,
}

#: How many lines the panel shows before "show all N".  Nothing scrolls inside
#: the panel: the rest fold.
SHOWN = 10

#: What a line is worth in the order: lowest first.  Work he can do comes before
#: work he cannot, and finished work sits with the ready work rather than being
#: pushed under the blocked work, where it would read as a problem.
STATE_ORDER: Mapping[str, int] = {READY: 1, DONE: 2, WAITING: 3, BLOCKED: 4}


@dataclass(frozen=True)
class Column:
    """One column of the plan, named and sized once."""

    key: str
    label: str
    #: The width from the owner's design, as CSS.  Kept here rather than in the
    #: stylesheet so the screen, the printed plan and the tests cannot drift.
    width: str
    #: Numbers are set in the tabular figures and pushed right.
    numeric: bool = False


#: One shared column list, in the order and at the widths of the design session.
#: The screen, the printed plan and the tests all take their headers from here
#: and nowhere else.
COLUMNS: tuple[Column, ...] = (
    Column("state", "", "84px"),          # the chip carries the word; the header is blank
    Column("kind", "kind", "70px"),
    Column("step", "step", "1 1 300px"),
    Column("need", "need", "60px", numeric=True),
    Column("have", "have", "60px", numeric=True),
    Column("get", "to get the rest", "120px"),
    Column("time", "time", "100px"),
    Column("how", "how, where, who", "1.5 1 260px"),
    Column("marked", "marked done by", "190px"),
)

SEEN_BY_THE_API = "seen by the API"
NOT_MEASURED = "pace not measured yet"
CHECK_IN_GAME = "check in game"


@dataclass
class Line:
    """One row of the plan."""

    state: str
    kind: str
    step: str
    need: int
    have: int
    item_id: int | None = None
    #: What the rest costs, in the currency it is paid in.  Never converted.
    get: str = "not priced"
    get_copper: int | None = None
    time: str = ""
    #: How, where and who: vendor and map with a waypoint chat code, or the
    #: discipline and the character who has it.
    how: str = ""
    #: Set when this line is the longest lead time in the plan.
    start_now_days: int = 0
    #: Set when something stops this line; the words say how to unblock it.
    unblock: str = ""
    #: Whether the Item screen has other ways of getting this.
    other_ways: bool = False
    #: How many of this the owner has pinned to this project.
    pinned: int = 0
    #: Who says it is done: the API, or the owner, or nobody yet.
    marked: str = ""
    #: True when the owner may tick this himself, because the API cannot see it.
    can_tick: bool = False
    #: When he ticked it, if he has.
    said_done_at: str = ""
    #: True when this rests on an earned-by-playing row he has not confirmed.
    unconfirmed: bool = False
    #: Days of waiting this line contributes, and seconds of playing.
    lead_days: int = 0
    play_seconds: int = 0
    #: Where the line came from, for the printed plan and for the tests.
    source: str = ""
    #: The steps that have to be done before this one.
    needs: list[str] = field(default_factory=list)

    @property
    def short(self) -> int:
        return max(0, self.need - self.have)

    def cells(self) -> dict[str, str]:
        """The line as the shared columns, in words."""
        return {
            "state": self.state, "kind": self.kind, "step": self.step,
            "need": f"{self.need:,}", "have": f"{self.have:,}",
            "get": self.get, "time": self.time, "how": self.how,
            "marked": self.marked or ("I did this in game" if self.can_tick else ""),
        }


@dataclass
class Summary:
    """The four boxes above the plan."""

    steps_done: int = 0
    steps_total: int = 0
    #: Gold still to pay, over the cheapest routes, after what he holds.
    left_to_spend: int | None = None
    left_to_spend_unknown: int = 0        # lines whose cost could not be priced
    #: What the waiting is, and what sets it.
    days_left: int = 0
    days_set_by: str = ""
    play_seconds: int = 0
    play_unmeasured: int = 0              # steps whose length nobody has measured
    blocked: int = 0
    blocked_first: str = ""

    @property
    def fraction(self) -> float:
        return (self.steps_done / self.steps_total) if self.steps_total else 0.0

    def progress_text(self) -> str:
        return f"{self.steps_done:,} of {self.steps_total:,} steps"

    def spend_text(self) -> str:
        if self.left_to_spend is None:
            return "not priced"
        return format_gold(self.left_to_spend)

    def time_text(self) -> str:
        parts = []
        if self.days_left:
            parts.append(f"{self.days_left:,} days")
        if self.play_seconds:
            parts.append(f"about {_hours(self.play_seconds)} of play")
        if not parts:
            return "no waiting" if not self.play_unmeasured else "not measured"
        return ", ".join(parts)

    def blocked_text(self) -> str:
        return f"{self.blocked:,} step" + ("" if self.blocked == 1 else "s")


@dataclass
class Plan:
    """One project's plan, ready for the screen or for printing."""

    project: Project
    lines: list[Line] = field(default_factory=list)
    summary: Summary = field(default_factory=Summary)
    #: Anything the plan could not answer, said plainly rather than hidden.
    notes: list[str] = field(default_factory=list)
    #: Sources this plan leaned on that are not confirmed.
    unconfirmed: list[str] = field(default_factory=list)

    @property
    def shown(self) -> list[Line]:
        return self.lines[:SHOWN]

    @property
    def folded(self) -> int:
        return max(0, len(self.lines) - SHOWN)

    def title(self) -> str:
        return f"The plan for {self.project.name}"


# ------------------------------------------------------------------ helpers --

def _hours(seconds: int) -> str:
    if seconds <= 0:
        return "0 h"
    hours = seconds / 3600
    if hours < 1:
        return f"{max(1, int(round(seconds / 60)))} min"
    return f"{hours:.0f} h" if hours >= 2 else f"{hours:.1f} h"


def _craft_time(milliseconds: int) -> str:
    if milliseconds <= 0:
        return ""
    minutes = milliseconds / 60000
    if minutes < 1:
        return "under 1 min"
    if minutes < 90:
        return f"{minutes:.0f} min"
    return _hours(int(milliseconds / 1000))


def _currency_cost(step: Step) -> str:
    """What the rest costs, in the currency it is actually paid in.

    A vendor that wants Badges of Honor is not "12g"; it wants badges, and the
    line says badges.  The gold figure is used only where gold changes hands.
    A route paid for out of his own shelf says so, because "nothing" would read
    as free when it is not: those materials are spent either way.
    """
    if step.kind == "currency" and step.shortfall > 0:
        # A currency's own line is counted in that currency and nothing else:
        # 481 Festival Tokens are 481 Festival Tokens.
        return f"{step.shortfall:,} {step.name}"
    if step.total is None:
        return "not priced"
    if step.total > 0:
        return format_gold(step.total)

    currencies = [c for c in step.children
                  if c.kind == "currency" and c.name != "Coin" and c.shortfall > 0]
    if currencies:
        first = currencies[0]
        text = f"{first.shortfall:,} {first.name}"
        return text + (f" + {len(currencies) - 1} more" if len(currencies) > 1 else "")
    if _uses_what_he_holds(step):
        return "uses what you hold"
    return "nothing"


def _uses_what_he_holds(step: Step) -> bool:
    """Whether this step is paid for out of the shelf rather than the purse."""
    if step.opportunity:
        return True
    return any(child.kind == "owned" for child in step.children)


def _first_cause(blocked: str) -> str:
    """The end of a chain of blocked reasons, which is the one he can act on.

    The cost model hands back the whole trail - "Aurora: Gift of Draconic
    Mastery: ... : short of Festival Token: needs 500, you have 19" - and the
    trail is worth keeping on the line.  The summary box has room for one
    sentence, so it gets the part that names the thing he is short of.
    """
    parts = [p.strip() for p in (blocked or "").split(":") if p.strip()]
    if not parts:
        return ""
    for index, part in enumerate(parts):
        if part.lower().startswith(("short of", "needs ", "no known", "cannot")):
            return ": ".join(parts[index:])
    return ": ".join(parts[-2:]) if len(parts) > 1 else parts[-1]


def _names(lines: Sequence["Line"], limit: int = 2) -> str:
    """A few step names, in words rather than a list."""
    names = [l.step for l in lines[:limit]]
    rest = len(lines) - len(names)
    text = " and ".join(names) if len(names) > 1 else (names[0] if names else "")
    return text + (f" and {rest} more" if rest > 0 else "")


def _where_and_who(step: Step) -> str:
    """How, where and who, from whatever the cost model knows.

    The cost model's note often names the crafter again - "...; Babyrasta
    (Armorsmith 500) can do it" - which is right in a route tree and reads as a
    stutter on one line.  Said once here, at the front, where the eye looks.
    """
    parts: list[str] = []
    if step.crafter:
        parts.append(step.crafter)
    if step.where and step.where not in parts:
        parts.append(step.where)
    for clause in (step.note or "").split("; "):
        clause = clause.strip()
        if not clause:
            continue
        if step.crafter and step.crafter in clause:
            continue                       # already said, at the front
        if any(clause in seen for seen in parts):
            continue
        parts.append(clause)
    return "; ".join(parts)


def _act_on(step: Step) -> bool:
    """Whether this node is a thing he does, rather than a thing he is told."""
    if step.kind in ("content", "recovered", "owned"):
        return False
    if step.kind == "currency" and step.shortfall <= 0:
        # Five spirit shards out of a wallet holding six thousand is not a step.
        # An item he already holds still earns a line, because the plan shows
        # what is reserved to the project and what is already accounted for.
        return False
    return step.shortfall > 0 or step.kind in KIND_OF


# ----------------------------------------------------------------- the plan --

class PlanBuilder:
    """Turns what is known about a goal into lines.

    Kept as a class because a plan is walked once and then asked several
    questions - what is blocked, what sets the waiting, what is shared with
    another project - and those answers must all come from the same walk.
    """

    def __init__(self, *, graph: Graph, earned: EarnedTable | None = None,
                 pinned: Mapping[str, int] | None = None,
                 said_done: Mapping[str, str] | None = None,
                 reserved: Mapping[int, int] | None = None,
                 pace: Mapping[str, float] | None = None,
                 chosen: Mapping[str, Mapping[str, Any]] | None = None,
                 max_lines: int = 400) -> None:
        self.graph = graph
        self.earned = earned or EarnedTable()
        self.pinned = dict(pinned or {})
        self.said_done = dict(said_done or {})
        #: The way he picked for a step on the Item screen, by step name.  His
        #: choice wins over the cheapest route: he said how he wants to do it.
        self.chosen = {k: dict(v) for k, v in (chosen or {}).items()}
        #: Units of an item already reserved to a project ahead of this one, and
        #: therefore not available here however many the account holds.
        self.reserved = dict(reserved or {})
        #: The owner's own measured rate, per day, by item name.  Empty until
        #: his play has actually been measured; never filled in with a guess.
        self.pace = dict(pace or {})
        self.max_lines = max_lines
        #: Daily and weekly gates the last walk met, by the name they apply to.
        self.gates: dict[str, int] = {}

    # -- one goal ------------------------------------------------------------

    def build(self, project: Project) -> Plan:
        plan = Plan(project=project)
        item = self._item(project)
        if item is None:
            plan.notes.append(
                f"{project.name} is not in the item data, so nothing can be planned from it yet")
            return plan

        result = self.graph.cost(item, max(1, project.quantity))
        self.gates = self.graph.gates()
        seen: set[tuple[int | None, str]] = set()
        self._walk(result.steps, plan, seen, depth=0)
        if not plan.lines:
            plan.lines.append(self._goal_line(item, project, result))
        self._pass_on_waiting(plan)
        self._order(plan)
        self._summarise(plan, result)
        return plan

    def _item(self, project: Project) -> Item | None:
        if project.item_id is not None:
            return self.graph.reference.items.get(project.item_id)
        try:
            found, _ = self.graph.find(project.name)
        except Exception:                                  # noqa: BLE001 - not found is an answer
            return None
        return found

    def _goal_line(self, item: Item, project: Project, result: CostResult) -> Line:
        held = result.have
        return Line(state=DONE if held >= project.quantity else READY,
                    kind=KIND_OF.get(result.method, EARN), step=item.name,
                    need=project.quantity, have=held, item_id=item.id,
                    get=format_gold(result.total) if result.total is not None else "not priced",
                    get_copper=result.total, how="the goal itself",
                    marked=SEEN_BY_THE_API, source="the goal itself")

    # -- the tree ------------------------------------------------------------

    def _walk(self, steps: Iterable[Step], plan: Plan, seen: set[tuple[int | None, str]],
              *, depth: int) -> None:
        """Every node he must act on, once each, deepest need first.

        A thing that appears under two different parents is one line, not two:
        the plan is a list of things to do, and doing it once is enough.
        """
        for step in steps:
            if len(plan.lines) >= self.max_lines:
                plan.notes.append(
                    f"the plan stops at {self.max_lines:,} steps; the rest are folded into their parents")
                return
            key = (step.item_id, step.name)
            if step.children and step.kind in DESCEND_INTO:
                # Its inputs first: he cannot craft the thing before he holds
                # what goes into it, and the order of the plan is the order of
                # the doing.  A vendor's price is walked too - 250 Orrian Pearls
                # is a step, and the festival it needs is what makes it wait.
                self._walk([c for c in step.children if c.kind != "recovered"], plan, seen, depth=depth + 1)
            if key in seen or not _act_on(step):
                continue
            seen.add(key)
            line = self._line(step, plan)
            line.needs = sorted({c.name for c in step.children
                                 if c.kind != "recovered" and _act_on(c)})
            plan.lines.append(line)

    def _pass_on_waiting(self, plan: Plan) -> None:
        """A step is only ready when everything under it can be done now.

        Children are walked before their parents, so one forward pass settles
        it.  Something blocked below blocks the step above; something that has
        to wait below makes the step above wait; everything else stays ready.
        """
        by_name = {line.step: line for line in plan.lines}
        for line in plan.lines:
            if line.state in (DONE, BLOCKED) or not line.needs:
                continue
            below = [by_name[name] for name in line.needs if name in by_name]
            stopped = [b for b in below if b.state == BLOCKED]
            waiting = [b for b in below if b.state == WAITING or b.lead_days > 0]
            if stopped:
                line.state = BLOCKED
                line.unblock = line.unblock or f"needs {_names(stopped)} first, and that is blocked"
                line.how = _join(line.how, line.unblock)
            elif waiting:
                line.state = WAITING
                line.how = _join(line.how, f"needs {_names(waiting)} first")

    def _line(self, step: Step, plan: Plan) -> Line:
        held = step.have
        reserved = self.reserved.get(step.item_id or -1, 0)
        available = max(0, held - reserved)
        pinned = self.pinned.get(step.name, 0)
        line = Line(state=READY, kind=KIND_OF.get(step.kind, EARN), step=step.name,
                    need=step.quantity, have=held, item_id=step.item_id,
                    get=_currency_cost(step), get_copper=step.total,
                    how=_where_and_who(step), pinned=pinned,
                    other_ways=step.item_id is not None, source=step.kind)

        if reserved and available < step.quantity:
            line.how = _join(line.how, f"{reserved:,} of the {held:,} you hold are reserved to a project above this one")

        # -- what state it is in ---------------------------------------------
        said = self.said_done.get(step.name)
        if held >= step.quantity:
            line.state, line.marked = DONE, "done"
            line.get, line.get_copper, line.time = "nothing", 0, "done"
            if pinned:
                line.how = _join(line.how, f"reserved to this project ({pinned:,} pinned)")
            return line
        if said:
            line.state, line.marked, line.said_done_at = DONE, "done today, you said", said
            line.time = "done"
            return line
        if step.blocked:
            line.state, line.unblock = BLOCKED, step.blocked
            line.how = _join(line.how, step.blocked)
        elif step.kind == "unknown":
            line.state = BLOCKED
            line.unblock = step.note or "nothing in the data says where this comes from"
            line.how = line.unblock

        # -- the earned-by-playing table, where no database can answer --------
        row = self.earned.find(step.name, step.item_id) if hasattr(self.earned, "find") else None
        if row is not None:
            self._from_earned(line, row, plan)

        # -- the way he picked himself, which wins over the cheapest ----------
        picked = self.chosen.get(step.name)
        if picked:
            self._from_chosen(line, picked)

        # -- how long ---------------------------------------------------------
        self._time(line, step)
        if line.state == READY and line.kind == EARN and line.time in (NOT_MEASURED,):
            # Open-ended earning is not something he finishes this afternoon, so
            # it waits.  Buying from a vendor is not open-ended, however exotic
            # the currency: he walks there and buys, and that is ready.
            line.state = WAITING
        # Who says it is done.  Only a thing the API can actually see gets the
        # API's name against it; an activity gets the owner's chip and stays
        # blank until he uses it.
        if not line.can_tick:
            line.marked = line.marked or SEEN_BY_THE_API
        return line

    def _from_earned(self, line: Line, row: Earned, plan: Plan) -> None:
        line.kind = EARN
        line.how = row.describe()
        if line.source == "unknown":
            # The cost model said it knew no way to get this.  That is exactly
            # what this table is for: his own knowledge is the route, so the
            # step is not blocked, it is something to go and play.
            line.state, line.unblock = READY, ""
        elif line.state != BLOCKED:
            line.state = READY
        line.get, line.get_copper = "not priced", None
        line.can_tick = True                      # the API cannot see an activity
        line.marked = ""
        if row.hours:
            line.play_seconds = int(row.hours * 3600)
            line.time = f"about {_hours(line.play_seconds)}"
        elif self.pace.get(row.item) or self.pace.get(line.step):
            line.time = ""                    # his own measured pace, worked out below
        else:
            line.time = NOT_MEASURED
        if not row.confirmed:
            line.unconfirmed = True
            if CHECK_IN_GAME not in line.how:
                line.how = _join(line.how, CHECK_IN_GAME)
            if row.item not in plan.unconfirmed:
                plan.unconfirmed.append(row.item)

    def _from_chosen(self, line: Line, picked: Mapping[str, Any]) -> None:
        """The way he picked on the Item screen, in place of the cheapest one.

        He went and looked at the ways of getting this and said which one he
        wants.  The plan then shows that one - its kind, its cost, its time and
        its note - rather than quietly going back to the cheapest.
        """
        line.kind = str(picked.get("kind") or line.kind)
        if picked.get("cost"):
            line.get = str(picked["cost"])
            line.get_copper = picked.get("copper") if isinstance(picked.get("copper"), int) else None
        if picked.get("time"):
            line.time = str(picked["time"])
        note = str(picked.get("note") or picked.get("text") or "")
        line.how = _join(note, "you picked this way") if note else line.how

    def _time(self, line: Line, step: Step) -> None:
        """The three kinds of time, and nothing else."""
        if line.time:
            return
        # 1. A wait set by arithmetic: so many a day, or a reset that has to
        #    come round.  The cost model counted it while it walked.
        days = self.gates.get(step.name, 0)
        if days:
            line.lead_days = days
            line.time = f"{days:,} d"
            return
        if line.kind == BUY:
            # Buying is instant whether it is the trading post or a vendor: he
            # walks there and buys.  An exotic currency does not make it slow;
            # being short of that currency makes it blocked, which is elsewhere.
            line.time = "instant"
            return
        rate = self.pace.get(step.name)
        if rate:
            needed = int(-(-line.short // max(1, int(rate))))      # ceiling
            line.lead_days, line.time = needed, f"{needed:,} d"
            return
        if line.kind in (CRAFT, FORGE):
            line.time = "under 1 min"
            return
        # 3. Open-ended earning.  His own pace is the only honest source, and
        #    when it has not been measured the line says so.
        line.time = NOT_MEASURED

    # -- order and summary ---------------------------------------------------

    def _order(self, plan: Plan) -> None:
        """Longest lead time first, then ready, then waiting, then blocked.

        The longest lead is the one thing that cannot be hurried, so it is
        marked start now: every other step has slack against it.  A blocked step
        is never marked start now, because he cannot start it; its line says
        what would unblock it instead.
        """
        leader = max((l for l in plan.lines if l.lead_days > 0 and l.state not in (DONE, BLOCKED)),
                     key=lambda l: l.lead_days, default=None)
        if leader is not None:
            leader.start_now_days = leader.lead_days
        plan.lines.sort(key=lambda l: (0 if l is leader else 1,
                                       STATE_ORDER.get(l.state, 9),
                                       -l.lead_days, -l.play_seconds, l.step))

    def _summarise(self, plan: Plan, result: CostResult) -> None:
        summary = plan.summary
        summary.steps_total = len(plan.lines)
        summary.steps_done = sum(1 for l in plan.lines if l.state == DONE)
        priced = [l.get_copper for l in plan.lines
                  if l.state not in (DONE,) and l.get_copper is not None]
        summary.left_to_spend_unknown = sum(
            1 for l in plan.lines if l.state != DONE and l.get_copper is None and l.get != "nothing")
        summary.left_to_spend = sum(priced) if priced else (None if summary.left_to_spend_unknown else 0)

        waits = [l for l in plan.lines if l.lead_days > 0 and l.state != DONE]
        if waits:
            worst = max(waits, key=lambda l: l.lead_days)
            summary.days_left, summary.days_set_by = worst.lead_days, worst.step
        elif result.gated_days:
            summary.days_left, summary.days_set_by = result.gated_days, result.gated_by or ""
        summary.play_seconds = sum(l.play_seconds for l in plan.lines if l.state != DONE)
        summary.play_unmeasured = sum(1 for l in plan.lines
                                      if l.state != DONE and l.time == NOT_MEASURED)
        blocked = [l for l in plan.lines if l.state == BLOCKED]
        summary.blocked = len(blocked)
        if blocked:
            # The box has room for one sentence, so it gets the step and the last
            # link of the chain, which is where the trouble actually is.  The
            # whole chain stays on the line itself.
            cause = _first_cause(blocked[0].unblock) or "nothing says how to unblock it"
            summary.blocked_first = f"{blocked[0].step}: {cause}"

        if summary.left_to_spend_unknown:
            plan.notes.append(
                f"{summary.left_to_spend_unknown:,} step(s) could not be priced, so "
                f"'left to spend' is what the priced ones come to and no more")
        if summary.play_unmeasured:
            plan.notes.append(
                f"{summary.play_unmeasured:,} step(s) are open-ended earning and your own pace has "
                f"not been measured yet, so no time is shown for them")


def _join(existing: str, extra: str) -> str:
    if not existing:
        return extra
    return existing if extra in existing else f"{existing}; {extra}"


def build_plan(project: Project, *, graph: Graph, **kwargs: Any) -> Plan:
    """One project's plan."""
    return PlanBuilder(graph=graph, **kwargs).build(project)


__all__ = ["Column", "Line", "Plan", "PlanBuilder", "Summary", "build_plan", "COLUMNS", "SHOWN",
           "READY", "WAITING", "BLOCKED", "DONE", "BUY", "CRAFT", "EARN", "FORGE",
           "SEEN_BY_THE_API", "NOT_MEASURED", "CHECK_IN_GAME"]
