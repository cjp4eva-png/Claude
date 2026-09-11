"""Things earned by playing, which no item database can tell you about.

Some things are in no drop table, no recipe and no vendor, because they are not
dropped or crafted or bought: they are earned.  World completion gives a Gift of
Exploration; a WvW reward track gives a Gift of Battle.  An item database is
silent about both, and that silence is not a gap in the data - it is the wrong
question asked of the wrong source.

So this is a small curated table, held as a file the owner can read and edit.
Every row is stamped ``curated`` and carries whether the owner has confirmed it.
An unconfirmed row is still used, and still says it is unconfirmed, because an
honest "the wiki says this, check in game" beats a blank.

Nothing here is fetched or refreshed on a timer.  It is a file, edited by hand.
"""

from __future__ import annotations

import datetime as _dt
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

FILENAME = "earned-by-playing.json"


@dataclass
class Earned:
    """One thing, and the playing that earns it."""

    item: str
    activity: str
    where: str = ""
    #: Roughly how long it takes, in hours.  None when nobody has said.
    hours: float | None = None
    #: How many the activity gives at once.
    gives: int = 1
    item_id: int | None = None
    note: str = ""
    #: Whether the owner has looked at this row and said it is right.
    confirmed: bool = False
    source: str = "curated"
    added_at: str = ""

    def describe(self) -> str:
        """The line a plan shows for this step, in the owner's words."""
        parts = [self.activity]
        if self.where:
            parts.append(self.where)
        text = " - ".join(parts)
        if self.hours:
            text += f" (about {self.hours:g} h)"
        if not self.confirmed:
            text += " - check in game"
        return text


#: What the corrected walk still cannot resolve from any database, seeded for the
#: owner to confirm and extend.  His game knowledge is the source for this table.
SEED: tuple[Earned, ...] = (
    Earned(item="Gift of Exploration", item_id=19677,
           activity="world completion in Central Tyria", where="every map in the core world",
           hours=40.0, gives=1,
           note="Two are needed for a first-generation legendary, so two world completions."),
    Earned(item="Gift of Battle", item_id=19678,
           activity="the Gift of Battle reward track in WvW", where="World versus World",
           hours=8.0, gives=1,
           note="One full reward track. The wiki also records this as a reward-track fact."),
)


class EarnedTable:
    """The curated table, read from and written to one file."""

    def __init__(self, rows: Iterable[Earned] = ()) -> None:
        self.rows: list[Earned] = list(rows)

    def __len__(self) -> int:
        return len(self.rows)

    @property
    def confirmed(self) -> list[Earned]:
        return [r for r in self.rows if r.confirmed]

    def by_item(self, name: str) -> Earned | None:
        wanted = name.strip().lower()
        for row in self.rows:
            if row.item.strip().lower() == wanted:
                return row
        return None

    def by_item_id(self, item_id: int) -> Earned | None:
        for row in self.rows:
            if row.item_id == int(item_id):
                return row
        return None

    def add(self, row: Earned) -> None:
        if self.by_item(row.item) is None:
            self.rows.append(row)

    @classmethod
    def path(cls, state_dir: str | Path) -> Path:
        return Path(state_dir) / "projects" / FILENAME

    @classmethod
    def load(cls, state_dir: str | Path) -> "EarnedTable":
        path = cls.path(state_dir)
        if not path.is_file():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        rows = []
        for entry in raw.get("rows") or ():
            if isinstance(entry, Mapping) and entry.get("item"):
                known = {k: v for k, v in entry.items() if k in Earned.__dataclass_fields__}
                rows.append(Earned(**known))
        return cls(rows)

    def save(self, state_dir: str | Path) -> Path:
        path = self.path(state_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "what": "Things earned by playing, which no item database records. Edit this by hand: "
                    "set confirmed to true when you have checked a row, and add rows for anything missing.",
            "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
            "rows": [asdict(r) for r in self.rows],
        }
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
        return path

    @classmethod
    def seeded(cls, extra: Iterable[Earned] = ()) -> "EarnedTable":
        """The seed rows plus whatever the walk could not resolve."""
        stamp = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
        table = cls([Earned(**{**asdict(row), "added_at": stamp}) for row in SEED])
        for row in extra:
            table.add(Earned(**{**asdict(row), "added_at": stamp}))
        return table


__all__ = ["Earned", "EarnedTable", "SEED", "FILENAME"]
