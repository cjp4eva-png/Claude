"""What containers give when opened: the ``open`` edge's data (document 01 §4).

Two sources, kept apart by confidence:

* **The wiki's drop-rate research** (``wiki-drop-rates`` in the reference
  store, 1,150-odd pages) - **estimated**.  Two page formats occur:

  - research tables (``{{SDRH}}`` header + ``{{SDRL}}`` lines, see
    :mod:`.research`): each field is how many of an outcome the contributor
    received across ``Total`` openings, so ``count / openings`` is the
    expected number per opening;
  - individual-contents tables (``{{Individual contents header}}`` + a wiki
    table): one row per opening, each cell one thing received (``3 {{item
    icon|Silk Scrap}}``, ``{{token|Empyreal Fragment|10}}``, ``{{coin|1250}}``,
    ``mw80 {{item icon|Iron Rifle}}`` for a random masterwork level-80 piece
    of gear).  Summing the rows and dividing by their number gives the same
    expectation.  Contents scale with the opener's level on many maps; where
    a page records level-80 openings separately only those are used, and
    the distribution says so.

* **ArenaNet's Disclosure of Odds** for the Black Lion Chest - **confirmed**.
  The pool structure lives in ``compass/curated/black_lion_chest.json``
  (derived in document 02); at load every line's percentage text is checked
  against the odds page on record, and if any line no longer appears the
  curated table is refused and the wiki estimate is used instead, with a
  note.  The rotating item and the exclusive skins are not on record, so
  they stay *unknown* - listed in kind, never guessed.

A page maps to its container through the item id the wiki writes in the
table header (``item #65262``), else through the page title against the
item names, with the rarity in the title or section (``(exotic)``) picking
between same-named variants; a page for a world chest that is not an item
maps to nothing.  Everything unresolved stays visible as "in kind": the
name the page used, with a reason.
"""

from __future__ import annotations

from ..everywhere import NO_AMOUNTS  # the words live in the one lookup (block 14, 4d)

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from ..sources.arenanet import read_rows
from .research import CURATED_DIR, iter_templates, parse_research_tables, split_args, strip_markup

#: Aliases the wiki's ``{{token}}`` template uses for things that are not item names.
TOKEN_ALIASES: dict[str, tuple[str, str]] = {
    "tc": ("currency", "Transmutation Charge"),
    "ss": ("currency", "Spirit Shard"),
    "ap": ("unknown", "achievement points"),
    "bloodstone dust": ("item", "Pile of Bloodstone Dust"),
    "empyreal fragments": ("item", "Empyreal Fragment"),
    "aurillium": ("currency", "Aurillium"),
}
RARITY_CODES = {"b": "basic", "f": "fine", "mw": "masterwork", "m": "masterwork", "r": "rare", "e": "exotic", "a": "ascended"}
UNLOCK_NOTE = "valued at the skins step"
GEAR_NOTE = "random gear - no salvage research on record, not priced"
ARCHIVE_TITLE = re.compile(r"archive|historical|\(20\d\d\)|/20\d\d\b|/header$|bugged", re.I)
ARCHIVE_TEMPLATES = re.compile(r"\{\{\s*(archived|outdated|archive-box)\b", re.I)
_ITEM_ID = re.compile(r"item\s*#\s*(\d+)")
_HEADING = re.compile(r"^(=+)\s*(.+?)\s*=+\s*$", re.M)
_RARITY_TAG = re.compile(r"\{\{\s*rarity\s*\|\s*([a-z]+)", re.I)
_TITLE_RARITY = re.compile(r"\((basic|fine|masterwork|rare|exotic|ascended)\)", re.I)
_ICON = re.compile(r"\{\{\s*item icon\s*\|\s*([^}|]+)(?:\|[^}]*)?\}\}", re.I)
_TOKEN = re.compile(r"\{\{\s*token\s*\|\s*([^}|]+)(?:\|\s*(\d[\d,]*))?\s*(?:\|[^}]*)?\}\}", re.I)
_COIN = re.compile(r"\{\{\s*coin\s*\|\s*(\d[\d,]*)\s*\}\}", re.I)
_RESEARCH_ICON = re.compile(r"\{\{\s*Container research icon\s*\|\s*(\d+)\s*\}\}", re.I)
_GEAR_PREFIX = re.compile(r"^(mw|[bfmrea])(\d{1,2})\s*$", re.I)
_QTY_PREFIX = re.compile(r"^(\d[\d,]*)\s*[x×]?\s*$", re.I)
_BR = re.compile(r"<br\s*/?>", re.I)
#: Names a page uses for "some piece of equipment" rather than an item.
_GEAR_NAME = re.compile(r"^((basic|fine|masterwork|rare|exotic|ascended|universal)\s+(equipment|gear|weapon|armou?r|upgrade|trinket)s?"
                        r"|.+\s\((weapon|loot|trophy|armou?r)\)|.+\sweapons)$", re.I)
#: Sections and rows on individual-contents pages that summarise rather than record openings.
_SUMMARY_SECTION = re.compile(r"result|consolidated|summary|total|average|per box|per chest|notes?$|see also", re.I)
_SUMMARY_ROW = re.compile(r"\b(total|average|sum|mean)\b", re.I)


@dataclass(frozen=True)
class Content:
    """One thing a container is expected to give per opening."""

    kind: str                 # item | currency | coin | gear | unknown
    id: int | None            # item id or currency id
    name: str
    expected: float           # units per opening (copper for coin)
    note: str = ""


@dataclass(frozen=True)
class ContainerDistribution:
    container_id: int
    contents: tuple[Content, ...]
    openings: int             # sample size (0 for a published table)
    source: str
    confidence: str           # estimated | confirmed
    level_note: str = ""
    requires: tuple[tuple[int, int], ...] = ()     # (item id, units per opening), e.g. a key
    notes: tuple[str, ...] = ()
    requires_any: tuple[tuple[int, ...], ...] = () # per requires entry: every item id that satisfies it

    def satisfies(self, item_id: int) -> int | None:
        """Units per opening ``item_id`` covers, when it is (an equivalent of) a requirement."""
        for index, (key_id, per) in enumerate(self.requires):
            ids = self.requires_any[index] if index < len(self.requires_any) else (key_id,)
            if item_id == key_id or item_id in ids:
                return per
        return None

    def expected(self, item_id: int) -> float:
        return sum(c.expected for c in self.contents if c.kind == "item" and c.id == item_id)


# ----------------------------------------------------------------------------- #
# Individual-contents tables                                                    #
# ----------------------------------------------------------------------------- #

@dataclass
class ContentsTable:
    item_id: int | None            # from "item #NNN" in the header row
    rarity: str | None             # from {{rarity|...}} in the header row
    section: str
    rows: int = 0
    items: dict[str, float] = field(default_factory=dict)          # name -> units received in total
    item_ids: dict[int, float] = field(default_factory=dict)       # id -> units (research icons, id hints)
    tokens: dict[str, float] = field(default_factory=dict)
    coin: int = 0
    gear: dict[str, int] = field(default_factory=dict)             # rarity -> pieces
    unknown_amounts: int = 0


def parse_contents_tables(wikitext: str) -> list[ContentsTable]:
    """Every wiki table on an individual-contents page, one opening per row."""
    text = strip_markup(wikitext)
    tables: list[ContentsTable] = []
    section = ""
    pos = 0
    headings = [(m.start(), m.group(2)) for m in _HEADING.finditer(text)]
    for start, end in _table_spans(text):
        while headings and headings[0][0] < start:
            section = headings.pop(0)[1]
        block = text[start:end]
        if _SUMMARY_SECTION.search(section):
            continue
        rows = re.split(r"^\|-.*$", block, flags=re.M)
        table = ContentsTable(item_id=None, rarity=None, section=section)
        for raw in rows:
            lines = [l for l in raw.splitlines() if l.strip()]
            header_lines = [l for l in lines if l.lstrip().startswith("!")]
            if header_lines:
                head = " ".join(header_lines)
                if table.item_id is None and (m := _ITEM_ID.search(head)):
                    table.item_id = int(m.group(1))
                if table.rarity is None and (m := _RARITY_TAG.search(head)):
                    table.rarity = m.group(1).lower()
            cells: list[str] = []
            for line in lines:
                stripped = line.strip()
                if stripped.startswith("!") or stripped.startswith("{|") or stripped.startswith("|}"):
                    continue
                if stripped.startswith("|"):
                    cells.extend(c.strip() for c in stripped[1:].split("||"))
            if not cells or any("XXX" in c for c in cells):
                continue
            if not _row_has_data(cells) or any(_SUMMARY_ROW.search(c) for c in cells if not _ICON.search(c)):
                continue
            _consume_row(table, cells)
        if table.rows:
            tables.append(table)
        pos = end
    return tables


def _table_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    i = 0
    while True:
        start = text.find("{|", i)
        if start == -1:
            break
        end = text.find("\n|}", start)
        if end == -1:
            end = len(text)
        spans.append((start, end))
        i = end + 1
    return spans


def _row_has_data(cells: list[str]) -> bool:
    joined = " ".join(cells)
    return bool(_ICON.search(joined) or _TOKEN.search(joined) or _COIN.search(joined)
                or _RESEARCH_ICON.search(joined) or re.search(r"\{\{\s*no\s*\}\}", joined, re.I))


def _consume_row(table: ContentsTable, cells: list[str]) -> None:
    table.rows += 1
    for cell in cells:
        for part in _BR.split(cell):
            part = part.strip()
            if not part:
                continue
            for m in _COIN.finditer(part):
                table.coin += int(m.group(1).replace(",", ""))
            for m in _TOKEN.finditer(part):
                amount = float(m.group(2).replace(",", "")) if m.group(2) else 1.0
                name = m.group(1).strip()
                table.tokens[name] = table.tokens.get(name, 0.0) + amount
            for m in _RESEARCH_ICON.finditer(part):
                prefix = part[:m.start()].strip()
                qty = _quantity(prefix)
                table.item_ids[int(m.group(1))] = table.item_ids.get(int(m.group(1)), 0.0) + (qty or 1.0)
            for m in _ICON.finditer(part):
                prefix = part[:m.start()].strip()
                suffix = part[m.end():].strip()
                name = m.group(1).strip()
                gear = _GEAR_PREFIX.match(prefix)
                if gear:
                    rarity = RARITY_CODES.get(gear.group(1).lower(), gear.group(1).lower())
                    table.gear[rarity] = table.gear.get(rarity, 0) + 1
                    continue
                qty = _quantity(prefix)
                trailing = re.match(r"^(\d[\d,]*)", suffix)
                if trailing:
                    number = int(trailing.group(1).replace(",", ""))
                    if number >= 1000:                   # the wiki writes the item id after the icon
                        table.item_ids[number] = table.item_ids.get(number, 0.0) + (qty or 1.0)
                        continue
                    if qty is None:
                        qty = float(number)
                if qty is None:
                    if prefix.lower() in ("x", "?"):
                        table.unknown_amounts += 1
                    qty = 1.0
                table.items[name] = table.items.get(name, 0.0) + qty


def _quantity(prefix: str) -> float | None:
    m = _QTY_PREFIX.match(prefix)
    return float(m.group(1).replace(",", "")) if m else None


# ----------------------------------------------------------------------------- #
# The index                                                                      #
# ----------------------------------------------------------------------------- #

class NameIndex:
    """Item and currency names -> ids, the way the pages spell them."""

    def __init__(self, items: Mapping[int, Any], currencies: Mapping[int, str]) -> None:
        self.items = items
        self._by_name: dict[str, list[int]] = {}
        for item in items.values():
            self._by_name.setdefault(item.name.lower(), []).append(item.id)
        self._currency = {name.lower(): cid for cid, name in currencies.items()}

    def item_ids(self, name: str, rarity: str | None = None) -> list[int]:
        key = name.strip().lower()
        ids = self._by_name.get(key, [])
        if not ids:
            key = re.sub(r"\s*\((?:item|container|consumable|loot)\)\s*$", "", key)
            ids = self._by_name.get(key, [])
        if rarity and len(ids) > 1:
            narrowed = [i for i in ids if self.items[i].rarity.lower() == rarity.lower()]
            ids = narrowed or ids
        return list(ids)

    def resolve(self, name: str) -> Content | None:
        """A page's name for an outcome -> a Content with expected 0, or None."""
        clean = re.sub(r"\s*\(\d+\)\s*$", "", name.strip())
        if clean.lower() in ("coin", "coins", "copper coin", "gold"):
            return Content("coin", None, "coin", 0.0)
        gear = _GEAR_NAME.match(clean)
        if gear:
            return Content("gear", None, f"a random {clean.lower()}", 0.0, GEAR_NOTE)
        alias = TOKEN_ALIASES.get(clean.lower())
        if alias:
            kind, target = alias
            if kind == "item":
                ids = self.item_ids(target)
                return Content("item", ids[0], self.items[ids[0]].name, 0.0) if ids else None
            if kind == "currency":
                cid = self._currency.get(target.lower())
                return Content("currency", cid, target, 0.0) if cid is not None else None
            return Content("unknown", None, target, 0.0, "not an item")
        ids = self.item_ids(clean)
        if ids:
            chosen = _prefer(ids, self.items)
            return Content("item", chosen, self.items[chosen].name, 0.0)
        cid = self._currency.get(clean.lower())
        if cid is not None:
            return Content("currency", cid, clean, 0.0)
        return None


def _prefer(ids: list[int], items: Mapping[int, Any]) -> int:
    """Same-named items: prefer one that is not account bound, then the lowest id."""
    return sorted(ids, key=lambda i: (items[i].bound, i))[0]


class DropResearch:
    """Container distributions, from the stored wiki pages and the curated Black Lion table,
    with gw2.app's guaranteed contents folded in lazily per container."""

    def __init__(self, distributions: Mapping[int, ContainerDistribution], gw2app: Any = None,
                 items: Mapping[int, Any] | None = None) -> None:
        self.gw2app = gw2app
        self._items = items or {}
        self._merged: dict[int, ContainerDistribution | None] = {}
        self._by_container = dict(distributions)
        self._sources: dict[int, list[tuple[int, float]]] = {}
        for cid, dist in self._by_container.items():
            for content in dist.contents:
                if content.kind == "item" and content.id is not None and content.expected > 0:
                    self._sources.setdefault(content.id, []).append((cid, content.expected))
        for lst in self._sources.values():
            lst.sort(key=lambda pair: -pair[1])
        self._required_by: dict[int, list[int]] = {}
        for cid, dist in self._by_container.items():
            for index, (key_id, _) in enumerate(dist.requires):
                ids = dist.requires_any[index] if index < len(dist.requires_any) else (key_id,)
                for any_id in set(ids) | {key_id}:
                    self._required_by.setdefault(any_id, []).append(cid)

    def __len__(self) -> int:
        return len(self._by_container)

    def get(self, container_id: int) -> ContainerDistribution | None:
        container_id = int(container_id)
        if self.gw2app is None:
            return self._by_container.get(container_id)
        if container_id not in self._merged:
            self._merged[container_id] = self._with_guaranteed(container_id, self._by_container.get(container_id))
        return self._merged[container_id]

    def _with_guaranteed(self, container_id: int, dist: ContainerDistribution | None) -> ContainerDistribution | None:
        """gw2.app's guaranteed, fixed-count contents as deterministic edges; the Black Lion
        Chest's 'Guaranteed Rotating Item' becomes the item its page names today."""
        guaranteed = self.gw2app.guaranteed_contents(container_id)
        if not guaranteed:
            return dist
        contents = list(dist.contents) if dist is not None else []
        known_ids = {c.id for c in contents if c.kind == "item"}
        rotating = None
        if container_id == 20316:
            rotating = self.gw2app.rotating_item()
        for output_id, count, notes in guaranteed:
            item = self._items.get(output_id)
            name = item.name if item is not None else f"item {output_id}"
            if rotating and output_id == rotating[0]:
                contents = [c for c in contents if not (c.kind == "unknown" and "rotating" in c.name.lower())]
                contents.append(Content("item", output_id, name, float(count),
                                        f"the current Guaranteed Rotating Item per gw2.app (page fetched {rotating[1][:16].replace('T', ' ')})"))
                continue
            if output_id in known_ids:
                continue
            contents.append(Content("item", output_id, name, float(count), "guaranteed per gw2.app" + (f" ({notes})" if notes else "")))
        if dist is None:
            return ContainerDistribution(container_id, tuple(contents), 0, "gw2.app (guaranteed contents)", "curated")
        return ContainerDistribution(**{**dist.__dict__, "contents": tuple(contents)})

    def requiring(self, item_id: int) -> list[ContainerDistribution]:
        """Containers that need ``item_id`` to open (a key): what the key is for."""
        return [self._by_container[cid] for cid in self._required_by.get(int(item_id), ())]

    def containers_for(self, item_id: int) -> list[tuple[ContainerDistribution, float]]:
        """Containers that give ``item_id``, best expected yield first."""
        return [(self._by_container[cid], expected) for cid, expected in self._sources.get(int(item_id), ())]

    # ------------------------------------------------------------------ load --

    @classmethod
    def load(cls, reference_dir: str | Path, items: Mapping[int, Any], currencies: Mapping[int, str],
             curated_path: Path | None = None, gw2app: Any = None) -> "DropResearch":
        root = Path(reference_dir)
        index = NameIndex(items, currencies)
        candidates: dict[int, list[ContainerDistribution]] = {}
        drop_rates = root / "wiki-drop-rates" / "drop-rates.jsonl"
        if drop_rates.is_file():
            pages: dict[str, str] = {}
            for row in read_rows(drop_rates):
                title = str(row.get("title") or "")
                if title:
                    pages[title] = str(row.get("wikitext") or "")
            for title, text in pages.items():
                if ARCHIVE_TITLE.search(title) or ARCHIVE_TEMPLATES.search(text[:400]):
                    continue
                if "salvage" in title.lower():
                    continue                      # a salvage page in the drop-rate category: the salvage edge's data
                for dist in _page_distributions(title, text, pages, index):
                    candidates.setdefault(dist.container_id, []).append(dist)
        chosen: dict[int, ContainerDistribution] = {}
        for cid, dists in candidates.items():
            chosen[cid] = max(dists, key=lambda d: (d.openings, len(d.contents)))
        official, note, affected = load_black_lion_chest(root, index, curated_path)
        if official is not None:
            chosen[official.container_id] = official
        elif note:
            for cid in affected:
                dist = chosen.get(cid)
                if dist is not None:
                    chosen[cid] = ContainerDistribution(**{**dist.__dict__, "notes": dist.notes + (note,)})
        return cls(chosen, gw2app, items)


def _page_distributions(title: str, text: str, pages: Mapping[str, str], index: NameIndex) -> list[ContainerDistribution]:
    base = title.split("/", 1)[0]
    rarity_hint = None
    if (m := _TITLE_RARITY.search(title.split("/", 1)[1] if "/" in title else "")):
        rarity_hint = m.group(1).lower()
    out: list[ContainerDistribution] = []
    header_page = pages.get(f"{base}/Drop rate/Header") or pages.get(f"{title}/Header") or pages.get(f"{title}/header")
    page_ids = [int(i) for i in _ITEM_ID.findall(text)]
    default_ids = [i for i in page_ids if i in index.items][:1] or index.item_ids(base, rarity_hint)

    research_tables = parse_research_tables(text, header_page if "{{/Header}}" in text or "{{/header}}" in text else None)
    for table in research_tables:
        if not table.attempts or not table.counts:
            continue
        contents = []
        for alias, name in table.slots.items():
            count = table.counts.get(alias, 0)
            if not count:
                continue
            expected = count / table.attempts
            resolved = index.resolve(name)
            if resolved is None:
                contents.append(Content("unknown", None, name, expected, "as the page names it - not an item on record"))
            elif resolved.kind == "coin":
                contents.append(Content("coin", None, "coin", expected, "the page's coin column read as copper per opening"))
            else:
                contents.append(Content(resolved.kind, resolved.id, resolved.name, expected, _content_note(resolved)))
        for cid in default_ids:
            out.append(ContainerDistribution(cid, tuple(contents), table.attempts, f"GW2 Wiki: {title}", "estimated",
                                             level_note=_level_note(table.title)))

    # A page with research tables only summarises them in its wiki tables.
    tables = [] if any(t.attempts for t in research_tables) else parse_contents_tables(text)
    if tables:
        level80 = [t for t in tables if "80" in t.section and "below" not in t.section.lower()]
        use = level80 or tables
        groups: dict[tuple[int, ...], list[ContentsTable]] = {}
        for table in use:
            ids = (table.item_id,) if table.item_id and table.item_id in index.items else tuple(index.item_ids(base, table.rarity or rarity_hint))
            groups.setdefault(ids, []).append(table)
        for ids, group in groups.items():
            if not ids:
                continue
            rows = sum(t.rows for t in group)
            if not rows:
                continue
            contents = _merge_contents(group, rows, index)
            for cid in ids:
                out.append(ContainerDistribution(cid, tuple(contents), rows, f"GW2 Wiki: {title}", "estimated",
                                                 level_note="level-80 openings only" if level80 else "all recorded openings"))
    return out


def _merge_contents(group: list[ContentsTable], rows: int, index: NameIndex) -> list[Content]:
    items: dict[str, float] = {}
    ids: dict[int, float] = {}
    tokens: dict[str, float] = {}
    gear: dict[str, int] = {}
    coin = 0
    unknown_amounts = 0
    for t in group:
        for k, v in t.items.items():
            items[k] = items.get(k, 0.0) + v
        for k, v in t.item_ids.items():
            ids[k] = ids.get(k, 0.0) + v
        for k, v in t.tokens.items():
            tokens[k] = tokens.get(k, 0.0) + v
        for k, v in t.gear.items():
            gear[k] = gear.get(k, 0) + v
        coin += t.coin
        unknown_amounts += t.unknown_amounts
    contents: list[Content] = []
    merged: dict[tuple[str, int | None, str], float] = {}
    notes: dict[tuple[str, int | None, str], str] = {}
    for name, units in list(items.items()) + list(tokens.items()):
        resolved = index.resolve(name)
        if resolved is None:
            key = ("unknown", None, name)
            notes[key] = "as the page names it - not an item on record"
        else:
            key = (resolved.kind, resolved.id, resolved.name)
            notes[key] = _content_note(resolved)
        merged[key] = merged.get(key, 0.0) + units
    for item_id, units in ids.items():
        if item_id in index.items:
            key = ("item", item_id, index.items[item_id].name)
            notes[key] = _content_note(Content("item", item_id, index.items[item_id].name, 0.0))
        else:
            key = ("unknown", None, f"item {item_id}")
            notes[key] = "an item id the page names that is not in the item data"
        merged[key] = merged.get(key, 0.0) + units
    for (kind, cid, name), units in merged.items():
        contents.append(Content(kind, cid, name, units / rows, notes.get((kind, cid, name), "")))
    if coin:
        contents.append(Content("coin", None, "coin", coin / rows))
    for rarity, pieces in gear.items():
        contents.append(Content("gear", None, f"a random {rarity} piece of gear", pieces / rows, GEAR_NOTE))
    if unknown_amounts:
        contents.append(Content("unknown", None, NO_AMOUNTS, 0.0,
                                f"{unknown_amounts} entries gave no amount and were counted as 1 each"))
    return contents


def _content_note(content: Content) -> str:
    if content.kind == "item" and re.match(r"^Guaranteed .* Unlock$", content.name):
        return UNLOCK_NOTE
    if content.kind == "currency":
        return "a wallet currency"
    return content.note


def _level_note(table_title: str) -> str:
    lower = table_title.lower()
    if "80" in lower:
        return "level-80 openings" if "below" not in lower else "openings below level 80"
    return ""


# ----------------------------------------------------------------------------- #
# Black Lion Chest                                                               #
# ----------------------------------------------------------------------------- #

def load_black_lion_chest(reference_dir: Path, index: NameIndex, curated_path: Path | None = None,
                          ) -> tuple[ContainerDistribution | None, str | None, list[int]]:
    """The curated pool table, admitted only when every line still appears on
    the odds page in the reference store.  ``(distribution, note, item ids the
    note applies to)``."""
    path = curated_path or CURATED_DIR / "black_lion_chest.json"
    if not path.is_file():
        return None, None, []
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "the curated Black Lion Chest table could not be read", []
    ids = index.item_ids(str(spec.get("item") or "Black Lion Chest"))
    if not ids:
        return None, None, []
    odds_file = reference_dir / "blacklion-odds" / "disclosure-of-odds.json"
    if not odds_file.is_file():
        return None, "the Disclosure of Odds is not in the reference store - the official table is not used", ids
    try:
        document = json.loads(odds_file.read_text(encoding="utf-8"))
        page_text = " ".join(f"{s.get('heading', '')} {s.get('text', '')}" for s in document.get("sections", []))
    except (OSError, ValueError, AttributeError):
        return None, "the Disclosure of Odds on record could not be read", ids
    page_text = re.sub(r"\s+", " ", page_text)
    missing = [line["text"] for line in _all_lines(spec) if line.get("text") and line["text"] not in page_text]
    if missing:
        return None, ("the official odds page no longer says " + "; ".join(f"'{m}'" for m in missing[:3])
                      + " - the curated table needs review, so the wiki estimate is used"), ids
    contents: list[Content] = []
    for line in _all_lines(spec):
        expected = float(line.get("expected_per_chest") or 0.0)
        if "pct" in line:
            expected = float(line["pct"]) / 100.0 * float(line.get("quantity") or 1)
        content = _spec_content(line, expected, index)
        if content is not None:
            contents.append(content)
    requires = []
    requires_any = []
    for req in spec.get("requires", []):
        req_ids = index.item_ids(str(req.get("item")))
        if req_ids:
            requires.append((_prefer(req_ids, index.items), int(req.get("per_opening") or 1)))
            requires_any.append(tuple(sorted(req_ids)))          # same name, several ids: all open it
    dist = ContainerDistribution(_prefer(ids, index.items), tuple(contents), 0, str(spec.get("source") or "Disclosure of Odds"),
                                 "confirmed", level_note="", requires=tuple(requires),
                                 notes=tuple(str(n) for n in spec.get("notes", [])), requires_any=tuple(requires_any))
    return dist, None, ids


def _all_lines(spec: Mapping[str, Any]) -> Iterable[Mapping[str, Any]]:
    yield from spec.get("guaranteed", [])
    for pool in spec.get("pools", {}).values():
        yield from pool
    yield from spec.get("fifth_slot", [])


def _spec_content(line: Mapping[str, Any], expected: float, index: NameIndex) -> Content | None:
    name = line.get("item")
    note = str(line.get("note") or "")
    if line.get("currency"):
        cid = index._currency.get(str(line["currency"]).lower())
        return Content("currency", cid, str(line["currency"]), expected, note or "a wallet currency")
    if not name:
        return Content("unknown", None, str(line.get("name") or "?"), expected, note)
    ids = index.item_ids(str(name))
    if not ids:
        return Content("unknown", None, str(name), expected, note or "not an item on record")
    chosen = _prefer(ids, index.items)
    return Content("item", chosen, index.items[chosen].name, expected, note or _content_note(Content("item", chosen, index.items[chosen].name, 0.0)))


__all__ = ["DropResearch", "ContainerDistribution", "Content", "ContentsTable", "NameIndex",
           "parse_contents_tables", "load_black_lion_chest", "TOKEN_ALIASES", "UNLOCK_NOTE", "GEAR_NOTE"]
