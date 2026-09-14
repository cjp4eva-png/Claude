"""Where the active projects send him to the same place.

The Shared work panel already says which *materials* two projects both want.
This says which *journeys* they share: one trip to the forge covers thirty-three
steps across two plans, and Miyani sells Philosopher's Stones to both of them.

Built from the plan lines themselves - their source, their how, their where - so
a count here is the count of the lines it was built from and can never drift
away from them.

A place needs two projects to be shared, and so does an activity: a vendor only
one project visits is that project's errand, and World versus World for Conflux
alone is Conflux's own work.  The panel answers one question - what do these
projects have in common - and a row naming one project is not an answer to it.
(Activities were named for one project when this was written; the owner had it
removed on 2026-09-14.)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .plan import READY, Line, Plan

TITLE = "Shared work"
PLACES_TITLE = "place or activity"
WHAT_FOR = "what for"
PROJECTS = "projects"
SUBTITLE = ("what your active projects have in common: the same materials, "
            "and now the same places and activities")
NONE = "no two projects share a place at the moment"

#: The forge is one place however many steps go through it.
FORGE = "any Mystic Forge"
#: The trading post is not a journey, but two projects buying the same thing
#: there is still one order to place.
TRADING_POST = "the trading post"

#: The activities a plan line names, and what to call them.  Matched against the
#: line's own words, so a line that does not say it is not counted.
#: "WvW" rather than the full name: the skirmish-ticket line says "WvW skirmish
#: rewards" and the reward-track line says "WvW - World versus World", and both
#: of them are the same hours in the same place.
ACTIVITIES: tuple[tuple[str, str], ...] = (
    ("WvW", "WvW - World versus World"),
    ("raids", "raids"),
)


@dataclass
class Place:
    """One place or activity, and which projects it serves."""

    what: str
    for_what: str = ""
    waypoint: str = ""
    projects: list[tuple[str, int]] = field(default_factory=list)
    #: Whether this is an activity rather than a place to walk to.  It changes
    #: nothing about being shared - two projects either way - and is kept
    #: because the row reads as an activity, not as somewhere to go.
    activity: bool = False

    @property
    def shared(self) -> bool:
        return len(self.projects) > 1

    def to_dict(self) -> dict[str, Any]:
        return {"what": self.what, "for_what": self.for_what, "waypoint": self.waypoint,
                "projects": [{"name": n, "count": c} for n, c in self.projects],
                "said": " · ".join(f"{n} {c:,}" if c else n for n, c in self.projects)}


def _ready(plan: Plan) -> list[Line]:
    return [l for l in plan.lines if l.state == READY and not l.heading]


def _vendor(line: Line) -> tuple[str, str]:
    """The vendor and the place, out of the line's own how."""
    head = str(line.how or "").split(";", 1)[0].strip()
    if "," in head:
        who, where = head.split(",", 1)
        return who.strip(), where.strip()
    return head, ""


def _crafter(line: Line) -> str:
    """"Babyrasta, Weaponsmith 500", out of the line's own how."""
    head = str(line.how or "").split(", any crafting station", 1)[0].strip()
    return head.split(";", 1)[0].strip()


def _plural(step: str, count: int) -> str:
    if count == 1 or step.endswith("s"):
        return step
    return step + "s"


def shared_places(store: Any, plans: Mapping[str, Plan], *,
                  forge_waypoint: str = "", waypoints: Mapping[str, str] | None = None
                  ) -> list[Place]:
    """Every place and activity the active projects use, in the order they read.

    The forge first, because it is one trip for the most steps; then the vendors
    and crafters they share; then the activities; then the trading post.
    """
    served = [(p.name, plans[p.name]) for p in store.active if p.name in plans]
    forge = Place(FORGE, waypoint=forge_waypoint)
    vendors: dict[str, Place] = {}
    crafters: dict[str, Place] = {}
    activities: dict[str, Place] = {}
    tp = Place(TRADING_POST)
    tp_items: dict[str, set[str]] = {}
    forge_steps: dict[str, int] = {}
    vendor_steps: dict[str, dict[str, int]] = {}
    craft_steps: dict[str, int] = {}
    activity_lines: dict[str, dict[str, set[str]]] = {}

    for name, plan in served:
        for line in _ready(plan):
            how = str(line.how or "")
            if line.source == "forge":
                forge_steps[name] = forge_steps.get(name, 0) + 1
            elif line.source == "vendor_buy":
                who, where = _vendor(line)
                if who:
                    place = vendors.setdefault(who, Place(
                        ", ".join(p for p in (who, where) if p),
                        waypoint=(list(line.waypoints or [""]) or [""])[0]))
                    counts = vendor_steps.setdefault(who, {})
                    counts[name] = counts.get(name, 0) + max(0, line.need - line.have)
                    place.for_what = _plural(line.step, 2)
            elif line.source == "craft":
                who = _crafter(line)
                if who:
                    crafters.setdefault(who, Place(who))
                    craft_steps.setdefault(who, 0)
                    counts = getattr(crafters[who], "_counts", None) or {}
                    counts[name] = counts.get(name, 0) + 1
                    crafters[who]._counts = counts          # type: ignore[attr-defined]
            elif line.source == "tp_buy":
                tp_items.setdefault(name, set()).add(line.step)
            for needle, said in ACTIVITIES:
                if needle in how:
                    activities.setdefault(said, Place(said, activity=True))
                    activity_lines.setdefault(said, {}).setdefault(name, set()).add(line.step)

    found: list[Place] = []
    if len(forge_steps) > 1:
        forge.projects = sorted(forge_steps.items(), key=lambda kv: -kv[1])
        forge.for_what = f"{sum(forge_steps.values()):,} forge steps"
        found.append(forge)
    for who, place in vendors.items():
        counts = vendor_steps.get(who, {})
        if len(counts) > 1:
            place.projects = list(counts.items())
            found.append(place)
    for who, place in crafters.items():
        counts = getattr(place, "_counts", {})
        if len(counts) > 1:
            place.projects = list(counts.items())
            place.for_what = f"{sum(counts.values()):,} gifts to craft"
            found.append(place)
    for said, place in activities.items():
        steps = activity_lines.get(said, {})
        place.projects = [(n, 0) for n in steps]
        place.for_what = ", ".join(sorted({s for names in steps.values() for s in names}))
        found.append(place)
    both = set.intersection(*tp_items.values()) if len(tp_items) > 1 else set()
    if both:
        tp.projects = [(n, 0) for n in tp_items]
        tp.for_what = ", ".join(sorted(both))
        found.append(tp)
    return [p for p in found if p.shared]


__all__ = ["Place", "shared_places", "TITLE", "PLACES_TITLE", "WHAT_FOR", "PROJECTS",
           "SUBTITLE", "NONE", "FORGE", "TRADING_POST", "ACTIVITIES"]
