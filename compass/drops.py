"""What a row in Black Box's feed actually is: a drop, a sale, a purchase, a move.

The feed says what moved.  It does not say what it meant, and the difference
matters more here than anywhere else in Compass: an infusion taken out of one
character and put into another shows up exactly like a thousand-gold drop, and
an alert that sounded for it would sound every time he re-socketed one.

So a drop has to earn the name twice over.

1. Black Box must not have classed it as a move.  It classes what it can see
   from the feed alone: the thing left his bags again seconds later, in the same
   session.  A row it classed that way is never a drop here, whatever else is
   true of it.
2. The account's own total must have gone up.  The owner's rule, in his words:
   an item he already has is never a drop, above all an infusion worth
   thousands of gold.  So an item the account held nowhere before the event is a
   drop the moment it appears, and an item already held somewhere is not a drop
   until a recorder read shows more of it than there was.  Until that read the
   row says "seen in game, not yet confirmed" and counts for nothing.

The recorder reads holdings every ten minutes, so "not yet confirmed" usually
lasts minutes.  It is not a guess either way: it is the difference between two
readings of the same shelf.

Everything else the feed carries is named from the rows themselves and never
from a shape that looks likely.  A negative item whose id is the source of the
things that arrived in the same second was used up - opened, salvaged,
identified.  A negative item beside coin arriving is a sale to a vendor, unless
the item is a container, in which case the coin came out of it.  A negative
currency beside an item arriving is a purchase, in the currency it was paid in.
Where the rows do not say, nothing here decides.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .archive import iter_snapshot
from .blackbox import (COIN_ID, KIND_COIN, KIND_CURRENCY, KIND_DROP, KIND_MOVE, KIND_PURCHASE,
                       KIND_SALE, KIND_SPENT, KIND_USED, Event)
from .manifest import parse_time

#: What a row says when the feed has seen it and the account has not confirmed it.
NOT_YET = "seen in game, not yet confirmed"
#: ...and when two reads have gone by without confirming it.
NOT_IN_THE_READS = "seen in game {when}, not in the API's reads"
#: How many recorder reads a drop waits for before it is called unconfirmed
#: rather than merely new.
READS_BEFORE_GIVING_UP = 2

#: What a move's row says, in the owner's own framing: it is not a drop, and the
#: reason is that it went somewhere and came back.
MOVED = "not a drop · moved"

#: The item type the archive gives a thing that is opened rather than sold.
CONTAINER = "Container"


@dataclass(frozen=True)
class Verdict:
    """What one row of the feed is, and why."""

    kind: str
    #: What the row says in the "from" column, in the game's words.
    says: str = ""
    #: True only for a drop the account's own reads have confirmed.
    confirmed: bool = True
    #: Why it is not confirmed, when it is not.
    waiting: str = ""

    @property
    def is_drop(self) -> bool:
        return self.kind == KIND_DROP

    @property
    def sounds(self) -> bool:
        """Whether an alert may sound for this row at all."""
        return self.is_drop and self.confirmed


# --------------------------------------------------------- the account's reads --

class Holdings:
    """What the account held, read by read, over the days asked for.

    Built from the recorder's own holdings snapshots: each one is the whole
    shelf - bags, bank, material storage, shared slots, and, since the gear
    read, every character's equipment - at one moment.  Two of them are what
    says whether a total went up.
    """

    def __init__(self, times: Sequence[_dt.datetime] = (),
                 totals: Mapping[int, Sequence[int]] | None = None,
                 gear_times: Sequence[_dt.datetime] = (),
                 gear_totals: Mapping[int, Sequence[int]] | None = None) -> None:
        self.times: list[_dt.datetime] = list(times)
        self.totals: dict[int, list[int]] = {int(k): list(v) for k, v in (totals or {}).items()}
        #: Gear is read into the account snapshots, not the holdings ones, so it
        #: keeps its own readings and is added in at the moment asked about.
        #: Without it an infusion socketed in a ring is nowhere, and a drop of
        #: one he already wears would look like a drop of one he does not own.
        self.gear_times: list[_dt.datetime] = list(gear_times)
        self.gear_totals: dict[int, list[int]] = {int(k): list(v)
                                                  for k, v in (gear_totals or {}).items()}

    @property
    def reads(self) -> int:
        return len(self.times)

    @classmethod
    def over(cls, archive_dir: str | Path, days: Iterable[str],
             wanted: Iterable[int] | None = None) -> "Holdings":
        """Every holdings read of those days, and the day before the first.

        The day before matters: the first event of a morning is measured
        against the last read of the night, not against nothing.
        """
        root = Path(archive_dir) / "market" / "holdings"
        if not root.is_dir():
            return cls()
        asked = sorted({str(d) for d in days})
        folders = sorted(p for p in root.iterdir() if p.is_dir())
        keep: list[Path] = []
        for folder in folders:
            if folder.name in asked:
                keep.append(folder)
        earlier = [f for f in folders if asked and f.name < asked[0]]
        files: list[Path] = []
        if earlier:
            # Only the last read of the previous day, not the whole of it.
            before = sorted(earlier[-1].glob("*.jsonl*"))
            files += before[-1:]
        for folder in keep:
            files += sorted(folder.glob("*.jsonl*"))
        only = {int(i) for i in wanted} if wanted is not None else None
        times, totals = _read(files, only, gear=False)
        gear_files = cls._files_under(Path(archive_dir) / "market" / "account", asked)
        gear_times, gear_totals = _read(gear_files, only, gear=True)
        return cls(times, totals, gear_times, gear_totals)

    @staticmethod
    def _files_under(root: Path, asked: Sequence[str]) -> list[Path]:
        """The snapshots of those days, and the last one of the day before."""
        if not root.is_dir():
            return []
        folders = sorted(p for p in root.iterdir() if p.is_dir())
        files: list[Path] = []
        earlier = [f for f in folders if asked and f.name < asked[0]]
        if earlier:
            files += sorted(earlier[-1].glob("*.jsonl*"))[-1:]
        for folder in folders:
            if folder.name in asked:
                files += sorted(folder.glob("*.jsonl*"))
        return files

    def _gear_at(self, item_id: int, at: _dt.datetime) -> int:
        """What the last gear reading before this moment said, or nought."""
        index = 0
        for when in self.gear_times:
            if when <= at:
                index += 1
            else:
                break
        if index == 0:
            return 0
        held = self.gear_totals.get(int(item_id))
        return held[index - 1] if held else 0

    def _at(self, at: _dt.datetime) -> int:
        """How many reads happened before this moment."""
        count = 0
        for when in self.times:
            if when <= at:
                count += 1
            else:
                break
        return count

    def before(self, item_id: int, at: _dt.datetime) -> int | None:
        """What the last read before this moment said, or None when there was none."""
        index = self._at(at)
        if index == 0:
            return None
        held = self.totals.get(int(item_id), [0] * len(self.times))[index - 1]
        return held + self._gear_at(item_id, at)

    def after(self, item_id: int, at: _dt.datetime) -> int | None:
        """The highest the first reads after this moment saw, or None when none has come."""
        index = self._at(at)
        held = self.totals.get(int(item_id), [0] * len(self.times))
        rest = held[index:]
        if not rest:
            return None
        # Gear at the moment asked about, not at the moment read: a ring taken
        # off between two reads is not what this question is about.
        return max(rest) + self._gear_at(item_id, at)

    def reads_after(self, at: _dt.datetime) -> int:
        return len(self.times) - self._at(at)


def _read(files: Sequence[Path], only: set[int] | None,
          *, gear: bool) -> tuple[list[_dt.datetime], dict[int, list[int]]]:
    """Every snapshot in turn, as one timeline of totals by item.

    ``gear`` reads the account snapshots' worn and socketed rows instead of the
    holdings' own; a piece the Legendary Armory backs is left out, because it is
    one item account-wide and the armory read has already counted it.
    """
    times: list[_dt.datetime] = []
    totals: dict[int, list[int]] = {}
    for path in files:
        try:
            header, rows, _ = iter_snapshot(path)
        except (OSError, ValueError):
            continue
        when = parse_time(header.get("started_at"))
        if when is None:
            continue
        here: dict[int, int] = {}
        seen_any = False
        for row in rows:
            if gear:
                if row.get("kind") not in ("equipped", "socketed"):
                    continue
                if str(row.get("location") or "") in ("LegendaryArmory",
                                                      "EquippedFromLegendaryArmory"):
                    seen_any = True
                    continue
                seen_any = True
            try:
                item_id, count = int(row["item_id"]), int(row.get("count") or 0)
            except (KeyError, TypeError, ValueError):
                continue
            if only is not None and item_id not in only:
                continue
            here[item_id] = here.get(item_id, 0) + count
        if gear and not seen_any:
            continue                    # a snapshot that never asked about gear
        index = len(times)
        times.append(when)
        for item_id, count in here.items():
            held = totals.setdefault(item_id, [])
            held.extend([0] * (index - len(held)))
            held.append(count)
    for held in totals.values():
        held.extend([0] * (len(times) - len(held)))
    return times, totals


# ------------------------------------------------------------- the classifier --

def _same_second(event: Event, siblings: Sequence[Event]) -> list[Event]:
    return [s for s in siblings if s.occurred_at == event.occurred_at and s.id != event.id]


def _came_out_of_it(event: Event, siblings: Sequence[Event]) -> list[Event]:
    """The things that arrived because this one was used up."""
    return [s for s in _same_second(event, siblings)
            if s.quantity > 0 and s.source_entity_id == event.entity_id]


def classify(event: Event, *, siblings: Sequence[Event] = (), holdings: Holdings | None = None,
             item_types: Mapping[int, str] | None = None,
             now: _dt.datetime | None = None) -> Verdict:
    """What this row is.  Never a guess: where the rows do not say, it says so."""
    if event.is_move:
        return Verdict(KIND_MOVE, says=MOVED, confirmed=False,
                       waiting=event.class_reason or "Black Box classed it as a move")

    if event.entity_kind == "currency":
        return _currency(event, siblings)

    if event.quantity < 0:
        return _left(event, siblings, item_types or {})

    return _arrived(event, siblings, holdings, now)


def _currency(event: Event, siblings: Sequence[Event]) -> Verdict:
    kind = KIND_COIN if event.is_coin else KIND_CURRENCY
    if event.quantity < 0:
        bought = [s for s in _same_second(event, siblings)
                  if s.quantity > 0 and s.entity_kind == "item"]
        if bought:
            what = ", ".join(f"{s.name}" for s in bought[:2])
            return Verdict(KIND_PURCHASE,
                           says=f"bought {what} for {abs(event.quantity):,} {event.name}")
        swapped = [s for s in _same_second(event, siblings)
                   if s.quantity > 0 and s.entity_kind == "currency"]
        if swapped:
            return Verdict(KIND_SPENT,
                           says=f"exchanged for {swapped[0].quantity:,} {swapped[0].name}")
        return Verdict(KIND_SPENT, says=f"spent {abs(event.quantity):,} {event.name}")
    if event.source_name:
        return Verdict(kind, says=f"out of {event.source_name}")
    return Verdict(kind, says="")


def _left(event: Event, siblings: Sequence[Event], item_types: Mapping[int, str]) -> Verdict:
    """A thing that left the account: used up, or sold."""
    out_of_it = _came_out_of_it(event, siblings)
    coin = [s for s in out_of_it if s.is_coin]
    # Coin arriving out of a thing is a sale when the thing is not something to
    # open.  A coin purse and a trophy look identical in the feed - both are one
    # row gone and coin arrived - so the archive's own word for the thing is
    # what tells them apart, before anything else is decided.
    if coin and len(out_of_it) == len(coin):
        if str(item_types.get(int(event.entity_id or 0), "")) != CONTAINER:
            return Verdict(KIND_SALE, says=f"sold to a vendor for {coin[0].quantity:,} copper")
        return Verdict(KIND_USED, says=f"used: it gave {coin[0].quantity:,} copper")
    if out_of_it:
        what = ", ".join(s.name for s in out_of_it[:2])
        more = f" and {len(out_of_it) - 2:,} more" if len(out_of_it) > 2 else ""
        return Verdict(KIND_USED, says=f"used: it gave {what}{more}")
    paid = [s for s in _same_second(event, siblings)
            if s.entity_kind == "currency" and s.quantity > 0]
    if paid:
        # Coin is the vendor's counter; anything else is a vendor who pays in
        # something of his own.  Both are a sale, and both say what came back.
        if paid[0].is_coin:
            return Verdict(KIND_SALE, says=f"sold to a vendor for {paid[0].quantity:,} copper")
        return Verdict(KIND_SALE, says=f"sold for {paid[0].quantity:,} {paid[0].name}")
    return Verdict(KIND_USED, says="left your bags; the feed does not say where it went")


def _arrived(event: Event, siblings: Sequence[Event], holdings: Holdings | None,
             now: _dt.datetime | None) -> Verdict:
    """A thing that arrived: a drop, once the account's own reads agree."""
    says = f"out of {event.source_name}" if event.source_name else "dropped"
    at = event.at()
    if holdings is None or at is None or holdings.reads == 0:
        # Nothing to check it against.  Not a yes and not a no: the reads are
        # what says so, and there are none.
        return Verdict(KIND_DROP, says=says, confirmed=False,
                       waiting="no account read to confirm it against yet")
    before = holdings.before(int(event.entity_id or 0), at)
    if before is None:
        return Verdict(KIND_DROP, says=says, confirmed=False,
                       waiting="no account read before it to compare with")
    if before == 0:
        # He held none of it anywhere.  Its arrival is the whole of the proof.
        return Verdict(KIND_DROP, says=says, confirmed=True)
    after = holdings.after(int(event.entity_id or 0), at)
    if after is not None and after > before:
        return Verdict(KIND_DROP, says=says, confirmed=True)
    waited = holdings.reads_after(at)
    if waited >= READS_BEFORE_GIVING_UP:
        return Verdict(KIND_DROP, says=says, confirmed=False,
                       waiting=NOT_IN_THE_READS.format(when=event.local_time()))
    return Verdict(KIND_DROP, says=says, confirmed=False, waiting=NOT_YET)


def item_types_for(archive: Any, item_ids: Iterable[int]) -> dict[int, str]:
    """What the archive calls each of these things: Container, Trophy, and so on.

    It is what tells a container being opened from a trophy being sold, and it
    is the archive's own word for it rather than a shape that looks likely.
    """
    wanted = sorted({int(i) for i in item_ids if i is not None})
    if not wanted:
        return {}
    found: dict[int, str] = {}
    with archive.open() as conn:
        for start in range(0, len(wanted), 500):
            some = wanted[start:start + 500]
            marks = ",".join("?" * len(some))
            for row in conn.execute(f"SELECT id, item_type FROM items WHERE id IN ({marks})", some):
                found[int(row["id"])] = str(row["item_type"] or "")
    return found


def classify_all(events: Sequence[Event], *, holdings: Holdings | None = None,
                 item_types: Mapping[int, str] | None = None,
                 now: _dt.datetime | None = None) -> list[tuple[Event, Verdict]]:
    """Every row of a feed, with what it is.  Siblings are the feed itself."""
    return [(event, classify(event, siblings=events, holdings=holdings,
                             item_types=item_types, now=now))
            for event in events]


__all__ = ["Verdict", "Holdings", "classify", "classify_all", "item_types_for",
           "NOT_YET", "NOT_IN_THE_READS", "MOVED", "READS_BEFORE_GIVING_UP", "CONTAINER"]
