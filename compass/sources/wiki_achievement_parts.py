"""Which achievements an "all eleven" achievement is counting.

His four Ascension rows read *"the collection that rewards The Thrill of
Battle; 0 of 0 done"*.  ArenaNet's own record says *"Complete all 11 Path of
Ascension I achievements."* and gives tiers at 1, 5 and 11 - and no bits, so
Compass had nothing to count and said nothing twice.  The category the four sit
in lists twenty-two achievements and nothing in ArenaNet's data says which
eleven of them count.

The wiki's category page does, in the achievement table's own ``objectives``
field:

    [[Year of the Ascension Part I#achievement2690|League Recruit]]
    [[Year of the Ascension Part I#achievement2707|League Conqueror-Recruit]]
    ... eleven of them, each with its achievement id in the link.

So this reads the category page of every achievement that counts others -
sixty-four of them on 20 September, over a handful of categories - and keeps
the pairs.  The row then says "0 of 11 done" and can name the eleven with his
own progress against each, like any collection's parts.

The total itself never needs this load: where an achievement has no bits, the
last tier's count is how many it wants, and that is on his disk already.  This
is for the NAMES.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import urlencode

from gw2api.provenance import new_request_id
from gw2api.settings import Settings
from gw2api.storage import replace_patiently, write_json_atomically

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows
from .wiki import DEFAULT_WIKI_API
from .wiki_ranks import TITLES_AT_ONCE

FILENAME = "achievement-parts.jsonl"
PROGRESS_FILENAME = "progress.json"

#: The shape of a stored row.
RECORD_VERSION = "1"

#: How much of a category page is kept.  These pages are long - a table row per
#: achievement - and the whole of one is what the parsing needs.
MAX_PAGE = 120000

#: An achievement whose requirement says it is counting others.  Measured on
#: his disk: 64 of the 8,339 achievements, of which 4 name a number ("Complete
#: all 11 Path of Ascension I achievements").
COUNTS_OTHERS = re.compile(r"\bComplete all\b", re.I)

_TABLE_ROW = re.compile(r"\{\{\s*Achievement table row(.*?)(?=\n\}\}|\}\}\s*\n\{\{|\Z)", re.S | re.I)
_ID_FIELD = re.compile(r"^\s*\|\s*id\s*=\s*(\d+)\s*$", re.I | re.M)
_OBJECTIVES = re.compile(r"^\s*\|\s*objectives\s*=\s*(.*?)(?=^\s*\|\s*\w+\s*=|\Z)",
                         re.S | re.I | re.M)
#: "[[Year of the Ascension Part I#achievement2690|League Recruit]]"
_A_PART = re.compile(r"\[\[[^\]|#]*#achievement(\d+)\|([^\]]+)\]\]", re.I)


@dataclass(frozen=True)
class Counted:
    """The achievements one "all of them" achievement is counting."""

    achievement_id: int
    page: str = ""
    parts: tuple[tuple[int, str], ...] = ()

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(name for _id, name in self.parts)

    @classmethod
    def read(cls, row: Mapping[str, Any]) -> "Counted":
        parts = []
        for part in row.get("parts") or ():
            if isinstance(part, Mapping) and part.get("id"):
                parts.append((int(part["id"]), str(part.get("name") or "")))
        return cls(achievement_id=int(row.get("achievement_id") or 0),
                   page=str(row.get("page") or ""), parts=tuple(parts))


def parts_in(text: str, achievement_id: int) -> list[tuple[int, str]]:
    """The achievements this one's own table row names, out of a category page."""
    for block in _TABLE_ROW.finditer(text or ""):
        body = block.group(1)
        found = _ID_FIELD.search(body)
        if found is None or int(found.group(1)) != int(achievement_id):
            continue
        said = _OBJECTIVES.search(body)
        if said is None:
            return []
        return [(int(one.group(1)), one.group(2).strip()) for one in _A_PART.finditer(said.group(1))]
    return []


def load(reference_dir: str | Path) -> dict[int, Counted]:
    """What each counting achievement counts, by its id."""
    path = Path(reference_dir) / "wiki-achievement-parts" / FILENAME
    if not path.is_file():
        return {}
    found: dict[int, Counted] = {}
    try:
        for row in read_rows(path):
            if row.get("achievement_id"):
                one = Counted.read(row)
                found[one.achievement_id] = one
    except (OSError, ValueError):
        return {}
    return found


def achievements_that_count_others(reference_dir: str | Path) -> dict[int, str]:
    """Every achievement with no bits that says it is counting others: id -> its category page."""
    root = Path(reference_dir)
    wanted: set[int] = set()
    path = root / "api-achievements" / "achievements.jsonl"
    if not path.is_file():
        return {}
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                row = row.get("data", row)
                if not isinstance(row, Mapping) or row.get("id") is None or row.get("bits"):
                    continue
                if COUNTS_OTHERS.search(str(row.get("requirement") or "")):
                    wanted.add(int(row["id"]))
    except OSError:
        return {}
    if not wanted:
        return {}
    found: dict[int, str] = {}
    folder = root / "api-achievement-categories"
    for file in sorted(folder.glob("*.jsonl")) if folder.is_dir() else ():
        try:
            with file.open(encoding="utf-8") as handle:
                for line in handle:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    row = row.get("data", row)
                    if not isinstance(row, Mapping) or not row.get("name"):
                        continue
                    for one in row.get("achievements") or ():
                        got = one.get("id") if isinstance(one, Mapping) else one
                        if got in wanted:
                            found[int(got)] = str(row["name"])
        except OSError:
            continue
    return found


class WikiAchievementPartsSource(ReferenceSource):
    """The achievements an "all of them" achievement counts, from its category page."""

    name = "wiki-achievement-parts"
    description = "which achievements an \"all of them\" achievement is counting"
    provider = "GW2 Wiki"
    group = "web"
    confidence = "estimated"
    live_filename = FILENAME
    default_cadence_days = 7
    default_auto_adopt = True
    refresh_on_game_build = True

    def __init__(self, http: HttpClient | None = None, wanted: Any = None) -> None:
        self.http = http
        self._wanted = wanted

    def pages_to_read(self, settings: Settings) -> dict[int, str]:
        if self._wanted is not None:
            found = self._wanted() if callable(self._wanted) else self._wanted
            return dict(found)
        return achievements_that_count_others(settings.reference.directory)

    def _api(self, settings: Settings) -> tuple[HttpClient, str]:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http, settings.reference.wiki_api_url or DEFAULT_WIKI_API

    def read_many(self, titles: Iterable[str], settings: Settings) -> dict[str, str]:
        """Several category pages in one request: ``{title: wikitext}``."""
        http, api = self._api(settings)
        wanted = [t for t in titles if t]
        if not wanted:
            return {}
        got = http.get_json(f"{api}?" + urlencode({
            "action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
            "titles": "|".join(wanted), "format": "json", "formatversion": "2"}))
        found: dict[str, str] = {}
        for page in ((got or {}).get("query") or {}).get("pages") or ():
            title = str(page.get("title") or "")
            text = ""
            for revision in page.get("revisions") or ():
                slot = (revision.get("slots") or {}).get("main") or {}
                text = str(slot.get("content") or revision.get("content") or "")
            if title:
                found[title] = text[:MAX_PAGE]
        return found

    def seed_from(self, settings: Settings) -> dict[str, Any]:
        live = Path(settings.reference.directory) / self.name / self.live_filename
        if not live.is_file():
            return {}
        found: dict[str, Any] = {}
        try:
            for row in read_rows(live):
                got = row.get("achievement_id")
                if got and str(row.get("record_version") or "") == RECORD_VERSION:
                    found[str(got)] = {k: row.get(k) for k in
                                       ("achievement_id", "page", "parts", "record_version")}
        except (OSError, ValueError):
            return {}
        return found

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        staging.mkdir(parents=True, exist_ok=True)
        progress_path = staging / PROGRESS_FILENAME
        progress: dict[str, Any] = {}
        if progress_path.is_file():
            try:
                progress = json.loads(progress_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                progress = {}
        if not progress:
            progress = {"request_id": new_request_id(), "done": self.seed_from(settings)}
        request_id = progress.setdefault("request_id", new_request_id())
        done: dict[str, Any] = progress.setdefault("done", {})

        wanted = self.pages_to_read(settings)
        left = {aid: page for aid, page in wanted.items() if str(aid) not in done}
        pages = sorted({page for page in left.values() if page})
        http, api = self._api(settings)
        asked = 0
        for at in range(0, len(pages), TITLES_AT_ONCE):
            batch = pages[at:at + TITLES_AT_ONCE]
            try:
                text_of = self.read_many(batch, settings)
            except Exception as exc:                 # noqa: BLE001 - keep what is read
                write_json_atomically(progress_path, progress)
                raise RefreshError(
                    f"wiki achievement parts: a page of {len(batch)} categories failed ({exc}); "
                    f"everything already read is kept and the next run carries on") from exc
            asked += 1
            for aid, page in left.items():
                if page not in batch:
                    continue
                parts = parts_in(text_of.get(page, ""), int(aid))
                done[str(aid)] = {"achievement_id": int(aid), "page": page,
                                  "parts": [{"id": i, "name": n} for i, n in parts],
                                  "record_version": RECORD_VERSION}
            write_json_atomically(progress_path, progress)

        target = staging / FILENAME
        observed = http.clock.now().isoformat()
        rows = [row for row in done.values() if row.get("achievement_id")]
        header = {HEADER_KEY: {
            "endpoint": "MediaWiki query/revisions", "api_url": api, "fetched_at": observed,
            "request_id": request_id, "requested": len(wanted), "returned": len(rows),
            "missing_ids": sorted(str(r.get("achievement_id")) for r in rows if not r.get("parts")),
            "invalid_ids": [], "asked_this_run": asked, "record_version": RECORD_VERSION,
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in sorted(rows, key=lambda r: int(r.get("achievement_id") or 0)):
                out.write(json.dumps({**row, "pulled_at": observed, "api_url": api,
                                      "request_id": request_id, "source": "gw2_wiki",
                                      "confidence": self.confidence}) + "\n")
        replace_patiently(tmp, target)
        return Fetched(path=target, origin=f"{api} query/revisions",
                       upstream_version=f"{len(rows):,} achievements")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        achievements = with_parts = parts = 0
        for row in read_rows(path):
            if not row.get("achievement_id"):
                continue
            achievements += 1
            found = Counted.read(row)
            if found.parts:
                with_parts += 1
                parts += len(found.parts)
        result.counts = {"achievements": achievements, "with_parts": with_parts, "parts": parts}
        return result


__all__ = ["WikiAchievementPartsSource", "Counted", "load", "parts_in",
           "achievements_that_count_others", "FILENAME", "RECORD_VERSION", "COUNTS_OTHERS"]
