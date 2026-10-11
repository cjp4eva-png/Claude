"""The overlay feed's ``rotation`` (rotation 1, section 2): ONE new key of /api/overlay's answer, made here and added
by one line in compass.overlay.Feed.keep.

For the character the game says he is on (the feed's "character"):

* ``build``: the Snow Crows build HE PICKED for this character, and only that (block 42, section 2(b); his 167:
  "compass should have the build data but I should manually select the builds") - the match never decides: the
  add-on keeps his pick in its own settings file (``rotation_picks`` in overlay.json, written by its one worker),
  and this window reads that file in the add-on's own folder (the folder it writes its port note in) - the add-on
  makes no write to Compass;
* ``choices``: always, his pick list - since block 49 (section 4, THE FEED SHAPE shared with the add-on's overlay 10
  word for word) every raid and open world build of his profession from the four sites, in builds.json's order (the
  low intensity builds first, then the specialisations), each ``{"slug", "name", "site", "mode", "specialisation",
  "low_intensity", "updated", "apm", "ready", "says", "words"}``; and ``choices_wvw``, the WvW builds in the same
  shape, apart;
* ``kind``: "loop" - the ``precast`` and the ``loop`` below, as rotation 1 drew them - or "priority" (aw2.help's
  builds, Snow Crows' AccessiBuilds, a priority list): ``opener`` (its steps walked as a precast), ``priority`` (its
  skills in order, the loop steps' shape) and ``words``, "use these off cooldown, in this order";
* ``precast`` and ``loop``: every step with its skill id and name, its key slot (``weapon2``, ``profession2``,
  ``utility1`` ... - the add-on turns a slot into his own key), its ms from the loop's start and its cast's
  length from the benchmark log, or the sentence "no cast in the log"; ``pictures`` holds each skill's picture
  once, as a data address (drawn 26 px, as the drop's is), keyed by the skill's number;
* ``food`` and ``utility``: the item, its name, its picture and HOW MANY HE HOLDS across his bags, bank, shared
  slots and material storage (the holdings record): "you hold 12", "none in your bags, bank or materials" - NO
  price (his 63);
* when there is no build to show: ``build`` null and ``reason`` the sentence why (everywhere.py's words) - with
  no pick, "no rotation from Compass yet: pick a build" (no pick, no strip); with no build to pick at all, the
  sentence that none matches.

Null when the game does not run on this PC.  Nothing here asks the network but the window's own picture fetcher
(the game's render service, once per skill, as the drop's pictures are fetched).
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Mapping

from ..account import ON_ITS_WAY
from ..everywhere import (HOLDINGS_NOT_READ, LOOP_NOT_TIMED, NONE_HELD, NO_ROTATIONS_YET, NOT_IN_THE_CHARACTERS_RECORD,
                          PICK_A_BUILD, ROTATION_NOT_READ_YET, USE_OFF_COOLDOWN, choice_words)
from . import build_path, builds_path, cannot_read_words
from .match import ADDON_SETTINGS, PICKS_KEY
from .sites import PRIORITY, RAID, SNOW_CROWS

#: The skills' pictures, beside the items' (overlay-icons/skills/<skill id>.png): a skill's number and an item's
#: can be the same number.
SKILL_ICONS_DIRNAME = "skills"
#: "you hold 12"
YOU_HOLD = "you hold {count:,}"
#: Where they all are, when they are in one place (the picture's "in the shared inventory slots").
IN_ONE_PLACE = {"materials": "in material storage", "bank": "in the bank", "shared": "in the shared inventory slots",
                # Units a read lost from his bags with no use of them heard, still counted (block 55, section 1).
                ON_ITS_WAY: ON_ITS_WAY}


class _Kept:
    """A JSON file read again only when its write time moves."""

    def __init__(self) -> None:
        self._kept: dict[str, tuple[int, Any]] = {}
        self._lock = threading.Lock()

    def read(self, path: Path | None) -> Any:
        if path is None:
            return None
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            return None
        key = str(path)
        with self._lock:
            kept = self._kept.get(key)
            if kept is not None and kept[0] == stamp:
                return kept[1]
        try:
            said = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        with self._lock:
            if len(self._kept) > 64:
                self._kept.clear()
            self._kept[key] = (stamp, said)
        return said


class RotationPart:
    """The rotation of the overlay's answer, kept with the window's feed (one per Feed)."""

    def __init__(self, feed: Any) -> None:
        from ..overlay import ICONS_DIRNAME, WINDOW_DIRNAME, Icons

        self.feed = feed
        settings = feed.state.settings
        self.reference = Path(settings.reference.directory)
        self.icons = Icons(Path(settings.storage.state_directory) / WINDOW_DIRNAME / ICONS_DIRNAME / SKILL_ICONS_DIRNAME,
                           getattr(feed.icons, "fetch", None), log=getattr(feed, "log", None))
        self.files = _Kept()
        self._ref: Any = None

    # -- his pick ------------------------------------------------------------------

    def _picks(self) -> dict[str, str]:
        from ..overlay import addon_note_path

        there, _ = addon_note_path()
        said = self.files.read(there.parent / ADDON_SETTINGS) if there is not None else None
        picks = said.get(PICKS_KEY) if isinstance(said, Mapping) else None
        return {str(k): str(v) for k, v in picks.items()} if isinstance(picks, Mapping) else {}

    # -- the answer -------------------------------------------------------------------

    def answer(self, character: str) -> dict[str, Any] | None:
        if not character:
            return None
        said: dict[str, Any] = {"character": character, "build": None, "reason": "", "kind": "loop", "precast": [],
                                "loop": [], "pictures": {}, "food": None, "utility": None, "choices": [],
                                "choices_wvw": []}
        builds = self.files.read(builds_path(self.reference))
        if not isinstance(builds, Mapping):
            said["reason"] = NO_ROTATIONS_YET
            return said
        entry = next((c for c in builds.get("characters") or () if str(c.get("character") or "").casefold()
                      == character.casefold()), None)
        if entry is None:
            said["reason"] = NOT_IN_THE_CHARACTERS_RECORD.format(name=character)
            return said
        index = builds.get("builds") or {}

        def cannot(slug: Any) -> str:
            """"Compass cannot read this build's page: <reason>" for a build of the list no reader reads, never
            silent (block 43, section 3) - "... this build's log: <reason>" when its log is what is missing (block 47,
            (b)); "its loop is not timed by its log" for a build read whose loop its log does not time (block 44,
            section 1(h)); "" for every other."""
            found = index.get(slug) or {}
            if found.get("file"):
                return LOOP_NOT_TIMED if found.get("not_timed") else ""
            return cannot_read_words(found)

        def shaped(c: Mapping[str, Any]) -> dict[str, Any]:
            """A pick list entry in THE FEED SHAPE (block 49, section 4 - shared with the add-on's overlay 10 word for
            word): who, from which site and mode, its specialisation, the low intensity mark, the site's own updated
            words, its APM (a number, or null), whether it is read, why not, and its words."""
            slug = c.get("slug")
            if "words" in c:
                ready, says = bool(c.get("ready")), str(c.get("says") or "")
            else:
                # builds.json made by older code (before block 49): the Snow Crows index says it.
                ready, says = bool((index.get(slug) or {}).get("file")), cannot(slug)
            return {"slug": slug, "name": c.get("name"), "site": c.get("site") or SNOW_CROWS,
                    "mode": c.get("mode") or RAID, "specialisation": c.get("specialisation"),
                    "low_intensity": bool(c.get("low_intensity")), "updated": str(c.get("updated") or ""),
                    "apm": c.get("apm") if isinstance(c.get("apm"), int) else None, "ready": ready, "says": says,
                    "words": str(c.get("words") or choice_words(str(c.get("name") or ""), SNOW_CROWS,
                                                                str(c.get("updated") or ""), None, ready))}

        # His pick lists, always, in builds.json's order (block 49, section 3): the raid and open world builds, and
        # the WvW builds apart - the add-on shows those behind its own switch (overlay 10).
        said["choices"] = [shaped(c) for c in entry.get("choices") or ()]
        said["choices_wvw"] = [shaped(c) for c in entry.get("choices_wvw") or ()]
        # HIS PICK decides the build, never the match: no pick, no strip.
        pick = self._picks().get(str(entry.get("character"))) or entry.get("pick")
        chosen = next((c for c in list(entry.get("choices") or ()) + list(entry.get("choices_wvw") or ())
                       if c.get("slug") == pick), None)
        picked = chosen is not None
        if chosen is None:
            said["reason"] = PICK_A_BUILD if said["choices"] or said["choices_wvw"] else str(entry.get("sentence") or "")
            return said
        document = self.files.read(build_path(self.reference, str(chosen.get("profession")), str(chosen.get("slug"))))
        if not isinstance(document, Mapping):
            said["reason"] = (str(chosen.get("says") or "") if "words" in chosen else cannot(chosen.get("slug"))) \
                or ROTATION_NOT_READ_YET.format(build=chosen.get("name"))
            return said
        kind = PRIORITY if document.get("kind") == PRIORITY else "loop"
        said["kind"] = kind
        said["build"] = {"slug": document.get("slug"), "name": document.get("name"), "picked": picked,
                         "loop_kind": document.get("loop_kind") or "loop", "kind": kind,
                         "site": document.get("site") or SNOW_CROWS, "mode": document.get("mode") or RAID,
                         "updated": str(document.get("updated") or ""),
                         "profession": document.get("profession"), "specialisation": document.get("specialisation"),
                         "dps": (document.get("log") or {}).get("dps"), "game_build": document.get("game_build"),
                         "log": (document.get("sources") or {}).get("log"), "page": (document.get("sources") or {}).get("page")}
        pictures: dict[str, str] = {}

        def steps_of(part: str) -> list[dict[str, Any]]:
            steps = []
            for step in document.get(part) or ():
                skill_id = int(step.get("skill_id") or 0)
                slot, weapon_set = self._his_slot(entry, step)
                steps.append({"skill_id": skill_id, "name": step.get("name"), "slot": slot,
                              "set": weapon_set, "ms": step.get("ms"), "duration": step.get("duration"),
                              "note": step.get("note") or ""})
                if skill_id > 0 and str(skill_id) not in pictures:
                    uri = self.icons.data_uri(skill_id, str(step.get("icon") or ""))
                    if uri:
                        pictures[str(skill_id)] = uri
            return steps

        if kind == PRIORITY:
            # A priority build (block 49, section 4; his 335): its opener walked as a precast before combat, then
            # its skills in order - "use these off cooldown, in this order" - never a loop.
            said["opener"] = steps_of("precast")
            said["priority"] = steps_of("loop")
            said["words"] = USE_OFF_COOLDOWN
        else:
            said["precast"] = steps_of("precast")
            said["loop"] = steps_of("loop")
        said["pictures"] = pictures
        said["food"] = self._consumable(document.get("food"))
        said["utility"] = self._consumable(document.get("utility"))
        return said

    def _his_slot(self, entry: Mapping[str, Any], step: Mapping[str, Any]) -> tuple[str, str]:
        """The key slot of a step on HIS bar (the character's build tab and equipment tab, builds.json's "bar" and
        "sets"): his utilities may sit in other slots than the page's - or be other skills; the build file's own
        slot (the page's bar) when his bar says nothing of the skill."""
        own = (str(step.get("slot") or ""), str(step.get("set") or ""))
        bar, sets = entry.get("bar"), entry.get("sets")
        if not isinstance(bar, Mapping) or own[0] == "swap" or not step.get("skill_id"):
            return own
        if self._ref is None:
            from .skills import Reference

            self._ref = Reference(self.reference)
        slot, weapon_set = self._ref.slot_of(int(step["skill_id"]), profession=str(entry.get("profession") or ""),
                                             bar=bar, sets={k: tuple(v) for k, v in (sets or {}).items()})
        return (slot, weapon_set) if slot else own

    def _consumable(self, item: Mapping[str, Any] | None) -> dict[str, Any] | None:
        """The item with HOW MANY HE HOLDS (bags, bank, shared slots, material storage), never a price."""
        if not isinstance(item, Mapping) or not item.get("item_id"):
            return None
        from ..overlay import ICON_PX

        item_id = int(item["item_id"])
        graph = getattr(self.feed.state, "graph", None)
        known = graph.reference.items.get(item_id) if graph is not None else None
        account = getattr(graph, "account", None) if graph is not None else None
        said: dict[str, Any] = {"item_id": item_id, "name": getattr(known, "name", None) or item.get("name"),
                                "rarity": getattr(known, "rarity", None), "icon_px": ICON_PX, "held": None,
                                "where": "", "words": HOLDINGS_NOT_READ,
                                "icon": self.feed.icons.data_uri(item_id, getattr(known, "icon", "")) if known else None}
        if account is not None and getattr(account, "loaded", False):
            holding = account.holdings.get(item_id)
            count = int(holding.total) if holding else 0
            said["held"] = count
            if count:
                said["words"] = YOU_HOLD.format(count=count)
                places = {k: v for k, v in (holding.by_location or {}).items() if v}
                if len(places) == 1:
                    place = next(iter(places))
                    said["where"] = IN_ONE_PLACE.get(place, f"in {place}'s bags")
            else:
                said["words"] = NONE_HELD
        return said


_MADE = threading.Lock()


def rotation_for(feed: Any, character: str) -> dict[str, Any] | None:
    """The overlay answer's "rotation" for this character (None when the game does not run here); a fault in it
    says so in the window's log once and answers with no rotation - never the feed's whole answer."""
    part = feed.__dict__.get("_rotation_part")
    if part is None:
        with _MADE:
            part = feed.__dict__.get("_rotation_part")
            if part is None:
                part = feed._rotation_part = RotationPart(feed)
    try:
        return part.answer(character)
    except Exception as exc:  # noqa: BLE001 - the strip, never the rest of the overlay
        said = str(exc)
        if getattr(part, "_said", "") != said and getattr(feed, "log", None) is not None:
            feed.log.warning("the overlay's rotation could not be made: %s", exc, exc_info=True)
        part._said = said
        return None


__all__ = ["rotation_for", "RotationPart", "YOU_HOLD", "IN_ONE_PLACE", "SKILL_ICONS_DIRNAME"]
