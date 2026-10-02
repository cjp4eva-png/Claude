"""What a project is, and where they are kept.

Multi-project from day one.  A project is a goal the owner has named - an item
with a quantity, a skin, a collection, an achievement - held with a priority that
is a plain order and nothing more.

Priority is High, Medium or Low.  There is no Pause, and Low means nothing except
"after the others": it is the order materials are handed out in, a hard wall
rather than a weighting.  A project starts at Medium.

Projects live in one file the owner can read.  Nothing here is fetched and
nothing runs on a timer.
"""

from __future__ import annotations

import datetime as _dt
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from gw2api.storage import replace_patiently

FILENAME = "projects.json"

#: The order, highest first.  A plain order: High is served before Medium, which
#: is served before Low, and that is the whole of it.
PRIORITIES: tuple[str, ...] = ("High", "Medium", "Low")
DEFAULT_PRIORITY = "Medium"

#: What a goal can be.
KINDS: tuple[str, ...] = ("item", "skin", "collection", "achievement")

#: What a project optimises for.  Cheapest is what Compass has always done and
#: stays the default, so adding this changes no plan he already has: a project
#: saved before this existed has no such field and loads as cheapest.
PLAN_FOR: tuple[str, ...] = ("cheapest", "fastest")
DEFAULT_PLAN_FOR = "cheapest"


@dataclass
class Project:
    """One goal the owner is working towards."""

    name: str
    kind: str = "item"
    quantity: int = 1
    item_id: int | None = None
    achievement_id: int | None = None
    skin_id: int | None = None
    priority: str = DEFAULT_PRIORITY
    started_at: str = ""
    #: Set when the goal arrived in the account, as the API sees it.
    done_at: str = ""
    #: Plan line -> the stack pinned to this project, overruling priority.
    pinned: dict[str, int] = field(default_factory=dict)
    #: Steps the owner has ticked off himself, with when he said so.
    said_done: dict[str, str] = field(default_factory=dict)
    #: The way he picked for a step, chosen on the Item screen's Get more tab
    #: and carried back here.  Step name -> what he chose.
    chosen: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Cheapest or fastest.  His to flip; nothing flips it for him.
    plan_for: str = DEFAULT_PLAN_FOR

    @property
    def done(self) -> bool:
        return bool(self.done_at)

    @property
    def key(self) -> str:
        """What identifies this project among the others."""
        if self.item_id is not None:
            return f"item:{self.item_id}"
        if self.achievement_id is not None:
            return f"achievement:{self.achievement_id}"
        if self.skin_id is not None:
            return f"skin:{self.skin_id}"
        return f"name:{self.name.lower()}"

    @property
    def rank(self) -> int:
        """Where this sits in the order; lower is served first."""
        return PRIORITIES.index(self.priority) if self.priority in PRIORITIES else len(PRIORITIES)

    def describe(self) -> str:
        what = {"item": "item", "skin": "skin", "collection": "collection",
                "achievement": "achievement"}.get(self.kind, self.kind)
        count = f" x {self.quantity:,}" if self.quantity > 1 else ""
        return f"{self.name}{count} ({what})"

    def mark_said_done(self, step: str, when: str | None = None) -> str:
        """Record that the owner did a step the API cannot see.  Append-only: a
        later claim about the same step replaces nothing, it simply restamps."""
        stamp = when or _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
        self.said_done[step] = stamp
        return stamp


def unread_words(store: "ProjectStore") -> str:
    """"Your projects file is unreadable since 10:07; ..." - never "No projects yet"
    over a file that did not read (the Projects screen, 16 September); "" when it read.
    Beside the store, so the Command Center, the gauges, the Projects screen and the Item
    screen's projects row all say the one sentence (block 28, section 3; block 29, 6a)."""
    said = store.unreadable
    return f"{said[0].upper()}{said[1:]}." if said else ""


class ProjectStore:
    """Every project, in one file."""

    def __init__(self, projects: Iterable[Project] = ()) -> None:
        self.projects: list[Project] = list(projects)
        #: "your projects file is unreadable since 10:07; the copy from 10:06 is
        #: being used", when the file on disk did not read.  "" when it did.
        self.unreadable: str = ""
        #: True when the file did not read and no whole copy of it was found:
        #: what is here is not his list, and it is never saved over it.
        self.from_a_broken_file = False

    def __len__(self) -> int:
        return len(self.projects)

    def __iter__(self):
        return iter(self.projects)

    @property
    def active(self) -> list[Project]:
        """In the order they are served: priority first, then oldest."""
        return sorted((p for p in self.projects if not p.done),
                      key=lambda p: (p.rank, p.started_at or "", p.name))

    @property
    def finished(self) -> list[Project]:
        return sorted((p for p in self.projects if p.done), key=lambda p: p.done_at, reverse=True)

    def get(self, name: str) -> Project | None:
        wanted = name.strip().lower()
        for project in self.projects:
            if project.name.strip().lower() == wanted:
                return project
        return None

    def add(self, project: Project) -> Project:
        existing = next((p for p in self.projects if p.key == project.key), None)
        if existing is not None:
            return existing
        if not project.started_at:
            project.started_at = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
        if project.priority not in PRIORITIES:
            project.priority = DEFAULT_PRIORITY
        if project.plan_for not in PLAN_FOR:
            project.plan_for = DEFAULT_PLAN_FOR
        self.projects.append(project)
        return project

    def remove(self, name: str) -> bool:
        project = self.get(name)
        if project is None:
            return False
        self.projects.remove(project)
        return True

    def set_priority(self, name: str, priority: str) -> bool:
        project = self.get(name)
        if project is None or priority not in PRIORITIES:
            return False
        project.priority = priority
        return True

    def set_plan_for(self, name: str, plan_for: str) -> bool:
        project = self.get(name)
        if project is None or plan_for not in PLAN_FOR:
            return False
        project.plan_for = plan_for
        return True

    # -- the file -------------------------------------------------------------

    @classmethod
    def path(cls, state_dir: str | Path) -> Path:
        return Path(state_dir) / "projects" / FILENAME

    @classmethod
    def load(cls, state_dir: str | Path) -> "ProjectStore":
        """His projects: the file, or its newest whole copy when the file does not read.

        Never an empty list for a broken file.  On 16 September a cut
        projects.json read as "No projects yet" with a whole copy beside it, and
        the next project added was saved over the five he had.
        """
        from gw2api.observability import get_logger

        from ..wholefile import read_whole

        path = cls.path(state_dir)
        read = read_whole(path, what="your projects file", log=get_logger("projects"))
        if read.missing:
            return cls()
        raw = read.data if isinstance(read.data, Mapping) else {}
        from .. import records

        seen = records.note_loaded(path, raw, "projects")
        store = cls._from(raw)
        store.records_seen = seen
        store.unreadable = read.words("your projects file")
        store.from_a_broken_file = bool(read.broken) and not read.usable
        return store

    @classmethod
    def _from(cls, raw: Mapping[str, Any]) -> "ProjectStore":
        projects = []
        for entry in raw.get("projects") or ():
            if isinstance(entry, Mapping) and entry.get("name"):
                known = {k: v for k, v in entry.items() if k in Project.__dataclass_fields__}
                project = Project(**known)
                if project.plan_for not in PLAN_FOR:
                    project.plan_for = DEFAULT_PLAN_FOR
                projects.append(project)
        return cls(projects)

    def save(self, state_dir: str | Path) -> Path:
        """Save the list whole, with a last good copy beside it.

        A list built from a file that did not read - no whole copy anywhere - is
        refused: saving it would write fewer projects than the file holds.  A list
        built from a whole copy is saved, and the broken file is moved aside
        first, so not one byte of it is lost.
        """
        from gw2api.observability import get_logger

        from .. import records
        from ..wholefile import RefusedOverABrokenFile

        path = self.path(state_dir)
        if self.from_a_broken_file:
            raise RefusedOverABrokenFile(
                f"{self.unreadable}; nothing is saved over it until it reads or a whole copy is put back")
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "what": "Your projects. A project is done when its goal is in the account as the API sees it.",
            "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
            "projects": [asdict(p) for p in self.projects],
        }
        records.save_merged(path, payload, kind="projects", log=get_logger("projects"),
                            before=getattr(self, "records_seen", None))
        self.unreadable = ""
        return path


def matches(text: str, *, items: Mapping[int, Any], achievements: Mapping[int, Mapping[str, Any]],
            limit: int | None = 25) -> list[dict[str, Any]]:
    """Everything that matches what the owner typed, never one guess.

    Items, collections and achievements together, each with enough beside it -
    type, rarity, id - to tell two things of the same name apart.  ``limit``
    None is every match (the phone's several-match answer, block 43, 1(d)).
    """
    wanted = text.strip().lower()
    if not wanted:
        return []
    found: list[dict[str, Any]] = []
    for item in items.values():
        if wanted in item.name.lower():
            found.append({"kind": "item", "name": item.name, "item_id": item.id,
                          "rarity": item.rarity, "type": item.type,
                          "exact": item.name.lower() == wanted})
    for achievement_id, record in achievements.items():
        name = str(record.get("name") or "")
        if wanted in name.lower():
            found.append({"kind": "collection" if record.get("type") == "ItemSet" else "achievement",
                          "name": name, "achievement_id": int(achievement_id),
                          "rarity": "", "type": "collection" if record.get("type") == "ItemSet" else "achievement",
                          "exact": name.lower() == wanted})
    found.sort(key=lambda m: (not m["exact"], not m["name"].lower().startswith(wanted),
                              len(m["name"]), m["name"]))
    return found[:limit]


__all__ = ["Project", "ProjectStore", "PRIORITIES", "DEFAULT_PRIORITY", "KINDS", "FILENAME", "matches"]
