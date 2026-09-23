"""A forge Compass saw on your account, and the one question it asks about it.

The third way of knowing how something is made, and the only one that costs him
nothing: he forges a legendary, and within ten minutes the recorder has seen it
arrive while other things left the account.

That is not proof.  Ten minutes can hold two actions - a forge and a sale, a
purchase and a salvage - so Compass never writes the recipe down by itself.  It
asks, once, in a band across the top of every screen, naming what appeared and
what went: "Conflux appeared, and a Gift of the World, an Attuned Mist Band
(Infused), a Mystic Tribute and a Gift of Conquering left. Did you forge Conflux
from these?"  His yes is the recipe; his no is recorded as a no, and that event
is never asked about again.

**The question is asked only when nothing on record makes the thing** (block 10,
section 1).  On his first night of using Compass it asked him seven questions in
one evening and every one of them was a question it should never have asked: a
runestone Historian Meliza sells, a legendary relic that never left his account
at all, a Quip he had bought on the trading post, and three gifts whose recipes
the data already knew.  He answered No to all seven in sixteen seconds.

So before anything is asked, every way on record is consulted - his own
recipes, the addon's, ArenaNet's, a vendor who is not historical, and his own
trades.  Where one of them makes the thing he is never asked:

* a recipe on record with at least one of its ingredients seen leaving in the
  number it asks for is **written down** as ``seen on your account, matched the
  known recipe`` (block 4, section 1.3), and the Command Center says it once;
* a recipe whose ingredients were not seen leaving, a vendor who sells it, or
  his own trades: nothing is written and nothing is asked, and the log says
  what was seen and why nobody was asked.

Two snapshots ten minutes apart cannot tell "did not leave" from "left and was
replaced inside the window" - his Ley-Infused Sand rose by 1,150 in the ten
minutes 100 of them were spent - so a rule that wants every ingredient seen
leaving asks nonsense, and "the recipe says 250; 248 left" is not a difference
anybody can trust either.

And two more things keep it quiet, as they always did: only a legendary, or
something a project is working towards, is ever asked about; and something that
arrived with nothing leaving was not forged.

**What counts as held.**  The bags, the bank, material storage and the shared
slots - and nothing else.  What a character *wears* is no part of this watch:
a legendary worn out of the Legendary Armory is in two places at once, which
counted it twice and read as an arrival and a departure when he changed gear.
The Legendary Armory can only make something arrive; nothing in it ever leaves,
whoever wears it and however many characters wear it at the same time.

What it writes is two small files of its own, beside the recipes: the last
counts it saw, and the questions waiting.
"""

from __future__ import annotations

from .words import counted

import datetime as _dt
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from gw2api.storage import replace_patiently

from .archive import iter_snapshot
from .recipes import DIRNAME, day_and_month

#: Beside his recipes, because they are the same subject: this is where the
#: recipes that come from a confirmed forge are born.
LAST_SEEN = "last-seen.json"
QUESTIONS = "seen-questions.json"

#: The band's words, from the owner's board.  Every one of them reaches the
#: screen unchanged; only the names, the time and the day are filled in.
LEAD = "Seen on your account at {clock}"
ASKS = "{made} appeared, and {left} left. Did you forge {made} from these?"
SUB = ("Yes opens the recipe with these items filled in, for you to confirm or correct before it "
       "is saved. No records nothing and does not ask again.")
YES = "Yes, I forged it"
#: His three buttons (20 September): a No is about the ITEM and is for good, and
#: Later is not an answer at all.
NO = "No, I got it another way"
LATER = "Later"
#: And the small line under the question, which says what each one does.
WHAT_THEY_DO = ("Yes writes the recipe down and every plan uses it. "
                "No records nothing and never asks about this item again. "
                "Later hides this until the next time Compass opens.")
#: What the band used to add when a recipe on record nearly explained it.
#: Nothing writes this any more (block 10, section 1: two snapshots ten minutes
#: apart cannot tell "248 left" from "250 left and 2 came back"), and a question
#: that carries one was written down before the rule changed.
DIFFERS = "the recipe says {wanted:,} {name}; {left:,} left"

#: How many of the things that left are named before the rest are folded away.
FOLD_AT = 10


def write_down(state_dir: str | Path, seen: "Matched", *,
               now: _dt.datetime | None = None) -> Any:
    """A forge a recipe on record explains, written into his recipes file.

    What goes down is the recipe's own ingredients and the time it was seen - not
    everything that left the account in those ten minutes - because that is what
    happened.  The line says so in his own words: "seen on your account, matched the
    known recipe" (block 4, section 1.3).
    """
    from .recipes import MATCHED_THE_RECIPE, MYSTIC_FORGE, Input, RecipeBook

    # The recipe's own ingredients, named: from the ingredient itself, from what
    # was seen leaving, or from the item data the watcher had open.  Not every
    # ingredient is seen leaving any more - one made and used inside the same ten
    # minutes never shows - so the names cannot come from what left alone.
    names = {int(l.item_id): l.name for l in seen.left}
    names.update({int(k): v for k, v in (seen.names or {}).items() if v})
    inputs = [Input(int(i.item_id), str(getattr(i, "name", "") or names.get(int(i.item_id), "")),
                    int(i.quantity)) for i in _inputs_of(seen.recipe)]
    if not inputs:
        return None
    book = RecipeBook.load(state_dir)
    return book.add(output_item_id=int(seen.item_id), output=seen.item, inputs=inputs,
                    where=MYSTIC_FORGE, source=MATCHED_THE_RECIPE, seen_at=seen.seen_at, now=now)


def _whose(recipe: Any) -> str:
    """Whose recipe explained it, for the log line."""
    source = str(getattr(recipe, "source", "") or "")
    if source:
        return "your own recipe"
    return "a recipe the data already knows"


def _an(name: str) -> str:
    """``a Mystic Tribute`` / ``an Attuned Mist Band (Infused)``."""
    return f"{'an' if name[:1].lower() in 'aeiou' else 'a'} {name}"


def _inputs_of(recipe: Any) -> tuple[Any, ...]:
    """One recipe's inputs, whichever kind of recipe it is.

    His own recorded recipes call them ``inputs``; the addon's forge recipes
    call them ``ingredients``.  Both are on record, so both are read.
    """
    return tuple(getattr(recipe, "inputs", None) or getattr(recipe, "ingredients", None) or ())


def name_list(left: Sequence["Left"], fold_at: int = FOLD_AT) -> str:
    """The things that left, as a person would say them out loud."""
    said = [(_an(l.name) if l.quantity == 1 else f"{l.quantity:,} {l.name}") for l in left[:fold_at]]
    hidden = len(left) - len(said)
    if hidden > 0:
        said.append(f"{hidden:,} more")
    if not said:
        return "nothing"
    if len(said) == 1:
        return said[0]
    return ", ".join(said[:-1]) + " and " + said[-1]


@dataclass(frozen=True)
class OnRecordIngredient:
    """One thing a recipe on record asks for, in the shape this module reads."""

    item_id: int
    quantity: int
    name: str = ""


@dataclass(frozen=True)
class OnRecordRecipe:
    """A recipe that is not his and not the addon's: ArenaNet's own.

    The game's crafting recipes make thousands of things the Mystic Forge does
    not, and a thing the game itself knows how to craft is not a thing to ask
    him about (block 10, section 1).  Only the two fields this module reads.
    """

    output_item_id: int
    ingredients: tuple[OnRecordIngredient, ...]
    id: int = 0
    name: str = ""


def api_recipes_by_output(reference_dir: str | Path) -> dict[int, tuple[OnRecordRecipe, ...]]:
    """ArenaNet's crafting recipes, by what they make.

    Eight megabytes on disk, read in one pass and only when something has
    actually appeared: the recorder has no business reading it on a quiet cycle.
    Currency and guild-upgrade ingredients are left out - what this is asked is
    which ITEMS were seen leaving.
    """
    from .sources.arenanet import read_rows

    path = Path(reference_dir) / "api-recipes" / "recipes.jsonl"
    found: dict[int, list[OnRecordRecipe]] = {}
    if not path.is_file():
        return {}
    for row in read_rows(path):
        try:
            output = int(row["output_item_id"])
        except (KeyError, TypeError, ValueError):
            continue
        inputs: list[OnRecordIngredient] = []
        for raw in row.get("ingredients") or ():
            if not isinstance(raw, Mapping):
                continue
            kind = str(raw.get("type") or ("Item" if "item_id" in raw else ""))
            ident = raw.get("id", raw.get("item_id"))
            if kind != "Item" or ident is None:
                continue
            try:
                inputs.append(OnRecordIngredient(int(ident), int(raw.get("count") or 0)))
            except (TypeError, ValueError):
                continue
        if inputs:
            found.setdefault(output, []).append(
                OnRecordRecipe(output_item_id=output, ingredients=tuple(inputs),
                               id=int(row.get("id") or 0)))
    return {output: tuple(rows) for output, rows in found.items()}


@dataclass(frozen=True)
class Left:
    """One thing that went out of the account in the same ten minutes."""

    item_id: int
    name: str
    quantity: int

    def to_dict(self) -> dict[str, Any]:
        return {"item_id": self.item_id, "name": self.name, "quantity": self.quantity}


@dataclass
class Question:
    """One thing Compass saw, waiting on his yes or no."""

    id: str
    item_id: int
    item: str
    seen_at: str
    left: list[Left] = field(default_factory=list)
    answered: str = ""            # "" | "yes" | "no"
    answered_at: str = ""
    #: Set when the rule changed under a question that was still waiting and the
    #: rule as it is now would not have asked it: a way on record makes the thing
    #: (block 10, section 1).  It is not an answer of his, so it is not a yes or
    #: a no; it is a question that should never have been asked, and it is never
    #: shown again.
    not_asked_any_more: str = ""
    #: Set when a recipe for this output was already on record, so only its own
    #: inputs were named rather than everything that left.
    from_recipe: bool = False
    #: Where what left does not match the recipe on record, said in his words:
    #: "the recipe says 250 Mystic Runestones; 248 left" (block 4, section 1.3).
    difference: str = ""

    @property
    def clock(self) -> str:
        at = _parse(self.seen_at)
        return at.astimezone().strftime("%H:%M") if at else "?"

    @property
    def lead(self) -> str:
        return LEAD.format(clock=self.clock)

    @property
    def words(self) -> str:
        said = ASKS.format(made=self.item, left=name_list(self.left))
        return f"{said} ({self.difference})" if self.difference else said

    @property
    def sub(self) -> str:
        # Yes no longer records anything by itself: it opens the recipe form with
        # what was seen filled in, and nothing is written until he saves it.
        return SUB

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "item_id": self.item_id, "item": self.item, "seen_at": self.seen_at,
                "left": [l.to_dict() for l in self.left], "answered": self.answered,
                "answered_at": self.answered_at, "from_recipe": self.from_recipe,
                "difference": self.difference, "not_asked_any_more": self.not_asked_any_more}

    def for_screen(self) -> dict[str, Any]:
        """What the band draws: its words, and the two answers."""
        return {"id": self.id, "item_id": self.item_id, "item": self.item, "lead": self.lead,
                "words": self.words, "sub": self.sub, "yes": YES, "no": NO, "later": LATER,
                "what_they_do": WHAT_THEY_DO,
                "difference": self.difference,
                "left": [l.to_dict() for l in self.left]}

    @classmethod
    def from_dict(cls, row: Mapping[str, Any]) -> "Question | None":
        try:
            return cls(id=str(row["id"]), item_id=int(row["item_id"]), item=str(row.get("item") or ""),
                       seen_at=str(row.get("seen_at") or ""),
                       left=[Left(int(l["item_id"]), str(l.get("name") or ""), int(l.get("quantity") or 0))
                             for l in row.get("left") or () if isinstance(l, Mapping)],
                       answered=str(row.get("answered") or ""), answered_at=str(row.get("answered_at") or ""),
                       from_recipe=bool(row.get("from_recipe")),
                       difference=str(row.get("difference") or ""),
                       not_asked_any_more=str(row.get("not_asked_any_more") or ""))
        except (KeyError, TypeError, ValueError):
            return None


def _added(*pools: Mapping[int, int]) -> dict[int, int]:
    """Two counts of one account, added: what he holds and what the armory holds."""
    total: dict[int, int] = {}
    for pool in pools:
        for item_id, count in (pool or {}).items():
            total[int(item_id)] = total.get(int(item_id), 0) + int(count)
    return total


def _numbers(raw: Any) -> dict[int, int]:
    """``{"19721": 250}`` read back as ``{19721: 250}``, and nothing that will not read."""
    found: dict[int, int] = {}
    for key, value in (raw or {}).items() if isinstance(raw, Mapping) else ():
        try:
            found[int(key)] = int(value)
        except (TypeError, ValueError):
            continue
    return found


def _parse(stamp: Any) -> _dt.datetime | None:
    text = str(stamp or "").strip()
    if not text:
        return None
    try:
        parsed = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)


@dataclass
class Matched:
    """A forge nobody needs to be asked about: a recipe on record explains it.

    Block 4, section 1.3.  It carries what the recipe said and what left, so the
    recorder can write the line in his recipes file and say it once on the quiet
    line, and nothing else happens: no band, no question, no waiting.
    """

    item_id: int
    item: str
    seen_at: str
    left: list["Left"] = field(default_factory=list)
    #: The recipe that explained it - his own, or the addon's.
    recipe: Any = None
    #: Where it came from, for the log: "your own recipe" or "the addon's recipe".
    whose: str = ""
    #: Names for the recipe's ingredients, so the line it writes can name one
    #: that was never seen leaving (block 10, section 1).
    names: dict[int, str] = field(default_factory=dict)

    @property
    def words(self) -> str:
        """"Gift of Darkness forged at 18:26, matched the known recipe"."""
        at = _parse(self.seen_at)
        return f"{self.item} forged at {at.astimezone().strftime('%H:%M') if at else '?'}, " \
               f"matched the known recipe"


@dataclass
class Quiet:
    """Something arrived, a way on record makes it, and nobody was asked.

    Block 10, section 1.  Nothing is written in his recipes - a vendor offer and
    a trade are not recipes, and a recipe whose ingredients were not seen leaving
    is not a forge anybody watched - so this is one line in the log and nothing
    else: "Seer Runestone arrived; Historian Meliza sells it; not asked".
    """

    item_id: int
    item: str
    seen_at: str
    #: Why nobody was asked, in the words the log line uses.
    because: str = ""
    #: What left in that interval, for the log's own count.
    left: list["Left"] = field(default_factory=list)

    @property
    def words(self) -> str:
        return f"{self.item} arrived; {self.because}; not asked"


#: Why a question is closed when he says he got the thing another way.
ANOTHER_WAY = "you said you get this another way"


class Questions:
    """The queue: in the order they were seen, one band at a time."""

    def __init__(self, questions: Iterable[Question] = (), path: Path | None = None,
                 never_ask: Iterable[int] = ()) -> None:
        self.questions: list[Question] = list(questions)
        self.path = path
        #: The items he has said he got another way.  Not a new record kind: it
        #: is a field of the questions file, which Compass already keeps (block
        #: 11, section 10).
        self.never_ask: set[int] = {int(one) for one in never_ask or ()}

    @classmethod
    def file(cls, state_dir: str | Path) -> Path:
        return Path(state_dir) / DIRNAME / QUESTIONS

    @classmethod
    def load(cls, state_dir: str | Path) -> "Questions":
        path = cls.file(state_dir)
        if not path.is_file():
            return cls(path=path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls(path=path)
        from . import records

        seen = records.note_loaded(path, raw, "questions")
        found = [Question.from_dict(r) for r in raw.get("questions") or () if isinstance(r, Mapping)]
        never = []
        for one in raw.get("never_ask") or ():
            try:
                never.append(int(one))
            except (TypeError, ValueError):
                continue
        queue = cls([q for q in found if q is not None], path=path, never_ask=never)
        queue.records_seen = seen
        return queue

    def save(self) -> Path | None:
        if self.path is None:
            return None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"what": "Things Compass saw arrive on your account while other things left. Each one "
                           "waits for your yes or no; nothing is recorded until you answer.",
                   "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
                   "questions": [q.to_dict() for q in self.questions],
                   # The things he has said he gets another way: never asked
                   # about again, whatever they do on his account (block 11,
                   # section 10).
                   "never_ask": sorted(self.never_ask)}
        from . import records

        records.save_merged(self.path, payload, kind="questions", before=getattr(self, "records_seen", None))
        return self.path

    @property
    def waiting(self) -> list[Question]:
        return [q for q in self.questions
                if not q.answered and not q.not_asked_any_more
                and int(q.item_id) not in self.never_ask]

    def got_it_another_way(self, item_id: int, question_id: str = "",
                           *, now: _dt.datetime | None = None) -> None:
        """He said he gets this one another way: never ask about it again.

        About the ITEM, not about the ten minutes it was seen in: the same
        legendary arriving next month is the same answer (his ruling, 20
        September).  Nothing is written down about how it was made, because he
        has just said Compass does not know.
        """
        self.never_ask.add(int(item_id))
        said = self.get(str(question_id)) if question_id else None
        for question in self.questions:
            if int(question.item_id) != int(item_id) or question.answered:
                continue
            question.not_asked_any_more = ANOTHER_WAY
        if said is not None and not said.answered:
            said.answered_at = (now or _dt.datetime.now(tz=_dt.timezone.utc)).isoformat()
        self.save()

    def first(self) -> Question | None:
        """The band on every screen is the oldest unanswered one, and only it."""
        return self.waiting[0] if self.waiting else None

    def get(self, question_id: str) -> Question | None:
        return next((q for q in self.questions if q.id == str(question_id)), None)

    def add(self, question: Question) -> Question:
        self.questions.append(question)
        self.save()
        return question

    def answer(self, question_id: str, said_yes: bool, *, now: _dt.datetime | None = None) -> Question | None:
        question = self.get(question_id)
        if question is None or question.answered:
            return None
        question.answered = "yes" if said_yes else "no"
        question.answered_at = (now or _dt.datetime.now(tz=_dt.timezone.utc)).isoformat()
        self.save()
        return question


# ------------------------------------------------------------ what is held --

#: Row kinds this watch never counts.  ``area`` rows say what was observed and
#: carry no item; ``equipped`` rows are what a character is wearing, and what he
#: wears is no part of this watch at all - never an arrival, never a departure
#: (block 10, section 1).  A legendary worn out of the armory sits in both the
#: armory's rows and the equipped ones, and counting both read as an arrival on
#: every gear change: "did you forge a Relic of the Deadeye out of your rifle?"
NOT_HELD = ("area", "equipped")


def counts_from(rows: Iterable[Mapping[str, Any]]) -> dict[int, int]:
    """How many of each item these rows say he holds: bags, bank, materials, shared.

    The holdings rows and nothing else.  What a character wears comes down the
    same cycle as an ``equipped`` row and is skipped here, as are the area rows
    that say what was observed.
    """
    counts: dict[int, int] = {}
    for row in rows:
        if row.get("kind") in NOT_HELD:
            continue
        try:
            item_id, count = int(row["item_id"]), int(row.get("count") or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if count:
            counts[item_id] = counts.get(item_id, 0) + count
    return counts


def armory_counts(archive_root: str | Path) -> dict[int, int]:
    """What the Legendary Armory held, from the newest snapshot that asked.

    The armory is read by the account cycle rather than the holdings one, so this
    can be up to half an hour behind.  That is worth saying and not worth
    hiding: a legendary that reaches the armory without ever touching a bag is
    the one case this catches at all.
    """
    root = Path(archive_root) / "market" / "account"
    if not root.is_dir():
        return {}
    from .shared import whole_files
    files = sorted(whole_files(root),
                   reverse=True)
    for path in files[:8]:
        try:
            _, rows, _ = iter_snapshot(path)
        except (OSError, ValueError):
            continue
        found: dict[int, int] = {}
        asked = False
        for row in rows:
            if row.get("kind") == "area" and str(row.get("area")) == "armory":
                asked = bool(row.get("observed"))
                continue
            if row.get("kind") != "armory":
                continue
            try:
                found[int(row["item_id"])] = found.get(int(row["item_id"]), 0) + int(row.get("count") or 1)
            except (KeyError, TypeError, ValueError):
                continue
        if asked:
            return found
    return {}


#: How far back his own trades are looked at.  A purchase that filled overnight
#: and was collected the next evening is still where the thing came from, and the
#: ten minutes between two reads say nothing about when it was bought (block 10,
#: section 1: the Quip he bought at 21:00 and collected at 23:10).
TRADES_DAYS = 14


def bought_on_the_trading_post(archive_root: str | Path, item_id: int,
                               since: _dt.datetime | None = None, *,
                               now: _dt.datetime | None = None,
                               days: int = TRADES_DAYS) -> str:
    """Why his own trades explain this arrival, or "" when they do not.

    Two things count, and both are his own record of his own trading:

    * a completed purchase of this item in the last fourteen days;
    * the item sitting in the delivery box in a recorded snapshot - what was
      bought earlier and collected now, which is exactly the case the ten-minute
      window cannot see.

    The transactions the recorder writes are laid out a day to a folder, so only
    the folders inside the window are opened.
    """
    root = Path(archive_root) / "market" / "transactions"
    if not root.is_dir():
        return ""
    now = now or (since or _dt.datetime.now(tz=_dt.timezone.utc))
    cutoff = now - _dt.timedelta(days=max(1, int(days)))
    for path in _snapshots_since(root, cutoff):
        try:
            _, rows, _ = iter_snapshot(path)
        except (OSError, ValueError):
            continue
        for row in rows:
            kind = str(row.get("kind") or "")
            if kind not in ("history_buy", "delivery"):
                continue
            try:
                if int(row["item_id"]) != int(item_id):
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            if kind == "delivery":
                return "it was in your delivery box"
            at = _parse(row.get("purchased") or row.get("created"))
            if at is not None and at >= cutoff:
                return f"you bought it on the trading post on {day_and_month(at)}"
    return ""


def _snapshots_since(root: Path, cutoff: _dt.datetime) -> list[Path]:
    """The recorder's snapshots written since ``cutoff``, newest first.

    A day to a folder, named for the day, so the folders older than the window
    are never opened at all: fourteen days of transactions is about five hundred
    small files and every one of the others would be a read for nothing.
    """
    oldest = f"{cutoff.astimezone(_dt.timezone.utc):%Y-%m-%d}"
    found: list[Path] = []
    for day in sorted((d for d in root.iterdir() if d.is_dir()), reverse=True):
        if day.name < oldest:
            break
        found += sorted((f for f in day.iterdir()
                         if f.is_file() and ".jsonl" in f.name and not f.name.endswith(".part")),
                        reverse=True)
    # A snapshot written straight into the root rather than a day folder.
    found += sorted((f for f in root.iterdir()
                     if f.is_file() and ".jsonl" in f.name and not f.name.endswith(".part")),
                    reverse=True)
    return found


# ------------------------------------------------------------- the watcher --

class ForgeWatch:
    """Two consecutive reads of the account, and the question the difference asks."""

    def __init__(self, state_dir: str | Path, *, archive_root: str | Path | None = None,
                 reference_dir: str | Path | None = None,
                 names: Mapping[int, tuple[str, str]] | None = None,
                 goals: Iterable[int] = (), recipes_for: Any = None,
                 sold_for: Any = None) -> None:
        self.state_dir = Path(state_dir)
        self.archive_root = Path(archive_root) if archive_root else None
        #: Where the item data lives, for the names and rarities.  Read once, and
        #: only when something has actually appeared: the recorder has no graph
        #: and no business building one for a question nobody is asking.
        self.reference_dir = Path(reference_dir) if reference_dir else None
        #: item id -> (name, rarity).  Handed in, or loaded from the reference
        #: items the first time something actually appears.
        self.names = dict(names or {})
        self.goals = {int(i) for i in goals}
        #: A callable answering "what recipes are on record for this output",
        #: so a question can name the recipe's own inputs rather than everything.
        self.recipes_for = recipes_for
        #: A callable answering "who sells this", from the offers that are live:
        #: the addon's vendors and gw2.app's, historical ones left out.  A thing
        #: a vendor sells was never forged, and he is not asked about it (block
        #: 10, section 1).
        self.sold_for = sold_for

    # -- the files ----------------------------------------------------------

    @property
    def last_seen_path(self) -> Path:
        return self.state_dir / DIRNAME / LAST_SEEN

    def last_seen(self) -> tuple[dict[int, int], dict[int, int], str]:
        """What he held, what the armory held, and when - the last time it looked."""
        path = self.last_seen_path
        if not path.is_file():
            return {}, {}, ""
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}, {}, ""
        return _numbers(raw.get("counts")), _numbers(raw.get("armory")), str(raw.get("at") or "")

    def remember(self, counts: Mapping[int, int], at: str,
                 armory: Mapping[int, int] | None = None) -> Path:
        path = self.last_seen_path
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"what": "What your account held when the recorder last looked. Compared with the next "
                           "look to notice a legendary arriving while its inputs leave.",
                   "at": at, "counts": {str(k): v for k, v in sorted(counts.items())},
                   "armory": {str(k): v for k, v in sorted((armory or {}).items())}}
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload) + "\n", encoding="utf-8")
        replace_patiently(tmp, path)
        return path

    # -- one look -----------------------------------------------------------

    def look(self, counts: Mapping[int, int], *, armory: Mapping[int, int] | None = None,
             now: _dt.datetime | None = None,
             questions: Questions | None = None) -> "Question | Matched | Quiet | None":
        """Compare this read with the last, and ask only when nothing on record makes it.

        ``counts`` is what he holds: the bags, the bank, material storage and the
        shared slots.  ``armory`` is the Legendary Armory, counted apart because
        it plays by its own rules - it can make something arrive and nothing in
        it ever leaves (block 10, section 1).

        Both are remembered whatever the answer, so a question is only ever asked
        about one interval - the one it was seen in.

        Four answers come back.  ``None``: nothing happened worth a word.  A
        ``Matched``: a recipe on record makes it and an ingredient was seen
        leaving, so the recorder writes it down (block 4, section 1.3).  A
        ``Quiet``: a way on record makes it, so nobody is asked and nothing is
        written.  A ``Question``: nothing on record makes it, and it names
        everything that left.
        """
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        before, armory_before, before_at = self.last_seen()
        # An armory nobody read this cycle is not an empty armory: the account
        # cycle asks about it every half hour, and reading {} as nought would
        # make every legendary in it arrive and leave by turns.
        armory_now = dict(armory or {}) or dict(armory_before)
        self.remember(counts, now.isoformat(), armory_now)
        if not before:
            return None                      # the first look has nothing to compare with
        total_before = _added(before, armory_before)
        total_now = _added(counts, armory_now)
        appeared = [i for i, n in total_now.items() if n > 0 and total_before.get(i, 0) == 0]
        if not appeared:
            return None
        worth_asking = [i for i in appeared if self._worth_asking(i)]
        if not worth_asking:
            return None
        gone = self._what_left(before, counts, total_before, total_now)
        if not gone:
            return None                      # it arrived with nothing leaving: not a forge
        return self._say_what_happened(worth_asking[0], gone, now=now, questions=questions)

    def _what_left(self, before: Mapping[int, int], counts: Mapping[int, int],
                   total_before: Mapping[int, int], total_now: Mapping[int, int]) -> list[Left]:
        """What went out of the bags, the bank, materials and the shared slots.

        Out of the account, not out of one pocket: a legendary deposited into the
        armory leaves his bags and has not left him, and the armory's own count
        says so.  Nothing in the armory ever leaves.
        """
        gone: list[Left] = []
        for item_id, held in before.items():
            went = min(held - counts.get(item_id, 0),
                       total_before.get(item_id, 0) - total_now.get(item_id, 0))
            if went > 0:
                gone.append(Left(item_id, self._name(item_id), went))
        return gone

    def _say_what_happened(self, made: int, gone: list[Left], *, now: _dt.datetime,
                           questions: Questions | None = None) -> "Question | Matched | Quiet":
        """The one rule: he is asked only when nothing on record makes this.

        In this order, because each one explains more than the next.  A recipe
        with an ingredient seen leaving is a forge that happened and is written
        down; his own trades and a vendor say where it came from instead; and a
        recipe nobody was seen using says the data knows the thing without
        saying that this was it.
        """
        matched = self._matched_recipe(made, gone)
        if matched is not None:
            named, recipe = matched
            return Matched(item_id=made, item=self._name(made), seen_at=now.isoformat(),
                           left=named, recipe=recipe, whose=_whose(recipe),
                           names={int(i.item_id): str(getattr(i, "name", "") or self._name(i.item_id))
                                  for i in _inputs_of(recipe) if int(getattr(i, "item_id", 0) or 0)})
        because = self._a_way_on_record(made, now=now)
        if because:
            return Quiet(item_id=made, item=self._name(made), seen_at=now.isoformat(),
                         because=because, left=list(gone))
        question = Question(id=now.isoformat(), item_id=made, item=self._name(made),
                            seen_at=now.isoformat(),
                            left=sorted(gone, key=lambda l: (-l.quantity, l.name)))
        (questions or Questions.load(self.state_dir)).add(question)
        return question

    def _matched_recipe(self, made: int, gone: list[Left]) -> tuple[list[Left], Any] | None:
        """A recipe on record with at least one ingredient seen leaving in full.

        Not every ingredient: two snapshots ten minutes apart cannot see one that
        was made and used up between them (his Mystic Motes went 0 to 0 while
        seventy-five of them were forged and spent), and they cannot see one that
        arrived again in the same ten minutes either (his Ley-Infused Sand rose
        by 1,150 while 100 were spent).  One ingredient leaving in the number the
        recipe asks for is what a forge looks like from outside; nothing leaving
        at all is not (block 10, section 1).
        """
        by_id = {l.item_id: l for l in gone}
        for recipe in (self.recipes_for(made) if self.recipes_for is not None else ()):
            inputs = [i for i in _inputs_of(recipe) if int(getattr(i, "item_id", 0) or 0)]
            if not inputs:
                continue
            seen = [by_id[int(i.item_id)] for i in inputs
                    if int(i.item_id) in by_id and by_id[int(i.item_id)].quantity >= int(i.quantity)]
            if seen:
                return seen, recipe
        return None

    def _a_way_on_record(self, made: int, *, now: _dt.datetime) -> str:
        """Why nobody is asked about this, or "" when nothing on record makes it.

        His own trades first, because they are his own record of this very thing
        arriving; then a vendor who is not historical; then a recipe the data
        knows but nobody was seen using.
        """
        if self.archive_root is not None:
            bought = bought_on_the_trading_post(self.archive_root, made, now=now)
            if bought:
                return bought
        sellers = self._sold_by(made)
        if sellers:
            said = (sellers[0] if len(sellers) == 1
                    else f"{sellers[0]} and {counted(len(sellers) - 1, 'other')}")
            return f"{said} sells it"
        if self.recipes_for is not None and any(_inputs_of(r) for r in self.recipes_for(made)):
            return "a recipe the data already knows makes it, and none of it was seen leaving"
        return ""

    def _sold_by(self, made: int) -> tuple[str, ...]:
        """Who sells this, by the sources that carry live offers only."""
        if self.sold_for is None:
            return ()
        try:
            return tuple(str(name) for name in self.sold_for(int(made)) if str(name).strip())
        except Exception:                            # noqa: BLE001 - no offer is an answer
            return ()

    def not_asked_any_more(self, question: "Question") -> str:
        """Why this waiting question would not be asked today, or "".

        The rule changed under the questions that were already waiting (block 10,
        section 1), and a question the rule would not ask now must not be put in
        front of him to answer on the old one.  It is closed with the reason,
        and never shown again.  Nothing is written down either way: a question
        is not evidence of a forge.
        """
        if question.answered or question.not_asked_any_more:
            return ""
        if self._matched_recipe(question.item_id, list(question.left)) is not None:
            return "a recipe on record makes it"
        return self._a_way_on_record(question.item_id, now=_parse(question.seen_at)
                                     or _dt.datetime.now(tz=_dt.timezone.utc))

    def _worth_asking(self, item_id: int) -> bool:
        """Only a legendary, or something a project is working towards."""
        if int(item_id) in self.goals:
            return True
        return self._rarity(item_id) == "Legendary"

    # -- the item data, read only when something has appeared ---------------

    def _load_names(self) -> None:
        if self.names or self.reference_dir is None:
            return
        from .graph.loaders import items_names_and_rarities

        self.names = items_names_and_rarities(self.reference_dir)

    def _name(self, item_id: int) -> str:
        self._load_names()
        found = self.names.get(int(item_id))
        return found[0] if found else f"item {int(item_id)}"

    def _rarity(self, item_id: int) -> str:
        self._load_names()
        found = self.names.get(int(item_id))
        return found[1] if found else ""


__all__ = [
    "_inputs_of", "ForgeWatch", "Question", "Questions", "Matched", "Quiet", "write_down", "Left",
    "ANOTHER_WAY", "YES", "NO", "LATER", "WHAT_THEY_DO",
    "counts_from", "armory_counts", "bought_on_the_trading_post", "name_list",
    "api_recipes_by_output", "OnRecordRecipe", "OnRecordIngredient",
    "LEAD", "ASKS", "SUB", "YES", "NO", "NOT_HELD",
    "LAST_SEEN", "QUESTIONS", "FOLD_AT", "TRADES_DAYS"]
