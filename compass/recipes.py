"""Recipes the owner told Compass himself, and the forges Compass saw him do.

Three things can know how something is made: the wiki, the addon database, and
the owner.  The first two are pulled and refreshed; this is the third, and it is
the only one that can answer on the day a patch adds a legendary that nobody has
written up yet.

It is his own file, under state, one line per thing said, appended and never
rewritten:

* a refresh never touches it, and the wiki can never overwrite it;
* if the wiki or the addon later carry a recipe for the same thing that differs,
  the plan says so and his stays until he says which is right;
* his answer to that - keep mine, or use theirs - is another line, so the file
  reads as what he said and when, rather than as a thing that changed behind him.

Every item in it was picked from the item list, never typed: an item that is not
in the list cannot be saved, so every line here names items the game has.

Two kinds of line say how the recipe came to be known:

``you told me``
    He typed it in, on the Item screen, because the data did not have it.
``seen on your account, you confirmed``
    Compass saw a legendary arrive while its inputs left, asked him, and he said
    yes.  The words say both halves: Compass saw it, he confirmed it.
``seen on your account, matched the known recipe``
    Compass saw the same thing, and a recipe already on record - his own, the
    addon's, the API's or the wiki's - explains it exactly.  There is nothing to
    ask him: the line records that it happened and when (block 4, section 1.3).

Every line carries an id, when it changed and the machine that changed it, like
the records in block 3's seven files.  The file is appended to and never
rewritten, and the two PCs merge it by taking the lines they have not got.
"""

from __future__ import annotations

import datetime as _dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from gw2api.storage import replace_patiently

from .graph.curated import ForgeIngredient, ForgeRecipe

DIRNAME = "recipes"
FILENAME = "you-told-me.jsonl"

#: How a recipe here came to be known.  The words are the owner's board's words,
#: and they reach the screen unchanged.
YOU_TOLD_ME = "you told me"
SEEN_AND_CONFIRMED = "seen on your account, you confirmed"
#: A forge the data already explained: written down, never asked about.
MATCHED_THE_RECIPE = "seen on your account, matched the known recipe"

#: Where a recipe happens, when it happens at the forge.  Anything else is a
#: crafting discipline or a vendor's name, and both are only ever picked from a
#: list the code builds from the data.
MYSTIC_FORGE = "Mystic Forge"

#: The disciplines a recipe can belong to, as the game names them.
DISCIPLINES: tuple[str, ...] = ("Armorsmith", "Artificer", "Chef", "Huntsman", "Jeweler",
                                "Leatherworker", "Scribe", "Tailor", "Weaponsmith")

#: What the first line of the file says, for whoever opens it in a text editor.
WHAT = ("Recipes you told Compass yourself, and forges Compass saw on your account and you "
        "confirmed. One line each, appended, never rewritten. Nothing here is ever changed by a "
        "refresh: if the wiki or the addon later list a different recipe for the same thing, "
        "Compass says so on the plan and yours stays until you choose.")


def day_and_month(stamp: Any) -> str:
    """13 September - a date as a person says it out loud."""
    at = _parse(stamp)
    return f"{at.astimezone().day} {at.astimezone():%B}" if at else "an unknown day"


def clock(stamp: Any) -> str:
    """14:20."""
    at = _parse(stamp)
    return at.astimezone().strftime("%H:%M") if at else "?"


def _parse(stamp: Any) -> _dt.datetime | None:
    text = str(stamp or "").strip()
    if not text:
        return None
    try:
        parsed = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)


@dataclass(frozen=True)
class Input:
    """One thing a recipe eats: an item, or a currency out of his wallet."""

    item_id: int
    name: str
    quantity: int
    #: Set instead of ``item_id`` when the thing that goes in is a wallet
    #: currency - 35,000 Karma, 250 Spirit Shards.  ArenaNet's own recipes have
    #: taken currencies all along; his can too (block 11, section 10).  It is a
    #: field of a line in a file Compass already keeps: no new record kind.
    currency_id: int = 0

    @property
    def is_currency(self) -> bool:
        return bool(self.currency_id)

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {"item_id": self.item_id, "name": self.name, "quantity": self.quantity}
        if self.currency_id:
            row["currency_id"] = int(self.currency_id)
        return row


@dataclass(frozen=True)
class YourRecipe:
    """One recipe the owner stands behind."""

    output_item_id: int
    output: str
    output_count: int
    inputs: tuple[Input, ...]
    where: str
    source: str = YOU_TOLD_ME
    recorded_at: str = ""
    #: When the forge itself was seen, for the kind Compass saw on the account.
    seen_at: str = ""

    @property
    def told_words(self) -> str:
        """The chip beside the line, in the board's words.

        A recipe he typed says when he said it.  A forge Compass saw says when it
        happened and that he confirmed it - the time matters there, because it is
        the thing he is being asked to remember.
        """
        if self.source in (SEEN_AND_CONFIRMED, MATCHED_THE_RECIPE):
            said = ("you confirmed" if self.source == SEEN_AND_CONFIRMED
                    else "matched the known recipe")
            return f"forged on {day_and_month(self.seen_at or self.recorded_at)} at " \
                   f"{clock(self.seen_at or self.recorded_at)}, {said}"
        return f"{YOU_TOLD_ME} · {day_and_month(self.recorded_at)}"

    @property
    def at_the_forge(self) -> bool:
        return self.where.strip().lower() == MYSTIC_FORGE.lower()

    @property
    def is_a_discipline(self) -> bool:
        return self.where.strip().title() in DISCIPLINES

    @property
    def step_kind(self) -> str:
        """Which kind of road this is, in the cost model's own words."""
        if self.at_the_forge:
            return "forge"
        return "craft" if self.is_a_discipline else "vendor_buy"

    @property
    def ingredients_said(self) -> str:
        """``10 Pile of Crystalline Dust, 1 Gift of Battle`` - for the compare view."""
        return ", ".join(f"{i.quantity:,} {i.name}" for i in self.inputs)

    def same_as(self, others: Iterable[tuple[str, int]]) -> bool:
        """Whether somebody else's ingredient list is the same as this one.

        Compared by name and quantity, because a name is the only thing the wiki
        and this file both hold: the wiki's facts carry no item ids at all.
        """
        mine = sorted((i.name.strip().lower(), int(i.quantity)) for i in self.inputs)
        theirs = sorted((str(n).strip().lower(), int(q)) for n, q in others)
        return mine == theirs

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "recipe", "output_item_id": self.output_item_id, "output": self.output,
                "output_count": self.output_count, "inputs": [i.to_dict() for i in self.inputs],
                "where": self.where, "source": self.source, "recorded_at": self.recorded_at,
                "seen_at": self.seen_at}

    def as_forge(self) -> ForgeRecipe:
        """This recipe as the cost model's own recipe shape.

        The cost model already knows how to walk a forge recipe - price every
        ingredient, set what he holds against it, follow each one down - so a
        recipe of his rides the same road rather than a parallel one of its own.
        The provenance travels with it, because the line has to say whose recipe
        it is.
        """
        return ForgeRecipe(
            id=0, name=f"{self.output} ({self.source})", output_item_id=self.output_item_id,
            output_count=max(1, int(self.output_count)), random=False,
            ingredients=tuple(ForgeIngredient(i.item_id, i.quantity, i.name, i.currency_id)
                              for i in self.inputs),
            told_by=self.told_words, where_words=self.where, step_kind=self.step_kind,
        )


@dataclass(frozen=True)
class Decision:
    """What he said when somebody else's recipe disagreed with his."""

    output_item_id: int
    kept: bool            # True: keep mine.  False: use theirs, mine is withdrawn.
    at: str
    against: str = ""     # "the wiki" | "the addon database"


class RecipeBook:
    """Every recipe he stands behind, and what he decided about disagreements."""

    def __init__(self, recipes: Iterable[YourRecipe] = (), decisions: Iterable[Decision] = (),
                 path: Path | None = None) -> None:
        self.recipes: list[YourRecipe] = list(recipes)
        self.decisions: list[Decision] = list(decisions)
        self.path = path

    def __len__(self) -> int:
        return len(self.live)

    @property
    def loaded(self) -> bool:
        return bool(self.recipes)

    # -- the file -----------------------------------------------------------

    @classmethod
    def file(cls, state_dir: str | Path) -> Path:
        return Path(state_dir) / DIRNAME / FILENAME

    @classmethod
    def load(cls, state_dir: str | Path) -> "RecipeBook":
        path = cls.file(state_dir)
        if not path.is_file():
            return cls(path=path)
        recipes: list[YourRecipe] = []
        decisions: list[Decision] = []
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return cls(path=path)
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue                      # a line nobody can read is not a recipe
            if not isinstance(row, Mapping):
                continue
            kind = str(row.get("kind") or "")
            if kind == "recipe":
                made = _recipe_from(row)
                if made is not None:
                    recipes.append(made)
            elif kind in ("kept", "withdrawn"):
                try:
                    decisions.append(Decision(int(row["output_item_id"]), kind == "kept",
                                              str(row.get("at") or ""), str(row.get("against") or "")))
                except (KeyError, TypeError, ValueError):
                    continue
        return cls(recipes, decisions, path=path)

    def _append(self, row: Mapping[str, Any]) -> Path:
        """One more line, with its id and its stamp, written down for the other PC too.

        Block 4, section 1.1: this file is a record file like block 3's seven.  The
        line goes through the record machinery, which gives it an id, the time and
        the machine, and - on a viewer - writes it in the journal the recording PC
        merges from.  The file itself is still only ever appended to.
        """
        from . import records

        path = self.path
        if path is None:
            raise ValueError("this recipe book was not loaded from a file, so nothing can be added to it")
        records.append_records(path, [dict(row)], kind="recipes", heading=WHAT)
        return path

    # -- what is in it ------------------------------------------------------

    @property
    def live(self) -> list[YourRecipe]:
        """The recipes still in use: everything he has not withdrawn."""
        withdrawn = {d.output_item_id for d in self.decisions if not d.kept}
        return [r for r in self.recipes if r.output_item_id not in withdrawn]

    def for_output(self, item_id: int) -> tuple[YourRecipe, ...]:
        """His recipes for making this, newest last."""
        return tuple(r for r in self.live if r.output_item_id == int(item_id))

    def forge_recipes(self, item_id: int) -> tuple[ForgeRecipe, ...]:
        """The same, in the shape the cost model walks."""
        return tuple(r.as_forge() for r in self.for_output(item_id))

    def told_by(self, item_id: int) -> str:
        """The chip for this item's line, or nothing when none of it is his."""
        found = self.for_output(item_id)
        return found[-1].told_words if found else ""

    def decided(self, item_id: int) -> Decision | None:
        """What he last said about a disagreement over this item."""
        found = [d for d in self.decisions if d.output_item_id == int(item_id)]
        return found[-1] if found else None

    # -- adding to it -------------------------------------------------------

    def add(self, *, output_item_id: int, output: str, inputs: Sequence[Input], where: str,
            output_count: int = 1, source: str = YOU_TOLD_ME, seen_at: str = "",
            now: _dt.datetime | None = None) -> YourRecipe:
        """Write one recipe down.  Nothing is replaced; the newest is the one used."""
        if not inputs:
            raise ValueError("a recipe with nothing going into it is not a recipe")
        if source != MATCHED_THE_RECIPE:
            # A forge Compass matched is an event with its own time: two of them are
            # two lines.  Everything else: a double-click is not a second recipe.
            same = self._same_already(output_item_id, inputs, where, source)
            if same is not None:
                return same
        recipe = YourRecipe(
            output_item_id=int(output_item_id), output=str(output), output_count=max(1, int(output_count)),
            inputs=tuple(inputs), where=str(where), source=source,
            recorded_at=(now or _dt.datetime.now(tz=_dt.timezone.utc)).isoformat(), seen_at=seen_at)
        self._append(recipe.to_dict())
        self.recipes.append(recipe)
        return recipe

    def _same_already(self, output_item_id: int, inputs: Sequence[Input], where: str,
                      source: str) -> YourRecipe | None:
        """The same recipe, said the same way, already in the book."""
        wanted = sorted((int(i.item_id), int(i.currency_id), int(i.quantity)) for i in inputs)
        for recipe in self.for_output(output_item_id):
            if (recipe.where.strip().lower() == str(where).strip().lower() and recipe.source == source
                    and sorted((i.item_id, i.currency_id, i.quantity)
                               for i in recipe.inputs) == wanted):
                return recipe
        return None

    def decide(self, output_item_id: int, *, keep_mine: bool, against: str = "",
               now: _dt.datetime | None = None) -> Decision:
        """Keep his recipe, or stand it down in favour of theirs.  His call, written down."""
        decision = Decision(int(output_item_id), bool(keep_mine),
                            (now or _dt.datetime.now(tz=_dt.timezone.utc)).isoformat(), against)
        self._append({"kind": "kept" if keep_mine else "withdrawn",
                      "output_item_id": decision.output_item_id, "at": decision.at,
                      "against": against,
                      "why": ("you said yours is right" if keep_mine
                              else f"you chose {against or 'the other'} recipe")})
        self.decisions.append(decision)
        return decision


def matched_forges(state_dir: str | Path, *, since: str = "") -> list[YourRecipe]:
    """Every forge a recipe on record explained, oldest first, newest last.

    ``since`` is a time: only the ones seen after it.  This is what the Command
    Center's quiet line counts and what a plan line reads to know a step was done
    at the forge while nobody was looking.
    """
    book = RecipeBook.load(state_dir)
    after = _parse(since)
    found = []
    for recipe in book.recipes:
        if recipe.source != MATCHED_THE_RECIPE:
            continue
        when = _parse(recipe.seen_at or recipe.recorded_at)
        if after is not None and (when is None or when <= after):
            continue
        found.append(recipe)
    return sorted(found, key=lambda r: str(r.seen_at or r.recorded_at))


def forged_words(recipe: YourRecipe) -> str:
    """"Gift of Darkness forged at 18:26, matched the known recipe" - the owner's words."""
    return f"{recipe.output} forged at {clock(recipe.seen_at or recipe.recorded_at)}, " \
           f"matched the known recipe"


def forged_at(state_dir: str | Path) -> dict[str, str]:
    """Thing made -> when it was last forged with a recipe on record.

    A plan line for a step of that name reads done from this: the forge happened,
    the data explained it, and nobody had to be asked or to tick anything.
    """
    when: dict[str, str] = {}
    for recipe in matched_forges(state_dir):
        name = str(recipe.output or "").strip()
        if name:
            when[name] = str(recipe.seen_at or recipe.recorded_at)
    return when


#: Where the disagreements are kept: not in his own file, because this is not
#: something he said - it is something the data did, and it is rewritten every
#: time the wiki or the addon is adopted.
DISAGREEMENTS = "disagreements.json"

#: What the line says when somebody else now lists a different recipe.  The
#: board's words, and they reach the screen unchanged.
DISAGREES = "{source} now lists a different recipe for this; yours stays until you say which is right"

THE_WIKI = "the wiki"
THE_ADDON = "the addon database"


@dataclass(frozen=True)
class Disagreement:
    """Somebody else's recipe for a thing he has already told Compass about."""

    output_item_id: int
    output: str
    source: str           # "the wiki" | "the addon database"
    theirs: str           # "27 Refined Homestead Fiber, 20 Jade Shard"
    mine: str
    seen_at: str

    @property
    def words(self) -> str:
        return DISAGREES.format(source=self.source)

    def to_dict(self) -> dict[str, Any]:
        return {"output_item_id": self.output_item_id, "output": self.output, "source": self.source,
                "theirs": self.theirs, "mine": self.mine, "seen_at": self.seen_at}


class Disagreements:
    """Where the wiki or the addon now say something different from him.

    Worked out when one of them is adopted - the refresh job already asks its
    golden questions at that moment, and this is the same kind of question - and
    read by every screen afterwards.  Nothing here decides anything: his recipe
    goes on being used until he says which is right.
    """

    def __init__(self, found: Iterable[Disagreement] = (), path: Path | None = None) -> None:
        self.found: dict[int, Disagreement] = {d.output_item_id: d for d in found}
        self.path = path

    @classmethod
    def file(cls, state_dir: str | Path) -> Path:
        return Path(state_dir) / DIRNAME / DISAGREEMENTS

    @classmethod
    def load(cls, state_dir: str | Path) -> "Disagreements":
        path = cls.file(state_dir)
        if not path.is_file():
            return cls(path=path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls(path=path)
        found = []
        for row in raw.get("disagreements") or ():
            if not isinstance(row, Mapping):
                continue
            try:
                found.append(Disagreement(int(row["output_item_id"]), str(row.get("output") or ""),
                                          str(row.get("source") or THE_WIKI), str(row.get("theirs") or ""),
                                          str(row.get("mine") or ""), str(row.get("seen_at") or "")))
            except (KeyError, TypeError, ValueError):
                continue
        return cls(found, path=path)

    def for_item(self, item_id: int) -> Disagreement | None:
        return self.found.get(int(item_id))

    def save(self) -> Path | None:
        if self.path is None:
            return None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"what": "Where the wiki or the addon database now list a different recipe from yours. "
                           "Yours is still the one Compass plans with until you choose.",
                   "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
                   "disagreements": [d.to_dict() for d in self.found.values()]}
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        replace_patiently(tmp, self.path)
        return self.path


def _said(pairs: Iterable[tuple[str, int]]) -> str:
    return ", ".join(f"{int(q):,} {n}" for n, q in pairs)


def wiki_lists(requirements: Any, page: str) -> list[list[tuple[str, int]]]:
    """Every ingredient list the wiki holds for one page, names and quantities.

    The wiki's facts carry no item ids at all - a recipe is a sub-object with
    ingredient names and quantities beside each other - so this is the shape both
    sides can be compared in.
    """
    lists: list[list[tuple[str, int]]] = []
    if requirements is None or not page:
        return lists
    try:
        facts = requirements.for_page(page, group="recipe")
    except Exception:  # noqa: BLE001 - a screen is never worth a crash
        return lists
    for fact in facts:
        extra = getattr(fact, "extra", None) or {}
        names = [str(n) for n in (extra.get("Has ingredient name") or ())]
        amounts = [str(q) for q in (extra.get("Has ingredient quantity") or ())]
        pairs: list[tuple[str, int]] = []
        for name, amount in zip(names, amounts):
            try:
                pairs.append((name, int(float(amount.split(";")[0].strip()))))
            except (TypeError, ValueError):
                continue
        if pairs:
            lists.append(pairs)
    return lists


def compare_with_others(book: RecipeBook, *, curated: Any = None, requirements: Any = None,
                        now: _dt.datetime | None = None) -> list[Disagreement]:
    """His recipes against the wiki's and the addon's, for the same thing.

    Only a real difference is reported: the same ingredients in another order, or
    the same list from both of them, is agreement.  A recipe nobody else carries
    is the ordinary case - that is why he typed it in - and says nothing.
    """
    stamp = (now or _dt.datetime.now(tz=_dt.timezone.utc)).isoformat()
    found: list[Disagreement] = []
    for recipe in book.live:
        theirs: list[tuple[str, list[tuple[str, int]]]] = []
        if curated is not None:
            try:
                for other in curated.forge_recipes(recipe.output_item_id):
                    theirs.append((THE_ADDON, [(i.name, i.quantity) for i in other.ingredients]))
            except Exception:  # noqa: BLE001
                pass
        for pairs in wiki_lists(requirements, recipe.output):
            theirs.append((THE_WIKI, pairs))
        if not theirs:
            continue
        if any(recipe.same_as(pairs) for _, pairs in theirs):
            continue                          # somebody else says exactly what he said
        source, pairs = theirs[0]
        found.append(Disagreement(recipe.output_item_id, recipe.output, source, _said(pairs),
                                  recipe.ingredients_said, stamp))
    return found


def _recipe_from(row: Mapping[str, Any]) -> YourRecipe | None:
    try:
        inputs = tuple(Input(int(i.get("item_id") or 0), str(i.get("name") or ""), int(i["quantity"]),
                             int(i.get("currency_id") or 0))
                       for i in row.get("inputs") or () if isinstance(i, Mapping))
        if not inputs:
            return None
        return YourRecipe(
            output_item_id=int(row["output_item_id"]), output=str(row.get("output") or ""),
            output_count=max(1, int(row.get("output_count") or 1)), inputs=inputs,
            where=str(row.get("where") or MYSTIC_FORGE), source=str(row.get("source") or YOU_TOLD_ME),
            recorded_at=str(row.get("recorded_at") or ""), seen_at=str(row.get("seen_at") or ""))
    except (KeyError, TypeError, ValueError):
        return None


__all__ = ["RecipeBook", "YourRecipe", "Input", "Decision", "Disagreement", "Disagreements",
           "DIRNAME", "FILENAME", "DISAGREEMENTS", "WHAT", "DISAGREES", "THE_WIKI", "THE_ADDON",
           "YOU_TOLD_ME", "SEEN_AND_CONFIRMED", "MATCHED_THE_RECIPE", "MYSTIC_FORGE", "DISCIPLINES",
           "matched_forges", "forged_words", "forged_at",
           "compare_with_others", "wiki_lists", "day_and_month", "clock"]
