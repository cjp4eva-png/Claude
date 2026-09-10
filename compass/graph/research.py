"""Community research tables from the wiki, parsed from the pages the
reference store already holds (``wiki-drop-rates``).

The pages use the wiki's research templates: an ``{{SDRH ...}}`` header that
names each outcome slot (``s1 = clover | l1 = Mystic Clover``), then one
``{{SDRL | clover = 3 | bolt = 1 | ... }}`` line per contributor, each field
being *how many attempts* produced that outcome.  Summing the fields gives
the outcome distribution and the sample size behind it - which the output
always shows, because 300 attempts and 30,000 are not the same claim.

How *much* of an outcome one attempt yields is a different fact, stated in
prose on the page; it lives in ``compass/curated/forge_outcomes.json`` with
its source.  Everything here is ``estimated``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from ..sources.arenanet import read_rows

CURATED_DIR = Path(__file__).resolve().parent.parent / "curated"
_HEADER = re.compile(r"\{\{SDRH(.*?)\n\s*\}\}|\{\{SDRH(.*?)\}\}", re.S)
_LINE = re.compile(r"\{\{SDRL(.*?)\}\}", re.S)
_SLOT = re.compile(r"\|\s*s(\d+)\s*=\s*([\w-]+)")
_LABEL = re.compile(r"\|\s*l(\d+)\s*=\s*([^|\n]*)")
_TITLE = re.compile(r"title\s*=\s*([^|\n]+)")
_FIELD = re.compile(r"([\w-]+)\s*=\s*(\d+)")


@dataclass
class ResearchTable:
    title: str
    slots: dict[str, str]                 # slug -> item name (as the page names it)
    counts: dict[str, int] = field(default_factory=dict)
    rows: int = 0

    @property
    def attempts(self) -> int:
        return sum(self.counts.values())

    def probability(self, slug: str) -> float:
        return self.counts.get(slug, 0) / self.attempts if self.attempts else 0.0

    @property
    def leading_number(self) -> int | None:
        match = re.match(r"\s*(\d+)", self.title)
        return int(match.group(1)) if match else None


def parse_research_tables(wikitext: str) -> list[ResearchTable]:
    """Every header with the data lines that follow it, up to the next header."""
    headers = list(_HEADER.finditer(wikitext))
    tables: list[ResearchTable] = []
    for index, match in enumerate(headers):
        body = match.group(1) or match.group(2) or ""
        slugs = {k: v for k, v in _SLOT.findall(body)}
        labels = {k: v.strip() for k, v in _LABEL.findall(body)}
        title = _TITLE.search(body)
        table = ResearchTable(
            title=title.group(1).strip() if title else f"table {index + 1}",
            slots={slugs[k]: labels.get(k, "") for k in sorted(slugs, key=int)},
        )
        end = headers[index + 1].start() if index + 1 < len(headers) else len(wikitext)
        for line in _LINE.finditer(wikitext, match.end(), end):
            fields = line.group(1).split("--", 1)[0]          # drop the contributor signature
            for slug, count in _FIELD.findall(fields):
                if slug in table.slots:
                    table.counts[slug] = table.counts.get(slug, 0) + int(count)
            table.rows += 1
        tables.append(table)
    return tables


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


__all__ = ["ForgeResearch", "ForgeDistribution", "Outcome", "ResearchTable", "parse_research_tables"]
