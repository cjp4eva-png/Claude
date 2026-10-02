"""The archive diet: 14 days of raw books and prices on this PC, then gone.

The owner's decisions of 24 September 2026 (block 18, section 4): "14 days is
fine" and, for the seven days already on the NAS, "Keep them".  The market
archive took 1,240 MB a day; the screens read the newest book of each lane and
the folded series, and once a day is folded no screen reads its raw books again.

So every hour, between sweeps and never inside one, the recorder removes each
whole day folder of listings, listings-watch and prices on this PC whose day
(the folder's name, the UTC date) is more than ``storage.raw_days`` old - and,
for a listings day, only once the fold owes nothing in it (and, for a prices day,
once the price series has folded every snapshot of it).  The folder goes whole,
its files and then the folder, and what went is appended to
``state/market/archive-diet.json``.  The series, the index, holdings, account,
transactions and exchange stay for ever.  With the diet on, nothing moves to the
NAS any more and nothing on the NAS is touched: the days already there are his,
to delete by hand.

THE GUARD.  This is the first code in Compass that deletes recorded data, so
every folder is asked of :func:`refusal` right before it goes, and anything that
is not ``<storage.directory>/market/<listings|listings-watch|prices>/<YYYY-MM-DD>``
on this PC and older than the window is refused with one logged line and nothing
removed: today's folder and the last ``raw_days`` days; anything that is not a
day folder of the three kinds; a path on the NAS, in the published mirror or in
a viewer's local copy; a path on a network drive; a path through a link; any
path at all on a PC that only views; and, while ``COMPASS_PATHS_ONLY_UNDER`` is
set, anything outside the test folder.  The window's own reads (block 18,
section 5) clear their old day folders through the same :func:`refusal`.
"""

from __future__ import annotations

import datetime as _dt
import os
import time
from pathlib import Path
from typing import Any, Callable, Iterable

from gw2api.observability import fields

from .archive import human_bytes
from .archive_move import EVERY_SECONDS, MOVED_KINDS, day_and_month

#: The kinds whose old days go: the raw books and prices.
RAW_KINDS = MOVED_KINDS
#: The record of what went and what waits, beside the recorder's other state.
RECORD_FILENAME = "archive-diet.json"
#: How many refusals the record keeps (the newest), for whoever looks after an install.
REFUSALS_KEPT = 20

#: The words, letter for letter (block 18, section 4 (d)).
HERE_WORDS = "on this PC {n} {days}, {size} · raw books and prices older than {raw_days} days removed once folded"
WAITING_WORDS = "{n} {days} waiting for the fold · raw books and prices older than {raw_days} days removed once folded"
NAS_WORDS = "on the NAS {days}, {size}, from before the diet · yours to delete"
NOTHING_ON_THE_NAS = "nothing on the NAS"


def _day(name: str) -> _dt.date | None:
    try:
        day = _dt.date.fromisoformat(name)
    except ValueError:
        return None
    # Only the exact YYYY-MM-DD spelling the recorder writes: "20260917" parses too.
    return day if day.isoformat() == name else None


def _days(n: int) -> str:
    return "day" if n == 1 else "days"


def days_between(first: str, last: str) -> str:
    """"10 to 16 September", "28 August to 3 September", or "10 September" for one day."""
    a, b = _day(first), _day(last)
    if a is None or b is None:
        return f"{first} to {last}"
    if a == b:
        return day_and_month(first)
    if (a.year, a.month) == (b.year, b.month):
        return f"{a.day} to {b.day} {b:%B}"
    return f"{a.day} {a:%B} to {b.day} {b:%B}"


# ------------------------------------------------------------------ the guard --

def _norm(path: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path))).rstrip("\\/")


def _inside(path: str | os.PathLike[str], folder: str | os.PathLike[str]) -> bool:
    inner, outer = _norm(path), _norm(folder)
    return inner == outer or inner.startswith(outer + os.sep)


def _real(path: str | os.PathLike[str]) -> str:
    try:
        return os.path.normcase(os.path.realpath(os.fspath(path))).rstrip("\\/")
    except (OSError, ValueError):
        return ""


def _real_inside(path: str | os.PathLike[str], folder: str | os.PathLike[str]) -> bool:
    """Inside the folder as the disk resolves both (a link or a mapped name found out)."""
    inner, outer = _real(path), _real(folder)
    return bool(inner and outer) and (inner == outer or inner.startswith(outer + os.sep))


def _is_link(path: str | os.PathLike[str]) -> bool:
    p = Path(path)
    try:
        return p.is_symlink() or bool(getattr(p, "is_junction", lambda: False)())
    except OSError:
        return True


def on_a_network_drive(path: str | os.PathLike[str]) -> bool:
    """A UNC path, or a drive letter Windows says is a network drive."""
    drive = os.path.splitdrive(os.path.abspath(os.fspath(path)))[0]
    if drive.startswith(("\\\\", "//")):
        return True
    if os.name != "nt" or not drive:
        return False
    try:
        import ctypes

        return ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 4      # DRIVE_REMOTE
    except Exception:                                   # noqa: BLE001 - unknown is "refuse"
        return True


def places_never_touched(settings: Any) -> list[tuple[str, str]]:
    """The NAS, the published mirror and a viewer's copy: (path, what) for each one named."""
    storage = getattr(settings, "storage", None)
    viewer = getattr(settings, "viewer", None)
    named = [(getattr(storage, "nas_directory", ""), "the NAS"),
             # The NAS archive, the permanent record (block 34, section 12): nothing there is ever removed.
             (getattr(storage, "keeper_directory", ""), "the NAS archive"),
             (getattr(storage, "published_directory", ""), "the published mirror"),
             (getattr(viewer, "local_copy_directory", ""), "a viewer's copy"),
             (getattr(viewer, "mirror_archive_directory", ""), "the published mirror"),
             (getattr(viewer, "mirror_reference_directory", ""), "the published mirror")]
    return [(str(path), what) for path, what in named if str(path or "").strip()]


def only_views(settings: Any) -> bool:
    """A PC whose window reads a copy of what another PC records."""
    return bool(getattr(getattr(settings, "viewer", None), "reads_copy", False))


def refusal(folder: str | os.PathLike[str], *, root: str | os.PathLike[str], kinds: Iterable[str],
            today: _dt.date, keep_days: int, never: Iterable[tuple[str, str]] = (),
            only_views: bool = False) -> str:
    """Why this folder may not be removed, or "" when it may.

    It may only when it is exactly ``<root>/<kind>/<YYYY-MM-DD>`` for one of
    ``kinds``, a real folder on this PC reached through no link, more than
    ``keep_days`` days old, inside none of the ``never`` places, on a PC that
    does not only view, and - while ``COMPASS_PATHS_ONLY_UNDER`` is set - inside
    the test folder.  Every question is asked of the path as written and of the
    path the disk resolves it to.
    """
    from gw2api.settings import PATHS_ONLY_UNDER_ENV

    text = os.fspath(folder)
    if only_views:
        return "this PC only views what another PC records: it removes nothing"
    guard = os.environ.get(PATHS_ONLY_UNDER_ENV)
    if guard and not (_inside(text, guard) and _real_inside(text, guard)):
        return f"outside the test folder {guard}"
    if on_a_network_drive(text) or on_a_network_drive(root):
        return "on a network drive, not this PC"
    for place, what in never:
        if _inside(text, place) or _inside(place, text) or _inside(root, place) or _real_inside(text, place):
            return f"inside {what} ({place})"
    absolute = Path(os.path.abspath(text))
    wanted = {os.path.normcase(k) for k in kinds}
    if _norm(absolute.parent.parent) != _norm(root) or os.path.normcase(absolute.parent.name) not in wanted:
        return f"not a day folder of {', '.join(kinds)} under {root}"
    day = _day(absolute.name)
    if day is None:
        return f"not a day folder of {', '.join(kinds)} under {root}"
    if _real(text) != _norm(text) or _real(root) != _norm(root):
        return "reached through a link"
    if not absolute.is_dir() or _is_link(absolute):
        return "not a folder (or a link to one)"
    age = (today - day).days
    if age <= keep_days:
        # Never "one of the last 1 days" (block 43, section 1(g)): with one day kept, the folder is yesterday's.
        if age <= 0:
            return "today's folder"
        return "yesterday's folder" if keep_days == 1 else f"one of the last {keep_days:,} days"
    for dirpath, dirnames, filenames in os.walk(absolute, followlinks=False):
        for name in (*dirnames, *filenames):
            if _is_link(Path(dirpath) / name):
                return f"it holds a link ({Path(dirpath, name)})"
    return ""


def remove_folder(folder: Path) -> tuple[int, int]:
    """The folder whole: its files, then its folders, then itself.  (files, bytes)."""
    files = size = 0
    for dirpath, dirnames, filenames in os.walk(folder, topdown=False, followlinks=False):
        for name in filenames:
            path = os.path.join(dirpath, name)
            try:
                length = os.path.getsize(path)
            except OSError:
                length = 0
            os.unlink(path)
            files += 1
            size += length
        for name in dirnames:
            os.rmdir(os.path.join(dirpath, name))
    os.rmdir(folder)
    return files, size


# ------------------------------------------------------------------ the diet --

class ArchiveDiet:
    """Removes whole raw day folders older than ``raw_days`` from this PC, once folded."""

    def __init__(self, settings: Any, archive_root: str | Path, state_dir: str | Path, *, mover: Any,
                 log: Any, now: Callable[[], _dt.datetime], may_go_on: Callable[[], bool] = lambda: True,
                 unfolded: Callable[[Path], list[str]] | None = None,
                 unfolded_books: Callable[[Path], list[str]] | None = None,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self.settings = settings
        self.raw_days: int | None = getattr(settings.storage, "raw_days", None)
        self.archive_root = Path(archive_root)
        self.record_path = Path(state_dir) / RECORD_FILENAME
        #: The mover of before the diet: it counts this PC's days and holds the
        #: record of the days already on the NAS.  With the diet on it moves nothing.
        self.mover = mover
        self.log = log
        self.now = now
        self.may_go_on = may_go_on
        self.unfolded = unfolded
        self.unfolded_books = unfolded_books
        self.monotonic = monotonic
        self.last_look: float | None = None
        self.record = self._load()

    @property
    def on(self) -> bool:
        return self.raw_days is not None

    # ------------------------------------------------------------ the record --

    def _load(self) -> dict[str, Any]:
        from .wholefile import read_whole

        found = read_whole(self.record_path, what="the archive diet record", log=self.log)
        data = found.data if isinstance(found.data, dict) else {}
        return {"removed": list(data.get("removed") or []),
                "waiting_for_the_fold": list(data.get("waiting_for_the_fold") or []),
                "refused": list(data.get("refused") or [])}

    def _save(self) -> None:
        from .wholefile import save_whole

        save_whole(self.record_path, self.record, log=self.log)

    # ---------------------------------------------------------- what is due --

    def today(self) -> _dt.date:
        return self.now().astimezone(_dt.timezone.utc).date()

    def due(self) -> list[tuple[str, Path]]:
        """Every raw day folder more than ``raw_days`` old, oldest first."""
        if self.raw_days is None:
            return []
        today = self.today()
        found = []
        for kind in RAW_KINDS:
            root = self.archive_root / kind
            try:
                if not root.is_dir():
                    continue
                for folder in sorted(root.iterdir()):
                    day = _day(folder.name)
                    if folder.is_dir() and day is not None and (today - day).days > self.raw_days:
                        found.append((kind, folder))
            except OSError:
                continue
        return sorted(found, key=lambda pair: (pair[1].name, RAW_KINDS.index(pair[0])))

    def _owed(self, kind: str, folder: Path) -> list[str]:
        ask = self.unfolded_books if kind == "listings" else self.unfolded if kind == "prices" else None
        if ask is None:
            return []
        try:
            return list(ask(folder))
        except Exception:                        # noqa: BLE001 - unknown is "not yet"
            return ["?"]

    def refusal(self, folder: Path) -> str:
        return refusal(folder, root=self.archive_root, kinds=RAW_KINDS, today=self.today(),
                       keep_days=int(self.raw_days if self.raw_days is not None else 10 ** 6),
                       never=places_never_touched(self.settings),
                       only_views=only_views(self.settings))

    # -------------------------------------------------------------- removing --

    def look(self, *, force: bool = False) -> dict[str, Any]:
        """Once an hour, between sweeps: remove what is due.  Returns what it did."""
        if self.raw_days is None:
            return {"looked": False}
        if not force and self.last_look is not None and self.monotonic() - self.last_look < EVERY_SECONDS:
            return {"looked": False}
        self.last_look = self.monotonic()
        removed: list[str] = []
        waiting: list[dict[str, Any]] = []
        refused: list[str] = []
        try:
            for kind, folder in self.due():
                if not self.may_go_on():
                    # A sweep is due: it goes first, and the diet carries on at the
                    # next gap between sweeps rather than an hour later.
                    self.last_look = None
                    self.log.info("archive diet paused %s", fields(kind=kind, day=folder.name,
                                                                   note="a sweep is due; carries on after it"))
                    break
                owed = self._owed(kind, folder)
                if owed:
                    waiting.append({"kind": kind, "day": folder.name, "owed": len(owed)})
                    self.log.info("archive diet waits %s", fields(
                        kind=kind, day=folder.name, unfolded=len(owed),
                        note="the fold has not taken everything from this day yet"))
                    continue
                why = self.refusal(folder)
                if why:
                    refused.append(f"{kind}/{folder.name}")
                    self._refused(folder, why)
                    continue
                try:
                    files, size = remove_folder(folder)
                except OSError as exc:
                    self.log.warning("archive diet could not remove %s", fields(
                        kind=kind, day=folder.name, reason=str(exc), note="tried again in an hour"))
                    continue
                self.record["removed"].append({"day": folder.name, "kind": kind, "files": files, "bytes": size,
                                               "when": self.now().isoformat()})
                removed.append(f"{kind}/{folder.name}")
                self.log.info("archive diet removed %s", fields(
                    kind=kind, day=folder.name, files=files, size=human_bytes(size),
                    note=f"older than {self.raw_days} days and folded"))
            self.record["waiting_for_the_fold"] = waiting
            self._save()
            return {"looked": True, "removed": removed, "waiting": waiting, "refused": refused}
        finally:
            self.mover.count_local()

    def _refused(self, folder: Path, why: str) -> None:
        self.log.warning("archive diet refused %s", fields(path=str(folder), why=why, note="nothing was removed"))
        self.record["refused"] = (self.record["refused"] + [{"path": str(folder), "why": why,
                                                             "when": self.now().isoformat()}])[-REFUSALS_KEPT:]

    # ---------------------------------------------------------------- words --

    def waiting_days(self) -> int:
        return len({w.get("day") for w in self.record.get("waiting_for_the_fold") or ()})

    def words(self) -> str:
        """"on this PC 15 days, 7.8 GB · raw books and prices older than 14 days removed once folded"."""
        waiting = self.waiting_days()
        if waiting:
            return WAITING_WORDS.format(n=waiting, days=_days(waiting), raw_days=self.raw_days)
        n = self.mover.local_days
        return HERE_WORDS.format(n=n, days=_days(n), size=human_bytes(self.mover.local_bytes), raw_days=self.raw_days)

    def nas_words(self) -> str:
        """"on the NAS 10 to 16 September, 7.9 GB, from before the diet · yours to delete"."""
        days = self.mover.nas_days()
        if not days:
            return NOTHING_ON_THE_NAS
        return NAS_WORDS.format(days=days_between(days[0], days[-1]), size=human_bytes(self.mover.nas_bytes()))

    def to_health(self) -> dict[str, Any]:
        if not self.mover._counted:
            self.mover.count_local()
        days = self.mover.nas_days()
        return {"words": self.words(), "problem": False, "raw_days": self.raw_days,
                "nas_words": self.nas_words(),
                "local_days": self.mover.local_days, "local_bytes": self.mover.local_bytes,
                "nas_directory": str(self.mover.nas_root), "nas_days": len(days),
                "nas_bytes": self.mover.nas_bytes(), "nas_since": (days or [None])[0],
                "waiting": None, "waiting_for_the_fold": self.waiting_days(),
                "removed_days": len({r.get("day") for r in self.record.get("removed") or ()}),
                "removed_bytes": sum(int(r.get("bytes") or 0) for r in self.record.get("removed") or ())}


__all__ = ["ArchiveDiet", "RAW_KINDS", "RECORD_FILENAME", "HERE_WORDS", "WAITING_WORDS", "NAS_WORDS",
           "NOTHING_ON_THE_NAS", "refusal", "only_views", "remove_folder", "places_never_touched", "days_between",
           "on_a_network_drive"]
