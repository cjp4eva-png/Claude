"""Today's drops, kept as a running structure (block 29, sections 2 and 3).

Under his busiest festival hour every drop heard was judged against copies of the whole
day: every verdict of today keyed and sorted again, every event heard today gathered
and walked twice by the trading post, his rules read from the disk, the holdings folders
listed - 18 ms a drop with today under 9,000 rows, 650-730 ms at 152,000 (the flood test
of 27 September).  And every read that landed judged the whole day again, 2 s at 2,000
rows and 130 s at 152,000.

Here today is kept as one structure the drops land in: its rows in the order the whole
day is built in, and beside them what a drop is judged against - the day's reads of what
he holds (``Holdings``), the ledger around it settled as the rows land (``TradingPost``),
what each thing is, the rows of each second and of each thing, the two hearings of each
message.  A drop that lands is judged by the SAME function the whole day is
(``drops.classify``, with the same siblings, the same reads, the same trading post) and
costs the same whatever the day's size.  A read that lands judges again only the rows it
can change (section 3): every row since the read before it, and every drop still waiting
for a read - never the whole day.  Built whole only where every verdict's inputs change:
the day's first build, a new day, the reference read again.

The alert of every row is kept with it: the rule it sounded or why it did not, decided
by ``alerts.evaluate``'s own rule over the day as it stands (``alerts.bursts``,
``alerts.loudest``) - the band and the log read what was decided and never judge the
day again.

Nothing here reads a file: the window hands it the reads, the ledger and the lines.
"""

from __future__ import annotations

import bisect
import dataclasses
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence

from gw2api.clock import local_day, utc_now

from .alerts import BURST, Alerts, Fired, _judge, bursts, loudest, louder, one_item
from .blackbox import Event
from .drops import (KIND_DROP, KIND_FOLDED, Holdings, TradingPost, Verdict, _arrived_bound, _key,
                    classify, event_key_of, unpriced_if)
from .droprecord import as_unsellable


class Entry:
    """One row of the kept day: the event as it landed (``base``) and as it is shown
    (``event``: priced as a thing that cannot be sold where the reads say it arrived
    bound), its verdict, its row, its alert, and where it stands."""

    __slots__ = ("base", "event", "verdict", "_row", "at", "id", "landed", "message", "seq",
                 "clears", "rule", "sound", "why")

    def __init__(self, base: Event, landed: int, message: str | None) -> None:
        self.base = base
        self.event = base
        self.verdict: Verdict | None = None
        self._row: Any = None
        self.at = str(base.occurred_at)
        self.id = int(base.id or 0)
        self.landed = landed
        self.message = message
        self.seq = 0
        #: The alert before the burst rule: whether it clears a threshold that is on.
        self.clears = False
        self.rule: int | None = None
        self.sound = ""
        self.why = ""

    @property
    def order(self) -> tuple[str, int, int]:
        """Oldest first: its time, the archive's id, and the order it came in."""
        return (self.at, self.id, self.landed)

    # A day of 150,000 rows is kept (block 29, section 2): each row as its words in a
    # tuple beside the one tuple of its fields' names - a third of the room the same words
    # take as a dict - and made a dict again, a new one, wherever it is read.

    @property
    def row(self) -> dict[str, Any] | None:
        """Its row on the Drops tab; None when it is not a row (folded into another)."""
        held = self._row
        if held is None or type(held) is dict:
            return held
        return dict(zip(held[0], held[1]))

    @row.setter
    def row(self, value: Mapping[str, Any] | None) -> None:
        if value is None:
            self._row = None
            return
        fields = tuple(value)
        self._row = (_FIELDS.setdefault(fields, fields), tuple(value.values()))

    @property
    def shown(self) -> bool:
        """Whether it is a row of the tab (not folded into another)."""
        return self._row is not None

    def said(self, field: str) -> Any:
        """One field of its row, the row not made (None: no such field, or no row)."""
        held = self._row
        if held is None:
            return None
        if type(held) is dict:
            return held.get(field)
        fields, values = held
        place = _PLACES.get((fields, field))
        if place is None:
            place = _PLACES[(fields, field)] = fields.index(field) if field in fields else -1
        return values[place] if place >= 0 else None

    @property
    def waits(self) -> bool:
        """A drop the account's reads have not confirmed yet (block 29, section 3a):
        "seen in game, not yet confirmed", "not in the API's reads", or no read to
        compare with - the one kind of verdict a later read can still change."""
        verdict = self.verdict
        return verdict is not None and verdict.kind == KIND_DROP and not verdict.confirmed


#: The names of a row's fields, one tuple for every row that has them (``Entry.row``), and
#: where each field is in them.
_FIELDS: dict[tuple[str, ...], tuple[str, ...]] = {}
_PLACES: dict[tuple[tuple[str, ...], str], int] = {}


def small(entry: Entry | None) -> tuple[str, str, Any, str] | None:
    """What a view's counts read of a row: its kind, its name, its worth and its "from" words - a search matches
    the names they say it gave too (block 40, section 1b) - (None: no row)."""
    if entry is None or not entry.shown:
        return None
    return (str(entry.said("kind") or ""), str(entry.said("name") or ""), entry.said("worth"),
            str(entry.said("from") or ""))


class _Bases(Sequence):
    """The rows of one second or of one thing, as the events they landed as, read as
    they are needed: a thing he opened 40,000 of is never copied into a list per drop."""

    def __init__(self, entries: Sequence[Entry]) -> None:
        self.entries = entries

    def __iter__(self) -> Iterator[Event]:
        return (entry.base for entry in self.entries)

    def __len__(self) -> int:
        return len(self.entries)

    def __getitem__(self, index: Any) -> Any:
        found = self.entries[index]
        return [one.base for one in found] if isinstance(index, slice) else found.base


class _Seconds(Mapping):
    """The day's rows by second, as events, for the trading post's settling."""

    def __init__(self, by_second: Mapping[str, list[Entry]]) -> None:
        self.by_second = by_second

    def __getitem__(self, at: str) -> list[Event]:
        return [entry.base for entry in self.by_second[at]]

    def get(self, at: str, default: Any = None) -> Any:
        found = self.by_second.get(at)
        return [entry.base for entry in found] if found is not None else default

    def __iter__(self) -> Iterator[str]:
        return iter(self.by_second)

    def __len__(self) -> int:
        return len(self.by_second)


@dataclasses.dataclass
class Inputs:
    """What every verdict of the day is judged by, besides the rows themselves."""

    holdings: Holdings | None
    post: TradingPost | None
    types: dict[int, str]
    types_of: Callable[[Iterable[int]], Mapping[int, str]]
    recipes: Any = None
    cannot_sell: Any = None
    alerts: Alerts | None = None
    have_sound: Any = None
    #: What each thing's own description says is done with it (``drops.way_of``; block 36, section 1).
    ways: Mapping[int, str] = dataclasses.field(default_factory=dict)


def hearing_of(event: Event) -> str | None:
    """The message a row of Compass's own record came in: its key without the thing's
    part ("drflive:<connection>:<frame>"); None for a row of Black Box's archive."""
    if getattr(event, "source", "") != "compass":
        return None
    key = str(event.dedup_key or "")
    return key.rsplit(":", 2)[0] if key.count(":") >= 3 else None


def _hearing_small(line: Mapping[str, Any]) -> tuple[Any, ...]:
    """What ``droprecord._one`` reads of one hearing, and nothing else: the kept day
    holds a few fields per hearing rather than the whole line - as a tuple, a third of
    the room the same fields take as a dict (block 29, section 2)."""
    return (line.get("key"), line.get("heard_at"), line.get("machine"), tuple(line.get("seen_by") or ()) or None,
            line.get("map_id"), line.get("map_name"), line.get("where_from"), bool(line.get("possibly_repeated")))


def _hearing_said(small: tuple[Any, ...]) -> dict[str, Any]:
    """A kept hearing as ``droprecord._one`` reads a line."""
    key, heard_at, machine, seen_by, map_id, map_name, where_from, repeated = small
    return {"key": key, "heard_at": heard_at, "machine": machine, "seen_by": list(seen_by) if seen_by else None,
            "map_id": map_id, "map_name": map_name, "where_from": where_from, "position": None,
            "possibly_repeated": repeated}


class KeptDay:
    """Today's rows and what they are judged by (see the module)."""

    def __init__(self, day: str, inputs: Inputs, *, row_of: Callable[[Event, Verdict], dict[str, Any]],
                 counted: int | None = None, read_at: Any = None, built: int = 0,
                 marks: Mapping[str, Any] | None = None) -> None:
        self.day = day
        self.inputs = inputs
        self.row_of = row_of
        self.counted = counted
        #: When the rows on the screen were read (the heading's "read at"): the build, then
        #: each change of a row - a landing, a read judged again - as the whole-day re-judges
        #: every half minute made it say before (block 29, section 4).
        self.read_at = read_at
        self.built = built
        #: What the day was read with - Black Box's count, the ledger's read, this PC's own
        #: reads - for the refresh to tell what moved since; and the mark of the plans'
        #: currency values the rows were priced by (block 33, section 3b), never newer than
        #: the values the rows were really worth by.
        self.marks: dict[str, Any] = dict(marks or {})
        #: Oldest first by (time, archive id, the order it came in); the whole day's
        #: order - newest first - is this read backwards.
        self.asc: list[Entry] = []
        self.by_key: dict[str, Entry] = {}
        self.by_second: dict[str, list[Entry]] = {}
        self.by_thing: dict[tuple[str, Any], list[Entry]] = {}
        self.by_message: dict[str, list[Entry]] = {}
        self.archive_by_event: dict[str, list[Entry]] = {}
        #: The hearings of each message, by what it said and which PC heard it, in the
        #: order heard: the fold's pairs (``droprecord.fold``).
        self.hearings: dict[str, dict[str, list[tuple[Any, ...]]]] = {}
        self.line_at: dict[str, tuple[str, str, int]] = {}
        self.pair_message: dict[tuple[str, int], str] = {}
        self.waiting: set[Entry] = set()
        #: The rows that clear a threshold, in the order they landed, and where the burst
        #: each is in begins (an index into it).
        self.candidates: list[Entry] = []
        self._starts: list[int] = []
        self.rows = 0
        self.drops = 0
        self.folded = 0
        self.landed = 0
        self.seq = 0
        #: Every change of a row, in order: (seq, its key, the key it had before where
        #: that changed, what its row was, what it is) - what the page is told of.  The
        #: newest CHANGES_KEPT are kept (``changes_from``: the number before the oldest
        #: kept); a page that holds an older number takes today whole.
        self.changes: list[tuple[int, str, str, Any, Any]] = []
        self.changes_from = 0
        self.rejudged = 0
        #: The ledger's trade rows today's rows stand for (their fills), counted.
        self.folds: dict[str, int] = {}
        #: A view's counts - rows shown and drops among them - as of a change, by the view.
        self.views: dict[Any, list[int]] = {}

    # -- the day built whole -------------------------------------------------------

    @classmethod
    def built_from(cls, day: str, judged: Sequence[tuple[Event, Verdict]], inputs: Inputs, *,
                   row_of: Callable[[Event, Verdict], dict[str, Any]], lines: Iterable[Mapping[str, Any]] = (),
                   bases: Mapping[str, Event] | None = None, counted: int | None = None, read_at: Any = None,
                   built: int = 0, marks: Mapping[str, Any] | None = None) -> "KeptDay":
        """The day as the whole build judged it (newest first, as ``drops.read_day``
        gives it), with the hearings of its record's lines and the events as they were
        before the build priced a bound one as unsellable (``bases``, by key)."""
        kept = cls(day, inputs, row_of=row_of, counted=counted, read_at=read_at, built=built, marks=marks)
        for line in lines:
            kept._hear(line)
        kept._pair_all()
        entries = []
        for event, verdict in judged:
            base = (bases or {}).get(event.dedup_key, event)
            entry = Entry(base, kept._next(), hearing_of(event))
            entry.event, entry.verdict = event, verdict
            entries.append(entry)
        for entry in entries:                          # newest first, as the build's seconds are
            kept._index(entry)
        kept.asc = list(reversed(entries))
        for entry in entries:
            kept._set_row(entry, log=False)
        kept.folded = sum(1 for entry in entries if entry.verdict is not None and entry.verdict.kind == KIND_FOLDED)
        for entry in entries:
            kept._folds(entry.verdict, 1)
        kept._decide(entries)
        return kept

    def _next(self) -> int:
        self.landed += 1
        return self.landed

    def _index(self, entry: Entry, *, at_end: bool = True) -> None:
        self.by_key[entry.base.dedup_key] = entry
        second = self.by_second.setdefault(entry.at, [])
        second.append(entry) if at_end else second.insert(0, entry)
        self.by_thing.setdefault((entry.base.entity_kind, entry.base.entity_id), []).append(entry)
        if entry.message is not None:
            self.by_message.setdefault(entry.message, []).append(entry)
        else:
            self.archive_by_event.setdefault(event_key_of(entry.base), []).append(entry)

    def _unindex(self, entry: Entry) -> None:
        self.by_key.pop(entry.base.dedup_key, None)
        for held, key in ((self.by_second, entry.at), (self.by_thing, (entry.base.entity_kind, entry.base.entity_id)),
                          (self.by_message, entry.message), (self.archive_by_event, event_key_of(entry.base))):
            found = held.get(key)
            if found is not None and entry in found:
                found.remove(entry)
                if not found:
                    held.pop(key, None)
        self.waiting.discard(entry)
        if entry in self.candidates:
            place = self.candidates.index(entry)
            del self.candidates[place]
            del self._starts[place]

    # -- the hearings of each message (droprecord.fold, kept) --------------------------

    def _hear(self, line: Mapping[str, Any]) -> tuple[str, str, int]:
        """One hearing put with the others of its message: which message, which PC, which
        of that PC's hearings of that message it is."""
        said = str(line.get("drop_key") or line.get("key"))
        machine = str(line.get("machine") or "").upper()
        by_machine = self.hearings.setdefault(said, {})
        rows = by_machine.setdefault(machine, [])
        rows.append(_hearing_small(line))
        where = (said, machine, len(rows) - 1)
        self.line_at[str(line.get("key"))] = where
        return where

    def _hearings_of(self, said: str, n: int) -> list[dict[str, Any]]:
        return [_hearing_said(rows[n]) for rows in self.hearings.get(said, {}).values() if n < len(rows)]

    def _pair_all(self) -> None:
        from .droprecord import _one

        for said, by_machine in self.hearings.items():
            for n in range(max(len(rows) for rows in by_machine.values())):
                self.pair_message[(said, n)] = str(_one(self._hearings_of(said, n))["key"])

    def heard(self, key: str) -> bool:
        """Whether a line of the record (by its key) is in the day already."""
        return str(key) in self.line_at

    # -- a drop landing -------------------------------------------------------------

    def land(self, line: Mapping[str, Any], events: Callable[[Mapping[str, Any]], list[Event]]) -> list[Entry]:
        """One line heard - on this PC, or by the other and read in the record - put in the
        day: a new drop judged, or the other hearing of one already here folded with it.
        ``events(drop)`` names and prices a (folded) drop: ``droprecord.to_events`` with the
        window's reference.  The rows whose alert this decided or changed come back.

        A line whose own time falls on another day is not this day's (block 33, section
        4): nothing of the day moves for it and nothing comes back."""
        from .droprecord import _one

        # The window's funnel (``AppState._judge_one``) refuses such a line with its reason
        # first; this is the belt for every other caller - the day built whole re-offers
        # every line heard since its mark, the refused one among them.
        if local_day(line.get("at")) != self.day:
            return []
        if self.heard(str(line.get("key"))):
            return []
        said, machine, n = self._hear(line)
        hearings = self._hearings_of(said, n)
        message = self.pair_message.get((said, n))
        if message is not None and message in self.by_message:
            return self._fold_again(said, n, message)
        drop = _one(hearings)
        self.pair_message[(said, n)] = str(drop["key"])
        whole = dict(line)
        whole.update({name: drop[name] for name in ("key", "map_id", "map_name", "seen_by")})
        return self._add(events(whole), str(drop["key"]))

    def _add(self, fresh: Sequence[Event], message: str) -> list[Entry]:
        if not fresh:
            return []
        entries = [Entry(event, self._next(), message) for event in fresh]
        # An archive row of the same drop gives way to Compass's (``drops.joined_with_the_record``):
        # the first as many as land of it, in the day's order.
        gone: list[Entry] = []
        for entry in entries:
            same = self.archive_by_event.get(event_key_of(entry.base))
            if same:
                newest_first = sorted(same, key=lambda one: one.order, reverse=True)
                gone.append(newest_first[0])
        for entry in gone:
            self._remove(entry)
        burst = any(entry.clears for entry in gone)
        if self.counted is not None:
            self.counted += len(entries) - len(gone)
        at, id_ = entries[0].at, entries[0].id
        place = bisect.bisect_left(self.asc, (at, id_), key=lambda one: (one.at, one.id))
        self.asc[place:place] = list(reversed(entries))
        for entry in entries:
            self._index(entry)
        types = self.inputs.types
        wanted = {i for event in fresh if event.entity_kind == "item"
                  for i in (event.entity_id, event.source_entity_id) if i is not None}
        missing = {int(i) for i in wanted if int(i) not in types}
        if missing:
            types.update({int(k): v for k, v in self.inputs.types_of(missing).items()})
        matched = set(self.inputs.post.coin_matched) if self.inputs.post is not None else set()
        if self.inputs.post is not None:
            self.inputs.post.settle([entry.base for entry in entries], _Seconds(self.by_second))
        touched = list(entries)
        if self.inputs.post is not None and len(self.inputs.post.coin_matched) != len(matched):
            # A coin payment this one was bought with, heard before it: its rows fold now.
            for key in self.inputs.post.coin_matched - matched:
                found = self.by_key.get(key[1])
                if found is not None and found not in touched:
                    touched.append(found)
        # A thing he wears, taken out of its piece and put back: the row that came out is
        # read by the one that goes back in, whichever lands first (``drops.taken_out_of``).
        for entry in list(touched):
            for other in self._same_thing_worn(entry):
                if other not in touched:
                    touched.append(other)
        for entry in touched:
            self._judge(entry)
        return self._decide(touched, burst=burst)

    def _same_thing_worn(self, entry: Entry) -> list[Entry]:
        """The other rows of the same thing going the other way, where the thing is one he
        wears: a thing taken out of a piece is read by the row that puts it back
        (``drops.taken_out_of``: the -N between it and the next read of what is worn), so a
        row landing can change an earlier one of the same thing - never any other."""
        base = entry.base
        holdings = self.inputs.holdings
        if (base.entity_kind != "item" or base.entity_id is None or holdings is None
                or int(base.entity_id) not in holdings.gear_totals):
            return []
        return [other for other in self.by_thing.get((base.entity_kind, base.entity_id), ())
                if other is not entry and other.base.quantity == -base.quantity]

    def _remove(self, entry: Entry) -> None:
        self._unindex(entry)
        place = bisect.bisect_left(self.asc, (entry.at, entry.id), key=lambda one: (one.at, one.id))
        while place < len(self.asc) and self.asc[place] is not entry:
            place += 1
        if place < len(self.asc):
            del self.asc[place]
        self._count(small(entry), None)
        self._folds(entry.verdict, -1)
        if entry.verdict is not None and entry.verdict.kind == KIND_FOLDED:
            self.folded -= 1
        self._change(entry.base.dedup_key, "", small(entry), None)

    def _fold_again(self, said: str, n: int, message: str) -> list[Entry]:
        """The other PC's hearing of a message already in the day (or a hearing whose map
        was placed after it was heard): the drop folded again, as ``droprecord.fold`` folds
        it - its key the first hearing's, its map the best hearing's, seen by both.  Its
        verdicts stand; only who heard it and where it was can move."""
        from .droprecord import _one

        drop = _one(self._hearings_of(said, n))
        new_message = str(drop["key"])
        entries = self.by_message.get(message) or []
        seen = " + ".join(drop.get("seen_by") or [])
        pairs = []
        changed = []
        for entry in entries:
            kind = "c" if entry.base.entity_kind == "currency" else "i"
            fields = dict(dedup_key=f"{new_message}:{kind}:{entry.base.entity_id}", machine=seen,
                          map_id=drop.get("map_id"), map_name=str(drop.get("map_name") or ""))
            base = dataclasses.replace(entry.base, **fields)
            if base == entry.base:
                continue
            pairs.append((entry.base, base))
            event = base if entry.event is entry.base else dataclasses.replace(entry.event, **fields)
            changed.append((entry, base, event))
        self.pair_message[(said, n)] = new_message
        if not changed:
            return []
        if self.inputs.post is not None:
            self.inputs.post.rekey(pairs)
        if new_message != message:
            self.by_message[new_message] = self.by_message.pop(message)
        for entry, base, event in changed:
            was = entry.base.dedup_key
            self.by_key.pop(was, None)
            entry.base, entry.event, entry.message = base, event, new_message
            self.by_key[base.dedup_key] = entry
            self._set_row(entry, gone=was if was != base.dedup_key else "")
        return self._decide([entry for entry, _, _ in changed])

    def map_found(self, line: Mapping[str, Any]) -> list[Entry]:
        """A hearing whose map was placed after it was heard (block 26, section 5): its
        drop folded again with the map it now has."""
        where = self.line_at.get(str(line.get("key")))
        if where is None:
            return []
        said, machine, n = where
        self.hearings[said][machine][n] = _hearing_small(line)
        message = self.pair_message.get((said, n))
        if message is None or message not in self.by_message:
            return []
        return self._fold_again(said, n, message)

    # -- judging one row --------------------------------------------------------------

    def _judge(self, entry: Entry) -> bool:
        """The row judged by the day's reads and ledger as they stand - the one function
        (``drops.classify``) with the siblings and the rows of the same thing the whole
        day's build hands it.  True when its verdict or its event moved."""
        inputs = self.inputs
        siblings = [one.base for one in self.by_second.get(entry.at, ())]
        same = _Bases(self.by_thing.get((entry.base.entity_kind, entry.base.entity_id), ()))
        verdict = classify(entry.base, siblings=siblings, holdings=inputs.holdings, item_types=inputs.types,
                           same_item=same, trading_post=inputs.post, recipes=inputs.recipes, item_ways=inputs.ways)
        event = entry.base
        if inputs.holdings is not None and _arrived_bound(event, inputs.holdings):
            event = as_unsellable(event)
        if inputs.cannot_sell is not None:
            event = unpriced_if(event, inputs.cannot_sell)
        if verdict == entry.verdict and event == entry.event:
            return False
        was_folded = entry.verdict is not None and entry.verdict.kind == KIND_FOLDED
        self._folds(entry.verdict, -1)
        self._folds(verdict, 1)
        entry.verdict, entry.event = verdict, event
        self.folded += int(verdict.kind == KIND_FOLDED) - int(was_folded)
        self._set_row(entry)
        return True

    def _set_row(self, entry: Entry, *, log: bool = True, gone: str = "",
                 row: Mapping[str, Any] | None = None) -> None:
        """Its row made by the day's row function - or ``row``, one already made for it
        (the re-price compares before it sets, and prices no row twice)."""
        before = small(entry)
        verdict = entry.verdict
        if verdict is None:
            return
        entry.row = row if row is not None else (None if verdict.kind == KIND_FOLDED
                                                 else self.row_of(entry.event, verdict))
        if entry.waits:
            self.waiting.add(entry)
        else:
            self.waiting.discard(entry)
        after = small(entry)
        self._count(before, after)
        if log:
            self._change(entry.base.dedup_key, gone, before, after)
        entry.seq = self.seq

    def reprice_the_currencies(self) -> int:
        """Every wallet-currency row (not Coin: its worth is its own amount,
        ``blackbox.Event.is_coin``) whose row would read differently now - worth, its words
        or its basis - set again by the day's own row function (``self.row_of``, the
        window's ``drops_row_of``, which reads the plans' values as they stand), its verdict,
        event, rule, sound and why untouched (block 33, section 3b).  A change per row moved,
        so the page is told of those and no other; how many moved.  A judging never touches
        these rows (``_judge`` sees the same verdict and event), so the values moving is the
        one thing that can, and this is the one place that does it."""
        moved = 0
        for entry in self.asc:
            verdict = entry.verdict
            if (verdict is None or verdict.kind == KIND_FOLDED or entry.base.entity_kind != "currency"
                    or entry.base.is_coin):
                continue
            fresh = self.row_of(entry.event, verdict)
            if all(fresh.get(name) == entry.said(name) for name in ("worth", "worth_text", "basis")):
                continue
            self._set_row(entry, row=fresh)          # one change (seq += 1); a row crossing a floor moves the view's counts
            moved += 1
        return moved

    def _folds(self, verdict: Verdict | None, sign: int) -> None:
        for key in (verdict.folds if verdict is not None else ()):
            left = self.folds.get(key, 0) + sign
            if left > 0:
                self.folds[key] = left
            else:
                self.folds.pop(key, None)

    def _count(self, before: Any, after: Any) -> None:
        for one, sign in ((before, -1), (after, 1)):
            if one is not None:
                self.rows += sign
                self.drops += sign * int(one[0] == KIND_DROP)

    #: How many changes of a row are kept for the page (block 29, section 2): a page asks
    #: within seconds, and a festival hour is 150,000 rows - more than a page that slept
    #: through half of them could be told of one by one.
    CHANGES_KEPT = 100_000

    def _change(self, key: str, gone: str, before: Any, after: Any) -> None:
        self.seq += 1
        self.changes.append((self.seq, key, gone, before, after))
        self.read_at = utc_now()
        if len(self.changes) > self.CHANGES_KEPT:
            cut = len(self.changes) - self.CHANGES_KEPT // 2
            self.changes_from = self.changes[cut - 1][0]
            del self.changes[:cut]

    def told_since(self, seq: int) -> bool:
        """Whether the changes since ``seq`` are all still kept - a page holding that
        number can be told of them one by one."""
        return self.changes_from <= seq <= self.seq

    # -- the alerts -------------------------------------------------------------------

    def _decide(self, entries: Iterable[Entry], *, burst: bool = False) -> list[Entry]:
        """Each row's alert (``alerts._judge``: its rule, or why none), then the burst
        rule over the rows that clear a threshold (``alerts.bursts`` and ``loudest``,
        ``evaluate``'s own) from the burst the earliest of them is in - the rows whose
        alert this decided or changed come back."""
        inputs = self.inputs
        touched: list[Entry] = []
        first = 0 if burst else None
        for entry in entries:
            if entry.verdict is None:
                continue
            fired = _judge(entry.event, entry.verdict, inputs.alerts or Alerts(), have_sound=inputs.have_sound)
            was = (entry.rule, entry.sound, entry.why)
            clears = fired.sounded
            if clears != entry.clears:
                if clears:
                    place = bisect.bisect_left(self.candidates, entry.order, key=lambda one: one.order)
                    self.candidates.insert(place, entry)
                    self._starts.insert(place, place)
                else:
                    place = self.candidates.index(entry)
                    del self.candidates[place]
                    del self._starts[place]
                first = place if first is None else min(first, place)
            elif clears:
                place = bisect.bisect_left(self.candidates, entry.order, key=lambda one: one.order)
                first = place if first is None else min(first, place)
            entry.clears = clears
            entry.rule, entry.sound, entry.why = fired.rule, fired.sound, fired.silent_because
            if was != (entry.rule, entry.sound, entry.why):
                touched.append(entry)
        if first is not None:
            touched += self._burst_again(first)
        seen: set[int] = set()
        return [entry for entry in touched if not (id(entry) in seen or seen.add(id(entry)))]

    def _burst_again(self, first: int = 0) -> list[Entry]:
        """The burst rule over the rows that clear a threshold, in the order they landed,
        from the start of the burst the ``first`` of them is in: the most valuable of each
        burst sounds, the rest are silent, "a louder one".  A burst before it is as it was:
        a drop landing at the end of the day refolds only the day's last burst."""
        changed = []
        begin = self._starts[first - 1] if 0 < first <= len(self._starts) else 0
        begin = min(begin, first) if first else 0
        ranked = [(rank, entry.event) for rank, entry in enumerate(self.candidates[begin:], start=begin)]
        groups = bursts(ranked)
        winners = {loudest(group) for group in groups}
        starts = {rank: group[0][0] for group in groups for rank, _ in group}
        for rank in range(begin, len(self.candidates)):
            entry = self.candidates[rank]
            self._starts[rank] = starts.get(rank, rank)
            fired = _judge(entry.event, entry.verdict, self.inputs.alerts or Alerts(), have_sound=self.inputs.have_sound)
            if rank in starts and rank not in winners:
                fired = louder(fired)
            now = (fired.rule, fired.sound, fired.silent_because)
            if now != (entry.rule, entry.sound, entry.why):
                entry.rule, entry.sound, entry.why = now
                changed.append(entry)
        return changed

    def fired(self, entry: Entry) -> Fired:
        """A row's alert as the log and the band read it."""
        event = entry.event
        return Fired(at=event.occurred_at, item_id=event.entity_id, name=event.name, quantity=event.quantity,
                     worth=event.worth, character=event.character, map_name=event.map_name, rarity=event.rarity,
                     icon=event.icon_url, rule=entry.rule, sound=entry.sound, silent_because=entry.why)

    def sounded(self) -> list[Fired]:
        """Today's alerts that sounded, oldest first."""
        return [self.fired(entry) for entry in self.candidates if entry.rule is not None]

    def decisions(self) -> list[Fired]:
        """Every row's alert, oldest first - what ``alerts.evaluate`` makes of the day, in
        its order (a message's rows in the order they came in it)."""
        return [self.fired(entry) for entry in sorted(self.asc, key=lambda one: one.order)
                if entry.verdict is not None]

    def rules_moved(self, alerts: Alerts, have_sound: Any = None) -> list[Entry]:
        """His rules changed: every row's alert decided again (they are all read by them)."""
        self.inputs.alerts, self.inputs.have_sound = alerts, have_sound
        return self._decide(list(self.asc))

    # -- reads landing: only the rows waiting for them (section 3) -----------------------

    def waiting_for_reads(self, holdings: Holdings) -> list[Entry]:
        """The rows a new reading of what he holds can change, oldest first: every row from
        the read before the earliest new one - its read before or after it is new - and
        every drop still waiting for a read (``Entry.waits``), whenever it landed.  A row
        before that and confirmed has both its reads already: final, never judged again."""
        old = self.inputs.holdings
        since = _earliest_new(old.times if old is not None else [], holdings.times)
        gear = _earliest_new(old.gear_times if old is not None else [], holdings.gear_times)
        starts = [when for when in (since, gear) if when is not None]
        if not starts:
            return []                                  # no read that the day did not have
        wanted: set[Entry] = set(self.waiting)
        if starts:
            from .drf import seven_digits

            first = min(starts)
            stamp = seven_digits(first) if first.year > 1 else ""       # a read gone: every row
            place = bisect.bisect_left(self.asc, stamp, key=lambda one: one.at) if stamp else 0
            # A thing, not a currency: the reads of what he holds say nothing of a wallet row.
            wanted.update(entry for entry in self.asc[place:] if entry.base.entity_kind == "item")
        return sorted(wanted, key=lambda one: one.order)

    def waiting_for_the_ledger(self, post: TradingPost) -> tuple[list[Entry], list[Entry], Any]:
        """The rows a new reading of the ledger can change, oldest first: every row from the
        earliest moment a new fact of it reaches, settled again (``TradingPost.facts_since``),
        and the rows before that inside a new listing's reach, only judged again; and from when."""
        old = self.inputs.post
        if old is None:
            return list(self.asc), [], None
        since, windows = post.facts_since(old)
        from .drf import seven_digits

        place = (bisect.bisect_left(self.asc, seven_digits(since), key=lambda one: one.at)
                 if since is not None else len(self.asc))
        again: dict[int, Entry] = {}
        for low, high in windows:
            first = bisect.bisect_left(self.asc, seven_digits(low), key=lambda one: one.at)
            last = bisect.bisect_right(self.asc, seven_digits(high), key=lambda one: one.at)
            for entry in self.asc[first:min(last, place)]:
                again[id(entry)] = entry
        return list(self.asc[place:]), sorted(again.values(), key=lambda one: one.order), since

    def take_the_ledger(self, post: TradingPost, rows: Sequence[Entry], also: Sequence[Entry] = ()) -> list[Entry]:
        """The new reading of the ledger taken: what the reading before decided of every row
        carried over, ``rows`` let go and settled again in the order they landed against it,
        they and ``also`` (inside a listing's reach, settled as before) judged again.  The
        rows whose alert moved come back."""
        old = self.inputs.post
        mine = {id(entry) for entry in rows}
        if old is not None:
            post.carry(old)
            before_coins = set(old.coin_matched)
        else:
            before_coins = set()
        post.forget(entry.base for entry in rows)
        self.inputs.post = post
        # Newest first, as a whole day's rows are handed to the settling.
        post.settle([entry.base for entry in reversed(rows)], _Seconds(self.by_second))
        touched = list(rows) + [entry for entry in also if id(entry) not in mine]
        seen = {id(entry) for entry in touched}
        for key in (before_coins ^ post.coin_matched):
            found = self.by_key.get(key[1])
            if found is not None and id(found) not in seen:
                touched.append(found)
                seen.add(id(found))
        return self.judge_again(touched)

    def judge_again(self, rows: Iterable[Entry]) -> list[Entry]:
        """These rows judged again by the day's inputs as they stand now - the verdicts,
        the rows and the alerts that moved.  The rows whose alert moved come back."""
        moved = [entry for entry in rows if self._judge(entry)]
        self.rejudged += len(moved)
        return self._decide(moved) if moved else []

    # -- what the screens read ------------------------------------------------------------

    def newest_first(self) -> list[Entry]:
        return self.asc[::-1]

    def verdicts(self) -> list[tuple[Event, Verdict]]:
        """The day newest first, as ``drops.read_day`` gives a day."""
        return [(entry.event, entry.verdict) for entry in reversed(self.asc) if entry.verdict is not None]

    def row_list(self) -> list[dict[str, Any]]:
        """The Drops tab's rows, newest first (the folded ones are not rows)."""
        return [entry.row for entry in reversed(self.asc) if entry.shown]

    def changed_since(self, seq: int) -> tuple[list[Entry], list[str]]:
        """The rows added or changed since the page's ``seq`` (its newest first) and the
        keys of rows gone since - a row folded away, or a key a second hearing changed."""
        place = bisect.bisect_right(self.changes, seq, key=lambda one: one[0])
        keys: dict[str, None] = {}
        gone: list[str] = []
        for _, key, was, before, after in self.changes[place:]:
            if was:
                gone.append(was)
            if after is None:
                gone.append(key)
                keys.pop(key, None)
            else:
                keys[key] = None
        found = [self.by_key[key] for key in keys if key in self.by_key and self.by_key[key].shown]
        # Newest first, a message's rows in the order they came in it - the whole day's order.
        found.sort(key=lambda one: (one.at, one.id, -one.landed), reverse=True)
        return found, [key for key in dict.fromkeys(gone) if key not in keys]

    def newer_than(self, after: str) -> list[Entry]:
        """The rows newer than ``after`` (a row's time), newest first."""
        place = bisect.bisect_right(self.asc, str(after or ""), key=lambda one: one.at) if after else 0
        return [entry for entry in reversed(self.asc[place:]) if entry.shown]

    def delta_since(self, seq: int, shows: Callable[[Any], bool]) -> tuple[int, int]:
        """How many more rows a view shows since ``seq``, and how many more drops among them."""
        place = bisect.bisect_right(self.changes, seq, key=lambda one: one[0])
        rows = drops = 0
        for _, _, _, before, after in self.changes[place:]:
            for one, sign in ((before, -1), (after, 1)):
                if shows(one):
                    rows += sign
                    drops += sign * int(one[0] == KIND_DROP)
        return rows, drops

    def view_counts(self, view: Any, shows: Callable[[Any], bool]) -> tuple[int, int]:
        """The rows a view shows today and the drops among them, kept by the view and moved
        by the changes since (``delta_since``); counted whole once, the first time it is
        asked.  The view that shows everything is the day's own counts."""
        which, search, at_least = view
        if which == "all" and not search and not at_least:
            return self.rows, self.drops
        held = self.views.get(view)
        if held is None or not self.told_since(held[0]):
            rows = drops = 0
            for entry in self.asc:
                one = small(entry)
                if shows(one):
                    rows += 1
                    drops += int(one[0] == KIND_DROP)
            held = [self.seq, rows, drops]
            if len(self.views) >= 16:
                self.views.pop(next(iter(self.views)))
        else:
            rows, drops = self.delta_since(held[0], shows)
            held = [self.seq, held[1] + rows, held[2] + drops]
        self.views[view] = held
        return held[1], held[2]

    def summary(self) -> dict[str, Any]:
        return {"day": self.day, "rows": self.rows, "drops": self.drops, "folded": self.folded,
                "counted": self.counted, "seq": self.seq, "built": self.built, "waiting": len(self.waiting),
                "candidates": len(self.candidates), "rejudged": self.rejudged}


def _earliest_new(old: Sequence[Any], new: Sequence[Any]) -> Any:
    """The read before the earliest read in ``new`` that ``old`` has not: where a new read
    begins to move the reads around the rows.  A read gone from ``new`` moves everything
    (the start of time); None when nothing is new."""
    had = set(old)
    now = set(new)
    if had - now:
        import datetime as _dt

        return _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)
    fresh = sorted(now - had)
    if not fresh:
        return None
    ordered = sorted(now)
    place = ordered.index(fresh[0])
    return ordered[place - 1] if place > 0 else fresh[0]


__all__ = ["KeptDay", "Entry", "Inputs", "hearing_of", "small"]
