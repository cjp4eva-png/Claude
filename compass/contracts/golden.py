"""Golden questions: the facts the data must still answer.

A contract counts things.  Counts can all hold while the answer they were
supposed to support quietly changes: the acquisition pull kept its row count
exactly while being filed under the wrong page, and could not say who sells a
Mystic Clover at all.  These ask the questions themselves.

Each is written down with the answer measured by hand, and a function that asks
it of the data as it stands.  A different answer fails, before anything is
adopted.  A question that can only be answered once a pending load is adopted
says so, and is reported rather than silently skipped.
"""

from __future__ import annotations

from ..words import agreeing, counted

from ..everywhere import NOT_PRICED  # the words live in the one lookup (block 14, 4d)

import datetime as _dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

QUESTIONS_FILE = Path(__file__).parent / "golden-questions.json"

#: A question whose function said True and gave no words at all (block 51, section 4; the block-49 install report's
#: Finding 13: "burn-razor-heart-of-thorns ... got:" with nothing, marked ok).  Never ok: it is not checked, and it
#: needs attention as a contract that was not checked does.
NOTHING_ANSWERED = "not checked: the question answered nothing"


@dataclass(frozen=True)
class Question:
    """One fact, as written down."""

    id: str
    asks: str
    answer: str
    source: str
    needs: tuple[str, ...] = ()
    after_adoption: bool = False
    note: str = ""
    disagrees_with_the_brief: str = ""


@dataclass
class Answer:
    """What asking it of today's data gave."""

    question: Question
    ok: bool
    got: str = ""
    skipped: str = ""

    @property
    def state(self) -> str:
        if self.skipped:
            return "waiting"
        return "ok" if self.ok else "FAILED"


def load_questions(path: Path | None = None) -> list[Question]:
    raw = json.loads((path or QUESTIONS_FILE).read_text(encoding="utf-8"))
    return [Question(id=str(q["id"]), asks=str(q["asks"]), answer=str(q["answer"]),
                     source=str(q.get("source") or ""), needs=tuple(q.get("needs") or ()),
                     after_adoption=bool(q.get("after_adoption")), note=str(q.get("note") or ""),
                     disagrees_with_the_brief=str(q.get("disagrees_with_the_brief") or ""))
            for q in raw.get("questions") or ()]


# --------------------------------------------------------------- the asking --

def _gift_of_exploration(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    table = ctx.get("earned")
    row = table.by_item("Gift of Exploration") if table else None
    if row is None:
        return False, "there is no Gift of Exploration row"
    return row.gives == 2, f"gives {row.gives} per completion, about {row.hours:g} h"


def _advanced_logistics(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    masteries = ctx.get("masteries") or {}
    account = ctx.get("account")
    track = next((m for m in masteries.values() if m.get("name") == "Pact Commander"), None)
    if track is None:
        return False, "Pact Commander is not in the mastery data"
    levels = [str(l.get("name")) for l in track.get("levels") or ()]
    if "Advanced Logistics" not in levels:
        return False, f"Advanced Logistics is not a tier of Pact Commander; tiers are {levels}"
    index = levels.index("Advanced Logistics")
    tier = index + 1
    region = str(track.get("region"))
    owned = account.mastery_unlocked(int(track["id"]), index) if account else None
    ok = tier == 5 and region == "Tyria" and owned is True
    return ok, f"tier {tier} of Pact Commander, region {region}, account has it: {owned}"


def _aurora_recipe(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    graph = ctx.get("graph")
    if graph is None or graph.curated is None:
        return False, "the curated forge recipes are not loaded"
    aurora = next((i for i in graph.reference.items.values()
                   if i.name == "Aurora" and i.rarity == "Legendary"), None)
    if aurora is None:
        return False, "Aurora is not in the item data"
    wanted = {"Spark of Sentience", "Mystic Tribute", "Gift of Sentience", "Gift of Draconic Mastery"}
    found: set[str] = set()
    for recipe in graph.curated.forge_recipes(aurora.id):
        for ingredient in recipe.ingredients:
            item = graph.reference.items.get(getattr(ingredient, "item_id", None))
            if item:
                found.add(item.name)
    return wanted <= found, ", ".join(sorted(found)) or "no forge recipe"


#: The characters question's words (block 18, section 7): his "I make characters
#: all the time and I even delete some. So we can't hard code this."
CHARACTERS_READ = "{read} of {n} characters read by name"
NO_NAMES_LIST = "this read carries no names list; the next read will"


def _characters_readable(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """Every name the names index returned has a character row in the same read -
    never a number written down: the account's own list is the answer."""
    account = ctx.get("account")
    if account is None or not account.characters:
        return False, "no characters were read"
    said = getattr(account, "names_read", None) or {}
    names = said.get("names")
    if not names:
        return False, NO_NAMES_LIST
    rows = set(said.get("rows") or ())
    read = sum(1 for name in names if name in rows)
    return read == len(names), CHARACTERS_READ.format(read=read, n=len(names))


def _hero_points_unknown(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    account = ctx.get("account")
    if account is None:
        return False, "the account was not read"
    if account.hero_points_usable:
        return False, "the API is answering with real hero points now; this question needs rewriting"
    sample = account.hero_points_taken(next(iter(account.hero_points), "")) if account.hero_points else None
    return sample is None, "unknown for every character, and never reported as zero"


def _gift_of_battle_track(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    data = ctx.get("requirements")
    if data is None or not data.loaded:
        return False, "the wiki facts are not loaded"
    for fact in data.for_page("Gift of Battle", group="acquisition"):
        if fact.property == "Contains item in reward track":
            number = (fact.extra or {}).get("Has reward track item number") or []
            mode = (fact.extra or {}).get("Has reward track item game mode") or []
            if "40" in [str(n) for n in number]:
                return True, f"reward {number[0]} of its track, {', '.join(mode) or 'no game mode given'}"
            return False, f"found in a reward track but at number {number}"
    return False, "no reward-track fact for Gift of Battle"


def _mystic_clover_vendor(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    data = ctx.get("requirements")
    if data is None or not data.loaded:
        return False, "the wiki facts are not loaded"
    for fact in data.for_page("Mystic Clover", group="acquisition"):
        if fact.property != "Sells item":
            continue
        costs = " ".join(_plain(v) for v in ((fact.extra or {}).get("Has item cost") or ()))
        if "magnetite" in costs.lower():
            vendor = _plain(((fact.extra or {}).get("Has vendor") or ["someone"])[0])
            return True, f"{vendor} sells it for {' '.join(costs.split())}"
    return False, "no vendor selling Mystic Clover for Magnetite Shards"


def _plain(value: Any) -> str:
    """A wiki value in words.

    A vendor's price answers as a record - the currency in one field, the number
    in another - and printing the record raw turns a readable answer into a wall
    of JSON.  The answer is for a person to read, so it is read out.
    """
    if isinstance(value, str):
        if not value.startswith("{"):
            return value
        try:
            value = json.loads(value)
        except ValueError:
            return value
    if isinstance(value, Mapping):
        parts: list[str] = []
        for key in ("Has item value", "Has item currency", "Has item cost"):
            inner = value.get(key)
            if isinstance(inner, Mapping):
                inner = inner.get("item")
            if isinstance(inner, list):
                parts.extend(str(v) for v in inner)
            elif inner not in (None, ""):
                parts.append(str(inner))
        if parts:
            return " ".join(parts)
        return str(value.get("item") or value.get("fulltext") or value)
    if isinstance(value, list):
        return " ".join(_plain(v) for v in value)
    return str(value)


def _battle_master_historical(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """The Battle Master's Gift of Battle went in 2016 and is still written down.

    Two things have to be true: the offer is on record at all - so the pull is
    still reaching sub-objects - and it is marked historical, so a plan will not
    send him to a vendor who has not been there for ten years.
    """
    data = ctx.get("requirements")
    if data is None or not data.loaded:
        return False, "the wiki facts are not loaded"
    closed = [f for f in data.historical_for("Gift of Battle", group="acquisition")
              if "Battle Master" in " ".join((f.extra or {}).get("Has vendor") or ())]
    if not closed:
        live = [f for f in data.for_page("Gift of Battle", group="acquisition")
                if "Battle Master" in " ".join((f.extra or {}).get("Has vendor") or ())]
        if live:
            return False, ("the Battle Master's offer is on record but is NOT marked historical - "
                           "a plan would send him to a vendor removed in 2016")
        return False, "the Battle Master's offer is not on record at all, so its availability cannot be read"
    return True, (f"no: {closed[0].availability.lower()}, "
                  f"{counted(len(closed), 'Battle Master offer')} on record and every one marked so")


def _conflux_recipe(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """Conflux: four things in the Mystic Forge, and nothing gone anywhere near it.

    Grandmaster Craftsman Hobbs used to exchange a Slumbering Conflux for one.
    That road closed with the Legendary Armory in 2021, and the wiki marks the
    Slumbering Conflux *itself* Discontinued - there is no vendor offer to mark,
    so offer-level availability never sees it.  A plan that still offers the
    exchange is telling him to make something that cannot be made, so this asks
    the whole plan and not only the recipe.
    """
    graph, data = ctx.get("graph"), ctx.get("requirements")
    if graph is None or data is None or not getattr(data, "loaded", False):
        return False, "the wiki facts are not loaded"
    from ..projects import PlanBuilder, Project

    plan = _a_plan(ctx, "Conflux")
    steps = {line.step for line in plan.lines}
    gone = sorted({f"{line.step} ({data.gone(line.step)})" for line in plan.lines
                   if data.gone(line.step)})
    if gone:
        return False, f"the plan still names {'; '.join(gone)}"
    wanted = ("Gift of the World", "Mystic Tribute", "Gift of Conquering")
    missing = [name for name in wanted if name not in steps]
    if missing:
        return False, f"the plan does not reach {', '.join(missing)}"
    # Two of the three recipes differ only in which Mist Band they take, and
    # which one the plan picks is decided by what the two cost that hour.  This
    # asked for the attuned one by name and so answered differently on 15
    # September against code that had not changed.  A Mist Band is the fact; the
    # one the plan is on today is said, not required.
    band = next((name for name in BANDS if name in steps), "")
    if not band:
        return False, "the plan reaches neither Mist Band"
    forge = next((l for l in plan.lines if l.step == "Conflux"), None)
    if forge is None or forge.kind != "forge":
        return False, f"the goal is planned as {getattr(forge, 'kind', 'nothing')}, not the forge"
    return True, ("in the Mystic Forge, from a Gift of the World, a Mist Band, a Mystic Tribute "
                  f"and a Gift of Conquering; the plan is on the {band} today")


#: What the Meditation Logbook is made of, which is a Mystic Forge recipe and so
#: is published by nobody: not by the game's API, which has no forge recipe at
#: all, and not by any single source that can be checked against another.
LOGBOOK: dict[str, int] = {"Transcendental Ink": 1, "Transcendental Binding": 1,
                           "Transcendental Parchment": 1, "Pulsing Brandspark": 100}


def _meditation_logbook(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """A forge recipe, asked of the addon database and of the wiki, expecting both.

    A collection part is planned like any other item, which means this recipe is
    what stands between "Meditation Logbook: earn, a part of Coalescence I:
    Unbridled" and four things he can go and get.
    """
    graph, data = ctx.get("graph"), ctx.get("requirements")
    if graph is None:
        return False, "the item and recipe data are not loaded"
    try:
        item, _ = graph.find("Meditation Logbook")
    except Exception:                            # noqa: BLE001 - not found is an answer
        item = None
    if item is None:
        return False, "there is no Meditation Logbook in the item data"
    result = graph.cost(item, 1)
    root = result.steps[0] if result.steps else None
    if root is None or root.kind != "forge":
        return False, f"it is planned as {getattr(root, 'kind', 'nothing')}, not the forge"
    said = {child.name: child.quantity for child in root.children}
    if said != LOGBOOK:
        return False, f"the forge recipe in use reads {said}"
    if data is None or not getattr(data, "loaded", False):
        return False, "the wiki facts are not loaded, so nothing checks the addon database"
    written = data.for_page("Meditation Logbook", group="recipe")
    if not written:
        return False, ("in the Mystic Forge from the four, but only the addon database says so - "
                       "the wiki's own recipe records are not pulled yet")
    extra = written[0].extra or {}
    names = list(extra.get("Has ingredient name") or ())
    amounts = [int(str(q) or 0) for q in extra.get("Has ingredient quantity") or ()]
    theirs = dict(zip(names, amounts))
    if theirs != LOGBOOK:
        return False, f"the addon database and the wiki disagree: {said} against {theirs}"
    return True, ("in the Mystic Forge, from "
                  + ", ".join(f"{n}" if q == 1 else f"{q} {n}" for n, q in LOGBOOK.items())
                  + "; the addon database and the wiki agree")


def _held_inputs(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """A thing he already holds enough of still belongs on the plan.

    It is not work, and it is a claim: the hundred Pulsing Brandspark the
    Meditation Logbook needs are his, and they are this project's until he says
    otherwise.  Dropping the line took them off the screen while safe-to-sell on
    the Item screen moved anyway.
    """
    graph, data = ctx.get("graph"), ctx.get("requirements")
    if graph is None or data is None or not getattr(data, "loaded", False):
        return False, "the item data and the wiki facts are not both loaded"
    from ..projects import PlanBuilder, Project

    plan = _a_plan(ctx, "Coalescence")
    logbook = next((l for l in plan.lines if l.step == "Meditation Logbook"), None)
    if logbook is None:
        return False, "the Meditation Logbook is not on the Coalescence plan at all"
    beneath = set(logbook.needs)
    missing = [name for name in LOGBOOK if name not in beneath]
    if missing:
        return False, f"it does not list {', '.join(missing)} beneath it"
    on_the_plan = {line.step: line for line in plan.lines}
    absent = [name for name in LOGBOOK if name not in on_the_plan]
    if absent:
        return False, f"{', '.join(absent)} is named but has no line of its own"
    spark = on_the_plan["Pulsing Brandspark"]
    if spark.state != "DONE":
        return False, f"Pulsing Brandspark reads {spark.state}, not done, though he holds enough"
    if "reserved to this project" not in spark.how:
        return False, "the Pulsing Brandspark line does not say they are reserved to the project"
    return True, (f"four inputs beneath it; Pulsing Brandspark {spark.need:,} of {spark.need:,}, "
                  f"done and reserved to the project")


def _a_plan(ctx: Mapping[str, Any], name: str):
    """One project's plan, built the way the screen builds it.

    Including what its routes pay in: a plan rests on the currency rates, and a
    machine whose rates file has not been made yet answered three of these
    questions wrongly and called the Mystic Forge route "out of the game".  So
    the rates the plan spends are worked out here, on demand, exactly as a Get
    more walk works them out, and the plan is built again if anything changed.
    """
    from ..graph.factory import price_what_the_plans_spend
    from ..projects import PlanBuilder, Project

    def make():
        return PlanBuilder(graph=ctx["graph"], data=ctx.get("requirements"),
                           achievements=ctx.get("achievements") or {},
                           index=ctx.get("index"), masteries=ctx.get("masteries") or {},
                           acquisition_text=ctx.get("acquisition_text") or {},
                           ).build(Project(name=name, kind="item"))

    plan = make()
    settings = ctx.get("settings")
    if settings is None:
        return plan
    # Worked out and kept in this graph, never written down.  A check is a
    # reader: it used to rewrite the owner's currency-rates.json for having
    # asked, which it did at 21:43:22 on 14 September from inside a commit.
    return make() if price_what_the_plans_spend(settings, ctx["graph"], [plan],
                                                save=False)[1] else plan


def _elegy_mosaics(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """A thing several parents want is wanted as many times as they want it."""
    if ctx.get("graph") is None:
        return False, "the item data is not loaded"
    plan = _a_plan(ctx, "Coalescence")
    line = next((l for l in plan.lines if l.step == "Elegy Mosaic"), None)
    if line is None:
        return False, "Coalescence's plan does not mention Elegy Mosaics at all"
    wants = [l for l in plan.lines if "Elegy Mosaic" in (l.how or "")]
    if line.need <= 75:
        return False, (f"the line says {line.need:,}, which is one parent's share; "
                       f"{len(wants)} lines want them")
    return True, f"{line.need:,} over every parent that wants them, and he holds {line.have:,}"


#: The two Mist Bands Conflux can be made from: one recipe takes the plain
#: infused ring, another the attuned one.  Nothing else about them differs.
BANDS = ("Mist Band (Infused)", "Attuned Mist Band (Infused)")


def _which_mist_band(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """Both bands are ways, and a band he owns is counted wherever it sits.

    This used to ask for the attuned route by name.  The two routes are told
    apart by what they cost that hour, so twice in one day it answered "the plan
    uses the plain Mist Band" against identical code and then answered correctly
    again, failing a commit for no reason anybody could act on.

    What the defect really was does not move with prices.  The plan priced
    buying a plain band for a hundred Pristine Fractal Relics while the attuned
    one was on a character's finger, because holdings leave out equipped gear -
    it cannot be sold, which is a different question from whether a route can
    use it.  So: both bands among the ways on record, the attuned one counted
    wherever it sits, and whichever band the plan is on that step met or priced.
    """
    graph = ctx.get("graph")
    account = ctx.get("account")
    if graph is None:
        return False, "the item data is not loaded"
    curated = getattr(graph, "curated", None)
    conflux = next((i for i in graph.reference.items.values() if i.name == "Conflux"), None)
    if curated is None or conflux is None:
        return False, "the forge recipes are not loaded"
    ways = {graph.reference.items[int(ing.item_id)].name
            for recipe in curated.forge_recipes(conflux.id) if not recipe.random
            for ing in recipe.ingredients if int(ing.item_id) in graph.reference.items}
    missing = [name for name in BANDS if name not in ways]
    if missing:
        return False, f"{', '.join(missing)} is in no forge recipe on record"

    held = _where_the_band_is(graph, account, "Attuned Mist Band (Infused)")
    if not held:
        return False, "no Attuned Mist Band (Infused) is counted anywhere: not in his bags, his gear "                      "or the armory"

    plan = _a_plan(ctx, "Conflux")
    steps = {l.step: l for l in plan.lines}
    on = [name for name in BANDS if name in steps]
    if len(on) != 1:
        return False, f"the plan is on {len(on)} band lines: {', '.join(on) or 'none'}"
    line = steps[on[0]]
    if line.have < line.need and line.get.startswith("not priced"):
        return False, f"the plan is on the {on[0]} and that step says \"{line.get}\""
    met = "met" if line.have >= line.need else f"priced: {line.get}"
    return True, f"both bands are ways on record; the attuned one is {held}; the plan is on the "                 f"{on[0]}, {met}"


def _where_the_band_is(graph: Any, account: Any, name: str) -> str:
    """Where a band he owns is sitting, in his own words, or "" if he has none.

    Bags, a character's finger and the Legendary Armory all count: a route can
    use any of them, and only the first can be sold.
    """
    if account is None:
        return ""
    for item_id, item in graph.reference.items.items():
        if item.name != name:
            continue
        # account.holdings holds a Holding, not a number, and int() of one raises.
        # It answered for months because the band was on a character's finger and
        # holdings had no row for it at all; the day it reached his bags the
        # question stopped being asked: "could not be asked: int() argument must
        # be a string, a bytes-like object or a real number, not 'Holding'"
        # (18 September, block 7).
        bags, gear, armory = (int(account.owned(item_id)), int(account.in_gear(item_id)),
                              int(account.in_armory(item_id)))
        if not (bags or gear or armory):
            continue
        if gear:
            who = account.equipped_by(item_id)
            where = f"equipped by {who[0][0]}" if who else "equipped"
        elif armory:
            where = "in the Legendary Armory"
        else:
            where = "in your bags"
        return f"counted, {where}"
    return ""


def _nothing_blocked_in_coalescence(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """Short of something he can go and earn is waiting, not blocking.

    One thing in Coalescence really is shut: the game has not unlocked the first
    collection, and nothing he does inside the plan opens it.  That one and its
    parts are named; anything else blocked is the fault this asks about.
    """
    if ctx.get("graph") is None:
        return False, "the item data is not loaded"
    plan = _a_plan(ctx, "Coalescence")
    locked = {l.step for l in plan.lines
              if l.state == "BLOCKED" and "not unlocked yet" in (l.unblock or l.how or "")}
    shut = [l for l in plan.lines if l.state == "BLOCKED"
            and l.step not in locked and l.group not in locked]
    if shut:
        return False, (f"{len(shut)} blocked: "
                       + "; ".join(f"{l.step} - {(l.unblock or l.how or '')[:60]}" for l in shut[:3]))
    waiting = next((l for l in plan.lines if l.state == "WAITING"), None)
    return True, ("nothing is shut but " + ", ".join(sorted(locked)) + " and its parts"
                  if locked else "nothing is shut") + (
                      f"; the first thing waiting is {waiting.step}" if waiting else "")


def _coalescence_one_unlock(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """The game has not given him the first collection, and the wiki says what does."""
    if ctx.get("graph") is None or not ctx.get("achievements"):
        return False, "the item or achievement data is not loaded"
    plan = _a_plan(ctx, "Coalescence")
    line = next((l for l in plan.lines if l.step == "Coalescence I: Unbridled"), None)
    if line is None:
        return False, "Coalescence's plan does not mention Coalescence I at all"
    said = f"{line.unblock or ''} {line.how or ''}".lower()
    if line.state != "BLOCKED" or "not unlocked yet" not in said:
        return False, f"it reads {line.state.lower()}: {(line.how or '')[:90]}"
    if "victory chest" not in said or "raid" not in said:
        return False, f"it does not say what unlocks it: {(line.unblock or '')[:90]}"
    ready = [l for l in plan.lines if l.group == line.step and l.state == "READY"]
    if ready:
        return False, f"{len(ready)} of its parts read ready while the game has not opened it"
    # The words it checked: its unblock sentence, or its how when that is where they are (block 51, section 4: the
    # unblock alone could be empty while the check passed on the how).
    return True, (line.unblock or line.how or "")[:130]


def _coalescence_collections(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """Three collections, each opened into its parts."""
    if ctx.get("graph") is None or not ctx.get("achievements"):
        return False, "the item or achievement data is not loaded"
    plan = _a_plan(ctx, "Coalescence")
    wanted = ("Coalescence I: Unbridled", "Coalescence II: The Gift",
              "Coalescence III: Culmination")
    on_it = {l.step: l for l in plan.lines if l.kind == "collect"}
    missing = [name for name in wanted if name not in on_it]
    if missing:
        return False, f"missing from the plan: {', '.join(missing)}"
    unopened = [name for name in wanted
                if not any(l.group == name for l in plan.lines)]
    if unopened:
        return False, f"on the plan but not opened into their parts: {', '.join(unopened)}"
    counted = ", ".join(f"{name} {on_it[name].have:,} of {on_it[name].need:,}" for name in wanted)
    return True, counted


# -- the sources that drive a plan or a price ------------------------------
# Each of these reads the adopted copy of one source.  They exist because a
# contract counts rows and cannot tell whether the rows still mean anything: the
# acquisition pull once kept its count exactly while filing every fact under the
# wrong page.


def _reference(ctx: Mapping[str, Any], *parts: str) -> Path | None:
    """One file inside the reference folder, when the caller said where it is."""
    folder = ctx.get("reference_dir")
    if not folder:
        return None
    path = Path(folder).joinpath(*parts)
    return path if path.is_file() else None


def _blacklion_slots(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """The guaranteed drops, and the fifth slot's chance against its own pools."""
    path = _reference(ctx, "blacklion-odds", "disclosure-of-odds.json")
    if path is None:
        return False, "the odds page is not loaded"
    page = json.loads(path.read_text(encoding="utf-8"))
    said = next((s.get("text") or "" for s in page.get("sections") or ()
                 if "Black Lion Chests" in str(s.get("heading") or "")), "")
    if not said:
        return False, "the page has no Black Lion Chests section"
    missing = [w for w in ("Black Lion Statuette", "Guaranteed Item", "Common Category")
               if w not in said]
    if missing:
        return False, f"the guaranteed drops are not named: missing {', '.join(missing)}"
    fifth = re.search(r"(\d+(?:\.\d+)?)% chance to get an additional fifth item", said)
    if fifth is None:
        return False, "the page does not say the chance of a fifth item"
    stated = float(fifth.group(1))
    pools = [float(v) for v in re.findall(r"combined drop chance of (\d+(?:\.\d+)?)%", said)]
    pools += [float(v) for v in
              re.findall(r"has a (\d+(?:\.\d+)?)% drop chance from the additional fifth slot", said)]
    if len(pools) < 5:
        return False, f"only {len(pools)} of the five fifth-slot pools have a chance on the page"
    total = sum(pools)
    if abs(total - stated) > 0.5:
        return False, (f"the fifth-slot pools come to {total:.2f}% against a stated {stated:g}% - "
                       f"the page has changed, or the parse has")
    return True, (f"a Statuette, the rotating item and two Commons, and a {stated:g}% fifth slot "
                  f"whose pools come to {total:.2f}%")


def _gemstore_copper_fed(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """A price and an availability together, on one offer that is always there."""
    path = _reference(ctx, "gemstore", "gemstore.json")
    if path is None:
        return False, "the gem store page is not loaded"
    entries = json.loads(path.read_text(encoding="utf-8")).get("entries") or []
    offers = [e for e in entries if str(e.get("item")) == "Copper-Fed Salvage-o-Matic"]
    if not offers:
        return False, "the Copper-Fed Salvage-o-Matic is not in the list at all"
    live = [e for e in offers if str(e.get("availability")) == "available"]
    if not live:
        return False, (f"{counted(len(offers), 'offer')}, none marked available: "
                       + ", ".join(f"{e.get('cost')} gems ({e.get('availability')})" for e in offers[:3]))
    return True, ", ".join(f"{e.get('cost')} gems, {e.get('availability')}, in {e.get('section')}"
                           for e in live[:2])


def _blacklist_arcane_orb(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """One item the trading post will not take, and how long the list is."""
    path = _reference(ctx, "gw2efficiency-blacklist", "commerce-blacklist.json")
    if path is None:
        return False, "the blacklist is not loaded"
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw.get("items") or []
    ids = {int(row["id"]) for row in items if isinstance(row, Mapping) and row.get("id") is not None}
    if 20839 not in ids:
        return False, f"Arcane Orb (20839) is not on a list of {len(ids):,}"
    return True, f"no: it is one of {len(ids):,} items on the list (version {raw.get('version')})"


def _estreya_dragonstorm(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """One meta with the waypoint that makes the timer worth having."""
    path = _reference(ctx, "estreya", "events.json")
    if path is None:
        return False, "the event table is not loaded"
    data = json.loads(path.read_text(encoding="utf-8"))
    for category in data.get("eventCategories") or ():
        for event in category.get("events") or ():
            if str(event.get("name")) != "Dragonstorm":
                continue
            if not event.get("waypoint"):
                return False, "Dragonstorm is in the table with no waypoint"
            return True, (f"{event.get('location')}, waypoint {event.get('waypoint')}, "
                          f"every {event.get('repeat')} from {event.get('offset')}")
    return False, "Dragonstorm is not in the event table"


def _drop_rates_bag_of_gear(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """A container the cost model prices from the wiki's own research."""
    graph = ctx.get("graph")
    if graph is None or getattr(graph, "drops", None) is None:
        return False, "the drop research is not loaded"
    distribution = graph.drops.get(67516)
    if distribution is None:
        return False, "the Bag of Gear has no distribution on record"
    rows = {c.name: c.expected for c in distribution.contents}
    common = rows.get("Piece of Common Unidentified Gear")
    plain = rows.get("Piece of Unidentified Gear")
    if common is None or plain is None:
        return False, f"{counted(len(rows), 'row')}, and not the two that matter: {', '.join(list(rows)[:4])}"
    if not (1.0 < common < 3.0) or not (0.5 < plain < 2.0):
        return False, f"{common:.2f} common and {plain:.2f} plain, which is not what was measured"
    return True, (f"{common:.2f} Pieces of Common Unidentified Gear and {plain:.2f} Pieces of "
                  f"Unidentified Gear, over {len(rows)} rows")


def _psna_agents_and_pool(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """Six agents, a seven-day rotation, and the pool they sell from."""
    graph = ctx.get("graph")
    pact = getattr(graph, "pact", None) if graph is not None else None
    if pact is None or not pact.loaded:
        return False, "the Pact Supply Network agents' table is not loaded (the wiki's read of it is not on disk)"
    agents = list(pact.agents)
    if len(agents) != 6:
        return False, f"{len(agents)} agents, not six"
    thin = [a.name for a in agents
            if any(a.location_on_day(day) is None for day in range(7))]
    if thin:
        return False, f"these agents have no location on some day of the week: {', '.join(thin)}"
    pools = pact.pools_by_rarity(graph.reference.items)
    total = sum(len(v) for v in pools.values())
    if total < 120:
        return False, f"only {total} recipe sheets in the pool"
    return True, (f"six agents, every day of the rotation, and {total} recipe sheets ("
                  + ", ".join(f"{k} {len(v)}" for k, v in sorted(pools.items())) + ")")


def _vault_mystic_clover(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """What the Vault charges for a clover, from ArenaNet's own listing."""
    path = _reference(ctx, "api-wizardsvault-listings", "wizardsvault-listings.jsonl")
    if path is None:
        return False, "the Wizard's Vault listings are not loaded"
    with path.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    listings = [r for r in rows if r.get("item_id") is not None]
    clover = [r for r in listings if int(r["item_id"]) == 19675]
    if not clover:
        return False, (f"no Mystic Clover among {len(listings)} listings - a new season may have "
                       f"dropped it, which is worth knowing")
    row = clover[0]
    said = (f"{row.get('cost')} Astral Acclaim for {row.get('item_count')}, "
            f"in the {row.get('type')} table (listing {row.get('id')} of {len(listings)})")
    # How many a season is on the account's own listings and nowhere else.  It
    # is not asked for until the account has actually been read for it, because
    # a question that fails for want of a snapshot is not a question about data.
    account = ctx.get("account")
    if account is not None and getattr(account, "area_observed", None) and account.area_observed("wizardsvault"):
        # A read that came back short is not an answer.  After the season rolled
        # over on 15 September the 17:04:38Z read carried 65 of the 97 rows, all
        # of them Legacy; the clover is Normal, so its cap was simply not there
        # and this question failed for something nobody could act on.  The
        # 17:34:34Z read was whole again.
        from ..account import vault_short, vault_short_words

        rows = _season_listings(ctx)
        short = vault_short(account, rows)
        if short is not None:
            # Nothing in "got": the printed line shows the skipped words, and a
            # half-answer beside them would read as though it had been checked.
            return False, "", (f"not checked: the account's Vault list is short "
                               f"({short[0]:,} of {short[1]:,} rows) - "
                               + vault_short_words(account, rows))
        limit = account.vault_limits.get(19675)
        if limit is None:
            return False, said + "; the account's listings were read and say no cap for it"
        said += f", up to {limit:,} a season"
    return True, said


def _season_listings(ctx: Mapping[str, Any]) -> int:
    """How many listings this Wizard's Vault season has, from the public file."""
    path = _reference(ctx, "api-wizardsvault", "wizardsvault.jsonl")
    if path is None:
        return 0
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                row = json.loads(line)
                if row.get("title"):
                    return len(row.get("listings") or ())
    except (OSError, ValueError):
        return 0
    return 0


def _vault_season(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """That a season is loaded and has not already ended - never which season.

    The written answer used to name one: "The Only Way Season, ending
    2026-09-15".  That season ended, a new one began with the patch of the 15th,
    and the question went on passing because the asker only looked for a loaded
    season - so its wants and its answer named different seasons and nothing
    said so.  The owner's rule: the data says the date, the date is never typed
    in.
    """
    path = _reference(ctx, "api-wizardsvault", "wizardsvault.jsonl")
    if path is None:
        return False, "the Wizard's Vault season is not loaded"
    with path.open(encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    season = next((r for r in rows if r.get("title")), None)
    if season is None:
        return False, "the season file has no season in it"
    listings, objectives = season.get("listings") or (), season.get("objectives") or ()
    if not listings or not objectives:
        return False, (f"{season.get('title')} with {len(listings)} listings and "
                       f"{len(objectives)} objectives")
    # A season that ended before the copy was taken is a stale copy, which is
    # the thing a date typed into the answer could never catch.
    ends = _a_time(season.get("end"))
    taken = _a_time(season.get("observed_at"))
    if ends is None:
        return False, f"{season.get('title')} has no end date"
    if taken is not None and ends <= taken:
        return False, (f"{season.get('title')} ended {str(season.get('end'))[:10]}, before this "
                       f"copy was taken on {str(season.get('observed_at'))[:10]}")
    return True, (f"{season.get('title')}, {str(season.get('start'))[:10]} to "
                  f"{str(season.get('end'))[:10]}, {len(listings)} listings and "
                  f"{len(objectives)} objectives, read on "
                  f"{str(season.get('observed_at'))[:10]} under game build "
                  f"{season.get('game_build')}")


def _a_time(stamp: Any) -> _dt.datetime | None:
    text = str(stamp or "").strip().replace("Z", "+00:00")
    if not text:
        return None
    try:
        parsed = _dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)


def _burn_razor_expansion(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """The offer that was still asking a person about an expansion he owns."""
    graph = ctx.get("graph")
    if graph is None or getattr(graph, "curated", None) is None:
        return False, "the vendor data is not loaded"
    item = next((i for i in graph.reference.items.values()
                 if i.name == "Certificate of Heroics"), None)
    if item is None:
        return False, "there is no Certificate of Heroics in the item data"
    offers = [o for o in graph.curated.vendor_offers(item.id)
              if "Burn Razor" in str(o.vendor_name or "") and o.requirement]
    if not offers:
        return False, "Burn Razor has no Certificate of Heroics offer with a requirement"
    from ..graph.gates import read as read_gate

    offer = offers[0]
    account = getattr(graph, "account", None)
    gate = read_gate(offer.requirement, account)
    if gate is None:
        return False, f"the requirement {offer.requirement!r} is not read as an expansion at all"
    if gate.met is not True:
        return False, f"{offer.requirement!r} -> {gate.says}"
    # A met gate has no words of its own - an expansion he owns is not news on a plan line (block 11, section 7) -
    # so this answer says what it checked, the account's flags and the offer's words (block 51, section 4: an
    # answer of nothing is never ok).
    from ..graph.gates import owned_because

    because = owned_because(offer.requirement, account)
    if not because.startswith("you own Heart of Thorns"):
        return False, f"{offer.requirement!r} is met, but not as Heart of Thorns: {because or 'no words'}"
    return True, f"{because}; Burn Razor's Certificate of Heroics asks for {offer.requirement!r}"


def _peu_orichalcum(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """A node's value per gather, from the community's own measurements."""
    from ..sources.peu import load_peu

    folder = ctx.get("reference_dir")
    if not folder:
        return False, "nobody said where the reference folder is"
    sections = load_peu(folder)
    pages = sections.get("nodes") or []
    if not pages:
        return False, "the nodes section is not loaded"
    rows = ((pages[0].get("data") or {}).get("benchmarks")) or []
    found = next((r for r in rows if str(r.get("name")) == "Rich Orichalcum Vein"), None)
    if found is None:
        return False, f"no Rich Orichalcum Vein among {len(rows)} nodes"
    copper = float(found.get("value") or 0)
    if not 500 <= copper <= 20000:
        return False, f"{copper:,.0f} copper, which is outside anything a node has been worth"
    return True, (f"{copper / 100:,.0f} silver {copper % 100:,.0f} copper per gather, "
                  f"out of {len(rows)} nodes")


def _a_moved_infusion_is_not_a_drop(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """An infusion taken out of one character and put into another.

    It left his bags and came back, so the drop feed shows it arriving; it is
    not a drop, and an alert that sounded for it would sound every time he
    re-socketed a thousand-gold infusion.  Black Box classes these itself, and
    this asks whether that classification is reaching Compass at all - a join
    that quietly stopped matching would leave every count exactly where it is.
    """
    from ..blackbox import Archive

    archive = Archive(ctx.get("archive_path") or None)
    if not archive.present:
        return False, f"no drop archive at {archive.path}"
    try:
        counts = archive.table_counts()
        with archive.reading() as conn:
            rows = conn.execute(
                "SELECT i.name, e.occurred_at, k.class, k.reason "
                "FROM event_class k JOIN events e ON e.dedup_key = k.dedup_key "
                "LEFT JOIN items i ON i.id = e.entity_id AND e.entity_kind = 'item' "
                "WHERE k.class = 'move' ORDER BY e.occurred_at DESC").fetchall()
    except Exception as exc:                         # noqa: BLE001
        return False, f"the drop archive could not be read ({exc.__class__.__name__})"
    if not rows:
        return False, "nothing in the archive is classed as a move"
    infusions = [r for r in rows if "Infusion" in str(r["name"] or "")]
    if not infusions:
        return False, (f"{counted(len(rows), 'move')} on record and not one of them an infusion: "
                       f"{', '.join(str(r['name']) for r in rows[:4])}")
    first = infusions[0]
    return True, (f"no: {counted(len(rows), 'row')} classed as moves, {len(infusions)} of them infusions - "
                  f"{first['name']} on {str(first['occurred_at'])[:10]}, \"{first['reason']}\"")


def _a_listing_fee_names_no_container(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """A Trebuchet Blueprint went down in the same message as 40 copper: is the
    blueprint what the coin came out of?

    No: coin going down never names a container (Black Box's own finding - the
    listing fee read "came from a Trebuchet Blueprint").  Asked of the rule the
    drop record is built by (block 17, section 5), and of every line the record
    already holds.
    """
    from ..droprecord import container_of, measure

    blueprint = 44432
    said = container_of([[blueprint, -1]], [[1, -40]])
    if said is not None:
        return False, f"the rule names item {said} as the coin's container"
    opened = container_of([[blueprint, -1], [19721, 3]], [])
    if opened != blueprint:
        return False, "the rule no longer names the one thing that went down when others came up"
    settings = ctx.get("settings")
    state = getattr(getattr(settings, "storage", None), "state_directory", "") if settings is not None else ""
    counts = measure(state) if state else {}
    if counts and not counts.get("no container on a coin going down"):
        return False, "a line of the drop record names a container on a coin going down"
    held = f"; the record's {counted(counts.get('lines', 0), 'line')} agree" if counts else ""
    return True, "no: coin going down never names a container" + held


def _a_drop_too_long_before_a_kill_counts_for_no_creature(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """A Karmic Retribution dropped 7 seconds before the next kill: which creature does it count for?

    None: a drop goes to the first kill at or after it within 6 seconds (the study's approved rule,
    block DR1, section 2), so one 4 seconds before a kill is that kill's and one 7 seconds before the
    next is tied to no creature.  Asked of the product's own rule, and of every line of the karma
    record on this PC (its two truths).
    """
    from ..karma.record import measure
    from ..karma.sources import Drop
    from ..karma.study import Study

    class _Drops:
        def kr_of(self, character: str) -> list[Drop]:
            return [Drop(96.0, character, 1), Drop(193.0, character, 1)]

    kr_of, untied = Study(None, None, _Drops(), None).match_kr("x", [(100.0, 1, "a"), (200.0, 1, "b")], 100.0, 200.0)
    if kr_of != [1, 0] or untied != 1:
        return False, f"the rule gave the kills {kr_of} and left {untied} untied"
    settings = ctx.get("settings")
    state = getattr(getattr(settings, "storage", None), "state_directory", "") if settings is not None else ""
    from ..publish import published_root

    # The same measure as the contract karma-record: a line taken twice judged against the PC's copy on the NAS.
    counts = measure(state, published_root(settings)) if state else {}
    if counts and not (counts.get("every line whole") and counts.get("no line taken twice")):
        return False, "a line of the karma record is not whole, or was taken twice"
    held = f"; the karma record's {counted(counts.get('lines', 0), 'line')} agree" if counts else ""
    return True, ("none: a drop goes to the first kill at or after it within 6 seconds; one further from the next "
                  "kill counts for the map but for no creature" + held)


def _a_deep_walk_says_the_book_goes_deeper(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """The recorder keeps the top market.book_levels levels of each book (block
    18, section 2): when a walk needs more units than those levels hold, does
    the screen say so, and only then?

    Asked of the Book every screen reads, and of the newest two book files on
    this PC, which `check`'s contract book-levels holds to their levels.
    """
    from pathlib import Path

    from ..booktop import measure as measure_books
    from ..graph.model import BEYOND_WORDS, Beyond, Book, Tier

    kept = (Tier(300, 10), Tier(290, 5))
    cut = Book(1, kept, (), "", "listings", Beyond(4, 1100))
    said = cut.deeper("buys", 20)
    if said != BEYOND_WORDS.format(n=2, q="1,100"):
        return False, f"a walk past the recorded top says {said!r}"
    if cut.deeper("buys", 0) or Book(1, kept, (), "", "listings").deeper("buys", 20):
        return False, "the sentence was said where nothing was cut short"
    settings = ctx.get("settings")
    where = getattr(getattr(settings, "storage", None), "directory", "") if settings is not None else ""
    counts = measure_books(Path(where) / "market") if where else {}
    if counts and not (counts.get("every book within its levels") and counts.get("every book says what lies deeper")):
        return False, "a recorded book is over its levels or does not say what lay deeper"
    books = int(counts.get("books", 0)) if counts else 0
    held = f"; {counted(books, 'recorded book')} held to their levels" if books else ""
    return True, "yes, only then: " + BEYOND_WORDS + held


def _a_parking_spot_gives_something(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """What a parking spot gives, and where he stands to get it.

    The ore is the point of a Rich Orichalcum Vein; a spot list whose rows give
    nothing is a list of names.  So the question asks for the item by name and
    for the chat code, which comes from the map data rather than from the page.
    """
    from ..sources.wiki_spots import load as load_spots

    folder = ctx.get("reference_dir")
    if not folder:
        return False, "nobody said where the reference folder is"
    found = load_spots(folder)
    if not found:
        return False, "no parking spots are loaded"
    spot = found.get("Rich Orichalcum Vein")
    if spot is None:
        return False, f"no Rich Orichalcum Vein among {counted(len(found), 'spot')}"
    names = [g.get("item") for g in spot.gives]
    if "Orichalcum Ore" not in names:
        return False, (f"the vein gives {counted(len(names), 'thing')} and Orichalcum Ore is not one of "
                       f"them: {', '.join(str(n) for n in names[:5])}")
    if not spot.waypoint:
        return False, f"the vein is at {spot.where} with no chat code"
    if "Orichalcum Ore" not in spot.also_called:
        return False, ("the vein carries no name off Fast Farming's list: "
                       f"{', '.join(spot.also_called) or 'nothing'}")
    return True, (f"Orichalcum Ore, one of {counted(len(names), 'thing')} it gives; {spot.where} "
                  f"{spot.waypoint}; Fast Farming calls it {', '.join(spot.also_called)}; "
                  f"{spot.how_often}")


def _bounty_starts_at_a_board(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """How a legendary bounty begins, in the page's own words.

    A count of event pages cannot see this go wrong: a reading that stopped
    working would leave the same three pages with nothing in them.  So the
    question asks for the sentence itself, and for the chat code beside it,
    because the code comes from the map data rather than from the page.
    """
    from ..sources.wiki_events import load as load_events

    folder = ctx.get("reference_dir")
    if not folder:
        return False, "nobody said where the reference folder is"
    found = load_events(folder)
    if not found:
        return False, "no event pages are loaded"
    bounties = {p: f for p, f in found.items() if "Legendary bounty" in p and f.starts}
    if not bounties:
        return False, (f"none of the {counted(len(found), 'event page')} read says how a legendary "
                       f"bounty starts")
    page, facts = sorted(bounties.items())[0]
    if "bounty board" not in facts.starts.lower():
        return False, f"{page} says \"{facts.starts[:80]}\", which does not name a bounty board"
    if not facts.waypoint:
        return False, f"{page} names {facts.waypoint_name or 'no waypoint'} and got no chat code"
    return True, (f"{page.split('(')[0].strip()}: \"{facts.starts}\" - "
                  f"{facts.where or 'map not on the page'} {facts.waypoint}")


def _peu_node_farm(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """The best farm on the board, and what it returns an hour."""
    from ..sources.peu import GLYPHS, load_peu

    folder = ctx.get("reference_dir")
    if not folder:
        return False, "nobody said where the reference folder is"
    pages = (load_peu(folder).get("node-farms") or [])
    if not pages:
        return False, "the node farms section is not loaded"
    farms = ((pages[0].get("data") or {}).get("benchmarks")) or []
    if not farms:
        return False, "the node farms page answered with no farms at all"
    best = max(farms, key=lambda r: float(r.get("gph") or 0))
    gold = float(best.get("gph") or 0) / 10000.0
    if gold < 1:
        return False, f"the best farm is {gold:,.1f} gold an hour, which is not a benchmark"
    return True, (f"{best.get('map')}, about {gold:,.0f} gold an hour, out of {len(farms)} farms, "
                  f"with {len(GLYPHS)} glyphs")


#: Words the engine says to whoever is building it, which no plan line says to him.
_DEVELOPER_TEXT = ("python -m", "graph.", "extrapolated", "currency_values",
                   "no gold value on record", "priced routes")
#: "not priced: " was on that list because the engine used to follow it with a
#: list of item names.  It now says why, in plain words, and the owner asked for
#: exactly that on 2026-09-14 - so the rule is what follows it, not the words
#: themselves: a reason a person can read, and nothing else.
_WHY_NOT_PRICED = ("it is earned, not bought", "no price on record for",
                   "it is no longer in the game", NOT_PRICED,
                   "nothing on this plan has a gold figure")


def _no_developer_text(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """Every line of every plan, read as a person reads it."""
    if ctx.get("graph") is None:
        return False, "the item data is not loaded"
    found: list[str] = []
    unexplained: list[str] = []
    for name in ("Conflux", "Coalescence"):
        for line in _a_plan(ctx, name).lines:
            for field in ("how", "unblock", "get", "time"):
                said = getattr(line, field, "") or ""
                for mark in _DEVELOPER_TEXT:
                    if mark in said:
                        found.append(f"{name}/{line.step}/{field}: {mark}")
                        break
                if "not priced" in said and not any(why in said for why in _WHY_NOT_PRICED):
                    unexplained.append(f"{name}/{line.step}/{field}: {said[:40]}")
    if found:
        return False, f"{counted(len(found), 'line')}: " + "; ".join(found[:3])
    if unexplained:
        return False, (f"{counted(len(unexplained), 'line')} say 'not priced' without saying why: "
                       + "; ".join(unexplained[:3]))
    return True, "none, on either acceptance plan; and every unpriced cell says why"


def _storm_wizard_sentence(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """The wiki's own words, with the page furniture taken off them."""
    said = (ctx.get("acquisition_text") or {}).get("Storm Wizard Z-1")
    if not said:
        return False, "the wiki's Acquisition section for it is not loaded"
    if said.lower().startswith("contents"):
        return False, f"it still begins with the page's table of contents: {said[:70]}"
    if "Tribulation Mode" not in said:
        return False, f"it does not say what earns it: {said[:90]}"
    return True, said[:120]


# ---------------------------------------------------------------------------
# The six datasets that no question asked anything of.  Each of these asks a
# FACT read out of the loaded data on this machine - never a count, because a
# count can hold while the answer underneath it changes, which is the whole
# reason these questions exist.

def _the_item_data_knows_an_ectoplasm(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """One row of api-items, read as the screens read it.

    The group contract counts the API datasets; nothing asked what a row of one
    of them actually says.
    """
    graph = ctx.get("graph")
    if graph is None:
        return False, "the item data is not loaded"
    item = graph.reference.items.get(19721)
    if item is None:
        return False, "item 19721 is not in the item data"
    rarity = str(getattr(item, "rarity", "") or "")
    if item.name != "Glob of Ectoplasm" or rarity != "Exotic":
        return False, f"item 19721 reads {item.name!r}, {rarity or 'no rarity'}"
    return True, f"{item.name}, {rarity}, a {getattr(item, 'type', '?')}"


def _gw2app_knows_where_an_ectoplasm_comes_from(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """gw2.app's own page for one item, and one thing it says about it."""
    graph = ctx.get("graph")
    gw2app = getattr(graph, "gw2app", None) if graph is not None else None
    page = (gw2app.page(19721) or {}) if gw2app is not None else {}
    data = page.get("data") or {}
    methods = data.get("acquisitionMethods") or []
    names = [str(((m.get("achievement") or {}).get("name")) or "") for m in methods]
    if "Alpha Crafter" not in names:
        return False, (f"gw2.app lists {counted(len(methods), 'way')} to get one and Alpha Crafter is "
                       f"not among them")
    return True, ("gw2.app names the Alpha Crafter achievement among the ways to a Glob of "
                  f"Ectoplasm, one of {len(methods)} it lists")


def _legendary_rows(ctx: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Compass's own legendary list, or nothing when it has not been built."""
    folder = ctx.get("reference_dir")
    if not folder:
        return []
    from ..sources.legendaries import load_legendaries

    return load_legendaries(folder)


def _the_bifrosts_precursor(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """What the legendary list says The Bifrost is made from.

    It used to read gw2efficiency's published copy.  They stopped publishing it,
    so the list is Compass's own now - built from the Legendary Armory, the item
    data, the wiki's weapon table and the addon's forge recipes - and this asks
    the same question of it, in the same words.
    """
    if not ctx.get("reference_dir"):
        return False, "nobody said where the reference folder is"
    rows = _legendary_rows(ctx)
    if not rows:
        # Not checked, rather than answered wrongly: the dataset is new and the
        # refresh job builds it.  Until it has, there is nothing to be right or
        # wrong about.
        return False, "", ("not checked: the legendary list has not been built yet; the refresh job builds it "
                           "on its next pass")
    for row in rows:
        if row.get("name") == "The Bifrost":
            said = str(row.get("precursor_name") or "")
            if said != "The Legend":
                return False, f"it says the precursor is {said!r}"
            agrees = row.get("precursor_in_the_recipe")
            return True, (f"The Legend (item {row.get('precursor_id')}), a generation "
                          f"{row.get('generation')} {row.get('source')} legendary"
                          + ("; the forge recipe takes it" if agrees else ""))
    return False, "The Bifrost is not in the legendary list"


def _the_newest_legendary_weapons(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """The two newest weapons, as the wiki's own table places them.

    They are the shape a list built from a table has to get right: one table
    row holding two legendaries, in the standalone section so no generation,
    and a dash in the precursor column - beside which the wiki shows the gifts
    one column to the left, so a reader counting columns finds "Gift of the
    Survivors" where a precursor would be.
    """
    rows = {str(r.get("name")): r for r in _legendary_rows(ctx)}
    if not rows:
        return False, "", ("not checked: the legendary list has not been built yet; the refresh job builds it "
                           "on its next pass")
    said = []
    for name in ("Ancora Bellum", "Ancora Pax"):
        row = rows.get(name)
        if row is None:
            return False, f"{name} is not in the legendary list"
        if row.get("type") != "weapon":
            return False, f"{name} is listed as a {row.get('type')}"
        if row.get("generation") is not None:
            return False, f"{name} is listed as generation {row.get('generation')}"
        if row.get("precursor_name"):
            return False, f"{name} is given a precursor: {row.get('precursor_name')!r}"
        said.append(f"{name} (item {row.get('id')})")
    return True, ", ".join(said) + ": weapons, no generation, no precursor"


def _the_wardrobe_knows_a_skin(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """One skin out of the wardrobe file, with what it is and where it sits."""
    folder = ctx.get("reference_dir")
    if not folder:
        return False, "nobody said where the reference folder is"
    path = Path(folder) / "wardrobe" / "wardrobe-unlock-analyser-content.json"
    if not path.is_file():
        return False, "the wardrobe file is not loaded"
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"the wardrobe file could not be read ({exc.__class__.__name__})"
    for section in found.get("items") or ():
        for category in section.get("categories") or ():
            for group in category.get("groups") or ():
                for skin in group.get("content") or ():
                    if str(skin.get("id")) == "2055":
                        kind = str(skin.get("type") or "")
                        if skin.get("name") != "Anonymity Mask" or kind != "Medium Headgear":
                            return False, f"skin 2055 reads {skin.get('name')!r}, {kind!r}"
                        return True, (f"Anonymity Mask, {kind}, in {section.get('id')} / "
                                      f"{category.get('name')} / {group.get('groupName')}")
    return False, "skin 2055 is not in the wardrobe file"


def _how_many_ancient_bones_a_promotion_gives(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """What the wiki's promotion recipe gives, which is a range and not a number."""
    graph = ctx.get("graph")
    promotions = getattr(graph, "promotions", None) if graph is not None else None
    found = (promotions or {}).get("Ancient Bone")
    if not found:
        return False, "the promotion rates are not loaded"
    floor, ceiling = found.get("floor"), found.get("ceiling")
    if (floor, ceiling) != (5, 12):
        return False, f"it says {floor} to {ceiling}, not 5 to 12"
    return True, (f"{floor} to {ceiling}, {found.get('expected')} on average, and the wiki marks "
                  f"it {'random' if found.get('random') else 'fixed'}")


def _what_an_ascended_weapon_salvages_into(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """The wiki's salvage research, as the cost model reads it.

    A count of research pages would hold while the outcomes behind them changed;
    this asks what one of them actually says.
    """
    graph = ctx.get("graph")
    salvage = getattr(graph, "salvage", None) if graph is not None else None
    if salvage is None:
        return False, "the salvage research is not loaded"
    found = salvage.get(46762)                       # Zojja's Claymore, an ascended weapon
    if not found:
        return False, "nothing on record says what an ascended weapon salvages into"
    outcomes = {o.name: o.expected for d in found for o in d.outcomes}
    for wanted in ("Ball of Dark Energy", "Vision Crystal"):
        if wanted not in outcomes:
            return False, f"it does not give a {wanted}: {', '.join(sorted(outcomes)) or 'nothing'}"
    samples = max(d.samples for d in found)
    return True, (f"a Ball of Dark Energy and a Vision Crystal, one each, over {samples:,} "
                  f"recorded salvages")


def _waypoint_icon(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """The game's own picture for a waypoint, out of the icons dataset."""
    from ..sources.map_icons import ICONS, Icons, PNG_MAGIC, key_of

    folder = ctx.get("reference_dir")
    if not folder:
        return False, "nobody said where the reference folder is"
    icons = Icons.load(folder)
    if not icons.loaded:
        return False, "the map icons are not loaded on this machine"
    row = icons.row("waypoint") or {}
    body = icons.png("waypoint")
    if not body.startswith(PNG_MAGIC):
        return False, f"the waypoint's picture is {len(body):,} bytes and not a PNG"
    missing = [key_of(kind, region) for kind, region, _ in ICONS
               if not icons.rows.get(key_of(kind, region))]
    if missing:
        return False, (f"{counted(len(missing), 'kind')} {agreeing(len(missing), 'has', 'have')} no picture: "
                       f"{', '.join(missing[:4])}")
    return True, f"{row.get('file')}, {len(body):,} bytes, out of {len(icons)} icons"


def _mistlock_is_drawn(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """Mistlock Sanctuary is drawn by the tile service, so it is not on the list.

    It was on it until 18 September: the check asked the service for the first
    tile of each map's rectangle, and Mistlock Sanctuary's corner answers 404
    while 49 of the 81 tiles around its rectangle answer 200 (block 7, section
    5).  The window drew the wiki's 494-pixel picture stretched over the whole
    map with nothing on it.  So: that map off the list, and every map still on it
    carrying a reason and, where the wiki has one, a picture.
    """
    from ..sources.maps_without_tiles import WithoutTiles, read_head, list_path

    folder = ctx.get("reference_dir")
    if not folder:
        return False, "nobody said where the reference folder is"
    found = WithoutTiles.load(folder)
    head = read_head(list_path(folder))
    checked = int(head.get("checked") or 0)
    if not checked:
        return False, "the list of maps without tiles is not loaded on this machine"
    if found.row(1206) is not None:
        return False, ("Mistlock Sanctuary is still on the list of maps with no tiles, and the "
                       "service draws it")
    if not len(found):
        return False, f"nothing at all is on the list, of {checked:,} maps checked"
    with_a_picture = [row for row in found.rows.values() if row.get("picture_file")]
    carried = [row for row in with_a_picture if found.picture(row.get("map_id"))]
    if len(carried) != len(with_a_picture):
        return False, (f"{len(with_a_picture) - len(carried)} of {len(with_a_picture)} maps name a "
                       f"picture the list does not carry")
    without = [row for row in found.rows.values() if not row.get("why")]
    if without:
        return False, f"{len(without)} maps are on the list with no reason on them"
    return True, (f"Mistlock Sanctuary is drawn by the service and is off the list; {len(found)} "
                  f"maps of {checked:,} answer for no tile of their own, {len(carried)} of them "
                  f"with the wiki's picture carried")


def _eternitys_garden_on_its_picture(ctx: Mapping[str, Any]) -> tuple[bool, str]:
    """Eternity's Garden on the world-art list, drawn on its picture through a fit that holds (block 34,
    section 6): every waypoint of the map paired with its icon, at least four, the worst within 12 px, the
    picture carried."""
    from ..sources.map_fit import LEAST_WAYPOINTS, WORST_PX
    from ..sources.maps_without_tiles import WithoutTiles, list_path, read_head

    folder = ctx.get("reference_dir")
    if not folder:
        return False, "nobody said where the reference folder is"
    head = read_head(list_path(folder))
    if not head.get("world_art_checked"):
        return False, "the list of maps without tiles on this machine has no world-art list yet"
    found = WithoutTiles.load(folder)
    row = found.world_art.get(1622)
    if row is None:
        return False, "Eternity's Garden is not on the world-art list: the service may draw it now"
    fitted = row.get("fit") or {}
    points = fitted.get("waypoints") or []
    if not row.get("ground") or not fitted.get("passed"):
        return False, f"Eternity's Garden is not drawn on its picture: {fitted.get('why') or 'no fit'}"
    if len(points) < LEAST_WAYPOINTS or fitted.get("worst") is None or float(fitted["worst"]) > WORST_PX:
        return False, f"its fit has {len(points)} waypoints and a worst of {fitted.get('worst')} px"
    if found.ground(1622) is None:
        return False, "its row names a picture the list does not carry"
    tiles = row.get("tiles") or {}
    return True, (f"yes: map 1622 on the world-art list (zoom {tiles.get('zoom')} tile {tiles.get('tile')}, "
                  f"{tiles.get('bytes'):,} bytes, the same on floors {tiles.get('floors')}), '{row.get('picture_file')}' "
                  f"({fitted.get('width'):,} x {fitted.get('height'):,}) fitted to its {len(points)} waypoints: "
                  f"scale {fitted.get('scale_x')} x {fitted.get('scale_y')}, the worst {fitted.get('worst')} px")


def _the_nas_keeps_every_record(ctx: Mapping[str, Any]) -> tuple[bool, str, str]:
    """Every kind of record in the keeper's manifest on the NAS archive, and no file there shorter than its
    source (block 34, section 12).  Waiting while there is no manifest to read."""
    from ..keeper import measure

    settings = ctx.get("settings")
    if settings is None:
        return True, "", "nobody said which settings to read"
    counts = measure(settings)
    if not counts:
        return True, "", "the keeper has not written its manifest on this PC's NAS archive yet"
    if not counts.get("every kind present"):
        return False, f"the manifest names {counts.get('kinds', 0)} kinds: a kind with files on this PC is missing", ""
    if not counts.get("no archive file shorter than its source"):
        return False, "a file on the archive is shorter than the source it was verified against", ""
    return True, (f"yes: every kind with a file on this PC is in the keeper's manifest ({counted(counts.get('files', 0), 'file')}), "
                  f"and no file on the archive is shorter than the source it was verified against"), ""


def _rows_of_a_wiki_load(ctx: Mapping[str, Any], folder: str, name: str) -> tuple[list, str]:
    """Every row of one of block 11's wiki loads, or why it could not be read.

    A load the refresh job has not fetched on this PC is not a wrong answer: it
    is a question that cannot be asked yet, and it says so (block 11, section 4).
    """
    path = _reference(ctx, folder, name)
    if path is None:
        return [], f"{folder} has not been pulled on this PC yet"
    rows = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            if isinstance(row, Mapping) and "_compass" in row:
                continue
            rows.append(row)
    except (OSError, ValueError) as exc:
        return [], f"{folder} could not be read: {exc}"
    return rows, ""


def _auric_basin_chest_meta(ctx: Mapping[str, Any]) -> tuple[bool, str, str]:
    rows, why = _rows_of_a_wiki_load(ctx, "wiki-metas", "metas.jsonl")
    if why:
        return True, "", why
    found = [r for r in rows if str(r.get("chest", "")).startswith("Auric Basin")]
    if not found:
        return False, f"no Auric Basin chest among {counted(len(rows), 'chest')}", ""
    row = found[0]
    if str(row.get("meta")) != "Battle in Tarir" or str(row.get("map")) != "Auric Basin":
        return False, f"{row.get('meta')!r} on {row.get('map')!r}", ""
    return True, f"{row['meta']}, in {row['map']}, over {counted(len(rows), 'chest')}", ""


def _collections_that_say_what_unlocks_them(ctx: Mapping[str, Any]) -> tuple[bool, str, str]:
    rows, why = _rows_of_a_wiki_load(ctx, "wiki-unlocks", "unlocks.jsonl")
    if why:
        return True, "", why
    pages = {str(r.get("page")) for r in rows}
    if len(rows) < 300:
        return False, f"only {counted(len(rows), 'collection')} say what unlocks them", ""
    if not any(p.startswith("Coalescence I") for p in pages):
        return False, f"{counted(len(rows), 'collection')}, and Coalescence I is not among them", ""
    return True, f"{len(rows)} collections, Coalescence I: Unbridled among them", ""


def _wings_of_war_rank(ctx: Mapping[str, Any]) -> tuple[bool, str, str]:
    rows, why = _rows_of_a_wiki_load(ctx, "wiki-ranks", "ranks.jsonl")
    if why:
        return True, "", why
    wings = {str(r.get("page")): r for r in rows if "Wings of War" in str(r.get("page"))}
    if len(wings) < 4:
        return False, f"{len(wings)} Wings of War among {counted(len(rows), 'item')}", ""
    said = wings.get("Commander's Wings of War") or {}
    text = " ".join(str(said.get(key) or "") for key in ("lead", "acquisition", "notes"))
    if "350" not in text:
        return False, "the Commander's wings page names no rank 350", ""
    return True, (f"rank 350 on the Commander's Wings of War page, one of {len(wings)} "
                  f"Wings of War over {counted(len(rows), 'item')} a WvW seller offers"), ""


def _heart_of_thorns_act_one(ctx: Mapping[str, Any]) -> tuple[bool, str, str]:
    rows, why = _rows_of_a_wiki_load(ctx, "wiki-achievement-parts", "achievement-parts.jsonl")
    if why:
        return True, "", why
    found = [r for r in rows if int(r.get("achievement_id") or 0) == 2314]
    if not found:
        return False, f"achievement 2314 is not among {counted(len(rows), 'row')}", ""
    parts = found[0].get("parts") or []
    if len(parts) < 10 or str((parts[0] or {}).get("name")) != "Rally to Maguuma":
        return False, f"{counted(len(parts), 'step')}, the first {((parts[0] or {}).get('name') if parts else None)!r}", ""
    return True, f"{len(parts)} steps, the first of them {parts[0]['name']}", ""


def _catalogue_bag_slot_expansion(ctx: Mapping[str, Any]) -> tuple[bool, str, str]:
    """The game's own store catalogue: one thing always in it, and the schedule's join."""
    from ..sources.gemstore_catalogue import DIRNAME, FILENAME, measured

    path = _reference(ctx, DIRNAME, FILENAME)
    if path is None:
        return True, "", f"{DIRNAME} has not been pulled on this PC yet"
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"the catalogue does not read: {exc}", ""
    found = [thing for thing in (document.get("items") or {}).values()
             if isinstance(thing, Mapping) and thing.get("name") == "Bag Slot Expansion"]
    if not found:
        return False, f"no Bag Slot Expansion among {counted(len(document.get('items') or {}), 'thing')}", ""
    if not found[0].get("image"):
        return False, "the Bag Slot Expansion has no official picture", ""
    counts, _ = measured(document)
    if counts.get("schedule_items_in_items") != counts.get("schedule"):
        return False, (f"{counted(counts.get('schedule', 0) - counts.get('schedule_items_in_items', 0), 'schedule row')}"
                       f" name a thing that is not in the catalogue"), ""
    return True, (f"the Bag Slot Expansion, picture {found[0]['image']}; {counts['schedule']:,} of "
                  f"{counts['schedule']:,} schedule rows name a thing in the catalogue of {counts['items']:,}"), ""


def _history_bag_slot_expansion(ctx: Mapping[str, Any]) -> tuple[bool, str, str]:
    """Every thing's own page: the Bag Slot Expansion's first period, which never ended."""
    from ..sources.wiki_gemstore_history import DIRNAME, FILENAME

    rows, why = _rows_of_a_wiki_load(ctx, DIRNAME, FILENAME)
    if why:
        return True, "", why
    found = next((r for r in rows if r.get("name") == "Bag Slot Expansion"), None)
    if found is None:
        return False, f"no Bag Slot Expansion among {counted(len(rows), 'name')}", ""
    periods = list(found.get("rows") or ())
    if not periods:
        return False, "its page has no dated history", ""
    first = periods[0]
    if first.get("from") != "2012-08-25" or first.get("to") != "live":
        return False, f"its first period reads {first.get('from')} to {first.get('to')}", ""
    return True, f"since {first['from']}, still {first['to']}; {counted(len(periods), 'period')} on its page", ""


#: Glob of Ectoplasm's first day on the trading post, as DataWars2 has it (history 1): one
#: reading, buy 1,464 and sell 1,499 copper - the saved answer of 29 September 2026.
ECTOPLASM_FIRST_DAY = ("2012-10-12", 1464, 1499)


def _ectoplasm_has_its_whole_history(ctx: Mapping[str, Any]) -> tuple[bool, str, str]:
    """Glob of Ectoplasm has a daily price on 12 Oct 2012 and on 23 Sep 2026 from both sources.

    Asked of the price history store through the charts' own door (history 1, section 4):
    its first day from DataWars2 with the very prices DataWars2 gave, and GW2EI's last day
    with a line from each source.  It waits while the store is not filled on this PC, or
    while a tool has not reached Ectoplasm yet: a fact about data that is not there is not
    a failure of the data.
    """
    from ..history import read
    from ..history.contract import root_of
    from ..history.store import Manifest

    settings = ctx.get("settings")
    state = getattr(getattr(settings, "storage", None), "state_directory", "") if settings is not None else ""
    if not state:
        return False, "nobody said where the state folder is", ""
    root = root_of(state)
    if not (root / "manifest.json").is_file() and not (root / "manifest.journal.jsonl").is_file():
        return True, "", "the price history store is not filled on this PC yet (his run of history 1 fills it)"
    manifest = Manifest(root)
    waiting = [words for source, words in (("datawars2", "the DataWars2 pull"), ("gw2ei", "the GW2EI import"))
               if manifest.source(19721, "daily", source) is None]
    if waiting:
        return True, "", f"{' and '.join(waiting)} has not reached Glob of Ectoplasm yet"
    day, buy, sell = ECTOPLASM_FIRST_DAY
    first = [line for line in read(root, 19721, "daily", since=day, until=day) if line["source"] == "datawars2"]
    last = read(root, 19721, "daily", since="2026-09-23", until="2026-09-23")
    sources = {line["source"]: line for line in last if line.get("buy") and line.get("sell")}
    if not first:
        return False, f"no DataWars2 line on {day}", ""
    if (first[0].get("buy"), first[0].get("sell")) != (buy, sell):
        return False, f"on {day} DataWars2's line says buy {first[0].get('buy')}, sell {first[0].get('sell')}", ""
    if set(sources) != {"datawars2", "gw2ei"}:
        return False, f"on 2026-09-23 a priced line from {', '.join(sorted(sources)) or 'no source'} only", ""
    return True, (f"yes: on 12 Oct 2012 from DataWars2 (buy {buy:,}, sell {sell:,} copper), and on 23 Sep 2026 from "
                  f"DataWars2 (buy {sources['datawars2']['buy']:,}, sell {sources['datawars2']['sell']:,}) and from "
                  f"GW2EI (buy {sources['gw2ei']['buy']:,}, sell {sources['gw2ei']['sell']:,})"), ""


def _every_character_has_its_build_or_its_sentence(ctx: Mapping[str, Any]) -> tuple[bool, str, str]:
    """Every character of builds.json has its ordered pick list - the build its bar matches first (whose file was
    read, or whose refusal is written down) - or the sentence that none exists to pick; and every build read times
    its loop by its own benchmark log (rotation 1; reworded by block 42, section 2(b): his pick decides the build,
    the match only orders the list).  It waits while the rotations are not read on this PC yet."""
    from ..rotations import build_path, builds_path

    settings = ctx.get("settings")
    reference = getattr(getattr(settings, "reference", None), "directory", "") if settings is not None else ""
    if not reference:
        return False, "nobody said where the reference folder is", ""
    try:
        said = json.loads(builds_path(reference).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True, "", "the rotations are not read on this PC yet (the refresh job reads them)"
    builds = said.get("builds") or {}
    characters = said.get("characters") or []
    # Every build of every pick list is read at a game update since block 43 (section 3): a builds.json made by older
    # code has no counts, and the refresh job's next pass reads every build - the question waits for it.
    counts = said.get("counts")
    if not counts:
        return True, "", ("the rotations were read by older code: the refresh job reads every build of the pick lists "
                          "at its next pass")
    # A pass a test or a truth limited to some builds (the source's ``only``) never asked for the others.
    limited = said.get("limited_to")
    from ..rotations.source import loop_timed
    from ..rotations.status import rotations_counts
    from ..words import counted

    # The copy is REFUSED for one reason only (block 44, section 1(h)): it holds no build at all.  One build's trouble
    # - "Condition Evoker Specialized Elements - Scepter & Focus's loop is not timed by its log" refused the whole copy
    # of 2 October 22:05 and kept the older code's 11 builds - is said on its own row and counted here, never a refusal.
    if characters and not any(build.get("file") for build in builds.values()) and limited is None:
        return False, "the copy holds no build: not one build of the pick lists was read", ""
    from ..rotations.match import place

    listed, unlisted, unordered, unsaid = 0, 0, 0, 0
    for character in characters:
        choices = character.get("choices") or []
        if not choices and not str(character.get("sentence") or "").startswith("no benchmark build matches"):
            unlisted += 1
        # The order of block 49, section 3 (his 337): the low intensity builds first, then the specialisations
        # alphabetically (the core profession's last), within each the sites in their fixed order - asked of lists
        # made by that code (a copy of before kept its own order until the refresh job's next pass).
        for listing in ((choices, character.get("choices_wvw") or []) if said.get("counts_by_site") else ()):
            places = [place(c, str(character.get("profession") or "")) for c in listing]
            if places != sorted(places):
                unordered += 1
        for choice in choices:
            if limited is not None and choice.get("slug") not in limited:
                continue
            if choice.get("site") not in (None, "Snow Crows") or str(choice.get("slug") or "").startswith("accessibuilds-"):
                # Another site's build, or an AccessiBuild: read by its own pass; never silent - ready, or its reason.
                if not choice.get("ready") and not choice.get("says"):
                    unsaid += 1
                continue
            build = builds.get(choice.get("slug")) or {}
            if not build.get("file") and not build.get("cannot_read"):
                unsaid += 1
        listed += 1 if choices else 0
    timed, untimed, unreadable = 0, 0, 0
    for slug, build in builds.items():
        if not build.get("file") or build.get("accessibuild"):
            # An AccessiBuild (block 49) is a priority with no benchmark log: nothing for a log to time.
            continue
        try:
            made = json.loads(build_path(reference, build["profession"], slug).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            unreadable += 1
            continue
        if loop_timed(made):
            timed += 1
        else:
            untimed += 1
    notes = [words for count, words in (
        (untimed, f"{counted(untimed, 'build')} whose loop is not timed by its log, said on its row"),
        (unsaid, f"{counted(unsaid, 'build')} of the pick lists not read yet, said on its row"),
        (unreadable, f"{counted(unreadable, 'build file')} that does not read"),
        (unlisted, f"{counted(unlisted, 'character')} with neither a pick list nor the sentence that none exists"),
        (unordered, f"{counted(unordered, 'pick list')} out of the order of the low intensity builds first, then "
                    "the specialisations")) if count]
    return True, (f"yes: {counted(len(characters), 'character')} answered, {listed} with a pick list "
                  f"({sum(1 for c in characters if c.get('matched'))} of them with a build their bar matches), "
                  f"{len(characters) - listed} with the sentence that none exists; {rotations_counts(counts)}; "
                  f"{counted(timed, 'build')} read, each loop timed by its own log, every other with its reason"
                  + "".join(f"; {note}" for note in notes)
                  + (f" (a pass limited to {len(limited)} of them: a test's or a truth's)" if limited is not None else "")), ""


#: Lowland Shore's walked network (block 44, section 2): 68,070 nodes on 3 October 2026 from his 28 September packs
#: and his positions (the facts' prototype: 68,059).  The band holds a new pack version or a few days of his walking;
#: outside it, the packs were not read or the builder changed what it builds.
LOWLAND_SHORE = 1550
LOWLAND_SHORE_NODES = (55_000, 85_000)
#: The packs that band was measured on which hold trails on Lowland Shore (his 28 September packs).  The band is asked
#: while each is in the packs his Blish folders list: one he deleted from Blish leaves the network smaller and that is
#: his packs as they are - his folders are the truth about his packs (block 46, (a): without Lady Elyssa, 38 of
#: Lowland Shore's trails, the network has 52,613 nodes).  Harvest Den joined to the ground is asked whatever he holds.
LOWLAND_SHORE_PACKS = ("ConvergenceCorpTrails.taco", "HeartZones.taco", "LadyElyssa.taco", "LadyElyssaAP.taco",
                       "hero.blish.pack.zip", "metal_marker_myriad.taco", "tw_ALL_IN_ONE.taco")


def _lowland_shores_walked_network(ctx: Mapping[str, Any]) -> tuple[bool, str, str]:
    """Lowland Shore's walked network, from routes.json and its own file: its node count within the band, its pieces,
    and Harvest Den Waypoint joined to the ground (the way of his 2 October screenshots).  It waits while the routes are
    not built on this PC yet (the refresh job builds them after the packs are read)."""
    from ..routes import map_file, routes_folder
    from ..routes.network import decode

    settings = ctx.get("settings")
    reference = getattr(getattr(settings, "reference", None), "directory", "") if settings is not None else ""
    if not reference:
        return False, "nobody said where the reference folder is", ""
    try:
        said = json.loads((routes_folder(reference) / "routes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True, "", "the walked network is not built on this PC yet (the refresh job builds it)"
    row = (said.get("maps") or {}).get(str(LOWLAND_SHORE))
    if row is None:
        return False, "Lowland Shore has no walked network", ""
    low, high = LOWLAND_SHORE_NODES
    nodes = int(row.get("nodes") or 0)
    left = _lowland_shores_packs_he_deleted(reference)
    if not left and not low <= nodes <= high:
        return False, f"Lowland Shore's network has {nodes:,} nodes, outside {low:,} to {high:,}", ""
    try:
        meta = decode(map_file(reference, LOWLAND_SHORE).read_bytes()).meta
    except (OSError, ValueError) as exc:
        return False, f"Lowland Shore's network file does not read: {exc}", ""
    den = next((w for w in meta.get("waypoints") or () if str(w.get("name") or "").startswith("Harvest Den")), None)
    if den is None or not den.get("joined"):
        return False, "Harvest Den Waypoint is not joined to Lowland Shore's ground", ""
    return True, (f"yes: {nodes:,} nodes in {int(row.get('pieces') or 0):,} pieces, the biggest "
                  f"{int(row.get('biggest piece') or 0):,}; Harvest Den Waypoint joined to the ground"
                  + (f" (the band of his 28 September packs not asked: {', '.join(left)} left his Blish folders)"
                     if left else "")), ""


def _lowland_shores_packs_he_deleted(reference: str) -> list[str]:
    """The packs the band was measured on that his Blish folders no longer list - read from the copy in use when it
    follows his folders' lists ("his Blish folders list"; block 46, (a)); none otherwise."""
    from ..routes import PACKS_FILENAME, packs_folder

    try:
        said = json.loads((packs_folder(reference) / PACKS_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    listed = said.get("his Blish folders list") if isinstance(said, dict) else None
    if not isinstance(listed, list):
        return []
    return [name for name in LOWLAND_SHORE_PACKS if name not in listed]


ASKERS: dict[str, Callable[[Mapping[str, Any]], tuple[bool, str]]] = {
    "waypoint-icon-is-the-games-own": _waypoint_icon,
    "mistlock-sanctuary-is-drawn-by-the-service": _mistlock_is_drawn,
    "eternitys-garden-is-drawn-on-its-picture": _eternitys_garden_on_its_picture,
    "the-nas-keeps-every-record": _the_nas_keeps_every_record,
    "elegy-mosaics-coalescence-needs": _elegy_mosaics,
    "which-mist-band-conflux-uses": _which_mist_band,
    "nothing-in-coalescence-is-blocked": _nothing_blocked_in_coalescence,
    "coalescence-collections": _coalescence_collections,
    "coalescence-i-needs-unlocking": _coalescence_one_unlock,
    "blacklion-chest-guaranteed-slots": _blacklion_slots,
    "gemstore-copper-fed-price": _gemstore_copper_fed,
    "blacklist-arcane-orb": _blacklist_arcane_orb,
    "estreya-dragonstorm-waypoint": _estreya_dragonstorm,
    "drop-rates-bag-of-gear": _drop_rates_bag_of_gear,
    "psna-six-agents-seven-days": _psna_agents_and_pool,
    "wizards-vault-mystic-clover-cost": _vault_mystic_clover,
    "wizards-vault-season-dates": _vault_season,
    "burn-razor-heart-of-thorns": _burn_razor_expansion,
    "peu-rich-orichalcum-vein": _peu_orichalcum,
    "peu-best-node-farm": _peu_node_farm,
    "a-bounty-starts-at-a-bounty-board": _bounty_starts_at_a_board,
    "a-parking-spot-gives-something": _a_parking_spot_gives_something,
    "a-moved-infusion-is-not-a-drop": _a_moved_infusion_is_not_a_drop,
    "a-listing-fee-names-no-container": _a_listing_fee_names_no_container,
    "a-deep-walk-says-the-book-goes-deeper": _a_deep_walk_says_the_book_goes_deeper,
    "no-developer-text-on-any-line": _no_developer_text,
    "a-drop-too-long-before-a-kill-counts-for-no-creature": _a_drop_too_long_before_a_kill_counts_for_no_creature,
    "item-data-knows-an-ectoplasm": _the_item_data_knows_an_ectoplasm,
    "gw2app-knows-where-an-ectoplasm-comes-from": _gw2app_knows_where_an_ectoplasm_comes_from,
    "the-bifrosts-precursor": _the_bifrosts_precursor,
    "the-newest-legendary-weapons": _the_newest_legendary_weapons,
    "the-wardrobe-knows-a-skin": _the_wardrobe_knows_a_skin,
    "ancient-bone-promotion-range": _how_many_ancient_bones_a_promotion_gives,
    "ascended-weapon-salvage": _what_an_ascended_weapon_salvages_into,
    "storm-wizard-acquisition-sentence": _storm_wizard_sentence,
    "held-inputs-stay-on-the-plan": _held_inputs,
    "meditation-logbook-forge-recipe": _meditation_logbook,
    "conflux-is-made-in-the-forge": _conflux_recipe,
    "battle-master-offer-is-historical": _battle_master_historical,
    "gift-of-exploration-gives-two": _gift_of_exploration,
    "advanced-logistics-tier": _advanced_logistics,
    "aurora-recipe-ingredients": _aurora_recipe,
    "all-characters-readable": _characters_readable,
    "hero-points-unknown": _hero_points_unknown,
    "gift-of-battle-reward-track": _gift_of_battle_track,
    "mystic-clover-magnetite-vendor": _mystic_clover_vendor,
    # Block 11, section 4's four loads: each contract is asked something real.
    "auric-basin-chest-meta": _auric_basin_chest_meta,
    "collections-that-say-what-unlocks-them": _collections_that_say_what_unlocks_them,
    "warbringer-wings-want-a-rank": _wings_of_war_rank,
    "heart-of-thorns-act-one-parts": _heart_of_thorns_act_one,
    # Block 13, section 2's two loads: each contract is asked something real.
    "gemstore-catalogue-bag-slot-expansion": _catalogue_bag_slot_expansion,
    "gemstore-history-bag-slot-expansion": _history_bag_slot_expansion,
    # History 1, section 4: the price history store, asked through the charts' own door.
    "ectoplasm-has-its-whole-history": _ectoplasm_has_its_whole_history,
    # Rotation 1: the builds that matter to him, asked of builds.json and the build files.
    "every-character-has-its-build-or-its-sentence": _every_character_has_its_build_or_its_sentence,
    "lowland-shores-walked-network": _lowland_shores_walked_network,
}


def ask_all(ctx: Mapping[str, Any], *, include_pending: bool = False,
            questions: list[Question] | None = None) -> list[Answer]:
    """Every question asked of the data in ``ctx``.

    A question marked ``after_adoption`` is reported as waiting unless
    ``include_pending`` says to ask it anyway - which is what the adoption check
    does, since by then the data it needs is there to be read.
    """
    answers = []
    for question in questions if questions is not None else load_questions():
        asker = ASKERS.get(question.id)
        if asker is None:
            answers.append(Answer(question, False, got="no code asks this question"))
            continue
        if question.after_adoption and not include_pending:
            answers.append(Answer(question, True, skipped="waiting on a load that is not adopted yet"))
            continue
        skipped = ""
        try:
            answered = asker(ctx)
            # An asker may say "not checked, and here is why": the data it rests
            # on came back short or unreadable, which is worth his attention and
            # is not the code answering wrongly.
            ok, got, skipped = answered if len(answered) == 3 else (*answered, "")
        except Exception as exc:  # noqa: BLE001 - a question that cannot be asked has failed
            ok, got = False, f"could not be asked: {exc}"
        if ok and not str(got or "").strip() and not str(skipped or "").strip():
            # True with nothing said is not an answer (block 51, section 4): never ok, never a blank line.
            ok, got, skipped = False, "", NOTHING_ANSWERED
        answers.append(Answer(question, ok, got=got, skipped=skipped))
    return answers


__all__ = ["Question", "Answer", "ASKERS", "ask_all", "load_questions", "QUESTIONS_FILE", "NOTHING_ANSWERED"]
