"""The gem store's state, worked out from every source together (block 13, section 3).

His rule (list items 49, 50, 52): whether a thing is in the store, on sale, at
what price and until when is decided from EVERY source together - never from
one; where they disagree the fresher one wins, and the hover says which source
spoke.  The sources, all on disk:

* the game's own catalogue and schedule (``gemstore-catalogue``, thatshaman's
  file read from the game's data files) - what a thing IS, by the game's GUID,
  its official picture, what a bundle holds, and every rotation date;
* every thing's own wiki page (``wiki-gemstore-history``) - each period it was
  in the store, with its discount, including the one running now and the ones
  already announced;
* the wiki's store list (``gemstore``) - availability and price on the day its
  page was last edited, which it keeps in its header;
* the wiki's facts from "Gem Store/data (historical)" (``wiki-requirements``) -
  earlier prices, undated;
* gw2.app's item pages - a "Gem Store" seller with the regular price, and the
  other ways to get the same thing;
* the add-on database's "Gem Store" seller;
* the API's items - icon, rarity, chat code, description, what it unlocks.

The rules, in the block's own order:

a. A thing is a catalogue entry, known by its GUID.  A name of the wiki's list
   that matches no catalogue name - exactly, through the wiki's redirect, or with
   " (container)" added or taken off - is a thing of its own, known by its name.
b. In the store now: (1) a schedule row runs (start <= now < end; an end in 2050
   is no end); else (2) a period of its own page covers now (from, to a real
   date, or ``live``: no end); else (3) the list says "available" and nothing
   dated contradicts it - no schedule row at all, and no page period that ended
   after the list page was last edited; else (4) out.  Periods begin and end at
   16:00 UTC, when the store turns over.
c. Coming back: the schedule's next row after now; "back" when the thing has a
   past period on record (its page, or an earlier historical price), else
   "arrives"; a future period on its page counts the same when the schedule has
   none.
d. The folds: "now" (in the store with an end date, or on sale with a sale
   end), "always" (in the store with no end), "coming" (a return date known),
   "out" (the rest).
e. On sale (in the store now): a covering page period with a discount, until
   that period's end; else the list's own "discounted" where rule b(3) held.
f. The price: the list's regular cost; a discounted list cost worked back
   through the page's discount on the day the list was last edited, an earlier
   price within one gem of that winning; else the highest historical price;
   else gw2.app's seller; else the add-on database's; else none, said through
   ``everywhere.store_price_unknown`` after all four were asked.
g. Only periods that have begun count as "earlier in the store"; since = the
   year of the first; last seen = the latest end already past; habit = the month
   most periods began in, with at least 4 periods, 3 of them in that month.
h. The kind in the game's words, from the API item.
i. What changed is written from these states by the refresh job, keyed by the
   thing: a rename on the wiki or a move between the list's sections is no
   change at all.

It is a pure reading of the reference: nothing here writes except the refresh
job's "what changed" step at the bottom, and that only on the recording PC.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .everywhere import (NO_STORE_DATES, STORE_DATE_SOURCES, STORE_PRICE_SOURCES, store_dates_unknown,
                         store_price_unknown)

# ------------------------------------------------------------------ files --

DIRNAME = "market"
FILENAME = "gemstore-changes.jsonl"
#: The states the refresh job saw at its last pass, to compare the next with.
STATES_FILENAME = "gemstore-states.json"
#: The version of the rules that made a pass's states (block 14, section 5d).  A
#: change of rules is not a change in the store: when the saved states were made
#: by other rules, the pass saves the new ones and writes no line.
#: "3" since block 15, section 6a: one row per thing, so a row stands for every
#: listing of it and the keys of the folded listings are gone from the states.
RULES_VERSION = "3"
HISTORY = "history"

# ------------------------------------------------------------ the rules' numbers --

#: The store turns over at 16:00 UTC; every schedule start and end is at that hour.
TURNOVER_HOUR = 16
#: The schedule's way of saying "no date".
NO_DATE_YEAR = "2050"
#: A habit is said only with at least this many periods ...
HABIT_PERIODS = 4
#: ... at least this many of them begun in the same month.
HABIT_SAME_MONTH = 3
#: An earlier price this close to the worked-back regular price wins over it.
WITHIN_A_GEM = 1
#: The official store picture: ArenaNet's own server, only "_large" exists.
STORE_PICTURE = "https://services.staticwars.com/gw2/img/content/{image}_large.png"
#: The gems currency, in the add-on database and on gw2.app's pages.
GEM_CURRENCY = 4
#: The add-on database's store sellers, the current one first.
ADDON_SELLERS = ("Gem Store", "Gem Store/unavailable", "Gem Store/historical")

#: Which source spoke, for the hover's bracket.
SCHEDULE = "the game's own schedule"
PAGE = "its wiki page"
LIST = "the wiki's store list"

# ------------------------------------------------------------------ the kinds --

#: The four folds, as the picture has them.
FOLD_NOW, FOLD_ALWAYS, FOLD_COMING, FOLD_OUT = "now", "always", "coming", "out"
FOLDS = (FOLD_NOW, FOLD_COMING, FOLD_ALWAYS, FOLD_OUT)

#: The unlock types the API names, in the game's words (block 13, 3h).
UNLOCK_KINDS: Mapping[str, str] = {
    "Outfit": "outfit", "GliderSkin": "glider", "Minipet": "mini", "Ms": "mount skin", "MountSkin": "mount skin",
    "MountRandomUnlock": "mount licence", "MailCarrier": "mail carrier", "Finisher": "finisher",
    "Novelty": "novelty", "Emote": "emote", "JadeBotSkin": "jade bot skin", "MagicDoorSkin": "conjured doorway skin",
    "Dye": "dye", "CraftingRecipe": "recipe", "BagSlot": "bag slot", "BankTab": "bank tab",
    "CollectibleCapacity": "material storage", "SharedSlot": "shared inventory slot",
    "BuildLibrarySlot": "build storage", "BuildLoadoutTab": "build template", "GearLoadoutTab": "equipment template",
    "WardrobeTemplateTab": "fashion template", "Champion": "mist champion", "RandomUnlock": "random unlock",
    # The API's own spelling of it.
    "RandomUlock": "random unlock",
}
BUNDLE = "bundle"
SKIN = "skin"
STORY = "story and expansions"
STORE_ITEM = "store item"
#: A Living World episode's name ("3. A Crack in the Ice", "Prologue: Bound by
#: Blood", "Visions of the Past: Steel and Fire") and the expansion upgrades.
_STORY = re.compile(r"^(?:\d+\.\s|Prologue:|Visions of the Past:|Living World Season|"
                    r".*\b(?:Deluxe|Ultimate|Standard) (?:Upgrade|Edition)\b|.*\bExpansion\b(?! Waypoint))", re.I)

# ------------------------------------------------------------------ helpers --


def _utc(stamp: Any) -> _dt.datetime | None:
    text = str(stamp or "").strip()
    if not text:
        return None
    try:
        found = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if found.tzinfo is None:
        found = found.replace(tzinfo=_dt.timezone.utc)
    return found.astimezone(_dt.timezone.utc)


def _turnover(day: str) -> _dt.datetime | None:
    """A wiki date as the moment the store turns over that day: 16:00 UTC."""
    try:
        found = _dt.date.fromisoformat(str(day or "").strip())
    except ValueError:
        return None
    return _dt.datetime(found.year, found.month, found.day, TURNOVER_HOUR, tzinfo=_dt.timezone.utc)


def _whole(raw: Any) -> int | None:
    try:
        return int(str(raw).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _percent(raw: Any) -> int | None:
    found = re.match(r"^\s*(\d{1,2})\s*%?\s*$", str(raw or ""))
    return int(found.group(1)) if found else None


def plain(text: str) -> str:
    """A wiki name as a person reads it."""
    said = str(text or "")
    said = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", said)
    said = re.sub(r"\{\{[^{}]*\}\}", "", said)
    return re.sub(r"\s+", " ", said.replace("''", "")).strip()


def _without_container(name: str) -> str:
    return re.sub(r"\s*\(container\)\s*$", "", str(name or ""), flags=re.I).strip()


#: The wiki's own ways of telling two pages of one name apart, and the game's
#: name in front of an expansion: "Tempest Cape (package)", "Transmutation
#: Charge (item)", "Guild Wars 2: Path of Fire—Deluxe Upgrade".
_DISAMBIGUATOR = re.compile(r"\s*\((?:container|package|item)\)\s*$", re.I)
_GAME_PREFIX = re.compile(r"^Guild Wars 2:\s*", re.I)


def _join_key(name: str) -> str:
    """A name as the joins compare it: its case, the wiki's disambiguator and the
    game's own name in front set aside."""
    said = _GAME_PREFIX.sub("", _DISAMBIGUATOR.sub("", str(name or "")))
    return re.sub(r"\s+", " ", said).strip().casefold()


# ------------------------------------------------------------- the sources --


@dataclass
class Period:
    """One period of a thing's own wiki page."""

    start: str
    end: str
    off: int | None
    note: str
    begins: _dt.datetime
    #: When it ended or ends; None for "live" and for words or nothing.
    ends: _dt.datetime | None
    live: bool

    def covers(self, now: _dt.datetime) -> bool:
        return self.begins <= now and (self.live or (self.ends is not None and now < self.ends))

    def begun(self, now: _dt.datetime) -> bool:
        return self.begins <= now


@dataclass
class Sources:
    """Every source the rules read, loaded once per change of the reference."""

    reference_dir: Path
    catalogue: dict[str, dict[str, Any]] = field(default_factory=dict)
    schedule: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    #: The store's sections by their GUID, as the schedule's rows name them.
    categories: dict[str, str] = field(default_factory=dict)
    build: int | None = None
    #: The last real date the schedule reaches, and when the catalogue was fetched.
    schedule_reaches: _dt.datetime | None = None
    catalogue_fetched_at: _dt.datetime | None = None
    histories: dict[str, dict[str, Any]] = field(default_factory=dict)
    wiki_list: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    list_edited_at: _dt.datetime | None = None
    #: name -> [(gems, how many for that price)]: a pack's price is kept with its size.
    historical: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    items_by_name: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    items_by_id: dict[int, dict[str, Any]] = field(default_factory=dict)
    #: item id -> (gems, how many), the add-on database's Gem Store sellers.
    addon: dict[int, tuple[int, int]] = field(default_factory=dict)
    #: What was missing when these were read, said on the screen, never hidden.
    missing: list[str] = field(default_factory=list)
    gw2app: Any = None
    #: Which item unlocks what (compass.unlocks), read with the items.
    unlocks: Any = None
    #: The one lookup the hover's "other ways to get it" asks, made when first asked.
    _look: Any = field(default=None, repr=False)
    #: What is in a box, asked of every place that lists it (block 17, 1a); made when first asked.
    _boxes: Any = field(default=None, repr=False)

    def boxes(self) -> Any:
        """The one lookup of what is in a box (compass.everywhere.BoxContents)."""
        if self._boxes is None:
            from .everywhere import BoxContents

            self._boxes = BoxContents(reference_dir=self.reference_dir, items_by_id=self.items_by_id,
                                      items_by_name=self.items_by_name, gw2app=self.gw2app)
        return self._boxes

    def gw2app_price(self, item_id: int | None) -> tuple[int, int] | None:
        """gw2.app's "Gem Store" seller for this item: (gems, how many), the smallest offer."""
        if not item_id or self.gw2app is None:
            return None
        try:
            page = self.gw2app.page(int(item_id)) or {}
        except Exception:                               # noqa: BLE001 - an unreadable page is no answer
            return None
        data = page.get("data", page) if isinstance(page, Mapping) else {}
        found: list[tuple[int, int]] = []
        for method in (data or {}).get("acquisitionMethods") or ():
            offer = method.get("vendoritem") if isinstance(method, Mapping) else None
            if not isinstance(offer, Mapping):
                continue
            if str((offer.get("vendor") or {}).get("name") or "") != "Gem Store":
                continue
            count = _whole(offer.get("output_item_count")) or 1
            for ingredient in offer.get("ingredients") or ():
                if ingredient.get("type") == "Currency" and int(ingredient.get("id") or 0) == GEM_CURRENCY:
                    gems = _whole(ingredient.get("count"))
                    if gems:
                        found.append((gems, count))
        return _one_or_smallest_pack(found)

    def other_ways(self, item_id: int | None, name: str) -> list[str]:
        """gw2.app's other ways for the same item, in the words the Item screen's
        "Other ways" table uses - the Gem Store's own offer left out - with what a
        way costs where the source says ("the Wizard's Vault, 500 Astral Acclaim").

        One lookup is kept for these sources: the hover asks for one thing at a
        time, and a lookup built for each would read the wiki's facts each time."""
        if not item_id:
            return []
        try:
            if self._look is None:
                from .everywhere import Everywhere

                self._look = Everywhere(reference_dir=self.reference_dir, gw2app=self.gw2app)
            ways = self._look.ways(item_id=int(item_id), name=name)
        except Exception:                               # noqa: BLE001 - no ways is an answer
            return []
        said = []
        for way in ways:
            words = str(getattr(way, "words", "") or "").strip()
            if not words or "gem store" in words.lower():
                continue
            cost = " + ".join(f"{int(one.quantity):,} {one.name}" for one in getattr(way, "ingredients", ()) or ()
                              if getattr(one, "name", "") and getattr(one, "quantity", 0))
            if not cost and words == VAULT_WORDS:
                cost = self._vault_cost(int(item_id))
            if cost and cost not in words:
                words = f"{words}, {cost}"
            if words not in said:
                said.append(words)
        return said


    def _vault_cost(self, item_id: int) -> str:
        """"500 Astral Acclaim": what the Wizard's Vault asks, from gw2.app's page for
        the item, the currency's name from the API's own list."""
        try:
            page = self.gw2app.page(item_id) or {}
        except Exception:                               # noqa: BLE001 - no page is no cost
            return ""
        data = page.get("data", page) if isinstance(page, Mapping) else {}
        for method in (data or {}).get("acquisitionMethods") or ():
            listing = method.get("wvlisting") if isinstance(method, Mapping) else None
            cost = _whole((listing or {}).get("cost")) if isinstance(listing, Mapping) else None
            if not cost:
                continue
            name = str(((self._look.currency(VAULT_CURRENCY) if self._look is not None else None) or {})
                       .get("name") or "")
            if not name:
                return ""
            many = _whole(listing.get("item_count")) or 1
            return f"{cost:,} {name}" + (f" for {many:,}" if many > 1 else "")
        return ""


#: What the one lookup calls a Wizard's Vault listing, and the currency it asks
#: (the API's id for Astral Acclaim): the store's hover names the cost with it.
VAULT_WORDS = "the Wizard's Vault"
VAULT_CURRENCY = 63

_CACHE: dict[str, tuple[tuple, Sources]] = {}


def _stamp(*paths: Path) -> tuple:
    out = []
    for path in paths:
        try:
            info = path.stat()
            out.append((str(path), info.st_mtime_ns, info.st_size))
        except OSError:
            out.append((str(path), None, None))
    return tuple(out)


def load(reference_dir: str | Path, *, items: bool = True, viewer: bool = False) -> Sources:
    """Everything the rules read, from one reference folder; kept until a file changes."""
    root = Path(reference_dir)
    files = (root / "gemstore-catalogue" / "gemstore.json", root / "wiki-gemstore-history" / "history.jsonl",
             root / "gemstore" / "gemstore.json", root / "wiki-requirements" / "requirements.jsonl",
             root / "api-items" / "items.jsonl", root / "mysticcrafting" / "mysticcrafting-data.db",
             root / "manifest.json")
    key = f"{root}|{items}"
    stamp = _stamp(*files)
    kept = _CACHE.get(key)
    if kept is not None and kept[0] == stamp:
        return kept[1]
    sources = _read(root, items=items, viewer=viewer)
    _CACHE.clear()
    _CACHE[key] = (stamp, sources)
    return sources


def _read(root: Path, *, items: bool, viewer: bool) -> Sources:
    from .sources.gemstore_catalogue import is_no_date
    from .sources.gemstore_catalogue import load as load_catalogue
    from .sources.wiki_gemstore_history import load as load_histories

    found = Sources(reference_dir=root)
    catalogue = load_catalogue(root) or {}
    if not catalogue:
        found.missing.append("the game's own store catalogue is not loaded")
    found.build = catalogue.get("build")
    found.categories = {str(guid): str(row.get("name") or "")
                        for guid, row in (catalogue.get("categories") or {}).items() if isinstance(row, Mapping)}
    found.catalogue = {str(guid): dict(entry) for guid, entry in (catalogue.get("items") or {}).items()
                       if isinstance(entry, Mapping) and str(entry.get("name") or "").strip()}
    reaches: list[_dt.datetime] = []
    for row in catalogue.get("schedule") or ():
        if not isinstance(row, Mapping) or str(row.get("item")) not in found.catalogue:
            continue
        start, end = _utc(row.get("start")), _utc(row.get("end"))
        if start is None or end is None:
            continue
        found.schedule.setdefault(str(row["item"]), []).append(
            {"start": start, "end": None if is_no_date(row.get("end")) else end,
             "no_start": is_no_date(row.get("start")), "category": row.get("category")})
        for moment in (start, end):
            if not is_no_date(moment.isoformat()):
                reaches.append(moment)
    for rows in found.schedule.values():
        rows.sort(key=lambda r: r["start"])
    found.schedule_reaches = max(reaches) if reaches else None
    found.catalogue_fetched_at = _fetched_at(root, "gemstore-catalogue")
    found.histories = load_histories(root)
    if not found.histories:
        found.missing.append("the store things' own wiki pages are not loaded")
    _read_list(root, found)
    found.historical = _historical_prices(root)
    found.addon = _addon_prices(root)
    if items:
        _read_items(root, found)
        from .unlocks import index_for

        found.unlocks = index_for(root)
    try:
        from .graph.gw2app_data import Gw2AppData

        found.gw2app = Gw2AppData(root, bundled=viewer)
    except Exception:                                   # noqa: BLE001 - no gw2.app is an answer
        found.gw2app = None
    return found


def _fetched_at(root: Path, name: str) -> _dt.datetime | None:
    try:
        from .manifest import MANIFEST_FILENAME, Manifest

        entry = Manifest.load(root / MANIFEST_FILENAME).get(name)
    except Exception:                                   # noqa: BLE001
        return None
    return _utc(getattr(entry, "fetched_at", None)) if entry is not None else None


def _read_list(root: Path, found: Sources) -> None:
    path = root / "gemstore" / "gemstore.json"
    if not path.is_file():
        found.missing.append("the wiki's store list is not loaded")
        return
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        found.missing.append("the wiki's store list does not read")
        return
    header = document.get("_compass") or {}
    found.list_edited_at = _utc(header.get("page_timestamp"))
    for entry in document.get("entries") or ():
        name = plain(str(entry.get("item") or ""))
        if name:
            found.wiki_list.setdefault(name, []).append(dict(entry, item=name))


_HISTORICAL = '"Gem Store/data (historical)'


def _historical_prices(root: Path) -> dict[str, list[tuple[int, int]]]:
    """The earlier prices the wiki keeps on "Gem Store/data (historical)", by name, each
    with how many it bought: (gems, how many)."""
    path = root / "wiki-requirements" / "requirements.jsonl"
    prices: dict[str, list[tuple[int, int]]] = {}
    if not path.is_file():
        return prices
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if _HISTORICAL not in line:
                continue
            try:
                row = json.loads(line)
                extra = row.get("extra") or {}
                cost = json.loads((extra.get("Has item cost") or ["{}"])[0])
                value = _whole(((cost.get("Has item value") or {}).get("item") or [""])[0])
                quantity = _whole((extra.get("Has item quantity") or ["1"])[0]) or 1
            except (ValueError, TypeError, AttributeError, IndexError):
                continue
            name = plain(str(row.get("key") or ""))
            if name and value:
                prices.setdefault(name, []).append((value, quantity))
    return prices


def _addon_prices(root: Path) -> dict[int, int]:
    """The add-on database's Gem Store sellers: item id -> gems, the current seller first."""
    path = root / "mysticcrafting" / "mysticcrafting-data.db"
    prices: dict[int, int] = {}
    if not path.is_file():
        return prices
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return prices
    try:
        rows = connection.execute(
            "select v.Name, s.ItemId, c.UnitPrice, coalesce(s.ItemQuantity, 1) from VendorSellsItem s "
            "join Vendor v on v.Id = s.VendorId "
            "join VendorSellsItemCost c on c.VendorSellsItemId = s.Id "
            f"where c.CurrencyId = {GEM_CURRENCY} and v.Name in ({','.join('?' * len(ADDON_SELLERS))})",
            ADDON_SELLERS).fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        connection.close()
    rank = {name: n for n, name in enumerate(ADDON_SELLERS)}
    offers: dict[int, list[tuple[int, int, int]]] = {}
    for seller, item_id, price, quantity in rows:
        if item_id is None or price is None:
            continue
        offers.setdefault(int(item_id), []).append((rank.get(seller, 9), int(price), int(quantity or 1)))
    best: dict[int, tuple[int, int]] = {}
    for item_id, found in offers.items():
        seller = min(one[0] for one in found)
        chosen = _one_or_smallest_pack([(price, many) for rank_, price, many in found if rank_ == seller])
        if chosen:
            best[item_id] = chosen
    return best


def _one_or_smallest_pack(offers: Iterable[tuple[int, int]]) -> tuple[int, int] | None:
    """One of it when any source sells one; else the smallest pack the store sells,
    with its size - a thing sold only in fives is priced as the store prices it."""
    found = [(int(gems), int(many or 1)) for gems, many in offers if gems]
    if not found:
        return None
    fewest = min(many for _, many in found)
    return max((gems, many) for gems, many in found if many == fewest)


def _read_items(root: Path, found: Sources) -> None:
    """The API items of the store's names, and of the catalogue's ids, and nothing else."""
    path = root / "api-items" / "items.jsonl"
    if not path.is_file():
        found.missing.append("the API's items are not loaded")
        return
    wanted: set[str] = set()
    for entry in found.catalogue.values():
        name = str(entry.get("name") or "").strip()
        wanted |= {name, f"{name} (container)", _without_container(name)}
    for name in found.wiki_list:
        wanted |= {name, _without_container(name)}
    for row in found.histories.values():
        if row.get("redirect"):
            wanted.add(str(row["redirect"]))
    ids = {int(entry.get("id") or 0) for entry in found.catalogue.values()} - {0}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            row = row.get("data", row) if isinstance(row, Mapping) else None
            if not isinstance(row, Mapping) or row.get("id") is None:
                continue
            name = str(row.get("name") or "")
            if name in wanted or int(row["id"]) in ids:
                item = dict(row)
                found.items_by_id[int(item["id"])] = item
                if name in wanted:
                    found.items_by_name.setdefault(name, []).append(item)
    for rows in found.items_by_name.values():
        rows.sort(key=lambda r: int(r["id"]))


# ------------------------------------------------------------ what a thing is --


@dataclass
class Thing:
    """One thing of the store, joined across its sources: who it is, before any "now"."""

    key: str
    name: str
    guid: str = ""
    entry: dict[str, Any] = field(default_factory=dict)
    #: The names the wiki's list files it under.
    list_names: list[str] = field(default_factory=list)
    history: dict[str, Any] = field(default_factory=dict)
    item: dict[str, Any] | None = None
    #: The wiki page it was renamed to, if its name redirects.
    renamed_to: str = ""
    periods: list[Period] = field(default_factory=list)
    schedule: list[dict[str, Any]] = field(default_factory=list)

    @property
    def item_id(self) -> int | None:
        return int(self.item["id"]) if self.item else None

    @property
    def list_entries(self) -> list[dict[str, Any]]:
        return self._entries

    _entries: list[dict[str, Any]] = field(default_factory=list)
    #: The wiki page its facts were read from: what says two listings are one
    #: thing (block 15, section 6a).
    page: str = ""
    #: The store's listings this row stands for: itself first, then every other
    #: listing of the same thing folded into it.
    listings: list["Thing"] = field(default_factory=list)
    #: What tells it from another row of the same name, when there is one.
    apart: str = ""

    @property
    def code(self) -> int | None:
        """The catalogue's item id - which is the chat code - or None for a bundle."""
        return int(self.entry.get("id") or 0) or None

    @property
    def every(self) -> list["Thing"]:
        return self.listings or [self]

    @property
    def keys(self) -> list[str]:
        """Its key and the keys of the listings folded into it: a star on any counts."""
        return list(dict.fromkeys([self.key] + [one.key for one in self.every]))

    @property
    def hidden(self) -> bool:
        """Kept out of the store's own listings: every listing of it is."""
        return all("hidden" in (one.entry.get("flags") or ()) for one in self.every)

    @property
    def contents(self) -> dict[str, int]:
        """What is in it: its own listing's contents, else the first folded listing's that has any."""
        for one in self.every:
            found = one.entry.get("contents") or {}
            if found:
                return {str(guid): int(count or 1) for guid, count in found.items()}
        return {}


def things(sources: Sources) -> list[Thing]:
    """Every thing of the store: every catalogue entry, and every list name that is no catalogue entry."""
    by_name: dict[str, list[str]] = {}
    for guid, entry in sources.catalogue.items():
        by_name.setdefault(str(entry["name"]).strip(), []).append(guid)
    by_key: dict[str, list[str]] = {}
    for guid, entry in sources.catalogue.items():
        by_key.setdefault(_join_key(entry["name"]), []).append(guid)
    joined_names: dict[str, str] = {}                # a list name -> the catalogue GUID it joins
    for name in sources.wiki_list:
        guid = _catalogue_guid(name, by_name, sources) or _loosely(name, by_key, sources)
        if guid:
            joined_names[name] = guid
    out: list[Thing] = []
    lists_of: dict[str, list[str]] = {}
    for name, guid in joined_names.items():
        lists_of.setdefault(guid, []).append(name)
    for guid, entry in sources.catalogue.items():
        name = str(entry["name"]).strip()
        thing = Thing(key=guid, name=name, guid=guid, entry=entry, list_names=sorted(lists_of.get(guid, [])))
        _join(thing, sources)
        out.append(thing)
    for name in sorted(sources.wiki_list):
        if name in joined_names:
            continue
        thing = Thing(key=f"name:{name}", name=name, list_names=[name])
        _join(thing, sources)
        out.append(thing)
    return tell_apart(one_per_thing(out), sources)


def one_per_thing(found: list[Thing]) -> list[Thing]:
    """One row per THING (block 15, section 6a; list item 87).

    The catalogue keeps several listings for one thing - the cape skin and the
    bundle that sells it with its straps, the gathering-tool pack twice with one
    of them hidden - and the screen showed each: 78 names on 158 rows on 21
    September, Infinite Volatile Magic Gathering Tools twice in Always with the
    rotation date on one of them.  Listings that are the same thing - the same
    chat code, or the same wiki page - are folded into one, which carries every
    fact any of them has.  Two listings with different chat codes really are
    different items (Jack-in-the-Box Scythe 44876, soulbound, and 48934, account
    bound): both stay, and tell_apart says what tells them apart.  A listing
    with no chat code on a page that has two goes with neither.
    """
    parent = list(range(len(found)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(a: int, b: int) -> None:
        parent[root(b)] = root(a)

    by_code: dict[int, list[int]] = {}
    for n, thing in enumerate(found):
        if thing.code:
            by_code.setdefault(thing.code, []).append(n)
    for ones in by_code.values():
        for n in ones[1:]:
            join(ones[0], n)
    # The wiki keeps "Emblazoned Cape (package)" beside "Emblazoned Cape", the
    # cape sold with its straps and the cape itself: one thing, so the page is
    # read the way the list names are joined - "(package)", "(item)" and the
    # game's name in front set aside.
    by_page: dict[str, list[int]] = {}
    for n, thing in enumerate(found):
        by_page.setdefault(_join_key(thing.page or thing.name), []).append(n)
    for ones in by_page.values():
        if len({found[n].code for n in ones if found[n].code}) <= 1:
            for n in ones[1:]:
                join(ones[0], n)
    # One row per API item (block 17, section 1c).  Week 1 Black Lion Stolen
    # Goods had three rows and the Customer Appreciation Package and the Dye
    # Pack two each: their listings carry chat codes the API does not know
    # (100988, 100990, 101006; 67278) or none, so each fell back to the API item
    # of the same name, and the two joins above keep listings with different
    # codes apart.  The item a row stands for is what he sees; two rows of one
    # item are one thing.
    by_item: dict[int, list[int]] = {}
    for n, thing in enumerate(found):
        if thing.item_id is not None:
            by_item.setdefault(thing.item_id, []).append(n)
    for ones in by_item.values():
        for n in ones[1:]:
            join(ones[0], n)
    groups: dict[int, list[Thing]] = {}
    for n, thing in enumerate(found):
        groups.setdefault(root(n), []).append(thing)
    return [_fold(ones) for ones in groups.values()]


def _fold(ones: list[Thing]) -> Thing:
    """The listings of one thing as one row: the listing with a chat code that the
    store shows leads, and the others are folded into it."""
    if len(ones) == 1:
        return ones[0]

    def rank(pair: tuple[int, Thing]) -> tuple[int, int, int, int]:
        # A chat code first, then a listing the store shows, then the one whose
        # name is the wiki page's own, then the catalogue's order.
        n, thing = pair
        return (0 if thing.code else 1, 1 if "hidden" in (thing.entry.get("flags") or ()) else 0,
                0 if _join_key(thing.name) == _join_key(thing.page or thing.name) else 1, n)

    lead = min(enumerate(ones), key=rank)[1]
    rest = [one for one in ones if one is not lead]
    lead.listings = [lead, *rest]
    lead.list_names = sorted(set(lead.list_names).union(*(one.list_names for one in rest)))
    seen: set[tuple[Any, ...]] = set()
    schedule: list[dict[str, Any]] = []
    for one in ones:
        for row in one.schedule:
            mark = (row["start"], row["end"], row.get("category"))
            if mark not in seen:
                seen.add(mark)
                schedule.append(row)
    lead.schedule = sorted(schedule, key=lambda r: r["start"])
    entries: list[dict[str, Any]] = []
    had: set[int] = set()
    for one in ones:
        for entry in one.list_entries:
            if id(entry) not in had:
                had.add(id(entry))
                entries.append(entry)
    lead._entries = entries
    if not lead.history:
        for one in rest:
            if one.history:
                lead.history, lead.periods, lead.renamed_to = one.history, one.periods, one.renamed_to
                break
    if lead.item is None and not lead.code:
        lead.item = next((one.item for one in rest if one.item is not None), None)
    return lead


def by_guid_of(found: Iterable[Thing]) -> dict[str, Thing]:
    """Every listing's GUID -> the row that stands for it, a folded listing's too."""
    out: dict[str, Thing] = {}
    for thing in found:
        for one in thing.every:
            if one.guid:
                out[one.guid] = thing
    return out


def aliases_of(found: Iterable[Thing]) -> dict[str, str]:
    """A folded listing's key -> the key of the row that stands for it: a star on
    either counts for the row, and its reminder follows it (block 15, section 6a)."""
    return {alias: thing.key for thing in found for alias in thing.keys if alias != thing.key}


def chat_link_of(item_id: int | None) -> str:
    """The game's chat code for an item id, written as the API writes it."""
    if not item_id:
        return ""
    import base64

    return "[&" + base64.b64encode(bytes([2, 1]) + int(item_id).to_bytes(3, "little") + b"\x00").decode("ascii") + "]"


#: Two rows share a name (block 15, section 6a): what tells this one apart.
APART = "{count} things share this name · this one: {facts}"
APART_INSIDE = "sold inside {bundle}"
APART_SECTION = "in the store's {section} section"
APART_HIDDEN = "a listing the store keeps hidden"
APART_SHOWN = "a listing the store shows"
APART_SOULBOUND = "Soulbound on Use"
APART_ACCOUNT_BOUND = "Account Bound on Use"
APART_BUNDLE = "a bundle holding {things}"
APART_CODE = "chat code {code}"
#: How many facts besides the chat code a row says.
APART_FACTS = 2


def _holders(sources: Sources) -> dict[str, list[str]]:
    """Which bundles of the catalogue hold each listing, by the listing's GUID."""
    out: dict[str, list[str]] = {}
    for entry in sources.catalogue.values():
        for guid in (entry.get("contents") or {}):
            out.setdefault(str(guid), []).append(str(entry.get("name") or "").strip())
    return {guid: sorted(set(names)) for guid, names in out.items()}


def _facts_of(thing: Thing, sources: Sources, holders: Mapping[str, list[str]]) -> list[tuple[str, str]]:
    """The facts that can tell a row from another of its name, in the order they
    are said: which bundle sells it and the store's section (the catalogue's own
    fields), the item's binding, whether the store shows the listing, and the
    chat code."""
    inside = sorted({name for one in thing.every for name in holders.get(one.guid, ())})
    held = [str((sources.catalogue.get(guid) or {}).get("name") or "").strip() for guid in thing.contents]
    held = [name for name in held if name]
    sections = [sources.categories.get(str(row.get("category") or ""), "") for row in thing.schedule]
    sections = [name for name in sections if name]
    flags = set((thing.item or {}).get("flags") or ())
    bound = (APART_SOULBOUND if "SoulBindOnUse" in flags
             else APART_ACCOUNT_BOUND if "AccountBindOnUse" in flags else "")
    # The chat code is the catalogue's own item id, never the API item's: an
    # API item found by name would give two listings the one code.
    code = chat_link_of(thing.code)
    return [("inside", APART_INSIDE.format(bundle=inside[0]) if inside else ""),
            ("bundle", APART_BUNDLE.format(things=", ".join(held[:3])) if held else ""),
            ("section", APART_SECTION.format(section=sections[0]) if sections else ""),
            ("bound", bound),
            ("shown", APART_HIDDEN if thing.hidden else APART_SHOWN),
            ("code", APART_CODE.format(code=code) if code else "")]


def tell_apart(found: list[Thing], sources: Sources) -> list[Thing]:
    """Rows that still share a name after the join say what tells them apart,
    and say which fact it is.  A fact is said only where it differs between the
    rows; the chat code, which always does, comes last."""
    by_name: dict[str, list[Thing]] = {}
    for thing in found:
        thing.apart = ""
        by_name.setdefault(thing.name.casefold(), []).append(thing)
    holders = _holders(sources)
    for ones in by_name.values():
        if len(ones) < 2:
            continue
        facts = [_facts_of(thing, sources, holders) for thing in ones]
        for thing, own in zip(ones, facts):
            said: list[str] = []
            code = ""
            for label, words in own:
                if not words:
                    continue
                if label == "code":
                    code = words
                    continue
                others = [dict(other).get(label, "") for other in facts if other is not own]
                if any(other != words for other in others):
                    said.append(words)
            said = said[:APART_FACTS] + ([code] if code else [])
            thing.apart = APART.format(count=len(ones), facts=", ".join(said))
    return found


def _catalogue_guid(name: str, by_name: Mapping[str, list[str]], sources: Sources) -> str:
    """The catalogue entry a list name is: exactly, through the wiki's redirect, or with
    " (container)" added or taken off.  "" when it is none of them."""
    candidates = [name, _without_container(name), f"{name} (container)"]
    redirect = str((sources.histories.get(name) or {}).get("redirect") or "")
    if redirect:
        candidates += [redirect, _without_container(redirect)]
    for candidate in candidates:
        found = by_name.get(candidate)
        if found:
            return found[0]
    return ""


def _loosely(name: str, by_key: Mapping[str, list[str]], sources: Sources) -> str:
    """The catalogue entry a list name is once its case, the wiki's "(package)" or
    "(item)" and the game's "Guild Wars 2: " in front are set aside.  Where the
    catalogue holds two of that name, "(package)" is the bundle and "(item)" is not."""
    found = by_key.get(_join_key(name)) or []
    if len(found) <= 1:
        return found[0] if found else ""
    bundles = [g for g in found if sources.catalogue[g].get("contents")]
    if name.lower().endswith("(package)") and bundles:
        return bundles[0]
    singles = [g for g in found if not sources.catalogue[g].get("contents")]
    return (singles or found)[0]


def _join(thing: Thing, sources: Sources) -> None:
    names = [thing.name, f"{thing.name} (container)", _without_container(thing.name), *thing.list_names]
    history = {}
    for name in names:
        row = sources.histories.get(name)
        if row and row.get("rows"):
            history = row
            break
    if not history:
        history = sources.histories.get(thing.name) or {}
    thing.history = dict(history)
    thing.page = str(history.get("page") or "") or thing.name
    thing.renamed_to = str(history.get("redirect") or "")
    thing.periods = periods_of(history)
    thing.schedule = list(sources.schedule.get(thing.guid, ())) if thing.guid else []
    entries: list[dict[str, Any]] = []
    for name in dict.fromkeys([*thing.list_names, thing.name, f"{thing.name} (container)"]):
        entries += sources.wiki_list.get(name, [])
    thing._entries = entries
    thing.item = _item_of(thing, sources)


def periods_of(history: Mapping[str, Any]) -> list[Period]:
    out: list[Period] = []
    for row in history.get("rows") or ():
        begins = _turnover(str(row.get("from") or ""))
        if begins is None:
            continue
        end = str(row.get("to") or "").strip()
        live = end.lower() == "live"
        out.append(Period(start=str(row.get("from")), end=end, off=_percent(row.get("off")),
                          note=str(row.get("note") or ""), begins=begins,
                          ends=None if live else _turnover(end), live=live))
    out.sort(key=lambda p: p.begins)
    return out


def _item_of(thing: Thing, sources: Sources) -> dict[str, Any] | None:
    """The API item of this thing: by the catalogue's id only when that item has the same
    name (exactly, or through the wiki's redirect); else the API item of the same name."""
    names = [thing.name]
    if thing.renamed_to:
        names.append(thing.renamed_to)
    item_id = int(thing.entry.get("id") or 0)
    if item_id and item_id in sources.items_by_id:
        item = sources.items_by_id[item_id]
        if str(item.get("name") or "") in names:
            return item
    for name in names:
        found = sources.items_by_name.get(name)
        if found:
            return found[0]
    return None


# --------------------------------------------------------------- the state --


@dataclass
class State:
    """One thing at one moment: everything a row, a hover or a reminder says."""

    key: str
    name: str
    guid: str = ""
    item_id: int | None = None
    in_store: bool = False
    #: When it leaves; None with in_store for "no end date".
    until: _dt.datetime | None = None
    #: Which source said it is in the store, and until when.
    said_by: str = ""
    back_from: _dt.datetime | None = None
    back_to: _dt.datetime | None = None
    back_said_by: str = ""
    returning: bool = False
    fold: str = FOLD_OUT
    on_sale: bool = False
    off: int | None = None
    sale_until: _dt.datetime | None = None
    sale_said_by: str = ""
    regular: int | None = None
    regular_said_by: str = ""
    #: How many the price buys: 1, or the size of the only pack the store sells.
    per: int = 1
    price_now: int | None = None
    #: "no price on record yet", through everywhere.py, when no source had one.
    no_price: str = ""
    #: The periods that have begun, oldest first, each with its price.
    earlier: list[dict[str, Any]] = field(default_factory=list)
    times: int = 0
    since: str = ""
    last_seen: _dt.datetime | None = None
    habit: tuple[int, int, int] | None = None
    #: "no store dates on record", through everywhere.py, when nothing is dated anywhere.
    no_dates: str = ""
    kind: str = STORE_ITEM
    rarity: str = ""
    chat_link: str = ""
    description: str = ""
    icon: str = ""
    icon_from: str = ""
    picture: str = ""
    contents: list[dict[str, Any]] = field(default_factory=list)
    renamed_to: str = ""
    hidden: bool = False
    #: Two rows share this name: what tells this one apart (block 15, section 6a).
    apart: str = ""
    #: An earlier price in "Gem Store/data (historical)": in the store before, undated.
    returning_by_price: bool = False
    #: A thing always in the store that is also on the game's rotation (block 14,
    #: section 5a): the rotation's two dates, and whether it is running now.  The
    #: rotation's end is not the day it leaves - it does not leave.
    rotation_from: _dt.datetime | None = None
    rotation_to: _dt.datetime | None = None
    rotation_running: bool = False

    @property
    def ends(self) -> _dt.datetime | None:
        """What "leaving or sale ending within 7 days" measures: the earlier of the two."""
        dates = [d for d in (self.until, self.sale_until) if d is not None]
        return min(dates) if dates else None


def state_of(thing: Thing, sources: Sources, now: _dt.datetime,
             *, by_guid: Mapping[str, Thing] | None = None) -> State:
    """What this thing is doing at ``now``, by the rules of block 13, section 3."""
    now = now.astimezone(_dt.timezone.utc)
    said = State(key=thing.key, name=thing.name, guid=thing.guid, item_id=thing.item_id,
                 renamed_to=thing.renamed_to, hidden=thing.hidden, apart=thing.apart)
    _where_it_is(said, thing, sources, now)
    _its_past(said, thing, sources, now)
    _its_price(said, thing, sources, now)
    _what_it_is(said, thing, sources, by_guid or {})
    if said.in_store:
        said.fold = FOLD_NOW if (said.until is not None or said.sale_until is not None) else FOLD_ALWAYS
    elif said.back_from is not None:
        said.fold = FOLD_COMING
    else:
        said.fold = FOLD_OUT
    return said


def _live_before(thing: Thing, start: _dt.datetime) -> bool:
    """Whether the thing's own page has a live period that began BEFORE this
    rotation row began (block 14, section 5a).

    Then it is always in the store, and the row is its rotation, not its stay.
    A live period that began ON or after the row's start is an editor who does
    not know the end yet - a thing new with its first rotation - and there the
    schedule's end stands.  By the day: a page dates a period by its day.
    """
    return any(p.live and p.begins.date() < start.date() for p in thing.periods)


def _where_it_is(said: State, thing: Thing, sources: Sources, now: _dt.datetime) -> None:
    # b(1): the game's own schedule.
    running = [row for row in thing.schedule
               if not row["no_start"] and row["start"] <= now and (row["end"] is None or now < row["end"])]
    if running and all(_live_before(thing, row["start"]) for row in running):
        # Always in the store, and on the rotation now: the rotation's end is
        # not the day it leaves (block 14, section 5a).
        said.in_store, said.said_by, said.until = True, PAGE, None
        row = max(running, key=lambda r: r["end"] or _dt.datetime.max.replace(tzinfo=_dt.timezone.utc))
        said.rotation_from, said.rotation_to, said.rotation_running = row["start"], row["end"], True
    elif running:
        said.in_store, said.said_by = True, SCHEDULE
        ends = [row["end"] for row in running]
        said.until = None if any(end is None for end in ends) else max(ends)
    else:
        # b(2): a period of its own page that covers now.
        covering = [p for p in thing.periods if p.covers(now)]
        if covering:
            said.in_store, said.said_by = True, PAGE
            said.until = None if any(p.live for p in covering) else max(p.ends for p in covering)  # type: ignore[type-var]
        elif _the_list_holds(thing, sources):
            said.in_store, said.said_by = True, LIST
            said.until = None
    # 5a: always in the store, and on the rotation again on a day to come.
    if said.in_store and said.until is None and not said.rotation_running:
        again = [row for row in thing.schedule
                 if not row["no_start"] and row["start"] > now and _live_before(thing, row["start"])]
        if again:
            said.rotation_from, said.rotation_to = again[0]["start"], again[0]["end"]
    # c: coming back.
    if not said.in_store:
        coming = [row for row in thing.schedule if not row["no_start"] and row["start"] > now]
        if coming:
            said.back_from, said.back_to, said.back_said_by = coming[0]["start"], coming[0]["end"], SCHEDULE
        else:
            ahead = [p for p in thing.periods if p.begins > now]
            if ahead:
                said.back_from, said.back_to, said.back_said_by = ahead[0].begins, ahead[0].ends, PAGE
    # e: on sale, only while in the store.
    if said.in_store:
        sales = [p for p in thing.periods if p.covers(now) and p.off]
        if sales:
            sale = min(sales, key=lambda p: p.ends or _dt.datetime.max.replace(tzinfo=_dt.timezone.utc))
            said.on_sale, said.off, said.sale_until, said.sale_said_by = True, sale.off, sale.ends, PAGE
        elif said.said_by == LIST and any(_discounted(e) for e in thing.list_entries
                                          if str(e.get("availability")) == "available"):
            said.on_sale, said.sale_said_by = True, LIST


def _discounted(entry: Mapping[str, Any]) -> bool:
    return str(entry.get("discounted") or "").strip().lower() in ("y", "yes", "true", "1")


def _the_list_holds(thing: Thing, sources: Sources) -> bool:
    """b(3): the list says "available" and nothing dated contradicts it."""
    if not any(str(e.get("availability")) == "available" for e in thing.list_entries):
        return False
    if thing.schedule:
        return False                                    # the schedule knows it: its word is the fresher
    edited = sources.list_edited_at
    for period in thing.periods:
        if period.ends is not None and (edited is None or period.ends > edited):
            return False                                # a period that ended after the list was edited
    return True


def _its_past(said: State, thing: Thing, sources: Sources, now: _dt.datetime) -> None:
    begun = [p for p in thing.periods if p.begun(now)]
    said.times = len(begun)
    said.since = begun[0].start[:4] if begun else ""
    ended = [p.ends for p in thing.periods if p.ends is not None and p.ends <= now]
    said.last_seen = max(ended) if ended else None
    months = Counter(p.begins.month for p in begun)
    if len(begun) >= HABIT_PERIODS and months:
        month, count = months.most_common(1)[0]
        if count >= HABIT_SAME_MONTH:
            said.habit = (month, count, len(begun))
    historical = sources.historical.get(thing.name) or sources.historical.get(f"{thing.name} (container)") or []
    said.returning_by_price = bool(historical)
    said.returning = bool(begun) or bool(historical)
    dated = bool(thing.periods) or bool(thing.schedule)
    if not dated:
        said.no_dates = store_dates_unknown(STORE_DATE_SOURCES)


def _its_price(said: State, thing: Thing, sources: Sources, now: _dt.datetime) -> None:
    asked: list[str] = []
    regular, by, per = _regular(thing, sources, asked)
    said.regular, said.regular_said_by, said.per = regular, by, per
    if regular is None:
        said.no_price = store_price_unknown(asked)
        return
    if said.on_sale and said.off:
        said.price_now = round(regular * (1 - said.off / 100))
    elif said.on_sale and said.sale_said_by == LIST:
        costs = [_whole(e.get("cost")) for e in thing.list_entries
                 if _discounted(e) and str(e.get("availability")) == "available" and (_whole(e.get("qty")) or 1) == 1]
        costs = [c for c in costs if c]
        said.price_now = min(costs) if costs else regular
        if said.price_now and regular and said.price_now < regular:
            said.off = round(100 * (1 - said.price_now / regular))
    else:
        said.price_now = regular
    for period in thing.periods:
        if not period.begun(now):
            continue
        said.earlier.append({"from": period.start, "to": period.end, "off": period.off, "note": period.note,
                             "gems": round(regular * (1 - (period.off or 0) / 100))})


def _regular(thing: Thing, sources: Sources, asked: list[str]) -> tuple[int | None, str, int]:
    """f: the regular price, which source gave it, and how many it buys."""
    asked.append(STORE_PRICE_SOURCES[0])
    # One of it where the list sells one; an entry for five or twenty-five is a
    # pack's price, used only where the store sells nothing smaller.
    sized = [(e, _whole(e.get("qty")) or 1) for e in thing.list_entries if _whole(e.get("cost"))]
    fewest = min((many for _, many in sized), default=1)
    entries = [e for e, many in sized if many == fewest]
    historical_all = (sources.historical.get(thing.name) or sources.historical.get(f"{thing.name} (container)")
                      or [])
    historical = [gems for gems, many in historical_all if many == fewest]
    plain_costs = [(_whole(e.get("cost")), str(e.get("availability"))) for e in entries if not _discounted(e)]
    if plain_costs:
        available = [c for c, a in plain_costs if a == "available"]
        if available:
            return available[0], LIST, fewest
        # Entries the list has taken out of the store: the one an earlier price on
        # record agrees with, else the higher.
        agreed = [c for c, _ in plain_costs if c in historical]
        return (agreed[0] if agreed else max(c for c, _ in plain_costs)), LIST, fewest
    cut = [e for e in entries if _discounted(e)]
    if cut and sources.list_edited_at is not None:
        cost = _whole(cut[0].get("cost"))
        edited = sources.list_edited_at
        running = [p for p in thing.periods if p.covers(edited) and p.off]
        if not running:
            # A "discounted" entry the list has not caught up with: the sale it
            # still shows is its page's latest one begun before the edit
            # (Black Lion Held Toy Voucher: 360 on the list of 17 September, the
            # 10 % sale of 25 August to 1 September on its page - 400).
            running = [p for p in thing.periods if p.off and p.begins <= edited][-1:]
        if running and cost:
            worked = round(cost / (1 - running[0].off / 100))
            close = [h for h in historical if abs(h - worked) <= WITHIN_A_GEM]
            return (close[0] if close else worked), LIST, fewest
    asked.append(STORE_PRICE_SOURCES[1])
    chosen = _one_or_smallest_pack(historical_all)
    if chosen:
        return chosen[0], STORE_PRICE_SOURCES[1], chosen[1]
    asked.append(STORE_PRICE_SOURCES[2])
    chosen = sources.gw2app_price(thing.item_id)
    if chosen:
        return chosen[0], STORE_PRICE_SOURCES[2], chosen[1]
    asked.append(STORE_PRICE_SOURCES[3])
    chosen = sources.addon.get(thing.item_id or -1)
    if chosen:
        return chosen[0], STORE_PRICE_SOURCES[3], chosen[1]
    return None, "", 1


def _what_it_is(said: State, thing: Thing, sources: Sources, by_guid: Mapping[str, Thing]) -> None:
    item = thing.item or {}
    said.kind = kind_of(thing, item)
    if said.kind in (STORE_ITEM, "container") and sources.unlocks is not None:
        # The API files some unlocks as plain content ("Ghostly Mail Courier");
        # the unlock list that names the item says what it is.
        from .unlocks import KIND_WORDS

        what = sources.unlocks.of_item(item)
        if what is not None and what[0] != "skins":
            said.kind = KIND_WORDS.get(what[0], said.kind)
    said.rarity = str(item.get("rarity") or "").lower()
    said.chat_link = str(item.get("chat_link") or "")
    said.description = str(item.get("description") or "") or str(thing.history.get("description") or "")
    image = str(thing.entry.get("image") or "")
    said.picture = STORE_PICTURE.format(image=image) if image else ""
    # The icon: the API item's; else the wiki's own file; else the official store picture.
    if item.get("icon"):
        said.icon, said.icon_from = str(item["icon"]), "the API item"
    elif thing.history.get("icon"):
        said.icon, said.icon_from = str(thing.history["icon"]), "the wiki's icon file"
    elif said.picture:
        said.icon, said.icon_from = said.picture, "the official store picture"
    for guid, count in thing.contents.items():
        part = by_guid.get(str(guid))
        if part is None:
            entry = sources.catalogue.get(str(guid)) or {}
            said.contents.append({"name": str(entry.get("name") or guid), "count": int(count or 1)})
            continue
        part_item = part.item or {}
        said.contents.append({"name": part.name, "count": int(count or 1), "key": part.key,
                              "item_id": part.item_id, "icon": str(part_item.get("icon") or part.history.get("icon") or ""),
                              "rarity": str(part_item.get("rarity") or "").lower(),
                              "chat_link": str(part_item.get("chat_link") or "")})


def kind_of(thing: Thing, item: Mapping[str, Any]) -> str:
    """h: the kind in the game's words, never a raw word of the API."""
    if thing.entry.get("contents"):
        return BUNDLE
    details = item.get("details") or {}
    kind, unlock = str(item.get("type") or ""), str(details.get("unlock_type") or "")
    if details.get("skins") or (kind == "Consumable" and details.get("type") == "Transmutation"):
        return SKIN
    if unlock == "Content" and thing.name.endswith("Finisher"):
        return "finisher"
    if unlock in UNLOCK_KINDS:
        return UNLOCK_KINDS[unlock]
    # The API files a mount licence and a random unlock under the item's own
    # type ("Consumable", type "MountRandomUnlock") rather than its unlock type.
    if kind == "Consumable" and str(details.get("type") or "") in ("MountRandomUnlock", "RandomUnlock", "RandomUlock"):
        return UNLOCK_KINDS[str(details["type"])]
    if kind == "MiniPet":
        return "mini"
    if kind == "Gathering":
        return "gathering tool"
    if kind == "Tool" and details.get("type") == "Salvage":
        return "salvage kit"
    if kind == "Gizmo" and details.get("type") == "ContainerKey":
        return "chest key"
    if kind == "Consumable" and details.get("type") in ("Halloween", "Utility") and re.search(r"\bBoost(er)?$", thing.name):
        return "booster"
    if kind == "Container":
        return "outfit" if "outfit" in thing.name.lower() else "container"
    if not item and _STORY.match(thing.name):
        return STORY
    return STORE_ITEM


def yours_of(thing: Thing, account: Any, sources: Sources,
             by_guid: Mapping[str, Thing] | None = None) -> Any:
    """"yours?" for one thing (block 13, section 4): what its item unlocks against
    his account, a bundle through its parts; None where nothing can tell."""
    from .unlocks import owns, owns_parts

    index = sources.unlocks
    if index is None:
        return None
    # Its own item answers first: a joined row is the item, whatever bundle also
    # sells it (block 15, section 6a); a bundle answers through its parts.
    answer = owns(thing.item, account, index) if thing.item is not None else None
    if answer is not None:
        return answer
    contents = thing.contents
    if contents:
        parts = [(by_guid or {}).get(str(guid)) for guid in contents]
        return owns_parts([part.item for part in parts if part is not None and part is not thing], account, index)
    # The store sells some unlocks as a container of the same name ("Witch's
    # Outfit", item 36379, holds the outfit's own unlock item 65201, which the
    # outfits list names).  The other API item of exactly that name answers -
    # when exactly one of them does; two that disagree answer nothing.
    others = [item for item in sources.items_by_name.get(thing.name, ())
              if thing.item is None or int(item.get("id") or 0) != int(thing.item.get("id") or 0)]
    told = [found for found in (owns(item, account, index) for item in others) if found is not None]
    return told[0] if len(told) == 1 else None


def everything(sources: Sources, now: _dt.datetime) -> list[State]:
    """Every thing's state at ``now``."""
    found = things(sources)
    return [state_of(thing, sources, now, by_guid=by_guid_of(found)) for thing in found]


# ---------------------------------------------------------------- the words --

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December")


def next_turn(now: _dt.datetime) -> _dt.datetime:
    """The next moment any thing's state can change by the clock alone: the store's
    turnover (16:00 UTC, when every period and schedule row begins and ends) or a
    new day (UTC: the "5 days left" counts are the calendar's)."""
    utc = now.astimezone(_dt.timezone.utc)
    midnight = _dt.datetime(utc.year, utc.month, utc.day, tzinfo=_dt.timezone.utc) + _dt.timedelta(days=1)
    turnover = _dt.datetime(utc.year, utc.month, utc.day, TURNOVER_HOUR, tzinfo=_dt.timezone.utc)
    if turnover <= utc:
        turnover += _dt.timedelta(days=1)
    return min(midnight, turnover)


def day_words(moment: _dt.datetime, now: _dt.datetime) -> str:
    """"Fri 25 Sep", with the year when it is not this year's."""
    day = moment.astimezone(_dt.timezone.utc)
    said = f"{_WEEKDAYS[day.weekday()]} {day.day} {_MONTHS[day.month - 1]}"
    return said if day.year == now.astimezone(_dt.timezone.utc).year else f"{said} {day.year}"


def date_words(moment: _dt.datetime) -> str:
    """"18 Sep 2026"."""
    day = moment.astimezone(_dt.timezone.utc)
    return f"{day.day} {_MONTHS[day.month - 1]} {day.year}"


def days_until(moment: _dt.datetime, now: _dt.datetime) -> int:
    """Whole days by the calendar, as the store counts them."""
    return (moment.astimezone(_dt.timezone.utc).date() - now.astimezone(_dt.timezone.utc).date()).days


def _in_days(moment: _dt.datetime, now: _dt.datetime) -> str:
    days = days_until(moment, now)
    return "today" if days <= 0 else "1 day" if days == 1 else f"{days} days"


def habit_words(state: State) -> str:
    return f"usually back in {MONTH_NAMES[state.habit[0] - 1]}" if state.habit else ""


def rotation_words(state: State, now: _dt.datetime) -> str:
    """"on the rotation until Tue 6 Oct" / "on the rotation again Fri 9 Oct", or ""."""
    if state.rotation_running and state.rotation_to is not None:
        return f"on the rotation until {day_words(state.rotation_to, now)}"
    if state.rotation_running:
        return "on the rotation now"
    if state.rotation_from is not None:
        return f"on the rotation again {day_words(state.rotation_from, now)}"
    return ""


def state_words(state: State, now: _dt.datetime) -> str:
    """The "in the store" cell, in the picture's words."""
    if state.fold == FOLD_NOW and state.until is not None:
        return f"until {day_words(state.until, now)} · {_in_days(state.until, now)} left"
    rotation = rotation_words(state, now)
    if state.fold == FOLD_NOW:
        return "in the store" + (f" · {rotation}" if rotation else "")
    if state.fold == FOLD_ALWAYS:
        # Block 14, section 5a: "always in the store · on the rotation again Fri 9 Oct".
        return "always in the store" + (f" · {rotation}" if rotation else "")
    if state.fold == FOLD_COMING and state.back_from is not None:
        said = ("back " if state.returning else "arrives ") + day_words(state.back_from, now)
        said += f" · in {_in_days(state.back_from, now)}"
        if state.back_to is not None:
            said += f", until {day_words(state.back_to, now)}"
        return said
    bits = []
    if state.last_seen is not None:
        bits.append(f"last seen {date_words(state.last_seen)}")
    if state.habit:
        bits.append(habit_words(state))
    return " · ".join(bits) if bits else (state.no_dates or NO_STORE_DATES)


def sale_words(state: State, now: _dt.datetime) -> str:
    """"on sale · 20% off · until Tue 22 Sep" - the sale's end named whenever it is not
    the day the thing itself leaves (block 13, 3e)."""
    if not (state.in_store and state.on_sale):
        return ""
    said = "on sale" + (f" · {state.off}% off" if state.off else "")
    if state.sale_until is not None and state.sale_until != state.until:
        said += f" · until {day_words(state.sale_until, now)}"
    return said


def in_the_store_words(state: State, sources: Sources, now: _dt.datetime) -> str:
    """The hover's "in the store" sentence, with the source that spoke in its bracket."""
    if state.in_store and state.until is not None:
        return (f"Now, until {day_words(state.until, now)} ({_in_days(state.until, now)} left; "
                f"{_bracket(state.said_by, sources)}).")
    if state.in_store and state.until is None and (state.rotation_from is not None or state.rotation_running):
        # "Always: it has no end date. On the rotation again Fri 9 Oct, until Fri 23
        # Oct (the game's own schedule)." (block 14, section 5c).
        when = ("On the rotation now" if state.rotation_running
                else f"On the rotation again {day_words(state.rotation_from, now)}")
        if state.rotation_to is not None:
            when += f", until {day_words(state.rotation_to, now)}"
        return f"Always: it has no end date. {when} ({SCHEDULE})."
    if state.in_store and state.fold == FOLD_ALWAYS:
        return f"Always: it has no end date ({_bracket(state.said_by, sources)})."
    if state.in_store:
        return f"Now ({_bracket(state.said_by, sources)})."
    if state.back_from is not None:
        said = ("Not now. Back on " if state.returning else "Not now. It arrives on ") + day_words(state.back_from, now)
        if state.back_to is not None:
            said += f", until {day_words(state.back_to, now)}"
        return said + f" ({_bracket(state.back_said_by, sources)})."
    reaches = sources.schedule_reaches
    return ("Not now, and not on the game's schedule"
            + (f", which runs to {MONTH_NAMES[reaches.month - 1]} {reaches.year}." if reaches else "."))


def _bracket(source: str, sources: Sources) -> str:
    if source == LIST and sources.list_edited_at is not None:
        return f"the wiki's store list, last edited {date_words(sources.list_edited_at)}"
    return source or "no source"


# ------------------------------------------------- what he watches (section 5) --

#: How long before a watched thing arrives Appointments starts saying so: his
#: ruling of 20 September 16:09, "make it a month please".
REMIND_DAYS = 30
WATCHED_TITLE = "Watched"
WATCHED_SUB = "the things you starred, soonest first"
WATCHED_EMPTY = "Nothing watched yet. Press the ☆ on any row and it appears here."
SAYS_TITLE = "What Appointments will say"
SAYS_SUB = "on the Command Center, for the things you watch"
SAYS_NOTHING_WATCHED = "Appointments says nothing about the gem store until you watch something."
SAYS_NOTHING_DUE = ("Nothing you watch arrives within a month or is in the store now, so Appointments "
                    "says nothing about the gem store.")
NO_LONGER = "no longer in the game's store data"


def _rank(state: State) -> tuple:
    """Watched, soonest first: in the store by the day they leave, then coming back by
    date, then always in the store, then out of rotation."""
    far = _dt.datetime.max.replace(tzinfo=_dt.timezone.utc)
    if state.fold == FOLD_NOW:
        return (0, state.ends or far, state.name)
    if state.fold == FOLD_COMING:
        return (1, state.back_from or far, state.name)
    if state.fold == FOLD_ALWAYS:
        return (2, far, state.name)
    return (3, far, state.name)


def reminder(state: State, now: _dt.datetime) -> dict[str, Any] | None:
    """One line of Appointments for one watched thing, or None when it is not due:
    from a month before it arrives, and for as long as it is in the store with an
    end date or a sale end."""
    gems = state.price_now
    if state.in_store and state.until is None and state.rotation_running and state.rotation_to is not None:
        # On the rotation now: reminded like a thing in the store with an end,
        # but it does not leave (block 14, section 5c).
        cost = f" · {gems:,} gems" if gems else ""
        if state.on_sale and state.off:
            cost += f", {state.off}% off"
        left = days_until(state.rotation_to, now)
        rest = f"is on the rotation in the gem store{cost} · {left:,} day{'' if left == 1 else 's'} left"
        return {"key": state.key, "when": f"until {day_words(state.rotation_to, now)}", "rest": rest,
                "says": f"{state.name} {rest}", "at": state.rotation_to.isoformat()}
    if state.in_store and state.until is None and state.rotation_from is not None and not state.rotation_running:
        # On the rotation again on a day to come: reminded like an arrival.
        if state.rotation_from - now >= _dt.timedelta(days=REMIND_DAYS):
            return None
        rest = "is on the rotation again in the gem store"
        if gems:
            rest += f" · {gems:,} gems"
        if state.rotation_to is not None:
            rest += f" · until {day_words(state.rotation_to, now)}"
        return {"key": state.key, "when": day_words(state.rotation_from, now), "rest": rest,
                "says": f"{state.name} {rest}", "at": state.rotation_from.isoformat()}
    if state.fold == FOLD_COMING and state.back_from is not None:
        if state.back_from - now >= _dt.timedelta(days=REMIND_DAYS):
            return None
        rest = f"{'is back' if state.returning else 'arrives'} in the gem store"
        if gems:
            rest += f" · {gems:,} gems"
        if state.back_to is not None:
            rest += f" · until {day_words(state.back_to, now)}"
        return {"key": state.key, "when": day_words(state.back_from, now), "rest": rest,
                "says": f"{state.name} {rest}", "at": state.back_from.isoformat()}
    if state.in_store and state.until is not None:
        cost = f" · {gems:,} gems" if gems else ""
        if state.on_sale and state.off:
            cost += f", {state.off}% off"
        left = days_until(state.until, now)
        rest = f"is in the gem store{cost} · {left:,} day{'' if left == 1 else 's'} left"
        return {"key": state.key, "when": f"until {day_words(state.until, now)}", "rest": rest,
                "says": f"{state.name} {rest}", "at": state.until.isoformat()}
    if state.in_store and state.on_sale and state.sale_until is not None:
        # In the store for good, on sale until a day: the day is the sale's.
        cost = f" · {gems:,} gems" if gems else ""
        if state.off:
            cost += f", {state.off}% off"
        left = days_until(state.sale_until, now)
        rest = f"is on sale in the gem store{cost} · {left:,} day{'' if left == 1 else 's'} left"
        return {"key": state.key, "when": f"until {day_words(state.sale_until, now)}", "rest": rest,
                "says": f"{state.name} {rest}", "at": state.sale_until.isoformat()}
    return None


def watched(states: Mapping[str, State], stars: Iterable[Any], now: _dt.datetime) -> dict[str, Any]:
    """The ONE function behind the store's Watched box, the box beside it, and the
    Command Center's "Watched in the gem store:" - so the two can never disagree."""
    rows: list[tuple[tuple, dict[str, Any]]] = []
    lines: list[dict[str, Any]] = []
    stars = [star for star in stars if getattr(star, "on", False)]
    for star in stars:
        state = states.get(star.key)
        if state is None:
            # Never dropped silently: it stays, under the name it had.
            rows.append(((4, star.name), {"key": star.key, "name": star.name, "words": NO_LONGER,
                                          "rarity": "", "icon": "", "item_id": None, "gone": True}))
            continue
        words = state_words(state, now)
        if state.in_store and state.on_sale:
            words += " · on sale" + (f" {state.off}% off" if state.off else "")
        if state.price_now:
            words += f" · {state.price_now:,} gems"
        rows.append((_rank(state), {"key": state.key, "name": state.name, "words": words,
                                    "rarity": state.rarity, "icon": state.icon, "item_id": state.item_id,
                                    "gone": False}))
        line = reminder(state, now)
        if line is not None:
            line.update(name=state.name, rarity=state.rarity, icon=state.icon, item_id=state.item_id)
            lines.append(line)
    rows.sort(key=lambda pair: pair[0])
    # Soonest first; on the same day, what leaves before what arrives.
    lines.sort(key=lambda line: (line["at"], not str(line["when"]).startswith("until"), line["name"]))
    return {
        "watched": {"title": WATCHED_TITLE, "subline": WATCHED_SUB, "rows": [row for _, row in rows],
                    "empty": WATCHED_EMPTY},
        "says": {"title": SAYS_TITLE, "subline": SAYS_SUB, "lines": lines,
                 "empty": SAYS_NOTHING_DUE if stars else SAYS_NOTHING_WATCHED},
    }


# ------------------------------------------------------------ what changed (3i) --

NEW = "new"
BACK = "back"
PRICE_DOWN = "price down"
SALE = "sale"
GONE = "gone"
KINDS = (NEW, BACK, PRICE_DOWN, SALE, GONE)
#: Not a kind of its own: what "back" says when the kept copies cannot say how
#: long it was away.
BACK_UNKNOWN = "back_unknown"

WORDS: dict[str, str] = {
    NEW: "new",
    BACK: "back after {days} days away",
    BACK_UNKNOWN: "back, and the copies here do not say how long it was away",
    PRICE_DOWN: "price down, {before} to {after} gems",
    SALE: "on sale",
    GONE: "gone",
}


@dataclass(frozen=True)
class Change:
    """One thing that moved in the store, keyed by the thing (block 13, 3i)."""

    kind: str
    item: str
    section: str = ""
    gems: int | None = None
    was_gems: int | None = None
    days_away: int | None = None
    at: str = ""
    #: The thing's own key: the game's GUID, or "name:<name>" for a list-only thing.
    key: str = ""

    def words(self) -> str:
        if self.kind == BACK:
            if self.days_away is None:
                return WORDS[BACK_UNKNOWN]
            return WORDS[BACK].format(days=self.days_away)
        if self.kind == PRICE_DOWN:
            return WORDS[PRICE_DOWN].format(before=f"{self.was_gems:,}", after=f"{self.gems:,}")
        return WORDS.get(self.kind, self.kind)

    def to_dict(self) -> dict[str, Any]:
        out = {"kind": self.kind, "item": self.item, "section": self.section, "gems": self.gems,
               "was_gems": self.was_gems, "days_away": self.days_away, "at": self.at}
        if self.key:
            out["key"] = self.key
        return out

    @classmethod
    def read(cls, raw: Mapping[str, Any]) -> "Change":
        return cls(kind=str(raw.get("kind") or ""), item=str(raw.get("item") or ""),
                   section=str(raw.get("section") or ""),
                   gems=_whole(raw.get("gems")), was_gems=_whole(raw.get("was_gems")),
                   days_away=_whole(raw.get("days_away")), at=str(raw.get("at") or ""),
                   key=str(raw.get("key") or ""))


def snapshot(state: State) -> dict[str, Any]:
    """What "what changed" compares of one thing: in or out, the price, the sale, and
    whether it had been in the store and left before - which is "back" and not "new"."""
    return {"name": state.name, "in": state.in_store, "price": state.price_now if state.in_store else None,
            "sale": bool(state.in_store and state.on_sale), "off": state.off if state.in_store else None,
            "past": state.last_seen is not None or state.returning_by_price,
            "left": state.last_seen.isoformat() if state.last_seen else None}


def changes_between_states(before: Mapping[str, Mapping[str, Any]], after: Mapping[str, Mapping[str, Any]],
                           *, at: str) -> list[Change]:
    """What moved between two passes, thing by thing, in the five kinds."""
    out: list[Change] = []
    when = _utc(at)
    for key, now in sorted(after.items(), key=lambda kv: str(kv[1].get("name"))):
        was = before.get(key)
        name = str(now.get("name") or "")
        if now.get("in") and not (was or {}).get("in"):
            # Back when it had been in the store and left before; new when this is its first time.
            away = None
            left = _utc(now.get("left"))
            if left is not None and when is not None:
                away = max(0, (when - left).days)
            kind = BACK if now.get("past") else NEW
            out.append(Change(kind=kind, item=name, gems=now.get("price"), days_away=away, at=at, key=key))
            continue
        if was and was.get("in") and not now.get("in"):
            out.append(Change(kind=GONE, item=name, gems=was.get("price"), at=at, key=key))
            continue
        if was and was.get("in") and now.get("in"):
            if now.get("price") is not None and was.get("price") is not None and now["price"] < was["price"]:
                out.append(Change(kind=PRICE_DOWN, item=name, gems=now["price"], was_gems=was["price"], at=at, key=key))
            if now.get("sale") and not was.get("sale"):
                out.append(Change(kind=SALE, item=name, gems=now.get("price"), at=at, key=key))
    return out


def changes_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / DIRNAME / FILENAME


def states_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / DIRNAME / STATES_FILENAME


def write_changes(state_dir: str | Path, changes: Sequence[Change]) -> Path:
    """Append what moved.  Append-only: a record that is rewritten is not one."""
    path = changes_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        for change in changes:
            out.write(json.dumps(change.to_dict()) + "\n")
    return path


def note_what_changed(state_dir: str | Path, reference_dir: str | Path, now: _dt.datetime,
                      *, viewer: bool = False) -> list[Change]:
    """The refresh job's step after every pass: compare every thing's state with the
    states saved last time, append what moved, save the new states.  The first run
    saves the states and writes nothing.  Never on a viewer."""
    from gw2api.storage import write_json_atomically

    if viewer:
        return []
    sources = load(reference_dir, items=False)
    if not sources.catalogue:
        return []
    after = {state.key: snapshot(state) for state in everything(sources, now)}
    path = states_path(state_dir)
    before: dict[str, Any] | None = None
    rules = ""
    if path.is_file():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            before, rules = saved.get("things"), str(saved.get("rules") or "")
        except (OSError, ValueError, AttributeError):
            before = None
    changes: list[Change] = []
    # Other rules made the saved states: what differs is the rules, not the store
    # (block 14, section 5d), so nothing is written down this pass.
    if isinstance(before, Mapping) and rules == RULES_VERSION:
        changes = changes_between_states(before, after, at=now.isoformat())
        if changes:
            write_changes(state_dir, changes)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomically(path, {"what": "Every gem store thing's state at the refresh job's last pass, to "
                                         "compare the next pass with (block 13, section 3i).",
                                 "rules": RULES_VERSION, "at": now.isoformat(), "things": after})
    return changes


#: What the Command Center's strip counts of what moved: arrivals, returns, sales
#: and departures - of the things he watches (block 13, 5e; his "Agreed.").
HIS_KINDS = (NEW, BACK, SALE, GONE)


def watched_changes(changes: Iterable[Change], starred: Iterable[str]) -> list[Change]:
    """Of what moved, what he watches: one line per thing, the newest, in the
    kinds the strip counts.  The one function the strip and its tests ask."""
    keys = set(starred)
    seen: set[str] = set()
    out: list[Change] = []
    for change in changes:
        if change.key in keys and change.kind in HIS_KINDS and change.key not in seen:
            seen.add(change.key)
            out.append(change)
    return out


# --------------------------------------------------------- what changed, read --


def changes_for(settings: Any, *, since: str = "") -> list[Change]:
    """Everything written down, newest first - read where this PC keeps it (a viewer
    reads the copy the recording PC published)."""
    from .viewer import state_for_reading

    return read_changes_at(state_for_reading(settings, DIRNAME, FILENAME), since=since)


def read_changes(state_dir: str | Path, *, since: str = "") -> list[Change]:
    return read_changes_at(changes_path(state_dir), since=since)


def read_changes_at(path: Path, *, since: str = "") -> list[Change]:
    if not path.is_file():
        return []
    out: list[Change] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in reversed(lines):
        try:
            change = Change.read(json.loads(line))
        except ValueError:
            continue
        if since and change.at and change.at < since:
            continue
        out.append(change)
    return out


__all__ = ["Sources", "Thing", "State", "Period", "Change", "load", "things", "everything", "state_of",
           "kind_of", "state_words", "sale_words", "in_the_store_words", "habit_words", "day_words",
           "rotation_words", "RULES_VERSION", "one_per_thing", "tell_apart", "by_guid_of", "aliases_of",
           "chat_link_of", "APART",
           "date_words", "days_until", "snapshot", "changes_between_states", "note_what_changed",
           "changes_for", "read_changes", "read_changes_at", "changes_path", "states_path", "write_changes",
           "FOLDS", "FOLD_NOW", "FOLD_ALWAYS", "FOLD_COMING", "FOLD_OUT", "SCHEDULE", "PAGE", "LIST",
           "NEW", "BACK", "BACK_UNKNOWN", "PRICE_DOWN", "SALE", "GONE", "KINDS", "WORDS", "DIRNAME",
           "FILENAME", "STATES_FILENAME", "HISTORY", "STORE_PICTURE", "MONTH_NAMES",
           "yours_of", "watched", "reminder", "REMIND_DAYS", "NO_LONGER", "watched_changes", "HIS_KINDS",
           "next_turn"]
