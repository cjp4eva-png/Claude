"""Community research tables from the wiki, parsed from the pages the
reference store already holds (``wiki-drop-rates``).

The pages use the wiki's research templates: an ``{{SDRH ...}}`` header that
names each outcome slot (a positional ``Silk Scrap``, optionally with a short
alias ``s1 = Silk`` used in the data lines and a link ``l1 = ...`` naming the
exact item), then one ``{{SDRL | Total = 750 | Silk = 233 | ... }}`` line per
contributor.  Each field is how many of that outcome the contributor
received; ``Total`` is how many attempts (openings) that took.  Pages for
one-outcome-per-attempt research (the Mystic Forge) carry no ``Total``:
there the attempts are the sum of the fields.  Summing across contributors
gives the distribution and the sample size behind it - which the output
always shows, because 300 attempts and 30,000 are not the same claim.

How *much* of an outcome one forge attempt yields is a different fact,
stated in prose on the page; it lives in ``compass/curated/forge_outcomes.json``
with its source.  Everything here is ``estimated``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Mapping

from ..sources.arenanet import read_rows

CURATED_DIR = Path(__file__).resolve().parent.parent / "curated"
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_PRE = re.compile(r"<pre\b.*?</pre>|<nowiki>.*?</nowiki>", re.S | re.I)
_NAMED_KEY = re.compile(r"^[\w .'()/&+-]+$")


def strip_markup(wikitext: str) -> str:
    """Comments and example blocks removed: they hold template lines that are not data."""
    return _PRE.sub("", _COMMENT.sub("", wikitext))


def iter_templates(text: str, name: str) -> Iterator[tuple[int, int, str]]:
    """``(start, end, body)`` of every ``{{name ...}}`` block, braces balanced."""
    pattern = re.compile(r"\{\{\s*" + re.escape(name) + r"(?=[\s|}])", re.I)
    for match in pattern.finditer(text):
        depth = 0
        i = match.start()
        while i < len(text) - 1:
            pair = text[i:i + 2]
            if pair == "{{":
                depth += 1
                i += 2
                continue
            if pair == "}}":
                depth -= 1
                i += 2
                if depth == 0:
                    yield match.start(), i, text[match.end():i - 2]
                    break
                continue
            i += 1


def split_args(body: str) -> tuple[list[str], dict[str, str]]:
    """A template body into positional and named arguments, honouring nested
    ``{{ }}`` and ``[[ ]]`` so a signature's pipes and equals signs stay put."""
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    i = 0
    while i < len(body):
        pair = body[i:i + 2]
        if pair in ("{{", "[["):
            depth += 1
            current.append(pair)
            i += 2
            continue
        if pair in ("}}", "]]"):
            depth = max(0, depth - 1)
            current.append(pair)
            i += 2
            continue
        if body[i] == "|" and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(body[i])
        i += 1
    parts.append("".join(current))
    positional: list[str] = []
    named: dict[str, str] = {}
    for part in parts:
        if "=" in part:
            key, value = part.split("=", 1)
            key = key.strip()
            if key and _NAMED_KEY.match(key):
                named[key] = value.strip()
                continue
        text = part.strip()
        if text:
            positional.append(text)
    return positional, named


@dataclass
class ResearchTable:
    title: str
    slots: dict[str, str]                 # alias used in the data lines -> outcome name as the page names it
    counts: dict[str, int] = field(default_factory=dict)
    rows: int = 0
    totals: int = 0                       # sum of the lines' Total fields (openings), when given

    @property
    def attempts(self) -> int:
        return self.totals if self.totals else sum(self.counts.values())

    def probability(self, slug: str) -> float:
        return self.counts.get(slug, 0) / self.attempts if self.attempts else 0.0

    @property
    def leading_number(self) -> int | None:
        match = re.match(r"\s*(\d+)", self.title)
        return int(match.group(1)) if match else None


def parse_header(body: str, index: int = 0) -> ResearchTable:
    """The slots a header declares: alias -> the outcome's name (the ``lN`` link
    when given, else the positional name)."""
    positional, named = split_args(body)
    slots: dict[str, str] = {}
    for number, name in enumerate(positional, 1):
        alias = named.get(f"s{number}", name).strip()
        link = named.get(f"l{number}", "").strip()
        slots[alias] = link or name
    title = named.get("title") or f"table {index + 1}"
    return ResearchTable(title=title.strip(), slots=slots)


def parse_research_tables(wikitext: str, header_page: str | None = None) -> list[ResearchTable]:
    """Every ``{{SDRH}}`` header with the ``{{SDRL}}`` lines that follow it, up to
    the next header.  ``header_page`` supplies the header when the data page
    only transcludes it (``{{/Header}}``)."""
    text = strip_markup(wikitext)
    found = list(iter_templates(text, "SDRH"))
    if not found and header_page:
        blocks = list(iter_templates(strip_markup(header_page), "SDRH"))
        if blocks:
            table = parse_header(blocks[0][2])
            _fill_lines(table, text, 0, len(text))
            return [table]
    tables: list[ResearchTable] = []
    for index, (start, end, body) in enumerate(found):
        table = parse_header(body, index)
        stop = found[index + 1][0] if index + 1 < len(found) else len(text)
        _fill_lines(table, text, end, stop)
        tables.append(table)
    return tables


def _fill_lines(table: ResearchTable, text: str, start: int, stop: int) -> None:
    region = text[start:stop]
    lines: list[tuple[int | None, dict[str, int]]] = []
    for _, _, body in iter_templates(region, "SDRL"):
        _, named = split_args(body)
        total: int | None = None
        counts: dict[str, int] = {}
        for key, value in named.items():
            number = re.match(r"^\s*(\d[\d,]*)", value)
            if number is None:
                continue
            amount = int(number.group(1).replace(",", ""))
            if key.lower() == "total":
                total = amount
            elif key in table.slots:
                counts[key] = counts.get(key, 0) + amount
        lines.append((total, counts))
    manual = any(total is not None for total, _ in lines)
    for total, counts in lines:
        if manual and total is None:
            continue                      # a line without its opening count cannot be weighed
        if manual and total is not None:
            table.totals += total
        for key, amount in counts.items():
            table.counts[key] = table.counts.get(key, 0) + amount
        table.rows += 1


@dataclass(frozen=True)
class Outcome:
    slug: str
    item_id: int | None
    name: str
    quantity: float          # per attempt of the recipe this distribution belongs to
    probability: float
    success: bool
    note: str = ""


@dataclass(frozen=True)
class ForgeDistribution:
    output_item_id: int
    output_count: int
    outcomes: tuple[Outcome, ...]
    attempts: int              # sample size behind the probabilities
    source: str

    @property
    def success_probability(self) -> float:
        return sum(o.probability for o in self.outcomes if o.success)

    @property
    def unpriced(self) -> list[str]:
        return [o.name for o in self.outcomes if not o.success and o.item_id is None]


class ForgeResearch:
    """Distributions for random forge recipes, built from the stored wiki pages."""

    def __init__(self, distributions: Mapping[tuple[int, int], ForgeDistribution]) -> None:
        self._by_key = dict(distributions)

    def get(self, output_item_id: int, output_count: int) -> ForgeDistribution | None:
        return self._by_key.get((int(output_item_id), int(output_count)))

    @classmethod
    def load(cls, reference_dir: str | Path, items_by_name: Mapping[str, int],
             curated_path: Path | None = None) -> "ForgeResearch":
        curated = _load_curated(curated_path or CURATED_DIR / "forge_outcomes.json")
        if not curated:
            return cls({})
        pages_wanted = {entry["page"]: item_id for item_id, entry in curated.items() if entry.get("page")}
        pages: dict[str, str] = {}
        drop_rates = Path(reference_dir) / "wiki-drop-rates" / "drop-rates.jsonl"
        if drop_rates.is_file():
            for row in read_rows(drop_rates):
                if row.get("title") in pages_wanted:
                    pages[str(row["title"])] = str(row.get("wikitext") or "")
        distributions: dict[tuple[int, int], ForgeDistribution] = {}
        for page_title, item_id in pages_wanted.items():
            entry = curated[item_id]
            text = pages.get(page_title)
            if not text:
                continue
            for table in parse_research_tables(text):
                count = table.leading_number
                if count is None or not table.attempts:
                    continue
                scale = count if entry.get("scale_by_output_count") else 1
                outcomes = []
                for slug, spec in entry["outcomes"].items():
                    probability = table.probability(slug)
                    if probability == 0 and slug != entry["success_slot"]:
                        continue
                    name = spec.get("item") or table.slots.get(slug, slug)
                    resolved = items_by_name.get(str(spec.get("item") or "").lower()) if spec.get("item") else None
                    outcomes.append(Outcome(
                        slug=slug, item_id=resolved, name=str(name),
                        quantity=float(spec.get("quantity") or 1) * scale, probability=probability,
                        success=(slug == entry["success_slot"]), note=str(spec.get("note") or ""),
                    ))
                distributions[(item_id, count)] = ForgeDistribution(
                    output_item_id=item_id, output_count=count, outcomes=tuple(outcomes),
                    attempts=table.attempts, source=str(entry.get("source") or page_title),
                )
        return cls(distributions)


def _load_curated(path: Path) -> dict[int, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {int(k): v for k, v in raw.items() if k.isdigit() and isinstance(v, dict) and "outcomes" in v}


__all__ = ["ForgeResearch", "ForgeDistribution", "Outcome", "ResearchTable", "parse_research_tables",
           "parse_header", "split_args", "iter_templates", "strip_markup"]
