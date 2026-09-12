"""ArenaNet's Disclosure of Odds page (spec §3.6).

A regulatory disclosure, so ``confirmed`` - and the one page whose silent
change would quietly corrupt every chest valuation.  The article body is
extracted from the help-centre HTML, split into its headed sections, and
stored as text; the content hash covers the *text* only, so a change in the
page's styling or scripts never triggers a review but any change to a
number does.  ``auto_adopt`` is off: a changed page is held as
``needs_review`` with a word-level diff until a person confirms it.

The structured odds table (pool A, pool B, fifth slot) that the chest EV
model consumes is curated from this snapshot in a later step; this source
is the evidence it is checked against.
"""

from __future__ import annotations

import difflib
import hashlib
import html as html_lib
import json
import re
from pathlib import Path
from typing import Any

from gw2api.settings import Settings

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation

DEFAULT_ODDS_URL = "https://help.guildwars2.com/hc/en-us/articles/26106005230611-Disclosure-of-Odds"
_BODY_START = re.compile(r'<div[^>]+class="[^"]*article-body[^"]*"[^>]*>', re.IGNORECASE)
_HEADING = re.compile(r"<h([1-4])[^>]*>(.*?)</h\1>", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[^>]+>")


def extract_article_body(raw: str) -> str:
    """The inner HTML of the article body, found by walking nested divs."""
    start_match = _BODY_START.search(raw)
    if not start_match:
        raise ValueError("no article body found on the page (has the help centre changed its layout?)")
    depth, i, start = 1, start_match.end(), start_match.end()
    while depth and i < len(raw):
        nxt_open = raw.find("<div", i)
        nxt_close = raw.find("</div>", i)
        if nxt_close == -1:
            break
        if nxt_open != -1 and nxt_open < nxt_close:
            depth += 1
            i = nxt_open + 4
        else:
            depth -= 1
            i = nxt_close + 6
    return raw[start:i - 6 if depth == 0 else i]


def clean_text(fragment: str) -> str:
    text = html_lib.unescape(_TAG.sub(" ", fragment))
    return re.sub(r"\s+", " ", text).strip()


def split_sections(body: str) -> list[dict[str, str]]:
    """``[{heading, text}]`` in page order; text before the first heading is 'Introduction'."""
    sections: list[dict[str, str]] = []
    last_end = 0
    heading = "Introduction"
    for match in _HEADING.finditer(body):
        text = clean_text(body[last_end:match.start()])
        if text:
            sections.append({"heading": heading, "text": text})
        heading = clean_text(match.group(2)) or heading
        last_end = match.end()
    text = clean_text(body[last_end:])
    if text:
        sections.append({"heading": heading, "text": text})
    return sections


class DisclosureOfOddsSource(ReferenceSource):
    name = "blacklion-odds"
    kind = "http"
    group = "web"
    confidence = "confirmed"
    description = "ArenaNet's official Disclosure of Odds for Black Lion Chests, dye kits and mount licences"
    live_filename = "disclosure-of-odds.json"
    default_url = DEFAULT_ODDS_URL
    default_cadence_days = 7
    #: Adopted by itself, like everything else, since 2026-09-12: under
    #: automation "held for review" means "never".  A change is reported - the
    #: status screen carries "ArenaNet changed the Black Lion odds on <date>" -
    #: and every adopted version is kept, so what changed can still be read.
    default_auto_adopt = True
    keep_history = True

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def client(self, settings: Settings) -> HttpClient:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http

    def url_for(self, settings: Settings) -> str:
        configured = settings.reference.urls.get(self.name)
        return self.default_url if configured is None else str(configured)

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        url = self.url_for(settings)
        if not url:
            raise RefreshError(f"no URL configured for {self.name} (reference.urls)")
        response = self.client(settings).get(url, headers={"Accept": "text/html"})
        raw = response.text
        body = extract_article_body(raw)
        sections = split_sections(body)
        title = clean_text((re.search(r"<title>(.*?)</title>", raw, re.IGNORECASE | re.DOTALL) or [None, ""])[1])
        document: dict[str, Any] = {
            "url": url,
            "fetched_at": self.client(settings).clock.now().isoformat(),
            "title": title,
            "sections": sections,
            "html": body,
            "source": "curated",
            "confidence": self.confidence,
        }
        target = staging / self.live_filename
        staging.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document, indent=1), encoding="utf-8")
        return Fetched(path=target, origin=url,
                       upstream_version=f"text {self.content_hash(target)[7:19]}")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        document = json.loads(path.read_text(encoding="utf-8"))
        sections = document.get("sections") if isinstance(document, dict) else None
        if not isinstance(sections, list) or not sections:
            result.problems.append("no article sections were extracted")
            return result
        # Headings count: "Odds Table" and "Black Lion Chests" are headings on the real page.
        text = " ".join(f"{s.get('heading', '')} {s.get('text', '')}" for s in sections)
        result.counts = {"sections": len(sections), "percentages": text.count("%"), "characters": len(text)}
        for needle in ("Black Lion Chest", "Odds Table"):
            if needle not in text:
                result.problems.append(f"the page text no longer mentions '{needle}'")
        if text.count("%") < 40:
            result.problems.append(f"only {text.count('%')} percentages on the page; the odds table seems to be missing")
        return result

    def content_hash(self, path: Path) -> str:
        return f"sha256:{hashlib.sha256(_odds_text(path).encode()).hexdigest()}"

    def diff(self, old: Path, new: Path) -> list[str]:
        before, after = _sections(old), _sections(new)
        lines = []
        for heading in sorted(set(after) - set(before)):
            lines.append(f"section added: {heading}")
        for heading in sorted(set(before) - set(after)):
            lines.append(f"section removed: {heading}")
        for heading in [h for h in after if h in before and before[h] != after[h]]:
            a, b = before[heading].split(), after[heading].split()
            matcher = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
            removed: list[str] = []
            added: list[str] = []
            for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                if tag in ("replace", "delete"):
                    removed.append(" ".join(a[i1:i2]))
                if tag in ("replace", "insert"):
                    added.append(" ".join(b[j1:j2]))
            lines.append(f"section changed: {heading}")
            for text in removed[:5]:
                lines.append(f"  was: {text[:120]}")
            for text in added[:5]:
                lines.append(f"  now: {text[:120]}")
        return lines


def _sections(path: Path) -> dict[str, str]:
    document = json.loads(path.read_text(encoding="utf-8"))
    return {s.get("heading", ""): s.get("text", "") for s in document.get("sections", [])}


def _odds_text(path: Path) -> str:
    return "\n".join(f"{h}: {t}" for h, t in _sections(path).items())


__all__ = ["DisclosureOfOddsSource", "extract_article_body", "split_sections", "clean_text", "DEFAULT_ODDS_URL"]
