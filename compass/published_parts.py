"""Which files each producing program publishes, and under which names.

The recorder publishes the newest snapshots, the price series, the market index,
the position, its health, the owner's own files and the price history store's daily
part (block 41, section 5); the refresh job the reference
datasets with the manifest last, and its health with last-build.json; the puller
the gw2.app pages it wrote, and its health.  See ``compass.publish`` for how.
"""

from __future__ import annotations

import datetime as _dt
import threading
from pathlib import Path
from typing import Any, Callable

from .publish import SNAPSHOT_DAYS, Part, Publisher, PublishWorker, one, published_root, recent_days, tree

#: The archive's kinds that the mirror keeps for their last days, today included...
RECENT_KINDS = ("prices", "listings", "listings-watch", "holdings", "account", "exchange")
#: ...two days of each (SNAPSHOT_DAYS), and 30 of what he holds and his account
#: (block 22, section 6; list item 122; his "lets do 30 days for the handover" of
#: 25 September).  On CHINO-DESKTOP a day older than two was judged without his gear
#: reads of that day: the Gray infusion of 18 September 19:26:15 read "dropped" there
#: and "taken out of your ring" on DEDICATED-PC.  About 7.9 MB and 335 files a day.
KIND_DAYS: dict[str, int] = {"holdings": 30, "account": 30}


def days_of(kind: str) -> int:
    """How many days of this kind the mirror keeps, today included."""
    return KIND_DAYS.get(kind, SNAPSHOT_DAYS)
#: ...and the one it keeps whole: the trade history is folded from every
#: transactions snapshot, so two days of them would give another PC other numbers.
WHOLE_KINDS = ("transactions",)
#: The owner's own files a new PC starts from, by folder under state: projects and
#: what they are built with, his recipes, alerts, watch conditions, his list, the
#: currency rates the plans spend, the trades he wrote down by hand, and the
#: trails he drew or walked (block 8, section 1).
OWNER_FOLDERS = ("projects", "recipes", "alerts", "command-center", "graph", "ledger", "trails")
OWNER_FILES = (("market", "watch.json"), ("market", "gemstore-stars.json"))
#: ...and what this PC has merged of the other PCs' journals, published at the root of
#: owner/ so a viewer can count what is still waiting (block 3, section 4).
OWNER_ELSEWHERE = ((("peers", "merged.json"), "owner/merged.json"),)
#: Owner files that are logs of what happened rather than what he set.
OWNER_SKIPPED = ("log.jsonl", "watch.jsonl")
#: Folders in the reference directory that belong to someone else or to one PC:
#: the puller's pages, the window's tiles, WvW objectives and web engine loader.
REFERENCE_SKIPPED_DIRS = ("gw2app", "tiles", "webview2", "wvw", "staging",
                          # What the rotation puller read, kept for him alone on the PC that read it - the Combat
                          # Simulator's preset files among it - never in the mirror a viewer reads (rotation 1).
                          "rotation-sources",
                          # His marker packs (block 44, section 2): the NAS has them whole already, from the PC he
                          # plays on (peers/<PC>/markers, kept by the keeper); the walked network built from them,
                          # reference/routes, travels as every reference dataset does.
                          "blish-packs")
#: The refresh marker: who is refreshing this folder right now, on this PC.
REFERENCE_SKIPPED_FILES = ("refresh-job.json",)
#: The drop record under the state folder, and its name in the mirror (block 18).
DROPS_RECORD = ("drops", "drops.jsonl")
DROPS_PUBLISHED = "state/drops/drops.jsonl"


def _today() -> _dt.date:
    from gw2api.clock import utc_now

    return utc_now().date()


def _owner_files(state: Path) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    for folder in OWNER_FOLDERS:
        for path, rel in tree(state / folder, f"owner/{folder}"):
            if path.name in OWNER_SKIPPED or ".before" in path.name:
                continue
            found.append((path, rel))
    for parts in OWNER_FILES:
        found += one(state.joinpath(*parts), "owner/" + "/".join(parts))
    for parts, rel in OWNER_ELSEWHERE:
        found += one(state.joinpath(*parts), rel)
    return found


def recorder_parts(settings: Any, *, today: Callable[[], _dt.date] = _today) -> list[Part]:
    archive = Path(settings.storage.directory) / "market"
    state = Path(settings.storage.state_directory)

    def snapshots() -> list[tuple[Path, str]]:
        found: list[tuple[Path, str]] = []
        now = today()
        for kind in RECENT_KINDS:
            for day in recent_days(archive / kind, now, days_of(kind)):
                found += tree(day, f"archive/market/{kind}/{day.name}")
        for kind in WHOLE_KINDS:
            found += tree(archive / kind, f"archive/market/{kind}")
        return found

    return [
        # On a lane of its own (block 22, section 6): the first pass after the window
        # grew to 30 days copies about 9,400 files, some 20 minutes at the NAS's pace,
        # and the series, the index and his own files must not wait behind it.  It
        # still waits while a sweep runs, as it always has.
        Part("archive", snapshots, prune=("archive/market/",), every=300.0, lane="archive"),
        Part("series", lambda: tree(state / "market" / "series", "state/market/series"),
             prune=("state/market/series/",), every=300.0),
        Part("index", lambda: tree(state / "market" / "index", "state/market/index"),
             prune=("state/market/index/",), every=60.0),
        Part("position", lambda: one(state / "positions" / "latest.json", "state/positions/latest.json"),
             yields=False, every=5.0),
        Part("recorder-health", lambda: one(state / "market" / "market-health.json", "state/market/market-health.json"),
             yields=False, every=60.0),
        Part("owner", lambda: _owner_files(state), prune=("owner/",), every=60.0),
        # The merged drop record (block 18, section 6): published whole, a minute
        # at a time when it changed, so a drop only the recorder heard - his window
        # closed - shows on every PC's Drops tab.  About 4,000 lines on the
        # busiest day; not a new record kind, the one block 17 made.
        Part("drops", lambda: one(state / DROPS_RECORD[0] / DROPS_RECORD[1], DROPS_PUBLISHED),
             yields=False, every=60.0),
        # The karma record (block DR1, section 1): the add-on's lines the merge took and the
        # kills of ArcDPS's saved logs, one file a day, published a minute at a time when a
        # day changed - about 2 MB on a farming day - so every PC's Diminishing returns tab
        # reads the master.  Only the day files: the master's lock never travels.
        Part("karma", lambda: _karma_days(state), prune=(KARMA_PUBLISHED + "/",), yields=False, every=60.0),
        # The master's positions (block DR2, section 1): what this PC's recorder heard and the
        # tracks its merge took from the other PCs, today and the last 14 days, so the PC he
        # plays on reads the track this PC reads - the same runs on both - and keeps it away
        # from home.  Not a new record kind: the positions record block 16 made.  Today's file
        # grows a line a second while he plays and is copied whole each time it moved, so it is
        # looked at every five minutes (the PC he plays on reads its own track live after the
        # copy's last line), on a lane of its own, and it waits while a sweep runs.
        Part("positions", lambda: _position_days(state, today()), prune=(POSITIONS_PUBLISHED + "/",),
             every=300.0, lane="positions"),
        # The price history store's daily part (block 41, section 5): every item's daily file and the store's item
        # list, for a PC that only views - its Item chart reads the one item's file from the mirror when it is asked
        # for, never a copy of the whole (4.84 GB; the local copy does not take it).  The hourly, minute and raw
        # kinds stay on DEDICATED-PC.  The store is written only by the two history tools he runs by hand, so the
        # part is looked at once an hour, on a lane of its own: its first copy (27,997 files) never holds another
        # part up.  Never pruned: the store never takes a file away.
        Part("history-daily", lambda: _history_daily(state), every=3600.0, lane="history"),
    ]


#: The price history store's place in the mirror: its daily part and its item list (block 41, section 5).
HISTORY_PUBLISHED = "state/market/history"


def _history_daily(state: Path) -> list[tuple[Path, str]]:
    root = state / "market" / "history"
    return tree(root / "daily", f"{HISTORY_PUBLISHED}/daily") + one(root / "items.json", f"{HISTORY_PUBLISHED}/items.json")


#: The karma record under the state folder, and its place in the mirror (block DR1, section 1).
KARMA_PUBLISHED = "state/karma"
#: The master's positions under the state folder, and their place in the mirror (block DR2, 1)...
POSITIONS_PUBLISHED = "state/positions"
#: ...today and the last 14 days (the block's words).
POSITIONS_DAYS = 15


def _karma_days(state: Path) -> list[tuple[Path, str]]:
    from .karma.record import day_files, master_folder

    return [(path, f"{KARMA_PUBLISHED}/{path.name}") for path in day_files(master_folder(state))]


def _position_days(state: Path, today: _dt.date) -> list[tuple[Path, str]]:
    """The positions record's day files - ``state/positions/<day>.jsonl`` - and the tracks the merge
    took from the other PCs - ``state/positions/own/<MACHINE>/<day>.jsonl`` - of today and the last
    14 days (the files are named by their UTC day), under the same names in the mirror.  Never
    latest.json (the "position" part's) or the game's sessions (this PC's own)."""
    from .karma.record import day_files
    from .maps.own import OWN_DIRNAME
    from .maps.position import folder_of

    first = (today - _dt.timedelta(days=POSITIONS_DAYS - 1)).isoformat()
    last = today.isoformat()
    folder = folder_of(state)

    def days(where: Path, rel: str) -> list[tuple[Path, str]]:
        return [(path, f"{rel}/{path.name}") for path in day_files(where) if first <= path.stem <= last]

    found = days(folder, POSITIONS_PUBLISHED)
    own = folder / OWN_DIRNAME
    if own.is_dir():
        for machine in sorted(path for path in own.iterdir() if path.is_dir()):
            found += days(machine, f"{POSITIONS_PUBLISHED}/{OWN_DIRNAME}/{machine.name}")
    return found


#: The keeper's lane (block 34, section 12): its first round carries every record on this PC - about 290 MB on
#: 29 September - and nothing else waits behind it; it waits while a sweep runs, as the positions part does.
KEEPER_LANE = "keeper"
#: How often each of its parts is looked at: today's positions every round of five minutes, as the mirror's
#: positions part; the rest on the cadence their mirror parts have today.
KEEPER_EVERY = {"kept-positions": 300.0, "kept-drops": 60.0, "kept-karma": 60.0, "kept-own": 60.0,
                "kept-market": 300.0, "kept-places": 60.0, "kept-markers": 300.0}
#: His own three files, and their names on the archive (under own/).
KEPT_OWN = ((("trails", "trails.json"), "own/trails.json"), (("projects", "projects.json"), "own/projects.json"),
            (("command-center", "mine.json"), "own/command-center-mine.json"))
#: The market kinds the diet keeps for ever, whole.
KEPT_MARKET = ("account", "holdings", "exchange", "transactions")


def keeper_listings(settings: Any) -> dict[str, Callable[[], list[tuple[Path, str]]]]:
    """What the keeper holds, part by part: (file on this PC, its path on the NAS archive) - the same names as
    here, every day of each (``compass.keeper``)."""
    archive = Path(settings.storage.directory) / "market"
    state = Path(settings.storage.state_directory)

    def positions() -> list[tuple[Path, str]]:
        from .karma.record import day_files
        from .maps.own import OWN_DIRNAME
        from .maps.position import folder_of

        folder = folder_of(state)
        found = [(path, f"positions/{path.name}") for path in day_files(folder)]
        own = folder / OWN_DIRNAME
        if own.is_dir():
            for machine in sorted(path for path in own.iterdir() if path.is_dir()):
                found += [(path, f"positions/{OWN_DIRNAME}/{machine.name}/{path.name}") for path in day_files(machine)]
        return found + one(folder / "game-sessions.jsonl", "positions/game-sessions.jsonl")

    def karma() -> list[tuple[Path, str]]:
        from .karma.record import day_files, master_folder

        return [(path, f"karma/{path.name}") for path in day_files(master_folder(state))]

    def own_files() -> list[tuple[Path, str]]:
        found: list[tuple[Path, str]] = []
        for parts, rel in KEPT_OWN:
            found += one(state.joinpath(*parts), rel)
        return found

    def market() -> list[tuple[Path, str]]:
        found: list[tuple[Path, str]] = []
        for kind in KEPT_MARKET:
            found += tree(archive / kind, f"market/{kind}")
        return found

    def places() -> list[tuple[Path, str]]:
        # The overlay's places files (overlay 3, section 6): not on this PC - each PC he plays on sends its own to
        # peers/<MACHINE>/places/ on the NAS (compass.local_copy), and the keeper keeps it from there, for ever.
        from . import nas
        from .overlay_places import DIRNAME, FILENAME
        from .publish import PEERS_DIRNAME

        root = published_root(settings)
        if root is None:
            return []
        peers = root / PEERS_DIRNAME

        def listed(_: str) -> list[tuple[Path, str]]:
            found: list[tuple[Path, str]] = []
            if not peers.is_dir():
                return found
            for machine in sorted(path for path in peers.iterdir() if path.is_dir()):
                found += one(machine / DIRNAME / FILENAME, f"{DIRNAME}/{machine.name}/{FILENAME}")
            return found

        try:
            return list(nas.look(peers.parent, listed) or [])    # a NAS that does not answer: the next round
        except (OSError, nas.NasNotAnswering):
            return []

    def markers() -> list[tuple[Path, str]]:
        # His Blish HUD marker packs (block 44, section 2(b)): not on this PC - each PC he plays on carries them whole
        # to peers/<MACHINE>/markers/ on the NAS (compass.local_copy), and the keeper keeps every version of each,
        # dated (a pack is rewritten whole by Blish's updater: a newer one may be shorter).
        from . import nas
        from .local_copy import MARKERS_DIRNAME
        from .publish import PEERS_DIRNAME
        from .routes import is_a_pack

        root = published_root(settings)
        if root is None:
            return []
        peers = root / PEERS_DIRNAME

        def listed(_: str) -> list[tuple[Path, str]]:
            found: list[tuple[Path, str]] = []
            if not peers.is_dir():
                return found
            for machine in sorted(path for path in peers.iterdir() if path.is_dir()):
                folder = machine / MARKERS_DIRNAME
                if folder.is_dir():
                    found += [(path, f"{MARKERS_DIRNAME}/{machine.name}/{path.name}") for path in sorted(folder.iterdir())
                              if path.is_file() and is_a_pack(path)]
            return found

        try:
            return list(nas.look(peers.parent, listed) or [])
        except (OSError, nas.NasNotAnswering):
            return []

    return {"kept-positions": positions,
            "kept-drops": lambda: one(state / DROPS_RECORD[0] / DROPS_RECORD[1], "drops/drops.jsonl"),
            "kept-karma": karma, "kept-own": own_files, "kept-market": market, "kept-places": places,
            "kept-markers": markers}


def keeper_parts(settings: Any, keeper: Any) -> list[Part]:
    """The keeper's parts of the recorder's publish, on their own lane (block 34, section 12) - and the keeper
    told which they are, so it says "every record" only once each has had its first round (block 37, section 4)."""
    listings = keeper_listings(settings)
    if hasattr(keeper, "expects"):
        keeper.expects(listings)
    return [Part(name, listing, every=KEEPER_EVERY[name], lane=KEEPER_LANE, keeper=keeper)
            for name, listing in listings.items()]


def refresh_parts(settings: Any) -> list[Part]:
    reference = Path(settings.reference.directory)
    state = Path(settings.storage.state_directory)

    def datasets() -> list[tuple[Path, str]]:
        return [(path, rel) for path, rel in tree(reference, "reference", skip_dirs=REFERENCE_SKIPPED_DIRS,
                                                   skip_files=REFERENCE_SKIPPED_FILES)
                if not path.name.endswith(".previous")]

    from .gemstore import DIRNAME as GEMSTORE_DIR, FILENAME as GEMSTORE_CHANGES

    return [
        Part("reference", datasets, prune=("reference/",), last=("reference/manifest.json",), every=3600.0),
        Part("refresh-health", lambda: one(state / "refresh" / "health.json", "state/refresh/health.json")
             + one(state / "refresh" / "last-build.json", "state/refresh/last-build.json"),
             yields=False, every=60.0),
        # What moved in the gem store, written by this job when it adopts a list.
        # It is not a record of his, so nothing merges it and no journal carries
        # it: it travels the way the job's other products travel, and the window
        # on the other PC reads the copy (block 10, section 7).
        Part("gemstore", lambda: one(state / GEMSTORE_DIR / GEMSTORE_CHANGES,
                                     f"state/{GEMSTORE_DIR}/{GEMSTORE_CHANGES}"),
             yields=False, every=60.0),
    ]


class WrittenPages:
    """The gw2.app pages the puller wrote since its last publish: published in
    batches, so the 103,000 pages are never listed again over the network."""

    def __init__(self, reference: Path) -> None:
        self.reference = reference
        self._pages: set[Path] = set()
        self._lock = threading.Lock()

    def note(self, path: Path) -> None:
        with self._lock:
            self._pages.add(Path(path))

    def drain(self) -> list[tuple[Path, str]]:
        with self._lock:
            pages, self._pages = self._pages, set()
        found = []
        for path in sorted(pages):
            try:
                found.append((path, "reference/" + path.relative_to(self.reference).as_posix()))
            except ValueError:
                continue
        return found


#: The puller's one-file summary of what the pages say (compass.projects.walk).
SOURCES = "sources.json"


def puller_parts(settings: Any, written: WrittenPages) -> list[Part]:
    reference = Path(settings.reference.directory)
    state = Path(settings.storage.state_directory)
    return [
        # At start, one walk of the pages on this PC against what was published:
        # the first copy, or anything written after the last batch before a stop.
        # After that, only the pages written since.
        # Never its old feeds folder (block 40, section 5) nor its old price folders (block 41, section 3):
        # nothing reads them, and their files stay where they are on this PC and on the NAS, unread.
        Part("gw2app", lambda: tree(reference / "gw2app", "reference/gw2app", skip_files=(SOURCES,),
                                    skip_dirs=("packs", "feeds", "prices", "hourly")),
             every=60.0, since=written.drain),
        # The same pages in 256 bundles, which a window on another PC reads: on a lane
        # of their own, so they never wait behind the first copy of the pages.
        Part("gw2app-packs", lambda: tree(reference / "gw2app" / "packs", "reference/gw2app/packs"),
             prune=("reference/gw2app/packs/",), every=60.0, lane="packs"),
        # The one-file summary of the pages, on the small lane: a window on another
        # PC builds its plans from it, and it must not wait an hour or more behind
        # the first copy of 74,000 pages.
        Part("gw2app-summary", lambda: one(reference / "gw2app" / SOURCES, f"reference/gw2app/{SOURCES}"),
             yields=False, every=60.0),
        puller_health_part(settings),
    ]


def puller_health_part(settings: Any) -> Part:
    """The puller's health file, for the health window on another PC - also all a puller switched off in the
    settings publishes (block 41, section 3)."""
    state = Path(settings.storage.state_directory)
    return Part("puller-health", lambda: one(state / "gw2app" / "health.json", "state/gw2app/health.json"),
                yields=False, every=60.0)


def start_publishing(settings: Any, program: str, parts: list[Part], *, log: Any,
                     may_go_on: Callable[[], bool] = lambda: True) -> PublishWorker | None:
    """A publishing worker for one program, started; None when publishing is off or
    this PC only views (a viewer never publishes)."""
    from .viewer import is_viewer

    root = published_root(settings)
    if root is None or is_viewer(settings):
        return None
    publisher = Publisher(root, Path(settings.storage.state_directory) / _state_folder(program),
                          program=program, log=log, may_go_on=may_go_on)
    worker = PublishWorker(publisher, parts, log=log)
    worker.start()
    return worker


class KeeperOnly:
    """What a worker of the keeper's parts alone asks of its publisher: the program's name and its stop - the keeper
    publishes each part itself (``Part.keeper``) - and no health of a mirror there is not."""

    def __init__(self, keeper: Any, program: str) -> None:
        self.keeper = keeper
        self.program = program
        self.stop = keeper.stop

    def to_health(self) -> dict[str, Any] | None:
        return None


def start_keeping(settings: Any, parts: list[Part], *, keeper: Any, log: Any) -> PublishWorker | None:
    """The keeper's parts on a worker of their own, for a recorder whose settings name a keeper folder and no mirror
    (block 40, section 1j; the block-36 check's Finding 3): the parts rode on the publishing worker alone, which is
    not started without a mirror, so such a recorder said "the keeper has not been to the NAS yet" for ever and kept
    nothing.  None where there is nothing to keep, or this PC only views (a viewer keeps nothing)."""
    from .viewer import is_viewer

    if keeper is None or not parts or is_viewer(settings):
        return None
    worker = PublishWorker(KeeperOnly(keeper, "recorder"), parts, log=log)
    worker.start()
    return worker


def _state_folder(program: str) -> str:
    return {"recorder": "market", "refresh": "refresh", "puller": "gw2app"}.get(program, program)


def publishing_health(worker: PublishWorker | None) -> dict[str, Any] | None:
    return worker.publisher.to_health() if worker is not None else None


__all__ = ["recorder_parts", "refresh_parts", "puller_parts", "WrittenPages", "start_publishing",
           "publishing_health", "OWNER_FOLDERS", "OWNER_FILES", "OWNER_ELSEWHERE", "RECENT_KINDS", "WHOLE_KINDS",
           "KIND_DAYS", "days_of", "KARMA_PUBLISHED", "POSITIONS_PUBLISHED", "POSITIONS_DAYS", "keeper_parts",
           "keeper_listings", "KEEPER_LANE", "KEEPER_EVERY", "KEPT_OWN", "KEPT_MARKET", "start_keeping", "KeeperOnly"]
