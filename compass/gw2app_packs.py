"""The gw2.app pages, bundled: what a window on another PC reads them from.

The puller keeps one file per item page - some 74,000 of them.  On DEDICATED-PC's
own disk a plan walk reads the ones it needs in seconds; over the NAS each page is
its own round trip, and on 16 September a viewer's plan build did not finish in
fifteen minutes.  So the puller also keeps the pages in 256 bundles by item number
(``reference/gw2app/packs/NNN.jsonl.gz``, one line per page), rebuilt as pages
change and published on a lane of their own, and a viewer reads a page out of its
bundle: one read per bundle, however many pages a walk asks for.
"""

from __future__ import annotations

import gzip
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from gw2api.storage import replace_patiently

PACKS_DIRNAME = "packs"
SHARDS = 256
#: How often changed bundles are rebuilt while the puller writes pages.
SAVE_SECONDS = 600.0


def shard_of(item_id: int) -> int:
    return int(item_id) % SHARDS


def pack_path(root: Path, shard: int) -> Path:
    return Path(root) / PACKS_DIRNAME / f"{int(shard):03d}.jsonl.gz"


def write_pack(root: Path, shard: int, item_ids: set[int]) -> Path:
    """One bundle from the pages on this PC, written beside and renamed.

    Built in memory first, with the pages in a fixed order and no time stamp inside the
    gzip: a bundle whose pages have not changed then comes out byte for byte the same,
    and is not rewritten - so the publisher does not copy it and every viewer does not
    take 51 MB every ten minutes for nothing (block 3, 7.6).
    """
    import io

    root = Path(root)
    target = pack_path(root, shard)
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=6, mtime=0) as out:
        for item_id in sorted(item_ids):
            try:
                text = (root / "items" / f"{item_id}.json").read_text(encoding="utf-8")
                page = json.loads(text)
            except (OSError, ValueError):
                continue
            out.write((json.dumps({"id": item_id, "page": page}, separators=(",", ":")) + "\n").encode("utf-8"))
    made = raw.getvalue()
    try:
        if target.is_file() and target.read_bytes() == made:
            return target                    # not one page in it changed: left alone
    except OSError:
        pass
    landing = target.with_name(target.name + ".tmp")
    landing.write_bytes(made)
    replace_patiently(landing, target)
    return target


def read_pack(path: str | os.PathLike[str]) -> dict[int, str]:
    """item id -> that page's line, left unparsed until someone asks for the page."""
    found: dict[int, str] = {}
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            head = line[:40]
            try:
                item_id = int(head.split('"id":', 1)[1].split(",", 1)[0])
            except (IndexError, ValueError):
                continue
            found[item_id] = line
    return found


class PagePacks:
    """The puller's side: build every bundle at start, rebuild the ones whose pages changed."""

    def __init__(self, root: Path, *, log: Any = None) -> None:
        self.root = Path(root)
        self.log = log
        self._ids: dict[int, set[int]] = {}
        self._dirty: set[int] = set()
        self._built = False
        self._saved_at = 0.0
        self._lock = threading.Lock()

    def build(self) -> None:
        started = time.monotonic()
        ids: dict[int, set[int]] = {}
        folder = self.root / "items"
        if folder.is_dir():
            for entry in os.scandir(folder):
                name = entry.name.split(".")[0]
                if name.isdigit() and entry.name.endswith(".json"):
                    ids.setdefault(shard_of(int(name)), set()).add(int(name))
        for shard in range(SHARDS):
            write_pack(self.root, shard, ids.get(shard, set()))
        with self._lock:
            for shard, found in ids.items():
                self._ids.setdefault(shard, set()).update(found)
            self._built = True
            self._saved_at = time.monotonic()
        if self.log is not None:
            self.log.info("gw2app pages bundled pages=%d bundles=%d seconds=%.0f",
                          sum(len(v) for v in ids.values()), SHARDS, time.monotonic() - started)

    def note(self, item_id: int) -> None:
        with self._lock:
            self._ids.setdefault(shard_of(item_id), set()).add(int(item_id))
            self._dirty.add(shard_of(item_id))

    def due(self, now: float | None = None) -> bool:
        """Whether a save would do any work.  Asked before one is started, so the
        puller can say what it is doing while it takes its minute (block 9, 3)."""
        now = time.monotonic() if now is None else now
        with self._lock:
            return bool(self._built and self._dirty and now - self._saved_at >= SAVE_SECONDS)

    def save_if_due(self, now: float | None = None) -> list[Path]:
        now = time.monotonic() if now is None else now
        with self._lock:
            if not self._built or not self._dirty or now - self._saved_at < SAVE_SECONDS:
                return []
            dirty, self._dirty = sorted(self._dirty), set()
            ids = {shard: set(self._ids.get(shard, set())) for shard in dirty}
            self._saved_at = now
        return [write_pack(self.root, shard, ids[shard]) for shard in dirty]


class PackReader:
    """A viewer's side: a page out of its bundle, each bundle read once, over the NAS memory."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._shards: dict[int, dict[int, str] | None] = {}
        self._lock = threading.Lock()

    def available(self) -> bool:
        from . import nas

        try:
            return bool(nas.look(self.root / PACKS_DIRNAME, lambda p: Path(p).is_dir()))
        except OSError:
            return False

    def page(self, item_id: int) -> dict[str, Any] | None:
        from . import nas

        shard = shard_of(item_id)
        with self._lock:
            loaded = shard in self._shards
            lines = self._shards.get(shard)
        if not loaded:
            path = pack_path(self.root, shard)
            try:
                lines = nas.look(path, lambda p: read_pack(p) if Path(p).is_file() else None, seconds=120)
            except (OSError, EOFError):
                lines = None
            with self._lock:
                self._shards[shard] = lines
        line = (lines or {}).get(int(item_id))
        if line is None:
            return None
        try:
            return json.loads(line).get("page")
        except ValueError:
            return None


__all__ = ["PagePacks", "PackReader", "write_pack", "read_pack", "shard_of", "pack_path", "SHARDS", "PACKS_DIRNAME"]
