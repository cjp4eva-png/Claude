"""The source ``snowcrows-rotations``: the rotations pulled once per game build (rotation 1, sections 1 and 2).

The refresh job runs it like the build-only sources, inside its hourly pass - never on a clock of its own.
It is due ONLY when something new needs reading (``is_due``): no builds.json yet; the game build moved
(every pulled build is read again, once); a build matched or picked that has no file; a file made by older
code (made again from the sources kept on this PC - no request); a simulator preset whose up-to-date flag
turned false at the last read of its manifest.  At the same game build with nothing new it is not due, and
makes no request at all.

ONE PASS (``fetch``):

1. THE LIST: Snow Crows' benchmarks list, one request per game build (kept with its game build in
   ``rotation-sources/benchmarks.json``);
2. THE MATCH: every character of the newest characters record matched to a build of the list
   (:mod:`compass.rotations.match`) - into ``builds.json``;
3. THE PULLS: for each build that matters to him - the likeliest of a character's list, picked, or among the
   builds of the same elite specialisation offered to a character no build matches (so his pick on the game PC
   finds it read; block 42's section 2(b) left this set as it was) -
   its Snow Crows page, its benchmark log's JSON (dps.report) and the simulator's three preset files
   (Kadenar/gw2-combat-simulator: the profession's manifest once per pass, the build's and the rotation's
   files), one request a second, each written in ``requests.log``.  A page or a log that changed shape is
   refused (:mod:`compass.rotations.shapes`) and the build's old file kept;
4. THE FILES: ``<profession>/<slug>.json`` made (:mod:`compass.rotations.build`) and put in place when
   builds.json is adopted.

THE HOSTS, and nothing else: snowcrows.com, dps.report, raw.githubusercontent.com.  The simulator's files
are kept under ``rotation-sources`` on this PC for him alone, never published.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urlparse

from gw2api.settings import Settings
from gw2api.storage import write_json_atomically

from ..everywhere import LOOP_NOT_TIMED
from ..http import HttpClient, HttpError
from ..words import counted
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from . import (BUILDS_FILENAME, CANNOT_READ_THE, DIRNAME, REQUESTS_LOG, SOURCE_NAME, SOURCES_DIRNAME, build_path,
               sources_folder)
from . import build as build_module
from . import match as match_module
from . import shapes
from .skills import Reference

BENCHMARKS_URL = "https://snowcrows.com/benchmarks"
LOG_JSON_URL = "https://dps.report/getJson?permalink={permalink}"
#: A request for a build's benchmark log starts so: a "not found" for one is the log's, never the page's (block 46, (e)).
LOG_JSON_PREFIX = LOG_JSON_URL.split("{", 1)[0]
SIMULATOR_RAW = "https://raw.githubusercontent.com/Kadenar/gw2-combat-simulator/main/"
SIMULATOR_MANIFEST = SIMULATOR_RAW + "data/gw2/builds/{profession}/manifest.json"
#: The only hosts the puller asks (section 0 of the block).
HOSTS = ("snowcrows.com", "dps.report", "raw.githubusercontent.com")
#: One request a second, whatever the host.
GAP_SECONDS = 1.0
#: Builds in a row whose page or log could not be downloaded before a pass gives up (block 43, section 3): the
#: site is not answering - the old copy is kept and the next pass tries again.  Peu's rule (block 42, 1(b)).
SILENT_BUILDS_GIVE_UP = 3
#: What the site answers for a page that is gone: refused in plain words, never "not read yet" for ever.
GONE = (404, 410)
#: A plain User-Agent: who asks and why.
USER_AGENT = "GW2Compass-rotations/1 (personal use; one read per game build)"
#: The staging folder's name for the files that go into place when builds.json is adopted.
NEXT_DIRNAME = "next"
#: How builds.json's characters are kept apart from its builds.
WHAT = ("The builds that matter to him: every character of the newest characters record with its pick list - the "
        "Snow Crows benchmark builds of its elite specialisation, the ones its active bar matches (profession, elite "
        "specialisation, weapon sets) first, the likeliest as 'matched' - or the sentence that says none matches; "
        "his pick decides the build, never the match; and every build read, at which game build.")


def _now() -> _dt.datetime:
    return _dt.datetime.now(tz=_dt.timezone.utc)


class Puller:
    """Every request of a pass: one a second, a plain User-Agent, only the three hosts, each ATTEMPT written in
    requests.log, retries included (block 42, section 2(f)) - when, the host, the path, the status and the bytes
    (the answer's and, when the site says, the wire's), and the problem of an attempt that was not kept."""

    def __init__(self, log_path: Path, *, http: HttpClient | None = None, settings: Settings | None = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 now: Callable[[], _dt.datetime] = _now) -> None:
        self.log_path = Path(log_path)
        if http is None and settings is not None:
            http = HttpClient.from_settings(settings, user_agent=USER_AGENT, throttle_seconds=GAP_SECONDS,
                                            max_attempts=2)
        self.http = http
        self.sleep, self.clock, self.now = sleep, clock, now
        self._last = -1e9
        self.made = 0
        self.lock = threading.Lock()

    def get(self, url: str) -> bytes:
        host = urlparse(url).netloc.lower()
        if host not in HOSTS:
            raise RefreshError(f"{host} is not one of the rotation puller's hosts ({', '.join(HOSTS)})")
        if self.http is None:
            raise RefreshError("no web client for the rotation puller")
        with self.lock:
            gap = GAP_SECONDS - (self.clock() - self._last)
            if gap > 0:
                self.sleep(gap)
            self._last = self.clock()
            tried = [0]

            def attempt(status: int | None, size: int, headers: Any, problem: str) -> None:
                # One line per attempt, retries included (block 42, section 2(f); the rotation check's 176).
                tried[0] += 1
                self.made += 1
                wire = headers.get("Content-Length") if headers is not None and hasattr(headers, "get") else None
                self._write(host, url, int(status or 0), size if not problem else 0, wire, problem)

            try:
                response = self.http.get(url, headers={"User-Agent": USER_AGENT}, on_attempt=attempt)
            except Exception as exc:  # noqa: BLE001 - written down (when no attempt said it), then raised as it came
                if not tried[0]:
                    self.made += 1
                    self._write(host, url, int(getattr(exc, "status", 0) or 0), 0, None, str(exc))
                raise
            return response.body

    def _write(self, host: str, url: str, status: int, size: int, wire: Any, why: str) -> None:
        parts = urlparse(url)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        line = "\t".join([self.now().astimezone().isoformat(timespec="seconds"), host, path, str(status or "error"),
                          str(size), str(wire or ""), why])
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.log_path.is_file()
        with self.log_path.open("a", encoding="utf-8") as handle:
            if new:
                handle.write("time\thost\tpath\tstatus\tbytes\twire bytes\tproblem\n")
            handle.write(line + "\n")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _keep(path: Path, data: bytes, *, packed: bool = False) -> None:
    """A source as it came, kept on this PC (packed when it is big)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(gzip.compress(data) if packed else data)
    os.replace(part, path)


def _kept(path: Path, *, packed: bool = False) -> bytes | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    return gzip.decompress(data) if packed else data


class WaitsFor(shapes.ShapeChanged):
    """A page Compass reads, held up only by a dataset of the reference not on this PC yet (block 43, section 3: a
    revenant's two legends need the game's legends list, api-legends): refused in plain words, and read again as
    soon as the dataset is there - not at the next game build."""

    def __init__(self, reason: str, dataset: str) -> None:
        super().__init__(reason)
        self.dataset = dataset


class LogGone(shapes.ShapeChanged):
    """A build whose benchmark log dps.report no longer holds (its "not found", block 46, (e)): refused like a page no
    reader reads, and its row opens with the log - "Compass cannot read this build's log: its log is not on dps.report
    (404)" (block 47, (b))."""


def loop_timed(document: Mapping[str, Any]) -> bool:
    """Whether a build read has its loop timed by its own benchmark log: some step of the loop found among the log's
    casts, and the log's DPS read (the golden question's own test since rotation 1)."""
    return bool((document.get("loop_in_the_log") or {}).get("matched")) and bool((document.get("log") or {}).get("dps"))


def pick_list_counts(answered: list[Mapping[str, Any]], builds: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    """Every build of every pick list (the matched one with them), counted once: how many, how many read (a file),
    how many Compass cannot read (a refusal written down) - block 43, section 3."""
    slugs = {c["slug"] for entry in answered for c in entry.get("choices") or ()}
    slugs |= {entry["matched"]["slug"] for entry in answered if entry.get("matched")}
    read = {s for s in slugs if (builds.get(s) or {}).get("file")}
    cannot = {s for s in slugs - read if (builds.get(s) or {}).get("cannot_read")}
    return {"builds": len(slugs), "read": len(read), "cannot be read": len(cannot),
            "not read yet": len(slugs - read - cannot)}


class SnowCrowsRotationsSource(ReferenceSource):
    name = SOURCE_NAME
    kind = "http"
    group = "web"
    confidence = "curated"
    description = ("the rotations of the Snow Crows benchmark builds his characters' bars match: the page's gear, "
                   "food, utility, precast and loop, timed by the benchmark log (dps.report) and ordered by the "
                   "Combat Simulator's preset, read once per game build")
    live_filename = BUILDS_FILENAME
    #: The folder under the reference directory (the pipeline's ``source_dir``): reference\rotations, beside
    #: the per-build files, not a folder named after the source.
    folder = DIRNAME
    default_cadence_days = 0
    default_auto_adopt = True
    refresh_on_game_build = True
    is_due_looks_upstream = False
    builder_version = build_module.MADE_BY
    #: A revenant's two legends are read with the game's legends list: when both are due, the list is read first
    #: (block 44, section 1(c); his 274) - the first pass after an install read the builds before it and left the
    #: ten revenant builds "not read on this PC yet" for an hour.
    reads_first = ("api-legends",)
    #: EVERY build of every character's pick list is read at a game update (block 43, section 3; his 241: "how would
    #: this work when I'm on my laptop"), so no pick ever says "not read yet" on any PC and nothing has to travel - a
    #: pick made on CHINO-DESKTOP never reaches this PC's pass.  False: rotation 1's set (the likeliest of each list,
    #: his pick, the whole list of a character no build matches), for a test that wants it.
    pull_every_choice = True
    #: Rotation 1's switch inside that older set: the whole list of a character whose bar no build matches.
    pull_the_choices = True

    def __init__(self, http: HttpClient | None = None, *, puller: Puller | None = None,
                 archive_dir: str | Path | None = None, addon_dir: str | Path | None = None,
                 only: Any = None, now: Callable[[], _dt.datetime] = _now,
                 characters_of: Callable[[], tuple[list[dict[str, Any]], str, str]] | None = None) -> None:
        self.http = http
        self.puller = puller
        self.archive_dir = archive_dir
        self.addon_dir = addon_dir
        #: Tests and truths: pull only the builds whose slug is in this set (None: every build that matters).
        self.only = set(only) if only is not None else None
        self.now = now
        #: The characters record's reader (a test's own; None: the newest account record of the archive).
        self.characters_of = characters_of
        self.game_build: int | None = None
        self.last_pass: dict[str, Any] = {}

    # -- where things are -------------------------------------------------------

    def _reference(self, settings: Settings) -> Path:
        return Path(settings.reference.directory)

    def _puller(self, settings: Settings) -> Puller:
        if self.puller is None:
            from ..http import HttpClient as _Client

            http = self.http or _Client.from_settings(settings, user_agent=USER_AGENT, throttle_seconds=GAP_SECONDS,
                                                      max_attempts=2)
            self.puller = Puller(self._reference(settings) / DIRNAME / REQUESTS_LOG, http=http)
        return self.puller

    def _archive(self, settings: Settings) -> Path:
        return Path(self.archive_dir or settings.storage.directory)

    def _characters(self, settings: Settings) -> tuple[list[dict[str, Any]], str, str]:
        if self.characters_of is not None:
            return self.characters_of()
        return match_module.newest_characters(self._archive(settings))

    def _addon(self) -> Path | None:
        if self.addon_dir is not None:
            return Path(self.addon_dir)
        from ..overlay import addon_note_path

        there, _ = addon_note_path()
        return there.parent if there is not None else None

    # -- due --------------------------------------------------------------------

    def is_due(self, entry: Any, now: _dt.datetime, store: Any) -> tuple[bool, str] | None:
        self.game_build = store.game_build or store.last_build_seen
        # A copy refused or failed is tried again at the NEXT GAME UPDATE - or with newer code - never at the next
        # hourly pass (block 44, section 1(h); keep it internal): the copy refused at 22:05 on 2 October was asked
        # for again every hour, 352 requests to the three sites the first time.
        waits = store.failed_at_this_build(entry, self) if hasattr(store, "failed_at_this_build") else ""
        if waits:
            return False, waits
        live = store.live_path(self)
        said = _read_json(live)
        if not isinstance(said, Mapping):
            return True, "never loaded"
        if self.game_build is not None and said.get("game_build") != self.game_build:
            return True, f"game build changed {said.get('game_build')} -> {self.game_build}"
        settings = store.settings
        reference = self._reference(settings)
        wanted = self._wanted(settings, said)
        # A refusal waits for the next game build - or for newer code, which reads the page kept here again; a build
        # that waited only for a dataset of the reference (the game's legends list, block 43 section 3) is read again
        # as soon as that dataset is on this PC.
        refused = {slug for slug, b in (said.get("builds") or {}).items()
                   if b.get("refused_at_game_build") is not None and b.get("refused_at_game_build") == self.game_build
                   and int(b.get("refused_by") or 0) >= build_module.MADE_BY
                   and not (b.get("waits_for") and (reference / str(b["waits_for"])).is_dir())}
        missing = [slug for slug, row in wanted.items()
                   if slug not in refused and not build_path(reference, row["profession"], slug).is_file()]
        if missing:
            return True, f"{counted(len(missing), 'build')} matched, picked or offered with no file: {', '.join(sorted(missing))}"
        older = []
        for slug, row in wanted.items():
            if slug in refused:
                continue
            made = _read_json(build_path(reference, row["profession"], slug))
            if not isinstance(made, Mapping) or int(made.get("made_by") or 0) < build_module.MADE_BY:
                older.append(slug)
            elif isinstance(made.get("simulator"), Mapping) and made["simulator"].get("up_to_date") is False \
                    and made.get("game_build") == self.game_build and said.get("simulator_flags", {}).get(slug) is True:
                older.append(slug)
        if older:
            return True, f"{counted(len(older), 'build file')} to make again: {', '.join(sorted(older))}"
        return False, f"nothing new: {counted(len(wanted), 'build')} read at game build {said.get('game_build')}"

    def _wanted(self, settings: Settings, live: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
        """The builds that matter now: from the newest characters record and the kept list (no request)."""
        reference = self._reference(settings)
        kept = _read_json(sources_folder(reference) / "benchmarks.json")
        rows = list((kept or {}).get("rows") or ()) if isinstance(kept, Mapping) else []
        if not rows:
            return {b["slug"]: b for b in ((live or {}).get("builds") or {}).values()} if live else {}
        characters, _, _ = self._characters(settings)
        answered = match_module.match(characters, rows, Reference(reference), match_module.read_picks(self._addon()))
        return self._to_pull(answered)

    def _to_pull(self, answered: list[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        """Every build of every character's pick list (block 43, section 3; ``pull_every_choice``), the likeliest of
        each list first; with ``pull_every_choice`` off, rotation 1's set as block 42 left it."""
        wanted: dict[str, dict[str, Any]] = {}
        for entry in answered:
            if entry.get("matched"):
                wanted[entry["matched"]["slug"]] = dict(entry["matched"])
            for choice in entry.get("choices") or ():
                if self.pull_every_choice or choice["slug"] == entry.get("pick") or (
                        self.pull_the_choices and entry.get("specialisation") and not entry.get("matched")):
                    wanted.setdefault(choice["slug"], dict(choice))
        if self.only is not None:
            wanted = {slug: row for slug, row in wanted.items() if slug in self.only}
        return wanted

    # -- the pass -----------------------------------------------------------------

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        reference = self._reference(settings)
        kept_dir = sources_folder(reference)
        now = self.now()
        game_build = self.game_build
        puller = self._puller(settings)
        asked_before = puller.made
        said: dict[str, Any] = {"made": 0, "kept": 0, "refused": [], "made_again": 0, "not_downloaded": []}
        silent = 0
        live = _read_json(reference / DIRNAME / BUILDS_FILENAME)
        live = live if isinstance(live, Mapping) else {}

        # 1. the list, once per game build
        list_doc = _read_json(kept_dir / "benchmarks.json")
        if not isinstance(list_doc, Mapping) or list_doc.get("game_build") != game_build or not list_doc.get("rows"):
            body = puller.get(BENCHMARKS_URL)
            rows = shapes.benchmarks(body.decode("utf-8", "replace"))
            _keep(kept_dir / "benchmarks.html.gz", body, packed=True)
            list_doc = {"read_at": now.isoformat(), "game_build": game_build, "url": BENCHMARKS_URL, "rows": rows}
            write_json_atomically(kept_dir / "benchmarks.json", list_doc)
        rows = list(list_doc["rows"])
        by_slug = {r["slug"]: r for r in rows}

        # 2. the match
        characters, read_at, record_file = self._characters(settings)
        if not characters:
            raise RefreshError("no characters record to match the builds against (the account record has not read "
                               "the characters yet)")
        ref = Reference(reference)
        answered = match_module.match(characters, rows, ref, match_module.read_picks(self._addon()))
        wanted = self._to_pull(answered)

        # 3. the pulls, 4. the files - each into staging, put in place at adoption
        nxt = staging / NEXT_DIRNAME
        if nxt.exists():
            shutil.rmtree(nxt, ignore_errors=True)
        manifests: dict[str, list[dict[str, Any]] | None] = {}
        builds: dict[str, Any] = {}
        flags: dict[str, Any] = {}
        for slug, chosen in sorted(wanted.items(), key=lambda kv: (by_slug.get(kv[0], {}).get("rank") or 999)):
            row = by_slug.get(slug, chosen)
            target = build_path(reference, row["profession"], slug)
            old = _read_json(target)
            old = old if isinstance(old, Mapping) else None
            fresh = old is not None and old.get("game_build") == game_build \
                and int(old.get("made_by") or 0) >= build_module.MADE_BY
            if fresh:
                said["kept"] += 1
                builds[slug] = self._index(row, old, "read before, at this game build")
                flags[slug] = (old.get("simulator") or {}).get("up_to_date")
                continue
            before = (live.get("builds") or {}).get(slug) or {}
            refused_here = before.get("refused_at_game_build") == game_build
            if refused_here and int(before.get("refused_by") or 0) >= build_module.MADE_BY and not (
                    before.get("waits_for") and (reference / str(before["waits_for"])).is_dir()):
                # Refused at this game build by this code: carried over as it was, with no request - it is read again
                # at the next game build (or as soon as the dataset it waits for is here), never at the next pass.
                builds[slug] = dict(before)
                continue
            try:
                try:
                    document, order = self._one(row, ref, puller, manifests, kept_dir, now, game_build,
                                                offline=(old is not None and old.get("game_build") == game_build)
                                                or refused_here)
                except HttpError as exc:
                    if getattr(exc, "status", None) not in GONE:
                        raise
                    if str(getattr(exc, "url", "") or "").startswith(LOG_JSON_PREFIX):
                        # It is the build's benchmark log dps.report no longer holds, not its page (block 46, (e)).
                        raise LogGone(f"its log is not on dps.report ({exc.status})") from None
                    # The site answered that the page is gone: refused in plain words, like a page no reader reads.
                    raise shapes.ShapeChanged(f"its page is not on the site any more ({exc.status})") from None
            except HttpError as exc:
                # One build not downloaded (block 43, section 3: a pass reads every build of every pick list, about
                # 308 requests): that build alone is "not read yet" and asked for again at the next pass - three in a
                # row and the site is not answering, so the pass gives up, its old copy kept, tried at the next pass.
                silent += 1
                said["not_downloaded"].append(f"{slug}: {exc}")
                builds[slug] = (self._index(row, old, f"kept: the new read could not be downloaded ({exc})")
                                if old is not None else
                                {"slug": slug, "name": shapes.full_name(row), "profession": row["profession"],
                                 "file": None, "said": f"not read yet: {exc}"})
                if silent >= SILENT_BUILDS_GIVE_UP:
                    # ...and tried again at the next game update, never at the next hourly pass (block 44, section
                    # 1(h); keep it internal): a failed copy waits for the build to move (``is_due``).
                    raise RefreshError(f"{counted(silent, 'build')} in a row could not be downloaded: gave up after "
                                       f"three in a row; tried again at the next game update (the last: {exc})") from None
                continue
            except (shapes.ShapeChanged, RefreshError, ValueError) as exc:
                silent = 0
                said["refused"].append(f"{slug}: {exc}")
                if old is not None:
                    builds[slug] = self._index(row, old, f"kept: the new read was refused ({exc})")
                else:
                    # Never silent (block 43, section 3): the reason, in the reader's own plain words, for the pick
                    # list's row - "Compass cannot read this build's page: <reason>", or "... this build's log:
                    # <reason>" when the log is what is missing (block 47, (b)).
                    builds[slug] = {"slug": slug, "name": shapes.full_name(row), "profession": row["profession"],
                                    "file": None, "said": f"refused: {exc}", "cannot_read": str(exc)}
                    if isinstance(exc, LogGone):
                        builds[slug][CANNOT_READ_THE] = "log"
                # Read again at the next game build, never at the next pass: a refusal is not "nothing read yet" -
                # but a build held up only by a dataset not on this PC yet is read again as soon as it is there.
                builds[slug]["refused_at_game_build"] = game_build
                builds[slug]["refused_by"] = build_module.MADE_BY
                if isinstance(exc, WaitsFor):
                    builds[slug]["waits_for"] = exc.dataset
                continue
            silent = 0
            out = nxt / row["profession"] / f"{slug}.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(document, indent=1, ensure_ascii=False), encoding="utf-8")
            write_json_atomically(kept_dir / row["profession"] / slug / "order.json", order)
            said["made"] += 1
            builds[slug] = self._index(row, document, "read now")
            flags[slug] = (document.get("simulator") or {}).get("up_to_date")

        ready = {slug for slug, b in builds.items() if b.get("file")}
        for entry in answered:
            for choice in entry.get("choices") or ():
                choice["ready"] = choice["slug"] in ready
                if not choice["ready"] and (builds.get(choice["slug"]) or {}).get("cannot_read"):
                    choice["cannot_read"] = builds[choice["slug"]]["cannot_read"]
            if entry.get("matched"):
                entry["matched"]["ready"] = entry["matched"]["slug"] in ready
        document = {"what": WHAT, "game_build": game_build, "made_at": now.isoformat(),
                    "characters_record": {"read_at": read_at, "file": Path(record_file).name if record_file else ""},
                    "list": {"url": BENCHMARKS_URL, "read_at": list_doc.get("read_at"), "rows": len(rows),
                             "game_build": list_doc.get("game_build")},
                    # The pick lists' builds counted (block 43, section 3): the health page's refresh row says them -
                    # "rotations: 154 builds, 131 read, 23 cannot be read".
                    "counts": pick_list_counts(answered, builds),
                    "characters": answered, "builds": builds, "simulator_flags": flags,
                    # A pass a test or a truth limited to some builds says so: the others were never asked for.
                    "limited_to": sorted(self.only) if self.only is not None else None,
                    "this_pass": {"requests": puller.made - asked_before, "made": said["made"], "kept": said["kept"],
                                  "refused": said["refused"], "not_downloaded": said["not_downloaded"]}}
        self.last_pass = dict(document["this_pass"])
        staging.mkdir(parents=True, exist_ok=True)
        path = staging / BUILDS_FILENAME
        path.write_text(json.dumps(document, indent=1, ensure_ascii=False), encoding="utf-8")
        return Fetched(path=path, origin=BENCHMARKS_URL, game_build=game_build,
                       upstream_version=f"{len(builds)} builds, {len(answered)} characters, game build {game_build}")

    def _index(self, row: Mapping[str, Any], document: Mapping[str, Any], said: str) -> dict[str, Any]:
        # A build whose loop its log does not time is KEPT, with its own words on its row (block 44, section 1(h)):
        # "Condition Evoker Specialized Elements - Scepter & Focus" refused the whole copy of 2 October 22:05.
        return {"slug": row["slug"], "name": document.get("name") or shapes.full_name(row),
                "profession": row["profession"], "file": f"{row['profession']}/{row['slug']}.json",
                "game_build": document.get("game_build"), "read_at": document.get("read_at"),
                "dps": (document.get("log") or {}).get("dps"), "said": said,
                **({} if loop_timed(document) else {"not_timed": LOOP_NOT_TIMED})}

    def _one(self, row: Mapping[str, Any], ref: Reference, puller: Puller, manifests: dict[str, Any],
             kept_dir: Path, now: _dt.datetime, game_build: int | None, *, offline: bool) -> tuple[dict, dict]:
        """One build read (or, made again by newer code at the same game build, from what is kept here)."""
        here = kept_dir / row["profession"] / row["slug"]
        sources: dict[str, Any] = {"page": row["url"]}
        page_bytes = _kept(here / "page.html.gz", packed=True) if offline else None
        if page_bytes is None:
            page_bytes = puller.get(row["url"])
            # Kept as it came before it is read: a page refused for its shape can be looked at without asking again.
            _keep(here / "page.html.gz", page_bytes, packed=True)
        page = shapes.build_page(page_bytes.decode("utf-8", "replace"))
        if "heal" not in page["bar"] and page["bar"].get("legends"):
            # A revenant's two legends, read into their skills with the game's legends list (block 43, section 3) -
            # before the log is asked for: a page held up by the list costs no request beyond itself.
            try:
                page["bar"] = ref.legend_bar(page["bar"]["legends"])
            except LookupError as exc:
                raise WaitsFor(str(exc).strip('"\''), "api-legends") from None
        sources["log"] = f"https://dps.report/{page['log']}"
        sources["log_json"] = LOG_JSON_URL.format(permalink=page["log"])
        log_bytes = _kept(here / "log.json.gz", packed=True) if offline else None
        if log_bytes is None:
            log_bytes = puller.get(sources["log_json"])
            _keep(here / "log.json.gz", log_bytes, packed=True)
        log = shapes.log(json.loads(log_bytes.decode("utf-8", "replace")))

        # The simulator: the profession's manifest once a pass, then the build's two files when it has a preset.
        preset = None
        profession = row["profession"]
        if profession not in manifests:
            manifests[profession] = None
            kept_manifest = _kept(kept_dir / "simulator" / profession / "manifest.json") if offline else None
            try:
                raw = kept_manifest if kept_manifest is not None else puller.get(
                    SIMULATOR_MANIFEST.format(profession=profession))
                manifests[profession] = shapes.preset_manifest(json.loads(raw.decode("utf-8")))
                _keep(kept_dir / "simulator" / profession / "manifest.json", raw)
            except Exception as exc:  # noqa: BLE001 - the simulator's files are the order, never the build itself
                manifests[profession] = None
                sources["simulator_problem"] = f"the simulator's manifest was not read: {exc}"
        for one in manifests.get(profession) or ():
            if one["snowcrows_url"].rstrip("/") == row["url"].rstrip("/"):
                try:
                    files = {}
                    for part in ("build", "rotation"):
                        kept_file = _kept(here / f"simulator-{part}.json") if offline else None
                        raw = kept_file if kept_file is not None else puller.get(SIMULATOR_RAW + one[part])
                        files[part] = json.loads(raw.decode("utf-8"))
                        _keep(here / f"simulator-{part}.json", raw)
                    preset = dict(one, build_file=shapes.preset_build(files["build"]),
                                  rotation_list=shapes.preset_rotation(files["rotation"]))
                    sources["simulator"] = [SIMULATOR_RAW + one["build"], SIMULATOR_RAW + one["rotation"]]
                except Exception as exc:  # noqa: BLE001 - as above
                    sources["simulator_problem"] = f"the simulator's preset was not read: {exc}"
                break
        else:
            if manifests.get(profession) is not None:
                sources["simulator"] = None
                sources["simulator_problem"] = "the simulator has no preset for this build"
        return build_module.make(row, page, log, ref, read_at=now.isoformat(), game_build=game_build,
                                 preset=preset, sources=sources)

    # -- the pipeline's other half -----------------------------------------------------

    def validate(self, path: Path) -> Validation:
        result = Validation()
        said = _read_json(path)
        if not isinstance(said, Mapping) or not isinstance(said.get("characters"), list):
            result.problems.append("builds.json is not the rotations' own document (no characters)")
            return result
        characters = said["characters"]
        builds = said.get("builds") or {}
        result.counts = {"characters": len(characters),
                         "matched": sum(1 for c in characters if c.get("matched")),
                         "builds": sum(1 for b in builds.values() if b.get("file")),
                         "benchmark_list": int((said.get("list") or {}).get("rows") or 0),
                         "refused": len((said.get("this_pass") or {}).get("refused") or ())}
        result.notes = {"matched", "builds", "refused"}
        if not characters:
            result.problems.append("no character in the characters record")
        elif not any(b.get("file") for b in builds.values()) and said.get("limited_to") is None:
            # The ONE reason a copy of builds is refused (block 44, section 1(h)): it holds no build at all.  One
            # build's trouble - a page no reader reads, a log that does not time its loop - is said on its own row.
            # (A pass a test or a truth limited to some builds never asked for the others: never refused for that.)
            result.problems.append("the copy holds no build: not one build of the pick lists was read")
        nxt = path.parent / NEXT_DIRNAME
        for build in builds.values():
            if build.get("said") == "read now" and not (nxt / build["file"]).is_file():
                result.problems.append(f"{build['slug']} was read but its file is not in staging")
        return result

    def content_hash(self, path: Path) -> str:
        """builds.json without its own clock: a pass that read nothing new is "unchanged"."""
        import hashlib

        said = _read_json(path) or {}
        slim = {k: v for k, v in said.items() if k not in ("made_at", "this_pass")}
        return "sha256:" + hashlib.sha256(json.dumps(slim, sort_keys=True).encode()).hexdigest()

    def after_adopt(self, store: Any, live: Path, previous: Path | None, now: _dt.datetime) -> None:
        """The files read in this pass, put in place beside builds.json (each whole: written beside, renamed)."""
        nxt = store.staging_dir(self.name) / NEXT_DIRNAME
        if not nxt.is_dir():
            return
        for path in sorted(nxt.rglob("*.json")):
            target = live.parent / path.relative_to(nxt)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, target)
        shutil.rmtree(nxt, ignore_errors=True)


__all__ = ["SnowCrowsRotationsSource", "Puller", "WaitsFor", "LogGone", "pick_list_counts", "BENCHMARKS_URL", "LOG_JSON_URL",
           "SIMULATOR_RAW", "SIMULATOR_MANIFEST", "HOSTS", "GAP_SECONDS", "USER_AGENT"]
