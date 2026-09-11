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

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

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


@dataclass
class Reservations:
    """Who is holding what, across every project."""

    claims: dict[int, list[Claim]] = field(default_factory=dict)
    #: Projects in the order they were served, for the words on the screen.
    order: list[str] = field(default_factory=list)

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
        total = 0
        for claim in self.claims.get(item_id, ()):
            if claim.project == project:
                continue
            if claim.pinned or self._ahead(claim.project, project):
                total += claim.units
        return total

    def _ahead(self, one: str, other: str) -> bool:
        try:
            return self.order.index(one) < self.order.index(other)
        except ValueError:
            return False

    def free(self, item_id: int, owned: int) -> int:
        """What no plan is holding, and is therefore safe to sell."""
        return max(0, owned - self.committed(item_id))

    def why(self, item_id: int) -> str:
        holders = self.claims.get(item_id) or []
        if not holders:
            return "no project needs this"
        return "; ".join(c.describe() for c in holders)


@dataclass
class Overlap:
    """One thing more than one project wants."""

    item: str
    item_id: int | None
    wanted: int
    held: int
    claims: list[Claim] = field(default_factory=list)

    @property
    def projects(self) -> list[str]:
        seen: list[str] = []
        for claim in self.claims:
            if claim.project not in seen:
                seen.append(claim.project)
        return seen

    def sentence(self) -> str:
        names = self.projects
        who = (" and ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 2
               else " and ".join(names))
        first = self.claims[0] if self.claims else None
        line = (f"{who} all need {self.item}s: {self.wanted:,} in total, you hold {self.held:,}."
                if len(names) > 2 else
                f"{who} both need {self.item}s: {self.wanted:,} in total, you hold {self.held:,}.")
        if first is not None and self.held:
            line += f"  Reserved to {first.project} first: {self._because(first)}."
        return line

    def _because(self, claim: Claim) -> str:
        return "pinned there" if claim.pinned else "highest priority"


RULE = ("Rule: priority, then closest to finishing, then the older project.  "
        "The padlock on a plan line pins a material to that project and overrules the rule.")


def plan_all(store: ProjectStore, *, graph: Any, earned: EarnedTable | None = None,
             pace: Mapping[str, float] | None = None,
             max_lines: int = 400) -> tuple[dict[str, Plan], Reservations]:
    """Every active project's plan, built in the order they are served.

    Each plan is built against what is left after the plans above it have taken
    their share, so the numbers on two screens can never disagree about one pile.
    """
    reservations = Reservations()
    plans: dict[str, Plan] = {}
    active = store.active
    reservations.order = [p.name for p in active]

    # Pins first: they come out of the pile before anybody is served.
    for project in active:
        for name, units in (project.pinned or {}).items():
            item_id = _item_id_for(graph, name)
            reservations.add(Claim(project.name, item_id, name, int(units), pinned=True))

    for project in active:
        taken = {item_id: reservations.taken_before(item_id, project.name)
                 for item_id in reservations.claims}
        builder = PlanBuilder(graph=graph, earned=earned, pinned=project.pinned,
                             said_done=project.said_done, reserved=taken, pace=pace,
                             chosen=project.chosen, max_lines=max_lines)
        plan = builder.build(project)
        plans[project.name] = plan
        for line in plan.lines:
            if line.item_id is None or line.state == DONE:
                continue
            already = reservations.committed_to(line.item_id, project.name)
            wants = min(line.have, line.need)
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
            if line.item_id is not None and line.state != DONE:
                wanted.setdefault(line.item_id, []).append((name, line))
    found: list[Overlap] = []
    for item_id, entries in wanted.items():
        if len({name for name, _ in entries}) < 2:
            continue
        total = sum(line.need for _, line in entries)
        held = (owned or {}).get(item_id, max((line.have for _, line in entries), default=0))
        found.append(Overlap(item=entries[0][1].step, item_id=item_id, wanted=total, held=held,
                             claims=list(reservations.claims.get(item_id) or ())))
    found.sort(key=lambda o: (-len(o.projects), -o.wanted, o.item))
    return found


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


__all__ = ["Claim", "Overlap", "Reservations", "RULE", "overlaps", "pin", "plan_all"]
