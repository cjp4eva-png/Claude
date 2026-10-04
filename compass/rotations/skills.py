"""Compass's own reference, as the rotation helper reads it: skills, professions, specialisations, items and
item stats by number (never by name, except to match the simulator's names to numbers), and which key
slot a skill lives in on a bar.

THE SLOTS are the eighteen the add-on learns keys for (rotation 1, section 3): ``swap``, ``weapon1`` to
``weapon5``, ``heal``, ``utility1`` to ``utility3``, ``elite``, ``profession1`` to ``profession7``.  A
skill's slot, in this order:

1. the bar: the heal, the three utilities and the elite by id - and a skill that is one of them flipped
   (Thousand Needles is Prepare Thousand Needles' second press) - and, when the number and the flip miss, by the
   skill's name: the bar skill of the same name, then a bar skill whose flip has it (block 48, (d): a page names
   Sword of Justice 9168 in its bar and 55027 in its opener);
2. the profession's own skills (Compass's professions list, ``Profession_N``) by id, then by name -
   Antiquary's artifacts are listed there as profession skill 2 under one id while the log casts them
   under another (Forged Surfer Dash: 76550 in the list, 76633 in the log);
3. the weapons: the profession's weapon skills (``weapons[type].skills``) by id, then the skill's own
   ``Weapon_N`` when its weapon type is in a set of the bar - so a chain's follow-up (Entangling Asp,
   72896) is weapon skill 2 like its lead;
4. the skill's own type when it can only be one place: ``Heal`` and ``Elite``; a shroud's, a kit's or a
   bundle's skill on the weapon key of its number (``Weapon_N`` with no weapon of a set, ``Downed_N``);
5. else no slot: the step is drawn without a key and a press of a later step's key passes over it.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Iterable, Mapping

#: The eighteen slots, in the order the add-on's "Learn keys" rows list them.
SLOTS: tuple[str, ...] = ("swap", "weapon1", "weapon2", "weapon3", "weapon4", "weapon5", "heal", "utility1",
                          "utility2", "utility3", "elite", "profession1", "profession2", "profession3", "profession4",
                          "profession5", "profession6", "profession7")

#: The game's item weapon types to the professions list's and the skills' own words.
ITEM_WEAPON = {"Harpoon": "Spear", "ShortBow": "Shortbow", "LongBow": "Longbow"}

_LOCK = threading.Lock()
_KEPT: dict[tuple[str, str], tuple[int, Any]] = {}


def _rows(path: Path) -> list[dict[str, Any]]:
    """A reference file's rows (one JSON a line; an ``{"data": ...}`` wrapper read through), kept while the
    file's write time stands."""
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return []
    key = ("rows", str(path))
    with _LOCK:
        kept = _KEPT.get(key)
        if kept is not None and kept[0] == stamp:
            return kept[1]
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not isinstance(row, dict):
                continue
            if isinstance(row.get("data"), dict):
                row = row["data"]
            if row.get("id") is None or "_compass" in row:
                continue
            rows.append(row)
    with _LOCK:
        _KEPT[key] = (stamp, rows)
    return rows


class Reference:
    """The reference datasets the rotation helper reads, by number."""

    def __init__(self, reference_dir: str | Path) -> None:
        self.root = Path(reference_dir)
        self._skills: dict[int, dict[str, Any]] | None = None
        self._professions: dict[str, dict[str, Any]] | None = None
        self._specs: dict[int, dict[str, Any]] | None = None
        self._stats: dict[int, dict[str, Any]] | None = None
        self._legends: dict[int, dict[str, Any]] | None = None

    # -- the datasets ----------------------------------------------------------

    @property
    def skills(self) -> dict[int, dict[str, Any]]:
        if self._skills is None:
            self._skills = {int(r["id"]): r for r in _rows(self.root / "api-skills" / "skills.jsonl")}
        return self._skills

    @property
    def professions(self) -> dict[str, dict[str, Any]]:
        if self._professions is None:
            self._professions = {str(r.get("id") or r.get("name")).lower(): r
                                 for r in _rows(self.root / "api-professions" / "professions.jsonl")}
        return self._professions

    @property
    def specializations(self) -> dict[int, dict[str, Any]]:
        if self._specs is None:
            self._specs = {int(r["id"]): r for r in _rows(self.root / "api-specializations" / "specializations.jsonl")}
        return self._specs

    @property
    def itemstats(self) -> dict[int, dict[str, Any]]:
        if self._stats is None:
            folder = self.root / "api-itemstats"
            found = sorted(folder.glob("*.jsonl")) if folder.is_dir() else []
            self._stats = {int(r["id"]): r for r in _rows(found[0])} if found else {}
        return self._stats

    @property
    def legends(self) -> dict[int, dict[str, Any]]:
        """The game's legends list (api-legends; block 43, section 3) by each legend's stance skill: its heal, its
        three utilities, its elite."""
        if self._legends is None:
            self._legends = {int(r["swap"]): r for r in _rows(self.root / "api-legends" / "legends.jsonl")
                             if r.get("swap")}
        return self._legends

    def legend_of(self, stance: int) -> dict[str, Any] | None:
        """The legends list's legend whose stance is this skill - by its own "swap", or else through the game's skills
        list (block 45, section 1(a); his 282): a renegade's build page names its legend by skill 46409, "Legendary
        Renegade Stance", which the skills list ties by its flip skill to 41858, the legends list's Legend5.  So: the
        skill whose flip is a legend's stance, a legend's stance whose flip is the skill, or the one legend whose
        stance skill has the same name.  None when nothing ties them."""
        legends = self.legends
        found = legends.get(int(stance))
        if found is not None:
            return found
        skills = self.skills
        skill = skills.get(int(stance)) or {}
        flip = skill.get("flip_skill")
        if isinstance(flip, int) and flip in legends:
            return legends[flip]
        for swap, legend in legends.items():
            if (skills.get(swap) or {}).get("flip_skill") == int(stance):
                return legend
        name = str(skill.get("name") or "").strip().lower()
        same = [legend for swap, legend in legends.items()
                if name and str((skills.get(swap) or {}).get("name") or "").strip().lower() == name]
        return same[0] if len(same) == 1 else None

    def legend_bar(self, stances: Iterable[int]) -> dict[str, Any]:
        """A revenant's bar from its two legends' stance skills (the page writes no bar of five): the first legend's
        heal, utilities and elite as the bar, and both legends with theirs - a legend's skills sit in the same keys
        whichever legend is up.  Raises LookupError, in plain words, when the legends list is not read or lacks one."""
        stances = [int(s) for s in stances]
        if not self.legends:
            raise LookupError("the game's legends list is not read on this PC yet (the refresh job reads api-legends)")
        found = {s: self.legend_of(s) for s in stances}
        missing = [s for s in stances if found[s] is None]
        if missing:
            raise LookupError(f"the game's legends list has no legend whose stance is skill {missing[0]}")
        legends = [{"legend": str(found[s].get("id") or ""), "stance": s,
                    "heal": int(found[s]["heal"]), "utilities": [int(u) for u in found[s]["utilities"]],
                    "elite": int(found[s]["elite"])} for s in stances]
        first = legends[0]
        return {"heal": first["heal"], "utilities": list(first["utilities"]), "elite": first["elite"],
                "legends": legends}

    def items(self, ids: Iterable[int]) -> dict[int, dict[str, Any]]:
        """The items named, read from the items file once (74,283 rows, half a second)."""
        wanted = {int(i) for i in ids if i}
        if not wanted:
            return {}
        return {int(r["id"]): r for r in _rows(self.root / "api-items" / "items.jsonl") if int(r["id"]) in wanted}

    # -- one thing -------------------------------------------------------------

    def skill(self, skill_id: int) -> dict[str, Any] | None:
        return self.skills.get(int(skill_id))

    def skill_name(self, skill_id: int, otherwise: str = "") -> str:
        row = self.skill(skill_id)
        return str(row.get("name") or otherwise) if row else otherwise

    def elite_of(self, spec_ids: Iterable[int | None]) -> dict[str, Any] | None:
        """The elite specialisation of a bar's three trait lines, or None when the bar has none."""
        for spec_id in spec_ids:
            row = self.specializations.get(int(spec_id)) if spec_id else None
            if row is not None and row.get("elite"):
                return row
        return None

    def weapon_type(self, item: Mapping[str, Any] | None) -> str:
        details = (item or {}).get("details") or {}
        kind = str(details.get("type") or "")
        return ITEM_WEAPON.get(kind, kind)

    def stat_name(self, stat_id: int | None) -> str:
        row = self.itemstats.get(int(stat_id)) if stat_id else None
        return str(row.get("name") or "") if row else ""

    def stat_kind(self, stat_ids: Iterable[int | None]) -> str:
        """"condition" when most of these stats carry Condition Damage, "power" when most carry Power without it,
        "" when the gear says neither."""
        condition = power = 0
        for stat_id in stat_ids:
            row = self.itemstats.get(int(stat_id)) if stat_id else None
            if row is None:
                continue
            names = {str(a.get("attribute")) for a in row.get("attributes") or ()}
            if "ConditionDamage" in names:
                condition += 1
            elif "Power" in names:
                power += 1
        if not condition and not power:
            return ""
        return "condition" if condition > power else "power"

    # -- the key slot ------------------------------------------------------------

    def slot_of(self, skill_id: int, *, profession: str, bar: Mapping[str, Any],
                sets: Mapping[str, tuple[str, ...]], swaps: Iterable[int] = ()) -> tuple[str, str]:
        """(the slot, the weapon set "A"/"B" for a weapon skill) of a skill on this bar; ("", "") when it has none."""
        skill_id = int(skill_id)
        if skill_id in set(swaps):
            return "swap", ""
        utilities = [int(u) for u in bar.get("utilities") or () if u]
        on_bar: dict[int, str] = {}
        if bar.get("heal"):
            on_bar[int(bar["heal"])] = "heal"
        for index, utility in enumerate(utilities[:3]):
            on_bar[utility] = f"utility{index + 1}"
        if bar.get("elite"):
            on_bar[int(bar["elite"])] = "elite"
        # A revenant's two legends (block 43, section 3): each one's heal, utilities and elite in the same keys.
        for legend in bar.get("legends") or ():
            if not isinstance(legend, Mapping):
                continue
            on_bar.setdefault(int(legend["heal"]), "heal")
            for index, utility in enumerate(list(legend.get("utilities") or ())[:3]):
                on_bar.setdefault(int(utility), f"utility{index + 1}")
            on_bar.setdefault(int(legend["elite"]), "elite")
        if skill_id in on_bar:
            return on_bar[skill_id], ""
        for held, slot in on_bar.items():
            row = self.skill(held) or {}
            if row.get("flip_skill") and int(row["flip_skill"]) == skill_id:
                return slot, ""
        row = self.skill(skill_id) or {}
        name = str(row.get("name") or "")
        # By NAME when the number and the flip miss (block 48, (d); list item 195): Snow Crows' page names Sword of
        # Justice 9168 in its bar and 55027 in its opener - api-skills holds four skills of that name (9168, 44846,
        # 55027, 55019), one icon - so the step had no slot and the add-on drew no key; Well of Darkness, Well of
        # Suffering and Grenade Kit the same.  The bar skill of the same name, then a bar skill whose flip has it.
        if name:
            for held, slot in on_bar.items():
                if str((self.skill(held) or {}).get("name") or "") == name:
                    return slot, ""
            for held, slot in on_bar.items():
                flip = (self.skill(held) or {}).get("flip_skill")
                if flip and str((self.skill(int(flip)) or {}).get("name") or "") == name:
                    return slot, ""
        prof = self.professions.get(profession.lower()) or {}
        listed = [one for one in prof.get("skills") or () if str(one.get("slot") or "").startswith("Profession_")]
        for one in listed:
            if int(one.get("id") or 0) == skill_id:
                return "profession" + str(one["slot"]).split("_")[1], ""
        if name:
            for one in listed:
                other = self.skill(int(one.get("id") or 0)) or {}
                if str(other.get("name") or "") == name:
                    return "profession" + str(one["slot"]).split("_")[1], ""
        for set_name, hands in sets.items():
            for hand in hands:
                for one in ((prof.get("weapons") or {}).get(hand) or {}).get("skills") or ():
                    if int(one.get("id") or 0) == skill_id and str(one.get("slot") or "").startswith("Weapon_"):
                        return "weapon" + str(one["slot"]).split("_")[1], set_name
        slot = str(row.get("slot") or "")
        if slot.startswith("Weapon_") and row.get("weapon_type"):
            for set_name, hands in sets.items():
                if str(row["weapon_type"]) in hands:
                    return "weapon" + slot.split("_")[1], set_name
        if slot.startswith("Profession_"):
            return "profession" + slot.split("_")[1], ""
        # A shroud's, a kit's or a bundle's skill: the game casts it with the weapon key of its number (the list
        # gives Reaper's Shroud skills as "Weapon_5" and "Downed_2" with no weapon of a set).
        if (slot.startswith("Weapon_") or slot.startswith("Downed_")) and slot.split("_")[1].isdigit():
            return "weapon" + slot.split("_")[1], ""
        if slot == "Heal":
            return "heal", ""
        if slot == "Elite":
            return "elite", ""
        return "", ""

    def skill_ids_named(self, name: str, profession: str) -> list[int]:
        """Every skill of the profession by this exact name (the simulator names skills; a name can be two)."""
        wanted = name.strip().casefold()
        return [skill_id for skill_id, row in self.skills.items()
                if str(row.get("name") or "").strip().casefold() == wanted
                and profession.title() in (row.get("professions") or ())]


__all__ = ["Reference", "SLOTS", "ITEM_WEAPON"]
