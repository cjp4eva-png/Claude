"""GuildJen, read (block 49, sections 1(c) and 2(d); THE list items 197 and 198).

THE LISTS, one request each: ``/gw2-raid-builds/`` (raid builds), ``/gw2-open-world-builds/`` (open world) and
``/gw2-wvw-builds/`` (WvW).  A row (``gjpt-data-row``) links its build page and names it; a page is named three ways
(the list's name, its heading, its title tag), so a build is kept by its page's address; a build on two lists is one
build of the first.  The site marks NO low intensity build of its own (its "Low Intensity" menu points to aw2.help).

THE BUILD PAGE (:func:`page`), one request a build: its "Updated: <date>" words (the published date when there are
none), its profession (the article's ``post_class-<profession>``), its role ("Role: ..."), its chat code ("Chat
Code:"), its three trait lines and its OWN SKILL BARS (``data-gw2-embed="skills"``): the profession's (F1...), one a
weapon (five skills of one weapon type), and the bar of five (heal, three utilities, elite).

THE ROTATION (:func:`rotation`, section 2(d)) is PROSE - titled lists ("Basic <weapon> Priority:", "<weapon> Burst
Combo:", "Opener") of ">" chains, with NO skill numbers.  A chain's pieces are read where they name a skill:

* by its exact name ("Procession of Blades", "Sword of Justice" - quotes, spaces and case aside), on the page's own
  bars first, then among the profession's skills;
* by its slot on the page's own bars: "Torch 4" is the torch's skill 4, a bare "2" the weapon named before it,
  "345" its 3, 4 and 5, "3/4" its 3 then 4, "F1" the profession's skill 1 ("Sword F1": a burst of that weapon),
  "Tool Kit 5" the kit's skill 5; "Swap" is the weapon swap; "+" joins two pieces; a bracket is a note;
* "Dodge" and auto attacks are not keys: passed over.

The first titled list (crowd control and notes left out) whose every piece reads is the build's rotation - "priority"
when its title says priority, else a loop; a list titled "Opener" is the opener of the list after it.  When no list
reads whole, the build is kept with "no rotation Compass can read" and the first piece that did not read (listed,
no strip).  Pure: text and Compass's reference in, numbers out.
"""

from __future__ import annotations

import html as _html
import re
from typing import Any, Iterable, Mapping

from . import sites
from .shapes import ShapeChanged

SITE = "GuildJen"
ROOT = "https://guildjen.com"
LISTS = (("raid", ROOT + "/gw2-raid-builds/"), ("open world", ROOT + "/gw2-open-world-builds/"),
         ("wvw", ROOT + "/gw2-wvw-builds/"))
HOSTS = ("guildjen.com", "www.guildjen.com")
#: Fewer rows than this on a list and it changed shape (67 on the smallest, raids, 4 October 2026).
LIST_FLOOR = 10
#: The weapon swap step (compass.rotations.shapes.SWAP).
SWAP = -1

_ROW = re.compile(r'<tr class="gjpt-data-row[^"]*"[^>]*>(.*?)</tr>', re.S)
_NAME = re.compile(r'data-label="Name"><a href="([^"]+)">(.*?)</a>', re.S)
_ROLE = re.compile(r'data-label="Role">(.*?)</td>', re.S)


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", fragment))).replace("\xa0", " ").strip()


def slug_of(url: str) -> str:
    """"https://guildjen.com/<build>-dps-build/" -> "<build>-dps-build"."""
    return re.sub(r"[^a-z0-9]+", "-", url.rstrip("/").rsplit("/", 1)[-1].lower()).strip("-")


def build_list(page: str, mode: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in _ROW.finditer(page):
        name = _NAME.search(row.group(1))
        if name is None:
            continue
        url = _html.unescape(name.group(1)).strip()
        if url in seen or not url.startswith(ROOT):
            continue
        seen.add(url)
        role = _ROLE.search(row.group(1))
        # The row's icon names its specialisation ("willbender gw2 build", or the picture's own name).
        icon = re.search(r'alt="([A-Za-z]+) gw2 build"', row.group(1), re.I) or             re.search(r'/([A-Za-z]+)_(?:Icon_)?GW2', row.group(1))
        rows.append({"url": url, "name": _text(name.group(2)), "mode": mode, "slug": slug_of(url),
                     "role": _text(role.group(1)) if role else "", "low_intensity": False,
                     "specialisation_words": icon.group(1) if icon else ""})
    if len(rows) < LIST_FLOOR:
        raise ShapeChanged(f"GuildJen's list holds {len(rows)} build rows; at least {LIST_FLOOR} were expected")
    return rows


_UPDATED = re.compile(r'<span class="updated-on">\s*Updated:\s*</span>\s*<time[^>]*>([^<]+)</time>')
_PUBLISHED = re.compile(r'<span class="meta-item date"><time[^>]*>([^<]+)</time>')
_CLASS = re.compile(r'<article\b[^>]*class="[^"]*\bpost_class-([a-z]+)')
_CHAT = re.compile(r"\[&([A-Za-z0-9+/]+=*)\]")
_EMBED = re.compile(r'data-gw2-embed="skills" data-gw2-id="([0-9,]+)"')
_TRAITS = re.compile(r'data-gw2-embed="traitline" data-gw2-id="(\d+)"')


def page(text: str) -> dict[str, Any]:
    """A build page's words and parts (see the module's words); ShapeChanged for a page that is not a build's."""
    article = re.search(r"<article\b.*?</article>", text, re.S)
    if article is None:
        raise ShapeChanged("the page has no article")
    body = article.group(0)
    said: dict[str, Any] = {}
    updated = _UPDATED.search(text)
    published = _PUBLISHED.search(text)
    said["updated"] = (f"Updated: {_text(updated.group(1))}" if updated else
                       _text(published.group(1)) if published else "")
    profession = _CLASS.search(text)
    said["profession"] = profession.group(1) if profession else ""
    role = re.search(r"<strong>\s*Role:\s*</strong>(.*?)</p>", body, re.S)
    said["role"] = _text(role.group(1)) if role else ""
    plain = _html.unescape(re.sub(r"<[^>]+>", "", body)).replace("&#91;", "[")
    chat = _CHAT.search(plain)
    said["chat_code"] = f"[&{chat.group(1)}]" if chat else ""
    said["bars"] = [[int(x) for x in m.group(1).split(",") if x] for m in _EMBED.finditer(body)]
    said["specializations"] = [int(x) for x in _TRAITS.findall(body)][:3]
    if not said["specializations"]:
        raise ShapeChanged("the build page has no trait lines")
    heading = re.search(r'<h1 class="is-title post-title">(.*?)</h1>', text, re.S)
    said["title"] = _text(heading.group(1)) if heading else ""
    gear = body.find("<figure")
    said["prose"] = body[:gear] if gear > 0 else body
    return said


# ---------------------------------------------------------------- the rotation (section 2(d)) --

def _key(name: str) -> str:
    """A name compared as words only: quotes, spaces, case and punctuation aside ("Headbutt" = "Head Butt")."""
    text = _html.unescape(name).replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"[^a-z0-9]+", "", text.lower())


class Bars:
    """The page's own skill bars, read with Compass's reference: the bar of five, one bar a weapon type, the
    profession's skills - and the profession's skills by name and by slot."""

    def __init__(self, bars: Iterable[list[int]], ref: Any, profession: str) -> None:
        self.ref = ref
        self.profession = profession.title()
        self.five: dict[str, int] = {}
        #: Each weapon type's skills on the page's bars by their number: a bar is one weapon set, its main hand's
        #: skills 1-3 and its off hand's 4-5 ("Sword" 1-3, "Torch" 4-5), or a two-handed weapon's five.
        self.weapons: dict[str, dict[int, int]] = {}
        self.professional: list[int] = []
        self.on_page: list[int] = []
        #: The page's weapon bars as sets, in its order: a main hand's 1-3 and an off hand's 4-5, or a two-hander.
        self.weapon_sets: list[tuple[str, ...]] = []
        for ids in bars:
            rows = [ref.skill(i) or {} for i in ids]
            self.on_page.extend(ids)
            slots = [str(r.get("slot") or "") for r in rows]
            if len(ids) == 5 and slots[0] == "Heal" and not self.five:
                self.five = {"heal": ids[0], "utility1": ids[1], "utility2": ids[2], "utility3": ids[3],
                             "elite": ids[4]}
            elif len(ids) >= 2 and all(s.startswith("Weapon_") for s in slots):
                hands: dict[str, str] = {}
                for skill, row, slot in zip(ids, rows, slots):
                    kind = str(row.get("weapon_type") or "")
                    if kind and kind != "None" and slot.split("_")[1].isdigit():
                        number = int(slot.split("_")[1])
                        self.weapons.setdefault(kind.lower(), {}).setdefault(number, skill)
                        hands.setdefault("main" if number <= 3 else "off", kind)
                if hands:
                    main, off = hands.get("main", ""), hands.get("off", "")
                    two = "TwoHand" in (sites.weapon_flags(ref, profession).get(main.lower()) or set())
                    self.weapon_sets.append((main,) if two or not off else tuple(h for h in (main, off) if h))
            elif 1 <= len(ids) <= 5 and not self.professional and not any(
                    s in ("Heal", "Utility", "Elite") or s.startswith("Weapon_") for s in slots) and (
                    len(ids) >= 2 or slots[0].startswith("Profession_")):
                # The profession's bar (F1...): its skills in order - a mechanist's mech commands among them.
                self.professional = ids
        self._names: dict[str, list[int]] | None = None

    @property
    def bar(self) -> dict[str, Any] | None:
        if not self.five:
            return None
        return {"heal": self.five["heal"], "utilities": [self.five[f"utility{n}"] for n in (1, 2, 3)],
                "elite": self.five["elite"]}

    def weapon_kinds(self) -> list[str]:
        return [kind.title() for kind in self.weapons]

    def sets(self) -> list[tuple[str, ...]]:
        return list(self.weapon_sets)

    def is_weapon(self, words: str) -> bool:
        """A weapon's name: on the page's bars, or one the profession wields."""
        prof = self.ref.professions.get(self.profession.lower()) or {}
        return words.lower() in self.weapons or words.lower() in {w.lower() for w in (prof.get("weapons") or {})}

    def named(self, words: str) -> int | None:
        """A skill by its exact name: the page's bars' first, then the profession's."""
        key = _key(words)
        if not key:
            return None
        for skill in self.on_page:
            if _key(str((self.ref.skill(skill) or {}).get("name") or "")) == key:
                return skill
        if self._names is None:
            self._names = {}
            for skill_id, row in self.ref.skills.items():
                if self.profession in (row.get("professions") or ()):
                    self._names.setdefault(_key(str(row.get("name") or "")), []).append(int(skill_id))
        found = sorted(self._names.get(key) or ())
        return found[0] if found else None

    def weapon_skill(self, weapon: str, number: int) -> int | None:
        """A weapon's skill by its number: the page's bar of that weapon, else the profession's weapon list."""
        bar = self.weapons.get(weapon.lower()) or {}
        if number in bar:
            return bar[number]
        prof = self.ref.professions.get(self.profession.lower()) or {}
        for name, entry in (prof.get("weapons") or {}).items():
            if name.lower() != weapon.lower():
                continue
            for one in entry.get("skills") or ():
                if str(one.get("slot") or "") == f"Weapon_{number}":
                    return int(one["id"])
        return None

    def profession_skill(self, number: int, weapon: str = "") -> int | None:
        """The profession's skill N ("F1"): of this weapon when the profession's skill changes with it (a
        warrior's burst), else the page's own, else the profession's list."""
        if weapon:
            for skill_id, row in self.ref.skills.items():
                if self.profession in (row.get("professions") or ()) and row.get("slot") == f"Profession_{number}" \
                        and str(row.get("weapon_type") or "").lower() == weapon.lower():
                    return int(skill_id)
        if 1 <= number <= len(self.professional):
            return self.professional[number - 1]
        prof = self.ref.professions.get(self.profession.lower()) or {}
        for one in prof.get("skills") or ():
            if str(one.get("slot") or "") == f"Profession_{number}":
                return int(one["id"])
        return None

    def kit_skill(self, kit: str, number: int) -> int | None:
        """A kit's skill by its number ("Tool Kit 5"): the kit's own bundle."""
        found = self.named(kit)
        bundle = (self.ref.skill(found) or {}).get("bundle_skills") if found else None
        if bundle and 1 <= number <= len(bundle):
            return int(bundle[number - 1])
        return None

    def is_kit(self, words: str) -> bool:
        found = self.named(words)
        return bool(found and (self.ref.skill(found) or {}).get("bundle_skills"))


#: Pieces that are no key of the bar: passed over, never a reason the chain does not read.
NOT_KEYS = re.compile(r"^(dodge|dodges|auto|autos|auto ?attacks?|aa|jump|walk|wait|repeat)$", re.I)
_SLOTS = re.compile(r"^(?:(?P<what>.*?)\s+)?(?P<slots>F\d(?:\s*/\s*F?\d)*|\d+(?:\s*/\s*\d+)*)$", re.I)


def chain(words: str, bars: Bars, weapon: str = "") -> tuple[list[int], list[str], str]:
    """One ">" chain read: (its steps, the pieces that did not read, the weapon last named)."""
    steps: list[int] = []
    unread: list[str] = []
    text = re.sub(r"\([^)]*\)", " ", _html.unescape(words))
    for piece in re.split(r">|→|⇒|,|;|\.\s", text):
        for part in piece.split("+"):
            part = re.sub(r"\s+", " ", part).strip(" .,:;")
            if not part:
                continue
            if len(part.split()) > 3 and bars.named(part) is None and _SLOTS.match(part) is None:
                # A sentence after the chain ("avoid using F3 while the target is moving"): a note, never a step.
                return steps, unread, weapon
            if re.fullmatch(r"(weapon )?swap( weapons?)?", part, re.I):
                steps.append(SWAP)
                continue
            if NOT_KEYS.match(part):
                continue
            found = bars.named(part)
            if found is not None:
                steps.append(found)
                continue
            slots = _SLOTS.match(part)
            if slots is None:
                unread.append(part)
                continue
            what = (slots.group("what") or "").strip()
            numbers = slots.group("slots")
            if what:
                if bars.is_weapon(what):
                    weapon = what
                elif bars.is_kit(what):
                    kit = what
                    for number in re.findall(r"\d", numbers):
                        skill = bars.kit_skill(kit, int(number))
                        steps.append(skill) if skill is not None else unread.append(f"{kit} {number}")
                    continue
                elif not numbers.upper().startswith("F"):
                    unread.append(part)
                    continue
            for slot in re.findall(r"F?\d", numbers.replace(" ", "")):
                if slot.upper().startswith("F"):
                    skill = bars.profession_skill(int(slot[1:]), what if what and weapon == what else "")
                else:
                    skill = bars.weapon_skill(weapon, int(slot)) if weapon else None
                steps.append(skill) if skill is not None else unread.append(f"{weapon} {slot}".strip())
    return steps, unread, weapon


#: A titled list's title that says it is not the rotation.
_LEFT_OUT = re.compile(r"crowd control|\bcc\b|\brole\b|\bnote\b|group size|difficulty|gameplay|chat code|"
                       r"defensive|defense|sustain|utility|utilities|traits?|gear|consumable", re.I)


def _groups(prose: str) -> list[tuple[str, list[str]]]:
    """(title, chains) of every titled list of the page's prose, in order: "<p><strong>Title:</strong></p>" with the
    list after it, or "<p><strong>Title:</strong> a > b > c</p>" in one paragraph."""
    found: list[tuple[str, list[str]]] = []
    pattern = re.compile(r"<p[^>]*>\s*<strong>(.*?)</strong>(.*?)</p>(.*?)(?=<p[^>]*>\s*<strong>|<hr|<figure|\Z)", re.S)
    for match in pattern.finditer(prose):
        title = _text(match.group(1)).rstrip(":").strip()
        inline = _text(match.group(2)).lstrip(":").strip()
        chains = [_text(item) for item in re.findall(r"<li[^>]*>(.*?)</li>", match.group(3), re.S)]
        if inline and (">" in inline or not chains):
            chains = [inline] + chains
        if chains:
            found.append((title, chains))
    return found


def rotation(said: Mapping[str, Any], ref: Any) -> dict[str, Any]:
    """The build's rotation from its prose (the module's words): ``{"kind": "loop"|"priority", "opener": [...],
    "steps": [...], "title": <its list's title>, "form": "prose"}`` or, when no list reads whole, ``"why"``."""
    bars = Bars(said.get("bars") or (), ref, str(said.get("profession") or ""))
    groups = [(t, c) for t, c in _groups(str(said.get("prose") or "")) if not _LEFT_OUT.search(t)]
    first_unread = ""
    opener: list[int] = []
    for index, (title, chains) in enumerate(groups):
        steps: list[int] = []
        unread: list[str] = []
        weapon = ""
        for words in chains:
            found, missed, weapon = chain(words, bars, weapon)
            steps.extend(found)
            unread.extend(missed)
        if unread or len([s for s in steps if s != SWAP]) < 2:
            first_unread = first_unread or (f'"{unread[0]}" in "{title}"' if unread else "")
            continue
        if re.search(r"\bopener\b", title, re.I) and index + 1 < len(groups):
            opener = steps
            continue
        kind = "priority" if re.search(r"\bpriority\b", title, re.I) else "loop"
        return {"kind": kind, "opener": opener, "steps": steps, "title": title, "form": "prose",
                "weapons": bars.weapon_kinds()}
    why = (f"no list of its rotation reads whole: {first_unread} names no skill of the page's bars" if first_unread
           else "the page has no titled list of skills")
    return {"kind": "", "opener": [], "steps": [], "form": "prose", "why": why, "weapons": bars.weapon_kinds()}


__all__ = ["build_list", "page", "rotation", "chain", "Bars", "slug_of", "SITE", "LISTS", "HOSTS", "LIST_FLOOR"]
