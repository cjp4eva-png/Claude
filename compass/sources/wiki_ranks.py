"""The rank the game wants before a seller will talk to him.

His words when the plan called two of the Warbringer wings "waiting" while the
game was stopping him outright: *"so then compass is not doing the correct
thing? it should know this!"*

What is on his disk: the addon database's offers carry a ``Requirement`` column,
and for the wings it says only "requires <the previous wings>".  Of the wiki's
12,729 "Has requirement" facts, three speak of a rank, and none of them is a
wings offer (measured 2026-09-20).  His account record has ``wvw_rank`` 107.

What the wiki says, on each item's own page:

* *"Only available if you are at least WvW rank 50."* (Recruit's Wings of War)
* *"... WvW rank 100 and have unlocked Recruit's Wings of War"* (Soldier's)
* 200 for the General's, 350 for the Commander's.

So this reads the pages of every item a World-versus-World seller offers - 888
of them on 20 September - and keeps the page's own words.  Twenty titles to a
request, because MediaWiki will hand back a page of them at once and asking
888 times for what 45 requests can answer is not politeness.

The rank itself is compared against his account by :mod:`compass.graph.gates`,
which already has the words for it: *"reach WvW rank 200; you are 107, 93 to
go"*.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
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
from .wiki_metas import flatten

FILENAME = "ranks.jsonl"
PROGRESS_FILENAME = "progress.json"

#: The shape of a stored row.
RECORD_VERSION = "1"

#: How many titles to ask for at once.  MediaWiki allows fifty; twenty keeps
#: each answer small and the wiki unbothered.
TITLES_AT_ONCE = 20

#: How much of a page is kept.
MAX_PAGE = 6000

#: "WvW rank 50", "World rank of 50", "world rank 14 or higher".
_RANK = re.compile(r"\b(?:WvW|World)\s+rank\s*(?:of\s+)?([\d,]+)", re.I)
_SENTENCE = re.compile(r"(?<=[.!?\n])\s*")
_ACQUISITION = re.compile(r"==\s*Acquisition\s*==(.*?)(?=\n==[^=]|\Z)", re.S | re.I)
_NOTES = re.compile(r"==\s*Notes\s*==(.*?)(?=\n==[^=]|\Z)", re.S | re.I)
_LEAD = re.compile(r"\A(.*?)(?=\n==[^=]|\Z)", re.S)


@dataclass(frozen=True)
class RankRule:
    """What one item's page says about the rank it wants."""

    page: str
    item_id: int | None = None
    rank: int | None = None
    says: str = ""

    @classmethod
    def read(cls, row: Mapping[str, Any]) -> "RankRule":
        text = " ".join(flatten(str(row.get(part) or ""))
                        for part in ("lead", "acquisition", "notes")).strip()
        found = _RANK.search(text)
        rank = int(found.group(1).replace(",", "")) if found else None
        says = ""
        if found:
            for sentence in _SENTENCE.split(text):
                if _RANK.search(sentence):
                    says = sentence.strip(" *-;")
                    break
        got = row.get("item_id")
        return cls(page=str(row.get("page") or ""),
                   item_id=int(got) if got not in (None, "") else None,
                   rank=rank, says=says)


def load(reference_dir: str | Path) -> dict[int, RankRule]:
    """The rank each item's page names, by item id.  Only the ones that name one."""
    path = Path(reference_dir) / "wiki-ranks" / FILENAME
    if not path.is_file():
        return {}
    found: dict[int, RankRule] = {}
    try:
        for row in read_rows(path):
            rule = RankRule.read(row)
            if rule.item_id is not None and rule.rank is not None:
                found[rule.item_id] = rule
    except (OSError, ValueError):
        return {}
    return found


def by_name(reference_dir: str | Path) -> dict[str, RankRule]:
    """The same, by the item's own name."""
    return {rule.page: rule for rule in load(reference_dir).values() if rule.page}


def items_sold_in_wvw(reference_dir: str | Path) -> dict[str, int]:
    """Every item a World-versus-World seller offers: name -> item id.

    From the addon database, which is where the offers live.  A seller that is
    no longer in the game, and an offer that is no longer on the counter, are
    both left out.
    """
    path = Path(reference_dir) / "mysticcrafting" / "mysticcrafting-data.db"
    found: dict[str, int] = {}
    if not path.is_file():
        return found
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error:
        return found
    try:
        rows = conn.execute(
            "SELECT DISTINCT i.Id, i.Name FROM VendorSellsItem vsi "
            "JOIN Vendor v ON v.Id = vsi.VendorId JOIN Item i ON i.Id = vsi.ItemId "
            "WHERE vsi.IsHistorical = 0 AND v.IsHistorical = 0 "
            "AND v.LocationsBlobbed LIKE '%World vs%'").fetchall()
    except sqlite3.Error:
        return found
    finally:
        conn.close()
    for item_id, name in rows:
        if name:
            found[str(name)] = int(item_id)
    return found


def _cut(pattern: "re.Pattern[str]", text: str) -> str:
    found = pattern.search(text or "")
    return found.group(1).strip() if found else ""


class WikiRanksSource(ReferenceSource):
    """The rank an offer wants, from the item's own wiki page."""

    name = "wiki-ranks"
    description = "the WvW rank an offer needs, from the item's own wiki page"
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

    def pages_to_read(self, settings: Settings) -> dict[str, int]:
        if self._wanted is not None:
            found = self._wanted() if callable(self._wanted) else self._wanted
            return dict(found)
        return items_sold_in_wvw(settings.reference.directory)

    def _api(self, settings: Settings) -> tuple[HttpClient, str]:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http, settings.reference.wiki_api_url or DEFAULT_WIKI_API

    def read_many(self, titles: Iterable[str], settings: Settings) -> dict[str, str]:
        """Several pages in one request: ``{title: wikitext}``."""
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
                page = str(row.get("page") or "")
                if page and str(row.get("record_version") or "") == RECORD_VERSION:
                    found[page] = {k: row.get(k) for k in
                                   ("page", "item_id", "lead", "acquisition", "notes",
                                    "record_version")}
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
        http, api = self._api(settings)
        left = [name for name in sorted(wanted) if name not in done]
        asked = 0
        for at in range(0, len(left), TITLES_AT_ONCE):
            batch = left[at:at + TITLES_AT_ONCE]
            try:
                pages = self.read_many(batch, settings)
            except Exception as exc:                 # noqa: BLE001 - keep what is read
                write_json_atomically(progress_path, progress)
                raise RefreshError(
                    f"wiki ranks: a page of {len(batch)} titles failed ({exc}); everything "
                    f"already read is kept and the next run carries on from here") from exc
            asked += 1
            for name in batch:
                text = pages.get(name, "")
                done[name] = {"page": name, "item_id": wanted.get(name),
                              "lead": _cut(_LEAD, text), "acquisition": _cut(_ACQUISITION, text),
                              "notes": _cut(_NOTES, text), "record_version": RECORD_VERSION}
            write_json_atomically(progress_path, progress)

        target = staging / FILENAME
        observed = http.clock.now().isoformat()
        rows = [row for row in done.values() if row.get("page")]
        header = {HEADER_KEY: {
            "endpoint": "MediaWiki query/revisions", "api_url": api, "fetched_at": observed,
            "request_id": request_id, "requested": len(wanted), "returned": len(rows),
            "missing_ids": [], "invalid_ids": [], "asked_this_run": asked,
            "titles_at_once": TITLES_AT_ONCE, "record_version": RECORD_VERSION,
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in sorted(rows, key=lambda r: str(r.get("page"))):
                out.write(json.dumps({**row, "pulled_at": observed, "api_url": api,
                                      "request_id": request_id, "source": "gw2_wiki",
                                      "confidence": self.confidence}) + "\n")
        replace_patiently(tmp, target)
        return Fetched(path=target, origin=f"{api} query/revisions",
                       upstream_version=f"{len(rows):,} offers")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        offers = with_a_rank = 0
        for row in read_rows(path):
            if not row.get("page"):
                continue
            offers += 1
            if RankRule.read(row).rank is not None:
                with_a_rank += 1
        result.counts = {"offers": offers, "with_a_rank": with_a_rank}
        return result


__all__ = ["WikiRanksSource", "RankRule", "load", "by_name", "items_sold_in_wvw",
           "FILENAME", "RECORD_VERSION", "TITLES_AT_ONCE"]
