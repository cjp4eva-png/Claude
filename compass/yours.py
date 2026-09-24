"""The gem store's "yours?" in four honest states (block 16, section 1; list item 103).

The column used to be answered only from the game's API lists of what he has
unlocked (compass/unlocks.py), and a row those lists could not answer was left
BLANK: 707 of the 1,992 rows on 23 September.  The "/Popcorn" Emote Tome is the
case he found: the API does not know the emote at all, but Black Box's archive
saw the tome arrive on Octavio Mesa at 23:15:29 on 9 September and go five
seconds later - he used it.

Every row now says one of these, asked in this order:

  (a) THE GAME'S API - the unlock lists, as before, with the column's own words
      ("you own it", "not unlocked", "2 of 3 unlocked").  A durable thing that
      is no unlock (a gathering tool, a salvage-o-matic, a piece of clothing, a
      toy) is answered from what the API says he holds - his bags, bank,
      materials and what his characters wear - with the same words.
  (b) BLACK BOX - for an unlock the API cannot answer: the tome arrived and left
      again ("yours, used 9 Sep"), or it arrived and is still waiting ("in your
      bags, not used yet").  The archive is asked once per screen build.
  (c) NOT KNOWN - an unlock nobody can answer, in the NOT KNOWN box.
  (d) USED UP - a thing that is used up and leaves nothing to own (boosters,
      food, keys, dye packs, chests), in the muted style.

Hovered, a row's words say which source answered: "the game's API", "Black Box
saw it on 9 Sep", "no source".
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

#: The words of the four states, letter for letter as block 16 gives them.
USED = "yours, used {day}"
IN_BAGS = "in your bags, not used yet"
NOT_KNOWN = "not known: the game's API does not list this unlock"
USED_UP = "used up, nothing to own"
FROM_API = "the game's API"
FROM_BLACKBOX = "Black Box saw it on {day}"
FROM_NOTHING = "no source"

#: What a row's "yours?" rests on, for the page and the counts.
API, HOLDINGS, BLACKBOX, UNKNOWN, NOTHING_TO_OWN = "api", "holdings", "blackbox", "not_known", "used_up"

UNLOCK, DURABLE, CONSUMED, UNTOLD = "unlock", "durable", "used up", "untold"

#: The store catalogue's own categories (the schedule rows name them) that sell
#: unlocks: skins, account content, account and character upgrades.
UNLOCK_CATEGORIES = frozenset({
    "Account Upgrades", "Armor Skins", "Backpack", "Backpack Glider Combo", "Boots", "Cape", "Chairs",
    "Character Upgrades", "Coat", "Dye", "Emotes", "End of Dragons", "Finishers", "Fishing Rod Skins",
    "Gliders", "Gloves", "Heart of Thorns", "Held Toys", "Helm", "Jade Bot Skins", "Leggings", "Living World",
    "Magic Door Skins", "Mail Carriers", "Miniatures", "Mount License", "Mounts and Skiffs",
    "Musical Instruments", "Novelties", "Outfits", "Path of Fire", "Shoulder", "Skiff Skins", "Spawned Toys",
    "Stand Alone Mounts", "Style Combos", "Travel Toys", "Weapon Skins"})
#: ...that sell durable things, which are items he holds rather than unlocks.
DURABLE_CATEGORIES = frozenset({"Gathering Tools", "Harvesting Tools", "Logging Tools", "Mining Tools"})
#: ...that sell things used up.
USED_UP_CATEGORIES = frozenset({"Supplies", "Town Services", "Utility Packages", "Upgrade Packages",
                                "Gold Exchange"})

#: The API's details.type values that are unlocks (and the item type of a mini).
UNLOCK_DETAIL_TYPES = frozenset({"Unlock", "Transmutation", "MountRandomUnlock", "RandomUnlock", "RandomUlock",
                                 "Dye"})
#: The API's item types that are things held and kept.
DURABLE_TYPES = frozenset({"Armor", "Weapon", "Back", "Trinket", "Gathering", "Bag", "UpgradeComponent"})

#: The description says it unlocks something, or gives access to it, for good -
#: an account upgrade ("all characters on your account") or a node, rack or board
#: in his home instance, a supply drop requisition that signs his account up for
#: weekly drops (block 17, section 1).
_UNLOCK_WORDS = re.compile(r"\bunlock(s|ed|ing)?\b|\b(give|gives|grant|grants)\s+(you\s+)?(permanent\s+)?access\s+to\b"
                           r"|\bfor your account\b|\bto your account\b|\bon your account\b"
                           r"|\b(in|to|within) your home instance\b|\bsign your account up\b", re.I)
#: ...except a key that "will unlock one Black Lion Chest" ("Unlocks a Black Lion
#: Chest", "use bandit skeleton keys to unlock the chests"): that is used up.
_KEY_WORDS = re.compile(r"\bkey\b.*\bunlocks?\b.*\bchests?\b|\bunlocks?\b.*\bchests?\b", re.I)
#: ...and a pass or a tool that runs out ("Expires two weeks after first use",
#: "Single-use item."): used up, whatever access it grants meanwhile.
_SPENT_WORDS = re.compile(r"\bexpires?\b|\bsingle-use\b", re.I)
#: A gizmo that takes other things in trade: "trade candy corn for ...".
_TRADES_FOR = re.compile(r"\btrade\b.+\bfor\b", re.I)
#: The description says it is kept: never runs out.
_DURABLE_WORDS = re.compile(r"\bunlimited\b|\binfinite\b|\bpermanent(ly)?\b|\bnever (runs out|breaks)\b", re.I)
_TOME = re.compile(r"\bEmote Tome\b", re.I)
_TAGS = re.compile(r"<[^>]+>")
#: The API's details.type of a random unlock: a mount licence, a random wardrobe unlock.
RANDOM_UNLOCK_TYPES = frozenset({"MountRandomUnlock", "RandomUnlock", "RandomUlock"})
#: A box that says it gives one thing at random ("gives one random item", "identify
#: a Common, Uncommon or Rare Dye").
_RANDOM_WORDS = re.compile(r"\brandom(ly)?\b|\bidentify\b", re.I)
#: A box whose effect runs out ("increases karma gained by 50% for one hour").
_TIMED_WORDS = re.compile(r"\bfor (one|an?|\d+) (hour|minute|day|week)s?\b", re.I)
#: The hover of a box answered through its parts names who listed them.
FROM_PARTS = "{sources} · what is in it: {listed_by}"
#: How deep a box inside a box is followed.
BOX_DEPTH = 3


@dataclass(frozen=True)
class Yours:
    """One row's "yours?": the words, whether it counts as his, what answered."""

    words: str
    #: True: his; False: not (yet); None: nothing to own.
    owned: bool | None
    state: str
    source: str


def _plain(text: Any) -> str:
    return _TAGS.sub(" ", str(text or "")).strip()


def categories_of(thing: Any, sources: Any) -> set[str]:
    """The store catalogue's own categories for this thing, from its schedule rows."""
    names = getattr(sources, "categories", {}) or {}
    return {names.get(str(row.get("category") or ""), "") for row in (thing.schedule or ())} - {""}


def description_of(thing: Any) -> str:
    """The API item's description, else its wiki page's."""
    item = thing.item or {}
    return _plain(item.get("description")) or _plain((thing.history or {}).get("description"))


def what_it_is(thing: Any, sources: Any) -> tuple[str, str]:
    """(UNLOCK | DURABLE | CONSUMED | UNTOLD, the test that said so).

    An unlock by any one of block 16's three tests - the catalogue's category,
    the API's details.type, the description - wins over everything else, so a
    thing any test calls an unlock never reads "used up".  An emote tome is
    always an unlock.
    """
    from .gemstore import STORY, kind_of

    item = thing.item or {}
    details = item.get("details") or {}
    kind, detail = str(item.get("type") or ""), str(details.get("type") or "")
    words = description_of(thing)
    cats = categories_of(thing, sources)
    is_key = detail == "ContainerKey" or bool(_KEY_WORDS.search(words))
    if _TOME.search(thing.name or ""):
        return UNLOCK, "an emote tome"
    if cats & UNLOCK_CATEGORIES:
        return UNLOCK, "the store's category " + sorted(cats & UNLOCK_CATEGORIES)[0]
    if detail in UNLOCK_DETAIL_TYPES or kind == "MiniPet" or details.get("unlock_type") or details.get("skins"):
        return UNLOCK, "the API's type " + "/".join(p for p in (kind, detail) if p)
    # A box's description alone never makes it an unlock (block 17, section 1b):
    # "Dyes can be unlocked for unlimited use" is written on kits that give one
    # random dye.  What is in a box answers for a box.
    if words and not is_key and kind != "Container" and _UNLOCK_WORDS.search(words):
        if _SPENT_WORDS.search(words):
            return CONSUMED, "it runs out"
        return UNLOCK, "its description"
    if not item and kind_of(thing, item) == STORY:
        return UNLOCK, "story and expansions"
    if is_key:
        return CONSUMED, "a key"
    if cats & DURABLE_CATEGORIES:
        return DURABLE, "the store's category " + sorted(cats & DURABLE_CATEGORIES)[0]
    if kind in DURABLE_TYPES or detail == "UnlimitedConsumable":
        return DURABLE, "the API's type " + "/".join(p for p in (kind, detail) if p)
    # A container is opened and gone, whatever it holds; anything else that
    # says it never runs out is kept - the coin-fed salvage-o-matics (the API
    # gives them 1 charge), the Infinite Continue Coin, a permanent pass.
    if item and kind != "Container":
        if kind == "Tool" and "o-matic" in (thing.name or "").lower():
            return DURABLE, "a salvage-o-matic, fed by coin"
        if _DURABLE_WORDS.search(words) or _DURABLE_WORDS.search(thing.name or ""):
            return DURABLE, "it says it never runs out"
        # A gizmo that opens a vendor and takes other things in trade is kept
        # and used again: the gobblers ("Double-click to trade candy corn for a
        # random Halloween transformation").  A claim ticket or a statuette also
        # opens a vendor, but is itself what is exchanged: used up.
        if kind == "Gizmo" and details.get("vendor_ids") and _TRADES_FOR.search(words):
            return DURABLE, "a gizmo that takes things in trade"
    if cats & USED_UP_CATEGORIES:
        return CONSUMED, "the store's category " + sorted(cats & USED_UP_CATEGORIES)[0]
    if kind in ("Consumable", "Container", "Gizmo", "Tool", "Trophy", "CraftingMaterial"):
        return CONSUMED, "the API's type " + "/".join(p for p in (kind, detail) if p)
    return UNTOLD, "nothing says what it is"


def short_day(moment: _dt.datetime, now: _dt.datetime | None = None) -> str:
    """"9 Sep" on his clock, with the year when it is not this year's."""
    local = moment.astimezone()
    said = f"{local.day} {local:%b}"
    year = (now or _dt.datetime.now(tz=_dt.timezone.utc)).astimezone().year
    return said if local.year == year else f"{said} {local.year}"


@dataclass(frozen=True)
class Seen:
    """What Black Box saw of one item: used (arrived, then left), or held."""

    used: bool
    at: _dt.datetime


def seen_in_archive(archive: Any, item_ids: Iterable[int]) -> dict[int, Seen]:
    """One question to Black Box's archive for every item id: a gain followed by
    a loss of the same item on any character is an unlock used (the day of the
    loss); a gain with no loss since is one waiting in his bags (the day it
    came).  A move (Black Box's own class for a thing that only changed place)
    is neither."""
    from .blackbox import MOVE

    events = archive.item_events(item_ids)
    out: dict[int, Seen] = {}
    first_gain: dict[int, _dt.datetime] = {}
    for event in events:
        if event.entity_id is None or event.classed == MOVE:
            continue
        item_id, at = int(event.entity_id), event.at()
        if at is None:
            continue
        if event.quantity > 0 and item_id not in first_gain:
            first_gain[item_id] = at
            out[item_id] = Seen(used=False, at=at)
        elif event.quantity < 0 and item_id in first_gain and not out[item_id].used:
            out[item_id] = Seen(used=True, at=at)
    return out


def _from_seen(seen: Seen, now: _dt.datetime | None) -> Yours:
    day = short_day(seen.at, now)
    if seen.used:
        return Yours(USED.format(day=day), True, BLACKBOX, FROM_BLACKBOX.format(day=day))
    return Yours(IN_BAGS, False, BLACKBOX, FROM_BLACKBOX.format(day=day))


def _held(thing: Any, account: Any) -> Yours | None:
    from .unlocks import NOT_UNLOCKED, YOU_OWN_IT

    if account is None or not getattr(account, "holdings_at", None) or thing.item_id is None:
        return None
    try:
        held = int(account.owned_anywhere(int(thing.item_id)))
    except Exception:                                   # noqa: BLE001 - a holding that cannot be read
        return None
    return Yours(YOU_OWN_IT if held > 0 else NOT_UNLOCKED, held > 0, HOLDINGS, FROM_API)


def _not_known() -> Yours:
    return Yours(NOT_KNOWN, None, UNKNOWN, FROM_NOTHING)


def _used_up() -> Yours:
    return Yours(USED_UP, None, NOTHING_TO_OWN, FROM_NOTHING)


def yours_of(thing: Any, account: Any, sources: Any, by_guid: Mapping[str, Any] | None,
             seen: Mapping[int, Seen], now: _dt.datetime | None = None, depth: int = 0) -> Yours:
    """One row's "yours?", asked in block 16's order, with block 17's boxes."""
    from . import gemstore

    answer = gemstore.yours_of(thing, account, sources, by_guid)
    if answer is not None:
        return Yours(answer.words, bool(answer.owned), API, FROM_API)
    if thing.contents and thing.item is None:
        return _bundle(thing, account, sources, by_guid or {}, seen, now)
    what, why = what_it_is(thing, sources)
    item = thing.item or {}
    kind, detail = str(item.get("type") or ""), str((item.get("details") or {}).get("type") or "")
    if what == UNLOCK and _TOME.search(thing.name or ""):
        return _unlock(thing, seen, now)
    # A random unlock - a mount licence, a random dye kit - gives one thing he
    # did not have and is gone: nothing to own (block 17, section 1b; his rule).
    # So is a key, even one the API files as a box (Golden Black Lion Chest Key).
    if detail in RANDOM_UNLOCK_TYPES or why == "a key":
        return _used_up()
    # A box is answered by what is in it - only a box: a consumable's wiki page
    # can "contain" its own currency (Transmutation Charge), which is no box.
    box = _box_of(thing, sources, by_guid) if kind == "Container" else None
    if box is not None:
        said = _a_box(thing, box, account, sources, seen, now, depth)
        if said is not None:
            return said
    if what == UNLOCK:
        return _unlock(thing, seen, now)
    if what == DURABLE:
        return _held(thing, account) or _not_known()
    if what == CONSUMED:
        return _used_up()
    return _not_known()


def _unlock(thing: Any, seen: Mapping[int, Seen], now: _dt.datetime | None) -> Yours:
    found = seen.get(int(thing.item_id)) if thing.item_id is not None else None
    return _from_seen(found, now) if found is not None else _not_known()


def _random_listing(thing: Any) -> bool:
    """The store's own catalogue marks the thing as giving one at random."""
    return any("random" in (one.entry.get("flags") or ()) for one in getattr(thing, "every", ()) or ())


def _box_of(thing: Any, sources: Any, by_guid: Mapping[str, Any] | None) -> Any:
    """What is in this thing, asked of every place that lists it; None where the
    sources hold no lookup of boxes (a screen built without the reference)."""
    look = getattr(sources, "boxes", None)
    if look is None:
        return None
    catalogue = []
    for guid in thing.contents:
        part = (by_guid or {}).get(str(guid))
        if part is not None and part is not thing:
            catalogue.append((part.name, part.item_id))
    names = [n for n in dict.fromkeys([thing.name, getattr(thing, "page", ""), *getattr(thing, "list_names", ()),
                                       getattr(thing, "renamed_to", "")]) if n]
    return look().of(thing.item_id, names, catalogue=catalogue)


def _a_box(thing: Any, box: Any, account: Any, sources: Any, seen: Mapping[int, Seen],
           now: _dt.datetime | None, depth: int) -> Yours | None:
    """A box (block 17, section 1): one of all its parts is answered through them,
    the way a bundle is; one at random or of his choosing is used up; a box whose
    parts no place lists is NOT KNOWN - unless it says it gives one at random or
    runs out, which is used up.  None: not a box after all."""
    words = description_of(thing)
    if box.random or box.choice:
        return _used_up()
    if box.whole:
        if depth >= BOX_DEPTH:
            return _not_known()
        answers = []
        for part in box.parts:
            if part.currency:
                answers.append(_used_up())
                continue
            item = sources.boxes().item(part.item_id) if part.item_id else None
            if item is None:
                answers.append(_not_known())
                continue
            answers.append(yours_of(_part(item), account, sources, None, seen, now, depth + 1))
        said = _of_parts(answers)
        return Yours(said.words, said.owned, said.state,
                     FROM_PARTS.format(sources=said.source, listed_by=box.listed_by))
    if str((thing.item or {}).get("type") or "") != "Container":
        return None
    if _random_listing(thing) or _RANDOM_WORDS.search(words) or _TIMED_WORDS.search(words):
        return _used_up()
    return Yours(box.unknown, None, UNKNOWN, FROM_NOTHING + ": asked " + ", ".join(box.asked))


def _part(item: Mapping[str, Any]) -> Any:
    """One API item out of a box, as a thing of the store with no listing."""
    from .gemstore import Thing

    return Thing(key=f"item:{item.get('id')}", name=str(item.get("name") or ""), item=dict(item))


def _of_parts(answers: list[Yours]) -> Yours:
    """What a bundle row reads, from its parts' answers: what is used up leaves
    nothing to own; everything else must be answered, or nothing is."""
    from .unlocks import NOT_UNLOCKED, YOU_OWN_IT

    kept = [a for a in answers if a.state != NOTHING_TO_OWN]
    if not answers or not kept:
        return _used_up() if answers else _not_known()
    if any(a.state == UNKNOWN for a in kept):
        return _not_known()
    have = sum(1 for a in kept if a.owned)
    words = YOU_OWN_IT if have == len(kept) else NOT_UNLOCKED if have == 0 else f"{have} of {len(kept)} unlocked"
    state = (BLACKBOX if any(a.state == BLACKBOX for a in kept)
             else API if all(a.state == API for a in kept) else HOLDINGS)
    source = "; ".join(dict.fromkeys(a.source for a in kept))
    return Yours(words, have == len(kept), state, source)


def _bundle(thing: Any, account: Any, sources: Any, by_guid: Mapping[str, Any], seen: Mapping[int, Seen],
            now: _dt.datetime | None) -> Yours:
    """A bundle the API could not answer, through its parts: what is used up
    leaves nothing to own; everything else must be answered, or nothing is."""
    parts = [by_guid.get(str(guid)) for guid in thing.contents]
    answers = [yours_of(part, account, sources, None, seen, now) for part in parts
               if part is not None and part is not thing and not part.contents]
    return _of_parts(answers)


def unlock_ids(things: Iterable[Any], sources: Any) -> set[int]:
    """The item ids worth asking Black Box about: every unlock with an item,
    the parts of bundles and of boxes included."""
    out: set[int] = set()
    for thing in things:
        _unlock_ids_of(thing, sources, out, 0)
    return out


def _unlock_ids_of(thing: Any, sources: Any, out: set[int], depth: int) -> None:
    if thing.item_id is not None and what_it_is(thing, sources)[0] == UNLOCK:
        out.add(int(thing.item_id))
    if depth >= BOX_DEPTH or str((thing.item or {}).get("type") or "") != "Container":
        return
    box = _box_of(thing, sources, None)
    if box is None or not box.whole:
        return
    for part in box.parts:
        item = sources.boxes().item(part.item_id) if part.item_id else None
        if item is not None:
            _unlock_ids_of(_part(item), sources, out, depth + 1)


__all__ = ["Yours", "Seen", "yours_of", "what_it_is", "seen_in_archive", "short_day", "unlock_ids",
           "categories_of", "description_of", "USED", "IN_BAGS", "NOT_KNOWN", "USED_UP", "FROM_API",
           "FROM_BLACKBOX", "FROM_NOTHING", "FROM_PARTS", "API", "HOLDINGS", "BLACKBOX", "UNKNOWN",
           "NOTHING_TO_OWN", "UNLOCK", "DURABLE", "CONSUMED", "UNTOLD", "RANDOM_UNLOCK_TYPES"]
