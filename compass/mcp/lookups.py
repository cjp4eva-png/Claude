"""The broad look-ups: anything about his account, asked by voice (phone 1, section 2).

His words, 27 September: "IT ALSO CANNOT BE LIMITED TO JUST THOSE FEW QUESTIONS
YOU HAVE ON THE LIST. I WAS ABLE TO ASK CHATGPT ANY FUCKING QUESTION REGARDING
MY ACCOUNT AND IT WOULD LOOK IT UP AND ANSWER BY TEXT".  So instead of more
fixed questions there are a few broad ones, each able to reach a whole part of
what the game and Compass know, and Claude combines them for any question:

* ``account``  - any area of the account, for every character or one;
* ``find``     - anything by name, to its ids and kinds;
* ``item``     - one item, whole: what it is, where he holds it, its prices and
                 their averages, what he paid, how to get more, what uses it,
                 which of his projects need it;
* ``trades``   - his trading post buys and sells;
* ``market``   - an item's price history and order books;
* ``drops``    - Compass's drop record, by day, character, map or item;
* ``game_api`` - any other address of the game's API, read only.

The account facts come from the game's servers first (``live.GameServers``) and
from Compass's newest record when the servers cannot answer; what only Compass
knows - prices over time, his own trade history, drops, plans, where things come
from, positions - comes from Compass.  Every answer starts with one plain
sentence fit to be heard, then the rows, and says where its answer came from and
how old it is.  Nothing here writes anything.
"""

from __future__ import annotations

import datetime as _dt
import re
import time
from typing import Any, Iterable, Mapping, Sequence

from . import words
from .live import GameServers, Reading
from .names import Names, SEARCHED, plain_key

#: Every look-up answers with ALL its rows; the page is cut in the one shared place every tool goes through
#: (compass.mcp.paging, block 42 section 3: "start" and "rows", "rows_shown" from/to/of, the page size the setting
#: door.rows_per_answer) - the 300-row cut that stood here (MOST_ROWS) went, and protocol.fitted stays the last guard.


def _now() -> _dt.datetime:
    from gw2api.clock import utc_now

    return utc_now()


def _day_words(moment: _dt.datetime, *, year: bool = False) -> str:
    """"2 September" (or "2 October 2025"): a day as the phone says one, in his time."""
    local = moment.astimezone()
    return f"{local.day} {local:%B %Y}" if year else f"{local.day} {local:%B}"


def _parse(stamp: Any) -> _dt.datetime | None:
    try:
        taken = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return taken if taken.tzinfo else taken.replace(tzinfo=_dt.timezone.utc)


def said_from(readings: Sequence[Reading]) -> str:
    """Where an answer came from, in one sentence: the servers, or Compass's record (or its copy
    of the game's lists) and why the servers were not used."""
    found = [r for r in readings if r is not None]
    if not found:
        return ""
    live = [r for r in found if r.source == "servers"]
    kept = [r for r in found if r.source in ("record", "list")]
    none = [r for r in found if r.source == "none"]

    def big(words: str) -> str:
        return words[:1].upper() + words[1:]

    if live and not kept and not none:
        return big(live[0].words)
    if kept and not live:
        oldest = max(kept, key=lambda r: r.age_minutes or 0)
        why = oldest.why_not_live or "the game's servers were not asked"
        return f"{big(oldest.words)}, because {why}"
    if live and kept:
        oldest = max(kept, key=lambda r: r.age_minutes or 0)
        return f"{big(live[0].words)}, except {_what(oldest.template)} {oldest.words}"
    return big(none[0].words)


def _what(template: str) -> str:
    """A reading's address said as a person would: "the bank", "the wallet"."""
    return {
        "account/bank": "the bank", "account/materials": "material storage", "account/inventory": "the shared slots",
        "account/wallet": "the wallet", "characters": "the characters", "account/legendaryarmory": "the armory",
        "commerce/delivery": "the delivery box", "commerce/transactions/current/sells": "your sell listings",
        "commerce/transactions/current/buys": "your buy orders", "account/achievements": "the achievements",
        "account/masteries": "the masteries", "account/mastery/points": "the mastery points",
    }.get(template, "part of it")


def _counted(n: int, noun: str, plural: str = "") -> str:
    return f"{n:,} {noun if n == 1 else (plural or noun + 's')}"


def _items_words(n: int) -> str:
    """"one item", "3 different items" - what a trades summary bought or sold (block 44, section 1(g); the block-43
    check's Finding 8: "you bought 45 of 1 different item")."""
    return "one item" if n == 1 else _counted(n, "different item")


#: Where a trade row comes from, said once per answer rather than on every row (block 42, section 3).
ROWS_FROM = ("a row marked from=servers is one the game's servers listed (their newest 200 trades a side, within "
             "their 90 days); every other row is Compass's own record of your trades")

#: The item answer's summaries - each says how much it holds in its first row (block 43, section 1(f); his 246):
#: his newest trades of the item (the trades tool has every one), the ways to get it, the recipes it goes into; the
#: market's order book levels a side and its last day's points.
SUMMARY_TRADES, SUMMARY_WAYS, SUMMARY_USES, SUMMARY_LEVELS, SUMMARY_POINTS = 10, 12, 12, 10, 48


def _zulu(moment: _dt.datetime) -> str:
    """A trade's moment as an ISO time in UTC, "2026-09-30T14:22:31Z": the same moment, fewer characters."""
    taken = moment if moment.tzinfo else moment.replace(tzinfo=_dt.timezone.utc)
    return taken.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


#: The game's item rarities, in its own order and words (the API's /v2/items "rarity"; block 42, section 5).
RARITIES = ("Junk", "Basic", "Fine", "Masterwork", "Rare", "Exotic", "Ascended", "Legendary")
#: The game's item types in the API's own words (/v2/items "type"; the eighteen his reference's items carried on 2
#: October 2026) - for a reference with no types; with them, the types its items carry.
ITEM_TYPES = ("Armor", "Back", "Bag", "Consumable", "Container", "CraftingMaterial", "Gathering", "Gizmo",
              "JadeTechModule", "Key", "MiniPet", "PowerCore", "Relic", "Tool", "Trinket", "Trophy",
              "UpgradeComponent", "Weapon")


def _type_words(kind: str) -> str:
    """"weapons", "crafting materials": the game's item type said in a sentence."""
    said = {"Armor": "armor", "Back": "back items", "Gathering": "gathering tools", "Trophy": "trophies",
            "JadeTechModule": "jade bot modules", "MiniPet": "minis", "Key": "keys"}.get(kind)
    if said:
        return said
    spaced = re.sub(r"(?<!^)(?=[A-Z])", " ", kind).lower()
    return spaced if spaced.endswith("s") else spaced + "s"


def _covers_words(rows: Sequence[Mapping[str, Any]]) -> str:
    """"The trades found run from 13 June 2026 to 2 October 2026": the days an answer's trades really cover, in his own
    days, said aloud beside the range asked (block 42, section 4) - "the last 730 days" can hold fewer days of trades
    than it names.  "" when there are none."""
    moments = [m for m in (_parse(r.get("when")) for r in rows) if m is not None]
    if not moments:
        return ""
    first, last = min(moments), max(moments)
    if first.astimezone().date() == last.astimezone().date():
        return f"The trades found are all on {_day_words(first, year=True)}"
    return f"The trades found run from {_day_words(first, year=True)} to {_day_words(last, year=True)}"


def _local_day(text: str, name: str) -> _dt.datetime:
    """A day as he says one, YYYY-MM-DD, at its midnight in his own time."""
    try:
        day = _dt.date.fromisoformat(str(text).strip())
    except ValueError:
        raise ValueError(f"{name} must be a date like 2026-09-01, not {text!r}") from None
    return _dt.datetime(day.year, day.month, day.day).astimezone()


def _kinds_of(side: str) -> tuple[str, ...]:
    """The sides a trades question asks: "bought", "sold" or both, in the words he may use."""
    side = (side or "both").strip().lower()
    if side in ("bought", "buys", "buy", "purchases", "purchased"):
        return ("bought",)
    if side in ("sold", "sells", "sell", "sales"):
        return ("sold",)
    return ("bought", "sold")


def _answer(spoken: list[str], rows: list[dict[str, Any]], readings: Sequence[Reading] = (),
            read: Mapping[str, Any] | None = None, **more: Any) -> dict[str, Any]:
    """Words first, rows second, where it came from last - through the shared rules for listening."""
    from .tools import answer

    parts = [s for s in spoken if s]
    source = said_from(list(readings))
    if source:
        parts = parts[:5] + [source]
    stamp = dict(read or {})
    if readings:
        stamp["from"] = [r.stamp() for r in readings if r is not None]
    # Every row: the shared paging (compass.mcp.paging) cuts the page and says what it left out.
    return answer(parts[:6], rows, stamp, **more)


# ------------------------------------------------------------------- areas --

#: What he may ask the account for, and what each is called when he asks.
AREA_WORDS: dict[str, tuple[str, ...]] = {
    "wallet": ("wallet", "gold", "coin", "money", "currency", "currencies", "karma", "gems"),
    "materials": ("materials", "material storage", "material"),
    "bank": ("bank", "vault"),
    "shared slots": ("shared slots", "shared inventory", "shared inventory slots", "shared"),
    "characters": ("characters", "character list", "levels", "professions"),
    "bags": ("bags", "inventory", "character inventory"),
    "gear": ("gear", "equipment", "equipped", "armor", "weapons", "wearing"),
    "build": ("build", "builds", "build tabs", "traits", "skills", "specializations", "specialisation"),
    "crafting": ("crafting", "disciplines", "crafting disciplines"),
    "story": ("story", "story steps", "quests", "personal story"),
    "hero points": ("hero points", "heropoints"),
    "backstory": ("backstory", "biography"),
    "training": ("training",),
    "recipes": ("recipes", "recipe", "character recipes"),
    "unlocked recipes": ("unlocked recipes", "account recipes", "recipes unlocked", "learned recipes"),
    "sab": ("super adventure box", "sab"),
    "achievements": ("achievements", "achievement"),
    "masteries": ("masteries", "mastery", "mastery tracks"),
    "mastery points": ("mastery points",),
    "legendary armory": ("legendary armory", "armory", "legendaries"),
    "wizard's vault": ("wizard's vault", "wizards vault", "vault objectives", "astral acclaim"),
    "wizard's vault listings": ("wizard's vault listings", "wizard's vault shop", "vault shop"),
    "trading post orders": ("trading post orders", "orders", "buy orders", "sell listings", "listings"),
    "delivery box": ("delivery box", "delivery", "pick up"),
    "world bosses": ("world bosses", "world boss"),
    "map chests": ("map chests", "hero's choice chests", "map chest"),
    "raids": ("raids", "raid"),
    "dungeons": ("dungeons", "dungeon"),
    "daily crafting": ("daily crafting", "daily crafts"),
    "pvp": ("pvp", "pvp stats", "pvp standings", "pvp games"),
    "wvw": ("wvw", "world versus world", "wvw team", "wvw rank"),
    "guilds": ("guilds", "guild"),
    "luck": ("luck", "magic find"),
    "account": ("account", "expansions", "access", "fractal level", "account age", "world"),
    "key": ("key permissions", "permissions"),
    "home": ("home instance", "home", "home nodes", "home cats"),
    "homestead": ("homestead", "homestead decorations", "homestead glyphs"),
    "build storage": ("build storage",),
    "progression": ("progression", "fractal empowerment"),
    # What he keeps in Compass itself: his lists, his rules, what he told it.
    "projects": ("projects", "my projects"),
    "earned by playing": ("earned by playing", "what i earn by playing"),
    "your list": ("your list", "my list", "my own list", "checklist of mine"),
    "watch list": ("watch list", "watchlist", "watches"),
    "held back": ("held back", "holdbacks", "what i hold back"),
    "alerts": ("alerts", "alert rules", "my alerts"),
    "forge questions": ("forge questions", "forge answers"),
    "recipes you told compass": ("recipes you told compass", "my recipes", "recipes i told compass"),
    "trails": ("trails", "my trails"),
    "gem store stars": ("gem store stars", "starred", "gem store watch"),
    "game sessions": ("game sessions", "when i played", "sessions"),
    "gem store": ("gem store", "gemstore"),
    # Unlocks, one list each.
    "skins": ("skins", "wardrobe"), "dyes": ("dyes", "colors", "colours"), "minis": ("minis", "miniatures"),
    "outfits": ("outfits",), "gliders": ("gliders",), "mail carriers": ("mail carriers",),
    "finishers": ("finishers",), "novelties": ("novelties",), "emotes": ("emotes",), "titles": ("titles",),
    "mounts": ("mounts", "mount types"), "mount skins": ("mount skins",), "jade bots": ("jade bots", "jade bot skins"),
    "skiffs": ("skiffs", "skiff skins"), "pvp heroes": ("pvp heroes",),
}

#: One of an area's things, for a count and a "called" - the table's own singular of each area it counts or
#: names one of (block 35, section 4c): never a letter cut off, which said "1 world bosse", and would have said
#: "noveltie" and "pvp heroe".  The raids list counts encounters, and daily crafting counts crafts.
ONE_OF = {"world bosses": "world boss", "map chests": "map chest", "dungeons": "dungeon",
          "daily crafting": "daily craft", "raids": "raid encounter",
          "skins": "skin", "dyes": "dye", "minis": "mini", "outfits": "outfit", "gliders": "glider",
          "mail carriers": "mail carrier", "finishers": "finisher", "novelties": "novelty", "emotes": "emote",
          "titles": "title", "mounts": "mount", "mount skins": "mount skin", "jade bots": "jade bot",
          "skiffs": "skiff", "pvp heroes": "pvp hero"}


#: ...and its many, where that is not the area's own name.
MANY_OF = {"daily crafting": "daily crafts", "raids": "raid encounters"}


def one_of(area: str) -> str:
    """"world boss" for "world bosses": the table's singular (ONE_OF); an area it does not hold is said whole."""
    return ONE_OF.get(area, area)


def counted_of(n: int, area: str) -> str:
    """"1 world boss", "2 world bosses", "1 raid encounter": a count of an area's things, both words from the
    table."""
    return _counted(n, one_of(area), MANY_OF.get(area, area))

#: Unlock lists: the address, and the reference list its ids name.
UNLOCKS: dict[str, tuple[str, str]] = {
    "skins": ("account/skins", "skin"), "dyes": ("account/dyes", "dye"), "minis": ("account/minis", "mini"),
    "outfits": ("account/outfits", "outfit"), "gliders": ("account/gliders", "glider"),
    "mail carriers": ("account/mailcarriers", "mail carrier"), "finishers": ("account/finishers", "finisher"),
    "novelties": ("account/novelties", "novelty"), "emotes": ("account/emotes", ""),
    "titles": ("account/titles", "title"), "mounts": ("account/mounts/types", "mount"),
    "mount skins": ("account/mounts/skins", "mount skin"), "jade bots": ("account/jadebots", "jade bot"),
    "skiffs": ("account/skiffs", "skiff"), "pvp heroes": ("account/pvp/heroes", "pvp hero"),
}

#: Areas of one character: the part of /v2/characters/:id that answers each.
CHARACTER_PARTS: dict[str, str] = {
    "bags": "inventory", "gear": "equipment", "build": "buildtabs", "crafting": "crafting",
    "story": "quests", "hero points": "heropoints", "backstory": "backstory", "training": "training",
    "recipes": "recipes", "sab": "sab",
}

#: Areas that are one address each, said as a list of what came back.
PLAIN: dict[str, tuple[str, ...]] = {
    "legendary armory": ("account/legendaryarmory",),
    "wizard's vault": ("account/wizardsvault/daily", "account/wizardsvault/weekly", "account/wizardsvault/special"),
    "wizard's vault listings": ("account/wizardsvault/listings",),
    "trading post orders": ("commerce/transactions/current/buys", "commerce/transactions/current/sells"),
    "delivery box": ("commerce/delivery",),
    "world bosses": ("account/worldbosses",),
    "map chests": ("account/mapchests",),
    "raids": ("account/raids",),
    "dungeons": ("account/dungeons",),
    "daily crafting": ("account/dailycrafting",),
    "pvp": ("pvp/stats", "pvp/standings", "pvp/games"),
    "wvw": ("account/wvw", "account"),
    "guilds": ("account",),
    "luck": ("account/luck",),
    "account": ("account",),
    "key": ("tokeninfo",),
    "home": ("account/home/nodes", "account/home/cats"),
    "homestead": ("account/homestead/decorations", "account/homestead/glyphs"),
    "build storage": ("account/buildstorage",),
    "unlocked recipes": ("account/recipes",),
    "progression": ("account/progression",),
    "mastery points": ("account/mastery/points",),
}


#: His own Compass lists: the record file each lives in (compass.records.KINDS).
OWN_LISTS: dict[str, str] = {
    "projects": "projects", "earned by playing": "earned", "your list": "mine", "watch list": "watch",
    "held back": "holdbacks", "alerts": "alerts", "forge questions": "questions",
    "recipes you told compass": "recipes", "trails": "trails", "gem store stars": "stars",
    "game sessions": "game-sessions",
}


def area_of(text: str) -> str:
    """The area a word names, or "" when it names none."""
    wanted = plain_key(text)
    if wanted in AREA_WORDS:
        return wanted
    for area, said in AREA_WORDS.items():
        if wanted in (plain_key(s) for s in said):
            return area
    for area, said in AREA_WORDS.items():
        if any(wanted and (wanted in plain_key(s) or plain_key(s) in wanted) for s in said):
            return area
    return ""


class LookUps:
    """The broad look-ups, answering from one warm world and the game's servers."""

    def __init__(self, world: Any, servers: GameServers, *, names: Names | None = None,
                 questions: Any = None) -> None:
        self.world = world
        self.servers = servers
        #: The nine questions this shares its rules with: the item search, the
        #: wait for the data to load (one rule in one place).
        self.questions = questions
        reference = getattr(getattr(world, "his", None), "reference", None)
        self.names = names or Names(getattr(reference, "directory", "") or "")

    # -- shared ---------------------------------------------------------------------

    @property
    def state(self) -> Any:
        return self.world.state

    def graph(self) -> Any:
        return self.state.snapshot()[0]

    def read(self, address: str, params: Mapping[str, Any] | None = None) -> Reading:
        return self.servers.read(address, params)

    def characters(self) -> tuple[list[str], Reading]:
        """His characters' names, from the servers first."""
        reading = self.read("characters")
        names = [str(n) for n in reading.value] if isinstance(reading.value, list) else []
        return names, reading

    def character_named(self, text: str) -> tuple[str, list[str], Reading]:
        """The one character a spoken name means (accents and case do not matter)."""
        names, reading = self.characters()
        wanted = plain_key(text)
        exact = [n for n in names if plain_key(n) == wanted]
        if exact:
            return exact[0], [], reading
        some = [n for n in names if wanted and wanted in plain_key(n)]
        if len(some) == 1:
            return some[0], [], reading
        return "", some or names, reading

    def currency_names(self) -> dict[int, str]:
        graph = self.graph()
        return {int(k): str(v) for k, v in (getattr(graph.reference, "currencies", None) or {}).items()}

    def item_name(self, item_id: Any) -> str:
        try:
            item = self.graph().reference.items.get(int(item_id))
        except (TypeError, ValueError):
            item = None
        return item.name if item is not None else f"item {item_id}"

    # -- (a) the account ----------------------------------------------------------------

    def account(self, area: str, character: str = "", filter: str = "") -> dict[str, Any]:  # noqa: A002
        chosen = area_of(area)
        if not chosen:
            areas = sorted(AREA_WORDS)
            return _answer([f"There is no area of the account called {area}",
                            f"Ask for one of these, for example {words.listed(['wallet', 'bank', 'achievements'])}"],
                           [{"section": "areas", "area": a} for a in areas], [], areas=len(areas))
        if chosen == "wallet":
            return self._wallet(filter)
        if chosen in ("materials", "bank", "shared slots"):
            return self._slots(chosen, filter)
        if chosen == "characters":
            return self._characters_whole(filter)
        if chosen in CHARACTER_PARTS:
            return self._character_part(chosen, character, filter)
        if chosen in UNLOCKS:
            return self._unlocks(chosen, filter)
        if chosen == "achievements":
            return self._achievements(filter)
        if chosen == "masteries":
            return self._masteries(filter)
        if chosen in OWN_LISTS:
            return self._own_list(chosen, filter)
        if chosen == "gem store":
            return self._gem_store(filter)
        return self._plain(chosen, filter)

    def _own_list(self, area: str, filter: str) -> dict[str, Any]:  # noqa: A002
        """One of his own Compass lists, read from Compass's copy of his state - never written."""
        from ..records import KINDS, read_payload, records_in

        kind = OWN_LISTS[area]
        state_dir = getattr(getattr(getattr(self.world, "settings", None), "storage", None), "state_directory", "")
        path = KINDS[kind].path(state_dir)
        payload = read_payload(path, kind) if path.is_file() else {}
        found = list(records_in(payload, kind).values()) if payload else []
        rows = []
        for record in found:
            row = {"section": area}
            for key, value in record.items():
                if key in ("id", "changed_on", "stamps"):
                    continue
                if isinstance(value, (str, int, float, bool)) or value is None:
                    row[key] = value
                elif isinstance(value, (list, dict)) and len(str(value)) < 400:
                    row[key] = value
            rows.append(row)
        if filter:
            wanted = plain_key(filter)
            rows = [r for r in rows if wanted in plain_key(" ".join(str(v) for v in r.values()))]
        what = KINDS[kind].what or area
        if not path.is_file():
            spoken = [f"Compass has nothing recorded yet for {what} on this PC"]
        else:
            spoken = [f"In Compass: {_counted(len(rows), 'line')} of {what}"]
        return _answer(spoken, rows, [], read={"from": f"Compass's own file of {what}"}, lines=len(rows))

    def _gem_store(self, filter: str) -> dict[str, Any]:  # noqa: A002
        """What the gem store has on sale now, as the Gem store tab shows it."""
        screen = self.state.gemstore_screen()
        rows = []
        for key in ("rows", "offers", "items", "on_sale"):
            for row in screen.get(key) or []:
                if isinstance(row, Mapping):
                    rows.append({"section": "gem store", **{k: v for k, v in row.items()
                                                             if isinstance(v, (str, int, float, bool)) or v is None}})
            if rows:
                break
        if filter:
            wanted = plain_key(filter)
            rows = [r for r in rows if wanted in plain_key(" ".join(str(v) for v in r.values()))]
        spoken = [f"The gem store as Compass last read it: {_counted(len(rows), 'line')}"]
        return _answer(spoken, rows, [], read={"gem store": str(screen.get("subline") or screen.get("read") or "")})

    def _wallet(self, filter: str) -> dict[str, Any]:  # noqa: A002
        reading = self.read("account/wallet")
        if not reading.found:
            return _answer([f"Compass cannot say what is in your wallet: {reading.problem}"], [], [reading])
        names = self.currency_names()
        rows = []
        for entry in reading.value or []:
            cid, amount = int(entry.get("id")), int(entry.get("value") or 0)
            rows.append({"section": "wallet", "currency_id": cid, "currency": names.get(cid, f"currency {cid}"),
                         "amount": amount, "said": words.exact_gold(amount) if cid == 1 else f"{amount:,}"})
        rows.sort(key=lambda r: (r["currency_id"] != 1, -r["amount"]))
        coin = next((r for r in rows if r["currency_id"] == 1), None)
        if filter:
            wanted = plain_key(filter)
            picked = [r for r in rows if wanted in plain_key(r["currency"])]
            if "gold" in wanted or "coin" in wanted:
                picked = [coin] if coin else []
            if not picked:
                known = [n for cid, n in names.items() if wanted in plain_key(n)]
                said = (f"Your wallet holds no {known[0]}" if known
                        else f"There is no currency called {filter} in the game's list")
                return _answer([said], rows, [reading], currencies=len(rows))
            spoken = [f"You have {r['said']} {'' if r['currency_id'] == 1 else r['currency']}".replace("  ", " ").strip()
                      for r in picked[:3]]
            return _answer(spoken, picked + [r for r in rows if r not in picked], [reading], currencies=len(rows))
        spoken = [f"You have {coin['said'] if coin else 'no coin'}"]
        others = [r for r in rows if r["currency_id"] != 1 and r["amount"] > 0]
        if others:
            spoken.append(f"Your wallet also holds {_counted(len(others), 'other currency', 'other currencies')}; the "
                          f"largest are {words.listed([_one(r['amount']) + ' ' + r['currency'] for r in others[:3]])}")
        return _answer(spoken, rows, [reading], currencies=len(rows))

    def _slots(self, area: str, filter: str) -> dict[str, Any]:  # noqa: A002
        address = {"materials": "account/materials", "bank": "account/bank", "shared slots": "account/inventory"}[area]
        place = {"materials": "material storage", "bank": "bank", "shared slots": "shared inventory slots"}[area]
        reading = self.read(address)
        if not reading.found:
            return _answer([f"Compass cannot say what is in your {place}: {reading.problem}"], [], [reading])
        rows = []
        for slot in reading.value or []:
            if not isinstance(slot, Mapping) or slot.get("id") is None or not slot.get("count"):
                continue
            rows.append({"section": place, "item_id": int(slot["id"]), "item": self.item_name(slot["id"]),
                         "count": int(slot.get("count") or 0), "binding": slot.get("binding") or ""})
        if filter:
            wanted = plain_key(filter)
            picked = [r for r in rows if wanted in plain_key(r["item"])]
            if not picked:
                return _answer([f"Your {place} holds no {filter}"], [], [reading])
            total = sum(r["count"] for r in picked)
            name = picked[0]["item"] if len({r['item'] for r in picked}) == 1 else filter
            return _answer([f"Your {place} holds {total:,} {name}"], picked, [reading])
        rows.sort(key=lambda r: -r["count"])
        kinds = len({r["item_id"] for r in rows})
        spoken = [f"Your {place} holds {_counted(kinds, 'kind of item', 'kinds of item')}, "
                  f"{sum(r['count'] for r in rows):,} in all"]
        if rows:
            spoken.append(f"The most are {words.listed([f'{r['count']:,} {r['item']}' for r in rows[:3]])}")
        return _answer(spoken, rows, [reading], kinds=kinds)

    def characters_whole(self) -> tuple[list[dict[str, Any]], list[Reading]]:
        """Every character whole, from the servers in one request; else Compass's record of each."""
        reading = self.read("characters", {"ids": "all"})
        if reading.source == "servers" and isinstance(reading.value, list):
            return [c for c in reading.value if isinstance(c, Mapping)], [reading]
        names, listing = self.characters()
        whole, readings = [], [listing]
        for name in names:
            one = self.read(f"characters/{name}")
            if isinstance(one.value, Mapping):
                whole.append(dict(one.value))
            readings.append(one)
        return whole, [r for r in readings if r.found][:1] + [r for r in readings if not r.found][:1]

    def _characters_whole(self, filter: str) -> dict[str, Any]:  # noqa: A002
        whole, readings = self.characters_whole()
        rows = []
        for c in whole:
            crafting = [f"{d.get('discipline')} {d.get('rating')}" for d in c.get("crafting") or () if d.get("active")]
            rows.append({"section": "character", "character": c.get("name"), "level": c.get("level"),
                         "profession": c.get("profession"), "race": c.get("race"), "gender": c.get("gender"),
                         "hours_played": round((c.get("age") or 0) / 3600, 1), "deaths": c.get("deaths"),
                         "crafting": crafting, "created": c.get("created"), "last_modified": c.get("last_modified")})
        if filter:
            wanted = plain_key(filter)
            rows = [r for r in rows if wanted in plain_key(" ".join(str(v) for v in r.values()))]
        rows.sort(key=lambda r: -(r["hours_played"] or 0))
        by_level = sum(1 for r in rows if (r["level"] or 0) >= 80)
        spoken = [f"You have {_counted(len(rows), 'character')}, {by_level:,} at level 80"]
        if rows:
            first = rows[0]
            spoken.append(f"The most played is {first['character']}, {_a(first['profession'])} "
                          f"{first['profession']}, with {first['hours_played']:,} hours")
        return _answer(spoken, rows, readings, characters=len(rows))

    def _character_part(self, area: str, character: str, filter: str) -> dict[str, Any]:  # noqa: A002
        part = CHARACTER_PARTS[area]
        if not character:
            if area == "story":
                return _answer(["Say which character, or ask the story question for every character at once"], [], [])
            whole, readings = self.characters_whole()
            rows = []
            for c in whole:
                rows.extend(_character_rows(area, str(c.get("name")), _part_of(c, part), self))
            if filter:
                wanted = plain_key(filter)
                rows = [r for r in rows if wanted in plain_key(" ".join(str(v) for v in r.values()))]
            spoken = [f"{area.capitalize()} of every character: {_counted(len(rows), 'line')}"]
            holders = sorted({r['character'] for r in rows})
            if filter and rows:
                spoken = [f"{filter}: {_counted(len(rows), 'line')} across {_counted(len(holders), 'character')}"]
            return _answer(spoken, rows, readings, characters=len(whole))
        name, choices, listing = self.character_named(character)
        if not name:
            return _answer([f"You have no character called {character}",
                            f"The closest are {words.listed(choices[:3])}" if choices else ""],
                           [{"section": "character", "character": c} for c in choices], [listing])
        reading = self.read(f"characters/{name}/{part}")
        if not reading.found:
            return _answer([f"Compass cannot say {name}'s {area}: {reading.problem}"], [], [reading])
        rows = _character_rows(area, name, reading.value, self)
        if filter:
            wanted = plain_key(filter)
            rows = [r for r in rows if wanted in plain_key(" ".join(str(v) for v in r.values()))]
        spoken = [_character_sentence(area, name, rows)]
        return _answer(spoken, rows, [reading], character=name)

    def _unlocks(self, area: str, filter: str) -> dict[str, Any]:  # noqa: A002
        address, kind = UNLOCKS[area]
        reading = self.read(address)
        if not reading.found:
            return _answer([f"Compass cannot say which {area} you have unlocked: {reading.problem}"], [], [reading])
        values = list(reading.value or [])
        ids = [v.get("id") if isinstance(v, Mapping) else v for v in values]
        rows = []
        for thing_id, value in zip(ids, values):
            name = self.names.name(kind, thing_id, str(thing_id)) if kind else str(thing_id)
            row = {"section": area, "id": thing_id, "name": name}
            if isinstance(value, Mapping):
                row.update({k: v for k, v in value.items() if k != "id"})
            rows.append(row)
        total = len(self.names.rows(kind)) if kind else 0
        if filter:
            wanted = plain_key(filter)
            have = [r for r in rows if wanted in plain_key(r["name"])]
            known = self.names.matching(kind, filter, limit=20) if kind else []
            missing = [k for k in known if k["id"] not in set(ids)]
            if have:
                spoken = [f"You have {words.listed([r['name'] for r in have[:3]])} unlocked"]
                if missing:
                    spoken.append(f"Not unlocked: {words.listed([m['name'] for m in missing[:3]])}")
            elif missing:
                spoken = [f"You have not unlocked {words.listed([m['name'] for m in missing[:3]])}"]
            else:
                spoken = [f"Compass knows no {one_of(area)} called {filter}"]
            return _answer(spoken, have + [{"section": "not unlocked", **m} for m in missing], [reading])
        spoken = [f"You have {len(rows):,} {area} unlocked" + (f" of the {total:,} the game lists" if total else "")]
        return _answer(spoken, rows, [reading], unlocked=len(rows), in_the_game=total or None)

    def _achievements(self, filter: str) -> dict[str, Any]:  # noqa: A002
        reading = self.read("account/achievements")
        if not reading.found:
            return _answer([f"Compass cannot say your achievements: {reading.problem}"], [], [reading])
        progress = {int(a.get("id")): a for a in reading.value or [] if isinstance(a, Mapping)}
        if not filter:
            done = sum(1 for a in progress.values() if a.get("done"))
            return _answer([f"The game records progress on {len(progress):,} of your achievements, {done:,} done",
                            "Ask with a name to hear one"], [], [reading], recorded=len(progress), done=done)
        known = self.names.matching("achievement", filter, limit=25)
        rows = []
        for match in known:
            record = self.names.get("achievement", match["id"]) or {}
            mine = progress.get(int(match["id"]))
            rows.append(achievement_row(record, mine))
        if not rows:
            return _answer([f"The game lists no achievement called {filter}"], [], [reading])
        first = rows[0]
        spoken = [achievement_sentence(first)]
        if len(rows) > 1:
            spoken.append(f"{len(rows) - 1:,} more achievements carry that name; they are in the rows")
        return _answer(spoken, rows, [reading])

    def _masteries(self, filter: str) -> dict[str, Any]:  # noqa: A002
        reading = self.read("account/masteries")
        points = self.read("account/mastery/points")
        trained = {int(m.get("id")): int(m.get("level", -1)) for m in reading.value or [] if isinstance(m, Mapping)}
        rows = []
        for mastery_id, record in sorted(self.names.rows("mastery").items(), key=lambda kv: (str(kv[1].get("region")),
                                                                                            kv[1].get("order", 0))):
            levels = record.get("levels") or []
            index = trained.get(int(mastery_id), -1)
            rows.append({"section": "mastery", "mastery_id": mastery_id, "track": record.get("name"),
                         "region": record.get("region"), "levels": len(levels),
                         "trained": min(len(levels), index + 1) if index >= 0 else 0,
                         "next": levels[index + 1]["name"] if index + 1 < len(levels) else "",
                         "requirement": record.get("requirement") or ""})
        if filter:
            wanted = plain_key(filter)
            rows = [r for r in rows if wanted in plain_key(f"{r['track']} {r['region']} {r['next']}")]
        full = sum(1 for r in rows if r["trained"] == r["levels"] and r["levels"])
        spoken = [f"Of {_counted(len(rows), 'mastery track')}, {full:,} are fully trained"]
        partly = [r for r in rows if 0 < r["trained"] < r["levels"]]
        if filter and rows:
            r = rows[0]
            spoken = [f"{r['track']}: {r['trained']} of {r['levels']} levels trained"
                      + (f"; next is {r['next']}" if r["next"] else "")]
        elif partly:
            spoken.append(f"Part trained: {words.listed([r['track'] for r in partly[:3]])}")
        if points.found and isinstance(points.value, Mapping):
            for total in points.value.get("totals") or []:
                rows.append({"section": "mastery points", "region": total.get("region"), "earned": total.get("earned"),
                             "spent": total.get("spent"),
                             "free": (total.get("earned") or 0) - (total.get("spent") or 0)})
        return _answer(spoken, rows, [reading, points])

    def _plain(self, area: str, filter: str) -> dict[str, Any]:  # noqa: A002
        readings = [self.read(address) for address in PLAIN[area]]
        rows: list[dict[str, Any]] = []
        for reading in readings:
            rows.extend(_plain_rows(area, reading, self))
        if filter:
            wanted = plain_key(filter)
            rows = [r for r in rows if wanted in plain_key(" ".join(str(v) for v in r.values()))]
        spoken = [_plain_sentence(area, rows, readings, self)]
        # The game updates these lists only while he is logged in (block 34, section 9): before his first
        # login since the reset they are the day's or the week's before, and nothing is counted yet.
        stale, account = self.before_the_reset(area)
        if area == "daily crafting" and not stale and not filter and readings and readings[0].found:
            spoken = [self._crafts_sentence(readings[0])]       # the box's own sentence (block 40, section 6)
        if area == "wizard's vault" and not stale and not filter and any(r.found for r in readings):
            spoken = _vault_sentences(readings, {})                # the checklist's own words (block 41, 1f)
        if stale:
            said = [sentence for sentence, _, _ in stale]
            older = {track: words_ for _, words_, track in stale}
            rows = [{"section": "reset", "said": sentence, "last_modified": (account.value or {}).get("last_modified"),
                     "the_list_is": words_} for sentence, words_, _ in stale] + [
                {**r, "the_list_is": older[_track_of(r)]} if _track_of(r) in older else r for r in rows]
            if area == "wizard's vault":
                spoken = said + _vault_sentences(readings, older)
            else:
                words_ = older.get("", "")
                spoken = said + [f"{words_[0].upper()}{words_[1:]} list: " + _plain_list_words(area, spoken[0])]
            readings = readings + [account]
        read = self._own_read(area)
        if read:
            spoken = spoken + [read]
        return _answer(spoken, rows, readings)

    def _crafts_sentence(self, reading: Reading) -> str:
        """The box's Daily crafting sentence ("All five made today: A, B, C, D and E"), from this reading of the
        game's list (block 40, section 6): one sentence on the box and the phone."""
        from types import SimpleNamespace

        from .. import tasks
        from ..account import DAILY_CRAFT_ITEMS
        from ..words import number_words

        on_disk: dict[int, str] = {}

        def named(slug: str) -> str:
            try:
                return self.item_name(DAILY_CRAFT_ITEMS[slug])
            except Exception:                    # noqa: BLE001 - no world loaded yet: the game's item list on disk
                if not on_disk:                  # (the daily crafting list holds ids, not names), as the box does
                    on_disk.update(tasks.craft_names(self.names.root))
                return tasks.craft_name(slug, on_disk)

        slugs = [s for s in tasks.daily_craft_slugs(self.names.root) if s in DAILY_CRAFT_ITEMS] or list(DAILY_CRAFT_ITEMS)
        crafts = sorted(((slug, SimpleNamespace(id=0, icon="", rarity="", name=named(slug))) for slug in slugs),
                        key=lambda pair: pair[1].name)
        made = {str(s) for s in reading.value or ()} if isinstance(reading.value, (list, tuple, set)) else set()
        # The box's words, its lists said the phone's way - three at most in one breath (words.MOST_LISTED).
        done = [item.name for slug, item in crafts if slug in made]
        left = [item.name for slug, item in crafts if slug not in made]
        if not left:
            return tasks.CRAFTS_ALL.format(count=number_words(len(done))) + words.listed(done)
        if not done:
            return tasks.CRAFTS_NONE + words.listed(left)
        return (tasks.CRAFTS_SOME.format(count=tasks.capital(number_words(len(done)))) + words.listed(done)
                + "." + tasks.CRAFTS_NOT_YET + words.listed(left))

    def _own_read(self, area: str) -> str:
        """"Read at 19:51.": when the asked list itself was read - its own reading, the servers' answer or Compass's
        record (block 40, section 6: the words the box's rows say)."""
        from .. import tasks

        kinds = self.AREA_KINDS.get(area, ())
        times = [r.at for r in (self.read(self.TRACK_ADDRESSES[k]) for k in kinds if k in self.TRACK_ADDRESSES)
                 if r.found and r.at]
        return tasks.read_at_words(min(times)) if times else ""

    #: The areas the game updates only while he is logged in, by the reset that starts them again.
    DAILY_AREAS = ("world bosses", "map chests", "dungeons", "daily crafting")
    WEEKLY_AREAS = ("raids",)

    #: Where each track's lists are read, by the recorder's own row kind (compass.resets.TRACK_LISTS).
    TRACK_ADDRESSES = {"dailycrafting_done": "account/dailycrafting", "worldbosses": "account/worldbosses",
                       "mapchests": "account/mapchests", "dungeons": "account/dungeons",
                       "wizardsvault_daily": "account/wizardsvault/daily", "raids": "account/raids",
                       "wizardsvault_weekly": "account/wizardsvault/weekly"}

    def before_the_reset(self, area: str, now: Any = None) -> tuple[list[tuple[str, str, str]], Reading | None]:
        """Each reset this area's list starts again at whose lists are still the ones before it: (the sentence,
        "yesterday's" or "last week's", the track - "daily", "weekly", or "" for an area of one list), and the
        account's reading.  Empty when the lists count (the count as ever), or when nothing says when he last
        logged in.  The one rule (compass.resets.judge, block 35, section 4): the account's last_modified before
        the reset, or none of the track's lists changed since the last read before it."""
        from .. import resets
        from .unlocks import _now

        if area in self.DAILY_AREAS:
            tracks = [("", resets.DAILY)]
        elif area in self.WEEKLY_AREAS:
            tracks = [("", resets.WEEKLY)]
        elif area == "wizard's vault":
            tracks = [("daily", resets.DAILY), ("weekly", resets.WEEKLY)]
        else:
            return [], None
        account = self.read("account")
        last_modified = (account.value or {}).get("last_modified") if isinstance(account.value, Mapping) else None
        now = now or _now()
        out = []
        own = self.AREA_KINDS.get(area, ())
        for name, track in tracks:
            lists, read_at = {}, None
            for kind in resets.TRACK_LISTS[track]:
                reading = self.read(self.TRACK_ADDRESSES[kind])
                if reading.found and reading.value is not None:
                    lists[kind] = reading.value
                    when = resets._parse(reading.at) if kind in own else None
                    if when is not None and (read_at is None or when < read_at):
                        read_at = when                # the asked list's own read: THE RESET CHECK's second guard
            judged = resets.judge(track, now, last_modified=last_modified, lists_now=lists,
                                  lists_before=resets.lists_before(self._archive(), track, now) if lists else None)
            judged = resets.area_judged(judged, read_at)
            if judged.stale:
                out.append((judged.sentence(), judged.older, name))
        return out, account

    #: The record's row kinds each area of the phone says (the lists whose own read the reset check asks of).
    AREA_KINDS = {"daily crafting": ("dailycrafting_done",), "world bosses": ("worldbosses",),
                  "map chests": ("mapchests",), "dungeons": ("dungeons",), "raids": ("raids",),
                  "wizard's vault": ("wizardsvault_daily", "wizardsvault_weekly")}

    def _archive(self) -> Any:
        """The archive the records are read from (the account reads the rule compares), or None."""
        records = getattr(getattr(self, "servers", None), "records", None)
        root = getattr(records, "root", None)
        return root.parent if root is not None else None

    # -- (b) find anything by name ------------------------------------------------------

    def find(self, name: str, kind: str = "") -> dict[str, Any]:
        """Every record of the game's lists whose name carries the text - no kind cut at 20 items, 8 currencies or 10
        of the rest any more (block 43, section 1(f); his 246): the rows go through the shared page, which says "Rows
        N to M of T" when a page leaves rows out."""
        from ..server import search, wallet_search

        graph = self.graph()
        rows: list[dict[str, Any]] = []
        wanted_kind = plain_key(kind)
        if not wanted_kind or wanted_kind in ("item", "items"):
            for match in search(graph, name, limit=None):
                rows.append({"kind": "item", "id": match["id"], "name": match["name"], "rarity": match["rarity"],
                             "type": match["type"], "held": match.get("held"), "exact": match["exact"]})
        if not wanted_kind or wanted_kind in ("currency", "currencies"):
            for match in wallet_search(graph, name, limit=None):
                rows.append({"kind": "currency", "id": match["id"], "name": match["name"], "held": match["held"],
                             "exact": plain_key(match["name"]) == plain_key(name)})
        for listed in SEARCHED:
            if wanted_kind and wanted_kind not in (listed, listed + "s", listed.rstrip("y") + "ies"):
                continue
            rows.extend(self.names.matching(listed, name, limit=None))
        if not wanted_kind or "mastery" in wanted_kind:
            rows.extend(self.names.mastery_levels(name))
        rows.sort(key=lambda r: (not r.get("exact"), r["kind"] != "item", str(r["name"])))
        if not rows:
            return _answer([f"Nothing in the game's lists is called {name}"], [], [], matches=0)
        exact = [r for r in rows if r.get("exact")]
        pick = exact or rows
        kinds = sorted({r["kind"] for r in pick})
        if len(pick) == 1:
            one = pick[0]
            spoken = [f"{one['name']} is {_a(one['kind'])} {one['kind']}, id {one['id']}"]
        else:
            spoken = [f"{_counted(len(pick), 'thing')} {'are' if len(pick) > 1 else 'is'} called {name}" if exact
                      else f"{_counted(len(rows), 'thing')} carry {name} in their name",
                      # One list, one "and" (block 44, section 1(g); the block-43 check's Finding 8): "They are an
                      # achievement, a finisher, an item and 5 more kinds", never "...a finisher and an item and 5".
                      f"They are {words.listed([_a(k) + ' ' + k for k in kinds], most=3, more='more kinds')}"]
        return _answer(spoken, rows, [], matches=len(rows))

    # -- (c) one item, whole -------------------------------------------------------------

    def item_named(self, text: str) -> tuple[Any, dict[str, Any] | None]:
        """The one item a name (or an id) means - the nine questions' own search."""
        raw = str(text or "").strip()
        if raw.isdigit():
            item = self.graph().reference.items.get(int(raw))
            if item is not None:
                return item, None
        return self.questions._find_item(raw)

    def _not_loaded(self) -> dict[str, Any] | None:
        return self.questions._not_loaded()

    def holdings_now(self, item_id: int) -> tuple[list[dict[str, Any]], list[Reading]]:
        """Every place he holds the item, the servers first: the same places, in the same
        words, as the Item screen's My position."""
        readings: list[Reading] = []
        places: list[dict[str, Any]] = []

        def count(reading: Reading) -> int | None:
            if not reading.found:
                return None
            return sum(int(s.get("count") or 0) for s in reading.value or []
                       if isinstance(s, Mapping) and s.get("id") == item_id)

        for address, place in (("account/materials", "material storage"), ("account/bank", "bank"),
                               ("account/inventory", "shared inventory slots")):
            reading = self.read(address)
            readings.append(reading)
            places.append({"place": place, "count": count(reading),
                           "note": "" if reading.found else reading.problem})
        whole, bag_readings = self.characters_whole()
        readings.extend(bag_readings)
        # The bags as the game answers them now; when it cannot, the holdings record's
        # read of each character's bags - every ten minutes - rather than the whole
        # character record's, which is read every half hour.
        live_bags = any(r.source == "servers" for r in bag_readings)
        worn_total = 0
        for c in whole:
            if live_bags:
                held = sum(int(s.get("count") or 0) for bag in c.get("bags") or () if isinstance(bag, Mapping)
                           for s in bag.get("inventory") or () if isinstance(s, Mapping) and s.get("id") == item_id)
            else:
                bags = self.read(f"characters/{c.get('name')}/inventory")
                held = count(bags) or 0
            worn = sum(int(s.get("count") or 1) for s in c.get("equipment") or ()
                       if isinstance(s, Mapping) and s.get("id") == item_id)
            worn_total += worn
            if held:
                places.append({"place": str(c.get("name")), "count": held, "kind": "character",
                               "note": f"{c.get('profession')} {c.get('level')}"})
            if worn:
                places.append({"place": f"worn by {c.get('name')}", "count": worn, "kind": "equipped", "note": ""})
        armory = self.read("account/legendaryarmory")
        readings.append(armory)
        in_armory = count(armory)
        if in_armory:
            places.append({"place": "the Legendary Armory", "count": in_armory, "note": ""})
        delivery = self.read("commerce/delivery")
        readings.append(delivery)
        box = None
        if delivery.found and isinstance(delivery.value, Mapping):
            box = sum(int(s.get("count") or 0) for s in delivery.value.get("items") or ()
                      if isinstance(s, Mapping) and s.get("id") == item_id)
        places.append({"place": "in the delivery box", "count": box, "note": "" if delivery.found else delivery.problem})
        sells = self.read("commerce/transactions/current/sells")
        readings.append(sells)
        listed = None
        if sells.found:
            listed = sum(int(s.get("quantity") or 0) for s in sells.value or []
                         if isinstance(s, Mapping) and s.get("item_id") == item_id)
        places.append({"place": "on the trading post, listed to sell", "count": listed,
                       "note": "" if sells.found else sells.problem})
        return places, readings

    def prices_now(self, item_id: int) -> tuple[dict[str, Any], Reading | None]:
        reading = self.read("commerce/prices", {"ids": str(item_id)})
        if reading.source == "servers" and isinstance(reading.value, list) and reading.value:
            one = reading.value[0]
            return {"buy": (one.get("buys") or {}).get("unit_price"), "wanted": (one.get("buys") or {}).get("quantity"),
                    "sell": (one.get("sells") or {}).get("unit_price"),
                    "listed": (one.get("sells") or {}).get("quantity"), "at": reading.at,
                    "said": reading.words}, reading
        graph = self.graph()
        price = graph.market.prices.get(int(item_id))
        if price is None:
            return {}, None
        at = price.observed_at or graph.market.prices_at
        taken = _parse(at)
        age = (_now() - taken).total_seconds() / 60 if taken else None
        from .live import age_words, clock_words

        return {"buy": price.buy_price, "wanted": price.buy_quantity, "sell": price.sell_price,
                "listed": price.sell_quantity, "at": at,
                "said": f"from Compass's record of {clock_words(at)}, {age_words(age)}"}, None

    def history_reading(self) -> tuple[Any, tuple[str, ...], Any]:
        """The price history store this answer reads (block 41, sections 4 and 5).

        Where his own settings keep it: the question server works on a copy of his state, and that copy leaves the
        history store out (compass/mcp/world.py SKIPPED_FOLDERS: 6.28 GB), so the copy's own reading would find no
        store at all - the truth of section 4 heard the phone's month say "since 10 September" for it.  The store is
        read, never written, by every reader.  Without his settings (a test's world): the state's own reading, else
        the folder beside the recorder's series."""
        his = getattr(self.world, "his", None)
        if str(getattr(getattr(his, "storage", None), "state_directory", "") or ""):
            from ..viewer import history_for_reading

            return history_for_reading(his)
        own = getattr(self.state, "history_reading", None)
        if callable(own):
            return own()
        root = getattr(getattr(self.state, "series", None), "root", None)
        from pathlib import Path

        return (Path(root).parent / "history" if root else None), ("daily", "hourly", "minute"), None

    def over_time(self, item_id: int, since: _dt.datetime, now: _dt.datetime) -> Any:
        """The ONE reading of the item's price over time (compass.history.over_time; block 41, section 4)."""
        from ..history.over_time import price_over_time

        root, kinds, opener = self.history_reading()
        return price_over_time(int(item_id), series=self.state.series, history_root=root, since=since, until=now,
                               now=now, kinds=kinds, opener=opener)

    def averages(self, item_id: int) -> list[dict[str, Any]]:
        """The average price over a day, a week, a month and a year, each with what it really covers.

        Each is the mean over what the ONE reading of the item's price over time really holds (block 41, section 4):
        the recorder's series wherever it reaches, the history store's figures before it - weighted by time, each
        figure counting for as long as it stood.  A period it does not hold whole says from when it does, and is never
        said as the whole period.  gw2.app's daily figures are read by nothing.
        """
        from ..history.over_time import RECORDER, held_from, mean

        now = _now()
        out = []
        for label, days in (("a day", 1), ("a week", 7), ("a month", 30), ("a year", 365)):
            since = now - _dt.timedelta(days=days)
            try:
                reading = self.over_time(item_id, since, now)
            except Exception:                                    # noqa: BLE001 - a missing history is said
                continue
            start = held_from(reading)
            sell, buy = mean(reading, "sell"), mean(reading, "buy")
            if start is None or (sell is None and buy is None):
                continue
            whole = start <= since
            local = start.astimezone()
            year = since.astimezone().year != now.astimezone().year
            covers = (f"the last {label[2:]}, {_day_words(since, year=year)} to {_day_words(now, year=year)}" if whole else
                      f"since {local.day} {local:%B}, {(now - start).days} days")
            source = " and ".join(
                "Compass's record" if part.kind == RECORDER else
                f"the history store's {part.kind} figures ({' and '.join(part.sources)})"
                for part in reading.parts if part.points)
            out.append({"section": "average", "over": label, "covers": covers, "source": source,
                        "points": sum(part.points for part in reading.parts),
                        "sell": round(sell) if sell is not None else None,
                        "buy": round(buy) if buy is not None else None, "whole": whole})
        return out

    @staticmethod
    def average_words(averages: Sequence[Mapping[str, Any]]) -> str:
        """"The lowest listing averaged 18 silver over the last week, 26 silver over the last month and 27
        silver over the last year" - each figure a whole period."""
        said = []
        for label in ("a week", "a month", "a year"):
            whole = [a for a in averages if a["over"] == label and a.get("whole") and a.get("sell")]
            if not whole:
                continue
            said.append(f"{words.gold(whole[0]['sell'])} over the last {label[2:]}")
        return ("The lowest listing averaged " + words.listed(said)) if said else ""

    def item(self, text: str) -> dict[str, Any]:
        waiting = self._not_loaded()
        if waiting:
            return waiting
        item, problem = self.item_named(text)
        if problem:
            return problem
        graph, ledger = self.state.snapshot()
        places, readings = self.holdings_now(item.id)
        known = [p for p in places if p["count"] is not None]
        total = sum(p["count"] for p in known if p.get("kind") != "equipped")
        worn = sum(p["count"] for p in known if p.get("kind") == "equipped")
        rows: list[dict[str, Any]] = [{"section": "what it is", "item_id": item.id, "item": item.name,
                                       "type": item.type, "rarity": item.rarity, "level": item.level,
                                       "bound": "account bound" if "AccountBound" in item.flags else
                                       ("soulbound" if "SoulbindOnAcquire" in item.flags else ""),
                                       "sellable": graph.tradable(item)[0]}]
        rows.extend({"section": "where you hold it", **p} for p in places if p["count"] or p["count"] is None)
        price, price_reading = self.prices_now(item.id)
        if price_reading is not None:
            readings.append(price_reading)
        if price:
            rows.append({"section": "price now", **{k: price.get(k) for k in ("buy", "wanted", "sell", "listed", "at")},
                         "said": price.get("said")})
        averages = self.averages(item.id)
        rows.extend(averages)
        from ..position import CostBasis, fifo

        trades = ledger.transactions(item.id)
        held_total = total + ledger.listed(item.id) + ledger.in_delivery(item.id)
        basis = fifo(trades, held_now=held_total) if (trades or held_total) else CostBasis()
        rows.append({"section": "what you paid", "average_cost": round(basis.average) if basis.average else None,
                     "priced_units": basis.priced, "bought_units": basis.bought_units, "sold_units": basis.sold_units,
                     "trades_on_record": len(trades), "recorded": ledger.since_text()})
        # The summaries stay summaries and say how much of each they hold (block 43, section 1(f); his 246): a first
        # row "shown": "the 10 newest of 4,012 trades" - the trades tool gives every one.
        if trades:
            rows.append({"section": "your trades", "shown": words.shown_of(SUMMARY_TRADES, len(trades), "trade",
                                                                           "trades", "newest")})
        for trade in sorted(trades, key=lambda t: t.at or _dt.datetime.min.replace(tzinfo=_dt.timezone.utc),
                            reverse=True)[:SUMMARY_TRADES]:
            rows.append({"section": "your trades", "kind": "bought" if trade.is_buy else "sold",
                         "quantity": trade.quantity, "each": trade.unit_price,
                         "when": trade.at.isoformat() if trade.at else ""})
        everywhere = self.state.everywhere(graph)
        ways = list(everywhere.ways(item_id=item.id, name=item.name))
        if ways:
            rows.append({"section": "how to get it", "shown": words.shown_of(SUMMARY_WAYS, len(ways), "way", "ways")})
        for way in ways[:SUMMARY_WAYS]:
            rows.append({"section": "how to get it", "kind": way.kind, "words": way.words, "place": way.place,
                         "chance": way.chance})
        uses = graph.reference.recipes_by_ingredient.get(item.id) or []
        if uses:
            rows.append({"section": "used in", "shown": words.shown_of(SUMMARY_USES, len(uses), "recipe", "recipes")})
        for recipe in uses[:SUMMARY_USES]:
            output = getattr(recipe, "output_item_id", None) or getattr(recipe, "output", None)
            rows.append({"section": "used in", "makes": self.item_name(output) if output else "",
                         "item_id": output, "how": getattr(recipe, "kind", "") or getattr(recipe, "type", "")})
        reservations = self.state.reservations()
        claims = list((reservations.claims.get(item.id) if reservations is not None else None) or ())
        for claim in claims:
            rows.append({"section": "your projects that need it", "project": claim.project, "units": claim.units,
                         "pinned": claim.pinned})
        # -- the words ---------------------------------------------------------------------
        holders = [p for p in known if p["count"] and p.get("kind") != "equipped"
                   and not str(p["place"]).startswith(("on the trading post", "in the delivery box"))]
        spoken = [f"You hold {total:,} {item.name}" if total else f"You hold no {item.name}"]
        if holders:
            spoken.append(words.listed([_in_place(p) for p in sorted(holders, key=lambda p: -p["count"])]))
        unknown = [p["place"] for p in places if p["count"] is None]
        if unknown:
            spoken.append(f"Not read: {words.listed(unknown)}")
        if price and (price.get("buy") or price.get("sell")):
            spoken.append(f"Right now buyers pay {words.gold(price.get('buy'))} and the lowest listing is "
                          f"{words.gold(price.get('sell'))}, {price.get('said')}")
        said_averages = self.average_words(averages)
        if said_averages:
            spoken.append(said_averages)
        if basis.average:
            spoken.append(f"You paid about {words.gold(basis.average)} each on average for the ones on record")
        elif trades:
            spoken.append("Compass has your trades of it but no price to average")
        if claims:
            spoken.append(f"{words.listed([c.project for c in claims])} need{'s' if len(claims) == 1 else ''} it")
        return _answer(spoken[:5], rows, readings, item=item.name, item_id=item.id, held=total, worn=worn,
                       ways=len(ways), used_in=len(uses))

    # -- (d) his trades ----------------------------------------------------------------------

    def _trades_of(self, kinds: Sequence[str], since: _dt.datetime, until: _dt.datetime | None,
                   wanted: Any = None) -> tuple[list[dict[str, Any]], list[Reading]]:
        """EVERY finished trade of his in the range, of the sides asked (block 42, sections 3 to 5): the game's
        servers for their newest page (200 a side, within its 90 days), Compass's own record of his trades (the
        ledger the recorder keeps, every trade it ever saw) for the rest - each trade once, the record's copy of a
        trade the servers listed left out by its transaction id (which never leaves this function).  Without his key
        the record answers the whole history itself.  ``wanted``: an item filter (``item_id -> bool``) or None.

        Each trade: {"section": "bought"|"sold", "item_id", "quantity", "each", "when"} - "from": "servers" only on a
        trade the game's servers listed; "when" ISO in UTC ("...Z")."""
        ledger = None
        rows: list[dict[str, Any]] = []
        readings: list[Reading] = []
        for kind, address in (("bought", "commerce/transactions/history/buys"),
                              ("sold", "commerce/transactions/history/sells")):
            if kind not in kinds:
                continue
            reading = self.read(address, {"page_size": "200"})
            readings.append(reading)
            seen_ids: set[str] = set()
            seen_keys: set[tuple[Any, ...]] = set()
            live = reading.source == "servers"
            for t in reading.value or []:
                if not isinstance(t, Mapping):
                    continue
                if wanted is not None and not wanted(t.get("item_id")):
                    continue
                when = _parse(t.get("purchased") or t.get("created"))
                if when is None or when < since or (until is not None and when > until):
                    continue
                if t.get("id") is not None:
                    seen_ids.add(str(t["id"]))
                seen_keys.add((t.get("item_id"), t.get("price"), t.get("quantity"), when))
                row = {"section": kind, "item_id": t.get("item_id"), "quantity": t.get("quantity"),
                       "each": t.get("price"), "when": _zulu(when)}
                if live:
                    row["from"] = "servers"
                rows.append(row)
            if live:
                # Older than the servers' first page, and older than the game's 90 days: Compass's own record.
                ledger = ledger or self.state.snapshot()[1]
                for trades in ledger.history.values():
                    for t in trades:
                        if t.source != "api" or t.kind != ("history_buy" if kind == "bought" else "history_sell"):
                            continue
                        if t.at is None or t.at < since or (until is not None and t.at > until):
                            continue
                        if wanted is not None and not wanted(t.item_id):
                            continue
                        if (t.key and str(t.key) in seen_ids) or (t.item_id, t.unit_price, t.quantity, t.at) in seen_keys:
                            continue
                        rows.append({"section": kind, "item_id": t.item_id, "quantity": t.quantity,
                                     "each": t.unit_price, "when": _zulu(t.at)})
        rows.sort(key=lambda r: str(r["when"]), reverse=True)
        return rows, readings

    def _trade_span(self, days: Any = None, since: str = "", until: str = "") -> dict[str, Any]:
        """The range a trades question asks (block 42, section 4): ``days`` back (30 when nothing is said), OR
        ``since`` and ``until`` dates, YYYY-MM-DD, his own days - never both ways at once.  {"since", "until" (a moment
        or None: up to now), "words" ("in the last 730 days", "from 1 September 2026 to 30 September 2026"), "said"
        (the range as asked)}.  A range asked wrongly is the asker's to fix (ValueError)."""
        since, until = str(since or "").strip(), str(until or "").strip()
        if (since or until) and days not in (None, ""):
            raise ValueError("say the range one way: days back, or from and to dates - not both")
        if since or until:
            first = _local_day(since, "from") if since else None
            last = _local_day(until, "to") if until else _now().astimezone().replace(hour=0, minute=0, second=0,
                                                                                    microsecond=0)
            if first is not None and first > last:
                raise ValueError(f"from ({since}) comes after to ({until})")
            start = first.astimezone(_dt.timezone.utc) if first is not None else _dt.datetime(2000, 1, 1,
                                                                                              tzinfo=_dt.timezone.utc)
            end = (last + _dt.timedelta(days=1)).astimezone(_dt.timezone.utc) - _dt.timedelta(microseconds=1)
            said_last = until or f"{last:%Y-%m-%d}"
            words_ = (f"from {_day_words(first, year=True)} to {_day_words(last, year=True)}" if first is not None
                      else f"up to {_day_words(last, year=True)}")
            return {"since": start, "until": end, "words": words_,
                    "said": {"from": since or None, "to": said_last} if since else {"to": said_last}}
        if isinstance(days, bool):
            raise ValueError("days must be a whole number")
        try:
            count = 30 if days in (None, "") else int(days)
        except (TypeError, ValueError):
            raise ValueError(f"days must be a whole number, not {days!r}") from None
        if not 1 <= count <= 3650:
            raise ValueError("days must be between 1 and 3,650")
        # "in the last day", never "in the last 1 days" (block 43, section 1(g); his 247).
        return {"since": _now() - _dt.timedelta(days=count), "until": None,
                "words": "in the last day" if count == 1 else f"in the last {count:,} days", "said": {"days": count}}

    def _trade_filter(self, item: Any = "", items: Any = None, kind: str = "",
                      rarity: str = "") -> tuple[Any, str, str, dict[str, Any] | None]:
        """Which items a trades question keeps (block 42, section 5; his 158) - for the rows and the totals alike:
        ``item`` (a name or an id), ``items`` (a list of ids), ``kind`` (the game's item type, the API's words: Weapon,
        Armor, Trinket ...) and ``rarity`` (Junk ... Legendary), combined - type Weapon with rarity Exotic is every
        exotic weapon.  An unknown type or rarity is refused with the list of the known ones; a name that matches
        several items asks which (the nine questions' own search).  Returns (keeps(item_id), or None for every item;
        the words that say the filter; the one item's name when one item alone is asked; the refusal, or None)."""
        given = [v not in (None, "", []) for v in (item, items, kind, rarity)]
        if not any(given):
            return None, "", "", None
        if given[0] or given[2] or given[3]:
            # A name, a type and a rarity are read from the item reference: while it is still loading the answer says
            # so - never "no trades" over a reference not read yet.
            waiting = self._not_loaded()
            if waiting:
                return None, "", "", waiting
        chosen: set[int] | None = None
        said: list[str] = []
        alone = ""
        if given[0]:
            found, problem = self.item_named(str(item))
            if problem:
                return None, "", "", problem
            chosen = {int(found.id)}
            said.append(found.name)
            alone = found.name
        if given[1]:
            try:
                listed = {int(i) for i in (items if isinstance(items, (list, tuple)) else str(items).split(","))}
            except (TypeError, ValueError):
                raise ValueError("items must be a list of item ids, e.g. [19721, 83008]") from None
            chosen = listed if chosen is None else chosen & listed
            said.append(_counted(len(listed), "listed item"))
            alone = ""
        reference = self.graph().reference.items if given[2] or given[3] else {}
        want_type = want_rarity = ""
        if given[2]:
            known = sorted({str(i.type) for i in reference.values()
                            if getattr(i, "type", "") not in ("", "unknown")}) or list(ITEM_TYPES)
            want_type = next((t for t in known if t.lower() == str(kind).strip().lower()), "")
            if not want_type:
                return None, "", "", _answer([f"There is no item type called {kind}",
                                              f"The game's item types are {words.listed(known)}",
                                              "All of them are in known_types"],
                                             [], known_types=known)
        if given[3]:
            want_rarity = next((r for r in RARITIES if r.lower() == str(rarity).strip().lower()), "")
            if not want_rarity:
                return None, "", "", _answer([f"There is no rarity called {rarity}",
                                              f"The game's rarities are {words.listed(list(RARITIES))}",
                                              "All of them are in known_rarities"],
                                             [], known_rarities=list(RARITIES))
        if want_type or want_rarity:
            said.append(" ".join(w for w in (want_rarity.lower(), _type_words(want_type) if want_type else "items")
                                 if w))
            alone = ""

        def keeps(item_id: Any) -> bool:
            try:
                ident = int(item_id)
            except (TypeError, ValueError):
                return False
            if chosen is not None and ident not in chosen:
                return False
            if want_type or want_rarity:
                known_item = reference.get(ident)
                if known_item is None:
                    return False
                if want_type and str(known_item.type) != want_type:
                    return False
                if want_rarity and str(known_item.rarity) != want_rarity:
                    return False
            return True

        return keeps, "; ".join(said), alone, None

    def trades(self, item: Any = "", side: str = "both", days: Any = None, since: str = "", until: str = "",
               items: Any = None, kind: str = "", rarity: str = "") -> dict[str, Any]:
        side = (side or "both").lower()
        span = self._trade_span(days, since, until)
        keeps, filtered, alone, problem = self._trade_filter(item, items, kind, rarity)
        if problem:
            return problem
        kinds = _kinds_of(side)
        rows, readings = self._trades_of(kinds, span["since"], span["until"], keeps)
        said_span = span["words"][:1].upper() + span["words"][1:]
        spoken = []
        for side_ in ("bought", "sold"):
            mine = [r for r in rows if r["section"] == side_]
            if not mine:
                continue
            # Summed over EVERY trade of the range, before any page is cut (block 42, section 3) - the very sum
            # trades_totals' grand total says for the same range, side and filter (section 4).
            units = sum(int(r["quantity"] or 0) for r in mine)
            spent = sum(int(r["quantity"] or 0) * int(r["each"] or 0) for r in mine)
            if alone:
                what = f"{units:,} {alone}"
            else:
                what = (f"{units:,} of {_items_words(len({r['item_id'] for r in mine}))}"
                        + (f" ({filtered})" if filtered else ""))
            spoken.append(f"{said_span} you {side_} {what} for {words.gold(spent)} in all")
        if not spoken:
            spoken = [f"No trades{' of ' + filtered if filtered else ''} {span['words']}"]
        spoken.append(_covers_words(rows))
        return self._trade_rows_answer(spoken, rows, readings, kinds, range=span["said"],
                                       **({"filter": filtered} if filtered else {}))

    def trades_totals(self, side: str = "bought", days: Any = None, since: str = "", until: str = "",
                      item: Any = "", items: Any = None, kind: str = "", rarity: str = "") -> dict[str, Any]:
        """His trades ADDED UP, ONE LINE PER ITEM, over EVERY trade of the range and the side - never a page (block
        42, section 4; his 157, the write-up's "BUILD THIS FIRST"): the item's name and id, how many trades, the
        quantity, the coins in all and the average each (the money sentence and the number), largest coins first;
        the grand total over every item, never paged and always the same sum the trades tool's summary says for the
        same range, side and filter; the range the trades really cover and where they came from.  The item lines are
        paged by the shared rule (compass.mcp.paging).  The filters are the trades tool's (section 5)."""
        kinds = _kinds_of(side)
        span = self._trade_span(days, since, until)
        keeps, filtered, _, problem = self._trade_filter(item, items, kind, rarity)
        if problem:
            return problem
        rows, readings = self._trades_of(kinds, span["since"], span["until"], keeps)
        return self._totals_answer(rows, readings, kinds, span, f" ({filtered})" if filtered else "",
                                   filtered=filtered)

    def _totals_answer(self, rows: list[dict[str, Any]], readings: Sequence[Reading], kinds: Sequence[str],
                       span: Mapping[str, Any], within: str, filtered: str = "") -> dict[str, Any]:
        """``within``: the filter as the summary says it after "different items" (" (exotic weapons)"), or "";
        ``filtered``: the filter's own words for the answer and the sentence with no trades."""
        lines: dict[tuple[str, Any], dict[str, Any]] = {}
        for r in rows:
            key = (r["section"], r["item_id"])
            line = lines.get(key)
            if line is None:
                line = lines[key] = {"section": r["section"], "item_id": r["item_id"],
                                     "item": self.item_name(r["item_id"]), "trades": 0, "quantity": 0, "coins": 0}
            line["trades"] += 1
            line["quantity"] += int(r["quantity"] or 0)
            line["coins"] += int(r["quantity"] or 0) * int(r["each"] or 0)
        made = []
        for line in lines.values():
            line["coins_words"] = words.exact_gold(line["coins"])
            line["each"] = round(line["coins"] / line["quantity"]) if line["quantity"] else None
            line["each_words"] = words.exact_gold(line["each"]) if line["each"] is not None else ""
            made.append(line)
        made.sort(key=lambda l: (-l["coins"], l["section"], str(l["item"])))
        if len(kinds) == 1:
            made = [{k: v for k, v in l.items() if k != "section"} for l in made]
        totals: dict[str, dict[str, Any]] = {}
        for kind in kinds:
            mine = [r for r in rows if r["section"] == kind]
            coins = sum(int(r["quantity"] or 0) * int(r["each"] or 0) for r in mine)
            totals[kind] = {"trades": len(mine), "items": len({r["item_id"] for r in mine}),
                            "quantity": sum(int(r["quantity"] or 0) for r in mine), "coins": coins,
                            "coins_words": words.exact_gold(coins)}
        moments = [r["when"] for r in rows]
        covers = {"first": min(moments) if moments else None, "last": max(moments) if moments else None}
        sources = [w for w, here in (("the game's servers", any(r.get("from") == "servers" for r in rows)),
                                     ("Compass's own record", any(r.get("from") != "servers" for r in rows))) if here]
        said_span = span["words"][:1].upper() + span["words"][1:]
        spoken = []
        for kind in kinds:
            t = totals[kind]
            if t["trades"]:
                spoken.append(f"{said_span} you {kind} {t['quantity']:,} of {_items_words(t['items'])}"
                              f"{within} for {words.gold(t['coins'])} in all, in {_counted(t['trades'], 'trade')}")
        if made:
            top = made[0]
            spoken.append(f"The most coins {'went to' if top.get('section', kinds[0]) == 'bought' else 'came from'} "
                          f"{top['item']}: {words.gold(top['coins'])}")
        if not spoken:
            side_words = f" {kinds[0]}" if len(kinds) == 1 else ""
            spoken = [f"No trades{side_words}{' of ' + filtered if filtered else ''} {span['words']}"]
        spoken.append(_covers_words(rows))
        more: dict[str, Any] = {"side": kinds[0]} if len(kinds) == 1 else {}
        if filtered:
            more["filter"] = filtered
        return _answer(spoken, made, readings, totals=totals, covers=covers, range=span["said"],
                       rows_from=" and ".join(sources) if sources else "no trades to say where from",
                       lines=len(made), **more)

    def _trade_rows_answer(self, spoken: list[str], rows: list[dict[str, Any]], readings: Sequence[Reading],
                           kinds: Sequence[str], **more: Any) -> dict[str, Any]:
        """The trades' rows, lean (block 42, section 3): the side said once when one is asked, the item's name once
        per page in the answer's "items" (compass.mcp.paging), and "from": "servers" only where the servers listed it
        - every other row is Compass's own record, said once in "rows_from"."""
        if len(kinds) == 1:
            rows = [{k: v for k, v in r.items() if k != "section"} for r in rows]
            more["side"] = kinds[0]
        names = {i: self.item_name(i) for i in {r.get("item_id") for r in rows} if i is not None}
        return _answer(spoken, rows, readings, trades=len(rows), rows_from=ROWS_FROM, _names=names, **more)

    # -- (e) the market ----------------------------------------------------------------------

    def market(self, text: str) -> dict[str, Any]:
        waiting = self._not_loaded()
        if waiting:
            return waiting
        if plain_key(text) in ("gems", "gem", "gem exchange", "the gem exchange", "gems to gold", "gold to gems"):
            return self.gem_exchange()
        item, problem = self.item_named(text)
        if problem:
            return problem
        rows: list[dict[str, Any]] = []
        readings: list[Reading] = []
        price, price_reading = self.prices_now(item.id)
        if price_reading is not None:
            readings.append(price_reading)
        if price:
            rows.append({"section": "price now", **{k: price.get(k) for k in ("buy", "wanted", "sell", "listed", "at")}})
        book = self.read("commerce/listings", {"ids": str(item.id)})
        readings.append(book)
        if book.source == "servers" and isinstance(book.value, list) and book.value:
            for side in ("buys", "sells"):
                levels = list(book.value[0].get(side) or [])
                section = f"order book, {'buy orders' if side == 'buys' else 'sell listings'}"
                if levels:
                    rows.append({"section": section, "shown": words.shown_of(SUMMARY_LEVELS, len(levels), "level",
                                                                             "levels", "best")})
                for level in levels[:SUMMARY_LEVELS]:
                    rows.append({"section": section,
                                 "each": level.get("unit_price"), "quantity": level.get("quantity"),
                                 "listings": level.get("listings"), "from": book.words})
        else:
            recorded = self.graph().market.book(item.id)
            if recorded is not None:
                from .live import age_words, clock_words

                taken = _parse(recorded.observed_at)
                age = (_now() - taken).total_seconds() / 60 if taken else None
                said = f"from Compass's record of {clock_words(recorded.observed_at)}, {age_words(age)}"
                for side, tiers, beyond in (("buy orders", recorded.buys, recorded.buys_beyond),
                                            ("sell listings", recorded.sells, recorded.sells_beyond)):
                    every = len(tiers) + int(getattr(beyond, "levels", 0) or 0)
                    if every:
                        rows.append({"section": f"order book, {side}",
                                     "shown": words.shown_of(min(SUMMARY_LEVELS, len(tiers)), every, "level",
                                                             "levels", "best")})
                    for tier in tiers[:SUMMARY_LEVELS]:
                        rows.append({"section": f"order book, {side}", "each": tier.unit_price,
                                     "quantity": tier.quantity, "listings": getattr(tier, "listings", None),
                                     "from": said})
                rows.append({"section": "order book, deeper", "buy_levels_deeper": recorded.buys_beyond.levels,
                             "buy_units_deeper": recorded.buys_beyond.quantity,
                             "sell_levels_deeper": recorded.sells_beyond.levels,
                             "sell_units_deeper": recorded.sells_beyond.quantity, "from": said})
        rows.extend(self.averages(item.id))
        # The last day's points, from the same one reading of its price over time (block 41, section 4).
        now = _now()
        try:
            points = self.over_time(item.id, now - _dt.timedelta(days=1), now).points
        except Exception:                                        # noqa: BLE001
            points = []
        if points:
            rows.append({"section": "history", "shown": words.shown_of(SUMMARY_POINTS, len(points), "point of the last "
                                                                       "day", "points of the last day", "newest")})
        for p in points[-SUMMARY_POINTS:]:
            rows.append({"section": "history", "at": p["t"].isoformat(), "buy": p["buy"], "sell": p["sell"],
                         "wanted": p["wanted"], "listed": p["listed"]})
        spoken = []
        if price:
            spoken.append(f"{item.name}: buyers pay {words.gold(price.get('buy'))} for {_one(price.get('wanted'))}, "
                          f"and {_one(price.get('listed'))} are listed from {words.gold(price.get('sell'))}")
        else:
            spoken.append(f"{item.name} has no trading post price on record")
        said_averages = self.average_words([r for r in rows if r.get("section") == "average"])
        if said_averages:
            spoken.append(said_averages)
        live = [r for r in readings if r.source == "servers"]
        if not live and price:
            spoken.append(f"Prices {price.get('said')}")
        return _answer(spoken, rows, live, item=item.name, item_id=item.id, history_points=len(points))

    def gem_exchange(self) -> dict[str, Any]:
        """What gems cost in gold now, and what gold gems bring - the servers first."""
        coins = self.read("commerce/exchange/coins", {"quantity": "1000000"})
        gems = self.read("commerce/exchange/gems", {"quantity": "400"})
        rows = []
        if coins.source == "servers" and isinstance(coins.value, Mapping):
            rows.append({"section": "gold to gems", "gold_in": 1000000, "gems_out": coins.value.get("quantity"),
                         "coins_per_gem": coins.value.get("coins_per_gem"), "from": coins.words})
        if gems.source == "servers" and isinstance(gems.value, Mapping):
            rows.append({"section": "gems to gold", "gems_in": 400, "coins_out": gems.value.get("quantity"),
                         "coins_per_gem": gems.value.get("coins_per_gem"), "from": gems.words})
        exchange = self.graph().market.exchange
        if not rows and exchange is not None:
            from .live import age_words, clock_words

            taken = _parse(exchange.observed_at)
            age = (_now() - taken).total_seconds() / 60 if taken else None
            said = f"from Compass's record of {clock_words(exchange.observed_at)}, {age_words(age)}"
            buy400 = exchange.coins_to_buy_gems(400)
            sell400 = exchange.coins_for_gems(400)
            rows.append({"section": "gold to gems", "gems_out": 400, "gold_in": buy400, "from": said})
            rows.append({"section": "gems to gold", "gems_in": 400, "coins_out": sell400, "from": said})
        if not rows:
            return _answer(["Compass has no reading of the gem exchange"], [], [coins, gems])
        per_gem = next((r.get("coins_per_gem") for r in rows if r.get("coins_per_gem")), None)
        buy = next((r for r in rows if r["section"] == "gold to gems"), {})
        sell = next((r for r in rows if r["section"] == "gems to gold"), {})
        live = [r for r in (coins, gems) if r.source == "servers"]
        spoken = [f"A gem costs about {words.gold(per_gem)} in gold right now" if per_gem else
                  f"400 gems cost about {words.gold(buy.get('gold_in'))}, and 400 gems sell for about "
                  f"{words.gold(sell.get('coins_out'))}"]
        if not live:
            spoken.append(f"Gem exchange {buy.get('from')}")
        return _answer(spoken, rows, live)

    # -- (f) his drops ---------------------------------------------------------------------------

    def drops(self, day: str = "", until: str = "", character: str = "", map: str = "",  # noqa: A002
              item: str = "") -> dict[str, Any]:
        waiting = self._not_loaded()
        if waiting:
            return waiting
        # A day asked for is that day's rows only (block 40, section 1d; the check of f77132c, Finding 7): with an
        # item, the tab's own search looks across every recorded day unless its dates are set, and the phone
        # answered 106 Box of Lab Equipment rows of 10 to 29 September when asked for 20 September.  Every recorded
        # day only when no day is asked, and the answer says so.
        dates_set = bool(day or until)
        # While the door warms the drops record (block 43, section 4; his 248) a question takes the days that are
        # ready and never judges one itself: the answer says which days it leaves out.
        warming = getattr(self.world, "drops_warming", None)
        warming = warming() if callable(warming) else None
        only = {"ready_only": True} if isinstance(warming, Mapping) else {}
        screen = self.state.drops_screen(since=day, until=until or day, search=item, dates_set=dates_set, **only)
        deadline = time.monotonic() + 25
        while screen.get("working") and time.monotonic() < deadline:
            time.sleep(0.5)
            screen = self.state.drops_screen(since=day, until=until or day, search=item, dates_set=dates_set,
                                             **only)
        from ..screens.drops import KIND_DROP

        rows = []
        for one_day in screen.get("days") or []:
            for row in one_day.get("rows") or []:
                who = str(row.get("who") or "")
                character_of, _, map_of = who.partition(" · ")
                # A drop is what the Drops tab counts as one (its own KIND_DROP); a sale, a
                # purchase, what was used up are its other lines, named by their kind.
                rows.append({"section": "drop" if row.get("kind") == KIND_DROP else str(row.get("kind") or "other"),
                             "day": row.get("day") or one_day.get("day"), "time": row.get("time"),
                             "thing": row.get("name"), "item_id": row.get("item_id"), "quantity": row.get("quantity"),
                             "worth": row.get("worth"), "character": character_of, "map": map_of,
                             "from": row.get("from"), "kind": row.get("kind")})
        if character:
            wanted = plain_key(character)
            rows = [r for r in rows if wanted in plain_key(r.get("character"))]
        if map:
            wanted = plain_key(map)
            rows = [r for r in rows if wanted in plain_key(r.get("map"))]
        drops_only = [r for r in rows if r["section"] == "drop"]
        since, until = screen.get("since") or day or "today", screen.get("until") or ""
        span = f"{since} to {until}" if until and until != since else since
        if screen.get("searched"):
            span = f"every recorded day, {span},"
        spoken = [f"Compass's drop record for {span} has {_counted(len(drops_only), 'drop')}"]
        left_out = [str(d) for d in screen.get("not_ready") or []]
        if left_out and isinstance(warming, Mapping):
            from ..everywhere import DROPS_WARMING
            from ..words import counted

            spoken.insert(0, DROPS_WARMING.format(done=f"{int(warming.get('done') or 0):,}",
                                                  days=counted(int(warming.get("days") or 0), "day"),
                                                  left=counted(len(left_out), "day"), names=words.listed(left_out)))
        if len(rows) > len(drops_only):
            from ..words import counted

            spoken.append(f"It also has {counted(len(rows) - len(drops_only), 'other line')}: "
                          f"{_by_their_own_verbs(r for r in rows if r['section'] != 'drop')}")
        worth = [r for r in drops_only if isinstance(r.get("worth"), (int, float))]
        if worth:
            spoken.append(f"The drops are worth about {words.gold(sum(r['worth'] for r in worth))} at Compass's prices")
            biggest = sorted(worth, key=lambda r: -r["worth"])[:3]
            spoken.append(("The biggest is " if len(biggest) == 1 else "The biggest are ")
                          + words.listed([f"{r['thing']} for {words.gold(r['worth'])}" for r in biggest]))
        elif not rows:
            spoken.append("Nothing in Compass's drop record matches")
        more = {"days_not_ready": left_out} if left_out else {}
        return _answer(spoken, rows, [], read={"drops": words.plain(str(screen.get("subline") or ""))},
                       drops=len(drops_only), lines=len(rows), **more)

    # -- (h) any other address ----------------------------------------------------------------

    def game_api(self, address: str, parameters: Mapping[str, Any] | None = None) -> dict[str, Any]:
        reading = self.read(address, parameters)
        value = reading.value
        rows: list[dict[str, Any]]
        if isinstance(value, list):
            rows = [v if isinstance(v, dict) else {"value": v} for v in value]
        elif isinstance(value, Mapping):
            rows = [dict(value)]
        else:
            rows = [] if value is None else [{"value": value}]
        if not reading.found:
            why = f" ({reading.why_not_live})" if reading.why_not_live else ""
            return _answer([f"That address could not be read: {reading.problem}{why}"], rows, [],
                           address="/v2/" + reading.address)
        spoken = [f"That address answered {_counted(len(rows), 'row')}"]
        return _answer(spoken, rows, [reading], address="/v2/" + reading.address)


# -------------------------------------------------------------- small helpers --

#: The verbs a Drops row's own words begin with where they carry no "verb:" - "bought 100 on the trading post ...",
#: "sold to a vendor", "spent 1,250 Ursus Oblige", "dropped".
_FIRST_WORD_VERBS = frozenset({"bought", "sold", "spent", "moved", "dropped", "swapped", "salvaged", "forged",
                               "crafted", "made", "listed", "collected", "opened", "used"})

#: What a row whose own words carry no verb is counted as, by its kind (block 43, section 1(a); his 202): "971
#: currency changes" and "93 coin changes", never the bare kind ("971 currency", "93 coin").  A move row's words are
#: "not a drop · moved", so it is counted as one of the "moves".  A kind not named here is said as it is.
KIND_WORDS: dict[str, str] = {"currency": "currency changes", "coin": "coin changes", "move": "moves"}
#: ...and one of them: "1 currency change".
_ONE_OF: dict[str, str] = {"currency changes": "currency change", "coin changes": "coin change", "moves": "move"}


def own_verb(row: Mapping[str, Any]) -> str:
    """The verb a row of the Drops tab says itself with (block 40, section 1d): "opened" of "opened: it gave Ursus
    Oblige", "used" of "used: it went into the Mystic Forge", "bought" of "bought 100 on the trading post"; where its
    words carry no verb ("the feed does not say where it came from"), its kind's words: "currency changes"."""
    said = str(row.get("from") or "").strip()
    head, colon, _ = said.partition(": ")
    if colon and head.isalpha():
        return head
    first = said.split(" ", 1)[0] if said else ""
    if first in _FIRST_WORD_VERBS:
        return first
    kind = str(row.get("section") or row.get("kind") or "other")
    return KIND_WORDS.get(kind, kind)


def _by_their_own_verbs(rows: Iterable[Mapping[str, Any]]) -> str:
    """"40 opened, 16 used": the drop record's other lines counted by the verbs they say themselves with, the most
    first (block 40, section 1d; the check of f77132c, Finding 7: "It also has 56 other lines: used." over rows that
    each said "opened: it gave ..."); three at most in one breath."""
    counts: dict[str, int] = {}
    for row in rows:
        verb = own_verb(row)
        counts[verb] = counts.get(verb, 0) + 1
    said = [f"{n:,} {_ONE_OF.get(verb, verb) if n == 1 else verb}"
            for verb, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    shown, rest = said[:words.MOST_LISTED], len(said) - words.MOST_LISTED
    return ", ".join(shown) + (f" and {rest:,} more" if rest > 0 else "")


def _a(noun: str) -> str:
    return "an" if str(noun)[:1].lower() in "aeiou" else "a"


def _one(n: Any) -> str:
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return "an unknown number"


def _mid(low: Any, high: Any) -> int | None:
    if low is None or high is None:
        return None
    return round((int(low) + int(high)) / 2)


def _in_place(place: Mapping[str, Any]) -> str:
    name = str(place["place"])
    if name in ("material storage", "bank", "shared inventory slots") or name.startswith("the "):
        return f"{place['count']:,} in {name if name.startswith('the ') else 'your ' + name}"
    return f"{place['count']:,} on {name}"


def _part_of(whole: Mapping[str, Any], part: str) -> Any:
    """One part of a whole character record, shaped as the character's own address answers it."""
    from .live import _character_part

    if part == "quests":
        return whole.get("quests")
    if part == "heropoints":
        return whole.get("heropoints")
    if part == "sab":
        return whole.get("sab")
    return _character_part(part)([{"kind": "character_record", "name": whole.get("name"), "value": whole}],
                                 character=str(whole.get("name")))


def _character_rows(area: str, name: str, value: Any, look: "LookUps") -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if value is None:
        return [{"section": area, "character": name, "note": "not in this answer"}]
    if area == "bags":
        bags = value.get("bags") if isinstance(value, Mapping) else value
        for bag in bags or []:
            if not isinstance(bag, Mapping):
                continue
            for slot in bag.get("inventory") or []:
                if isinstance(slot, Mapping) and slot.get("id"):
                    rows.append({"section": "bags", "character": name, "item_id": slot["id"],
                                 "item": look.item_name(slot["id"]), "count": slot.get("count") or 1})
            if not bag.get("inventory") and bag.get("id") and bag.get("count"):
                rows.append({"section": "bags", "character": name, "item_id": bag["id"],
                             "item": look.item_name(bag["id"]), "count": bag.get("count")})
    elif area == "gear":
        for slot in (value.get("equipment") if isinstance(value, Mapping) else value) or []:
            if isinstance(slot, Mapping) and slot.get("id"):
                rows.append({"section": "gear", "character": name, "slot": slot.get("slot"),
                             "item_id": slot["id"], "item": look.item_name(slot["id"]),
                             "upgrades": [look.item_name(u) for u in slot.get("upgrades") or []],
                             "infusions": [look.item_name(u) for u in slot.get("infusions") or []],
                             "tabs": slot.get("tabs")})
    elif area == "build":
        for tab in value if isinstance(value, list) else [value]:
            if not isinstance(tab, Mapping):
                continue
            build = tab.get("build") or {}
            specs = [look.names.name("specialization", s.get("id"), str(s.get("id")))
                     for s in build.get("specializations") or [] if isinstance(s, Mapping)]
            rows.append({"section": "build", "character": name, "tab": tab.get("tab"), "active": tab.get("is_active"),
                         "name": build.get("name"), "profession": build.get("profession"),
                         "specializations": specs})
    elif area == "crafting":
        for d in (value.get("crafting") if isinstance(value, Mapping) else value) or []:
            if isinstance(d, Mapping):
                rows.append({"section": "crafting", "character": name, "discipline": d.get("discipline"),
                             "rating": d.get("rating"), "active": d.get("active")})
    elif area == "story":
        for quest_id in value or []:
            quest = look.names.get("quest", quest_id) or {}
            story = look.names.get("story", quest.get("story")) or {}
            rows.append({"section": "story step done", "character": name, "quest_id": quest_id,
                         "step": quest.get("name") or f"story step {quest_id}", "story": story.get("name") or ""})
    elif area == "hero points":
        for point in value or []:
            rows.append({"section": "hero point", "character": name, "id": point})
    elif area == "recipes":
        for recipe_id in (value.get("recipes") if isinstance(value, Mapping) else value) or []:
            rows.append({"section": "recipe", "character": name, "recipe_id": recipe_id})
    else:
        rows.append({"section": area, "character": name, "value": value})
    return rows


def _character_sentence(area: str, name: str, rows: list[dict[str, Any]]) -> str:
    if area == "bags":
        total = sum(int(r.get("count") or 0) for r in rows if r.get("item_id"))
        return f"{name}'s bags hold {_counted(len(rows), 'stack')}, {total:,} items in all"
    if area == "gear":
        return f"{name} is wearing {_counted(len(rows), 'piece')} across every equipment tab"
    if area == "build":
        active = next((r for r in rows if r.get("active")), None)
        return (f"{name} has {_counted(len(rows), 'build tab')}; the active one is {active.get('name') or 'unnamed'}"
                if active else f"{name} has {_counted(len(rows), 'build tab')}")
    if area == "crafting":
        known = [f"{r['discipline']} {r['rating']}" for r in rows if r.get("discipline")]
        return f"{name} crafts {words.listed(known)}" if known else f"{name} has no crafting discipline"
    if area == "story":
        return f"{name} has finished {_counted(len(rows), 'story step')} the game reports"
    if area == "hero points":
        return (f"The game lists {_counted(len(rows), 'hero point')} for {name}; it is known to answer with none "
                f"for every character") if not rows else f"{name} has {_counted(len(rows), 'hero point')}"
    if area == "recipes":
        return f"{name} has learned {_counted(len(rows), 'recipe')}"
    return f"{name}'s {area}: {_counted(len(rows), 'line')}"


def achievement_row(record: Mapping[str, Any], mine: Mapping[str, Any] | None) -> dict[str, Any]:
    bits = record.get("bits") or []
    done_bits = set((mine or {}).get("bits") or [])
    tiers = record.get("tiers") or []
    top = tiers[-1].get("count") if tiers else None
    return {"section": "achievement", "achievement_id": record.get("id"), "achievement": record.get("name"),
            "requirement": record.get("requirement") or "", "done": bool((mine or {}).get("done")),
            "current": (mine or {}).get("current"), "max": (mine or {}).get("max") or top,
            "parts": len(bits), "parts_done": len(done_bits) if bits else None,
            "repeated": (mine or {}).get("repeated"), "started": mine is not None,
            "flags": record.get("flags") or []}


def achievement_sentence(row: Mapping[str, Any]) -> str:
    name = row["achievement"]
    if row["done"]:
        return f"{name} is done"
    if not row["started"]:
        return f"{name} is not started"
    if row.get("parts"):
        return f"{name}: {row.get('parts_done') or 0} of {row['parts']} parts done"
    if row.get("current") is not None and row.get("max"):
        return f"{name}: {row['current']:,} of {row['max']:,}"
    return f"{name} is started"


def _plain_rows(area: str, reading: Reading, look: LookUps) -> list[dict[str, Any]]:
    value = reading.value
    template = reading.template
    if not reading.found:
        return [{"section": area, "address": "/v2/" + reading.address, "note": reading.problem}]
    if template == "account/legendaryarmory":
        return [{"section": "legendary armory", "item_id": v.get("id"), "item": look.item_name(v.get("id")),
                 "count": v.get("count")} for v in value or [] if isinstance(v, Mapping)]
    if template in ("account/worldbosses", "account/mapchests", "account/raids", "account/dungeons",
                    "account/dailycrafting"):
        kind = {"account/worldbosses": "world boss", "account/mapchests": "map chest", "account/raids": "raid",
                "account/dungeons": "dungeon", "account/dailycrafting": "daily craft"}[template]
        return [{"section": f"{kind} done today" if kind != "raid" else "raid encounter done this week",
                 "id": v, "name": look.names.name(kind, v, str(v)) if kind != "raid" else str(v)} for v in value or []]
    if template.startswith("account/wizardsvault/") and template != "account/wizardsvault/listings":
        track = template.rsplit("/", 1)[1]
        rows = [{"section": f"Wizard's Vault {track}", "meta_progress": value.get("meta_progress_current"),
                 "meta_complete": value.get("meta_progress_complete"), "meta_claimed": value.get("meta_reward_claimed")}] \
            if isinstance(value, Mapping) and "meta_progress_current" in value else []
        for o in (value.get("objectives") if isinstance(value, Mapping) else None) or []:
            rows.append({"section": f"Wizard's Vault {track} objective", "title": o.get("title"), "track": o.get("track"),
                         "acclaim": o.get("acclaim"), "progress": o.get("progress_current"),
                         "of": o.get("progress_complete"), "claimed": o.get("claimed")})
        return rows
    if template == "account/wizardsvault/listings":
        return [{"section": "Wizard's Vault listing", "item_id": v.get("item_id"), "item": look.item_name(v.get("item_id")),
                 "count": v.get("item_count"), "type": v.get("type"), "cost": v.get("cost"),
                 "limit": v.get("purchase_limit"), "purchased": v.get("purchased")} for v in value or []]
    if template in ("commerce/transactions/current/buys", "commerce/transactions/current/sells"):
        side = "buy order" if template.endswith("buys") else "sell listing"
        return [{"section": side, "item_id": v.get("item_id"), "item": look.item_name(v.get("item_id")),
                 "quantity": v.get("quantity"), "each": v.get("price"), "since": v.get("created")}
                for v in value or [] if isinstance(v, Mapping)]
    if template == "commerce/delivery":
        rows = [{"section": "delivery box", "coins": (value or {}).get("coins"),
                 "said": words.exact_gold((value or {}).get("coins") or 0)}]
        rows += [{"section": "delivery box", "item_id": v.get("id"), "item": look.item_name(v.get("id")),
                  "count": v.get("count")} for v in (value or {}).get("items") or []]
        return rows
    if template == "account":
        v = value or {}
        rows = [{"section": "account", "name": v.get("name"), "world": v.get("world"), "created": v.get("created"),
                 "hours_played": round((v.get("age") or 0) / 3600, 1), "access": v.get("access"),
                 "fractal_level": v.get("fractal_level"), "wvw_rank": (v.get("wvw") or {}).get("rank") or v.get("wvw_rank"),
                 "commander": v.get("commander"), "daily_ap": v.get("daily_ap"), "monthly_ap": v.get("monthly_ap")}]
        if area == "guilds":
            rows = []
            for guild_id in v.get("guilds") or []:
                one = look.read(f"guild/{guild_id}")
                g = one.value if isinstance(one.value, Mapping) else {}
                rows.append({"section": "guild", "guild_id": guild_id, "name": g.get("name"), "tag": g.get("tag"),
                             "level": g.get("level"), "leader": guild_id in (v.get("guild_leader") or [])})
        return rows
    if template == "account/wvw":
        return [{"section": "WvW", **(value or {})}]
    if isinstance(value, list):
        return [{"section": area, **(v if isinstance(v, Mapping) else {"value": v})} for v in value]
    if isinstance(value, Mapping):
        return [{"section": area, **{k: v for k, v in value.items()}}]
    return [{"section": area, "value": value}]


def _track_of(row: Mapping[str, Any]) -> str:
    """Which of the Wizard's Vault's tracks a row is ("daily", "weekly"), or "" for any other row."""
    section = str(row.get("section") or "")
    for track in ("daily", "weekly"):
        if section.startswith(f"Wizard's Vault {track}"):
            return track
    return ""


def _vault_sentences(readings: Sequence[Reading], older: Mapping[str, str]) -> list[str]:
    """The Wizard's Vault in the checklist's own words (block 41, section 1f; the block-40 check's Finding 18): each
    track's row as ``compass.screens.command.vault_row`` makes it for the checklist - "Wizard's Vault, daily: 2 of
    5 done; the daily meta is 2 of 4", then what is not done yet, said the phone's way (three at most in one
    breath); a track whose list is the day's or the week's before the reset says so and leaves its not-yet out."""
    from types import SimpleNamespace

    from ..screens.command import vault_row

    panels = {}
    for reading in readings:
        track = str(reading.address or "").rsplit("/", 1)[-1]
        if track in ("daily", "weekly") and reading.found and isinstance(reading.value, Mapping):
            panels[f"wizardsvault_{track}"] = reading.value
    account = SimpleNamespace(**{name: panels.get(name) for name in ("wizardsvault_daily", "wizardsvault_weekly")},
                              area_observed=lambda area: area in panels)
    said: list[str] = []
    for track in ("daily", "weekly"):
        if f"wizardsvault_{track}" not in panels:
            continue
        row = vault_row(account, track)
        # "; " and never ", and ": a done meta says "done, 4 of 4", and three commas with an "and" read as a list
        # longer than one breath (words.problems).
        meta = f"; {row['meta']}" if row.get("meta") else ""
        if older.get(track):
            said.append(f"{row['name']}, {older[track]} list: {row['state']}{meta}")
            continue
        said.append(f"{row['name']}: {row['state']}{meta}")
        if row.get("left"):
            said.append("Not yet: " + words.listed(row["left"]))
    return said or ["Wizard's Vault: no objectives on record"]


def _plain_list_words(area: str, said: str) -> str:
    """The list itself, after the reset sentence: "2 map chests, Convergence and Inner Nayos" out of "Done
    today: 2 map chests, ..." (block 34, section 9)."""
    for lead in ("Done today: ", "Raid encounters done this week: ", "Wizard's Vault: "):
        if said.startswith(lead):
            rest = said[len(lead):]
            return counted_of(int(rest.replace(",", "")), "raids") if lead.startswith("Raid") else rest
    return said


def _plain_sentence(area: str, rows: list[dict[str, Any]], readings: Sequence[Reading], look: LookUps) -> str:
    missing = [r for r in readings if not r.found]
    if missing and len(missing) == len(readings):
        return f"Compass cannot say your {area}: {missing[0].problem}"
    if area == "legendary armory":
        return f"Your Legendary Armory holds {_counted(len(rows), 'legendary', 'legendaries')}"
    if area in ("world bosses", "map chests", "dungeons", "daily crafting"):
        return (f"Done today: {counted_of(len(rows), area)}"
                + (f", {words.listed([r['name'] for r in rows[:3]])}" if rows else ""))
    if area == "raids":
        return f"Raid encounters done this week: {len(rows):,}"
    if area == "wizard's vault":
        daily = next((r for r in rows if r.get("section") == "Wizard's Vault daily"), None)
        weekly = next((r for r in rows if r.get("section") == "Wizard's Vault weekly"), None)
        parts = []
        if daily:
            parts.append(f"daily {daily['meta_progress']} of {daily['meta_complete']}")
        if weekly:
            parts.append(f"weekly {weekly['meta_progress']} of {weekly['meta_complete']}")
        return "Wizard's Vault: " + (words.listed(parts) if parts else "no objectives on record")
    if area == "trading post orders":
        buys = [r for r in rows if r["section"] == "buy order"]
        sells = [r for r in rows if r["section"] == "sell listing"]
        return f"You have {_counted(len(buys), 'buy order')} and {_counted(len(sells), 'sell listing')} open"
    if area == "delivery box":
        coins = rows[0].get("said") if rows else "no coin"
        items = [r for r in rows if r.get("item_id")]
        return f"Your delivery box holds {coins} and {_counted(len(items), 'item')}"
    if area == "unlocked recipes":
        return f"Your account has {_counted(len(rows), 'recipe')} unlocked"
    if area in ("account", "wvw"):
        v = rows[0] if rows else {}
        if area == "wvw":
            rank = next((r.get("wvw_rank") for r in rows if r.get("wvw_rank") is not None), None)
            return f"Your WvW rank is {rank}" if rank is not None else "Compass has no WvW rank on record"
        return (f"Your account {v.get('name')}: fractal level {v.get('fractal_level')}, WvW rank {v.get('wvw_rank')}, "
                f"{v.get('hours_played'):,} hours played")
    if area == "guilds":
        return f"You are in {_counted(len(rows), 'guild')}: {words.listed([str(r.get('name')) for r in rows[:3]])}"
    return f"Your {area}: {_counted(len(rows), 'line')}"


__all__ = ["LookUps", "AREA_WORDS", "area_of", "said_from", "achievement_row", "achievement_sentence"]
