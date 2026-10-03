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
when the building code changes (``builder_version``).  It reaches the PC he plays on through the reference mirror,
as every reference dataset does (2(d): no new road).
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Iterable, Mapping

from gw2api.observability import fields
from gw2api.settings import Settings

from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from . import (BLISH_MARKER_FOLDERS, PACKS_DIRNAME, PACKS_FILENAME, PACKS_SOURCE, ROUTES_DIRNAME, ROUTES_FILENAME,
               ROUTES_SOURCE, is_a_pack, map_file, packs_folder)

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


def held_by_blish(settings: Settings, nas_folders: list[Path] | None = None) -> set[str] | None:
    """The packs his Blish folders hold (block 45, section 1(k); his 292's 11): the lists the PCs he plays on wrote
    beside their packs on the NAS (``packs-in-blish.json``, by compass.local_copy) and Blish's own folders on this PC,
    joined.  None - follow nothing, take nothing out - while no PC has listed its packs yet, when the NAS does not
    answer, or when a list is there that does not read."""
    from .. import nas
    from . import PACKS_LIST_FILENAME

    names: set[str] = set()
    listed = False
    for folder in nas_marker_folders(settings) if nas_folders is None else nas_folders:
        def read(_: str, folder: Path = folder) -> list[str] | None:
            path = folder / PACKS_LIST_FILENAME
            if not path.is_file():
                return None
            said = json.loads(path.read_text(encoding="utf-8"))
            packs = said.get("packs") if isinstance(said, dict) else None
            if not isinstance(packs, dict):
                raise ValueError(f"{path} holds no list of packs")
            return [str(name) for name in packs]

        try:
            found = nas.look(folder, read)
        except (OSError, ValueError, nas.NasNotAnswering):
            return None
        if found is not None:
            listed = True
            names |= set(found)
    for folder in blish_folders():
        listed = True
        names |= {name for name, _, _, _ in _stat(folder)}
    return names if listed else None


def packs_and_lists(settings: Settings) -> tuple[dict[str, tuple[int, int, Path]], set[str] | None]:
    """Each pack by its name - the newest copy among the folders: the copy here, the NAS's, Blish's own on this PC - of
    the packs his Blish folders hold, and the packs the joined lists name (None: no list to follow).  Once a PC he plays
    on has listed them, a pack in no list is in none of his Blish folders any more: it is left out of the next read, and
    leaves Compass's copy once that read is accepted, so the network (block 45, section 1(k); block 46, (a)).  Before
    any list, every pack of the folders."""
    nas_folders = nas_marker_folders(settings)
    newest: dict[str, tuple[int, int, Path]] = {}
    for folder in [packs_folder(settings.reference.directory)] + nas_folders + blish_folders():
        for name, size, mtime, path in _stat(folder):
            held = newest.get(name)
            if held is None or (mtime, size) > (held[1], held[0]):
                newest[name] = (size, mtime, path)
    kept = held_by_blish(settings, nas_folders)
    if kept is not None:
        newest = {name: found for name, found in newest.items() if name in kept}
    return newest, kept


def newest_packs(settings: Settings) -> dict[str, tuple[int, int, Path]]:
    """The newest copy of each pack his Blish folders hold (``packs_and_lists``)."""
    return packs_and_lists(settings)[0]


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
        newest = newest_packs(store.settings)
        if not newest:
            return False, "no pack in any folder this time: the packs read before stay"
        mark = packs_mark(newest)
        if entry.upstream_version and mark != entry.upstream_version:
            if _count(mark) < _count(entry.upstream_version):
                return True, f"a pack left his Blish folders: {entry.upstream_version} -> {mark}"
            return True, f"a pack's date changed: {entry.upstream_version} -> {mark}"
        return False, f"no pack changed ({mark})"

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        from .packs import read_packs, the_packs

        newest, listed = packs_and_lists(settings)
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
                # The packs the joined lists of his Blish folders name - every PC he plays on - or null before any
                # list: a read of exactly these, each read whole, is his packs as they are (``validate``).
                "his Blish folders list": sorted(listed) if listed is not None else None,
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
        listed = said.get("his Blish folders list")
        if listed and sorted(str(p.get("name")) for p in packs) == sorted(str(n) for n in listed) \
                and not any(p.get("problems") for p in packs):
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
    packs_seconds = time.monotonic()
    for path in packs_module.the_packs(packs_folder(reference)):
        names = {file for pack, file in use if pack == path.name}
        if not names:
            continue
        _, files = packs_module.read_pack(path)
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
    return {"maps": built, "bytes": total_bytes, "seconds": {"packs": round(packs_seconds, 1),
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


__all__ = ["BlishPacksSource", "RoutesSource", "blish_folders", "nas_marker_folders", "packs_and_lists", "newest_packs",
           "packs_mark", "held_by_blish", "take_out", "copy_in", "his_rows", "his_saved_trails", "trails_mark",
           "build_networks", "map_file"]
