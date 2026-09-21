"""Does he own what this item unlocks?  For every kind of unlock (block 13, section 4).

The gem store's "yours?" answered for skins only, by looking the ITEM's name up
among SKIN names ("Wide-Rim Glasses Skin" among "Wide-Rim Glasses"), and said
"cannot tell" on all 79 rows of the old box.  Since 20 September 18:29 the
recorder keeps every unlock list of his account (outfits, gliders, minis, mail
carriers, finishers, novelties, emotes, jade bots, mount skins, skiffs), and
block 11 loaded the lists that say which item unlocks what - and nothing read
them.  Now one function answers, for any item:

* a skin item by its own list of skins (``details.skins``) against his skins;
* an outfit, glider, mail carrier, finisher, novelty, emote or jade bot skin
  through the unlock list turned round - item id to what it unlocks - against
  the matching list of his;
* a mini by its ``item_id``;
* a mount skin (and a skiff skin) by name, since the API's list of them names no
  item: exactly, with " Skin" cut, or with the mount's name cut too
  ("Resplendent Avialan Raptor Skin" is the raptor's "Resplendent Avialan");
  a thing that does not join shows nothing - never a guess;
* a bundle through what is in it, counting only the parts that can be told.

It knows nothing of the gem store: it is the base of the wardrobe unlock
analyser later.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

#: The account's unlock lists this answers from, as the recorder files them.
ACCOUNT_KINDS = ("skins", "outfits", "gliders", "minis", "mailcarriers", "finishers", "novelties", "emotes",
                 "jadebots", "mount_skins", "skiffs")

#: The reference lists that say which item unlocks what, and the field that says so.
LISTS: Mapping[str, tuple[str, str, str]] = {
    # account kind: (reference folder, file, the field naming the unlocking items)
    "outfits": ("api-outfits", "outfits.jsonl", "unlock_items"),
    "gliders": ("api-gliders", "gliders.jsonl", "unlock_items"),
    "mailcarriers": ("api-mailcarriers", "mailcarriers.jsonl", "unlock_items"),
    "finishers": ("api-finishers", "finishers.jsonl", "unlock_items"),
    "novelties": ("api-novelties", "novelties.jsonl", "unlock_item"),
    "emotes": ("api-emotes", "emotes.jsonl", "unlock_items"),
    "jadebots": ("api-jadebots", "jadebots.jsonl", "unlock_item"),
    "minis": ("api-minis", "minis.jsonl", "item_id"),
}

#: What each kind is called on a screen.
KIND_WORDS: Mapping[str, str] = {
    "skins": "skin", "outfits": "outfit", "gliders": "glider", "minis": "mini", "mailcarriers": "mail carrier",
    "finishers": "finisher", "novelties": "novelty", "emotes": "emote", "jadebots": "jade bot skin",
    "mount_skins": "mount skin", "skiffs": "skiff skin",
}

#: What the store calls a mount where the API's list of mounts calls it otherwise.
MOUNT_CALLED: Mapping[str, tuple[str, ...]] = {"turtle": ("Siege Turtle",)}

YOU_OWN_IT = "you own it"
NOT_UNLOCKED = "not unlocked"


@dataclass(frozen=True)
class Owned:
    """How much of what an item unlocks he has."""

    have: int
    of: int
    #: Which of his lists answered ("skins", "outfits", ...).
    kind: str
    #: How the item was joined to what it unlocks, for the report and the hover.
    joined_by: str
    ids: tuple[Any, ...] = ()

    @property
    def words(self) -> str:
        if self.have >= self.of:
            return YOU_OWN_IT
        if self.have == 0:
            return NOT_UNLOCKED
        return f"{self.have} of {self.of} unlocked"

    @property
    def owned(self) -> bool:
        return self.have >= self.of


@dataclass
class UnlockIndex:
    """The unlock lists turned round: an item to what it unlocks."""

    by_item: dict[int, list[tuple[str, Any]]] = field(default_factory=dict)
    mount_skins: dict[str, list[tuple[int, str]]] = field(default_factory=dict)
    mount_names: dict[str, str] = field(default_factory=dict)
    skiffs: dict[str, list[int]] = field(default_factory=dict)

    @classmethod
    def load(cls, reference_dir: str | Path) -> "UnlockIndex":
        root = Path(reference_dir)
        found = cls()
        for kind, (folder, filename, key) in LISTS.items():
            for row in _rows(root / folder / filename):
                unlock = row.get("id")
                items = row.get(key)
                if items is None or unlock is None:
                    continue
                for item_id in items if isinstance(items, list) else [items]:
                    try:
                        found.by_item.setdefault(int(item_id), []).append((kind, unlock))
                    except (TypeError, ValueError):
                        continue
        for row in _rows(root / "api-mount-types" / "mounts-types.jsonl"):
            if row.get("id") and row.get("name"):
                found.mount_names[str(row["id"])] = str(row["name"])
        for row in _rows(root / "api-mount-skins" / "mounts-skins.jsonl"):
            if row.get("id") is not None and row.get("name"):
                found.mount_skins.setdefault(_key(row["name"]), []).append((int(row["id"]), str(row.get("mount") or "")))
        for row in _rows(root / "api-skiffs" / "skiffs.jsonl"):
            if row.get("id") is not None and row.get("name"):
                found.skiffs.setdefault(_key(row["name"]), []).append(int(row["id"]))
        return found

    def of_item(self, item: Mapping[str, Any] | None) -> tuple[str, tuple[Any, ...], str] | None:
        """What this item unlocks: (his list, the ids, how it was joined), or None."""
        if not item:
            return None
        details = item.get("details") or {}
        skins = [int(s) for s in (details.get("skins") or ()) if str(s).lstrip("-").isdigit()]
        if skins:
            return "skins", tuple(skins), "the item's own list of skins"
        joined = self.by_item.get(int(item.get("id") or 0)) or []
        if joined:
            kind = joined[0][0]
            ids = tuple(unlock for k, unlock in joined if k == kind)
            folder = LISTS[kind][0]
            return kind, ids, f"{folder} names item {int(item['id'])}"
        name = str(item.get("name") or "")
        unlock = str(details.get("unlock_type") or "")
        if unlock in ("Ms", "MountSkin") or name.endswith(" Skin"):
            mount = self._mount_skin(name)
            if mount is not None:
                return mount
            skiff = self._skiff(name)
            if skiff is not None:
                return skiff
        return None

    def _mount_skin(self, name: str) -> tuple[str, tuple[Any, ...], str] | None:
        exact = self.mount_skins.get(_key(name))
        if exact:
            return "mount_skins", tuple(i for i, _ in exact), "a mount skin of the same name"
        cut = re.sub(r"\s+Skin$", "", name)
        found = self.mount_skins.get(_key(cut))
        if found:
            return "mount_skins", tuple(i for i, _ in found), 'a mount skin of the name with " Skin" cut'
        for mount, words in self.mount_names.items():
            for called in (words, *MOUNT_CALLED.get(mount, ())):
                if cut.lower().endswith(" " + called.lower()):
                    base = cut[: -len(called)].strip()
                    found = [(i, m) for i, m in self.mount_skins.get(_key(base), []) if m == mount]
                    if found:
                        return ("mount_skins", tuple(i for i, _ in found),
                                f'the {called.lower()}\'s skin of the name with " {called} Skin" cut')
        # "Painted River Siege Turtle Skin" is the API's "Painted River Turtle".
        for mount, called in MOUNT_CALLED.items():
            for alias in called:
                if alias.lower() in cut.lower():
                    plain = re.sub(re.escape(alias), self.mount_names.get(mount, alias), cut, flags=re.I)
                    found = [(i, m) for i, m in self.mount_skins.get(_key(plain), []) if m == mount]
                    if found:
                        return ("mount_skins", tuple(i for i, _ in found),
                                f'the {alias.lower()}\'s skin of the name with "{alias}" read as the API reads it')
        return None

    def _skiff(self, name: str) -> tuple[str, tuple[Any, ...], str] | None:
        cut = re.sub(r"\s+Skin$", "", name)
        # "Crescent Canoe Skiff Skin" is the API's "Crescent Canoe".
        bare = re.sub(r"\s+Skiff$", "", cut)
        for candidate in (name, cut, bare):
            found = self.skiffs.get(_key(candidate))
            if found:
                return "skiffs", tuple(found), "a skiff skin of the same name"
        return None


def _key(name: Any) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip().casefold()


def _rows(path: Path) -> Iterable[Mapping[str, Any]]:
    if not path.is_file():
        return ()
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, Mapping) or "_compass" in row:
                continue
            rows.append(row.get("data", row) if isinstance(row.get("data"), Mapping) else row)
    return rows


_INDEX: dict[str, tuple[tuple, UnlockIndex]] = {}


def index_for(reference_dir: str | Path) -> UnlockIndex:
    """The index for one reference folder, kept until one of its lists changes."""
    root = Path(reference_dir)
    paths = [root / folder / filename for folder, filename, _ in LISTS.values()]
    paths += [root / "api-mount-types" / "mounts-types.jsonl", root / "api-mount-skins" / "mounts-skins.jsonl",
              root / "api-skiffs" / "skiffs.jsonl"]
    stamp = tuple((str(p), p.stat().st_mtime_ns if p.is_file() else None) for p in paths)
    kept = _INDEX.get(str(root))
    if kept is not None and kept[0] == stamp:
        return kept[1]
    found = UnlockIndex.load(root)
    _INDEX.clear()
    _INDEX[str(root)] = (stamp, found)
    return found


def his(account: Any, kind: str) -> set[Any] | None:
    """His list of one kind, or None when the recorder has never read it."""
    if account is None:
        return None
    if kind == "skins":
        return set(account.skins) if getattr(account, "skins_read", False) else None
    lists = getattr(account, "unlocks", None) or {}
    return set(lists[kind]) if kind in lists else None


def owns(item: Mapping[str, Any] | None, account: Any, index: UnlockIndex) -> Owned | None:
    """Does he own what this item unlocks?  None when nothing can tell."""
    what = index.of_item(item)
    if what is None:
        return None
    kind, ids, joined_by = what
    held = his(account, kind)
    if held is None:
        return None
    have = sum(1 for one in ids if one in held)
    return Owned(have=have, of=len(ids), kind=kind, joined_by=joined_by, ids=ids)


def owns_parts(parts: Iterable[Mapping[str, Any] | None], account: Any, index: UnlockIndex) -> Owned | None:
    """A bundle, through what is in it: the parts that can be told, whole ones counted."""
    told = [answer for answer in (owns(part, account, index) for part in parts) if answer is not None]
    if not told:
        return None
    return Owned(have=sum(1 for answer in told if answer.owned), of=len(told), kind="bundle",
                 joined_by="its parts: " + "; ".join(answer.joined_by for answer in told))


def read_at(account: Any) -> str:
    """When the recorder last read his unlock lists: the newest of their reads."""
    if account is None:
        return ""
    stamps = [account.area_since(kind) for kind in ACCOUNT_KINDS if hasattr(account, "area_since")]
    stamps = [s for s in stamps if s]
    return max(stamps) if stamps else ""


__all__ = ["Owned", "UnlockIndex", "index_for", "owns", "owns_parts", "his", "read_at", "ACCOUNT_KINDS",
           "KIND_WORDS", "YOU_OWN_IT", "NOT_UNLOCKED"]
