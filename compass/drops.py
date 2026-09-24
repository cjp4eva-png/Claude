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

from .everywhere import NO_MAP_NAME  # the words live in the one lookup (block 14, 4d)

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .archive import iter_snapshot
from .shared import whole_files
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

#: What the kinds of thing a drop can have come out of are called, in the words
#: the owner's board uses.  A container is opened; gear is salvaged; anything
#: else only says what it came out of, because the feed does not say how.
OPENED_FROM = ("Container", "Consumable")
SALVAGED_FROM = ("Weapon", "Armor", "Trinket", "Back", "Bag")

#: What a plan line says when the drop feed has seen the thing arrive.
SEEN_IN_GAME = "seen in game {when}"
CONFIRMED_BY_THE_API = "confirmed by the API {when}"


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
            before = whole_files(earlier[-1], recurse=False)
            files += before[-1:]
        for folder in keep:
            files += whole_files(folder, recurse=False)
        only = {int(i) for i in wanted} if wanted is not None else None
        times, totals = _read(files, only, gear=False)
        gear_files = cls._files_under(Path(archive_dir) / "market" / "account", asked)
        gear_times, gear_totals = _read(gear_files, only, gear=True)
        return cls(times, totals, gear_times, gear_totals)

    @classmethod
    def newest(cls, archive_dir: str | Path) -> "Holdings":
        """Only the newest read, of every item: what a drop heard a moment ago is
        judged against (block 17, section 6).  A day's reads take seconds to
        read; one snapshot a fraction of that, and it serves every drop until
        the recorder lands the next one."""
        files: list[Path] = []
        gear: list[Path] = []
        for name, into in (("holdings", files), ("account", gear)):
            root = Path(archive_dir) / "market" / name
            if not root.is_dir():
                continue
            folders = sorted(p for p in root.iterdir() if p.is_dir())
            for folder in reversed(folders):
                found = whole_files(folder, recurse=False)
                if found:
                    into.append(found[-1])
                    break
        times, totals = _read(files, None, gear=False)
        gear_times, gear_totals = _read(gear, None, gear=True)
        return cls(times, totals, gear_times, gear_totals)

    @staticmethod
    def newest_files(archive_dir: str | Path) -> tuple[str, ...]:
        """Which snapshots ``newest`` would read: what tells a kept one is still the newest."""
        said = []
        for name in ("holdings", "account"):
            root = Path(archive_dir) / "market" / name
            if not root.is_dir():
                continue
            folders = sorted(p for p in root.iterdir() if p.is_dir())
            for folder in reversed(folders):
                found = whole_files(folder, recurse=False)
                if found:
                    said.append(str(found[-1]))
                    break
        return tuple(said)

    @staticmethod
    def _files_under(root: Path, asked: Sequence[str]) -> list[Path]:
        """The snapshots of those days, and the last one of the day before."""
        if not root.is_dir():
            return []
        folders = sorted(p for p in root.iterdir() if p.is_dir())
        files: list[Path] = []
        earlier = [f for f in folders if asked and f.name < asked[0]]
        if earlier:
            files += whole_files(earlier[-1], recurse=False)[-1:]
        for folder in folders:
            if folder.name in asked:
                files += whole_files(folder, recurse=False)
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

    return _arrived(event, siblings, holdings, now, item_types)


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


def _how_it_arrived(event: Event, item_types: Mapping[int, str] | None = None) -> str:
    """"opened: Torn Page", "salvaged: a greatsword", "dropped".

    The feed says what it came out of, never how it was got out.  The archive's
    own word for that thing is what decides which verb is true; where it does
    not say, neither does this.
    """
    if not event.source_name:
        return "dropped"
    kind = str((item_types or {}).get(int(event.source_entity_id or 0), ""))
    if kind in OPENED_FROM:
        return f"opened: {event.source_name}"
    if kind in SALVAGED_FROM:
        return f"salvaged: {event.source_name}"
    return f"out of {event.source_name}"


def _arrived(event: Event, siblings: Sequence[Event], holdings: Holdings | None,
             now: _dt.datetime | None, item_types: Mapping[int, str] | None = None) -> Verdict:
    """A thing that arrived: a drop, once the account's own reads agree."""
    says = _how_it_arrived(event, item_types)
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
    return archive.item_types(item_ids)


def classify_all(events: Sequence[Event], *, holdings: Holdings | None = None,
                 item_types: Mapping[int, str] | None = None,
                 now: _dt.datetime | None = None) -> list[tuple[Event, Verdict]]:
    """Every row of a feed, with what it is.  Siblings are the feed itself."""
    return [(event, classify(event, siblings=events, holdings=holdings,
                             item_types=item_types, now=now))
            for event in events]


@dataclass(frozen=True)
class Seen:
    """What the drop feed has to say about one thing a plan needs."""

    item_id: int
    at: str                      # when the feed saw it, in his own clock
    quantity: int = 0
    confirmed: bool = False
    confirmed_at: str = ""
    waiting: str = ""

    def words(self) -> str:
        """"seen in game 02:00 · confirmed by the API 02:10"."""
        said = SEEN_IN_GAME.format(when=self.at)
        if self.confirmed:
            when = self.confirmed_at or "since"
            return f"{said} · {CONFIRMED_BY_THE_API.format(when=when)}"
        if self.waiting:
            return f"{said}, {self.waiting.split(', ', 1)[-1]}" if self.waiting.startswith(
                "seen in game") else f"{said}, {self.waiting}"
        return said


def seen_lately(verdicts: Sequence[tuple[Event, Verdict]],
                holdings: Holdings | None = None) -> dict[int, Seen]:
    """The newest thing the feed saw of each item, and whether the reads agree.

    Only drops: a thing sold, spent or moved is not something a plan line wants
    to hear about.  The API stays the truth - this says what was seen and when
    it was confirmed, and never touches what the account is known to hold.
    """
    found: dict[int, Seen] = {}
    for event, verdict in verdicts:
        if not verdict.is_drop or event.entity_id is None:
            continue
        item_id = int(event.entity_id)
        if item_id in found:
            continue                      # the feed is newest first
        at = event.at()
        confirmed_at = ""
        if verdict.confirmed and holdings is not None and at is not None:
            after = [when for when in holdings.times if when > at]
            if after:
                confirmed_at = f"{after[0].astimezone():%H:%M}"
        found[item_id] = Seen(item_id=item_id, at=event.local_time(),
                              quantity=int(event.quantity), confirmed=verdict.confirmed,
                              confirmed_at=confirmed_at, waiting=verdict.waiting)
    return found


def read_day(archive: Any, archive_dir: str | Path, day: str = "",
             now: _dt.datetime | None = None) -> tuple[list[tuple[Event, Verdict]], Holdings]:
    """One local day of the feed, classified, with the reads it was judged by.

    Everything the Drops tab, the alerts and a plan line need comes out of this
    one pass: the archive is read once, the account's reads once, and the
    classification once.
    """
    from .blackbox import today as _today

    day = day or _today(now)
    try:
        feed = archive.feed(day=day, limit=5000)
    except Exception:                                # noqa: BLE001 - an unreadable archive is no feed
        return [], Holdings()
    wanted = {e.entity_id for e in feed if e.entity_id is not None}
    holdings = Holdings.over(archive_dir, [day], wanted)
    try:
        types = item_types_for(archive, wanted)
    except Exception:                                # noqa: BLE001
        types = {}
    return classify_all(feed, holdings=holdings, item_types=types, now=now), holdings


def seen_today(archive: Any, archive_dir: str | Path,
               now: _dt.datetime | None = None) -> dict[int, Seen]:
    """What the feed has seen drop today, by item id.  Empty when it cannot read."""
    verdicts, holdings = read_day(archive, archive_dir, now=now)
    return seen_lately(verdicts, holdings)


#: The Item screen's section, and what it says when nothing ever dropped.
WHERE_YOU_GOT_IT = "Where you got it"
WHERE_SUB = "every time this dropped on your account, newest first"
NEVER_SEEN = "never seen dropping on your account since Black Box began recording, {since}"


def where_you_got_it(archive: Any, item_id: int, *, limit: int = 50) -> dict[str, Any]:
    """Every time this thing dropped: when, who, where, out of what, how many.

    Moves are left out by the reader itself - a ring moved between characters is
    not somewhere he got one.  Nothing here is confirmed against the account's
    reads: this is the history of what the feed saw, and it says so by being
    called what it is.
    """
    from .blackbox import today as _today

    try:
        found = archive.history_for(int(item_id), limit=limit)
        since = archive.first_day()
    except Exception:                                # noqa: BLE001 - no archive is no history
        unreachable = getattr(archive, "unreachable", "")
        return {"title": WHERE_YOU_GOT_IT, "subline": WHERE_SUB, "rows": [],
                # "never seen dropping" is a claim about his account; a NAS that
                # does not answer cannot support it, so it is not made.
                "none": (unreachable[0].upper() + unreachable[1:] if unreachable
                         else NEVER_SEEN.format(since="the archive could not be read")),
                "since": ""}
    types = item_types_for(archive, {e.source_entity_id for e in found
                                     if e.source_entity_id}) if found else {}
    rows = [{"when": f"{e.at().astimezone():%Y-%m-%d %H:%M:%S}" if e.at() else e.occurred_at[:19],
             "day": e.local_day(), "time": e.local_time(), "time_full": e.full_time(),
             "character": e.character, "map": e.map_name or NO_MAP_NAME,
             "from": _how_it_arrived(e, types), "quantity": e.quantity,
             "worth": e.worth}
            for e in found]
    said = f"which begins on {since}" if since else "and the archive says no date"
    return {"title": WHERE_YOU_GOT_IT, "subline": WHERE_SUB, "rows": rows,
            "none": NEVER_SEEN.format(since=said), "since": since}


__all__ = ["Verdict", "Holdings", "Seen", "seen_lately", "seen_today", "read_day",
           "where_you_got_it", "WHERE_YOU_GOT_IT", "NEVER_SEEN",
           "classify", "classify_all",
           "item_types_for",
           "NOT_YET", "NOT_IN_THE_READS", "MOVED", "READS_BEFORE_GIVING_UP", "CONTAINER",
           "SEEN_IN_GAME", "CONFIRMED_BY_THE_API", "OPENED_FROM", "SALVAGED_FROM"]
