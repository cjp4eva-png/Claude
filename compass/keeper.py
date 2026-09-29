"""The NAS is the permanent record: the keeper (block 34, section 12; THE list item 184).

His words of 29 September, 13:23: "One core item for compass is that we would always keep these records we
can't recreate later on so we can pull data a year from one and still have it" - and at 13:5x: "This location
data needs to be sent and stored forever on the NAS. The NAS is the permanent record not the dedicated pc".

The records Compass cannot make again lived in ONE copy, on DEDICATED-PC: the positions record and the tracks
the merge took from the other PCs, the game's sessions, the drop record, the karma record, his own three files
(his trails, his projects, what he keeps on the Command Center) and the market kinds the diet keeps for ever
(what he wears and holds, the gem exchange, his trades).  The mirror on the NAS (``compass.publish``) is a
rolling window each part prunes - never a keeper.  So the keeper, a part of the recorder's publish on a lane
of its own that waits while a sweep runs, writes every file of those kinds to the NAS archive under the same
names:

- a file is copied when it is new or changed (its size or its time), written beside its place and renamed
  into it - never a half file - and VERIFIED after: the copy's size and sha256 against what was read of the
  source.  One that does not verify is copied again at the next round, and said once;
- NOTHING on the archive is ever removed, shrunk or replaced by a shorter file: a copy shorter than the file
  already there is refused - said once, kept in its record, and in the health sentence - a record only grows;
- the NAS not answering: the sweeps go on untouched; the keeper waits and catches up when it answers, the
  files waiting longest first - one line when the wait starts, one when it ends;
- its manifest, ``<archive>/keeper.json``: every file, its size, its sha256, the source's time, when it was
  verified; and the recorder's health carries its state in one sentence, which the health window shows.

Nothing reads the archive in this block: the viewers read the mirror, which stays as it is.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from gw2api.observability import fields
from gw2api.storage import replace_patiently, write_json_atomically

from . import nas, shared
from .publish import FILE_SECONDS, LANDING, ONLY_UNDER_ENV, PartState, PublishRefused, _inside, publishable

#: The keeper's manifest, at the archive's root.
MANIFEST = "keeper.json"
#: Its own record on this PC, in the recorder's state folder: what it has kept, and what it refused.
RECORD = "keeper.json"
#: The kinds it keeps, by the first part of their name on the archive - what the manifest must hold.
KINDS = ("positions", "positions/own", "positions/game-sessions", "drops", "karma", "own", "market/account",
         "market/holdings", "market/exchange", "market/transactions")
#: What one file's turn came to.
KEPT, REFUSED_NOW, REFUSED, UNVERIFIED, GONE = "kept", "refused now", "refused", "unverified", "gone"
#: A copy's pace floor on the NAS, for the time it may take (1 MB a second, well under the NAS's).
SLOWEST_BYTES_PER_SECOND = 1_000_000
CHUNK = 1 << 20


def kind_of(rel: str) -> str:
    """Which of ``KINDS`` a path on the archive belongs to - the longest that names it."""
    found = ""
    for kind in KINDS:
        if (rel == kind or rel.startswith(kind + "/") or rel.startswith(kind + ".")) and len(kind) > len(found):
            found = kind
    return found


def _utc_now() -> _dt.datetime:
    from gw2api.clock import utc_now

    return utc_now()


def _clock(stamp: str | None) -> str:
    if not stamp:
        return "?"
    try:
        return _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone().strftime("%H:%M")
    except ValueError:
        return "?"


def hashed(path: Path) -> tuple[str, int]:
    """(sha256, size) of a file, read in pieces."""
    digest, size = hashlib.sha256(), 0
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(CHUNK)
            if not chunk:
                return digest.hexdigest(), size
            digest.update(chunk)
            size += len(chunk)


def _copy_hashing(source: Path, landing: Path) -> tuple[str, int]:
    """The source into the landing, read once, with the sha256 and the size of what was read."""
    digest, size = hashlib.sha256(), 0
    with shared.open_shared(source) as incoming, open(landing, "wb") as out:
        while True:
            chunk = incoming.read(CHUNK)
            if not chunk:
                break
            out.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


class Keeper:
    """Keeps every record file on the NAS archive: verified, and never shorter.  The recorder's publish worker
    hands it its parts (``Part.keeper``) on a lane of their own, as it hands the publisher the mirror's."""

    def __init__(self, root: str | Path, state_dir: str | Path, *, log: Any,
                 now: Callable[[], _dt.datetime] = _utc_now, may_go_on: Callable[[], bool] = lambda: True,
                 stop: threading.Event | None = None) -> None:
        self.root = Path(root)
        guard = os.environ.get(ONLY_UNDER_ENV)
        if guard and not _inside(self.root, Path(guard)):
            raise PublishRefused(f"a NAS archive outside {guard} is refused here: {self.root}")
        self.state_dir = Path(state_dir)
        self.log = log
        self.now = now
        self.may_go_on = may_go_on
        self.stop = stop or threading.Event()
        self.parts: dict[str, PartState] = {}
        self._lock = threading.Lock()
        said = self._read_record()
        #: What is kept, by its path on the archive: size, sha256, the source's time (ns), when verified.
        self.kept: dict[str, dict[str, Any]] = dict(said.get("kept") or {})
        #: What was refused - a source shorter than the copy already there - by its path on the archive.
        self.refused: dict[str, dict[str, Any]] = dict(said.get("refused") or {})
        #: Files whose copy did not verify, said once each until they do.
        self.unverified: set[str] = set(said.get("unverified") or ())
        #: When the NAS stopped answering (None while it answers), and why.
        self.waiting_since: str | None = None
        self.waiting_reason = ""
        #: Per part: how many files waited at its last look, since when, and when it last held every one.
        self.pending: dict[str, int] = {}
        self.pending_since: dict[str, str] = {}
        self.held_at: dict[str, str] = dict(said.get("held_at") or {})
        self._catching_up: tuple[float, int] | None = None

    # -- its own record on this PC ------------------------------------------------------------

    def _record_path(self) -> Path:
        return self.state_dir / RECORD

    def _read_record(self) -> dict[str, Any]:
        try:
            said = json.loads(self._record_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return said if isinstance(said, dict) else {}

    def _write_record(self) -> None:
        with self._lock:
            said = {"what": "What the keeper has put on the NAS archive and verified, and what it refused "
                            "(block 34, section 12).  Its manifest on the archive says the same.",
                    "root": str(self.root), "kept": dict(self.kept), "refused": dict(self.refused),
                    "unverified": sorted(self.unverified), "held_at": dict(self.held_at)}
        try:
            write_json_atomically(self._record_path(), said)
        except OSError as exc:
            self.log.warning("the keeper could not write its record %s", fields(error=str(exc)))

    # -- one part ------------------------------------------------------------------------------

    def publish(self, part: Any, *, listing: list[tuple[Path, str]] | None = None) -> PartState:
        """Keep what changed of this part's files; raises OSError when the NAS does not answer."""
        started = time.monotonic()
        state = self.parts.setdefault(part.name, PartState())
        listing = part.files() if listing is None else listing
        pending: list[tuple[int, str, Path, int]] = []
        total = 0
        for source, rel in listing:
            if not publishable(source):
                continue
            try:
                stat = source.stat()
            except OSError:
                continue
            total += stat.st_size
            was = self.kept.get(rel)
            if was is not None and was.get("size") == stat.st_size and was.get("source_mtime") == stat.st_mtime_ns \
                    and rel not in self.unverified:
                continue
            refused = self.refused.get(rel)
            if refused is not None and refused.get("source_size") == stat.st_size \
                    and refused.get("source_mtime") == stat.st_mtime_ns:
                continue                                 # refused already, and nothing moved since
            pending.append((stat.st_mtime_ns, rel, source, stat.st_size))
        now = self.now().isoformat()
        with self._lock:
            self.pending[part.name] = len(pending)
            if pending:
                self.pending_since.setdefault(part.name, now)
            else:
                self.pending_since.pop(part.name, None)
                self.held_at[part.name] = now
        if not pending:
            state.state, state.published_at, state.files, state.bytes = "done", now, len(listing), total
            self._ended_waiting()
            return state
        # The files waiting longest first - what the NAS missed while it did not answer.
        pending.sort(key=lambda item: (item[0], item[1]))
        state.state, state.done, state.total = "keeping", 0, len(pending)
        kept_now = refused_now = 0
        for index, (_mtime, rel, source, _size) in enumerate(pending):
            if part.yields:
                while not self.may_go_on() and not self.stop.is_set():
                    time.sleep(1.0)
            if self.stop.is_set():
                break
            said = self._keep_one(source, rel)
            kept_now += said == KEPT
            refused_now += said == REFUSED_NOW
            state.done = index + 1
        self._write_record()
        if kept_now or refused_now:
            self.write_manifest()
        now = self.now().isoformat()
        with self._lock:
            left = sum(1 for _m, rel, _s, _z in pending if rel in self.unverified)
            self.pending[part.name] = left
            if not left and state.done >= state.total:
                self.pending_since.pop(part.name, None)
                self.held_at[part.name] = now
        state.state, state.published_at = "done", now
        state.files, state.bytes, state.copied = len(listing), total, kept_now
        state.seconds = round(time.monotonic() - started, 1)
        self._ended_waiting(kept_now)
        return state

    def _keep_one(self, source: Path, rel: str) -> str:
        """One file onto the archive, verified - or refused when it is shorter than the copy there.  Says which:
        KEPT, REFUSED_NOW (a refusal said for the first time), REFUSED, UNVERIFIED or GONE."""
        try:
            stat = source.stat()
        except OSError:
            return GONE
        target = self.root / rel

        def put(_: str) -> tuple[str, int, str, int, int | None]:
            there = target.stat().st_size if target.is_file() else None
            if there is not None and stat.st_size < there:
                return "", -1, "", -1, there              # shorter than the copy there: not even read
            target.parent.mkdir(parents=True, exist_ok=True)
            landing = target.with_name(target.name + LANDING)
            digest, size = _copy_hashing(source, landing)
            if there is not None and size < there:
                landing.unlink(missing_ok=True)          # never a shorter copy in its place
                return digest, size, "", -1, there
            replace_patiently(landing, target, tries=4, seconds=2.0)
            back, back_size = hashed(target)
            return digest, size, back, back_size, there

        digest, size, back, back_size, there = nas.look(
            target, put, seconds=FILE_SECONDS + stat.st_size / SLOWEST_BYTES_PER_SECOND)
        if back_size < 0:
            return REFUSED_NOW if self._refuse(rel, stat, int(there or 0)) else REFUSED
        if (back, back_size) != (digest, size):
            with self._lock:
                first = rel not in self.unverified
                self.unverified.add(rel)
            if first:
                self.log.warning("the keeper's copy did not verify %s", fields(
                    file=rel, read=f"{size} bytes {digest[:12]}", on_the_nas=f"{back_size} bytes {back[:12]}",
                    note="copied again at the next round"))
            return UNVERIFIED
        with self._lock:
            self.kept[rel] = {"size": size, "sha256": digest, "source_mtime": stat.st_mtime_ns,
                              "verified_at": self.now().isoformat()}
            self.unverified.discard(rel)
            self.refused.pop(rel, None)
        return KEPT

    def _refuse(self, rel: str, stat: os.stat_result, on_nas: int) -> bool:
        """Kept in the record and said once; True the first time."""
        with self._lock:
            first = rel not in self.refused
            self.refused[rel] = {"source_size": stat.st_size, "source_mtime": stat.st_mtime_ns, "on_the_nas": on_nas,
                                 "at": self.now().isoformat()}
        if first:
            self.log.warning("the keeper refused a shorter copy %s", fields(
                file=rel, source=f"{stat.st_size} bytes", on_the_nas=f"{on_nas} bytes",
                note="nothing on the NAS archive is ever shortened"))
        return first

    # -- the manifest on the archive -------------------------------------------------------------

    def manifest(self) -> dict[str, Any]:
        with self._lock:
            files = {rel: dict(said) for rel, said in sorted(self.kept.items())}
            refused = {rel: dict(said) for rel, said in sorted(self.refused.items())}
        return {"what": "Every record file Compass cannot make again, kept on the NAS for ever: its size, its "
                        "sha256, the source's time on DEDICATED-PC and when its copy was verified (block 34, section "
                        "12).  Nothing here is ever removed or shortened; a shorter source is refused, under "
                        "\"refused\".",
                "written_at": self.now().isoformat(), "kinds": {kind: sum(1 for rel in files if kind_of(rel) == kind)
                                                                for kind in KINDS},
                "files": files, "refused": refused}

    def write_manifest(self) -> None:
        said = self.manifest()
        nas.look(self.root, lambda p: write_json_atomically(Path(p) / MANIFEST, said), seconds=FILE_SECONDS)

    # -- waiting, and the words -------------------------------------------------------------------

    def waiting(self, exc: BaseException) -> None:
        with self._lock:
            first = self.waiting_since is None
            if first:
                self.waiting_since = self.now().isoformat()
            self.waiting_reason = str(exc) or exc.__class__.__name__
            self._catching_up = None
        if first:
            self.log.warning("the NAS archive does not answer: the keeper waits %s", fields(
                to=str(self.root), reason=self.waiting_reason,
                note="the sweeps go on; every record waits on this PC and goes when the NAS answers"))

    def _ended_waiting(self, kept: int = 0) -> None:
        with self._lock:
            since = self.waiting_since
            if since is None:
                return
            self.waiting_since, self.waiting_reason = None, ""
        self.log.info("the NAS archive answers again %s", fields(
            waited_since=_clock(since), kept_now=kept, note="the records that waited go first"))

    def waiting_files(self) -> int:
        with self._lock:
            return sum(self.pending.values())

    def words(self) -> str:
        """The health sentence: "the NAS holds every record up to 17:05", or "3 files waiting for the NAS since
        17:05" - and what was refused."""
        from .everywhere import KEEPER_HOLDS, KEEPER_NOT_YET, KEEPER_REFUSED, KEEPER_WAITING
        from .words import counted

        with self._lock:
            waiting = sum(self.pending.values())
            since = self.waiting_since or (min(self.pending_since.values()) if self.pending_since else None)
            held = min(self.held_at.values()) if self.held_at else None
            refused = sorted(self.refused)
        if self.waiting_since or waiting:
            said = KEEPER_WAITING.format(files=counted(waiting, "file"), clock=_clock(since))
        elif held:
            said = KEEPER_HOLDS.format(clock=_clock(held))
        else:
            said = KEEPER_NOT_YET
        if refused:
            said += " · " + KEEPER_REFUSED.format(files=counted(len(refused), "file"), names=", ".join(refused[:2])
                                                  + (" ..." if len(refused) > 2 else ""))
        return said

    def to_health(self) -> dict[str, Any]:
        with self._lock:
            kept = len(self.kept)
            kept_bytes = sum(int(said.get("size") or 0) for said in self.kept.values())
            refused = {rel: dict(said) for rel, said in self.refused.items()}
            parts = {name: state.to_dict() for name, state in self.parts.items()}
        return {"words": self.words(), "to": str(self.root), "waiting_since": self.waiting_since,
                "waiting_reason": self.waiting_reason or None, "waiting_files": self.waiting_files(),
                "kept": kept, "kept_bytes": kept_bytes, "refused": refused, "unverified": sorted(self.unverified),
                "parts": parts}


# -- what the manifest says, for `compass check` --------------------------------------------------

def measure(settings: Any) -> dict[str, int]:
    """The manifest on the archive against this PC and the archive itself: "every kind present" (1 while every
    kind with a file on this PC has its files in the manifest) and "no archive file shorter than its source" (1
    while every file the manifest names is on the archive at least as long as the source it was verified
    against), with how many files and bytes it names.  Empty while there is no manifest to read."""
    root = str(getattr(settings.storage, "keeper_directory", "") or "").strip()
    if not root:
        return {}
    try:
        said = json.loads(shared.read_text(Path(root) / MANIFEST))
    except (OSError, ValueError):
        return {}
    files = said.get("files") or {}
    present = {kind_of(rel) for rel in files}
    wanted = {kind_of(rel) for _source, rel in listing_of(settings)}

    def sizes(folder: str) -> dict[str, int]:
        found: dict[str, int] = {}
        for base, _dirs, names in os.walk(folder):
            for name in names:
                path = Path(base) / name
                try:
                    found[path.relative_to(folder).as_posix()] = path.stat().st_size
                except OSError:
                    continue
        return found

    try:
        on_the_nas = nas.look(Path(root), sizes, seconds=FILE_SECONDS)
    except OSError:
        return {}
    shorter = [rel for rel, kept in files.items() if on_the_nas.get(rel, -1) < int(kept.get("size") or 0)]
    return {"every kind present": int(wanted <= present), "no archive file shorter than its source": int(not shorter),
            "files": len(files), "bytes": sum(int(k.get("size") or 0) for k in files.values()), "kinds": len(present)}


def listing_of(settings: Any) -> list[tuple[Path, str]]:
    """Every file the keeper holds on this PC, with its path on the archive (``published_parts.keeper_parts``)."""
    from .published_parts import keeper_listings

    found: list[tuple[Path, str]] = []
    for listing in keeper_listings(settings).values():
        found += listing()
    return found


__all__ = ["Keeper", "KINDS", "MANIFEST", "measure", "listing_of", "kind_of", "hashed", "KEPT", "REFUSED",
           "REFUSED_NOW", "UNVERIFIED", "GONE"]
