"""The archive's room on DEDICATED-PC: raw books older than seven days move to the NAS.

The owner's decision of 16 September.  The archive was 7.6 GB after seven days
and grows about 1.2 GB a day - the full order book every hour (470 MB a day), the
held items' book every five minutes (635 MB) and prices (117 MB).  The screens
read the folded price series and the newest book; the raw books are the fold's
input and the history he keeps, and they must not take DEDICATED-PC's room.

So every hour, between sweeps and never inside one, the recorder moves each whole
day folder of listings, listings-watch and prices that is more than seven days old
to ``storage.nas_directory``:

* every file is copied, and the copy's size and SHA-256 are checked against the
  original before anything is removed;
* the folder on this PC is removed only once every file in it has a verified
  copy - a copy that does not match is thrown away and the day stays here;
* when the NAS does not answer nothing is removed, and the health file says
  "archive: 2 days waiting for the NAS since 10:12".

A move, never a deletion: ``storage.retention_days`` stays empty and
``storage.allow_delete`` stays off.  The folded series, the gap database and the
account files stay on this PC.  The NAS is never touched while no day is old
enough to move.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import os
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Iterable

from gw2api.observability import fields
from gw2api.storage import replace_patiently

from . import nas
from .archive import human_bytes

#: The kinds that move: the raw books and prices.  Holdings, account,
#: transactions and exchange are small and stay.
MOVED_KINDS = ("listings", "listings-watch", "prices")
#: Days a day folder stays on this PC.  A day moves when it is more than this old.
KEEP_DAYS = 7
#: How often the recorder looks for a day to move.
EVERY_SECONDS = 3600.0
#: How long one file's copy or check may take before the NAS counts as not answering.
FILE_SECONDS = 180.0
#: The record of what moved and what waits, beside the recorder's other state.
RECORD_FILENAME = "archive-moves.json"
#: What a copy is called until it has been checked.
MOVING_SUFFIX = ".moving"


def _day(name: str) -> _dt.date | None:
    try:
        return _dt.date.fromisoformat(name)
    except ValueError:
        return None


def size_and_hash(path: str | os.PathLike[str]) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def day_and_month(day: str) -> str:
    """"10 September" for "2026-09-10"."""
    parsed = _day(day)
    return f"{parsed.day} {parsed:%B}" if parsed else day


class NotVerified(OSError):
    """A copy whose size or hash does not match its original."""


class ArchiveMover:
    """Moves whole day folders older than seven days from the archive to the NAS."""

    def __init__(self, archive_root: str | Path, nas_root: str | Path, state_dir: str | Path, *,
                 log: Any, now: Callable[[], _dt.datetime],
                 may_go_on: Callable[[], bool] = lambda: True,
                 unfolded: Callable[[Path], list[str]] | None = None,
                 unfolded_books: Callable[[Path], list[str]] | None = None,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self.archive_root = Path(archive_root)
        self.nas_root = Path(nas_root)
        self.record_path = Path(state_dir) / RECORD_FILENAME
        self.log = log
        self.now = now
        #: Asked before every file: False when a sweep is due, and the move stops there.
        self.may_go_on = may_go_on
        #: For a prices day: the whole snapshots in it the series has not folded yet.
        self.unfolded = unfolded
        #: ...and for a listings day: the full books of it the fold has not folded
        #: (block 15, section 2): a day that left with a pair unfolded would leave
        #: its points out for good.
        self.unfolded_books = unfolded_books
        self.monotonic = monotonic
        self.last_look: float | None = None
        self.local_days = 0
        self.local_bytes = 0
        self._counted = False
        self.record = self._load()

    # ------------------------------------------------------------ the record --

    def _load(self) -> dict[str, Any]:
        from .wholefile import read_whole

        found = read_whole(self.record_path, what="the archive move record", log=self.log)
        data = found.data if isinstance(found.data, dict) else {}
        return {"moved": dict(data.get("moved") or {}), "waiting": data.get("waiting")}

    def _save(self) -> None:
        from .wholefile import save_whole

        save_whole(self.record_path, self.record, log=self.log)

    # ---------------------------------------------------------- what is here --

    def local_folders(self) -> list[tuple[str, Path]]:
        folders = []
        for kind in MOVED_KINDS:
            root = self.archive_root / kind
            try:
                if not root.is_dir():
                    continue
                folders += [(kind, day) for day in sorted(root.iterdir()) if day.is_dir() and _day(day.name)]
            except OSError:
                # A folder this program cannot list is said by the write faults;
                # it is never why the health file goes unwritten.
                continue
        return folders

    def count_local(self) -> None:
        days: set[str] = set()
        total = 0
        for _, folder in self.local_folders():
            days.add(folder.name)
            try:
                for path in folder.rglob("*"):
                    try:
                        if path.is_file():
                            total += path.stat().st_size
                    except OSError:
                        continue
            except OSError:
                continue
        self.local_days, self.local_bytes = len(days), total
        self._counted = True

    def due(self) -> list[tuple[str, Path]]:
        """Every day folder more than seven days old, oldest first."""
        today = self.now().astimezone(_dt.timezone.utc).date()
        found = [(kind, folder) for kind, folder in self.local_folders()
                 if (today - _day(folder.name)).days > KEEP_DAYS]
        return sorted(found, key=lambda pair: (pair[1].name, MOVED_KINDS.index(pair[0])))

    # --------------------------------------------------------------- moving --

    def look(self, *, force: bool = False) -> dict[str, Any]:
        """Once an hour, between sweeps: move what is due.  Returns what it did."""
        if not force and self.last_look is not None and self.monotonic() - self.last_look < EVERY_SECONDS:
            return {"looked": False}
        self.last_look = self.monotonic()
        moved: list[str] = []
        try:
            due = self.due()
            if not due:
                if self.record.get("waiting"):
                    self.record["waiting"] = None
                    self._save()
                return {"looked": True, "moved": moved}
            try:
                nas.look(self.nas_root, lambda p: Path(p).mkdir(parents=True, exist_ok=True), seconds=30)
            except OSError as exc:
                self._waiting(due, exc)
                return {"looked": True, "moved": moved, "waiting": True}
            # The NAS answers: nothing is waiting for it any more, whatever is left.
            self.record["waiting"] = None
            for kind, folder in due:
                if not self.may_go_on():
                    # A sweep is due: it goes first, and the move carries on at the
                    # next gap between sweeps rather than an hour later.
                    self.last_look = None
                    self.log.info("archive move paused %s", fields(kind=kind, day=folder.name,
                                                                   note="a sweep is due; carries on after it"))
                    break
                waits = self._waits_for_the_fold(kind, folder)
                if waits:
                    continue
                try:
                    if self._move_day(kind, folder):
                        moved.append(f"{kind}/{folder.name}")
                    else:
                        self.last_look = None
                        break
                except NotVerified as exc:
                    self.log.warning("archive move refused %s", fields(
                        kind=kind, day=folder.name, reason=str(exc),
                        note="the copy did not match; nothing on this PC was removed"))
                except OSError as exc:
                    self._waiting(self.due(), exc)
                    return {"looked": True, "moved": moved, "waiting": True}
            self._save()
            return {"looked": True, "moved": moved}
        finally:
            self.count_local()

    def _fold_owes(self, kind: str, folder: Path) -> list[str]:
        if kind == "listings" and self.unfolded_books is not None:
            return self.unfolded_books(folder)
        if kind != "prices" or self.unfolded is None:
            return []
        try:
            return self.unfolded(folder)
        except Exception:                        # noqa: BLE001 - unknown is "not yet"
            return ["?"]

    def _waits_for_the_fold(self, kind: str, folder: Path) -> bool:
        owed = self._fold_owes(kind, folder)
        if owed:
            self.log.info("archive move waits %s", fields(
                kind=kind, day=folder.name, unfolded=len(owed),
                note="the price series has not folded every snapshot of this day yet"))
        return bool(owed)

    def _waiting(self, due: Iterable[tuple[str, Path]], exc: BaseException) -> None:
        days = sorted({folder.name for _, folder in due})
        waiting = self.record.get("waiting") or {}
        since = waiting.get("since") or self.now().isoformat()
        self.record["waiting"] = {"since": since, "days": len(days), "first_day": days[0] if days else None,
                                  "reason": str(exc) or exc.__class__.__name__}
        self.log.warning("archive move waiting %s", fields(
            days=len(days), to=str(self.nas_root), reason=str(exc) or exc.__class__.__name__,
            note="nothing on this PC was removed"))
        try:
            self._save()
        except OSError:
            pass

    def _move_day(self, kind: str, folder: Path) -> bool:
        """Copy, check, then remove one day folder.  False when a sweep came due part-way."""
        target = self.nas_root / kind / folder.name
        files = sorted(p for p in folder.rglob("*") if p.is_file())
        started = time.monotonic()
        total = 0
        hashes: list[str] = []
        for path in files:
            if not self.may_go_on():
                self.log.info("archive move paused %s", fields(
                    kind=kind, day=folder.name, note="a sweep is due; the copies made so far are kept "
                                                     "and checked again next time"))
                return False
            copy = target / path.relative_to(folder)
            size, digest = self._copy_verified(path, copy)
            total += size
            hashes.append(digest)
        # Every file has a checked copy: only now does this PC give its folder up.
        for path in files:
            path.unlink()
        shutil.rmtree(folder, ignore_errors=True)
        seconds = time.monotonic() - started
        summary = hashlib.sha256("".join(hashes).encode("ascii")).hexdigest()
        moved = self.record["moved"].setdefault(kind, {})
        moved[folder.name] = {"files": len(files), "bytes": total, "sha256_of_hashes": summary,
                              "moved_at": self.now().isoformat()}
        self.log.info("archive moved %s", fields(
            kind=kind, day=folder.name, files=len(files), size=human_bytes(total), to=str(target),
            seconds=round(seconds, 1), note="every file's size and sha256 checked before this PC's copy was removed"))
        return True

    def _copy_verified(self, source: Path, copy: Path) -> tuple[int, str]:
        size, digest = size_and_hash(source)

        def already_there(path: str) -> bool:
            return os.path.isfile(path) and os.path.getsize(path) == size and size_and_hash(path)[1] == digest

        if nas.look(copy, already_there, seconds=FILE_SECONDS):
            return size, digest
        moving = copy.with_name(copy.name + MOVING_SUFFIX)

        def put(path: str) -> None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, path)

        nas.look(moving, put, seconds=FILE_SECONDS)
        got_size, got_digest = nas.look(moving, size_and_hash, seconds=FILE_SECONDS)
        if (got_size, got_digest) != (size, digest):
            nas.look(moving, lambda p: os.remove(p), seconds=FILE_SECONDS)
            raise NotVerified(f"{source.name}: {size:,} bytes {digest[:12]} here, "
                              f"{got_size:,} bytes {got_digest[:12]} on the NAS")
        nas.look(moving, lambda p: replace_patiently(Path(p), copy, tries=4, seconds=2.0), seconds=FILE_SECONDS)
        return size, digest

    # ---------------------------------------------------------------- words --

    def nas_days(self) -> list[str]:
        return sorted({day for days in self.record["moved"].values() for day in days})

    def nas_bytes(self) -> int:
        return sum(int(info.get("bytes") or 0) for days in self.record["moved"].values() for info in days.values())

    def waiting_words(self) -> str:
        """"archive: 2 days waiting for the NAS since 10:12", or ""."""
        waiting = self.record.get("waiting")
        if not waiting:
            return ""
        from .screens.ages import clock

        days = int(waiting.get("days") or 0)
        return (f"archive: {days} day{'s' if days != 1 else ''} waiting for the NAS since "
                f"{clock(waiting.get('since')) or '?'}")

    def words(self) -> str:
        """"on this PC 7 days, 8.4 GB · on the NAS since 10 September", or the waiting sentence."""
        waiting = self.waiting_words()
        if waiting:
            return waiting
        here = f"on this PC {self.local_days} day{'s' if self.local_days != 1 else ''}, {human_bytes(self.local_bytes)}"
        moved = self.nas_days()
        return f"{here} · " + (f"on the NAS since {day_and_month(moved[0])}" if moved else "nothing moved yet")

    def to_health(self) -> dict[str, Any]:
        if not self._counted:
            self.count_local()
        return {"words": self.words(), "problem": bool(self.record.get("waiting")),
                "local_days": self.local_days, "local_bytes": self.local_bytes,
                "nas_directory": str(self.nas_root), "nas_days": len(self.nas_days()),
                "nas_bytes": self.nas_bytes(), "nas_since": (self.nas_days() or [None])[0],
                "waiting": self.record.get("waiting")}



__all__ = ["ArchiveMover", "MOVED_KINDS", "KEEP_DAYS", "EVERY_SECONDS", "RECORD_FILENAME", "NotVerified",
           "size_and_hash", "day_and_month"]
