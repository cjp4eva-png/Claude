"""Words written to be heard.

A spoken answer is read aloud by an assistant, on his phone or in his ear while
he plays, so it is written for listening rather than for a screen:

* at most six sentences;
* gold as "992 gold", not "992g 14s 95c" - the exact figure stays in the rows;
* no chat codes, no waypoint links, no file names, no route names, and none of
  the engine's own words ("payload", "endpoint", "snapshot");
* never more than three things listed in one sentence;
* the same names the screens use: Do next, the checklist, the plan, the pin.

Every tool builds its spoken part through ``speak``, which applies these rules
and refuses an answer that breaks them, so a rule cannot be forgotten by one tool.
"""

from __future__ import annotations

import re
from typing import Iterable, Sequence

#: The most sentences one spoken answer may have.
MOST_SENTENCES = 6

#: The most things one sentence may list.
MOST_LISTED = 3

#: Words that belong to the engine and never to him.
ENGINE_WORDS = ("payload", "endpoint", "snapshot", "json", "api key", "jsonl", "manifest",
                "scratch", "stdout", "stdin", "http", "localhost", "127.0.0.1")

#: A chat link: [&BMULAAA=].
CHAT_LINK = re.compile(r"\[&[A-Za-z0-9+/=]+\]")

#: A file or a route: a path with a slash or a backslash in it, or a name with
#: a file's extension.
PATHLIKE = re.compile(r"(?:[A-Za-z]:\\|\\\\|/api/|\b[\w-]+\.(?:json|jsonl|db|py|pyw|log|md|txt|html|js|sqlite)\b)",
                      re.I)

#: "992g 14s 95c", "14s 95c", "95c" as the screens print coin.
COIN_IN_TEXT = re.compile(
    r"(?<![\w])(?:(?P<g>\d[\d,]*)g(?:\s+(?P<s>\d{1,2})s)?(?:\s+(?P<c>\d{1,2})c)?"
    r"|(?P<s2>\d{1,2})s(?:\s+(?P<c2>\d{1,2})c)?|(?P<c3>\d{1,2})c)(?![\w])")

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


class NotSayable(ValueError):
    """A spoken answer that breaks the rules for listening."""


def gold(copper: int | float | None) -> str:
    """Coin rounded the way a person says it.

    "992 gold" from a hundred gold up; "1 gold 87 silver" between one and a
    hundred, where the silver still decides a price; "87 silver" under a gold;
    copper under a silver.  The exact figure stays in the rows.
    """
    if copper is None:
        return "an unknown amount"
    value = int(round(float(copper)))
    negative = value < 0
    value = abs(value)
    if value >= 1_000_000:
        said = f"{round(value / 10_000):,} gold"
    elif value >= 10_000:
        whole, silver = divmod(round(value / 100), 100)
        said = f"{whole} gold" + (f" {silver} silver" if silver else "")
    elif value >= 100:
        said = f"{round(value / 100)} silver"
    elif value > 0:
        said = f"{value} copper"
    else:
        said = "nothing"
    return f"minus {said}" if negative else said


def exact_gold(copper: int | float | None) -> str:
    """Coin said whole, as the game counts it: "7,859 gold, 32 silver and 89 copper".

    For the wallet and anything he asks the exact amount of; ``gold`` rounds for
    prices said in passing.
    """
    if copper is None:
        return "an unknown amount"
    value = int(round(float(copper)))
    sign = "minus " if value < 0 else ""
    value = abs(value)
    g, rest = divmod(value, 10_000)
    s, c = divmod(rest, 100)
    parts = [f"{g:,} gold" if g else "", f"{s} silver" if s else "", f"{c} copper" if c else ""]
    parts = [p for p in parts if p]
    if not parts:
        return "no coin at all"
    return sign + (parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}")


def shown_of(shown: int, total: int, one: str, many: str, which: str = "") -> str:
    """How much of a list a summary holds, said (block 43, section 1(f); his 246): "the 10 newest of 4,012 trades",
    "3 of 12 ways", "all 5 ways", "the only trade" - a summary that stays a summary, never one that looks whole."""
    if total <= shown:
        return f"the only {one}" if total == 1 else f"all {total:,} {many}"
    return f"the {shown:,} {which} of {total:,} {many}" if which else f"{shown:,} of {total:,} {many}"


def chapter_words(name: str) -> str:
    """A story chapter as it is said: "9. The Departing" is "chapter 9, The Departing".

    Its number and full stop would otherwise be heard - and counted - as the end
    of a sentence.
    """
    said = str(name or "").strip()
    match = re.match(r"^(\d+)\.\s+(.*)$", said)
    if match:
        return f"chapter {match.group(1)}, {match.group(2)}"
    match = re.match(r"^(Prologue|Epilogue):\s+(.*)$", said)
    if match:
        return f"the {match.group(1).lower()}, {match.group(2)}"
    return said


def time_said(text: str) -> str:
    """A screen's "47 d" or "about 16 h" said as "47 days", "about 16 hours"."""
    said = re.sub(r"\b(\d[\d,.]*)\s*d\b", lambda m: f"{m.group(1)} day{'' if m.group(1) == '1' else 's'}",
                  str(text or ""))
    said = re.sub(r"\b(\d[\d,.]*)\s*h\b", lambda m: f"{m.group(1)} hour{'' if m.group(1) == '1' else 's'}", said)
    return re.sub(r"\b(\d[\d,.]*)\s*min\b", lambda m: f"{m.group(1)} minutes", said)


def fit(parts: Iterable[str]) -> str:
    """The sentences that pass the rules, up to the most one answer may have.

    ``speak`` refuses a whole answer that breaks a rule, and a tool that raises
    reaches him as an error; the broad look-ups build their answers from the
    game's own names and the plan's own words, which no one can vet in advance.
    So each sentence is judged alone and one that would break a rule is left
    out - never read out wrong, and never the whole answer lost with it.
    """
    kept: list[str] = []
    for part in parts:
        said = sentence(part)
        if not said or problems(said):
            continue
        if problems(" ".join(kept + [said])):
            continue
        kept.append(said)
        if len(kept) >= MOST_SENTENCES:
            break
    return " ".join(kept)


def coin_words(text: str) -> str:
    """Every "12g 34s 56c" in a sentence said as gold, rounded."""
    def spoken(match: re.Match[str]) -> str:
        g = match.group("g")
        s = match.group("s") or match.group("s2")
        c = match.group("c") or match.group("c2") or match.group("c3")
        if not (g or s or c):
            return match.group(0)
        copper = int((g or "0").replace(",", "")) * 10_000 + int(s or 0) * 100 + int(c or 0)
        return gold(copper)

    return COIN_IN_TEXT.sub(spoken, text)


def plain(text: str) -> str:
    """A screen's words made fit to hear: coin said as gold, codes taken out."""
    said = CHAT_LINK.sub("", str(text or ""))
    said = coin_words(said)
    said = re.sub(r"\s*·\s*", ", ", said)
    said = re.sub(r"\s{2,}", " ", said)
    said = re.sub(r"\s+([,.;])", r"\1", said)
    return said.strip(" ,;")


def listed(things: Sequence[str], *, most: int = MOST_LISTED, more: str = "more") -> str:
    """"A, B and C", or "A, B, C and 4 more" - never a longer list in one breath."""
    things = [t for t in things if t]
    if not things:
        return ""
    shown = list(things[:most])
    rest = len(things) - len(shown)
    if rest:
        return f"{', '.join(shown)} and {rest:,} {more}"
    if len(shown) == 1:
        return shown[0]
    return f"{', '.join(shown[:-1])} and {shown[-1]}"


def sentences(text: str) -> list[str]:
    """The sentences of a spoken answer, the way a listener counts them."""
    text = str(text or "").strip()
    if not text:
        return []
    return [s for s in _SENTENCE_END.split(text) if s.strip()]


def sentence(text: str) -> str:
    """One sentence: capitalised, ending in a full stop."""
    said = plain(text)
    if not said:
        return ""
    said = said[0].upper() + said[1:]
    return said if said[-1] in ".!?" else said + "."


def problems(spoken: str) -> list[str]:
    """Everything in a spoken answer that breaks the rules; empty when it is fine."""
    found: list[str] = []
    count = len(sentences(spoken))
    if count > MOST_SENTENCES:
        found.append(f"{count} sentences, more than {MOST_SENTENCES}")
    lowered = spoken.lower()
    for word in ENGINE_WORDS:
        if re.search(rf"(?<![\w]){re.escape(word)}(?![\w])", lowered):
            found.append(f"the engine word \"{word}\"")
    if CHAT_LINK.search(spoken):
        found.append("a chat code")
    if PATHLIKE.search(spoken):
        found.append("a file or a route")
    if re.search(r"\b\d[\d,]*g \d+s\b|\b\d+s \d+c\b", spoken):
        found.append("coin not said as gold")
    for said in sentences(spoken):
        # "a, b, c and d": three separating commas and an "and" is a fourth
        # thing.  A thousands comma ("3,000") has no space after it and is not one.
        if said.count(", ") >= MOST_LISTED and " and " in said:
            found.append(f"a list longer than {MOST_LISTED} in one sentence")
            break
    return found


def speak(parts: Iterable[str]) -> str:
    """Sentences joined into one spoken answer, checked against the rules.

    Empty parts are left out.  An answer that breaks a rule is refused here,
    where it is built, rather than read out wrong.
    """
    said = " ".join(s for s in (sentence(p) for p in parts) if s)
    wrong = problems(said)
    if wrong:
        raise NotSayable(f"not fit to be spoken ({'; '.join(wrong)}): {said}")
    return said


__all__ = ["speak", "fit", "chapter_words", "time_said", "sentence", "sentences", "plain", "listed", "gold",
           "exact_gold", "coin_words", "problems", "shown_of",
           "NotSayable", "MOST_SENTENCES", "MOST_LISTED", "ENGINE_WORDS"]
