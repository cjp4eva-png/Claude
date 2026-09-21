"""(Block 11.1, section 1) One class name, one job.

20 September, 18:32, over a screenshot of his own Command Center: "you somehow
fucked up the command center tab".  Every Do next row's second line - where the
place, the waypoint chips, the cost, "why now" and the plan link live - had
become a column one word wide, running down the left of the box and over the
rows below it.

Block 11 gave the plan rows' hover button the class ``.why``.  The Command
Center's second line had been ``.why`` since long before.  Both are top-level
rules in the same stylesheet, so both hit both elements: the line took
``width:17px; height:17px`` and the button took the line's ``display:block``
and its 40-pixel left padding.

Nothing in the tests could have caught it: they measured the boxes' edges and
counted the icons, and both were right.  This is the rule that would have.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"

#: The properties that decide where an element is and how big: two rules of the
#: same name setting any of these are two rules fighting over one element.
BOX = ("width", "height", "display", "padding", "position", "margin", "flex",
       "line-height", "border-radius", "text-align")

#: Pairs that are allowed to share a name, and why.  Nothing is on it today;
#: anything put on it has to say what makes it safe.
ALLOWED: dict[str, str] = {}


def without_the_media_queries(text: str) -> str:
    """The stylesheet with every ``@media`` block taken out, spaces in its place.

    A rule inside a media query is the same job at another width - ".boxrow" is
    five columns at his and three below 1200 - and that is not two rules
    fighting over one element.  The line numbers have to survive, so what comes
    out is replaced by blanks and newlines rather than removed.
    """
    out = list(text)
    at = 0
    while True:
        start = text.find("@media", at)
        if start < 0:
            return "".join(out)
        brace = text.find("{", start)
        if brace < 0:
            return "".join(out)
        depth, i = 0, brace
        while i < len(text):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        for n in range(start, min(i + 1, len(text))):
            if out[n] != "\n":
                out[n] = " "
        at = i + 1


def rules_of(path: Path) -> list[tuple[int, str, str]]:
    """(line, selector, body) for every rule in a stylesheet, comments stripped."""
    text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
    text = without_the_media_queries(text)
    found = []
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        selector = " ".join(match.group(1).split())
        if selector.startswith("@"):
            continue
        found.append((text[:match.start()].count("\n") + 1, selector, match.group(2)))
    return found


def box_rules_by_class(path: Path) -> dict[str, list[tuple[int, str, list[str]]]]:
    """Every bare class name, and the top-level rules that set box properties on it."""
    by_name: dict[str, list[tuple[int, str, list[str]]]] = {}
    for line, selector, body in rules_of(path):
        for one in selector.split(","):
            one = one.strip()
            # A bare class, with nothing in front of it: ".why" or ".why:hover".
            # ".drow .gicon" is a different matter - it says where it applies.
            if not re.fullmatch(r"\.[A-Za-z0-9_-]+(:[a-z-]+)?", one):
                continue
            sets = sorted({p.split(":")[0].strip() for p in body.split(";")
                           if p.strip() and p.split(":")[0].strip() in BOX})
            if sets:
                by_name.setdefault(one[1:].split(":")[0], []).append((line, one, sets))
    return by_name


class OneNameOneJobTests(unittest.TestCase):
    def test_no_class_name_is_shaped_by_two_top_level_rules(self) -> None:
        said = []
        for sheet in sorted(WEB.glob("*.css")):
            for name, found in sorted(box_rules_by_class(sheet).items()):
                if len(found) < 2 or name in ALLOWED:
                    continue
                where = "; ".join(f"line {line} ({', '.join(sets)})" for line, _, sets in found)
                said.append(f"{sheet.name}: .{name} is shaped by {len(found)} rules - {where}")
        self.assertEqual([], said,
                         "two rules of one name fight over every element that carries it; give the "
                         "newer one its own name, or put the pair in ALLOWED with the reason")

    def test_the_three_that_were_found_have_their_own_names_now(self) -> None:
        css = (WEB / "app.css").read_text(encoding="utf-8")
        # The plan rows' hover button.
        self.assertIn(".whyicon{width:17px;height:17px", css)
        self.assertIn('clicky("whyicon", "i"', (WEB / "projects.js").read_text(encoding="utf-8"))
        # The Command Center's second line, exactly as it was at 36d5d7b.
        self.assertIn(".why{display:block;color:var(--muted);font-size:12px;"
                      "padding:0 8px 6px 40px;margin-top:-4px}", css)
        self.assertIn('el("div", "why")', (WEB / "command.js").read_text(encoding="utf-8"))
        # The health window's status chip, and the Drops tab's filter row.
        self.assertIn(".hchip{margin-left:auto", css)
        self.assertIn('"hchip hchip-"', (WEB / "health.js").read_text(encoding="utf-8"))
        self.assertIn(".dfilters{display:flex", css)
        self.assertIn('class="dfilters" id="drops-filters"',
                      (WEB / "index.html").read_text(encoding="utf-8"))

    def test_every_column_class_a_heading_gets_has_a_width_rule(self) -> None:
        # Block 12, section 6g.  A heading takes its class from the payload's
        # column key ("c-" + key, "s-" + key) and, since 6g, every row takes its
        # cells from the same list.  A key with no width rule is a heading cell
        # the width of its own word and a column that is nowhere: that is how
        # "c-project" beside the rows' "c-proj" put every heading 110px left of
        # its column in block 11.1.
        from compass.screens.command import COLUMNS, PARKING_COLUMNS

        widths: dict[str, str] = {}
        for _, selector, body in rules_of(WEB / "app.css"):
            sets = {p.split(":")[0].strip() for p in body.split(";") if ":" in p}
            if sets & {"flex", "width"}:
                for one in selector.split(","):
                    for name in re.findall(r"\.([cs]-[a-z_]+)\b", one):
                        widths[name] = one.strip()
        missing = [f"{prefix}{key}" for prefix, columns in (("c-", COLUMNS), ("s-", PARKING_COLUMNS))
                   for key, _label in columns if f"{prefix}{key}" not in widths]
        self.assertEqual([], missing, "a heading class with no width rule")

    def test_the_rows_take_their_cells_from_the_same_list_as_the_heading(self) -> None:
        said = (WEB / "command.js").read_text(encoding="utf-8")
        self.assertIn('d.do_next.columns.forEach(function (c) { cells[c.key] = row.appendChild(el("span", "c-" + c.key)); });',
                      said)
        self.assertIn('(p.columns || []).forEach(function (c) { cells[c.key] = r.appendChild(el("span", "s-" + c.key)); });',
                      said)
        self.assertNotIn('el("span", "c-proj"', said)
        self.assertNotIn(".c-proj,", (WEB / "app.css").read_text(encoding="utf-8"))

    def test_the_same_name_at_another_width_is_allowed(self) -> None:
        # ".boxrow" is five columns at his width and three below 1200.  That is
        # the one legitimate way to write a name twice, and the reader knows it.
        was = """.boxrow{display:grid;grid-template-columns:repeat(5,1fr);gap:12px}
@media (max-width:1199px){.boxrow{grid-template-columns:repeat(3,1fr);padding:0}}
.after{display:block}
"""
        scratch = Path(__file__).resolve().parent / "_media_is_not_a_collision.css"
        scratch.write_text(was, encoding="utf-8")
        try:
            found = box_rules_by_class(scratch)
            self.assertEqual(1, len(found["boxrow"]), "the one inside the media query is not counted")
            self.assertIn("after", found, "and the rules after it are still read")
        finally:
            scratch.unlink()

    def test_the_rule_would_have_caught_what_happened(self) -> None:
        # The same reader over the stylesheet as it was, to prove the rule is
        # not written to pass by luck.
        was = """.whywrap{position:relative;display:inline-block}
.why{width:17px;height:17px;padding:0;line-height:15px}
.ccrow{display:flex}
.why{display:block;color:#888;padding:0 8px 6px 40px}
"""
        scratch = Path(__file__).resolve().parent / "_one_class_one_job.css"
        scratch.write_text(was, encoding="utf-8")
        try:
            found = box_rules_by_class(scratch)
            self.assertEqual(2, len(found["why"]), "both rules are seen")
            self.assertIn("width", found["why"][0][2])
            self.assertIn("display", found["why"][1][2])
        finally:
            scratch.unlink()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
