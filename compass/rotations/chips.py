"""A build page's skill chips, read in the page's order (block 49, section 2; THE list items 197 and 198).

Three of the four build sites write a rotation as SKILL CHIPS: a GW2 Armory embed per skill
(``data-armory-embed="skills" data-armory-ids="62668"``) inside numbered or bulleted lists, the skill's name as text
beside it on aw2.help and MetaBattle, the number alone on Snow Crows.  One reading serves them all:

* :func:`blocks` - the fragment's headings, list items (the innermost ones: an item that holds a list of its own is
  that list's title), paragraphs and list boundaries, in document order, each with what it holds: skills by number,
  text, arrows;
* :func:`item_steps` - ONE item's steps, by these rules:

  1. its skills in order, a chain ("=>", "->", an arrow icon) step by step;
  2. "x2" after a skill (or "2x" before it) is that skill twice;
  3. "(+ <skill> during this cast)", or a skill followed by "during the cast", is a step woven in;
  4. a NOTE is not a step: any other bracket ("(where available)", "(pistol 3)"), and everything after a note's
     opening - " - " (a dash between words), ", but", "until", "if", "when", "unless", "instead", "otherwise",
     "only", "should", "can", "may" - or after "or" (the first of "A or B" is the step);
  5. "Weapon Swap" (or "swap weapons", "swap to") before any note is the weapon swap (``SWAP``), where it stands;
  6. "Return to start of <name> loop" ends a loop: :data:`LOOP_END` (no step).

Pure: text in, numbers out.  Nothing of a site's own text is kept here beyond the words the rules look for.
"""

from __future__ import annotations

import html as _html
import re
from html.parser import HTMLParser
from typing import Any

#: A weapon swap written as a step (compass.rotations.shapes.SWAP).
SWAP = -1
#: "Return to start of the loop": the loop ends here (block 49, section 2(b)).
LOOP_END = "loop end"
#: The most times "x4" repeats a step.
MOST_REPEATS = 10

HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6", "big")
#: The words that open a note: what follows them is a condition or advice, never a step.
NOTE_WORDS = re.compile(r"(?:\s-\s|^\s*-\s|,\s*but\b|\buntil\b|\bif\b|\bwhen\b|\bunless\b|\binstead\b|\botherwise\b|"
                        r"\bonly\b|\bshould\b|\bcan\b|\bmay\b|\bwhile\b|\bbefore\b|\bafter\b|\bas soon as\b)",
                        re.IGNORECASE)
_OR = re.compile(r"\bor\b", re.IGNORECASE)
_SWAP_WORDS = re.compile(r"\bweapon\s+swap\b|\bswap\s+weapons?\b", re.IGNORECASE)
_REPEAT_AFTER = re.compile(r"(?:^|\s)[x×]\s?(\d+)\b", re.IGNORECASE)
_REPEAT_BEFORE = re.compile(r"\b(\d+)\s*[x×]\s*$", re.IGNORECASE)
_WOVEN_AFTER = re.compile(r"\bduring\s+(?:the|its|this)\s+cast\b", re.IGNORECASE)
_LOOP_END = re.compile(r"\breturn\s+to\s+(?:the\s+)?start\b", re.IGNORECASE)


class _Blocks(HTMLParser):
    """Headings, list items, paragraphs and list boundaries in document order (see :func:`blocks`)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[dict[str, Any]] = []
        self.open: list[int] = []
        self.lists: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        said = {k: v or "" for k, v in attrs}
        if said.get("data-armory-embed") == "skills" and said.get("data-armory-ids"):
            ids = [int(x) for x in said["data-armory-ids"].split(",") if x.strip().lstrip("-").isdigit()]
            self._add(("skills", [i for i in ids if i > 0]))
        if tag == "i" and "fa-arrow-right" in said.get("class", ""):
            self._add(("arrow", None))
        if tag in ("ul", "ol"):
            for index in self.open:
                if self.blocks[index]["tag"] == "li":
                    self.blocks[index]["holds_a_list"] = True
            self.lists.append(tag)
            self.blocks.append({"tag": "list", "ordered": tag == "ol", "depth": len(self.lists), "tokens": []})
            return
        if tag in HEADINGS or tag in ("li", "p"):
            inside_li = any(self.blocks[i]["tag"] == "li" for i in self.open)
            self.blocks.append({"tag": tag, "tokens": [], "holds_a_list": False, "inside_li": inside_li,
                                "depth": len(self.lists), "ordered": bool(self.lists and self.lists[-1] == "ol")})
            self.open.append(len(self.blocks) - 1)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("ul", "ol"):
            if self.lists:
                self.lists.pop()
            self.blocks.append({"tag": "/list", "depth": len(self.lists), "tokens": []})
            return
        if tag in HEADINGS or tag in ("li", "p"):
            for at in range(len(self.open) - 1, -1, -1):
                if self.blocks[self.open[at]]["tag"] == tag:
                    del self.open[at:]
                    break

    def handle_data(self, data: str) -> None:
        if data:
            self._add(("text", data))

    def _add(self, token: tuple[str, Any]) -> None:
        for index in self.open:
            self.blocks[index]["tokens"].append(token)


def blocks(fragment: str) -> list[dict[str, Any]]:
    """The fragment's blocks in document order: ``{"tag": "h3"|"big"|"li"|"p"|"list"|"/list", "tokens": [...]}`` -
    a token is ("skills", [ids]), ("text", words) or ("arrow", None); a "li" says whether it holds a list of its own
    and whether it sits in an ordered list."""
    parser = _Blocks()
    parser.feed(fragment)
    parser.close()
    return parser.blocks


def text_of(tokens: list[tuple[str, Any]]) -> str:
    """The words of a block, spaces folded."""
    return re.sub(r"\s+", " ", " ".join(str(v) for kind, v in tokens if kind == "text")).strip()


def skills_of(tokens: list[tuple[str, Any]]) -> list[int]:
    return [skill for kind, value in tokens if kind == "skills" for skill in value]


def item_steps(tokens: list[tuple[str, Any]]) -> list[int | str]:
    """One item's steps by the module's rules: skill numbers, ``SWAP`` for a weapon swap, :data:`LOOP_END` for
    "Return to start of ... loop"."""
    if _LOOP_END.search(text_of(tokens)) and not skills_of(tokens):
        return [LOOP_END]
    found: list[int | str] = []
    brackets: list[bool] = []          # one per open bracket: True = a woven step "(+ ...)", False = a note
    pending_repeat = 0
    for kind, value in tokens:
        if kind == "text":
            text = str(value)
            outside = ""
            for at, char in enumerate(text):
                if char == "(":
                    brackets.append(text[at + 1:].lstrip().startswith("+"))
                elif char == ")" and brackets:
                    brackets.pop()
                elif not brackets:
                    outside += char
            # A skill's own "during the cast" is a step woven in (read with the skill before it): never a note.
            outside = _WOVEN_AFTER.sub(" ", outside)
            # "x2" after a skill (its name between them on the sites that print one) is that skill again.
            again = _REPEAT_AFTER.search(outside)
            if again and found and isinstance(found[-1], int) and found[-1] != SWAP:
                found.extend([found[-1]] * (max(1, min(MOST_REPEATS, int(again.group(1)))) - 1))
                outside = outside[:again.start()] + " " + outside[again.end():]
            swap = _SWAP_WORDS.search(outside)
            note = NOTE_WORDS.search(outside)
            either = _OR.search(outside) if found else None
            ends = [m.start() for m in (note, either) if m is not None]
            if swap is not None and (not ends or swap.start() < min(ends)):
                found.append(SWAP)
            if ends:
                dash_label = note is not None and min(ends) == note.start() and note.group(0).strip() == "-" \
                    and not found
                if not dash_label:
                    # A note after the steps ends them ("A or B": the first is the step); a condition before any
                    # step makes the whole item advice.  A dash before any step is a label ("Opening - <skill>").
                    break
            before = _REPEAT_BEFORE.search(outside)
            pending_repeat = int(before.group(1)) if before else 0
            continue
        if kind != "skills":
            continue
        if brackets and not all(brackets):
            continue
        for skill in value:
            found.extend([skill] * max(1, min(MOST_REPEATS, pending_repeat or 1)))
        pending_repeat = 0
    return found


def unescape(text: str) -> str:
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", text))).strip()


__all__ = ["blocks", "item_steps", "text_of", "skills_of", "unescape", "SWAP", "LOOP_END", "MOST_REPEATS",
           "HEADINGS", "NOTE_WORDS"]
