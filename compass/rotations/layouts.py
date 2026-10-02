"""The ways a build page writes its loop that rotation 1's reader did not read (block 43, section 3; his 241 and 256).

Rotation 1 read a page's loop two ways (:func:`compass.rotations.shapes.loop_of`): skills joined by arrows under
"Rotation Concept", or named loops ("Shroud Loop", "Spear Loop") ordered by a loop list - looked for after the
page's opener.  On 2 October nine of the thirty pages read had their loop written another way, in five layouts the
facts named; and the ten revenant pages wrote theirs under a "Loop" or "Rotation" heading in parts named after a
legend.  Each layout gets its reading here, tried in this order on the page's rotation part (from its
``id="rotation"`` to its crowd-control table) only when rotation 1's reader found nothing - so a page it read reads
exactly as before:

1. LOOP PARTS - expanders whose title says "Loop" ("Loop", "Rifle Loop:", "Loop 1", "Legendary Entity Stance Loop")
   or that stand under a "Loop" or "Rotation" heading after the opener ("Legendary Assassin Stance"); their steps
   in the page's order (:func:`steps`);
2. LOOP TABLES - a loop part written as a table, one loop to a column ("Loop 1", "Loop 2"), in the order the loop
   heading's own list names them ("Greatsword Loop 1 -> Spear Loop 1 -> ...");
3. A PRIORITY TABLE - one column a weapon, its rows "1. <skill>", "2. <skill>" ...: the priority of each weapon;
4. PRIORITY LISTS - lists of one skill an item ("use the following skills off cooldown") under a "Loop" or "Skill
   Priority" heading, or in a part whose title says "Priority".

The first two are a loop ("loop"); the last two a priority ("priority") - the order the skills are pressed in when
they are ready, which the strip draws as its loop all the same.  What none of them reads is refused with the
sentence of what was not found: never silent.

THE STEPS of a loop part (:func:`steps`), in the page's order: every innermost list item's skills (an item that
holds a list of its own is that list's title, never steps); a paragraph that is one skill and its key ("Fire
Attunement (F1)"); a table head that swaps ("Swap to <legend>").  In an item: "x4" after a skill (or "4x" before
it) is that skill four times; "(+ <skill> during this cast)" is a step woven in; any other bracket is a note
("(if ... use <skill> instead)") and its skills are not steps; "A OR B" is A; "Weapon Swap" with no skill is the
weapon swap.  Pure: text in, numbers out.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any

#: A weapon swap written as a step (compass.rotations.shapes.SWAP).
SWAP = -1
#: The most times "x4" repeats a step.
MOST_REPEATS = 10

_EXPANDER = re.compile(r'font-medium cursor-pointer"[^>]*>(.*?)</div>', re.S)
_HEADING = re.compile(r"<h3\b[^>]*>(.*?)</h3>", re.S)
_TAGS = re.compile(r"<[^>]+>")
#: Expanders that are never loop parts.
_NOT_A_LOOP = ("note", "priority", "guide", "opener", "reference", "equipment")


def _words(fragment: str) -> str:
    import html as _html

    return re.sub(r"\s+", " ", _html.unescape(_TAGS.sub(" ", fragment))).strip()


class _Blocks(HTMLParser):
    """A fragment's list items, paragraphs and table cells in document order, each with what it holds: skills (by
    number, from the GW2 Armory embeds), text and arrows; whether an item holds a list of its own; whether a
    paragraph stands inside an item; which table row and column a cell is."""

    CONTAINERS = ("li", "p", "th", "td")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[dict[str, Any]] = []
        self.open: list[int] = []
        self.row = -1
        self.column = -1
        self.table = -1

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        said = {k: v or "" for k, v in attrs}
        if said.get("data-armory-embed") == "skills" and said.get("data-armory-ids"):
            ids = [int(x) for x in said["data-armory-ids"].split(",") if x.strip().isdigit()]
            self._add(("skills", ids))
        if tag == "i" and "fa-arrow-right" in said.get("class", ""):
            self._add(("arrow", None))
        if tag == "table":
            self.table += 1
            self.row = -1
        elif tag == "tr":
            self.row += 1
            self.column = -1
        if tag in ("ul", "ol"):
            for index in self.open:
                if self.blocks[index]["tag"] == "li":
                    self.blocks[index]["holds_a_list"] = True
        if tag in self.CONTAINERS:
            if tag in ("th", "td"):
                self.column += 1
            inside_li = any(self.blocks[i]["tag"] == "li" for i in self.open)
            self.blocks.append({"tag": tag, "tokens": [], "holds_a_list": False, "inside_li": inside_li,
                                "table": self.table if tag in ("th", "td") else None,
                                "row": self.row if tag in ("th", "td") else None,
                                "column": self.column if tag in ("th", "td") else None})
            self.open.append(len(self.blocks) - 1)

    def handle_endtag(self, tag: str) -> None:
        if tag in self.CONTAINERS:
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
    parser = _Blocks()
    parser.feed(fragment)
    parser.close()
    return parser.blocks


def _text_of(tokens: list[tuple[str, Any]]) -> str:
    return " ".join(str(v) for kind, v in tokens if kind == "text")


def _text_and_arrows(tokens: list[tuple[str, Any]]) -> str:
    """The text, an arrow icon written "->" where it stands."""
    return " ".join("->" if kind == "arrow" else str(v) for kind, v in tokens if kind in ("text", "arrow"))


def item_steps(tokens: list[tuple[str, Any]]) -> list[int]:
    """One item's steps: its skills in order, "x4" repeats made steps, the "(+ ... during this cast)" skill woven in,
    a note's skills left out, the first of "A OR B"; "Weapon Swap" alone is the swap."""
    found: list[int] = []
    groups: list[bool] = []                  # one per open bracket: True = a woven step, False = a note
    pending_repeat = 0
    stopped = False
    for index, (kind, value) in enumerate(tokens):
        if kind == "text":
            text = str(value)
            for at, char in enumerate(text):
                if char == "(":
                    groups.append(text[at + 1:].lstrip().startswith("+"))
                elif char == ")" and groups:
                    groups.pop()
            if re.search(r"\bOR\b", text):
                stopped = True
            before = re.search(r"\b(\d+)\s*x\s*$", text)
            pending_repeat = int(before.group(1)) if before else 0
            continue
        if kind != "skills" or stopped or (groups and not all(groups)):
            continue
        for skill in value:
            times = max(1, min(MOST_REPEATS, pending_repeat or 1))
            following = tokens[index + 1] if index + 1 < len(tokens) else None
            if following is not None and following[0] == "text":
                after = re.match(r"^\s*x\s*(\d+)\b", str(following[1]))
                if after:
                    times = max(1, min(MOST_REPEATS, int(after.group(1))))
            found.extend([skill] * times)
        pending_repeat = 0
    if not found and "weapon swap" in _text_of(tokens).lower():
        found.append(SWAP)
    return found


_KEY_WORDS = re.compile(r"\([^)]*\)|`[^`]*`|->|[.,:;*\s]")


def steps(fragment: str) -> list[int]:
    """The steps of one loop part, in the page's order (see the module's words)."""
    found: list[int] = []
    for block in blocks(fragment):
        tag, tokens = block["tag"], block["tokens"]
        if tag == "li":
            if not block["holds_a_list"]:
                found.extend(item_steps(tokens))
        elif tag == "p" and not block["inside_li"]:
            skills = [v for kind, v in tokens if kind == "skills"]
            if len(skills) == 1 and len(skills[0]) == 1 and not _KEY_WORDS.sub("", _text_of(tokens)):
                found.append(skills[0][0])
        elif tag == "th" and "swap to" in _text_of(tokens).lower():
            found.extend(item_steps(tokens))
    return found


def _parts(region: str) -> list[tuple[int, str, str]]:
    """(where, kind "h3"|"expander", its words) of every heading and expander, in the page's order."""
    found = [(m.start(), "h3", _words(m.group(1))) for m in _HEADING.finditer(region)]
    found += [(m.start(), "expander", _words(m.group(1))) for m in _EXPANDER.finditer(region)]
    return sorted(found)


def _body(region: str, parts: list[tuple[int, str, str]], index: int) -> str:
    start = parts[index][0]
    end = parts[index + 1][0] if index + 1 < len(parts) else len(region)
    return region[start:end]


def _a_loop_part(title: str) -> bool:
    words = title.lower().rstrip(":").strip()
    return bool(re.search(r"\bloop\b", words)) and not any(w in words for w in _NOT_A_LOOP)


def loop_parts(region: str) -> list[list[int]]:
    """Layout 1: the steps of every loop part, one sequence a part."""
    parts = _parts(region)
    under_a_loop_heading = False
    after_the_opener = False
    sequences: list[list[int]] = []
    for index, (_, kind, title) in enumerate(parts):
        words = title.lower()
        if kind == "h3":
            if "opener" in words:
                after_the_opener = True
                under_a_loop_heading = False
            else:
                under_a_loop_heading = after_the_opener and bool(re.search(r"\b(loop|rotation)\b", words))
            continue
        if _a_loop_part(title) or (under_a_loop_heading and not any(w in words for w in _NOT_A_LOOP)):
            found = steps(_body(region, parts, index))
            if found:
                sequences.append(found)
    return sequences


def _cells(fragment: str) -> list[dict[str, Any]]:
    return [b for b in blocks(fragment) if b["tag"] in ("th", "td")]


def _cell_steps(tokens: list[tuple[str, Any]]) -> list[int]:
    return item_steps(tokens)


def loop_tables(region: str) -> list[list[int]]:
    """Layout 2: loop parts written as tables - "Loop 1" and "Loop 2" a column - in the order the loop heading's own
    list names them ("Greatsword Loop 1 -> Spear Loop 1 -> Greatsword Loop 2 -> Spear Loop 2")."""
    parts = _parts(region)
    named: dict[str, list[int]] = {}
    order_words = ""
    for index, (_, kind, title) in enumerate(parts):
        body = _body(region, parts, index)
        if kind == "h3" and re.search(r"\bloop\b", title.lower()):
            first = next((i for i, (_, k, _) in enumerate(parts[index + 1:], index + 1) if k == "expander"), None)
            head = body if first is None else region[parts[index][0]:parts[first][0]]
            # The innermost items only: an item that holds a list carries that list's words too.
            order_words = " -> ".join(_text_and_arrows(b["tokens"]) for b in blocks(head)
                                      if b["tag"] == "li" and not b["holds_a_list"])
            continue
        if kind != "expander" or not _a_loop_part(title) or "<table" not in body:
            continue
        base = re.sub(r"\bloop\b", "", title.lower().rstrip(":")).strip()
        cells = _cells(body)
        heads = {c["column"]: _text_of(c["tokens"]).strip().lower() for c in cells if c["tag"] == "th"}
        for column, head in sorted(heads.items()):
            number = re.search(r"loop\s*(\d+)", head)
            if not number:
                continue
            found: list[int] = []
            for cell in cells:
                if cell["tag"] == "td" and cell["column"] == column:
                    found.extend(_cell_steps(cell["tokens"]))
            if found:
                named[f"{base} loop {number.group(1)}".strip()] = found
    if not named:
        return []
    sequences: list[list[int]] = []
    for words in re.split(r"->|,", order_words.lower()):
        key = re.sub(r"\s+", " ", words.replace("repeat", "").replace(".", "")).strip()
        if key in named:
            sequences.append(list(named[key]))
    return sequences or [list(v) for v in named.values()]


def priority_table(region: str) -> list[list[int]]:
    """Layout 3: a table one column a weapon, each row "1. <skill> <key>", "2. <skill> <key>" ...: each column's
    skills in their order, a sequence a column."""
    for table in re.finditer(r"<table\b.*?</table>", region, re.S):
        cells = _cells(table.group(0))
        body = [c for c in cells if c["tag"] == "td" and _text_of(c["tokens"]).strip()]
        if not body or not all(re.match(r"^\s*\d+\.", _text_of(c["tokens"])) and
                               any(k == "skills" for k, _ in c["tokens"]) for c in body):
            continue
        columns: dict[int, list[int]] = {}
        for cell in body:
            columns.setdefault(cell["column"], []).extend(_cell_steps(cell["tokens"]))
        return [columns[c] for c in sorted(columns) if columns[c]]
    return []


def priority_lists(region: str) -> list[list[int]]:
    """Layout 4: lists of one skill an item under a "Loop" or "Skill Priority" heading, or in a part whose title says
    "Priority": a sequence a list."""
    parts = _parts(region)
    sequences: list[list[int]] = []
    for index, (_, kind, title) in enumerate(parts):
        words = title.lower()
        if not (re.search(r"\b(loop|priority)\b", words)):
            continue
        body = _body(region, parts, index)
        for listed in re.finditer(r"<(ul|ol)\b[^>]*>(.*?)</\1>", body, re.S):
            items = [b for b in blocks(listed.group(0)) if b["tag"] == "li" and not b["holds_a_list"]]
            one_each = [[v for k, v in b["tokens"] if k == "skills"] for b in items]
            if items and all(len(s) == 1 and len(s[0]) == 1 for s in one_each):
                sequences.append([s[0][0] for s in one_each])
    return sequences


def read(region: str) -> tuple[list[list[int]], str]:
    """The loop of a page's rotation part by the first layout that reads it: (the sequences, "loop"|"priority");
    ([], "") when none does."""
    for reader, kind in ((loop_parts, "loop"), (loop_tables, "loop"), (priority_table, "priority"),
                         (priority_lists, "priority")):
        found = reader(region)
        if found:
            return found, kind
    return [], ""


def opener_part(region: str) -> list[list[int]]:
    """An opener written as a part of its own (an expander titled "Opener"): its steps, one to a group."""
    parts = _parts(region)
    for index, (_, kind, title) in enumerate(parts):
        if kind == "expander" and title.lower().strip(": ") == "opener":
            return [[step] for step in steps(_body(region, parts, index))]
    return []


__all__ = ["read", "steps", "item_steps", "blocks", "loop_parts", "loop_tables", "priority_table",
           "priority_lists", "opener_part", "SWAP", "MOST_REPEATS"]
