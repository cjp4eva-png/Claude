"""The gem store as the game itself knows it: its catalogue and its schedule.

The gem store box read ONE source, the wiki's list page "Gem Store/data", and
that page was last edited on 17 September 22:10 UTC: the wiki is behind the
store.  On 20 September he found what it said wrong twice in ten minutes ("you
need to use more than the wiki! we have so many different resources!").

thatshaman's gem store tool reads the game's own data files and publishes them
as one file (https://www.thatshaman.com/tools/gemstore/gemstore.json, 697 KB):

* ``build`` - the game build the file was read from (207032 on 20 September);
* ``categories`` - the store's own tree of names (85);
* ``items`` - 2,036 things keyed by the game's own GUID, each with ``name``,
  ``i18n``, ``id`` (the API item id, 0 for 364 of them), ``image`` (the code of
  the OFFICIAL store picture, https://services.staticwars.com/gw2/img/content/
  <image>_large.png), ``flags`` and, for 356 bundles, ``contents``;
* ``schedule`` - 501 rows {item, category, start, end}, every start and end at
  16:00 UTC, "2050-01-01" standing for "no date".  The only place a past
  rotation date survives, so every adopted copy is kept (``keep_history``).

Beware the ``id``: measured on all 2,036 against his api-items on 20 September,
1,591 are the API item of the same name, 52 are not in the API at all, and 29
(the Living World episodes: "3. A Crack in the Ice" carries 63, which is the
API's "Leggings") carry a number that is not an item id.  So nothing here trusts
the id; the store's state module joins by name (block 13, section 3).

Asked once per run of its load, politely: one file, one request, with the
User-Agent that names Compass.  Weekly, and daily for the week after the game's
build changes, like everything a game update is a reason to refresh.
"""

from __future__ import annotations

from ..words import agreeing, counted

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Mapping

from ..pipeline import Validation
from .web import HttpFileSource

#: The file's four top keys, every one of them needed.
TOP_KEYS = ("build", "categories", "items", "schedule")
#: What stands for "no date" in the schedule.
NO_DATE_YEAR = "2050"
#: The share of things that must carry a name and a picture.
NAMED_SHARE = 0.95

FILENAME = "gemstore.json"
DIRNAME = "gemstore-catalogue"


def parse_utc(stamp: Any) -> _dt.datetime | None:
    """A schedule time as a UTC moment, or None when it does not parse."""
    text = str(stamp or "").strip()
    if not text:
        return None
    try:
        found = _dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if found.tzinfo is None:
        return None
    return found.astimezone(_dt.timezone.utc)


def is_no_date(stamp: Any) -> bool:
    """"2050-01-01T16:00:00Z" is the file's way of saying there is no date."""
    return str(stamp or "").startswith(NO_DATE_YEAR)


def load(reference_dir: str | Path) -> dict[str, Any] | None:
    """The adopted catalogue, or None when it has never been loaded."""
    path = Path(reference_dir) / DIRNAME / FILENAME
    if not path.is_file():
        return None
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, Mapping) else None


def measured(document: Any) -> tuple[dict[str, int], list[str]]:
    """What the file holds, in the contract's names, and what is wrong with it."""
    problems: list[str] = []
    if not isinstance(document, Mapping):
        return {}, ["expected a JSON object with build, categories, items and schedule"]
    present = [key for key in TOP_KEYS if key in document]
    missing = [key for key in TOP_KEYS if key not in document]
    if missing:
        problems.append("missing top keys: " + ", ".join(missing))
    items = document.get("items") if isinstance(document.get("items"), Mapping) else {}
    schedule = document.get("schedule") if isinstance(document.get("schedule"), list) else []
    categories = document.get("categories") if isinstance(document.get("categories"), Mapping) else {}
    in_items = sum(1 for row in schedule if isinstance(row, Mapping) and row.get("item") in items)
    parse = sum(1 for row in schedule if isinstance(row, Mapping)
                and parse_utc(row.get("start")) is not None and parse_utc(row.get("end")) is not None)
    named = sum(1 for thing in items.values()
                if isinstance(thing, Mapping) and str(thing.get("name") or "").strip() and thing.get("image"))
    dated = sum(1 for row in schedule if isinstance(row, Mapping) and not is_no_date(row.get("start")))
    counts = {"top_keys": len(present), "items": len(items), "schedule": len(schedule),
              "categories": len(categories), "schedule_items_in_items": in_items,
              "schedule_times_that_parse": parse, "named_with_a_picture": named,
              "schedule_dated": dated,
              "bundles": sum(1 for thing in items.values() if isinstance(thing, Mapping) and thing.get("contents"))}
    if in_items != len(schedule):
        problems.append(f"{counted(len(schedule) - in_items, 'schedule row')} name a thing that is not in items")
    if parse != len(schedule):
        problems.append(f"{counted(len(schedule) - parse, 'schedule row')} "
                        f"{agreeing(len(schedule) - parse, 'has', 'have')} a start or end that is not a UTC time")
    if items and named < NAMED_SHARE * len(items):
        problems.append(f"only {named:,} of {len(items):,} things carry a name and a picture "
                        f"(at least {NAMED_SHARE:.0%} expected)")
    return counts, problems


class GemStoreCatalogueSource(HttpFileSource):
    """The game's own gem store catalogue and schedule, from thatshaman's file."""

    name = DIRNAME
    confidence = "curated"
    description = ("the game's own gem store: every thing it sells, its official picture and its "
                   "rotation schedule (thatshaman's gemstore.json, read from the game's data files)")
    live_filename = FILENAME
    default_url = "https://www.thatshaman.com/tools/gemstore/gemstore.json"
    #: No hand-obtained copy: the site is the only place it comes from.
    patterns = ()
    default_cadence_days = 7
    default_auto_adopt = True
    #: The schedule is the only place a past rotation date survives.
    keep_history = True
    #: Weekly, and daily for the week after the build changes.
    refresh_on_game_build = True
    #: Nothing on the NAS to look at: the calendar and the build decide.
    is_due_looks_upstream = False

    #: The contract's floors, checked here too so a thin file never lands.
    floors: dict[str, int] = {"top_keys": 4, "items": 1900, "schedule": 300}

    def is_due(self, entry: Any, now: Any, store: Any) -> tuple[bool, str] | None:
        return None                      # the generic rules: its clock and the game build

    def version_of(self, path: Path) -> str | None:
        try:
            build = json.loads(path.read_text(encoding="utf-8")).get("build")
        except (OSError, ValueError, AttributeError):
            return None
        return f"build {build}" if build else None

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            result.problems.append(f"not JSON: {exc}")
            return result
        counts, problems = measured(document)
        result.counts = counts
        result.problems.extend(problems)
        for key, floor in self.floors.items():
            if counts.get(key, 0) < floor:
                result.problems.append(f"{key}: only {counts.get(key, 0):,}; at least {floor:,} expected")
        build = document.get("build") if isinstance(document, Mapping) else None
        result.version = f"build {build}" if build else None
        return result

    def diff(self, old: Path, new: Path) -> list[str]:
        try:
            before = json.loads(old.read_text(encoding="utf-8"))
            after = json.loads(new.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        was, now = before.get("items") or {}, after.get("items") or {}
        lines = []
        added = sorted(set(now) - set(was))
        if added:
            lines.append(f"things added: {len(added)} (e.g. {', '.join(str(now[g].get('name')) for g in added[:5])})")
        removed = sorted(set(was) - set(now))
        if removed:
            lines.append(f"things gone from the catalogue: {len(removed)}")
        if len(before.get("schedule") or ()) != len(after.get("schedule") or ()):
            lines.append(f"schedule rows: {len(before.get('schedule') or ())} -> {len(after.get('schedule') or ())}")
        return lines


__all__ = ["GemStoreCatalogueSource", "load", "measured", "parse_utc", "is_no_date", "TOP_KEYS",
           "DIRNAME", "FILENAME", "NO_DATE_YEAR"]
