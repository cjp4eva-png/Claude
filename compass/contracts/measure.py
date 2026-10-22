"""Counting what a contract asks about, wherever it actually lives.

Most datasets are reference files with their counts recorded in the manifest at
adoption, and for those this is a lookup.  Three are not:

* **api-datasets** is a contract over a *group* - twelve separate files, each
  with its own floor - so its counts are one number per file.
* **gw2app** is not a reference dataset at all but the puller's own cache of
  item pages, counted by reading the folder.
* **earned-by-playing** is a file the owner edits, counted row by row.

Without this they were reported as "nothing counted yet", which reads as a
problem and is not one.  Counting belongs in one place so the status line and
the check command can never disagree about what a dataset holds.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from .contract import Contract


def measure(contract: Contract, *, rows: Mapping[str, Mapping[str, Any]],
            reference_dir: str | Path = "", state_dir: str | Path = "",
            archive_path: str | Path = "", market_dir: str | Path = "", settings: Any = None) -> dict[str, int]:
    """What this contract's dataset holds, in the names the contract uses."""
    if contract.unit == "dataset":
        # A group: each requirement names a dataset of its own.
        found: dict[str, int] = {}
        for requirement in contract.requires:
            row = rows.get(requirement.name)
            if row is None:
                continue
            counts = row.get("record_counts") or {}
            found[requirement.name] = int(counts.get("records") or counts.get("rows")
                                          or (sum(int(v) for v in counts.values()) if counts else 0))
        return found

    if contract.dataset == "earned-by-playing":
        return _earned(state_dir)
    if contract.dataset == "gw2app":
        return _gw2app(reference_dir)
    if contract.dataset == "blackbox-archive":
        return _blackbox(archive_path)
    if contract.dataset == "book-levels":
        # The books the recorder writes, cut to their top levels since block 18
        # (section 2): read off the newest two book files themselves.
        from ..booktop import measure as measure_books

        return measure_books(market_dir) if market_dir else {}
    if contract.dataset == "drops-record":
        # The drops Compass heard itself (block 17, section 5): a record of his,
        # counted from the file, in events.
        from ..droprecord import measure as measure_drops

        return measure_drops(state_dir) if state_dir else {}
    if contract.dataset == "nas-keeper":
        # The keeper's manifest on the NAS archive (block 34, section 12), against this PC and the archive.
        from ..keeper import measure as measure_keeper

        return measure_keeper(settings) if settings is not None else {}
    if contract.dataset == "karma-record":
        # The karma record (block DR1, section 1): counted from its day files, in lines; a line taken twice judged
        # against the PC's copy on the NAS (block 58, section 1).
        from ..karma.record import measure as measure_karma
        from ..publish import published_root

        return measure_karma(state_dir, published_root(settings) if settings is not None else None) if state_dir else {}
    if contract.dataset == "history":
        # The price history store (history 1, section 4): counted off its manifest, never its files.
        from ..history.contract import measure as measure_history

        return measure_history(state_dir) if state_dir else {}
    if contract.dataset == "gw2efficiency-blacklist":
        # Retired as a download (block 43, section 5), its copy of 10 September still read by the graph: the manifest
        # keeps no row for it any more, so it is counted off the kept file itself.
        return _kept_blacklist(reference_dir)

    row = rows.get(contract.dataset)
    return dict((row or {}).get("record_counts") or {})


def _kept_blacklist(reference_dir: str | Path) -> dict[str, int]:
    """The kept copy of gw2efficiency's commerce blacklist: how many items it names (block 43, section 5)."""
    if not reference_dir:
        return {}
    path = Path(reference_dir) / "gw2efficiency-blacklist" / "commerce-blacklist.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    items = raw.get("items") if isinstance(raw, Mapping) else None
    return {"items": len(items)} if isinstance(items, list) else {}


def _earned(state_dir: str | Path) -> dict[str, int]:
    """One per row, by the name of the thing earned."""
    if not state_dir:
        return {}
    path = Path(state_dir) / "projects" / "earned-by-playing.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rows = raw.get("rows") if isinstance(raw, dict) else raw
    found: dict[str, int] = {}
    for row in rows or ():
        if isinstance(row, Mapping) and row.get("item"):
            found[str(row["item"])] = found.get(str(row["item"]), 0) + 1
    return found


def _blackbox(archive_path: str | Path = "") -> dict[str, int]:
    """Black Box's archive counts its own tables.

    It is not a dataset Compass fetches - it belongs to the recorder on the
    computer he plays on - so nothing in the manifest knows anything about it,
    and the only way to say what it holds is to ask it.  Read-only, like every
    other read of that file.
    """
    from ..blackbox import Archive

    archive = Archive(archive_path or None)
    if not archive.present:
        return {}
    try:
        return archive.table_counts()
    except Exception:                                # noqa: BLE001 - an unreadable archive is no counts
        return {}


def _gw2app(reference_dir: str | Path) -> dict[str, int]:
    """The puller's cache: how many item pages, and how many say where the item
    comes from.  Read from the folder, because nothing records it anywhere else."""
    if not reference_dir:
        return {}
    folder = Path(reference_dir) / "gw2app" / "items"
    if not folder.is_dir():
        folder = Path(reference_dir) / "gw2app"
        if not folder.is_dir():
            return {}
    packs = Path(reference_dir) / "gw2app" / "packs"
    from .. import nas

    if packs.is_dir() and (nas.is_remote(reference_dir) or not (Path(reference_dir) / "gw2app" / "items").is_dir()):
        # On a share - a window on another PC reading the mirror - the same pages are
        # counted out of the puller's 256 bundles: one page file at a time over the
        # NAS kept check running for more than an hour.  A viewer's local copy has
        # the bundles and never the pages, so it counts them the same way.
        return _gw2app_bundled(packs)
    said = _gw2app_from_the_summary(reference_dir, folder)
    if said is not None:
        return said
    files = 0
    with_source = 0
    for path in folder.rglob("*.json"):
        files += 1
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        payload = raw.get("data") if isinstance(raw, Mapping) else None
        if isinstance(payload, Mapping) and payload.get("acquisitionMethods"):
            with_source += 1
    return {"item_files": files, "items_with_acquisition": with_source}


def _gw2app_from_the_summary(reference_dir: str | Path, folder: Path) -> dict[str, int] | None:
    """The two numbers with no page opened, where the pages' one-file summary is on disk
    (block 28, section 2; the check of block 27, Finding 1): the item pages counted off one
    listing of their folder, and the items that say where they come from counted off the
    summary - an item is in it when its page's words are not empty, the same as a page
    whose acquisitionMethods is not empty (measured on his reference: see the block-28
    report).  ``compass check`` opened all 74,180 pages one by one here - 641.6 s on freshly
    copied pages, the walk block 27 took out of the window, the plan commands and the
    puller's plan world.  None where there is no summary: the pages themselves, as before."""
    from ..projects.walk import read_gw2app_summary
    from ..shared import listing

    if folder.name != "items":
        return None
    sources = read_gw2app_summary(reference_dir)
    if sources is None:
        return None
    entries = listing(folder)
    if entries is None:
        return None
    pages = sum(1 for _, name, is_dir, _, is_file in entries if is_file and name.endswith(".json"))
    return {"item_files": pages, "items_with_acquisition": len(sources)}


def _gw2app_bundled(packs: Path) -> dict[str, int]:
    from ..gw2app_packs import read_pack

    files = 0
    with_source = 0
    for path in sorted(packs.glob("*.jsonl.gz")):
        for line in read_pack(path).values():
            files += 1
            try:
                page = json.loads(line).get("page")
            except ValueError:
                continue
            payload = page.get("data") if isinstance(page, Mapping) else None
            if isinstance(payload, Mapping) and payload.get("acquisitionMethods"):
                with_source += 1
    return {"item_files": files, "items_with_acquisition": with_source}


__all__ = ["measure"]
