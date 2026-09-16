"""How many a Mystic Forge promotion actually gives.

A promotion turns a stack of the tier below into a handful of the tier above -
fifty Large Bones into Ancient Bones, and so on.  Every structured source we hold
carries one number for the output: the addon database's ``output_count``,
gw2.app's ``output_item_count`` and the wiki's own ``Has output quantity`` all
say 5 for Ancient Bone.  All three are the **floor**.

The wiki's recipe box says ``Output qty. 5 - 12``, and its template says it
plainly::

    | quantity = 5
    | upper quantity = 12

Only the first of those becomes a semantic property, so the ceiling is reachable
only by reading the page.  Costing a promotion at its floor buys far more of the
tier below than an average run needs - the difference between five and an
expected eight and a half is about forty per cent of the shopping list.

The addon database's ``random = False`` on these recipes is a gap in its data,
not a fact about the game.

Nothing here runs on a timer.  It is loaded once, stamped with its fetch date,
and refreshed by hand with the rest of the wiki.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterator, Mapping
from urllib.parse import urlencode

from gw2api.provenance import new_request_id
from gw2api.settings import Settings
from gw2api.storage import write_json_atomically, replace_patiently

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows
from gw2api.observability import get_logger

from .wiki import DEFAULT_WIKI_API, PROGRESS_FILENAME, _load_json
from .wiki_requirements import SemanticAsk, pages_changed_since, since_date

FILENAME = "promotions.jsonl"

#: Every promotion recipe the wiki records, whatever it makes.
PROMOTION_QUERY = "[[Has recipe type::Promotion]]|?Has output quantity|limit=500&offset={offset}"

#: The two numbers in a recipe template.  "quantity" is the floor and is the one
#: that becomes a semantic property; "upper quantity" is the ceiling and is not.
_FLOOR = re.compile(r"\|\s*quantity\s*=\s*(\d+)", re.I)
_CEILING = re.compile(r"\|\s*upper\s+quantity\s*=\s*(\d+)", re.I)


def _url(api: str, params: Mapping[str, str]) -> str:
    return api + "?" + urlencode(params)


def yields_from(wikitext: str) -> list[tuple[int, int]]:
    """Every (floor, ceiling) pair a page's recipe templates carry.

    A page can hold more than one recipe; the pairs come back in the order the
    page lists them, so the nth pair belongs to ``<page>#recipe<n>``.
    """
    floors = [int(n) for n in _FLOOR.findall(wikitext or "")]
    ceilings = [int(n) for n in _CEILING.findall(wikitext or "")]
    return [(floor, ceilings[i] if i < len(ceilings) else floor)
            for i, floor in enumerate(floors)]


def expected(floor: int, ceiling: int) -> float:
    """What a run gives on average: the middle of the two.

    The wiki records the ends and not the shape between them, so the midpoint is
    the only honest estimate.  Where the two are equal the recipe is not random
    and the answer is exact.
    """
    return (int(floor) + int(ceiling)) / 2


class WikiPromotionsSource(ReferenceSource):
    """The floor and the ceiling of every Mystic Forge promotion."""

    name = "wiki-promotions"
    description = "how many a Mystic Forge promotion gives: the floor and the ceiling"
    provider = "GW2 Wiki"
    group = "web"
    confidence = "curated"
    live_filename = FILENAME
    #: Loaded once and refreshed by hand, with the rest of the wiki.
    #: A top-up of the pages edited since the last pull: weekly, at every game
    #: update, and daily for the fortnight after one, because the wiki is
    #: filled in over days rather than in the first hour.
    default_cadence_days = 7
    default_auto_adopt = True
    refresh_on_game_build = True
    floor = 0

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def _api(self, settings: Settings) -> tuple[HttpClient, str]:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http, settings.reference.wiki_api_url or DEFAULT_WIKI_API

    # -- what to ask for -----------------------------------------------------

    def recipes(self, settings: Settings) -> dict[str, int]:
        """Every promotion sub-object, and the floor the property carries."""
        http, api = self._api(settings)
        found: dict[str, int] = {}
        offset = 0
        while True:
            body = http.get_json(_url(api, {
                "action": "ask", "format": "json", "formatversion": "2",
                "query": f"[[Has recipe type::Promotion]]|?Has output quantity"
                         f"|limit=500|offset={offset}"}))
            if "error" in (body or {}):
                raise RefreshError(f"the wiki refused the promotion query: {body['error']}")
            results = ((body or {}).get("query") or {}).get("results") or {}
            for title, row in results.items():
                said = ((row.get("printouts") or {}).get("Has output quantity") or [None])[0]
                found[title] = int(said) if said is not None else 0
            more = (body or {}).get("query-continue-offset")
            if more is None or int(more) <= offset:
                return found
            offset = int(more)

    # -- the pipeline --------------------------------------------------------

    def changed_since(self, live: Path, settings: Settings) -> set[str]:
        """Pages the wiki has edited since the copy in use was pulled."""
        try:
            since = since_date(read_header(live).get("fetched_at"))
        except (OSError, ValueError, json.JSONDecodeError):
            return set()
        if not since:
            return set()
        http, api = self._api(settings)
        return pages_changed_since(SemanticAsk(http, api), since)

    def seed_from(self, live: Path, staging: Path, skip: set[str] | None = None) -> int:
        """Take the pages the copy in use already read, so they are not re-parsed.

        What was parsed out of each page is kept in the header - the floor and
        ceiling of every recipe box on it, in the order they appear - because
        that is the thing a re-parse would produce, and reconstructing it from
        the rows would be guesswork.  ``skip`` is the top-up: an edited page is
        not credited, and the fetch reads it again.
        """
        skip = skip or set()
        if not live.is_file():
            return 0
        try:
            header = read_header(live)
        except (OSError, ValueError, json.JSONDecodeError):
            return 0
        parsed = header.get("yields_by_page")
        if not isinstance(parsed, Mapping):
            return 0                     # written before the header carried it: read them all
        sub_objects: dict[str, list[str]] = {}
        for row in read_rows(live):
            if row.get("page") and row.get("sub_object"):
                sub_objects.setdefault(str(row["page"]), []).append(str(row["sub_object"]))
        progress_path = staging / PROGRESS_FILENAME
        progress = _load_json(progress_path) or {"request_id": new_request_id(), "done": {}}
        done: dict[str, Any] = progress.setdefault("done", {})
        taken = 0
        #: The pages of this copy the wiki has edited since: the ones the fetch
        #: really asks for again.  Not every page the wiki edited - that list is
        #: the whole wiki's, and the log line once said 807 re-read when five
        #: requests were made.
        self.edited_in_copy = 0
        for page, pairs in parsed.items():
            page = str(page)
            if page in skip and page not in done:
                self.edited_in_copy += 1
            if page in done or page in skip:
                continue
            done[page] = {"page": page,
                          "yields": [tuple(pair) for pair in pairs or ()],
                          "sub_objects": sorted(sub_objects.get(page, [])), "seeded": True}
            taken += 1
        if taken:
            write_json_atomically(progress_path, progress)
        return taken

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        """One parse request per page, resumable page by page."""
        staging.mkdir(parents=True, exist_ok=True)
        progress_path = staging / PROGRESS_FILENAME
        changed: set[str] = set()
        if not progress_path.is_file():
            live = Path(settings.reference.directory) / self.name / self.live_filename
            changed = self.changed_since(live, settings) if live.is_file() else set()
            taken = self.seed_from(live, staging, skip=changed)
            if taken:
                get_logger("reference").info(
                    "wiki promotions: %d page(s) taken from the copy in use, %d re-read "
                    "because the wiki has edited them", taken, getattr(self, "edited_in_copy", 0))
        progress = _load_json(progress_path) or {"request_id": new_request_id(), "done": {}}
        request_id = progress.setdefault("request_id", new_request_id())
        done: dict[str, Any] = progress.setdefault("done", {})

        http, api = self._api(settings)
        recipes = self.recipes(settings)
        pages: dict[str, list[str]] = {}
        for title in sorted(recipes):
            pages.setdefault(title.split("#", 1)[0], []).append(title)

        asked = 0
        for page, subobjects in pages.items():
            if page in done:
                continue
            try:
                body = http.get_json(_url(api, {"action": "parse", "page": page,
                                                "prop": "wikitext", "format": "json",
                                                "formatversion": "2"}))
            except Exception as exc:              # noqa: BLE001 - keep what is read
                write_json_atomically(progress_path, progress)
                raise RefreshError(
                    f"wiki promotions: '{page}' failed ({exc}); everything already read is "
                    f"kept and the next run carries on from here") from exc
            asked += 1
            text = ((body or {}).get("parse") or {}).get("wikitext") or ""
            done[page] = {"page": page, "yields": yields_from(str(text)),
                          "sub_objects": sorted(subobjects)}
            write_json_atomically(progress_path, progress)

        observed = http.clock.now().isoformat()
        rows = list(self._rows(done, recipes, observed, request_id, api))
        target = staging / FILENAME
        header = {HEADER_KEY: {
            "endpoint": "MediaWiki parse + ask", "api_url": api, "fetched_at": observed,
            "request_id": request_id, "requested": len(pages), "returned": len(rows),
            "missing_ids": sorted(p for p, r in done.items() if not r.get("yields")),
            "invalid_ids": [], "asked_this_run": asked,
            # What each page's recipe boxes said, in order, so the next run can
            # credit the pages the wiki has not touched instead of re-parsing
            # all one hundred and seventeen of them.
            "yields_by_page": {page: [list(pair) for pair in (found.get("yields") or ())]
                               for page, found in sorted(done.items())},
            "re_read_because_edited": sorted(p for p in changed if p in done),
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in rows:
                out.write(json.dumps(row) + "\n")
        replace_patiently(tmp, target)
        return Fetched(path=target, origin=f"{api} parse",
                       upstream_version=f"{len(rows):,} promotion recipes")

    def _rows(self, done: Mapping[str, Any], recipes: Mapping[str, int],
              observed: str, request_id: str, api: str) -> Iterator[dict[str, Any]]:
        """One row per promotion recipe, floor and ceiling together."""
        for page, found in sorted(done.items()):
            pairs = found.get("yields") or []
            for position, sub_object in enumerate(found.get("sub_objects") or ()):
                floor = recipes.get(sub_object, 0)
                # The nth recipe template on the page is the nth sub-object.  Where
                # the property's floor and the template's floor disagree, the
                # property wins: it is the one the rest of the data is keyed on.
                ceiling = floor
                if position < len(pairs):
                    template_floor, template_ceiling = pairs[position]
                    if template_floor == floor or floor == 0:
                        ceiling = template_ceiling
                        floor = floor or template_floor
                yield {
                    "page": page, "sub_object": sub_object,
                    "floor": floor, "ceiling": ceiling,
                    "expected": expected(floor, ceiling),
                    "random": ceiling > floor,
                    "pulled_at": observed, "api_url": api, "request_id": request_id,
                    "source": "gw2_wiki", "confidence": self.confidence,
                }

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        recipes = ranged = 0
        for row in read_rows(path):
            if not row.get("sub_object"):
                continue
            recipes += 1
            if row.get("random"):
                ranged += 1
            if int(row.get("ceiling") or 0) < int(row.get("floor") or 0):
                result.problems.append(
                    f"{row['sub_object']}: ceiling {row.get('ceiling')} below floor {row.get('floor')}")
        result.counts = {"recipes": recipes, "with a range": ranged}
        if recipes and not ranged:
            result.problems.append(
                "every promotion came back with floor == ceiling, which is how this looked "
                "before the ceiling was read at all - the template parse found nothing")
        return result


def load_promotions(reference_dir: str | Path) -> dict[str, dict[str, Any]]:
    """Sub-object name -> its floor, ceiling and expected yield."""
    path = Path(reference_dir) / WikiPromotionsSource.name / FILENAME
    if not path.is_file():
        return {}
    found: dict[str, dict[str, Any]] = {}
    for row in read_rows(path):
        name = str(row.get("sub_object") or "")
        if name:
            found[name] = {"floor": int(row.get("floor") or 0),
                           "ceiling": int(row.get("ceiling") or 0),
                           "expected": float(row.get("expected") or 0),
                           "random": bool(row.get("random")),
                           "page": str(row.get("page") or "")}
    return found


def by_output_name(reference_dir: str | Path) -> dict[str, dict[str, Any]]:
    """The same, keyed by the page - which is the item the promotion makes."""
    found: dict[str, dict[str, Any]] = {}
    for row in load_promotions(reference_dir).values():
        page = row["page"]
        # Where a page has several promotions, the widest range is the one a
        # plan should assume nothing about; keep the first and note the rest.
        found.setdefault(page, row)
    return found


__all__ = ["WikiPromotionsSource", "load_promotions", "by_output_name", "yields_from",
           "expected", "FILENAME"]
