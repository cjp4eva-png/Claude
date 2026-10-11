"""The plan: every requirement of a goal, resolved to a step he can go and do.

One line per thing he must act on.  The line says what state it is in, what kind
of doing it is, what it is, how many are needed, how many he holds account-wide,
what the rest costs in the currency it is actually paid in, how long it takes,
and how, where and with whom it is done.

Three sources feed it and no others:

* the cost model, which already knows how to buy, craft, forge and redeem a
  thing, what the account holds, which crafts are limited to so many a day, who
  has the discipline and where the vendor stands;
* the requirement walk, which knows what a collection or an achievement asks for;
* the earned-by-playing table, for the things no database can answer - a reward
  track, world completion - where the owner's own knowledge is the source.

Where none of the three can answer, the line says so in those words.  It never
says "not done" and never shows a zero it has invented.

**Time.**  Only four kinds of time are ever shown:

1. a wait set by arithmetic - so many a day, so many crafts a day, a weekly
   reset - counted across the whole plan;
2. an activity of known length, from the earned-by-playing table, as "about N h";
3. open-ended earning, at the owner's own measured pace;
4. the game's own clock, for a step that waits for a meta or a timed boss:
   "next at 22:30", or "on now" while its window is open - read off the
   schedule and never off a clock of ours.
   (Added 2026-09-14 with the event work; the first three were the rule before.)

There is no fifth kind.  When a step is open-ended and his pace has not been
measured, the line says the pace is not measured yet rather than guessing.
"""

from __future__ import annotations

from ..words import counted

import datetime as _dt
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from ..account import ON_ITS_WAY_WORDS
from ..graph.model import Item, Step, format_gold, ingredients_words
from ..graph.valuation import CostResult, Graph
from ..sources.estreya import next_window, where_words
from ..sources.wiki_acquisition import cap_from as _cap_from, shorten as _shorten
from . import ways as _ways
from ..forge import (FORGE_WHERE, any_clause_names_a_forge, forge_waypoint,
                     names_a_forge)
from .earned import Earned, EarnedTable
from .model import Project

#: What a line says when the project's switch, not the cheapest price, chose
#: the way it is planned with.
PLANNED_FOR_SPEED = "the quickest way that fits, because this project is planned for speed"

#: The states, in the order the plan is read.
#: What each word means, decided by the owner on 2026-09-12:
#:   BLOCKED - shut by something outside the plan: a festival that is off, a
#:             gate he has not met, an item nobody can get.
#:   READY   - he can do it today, with whatever clock it carries.  An earn step
#:             he can start this afternoon is READY, not WAITING, however long
#:             it runs.
#:   WAITING - an input of this plan is not done yet.
READY, WAITING, BLOCKED, DONE = "READY", "WAITING", "BLOCKED", "DONE"
#: The fifth state, decided by him on 20 September ("AGREED"): BLOCKED means
#: only that the game stops him today and the row says what opens it; when
#: Compass simply has no way on record the row says NOT KNOWN, in its own
#: colour and counted in its own box, so "Blocked 0" can never sit above a row
#: nobody knows how to get (block 11, section 2).
NOT_KNOWN = "NOT KNOWN"

#: Two more kinds of row, from the ways gw2.app's pages know: something made by
#: double-clicking or charging it, and somewhere he goes (block 11, section 1).
COMBINE, VISIT = "combine", "visit"

#: The one sentence that says Compass does not know, from the one place that may
#: say it (block 11, section 1).
from ..everywhere import (HERO_POINTS_UNCHECKABLE, NOT_KNOWN_HOW, NOT_KNOWN_META,  # noqa: E402 - the words
                          NOT_KNOWN_NEEDS, NOT_KNOWN_ORDINARY, NOT_KNOWN_REGION, NOT_KNOWN_ROW,
                          NOT_KNOWN_TRACK, NOT_KNOWN_UNLOCK, ONLY_BUYING, OPEN, NO_TIME)
# Its own name here: this module's NOT_PRICED is the "not priced: {why}" pattern,
# and the same name twice made a collection row with no price say "not priced:
# not priced: {why}" - 36 rows of block 14's eight-plan sweep, none of his two
# plans; found by the full suite at the end of block 14.
from ..everywhere import NOT_PRICED as NOTHING_PRICES_IT  # noqa: E402

#: The kinds of doing.  A project is a statement of intent to *make* the thing,
#: so its own line is always one of the making kinds; buying belongs to the
#: sub-steps, where it is often the sensible way to get an ingredient.
BUY, CRAFT, EARN, FORGE, COLLECT = "buy", "craft", "earn", "forge", "collect"
#: An input he already holds enough of.  Not work, and not a purchase either:
#: the units are simply his, and this project has them.
HAVE = "have"

#: Which node speaks for a thing when several do: the one that actually obtains
#: the rest of it.  A node that reports what he already holds knows no route,
#: and a line wearing its kind reads "have" over a shortfall it cannot fill.
_OBTAINS: Mapping[str, int] = {
    "craft": 0, "forge": 0, "tp_buy": 1, "vendor_buy": 1, "redeem": 1, "gem": 1,
    "open": 2, "salvage": 2, "salvage_held": 2, "use": 2, "currency": 3,
    "unknown": 8, "owned": 9,
}

def _is_a_loop(step: Any) -> bool:
    """Whether this child is the cost model saying "that way runs in a circle".

    It is left in the tree as an explanation, not as work: walking it counted
    the thing a second time, and his Perfect Mist Core read "need 2" the moment
    a combine's inputs became steps (block 11, section 1).
    """
    return step.kind == "unknown" and "a loop" in str(step.note or "")


#: Steps whose inputs are themselves steps.  A vendor's price is walked as well
#: as a recipe's: 250 Orrian Pearls is a thing he has to get.
DESCEND_INTO: frozenset[str] = frozenset(
    {"craft", "forge", "open", "salvage", "redeem", "use", "vendor_buy",
     # The ways gw2.app's own pages know: four Mist Core Fragments are a step
     # of his just as much as 250 Orrian Pearls (block 11, section 1).
     "combine", "visit"})

#: What counts as simply buying the finished thing.  If this is what the cost
#: model picks for the goal itself, the plan takes the making route instead and
#: shows this as a comparison: if buying were the answer he would have opened
#: the trading post, not started a project.
BUYING_IT_OUTRIGHT: frozenset[str] = frozenset({"tp_buy"})

#: The cost model's own kinds, mapped onto the kinds the screen shows.
KIND_OF: Mapping[str, str] = {
    "owned": HAVE,
    "tp_buy": BUY, "vendor_buy": BUY, "currency": BUY, "redeem": BUY, "gem": BUY,
    "craft": CRAFT,
    "forge": FORGE,
    # The ways gw2.app's pages know and no recipe table holds (block 11, s. 1).
    "combine": COMBINE, "visit": VISIT,
    "open": EARN, "salvage": EARN, "salvage_held": EARN, "use": EARN,
}

#: What the requirement walk calls a step, mapped the same way.  These are the
#: things no cost model knows about: a collection, a story chapter, a mastery.
WALK_KIND_OF: Mapping[str, str] = {
    "achievement": COLLECT, "skin": COLLECT, "item": EARN,
    "mastery": EARN, "story": EARN, "hero_point": EARN, "text": EARN,
}

#: How many lines the panel shows before "show all N".  Nothing scrolls inside
#: the panel: the rest fold.
SHOWN = 10

#: What a line is worth in the order: lowest first.  The owner's order, decided
#: 2026-09-12.  Start-now sits above all of it as the single exception; BLOCKED
#: is the bad news and is short; READY is what he can do today, and is what the
#: ten visible lines should be; WAITING is everything whose inputs are not done,
#: with the goal's own line last of them; DONE is the record of what is behind
#: him.
STATE_ORDER: Mapping[str, int] = {BLOCKED: 1, NOT_KNOWN: 2, READY: 3, WAITING: 4, DONE: 5}


@dataclass(frozen=True)
class Column:
    """One column of the plan, named and sized once."""

    key: str
    label: str
    #: The width from the owner's design, as CSS.  Kept here rather than in the
    #: stylesheet so the screen, the printed plan and the tests cannot drift.
    width: str
    #: Numbers are set in the tabular figures and pushed right.
    numeric: bool = False


#: One shared column list, in the order and at the widths of the design session.
#: The screen, the printed plan and the tests all take their headers from here
#: and nowhere else.
COLUMNS: tuple[Column, ...] = (
    # 104px, not 84: NOT KNOWN is the longest of the five and it reads on one
    # line (block 11, section 2, and the picture's own page 1).
    Column("state", "", "104px"),         # the chip carries the word; the header is blank
    Column("kind", "kind", "70px"),
    Column("step", "step", "1 1 300px"),
    Column("need", "need", "60px", numeric=True),
    Column("have", "have", "60px", numeric=True),
    Column("get", "to get the rest", "120px"),
    Column("time", "time", "100px"),
    Column("how", "how, where, who", "1.5 1 260px"),
    Column("marked", "marked done by", "190px"),
)

#: Where to learn a discipline nobody on the account has.  Linked, never pulled:
#: it is somebody else's guide and it is not data.
CRAFTING_GUIDE = "https://gw2crafts.net"

#: The disciplines, as the guide names them in its own addresses.
GUIDE_PATH: Mapping[str, str] = {
    "armorsmith": "armorsmith", "artificer": "artificer", "chef": "chef",
    "huntsman": "huntsman", "jeweler": "jeweler", "leatherworker": "leatherworker",
    "scribe": "scribe", "tailor": "tailor", "weaponsmith": "weaponsmith",
}

#: How much of the wiki's own words a line shows.  Cut at a sentence end.
PROSE_ON_A_LINE = 240

#: How the wiki leads into what opens a collection.  The row keeps what comes
#: after the lead-in, as Compass's own short words; the whole sentence stays
#: behind the row's "i" (block 13, section 1a).  Measured on all 58 sentences
#: the unlock load holds (20 September): these are the ways they begin.
_UNLOCK_LEAD_INS = (
    # "To unlock this collection, you need to loot ..." / "To Unlock: Complete ..."
    re.compile(r"^to unlock(?:\s+(?:this|the|it)(?:\s+(?:collection|achievement))?)?\s*[,:]\s*"
               r"(?:you\s+(?:need\s+to|must|have\s+to)\s+(?:first\s+)?)?", re.I),
    # "Actually, you need to craft Unbound ..." / "You must first ..."
    re.compile(r"^you\s+(?:need\s+to|must|have\s+to)\s+(?:first\s+)?", re.I),
    # "This collection is unlocked by ..." / "It is unlocked after ..." /
    # "The achievement is initially hidden and can be unlocked by ..."
    re.compile(r"^(?:(?:the|this)\s+(?:collection|achievement)(?:\s+itself)?|it)\s+is"
               r"(?:\s+initially\s+hidden\s+and)?(?:\s+can\s+be)?\s+unlocked\b", re.I),
    # "Missing Brood is an Inner Nayos: Citadel of Zakiros achievement, unlocked after ..."
    # / "... achievement that requires items from ..., and can be unlocked by Kelvei ..."
    re.compile(r"^.{1,120}?\s+is\s+an?\s+[^.]{1,120}?\bachievement\b(?:[^.]{1,200}?,?\s+and)?,?"
               r"(?:\s+that(?:\s+is)?)?(?:\s+can\s+be)?\s+unlocked\b", re.I),
)
#: The wiki correcting the game's own instruction text before it says what to do.
_CORRECTING = re.compile(r"^(?:actually|in fact),\s*", re.I)
#: After "unlocked": where in the game, and a "by" or "upon" before a doing-word,
#: which the short words do without ("consuming a Bandit Combat Journal").
_AFTER_UNLOCKED = re.compile(r"^\s*(?:in\s+the\s+collections\s+tab\s+)?(?:(?:by|upon)\s+(?=\w+ing\b))?",
                             re.I)
#: What the wiki adds about the reward, which is not about the lock.
_UNLOCK_TAIL = re.compile(r",?\s+and\s+upon\s+completion\b.*$", re.I | re.S)
_SENTENCES = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'“])")


def what_unlocks_in_short(sentence: str) -> str:
    """What opens a collection, in Compass's own short words (block 13, 1a).

    The wiki's sentence, already cleaned of its markup, with its lead-in cut
    off and its first letter lowered: "To unlock this collection, you need to
    loot a victory chest from any of the available Raid encounters." reads
    "loot a victory chest from any of the available Raid encounters".  The
    first sentence that begins a way the wiki is known to begin wins; where
    none does, the whole is carried as the wiki wrote it - never a blanket.
    """
    whole = re.sub(r"\s+", " ", str(sentence or "")).strip()
    for one in _SENTENCES.split(whole):
        said = _CORRECTING.sub("", one.strip())
        for lead_in in _UNLOCK_LEAD_INS:
            cut = lead_in.match(said)
            if cut is None:
                continue
            rest = said[cut.end():]
            if lead_in is not _UNLOCK_LEAD_INS[0] and lead_in is not _UNLOCK_LEAD_INS[1]:
                rest = _AFTER_UNLOCKED.sub("", rest, count=1)
            rest = _UNLOCK_TAIL.sub("", rest).strip().rstrip(" .;")
            if not rest:
                continue
            if rest[:1].isupper() and rest[1:2].islower():
                rest = rest[:1].lower() + rest[1:]
            return _no_full_stop(_shorten(rest, PROSE_ON_A_LINE))
    return _no_full_stop(_shorten(whole.rstrip(" ;"), PROSE_ON_A_LINE))


def _no_full_stop(said: str) -> str:
    """A row's words end without a full stop - but a cut keeps its "..."."""
    said = said.rstrip(" ;")
    return said if said.endswith("...") else said.rstrip(" .")


#: A meta nobody can put a clock on, in Compass's own words; the wiki's
#: sentence about it is behind the row's "i" (the page he approved; 6c, 6d).
NO_TIMER_WORDS = "no timer: players start it by doing events there"

SEEN_BY_THE_API = "seen by the API"


def _the_api_counts_it(line: "Line", step: "Step | None" = None) -> bool:
    """Whether the API can count the thing this line is about.

    An item is counted wherever it sits - bank, bags, shared slots, material
    storage - and a currency is counted in the wallet.  What the API cannot see
    is the *doing*: it never knows he spent an evening in World versus World.
    But the plan does not ask him whether he played; it asks whether he has the
    thing, and for anything with an id or a wallet slot the answer is already on
    the screen in the have column.  The owner's tick belongs only where the API
    can see nothing of the step at all.
    """
    if line.item_id is not None:
        return True
    kind = getattr(step, "kind", "") if step is not None else line.source
    return kind == "currency" or line.source == "currency"
NOT_MEASURED = "pace not measured yet"
CHECK_IN_GAME = "check in game"


@dataclass
class Line:
    """One row of the plan."""

    state: str
    kind: str
    step: str
    need: int
    have: int
    item_id: int | None = None
    achievement_id: int | None = None
    #: The game's own picture for what this row names, and its rarity, so every
    #: screen that shows the row draws the same icon with the same border
    #: (block 11, section 11).  Empty where the game gives no picture.
    icon: str = ""
    rarity: str = ""
    #: Set instead of item_id when the row names a wallet currency: 35,000
    #: Karma is a thing on the screen like any other, and its picture is the
    #: wallet's own.
    currency_id: int = 0
    #: What the rest costs, in the currency it is paid in.  Never converted.
    get: str = f"not priced: {NOTHING_PRICES_IT}"
    get_copper: int | None = None
    #: The part of ``get_copper`` a vendor takes in coin (block 14, section 4c):
    #: Icy Runestone's 96g, bought from Grandmaster Craftsman Hobbs.
    to_vendors: int = 0
    time: str = ""
    #: How, where and who: vendor and map with a waypoint chat code, or the
    #: discipline and the character who has it.
    how: str = ""
    #: Set when this line is the longest lead time in the plan.
    start_now_days: int = 0
    #: Set when this line waits for a clock rather than for days: a meta or a
    #: timed boss whose next window is within the hour.  "22:30", his own time.
    start_now_at: str = ""
    #: Set when something stops this line; the words say how to unblock it.
    unblock: str = ""
    #: Whether the Item screen has other ways of getting this.
    other_ways: bool = False
    #: How many of this the owner has pinned to this project.
    pinned: int = 0
    #: What this line says about his pile: who has these units reserved, and how
    #: many are left over.  Kept apart from ``how`` because several branches
    #: below rewrite ``how`` whole - the earned-by-playing table did, and the
    #: reservation went with it (block 11, section 2) - and this sentence is
    #: about the pile, not about the road.
    reserved_note: str = ""
    #: Who says it is done: the API, or the owner, or nobody yet.
    marked: str = ""
    #: True when the owner may tick this himself, because the API cannot see it.
    can_tick: bool = False
    #: When he ticked it, if he has.
    said_done_at: str = ""
    #: True when this rests on an earned-by-playing row he has not confirmed.
    unconfirmed: bool = False
    #: Days of waiting this line contributes, and seconds of playing.
    lead_days: int = 0
    play_seconds: int = 0
    #: Where the line came from, for the printed plan and for the tests.
    source: str = ""
    #: The steps that have to be done before this one.
    needs: list[str] = field(default_factory=list)
    #: Steps of this plan it waits on without being made of them: Astralaria
    #: Vol. 4 is sold only after The Mechanism is crafted, and costs its own 80c
    #: (block 17, section 2).  A wait, never an ingredient: the money leaves it
    #: alone, so the row keeps its own price and "left to spend" counts it.
    waits_on: list[str] = field(default_factory=list)
    #: The hover of the row's money, where it waits on a step: whose wait, and
    #: that the price shown is its own.
    get_hover: str = ""
    #: This step's own wait plus the longest chain of waits beneath it.  A
    #: sixteen-day farm behind a story chapter is sixteen days after it, not now.
    chain_days: int = 0
    #: What sets that chain, when something below this line does.
    chain_from: str = ""
    #: The days this row shows in its time ("4 d") because the rest of it comes
    #: one a day from a map's chest.  The TIME LEFT box reads this very number
    #: rather than working the wait out a second way (block 13, section 1b).
    days_waiting: int = 0
    #: Set on the step to start today, when it is not the long one itself.
    start_now_because: str = ""
    #: Which other projects are holding units of this, so the line can name them
    #: and offer the one-click unpin.
    taken_by: list[dict[str, Any]] = field(default_factory=list)
    #: Waypoint chat codes from the note, kept apart so the screen can make them
    #: the same copyable chip every other screen uses.
    waypoints: list[str] = field(default_factory=list)
    #: The collection this line is one part of.  Parts sit under their
    #: collection and travel with it wherever the order puts it.
    group: str = ""
    #: True when this line is a collection with its parts listed beneath it.
    heading: bool = False
    #: Set when this line rests on a recipe the owner told Compass himself:
    #: "you told me · 13 September", or "forged on 13 September at 14:20, you
    #: confirmed".  A recipe of his is never shown as the wiki's.
    told_by: str = ""
    #: The meta whose daily chest this row's thing comes out of, when it next
    #: runs (an ISO time, his own screens turn it into his clock), where to go,
    #: and whether today's chest is already taken.  The Command Center's
    #: Appointments read these rather than matching words (block 11, section 6).
    meta: str = ""
    meta_at: str = ""
    meta_waypoint: str = ""
    chest_taken: bool = False
    #: The meta has no timer at all: players start it (block 12, section 6d).
    meta_no_timer: bool = False
    #: The rest of the explanation, behind the row's hover icon: the sentences
    #: that would not fit on the line and that he does not need every time he
    #: reads it (block 11, section 3).
    explain: str = ""
    #: Set when the wiki or the addon now list a different recipe for the same
    #: thing: the sentence that says so.  His recipe is still the one planned
    #: with; this only asks him to decide.
    disagrees: str = ""
    #: Set when nothing anywhere knows how this is made - not the wiki, not the
    #: addon database, and not him.  The only line that offers "record how it is
    #: made", because on every other line a recipe is already on record.
    no_recipe: bool = False
    #: What the drop feed has seen of this thing, and whether the account's own
    #: reads have agreed yet: "seen in game 02:00 · confirmed by the API 02:10".
    #: It never moves the have column - the API stays the truth about what he
    #: holds, and this says only what was seen and when.
    seen_in_game: str = ""
    #: The ways of getting the rest of this, for the line's own fold: what
    #: Compass is doing and the vendors who sell it, with what each would cost
    #: and how long it would take.  Empty where there is only one way, because a
    #: fold that opens onto a single row wasted the click that opened it.
    ways: list[dict[str, Any]] = field(default_factory=list)

    @property
    def short(self) -> int:
        return max(0, self.need - self.have)

    def cells(self) -> dict[str, str]:
        """The line as the shared columns, in words."""
        how = self.how
        # Whose recipe it is, and whether anybody disagrees, read as part of the
        # how-where-who: on the screen both are chips, and the printed plan must
        # say the same things in the same order.
        if self.told_by:
            how = f"{how} [{self.told_by}]".strip()
        if self.seen_in_game:
            how = f"{how} [{self.seen_in_game}]".strip()
        if self.disagrees:
            how = f"{how} {self.disagrees} · {CHECK_IN_GAME}".strip()
        return {
            "state": self.state, "kind": self.kind, "step": self.step,
            "need": f"{self.need:,}", "have": f"{self.have:,}",
            "get": self.get, "time": self.time, "how": how,
            "marked": self.marked or ("I did this in game" if self.can_tick else ""),
        }


@dataclass
class Summary:
    """The four boxes above the plan."""

    steps_done: int = 0
    steps_total: int = 0
    #: Gold still to pay, over the cheapest routes, after what he holds.
    left_to_spend: int | None = None
    left_to_spend_unknown: int = 0        # lines whose cost could not be priced
    #: ...of them, the two kinds counted apart (block 51, section 2; block 52, section 2): paid in
    #: something other than gold (their get words name it), and nothing prices ("not priced: <why>").
    left_to_spend_other: int = 0
    left_to_spend_not_priced: int = 0
    #: How much of left_to_spend goes to vendors, in coin (block 14, section 4c).
    to_vendors: int = 0
    #: What the waiting is, and what sets it.
    days_left: int = 0
    days_set_by: str = ""
    play_seconds: int = 0
    play_unmeasured: int = 0              # steps whose length nobody has measured
    blocked: int = 0
    blocked_first: str = ""
    #: The rows nobody knows a way to, counted apart from the blocked ones.
    not_known: int = 0
    not_known_first: str = ""

    @property
    def fraction(self) -> float:
        return (self.steps_done / self.steps_total) if self.steps_total else 0.0

    def progress_text(self) -> str:
        return f"{self.steps_done:,} of {self.steps_total:,} steps"

    def spend_text(self) -> str:
        if self.left_to_spend is None:
            return "not priced: nothing on this plan has a gold figure"
        if not self.left_to_spend:
            return "nothing"          # "0c" reads as a price; this is no price
        return format_gold(self.left_to_spend)

    def vendors_text(self) -> str:
        """"96g of it to vendors" - and nothing at all when no vendor takes gold."""
        return f"{_coin(self.to_vendors)} of it to vendors" if self.to_vendors else ""

    def unpriced_words(self) -> str:
        """The steps "left to spend" has no gold figure for, the two kinds counted apart: "4 steps are paid in
        something other than gold" and/or "1 step could not be priced", joined by " and "; "" when there are none.

        One set of words for the note under the table, the "Left to spend" box's grey line and the phone's plan
        answers (block 52, section 2): the box and the phone called every such step "not priced" beside a note
        that said they are paid in something other than gold.
        """
        parts = []
        other, none = self.left_to_spend_other, self.left_to_spend_not_priced
        if other:
            parts.append(f"{other:,} step{'' if other == 1 else 's'} {'is' if other == 1 else 'are'} "
                         f"paid in something other than gold")
        if none:
            parts.append(f"{none:,} step{'' if none == 1 else 's'} could not be priced")
        return " and ".join(parts)

    def time_text(self) -> str:
        parts = []
        if self.days_left:
            # "1 day", never "1 days" (seen on Ad Infinitum in block 13's sweep).
            parts.append(f"{self.days_left:,} day" + ("" if self.days_left == 1 else "s"))
        if self.play_seconds:
            parts.append(f"about {_hours(self.play_seconds)} of play")
        if not parts:
            return "no waiting" if not self.play_unmeasured else "not measured"
        return ", ".join(parts)

    def blocked_text(self) -> str:
        return f"{self.blocked:,} step" + ("" if self.blocked == 1 else "s")

    def not_known_text(self) -> str:
        return f"{self.not_known:,} step" + ("" if self.not_known == 1 else "s")

    # The plan's own words for what holds it - one place, for the Projects screen's
    # boxes and for the Command Center's Do next when nothing is ready (block 27, 6).
    def waiting_words(self) -> str:
        """What the waiting is set by: "waiting set by Gift of Battle", or a daily
        limit; "" when nothing in the plan waits for a reset."""
        if self.days_left and self.days_set_by:
            return f"waiting set by {self.days_set_by}"
        if self.days_left:
            return "waiting set by a daily limit"
        return ""

    def not_known_words(self) -> str:
        """"Compass has no way on record for <the first such step>", or ""."""
        return f"Compass has no way on record for {self.not_known_first}" if self.not_known_first else ""

    def nothing_ready_words(self) -> str:
        """Why none of the plan's steps is his to do today, in the plan's own words: what
        the game stops, what nobody knows a way to, what a reset holds, every step done."""
        if self.blocked_first:
            return self.blocked_first
        if self.not_known_first:
            return self.not_known_words()
        if self.waiting_words():
            return self.waiting_words()
        if self.steps_total and self.steps_done >= self.steps_total:
            return EVERY_STEP_DONE
        return EVERY_STEP_WAITS


#: The two reasons a plan with nothing ready can have besides a shut road, an unknown
#: road and a reset: every step done, or every open step waiting on another of its steps.
EVERY_STEP_DONE = "every step is done"
EVERY_STEP_WAITS = "every step waits on another of its steps"


@dataclass
class Comparison:
    """Making it against buying it, on one line above the summary.

    A project is a statement of intent to make the thing, so the plan is the
    making route.  He is still owed the other number: sometimes making it costs
    more than buying it, and that is worth knowing before he starts.
    """

    making_gold: int | None = None
    making_days: int = 0
    making_unpriced: int = 0
    buying_gold: int | None = None
    #: True when nothing on record makes this thing, so buying is all there is.
    only_buying: bool = False
    #: True when the making route is the only one: it cannot be bought.
    only_making: bool = False

    def text(self) -> str:
        if self.making_gold is None and self.buying_gold is None and not self.making_days:
            # A collection is not made of gold and is not for sale.  Saying
            # "Making it: about not priced" is worse than saying nothing.
            return ""
        if self.only_buying:
            return ONLY_BUYING.format(
                price=format_gold(self.buying_gold) if self.buying_gold is not None else "not priced")
        if self.making_gold == 0 and (self.making_unpriced or self.making_days):
            # "Making it: about 0c." stood beside a Left to spend box that said
            # "nothing": he holds everything that costs gold, and what is left is
            # paid in currencies and time (block 12, section 6g).
            line = "Making it costs no more gold: what is left is paid in currencies and play."
            if self.making_days:
                line += f"  It takes {counted(self.making_days, 'day')}."
            if self.only_making or self.buying_gold is None:
                return line + "  It cannot be bought outright."
            return line + f"  Buying it outright: {format_gold(self.buying_gold)}, now."
        making = (format_gold(self.making_gold) if self.making_gold is not None else "not priced")
        if self.making_unpriced:
            making = f"about {making}"
        when = f" and {counted(self.making_days, 'day')}" if self.making_days else ""
        line = f"Making it: {making}{when}."
        if self.only_making or self.buying_gold is None:
            return line + "  It cannot be bought outright."
        line += f"  Buying it outright: {format_gold(self.buying_gold)}, now."
        if self.making_gold is not None and self.making_gold > self.buying_gold:
            line += "  Making it costs more."
        return line


@dataclass
class Plan:
    """One project's plan, ready for the screen or for printing."""

    project: Project
    lines: list[Line] = field(default_factory=list)
    summary: Summary = field(default_factory=Summary)
    #: Making it against buying it, shown above the summary boxes.
    comparison: Comparison = field(default_factory=Comparison)
    #: Anything the plan could not answer, said plainly rather than hidden.
    notes: list[str] = field(default_factory=list)
    #: Sources this plan leaned on that are not confirmed.
    unconfirmed: list[str] = field(default_factory=list)
    #: True when he already owns the goal, so the project is finished.
    goal_owned: bool = False
    #: The event pages this plan named, so the wiki source knows which ones are
    #: worth reading for how they start.  Nothing is kept in step by hand.
    events_named: list[str] = field(default_factory=list)

    @property
    def shown(self) -> list[Line]:
        return self.lines[:SHOWN]

    @property
    def folded(self) -> int:
        return max(0, len(self.lines) - SHOWN)

    def title(self) -> str:
        return f"The plan for {self.project.name}"


# ------------------------------------------------------------------ helpers --

def _hours(seconds: int) -> str:
    if seconds <= 0:
        return "0 h"
    hours = seconds / 3600
    if hours < 1:
        return f"{max(1, int(round(seconds / 60)))} min"
    return f"{hours:.0f} h" if hours >= 2 else f"{hours:.1f} h"


def _craft_time(milliseconds: int) -> str:
    if milliseconds <= 0:
        return ""
    minutes = milliseconds / 60000
    if minutes < 1:
        return "under 1 min"
    if minutes < 90:
        return f"{minutes:.0f} min"
    return _hours(int(milliseconds / 1000))


#: Why a thing has no price, in plain words.  "Not priced" on its own is the one
#: thing the screen must never say: unknown has to say why it is unknown, and
#: the reason was being stripped off the line and left one click away.
NOT_PRICED = "not priced: {why}"
EARNED_NOT_BOUGHT = "it is earned, not bought"
NO_LISTING = "no price on record for {what}"
OUT_OF_THE_GAME = "it is no longer in the game"
NOT_PRICED_AT_ALL = NOTHING_PRICES_IT     # the words live in the one lookup (block 14, 4d)


def not_priced(why: str) -> str:
    return NOT_PRICED.format(why=why)


def why_not_priced(step: Any) -> str:
    """Why this step has no gold figure, in the plan's own words.

    A currency is not sold, it is earned, and the engine says so in its own
    language ("cannot be bought with gold", "no gold value on record"); anything
    else with no figure has no listing anybody has recorded - unless its walk
    reached the edge of a book recorded to its top levels (block 18, section 2),
    which says that instead: there IS a price on record, for fewer units.
    """
    if getattr(step, "kind", "") == "currency" or _NOT_FOR_GOLD.search(str(getattr(step, "note", "") or "")):
        return EARNED_NOT_BOUGHT
    if past_the_recorded_top(step):
        return str(step.note)
    name = str(getattr(step, "name", "") or "")
    return NO_LISTING.format(what=name) if name else NOT_PRICED_AT_ALL


def past_the_recorded_top(step: Any) -> bool:
    """Whether this trading-post buy stopped at the recorded top of the book."""
    from ..graph.model import BEYOND_WORDS

    return (getattr(step, "kind", "") == "tp_buy"
            and str(getattr(step, "note", "") or "").startswith(BEYOND_WORDS.split("{", 1)[0]))


def is_a_reason(said: Any) -> bool:
    """Whether this cell is a reason a thing has no price rather than a figure.

    A get cell that begins with "not priced" answers the Projects tab's get
    column and nothing else.  It is never words for a *what* on any screen, and
    a screen that guessed at that from the cell's exact spelling is how "Earn 3
    Gift of Battle" became "Earn not priced: it is earned, not bought" the day
    the cell started saying why.
    """
    return str(said or "").strip().lower().startswith("not priced")


def earn_words(line: Any) -> str:
    """What an earn step says it is, on whichever screen shows it.

    Built here, beside the get cell, so that one place decides both and neither
    screen has to read the other's words and guess.  How many are still short,
    and the step's own name - never the get cell, which is a price when there is
    one and a reason when there is not.
    """
    short = max(0, int(getattr(line, "need", 0) or 0) - int(getattr(line, "have", 0) or 0))
    step = str(getattr(line, "step", "") or "")
    return f"Earn {short:,} {step}" if short else f"Earn {step}"


def _currency_cost(step: Step, total: int | None = None) -> str:
    """What the rest costs, in the currency it is actually paid in.

    A vendor that wants Badges of Honor is not "12g"; it wants badges, and the
    line says badges.  The gold figure is used only where gold changes hands.
    A route paid for out of his own shelf says so, because "nothing" would read
    as free when it is not: those materials are spent either way.
    """
    # The plan's own figure where it has one: the cost model prices one parent's
    # share, and a line speaks for every parent that wants the thing.
    total = step.total if total is None else total
    if step.kind == "currency" and step.shortfall > 0:
        # A currency's own line is counted in that currency and nothing else:
        # 481 Festival Tokens are 481 Festival Tokens.
        return f"{step.shortfall:,} {step.name}"
    if total is None:
        return not_priced(why_not_priced(step))
    if total > 0:
        return format_gold(total)

    currencies = [c for c in step.children
                  if c.kind == "currency" and c.name != "Coin" and c.shortfall > 0]
    if currencies:
        first = currencies[0]
        text = f"{first.shortfall:,} {first.name}"
        return text + (f" + {len(currencies) - 1} more" if len(currencies) > 1 else "")
    if _uses_what_he_holds(step):
        return "uses what you hold"
    return "nothing"


def _uses_what_he_holds(step: Step) -> bool:
    """Whether this step is paid for out of the shelf rather than the purse."""
    if step.opportunity:
        return True
    return any(child.kind == "owned" for child in step.children)


#: A shortfall of something he can go and get is not a closed road.  BLOCKED is
#: for a road shut today - a festival that is off, a discontinued thing, a
#: mastery or story or collection gate he has not met, a vendor he cannot reach.
#: Being short of a currency he earns by playing is waiting, not blocking.
_A_SHORTFALL = re.compile(r"\bshort of\b|\bcannot be bought with gold\b", re.I)


def _is_a_shortfall(reason: str) -> bool:
    """Whether this reason is "he has not got enough yet" rather than "it is shut"."""
    return bool(_A_SHORTFALL.search(reason or ""))


def _how_many(record: Mapping[str, Any], progress: Any) -> int:
    """How many an achievement wants: his own progress, its parts, or its tiers.

    The four Path of the Ascension rows read "0 of 0 done": ArenaNet gives them
    no bits at all, and their requirement - "Complete all 11 Path of Ascension I
    achievements" - is a sentence, not a number.  The last tier IS the number,
    and it is on his disk (block 11, section 4d).
    """
    found = int(getattr(progress, "maximum", 0) or 0)
    if found:
        return found
    bits = len(record.get("bits") or ())
    if bits:
        return bits
    counts = [int(tier.get("count") or 0) for tier in record.get("tiers") or ()
              if isinstance(tier, Mapping)]
    return max(counts) if counts else 0


def _trimmed(words: str, place: str) -> str:
    """"Astral Ward Protector (Wizard's Ascent), Wizard's Ascent" said once."""
    said = str(words or "")
    if place and f"({place})" in said:
        said = said.replace(f"({place})", "").replace("  ", " ")
    return said.replace(" ,", ",").strip()


#: "one of 2 containers: it comes out of X (choice); or 13 other ways", which
#: the chest sentence of block 11, section 6 replaces.
_CONTAINER_CLAUSE = re.compile(r"(?:;\s*)?one of \d+ containers?:[^;]*(?:;\s*or \d+ other ways?)?",
                               re.I)


def _plural_units(name: str, many: int) -> str:
    """"250 Static Charge", "1,630 Static Charge" - a currency keeps its name."""
    return str(name or "")


def _plural_name(name: str, many: int) -> str:
    """"4 Mist Core Fragments", "1 Vicious Fang" - the game's own plural."""
    said = str(name or "")
    if many <= 1 or not said or said.endswith(("s", "x", "z")):
        return said
    return said + "s"


def _who_of(words: str) -> str:
    """The seller at the front of a way's words."""
    return str(words or "").split(",")[0].strip()


def _seller_of(where: str) -> str:
    """The name at the front of a vendor's where-words."""
    return re.split(r"[/,;(]", str(where or ""), 1)[0].strip()


def _first_cause(blocked: str) -> str:
    """The end of a chain of blocked reasons, which is the one he can act on.

    The cost model hands back the whole trail - "Aurora: Gift of Draconic
    Mastery: ... : short of Festival Token: needs 500, you have 19" - and the
    trail is worth keeping on the line.  The summary box has room for one
    sentence, so it gets the part that names the thing he is short of.
    """
    parts = [p.strip() for p in (blocked or "").split(":") if p.strip()]
    if not parts:
        return ""
    for index, part in enumerate(parts):
        if part.lower().startswith(("short of", "needs ", "no known", "cannot")):
            return ": ".join(parts[index:])
    return ": ".join(parts[-2:]) if len(parts) > 1 else parts[-1]


#: What a shut road actually says, as against where the seller happens to
#: stand: the clause naming one of these is the reason, wherever it sits in the
#: sentence (block 11, section 9).
SHUT_BECAUSE = ("not unlocked yet", "reach wvw rank", "needs wvw rank", "not trained",
                "no longer in the game", "discontinued", "must be learned",
                "not unlocked on this account", "festival", "the only road on record")


def root_cause(line: Any) -> str:
    """The one reason a row is shut, without the chain behind it."""
    said = str(getattr(line, "unblock", "") or getattr(line, "how", "") or "").strip()
    clauses = [one.strip(" .;") for one in said.replace(" \u00b7 ", "; ").split("; ") if one.strip()]
    for clause in clauses:
        if any(mark in clause.lower() for mark in SHUT_BECAUSE):
            return clause
    return clauses[0] if clauses else ""


@dataclass(frozen=True)
class Shut:
    """One reason the game shuts rows of a plan, and the rows it shuts."""

    cause: str
    #: The row the reason is named on: the one whose own words carry it, where
    #: the others wait behind it; else the first in the plan's order.
    line: "Line"
    rows: int
    #: True when every other row with this cause waits behind ``line``.
    chain: bool

    @property
    def what(self) -> str:
        return self.line.step

    def words(self) -> str:
        """"65 behind Nevermore IV: The Raven Spirit (not unlocked yet: ...)"."""
        if self.rows == 1:
            return f"{self.what} ({self.cause})"
        if self.chain:
            return f"{self.rows - 1:,} behind {self.what} ({self.cause})"
        return f"{self.rows:,} steps ({self.cause}): {self.what} and {self.rows - 1:,} more"


def what_shuts(lines: Sequence["Line"]) -> list[Shut]:
    """Every reason the game shuts rows of this plan, the one shutting the most first.

    ONE count for the plan's Blocked box and the Command Center's "What the game
    is stopping" strip, so the two name the same cause (block 14, section 4b-ii;
    list item 60).  The box named the FIRST blocked row's cause - "Experimental
    Staff Head: the recipe is not unlocked", true of 10 rows - while 66 waited
    behind the locked collection.
    """
    groups: dict[str, list[Line]] = {}
    for line in lines:
        if line.state == BLOCKED:
            groups.setdefault(root_cause(line) or "nothing says what opens it", []).append(line)
    out = []
    for cause, rows in groups.items():
        own = [l for l in rows if l.unblock and cause in l.unblock.replace(" \u00b7 ", "; ")]
        chain = len(own) == 1 and len(rows) > 1
        out.append(Shut(cause=cause, line=own[0] if chain else rows[0], rows=len(rows), chain=chain))
    order = {id(l): n for n, l in enumerate(lines)}
    out.sort(key=lambda one: (-one.rows, order.get(id(one.line), 0)))
    return out


def _names(lines: Sequence["Line"], limit: int = 2) -> str:
    """A few step names, in words rather than a list."""
    names = [l.step for l in lines[:limit]]
    rest = len(lines) - len(names)
    text = " and ".join(names) if len(names) > 1 else (names[0] if names else "")
    return text + (f" and {rest} more" if rest > 0 else "")


#: Clauses the cost model writes for its own route tree, which say nothing to a
#: person reading a plan: which disciplines could in principle make the thing,
#: how many times to press the button, where a number came from.
_ENGINE_TALK = (
    re.compile(r"^craft \d[\d,]*x\b.*", re.I),
    re.compile(r"^Mystic Forge \d[\d,]*x$", re.I),
    re.compile(r"^buy \d[\d,]*x from the vendor$", re.I),
    re.compile(r"^recipe must be learned \(it is\)$", re.I),
    re.compile(r"^\(?per gw2\.app\)?$", re.I),
    re.compile(r"^about [\d.]+% of attempts.*", re.I),
    re.compile(r"^[\d,]+ recorded (salvages|openings|forges|attempts).*", re.I),
    re.compile(r"^worth about .*if (sold|vendored|opened|used)$", re.I),
)

#: Rewrites from the engine's words to the game's.
_PLAINER = (
    (re.compile(r"^bought up the sell listings, (.*)$", re.I), r"trading post, \1"),
    (re.compile(r"^recipe must be learned \(it is not\)$", re.I), r"recipe not learned yet"),
    (re.compile(r"^uses up ([\d,]+) of yours.*$", re.I), r"uses up \1 you hold"),
    (re.compile(r"^you have ([\d,]+) \(.*\)$", re.I), r"you have \1"),
    (re.compile(r"^any Mystic Forge \((.*)\)$", re.I), r"any Mystic Forge, \1"),
    # "(and 2 other vendors)" is the engine counting; the one it named is
    # the one he walks to.
    (re.compile(r"^(.*?)\s*\(and \d+ other vendors?\)\s*(.*)$", re.I), r"\1\2"),
)


def _plainer(clause: str) -> str:
    for pattern, into in _PLAINER:
        if pattern.match(clause):
            return pattern.sub(into, clause).strip()
    return clause


def _crafter_words(crafter: str) -> str:
    """``Babyrasta (Armorsmith 500)`` as the game would say it."""
    found = re.match(r"^(.*?)\s*\((.+?)\)\s*$", crafter or "")
    if not found:
        return crafter
    who, what = found.group(1).strip(), found.group(2).strip()
    if "not active" in what.lower():
        discipline = what.split(",", 1)[0].strip()
        return f"{who}, {discipline}, swap it in at a crafting station"
    return f"{who}, {what}, any crafting station"


#: Things the engine says to whoever is building it, which no plan line says to
#: him.  A command to run, a setting to set, a word for a technique, a list of
#: types: all true, none of it an answer to "what do I do this evening".
_ENGINE_NOTES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\s*-?\s*run '?python -m [^'\";)]*'?(?:\s*\(or set [^)]*\))?", re.I),
    re.compile(r"\s*\(or set [^)]*\)", re.I),
    re.compile(r"[^;.]*\bnot extrapolated\b[^;.]*", re.I),
    re.compile(r"[^;.]*\bonly [\d,]+ can be spent today through priced routes\b[^;.]*", re.I),
    re.compile(r"\s*;?\s*not priced: [^;]*", re.I),
    re.compile(r"\bgraph\.[a-z_]+\b", re.I),
    re.compile(r"\s*;?\s*no gold value on record(?: for [^;.]*)?", re.I),
    # What one parent used of the shelf, where the column says what the whole
    # plan uses of it.
    re.compile(r"\s*,?\s*uses up [\d,]+ of yours", re.I),
    re.compile(r"[^;.]*\bcannot be bought with gold\b[^;.]*", re.I),
    re.compile(r"\s*;?\s*short of [^;]*", re.I),
)


#: What the engine says when a currency has no price because it has no price:
#: it is not sold, it is earned.
_NOT_FOR_GOLD = re.compile(r"cannot be bought with gold|no gold value on record", re.I)

#: The engine's own count of a parent's share, which the plan's own columns
#: already say - and say differently, because the columns add up every parent.
_ITS_OWN_COUNT = re.compile(
    r"(?:needs [\d,]+ [^;]+?; )?you have [\d,]+(?:; uses up [\d,]+ of yours)?;?\s*", re.I)


#: The engine's counts, which are one parent's share of the need.
_USES_UP = re.compile(r"\buses up ([\d,]+) you hold\b", re.I)
#: Not "the other 127 need 6,321 more Research Note": that number is what is
#: left after his wallet's share, and it is the wallet sentence's own.
_THE_OTHER = re.compile(r"\b(obtaining )?the other ([\d,]+)\b(?! need\b)", re.I)
_BATCHES = re.compile(r"\bbuy ([\d,]+)x \(makes ([\d,]+)\)", re.I)


def _counts_from_the_columns(said: str, need: int, held: int) -> str:
    """The same sentence with its numbers taken from the line's own columns."""
    short = max(0, need - held)
    used = min(need, held)
    said = _USES_UP.sub(lambda m: f"uses up {used:,} you hold", said)
    said = _THE_OTHER.sub(lambda m: f"{m.group(1) or ''}the other {short:,}", said)

    def rescale(found: "re.Match[str]") -> str:
        buys, makes = (int(found.group(1).replace(",", "")), int(found.group(2).replace(",", "")))
        each = max(1, makes // max(1, buys))
        rounds = -(-short // each)               # ceiling: a part batch is a batch
        return f"buy {rounds:,}x (makes {rounds * each:,})"

    return _BATCHES.sub(rescale, said)


#: "one of 3 events and bounties: rewarded by Skirmish reward; or 11 other ways"
#: - a count of roads and the first of them.  Neither is the activity.
_ROAD_COUNT = re.compile(r"^one of \d+ [^:]+:\s*", re.I)
_OTHER_WAYS = re.compile(r";?\s*or \d+ other ways?\b", re.I)
_ANOTHER_QUOTE = re.compile(r";?\s*the wiki says:.*$", re.I | re.S)


def _the_activity(said: str) -> str:
    """What he actually goes and does, out of the road-by-road wording.

    "One of 3 events and bounties: rewarded by Skirmish reward; or 11 other
    ways" becomes "the WvW skirmish reward track" - the thing itself.
    """
    said = _ANOTHER_QUOTE.sub("", said or "")
    said = _OTHER_WAYS.sub("", said)
    said = _ROAD_COUNT.sub("", said)
    said = re.sub(r"^rewarded by\s+", "", said, flags=re.I)
    return said.strip(" ;,.")


#: The developer's own words, and only those.  A cell this module writes on
#: purpose - "not priced: it is earned, not bought" - is plain English and must
#: survive; stripping it left the cell empty, which is worse than the jargon.
_ENGINE_WORDS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\s*-?\s*run '?python -m [^'\";)]*'?(?:\s*\(or set [^)]*\))?", re.I),
    re.compile(r"\s*\(or set [^)]*\)", re.I),
    re.compile(r"graph\.[a-z_]+", re.I),
)


def _no_engine_talk(said: str, *, only_jargon: bool = False) -> str:
    """The same sentence with the notes-to-self taken out of it.

    ``only_jargon`` takes out the developer's words and nothing else: for a cell
    whose whole content this module wrote, where the rest of the rules would
    strip the answer along with the jargon.
    """
    for pattern in (_ENGINE_WORDS if only_jargon else _ENGINE_NOTES):
        said = pattern.sub("", said)
    said = re.sub(r"\s*;\s*(?=;|$)", "", said)
    said = re.sub(r"\s{2,}", " ", said)
    return said.strip(" ;,.-") or said.strip()


def _one_forge(line: Line, account: Any) -> None:
    """Say "at a Mystic Forge", and put the one waypoint on it.

    Every forge in the game is the same forge, so listing three of them helps
    nobody; and Mystic Plaza, which the old words named, is a landmark in the
    game data rather than a waypoint, so no chip for it could have been ported
    to anyway.  Rows at "any crafting station" are left alone on purpose: there
    is no one place, so there is nothing honest to pin.
    """
    if not any_clause_names_a_forge(line.how):
        return
    line.how = "; ".join(FORGE_WHERE if names_a_forge(clause) else clause
                         for clause in _clauses_of(line.how))
    where = forge_waypoint(account)
    line.waypoints = [where] + [w for w in line.waypoints if w != where]


def _reference_folder(graph: Any) -> str:
    """Where the reference data this graph was built from lives.

    The graph keeps the data, not the folder it came from, so this asks the one
    thing that always knows: the settings the program loaded.  A plan built in a
    test with no settings falls back to the loader's own default, which under
    the path guard is the test's own folder.
    """
    for where in (getattr(graph, "reference_dir", ""),
                  getattr(getattr(graph, "reference", None), "directory", "")):
        if where:
            return str(where)
    try:
        from gw2api.settings import load_settings

        return str(load_settings(None, require_file=False).reference.directory)
    except Exception:                                # noqa: BLE001 - no settings is no folder
        return "."


def _clauses_of(said: str) -> list[str]:
    return [part.strip() for part in str(said or "").split(";") if part.strip()]


def _coin(copper: int) -> str:
    """Coin as money, without the noughts nobody says: "96g", "8,771g 34s 95c"."""
    said = format_gold(copper)
    return re.sub(r"(?: 00s)?(?: 00c)$", "", said) if " " in said else said


#: Wiki markup, and the game's own: "[[Raven Egg]]", "[[Grenth's Door|Statue of
#: Grenth]]", '''bold''', {{templates}}, <c=@Flavor>lore</c> (block 12, 6c).
_FLAVOUR = re.compile(r"<c=@flavou?r>.*?</c>", re.I | re.S)
_AN_ICON = re.compile(r"\{\{\s*(?:item|currency|skill|trait|effect|achievement|map|waypoint)[\w ]*"
                      r"\|\s*([^|{}]+?)\s*(?:\|[^{}]*)?\}\}", re.I)


def _no_markup(said: str) -> str:
    """A sentence as a person reads it: [[a|b]] reads b, and no tags, no
    templates, no quote marks standing in for bold."""
    text = str(said or "")
    if not any(mark in text for mark in ("[[", "]]", "{{", "}}", "''", "<")):
        return text
    text = _FLAVOUR.sub("", text)
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    text = _AN_ICON.sub(r"\1", text)
    for _ in range(3):                                   # templates inside templates
        text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"\[\[([^\]|]*)\|([^\]]*)\]\]", r"\2", text)
    text = re.sub(r"\[\[([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"'{2,}", "", text)
    text = re.sub(r"<[^>]*>", "", text)
    text = re.sub(r"\s+([.,;:])", r"\1", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def _one_clause(clause: str) -> str:
    """One of the cost model's clauses as a plan line says it, or "".

    The chat codes come off (the screen makes them chips), and so do the
    provenance, the word "waypoint" and the engine's notes to itself.
    """
    clause = str(clause or "").strip().rstrip(";")
    if not clause:
        return ""
    clause = _WAYPOINT.sub("", clause).strip()
    clause = re.sub(r"^waypoint\s+", "", clause, flags=re.I).strip(" ,;")
    # Where a figure came from is provenance, not a direction to walk in.
    clause = re.sub(r"\s*\(per [^)]+\)", "", clause, flags=re.I).strip(" ,;")
    # "Trader's Forum Waypoint" beside "Trader's Forum" says it twice; the
    # chip beside the line is what he actually copies.
    clause = re.sub(r"\s+waypoint$", "", clause, flags=re.I).strip(" ,;")
    if not clause or any(pattern.match(clause) for pattern in _ENGINE_TALK):
        return ""
    return _plainer(clause)


#: "obtaining the other 1:" and what follows it - nothing at all, where the
#: route's own words went to the front of the line, or a bare kind.
_THE_REST_OF_IT = re.compile(r"^obtaining the other ([\d,]+):\s*(.*)$", re.I)
_A_BARE_KIND = re.compile(r"^(?:mystic forge|any mystic forge|craft(?:ing)?|forge|vendor|salvage|open)$",
                          re.I)


def _the_rest_in_words(clause: str, step: Any) -> str:
    """How the rest of the need is got, in whole words (block 12, section 6a).

    "...; uses up 1 you hold; obtaining the other 1:" ended a sentence in a
    colon with nothing after it: the route's own words had gone to the front of
    the line and the clause that introduced them stayed behind.  And "obtaining
    the other 10: Mystic Forge" named a kind, not a way.  The rest is made here
    from the rows below, or it comes from the Mystic Forge by the recipe the
    line already gives; never a colon with nothing after it.
    """
    found = _THE_REST_OF_IT.match(clause or "")
    if not found:
        return clause
    count, tail = found.group(1), found.group(2).strip(" ;,")
    if tail and not _A_BARE_KIND.match(tail) and not any(p.match(tail) for p in _ENGINE_TALK):
        return clause
    kind = str(getattr(step, "kind", "") or "")
    if kind == "forge" or tail.lower().endswith("mystic forge"):
        return f"the other {count} from the Mystic Forge, the recipe above"
    if kind == "craft":
        return (f"the other {count} is made here from the rows below" if getattr(step, "children", None)
                else f"the other {count} is made here, the recipe above")
    if kind == "vendor_buy":
        return f"the other {count} from the same vendor"
    if kind == "salvage":
        return f"the other {count} by salvaging, as above"
    if kind == "open":
        return f"the other {count} by opening, as above"
    return f"the other {count} the same way"


def _where_and_who(step: Step) -> tuple[str, list[str]]:
    """How, where and who, in the game's words, and the waypoints beside it.

    The cost model writes for its own route tree - which disciplines could in
    principle make the thing, how many times to press the button, where a number
    came from.  All true, none of it what a person reads off a plan.  This keeps
    the parts that say where to go and who can do it, and hands the waypoint
    chat codes back separately so the screen can make them chips.
    """
    parts: list[str] = []
    waypoints: list[str] = []

    def add(clause: str) -> None:
        for code in _WAYPOINT.findall(clause or ""):
            if code not in waypoints:
                waypoints.append(code)
        clause = _the_rest_in_words(_one_clause(clause), step)
        # The waypoint clause repeats the map the vendor line already named, so
        # anything already said - in whole or as part of a longer clause - is
        # dropped rather than said twice.
        if clause and not any(clause.lower() in seen.lower() for seen in parts):
            parts.append(clause)

    if step.crafter:
        add(_crafter_words(step.crafter))
    for clause in (step.where or "").split("; "):
        add(clause)
    for clause in (step.note or "").split("; "):
        if step.crafter and step.crafter in clause:
            continue                       # already said, at the front
        add(clause)
    return "; ".join(parts), waypoints


#: A chat code, which is what a person copies to travel there.
_WAYPOINT = re.compile(r"\[&[A-Za-z0-9+/=]+\]")


def _waypoint(text: str) -> str:
    """The chat code in a sentence, if it carries one."""
    found = _WAYPOINT.search(text or "")
    return found.group(0) if found else ""


def _guide_for(blocked: str) -> str:
    """The gw2crafts.net guide for a discipline the account does not have.

    Only when *no* character has it: when one does, the plan names that
    character instead, and it never suggests levelling a second one or swapping
    an inactive discipline that another character already has active.
    """
    text = (blocked or "").lower()
    if "no character has" not in text:
        return ""
    for discipline, path in GUIDE_PATH.items():
        if discipline in text:
            return f"levelling it: {CRAFTING_GUIDE}/{path}.html"
    return f"levelling a discipline: {CRAFTING_GUIDE}"


def _act_on(step: Step) -> bool:
    """Whether this node belongs on the plan.

    Mostly that means "a thing he does".  One thing that is not work still
    belongs: an input he already holds enough of.  A hundred of his hundred and
    seventy-five Pulsing Brandspark are spoken for by this project the moment he
    commits to it, and a plan that leaves them out moves safe-to-sell on the Item
    screen for a reason nothing on the screen says.
    """
    if step.kind in ("content", "recovered"):
        return False
    if step.kind == "owned":
        return step.item_id is not None and step.quantity > 0
    if step.kind == "currency" and step.name == "Coin":
        # Gold is not a step.  It is the "to get the rest" column, and a line
        # saying "buy 107,672 Coin" is the plan talking to itself.
        return False
    if step.kind == "currency" and step.shortfall <= 0:
        # Five spirit shards out of a wallet holding six thousand is not a step.
        # An item he already holds still earns a line, because the plan shows
        # what is reserved to the project and what is already accounted for.
        return False
    return step.shortfall > 0 or step.kind in KIND_OF


# ----------------------------------------------------------------- the plan --

class PlanBuilder:
    """Turns what is known about a goal into lines.

    Kept as a class because a plan is walked once and then asked several
    questions - what is blocked, what sets the waiting, what is shared with
    another project - and those answers must all come from the same walk.
    """

    def __init__(self, *, graph: Graph, earned: EarnedTable | None = None,
                 pinned: Mapping[str, int] | None = None,
                 said_done: Mapping[str, str] | None = None,
                 forged: Mapping[str, str] | None = None,
                 reserved: Mapping[int, int] | None = None,
                 reserved_to: Mapping[int, list[tuple[str, int, bool]]] | None = None,
                 pace: Mapping[str, float] | None = None,
                 chosen: Mapping[str, Mapping[str, Any]] | None = None,
                 data: Any = None, achievements: Mapping[int, Mapping[str, Any]] | None = None,
                 index: Any = None, acquisition_text: Mapping[str, str] | None = None,
                 masteries: Mapping[int, Mapping[str, Any]] | None = None,
                 events: Mapping[str, Mapping[str, Any]] | None = None,
                 event_facts: Mapping[str, Any] | None = None,
                 seen: Mapping[int, Any] | None = None,
                 everywhere: Any = None,
                 now: _dt.datetime | None = None,
                 max_lines: int = 400) -> None:
        self.graph = graph
        #: Every source on disk that can speak about a thing, asked in one place
        #: (block 11, section 1).  A plan never writes "Compass does not know"
        #: without asking it first; built here when nobody handed one in, so a
        #: test that builds a PlanBuilder by hand gets the same answers as the
        #: window.
        self._everywhere = everywhere
        #: What Black Box's feed has seen drop lately, by item id.  Empty when
        #: nothing has read it, which reads as "nothing seen" rather than as a
        #: fault: the feed is a courtesy on top of the account's own reads.
        self.seen = dict(seen or {})
        #: How each event starts, read off its own wiki page.  Empty until that
        #: dataset is loaded, and an event it does not know says so on the line
        #: rather than being given an instruction nobody read anywhere.
        self.event_facts = dict(event_facts or {})
        #: The event pages this build named, gathered as the lines are made.
        self.named_events: set[str] = set()
        #: The meta-event schedule, so a line that waits for a clock can say
        #: when the clock next comes round.  Empty reads as "nothing is on at a
        #: set time", which is what a machine without the schedule knows.
        self.events = dict(events or {})
        #: The moment this plan is being built at, passed in so a plan can be
        #: built for a stated time and tested.
        self.now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        #: The wiki's requirement facts, and the achievement data.  Without them
        #: a collection, a story chapter or a mastery never reaches a line, and a
        #: collection project has no plan at all.
        self.data = data
        self.achievements = dict(achievements or {})
        #: The mastery tracks, by id, so a tier can be named by the number a
        #: person sees in the game, its cost, and the region that pays for it.
        self.masteries = dict(masteries or {})
        self.index = index
        #: Set while a plan is being built; nothing outside one uses it.
        self.goal_name = ""
        #: What the whole plan wants of each thing, what the shelf gave it and
        #: what the rest comes to, added over every parent that asked.
        self.demand: dict[tuple[int | None, str], tuple[int, int, int | None]] = {}
        #: Which node of the tree a thing's single line is built from.
        self.speaks_for: dict[tuple[int | None, str], Step] = {}
        #: Parent -> what it wants of each thing beneath it, so a shared cost is
        #: split between the parents that share it instead of given whole to
        #: each of them.
        self.wants: dict[tuple[int | None, str], dict[tuple[int | None, str], int]] = {}
        #: Currency name -> its id, built on first use.
        self._currency_ids: dict[str, int] = {}
        #: A line his wallet buys part of -> how many it buys now: what is left
        #: is what a daily chest still has to give (block 12, section 6e).
        self._bought_now: dict[int, int] = {}
        #: Achievement name -> its record, for checking what an offer asks for.
        self.by_achievement_name: dict[str, Mapping[str, Any]] = {
            str(record.get("name")): record for record in self.achievements.values()
            if record.get("name")}
        #: Collections an offer on this plan asks for, to be opened up with the
        #: rest.  Filled while the lines are built, read when they are done.
        self.asked_for: set[int] = set()
        #: The wiki's Acquisition section in words, for the things no structured
        #: road explains.  Empty until that dataset is loaded.
        self.acquisition_text = dict(acquisition_text or {})
        #: Which collection rewards which item: that is how a plan knows that
        #: Gift of Valor comes from finishing Aurora: Awakening.  The wiki does
        #: not record it; the achievement data does.
        self.rewarded_by: dict[int, list[Mapping[str, Any]]] = {}
        for record in self.achievements.values():
            for reward in record.get("rewards") or ():
                if isinstance(reward, Mapping) and reward.get("type") == "Item" and reward.get("id") is not None:
                    self.rewarded_by.setdefault(int(reward["id"]), []).append(record)
        self.earned = earned or EarnedTable()
        self.pinned = dict(pinned or {})
        self.said_done = dict(said_done or {})
        #: Thing made -> when Compass saw it forged with a recipe on record behind it.
        #: A step of that name is done: it happened, the data explained it, and nobody
        #: was asked and nobody has to tick it (block 4, section 1.3).
        self.forged = dict(forged or {})
        #: The project being walked, set when a build starts.
        self.project: Any = None
        #: The way he picked for a step on the Item screen, by step name.  His
        #: choice wins over the cheapest route: he said how he wants to do it.
        self.chosen = {k: dict(v) for k, v in (chosen or {}).items()}
        #: Things whose own requirement hands them over: a collection that pays
        #: a chest the thing is inside.  Keyed by (item id, name); the cost
        #: model's children are taken off those nodes, because he does not buy
        #: what finishing the collection gives him (block 11, section 3).
        self.paid_by_collection: dict[tuple[int | None, str], dict[str, Any]] = {}
        #: Units of an item already reserved to a project ahead of this one, and
        #: therefore not available here however many the account holds.
        self.reserved = dict(reserved or {})
        #: Who is holding them, so the line can name the project and offer the
        #: unpin rather than saying "a project above this one".
        self.reserved_to: dict[int, list[tuple[str, int, bool]]] = dict(reserved_to or {})
        #: The owner's own measured rate, per day, by item name.  Empty until
        #: his play has actually been measured; never filled in with a guess.
        self.pace = dict(pace or {})
        self.max_lines = max_lines
        #: Daily and weekly gates the last walk met, by the name they apply to.
        self.gates: dict[str, int] = {}
        #: His own recipes, and where the wiki or the addon now disagree with
        #: one.  Both come off the graph, which loaded them from state, so a
        #: plan built anywhere says the same thing about them.
        self.yours = getattr(graph, "yours", None)
        self.disagreements = getattr(graph, "disagreements", None)

    def _still_undecided(self, item_id: int, found: Any) -> bool:
        """Whether he has yet to say which recipe is right for this thing.

        A decision he made after the disagreement was noticed settles it.  An
        older decision was about an older disagreement, so the line asks again -
        the wiki changing its mind twice is two questions, not one.
        """
        decided = self.yours.decided(int(item_id)) if self.yours is not None else None
        return decided is None or str(decided.at or "") < str(getattr(found, "seen_at", "") or "")

    def _anybody_knows(self, item_id: int, name: str) -> bool:
        """Whether any recipe at all is on record for this.

        Asked only where the cost model found no road at all, because that is the
        one line that may offer "record how it is made": on every other line
        something already knows, and offering it there would invite him to type
        in what Compass already has.
        """
        from ..recipes import wiki_lists

        graph = self.graph
        if graph.reference.recipes_by_output.get(int(item_id)):
            return True
        curated = getattr(graph, "curated", None)
        if curated is not None:
            try:
                if curated.forge_recipes(int(item_id)) or curated.vendor_offers(int(item_id)):
                    return True
            except Exception:  # noqa: BLE001 - a missing database is not a recipe
                pass
        if self.yours is not None and self.yours.for_output(int(item_id)):
            return True
        return bool(wiki_lists(self.data, name))

    # -- one goal ------------------------------------------------------------

    def _forged_at(self, name: str) -> str:
        """When this was forged with a recipe on record, if it was since this project
        started.  A forge from before it began says nothing about its steps."""
        said = self.forged.get(name) or ""
        started = str(getattr(self.project, "started_at", "") or "")
        if said and started and said < started:
            return ""
        return said

    def build(self, project: Project) -> Plan:
        self.project = project
        plan = Plan(project=project)
        self.named_events = set()
        item = self._item(project)
        seen: set[tuple[int | None, str]] = set()

        if item is not None:
            why = self._gone(item.name)
            if why:
                plan.notes.append(
                    f"{item.name} is {why}, so there is nothing to plan towards")
                plan.lines.append(Line(
                    state=BLOCKED, kind=EARN, step=item.name, need=max(1, project.quantity),
                    have=0, item_id=item.id, get=not_priced(OUT_OF_THE_GAME), time="",
                    unblock=f"no longer in the game: {why}",
                    how=f"no longer in the game: {why}",
                    marked=SEEN_BY_THE_API, source="the goal itself"))
                self._summarise(plan, None)
                return plan
        if item is not None and self._already_owned(item, project, plan):
            return plan
        # What the projects above have taken is not on this project's shelf, and
        # the cost model is the thing that decides whether a step is done.
        was_spoken_for = getattr(self.graph, "spoken_for", {})
        self.graph.spoken_for = dict(self.reserved)
        try:
            self._build(project, item, plan, seen)
        finally:
            self.graph.spoken_for = was_spoken_for
        return plan

    def _build(self, project: Project, item: Item | None, plan: Plan,
               seen: set[tuple[int | None, str]]) -> None:
        #: The goal's own name, so its line is never quietly turned into a
        #: purchase: a project says he means to make the thing.
        self.goal_name = project.name if item is None else item.name
        result: CostResult | None = None
        bought: Step | None = None
        if item is not None:
            result = self.graph.cost(item, max(1, project.quantity))
            self.gates = self.graph.gates()
            roots, bought = self._making_route(result, plan)
            # Before anything is counted: a requirement that already hands him
            # the thing is the way to it, and what the offer would have cost is
            # not owed (block 11, section 3).
            self._collections_that_pay(roots)
            self._walk(roots, plan, seen, depth=0)
            if not plan.lines:
                plan.lines.append(self._goal_line(item, project, result))
        elif project.item_id is None and project.achievement_id is None:
            plan.notes.append(
                f"{project.name} is not in the item data, so nothing can be planned from it yet")

        # Everything the cost model knows nothing about: collections, story
        # chapters, masteries, hero points.  A collection or achievement project
        # has no cost tree at all, and this is its whole plan.
        self._from_the_walk(project, item, plan, seen)
        if not plan.lines:
            plan.notes.append(
                NOT_KNOWN_NEEDS.format(name=project.name))
            return

        self._pass_on_waiting(plan)
        # What waits on a row nobody knows a way to WAITS: the game is not
        # stopping him (block 11, section 2).
        self._not_known_never_blocks(plan)
        self._roll_up(plan)
        self._chain(plan)
        # What he already holds is spent first, and the row says so (block 11,
        # section 5).  After the roll-up, because a row's words must be about
        # the number the row ends up showing - written before it, "buy 1 now,
        # the other 5 the other way" sat on a row that needed 5.
        self._spend_what_he_holds(plan)
        # And the other way: one chest a day from a map's meta, which meta,
        # when it next starts, and whether today's chest is taken (block 11,
        # section 6).
        self._the_chest_and_its_meta(plan)
        # Before the order, because a meta starting within the hour is a line to
        # start now and the order is where that is decided.
        self._timed(plan)
        self._order(plan)
        self._regroup(plan)
        self._chips(plan)
        self._plain_words(plan)
        # What a row that MAKES something is made from (block 11, section 7).
        # Last of the word passes: the one that strips the engine's own counts
        # reads "needs 181 ...; you have 99" as one clause and took the recipe
        # out with it when this was written earlier.
        self._recipes_on_the_rows(plan)
        # A have that counts units on their way to the bank or storage says so, after every other word pass (block
        # 55, section 1).
        self._on_its_way(plan)
        # What is behind the "i" is the wiki's own sentence, cleaned of its
        # markup like the row itself (block 12, section 6c).
        for line in plan.lines:
            if line.explain:
                line.explain = _no_markup(line.explain)
        # The game's own picture for every row, whatever the row's words ended
        # up being (block 11, section 11).
        self._the_pictures(plan)
        # After the words are final, because a way quotes the line's own route,
        # and before the boxes, because planning for speed can change what a
        # line costs and the boxes must add up what the lines now say.
        self._seen_in_game(plan)
        self._ways(project, plan, result)
        self._summarise(plan, result)
        plan.events_named = sorted(self.named_events)
        # Last, so "making it" quotes the same gold and the same days the boxes
        # do rather than working them out a second way.
        plan.comparison = self._compare(plan, result, bought)

    def _item(self, project: Project) -> Item | None:
        if project.item_id is not None:
            return self.graph.reference.items.get(project.item_id)
        try:
            found, _ = self.graph.find(project.name)
        except Exception:                                  # noqa: BLE001 - not found is an answer
            return None
        return found

    def _goal_line(self, item: Item, project: Project, result: CostResult) -> Line:
        held = result.have
        return Line(state=DONE if held >= project.quantity else READY,
                    kind=KIND_OF.get(result.method, EARN), step=item.name,
                    need=project.quantity, have=held, item_id=item.id,
                    get=(format_gold(result.total) if result.total is not None
                         else not_priced(why_not_priced(step) if step is not None
                                         else NOT_PRICED_AT_ALL)),
                    get_copper=result.total, how="the goal itself",
                    marked=SEEN_BY_THE_API, source="the goal itself")

    def _already_owned(self, item: Item, project: Project, plan: Plan) -> bool:
        """He already has it, so there is nothing to plan.

        Holdings leave the Legendary Armory and equipped gear out, because they
        are not for sale.  That is right for safe-to-sell and wrong here: a plan
        that offers to make him a second Aurora because the first is in the
        armory is worse than no plan at all.
        """
        account = self.graph.account
        if account is None:
            return False
        held = account.owned_anywhere(item.id)
        if held < max(1, project.quantity):
            return False
        where = account.owned_where(item.id) or "in your account"
        plan.goal_owned = True
        plan.lines.append(Line(
            state=DONE, kind=COLLECT if account.in_armory(item.id) else EARN, step=item.name,
            need=max(1, project.quantity), have=held, item_id=item.id,
            get="nothing", get_copper=0, time="done", marked="done",
            how=f"you own this; it is {where}", source="the goal itself",
            told_by=(self.yours.told_by(item.id) if self.yours is not None else "")))
        plan.summary.steps_total = 1
        plan.summary.steps_done = 1
        plan.summary.left_to_spend = 0
        return True

    # -- making it, rather than buying it -------------------------------------

    def _through_something_gone(self, step: Step) -> str:
        """What this route depends on that is out of the game, if anything."""
        seen: set[int] = set()
        stack = [step]
        while stack:
            here = stack.pop()
            if id(here) in seen:
                continue
            seen.add(id(here))
            why = self._gone(here.name)
            if why:
                return f"{here.name} is {why}"
            stack.extend(here.children or ())
        return ""

    def _open_routes(self, steps: Any) -> list[Step]:
        """Only the routes that do not run through something out of the game."""
        return [step for step in steps if not self._through_something_gone(step)]

    def _making_route(self, result: CostResult,
                      plan: Plan | None = None) -> tuple[list[Step], Step | None]:
        """The route that makes the goal, and the price of buying it instead.

        The cost model answers "cheapest", and for a legendary that is often the
        trading post: Bolt is 1,400 gold and one click.  That is the right answer
        to a different question.  A project says he means to make the thing, so
        the plan is the making route and the outright price is a comparison.

        Before any of that: a route through something out of the game is not a
        route.  Hobbs will still exchange a Slumbering Conflux for a Conflux, and
        a Slumbering Conflux has not been obtainable since 2021.
        """
        self.only_buying = False
        steps = list(result.steps)
        alternatives = list(result.alternatives)
        shut = self._through_something_gone(steps[0]) if steps else ""
        if shut:
            open_now = self._open_routes(alternatives)
            # Among the roads still open, one he can walk today beats one he
            # cannot: "after what you hold" decides which route, not only how
            # much of it is left to get.  Conflux's second forge recipe takes the
            # Attuned Mist Band on Supply Side Jesus's finger; the first wants a
            # plain one for a hundred fractal relics.
            open_now.sort(key=lambda step: bool(step.blocked))
            if open_now:
                if plan is not None:
                    plan.notes.append(
                        f"the cheapest route runs through something out of the game "
                        f"({shut}), so the next one is planned instead")
                steps = [open_now[0]]
                alternatives = [a for a in alternatives if a is not open_now[0]]
                result.steps = steps
                result.alternatives = alternatives
            elif plan is not None:
                plan.notes.append(
                    f"every route on record runs through something out of the game ({shut})")
        if not steps:
            return steps, None
        head = steps[0]
        if head.kind not in BUYING_IT_OUTRIGHT:
            bought = next((a for a in alternatives if a.kind in BUYING_IT_OUTRIGHT), None)
            return steps, bought
        making = [a for a in alternatives if a.kind not in BUYING_IT_OUTRIGHT]
        if not making:
            self.only_buying = True       # nothing makes it; buying is the plan
            return steps, head
        return [making[0]], head

    def _compare(self, plan: Plan, result: CostResult, bought: Step | None) -> Comparison:
        """Making it against buying it, honest when making costs more."""
        comparison = Comparison()
        comparison.buying_gold = bought.total if bought is not None else None
        comparison.only_making = bought is None
        comparison.only_buying = bool(getattr(self, "only_buying", False))
        # The Making figure is the goal line's and Left to spend's one figure (block
        # 50): "not priced" there is not priced here - no other total stands in.
        comparison.making_gold = plan.summary.left_to_spend
        comparison.making_unpriced = plan.summary.left_to_spend_unknown
        comparison.making_days = max((l.chain_days for l in plan.lines if l.state != DONE), default=0)
        return comparison

    # -- what no cost model knows: collections, story, masteries, hero points --

    def _from_the_walk(self, project: Project, item: Item | None, plan: Plan,
                       seen: set[tuple[int | None, str]]) -> None:
        """Every requirement the walk knows, as a line of its own.

        The cost model answers "how do I obtain this item".  A legendary also
        needs collections finished, a story chapter reached, a mastery trained -
        and a collection or achievement project has no cost tree at all.  Those
        come from the requirement walk, and each one becomes a line with what it
        needs, what he has, how long it takes and what to do about it.
        """
        if self.data is None:
            return
        from .requirements import Goal
        from .walk import walk_goal

        goal = Goal(kind="item" if item is not None else project.kind,
                    name=project.name,
                    item_id=item.id if item is not None else project.item_id,
                    achievement_id=project.achievement_id)
        try:
            walked = walk_goal(goal, graph=self.graph, data=self.data,
                               achievements=self.achievements, index=self.index)
        except Exception as exc:                      # noqa: BLE001 - a gap is an answer
            plan.notes.append(f"the requirement walk could not finish: {exc}")
            return

        # The walk also lists everything in the goal's whole making tree, so that
        # a gap deep in a shared subtree counts against every goal that needs it.
        # That is right for ranking dead ends and wrong for a plan: the cost
        # model already walks the making tree, with prices and places, and
        # repeating it here turned Aurora's plan into 192 lines of things it
        # cannot say anything about.  Only real requirements are taken.
        made_of = f"{project.name} is made of it"
        # A collection knows which of its parts he has already ticked off, and
        # the walk does not carry that, so its parts are read straight from the
        # achievement data against his own progress.
        part_of = f"a part of {project.name}"
        ticked = self._ticked_parts(project)
        position = 0
        for step in walked.steps:
            if step.source in ("the goal itself", made_of):
                continue
            key = (step.item_id, step.what)
            if key in seen:
                continue
            seen.add(key)
            line = self._walk_line(step, plan)
            if line is None:
                continue
            if step.source.startswith(part_of):
                # The walk adds its own tail to the source ("...: the collection
                # says how"), so this matches on the front of it.
                if position in ticked:
                    line.state, line.marked = DONE, "done"
                    line.get, line.time, line.have = "nothing", "done", max(line.need, 1)
                position += 1
            plan.lines.append(line)

        # A collection rewards a thing; one of that collection's parts can be
        # rewarded by another collection, and a precursor is exactly that.  So
        # the remedies and the opening-up run until nothing new turns up.
        for achievement_id in sorted(self.asked_for):
            record = self.achievements.get(achievement_id)
            name = str((record or {}).get("name") or "")
            if record and name and (None, name) not in seen:
                seen.add((None, name))
                plan.lines.append(self._collection_line(record, because="a vendor's offer"))

        for _ in range(4):
            fresh = self._collections_that_reward(plan, seen)
            fresh += self._expand_collections(plan, seen)
            if not fresh:
                break

    def _collections_that_reward(self, plan: Plan,
                                 seen: set[tuple[int | None, str]]) -> list[Line]:
        """Anything on the plan with no hard route, that a collection rewards.

        A collection with a name and a count is a better answer than "nothing on
        record says where this comes from", and a better one than an unconfirmed
        row in the earned-by-playing table, so it wins over both.
        """
        added: list[Line] = []
        for line in list(plan.lines):
            if line.item_id is None or line.state == DONE:
                continue
            if not (line.state == BLOCKED or line.source == "unknown" or line.can_tick):
                continue
            for record in self.rewarded_by.get(line.item_id, ()):
                self._reward_remedy(line, record)
                name = str(record.get("name") or "")
                if name and (None, name) not in seen:
                    seen.add((None, name))
                    added.append(self._collection_line(record, because=line.step))
                    plan.lines.append(added[-1])
                if name:
                    line.needs = sorted(set(line.needs) | {name})
                break
        return added

    def _expand_collections(self, plan: Plan,
                            seen: set[tuple[int | None, str]]) -> list[Line]:
        """A collection the goal needs is not one step; its parts are the steps.

        "Finish the collection Coalescence I: Unbridled, 0 of 10" says what is
        true and gives him nothing to do.  So the collection becomes the heading
        of its own group and every part sits beneath it, each resolved to a road
        with a place and a time - the same lines the part would get if the
        collection were the project itself.  The fold keeps the screen at ten
        lines however long the list runs.
        """
        if self.data is None:
            return
        from .requirements import Goal
        from .walk import walk_goal

        added: list[Line] = []
        headings = [line for line in plan.lines
                    if line.kind == COLLECT and line.achievement_id is not None
                    and line.item_id is None and line.state != DONE and not line.heading]
        for heading in headings:
            record = self.achievements.get(int(heading.achievement_id)) or {}
            if not record.get("bits"):
                continue
            if self._one_action_over_and_over(heading, record):
                # Fifty-five lanterns at fifty-five points of interest is one
                # thing to do with a count, not fifty-five rows (block 11,
                # section 3, rule b).
                continue
            goal = Goal(kind="achievement", name=heading.step, item_id=None,
                        achievement_id=int(heading.achievement_id))
            try:
                walked = walk_goal(goal, graph=self.graph, data=self.data,
                                   achievements=self.achievements, index=self.index)
            except Exception as exc:              # noqa: BLE001 - a gap is an answer
                plan.notes.append(f"{heading.step} could not be opened up: {exc}")
                continue
            if self.data is None:
                continue
            ticked = self._ticked(int(heading.achievement_id))
            part_of = f"a part of {heading.step}"
            position = 0
            parts: list[Line] = []
            roots: list[Line] = []
            for step in walked.steps:
                if not str(step.source or "").startswith(part_of):
                    continue
                here, position = position, position + 1
                key = (step.item_id, step.what)
                if key in seen or len(plan.lines) + len(parts) >= self.max_lines:
                    continue
                if here in ticked:
                    seen.add(key)
                    line = self._walk_line(step, plan)
                    if line is None:
                        continue
                    line.state, line.marked = DONE, "done"
                    line.get, line.time, line.have = "nothing", "done", max(line.need, 1)
                    line.group = heading.step
                    parts.append(line)
                    roots.append(line)
                    continue
                for line in self._part_lines(step, plan, seen):
                    line.group = heading.step
                    if line.step == step.what:
                        # The part itself.  What it is made of is beneath it and
                        # belongs to it, not to the collection.
                        roots.append(line)
                    parts.append(line)
            if not parts:
                continue
            heading.heading = True
            # "Next: Transcendental Binding" was the one thing it could say when
            # the parts were not on the plan.  They are now, directly beneath it.
            heading.how = heading.how.split("; next: ")[0]
            # The collection is finished when its parts are, so it waits on them
            # rather than standing beside them as one more thing to do.
            # Everything the expansion put under this heading, not only the
            # parts whose own line could be picked out of it: a part costed
            # through a tree of its own brings that tree with it, and the
            # heading's figure is the sum of all of it.  Sharing is pro rata, so
            # naming them all counts nothing twice.
            heading.needs = sorted({part.step for part in parts if part.state != DONE}
                                   | set(heading.needs))
            # What the heading is waiting for - the collection before it, which
            # the API says comes first - its parts are waiting for too; and the
            # parts of a collection the game has not unlocked are shut with it,
            # for the same reason: the owner's golden question of block 11 says
            # Coalescence I's parts do not count before a raid's victory chest
            # unlocks it.
            #
            # Except the part the lock's own words name (block 15, section 6b;
            # list item 90; block 14's finding 15): Astralaria Vol. 4, sold by
            # Grandmaster Craftsman Hobbs after crafting The Mechanism and
            # training Scholar of Secrets, is what unlocks Astralaria IV: The
            # Cosmos and read as blocked behind it.  What the lock names is
            # blocked, or not, by what its own seller asks - the mastery, the
            # skin - and its own line says so.
            gate = [name for name in heading.needs
                    if name in self.by_achievement_name and name != heading.step]
            lock = heading.unblock if heading.state == BLOCKED and heading.unblock else ""
            for part in parts:
                if part.state == DONE:
                    continue
                if lock and part.step not in lock:
                    part.state = BLOCKED
                    part.how = _join(part.how, heading.unblock)
                elif gate:
                    part.state = WAITING
                    part.needs = sorted(set(part.needs) | set(gate))
                if lock and part.step in lock:
                    self._wait_on_what_the_lock_names(part, lock, heading, plan, parts)
            plan.lines.extend(parts)
            added.extend(parts)
        return added

    @staticmethod
    def _wait_on_what_the_lock_names(part: Line, lock: str, heading: Line, plan: Plan,
                                     parts: Sequence[Line]) -> None:
        """A part named in its own collection's unlock words waits on the thing
        those words name (block 16, section 3; list item 90; his decision of 23
        September: "Add the rule").

        Astralaria Vol. 4 read "READY - buy it now from Grandmaster Craftsman
        Hobbs" because the seller's record carries only the mastery he has, while
        the game sells it only after The Mechanism is crafted - a step on this
        very plan.  The words are the collection's lock: its part's own page,
        "Purchasable after crafting The Mechanism and training the Scholar of
        Secrets mastery" (the wiki-acquisition dataset's sentence for the part,
        through compass/everywhere.py parts_that_open), or the collection's own
        Notes sentence (wiki-unlocks) when it names the part.  A step of this
        plan named there, not done yet, is what the part waits on - the plan's
        own words for it, "after The Mechanism (in this plan)"; a thing named
        there that is not on the plan leaves the row as it is, and its "i" says
        what the collection's words ask.
        """
        marker = f"its part {part.step}:"
        said = lock[lock.index(marker) + len(marker):] if marker in lock else lock
        said = said.split(" · ")[0].strip()
        named: list[Line] = []
        for other in list(plan.lines) + list(parts):
            name = other.step or ""
            if not name or other is part or name in (part.step, heading.step) or other.heading:
                continue
            if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", said, re.I) and other not in named:
                named.append(other)
        waiting = [other.step for other in named if other.state != DONE]
        if waiting:
            part.state = WAITING
            # Waits on it, is not made of it (block 17, section 2).
            part.waits_on = sorted(set(part.waits_on) | set(waiting))
            how = re.sub(r"^buy (it|all [\d,]+) now from ", lambda m: f"buy {m.group(1)} from ", part.how or "")
            part.how = _join(how, f"after {_names_in_this_plan(waiting)} (in this plan)")
        elif not named:
            part.explain = _join(part.explain, f"what {heading.step} asks: {said}")

    def _one_action_over_and_over(self, heading: Line, record: Mapping[str, Any]) -> bool:
        """A collection whose parts are all places on one map: one row, counted.

        Every part of Illuminating Amnytas is a waypoint or a point of interest
        of Amnytas, so the row says how many are still dark.  A collection whose
        parts are different things to get is opened up as before.
        """
        from .by_hand import words_for

        try:
            found = self.everywhere.parts_are_places(record)
        except Exception:                            # noqa: BLE001 - no map data is an answer
            found = None
        if found is None:
            return False
        where, total = found
        account = self.graph.account
        progress = (account.achievement(int(record["id"]))
                    if account is not None and record.get("id") else None)
        done_parts = int(getattr(progress, "current", 0) or 0)
        left = max(0, total - done_parts)
        said = words_for(record)
        about = {"left": f"{left:,}", "done": f"{done_parts:,}", "total": f"{total:,}",
                 "map": where, "chest": "", "item": heading.step, "collection": heading.step,
                 "seller": "", "cost": ""}
        if said:
            heading.get = (f"{said['left_to_do'].format_map(about)} \u00b7 "
                           f"{said['so_far'].format_map(about)}")
            heading.explain = " ".join(one.format_map(about)
                                       for one in said.get("explain") or ()
                                       if "{chest}" not in one and "{item}" not in one)
        else:
            heading.get = f"{left:,} of {total:,} still to do"
        heading.get_copper = None
        heading.how = _join(heading.how.split("; next: ")[0],
                            str(record.get("requirement") or ""))
        heading.marked = SEEN_BY_THE_API
        heading.can_tick = False
        return True

    def _part_lines(self, step: Any, plan: Plan,
                    seen: set[tuple[int | None, str]]) -> list[Line]:
        """One part of a collection, planned exactly as a goal item is.

        A part that names an item goes through the cost model like everything
        else on the plan: a recipe or a forge with its inputs beneath it, a
        vendor with its place, an earn with where.  Naming it and stopping -
        "Meditation Logbook: earn, a part of Coalescence I: Unbridled" - is not
        a step anybody can do, and the requirement walk's road check is all that
        line ever went through.

        The shelf is handed out once across the whole plan, so this prices
        against what the goal's own route has left rather than starting again
        with a full shelf.
        """
        item = (self.graph.reference.items.get(int(step.item_id))
                if step.item_id is not None else None)
        result = None
        if item is not None:
            try:
                result = self.graph.cost_more(item, 1)
            except Exception:                    # noqa: BLE001 - a gap is an answer
                result = None
        if result is None or not result.steps:
            seen.add((step.item_id, step.what))
            line = self._walk_line(step, plan)
            return [line] if line is not None else []
        # _walk appends straight onto the plan; the lines have to be gathered so
        # they can be put back underneath their collection.
        before = len(plan.lines)
        self._walk(result.steps, plan, seen, depth=0)
        fresh = plan.lines[before:]
        del plan.lines[before:]
        note = getattr(step, "note", "")
        if note:
            root = next((l for l in fresh if l.step == step.what), None)
            # Only where the cost model found nothing better: a vendor with a
            # place beats the collection's own sentence about it.
            if root is not None and (root.state == BLOCKED or root.source == "unknown"):
                root.how = note
                if root.unblock:
                    root.unblock = note
        return fresh

    def _ticked_parts(self, project: Project) -> frozenset[int]:
        """Which parts of a collection project he has already got."""
        return self._ticked(project.achievement_id)

    def _ticked(self, achievement_id: int | None) -> frozenset[int]:
        """Which parts of a collection he has already got.

        The API calls them bits and numbers them from zero in the same order the
        achievement lists them, so the position in the walk is the bit.
        """
        account = self.graph.account
        if achievement_id is None or account is None:
            return frozenset()
        progress = account.achievement(int(achievement_id))
        if progress is None:
            return frozenset()
        if getattr(progress, "done", False):
            record = self.achievements.get(int(achievement_id)) or {}
            return frozenset(range(len(record.get("bits") or ())))
        return frozenset(getattr(progress, "bits", ()) or ())

    def _walk_line(self, step: Any, plan: Plan) -> Line | None:
        """One requirement from the walk, as a plan line."""
        kind = WALK_KIND_OF.get(step.kind, EARN)
        account = self.graph.account
        have = 0
        if step.item_id is not None and account is not None:
            have = account.owned_anywhere(step.item_id)
        need = 1
        line = Line(state=READY if step.resolved else BLOCKED, kind=kind, step=step.what,
                    need=need, have=have, item_id=step.item_id,
                    achievement_id=getattr(step, "achievement_id", None),
                    get=not_priced(why_not_priced(step)), how=step.source or "",
                    source=f"walk:{step.kind}",
                    marked=SEEN_BY_THE_API)
        if have >= need:
            line.state, line.marked, line.get, line.time = DONE, "done", "nothing", "done"
            return line
        if not step.resolved:
            line.unblock = step.why or NOT_KNOWN_HOW
        self._remedy(line, step)
        self._part_road(line, step)
        if not line.time:
            self._time(line, Step(kind="unknown", item_id=step.item_id, name=step.what,
                                  quantity=need, total=None, confidence="unknown"))
        return line

    def _part_road(self, line: Line, step: Any) -> None:
        """Where a requirement is actually got, when no remedy covers it.

        A collection part is the clearest case.  "A part of Coalescence I:
        Unbridled: the collection says how" says where the step came from and
        nothing about where he goes.  The wiki's own collection hint says it in
        the game's words - which NPC, in which map - the acquisition facts say
        the rest, and its prose is better than silence.  A part replaces that
        sentence rather than adding to it: which collection it belongs to is
        said once, by the heading above it.
        """
        if line.state == DONE or step.kind in ("mastery", "story", "hero_point", "achievement"):
            return
        a_part = str(step.source or "").startswith("a part of")

        def said(words: str) -> None:
            line.how = words if a_part else _join(line.how, words)
            if line.unblock:
                line.unblock = line.how

        # In this order, and the order is the point: the wiki's hint for this
        # part, then the wiki's own words about this part, then what the
        # achievement asks of him.  The first two are about the part; the last
        # is about the collection, and is the same for every part it has.
        hint = self.index.collection_hint(step.what) if self.index is not None else None
        if hint:
            said(hint)
            return
        prose = self.acquisition_text.get(step.what)
        if prose and a_part:
            said(_join(_shorten(prose, PROSE_ON_A_LINE), CHECK_IN_GAME))
            line.unconfirmed = True
            return
        note = getattr(step, "note", "")
        if note:
            said(note)
            return
        road = self._open_road(step.what)
        if road is not None:
            line.kind = road[0]
            said(road[1])
            if line.state == BLOCKED:
                line.state, line.unblock = READY, ""
            return
        shut = self._closed_road(step.what)
        if shut:
            said(f"the only road on record: {shut}")
            if line.state != DONE:
                line.state = BLOCKED
            return
        prose = self.acquisition_text.get(step.what)
        if prose:
            # Prose is not a measurement, so it says so on the line rather than
            # being presented as a road with a price and a place.
            said(_join(self._in_a_few_words(line, prose), CHECK_IN_GAME))
            line.unconfirmed = True
            return
        if a_part:
            # Never a bare name - and never "nothing on record" before every
            # source has been asked (block 11, section 1).  Ninety-three parts of
            # his Obsidian Light Pants plan were places on ArenaNet's own map.
            way = self._known_way(step.what, getattr(step, "item_id", None))
            if way is not None:
                line.kind = way.kind or line.kind
                if way.waypoint and way.waypoint not in line.waypoints:
                    line.waypoints.append(way.waypoint)
                said(way.words)
                if line.state == BLOCKED:
                    line.state, line.unblock = READY, ""
                return
            # Not blocked: the game is not stopping him, Compass simply has no
            # way on record (block 11, section 2).
            said(NOT_KNOWN_ROW)
            line.state, line.unblock = NOT_KNOWN, ""
            line.unconfirmed = True

    def _not_unlocked(self, record: Mapping[str, Any], line: Line | None = None) -> str:
        """Why the game has not given him this collection yet, or "".

        A collection flagged RequiresUnlock that his achievements do not mention
        at all has not been unlocked: the API lists an achievement once it is
        started, so silence about one that must be unlocked is the answer.  What
        unlocks it is on the collection's own wiki page, under Notes.

        The row says what unlocks it, in short words made from the wiki's own
        sentence (block 13, section 1a); the whole sentence - "Actually, you
        need to craft Unbound ..." - goes behind the row's "i", cleaned of its
        markup (block 12, section 6c).
        """
        said = self._what_the_wiki_says_unlocks(record)
        if said is None:
            return ""
        if not said:
            # No source has a sentence for it: the collection's own parts are
            # asked, and one sold behind a requirement of its own is named with
            # what its page says (block 14, section 4a; list item 57).
            try:
                parts = self.everywhere.parts_that_open(record) if self.everywhere is not None else []
            except Exception:                            # noqa: BLE001 - no answer is "nothing on record"
                parts = []
            if parts and line is not None:
                for part in parts:
                    line.explain = _join(line.explain, _no_markup(part.whole))
            return " · ".join([NOT_KNOWN_UNLOCK] + [part.words for part in parts])
        whole = _no_markup(said)
        if line is not None:
            line.explain = _join(line.explain, whole)
        return what_unlocks_in_short(whole)

    def _what_the_wiki_says_unlocks(self, record: Mapping[str, Any]) -> str | None:
        """None when the collection is open to him; else the wiki's sentence, or ""."""
        if "RequiresUnlock" not in (record.get("flags") or ()):
            return None
        account = self.graph.account
        if account is None or not account.area_observed("achievements"):
            return None
        if int(record.get("id") or 0) in (account.achievements or {}):
            return None
        name = str(record.get("name") or "")
        # The wiki's own sentence, loaded once per game build (block 11,
        # section 4b).  Before this load, 363 of his 365 locked collections had
        # nothing to say and the row admitted only that Compass had not looked.
        try:
            said = self.everywhere.what_unlocks(name)
        except Exception:                                # noqa: BLE001 - no load is an answer
            said = ""
        said = said or self.acquisition_text.get(name) or ""
        return re.sub(r"^Notes\.?\s*", "", said).strip(" .;")

    def _waits_for_the_one_before(self, record: Mapping[str, Any]) -> str:
        """The collection the game unlocks this one after, if there is one."""
        for earlier in record.get("prerequisites") or ():
            other = self.achievements.get(int(earlier))
            name = str((other or {}).get("name") or "")
            if not name:
                continue
            account = self.graph.account
            progress = (account.achievement(int(earlier))
                        if account is not None and account.area_observed("achievements") else None)
            if progress is not None and getattr(progress, "done", False):
                continue
            return name
        return ""

    def _collection_line(self, record: Mapping[str, Any], *, because: str) -> Line:
        """A collection the plan needs, with how far along it is."""
        name = str(record.get("name") or "a collection")
        bits = list(record.get("bits") or ())
        account = self.graph.account
        progress = account.achievement(int(record["id"])) if account is not None and record.get("id") else None
        done = getattr(progress, "done", False)
        current = int(getattr(progress, "current", 0) or 0)
        total = _how_many(record, progress)
        line = Line(state=DONE if done else READY, kind=COLLECT, step=name,
                    need=max(1, total), have=current if not done else max(1, total),
                    achievement_id=int(record["id"]) if record.get("id") else None,
                    get=not_priced(NOT_PRICED_AT_ALL), source="walk:collection",
                    how=f"the collection that rewards {because}")
        self._name_what_it_counts(line, record)
        if done:
            line.marked, line.get, line.time = "done", "nothing", "done"
            line.can_tick = False
            return line
        if progress is None:
            line.state = BLOCKED
            line.unblock = ("your achievement progress has not been recorded, so how far along this "
                            "collection is cannot be said - unknown, check in game")
            line.how = _join(line.how, line.unblock)
            line.time = NOT_MEASURED
            line.marked = SEEN_BY_THE_API
            return line
        line.marked = SEEN_BY_THE_API
        line.time = NOT_MEASURED
        locked = self._not_unlocked(record, line)
        if locked:
            # The game has not given him this one yet, so "0 of 10 done" reads
            # as though he had started it.
            line.state = BLOCKED
            line.unblock = f"not unlocked yet: {locked}"
            line.how = _join(f"not unlocked yet: {locked}", CHECK_IN_GAME)
            line.unconfirmed = True
            return line
        after = self._waits_for_the_one_before(record)
        if after:
            line.state = WAITING
            line.needs = sorted(set(line.needs) | {after})
            line.how = _join(line.how, f"needs {after} first; "
                                       f"the game unlocks this collection after it")
        nxt = self._next_bit(record, progress)
        line.how = _join(line.how, f"{current:,} of {total:,} done" + (f"; next: {nxt}" if nxt else ""))
        return line

    def _next_bit(self, record: Mapping[str, Any], progress: Any) -> str:
        """The next part of a collection he has not got, and where to get it."""
        bits = list(record.get("bits") or ())
        done = set(getattr(progress, "bits", ()) or ())
        from .walk import _bit_step

        for position, bit in enumerate(bits):
            if position in done or not isinstance(bit, Mapping):
                continue
            # ONE namer, the walk's, which names a part by its own type (block 14,
            # section 4b-i; list item 60).  This looked ANY part's id up among the
            # items, so a skin or a miniature was named after whatever item has the
            # same number: "Emergency Jade Shield (backfired)" on the step "Feed a
            # passion fruit to your raven chick".
            name = _bit_step(self.graph, bit, "collection", self.index,
                             collection=str(record.get("name") or "")).what
            hint = self.index.collection_hint(name) if (self.index is not None and name) else None
            where = _waypoint(hint or "")
            return f"{name}{f' - {hint}' if hint else ''}{f' {where}' if where else ''}"
        return ""

    def _name_what_it_counts(self, line: Line, record: Mapping[str, Any]) -> None:
        """An achievement with no parts of its own counts other achievements.

        ArenaNet gives "Path of the Ascension I: The Thrill of Battle" no bits
        and says only "Complete all 11 Path of Ascension I achievements"; the
        eleven are named on the category's own wiki page, and each of them is
        an achievement his account has its own progress on (block 11, section
        4d).  They go behind the row's own icon, like a collection's parts.
        """
        if record.get("bits") or line.achievement_id is None:
            return
        try:
            counted = self.everywhere.counted_by(int(line.achievement_id))
        except Exception:                                # noqa: BLE001 - no load is an answer
            counted = ()
        if not counted:
            return
        account = self.graph.account
        said = []
        for part_id, name in counted:
            progress = (account.achievement(int(part_id))
                        if account is not None and part_id else None)
            if progress is not None and getattr(progress, "done", False):
                said.append(f"{name} (done)")
            elif progress is not None and int(getattr(progress, "current", 0) or 0):
                said.append(f"{name} ({int(progress.current):,} of "
                            f"{int(getattr(progress, 'maximum', 0) or 0):,})")
            else:
                said.append(name)
        line.explain = _join(line.explain,
                             f"It counts {len(counted):,} achievements: " + "; ".join(said) + ".")

    def _reward_remedy(self, line: Line, record: Mapping[str, Any]) -> None:
        """An item a collection rewards: say which collection, and how far on."""
        name = str(record.get("name") or "a collection")
        account = self.graph.account
        progress = account.achievement(int(record["id"])) if account is not None and record.get("id") else None
        current = int(getattr(progress, "current", 0) or 0)
        total = _how_many(record, progress)
        line.kind = COLLECT
        line.can_tick = True                  # the API cannot see him claiming it
        if progress is not None and getattr(progress, "done", False):
            # Finished.  The requirement is met and that is the end of it: the
            # reward was collected when he finished it, most likely years ago,
            # and was spent on whatever he was making at the time.  Calling this
            # "ready, claim the reward" would put work on the plan that does not
            # exist.
            line.state = DONE
            line.unblock = ""
            line.how = f"the collection {name} is finished"
            line.get, line.get_copper, line.time = "nothing", 0, "done"
            line.have = max(line.have, line.need)
            line.marked = "done"
            line.can_tick = False
            return
        line.state = BLOCKED if line.state != WAITING else line.state
        locked = self._not_unlocked(record, line)
        if locked:
            # The game has not given him this collection, so a count of its
            # parts reads as though he had started it - here as much as on the
            # collection's own heading.
            line.unblock = f"finish the collection {name}; not unlocked yet: {locked}"
            line.how = line.unblock
            line.marked = SEEN_BY_THE_API
            line.can_tick = False
            line.unconfirmed = True
            return
        self._name_what_it_counts(line, record)
        line.unblock = f"finish the collection {name}" + (f", {current:,} of {total:,} done" if total else "")
        nxt = self._next_bit(record, progress) if progress is not None else ""
        if nxt:
            line.unblock += f"; next: {nxt}"
        line.how = line.unblock
        line.marked = SEEN_BY_THE_API
        line.can_tick = False

    def _gone(self, name: str) -> str:
        """Why this thing is no longer in the game, or "" when it still is.

        An offer being withdrawn and a *thing* being withdrawn are different
        questions, and the second one settles everything: a route that depends
        on a discontinued item is not a route, however well the engine can price
        it.
        """
        if self.data is None or not name:
            return ""
        return self.data.gone(name)

    # -- a road that is actually open today -----------------------------------

    #: What an acquisition fact says the road is, and how good a road it is.
    #: A guaranteed drop beats a chance one; something he can go and do beats a
    #: vendor, because a vendor is what was blocked in the first place.
    ROADS: Mapping[str, tuple[str, str, str]] = {
        "Gathered item": (EARN, "Gathered from", "gather it from"),
        "Contains item": (EARN, "Contained in", "it comes out of"),
        "Rewards item": (EARN, "Rewarded by", "rewarded by"),
        "Drops item": (EARN, "Dropped by", "dropped by"),
        "Sells item": (BUY, "Has vendor", "sold by"),
    }
    #: Which kind of road to show first.  Something he *does* comes before
    #: something he opens: "one of eighteen legendary bounties in the Desert
    #: Highlands" is an instruction, "it comes out of the Queen Ishraa chest" is
    #: a fact about a chest he has never seen.
    #: What to call several roads of one kind, in the game's words.
    ROAD_WORD: Mapping[str, str] = {
        "Rewards item": "events and bounties", "Contains item": "containers",
        "Gathered item": "places to gather it", "Drops item": "things that drop it",
        "Sells item": "vendors",
    }

    ROAD_ORDER: Mapping[str, int] = {"Rewards item": 0, "Gathered item": 1, "Drops item": 2,
                                     "Contains item": 3, "Sells item": 4}

    def _opens_itself(self, source_page: str, name: str, line: Line | None) -> bool:
        """Whether "it comes out of <page>" names the very item the row is about,
        by the item's id - the one rule, in the lookup (block 14, section 4b-iii)."""
        try:
            item_id = getattr(line, "item_id", None)
            if item_id is None:
                item_id = getattr(self.everywhere.item_named(name), "id", None)
            return bool(self.everywhere.comes_out_of_itself(source_page, item_id))
        except Exception:                                # noqa: BLE001 - a lookup that will not answer
            return False

    def _source_words(self, verb: str, where: str, name: str, line: Line | None) -> str:
        """"it comes out of <page>", or which is which when the page shares the
        row's own name - the one rule, in the lookup (block 15, section 1d)."""
        try:
            return self.everywhere.source_words(verb, where, row_name=name,
                                                item_id=getattr(line, "item_id", None))
        except Exception:                                # noqa: BLE001 - a lookup that will not answer
            return f"{verb} {where}"

    def _open_road(self, name: str, line: Line | None = None) -> tuple[str, str] | None:
        """The best road the wiki records that is not the blocked one.

        The cost model picks the cheapest road it can price, and sometimes that
        road is shut - a festival vendor when the festival is not on.  The wiki
        knows eleven other ways to get an Orrian Pearl, and a plan line should
        show one he can walk today rather than one he cannot.

        Returns ``(kind, how)`` or nothing.  Historical roads are already left
        out; a chance is always said to be a chance.
        """
        if self.data is None:
            return None
        best: tuple[tuple[int, int], str, str, str, str] | None = None
        roads = 0
        kinds: list[tuple[str, str]] = []
        for fact in self.data.for_page(name, group="acquisition"):
            road = self.ROADS.get(fact.property)
            if road is None:
                continue
            kind, field, verb = road
            where = ((fact.extra or {}).get(field) or [""])[0]
            if not where:
                continue
            if kind == EARN and fact.property == "Contains item" and self._opens_itself(where, name, line):
                continue          # a thing does not come out of itself (block 14, 4b-iii)
            if self._gone(where):
                continue          # that container or vendor's thing has gone
            roads += 1
            kinds.append((fact.property, where))
            odds = " ".join((fact.extra or {}).get("Has contained item chance")
                            or (fact.extra or {}).get("Has dropped item chance")
                            or (fact.extra or {}).get("Has rewarded item chance") or ())
            sure = 0 if odds.strip().lower() == "guaranteed" else 1
            rank = (sure, self.ROAD_ORDER.get(fact.property, 9))
            said = self._source_words(verb, where, name, line)
            if odds and odds.strip().lower() != "guaranteed":
                said += f" ({odds.strip().lower()})"
            if best is None or rank < best[0]:
                best = (rank, kind, said, fact.property, where)
        if best is None:
            return None
        # How many of the same kind there are, so "one of eighteen legendary
        # bounties" reads as the instruction it is rather than as one bounty.
        same = sum(1 for prop, _ in kinds if prop == best[3])
        said = best[2]
        if same > 1:
            said = f"one of {same} {self.ROAD_WORD.get(best[3], 'places')}: {best[2]}"
        others = roads - same
        if others > 0:
            said += f"; or {others} other way" + ("" if others == 1 else "s")
        # An event is a thing he goes and does, and a name is not an
        # instruction: what the event's own page says about starting it goes on
        # the line, with the place and its chat code.
        starts = ""
        if best[3] == "Rewards item" and best[4]:
            self.named_events.add(best[4])
            starts = self._how_the_event_starts(best[4])
            said = _join(said, starts)
        # The wiki's general prose about the thing is the fallback for a line
        # with no instruction on it.  Once the event's own page has said how to
        # begin, quoting the prose as well makes the line longer and says less.
        prose = self.acquisition_text.get(name, "")
        if prose and not starts:
            said += f"; {self._in_a_few_words(line, prose)}" if line is not None else ""
        return best[1], said

    def _how_the_event_starts(self, page: str) -> str:
        """The event page's own sentence about starting, with where to go.

        Nothing is invented here.  A page Compass has not read yet, and a page
        that says nothing about starting, both read as the page being silent.
        """
        found = self.event_facts.get(page)
        if found is None:
            return ""
        parts = [found.said]
        if found.where and found.where.lower() not in found.said.lower():
            parts.append(found.where)
        if found.waypoint:
            parts.append(found.waypoint)
        return " · ".join(p for p in parts if p)

    def _closed_road(self, name: str) -> str:
        """The only road on record, when every road on record has closed.

        "Nothing on record says where this comes from" is untrue when the wiki
        has a Battle Master who sold it until 2016.  Naming it is worth more
        than silence - it tells him the trail was real and where it went - as
        long as the line says plainly that it is shut, and stays blocked.
        """
        if self.data is None:
            return ""
        for fact in self.data.closed_for(name, group="acquisition"):
            road = self.ROADS.get(fact.property)
            if road is None:
                continue
            _, field, verb = road
            where = ((fact.extra or {}).get(field) or [""])[0]
            if where:
                return f"{verb} {where}, {fact.closed_because}"
        return ""

    # -- what to do about a blocked line --------------------------------------

    def _remedy(self, line: Line, step: Any) -> None:
        """A blocked requirement turned into today's action, with a place.

        "Needs Advanced Logistics" is a fact.  "Train tier 5 of Pact Commander,
        2 mastery points, you have 7 free in Tyria" is something he can go and
        do, and that is the difference the plan is for.
        """
        account = self.graph.account
        if step.kind == "mastery":
            line.how = _join(line.how, self._mastery_remedy(step))
            line.unblock = line.unblock and line.how
        elif step.kind == "story":
            furthest = account.furthest_in_story(str(step.what)) if account is not None else None
            if furthest:
                line.how = _join(line.how, f"finish {step.what}; {furthest} is furthest")
            else:
                line.how = _join(line.how, f"finish {step.what}; no character's story progress is recorded - "
                                           f"unknown, check in game")
            line.unblock = line.unblock and line.how
        elif step.kind == "hero_point":
            line.how = _join(line.how, HERO_POINTS_UNCHECKABLE)
            line.unblock = line.how
        elif step.kind == "achievement":
            record = self.achievements.get(step.achievement_id) if step.achievement_id else None
            if record:
                self._reward_remedy(line, record)

    def _mastery_remedy(self, step: Any) -> str:
        """The tier by its in-game number and name, its cost, and the free points.

        The API's ``level`` is the zero-based index of the highest trained tier,
        so the number a person sees in the game is always one more than that.
        The screen always shows the number in the game.
        """
        wanted = str(step.what)
        account = self.graph.account
        track = None
        tracks = getattr(self.graph.reference, "mastery_names", ()) or ()
        for name, mastery_id, index, label in tracks:
            if name and name in wanted.lower():
                track = (mastery_id, index, label)
                break
        if track is None:
            return f"train {wanted} - {NOT_KNOWN_TRACK}"
        mastery_id, index, label = track
        # The API's level is the zero-based index of the highest trained tier, so
        # the number a person sees in the game is always one more.  The screen
        # shows the number in the game, always.
        tier = index + 1
        record = self.masteries.get(mastery_id) or {}
        track_name = str(record.get("name") or "that track")
        region = str(record.get("region") or "")
        levels = record.get("levels") or ()
        costs = 0
        if index < len(levels) and isinstance(levels[index], Mapping):
            costs = int(levels[index].get("point_cost") or 0)
        held = account.mastery_unlocked(mastery_id, index) if account is not None else None
        if held:
            return f"tier {tier} of {track_name}, {label}, is already trained"
        free = account.mastery_points_free(region) if (account is not None and region) else None
        cost = f", {counted(costs, 'mastery point')}" if costs else ""
        if isinstance(free, int):
            points = f"; you have {free:,} free in {region}"
        elif region:
            points = f"; your free {region} mastery points have not been recorded - unknown, check in game"
        else:
            points = f"; {NOT_KNOWN_REGION}"
        where = (f"; earn them from {region} mastery insights and story" if region
                 else "; earn them from that region's mastery insights and story")
        return f"train tier {tier} of {track_name}, {label}{cost}{points}{where}"

    # -- the tree ------------------------------------------------------------

    def _demand(self, steps: Iterable[Step]) -> dict[tuple[int | None, str], tuple[int, int, int | None]]:
        """How many of each thing the whole plan wants, added up over its parents.

        The cost model asks its question per parent: the Spirit of the Springer
        needs seventy-five Elegy Mosaics, and so do the Jackal, the Skimmer and
        the Raptor, and two hundred and fifty Funerary Incense need seven
        hundred and fifty more.  One line per thing is right - he goes and earns
        them once - but the number on that line is all of them, not the first
        parent's share.
        """
        wanted: dict[tuple[int | None, str], tuple[int, int, int | None]] = {}

        def count(nodes: Iterable[Step], within: tuple[int | None, str] | None = None) -> None:
            """Walk the tree, adding up what each thing is wanted for."""
            for node in nodes:
                if node.kind == "recovered" or _is_a_loop(node):
                    # A route the cost model abandoned because it runs in a
                    # circle is an explanation, not a need: counting it made his
                    # Perfect Mist Core read "need 2" (block 11, section 1).
                    continue
                key = (node.item_id, node.name)
                if key == within:
                    # The seed of the thing's own promotion: a forge that makes
                    # two hundred Vicious Claws out of lesser ones wants one
                    # Vicious Claw per throw, and those twenty-eight are part of
                    # the two hundred, not twenty-eight more wanted.
                    continue
                # A wallet currency is counted whole, even where the wallet
                # already covers that purchase: the row says what the PLAN
                # wants of it, and "need 70, have 60" was the plan counting
                # only what his own sixty had not already paid for (block 11,
                # section 5).  It still earns no row of its own where nothing
                # is left to earn - that is _act_on's business, and _walk's.
                if _act_on(node) or (node.kind == "currency" and node.name != "Coin"):
                    if within is not None:
                        # Which parent wanted how much of it, so a cost shared by
                        # several is split between them rather than given whole
                        # to each.
                        shares = self.wants.setdefault(within, {})
                        shares[key] = shares.get(key, 0) + max(0, int(node.quantity or 0))
                    quantity, have, total = wanted.get(key, (0, 0, 0))
                    quantity += max(0, int(node.quantity or 0))
                    have += max(0, int(node.have or 0))
                    # One unpriced parent makes the whole of it unpriced: half a
                    # figure is worse than none.
                    total = None if (total is None or node.total is None) else total + node.total
                    wanted[key] = (quantity, have, total)
                    # The node that speaks for this thing is the one that gets
                    # the rest of it.  A node reporting what he already holds
                    # knows no route, and a line wearing its kind says "have"
                    # over a shortfall with nothing under it.
                    before = self.speaks_for.get(key)
                    if before is None or (_OBTAINS.get(node.kind, 9)
                                          < _OBTAINS.get(before.kind, 9)):
                        self.speaks_for[key] = node
                if node.children and node.kind in DESCEND_INTO:
                    count(node.children, key)

        count(steps)
        return wanted

    def _walk(self, steps: Iterable[Step], plan: Plan, seen: set[tuple[int | None, str]],
              *, depth: int) -> None:
        """Every node he must act on, once each, deepest need first.

        A thing that appears under two different parents is one line, not two:
        the plan is a list of things to do, and doing it once is enough.  What it
        needs is the sum over every parent that wants it.
        """
        if depth == 0:
            # Merged, never replaced: a collection's parts are costed in trees of
            # their own, and each of those walks would otherwise hand the plan a
            # fresh set of totals belonging to that part alone.
            for key, (quantity, have, total) in self._demand(steps).items():
                before = self.demand.get(key)
                if before is None:
                    self.demand[key] = (quantity, have, total)
                    continue
                was_quantity, was_have, was_total = before
                self.demand[key] = (
                    was_quantity + quantity, was_have + have,
                    None if (was_total is None or total is None) else was_total + total)
        for step in steps:
            if len(plan.lines) >= self.max_lines:
                plan.notes.append(
                    f"the plan stops at {self.max_lines:,} steps; the rest are folded into their parents")
                return
            key = (step.item_id, step.name)
            if step.children and step.kind in DESCEND_INTO:
                # Its inputs first: he cannot craft the thing before he holds
                # what goes into it, and the order of the plan is the order of
                # the doing.  A vendor's price is walked too - 250 Orrian Pearls
                # is a step, and the festival it needs is what makes it wait.
                self._walk([c for c in step.children
                            if c.kind != "recovered" and not _is_a_loop(c)],
                           plan, seen, depth=depth + 1)
            if key in seen or not _act_on(step):
                continue
            seen.add(key)
            speaker = self.speaks_for.get(key, step)
            line = self._line(speaker, plan)
            if line.source != "open-road":
                # Added to, never replaced: the line may already know it waits on
                # a collection the vendor asks for, and that is as real a need as
                # anything in the cost tree.
                line.needs = sorted(set(line.needs) | {
                    c.name for c in speaker.children
                    if c.kind != "recovered" and _act_on(c) and (c.item_id, c.name) != key})
            plan.lines.append(line)

    def _not_known_never_blocks(self, plan: Plan) -> None:
        """What waits on a row nobody knows a way to WAITS; it is not blocked.

        Block 11, section 2: BLOCKED is kept for a road the game shuts today.
        """
        unknown = {l.step for l in plan.lines if l.state == NOT_KNOWN}
        for line in plan.lines:
            if line.state != BLOCKED or not unknown:
                continue
            if set(line.needs + line.waits_on) & unknown and not line.unblock:
                line.state = WAITING

    def _pass_on_waiting(self, plan: Plan) -> None:
        """A step is only ready when everything under it can be done now.

        Children are walked before their parents, so one forward pass settles
        it.  Something blocked below blocks the step above; something that has
        to wait below makes the step above wait; everything else stays ready.
        A step it waits on counts here as much as one it is made of.
        """
        by_name = {line.step: line for line in plan.lines}
        for line in plan.lines:
            if line.state in (DONE, BLOCKED) or not (line.needs or line.waits_on):
                continue
            below = [by_name[name] for name in line.needs + line.waits_on if name in by_name]
            stopped = [b for b in below if b.state == BLOCKED]
            waiting = [b for b in below if b.state == WAITING or b.lead_days > 0]
            if stopped or waiting:
                # An input of this plan is not done, which is what WAITING means.
                # Why that input is not done is its own line's business: BLOCKED
                # is for something shut from outside, and is never inherited.
                line.state = WAITING
                below_it = stopped or waiting
                # Not the ones the row already names: a line that reads "after
                # Champion's Wings of Glory (in this plan)" does not also read
                # "needs Champion's Wings of Glory first" (block 11, section 2).
                below_it = [b for b in below_it if b.step not in (line.how or "")]
                if not below_it:
                    continue
                said = (f"needs {_names(below_it)} first"
                        + (", and that is blocked" if stopped else ""))
                if "needs " not in (line.how or ""):
                    line.how = _join(line.how, said)

    def _chain(self, plan: Plan) -> None:
        """How long each step takes counting everything that must happen first.

        A sixteen-day farm that cannot start until a story chapter is finished is
        not sixteen days away, it is sixteen days *after* the chapter.  So each
        line's chain is its own wait plus the longest chain below it, and the
        step to start today is the first doable one on the longest chain - not
        the farm at the end of it.

        Children come before their parents in the list, so one forward pass
        settles it.
        """
        by_name = {line.step: line for line in plan.lines}
        for line in plan.lines:
            below = [by_name[name] for name in line.needs + line.waits_on
                     if name in by_name and by_name[name] is not line]
            line.chain_days = line.lead_days + max((b.chain_days for b in below), default=0)
            line.chain_from = max(below, key=lambda b: b.chain_days).step if below and any(
                b.chain_days for b in below) else ""

    #: A timed event this close is something to go and do now rather than
    #: something to plan around.
    WITHIN = _dt.timedelta(hours=1)

    def _event_for(self, line: Line) -> tuple[str, Mapping[str, Any]] | None:
        """The scheduled event this line is asking him to go to, if it is one."""
        if line.kind != EARN or not self.events:
            return None
        # A whole name, never the world's day-night clock, and never a meta
        # the row names only as its other way: "1 a day from the Verdant Brink
        # meta chest" matched "Day" and put the day's clock on a row whose
        # chest comes from a night meta (block 12, sections 6d and 6e).
        from ..schedule import named_in

        return named_in(f"{line.step}; {line.how}", self.events)

    def _timed(self, plan: Plan) -> None:
        """A line that waits for a clock says when the clock next comes round.

        The game runs metas and timed bosses on a schedule, and "pace not
        measured yet" is the wrong answer for something that starts at half past
        ten.  What the line gets is the next start and where to go - never how
        long it lasts, which the owner cut from every event line on 2026-09-13.
        """
        for line in plan.lines:
            if line.state != READY or line.heading:
                continue
            found = self._event_for(line)
            if found is None:
                continue
            name, event = found
            window = next_window(event, self.now)
            if window is None:
                continue
            start = window[0]
            # A window that has already opened is not something to be at later:
            # it is on, and the line says so rather than quoting a time that has
            # gone past.  Neither form is a duration.
            line.time = ("on now" if start <= self.now
                         else f"next at {start.astimezone():%H:%M}")
            where, code = where_words(event)
            if where:
                line.how = _join(line.how, where)
            if code and code not in line.waypoints:
                line.waypoints.append(code)
            if start - self.now <= self.WITHIN:
                line.start_now_at = f"{start.astimezone():%H:%M}"
                line.start_now_because = (
                    f"{name} {'is on now, since' if start <= self.now else 'starts at'} "
                    f"{line.start_now_at}; it is on a clock, so it is this window or the next")

    def _first_doable(self, plan: Plan, line: Line) -> Line:
        """The first thing on this line's chain that he can actually go and do."""
        by_name = {l.step: l for l in plan.lines}
        seen: set[str] = set()
        current = line
        while True:
            below = [by_name[name] for name in current.needs + current.waits_on
                     if name in by_name and name not in seen and by_name[name].state != DONE]
            if not below:
                return current
            nxt = max(below, key=lambda b: b.chain_days)
            if nxt.chain_days == 0 and current.lead_days:
                return current
            seen.add(nxt.step)
            current = nxt

    def _the_pictures(self, plan: Plan) -> None:
        """The icon and rarity of what each row names.

        His words: "wherever we name an item".  The row is the one place that
        knows what it names, so the picture is worked out here once and every
        screen that draws the row - the plan, the Command Center's Do next, the
        strip of what is shut - shows the same one (block 11, section 11).

        A row naming a wallet currency gets the wallet's own picture and no
        rarity, because a currency has none.  A row naming something the game
        gives no picture for keeps nothing: an empty square is worse than none.
        """
        items = self.graph.reference.items
        pictures = getattr(self.graph.reference, "currency_icons", {}) or {}
        for line in plan.lines:
            item = items.get(int(line.item_id)) if line.item_id else None
            if item is not None:
                line.icon = getattr(item, "icon", "") or ""
                line.rarity = getattr(item, "rarity", "") or ""
                continue
            if not self._currency_ids:
                self._currency_ids = {str(said): int(cid)
                                      for cid, said in (self.graph.reference.currencies or {}).items()}
            currency_id = self._currency_ids.get(line.step)
            if currency_id is not None:
                line.icon = pictures.get(currency_id, "")
                line.rarity = ""
                line.currency_id = int(currency_id)

    def _in_the_wallet(self, name: str) -> int | None:
        """How much of a currency he holds, by its name, or None if not a currency."""
        account = self.graph.account
        if account is None or not getattr(account, "wallet", None):
            return None
        if not self._currency_ids:
            self._currency_ids = {str(said): int(cid)
                                  for cid, said in (self.graph.reference.currencies or {}).items()}
        currency_id = self._currency_ids.get(name)
        if currency_id is None:
            return None
        return int(account.wallet.get(currency_id, 0))

    def _held(self, item_id: int | None, from_the_engine: int) -> int:
        """How many he has, counting the armory and what is worn.

        The cost engine counts only what could be sold, because that is what a
        route may consume.  A plan line answers "do you have this", and a
        precursor on a character's back is a yes.
        """
        account = self.graph.account
        if account is None or item_id is None:
            return from_the_engine
        armory = account.in_armory(item_id)
        return from_the_engine + (armory if armory else len(account.equipped_by(item_id)))

    #: What a row's how cell shows (projects.js draws them there): the words, the
    #: waypoint chips, whose recipe it is, a disagreement, "unconfirmed", and the
    #: rest of the explanation behind its icon.
    _THE_HOW_CELL = ("how", "waypoints", "told_by", "disagrees", "unconfirmed", "explain")

    def _say_it_is_held(self, line: Line, step: Step, plan: Plan) -> None:
        """A row he holds enough of, priced by another road, says what the owned
        road says (block 39, section 1; his 113): its how cell is the owned
        road's own, worked out by the owned road from the step the cost model
        makes for what he holds (``Graph.held_step``) - "you already hold them,
        reserved to this project; costs nothing in gold (cannot be sold, so
        nothing is given up)".  The road that priced it stays its source."""
        held_step = getattr(self.graph, "held_step", None)
        item = self.graph.reference.items.get(int(step.item_id)) if held_step is not None else None
        if item is None:
            return
        owned = self._line(held_step(item, line.need), plan)
        for part in self._THE_HOW_CELL:
            setattr(line, part, getattr(owned, part))

    def _line(self, step: Step, plan: Plan) -> Line:
        # What the whole plan wants, not what the parent this step hangs off
        # happens to want.  Everything below reads `need` rather than
        # `step.quantity`, so the shortfall, the words and the summary all agree.
        need, from_the_shelf, priced = self.demand.get(
            (step.item_id, step.name), (step.quantity, step.have, step.total))
        held = self._held(step.item_id, from_the_shelf)
        if step.kind == "currency":
            # The wallet is his, whatever share of it this parent was handed.
            in_hand = self._in_the_wallet(step.name)
            if in_hand is not None:
                held = in_hand
        reserved = self.reserved.get(step.item_id or -1, 0)
        available = max(0, held - reserved)
        # What the shelf really has for this project: everything he owns, less
        # what the projects above it have taken, and never more than it needs.
        # Read per parent, thirty-six of his fifty-six Vicious Claws reached
        # nobody - the first parent inside each plan took its share and the
        # column reported that.
        mine = 0
        if step.item_id is not None and self.graph.account is not None:
            # What he holds, less what the projects served before this one have
            # taken.  Not what one node of one tree was handed: that is how a
            # line came to say he had fifty Large Bones when he has 1,396.
            mine = self.graph.account.owned_anywhere(step.item_id)
            held = max(0, mine - reserved)
        pinned = self.pinned.get(step.name, 0)
        line = Line(state=READY, kind=KIND_OF.get(step.kind, EARN), step=step.name,
                    need=need, have=held, item_id=step.item_id,
                    get=_currency_cost(step, priced), get_copper=priced,
                    pinned=pinned,
                    other_ways=step.item_id is not None, source=step.kind)
        line.how, line.waypoints = _where_and_who(step)
        # The row's cost hover says where a buy stopped at the recorded top of
        # the book (block 18, section 2).
        if past_the_recorded_top(step) and not line.get_hover:
            line.get_hover = str(step.note)
        # One place and one chip for the forge, the same on this tab as on the
        # Command Center.  Twenty-one rows of Conflux read "any Mystic Forge,
        # Lion's Arch, Mystic Plaza" with no chip, while the Command Center's
        # line for those same steps carried the Mistlock one.
        _one_forge(line, self.graph.account)
        # Whose recipe this rests on, and whether anybody has since said
        # something different about it.  Both come from what is already on disk:
        # the recipe carries its own words, and the disagreement was worked out
        # when the wiki or the addon was last adopted.
        line.told_by = step.told_by or ""
        if line.told_by and step.item_id is not None and self.disagreements is not None:
            found = self.disagreements.for_item(step.item_id)
            if found is not None and self._still_undecided(step.item_id, found):
                line.disagrees = found.words
        if step.kind == "unknown" and step.item_id is not None:
            line.no_recipe = not self._anybody_knows(step.item_id, step.name)
        if step.kind == "owned":
            # Where it is, when it is somewhere the holdings do not look: a ring
            # on a finger reads "you have none on record" otherwise, which is
            # the holdings speaking about a thing he is wearing.
            account = self.graph.account
            where = (account.owned_where(step.item_id)
                     if account is not None and step.item_id is not None else "")
            if where and "none on record" in line.how:
                line.how = line.how.replace("you have none on record", where)
            line.how = _join("you already hold them, reserved to this project", line.how)

        if reserved and available < need:
            # Name the project that has them and let him take them back in one
            # click: "reserved to a project above this one" tells him nothing he
            # can act on.
            who = self.reserved_to.get(step.item_id or -1) or {}
            line.taken_by = [{"project": name, "units": units, "pinned": bool(pinned_there)}
                             for name, units, pinned_there in who]
            said = ", ".join(f"{units:,} to {name}" + (" (pinned)" if pin else "")
                             for name, units, pin in who) or f"{reserved:,} to a project above this one"
            spare = max(0, (mine or held) - reserved - held)
            words = [f"you have {(mine or held):,}", f"reserved: {said}"]
            if held:
                words.append(f"{held:,} of the rest used here")
            words.append(f"{spare:,} free" if spare else "none of it left over")
            line.reserved_note = "; ".join(words)
            line.how = _join(line.how, line.reserved_note)

        if pinned:
            # The padlock, from this side of it.  The other project's line names
            # who has them; this one says they are his, whether they cover the
            # whole step or only part of it.
            line.reserved_note = _join(line.reserved_note,
                                       f"reserved to this project ({pinned:,} pinned)")
            line.how = _join(line.how, f"reserved to this project ({pinned:,} pinned)")

        # -- the rank the game wants before the seller will talk ---------------
        # Not in any offer on his disk: the item's own wiki page says it, and
        # the account says how far off he is (block 11, section 4c).
        self._rank_gate(line)

        # -- what the vendor asks of him before he may buy ---------------------
        # Answered from the account, and before any branch can return: an offer
        # that wants a collection he has not finished is not a purchase he can
        # make today, and the collection belongs on the plan with its parts.
        if self._check_the_requirement(line):
            # The requirement hands him the thing itself: the row is that way,
            # and nothing below may price it as a purchase (block 11, section 3).
            return line

        # -- earned, not bought ------------------------------------------------
        # Before anything else can settle this line: a currency is earned, never
        # bought, gems excepted.  There is no gold price because there is no
        # seller, and the line should say what earns it.
        if step.kind == "currency" and step.name not in ("Coin", "Gem") and need > held:
            line.kind = EARN
            line.get, line.get_copper = f"{need - held:,} {step.name}", None
            line.how = ""
            # The game's own description of the currency leads: "Earned when
            # crossing division thresholds during PvP league seasons" is what
            # he is being asked to go and do, and a container that happens to
            # hold some is one more way, never the headline (block 11, section
            # 7, his item 36).
            said_by_the_game = self._what_the_game_says(step.name)
            road = self._open_road(step.name, line)
            prose = self.acquisition_text.get(step.name)
            # What he actually goes and does, when somebody has said.  A road is
            # one way out of thirty and reads as though it were the way; the
            # table is where the general answer is written down.
            named = self.earned.find(step.name, step.item_id) if hasattr(self.earned, "find") else None
            if said_by_the_game:
                line.how = said_by_the_game
                if named is not None and named.activity:
                    line.how = _join(line.how, named.activity)
                elif road is not None:
                    line.how = _join(line.how, road[1])
            elif named is not None and named.activity:
                line.how = named.activity
            elif road is not None:
                line.how = road[1]
            elif prose:
                line.how = _join(self._in_a_few_words(line, prose), CHECK_IN_GAME)
                line.unconfirmed = True
            else:
                line.how = CHECK_IN_GAME
            self._time(line, step)
            line.marked = line.marked or SEEN_BY_THE_API
            return line

        # -- what state it is in ---------------------------------------------
        said = self.said_done.get(step.name)
        if held >= need:
            # Met out of the shelf.  Not work, and not a purchase either - he
            # has them - so the kind says so whichever node of the tree the line
            # was built from.
            line.state, line.marked = DONE, "done"
            line.kind = HAVE
            line.get, line.get_copper, line.time = "nothing", 0, "done"
            if step.kind == "currency":
                # Spending them is not free, and the line says what it spends
                # and what that is worth, the way a held material does.
                line.how = _join(f"{need:,} {step.name}, you hold {held:,}", line.how)
                worth = self._worth_of(step, need)
                if worth:
                    line.how = _join(line.how, f"worth about {worth}")
            elif step.kind != "owned" and step.item_id is not None:
                # A thing he holds enough of reads the held row's words, whatever
                # road priced it (block 39, section 1; his 113).  On the days his
                # currency rates made the seller's road the cheaper one, his Gift
                # of Inner Nayos read "Gharr Leadclaw/Weekly, ... requires
                # Illuminating Inner Nayos": the seller's words, not where he goes.
                self._say_it_is_held(line, step, plan)
            return line
        if said:
            line.state, line.marked, line.said_done_at = DONE, "done today, you said", said
            line.time = "done"
            return line
        forged = self._forged_at(step.name)
        if forged:
            from ..recipes import clock

            line.state, line.said_done_at = DONE, forged
            line.marked = f"done, Compass saw you forge it at {clock(forged)}"
            line.time = "done"
            return line
        gone = self._gone(step.name)
        if gone:
            # The thing itself has gone.  Whatever the engine can still price,
            # there is no road to it and no route above it can be walked.
            line.state, line.unblock = BLOCKED, f"no longer in the game: {gone}"
            line.how = line.unblock
            line.get, line.get_copper = not_priced(OUT_OF_THE_GAME), None
            line.time = ""
            line.marked = SEEN_BY_THE_API
            return line
        if step.blocked:
            below = [c for c in step.children or ()
                     if c.kind != "recovered" and _act_on(c) and c.blocked]
            if below:
                # The cause is beneath this line, and the line beneath it says so
                # in its own words.  Carrying the whole trail up says five things
                # where one will do, and _pass_on_waiting writes that one.
                #
                # The marker is still this line's business.  Five of his lines -
                # Funerary Incense and the four mount Spirits, every one of them
                # priced in Elegy Mosaics he is short of - came down this branch
                # and out the other side with the column empty, because this was
                # the one return in the builder that never said who says it is
                # done.  They are ordinary items with ids; the API counts them.
                self._time(line, step)
                if not line.can_tick:
                    line.marked = line.marked or SEEN_BY_THE_API
                return line
            if _is_a_shortfall(step.blocked):
                # Not shut: he has not got enough of it yet, and he can go and
                # get more.  This line waits on the earn line below it, which is
                # itself ready - that is where the work is.
                line.state = WAITING
                line.how = _join(line.how, _first_cause(step.blocked))
                self._time(line, step)
                line.marked = line.marked or SEEN_BY_THE_API
                return line
            # Before calling it blocked: is there a road that is open today?  The
            # cost model only knows the roads it can price, and the one it picked
            # is shut.  The blocked road stays reachable behind "other ways".
            #
            # Never for the goal itself.  A project is a statement of intent to
            # make the thing, so a vendor who sells it is a comparison and not
            # the plan - Conflux is blocked behind seventy-seven Pristine
            # Fractal Relics, and saying "buy it from Hobbs" instead answers a
            # question nobody asked.
            open_road = (None if step.name == self.goal_name
                         else self._open_road(step.name, line))
            if open_road is not None:
                # A different vendor's road, so the inputs the cost model found
                # for its own route are not this one's price: the line is one
                # route or it is two halves of two.
                line.source = "open-road"
                line.kind, line.how = open_road[0], open_road[1]
                line.get, line.get_copper = ((not_priced(EARNED_NOT_BOUGHT), None)
                                             if open_road[0] == EARN
                                             else (line.get, line.get_copper))
                line.state = READY
                line.unblock = ""
                self._time(line, step)
                if line.time == NOT_MEASURED:
                    line.state = WAITING
                line.marked = SEEN_BY_THE_API
                return line
            line.state, line.unblock = BLOCKED, step.blocked
            # Not for the goal: the plan is making it, so a vendor who stopped
            # selling it years ago is beside the point.
            shut = "" if step.name == self.goal_name else self._closed_road(step.name)
            if shut:
                # Every road on record has closed.  Say which, and stay blocked.
                line.unblock = f"{step.blocked}; the only road on record: {shut}"
            guide = _guide_for(step.blocked)
            if guide:
                # Nobody on the account has the discipline.  Levelling one is a
                # project of its own and not something to plan here, so the line
                # says so and points at the guide people actually use.
                line.unblock = f"{step.blocked}; nobody on your account has it - {guide}"
            line.how = _join(line.how, line.unblock)
        elif step.kind == "unknown":
            # Waiting, not blocked.  The cost model cannot price this, which
            # says nothing about whether he can go and get it: BLOCKED is for a
            # road shut today - a festival that is off, a discontinued thing, a
            # gate he has not met - and "I cannot price it" is not one of those.
            line.state = WAITING
            # And before any road is called the only one: is one of them open?
            # A closed road is never the line's way while a live one exists
            # (block 10, section 2).  Obsidian Light Pants read 96 of its 147
            # steps BLOCKED - "the only road on record: sold by Gharr
            # Leadclaw/Bulk Exchanges (historical)" - while the row's own list
            # showed two live ways underneath it.
            open_road = self._open_road(step.name, line)
            if open_road is not None:
                line.source = "open-road"
                line.kind, line.how = open_road[0], open_road[1]
                if open_road[0] == EARN:
                    line.get, line.get_copper = not_priced(EARNED_NOT_BOUGHT), None
                line.state = READY
                line.unblock = ""
                self._time(line, step)
                if line.time == NOT_MEASURED:
                    line.state = WAITING
            else:
                shut = self._closed_road(step.name)
                if shut:
                    line.state = BLOCKED           # every road on record has closed
                    line.unblock = f"the only road on record: {shut}"
                    line.how = line.unblock
                else:
                    # Every source, before anything is called unknown (block 11,
                    # section 1): a hand-made recipe on gw2.app's own page, a
                    # place on ArenaNet's map, a currency the game describes.
                    way = self._known_way(step.name, step.item_id)
                    if way is not None:
                        line.kind = way.kind or line.kind
                        line.how = line.unblock = way.words
                        if way.waypoint and way.waypoint not in line.waypoints:
                            line.waypoints.append(way.waypoint)
                        line.unblock = ""
                    else:
                        prose = self.acquisition_text.get(step.name)
                        if prose:
                            line.how = _shorten(prose, PROSE_ON_A_LINE)
                            line.unblock = ""
                            line.unconfirmed = True
                        else:
                            line.how = NOT_KNOWN_ROW
                            line.unblock = ""
                            line.state = NOT_KNOWN

        # -- the earned-by-playing table, where no database can answer --------
        row = self.earned.find(step.name, step.item_id) if hasattr(self.earned, "find") else None
        if row is not None:
            self._from_earned(line, row, plan)

        # -- the way he picked himself, which wins over the cheapest ----------
        picked = self.chosen.get(step.name)
        if picked:
            self._from_chosen(line, picked)

        # -- how long ---------------------------------------------------------
        self._time(line, step)
        # Who says it is done.  Only a thing the API can actually see gets the
        # API's name against it; an activity gets the owner's chip and stays
        # blank until he uses it.
        if not line.can_tick:
            line.marked = line.marked or SEEN_BY_THE_API
        return line

    def _from_earned(self, line: Line, row: Earned, plan: Plan) -> None:
        line.kind = EARN
        # A row the walk added itself has no activity yet: nobody has said what
        # earns this.  The wiki often has, in prose, so its sentence goes on the
        # line rather than a bare "check in game".
        said = self.acquisition_text.get(row.item) or self.acquisition_text.get(line.step)
        if not row.activity and said:
            line.how = self._in_a_few_words(line, said)
        else:
            line.how = row.describe()
        if line.source == "unknown":
            # The cost model said it knew no way to get this.  That is exactly
            # what this table is for: his own knowledge is the route, so the
            # step is not blocked, it is something to go and play.
            line.state, line.unblock = READY, ""
        elif line.state != BLOCKED:
            line.state = READY
        line.get, line.get_copper = not_priced(EARNED_NOT_BOUGHT), None
        # He goes and plays for this one, which the API cannot see - but the
        # thing he comes back with, it counts.  Gift of Battle is an item in his
        # bank; the have column reads it every ten minutes.  Only a step with
        # nothing countable behind it is his to tick.
        line.can_tick = not _the_api_counts_it(line)
        line.marked = "" if line.can_tick else SEEN_BY_THE_API
        if row.hours:
            # For all of them, not for one.  Three more reward tracks at eight
            # hours each is twenty-four hours of World versus World.
            rounds = max(1, -(-line.short // max(1, int(row.gives or 1))))
            line.play_seconds = int(row.hours * 3600 * rounds)
            line.time = f"about {_hours(line.play_seconds)}"
            if rounds > 1:
                # Plain words, not arithmetic: "run the track 3 more times,
                # about 8 h each", never "3 times over" (his list, item 8;
                # block 11.1, section 4).
                line.how = _join(line.how, _how_many_runs(line.how, rounds, row.hours))
        elif self.pace.get(row.item) or self.pace.get(line.step):
            line.time = ""                    # his own measured pace, worked out below
        else:
            line.time = NOT_MEASURED
        # The flag follows the row, in both directions.  A line can pick up
        # "unconfirmed" from the wiki's prose on the way here, and a row he has
        # since confirmed settles it: the table is where the answer lives.
        if row.confirmed:
            line.unconfirmed = False
            line.how = line.how.replace(f"; {CHECK_IN_GAME}", "").replace(CHECK_IN_GAME, "").strip(" ;,")
            # The tick box stays.  Confirming the row says "this is what earns
            # it"; ticking the line says "I have done it", and the API cannot
            # see a reward track's progress either way.
            if row.item in plan.unconfirmed:
                plan.unconfirmed.remove(row.item)
        else:
            line.unconfirmed = True
            if CHECK_IN_GAME not in line.how:
                line.how = _join(line.how, CHECK_IN_GAME)
            if row.item not in plan.unconfirmed:
                plan.unconfirmed.append(row.item)

    def _from_chosen(self, line: Line, picked: Mapping[str, Any]) -> None:
        """The way he picked on the Item screen, in place of the cheapest one.

        He went and looked at the ways of getting this and said which one he
        wants.  The plan then shows that one - its kind, its cost, its time and
        its note - rather than quietly going back to the cheapest.
        """
        line.kind = str(picked.get("kind") or line.kind)
        if picked.get("cost"):
            line.get = str(picked["cost"])
            line.get_copper = picked.get("copper") if isinstance(picked.get("copper"), int) else None
        if picked.get("time"):
            line.time = str(picked["time"])
        # What the route is, not where the figure came from: "trading post,
        # walking up the listings" tells him something, "confirmed, from
        # ArenaNet's own data" tells him about the data.
        note = str(picked.get("text") or picked.get("note") or "")
        line.how = _join(note, "you picked this way") if note else line.how

    #: Caps the game puts on earning a currency, when a *source* gives one.
    #:
    #: Empty, deliberately.  Three were typed in here on 2026-09-11 - Legendary
    #: Insight at one a day, Pristine Fractal Relics at fifteen, WvW Skirmish
    #: Claim Tickets at fifty-two - and none of them could be pointed at: two
    #: came out of my head and the third was a figure read off a wiki sentence
    #: by eye.  They were setting the days on two of his four summary boxes.
    #:
    #: A number on his screen comes from something that can be cited.  Fill this
    #: in from a loaded dataset that carries the cap, never from knowledge; until
    #: then an unmeasured currency says "pace not measured yet", which is what we
    #: actually know, with the wiki's own sentence beside it.
    CAPS: Mapping[str, tuple[int, str]] = {}

    def _time(self, line: Line, step: Step) -> None:
        """The three kinds of time, and nothing else."""
        if line.time:
            return
        # 1. A wait set by arithmetic: so many a day, or a reset that has to
        #    come round.  The cost model counted it while it walked.
        days = self.gates.get(step.name, 0)
        if days:
            line.lead_days = days
            line.time = f"{days:,} d"
            return
        if line.kind == BUY:
            # Buying is instant whether it is the trading post or a vendor: he
            # walks there and buys.  An exotic currency does not make it slow;
            # being short of that currency makes it blocked, which is elsewhere.
            line.time = "instant"
            return
        capped = _cap_from(self.acquisition_text.get(step.name) or "")
        if capped and line.short > 0:
            amount, per_days, said = capped
            days = int(-(-(line.short * per_days) // max(1, amount)))
            line.lead_days = days
            line.time = f"{days:,} d"
            # The activity, then the one sentence the cap was read from, and
            # nothing else: the road count and the first road's own sentence say
            # neither what to do nor how long, and the other roads are one click
            # away under "other ways".
            # The row keeps what he goes and does; the wiki's paragraph is
            # behind the icon, where a long sentence is not read as a cut-off
            # line (block 11, section 7).
            plainly = _the_activity(line.how)
            behind = self._in_a_few_words(line, said)
            line.how = plainly or behind
            line.other_ways = True
            return
        rate = self.pace.get(step.name)
        if rate:
            needed = int(-(-line.short // max(1, int(rate))))      # ceiling
            line.lead_days, line.time = needed, f"{needed:,} d"
            return
        if line.kind in (CRAFT, FORGE):
            line.time = "under 1 min"
            return
        # 3. Open-ended earning.  His own pace is the only honest source, and
        #    when it has not been measured the line says so.
        line.time = NOT_MEASURED

    # -- order and summary ---------------------------------------------------

    def _order(self, plan: Plan) -> None:
        """The order he reads it in, decided by the owner on 2026-09-12.

        Start-now first, then BLOCKED, then READY longest-chain-first, then
        WAITING deepest-first with the goal's own line last, then DONE.

        The reasoning: the ten lines the screen opens with should be the ten
        things to do next.  Ordering by state alone put the goal and its big
        forges at the top, because they are waiting on everything else and
        "waiting" sorted high - and they are the last things he will ever do.
        Within READY the longest chain leads, so the deepest step of the thing
        that takes longest is the one he starts on.

        "Start now" still points at the first step of the longest chain he can
        actually do today, not at the long step at the end of it: a sixteen-day
        farm behind a story chapter starts the day after the chapter.
        """
        longest = max((l for l in plan.lines if l.chain_days > 0 and l.state != DONE),
                      key=lambda l: l.chain_days, default=None)
        leader = None
        if longest is not None:
            leader = self._first_doable(plan, longest)
            if leader.state == BLOCKED:
                leader = None                 # he cannot start a blocked step
            else:
                leader.start_now_days = longest.chain_days
                if leader is not longest:
                    leader.start_now_because = (
                        f"the {longest.chain_days:,}-day chain to {longest.step} starts here; "
                        f"{longest.step} can begin the day after this is done")
                    leader.how = _join(leader.how, leader.start_now_because)
        goal = self.goal_name

        def where(line: Line) -> tuple:
            if line is leader:
                return (0, 0)
            if line.start_now_at:
                # A window that opens within the hour is not something to plan
                # around: it is happening, and it leads whatever else does.
                return (0, 1)
            rank = STATE_ORDER.get(line.state, 9)
            # The goal's own line is the last thing he does, so it is the last
            # line before the finished ones whatever its chain says.
            last_of_its_kind = 1 if line.step == goal and line.state != DONE else 0
            return (1, rank, last_of_its_kind,
                    -line.chain_days, -line.lead_days, -line.play_seconds, line.step)

        plan.lines.sort(key=where)

    def _regroup(self, plan: Plan) -> None:
        """Parts follow their collection, wherever the order puts the collection.

        The order is worked out line by line, which would scatter ten parts of a
        collection across the plan by state.  They belong under their heading,
        so they are lifted out and put back beneath it.  The one line that does
        not move is the start-now line: the owner put that at the very top as
        the single exception, and it stays there.
        """
        headings = {line.step: line for line in plan.lines if line.heading}
        if not headings:
            return
        parts: dict[str, list[Line]] = {}
        rest: list[Line] = []
        for line in plan.lines:
            if line.group in headings and not line.start_now_days:
                parts.setdefault(line.group, []).append(line)
            else:
                rest.append(line)
        ordered: list[Line] = []
        for line in rest:
            ordered.append(line)
            if line.heading:
                ordered.extend(parts.pop(line.step, ()))
        for left in parts.values():           # a heading that somehow went missing
            ordered.extend(left)
        plan.lines = ordered

    def _on_its_way(self, plan: Plan) -> None:
        """A line whose have counts units on their way to the bank or storage adds " · 1 on its way to your bank or
        storage: the game lists it there a few minutes late" to its how-where-who words (block 55, section 1; his
        407): the plan counts them as units in the bank do, and the row says why while no read lists them.

        How many of the have they are: what the have holds past what the places the read lists can give this project
        (those, less what the projects served before it have taken), never more than are on their way."""
        account = self.graph.account
        if account is None or not getattr(account, "on_its_way", None):
            return
        for line in plan.lines:
            on_its_way = account.on_its_way_count(line.item_id) if line.item_id is not None else 0
            if not on_its_way or line.have <= 0:
                continue
            listed = max(0, account.owned_anywhere(line.item_id) - on_its_way)
            counted = min(on_its_way, line.have - max(0, listed - self.reserved.get(line.item_id, 0)))
            if counted > 0:
                line.how = (line.how or "") + ON_ITS_WAY_WORDS.format(count=counted)

    def _plain_words(self, plan: Plan) -> None:
        """Nothing on any line is addressed to whoever wrote the engine.

        And nothing on a line disagrees with the line's own columns: the engine
        counts one parent's share, the columns add up every parent that wants
        it, and "needs 750, you have 364" beside "need 1,500, have 14" is two
        answers to one question.
        """
        for line in plan.lines:
            if line.how:
                line.how = _ITS_OWN_COUNT.sub("", line.how).strip(" ;,")
                line.how = _counts_from_the_columns(line.how, line.need, line.have)
            if line.unblock:
                line.unblock = _counts_from_the_columns(line.unblock, line.need, line.have)
            for field_name in ("how", "unblock", "get", "time"):
                said = getattr(line, field_name) or ""
                if said:
                    # The get cell is written here, in plain words, and says why
                    # when it has no figure; the full rules would strip that
                    # reason off and leave the cell blank.  And no wiki markup
                    # on any row: "[[Raven Egg]]" reads "Raven Egg" (6c).
                    setattr(line, field_name,
                            _no_markup(_no_engine_talk(said, only_jargon=field_name == "get")))
            if line.explain:
                line.explain = _no_markup(line.explain)
            if not (line.how or "").strip() and line.state != DONE:
                # Taking the engine's notes off a line must never leave it with
                # nothing at all to say.
                line.how = self._last_resort(line)

    #: What a vendor's offer says it wants of him, as the cost model passes it on.
    _ASKS_FOR = re.compile(r"requires ([^;()]+?)(?=;|$)", re.I)

    #: How the wiki describes an offer that exists only to sell you another one
    #: of something you already had.  The game does this in many places.
    _A_REPLACEMENT = re.compile(
        r"in case you (?:should )?lose|if you (?:should )?lose|can be (?:re)?bought again"
        r"|lost the item|replace(?:ment)? (?:copy|item)", re.I)

    def _is_a_replacement(self, line: Line, asked: str) -> str:
        """Why this offer is a replacement rather than the road, or "".

        Two shapes, and the game uses both: an offer that asks for the very
        collection the item is a part of - which nobody can satisfy before they
        have the item - and one the wiki describes as a repurchase.
        """
        if asked and line.group and asked.strip() == line.group.strip():
            return "it asks for the collection this is a part of"
        prose = self.acquisition_text.get(line.step) or ""
        if self._A_REPLACEMENT.search(prose):
            return "the wiki calls it a repurchase"
        return ""

    #: Where WvW rank comes from, in his own words: the same World versus World
    #: this plan already sends him to for tickets.
    HOW_RANK_COMES = "rank comes from playing World versus World"

    def _spend_what_he_holds(self, plan: Plan) -> None:
        """His wallet, shared out over the rows it can buy - once.

        Cheapest step first: sixty PvP League Tickets buy the Certificate of
        Support (25), the Recruit's Wings (10) and the Veteran's (20), and that
        is three steps done rather than one.  What is left over is what the
        next row is told it has.
        """
        wanted: list[tuple[int, int, Line, Any, Any]] = []   # (each, order, line, cost, way)
        for at, line in enumerate(plan.lines):
            if line.state in (DONE, BLOCKED) or line.said_done_at or line.short <= 0:
                continue
            if line.kind in (CRAFT, FORGE, COMBINE) or line.needs:
                # A row that is MADE has its ingredients on the plan beneath it.
                # Swapping its route for a purchase would leave those rows there
                # and count the thing twice - the plan truths caught it on
                # Ad Infinitum's Mystic Clover.
                continue
            if line.waits_on:
                # A row that waits on a step of this plan is not bought now,
                # whatever his wallet holds: it keeps its WAITING words and its
                # own price (block 17, section 2).  Before that block the wait
                # rode on "needs", which kept these rows out of here too.
                continue
            if "replacement" in (line.how or "").lower():
                # An offer the wiki calls a repurchase is not the road, whatever
                # his wallet could pay for it with.
                continue
            found = self._the_wallets_way(line)
            if found is not None:
                wanted.append((found[0], at, line, found[1], found[2]))
        left: dict[str, int] = {}
        for each, _at, line, cost, way in sorted(wanted, key=lambda one: (one[0], one[1])):
            purse = left.get(cost.name)
            if purse is None:
                purse = int(self._in_the_wallet(cost.name) or 0)
            can = min(line.short, purse // each) if each else 0
            if can <= 0:
                left[cost.name] = purse
                continue
            self._say_the_wallet_buys(line, can, each, cost, way, purse)
            left[cost.name] = purse - can * each

    #: What a row says about a daily chest he has already taken today.
    CHEST_TAKEN = "today's chest: taken"
    CHEST_WAITING = "today's chest: not taken yet"

    def _the_chest_and_its_meta(self, plan: Plan) -> None:
        """A material that comes out of a map's daily chest says the whole chain.

        Which chest, which meta pays it, when that meta next runs, where to go,
        and whether today's chest is already taken.  Every piece of it was on
        his disk (the chest in the item's own page, the meta in the wiki load of
        section 4, the times in the timers feed, the chest he took in the
        account record) and nothing put them together.
        """
        account = self.graph.account
        taken = set(getattr(account, "mapchests", ()) or ()) if account is not None else set()
        for line in plan.lines:
            if line.item_id is None or line.state in (DONE, BLOCKED) or line.short <= 0:
                continue
            found = self._daily_chest_for(line)
            if found is None:
                continue
            slug, chest, facts = found
            said = [f"the other way: 1 a day from the {facts.map or chest} meta chest"]
            window = None
            if facts.meta:
                # By the meta's name, and where the wiki's name and the
                # schedule's differ, by its map (block 12, section 6d).
                window = self.everywhere.meta_window(facts.meta, self.now, map_name=facts.map or "")
            # The wiki's page title says "(meta event)" to tell its pages apart;
            # a row says the meta's name: "Dragon's Stand" (block 12, 6d).
            called = re.sub(r"\s*\(meta event\)\s*$", "", facts.meta or "", flags=re.I)
            line.meta = called
            line.chest_taken = slug in taken
            if window is not None:
                line.meta_at = window.starts.isoformat()
                line.meta_waypoint = window.waypoint or ""
            if window is not None:
                said.append(f"{called}, {window.when(self.now)}"
                            + (f" ({window.how_long_until(self.now)})"
                               if window.how_long_until(self.now) else ""))
                if window.waypoint and window.waypoint not in line.waypoints:
                    line.waypoints.append(window.waypoint)
                # The clock, START NOW and "why now" only where the row really
                # waits for this meta: a row his wallet buys in full this minute
                # has the chest only as its other way, and the other way keeps
                # its clock in the ways list (block 12, section 6e).
                if (not line.start_now_at and line.state == WAITING
                        and window.starts - self.now <= self.WITHIN):
                    line.start_now_at = f"{window.starts.astimezone():%H:%M}"
                    line.start_now_because = (
                        f"{called} {'is on now' if window.on_now(self.now) else 'starts at'} "
                        f"{line.start_now_at}; it is on a clock, so it is this window or the next")
            elif facts.meta and not facts.on_a_timer:
                # Compass's own words about a meta nobody can put a clock on;
                # the wiki's sentence goes behind the row's "i" below (6c).
                said.append(f"{called} has {NO_TIMER_WORDS}")
                line.meta_no_timer = True
            elif facts.meta:
                said.append(f"{called}, {NO_TIME}")
            else:
                said.append(NOT_KNOWN_META)
            said.append(self.CHEST_TAKEN if slug in taken else self.CHEST_WAITING)
            bought = self._bought_now.get(id(line))
            if bought is not None and line.state == WAITING:
                # His wallet buys some now and the chest gives one a day: the
                # rest takes that many days, not "instant" (block 12, 6e).
                left = max(0, line.short - bought)
                if left:
                    line.time = f"{left:,} d"
                    line.days_waiting = left
            # The clause this replaces: "one of 2 containers: it comes out of
            # Amnytas: Hero's Choice Chest (choice); or 13 other ways" says the
            # same thing worse, and says it about Compass's own data.
            line.how = _join(_CONTAINER_CLAUSE.sub("", line.how or "").strip(" ;"),
                             " \u00b7 ".join(said))
            rest = [one for one in (facts.starts, facts.advance) if one]
            if rest:
                line.explain = _join(line.explain, " ".join(rest))

    def _where_it_is_earned(self, line: Line) -> str:
        """The map the game says this thing's own currency is earned on.

        "Earned in Skywatch Archipelago" is the game's own description of Static
        Charge, and a Case of Captured Lightning bought with it comes out of
        that map's chest rather than another map's (block 11, section 6).
        """
        found = self._the_wallets_way(line)
        if found is None:
            return ""
        try:
            currency = self.everywhere.currency_named(found[1].name) or {}
        except Exception:                                # noqa: BLE001 - no wallet data is an answer
            return ""
        return str(currency.get("description") or "")

    def _daily_chest_for(self, line: Line) -> tuple[str, str, Any] | None:
        """The daily map chest this thing comes out of, and what is known of it.

        Where it comes out of several - a Case of Captured Lightning is in the
        Skywatch Archipelago chest and the Citadel of Zakiros one - the map he
        is already being sent to wins, and the rest are behind the row's icon.
        """
        try:
            ways = self.everywhere.ways(item_id=int(line.item_id), name=line.step)
        except Exception:                                # noqa: BLE001 - a source that will not answer
            return None
        said_about = self._where_it_is_earned(line)
        best: tuple[int, str, str, Any] | None = None
        for way in ways:
            if way.kind != OPEN:
                continue
            chest = (way.place or "").strip()
            slug = self.everywhere.chest_named(chest) if chest else ""
            if not slug:
                continue
            facts = self.everywhere.meta_of(slug)
            if facts is None:
                continue
            here = bool(facts.map) and (facts.map.lower()
                                        in f"{said_about} {line.how or ''}".lower())
            timed = facts.meta and self.everywhere.meta_window(facts.meta, self.now) is not None
            rank = (2 if here else 0) + (1 if timed else 0)
            if best is None or rank > best[0]:
                best = (rank, slug, chest, facts)
        return (best[1], best[2], best[3]) if best is not None else None

    def _the_wallets_way(self, line: Line) -> tuple[int, Any, Any] | None:
        """The cheapest way his wallet could pay for: ``(each, cost, way)``."""
        if line.item_id is None:
            return None
        try:
            ways = self.everywhere.ways(item_id=int(line.item_id), name=line.step)
        except Exception:                                # noqa: BLE001 - a source that will not answer
            return None
        best: tuple[int, Any, Any] | None = None
        for way in ways:
            if way.kind != BUY:
                continue
            costs = [one for one in (way.ingredients or ()) if one.is_currency]
            if len(costs) != 1 or costs[0].quantity <= 0 or not costs[0].name:
                continue
            if not self._in_the_wallet(costs[0].name):
                continue
            each = int(costs[0].quantity)
            if best is None or each < best[0]:
                best = (each, costs[0], way)
        return best

    def _say_the_wallet_buys(self, line: Line, can: int, each: int, cost: Any, way: Any,
                             purse: int) -> None:
        """What his wallet buys on this row, in the row's own words.

        Coin is money, not a count: "with 960,000 of your 96,078,288 Coin" is
        "with 96g of your 9,607g 82s 88c" (block 12, section 6f).  And where the
        wallet buys only part of it, one sentence in which what he holds, what
        he buys now and what is still missing add up to the need, and the
        missing part says what it takes (6b): "uses up 60 you hold, buy 313 now
        from Abram, ..., with 15,650 of your 15,679 Research Note, and the other
        127 need 6,321 more Research Note".  The route's own place words -
        "Abram, District Promenade; Ministers" - said the seller a second time.
        """
        spend = can * each
        where = _trimmed(way.words or way.place, way.place)
        coin = cost.name == "Coin"

        def of_it(amount: int) -> str:
            return _coin(amount) if coin else f"{amount:,} {cost.name}"

        line.get = f"{can:,} now: {of_it(spend)}"
        # Coin is gold, and gold a vendor takes is gold he spends: the row
        # carries it and Left to spend counts it, and the box says how much of
        # its total goes to vendors (block 14, section 4c; list item 76 - his
        # decision of 21 September).  Other currencies are not gold, and stay out.
        line.get_copper = line.short * each if coin else None
        line.to_vendors = line.get_copper or 0
        paid_with = (f", with {_coin(spend)} of your {_coin(purse)}" if coin
                     else f", with {spend:,} of your {purse:,} {cost.name}")
        if can >= line.short:
            said = (f"buy it now from {where}" if can == 1
                    else f"buy all {can:,} now from {where}")
            line.how = said + paid_with
        else:
            rest = line.short - can
            more = rest * each - (purse - spend)
            held = min(line.need, line.have)
            said = ((f"uses up {held:,} you hold, " if held else "")
                    + f"buy {can:,} now from {where}{paid_with}, and the other {rest:,} need "
                    + (f"{_coin(more)} more" if coin else f"{more:,} more {cost.name}"))
            line.how = "; ".join([said] + self._not_the_routes_words(line))
            self._bought_now[id(line)] = can
        if way.waypoint and way.waypoint not in line.waypoints:
            line.waypoints.append(way.waypoint)
        line.kind = BUY
        # A purchase is instant; "pace not measured yet" was the row still
        # wearing the time of the earning it no longer asks him to do.
        line.time = "instant"
        if can >= line.short and line.state == WAITING and not line.needs and not line.waits_on:
            # Nothing is under it and his own wallet pays for it: that is
            # something he can go and do now.
            line.state = READY

    #: The engine's own counts and the route for the whole shortfall, which the
    #: wallet's sentence says instead.
    _THE_ROUTES_COUNTS = re.compile(r"^(?:uses up [\d,]+ you hold|you have [\d,]+|obtaining the other [\d,]+:.*"
                                    r"|the other [\d,]+ (?:is made here|from the|by |the same way).*)$", re.I)

    def _not_the_routes_words(self, line: Line) -> list[str]:
        """The line's clauses that are not the cost model's route for the rest.

        What stays: a reservation, a requirement, anything else the plan said.
        What goes: the seller's place words, which the wallet's sentence names
        again, and the engine's counts and route for the whole shortfall.
        """
        step = self.speaks_for.get((line.item_id, line.step))
        places = {_one_clause(one).lower() for one in str(getattr(step, "where", "") or "").split("; ")}
        crafter = str(getattr(step, "crafter", "") or "")
        if crafter:
            places.add(_crafter_words(crafter).lower())
        places.discard("")
        return [one for one in _clauses_of(line.how)
                if one.lower() not in places and not self._THE_ROUTES_COUNTS.match(one)]

    def _rank_gate(self, line: Line) -> None:
        """A rank the game wants, checked against his account.

        "General's Wings of War - WAITING" was the plan saying he was queueing
        for something the game will not sell him: he is WvW rank 107 and it
        wants 200.  BLOCKED, with how far off he is and where rank comes from.
        A rank he already has says nothing at all (his rule of 10 September:
        a requirement he meets is not news).
        """
        if line.item_id is None or line.have >= line.need:
            # Something he already holds is not something a seller is refusing
            # him: that row is done, and a rank on it would be news about
            # nothing.
            return
        try:
            rule = self.everywhere.rank_for(int(line.item_id))
        except Exception:                                # noqa: BLE001 - no load is an answer
            rule = None
        if rule is None or not getattr(rule, "rank", None):
            return
        from ..graph.gates import Gate

        account = self.graph.account
        has = getattr(account, "wvw_rank", None) if account is not None else None
        if has is None:
            line.how = _join(line.how, f"needs WvW rank {rule.rank:,}; "
                                       f"the account has not been read for it")
            line.unconfirmed = True
            return
        if int(has) >= int(rule.rank):
            return                                       # he has it; that is not news
        short = int(rule.rank) - int(has)
        line.state = BLOCKED
        line.unblock = (f"reach WvW rank {rule.rank:,}; you are {int(has):,}, {short:,} to go; "
                        f"{self.HOW_RANK_COMES}")
        line.how = _join(line.how, line.unblock)

    def _check_the_requirement(self, line: Line) -> bool:
        """What the vendor asks of him, answered from the account.

        True when the answer settles the whole row: the requirement is itself
        the way to the thing.

        "Requires Coalescence III: Culmination (not checked)" on a one-gold
        purchase is the plan declining to look something up that is sitting in
        front of it.  Where the answer really is not on record - map completion
        of Crystal Oasis - the line says check in game, which is the screen's own
        word for it, and not a note about not having checked.
        """
        paid = self.paid_by_collection.get((line.item_id, line.step))
        if paid is not None and line.have >= line.need:
            # He holds enough of it: the row is done, whatever road would have
            # paid it, and the DONE branch below says so in its usual words.
            # The collection's words are for a step he is short of.  This was
            # the one road out of here that skipped that branch: "Earn Gift of
            # Inner Nayos - 43 lanterns to light" sat on his Do next for a gift
            # he held, on the days his currency rates made the seller's road the
            # cheaper one (block 37, section 1; the overlay-1 check, Finding 1).
            return False
        if paid is not None and self._the_collection_is_the_way(line, paid):
            return True
        found = self._ASKS_FOR.search(line.how or "")
        if found is None:
            return False
        asked = found.group(1).strip()
        why = self._is_a_replacement(line, asked)
        if why:
            # Not the road.  Whatever the cost model priced, the way he gets one
            # is the part's own hint or the wiki's own sentence; this offer is
            # what he buys if he loses it, and it belongs behind "other ways".
            line.how = self._road_instead(line, asked)
            line.other_ways = True
            # The road is something he goes and does, not a purchase: the
            # purchase was the replacement.
            line.kind = EARN
            line.get, line.get_copper = not_priced(EARNED_NOT_BOUGHT), None
            line.state = WAITING if line.state == READY else line.state
            line.needs = [n for n in line.needs if n.strip() != asked]
            return False
        record = self.by_achievement_name.get(asked)
        if record is None:
            mine = self._a_step_of_this_plan(asked)
            if mine is not None:
                # It is not a collection with parts: it is a step of this very
                # plan, and "check in game" about a row Compass is holding in
                # its own hand is the plan declining to read itself (block 11,
                # section 2; the rule is section 5's).
                item_id, held = mine
                if held or self.said_done.get(asked):
                    line.how = line.how.replace(f"requires {asked}",
                                                f"requires {asked} (you have it)")
                    return False
                line.how = line.how.replace(f"requires {asked}",
                                            f"after {asked} (in this plan)")
                line.state = WAITING if line.state == READY else line.state
                # Waits on the step, is not made of it: the Wings of Glory rows
                # of The Ascension keep their own price (block 17, section 2).
                line.waits_on = sorted(set(line.waits_on) | {asked})
                return False
            line.how = line.how.replace(f"requires {asked}",
                                        f"requires {asked} - {CHECK_IN_GAME}")
            line.unconfirmed = True
            return False
        account = self.graph.account
        progress = (account.achievement(int(record["id"]))
                    if account is not None and record.get("id") else None)
        # Done, or done once before: a repeatable collection he has finished
        # already has opened whatever it opens, and the game does not shut it
        # again while he is part way round for the second time (block 11,
        # section 3, rule d: Illuminating Inner Nayos, 12 of 43, repeated 1).
        again = int(getattr(progress, "repeated", 0) or 0)
        if progress is not None and (getattr(progress, "done", False) or again):
            since = " (you have it)" if not again or getattr(progress, "done", False) else \
                    " (you have finished it once, so it is open to you)"
            line.how = line.how.replace(f"requires {asked}", f"requires {asked}{since}")
            return False
        current = int(getattr(progress, "current", 0) or 0)
        total = _how_many(record, progress)
        line.state = WAITING if line.state == READY else line.state
        line.how = line.how.replace(
            f"requires {asked}", f"requires {asked}, {current:,} of {total:,} done")
        line.needs = sorted(set(line.needs) | {asked})
        if record.get("id") is not None:
            self.asked_for.add(int(record["id"]))
        if paid is not None:
            # The collection itself is the plan's work, and finishing it hands
            # him this: he waits for it, he does not buy it (block 11, section
            # 3, rule c, where the parts are things to go and get).
            line.kind = EARN
            line.get, line.get_copper = not_priced(EARNED_NOT_BOUGHT), None
            line.how = _join(line.how,
                             f"finishing it pays the {paid['chest']}, and {line.step} is inside")
            line.other_ways = True
        return False

    def _a_step_of_this_plan(self, name: str) -> tuple[int | None, int] | None:
        """The row of this plan that name belongs to, and how many he holds.

        ``None`` when nothing of this plan is called that.
        """
        for (item_id, step_name) in self.demand:
            if step_name != name:
                continue
            held = 0
            account = self.graph.account
            if item_id is not None and account is not None:
                held = int(account.owned_anywhere(item_id) or 0)
            return item_id, held
        return None

    def _collections_that_pay(self, steps: Iterable[Step]) -> None:
        """A requirement whose own reward hands him the thing is the WAY to it.

        The plan made him finish the lanterns of Amnytas *and* buy the Gift of
        Amnytas for thirteen Pouches of Stardust from the seller those lanterns
        open.  But the lanterns pay a Chest of the Obscure and the gift is
        inside it, guaranteed - so finishing them, which he must do before the
        seller will talk to him at all, already hands him the gift.  Eighteen
        Pouches of Stardust become five (block 11, section 3, rule c).
        """
        def every(nodes: Iterable[Step]) -> Iterable[Step]:
            for node in nodes:
                yield node
                yield from every(node.children or ())

        for step in every(steps):
            if step.item_id is None or not step.children:
                continue
            asked = self._ASKS_FOR.search(step.note or "")
            if asked is None:
                continue
            record = self.by_achievement_name.get(asked.group(1).strip())
            if record is None:
                continue
            try:
                chest = self.everywhere.collection_pays(record, int(step.item_id))
            except Exception:                        # noqa: BLE001 - a source that will not answer
                chest = ""
            if not chest:
                continue
            self.paid_by_collection[(step.item_id, step.name)] = {
                "record": record, "chest": chest,
                "seller": _seller_of(step.where or ""),
                "cost": " + ".join(f"{child.quantity:,} {child.name}"
                                   for child in step.children if child.name),
            }
            # He does not buy what the collection gives him.
            step.children = []

    def _the_collection_is_the_way(self, line: Line, paid: Mapping[str, Any]) -> bool:
        """The row becomes the collection, in the words of what he does.

        The step is still the thing he ends up holding - the gift, never the
        lanterns - and what he does for it is the how (rule a).

        True when that settles the row.  It only does where the collection is
        one action repeated on a map (rule b): a collection whose parts are
        things to go and get is the plan's work and stays on it, opened into
        those parts, and this row only stops being a purchase.
        """
        from .by_hand import words_for

        record = paid["record"]
        name = str(record.get("name") or "")
        chest = str(paid.get("chest") or "")
        account = self.graph.account
        progress = (account.achievement(int(record["id"]))
                    if account is not None and record.get("id") else None)
        done_parts = int(getattr(progress, "current", 0) or 0)
        total = _how_many(record, progress)
        left = max(0, total - done_parts)
        where = ""
        try:
            found = self.everywhere.parts_are_places(record)
        except Exception:                            # noqa: BLE001 - no map data is an answer
            found = None
        if found is None:
            return False
        # The map is what the places say; how many there are is what the account
        # says it is counting, which is the number the row counts down.
        where = found[0]
        total = total or found[1]
        left = max(0, total - done_parts)
        said = words_for(record)
        about = {"left": f"{left:,}", "done": f"{done_parts:,}", "total": f"{total:,}",
                 "map": where or "the map", "chest": chest, "item": line.step,
                 "collection": name, "seller": str(paid.get("seller") or "the seller"),
                 "cost": str(paid.get("cost") or "")}
        if said:
            line.get = (f"{said['left_to_do'].format_map(about)} \u00b7 "
                        f"{said['so_far'].format_map(about)}")
            line.how = said["how"].format_map(about)
            rest = [one.format_map(about) for one in said.get("explain") or ()]
        else:
            line.get = f"{left:,} of {total:,} still to do"
            line.how = _join(f"finishing {name} pays the {chest}, and {line.step} is inside",
                             str(record.get("requirement") or ""))
            rest = [f"Finishing {name} pays the {chest}, and {line.step} is inside it, "
                    f"guaranteed.", str(record.get("requirement") or "")]
        # The other way - buying it from the seller the collection opens - is
        # still true, and whether it is open to him today is a fact of his
        # account, not a guess (rule d).
        again = int(getattr(progress, "repeated", 0) or 0)
        if paid.get("cost"):
            key = "the_other_way_again" if again else "the_other_way_first_time"
            if said.get(key):
                rest.append(said[key].format_map(about))
            elif again:
                rest.append(f"You have finished {name} once before, so the other way is open "
                            f"to you today: {about['seller']} sells it for {about['cost']}.")
            else:
                rest.append(f"The other way, buying it for {about['cost']}, opens only after "
                            f"you have finished {name} once.")
        line.explain = " ".join(one for one in rest if one).strip()
        line.kind = EARN
        line.get_copper = None
        line.time = NOT_MEASURED
        line.marked = SEEN_BY_THE_API
        line.can_tick = False
        line.other_ways = True
        line.needs = [one for one in line.needs if one != name]
        locked = self._not_unlocked(record, line)
        if locked:
            line.state = BLOCKED
            line.unblock = f"not unlocked yet: {locked}"
            line.how = _join(line.how, line.unblock)
        else:
            # Nothing is under it any more - the purchase it used to wait for is
            # behind "other ways" - so it is something he can go and do today.
            line.state, line.unblock = READY, ""
        return True

    #: What a run of each kind of making is called, in his words.
    A_RUN = {CRAFT: ("craft", "crafts"), FORGE: ("throw", "throws"),
             COMBINE: ("time", "times"), VISIT: ("visit", "visits")}

    def _recipes_on_the_rows(self, plan: Plan) -> None:
        """Every row that makes something, told what it is made from."""
        for line in plan.lines:
            if line.kind not in (CRAFT, FORGE, COMBINE) or line.state == DONE:
                continue
            step = self.speaks_for.get((line.item_id, line.step))
            if step is not None:
                self._what_it_is_made_from(line, step)

    def _what_it_is_made_from(self, line: Line, step: Step) -> None:
        """The recipe this row rests on, on the row; what he holds, behind it.

        Nine rows of his Obsidian Light Pants plan made something and not one
        named an ingredient.  The cost model walks the recipe to price it and
        now hands the per-run list out with the step, so the row can say it.
        """
        each = tuple(getattr(step, "each_run", ()) or ())
        runs = int(getattr(step, "runs", 0) or 0)
        if not each or runs <= 0:
            return
        if line.kind not in (CRAFT, FORGE, COMBINE):
            # A thing he already holds is not a thing he is making: the row
            # says he has them, and a recipe behind it would be an instruction
            # for work that is done.
            return
        one, many = self.A_RUN.get(line.kind, ("run", "runs"))
        # The game's own names, not pluralised: "1 Legendary Spike + 4 Gift of
        # Battle + 250 Memory of Battle + 2 Vision Crystal" (the picture).
        what = ingredients_words(each)
        said = f"{runs:,} {one if runs == 1 else many}: each {what}" if runs > 1 else what
        gives = getattr(step, "gives", None)
        if gives:
            floor, ceiling, average = gives
            said += f", gives {floor:,} to {ceiling:,} (about {average:g})"
        # One sentence: "at a Mystic Forge: 1 Legendary Spike + ...", and with
        # the count in front where it takes more than one turn: "Babyrasta,
        # Weaponsmith 500, any crafting station, 2 crafts: each 100 Armored
        # Scale + ..." (the picture's own words).
        # Beside the place, where he reads it first - not at the end of
        # whatever else the row has to say about reservations and chances.
        clauses = [one for one in re.split(r";\s*", (line.how or "").strip()) if one]
        if not clauses:
            line.how = said
            return
        if runs <= 1 and what in clauses[0]:
            # The way's own words are the recipe already ("double-click 1 Energy
            # of the Mists + ..."): said twice, it read as a list of eight.
            pass
        else:
            clauses[0] = f"{clauses[0]}, {said}" if runs > 1 else f"{clauses[0]}: {said}"
        line.how = "; ".join(clauses)
        # And how many of each he already holds, behind the row's own icon.
        account = self.graph.account
        holds = []
        for name in dict.fromkeys(name for name, _count in each):
            found = self._how_many_he_holds(name)
            holds.append(f"{name} (you have {found:,})" if found is not None
                         else f"{name} (not counted)")
        if holds:
            line.explain = _join(line.explain, "; ".join(holds) + ".")

    def _how_many_he_holds(self, name: str) -> int | None:
        """How many of a thing he has, by name - the wallet counts too."""
        in_hand = self._in_the_wallet(name)
        if in_hand is not None:
            return int(in_hand)
        account = self.graph.account
        reference = getattr(self.graph, "reference", None)
        if account is None or reference is None:
            return None
        found = getattr(reference, "_by_name", {}).get(str(name).lower()) or ()
        if not found:
            return None
        return int(account.owned_anywhere(int(found[0])) or 0)

    #: How much of a sentence stays on the row itself.  One sentence, near
    #: enough: the rest is behind the icon (block 11, section 7).
    ON_THE_LINE = 120

    def _in_a_few_words(self, line: Line | None, prose: str) -> str:
        """The short line, with the whole of it put behind the row's icon.

        The wiki writes a paragraph and a row has one line.  Nothing here says
        where the words came from: what he needs to know is what to do, and
        "the wiki says:" told him about Compass instead (his item 30).
        """
        said = re.sub(r"\s+", " ", str(prose or "")).strip()
        if not said:
            return ""
        if line is not None:
            line.explain = _join(line.explain, said)
        first = re.split(r"(?<=[.!?])\s+", said)[0].strip()
        if len(first) > self.ON_THE_LINE:
            first = _shorten(first, self.ON_THE_LINE)
        return first

    def _what_the_game_says(self, name: str) -> str:
        """The game's own description of a currency, or "".

        It is on his disk twice over - the wallet's own dataset and the item
        pages' ingredient lists - and no row had ever said it (block 11,
        section 7).
        """
        try:
            found = self.everywhere.currency_named(name) or {}
        except Exception:                                # noqa: BLE001 - no wallet data is an answer
            return ""
        said = re.sub(r"\s+", " ", str(found.get("description") or "")).strip()
        return said.rstrip(".") if said else ""

    def _worth_of(self, step: Step, amount: int) -> str:
        """What this much of a currency is worth in gold, if anything says."""
        found = self._in_the_wallet(step.name)
        if found is None:
            return ""
        try:
            currency_id = self._currency_ids.get(step.name)
            copper, _ = self.graph._currency_price(int(currency_id), amount)
        except Exception:                        # noqa: BLE001 - no value is an answer
            return ""
        return format_gold(copper) if copper else ""

    def _road_instead(self, line: Line, asked: str) -> str:
        """The normal way of getting it, with the replacement noted behind it."""
        hint = self.index.collection_hint(line.step) if self.index is not None else None
        prose = self.acquisition_text.get(line.step)
        if prose:
            # The sentence describing the repurchase is the offer we are moving
            # behind "other ways"; quoting it here says the same thing twice.
            prose = "; ".join(part for part in prose.split("; ")
                              if not self._A_REPLACEMENT.search(part)).strip(" ;.")
        if hint:
            said = hint
        elif prose:
            said = _join(self._in_a_few_words(line, prose), CHECK_IN_GAME)
            line.unconfirmed = True
        else:
            said = _join(NOT_KNOWN_ORDINARY, CHECK_IN_GAME)
            line.unconfirmed = True
        return _join(said, "replacement if you lose it: see other ways")

    @property
    def everywhere(self) -> Any:
        """The one lookup, built from what this plan already has open."""
        if self._everywhere is None:
            from ..everywhere import Everywhere

            self._everywhere = Everywhere(
                reference_dir=_reference_folder(self.graph),
                graph=self.graph, data=self.data, achievements=self.achievements,
                curated=getattr(self.graph, "curated", None),
                recipes=getattr(self.graph, "yours", None),
                account=getattr(self.graph, "account", None))
        return self._everywhere

    def _known_way(self, name: str, item_id: int | None = None) -> Any:
        """The first way any source on disk knows of getting this, or None."""
        try:
            found = self.everywhere.ways(item_id=item_id, name=name)
        except Exception:                            # noqa: BLE001 - a source that will not answer
            return None
        return found[0] if found else None

    def _last_resort(self, line: Line) -> str:
        """Something true, when everything else has been taken off a line.

        Every source on disk is asked before this says nothing is known (block
        11, section 1): the way it finds is the line's own way, not a note.
        """
        road = self._open_road(line.step, line)
        if road is not None:
            return road[1]
        way = self._known_way(line.step, line.item_id)
        if way is not None:
            line.kind = way.kind or line.kind
            if way.waypoint and way.waypoint not in line.waypoints:
                line.waypoints.append(way.waypoint)
            return way.words
        prose = self.acquisition_text.get(line.step)
        if prose:
            return _shorten(prose, PROSE_ON_A_LINE)
        if line.state != DONE:
            line.state, line.unblock = NOT_KNOWN, ""
        return NOT_KNOWN_ROW

    def _chips(self, plan: Plan) -> None:
        """Every chat code on every line becomes a chip, not text in a sentence.

        The cost model's lines already hand their waypoints over separately; a
        line from the requirement walk, or a collection's next part, carried the
        code inline in the words.  Same thing on the screen either way: one
        copyable chip on the text's centre line.
        """
        for line in plan.lines:
            for field_name in ("how", "unblock"):
                said = getattr(line, field_name) or ""
                if "[&" not in said:
                    continue
                for code in _WAYPOINT.findall(said):
                    if code not in line.waypoints:
                        line.waypoints.append(code)
                said = _WAYPOINT.sub("", said)
                said = re.sub(r"\s{2,}", " ", said)
                said = re.sub(r"\s+([;,.])", r"\1", said).strip(" ;,")
                # The code was the whole of what followed a separator, and a
                # separator with nothing after it is a line that looks broken.
                said = re.sub(r"\s*\u00b7\s*(?=[;,.]|$)", "", said)
                said = said.strip(" ;,\u00b7")
                setattr(line, field_name, said)

    def _roll_up(self, plan: Plan) -> None:
        """A line's figure is the sum of the figures beneath it.

        The cost model values what goes into a thing - the materials he already
        holds, the forge returns netted off, the whole economic picture.  That is
        the right answer to "what is this worth"; the plan asks "what is left to
        spend", which is the question the Making figure at the top already
        answers, and the two must not disagree on the same screen.

        A line with nothing beneath it keeps its own figure: that is where the
        money actually goes.
        """
        by_name = {line.step: line for line in plan.lines}
        settled: dict[str, int | None] = {}
        walking: set[str] = set()

        def share_of(parent: Line, child: Line) -> float:
            """How much of the child's cost this parent's own need accounts for.

            Five parents want a Memory of Battle between them; each is charged
            for the part it asked for, so the five of them come to what the one
            line costs and not to five times it.
            """
            asked = self.wants.get((parent.item_id, parent.step), {}).get(
                (child.item_id, child.step), 0)
            altogether = self.demand.get((child.item_id, child.step), (0, 0, None))[0]
            if not asked or not altogether:
                return 1.0
            return min(1.0, asked / altogether)

        def figure(line: Line) -> int | None:
            if line.step in settled:
                return settled[line.step]
            if line.step in walking:
                return line.get_copper          # a cycle: leave it as it was
            walking.add(line.step)
            below = [by_name[name] for name in line.needs if name in by_name]
            if not below:
                settled[line.step] = line.get_copper
                walking.discard(line.step)
                return line.get_copper
            parts = [(figure(child), share_of(line, child)) for child in below]
            priced = [amount * share for amount, share in parts if amount is not None]
            total = round(sum(priced)) if priced else None
            if line.state != DONE:
                line.get_copper = total
                line.get = (format_gold(total) if total
                            else "uses what you hold" if total == 0
                            else not_priced(NO_LISTING.format(what=line.step)))
            settled[line.step] = line.get_copper
            walking.discard(line.step)
            return line.get_copper

        for line in list(plan.lines):
            figure(line)

    def _paid_for(self, plan: Plan) -> list[Line]:
        """The lines whose price is actually paid, each counted once.

        The cost engine prices a craft at what the whole thing costs, ingredients
        included, and those ingredients are lines of their own.  Adding the lines
        up therefore counts the same gold at every level of the tree.  A line is
        paid for when nothing else on this plan is made out of it.
        """
        here = {line.step for line in plan.lines}
        return [line for line in plan.lines
                if line.state != DONE and not any(name in here for name in line.needs)]

    def _waiting(self, plan: Plan, result: CostResult | None) -> tuple[int, str]:
        """How long this plan waits, and what sets it.

        One arithmetic: the boxes say it to him, and the ways fold measures
        every way against it, and those two must be the same number.
        """
        found = (0, "")
        chains = [l for l in plan.lines if l.chain_days > 0 and l.state != DONE]
        if chains:
            worst = max(chains, key=lambda l: l.chain_days)
            # Name the chain, not just its last link: "Orrian Pearl, behind the
            # festival" tells him where the wait actually comes from.
            found = (worst.chain_days, (f"{worst.step}, behind {worst.chain_from}"
                                        if worst.chain_from else worst.step))
        elif result is not None and result.gated_days:
            found = (result.gated_days, result.gated_by or "")
        # A row that waits on a map's chest, one a day, waits exactly as a
        # reset-capped one does: the number is the one the row shows ("4 d"),
        # never worked out a second way (block 13, section 1b).
        chests = [l for l in plan.lines if l.days_waiting > 0 and l.state == WAITING]
        if chests:
            longest = max(chests, key=lambda l: l.days_waiting)
            if longest.days_waiting > found[0]:
                found = (longest.days_waiting, longest.step)
        return found

    def _seen_in_game(self, plan: Plan) -> None:
        """What the drop feed saw, on the lines that were waiting for it.

        It never changes a number.  The account's own reads are what say how
        many he has; this says that something arrived and when the reads caught
        up with it, which is the difference between a plan that is a few minutes
        stale and a plan that looks wrong.
        """
        if not self.seen:
            return
        for line in plan.lines:
            if line.item_id is None or line.state == DONE:
                continue
            found = self.seen.get(int(line.item_id))
            if found is not None:
                line.seen_in_game = found.words()

    def _ways(self, project: Project, plan: Plan, result: CostResult | None) -> None:
        """The ways behind every line, and the way the project's switch picks.

        Planned for cheapest - which is what every project starts as - the way
        in use is the one Compass worked out, exactly as before.  Planned for
        speed, the way in use is the quickest one that still fits inside what
        the project has to wait anyway, and the line is planned that way.  A way
        he picked himself beats both: he said how he wants to do it.
        """
        days = self._waiting(plan, result)[0] or None
        currencies = self.graph.reference.currencies if self.graph is not None else {}
        for line in plan.lines:
            if line.state == DONE or line.heading or line.short <= 0:
                continue
            picked = self.chosen.get(line.step)
            found = _ways.ways_for(line, data=self.data, account=self.graph.account,
                                   currencies=currencies, project=project.name, days=days,
                                   picked=picked, graph=self.graph,
                                   plan_for=project.plan_for, earn_pace=self.pace)
            line.ways = ([dict(w.to_dict(), thing=self._way_thing(line, w, plan)) for w in found]
                         if len(found) > 1 else [])
            if picked or project.plan_for != _ways.FASTEST:
                continue
            quickest = next((w for w in found if w.in_use and w.key != "plan"), None)
            if quickest is not None:
                self._from_way(line, quickest)

    #: What a way's own words name, in the order they are tried: the trading
    #: post ("bought up the sell listings"), the container it opens ("open 354x
    #: Heavy Crafting Bag", "finishing them pays the Chest of the Obscure"), the
    #: things it is made from ("at a Mystic Forge: 1 Gift of Battle + ..."), and
    #: the currency it is paid in ("with 1,250 of your 1,630 Static Charge").
    _AT_THE_TRADING_POST = re.compile(r"trading post|sell listings|buy orders?\b", re.I)
    _OPENS = re.compile(r"\b(?:open|opening|pays the)\s+(?:[\d,]+x?\s+)?([A-Z][^:;,.]+?)"
                        r"(?=\s*(?:[:;,.]|\band\b|$))")
    _MADE_FROM = re.compile(r"(?::|\+)\s*(?:each\s+)?[\d,]+\s+([^+;:]+?)\s*(?=\+|;|:|$)")
    _PAID_WITH = re.compile(r"\bwith [\d,]+ (?:of your [\d,]+ )?([^;,.()\[\]]+)")

    def _way_thing(self, line: Line, way: "_ways.Way", plan: Plan) -> dict[str, Any]:
        """The first thing a way names that has a picture, for its icon.

        His answer on 20 September, asked whether the lines under a row carry
        icons too: "they need to carry icons" (block 12, section 5a; his list,
        item 62).  A vendor's line names what the vendor is paid in; the trading
        post's names the coin; a way that opens something names the container;
        a way that makes the thing names the first thing it is made from, in the
        order its own words list them; a way paid in a currency names the
        currency.  A line that names nothing with a picture carries nothing, and
        the page keeps its place empty so the lines stay in a column.
        """
        if way.key.startswith("vendor:"):
            if way.currency:
                return self._thing_named(way.currency)
            return self._thing_named("Coin") if way.copper is not None else {}
        if way.key != "plan":
            return {}
        words = str(way.words or "")
        if self._AT_THE_TRADING_POST.search(words):
            return self._thing_named("Coin")
        for pattern in (self._OPENS, self._MADE_FROM, self._PAID_WITH):
            for found in pattern.finditer(words):
                thing = self._thing_named(found.group(1).strip())
                if thing:
                    return thing
        # Words that name nothing by itself: the first row beneath with a picture.
        by_step = {l.step: l for l in plan.lines}
        for name in line.needs:
            below = by_step.get(name)
            if below is None or below.step == line.step or not (below.icon or below.currency_id):
                continue
            return {"item_id": below.item_id, "currency_id": below.currency_id or None,
                    "name": below.step, "icon": below.icon, "rarity": below.rarity,
                    "currency": bool(below.currency_id)}
        # "buy 44x from the vendor": the rest of a line whose own words say what
        # that vendor is paid in ("with 15,650 of your 15,679 Research Note").
        for found in self._PAID_WITH.finditer(str(line.how or "")):
            thing = self._thing_named(found.group(1).strip())
            if thing:
                return thing
        return {}

    def _thing_named(self, name: str) -> dict[str, Any]:
        """A wallet currency or an item, by the name a line wrote it with."""
        said = str(name or "").strip()
        if not said:
            return {}
        if not self._currency_ids:
            self._currency_ids = {str(called): int(cid)
                                  for cid, called in (self.graph.reference.currencies or {}).items()}
        currency_id = self._currency_ids.get(said)
        if currency_id is not None:
            pictures = getattr(self.graph.reference, "currency_icons", {}) or {}
            icon = pictures.get(currency_id, "")
            return ({"currency_id": currency_id, "name": said, "icon": icon, "rarity": "",
                     "currency": True} if icon else {})
        item = self._items_named().get(said.lower())
        if item is None or not getattr(item, "icon", ""):
            return {}
        return {"item_id": int(item.id), "name": item.name, "icon": item.icon,
                "rarity": getattr(item, "rarity", "") or "", "currency": False}

    def _items_named(self) -> dict[str, Any]:
        """Every item by its name, the first of a name kept: worked out once per world."""
        found = getattr(self.graph, "_items_by_name_for_ways", None)
        if found is None:
            found = {}
            for item_id in sorted(self.graph.reference.items):
                item = self.graph.reference.items[item_id]
                found.setdefault(str(getattr(item, "name", "") or "").lower(), item)
            try:
                self.graph._items_by_name_for_ways = found
            except AttributeError:
                pass
        return found

    def _from_way(self, line: Line, way: "_ways.Way") -> None:
        """Plan this line the way the speed switch chose.

        The same rewriting a pick of his does, and for the same reason: the
        plan shows the way it is actually planning rather than quietly going
        back to the cheapest one.
        """
        line.kind = BUY
        if way.copper is not None:
            line.get, line.get_copper = format_gold(way.copper), way.copper
        elif way.currency:
            line.get, line.get_copper = f"{way.wants:,} {way.currency}", None
        if way.time:
            line.time = way.time
            if line.time != f"{line.days_waiting:,} d":
                # The row no longer shows the chest's days, so neither does
                # the box (block 13, section 1b: one figure).
                line.days_waiting = 0
        said = ", ".join(p for p in (way.words, way.after) if p)
        # How short he is of what this way charges travels with it.  Without it
        # a line reads "75 Elegy Mosaic, now" when he has sixty-five of them,
        # and the fold he chose it from was the only place that said so.
        if way.short:
            said = f"{said} · {way.short}"
        line.how = _join(said, PLANNED_FOR_SPEED)
        if way.waypoint and way.waypoint not in line.waypoints:
            line.waypoints.append(way.waypoint)

    def _summarise(self, plan: Plan, result: CostResult | None) -> None:
        summary = plan.summary
        summary.steps_total = len(plan.lines)
        for line in plan.lines:
            # Whatever road it came down, a thing he holds reads "have" (block
            # 11, section 2: "Astronomic Nexus Ring is done but does not read
            # 'have'" failed the suite at 7b71480 and at 36d5d7b alike).
            if line.state == DONE:
                line.kind = HAVE
            # What his pile is doing, put back on a line whose words were
            # rewritten after it was worked out (block 11, section 2).
            if line.reserved_note and "reserved" not in (line.how or ""):
                line.how = _join(line.how, line.reserved_note)
            # A row that waits on a step shows its own price, and says so
            # (block 17, section 2): "waits on The Mechanism; its own price 80c".
            if line.waits_on and line.state != DONE:
                # A price in coin is named as its own; a row priced in tickets
                # or not at all says what its money cell says.
                said = (f"its own price {format_gold(line.get_copper)}" if line.get_copper
                        else (line.get or ""))
                line.get_hover = f"waits on {_names_in_this_plan(line.waits_on)}" + (f"; {said}" if said else "")
        summary.steps_done = sum(1 for l in plan.lines if l.state == DONE)
        # Only what he actually pays for.  A craft's price already contains its
        # ingredients, and those ingredients are lines of their own, so adding
        # every line up counts the same gold two or three times over.  What is
        # paid is what is paid at the bottom: the lines nothing else on this plan
        # stands on.
        spends = self._paid_for(plan)
        priced = [l.get_copper for l in spends if l.get_copper is not None]
        summary.to_vendors = sum(l.to_vendors for l in spends if l.get_copper is not None)
        unpriced = [l for l in spends if l.get_copper is None and l.get != "nothing"]
        summary.left_to_spend_unknown = len(unpriced)
        summary.left_to_spend_not_priced = sum(1 for l in unpriced if is_a_reason(l.get))
        summary.left_to_spend_other = summary.left_to_spend_unknown - summary.left_to_spend_not_priced
        summary.left_to_spend =sum(priced) if priced else (None if summary.left_to_spend_unknown else 0)
        # The goal's own line is what the project costs, which is what was just
        # added up: splitting a shared cost among its parents rounds at every
        # level, and the one number he compares against the Making figure must
        # not be a few coppers off it.
        # ONE FIGURE IN EVERY CASE (block 50; the block-49 check's Finding 17):
        # priced open steps - their sum, on the goal line and in the box; none
        # priced and none that could not be - 0 on both ("uses what you hold" on
        # the line, "nothing" in the box); none priced and some that could not be
        # - "not priced" on both, never 0 on the line beside a box that says it
        # has no gold figure (his Obsidian Light Pants on 7 October: its four open
        # steps paid in Pinch of Stardust, lanterns and Research Note).
        goal = next((l for l in plan.lines if l.step == self.goal_name and l.state != DONE), None)
        if goal is not None and goal.needs:
            goal.get_copper = summary.left_to_spend
            if summary.left_to_spend is not None:
                goal.get = format_gold(summary.left_to_spend) if summary.left_to_spend else "uses what you hold"
            else:
                goal.get = summary.spend_text()
                if goal.waits_on:
                    # The money cell's hover says what the cell says (as the rows above it do).
                    goal.get_hover = f"waits on {_names_in_this_plan(goal.waits_on)}; {goal.get}"

        summary.days_left, summary.days_set_by = self._waiting(plan, result)
        summary.play_seconds = sum(l.play_seconds for l in plan.lines if l.state != DONE)
        summary.play_unmeasured = sum(1 for l in plan.lines
                                      if l.state != DONE and l.time == NOT_MEASURED)
        blocked = [l for l in plan.lines if l.state == BLOCKED]
        summary.blocked = len(blocked)
        if blocked:
            # The box has room for one sentence: the cause that shuts the most
            # rows, with its count, and how many other causes there are - the
            # same count the Command Center's strip makes (block 14, 4b-ii).
            shuts = what_shuts(plan.lines)
            first = shuts[0]
            more = len(shuts) - 1
            summary.blocked_first = first.words() + (
                f" \u00b7 {more:,} more cause" + ("" if more == 1 else "s") if more else "")
        unknown = [l for l in plan.lines if l.state == NOT_KNOWN]
        summary.not_known = len(unknown)
        if unknown:
            summary.not_known_first = unknown[0].step
            if len(unknown) > 1:
                summary.not_known_first += f" and {len(unknown) - 1:,} more"

        if summary.left_to_spend_unknown:
            plan.notes.append(_unpriced_note(summary, bool(priced)))
        if summary.play_unmeasured:
            plan.notes.append(
                f"{summary.play_unmeasured:,} step"
                f"{'' if summary.play_unmeasured == 1 else 's'} "
                f"{'is' if summary.play_unmeasured == 1 else 'are'} open-ended earning and your own pace has "
                f"not been measured yet, so no time is shown for "
                f"{'it' if summary.play_unmeasured == 1 else 'them'}")


def _how_many_runs(how: str, rounds: int, hours: float) -> str:
    """"run the track 3 more times, about 8 h each".

    Whatever he has to do over and over - a reward track, a run of a place -
    said the way he would say it, with how long one of them takes.  "3 times
    over" was arithmetic on a row that is meant to be an instruction (his list,
    item 8).
    """
    what = "the track" if "reward track" in (how or "").lower() else "it"
    each = _hours(int(max(0.0, float(hours or 0)) * 3600))
    return f"run {what} {rounds:,} more times, about {each} each"


def _unpriced_note(summary: Summary, priced: bool) -> str:
    """The note under the plan's table for the steps "left to spend" has no gold figure for (block 51, section 2).

    Two kinds, counted apart: a step PAID IN SOMETHING OTHER THAN GOLD - its get
    words name a currency, lanterns or an item (Pouch of Stardust's "1 now: 250
    Pinch of Stardust") - is priced, in that; a step NOTHING PRICES says "not
    priced: <why>".  The note used to call both "could not be priced" and to say
    "what the priced ones come to" also when nothing was priced (his Obsidian
    Light Pants on 7 October: four steps paid in Pinch of Stardust, lanterns lit
    and Research Note, none in gold).  The counts' words are the summary's own,
    which the box and the phone say too (block 52, section 2).
    """
    return summary.unpriced_words() + (", so 'left to spend' counts gold only and is what the priced ones come to"
                                       if priced else ", so 'left to spend' has no gold figure")


def _names_in_this_plan(names: Sequence[str]) -> str:
    """"The Mechanism", "A and B", "A, B and C"."""
    names = list(dict.fromkeys(names))
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _join(existing: str, extra: str) -> str:
    if not existing:
        return extra
    return existing if extra in existing else f"{existing}; {extra}"


def build_plan(project: Project, *, graph: Graph, **kwargs: Any) -> Plan:
    """One project's plan."""
    return PlanBuilder(graph=graph, **kwargs).build(project)


__all__ = ["Column", "Line", "Plan", "PlanBuilder", "Summary", "build_plan", "COLUMNS", "SHOWN",
           "READY", "WAITING", "BLOCKED", "DONE", "NOT_KNOWN", "BUY", "CRAFT", "EARN", "FORGE",
           "SEEN_BY_THE_API", "NOT_MEASURED", "CHECK_IN_GAME",
           "earn_words", "is_a_reason", "not_priced", "why_not_priced",
           "NOT_PRICED", "EARNED_NOT_BOUGHT", "NO_LISTING", "OUT_OF_THE_GAME",
           "NOT_PRICED_AT_ALL"]
