"""What needs what, and where things come from, from the wiki's own structured facts.

A plan is only as good as its knowledge of what needs what, so this is loaded in
bulk up front and never fetched while a plan is being worked out.  It is loaded
once, stamped with its fetch date, and refreshed only when the owner asks: no
timer runs it.

The wiki runs Semantic MediaWiki, so these are real queryable facts rather than
prose to be scraped.  Two things about that interface have to be got right, both
measured on 2026-09-11:

**The ask API silently restarts past 5,000.**  ``offset=5000`` answers normally
with continue-offset 5500, but ``offset=5001`` and above return the *first* page
again with continue-offset 500.  A loop that treats a smaller continue-offset as
"no more" stops at 5,500 and says it finished.  So: a continue-offset at or below
the offset asked for is an error, never an end; and every query is sliced by
title initial so no single result set reaches the cap, recursively when one slice
is still too big.

**Acquisition is recorded on the source, not the thing.**  "Who sells this" lives
at ``Alisa#vendor38`` with the item in a sibling field, so a pull keyed by the
page it came from cannot be looked up by the item at all.  These are asked from
the item's side instead - ``[[Sells item::+]]`` with the vendor asked back as a
printout - and stored keyed by the item they produce.
"""

from __future__ import annotations

import hashlib
import json
import string
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence
from urllib.parse import urlencode

from gw2api.provenance import new_request_id
from gw2api.settings import Settings
from gw2api.storage import write_json_atomically

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows
from .wiki import DEFAULT_WIKI_API, PROGRESS_FILENAME, _load_json

#: The most one ask request returns.
ASK_LIMIT = 500
#: Past this offset the wiki restarts at the beginning without saying so, so no
#: single query may be allowed to hold more than this many results.
RESET_AT = 5_000

#: First characters a title can start with.  Letters and digits cover almost
#: everything; the punctuation is what sampling actually found in front of wiki
#: page titles ("Recovered" Charr Artifact, (Infused), +5 Agony Infusion).
#:
#: ``[`` is deliberately absent.  MediaWiki forbids it in a title, and asking for
#: ``[[~[*]]`` does not slice at all - the wiki swallows it and matches
#: everything, which looks like one enormous slice and then fails when it is cut
#: finer.  Measured 2026-09-11.
#: The accented capitals the game allows in a name.  A title starting with one is
#: in no plain-letter slice: [[~E*]] does not match "Eibhear Dunn" spelled with an
#: acute, and four item pages are only reachable through [[~E-acute*]].  Same list
#: as the name test fixture.
ACCENTED_CAPITALS: tuple[str, ...] = tuple("ÁÂÄÀÆÇÊÉËÈÏÍÎÑŒÔÖÓÚÜÛÙ")

SLICE_PREFIXES: tuple[str, ...] = (
    tuple(string.ascii_uppercase) + ACCENTED_CAPITALS + tuple(string.digits)
    + ('"', "(", "+", "'", "-", ".")
)


@dataclass(frozen=True)
class Query:
    """One thing to ask the wiki for.

    ``key_printout`` is what makes an acquisition fact findable: when it is set,
    the row is filed under the value of that printout - the item produced - rather
    than under the page the fact was written on.
    """

    name: str
    group: str
    condition: str
    printouts: tuple[str, ...]
    key_printout: str | None = None

    def ask(self, prefix: str, offset: int) -> str:
        wants = "".join(f"|?{p}" for p in self.printouts)
        return f"{self.condition}[[~{prefix}*]]{wants}|limit={ASK_LIMIT}|offset={offset}"


#: Facts about the page itself: what it needs, what it unlocks, what it belongs to.
SUBJECT_QUERIES: tuple[Query, ...] = (
    Query("Has requirement", "requires", "[[Has requirement::+]]", ("Has requirement",)),
    Query("Requires discipline", "requires", "[[Requires discipline::+]]", ("Requires discipline",)),
    Query("Requires rating", "requires", "[[Requires rating::+]]", ("Requires rating",)),
    Query("Requires minimum rating", "requires", "[[Requires minimum rating::+]]", ("Requires minimum rating",)),
    Query("Has mastery requirement", "requires", "[[Has mastery requirement::+]]", ("Has mastery requirement",)),
    Query("Has training hero point cost", "requires", "[[Has training hero point cost::+]]",
          ("Has training hero point cost",)),
    Query("Has tool requirement", "requires", "[[Has tool requirement::+]]", ("Has tool requirement",)),
    Query("Requires guild level", "requires", "[[Requires guild level::+]]", ("Requires guild level",)),
    Query("Requires guild upgrade", "requires", "[[Requires guild upgrade::+]]", ("Requires guild upgrade",)),
    Query("Has prerequisite", "prerequisite", "[[Has prerequisite::+]]", ("Has prerequisite",)),
    Query("Has personal story choice requirement", "prerequisite",
          "[[Has personal story choice requirement::+]]", ("Has personal story choice requirement",)),
    Query("Has personal story order requirement", "prerequisite",
          "[[Has personal story order requirement::+]]", ("Has personal story order requirement",)),
    Query("Has story chapter", "prerequisite", "[[Has story chapter::+]]", ("Has story chapter",)),
    Query("Has story step number", "prerequisite", "[[Has story step number::+]]", ("Has story step number",)),
    Query("Has unlock item", "unlock", "[[Has unlock item::+]]", ("Has unlock item",)),
    Query("Unlocks skin", "unlock", "[[Unlocks skin::+]]", ("Unlocks skin",)),
    Query("Learned from recipe sheet", "unlock", "[[Learned from recipe sheet::+]]", ("Learned from recipe sheet",)),
    Query("Learned from guild upgrade", "unlock", "[[Learned from guild upgrade::+]]", ("Learned from guild upgrade",)),
    Query("Is part of collection", "collection", "[[Is part of collection::+]]", ("Is part of collection",)),
    Query("Has achievement collection", "collection", "[[Has achievement collection::+]]", ("Has achievement collection",)),
    Query("Is dropped during collection", "collection", "[[Is dropped during collection::+]]",
          ("Is dropped during collection",)),
    Query("Is purchasable during collection", "collection", "[[Is purchasable during collection::+]]",
          ("Is purchasable during collection",)),
    Query("Has achievement objectives", "collection", "[[Has achievement objectives::+]]",
          ("Has achievement objectives",)),
    #: The in-game instruction printed on a collection part.
    Query("Has collection hint", "collection", "[[Has collection hint::+]]", ("Has collection hint",)),
    #: How a recipe is learned, which is how a crafted step gets its "how".
    Query("Has recipe source", "acquisition", "[[Has recipe source::+]]", ("Has recipe source",)),
    #: What turns a wiki page into an API item id.
    Query("Has game id", "identity", "[[Has game id::+]]", ("Has game id",)),
)

#: Where a thing comes from, asked from the thing's own side so it can be looked
#: up by the item rather than by whoever provides it.
ACQUISITION_QUERIES: tuple[Query, ...] = (
    Query("Sells item", "acquisition", "[[Sells item::+]]",
          ("Sells item", "Has vendor", "Has item cost", "Has item quantity", "Located in"), key_printout="Sells item"),
    Query("Drops item", "acquisition", "[[Drops item::+]]",
          ("Drops item", "Dropped by", "Has dropped item chance"), key_printout="Drops item"),
    Query("Contains item", "acquisition", "[[Contains item::+]]",
          ("Contains item", "Contained in", "Has contained item chance"), key_printout="Contains item"),
    Query("Gathered item", "acquisition", "[[Gathered item::+]]",
          ("Gathered item", "Gathered from"), key_printout="Gathered item"),
    Query("Rewards item", "acquisition", "[[Rewards item::+]]",
          ("Rewards item", "Rewarded by", "Has rewarded item chance", "Has reward track item"),
          key_printout="Rewards item"),
    #: "X salvages into Y" is written on X, so filing it under Y is what makes it
    #: answer the question a plan asks: where does Y come from?
    Query("Salvages into", "acquisition", "[[Salvages into::+]]", ("Salvages into",),
          key_printout="Salvages into"),
)

ALL_QUERIES: tuple[Query, ...] = SUBJECT_QUERIES + ACQUISITION_QUERIES


def flatten(value: Any) -> str:
    """One value as text, keeping the page title when the value names a page."""
    if isinstance(value, Mapping):
        for key in ("fulltext", "value", "name"):
            if value.get(key) not in (None, ""):
                return str(value[key])
        return json.dumps(value, sort_keys=True)
    return str(value)


class SemanticAsk:
    """The wiki's ask endpoint, with the reset past 5,000 treated as the fault it is."""

    def __init__(self, http: HttpClient, api_url: str = DEFAULT_WIKI_API) -> None:
        self.http = http
        self.api_url = api_url
        self.requests_made = 0

    def page(self, query: str) -> tuple[dict[str, Any], int | None]:
        params = {"action": "ask", "query": query, "format": "json", "formatversion": "2"}
        body = self.http.get_json(f"{self.api_url}?{urlencode(params)}")
        self.requests_made += 1
        if "error" in body:
            raise RefreshError(f"the wiki refused a query: {body['error'].get('info', body['error'])}")
        results = (body.get("query") or {}).get("results") or {}
        more = body.get("query-continue-offset")
        return results, int(more) if more is not None else None

    def slice(self, query: Query, prefix: str) -> tuple[dict[str, Any], bool]:
        """One slice, walked to its end.  Returns the results and whether the
        slice overflowed - which means it must be cut finer, never that it ended."""
        found: dict[str, Any] = {}
        offset = 0
        wanted = prefix.lower()
        while True:
            results, more = self.page(query.ask(prefix, offset))
            # A prefix the wiki does not honour matches everything, which would
            # look like one huge slice and quietly duplicate the whole dataset.
            # Only titles that really start with it are kept.
            found.update({t: r for t, r in results.items() if t.lower().startswith(wanted)})
            if more is None:
                return found, False
            if more <= offset:
                # The wiki restarted at the beginning without saying so.  This is
                # the overflow, not the end: the caller must slice finer.
                return found, True
            if more >= RESET_AT:
                return found, True
            offset = more


def _rows_from(results: Mapping[str, Any], query: Query, *, observed: str, request_id: str,
               api_url: str, confidence: str) -> Iterator[dict[str, Any]]:
    """Results turned into rows, filed under whatever the fact is *about*."""
    for page, row in results.items():
        printouts = (row.get("printouts") or {})
        if query.key_printout:
            # An acquisition fact: file it under the item it produces, with the
            # source and the odds or cost kept beside it.
            for produced in printouts.get(query.key_printout) or ():
                extra = {name: [flatten(v) for v in (printouts.get(name) or ())]
                         for name in query.printouts if name != query.key_printout}
                yield {
                    "key": flatten(produced), "property": query.name, "value": flatten(produced),
                    "group": query.group, "source_page": page, "extra": {k: v for k, v in extra.items() if v},
                    "pulled_at": observed, "api_url": api_url, "request_id": request_id,
                    "source": "gw2_wiki", "confidence": confidence,
                }
            continue
        values = printouts.get(query.name) or []
        if not values:
            yield {"key": page, "property": query.name, "value": None, "group": query.group,
                   "source_page": page, "extra": {}, "pulled_at": observed, "api_url": api_url,
                   "request_id": request_id, "source": "gw2_wiki", "confidence": confidence}
            continue
        for value in values:
            yield {"key": page, "property": query.name, "value": flatten(value), "group": query.group,
                   "source_page": page, "extra": {}, "pulled_at": observed, "api_url": api_url,
                   "request_id": request_id, "source": "gw2_wiki", "confidence": confidence}


class WikiRequirementsSource(ReferenceSource):
    """Requirements, prerequisites, unlocks, collections, identities and
    acquisition, as structured wiki facts."""

    name = "wiki-requirements"
    kind = "wiki"
    group = "web"
    confidence = "estimated"
    description = "what needs what and where things come from: requirements, collections, acquisition (GW2 Wiki)"
    live_filename = "requirements.jsonl"
    #: Loaded once and refreshed by hand.  Nothing here runs on a timer.
    default_cadence_days = 3650
    default_auto_adopt = True
    floor = 150_000

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def ask(self, settings: Settings) -> SemanticAsk:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return SemanticAsk(self.http, settings.reference.wiki_api_url)

    def _walk(self, asker: SemanticAsk, query: Query, prefix: str, depth: int = 0) -> dict[str, Any]:
        """One slice, cut finer for as long as it overflows."""
        results, overflowed = asker.slice(query, prefix)
        if not overflowed:
            return results
        if depth >= 3:
            raise RefreshError(
                f"'{query.name}' slice '{prefix}' still holds {RESET_AT:,}+ pages after three cuts; "
                f"the wiki's ask API cannot be paged past that and this slice would be silently truncated")
        for character in SLICE_PREFIXES:
            results.update(self._walk(asker, query, prefix + character, depth + 1))
        return results

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        asker = self.ask(settings)
        staging.mkdir(parents=True, exist_ok=True)
        part = staging / (self.live_filename + ".part")
        progress_path = staging / PROGRESS_FILENAME
        fingerprint = hashlib.sha256("\n".join(f"{q.name}|{q.condition}" for q in ALL_QUERIES).encode()).hexdigest()[:20]

        progress = _load_json(progress_path)
        if progress and progress.get("fingerprint") == fingerprint and part.is_file():
            resumed = True
        else:
            resumed = False
            progress = {"fingerprint": fingerprint, "request_id": new_request_id(), "done": [],
                        "empty": [], "facts": 0, "pages": {}, "requests_made": 0}
            part.write_text("", encoding="utf-8")
        done = set(progress["done"])
        request_id = progress["request_id"]

        for query in ALL_QUERIES:
            if query.name in done:
                continue
            observed = self.http.clock.now().isoformat()      # type: ignore[union-attr]
            pages: dict[str, Any] = {}
            try:
                for prefix in SLICE_PREFIXES:
                    pages.update(self._walk(asker, query, prefix))
            except Exception as exc:  # noqa: BLE001 - save what is done, let the pipeline record it
                progress["done"] = sorted(done)
                progress["requests_made"] = asker.requests_made
                write_json_atomically(progress_path, progress)
                raise RefreshError(
                    f"wiki requirements: '{query.name}' failed ({exc}); "
                    f"{len(done)} of {len(ALL_QUERIES)} queries saved, the next run resumes from there"
                ) from exc
            count = 0
            with part.open("a", encoding="utf-8") as out:
                for row in _rows_from(pages, query, observed=observed, request_id=request_id,
                                      api_url=settings.reference.wiki_api_url, confidence=self.confidence):
                    out.write(json.dumps(row) + "\n")
                    count += 1
            if count == 0:
                progress["empty"].append(query.name)
            progress["facts"] += count
            progress["pages"][query.name] = len(pages)
            done.add(query.name)
            progress["done"] = sorted(done)
            progress["requests_made"] = asker.requests_made
            write_json_atomically(progress_path, progress)

        target = staging / self.live_filename
        header = {HEADER_KEY: {
            "endpoint": "Semantic MediaWiki ask", "api_url": settings.reference.wiki_api_url,
            "fetched_at": self.http.clock.now().isoformat(),  # type: ignore[union-attr]
            "request_id": request_id, "requested": len(ALL_QUERIES),
            "returned": len(ALL_QUERIES) - len(progress["empty"]),
            "missing_ids": list(progress["empty"]), "invalid_ids": [],
            "facts": progress["facts"], "pages_per_query": progress["pages"],
            "slice_prefixes": list(SLICE_PREFIXES), "queries": [q.name for q in ALL_QUERIES],
            "requests_made": progress["requests_made"], "resumed": resumed,
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            out.write(part.read_text(encoding="utf-8"))
        tmp.replace(target)
        part.unlink(missing_ok=True)
        progress_path.unlink(missing_ok=True)
        return Fetched(path=target, origin=f"{settings.reference.wiki_api_url} ask",
                       upstream_version=f"{progress['facts']:,} facts")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            header = read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        facts = 0
        by_group: dict[str, int] = {}
        keys: set[str] = set()
        for row in read_rows(path):
            if not row.get("key"):
                continue
            facts += 1
            by_group[str(row.get("group"))] = by_group.get(str(row.get("group")), 0) + 1
            keys.add(str(row.get("key")))
        result.counts = {"facts": facts, "things": len(keys),
                         **{f"{g} facts": n for g, n in sorted(by_group.items())}}
        # The truncation this source exists to avoid leaves a telltale: a page
        # count sitting exactly on the cap.
        for name, pages in (header.get("pages_per_query") or {}).items():
            if pages in (5_000, 5_500):
                result.problems.append(f"'{name}' stopped at exactly {pages:,} pages, which is the wiki's cap, "
                                       f"not the end of the data")
        empty = header.get("missing_ids") or []
        if empty:
            result.notes.append(f"{len(empty)} query(ies) returned nothing: {', '.join(str(e) for e in empty[:6])}")
        if facts < self.floor:
            result.problems.append(f"only {facts:,} facts; at least {self.floor:,} expected")
        return result

    def content_hash(self, path: Path) -> str:
        digest = hashlib.sha256()
        for row in read_rows(path):
            digest.update(f"{row.get('key')}\x00{row.get('property')}\x00{row.get('value')}\n".encode())
        return f"sha256:{digest.hexdigest()}"

    def diff(self, old: Path, new: Path) -> list[str]:
        def facts_of(path: Path) -> set[tuple[str, str, str]]:
            return {(str(r.get("key")), str(r.get("property")), str(r.get("value")))
                    for r in read_rows(path) if r.get("key")}
        before, after = facts_of(old), facts_of(new)
        added, gone = after - before, before - after
        lines = []
        if added:
            lines.append(f"{len(added):,} fact(s) added")
        if gone:
            lines.append(f"{len(gone):,} fact(s) gone")
        return lines or ["no requirement facts changed"]


__all__ = ["WikiRequirementsSource", "SemanticAsk", "Query", "_rows_from", "ACCENTED_CAPITALS", "SUBJECT_QUERIES", "ACQUISITION_QUERIES",
           "ALL_QUERIES", "SLICE_PREFIXES", "ASK_LIMIT", "RESET_AT", "flatten"]
