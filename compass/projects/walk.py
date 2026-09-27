"""Walking a goal down to steps, and finding where the data runs out.

The question this answers is not "what does it cost" - that is the cost engine's
job, and far too slow to ask of every legendary and every collection at once.  It
is the cheaper and more important one: **is there any data at all** behind each
requirement?  A requirement with nothing behind it is a dead end, and the ranked
list of them is what gets curated before a plan is ever shown.

So obtainability here is an index lookup, not a walk: does anything the reference
data holds produce this item by any road?  If nothing does, the trail stops and
the reason is recorded in the owner's words.
"""

from __future__ import annotations

from ..everywhere import HERO_POINTS_UNCHECKABLE, NO_GUILD_UPGRADES  # the words live in the one lookup (block 14, 4d)

from pathlib import Path
from typing import Any, Iterable, Mapping

from ..graph.valuation import Graph
from .requirements import Goal, RequirementData, Step, Walk

#: Requirement text that names a thing the game tracks but the API will not tell
#: us about.  Kept apart from "we have no data" because the remedy is different:
#: these need the owner's eyes in game, not another dataset.
IN_GAME_ONLY = ("hero point", "hero challenge", "map completion", "participate", "defeat", "complete the")

#: Properties whose value is a number or a name describing a *condition*, not a
#: thing to be obtained.  Reading them as requirements produced dead ends called
#: "0" and "400" - a crafting rating and an objective count read as if they were
#: items to find.  Each is checked against what the account already tells us.
CONDITION_PROPERTIES: dict[str, str] = {
    "Requires rating": "crafting_rating",
    "Requires minimum rating": "crafting_rating",
    "Requires discipline": "discipline",
    "Has training hero point cost": "hero_points",
    "Has achievement objectives": "count",
    "Has story step number": "count",
    "Has achievement collection": "collection_name",
    "Requires guild level": "guild",
    "Requires guild upgrade": "guild",
    "Has mastery requirement": "mastery",
    "Has tool requirement": "tool",
}

#: Properties that say how a thing is *obtained*.  A page with any of these has a
#: road, even when no dataset Compass loads models that road yet: the wiki has
#: said where it comes from, and the plan can name it.
ACQUISITION_PROPERTIES = ("Has vendor", "Contained in", "Dropped by", "Gathered from", "Salvages into",
                          "Rewarded by", "Contains item in reward track", "Has recipe source")


class Index:
    """The cross-references a walk needs, built once.

    Skins and miniatures are only dead ends if nothing says which item gives
    them.  The items themselves say: an item carries the skin it unlocks, and a
    miniature record carries the item that gives it.
    """

    def __init__(self, graph: Graph, minis: Iterable[Mapping[str, Any]] = (),
                 requirements: "RequirementData | None" = None,
                 wardrobe: Mapping[int, str] | None = None,
                 gw2app: Mapping[int, str] | None = None,
                 earned: Any = None,
                 wiki_ids: Mapping[str, int] | None = None) -> None:
        self.skin_sources: dict[int, str] = dict(wardrobe or {})
        #: item id -> what gw2.app says about where it comes from.
        self.gw2app_sources: dict[int, str] = dict(gw2app or {})
        #: The curated "earned by playing" table.
        self.earned = earned
        #: wiki page title -> API item id, from the wiki's own Has game id.
        self.wiki_ids: dict[str, int] = dict(wiki_ids or {})
        #: The same map the other way round, built once: asking "which page is
        #: item 105601" by scanning every page would cost a full pass each time.
        #: Every page that carries a game id.  The wiki's ids are not unique across
        #: id spaces - 76784 is both the item "Feed Passion to Your Raven Chick" and
        #: the skill "Emergency Jade Shield (backfired)" - so a part is named from the
        #: page that says it is part of its collection (block 14, section 4b-i).
        self.pages_for_id: dict[int, list[str]] = {}
        for page, found in self.wiki_ids.items():
            self.pages_for_id.setdefault(int(found), []).append(page)
        self.skin_to_items: dict[int, list[int]] = {}
        for item in graph.reference.items.values():
            skin = getattr(item, "default_skin", None)
            if skin:
                self.skin_to_items.setdefault(int(skin), []).append(item.id)
        self.mini_to_item: dict[int, int] = {}
        for row in minis:
            if row.get("id") is not None and row.get("item_id") is not None:
                self.mini_to_item[int(row["id"])] = int(row["item_id"])
        self.requirements = requirements

    def page_for(self, item_id: int, collection: str = "") -> str:
        """The wiki page of an item the API does not know, or "".

        One page with that id is that page.  Several - the ids of items, skills
        and effects overlap - and it is the one that says it is part of this
        collection; where none does, no name is guessed.
        """
        pages = self.pages_for_id.get(int(item_id), [])
        if len(pages) == 1:
            return pages[0]
        if not pages or not collection or self.requirements is None:
            return ""
        for page in sorted(pages):
            for fact in self.requirements.for_page(page):
                if fact.property == "Is part of collection" and str(fact.value or "") == collection:
                    return page
        return ""

    def source_of_skin(self, skin_id: int) -> str | None:
        """Where the wardrobe data says a skin comes from, if it says."""
        return self.skin_sources.get(int(skin_id))

    def item_for_skin(self, skin_id: int) -> int | None:
        found = self.skin_to_items.get(int(skin_id))
        return found[0] if found else None

    def item_for_mini(self, mini_id: int) -> int | None:
        return self.mini_to_item.get(int(mini_id))

    def has_acquisition(self, page: str) -> str | None:
        """What the wiki says about where a thing comes from, if anything.

        Acquisition facts are filed under the item they produce, so this is a
        lookup by the item's own name.
        """
        if self.requirements is None:
            return None
        for fact in self.requirements.for_page(page, group="acquisition"):
            if fact.value:
                where = ""
                for field in ("Has vendor", "Dropped by", "Contained in", "Gathered from", "Rewarded by"):
                    said = (fact.extra or {}).get(field)
                    if said:
                        where = f"{field.lower().removeprefix('has ').removeprefix('is ')} {said[0]}"
                        break
                return f"{fact.property.lower()}: {where or fact.value}"
        return None

    def gone_from_the_game(self, page: str) -> str:
        """Why this thing itself is no longer in the game, or "" when it is."""
        if self.requirements is None:
            return ""
        return self.requirements.gone(page)

    def closed_road(self, page: str) -> str | None:
        """A road the wiki marks historical, for when it is the only one left.

        Naming it beats silence - "the Battle Master sold this, and has not since
        2016" tells him something - but it is never a way to get the thing, so
        whatever asks this must keep the step blocked.
        """
        if self.requirements is None:
            return None
        for fact in self.requirements.historical_for(page, group="acquisition"):
            if not fact.value:
                continue
            where = ""
            for field in ("Has vendor", "Dropped by", "Contained in", "Gathered from", "Rewarded by"):
                said = (fact.extra or {}).get(field)
                if said:
                    where = f"{field.lower().removeprefix('has ').removeprefix('is ')} {said[0]}"
                    break
            what = f"{fact.property.lower()}: {where or fact.value}"
            return f"{what} - {fact.closed_because}"
        return None

    def item_id_for_page(self, page: str) -> int | None:
        """The API id the wiki records for a page, which is how a collection part
        that names an item the item endpoint refuses is still identified."""
        return self.wiki_ids.get(page)

    def gw2app_says(self, item_id: int) -> str | None:
        return self.gw2app_sources.get(int(item_id))

    def collection_hint(self, page: str) -> str | None:
        """The in-game instruction the wiki records for a collection part."""
        if self.requirements is None:
            return None
        for fact in self.requirements.for_page(page, group="collection"):
            if fact.property == "Has collection hint" and fact.value:
                return str(fact.value)
        return None

    def earned_by_playing(self, name: str, item_id: int | None = None) -> Any:
        if self.earned is None:
            return None
        found = self.earned.by_item(name)
        if found is None and item_id is not None:
            found = self.earned.by_item_id(item_id)
        return found


def load_wardrobe_sources(reference_dir: Any) -> dict[int, str]:
    """Skin id -> where the wardrobe data says it comes from.

    The wardrobe analyser's own words ("story", "gwu", a vendor's name); enough
    for a plan to say where a skin is unlocked when no item carries it.
    """
    import json
    path = Path(str(reference_dir)) / "wardrobe" / "wardrobe-unlock-analyser-content.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    found: dict[int, str] = {}

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            skin = node.get("id")
            if skin is not None and str(skin).isdigit() and (node.get("sources") or node.get("vendors")):
                where = ", ".join(str(x) for x in (node.get("sources") or ()))
                vendors = ", ".join(str(v.get("name", v)) if isinstance(v, Mapping) else str(v)
                                    for v in (node.get("vendors") or ()))
                text = "; ".join(part for part in (where, vendors) if part)
                if text:
                    found[int(skin)] = text
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(raw.get("items"))
    return found


#: The same answer as every gw2.app item page, in one file beside them: kept by the
#: puller, published with the pages, and read by a window on another PC, for which
#: opening some 74,000 pages one at a time over the NAS took ten minutes.
GW2APP_SOURCES_FILENAME = "sources.json"


def gw2app_sources_of(body: Any) -> str:
    """"a vendor Miyani, a container ..." for one item page, or "" when it says nothing."""
    # The puller writes {"item_id": .., "data": {"acquisitionMethods": [...]}}.
    # Each method is a single-key object naming its kind: mysticforgerecipe,
    # vendoritem, containeritem, wvlisting, achievement.
    data = body.get("data") if isinstance(body, Mapping) else None
    methods = data.get("acquisitionMethods") if isinstance(data, Mapping) else None
    if not methods or not isinstance(methods, list):
        return ""
    kinds: list[str] = []
    for method in methods[:4]:
        if not isinstance(method, Mapping):
            continue
        for kind, detail in method.items():
            label = ""
            if isinstance(detail, Mapping):
                label = str(detail.get("vendor_name") or detail.get("name")
                            or detail.get("container_name") or "").strip()
            readable = {"mysticforgerecipe": "a Mystic Forge recipe", "vendoritem": "a vendor",
                        "containeritem": "a container", "wvlisting": "the Wizard's Vault",
                        "achievement": "an achievement"}.get(kind, kind)
            kinds.append(f"{readable} {label}".strip())
    return ", ".join(dict.fromkeys(k for k in kinds if k))


def gw2app_summary_there(reference_dir: Any) -> bool:
    """Whether the pages' one-file summary is on disk beside them."""
    return (Path(str(reference_dir)) / "gw2app" / GW2APP_SOURCES_FILENAME).is_file()


def read_gw2app_summary(reference_dir: Any) -> dict[int, str] | None:
    """The summary's items with their words; None where there is none (or it will not
    read).  The one reader: the window's warm-up, the plan commands and ``compass
    check``'s count of the pages that say where their item comes from (block 28, 2)."""
    import json as _json

    try:
        said = _json.loads((Path(str(reference_dir)) / "gw2app" / GW2APP_SOURCES_FILENAME).read_text(encoding="utf-8"))
        return {int(k): str(v) for k, v in (said.get("sources") or {}).items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return None                               # no summary yet: the pages themselves


def write_gw2app_summary(reference_dir: Any, found: Mapping[int, str]) -> Path:
    """The pages' one-file summary, written whole in one step - by the puller as it keeps
    it, and once by a window that had to read the pages themselves (block 27, section 2)."""
    import datetime as _dt

    from gw2api.storage import write_json_atomically

    path = Path(str(reference_dir)) / "gw2app" / GW2APP_SOURCES_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomically(path, {
        "what": "What each gw2.app item page says about where the item comes from, "
                "one line per item, kept by the puller beside the pages.",
        "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
        "sources": {str(k): v for k, v in sorted(found.items())}})
    return path


def load_gw2app_sources(reference_dir: Any, *, from_pages: bool = False, keep: bool = False) -> dict[int, str]:
    """item id -> what gw2.app says about where it comes from.

    Already on disk from the puller: one file per item, each with
    ``acquisitionMethods``, and beside them its one-file summary of them, which the
    puller keeps as it writes the pages (SourcesSummary: saved within five minutes of any
    page whose words changed - a page written again with the same words leaves it as it
    was).  The summary is read wherever there is one, on every PC: the window on
    DEDICATED-PC opened all 74,180 pages at every start instead, 588 to 747 s of its
    warm-up when they were freshly written, windows started apart finishing in the same
    second behind the first one's opens (block 27, section 2).  ``from_pages``: the pages
    themselves, whatever the summary says - what the puller builds its summary from.
    ``keep``: with no summary, the pages are read and the summary written, once, so the
    next start reads one file.
    """
    import gzip
    import json as _json

    if not from_pages:
        said = read_gw2app_summary(reference_dir)
        if said is not None:
            return said
    folder = Path(str(reference_dir)) / "gw2app" / "items"
    if not folder.is_dir():
        return {}
    before = folder.stat().st_mtime_ns
    found: dict[int, str] = {}
    for path in folder.iterdir():
        name = path.name.split(".")[0]
        if not name.isdigit():
            continue
        try:
            opener = gzip.open if path.suffix == ".gz" else open
            with opener(path, "rt", encoding="utf-8") as handle:      # type: ignore[operator]
                body = _json.load(handle)
        except (OSError, EOFError, ValueError):
            continue
        words = gw2app_sources_of(body)
        if words:
            found[int(name)] = words
    # Written only when no page moved while they were read: a summary that never saw a
    # page would stand in for it.
    if keep and folder.stat().st_mtime_ns == before:
        try:
            write_gw2app_summary(reference_dir, found)
        except OSError:
            pass                                  # read-only here: the next start reads the pages again
    return found


def load_wiki_item_ids(data: "RequirementData | None") -> dict[str, int]:
    """wiki page title -> API item id, from the wiki's own Has game id."""
    if data is None:
        return {}
    found: dict[str, int] = {}
    for page, facts in data.by_page.items():
        for fact in facts:
            if fact.property == "Has game id" and fact.value and str(fact.value).isdigit():
                found[page] = int(fact.value)
                break
    return found


def load_minis(reference_dir: Any) -> list[dict[str, Any]]:
    """The miniature list, which says which item gives each miniature."""
    from ..sources.arenanet import read_rows
    path = Path(str(reference_dir)) / "api-minis" / "minis.jsonl"
    return [r for r in read_rows(path) if r.get("id") is not None] if path.is_file() else []


def obtainable(graph: Graph, item_id: int, index: "Index | None" = None) -> tuple[bool, str]:
    """Is there any road at all to this item in the data Compass holds?

    Every road the cost engine knows how to walk, asked as an index lookup:
    bought, crafted, forged, bought from a vendor, opened out of something,
    salvaged out of something.  None of them is priced here - the question is
    only whether the road exists.
    """
    item = graph.reference.items.get(int(item_id))
    if item is None:
        return False, "no item with that id in the reference data"
    # Before any road is looked for: is the thing still in the game?  A
    # discontinued item has no road, whatever roads are still written down
    # against it, and nothing that needs it can be planned.
    if index is not None:
        why = index.gone_from_the_game(item.name)
        if why:
            return False, f"no longer in the game: {why}"
    if graph.market.prices.get(item.id) is not None:
        return True, "on the trading post"
    if graph.reference.recipes_by_output.get(item.id):
        return True, "has a recipe"
    curated = graph.curated
    if curated is not None:
        if curated.forge_recipes(item.id):
            return True, "a Mystic Forge recipe makes it"
        if curated.vendor_offers(item.id):
            return True, "a vendor sells it"
    if graph.drops is not None and graph.drops.containers_for(item.id):
        return True, "comes out of a container"
    if graph.salvage is not None and graph.salvage.sources_for(item.id):
        return True, "comes out of salvaging something"
    if index is not None:
        # Every remaining source, before anything is called a dead end.
        said = index.has_acquisition(item.name)
        if said:
            return True, f"the wiki says where it comes from ({said})"
        said = index.gw2app_says(item.id)
        if said:
            return True, f"gw2.app says where it comes from ({said})"
        earned = index.earned_by_playing(item.name, item.id)
        if earned is not None:
            return True, f"earned by playing: {earned.describe()}"
    closed = index.closed_road(item.name) if index is not None else None
    ok, reason = graph.tradable(item)
    if not ok:
        if closed:
            return False, f"the only road on record is closed: {closed}"
        return False, f"nothing says where it comes from, and it cannot be bought: {reason}"
    if closed:
        return False, f"the only road on record is closed: {closed}; it can still be bought"
    return False, "nothing says where it comes from: no recipe, no vendor, no container, no salvage, not listed"


#: How deep a requirement tree is followed.  Deep enough for a legendary's gifts
#: and their ingredients; shallow enough that a walk of every goal finishes.
MAX_DEPTH = 6


def _is_gone(graph: Graph, index: "Index | None", item_id: int) -> bool:
    """Whether the wiki says this thing is out of the game."""
    if index is None:
        return False
    item = graph.reference.items.get(int(item_id))
    return bool(item and index.gone_from_the_game(item.name))


def inputs_of(graph: Graph, item_id: int, index: "Index | None" = None) -> set[int]:
    """What an item is made of, by every road the data knows - index lookups only.

    Not a costing: the question is which other items stand behind this one, so
    that a gap deep in a shared subtree is counted against every goal that needs
    it rather than only against the one that names it.

    A road with an out-of-game input is not a road, and is left out while any
    other stands - the same rule the plan follows when it picks a route.  Without
    it the Mordrem Researcher's containers put a discontinued Mordrem Bloom
    behind two hundred and thirty-two makeable legendaries.  Where *every* road
    is shut they are all kept, so that whatever reads this can say so.
    """
    roads: list[set[int]] = []
    for recipe in graph.reference.recipes_by_output.get(int(item_id), ()):
        roads.append({int(i.id) for i in recipe.ingredients if i.kind == "Item"})
    curated = graph.curated
    if curated is not None:
        for forge in curated.forge_recipes(int(item_id)):
            roads.append({int(i.item_id) for i in forge.ingredients
                          if getattr(i, "item_id", None)})
        for offer in curated.vendor_offers(int(item_id)):
            roads.append({int(c.id) for c in offer.costs
                          if getattr(c, "kind", "") == "item" and getattr(c, "id", None)})
    roads = [road for road in roads if road]
    open_roads = [road for road in roads
                  if not any(_is_gone(graph, index, i) for i in road)]
    found: set[int] = set()
    for road in (open_roads or roads):
        found |= road
    found.discard(int(item_id))
    return found


def tree_of(graph: Graph, item_id: int, index: "Index | None" = None,
            memo: dict[int, set[int]] | None = None) -> set[int]:
    """Every item that stands behind this one, however deep."""
    memo = memo if memo is not None else {}
    seen: set[int] = set()
    stack = [(int(item_id), 0)]
    while stack:
        current, depth = stack.pop()
        if current in seen or depth > MAX_DEPTH:
            continue
        seen.add(current)
        for nxt in inputs_of(graph, current, index):
            if nxt not in seen:
                stack.append((nxt, depth + 1))
    seen.discard(int(item_id))
    return seen


def _item_step(graph: Graph, item_id: int, index: "Index | None", source: str) -> Step:
    """One item in a tree, resolved or not."""
    item = graph.reference.items.get(int(item_id))
    name = item.name if item else f"item {item_id}"
    ok, why = obtainable(graph, int(item_id), index)
    return Step(what=name, kind="item", resolved=ok, why="" if ok else why, item_id=int(item_id), source=source)


def _bit_step(graph: Graph, bit: Mapping[str, Any], source: str, index: "Index | None" = None,
              fallback_text: str = "", collection: str = "") -> Step:
    """One part of a collection, as far as the data takes it.

    A part that has no road on record is not a dead end when the game itself says
    what to do about it: a collection part carries its own instruction ("Created
    in the Mystic Forge.", "Completely unlock the elite specialization."), and
    that instruction is the step.  Only a part with neither a road nor an
    instruction is a gap in what Compass knows.
    """
    kind = str(bit.get("type") or "").lower()
    # A part with no instruction of its own falls back to what the achievement
    # itself says to do.  The renown-heart collections are this: their parts are
    # unnamed tier items, and the achievement's own requirement - "gain favour
    # with the norn hunters" - is the step.
    text = str(bit.get("text") or "").strip() or fallback_text.strip()
    bit_id = bit.get("id")

    def told_in_game(what: str, note: str = "", item_id: int | None = None) -> Step:
        return Step(what=what, kind="in_game", resolved=True, why="", note=note,
                    item_id=item_id, source=f"{source}: the collection says how")

    if kind == "item" and bit_id is not None:
        item = graph.reference.items.get(int(bit_id))
        name = item.name if item else f"item {bit_id}"
        if item is None and index is not None:
            # The item endpoint refuses some ids the collections use; the wiki
            # knows them by name, so ask it who this is - the page that is part
            # of this collection, where several pages carry the id.
            name = index.page_for(int(bit_id), collection) or name
        ok, why = obtainable(graph, int(bit_id), index)
        if not ok and not text and index is not None:
            hint = index.collection_hint(name)
            if hint:
                text = hint
        if not ok and text:
            # The name is the step; the collection's instruction is what to do
            # about it, and belongs beside the line rather than inside its name.
            return told_in_game(name, text, int(bit_id))
        return Step(what=name, kind="item", resolved=ok, why="" if ok else why,
                    item_id=int(bit_id), source=source)
    if kind == "skin" and bit_id is not None:
        item_id = index.item_for_skin(int(bit_id)) if index else None
        if item_id is not None:
            item = graph.reference.items.get(item_id)
            ok, why = obtainable(graph, item_id, index)
            if ok or not text:
                return Step(what=item.name if item else f"item {item_id}", kind="item", resolved=ok,
                            why="" if ok else why, item_id=item_id, source=f"{source} (the skin's item)")
        if text:
            return told_in_game(text)
        said = index.source_of_skin(int(bit_id)) if index else None
        if said:
            return Step(what=f"the skin from {said}", kind="in_game", resolved=True,
                        source=f"{source}: the wardrobe data says where")
        return Step(what=f"skin {bit_id}", kind="skin", resolved=False,
                    why="nothing says how this skin is unlocked: no item, no instruction, no wardrobe entry",
                    source=source)
    if kind == "minipet" and bit_id is not None:
        item_id = index.item_for_mini(int(bit_id)) if index else None
        if item_id is not None:
            item = graph.reference.items.get(item_id)
            ok, why = obtainable(graph, item_id, index)
            return Step(what=item.name if item else f"item {item_id}", kind="item", resolved=ok,
                        why="" if ok else why, item_id=item_id, source=f"{source} (the miniature's item)")
        if text:
            return told_in_game(text)
        return Step(what=f"miniature {bit_id}", kind="minipet", resolved=False,
                    why="no item on record gives this miniature, and the collection says nothing about it",
                    source=source)
    return Step(what=text or "an unnamed part", kind="text", resolved=False,
                why="the collection names this part in prose only", source=source)


def walk_goal(goal: Goal, *, graph: Graph, data: RequirementData,
              achievements: Mapping[int, Mapping[str, Any]], index: "Index | None" = None) -> Walk:
    """One goal, followed until every requirement is doable or is a dead end."""
    walk = Walk(goal=goal)

    if goal.kind == "item" and goal.item_id is not None:
        ok, why = obtainable(graph, goal.item_id, index)
        walk.steps.append(Step(what=goal.name, kind="item", resolved=ok, why="" if ok else why,
                               item_id=goal.item_id, source="the goal itself"))
        # Everything that stands behind it, however deep: a gap in a shared
        # subtree belongs to every goal that needs it, not only to the one that
        # happens to name it.
        for needed in sorted(tree_of(graph, goal.item_id, index)):
            walk.steps.append(_item_step(graph, needed, index, f"{goal.name} is made of it"))
        for fact in data.for_page(goal.name):
            if fact.group in ("requires", "prerequisite"):
                walk.steps.append(_fact_step(fact, graph, achievements, index))

    elif goal.achievement_id is not None:
        record = achievements.get(goal.achievement_id)
        if record is None:
            walk.steps.append(Step(what=goal.name, kind="achievement", resolved=False,
                                   why="the achievement is not in the reference data",
                                   achievement_id=goal.achievement_id, source="the goal itself"))
            return walk
        bits = record.get("bits") or ()
        if not bits:
            walk.steps.append(Step(what=goal.name, kind="achievement", resolved=False,
                                   why="the collection lists no parts, so nothing can be planned from it",
                                   achievement_id=goal.achievement_id, source="the goal itself"))
        for bit in bits:
            if isinstance(bit, Mapping):
                # The achievement's requirement is what it asks of him and can
                # stand in for a part that has no instruction of its own.  Its
                # *description* is flavour, identical for every part, and saying
                # it once per part says nothing six times.
                walk.steps.append(_bit_step(graph, bit, f"a part of {goal.name}", index,
                                            fallback_text=str(record.get("requirement") or ""),
                                            collection=str(record.get("name") or goal.name)))
        for prereq in record.get("prerequisites") or ():
            other = achievements.get(int(prereq))
            walk.steps.append(Step(
                what=str((other or {}).get("name") or f"achievement {prereq}"), kind="achievement",
                resolved=other is not None,
                why="" if other is not None else "the achievement it needs first is not in the reference data",
                achievement_id=int(prereq), source=f"{goal.name} needs it first"))
        for fact in data.for_page(goal.name):
            if fact.group in ("requires", "prerequisite"):
                walk.steps.append(_fact_step(fact, graph, achievements, index))
    return walk


def _fact_step(fact: Any, graph: Graph, achievements: Mapping[int, Mapping[str, Any]],
               index: "Index | None" = None) -> Step:
    """One wiki requirement fact, resolved against what Compass holds."""
    value = (fact.value or "").strip()
    source = f"{fact.property} on {fact.page}"
    if not value:
        return Step(what=f"{fact.property} (no value)", kind="text", resolved=False,
                    why="the wiki records the property with no value behind it", source=source)
    plain = value.strip("[]").strip()

    # A condition, not a thing to find.  "Requires rating::400" is a crafting
    # level the account either has or can train, and reading it as an item to
    # obtain is what produced dead ends called "400".
    condition = CONDITION_PROPERTIES.get(fact.property)
    if condition is not None:
        return _condition_step(condition, plain, graph, source)

    by_name = graph.reference._by_name.get(plain.lower()) if hasattr(graph.reference, "_by_name") else None
    if by_name:
        item_id = by_name[0]
        ok, why = obtainable(graph, item_id, index)
        return Step(what=plain, kind="item", resolved=ok, why="" if ok else why,
                    item_id=item_id, source=source)
    for achievement_id, record in achievements.items():
        if str(record.get("name") or "").lower() == plain.lower():
            return Step(what=plain, kind="achievement", resolved=True, achievement_id=achievement_id, source=source)
    lowered = plain.lower()
    if any(marker in lowered for marker in IN_GAME_ONLY):
        return Step(what=plain, kind="in_game", resolved=False,
                    why="only the game can confirm this; the API does not expose it", source=source)
    return Step(what=plain, kind="text", resolved=False,
                why="the wiki states this in prose; nothing structured stands behind it", source=source)


def _condition_step(condition: str, value: str, graph: Graph, source: str) -> Step:
    """A requirement that is a state rather than a thing: a crafting level, a
    discipline, a mastery.  Each is answered from what the account already says."""
    if condition == "crafting_rating":
        rating = int(value) if value.isdigit() else None
        who = None
        if rating is not None and graph.account is not None:
            who = [c.name for c in graph.account.characters if max(c.crafting.values() or [0]) >= rating]
        return Step(what=f"crafting at rating {value}", kind="crafting", resolved=bool(who),
                    why="" if who else f"no character on record is at rating {value}", source=source)
    if condition == "discipline":
        who = [c.name for c in (graph.account.characters if graph.account else []) if value in c.crafting]
        return Step(what=f"the {value} discipline", kind="crafting", resolved=bool(who),
                    why="" if who else f"no character on record has {value}", source=source)
    if condition == "mastery":
        return Step(what=f"the {value} mastery", kind="mastery", resolved=True, source=source)
    if condition == "count":
        return Step(what=f"{value} of them", kind="count", resolved=True, source=source)
    if condition == "collection_name":
        return Step(what=value, kind="collection", resolved=True, source=source)
    if condition == "hero_points":
        return Step(what=f"{value} hero points", kind="hero_point", resolved=False,
                    why=HERO_POINTS_UNCHECKABLE, source=source)
    if condition == "guild":
        return Step(what=value, kind="guild", resolved=False,
                    why=NO_GUILD_UPGRADES, source=source)
    return Step(what=value, kind="text", resolved=False,
                why="a condition Compass cannot check yet", source=source)


#: Reasons ``obtainable`` gives for a thing he has to go and do something for,
#: rather than buy or craft.  These are the pages where the wiki's own words say
#: what the structured facts cannot: which map, which activity, what the gate is.
EARNED_REASONS: tuple[str, ...] = ("comes out of a container", "comes out of salvaging something")


def walk_all(goals: Iterable[Goal], *, graph: Graph, data: RequirementData,
             achievements: Mapping[int, Mapping[str, Any]], index: "Index | None" = None,
             progress: Any = None) -> list[Walk]:
    """Every goal walked once, on this PC."""
    walks = []
    goals = list(goals)
    for number, goal in enumerate(goals, start=1):
        walks.append(walk_goal(goal, graph=graph, data=data, achievements=achievements, index=index))
        if progress is not None and number % 200 == 0:
            progress(f"{number:,} of {len(goals):,} goals walked")
    return walks


__all__ = ["obtainable", "walk_goal", "walk_all", "Index", "load_minis", "load_wardrobe_sources",
           "inputs_of", "tree_of", "MAX_DEPTH",
           "load_gw2app_sources", "read_gw2app_summary", "load_wiki_item_ids",
           "IN_GAME_ONLY", "CONDITION_PROPERTIES", "ACQUISITION_PROPERTIES"]
