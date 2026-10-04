"""MetaBattle, read (block 49, sections 1(d) and 2(b); THE list items 197 and 198).

THE LISTS, one request each: ``/wiki/Raid_Builds`` (raid builds - his raid builds serve in fractals and strikes),
``/wiki/Open_World`` (open world) and the two WvW lists, ``/wiki/WvW`` (zerg) and ``/wiki/WvW_Roaming`` (roaming) -
both read as WvW.  A row links its build page ``/wiki/Build:<Specialisation>_-_<Title>``; a build listed twice in one
list (open world repeats a build under its sections) is one build.  THE LOW INTENSITY MARK is "Low Intensity" in the
build's title.

THE BUILD PAGE (:func:`page`), one request a build: its words "This build was last updated on <date> and is up to date
for the <date> patch." (kept as the page writes them, "last updated on ... patch" - the page's words win over the
list's own patch line), its chat code (``build-template-code``), its bar (the "Utility" bar of five: heal, three
utilities, elite), its weapon sets as the page labels them ("Pistol/Pistol", "X/Torch"), its three trait lines.

THE ROTATION (:func:`rotation`, section 2(b)) from the page's "Usage": its variants (a heading each, one way of
playing the build; tips, crowd control, breakbar, defence and the like left out), each in parts under its small
titles ("Opener", "<weapon> Loop", "<weapon> Section", "Priority List").  The FIRST variant with an
opener and named loops is the build's LOOP: the opener's steps, then the loops' steps in the page's order up to its
"Return to start of ... loop" (a title that is neither - another way to play the same variant - ends them; an
"alternate" loop is left out).  With no such variant, the first with a priority list (or a "rotation concept") is a
PRIORITY - its opener and that list; with neither, the first numbered list of skills in the usage is the priority.
Every step by :func:`compass.rotations.chips.item_steps` (chains "=>" in order, weapon swaps as steps, "x2",
woven casts, notes left out).  Pure.
"""

from __future__ import annotations

import html as _html
import re
from typing import Any
from urllib.parse import unquote

from . import chips
from .shapes import ShapeChanged

SITE = "MetaBattle"
ROOT = "https://metabattle.com"
#: The lists read, each with the mode its builds are offered in (his 334: fractals not read).
LISTS = (("raid", ROOT + "/wiki/Raid_Builds"), ("open world", ROOT + "/wiki/Open_World"),
         ("wvw", ROOT + "/wiki/WvW"), ("wvw", ROOT + "/wiki/WvW_Roaming"))
HOSTS = ("metabattle.com",)
#: Fewer build links than this on a list and it changed shape (48 on the smallest, WvW zerg, 4 October 2026).
LIST_FLOOR = 10
LOW_INTENSITY = "low intensity"

_LINK = re.compile(r'<div class="build-row-title"><a href="(/wiki/Build:[^"#?]+)"[^>]*>(.*?)</a>', re.S)


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", fragment))).replace("\xa0", " ").strip()


def title_of(path: str) -> str:
    """"/wiki/Build:<Specialisation>_-_<Title>" -> "<Specialisation> - <Title>"."""
    return unquote(path.split("Build:", 1)[-1]).replace("_", " ").strip()


def slug_of(path: str) -> str:
    """The file-safe slug of a build page: "willbender-condi-dps"."""
    return re.sub(r"[^a-z0-9]+", "-", title_of(path).lower()).strip("-")


def build_list(page: str, mode: str) -> list[dict[str, Any]]:
    """Every build row of a list, in its order: its page, its title, its mode, the low intensity mark."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for link in _LINK.finditer(page):
        path = link.group(1)
        if path in seen:
            continue
        seen.add(path)
        title = title_of(path)
        rows.append({"url": ROOT + path, "path": path, "name": title, "mode": mode,
                     "slug": slug_of(path), "low_intensity": LOW_INTENSITY in title.lower(),
                     "specialisation_words": title.split(" - ", 1)[0].strip()})
    if len(rows) < LIST_FLOOR:
        raise ShapeChanged(f"MetaBattle's list holds {len(rows)} build rows; at least {LIST_FLOOR} were expected")
    return rows


_UPDATED = re.compile(r'<div class="alert[^"]*"[^>]*>\s*This build was (last updated on .*?)</div>', re.S)
_TEMPLATE = re.compile(r'<div class="build-template-code[^"]*">\s*(\[&amp;[A-Za-z0-9+/=]+\]|\[&[A-Za-z0-9+/=]+\])\s*</div>')
_SKILLS = re.compile(r'data-armory-embed="skills"[^>]*data-armory-ids="([-0-9,]+)"')
_SPECS = re.compile(r'data-armory-embed="specializations" data-armory-ids="(\d+)"')


def page(text: str) -> dict[str, Any]:
    """A build page's words and parts (see the module's words); raises ShapeChanged for a page with no trait lines."""
    said: dict[str, Any] = {}
    updated = _UPDATED.search(text)
    words = _text(updated.group(1)) if updated else ""
    words = re.sub(r"\s+\.", ".", words).rstrip(".").strip()
    said["updated"] = words
    template = _TEMPLATE.search(text)
    said["chat_code"] = _html.unescape(template.group(1)) if template else ""
    start = text.find('id="Skill_Bar"')
    end = text.find("<h2", start + 10) if start >= 0 else -1
    bar_part = text[start:end] if start >= 0 else ""
    bar = None
    weapons: list[list[str]] = []
    # The bar's parts in order: a label ("Pistol/Pistol", "X/Torch", "Utility") then its five skills.
    labelled = re.findall(r'>\s*([A-Za-z][A-Za-z /&]{0,40}?)\s*</div>\s*(?:<div[^>]*>\s*)*<div[^>]*'
                          r'data-armory-embed="skills"[^>]*data-armory-ids="([-0-9,]+)"', bar_part)
    for label, ids in labelled:
        numbers = [int(x) for x in ids.split(",") if x.strip().lstrip("-").isdigit()]
        if label.strip().lower() == "utility" and len(numbers) == 5:
            bar = {"heal": numbers[0], "utilities": numbers[1:4], "elite": numbers[4]}
        elif len(numbers) == 5:
            # A weapon set as the page labels it: "Greatsword", "Pistol/Pistol", "X/Torch" (X: the other set's).
            weapons.append([hand.strip() for hand in label.split("/") if hand.strip()])
    if bar is None:
        five = next(([int(x) for x in m.group(1).split(",")] for m in _SKILLS.finditer(bar_part)
                     if len(m.group(1).split(",")) == 5 and "-1" not in m.group(1).split(",")), None)
        if five:
            bar = {"heal": five[0], "utilities": five[1:4], "elite": five[4]}
    said["bar"] = bar
    said["weapons"] = weapons
    said["specializations"] = [int(x) for x in _SPECS.findall(text)][:3]
    if not said["specializations"]:
        raise ShapeChanged("the build page has no trait lines")
    title = re.search(r"<title>(.*?)</title>", text, re.S)
    said["title"] = _text(title.group(1)).split(" - MetaBattle", 1)[0] if title else ""
    return said


# ---------------------------------------------------------------- the rotation (section 2(b)) --

_LEFT_OUT = re.compile(r"\btips?\b|\bcc\b|crowd control|breakbar|break bar|defen[cs]e|surviv|notes?\b|non-soto|"
                       r"utilit|mobility|positioning|sustain", re.I)


def _usage(text: str) -> str:
    start = text.find('id="Usage"')
    if start < 0:
        return ""
    end = text.find("<h2", start + 10)
    return text[start:end if end > 0 else len(text)]


def _variants(usage: str) -> list[tuple[str, list[dict[str, Any]]]]:
    """(title, blocks) of every h3 part of the usage (the whole usage when it has none)."""
    heads = list(re.finditer(r"<h3\b[^>]*>(.*?)</h3>", usage, re.S))
    if not heads:
        return [("", chips.blocks(usage))]
    found = []
    for index, head in enumerate(heads):
        end = heads[index + 1].start() if index + 1 < len(heads) else len(usage)
        found.append((_text(head.group(1)), chips.blocks(usage[head.end():end])))
    return found


def _parts(blocks: list[dict[str, Any]]) -> list[tuple[str, list[list[int | str]], list[list[int | str]]]]:
    """(small title, the steps of each item of its numbered lists, those of its FIRST numbered list alone) of a
    variant, in order - "" for what stands before its first small title."""
    parts: list[tuple[str, list[list[int | str]], list[list[int | str]]]] = [("", [], [])]
    lists = 0
    for block in blocks:
        if block["tag"] in ("big", "h4", "h5"):
            parts.append((chips.text_of(block["tokens"]), [], []))
            lists = 0
        elif block["tag"] == "list" and block["depth"] == 1 and block["ordered"]:
            lists += 1
        elif block["tag"] == "li" and not block["holds_a_list"] and block.get("ordered"):
            steps = chips.item_steps(block["tokens"])
            parts[-1][1].append(steps)
            if lists <= 1:
                parts[-1][2].append(steps)
    return parts


def _kind_of(title: str) -> str:
    words = title.lower()
    if "alternat" in words:
        return "other"
    if "opener" in words:
        return "opener"
    if "priority" in words or "concept" in words:
        return "priority"
    if re.search(r"\bloop\b|\bsection\b", words):
        return "loop"
    return "other"


def _steps(items: list[list[int | str]]) -> tuple[list[int], bool]:
    """The items' steps in order, up to a "Return to start of ... loop" (and whether one ended them)."""
    found: list[int] = []
    for item in items:
        for step in item:
            if step == chips.LOOP_END:
                return found, True
            if isinstance(step, int):
                found.append(step)
    return found, False


def rotation(text: str) -> dict[str, Any]:
    """The build's rotation from its usage: ``{"kind": "loop"|"priority", "opener": [...], "steps": [...],
    "variant": <its heading>, "form": "chips"|"none"}`` or, when nothing reads, ``"why"``."""
    usage = _usage(text)
    if not usage:
        return {"kind": "", "opener": [], "steps": [], "form": "none", "why": "the page has no usage part"}
    variants = [(title, blocks) for title, blocks in _variants(usage) if not _LEFT_OUT.search(title)]
    form = "chips" if 'data-armory-embed="skills"' in usage else "none"
    for title, blocks in variants:
        parts = _parts(blocks)
        opener_at = next((i for i, (t, items, _) in enumerate(parts) if _kind_of(t) == "opener" and items), None)
        if opener_at is None:
            continue
        loop: list[int] = []
        for small, items, _ in parts[opener_at + 1:]:
            kind = _kind_of(small)
            if kind == "opener" or (kind == "other" and small and loop):
                break                        # another way to play the same variant: its own opener follows
            if kind != "loop":
                continue
            steps, ended = _steps(items)
            loop.extend(steps)
            if ended:
                break
        if loop:
            opener, _ = _steps(parts[opener_at][1])
            return {"kind": "loop", "opener": opener, "steps": loop, "variant": title, "form": form}
    for title, blocks in variants:
        parts = _parts(blocks)
        listed = next((items for small, items, _ in parts if _kind_of(small) == "priority" and items), None)
        if listed is None:
            continue
        opener = next((_steps(items)[0] for small, items, _ in parts if _kind_of(small) == "opener" and items), [])
        steps, _ = _steps(listed)
        if steps:
            return {"kind": "priority", "opener": opener, "steps": steps, "variant": title, "form": form}
    for title, blocks in variants:
        parts = _parts(blocks)
        for small, _, first in parts:
            if _kind_of(small) == "opener" or _LEFT_OUT.search(small):
                continue
            steps, _ = _steps(first)
            if len(steps) >= 2:
                opener = next((_steps(i)[0] for s, i, _ in parts if _kind_of(s) == "opener" and i), [])
                return {"kind": "priority", "opener": opener, "steps": steps, "variant": title, "form": form}
    return {"kind": "", "opener": [], "steps": [], "form": form,
            "why": "the page's usage has no opener with a loop, no priority list and no numbered list of skills"}


__all__ = ["build_list", "page", "rotation", "title_of", "slug_of", "SITE", "LISTS", "HOSTS", "LIST_FLOOR"]
