"""aw2.help, read (block 49, sections 1(b) and 2(c); THE list items 197 and 198 - his "i love low intensity builds").

The site lists its builds three ways and Compass reads them in THREE requests, never a page a build:

* ``/tags/`` - every build under each of its tags, a row each: the build's page and title ("<name> [<role>]"), its
  specialisation's icon, ONE date (``<time datetime=...>``: the updated date, or the created one), "<n>k DPS" and
  "<n> APM" where the site states them, and the badge "Balance: <yyyy-mm>".  THE LOW INTENSITY MARK is the tags
  ``lowcog``, ``lowphys`` and ``lowrep`` (a build under any of them is marked);
* ``/categories/`` - the two categories, ``group`` (read as raid builds) and ``solo`` (open world builds); the site
  has no WvW builds;
* ``/atom.xml`` - the BODY of every build page in one answer (its "Build" part: the chat code, the bar of five, the
  three trait lines; its rotation), without the page's header (which /tags/ carries).

A build the feed does not carry is read from its own page (one request), never silently left out.

THE ROTATION (:func:`rotation`) is a PRIORITY - "use these off cooldown, in this order" (his 335): the build's
rotation parts (a heading that says rotation, opener, precast, priority, combo or loop - or, with none, its "Notes"),
crowd control, sustain, utilities, golem tips, videos and the like left out; in them, the OPENER (a part or an item
that says precast, opener or opening) and THE PRIORITY: every numbered list's items in the page's order, each item's
skills by :func:`compass.rotations.chips.item_steps` - a list whose own words say it is for crowd control, or for
skills cast by themselves (auto cast), is not pressed in order and is left out.

Pure: text in, plain dicts out; :class:`compass.rotations.shapes.ShapeChanged` when a list is not the shape read.
"""

from __future__ import annotations

import html as _html
import re
from typing import Any, Mapping

from . import chips
from .shapes import ShapeChanged

SITE = "aw2.help"
ROOT = "https://aw2.help"
TAGS_URL = ROOT + "/tags/"
CATEGORIES_URL = ROOT + "/categories/"
FEED_URL = ROOT + "/atom.xml"
HOSTS = ("aw2.help",)
#: The low intensity tags (low cognitive, low physical, low repetition load).
LOW_TAGS = ("lowcog", "lowphys", "lowrep")
#: The categories, as the modes Compass offers them in.
CATEGORY_MODE = {"group": "raid", "solo": "open world"}
#: Fewer builds than this on /tags/ and the list changed shape (73 on 4 October 2026).
LIST_FLOOR = 20

_SECTION = re.compile(r'<h2 id="([^"]+)">(.*?)</h2>(.*?)(?=<h2 id=|\Z)', re.S)
_ROW = re.compile(r"<p>(.*?)</p>", re.S)
_BUILD_LINK = re.compile(r'<a href="(?:https://aw2\.help)?/builds/([a-z0-9-]+)/">(.*?)</a>', re.S)
_ICON = re.compile(r'src="/images/icons/([a-z-]+)\.png"')
_DATE = re.compile(r'<time datetime="([0-9-]+)">([^<]*)</time>')
_BALANCE = re.compile(r"Balance:\s*([0-9]{4}-[0-9]{2})")
_APM = re.compile(r"-\s*([^-<]*?)\s*APM", re.S)


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", fragment))).replace("\xa0", " ").strip()


def tags(page: str) -> dict[str, dict[str, Any]]:
    """Every build of /tags/ by its slug: its title, its role (the title's brackets), its specialisation's icon, its
    date as the row writes it, its DPS and APM where stated, its "Balance: ..." words, and its tags."""
    found: dict[str, dict[str, Any]] = {}
    for section in _SECTION.finditer(page):
        tag = section.group(1).strip().lower()
        for row in _ROW.finditer(section.group(3)):
            chunk = row.group(1)
            link = _BUILD_LINK.search(chunk)
            if link is None:
                continue
            slug = link.group(1)
            title = _text(link.group(2))
            build = found.setdefault(slug, {"slug": slug, "url": f"{ROOT}/builds/{slug}/", "title": title,
                                            "tags": [], "icon": "", "date": "", "dps": "", "apm": None,
                                            "apm_words": "", "balance": ""})
            if tag not in build["tags"]:
                build["tags"].append(tag)
            icon = _ICON.search(chunk)
            if icon and not build["icon"]:
                build["icon"] = icon.group(1)
            date = _DATE.search(chunk)
            if date and not build["date"]:
                build["date"] = _text(date.group(2)) or date.group(1)
            words = _text(chunk[link.end():])
            balance = _BALANCE.search(words)
            if balance and not build["balance"]:
                build["balance"] = f"Balance: {balance.group(1)}"
            # The row's parts, as it separates them: "<date> - <n>k DPS - <figure> APM".
            for piece in words.split("Balance:")[0].split(" - "):
                piece = piece.strip()
                if piece.endswith("APM") and not build["apm_words"]:
                    figure = piece[:-len("APM")].strip()
                    # "48 APM" is a number; "51-71, 30 (Non-Staff) APM" stays the site's own figure (apm_words).
                    build["apm_words"] = figure
                    build["apm"] = int(figure) if figure.isdigit() else None
                elif "DPS" in piece and not build["dps"]:
                    build["dps"] = piece
    if len(found) < LIST_FLOOR:
        raise ShapeChanged(f"aw2.help's tags page lists {len(found)} builds; at least {LIST_FLOOR} were expected")
    for build in found.values():
        build["role"] = (re.search(r"\[([^\]]+)\]\s*$", build["title"]) or [None, ""])[1] or ""
        build["low_intensity"] = any(t in LOW_TAGS for t in build["tags"])
        build["low_tags"] = [t for t in LOW_TAGS if t in build["tags"]]
    return found


def categories(page: str) -> dict[str, list[str]]:
    """Each build's categories ("group", "solo"), by slug."""
    found: dict[str, list[str]] = {}
    for section in _SECTION.finditer(page):
        name = _text(section.group(2)).lstrip("#").strip().lower()
        if name not in CATEGORY_MODE:
            continue
        for link in _BUILD_LINK.finditer(section.group(3)):
            found.setdefault(link.group(1), [])
            if name not in found[link.group(1)]:
                found[link.group(1)].append(name)
    return found


def feed(page: str) -> dict[str, str]:
    """The body of every build page in the feed, by slug (its other pages - guides - left out)."""
    bodies: dict[str, str] = {}
    for entry in re.finditer(r"<entry\b[^>]*>(.*?)</entry>", page, re.S):
        link = re.search(r'<link[^>]*href="([^"]+)"', entry.group(1))
        content = re.search(r"<content[^>]*>(.*?)</content>", entry.group(1), re.S)
        if link is None or content is None:
            continue
        where = re.match(r"https://aw2\.help/builds/([a-z0-9-]+)/?$", link.group(1).strip())
        if where is None:
            continue
        bodies[where.group(1)] = _html.unescape(content.group(1))
    if not bodies:
        raise ShapeChanged("aw2.help's feed carries no build page's body")
    return bodies


def body_of_page(page: str) -> str:
    """A build page's own body, read when the feed does not carry it: its article without the header."""
    article = re.search(r"<article\b[^>]*>(.*?)</article>", page, re.S)
    if article is None:
        raise ShapeChanged("the build page has no article")
    text = article.group(1)
    first = re.search(r"<h[12] id=", text)
    return text[first.start():] if first else text


_CHAT = re.compile(r"\[&([A-Za-z0-9+/]+=*)\]")
_BAR = re.compile(r"""data-armory-embed=['"]skills['"]\s+data-armory-ids=['"]([0-9,]+)['"]""")
_SPECS = re.compile(r"""data-armory-embed=['"]specializations['"]\s+data-armory-ids=['"]([0-9,]+)['"]""")


def build_part(body: str) -> dict[str, Any]:
    """The body's "Build" part: its chat code, its bar of five (heal, three utilities, elite), its three trait lines'
    specialisations, and the weapons its gear tables name."""
    text = _html.unescape(re.sub(r"<[^>]+>", "", body))
    chat = _CHAT.search(text)
    bar = next((ids for ids in ([int(x) for x in m.group(1).split(",") if x] for m in _BAR.finditer(body))
                if len(ids) == 5), None)
    specs = next(([int(x) for x in m.group(1).split(",") if x] for m in _SPECS.finditer(body)), [])
    weapons: list[str] = []
    for table in re.finditer(r'<table class="weapontable">(.*?)</table>', body, re.S):
        for row in re.finditer(r"<tr>(.*?)</tr>", table.group(1), re.S):
            cells = [_text(c) for c in re.findall(r"<td>(.*?)</td>", row.group(1), re.S)]
            if len(cells) >= 2 and cells[1]:
                weapons.append(cells[1])
    return {"chat_code": f"[&{chat.group(1)}]" if chat else "",
            "bar": {"heal": bar[0], "utilities": bar[1:4], "elite": bar[4]} if bar else None,
            "specializations": specs, "weapons": weapons}


# ---------------------------------------------------------------- the rotation (section 2(c)) --

#: A part's title that says it holds the rotation.
_ROTATION_WORDS = re.compile(r"\b(rotation|opener|opening|precasts?|priority|combos?|loop|dps)\b", re.I)
#: A part's title that says it does not ("Crowd Control rotation" among them).
_LEFT_OUT = re.compile(r"crowd control|\bcc\b|sustain|golem|benchmark|video|alternative|mobility|defen[cs]e|gear|"
                       r"consumable|relic|trait|optimi[sz]|\btips?\b|changes|latest patch|utilit|utilt|raid ready|"
                       r"build concept|handkit|\bhk\b|\bheal(s|ing)?\b|cleanse|tank|swiftness", re.I)
_OPENER_WORDS = re.compile(r"\b(precasts?|opener|opening)\b", re.I)
#: A list's own words that say it is not pressed in order.
_NOT_PRESSED = re.compile(r"crowd control|\bcc\b|auto\s*-?\s*cast|break\s*bar|defiance", re.I)
#: A paragraph that names skills to use off cooldown ("Finally, use <a>, <b> and <c> off cooldown.").
_USE_OFF_COOLDOWN = re.compile(r"\b(off|on)\s+(cooldown|cd)\b", re.I)
_USE_OPENING = re.compile(r"^(?:\w+,\s*)?(?:also\s+|then\s+)?use\b", re.I)


def _lines(tokens: list[tuple[str, Any]]) -> list[list[tuple[str, Any]]]:
    """A paragraph's tokens, line by line (a line break before "Precast", "Opener" or "Opening" ends a line: the
    site's other breaks fall inside a sentence)."""
    lines: list[list[tuple[str, Any]]] = [[]]
    for kind, value in tokens:
        if kind == "text" and "\n" in str(value):
            pieces = re.split(r"\n(?=\s*(?:precasts?|opener|opening)\b)", str(value), flags=re.I)
            for index, piece in enumerate(pieces):
                if piece:
                    lines[-1].append(("text", piece))
                if index < len(pieces) - 1:
                    lines.append([])
            continue
        lines[-1].append((kind, value))
    return [line for line in lines if line]


def _parts(body: str) -> list[tuple[int, str, str]]:
    """(level, title, html) of every heading's part, in the page's order."""
    heads = list(re.finditer(r"<h([1-6])\b[^>]*>(.*?)</h\1>", body, re.S))
    parts = []
    for index, head in enumerate(heads):
        end = heads[index + 1].start() if index + 1 < len(heads) else len(body)
        parts.append((int(head.group(1)), _text(head.group(2)), body[head.end():end]))
    return parts


def rotation(body: str) -> dict[str, Any]:
    """The build's opener and its priority, as skill numbers in the page's order ("priority"; see the module's
    words): ``{"opener": [...], "priority": [...], "form": "chips"|"none", "why": <when nothing is read>}``."""
    parts = _parts(body)
    chosen: list[tuple[bool, str]] = []         # (is the opener, html) in the page's order
    top = ""                                   # the title of the part's top heading (h1/h2)
    for level, title, part in parts:
        if level <= 2:
            top = title
        own = bool(_ROTATION_WORDS.search(title))
        under = bool(_ROTATION_WORDS.search(top)) and level > 2
        left_out = bool(_LEFT_OUT.search(title)) and not (level <= 2 and own and re.search(r"rotation", title, re.I))
        if (own or under) and not left_out:
            chosen.append((bool(_OPENER_WORDS.search(title)), part))
    if not chosen:
        # No part names the rotation: the build's notes hold it (a page of the site's older shape).
        chosen = [(False, part) for level, title, part in parts
                  if re.search(r"\bnotes?\b|how to play", title, re.I) and not _LEFT_OUT.search(title)]
    opener: list[int] = []
    priority: list[int] = []
    chip_count = 0
    for is_opener, part in chosen:
        between = ""                            # the words between the last list and this one
        last = ""                               # ...and the last paragraph of them: a list's own title
        list_left_out = list_opener = numbered = False
        for block in chips.blocks(part):
            if block["tag"] == "p" and not block["inside_li"]:
                # A paragraph's lines: "Precasts - <skill>" and "Opener - <skill>" are the opener; "Finally, use
                # <skills> off cooldown." is the priority's.
                for line in _lines(block["tokens"]):
                    words = chips.text_of(line)
                    steps = [s for s in chips.item_steps(line) if isinstance(s, int)]
                    chip_count += len(chips.skills_of(line))
                    if steps and _OPENER_WORDS.match(words):
                        opener.extend(steps)
                    elif steps and _USE_OFF_COOLDOWN.search(words) and _USE_OPENING.match(words):
                        priority.extend(steps)
                # A paragraph that names skills is steps of its own, never the next list's title.
                last = "" if chips.skills_of(block["tokens"]) else chips.text_of(block["tokens"])
                between = (between + " " + chips.text_of(block["tokens"]))[-400:]
                continue
            if block["tag"] == "list" and block["depth"] == 1:
                # A list's own words, just above it, say what it is: crowd control and auto cast are left out; a
                # short title that says opener ("Opener:", "Precast/Opener") makes it the opener.
                list_left_out = bool(_NOT_PRESSED.search(between))
                list_opener = bool(_OPENER_WORDS.search(last)) and (len(last.split()) <= 6 or last.endswith(":")) \
                    and not re.search(r"\b(after|priority)\b", last, re.I)
                # A numbered list's items are the steps - its innermost ones, bullets inside an item among them.
                numbered = bool(block["ordered"])
                between = last = ""
                continue
            # A numbered list's items - bullets inside one of its items among them - and a numbered list inside a
            # bullet ("Your combo will therefore be: 1. ... 2. ...").
            if block["tag"] != "li" or block["holds_a_list"] or not (numbered or block.get("ordered")) or list_left_out:
                continue
            steps = [s for s in chips.item_steps(block["tokens"]) if s != chips.LOOP_END]
            chip_count += len(chips.skills_of(block["tokens"]))
            words = chips.text_of(block["tokens"])
            if is_opener or list_opener or _OPENER_WORDS.match(words):
                opener.extend(s for s in steps if isinstance(s, int))
            else:
                priority.extend(s for s in steps if isinstance(s, int))
    said: dict[str, Any] = {"opener": opener, "priority": priority, "form": "chips" if chip_count else "none"}
    if not priority:
        said["why"] = ("the page's rotation has no numbered list of skills Compass can read" if chosen else
                       "the page has no rotation part")
    return said


__all__ = ["tags", "categories", "feed", "body_of_page", "build_part", "rotation", "SITE", "TAGS_URL",
           "CATEGORIES_URL", "FEED_URL", "HOSTS", "LOW_TAGS", "CATEGORY_MODE", "LIST_FLOOR"]
