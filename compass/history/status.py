"""``python -m compass history status``: the store on one page, read off its manifest.

No file of the store is opened for it: 28,000 items in four kinds are 100,000 files,
and the manifest already says what each holds.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Mapping

from ..archive import human_bytes
from ..words import counted
from .store import JOURNAL, KINDS, MANIFEST, SOURCES, HistoryStore, at_key, lines_to_run, whose_lines

#: The item list a pull was pointed at, kept beside the manifest (section 3).
ITEMS_FILE = "items.json"

SOURCE_NAMES = {"datawars2": "DataWars2", "gw2ei": "GW2EI"}
#: The item the page looks at through the reader: Glob of Ectoplasm, the golden question's item.
LOOKED_AT = 19721


def item_list(root: str | Path) -> dict[str, Any] | None:
    """The item list saved by the last pull: {"snapshot", "taken_at", "items"}; None when there is none."""
    path = Path(root) / ITEMS_FILE
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return said if isinstance(said, dict) and isinstance(said.get("items"), list) else None


def coverage(store: HistoryStore) -> dict[tuple[str, str], dict[str, Any]]:
    """Per (kind, source): items with lines, items read with none, lines, rows, first, last."""
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for kinds in store.manifest.data["items"].values():
        for kind, entry in kinds.items():
            for source, said in (entry.get("sources") or {}).items():
                held = found.setdefault((kind, source), {"items": 0, "empty": 0, "lines": 0, "rows": 0,
                                                         "first": None, "last": None})
                lines = int(said.get("lines") or 0)
                held["lines"] += lines
                held["rows"] += int(said.get("rows") or 0)
                if not lines:
                    held["empty"] += 1
                    continue
                held["items"] += 1
                if said.get("first") and (held["first"] is None or at_key(said["first"]) < at_key(held["first"])):
                    held["first"] = said["first"]
                if said.get("last") and (held["last"] is None or at_key(said["last"]) > at_key(held["last"])):
                    held["last"] = said["last"]
    return found


def store_bytes(store: HistoryStore) -> tuple[int, int]:
    """(bytes, files) of the store's data files, off the manifest."""
    size = files = 0
    for kinds in store.manifest.data["items"].values():
        for entry in kinds.values():
            if entry.get("sha256"):
                size += int(entry.get("bytes") or 0)
                files += 1
    return size, files


def _day(at: str | None) -> str:
    return (at or "-")[:10]


def _clock(stamp: str | None) -> str:
    if not stamp:
        return "-"
    try:
        return _dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone().strftime("%d %b %Y %H:%M")
    except ValueError:
        return stamp


def not_whole_lines(store: HistoryStore) -> list[str]:
    """The files set aside or unreadable whose items still lack some source's lines, and the line to run.

    "1 file set aside or unreadable: daily/2394 (GW2EI's lines): run the GW2EI import line again to
    put them back." - said on every page until the item is whole again (history 1c)."""
    found = store.not_whole()
    if not found:
        return []
    said = [f"{r['kind']}/{r['item']} ({whose_lines(r['missing'])}): run {lines_to_run(r['missing'])} again to "
            f"put them back." for r in found]
    if len(said) == 1:
        return [f"  1 file set aside or unreadable: {said[0]}"]
    return [f"  {counted(len(said), 'file')} set aside or unreadable:"] + [f"    {s}" for s in said]


def page(store: HistoryStore, *, items: Mapping[str, Any] | None = None) -> list[str]:
    """The status page's lines."""
    lines: list[str] = [f"The price history store at {store.root}"]
    size, files = store_bytes(store)
    manifest_bytes = sum(p.stat().st_size for p in (store.root / MANIFEST, store.root / JOURNAL) if p.is_file())
    missing = not_whole_lines(store)
    if not store.manifest.data["items"]:
        if missing:
            return lines + ["  It holds no item it can read yet."] + missing
        lines.append("  It is empty: nothing has been imported or pulled into it yet.")
        return lines
    lines.append(f"  {human_bytes(size)} in {counted(files, 'file')}, and the manifest "
                 f"({human_bytes(manifest_bytes)}, saved {_clock(store.manifest.data.get('written_at'))})")
    lines.extend(missing)
    lines.append("")
    lines.append(f"  {'kind':<8}{'source':<11}{'items':>8}{'lines':>15}   {'earliest':<11} {'latest':<11}")
    found = coverage(store)
    for kind in KINDS:
        for source in SOURCES:
            held = found.get((kind, source))
            if held is None:
                continue
            empty = f"   (+{counted(held['empty'], 'item')} the source had nothing for)" if held["empty"] else ""
            lines.append(f"  {kind:<8}{SOURCE_NAMES[source]:<11}{held['items']:>8,}{held['lines']:>15,}   "
                         f"{_day(held['first']):<11} {_day(held['last']):<11}{empty}")
    runs = store.manifest.data.get("runs") or {}
    if store.manifest.entry(LOOKED_AT, "daily"):
        # One item through the charts' own door (section 4), so the page shows the store as a chart will read it.
        from .reader import read

        damaged: list[str] = []
        seen = read(store.root, LOOKED_AT, "daily", said=damaged)
        by_day: dict[str, set[str]] = {}
        for line in seen:
            by_day.setdefault(line["at"], set()).add(line["source"])
        both = sum(1 for sources in by_day.values() if len(sources) > 1)
        lines.append("")
        lines.append(f"  Through the charts' door, Glob of Ectoplasm's daily lines: {counted(len(seen), 'line')} from "
                     f"{seen[0]['at']} to {seen[-1]['at']}, both sources side by side on {counted(both, 'day')}"
                     if seen else "  Through the charts' door, Glob of Ectoplasm has no daily line yet")
        lines.extend(f"    {sentence}" for sentence in damaged)
    if items is not None:
        wanted = [str(i) for i in items.get("items") or ()]
        lines.append("")
        lines.append(f"  Against the item list ({counted(len(wanted), 'item')} in the prices snapshot "
                     f"{items.get('snapshot') or '?'}):")
        for kind in KINDS:
            for source in SOURCES:
                if (kind, source) not in found:
                    continue
                read = sum(1 for item in wanted if store.done(kind, item, source))
                lines.append(f"    {kind} from {SOURCE_NAMES[source]}: {read:,} of {len(wanted):,} items read, "
                             f"{len(wanted) - read:,} not")
    pull = runs.get("datawars2") or {}
    if pull:
        if items:
            total = len(items.get("items") or ())
            done = sum(1 for item in items.get("items") or () if store.done("daily", item, "datawars2"))
        else:
            total, done = int(pull.get("items_total") or 0), int(pull.get("items_done") or 0)
        pace = float(pull.get("seconds_per_item") or 0.0)
        left = max(0, total - done)
        hours = f"about {left * pace / 3600:.1f} hours left at {pace:.2f} s an item (measured)" if pace and left \
            else ("nothing left" if not left else "no pace measured yet")
        lines.append("")
        lines.append(f"  The DataWars2 pull: {done:,} of {total:,} items done; {hours}; "
                     f"{counted(int(pull.get('requests') or 0), 'request')}, "
                     f"{human_bytes(int(pull.get('wire_bytes') or 0))} over the wire so far")
        if pull.get("stopped"):
            lines.append(f"    last run: {pull['stopped']}")
    imported = runs.get("gw2ei") or {}
    if imported:
        lines.append("")
        lines.append("  The GW2EI import, the last run of each table:")
        for kind in KINDS:
            said = imported.get(kind)
            if not said:
                continue
            lines.append(f"    {kind}: {counted(int(said.get('items') or 0), 'item')} "
                         f"({int(said.get('skipped') or 0):,} already there), "
                         f"{counted(int(said.get('rows') or 0), 'row')} read in {float(said.get('seconds') or 0):,.0f} s"
                         f", {human_bytes(int(said.get('bytes') or 0))} written")
    if store.nas is not None:
        waiting = store.waiting_for_the_nas()
        lines.append("")
        lines.append(f"  The NAS copy at {store.nas.root}: " + (
            "it holds every file of the store" if not waiting else f"{counted(waiting, 'file')} not there yet"))
    return [line.rstrip() for line in lines]


__all__ = ["page", "coverage", "store_bytes", "item_list", "ITEMS_FILE", "SOURCE_NAMES"]
