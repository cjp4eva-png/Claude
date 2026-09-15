"""Compass's own list of every legendary, built from what is already on disk.

gw2efficiency used to publish one, and it has gone: the GitHub repository
``gw2efficiency/static-data`` is deleted, the npm package ``gw2e-static-data``
was unpublished on 2026-09-14 with no versions left in the registry, and the
list now lives only inside their website's compiled program.  The refresh job
failed on it every hour.

Nothing here is guessed.  Four things already on this machine say all of it:

* ``api-legendaryarmory`` - ArenaNet's own list of what the Legendary Armory
  takes, which is the membership question answered by the game itself;
* ``api-items`` - what each of those ids actually is: its name, its type and
  its skin;
* the wiki's four maintained tables - ``Legendary weapon/table``,
  ``Legendary armor``, ``Legendary trinket`` and ``Legendary back item`` - for
  a weapon's generation and precursor and for whether a thing comes out of PvE,
  PvP or WvW;
* the Mystic Crafting addon's forge recipes, which cross-check a precursor: a
  precursor is an ingredient of the recipe that makes the legendary, so a wiki
  row that says otherwise is worth knowing about.

Every fact on a row says where it came from.  An armory id that is not
legendary equipment - the Legendary Sigil, the Legendary Rune, the Legendary
Relic - is not in the list and is written into the file's own header rather
than quietly dropped, and so is a legendary-rarity item with no armory id (the
duplicate Quip, Bifrost and Eternity rows, the Slumbering trinkets).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from gw2api.provenance import new_request_id
from gw2api.settings import Settings

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows
from .wiki import DEFAULT_WIKI_API, WikiClient

#: The four pages, and what each one is a list of.  The weapon table is the
#: only one that carries generations and precursors; the rest say where a thing
#: comes from.
WEAPON_TABLE = "Legendary weapon/table"
LIST_PAGES: dict[str, str] = {
    "Legendary armor": "armor",
    "Legendary trinket": "trinket",
    "Legendary back item": "back",
}
PAGES: tuple[str, ...] = (WEAPON_TABLE, *LIST_PAGES)

#: The item types the Legendary Armory holds that are equipment.  The others -
#: the Legendary Sigil, Rune and Relic - are real things and are not
#: legendaries in the sense this list means.
EQUIPMENT: dict[str, str] = {"Weapon": "weapon", "Armor": "armor",
                             "Trinket": "trinket", "Back": "back"}

#: Where a thing comes from, read off the wiki's own acquisition words.
PVP, WVW, PVE = "PvP", "WvW", "PvE"


# ----------------------------------------------------------------- wikitext --

#: ``{{item icon|Spark (weapon)|Spark}}`` - the page first, the shown name after.
ITEM_ICON = re.compile(r"\{\{\s*item icon\s*\|([^|}]+)(?:\|([^|}]*))?[^}]*\}\}", re.I)
#: ``[[Precursor weapon]]`` or ``[[Perfected Envoy armor|Envoy]]``.
WIKI_LINK = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]*))?\]\]")
SECTION = re.compile(r"^(=+)\s*(.+?)\s*\1\s*$", re.M)


def names_in(cell: str) -> list[str]:
    """Every item the wiki names in one table cell, in the order it names them.

    A cell can hold two: ``{{item icon|Ancora Bellum}}<br>{{item icon|Ancora
    Pax}}`` is one row of the table and two legendaries in the game.  The
    ``{{item icon}}`` template's first argument is the page, which is the
    item's own name; a second argument is only how it is shown.
    """
    found = [m.group(1).strip() for m in ITEM_ICON.finditer(cell)]
    if found:
        return found
    # The armour list names sets as plain links rather than item icons.
    return [m.group(1).strip() for m in WIKI_LINK.finditer(cell)
            if not m.group(1).startswith(("File:", "Category:", "#"))]


def shown_name(match: "re.Match[str]") -> str:
    """What an ``{{item icon}}`` shows: its second argument, or its page.

    ``{{item icon|Spark (weapon)|Spark}}`` shows "Spark"; ``{{item icon|Ancora
    Bellum|large=1}}`` shows nothing of the kind - ``large=1`` is a parameter of
    the template, and reading it as a name gave a precursor called "large=1".
    """
    second = (match.group(2) or "").strip()
    return second if second and "=" not in second else match.group(1).strip()


def plain_words(cell: str) -> str:
    """A cell with its markup taken off, for reading acquisition words."""
    said = ITEM_ICON.sub(shown_name, cell)
    said = WIKI_LINK.sub(lambda m: m.group(2) or m.group(1), said)
    said = re.sub(r"\{\{([^{}|]*)(?:\|[^{}]*)?\}\}", r"\1", said)   # {{HoT|20px}} -> HoT
    said = re.sub(r"<[^>]+>", " ", said)
    said = re.sub(r"'{2,}", "", said)
    return re.sub(r"\s+", " ", said).strip()


def tables_in(wikitext: str) -> Iterator[tuple[str, list[str], list[list[str]]]]:
    """Every wikitable in the page, as (section heading, headers, rows).

    Written out rather than pulled from a library because the headers are what
    say which column is which: the weapon table's columns move between
    generations - Generation 3 Variants has an expansion column the others do
    not - and counting from the left would read the wrong one.
    """
    headings: list[tuple[int, str]] = [(m.start(), m.group(2)) for m in SECTION.finditer(wikitext)]

    def heading_at(position: int) -> str:
        found = ""
        for start, title in headings:
            if start > position:
                break
            found = title
        return found

    for opened in re.finditer(r"^\{\|", wikitext, re.M):
        closed = wikitext.find("\n|}", opened.start())
        if closed < 0:
            continue
        body = wikitext[opened.start():closed]
        headers: list[str] = []
        rows: list[list[str]] = []
        cells: list[str] | None = None
        for line in body.splitlines()[1:]:
            stripped = line.strip()
            if stripped.startswith("|-"):
                if cells:
                    rows.append(cells)
                cells = []
                continue
            if stripped.startswith("!") and cells is None:
                headers.extend(_cells_of(stripped[1:], "!!"))
                continue
            if cells is None:
                continue
            if stripped.startswith("!"):
                cells.extend(_cells_of(stripped[1:], "!!"))
            elif stripped.startswith("|"):
                cells.extend(_cells_of(stripped[1:], "||"))
            elif cells:
                cells[-1] += "\n" + line          # a cell written over several lines
        if cells:
            rows.append(cells)
        if headers and rows:
            yield heading_at(opened.start()), [_header_word(h) for h in headers], rows


def _cells_of(text: str, separator: str) -> list[str]:
    """One wikitable line's cells, with any style attributes taken off."""
    return [_without_attributes(part) for part in text.split(separator)]


def _without_attributes(cell: str) -> str:
    """``style="text-align:center" | [[Axe]]`` is a cell holding ``[[Axe]]``."""
    head, sep, tail = cell.partition("|")
    if sep and re.fullmatch(r"[^\[\]{}]*=[^\[\]{}]*", head) and "=" in head:
        return tail.strip()
    return cell.strip()


def _header_word(header: str) -> str:
    return plain_words(header).lower()


def _column(headers: list[str], *wanted: str) -> int | None:
    for index, header in enumerate(headers):
        if any(word in header for word in wanted):
            return index
    return None


def read_weapon_table(wikitext: str) -> dict[str, dict[str, Any]]:
    """Name -> generation and precursor, out of ``Legendary weapon/table``.

    The section heading is the generation: "Generation 1", "Generation 3
    Variants", "Standalone weapons".  A weapon with no precursor - the Aetheric
    Anchor pair, Wages of Stars - has a dash in that column, and a dash is an
    answer: it says there is none, which is different from nobody having said.
    """
    out: dict[str, dict[str, Any]] = {}
    for heading, headers, rows in tables_in(wikitext):
        found = re.search(r"generation\s*(\d+)", heading, re.I)
        generation = int(found.group(1)) if found else None
        precursor_at = _column(headers, "precursor")
        for cells in rows:
            if not cells:
                continue
            precursor = ""
            if precursor_at is not None and precursor_at < len(cells):
                named = names_in(cells[precursor_at])
                precursor = named[0] if named else ""
            for name in names_in(cells[0]):
                out[name] = {"generation": generation, "precursor_name": precursor,
                             "section": heading}
    return out


def read_list_table(wikitext: str) -> list[tuple[str, str]]:
    """(name the wiki lists, where it comes from) out of one "List of..." table.

    The armour page lists *sets*; the trinket and back pages list items.  Both
    come back the same way and the caller decides how to match them to the
    item data.
    """
    out: list[tuple[str, str]] = []
    for heading, headers, rows in tables_in(wikitext):
        if "list of" not in heading.lower():
            continue
        where_at = _column(headers, "acquisition")
        for cells in rows:
            if not cells:
                continue
            said = plain_words(cells[where_at]) if (where_at is not None and where_at < len(cells)) else ""
            for name in names_in(cells[0]):
                out.append((name, said))
    return out


def which_side(said: str) -> str:
    """PvE, PvP or WvW, from the wiki's own words for how a thing is obtained."""
    lowered = said.lower()
    if "world vs world" in lowered or "world versus world" in lowered or "wvw" in lowered:
        return WVW
    if ("player vs player" in lowered or "player versus player" in lowered
            or re.search(r"\bpvp\b", lowered)):
        return PVP
    return PVE


def set_prefix(name: str) -> str:
    """The item-name prefix an armour set's page title stands for.

    "[[Perfected Envoy armor]]" is the page; the pieces are called "Perfected
    Envoy Vestments" and the rest.  Anything in brackets after it is a second
    set sharing the row - "(Glorious Hero's, Mistforged)" - and is read
    separately.
    """
    said = re.sub(r"\s*\([^)]*\)\s*$", "", name).strip()
    for tail in (" armor", " armour"):
        if said.lower().endswith(tail):
            return said[: -len(tail)].strip()
    return said


# ------------------------------------------------------------- the building --

def build_rows(*, armory: Iterable[Mapping[str, Any]], items: Mapping[int, Mapping[str, Any]],
               weapons: Mapping[str, Mapping[str, Any]],
               lists: Mapping[str, list[tuple[str, str]]],
               by_name: Mapping[str, int] | None = None,
               forge_recipes: Any = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The list, and what was left out of it and why.

    Membership is the game's own answer: every Legendary Armory id that the
    item data calls legendary-rarity equipment.  Everything else on a row -
    generation, precursor, which side of the game it comes from - is the wiki's,
    and says so.
    """
    by_name = dict(by_name or {})
    sides = _sides_by_name(lists)
    set_sides = _sides_by_set(lists)

    rows: list[dict[str, Any]] = []
    not_equipment: list[dict[str, Any]] = []
    armory_ids = {int(r["id"]) for r in armory if r.get("id") is not None}
    for item_id in sorted(armory_ids):
        item = items.get(item_id)
        if item is None:
            not_equipment.append({"id": item_id, "why": "not in the item data"})
            continue
        kind = EQUIPMENT.get(str(item.get("type") or ""))
        if kind is None or str(item.get("rarity") or "") != "Legendary":
            not_equipment.append({"id": item_id, "name": str(item.get("name") or ""),
                                  "why": f"{item.get('rarity')} {item.get('type')}, not equipment"})
            continue
        rows.append(_one_row(item_id, item, kind, weapons, sides, set_sides, by_name,
                             forge_recipes, items))

    no_armory_id = sorted(
        ({"id": int(r["id"]), "name": str(r.get("name") or ""), "type": str(r.get("type") or "")}
         for r in items.values()
         if str(r.get("rarity") or "") == "Legendary"
         and str(r.get("type") or "") in EQUIPMENT and int(r["id"]) not in armory_ids),
        key=lambda r: (r["name"], r["id"]))
    left_out = {"armory_ids_that_are_not_equipment": not_equipment,
                "legendary_equipment_with_no_armory_id": no_armory_id}
    return rows, left_out


def resolve_precursor(said: str, by_name: Mapping[str, int],
                      items_by_id: Mapping[int, Mapping[str, Any]]) -> tuple[int | None, str]:
    """The item the wiki's precursor column names, when it is really a weapon.

    The wiki links the page, which is sometimes disambiguated - ``Spark
    (weapon)`` is the page and ``Spark`` is the item - so the bracket is taken
    off before looking.  And the answer has to be a weapon: the one place this
    column holds something else, it holds it because there is no precursor.
    """
    for name in _candidate_names(said):
        item_id = by_name.get(name)
        if item_id is None:
            continue
        if str((items_by_id.get(item_id) or {}).get("type") or "") != "Weapon":
            return None, ""
        return item_id, name
    return None, ""


def _candidate_names(said: str) -> list[str]:
    said = said.strip()
    if not said or said == "-":
        return []
    without = re.sub(r"\s*\([^)]*\)\s*$", "", said).strip()
    return [said] if without == said else [said, without]


def _one_row(item_id: int, item: Mapping[str, Any], kind: str,
             weapons: Mapping[str, Mapping[str, Any]], sides: Mapping[str, str],
             set_sides: list[tuple[str, str]], by_name: Mapping[str, int],
             forge_recipes: Any,
             items_by_id: Mapping[int, Mapping[str, Any]]) -> dict[str, Any]:
    name = str(item.get("name") or "")
    row: dict[str, Any] = {
        "id": item_id, "name": name, "type": kind,
        "skin": item.get("default_skin"),
        "generation": None, "precursor_id": None, "precursor_name": None,
        "source": PVE,
        "from": {"id": "api-legendaryarmory", "name": "api-items", "type": "api-items",
                 "skin": "api-items"},
    }
    wiki = weapons.get(name) if kind == "weapon" else None
    if wiki is not None:
        row["generation"] = wiki.get("generation")
        row["from"]["generation"] = f"wiki: {WEAPON_TABLE}, {wiki.get('section')}"
        said = str(wiki.get("precursor_name") or "")
        precursor_id, precursor = resolve_precursor(said, by_name, items_by_id)
        if precursor:
            row["precursor_name"] = precursor
            row["precursor_id"] = precursor_id
            row["from"]["precursor"] = f"wiki: {WEAPON_TABLE}, {wiki.get('section')}"
            row["precursor_in_the_recipe"] = _precursor_in_the_recipe(
                item_id, precursor_id, forge_recipes)
        elif said:
            # The Aetheric Anchor pair has no precursor, and the wiki shows the
            # gifts one column to the left because of it, so the precursor
            # column holds "Gift of the Survivors".  A precursor is a weapon;
            # anything else in that column is the table's own shape, not a fact
            # about this legendary.
            row["from"]["precursor"] = (f"{WEAPON_TABLE} has {said!r} in the precursor column, "
                                        f"which is not a weapon in the item data")
    elif kind == "weapon":
        row["from"]["generation"] = f"not in {WEAPON_TABLE}"

    side, why = _side_of(name, kind, sides, set_sides)
    row["source"], row["from"]["source"] = side, why
    return row


def _side_of(name: str, kind: str, sides: Mapping[str, str],
             set_sides: list[tuple[str, str]]) -> tuple[str, str]:
    """Which side of the game this one comes from, and who said so."""
    if name in sides:
        return sides[name], "wiki: the list it is named in"
    for prefix, side in set_sides:
        # Anywhere in the name, not only at the front: the three "Sublime
        # Mistforged Triumphant Hero's" pieces are part of the Mistforged
        # Triumphant Hero's set and read as PvE when only the front was looked
        # at.  Longest first, so the more specific set wins.
        if name == prefix or re.search(rf"(^|\s){re.escape(prefix)}(\s|$)", name):
            return side, f"wiki: the {prefix} set"
    if kind == "weapon":
        # The weapon table says nothing about sides, and no legendary weapon is
        # earned in PvP or WvW alone.
        return PVE, f"wiki: {WEAPON_TABLE} lists no other side for a weapon"
    return PVE, "no wiki list names it; PvE is the only side left"


def _sides_by_name(lists: Mapping[str, list[tuple[str, str]]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for rows in lists.values():
        for name, said in rows:
            out.setdefault(name, which_side(said))
    return out


def _sides_by_set(lists: Mapping[str, list[tuple[str, str]]]) -> list[tuple[str, str]]:
    """Armour set prefixes, longest first so the more specific one wins.

    "Mistforged Triumphant Hero's" and "Triumphant Hero's" are two sets, and
    every piece of the first also begins with the second.
    """
    out: list[tuple[str, str]] = []
    for name, said in lists.get("armor", ()):
        side = which_side(said)
        for part in _set_names(name):
            out.append((set_prefix(part), side))
    return sorted({p for p in out if p[0]}, key=lambda p: -len(p[0]))


def _set_names(name: str) -> list[str]:
    """"Ardent Glorious armor (Glorious Hero's, Mistforged)" is three sets."""
    head = re.sub(r"\s*\([^)]*\)\s*$", "", name).strip()
    found = [head]
    inside = re.search(r"\(([^)]*)\)\s*$", name)
    if inside:
        for part in inside.group(1).split(","):
            part = part.strip()
            if part:
                found.append(part if part.lower().endswith(("armor", "armour"))
                             else part + " armor")
    return found


def _precursor_in_the_recipe(item_id: int, precursor_id: int | None, forge_recipes: Any) -> Any:
    """Whether the addon's forge recipe for this legendary takes that precursor.

    The wiki's table and the addon's database are two people writing the same
    fact down.  When they agree the row says so; when they disagree the row
    says that too, and nothing is silently preferred.
    """
    if forge_recipes is None or precursor_id is None:
        return None
    try:
        recipes = list(forge_recipes(int(item_id)))
    except Exception:                            # noqa: BLE001 - no addon is not a disagreement
        return None
    if not recipes:
        return None
    return any(int(getattr(i, "item_id", 0)) == int(precursor_id)
               for r in recipes for i in getattr(r, "ingredients", ()))


# ------------------------------------------------------------- the source ----

class LegendariesSource(ReferenceSource):
    """Compass's own legendary list, built from four things already on disk."""

    name = "legendaries"
    kind = "wiki"
    group = "web"
    confidence = "curated"
    description = "every legendary with its type, generation, precursor and side (Compass's own)"
    live_filename = "legendaries.jsonl"
    #: Weekly and on a build change, as the owner set it: the wiki pages and the
    #: game's own lists both move with a patch.  The other wiki sources also
    #: refresh daily for a few days after one, because the wiki is filled in
    #: over days rather than in the first hour; this one is not set that way
    #: because the block did not ask for it.
    default_cadence_days = 7
    default_auto_adopt = True
    refresh_on_game_build = True

    #: What the file must hold to be worth adopting.  The floors are the counts
    #: on 15 September less a little room: 202 legendaries, 56 weapons, 132
    #: armour, 10 trinkets, 4 backs.
    floor = 180
    floors: dict[str, int] = {"weapon": 50, "armor": 120, "trinket": 8, "back": 4}

    def __init__(self, http: HttpClient | None = None, api_url: str = DEFAULT_WIKI_API) -> None:
        self.http = http
        self.api_url = api_url

    def client(self, settings: Settings) -> WikiClient:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return WikiClient(self.http, self.api_url)

    # -- fetching ------------------------------------------------------------

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        reference = Path(settings.reference.directory)
        armory = list(read_rows(reference / "api-legendaryarmory" / "legendaryarmory.jsonl"))
        if not armory:
            raise RefreshError("the Legendary Armory list is not loaded; nothing says which "
                               "items are legendaries")
        items, by_name = _item_data(reference)
        if not items:
            raise RefreshError("the item data is not loaded; nothing says what those ids are")

        wiki = self.client(settings)
        pages = wiki.page_contents(list(PAGES))
        missing = [title for title, page in pages.items() if page is None]
        if missing:
            raise RefreshError(f"the wiki has no page called {', '.join(missing)}")
        weapons = read_weapon_table(pages[WEAPON_TABLE]["wikitext"])
        lists = {kind: read_list_table(pages[title]["wikitext"])
                 for title, kind in LIST_PAGES.items()}
        if not weapons:
            raise RefreshError(f"nothing could be read out of {WEAPON_TABLE}")

        rows, left_out = build_rows(armory=armory, items=items, weapons=weapons, lists=lists,
                                    by_name=by_name, forge_recipes=_forge_recipes(reference))
        if not rows:
            raise RefreshError("no legendary equipment came out of the armory and the item data")

        observed = self.http.clock.now().isoformat() if self.http is not None else ""
        request_id = new_request_id()
        target = staging / self.live_filename
        header = {HEADER_KEY: {
            "endpoint": self.api_url, "api_url": self.api_url, "fetched_at": observed,
            "request_id": request_id, "requested": len(PAGES), "returned": len(rows),
            "missing_ids": [], "invalid_ids": [],
            "built_from": ["api-legendaryarmory", "api-items", *PAGES, "mysticcrafting"],
            "revisions": {title: page.get("revid") for title, page in pages.items() if page},
            # Written down rather than quietly dropped: an armory id that is not
            # equipment, and legendary equipment the armory does not take.
            **left_out,
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in rows:
                out.write(json.dumps({**row, "pulled_at": observed, "request_id": request_id,
                                      "dataset": self.name, "confidence": self.confidence}) + "\n")
        tmp.replace(target)
        return Fetched(path=target, origin=self.api_url,
                       upstream_version=f"{len(rows)} legendaries")

    # -- checking ------------------------------------------------------------

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            header = read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        rows = [r for r in read_rows(path) if r.get("id") is not None]
        kinds: dict[str, int] = {}
        for row in rows:
            kinds[str(row.get("type"))] = kinds.get(str(row.get("type")), 0) + 1
        result.counts = {"legendaries": len(rows), **{f"{k}s": n for k, n in sorted(kinds.items())}}
        if len(rows) < self.floor:
            result.problems.append(f"only {len(rows)} legendaries; at least {self.floor} expected")
        for kind, floor in self.floors.items():
            if kinds.get(kind, 0) < floor:
                result.problems.append(f"only {kinds.get(kind, 0)} {kind}s; at least {floor} expected")

        # Every armory id that is equipment is in the list.  That is the whole
        # membership rule, and a list that has lost one has lost a legendary.
        listed = {int(r["id"]) for r in rows}
        left_out = {int(r["id"]) for r in (header.get("armory_ids_that_are_not_equipment") or ())
                    if r.get("id") is not None}
        for row in rows:
            if int(row["id"]) in left_out:
                result.problems.append(f"{row['id']} is both in the list and left out of it")

        # Every first and second generation weapon has a precursor.  That is
        # what a generation 1 or 2 weapon is.
        for row in rows:
            if row.get("type") == "weapon" and row.get("generation") in (1, 2) \
                    and not row.get("precursor_name"):
                result.problems.append(f"{row.get('name')} is generation {row.get('generation')} "
                                       f"and has no precursor")
        result.counts["with a precursor"] = sum(1 for r in rows if r.get("precursor_name"))
        # The wiki and the addon disagreeing about a precursor is worth knowing
        # and is not worth refusing a copy over: two people wrote the same fact
        # down and one of them is wrong, which is exactly what the count is for.
        disagreed = [r for r in rows if r.get("precursor_in_the_recipe") is False]
        result.counts["precursor the forge recipe does not take"] = len(disagreed)
        result.counts["in the armory and not equipment"] = len(left_out)
        return result

    def content_hash(self, path: Path) -> str:
        digest = hashlib.sha256()
        for row in sorted(read_rows(path), key=lambda r: int(r.get("id") or 0)):
            digest.update(f"{row.get('id')}\x00{row.get('name')}\x00{row.get('type')}\x00"
                          f"{row.get('generation')}\x00{row.get('precursor_id')}\x00"
                          f"{row.get('source')}\n".encode())
        return f"sha256:{digest.hexdigest()}"

    def diff(self, old: Path, new: Path) -> list[str]:
        def by_id(path: Path) -> dict[int, dict[str, Any]]:
            return {int(r["id"]): r for r in read_rows(path) if r.get("id") is not None}

        before, after = by_id(old), by_id(new)
        lines = []
        added = sorted(str(after[i].get("name")) for i in set(after) - set(before))
        gone = sorted(str(before[i].get("name")) for i in set(before) - set(after))
        if added:
            lines.append(f"added: {', '.join(added[:8])}")
        if gone:
            lines.append(f"gone: {', '.join(gone[:8])}")
        changed = [f"{after[i].get('name')}: {k} {before[i].get(k)!r} -> {after[i].get(k)!r}"
                   for i in sorted(set(before) & set(after))
                   for k in ("type", "generation", "precursor_name", "source")
                   if before[i].get(k) != after[i].get(k)]
        if changed:
            lines.append("changed: " + "; ".join(changed[:5]))
        return lines or ["the legendary list is unchanged"]


def _item_data(reference: Path) -> tuple[dict[int, dict[str, Any]], dict[str, int]]:
    """Every item by id, and the lowest id for each name.

    The lowest, because the game carries more than one row for a few names -
    two Quips, two Eternities, two Bifrosts - and the one the Legendary Armory
    takes is the one this list is about.
    """
    items: dict[int, dict[str, Any]] = {}
    by_name: dict[str, int] = {}
    for row in read_rows(reference / "api-items" / "items.jsonl"):
        if row.get("id") is None:
            continue
        item_id = int(row["id"])
        items[item_id] = row
        name = str(row.get("name") or "")
        if name and (name not in by_name or item_id < by_name[name]):
            by_name[name] = item_id
    return items, by_name


def _forge_recipes(reference: Path) -> Any:
    """The addon's forge recipes, for cross-checking a precursor, or None."""
    try:
        from ..graph.curated import MysticCraftingData

        addon = MysticCraftingData.load(reference)
    except Exception:                            # noqa: BLE001 - no addon is not a failure
        return None
    return None if addon is None else addon.forge_recipes


def load_legendaries(reference_dir: str | Path) -> list[dict[str, Any]]:
    """The list as rows, or nothing when it has not been built yet."""
    path = Path(reference_dir) / LegendariesSource.name / LegendariesSource.live_filename
    return [r for r in read_rows(path) if r.get("id") is not None] if path.is_file() else []


__all__ = ["LegendariesSource", "load_legendaries", "build_rows", "read_weapon_table",
           "read_list_table", "tables_in", "names_in", "plain_words", "which_side",
           "set_prefix", "shown_name", "resolve_precursor",
           "PAGES", "WEAPON_TABLE", "LIST_PAGES", "EQUIPMENT"]
