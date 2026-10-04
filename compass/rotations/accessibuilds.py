"""Snow Crows' AccessiBuilds - its low intensity builds - and its build pages' own words (block 49, sections 1(a) and
2(c); THE list items 197 and 198 - his "i love low intensity builds").

* THE WORDS of a Snow Crows build page (:func:`page_words`): "Updated <date>" and the balance it was written for,
  "<section> - <month year> Balance", kept as the page writes them (his 336) - read from
  the benchmark pages rotation 1 keeps on this PC, so no request is made for them;
* THE LIST (:func:`build_list`): ``/builds/accessibuilds``, every profession's AccessiBuilds in one page - its rows (a
  build page ``/builds/accessibuilds/<profession>/<slug>``, the specialisation's heading over them, the name, the
  weapons, the date).  The list loads rows beyond its first ones by its own script: when its list component says it
  has more (``hasMorePages``), the reader does what the page does (:func:`load_more_call`): one GET of the page for
  its cookies and token, then the POST to ``/livewire/update`` (method ``loadMore``), as many times as the component
  says there is more - each one request, written in requests.log;
* THE PAGE (:func:`rotation`): an AccessiBuild writes no loop and no log - an "Opener" list and learning steps ("Step
  One", "Step Two", ...).  Its rotation is a PRIORITY (his 335: "use these off cooldown, in this order"): the opener's
  steps, then the skills its steps name, each once, in the order they are first named - a list its words say is
  cast by itself (auto cast) and the parts that are not steps ("Key Concepts", "Defense", crowd control) left out.

Pure: text in, plain dicts out.
"""

from __future__ import annotations

import html as _html
import json
import re
from typing import Any

from . import chips
from .shapes import ShapeChanged, _no_blocks

LIST_URL = "https://snowcrows.com/builds/accessibuilds"
LIVEWIRE_URL = "https://snowcrows.com/livewire/update"
#: The mode an AccessiBuild is offered in: the site names none on its pages (PvE builds of its own section).
MODE = "raid"
#: Fewer rows than this and the list changed shape (20 on 4 October 2026).
LIST_FLOOR = 5
#: The most loadMore calls one list makes (each adds ten rows on the site's own component).
MOST_LOAD_MORE = 20

_UPDATED = re.compile(r"Updated\s*<span[^>]*>\s*([^<]+?)\s*</span>")
_BALANCE = re.compile(r'<i class="fa-solid fa-info-circle[^"]*"></i>\s*<span[^>]*>\s*([^<]+?)\s*</span>')


def page_words(page: str) -> dict[str, str]:
    """{"updated": "Updated <date>", "balance": "<section> - <month year> Balance", "words": both, joined} - "" for a
    part the page does not write."""
    page = _no_blocks(page)
    updated = _UPDATED.search(page)
    balance = _BALANCE.search(page)
    said = {"updated": f"Updated {_html.unescape(updated.group(1))}" if updated else "",
            "balance": _html.unescape(balance.group(1)) if balance else ""}
    said["words"] = ", ".join(w for w in (said["updated"], said["balance"]) if w)
    return said


def chat_code(page: str) -> str:
    """The build's chat code, as its "Build Template" button carries it in the page ("" when the page has none)."""
    found = re.search(r"\[&([A-Za-z0-9+/]+=*)\]", _html.unescape(page))
    return f"[&{found.group(1)}]" if found else ""


_ROW = re.compile(r'<a href="(?:https://snowcrows\.com)?(/builds/accessibuilds/([a-z-]+)/([a-z0-9-]+))"[^>]*>(.*?)</a>',
                  re.S)
_SPEC_HEADING = re.compile(r'<h2 class="text-lg font-medium[^"]*"[^>]*>\s*([^<]+?)\s*</h2>')
_NAME = re.compile(r'<h2 class="block font-medium[^"]*">\s*([^<]+?)\s*</h2>')
_WEAPONS = re.compile(r'<div class="text-sm text-neutral-400 pt-1 capitalize">\s*([^<]*?)\s*<')
_DATE = re.compile(r'<span class="text-sm text-neutral-400 hidden md:inline">\s*([^<]+?)\s*</span>')
_PILL = re.compile(r'<span class="bg-[a-z]+-900/30[^"]*"[^>]*>\s*<i[^>]*></i>\s*([^<]+?)\s*</span>')


def build_list(page: str) -> list[dict[str, Any]]:
    """Every AccessiBuild row in the list's order: its page, profession, slug, specialisation (the heading over it),
    name, weapons, date and role pills."""
    page = _no_blocks(page)
    heads = [(m.start(), _html.unescape(m.group(1))) for m in _SPEC_HEADING.finditer(page)]
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for match in _ROW.finditer(page):
        path, profession, slug, inner = match.groups()
        if path in seen:
            continue
        seen.add(path)
        name = _NAME.search(inner)
        if name is None:
            continue
        weapons = _WEAPONS.search(inner)
        date = _DATE.search(inner)
        spec = ""
        for at, words in heads:
            if at < match.start():
                spec = words
        rows.append({"url": "https://snowcrows.com" + path, "profession": profession, "slug": slug,
                     "specialisation": spec, "name": _html.unescape(name.group(1)),
                     "weapons": _html.unescape(weapons.group(1)).strip() if weapons else "",
                     "date": date.group(1) if date else "",
                     "roles": [_html.unescape(p) for p in _PILL.findall(inner)]})
    return rows


def checked(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(rows) < LIST_FLOOR:
        raise ShapeChanged(f"the AccessiBuilds list holds {len(rows)} builds; at least {LIST_FLOOR} were expected")
    return rows


def list_component(page: str) -> tuple[str, str, bool]:
    """(the page's token, the build list component's snapshot as one string, whether it has more rows to load) -
    what the page's own script sends to load more; ("", "", False) when the page has no such list."""
    token = re.search(r'data-csrf="([^"]+)"', page)
    for match in re.finditer(r'wire:snapshot="([^"]+)"', page):
        snapshot = _html.unescape(match.group(1))
        try:
            said = json.loads(snapshot)
        except ValueError:
            continue
        if (said.get("memo") or {}).get("name") == "builds.build-list":
            more = bool((said.get("data") or {}).get("hasMorePages"))
            return (token.group(1) if token else ""), snapshot, more
    return (token.group(1) if token else ""), "", False


def load_more_call(token: str, snapshot: str) -> bytes:
    """The body of the page's own loadMore call (the samples' raid-guardian-more.request.txt, word for word)."""
    return json.dumps({"_token": token, "components": [{"snapshot": snapshot, "updates": {},
                                                        "calls": [{"path": "", "method": "loadMore", "params": []}]}]},
                      separators=(",", ":")).encode("utf-8")


def load_more_answer(data: bytes) -> tuple[str, str, bool]:
    """(the list's whole re-rendered HTML, the new snapshot, whether there is still more) from the call's answer."""
    try:
        said = json.loads(data.decode("utf-8", "replace"))
        component = said["components"][0]
        snapshot = str(component["snapshot"])
        more = bool((json.loads(snapshot).get("data") or {}).get("hasMorePages"))
        return str((component.get("effects") or {}).get("html") or ""), snapshot, more
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ShapeChanged(f"the list's load-more answer is not the shape read ({exc})") from None


# ---------------------------------------------------------------- the rotation (section 2(c)) --

#: Parts of an AccessiBuild's rotation that are not its steps.
_NOT_STEPS = re.compile(r"key concept|defen[cs]e|crowd control|\bcc\b|notes?\b|utilit|sustain|mobility|tips?\b", re.I)
_AUTO_CAST = re.compile(r"auto\s*-?\s*cast", re.I)


def rotation(page: str) -> dict[str, Any]:
    """The AccessiBuild's opener and its priority (the module's words): ``{"kind": "priority", "opener": [...],
    "steps": [...], "form": "chips"|"none"}`` or, when nothing reads, ``"why"``."""
    page = _no_blocks(page)
    start = page.find('id="rotation')
    if start < 0:
        return {"kind": "", "opener": [], "steps": [], "form": "none", "why": "the page has no rotation part"}
    end = min([e for e in (page.find('id="crowd-control"', start), page.find("Have a comment or question", start))
               if e > 0] or [len(page)])
    region = page[start:end]
    heads = list(re.finditer(r"<h3\b[^>]*>(.*?)</h3>", region, re.S))
    opener: list[int] = []
    steps: list[int] = []
    form = "chips" if 'data-armory-embed="skills"' in region else "none"
    for index, head in enumerate(heads):
        title = chips.unescape(head.group(1))
        body = region[head.end(): heads[index + 1].start() if index + 1 < len(heads) else len(region)]
        if _NOT_STEPS.search(title):
            continue
        if re.search(r"\bopener\b|\bprecast", title, re.I):
            for block in chips.blocks(body):
                if block["tag"] == "li" and not block["holds_a_list"]:
                    opener.extend(s for s in chips.item_steps(block["tokens"]) if isinstance(s, int))
            continue
        auto = False
        for block in chips.blocks(body):
            if block["tag"] == "p" and not block["inside_li"]:
                words = chips.text_of(block["tokens"])
                auto = bool(_AUTO_CAST.search(words))
                if auto:
                    continue
            elif block["tag"] == "list":
                continue
            elif block["tag"] == "li":
                if auto or block["holds_a_list"]:
                    continue
            else:
                continue
            for skill in chips.skills_of(block["tokens"]):
                if skill not in steps:
                    steps.append(skill)
    if not steps:
        return {"kind": "", "opener": opener, "steps": [], "form": form,
                "why": "the page's steps name no skill Compass can read"}
    return {"kind": "priority", "opener": opener, "steps": steps, "form": form}


__all__ = ["page_words", "chat_code", "build_list", "checked", "list_component", "load_more_call", "load_more_answer", "rotation",
           "LIST_URL", "LIVEWIRE_URL", "MODE", "LIST_FLOOR"]
