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

from ..words import counted

import datetime as _dt
import hashlib
import json
import string
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence
from urllib.parse import urlencode

from gw2api.observability import get_logger
from gw2api.provenance import new_request_id
from gw2api.settings import Settings
from gw2api.storage import write_json_atomically, replace_patiently

from ..http import HttpClient
from ..manifest import parse_time
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows
from .wiki import DEFAULT_WIKI_API, PROGRESS_FILENAME, _load_json

#: The most one ask request returns.
ASK_LIMIT = 500
#: Past this offset the wiki restarts at the beginning without saying so, so no
#: single query may be allowed to hold more than this many results.
RESET_AT = 5_000

#: How the walk cuts its slices.  Part of every query's fingerprint, so that a
#: fix here re-runs every query rather than leaving the old answers in place.
#: 1 - title-initial slices, overflow found by the offset resetting.
#: 2 - a slice whose last page reaches the cap is an overflow too (2026-09-11).
#: 3 - the finer cut is spelled in lower case as well, so it matches anything
#:     (2026-09-11).  With only capitals every cut came back empty.
WALK_VERSION = "3"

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

#: What a *second* character can be, for cutting a slice that overflowed.
#: MediaWiki capitalises the first letter of every title, so [[~a*]] and [[~A*]]
#: are the same question and a first-character alphabet of capitals is enough.
#: From the second character on the wiki's ~ is case-sensitive: [[~AB*]] matches
#: nothing at all while [[~Ab*]] matches two hundred and fourteen pages.  Cutting
#: with capitals therefore found nothing, every time, and the overflowing slice
#: quietly kept the five thousand the cap had left it.  Measured 2026-09-11
#: across every title in the pull: sixty-seven distinct second characters, all
#: of them in this list.
FINER_PREFIXES: tuple[str, ...] = (
    tuple(string.ascii_lowercase) + tuple(string.ascii_uppercase)
    + tuple("áâäàæçêéëèïíîñœôöóúüûù") + ACCENTED_CAPITALS + tuple(string.digits)
    # "*" and "?" are the ~ pattern's own wildcards, so they cannot be asked for
    # literally; one page title in the whole pull contains a "?" and none a "*".
    + (" ", '"', "(", ")", "+", "'", "-", ".", ",", ":", "/", "%", "!", "&")
)


def _changed(since: str, subobjects: bool) -> str:
    """The condition that narrows a query to what the wiki has edited.

    A fact written on a page carries the page's modification date.  A fact on a
    sub-object does not carry one at all, so asking a sub-object query for
    things modified since a date answers nothing at all rather than answering
    "everything": measured against the wiki on 2026-09-12, "Sells item"
    modified since June came back empty on eighty-five thousand facts.  The
    sub-objects are reached through the page they hang off instead.
    """
    if not since:
        return ""
    if subobjects:
        return f"[[-Has subobject::<q>[[Modification date::>={since}]]</q>]]"
    return f"[[Modification date::>={since}]]"


#: How far before the last pull a top-up starts.  The wiki compares dates, and
#: whether it honours the time of day is not documented; a day of overlap costs
#: a few pages read twice and cannot miss one.
TOP_UP_SLACK_DAYS = 1


def since_date(stamp: str | None, *, slack_days: float = TOP_UP_SLACK_DAYS) -> str | None:
    """The date a top-up asks from, given when the copy in use was pulled."""
    when = parse_time(stamp)
    if when is None:
        return None
    return (when - _dt.timedelta(days=slack_days)).strftime("%Y-%m-%d")


def base_page(title: str) -> str:
    """The page a fact was written on, sub-object suffix and all removed."""
    return str(title or "").split("#", 1)[0]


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
    #: When the printout answers with a record rather than a page link, the field
    #: inside that record that names the item.  A reward track is like this: each
    #: entry is one record holding the item, its number in the track, how many and
    #: which game mode.
    record_item_field: str | None = None
    #: When the printout answers with a *list* of records that belong together -
    #: a recipe's ingredients, each with its own name, quantity and position -
    #: the field holding them.  They stay on one row, because a recipe is its
    #: whole ingredient list and not four unrelated facts, and the row is filed
    #: under what the recipe makes: the page the sub-object hangs off.
    records_field: str | None = None

    def ask(self, prefix: str, offset: int, *, since: str = "", subobjects: bool = False) -> str:
        wants = "".join(f"|?{p}" for p in self.printouts)
        return (f"{self.condition}{_changed(since, subobjects)}[[~{prefix}*]]"
                f"{wants}|limit={ASK_LIMIT}|offset={offset}")

    def fingerprint(self) -> str:
        """What this query asks for, and how the walk asks it.

        Changing any of it means re-running the query.  The walk's own version
        is part of it because a fix to how slices are cut changes what comes
        back just as surely as changing the question does: the answer already on
        disk was gathered by the old walk and cannot be trusted after the fix.
        """
        parts = [self.name, self.group, self.condition, "|".join(self.printouts),
                 self.key_printout or "", self.record_item_field or "",
                 self.records_field or "", WALK_VERSION]
        return hashlib.sha256("\x00".join(parts).encode()).hexdigest()[:16]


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
    #: Whether the *thing itself* is still in the game, which is a different
    #: question from whether a particular offer is.  Slumbering Conflux has been
    #: unobtainable since the Legendary Armory release in 2021: the item is
    #: marked Discontinued, no vendor offer is involved at all, and the
    #: availability carried on offers therefore never sees it.  Restricted to
    #: pages with a game id, so it is items rather than every page and
    #: sub-object the wiki marks.
    Query("Has availability", "availability", "[[Has availability::+]][[Has game id::+]]",
          ("Has availability", "Is historical")),
)

#: Whether an offer is still in the game.  Without these, a vendor removed in
#: 2016 reads exactly like one standing in Lion's Arch today: about 4,500 of the
#: 75,514 vendor offers are marked historical, and the Battle Master's Gift of
#: Battle for Badges of Honor - gone since 2016 - is the clearest of them.
#: Asked of every sub-object, because every road can be a closed one.
AVAILABILITY: tuple[str, ...] = ("Has availability", "Is historical")

#: Where a thing comes from, asked from the thing's own side so it can be looked
#: up by the item rather than by whoever provides it.
ACQUISITION_QUERIES: tuple[Query, ...] = (
    Query("Sells item", "acquisition", "[[Sells item::+]]",
          ("Sells item", "Has vendor", "Has item cost", "Has item quantity", "Located in") + AVAILABILITY,
          key_printout="Sells item"),
    Query("Drops item", "acquisition", "[[Drops item::+]]",
          ("Drops item", "Dropped by", "Has dropped item chance") + AVAILABILITY, key_printout="Drops item"),
    Query("Contains item", "acquisition", "[[Contains item::+]]",
          ("Contains item", "Contained in", "Has contained item chance") + AVAILABILITY,
          key_printout="Contains item"),
    Query("Gathered item", "acquisition", "[[Gathered item::+]]",
          ("Gathered item", "Gathered from") + AVAILABILITY, key_printout="Gathered item"),
    Query("Rewards item", "acquisition", "[[Rewards item::+]]",
          ("Rewards item", "Rewarded by", "Has rewarded item chance", "Has reward track item") + AVAILABILITY,
          key_printout="Rewards item"),
    #: "X salvages into Y" is written on X, so filing it under Y is what makes it
    #: answer the question a plan asks: where does Y come from?
    Query("Salvages into", "acquisition", "[[Salvages into::+]]", ("Salvages into",) + AVAILABILITY,
          key_printout="Salvages into"),
    #: Reward tracks.  A track's entries carry no "Rewards item" of their own, so
    #: asking that query for them reaches nothing; the way in is through the
    #: sub-object itself.  This is how Gift of Battle is known to be reward 40 of
    #: 40 of its own track.
    Query("Contains item in reward track", "acquisition",
          "[[Contains item in reward track.Has reward track item::+]]",
          ("Contains item in reward track",) + AVAILABILITY,
          key_printout="Contains item in reward track",
          record_item_field="Has reward track item"),
)

#: Recipes as the wiki writes them down, the Mystic Forge included.  The game's
#: API publishes crafting recipes and not one forge recipe, so until now a forge
#: recipe could only come from the addon database and nothing checked it.  With
#: these the addon database becomes the cross-check it should be.
RECIPE_QUERIES: tuple[Query, ...] = (
    Query("Has ingredient", "recipe", "[[Has ingredient::+]]",
          ("Has ingredient",) + AVAILABILITY, records_field="Has ingredient"),
)

ALL_QUERIES: tuple[Query, ...] = SUBJECT_QUERIES + ACQUISITION_QUERIES + RECIPE_QUERIES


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

    def slice(self, query: Query, prefix: str, *, since: str = "",
              subobjects: bool = False) -> tuple[dict[str, Any], bool]:
        """One slice, walked to its end.  Returns the results and whether the
        slice overflowed - which means it must be cut finer, never that it ended."""
        found: dict[str, Any] = {}
        offset = 0
        wanted = prefix.lower()
        while True:
            results, more = self.page(query.ask(prefix, offset, since=since, subobjects=subobjects))
            # A prefix the wiki does not honour matches everything, which would
            # look like one huge slice and quietly duplicate the whole dataset.
            # Only titles that really start with it are kept.
            found.update({t: r for t, r in results.items() if t.lower().startswith(wanted)})
            if more is None:
                # No continue offset is what the end of a slice looks like, and
                # it is also what the cap looks like: the wiki answers the page
                # that reaches 5,000 and then simply stops offering more.  A
                # slice whose last page sits against the cap is a truncation,
                # not an end, so it is cut finer like any other overflow.
                return found, offset + ASK_LIMIT >= RESET_AT
            if more <= offset:
                # The wiki restarted at the beginning without saying so.  This is
                # the overflow, not the end: the caller must slice finer.
                return found, True
            if more >= RESET_AT:
                return found, True
            offset = more



def _from_record(record: Any, item_field: str) -> tuple[str | None, dict[str, list[str]]]:
    """One sub-object record: the item it names, and everything else beside it.

    A reward-track entry answers as ``{"Has reward track item": {...}, "Has
    reward track item number": [40], ...}``, where the item itself is a page link
    nested one level further in.
    """
    if not isinstance(record, Mapping):
        return None, {}
    item = None
    extra: dict[str, list[str]] = {}
    for field, value in record.items():
        values = value.get("item") if isinstance(value, Mapping) else value
        if not isinstance(values, list):
            values = [values]
        flattened = [flatten(v) for v in values if v not in (None, "")]
        if field == item_field:
            item = flattened[0] if flattened else None
        elif flattened:
            extra[field] = flattened
    return item, extra


def _rows_from(results: Mapping[str, Any], query: Query, *, observed: str, request_id: str,
               api_url: str, confidence: str) -> Iterator[dict[str, Any]]:
    """Results turned into rows, filed under whatever the fact is *about*."""
    for page, row in results.items():
        printouts = (row.get("printouts") or {})
        if query.records_field:
            # A recipe: one row for the whole ingredient list, filed under the
            # thing it makes, which is the page the sub-object hangs off.
            records = printouts.get(query.records_field) or ()
            made = page.split("#", 1)[0]
            extra: dict[str, list[str]] = {}
            for record in records:
                if not isinstance(record, Mapping):
                    continue
                for field, value in record.items():
                    values = value.get("item") if isinstance(value, Mapping) else value
                    if not isinstance(values, list):
                        values = [values]
                    extra.setdefault(field, []).append(
                        "; ".join(flatten(v) for v in values if v not in (None, "")))
            for name in query.printouts:
                if name != query.records_field and printouts.get(name):
                    extra[name] = [flatten(v) for v in printouts[name]]
            if not extra:
                continue
            yield {"key": made, "property": query.name, "value": made, "group": query.group,
                   "source_page": page, "extra": {k: v for k, v in extra.items() if any(v)},
                   "pulled_at": observed, "api_url": api_url, "request_id": request_id,
                   "source": "gw2_wiki", "confidence": confidence}
            continue
        if query.key_printout:
            # An acquisition fact: file it under the item it produces, with the
            # source and the odds or cost kept beside it.
            for produced in printouts.get(query.key_printout) or ():
                if query.record_item_field:
                    item, extra = _from_record(produced, query.record_item_field)
                    if item is None:
                        continue
                else:
                    item = flatten(produced)
                    extra = {name: [flatten(v) for v in (printouts.get(name) or ())]
                             for name in query.printouts if name != query.key_printout}
                yield {
                    "key": item, "property": query.name, "value": item,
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



def _safe_name(name: str) -> str:
    """A query name as a file name."""
    return "".join(c if c.isalnum() else "-" for c in name).strip("-").lower()


def walk_slices(asker: SemanticAsk, query: Query, prefix: str = "", depth: int = 0, *,
                since: str = "", subobjects: bool = False) -> dict[str, Any]:
    """One slice, cut finer for as long as it overflows."""
    results, overflowed = asker.slice(query, prefix, since=since, subobjects=subobjects)
    if not overflowed:
        return results
    if depth >= 3:
        raise RefreshError(
            f"'{query.name}' slice '{prefix}' still holds {RESET_AT:,}+ pages after three cuts; "
            f"the wiki's ask API cannot be paged past that and this slice would be silently truncated")
    for character in FINER_PREFIXES:
        results.update(walk_slices(asker, query, prefix + character, depth + 1,
                                   since=since, subobjects=subobjects))
    return results


#: The query that asks only "what has the wiki edited".  No condition and no
#: printouts: the titles are the whole answer.
CHANGED_PAGES = Query("pages changed", "changed", "", ())


def pages_changed_since(asker: SemanticAsk, since: str) -> set[str]:
    """Every page the wiki has edited since ``since``.

    Started unsliced, because a week of edits is about two and a half thousand
    pages and five requests - measured on 2026-09-12.  The same cut-finer rule
    catches the day a patch lands and half the wiki is rewritten at once.
    """
    return {base_page(title) for title in walk_slices(asker, CHANGED_PAGES, "", since=since)}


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
    #: A top-up of the pages edited since the last pull: weekly, at every game
    #: update, and daily for the fortnight after one, because the wiki is
    #: filled in over days rather than in the first hour.
    default_cadence_days = 7
    default_auto_adopt = True
    refresh_on_game_build = True
    floor = 150_000

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def ask(self, settings: Settings) -> SemanticAsk:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return SemanticAsk(self.http, settings.reference.wiki_api_url)

    def _walk(self, asker: SemanticAsk, query: Query, prefix: str, depth: int = 0, *,
              since: str = "", subobjects: bool = False) -> dict[str, Any]:
        return walk_slices(asker, query, prefix, depth, since=since, subobjects=subobjects)

    def _pages_changed_since(self, asker: SemanticAsk, since: str) -> set[str]:
        return pages_changed_since(asker, since)

    def _top_up(self, asker: SemanticAsk, settings: Settings, parts: Path,
                state: dict[str, Any], since: str, request_id: str) -> dict[str, Any]:
        """Ask every seeded query again for what has changed, and merge.

        A page that changed replaces every fact it contributed: its old rows go
        and its current ones take their place.  That is what makes a removal
        land - a vendor offer taken off a page comes back from no query, and
        appending would leave the old price sitting beside no new one for ever.
        """
        changed = self._pages_changed_since(asker, since)
        observed = self.http.clock.now().isoformat()      # type: ignore[union-attr]
        report: dict[str, Any] = {"since": since, "pages_changed": len(changed),
                                  "queries": {}, "facts_added": 0, "facts_dropped": 0}
        for query in ALL_QUERIES:
            entry = state.get(query.name)
            if not entry or entry.get("fingerprint") != query.fingerprint():
                continue                       # not seeded: it is being walked in full anyway
            results: dict[str, Any] = {}
            for subobjects in (False, True):
                results.update(self._walk(asker, query, "", since=since, subobjects=subobjects))
            fresh = list(_rows_from(results, query, observed=observed, request_id=request_id,
                                    api_url=settings.reference.wiki_api_url,
                                    confidence=self.confidence))
            part = parts / (_safe_name(query.name) + ".jsonl")
            kept, dropped = [], 0
            if part.is_file():
                with part.open(encoding="utf-8") as handle:
                    for line in handle:
                        if not line.strip():
                            continue
                        row = json.loads(line)
                        if base_page(str(row.get("source_page") or row.get("key") or "")) in changed:
                            dropped += 1
                            continue
                        kept.append(line.rstrip("\n"))
            with part.open("w", encoding="utf-8") as out:
                for line in kept:
                    out.write(line + "\n")
                for row in fresh:
                    out.write(json.dumps(row) + "\n")
            entry["facts"] = len(kept) + len(fresh)
            entry["pulled_at"] = observed
            entry["topped_up_from"] = since
            state[query.name] = entry
            report["facts_added"] += len(fresh)
            report["facts_dropped"] += dropped
            if fresh or dropped:
                report["queries"][query.name] = {"added": len(fresh), "dropped": dropped}
        report["requests_made"] = asker.requests_made
        return report

    def seed_from(self, live: Path, staging: Path) -> list[str]:
        """Take the queries the copy in use already answers, so they are not re-run.

        A pull of this size costs an hour of the wiki's time.  Adding one
        property should cost one property, and it should still cost one property
        after the staging folder has been cleared - which it is on every
        successful adoption.  So a run that starts with nothing staged reads the
        copy already in use, splits it back into one file per query, and asks the
        wiki only for what is missing.

        Nothing is credited that cannot be shown to have been done: a query is
        taken from the copy only when its header says which slices were walked,
        and only the slices this code would walk today are credited.  Where the
        header records what each query asked for, a query whose question has
        since changed is not credited at all; an older header without that record
        credits by name, which is exactly right when queries have only been
        added.  Returns the names taken.
        """
        try:
            header = read_header(live)
        except (OSError, ValueError, json.JSONDecodeError):
            return []
        walked = [p for p in (header.get("slice_prefixes") or ()) if p in SLICE_PREFIXES]
        if not walked:
            return []                      # cannot say what was walked: run it all
        known = set(header.get("queries") or ())
        fingerprints = header.get("query_fingerprints") or {}
        wanted = {}
        for query in ALL_QUERIES:
            if query.name not in known:
                continue
            if fingerprints and fingerprints.get(query.name) != query.fingerprint():
                continue                   # it asks a different question now
            wanted[query.name] = query

        parts = staging / "parts"
        parts.mkdir(parents=True, exist_ok=True)
        handles = {name: (parts / (_safe_name(name) + ".jsonl")).open("w", encoding="utf-8")
                   for name in wanted}
        facts = dict.fromkeys(wanted, 0)
        pages: dict[str, set[str]] = {name: set() for name in wanted}
        try:
            for row in read_rows(live):
                name = str(row.get("property") or "")
                handle = handles.get(name)
                if handle is None:
                    continue
                handle.write(json.dumps(row) + "\n")
                facts[name] += 1
                pages[name].add(str(row.get("source_page") or row.get("key") or ""))
        finally:
            for handle in handles.values():
                handle.close()

        progress_path = staging / PROGRESS_FILENAME
        progress = _load_json(progress_path) or {"request_id": new_request_id(), "queries": {}}
        progress.setdefault("queries", {})
        taken = []
        for name, query in wanted.items():
            if not facts[name]:
                (parts / (_safe_name(name) + ".jsonl")).unlink(missing_ok=True)
                continue                   # the copy holds nothing for it: pull it
            progress["queries"][name] = {
                "fingerprint": query.fingerprint(), "prefixes": sorted(walked),
                "pages": len(pages[name]), "facts": facts[name],
                "seeded_from": str(live.name),
                # When what was just credited was actually pulled, which is where
                # the next top-up starts from.
                "pulled_at": str(header.get("fetched_at") or ""),
            }
            taken.append(name)
        write_json_atomically(progress_path, progress)
        return sorted(taken)

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        """Pull whatever is not already pulled.

        Progress is kept per query and per slice, in a file of its own for each
        query.  Adding one property therefore runs one property: the thirty-odd
        already fetched are kept as they are.  Adding a slice prefix runs that
        prefix for each query rather than the whole query again.  Only a change
        to what a query actually asks for throws that query's own work away.

        When nothing at all is staged - a fresh machine, or the ordinary case
        after a successful adoption cleared the folder - the copy already in use
        is read back into per-query files first, so the same rule holds across
        runs and not only within one.
        """
        asker = self.ask(settings)
        staging.mkdir(parents=True, exist_ok=True)
        parts = staging / "parts"
        parts.mkdir(exist_ok=True)
        progress_path = staging / PROGRESS_FILENAME
        progress = _load_json(progress_path) or {}
        if not isinstance(progress.get("queries"), dict):
            progress = {"request_id": new_request_id(), "queries": {}}
        request_id = progress.setdefault("request_id", new_request_id())
        state: dict[str, Any] = progress["queries"]
        topped_up: dict[str, Any] = {}
        if not state:
            live = Path(settings.reference.directory) / self.name / self.live_filename
            if live.is_file():
                taken = self.seed_from(live, staging)
                if taken:
                    progress = _load_json(progress_path) or progress
                    progress.setdefault("request_id", request_id)
                    state = progress["queries"]
                    get_logger("reference").info(
                        "wiki requirements: %d query(s) taken from the copy in use; "
                        "asking the wiki only for the rest", len(taken))
        resumed = bool(state)

        # Everything credited from the copy in use is as old as that copy, so
        # ask the wiki what it has edited since and replace those pages' facts.
        # Anything not credited is being walked in full below and needs none of
        # this.  A top-up that fails is a failed refresh: the copy in use stays,
        # and the whole thing is tried again at the next check rather than a
        # half-topped-up file being adopted.
        if state and not progress.get("topped_up_at"):
            since = min((since_date(e.get("pulled_at")) for e in state.values()
                         if e.get("pulled_at")), default=None)
            if since:
                topped_up = self._top_up(asker, settings, parts, state, since, request_id)
                progress["topped_up_at"] = self.http.clock.now().isoformat()  # type: ignore[union-attr]
                progress["topped_up"] = topped_up
                write_json_atomically(progress_path, progress)
                get_logger("reference").info(
                    "wiki requirements topped up: %d page(s) changed since %s, "
                    "%d fact(s) replaced by %d", topped_up.get("pages_changed", 0), since,
                    topped_up.get("facts_dropped", 0), topped_up.get("facts_added", 0))
        elif progress.get("topped_up"):
            topped_up = progress["topped_up"]

        for query in ALL_QUERIES:
            entry = state.get(query.name) or {}
            part = parts / (_safe_name(query.name) + ".jsonl")
            if entry.get("fingerprint") != query.fingerprint():
                entry = {"fingerprint": query.fingerprint(), "prefixes": [], "pages": 0, "facts": 0}
                part.unlink(missing_ok=True)
            done_prefixes = set(entry.get("prefixes") or ())
            missing = [p for p in SLICE_PREFIXES if p not in done_prefixes]
            if not missing:
                state[query.name] = entry
                continue
            observed = self.http.clock.now().isoformat()      # type: ignore[union-attr]
            for prefix in missing:
                try:
                    pages = self._walk(asker, query, prefix)
                except Exception as exc:  # noqa: BLE001 - keep what is done, let the pipeline record it
                    state[query.name] = entry
                    progress["requests_made"] = asker.requests_made
                    write_json_atomically(progress_path, progress)
                    raise RefreshError(
                        f"wiki requirements: '{query.name}' slice '{prefix}' failed ({exc}); "
                        f"everything already pulled is kept and the next run carries on from here"
                    ) from exc
                with part.open("a", encoding="utf-8") as out:
                    for row in _rows_from(pages, query, observed=observed, request_id=request_id,
                                          api_url=settings.reference.wiki_api_url, confidence=self.confidence):
                        out.write(json.dumps(row) + "\n")
                        entry["facts"] = entry.get("facts", 0) + 1
                entry["pages"] = entry.get("pages", 0) + len(pages)
                entry["prefixes"] = sorted(done_prefixes | {prefix})
                done_prefixes.add(prefix)
                state[query.name] = entry
                progress["requests_made"] = asker.requests_made
                write_json_atomically(progress_path, progress)

        target = staging / self.live_filename
        facts = sum(int(e.get("facts", 0)) for e in state.values())
        empty = [name for name, e in state.items() if not e.get("facts")]
        header = {HEADER_KEY: {
            "endpoint": "Semantic MediaWiki ask", "api_url": settings.reference.wiki_api_url,
            "fetched_at": self.http.clock.now().isoformat(),  # type: ignore[union-attr]
            "request_id": request_id, "requested": len(ALL_QUERIES),
            "returned": len(ALL_QUERIES) - len(empty),
            "missing_ids": empty, "invalid_ids": [],
            "facts": facts,
            "pages_per_query": {name: int(e.get("pages", 0)) for name, e in sorted(state.items())},
            "slice_prefixes": list(SLICE_PREFIXES), "queries": [q.name for q in ALL_QUERIES],
            # What each query actually asked for, so a later run can tell whether
            # the copy on disk still answers the question this code is asking.
            "query_fingerprints": {q.name: q.fingerprint() for q in ALL_QUERIES},
            "requests_made": progress.get("requests_made", asker.requests_made), "resumed": resumed,
            # What the last top-up did, so the next one knows where to start and
            # the status screen can say what changed.
            "topped_up": topped_up or None,
            "pulled_at_per_query": {name: str(e.get("pulled_at") or "")
                                    for name, e in sorted(state.items()) if e.get("pulled_at")},
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for query in ALL_QUERIES:
                part = parts / (_safe_name(query.name) + ".jsonl")
                if part.is_file():
                    out.write(part.read_text(encoding="utf-8"))
        replace_patiently(tmp, target)
        return Fetched(path=target, origin=f"{settings.reference.wiki_api_url} ask",
                       upstream_version=f"{facts:,} facts")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            header = read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        facts = 0
        by_group: dict[str, int] = {}
        by_property: dict[str, set[str]] = {}
        by_slice: dict[tuple[str, str], set[str]] = {}
        keys: set[str] = set()
        for row in read_rows(path):
            if not row.get("key"):
                continue
            facts += 1
            by_group[str(row.get("group"))] = by_group.get(str(row.get("group")), 0) + 1
            # Per property, counted in pages rather than facts, because that is
            # what the contract's floors are measured in and what the wiki's
            # truncation showed up in.
            page = str(row.get("source_page") or row.get("key"))
            by_property.setdefault(str(row.get("property")), set()).add(page)
            by_slice.setdefault((str(row.get("property")), page[:1].upper()), set()).add(page)
            keys.add(str(row.get("key")))
        result.counts = {"facts": facts, "things": len(keys),
                         **{f"{g} facts": n for g, n in sorted(by_group.items())},
                         **{name: len(pages) for name, pages in sorted(by_property.items())}}
        # The truncation this source exists to avoid leaves a telltale: a page
        # count sitting exactly on the cap.
        for name, pages in (header.get("pages_per_query") or {}).items():
            if pages in (5_000, 5_500):
                result.problems.append(f"'{name}' stopped at exactly {pages:,} pages, which is the wiki's cap, "
                                       f"not the end of the data")
        # And the same mark one level down, which is where it really shows.  A
        # query is asked in sixty-four slices by title initial; nine of those
        # slices stopping dead on 5,000 leaves a whole-query total nowhere near
        # the cap, and that is how this got through twice.
        for (name, letter), pages in sorted(by_slice.items()):
            # Landing *on* the cap and stopping is the mark, give or take the
            # handful of titles the prefix filter drops - the truncated pull
            # showed 4,997, 4,998 and 5,000.  Being over it is the opposite:
            # that slice overflowed, was cut finer, and the cut brought back
            # what the cap had hidden.  Being comfortably under it is simply a
            # slice that fits.
            if RESET_AT - 10 <= len(pages) <= RESET_AT:
                result.problems.append(
                    f"'{name}' stops at {len(pages):,} pages under '{letter}', against the wiki's "
                    f"cap of {RESET_AT:,} for one slice; that is the cap, not the end of the data")
        empty = header.get("missing_ids") or []
        if empty:
            result.notes.append(f"{len(empty)} query(ies) returned nothing: {', '.join(str(e) for e in empty[:6])}")
        if facts < self.floor:
            result.problems.append(f"only {facts:,} facts; at least {self.floor:,} expected")
        return result

    def content_hash(self, path: Path) -> str:
        """What this file says, ignoring only when it was fetched.

        Everything beside the fact counts: the vendor, the price, the odds and
        whether the offer is still in the game all live in ``extra``.  A hash
        that skipped them called a pull that added availability to 75,514 vendor
        offers "unchanged" and threw the pull away.  Values are sorted, so the
        order two runs happen to write things in is not a change.
        """
        digest = hashlib.sha256()
        for row in read_rows(path):
            extra = row.get("extra") or {}
            beside = ";".join(f"{k}=" + ",".join(sorted(str(v) for v in (extra.get(k) or ())))
                              for k in sorted(extra))
            digest.update(f"{row.get('key')}\x00{row.get('property')}\x00{row.get('value')}"
                          f"\x00{row.get('source_page')}\x00{beside}\n".encode())
        return f"sha256:{digest.hexdigest()}"

    def diff(self, old: Path, new: Path) -> list[str]:
        def facts_of(path: Path) -> set[tuple[str, str, str]]:
            return {(str(r.get("key")), str(r.get("property")), str(r.get("value")))
                    for r in read_rows(path) if r.get("key")}
        before, after = facts_of(old), facts_of(new)
        added, gone = after - before, before - after
        lines = []
        if added:
            lines.append(f"{counted(len(added), 'fact')} added")
        if gone:
            lines.append(f"{counted(len(gone), 'fact')} gone")
        return lines or ["no requirement facts changed"]


__all__ = ["WikiRequirementsSource", "SemanticAsk", "Query", "_rows_from", "ACCENTED_CAPITALS", "SUBJECT_QUERIES", "ACQUISITION_QUERIES",
           "ALL_QUERIES", "RECIPE_QUERIES", "SLICE_PREFIXES", "FINER_PREFIXES",
           "ASK_LIMIT", "RESET_AT", "WALK_VERSION", "flatten"]
