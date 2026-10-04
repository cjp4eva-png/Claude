"""The three build sites as sources of the refresh job (block 49, section 1; his rule "keep it internal").

``aw2-rotations``, ``metabattle-rotations`` and ``guildjen-rotations`` - each read like the Snow Crows source, inside
the refresh job's hourly pass and never on a clock of its own:

* DUE (``is_due``) only when something new needs reading: no copy yet (the install's first pass); the game build moved
  (the lists and every build page read again, once); a copy made by older code (made again from the pages kept on this
  PC - no request).  A read refused or failed waits for the NEXT game update, the copy in use kept (the contracts'
  way).  At the same game build with nothing new it is not due and asks nothing.
* ONE PASS (``fetch``): the site's lists (one request each), then every build page on them (one request each - aw2.help
  sends every page's body in its feed, so it is read in three requests), ONE REQUEST A SECOND AT MOST, each written in
  ``requests.log`` as the rotations' requests are; every page kept as it came under ``rotation-sources/<site>/`` (on
  this PC only, never published), so the next pass made by newer code asks nothing.  A page no reader reads is kept
  with its reason; a page that cannot be downloaded is said, and three in a row give the pass up (the copy in use
  kept, tried again at the next game update).
* THE COPY (``<site>.json`` in reference\\rotations, and each build's file ``<profession>/<slug>.json``): every build
  read, with the fields of :func:`compass.rotations.sites.entry` - and refused as a COLLAPSE when it holds under half
  the builds, or under half the readable rotations, of the copy in use; the copy in use kept.
"""

from __future__ import annotations

import datetime as _dt
import json
import shutil
from pathlib import Path
from typing import Any, Callable, Mapping

from gw2api.settings import Settings
from gw2api.storage import write_json_atomically

from ..http import HttpClient, HttpError
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from ..words import counted
from . import DIRNAME, REQUESTS_LOG, sources_folder
from . import aw2, guildjen, metabattle, sites
from .shapes import ShapeChanged
from .skills import Reference
from .source import GAP_SECONDS, GONE, SILENT_BUILDS_GIVE_UP, USER_AGENT, Puller, _keep, _kept, _read_json

NEXT_DIRNAME = "next"
#: A read with fewer than half the builds - or half the readable rotations - of the copy in use is refused.
COLLAPSE_SHARE = 0.5


def _now() -> _dt.datetime:
    return _dt.datetime.now(tz=_dt.timezone.utc)


class SiteRotationsSource(ReferenceSource):
    """One build site, read once at a game update (the module's words); a subclass says where its lists are and how
    its pages read."""

    site = ""
    #: The folder of its kept pages under rotation-sources, and the stem of its copy's file.
    dirname = ""
    hosts: tuple[str, ...] = ()
    kind = "http"
    group = "web"
    confidence = "curated"
    folder = DIRNAME
    default_cadence_days = 0
    default_auto_adopt = True
    refresh_on_game_build = True
    is_due_looks_upstream = False
    builder_version = sites.SITE_MADE_BY
    #: The game's own lists a build is read with: its skills, professions (weapons) and specialisations.
    reads_first = ("api-skills", "api-professions", "api-specializations")

    def __init__(self, http: HttpClient | None = None, *, puller: Puller | None = None,
                 now: Callable[[], _dt.datetime] = _now, only: Any = None) -> None:
        self.http = http
        self.puller = puller
        self.now = now
        #: Tests and truths: read only the build pages whose site slug is in this set (None: every build listed).
        self.only = set(only) if only is not None else None
        self.game_build: int | None = None
        self.last_pass: dict[str, Any] = {}

    # -- where things are -------------------------------------------------------

    def _reference(self, settings: Settings) -> Path:
        return Path(settings.reference.directory)

    def _kept_dir(self, settings: Settings) -> Path:
        return sources_folder(self._reference(settings)) / self.dirname

    def _puller(self, settings: Settings) -> Puller:
        if self.puller is None:
            http = self.http or HttpClient.from_settings(settings, user_agent=USER_AGENT,
                                                         throttle_seconds=GAP_SECONDS, max_attempts=2)
            self.puller = Puller(self._reference(settings) / DIRNAME / REQUESTS_LOG, http=http, hosts=self.hosts)
        return self.puller

    # -- due --------------------------------------------------------------------

    def is_due(self, entry: Any, now: _dt.datetime, store: Any) -> tuple[bool, str] | None:
        self.game_build = store.game_build or store.last_build_seen
        waits = store.failed_at_this_build(entry, self) if hasattr(store, "failed_at_this_build") else ""
        if waits:
            return False, waits
        said = _read_json(store.live_path(self))
        if not isinstance(said, Mapping):
            return True, "never loaded"
        if self.game_build is not None and said.get("game_build") != self.game_build:
            return True, f"game build changed {said.get('game_build')} -> {self.game_build}"
        if int(said.get("made_by") or 0) < sites.SITE_MADE_BY:
            return True, "made by older code: made again from the pages kept here, no request"
        return False, (f"nothing new: {counted(len(said.get('builds') or {}), 'build')} read at game build "
                       f"{said.get('game_build')}")

    # -- what a site says (its subclass) -------------------------------------------

    def lists(self, read: Callable[[str, str], str]) -> list[dict[str, Any]]:
        """Every build row of the site's lists, in order; ``read(name, url)`` gives a list's text."""
        raise NotImplementedError

    def body(self, row: Mapping[str, Any], read_page: Callable[[str, str], str]) -> str:
        """A build's page (or its body); ``read_page(slug, url)`` gives a page's text."""
        return read_page(row["slug"], row["url"])

    def read(self, row: Mapping[str, Any], text: str, ref: Reference) -> tuple[dict[str, Any], dict[str, Any]]:
        """(the build's entry, its rotation as read) from its page."""
        raise NotImplementedError

    # -- the pass -----------------------------------------------------------------

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        reference = self._reference(settings)
        kept = self._kept_dir(settings)
        now = self.now()
        game_build = self.game_build
        puller = self._puller(settings)
        asked_before = puller.made
        live = _read_json(reference / DIRNAME / self.live_filename)
        live = live if isinstance(live, Mapping) else {}
        # Made again by newer code at the same game build: from the pages kept here, no request.
        offline = bool(live) and live.get("game_build") == game_build and game_build is not None
        said: dict[str, Any] = {"pages read": 0, "pages kept": 0, "refused": [], "not_downloaded": []}
        lists_read: list[dict[str, Any]] = []

        def read_list(name: str, url: str) -> str:
            path = kept / f"list-{name}.html.gz"
            data = _kept(path, packed=True) if offline else None
            if data is None:
                data = puller.get(url)
                _keep(path, data, packed=True)
            text = data.decode("utf-8", "replace")
            lists_read.append({"name": name, "url": url, "bytes": len(data)})
            return text

        def read_page(slug: str, url: str) -> str:
            path = kept / "pages" / f"{slug}.html.gz"
            data = _kept(path, packed=True) if offline else None
            if data is None:
                data = puller.get(url)
                _keep(path, data, packed=True)
                said["pages read"] += 1
            else:
                said["pages kept"] += 1
            return data.decode("utf-8", "replace")

        rows = self.lists(read_list)
        for index, row in enumerate(rows):
            row.setdefault("rank", index + 1)
        ref = self._ref = Reference(reference)
        nxt = staging / NEXT_DIRNAME
        if nxt.exists():
            shutil.rmtree(nxt, ignore_errors=True)
        builds: dict[str, dict[str, Any]] = {}
        silent = 0
        for row in rows:
            slug = row["slug"]
            if slug in builds:
                if row["mode"] not in builds[slug]["modes"]:
                    builds[slug]["modes"].append(row["mode"])
                continue
            if self.only is not None and slug not in self.only:
                # A pass a test or a truth limited to some pages never asked for the others: listed, not read.
                builds[slug] = self._refused(row, "not read in this pass (a test's or a truth's)")
                builds[slug]["not_read_in_this_pass"] = True
                continue
            try:
                text = self.body(row, read_page)
            except HttpError as exc:
                if getattr(exc, "status", None) in GONE:
                    silent = 0
                    builds[slug] = self._refused(row, f"its page is not on the site any more ({exc.status})")
                    said["refused"].append(f"{slug}: {builds[slug]['says']}")
                    continue
                silent += 1
                said["not_downloaded"].append(f"{slug}: {exc}")
                builds[slug] = self._refused(row, f"its page could not be downloaded ({exc})")
                if silent >= SILENT_BUILDS_GIVE_UP:
                    raise RefreshError(f"{counted(silent, 'page')} in a row could not be downloaded: gave up after "
                                       f"three in a row; tried again at the next game update (the last: {exc})") \
                        from None
                continue
            silent = 0
            try:
                build, rotation = self.read(row, text, ref)
            except (ShapeChanged, ValueError, KeyError) as exc:
                builds[slug] = self._refused(row, str(exc))
                said["refused"].append(f"{slug}: {exc}")
                continue
            document = sites.read_into(build, rotation, ref, read_at=now.isoformat(), game_build=game_build)
            if document is not None:
                out = nxt / build["profession"] / f"{build['slug']}.json"
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(json.dumps(document, indent=1, ensure_ascii=False), encoding="utf-8")
            builds[slug] = build
        counts = sites.counts_of(builds)
        document = {
            "what": (f"Every build of {self.site}'s lists, read once at a game update: its mode, name, profession, "
                     "specialisation, role, the site's own updated words, the low intensity mark, the APM where the "
                     "site states it, the chat code, the page's bar, and its rotation as Compass reads it - or why "
                     "it cannot."),
            "site": self.site, "game_build": game_build, "made_at": now.isoformat(), "made_by": sites.SITE_MADE_BY,
            "lists": lists_read, "counts": counts,
            # The copy in use's counts: a read under half of them is refused as a collapse (``validate``).
            "previous": dict(live.get("counts") or {}) or None,
            "builds": {build["slug"]: build for build in builds.values()},
            # A pass a test or a truth limited to some pages says so: the others were never asked for.
            "limited_to": sorted(self.only) if self.only is not None else None,
            "this_pass": {"requests": puller.made - asked_before, **said, "made from the kept pages": offline}}
        self.last_pass = dict(document["this_pass"])
        staging.mkdir(parents=True, exist_ok=True)
        path = staging / self.live_filename
        path.write_text(json.dumps(document, indent=1, ensure_ascii=False), encoding="utf-8")
        return Fetched(path=path, origin=", ".join(item["url"] for item in lists_read), game_build=game_build,
                       upstream_version=f"{len(builds)} builds, {counts['read']} read, game build {game_build}")

    def _refused(self, row: Mapping[str, Any], reason: str) -> dict[str, Any]:
        """A build of the lists whose page Compass cannot read: listed, with the reader's own words."""
        from ..everywhere import CANNOT_READ_THE_PAGE

        # The list's own words name its specialisation (MetaBattle's title, the icon of aw2.help and GuildJen): the
        # build is offered to the characters of that profession all the same.
        profession, spec = sites.profession_of_words(self._ref, str(row.get("specialisation_words") or ""))
        build = sites.entry(site=self.site, slug=sites.slug_for(self.site, row["slug"]), url=row["url"],
                            name=str(row.get("name") or ""), mode=row["mode"], modes=row.get("modes") or (),
                            profession=profession, specialisation=spec, updated="",
                            low_intensity=bool(row.get("low_intensity")), rank=int(row.get("rank") or 0))
        build["says"] = CANNOT_READ_THE_PAGE.format(reason=reason)
        build["cannot_read"] = reason
        return build

    # -- the pipeline's other half -----------------------------------------------------

    def validate(self, path: Path) -> Validation:
        result = Validation()
        said = _read_json(path)
        if not isinstance(said, Mapping) or not isinstance(said.get("builds"), Mapping):
            result.problems.append(f"{path.name} is not the {self.site} builds' own document (no builds)")
            return result
        counts = dict(said.get("counts") or {})
        result.counts = {"builds": int(counts.get("builds") or 0), "read": int(counts.get("read") or 0),
                         "lists": len(said.get("lists") or ()),
                         "low intensity": sum(1 for b in said["builds"].values() if b.get("low_intensity"))}
        # The counts are judged here, by the block's rule (under half of the copy in use), never by the pipeline's
        # general share: a site's list may fairly lose a few builds at a patch.
        result.notes = set(result.counts)
        if not result.counts["builds"]:
            result.problems.append(f"the copy holds no build: {self.site}'s lists read as empty")
        previous = said.get("previous") or {}
        for key in ("builds", "read"):
            before, after = int(previous.get(key) or 0), result.counts[key]
            if before and after < before * COLLAPSE_SHARE:
                result.problems.append(f"record count collapsed: {key} {before:,} -> {after:,} (under half of the "
                                       f"copy in use)")
        nxt = path.parent / NEXT_DIRNAME
        for build in said["builds"].values():
            if build.get("file") and not (nxt / build["file"]).is_file():
                result.problems.append(f"{build['slug']} was read but its file is not in staging")
        return result

    def content_hash(self, path: Path) -> str:
        import hashlib

        said = _read_json(path) or {}
        slim = {k: v for k, v in said.items() if k not in ("made_at", "this_pass", "previous")}
        for build in (slim.get("builds") or {}).values():
            build.pop("read_at", None)
        return "sha256:" + hashlib.sha256(json.dumps(slim, sort_keys=True).encode()).hexdigest()

    def after_adopt(self, store: Any, live: Path, previous: Path | None, now: _dt.datetime) -> None:
        """The build files read in this pass, put in place beside the copy (each whole: written beside, renamed)."""
        import os

        nxt = store.staging_dir(self.name) / NEXT_DIRNAME
        if not nxt.is_dir():
            return
        for path in sorted(nxt.rglob("*.json")):
            target = live.parent / path.relative_to(nxt)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, target)
        shutil.rmtree(nxt, ignore_errors=True)


def _profession_and_spec(ref: Reference, specs: list[int], profession: str = "") -> tuple[str, str]:
    found, spec = sites.specialisation_of(ref, specs, profession)
    if not found:
        raise ShapeChanged("the page's trait lines are none Compass's reference knows")
    return found, spec


class Aw2RotationsSource(SiteRotationsSource):
    """aw2.help - its low intensity builds (:mod:`compass.rotations.aw2`): three requests a game update."""

    name = "aw2-rotations"
    live_filename = "aw2.json"
    site = sites.AW2
    dirname = "aw2"
    hosts = aw2.HOSTS
    description = ("aw2.help's low intensity builds: every build of its tags list with its date, its \"Balance\" "
                   "words, its low intensity tags and APM, its body from the site's feed - read once at a game update")

    def lists(self, read: Callable[[str, str], str]) -> list[dict[str, Any]]:
        tags = aw2.tags(read("tags", aw2.TAGS_URL))
        categories = aw2.categories(read("categories", aw2.CATEGORIES_URL))
        self._bodies = aw2.feed(read("atom", aw2.FEED_URL))
        rows = []
        for slug, build in tags.items():
            modes = [aw2.CATEGORY_MODE[c] for c in categories.get(slug) or () if c in aw2.CATEGORY_MODE] or [sites.RAID]
            rows.append(dict(build, slug=slug, mode=modes[0], modes=modes, name=build["title"],
                             specialisation_words=build.get("icon") or ""))
        return rows

    def body(self, row: Mapping[str, Any], read_page: Callable[[str, str], str]) -> str:
        found = getattr(self, "_bodies", {}).get(row["slug"])
        if found is not None:
            return found
        # A build the feed does not carry: its own page, one request.
        return aw2.body_of_page(read_page(row["slug"], row["url"]))

    def read(self, row: Mapping[str, Any], text: str, ref: Reference) -> tuple[dict[str, Any], dict[str, Any]]:
        part = aw2.build_part(text)
        profession, spec = _profession_and_spec(ref, part["specializations"])
        build = sites.entry(
            site=self.site, slug=sites.slug_for(self.site, row["slug"]), url=row["url"], name=row["name"],
            mode=row["mode"], modes=row.get("modes") or (), profession=profession, specialisation=spec,
            role=row.get("role") or "", updated=", ".join(w for w in (row.get("date"), row.get("balance")) if w),
            low_intensity=bool(row.get("low_intensity")), low_marks=row.get("low_tags") or (), apm=row.get("apm"),
            apm_words=row.get("apm_words") or "", chat_code=part["chat_code"], bar=part["bar"],
            weapons=sites.sets_from_hands(part["weapons"], ref, profession), rank=int(row.get("rank") or 0))
        rotation = aw2.rotation(text)
        return build, {"kind": sites.PRIORITY, "opener": rotation["opener"], "steps": rotation["priority"],
                       "form": rotation["form"], "why": rotation.get("why", "")}


class MetaBattleRotationsSource(SiteRotationsSource):
    """MetaBattle - its raid, open world and WvW lists (:mod:`compass.rotations.metabattle`)."""

    name = "metabattle-rotations"
    live_filename = "metabattle.json"
    site = sites.METABATTLE
    dirname = "metabattle"
    hosts = metabattle.HOSTS
    description = ("MetaBattle's raid, open world and WvW builds: every build page on its lists with its \"last "
                   "updated on ... patch\" words, its chat code and its rotation - read once at a game update")

    def lists(self, read: Callable[[str, str], str]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for (mode, url) in metabattle.LISTS:
            name = url.rsplit("/", 1)[-1].lower()
            rows.extend(metabattle.build_list(read(name, url), mode))
        return rows

    def read(self, row: Mapping[str, Any], text: str, ref: Reference) -> tuple[dict[str, Any], dict[str, Any]]:
        said = metabattle.page(text)
        profession, spec = _profession_and_spec(ref, said["specializations"])
        build = sites.entry(
            site=self.site, slug=sites.slug_for(self.site, row["slug"]), url=row["url"], name=row["name"],
            mode=row["mode"], profession=profession, specialisation=spec,
            role=row["name"].split(" - ", 1)[-1], updated=said["updated"],
            low_intensity=bool(row.get("low_intensity")),
            low_marks=["Low Intensity"] if row.get("low_intensity") else (), chat_code=said["chat_code"],
            bar=said["bar"], weapons=said["weapons"], rank=int(row.get("rank") or 0))
        return build, metabattle.rotation(text)


class GuildJenRotationsSource(SiteRotationsSource):
    """GuildJen - its raid, open world and WvW lists (:mod:`compass.rotations.guildjen`)."""

    name = "guildjen-rotations"
    live_filename = "guildjen.json"
    site = sites.GUILDJEN
    dirname = "guildjen"
    hosts = guildjen.HOSTS
    description = ("GuildJen's raid, open world and WvW builds: every build page on its lists with its \"Updated\" "
                   "words, its chat code, its own skill bars and its rotation's prose - read once at a game update")

    def lists(self, read: Callable[[str, str], str]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for (mode, url) in guildjen.LISTS:
            name = url.rstrip("/").rsplit("/", 1)[-1]
            rows.extend(guildjen.build_list(read(name, url), mode))
        return rows

    def read(self, row: Mapping[str, Any], text: str, ref: Reference) -> tuple[dict[str, Any], dict[str, Any]]:
        said = guildjen.page(text)
        profession, spec = _profession_and_spec(ref, said["specializations"], said["profession"])
        bars = guildjen.Bars(said["bars"], ref, profession)
        build = sites.entry(
            site=self.site, slug=sites.slug_for(self.site, row["slug"]), url=row["url"], name=row["name"],
            mode=row["mode"], profession=profession, specialisation=spec, role=said["role"] or row.get("role") or "",
            updated=said["updated"], low_intensity=False, chat_code=said["chat_code"], bar=bars.bar,
            weapons=bars.sets(), rank=int(row.get("rank") or 0))
        return build, guildjen.rotation(said, ref)


SITE_SOURCES = (MetaBattleRotationsSource, GuildJenRotationsSource, Aw2RotationsSource)
SITE_SOURCE_NAMES = tuple(cls.name for cls in SITE_SOURCES)


def site_index(reference_dir: str | Path, source: type[SiteRotationsSource] | SiteRotationsSource) -> dict[str, Any]:
    """A site's copy in use (``reference\\rotations\\<site>.json``), {} when it is not read here yet."""
    said = _read_json(Path(reference_dir) / DIRNAME / f"{source.dirname}.json")
    return dict(said) if isinstance(said, Mapping) else {}


__all__ = ["SiteRotationsSource", "Aw2RotationsSource", "MetaBattleRotationsSource", "GuildJenRotationsSource",
           "SITE_SOURCES", "SITE_SOURCE_NAMES", "site_index", "COLLAPSE_SHARE"]
