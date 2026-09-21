"""What the gw2.app cache contributes to the graph - read lazily, one page at a
time, so the graph uses whatever the puller has brought so far and treats the
rest as "not pulled yet".

* **Vendors** (``vendoritem``): every offer that sells an item and every offer
  paid with it, with the vendor's own waypoint when gw2.app has one.  Used to
  fill vendor places the reference store has "not on record" and, when both
  sources have a waypoint and they differ, gw2.app's is preferred (it is per
  vendor, not nearest-by-coordinates) and the difference is logged.
* **Containers** (``containeritem``, ``chance_kind = Guaranteed`` with a fixed
  count): deterministic open edges.  Probabilistic contents stay with the
  wiki research.  The Black Lion Chest's page names the current Guaranteed
  Rotating Item; the puller refreshes that page daily.
* **Mystic Forge** (``mysticforgerecipe``): a fractional ``output_item_count``
  is the expected yield - a cross-check against the forge distributions;
  disagreements are logged, never overwrite.
* **Wizard's Vault** (``wizards-vault-*`` feeds): listings priced in astral
  acclaim, routes for that currency.
* **Timers**: cross-checked against the Estreya schedule by name; differences
  logged.

Every difference log is a JSON-lines file under ``state/gw2app/``.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from .curated import ForgeIngredient, ForgeRecipe, VendorCost, VendorOffer, vendor_display_name

BLACK_LION_CHEST = 20316
BLACK_LION_STATUETTE = 86694


@dataclass(frozen=True)
class Waypoint:
    name: str
    chat_link: str
    map_id: int | None
    x: float | None = None
    y: float | None = None

    def describe(self) -> str:
        return f"{self.name} {self.chat_link}".strip()


class Gw2AppData:
    def __init__(self, reference_dir: str | Path, state_dir: str | Path | None = None, *,
                 bundled: bool = False) -> None:
        self.root = Path(reference_dir) / "gw2app"
        self.state_dir = Path(state_dir) / "gw2app" if state_dir else None
        self._pages: dict[int, dict[str, Any] | None] = {}
        #: On a PC that only views: the pages out of the puller's bundles, one read
        #: per bundle over the NAS instead of one per page (compass.gw2app_packs).
        self._packs: Any = None
        if bundled:
            from ..gw2app_packs import PackReader

            reader = PackReader(self.root)
            self._packs = reader if reader.available() else None
        self._feeds: dict[str, Any] = {}
        self._logged: set[str] = set()

    @property
    def loaded(self) -> bool:
        return (self.root / "items").is_dir() or (self.root / "feeds").is_dir()

    # -------------------------------------------------------------- reads --

    def page(self, item_id: int) -> dict[str, Any] | None:
        """The item page's data (acquisitionMethods, usedIn, item), or None when not pulled yet."""
        item_id = int(item_id)
        if item_id not in self._pages and self._packs is not None:
            self._pages[item_id] = self._packs.page(item_id)
        if item_id not in self._pages:
            path = self.root / "items" / f"{item_id}.json"
            document = None
            if path.is_file():
                try:
                    document = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    document = None
            self._pages[item_id] = document
        return self._pages[item_id]

    def page_age(self, item_id: int, now: _dt.datetime | None = None) -> float | None:
        document = self.page(item_id)
        if not document:
            return None
        try:
            fetched = _dt.datetime.fromisoformat(str(document.get("fetched_at")))
        except (TypeError, ValueError):
            return None
        now = now or _dt.datetime.now(tz=_dt.timezone.utc)
        return (now - fetched).total_seconds() / 60.0

    def feed(self, name: str) -> Any:
        if name not in self._feeds:
            path = self.root / "feeds" / f"{name}.json"
            data = None
            if path.is_file():
                try:
                    data = json.loads(path.read_text(encoding="utf-8")).get("data")
                except (OSError, ValueError, AttributeError):
                    data = None
            self._feeds[name] = data
        return self._feeds[name]

    @staticmethod
    def _entries(document: dict[str, Any] | None, section: str, kind: str) -> list[dict[str, Any]]:
        if not document:
            return []
        data = document.get("data") or {}
        return [entry[kind] for entry in (data.get(section) or []) if isinstance(entry, dict) and isinstance(entry.get(kind), dict)]

    # ---------------------------------------------------------- containers --

    def guaranteed_contents(self, container_item_id: int) -> list[tuple[int, int, str]]:
        """``(output item id, count, note)`` for the container's guaranteed, fixed-count contents."""
        out = []
        for entry in self._entries(self.page(container_item_id), "usedIn", "containeritem"):
            container = entry.get("container") or {}
            if int(container.get("item_id") or 0) != int(container_item_id):
                continue
            if str(entry.get("chance_kind") or "").lower() != "guaranteed":
                continue
            low, high = entry.get("output_count_min"), entry.get("output_count_max")
            if low is None or high is None or int(low) != int(high):
                continue
            output_id = entry.get("output_item_id")
            if output_id is None:
                continue
            out.append((int(output_id), int(low), str(entry.get("notes") or "")))
        return out

    def rotating_item(self) -> tuple[int, str] | None:
        """The Black Lion Chest's current Guaranteed Rotating Item and when the page was fetched."""
        document = self.page(BLACK_LION_CHEST)
        if not document:
            return None
        others = [oid for oid, count, _ in self.guaranteed_contents(BLACK_LION_CHEST) if oid != BLACK_LION_STATUETTE and count == 1]
        if len(others) != 1:
            return None
        return others[0], str(document.get("fetched_at") or "")

    # ------------------------------------------------------------- vendors --

    def _offer(self, entry: Mapping[str, Any], output_id: int) -> VendorOffer | None:
        vendor = entry.get("vendor") or {}
        costs = []
        for ingredient in entry.get("ingredients") or []:
            kind = str(ingredient.get("type") or "").lower()
            try:
                amount = int(ingredient.get("count") or 0)
                ident = int(ingredient.get("id"))
            except (TypeError, ValueError):
                return None
            if kind == "item":
                costs.append(VendorCost("item", ident, amount))
            elif kind == "currency":
                costs.append(VendorCost("currency", ident, amount))
            else:
                return None
        if not costs:
            return None
        caps = entry.get("caps") or {}
        waypoint = self._waypoint(vendor)
        locations = tuple(str(l) for l in (vendor.get("locations") or ()))
        return VendorOffer(
            id=-int(entry.get("id") or 0), vendor_id=int(vendor.get("id") or 0),
            vendor_name=vendor_display_name(str(vendor.get("name") or "a vendor")) + " (per gw2.app)",
            item_id=int(output_id), quantity=max(1, int(entry.get("output_item_count") or 1)),
            costs=tuple(sorted(costs, key=lambda c: (c.kind, c.id))),
            daily_cap=caps.get("daily"), weekly_cap=caps.get("weekly"), total_cap=caps.get("total") or caps.get("account"),
            character_cap=caps.get("character"), requirement="", locations=locations,
            x=waypoint.x if waypoint else None, y=waypoint.y if waypoint else None,
        )

    @staticmethod
    def _waypoint(vendor: Mapping[str, Any]) -> Waypoint | None:
        raw = vendor.get("waypoint")
        if isinstance(raw, dict) and raw.get("chat_link"):
            try:
                map_id = int(raw["map_id"]) if raw.get("map_id") is not None else None
            except (TypeError, ValueError):
                map_id = None
            return Waypoint(str(raw.get("name") or ""), str(raw.get("chat_link")), map_id,
                            vendor.get("x") if isinstance(vendor.get("x"), (int, float)) else None,
                            vendor.get("y") if isinstance(vendor.get("y"), (int, float)) else None)
        return None

    def vendor_offers(self, item_id: int) -> list[VendorOffer]:
        """Offers that sell ``item_id``, per gw2.app (its own vendor list)."""
        offers = []
        for entry in self._entries(self.page(item_id), "acquisitionMethods", "vendoritem"):
            offer = self._offer(entry, int(entry.get("output_item_id") or item_id))
            if offer is not None:
                offers.append(offer)
        return offers

    def offers_costing(self, item_id: int) -> list[VendorOffer]:
        """Offers paid with ``item_id`` (a statuette, a claim ticket): the redemption catalogue."""
        offers = []
        for entry in self._entries(self.page(item_id), "usedIn", "vendoritem"):
            if not any(str(i.get("type") or "").lower() == "item" and int(i.get("id") or 0) == int(item_id)
                       for i in entry.get("ingredients") or []):
                continue
            output_id = entry.get("output_item_id")
            if output_id is None:
                continue
            offer = self._offer(entry, int(output_id))
            if offer is not None:
                offers.append(offer)
        return offers

    def vendor_waypoint(self, item_id: int, vendor_name: str) -> Waypoint | None:
        """gw2.app's waypoint for the vendor selling ``item_id`` whose name matches."""
        wanted = vendor_name.strip().lower()
        for entry in self._entries(self.page(item_id), "acquisitionMethods", "vendoritem"):
            vendor = entry.get("vendor") or {}
            if vendor_display_name(str(vendor.get("name") or "")).lower() == wanted:
                waypoint = self._waypoint(vendor)
                if waypoint is not None:
                    return waypoint
        return None

    # ------------------------------------------------- hand-made recipes --

    #: What each kind of hand-made recipe is called on a row, and where it says
    #: it happens.  Block 11, section 1: 168 entries over 153 item pages, and
    #: nothing in Compass read one before - which is why a Perfect Mist Core
    #: read "no known way to obtain this" while its own page said "double-click
    #: 4 Mist Core Fragments".
    CUSTOM_KINDS = {"DoubleClick": ("combine", "double-click {inputs}"),
                    "Charge": ("combine", "charge it with {inputs}"),
                    "Interaction": ("visit", "{inputs}"),
                    "Salvage": ("salvage", "salvage {inputs}")}

    def custom_recipes(self, item_id: int) -> list[ForgeRecipe]:
        """The ways of MAKING this that only gw2.app's page knows.

        Handed back in the shape the cost model already walks, so a combine is
        priced, its ingredients become rows, and the screen says what it is -
        never a second kind of route with a second set of rules.
        """
        found: list[ForgeRecipe] = []
        for entry in self._entries(self.page(item_id), "acquisitionMethods", "customrecipe"):
            ingredients = _custom_ingredients(entry)
            if not ingredients:
                continue
            said = str(entry.get("kind") or "")
            kind, shape = self.CUSTOM_KINDS.get(said, ("combine", "{inputs}"))
            names = " + ".join(f"{i.quantity:,} {_plural(i.name, i.quantity)}" if i.name
                               else f"{i.quantity:,} of item {i.item_id}" for i in ingredients)
            found.append(ForgeRecipe(
                id=-int(entry.get("id") or 0), name=str(entry.get("custom_id") or "").replace("-", " "),
                output_item_id=int(entry.get("output_item_id") or item_id),
                output_count=max(1, int(entry.get("output_count_min") or entry.get("output_count") or 1)),
                ingredients=ingredients, random=str(entry.get("chance_kind") or "Guaranteed") != "Guaranteed",
                where_words=shape.format(inputs=names), step_kind=kind))
        return found

    # --------------------------------------------------------------- forge --

    def forge_expected(self, output_item_id: int) -> list[tuple[frozenset[tuple[int, int]], float]]:
        """``(ingredient set, expected output count)`` per Mystic Forge recipe that makes the item."""
        out = []
        for entry in self._entries(self.page(output_item_id), "acquisitionMethods", "mysticforgerecipe"):
            try:
                ingredients = frozenset((int(i["id"]), int(i.get("count") or 0)) for i in entry.get("ingredients") or []
                                        if str(i.get("type") or "").lower() == "item")
                expected = float(entry.get("output_item_count") or 0)
            except (KeyError, TypeError, ValueError):
                continue
            if ingredients and expected > 0:
                out.append((ingredients, expected))
        return out

    # ------------------------------------------------------- wizard's vault --

    def wizard_vault_listings(self) -> list[tuple[int, int, int, str]]:
        """``(item id, count, cost in astral acclaim, Normal|Featured)`` from the two feeds."""
        out = []
        for name, kind in (("wizards-vault-normal", "Normal"), ("wizards-vault-featured", "Featured")):
            data = self.feed(name)
            for entry in data or [] if isinstance(data, list) else []:
                try:
                    out.append((int(entry["item_id"]), int(entry.get("item_count") or 1), int(entry["cost"]), str(entry.get("type") or kind)))
                except (KeyError, TypeError, ValueError):
                    continue
        return out

    # -------------------------------------------------------------- timers --

    def timer_names(self) -> set[str]:
        data = self.feed("timers")
        names: set[str] = set()
        for section in (data or {}).get("sections", []) if isinstance(data, dict) else []:
            for timer in section.get("timers") or []:
                for event in timer.get("events") or []:
                    for phase in event.get("phases") or []:
                        if phase.get("name"):
                            names.add(_norm(str(phase["name"])))
                if timer.get("name"):
                    names.add(_norm(str(timer["name"])))
        return names

    # ----------------------------------------------------------------- log --

    def log_difference(self, kind: str, key: str, record: Mapping[str, Any]) -> bool:
        """Append one JSON line per distinct difference to state/gw2app/<kind>-differences.jsonl."""
        if self.state_dir is None or f"{kind}:{key}" in self._logged:
            return False
        self._logged.add(f"{kind}:{key}")
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            path = self.state_dir / f"{kind}-differences.jsonl"
            with path.open("a", encoding="utf-8") as out:
                out.write(json.dumps({"at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(), "key": key, **record}) + "\n")
        except OSError:
            return False
        return True


def _custom_ingredients(entry: Mapping[str, Any]) -> tuple[ForgeIngredient, ...]:
    """What a hand-made recipe asks for, named from the page's own item list."""
    by_id = {int(row["id"]): str(row.get("name") or "")
             for row in (entry.get("ingredient_items") or ())
             if isinstance(row, Mapping) and str(row.get("id") or "").isdigit()}
    found: list[ForgeIngredient] = []
    for raw in entry.get("ingredients") or ():
        if not isinstance(raw, Mapping) or str(raw.get("type") or "Item").lower() != "item":
            continue
        try:
            ident, many = int(raw.get("id") or 0), int(raw.get("count") or 0)
        except (TypeError, ValueError):
            continue
        if ident and many:
            found.append(ForgeIngredient(ident, many, by_id.get(ident, "")))
    return tuple(found)


def _plural(name: str, many: int) -> str:
    """"4 Mist Core Fragments" - only where a count makes it plural."""
    said = str(name or "")
    if many <= 1 or not said or said.endswith(("s", "x", "z")):
        return said
    return said + "s"


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def estreya_names(document: Mapping[str, Any] | None) -> set[str]:
    names: set[str] = set()
    for category in (document or {}).get("eventCategories", []) or []:
        if category.get("name"):
            names.add(_norm(str(category["name"])))
        for event in category.get("events") or []:
            if event.get("name"):
                names.add(_norm(str(event["name"])))
    return names


def compare_timers(gw2app: Gw2AppData, estreya: Mapping[str, Any] | None) -> dict[str, list[str]]:
    """Names in one schedule and not the other (normalised), for the difference log."""
    ours = estreya_names(estreya)
    theirs = gw2app.timer_names()
    if not ours or not theirs:
        from ..everywhere import NO_SCHEDULE

        return {"only_gw2app": [], "only_estreya": [], "note": [NO_SCHEDULE]}
    return {"only_gw2app": sorted(theirs - ours), "only_estreya": sorted(ours - theirs)}


__all__ = ["Gw2AppData", "Waypoint", "compare_timers", "estreya_names", "BLACK_LION_CHEST", "BLACK_LION_STATUETTE"]
