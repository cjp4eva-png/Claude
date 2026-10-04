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

from ..everywhere import LOOP_NOT_TIMED, ROTATION_NOT_READ_YET
from ..http import HttpClient, HttpError
from ..words import counted
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from . import (BUILDS_FILENAME, CANNOT_READ_THE, DIRNAME, REQUESTS_LOG, SOURCE_NAME, SOURCES_DIRNAME, build_path,
               cannot_read_words, sources_folder)
from . import accessibuilds
from . import build as build_module
from . import match as match_module
from . import shapes, sites
from .shapes import weapon_sets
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
WHAT = ("The builds that matter to him: every character of the newest characters record with its pick list - every "
        "build of its profession from the four sites (Snow Crows' benchmark builds and AccessiBuilds, MetaBattle, "
        "GuildJen, aw2.help), the low intensity ones first, then the specialisations alphabetically (the core "
        "profession's last), within each the sites in a fixed order and the ones its active bar matches first; the WvW "
        "builds apart - the likeliest as 'matched', or the sentence that says none matches; his pick decides the "
        "build, never the match; and every Snow Crows build read, at which game build.")


def _now() -> _dt.datetime:
    return _dt.datetime.now(tz=_dt.timezone.utc)


class Puller:
    """Every request of a pass: one a second, a plain User-Agent, only the three hosts, each ATTEMPT written in
    requests.log, retries included (block 42, section 2(f)) - when, the host, the path, the status and the bytes
    (the answer's and, when the site says, the wire's), and the problem of an attempt that was not kept."""

    def __init__(self, log_path: Path, *, http: HttpClient | None = None, settings: Settings | None = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
                 now: Callable[[], _dt.datetime] = _now, hosts: tuple[str, ...] = HOSTS,
                 session: Any = None) -> None:
        self.log_path = Path(log_path)
        if http is None and settings is not None:
            http = HttpClient.from_settings(settings, user_agent=USER_AGENT, throttle_seconds=GAP_SECONDS,
                                            max_attempts=2)
        self.http = http
        #: The hosts this puller may ask - Snow Crows' three, or one build site's own (block 49).
        self.hosts = tuple(hosts)
        #: A page's own script call (Snow Crows' list loading more rows, block 49): the page's GET for its cookies
        #: and token, then its POST - a session that keeps the cookies (``Session``), a test's own.
        self.session = session
        self.sleep, self.clock, self.now = sleep, clock, now
        self._last = -1e9
        self.made = 0
        self.lock = threading.Lock()

    def _gap(self) -> None:
        gap = GAP_SECONDS - (self.clock() - self._last)
        if gap > 0:
            self.sleep(gap)
        self._last = self.clock()

    def session_call(self, method: str, url: str, *, body: bytes | None = None,
                     headers: Mapping[str, str] | None = None) -> bytes:
        """One request of a page's own script call, through a session that keeps the cookies the page's GET set (block
        49: Snow Crows' list loads its rows beyond 20 by a POST to /livewire/update) - one a second, written in
        requests.log like every other."""
        host = urlparse(url).netloc.lower()
        if host not in self.hosts:
            raise RefreshError(f"{host} is not one of the rotation puller's hosts ({', '.join(self.hosts)})")
        if self.session is None:
            self.session = Session()
        with self.lock:
            self._gap()
            self.made += 1
            try:
                status, data = self.session.request(method, url, body=body,
                                                    headers={"User-Agent": USER_AGENT, **dict(headers or {})})
            except Exception as exc:  # noqa: BLE001 - written down, then raised as it came
                self._write(host, f"{url} ({method})", int(getattr(exc, "code", 0) or 0), 0, None, str(exc))
                raise
            self._write(host, url + ("" if method == "GET" else f" ({method})"), status, len(data), None, "")
            if status >= 400:
                raise HttpError(f"could not download {url}: HTTP {status}", url=url, status=status)
            return data

    def get(self, url: str) -> bytes:
        host = urlparse(url).netloc.lower()
        if host not in self.hosts:
            raise RefreshError(f"{host} is not one of the rotation puller's hosts ({', '.join(self.hosts)})")
        if self.http is None:
            raise RefreshError("no web client for the rotation puller")
        with self.lock:
            self._gap()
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


class Session:
    """A page's own script call: GET and POST through one cookie jar (block 49) - the standard library's, nothing
    else; the proxy settings of this PC's environment apply as to every request of Compass."""

    def __init__(self, timeout: float = 60.0) -> None:
        import http.cookiejar
        import urllib.request

        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.timeout = timeout

    def request(self, method: str, url: str, *, body: bytes | None = None,
                headers: Mapping[str, str] | None = None) -> tuple[int, bytes]:
        import urllib.error
        import urllib.request

        request = urllib.request.Request(url, data=body, method=method.upper())
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        request.add_header("Accept-Encoding", "gzip")
        try:
            with self.opener.open(request, timeout=self.timeout) as answer:
                raw = answer.read()
                if (answer.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return int(answer.status), raw
        except urllib.error.HTTPError as exc:
            return int(exc.code), b""

    def cookie(self, name: str) -> str:
        return next((c.value for c in self.jar if c.name == name), "")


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


def counts_by_site(answered: list[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """Every build of every pick list - the raid and open world ones and the WvW ones - counted once by its site:
    how many, how many read (a rotation on the strip) - block 49, section 5."""
    seen: dict[str, Mapping[str, Any]] = {}
    for entry in answered:
        for choice in list(entry.get("choices") or ()) + list(entry.get("choices_wvw") or ()):
            seen.setdefault(choice["slug"], choice)
    counts: dict[str, dict[str, int]] = {}
    for choice in seen.values():
        site = counts.setdefault(str(choice.get("site") or sites.SNOW_CROWS), {"builds": 0, "read": 0})
        site["builds"] += 1
        site["read"] += 1 if choice.get("ready") else 0
    return counts


def pick_list_counts(answered: list[Mapping[str, Any]], builds: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    """Every Snow Crows build of every pick list (the matched one with them), counted once: how many, how many read (a
    file), how many Compass cannot read (a refusal written down) - block 43, section 3."""
    slugs = {c["slug"] for entry in answered for c in list(entry.get("choices") or ()) + list(entry.get("choices_wvw") or ())
             if c.get("site") in (None, sites.SNOW_CROWS)}
    slugs |= {entry["matched"]["slug"] for entry in answered if entry.get("matched")
              and entry["matched"].get("site") in (None, sites.SNOW_CROWS)}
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
        # Snow Crows' AccessiBuilds - its low intensity builds (block 49, section 1(a)): their list read at this game
        # build, and every one of its builds' files made by this code.
        accessi = said.get("accessibuilds")
        if not isinstance(accessi, Mapping) or self.game_build not in (accessi.get("game_build"),
                                                                       accessi.get("tried_at_game_build")):
            return True, f"the AccessiBuilds list is not read at game build {self.game_build}"
        stale = [slug for slug, b in (said.get("builds") or {}).items() if b.get("accessibuild") and b.get("file")
                 and int((_read_json(reference / DIRNAME / b["file"]) or {}).get("made_by") or 0) < build_module.MADE_BY]
        if stale:
            return True, f"{counted(len(stale), 'build file')} to make again: {', '.join(sorted(stale))}"
        # Another site's copy newer than the pick lists made from it (block 49, section 3): the lists made again, with
        # no request for what is read already.
        _, stamps = self._site_rows(reference)
        moved = sorted(site for site, made in stamps.items() if (said.get("sites") or {}).get(site) != made)
        if moved:
            return True, f"the build sites' copies changed: {', '.join(moved)}"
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
        """Every Snow Crows benchmark build of every character's pick list (block 43, section 3; ``pull_every_choice``),
        the likeliest of each list first; with ``pull_every_choice`` off, rotation 1's set as block 42 left it.  The
        other sites' builds and the AccessiBuilds are read by their own passes (block 49), never here."""
        def benchmark(build: Mapping[str, Any]) -> bool:
            return build.get("site") in (None, sites.SNOW_CROWS) and not str(build.get("slug") or "").startswith(
                sites.SLUG_MARK[sites.SNOW_CROWS])

        wanted: dict[str, dict[str, Any]] = {}
        for entry in answered:
            if entry.get("matched") and benchmark(entry["matched"]):
                wanted[entry["matched"]["slug"]] = dict(entry["matched"])
            for choice in entry.get("choices") or ():
                if not benchmark(choice):
                    continue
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

        # 1b. the AccessiBuilds list - Snow Crows' low intensity builds - once per game build (block 49, section 1(a))
        accessi_doc = self._accessibuilds_list(puller, kept_dir, now, game_build, live)

        # 2. the match
        characters, read_at, record_file = self._characters(settings)
        if not characters:
            raise RefreshError("no characters record to match the builds against (the account record has not read "
                               "the characters yet)")
        ref = Reference(reference)
        # Every build of the character's profession from the four sites (block 49, section 3): the benchmark builds,
        # the AccessiBuilds of the list just read, and the other sites' builds of their copies in use.
        site_rows, site_stamps = self._site_rows(reference)
        answered = match_module.match(characters, rows, ref, match_module.read_picks(self._addon()),
                                      others=self._accessi_rows(accessi_doc) + site_rows)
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
                    builds[slug]["updated"] = builds[slug].get("updated") or self._page_words(kept_dir, row)
                else:
                    # Never silent (block 43, section 3): the reason, in the reader's own plain words, for the pick
                    # list's row - "Compass cannot read this build's page: <reason>", or "... this build's log:
                    # <reason>" when the log is what is missing (block 47, (b)).
                    builds[slug] = {"slug": slug, "name": shapes.full_name(row), "profession": row["profession"],
                                    "file": None, "said": f"refused: {exc}", "cannot_read": str(exc),
                                    # A page no reader reads still says when it was updated (block 49, 1(a)).
                                    "updated": self._page_words(kept_dir, row), "site": sites.SNOW_CROWS,
                                    "mode": sites.RAID, "low_intensity": False}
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

        # 3b. the AccessiBuilds' pages - every one, at a game update (block 49, sections 1(a) and 2(c)): each kept here
        # as it came, its file made beside the benchmark builds' with the slug "accessibuilds-<its own>".
        for row in accessi_doc.get("rows") or ():
            if self.only is not None and sites.slug_for(sites.SNOW_CROWS, row["slug"]) not in self.only:
                continue
            try:
                builds_entry = self._accessibuild(row, ref, puller, kept_dir, nxt, now, game_build, live, said)
            except HttpError as exc:
                silent += 1
                said["not_downloaded"].append(f"{row['slug']}: {exc}")
                if silent >= SILENT_BUILDS_GIVE_UP:
                    raise RefreshError(f"{counted(silent, 'build')} in a row could not be downloaded: gave up after "
                                       f"three in a row; tried again at the next game update (the last: {exc})") \
                        from None
                continue
            silent = 0
            builds[builds_entry["slug"]] = builds_entry

        # Each entry of every pick list with its words (block 49, section 3; his 337): ready, why not, the site's own
        # updated words, its APM - "<name> · <site> · <updated words> · <n> apm".
        by_site = {b["slug"]: b for b in site_rows}
        for entry in answered:
            for choice in list(entry.get("choices") or ()) + list(entry.get("choices_wvw") or ()):
                self._fill(choice, builds.get(choice["slug"]) or by_site.get(choice["slug"]) or {})
            if entry.get("matched"):
                self._fill(entry["matched"], builds.get(entry["matched"]["slug"]) or
                           by_site.get(entry["matched"]["slug"]) or {})
        document = {"what": WHAT, "game_build": game_build, "made_at": now.isoformat(),
                    "characters_record": {"read_at": read_at, "file": Path(record_file).name if record_file else ""},
                    "list": {"url": BENCHMARKS_URL, "read_at": list_doc.get("read_at"), "rows": len(rows),
                             "game_build": list_doc.get("game_build")},
                    # Snow Crows' AccessiBuilds list - its low intensity builds (block 49, section 1(a)).
                    "accessibuilds": {"url": accessibuilds.LIST_URL, "read_at": accessi_doc.get("read_at"),
                                      "rows": len(accessi_doc.get("rows") or ()),
                                      "game_build": accessi_doc.get("game_build"),
                                      "loaded more": accessi_doc.get("loaded more", 0),
                                      # Tried at this game build: a list that could not be read is asked for again
                                      # at the next game update, never at the next pass.
                                      "tried_at_game_build": game_build,
                                      **({"problem": accessi_doc["problem"]} if accessi_doc.get("problem") else {})},
                    # The pick lists' builds counted (block 43, section 3): the health page's refresh row says them -
                    # "rotations: 154 builds, 131 read, 23 cannot be read" - the Snow Crows ones; and since block 49
                    # every site's, "Snow Crows 154 builds (142 read), aw2.help 73 (61 read), ...".
                    "counts": pick_list_counts(answered, builds),
                    "counts_by_site": counts_by_site(answered),
                    # The other sites' copies the pick lists were made from: a newer one makes them again (``is_due``).
                    "sites": site_stamps,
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
                # The page's own words (block 49, section 1(a); his 336): "Updated <date>, <section> - <month year>
                # Balance" - and the build's place among the four sites'.
                "updated": str(document.get("updated") or ""), "site": sites.SNOW_CROWS,
                "mode": str(document.get("mode") or sites.RAID), "low_intensity": bool(document.get("low_intensity")),
                **({} if loop_timed(document) else {"not_timed": LOOP_NOT_TIMED})}

    def _site_rows(self, reference: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Every build of the three other sites' copies in use (block 49), and when each copy was made."""
        from .site_source import SITE_SOURCES, site_index

        rows: list[dict[str, Any]] = []
        stamps: dict[str, Any] = {}
        for cls in SITE_SOURCES:
            index = site_index(reference, cls)
            if not index:
                continue
            stamps[cls.site] = index.get("made_at")
            rows.extend(dict(b) for b in (index.get("builds") or {}).values()
                        if b.get("profession") and not b.get("not_read_in_this_pass"))
        return rows, stamps

    @staticmethod
    def _accessi_rows(accessi_doc: Mapping[str, Any]) -> list[dict[str, Any]]:
        """The AccessiBuilds of the list as pick list rows (their words come with their pages)."""
        return [{"slug": sites.slug_for(sites.SNOW_CROWS, r["slug"]), "site": sites.SNOW_CROWS, "accessibuild": True,
                 "name": f"{r['name']} - {r['weapons']}" if r.get("weapons") else r["name"],
                 "profession": r["profession"], "specialisation": r.get("specialisation"), "url": r["url"],
                 "mode": accessibuilds.MODE, "low_intensity": True, "weapons": weapon_sets(r.get("weapons") or ""),
                 "rank": index + 1} for index, r in enumerate(accessi_doc.get("rows") or ())]

    @staticmethod
    def _fill(choice: dict[str, Any], build: Mapping[str, Any]) -> None:
        """A pick list entry's readiness, reason and words from the build as read (block 49, section 3)."""
        from ..everywhere import choice_words

        benchmark = choice.get("site") in (None, sites.SNOW_CROWS) and not build.get("accessibuild")
        choice["ready"] = bool(build.get("file"))
        if benchmark:
            says = cannot_read_words(build) if not build.get("file") else (build.get("not_timed") or "")
            if not choice["ready"] and build.get("cannot_read"):
                choice["cannot_read"] = build["cannot_read"]
        else:
            says = str(build.get("says") or "")
        if not choice["ready"] and not says:
            says = ROTATION_NOT_READ_YET.format(build=choice.get("name"))
        choice["says"] = says
        choice["updated"] = str(build.get("updated") or choice.get("updated") or "")
        choice["kind"] = str(build.get("kind") or ("loop" if benchmark else ""))
        if build.get("file"):
            choice["file"] = build["file"]
        apm = build.get("apm_words") or choice.get("apm_words") or ""
        choice["words"] = choice_words(str(choice.get("name") or ""), str(choice.get("site") or sites.SNOW_CROWS),
                                       choice["updated"], apm or None, readable=choice["ready"])

    def _page_words(self, kept_dir: Path, row: Mapping[str, Any]) -> str:
        """A benchmark build's page words from its page kept here ("" when none is kept or it says none)."""
        data = _kept(kept_dir / row["profession"] / row["slug"] / "page.html.gz", packed=True)
        return accessibuilds.page_words(data.decode("utf-8", "replace"))["words"] if data else ""

    # -- the AccessiBuilds (block 49, sections 1(a) and 2(c)) -------------------------------

    def _accessibuilds_list(self, puller: Puller, kept_dir: Path, now: _dt.datetime, game_build: int | None,
                            live: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Snow Crows' AccessiBuilds list, once per game build (kept as ``accessibuilds.json``): one request - and,
        when the list's component says it has more rows, the page's own loadMore call (a GET of the page for its
        cookies and token, then the POST), as many times as it says there is more."""
        kept = _read_json(kept_dir / "accessibuilds.json")
        if isinstance(kept, Mapping) and kept.get("game_build") == game_build and kept.get("rows"):
            return dict(kept)
        tried = ((live or {}).get("accessibuilds") or {}) if isinstance(live, Mapping) else {}
        if game_build is not None and tried.get("tried_at_game_build") == game_build and tried.get("problem"):
            # Tried at this game build and not read: asked for again at the next game update, never at the next pass.
            said = dict(kept) if isinstance(kept, Mapping) else {"rows": [], "game_build": None, "read_at": None}
            said["problem"] = str(tried["problem"])
            return said
        try:
            return self._read_accessibuilds_list(puller, kept_dir, now, game_build)
        except (HttpError, shapes.ShapeChanged, RefreshError) as exc:
            # A list that cannot be read now leaves the one read before in use (the contracts' way), said on the pass;
            # with none read before, the contract's floor judges the copy.
            said = dict(kept) if isinstance(kept, Mapping) else {"rows": [], "game_build": None, "read_at": None}
            said["problem"] = f"the AccessiBuilds list could not be read now: {exc}"
            return said

    def _read_accessibuilds_list(self, puller: Puller, kept_dir: Path, now: _dt.datetime,
                                 game_build: int | None) -> dict[str, Any]:
        body = puller.get(accessibuilds.LIST_URL)
        _keep(kept_dir / "accessibuilds.html.gz", body, packed=True)
        page = body.decode("utf-8", "replace")
        rows = accessibuilds.build_list(page)
        token, snapshot, more = accessibuilds.list_component(page)
        loaded = 0
        if more and snapshot:
            # What the page's own script does: its GET for the cookies and the token, then loadMore until no more.
            page = puller.session_call("GET", accessibuilds.LIST_URL).decode("utf-8", "replace")
            token, snapshot, more = accessibuilds.list_component(page)
            while more and snapshot and loaded < accessibuilds.MOST_LOAD_MORE:
                answer = puller.session_call(
                    "POST", accessibuilds.LIVEWIRE_URL, body=accessibuilds.load_more_call(token, snapshot),
                    headers={"Content-Type": "application/json", "X-Livewire": "true", "Accept": "*/*",
                             "Origin": "https://snowcrows.com", "Referer": accessibuilds.LIST_URL,
                             "X-XSRF-TOKEN": (puller.session.cookie("XSRF-TOKEN") if puller.session else "")})
                loaded += 1
                html, snapshot, more = accessibuilds.load_more_answer(answer)
                rows = accessibuilds.build_list(html) or rows
        doc = {"read_at": now.isoformat(), "game_build": game_build, "url": accessibuilds.LIST_URL,
               "rows": accessibuilds.checked(rows), "loaded more": loaded}
        write_json_atomically(kept_dir / "accessibuilds.json", doc)
        return doc

    def _accessibuild(self, row: Mapping[str, Any], ref: Reference, puller: Puller, kept_dir: Path, nxt: Path,
                      now: _dt.datetime, game_build: int | None, live: Mapping[str, Any],
                      said: dict[str, Any]) -> dict[str, Any]:
        """One AccessiBuild read into its file (kind "priority") - or kept with the reader's own words."""
        from ..everywhere import CANNOT_READ_THE_PAGE

        slug = sites.slug_for(sites.SNOW_CROWS, row["slug"])
        here = kept_dir / "accessibuilds" / row["profession"] / row["slug"]
        old = (live.get("builds") or {}).get(slug) or {}
        offline = old.get("game_build") == game_build and game_build is not None
        page_bytes = _kept(here / "page.html.gz", packed=True) if offline else None
        if page_bytes is None:
            page_bytes = puller.get(row["url"])
            _keep(here / "page.html.gz", page_bytes, packed=True)
        text = page_bytes.decode("utf-8", "replace")
        spec = str(row.get("specialisation") or "")
        build = sites.entry(site=sites.SNOW_CROWS, slug=slug, url=row["url"], name=f"{row['name']} - {row['weapons']}"
                            if row.get("weapons") else row["name"], mode=accessibuilds.MODE,
                            profession=row["profession"], specialisation=spec, updated="", low_intensity=True,
                            low_marks=["AccessiBuilds"], role=", ".join(row.get("roles") or ()),
                            weapons=weapon_sets(row.get("weapons") or ""), rank=int(row.get("rank") or 0))
        build.update({"accessibuild": True, "game_build": game_build, "read_at": now.isoformat()})
        try:
            page = shapes.build_page(text, benchmark=False)
            if "heal" not in page["bar"]:
                raise shapes.ShapeChanged("the page has no bar of five Compass reads")
            rotation = accessibuilds.rotation(text)
        except shapes.ShapeChanged as exc:
            build.update({"says": CANNOT_READ_THE_PAGE.format(reason=exc), "cannot_read": str(exc), "file": None})
            said["refused"].append(f"{slug}: {exc}")
            return build
        build["updated"] = page["words"]["words"]
        build["chat_code"] = accessibuilds.chat_code(text)
        build["bar"] = dict(page["bar"])
        build["rotation_form"] = rotation.get("form") or ""
        if rotation.get("kind") != sites.PRIORITY or len(rotation.get("steps") or ()) < sites.FEWEST_STEPS:
            build["says"] = f"{sites.NO_ROTATION}: {rotation.get('why') or 'fewer than two steps of it name a skill'}"
            return build
        document = build_module.make_accessibuild(build, page, rotation, ref, read_at=now.isoformat(),
                                                  game_build=game_build)
        out = nxt / row["profession"] / f"{slug}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(document, indent=1, ensure_ascii=False), encoding="utf-8")
        said["made"] += 1
        build.update({"kind": sites.PRIORITY, "steps": len(rotation["steps"]),
                      "file": f"{row['profession']}/{slug}.json", "said": "read now"})
        return build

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
                         # Snow Crows' AccessiBuilds list - its low intensity builds (block 49, section 1(a)).
                         "accessibuilds": int((said.get("accessibuilds") or {}).get("rows") or 0),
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
