"""Account state: what makes the conversion graph personal.

Characters and their crafting disciplines, recipes unlocked on the account,
the wallet, and which daily-limited crafts are already done today.  Fetched
by the recorder alongside holdings (the characters request is shared), and
snapshotted like everything else so "as of when?" is always answerable.

Missing never means zero here either.  Every area carries one of three
states, and the graph words its answers accordingly:

* **observed** - the latest snapshot read it;
* **not observed since T** - the latest snapshot could not read it, and T is
  the last snapshot that did ("wallet not recorded since 09:51, cannot say");
* **never looked** - no snapshot has ever read it.

The graph reads the *latest* snapshot; it never calls the API itself.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from gw2api.client import BulkResult, GW2Client
from gw2api.errors import GW2Error
from gw2api.ratelimit import Priority

from .archive import iter_snapshot
from .holdings import area_row
from .manifest import parse_time

#: Feature names (gw2api.permissions) the account snapshot needs beyond holdings.
ACCOUNT_FEATURES: tuple[str, ...] = ("account_recipes", "wallet", "daily_crafting", "masteries", "achievements")

#: /v2/dailycrafting ids -> the item they limit.  A fixed table, because the
#: ids are not derivable from names: the API says ``lump_of_mithrilium`` (one
#: L) for "Lump of Mithrillium" (two), and several names also belong to
#: unrelated container items.
DAILY_CRAFT_ITEMS: dict[str, int] = {
    "charged_quartz_crystal": 43772,
    "glob_of_elder_spirit_residue": 46744,
    "lump_of_mithrilium": 46742,
    "spool_of_silk_weaving_thread": 46740,
    "spool_of_thick_elonian_cord": 46745,
}
DAILY_ITEM_SLUGS: dict[int, str] = {item_id: slug for slug, item_id in DAILY_CRAFT_ITEMS.items()}


@dataclass(frozen=True)
class Address:
    """One /v2 address that needs his key, and what recording it means.

    The API's own list of addresses (https://api.guildwars2.com/v2.json, read
    20 September) carries 77 that need a key.  This is the table of the ones
    this block added, each read whole, each its own area so that one refusal
    never costs the others (block 11, section 12).
    """

    endpoint: str              # account/outfits
    area: str                  # the area name in the snapshot, and on the health window
    kind: str                  # the row kind written
    scopes: tuple[str, ...]    # the permissions the wiki's API page says it wants
    words: str                 # what a problem about it is called, in his words


#: Every address added on 20 September, in the API's own order.  The permissions
#: are the ones the wiki's API:2 page for each address names (read the same
#: day); his own key carries all eleven, so none of these is skipped on this PC.
EVERYTHING_ELSE: tuple[Address, ...] = (
    Address("account/buildstorage", "buildstorage", "buildstorage", ("account", "builds"),
            "the build storage"),
    Address("account/dyes", "dyes", "dyes", ("account", "unlocks"), "unlocked dyes"),
    Address("account/emotes", "emotes", "emotes", ("account",), "unlocked emotes"),
    Address("account/finishers", "finishers", "finishers", ("account", "unlocks"),
            "unlocked finishers"),
    Address("account/gliders", "gliders", "gliders", ("account", "unlocks"), "unlocked gliders"),
    Address("account/home/cats", "home_cats", "home_cats", ("account", "progression", "unlocks"),
            "the cats in the home instance"),
    Address("account/home/nodes", "home_nodes", "home_nodes", ("account", "progression", "unlocks"),
            "the gathering nodes in the home instance"),
    Address("account/homestead/decorations", "homestead_decorations", "homestead_decorations",
            ("account", "unlocks"), "homestead decorations"),
    Address("account/homestead/glyphs", "homestead_glyphs", "homestead_glyphs",
            ("account", "unlocks"), "homestead glyphs"),
    Address("account/jadebots", "jadebots", "jadebots", ("account", "unlocks"),
            "unlocked jade bot skins"),
    Address("account/luck", "luck", "luck", ("account", "progression", "unlocks"),
            "the luck consumed"),
    Address("account/mailcarriers", "mailcarriers", "mailcarriers", ("account", "unlocks"),
            "unlocked mail carriers"),
    Address("account/minis", "minis", "minis", ("account", "unlocks"), "unlocked miniatures"),
    Address("account/mounts/skins", "mount_skins", "mount_skins", ("account", "unlocks"),
            "unlocked mount skins"),
    Address("account/mounts/types", "mount_types", "mount_types", ("account", "unlocks"),
            "unlocked mounts"),
    Address("account/novelties", "novelties", "novelties", ("account", "unlocks"),
            "unlocked novelties"),
    Address("account/outfits", "outfits", "outfits", ("account", "unlocks"), "unlocked outfits"),
    Address("account/progression", "progression", "progression", ("progression", "unlocks"),
            "account progression (luck and the like)"),
    Address("account/pvp/heroes", "pvp_heroes", "pvp_heroes", ("account", "unlocks"),
            "unlocked PvP heroes"),
    Address("account/skiffs", "skiffs", "skiffs", ("account", "unlocks"), "unlocked skiff skins"),
    Address("account/titles", "titles", "titles", ("account", "unlocks"), "unlocked titles"),
    Address("account/wizardsvault/special", "wizardsvault_special", "wizardsvault_special",
            ("account", "progression"), "the Wizard's Vault's special objectives"),
    Address("account/wvw", "account_wvw", "account_wvw", ("account", "wvw"),
            "the WvW team and guild"),
    Address("commerce/delivery", "delivery", "delivery", ("account", "tradingpost"),
            "the trading post delivery box"),
    Address("pvp/stats", "pvp_stats", "pvp_stats", ("account", "pvp"), "PvP statistics"),
    Address("pvp/standings", "pvp_standings", "pvp_standings", ("account", "pvp"),
            "PvP standings"),
    Address("tokeninfo", "key", "key", ("account",), "what this API key carries"),
)

#: The games themselves are a list of ids that has to be expanded, and the
#: guilds need one request each, so they are read by hand below.
PVP_GAMES = Address("pvp/games", "pvp_games", "pvp_game", ("account", "pvp"),
                    "the last PvP games")
GUILDS = Address("guild/:id", "guilds", "guild", ("account", "guilds"),
                 "the guilds this account is in")
#: The guild's own books.  The wiki's API pages: each wants the ``guilds`` scope
#: AND a key from that guild's leader, so on an account that leads none of its
#: guilds they can only ever be recorded as refused.
GUILD_LEADER_ONLY: tuple[str, ...] = ("log", "members", "ranks", "stash", "storage", "teams",
                                      "treasury", "upgrades")
#: What is left in the API's list once these are added: two addresses the API
#: itself marks not active (account/mail, characters/:id/dungeons), one that
#: makes a key rather than reading anything (createsubtoken), and the character
#: sub-addresses that arrive inside the whole character record for free.
NOT_IN_THE_GAME: tuple[str, ...] = ("account/mail", "characters/:id/dungeons")
NOT_A_READ: tuple[str, ...] = ("createsubtoken",)

#: Which areas of the account snapshot the fast cycle reads.  Characters come
#: free with the holdings request, and carry what he is wearing and what each
#: one can craft; the wallet is what he can spend.  Both move every hour he
#: plays.
FAST_AREAS: tuple[str, ...] = ("characters", "wallet")

#: What the slow cycle reads: what he has unlocked, trained and finished.  These
#: move a few times a week, and story and hero points cost two requests per
#: character, so they are read every half hour rather than every ten minutes.
SLOW_AREAS: tuple[str, ...] = ("recipes", "dailycrafting", "masteries", "achievements",
                               "mastery_points", "armory", "story", "hero_points",
                               "wizardsvault", "wizardsvault_daily", "wizardsvault_weekly",
                               "mapchests", "worldbosses", "dungeons", "raids", "skins",
                               "account",
                               # His world's WvW match (block 40, section 5): key-less, by the world the
                               # account row names, so the box's WvW row has its start and end.
                               "wvw_match",
                               # Everything else the game says about him (block
                               # 11, section 12): one address, one area, so one
                               # refusal never costs the others.
                               *(one.area for one in EVERYTHING_ELSE),
                               "pvp_games", "guilds", "sab", "character_records")

#: Which rows each area writes, so a snapshot that did not ask about an area can
#: be filled in from the last one that did.
AREA_ROWS: dict[str, tuple[str, ...]] = {
    "characters": ("character", "equipped", "socketed"),
    # The whole of each character, on the slow cycle: what the plan reads is
    # above, this is everything else the game said (block 11, section 12).
    "character_records": ("character_record",),
    "recipes": ("recipes",),
    # Which skins the wardrobe has unlocked.  The one thing the API can confirm
    # about a gem store offer: for an outfit, an emote or a tome it says
    # nothing, and "cannot tell" is then the whole truth.
    "skins": ("skins",),
    "wallet": ("wallet",),
    "dailycrafting": ("dailycrafting_done",),
    "masteries": ("masteries",),
    "achievements": ("achievements",),
    "mastery_points": ("mastery_points",),
    "armory": ("armory",),
    # The checklist's own lists.  Each is a day's or a week's doing, and an
    # empty answer is a real answer - "nothing yet today" - which is why the
    # area row matters: unread and none done must never read the same.
    "wizardsvault_daily": ("wizardsvault_daily",),
    "wizardsvault_weekly": ("wizardsvault_weekly",),
    "mapchests": ("mapchests",),
    "worldbosses": ("worldbosses",),
    "dungeons": ("dungeons",),
    "raids": ("raids",),
    "story": ("character_story",),
    "hero_points": ("character_hero_points",),
    "wizardsvault": ("wizardsvault_listing",),
    "account": ("account",),
    "wvw_match": ("wvw_match",),
    # Everything the game says about him that Compass did not keep before
    # (block 11, section 12).  Each area writes one row of its own kind.
    **{one.area: (one.kind,) for one in EVERYTHING_ELSE},
    "pvp_games": (PVP_GAMES.kind,),
    "guilds": (GUILDS.kind,),
    "sab": ("character_sab",),
}

#: How many older snapshots to look back through for "not recorded since".
LOOKBACK_SNAPSHOTS = 60

#: An item on its way to the bank or storage keeps counting (block 55, section 1; THE list item 200; his 407): the
#: game's API drops a thing from a character's bags the moment he deposits it and lists it in the bank or material
#: storage minutes later - on 10 October at least 3.5 and at most 12.5 minutes for Gift of Amnytas and Gift of
#: Skywatch Archipelago, and the plan went from "done" back to "have 0" while he stood at the bank.  Units a read lost
#: from a character's bags (or the shared slots), with no use of them in the drops record and the drops record
#: hearing that character between the two reads, keep counting for at most this long after the read that lost them,
#: or until a read lists them again, whichever comes first.
ON_ITS_WAY_MINUTES = 20
#: The game's API is up to about five minutes behind the game (screens.projects.ACCOUNT_FLOOR): a use heard up to this
#: long before the earlier read can still be what the later read lost, so the drops record is searched from then.  It
#: can only hold fewer units, never more.
API_BEHIND_MINUTES = 5
#: Where such units are, in the holdings (``Holding.by_location``'s key) and on every screen that names a place.
ON_ITS_WAY = "on its way to your bank or storage"
ON_ITS_WAY_NOTE = "the game lists it there a few minutes late"
#: What a plan line whose have counts such units adds to its how-where-who words; the count his.
ON_ITS_WAY_WORDS = " · {count:,} " + ON_ITS_WAY + ": " + ON_ITS_WAY_NOTE


def fetch_characters(client: GW2Client, *, priority: Priority = Priority.ACCOUNT_SYNC) -> BulkResult:
    """Every character's summary in one bulk request (bags, crafting, level, ...)."""
    names = [str(n) for n in client.get_index("characters", priority=priority, use_cache=False)]
    return client.get_ids("characters", names, priority=priority, id_field="name", use_cache=False)


def _character_rows(client: GW2Client, rows: list[dict[str, Any]], problems: list[str],
                    priority: Priority, characters: BulkResult | None = None) -> None:
    """Each character: level, profession, what it can craft, what it is wearing."""
    try:
        result = characters if characters is not None else fetch_characters(client, priority=priority)
        # The names the index returned, and how many (block 18, section 7): what
        # lets "can every character be read by name?" follow the account as he
        # makes and deletes characters, rather than a number written down once.
        said = area_row("characters", True)
        named = [str(n) for n in (getattr(result, "requested_ids", ()) or ())]
        if not named:
            named = [str(r.get("name") or r.id) for r in result.records] + [str(n) for n in result.missing_ids]
        said["names"] = named
        said["count"] = len(named)
        rows.append(said)
        for record in result.records:
            rows.append({
                "kind": "character",
                "name": str(record.get("name") or record.id),
                "level": record.get("level"),
                "profession": record.get("profession"),
                "race": record.get("race"),
                "age_seconds": record.get("age"),
                "last_modified": record.get("last_modified"),
                "crafting": [
                    {"discipline": c.get("discipline"), "rating": c.get("rating"), "active": c.get("active")}
                    for c in (record.get("crafting") or ()) if isinstance(c, Mapping)
                ],
            })
            # What this character is wearing.  Not a holding - it is not for
            # sale - but very much something he owns, and a plan that offers to
            # buy him a precursor he is carrying is wrong.
            #
            # Every slot, and what is socketed in each piece.  An infusion in a
            # ring is not in his bags and is not in the armory: without this it
            # is nowhere, and a drop of one he already owns would look like a
            # drop of one he does not.  The jade bot's own slots (PowerCore and
            # SensoryArray) are slots like any other and arrive with the rest.
            who = str(record.get("name") or record.id)
            for slot in record.get("equipment") or ():
                # No id is an empty slot; an id of nought is not an item either,
                # and counting it would put a thing that does not exist in his
                # gear for ever.
                if not isinstance(slot, Mapping) or not slot.get("id"):
                    continue
                where = str(slot.get("location") or "")
                name_of_slot = str(slot.get("slot") or "")
                upgrades = [int(i) for i in (slot.get("upgrades") or ()) if str(i).isdigit()]
                infusions = [int(i) for i in (slot.get("infusions") or ()) if str(i).isdigit()]
                rows.append({"kind": "equipped", "item_id": int(slot["id"]),
                             "count": int(slot.get("count") or 1),
                             "character": who, "slot": name_of_slot,
                             "location": where,
                             "upgrades": upgrades, "infusions": infusions})
                # The socketed ids get rows of their own, so the account can
                # total them without anybody unpacking a list at read time.
                for kind_of, ids in (("upgrade", upgrades), ("infusion", infusions)):
                    for socketed in ids:
                        rows.append({"kind": "socketed", "item_id": socketed, "count": 1,
                                     "character": who, "slot": name_of_slot,
                                     "location": where, "what": kind_of,
                                     "in_item": int(slot["id"])})
        for name in result.missing_ids:
            problems.append(f"character {name}: did not come back")
            rows.append(area_row(f"character:{name}", False, "did not come back"))
        for exc in result.errors:
            problems.append(f"characters: {exc}")
    except GW2Error as exc:
        problems.append(f"characters: {exc}")
        rows.append(area_row("characters", False, str(exc)))


def fetch_account_rows(client: GW2Client, *, characters: BulkResult | None = None,
                       priority: Priority = Priority.ACCOUNT_SYNC,
                       areas: Iterable[str] | None = None,
                       world: int | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """``(rows, problems)`` for the account snapshot.  Each area on its own,
    each recorded as observed or not.

    ``areas`` says which to read, and defaults to all of them.  The recorder
    reads the fast ones every ten minutes and the slow ones every half hour, so
    most snapshots carry only part of the account; a snapshot that did not ask
    about an area writes nothing for it at all, and the loader then keeps what
    the last snapshot that did ask said, with that snapshot's date.

    His WvW match is read for the world the account row just read names, or ``world`` where the account is not
    asked (block 40, section 5).
    """
    wanted = set(areas) if areas is not None else set(FAST_AREAS) | set(SLOW_AREAS)
    rows: list[dict[str, Any]] = []
    problems: list[str] = []

    if "characters" in wanted:
        _character_rows(client, rows, problems, priority, characters)

    def area(name: str, endpoint: str, area_name: str, row_kind: str,
             answers_with_a_record: bool = False) -> None:
        """``answers_with_a_record`` for the endpoints that answer with the
        record itself rather than a list, as ``/v2/account`` does: the client
        wraps a list under ``value`` but leaves an object's fields where they
        are, so reading ``value`` from one of those finds nothing at all.
        """
        try:
            record = client.get_one(endpoint, priority=priority, use_cache=False)
            if answers_with_a_record:
                payload = record.payload if isinstance(record.payload, Mapping) else {}
                rows.append({"kind": row_kind, "value": dict(payload)})
            else:
                rows.append({"kind": row_kind, "value": record.get("value")})
            rows.append(area_row(area_name, True))
        except GW2Error as exc:
            problems.append(f"{name}: {exc}")
            rows.append(area_row(area_name, False, str(exc)))

    if "recipes" in wanted:
        area("unlocked recipes", "account/recipes", "recipes", "recipes")
    if "skins" in wanted:
        area("unlocked skins", "account/skins", "skins", "skins")
    if "wallet" in wanted:
        area("wallet", "account/wallet", "wallet", "wallet")
    if "dailycrafting" in wanted:
        area("daily crafting done today", "account/dailycrafting", "dailycrafting", "dailycrafting_done")
    if "masteries" in wanted:
        area("masteries", "account/masteries", "masteries", "masteries")
    # What the checklist ticks off by itself.  The wiki's API:2 pages, read
    # 2026-09-13: mapchests and worldbosses reset at the daily reset and answer
    # [] when nothing is done; dungeons are **paths**, not dungeons; raids are
    # **encounters**, not wings, and reset weekly.
    if "wizardsvault_daily" in wanted:
        area("Wizard's Vault daily objectives", "account/wizardsvault/daily",
             "wizardsvault_daily", "wizardsvault_daily", answers_with_a_record=True)
    if "wizardsvault_weekly" in wanted:
        area("Wizard's Vault weekly objectives", "account/wizardsvault/weekly",
             "wizardsvault_weekly", "wizardsvault_weekly", answers_with_a_record=True)
    if "mapchests" in wanted:
        area("Hero's Choice Chests today", "account/mapchests", "mapchests", "mapchests")
    if "worldbosses" in wanted:
        area("world bosses today", "account/worldbosses", "worldbosses", "worldbosses")
    if "dungeons" in wanted:
        area("dungeon paths today", "account/dungeons", "dungeons", "dungeons")
    if "raids" in wanted:
        area("raid encounters this week", "account/raids", "raids", "raids")
    # What a plan needs to know before it can call a step done or blocked.  Each
    # on its own, so one refusal never costs the others.
    if "achievements" in wanted:
        area("achievement progress", "account/achievements", "achievements", "achievements")
    if "armory" in wanted:
        _legendary_armory(client, rows, problems, priority)
    if "mastery_points" in wanted:
        _mastery_points(client, rows, problems, priority)
    if "story" in wanted or "hero_points" in wanted:
        _story_and_hero_points(client, rows, problems, priority)
    if "wizardsvault" in wanted:
        _wizardsvault(client, rows, problems, priority)
    if "account" in wanted:
        _the_account(client, rows, problems, priority)
    if "wvw_match" in wanted:
        said = next((r.get("value") for r in rows if r.get("kind") == "account"), None)
        _the_wvw_match(client, rows, problems, priority,
                       (said or {}).get("world") if isinstance(said, Mapping) else world or None)
    # Everything else the game says about him, each address its own area (block
    # 11, section 12).
    for address in EVERYTHING_ELSE:
        if address.area not in wanted:
            continue
        missing = _permissions_missing(client, address)
        if missing:
            rows.append(area_row(address.area, False, _NO_PERMISSION.format(
                what=address.words, permission=_permission_words(missing))))
            continue
        _one_address(client, address, rows, problems, priority)
    if PVP_GAMES.area in wanted:
        _pvp_games(client, rows, problems, priority)
    if GUILDS.area in wanted:
        _guilds(client, rows, problems, priority)
    if "sab" in wanted:
        _sab(client, rows, problems, priority)
    if "character_records" in wanted:
        _character_records(client, rows, problems, priority)
    return rows, problems


#: What an area says when the key cannot reach it.  Said once, and then it is
#: not asked again: a permission cannot be added to a key that exists, so
#: asking every half hour would only buy the same refusal (block 11, section 12).
_NO_PERMISSION = ("not asked: this API key does not carry the {permission}, which {what} "
                  "needs. A key's permissions cannot be changed; make a new key with that box "
                  "ticked.")


def _permission_words(missing: tuple[str, ...]) -> str:
    """"unlocks permission", "progression and unlocks permissions"."""
    names = [str(one) for one in missing]
    if len(names) == 1:
        return f"{names[0]} permission"
    return f"{', '.join(names[:-1])} and {names[-1]} permissions"
#: ...and what one says when the game itself wants more than a permission.
_NOT_THE_LEADER = ("not asked: the game gives this only to a key belonging to that guild's "
                   "leader, and this account leads none of its guilds")


def _permissions_missing(client: GW2Client, address: "Address") -> tuple[str, ...]:
    """Which of the permissions this address wants the key does not carry.

    One cached request for the whole run: ``/v2/tokeninfo`` answers once and the
    client keeps it.  A key that cannot be asked at all is not treated as a
    refusal - the address is tried, and the API's own answer decides.
    """
    try:
        info = client.token_info()
    except GW2Error:
        return ()
    carried = {str(p).lower() for p in (info.permissions or ())}
    if not carried:
        return ()
    return tuple(s for s in address.scopes if s.lower() not in carried)


def _whatever_came_back(record: Any) -> Any:
    """A list arrives wrapped under ``value``; a record arrives as itself."""
    payload = record.payload if isinstance(record.payload, Mapping) else {}
    if len(payload) == 1 and "value" in payload:
        return payload["value"]
    return dict(payload)


def _one_address(client: GW2Client, address: "Address", rows: list[dict[str, Any]],
                 problems: list[str], priority: Priority) -> None:
    """One address, kept whole, with its own area row (block 11, section 12)."""
    try:
        record = client.get_one(address.endpoint, priority=priority, use_cache=False)
        value = _whatever_came_back(record)
        if address.kind == "key":
            # The key's own record, minus the key's id: the permissions, the
            # name he gave it and when it was made are the useful part, and the
            # id is the front of the key itself.
            value = {k: v for k, v in dict(value).items() if k != "id"}
        rows.append({"kind": address.kind, "value": value})
        rows.append(area_row(address.area, True))
    except GW2Error as exc:
        problems.append(f"{address.words}: {exc}")
        rows.append(area_row(address.area, False, str(exc)))


def _pvp_games(client: GW2Client, rows: list[dict[str, Any]], problems: list[str],
               priority: Priority) -> None:
    """The last PvP games the game still remembers: ids, then the games themselves."""
    missing = _permissions_missing(client, PVP_GAMES)
    if missing:
        rows.append(area_row(PVP_GAMES.area, False, _NO_PERMISSION.format(
            what=PVP_GAMES.words, permission=_permission_words(missing))))
        return
    try:
        ids = [str(i) for i in client.get_index(PVP_GAMES.endpoint, priority=priority, use_cache=False)]
    except GW2Error as exc:
        problems.append(f"{PVP_GAMES.words}: {exc}")
        rows.append(area_row(PVP_GAMES.area, False, str(exc)))
        return
    if not ids:
        rows.append(area_row(PVP_GAMES.area, True))
        return
    try:
        result = client.get_ids(PVP_GAMES.endpoint, ids, priority=priority, use_cache=False)
    except GW2Error as exc:
        problems.append(f"{PVP_GAMES.words}: {exc}")
        rows.append(area_row(PVP_GAMES.area, False, str(exc)))
        return
    for record in result.records:
        payload = record.payload if isinstance(record.payload, Mapping) else {}
        rows.append({"kind": PVP_GAMES.kind, "id": str(record.id), "value": dict(payload)})
    rows.append(area_row(PVP_GAMES.area, True))


def _guilds(client: GW2Client, rows: list[dict[str, Any]], problems: list[str],
            priority: Priority) -> None:
    """What the key may see of his guilds.

    ``/v2/guild/:id`` answers for any guild he is in, with more fields when the
    key belongs to its leader.  The eight books under it - the log, the members,
    the stash, the treasury and the rest - are the leader's alone, so on an
    account that leads none of its guilds they are recorded as refused, once,
    rather than asked for every half hour (block 11, section 12).
    """
    missing = _permissions_missing(client, GUILDS)
    if missing:
        rows.append(area_row(GUILDS.area, False, _NO_PERMISSION.format(
            what=GUILDS.words, permission=_permission_words(missing))))
        return
    try:
        record = client.get_one("account", priority=priority, use_cache=False)
        payload = record.payload if isinstance(record.payload, Mapping) else {}
    except GW2Error as exc:
        problems.append(f"{GUILDS.words}: {exc}")
        rows.append(area_row(GUILDS.area, False, str(exc)))
        return
    guilds = [str(g) for g in (payload.get("guilds") or ())]
    leads = {str(g) for g in (payload.get("guild_leader") or ())}
    ok = True
    for guild_id in guilds:
        try:
            one = client.get_one(f"guild/{guild_id}", priority=priority, use_cache=False)
            body = one.payload if isinstance(one.payload, Mapping) else {}
            rows.append({"kind": GUILDS.kind, "id": guild_id, "leader": guild_id in leads,
                         "value": dict(body)})
        except GW2Error as exc:
            ok = False
            problems.append(f"guild {guild_id}: {exc}")
    for book in GUILD_LEADER_ONLY:
        area = f"guild_{book}"
        if not leads:
            rows.append(area_row(area, False, _NOT_THE_LEADER))
            continue
        good = True
        for guild_id in sorted(leads):
            try:
                one = client.get_one(f"guild/{guild_id}/{book}", priority=priority, use_cache=False)
                rows.append({"kind": f"guild_{book}", "id": guild_id,
                             "value": _whatever_came_back(one)})
            except GW2Error as exc:
                good = False
                problems.append(f"guild {guild_id} {book}: {exc}")
        rows.append(area_row(area, good, None if good else "one or more guilds could not be read"))
    rows.append(area_row(GUILDS.area, ok, None if ok else "one or more guilds could not be read"))


def _character_records(client: GW2Client, rows: list[dict[str, Any]], problems: list[str],
                       priority: Priority) -> None:
    """Each character whole, as the game gives it.

    The fast cycle keeps the fields the plan reads - level, profession, what it
    can craft, what it is wearing.  This keeps everything else the same answer
    carries: backstory, build tabs, equipment tabs, recipes, skills,
    specializations, training and bags, which the API offers as thirteen
    addresses of its own and which cost nothing extra here.

    On the slow cycle because of what it weighs: 28,131 bytes a character on his
    account, 27 characters, and these change a few times a week (block 11,
    section 12).
    """
    try:
        result = fetch_characters(client, priority=priority)
    except GW2Error as exc:
        problems.append(f"the whole of each character: {exc}")
        rows.append(area_row("character_records", False, str(exc)))
        return
    for record in result.records:
        whole = record.payload if isinstance(record.payload, Mapping) else {}
        if not whole:
            continue
        rows.append({"kind": "character_record", "name": str(record.get("name") or record.id),
                     "value": dict(whole)})
    ok = not result.errors
    for exc in result.errors:
        problems.append(f"the whole of each character: {exc}")
    rows.append(area_row("character_records", ok,
                         None if ok else "one or more characters could not be read"))


def _sab(client: GW2Client, rows: list[dict[str, Any]], problems: list[str],
         priority: Priority) -> None:
    """Super Adventure Box, per character: the one character address the whole
    character record does not carry."""
    try:
        names = [str(n) for n in client.get_index("characters", priority=priority, use_cache=False)]
    except GW2Error as exc:
        problems.append(f"Super Adventure Box: {exc}")
        rows.append(area_row("sab", False, str(exc)))
        return
    ok = True
    for name in names:
        try:
            record = client.get_one(f"characters/{name}/sab", priority=priority, use_cache=False)
            rows.append({"kind": "character_sab", "name": name,
                         "value": _whatever_came_back(record)})
        except GW2Error as exc:
            ok = False
            problems.append(f"Super Adventure Box for {name}: {exc}")
    rows.append(area_row("sab", ok, None if ok else "one or more characters could not be read"))


def _the_account(client: GW2Client, rows: list[dict[str, Any]], problems: list[str],
                 priority: Priority) -> None:
    """/v2/account itself: which expansions he owns, his WvW rank, his fractal level.

    The whole record is kept rather than the three fields the plan reads today:
    it costs one request and a few hundred bytes, and the next question anybody
    asks of it will be about a field nobody thought of now.  Unlike the list
    endpoints this one answers with the record itself, not with a value wrapped
    inside it.
    """
    try:
        record = client.get_one("account", priority=priority, use_cache=False)
        payload = record.payload if isinstance(record.payload, Mapping) else {}
        rows.append({"kind": "account", "value": dict(payload)})
        rows.append(area_row("account", True))
    except GW2Error as exc:
        problems.append(f"the account itself: {exc}")
        rows.append(area_row("account", False, str(exc)))


def _the_wvw_match(client: GW2Client, rows: list[dict[str, Any]], problems: list[str], priority: Priority,
                   world: Any) -> None:
    """His world's WvW match: /v2/wvw/matches/overview?world=<id>, key-less - its id, its worlds and its start and
    end, from which the box counts the skirmishes (every 2 hours from the start) and the matchup reset (block 40,
    section 5).  An account that names no world says so."""
    if not str(world or "").isdigit():
        rows.append(area_row("wvw_match", False, "the account names no world"))
        return
    try:
        record = client.get_one("wvw/matches/overview", priority=priority, params={"world": int(world)},
                                use_cache=False)
        payload = record.payload if isinstance(record.payload, Mapping) else {}
        rows.append({"kind": "wvw_match", "value": {**dict(payload), "world": int(world)}})
        rows.append(area_row("wvw_match", True))
    except GW2Error as exc:
        problems.append(f"the WvW match: {exc}")
        rows.append(area_row("wvw_match", False, str(exc)))


def _wizardsvault(client: GW2Client, rows: list[dict[str, Any]], problems: list[str],
                  priority: Priority) -> None:
    """What the Wizard's Vault will sell him this season, and how many of each.

    One request.  The public listings say the price; only the account's own say
    the limit - twenty Mystic Clovers a season - and the addon database records
    no cap for that offer at all.

    ``purchased`` is deliberately not kept.  The wiki's API page documents it as
    always 0 however many have been bought (gw2-api issue 84), and that the
    whole response is stale until a character logs in during the season (issue
    126).  A number that is always zero would read as "none bought yet" for
    ever, which is worse than not saying.
    """
    try:
        record = client.get_one("account/wizardsvault/listings", priority=priority, use_cache=False)
        for entry in record.get("value") or ():
            if not isinstance(entry, Mapping) or entry.get("id") is None:
                continue
            row = {"kind": "wizardsvault_listing", "id": int(entry["id"]),
                   "item_id": entry.get("item_id"), "item_count": entry.get("item_count"),
                   "type": entry.get("type"), "cost": entry.get("cost")}
            if entry.get("purchase_limit") is not None:
                row["purchase_limit"] = int(entry["purchase_limit"])
            rows.append(row)
        rows.append(area_row("wizardsvault", True))
    except GW2Error as exc:
        problems.append(f"wizard's vault listings: {exc}")
        rows.append(area_row("wizardsvault", False, str(exc)))


def _legendary_armory(client: GW2Client, rows: list[dict[str, Any]], problems: list[str],
                      priority: Priority) -> None:
    """What is in the Legendary Armory.

    Holdings leave the armory and equipped gear out on purpose: they are not
    things he would sell, and counting them would make safe-to-sell wrong.  But
    they are things he *owns*, and a plan that offers to make him a second
    Aurora because the first one is in the armory is worse than useless.  So
    they are recorded here, apart, and the plan reads both.
    """
    try:
        record = client.get_one("account/legendaryarmory", priority=priority, use_cache=False)
        for entry in record.get("value") or ():
            if isinstance(entry, Mapping) and entry.get("id") is not None:
                rows.append({"kind": "armory", "item_id": int(entry["id"]),
                             "count": int(entry.get("count") or 1)})
        rows.append(area_row("armory", True))
    except GW2Error as exc:
        problems.append(f"legendary armory: {exc}")
        rows.append(area_row("armory", False, str(exc)))


def _mastery_points(client: GW2Client, rows: list[dict[str, Any]], problems: list[str],
                    priority: Priority) -> None:
    """Mastery points earned and spent per region.  A mastery a plan needs is
    either trained already or wants points, and this says how many are free."""
    try:
        record = client.get_one("account/mastery/points", priority=priority, use_cache=False)
        payload = record.payload if isinstance(record.payload, Mapping) else {}
        rows.append({"kind": "mastery_points",
                     "totals": list(payload.get("totals") or ()),
                     "unlocked": list(payload.get("unlocked") or ())})
        rows.append(area_row("mastery_points", True))
    except GW2Error as exc:
        problems.append(f"mastery points: {exc}")
        rows.append(area_row("mastery_points", False, str(exc)))


def _story_and_hero_points(client: GW2Client, rows: list[dict[str, Any]], problems: list[str],
                           priority: Priority) -> None:
    """Per character: the story steps finished and the hero points taken.

    Per character because that is how the game holds them: a chapter is finished
    by one character, not by an account, and "which character is furthest" is the
    question a blocked story step has to answer.
    """
    try:
        names = [str(n) for n in client.get_index("characters", priority=priority, use_cache=False)]
    except GW2Error as exc:
        problems.append(f"story progress: {exc}")
        rows.append(area_row("story", False, str(exc)))
        rows.append(area_row("hero_points", False, str(exc)))
        return
    story_ok, hero_ok = True, True
    for name in names:
        for endpoint, kind, area_name in ((f"characters/{name}/quests", "character_story", "story"),
                                          (f"characters/{name}/heropoints", "character_hero_points", "hero_points")):
            try:
                record = client.get_one(endpoint, priority=priority, use_cache=False)
                payload = record.payload if isinstance(record.payload, Mapping) else {}
                rows.append({"kind": kind, "name": name, "value": list(payload.get("value") or ())})
            except GW2Error as exc:
                problems.append(f"{area_name} for {name}: {exc}")
                if area_name == "story":
                    story_ok = False
                else:
                    hero_ok = False
    rows.append(area_row("story", story_ok, None if story_ok else "one or more characters could not be read"))
    rows.append(area_row("hero_points", hero_ok, None if hero_ok else "one or more characters could not be read"))


@dataclass(frozen=True)
class AchievementProgress:
    """How far the account has got with one achievement or collection."""

    achievement_id: int
    current: int = 0
    maximum: int = 0
    done: bool = False
    #: Which of a collection's parts are ticked off (the API calls them bits).
    bits: frozenset[int] = frozenset()
    repeated: int = 0

    @property
    def started(self) -> bool:
        return self.done or self.current > 0 or bool(self.bits)


@dataclass(frozen=True)
class Character:
    name: str
    level: int
    profession: str
    crafting: Mapping[str, int]          # discipline -> rating (active or not)
    active: frozenset[str]               # disciplines currently active

    def rating(self, discipline: str) -> int:
        return int(self.crafting.get(discipline, 0))


@dataclass
class Holding:
    total: int = 0
    by_location: dict[str, int] = field(default_factory=dict)

    def describe(self) -> str:
        parts = ", ".join(place_words(loc, n) for loc, n in sorted(self.by_location.items(), key=lambda kv: -kv[1]))
        return f"{self.total:,} ({parts})"


def place_words(location: str, count: int) -> str:
    """``bank 6`` - and ``1 on its way to your bank or storage`` for units a read has not listed yet (block 55)."""
    return f"{count:,} {ON_ITS_WAY}" if location == ON_ITS_WAY else f"{location} {count:,}"


@dataclass
class OnItsWay:
    """Units of one item a read lost from his bags, with no use of them heard, still counted (block 55, section 1)."""

    units: int
    #: The read that lost them, and the one before it that listed them.
    lost_at: str
    listed_at: str
    #: When they stop counting if no read lists them again: ``ON_ITS_WAY_MINUTES`` after ``lost_at``.
    until: _dt.datetime
    #: Where they left from: character names, or "shared".
    left: tuple[str, ...] = ()


@dataclass
class AreaStatus:
    """One area's observation state in the latest snapshot."""

    area: str
    observed: bool
    at: str | None = None              # the latest snapshot's time
    last_observed: str | None = None   # the last snapshot that did read it
    error: str | None = None

    @property
    def state(self) -> str:
        if self.observed:
            return "observed"
        return "not observed since" if self.last_observed else "never looked"


#: The account's unlock lists read for "yours?" beside the skins (block 13, 4).
UNLOCK_LISTS = ("outfits", "gliders", "minis", "mailcarriers", "finishers", "novelties", "emotes",
                "jadebots", "mount_skins", "skiffs")


def unlock_ids(kind: str, value: Any) -> set[Any]:
    """One unlock list's ids: an emote is a word, a finisher counts once it is
    permanent (uses of one are not owning it), the rest are numbers."""
    found: set[Any] = set()
    for one in value or ():
        if kind == "emotes":
            if str(one).strip():
                found.add(str(one))
        elif kind == "finishers":
            if isinstance(one, Mapping) and one.get("id") is not None and one.get("permanent"):
                found.add(int(one["id"]))
        elif str(one).lstrip("-").isdigit():
            found.add(int(one))
    return found


@dataclass
class AccountState:
    """The latest snapshots, in the shape the graph asks questions of."""

    holdings: dict[int, Holding] = field(default_factory=dict)
    #: The Legendary Armory: item id -> how many.  Kept apart from holdings
    #: because these are not for sale, but they are very much owned.
    armory: dict[int, int] = field(default_factory=dict)
    #: What characters are wearing: item id -> [(character, slot), ...].
    equipped: dict[int, list[tuple[str, str]]] = field(default_factory=dict)
    #: What is worn and what is socketed in it, by item id.  Kept apart from
    #: holdings: gear is not for sale, so safe-to-sell must never count it, and
    #: it is still part of "does he have any of this at all".
    gear: dict[int, int] = field(default_factory=dict)
    #: False until a read has actually carried gear, so an unread account says
    #: "not read yet" rather than "none".
    gear_read: bool = False
    characters: list[Character] = field(default_factory=list)
    #: A character the newest read did not get back, and when it was last read whole:
    #: its rows are carried from that read rather than counted as gone (block 3, 7.4).
    not_reread: dict[str, str] = field(default_factory=dict)
    known_recipes: set[int] = field(default_factory=set)
    #: The skins the wardrobe has unlocked.  The only thing the API can confirm
    #: about a gem store offer, which is why "you own this" is shown for skins
    #: and for nothing else.
    skins: set[int] = field(default_factory=set)
    #: False until a read has actually carried them, so unread and none-owned
    #: never read the same.
    skins_read: bool = False
    #: Every other unlock list of his account, by the recorder's own name for
    #: it - outfits, gliders, minis, mail carriers, finishers, novelties, emotes,
    #: jade bots, mount skins, skiffs - present only once a read has carried it
    #: (block 13, section 4: "yours?" for every kind of unlock).
    unlocks: dict[str, set[Any]] = field(default_factory=dict)
    wallet: dict[int, int] = field(default_factory=dict)
    daily_done: set[str] = field(default_factory=set)
    #: The Wizard's Vault panels, as the game shows them.  None until read -
    #: "not read yet" is a different thing from "nothing done".
    wizardsvault_daily: dict[str, Any] | None = None
    wizardsvault_weekly: dict[str, Any] | None = None
    #: His world's WvW match as the account job last read it (block 40, section 5): id, worlds, start_time, end_time.
    wvw_match: dict[str, Any] | None = None
    #: What the account has done since the reset: Hero's Choice Chests, world
    #: bosses and dungeon **paths** today, raid **encounters** this week.
    mapchests: set[str] = field(default_factory=set)
    worldbosses: set[str] = field(default_factory=set)
    dungeons: set[str] = field(default_factory=set)
    raids: set[str] = field(default_factory=set)
    daily_unmapped: list[str] = field(default_factory=list)
    #: mastery track id -> index of the highest level trained (the API's "level").
    masteries: dict[int, int] = field(default_factory=dict)
    #: achievement id -> how far along, from the account's own progress.
    achievements: dict[int, "AchievementProgress"] = field(default_factory=dict)
    #: region -> (earned, spent) mastery points.
    mastery_points: dict[str, tuple[int, int]] = field(default_factory=dict)
    #: character name -> the story step ids that character has finished.
    story: dict[str, set[int]] = field(default_factory=dict)
    #: character name -> the hero challenge ids that character has taken.
    hero_points: dict[str, set[str]] = field(default_factory=dict)
    #: What /v2/account itself says.  The whole record is kept - it costs one
    #: request and a few hundred bytes, and the next question somebody asks of
    #: it will be a field nobody thought of today.
    account_record: dict[str, Any] = field(default_factory=dict)
    #: item id -> how many of it the Wizard's Vault will sell in one season.
    #: Only the account's own listings carry this; the public ones do not, and
    #: the addon database records no cap for the clover offer at all.
    vault_limits: dict[int, int] = field(default_factory=dict)
    #: How many listings that read actually carried.  ArenaNet's answer is
    #: stale until a character logs in during a season (gw2-api issue 126), and
    #: on 15 September, after the season rolled over at 12:32, the 17:04:38Z
    #: read carried 65 of the 97 rows - listings 1 to 65, every one of them
    #: Legacy.  The Mystic Clover is Normal, so its cap simply was not there,
    #: and a plan that reads a missing cap as "no cap" says something false.
    vault_rows: int = 0
    areas: dict[str, AreaStatus] = field(default_factory=dict)
    holdings_at: str | None = None
    account_at: str | None = None
    #: Which PC took the newest holdings read these stand on, as its snapshot names it (this PC's own reads and the
    #: Refresh control's write "machine"; block 53, section 3) - "" when the read does not say (the recorder's own).
    holdings_read_on: str = ""
    #: Whether that read is this PC's own (state/own-reads/<PC>) rather than the archive's (block 53, section 3).
    holdings_own: bool = False
    #: "account read failed at 10:35: <reason>" when the newest account read got
    #: no area at all; ``account_at`` is then the last read that did.
    account_failed: str = ""
    problems: list[str] = field(default_factory=list)
    #: Holdings areas whose newest read FAILED, with their rows carried from the
    #: last read that got them: area -> (that read's time, the failed read's
    #: time).  A failed read is not an empty shelf (block 14, section 2): at
    #: 02:02 on 21 September one "ErrTimeout" put his material storage at nought
    #: on every plan row for ten minutes.
    carried: dict[str, tuple[str, str]] = field(default_factory=dict)
    #: Units on their way to the bank or storage (block 55, section 1): item id -> what the reads lost and the drops
    #: record says was not used.  Already counted in ``holdings`` under ``ON_ITS_WAY``, exactly as units in the bank.
    on_its_way: dict[int, OnItsWay] = field(default_factory=dict)
    #: The newest account read that asked about the characters: the names the
    #: index returned (None for a read from before block 18, which kept none),
    #: the names that came back as character rows in that same read, and when.
    names_read: dict[str, Any] | None = None

    @property
    def loaded(self) -> bool:
        return bool(self.areas)

    # -- area states ----------------------------------------------------------

    def area_observed(self, area: str) -> bool:
        status = self.areas.get(area)
        return bool(status and status.observed)

    def area_since(self, area: str) -> str | None:
        status = self.areas.get(area)
        return status.last_observed if status else None

    def not_recorded(self, area: str, label: str | None = None) -> str:
        """``"wallet not recorded since 09:51"`` / ``"wallet never recorded"`` -
        or, for a holdings area whose newest read failed and whose rows were
        carried from the last read that got them, ``"material storage as of 01:52
        (the read at 02:02 failed)"``."""
        label = label or area
        if area in self.carried:
            return f"{label} {self.as_of(area)}"
        status = self.areas.get(area)
        if status is None or (not status.observed and not status.last_observed):
            return f"{label} never recorded"
        return f"{label} not recorded since {_when(status.last_observed)}"

    def as_of(self, area: str) -> str:
        """``"as of 01:52 (the read at 02:02 failed)"`` for a carried area, else ""."""
        found = self.carried.get(area)
        if not found:
            return ""
        read_at, failed_at = found
        return f"as of {_when(read_at)} (the read at {_when(failed_at)} failed)"

    # -- what /v2/account answers --------------------------------------------

    def owns_expansion(self, flag: str) -> bool:
        """Whether the account's access list carries this flag."""
        return str(flag) in {str(a) for a in (self.account_record.get("access") or ())}

    @property
    def wvw_rank(self) -> int | None:
        """The personal WvW rank, from wherever this schema puts it.

        It moved into a ``wvw`` object in the 2024-07-20 schema and was a
        top-level field before that, so both are read: a client pinned to an
        older schema must not silently answer "not recorded".
        """
        inner = self.account_record.get("wvw")
        if isinstance(inner, Mapping) and inner.get("rank") is not None:
            return int(inner["rank"])
        value = self.account_record.get("wvw_rank")
        return int(value) if value is not None else None

    @property
    def fractal_level(self) -> int | None:
        value = self.account_record.get("fractal_level")
        return int(value) if value is not None else None

    def missing_holdings_areas(self) -> list[str]:
        """Human phrases for every holdings area the latest snapshot did not read -
        and for every one whose rows were carried from an earlier read."""
        out = []
        characters_missing = ("characters" in self.carried
                              or ("characters" in self.areas and not self.areas["characters"].observed))
        unread = {area for area, status in self.areas.items() if not status.observed} | set(self.carried)
        for area in sorted(unread):
            if area in ("materials", "bank", "shared"):
                out.append(self.not_recorded(area, {"materials": "material storage", "bank": "bank",
                                                    "shared": "shared slots"}[area]))
            elif area == "characters":
                out.append(self.not_recorded(area, "character bags"))
            elif area.startswith("character:") and not characters_missing:
                out.append(self.not_recorded(area, f"bags of {area.split(':', 1)[1]}"))
        return out

    # -- holdings -------------------------------------------------------------

    def in_armory(self, item_id: int) -> int:
        return int(self.armory.get(int(item_id), 0))

    def in_gear(self, item_id: int) -> int | None:
        """How many of this are worn or socketed, or None when gear is unread.

        None is not nought.  An account nobody has read for gear does not hold
        none of a thing: nobody has looked.
        """
        if not self.gear_read:
            return None
        return int(self.gear.get(int(item_id), 0))

    def equipped_by(self, item_id: int) -> list[tuple[str, str]]:
        return list(self.equipped.get(int(item_id)) or ())

    def owned_anywhere(self, item_id: int) -> int:
        """How many he has, counting the ones he cannot sell.

        ``owned`` answers "how many could I sell", which is what safe-to-sell
        needs.  A plan asks a different question - "do I have this" - and an
        Aurora in the Legendary Armory or a precursor on a character's back is
        an answer to that one.

        A legendary in the armory is *one* item that every character can equip
        at once, so it appears in twenty characters' equipment.  Counting the
        wearers would say he has twenty Auroras, so where the armory has it, the
        armory's own count is the count.
        """
        item_id = int(item_id)
        armory = self.in_armory(item_id)
        return self.owned(item_id) + (armory if armory else len(self.equipped_by(item_id)))

    def owned_where(self, item_id: int) -> str:
        """Where the ones he cannot sell are, in words."""
        parts = []
        worn = self.equipped_by(item_id)
        if self.in_armory(item_id):
            parts.append("in the Legendary Armory")
            if worn:
                who = {character for character, _ in worn}
                parts.append(f"equipped by {len(who)} character" + ("s" if len(who) != 1 else ""))
            return ", ".join(parts)
        for character, slot in worn[:2]:
            parts.append(f"equipped by {character}" + (f" ({slot})" if slot else ""))
        if len(worn) > 2:
            parts.append(f"and {len(worn) - 2} more")
        return ", ".join(parts)

    def owned(self, item_id: int) -> int:
        holding = self.holdings.get(int(item_id))
        return holding.total if holding else 0

    def on_its_way_count(self, item_id: Any) -> int:
        """How many of this the plans count although no read lists them yet (block 55, section 1)."""
        try:
            found = self.on_its_way.get(int(item_id))
        except (TypeError, ValueError):
            return 0
        return int(found.units) if found else 0

    @property
    def on_its_way_ends(self) -> _dt.datetime | None:
        """The first moment a unit on its way stops counting, if no read lists it before: the window loads the
        account again then (block 55, section 1)."""
        ends = [one.until for one in self.on_its_way.values()]
        return min(ends) if ends else None

    def holdings_note(self, item_id: int) -> str:
        """``you have 96 (materials 90, bank 6); character bags not recorded since 09:51``."""
        holding = self.holdings.get(int(item_id))
        missing = self.missing_holdings_areas()
        if not any(a in self.areas for a in ("materials", "bank", "shared", "characters")):
            return "holdings never recorded"
        text = f"you have {holding.describe()}" if holding and holding.total else "you have none on record"
        if missing:
            text += "; " + "; ".join(missing)
        return text

    # -- characters -----------------------------------------------------------

    def crafters(self, disciplines: Iterable[str], min_rating: int) -> list[tuple[Character, str, int, bool]]:
        """Characters able to craft at ``min_rating``: active first, then by rating."""
        found = []
        for character in self.characters:
            for discipline in disciplines:
                rating = character.rating(discipline)
                if rating >= min_rating and rating > 0:
                    found.append((character, discipline, rating, discipline in character.active))
        found.sort(key=lambda t: (not t[3], -t[2], t[0].name))
        return found

    def closest_crafter(self, disciplines: Iterable[str]) -> tuple[Character, str, int] | None:
        best = None
        for character in self.characters:
            for discipline in disciplines:
                rating = character.rating(discipline)
                if rating > 0 and (best is None or rating > best[2]):
                    best = (character, discipline, rating)
        return best

    # -- dailies --------------------------------------------------------------

    def mastery_unlocked(self, mastery_id: int, level_index: int) -> bool | None:
        """True/False when masteries were observed; None when they were not recorded."""
        if not self.area_observed("masteries"):
            return None
        return self.masteries.get(int(mastery_id), -1) >= int(level_index)

    def daily_done_for(self, item_id: int) -> bool | None:
        """True/False when today's status is known; None when it was not recorded."""
        if not self.area_observed("dailycrafting"):
            return None
        slug = DAILY_ITEM_SLUGS.get(int(item_id))
        return bool(slug and slug in self.daily_done)

    def achievement(self, achievement_id: int) -> "AchievementProgress | None":
        """How far along an achievement is, or None when progress was not recorded.

        None is not "not started": it means the account's progress could not be
        read, and a plan must say so rather than showing a zero.
        """
        if not self.area_observed("achievements"):
            return None
        return self.achievements.get(int(achievement_id), AchievementProgress(int(achievement_id)))

    def mastery_points_free(self, region: str) -> int | None:
        """Points earned but not yet spent in a region; None when not recorded."""
        if not self.area_observed("mastery_points"):
            return None
        earned, spent = self.mastery_points.get(region, (0, 0))
        return max(0, earned - spent)

    @property
    def hero_points_usable(self) -> bool:
        """Whether the hero-point answer can be believed at all.

        Measured on this account 2026-09-11: the API's per-character hero-point
        endpoint answers with an empty list for every character, level-80s that
        have plainly taken them included.  An endpoint that says "none" for
        everyone is not evidence of none.  When that is what came back, a plan
        must say "unknown, check in game" rather than show a zero.
        """
        return self.area_observed("hero_points") and any(self.hero_points.values())

    def hero_points_taken(self, character: str) -> set[str] | None:
        """The hero challenges one character has taken, or None when unknown."""
        if not self.hero_points_usable:
            return None
        return self.hero_points.get(character, set())

    def furthest_in_story(self, step_ids: "Sequence[int]") -> tuple[str | None, int]:
        """Which character has finished most of these steps, and how many.

        The answer a blocked story line needs: not "the account has not done this"
        but "character Z is furthest".  ``(None, 0)`` when story was not recorded.
        """
        if not self.area_observed("story") or not self.story:
            return None, 0
        wanted = set(int(s) for s in step_ids)
        best_name, best_count = None, -1
        for name, done in sorted(self.story.items()):
            count = len(wanted & done)
            if count > best_count:
                best_name, best_count = name, count
        return best_name, max(0, best_count)

    def ages(self, now: _dt.datetime) -> dict[str, float | None]:
        def age(stamp: str | None) -> float | None:
            parsed = parse_time(stamp)
            return (now - parsed).total_seconds() / 60.0 if parsed else None
        return {"holdings_minutes": age(self.holdings_at), "account_minutes": age(self.account_at)}

    # -- loading --------------------------------------------------------------

    @classmethod
    def load(cls, archive_dir: str | Path, own: str | Path | None = None, *, drops: str | Path | None = None,
             now: _dt.datetime | None = None) -> "AccountState":
        """The newest reads of what he holds and of his account.

        ``own``: this PC's own reads (state/own-reads/<PC>, ``compass.own_reads``), in the recorder's shape.  The
        plans stand on the NEWEST read this PC can see, its own or the archive's, whichever is later (block 53,
        section 3; his "COMPASS NEEDS TO BE SELF SUFFICIENT FOR ALL PCS" of 7 October): the two are one list in time
        order, so a read of either is carried forward, filled in and judged exactly as a recorder read is - nothing
        downstream can tell who asked.

        ``drops``: the drops record (state/drops/drops.jsonl).  With it, units a read lost on their way to the bank
        or storage keep counting (block 55, section 1; ``_hold_what_is_on_its_way``); without it, nothing is held.
        ``now``: the clock their twenty minutes are measured on (the PC's own when not given).
        """
        root = Path(archive_dir) / "market"
        mine = Path(own) if own is not None else None
        state = cls()
        holdings = _reads_of(root / "holdings", None if mine is None else mine / "holdings")
        state._load_holdings(holdings, mine)
        state._load_account(_reads_of(root / "account", None if mine is None else mine / "account"))
        if drops is not None:
            state._hold_what_is_on_its_way(holdings, Path(drops), now or _utc_now())
        return state

    @classmethod
    def for_this_pc(cls, settings: Any, *, now: _dt.datetime | None = None) -> "AccountState":
        """The account every plan of this PC stands on: the newest reads it can see, its own or the archive's (block
        53, section 3), and the units on their way to the bank or storage that the drops record says were not used
        (block 55, section 1).  The ONE loader of the plans' account: the windows on both PCs and the door (build_graph;
        a new read landing and the Refresh, server.py), the account command, the golden questions and the check - and
        the puller's plan items and the currency-route search, whose graphs build_graph makes.  The rule lives here and
        every reader of the plans gets it.  The health window is not one of them (block 56, section 6): its Vault clause
        keeps ``load`` without the drops record (e492afd) - held units never touch the Vault rows it reads."""
        from .droprecord import record_path
        from .own_reads import own_account_root

        return cls.load(settings.storage.directory, own=own_account_root(settings),
                        drops=record_path(settings.storage.state_directory), now=now)

    def _load_holdings(self, files: list[Path], own: Path | None = None) -> None:
        if not files:
            return
        latest = files[-1]
        header, rows, trailer = iter_snapshot(latest)
        rows = list(rows)
        for row in rows:
            if row.get("kind") == "area":
                self.areas[str(row["area"])] = AreaStatus(str(row["area"]), bool(row.get("observed")),
                                                          at=header.get("started_at"), error=row.get("error"))
                continue
            try:
                item_id, count = int(row["item_id"]), int(row.get("count") or 0)
            except (KeyError, TypeError, ValueError):
                continue
            location = str(row.get("location") or "?")
            if location == "character" and row.get("character"):
                location = str(row["character"])
            holding = self.holdings.setdefault(item_id, Holding())
            holding.total += count
            holding.by_location[location] = holding.by_location.get(location, 0) + count
        self.holdings_at = header.get("started_at")
        self.holdings_read_on = str(header.get("machine") or "").upper()
        self.holdings_own = own is not None and _inside_folder(latest, own)
        self.problems.extend(str(p) for p in trailer.get("problems", []) or [])
        self._carry_characters_forward(files[:-1], self._did_not_come_back(), bags=True)
        self._carry_failed_reads_forward(files[:-1])
        self._fill_last_observed(files[:-1])

    def _carry_failed_reads_forward(self, older: list[Path]) -> None:
        """A holdings area whose newest read FAILED keeps its rows from the newest
        snapshot in which it was read (block 14, section 2; list item 77).

        ``_load_holdings`` folds only the newest snapshot.  When its material
        storage read had failed - "ErrTimeout" at 02:02 on 21 September - there
        were no material rows in it, ``owned()`` answered nought, and every plan
        row that counts material storage lost it for ten minutes, while the words
        beside it said "not recorded since 01:52".  A count is never lowered by a
        failed read: material storage, the bank and the shared slots are each
        taken from their last read, and when the whole characters read failed,
        every character's bags are (a character the read refused on its own is
        carried by ``_carry_characters_forward``).  An area never read in the
        look-back stays as it is today: nothing is invented.
        """
        failed_at = str(self.holdings_at or "")
        wanted = {area for area in ("materials", "bank", "shared")
                  if area in self.areas and not self.areas[area].observed}
        characters = "characters" in self.areas and not self.areas["characters"].observed
        for path in reversed(older[-LOOKBACK_SNAPSHOTS:]):
            if not wanted and not characters:
                return
            try:
                header, rows, _ = iter_snapshot(path)
                rows = list(rows)
            except (OSError, ValueError):
                continue
            at = str(header.get("started_at") or "")
            read = {str(r["area"]) for r in rows if r.get("kind") == "area" and r.get("observed")}
            for area in sorted(wanted & read):
                for row in rows:
                    if row.get("kind") == "area" or str(row.get("location") or "") != area:
                        continue
                    try:
                        item_id, count = int(row["item_id"]), int(row.get("count") or 0)
                    except (KeyError, TypeError, ValueError):
                        continue
                    holding = self.holdings.setdefault(item_id, Holding())
                    holding.total += count
                    holding.by_location[area] = holding.by_location.get(area, 0) + count
                self.areas[area].last_observed = at
                self.carried[area] = (at, failed_at)
                wanted.discard(area)
            if characters and "characters" in read:
                names = {a.split(":", 1)[1] for a in read if a.startswith("character:")}
                names |= {str(r.get("character")) for r in rows
                          if r.get("character") and r.get("kind") != "area"}
                for name in sorted(names):
                    self._fold_one_character(rows, name, bags=True)
                self.areas["characters"].last_observed = at
                self.carried["characters"] = (at, failed_at)
                characters = False

    def _hold_what_is_on_its_way(self, files: list[Path], drops: Path, now: _dt.datetime) -> None:
        """Units the reads lost on their way to the bank or storage, still counted (block 55, section 1; his 407).

        The game's API drops a thing from a character's bags the moment he deposits it and lists it in the bank or
        material storage minutes later: on 10 October Gift of Amnytas and Gift of Skywatch Archipelago were in
        Babyrasta's bags at 22:01:38Z, NOWHERE in the reads of 22:05:54Z to 22:09:17Z (his two Refresh presses
        among them), and in the bank from 22:14:18Z - and the plan went from "done" back to "have 0" while he stood
        at the bank.

        The reads of the last ``ON_ITS_WAY_MINUTES`` are walked in time order, each against the one before (an area
        a read did not get is carried from the last read that did, so a failed read is never a loss).  Where an
        item's count over every place read fell - bags, bank, material storage, shared slots - the units that left
        a character's bags or the shared slots are HELD, when:

        * the drops record holds no use of the item (no negative count of it on any character) between the two
          reads - searched from ``API_BEHIND_MINUTES`` before the earlier one, the API's own lag;
        * the drops record was hearing the game then: at least one drop record of that character between the two
          reads (any character for the shared slots).  Nothing heard: Compass cannot tell a deposit from a use, and
          nothing is held, as before;
        * the item is not worn, socketed or in the Legendary Armory by the newest account read: a thing put on or
          into the Armory leaves the bags too, and the account read lists it there.

        Units that left the bank or material storage are never held: they did not go there.  A read that lists more
        of the item ends a hold at once, by that many units (the first held first), so nothing is counted twice; a
        hold not ended by a read ends ``ON_ITS_WAY_MINUTES`` after the read that lost the units.  Held units go into
        ``holdings`` under ``ON_ITS_WAY`` and count everywhere units in the bank do.
        """
        if not files:
            return
        cutoff = now - _dt.timedelta(minutes=ON_ITS_WAY_MINUTES)
        first = next((n for n, path in enumerate(files)
                      if (snapshot_time(path) or _EPOCH) >= cutoff - _dt.timedelta(seconds=1)), None)
        if first is None:
            return                         # the newest read is older than that: whatever it lost stops counting
        shelves = [shelf for shelf in (_shelf_of(path) for path in files[max(0, first - 1):]) if shelf is not None]
        if len(shelves) < 2:
            return
        moves = _moves(shelves)
        falls = [move for move in moves if move.change < 0 and move.left
                 and not self.in_armory(move.item_id) and not self.equipped_by(move.item_id)]
        if not falls:
            return
        falling = {id(move) for move in falls}
        heard = _drops_between(drops, min(move.before for move in falls) - _dt.timedelta(minutes=API_BEHIND_MINUTES),
                               max(move.after for move in falls))
        holds: dict[int, list[OnItsWay]] = {}
        for move in moves:
            mine = [one for one in holds.get(move.item_id, []) if one.until > move.after]
            if move.change > 0:
                rise = move.change
                while rise > 0 and mine:          # a read lists them again: the first held first
                    taken = min(rise, mine[0].units)
                    mine[0].units -= taken
                    rise -= taken
                    if mine[0].units <= 0:
                        mine.pop(0)
            elif id(move) in falling:
                units = _units_on_their_way(move, heard)
                if units > 0:
                    mine.append(OnItsWay(units, lost_at=move.after_stamp, listed_at=move.before_stamp,
                                         until=move.after + _dt.timedelta(minutes=ON_ITS_WAY_MINUTES),
                                         left=tuple(sorted(move.left))))
            holds[move.item_id] = mine
        for item_id, mine in holds.items():
            mine = [one for one in mine if one.until > now and one.units > 0]
            if not mine:
                continue
            units = sum(one.units for one in mine)
            newest = mine[-1]
            self.on_its_way[item_id] = OnItsWay(units, lost_at=newest.lost_at, listed_at=mine[0].listed_at,
                                                until=min(one.until for one in mine),
                                                left=tuple(sorted({p for one in mine for p in one.left})))
            holding = self.holdings.setdefault(item_id, Holding())
            holding.total += units
            holding.by_location[ON_ITS_WAY] = holding.by_location.get(ON_ITS_WAY, 0) + units

    def _load_account(self, files: list[Path]) -> None:
        if not files:
            return
        latest = files[-1]
        header, rows, trailer = iter_snapshot(latest)
        rows = list(rows)
        at = header.get("started_at")
        asked = self._account_statuses(rows, at)
        self._account_values(rows)
        self.account_at = at
        self.problems.extend(str(p) for p in trailer.get("problems", []) or [])
        self.names_read = _names_read(files)
        self._carry_characters_forward(files[:-1], self._did_not_come_back(), bags=False)
        self._carry_forward(files[:-1], set(AREA_ROWS) - asked)
        self._fill_last_observed(files[:-1])
        area_rows = [r for r in rows if r.get("kind") == "area"]
        if area_rows and not any(r.get("observed") for r in area_rows):
            # A read that got nothing is not a read: the checklist said "read just
            # now" over one on 16 September, for a key the API had rejected.
            reasons = [str(r["error"]) for r in area_rows if r.get("error")]
            reason = read_failed_because(reasons[0]) if reasons else "no area answered"
            self.account_failed = f"account read failed at {_when(at)}: {reason}"
            seen = [self.areas[a].last_observed for a in asked
                    if a in self.areas and self.areas[a].last_observed]
            self.account_at = max(seen, key=lambda s: parse_time(s) or _dt.datetime.min.replace(
                tzinfo=_dt.timezone.utc)) if seen else None

    def _account_statuses(self, rows: list[Mapping[str, Any]], at: str | None) -> set[str]:
        """Record what one account snapshot asked about; return those areas."""
        asked: set[str] = set()
        for row in rows:
            if row.get("kind") != "area":
                continue
            area = str(row["area"])
            asked.add(area)
            status = AreaStatus(area, bool(row.get("observed")), at=at, error=row.get("error"))
            if area == "characters" and area in self.areas and self.areas[area].observed and not status.observed:
                continue  # the holdings half of the same cycle saw them; keep that
            self.areas[area] = status
        return asked

    def _account_values(self, rows: list[Mapping[str, Any]], only: set[str] | None = None) -> None:
        """Fold one account snapshot's rows in, optionally only certain areas."""
        kinds = None if only is None else {k for area in only for k in AREA_ROWS.get(area, ())}
        seen_vault_rows = 0
        for row in rows:
            kind = row.get("kind")
            if kind == "area" or (kinds is not None and kind not in kinds):
                continue
            if kind == "character":
                crafting = {str(c.get("discipline")): int(c.get("rating") or 0)
                            for c in row.get("crafting") or () if c.get("discipline")}
                active = frozenset(str(c.get("discipline")) for c in row.get("crafting") or () if c.get("active"))
                self.characters.append(Character(
                    name=str(row.get("name")), level=int(row.get("level") or 0),
                    profession=str(row.get("profession") or "?"), crafting=crafting, active=active))
            elif kind == "armory":
                item_id = int(row["item_id"])
                self.armory[item_id] = self.armory.get(item_id, 0) + int(row.get("count") or 1)
            elif kind in ("equipped", "socketed"):
                item_id = int(row["item_id"])
                self.equipped.setdefault(item_id, []).append(
                    (str(row.get("character") or ""), str(row.get("slot") or "")))
                # Gear is kept apart from holdings on purpose - it is not for
                # sale, and safe-to-sell must not count it - but it is the rest
                # of the answer to "does he have any of this at all", which is
                # what says whether a thing arriving is a drop.
                #
                # A piece the Legendary Armory backs is account-wide: it is one
                # item however many characters equip it, and the armory read has
                # already counted it.  Counting it here too would say he owns
                # six of one ring.
                if str(row.get("location") or "") not in ("LegendaryArmory",
                                                          "EquippedFromLegendaryArmory"):
                    self.gear[item_id] = self.gear.get(item_id, 0) + int(row.get("count") or 1)
                self.gear_read = True
            elif kind == "recipes":
                self.known_recipes = {int(i) for i in (row.get("value") or ()) if str(i).isdigit()}
            elif kind == "skins":
                self.skins = {int(i) for i in (row.get("value") or ()) if str(i).isdigit()}
                self.skins_read = True
            elif kind in UNLOCK_LISTS:
                self.unlocks[kind] = unlock_ids(kind, row.get("value"))
            elif kind == "wallet":
                self.wallet = {int(c["id"]): int(c.get("value") or 0) for c in (row.get("value") or ())
                               if isinstance(c, Mapping) and "id" in c}
            elif kind in ("wizardsvault_daily", "wizardsvault_weekly", "wvw_match"):
                value = row.get("value")
                setattr(self, kind, dict(value) if isinstance(value, Mapping) else None)
            elif kind in ("mapchests", "worldbosses", "dungeons", "raids"):
                setattr(self, kind, {str(s) for s in (row.get("value") or ())})
            elif kind == "dailycrafting_done":
                self.daily_done = {str(s) for s in (row.get("value") or ())}
                self.daily_unmapped = sorted(s for s in self.daily_done if s not in DAILY_CRAFT_ITEMS)
            elif kind == "masteries":
                self.masteries = {int(m["id"]): int(m.get("level", -1)) for m in (row.get("value") or ())
                                  if isinstance(m, Mapping) and "id" in m}
            elif kind == "achievements":
                for a in (row.get("value") or ()):
                    if not isinstance(a, Mapping) or "id" not in a:
                        continue
                    self.achievements[int(a["id"])] = AchievementProgress(
                        achievement_id=int(a["id"]), current=int(a.get("current") or 0),
                        maximum=int(a.get("max") or 0), done=bool(a.get("done")),
                        bits=frozenset(int(b) for b in (a.get("bits") or ()) if str(b).lstrip("-").isdigit()),
                        repeated=int(a.get("repeated") or 0))
            elif kind == "mastery_points":
                for total in (row.get("totals") or ()):
                    if isinstance(total, Mapping) and total.get("region"):
                        self.mastery_points[str(total["region"])] = (int(total.get("earned") or 0),
                                                                     int(total.get("spent") or 0))
            elif kind == "character_story":
                self.story[str(row.get("name"))] = {int(q) for q in (row.get("value") or ())
                                                    if str(q).lstrip("-").isdigit()}
            elif kind == "character_hero_points":
                self.hero_points[str(row.get("name"))] = {str(h) for h in (row.get("value") or ())}
            elif kind == "account":
                value = row.get("value")
                if isinstance(value, Mapping):
                    self.account_record = dict(value)
            elif kind == "wizardsvault_listing":
                seen_vault_rows += 1
                if row.get("item_id") is not None and row.get("purchase_limit") is not None:
                    self.vault_limits[int(row["item_id"])] = int(row["purchase_limit"])
        # How long the answer was, so a plan can tell a missing cap from no cap.
        if seen_vault_rows:
            self.vault_rows = seen_vault_rows

    def _did_not_come_back(self) -> set[str]:
        """The characters the newest read asked about and did not get back.

        On 17 September at 02:01 the API answered 19 of 27 characters, the recorder
        wrote the eight refusals down, and that snapshot became the newest one: every
        screen counted 19 characters for ten minutes and a viewer's check failed.
        """
        if "characters" in self.areas and not self.areas["characters"].observed:
            return set()                    # the whole read failed; that is said on its own
        return {area.split(":", 1)[1] for area, status in self.areas.items()
                if area.startswith("character:") and not status.observed}

    def _carry_characters_forward(self, older: list[Path], missing: set[str], *, bags: bool) -> None:
        """What a character held when it was last read whole, kept rather than lost.

        ``bags``: the holdings snapshots carry what the character is holding; the account
        snapshots carry the character itself, its crafting and its gear.
        """
        if not missing:
            return
        missing = set(missing)
        for path in reversed(older[-LOOKBACK_SNAPSHOTS:]):
            if not missing:
                return
            try:
                header, rows, _ = iter_snapshot(path)
                rows = list(rows)
            except (OSError, ValueError):
                continue
            refused = {str(r["area"]).split(":", 1)[1] for r in rows
                       if r.get("kind") == "area" and str(r.get("area") or "").startswith("character:")
                       and not r.get("observed")}
            seen = {str(r["area"]).split(":", 1)[1] for r in rows
                    if r.get("kind") == "area" and str(r.get("area") or "").startswith("character:")
                    and r.get("observed")}
            seen |= {str(r.get("name") or "") for r in rows if r.get("kind") == "character"}
            seen |= {str(r.get("character") or "") for r in rows if r.get("character")}
            for name in sorted((missing & seen) - refused):
                self._fold_one_character(rows, name, bags=bags)
                if not self.not_reread.get(name):
                    self.not_reread[name] = str(header.get("started_at") or "")
                if bags:
                    # Its bags are the last read's, and the words say so.
                    self.carried[f"character:{name}"] = (str(header.get("started_at") or ""),
                                                         str(self.holdings_at or ""))
                missing.discard(name)

    def _fold_one_character(self, rows: list[Mapping[str, Any]], name: str, *, bags: bool) -> None:
        """One character's rows from an older snapshot: its bags, or itself and its gear."""
        for row in rows:
            if str(row.get("character") or row.get("name") or "") != name:
                continue
            kind = str(row.get("kind") or "")
            if kind == "area":
                continue
            if bags:
                if kind in ("character", "equipped", "socketed") or row.get("item_id") is None:
                    continue
                try:
                    item_id, count = int(row["item_id"]), int(row.get("count") or 0)
                except (KeyError, TypeError, ValueError):
                    continue
                holding = self.holdings.setdefault(item_id, Holding())
                holding.total += count
                holding.by_location[name] = holding.by_location.get(name, 0) + count
            elif kind in ("character", "equipped", "socketed"):
                self._account_values([row])

    def not_reread_words(self) -> str:
        """"8 characters not re-read since 02:01", or ""."""
        if not self.not_reread:
            return ""
        # Since the read that missed them, which is the one on screen.
        clock = _when(self.holdings_at or self.account_at)
        how_many = len(self.not_reread)
        return f"{how_many} character{'s' if how_many > 1 else ''} not re-read since {clock}"

    def _carry_forward(self, older: list[Path], missing: set[str]) -> None:
        """Areas the latest snapshot did not ask about, from the last one that did.

        The recorder reads what he is carrying every ten minutes and what he has
        finished every half hour, so most snapshots have no achievements row at
        all - and that is not evidence that he has finished nothing, any more
        than a bank read that failed is evidence of an empty bank.  The same
        held before the two speeds existed: a snapshot written by a build that
        never asked about the Legendary Armory said nothing about the armory,
        and those snapshots are still read exactly this way.

        A snapshot that did ask and came back empty is believed: that is an
        answer.  One that asked and was refused is recorded as the refusal it
        was, and the search carries on for the last one that got a reply.
        """
        for path in reversed(older[-LOOKBACK_SNAPSHOTS:]):
            if not missing:
                return
            try:
                header, rows, _ = iter_snapshot(path)
            except (OSError, ValueError):
                continue
            rows = list(rows)
            at = header.get("started_at")
            answered, refused = set(), {}
            for row in rows:
                if row.get("kind") != "area" or str(row["area"]) not in missing:
                    continue
                if row.get("observed"):
                    answered.add(str(row["area"]))
                else:
                    refused[str(row["area"])] = row
            for area, row in refused.items():
                self.areas.setdefault(area, AreaStatus(area, False, at=at, error=row.get("error")))
            if not answered:
                continue
            self._account_values(rows, answered)
            for area in answered:
                self.areas[area] = AreaStatus(area, True, at=at, last_observed=at)
            missing -= answered

    def _fill_last_observed(self, older: list[Path]) -> None:
        """For every area the latest snapshot missed, find the last one that had it."""
        wanted = {a for a, s in self.areas.items() if not s.observed and s.last_observed is None}
        for path in reversed(older[-LOOKBACK_SNAPSHOTS:]):
            if not wanted:
                break
            header, rows, _ = iter_snapshot(path)
            seen = {str(r["area"]) for r in rows if r.get("kind") == "area" and r.get("observed")}
            for area in list(wanted):
                if area in seen:
                    self.areas[area].last_observed = header.get("started_at")
                    wanted.discard(area)


def landed_today(archive_dir: str | Path, item_ids: Iterable[int],
                 now: _dt.datetime | None = None) -> bool | None:
    """Whether more of these things has reached his bags since the game's day began.

    The recorder writes a holdings snapshot every ten minutes, so the first one
    of the game's day and the newest one are two readings of the same shelf: if
    any of these items has gone up between them, the loot landed.  Nothing else
    can say so - the game has no "you looted this chest today" to ask.

    The game's day: from the daily reset (``compass.resets.last_daily_reset``,
    00:00 UTC - 20:00 his clock in summer time), the day a parking spot resets
    by, the Wizard's Vault and the daily lists count by (block 57, section 3).

    ``None`` when there is nothing to compare: no snapshot of the game's day, or
    only one, which is not the same as "no loot" and must never read as a no.
    """
    return landed_today_for(archive_dir, {"": item_ids}, now)[""]


def landed_today_for(archive_dir: str | Path, wanted_by: Mapping[Any, Iterable[int]],
                     now: _dt.datetime | None = None) -> dict[Any, bool | None]:
    """``landed_today`` for many things at once - every parked spot of one Command Center build (block 56, section 1;
    the block-55 check's Finding 8): the two reads it compares are found once and opened once for all of them, and
    the answer for each is the one ``landed_today`` gave on its own.

    The reads are found by their NAMES (<UTC day>/<HHMMSS>-<run>, ``snapshot_time``), never by opening the others: the
    first read of the game's day is the first whose own started_at falls on that day, and a read's name is the moment
    it began to the second, its started_at a moment later - so only the newest read named before the day, the reads
    named on it, and any read whose name says no time can be that read; every older read is skipped unopened.  Before
    this every read since 10 Sep was opened until his day was reached - 4,181 of 4,322 reads, 22.2 s, twice per parked
    spot.

    The day is the game's, from the daily reset (``resets.last_daily_reset``: 00:00 UTC), no longer his PC's midnight -
    between 20:00 and midnight his clock loot from before the reset counted as today's (block 57, section 3; his 423).
    And the newest read must be another read than the day's first: with one read of the game's day so far there is
    nothing to compare, so every answer is None, "the bags cannot say" - where that one read compared with itself used
    to say "nothing of it in your bags yet" (his 424; the old guard ``latest is first`` compared two separate dicts, so
    it was never true).
    """
    wanted = {key: {int(i) for i in ids if i is not None} for key, ids in wanted_by.items()}
    said: dict[Any, bool | None] = {key: None for key in wanted}
    every = {i for ids in wanted.values() for i in ids}
    if not every:
        return said
    files = _complete_files(Path(archive_dir) / "market" / "holdings")
    if len(files) < 2:
        return said
    from .resets import last_daily_reset

    # The game's day: the UTC date its daily reset began it with.
    day = last_daily_reset(now or _dt.datetime.now(tz=_dt.timezone.utc)).date()

    def counts(path: Path) -> tuple[dict[int, int], _dt.date | None]:
        header, rows, _ = iter_snapshot(path)
        started = parse_time(header.get("started_at"))
        held: dict[int, int] = {}
        for row in rows:
            try:
                item_id, count = int(row["item_id"]), int(row.get("count") or 0)
            except (KeyError, TypeError, ValueError):
                continue
            if item_id in every:
                held[item_id] = held.get(item_id, 0) + count
        return held, (started.astimezone(_dt.timezone.utc).date() if started else None)

    first: dict[int, int] | None = None
    first_read: Path | None = None
    for path in _can_be_the_first_of(files, day):
        try:
            held, when = counts(path)
        except (OSError, ValueError):
            continue
        if when == day:
            first, first_read = held, path
            break
    if first is None:
        return said                      # nothing recorded yet today
    if first_read == files[-1]:
        return said                      # one read of the game's day so far: nothing to compare it with
    try:
        latest, _ = counts(files[-1])
    except (OSError, ValueError):
        return said
    for key, ids in wanted.items():
        if ids:
            said[key] = any(latest.get(i, 0) > first.get(i, 0) for i in ids)
    return said


def _can_be_the_first_of(files: list[Path], day: _dt.date) -> list[Path]:
    """The reads, oldest first, that can be the first of this game day (its UTC date, block 57, section 3) - by their
    names alone: the newest read named before the day (its started_at is taken a moment after its name), every read
    named on the day, and a read whose name says no time (opened, as before).  A read named after the day began later
    still, so it is never that read."""
    named = [snapshot_time(path) for path in files]
    days = [when.astimezone(_dt.timezone.utc).date() if when is not None else None for when in named]
    before = max((n for n, on in enumerate(days) if on is not None and on < day), default=-1)
    return [path for n, (path, on) in enumerate(zip(files, days)) if on is None or on == day or n == before]


def read_failed_because(problem: Any) -> str:
    """Why an account read got nothing, short enough for a cell.

    A rejected key is said as that, with the API's own words: "the API rejected
    the key (invalid access token)".  Anything else keeps its own words, cut to fit.
    """
    import re

    text = re.sub(r"\s*\(status=[^)]*\)", "", str(problem or "")).strip()
    lowered = text.lower()
    if "invalid key" in lowered or "invalid access token" in lowered or "key invalid" in lowered:
        inside = re.search(r"\(([^)]+)\)", text)
        said = inside.group(1) if inside else text.rsplit(": ", 1)[-1]
        return f"the API rejected the key ({said.strip().lower()})"
    return text if len(text) <= 120 else text[:117].rstrip() + "..."


def _names_read(files: list[Path], lookback: int = 12) -> dict[str, Any] | None:
    """The newest account read that asked about the characters, newest first: the
    names its characters area row carries, and the character rows it holds."""
    for path in reversed(files[-lookback:]):
        try:
            header, rows, _ = iter_snapshot(path)
            rows = list(rows)
        except (OSError, ValueError):
            continue
        area = next((r for r in rows if r.get("kind") == "area" and r.get("area") == "characters"
                     and r.get("observed")), None)
        if area is None:
            continue
        names = area.get("names")
        return {"names": [str(n) for n in names] if isinstance(names, list) else None,
                "rows": sorted({str(r.get("name")) for r in rows if r.get("kind") == "character"}),
                "at": header.get("started_at")}
    return None


def _complete_files(kind_dir: Path) -> list[Path]:
    """Every snapshot of this kind that is finished - and not one the copy from
    the NAS is still landing (block 11, section 13)."""
    from .shared import whole_files

    return whole_files(kind_dir)


def read_order(path: Path) -> tuple[str, str]:
    """Where a snapshot falls in time: its UTC day folder, then its name (HHMMSS-<run>), as every writer names it
    (archive.SnapshotWriter.start) - the archive's and this PC's own alike."""
    return path.parent.name, path.name


def snapshot_time(path: Path) -> _dt.datetime | None:
    """When a snapshot was started, by its name alone - <UTC day>/<HHMMSS>-<run> - with no look inside it (block 53,
    section 4: the window asks every few seconds how old the published read is)."""
    try:
        day = _dt.date.fromisoformat(path.parent.name)
        clock = path.name[:6]
        return _dt.datetime(day.year, day.month, day.day, int(clock[:2]), int(clock[2:4]), int(clock[4:6]),
                            tzinfo=_dt.timezone.utc)
    except (ValueError, IndexError):
        return None


def _reads_of(kind_dir: Path, own_dir: Path | None) -> list[Path]:
    """One kind's finished snapshots, the archive's and this PC's own together, oldest first (block 53, section 3)."""
    files = _complete_files(kind_dir)
    if own_dir is None:
        return files
    return sorted(files + _complete_files(own_dir), key=read_order)


_EPOCH = _dt.datetime(1970, 1, 1, tzinfo=_dt.timezone.utc)


def _utc_now() -> _dt.datetime:
    return _dt.datetime.now(tz=_dt.timezone.utc)


@dataclass
class _Shelf:
    """One holdings read as the on-its-way rule compares it (block 55, section 1): when, place -> item -> count, and
    the places it read (material storage, the bank, the shared slots, each character it got back)."""

    at: _dt.datetime
    stamp: str
    places: dict[str, dict[int, int]]
    read: frozenset[str]


#: Reads already folded for the rule, by path (a finished read never changes): the window loads the account at every
#: new read, and only that one is read again.
_SHELVES: dict[str, tuple[tuple[int, int], _Shelf]] = {}
_SHELVES_KEPT = 64


def _shelf_of(path: Path) -> _Shelf | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    mark = (stat.st_size, stat.st_mtime_ns)
    found = _SHELVES.get(str(path))
    if found is not None and found[0] == mark:
        return found[1]
    try:
        header, rows, _ = iter_snapshot(path)
        places: dict[str, dict[int, int]] = {}
        areas: set[str] = set()
        holders: set[str] = set()
        for row in rows:
            if row.get("kind") == "area":
                if row.get("observed"):
                    areas.add(str(row.get("area") or ""))
                continue
            try:
                item_id, count = int(row["item_id"]), int(row.get("count") or 0)
            except (KeyError, TypeError, ValueError):
                continue
            location = str(row.get("location") or "?")
            if location == "character" and row.get("character"):
                location = str(row["character"])
                holders.add(location)
            shelf = places.setdefault(location, {})
            shelf[item_id] = shelf.get(item_id, 0) + count
    except (OSError, ValueError, EOFError):
        return None
    at = parse_time(header.get("started_at"))
    if at is None:
        return None
    read = {area for area in ("materials", "bank", "shared") if area in areas}
    if "characters" in areas:
        names = {area.split(":", 1)[1] for area in areas if area.startswith("character:")}
        read |= names or holders              # a read from before the characters had areas of their own
    shelf = _Shelf(at, str(header.get("started_at") or ""), places, frozenset(read))
    if len(_SHELVES) >= _SHELVES_KEPT:
        _SHELVES.pop(next(iter(_SHELVES)))
    _SHELVES[str(path)] = (mark, shelf)
    return shelf


@dataclass
class _Move:
    """How one item's count over every place read moved from one read to the next."""

    item_id: int
    change: int
    before: _dt.datetime
    after: _dt.datetime
    before_stamp: str
    after_stamp: str
    #: place -> how many left it, for a character's bags and the shared slots only.
    left: dict[str, int]


def _moves(shelves: list[_Shelf]) -> list[_Move]:
    """Every item's moves between consecutive reads, in time order.  A place a read did not get keeps the last read's
    count of it (a failed read is never a loss); a place read for the first time is compared from the next read on."""
    moves: list[_Move] = []
    state = {place: shelves[0].places.get(place, {}) for place in shelves[0].read}
    for earlier, later in zip(shelves, shelves[1:]):
        now_state = dict(state)
        for place in later.read:
            now_state[place] = later.places.get(place, {})
        changed: dict[int, dict[str, int]] = {}
        for place, before in state.items():
            after = now_state[place]
            if after is before:
                continue
            for item_id in set(before) | set(after):
                difference = after.get(item_id, 0) - before.get(item_id, 0)
                if difference:
                    changed.setdefault(item_id, {})[place] = difference
        for item_id in sorted(changed):
            by_place = changed[item_id]
            change = sum(by_place.values())
            if not change:
                continue
            left = {place: -n for place, n in by_place.items() if n < 0 and place not in ("materials", "bank")}
            moves.append(_Move(item_id, change, earlier.at, later.at, earlier.stamp, later.stamp, left))
        state = now_state
    return moves


#: A drops record line's own time, its first nineteen characters (every line is UTC, "+00:00": droprecord.stamp7).
_DROP_AT = re.compile(r'"at":\s*"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)')


def _drops_between(path: Path, since: _dt.datetime, until: _dt.datetime) -> list[tuple[_dt.datetime, str, list]]:
    """The drops record's lines between two moments: (when, character, [[item, count], ...]).  The record is 24 MB
    after six weeks (11 October): only the lines whose own time falls inside are parsed."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    low = (since - _dt.timedelta(seconds=1)).astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    high = (until + _dt.timedelta(seconds=1)).astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    found = []
    for line in text.splitlines():
        stamp = _DROP_AT.search(line)
        if stamp is None or not (low <= stamp.group(1) <= high):
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        at = parse_time(row.get("at")) if isinstance(row, dict) and row.get("kind") == "drop" else None
        if at is None or not (since <= at <= until):
            continue
        found.append((at, str(row.get("character") or ""), list(row.get("items") or ())))
    return found


def _units_on_their_way(move: _Move, heard: list[tuple[_dt.datetime, str, list]]) -> int:
    """How many of what a read lost are on their way to the bank or storage (block 55, section 1): none when the
    drops record holds a use of the item between the two reads (from the API's own lag before the earlier one);
    else what left the places whose character the drops record heard between them (any character for the shared
    slots)."""
    used_from = move.before - _dt.timedelta(minutes=API_BEHIND_MINUTES)
    for at, _who, items in heard:
        if used_from < at <= move.after and any(_counts_below_zero(one, move.item_id) for one in items):
            return 0
    between = {who for at, who, _items in heard if move.before < at <= move.after}
    units = sum(n for place, n in move.left.items() if (bool(between) if place == "shared" else place in between))
    return min(units, -move.change)


def _counts_below_zero(one: Any, item_id: int) -> bool:
    try:
        return int(one[0]) == int(item_id) and int(one[1]) < 0
    except (TypeError, ValueError, IndexError):
        return False


def _inside_folder(path: Path, folder: Path) -> bool:
    import os

    inner = os.path.normcase(os.path.abspath(str(path)))
    outer = os.path.normcase(os.path.abspath(str(folder))).rstrip("\\/")
    return inner.startswith(outer + os.sep)


def _when(stamp: str | None) -> str:
    parsed = parse_time(stamp)
    return parsed.astimezone().strftime("%H:%M") if parsed else "?"


    # -- what /v2/account answers ------------------------------------------

def vault_limit(account: "AccountState | None", item_id: int | None) -> int | None:
    """How many of an item the Vault sells in a season, or None if nobody has said."""
    if account is None or item_id is None:
        return None
    return account.vault_limits.get(int(item_id))


#: What a line says when the read it rests on was short.  Not "there is no cap":
#: the cap is there, and the answer Compass was given did not carry it.
VAULT_SHORT = ("the account's Vault list was short at {clock} ({rows:,} of {expected:,} rows); "
               "ArenaNet's answer is stale until a character logs in this season")


def vault_short(account: "AccountState | None", expected: int | None) -> tuple[int, int] | None:
    """(rows read, rows the season has) when the account's Vault list came back short.

    ``expected`` is the public season's own listing count, which is the only
    thing that can say how long the list should be.  A read that happened and
    carried nothing at all is a different state - the area says it failed - and
    is not this one.
    """
    if account is None or not expected:
        return None
    if not account.area_observed("wizardsvault"):
        return None
    rows = int(getattr(account, "vault_rows", 0) or 0)
    return (rows, int(expected)) if 0 < rows < int(expected) else None


def vault_short_words(account: "AccountState | None", expected: int | None) -> str:
    """That sentence, with the clock of the read that was short, or ""."""
    short = vault_short(account, expected)
    if short is None:
        return ""
    status = account.areas.get("wizardsvault") if account is not None else None
    return VAULT_SHORT.format(clock=_when(getattr(status, "at", None)),
                              rows=short[0], expected=short[1])


__all__ = ["AccountState", "AchievementProgress", "AreaStatus", "Character", "Holding", "vault_limit",
           "vault_short", "vault_short_words", "VAULT_SHORT",
           "FAST_AREAS", "SLOW_AREAS", "AREA_ROWS", "Address", "EVERYTHING_ELSE",
           "PVP_GAMES", "GUILDS", "GUILD_LEADER_ONLY", "NOT_IN_THE_GAME", "NOT_A_READ",
           "fetch_characters", "fetch_account_rows",
           "DAILY_CRAFT_ITEMS", "DAILY_ITEM_SLUGS", "ACCOUNT_FEATURES"]
