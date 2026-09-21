"""What salvaging gives: the ``salvage`` edge's data (document 01 §4), from the
wiki's ``Category:Salvage rates`` pages already in the reference store
(``wiki-salvage-rates``).  Everything here is **estimated** - community
samples - and every distribution carries the number of salvages behind it.

Four page shapes occur, and all reduce to *expected units per salvage*:

* ``{{Salvage research header}}`` + ``{{Salvage research line|group|count|
  out1|out2|...}}``: the header's ``icon links`` name the columns (the first
  is what was salvaged), each line is one contributor's ``count`` salvages
  and what they got; ``group`` is the salvage kit (ectoplasm, garments) or
  the kind of thing salvaged (``Superior`` runes, ``Amulet`` for ascended
  trinkets).
* research tables (``{{SDRH}}`` / ``{{SDRL}}``, see :mod:`.research`) in
  sections per method and kit (the unidentified-gear pages): the tool slots
  say which kit, the heading whether the piece was identified first.
* the relic table: one row per relic, ``qty | kit | motes | charms``.
* the Research Note tables: one row per craftable item with the average
  notes a salvage gives (``Salvages for Zero Notes`` sections give zero;
  ``Unsalvageable`` sections are skipped).

Generic groups map to items by shape: ``Superior`` on the rune page is every
item named ``Superior Rune of ...``.  Kits and their per-use cost live in
``compass/curated/salvage_kits.json`` with their source; a kit the table does
not know keeps its distribution but with an unpriced cost.
"""

from __future__ import annotations

from ..everywhere import NOT_WHICH_KIND  # the words live in the one lookup (block 14, 4d)

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from ..sources.arenanet import read_rows
from .drops import GEAR_NOTE, NameIndex
from .research import CURATED_DIR, iter_templates, parse_research_tables, split_args, strip_markup

_HEADING = re.compile(r"^(=+)\s*(.+?)\s*=+\s*$", re.M)
_LINK = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")
_ICON = re.compile(r"\{\{\s*item icon\s*\|\s*([^}|]+)(?:\|[^}]*)?\}\}", re.I)
_RARITY_LEVEL = re.compile(r"^(Basic|Fine|Masterwork|Rare|Exotic|Ascended|Legendary)\s+(\d+)", re.I)
KIT_WORDS = re.compile(r"salvage[- ]?(kit|o-matic|tool)", re.I)
RESEARCH_NOTE = "Research Note"


@dataclass(frozen=True)
class SalvageOutcome:
    kind: str                 # item | currency | gear | unknown
    id: int | None
    name: str
    expected: float           # units per salvage
    note: str = ""


@dataclass(frozen=True)
class SalvageDistribution:
    subject: str              # what is salvaged, as the page names it
    kit: str | None           # the kit the sample used; None when the page does not say
    method: str               # "" | "after identifying"
    outcomes: tuple[SalvageOutcome, ...]
    samples: int
    source: str

    def expected(self, item_id: int) -> float:
        return sum(o.expected for o in self.outcomes if o.kind == "item" and o.id == item_id)


@dataclass
class SalvageKit:
    name: str
    charges: int | None
    per_use_copper: int | None
    item: str
    note: str = ""


class SalvageResearch:
    """Salvage distributions per item, and the reverse index (what gives an item)."""

    def __init__(self, by_item: Mapping[int, list[SalvageDistribution]], kits: Mapping[str, SalvageKit]) -> None:
        self._by_item = {int(k): list(v) for k, v in by_item.items()}
        self.kits = dict(kits)
        self._sources: dict[int, list[tuple[int, SalvageDistribution, float]]] = {}
        for item_id, dists in self._by_item.items():
            for dist in dists:
                for outcome in dist.outcomes:
                    if outcome.kind == "item" and outcome.id is not None and outcome.expected > 0:
                        self._sources.setdefault(outcome.id, []).append((item_id, dist, outcome.expected))
        for lst in self._sources.values():
            lst.sort(key=lambda t: -t[2])

    def __len__(self) -> int:
        return len(self._by_item)

    def get(self, item_id: int) -> list[SalvageDistribution]:
        return list(self._by_item.get(int(item_id), ()))

    def sources_for(self, item_id: int) -> list[tuple[int, SalvageDistribution, float]]:
        """``(salvageable item id, distribution, expected per salvage)``, best first."""
        return list(self._sources.get(int(item_id), ()))

    def kit(self, name: str | None) -> SalvageKit | None:
        if not name:
            return None
        return self.kits.get(name.strip().lower())

    # ------------------------------------------------------------------ load --

    @classmethod
    def load(cls, reference_dir: str | Path, items: Mapping[int, Any], currencies: Mapping[int, str],
             kits_path: Path | None = None) -> "SalvageResearch":
        root = Path(reference_dir)
        index = NameIndex(items, currencies)
        kits = _load_kits(kits_path or CURATED_DIR / "salvage_kits.json")
        by_item: dict[int, list[SalvageDistribution]] = {}
        seen: set[str] = set()
        # The salvage category first; then salvage pages the wiki files under drop
        # rates as well (the unidentified-gear pages), by title.
        for pages_file, salvage_only in ((root / "wiki-salvage-rates" / "salvage-rates.jsonl", False),
                                         (root / "wiki-drop-rates" / "drop-rates.jsonl", True)):
            if not pages_file.is_file():
                continue
            for row in read_rows(pages_file):
                title = str(row.get("title") or "")
                text = str(row.get("wikitext") or "")
                if not title or title in seen or title.startswith("User:") or "/footer" in title.lower() or "pre july" in title.lower():
                    continue
                if salvage_only and "salvage" not in title.lower():
                    continue
                seen.add(title)
                for item_id, dist in _page_distributions(title, text, index, items):
                    by_item.setdefault(item_id, []).append(dist)
        return cls(by_item, kits)


def _load_kits(path: Path) -> dict[str, SalvageKit]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    kits: dict[str, SalvageKit] = {}
    for name, spec in raw.get("kits", {}).items():
        if not isinstance(spec, dict):
            continue
        kit = SalvageKit(name=name, charges=spec.get("charges"), per_use_copper=spec.get("per_use_copper"),
                         item=str(spec.get("item") or name), note=str(spec.get("note") or ""))
        kits[name.lower()] = kit
        for alias in spec.get("aliases", []):
            kits[str(alias).lower()] = kit
    return kits


# ----------------------------------------------------------------------------- #
# Page shapes                                                                   #
# ----------------------------------------------------------------------------- #

def _page_distributions(title: str, text: str, index: NameIndex, items: Mapping[int, Any]) -> list[tuple[int, SalvageDistribution]]:
    base = title.split("/", 1)[0]
    source = f"GW2 Wiki: {title}"
    if base == RESEARCH_NOTE:
        return _research_note_rows(text, index, source)
    if base == "Relic":
        return _relic_rows(text, index, source)
    if "{{Salvage research header" in text or "{{Salvage research line" in text:
        return _research_lines(base, text, index, items, source)
    if "{{SDRH" in text:
        return _kit_sections(base, text, index, source)
    return []


def _research_lines(base: str, text: str, index: NameIndex, items: Mapping[int, Any], source: str) -> list[tuple[int, SalvageDistribution]]:
    clean = strip_markup(text)
    header = next(iter(iter_templates(clean, "Salvage research header")), None)
    if header is None:
        return []
    _, named = split_args(header[2])
    columns = [c.strip() for c in (named.get("icon links") or "").split(",") if c.strip()]
    if len(columns) < 2:
        return []
    groups: dict[str, tuple[int, list[float]]] = {}
    for _, _, body in iter_templates(clean, "Salvage research line"):
        positional, _ = split_args(body)
        if len(positional) < 3:
            continue
        group = positional[0].strip()
        try:
            count = int(positional[1].replace(",", ""))
            values = [float(v.replace(",", "") or 0) for v in positional[2:2 + len(columns) - 1]]
        except ValueError:
            continue
        if count <= 0:
            continue
        total, sums = groups.get(group, (0, [0.0] * (len(columns) - 1)))
        for i, v in enumerate(values):
            sums[i] += v
        groups[group] = (total + count, sums)
    out: list[tuple[int, SalvageDistribution]] = []
    subject_column = columns[0]
    for group, (count, sums) in groups.items():
        outcomes = tuple(_outcome(index, name, total / count) for name, total in zip(columns[1:], sums) if total)
        is_kit = bool(KIT_WORDS.search(group))
        kit = group if is_kit else None
        subject_ids = _subject_items(base if is_kit else group, subject_column, index, items)
        if not subject_ids:
            continue
        dist = SalvageDistribution(subject=base if is_kit else f"{group} ({base})", kit=kit, method="",
                                   outcomes=outcomes, samples=count, source=source)
        for item_id in subject_ids:
            out.append((item_id, dist))
    return out


def _subject_items(name: str, subject_column: str, index: NameIndex, items: Mapping[int, Any]) -> list[int]:
    """The items a line's subject stands for: an item name, or a shape such as
    ``Superior`` runes, ``Amulet`` ascended trinkets."""
    ids = index.item_ids(name)
    if ids:
        return ids
    column = subject_column.lower()
    lower = name.lower()
    if column in ("rune", "sigil"):
        prefix = f"{lower} {column} of"
        return [i.id for i in items.values() if i.name.lower().startswith(prefix) and i.type == "UpgradeComponent"]
    if column.startswith("ascended"):
        kinds = {"weapon": ("Weapon",), "armor": ("Armor",), "armour": ("Armor",), "back": ("Back",),
                 "back item": ("Back",), "amulet": ("Trinket",), "accessory": ("Trinket",), "trinket": ("Trinket",)}
        types = kinds.get(lower)
        if types:
            return [i.id for i in items.values() if i.rarity == "Ascended" and i.type in types]
    return []


def _kit_sections(base: str, text: str, index: NameIndex, source: str) -> list[tuple[int, SalvageDistribution]]:
    """Research tables per section: the heading carries the method, the tool slots the kit."""
    clean = strip_markup(text)
    subject_ids = index.item_ids(base)
    if not subject_ids:
        return []
    headings = [(m.start(), m.group(2)) for m in _HEADING.finditer(clean)]
    out: list[tuple[int, SalvageDistribution]] = []
    for start, _, body in iter_templates(clean, "SDRH"):
        section = ""
        for pos, heading in headings:
            if pos < start:
                section = heading
        tables = parse_research_tables(clean[start:])
        if not tables:
            continue
        table = tables[0]
        if not table.attempts:
            continue
        kit = None
        best = 0
        outcomes: list[SalvageOutcome] = []
        for alias, name in table.slots.items():
            count = table.counts.get(alias, 0)
            if KIT_WORDS.search(name):
                if count > best:
                    kit, best = name, count
                continue
            if not count:
                continue
            outcomes.append(_outcome(index, name, count / table.attempts))
        if kit is None and (m := re.search(r"with (.+?)\s*$", section)):
            kit = m.group(1).strip()
        method = "after identifying" if "identif" in section.lower() and "no identify" not in section.lower() else ""
        dist = SalvageDistribution(subject=base, kit=kit, method=method, outcomes=tuple(outcomes),
                                   samples=table.attempts, source=source)
        for item_id in subject_ids:
            out.append((item_id, dist))
    return out


def _relic_rows(text: str, index: NameIndex, source: str) -> list[tuple[int, SalvageDistribution]]:
    clean = strip_markup(text)
    per_relic: dict[str, tuple[int, dict[str, float]]] = {}
    columns: list[str] = []
    for block in clean.split("\n|-"):
        header = re.search(r"^!(.*)$", block, re.M)
        if header and "Qty" in header.group(1):
            columns = [c.strip() for c in _ICON.findall(header.group(1))]
            continue
        cells = [c.strip() for c in block.strip().lstrip("|").split("||")]
        if len(cells) < 4 or not columns:
            continue
        link = _LINK.search(cells[0])
        if link is None or not cells[1].isdigit():
            continue
        qty = int(cells[1])
        if qty <= 0:
            continue
        name = link.group(1).strip()
        total, sums = per_relic.get(name, (0, {c: 0.0 for c in columns}))
        for column, cell in zip(columns, cells[3:3 + len(columns)]):
            try:
                sums[column] = sums.get(column, 0.0) + float(cell or 0)
            except ValueError:
                pass
        per_relic[name] = (total + qty, sums)
    out: list[tuple[int, SalvageDistribution]] = []
    for name, (qty, sums) in per_relic.items():
        ids = index.item_ids(name)
        if not ids:
            continue
        outcomes = tuple(_outcome(index, column, total / qty) for column, total in sums.items() if total)
        dist = SalvageDistribution(subject=name, kit=None, method="", outcomes=outcomes, samples=qty, source=source)
        for item_id in ids:
            out.append((item_id, dist))
    return out


def _research_note_rows(text: str, index: NameIndex, source: str) -> list[tuple[int, SalvageDistribution]]:
    clean = strip_markup(text)
    headings = [(m.start(), m.group(2)) for m in _HEADING.finditer(clean)]
    out: list[tuple[int, SalvageDistribution]] = []
    note_currency = index._currency.get(RESEARCH_NOTE.lower())
    short = {"asc": "Ascended", "master": "Masterwork", "mw": "Masterwork", "exo": "Exotic", "leg": "Legendary"}
    for m in re.finditer(r"^\|\s*(Basic|Fine|Masterwork|Master|MW|Rare|Exotic|Exo|Ascended|Asc|Legendary|Leg)\s+(\d+)\s*\|\|(.*?)(?=^\|-|\Z)",
                         clean, re.M | re.S | re.I):
        start = m.start()
        trail = [h for pos, h in headings if pos < start]
        zero = any("zero" in h.lower() for h in trail[-3:])
        unsalvageable = any("unsalvageable" in h.lower() for h in trail[-3:])
        if unsalvageable:
            continue
        rarity, level, rest = short.get(m.group(1).lower(), m.group(1).capitalize()), int(m.group(2)), m.group(3)
        icon = _ICON.search(rest)
        if icon is None:
            continue
        icon_name = icon.group(1).split("#", 1)[0].strip()
        cells = [c.strip() for c in rest.replace("\n|", " || ").split("||")]
        average = 0.0
        if not zero:
            numbers = [c for c in cells[2:] if re.fullmatch(r"[\d.]+", c)]
            if numbers:
                try:
                    average = float(numbers[0])
                except ValueError:
                    average = 0.0
        ids = index.item_ids(icon_name, rarity)
        ids = [i for i in ids if index.items[i].level == level] or ids
        if not ids or not average:
            continue
        outcomes = (SalvageOutcome("currency", note_currency, RESEARCH_NOTE, average, "a wallet currency"),)
        dist = SalvageDistribution(subject=icon_name, kit=None, method="", outcomes=outcomes, samples=0, source=source)
        for item_id in ids[:1]:
            out.append((item_id, dist))
    return out


def _outcome(index: NameIndex, name: str, expected: float) -> SalvageOutcome:
    clean = name.strip()
    generic = re.match(r"^(Charm|Symbol)\s*\(ingredient\)$", clean, re.I)
    if generic:
        return SalvageOutcome("unknown", None, f"a random {generic.group(1).lower()}", expected,
                              NOT_WHICH_KIND)
    if clean.lower() in ("exotic equipment", "exotic gear"):
        return SalvageOutcome("gear", None, "an exotic piece of gear, not salvaged", expected, GEAR_NOTE)
    resolved = index.resolve(clean)
    if resolved is None:
        return SalvageOutcome("unknown", None, clean, expected, "as the page names it - not an item on record")
    if resolved.kind == "gear":
        return SalvageOutcome("gear", None, resolved.name, expected, GEAR_NOTE)
    if resolved.kind == "coin":
        return SalvageOutcome("unknown", None, "coin", expected, "the page's coin column - not priced")
    return SalvageOutcome(resolved.kind, resolved.id, resolved.name, expected,
                          "a wallet currency" if resolved.kind == "currency" else "")


__all__ = ["SalvageResearch", "SalvageDistribution", "SalvageOutcome", "SalvageKit"]
