"""The refresh pipeline: plan -> fetch -> validate -> stage -> diff -> adopt -> record.

Implemented once; every source plugs in by saying how to *fetch* itself into
a staging folder and how to *validate* what arrived.  The pipeline owns the
parts that must never be skipped:

* a fetch that fails leaves the existing copy in place and marks it stale;
* a dataset whose record counts collapse is rejected, not adopted;
* the live copy is replaced by an atomic rename, never written in place;
* sources marked ``auto_adopt: false`` stop at ``needs_review`` and change
  nothing until a person says so;
* every outcome lands in the manifest and in the log.

Staging survives a failed fetch on purpose: a source that saves progress
(the chunked ArenaNet loads) resumes from it on the next run.  It is cleared
once a fetch has been adopted, held for review, or found unchanged.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from gw2api.clock import Clock, SystemClock
from gw2api.errors import GW2Error
from gw2api.observability import fields, get_logger
from gw2api.settings import Settings

from gw2api.storage import replace_patiently

from .manifest import MANIFEST_FILENAME, Manifest, SourceEntry, parse_time

#: Entries the manifest may still carry that no source module answers for any
#: more.  "psna" and "wiki-pact-supply" were the first two attempts at the Pact
#: Supply Network agents; gw2app-psna replaced them both, and itself went in
#: block 40: compass/graph/pact.py reads wiki-pact-supply's one read of 10
#: September again (the wiki's own table of the seven days, which nothing needs
#: refreshed).  Their files stay on disk - dropping a row is
#: not a reason to delete data - but with the refresh running by itself, a row
#: nothing can ever refresh would sit on the screen for ever needing attention.
RETIRED: frozenset[str] = frozenset({"psna", "wiki-pact-supply",
                                     # gw2.app's weekly agents' feed, the refresh job's last gw2.app pull: the
                                     # agents come from wiki-pact-supply's one read on disk and the game's map
                                     # data since block 40 (section 5).  Its file stays, unread.
                                     "gw2app-psna",
                                     # gw2efficiency stopped publishing its static data:
                                     # the repository is deleted and the npm package was
                                     # unpublished on 2026-09-14.  Compass builds the
                                     # legendary list itself now ("legendaries").  The old
                                     # copy stays on disk as a record of what it said.
                                     "gw2efficiency-legendaries",
                                     # ...and its commerce blacklist with it (block 43, section 5; his 257): the
                                     # npm package and gw2efficiency's repository both answered 404 on 2 October
                                     # (the block's one logged look-up), after 38 hourly failures from 1 October.
                                     # Its copy of 10 September (469 items) stays on disk and IS read - the graph's
                                     # blacklist, the 46 items the game's own flags do not bind - it is only never
                                     # downloaded again.
                                     "gw2efficiency-blacklist"})

#: The three steps of a refresh, in the words whoever is watching would use.
#: Said out loud while they run, because the fetch of one wiki source took
#: 8 minutes 49 seconds on 14 September and said nothing at all in that time.
#: For this many days after a game build changes, every source whose clock
#: includes the build change is refreshed daily as well as on its own clock.
#: The game is patched and then filled in: the wiki's pages are written over the
#: days that follow, and ArenaNet's own lists are too - at 17:5x on 15 September
#: the legendaryarmory endpoint still answered with the entries it had before
#: the patch while the wiki's weapon table already carried the new sword.  One
#: rule, one number, for everything build-bound; four wiki sources used to carry
#: a fourteen-day window of their own and nothing else had one at all.
DAILY_AFTER_A_BUILD_CHANGE_DAYS = 7.0

FETCHING = "fetching"
VERIFYING = "verifying"
PUTTING_IN_USE = "putting it in use"

#: Where the last game build anybody saw is remembered.  A program starting up
#: knows nothing, and "nothing" used to read as "the build changed": on
#: 14 September a reboot with no game update behind it sent the job off to pull
#: two wiki sources, and a source adopted while nobody had asked the build kept
#: refreshing every hour for ever after.  It is kept under the refresh job's own
#: folder because that is the program whose question it answers.
LAST_BUILD_FILENAME = "last-build.json"

STAGING_DIRNAME = "staging"
PENDING_SUFFIX = ".pending"
#: The copy that was in use, kept beside the new one until the golden questions
#: have answered.  If they do not, this is what goes back.
PREVIOUS_SUFFIX = ".previous"
HISTORY_DIRNAME = "history"
CHANGES_FILENAME = "changes.jsonl"
#: Names a refresh command accepts in place of a source: every source, the
#: hand-obtained files, the website downloads, or the ArenaNet datasets.
GROUPS: tuple[str, ...] = ("all", "curated", "web", "api")


class RefreshError(GW2Error):
    """A refresh could not proceed for a reason the operator must act on."""


@dataclass
class Fetched:
    """What a source's ``fetch`` hands back: a file in staging, and where it came from."""

    path: Path
    origin: str
    upstream_version: str | None = None
    game_build: int | None = None
    schema_version: str | None = None


@dataclass
class Validation:
    """What a source's ``validate`` found: counts, version, and anything wrong."""

    counts: dict[str, int] = field(default_factory=dict)
    version: str | None = None
    problems: list[str] = field(default_factory=list)
    #: Counts that are notes rather than records: how many rows the data could
    #: not account for, how many of them two sources disagree about, how many the
    #: game has not caught up with yet.  One of these falling to zero is the data
    #: getting better, and the collapse guard must never refuse a copy over it -
    #: it is written in the log and in the manifest instead.  The builder is what
    #: knows which of its counts are notes, so the builder is what says so.
    notes: set[str] = field(default_factory=set)
    #: False when the contract's floors do not judge this copy: the source knows
    #: it holds exactly what is there to hold.  Block 46, (a): his marker packs
    #: as his Blish folders list them, every one read whole - deleting Lady
    #: Elyssa took the mount markers to 2,974 of the floor's 3,000 and the read
    #: was refused, though his folders are the truth about his packs.  What the
    #: contract requires to be there at all is still asked.
    floors: bool = True
    #: The counts whose floors alone do not judge this copy; every other floor
    #: does.  Block 47, (a): a walked network built from exactly the packs his
    #: Blish folders list, every one read whole - Lady Elyssa and Lady Elyssa AP
    #: deleted together would take it to about 850,000 nodes against the routes'
    #: floor of 1,000,000; its waypoints' floor still stands.
    floors_set_aside: set[str] = field(default_factory=set)

    @property
    def ok(self) -> bool:
        return not self.problems


class ReferenceSource(ABC):
    """One dataset.  Subclasses say how to fetch and how to validate."""

    #: Unique; the hand-obtained sources must appear in
    #: ``gw2api.settings.KNOWN_REFERENCE_SOURCES``, the ArenaNet ones in
    #: ``ARENANET_REFERENCE_SOURCES``.
    name: str = ""
    #: local_file | arenanet | http | wiki ...
    kind: str = ""
    #: curated | api - what ``refresh curated`` / ``refresh api`` select.
    group: str = "curated"
    #: confirmed | curated | estimated - the provenance stamped on every record.
    confidence: str = "curated"
    #: One line, for the status screen.
    description: str = ""
    #: Name of the live copy inside ``reference/<name>/``.
    live_filename: str = ""
    #: The folder under the reference directory when it is not the source's name ("" = the name).
    folder: str = ""
    #: Used when the settings file has no entry for this source.
    default_cadence_days: float = 0
    default_auto_adopt: bool = False
    #: Keep every adopted version under ``history/`` and append each set of
    #: changes to ``changes.jsonl`` - for sources whose *changes* are the point.
    keep_history: bool = False
    #: Set by the store just before ``fetch``: whether a live copy exists.  A
    #: source may use it to decide whether a fallback is appropriate.
    has_live_copy: bool = False
    #: Also due when the game build differs from the one this copy was taken
    #: under.  The ArenaNet datasets have always done this by asking /v2/build;
    #: a web source cannot ask, so the store tells it (``ReferenceStore.game_build``)
    #: and stamps the build on the entry when the copy is adopted.
    refresh_on_game_build: bool = False
    #: For a dataset Compass *builds* out of other data rather than simply
    #: fetching: which version of the building code this is.  Raise it by one
    #: with every change to how the dataset is built, and every copy built by
    #: older code comes due at the next pass, whatever the clocks say.
    #:
    #: Correction 9 is why.  The legendary list was rebuilt under new rules, the
    #: job re-read it for a game build an hour later under the *old* code, found
    #: it unchanged, and the daily rule then held it for a day - so the new rules
    #: sat in the repository while the old list sat on disk.  A clock cannot know
    #: our own code changed; this number says so.
    #:
    #: Zero means "not built by us": nothing of ours decides what is in it.
    builder_version: int = 0
    #: True when this dataset's file is *built* out of data already on this PC
    #: rather than fetched from somewhere.  Such a source must carry a
    #: ``builder_version``, and there is a test that says so - it is how the next
    #: built dataset avoids the trap correction 9's legendary list fell into.
    builds_from_local_data: bool = False
    #: The datasets this one reads while it is made: when both are due in one pass, they are refreshed FIRST
    #: (``ReferenceStore.what_is_due``).  Block 44, section 1(c) (his 274; the block-43 check's Finding 9): the
    #: rotations read the game's legends list for a revenant's bar, and a pass took the web sources before the
    #: game's datasets - the ten revenant builds said "the game's legends list is not read on this PC yet" for an
    #: hour after the install.
    reads_first: tuple[str, ...] = ()

    @abstractmethod
    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        """Obtain the dataset and write it under ``staging``.  Raise on failure."""

    @abstractmethod
    def validate(self, path: Path) -> Validation:
        """Parse the staged file and report counts.  Raise or return problems."""

    def diff(self, old: Path, new: Path) -> list[str]:
        """A short, human-readable sample of what changed.  Optional."""
        return []

    #: Keep ``<file>.last-good`` beside the copy in use after every adoption or
    #: unchanged refresh.  For a small dataset whose file is read whole by the
    #: screens, so a file that stops reading has a whole one to fall back on.
    keeps_last_good: bool = False

    def after_adopt(self, store: Any, live: Path, previous: Path | None,
                    now: _dt.datetime) -> None:
        """Whatever this source wants written down about what just changed.

        Called once the new copy is in use and the one it replaced is still on
        disk.  Optional, and never a reason for an adoption to fail.
        """
        return None

    def after_accepted(self, store: Any, read: Path, now: _dt.datetime) -> None:
        """What this source does once a read is ACCEPTED - put in use and past the
        golden questions, or found the same as the copy in use - and never before.

        Block 46, (a): a marker pack he deleted from Blish left Compass's copy in
        the fetch, before the read was judged, and the read was then refused - the
        copy in use still named a pack whose archive was gone.  ``read`` is the
        accepted read's own file.  Optional, and never a reason to fail.
        """
        return None

    def content_hash(self, path: Path) -> str:
        """What 'unchanged' means for this source.  Default: the bytes."""
        return sha256_of(path)

    #: Whether ``is_due`` consults the upstream to make up its mind - a file
    #: stat'd on the NAS, a game build already asked for.  When it does and
    #: says "nothing to do", that is a look and is written down; when the
    #: calendar alone says "not yet", nothing is, or a source would keep
    #: resetting its own clock and never refresh again.
    is_due_looks_upstream: bool = False

    def is_due(self, entry: SourceEntry | None, now: _dt.datetime, store: "ReferenceStore") -> tuple[bool, str] | None:
        """Override the calendar rule.  ``None`` means 'use the generic rule'."""
        return None


@dataclass
class RefreshOutcome:
    """What one refresh did, in the words the operator needs."""

    source: str
    action: str            # adopted | unchanged | needs_review | rejected | failed | not_due
    message: str
    counts: dict[str, int] = field(default_factory=dict)
    previous_counts: dict[str, int] = field(default_factory=dict)
    changes: list[str] = field(default_factory=list)
    version: str | None = None
    seconds: float = 0.0
    #: The class name of whatever went wrong, when something did: the job reads
    #: this to tell "the API asked for less" from "the NAS is unplugged", which
    #: are the same sentence to a person and different things to do about.
    cause: str = ""

    @property
    def ok(self) -> bool:
        """False only when something needs the operator's attention."""
        return self.action in ("adopted", "unchanged", "needs_review", "not_due")

    @property
    def problem(self) -> bool:
        return self.action in ("rejected", "failed")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return f"sha256:{digest.hexdigest()}"


#: Counts of things that are *wrong* rather than things that are there.
#:
#: The collapse guard exists to catch a dataset losing its records - a truncated
#: download, an endpoint that started answering with nothing.  These keys count
#: the opposite: rows the data could not account for.  When one of them falls it
#: is the data getting better, and refusing an improvement is how api-skins came
#: to be refused every hour from 18:32 on 15 September, when two skin ids the API
#: had never had data for started resolving and "missing 2 -> 0" was read as the
#: whole dataset collapsing.
#:
#: A fall in any of these is still reported in the diff, because it is a change
#: and he should see it.  It is simply not a reason to throw the copy away.
NOT_A_COLLAPSE = frozenset({
    "missing",                                  # ids the source had no data for
    "invalid",                                  # rows that did not survive reading
    "empty",                                    # pages that carried nothing
    "precursor the forge recipe does not take",  # a disagreement, not a record
    "in the armory and not equipment",           # the same
})


def count_changes(old: dict[str, int], new: dict[str, int]) -> list[str]:
    lines = []
    for key in sorted(set(old) | set(new)):
        before, after = old.get(key), new.get(key)
        if before != after:
            lines.append(f"{key}: {before if before is not None else '-'} -> {after if after is not None else '-'}")
    return lines



def contract_problems(dataset: str, counts: Mapping[str, int], *, floors: bool = True,
                      set_aside: Iterable[str] = ()) -> list[str]:
    """What a dataset's contract says is missing, in the words a person reads.

    No contract means no opinion: a dataset without one is not refused, it is
    simply unguarded, and the test that every walked dataset has one is what
    keeps that from going unnoticed.  ``floors`` False: only what the contract
    requires to be there at all, never its floors (``Validation.floors``).
    ``set_aside``: the counts whose floors alone are not asked - each is still
    required to be there (``Validation.floors_set_aside``).
    """
    from dataclasses import replace

    from .contracts import check, load_contracts

    contracts = load_contracts()
    contract = contracts.get(dataset)
    aside = {str(name) for name in set_aside}
    if contract is not None and aside:
        contract = replace(contract, requires=tuple(replace(r, minimum=0) if r.name in aside else r
                                                    for r in contract.requires))
    if contract is None:
        # A dataset may be named inside a group contract - every ArenaNet dataset
        # is one requirement of "api-datasets" - in which case only its own line
        # applies, measured against however many records it holds.
        for group in contracts.values():
            requirement = group.requirement(dataset)
            if requirement is None:
                continue
            held = int(counts.get("records", counts.get("rows", sum(counts.values()))))
            if floors and held < requirement.minimum:
                return [f"below the contract's floor: {dataset} {held:,} of {requirement.minimum:,}"]
            return []
        return []
    result = check(contract, counts)
    if result.ok:
        return []
    problems = []
    if result.missing:
        problems.append(f"the contract requires {contract.unit}s this does not have: "
                        + ", ".join(result.missing))
    for short in result.short if floors else ():
        problems.append(f"below the contract's floor: {short}")
    return problems


def last_build_path(settings: Settings) -> Path:
    return Path(settings.storage.state_directory) / "refresh" / LAST_BUILD_FILENAME


def read_last_build(settings: Settings) -> int | None:
    """The last build anybody wrote down here, or None on a machine with none."""
    path = last_build_path(settings)
    if not path.is_file():
        return None
    try:
        said = json.loads(path.read_text(encoding="utf-8")).get("game_build")
        return int(said) if said is not None else None
    except (OSError, ValueError, TypeError):
        return None


def write_last_build(settings: Settings, build: int | None, when: str) -> None:
    if build is None:
        return
    path = last_build_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.write_text(json.dumps({"game_build": int(build), "seen_at": when}, indent=2),
                        encoding="utf-8")
    except OSError:      # remembering is a courtesy, not a gate
        pass


class ReferenceStore:
    """The reference folder, its manifest, and the refresh pipeline over them."""

    def __init__(
        self,
        settings: Settings,
        sources: Iterable[ReferenceSource],
        *,
        clock: Clock | None = None,
        logger: Any = None,
        game_build: int | None = None,
        verify: Callable[[str], list[str]] | None = None,
    ) -> None:
        self.settings = settings
        self.root = Path(settings.reference.directory)
        self.sources: dict[str, ReferenceSource] = {s.name: s for s in sources}
        self.clock = clock or SystemClock()
        self.log = logger or get_logger("reference")
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest = Manifest.load(self.root / MANIFEST_FILENAME)
        self._drop_retired()
        #: The game build, asked once by whoever is driving and passed in here,
        #: so that deciding what is due costs no requests at all.
        self.game_build: int | None = game_build
        #: Asked the moment a new copy is in place: the golden questions that
        #: name this dataset.  Anything it returns puts the old copy back.  None
        #: means nobody is asking, which is what a unit test wants.
        self.verify = verify
        #: Told which step of a refresh is running, so whoever is driving can
        #: say so out loud while it runs.  A single wiki pull can take eight
        #: minutes, and eight minutes of silence reads as a dead program.
        self.on_step: Callable[[str, str], None] | None = None
        #: The last build written down on this machine, by this program or any
        #: other run of it.  Not knowing the build is not the same as the build
        #: having changed, and reading the two the same way is what sent a
        #: rebooted job off to re-pull sources nothing had touched.
        self.last_build_seen: int | None = read_last_build(settings)

    def _step(self, name: str, step: str) -> None:
        if self.on_step is None:
            return
        try:
            self.on_step(name, step)
        except Exception:  # noqa: BLE001 - saying what it is doing never fails the work
            pass

    def _drop_retired(self) -> None:
        """Take entries no source answers for out of the manifest.

        Their files stay where they are - the data may be worth reading one day
        - but a row nothing can ever refresh would sit on the status screen for
        ever saying it needs attention.
        """
        gone = [name for name in self.manifest.sources if name in RETIRED]
        if not gone:
            return
        for name in gone:
            self.manifest.sources.pop(name, None)
        self.manifest.save(self.clock.now())
        self.log.info("manifest: dropped %d retired entry(s): %s", len(gone), ", ".join(sorted(gone)))

    def note_game_build(self, build: int | None) -> bool:
        """Tell the store what the build is; True the first time a change is seen.

        The change is written down the moment it is seen, before anything has
        been refreshed, so that a window opened mid-refresh can say "the game
        updated on Tuesday; this data is from before it" rather than nothing.
        """
        if build is None:
            return False
        # Still catching up on the last change: some dataset an update touches
        # is from an older build than the one recorded.  Asked before the new
        # build is written down, against the build that was.
        known = self.manifest.game_build
        catching_up = known is not None and any(
            entry.game_build and int(entry.game_build) != int(known)
            for name, entry in self.manifest.sources.items() if self.follows_the_build(name))
        self.game_build = int(build)
        write_last_build(self.settings, build, self.clock.now().isoformat())
        self.last_build_seen = int(build)
        changed = self.manifest.note_game_build(build, self.clock.now(), catching_up=catching_up)
        if changed:
            update = self.manifest.game_update or {}
            self.log.warning("game updated %s", fields(previous=update.get("previous"),
                                                       build=update.get("build"),
                                                       datasets=len(self.behind_the_update())))
        self._save()
        return changed

    # ------------------------------------------------------------- layout --

    def source_dir(self, name: str) -> Path:
        # A source may keep its data in a folder of another name (``folder``): the rotations' source
        # "snowcrows-rotations" keeps builds.json beside the per-build files in reference\rotations
        # (rotation 1, section 1).
        source = self.sources.get(name)
        return self.root / (str(getattr(source, "folder", "") or "") or name)

    def live_path(self, source: ReferenceSource) -> Path:
        return self.source_dir(source.name) / source.live_filename

    def pending_path(self, source: ReferenceSource) -> Path:
        return self.source_dir(source.name) / (source.live_filename + PENDING_SUFFIX)

    def staging_dir(self, name: str) -> Path:
        return self.source_dir(name) / STAGING_DIRNAME

    def source_named(self, name: str) -> ReferenceSource:
        try:
            return self.sources[name]
        except KeyError:
            raise RefreshError(
                f"'{name}' is not a data source. The sources are: {', '.join(sorted(self.sources))}"
                f" (or a group: {', '.join(GROUPS)})."
            ) from None

    def select(self, names: Sequence[str] = ()) -> list[ReferenceSource]:
        """Sources by name or group name, in registration order, no duplicates."""
        if not names:
            return list(self.sources.values())
        chosen: dict[str, ReferenceSource] = {}
        for name in names:
            if name in GROUPS:
                for source in self.sources.values():
                    if name == "all" or source.group == name:
                        chosen[source.name] = source
            else:
                source = self.source_named(name)
                chosen[source.name] = source
        return list(chosen.values())

    # --------------------------------------------------------------- plan --

    def cadence_days(self, name: str) -> float:
        configured = self.settings.reference.cadence_days.get(name)
        if configured is None:
            source = self.sources.get(name)
            return float(source.default_cadence_days) if source else 0.0
        return float(configured)

    def auto_adopt(self, name: str) -> bool:
        configured = self.settings.reference.auto_adopt.get(name)
        if configured is None:
            source = self.sources.get(name)
            return bool(source.default_auto_adopt) if source else False
        return bool(configured)

    def is_due(self, name: str, now: _dt.datetime | None = None) -> tuple[bool, str]:
        """Should this source be refreshed now, and why / why not."""
        due, why, _ = self.decide(name, now)
        return due, why

    def what_is_due(self, now: _dt.datetime | None = None) -> list[tuple[str, str]]:
        """Every source that wants refreshing, and why - writing down the looks.

        Deciding is where a look at the upstream happens: a file stat'd on the
        NAS and found unchanged is decided and finished in the same breath, and
        never reaches ``refresh`` at all.  So the note goes here, or the one
        case it exists for is the one case it misses.
        """
        now = now or self.clock.now()
        due: list[tuple[str, str]] = []
        looked = False
        for name in self.sources:
            try:
                is_due, why, consulted = self.decide(name, now)
            except Exception as exc:  # noqa: BLE001 - one source's opinion is not the pass
                self.log.warning("could not tell whether %s is due: %s", name, exc)
                continue
            if is_due:
                due.append((name, why))
            elif consulted:
                entry = self.manifest.get(name)
                if entry is not None:
                    entry.last_checked = now.isoformat()
                    looked = True
        if looked:
            self._save()
        return self.read_first_order(due)

    def read_first_order(self, due: list[tuple[str, str]]) -> list[tuple[str, str]]:
        """The due sources in registration order, except that a dataset another due one reads while it is made
        (its ``reads_first``) comes before it (block 44, section 1(c)): the game's legends list before the
        rotations' builds."""
        names = [name for name, _ in due]
        ordered: list[str] = []

        def place(name: str, seen: tuple[str, ...] = ()) -> None:
            if name in ordered or name in seen:
                return
            source = self.sources.get(name)
            for first in getattr(source, "reads_first", ()) or ():
                if first in names:
                    place(first, seen + (name,))
            ordered.append(name)

        for name in names:
            place(name)
        why = dict(due)
        return [(name, why[name]) for name in ordered]

    def decide(self, name: str, now: _dt.datetime | None = None) -> tuple[bool, str, bool]:
        """As ``is_due``, and whether the upstream was consulted to say so.

        The third answer is what tells a look apart from a glance at the
        calendar, so that only the first is written down.
        """
        now = now or self.clock.now()
        entry = self.manifest.get(name)
        source = self.sources.get(name)
        if source is not None:
            override = source.is_due(entry, now, self)
            if override is not None:
                return override[0], override[1], bool(source.is_due_looks_upstream)
        if entry is None or not entry.has_copy:
            return True, "never loaded", False
        if entry.status in ("stale", "failed"):
            return True, f"marked {entry.status}", False
        # Our own code changing is a stronger reason than any clock and than any
        # game build: the copy on disk was made by rules that no longer exist.
        if source is not None and source.builder_version > (entry.builder_version or 0):
            return True, "builder changed", False
        build_due = self._build_change_due(source, entry, now)
        if build_due is not None:
            # The build was asked for once and handed to the store, so an answer
            # of "unchanged" really is a look at the upstream.
            return build_due[0], build_due[1], not build_due[0]
        # And then the week after an update, which is the days in between: a
        # build change is a stronger reason than this and is asked first, so
        # "you looked an hour ago" can never quiet a real patch.
        daily = self._daily_after_an_update(name, entry, now)
        if daily is not None:
            return daily[0], daily[1], False
        cadence = self.cadence_days(name)
        if entry.status == "needs_review":
            stamp = parse_time((entry.pending or {}).get("fetched_at"))
            age = (now - stamp).total_seconds() / 86400.0 if stamp else None
            if cadence > 0 and age is not None and age >= cadence:
                return True, "held-back copy is itself due for a refresh", False
            return False, "an update is waiting for review", False
        if cadence <= 0:
            return False, "refreshes only with --force", False
        age = entry.age_days(now)
        if age is None:
            return True, "age unknown", False
        if age >= cadence:
            return True, f"{age:.0f} days old, refreshed every {cadence:g}", False
        return False, f"{age:.0f} days old, refreshed every {cadence:g}", False

    def _build_for(self, source: ReferenceSource, reported: int | None) -> int | None:
        """The build a copy was taken under: what it said, or what the store knows.

        A web source cannot report a build; the store can, and the fact is true
        of the copy either way.
        """
        # And if nobody asked the API this time - the owner running a refresh by
        # hand does not - the last build written down on this machine is the one
        # the copy was taken under.  Left empty, that copy would be refreshed
        # every hour for ever, because an empty build reads as a changed one.
        return reported if reported is not None else (self.game_build or self.last_build_seen)

    def failed_at_this_build(self, entry: SourceEntry | None, source: ReferenceSource) -> str:
        """The words that say a copy refused or failed at the game build in hand, by the code in hand, waits for the
        next game update - "refused at game build 208039: tried again at the next game update" - or "" when it does
        not wait (block 44, section 1(h); keep it internal: the rotations copy refused at 22:05 on 2 October was
        asked for again at every hourly pass, 352 requests to the three sites the first time).  A source opts in by
        asking (the rotations' ``is_due``); a copy refused by older code, or at another build, is tried again."""
        under = getattr(entry, "failed_under", None) if entry is not None else None
        if not isinstance(under, dict) or entry.status not in ("stale", "failed"):
            return ""
        build = self.game_build or self.last_build_seen
        if build is None or under.get("game_build") is None or int(under["game_build"]) != int(build):
            return ""
        if int(getattr(source, "builder_version", 0) or 0) > int(under.get("builder_version") or 0):
            return ""
        kept = " (the copy in use kept)" if entry.has_copy else ""
        return f"{under.get('how') or 'failed'} at game build {build}{kept}: tried again at the next game update"

    def follows_the_build(self, name: str) -> bool:
        """Whether a game update is a reason to refresh this one."""
        source = self.sources.get(name)
        return bool(source is not None and (source.refresh_on_game_build or source.kind == "arenanet"))

    def behind_the_update(self) -> list[str]:
        """Datasets the game update touched that have not caught up yet.

        Only the ones an update touches: the gem store rotating on its own daily
        clock is not "data from before the update", and saying so would put a
        line on the screen that never goes away.
        """
        if self.game_build is None:
            return []
        out = []
        for name in self.sources:
            entry = self.manifest.get(name)
            if entry is None or not entry.game_build or not self.follows_the_build(name):
                continue
            if int(entry.game_build) != int(self.game_build):
                out.append(name)
        return sorted(out)

    def days_left_of_the_week(self, now: _dt.datetime) -> float | None:
        """How much of the week of daily refreshes is left, or None outside it."""
        seen = parse_time(self.manifest.first_change_seen_at)
        if seen is None:
            return None
        left = DAILY_AFTER_A_BUILD_CHANGE_DAYS - (now - seen).total_seconds() / 86400.0
        return left if left > 0 else None

    def daily_until(self, now: _dt.datetime) -> _dt.datetime | None:
        """When the ordinary clocks resume, or None when they already have."""
        seen = parse_time(self.manifest.first_change_seen_at)
        if seen is None or self.days_left_of_the_week(now) is None:
            return None
        return seen + _dt.timedelta(days=DAILY_AFTER_A_BUILD_CHANGE_DAYS)

    def _daily_after_an_update(self, name: str, entry: SourceEntry,
                               now: _dt.datetime) -> tuple[bool, str] | None:
        """The week of daily refreshes, for one source.

        Every source a game update is a reason to refresh, not only the four
        wiki ones that carried a window of their own: the API's lists are
        filled in over the days after a patch exactly as the wiki's pages are.
        """
        if entry.status != "current" or not self.follows_the_build(name):
            return None
        if self.days_left_of_the_week(now) is None:
            return None
        age = entry.age_days(now)
        if age is None or age >= 1.0:
            return True, (f"refreshed daily for the week after the update "
                          f"({DAILY_AFTER_A_BUILD_CHANGE_DAYS:g} days)")
        return False, f"refreshed daily while the update is new; last looked {age * 24:.0f} h ago"

    def _build_change_due(self, source: ReferenceSource | None, entry: SourceEntry,
                          now: _dt.datetime) -> tuple[bool, str] | None:
        """What a game update means for a source that asked to hear about one."""
        if source is None or not source.refresh_on_game_build or self.game_build is None:
            return None
        if entry.game_build is None:
            # A copy taken before anybody wrote the build down.  If the build
            # has not moved since this machine last saw one, nothing has
            # changed and its own clock decides when it is next due.
            if self.last_build_seen is not None and int(self.last_build_seen) == int(self.game_build):
                return None
            return True, f"game build changed {entry.game_build} -> {self.game_build}"
        if int(entry.game_build) != int(self.game_build):
            return True, f"game build changed {entry.game_build} -> {self.game_build}"
        # The week of daily refreshes is decided in one place, for every source
        # a game update touches; ``decide`` has already asked.
        return None

    def overdue(self, entry: SourceEntry, now: _dt.datetime) -> bool:
        cadence = self.cadence_days(entry.name)
        age = entry.age_days(now)
        return entry.status == "current" and cadence > 0 and age is not None and age >= cadence

    # ------------------------------------------------------------ refresh --

    def refresh_all(self, names: Sequence[str] = (), *, force: bool = False) -> list[RefreshOutcome]:
        return [self.refresh(source, force=force) for source in self.select(names)]

    def refresh(self, source: ReferenceSource | str, *, force: bool = False) -> RefreshOutcome:
        if isinstance(source, str):
            source = self.source_named(source)
        name = source.name
        now = self.clock.now()
        started = self.clock.monotonic()
        entry = self.manifest.get(name)
        if entry is None:
            entry = self.manifest.set(SourceEntry(name=name, kind=source.kind, confidence=source.confidence))
        entry.kind = entry.kind or source.kind
        entry.confidence = source.confidence

        # 1. plan
        due, why, looked = self.decide(name, now)
        if not due and not force:
            if looked:
                # Something really did go and look, and found nothing to do.
                # Writing that down is what stops a source that is checked daily
                # reading as older every day and overdue for ever.
                entry.last_checked = now.isoformat()
                self._save()
            self.log.info("refresh skipped %s", fields(source=name, reason=why))
            return RefreshOutcome(name, "not_due", why, counts=dict(entry.record_counts))

        # 2. fetch - into staging, never anywhere near the live copy
        staging = self.staging_dir(name)
        staging.mkdir(parents=True, exist_ok=True)
        self.log.info("refresh start %s", fields(source=name, reason="forced" if force and not due else why))
        source.has_live_copy = entry.has_copy
        self._step(name, FETCHING)
        try:
            fetched = source.fetch(staging, self.settings)
        except Exception as exc:  # noqa: BLE001 - every failure is a recorded outcome
            return self._failure(entry, staging, f"could not fetch: {exc}", now, started,
                                 cause=type(exc).__name__)

        # 3. validate
        self._step(name, VERIFYING)
        try:
            validation = source.validate(fetched.path)
        except Exception as exc:  # noqa: BLE001
            validation = Validation(problems=[f"could not read the fetched file: {exc}"])
        problems = list(validation.problems)
        # The contract first: it names what must be there, item by item, and owes
        # nothing to a previous copy - so a first load on a fresh machine gets the
        # same protection as the hundredth on this one.
        if self.settings.reference.check_contracts:
            problems.extend(contract_problems(name, validation.counts, floors=validation.floors,
                                              set_aside=validation.floors_set_aside))
        # Then the count-against-previous check, as a second net behind it.
        # It judges **record counts**: how many things the dataset holds.  A count
        # that is a note - rows nobody could account for, a disagreement between
        # two sources, things the game has not caught up with - may rightly fall to
        # zero, and one that did refused the legendary list on every pass from the
        # moment build 207242 gave the last wiki-only legendary its item
        # (block 5, section 3).  Those are written down, not refused.
        threshold = self.settings.reference.collapse_threshold
        notes = NOT_A_COLLAPSE | {str(key) for key in (validation.notes or ())}
        fell: list[str] = []
        # A copy built by older code is not a yardstick.  When the rules that
        # build a dataset change, its counts change with them, and that is the
        # whole point of the change: block 7's maps-without-tiles check asked the
        # tile service about the corner of each map's rectangle and listed 64
        # maps, and asking about the middle listed 40 - the 24 that left are maps
        # the service draws perfectly well.  The contract above still applies, so
        # a collapse to nothing is still refused; what is not refused is a change
        # the new builder was written to make.
        older = bool(getattr(source, "builds_from_local_data", False)) and \
            int(entry.builder_version or 0) < int(getattr(source, "builder_version", 0) or 0)
        if older:
            self.log.info("%s %s", name, fields(
                built_by=f"version {getattr(source, 'builder_version', 0)}",
                was=f"version {entry.builder_version or 0}",
                note="counts are not compared with a copy the old rules built"))
        if entry.has_copy and not older:
            for key, before in entry.record_counts.items():
                after = validation.counts.get(key)
                if after is None or before <= 0 or after >= before * threshold:
                    continue
                if key in notes:
                    fell.append(f"{key} {before} -> {after}")
                    continue
                problems.append(
                    f"record count collapsed: {key} {before} -> {after} "
                    f"(below {threshold:.0%} of the current copy)"
                )
        if fell:
            # Said out loud, and kept in the manifest beside the copy, because a
            # count falling away is worth seeing even when it is good news.
            self.log.info("%s %s", name, fields(sub_counts_fell="; ".join(fell)))
            entry.notes = [f"{now.date()}: {said}" for said in fell]
        if problems:
            return self._failure(
                entry, staging, "rejected as invalid: " + "; ".join(problems), now, started,
                rejected=True, counts=validation.counts,
            )

        # 4/5. stage + diff
        self._step(name, PUTTING_IN_USE)
        content_hash = source.content_hash(fetched.path)
        size = fetched.path.stat().st_size
        version = fetched.upstream_version or validation.version
        live = self.live_path(source)
        seconds = self.clock.monotonic() - started

        if entry.has_copy and content_hash == entry.content_hash:
            entry.last_verified = now.isoformat()
            entry.status = "current"
            entry.failure_reason = None
            entry.failed_at = None
            entry.failed_under = None
            # It looked, under this build, and found the same data.  Writing the
            # build down is what stops it looking again every hour.
            entry.game_build = self._build_for(source, fetched.game_build) or entry.game_build
            # And the builder: a rebuild by new rules that came out the same is
            # a copy those rules made.  Left at the old version, the legendary
            # list was rebuilt as "builder changed" on every pass for ever.
            if source.builder_version:
                entry.builder_version = source.builder_version
            # ...and the upstream's own version (block 44, section 2): a file rewritten with the same content is the
            # copy in use under its new date.  Left at the old one, a source that compares dates (a marker pack
            # Blish's updater rewrote, the same trails inside) was due again at every pass for ever.
            if version:
                entry.upstream_version = version
            if entry.pending:
                # Upstream now matches what we already serve: nothing to review.
                self._discard_pending(source, entry, "upstream matches the live copy again")
            self._keep_last_good(source, live)
            # The read is accepted: the same as the copy in use (block 46, (a)).
            self._after_accepted(source, fetched.path, now)
            self._clear_staging(staging)
            self._save()
            self.log.info("refresh unchanged %s", fields(source=name, version=version, seconds=round(seconds, 1)))
            return RefreshOutcome(name, "unchanged", "already current", counts=dict(entry.record_counts),
                                  previous_counts=dict(entry.record_counts), version=version, seconds=seconds)

        changes = count_changes(entry.record_counts, validation.counts) if entry.has_copy else []
        if entry.has_copy and live.is_file():
            try:
                changes.extend(source.diff(live, fetched.path))
            except Exception as exc:  # noqa: BLE001 - a diff is a courtesy, not a gate
                changes.append(f"(could not compute a detailed diff: {exc})")
        for line in changes:
            self.log.info("refresh diff %s", fields(source=name, change=line))

        # 6. adopt - or hold for review
        if entry.has_copy and not self.auto_adopt(name):
            pending = self.pending_path(source)
            replace_patiently(fetched.path, pending)
            entry.pending = {
                "file": str(pending.relative_to(self.root)),
                "content_hash": content_hash,
                "upstream_version": version,
                "bytes": size,
                "record_counts": dict(validation.counts),
                "builder_version": source.builder_version or None,
                "fetched_at": now.isoformat(),
                "origin": fetched.origin,
                "game_build": fetched.game_build,
                "schema_version": fetched.schema_version,
                "changes": changes,
            }
            entry.status = "needs_review"
            entry.failure_reason = None
            entry.failed_at = None
            entry.failed_under = None
            self._clear_staging(staging)
            self._save()
            self.log.warning(
                "refresh needs review %s",
                fields(source=name, version=version, changes=len(changes),
                       note="auto_adopt is off; run 'python -m compass review " + name + "'"),
            )
            return RefreshOutcome(name, "needs_review", "held back for review - run 'review' then 'adopt'",
                                  counts=validation.counts, previous_counts=dict(entry.record_counts),
                                  changes=changes, version=version, seconds=seconds)

        previous = live.with_name(live.name + PREVIOUS_SUFFIX)
        try:
            live.parent.mkdir(parents=True, exist_ok=True)
            if source.keep_history and entry.has_copy and live.is_file():
                self._archive(source, entry, live)
            # The copy in use is moved aside rather than overwritten, so that a
            # golden question which no longer answers has something to go back
            # to.  A rename is instant whatever the file weighs.
            if live.is_file():
                replace_patiently(live, previous)
            replace_patiently(fetched.path, live)
        except OSError as exc:
            return self._failure(
                entry, staging,
                f"could not put the new copy in place ({exc}); is the current file open in another program?",
                now, started,
            )

        self._after_adopt(source, live, previous if previous.is_file() else None, now)
        refused = self._questions_refuse(name, live, previous)
        if refused:
            return self._failure(
                entry, staging,
                "the new copy was refused by the golden questions and the copy in use was put "
                "back: " + "; ".join(refused[:3]),
                now, started, rejected=True, counts=validation.counts,
            )
        previous.unlink(missing_ok=True)
        previous = dict(entry.record_counts)
        if source.keep_history and entry.has_copy:
            self._record_changes(source, now, version, changes)
        self._apply(entry, live, content_hash, size, version, validation.counts, fetched.origin, now,
                    game_build=self._build_for(source, fetched.game_build),
                    schema_version=fetched.schema_version,
                    builder_version=source.builder_version or None)
        if entry.pending:
            self._discard_pending(source, entry, "a newer copy was adopted")
        self._keep_last_good(source, live)
        self._clear_staging(staging)
        self._save()
        # The read is accepted - in use, and past the golden questions - and only now (block 46, (a)).
        self._after_accepted(source, live, now)
        self.log.info(
            "refresh adopted %s",
            fields(source=name, version=version, bytes=size, seconds=round(seconds, 1),
                   **{f"count_{k}": v for k, v in validation.counts.items()}),
        )
        return RefreshOutcome(name, "adopted", "loaded" if not previous else "updated",
                              counts=validation.counts, previous_counts=previous,
                              changes=changes, version=version, seconds=seconds)

    def _questions_refuse(self, name: str, live: Path, previous: Path) -> list[str]:
        """Ask the golden questions of what was just put in place.

        A count can hold while the answer it was supposed to support quietly
        changes, so the questions are part of adopting rather than something
        run afterwards by whoever remembers.  If any of them no longer answers
        as written down, the copy that was in use goes back: what is on disk is
        always a copy that answered.
        """
        if self.verify is None:
            return []
        try:
            failures = self.verify(name)
        except Exception as exc:  # noqa: BLE001 - a question that cannot be asked is not a refusal
            self.log.warning("could not ask the golden questions about %s: %s", name, exc)
            return []
        if not failures:
            return []
        if previous.is_file():
            replace_patiently(previous, live)
        else:
            live.unlink(missing_ok=True)       # there was nothing before: leave nothing behind
        return failures

    # ------------------------------------------------------------- review --

    def adopt_pending(self, name: str) -> RefreshOutcome:
        source = self.source_named(name)
        entry = self.manifest.get(name)
        if entry is None or not entry.pending:
            return RefreshOutcome(name, "failed", "nothing is waiting for review")
        pending = self.root / entry.pending["file"]
        if not pending.is_file():
            entry.pending = None
            entry.status = "current" if entry.has_copy else "failed"
            self._save()
            return RefreshOutcome(name, "failed", "the held-back file is missing; run refresh again")
        now = self.clock.now()
        live = self.live_path(source)
        previous = dict(entry.record_counts)
        changes = list(entry.pending.get("changes") or [])
        kept = self._archive(source, entry, live) if (source.keep_history and live.is_file()) else None
        replace_patiently(pending, live)
        if source.keep_history:
            self._record_changes(source, now, entry.pending.get("upstream_version"), changes)
        self._after_adopt(source, live, kept, now)
        info = entry.pending
        self._apply(entry, live, info["content_hash"], info.get("bytes"), info.get("upstream_version"),
                    dict(info.get("record_counts") or {}), info.get("origin", entry.origin), now,
                    game_build=info.get("game_build"), schema_version=info.get("schema_version"),
                    builder_version=source.builder_version or None)
        entry.pending = None
        self._save()
        self._after_accepted(source, live, now)
        self.log.info("adopted %s", fields(source=name, version=entry.upstream_version, by="operator"))
        return RefreshOutcome(name, "adopted", "held-back copy is now in use",
                              counts=dict(entry.record_counts), previous_counts=previous,
                              changes=changes, version=entry.upstream_version)

    def reject_pending(self, name: str) -> RefreshOutcome:
        source = self.source_named(name)
        entry = self.manifest.get(name)
        if entry is None or not entry.pending:
            return RefreshOutcome(name, "failed", "nothing is waiting for review")
        self._discard_pending(source, entry, "rejected by the operator")
        entry.status = "current" if entry.has_copy else "failed"
        self._save()
        return RefreshOutcome(name, "unchanged", "held-back copy discarded; the current copy stays in use",
                              counts=dict(entry.record_counts))

    # ------------------------------------------------------------- status --

    def status_rows(self, now: _dt.datetime | None = None) -> list[dict[str, Any]]:
        """One row per known source, whether or not it has ever been loaded."""
        now = now or self.clock.now()
        rows = []
        for name, source in self.sources.items():
            entry = self.manifest.get(name)
            live = self.live_path(source)
            row: dict[str, Any] = {
                "source": name,
                "group": source.group,
                "description": source.description,
                "confidence": source.confidence,
                "cadence_days": self.cadence_days(name),
                "auto_adopt": self.auto_adopt(name),
            }
            if entry is None or not entry.has_copy:
                row.update(status="never loaded", overdue=False, file_present=False,
                           failure_reason=entry.failure_reason if entry else None)
                rows.append(row)
                continue
            row.update(
                status=entry.status,
                overdue=self.overdue(entry, now),
                last_checked=entry.last_checked,
                file_present=live.is_file(),
                version=entry.upstream_version,
                game_build=entry.game_build,
                fetched_at=entry.fetched_at,
                last_verified=entry.last_verified,
                age_days=entry.age_days(now),
                record_counts=dict(entry.record_counts),
                origin=entry.origin,
                failure_reason=entry.failure_reason,
                pending=dict(entry.pending) if entry.pending else None,
            )
            # Whether our own code has moved on since this copy was built.
            # Asked straight off the two numbers, never through is_due: an
            # ArenaNet source's is_due asks the game's API for the build, and a
            # status screen must not go near the network to draw a row.
            if source.builder_version > (entry.builder_version or 0):
                row["due"] = True
                row["due_reason"] = "builder changed"
            rows.append(row)
        return rows

    # ----------------------------------------------------------- internals --

    def _apply(self, entry: SourceEntry, live: Path, content_hash: str, size: int | None,
               version: str | None, counts: dict[str, int], origin: str, now: _dt.datetime, *,
               game_build: int | None = None, schema_version: str | None = None,
               builder_version: int | None = None) -> None:
        entry.file = str(live.relative_to(self.root))
        entry.content_hash = content_hash
        entry.bytes = size
        entry.upstream_version = version
        entry.record_counts = dict(counts)
        entry.origin = origin
        entry.game_build = game_build
        entry.schema_version = schema_version
        entry.builder_version = builder_version
        entry.fetched_at = now.isoformat()
        entry.last_verified = now.isoformat()
        entry.adopted_at = now.isoformat()
        entry.status = "current"
        entry.failure_reason = None
        entry.failed_at = None
        entry.failed_under = None

    def _failure(self, entry: SourceEntry, staging: Path, reason: str, now: _dt.datetime,
                 started: float, *, rejected: bool = False, counts: dict[str, int] | None = None,
                 cause: str = "") -> RefreshOutcome:
        """Keep the existing copy, say why the new one was not used, carry on.

        Staging is left alone so a source that saved progress can resume.
        """
        entry.failure_reason = reason
        entry.failed_at = now.isoformat()
        # Under which game build and by which code (block 44, section 1(h)): a source that asks to wait tries again
        # at the next game update - or with newer code - never at the next hourly pass (``failed_at_this_build``).
        source = self.sources.get(entry.name)
        entry.failed_under = {"game_build": self.game_build or self.last_build_seen,
                              "builder_version": int(getattr(source, "builder_version", 0) or 0),
                              "how": "refused" if rejected else "failed"}
        if entry.has_copy:
            entry.status = "needs_review" if entry.pending else "stale"
        else:
            entry.status = "failed"
        if rejected:
            self._clear_staging(staging)      # nothing worth resuming in a rejected file
        self._save()
        seconds = self.clock.monotonic() - started
        note = "existing copy kept" if entry.has_copy else "nothing loaded"
        self.log.warning("refresh %s %s", "rejected" if rejected else "failed",
                         fields(source=entry.name, reason=reason, note=note, seconds=round(seconds, 1)))
        message = f"{reason} ({note})"
        return RefreshOutcome(entry.name, "rejected" if rejected else "failed", message, cause=cause,
                              counts=dict(counts or {}), previous_counts=dict(entry.record_counts), seconds=seconds)

    def _keep_last_good(self, source: ReferenceSource, live: Path) -> None:
        """A whole copy of the adopted file beside it, for the source that asks for one."""
        if not source.keeps_last_good or not live.is_file():
            return
        good = live.with_name(live.name + ".last-good")
        tmp = good.with_name(good.name + ".tmp")
        try:
            shutil.copyfile(live, tmp)
            replace_patiently(tmp, good)
        except OSError as exc:
            self.log.warning("could not keep a last good copy of %s: %s", source.name, exc)

    def _archive(self, source: ReferenceSource, entry: SourceEntry, live: Path) -> Path:
        """Copy the outgoing live file under history/, named by the day it was adopted.

        One per day at most: what these are for is answering "when did this
        first appear" and "how long was it away", and a day is the resolution
        those questions have.  A second adoption on the same day would replace
        a copy that still answers them, so it does not.
        """
        history = self.source_dir(source.name) / HISTORY_DIRNAME
        history.mkdir(parents=True, exist_ok=True)
        day = str(entry.adopted_at or entry.fetched_at or "unknown")[:10]
        target = history / f"{day}{live.suffix or '.json'}"
        if not target.exists():
            shutil.copy2(live, target)
        return target

    def _after_adopt(self, source: ReferenceSource, live: Path, previous: Path | None,
                     now: _dt.datetime) -> None:
        """Let the source write down what changed.  Never a reason to fail."""
        try:
            source.after_adopt(self, live, previous, now)
        except Exception as exc:  # noqa: BLE001 - a note about a copy is not the copy
            self.log.warning("could not note what %s changed: %s", source.name, exc)

    def _after_accepted(self, source: ReferenceSource, read: Path, now: _dt.datetime) -> None:
        """Let the source act on a read that is accepted (block 46, (a)).  Never a reason to fail."""
        try:
            source.after_accepted(self, read, now)
        except Exception as exc:  # noqa: BLE001 - what follows an accepted read never unmakes it
            self.log.warning("could not finish what %s's accepted read leaves to do: %s", source.name, exc)

    def _record_changes(self, source: ReferenceSource, now: _dt.datetime, version: str | None,
                        changes: list[str]) -> None:
        """Append one line per adoption to changes.jsonl - the change feed."""
        path = self.source_dir(source.name) / CHANGES_FILENAME
        with path.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"adopted_at": now.isoformat(), "version": version, "changes": changes}) + "\n")

    def changes_log(self, name: str) -> list[dict[str, Any]]:
        path = self.source_dir(name) / CHANGES_FILENAME
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _discard_pending(self, source: ReferenceSource, entry: SourceEntry, why: str) -> None:
        pending = self.root / entry.pending["file"] if entry.pending else None
        if pending is not None and pending.is_file():
            pending.unlink()
        entry.pending = None
        self.log.info("pending copy discarded %s", fields(source=source.name, reason=why))

    @staticmethod
    def _clear_staging(staging: Path) -> None:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)

    def _save(self) -> None:
        self.manifest.save(self.clock.now())


__all__ = [
    "DAILY_AFTER_A_BUILD_CHANGE_DAYS",
    "ReferenceSource", "ReferenceStore", "RefreshOutcome", "RefreshError",
    "Fetched", "Validation", "sha256_of", "count_changes", "GROUPS", "NOT_A_COLLAPSE",
    "HISTORY_DIRNAME", "CHANGES_FILENAME",
    "FETCHING", "VERIFYING", "PUTTING_IN_USE",
    "LAST_BUILD_FILENAME", "last_build_path", "read_last_build", "write_last_build",
]
