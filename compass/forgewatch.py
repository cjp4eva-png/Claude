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

Three things keep it quiet:

* only a legendary, or something a project is working towards, is ever asked
  about - nobody wants to be asked about mithril ore;
* something that arrived with nothing leaving was not forged, and nothing is
  asked;
* and if the recorder's own trades cycle shows it was bought on the trading post
  in that window, there is nothing to ask either.

What it reads is what the recorder already fetches: the holdings rows, the
equipped rows that come with them, and the Legendary Armory from the newest
account snapshot that asked about it.  What it writes is two small files of its
own, beside the recipes: the last counts it saw, and the questions waiting.
"""

from __future__ import annotations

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
NO = "No"

#: How many of the things that left are named before the rest are folded away.
FOLD_AT = 10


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
    #: Set when a recipe for this output was already on record, so only its own
    #: inputs were named rather than everything that left.
    from_recipe: bool = False

    @property
    def clock(self) -> str:
        at = _parse(self.seen_at)
        return at.astimezone().strftime("%H:%M") if at else "?"

    @property
    def lead(self) -> str:
        return LEAD.format(clock=self.clock)

    @property
    def words(self) -> str:
        return ASKS.format(made=self.item, left=name_list(self.left))

    @property
    def sub(self) -> str:
        # Yes no longer records anything by itself: it opens the recipe form with
        # what was seen filled in, and nothing is written until he saves it.
        return SUB

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "item_id": self.item_id, "item": self.item, "seen_at": self.seen_at,
                "left": [l.to_dict() for l in self.left], "answered": self.answered,
                "answered_at": self.answered_at, "from_recipe": self.from_recipe}

    def for_screen(self) -> dict[str, Any]:
        """What the band draws: its words, and the two answers."""
        return {"id": self.id, "item_id": self.item_id, "item": self.item, "lead": self.lead,
                "words": self.words, "sub": self.sub, "yes": YES, "no": NO,
                "left": [l.to_dict() for l in self.left]}

    @classmethod
    def from_dict(cls, row: Mapping[str, Any]) -> "Question | None":
        try:
            return cls(id=str(row["id"]), item_id=int(row["item_id"]), item=str(row.get("item") or ""),
                       seen_at=str(row.get("seen_at") or ""),
                       left=[Left(int(l["item_id"]), str(l.get("name") or ""), int(l.get("quantity") or 0))
                             for l in row.get("left") or () if isinstance(l, Mapping)],
                       answered=str(row.get("answered") or ""), answered_at=str(row.get("answered_at") or ""),
                       from_recipe=bool(row.get("from_recipe")))
        except (KeyError, TypeError, ValueError):
            return None


def _parse(stamp: Any) -> _dt.datetime | None:
    text = str(stamp or "").strip()
    if not text:
        return None
    try:
        parsed = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)


class Questions:
    """The queue: in the order they were seen, one band at a time."""

    def __init__(self, questions: Iterable[Question] = (), path: Path | None = None) -> None:
        self.questions: list[Question] = list(questions)
        self.path = path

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
        queue = cls([q for q in found if q is not None], path=path)
        queue.records_seen = seen
        return queue

    def save(self) -> Path | None:
        if self.path is None:
            return None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"what": "Things Compass saw arrive on your account while other things left. Each one "
                           "waits for your yes or no; nothing is recorded until you answer.",
                   "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
                   "questions": [q.to_dict() for q in self.questions]}
        from . import records

        records.save_merged(self.path, payload, kind="questions", before=getattr(self, "records_seen", None))
        return self.path

    @property
    def waiting(self) -> list[Question]:
        return [q for q in self.questions if not q.answered]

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

def counts_from(rows: Iterable[Mapping[str, Any]]) -> dict[int, int]:
    """How many of each item these rows say the account holds.

    Holdings rows and equipped rows have the same two fields that matter, so one
    pass counts both; the area rows that say what was observed carry no item and
    are skipped.
    """
    counts: dict[int, int] = {}
    for row in rows:
        if row.get("kind") == "area":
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
    files = sorted((p for p in root.rglob("*.jsonl*") if p.is_file() and not p.name.endswith(".part")),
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


def bought_on_the_trading_post(archive_root: str | Path, item_id: int, since: _dt.datetime) -> bool:
    """Whether his own trades show this item bought through the post since then.

    Asked of the newest transaction snapshots only: the recorder writes one every
    few minutes, so the window this is about is always in the last of them.
    """
    root = Path(archive_root) / "market" / "transactions"
    if not root.is_dir():
        return False
    files = sorted((p for p in root.rglob("*.jsonl*") if p.is_file() and not p.name.endswith(".part")),
                   reverse=True)
    for path in files[:6]:
        try:
            header, rows, _ = iter_snapshot(path)
        except (OSError, ValueError):
            continue
        for row in rows:
            if str(row.get("kind")) != "history_buy":
                continue
            try:
                if int(row["item_id"]) != int(item_id):
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            at = _parse(row.get("purchased") or row.get("created"))
            if at is not None and at >= since:
                return True
        started = _parse(header.get("started_at"))
        if started is not None and started < since:
            break                       # older than the window: nothing before it can matter
    return False


# ------------------------------------------------------------- the watcher --

class ForgeWatch:
    """Two consecutive reads of the account, and the question the difference asks."""

    def __init__(self, state_dir: str | Path, *, archive_root: str | Path | None = None,
                 reference_dir: str | Path | None = None,
                 names: Mapping[int, tuple[str, str]] | None = None,
                 goals: Iterable[int] = (), recipes_for: Any = None) -> None:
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

    # -- the files ----------------------------------------------------------

    @property
    def last_seen_path(self) -> Path:
        return self.state_dir / DIRNAME / LAST_SEEN

    def last_seen(self) -> tuple[dict[int, int], str]:
        path = self.last_seen_path
        if not path.is_file():
            return {}, ""
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}, ""
        counts: dict[int, int] = {}
        for key, value in (raw.get("counts") or {}).items():
            try:
                counts[int(key)] = int(value)
            except (TypeError, ValueError):
                continue
        return counts, str(raw.get("at") or "")

    def remember(self, counts: Mapping[int, int], at: str) -> Path:
        path = self.last_seen_path
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"what": "What your account held when the recorder last looked. Compared with the next "
                           "look to notice a legendary arriving while its inputs leave.",
                   "at": at, "counts": {str(k): v for k, v in sorted(counts.items())}}
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload) + "\n", encoding="utf-8")
        replace_patiently(tmp, path)
        return path

    # -- one look -----------------------------------------------------------

    def look(self, counts: Mapping[int, int], *, now: _dt.datetime | None = None,
             questions: Questions | None = None) -> Question | None:
        """Compare this read with the last, and ask if something was forged.

        The new counts are remembered whatever the answer, so a question is only
        ever asked about one interval - the one it was seen in.
        """
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        before, before_at = self.last_seen()
        self.remember(counts, now.isoformat())
        if not before:
            return None                      # the first look has nothing to compare with
        appeared = [i for i, n in counts.items() if n > 0 and before.get(i, 0) == 0]
        if not appeared:
            return None
        worth_asking = [i for i in appeared if self._worth_asking(i)]
        if not worth_asking:
            return None
        gone = [Left(i, self._name(i), before[i] - counts.get(i, 0))
                for i in before if before[i] > counts.get(i, 0)]
        if not gone:
            return None                      # it arrived with nothing leaving: not a forge
        since = _parse(before_at) or (now - _dt.timedelta(minutes=10))
        made = worth_asking[0]
        if self.archive_root is not None and bought_on_the_trading_post(self.archive_root, made, since):
            return None                      # his own trades already say where it came from
        named, from_recipe = self._name_what_left(made, gone)
        question = Question(id=now.isoformat(), item_id=made, item=self._name(made),
                            seen_at=now.isoformat(), left=named, from_recipe=from_recipe)
        (questions or Questions.load(self.state_dir)).add(question)
        return question

    def _name_what_left(self, made: int, gone: list[Left]) -> tuple[list[Left], bool]:
        """What the question names: the recipe's own inputs where one is on
        record, and everything that left where none is.

        "On record" is his own recorded recipes *and* the ones the data already
        knows - the Mystic Crafting addon's forge recipes.  It used to be his
        alone, which is why a Gift of Janthir Wanderlust made from four gifts
        was announced as eighteen kinds of thing: he had crafted other gifts and
        opened bags in the same ten minutes, and the addon's recipe for it was
        never consulted.

        A recipe only explains the arrival if **all** of its inputs left: three
        of four is a different thing happening.
        """
        by_id = {l.item_id: l for l in gone}
        for recipe in (self.recipes_for(made) if self.recipes_for is not None else ()):
            inputs = list(_inputs_of(recipe))
            if not inputs:
                continue
            if not all(int(i.item_id) in by_id for i in inputs):
                continue
            # In the recipe's own order, because that is the order he knows it in.
            return [by_id[int(i.item_id)] for i in inputs], True
        return sorted(gone, key=lambda l: (-l.quantity, l.name)), False

    def name_again(self, question: "Question") -> bool:
        """Re-read a question that is still waiting, with the rule as it is now.

        A question asked before the addon's recipes counted named everything
        that left; the rule changed under it, and it should not have to be
        answered on the old one.  True when the naming changed.
        """
        if question.answered or question.from_recipe:
            return False
        named, from_recipe = self._name_what_left(question.item_id, list(question.left))
        if not from_recipe or [l.item_id for l in named] == [l.item_id for l in question.left]:
            return False
        question.left = named
        question.from_recipe = True
        return True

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
    "_inputs_of","ForgeWatch", "Question", "Questions", "Left", "counts_from", "armory_counts",
           "bought_on_the_trading_post", "name_list", "LEAD", "ASKS", "SUB", "YES", "NO",
           "LAST_SEEN", "QUESTIONS", "FOLD_AT"]
