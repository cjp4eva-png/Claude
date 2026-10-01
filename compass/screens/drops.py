"""The Drops tab: everything Black Box recorded, plus our own trades, newest first.

Its own screen rather than a fold on another one, because it answers its own
question - what actually happened while I was playing - and because the answer
is thousands of rows a week.

Every word on it comes from the owner's boards of 2026-09-13 and 2026-09-14.
What each row is was decided in ``compass.drops``; this arranges it, counts it,
and says what the counts are of.

**Two records, side by side.**  Black Box's rows are what it saw happen in the
game.  Compass's rows are the trading post's own history, out of the
transactions job that has been running every six minutes since 2026-09-10.
They are not the same kind of thing, so a row that came from ours says so: a
Compass row carries "Compass's record" and a Black Box row carries nothing.

**Four controls, and they compose.**  A date range, a kind, a search and a
floor on worth.  Whatever is left after all four is what the counts count: a
subline saying one number while the list showed another would be the screen
lying to him quietly.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any, Callable, Mapping, MutableMapping, Sequence

from ..blackbox import (KIND_COIN, KIND_CURRENCY, KIND_DROP, KIND_MOVE, KIND_PURCHASE,
                        KIND_SALE, KIND_SPENT, Event, today)
from ..blackbox import LIVE_EVERY_SECONDS
from gw2api.clock import full_stamp
from ..drops import KIND_FOLDED, MOVED, NO_WORTH_NOT_A_DROP, NOT_A_DROP_KINDS, Verdict, map_not_known, what_it_gave
from ..droprecord import NO_BUYER_BASIS, VENDOR_BASIS
from ..everywhere import BEYOND_THE_PLANS, NO_MAGIC_FIND, NO_MAP, NO_MAP_HEARD
from ..graph.currencies import rungs_of
from ..graph.model import format_gold
from ..graph.valuation import net_of_a_sale

TITLE = "Drops"
#: The subline, in two halves, his words of 23 September 20:4x (block 17,
#: section 7): what the tab is, and where its rows come from now that Compass
#: hears DRF itself and Black Box's archive holds everything from before the switch.
SUBLINE_WHAT = ("everything you picked up and your trading-post trades, newest first: drops, what you sold, "
                "what you spent")
SUBLINE_SWITCH = ("Compass hears your drops the moment they land · everything from before the switch is "
                  "Black Box's archive, kept for ever")
#: What the second half said before block 17, by the copy Black Box's rows were
#: read from; kept for the words it built, which nothing shows any more.
SUBLINE_WHERE = ("Black Box's rows from {source}, up to a few hours behind until Compass runs "
                 "where you play")
#: ...and what it says when Compass IS running where he plays: the second half
#: follows the source rather than saying the same thing whatever it reads
#: (block 10, section 9).  It said "up to a few hours behind" over rows that
#: were seconds old.
SUBLINE_LIVE = ("Black Box's rows from the archive on this PC, live as they land, and what other "
                "computers recorded from the NAS copy")
#: What each kind of path is called, in his words rather than as a file name.
ON_THE_NAS = "the NAS copy of the combined archive"
ON_THIS_PC = "the archive on this PC"


def source_words(archive_path: Any = "", live: bool = False) -> str:
    """Which copy Black Box's rows are being read from, named by its kind.

    A share is the combined archive every computer backs up into; anything else
    is a copy sitting on this one.  Named by what it is, because a file path on
    a subline tells him nothing he wants to know.  ``live`` is the one case
    where neither name is the whole answer: Black Box is writing on this very PC
    and the rows come off that file as they land.
    """
    if live:
        return SUBLINE_LIVE
    said = str(archive_path or "")
    on_the_nas = said.startswith("\\\\") or said.startswith("//")
    return SUBLINE_WHERE.format(source=ON_THE_NAS if on_the_nas else ON_THIS_PC)


def subline(archive_path: Any = "", live: bool = False) -> str:
    """The tab's subline, letter for letter (block 17, section 7), whichever copy
    of Black Box's archive is read."""
    return f"{SUBLINE_WHAT} · {SUBLINE_SWITCH}"


#: What the tab said before any path was known.  Kept so a caller that names no
#: archive still gets a whole sentence rather than half of one.
SUBLINE = subline()

#: The filters, in the board's order and the board's words.
ALL, DROPS, SALES, COINS = "all", "drops", "sales and purchases", "coins and currencies"
FILTERS: tuple[str, ...] = (ALL, DROPS, SALES, COINS)

#: Which kinds each filter lets through.  Two kinds are under "all" and nowhere
#: else: a move, which is not a drop and is not something he sold or spent; and
#: a thing used up, which is the other half of a drop row - the container that
#: the drop came out of - and would double the list it appeared in.
UNDER: Mapping[str, tuple[str, ...]] = {
    DROPS: (KIND_DROP,),
    SALES: (KIND_SALE, KIND_PURCHASE),
    COINS: (KIND_COIN, KIND_CURRENCY, KIND_SPENT),
}

COLUMNS: tuple[tuple[str, str], ...] = (
    ("time", "time"), ("icon", ""), ("what", "what"), ("qty", "how many"),
    ("worth", "worth"), ("from", "from"), ("who", "who, where"),
    # The number at the moment of the drop, last, and never the explanation of
    # anything (block 17, section 8; his decision of 23 September 20:38).
    ("mf", "magic find"))
#: The copy chip after an item's name on a row: it puts the name on the
#: clipboard, and says "copied" for two seconds (the shared chip).
COPY_CHIP = "copy"
COPY_CHIP_TITLE = "click to copy the name"

NOT_PRICED = "not priced"
#: Where a row's worth came from, for the worth column (block 24, section 1; the
#: picture's page 3): "buy order" draws the coins as ever - what buyers pay, and
#: every worth that is not a price (what was paid, a Coin row's own amount);
#: "vendor" draws the coins then VENDOR_MARK in the muted colour; "no buyer"
#: draws NO_BUYER in the muted colour where the coins would be; "not priced"
#: draws the row's words ("not priced", "a wallet currency", ...).
BASIS_BUY_ORDER, BASIS_VENDOR, BASIS_NO_BUYER, BASIS_NOT_PRICED = "buy order", "vendor", "no buyer", "not priced"
#: ...and a fifth way (block 33, section 3a): a wallet currency's quantity more than the
#: plans can spend today - the NOT KNOWN box with BEYOND_THE_PLANS in place of the coins.
#: A basis is a switch for the page, never words on the screen.
BASIS_BEYOND = "beyond the plans"
VENDOR_MARK = "vendor"
#: A thing that can be sold, with no buy order up that minute and nothing the
#: vendor pays: no worth, and what sellers ask for one.
NO_BUYER = "no buyer waiting · sellers ask {sell}"
#: A wallet currency other than coin - karma, Volatile Magic - has no price by
#: nature, which is not the same as nothing having priced it (block 14, section
#: 3e; list item 80).  "not priced" stays for an ITEM nothing prices.
from ..alerts import A_WALLET_CURRENCY  # noqa: E402 - one wording, shared with the alerts panel
#: What the count beside the filters says: how many rows are on the screen for
#: the range, and how many OF THOSE are drops.
#:
#: It used to read "274 drops" beside a day whose own heading said 5,506 rows
#: were recorded, and his archive held 2,284 drops that day, so the two looked
#: like two different days (block 5's report section 5, block 6 section 3.2).
#: The number is the same number - the drops among the rows this tab read and
#: the four controls let through, which on 17 September was 274 of the newest
#: 5,000 rows of a 5,506-row day - and it now says what it is of.
COUNT = "{rows:,} shown {when} · {drops:,} {drop_word} among them"
#: The one counted noun of these lines and headings that changes with its number
#: ("1 drop among them", "2 drops among them", "0 drops among them"), by ``plural``
#: (block 28, section 4; the check of block 27, Finding 4: "today · 1 of 732 recorded
#: · 1 drops among them").  "shown", "recorded", "read", "folded" and the fold's
#: "N more" say the same for one as for many.
DROP_WORD = ("drop", "drops")
#: ...and what it adds when one of the two records could not be read at all.  A
#: count that quietly dropped a whole record would be the screen understating
#: the day without saying so.
MISSING = "Black Box's rows missing"
#: One day's heading inside the range.  Where every row of the day is on the
#: screen the drops are the day's drops; where they are not, the heading says
#: what the count is of, in the same words as the line above it (3.2).
DAY_ALL = "{day} · {recorded:,} recorded · {drops:,} {drop_word}"
DAY_SOME = "{day} · {shown:,} of {recorded:,} recorded · {drops:,} {drop_word} among them"
#: ...and when the rows on the screen were read.  Both numbers in a heading come
#: from that one read: the rows used to be up to ten minutes older than the count
#: beside them, which is how "163 of the newest 163 read, out of 5,563 recorded
#: that day" happened on 18 September - two clocks, not a wrong count (block 7,
#: section 3).
READ_AT = "read at {clock}"
#: A day too big to read whole.  One day of Black Box's first import holds most
#: of a million rows, and the feed reads the newest few thousand of it; a
#: heading that said "0 of 979,541" would be claiming a search nobody ran.
DAY_CAPPED = ("{day} · {shown:,} of the newest {read:,} read, out of {recorded:,} recorded "
              "that day · {drops:,} {drop_word} among them")
SHOW = "show"
#: How many of a day's rows are on the screen before the fold, and how many more
#: each press of the fold opens (block 24, section 7; the picture's page 3: 50 was
#: block 5's, when a day held a few hundred rows; his days hold six thousand).
FOLD_AT = 300
#: The fold's words: the button - "300 more", or how many are left when fewer -
#: and beside it, in the muted colour, how many of the day are folded.  The page
#: fills the same words in as he opens the fold and as drops land.
MORE = "{count} more"
FOLDED_TODAY = "{folded} folded today"
FOLDED_THAT_DAY = "{folded} folded that day"
#: The tick box before the two date boxes: off, the tab shows today and a search
#: looks across every recorded day; ticked, the boxes rule the range.
USE_THESE_DATES = "use these dates"
#: When the archive is not there at all.
NO_ARCHIVE = ("Black Box's archive is not being read on this computer, so there is nothing "
              "to show yet.")
#: Nothing survived the four controls.  Said, rather than shown as an empty list.
NOTHING_MATCHES = "nothing in this range matches"
#: ...and when the range itself is the reason, what is not there and since when.
#: "Nothing in this range matches" never said whether nothing happened or
#: nothing was recorded, which are different answers to his question.
NOTHING_BETWEEN = "Nothing recorded between {since} and {until}."
BLACK_BOX_BEGINS = " Black Box's recording begins on {day}"
BLACK_BOX_NOT_READ = " Black Box's archive is not being read here"
OUR_TRADES_BEGIN = ", and Compass's own trades on {day}."
NO_TRADES_YET = ", and Compass has recorded no trades yet."
#: A range that has not happened yet.
AFTER_TODAY = " That is after today."
#: A date the boxes cannot produce but a hand-made address can.
NOT_A_DATE = "'{said}' is not a date; showing today"
#: ...and a range the wrong way round, which used to be swapped without a word.
WRONG_WAY_ROUND = "the dates were the wrong way round"


def nothing_between(since: str, until: str, *, black_box_from: str = "",
                    trades_from: str = "", after_today: bool = False, unreachable: str = "") -> str:
    """What the feed says when the range holds nothing, and since when."""
    said = NOTHING_BETWEEN.format(since=since, until=until)
    if black_box_from and not unreachable:
        # "Black Box's recording begins on 1 June, and Compass's own trades on 12 June."
        said += BLACK_BOX_BEGINS.format(day=black_box_from)
        said += OUR_TRADES_BEGIN.format(day=trades_from) if trades_from else NO_TRADES_YET
    else:
        # Without a beginning to pair it with, the trades are their own sentence:
        # "...is not being read here, and Compass's own trades on 2026-06-12" said
        # nothing about the trades (audit B, finding 23).
        said += (f" Black Box's archive is on the NAS, and {unreachable}." if unreachable
                 else BLACK_BOX_NOT_READ + ".")
        said += (f" Compass's own trades begin on {trades_from}." if trades_from
                 else " Compass has recorded no trades yet.")
    return said + (AFTER_TODAY if after_today else "")

# -- the four controls --------------------------------------------------------

FROM_LABEL = "from"
TO_LABEL = "to"
SEARCH_LABEL = "search the feed: an item's name"
WORTH_LABEL = "worth at least"
#: What a search does to the range when he has not set one himself.
SEARCH_EVERY_DAY = "every recorded day"
#: What a search found, said by the count line itself - where he looks - with the
#: words he typed, exactly as typed, and the days it looked at (block 26, section 7;
#: his words of 26 September: "when i press enter i have no fucking idea weather it
#: worked or not, there is no acknowledgement").  The muted words beside the box that
#: said it before (block 19, section 6) are gone: one sentence, in one place.
SEARCH_ROWS = "{n:,} {rows_match} {q}{when}"
#: "1 row matches", "2 rows match": by ``plural`` too (block 28, section 4).
ROWS_MATCH = ("row matches", "rows match")
SEARCH_NONE = "nothing matches {q}{when}"
#: ...and while the search runs, the same line, filled in by the page as he presses Enter.
SEARCHING = "searching the feed for {q}"
#: The day before today, in the search's sentence.
YESTERDAY = "yesterday"

#: What marks a row as ours rather than Black Box's.
COMPASS_RECORD = "Compass's record"
#: ...and where such a row happened, which is not a map.
THE_TRADING_POST = "the trading post"
BY_HAND = "recorded by hand"

#: How a trade reads in the "from" column.
SOLD = "sold {quantity:,} · {each} each · {gross}, {net} after fees"
BOUGHT = "bought {quantity:,} · {each} each · {paid} paid"
ARRIVED = "picked up out of the delivery box: {quantity:,}"
LEFT = "left the account: {quantity:,}"
NO_PRICE_SAID = "{what} {quantity:,} · no price on the record"


def _day_words(day: str, now: _dt.datetime | None = None) -> str:
    """"Sunday 13 September", or "today" for the day he is looking at."""
    try:
        when = _dt.datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        return day
    if day == today(now):
        return "today"
    return f"{when:%A} {when.day} {when:%B}"


def _range_words(since: str, until: str, now: _dt.datetime | None = None) -> str:
    if since == until:
        return _day_words(since, now)
    return f"{_day_words(since, now)} to {_day_words(until, now)}"


#: The words many rows share - the times of one message, a character on a map, a magic
#: find - made once and shared by every row that says them (block 29, section 2: a day
#: of 150,000 rows is kept).  Emptied when it holds SHARED_KEPT of them.
_SHARED: dict[tuple[Any, ...], str] = {}
SHARED_KEPT = 50_000


def _shared(key: tuple[Any, ...], make: Callable[[], str]) -> str:
    found = _SHARED.get(key)
    if found is None:
        if len(_SHARED) >= SHARED_KEPT:
            _SHARED.clear()
        found = _SHARED[key] = make()
    return found


class CurrencyValues:
    """The plans' own gold value of every wallet currency (block 33, section 3a; THE list
    item 174; his words of 28 September 10:31: "the same gold value the plans give"): the
    whole ladder of each currency in the rates the plans use (graph/currency-rates.json),
    read exactly as the plans read it - ``CurrencyRate.value_of``: the first N units earn
    what the rungs say from the bottom up, marginal inside a rung, and None beyond the most
    that can be spent today (never an extrapolation, never the smallest rung times N).
    Block 32 took the smallest rung's rate times the quantity, which is the plans' value
    only inside that rung: Karma +50,000 read 109g 35s 16c where the plans say 17g 72s 27c.
    ``value_of`` walks the rungs in file order, as the plans do; no sort here, because the
    target is equality with the plans.  Coin is gold and is not here; a currency with no
    figure is not here."""

    def __init__(self, rates: Any) -> None:
        # ONE copy first: the plan-pricing thread and the exchange follower put new
        # ladders into that dict in place (graph/factory.py ensure_rates, follow_the_exchange);
        # dict(d) is one step under the GIL, walking the live dict is not.  A ladder itself
        # is replaced whole, never changed, so value_of on a held one is safe.
        held = dict(getattr(rates, "rates", None) or {})
        self.rates: dict[int, Any] = {int(cid): rate for cid, rate in held.items()
                                      if int(cid) != 1 and getattr(rate, "known", False)}
        #: What says the values moved: every known ladder's (amount, spent, value) rungs, by
        #: currency, in one hashable tuple (``graph.currencies.rungs_of``).  It changes when
        #: any rung of any currency changes or a currency gains or loses a figure; it does
        #: not change when only priced_from, worked_at or spent_prices change.
        self.mark: tuple = tuple((cid, tuple(tuple(rung) for rung in rungs_of(rate)))
                                 for cid, rate in sorted(self.rates.items()))

    def worth(self, currency_id: Any, quantity: Any) -> int | None:
        """sign(quantity) times value_of(|quantity|): a spent row below nought, as a Coin
        row is; None where no figure, or beyond the capacity."""
        rate = self.rates.get(int(currency_id or 0))
        if rate is None:
            return None
        value = rate.value_of(abs(int(quantity)))
        return None if value is None else (value if int(quantity) >= 0 else -value)

    def beyond(self, currency_id: Any, quantity: Any) -> bool:
        """More than the plans can spend today: a figure exists and |quantity| is past
        ``CurrencyRate.capacity``."""
        rate = self.rates.get(int(currency_id or 0))
        return rate is not None and abs(int(quantity)) > rate.capacity


def currency_values(rates: Any) -> CurrencyValues:
    """The plans' values of the wallet currencies (``CurrencyValues``) out of the rates
    the plans use; an empty one for no rates."""
    return CurrencyValues(rates)


def row_name(event: Event) -> str:
    """The name a row goes by - what a search is matched against."""
    return event.name or f"{event.entity_kind} {event.entity_id}"


def row_of(event: Event, verdict: Verdict, values: Any = None) -> dict[str, Any]:
    """One row of Black Box's, in the words the board uses."""
    at = event.occurred_at
    return {
        "time": _shared(("time", at), event.local_time),
        "time_full": _shared(("full", at), event.full_time),
        "day": _shared(("day", at), event.local_day),
        "icon": event.icon_url,
        "name": row_name(event),
        # A currency has no rarity, and the board draws it with no border.
        "rarity": event.rarity,
        "currency": event.entity_kind == "currency",
        "item_id": event.entity_id if event.entity_kind == "item" else None,
        # Which wallet currency, when it is one: the row names it like any
        # other thing, and is counted like any other (block 11, section 11).
        "currency_id": event.entity_id if event.entity_kind == "currency" else 0,
        "quantity": event.quantity,
        # Never nought for unknown: a thing nobody priced is not worth nothing.
        # A Coin row is worth its own amount - "+52 Coin" is 52 copper, "-487
        # Coin" minus 4 silver 87 - and another wallet currency says what it is
        # (block 14, section 3e).
        # A row that is not a drop - swapped, taken out of a piece - is not a
        # gain: no amount in the worth column (block 19, section 2).
        # A thing bought on the trading post shows what was paid (block 19, 5).
        # A wallet currency is worth what the plans say that many are worth (block 33,
        # section 3a); more than the plans can spend today has no worth, and says so.
        "worth": (verdict.worth if verdict.worth is not None
                  else None if verdict.kind in NOT_A_DROP_KINDS else _worth(event, values)),
        "worth_text": ("" if verdict.worth is not None
                       else NO_WORTH_NOT_A_DROP if verdict.kind in NOT_A_DROP_KINDS else _worth_text(event, values)),
        # The one pricing's basis, said on the row (block 24, section 1): "vendor"
        # before the coins (block 32, section 1), no buyer waiting and what sellers ask,
        # or the NOT KNOWN box for a currency beyond the plans (block 33, section 3a).
        "basis": _basis(event, verdict, values),
        "sell": (event.sell_copper if verdict.worth is None and verdict.kind not in NOT_A_DROP_KINDS
                 and event.price_basis == NO_BUYER_BASIS else None),
        "from": verdict.says or "",
        "who": _shared(("who", event.character, event.map_name),
                       lambda: " · ".join(p for p in (event.character, event.map_name) if p)),
        # A drop of Compass's own record heard while the window where he plays
        # was closed: its map in the NOT KNOWN box (block 17, section 7).
        "map_not_known": NO_MAP if map_not_known(event) else "",
        "map_not_known_why": NO_MAP_HEARD if map_not_known(event) else "",
        # Magic find at the moment of the drop: the archive's field for its rows,
        # the record's for Compass's own (block 17, section 8).
        "magic_find": getattr(event, "magic_find", None),
        "magic_find_text": (_shared(("mf", event.magic_find), lambda: f"{int(event.magic_find):,}")
                            if getattr(event, "magic_find", None) is not None else NO_MAGIC_FIND),
        "kind": verdict.kind,
        "moved": verdict.kind == KIND_MOVE,
        # Not a drop, said after the name as a move is: a gear swap (block 18, 7),
        # a thing taken out of a piece (block 19, 2).
        "not_a_drop": verdict.waiting if verdict.kind in NOT_A_DROP_KINDS else "",
        "waiting": "" if verdict.confirmed or verdict.kind != KIND_DROP else verdict.waiting,
        # Black Box's rows carry no mark: it is the record this tab is named for.
        "record": "",
        "at": event.occurred_at,
        # The event's own identity, so a row that arrives twice - once in the
        # live file and once in the copy the NAS keeps - is one row.
        "key": event.dedup_key,
    }


def _currency_worth(event: Any, values: Any) -> int | None:
    """A wallet currency's worth: what the plans say that many are worth
    (``CurrencyValues.worth``, the whole ladder); None where no figure is on record, or
    where the quantity is more than the plans can spend today."""
    if values is None or event.entity_kind != "currency":
        return None
    return values.worth(event.entity_id, event.quantity)


def _currency_beyond(event: Any, values: Any) -> bool:
    """A wallet currency with a figure whose quantity is past the ladder's capacity
    (block 33, section 3a): the NOT KNOWN box, never the smallest rung times it."""
    return values is not None and event.entity_kind == "currency" and values.beyond(event.entity_id, event.quantity)


def _worth(event: Any, values: Any = None) -> int | None:
    if event.is_coin:
        return int(event.quantity)
    if event.entity_kind == "currency":
        return _currency_worth(event, values)
    return event.worth


def _worth_text(event: Any, values: Any = None) -> str:
    if event.is_coin:
        return ""
    if event.entity_kind == "currency":
        # Just the value in gold (his words, 28 September): nothing after the coins; the
        # box's words where the plans cannot spend that many today (block 33, section 3a).
        if _currency_worth(event, values) is not None:
            return ""
        return BEYOND_THE_PLANS if _currency_beyond(event, values) else A_WALLET_CURRENCY
    if event.worth is None and event.price_basis == NO_BUYER_BASIS and event.sell_copper:
        return NO_BUYER.format(sell=format_gold(int(event.sell_copper)))
    return NOT_PRICED if event.worth is None else ""


def _basis(event: Any, verdict: Verdict, values: Any = None) -> str:
    """Which of the five ways the worth cell is drawn (block 24, section 1; block 33, 3a)."""
    if verdict.worth is not None:
        return BASIS_BUY_ORDER                       # what was paid: the coins, as ever
    if verdict.kind in NOT_A_DROP_KINDS:
        return BASIS_NOT_PRICED
    if event.is_coin:
        return BASIS_BUY_ORDER                       # a Coin row is worth its own amount
    if event.entity_kind == "currency" and _currency_worth(event, values) is not None:
        return BASIS_BUY_ORDER                       # the coins and nothing after them (block 32, 1)
    if _currency_beyond(event, values):
        return BASIS_BEYOND                          # more than the plans can spend today (block 33, 3a)
    if event.entity_kind == "item" and event.worth is not None:
        return BASIS_VENDOR if event.price_basis == VENDOR_BASIS else BASIS_BUY_ORDER
    if event.entity_kind == "item" and event.price_basis == NO_BUYER_BASIS and event.sell_copper:
        return BASIS_NO_BUYER
    return BASIS_NOT_PRICED


def sale_words(quantity: int, unit_price: int) -> str:
    """"sold 20 · 5s 22c each · 1g 04s 40c, 88s 74c after fees".

    The fees are the game's own and fixed: 5% taken when the thing was listed
    and 10% more when it sold, both off the whole sale rather than off each
    unit, which is how the trading post charges them.
    """
    gross = int(unit_price) * int(quantity)
    return SOLD.format(quantity=quantity, each=format_gold(unit_price), gross=format_gold(gross),
                       net=format_gold(net_of_a_sale(unit_price, quantity)))


def trade_row(trade: Any, item: Any = None) -> dict[str, Any]:
    """One trade of ours, as a row of the same feed.

    A sale says what it netted after the game's fees; a purchase says what was
    paid; something out of the delivery box says that is where it came from.
    """
    at = getattr(trade, "at", None)
    local = at.astimezone() if at is not None else None
    quantity = int(getattr(trade, "quantity", 0) or 0)
    each = getattr(trade, "unit_price", None)
    manual = getattr(trade, "manual_kind", None)
    is_sell = bool(getattr(trade, "is_sell", False))
    if manual == "arrived":
        says, kind = ARRIVED.format(quantity=quantity), KIND_PURCHASE
    elif manual == "left":
        says, kind = LEFT.format(quantity=quantity), KIND_SALE
    elif each is None:
        says = NO_PRICE_SAID.format(what="sold" if is_sell else "bought", quantity=quantity)
        kind = KIND_SALE if is_sell else KIND_PURCHASE
    elif is_sell:
        says, kind = sale_words(quantity, int(each)), KIND_SALE
    else:
        says = BOUGHT.format(quantity=quantity, each=format_gold(each),
                             paid=format_gold(int(each) * quantity))
        kind = KIND_PURCHASE
    worth = None if each is None else int(each) * quantity
    return {
        "time": f"{local:%H:%M:%S}" if local is not None else "?",
        "time_full": full_stamp(getattr(trade, "at", None)) if local is not None else "",
        "day": f"{local:%Y-%m-%d}" if local is not None else "",
        "icon": getattr(item, "icon", "") or "",
        "name": getattr(item, "name", "") or f"item {getattr(trade, 'item_id', '?')}",
        "rarity": getattr(item, "rarity", "") or "",
        "currency": False,
        "item_id": int(getattr(trade, "item_id", 0) or 0) or None,
        "quantity": quantity,
        "worth": worth,
        "worth_text": NOT_PRICED if worth is None else "",
        # What was paid or got: the coins, as a buy order's are drawn (block 24, 1).
        "basis": BASIS_NOT_PRICED if worth is None else BASIS_BUY_ORDER, "sell": None,
        "from": says,
        "who": THE_TRADING_POST if getattr(trade, "source", "") == "api" else BY_HAND,
        "kind": kind,
        "moved": False,
        "waiting": "",
        # The one thing that says whose record this row is.
        "record": COMPASS_RECORD,
        "at": at.isoformat() if at is not None else "",
        # Which fill this is, so a pickup that stands for it can fold it away.
        "fill": str(getattr(trade, "key", "") or ""),
        # A trade has no magic find: the column says so rather than a blank.
        "magic_find": None,
        "magic_find_text": NO_MAGIC_FIND,
    }


def under(kind: str, which: str) -> bool:
    """Whether a row of this kind belongs under this filter."""
    if which == ALL:
        return True
    return kind in UNDER.get(which, ())


def found_by(search: str, name: str, says: str = "") -> bool:
    """Whether a search finds a row: in its own name, or among the names its "it gave" words show (block 40,
    section 1b; his 150) - "Ursus Oblige" finds the 33 rows named Ursus Oblige and the Commander's Choice Chest's
    own row, "opened: it gave Ursus Oblige".  The kept days answer by the same rule (``readyday.Ready.pairs``)."""
    wanted = str(search or "").lower()
    return not wanted or wanted in str(name or "").lower() or wanted in what_it_gave(says).lower()


def matches(row: Mapping[str, Any], *, which: str = ALL, search: str = "",
            at_least: int = 0) -> bool:
    """Whether a row survives the kind, the search and the floor.

    The date range is applied before this, by only reading those days.
    """
    if not under(str(row.get("kind") or ""), which):
        return False
    if search and not found_by(search, str(row.get("name") or ""), str(row.get("from") or "")):
        return False
    if at_least > 0:
        worth = row.get("worth")
        # A thing nobody priced is not worth nothing, so it is not worth "at
        # least" anything either: a floor hides it rather than letting it past.
        if worth is None or int(worth) < at_least:
            return False
    return True


def plural(n: int, words: tuple[str, str]) -> str:
    """The one plural rule of the Drops tab's lines and headings (block 28, section 4):
    the first of ``words`` for exactly one, the second for any other number, 0 included -
    "1 drop among them", "0 drops among them", "1 row matches", "2 rows match"."""
    one, many = words
    return one if int(n) == 1 else many


def _heading(words: str, shown: int, read: int, recorded: int, drops: int,
             read_at: str = "") -> str:
    """One day's line: what is on screen, out of what was looked at, out of what
    the day holds, and when those rows were read.  The three numbers are only
    ever collapsed when they are the same, and all of them come from one read."""
    drop_word = plural(drops, DROP_WORD)
    if shown == recorded:
        said = DAY_ALL.format(day=words, recorded=recorded, drops=drops, drop_word=drop_word)
    elif read < recorded:
        said = DAY_CAPPED.format(day=words, shown=shown, read=read, recorded=recorded, drops=drops,
                                 drop_word=drop_word)
    else:
        said = DAY_SOME.format(day=words, shown=shown, recorded=recorded, drops=drops, drop_word=drop_word)
    return f"{said} · {READ_AT.format(clock=read_at)}" if read_at else said


def more_words(folded: int) -> str:
    """The fold's button: "300 more", or "108 more" when only 108 are left."""
    return MORE.format(count=f"{min(FOLD_AT, int(folded)):,}")


def folded_words(folded: int, *, is_today: bool) -> str:
    """"6,108 folded today", "7,170 folded that day"."""
    return (FOLDED_TODAY if is_today else FOLDED_THAT_DAY).format(folded=f"{int(folded):,}")


def _fold_of(rows: Sequence[Mapping[str, Any]], *, is_today: bool = False) -> dict[str, Any]:
    """How many of this day's rows are on the screen at first, and what the fold says.

    The rows themselves all travel: the fold opens 300 more in place, without
    asking the window for the day again.
    """
    more = max(0, len(rows) - FOLD_AT)
    return {"at_first": min(len(rows), FOLD_AT), "more": more,
            "more_words": more_words(more) if more else "",
            "folded_words": folded_words(more, is_today=is_today) if more else ""}


def _search_when(since: str, until: str, now: _dt.datetime | None = None, *, every_day: bool = False) -> str:
    """The days a search looked at, as its sentence says them: " today", " yesterday",
    ", Thursday 24 September", ", 24 to 26 September", ", every recorded day"."""
    if every_day:
        return f", {SEARCH_EVERY_DAY}"
    if since == until:
        if since == today(now):
            return " today"
        try:
            day = _dt.date.fromisoformat(since)
            if day == _dt.date.fromisoformat(today(now)) - _dt.timedelta(days=1):
                return f" {YESTERDAY}"
        except ValueError:
            pass
        return f", {_day_words(since, now)}"
    try:
        first, last = _dt.date.fromisoformat(since), _dt.date.fromisoformat(until)
    except ValueError:
        return f", {_range_words(since, until, now)}"
    if (first.year, first.month) == (last.year, last.month):
        return f", {first.day} to {last.day} {last:%B}"
    return f", {first.day} {first:%B} to {last.day} {last:%B}"


def count_words(*, rows: int, drops: int, since: str, until: str, now: _dt.datetime | None = None,
                present: bool = True, swapped: bool = False, bad_date: str = "", search: str = "",
                every_day: bool = False) -> str:
    """The line above the days: "6,408 shown today · 3,933 drops among them", and what
    it adds.  Written here alone - by the whole tab's build and by the answer that
    appends what landed, so the line moves with every append (block 24, section 7),
    on every view: one day, several, or a search across every recorded day (block 26,
    section 7).  With a search it says what was searched and what was found: "76 rows
    match karmic retribution, 24 to 26 September"."""
    if search:
        when = _search_when(since, until, now, every_day=every_day)
        said = (SEARCH_NONE.format(q=search, when=when) if not rows else
                SEARCH_ROWS.format(n=rows, rows_match=plural(rows, ROWS_MATCH), q=search, when=when))
    else:
        said = COUNT.format(rows=rows, when=_range_words(since, until, now), drops=drops,
                            drop_word=plural(drops, DROP_WORD))
    return (said
            + ("" if present else f" · {MISSING}")
            # A range given the wrong way round used to be swapped in
            # silence, so the answer was about a range he never asked for.
            + (f" · {WRONG_WAY_ROUND}" if swapped else "")
            + (f" · {NOT_A_DATE.format(said=bad_date)}" if bad_date else ""))


def day_heading(day: str, *, shown: int, read: int, recorded: int, drops: int,
                read_at: str = "", now: _dt.datetime | None = None) -> str:
    """One day's heading, for a poll that has just put new rows on it.

    The same words the whole tab is built with: a page that wrote its own
    heading would be a page writing words, which none of them do.
    """
    return _heading(_day_words(day, now), shown, read, recorded, drops, read_at=read_at)


def recorded_on(counted: int | None, verdicts: Sequence[tuple[Event, Verdict]],
                mine: Sequence[Mapping[str, Any]] = ()) -> int:
    """A day's "recorded" number - ONE definition, in one place (block 25, section 4): the
    day's events (the archive's count of the day taken with its read and the record's own
    rows beyond it; the events read, where there is no count), less the rows folded into
    another row, and the day's own trades its rows do not stand for (``mine``).  Worked out
    from the day's own read alone, so it is the same whatever else the window shows or is
    doing: the page's poll for a past day used to head it with a second sum of its own that
    took nothing folded out - 17 September read "8,086 recorded" where the tab said 7,470
    (the check of block 24, Finding 6)."""
    folded = sum(1 for _, verdict in verdicts if verdict.kind == KIND_FOLDED)
    events = int(counted) if counted is not None else len(verdicts)
    return events - folded + len(mine)


def build(feed: Sequence[tuple[str, Sequence[tuple[Event, Verdict]]]] = (), *,
          since: str = "", until: str = "", which: str = ALL, search: str = "",
          at_least: int = 0, trades: Sequence[Mapping[str, Any]] = (),
          now: _dt.datetime | None = None, recorded_by_day: Mapping[str, int] | None = None,
          read_at_by_day: Mapping[str, str] | None = None,
          present: bool = True, searched_every_day: bool = False,
          archive_path: Any = "", black_box_from: str = "", trades_from: str = "",
          swapped: bool = False, bad_date: str = "", unreachable: str = "",
          live: bool = False, assembled: MutableMapping[str, tuple[Any, list[dict[str, Any]]]] | None = None,
          built_from: Mapping[str, Any] | None = None,
          values: Any = None, ready: Mapping[str, Any] | None = None,
          prices: Mapping[int, Any] | None = None) -> dict[str, Any]:
    """The whole screen for a range of days and the four controls.

    ``feed`` is each day in the range with what Black Box recorded that day,
    newest day first.  ``trades`` are our own rows, already built, and each is
    folded into the day it happened on.

    ``assembled`` holds a day's rows as they were put together, by what they were built
    from (``built_from``, per day, and the mark of the plans' values its currency rows
    were worth by - ``CurrencyValues.mark``): a past day whose reading has not moved is
    not assembled again (block 22, section 4) - 47,812 rows of 16 to 24
    September took 1.7 s on every call - and the filters, the search and the
    floor still run over every row.  A day ``built_from`` does not name (today)
    is assembled every time.  ``values``: the plans' values of the wallet currencies
    (``CurrencyValues``) the rows are worth by.

    ``ready`` (block 34, section 8): past days kept ready (``readyday.Ready``), by day - only the rows the
    kind and the search keep are read, each priced again from ``prices`` (the newest read, one for the
    whole search) and made a row as ever; the day's counts are the ones it was kept with.
    """
    since = since or today(now)
    until = until or since
    counted = dict(recorded_by_day or {})
    ours: dict[str, list[dict[str, Any]]] = {}
    for row in trades:
        day = str(row.get("day") or "")
        if since <= day <= until:
            ours.setdefault(day, []).append(dict(row))

    days: list[dict[str, Any]] = []
    shown_total = drops_total = 0
    # The ledger's trade rows a pickup or a collected sale stands for, and the
    # coin rows a fill cost, are not shown again (block 19, section 5) - folded by
    # the rows of their own day, so a day reads the same alone and among others
    # (block 25, section 4).
    folds_of = {day: ({key for _, verdict in verdicts for key in verdict.folds}
                      if (ready or {}).get(day) is None else set(ready[day].folds)) for day, verdicts in feed}
    for day in list(ours):
        ours[day] = [row for row in ours[day] if not (row.get("fill") and row["fill"] in folds_of.get(day, ()))]
    for day, verdicts in feed:
        kept_ready = (ready or {}).get(day)
        mark = (built_from or {}).get(day)
        held = assembled.get(day) if assembled is not None and mark is not None else None
        if kept_ready is not None:
            # Only the rows the kind and the search keep, priced again from the newest prices read.
            from ..readyday import repriced

            rows = [row_of(repriced(event, prices or {}), verdict, values)
                    for event, verdict in kept_ready.pairs(lambda kind: under(kind, which), search)]
            looked_at = kept_ready.read
        elif held is not None and held[0] == mark:
            rows = list(held[1])
            looked_at = len(rows)
        else:
            rows = [row_of(event, verdict, values) for event, verdict in verdicts if verdict.kind != KIND_FOLDED]
            looked_at = len(rows)
            if assembled is not None and mark is not None:
                assembled[day] = (mark, list(rows))
        mine = ours.pop(day, [])
        rows.extend(mine)
        looked_at += len(mine)
        rows.sort(key=lambda r: str(r.get("at") or ""), reverse=True)
        kept = [r for r in rows if matches(r, which=which, search=search, at_least=at_least)]
        if not kept:
            continue                                 # a day with nothing in it needs no heading
        drops = sum(1 for r in kept if r["kind"] == KIND_DROP)
        # What the day holds is both records together: counting only Black Box's
        # would put "719 of 706 recorded" on a day nothing was filtered out of.
        recorded = (recorded_on(counted.get(day), verdicts, mine) if kept_ready is None else
                    (int(counted[day]) if counted.get(day) is not None else kept_ready.read + kept_ready.folded)
                    - kept_ready.folded + len(mine))
        shown_total += len(kept)
        drops_total += drops
        words = _day_words(day, now)
        days.append({
            "day": day, "words": words, "rows": kept, "shown": len(kept),
            "recorded": recorded, "read": looked_at, "drops": drops,
            "heading": _heading(words, len(kept), looked_at, recorded, drops,
                                read_at=str((read_at_by_day or {}).get(day) or "")),
            "read_at": str((read_at_by_day or {}).get(day) or ""),
            **_fold_of(kept, is_today=day == today(now)),
        })
    # A trade on a day Black Box recorded nothing still happened.
    for day in sorted(ours, reverse=True):
        rows = sorted(ours[day], key=lambda r: str(r.get("at") or ""), reverse=True)
        kept = [r for r in rows if matches(r, which=which, search=search, at_least=at_least)]
        if not kept:
            continue
        shown_total += len(kept)
        words = _day_words(day, now)
        # Its "recorded" is the one sum too (block 26, section 8): no events, its own
        # trades - never a second way of counting beside recorded_on.
        recorded = recorded_on(counted.get(day), (), rows)
        days.append({"day": day, "words": words, "rows": kept, "shown": len(kept),
                     "recorded": recorded, "read": len(rows), "drops": 0,
                     "heading": _heading(words, len(kept), len(rows), recorded, 0),
                     **_fold_of(kept, is_today=day == today(now))})
    days.sort(key=lambda d: d["day"], reverse=True)

    return {
        "title": TITLE, "subline": subline(archive_path, live),
        # Whether this PC's own rows are coming off Black Box's live file: what
        # tells the page to keep asking for the ones that land while he reads.
        "live": bool(live), "every_seconds": LIVE_EVERY_SECONDS if live else 0,
        "filters": [{"key": name, "label": name, "on": name == which} for name in FILTERS],
        "columns": [{"key": key, "label": label} for key, label in COLUMNS],
        "since": since, "until": until, "from_label": FROM_LABEL, "to_label": TO_LABEL,
        "search": search, "search_label": SEARCH_LABEL,
        "at_least": at_least, "worth_label": WORTH_LABEL,
        "searched": SEARCH_EVERY_DAY if searched_every_day else "",
        "which": which,
        "range_words": _range_words(since, until, now),
        "count": count_words(rows=shown_total, drops=drops_total, since=since, until=until, now=now,
                             present=present, swapped=swapped, bad_date=bad_date, search=search,
                             every_day=searched_every_day),
        # What the count line says while a search runs: the page puts his words in.
        "searching": SEARCHING,
        # The fold and the tick box, in the tab's words (block 24, section 7).
        "fold_at": FOLD_AT, "more_word": MORE, "folded_today": FOLDED_TODAY,
        "folded_that_day": FOLDED_THAT_DAY, "use_these_dates": USE_THESE_DATES, "today": today(now),
        # Each row once, inside its day: the same rows again, flat, doubled the
        # answer (10,037,630 bytes for his 6,313 rows of 25 September) and nothing
        # read them (block 24, section 4).
        "days": days, "shown": shown_total, "drops": drops_total,
        "record_mark": COMPASS_RECORD, "moved_says": MOVED, "vendor_mark": VENDOR_MARK,
        "copy_chip": COPY_CHIP, "copy_chip_title": COPY_CHIP_TITLE,
        # Nothing to show at all is a different thing from one record missing:
        # with Black Box unreachable the rows Compass has are still shown, under
        # the sentence that says which half is gone.  And an empty range says
        # what is not there and since when, rather than only that it is empty.
        "empty": ("" if shown_total else
                  (NOTHING_MATCHES if (search or at_least or which != ALL)
                   else nothing_between(since, until, black_box_from=black_box_from,
                                        trades_from=trades_from,
                                        after_today=since > today(now), unreachable=unreachable))),
        # A NAS that does not answer is said as that, with when it was last read;
        # the rows read before it stopped are still the rows shown.
        "none": "" if present else ((unreachable[0].upper() + unreachable[1:] + ".") if unreachable
                                    else NO_ARCHIVE),
    }


def waiting(words: str, *, since: str = "", until: str = "", which: str = ALL, search: str = "",
            at_least: int = 0, now: _dt.datetime | None = None, archive_path: Any = "",
            live: bool = False) -> dict[str, Any]:
    """The whole tab while no day can be built yet - the window is still reading the
    data a day is judged by (block 25, section 1): the controls as ever, and where
    the count and the rows go, the plans' waiting words (``words``).  ``working``
    tells the page to ask again in a moment."""
    said = build((), since=since, until=until, which=which, search=search, at_least=at_least, now=now,
                 archive_path=archive_path, live=live)
    said.update({"count": words, "empty": "", "none": words, "working": True, "days": [], "shown": 0,
                 "drops": 0})
    return said


__all__ = ["SUBLINE_LIVE", "SUBLINE_SWITCH", "COPY_CHIP", "COPY_CHIP_TITLE", "day_heading", "build", "row_of",
           "row_name", "waiting",
           "recorded_on", "trade_row", "sale_words", "under", "matches", "subline",
           "source_words", "TITLE", "SUBLINE", "SUBLINE_WHAT", "SUBLINE_WHERE", "ON_THE_NAS",
           "ON_THIS_PC", "MISSING", "nothing_between", "NOTHING_BETWEEN", "BLACK_BOX_BEGINS",
           "OUR_TRADES_BEGIN", "AFTER_TODAY", "NOT_A_DATE", "WRONG_WAY_ROUND",
           "FILTERS", "COLUMNS", "UNDER", "ALL", "DROPS", "SALES", "COINS", "NOT_PRICED",
           "BASIS_BUY_ORDER", "BASIS_VENDOR", "BASIS_NO_BUYER", "BASIS_NOT_PRICED", "BASIS_BEYOND", "VENDOR_MARK",
           "NO_BUYER", "BEYOND_THE_PLANS", "CurrencyValues",
           "COUNT", "DAY_ALL", "DAY_SOME", "DAY_CAPPED", "READ_AT", "NO_ARCHIVE", "NOTHING_MATCHES", "COMPASS_RECORD",
           "FOLD_AT", "MORE", "FOLDED_TODAY", "FOLDED_THAT_DAY", "USE_THESE_DATES", "more_words", "folded_words",
           "count_words",
           "THE_TRADING_POST", "BY_HAND", "FROM_LABEL", "TO_LABEL", "SEARCH_LABEL",
           "WORTH_LABEL", "SEARCH_EVERY_DAY", "SEARCH_ROWS", "ROWS_MATCH", "SEARCH_NONE", "DROP_WORD", "plural", "SEARCHING", "YESTERDAY", "SOLD", "BOUGHT", "ARRIVED", "LEFT"]
