"""Shared work and shared materials.

Two projects that both want Mystic Clovers are not two separate problems.  What
the owner holds is one pile, and the plans have to agree about who gets it -
otherwise both plans count the same 106 clovers and both are wrong.

The rule, and it is a hard wall rather than a weighting:

1. **Priority.**  Every High project is served before any Medium, and every
   Medium before any Low.  A Low project does not get a share of what a High
   project still needs, however little the High project is short.
2. **Within a priority, closest to finishing first**, so that something finishes
   instead of everything moving together.
3. **Then the older project**, because it has been waiting longer.

A padlock overrules all three: pinning a stack to a project takes those units out
of the pile before anyone is served, and the project that loses them sees the
cost on its own line with a one-click unpin.

What comes out of this is also what the Item screen means by "committed" and
"free", and what makes a sale safe: free is what no plan is holding.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .earned import EarnedTable
from .model import Project, ProjectStore
from .plan import DONE, Line, Plan, PlanBuilder


@dataclass
class Claim:
    """One project's hold on some units of one thing."""

    project: str
    item_id: int | None
    item: str
    units: int
    pinned: bool = False

    def describe(self) -> str:
        return f"{self.units:,} to {self.project}" + (" (pinned)" if self.pinned else "")


#: What is said of a thing no project holds - the Item screen's projects row, its
#: "safe to sell" note and the plans' own words (block 29, section 6a: three copies).
NO_PROJECT_NEEDS_THIS = "no project needs this"


@dataclass
class Reservations:
    """Who is holding what, across every project."""

    claims: dict[int, list[Claim]] = field(default_factory=dict)
    #: The store's own sentence when its file did not read (``model.unread_words``): then a
    #: thing no plan holds is not "needed by no project" - nobody can say (block 29, 6a).
    unread: str = ""
    #: Projects in the order they were served, for the words on the screen.
    order: list[str] = field(default_factory=list)
    #: Each project's place in the order and how far along it is, so the note
    #: about two projects can say which part of the rule decided between *them*
    #: rather than where one of them sits overall.
    ranks: dict[str, int] = field(default_factory=dict)
    progress: dict[str, float] = field(default_factory=dict)

    def add(self, claim: Claim) -> None:
        if claim.item_id is None or claim.units <= 0:
            return
        self.claims.setdefault(claim.item_id, []).append(claim)

    def committed(self, item_id: int) -> int:
        return sum(c.units for c in self.claims.get(item_id, ()))

    def committed_to(self, item_id: int, project: str) -> int:
        return sum(c.units for c in self.claims.get(item_id, ()) if c.project == project)

    def taken_before(self, item_id: int, project: str) -> int:
        """Units already claimed by projects served ahead of this one."""
        return sum(units for _, units, _ in self.holders_before(item_id, project))

    def holders_before(self, item_id: int, project: str) -> list[tuple[str, int, bool]]:
        """Who is holding them, how many, and whether it is a pin.

        A line that says "reserved to a project above this one" tells him nothing
        he can do; one that says "10 to Vision (pinned)" lets him take them back.
        """
        found: list[tuple[str, int, bool]] = []
        for claim in self.claims.get(item_id, ()):
            if claim.project == project:
                continue
            if claim.pinned or self._ahead(claim.project, project):
                found.append((claim.project, claim.units, claim.pinned))
        return found

    def _ahead(self, one: str, other: str) -> bool:
        try:
            return self.order.index(one) < self.order.index(other)
        except ValueError:
            return False

    def free(self, item_id: int, owned: int) -> int:
        """What no plan is holding, and is therefore safe to sell."""
        return max(0, owned - self.committed(item_id))

    def reason_between(self, winner: str, loser: str) -> str:
        """Which part of the rule gave the winner the material."""
        if self.ranks.get(winner, 9) != self.ranks.get(loser, 9):
            return "highest priority"
        if self.progress.get(winner, 0.0) != self.progress.get(loser, 0.0):
            return "closest to finishing"
        return "the older project"

    def why(self, item_id: int) -> str:
        holders = self.claims.get(item_id) or []
        if not holders:
            return none_words(self)
        return "; ".join(c.describe() for c in holders)


def none_words(reservations: Any) -> str:
    """What is said of a thing no plan holds: "no project needs this" - or, over a projects
    file that did not read, the store's own sentence, as Do next, the gauges and the
    Projects screen say it (block 28's one judge, ``screens.command.store_state``)."""
    return str(getattr(reservations, "unread", "") or "") or NO_PROJECT_NEEDS_THIS


@dataclass
class Overlap:
    """One thing more than one project wants."""

    item: str
    item_id: int | None
    wanted: int
    held: int
    claims: list[Claim] = field(default_factory=list)
    #: Which part of the rule gave it to the first project named.
    reason: str = "highest priority"
    #: Everyone whose plan wants it.  A project short of it entirely holds none
    #: and so has no reservation to read its name off; it still wants it, and
    #: that is what makes this an overlap in the first place.
    wanters: list[str] = field(default_factory=list)

    @property
    def projects(self) -> list[str]:
        seen: list[str] = []
        for name in [c.project for c in self.claims] + list(self.wanters):
            if name not in seen:
                seen.append(name)
        return seen

    def sentence(self) -> str:
        names = self.projects
        who = (" and ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 2
               else " and ".join(names))
        first = self.claims[0] if self.claims else None
        verb = {1: "needs"}.get(len(names), "both need" if len(names) == 2 else "all need")
        line = f"{who} {verb} {self.item}s: {self.wanted:,} in total, you hold {self.held:,}."
        if first is not None and self.held:
            line += f"  Reserved to {first.project} first: {self._because(first)}."
        return line

    def _because(self, claim: Claim) -> str:
        return "pinned there" if claim.pinned else self.reason


RULE = ("Rule: priority, then closest to finishing, then the older project.  "
        "The padlock on a plan line pins a material to that project and overrules the rule.")


def serving_order(projects: Sequence[Project], progress: Mapping[str, float]) -> list[Project]:
    """The order the rule on the screen actually describes.

    Priority is the hard wall.  Within a priority the project closest to
    finishing is served first, so that something finishes instead of everything
    creeping forward together; and where two are equally far on, the one he
    started earlier goes first.
    """
    return sorted(projects, key=lambda p: (p.rank, -progress.get(p.name, 0.0),
                                           p.started_at or "", p.name))


def plan_all(store: ProjectStore, *, graph: Any, earned: EarnedTable | None = None,
             pace: Mapping[str, float] | None = None,
             forged: Mapping[str, str] | None = None,
             data: Any = None, achievements: Mapping[int, Mapping[str, Any]] | None = None,
             index: Any = None, acquisition_text: Mapping[str, str] | None = None,
             masteries: Mapping[int, Mapping[str, Any]] | None = None,
             events: Mapping[str, Mapping[str, Any]] | None = None,
             event_facts: Mapping[str, Any] | None = None,
             seen: Mapping[int, Any] | None = None,
             everywhere: Any = None,
             now: Any = None,
             max_lines: int = 400,
             on_project: Any = None) -> tuple[dict[str, Plan], Reservations]:
    """Every active project's plan, built in the order they are served.

    Each plan is built against what is left after the plans above it have taken
    their share, so the numbers on two screens can never disagree about one pile.

    How far along a project is cannot be known until its plan exists, and the
    order depends on it, so the plans are built twice: once to find out, once
    against the pile in the settled order.  Two passes over a handful of
    projects is worth an order that matches the rule the screen states.
    """
    def make(project: Project, taken: Mapping[int, int], holders: Any = None) -> Plan:
        # Whoever is watching gets told which project is being walked, so a
        # screen can say "Reading Conflux's plan" rather than standing empty
        # for the minute it takes.
        if on_project is not None:
            try:
                on_project(project.name)
            except Exception:                        # noqa: BLE001 - a progress note is a courtesy
                pass
        return PlanBuilder(graph=graph, earned=earned, pinned=project.pinned,
                           said_done=project.said_done, forged=forged, reserved=taken,
                           reserved_to=holders,
                           pace=pace, chosen=project.chosen, data=data,
                           achievements=achievements, index=index, masteries=masteries,
                           acquisition_text=acquisition_text, events=events,
                           event_facts=event_facts, seen=seen, everywhere=everywhere, now=now,
                           max_lines=max_lines).build(project)

    # Every project is planned, finished ones included: the screen opens a
    # finished project from the "+N more" menu and should say why it is
    # finished.  A finished goal costs nothing to plan - it is one line.
    from .model import unread_words

    active = store.active
    everything = list(active) + list(store.finished)
    if not everything:
        return {}, Reservations(unread=unread_words(store))

    # First pass: how far along each one is, with nothing reserved yet.
    first = {p.name: make(p, {}) for p in everything}
    # A project is done when its goal is in the account as the API sees it, and
    # the armory counts.  Recorded here, saved by whoever owns the store.
    # Its own name: "now" is the clock every plan below is built against, and
    # this used to overwrite it with a piece of text.  The second pass then
    # built every plan with a string for a clock, which anything time-based
    # would have raised on - the meta times of block 11, section 6, did.
    stamped = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
    finished = [p for p in everything if first[p.name].goal_owned and not p.done_at]
    for project in finished:
        project.done_at = stamped
    if finished:
        # They keep their plans - the screen still opens a finished project from
        # the "+N more" menu, and it should show why it is finished - but they
        # take no share of the pile and no place in the order.
        active = store.active
    progress = {p.name: first[p.name].summary.fraction for p in active if p.name in first}
    ordered = serving_order(active, progress)

    reservations = Reservations(unread=unread_words(store))
    reservations.order = [p.name for p in ordered]
    # What the rule needs to explain itself later, without deciding anything now.
    reservations.ranks = {p.name: p.rank for p in ordered}
    reservations.progress = dict(progress)

    # Pins first: they come out of the pile before anybody is served.
    for project in ordered:
        for name, units in (project.pinned or {}).items():
            item_id = _item_id_for(graph, name)
            reservations.add(Claim(project.name, item_id, name, int(units), pinned=True))

    plans: dict[str, Plan] = {name: plan for name, plan in first.items()}
    for project in ordered:
        taken = {item_id: reservations.taken_before(item_id, project.name)
                 for item_id in reservations.claims}
        holders = {item_id: reservations.holders_before(item_id, project.name)
                   for item_id in reservations.claims}
        plan = make(project, taken, holders) if taken else first[project.name]
        plans[project.name] = plan
        for line in plan.lines:
            if line.item_id is None:
                continue
            if line.said_done_at or line.source == "the goal itself":
                # He says he has already done this step, or he owns the goal
                # outright: nothing is being held back for either.
                continue
            # A line whose need is already met is not work and is still a claim:
            # the hundred Pulsing Brandspark this project needs are his, and they
            # are this project's until he says otherwise.
            already = reservations.committed_to(line.item_id, project.name)
            # Only what is left after the projects above it, and the pins, have
            # taken theirs.  A line's "have" is account-wide on purpose, so
            # claiming that much would hand the same sixty fangs to two projects
            # and have safe-to-sell say a hundred and twenty were spoken for.
            spare = max(0, line.have - reservations.taken_before(line.item_id, project.name))
            wants = min(spare, line.need)
            if wants > already:
                reservations.add(Claim(project.name, line.item_id, line.step, wants - already))
    return plans, reservations


def overlaps(plans: Mapping[str, Plan], reservations: Reservations, *,
             owned: Mapping[int, int] | None = None) -> list[Overlap]:
    """Where the plans actually overlap, worked out from the plans themselves.

    Not a separate list anybody has to keep: two plans overlap exactly when the
    same thing appears on both, and that is read straight off the lines.
    """
    wanted: dict[int, list[tuple[str, Line]]] = {}
    for name, plan in plans.items():
        for line in plan.lines:
            # A finished line is still a claim when it is finished because he
            # holds them: a hundred of his Pulsing Brandspark are this project's.
            # The two that claim nothing are a step he ticked off himself and a
            # goal he already owns.
            if line.item_id is None or line.said_done_at or line.source == "the goal itself":
                continue
            wanted.setdefault(line.item_id, []).append((name, line))
    found: list[Overlap] = []
    for item_id, entries in wanted.items():
        if len({name for name, _ in entries}) < 2:
            continue
        total = sum(line.need for _, line in entries)
        # What he holds is an account fact.  A line's "have" is what was left to
        # that project after the ones above it took theirs, so the largest of
        # them under-counts as soon as anything is reserved.
        held = (owned or {}).get(item_id)
        if held is None:
            held = max((line.have for _, line in entries), default=0)
        claims = list(reservations.claims.get(item_id) or ())
        overlap = Overlap(item=entries[0][1].step, item_id=item_id, wanted=total, held=held,
                          claims=claims, wanters=list(dict.fromkeys(name for name, _ in entries)))
        others = [c.project for c in claims[1:] if c.project != claims[0].project] if claims else []
        if claims and others:
            overlap.reason = reservations.reason_between(claims[0].project, others[0])
        elif claims:
            # Only one project is holding any: the rest are short of it entirely,
            # so the comparison is with whoever else wants it.
            wants = [name for name, _ in entries if name != claims[0].project]
            overlap.reason = (reservations.reason_between(claims[0].project, wants[0])
                              if wants else "highest priority")
        found.append(overlap)
    found.sort(key=lambda o: (-len(o.projects), -o.wanted, o.item))
    return found


def what_he_holds(graph: Any) -> dict[int, int]:
    """Every holding, account-wide, for the sentences that say "you hold N"."""
    account = getattr(graph, "account", None)
    if account is None:
        return {}
    return {int(item_id): int(getattr(holding, "total", 0))
            for item_id, holding in (getattr(account, "holdings", {}) or {}).items()}


def _item_id_for(graph: Any, name: str) -> int | None:
    try:
        found, _ = graph.find(name)
    except Exception:                                       # noqa: BLE001 - not found is an answer
        return None
    return getattr(found, "id", None)


def pin(project: Project, item: str, units: int) -> None:
    """Pin a stack to a project, or unpin it when units is zero."""
    if units > 0:
        project.pinned[item] = int(units)
    else:
        project.pinned.pop(item, None)


__all__ = ["Claim", "Overlap", "Reservations", "RULE", "overlaps", "pin", "plan_all",
           "what_he_holds"]
