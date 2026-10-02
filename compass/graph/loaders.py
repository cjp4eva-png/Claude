"""Loading the graph's inputs from what is already on disk.

Reference data (items, recipes, currencies, the commerce blacklist) comes
from the reference store; market data (best prices and order books) comes
from the recorder's latest snapshots.  Nothing here touches the network:
scope spec §5.1, everything local by default.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from gw2api.storage import replace_patiently

from ..archive import iter_snapshot, open_text
from ..manifest import Manifest, parse_time
from ..sources.arenanet import payload_of, read_rows
from .model import Beyond, Book, Item, Recipe, Tier

_ROW_ID = re.compile(r'^\{"id":\s*(\d+)\b')


class LookupError_(LookupError):
    """An item name that did not resolve, with what to do about it."""


#: The datasets whose versions the route search depends on (with the game build,
#: the add-on database and the Pact Supply Network's schedule).  gw2efficiency's
#: commerce blacklist is not among them since block 43 (section 5): retired, its copy
#: of 10 September is read as it is and never changes.
VERSIONED = ("api-items", "api-recipes", "api-currencies")


def manifest_versions(root: str | Path) -> dict[str, str]:
    """"build 207318 (loaded 2026-09-18)" for each dataset the route search rests on.

    Read from the manifest alone, so the refresh job can ask it every pass
    without building a graph (block 13, section 1c).
    """
    versions: dict[str, str] = {}
    manifest_path = Path(root) / "manifest.json"
    if manifest_path.is_file():
        try:
            manifest = Manifest.load(manifest_path)
            for name in VERSIONED:
                entry = manifest.get(name)
                if entry is not None:
                    versions[name] = f"{entry.upstream_version or '?'} (loaded {str(entry.fetched_at or '')[:10]})"
        except Exception:  # noqa: BLE001 - versions are a courtesy
            pass
    return versions


def newest_game_build(archive_dir: str | Path) -> int | None:
    """The game build the newest whole prices snapshot was taken under.

    The header alone, as ``MarketData.load`` reads it - without reading a row.
    """
    from ..archive import newest_whole

    latest, _ = newest_whole(Path(archive_dir) / "market" / "prices")
    if latest is None:
        return None
    header, _, _ = iter_snapshot(latest)
    return header.get("game_build")


@dataclass
class ReferenceData:
    items: dict[int, Item]
    recipes_by_output: dict[int, list[Recipe]]
    recipes_by_id: dict[int, Recipe]
    currencies: dict[int, str]
    blacklist: set[int]
    #: The wallet's own pictures, by currency id.  A currency has no rarity, so
    #: it is drawn with no border - as the Drops tab has always drawn it (block
    #: 11, section 11).
    currency_icons: dict[int, str] = field(default_factory=dict)
    #: /v2/dailycrafting ids ("charged_quartz_crystal"): items limited to one craft per day.
    daily_slugs: set[str] = field(default_factory=set)
    #: (lower-cased name, mastery id, level index, label) for every track and level name.
    mastery_names: list[tuple[str, int, int, str]] = field(default_factory=list)
    versions: dict[str, str] = field(default_factory=dict)
    recipes_by_ingredient: dict[int, list[Recipe]] = field(default_factory=dict)
    #: What each thing's own description says is done with it, where it says so: "opened" (a chest the
    #: game files as a Gizmo or a Consumable: "Double-click to open.") or "salvaged" (a Trophy described
    #: "Salvage Item") - ``drops.way_of``, read in the same pass as the items (block 36, section 1).  Only
    #: the things whose words say one of the two are held: 1,436 of 74,284 on 30 September (1,342
    #: Containers, 14 Gizmos, 1 Consumable, 79 Trophies); the load took no longer, and 0.1 MB more.
    ways: dict[int, str] = field(default_factory=dict)
    _by_name: dict[str, list[int]] = field(default_factory=dict)

    def find_mastery(self, requirement: str) -> tuple[int, int, str] | None:
        """The mastery a vendor requirement names, as ``(mastery id, level index, label)``.

        A level name ("Wayfinder Mastery") pins the level; a track name alone
        ("Fishing Mastery track") means any level, and a trailing roman numeral
        ("Inner Nayos Mastery III") picks that level of the track.
        """
        text = (requirement or "").lower().strip()
        if not text:
            return None
        # A name inside a longer sentence is only a mastery when the sentence
        # says so.  "Illuminating Inner Nayos" is a COLLECTION, and the plan
        # called it "the Inner Nayos mastery track (you have it)" because the
        # track's name sits inside the collection's; the conclusion was right by
        # luck and the words were wrong (block 11, section 3, rule d).  Measured
        # on his own data: 46 of the addon's 1,200 distinct vendor requirements
        # match a mastery name, and six of them like that - two achievements of
        # Heitor's Territory, a fishing heart, a relic vendor's sentence, an
        # account swim-speed boost, and this collection.
        says_mastery = ("mastery" in text or "track" in text
                        or re.search(r"\b(I{1,3}|IV|V|VI{0,3}|IX|X)\b", requirement or "") is not None)
        best: tuple[int, int, str] | None = None
        best_len = 0
        for name, mastery_id, index, label in self.mastery_names:
            if name not in text or len(name) <= best_len:
                continue
            if name != text and not says_mastery:
                continue
            best, best_len = (mastery_id, index, label), len(name)
        if best is None:
            return None
        mastery_id, index, label = best
        if index < 0:                                   # matched a track name: look for a numeral
            match = re.search(r"\b(I{1,3}|IV|V|VI{0,3}|IX|X)\b", requirement or "")
            numerals = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}
            level = numerals.get(match.group(1), 1) if match else 1
            return mastery_id, level - 1, f"{label} {match.group(1)}" if match else label
        return best

    def daily_gated(self, item: Item) -> bool:
        """Matched through the fixed id table, not by name (the API's ids are not derivable)."""
        from ..account import DAILY_ITEM_SLUGS
        slug = DAILY_ITEM_SLUGS.get(item.id)
        return slug is not None and (not self.daily_slugs or slug in self.daily_slugs)

    def daily_unmapped(self) -> list[str]:
        """API daily ids the fixed table does not know - surface, never guess."""
        from ..account import DAILY_CRAFT_ITEMS
        return sorted(s for s in self.daily_slugs if s not in DAILY_CRAFT_ITEMS)

    @classmethod
    def load(cls, reference_dir: str | Path) -> "ReferenceData":
        root = Path(reference_dir)
        items_file = root / "api-items" / "items.jsonl"
        if not items_file.is_file():
            raise FileNotFoundError(
                f"item data is not loaded ({items_file} is missing) - run 'python -m compass refresh api-items'"
            )
        from ..drops import way_of

        items: dict[int, Item] = {}
        ways: dict[int, str] = {}
        for row in read_rows(items_file):
            try:
                item = Item.from_payload(row)
            except (KeyError, TypeError, ValueError):
                continue
            items[item.id] = item
            way = way_of(row.get("description"))
            if way:
                ways[item.id] = way

        recipes_by_output: dict[int, list[Recipe]] = {}
        recipes_by_ingredient: dict[int, list[Recipe]] = {}
        recipes_by_id: dict[int, Recipe] = {}
        recipes_file = root / "api-recipes" / "recipes.jsonl"
        if recipes_file.is_file():
            for row in read_rows(recipes_file):
                try:
                    recipe = Recipe.from_payload(row)
                except (KeyError, TypeError, ValueError):
                    continue
                recipes_by_id[recipe.id] = recipe
                recipes_by_output.setdefault(recipe.output_item_id, []).append(recipe)
                for ingredient in recipe.ingredients:
                    if ingredient.kind == "Item":
                        recipes_by_ingredient.setdefault(ingredient.id, []).append(recipe)

        currencies: dict[int, str] = {}
        currency_icons: dict[int, str] = {}
        currencies_file = root / "api-currencies" / "currencies.jsonl"
        if currencies_file.is_file():
            for row in read_rows(currencies_file):
                if row.get("id") is not None:
                    currencies[int(row["id"])] = str(row.get("name") or row["id"])
                    if row.get("icon"):
                        currency_icons[int(row["id"])] = str(row["icon"])

        daily_slugs: set[str] = set()
        daily_file = root / "api-dailycrafting" / "dailycrafting.jsonl"
        if daily_file.is_file():
            daily_slugs = {str(row["id"]) for row in read_rows(daily_file) if row.get("id")}

        mastery_names: list[tuple[str, int, int, str]] = []
        masteries_file = root / "api-masteries" / "masteries.jsonl"
        if masteries_file.is_file():
            for row in read_rows(masteries_file):
                try:
                    mastery_id = int(row["id"])
                except (KeyError, TypeError, ValueError):
                    continue
                track = str(row.get("name") or "")
                if track:
                    mastery_names.append((track.lower(), mastery_id, -1, f"{track} mastery track"))
                for index, level in enumerate(row.get("levels") or ()):
                    name = str(level.get("name") or "") if isinstance(level, Mapping) else ""
                    if name:
                        mastery_names.append((name.lower(), mastery_id, index, f"{name} ({track} track, level {index + 1})"))

        # gw2efficiency's commerce blacklist, as kept on 10 September: its source is retired (block 43, section 5 -
        # the package and its repository are gone), so this copy is read as it is.  The game's own flags bind 423 of
        # its 469 items already (Item.bound); the 46 others are on the trading post's price list, and only the
        # list says they cannot really be listed.
        blacklist: set[int] = set()
        blacklist_file = root / "gw2efficiency-blacklist" / "commerce-blacklist.json"
        if blacklist_file.is_file():
            try:
                document = json.loads(blacklist_file.read_text(encoding="utf-8"))
                blacklist = {int(i["id"]) for i in document.get("items", []) if "id" in i}
            except (OSError, ValueError, TypeError):
                blacklist = set()

        versions = manifest_versions(root)

        data = cls(items=items, recipes_by_output=recipes_by_output, recipes_by_id=recipes_by_id,
                   recipes_by_ingredient=recipes_by_ingredient,
                   currencies=currencies, currency_icons=currency_icons,
                   blacklist=blacklist, daily_slugs=daily_slugs,
                   mastery_names=mastery_names, versions=versions, ways=ways)
        for item in items.values():
            data._by_name.setdefault(item.name.lower(), []).append(item.id)
        return data

    def find_preferring(self, text: str, *, tradable: set[int] | None = None) -> tuple[Item, str | None]:
        """Like :meth:`find`, but breaks a name tie in favour of the item that has a recipe
        or a trading-post listing, then the crafting material.  Returns the choice and a
        note naming it and the items passed over; refuses only when no tiebreak applies."""
        text = text.strip()
        if text.isdigit():
            return self.find(text), None
        ids = self._by_name.get(text.lower(), [])
        if len(ids) <= 1:
            return self.find(text), None
        candidates = [self.items[i] for i in ids]
        for label, keep in (
            ("has a recipe or is on the trading post",
             lambda it: it.id in self.recipes_by_output or (tradable is not None and it.id in tradable)),
            ("is the crafting material", lambda it: it.type == "CraftingMaterial"),
        ):
            kept = [it for it in candidates if keep(it)]
            if len(kept) == 1:
                chosen = kept[0]
                others = "; ".join(f"{it.rarity} {it.type} id {it.id}" for it in candidates if it is not chosen)
                return chosen, (f"'{text}' matches {len(candidates)} items; using the one that {label}: "
                                f"{chosen.name} (id {chosen.id}, {chosen.rarity} {chosen.type}). Also: {others}. "
                                f"Give the id to pick another.")
            if len(kept) > 1:
                candidates = kept
        return self.find(text), None     # still ambiguous: find() raises with the candidates

    def find(self, text: str) -> Item:
        """An id, or an exact name (case-insensitive).  Ambiguity is an error that lists the candidates."""
        text = text.strip()
        if text.isdigit():
            item = self.items.get(int(text))
            if item is None:
                raise LookupError_(f"there is no item with id {text}")
            return item
        ids = self._by_name.get(text.lower(), [])
        if not ids:
            close = [i for name, ids_ in self._by_name.items() if text.lower() in name for i in ids_][:8]
            hint = ""
            if close:
                hint = " Did you mean: " + "; ".join(f"{self.items[i].name} (id {i})" for i in close) + "?"
            raise LookupError_(f"no item is called '{text}'. Names must match exactly.{hint}")
        if len(ids) > 1:
            listing = "; ".join(f"{self.items[i].name} (id {i}, {self.items[i].rarity} {self.items[i].type})" for i in ids[:8])
            raise LookupError_(f"'{text}' matches {len(ids)} items: {listing}. Use the id instead.")
        return self.items[ids[0]]


@dataclass
class Price:
    item_id: int
    buy_price: int | None
    buy_quantity: int
    sell_price: int | None
    sell_quantity: int
    observed_at: str


def items_names_and_rarities(reference_dir: str | Path) -> dict[int, tuple[str, str]]:
    """Every item's name and rarity, and nothing else.

    For whoever needs to say an item's name without carrying the whole item
    data: the recorder, which watches for a legendary arriving, has no graph and
    no business building one.  Measured on the real file - 74,075 items, 65 MB -
    at 0.6 s and 2.5 MB held.
    """
    path = Path(reference_dir) / "api-items" / "items.jsonl"
    if not path.is_file():
        return {}
    found: dict[int, tuple[str, str]] = {}
    for row in read_rows(path):
        try:
            found[int(row["id"])] = (str(row.get("name") or ""), str(row.get("rarity") or ""))
        except (KeyError, TypeError, ValueError):
            continue
    return found


def _latest_complete(kind_dir: Path) -> Path | None:
    """The newest snapshot of one kind that ends with its trailer.

    A snapshot without one is half a market, and was read as the whole of it.
    """
    from ..archive import newest_whole

    return newest_whole(kind_dir)[0]


@dataclass(frozen=True)
class ExchangeRung:
    quantity_in: int
    coins_per_gem: int
    quantity_out: int


@dataclass
class Exchange:
    """The gem exchange as last recorded: a ladder in each direction, because the
    rate depends on the amount.  Amounts between rungs use the rung below."""

    coins_to_gems: tuple[ExchangeRung, ...]
    gems_to_coins: tuple[ExchangeRung, ...]
    observed_at: str

    @staticmethod
    def _rung(ladder: tuple[ExchangeRung, ...], amount: int) -> ExchangeRung | None:
        if not ladder:
            return None
        below = [r for r in ladder if r.quantity_in <= amount]
        return max(below, key=lambda r: r.quantity_in) if below else min(ladder, key=lambda r: r.quantity_in)

    def coins_for_gems(self, gems: int) -> int | None:
        """Gold received for selling ``gems``."""
        rung = self._rung(self.gems_to_coins, gems)
        return None if rung is None else int(gems * rung.coins_per_gem)

    def coins_to_buy_gems(self, gems: int) -> int | None:
        """Gold it takes to buy ``gems`` (the rung whose purchase covers them)."""
        if not self.coins_to_gems:
            return None
        covering = [r for r in self.coins_to_gems if r.quantity_out >= gems]
        rung = min(covering, key=lambda r: r.quantity_in) if covering else max(self.coins_to_gems, key=lambda r: r.quantity_in)
        return int(gems * rung.coins_per_gem)

    def buy_rate(self, gems: int) -> int | None:
        coins = self.coins_to_buy_gems(gems)
        return None if coins is None or not gems else coins // gems

    def sell_rate(self, gems: int) -> int | None:
        rung = self._rung(self.gems_to_coins, gems)
        return None if rung is None else rung.coins_per_gem


class _Prices(dict):
    """The prices of one sweep, by item id - a dict that can say, per thread, which
    prices a walk read (``prices_read``): the item ids a currency's value route
    spends and the ones a plan build spends are kept beside what they came to, so a
    new sweep is judged by whether THOSE prices moved (block 26, section 4)."""

    def get(self, key, default=None):  # noqa: ANN001, ANN201
        seen = getattr(_READING, "seen", None)
        if seen is not None:
            seen.add(key)
        return super().get(key, default)

    def __getitem__(self, key):  # noqa: ANN001, ANN204
        seen = getattr(_READING, "seen", None)
        if seen is not None:
            seen.add(key)
        return super().__getitem__(key)


_READING = threading.local()


@contextmanager
def prices_read() -> Iterator[set]:
    """The item ids whose prices this thread reads inside the block, as a set."""
    was = getattr(_READING, "seen", None)
    seen: set = set()
    _READING.seen = seen
    try:
        yield seen
    finally:
        if was is not None:
            was |= seen
        _READING.seen = was


@contextmanager
def books_read() -> Iterator[dict]:
    """The order-book sweeps this thread walks inside the block, as {kind: its time}
    (block 31, section 5): a currency's value walks the books of what it buys, so a
    newer book sweep can move it as surely as a newer price."""
    was = getattr(_READING, "books", None)
    seen: dict = {}
    _READING.books = seen
    try:
        yield seen
    finally:
        if was is not None:
            for kind, stamp in seen.items():
                was[kind] = min(was.get(kind) or stamp, stamp)
        _READING.books = was


@contextmanager
def book_marks_read() -> Iterator[dict]:
    """The order books this thread reads inside the block, each as a mark of its content, by item id
    (block 34, section 10e; the check of 687be43, Finding 11): a newer sweep moves a currency's value only
    when a book its walk read has changed, never by its time alone."""
    was = getattr(_READING, "marks", None)
    seen: dict = {}
    _READING.marks = seen
    try:
        yield seen
    finally:
        if was is not None:
            for item, mark in seen.items():
                was.setdefault(item, mark)
        _READING.marks = was


def book_mark(book: Any) -> str:
    """One book's content as a short name: its levels on both sides and what lies past them."""
    import hashlib

    if book is None:
        return "-"
    said = repr((tuple((t.unit_price, t.quantity) for t in getattr(book, "buys", ()) or ()),
                 tuple((t.unit_price, t.quantity) for t in getattr(book, "sells", ()) or ()),
                 repr(getattr(book, "buys_beyond", None)), repr(getattr(book, "sells_beyond", None))))
    return hashlib.sha1(said.encode("utf-8")).hexdigest()[:16]


def noted(ids: Iterable[Any] = (), books: Mapping[str, str] | None = None,
          marks: Mapping[str, str] | None = None) -> None:
    """What a kept answer read when it was worked out, counted again for whoever is
    tracking now: a value served from the graph's memo reads no price, and the walk
    that asked for it would otherwise say it spent none (block 31, section 5)."""
    seen = getattr(_READING, "seen", None)
    if seen is not None:
        seen.update(ids)
    kept = getattr(_READING, "books", None)
    if kept is not None and books:
        for kind, stamp in books.items():
            kept[kind] = min(kept.get(kind) or stamp, stamp)
    kept_marks = getattr(_READING, "marks", None)
    if kept_marks is not None and marks:
        for item, mark in marks.items():
            kept_marks.setdefault(item, mark)


def _book_read(kind: str, stamp: str | None, item_id: Any = None, book: Any = None) -> None:
    kept = getattr(_READING, "books", None)
    if kept is not None and stamp:
        kept[kind] = min(kept.get(kind) or stamp, stamp)
    marks = getattr(_READING, "marks", None)
    if marks is not None and item_id is not None:
        marks.setdefault(str(int(item_id)), book_mark(book))


def spent_prices(prices: Mapping[int, Any], ids: Iterable[Any]) -> dict[int, list[Any]]:
    """What each of these prices is now, in the few numbers that say whether it moved."""
    out: dict[int, list[Any]] = {}
    for raw in ids:
        try:
            item_id = int(raw)
        except (TypeError, ValueError):
            continue
        price = dict.get(prices, item_id) if isinstance(prices, dict) else prices.get(item_id)
        out[item_id] = [getattr(price, "buy_price", None), getattr(price, "sell_price", None)] if price else [None, None]
    return out


def prices_moved(kept: Mapping[Any, Any] | None, prices: Mapping[int, Any]) -> bool:
    """Whether any price a walk spent differs now from what it was then.  Never kept
    (None: a figure from before this was recorded) counts as moved: it is worked out
    once; kept empty, the walk spent no price, and no sweep moves it."""
    if kept is None:
        return True
    now = spent_prices(prices, kept.keys())
    return any(list(now.get(int(k)) or [None, None]) != list(v or [None, None]) for k, v in kept.items())


@dataclass
class MarketData:
    """The recorder's latest view of the market, loaded lazily where it is big."""

    archive_dir: Path
    exchange: Exchange | None = None
    prices: dict[int, Price] = field(default_factory=_Prices)
    price_missing: set[int] = field(default_factory=set)
    tradable: set[int] = field(default_factory=set)
    prices_at: str | None = None
    prices_file: Path | None = None
    #: "the 13:01 snapshot is incomplete; using 12:56" when a newer one was cut.
    incomplete: str = ""
    game_build: int | None = None
    _books: dict[int, Book] = field(default_factory=dict)
    _book_missing: set[int] = field(default_factory=set)
    _book_loaded_for: set[int] = field(default_factory=set)
    listings_at: str | None = None
    watch_at: str | None = None
    #: Where an index of the latest listings snapshots may be kept (a derived cache
    #: under state/), so a second lookup does not re-read the whole file.  None: scan only.
    index_dir: Path | None = None
    #: On a viewer: DEDICATED-PC's published index, taken when it is for the newest book.
    published_index_dir: Path | None = None
    _scanned: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Whatever it was made with, the prices can say which of them a walk read.
        if not isinstance(self.prices, _Prices):
            self.prices = _Prices(self.prices or {})

    @classmethod
    def load(cls, archive_dir: str | Path, index_dir: str | Path | None = None, *,
             published_index_dir: str | Path | None = None) -> "MarketData":
        root = Path(archive_dir) / "market"
        data = cls(archive_dir=root, index_dir=Path(index_dir) if index_dir else None,
                   published_index_dir=Path(published_index_dir) if published_index_dir else None)
        from ..archive import incomplete_words, newest_whole

        latest, skipped = newest_whole(root / "prices")
        #: "the 13:01 snapshot is incomplete; using 12:56", or "".
        data.incomplete = incomplete_words(skipped, latest)
        if latest is None:
            return data
        header, rows, trailer = iter_snapshot(latest)
        for row in rows:
            try:
                item_id = int(row["id"])
            except (KeyError, TypeError, ValueError):
                continue
            buys, sells = row.get("buys") or {}, row.get("sells") or {}
            data.prices[item_id] = Price(
                item_id=item_id,
                buy_price=int(buys["unit_price"]) if buys.get("quantity") else None,
                buy_quantity=int(buys.get("quantity") or 0),
                sell_price=int(sells["unit_price"]) if sells.get("quantity") else None,
                sell_quantity=int(sells.get("quantity") or 0),
                observed_at=str(row.get("observed_at") or ""),
            )
        data.price_missing = {int(i) for i in trailer.get("missing_ids", []) if str(i).isdigit()}
        data.tradable = set(data.prices) | data.price_missing
        data.prices_at = header.get("started_at")
        data.game_build = header.get("game_build")
        data.prices_file = latest
        data.exchange = _load_exchange(root / "exchange")
        return data

    @property
    def has_prices(self) -> bool:
        return bool(self.prices) or bool(self.price_missing)

    def ensure_books(self, ids: Iterable[int]) -> None:
        """Load order books for ``ids`` from the latest full and watch-lane sweeps.

        The watch lane is fresher; where an item is in both, the newer
        observation wins.  Scanning is a line filter, so asking for a hundred
        items costs one pass over the file, not a hundred.
        """
        wanted = {int(i) for i in ids} - self._book_loaded_for
        if not wanted:
            return
        for kind in ("listings", "listings-watch"):
            latest = self._newest(kind)
            if latest is None:
                continue
            # The first request scans the file once (the normal case: everything a question
            # can touch is asked for together).  A second request for the same file means the
            # walk found something the preload could not foresee; from then on an index of
            # the file answers each lookup by itself.
            # The index is made - or DEDICATED-PC's taken - on the first lookup that
            # needs this snapshot, and kept (step 6, block 7, section 2).  It used to
            # be made the moment a sweep landed, which put 5.3 s on DEDICATED-PC's
            # reload and 6.2 s on a viewer's for a book nobody had asked about yet;
            # and before that, the first lookup scanned the whole 20 MB file and only
            # the second one indexed it, so the work was done twice.
            index = None
            if self.index_dir is not None:
                index = SnapshotIndex.ensure(latest, self.index_dir / kind,
                                             published=(self.published_index_dir / kind
                                                        if self.published_index_dir else None))
            self._scanned[str(latest)] = self._scanned.get(str(latest), 0) + 1
            if index is not None:
                header, rows, trailer = index.header, index.rows(wanted), {"missing_ids": index.missing_ids}
            else:
                header, rows, trailer = iter_snapshot(latest)
            stamp = header.get("started_at")
            if kind == "listings":
                self.listings_at = stamp
            else:
                self.watch_at = stamp
            for row in rows:
                try:
                    item_id = int(row["id"])
                except (KeyError, TypeError, ValueError):
                    continue
                if item_id not in wanted:
                    continue
                book = Book(
                    item_id=item_id,
                    buys=tuple(sorted((Tier(int(t["unit_price"]), int(t["quantity"])) for t in row.get("buys") or ()),
                                      key=lambda t: -t.unit_price)),
                    sells=tuple(sorted((Tier(int(t["unit_price"]), int(t["quantity"])) for t in row.get("sells") or ()),
                                       key=lambda t: t.unit_price)),
                    observed_at=str(row.get("observed_at") or ""),
                    snapshot=kind,
                    # What lies past the recorded top of each side (block 18).
                    buys_beyond=Beyond.read(row.get("buys_beyond")),
                    sells_beyond=Beyond.read(row.get("sells_beyond")),
                )
                current = self._books.get(item_id)
                if current is None or (parse_time(book.observed_at) or _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)) \
                        >= (parse_time(current.observed_at) or _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)):
                    self._books[item_id] = book
                    self._book_missing.discard(item_id)
            for raw in trailer.get("missing_ids", []):
                if str(raw).isdigit() and int(raw) in wanted and int(raw) not in self._books:
                    self._book_missing.add(int(raw))
        self._book_loaded_for |= wanted

    def _newest(self, kind: str) -> Path | None:
        """The newest whole snapshot of a kind.  On a viewer, looked up once a minute: the
        folder is on the NAS, and a plan walk asks for books thousands of times."""
        if self.published_index_dir is None:
            return _latest_complete(self.archive_dir / kind)
        import time as _time

        cache = self.__dict__.setdefault("_newest_cache", {})
        held = cache.get(kind)
        if held is not None and _time.monotonic() - held[0] < 60.0:
            return held[1]
        latest = _latest_complete(self.archive_dir / kind)
        cache[kind] = (_time.monotonic(), latest)
        return latest

    def book(self, item_id: int) -> Book | None:
        self.ensure_books([item_id])
        found = self._books.get(int(item_id))
        if found is not None:
            _book_read(found.snapshot, self.listings_at if found.snapshot == "listings" else self.watch_at,
                       item_id, found)
        return found

    def peek_books(self, ids: Iterable[int]) -> dict[int, Book | None]:
        """These books as the newest sweeps hold them, noted nowhere: what a currency's staleness is asked
        against (block 34, section 10e)."""
        wanted = [int(i) for i in ids]
        self.ensure_books(wanted)
        return {item: self._books.get(item) for item in wanted}

    def depth_at(self, kind: str) -> str | None:
        """When the newest whole sweep of that kind of book was taken ("listings", the whole
        market's; "listings-watch", the watch list's), from its header alone."""
        attr = "listings_at" if kind == "listings" else "watch_at"
        if getattr(self, attr) is None:
            self._depth_stamps()
        return getattr(self, attr)

    def book_missing(self, item_id: int) -> bool:
        """True when the last sweep asked for this item's depth and did not get it."""
        return int(item_id) in self._book_missing

    def _depth_stamps(self) -> None:
        """The depth snapshots' times, from their headers alone (no book need have been read)."""
        for kind, attr in (("listings", "listings_at"), ("listings-watch", "watch_at")):
            if getattr(self, attr) is None:
                latest = _latest_complete(self.archive_dir / kind)
                if latest is not None:
                    header, rows, trailer = iter_snapshot(latest)
                    setattr(self, attr, header.get("started_at"))
                    rows.close()

    def ages(self, now: _dt.datetime) -> dict[str, float | None]:
        def age(stamp: str | None) -> float | None:
            parsed = parse_time(stamp)
            return (now - parsed).total_seconds() / 60.0 if parsed else None
        self._depth_stamps()
        return {"prices_minutes": age(self.prices_at), "listings_minutes": age(self.listings_at),
                "watch_minutes": age(self.watch_at),
                "exchange_minutes": age(self.exchange.observed_at) if self.exchange else None}


#: One builder of an index at a time in this program (block 40, section 1i; the block-35 check's Finding 16): two
#: parts of one window built the same index at the same moment, every builder wrote the same half-written path, and
#: a save gave up after ten tries ("[WinError 32] ... being used by another process").  A second asker for the same
#: index waits for the first and reads what it built.
_BUILDING: dict[str, threading.Lock] = {}
_BUILDING_LOCK = threading.Lock()
#: A half-written index file is a running builder's only while it is written: a build is one pass over one
#: snapshot (seconds, for the 161 MB copy), so one untouched for an hour is a leftover no builder owns - a build
#: that ended on its way, or a window closed under it - and the clean-up takes it.
LEFTOVER_SECONDS = 3600.0


def _builder_lock(path: Path) -> threading.Lock:
    key = str(path).replace("\\", "/").lower()
    with _BUILDING_LOCK:
        found = _BUILDING.get(key)
        if found is None:
            found = _BUILDING[key] = threading.Lock()
        return found


class SnapshotIndex:
    """An uncompressed copy of one listings snapshot beside a table of where each item's
    row starts, kept under ``state/`` (a derived cache: rebuilt from the archive at
    will, never the other way round).  Older copies for the same kind are removed
    when a newer snapshot is indexed, and half-written ones no builder owns any more."""

    #: How many indexes this program has built (the block-40 check counts them).
    builds = 0

    def __init__(self, rows_path: Path, table_path: Path) -> None:
        self.rows_path = rows_path
        self.table_path = table_path
        table = json.loads(table_path.read_text(encoding="utf-8"))
        self.header: dict[str, Any] = table.get("header") or {}
        self.missing_ids: list[str] = [str(i) for i in table.get("missing_ids") or []]
        self.offsets: dict[int, tuple[int, int]] = {int(k): (int(v[0]), int(v[1])) for k, v in (table.get("offsets") or {}).items()}

    @classmethod
    def ensure(cls, snapshot: Path, index_dir: Path, *, published: Path | None = None) -> "SnapshotIndex | None":
        stem = snapshot.name.split(".jsonl")[0]
        rows_path = index_dir / f"{stem}.rows.jsonl"
        table_path = index_dir / f"{stem}.index.json"
        if published is not None:
            # A viewer reads DEDICATED-PC's index for the same snapshot where it is
            # published, and builds its own under its own state only where it is not.
            try:
                theirs_rows, theirs_table = published / rows_path.name, published / table_path.name
                if theirs_rows.is_file() and theirs_table.is_file():
                    return cls(theirs_rows, theirs_table)
            except (OSError, ValueError):
                pass
        try:
            if rows_path.is_file() and table_path.is_file():
                return cls(rows_path, table_path)
            with _builder_lock(rows_path):
                if rows_path.is_file() and table_path.is_file():
                    return cls(rows_path, table_path)        # built by the asker this one waited for
                return cls._build(snapshot, index_dir, rows_path, table_path)
        except (OSError, ValueError):
            return None                         # a cache that cannot be built is simply not used

    @classmethod
    def _build(cls, snapshot: Path, index_dir: Path, rows_path: Path, table_path: Path) -> "SnapshotIndex":
        """The index made, under its builder's lock; each half-written file named for its own builder (this
        program and thread), so no two builders - of two programs either - ever write one file."""
        import os

        index_dir.mkdir(parents=True, exist_ok=True)
        header, rows, trailer = iter_snapshot(snapshot)
        offsets: dict[str, list[int]] = {}
        mine = f"{os.getpid()}-{threading.get_ident()}"
        tmp_rows = rows_path.with_name(f"{rows_path.name}.{mine}.tmp")
        with tmp_rows.open("wb") as out:
            position = 0
            for row in rows:
                line = (json.dumps(row, separators=(",", ":")) + "\n").encode("utf-8")
                try:
                    offsets[str(int(row["id"]))] = [position, len(line)]
                except (KeyError, TypeError, ValueError):
                    pass
                out.write(line)
                position += len(line)
        tmp_table = table_path.with_name(f"{table_path.name}.{mine}.tmp")
        tmp_table.write_text(json.dumps({"snapshot": snapshot.name, "header": header,
                                         "missing_ids": trailer.get("missing_ids", []), "offsets": offsets}), encoding="utf-8")
        replace_patiently(tmp_rows, rows_path)
        replace_patiently(tmp_table, table_path)
        cls.builds += 1
        cls.clear_leftovers(index_dir, keep=(rows_path, table_path))
        return cls(rows_path, table_path)

    @staticmethod
    def clear_leftovers(index_dir: Path, *, keep: Iterable[Path] = (), now: float | None = None) -> list[str]:
        """Older index files removed (a newer snapshot is indexed), and half-written ones no running builder owns:
        untouched for LEFTOVER_SECONDS (block 40, section 1i: a 161 MB ".rows.tmp" stayed in a scratch state, the
        clean-up passing every ".tmp" by).  A fresh one may be a builder's at work and stays.  The names removed."""
        import time

        now = time.time() if now is None else now
        kept = {Path(p) for p in keep}
        removed: list[str] = []
        for old in index_dir.iterdir():
            try:
                if not old.is_file() or old in kept:
                    continue
                if old.suffix == ".tmp" and now - old.stat().st_mtime < LEFTOVER_SECONDS:
                    continue
                old.unlink(missing_ok=True)
                removed.append(old.name)
            except OSError:
                continue                        # held by a builder elsewhere: its own clean-up takes it later
        return removed

    def rows(self, ids: Iterable[int]) -> Iterable[dict[str, Any]]:
        with self.rows_path.open("rb") as handle:
            for item_id in ids:
                place = self.offsets.get(int(item_id))
                if place is None:
                    continue
                handle.seek(place[0])
                try:
                    yield json.loads(handle.read(place[1]).decode("utf-8"))
                except ValueError:
                    continue


def _load_exchange(kind_dir: Path) -> Exchange | None:
    latest = _latest_complete(kind_dir)
    if latest is None:
        return None
    header, rows, _ = iter_snapshot(latest)
    buy: list[ExchangeRung] = []
    sell: list[ExchangeRung] = []
    for row in rows:
        try:
            rung = ExchangeRung(int(row["quantity_in"]), int(row["coins_per_gem"]), int(row["quantity_out"]))
        except (KeyError, TypeError, ValueError):
            continue
        (buy if row.get("direction") == "coins_to_gems" else sell).append(rung)
    if not buy and not sell:
        return None
    return Exchange(tuple(buy), tuple(sell), str(header.get("started_at") or ""))


__all__ = ["ReferenceData", "MarketData", "Price", "Exchange", "ExchangeRung", "SnapshotIndex",
           "LookupError_", "items_names_and_rarities"]
