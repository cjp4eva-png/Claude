"""His watch list: an item, and the condition he asked to be told about.

Written only by his own clicks.  Nothing Compass fetches ever adds a row here
and no recorder job ever touches the file: it is his, the way the alert rules
and the manual ledger entries are his.

**Three kinds of condition, and no more.**  A plain price, what he paid plus a
margin, and enough buy orders to sell a quantity above a price.  The third is
the one the other two cannot say: a price with nobody behind it is not an
opportunity, and the old app's scanner never asked how many were waiting.

**Append-only, like the ledger.**  Every add and every remove is a line in
``watch.jsonl``; ``watch.json`` beside it is the current list, written from
those lines.  A record that is rewritten is not a record.

**Nothing here sounds.**  A condition coming true is written down and counted
on the Command Center's one quiet line.  It never interrupts him.
"""

from __future__ import annotations

from .everywhere import NOT_PRICED

import datetime as _dt
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from gw2api.storage import write_json_atomically

from .graph.model import format_gold

DIRNAME = "market"
FILENAME = "watch.json"
LOG = "watch.jsonl"
SEEN = "watch-seen.json"

#: The three kinds, by the name they are written down under.
AT_LEAST = "buy_orders_at_least"
AT_MOST = "listings_at_most"
OVER_COST = "over_my_cost"
DEPTH = "enough_buy_orders"
KINDS = (AT_LEAST, AT_MOST, OVER_COST, DEPTH)

#: What each kind is called on the form, in his words.
KIND_WORDS: dict[str, str] = {
    AT_LEAST: "buy orders at or above a price",
    AT_MOST: "listings at or below a price",
    OVER_COST: "above my average cost plus a margin",
    DEPTH: "enough buy orders to sell a quantity above a price",
}

#: The chip in the NOW column, in the board's words and its two tints.
MET = "MET"
NOT_YET = "NOT YET"

#: Why a condition cannot be decided rather than being decided against: an
#: absence is not a "no".
NO_PRICE = NOT_PRICED     # the words live in the one lookup (block 14, 4d)
NO_BOOK = "the depth sweep has not read this item's book yet"
NO_COST = "you have not bought any, so there is no average cost to add a margin to"

#: What the door says when he asks for the same thing twice.
ALREADY = "You already watch {name} for that: {condition}."
#: ...and when the form is filled in with something that cannot be a condition.
NOT_A_PRICE = "A price is needed, in gold, silver and copper."
NOT_A_QUANTITY = "How many to sell is needed, and it has to be more than nothing."
NOT_A_KIND = "{kind} is not one of the three kinds of condition."

#: What the break-even default is called where it is shown, so a figure Compass
#: worked out is never mistaken for one he typed.
YOUR_BREAK_EVEN = "your break-even"
YOUR_AVERAGE_COST = "your average cost"


@dataclass
class Watch:
    """One row of his list: an item, a condition, and when he asked for it."""

    item_id: int
    name: str = ""
    kind: str = DEPTH
    #: The price the condition turns on, in copper.
    price: int = 0
    #: For the margin kind, the per cent above his average cost.
    margin: float = 0.0
    #: For the depth kind, how many units he wants to be able to sell.
    units: int = 0
    #: Where the price came from, when Compass filled it in: "your break-even".
    price_from: str = ""
    added_at: str = ""
    id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "item_id": self.item_id, "name": self.name, "kind": self.kind,
                "price": self.price, "margin": self.margin, "units": self.units,
                "price_from": self.price_from, "added_at": self.added_at}

    @classmethod
    def read(cls, raw: Mapping[str, Any]) -> "Watch":
        return cls(item_id=int(raw["item_id"]), name=str(raw.get("name") or ""),
                   kind=str(raw.get("kind") or DEPTH), price=int(raw.get("price") or 0),
                   margin=float(raw.get("margin") or 0.0), units=int(raw.get("units") or 0),
                   price_from=str(raw.get("price_from") or ""),
                   added_at=str(raw.get("added_at") or ""), id=str(raw.get("id") or ""))

    @property
    def same_as_key(self) -> tuple[Any, ...]:
        """What makes two of his rows the same condition on the same item."""
        return (int(self.item_id), self.kind, int(self.price), round(float(self.margin), 4),
                int(self.units))

    def words(self) -> str:
        """The condition as he reads it on his own row."""
        price = format_gold(self.price)
        if self.kind == AT_LEAST:
            return f"buy orders at or above {price}"
        if self.kind == AT_MOST:
            return f"listings at or below {price}"
        if self.kind == OVER_COST:
            return f"above my average cost plus {_percent(self.margin)}"
        tail = f", {self.price_from}" if self.price_from else ""
        return f"sell {self.units:,} above {price}{tail}"


def _percent(margin: float) -> str:
    said = f"{float(margin):.1f}".rstrip("0").rstrip(".")
    return f"{said}%"


@dataclass(frozen=True)
class Decision:
    """What one condition is doing today, and the numbers that say so."""

    met: bool
    decides: str
    #: The read the numbers came from, so the row can carry its own age.
    read_at: str = ""
    #: None when nothing on record can decide it; the chip then says NOT YET
    #: and the sentence says why, which is not the same as a condition failing.
    known: bool = True

    @property
    def chip(self) -> str:
        return MET if self.met else NOT_YET


def decide(watch: Watch, *, price: Any = None, book: Any = None,
           average_cost: int | None = None) -> Decision:
    """Whether his condition is true right now, and the figures that decide it.

    ``price`` is the recorder's latest 5-minute row for the item and ``book``
    its latest depth read; the depth kind needs the book, the other three need
    only the price.
    """
    if watch.kind == DEPTH:
        return _depth(watch, book)
    if price is None:
        return Decision(False, NO_PRICE, "", known=False)
    if watch.kind == AT_LEAST:
        highest = getattr(price, "buy_price", None)
        if highest is None:
            return Decision(False, "nobody has a buy order in for it", _read_at(price), known=False)
        return Decision(highest >= watch.price,
                        f"the highest buy order is {format_gold(highest)}", _read_at(price))
    if watch.kind == AT_MOST:
        lowest = getattr(price, "sell_price", None)
        if lowest is None:
            return Decision(False, "nothing is listed for sale", _read_at(price), known=False)
        return Decision(lowest <= watch.price,
                        f"the lowest listing is {format_gold(lowest)}", _read_at(price))
    if watch.kind == OVER_COST:
        if not average_cost:
            return Decision(False, NO_COST, _read_at(price), known=False)
        highest = getattr(price, "buy_price", None)
        if highest is None:
            return Decision(False, "nobody has a buy order in for it", _read_at(price), known=False)
        wanted = wanted_price(average_cost, watch.margin)
        return Decision(highest >= wanted,
                        f"the highest buy order is {format_gold(highest)}; "
                        f"{YOUR_AVERAGE_COST} plus {_percent(watch.margin)} is "
                        f"{format_gold(wanted)}", _read_at(price))
    return Decision(False, NOT_A_KIND.format(kind=watch.kind), "", known=False)


def wanted_price(average_cost: int, margin: float) -> int:
    """What a unit has to fetch to beat what he paid by that margin."""
    return int(round(int(average_cost) * (1.0 + float(margin) / 100.0)))


def _depth(watch: Watch, book: Any) -> Decision:
    """How many units the buy orders would take above his price.

    Walked down the buy side rather than read off the top: the top price says
    nothing about how many are behind it, and how many are behind it is the
    whole question.
    """
    if book is None:
        return Decision(False, NO_BOOK, "", known=False)
    tiers = [t for t in (getattr(book, "buys", ()) or ()) if int(t.unit_price) >= watch.price]
    take = sum(int(t.quantity) for t in tiers)
    tops = getattr(book, "buys", ()) or ()
    highest = format_gold(int(tops[0].unit_price)) if tops else "nothing"
    said = (f"buy orders take {take:,} above that price; the highest is {highest}"
            if tops else "nobody has a buy order in for it")
    # A book recorded to its top levels (block 18, section 2): when every kept
    # level is above his price and his units are not all placed, the orders
    # below the recorded top may take the rest - the answer says so, never a
    # thinner book read as the whole one.
    from .graph.model import Beyond, deeper_words

    if tops and int(tops[-1].unit_price) >= watch.price:
        deeper = deeper_words(tops, getattr(book, "buys_beyond", None) or Beyond(), int(watch.units) - take)
        if deeper:
            said = f"{said}; {deeper}"
    return Decision(take >= watch.units and watch.units > 0, said,
                    str(getattr(book, "observed_at", "") or ""), known=bool(tops))


def _read_at(price: Any) -> str:
    return str(getattr(price, "observed_at", "") or "")


# ------------------------------------------- a read, straight off the wire --
# The recorder decides these against the rows it has just fetched, rather than
# re-reading a 28,000-row snapshot off disk every five minutes.  These are the
# two shapes ``decide`` asks for, built from one row of the API's own answer.


@dataclass(frozen=True)
class Level:
    unit_price: int
    quantity: int


@dataclass(frozen=True)
class PriceRead:
    """One item's prices, in the shape every screen already reads.

    The same field names as the recorder's own ``Price``, and for the same
    reason: a read he asked for by hand is handed to the screens in place of a
    sweep row, and a screen that asked one of them for a quantity used to get
    an exception from the other.  One shape, one reader.
    """

    buy_price: int | None
    sell_price: int | None
    observed_at: str = ""
    buy_quantity: int = 0
    sell_quantity: int = 0
    item_id: int = 0


@dataclass(frozen=True)
class BookRead:
    """One item's order book, in the shape the Item screen reads a sweep's."""

    buys: tuple[Level, ...] = ()
    sells: tuple[Level, ...] = ()
    observed_at: str = ""
    item_id: int = 0
    snapshot: str = "check now"
    #: What lies past the recorded top of each side (block 18, section 2).
    buys_beyond: Any = None
    sells_beyond: Any = None


def carries_a_price(read: Any) -> bool:
    """Whether a read says anything at all about this item.

    The API sometimes answers a sweep with nothing on either side for an item
    that had thousands of units five minutes before and has them again five
    minutes later: 2,674 items in one read on 14 September.  A condition is not
    judged on a read like that.  Nothing changes and nothing is written down;
    it is judged again at the next read that carries a price.
    """
    if read is None:
        return False
    if isinstance(read, BookRead):
        return bool(read.buys or read.sells)
    return getattr(read, "buy_price", None) is not None or \
        getattr(read, "sell_price", None) is not None


def price_read(row: Mapping[str, Any]) -> PriceRead:
    """One ``commerce/prices`` row, with everything the API answered kept.

    Everything, not only what a condition needs: the same row is handed to the
    Item screen's price tiles, and a read that dropped the quantities broke the
    screen it was meant to refresh.
    """
    buys, sells = row.get("buys") or {}, row.get("sells") or {}
    return PriceRead(
        buy_price=int(buys["unit_price"]) if buys.get("quantity") else None,
        sell_price=int(sells["unit_price"]) if sells.get("quantity") else None,
        observed_at=str(row.get("observed_at") or ""),
        buy_quantity=int(buys.get("quantity") or 0),
        sell_quantity=int(sells.get("quantity") or 0),
        item_id=int(row.get("id") or 0))


def book_read(row: Mapping[str, Any]) -> BookRead:
    """One ``commerce/listings`` row, its buy side deepest price first."""
    def levels(raw: Any, reverse: bool) -> tuple[Level, ...]:
        found = [Level(int(t["unit_price"]), int(t["quantity"])) for t in (raw or ())
                 if t.get("unit_price") is not None]
        return tuple(sorted(found, key=lambda t: -t.unit_price if reverse else t.unit_price))

    from .graph.model import Beyond

    return BookRead(buys=levels(row.get("buys"), True), sells=levels(row.get("sells"), False),
                    observed_at=str(row.get("observed_at") or ""),
                    item_id=int(row.get("id") or 0),
                    buys_beyond=Beyond.read(row.get("buys_beyond")),
                    sells_beyond=Beyond.read(row.get("sells_beyond")))


# ----------------------------------------------------------------- the file --

class WatchList:
    """His list, the log behind it, and the two ways it changes."""

    def __init__(self, state_dir: str | Path) -> None:
        self.state_dir = Path(state_dir)
        self.watches: list[Watch] = []
        #: "your watch list is unreadable since 10:07; the copy from 10:06 is being used".
        self.unreadable = ""
        self.from_a_broken_file = False
        self.load()

    # -- where it lives ---------------------------------------------------

    @property
    def path(self) -> Path:
        return self.state_dir / DIRNAME / FILENAME

    @property
    def log_path(self) -> Path:
        return self.state_dir / DIRNAME / LOG

    def load(self) -> None:
        """His list, or its newest whole copy; never an empty list for a file that did not read."""
        from .wholefile import read_whole

        self.watches = []
        read = read_whole(self.path, what="your watch list")
        if read.missing:
            return
        self.unreadable = read.words("your watch list")
        self.from_a_broken_file = bool(read.broken) and not read.usable
        raw = read.data if isinstance(read.data, dict) else {}
        from . import records

        self.records_seen = records.note_loaded(self.path, raw, "watch")
        for row in raw.get("watching") or ():
            try:
                self.watches.append(Watch.read(row))
            except (KeyError, TypeError, ValueError):
                continue

    def save(self) -> Path:
        from . import records
        from .wholefile import RefusedOverABrokenFile

        if self.from_a_broken_file:
            raise RefusedOverABrokenFile(f"{self.unreadable}; nothing is saved over it")
        return records.save_merged(self.path, {
            "what": "The items you asked to be told about, and the condition on each. Yours: "
                    "nothing Compass fetches ever adds a row here, and no recorder job ever "
                    "writes this file.",
            "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
            "watching": [w.to_dict() for w in self.watches],
        }, kind="watch", before=getattr(self, "records_seen", None)).path

    def _log(self, what: str, watch: Watch, now: _dt.datetime) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"at": now.isoformat(), "what": what,
                                  **watch.to_dict()}) + "\n")

    # -- what he does to it -----------------------------------------------

    def find(self, watch_id: str) -> Watch | None:
        return next((w for w in self.watches if w.id == str(watch_id)), None)

    def add(self, watch: Watch, *, now: _dt.datetime | None = None) -> Watch:
        """One row.  The same condition on the same item twice is refused."""
        if watch.kind not in KINDS:
            raise ValueError(NOT_A_KIND.format(kind=watch.kind))
        if watch.kind in (AT_LEAST, AT_MOST, DEPTH) and watch.price <= 0:
            raise ValueError(NOT_A_PRICE)
        if watch.kind == DEPTH and watch.units <= 0:
            raise ValueError(NOT_A_QUANTITY)
        same = next((w for w in self.watches if w.same_as_key == watch.same_as_key), None)
        if same is not None:
            raise ValueError(ALREADY.format(name=same.name or f"item {same.item_id}",
                                            condition=same.words()))
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        watch.id = watch.id or uuid.uuid4().hex[:12]
        watch.added_at = watch.added_at or now.isoformat()
        self.watches.append(watch)
        self._log("added", watch, now)
        self.save()
        return watch

    def remove(self, watch_id: str, *, now: _dt.datetime | None = None) -> Watch | None:
        found = self.find(watch_id)
        if found is None:
            return None
        self.watches = [w for w in self.watches if w.id != found.id]
        self._log("removed", found, now or _dt.datetime.now(tz=_dt.timezone.utc))
        self.save()
        return found

    def ids(self) -> set[int]:
        """The items on it, for the recorder's fast lane."""
        return {int(w.item_id) for w in self.watches}


class Seen:
    """Which conditions were true the last time anybody looked.

    Kept apart from his list on purpose: his file is written by his own clicks
    and by nothing else, and the recorder - which is what notices a condition
    coming true - must be able to write down what it saw without touching it.
    """

    def __init__(self, state_dir: str | Path) -> None:
        self.path = Path(state_dir) / DIRNAME / SEEN
        self.met: dict[str, bool] = {}
        self.load()

    def load(self) -> None:
        self.met = {}
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for key, value in (raw.get("met") or {}).items():
            self.met[str(key)] = bool(value)

    def save(self) -> Path:
        return write_json_atomically(self.path, {
            "what": "Which watch conditions were true the last time the recorder looked. Derived: "
                    "delete it and the next read builds it again.",
            "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
            "met": dict(sorted(self.met.items())),
        })

    def flips(self, met: Mapping[str, bool], *, keep: Iterable[str] = ()) -> list[str]:
        """Which of these have just come true; then write down what is true now.

        A flip is the event, not the state: a condition that has been true all
        week is not news every five minutes.
        """
        flipped = [key for key, value in met.items() if value and not self.met.get(key, False)]
        alive = set(str(k) for k in keep) or set(met)
        self.met = {k: v for k, v in {**self.met, **met}.items() if k in alive}
        self.save()
        return flipped


def read_log(state_dir: str | Path, *, limit: int = 500) -> list[dict[str, Any]]:
    """Every add and remove, newest first."""
    path = Path(state_dir) / DIRNAME / LOG
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in reversed(lines[-limit:]):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


__all__ = ["Watch", "WatchList", "Seen", "Decision", "decide", "wanted_price", "read_log",
           "Level", "PriceRead", "BookRead", "price_read", "book_read", "carries_a_price",
           "AT_LEAST", "AT_MOST", "OVER_COST", "DEPTH", "KINDS", "KIND_WORDS",
           "MET", "NOT_YET", "NO_PRICE", "NO_BOOK", "NO_COST", "ALREADY",
           "NOT_A_PRICE", "NOT_A_QUANTITY", "NOT_A_KIND", "YOUR_BREAK_EVEN",
           "YOUR_AVERAGE_COST", "DIRNAME", "FILENAME", "LOG", "SEEN"]
