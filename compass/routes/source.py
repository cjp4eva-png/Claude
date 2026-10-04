"""The two reference sources of the route (block 44, section 2): ``blish-packs`` and ``routes``.

``blish-packs`` (2(a), modelled on the local-file source): his Blish HUD marker packs, read from Blish's folders - on
DEDICATED-PC the copy at ``reference\\blish-packs`` (the 28 September copy moved there once by the install), with every
newer copy that arrives by the whole-file road (2(b): the window on the PC he plays on carries Blish's markers folders
to the NAS, ``peers\\<PC>\\markers``, whole) copied in first; and Blish's own folders where the game is installed on
this PC.  The copy here FOLLOWS HIS BLISH FOLDERS (block 45, section 1(k); his 292's 11): once a PC he plays on has
listed the packs its Blish folders hold (``packs-in-blish.json`` beside them on the NAS), a pack in no list - one he
deleted - is left out of the next read and leaves the copy here, so the network, once that read is accepted - never
before (block 46, (a)); a read of exactly the packs his folders list, every one read whole, is never refused by a
count floor.  DUE when a pack's date changed or a pack left (a stat of each folder, no copy to find out), and at a
game update.  Its file, ``packs.json``: every pack with its counts, every
trail with its map, its category path and its kind, every mount marker with its place.  The packs never travel in
the reference mirror (published_parts.REFERENCE_SKIPPED_DIRS): the NAS has them already.

``routes`` (2(c)): one walked network per map (:mod:`compass.routes.network`), built after the packs are read (it
reads them first in a pass: ``reads_first``), from the packs' ground trails and links, his own on-foot rows and the
map's waypoints, his saved trails as pieces of their own and the mount markers; ``reference\\routes\\<map id>.bin``
and ``routes.json`` (what was built, map by map).  REBUILT when the packs or his trails change, at a game update, and
when the building code changes (``builder_version``).  A network built from exactly the packs his Blish folders list,
every one read whole, passes the routes' count floors as the packs read does (block 47, (a)).  It reaches the PC he
plays on through the reference mirror, as every reference dataset does (2(d): no new road).
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from gw2api.observability import fields
from gw2api.settings import Settings

from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from . import (BLISH_MARKER_FOLDERS, PACKS_DIRNAME, PACKS_FILENAME, PACKS_SOURCE, ROUTES_DIRNAME, ROUTES_FILENAME,
               ROUTES_SOURCE, is_a_pack, map_file, packs_folder, routes_folder)

#: What the two files say about themselves.
PACKS_WHAT = ("His Blish HUD marker packs as Compass read them: every pack, every trail with its map, its category "
              "path and its kind, every mount marker with its place (block 44, section 2(a)). The packs themselves "
              "are his own files, kept beside this one.")
ROUTES_WHAT = ("One walked network per map, built from his marker packs' ground trails and links, his own on-foot "
               "rows, the map's waypoints, his saved trails (pieces of their own) and the mount markers (block 44, "
               "section 2(c)): <map id>.bin beside this file.")
#: The staging folder's name for the map files put in place when routes.json is adopted.
NEXT_DIRNAME = "next"


def _utc() -> _dt.datetime:
    return _dt.datetime.now(tz=_dt.timezone.utc)


# ---------------------------------------------------------------- where the packs are --

def blish_folders() -> list[Path]:
    """Blish HUD's markers folders where the game is installed on this PC (``Documents\\Guild Wars 2\\addons\\blishhud``
    - markers and gw2ei-markers), found the way the add-on's folder is found (``overlay.addon_note_path``): the
    add-on's own folder named by ``COMPASS_OVERLAY_DIR`` (the tests' hook) is a sibling of Blish's.  None here where
    the game is not installed (DEDICATED-PC), and none of his own folders while the tests run."""
    from ..overlay import addon_note_path

    note, _ = addon_note_path()
    if note is None:
        return []
    addons = note.parent.parent
    return [addons / "blishhud" / name for name in BLISH_MARKER_FOLDERS if (addons / "blishhud" / name).is_dir()]


def nas_marker_folders(settings: Settings) -> list[Path]:
    """The packs the PCs he plays on carried to the NAS, whole (block 44, section 2(b)): ``peers\\<PC>\\markers``
    under the mirror.  A NAS that does not answer: none this time (the copy here keeps serving)."""
    from .. import nas
    from ..local_copy import MARKERS_DIRNAME
    from ..publish import PEERS_DIRNAME, published_root

    root = published_root(settings)
    if root is None:
        return []
    peers = root / PEERS_DIRNAME

    def listed(_: str) -> list[Path]:
        if not peers.is_dir():
            return []
        return [machine / MARKERS_DIRNAME for machine in sorted(peers.iterdir())
                if (machine / MARKERS_DIRNAME).is_dir()]

    try:
        return list(nas.look(peers.parent, listed) or [])
    except (OSError, nas.NasNotAnswering):
        return []


def _stat(folder: Path) -> list[tuple[str, int, int, Path]]:
    """Every pack of a folder: (name, size, write time in whole seconds, path)."""
    from .. import nas

    def listed(_: str) -> list[tuple[str, int, int, Path]]:
        found = []
        for path in sorted(Path(folder).iterdir()) if Path(folder).is_dir() else ():
            if path.is_file() and is_a_pack(path):
                st = path.stat()
                found.append((path.name, st.st_size, int(st.st_mtime), path))
        return found

    try:
        return list(nas.look(folder, listed) or [])
    except (OSError, nas.NasNotAnswering):
        return []


#: The health row's words when the copy here does not follow his Blish folders' lists this time (block 46, (b); the
#: block-45 check's Finding 12): an emptied Blish folder is far more likely a reinstall of Blish HUD than his wish.
NO_PACKS_LISTED = "Blish's folders list no packs: nothing taken out; the packs read before stay"
MANY_LEFT_AT_ONCE = "{n} packs left his Blish folders at once: nothing taken out until the list has stood a day"
#: A list that loses half or more of the packs at once is followed only once it has stood this long, by its own
#: stamp (the window looks every pass and writes the list when it changes, so its stamp is when it last changed).
#: Half too (block 47, (c); the block-46 check's Finding 12): a Blish reinstall caught half way would otherwise take
#: the other half out for about two hours.
LIST_STANDS_S = 24 * 3600.0


def _stamp_of(text: Any) -> float | None:
    """A list's own "written_at" as seconds since 1970; None when it does not read."""
    try:
        moment = _dt.datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    return moment.timestamp()


def the_lists(settings: Settings, nas_folders: list[Path] | None = None) -> tuple[set[str] | None, float | None]:
    """The packs his Blish folders hold (block 45, section 1(k); his 292's 11): the lists the PCs he plays on wrote
    beside their packs on the NAS (``packs-in-blish.json``, by compass.local_copy) and Blish's own folders on this PC,
    joined - and the newest list's own stamp (its "written_at"; a folder of Blish's here, its own date): when the
    joined list last changed (block 46, (b)).  None - follow nothing, take nothing out - while no PC has listed its
    packs yet, when the NAS does not answer, or when a list is there that does not read."""
    from .. import nas
    from . import PACKS_LIST_FILENAME

    names: set[str] = set()
    stamps: list[float] = []
    listed = False
    for folder in nas_marker_folders(settings) if nas_folders is None else nas_folders:
        def read(_: str, folder: Path = folder) -> tuple[list[str], float] | None:
            path = folder / PACKS_LIST_FILENAME
            if not path.is_file():
                return None
            said = json.loads(path.read_text(encoding="utf-8"))
            packs = said.get("packs") if isinstance(said, dict) else None
            if not isinstance(packs, dict):
                raise ValueError(f"{path} holds no list of packs")
            stamp = _stamp_of(said.get("written_at"))
            return [str(name) for name in packs], stamp if stamp is not None else path.stat().st_mtime

        try:
            found = nas.look(folder, read)
        except (OSError, ValueError, nas.NasNotAnswering):
            return None, None
        if found is not None:
            listed = True
            names |= set(found[0])
            stamps.append(found[1])
    for folder in blish_folders():
        listed = True
        names |= {name for name, _, _, _ in _stat(folder)}
        try:
            stamps.append(folder.stat().st_mtime)
        except OSError:
            pass
    return (names, max(stamps) if stamps else None) if listed else (None, None)


def held_by_blish(settings: Settings, nas_folders: list[Path] | None = None) -> set[str] | None:
    """The packs his Blish folders hold, the lists joined (``the_lists``); None: no list to follow."""
    return the_lists(settings, nas_folders)[0]


@dataclass
class Following:
    """What the next read of the packs does with his Blish folders' lists (block 46, (a) and (b))."""

    #: The packs the read reads, by name: the newest copy of each among the folders.
    newest: dict[str, tuple[int, int, Path]]
    #: The packs the joined lists name; None before any list.
    listed: set[str] | None = None
    #: Whether the read follows the lists - a pack in no list left out, and taken out of the copy here once the read
    #: is accepted.  False before any list, and while a list is held back (``words``).
    follows: bool = False
    #: The health row's words for a list held back: none listed, or half or more gone at once and not a day old.
    words: str = ""
    #: The copy's packs no list names.
    gone: list[str] = field(default_factory=list)
    #: The newest list's own stamp, seconds since 1970.
    stamp: float | None = None


def following(settings: Settings, *, now: float | None = None) -> Following:
    """Each pack by its name - the newest copy among the folders: the copy here, the NAS's, Blish's own on this PC - and
    whether the next read follows the joined lists of his Blish folders.  Once a PC he plays on has listed them, a pack
    in no list is in none of his Blish folders any more: it is left out of the next read, and leaves Compass's copy
    once that read is accepted, so the network (block 45, section 1(k); block 46, (a)).  But a list of no pack takes
    nothing out, ever, and a list that loses half or more of the copy's packs at once takes nothing out until it has
    stood a day by its own stamp (block 46, (b); half too since block 47, (c)): then every pack of the folders is read,
    as before any list; fewer than half are followed at once."""
    here = packs_folder(settings.reference.directory)
    held_here = _stat(here)
    nas_folders = nas_marker_folders(settings)
    newest: dict[str, tuple[int, int, Path]] = {}
    for found in [held_here] + [_stat(folder) for folder in nas_folders + blish_folders()]:
        for name, size, mtime, path in found:
            held = newest.get(name)
            if held is None or (mtime, size) > (held[1], held[0]):
                newest[name] = (size, mtime, path)
    listed, stamp = the_lists(settings, nas_folders)
    if listed is None:
        return Following(newest)
    if not listed:
        return Following(newest, listed, False, NO_PACKS_LISTED, [], stamp)
    gone = sorted(name for name, _, _, _ in held_here if name not in listed)
    now = time.time() if now is None else now
    if gone and len(gone) * 2 >= len(held_here) and (stamp is None or now - stamp < LIST_STANDS_S):
        return Following(newest, listed, False, MANY_LEFT_AT_ONCE.format(n=len(gone)), gone, stamp)
    return Following({name: found for name, found in newest.items() if name in listed}, listed, True, "", gone, stamp)


def newest_packs(settings: Settings) -> dict[str, tuple[int, int, Path]]:
    """The newest copy of each pack the next read reads (``following``)."""
    return following(settings).newest


def note_the_lists(settings: Settings, followed: Following, now: _dt.datetime | None = None) -> None:
    """What the copy here does with his Blish folders' lists, beside the packs (``following.json``), written when it
    changed: the health page's refresh row says its words (block 46, (b)).  Never a reason for a look to fail."""
    from . import PACKS_FOLLOWING_FILENAME

    path = packs_folder(settings.reference.directory) / PACKS_FOLLOWING_FILENAME
    said = {"what": ("what the copy of his marker packs does with the lists of his Blish folders, at the packs "
                     "source's last look: followed, or held back and why (block 46, (b))"),
            "words": followed.words, "follows": followed.follows,
            "listed": len(followed.listed) if followed.listed is not None else None,
            "gone": list(followed.gone),
            "the list's stamp": (_dt.datetime.fromtimestamp(followed.stamp, tz=_dt.timezone.utc).isoformat()
                                 if followed.stamp is not None else None)}
    try:
        before = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        before = None
    if isinstance(before, dict) and all(before.get(k) == v for k, v in said.items()):
        return
    said["looked_at"] = (now or _utc()).isoformat()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_text(json.dumps(said, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(part, path)
    except OSError:
        pass


def _count(mark: str) -> int:
    """How many packs a mark counts ("18 packs, the newest dated ..."); 0 for one that does not say."""
    head = str(mark or "").split(" ", 1)[0]
    return int(head) if head.isdigit() else 0


def packs_mark(newest: Mapping[str, tuple[int, int, Path]]) -> str:
    """The packs as one word: how many, the newest date, and a short hash of every name, size and date."""
    digest = hashlib.sha1()
    for name in sorted(newest):
        size, mtime, _ = newest[name]
        digest.update(f"{name}\t{size}\t{mtime}\n".encode("utf-8"))
    latest = max((m for _, m, _ in newest.values()), default=0)
    stamp = _dt.datetime.fromtimestamp(latest, tz=_dt.timezone.utc).strftime("%Y-%m-%d %H:%M") if latest else "none"
    return f"{len(newest)} packs, the newest dated {stamp}; {digest.hexdigest()[:12]}"


def copy_in(settings: Settings, newest: Mapping[str, tuple[int, int, Path]]) -> list[str]:
    """Every pack newer elsewhere copied into the copy here, whole: written beside and renamed in, with its own date
    (block 44, section 2(b): the newest copy of each pack is the one read).  Returns the names copied."""
    here = packs_folder(settings.reference.directory)
    here.mkdir(parents=True, exist_ok=True)
    copied = []
    for name, (size, mtime, path) in sorted(newest.items()):
        target = here / name
        if path.parent == here:
            continue
        try:
            st = target.stat()
            if (int(st.st_mtime), st.st_size) == (mtime, size):
                continue
        except OSError:
            pass
        part = target.with_name(target.name + ".part")
        shutil.copyfile(path, part)
        os.utime(part, (mtime, mtime))
        os.replace(part, target)
        copied.append(name)
    return copied


def take_out(settings: Settings, names: Iterable[str]) -> list[str]:
    """The named packs - gone from his Blish folders (block 45, section 1(k)) - taken out of the copy here (the keeper
    keeps their versions on the NAS): only once the read without them is accepted (block 46, (a)), never in the fetch.
    Returns the names taken out."""
    here = packs_folder(settings.reference.directory)
    gone = []
    for name in sorted(set(str(n) for n in names)):
        path = here / name
        if path.parent == here and path.is_file() and is_a_pack(path):
            path.unlink()
            gone.append(name)
    return gone


# ---------------------------------------------------------------- blish-packs --

def exactly_his_list(said: Any) -> list[str] | None:
    """The packs his Blish folders list, when a read of the packs (packs.json) holds exactly those packs, every one
    read whole (block 46, (a)): his folders are the truth about his packs.  None for any other read - a corrupt or a
    half-read set, a list held back (block 46, (b)), a read from before any list."""
    listed = said.get("his Blish folders list") if isinstance(said, Mapping) else None
    if not listed:
        return None
    packs = said.get("packs") or []
    if sorted(str(p.get("name")) for p in packs) != sorted(str(n) for n in listed) or any(p.get("problems")
                                                                                          for p in packs):
        return None
    return sorted(str(n) for n in listed)


#: The packs read's counts (``BlishPacksSource.validate``): a read of exactly his listed packs passes every one's floor.
PACKS_COUNTS = ("packs", "trails", "trail_files", "maps", "markers")
#: The routes' count floors a network built from exactly his listed packs passes (block 47, (a)): its maps and its
#: nodes - the waypoints' floor still stands.
ROUTES_COUNT_FLOORS = ("maps", "nodes")
#: ``check``'s words when it sets the count floors aside for a copy in use, as the refresh sets them aside for a read
#: (block 48, (a); the block-47 report's Finding 1) - the design's words.
PACKS_FLOORS_SET_ASIDE = ("the count floors set aside: the copy is exactly the packs his Blish folders list, every one "
                          "read whole")
ROUTES_FLOORS_SET_ASIDE = "the count floors set aside: built from exactly the packs his Blish folders list"


def floors_set_aside_in_use(dataset: str, reference_dir: str | Path) -> tuple[frozenset[str], str]:
    """The count floors the copy IN USE passes, as the refresh passed it (block 48, (a); the block-47 report's Finding
    1: ``check`` still measured the copies in use against the floors the refresh had set aside, and printed [fail]
    after his own deletions): the packs read of exactly the packs his Blish folders list, every one read whole
    (``exactly_his_list``), passes every count floor (block 46, (a)); the network built from such a copy - routes.json
    says "built from exactly his Blish folders list" - passes the floors of its maps and nodes (block 47, (a)).  The
    names set aside and ``check``'s words for them; (none, "") for any other copy, any other dataset, or a file that
    does not read: every floor judges, as before."""
    if dataset == PACKS_SOURCE:
        path = packs_folder(reference_dir) / PACKS_FILENAME
    elif dataset == ROUTES_SOURCE:
        path = routes_folder(reference_dir) / ROUTES_FILENAME
    else:
        return frozenset(), ""
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset(), ""
    if not isinstance(said, Mapping):
        return frozenset(), ""
    if dataset == PACKS_SOURCE:
        return (frozenset(PACKS_COUNTS), PACKS_FLOORS_SET_ASIDE) if exactly_his_list(said) is not None \
            else (frozenset(), "")
    if said.get("built from exactly his Blish folders list"):
        return frozenset(ROUTES_COUNT_FLOORS), ROUTES_FLOORS_SET_ASIDE
    return frozenset(), ""


def _build_or_code_moved(source: ReferenceSource, entry: Any, store: Any) -> str:
    """"game build changed 208039 -> 208040", or "builder changed" - the two reasons both sources share with every
    built dataset (block 44, section 2: rebuilt at a game update); "" when neither moved."""
    build = getattr(store, "game_build", None) or getattr(store, "last_build_seen", None)
    if build is not None and entry.game_build is not None and int(entry.game_build) != int(build):
        return f"game build changed {entry.game_build} -> {build}"
    if source.builder_version > int(entry.builder_version or 0):
        return "builder changed"
    return ""


class BlishPacksSource(ReferenceSource):
    """His marker packs read (block 44, section 2(a))."""

    name = PACKS_SOURCE
    kind = "local_file"
    group = "curated"
    confidence = "curated"
    description = ("his Blish HUD marker packs: every trail with its map, its category and its kind, every mount "
                   "marker (the route over known ground)")
    live_filename = PACKS_FILENAME
    folder = PACKS_DIRNAME
    default_cadence_days = 0
    default_auto_adopt = True
    refresh_on_game_build = True
    builds_from_local_data = True
    #: 1: block 44's reader (the kinds of section 2(a)).
    builder_version = 1
    is_due_looks_upstream = True

    def is_due(self, entry: Any, now: Any, store: Any) -> tuple[bool, str] | None:
        """Due when a pack's date changed (a stat of each folder, never a copy to find out), at a game update and with
        newer code; the generic rules for a first load and a failure.  Never on a clock: not daily in the week after
        an update either - the packs change when Blish updates them, and that is a date."""
        if entry is None or not entry.has_copy or entry.status in ("stale", "failed"):
            return None
        moved = _build_or_code_moved(self, entry, store)
        if moved:
            return True, moved
        followed = following(store.settings, now=now.timestamp() if isinstance(now, _dt.datetime) else None)
        note_the_lists(store.settings, followed, now if isinstance(now, _dt.datetime) else None)
        newest = followed.newest
        if not newest:
            return False, "no pack in any folder this time: the packs read before stay"
        mark = packs_mark(newest)
        if entry.upstream_version and mark != entry.upstream_version:
            if _count(mark) < _count(entry.upstream_version):
                return True, f"a pack left his Blish folders: {entry.upstream_version} -> {mark}"
            return True, f"a pack's date changed: {entry.upstream_version} -> {mark}"
        if followed.words:
            # A list held back (block 46, (b)): every pack read before stays - said as it is.
            return False, followed.words
        return False, f"no pack changed ({mark})"

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        from .packs import read_packs, the_packs

        followed = following(settings)
        note_the_lists(settings, followed)
        newest = followed.newest
        copied = copy_in(settings, newest)
        folder = packs_folder(settings.reference.directory)
        here = the_packs(folder)
        # A pack gone from his Blish folders is left out of this read; it leaves the copy here - so the network - only
        # once this read is accepted (``after_accepted``; block 46, (a)): a refused read leaves the copy whole.
        paths = [path for path in here if path.name in newest]
        leaving = sorted(path.name for path in here if path.name not in newest)
        if not paths:
            raise RefreshError(f"no marker pack in {folder} (the install puts the 28 September copy there; the PC "
                               f"he plays on carries newer ones to the NAS)")
        started = time.monotonic()
        packs, _ = read_packs(paths, with_points=False)
        said = {"what": PACKS_WHAT, "read_at": _utc().isoformat(), "folder": str(folder),
                "copied in this time": copied, "taken out this time": leaving,
                # The packs the joined lists of his Blish folders name - every PC he plays on - when this read follows
                # them; null before any list, and while a list is held back (block 46, (b)): a read of exactly these,
                # each read whole, is his packs as they are (``validate``).
                "his Blish folders list": sorted(followed.listed) if followed.follows else None,
                "seconds": round(time.monotonic() - started, 1),
                "packs": [{"name": p.name, "bytes": p.bytes, **p.counts(), "problems": p.problems[:20]}
                          for p in packs],
                "trails": [t.to_row() for p in packs for t in p.trails],
                "markers": [m.to_row() for p in packs for m in p.markers]}
        staging.mkdir(parents=True, exist_ok=True)
        path = staging / PACKS_FILENAME
        path.write_text(json.dumps(said, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        return Fetched(path=path, origin=str(folder), upstream_version=packs_mark(newest))

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            said = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            result.problems.append(f"packs.json does not read: {exc}")
            return result
        trails = said.get("trails") or []
        packs = said.get("packs") or []
        result.counts = {"packs": len(packs), "trails": len(trails),
                         "trail_files": len({(t[0], t[1]) for t in trails}),
                         "maps": len({t[2] for t in trails}), "markers": len(said.get("markers") or [])}
        if exactly_his_list(said) is not None:
            # Exactly the packs the joined lists of his Blish folders name, every one read whole (block 46, (a)):
            # his folders are the truth about his packs - never refused by a count floor (the contract's or the
            # fall against the copy in use).  Any other read - a corrupt or a half-read set - meets the floors.
            result.floors = False
            result.notes = set(result.counts)
        elif said.get("taken out this time"):
            # Packs he deleted from his Blish folders left this read (block 45, section 1(k)): its counts fall by
            # their trails and markers - news, never a collapse (the contract's floors still stand).
            result.notes = set(result.counts)
        if not trails:
            result.problems.append("no trail in any pack")
        return result

    def after_accepted(self, store: Any, read: Path, now: Any) -> None:
        """The packs this read left out - gone from his Blish folders - taken out of the copy here, now that the read
        is accepted (block 46, (a)): never in the fetch, so a refused read leaves the copy whole."""
        said = json.loads(Path(read).read_text(encoding="utf-8"))
        kept = {str(p.get("name")) for p in said.get("packs") or ()}
        gone = take_out(store.settings, [name for name in said.get("taken out this time") or () if name not in kept])
        for name in gone:
            store.log.info("a pack gone from his Blish folders taken out of the copy here, its read accepted %s",
                           fields(pack=name))

    def content_hash(self, path: Path) -> str:
        said = json.loads(path.read_text(encoding="utf-8"))
        slim = {k: v for k, v in said.items() if k not in ("read_at", "seconds", "copied in this time",
                                                            "taken out this time")}
        return "sha256:" + hashlib.sha256(json.dumps(slim, sort_keys=True).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- his rows --

def _seconds(stamp: str, days: dict[str, float]) -> float | None:
    """An ISO moment of the positions record as seconds, fast (a day's start kept once)."""
    if len(stamp) < 19:
        return None
    day = stamp[:10]
    start = days.get(day)
    if start is None:
        try:
            start = _dt.datetime(int(day[:4]), int(day[5:7]), int(day[8:10]), tzinfo=_dt.timezone.utc).timestamp()
        except ValueError:
            return None
        days[day] = start
    try:
        seconds = int(stamp[11:13]) * 3600 + int(stamp[14:16]) * 60 + int(stamp[17:19])
    except ValueError:
        return None
    fraction = 0.0
    if len(stamp) > 20 and stamp[19] == ".":
        digits = stamp[20:].split("+")[0].split("-")[0].rstrip("Z")
        if digits.isdigit():
            fraction = int(digits) / (10 ** len(digits))
    return start + seconds + fraction


def his_rows(state_dir: str | Path) -> dict[int, list[tuple[str, float, float, float, float, Any]]]:
    """Every position of his, by map: (character, seconds, x, y, z, mount - None where the record has none), one row
    per PC and second (a PC's own track first, as compass.maps.ground reads them), in time order per character."""
    from ..maps.position import folder_of

    folder = folder_of(state_dir)
    names: set[str] = {p.name for p in folder.glob("????-??-??.jsonl")}
    own = folder / "own"
    if own.is_dir():
        names |= {p.name for p in own.glob("*/????-??-??.jsonl")}
    by_map: dict[int, list[tuple[str, float, float, float, float, Any]]] = {}
    days: dict[str, float] = {}
    for day in sorted(names):
        seen: set[tuple[str, str]] = set()
        files = sorted(own.glob(f"*/{day}")) if own.is_dir() else []
        if (folder / day).is_file():
            files.append(folder / day)
        for path in files:
            try:
                lines = path.read_bytes().split(b"\n")
            except OSError:
                continue
            for line in lines:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                spot = row.get("position") if isinstance(row, dict) else None
                if not isinstance(spot, dict):
                    continue
                map_id = spot.get("map_id")
                x, y, z = spot.get("x"), spot.get("y"), spot.get("z")
                if not isinstance(map_id, int) or isinstance(map_id, bool) or not all(
                        isinstance(v, (int, float)) and not isinstance(v, bool) for v in (x, y, z)):
                    continue
                at = str(spot.get("at") or row.get("arrived_at") or "")
                key = (str(spot.get("machine") or "").upper(), at[:19])
                if key[1] and key in seen:
                    continue
                seen.add(key)
                seconds = _seconds(at, days)
                if seconds is None:
                    continue
                mount = spot.get("mount")
                by_map.setdefault(map_id, []).append((str(spot.get("character") or ""), seconds, float(x), float(y),
                                                      float(z), mount if isinstance(mount, int) else None))
    for rows in by_map.values():
        rows.sort(key=lambda r: (r[0], r[1]))
    return by_map


# ---------------------------------------------------------------- the build --

def his_saved_trails(settings: Settings, maps: Mapping[int, Any],
                     rows: Iterable[Mapping[str, Any]] | None = None) -> dict[int, list[dict[str, Any]]]:
    """His saved trails, by map, in the game's metres (the overlay's own reading of them); ``rows``: his trails file's
    rows when the caller has read them already."""
    from ..overlay import his_trail_rows, point_in_metres
    from ..trails import Trail

    by_map: dict[int, list[dict[str, Any]]] = {}
    for row in (rows if rows is not None else his_trail_rows(settings.storage.state_directory)):
        try:
            trail = Trail.read(row)
        except (KeyError, TypeError, ValueError):
            continue
        one_map = maps.get(trail.map_id)
        if one_map is None:
            continue
        points = [p for p in (point_in_metres(raw, one_map) for raw in row.get("points") or ()) if p is not None]
        if len(points) >= 2:
            by_map.setdefault(trail.map_id, []).append({"id": trail.id, "name": trail.name, "loop": bool(trail.loop),
                                                        "points": points})
    return by_map


def _taken_out(settings: Settings) -> list[str]:
    """The packs the last read of the packs took out of the copy here (packs.json's "taken out this time")."""
    try:
        said = json.loads((packs_folder(settings.reference.directory) / PACKS_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(name) for name in (said.get("taken out this time") or [])] if isinstance(said, dict) else []


def trails_mark(settings: Settings) -> str:
    """His trails file as one word: its write time and size (the network is built again when it changes)."""
    from ..trails import DIRNAME, FILENAME

    try:
        st = (Path(settings.storage.state_directory) / DIRNAME / FILENAME).stat()
    except OSError:
        return "none"
    return f"{st.st_mtime_ns}:{st.st_size}"


def build_networks(settings: Settings, into: Path, *, only: Iterable[int] | None = None,
                   say: Any = None) -> dict[str, Any]:
    """Every map's network built into ``into`` (a ``<map id>.bin`` each) - or only the maps named - and what was
    built, map by map, for routes.json."""
    from ..maps.places import maps_on_disk
    from ..overlay import target_in_metres
    from . import packs as packs_module
    from .network import build_map, write

    say = say or (lambda words: None)
    reference = Path(settings.reference.directory)
    started = time.monotonic()
    wanted = set(int(m) for m in only) if only is not None else None
    # The packs: the ground and the links of each map, read from the archives the packs source read.
    said = json.loads((packs_folder(reference) / PACKS_FILENAME).read_text(encoding="utf-8")) \
        if (packs_folder(reference) / PACKS_FILENAME).is_file() else {"trails": [], "markers": []}
    trails = [packs_module.PackTrail.from_row(row) for row in said.get("trails") or ()]
    use = {}
    for trail in trails:
        if trail.kind in packs_module.GROUND_KINDS or trail.kind in packs_module.LINK_KINDS:
            if wanted is None or trail.map_id in wanted:
                use.setdefault((trail.pack, trail.file), []).append(trail)
    ground: dict[int, list] = {}
    links: dict[int, list] = {}
    # Each pack the read named a trail of this network in, and whether it was read whole here: in the copy, opened,
    # every trail file found (block 47, (a)).
    not_whole: dict[str, str] = {}
    found: set[str] = set()
    packs_seconds = time.monotonic()
    for path in packs_module.the_packs(packs_folder(reference)):
        names = {file for pack, file in use if pack == path.name}
        if not names:
            continue
        found.add(path.name)
        pack, files = packs_module.read_pack(path)
        lost = names - set(files)
        if lost:
            not_whole[path.name] = (f"{len(lost)} of its {len(names)} trail files not read"
                                    + (f": {pack.problems[0]}" if pack.problems else ""))
        for file in sorted(names):                       # always the same order: the same network from the same packs
            if file not in files:
                continue
            map_id, sections = files[file]
            kinds = {t.kind for t in use[(path.name, file)]}
            both = any(t.bidirectional for t in use[(path.name, file)])
            # A file two trails name (Lady Elyssa's heart paths sit under "Barefoot" and "With Mounts") is one ground.
            if kinds & set(packs_module.GROUND_KINDS):
                ground.setdefault(map_id, []).extend(sections)
            for kind in sorted(kinds & set(packs_module.LINK_KINDS)):
                links.setdefault(map_id, []).extend((kind, both, s) for s in sections)
    for name in sorted({pack for pack, _ in use} - found):
        not_whole[name] = "not in the copy here"
    packs_seconds = time.monotonic() - packs_seconds
    say(f"the packs' trails read in {packs_seconds:.1f} s")
    rows_seconds = time.monotonic()
    rows = his_rows(settings.storage.state_directory)
    rows_seconds = time.monotonic() - rows_seconds
    say(f"his positions read in {rows_seconds:.1f} s")
    maps = maps_on_disk(str(reference))
    saved = his_saved_trails(settings, maps)
    markers: dict[int, list] = {}
    for row in said.get("markers") or ():
        marker = packs_module.MountMarker.from_row(row)
        markers.setdefault(marker.map_id, []).append((marker.x, marker.y, marker.z, marker.mount))
    every = set(ground) | set(links) | set(saved) | {m for m, r in rows.items() if r}
    if wanted is not None:
        every &= wanted
    built: dict[str, Any] = {}
    total_bytes = 0
    build_seconds = time.monotonic()
    for map_id in sorted(every):
        one_map = maps.get(map_id)
        waypoints = []
        if one_map is not None:
            for place in one_map.of("waypoint"):
                x_m, z_m = target_in_metres(place.x, place.y, one_map)
                waypoints.append({"id": place.id, "name": place.name, "link": place.chat_link, "x": x_m, "z": z_m})
        t0 = time.monotonic()
        made = build_map(map_id, name=one_map.name if one_map is not None else "", ground=ground.get(map_id, ()),
                         links=links.get(map_id, ()), rows=rows.get(map_id, ()), waypoints=waypoints,
                         saved=saved.get(map_id, ()), markers=markers.get(map_id, ()))
        if not made.xs:
            continue
        size = write(into / f"{map_id}.bin", made)
        total_bytes += size
        built[str(map_id)] = {"name": made.name, "bytes": size, "seconds": round(time.monotonic() - t0, 3),
                              **made.counts}
    build_seconds = time.monotonic() - build_seconds
    listed = exactly_his_list(said)
    # Built from exactly the packs his Blish folders list, every one read whole here too, with their ground in it (block
    # 47, (a)); a network from his walks alone - no pack trail read, a corrupt copy - is never built from his packs.
    from_his_list = listed if listed is not None and not not_whole and (ground or links) else None
    return {"maps": built, "bytes": total_bytes, "built from exactly his Blish folders list": from_his_list,
            "packs not read whole": not_whole, "seconds": {"packs": round(packs_seconds, 1),
                                                             "positions": round(rows_seconds, 1),
                                                             "maps": round(build_seconds, 1),
                                                             "all": round(time.monotonic() - started, 1)}}


class RoutesSource(ReferenceSource):
    """The walked networks, one a map (block 44, section 2(c))."""

    name = ROUTES_SOURCE
    kind = "local_file"
    group = "curated"
    confidence = "curated"
    description = ("one walked network per map, built from his marker packs, his own on-foot rows, the waypoints and "
                   "his saved trails (the route over known ground)")
    live_filename = ROUTES_FILENAME
    folder = ROUTES_DIRNAME
    default_cadence_days = 0
    default_auto_adopt = True
    refresh_on_game_build = True
    builds_from_local_data = True
    #: 1: block 44's network (section 2(c)); 2: block 45's - every step of his rows at a walking pace, mount 0 too
    #: (section 1(e)); 3: the dashed hops between pieces (section 1(g)).
    builder_version = 3
    #: The packs read first when both are due in a pass (block 44, section 1(c)'s rule).
    reads_first = (PACKS_SOURCE,)
    is_due_looks_upstream = True

    def __init__(self, *, only: Iterable[int] | None = None) -> None:
        #: Tests and truths: build only these maps (None: every map).
        self.only = set(int(m) for m in only) if only is not None else None

    def _built_from(self, settings: Settings) -> dict[str, str]:
        packs = packs_folder(settings.reference.directory) / PACKS_FILENAME
        try:
            st = packs.stat()
            packs_word = f"{st.st_mtime_ns}:{st.st_size}"
        except OSError:
            packs_word = "none"
        return {"packs": packs_word, "trails": trails_mark(settings)}

    def is_due(self, entry: Any, now: Any, store: Any) -> tuple[bool, str] | None:
        if entry is None or not entry.has_copy or entry.status in ("stale", "failed"):
            return None
        try:
            said = json.loads(store.live_path(self).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return True, "routes.json does not read"
        moved = _build_or_code_moved(self, entry, store)
        if moved:
            return True, moved
        was = said.get("built_from") or {}
        now_from = self._built_from(store.settings)
        if was.get("packs") != now_from["packs"]:
            return True, "the packs were read again"
        if was.get("trails") != now_from["trails"]:
            return True, "his saved trails changed"
        return False, "nothing to build again: the packs and his saved trails are as they were"

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        nxt = staging / NEXT_DIRNAME
        if nxt.exists():
            shutil.rmtree(nxt, ignore_errors=True)
        nxt.mkdir(parents=True, exist_ok=True)
        built_from = self._built_from(settings)
        made = build_networks(settings, nxt, only=self.only)
        if not made["maps"]:
            raise RefreshError("no map has a network: no pack trail, no on-foot row of his, no saved trail")
        document = {"what": ROUTES_WHAT, "built_at": _utc().isoformat(), "built_from": built_from,
                    "limited_to": sorted(self.only) if self.only is not None else None,
                    # The packs he deleted from Blish that left the read this network is built from (block 45,
                    # section 1(k)): the network may shrink by their trails, and says why.
                    "packs taken out": _taken_out(settings), **made}
        path = staging / ROUTES_FILENAME
        path.write_text(json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8")
        return Fetched(path=path, origin="built here from the packs, his positions, the map data and his trails",
                       upstream_version=f"{len(made['maps'])} maps, {made['bytes']:,} bytes")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            said = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            result.problems.append(f"routes.json does not read: {exc}")
            return result
        maps = said.get("maps") or {}
        result.counts = {"maps": len(maps), "nodes": sum(int(m.get("nodes") or 0) for m in maps.values()),
                         "waypoints": sum(int(m.get("waypoints") or 0) for m in maps.values()),
                         "markers": sum(int(m.get("markers") or 0) for m in maps.values()),
                         "bytes": int(said.get("bytes") or 0)}
        result.notes = {"markers"}
        if said.get("packs taken out"):
            # Built without the packs he deleted (block 45, section 1(k)): fewer maps and nodes is news, never a
            # collapse.
            result.notes = set(result.counts)
        if said.get("built from exactly his Blish folders list"):
            # Built from exactly the packs his Blish folders list, every one read whole (block 47, (a); the block-46
            # check's Finding 3): his own deletions - Lady Elyssa with Lady Elyssa AP, or with Tekkit's All-in-One -
            # take the network under the routes' count floors, and his folders are the truth about his packs.  Never
            # refused by the floors of its maps and nodes, nor by their fall against the copy in use (its bytes fall
            # with its nodes); the waypoints' floor and the golden questions stand.
            result.floors_set_aside = set(ROUTES_COUNT_FLOORS)
            result.notes |= {"maps", "nodes", "bytes"}
        if not maps:
            result.problems.append("no map has a network")
        nxt = path.parent / NEXT_DIRNAME
        missing = [m for m in maps if not (nxt / f"{m}.bin").is_file()]
        if missing:
            result.problems.append(f"{len(missing)} map files are not in staging: {', '.join(missing[:5])}")
        return result

    def content_hash(self, path: Path) -> str:
        said = json.loads(path.read_text(encoding="utf-8"))
        slim = {k: v for k, v in said.items() if k not in ("built_at", "seconds")}
        for row in (slim.get("maps") or {}).values():
            row.pop("seconds", None)
        return "sha256:" + hashlib.sha256(json.dumps(slim, sort_keys=True).encode("utf-8")).hexdigest()

    def after_adopt(self, store: Any, live: Path, previous: Path | None, now: _dt.datetime) -> None:
        """The map files built in this pass put in place beside routes.json, and a map no longer built taken away."""
        nxt = store.staging_dir(self.name) / NEXT_DIRNAME
        if not nxt.is_dir():
            return
        built = {path.name for path in nxt.glob("*.bin")}
        for path in sorted(nxt.glob("*.bin")):
            os.replace(path, live.parent / path.name)
        if self.only is None:
            for path in live.parent.glob("*.bin"):
                if path.name not in built:
                    path.unlink()
        shutil.rmtree(nxt, ignore_errors=True)


__all__ = ["BlishPacksSource", "RoutesSource", "blish_folders", "nas_marker_folders", "the_lists", "held_by_blish",
           "Following", "following", "note_the_lists", "NO_PACKS_LISTED", "MANY_LEFT_AT_ONCE", "LIST_STANDS_S",
           "newest_packs", "packs_mark", "take_out", "copy_in", "exactly_his_list", "his_rows", "his_saved_trails",
           "trails_mark", "build_networks", "map_file", "PACKS_COUNTS", "ROUTES_COUNT_FLOORS", "PACKS_FLOORS_SET_ASIDE",
           "ROUTES_FLOORS_SET_ASIDE", "floors_set_aside_in_use"]
