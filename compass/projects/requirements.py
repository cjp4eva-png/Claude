"""What needs what, read back and resolved down to something the owner can do.

Two halves:

* :class:`RequirementData` reads the wiki's structured facts (``wiki-requirements``)
  and indexes them by the page they came from, so a question about one item or
  collection is answered without scanning the file.
* :func:`walk_goal` takes a goal - a legendary, a collection, any item - and
  follows its requirements until each one is either something the owner can do
  today or a **dead end**: a requirement Compass has no data for.

The dead-end list is the point of the second half.  It is proof the load is
complete rather than a place where gaps wait to be found, so it is produced in
bulk, ranked by how many goals run into each gap, and curated before any plan is
shown.  A requirement that cannot be confirmed is never reported as "not done".
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from ..graph.model import Item
from ..sources.arenanet import read_rows

#: Requirement text the wiki states that no data anywhere can turn into a step.
#: Kept as its own reason so the dead-end list separates "we never loaded this"
#: from "this is a sentence about playing the game".
FREE_TEXT = re.compile(r"^[a-z]", re.IGNORECASE)


@dataclass(frozen=True)
class Fact:
    """One requirement fact, with where it came from and when it was pulled."""

    page: str
    property: str
    value: str | None
    group: str
    pulled_at: str
    #: For an acquisition fact: who provides it, at what odds or cost.
    extra: Mapping[str, list[str]] = field(default_factory=dict)
    #: The page the fact was written on, which for acquisition is the provider.
    source_page: str = ""

    @property
    def names_a_page(self) -> bool:
        """Whether the value points at another page rather than being prose."""
        return bool(self.value) and not self.value.endswith(".") and len(self.value.split()) <= 8

    @property
    def availability(self) -> str:
        """What the wiki says about whether this road is still open.

        Measured across the whole pull on 2026-09-11.  Of the thing itself it
        says one of five things or nothing at all: Current (76,351 items),
        Historical (2,753), Discontinued (1,204), Unimplemented (92) and Future
        (3).  Of an offer - a vendor's row, a container's contents - it says
        Current (78,405), Historical (11,283), Discontinued (3,711) and
        Unimplemented (319).  Most facts carry no marking, and those are taken
        as open: assuming the worst would empty the plan.
        """
        # Of the thing itself, the fact *is* the availability: one row whose
        # property is "Has availability" and whose value is the word.  Of an
        # offer it rides along beside the offer in extra.  Reading only the
        # second one left every Discontinued item looking current, which is how
        # a plan kept offering the Hobbs exchange for a Slumbering Conflux.
        if self.property == "Has availability" and self.value:
            return str(self.value).strip()
        for value in (self.extra or {}).get("Has availability") or ():
            text = str(value).strip()
            if text:
                return text
        for value in (self.extra or {}).get("Is historical") or ():
            if str(value).strip().lower() in ("t", "true", "yes", "1"):
                return "Historical"
        return ""

    @property
    def closed(self) -> bool:
        """A road he cannot walk today.

        Only "Current" and an unmarked fact are open.  Historical went from the
        game, Discontinued is no longer offered, Unimplemented never arrived,
        Future has not arrived yet - none of the four is a way to get anything.
        """
        return self.availability.strip().lower() not in ("", "current")

    @property
    def closed_because(self) -> str:
        """Why it is shut, in words a person reads."""
        return {"historical": "historical, no longer available",
                "discontinued": "discontinued, no longer offered",
                "unimplemented": "never implemented in the game",
                "future": "not in the game yet",
                }.get(self.availability.strip().lower(), "no longer available")

    @property
    def historical(self) -> bool:
        """The particular case of a road that was removed from the game."""
        return self.availability.strip().lower() == "historical"

    @property
    def current(self) -> bool:
        """A road that can still be walked today, as far as the wiki says."""
        return not self.closed


class RequirementData:
    """The wiki's requirement facts, indexed by page."""

    def __init__(self, facts: Iterable[Fact] = ()) -> None:
        self.by_page: dict[str, list[Fact]] = defaultdict(list)
        #: Facts written on a sub-page ("Abram#vendor1") filed under the thing
        #: itself.  Built once: a lookup that scanned every page instead would
        #: cost a full pass over two hundred thousand of them per question.
        self.by_base: dict[str, list[Fact]] = defaultdict(list)
        self.pulled_at: str = ""
        for fact in facts:
            self.by_page[fact.page].append(fact)
            if "#" in fact.page:
                self.by_base[fact.page.split("#", 1)[0]].append(fact)
            self.pulled_at = max(self.pulled_at, fact.pulled_at or "")

    def __len__(self) -> int:
        return sum(len(v) for v in self.by_page.values())

    @property
    def loaded(self) -> bool:
        return bool(self.by_page)

    @classmethod
    def load(cls, reference_dir: str | Path) -> "RequirementData":
        path = Path(reference_dir) / "wiki-requirements" / "requirements.jsonl"
        if not path.is_file():
            return cls()
        def parse() -> Iterator[Fact]:
            for row in read_rows(path):
                if not (row.get("key") or row.get("page")):
                    continue                      # the file's own header row, not a fact
                yield Fact(page=str(row.get("key") or row.get("page") or ""),
                           property=str(row.get("property") or ""),
                           value=row.get("value"), group=str(row.get("group") or "requires"),
                           pulled_at=str(row.get("pulled_at") or ""),
                           extra=dict(row.get("extra") or {}),
                           source_page=str(row.get("source_page") or ""))
        return cls(parse())

    def for_page(self, title: str, *, group: str | None = None,
                 include_historical: bool = False) -> list[Fact]:
        """Every fact recorded against a page, optionally of one group.

        The wiki records vendor and collection facts on sub-pages
        (``Abram#vendor1``), so the base title's own facts and its sub-pages'
        are both returned - they are facts about the same thing.

        Roads the wiki marks historical, discontinued or unimplemented are left
        out.  A vendor removed in 2016 is still written down, and a plan that
        sends him to it is worse than a plan that says it does not know.  Ask
        with ``include_historical`` to see them - which is what a line does when
        a closed road is the only one on record, so it can say so rather than
        say nothing.
        """
        wanted = self.by_page.get(title, []) or self.by_base.get(title, [])
        return [f for f in wanted
                if (group is None or f.group == group)
                and (include_historical or f.current)]

    def gone(self, title: str) -> str:
        """Why this *thing* is no longer in the game, or "" when it still is.

        Different from a closed offer.  An offer can be withdrawn while the item
        stays obtainable another way; an item marked Discontinued has gone, and
        nothing that needs it can be planned.  Slumbering Conflux is the case
        that made this necessary: the item is marked Discontinued, no vendor
        offer is involved at all, so the availability carried on offers never
        saw it and the plan kept sending him to a vendor exchange for it.
        """
        for fact in self.by_page.get(title, ()):
            if fact.property == "Has availability" and fact.closed:
                return fact.closed_because
        return ""

    def closed_for(self, title: str, *, group: str | None = None) -> list[Fact]:
        """Only the shut roads, for a line that has nothing else to offer."""
        wanted = self.by_page.get(title, []) or self.by_base.get(title, [])
        return [f for f in wanted if (group is None or f.group == group) and f.closed]

    #: The old name, kept because the Battle Master question asks for it by name.
    historical_for = closed_for


# ------------------------------------------------------------------- goals --

@dataclass(frozen=True)
class Goal:
    """Something the owner might set as a project."""

    kind: str                     # item | collection | achievement
    name: str
    item_id: int | None = None
    achievement_id: int | None = None

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.item_id if self.item_id is not None else self.achievement_id}"


@dataclass
class Step:
    """One requirement of a goal, resolved as far as the data allows."""

    what: str
    kind: str                     # item | achievement | skin | mastery | story | hero_point | text
    resolved: bool
    why: str = ""                 # when unresolved, what is missing
    item_id: int | None = None
    achievement_id: int | None = None
    source: str = ""              # which fact or record produced this requirement
    #: What to do about it, in the game's words, when the thing's name does not
    #: say: a collection's own instruction for one of its parts.
    note: str = ""


@dataclass
class Walk:
    """One goal walked: what it needs, and where the trail stops."""

    goal: Goal
    steps: list[Step] = field(default_factory=list)

    @property
    def dead_ends(self) -> list[Step]:
        return [s for s in self.steps if not s.resolved]

    @property
    def complete(self) -> bool:
        return bool(self.steps) and not self.dead_ends


@dataclass
class DeadEnd:
    """One gap, and every goal that runs into it."""

    what: str
    why: str
    kind: str
    goals: set[str] = field(default_factory=set)

    @property
    def weight(self) -> int:
        return len(self.goals)


def legendary_goals(items: Mapping[int, Item]) -> list[Goal]:
    """Every legendary item, of every kind the game has."""
    return [Goal("item", item.name, item_id=item.id)
            for item in sorted(items.values(), key=lambda i: i.name)
            if item.rarity == "Legendary"]


def collection_goals(achievements: Iterable[Mapping[str, Any]]) -> list[Goal]:
    """Every collection the game defines."""
    return [Goal("collection", str(a.get("name") or f"achievement {a.get('id')}"), achievement_id=int(a["id"]))
            for a in achievements if a.get("type") == "ItemSet" and a.get("id") is not None]


def rank_dead_ends(walks: Iterable[Walk]) -> list[DeadEnd]:
    """Every gap, most-blocking first: the one the most goals run into leads."""
    found: dict[tuple[str, str], DeadEnd] = {}
    for walk in walks:
        for step in walk.dead_ends:
            key = (step.kind, step.what)
            entry = found.get(key)
            if entry is None:
                entry = found[key] = DeadEnd(what=step.what, why=step.why, kind=step.kind)
            entry.goals.add(walk.goal.name)
    return sorted(found.values(), key=lambda d: (-d.weight, d.kind, d.what))


__all__ = ["Fact", "RequirementData", "Goal", "Step", "Walk", "DeadEnd",
           "legendary_goals", "collection_goals", "rank_dead_ends"]
