"""The questions Compass answers, each in words first and rows second.

Phone 1 (27 September): the nine fixed questions stay, and beside them the broad
look-ups over everything about his account (``lookups``, ``stories``,
``unlocks``), the game's servers first and Compass second (``live``), so Claude
can answer any question about his account by combining them.  Every tool takes an
optional ``question`` - his question in his own words - that the door writes to
its question log and nothing else reads.

Every answer is built from what a screen already builds - the Command Center's
Do next and checklist, the Projects screen's plan, the Item screen's position
and prices, the map card, the Market screen, the health window - so a question
and a screen cannot disagree.  Nothing here works anything out that a screen
does not; it only says it for listening.

Every answer is a dictionary with:

* ``spoken`` - at most six sentences, fit to be read aloud (``words.speak``);
* ``rows``   - the lines behind it, with the same fields the screens carry;
* ``read``   - when each fact behind it was read.

A thing that cannot be known says why in one sentence, and is never given as
zero, empty or fine.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import re
import threading
import time
from pathlib import Path
from typing import Any, Mapping

from . import words
from .protocol import Tool

#: How long a question waits for the data to finish loading, and for the plans
#: to finish being worked out, before it answers with what it has.
WAIT_FOR_DATA = 25.0
WAIT_FOR_PLANS = 25.0
#: How long plan_goal works before it hands back a ticket.
PLAN_GOAL_SECONDS = 30.0
#: How long a worked-out goal plan is answered before a newer one is started.
GOAL_PLAN_KEPT_MINUTES = 15.0
#: The summaries that stay summaries and say how much they hold in their first row (block 43, section 1(f); his
#: 246): about_item's first ways to get more and its newest drops; where_am_i's newest game sessions.
ABOUT_WAYS, ABOUT_DROPS, NEWEST_SESSIONS = 3, 10, 10

NO_ARGUMENTS = {"type": "object", "properties": {}, "additionalProperties": False}

#: Every look-up asks Claude for his question word for word; the door's question
#: log keeps it, and nothing else reads it (phone 1, section 4).
QUESTION = {"type": "string",
            "description": ("the owner's question exactly as he asked it, word for word - Compass keeps it in its "
                            "question log; always fill it in")}


#: The tools that ask the game's own servers - the world beyond Compass.
ASK_THE_GAME = frozenset({"account", "item", "trades", "trades_totals", "market", "unlock", "story", "game_api"})

#: The filters of the trades and their totals (block 42, section 5; his 158), the same for both, combined when
#: several are given: one item, a list of items, the game's item type and its rarity.
TRADE_FILTERS = {
    "item": {"type": "string", "description": "optional: one item's name or its id, e.g. Glob of Ectoplasm or 19721"},
    "items": {"type": "array", "items": {"type": "integer"},
              "description": "optional: a list of item ids, e.g. [19721, 83008]"},
    "type": {"type": "string",
             "description": ("optional: the game's item type, in the API's own words: Weapon, Armor, Trinket, Back, "
                             "Consumable, CraftingMaterial, Container, UpgradeComponent, Gizmo, Trophy, MiniPet, Bag, "
                             "Gathering, Tool, Relic, PowerCore, JadeTechModule, Key")},
    "rarity": {"type": "string",
               "description": "optional: Junk, Basic, Fine, Masterwork, Rare, Exotic, Ascended or Legendary"},
}

#: Every tool's description ends with how to get every row (block 42, section 3): one sentence, the same for all.
EVERY_ROW = ("An answer with more rows than one page says 'Rows N to M of T' (and rows_shown) - ask again with "
             "start=M+1 until every row is read; a total it says is always over every row, never the page.")


def with_question(schema: Mapping[str, Any]) -> dict[str, Any]:
    """A tool's arguments with the optional ``question`` beside its own."""
    said = dict(schema)
    said["properties"] = {**dict(schema.get("properties") or {}), "question": QUESTION}
    return said


def _now() -> _dt.datetime:
    from gw2api.clock import utc_now

    return utc_now()


def _minutes_since(stamp: Any, now: _dt.datetime) -> float | None:
    try:
        taken = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if taken.tzinfo is None:
        taken = taken.replace(tzinfo=_dt.timezone.utc)
    return max(0.0, (now - taken).total_seconds() / 60.0)


def _clock(stamp: Any) -> str:
    from ..screens.ages import clock

    return clock(stamp)


def _ago(stamp: Any, now: _dt.datetime) -> str:
    from ..screens.ages import age_words

    return age_words(_minutes_since(stamp, now))


def _count(arguments: Mapping[str, Any], name: str, default: int, most: int) -> int:
    raw = arguments.get(name, default)
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise ValueError(f"{name} must be a whole number")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a whole number, not {raw!r}") from None
    if value < 1:
        raise ValueError(f"{name} must be at least 1")
    return min(value, most)


def _text(arguments: Mapping[str, Any], name: str) -> str:
    raw = arguments.get(name)
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"say which {name.replace('_', ' ')}")
    return raw.strip()


def answer(spoken: list[str], rows: list[dict[str, Any]], read: Mapping[str, Any] | None = None,
           **more: Any) -> dict[str, Any]:
    """Words first, rows second.  The words pass the rules for listening whole
    (``words.speak``); an answer built from the game's own names that breaks one
    is said without the sentence that breaks it (``words.fit``), and says how many
    were left out - never read out wrong, and never lost as an error (phone 1)."""
    try:
        said = words.speak(spoken)
    except words.NotSayable:
        said = words.fit(spoken)
        more.setdefault("sentences_left_out", len([s for s in spoken if s]) - len(words.sentences(said)))
    return {"spoken": said, "rows": rows, "read": dict(read or {}), **more}


class Questions:
    """The nine tools, answering from one warm world."""

    def __init__(self, world: Any, *, health_settings: Any = None, servers: Any = None) -> None:
        self.world = world
        #: The health window reads the programs' own health files, so it is
        #: asked with his settings, not the copy's; it only ever reads them.
        self.health_settings = health_settings if health_settings is not None else getattr(world, "his", None)
        self._goals: dict[str, dict[str, Any]] = {}
        self._goals_lock = threading.Lock()
        self._servers = servers
        self._look: Any = None
        self._story_look: Any = None
        self._unlocks: Any = None
        self._positions: Any = None
        self._parts_lock = threading.RLock()

    # -- the broad look-ups' shared parts (phone 1) --------------------------------

    @property
    def servers(self) -> Any:
        """The game's servers first, Compass's records second - his key from his own settings."""
        with self._parts_lock:
            if self._servers is None:
                from .live import GameServers

                settings = getattr(self.world, "his", None) or self.health_settings
                storage = getattr(settings, "storage", None)
                if storage is not None:
                    self._servers = GameServers.from_settings(settings, logger=getattr(self.world, "log", None))
                else:
                    self._servers = GameServers(key=None, archive_directory="", mode="recorded")
            return self._servers

    @property
    def look(self) -> Any:
        with self._parts_lock:
            if self._look is None:
                from .lookups import LookUps

                self._look = LookUps(self.world, self.servers, questions=self)
        return self._look

    @property
    def positions(self) -> Any:
        """Where each character has stood: Compass's positions, in the copy of his state."""
        if self._positions is None:
            from .positions import Positions

            mine = getattr(self.world, "settings", None) or getattr(self.world, "his", None) or self.health_settings
            state = getattr(getattr(mine, "storage", None), "state_directory", "") or ""
            self._positions = Positions(Path(state) / "positions")
        return self._positions

    @property
    def story_look(self) -> Any:
        if self._story_look is None:
            from .stories import StoryLook

            his = getattr(self.world, "his", None) or self.health_settings
            reference = getattr(getattr(his, "reference", None), "directory", "") or ""
            self._story_look = StoryLook(self.look, reference, self.positions)
        return self._story_look

    @property
    def unlocks(self) -> Any:
        if self._unlocks is None:
            from .unlocks import Unlocks

            self._unlocks = Unlocks(self, self.look, self.story_look)
        return self._unlocks

    # -- the list ------------------------------------------------------------

    def tools(self) -> list[Tool]:
        """Every tool, each taking the optional question in his own words - and the two arguments of paging, in the
        one shared place every tool goes through (block 42, section 3: compass.mcp.paging): each tool answers with
        every row it found, and the page is cut here."""
        from .paging import paging, with_paging

        found = self._nine() + self._broad()
        size = self.rows_per_answer
        for tool in found:
            tool.input_schema = with_paging(with_question(tool.input_schema), size)
            tool.handler = paging(tool.handler, lambda: size)
            tool.description = f"{tool.description.rstrip()} {EVERY_ROW}"
            # The look-ups that ask the game's own servers say so (openWorldHint).
            tool.open_world = tool.name in ASK_THE_GAME
        return found

    @property
    def rows_per_answer(self) -> int:
        """The page: door.rows_per_answer of his settings (gw2api.settings, its default measured to fit)."""
        from gw2api.settings import DEFAULT_ROWS_PER_ANSWER

        settings = self.health_settings if self.health_settings is not None else getattr(self.world, "his", None)
        door = getattr(settings, "door", None)
        return max(1, int(getattr(door, "rows_per_answer", DEFAULT_ROWS_PER_ANSWER) or DEFAULT_ROWS_PER_ANSWER))

    def _broad(self) -> list[Tool]:
        """The broad look-ups of phone 1: few tools, each able to reach a whole part of his account."""
        text = lambda name, what: {name: {"type": "string", "description": what}}          # noqa: E731
        return [
            Tool("account", "Anything about my account",
                 "Reads any area of his Guild Wars 2 account, from the game's servers first and Compass's record when "
                 "they cannot answer: wallet (gold and every currency), materials, bank, shared slots, characters, "
                 "and for every character or one: bags, gear, build, crafting, story steps, hero points, backstory, "
                 "training, recipes; unlocks of every kind (skins, dyes, minis, outfits, gliders, mail carriers, "
                 "finishers, novelties, emotes, titles, mounts, mount skins, jade bots, skiffs, pvp heroes); "
                 "achievements, masteries, mastery points, legendary armory, Wizard's Vault and its listings, trading "
                 "post orders, delivery box, world bosses, map chests, raids, dungeons and daily crafting done today, "
                 "PvP, WvW, guilds, luck, the account itself (expansions, fractal level, WvW rank). 'filter' narrows "
                 "to a name (a currency, an item, an achievement).",
                 {"type": "object", "properties": {
                     **text("area", "which part of the account, e.g. wallet, bank, achievements, gear, skins"),
                     **text("character", "one character's name, for character areas; leave out for every character"),
                     **text("filter", "a name to narrow to, e.g. Karma, Glob of Ectoplasm, Open Skies")},
                  "required": ["area"], "additionalProperties": False},
                 lambda a: self.look.account(_text(a, "area"), str(a.get("character") or ""),
                                             str(a.get("filter") or ""))),
            Tool("find", "Find anything by name",
                 "Finds anything in the game's own lists by name - items, currencies, achievements, masteries and "
                 "their levels, stories and chapters, story seasons, story steps, maps, skins, mounts, mount skins, "
                 "outfits, gliders, minis, titles, novelties, mail carriers, finishers, emotes, jade bots, skiffs, "
                 "dyes, world bosses, map chests, raids, dungeons - to their ids and kinds; names that repeat come "
                 "back as one row per id.",
                 {"type": "object", "properties": {
                     **text("name", "the name or part of it"),
                     **text("kind", "optional: only this kind, e.g. item, achievement, map")},
                  "required": ["name"], "additionalProperties": False},
                 lambda a: self.look.find(_text(a, "name"), str(a.get("kind") or ""))),
            Tool("item", "Everything about one item",
                 "One item, whole: what it is; how many he holds and exactly where (every character, bank, material "
                 "storage, shared slots, worn, the Legendary Armory, the delivery box, his sell listings), from the "
                 "game's servers first; its prices now; its average price over a day, a week, a month and a year with "
                 "the period each really covers; what he paid on average and his trades of it; every way on record to "
                 "get it; what it is used in; which of his projects need it.",
                 {"type": "object", "properties": {**text("item", "the item's name or id, e.g. Glob of Ectoplasm")},
                  "required": ["item"], "additionalProperties": False},
                 lambda a: self.look.item(_text(a, "item"))),
            Tool("trades", "My trading post trades",
                 "His trading post buys and sells, one row per trade, newest first: the game's servers for its last "
                 "90 days, Compass's own record for anything older; its first sentence sums every trade of the range. "
                 "For 'how much did I spend on X' and for anything that adds up, use trades_totals - one line per item "
                 "over every trade; page through these raw rows with start only when the individual trades are "
                 "wanted. Every answer says what it left out. Optional: one item, a list of items, the item type and "
                 "rarity (combined: type Weapon with rarity Exotic is every exotic weapon), one side, how many days "
                 "back - or from and to dates.",
                 {"type": "object", "properties": {
                     "side": {"type": "string", "enum": ["both", "bought", "sold"], "default": "both"},
                     "days": {"type": "integer", "minimum": 1, "maximum": 3650, "default": 30,
                              "description": "how many days back (leave out when from and to are given)"},
                     **text("from", "optional: the first day, YYYY-MM-DD, instead of days"),
                     **text("to", "optional: the last day, YYYY-MM-DD; today when left out"),
                     **TRADE_FILTERS},
                  "additionalProperties": False},
                 lambda a: self.look.trades(a.get("item") or "", str(a.get("side") or "both"), a.get("days"),
                                            str(a.get("from") or ""), str(a.get("to") or ""), a.get("items"),
                                            str(a.get("type") or ""), str(a.get("rarity") or ""))),
            Tool("trades_totals", "My trading post trades added up by item",
                 "His finished trading post buys or sells ADDED UP, one line per item - its name and id, how many "
                 "trades, the quantity, the coins in all and the average each - largest coins first, over EVERY trade "
                 "of the range, with the grand total over every item, which is never paged and is the same sum the "
                 "trades tool's summary says for the same range, side and filters; it says the dates the trades really "
                 "cover and where they came from. The filters are the trades tool's: one item, a list of items, the "
                 "item type and rarity, combined. Use it for 'how much did I spend on X' and for anything that adds up.",
                 {"type": "object", "properties": {
                     "side": {"type": "string", "enum": ["bought", "sold", "both"], "default": "bought"},
                     "days": {"type": "integer", "minimum": 1, "maximum": 3650, "default": 30,
                              "description": "how many days back (leave out when from and to are given)"},
                     **text("from", "optional: the first day, YYYY-MM-DD, instead of days"),
                     **text("to", "optional: the last day, YYYY-MM-DD; today when left out"),
                     **TRADE_FILTERS},
                  "additionalProperties": False},
                 lambda a: self.look.trades_totals(str(a.get("side") or "bought"), a.get("days"),
                                                   str(a.get("from") or ""), str(a.get("to") or ""),
                                                   a.get("item") or "", a.get("items"), str(a.get("type") or ""),
                                                   str(a.get("rarity") or ""))),
            Tool("market", "The market for an item",
                 "An item's market: the price now, the order book (buy orders and sell listings), its average over a "
                 "day, a week, a month and a year, and Compass's recent price history.",
                 {"type": "object", "properties": {**text("item", "the item's name or id")},
                  "required": ["item"], "additionalProperties": False},
                 lambda a: self.look.market(_text(a, "item"))),
            Tool("drops", "My drops",
                 "Compass's drop record, as the Drops tab judges it: for a day or a range of days, and optionally one "
                 "character, one map or one item. Days are YYYY-MM-DD; leave out for today, or with an item for every "
                 "recorded day.",
                 {"type": "object", "properties": {
                     **text("day", "the first day, YYYY-MM-DD; today when left out"),
                     **text("until", "the last day, YYYY-MM-DD"),
                     **text("character", "optional: one character"), **text("map", "optional: one map"),
                     **text("item", "optional: one item's name")},
                  "additionalProperties": False},
                 lambda a: self.look.drops(str(a.get("day") or ""), str(a.get("until") or ""),
                                           str(a.get("character") or ""), str(a.get("map") or ""),
                                           str(a.get("item") or ""))),
            Tool("unlock", "What do I need to unlock this",
                 "What he still needs to unlock a thing - a legendary or any item, a mount, a mastery, a collection, "
                 "an achievement, a skin: the remaining steps in order, what is time-gated (a daily or weekly limit, "
                 "a meta's next start) and when it next opens, what is blocked and what opens it (a story chapter, a "
                 "mastery, a collection step, another mount), and the cost of what is bought. Planned by Compass's "
                 "planner, never saved.",
                 {"type": "object", "properties": {**text("thing", "what to unlock, e.g. Warbringer, griffon mount")},
                  "required": ["thing"], "additionalProperties": False},
                 lambda a: self.unlocks.unlock(_text(a, "thing"))),
            Tool("story", "My story progress",
                 "Story progress per character for every story season: the chapter each character is in, what is "
                 "left and how long the rest takes (GW2 Story Times averages: mission play with every cutscene). For "
                 "Visions of Eternity, which the game does not keep per character, the account's furthest chapter, "
                 "the time to finish (chapters 14-19 estimated from walkthrough videos) and any character Compass has "
                 "seen in a chapter's maps. Leave the season out for every season at once.",
                 {"type": "object", "properties": {
                     **text("season", "e.g. Visions of Eternity, Path of Fire, My Story"),
                     **text("character", "optional: one character")},
                  "additionalProperties": False},
                 lambda a: self.story_look.story(str(a.get("season") or ""), str(a.get("character") or ""))),
            Tool("game_api", "Read any address of the game's API",
                 "Reads any other address of the official Guild Wars 2 API (https://api.guildwars2.com/v2/...), keyed "
                 "or public, read only, for whatever the other tools do not cover - e.g. /v2/account/luck, "
                 "/v2/commerce/listings?ids=19721, /v2/items/81462. His key is added by Compass and never shown.",
                 {"type": "object", "properties": {
                     **text("address", "the address, e.g. /v2/account/dyes or /v2/items?ids=19721"),
                     "parameters": {"type": "object", "description": "optional query parameters",
                                    "additionalProperties": {"type": ["string", "integer"]}}},
                  "required": ["address"], "additionalProperties": False},
                 lambda a: self.look.game_api(_text(a, "address"),
                                              a.get("parameters") if isinstance(a.get("parameters"), Mapping) else None)),
        ]

    def _nine(self) -> list[Tool]:
        return [
            Tool("whats_next_today", "What do I do today",
                 "The Command Center's Do next lines for today, in order, each with why it is now, "
                 "and today's checklist: the game's lists and his own list.",
                 NO_ARGUMENTS, lambda a: self.whats_next_today()),
            Tool("project_status", "How are my projects",
                 "Every project with its priority, how far along it is (steps done of steps), "
                 "what is left to spend and the time left, in the order the Projects screen serves them.",
                 NO_ARGUMENTS, lambda a: self.project_status()),
            Tool("next_steps", "Next steps on a project",
                 "The plan lines of one of his projects in the Projects screen's order: state, kind, "
                 "step, need, have, what it costs to get the rest, time, how/where/who, marked by. "
                 "The spoken part names what the plan waits on and the first three things to do.",
                 {"type": "object", "properties": {
                     "project": {"type": "string", "description": "the project's name, e.g. Conflux"},
                     "count": {"type": "integer", "minimum": 1, "maximum": 400, "default": 10,
                               "description": "how many plan lines to return"}},
                  "required": ["project"], "additionalProperties": False},
                 lambda a: self.next_steps(_text(a, "project"), _count(a, "count", 10, 400))),
            Tool("plan_goal", "Plan a goal that is not a project",
                 "Plans a legendary, collection, skin or item that is not one of his projects, exactly "
                 "as '+ New project' would, and never saves it. A plan that takes more than 30 seconds "
                 "answers at once with a ticket; ask again with the same goal for the plan.",
                 {"type": "object", "properties": {
                     "goal": {"type": "string", "description": "what to plan, e.g. Orrax Manifested"},
                     "count": {"type": "integer", "minimum": 1, "maximum": 400, "default": 10,
                               "description": "how many plan lines to return"}},
                  "required": ["goal"], "additionalProperties": False},
                 lambda a: self.plan_goal(_text(a, "goal"), _count(a, "count", 10, 400))),
            Tool("do_i_hold", "Do I hold this",
                 "How many of an item he holds, by place (bank, material storage, each character, shared "
                 "slots, the Legendary Armory), what is reserved to which project, how many are safe to "
                 "sell, and the newest price with its age.",
                 {"type": "object", "properties": {
                     "item": {"type": "string", "description": "the item's name, e.g. Glob of Ectoplasm"}},
                  "required": ["item"], "additionalProperties": False},
                 lambda a: self.do_i_hold(_text(a, "item"))),
            Tool("where_am_i", "Where am I",
                 "His newest position from the game (character, map, region, how long ago), the timed "
                 "things on that map with their next times, and the pin if there is one; and where each of "
                 "his characters was last seen, from Compass's positions ('character' for one).",
                 {"type": "object", "properties": {
                     "character": {"type": "string", "description": "optional: one character's name"}},
                  "additionalProperties": False},
                 lambda a: self.where_am_i(str(a.get("character") or ""))),
            Tool("market_now", "What is the market doing",
                 "His watch list rows, in the Item tab's words, and the top flips worth doing now, in the "
                 "Market screen's.",
                 {"type": "object", "properties": {
                     "count": {"type": "integer", "minimum": 1, "maximum": 50, "default": 5,
                               "description": "how many flips to return"}},
                  "additionalProperties": False},
                 lambda a: self.market_now(_count(a, "count", 5, 50))),
            Tool("health", "Is Compass working",
                 "The health window's rows in words: every program, the data ages, the game build, the "
                 "reference data, the drop feed, and the door the phone comes in by.",
                 NO_ARGUMENTS, lambda a: self.health()),
            Tool("about_item", "Tell me about an item",
                 "What the Item screen says: prices and their age, what his stock is worth now, what he "
                 "paid on average, the first three ways to get more, and where he got it (the drops record).",
                 {"type": "object", "properties": {
                     "item": {"type": "string", "description": "the item's name, e.g. Mystic Coin"}},
                  "required": ["item"], "additionalProperties": False},
                 lambda a: self.about_item(_text(a, "item"))),
        ]

    # -- shared ------------------------------------------------------------------

    def _not_loaded(self) -> dict[str, Any] | None:
        """The answer while the data is still loading, or None once it has."""
        world = self.world
        world.wait_ready(WAIT_FOR_DATA)
        if world.loaded:
            return None
        if world.error:
            return answer([f"Compass could not read its data: {world.error}",
                           "Ask again in a few minutes; the health question says whether the programs are running"],
                          [], {})
        stage = getattr(world.state, "stage", "") or "starting"
        return answer([f"Compass is still loading its data, {stage}", "Ask again in a minute"], [], {})

    def _plans(self) -> Any:
        return self.world.plans_when_ready(WAIT_FOR_PLANS)

    def _still_planning(self, what: str) -> dict[str, Any]:
        state = self.world.state
        _, on = state.building_plans() if hasattr(state, "building_plans") else (False, "")
        seconds = state.plan_seconds() if hasattr(state, "plan_seconds") else None
        how_long = f"; the last time it took about {round(seconds)} seconds" if seconds else ""
        on_words = f", now on {on}" if on else ""
        return answer([f"Compass is still working out the plans{on_words}{how_long}",
                       f"Ask again in a minute for {what}"], [], {})

    def _account_age(self, now: _dt.datetime) -> str:
        try:
            return str(self.world.state.account_read(now).get("age") or "not recorded")
        except Exception:                                          # noqa: BLE001 - an age is never a failure
            return "not recorded"

    def _find_item(self, text: str) -> tuple[Any, dict[str, Any] | None]:
        """The one item a name means, or the answer that says it means none or several - every match counted and
        listed, the rows through the shared page (block 43, section 1(d); his 243: "30 items match Mystic" where 121
        did)."""
        from ..server import search

        graph, _ = self.world.state.snapshot()
        found = search(graph, text, limit=None)
        exact = [m for m in found if m["exact"]]
        if len(exact) > 1:
            held = [m for m in exact if (m.get("held") or 0) > 0]
            exact = held if len(held) == 1 else exact
        pick = exact if exact else found
        if len(pick) == 1:
            return graph.reference.items[int(pick[0]["id"])], None
        if not pick:
            return None, answer([f"Compass knows no item called {text}"], [], {})
        rows = [{"section": "choices", "item_id": m["id"], "item": m["name"], "rarity": m["rarity"],
                 "type": m["type"], "held": m.get("held")} for m in pick]
        names = [f"{m['name']} ({m['rarity']} {m['type']})".replace("( ", "(") for m in pick[:3]]
        return None, answer([f"{len(pick):,} items match {text}", f"The first are {words.listed(names)}",
                             "Ask again with the full name"], rows, {}, choices=len(pick))

    # -- whats_next_today ---------------------------------------------------------

    def whats_next_today(self) -> dict[str, Any]:
        waiting = self._not_loaded()
        if waiting:
            return waiting
        self._plans()
        state = self.world.state
        now = _now()
        screen = state.command_center()
        do_next = screen.get("do_next") or {}
        actions = list(do_next.get("actions") or [])
        from ..screens.command import SHOWN

        shown = actions[:SHOWN]
        rows: list[dict[str, Any]] = []
        for action in shown:
            rows.append({"section": "do next", "number": action.get("number"),
                         "project": action.get("project"), "priority": action.get("priority"),
                         "what": action.get("what"), "time": action.get("time"),
                         "where": action.get("where"), "waypoints": action.get("waypoints") or [],
                         "cost": action.get("cost"), "why": action.get("why"),
                         "marked": action.get("marked")})
        checklist = screen.get("checklist") or {}
        for row in checklist.get("rows") or []:
            rows.append({"section": "checklist", "list": "the game's lists", "name": row.get("name"),
                         "state": row.get("state"), "detail": row.get("detail")})
        for row in checklist.get("yours") or []:
            rows.append({"section": "checklist", "list": "your list", **{k: v for k, v in row.items()
                                                                          if isinstance(v, (str, int, float, bool))}})
        # The Appointments box's rows, as the box says them (block 40, section 3): the game's tasks and his own
        # rows are there now, "all in one place".
        rows.extend(_appointment_rows(screen.get("appointments") or {}))
        account_age = self._account_age(now)
        # The plans' prices age, as the Command Center gives it (block 34, section 10c): while the plans are
        # read, or a currency they pay in is being worked out, the words that say so - never a stamp that is
        # fresher than the truth.
        from ..screens.ages import BEING_WORKED_OUT

        worked_out = bool(screen.get("reading")) or state.pricing_now()
        read = {"account": account_age, "plans_prices": BEING_WORKED_OUT if worked_out else state.prices_behind_the_plans(
            state.snapshot()[0], (state.plans_ready() or {}).get("plans") or {})}
        if screen.get("reading"):
            spoken = ["Compass is still working out the plans, so Do next is not ready yet",
                      *_checklist_sentences(checklist), f"Your account was read {account_age}",
                      "Ask again in a minute for Do next"]
            return answer(spoken, rows, read, reading=True)
        if not shown:
            spoken = ["Do next is empty: none of your projects has a step to do today",
                      *_checklist_sentences(checklist), f"Your account was read {account_age}"]
            return answer(spoken, rows, read)
        first = shown[0]
        spoken = [f"Do next has {len(actions):,} lines, {len(shown)} shown",
                  f"First, for {first.get('project')}: {first.get('what')}, because {first.get('why')}"]
        if len(shown) > 1:
            spoken.append("Then " + words.listed([f"{_one_thing(a.get('what'))} for {a.get('project')}"
                                                  for a in shown[1:3]]))
        if len(shown) > 3:
            spoken.append(f"After that, {words.listed([_one_thing(a.get('what')) for a in shown[3:6]])}")
        spoken.extend(_checklist_sentences(checklist))
        spoken.append(f"Your account was read {account_age}")
        return answer(spoken, rows, read, shown=len(shown), in_all=len(actions))

    # -- project_status ---------------------------------------------------------------

    def _projects_view(self, built: Mapping[str, Any], open_name: str = "") -> Any:
        from ..screens import projects as projects_screen

        state = self.world.state
        graph, _ = state.snapshot()
        return projects_screen.build(built["store"], built["plans"], built["reservations"], built["overlaps"],
                                     open_name=open_name, data=state.requirements(), account=graph.account,
                                     currencies=graph.reference.currencies,
                                     prices_from=state.prices_behind_the_plans(graph, built["plans"]),
                                     now=_now(), pricing=state.pricing_now())

    def project_status(self) -> dict[str, Any]:
        waiting = self._not_loaded()
        if waiting:
            return waiting
        built = self._plans()
        if built is None:
            return self._still_planning("your projects")
        state = self.world.state
        graph, _ = state.snapshot()
        view = self._projects_view(built)
        prices = state.prices_behind_the_plans(graph, built["plans"])
        rows: list[dict[str, Any]] = []
        active: list[str] = []
        finished: list[str] = []
        from ..screens.projects import his_day

        for tab in list(view.tabs) + list(view.folded):
            plan = built["plans"].get(tab["name"])
            summary = plan.summary if plan is not None else None
            row = {"section": "project", "project": tab["name"], "priority": tab["priority"],
                   "done": tab["done"], "finished_at": his_day(tab["done_at"]),
                   "progress": summary.progress_text() if summary else "not worked out",
                   "steps_done": summary.steps_done if summary else None,
                   "steps_total": summary.steps_total if summary else None,
                   "left_to_spend": summary.spend_text() if summary else "not worked out",
                   "left_to_spend_copper": summary.left_to_spend if summary else None,
                   # The note's two counts, apart (block 53, section 1(b)): the note under the table, the box's
                   # grey line and the two other plan answers say them apart since block 52.
                   "steps_paid_in_other_currency": summary.left_to_spend_other if summary else None,
                   "steps_not_priced": summary.left_to_spend_not_priced if summary else None,
                   "time_left": summary.time_text() if summary else "not worked out"}
            rows.append(row)
            if tab["done"]:
                finished.append(tab["name"])
            elif summary is not None:
                spend = (f"about {words.gold(summary.left_to_spend)} left to spend"
                         if summary.left_to_spend else
                         "nothing left to spend" if summary.left_to_spend == 0 else "the cost not priced")
                active.append(f"{tab['name']}, {tab['priority']}: {summary.steps_done:,} of "
                              f"{summary.steps_total:,} steps, {spend}, time left {summary.time_text()}")
        from ..screens.ages import when

        spoken = [f"You have {_counted(len(active), 'project')} under way and {len(finished):,} finished"]
        spoken.extend(active[:3])
        if len(active) > 3:
            spoken.append(f"And {len(active) - 3:,} more under way")
        if finished:
            spoken.append(f"Finished: {words.listed(finished)}")
        spoken.append(_prices_sentence(when(prices)))
        return answer(spoken[:6], rows, {"prices": when(prices), "account": self._account_age(_now())})

    # -- next_steps ----------------------------------------------------------------------

    def _project_named(self, store: Any, text: str) -> tuple[Any, dict[str, Any] | None]:
        wanted = text.strip().lower()
        everything = list(store.active) + list(store.finished)
        exact = [p for p in everything if p.name.lower() == wanted]
        some = exact or [p for p in everything if wanted in p.name.lower()]
        if len(some) == 1:
            return some[0], None
        names = [p.name for p in everything]
        if not some:
            return None, answer([f"There is no project called {text}",
                                 f"Your projects are {words.listed(names, most=3)}"],
                                [{"section": "project", "project": n} for n in names], {})
        return None, answer([f"{len(some)} projects match {text}: {words.listed([p.name for p in some])}",
                             "Ask again with the full name"],
                            [{"section": "project", "project": p.name} for p in some], {})

    def next_steps(self, project: str, count: int = 10) -> dict[str, Any]:
        waiting = self._not_loaded()
        if waiting:
            return waiting
        built = self._plans()
        if built is None:
            return self._still_planning(f"the plan for {project}")
        found, problem = self._project_named(built["store"], project)
        if problem:
            return problem
        plan = built["plans"].get(found.name)
        if plan is None:
            return answer([f"{found.name} has no plan worked out yet", "Ask again in a minute"], [], {})
        return self._plan_answer(found.name, plan, self._projects_view(built, found.name), count,
                                 prices=self.world.state.prices_behind_the_plans(
                                     self.world.state.snapshot()[0], built["plans"]))

    def _plan_answer(self, name: str, plan: Any, view: Any, count: int, *, prices: str,
                     opening: str = "", **more: Any) -> dict[str, Any]:
        from ..projects.plan import DONE
        from ..screens.ages import when

        lines = list(view.lines)
        rows = [_plan_row(line) for line in lines[:count]]
        summary = plan.summary
        spend = (f"about {words.gold(summary.left_to_spend)} left to spend" if summary.left_to_spend
                 else "nothing left to spend" if summary.left_to_spend == 0 else "the cost not priced")
        # The note's two counts in its words, as the box says them (block 52, section 2): "with 4 steps not
        # priced" called steps paid in Pinch of Stardust, lanterns and Research Note not priced.
        unpriced = f"; {summary.unpriced_words()}" if summary.unpriced_words() else ""
        spoken = [opening] if opening else []
        spoken.append(f"{name}: {summary.steps_done:,} of {summary.steps_total:,} steps done, "
                      f"{spend}{unpriced}")
        spoken.append(gate_words(plan))
        todo = [line for line in lines if line.get("state") != DONE and not line.get("heading")]
        if todo:
            spoken.append("The first things to do: " + words.listed([_doing(line) for line in todo[:3]]))
        else:
            spoken.append("Every step is done")
        spoken.append(_prices_sentence(when(prices)))
        return answer(spoken, rows, {"prices": when(prices), "account": self._account_age(_now())},
                      project=name, steps_done=summary.steps_done, steps_total=summary.steps_total,
                      lines_in_plan=len(lines), gate=gate_words(plan), **more)

    # -- plan_goal ---------------------------------------------------------------------------

    def plan_goal(self, goal: str, count: int = 10) -> dict[str, Any]:
        waiting = self._not_loaded()
        if waiting:
            return waiting
        worked = self.plan_of(goal)
        if worked.get("answer") is not None:
            return worked["answer"]
        if worked.get("project"):
            answered = self.next_steps(worked["name"], count)
            answered["spoken"] = words.speak([f"{worked['name']} is already one of your projects"]
                                             + words.sentences(answered["spoken"])[:5])
            return answered
        return self._plan_answer(worked["name"], worked["plan"], worked["view"], count, prices=worked["prices"],
                                 opening=f"This is a plan for {worked['name']}, which is not one of your "
                                         f"projects and was not saved",
                                 ticket=worked["ticket"], planned_at=worked["planned_at"])

    def plan_of(self, goal: str) -> dict[str, Any]:
        """The plan of a goal - one of his projects, or planned beside them the way
        "+ New project" would and never saved.  ``{"answer": ...}`` when there is no plan
        to give yet (a ticket, a name that matches nothing or several, a failure)."""
        state = self.world.state
        match, problem = self._goal_named(goal)
        if problem:
            return {"answer": problem}
        store = state.project_store()
        for project in list(store.active) + list(store.finished):
            same = (project.key == _goal_key(match)) or project.name.lower() == match["name"].lower()
            if same:
                built = self._plans()
                if built is None:
                    return {"answer": self._still_planning(f"the plan for {project.name}")}
                plan = built["plans"].get(project.name)
                if plan is None:
                    return {"answer": answer([f"{project.name} has no plan worked out yet", "Ask again in a minute"],
                                             [], {})}
                graph = state.snapshot()[0]
                return {"name": project.name, "plan": plan, "view": self._projects_view(built, project.name),
                        "prices": state.prices_behind_the_plans(graph, built["plans"]), "project": True,
                        "ticket": "", "planned_at": ""}
        key = _goal_key(match)
        ticket = "plan-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]
        with self._goals_lock:
            job = self._goals.get(key)
            fresh = job is not None and job.get("done") and not job.get("error") and \
                (time.monotonic() - job["finished"]) < GOAL_PLAN_KEPT_MINUTES * 60
            start = job is None or (job.get("done") and not fresh)
            if start:
                job = {"ticket": ticket, "goal": match["name"], "match": match, "done": False,
                       "started": time.monotonic(), "started_at": _now().isoformat()}
                self._goals[key] = job
                threading.Thread(target=self._work_out_goal, args=(job,), name="compass-plan-goal",
                                 daemon=True).start()
        deadline = job["started"] + PLAN_GOAL_SECONDS
        while not job.get("done") and time.monotonic() < deadline:
            time.sleep(0.25)
        if not job.get("done"):
            return {"answer": answer([f"Compass is planning {match['name']}", "Ask again in a minute for the plan"],
                                     [{"section": "ticket", "ticket": ticket, "goal": match["name"],
                                       "started_at": job["started_at"]}],
                                     {}, ticket=ticket, planning=True)}
        if job.get("error"):
            with self._goals_lock:
                self._goals.pop(key, None)
            return {"answer": answer([f"Compass could not plan {match['name']}: {job['error']}"], [], {},
                                     ticket=ticket)}
        return {"name": match["name"], "plan": job["plan"], "view": job["view"], "prices": job["prices"],
                "ticket": ticket, "planned_at": job["finished_at"]}

    def _goal_named(self, text: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
        from ..projects import matches

        state = self.world.state
        graph, _ = state.snapshot()
        # Every match, counted and listed through the shared page (block 43, section 1(d)), as _find_item.
        found = matches(text, items=graph.reference.items, achievements=state.achievements(), limit=None)
        wanted = text.strip().lower()
        try:
            skins = state.skin_names()
        except Exception:                                          # noqa: BLE001 - skins are one kind of goal
            skins = {}
        for name, skin_id in skins.items():
            if wanted in str(name).lower():
                found.append({"kind": "skin", "name": str(name), "skin_id": int(skin_id), "rarity": "",
                              "type": "skin", "exact": str(name).lower() == wanted})
        exact = [m for m in found if m["exact"]]
        if len(exact) > 1:
            # One name, several things: the item wins over its skin, as the
            # screen's type-ahead lists the item first.
            items = [m for m in exact if m["kind"] == "item"]
            exact = items[:1] if len(items) == 1 else exact
        pick = exact if exact else found
        if len(pick) == 1:
            return pick[0], None
        if not pick:
            return {}, answer([f"Compass knows no item, collection, achievement or skin called {text}"], [], {})
        rows = [{"section": "choices", **{k: v for k, v in m.items() if k != "exact"}} for m in pick]
        return {}, answer([f"{len(pick):,} things match {text}",
                           f"The first are {words.listed([_choice(m) for m in pick[:3]])}",
                           "Ask again with the full name"], rows, {}, choices=len(pick))

    def _work_out_goal(self, job: dict[str, Any]) -> None:
        """Plan the goal beside his projects, the way "+ New project" would, and keep none of it.

        The projects are read from the copy of his state, the goal is added to
        that store in memory, and every plan is worked out together - so the
        goal's plan is served after his projects exactly as it would be if he
        had added it.  The store is never saved.
        """
        from ..projects import EarnedTable, Project
        from ..projects import overlaps as project_overlaps, plan_all, what_he_holds
        from ..screens import projects as projects_screen

        state = self.world.state
        try:
            graph, _ = state.snapshot()
            store = state.project_store()
            match = job["match"]
            goal = Project(name=match["name"], kind=match["kind"],
                           item_id=match.get("item_id"), achievement_id=match.get("achievement_id"),
                           skin_id=match.get("skin_id"))
            store.add(goal)
            earned = EarnedTable.load(state.settings.storage.state_directory)
            with state._engine_lock:                                       # one cost walk at a time
                from compass.recipes import forged_at

                forged = forged_at(state.settings.storage.state_directory)
                plans, reservations = plan_all(store, graph=graph, earned=earned, forged=forged,
                                               data=state.requirements(),
                                               achievements=state.achievements(),
                                               index=state.project_index(earned),
                                               acquisition_text=state.acquisition_text(),
                                               masteries=state.masteries(), events=state.events(),
                                               event_facts=state.event_facts(), seen=state.seen_today())
            shared = project_overlaps(plans, reservations, owned=what_he_holds(graph))
            prices = state.prices_behind_the_plans(graph, plans)
            view = projects_screen.build(store, plans, reservations, shared, open_name=goal.name,
                                         data=state.requirements(), account=graph.account,
                                         currencies=graph.reference.currencies, prices_from=prices,
                                         now=_now(), pricing=state.pricing_now())
            job.update(plan=plans[goal.name], view=view, prices=prices)
            # ...and what this goal pays in goes through the same pass behind the screen as his projects' plans
            # (block 53, section 1(a)): checked against the prices in hand, worked out again where they moved -
            # never in front of the answer.  The phone's unlock answers of 7 October 14:25 (Obsidian Light Crown,
            # Mantle, Gloves, Shoes) said "prices from 00:25, 26.6 days ago": the rates file's own 11 September
            # stamp of currencies no project of his pays in, which no pass ever looked at.
            if hasattr(state, "_price_the_plans_later"):
                state._price_the_plans_later(graph, list(plans.values()))
        except Exception as exc:  # noqa: BLE001 - the next question says so
            job["error"] = str(exc)
        finally:
            job["finished"] = time.monotonic()
            job["finished_at"] = _now().isoformat()
            job["done"] = True

    # -- do_i_hold ------------------------------------------------------------------------

    def do_i_hold(self, text: str) -> dict[str, Any]:
        waiting = self._not_loaded()
        if waiting:
            return waiting
        item, problem = self._find_item(text)
        if problem:
            return problem
        self._plans()
        from ..account import ON_ITS_WAY
        from ..position import CostBasis, fifo
        from ..server import freshness, position_payload

        state = self.world.state
        graph, ledger = state.snapshot()
        now = _now()
        account = graph.account
        if account is None or not account.loaded:
            return answer([f"Compass has no record of your account yet, so it cannot say how many "
                           f"{item.name} you hold"], [], {"account": "not recorded"})
        held = account.owned(item.id)
        transactions = ledger.transactions(item.id)
        held_total = held + ledger.listed(item.id) + ledger.in_delivery(item.id)
        basis = fifo(transactions, held_now=held_total) if (transactions or held_total) else CostBasis()
        reservations = state.reservations()
        tab = position_payload(graph, ledger, item, basis, holdback=state.holdbacks().get(str(item.id)),
                               reservations=reservations, material_ids=state.material_ids, now=now)
        armory = account.in_armory(item.id)
        rows = [{"section": "place", **place} for place in tab["places"]]
        rows.append({"section": "place", "place": "the Legendary Armory", "count": armory,
                     "note": "" if armory else "none there"})
        committed = tab["committed"]
        for name in committed.get("reserved_names") or []:
            rows.append({"section": "reserved", **name})
        price = graph.market.prices.get(item.id)
        ok, reason = graph.tradable(item)
        ages = freshness(graph, now)
        from ..server import _age_text

        prices_age = _age_text(ages.get("prices_minutes"))
        rows.append({"section": "price", "item_id": item.id, "item": item.name,
                     "buy": price.buy_price if price else None, "sell": price.sell_price if price else None,
                     "read": prices_age if price else "", "tradable": ok,
                     "note": "" if price else (reason if not ok else "no price on record")})
        holdings_age = tab.get("holdings_age") or self._account_age(now)
        counted = [p for p in tab["places"] if (p.get("count") or 0) > 0 and p.get("kind") != "folded"]
        # Units on their way to the bank or storage (block 55, section 1) are said as their own place's words.
        where = [f"{p['count']:,} in {p['place']}" if p["place"] in ("material storage", "bank",
                                                                       "shared inventory slots")
                 else f"{p['count']:,} {ON_ITS_WAY}" if p["place"] == ON_ITS_WAY
                 else f"{p['count']:,} on {p['place']}" for p in counted
                 if not str(p["place"]).startswith(("on the trading post", "in the delivery box"))]
        if armory:
            where.append(f"{armory:,} in the Legendary Armory")
        total = held + armory if armory and not account.owned(item.id) else held
        spoken = [f"You hold {total:,} {item.name}, read {holdings_age}" if total
                  else f"You hold no {item.name}, read {holdings_age}"]
        if where:
            spoken.append(words.listed(where))
        unread = [p["place"] for p in tab["places"] if p.get("count") is None]
        if unread:
            spoken.append(f"Not read lately: {words.listed(unread)}")
        if tab.get("committed"):
            reserved = committed.get("reserved") or 0
            if reservations is None:
                spoken.append("The plans are still being worked out, so what is reserved is not known yet")
            elif reserved:
                spoken.append(f"{reserved:,} are reserved: {committed.get('reserved_note')}")
            else:
                spoken.append("None are reserved to a project")
            if reservations is not None and total:
                spoken.append(f"{committed.get('safe_to_sell') or 0:,} are safe to sell")
        if price is not None:
            spoken.append(f"The trading post pays {words.gold(price.buy_price)} each into buy orders and "
                          f"lists at {words.gold(price.sell_price)}, prices from {prices_age}")
        elif not ok:
            spoken.append(f"It cannot be sold on the trading post: {reason}")
        else:
            spoken.append("There is no trading post price on record for it")
        return answer(spoken[:6], rows, {"holdings": holdings_age, "prices": prices_age},
                      item=item.name, item_id=item.id, held=total,
                      reserved=committed.get("reserved"), safe_to_sell=committed.get("safe_to_sell"))

    # -- where_am_i -------------------------------------------------------------------------

    def where_am_i(self, character: str = "") -> dict[str, Any]:
        """Read without the resident item data: a position needs only the map data.

        Every character's last position on record follows, from Compass's
        positions; ``character`` narrows the answer to one of them (phone 1, 2g).
        """
        if character:
            return self._where_is(character)
        said = self._where_am_i()
        rows = list(said.get("rows") or [])
        rows.extend(self._last_seen_rows())
        rows.extend(self._sessions_rows())
        said["rows"] = rows
        return said

    def _sessions_rows(self) -> list[dict[str, Any]]:
        """The game's sessions on each PC (opened, closed, changed character), newest first, from Compass's own file:
        the newest ten, the first row saying so - "the 10 newest of 68 game sessions" (block 43, section 1(f))."""
        from ..records import KINDS, read_payload, records_in

        state_dir = getattr(getattr(getattr(self.world, "settings", None), "storage", None), "state_directory", "")
        path = KINDS["game-sessions"].path(state_dir) if state_dir else None
        if path is None or not path.is_file():
            return []
        lines = sorted(records_in(read_payload(path, "game-sessions"), "game-sessions").values(),
                       key=lambda r: str(r.get("at") or ""), reverse=True)
        if not lines:
            return []
        shown = [{"section": "game session", "shown": words.shown_of(NEWEST_SESSIONS, len(lines), "game session",
                                                                     "game sessions", "newest")}]
        return shown + [{"section": "game session", "kind": r.get("kind"), "machine": r.get("machine"),
                         "at": r.get("at"), "character": r.get("character"), "map_id": r.get("map_id"),
                         "because": r.get("because") or ""}
                        for r in lines[:NEWEST_SESSIONS]]

    def _last_seen_rows(self, only: str = "") -> list[dict[str, Any]]:
        from .names import plain_key

        positions = self.positions
        names = self.look.names
        rows = []
        for last in positions.last_of_each():
            if only and plain_key(only) not in plain_key(last["character"]):
                continue
            rows.append({"section": "last seen", "character": last["character"], "map_id": last["map_id"],
                         "map": names.name("map", last["map_id"], f"map {last['map_id']}"),
                         "last_seen": last["last_seen"]})
        return rows

    def _where_is(self, character: str) -> dict[str, Any]:
        rows = self._last_seen_rows(character)
        if not rows:
            return answer([f"Compass has no position of a character called {character} on record"], [], {})
        first = rows[0]
        now = _now()
        return answer([f"{first['character']} was last seen on {first['map']}, {_ago(first['last_seen'], now)}",
                       "From Compass's positions, which arrive only while he plays"], rows,
                      {"position": first["last_seen"]}, character=first["character"])

    def _where_am_i(self) -> dict[str, Any]:
        """The newest position, the timed things on its map, and the pin."""
        from ..maps import maps_on_disk, which_map
        from ..maps.position import GONE_SECONDS
        from ..screens import map as screen
        from ..server import _name_of

        world = self.world
        world.copy.top_up("positions", "maps", "window")
        state = world.state
        now = _now()
        maps = maps_on_disk(str(state.settings.reference.directory))
        position = state.position()
        pin = state.map_pin()
        found, why, note = which_map(maps, position=position, pin=pin, chosen=None,
                                     drop=state._last_drop(), now=now)
        this = screen.this_map(found, why, note)
        card = screen.position_card(position, found, now, on_map=_name_of(maps, position))
        timed = screen.timed_card(state.timed_on(found, now))
        pinned = screen.pin_card(pin, found)
        rows: list[dict[str, Any]] = []
        if position is None:
            spoken = ["No position has arrived from the playing PC yet, so Compass cannot say where you are"]
            if found is not None:
                spoken.append(f"The map shown is {this['name']}, {why}")
        else:
            ago = position.seconds_since(now)
            from ..maps.position import map_words

            on_map = map_words(_name_of(maps, position), position.map_id)
            region = found.region if (found is not None and found.id == position.map_id) else ""
            who = position.character or position.machine or "Someone"
            age = _seconds_words(ago)
            machine = f", from {position.machine}" if position.machine else ""
            if ago is not None and ago >= GONE_SECONDS:
                spoken = [f"The last position Compass received: {who} on {on_map}"
                          f"{', ' + region if region else ''}{machine}, {age}"]
            else:
                spoken = [f"{who} is on {on_map}{', ' + region if region else ''}{machine}, heard {age}"]
            rows.append({"section": "position", "character": position.character, "machine": position.machine,
                         "map_id": position.map_id, "map": on_map, "region": region,
                         "seconds_ago": round(ago, 1) if ago is not None else None,
                         "line": card.get("line"), "arrived_at": position.arrived_at})
        for row in timed["rows"]:
            rows.append({"section": "timed", **row})
        if found is not None:
            if timed["rows"]:
                spoken.append(f"Timed on {found.name}: " + words.listed([
                    f"{r.get('name') or r.get('what') or r.get('event')} {_next_words(r)}".strip()
                    for r in timed["rows"][:3]]))
            else:
                spoken.append(f"Nothing timed starts on {found.name}")
        rows.append({"section": "map", "line": this["line"], "name": this["name"], "region": this["region"],
                     "why": this["why"]})
        if pin:
            rows.append({"section": "pin", "name": pinned.get("name"), "map": pinned.get("map_name"),
                         "chat_link": pinned.get("chat_link")})
            spoken.append(f"The pin is on {pinned.get('name')}"
                          f"{', on ' + str(pinned.get('map_name')) if pinned.get('map_name') else ''}")
        else:
            spoken.append("There is no pin")
        return answer(spoken, rows, {"position": card.get("line")})

    # -- market_now -------------------------------------------------------------------------

    def market_now(self, count: int = 5) -> dict[str, Any]:
        waiting = self._not_loaded()
        if waiting:
            return waiting
        state = self.world.state
        deadline = time.monotonic() + WAIT_FOR_DATA
        screen = state.market_screen()
        while any(b.get("working") for b in screen["boxes"]) and time.monotonic() < deadline:
            time.sleep(0.5)
            screen = state.market_screen()
        boxes = {b["key"]: b for b in screen["boxes"]}
        flips = boxes.get("flips") or {}
        # His watch list lives on the Item tab since block 34 (section 5): its rows, as that tab has them.
        watch = state.watch_list_screen()
        rows: list[dict[str, Any]] = []
        for row in watch.get("rows") or []:
            rows.append({"section": "watch", **{k: row.get(k) for k in (
                "item", "item_id", "condition", "now", "since", "decides", "read", "met", "on")}})
        flip_rows = list(flips.get("rows") or [])
        for row in flip_rows[:count]:
            rows.append({"section": "flip", **{k: row.get(k) for k in (
                "item", "item_id", "buy", "sell", "each", "each_note", "aday", "could", "tied", "read")}})
        spoken = []
        real = list(watch.get("rows") or [])
        if not real:
            spoken.append("Your watch list is empty")
        else:
            met = [r for r in real if r.get("met")]
            spoken.append(f"Your watch list has {_counted(len(real), 'item')}, {len(met):,} met")
            if met:
                spoken.append("Met: " + words.listed([str(r.get("item")) for r in met]))
        if flips.get("working"):
            spoken.append("The flips list is still being worked out; ask again in a minute")
        elif not flip_rows:
            spoken.append(words.plain(flips.get("empty") or "Nothing is worth flipping right now").split(".")[0])
        else:
            spoken.append(f"Worth flipping now: " + words.listed([
                f"{r.get('item')} at about {words.gold(r.get('each'))} each" for r in flip_rows[:3]]))
        spoken.append(f"Prices from {_clock(screen.get('prices_at'))}, {screen.get('prices_read')}; the full "
                      f"book from {_clock(screen.get('book_at'))}")
        return answer(spoken, rows, {"prices": screen.get("prices_read"), "book": screen.get("book_read")},
                      flips_in_all=len(flip_rows))

    # -- health ------------------------------------------------------------------------------

    def health(self) -> dict[str, Any]:
        from ..health import picture

        found = picture(self.health_settings, fresh=True)
        rows: list[dict[str, Any]] = []
        for row in found.get("programs") or []:
            rows.append({"section": "program", **{k: row.get(k) for k in ("name", "chip", "saying", "notes", "problem")}})
        for cell in found.get("data") or []:
            rows.append({"section": "data", **{k: cell.get(k) for k in ("label", "value", "detail", "problem")}})
        for row in found.get("drops") or []:
            rows.append({"section": "drops", **{k: row.get(k) for k in ("name", "chip", "saying", "notes", "problem")}})
        header = str(found.get("header") or "")
        problems = [r for r in rows if r.get("problem")]
        spoken = [f"On {found.get('machine')} at {found.get('clock')}: {header}"]
        if problems:
            # The programs by name in one sentence, the first one's own words in the
            # next: every report carries commas of its own, and several of them in one
            # list broke the rule for listening - the whole answer was refused (phone 1).
            names = [str(r.get("name") or r.get("label")) for r in problems]
            spoken.append(f"Not right: {words.listed(names)}")
            first = problems[0]
            spoken.append(f"{first.get('name') or first.get('label')} {first.get('chip') or ''}: "
                          f"{first.get('saying') or first.get('value')}".replace("  ", " "))
        cells = {c["key"]: c for c in found.get("data") or []}
        ages = [f"{c['label'].lower()} {c['value']}" for key, c in cells.items() if key in ("account", "prices")]
        if ages:
            spoken.append(f"Ages: {words.listed(ages)}")
        if "reference" in cells:
            spoken.append(f"Reference data: {cells['reference']['value']}; game build "
                          f"{cells['build']['value']}, {cells['build']['detail']}" if "build" in cells
                          else f"Reference data: {cells['reference']['value']}")
        recording = next((r for r in found.get("drops") or [] if r.get("key") == "recording"), None)
        if recording is not None:
            spoken.append(f"Drops: {str(recording.get('saying')).split(' · ')[0]}")
        door = next((r for r in found.get("programs") or [] if r.get("key") == "door"), None)
        if door is not None:
            spoken.append(f"The door: {door.get('saying')}")
        return answer([s for s in spoken if s][:6], rows, {"at": found.get("at")}, header=header)

    # -- about_item ---------------------------------------------------------------------------

    def about_item(self, text: str) -> dict[str, Any]:
        waiting = self._not_loaded()
        if waiting:
            return waiting
        item, problem = self._find_item(text)
        if problem:
            return problem
        from ..server import item_payload, item_payload_quantity

        state = self.world.state
        graph, ledger = state.snapshot()
        now = _now()
        found = item_payload(graph, ledger, state.series, item, quantity=None, now=now,
                             checked=state.checked(item.id), plans_reading=state.reservations() is None,
                             holdback=state.holdbacks().get(str(item.id)), material_ids=state.material_ids,
                             reservations=state.reservations(), archive=state.reader().archive)
        tiles, fresh = found["tiles"], found["freshness"]
        rows: list[dict[str, Any]] = []
        price = tiles.get("price")
        rows.append({"section": "price", "buy": price.get("buy") if price else None,
                     "sell": price.get("sell") if price else None,
                     "wanted": price.get("wanted") if price else None,
                     "listed": price.get("listed") if price else None, "read": fresh.get("prices_text"),
                     "tradable": found["item"]["tradable"], "note": "" if price else found["item"]["tradable_reason"]})
        rows.append({"section": "position", "hold": tiles.get("hold"), "worth": tiles.get("worth"),
                     "worth_note": tiles.get("worth_note"), "average_cost": tiles.get("average_cost"),
                     "average_note": tiles.get("average_note"), "up_or_down": tiles.get("up_or_down"),
                     "up_or_down_note": tiles.get("up_or_down_note"), "read": fresh.get("holdings_text")})
        quantity = item_payload_quantity(graph, state, item)
        deadline = time.monotonic() + WAIT_FOR_DATA
        more = state.getmore(item.id, quantity)
        while more.get("working") and time.monotonic() < deadline:
            time.sleep(0.5)
            more = state.getmore(item.id, quantity)
        ways = _ways(more)
        # Summaries that say how much they hold (block 43, section 1(f); his 246): "3 of 12 ways".
        if ways:
            rows.append({"section": "get more", "shown": words.shown_of(ABOUT_WAYS, len(ways), "way", "ways")})
        for way in ways[:ABOUT_WAYS]:
            rows.append({"section": "get more", **way})
        got = found.get("where_you_got_it") or {}
        drops = list(got.get("rows") or [])
        if drops:
            rows.append({"section": "where you got it", "shown": words.shown_of(ABOUT_DROPS, len(drops), "drop",
                                                                                "drops", "newest")})
        for row in drops[:ABOUT_DROPS]:
            rows.append({"section": "where you got it", **{k: row.get(k) for k in (
                "when", "character", "map", "from", "quantity", "worth")}})
        spoken = []
        if price:
            spoken.append(f"{item.name}: buy orders pay {words.gold(price.get('buy'))}, listings start at "
                          f"{words.gold(price.get('sell'))}, prices from {fresh.get('prices_text')}")
        else:
            spoken.append(f"{item.name} has no trading post price on record: "
                          f"{found['item']['tradable_reason']}")
        if tiles.get("hold"):
            worth = (f", worth about {words.gold(tiles['worth'])} sold into buy orders"
                     if tiles.get("worth") is not None else "")
            spoken.append(f"You hold {tiles['hold']:,}{worth}")
            if tiles.get("average_cost"):
                spoken.append(f"You paid about {words.gold(tiles['average_cost'])} each on average")
        else:
            spoken.append(f"You hold none, read {fresh.get('holdings_text')}")
        if more.get("working"):
            spoken.append("The ways to get more are still being worked out; ask again in a minute")
        elif ways:
            spoken.append("To get more" + (f", {words.shown_of(ABOUT_WAYS, len(ways), 'way', 'ways')}"
                                           if len(ways) > ABOUT_WAYS else "")
                          + ": " + words.listed([w["words"] for w in ways[:ABOUT_WAYS]]))
        else:
            spoken.append("Compass has no way on record to get more")
        if drops:
            newest = drops[0]
            spoken.append(f"Your drops record has {_counted(len(drops), 'drop')} of it, the newest "
                          f"{newest.get('when')} on {newest.get('map')}")
        else:
            spoken.append(words.plain(got.get("none") or "The drops record has none of it").split(".")[0])
        return answer(spoken[:6], rows, {"prices": fresh.get("prices_text"), "holdings": fresh.get("holdings_text")},
                      item=item.name, item_id=item.id)


# -- small words ------------------------------------------------------------------------------

_WHAT_IT_USES = re.compile(r"^\s*(?P<verb>[A-Za-z]+)\s+(?:[\d,.]+x\s+)?(?P<thing>[^:;(]+?)\s*(?::|;|\(|$)")


def _way_words(label: Any, way: Mapping[str, Any]) -> str:
    """"open Mystic Clover": the way, and what it uses up, out of the tab's own words.

    The route's name is the thing it makes, which is the item being asked about;
    what a way uses is named at the head of its description ("open 53,794x
    Mystic Clover: ..."), so that is where it is read from.
    """
    found = _WHAT_IT_USES.match(str(way.get("describe") or ""))
    if found:
        return f"{found.group('verb').lower()} {found.group('thing').strip()}"
    return str(label or "another way").lower()


def _one_thing(what: Any) -> str:
    """A Do next line said as one thing: "Craft 2 gifts with Babyrasta, Weaponsmith 500" has a
    comma inside it, and heard in a list that comma sounds like the start of another thing."""
    return str(what or "").replace(", ", " ")


def _counted(n: int, noun: str) -> str:
    return f"{n:,} {noun}{'' if n == 1 else 's'}"


def _prices_sentence(said: str) -> str:
    """"prices from 09:16, 5 min ago" said as its own sentence."""
    return said[0].upper() + said[1:] if said else ""


def _appointment_rows(box: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The Appointments box's rows as the phone says them, in the box's own order (block 41, section 1a): his pins,
    what he listed himself, then what his plans need (``compass.screens.command.rows_in_order``)."""
    from ..screens.command import rows_in_order

    ordered = rows_in_order(box)
    yours = [{**r, "part": "yours"} for r in box.get("yours") or []]
    return [{"section": "appointments", "part": row.get("part"), "what": row.get("what"), "when": row.get("when"),
             "said": _appointment_words(row)}
            for row in ([r for r in ordered if r["part"] == "pinned"] + yours
                        + [r for r in ordered if r["part"] == "needed"])]


def _appointment_words(row: Mapping[str, Any]) -> str:
    """An Appointments row's own words, as the box shows them: a task row's sentences (its tick first), else the
    place and the plan's reason or the pin's kind and the game's tick."""
    if row.get("said"):
        return str(row["said"])
    place = " ".join(p for p in (str(row.get("where") or ""), str(row.get("waypoint") or "")) if p)
    rest = str(row.get("why") or "") if row.get("part") == "needed" else " · ".join(
        p for p in (str(row.get("kind") or ""), str(row.get("tick") or ""), "pinned by you") if p)
    return " · ".join(p for p in (place, rest) if p)


def _checklist_sentences(checklist: Mapping[str, Any]) -> list[str]:
    """The checklist in sentences.  Before his first login since a reset, that reset's sentence - once - and only
    the rows still counted (block 35, section 4b: the phone said "Daily crafts 5 of 5 done" after the 20:00
    reset, yesterday's ticks, while its own crafting answer said the reset sentence)."""
    rows = list(checklist.get("rows") or [])
    if not rows:
        return ["Today's checklist has nothing on it yet"]
    said = [str(s) for s in checklist.get("reset") or [] if s]
    # "Wizard's Vault, daily" is one name; said with its comma it would sound like two things.
    parts = [f"{str(r.get('name')).replace(', ', ' ')} {r.get('state')}" for r in rows[:3] if not r.get("reset")]
    yours = list(checklist.get("yours") or [])
    if parts:
        tail = f"; your list has {_counted(len(yours), 'row')}" if yours else ""
        return said + [f"On today's checklist: {words.listed(parts)}{tail}"]
    return said + ([f"Your list has {_counted(len(yours), 'row')}"] if yours else [])


def _seconds_words(seconds: float | None) -> str:
    """"4 minutes ago": the minutes rounded DOWN, as the windows round them ("4 min ago" until 5:00; block 36,
    section 4), through the one floor."""
    from ..words import counted, whole_minutes

    if seconds is None:
        return "at a time not recorded"
    if seconds < 60:
        return f"{round(seconds)} seconds ago"
    minutes = seconds / 60
    if minutes < 90:
        return f"{counted(whole_minutes(minutes), 'minute')} ago"
    hours = minutes / 60
    if hours < 48:
        return f"{round(hours)} hours ago"
    return f"{round(hours / 24)} days ago"


def _next_words(row: Mapping[str, Any]) -> str:
    for key in ("next", "next_at", "when", "line"):
        if row.get(key):
            return f"at {row[key]}" if key in ("next", "next_at") else str(row[key])
    return ""


def _goal_key(match: Mapping[str, Any]) -> str:
    for kind, field in (("item", "item_id"), ("achievement", "achievement_id"), ("skin", "skin_id")):
        if match.get(field) is not None:
            return f"{kind}:{match[field]}"
    return f"name:{str(match.get('name')).lower()}"


def _choice(match: Mapping[str, Any]) -> str:
    kind = match.get("type") or match.get("kind")
    rarity = match.get("rarity")
    return f"{match['name']} ({' '.join(str(p) for p in (rarity, kind) if p)})"


def _plan_row(line: Mapping[str, Any]) -> dict[str, Any]:
    return {"section": "plan", "state": line.get("state"), "kind": line.get("kind"), "step": line.get("step"),
            "need": line.get("need"), "have": line.get("have"),
            # The whole sentence: the screen's cell says "not priced" and keeps the reason on its hover, which a
            # spoken answer has not got (block 51, section 1).
            "to_get_the_rest": line.get("get_whole") or line.get("get"),
            "time": line.get("time"), "how_where_who": line.get("how"), "marked_done_by": line.get("marked"),
            "waypoints": line.get("waypoints") or [], "unblock": line.get("unblock") or "",
            "item_id": line.get("item_id")}


def _doing(line: Mapping[str, Any]) -> str:
    short = int(line.get("need") or 0) - int(line.get("have") or 0)
    kind = str(line.get("kind") or "")
    verb = {"buy": "buy", "craft": "craft", "forge": "forge", "earn": "earn", "collect": "finish",
            "salvage": "salvage", "open": "open"}.get(kind, kind or "get")
    amount = f"{short:,} " if short > 1 and kind != "collect" else ""
    return f"{verb} {amount}{line.get('step')}".strip()


def gate_words(plan: Any) -> str:
    """What the plan waits on, in one sentence.

    A blocked step first, with what unblocks it; then the first step that waits
    on another, with how far along the thing it waits on is; then the longest
    wait in days; and when there is none, that nothing holds it up.
    """
    from ..projects.plan import BLOCKED, DONE, READY, WAITING

    lines = [l for l in plan.lines if not l.heading]
    blocked = next((l for l in lines if l.state == BLOCKED), None)
    if blocked is not None:
        unblock = f": {blocked.unblock}" if blocked.unblock else ""
        return f"The gate is {blocked.step}, which is blocked{unblock}"
    summary = plan.summary
    if summary.days_left:
        # A clock is the gate whenever there is one: every other step can be
        # done today, and this one cannot be hurried.
        return f"The gate is time: {summary.days_left:,} days, set by {summary.days_set_by}"
    by_step = {l.step: l for l in plan.lines}
    for waiting in (l for l in lines if l.state == WAITING):
        # What it waits on that cannot simply be done now: a step that is
        # itself waiting, or open-ended earning and collecting.  A step that
        # only waits on something ready to do is a queue, not a gate.
        behind = [by_step[n] for n in list(waiting.needs) + list(getattr(waiting, "waits_on", ()) or ())
                  if n in by_step and by_step[n].state != DONE]
        stuck = next((b for b in behind if b.state != READY or b.kind in ("collect", "earn")), None)
        if stuck is not None:
            what = f"the collection {stuck.step}" if stuck.kind == "collect" else stuck.step
            return f"The gate is {waiting.step}, behind {what}, {stuck.have:,} of {stuck.need:,} done"
    waiting = next((l for l in lines if l.state == WAITING), None)
    if waiting is not None:
        return f"Nothing is gated: {waiting.step} only waits on steps you can do today"
    return "Nothing is gated: no step waits on another"


def _ways(more: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The Get more tab's ways, cheapest first, in the tab's own words."""
    if not more or more.get("working") or more.get("error"):
        return []
    found: list[dict[str, Any]] = []
    cheapest = more.get("cheapest") or {}
    if cheapest and cheapest.get("kind") not in (None, "unknown"):
        found.append({"way": cheapest.get("label"), "words": f"{str(cheapest.get('label')).lower()} "
                                                             f"{more.get('quantity'):,} for about "
                                                             f"{words.gold(cheapest.get('gold'))}",
                      "gold": cheapest.get("gold"), "where": cheapest.get("where"),
                      "describe": cheapest.get("describe"), "cheapest": True})
    fastest = more.get("fastest") or {}
    if fastest and not fastest.get("same"):
        found.append({"way": fastest.get("label"), "words": f"{fastest.get('label')}, fastest, {fastest.get('time')}",
                      "time": fastest.get("time"), "extra": fastest.get("extra"),
                      "where": fastest.get("where"), "describe": fastest.get("describe")})
    for other in more.get("others") or []:
        if other.get("blocked"):
            continue
        label = other.get("label") or other.get("kind") or "another way"
        gold = other.get("gold") if other.get("gold") is not None else other.get("true_cost")
        what = _way_words(label, other)
        found.append({"way": label, "words": f"{what} for about {words.gold(gold)}" if gold is not None else what,
                      "gold": gold, "where": other.get("where"), "describe": other.get("describe")})
    return found


__all__ = ["Questions", "answer", "gate_words", "with_question", "QUESTION", "WAIT_FOR_DATA", "WAIT_FOR_PLANS",
           "PLAN_GOAL_SECONDS"]
