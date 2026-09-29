"""Never "(s)" on a screen (block 15, section 1c; list item 92).

His rule of 11 September: "22 more steps folded", never "step(s)".  ONE helper
writes a counted thing - ``compass.graph.model.counted``, beside the money words
- and every string a screen can show goes through it: the window's pages, the
typed commands, ``check``'s own lines.  A log line is not a screen, and nothing
else is allowed.
"""

from __future__ import annotations

import io
import re
import tokenize
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TELLTALE = "(s)"
#: A string handed to one of these is a log line, read by nobody on a screen.
LOG_METHODS = {"debug", "info", "warning", "error", "exception", "critical", "log"}
LOG_WRAPPERS = {"_say"}


def _callee(tokens: list, at: int) -> str:
    """The name before an opening paren: ``log.info``, ``self._say``, ``print``."""
    back = at - 1
    if back < 0 or tokens[back].type != tokenize.NAME:
        return ""
    parts = [tokens[back].string]
    while back >= 2 and tokens[back - 1].string == "." and tokens[back - 2].type == tokenize.NAME:
        back -= 2
        parts.insert(0, tokens[back].string)
    if back >= 1 and tokens[back - 1].string == ".":
        parts.insert(0, "")                              # get_logger("x").info(...): a call's own method
    return ".".join(parts)


def _is_a_log_line(stack: list[str]) -> bool:
    for callee in stack:
        last = callee.rsplit(".", 1)[-1]
        if last in LOG_WRAPPERS:
            return True
        if last in LOG_METHODS and "." in callee:
            return True
    return False


def python_hits(path: Path) -> list[tuple[int, str]]:
    """Every string in a Python file that carries "(s)" and could reach a screen."""
    tokens = list(tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline))
    quiet = (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.COMMENT)
    stack: list[str] = []
    found: list[tuple[int, str]] = []
    for n, tok in enumerate(tokens):
        if tok.type == tokenize.OP and tok.string in "([{":
            stack.append(_callee(tokens, n) if tok.string == "(" else "")
            continue
        if tok.type == tokenize.OP and tok.string in ")]}":
            if stack:
                stack.pop()
            continue
        if tok.type == tokenize.STRING:
            before = next((t for t in reversed(tokens[:n]) if t.type not in quiet), None)
            after = next((t for t in tokens[n + 1:] if t.type not in (tokenize.NL, tokenize.COMMENT)), None)
            if (before is None or before.string == ":" or before.type == tokenize.NEWLINE) and \
                    after is not None and after.type in (tokenize.NEWLINE, tokenize.ENDMARKER):
                continue                                 # a docstring: read by people, never shown
            text = tok.string
        elif tok.type == getattr(tokenize, "FSTRING_MIDDLE", -1):
            text = tok.string
        else:
            continue
        if TELLTALE in text and not _is_a_log_line(stack):
            found.append((tok.start[0], text.strip()[:110]))
    return found


_JS_COMMENTS = re.compile(r"/\*.*?\*/|(?<![:\"'])//[^\n]*", re.S)
_JS_STRINGS = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|`(?:[^`\\]|\\.)*`', re.S)


def script_hits(path: Path) -> list[tuple[int, str]]:
    """Every string literal in a page's script or markup that carries "(s)"."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".js":
        text = _JS_COMMENTS.sub(lambda m: " " * len(m.group(0)), text)
        pieces = [(m.start(), m.group(0)) for m in _JS_STRINGS.finditer(text)]
    else:
        pieces = [(m.start(), m.group(0)) for m in re.finditer(r"[^\n]*\(s\)[^\n]*", text)]
    return [(text.count("\n", 0, at) + 1, piece.strip()[:110]) for at, piece in pieces if TELLTALE in piece]


def every_hit() -> list[str]:
    found: list[str] = []
    for path in sorted((ROOT / "compass").rglob("*")):
        if "__pycache__" in path.parts or not path.is_file():
            continue
        if path.suffix == ".py":
            hits = python_hits(path)
        elif path.suffix in (".js", ".html"):
            hits = script_hits(path)
        else:
            continue
        rel = path.relative_to(ROOT).as_posix()
        found += [f"{rel}:{line}: {text}" for line, text in hits]
    return found


class TheHelperTests(unittest.TestCase):
    def test_one_and_many(self) -> None:
        from compass.graph.model import counted

        self.assertEqual("1 day", counted(1, "day"))
        self.assertEqual("29 days", counted(29, "day"))
        self.assertEqual("0 days", counted(0, "day"))
        self.assertEqual("1,234 steps", counted(1234, "step"))

    def test_a_word_with_its_own_plural(self) -> None:
        from compass.graph.model import counted

        self.assertEqual("2 entries", counted(2, "entry", "entries"))
        self.assertEqual("1 entry", counted(1, "entry", "entries"))

    def test_a_fraction_reads_as_many(self) -> None:
        from compass.graph.model import counted

        self.assertEqual("1.5 days", counted(1.5, "day"))
        self.assertEqual("1 day", counted(1.0, "day"))


#: A count followed, in the same words, by a verb written for many (block 34, section 11f; the check of
#: 687be43, Finding 15: follow.py wrote "1 line already read were matched").
_PLURAL_VERB_AFTER_A_COUNT = re.compile(r"\{counted\([^{}]*\)\}[^{}\"']{0,40}?\b(were|are|have)\b")


class TheVerbAgreesTests(unittest.TestCase):
    def test_one_and_many(self) -> None:
        from compass.words import agreeing

        self.assertEqual(("was", "were", "was", "were"),
                         (agreeing(1, "was", "were"), agreeing(2, "was", "were"), agreeing(1.0, "was", "were"),
                          agreeing(0, "was", "were")))

    def test_the_follow_line_with_one_line_held(self) -> None:
        from compass.follow import Taken, replaced_words

        said = replaced_words("the track", Taken(lines=[b"x"], replaced=True, held=1, matched=True))
        self.assertIn("1 line already read was matched", said)
        said = replaced_words("the track", Taken(lines=[], replaced=True, held=3, matched=True))
        self.assertIn("3 lines already read were matched", said)

    def test_no_count_is_followed_by_a_verb_for_many(self) -> None:
        found = []
        for path in sorted((ROOT / "compass").rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            for hit in _PLURAL_VERB_AFTER_A_COUNT.finditer(text):
                found.append(f"{path.relative_to(ROOT).as_posix()}:{text.count(chr(10), 0, hit.start()) + 1}: "
                             f"{hit.group(0)[:90]}")
        self.assertEqual([], found, "the verb after a count goes through agreeing()")


class NoScreenSaysSTests(unittest.TestCase):
    def test_no_string_a_screen_can_show_carries_it(self) -> None:
        self.assertEqual([], every_hit(), "a '(s)' that can reach a screen: write it through counted()")

    def test_a_log_line_is_not_a_screen_and_a_print_is(self) -> None:
        sample = ROOT / "tests" / "data" / "plurals-sample.py.txt"
        sample.parent.mkdir(exist_ok=True)
        sample.write_text('"""a docstring about thing(s)"""\n'
                          'log.info("%d file(s) copied", n)\n'
                          'self.log.warning("%d gap(s)", n)\n'
                          'get_logger("reference").info(\n    "%d page(s) taken", n)\n'
                          'print(f"{n} row(s) shown")\n'
                          'said = f"{n} unit(s)"\n', encoding="utf-8")
        try:
            self.assertEqual([(6, "row(s) shown"), (7, "unit(s)")],
                             [(line, text) for line, text in python_hits(sample)])
        finally:
            sample.unlink()


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
