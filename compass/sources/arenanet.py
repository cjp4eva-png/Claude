"""ArenaNet static reference data, through the API client of document 03.

Items, recipes, skins, achievements, maps, continents and the rest change only
when the game does, so each is fetched in bulk once and refreshed when
``/v2/build`` reports a new build (spec §3.1).  Every dataset is one JSONL
file: a header line describing the fetch (build, schema, request id, which
ids did not come back) followed by one record per line, each carrying the
client's provenance envelope.

Two behaviours matter more than speed:

* **Resumable.**  A full item load is ~370 requests.  Progress is saved after
  every chunk into the staging folder, so a run interrupted at request 200
  continues at 201 - provided the game build and the id list are unchanged.
* **Honest about holes.**  A 206 that drops a few ids records them as gaps in
  the header (the client records them in the gap database too).  A whole
  chunk that fails every retry is *not* a hole to paper over: the fetch
  stops, keeps its progress, and the manifest says why.
"""

from __future__ import annotations

from ..words import agreeing, counted

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Sequence

from gw2api.client import GW2Client, chunked
from gw2api.errors import GW2Error
from gw2api.provenance import new_request_id
from gw2api.ratelimit import Priority
from gw2api.settings import Settings
from gw2api.storage import write_json_atomically, replace_patiently

from ..manifest import SourceEntry
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation

HEADER_KEY = "_compass"
PROGRESS_FILENAME = "progress.json"
#: The envelope ``Record.to_dict`` adds.  Stripped before hashing and diffing so
#: that a refetch of identical game data reads as "unchanged".
PROVENANCE_KEYS: frozenset[str] = frozenset({
    "observed_at", "game_build", "schema_version", "source", "confidence", "request_id", "endpoint",
})

ClientProvider = Callable[[], GW2Client]


@dataclass(frozen=True)
class EndpointSpec:
    """One dataset: which endpoint, how to walk it, and how big it must be."""

    name: str            # api-items, api-recipes ...
    endpoint: str        # items, recipes, stories/seasons ...
    mode: str            # chunks | all | index | continents | one
    floor: int           # minimum records for a first load to be believed
    description: str
    #: A clock as well as the build trigger.  Zero means the build alone, which
    #: is right for the big lists: they cannot change without one.  The small
    #: ones are read daily, decided by the owner on 2026-09-12: a Wizard's Vault
    #: season ends on its own calendar rather than on a patch, and its end is
    #: not guaranteed - ArenaNet extended the last one when a patch slipped.  A
    #: line that quotes that date has to be repeating what the API said today.
    cadence_days: float = 0
    #: Read again after each daily reset (00:00 UTC) as well as at a game update (block 40, section 5): the
    #: achievement categories carry the day's lists - the fractals, the raid bounties, the map, festival and rift
    #: dailies - and their tomorrow, so a copy read before the reset describes yesterday.
    after_the_daily_reset: bool = False


ENDPOINTS: tuple[EndpointSpec, ...] = (
    EndpointSpec("api-items", "items", "chunks", 60000, "every item in the game"),
    EndpointSpec("api-recipes", "recipes", "chunks", 10000, "crafting recipes, incl. currency ingredients"),
    EndpointSpec("api-skins", "skins", "chunks", 5000, "every skin"),
    EndpointSpec("api-minis", "minis", "chunks", 500, "every miniature and the item that gives it"),
    EndpointSpec("api-achievements", "achievements", "chunks", 5000, "achievements, incl. collections and their bits"),
    EndpointSpec("api-achievement-categories", "achievements/categories", "all", 50, "achievement categories",
                 after_the_daily_reset=True),
    EndpointSpec("api-achievement-groups", "achievements/groups", "all", 5, "achievement groups"),
    EndpointSpec("api-currencies", "currencies", "all", 50, "every wallet currency"),
    EndpointSpec("api-continents", "continents", "continents", 20, "continents and floors: waypoints, points of interest, hero challenges"),
    EndpointSpec("api-maps", "maps", "all", 300, "map ids, names and regions"),
    EndpointSpec("api-professions", "professions", "all", 9, "professions"),
    EndpointSpec("api-specializations", "specializations", "all", 50, "specializations"),
    EndpointSpec("api-traits", "traits", "all", 300, "traits"),
    EndpointSpec("api-skills", "skills", "all", 1000, "skills"),
    EndpointSpec("api-masteries", "masteries", "all", 30, "mastery tracks"),
    EndpointSpec("api-itemstats", "itemstats", "all", 100, "stat prefixes"),
    EndpointSpec("api-materials", "materials", "all", 5, "material storage categories"),
    EndpointSpec("api-legendaryarmory", "legendaryarmory", "all", 100, "legendary armory item definitions"),
    EndpointSpec("api-quests", "quests", "all", 100, "story journal missions"),
    EndpointSpec("api-stories", "stories", "all", 50, "story chapters"),
    EndpointSpec("api-story-seasons", "stories/seasons", "all", 5, "story seasons"),
    EndpointSpec("api-dailycrafting", "dailycrafting", "index", 3, "items limited to one craft per day", 1),
    EndpointSpec("api-mapchests", "mapchests", "index", 5, "daily map chests", 1),
    EndpointSpec("api-worldbosses", "worldbosses", "index", 5, "world bosses", 1),
    # The two the checklist searches over.  Both are small fixed lists, and the
    # account's own answers are ids from them: dungeon **paths** and raid
    # **encounters**, which is why the names have to be on disk to search.
    EndpointSpec("api-dungeons", "dungeons", "all", 8, "dungeons and their paths", 1),
    EndpointSpec("api-raids", "raids", "all", 6, "raid wings and their encounters", 1),
    EndpointSpec("api-wizardsvault-listings", "wizardsvault/listings", "all", 10, "what the Wizard's Vault sells", 1),
    EndpointSpec("api-wizardsvault-objectives", "wizardsvault/objectives", "all", 10, "Wizard's Vault objectives", 1),
    EndpointSpec("api-wizardsvault", "wizardsvault", "one", 1,
                 "the Wizard's Vault season: what it is called and when it ends", 1),
    # The worlds and their names (block 40, section 5): his account says which one is his by its id alone, and
    # its WvW match is read by that id; the name is kept here, read once and at a game update.
    EndpointSpec("api-worlds", "worlds", "all", 20, "the worlds and their names"),
    # What the newly recorded account lists are lists OF (block 11, section 12).
    # An account answer is a list of ids; without these, "outfit 87" is the most
    # Compass could ever say about an outfit he owns.  All small, all
    # build-triggered like the rest.
    EndpointSpec("api-outfits", "outfits", "all", 100, "every outfit, and the item that unlocks it"),
    EndpointSpec("api-gliders", "gliders", "all", 100, "every glider skin, and what unlocks it"),
    EndpointSpec("api-mailcarriers", "mailcarriers", "all", 10, "every mail carrier, and what unlocks it"),
    EndpointSpec("api-finishers", "finishers", "all", 50, "every finisher, and what unlocks it"),
    EndpointSpec("api-novelties", "novelties", "all", 150, "every novelty (chairs, instruments, toys)"),
    EndpointSpec("api-emotes", "emotes", "all", 10, "every emote and the commands it answers to"),
    EndpointSpec("api-jadebots", "jadebots", "all", 3, "every jade bot skin"),
    EndpointSpec("api-skiffs", "skiffs", "all", 10, "every skiff skin"),
    EndpointSpec("api-mount-skins", "mounts/skins", "all", 300, "every mount skin"),
    EndpointSpec("api-mount-types", "mounts/types", "all", 5, "every mount and its skills"),
    EndpointSpec("api-colors", "colors", "all", 500, "every dye, its name and how it looks on cloth, leather and metal"),
    EndpointSpec("api-titles", "titles", "all", 300, "every title and what earns it"),
    EndpointSpec("api-pvp-heroes", "pvp/heroes", "all", 3, "every PvP hero"),
    EndpointSpec("api-home-cats", "home/cats", "all", 20, "every cat that can live in the home instance"),
    EndpointSpec("api-home-nodes", "home/nodes", "all", 30, "every gathering node for the home instance"),
    EndpointSpec("api-homestead-decorations", "homestead/decorations", "all", 800, "every homestead decoration"),
    EndpointSpec("api-homestead-glyphs", "homestead/glyphs", "all", 20, "every homestead glyph"),
    # The revenant's legends (block 43, section 3; the record-everything rule): each legend's stance, heal, three
    # utilities and elite - a revenant's Snow Crows page writes its bar as its two legends' stances.
    EndpointSpec("api-legends", "legends", "all", 8, "the revenant's legends: each one's stance, heal, utilities and elite"),
)

SPECS_BY_NAME: Mapping[str, EndpointSpec] = {s.name: s for s in ENDPOINTS}


def slug(endpoint: str) -> str:
    return endpoint.strip("/").replace("/", "-")


# --------------------------------------------------------------------------- #
# Reading a dataset file                                                      #
# --------------------------------------------------------------------------- #

def read_header(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        first = handle.readline()
    if not first:
        raise ValueError("empty file")
    row = json.loads(first)
    if not isinstance(row, dict) or HEADER_KEY not in row:
        raise ValueError("first line is not a Compass header")
    return dict(row[HEADER_KEY])


def read_rows(path: Path) -> Iterator[dict[str, Any]]:
    """Every record, provenance included, header skipped.

    A row that does not read is named by the line it is on in the file.  The
    error used to be the one ``json.loads`` gives a single line - "line 1 column
    688" - for a broken row that was on line 20.
    """
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"line {number} of {path.name} does not read: {exc.msg} "
                                 f"(column {exc.colno})") from exc
            if isinstance(row, dict) and HEADER_KEY in row:
                continue
            yield row


def payload_of(row: Mapping[str, Any]) -> dict[str, Any]:
    """The game data without the provenance envelope."""
    return {k: v for k, v in row.items() if k not in PROVENANCE_KEYS}


# --------------------------------------------------------------------------- #
# The source                                                                  #
# --------------------------------------------------------------------------- #

def _asked_before_the_reset(entry: SourceEntry, now: Any) -> bool:
    """Whether the copy was last asked for before the daily reset that began ``now``'s day of the game - its own
    read or its last check, whichever is later."""
    import datetime as _dt

    from ..manifest import parse_time
    from ..resets import last_daily_reset

    asked = [t for t in (parse_time(entry.fetched_at), parse_time(entry.last_checked)) if t is not None]
    moment = now if isinstance(now, _dt.datetime) else parse_time(str(now)) if now else None
    if moment is None:
        moment = _dt.datetime.now(tz=_dt.timezone.utc)
    return not asked or max(asked) < last_daily_reset(moment)


class ArenaNetSource(ReferenceSource):
    kind = "arenanet"
    #: ``is_due`` compares the game build, which whoever is driving asked for.
    is_due_looks_upstream = True
    confidence = "confirmed"
    group = "api"
    default_cadence_days = 0          # build-triggered, not calendar-triggered
    default_auto_adopt = True         # spec §5: ArenaNet static - auto-adopt yes

    def __init__(self, spec: EndpointSpec, client_provider: ClientProvider) -> None:
        self.spec = spec
        self.name = spec.name
        self.live_filename = f"{slug(spec.endpoint)}.jsonl"
        self.description = f"{spec.description} (/v2/{spec.endpoint})"
        self._provider = client_provider
        self.priority = Priority.BACKFILL
        self.default_cadence_days = spec.cadence_days

    def client(self) -> GW2Client:
        return self._provider()

    # -- planning -------------------------------------------------------------

    def is_due(self, entry: SourceEntry | None, now: Any, store: Any) -> tuple[bool, str] | None:
        if entry is None or not entry.has_copy or entry.status in ("stale", "failed"):
            return None                       # the generic rules already say "due"
        # Whoever is driving asked /v2/build once and told the store; twenty-seven
        # datasets asking for themselves is twenty-seven requests for one number.
        build = getattr(store, "game_build", None)
        if build is None:
            build = self.client().game_build()
        if build is None:
            return True, "cannot tell whether the game has updated - will try"
        if entry.game_build != build:
            return True, f"game build changed {entry.game_build} -> {build}"
        if self.spec.after_the_daily_reset and _asked_before_the_reset(entry, now):
            return True, "the game's daily lists turned over at the daily reset (00:00 UTC)"
        if store.cadence_days(self.name) > 0:
            return None            # a clock as well: let the ordinary rule decide
        return False, f"game build {build} unchanged"

    # -- fetching -------------------------------------------------------------

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        client = self.client()
        build = client.game_build()
        if build is None:
            raise RefreshError("could not determine the current game build - is the Guild Wars 2 API reachable?")
        target = staging / self.live_filename
        staging.mkdir(parents=True, exist_ok=True)
        if self.spec.mode == "chunks":
            meta, rows = self._fetch_chunked(client, staging, build)
        elif self.spec.mode == "all":
            meta, rows = self._fetch_all(client, build)
        elif self.spec.mode == "index":
            meta, rows = self._fetch_index(client, build)
        elif self.spec.mode == "continents":
            meta, rows = self._fetch_continents(client, build)
        elif self.spec.mode == "one":
            meta, rows = self._fetch_one(client, build)
        else:  # pragma: no cover - a programming error, not an operator's
            raise RefreshError(f"unknown fetch mode {self.spec.mode!r} for {self.name}")

        header = {
            HEADER_KEY: {
                "endpoint": self.spec.endpoint,
                "game_build": build,
                "schema_version": client.config.schema_version,
                "fetched_at": client.clock.now().isoformat(),
                **meta,
            }
        }
        tmp = target.with_suffix(".jsonl.tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in rows:
                out.write(json.dumps(row, default=str) + "\n")
        replace_patiently(tmp, target)
        self._clear_progress(staging)
        return Fetched(
            path=target,
            origin=f"{client.config.base_url}/v2/{self.spec.endpoint}",
            upstream_version=f"build {build}",
            game_build=build,
            schema_version=client.config.schema_version,
        )

    def _fetch_all(self, client: GW2Client, build: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        request_id = new_request_id()
        result = client.get_all(self.spec.endpoint, priority=self.priority, request_id=request_id, use_cache=False)
        if result.errors and not result.records:
            raise RefreshError(f"/v2/{self.spec.endpoint}: {result.errors[0]}")
        return self._meta(request_id, result.requested_ids, result.records, result.missing_ids,
                          result.invalid_ids, result.requests_made), result.rows()

    def _fetch_one(self, client: GW2Client, build: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """An endpoint that answers with one object rather than a list of ids.

        /v2/wizardsvault is the season itself: a title, a start, an end, and the
        listing and objective ids it is made of.  There is no id to key on, and
        there is only ever one row.
        """
        request_id = new_request_id()
        record = client.get_one(self.spec.endpoint, priority=self.priority, request_id=request_id,
                                use_cache=False)
        rows = [record.to_dict()]
        return self._meta(request_id, (), rows, (), (), 1), rows

    def _fetch_index(self, client: GW2Client, build: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        request_id = new_request_id()
        ids = client.get_index(self.spec.endpoint, priority=self.priority, use_cache=False)
        now = client.clock.now().isoformat()
        rows = [
            {"id": value, "observed_at": now, "game_build": build,
             "schema_version": client.config.schema_version, "source": "gw2_api",
             "confidence": "confirmed", "request_id": request_id, "endpoint": self.spec.endpoint}
            for value in ids
        ]
        return self._meta(request_id, tuple(str(i) for i in ids), rows, (), (), 1), rows

    def _fetch_continents(self, client: GW2Client, build: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        request_id = new_request_id()
        rows: list[dict[str, Any]] = []
        missing: list[str] = []
        requests = 1
        continent_ids = client.get_index("continents", priority=self.priority, use_cache=False)
        for cid in continent_ids:
            continent = client.get_one(f"continents/{cid}", priority=self.priority,
                                       request_id=request_id, use_cache=False)
            requests += 1
            row = continent.to_dict()
            row["compass_kind"] = "continent"
            rows.append(row)
            floors = client.get_all(f"continents/{cid}/floors", priority=self.priority,
                                    request_id=request_id, use_cache=False)
            requests += floors.requests_made
            if floors.errors and not floors.records:
                raise RefreshError(f"/v2/continents/{cid}/floors: {floors.errors[0]}")
            missing.extend(f"{cid}/{m}" for m in floors.missing_ids)
            for record in floors.records:
                row = record.to_dict()
                row["compass_kind"] = "floor"
                row["continent_id"] = cid
                rows.append(row)
        return self._meta(request_id, tuple(str(r.get("id")) for r in rows), rows, tuple(missing), (), requests), rows

    def _fetch_chunked(self, client: GW2Client, staging: Path, build: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Index, then 200 ids at a time, saving progress after every chunk."""
        ids = [str(i) for i in client.get_index(self.spec.endpoint, priority=self.priority, use_cache=False)]
        size = client.config.max_ids_per_request
        chunks = list(chunked(ids, size))
        fingerprint = _fingerprint(self.spec.endpoint, client.config.schema_version, build, ids, size)
        part = staging / (self.live_filename + ".part")
        progress_path = staging / PROGRESS_FILENAME

        progress = self._load_progress(progress_path)
        if progress and progress.get("fingerprint") == fingerprint and part.is_file():
            resumed = True
            progress["chunks"] = len(chunks)
        else:
            resumed = False
            progress = {"fingerprint": fingerprint, "request_id": new_request_id(), "completed": [],
                        "missing": [], "invalid": [], "requests_made": 1,
                        # How many there are, so a health file can say "3 of 5"
                        # rather than "3 chunks done, of who knows how many".
                        "chunks": len(chunks)}
            part.write_text("", encoding="utf-8")
        request_id = progress["request_id"]
        done = set(progress["completed"])

        for index, chunk in enumerate(chunks):
            if index in done:
                continue
            result = client.get_ids(self.spec.endpoint, chunk, priority=self.priority,
                                    request_id=request_id, use_cache=False)
            progress["requests_made"] += result.requests_made
            if result.errors:
                # A whole chunk failed every retry.  That is not a few holes to
                # record; it is a fetch that could not finish.  Keep progress.
                write_json_atomically(progress_path, progress)
                raise RefreshError(
                    f"/v2/{self.spec.endpoint}: chunk {index + 1} of {len(chunks)} failed "
                    f"({result.errors[0]}); {counted(len(done), 'chunk')} saved, the next run resumes from there"
                )
            with part.open("a", encoding="utf-8") as out:
                for row in result.rows():
                    out.write(json.dumps(row, default=str) + "\n")
            progress["completed"].append(index)
            progress["missing"].extend(result.missing_ids)
            progress["invalid"].extend(result.invalid_ids)
            done.add(index)
            write_json_atomically(progress_path, progress)

        rows = [json.loads(line) for line in part.read_text(encoding="utf-8").splitlines() if line.strip()]
        meta = self._meta(request_id, tuple(ids), rows, tuple(progress["missing"]), tuple(progress["invalid"]),
                          int(progress["requests_made"]))
        meta["resumed"] = resumed
        return meta, rows

    @staticmethod
    def _meta(request_id: str, requested: Sequence[str], rows: Sequence[Any],
              missing: Sequence[str], invalid: Sequence[str], requests_made: int) -> dict[str, Any]:
        return {
            "request_id": request_id,
            "requested": len(requested),
            "returned": len(rows),
            "missing_ids": list(missing),
            "invalid_ids": list(invalid),
            "requests_made": requests_made,
        }

    @staticmethod
    def _load_progress(path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def _clear_progress(self, staging: Path) -> None:
        for name in (PROGRESS_FILENAME, self.live_filename + ".part"):
            path = staging / name
            if path.exists():
                path.unlink()

    # -- validation -------------------------------------------------------------

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            header = read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        if header.get("endpoint") != self.spec.endpoint:
            result.problems.append(f"file is for /v2/{header.get('endpoint')}, not /v2/{self.spec.endpoint}")
        records = 0
        without_id = 0
        for row in read_rows(path):
            records += 1
            if "id" not in row and self.spec.mode != "one":
                without_id += 1
        result.counts = {
            "records": records,
            "missing": len(header.get("missing_ids") or []),
            "invalid": len(header.get("invalid_ids") or []),
        }
        result.version = f"build {header.get('game_build')}"
        if without_id:
            result.problems.append(f"{counted(without_id, 'record')} {agreeing(without_id, 'has', 'have')} no id")
        if records < self.spec.floor:
            result.problems.append(f"only {records} records; at least {self.spec.floor} expected")
        requested = header.get("requested") or 0
        if requested and result.counts["missing"] > requested * 0.05:
            result.problems.append(
                f"{result.counts['missing']} of {requested} ids did not come back - more than 5%, "
                f"which looks like an API problem rather than a few holes"
            )
        return result

    # -- hashing and diffing --------------------------------------------------------

    def content_hash(self, path: Path) -> str:
        """Hash the game data only, so a refetch of identical data is 'unchanged'."""
        digest = hashlib.sha256()
        for key, canonical in sorted(_canonical_rows(path).items()):
            digest.update(key.encode())
            digest.update(b"\x00")
            digest.update(canonical.encode())
            digest.update(b"\n")
        return f"sha256:{digest.hexdigest()}"

    def diff(self, old: Path, new: Path) -> list[str]:
        before, after = _canonical_rows(old), _canonical_rows(new)
        added = sorted(set(after) - set(before), key=_sort_key)
        removed = sorted(set(before) - set(after), key=_sort_key)
        changed = [k for k in before if k in after and before[k] != after[k]]
        lines = []
        names_new = _names(new)
        names_old = _names(old)
        if added:
            lines.append(f"records added: {len(added)} (e.g. {', '.join(names_new.get(k, k) for k in added[:5])})")
        if removed:
            lines.append(f"records removed: {len(removed)} (e.g. {', '.join(names_old.get(k, k) for k in removed[:5])})")
        if changed:
            lines.append(f"records changed: {len(changed)} (e.g. {', '.join(names_new.get(k, k) for k in changed[:5])})")
        return lines


def _row_key(row: Mapping[str, Any]) -> str:
    kind = row.get("compass_kind")
    cid = row.get("continent_id")
    base = str(row.get("id"))
    return f"{kind}:{cid}:{base}" if kind else base


def _sort_key(key: str) -> tuple[int, Any]:
    tail = key.rsplit(":", 1)[-1]
    return (0, int(tail)) if tail.isdigit() else (1, key)


def _canonical_rows(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for row in read_rows(path):
        out[_row_key(row)] = json.dumps(payload_of(row), sort_keys=True, separators=(",", ":"))
    return out


def _names(path: Path) -> dict[str, str]:
    return {_row_key(row): str(row.get("name") or row.get("id")) for row in read_rows(path)}


def _fingerprint(endpoint: str, schema: str, build: int, ids: Sequence[str], size: int) -> str:
    digest = hashlib.sha256(f"{endpoint}|{schema}|{build}|{size}".encode())
    for value in ids:
        digest.update(b"\x00")
        digest.update(value.encode())
    return digest.hexdigest()[:20]


def arenanet_sources(enabled: Sequence[str], client_provider: ClientProvider) -> list[ArenaNetSource]:
    """The enabled ArenaNet datasets, in the order the spec lists them."""
    wanted = set(enabled)
    return [ArenaNetSource(spec, client_provider) for spec in ENDPOINTS if spec.name in wanted]


__all__ = [
    "ArenaNetSource", "EndpointSpec", "ENDPOINTS", "SPECS_BY_NAME", "arenanet_sources",
    "read_header", "read_rows", "payload_of", "HEADER_KEY", "PROVENANCE_KEYS",
]
