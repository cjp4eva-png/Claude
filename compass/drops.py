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

from .everywhere import NO_MAP, NO_MAP_HEARD, NO_MAP_NAME  # the words live in the one lookup (block 14, 4d)

import datetime as _dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .archive import iter_snapshot, snapshot_time
from .shared import whole_files
from .blackbox import (COIN_ID, KIND_COIN, KIND_CURRENCY, KIND_DROP, KIND_MOVE, KIND_PURCHASE,
                       KIND_SALE, KIND_SPENT, KIND_USED, Event)
from .manifest import parse_time
from .droprecord import VENDOR_BASIS, as_unsellable

#: What a row says when the feed has seen it and the account has not confirmed it.
NOT_YET = "seen in game, not yet confirmed"
#: ...and when two reads have gone by without confirming it.
NOT_IN_THE_READS = "seen in game {when}, not in the API's reads"
#: How many of a day's rows the Drops tab reads (block 19, section 4): every day
#: since Black Box's first week is read whole (the busiest, 18 September, holds
#: 11,421 on his clock); the import days of 11 to 14 August (up to a million
#: rows) are read to their newest 20,000, and the day's heading says so.  Until
#: this block it was the newest 5,000, so an older swap of the day was never read.
DAY_ROWS = 20_000
#: How many reads a drop waits for before it is called unconfirmed rather than
#: merely new...
READS_BEFORE_GIVING_UP = 2
#: ...each taken this long after the drop or more (block 18, section 5 (d)): the
#: API refreshes account data within about five minutes, so a read a minute after
#: a drop - the window's own, on the PC he plays on - can confirm, never condemn.
GIVE_UP_AFTER_SECONDS = 300

#: What a move's row says, in the owner's own framing: it is not a drop, and the
#: reason is that it went somewhere and came back.
MOVED = "not a drop · moved"
#: A gear swap (block 18, section 7; his "It should just say swapped"): one piece
#: of gear went down and one came up in one message.  Salvaging never gives a
#: piece of gear, so "salvaged: Nika's Boots" was untrue.  Not a drop.
KIND_SWAPPED = "swapped"
SWAPPED = "swapped"
SWAPPED_VERDICT = "not a drop · swapped"
#: A slot change (block 19, section 2; his "agreed" of 24 September): a thing he
#: wore, taken out of the piece it sat in and put back, or into another.  The
#: account's own gear reads say which piece; "gear" when a read names none (a
#: ring or a weapon taken off is itself the piece).
KIND_TAKEN_OUT = "taken out"
TAKEN_OUT = "taken out of your {piece}"
TAKEN_OUT_VERDICT = "not a drop · taken out of your {piece}"
PUT_INTO = "put into your {piece}"
YOUR_GEAR = "gear"
#: An infusion swapped in a gear slot (block 21, section 1; list item 119; his "they
#: were different infusions of different color, separate items"): an infusion put
#: into a slot that held one pops the one that was there back into the bags, and the
#: feed names the one that went in as the source of the one that came out.  Never a
#: drop, never sounds.  The piece is named when the gear reads show it (block 19's
#: reader); "gear" when they do not - never a guess.
SLOT_SWAP_OUT = "taken out of your {piece} when {name} went in"
SLOT_SWAP_IN = "put into your {piece} in place of {name}"
#: ...and what the alert log says of the one that came out.
SLOT_SWAP_REASON = "taken out of your {piece}"
#: What sits in an infusion socket: the reference's item type and its infusion flags.
SLOTTED_TYPE = "UpgradeComponent"
SLOTTED_FLAGS = frozenset({"Infusion", "Enrichment"})
#: A forge (block 19, section 3; his "Forged should be the word"): one item came
#: out and two or more different items went in, in one message - the Mystic
#: Forge takes four, an attunement a ring and three materials.  Not a drop.
KIND_FORGED = "forged"
FORGED_FROM = "forged from {names}"
FORGED_VERDICT = "not a drop · forged"
#: What else one-out-of-two-or-more-in is (block 20, section 2; his "yes, those are
#: good ideas" of 24 September): crafted at a station, made by a recipe neither list
#: holds - never a drop - and what a salvage gives, which IS a drop (his "there is a
#: chance of getting a very rare item when you salvage").
KIND_CRAFTED = "crafted"
CRAFTED_FROM = "crafted from {names}"
CRAFTED_VERDICT = "not a drop · crafted"
KIND_MADE = "made"
MADE_FROM = "made from {names}"
MADE_VERDICT = "not a drop · made"
SALVAGED_OUT_OF = "salvaged from {names}"
#: ...and what the things that went in read: a thing's own row as it leaves the bags and gives what came out of
#: it, its verb the thing's own way, by the rule the rows of what came out are said by (``verb_of``; block 39,
#: section 2; his 115) - "opened: it gave Fractal Relic" for the Bag of Fractal Relics, "salvaged: it gave ..." for
#: gear, "used: it gave ..." for the rest.
IT_GAVE = "{verb}: it gave {what}"
SALVAGED_IT_GAVE = IT_GAVE.format(verb="salvaged", what="{what}")
_IT_GAVE_LEAD = ": it gave "
_AND_MORE = re.compile(r" and [\d,]+ more$")


def what_it_gave(says: Any) -> str:
    """The names a row's "it gave" words show - "Ursus Oblige" of "opened: it gave Ursus Oblige", "Ursus Oblige,
    Piece of Unidentified Gear" of "... it gave Ursus Oblige, Piece of Unidentified Gear and 1 more" - or "" for
    a row that gave nothing.  What a search matches besides the row's own name (block 40, section 1b; his 150):
    "Ursus Oblige" listed the 33 rows named so and not the chest's own row that gave it."""
    said = str(says or "")
    _, found, what = said.partition(_IT_GAVE_LEAD)
    return _AND_MORE.sub("", what) if found else ""


USED_IT_SALVAGED = "used: it salvaged {names}"
WENT_INTO = "used: it went into {what}"
WENT_INTO_THE_FORGE = "used: it went into the Mystic Forge"
#: The key that left in the message a box was opened in: what opened the Black Lion
#: Chest (block 21, section 2), where it read "the feed does not say where it went".
#: The game names the key by the box: "Black Lion Chest Key" ("This key will unlock
#: one Black Lion Chest", its own description).
USED_IT_OPENED = "used: it opened {name}"
#: A wallet currency - or a coin pickup (block 35, section 6) - that arrived with nothing in its
#: message to say where from (block 31, section 6c): said in place, never a blank - as a thing that
#: left says it of itself.  The sentence lives in the one lookup.
from .everywhere import NOT_SAID_WHERE_FROM as CURRENCY_FROM_NOT_SAID  # noqa: E402
KEY_OF = "{name} Key"
#: A salvage-o-matic never leaves the bags: its fee does, in the salvage's message
#: - 3, 30 or 60 copper a piece (Copper-Fed, Runecrafter's, Silver-Fed).
SALVAGE_FEE = "salvage fee"
SALVAGE_FEES = (3, 30, 60)
#: The archive's and the API's type of a salvage kit, and of what is salvaged.
SALVAGE_KIT = "Tool"
SALVAGED_GEAR = ("Weapon", "Armor", "Trinket", "Back")
#: Bought and sold on the trading post (block 19, section 5; his "keep it"): a
#: thing picked up out of the delivery box that the ledger's fills explain is
#: one row, never a drop; the coin that paid for it folds into it.
BOUGHT_ON_TP = "bought {quantity:,} on the trading post · {each} each · {paid} paid · from the delivery box"
SOLD_ON_TP = "sold {quantity:,} on the trading post · {each} each · {net} after fees"
LISTED_ON_TP = "listed on the trading post"
#: A row folded into another: the coin a fill cost, shown in the purchase's row.
KIND_FOLDED = "folded"
#: How far back a pickup looks for the fills it is made of, and how close a
#: coin message must be to its fill.
PICKUP_LOOKS_BACK = _dt.timedelta(minutes=30)
FILL_NEAR = _dt.timedelta(seconds=60)
PICKUP_SKEW = _dt.timedelta(seconds=5)
#: How near a thing leaving the bags must be to a listing's creation.
LISTING_NEAR = _dt.timedelta(seconds=90)
#: A thing alone in its message - nothing left the bags, the feed names no source -
#: is his own purchase the moment it lands when Compass can already tell (block 20,
#: section 1b): a coin-only message in the minute before it took about what that
#: many cost, within a tenth, at any price Compass knows of the thing...
SPEND_BEFORE = _dt.timedelta(seconds=60)
SPEND_NEAR = 0.10
#: ...and of 10 silver or more: a waypoint's fee is a coin-only message too, and
#: every coin-only message under it that the rule took for a purchase from 8 to 24
#: September was one (7 of them, 1s 24c to 3s 81c, before a Piece of Unidentified
#: Gear, an Egg; none a purchase the ledger knew of).
SPEND_AT_LEAST = 1_000
#: ...and when the fills are not on record yet, its words come from the coin, or
#: from his own order's price - bought, as the settled sentence says (block 21, 2).
ON_TP_UNSETTLED = "bought {quantity:,} on the trading post · {each} each · {paid} paid"
#: A thing bought from a vendor for a currency (block 22, section 1; list item 120;
#: his decision of 25 September): never a drop, never sounds.  What was paid as the
#: currency's own row of that second says it; coin as money.
BOUGHT_FOR = "bought for {paid}"
#: ...never a key of the wallet: the game describes each as "Used to open" or "Used
#: to loot" a chest in the world, and what arrives beside one came out of that chest.
KEY_CURRENCY = ("Used to open", "Used to loot")
#: The rows that are not drops and say so after their name, with no worth.
NOT_A_DROP_KINDS = (KIND_SWAPPED, KIND_TAKEN_OUT, KIND_FORGED, KIND_CRAFTED, KIND_MADE)
#: What the worth column says for them: they are not a gain, so no amount.
NO_WORTH_NOT_A_DROP = "not a drop"

#: The item type the archive gives a thing that is opened rather than sold.
CONTAINER = "Container"

#: What the kinds of thing a drop can have come out of are called, in the words
#: the owner's board uses, by the item's own type in the API's record (reference
#: api-items): a container is opened; gear is salvaged; a Consumable - Karmic
#: Retribution, the Liquid Karma, a Tome of Knowledge, a Transmutation Charge -
#: or any other thing of a known type is used (block 35, section 6; the check of
#: 5583e8a, Finding 8: "opened: Karmic Retribution" named a thing he uses).  A
#: thing whose type is not on record only says what it came out of.
OPENED_FROM = ("Container",)
SALVAGED_FROM = ("Weapon", "Armor", "Trinket", "Back", "Bag")
#: ...and by the record's own words, whatever the type (block 36, section 1; the check of cef1e4f,
#: Finding 1; his 42): a chest, box or bag the game files as a Gizmo or a Consumable begins its
#: description "Double-click to open." ("Castora: Hero's Choice Chest", a Gizmo: "Double-click to
#: open.\nContains materials from Castora."), and a salvage item the game files as a Trophy is
#: described "Salvage Item" ("Salvageable Hide", 22331; "Mostly-Digested Boots" with a line of flavour
#: under it).  The first sentence whole: "Double-click to open the Mystic Forge.", "... a rift to the
#: Mists." and "... a carton of rotten eggs." open no box.
OPENS_WORDS = "Double-click to open."
SALVAGE_WORDS = "Salvage Item"
#: ...and three more beginnings, his choice (block 37, section 3; the check of f5bae75, Finding 2; his 76): a thing
#: whose description begins "Contains" (Package of Old Equipment, Bag and Handful of Fractal Relics, the Birthday
#: Card), "Double-click to pick your choice of rewards" (the Commander's Choice Chests of Bava Nisos and of
#: Convergence: Nexus of Eternity) or "Sift through" (Pile of Silky Sand) is opened.  "Double-click to exchange for
#: items." (the Black Lion Statuette and Claim Ticket) opens nothing he chose: those stay "used:".
OPENS_BEGINNINGS = ("Contains", "Double-click to pick your choice of rewards", "Sift through")
OPENED, SALVAGED, USED = "opened", "salvaged", "used"


def way_of(description: Any) -> str:
    """What an item's own description says is done with it: OPENED, SALVAGED, or "" (block 36, section 1; the
    beginnings he chose, block 37, section 3).  Read once for every item, with the reference
    (``graph.loaders.ReferenceData.ways``)."""
    first = str(description or "").split("\n", 1)[0].strip()
    if first == SALVAGE_WORDS:
        return SALVAGED
    if first == OPENS_WORDS or first.startswith(OPENS_WORDS + " ") or first.startswith(OPENS_BEGINNINGS):
        return OPENED
    return ""


def verb_of(kind: str, way: str = "") -> str:
    """THE rule for the verb of the "from" cell (block 36, section 1): "opened" for a Container and for a
    thing whose description says it opens; "salvaged" for gear and for a thing described "Salvage Item";
    "used" for any other thing of a known type; "" where the type is not on record."""
    if kind in OPENED_FROM or way == OPENED:
        return OPENED
    if kind in SALVAGED_FROM or way == SALVAGED:
        return SALVAGED
    return USED if kind else ""

#: What a plan line says when the drop feed has seen the thing arrive.
SEEN_IN_GAME = "seen in game {when}"
CONFIRMED_BY_THE_API = "confirmed by the API {when}"


@dataclass(frozen=True, slots=True)
class Verdict:
    """What one row of the feed is, and why.  Slotted (block 29, section 2)."""

    kind: str
    #: What the row says in the "from" column, in the game's words.
    says: str = ""
    #: True only for a drop the account's own reads have confirmed.
    confirmed: bool = True
    #: Why it is not confirmed, when it is not.
    waiting: str = ""
    #: What the worth column shows when it is not the row's own market worth: what
    #: was paid for a thing bought on the trading post (block 19, section 5).
    worth: int | None = None
    #: The ledger's trade rows this row stands for (their transaction ids): they
    #: are not shown again beside it (block 19, section 5).
    folds: tuple[str, ...] = ()
    #: What the alert log says of it, where that is not its words: an infusion swapped
    #: out of a slot is "taken out of your gear" there (block 21, section 1).
    reason: str = ""

    @property
    def is_drop(self) -> bool:
        return self.kind == KIND_DROP

    @property
    def sounds(self) -> bool:
        """Whether an alert may sound for this row at all."""
        return self.is_drop and self.confirmed


# --------------------------------------------------------- the account's reads --

def utc_folders(days: Iterable[str]) -> list[str]:
    """The UTC dates the recorder's snapshot folders are named by that his own
    days asked for cover: on his clock (UTC-4) a day is two of them."""
    out: set[str] = set()
    for day in days:
        try:
            start = _dt.datetime.strptime(str(day), "%Y-%m-%d")
        except ValueError:
            out.add(str(day))
            continue
        first = start.astimezone(_dt.timezone.utc)
        last = (start + _dt.timedelta(days=1)).astimezone(_dt.timezone.utc) - _dt.timedelta(microseconds=1)
        on = first.date()
        while on <= last.date():
            out.add(on.isoformat())
            on += _dt.timedelta(days=1)
    return sorted(out)


# The reads a past day is judged by (block 33, section 2): every read up to the day's end
# and, after it, the reads until the day has settled - the second read five minutes or more
# after the end (READS_BEFORE_GIVING_UP, GIVE_UP_AFTER_SECONDS), the day's last row judged
# as any other: two reads five minutes after it have come, and every rise up to then has
# been seen.  A read taken later changes nothing of the day.  Until this block every read
# of the day's second UTC folder counted, to eight in the evening of the next day: a past
# day's key moved with each read the puller landed (block 32's check, Finding 5: 27
# September judged whole again 8 times across three windows), and a rise the next day
# confirmed a row the day's own reads never had.  Named off the folder and the file name,
# as the recorder writes them (``archive.SnapshotWriter.start`` names a read by the same
# instant its header carries: 683 of 683 of his files); a name without a time counts as
# the day's.


def read_named_at(path: Path) -> _dt.datetime | None:
    """When a read was taken, off its folder and name (``2026-09-28/042018-509264ff``);
    None for a name that says no time."""
    return snapshot_time(Path(path))


def _last_day_end(days: Iterable[str]) -> _dt.datetime | None:
    """The end of the last of those days (``day_end``); None when none of them is a day
    (``utc_folders`` takes such a name as a folder's, and no bound goes with it)."""
    ends = []
    for day in days:
        try:
            ends.append(day_end(day))
        except ValueError:
            continue
    return max(ends) if ends else None


def settling_read(files: Sequence[Path], end: _dt.datetime, *, nth: int) -> _dt.datetime | None:
    """When the day settled: of the reads named GIVE_UP_AFTER_SECONDS or more after ``end``,
    in the order taken (the name's time, then the list's own order - the archive's before
    this PC's own - then the name), the ``nth`` one's time.  None while fewer have come:
    the day has not settled, and every read so far counts."""
    late = end + _dt.timedelta(seconds=GIVE_UP_AFTER_SECONDS)
    after: list[tuple[_dt.datetime, int, str]] = []
    for number, path in enumerate(files):
        when = read_named_at(path)
        if when is not None and when >= late:
            after.append((when, number, Path(path).name))
    if len(after) < nth:
        return None
    return sorted(after)[nth - 1][0]


def reads_until(files: Sequence[Path], end: _dt.datetime, settled: _dt.datetime | None, *,
                grace_seconds: float = 0.0) -> list[Path]:
    """Of those reads, in their order, the ones the day is judged by: every one while the
    day has not settled (``settled`` None); else every one with no time in its name and
    every one named no later than ``settled`` and the grace (the day's ``end`` is before
    it).  The grace is what a read of what is worn gets: it follows its read of the bags
    by a second or so (``Holdings.PAIR_SECONDS``)."""
    if settled is None:
        return list(files)
    last = settled + _dt.timedelta(seconds=grace_seconds)
    kept: list[Path] = []
    for path in files:
        when = read_named_at(path)
        if when is None or when <= last:
            kept.append(path)
    return kept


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
                 gear_totals: Mapping[int, Sequence[int]] | None = None,
                 bound_totals: Mapping[int, Sequence[int]] | None = None,
                 gear_where: Sequence[Mapping[int, str]] = ()) -> None:
        self.times: list[_dt.datetime] = list(times)
        self.totals: dict[int, list[int]] = {int(k): list(v) for k, v in (totals or {}).items()}
        #: ...and, of each read's totals, how many were bound to the account or a
        #: character: what says a thing that arrived under a tradable item's id
        #: arrived bound (block 17, section 7).
        self.bound_totals: dict[int, list[int]] = {int(k): list(v) for k, v in (bound_totals or {}).items()}
        #: Gear is read into the account snapshots, not the holdings ones, so it
        #: keeps its own readings and is added in at the moment asked about.
        #: Without it an infusion socketed in a ring is nowhere, and a drop of
        #: one he already wears would look like a drop of one he does not own.
        self.gear_times: list[_dt.datetime] = list(gear_times)
        self.gear_totals: dict[int, list[int]] = {int(k): list(v)
                                                  for k, v in (gear_totals or {}).items()}
        #: For each gear read, where each worn thing sat: the slot of the piece a
        #: socketed thing is in ("Boots"), or "" for a thing worn in its own slot
        #: (block 19, section 2).  Empty for readings made without it.
        self.gear_where: list[dict[int, str]] = [dict(w) for w in gear_where]

    @property
    def reads(self) -> int:
        return len(self.times)

    @classmethod
    def over(cls, archive_dir: str | Path, days: Iterable[str],
             wanted: Iterable[int] | None = None, *, own: str | Path | None = None) -> "Holdings":
        """Every holdings read of those days until the last day settled (``files_over``),
        and the day before the first.

        The day before matters: the first event of a morning is measured
        against the last read of the night, not against nothing.

        ``own`` is this PC's own reads (state/own-reads/<MACHINE>, block 18,
        section 5): read beside the archive's, merged by time - each read is a
        point in time, and nothing wins over anything.
        """
        files, gear_files = cls.files_over(archive_dir, days, own=own)
        if files is None:
            return cls()
        only = {int(i) for i in wanted} if wanted is not None else None
        bound: dict[int, list[int]] = {}
        times, totals = _read(files, only, gear=False, bound_into=bound)
        where: list[dict[int, str]] = []
        gear_times, gear_totals = _read(gear_files, only, gear=True, where_into=where)
        if not gear_times:
            # No read of what is worn in these days at all - they are before the FIRST one on record: a
            # drop in them is judged by that first read (block 34, section 11b; the check of 3ac3cd2,
            # Finding 1: six rows of 10 September read "used: it gave <the other tool>" by no read, where
            # the first gear read, 35 hours later, holds the tool worn - "put into your gear", as they read
            # before block 33 kept a past day to its own reads).
            first = cls.first_gear_read(archive_dir, own=own)
            if first is not None:
                where = []
                gear_times, gear_totals = _read([first], only, gear=True, where_into=where)
        return cls(times, totals, gear_times, gear_totals, bound, where)

    #: How long a look that found no gear read on record stands before it is looked for again.
    NO_GEAR_READ_AGAIN_SECONDS = 600.0

    @classmethod
    def first_gear_read(cls, archive_dir: str | Path, *, own: str | Path | None = None) -> Path | None:
        """The first read of what is worn on record - the earliest account snapshot, of the archive's and
        this PC's own reads, that holds a worn or socketed row - or None while there is none.  Looked for
        once and kept: a read taken later is never the first."""
        import time as _time

        key = (str(archive_dir), str(own or ""))
        held = _FIRST_GEAR_READ.get(key)
        if held is not None and (held[1] is not None or _time.monotonic() - held[0] < cls.NO_GEAR_READ_AGAIN_SECONDS):
            return held[1]
        roots = [Path(archive_dir) / "market" / "account"] + ([Path(own) / "account"] if own is not None else [])
        taken: list[tuple[str, str, Path]] = []
        for root in roots:
            if not root.is_dir():
                continue
            for folder in sorted(p for p in root.iterdir() if p.is_dir()):
                taken += [(folder.name, Path(path).name, Path(path)) for path in whole_files(folder, recurse=False)]
        found = None
        for _day, _name, path in sorted(taken, key=lambda one: (one[0], one[1])):
            if kept_snapshot(path, "gear", lambda one: _one_read(one, True)) is not None:
                found = path
                break
        _FIRST_GEAR_READ[key] = (_time.monotonic(), found)
        return found

    @classmethod
    def files_over(cls, archive_dir: str | Path, days: Iterable[str], *,
                   own: str | Path | None = None) -> tuple[list[Path] | None, list[Path]]:
        """The snapshots ``over`` reads for those days: of what he holds, and of what he
        wears - also what a past day's kept verdicts are checked against (block 32,
        section 2) - up to the last day's settling (``reads_until``): a past day is
        judged by the reads until it has settled and by no later one (block 33, section
        2).  None for the first where the archive holds no read of what he holds."""
        days = list(days)                  # asked for twice below, never a one-shot iterable
        root = Path(archive_dir) / "market" / "holdings"
        if not root.is_dir():
            return None, []
        # The days asked are his own days; the recorder files its reads under
        # the UTC date.  Until block 17 the one folder of the same name was read,
        # which on his clock ends at eight in the evening: every read after it
        # was left out, and a drop of a thing he already held waited for ever
        # through the hours he plays (found proving section 7).
        asked = utc_folders(days)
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
        if own is not None:
            files += cls._files_under(Path(own) / "holdings", asked)
        gear_files = cls._files_under(Path(archive_dir) / "market" / "account", asked)
        if own is not None:
            gear_files += cls._files_under(Path(own) / "account", asked)
        end = _last_day_end(days)
        if end is not None:
            # Both roads merged first: a viewer's own five-minute read can be a settling
            # read.  The reads of what is worn run to the pair's minute after the last
            # counted read of the bags.  Today has no read after its end: the rule is inert.
            settled = settling_read(files, end, nth=READS_BEFORE_GIVING_UP)
            files = reads_until(files, end, settled)
            gear_files = reads_until(gear_files, end, settled, grace_seconds=cls.PAIR_SECONDS)
        return files, gear_files

    @classmethod
    def newest(cls, archive_dir: str | Path, *, own: str | Path | None = None) -> "Holdings":
        """Only the newest read, of every item: what a drop heard a moment ago is
        judged against (block 17, section 6).  A day's reads take seconds to
        read; one snapshot a fraction of that, and it serves every drop until
        the recorder lands the next one.  With ``own``, the newer of the
        archive's newest read and this PC's own (block 18, section 5)."""
        files: list[Path] = []
        gear: list[Path] = []
        for name, into in (("holdings", files), ("account", gear)):
            found = _newest_read(archive_dir, own, name)
            if found is not None:
                into.append(found)
        times, totals = _read(files, None, gear=False)
        where: list[dict[int, str]] = []
        gear_times, gear_totals = _read(gear, None, gear=True, where_into=where)
        return cls(times, totals, gear_times, gear_totals, gear_where=where)

    @staticmethod
    def newest_files(archive_dir: str | Path, *, own: str | Path | None = None) -> tuple[str, ...]:
        """Which snapshots ``newest`` would read: what tells a kept one is still the newest."""
        said = []
        for name in ("holdings", "account"):
            found = _newest_read(archive_dir, own, name)
            if found is not None:
                said.append(str(found))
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
        """The highest the first reads after this moment saw, or None when none has come.

        Bags and worn are added up at the same moment, both read after it.  Until
        block 17 the worn count was the one from BEFORE the moment, on both sides:
        a ring taken off arrived in the bags, was counted there and still counted
        as worn, and the total went up by one - Black Box's old defect of a slot
        change counted as a drop, alive in Compass's own rule (block 17, section
        7, proven on the new record).  A thing worn before the moment now waits
        for a read of what is worn after it; a thing nobody wore needs none.
        """
        index = self._at(at)
        held = self.totals.get(int(item_id), [0] * len(self.times))
        rest = list(zip(self.times[index:], held[index:]))
        if not rest:
            return None
        worn = self._gear_at(item_id, at)
        best: int | None = None
        for when, count in rest:
            gear = self._gear_since(item_id, at, when)
            if gear is None:
                if worn:
                    # Worn before it and no read of what is worn since: the one
                    # in the bags may be the one taken off.
                    continue
                gear = 0
            best = count + gear if best is None else max(best, count + gear)
        return best

    #: A read of what is worn counts with a read of the bags taken this long
    #: before it: the recorder takes the two a second or so apart.
    PAIR_SECONDS = 60

    def _gear_since(self, item_id: int, at: _dt.datetime, until: _dt.datetime) -> int | None:
        """What the last read of what is worn after ``at`` said, taken no later
        than just after ``until``; None when no such read has come."""
        late = until + _dt.timedelta(seconds=self.PAIR_SECONDS)
        found = None
        for number, when in enumerate(self.gear_times):
            if at < when <= late:
                found = number
            elif when > late:
                break
        if found is None:
            return None
        held = self.gear_totals.get(int(item_id))
        return held[found] if held else 0

    def worn_at(self, item_id: int, at: _dt.datetime) -> tuple[int, str, _dt.datetime | None]:
        """The last gear read at or before this moment: how many were worn, where
        the first sat, and when that read was taken (None when none was)."""
        index = 0
        for when in self.gear_times:
            if when <= at:
                index += 1
            else:
                break
        if index == 0:
            return 0, "", None
        held = self.gear_totals.get(int(item_id))
        where = self.gear_where[index - 1].get(int(item_id), "") if index - 1 < len(self.gear_where) else ""
        return (held[index - 1] if held else 0), where, self.gear_times[index - 1]

    def worn_after(self, item_id: int, at: _dt.datetime) -> tuple[int, str, _dt.datetime] | None:
        """The first gear read after this moment, or None while none has come."""
        for number, when in enumerate(self.gear_times):
            if when > at:
                held = self.gear_totals.get(int(item_id))
                where = self.gear_where[number].get(int(item_id), "") if number < len(self.gear_where) else ""
                return (held[number] if held else 0), where, when
        return None

    def reads_after(self, at: _dt.datetime, *, at_least: float = 0.0) -> int:
        """How many reads came after this moment - of them, with ``at_least``,
        only those taken that many seconds after it or more."""
        if not at_least:
            return len(self.times) - self._at(at)
        late = at + _dt.timedelta(seconds=at_least)
        return sum(1 for when in self.times if when >= late)

    def arrived_bound(self, item_id: int, at: _dt.datetime, quantity: int) -> bool:
        """Whether the copies that arrived at this moment arrived bound: the first
        read after it holds at least that many more bound copies than the last
        read before it.  The game gives some bound things under a tradable
        item's id - the fifteen-slot Leather Bags of a level-80 boost, which
        Black Box valued at a troll listing, 5,893g for four (block 17, section
        7) - and only the account's own read says which copies are bound.  No
        read after it yet is not a yes."""
        index = self._at(at)
        if index == 0 or index >= len(self.times) or int(quantity) <= 0:
            return False
        held = self.bound_totals.get(int(item_id))
        if not held:
            return False
        return held[index] - held[index - 1] >= int(quantity)


def _newest_in(root: Path) -> Path | None:
    if not root.is_dir():
        return None
    for folder in sorted((p for p in root.iterdir() if p.is_dir()), reverse=True):
        found = whole_files(folder, recurse=False)
        if found:
            return found[-1]
    return None


def _newest_read(archive_dir: str | Path, own: str | Path | None, name: str) -> Path | None:
    """The newest read of one kind by either road: the day, then the second it was taken."""
    found = [p for p in (_newest_in(Path(archive_dir) / "market" / name),
                         _newest_in(Path(own) / name) if own is not None else None) if p is not None]
    if not found:
        return None
    return max(found, key=lambda p: (p.parent.name, p.name.split("-", 1)[0]))


@dataclass(frozen=True)
class Fill:
    """One fill of his on the trading post, as the ledger's history holds it."""

    item_id: int
    quantity: int
    price: int
    at: _dt.datetime
    key: str
    created: _dt.datetime | None = None


def _key(event: Event) -> tuple[Any, ...]:
    """One row, as the trading post remembers it: every row of Compass's own record
    carries id 0, so the key and the rest say which."""
    return (event.id, event.dedup_key, event.occurred_at, event.entity_kind, event.entity_id, event.quantity)


def _alone(event: Event, siblings: Sequence[Event]) -> bool:
    """A thing that arrived with nothing leaving the bags in its message and no
    source named: the only shape a pickup out of the delivery box has (block 20,
    section 1a - a pickup only ever adds)."""
    if event.entity_kind != "item" or event.entity_id is None or event.quantity <= 0:
        return False
    if event.source_entity_id is not None or event.source_name:
        return False
    return not any(s.quantity < 0 for s in one_message(event, siblings) if not same_row(s, event))


_FILL_HISTORY: dict[tuple[Any, ...], dict[int, list[tuple[_dt.datetime, int]]]] = {}


def _fill_history(roots: Sequence[Path]) -> dict[int, list[tuple[_dt.datetime, int]]]:
    """Every fill of his on record, by item: (when, price each), read once for as
    long as no new read of the ledger lands (his whole ledger is 181 small files)."""
    listing: list[tuple[str, int, float]] = []
    for root in roots:
        if not root.is_dir():
            continue
        for folder in sorted(p for p in root.iterdir() if p.is_dir()):
            files = whole_files(folder, recurse=False)
            newest = max((p.stat().st_mtime for p in files), default=0.0)
            listing.append((str(folder), len(files), newest))
    signature = tuple(listing)
    if signature in _FILL_HISTORY:
        return _FILL_HISTORY[signature]
    found: dict[int, dict[str, tuple[_dt.datetime, int]]] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for folder in sorted(p for p in root.iterdir() if p.is_dir()):
            for path in whole_files(folder, recurse=False):
                try:
                    kept = kept_snapshot(Path(path), "ledger", _ledger_rows)
                    for row in (kept[1] if kept is not None else ()):
                        if row.get("kind") != "history_buy":
                            continue
                        at = parse_time(row.get("purchased")) or parse_time(row.get("created"))
                        if at is None:
                            continue
                        found.setdefault(int(row["item_id"]), {})[str(row.get("id") or at)] = (at, int(row["price"]))
                except (OSError, ValueError, KeyError, TypeError):
                    continue
    history = {item: sorted(fills.values()) for item, fills in found.items()}
    _FILL_HISTORY.clear()
    _FILL_HISTORY[signature] = history
    return history


#: The rows of a transactions snapshot the trading post reads; the rest are left.
_LEDGER_KINDS = ("history_buy", "history_sell", "current_sell", "current_buy", "area", "delivery", "delivery_coins")


def _ledger_rows(path: Path) -> tuple[Any, int]:
    """One read of the ledger as its moment (None when it names none) and the rows the
    trading post reads: kept by name and write time (block 29, section 3e)."""
    try:
        header, rows, _ = iter_snapshot(path)
        kept = [row for row in rows if isinstance(row, dict) and row.get("kind") in _LEDGER_KINDS]
    except (OSError, ValueError):
        return None, 1
    return (parse_time(header.get("started_at")), kept), len(kept) + 1


def _gross_net(gross: int) -> int:
    """What a sale leaves in the delivery box: the gross less the 10% exchange fee,
    rounded up in the game's favour (the 5% listing fee was paid at listing)."""
    return gross + (-gross // 10)


def _each(fills: Sequence[Fill]) -> str:
    from .graph.model import format_gold

    prices = sorted({f.price for f in fills})
    if len(prices) == 1:
        return format_gold(prices[0])
    return f"{format_gold(prices[0])} to {format_gold(prices[-1])}"


class TradingPost:
    """What the ledger says of the trading post around a day (block 19, section 5):
    his fills, his sales, his listings, what the delivery box held at each read,
    and when the ledger was last asked.  Read from the transactions snapshots of
    the archive and, on the PC that plays, of this window's own reads."""

    def __init__(self, buys: Iterable[Fill] = (), sells: Iterable[Fill] = (), listings: Iterable[Fill] = (),
                 deliveries: Iterable[tuple[_dt.datetime, Mapping[int, int], int]] = (),
                 asked_at: _dt.datetime | None = None, *,
                 orders: Iterable[tuple[_dt.datetime, Mapping[int, int]]] = (),
                 history: Mapping[int, Sequence[tuple[_dt.datetime, int]]] | None = None,
                 prices: Mapping[int, Any] | None = None,
                 heard: Iterable[Event] = ()) -> None:
        self.buys = sorted(buys, key=lambda f: f.at)
        self.sells = sorted(sells, key=lambda f: f.at)
        self.listings = list(listings)
        self.deliveries = sorted(deliveries, key=lambda d: d[0])
        self.asked_at = asked_at
        #: His open buy orders at each read that asked for them: item -> price
        #: (the snapshots' "current_buy" rows; block 20, section 1b).
        self.orders = sorted(orders, key=lambda o: o[0])
        #: Every fill of his on record, by item, oldest first: (when, price each).
        self.history = {int(k): sorted(v) for k, v in (history or {}).items()}
        #: The last prices read: item -> an object with buy_price and sell_price.
        self.prices = prices or {}
        #: The rows heard on this PC today beyond the ones being judged: the coin
        #: a purchase paid, heard a minute before the thing it bought.
        self.heard = list(heard)
        #: The fills already folded into a row of the day, never matched again
        #: (block 20, section 1d), and what each thing alone in its message was
        #: found to be.
        self.taken: set[str] = set()
        self.matched: dict[tuple[Any, ...], tuple[str, Any]] = {}
        self.coin_matched: set[tuple[Any, ...]] = set()
        self.settled: set[tuple[Any, ...]] = set()
        #: His buy orders as placed: (when, what the order took from the wallet).
        self.orders_placed: list[tuple[_dt.datetime, int]] = []
        #: The coin-only payments seen so far, oldest first - (when, paid, the message's
        #: rows) - and the rows already looked at for one; and, for a thing matched to
        #: one, which payment's rows (block 29, section 2): a day settled drop by drop
        #: keeps them as it goes instead of gathering every row heard today again.
        self._spends: list[tuple[_dt.datetime, int, list[Event]]] = []
        self._spend_keys: set[tuple[Any, ...]] = set()
        self.coin_of: dict[tuple[Any, ...], tuple[tuple[Any, ...], ...]] = {}

    @classmethod
    def over(cls, archive_dir: str | Path, days: Iterable[str], *, own: str | Path | None = None,
             asked_at: _dt.datetime | None = None, prices: Mapping[int, Any] | None = None,
             heard: Iterable[Event] = ()) -> "TradingPost":
        roots = cls.roots_of(archive_dir, own=own)
        buys: dict[str, Fill] = {}
        sells: dict[str, Fill] = {}
        listings: dict[str, Fill] = {}
        deliveries = []
        orders = []
        orders_placed: set[tuple[_dt.datetime, int]] = set()
        newest = asked_at
        for path in cls.files_over(archive_dir, days, own=own):
            found = kept_snapshot(Path(path), "ledger", _ledger_rows)
            if found is None:
                continue
            when, rows = found
            held: dict[int, int] = {}
            open_orders: dict[int, int] = {}
            asked_orders = False
            coins = None
            for row in rows:
                kind = row.get("kind")
                try:
                    if kind in ("history_buy", "history_sell", "current_sell"):
                        created = parse_time(row.get("created"))
                        at = parse_time(row.get("purchased")) or created
                        if at is None:
                            continue
                        fill = Fill(int(row["item_id"]), int(row["quantity"]), int(row["price"]), at,
                                    str(row.get("id") or ""), created)
                        into = buys if kind == "history_buy" else sells if kind == "history_sell" else listings
                        into[fill.key or f"{kind}:{len(into)}"] = fill
                        if kind == "history_sell":
                            listings.setdefault(f"listed:{fill.key}", fill)
                    elif kind == "current_buy":
                        open_orders[int(row["item_id"])] = int(row["price"])
                        placed = parse_time(row.get("created"))
                        if placed is not None:
                            orders_placed.add((placed, int(row["price"]) * int(row.get("quantity") or 0)))
                    elif kind == "area" and row.get("area") == "current_buy" and row.get("observed"):
                        asked_orders = True
                    elif kind == "delivery":
                        held[int(row["item_id"])] = held.get(int(row["item_id"]), 0) + int(row.get("quantity") or 0)
                    elif kind == "delivery_coins":
                        coins = int(row.get("coins") or 0)
                except (KeyError, TypeError, ValueError):
                    continue
            if when is not None:
                if coins is not None or held:
                    deliveries.append((when, held, int(coins or 0)))
                if asked_orders or open_orders:
                    orders.append((when, open_orders))
                newest = when if newest is None or when > newest else newest
        post = cls(buys.values(), sells.values(), listings.values(), deliveries, newest,
                   orders=orders, history=_fill_history(roots), prices=prices, heard=heard)
        post.orders_placed = sorted(orders_placed)
        return post

    @staticmethod
    def roots_of(archive_dir: str | Path, *, own: str | Path | None = None) -> list[Path]:
        """Where the reads of the ledger are: the archive's, and this PC's own."""
        roots = [Path(archive_dir) / "market" / "transactions"]
        if own is not None:
            roots.append(Path(own) / "transactions")
        return roots

    @classmethod
    def files_over(cls, archive_dir: str | Path, days: Iterable[str], *,
                   own: str | Path | None = None) -> list[Path]:
        """The reads of the ledger ``over`` takes for those days - their UTC dates and the
        one before - in the order it takes them (block 32, section 2: also what a past
        day's kept verdicts are checked against), up to the last day's settling: the
        first read five minutes or more after its end, and no later one (block 33,
        section 2).  One read is enough here where the bags need two: each transactions
        read holds the fills new since the read before (``transactions.py``; the known ids
        in transactions-known.json), so the first read after a fill is at or before that
        settling read, and the reads up to it hold every fill purchased up to the end."""
        days = list(days)                  # asked for twice below, never a one-shot iterable
        asked = utc_folders(days)
        if asked:
            first = _dt.date.fromisoformat(asked[0]) - _dt.timedelta(days=1)
            asked = [first.isoformat(), *asked]
        found = [Path(path) for root in cls.roots_of(archive_dir, own=own) for day in asked
                 for path in whole_files(root / day, recurse=False)]
        end = _last_day_end(days)
        if end is not None:
            found = reads_until(found, end, settling_read(found, end, nth=1))
        return found

    def asked_after(self, at: _dt.datetime) -> bool:
        """Whether the ledger was read after this moment: until then a thing that
        arrived may be a pickup nobody has told Compass of yet."""
        return self.asked_at is not None and self.asked_at > at

    def _delivery_before(self, at: _dt.datetime) -> tuple[_dt.datetime, Mapping[int, int], int] | None:
        found = None
        for one in self.deliveries:
            if one[0] <= at:
                found = one
        return found

    def pickup(self, item_id: int, quantity: int, at: _dt.datetime) -> list[Fill] | None:
        """The fills a +N of this item picked up out of the delivery box: those of
        the 30 minutes before it when they add up to N, or - when the last read of
        the delivery box held N or more of it - the newest fills that do."""
        # A thing is bought before it is picked up: the fills at or before the pickup,
        # a few seconds' leeway between the ledger's clock and the feed's.  A minute
        # after it took the next pickup's fills too: three pickups of Unstable Rift
        # Motivation 8 and 17 seconds apart on 16 September each summed all three.
        mine = [f for f in self.buys if f.item_id == int(item_id) and f.at <= at + PICKUP_SKEW
                and f.key not in self.taken]
        recent = [f for f in mine if f.at >= at - PICKUP_LOOKS_BACK]
        if recent and sum(f.quantity for f in recent) == quantity:
            return recent
        box = self._delivery_before(at)
        if box is not None and box[1].get(int(item_id), 0) >= quantity:
            taken: list[Fill] = []
            for fill in reversed(mine):
                taken.append(fill)
                total = sum(f.quantity for f in taken)
                if total == quantity:
                    return list(reversed(taken))
                if total > quantity:
                    break
        return None

    def _placed(self, coin: int, at: _dt.datetime) -> bool:
        """Whether a coin-only payment is a buy order being placed: an order of his
        created within a minute of it that took exactly that much."""
        return any(abs(when - at) <= FILL_NEAR and taken == coin for when, taken in self.orders_placed)

    def _orders_before(self, at: _dt.datetime) -> Mapping[int, int]:
        """His open buy orders at the newest read before this moment that asked."""
        found: Mapping[int, int] = {}
        for when, held in self.orders:
            if when <= at:
                found = held
        return found

    def known_prices(self, item_id: int, at: _dt.datetime) -> list[int]:
        """Every price Compass knows of the thing at this moment: his open order's,
        his newest fill's, and the best sell and buy of the last prices read.  An
        instant buy pays the lowest listing and a filled order its own price, so a
        purchase is about one of them (block 20, section 1b - measured on his
        twelve pickups of 24 September: the best sell price within 2.2 % of every
        one, his fills of 14 September 15 to 35 % off eight of them)."""
        found: list[int] = []
        order = self._orders_before(at).get(int(item_id))
        if order:
            found.append(int(order))
        fills = [price for when, price in self.history.get(int(item_id), ()) if when <= at]
        if fills:
            found.append(int(fills[-1]))
        price = self.prices.get(int(item_id))
        for name in ("sell_price", "buy_price"):
            value = getattr(price, name, None) if price is not None else None
            if value:
                found.append(int(value))
        return found

    def settle(self, events: Sequence[Event], seconds: Mapping[str, Sequence[Event]] | None = None) -> None:
        """What each thing alone in its message is - a +N with nothing leaving the
        bags in its message and no source named - decided in the order they landed
        (block 20, section 1): the fills of the ledger when they explain it (block
        19's pickup; a fill once folded is never folded again), else what Compass
        can tell at that moment without waiting - a coin-only message of about its
        price in the minute before it, his open buy order for it, or it lying in the
        delivery box at the newest read before it.  Anything else is judged as a drop
        at once; a later read of the ledger settles it when it was a purchase.

        ``seconds``: the day's rows by second, kept by the caller (block 29, section 2):
        a day judged drop by drop settles each landing against it and the payments
        seen so far, never gathering every row heard today again.  Without it the rows
        given and ``heard`` are the day, as before."""
        rows = [e for e in events if _key(e) not in self.settled]
        if not rows:
            return
        if seconds is None:
            looked = [*rows, *self.heard]
            by_second: dict[str, list[Event]] = {}
            for event in looked:
                by_second.setdefault(event.occurred_at, []).append(event)
            seconds = by_second
        else:
            looked = rows
        self._note_spends(looked, seconds)
        alone = sorted((e for e in rows if _alone(e, seconds.get(e.occurred_at, [e]))),
                       key=lambda e: (e.occurred_at, e.dedup_key))
        for event in alone:
            at = event.at()
            if at is None:
                continue
            item, quantity = int(event.entity_id or 0), int(event.quantity)
            fills = self.pickup(item, quantity, at)
            if fills:
                self.taken.update(f.key for f in fills)
                self.matched[_key(event)] = ("fills", fills)
                continue
            # The prices it may have been bought at, looked up only where a payment or the
            # delivery box could use them: a past day's kept verdicts are checked against
            # each market price its judging looked at (block 32, section 2).
            prices: list[int] | None = None
            best = None
            for number in self._spends_near(at):
                when, paid, message = self._spends[number]
                if self._spent(number):
                    continue
                if prices is None:
                    prices = self.known_prices(item, at)
                off = min((abs(paid - quantity * p) / (quantity * p) for p in prices if p), default=None)
                if off is not None and off <= SPEND_NEAR and (best is None or off < best[0]):
                    best = (off, number)
            if best is not None:
                when, paid, message = self._spends[best[1]]
                keys = tuple(_key(s) for s in message)
                self.coin_matched.update(keys)
                self.coin_of[_key(event)] = keys
                self.matched[_key(event)] = ("coin", paid)
                continue
            order = self._orders_before(at).get(item)
            if order:
                self.matched[_key(event)] = ("order", int(order))
                continue
            box = self._delivery_before(at)
            if box is not None and box[1].get(item, 0) >= quantity:
                if prices is None:
                    prices = self.known_prices(item, at)
                if prices:
                    self.matched[_key(event)] = ("box", prices[0])
        self.settled.update(_key(e) for e in rows)

    def _note_spends(self, rows: Iterable[Event], by_second: Mapping[str, Sequence[Event]]) -> None:
        """The coin-only payments among these rows, of 10 silver or more, kept in the
        order of their time: what a thing alone in its message may have been bought with."""
        import bisect

        for event in rows:
            if not (event.is_coin and event.quantity < 0) or _key(event) in self._spend_keys:
                continue
            message = one_message(event, by_second.get(event.occurred_at, [event]))
            if any(not (s.is_coin and s.quantity < 0) for s in message):
                continue
            at = event.at()
            if at is None:
                continue
            self._spend_keys.update(_key(s) for s in message)
            paid = -sum(s.quantity for s in message)
            if paid >= SPEND_AT_LEAST:
                place = bisect.bisect_right([when for when, _, _ in self._spends], at)
                self._spends.insert(place, (at, paid, list(message)))

    def _spends_near(self, at: _dt.datetime) -> list[int]:
        """The payments in the minute before this moment, the newest first - the order
        a whole day's rows (newest first) have always offered them in."""
        import bisect

        times = [when for when, _, _ in self._spends]
        low, high = bisect.bisect_left(times, at - SPEND_BEFORE), bisect.bisect_right(times, at)
        return list(range(high - 1, low - 1, -1))

    def _spent(self, number: int) -> bool:
        """A coin message already matched pays for nothing else: to a thing alone, to
        the fills it paid for (the ledger's own match), or to a buy order placed that
        second (the coin goes when the order is made)."""
        when, paid, message = self._spends[number]
        return (any(_key(s) in self.coin_matched for s in message) or bool(self.paid_by(paid, when))
                or self._placed(paid, when))

    def rekey(self, pairs: Iterable[tuple[Event, Event]]) -> None:
        """Rows whose identity changed - the two hearings of one message folded into one
        drop, whose key is the first hearing's (block 29, section 3) - carried over under
        their new keys, with everything already decided of them."""
        pairs = [(old, new) for old, new in pairs if _key(old) != _key(new)]
        if not pairs:
            return
        moved = {_key(old): _key(new) for old, new in pairs}
        for held in (self.settled, self.coin_matched, self._spend_keys):
            for was, now in moved.items():
                if was in held:
                    held.discard(was)
                    held.add(now)
        for kept in (self.matched, self.coin_of):
            for was, now in moved.items():
                if was in kept:
                    kept[now] = kept.pop(was)
        for key, coins in list(self.coin_of.items()):
            if any(coin in moved for coin in coins):
                self.coin_of[key] = tuple(moved.get(coin, coin) for coin in coins)
        swap = {_key(old): new for old, new in pairs}
        for n, (when, paid, message) in enumerate(self._spends):
            if any(_key(s) in swap for s in message):
                self._spends[n] = (when, paid, [swap.get(_key(s), s) for s in message])

    def forget(self, events: Iterable[Event]) -> None:
        """These rows settled again from nothing (block 29, section 3): what each was
        matched to is let go - its fills, its payment - and they are unsettled."""
        for event in events:
            key = _key(event)
            self.settled.discard(key)
            found = self.matched.pop(key, None)
            if found is not None and found[0] == "fills":
                self.taken.difference_update(f.key for f in found[1])
            for coin in self.coin_of.pop(key, ()):
                self.coin_matched.discard(coin)

    def carry(self, before: "TradingPost") -> None:
        """Everything an older reading of the ledger decided, carried over - what each
        row was matched to, the fills taken, the payments seen: a new read then lets go
        of (``forget``) and settles again only the rows it can change (block 29, 3)."""
        self.settled = set(before.settled)
        self.matched = dict(before.matched)
        self.taken = set(before.taken)
        self.coin_matched = set(before.coin_matched)
        self.coin_of = dict(before.coin_of)
        self._spends = list(before._spends)
        self._spend_keys = set(before._spend_keys)

    def facts_since(self, before: "TradingPost") -> tuple[_dt.datetime | None, list[tuple[_dt.datetime, _dt.datetime]]]:
        """What a fact of this reading of the ledger that the one before did not hold can reach
        (block 29, section 3), each by the reach the rules give it: a fill from a minute before
        it on (a pickup, the coin that paid it), a sale from itself on (the coin collected), a
        read of the delivery box or of his orders from itself on, an order placed from a minute
        before it on, a fill of the history from itself on (the prices known) - every row from
        the earliest of them is settled again; a listing reaches only the minute and a half
        either side of its making (a thing that left the bags then), and a row there is only
        judged again.  (None, []) when the two hold the same facts."""
        opens: list[_dt.datetime] = []
        windows: list[tuple[_dt.datetime, _dt.datetime]] = []

        def fills(of: "TradingPost", name: str) -> set:
            return {(f.key, f.item_id, f.quantity, f.price, f.at, f.created) for f in getattr(of, name)}

        for key, item, quantity, price, at, created in fills(self, "buys") - fills(before, "buys"):
            opens.append(at - max(FILL_NEAR, PICKUP_SKEW))
        for key, item, quantity, price, at, created in fills(self, "sells") - fills(before, "sells"):
            opens.append(at)
        for key, item, quantity, price, at, created in fills(self, "listings") - fills(before, "listings"):
            made = created if created is not None else at
            windows.append((made - LISTING_NEAR, made + LISTING_NEAR))
        had = {(w, tuple(sorted(h.items())), c) for w, h, c in before.deliveries}
        opens += [w for w, h, c in self.deliveries if (w, tuple(sorted(h.items())), c) not in had]
        had_orders = {(w, tuple(sorted(h.items()))) for w, h in before.orders}
        opens += [w for w, h in self.orders if (w, tuple(sorted(h.items()))) not in had_orders]
        opens += [when - FILL_NEAR for when, taken in set(self.orders_placed) - set(before.orders_placed)]
        for item, fills_of in self.history.items():
            old = set(before.history.get(item, ()))
            opens += [when for when, price in fills_of if (when, price) not in old]
        return (min(opens) if opens else None), windows

    def paid_by(self, coin: int, at: _dt.datetime) -> list[Fill] | None:
        """The fills a coin-only payment of this many copper paid for: the fills of
        one second, within a minute of it, whose price times quantity add up to it."""
        seconds: dict[_dt.datetime, list[Fill]] = {}
        for fill in self.buys:
            if abs(fill.at - at) <= FILL_NEAR:
                seconds.setdefault(fill.at, []).append(fill)
        for fills in sorted(seconds.values(), key=lambda fs: abs(fs[0].at - at)):
            if sum(f.price * f.quantity for f in fills) == coin:
                return fills
        return None

    def collected(self, coin: int, at: _dt.datetime) -> list[Fill] | None:
        """The sales a coin-only arrival of this many copper collected out of the
        delivery box: the newest sales before it whose takings add up to it."""
        taken: list[Fill] = []
        for fill in reversed([f for f in self.sells if f.at <= at]):
            taken.append(fill)
            total = sum(_gross_net(f.price * f.quantity) for f in taken)
            if total == coin:
                return list(reversed(taken))
            if total > coin:
                return None
        return None

    def listed(self, item_id: int, quantity: int, at: _dt.datetime) -> Fill | None:
        """The listing a -N of this item went to: one of the same item and quantity
        created within a minute and a half of it."""
        for fill in self.listings:
            if fill.item_id == int(item_id) and fill.quantity == quantity and fill.created is not None \
                    and abs(fill.created - at) <= LISTING_NEAR:
                return fill
        return None


def trading_post_verdict(event: Event, siblings: Sequence[Event], trading_post: "TradingPost | None") -> Verdict | None:
    """What the trading post makes of this row, or None when it has nothing to say."""
    if trading_post is None:
        return None
    at = event.at()
    if at is None:
        return None
    from .graph.model import format_gold

    # What each thing alone in its message is, decided once for the rows judged
    # together (block 20, section 1): a row judged by itself settles with its own.
    trading_post.settle(siblings if any(same_row(s, event) for s in siblings) else [*siblings, event])
    items_in_message = [s for s in one_message(event, siblings) if s.entity_kind == "item"]
    if event.is_coin and event.quantity < 0 and not items_in_message:
        fills = trading_post.paid_by(-event.quantity, at)
        if fills:
            return Verdict(KIND_FOLDED, says="", confirmed=False, folds=tuple(f.key for f in fills))
        if _key(event) in trading_post.coin_matched:
            # The coin a purchase paid, heard before the thing it bought.
            return Verdict(KIND_FOLDED, says="", confirmed=False)
        return None
    if event.is_coin and event.quantity > 0 and not items_in_message:
        sales = trading_post.collected(event.quantity, at)
        if sales:
            return Verdict(KIND_SALE, says=SOLD_ON_TP.format(quantity=sum(f.quantity for f in sales), each=_each(sales),
                                                             net=format_gold(event.quantity)),
                           worth=event.quantity, folds=tuple(f.key for f in sales))
        return None
    if event.entity_kind != "item" or event.entity_id is None:
        return None
    if event.quantity > 0:
        # Only a thing alone in its message is ever a pickup: an opening, a salvage,
        # a forge and a craft all take something out of the bags (block 20, 1a).
        found = trading_post.matched.get(_key(event))
        if found is None:
            return None
        how, what = found
        if how == "fills":
            paid = sum(f.price * f.quantity for f in what)
            return Verdict(KIND_PURCHASE, says=BOUGHT_ON_TP.format(quantity=event.quantity, each=_each(what),
                                                                   paid=format_gold(paid)),
                           confirmed=False, worth=paid, folds=tuple(f.key for f in what))
        # The fills are not on record yet: the coin it paid, or his order's price
        # (the delivery box's thing: the first price Compass knows of it).
        paid = int(what) if how == "coin" else int(what) * event.quantity
        each = paid // max(1, event.quantity)
        return Verdict(KIND_PURCHASE, says=ON_TP_UNSETTLED.format(quantity=event.quantity, each=format_gold(each),
                                                                  paid=format_gold(paid)),
                       confirmed=False, worth=paid)
    listing = trading_post.listed(int(event.entity_id), -event.quantity, at)
    if listing is not None:
        return Verdict(KIND_USED, says=LISTED_ON_TP)
    return None


#: The account's snapshots a day is judged by, read once and kept by name and write
#: time (block 29, section 3e): a whole day judged again re-read every read of the day,
#: 143 holdings files and 190 of the account for his 26 September (10 s of every build,
#: 77 % of it under his festival hour), and a new read landing re-read all of them for
#: the one new file.  At most SNAPSHOTS_KEPT things are kept, the least lately used let
#: go first: about two of his days of reads, some 75 MB (a day - 216 holdings and 288
#: account files over its two UTC dates - is 586,283 things, 37 MB, measured 27 September).
SNAPSHOTS_KEPT = 1_200_000
_SNAPSHOTS: "dict[tuple[Any, ...], tuple[int, Any]]" = {}
_SNAPSHOTS_HELD = [0]
#: How many snapshot files were read from the disk (not taken from the kept ones): for the
#: tests and the truths.
SNAPSHOTS_READ = [0]
_SNAPSHOT_LOCK = __import__("threading").Lock()
#: The first gear read on record, by archive (``Holdings.first_gear_read``): (when looked, the file or None).
_FIRST_GEAR_READ: dict[tuple[str, str], tuple[float, Path | None]] = {}


def kept_snapshot(path: Path, kind: str, read: Any) -> Any:
    """``read(path)`` -> (value, how many things it holds), kept by the file's name, write
    time and size: a file that did not move is never read again."""
    try:
        stat = path.stat()
    except OSError:
        return read(path)[0]
    key = (str(path), stat.st_mtime_ns, stat.st_size, kind)
    with _SNAPSHOT_LOCK:
        found = _SNAPSHOTS.pop(key, None)
        if found is not None:
            _SNAPSHOTS[key] = found                  # the newest used, last
            return found[1]
    value, size = read(path)
    with _SNAPSHOT_LOCK:
        SNAPSHOTS_READ[0] += 1
        if key not in _SNAPSHOTS:
            _SNAPSHOTS[key] = (int(size), value)
            _SNAPSHOTS_HELD[0] += int(size)
        while _SNAPSHOTS_HELD[0] > SNAPSHOTS_KEPT and len(_SNAPSHOTS) > 1:
            oldest = next(iter(_SNAPSHOTS))
            _SNAPSHOTS_HELD[0] -= _SNAPSHOTS.pop(oldest)[0]
    return value


def _one_read(path: Path, gear: bool) -> tuple[Any, int]:
    """One holdings (or, with ``gear``, account) snapshot as its moment and its totals by
    item - what it held, how many of it were bound, where a worn thing sat - or None for
    a file with no moment, or an account read that never asked about gear."""
    try:
        header, rows, _ = iter_snapshot(path)
        when = parse_time(header.get("started_at"))
        if when is None:
            return None, 1
        here: dict[int, int] = {}
        tied: dict[int, int] = {}
        sat: dict[int, str] = {}
        seen_any = False
        for row in rows:
            if gear:
                if row.get("kind") not in ("equipped", "socketed"):
                    continue
                seen_any = True
                # An infusion or an enrichment in an armory piece is a thing of its own
                # that the armory read never counts (block 21, section 1): until now it
                # was nowhere, and the Gray infusion of 18 September 19:26:15 taken out
                # of Roba Vieja's ring read "dropped".  The piece, and a legendary rune
                # or sigil in it, stay the armory's.
                if str(row.get("location") or "") in ("LegendaryArmory", "EquippedFromLegendaryArmory") and not (
                        row.get("kind") == "socketed" and row.get("what") == "infusion"):
                    continue
            try:
                item_id, count = int(row["item_id"]), int(row.get("count") or 0)
            except (KeyError, TypeError, ValueError):
                continue
            here[item_id] = here.get(item_id, 0) + count
            if row.get("binding"):
                tied[item_id] = tied.get(item_id, 0) + count
            if gear:
                # A socketed thing sits in the piece of that slot; a piece worn in
                # its own slot sits in nothing but the slot (block 19, section 2).
                # Two kinds of piece holding it: the read names none, never the first
                # it met (block 21, section 1).
                said = str(row.get("slot") or "") if row.get("kind") == "socketed" else ""
                if item_id not in sat:
                    sat[item_id] = said
                elif piece_words(sat[item_id]) != piece_words(said):
                    sat[item_id] = ""
    except (OSError, ValueError):
        return None, 1
    if gear and not seen_any:
        return None, 1                  # a snapshot that never asked about gear
    return (when, here, tied, sat), len(here) + len(tied) + len(sat) + 1


def _read(files: Sequence[Path], only: set[int] | None,
          *, gear: bool, bound_into: dict[int, list[int]] | None = None,
          where_into: list[dict[int, str]] | None = None,
          ) -> tuple[list[_dt.datetime], dict[int, list[int]]]:
    """Every snapshot in turn, as one timeline of totals by item.

    ``gear`` reads the account snapshots' worn and socketed rows instead of the
    holdings' own; a piece the Legendary Armory backs is left out, because it is
    one item account-wide and the armory read has already counted it - but not the
    infusions in it, which the armory never counts (block 21).
    ``bound_into``, when given, is filled with the same timeline of the copies
    each read says are bound to the account or a character (block 17).
    Each file is read once and kept (``kept_snapshot``, block 29, section 3e).
    """
    times: list[_dt.datetime] = []
    totals: dict[int, list[int]] = {}
    bound = bound_into if bound_into is not None else {}
    # Each read is a point in time: whichever road it came by (the archive's, or
    # this PC's own since block 18), the timeline is in the order they were taken.
    taken: list[tuple[_dt.datetime, int, dict[int, int], dict[int, int], dict[int, str]]] = []
    for number, path in enumerate(files):
        found = kept_snapshot(Path(path), "gear" if gear else "holdings", lambda one: _one_read(one, gear))
        if found is None:
            continue
        when, here, tied, sat = found
        if only is not None:
            here = {k: v for k, v in here.items() if k in only}
            tied = {k: v for k, v in tied.items() if k in only}
            sat = {k: v for k, v in sat.items() if k in only}
        taken.append((when, number, here, tied, sat))
    taken.sort(key=lambda one: (one[0], one[1]))
    for when, _, here, tied, sat in taken:
        index = len(times)
        times.append(when)
        if where_into is not None:
            where_into.append(sat)
        for into, counted in ((totals, here), (bound, tied)):
            for item_id, count in counted.items():
                held = into.setdefault(item_id, [])
                held.extend([0] * (index - len(held)))
                held.append(count)
    for into in (totals, bound):
        for held in into.values():
            held.extend([0] * (len(times) - len(held)))
    return times, totals


# ------------------------------------------------ what made a thing that arrived --

class Makers:
    """The two recipe lists Compass holds (block 20, section 2): the crafting
    recipes of the API (reference/api-recipes/recipes.jsonl: output_item_id,
    output_item_count, ingredients of type Item with id and count, disciplines) and
    the Mystic Forge recipes of the add-on database (reference/mysticcrafting/
    mysticcrafting-data.db: Recipe.Id, Name, IsMysticForgeRecipe = 1; Ingredient.
    RecipeId, ItemId, Quantity).  A message matches one when what left is k times
    its ingredients - and, for a craft, what arrived k times its output.

    Beside them, what the reference says sits in an infusion socket (block 21,
    section 1): the upgrade components flagged Infusion or Enrichment, the two
    halves of a slot swap; and the wallet's keys (block 22, section 1), the
    currencies the game describes as opening a chest."""

    def __init__(self, crafting: Mapping[int, Sequence[tuple[str, int, Mapping[int, int]]]] | None = None,
                 forge: Mapping[frozenset, Sequence[tuple[str, Mapping[int, int]]]] | None = None,
                 slotted: Iterable[int] = (), keys: Iterable[int] = ()) -> None:
        self.crafting = crafting or {}
        self.forge = forge or {}
        self.slotted = frozenset(int(i) for i in slotted)
        #: The wallet currencies that open a chest in the world (block 22, section 1).
        self.keys = frozenset(int(i) for i in keys)

    def slots_in(self, item_id: int | None) -> bool:
        """Whether this thing sits in a gear slot's infusion socket."""
        return item_id is not None and int(item_id) in self.slotted

    @classmethod
    def from_graph(cls, graph: Any, reference_dir: str | Path | None = None) -> "Makers":
        crafting: dict[int, list[tuple[str, int, dict[int, int]]]] = {}
        by_output = getattr(getattr(graph, "reference", None), "recipes_by_output", None) or {}
        for output, recipes in by_output.items():
            for recipe in recipes:
                wanted: dict[int, int] = {}
                for ingredient in recipe.ingredients:
                    if ingredient.kind == "Item":
                        wanted[int(ingredient.id)] = wanted.get(int(ingredient.id), 0) + int(ingredient.count)
                if wanted:
                    crafting.setdefault(int(output), []).append(
                        (f"recipe {recipe.id} ({', '.join(recipe.disciplines) or 'no discipline'})",
                         int(recipe.output_count or 1), wanted))
        forge: dict[frozenset, list[tuple[str, dict[int, int]]]] = {}
        db = Path(reference_dir) / "mysticcrafting" / "mysticcrafting-data.db" if reference_dir else None
        if db is not None and db.is_file():
            from .sources.mysticcrafting import open_readonly

            conn = open_readonly(db)
            try:
                rows = conn.execute("SELECT r.Id, r.Name, i.ItemId, i.Quantity FROM Recipe r "
                                    "JOIN Ingredient i ON i.RecipeId = r.Id WHERE r.IsMysticForgeRecipe = 1").fetchall()
            finally:
                conn.close()
            by_recipe: dict[int, tuple[str, dict[int, int]]] = {}
            for recipe_id, name, item_id, quantity in rows:
                held = by_recipe.setdefault(int(recipe_id), (str(name or ""), {}))[1]
                held[int(item_id or 0)] = held.get(int(item_id or 0), 0) + int(quantity or 0)
            for recipe_id, (name, wanted) in by_recipe.items():
                if wanted and 0 not in wanted:
                    forge.setdefault(frozenset(wanted), []).append((f"{name} (forge recipe {recipe_id})", wanted))
        items = getattr(getattr(graph, "reference", None), "items", None) or {}
        slotted = [item_id for item_id, item in items.items() if getattr(item, "type", "") == SLOTTED_TYPE
                   and getattr(item, "infusion_flags", frozenset()) & SLOTTED_FLAGS]
        return cls(crafting, forge, slotted, keys=key_currencies(reference_dir))

    @staticmethod
    def _times(left: Mapping[int, int], wanted: Mapping[int, int]) -> int | None:
        """k when what left is k times the recipe's ingredients, else None."""
        if set(left) != set(wanted):
            return None
        k = None
        for item_id, count in wanted.items():
            if count <= 0 or left[item_id] % count:
                return None
            times = left[item_id] // count
            if k is None:
                k = times
            elif times != k:
                return None
        return k or None

    def crafted(self, output: int, quantity: int, left: Mapping[int, int]) -> str | None:
        for name, count, wanted in self.crafting.get(int(output), ()):
            k = self._times(left, wanted)
            if k and quantity == k * count:
                return name
        return None

    def forged(self, left: Mapping[int, int]) -> str | None:
        for name, wanted in self.forge.get(frozenset(left), ()):
            if self._times(left, wanted):
                return name
        return None


@dataclass(frozen=True)
class Made:
    """How the things of one message that arrived were got, read from what left in
    the same message (block 20, section 2)."""

    how: str                                  # slotted | opened | salvaged | crafted | forged | made
    arrivals: tuple[Event, ...]
    left: tuple[Event, ...]
    container: Event | None = None
    kits: tuple[Event, ...] = ()
    salvaged: tuple[Event, ...] = ()
    recipe: str = ""


def _names(rows: Sequence[Event]) -> list[str]:
    """Each thing's name once, in the message's order."""
    names: list[str] = []
    seen: set[int] = set()
    for row in rows:
        if row.entity_id is not None and int(row.entity_id) not in seen:
            seen.add(int(row.entity_id))
            names.append(row.name or f"item {row.entity_id}")
    return names


def _a_salvage_fee(message: Sequence[Event], gear: Sequence[Event]) -> int:
    """The coin a salvage-o-matic took for the gear of this message, or 0."""
    paid = -sum(s.quantity for s in message if s.is_coin and s.quantity < 0)
    pieces = -sum(g.quantity for g in gear)
    return paid if paid > 0 and pieces > 0 and any(paid == pieces * fee for fee in SALVAGE_FEES) else 0


def made_by(event: Event, siblings: Sequence[Event], item_types: Mapping[int, str] | None,
            makers: "Makers | None") -> Made | None:
    """What the message of this row was, when things both arrived and left in it, in
    this order (block 20, section 2): SLOTTED (block 21: one infusion in, the one it
    replaced out, the feed naming the one that went in as the source), OPENED (a
    container left, or the feed names a source), SALVAGED (a salvage kit left, or gear
    left with a salvage-o-matic's fee), CRAFTED (a crafting recipe, k times), FORGED (a
    Mystic Forge recipe, k times, whatever came out), MADE (one thing arrived, two or
    more left, no recipe on either list).  None for anything else: it reads as it
    always has."""
    message = one_message(event, siblings)
    up = [s for s in message if s.entity_kind == "item" and s.quantity > 0 and s.entity_id is not None]
    down = [s for s in message if s.entity_kind == "item" and s.quantity < 0 and s.entity_id is not None]
    if not up or not down:
        return None

    def kind_of(row: Event) -> str:
        return str((item_types or {}).get(int(row.entity_id or 0), ""))

    # Before "opened": this message names a source too (block 21, section 1).
    if (makers is not None and len(up) == 1 and len(down) == 1 and up[0].quantity == 1 and down[0].quantity == -1
            and up[0].source_entity_id is not None and int(up[0].source_entity_id) == int(down[0].entity_id)
            and makers.slots_in(up[0].entity_id) and makers.slots_in(down[0].entity_id)):
        return Made("slotted", tuple(up), tuple(down))
    containers = [s for s in down if kind_of(s) == CONTAINER]
    if containers or any(s.source_name or s.source_entity_id is not None for s in up):
        return Made("opened", tuple(up), tuple(down), container=containers[0] if containers else None)
    kits = [s for s in down if kind_of(s) == SALVAGE_KIT]
    gear = [s for s in down if kind_of(s) in SALVAGED_GEAR]
    if kits or (gear and _a_salvage_fee(message, gear)):
        salvaged = tuple(s for s in down if not any(same_row(s, k) for k in kits))
        if salvaged:
            return Made("salvaged", tuple(up), tuple(down), kits=tuple(kits), salvaged=salvaged)
    left: dict[int, int] = {}
    for row in down:
        left[int(row.entity_id)] = left.get(int(row.entity_id), 0) - int(row.quantity)
    kinds_up = {int(s.entity_id) for s in up}
    if makers is not None:
        if len(kinds_up) == 1:
            recipe = makers.crafted(next(iter(kinds_up)), sum(int(s.quantity) for s in up), left)
            if recipe:
                return Made("crafted", tuple(up), tuple(down), recipe=recipe)
        recipe = makers.forged(left)
        if recipe:
            return Made("forged", tuple(up), tuple(down), recipe=recipe)
    if len(kinds_up) == 1 and len(left) >= 2:
        return Made("made", tuple(up), tuple(down))
    return None


def _what_arrived(rows: Sequence[Event]) -> str:
    """"Salvaged Excellence, 2 Stabilizing Matrix" - the quantities in front, the
    first two and how many more, as "it gave" says it."""
    said = [(f"{r.quantity:,} " if r.quantity > 1 else "") + (r.name or f"item {r.entity_id}") for r in rows[:2]]
    more = f" and {len(rows) - 2:,} more" if len(rows) > 2 else ""
    return ", ".join(said) + more


# ------------------------------------------------------------- the classifier --

def same_row(a: Event, b: Event) -> bool:
    """Whether two rows are one: the same object, or the same id AND the same key.
    Every row of Compass's own record carries id 0 (droprecord.to_events), so an
    id alone says nothing there; a key alone says nothing where two rows share
    one and differ in id."""
    return a is b or (a.id == b.id and a.dedup_key == b.dedup_key)


def _same_second(event: Event, siblings: Sequence[Event]) -> list[Event]:
    # The other rows by their own key: every row of Compass's own record carries
    # id 0, and "s.id != event.id" left out every other row of the record - a
    # box opened, a thing sold to a vendor, a purchase for coin all read blind
    # since the switch (found settling the swapped count, block 19, section 4).
    return [s for s in siblings if s.occurred_at == event.occurred_at and not same_row(s, event)]


def _came_out_of_it(event: Event, siblings: Sequence[Event]) -> list[Event]:
    """The things that arrived because this one was used up."""
    return [s for s in _same_second(event, siblings)
            if s.quantity > 0 and s.source_entity_id == event.entity_id]


def classify(event: Event, *, siblings: Sequence[Event] = (), holdings: Holdings | None = None,
             item_types: Mapping[int, str] | None = None,
             now: _dt.datetime | None = None, same_item: Sequence[Event] | None = None,
             trading_post: "TradingPost | None" = None, recipes: "Makers | None" = None,
             item_ways: Mapping[int, str] | None = None) -> Verdict:
    """What this row is.  Never a guess: where the rows do not say, it says so.

    ``siblings`` are the rows around it (at least those of its own second);
    ``same_item`` the day's rows of the same thing, for a slot change's other
    half - the siblings when not given; ``item_ways`` what each thing's own
    description says is done with it (``way_of``; block 36, section 1)."""
    day_rows = siblings if same_item is None else same_item
    if event.is_move:
        return Verdict(KIND_MOVE, says=MOVED, confirmed=False,
                       waiting=event.class_reason or "Black Box classed it as a move")

    # The trading post before anything else: a pickup, a fill's coin, a sale
    # collected, a listing (block 19, section 5).
    traded = trading_post_verdict(event, siblings, trading_post)
    if traded is not None:
        return traded

    if event.entity_kind == "currency":
        return _currency(event, siblings, item_types or {}, recipes, item_ways)

    if event.quantity < 0:
        made = made_by(event, siblings, item_types, recipes)
        if made is not None and made.how == "slotted":
            # Put into a slot in place of another infusion (block 21, section 1).
            arrival = made.arrivals[0]
            return Verdict(KIND_USED, says=SLOT_SWAP_IN.format(piece=put_into(event, day_rows, holdings) or YOUR_GEAR,
                                                               name=arrival.name or f"item {arrival.entity_id}"))
        piece = put_into(event, day_rows, holdings)
        if piece is not None:
            return Verdict(KIND_USED, says=PUT_INTO.format(piece=piece))
        return _left(event, siblings, item_types or {}, recipes, made, item_ways)

    return _arrived(event, siblings, holdings, now, item_types, day_rows, trading_post, recipes, item_ways)


def key_currencies(reference_dir: str | Path | None) -> frozenset[int]:
    """The wallet currencies that open a chest in the world rather than pay a
    vendor, by the game's own description of them (reference/api-currencies):
    "Used to open lost bandit chests in the Silverwastes", "Used to loot cache
    chests around Drizzlewood Coast" (block 22, section 1)."""
    import json

    path = Path(reference_dir) / "api-currencies" / "currencies.jsonl" if reference_dir else None
    found: set[int] = set()
    try:
        lines = path.read_text(encoding="utf-8").splitlines() if path is not None and path.is_file() else []
    except OSError:
        lines = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        said = str(row.get("description") or "") if isinstance(row, dict) else ""
        if row.get("id") is not None and any(part.strip().startswith(KEY_CURRENCY) for part in said.splitlines()):
            found.add(int(row["id"]))
    return frozenset(found)


def vendor_purchase(event: Event, siblings: Sequence[Event],
                    keys: frozenset[int] = frozenset()) -> tuple[list[Event], list[Event]] | None:
    """A purchase from a vendor in this row's second: the currencies paid and the
    things bought, or None (block 22, section 1; list item 120).

    A currency or coin left the account and a thing arrived, and no thing left.
    Coin paid in a second in which a thing also left the bags is a fee - the
    copper-fed salvage kit's 3 copper for the axe it salvaged - never a purchase
    of what came out of it (block 19, section 4: once the record's rows saw each
    other, 59 of his salvages read "bought ... for 3 Coin").  A currency that
    arrived beside a thing (a chest giving karma and an item) bought nothing, and
    neither did a key of the wallet (``keys``): what arrived beside a Bandit
    Skeleton Key came out of the chest it opened, and is judged as any drop.
    Both rows of a purchase read this one shape, so the currency's "bought X for
    N" and the thing's "bought for N" can never disagree."""
    second = [s for s in siblings if s.occurred_at == event.occurred_at]
    if not any(same_row(s, event) for s in second):
        second.append(event)
    paid = [s for s in second if s.entity_kind == "currency" and s.quantity < 0]
    bought = [s for s in second if s.entity_kind == "item" and s.quantity > 0]
    if not paid or not bought or any(s.entity_kind == "item" and s.quantity < 0 for s in second):
        return None
    if any(s.entity_id is not None and int(s.entity_id) in keys for s in paid):
        return None
    return paid, bought


def paid_words(paid: Sequence[Event]) -> str:
    """What was paid, as each currency's row says it: "4,998 Karma", "25 Fractal
    Relic"; coin as money ("6g 40s 00c"), by the one money display."""
    from .graph.model import format_gold

    return " and ".join(format_gold(abs(s.quantity)) if s.is_coin else f"{abs(s.quantity):,} {s.name}"
                        for s in paid)


def _currency(event: Event, siblings: Sequence[Event], item_types: Mapping[int, str] | None = None,
              recipes: "Makers | None" = None, ways: Mapping[int, str] | None = None) -> Verdict:
    kind = KIND_COIN if event.is_coin else KIND_CURRENCY
    if event.is_coin and event.quantity < 0:
        # A salvage-o-matic's fee for the gear salvaged in this message: folded under
        # the salvage, as a fill's coin folds under a purchase (block 20, section 2b).
        message = one_message(event, siblings)
        gear = [s for s in message if s.entity_kind == "item" and s.quantity < 0 and s.entity_id is not None
                and str((item_types or {}).get(int(s.entity_id), "")) in SALVAGED_GEAR]
        if gear and any(s.entity_kind == "item" and s.quantity > 0 for s in message) and _a_salvage_fee(message, gear):
            return Verdict(KIND_FOLDED, says=SALVAGE_FEE, confirmed=False)
    if event.quantity < 0:
        keys = recipes.keys if recipes is not None else frozenset()
        purchase = vendor_purchase(event, siblings, keys)
        if purchase is not None:
            what = ", ".join(f"{s.name}" for s in purchase[1][:2])
            return Verdict(KIND_PURCHASE,
                           says=f"bought {what} for {abs(event.quantity):,} {event.name}")
        # A key of the wallet opened a chest, which gave what arrived beside it: "spent",
        # as the 64 keys whose chest gave its things a second later read (block 22, 1).
        swapped = [s for s in _same_second(event, siblings)
                   if s.quantity > 0 and s.entity_kind == "currency"
                   and not (event.entity_id is not None and int(event.entity_id) in keys)]
        if swapped:
            return Verdict(KIND_SPENT,
                           says=f"exchanged for {swapped[0].quantity:,} {swapped[0].name}")
        return Verdict(KIND_SPENT, says=f"spent {abs(event.quantity):,} {event.name}")
    if event.source_name:
        # The item rows' own words for what it came out of (block 34, section 8; THE list item 170, his
        # "one wording" of 28 September): "opened: Zephyrite Supply Box" whether the message opened one
        # box or several - it said "out of" when the feed named the box, "opened:" when it did not.
        return Verdict(kind, says=_how_it_arrived(event, item_types, ways))
    # Out of the box that opened in its message, in the words the item rows out of that
    # box use (block 31, section 6c; THE list item 170): +27 Festival Tokens from three
    # Zephyrite Supply Boxes read "a wallet currency" and nothing after it - the feed
    # names no source for a currency, and a currency row never asked its message.
    if event.quantity > 0:
        made = made_by(event, siblings, item_types, recipes)
        box = made.container if made is not None and made.how == "opened" else None
        if box is None:
            boxes = [s for s in one_message(event, siblings) if s.entity_kind == "item" and s.quantity < 0
                     and str((item_types or {}).get(int(s.entity_id or 0), "")) == CONTAINER]
            box = boxes[0] if boxes else None
        if box is not None:
            return Verdict(kind, says=f"opened: {box.name or f'item {box.entity_id}'}")
    if kind in (KIND_CURRENCY, KIND_COIN) and event.quantity > 0:
        # Never a blank: missing data says so - a coin pickup as a currency does (block 35, section 6; the
        # check of 5583e8a, Finding 15: 18 of one day's 33 coin rows had an empty "from" cell).
        return Verdict(kind, says=CURRENCY_FROM_NOT_SAID)
    return Verdict(kind, says="")


def _its_own_verb(event: Event, item_types: Mapping[int, str], ways: Mapping[int, str] | None) -> str:
    """The verb of a thing's own row as it leaves the bags and gives what came out of it: the thing's own way, by
    THE rule the rows of what came out of it are said by (``verb_of``; block 39, section 2; his 115) - "opened" for
    a thing that is opened, "salvaged" for gear and a thing described "Salvage Item", "used" for the rest, a thing
    whose type is not on record too."""
    thing = int(event.entity_id or 0)
    return verb_of(str(item_types.get(thing, "")), str((ways or {}).get(thing, ""))) or USED


def _left(event: Event, siblings: Sequence[Event], item_types: Mapping[int, str],
          recipes: "Makers | None" = None, made: "Made | None" = None,
          ways: Mapping[int, str] | None = None) -> Verdict:
    """A thing that left the account: used up, or sold.  ``ways``: what each thing's description says is done with
    it (``way_of``), for the verb of its own row."""
    if made is None:
        made = made_by(event, siblings, item_types, recipes)
    if made is not None and made.how != "opened":
        # What it went into (block 20, section 2).
        if made.how == "salvaged":
            if any(same_row(event, kit) for kit in made.kits):
                return Verdict(KIND_USED, says=USED_IT_SALVAGED.format(names=", ".join(_names(made.salvaged))))
            return Verdict(KIND_USED, says=SALVAGED_IT_GAVE.format(what=_what_arrived(made.arrivals)))
        if made.how == "forged":
            return Verdict(KIND_USED, says=WENT_INTO_THE_FORGE)
        return Verdict(KIND_USED, says=WENT_INTO.format(what=", ".join(_names(made.arrivals))))
    out_of_it = _came_out_of_it(event, siblings)
    if not out_of_it and made is not None and made.container is not None and same_row(event, made.container) \
            and not any(s.source_entity_id is not None for s in made.arrivals):
        # A box whose things the feed names no source for (a Black Lion Chest): what
        # came out with it in its message is what it gave.
        out_of_it = list(made.arrivals)
    coin = [s for s in out_of_it if s.is_coin]
    # Coin arriving out of a thing is a sale when the thing is not something to
    # open.  A coin purse and a trophy look identical in the feed - both are one
    # row gone and coin arrived - so the archive's own word for the thing is
    # what tells them apart, before anything else is decided.
    if coin and len(out_of_it) == len(coin):
        if str(item_types.get(int(event.entity_id or 0), "")) != CONTAINER:
            return Verdict(KIND_SALE, says=f"sold to a vendor for {coin[0].quantity:,} copper")
        return Verdict(KIND_USED, says=IT_GAVE.format(verb=_its_own_verb(event, item_types, ways),
                                                      what=f"{coin[0].quantity:,} copper"))
    if out_of_it:
        what = ", ".join(s.name for s in out_of_it[:2])
        more = f" and {len(out_of_it) - 2:,} more" if len(out_of_it) > 2 else ""
        # The chest's own row says what it gave with the chest's own verb (block 39, section 2): "Bag of Fractal
        # Relics -5 · opened: it gave Fractal Relic", as the relics out of it read "opened: Bag of Fractal Relics".
        return Verdict(KIND_USED, says=IT_GAVE.format(verb=_its_own_verb(event, item_types, ways),
                                                      what=f"{what}{more}"))
    if made is not None and made.how == "opened" and made.container is not None and made.container.name \
            and str(item_types.get(int(event.entity_id or 0), "")) != CONTAINER \
            and (event.name or "") == KEY_OF.format(name=made.container.name):
        # The key that opened the box, left in the box's message and giving nothing
        # itself (block 21, section 2).  By its name, the box's own and "Key": the
        # other things that left beside a box opened - gloves salvaged, a Sip of
        # Liquid Karma drunk, Quartz Crystals - opened nothing (256 rows of 11 August
        # to 14 September read "used: it opened" by the rule as the block wrote it).
        return Verdict(KIND_USED, says=USED_IT_OPENED.format(name=made.container.name))
    paid = [s for s in _same_second(event, siblings)
            if s.entity_kind == "currency" and s.quantity > 0]
    if paid:
        # Coin is the vendor's counter; anything else is a vendor who pays in
        # something of his own.  Both are a sale, and both say what came back.
        if paid[0].is_coin:
            return Verdict(KIND_SALE, says=f"sold to a vendor for {paid[0].quantity:,} copper")
        return Verdict(KIND_SALE, says=f"sold for {paid[0].quantity:,} {paid[0].name}")
    return Verdict(KIND_USED, says="left your bags; the feed does not say where it went")


def _how_it_arrived(event: Event, item_types: Mapping[int, str] | None = None,
                    ways: Mapping[int, str] | None = None) -> str:
    """"opened: Zephyrite Supply Box", "salvaged: a greatsword", "used: Karmic
    Retribution", "dropped".

    The feed says what it came out of, never how it was got out.  The thing's own
    type and its own words decide which verb is true (``verb_of``; block 35,
    section 6 and block 36, section 1): a Container or a thing that says it opens
    is opened, gear or a salvage item salvaged, anything else of a known type
    used; where the type is not on record, neither is the verb.  ``ways``: what
    each thing's description says (the reference's ``ways``).
    """
    if not event.source_name:
        return "dropped"
    source = int(event.source_entity_id or 0)
    verb = verb_of(str((item_types or {}).get(source, "")), str((ways or {}).get(source, "")))
    if verb:
        return f"{verb}: {event.source_name}"
    return f"out of {event.source_name}"


def piece_words(slot: str) -> str:
    """"boots" for "Boots", "ring" for "Ring1", "aquatic helm" for "HelmAquatic";
    "gear" when the read names no piece."""
    import re as _re

    said = _re.sub(r"\d+$", "", str(slot or "")).strip()
    if not said:
        return YOUR_GEAR
    named = {"HelmAquatic": "aquatic helm", "Backpack": "back item", "WeaponA": "weapon", "WeaponB": "weapon",
             "WeaponAquaticA": "aquatic weapon", "WeaponAquaticB": "aquatic weapon", "Sickle": "harvesting sickle",
             "Axe": "logging axe", "Pick": "mining pick", "PowerCore": "power core",
             "SensoryArray": "sensory array", "ServiceChip": "service chip"}
    if said in named:
        return named[said]
    return " ".join(part.lower() for part in _re.findall(r"[A-Z][a-z]*|[a-z]+", said)) or YOUR_GEAR


def _opposite_between(event: Event, siblings: Sequence[Event], since: _dt.datetime | None,
                      until: _dt.datetime | None, quantity: int) -> bool:
    """A row of the same thing, the same character, moving ``quantity`` between
    these two moments: the other half of a thing taken out and put back."""
    for other in siblings:
        # By the row's own key, not its id: every row of Compass's own record
        # carries id 0 (droprecord.to_events), so an id says nothing there.
        if same_row(other, event):
            continue
        if other.entity_kind != "item" or other.entity_id != event.entity_id:
            continue
        if other.quantity != quantity:
            continue
        if event.character and other.character and other.character != event.character:
            continue
        when = other.at()
        if when is None or (since is not None and when <= since) or (until is not None and when > until):
            continue
        return True
    return False


def taken_out_of(event: Event, siblings: Sequence[Event], holdings: "Holdings | None") -> str | None:
    """The piece this +N was taken out of, or None when it was not: he wore it
    before the moment, and the first gear read after shows the worn count down by
    N - or the same, with the -N of it (put back) between (block 19, section 2).
    Until that read has come, None: the row waits as any unconfirmed arrival."""
    if holdings is None or event.quantity <= 0 or event.entity_kind != "item" or event.entity_id is None:
        return None
    at = event.at()
    if at is None:
        return None
    worn, where, _ = holdings.worn_at(int(event.entity_id), at)
    if worn < event.quantity:
        return None
    after = holdings.worn_after(int(event.entity_id), at)
    if after is None:
        return None
    worn_after, _, read_at = after
    if worn_after == worn - event.quantity or (
            worn_after == worn and _opposite_between(event, siblings, at, read_at, -event.quantity)):
        return piece_words(where)
    return None


def put_into(event: Event, siblings: Sequence[Event], holdings: "Holdings | None") -> str | None:
    """The piece this -N went into, or None: the first gear read after the moment
    shows the worn count up by N - or the same, with the +N of it (taken out)
    between the read before and this moment (block 19, section 2)."""
    if holdings is None or event.quantity >= 0 or event.entity_kind != "item" or event.entity_id is None:
        return None
    at = event.at()
    if at is None:
        return None
    worn, where_before, read_before = holdings.worn_at(int(event.entity_id), at)
    after = holdings.worn_after(int(event.entity_id), at)
    if after is None:
        return None
    worn_after, where_after, _ = after
    if worn_after == worn - event.quantity:
        return piece_words(where_after)
    if worn_after == worn and worn >= -event.quantity and read_before is not None and _opposite_between(
            event, siblings, read_before, at, -event.quantity):
        return piece_words(where_after or where_before)
    return None


def _hearing(event: Event) -> str:
    """Which hearing of which message a row came from: its key without the thing's
    own part ("drflive:<connection>:<frame>" of "drflive:<connection>:<frame>:i:<id>")."""
    key = str(event.dedup_key or "")
    return key.rsplit(":", 2)[0] if key.count(":") >= 3 else ""


def _is_gear(event: Event, item_types: Mapping[int, str] | None) -> bool:
    return (event.entity_kind == "item" and event.entity_id is not None
            and str((item_types or {}).get(int(event.entity_id), "")) in SALVAGED_FROM)


def one_message(event: Event, siblings: Sequence[Event]) -> list[Event]:
    """The rows of the message this row came in - the same second, the same
    hearing, the same character where the rows say one - itself included once.
    Rows are told apart by their own key: every row of Compass's own record
    carries id 0, so an id says nothing there."""
    hearing = _hearing(event)
    same = [s for s in siblings if s.occurred_at == event.occurred_at
            and (not hearing or not _hearing(s) or _hearing(s) == hearing)
            and (not event.character or not s.character or s.character == event.character)]
    if not any(same_row(s, event) for s in same):
        same.append(event)
    return same


def is_a_swap(event: Event, siblings: Sequence[Event], item_types: Mapping[int, str] | None = None) -> bool:
    """One piece of gear came up and one went down in one message - the same
    second, the same hearing, the same character where the rows say one - and
    nothing else of gear moved: a swap, not a drop (block 18, section 7)."""
    if event.quantity <= 0 or not _is_gear(event, item_types):
        return False
    same = one_message(event, siblings)
    up = [s for s in same if s.quantity > 0 and _is_gear(s, item_types)]
    down = [s for s in same if s.quantity < 0 and _is_gear(s, item_types)]
    return len(up) == 1 and len(down) == 1


def _arrived(event: Event, siblings: Sequence[Event], holdings: Holdings | None,
             now: _dt.datetime | None, item_types: Mapping[int, str] | None = None,
             day_rows: Sequence[Event] | None = None, trading_post: "TradingPost | None" = None,
             recipes: "Makers | None" = None, ways: Mapping[int, str] | None = None) -> Verdict:
    """A thing that arrived: a drop, once the account's own reads agree."""
    made = made_by(event, siblings, item_types, recipes)
    if made is not None and made.how == "slotted":
        # Taken out of a slot when another infusion went in (block 21, section 1):
        # never a drop, never sounds; the gear reads name the piece when they show it.
        piece = taken_out_of(event, siblings if day_rows is None else day_rows, holdings) or YOUR_GEAR
        went_in = made.left[0]
        return Verdict(KIND_SWAPPED, says=SLOT_SWAP_OUT.format(piece=piece,
                                                               name=went_in.name or f"item {went_in.entity_id}"),
                       confirmed=False, waiting=SWAPPED_VERDICT, reason=SLOT_SWAP_REASON.format(piece=piece))
    if made is not None and made.how in ("crafted", "forged", "made"):
        # One out of two or more in, read by the recipe lists (block 20, section 2),
        # where block 19's "forged" stood - before the swap, as it did.
        names = ", ".join(_names(made.left))
        if made.how == "crafted":
            return Verdict(KIND_CRAFTED, says=CRAFTED_FROM.format(names=names), confirmed=False,
                           waiting=CRAFTED_VERDICT)
        if made.how == "forged":
            return Verdict(KIND_FORGED, says=FORGED_FROM.format(names=names), confirmed=False,
                           waiting=FORGED_VERDICT)
        return Verdict(KIND_MADE, says=MADE_FROM.format(names=names), confirmed=False, waiting=MADE_VERDICT)
    # "swapped" and "taken out of" stay as they are (blocks 18 and 19): a piece of
    # gear for another reads swapped even where the feed names the one that left.
    if is_a_swap(event, siblings, item_types):
        # It never sounds and never counts; the reader classifies, the records
        # are never edited - Black Box's old rows read the same.
        return Verdict(KIND_SWAPPED, says=SWAPPED, confirmed=False, waiting=SWAPPED_VERDICT)
    piece = taken_out_of(event, siblings if day_rows is None else day_rows, holdings)
    if piece is not None:
        return Verdict(KIND_TAKEN_OUT, says=TAKEN_OUT.format(piece=piece), confirmed=False,
                       waiting=TAKEN_OUT_VERDICT.format(piece=piece))
    purchase = vendor_purchase(event, siblings, recipes.keys if recipes is not None else frozenset())
    if purchase is not None:
        # Bought from a vendor for a currency, in the second the currency left
        # (block 22, section 1): the shape its currency row reads "bought" by.
        return Verdict(KIND_PURCHASE, says=BOUGHT_FOR.format(paid=paid_words(purchase[0])), confirmed=False)
    says = ""
    if made is not None and made.how == "salvaged":
        # A salvage's result is a drop, judged like any (his decision of 24 September).
        says = SALVAGED_OUT_OF.format(names=", ".join(_names(made.salvaged)))
    elif made is not None and made.how == "opened" and made.container is not None and not event.source_name:
        says = f"opened: {made.container.name or f'item {made.container.entity_id}'}"
    says = says or _how_it_arrived(event, item_types, ways)
    at = event.at()
    # No wait for the ledger (block 20, section 1c; his "I absolutely cannot accept
    # that" of 24 September): what Compass could tell was a purchase already said
    # so above; anything else is judged now, and a later read of the ledger that
    # shows it was bought settles its row - the alert has sounded by then.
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
    # Time, not reads (block 18, section 5 (d)): two reads five minutes or more
    # after the drop, however many younger ones came between.
    waited = holdings.reads_after(at, at_least=GIVE_UP_AFTER_SECONDS)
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
                 now: _dt.datetime | None = None,
                 trading_post: "TradingPost | None" = None,
                 recipes: "Makers | None" = None,
                 item_ways: Mapping[int, str] | None = None) -> list[tuple[Event, Verdict]]:
    """Every row of a feed, with what it is.  Siblings are the feed itself.

    A thing the account's reads say arrived bound is handed on as not tradable,
    whatever its item's id is worth on the market - priced only by what the
    vendor pays, or not at all (``droprecord.as_unsellable``): the row, the
    alerts and "Where you got it" all read its worth off the row (block 17,
    section 7; block 24, section 1)."""

    # Every rule looks at the rows of the row's own second, and the slot change
    # at the day's rows of the same thing: each is handed only those, so a day of
    # 11,421 rows is one pass rather than 11,421 times 11,421 (block 19, section 4).
    by_second: dict[str, list[Event]] = {}
    by_thing: dict[tuple[str, Any], list[Event]] = {}
    for event in events:
        by_second.setdefault(event.occurred_at, []).append(event)
        by_thing.setdefault((event.entity_kind, event.entity_id), []).append(event)
    if trading_post is not None:
        # The purchases among the day's rows, in the order they landed, before any
        # row is judged: a fill folds into one row only (block 20, section 1d).
        trading_post.settle(events)
    out = []
    for event in events:
        verdict = classify(event, siblings=by_second[event.occurred_at], holdings=holdings,
                           item_types=item_types, now=now,
                           same_item=by_thing[(event.entity_kind, event.entity_id)], trading_post=trading_post,
                           recipes=recipes, item_ways=item_ways)
        if holdings is not None and _arrived_bound(event, holdings):
            event = as_unsellable(event)
        out.append((event, verdict))
    return out


def _arrived_bound(event: Event, holdings: "Holdings") -> bool:
    if event.entity_kind != "item" or event.entity_id is None or event.quantity <= 0:
        return False
    if event.tradable is False and (event.unit_price_copper is None or event.price_basis == VENDOR_BASIS):
        return False                                 # already priced as a thing that cannot be sold
    at = event.at()
    return at is not None and holdings.arrived_bound(int(event.entity_id), at, int(event.quantity))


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


def event_key_of(event: Event) -> str:
    """Who, when to the seventh digit, which thing and how many: the key an
    archive row and a line of Compass's drop record share (block 17, section 5)."""
    from .droprecord import event_key

    return event_key(event.character, event.occurred_at, event.entity_kind, int(event.entity_id or 0),
                     int(event.quantity))


def map_not_known(event: Event) -> bool:
    """A row of Compass's own record that no position placed: heard while the
    window on the PC that plays was closed, so its map is Compass's own
    ignorance and goes in the NOT KNOWN box (block 17, section 7).  Black Box's
    rows without a map say "not on record" as before."""
    return getattr(event, "source", "") == "compass" and event.map_id is None and not event.map_name


def joined_with_the_record(feed: Sequence[Event], record: Sequence[Event]) -> list[Event]:
    """Black Box's rows and Compass's own, one row per drop (block 17, section 7).

    The archive holds everything before the switch and Compass's record everything
    from it; on the days both listen, a drop both hold is one row - Compass's.  A
    key two identical drops share is counted: the archive's rows beyond as many as
    the record holds stay, so two drops in one second remain two."""
    if not record:
        return list(feed)
    held: dict[str, int] = {}
    for event in record:
        key = event_key_of(event)
        held[key] = held.get(key, 0) + 1
    seen: dict[str, int] = {}
    kept = []
    for event in feed:
        key = event_key_of(event)
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > held.get(key, 0):
            kept.append(event)
    joined = kept + list(record)
    joined.sort(key=lambda e: (str(e.occurred_at), e.id), reverse=True)
    return joined


def day_end(day: str) -> _dt.datetime:
    """The first moment after one of his local days, in UTC (as ``utc_folders`` counts it)."""
    start = _dt.datetime.strptime(str(day), "%Y-%m-%d")
    return (start + _dt.timedelta(days=1)).astimezone(_dt.timezone.utc)


def _files_mark(paths: Iterable[Path]) -> list[Any]:
    """Each file's place, size and write time - one listing of each folder, not a question
    to the disk per file (a day is judged against some 700 of them)."""
    import os

    listed: dict[str, dict[str, tuple[int, int]]] = {}
    marks: list[Any] = []
    for path in paths:
        path = Path(path)
        where = str(path.parent)
        found = listed.get(where)
        if found is None:
            found = {}
            try:
                with os.scandir(where) as entries:
                    for entry in entries:
                        try:
                            said = entry.stat()
                        except OSError:
                            continue
                        found[entry.name] = (said.st_size, said.st_mtime_ns)
            except OSError:
                pass
            listed[where] = found
        if path.name in found:
            marks.append(["/".join(path.parts[-4:]), *found[path.name]])
    return marks


#: His fills in the order of their time, with what they add up to, kept for one history
#: (``_fill_history``'s own, while no new read of the ledger lands).
_FILLS_BY_TIME: list[Any] = []


def _fills_until(history: Mapping[int, Sequence[tuple[_dt.datetime, int]]], end: _dt.datetime) -> str:
    """His fills up to a moment, as one short name: how many, and what their items and prices add up to."""
    import bisect

    if not _FILLS_BY_TIME or _FILLS_BY_TIME[0] is not history:
        every = sorted((_utc(when), int(item), int(price)) for item, got in history.items() for when, price in got)
        sums, total = [0], 0
        for _, item, price in every:
            total += item * 1_000_003 + price
            sums.append(total)
        _FILLS_BY_TIME[:] = [history, [when for when, _, _ in every], sums]
    _, whens, sums = _FILLS_BY_TIME
    n = bisect.bisect_right(whens, end)
    return f"{n}:{sums[n]}"


def judged_by(archive_dir: str | Path, day: str, *, own: str | Path | None = None,
              asked_at: _dt.datetime | None = None) -> dict[str, Any]:
    """What a past day's verdicts rest on beside its own rows (block 32, section 2; the kept
    verdicts of ``judged``): every read of what he held and wore up to the day's settling
    (``Holdings.files_over``) and every read of the ledger up to its settling
    (``TradingPost.files_over``), by name, size and write time - a read taken after that
    changes nothing of the day, so it is not named (block 33, section 2); his fills up to
    the day's end (the prices his newest fill before a row paid); and when the ledger was
    last asked, as far as the day's rows can tell - a read after the day's end is after
    every one of them."""
    end = day_end(day)
    holdings, gear = Holdings.files_over(archive_dir, [day], own=own)
    asked = ""
    if asked_at is not None:
        asked = "after the day" if _utc(asked_at) >= end else _utc(asked_at).isoformat()
    return {"holdings": _files_mark(holdings or ()), "gear": _files_mark(gear),
            "ledger": _files_mark(TradingPost.files_over(archive_dir, [day], own=own)),
            "fills": _fills_until(_fill_history(TradingPost.roots_of(archive_dir, own=own)), end), "asked": asked}


def _utc(at: _dt.datetime) -> _dt.datetime:
    return at.replace(tzinfo=_dt.timezone.utc) if at.tzinfo is None else at.astimezone(_dt.timezone.utc)


def read_day(archive: Any, archive_dir: str | Path, day: str = "",
             now: _dt.datetime | None = None, *, record: Sequence[Event] = (),
             types: Mapping[int, str] | None = None,
             cannot_sell: Any = None,
             counts: dict[str, int] | None = None,
             own: str | Path | None = None,
             trades_asked_at: _dt.datetime | None = None,
             trading_post: bool = False,
             prices: Mapping[int, Any] | None = None,
             recipes: "Makers | None" = None,
             vendor: Any = None, types_of: Any = None,
             holdings: "Holdings | None" = None,
             post: "TradingPost | None" = None,
             bases: dict[str, Event] | None = None,
             kept: Any = None,
             item_ways: Mapping[int, str] | None = None) -> tuple[list[tuple[Event, Verdict]], Holdings]:
    """One local day of the feed, classified, with the reads it was judged by (``item_ways``: what each
    thing's description says is done with it, block 36, section 1).

    Everything the Drops tab, the alerts and a plan line need comes out of this
    one pass: the archive is read once, the account's reads once, and the
    classification once.  ``record`` is Compass's own drop record for the day
    (block 17): joined with the archive's rows first, one row per drop, and
    judged by the same reads; ``types`` names what the archive's item table
    does not.  ``cannot_sell`` says, of an item id, that Compass knows it cannot
    be sold: Black Box's own rows of it lose the price Black Box gave them.
    ``counts``, when given, is told how many rows each side gave and how many
    they shared, so a day's "recorded" can count the record's own rows too.
    ``vendor``, when given, says what the vendor pays for one of an item id (the
    reference's ``droprecord.vendor_pays``): here - the one place a row of Black
    Box's archive becomes a row of the tab - each goes through the same pricing as
    Compass's own (``droprecord.archive_priced``; block 25, section 2).
    ``types_of`` (block 29, section 2): the window's one answer to what each item is,
    the same for a day read whole and for a drop judged the moment it lands; without it,
    the archive's item table and ``types``, as before.  ``holdings`` and ``post``: the
    day's reads and the ledger around it, when the caller has them already.
    ``kept`` (block 32, section 2): a past day's kept verdicts (``judged.Keeper``) -
    taken, with the rows read and priced as ever, while everything the day was judged
    by is as it was (the reads are then not read: the Holdings given back are empty);
    else the day is judged whole and they are kept anew.
    """
    from .blackbox import today as _today
    from .droprecord import archive_priced

    day = day or _today(now)
    try:
        feed = archive.feed(day=day, limit=DAY_ROWS)
    except Exception:                                # noqa: BLE001 - an unreadable archive is no feed
        feed = []
        if not record:
            return [], Holdings()
    if vendor is not None:
        feed = [archive_priced(event, vendor(int(event.entity_id)))
                if event.entity_kind == "item" and event.entity_id is not None else event for event in feed]
    read = len(feed)
    feed = joined_with_the_record(feed, record)
    if counts is not None:
        counts.update({"archive": read, "record": len(record), "shared": read + len(record) - len(feed)})
    if kept is not None:
        taken = kept.take(feed)
        if taken is not None:
            judged = [(as_unsellable(event) if bound else event, verdict)
                      for event, (verdict, bound) in zip(feed, taken)]
            if cannot_sell is not None:
                judged = [(unpriced_if(event, cannot_sell), verdict) for event, verdict in judged]
            return judged, Holdings()
        prices = kept.watching(prices)
    wanted = {e.entity_id for e in feed if e.entity_id is not None}
    if holdings is None:
        holdings = Holdings.over(archive_dir, [day], wanted, own=own)
    if types_of is not None:
        found = dict(types_of({i for e in feed for i in (e.entity_id, e.source_entity_id) if i is not None}))
    else:
        try:
            found = dict(item_types_for(archive, wanted))
        except Exception:                            # noqa: BLE001
            found = {}
        for item_id, kind in (types or {}).items():
            found.setdefault(int(item_id), kind)
    # The ledger's word on the day, when the caller asks for it (block 19, 5).
    if post is None and trading_post:
        post = TradingPost.over(archive_dir, [day], own=own, asked_at=trades_asked_at, prices=prices)
    if bases is not None:
        # Each row as it was read, before the reads priced a bound one as unsellable: what a
        # row is judged again from (block 29, section 3).
        bases.update((event.dedup_key, event) for event in feed)
    judged = classify_all(feed, holdings=holdings, item_types=found, now=now, trading_post=post, recipes=recipes,
                          item_ways=item_ways)
    if kept is not None:
        kept.keep(feed, judged)
    if cannot_sell is not None:
        judged = [(unpriced_if(event, cannot_sell), verdict) for event, verdict in judged]
    return judged, holdings


def unpriced_if(event: Event, cannot_sell: Any) -> Event:
    """Black Box's row of a thing Compass knows cannot be sold - bound, or on the
    list of things the API offers for sale that nobody can sell - without the
    price Black Box put on it: the fifteen-slot Leather Bags of a level-80 boost
    read 5,893g on its rows (block 17, section 7).  The tab then reads what it
    reads for anything that cannot be sold: what the vendor pays, where the row
    carries it (Compass's own), else not priced (block 24, section 1)."""
    if event.entity_kind != "item" or event.entity_id is None or event.unit_price_copper is None:
        return event
    if event.tradable is False and event.price_basis == VENDOR_BASIS:
        return event                                 # already priced as a thing that cannot be sold
    try:
        if not cannot_sell(int(event.entity_id)):
            return event
    except Exception:                                # noqa: BLE001 - a question that cannot be asked changes nothing
        return event
    return as_unsellable(event)


def seen_today(archive: Any, archive_dir: str | Path,
               now: _dt.datetime | None = None) -> dict[int, Seen]:
    """What the feed has seen drop today, by item id.  Empty when it cannot read."""
    verdicts, holdings = read_day(archive, archive_dir, now=now)
    return seen_lately(verdicts, holdings)


#: The Item screen's section, and what it says when nothing ever dropped.
WHERE_YOU_GOT_IT = "Where you got it"
WHERE_SUB = "every time this dropped on your account, newest first"
NEVER_SEEN = "never seen dropping on your account since Black Box began recording, {since}"
#: What "Where you got it" lists (block 23, section 4; list item 121): the ways he
#: really got a thing - dropped, opened, salvaged (the drop's own words say which),
#: crafted, forged, made from.  Never a swap, a purchase, a thing taken out of gear, a
#: move between bags or characters, or a trading-post delivery.
ACQUIRED = (KIND_DROP, KIND_CRAFTED, KIND_FORGED, KIND_MADE)
#: How many of the newest arrivals are looked at to find the newest real ones: an
#: item bought fifty times since it last dropped still shows where it dropped.
WHERE_LOOKS_AT = 200


def is_an_acquisition(verdict: Verdict | None) -> bool:
    """Whether a row's verdict is a place he really got the thing."""
    return verdict is not None and verdict.kind in ACQUIRED


def where_you_got_it(archive: Any, item_id: int, *, limit: int = 50,
                     record: Sequence[Event] = (), verdict_of: Any = None,
                     words: Any = None, item_ways: Mapping[int, str] | None = None) -> dict[str, Any]:
    """Every time this thing dropped: when, who, where, out of what, how many.

    Moves are left out by the reader itself - a ring moved between characters is
    not somewhere he got one.  Nothing here is confirmed against the account's
    reads: this is the history of what the feed saw, and it says so by being
    called what it is.

    ``verdict_of`` (block 23, section 4): the verdict the Drops tab gives a row.  Then
    only a row judged a real acquisition is listed (``is_an_acquisition``), newest
    first, and ``words`` gives its "from" as the Drops tab says it - the swap pop-out,
    the purchase and the thing taken out of a ring are no longer places he got it -
    and the Drops tab's waiting words while the drop is not confirmed (block 24,
    section 8): the pair ("from", "waiting").
    """
    from .blackbox import today as _today

    # Compass's own drop record for this thing, beside the archive (block 17):
    # the times it arrived, one row per drop where both hold it.
    ours = [e for e in record if e.entity_kind == "item" and e.entity_id is not None
            and int(e.entity_id) == int(item_id) and e.quantity > 0]
    try:
        found = archive.history_for(int(item_id), limit=WHERE_LOOKS_AT if verdict_of is not None else limit)
        since = archive.first_day()
    except Exception:                                # noqa: BLE001 - no archive is no history
        found, since = None, ""
    said: dict[int, tuple[str, str]] = {}
    if found is not None or ours:
        found = joined_with_the_record(found or [], ours)
        if verdict_of is not None:
            kept = []
            for event in found:                      # newest first: the days are read as they are reached
                verdict = verdict_of(event)
                if is_an_acquisition(verdict):
                    kept.append(event)
                    said[id(event)] = words(event, verdict) if words is not None else (verdict.says, "")
                    if len(kept) >= limit:
                        break
            found = kept
        else:
            found = found[:limit]
    if found is None:
        unreachable = getattr(archive, "unreachable", "")
        return {"title": WHERE_YOU_GOT_IT, "subline": WHERE_SUB, "rows": [],
                # "never seen dropping" is a claim about his account; a NAS that
                # does not answer cannot support it, so it is not made.
                "none": (unreachable[0].upper() + unreachable[1:] if unreachable
                         else NEVER_SEEN.format(since="the archive could not be read")),
                "since": ""}
    try:
        types = item_types_for(archive, {e.source_entity_id for e in found
                                         if e.source_entity_id}) if found else {}
    except Exception:                                # noqa: BLE001 - an archive that will not say
        types = {}
    rows = [{"when": f"{e.at().astimezone():%Y-%m-%d %H:%M:%S}" if e.at() else e.occurred_at[:19],
             "day": e.local_day(), "time": e.local_time(), "time_full": e.full_time(),
             "character": e.character,
             "map": e.map_name or (NO_MAP if map_not_known(e) else NO_MAP_NAME),
             "map_not_known": NO_MAP_HEARD if map_not_known(e) else "",
             "from": said[id(e)][0] if id(e) in said else _how_it_arrived(e, types, item_ways),
             "waiting": said[id(e)][1] if id(e) in said else "", "quantity": e.quantity,
             "worth": e.worth}
            for e in found]
    said = f"which begins on {since}" if since else "and the archive says no date"
    return {"title": WHERE_YOU_GOT_IT, "subline": WHERE_SUB, "rows": rows,
            "none": NEVER_SEEN.format(since=said), "since": since}


__all__ = ["Verdict", "Holdings", "Seen", "seen_lately", "seen_today", "read_day",
           "joined_with_the_record", "event_key_of", "map_not_known", "unpriced_if", "utc_folders",
           "where_you_got_it", "WHERE_YOU_GOT_IT", "NEVER_SEEN", "ACQUIRED", "is_an_acquisition",
           "classify", "classify_all",
           "item_types_for",
           "NOT_YET", "NOT_IN_THE_READS", "MOVED", "READS_BEFORE_GIVING_UP", "GIVE_UP_AFTER_SECONDS", "CONTAINER",
           "KIND_SWAPPED", "SWAPPED", "SWAPPED_VERDICT", "is_a_swap",
           "SLOT_SWAP_OUT", "SLOT_SWAP_IN", "SLOT_SWAP_REASON", "SLOTTED_TYPE", "SLOTTED_FLAGS",
           "KIND_TAKEN_OUT", "TAKEN_OUT", "TAKEN_OUT_VERDICT", "PUT_INTO", "YOUR_GEAR", "NOT_A_DROP_KINDS",
           "KIND_FORGED", "FORGED_FROM", "FORGED_VERDICT", "one_message", "DAY_ROWS", "same_row",
           "KIND_CRAFTED", "CRAFTED_FROM", "CRAFTED_VERDICT", "KIND_MADE", "MADE_FROM", "MADE_VERDICT",
           "SALVAGED_OUT_OF", "IT_GAVE", "SALVAGED_IT_GAVE", "what_it_gave", "USED_IT_SALVAGED", "WENT_INTO",
           "WENT_INTO_THE_FORGE",
           "USED_IT_OPENED", "KEY_OF", "ON_TP_UNSETTLED",
           "SALVAGE_FEE", "SALVAGE_FEES", "SALVAGE_KIT", "SALVAGED_GEAR", "Makers", "Made", "made_by",
           "BOUGHT_ON_TP", "SOLD_ON_TP", "LISTED_ON_TP", "KIND_FOLDED", "Fill", "TradingPost",
           "trading_post_verdict",
           "NO_WORTH_NOT_A_DROP", "taken_out_of", "put_into", "piece_words",
           "SEEN_IN_GAME", "CONFIRMED_BY_THE_API", "OPENED_FROM", "SALVAGED_FROM",
           "OPENS_WORDS", "SALVAGE_WORDS", "OPENS_BEGINNINGS", "OPENED", "SALVAGED", "USED", "way_of", "verb_of"]
