"""The Wardrobe Unlock Analyser dataset: every cosmetic unlock, its acquisition
sources, per-vendor costs, and - the field that matters most - the ``gwu``
tag marking what a Guaranteed Wardrobe Unlock can hand out (spec §3.4).

Downloaded monthly from immortius.xyz; the copy on the NAS is the first-load
fallback.  The file carries no version of its own, so the server's
Last-Modified date stands in for one.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator, Mapping

from ..pipeline import Validation
from .web import HttpFileSource


def walk_records(data: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    """``items -> categories[] -> groups[] -> content[]``, flattened."""

    def walk(node: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
        for record in node.get("content", []) or []:
            if isinstance(record, Mapping):
                yield record
        for key in ("categories", "groups"):
            for sub in node.get(key, []) or []:
                if isinstance(sub, Mapping):
                    yield from walk(sub)

    for top in data.get("items", []) or []:
        if isinstance(top, Mapping):
            yield from walk(top)


class WardrobeAnalyserSource(HttpFileSource):
    name = "wardrobe"
    confidence = "curated"
    description = "unlock pools, cosmetic acquisition sources, vendor costs (Wardrobe Unlock Analyser)"
    live_filename = "wardrobe-unlock-analyser-content.json"
    default_url = "https://immortius.xyz/wardrobe-unlock-analyser/data/content.json"
    patterns = ("wardrobe-unlock-analyser-content.json", "wardrobe-unlock-analyser*.json", "content.json")
    default_cadence_days = 30
    default_auto_adopt = True

    floors: dict[str, int] = {"records": 6000, "gwu": 3000, "categories": 8, "vendors": 300}

    def version_of(self, path: Path) -> str | None:
        return None      # nothing inside the file; the HTTP Last-Modified or file date is used

    def validate(self, path: Path) -> Validation:
        result = Validation()
        with path.open(encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, Mapping) or not isinstance(data.get("items"), list):
            result.problems.append("expected a top-level object with an 'items' list")
            return result
        records = list(walk_records(data))
        vendors = {v.get("vendorName") for r in records for v in (r.get("vendors") or [])}
        cost_types = {c.get("type") for r in records for v in (r.get("vendors") or []) for c in (v.get("cost") or [])}
        result.counts = {
            "categories": len(data["items"]),
            "records": len(records),
            "gwu": sum(1 for r in records if "gwu" in (r.get("sources") or [])),
            "vendors": len(vendors - {None}),
            "cost_types": len(cost_types - {None}),
            # What the dependency walk actually reads: a skin it can place.
            "skins_with_a_source": sum(1 for r in records
                                       if str(r.get("id", "")).isdigit() and (r.get("sources") or r.get("vendors"))),
        }
        for key, floor in self.floors.items():
            if result.counts.get(key, 0) < floor:
                result.problems.append(f"{key}: only {result.counts.get(key, 0)}; at least {floor} expected")
        return result

    def diff(self, old: Path, new: Path) -> list[str]:
        def ids(path: Path) -> dict[str, str]:
            with path.open(encoding="utf-8") as handle:
                return {str(r.get("id")): str(r.get("name")) for r in walk_records(json.load(handle))}

        before, after = ids(old), ids(new)
        lines = []
        added = sorted(set(after) - set(before))
        removed = sorted(set(before) - set(after))
        if added:
            lines.append(f"unlock records added: {len(added)} (e.g. {', '.join(after[i] for i in added[:5])})")
        if removed:
            lines.append(f"unlock records removed: {len(removed)} (e.g. {', '.join(before[i] for i in removed[:5])})")
        return lines


__all__ = ["WardrobeAnalyserSource", "walk_records"]
