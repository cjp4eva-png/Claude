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

Two kinds of row, and they are kept differently:

* **The owner's.**  A seeded row, or one he has written or confirmed.  Permanent.
  Nothing the walk does removes it.
* **The walk's.**  A row the dead-end walk added because nothing could say where
  something came from.  Those are a snapshot of one walk, not a fact: when a
  later walk no longer reports that gap, the row goes.  Otherwise a single bad
  run - one against a truncated dataset, say - leaves its guesses in the file for
  ever.

Nothing here is fetched or refreshed on a timer.  It is a file, edited by hand.
"""

from __future__ import annotations

from ..everywhere import NOT_KNOWN_WHERE  # the words live in the one lookup (block 14, 4d)

import datetime as _dt
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from gw2api.storage import replace_patiently

FILENAME = "earned-by-playing.json"


@dataclass
class Earned:
    """One thing, and the playing that earns it."""

    item: str
    #: What earns it.  Empty when nobody has said yet, which a row the walk added
    #: always is until the owner fills it in.
    activity: str = ""
    where: str = ""
    #: Roughly how long it takes, in hours.  None when nobody has said.
    hours: float | None = None
    #: How many the activity gives at once.
    gives: int = 1
    item_id: int | None = None
    note: str = ""
    #: Whether the owner has looked at this row and said it is right.
    confirmed: bool = False
    #: True when the dead-end walk added this row itself.  Such a row lasts only
    #: as long as the gap that produced it; the owner's rows are permanent.
    from_walk: bool = False
    source: str = "curated"
    added_at: str = ""

    @property
    def permanent(self) -> bool:
        """Whether this row survives a walk that no longer reports its gap."""
        return self.confirmed or not self.from_walk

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
           hours=40.0, gives=2,
           note="One world completion gives two, which is what a first-generation legendary needs. "
                "One completion, not two."),
    Earned(item="Gift of Battle", item_id=19678,
           activity="the Gift of Battle reward track in WvW", where="World versus World",
           hours=8.0, gives=1,
           note="One full reward track. The wiki also records this as a reward-track fact."),
    # Two currencies whose plan line used to name one road out of thirty as the
    # activity.  No pace: the wiki's own cap sentence says how many a week, and
    # that is on the line beside this.
    # No item id on either: a wallet currency has none, and Legendary Insight
    # has two items of that name.  The name is the exact key here.
    Earned(item="Legendary Insight", activity="raids", where="raid encounters",
           confirmed=True,
           note="The line named one encounter, Traverse the Spirit Woods, as though it were the "
                "thing to do; it is one of thirty ways. The owner named the activity on "
                "2026-09-12. How many a week is the wiki's own sentence, quoted on the line."),
    Earned(item="WvW Skirmish Claim Ticket", activity="WvW skirmish rewards",
           where="World versus World", confirmed=True,
           note="The line said 'Skirmish reward', which is one row of the wiki's list. The owner "
                "named the activity on 2026-09-12."),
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

    def find(self, name: str, item_id: int | None = None) -> Earned | None:
        """The row for a thing, by its id first and then by its name.

        The id is the surer key: two things can share a name, and a name can be
        written differently in two places.  The name is the fallback because most
        rows are seeded from the wiki, which has no ids for activities.
        """
        if item_id is not None:
            found = self.by_item_id(int(item_id))
            if found is not None:
                return found
        return self.by_item(name)

    def add(self, row: Earned) -> None:
        if self.by_item(row.item) is None:
            self.rows.append(row)

    def refresh_from_walk(self, still_missing: Iterable[str]) -> tuple[int, int]:
        """Bring the walk's own rows in line with what a walk just found.

        Returns how many were added and how many dropped.  The owner's rows are
        never touched: only rows this table added itself, and only when the gap
        behind them is gone.
        """
        wanted = {name.strip().lower() for name in still_missing}
        before = len(self.rows)
        self.rows = [r for r in self.rows if r.permanent or r.item.strip().lower() in wanted]
        dropped = before - len(self.rows)
        added = 0
        for name in sorted({n for n in still_missing}):
            if self.by_item(name) is None:
                self.rows.append(Earned(item=name, from_walk=True,
                                        note=NOT_KNOWN_WHERE))
                added += 1
        return added, dropped

    @classmethod
    def path(cls, state_dir: str | Path) -> Path:
        return Path(state_dir) / "projects" / FILENAME

    @classmethod
    def load(cls, state_dir: str | Path) -> "EarnedTable":
        """The file, with any seed row it does not have merged in.

        The seed lives in the code, so adding one costs nobody an edit: a row
        the file already has wins - it is his, and he may have changed it - and
        one it has never heard of is taken from the seed.  The file itself is
        never written here; it stays his to edit.
        """
        path = cls.path(state_dir)
        rows = []
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw = {}
            from .. import records

            seen = records.note_loaded(path, raw, "earned")
            for entry in raw.get("rows") or ():
                if isinstance(entry, Mapping) and entry.get("item"):
                    known = {k: v for k, v in entry.items() if k in Earned.__dataclass_fields__}
                    rows.append(Earned(**known))
        table = cls(rows)
        table.records_seen = seen if path.is_file() else set()
        for seed in SEED:
            table.add(Earned(**asdict(seed)))     # add() keeps what is already there
        return table

    def save(self, state_dir: str | Path) -> Path:
        path = self.path(state_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "what": "Things earned by playing, which no item database records. Edit this by hand: "
                    "set confirmed to true when you have checked a row, and add rows for anything missing.",
            "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
            "rows": [asdict(r) for r in self.rows],
        }
        from .. import records

        records.save_merged(path, payload, kind="earned", before=getattr(self, "records_seen", None))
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
