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

His own three files are kept another way (block 35, section 2; the check of 5583e8a, Finding 1): they get
SHORTER BY DESIGN - a deleted trail becomes a small note, and the notes go after 30 days - so the "never shorter"
rule refused every copy after his first delete, and his changes never reached the NAS.  Every change of one lands
on the archive as a NEW DATED FILE beside the others, ``<archive>/own/<name>.<UTC stamp>.json``: written beside,
renamed in, read back, listed in the manifest; nothing of that kind is ever refused or overwritten, and the newest
dated copy is the current one (``newest_copy``).  The records that only grow keep the rule as it was.

The keeper's list is read from the NAS (block 35, section 3; the check of 5583e8a, Finding 2): at its first
round, before anything is written there, the manifest on the archive is read, and when this PC's record is
missing, unreadable or names fewer files, the archive's list becomes the record - so a lost record neither
copies every file again nor forgets a refusal.  The manifest there is never written with fewer files than it
names: such a write is refused, said once, and the next round writes the full list.

Nothing reads the archive in this block: the viewers read the mirror, which stays as it is.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable

from gw2api.observability import fields
from gw2api.storage import replace_patiently, write_json_atomically

from . import nas, shared
from .publish import FILE_SECONDS, LANDING, ONLY_UNDER_ENV, PartState, PublishRefused, _inside, publishable

#: The keeper's manifest, at the archive's root.
MANIFEST = "keeper.json"
#: Its own record on this PC, in the recorder's state folder: what it has kept, and what it refused.
RECORD = "keeper.json"
#: The kinds it keeps, by the first part of their name on the archive - what the manifest must hold.
#: places: the overlay's places files of the PCs he plays on, kept from the NAS where their windows send them
#: (overlay 3, section 6: a file kept, not a record kind - compass.overlay_places).  markers: his Blish HUD marker
#: packs, carried whole from the PCs he plays on (block 44, section 2(b): files on a whole-file road, not a record).
KINDS = ("positions", "positions/own", "positions/game-sessions", "drops", "karma", "own", "market/account",
         "market/holdings", "market/exchange", "market/transactions", "places", "markers")
#: The kinds kept as dated copies, one new file per change, never refused, never overwritten (block 35,
#: section 2): his own three files, which get shorter by design; and his marker packs (block 44, section 2(b)),
#: rewritten whole by Blish's updater - a newer version may be shorter.
DATED_KINDS = ("own", "markers")
#: The UTC stamp in a dated copy's name - it sorts as it reads: own/trails.20260930T031500Z.json.
DATED_STAMP = "%Y%m%dT%H%M%SZ"
_DATED = re.compile(r"^(?P<stem>.+)\.(?P<stamp>\d{8}T\d{6}Z)(?P<suffix>\.[^./]+)?$")
#: What one file's turn came to (SAME: a dated kind's file whose time moved with the same bytes - nothing new).
KEPT, REFUSED_NOW, REFUSED, UNVERIFIED, GONE, SAME = "kept", "refused now", "refused", "unverified", "gone", "same"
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


def dated(rel: str) -> bool:
    """Whether a file of this path on the archive is kept as dated copies (his own three files)."""
    return kind_of(rel) in DATED_KINDS


def dated_name(rel: str, at: _dt.datetime) -> str:
    """own/trails.json changed at 30 Sep 03:15:00 UTC -> own/trails.20260930T031500Z.json."""
    folder, _, name = rel.rpartition("/")
    stem, dot, suffix = name.rpartition(".")
    if not dot:
        stem, suffix = name, ""
    stamp = at.astimezone(_dt.timezone.utc).strftime(DATED_STAMP)
    stamped = f"{stem}.{stamp}" + (f".{suffix}" if suffix else "")
    return f"{folder}/{stamped}" if folder else stamped


def dated_of(name: str) -> tuple[str, str] | None:
    """A dated copy's name -> (the file's own path on the archive, its stamp); None for any other name."""
    folder, _, base = name.rpartition("/")
    found = _DATED.match(base)
    if found is None:
        return None
    rel = found.group("stem") + (found.group("suffix") or "")
    return (f"{folder}/{rel}" if folder else rel), found.group("stamp")


def newest_copy(root: str | Path, rel: str) -> Path | None:
    """The current copy on the archive of one of his own files (``own/trails.json``): its newest dated copy, or -
    before its first change since block 35 - the one copy block 34 kept under the plain name; None when neither
    is there.  A reader of the archive takes this one."""
    folder = Path(root) / Path(rel).parent
    prefix = "" if Path(rel).parent == Path(".") else Path(rel).parent.as_posix() + "/"
    best: tuple[str, Path] | None = None
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for name in names:
        said = dated_of(prefix + name)
        if said is not None and said[0] == rel and (best is None or said[1] > best[0]):
            best = (said[1], folder / name)
    if best is not None:
        return best[1]
    plain = Path(root) / rel
    return plain if plain.is_file() else None


def _hash_shared(path: Path) -> tuple[str, int]:
    """(sha256, size) of a file somebody else may be saving over, read in pieces."""
    digest, size = hashlib.sha256(), 0
    with shared.open_shared(path) as handle:
        while True:
            chunk = handle.read(CHUNK)
            if not chunk:
                return digest.hexdigest(), size
            digest.update(chunk)
            size += len(chunk)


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
        if self.record_was == "of another archive":
            self.log.info("the keeper's record on this PC names another archive %s", fields(
                this_archive=str(self.root), note="its list is read from this archive's own manifest"))
        #: What is kept, by its path on the archive: size, sha256, the source's time (ns), when verified.
        self.kept: dict[str, dict[str, Any]] = dict(said.get("kept") or {})
        #: What was refused - a source shorter than the copy already there - by its path on the archive.  Never
        #: one of his own files: those are kept as dated copies (block 35, section 2), and a refusal block 34's
        #: code wrote down for one is let go - its next change lands as a dated copy.
        self.refused: dict[str, dict[str, Any]] = {rel: entry for rel, entry in dict(said.get("refused") or {}).items()
                                                   if not dated(rel)}
        #: His own files' newest dated copy on the archive, by the file's own path there (own/trails.json ->
        #: own/trails.20260930T031500Z.json) - read from what is kept, so a record read again says it too.
        self.dated: dict[str, str] = {}
        for name, entry in self.kept.items():
            self._note_dated(name, entry)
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
        #: The list on the archive (block 35, section 3): read once, at the first round, before anything is
        #: written there; how many files the manifest there names (None until read); whether a short write was
        #: refused and said (once), so the next round writes the full list whether or not it kept anything.
        self._nas_list_read = False
        self._on_the_nas: int | None = None
        self._manifest_mark: tuple[int, int] | None = None
        self._short_write_said = False
        self._manifest_owed = False
        #: The parts the recorder hands it (``expects``), and those that have had their first round since this
        #: keeper began (block 37, section 4; the check of f5bae75, Finding 4): until every one has, its sentence
        #: never says the NAS holds every record.  4 s after a recorder started, with 36 files kept and the market
        #: part (6,100 files) not begun, the health row said "the NAS holds every record up to 13:57".
        self.expected: tuple[str, ...] = ()
        self.first_rounds: set[str] = set()

    def expects(self, names: Iterable[str]) -> None:
        """The parts it will be handed, by name: every part of the recorder's publish on the keeper's lane."""
        with self._lock:
            self.expected = tuple(dict.fromkeys(str(name) for name in names))

    def first_round(self) -> tuple[int, int] | None:
        """(parts done, parts) while its first round goes on; None once every part it expects has had one - and
        for a keeper never told its parts."""
        with self._lock:
            if not self.expected:
                return None
            done = sum(1 for name in self.expected if name in self.first_rounds)
            return None if done >= len(self.expected) else (done, len(self.expected))

    def _note_dated(self, name: str, entry: dict[str, Any]) -> None:
        """Remember a kept dated copy as its file's newest when it is newer than the one known."""
        of = str(entry.get("of") or "")
        said = dated_of(name)
        if not of or said is None or said[0] != of:
            return
        known = self.dated.get(of)
        if known is None or dated_of(known)[1] < said[1]:
            self.dated[of] = name

    def _newest_kept(self, rel: str) -> dict[str, Any] | None:
        """What a change of one of his own files is measured against: the entry of its newest dated copy, or the
        one copy block 34 kept under the plain name before the dated copies began."""
        name = self.dated.get(rel)
        if name is not None and name in self.kept:
            return self.kept[name]
        return self.kept.get(rel)

    # -- its own record on this PC ------------------------------------------------------------

    def _record_path(self) -> Path:
        return self.state_dir / RECORD

    def _read_record(self) -> dict[str, Any]:
        """Its record on this PC; ``record_was`` says "read", "missing", "unreadable" or "of another archive".
        A record that names another archive is not this archive's list (block 35, section 3): trusted, it would
        say every file is kept on an archive that has never seen one - a copied state folder did exactly that
        to a scratch recorder, and so would a keeper folder moved in the settings."""
        try:
            said = json.loads(self._record_path().read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.record_was = "missing"
            return {}
        except (OSError, ValueError):
            self.record_was = "unreadable"
            return {}
        if not isinstance(said, dict):
            self.record_was = "unreadable"
            return {}
        root = str(said.get("root") or "")
        if root and os.path.normcase(os.path.abspath(root)) != os.path.normcase(os.path.abspath(str(self.root))):
            self.record_was = "of another archive"
            return {}
        self.record_was = "read"
        return said

    # -- the list on the archive (block 35, section 3) -------------------------------------------

    @staticmethod
    def _mark_of(path: Path) -> tuple[int, int] | None:
        try:
            stat = path.stat()
        except FileNotFoundError:
            return None
        return stat.st_size, stat.st_mtime_ns

    def _read_manifest(self) -> dict[str, Any] | None:
        """The manifest on the archive, or None when there is none yet (or it does not read); OSError when the NAS
        does not answer.  Remembers how many files it names and its size and time, so a later write knows the
        list there without reading it again while nobody else has written it."""
        def read(root: str) -> Any:
            path = Path(root) / MANIFEST
            mark = self._mark_of(path)
            if mark is None:
                return None, None
            try:
                return json.loads(shared.read_text(path)), mark
            except ValueError as exc:
                return exc, mark

        said, mark = nas.look(self.root, read, seconds=FILE_SECONDS)
        if isinstance(said, ValueError):
            self.log.warning("the keeper's manifest on the NAS archive does not read %s", fields(
                file=str(self.root / MANIFEST), error=str(said), note="nothing on the archive is changed for it"))
            said = None
        said = said if isinstance(said, dict) else None
        self._on_the_nas = len(said.get("files") or {}) if said is not None else 0
        self._manifest_mark = mark
        return said

    def _files_there(self) -> int:
        """How many files the manifest on the archive names now: the count this keeper read or wrote while the
        file is as it left it, read again when anything else has written it since."""
        mark = nas.look(self.root, lambda root: self._mark_of(Path(root) / MANIFEST), seconds=FILE_SECONDS)
        if mark is None:
            self._on_the_nas, self._manifest_mark = 0, None
            return 0
        if mark == self._manifest_mark and self._on_the_nas is not None:
            return self._on_the_nas
        self._read_manifest()
        return self._on_the_nas or 0

    def _take_the_nas_list(self, said: dict[str, Any], *, newer_too: bool) -> tuple[int, int]:
        """The archive's list into the record: every file it names that the record lacks - and, with
        ``newer_too`` (a record lost or behind), every file the record holds from an older verify - and every
        refusal it names that the record lacks (never one of his own files - section 2).  Answers (files taken,
        refusals taken)."""
        files = said.get("files") if isinstance(said.get("files"), dict) else {}
        refused = said.get("refused") if isinstance(said.get("refused"), dict) else {}
        took_files = took_refused = 0
        with self._lock:
            for rel, entry in files.items():
                if not isinstance(entry, dict):
                    continue
                mine = self.kept.get(rel)
                if mine is None or (newer_too and str(mine.get("verified_at") or "") < str(entry.get("verified_at") or "")):
                    self.kept[rel] = dict(entry)
                    self._note_dated(rel, self.kept[rel])
                    took_files += 1
            for rel, entry in refused.items():
                if isinstance(entry, dict) and not dated(rel) and rel not in self.refused:
                    self.refused[rel] = dict(entry)
                    took_refused += 1
        return took_files, took_refused

    def _from_the_nas(self) -> None:
        """At the first round, before anything is written there: the list on the archive.  When this PC's record
        is missing, unreadable or names fewer files than the manifest there, the manifest's list becomes the
        record (block 35, section 3; the check of 5583e8a, Finding 2: with the record lost, the manifest on the
        NAS dropped from 11,626 files to 25 for 2.7 minutes and forgot every refused file for good).  Raises
        OSError when the NAS does not answer: the part waits, and nothing is written."""
        if self._nas_list_read:
            return
        said = self._read_manifest()
        self._nas_list_read = True
        if said is None:
            return
        files = said.get("files") if isinstance(said.get("files"), dict) else {}
        held = len(self.kept)
        if self.record_was == "read" and held >= len(files):
            return
        took_files, took_refused = self._take_the_nas_list(said, newer_too=True)
        self.log.info("the keeper read its list from the NAS archive %s", fields(
            record_on_this_pc=self.record_was if self.record_was != "read" else f"{held} files",
            files_there=len(files), taken=took_files, refused_taken=took_refused,
            note="the list on the NAS is never written shorter"))
        self._write_record()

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
        self._from_the_nas()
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
            was = self._newest_kept(rel) if dated(rel) else self.kept.get(rel)
            if was is not None and was.get("size") == stat.st_size and was.get("source_mtime") == stat.st_mtime_ns \
                    and rel not in self.unverified:
                continue
            if dated(rel):
                pending.append((stat.st_mtime_ns, rel, source, stat.st_size))
                continue                                 # his own files: never refused (block 35, section 2)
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
            if self._manifest_owed:
                self.write_manifest()                  # a short write was refused: the full list now
            state.state, state.published_at, state.files, state.bytes = "done", now, len(listing), total
            with self._lock:
                self.first_rounds.add(part.name)
            self._ended_waiting()
            return state
        # The files waiting longest first - what the NAS missed while it did not answer.
        pending.sort(key=lambda item: (item[0], item[1]))
        state.state, state.done, state.total = "keeping", 0, len(pending)
        kept_now = refused_now = same_now = 0
        for index, (_mtime, rel, source, _size) in enumerate(pending):
            if part.yields:
                while not self.may_go_on() and not self.stop.is_set():
                    time.sleep(1.0)
            if self.stop.is_set():
                break
            said = self._keep_one(source, rel)
            kept_now += said == KEPT
            refused_now += said == REFUSED_NOW
            same_now += said == SAME
            state.done = index + 1
        self._write_record()
        if kept_now or refused_now or same_now or self._manifest_owed:
            self.write_manifest()
        now = self.now().isoformat()
        with self._lock:
            left = sum(1 for _m, rel, _s, _z in pending if rel in self.unverified)
            self.pending[part.name] = left
            if not left and state.done >= state.total:
                self.pending_since.pop(part.name, None)
                self.held_at[part.name] = now
            if state.done >= state.total:
                self.first_rounds.add(part.name)       # every file of it looked at: its round is over
        state.state, state.published_at = "done", now
        state.files, state.bytes, state.copied = len(listing), total, kept_now
        state.seconds = round(time.monotonic() - started, 1)
        self._ended_waiting(kept_now)
        return state

    def _keep_one(self, source: Path, rel: str) -> str:
        """One file onto the archive, verified - or refused when it is shorter than the copy there.  Says which:
        KEPT, REFUSED_NOW (a refusal said for the first time), REFUSED, UNVERIFIED or GONE; his own files go
        to ``_keep_dated`` (KEPT, SAME, UNVERIFIED or GONE - never refused)."""
        if dated(rel):
            return self._keep_dated(source, rel)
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

    def _keep_dated(self, source: Path, rel: str) -> str:
        """One of his own files onto the archive as a NEW DATED COPY beside the others (block 35, section 2):
        own/trails.json changed at 03:15:00 UTC lands as own/trails.20260930T031500Z.json - written beside,
        renamed in, read back - and becomes the newest.  Never refused, never over another file: a name
        already on the archive (a second change in the same second) takes the next free second.  The same
        bytes under a new time are nothing new to keep (SAME)."""
        try:
            stat = source.stat()
            digest, size = _hash_shared(source)
        except OSError:
            return GONE
        was = self._newest_kept(rel)
        if was is not None and was.get("sha256") == digest and was.get("size") == size and rel not in self.unverified:
            with self._lock:
                was["source_mtime"] = stat.st_mtime_ns
            return SAME
        at = self.now()

        def put(_: str) -> tuple[str, str, int, str, int]:
            moment = at
            name = dated_name(rel, moment)
            while (self.root / name).exists() or (self.root / (name + LANDING)).exists():
                moment += _dt.timedelta(seconds=1)
                name = dated_name(rel, moment)
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            landing = target.with_name(target.name + LANDING)
            copied, copied_size = _copy_hashing(source, landing)
            replace_patiently(landing, target, tries=4, seconds=2.0)
            back, back_size = hashed(target)
            return name, copied, copied_size, back, back_size

        name, copied, copied_size, back, back_size = nas.look(
            self.root, put, seconds=FILE_SECONDS + stat.st_size / SLOWEST_BYTES_PER_SECOND)
        if (back, back_size) != (copied, copied_size):
            with self._lock:
                first = rel not in self.unverified
                self.unverified.add(rel)
            if first:
                self.log.warning("the keeper's copy did not verify %s", fields(
                    file=name, read=f"{copied_size} bytes {copied[:12]}", on_the_nas=f"{back_size} bytes {back[:12]}",
                    note="a new dated copy is written at the next round"))
            return UNVERIFIED
        entry = {"size": copied_size, "sha256": copied, "source_mtime": stat.st_mtime_ns,
                 "verified_at": self.now().isoformat(), "of": rel}
        with self._lock:
            self.kept[name] = entry
            self.unverified.discard(rel)
            self.refused.pop(rel, None)
            self._note_dated(name, entry)
        self.log.info("the keeper kept a dated copy %s", fields(file=rel, kept_as=name, size=f"{copied_size} bytes",
                                                                note="the copies before it stay as they are"))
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
                        "\"refused\".  His own three files (own/) are kept as dated copies, one new file per change, "
                        "never refused - \"of\" names the file a dated copy is of, and the newest is the current "
                        "one (block 35, section 2).",
                "written_at": self.now().isoformat(), "kinds": {kind: sum(1 for rel in files if kind_of(rel) == kind)
                                                                for kind in KINDS},
                "files": files, "refused": refused}

    def write_manifest(self) -> None:
        """The manifest on the archive - never with fewer files than the one already there (block 35, section 3):
        such a write is refused and said once, the archive's list is taken into the record, and the next round
        writes the full list."""
        self._from_the_nas()
        there = self._files_there()
        said = self.manifest()
        count = len(said["files"])
        if count < there:
            if not self._short_write_said:
                self._short_write_said = True
                self.log.warning("the keeper refused to write a shorter list %s", fields(
                    files=count, on_the_nas=there,
                    note="the list on the NAS is never written shorter; the next round writes the full list"))
            fresh = self._read_manifest()
            if fresh is not None:
                self._take_the_nas_list(fresh, newer_too=False)
                self._write_record()
            self._manifest_owed = True
            return

        def write(root: str) -> tuple[int, int] | None:
            write_json_atomically(Path(root) / MANIFEST, said)
            return self._mark_of(Path(root) / MANIFEST)

        self._manifest_mark = nas.look(self.root, write, seconds=FILE_SECONDS)
        self._on_the_nas = count
        self._manifest_owed = False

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
        17:05" - and what was refused.  While its first round goes on: "The keeper's first round: 1 of 5 parts
        done." (block 37, section 4), or before any part of it has begun "the keeper has not been to the NAS yet";
        a NAS that does not answer is said as ever."""
        from .everywhere import KEEPER_FIRST_ROUND, KEEPER_HOLDS, KEEPER_NOT_YET, KEEPER_REFUSED, KEEPER_WAITING
        from .words import counted

        with self._lock:
            waiting = sum(self.pending.values())
            since = self.waiting_since or (min(self.pending_since.values()) if self.pending_since else None)
            held = min(self.held_at.values()) if self.held_at else None
            refused = sorted(self.refused)
            begun = bool(self.parts)
        first = self.first_round()
        if self.waiting_since:
            said = KEEPER_WAITING.format(files=counted(waiting, "file"), clock=_clock(since))
        elif first is not None:
            said = KEEPER_FIRST_ROUND.format(done=first[0], parts=first[1]) if begun else KEEPER_NOT_YET
        elif waiting:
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
        first = self.first_round()
        return {"words": self.words(), "to": str(self.root), "waiting_since": self.waiting_since,
                "waiting_reason": self.waiting_reason or None, "waiting_files": self.waiting_files(),
                "kept": kept, "kept_bytes": kept_bytes, "refused": refused, "unverified": sorted(self.unverified),
                "parts": parts,
                # While the first round goes on (block 37, section 4): how far it is, for the health row's colour.
                "first_round": {"done": first[0], "parts": first[1]} if first is not None else None}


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
           "REFUSED_NOW", "UNVERIFIED", "GONE", "SAME", "DATED_KINDS", "dated", "dated_name", "dated_of",
           "newest_copy"]
