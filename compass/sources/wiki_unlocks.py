"""What the game wants before it gives him a collection at all.

A collection ArenaNet flags ``RequiresUnlock`` is not on his account until he
has done whatever opens it, and the API never says what that is.  So a plan
that needs one says "not unlocked yet" and then, too often, "nothing on record
says what unlocks it" - which is Compass admitting it did not look.

The wiki says, in the collection's own Notes:

* *"To unlock this collection, you need to loot a victory chest from any of the
  available Raid encounters."* (Coalescence I: Unbridled - the one sentence of
  this kind already on his disk, and it got there because that page happened to
  be read for something else);
* *"Before unlocking, the achievement has the following instruction text: 'To
  Unlock, Complete Ad Infinitum III, then talk to Kelvei in the Fractals of the
  Mists.'  Actually, you need to craft Unbound (which requires completing Ad
  Infinitum III) and then talk to Kelvei to unlock the collection."* (Legendary
  Backpack: Ad Infinitum, behind which nineteen steps of that plan were sitting
  with nothing to do about it).

Measured on his own disk, 20 September: ArenaNet flags 365 of the 8,339
achievements ``RequiresUnlock``, and the wiki-acquisition dataset holds a Notes
section for exactly two pages.  So this reads the Notes of every one of them,
once, and keeps the page's own words; which sentence answers the question is
worked out at read time, so a better reading costs no request.

Nothing here runs on a clock of its own: a collection's page changes when the
game does, so it rides the game build like the rest of the wiki data.
"""

from __future__ import annotations

from ..everywhere import NOT_KNOWN_UNLOCK  # the words live in the one lookup (block 14, 4d)

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import urlencode

from gw2api.provenance import new_request_id
from gw2api.settings import Settings
from gw2api.storage import replace_patiently, write_json_atomically

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .arenanet import HEADER_KEY, read_header, read_rows
from .wiki import DEFAULT_WIKI_API
from .wiki_metas import flatten

FILENAME = "unlocks.jsonl"
PROGRESS_FILENAME = "progress.json"

#: The shape of a stored row.
RECORD_VERSION = "1"

#: How much of a page is kept.  The Notes of a collection are a paragraph.
MAX_PAGE = 6000

#: A sentence that answers "what opens this?" - and not merely one with the
#: word "unlock" in it.  Measured over all 365 pages on 2026-09-20: the loose
#: test kept sentences like "You do not have to craft the weapons yourself; you
#: only have to unlock the skins", which answers a different question.  These
#: are the shapes that answer this one.
UNLOCKING = ("to unlock", "is unlocked", "unlocked by", "unlocked after", "unlocked once",
             "unlocked when", "can be unlocked", "unlock the collection", "before unlocking",
             "unlock this collection")

#: How the wiki starts a sentence that corrects the game's own instruction text.
CORRECTS = ("actually,", "in fact,")

#: What the row says when the page does not say.  Never a guess: the honest
#: answer is that nobody has written it down (block 11, section 4b).
NOT_ON_THE_PAGE = NOT_KNOWN_UNLOCK     # one copy, the lookup's own (block 14, 4d)

#: A sentence ends at a full stop - or at the quotation mark after one, which
#: is how the wiki ends its quotation of the game's instruction text before it
#: corrects it ("... in the Fractals of the Mists." Actually, ...).
_SENTENCE = re.compile(r"(?<=[.!?\u201d\u2019\"'])\s+")
_NOTES = re.compile(r"==\s*Notes\s*==(.*?)(?=\n==[^=]|\Z)", re.S | re.I)
_LEAD = re.compile(r"\A(.*?)(?=\n==[^=]|\Z)", re.S)
#: The wiki's own words are often a quotation of the game's instruction text,
#: and the sentence that follows corrects it ("Actually, you need to ...").
#: Both are kept: he is the one who decides which to believe.
_HOW_LONG = 400


#: And what the sentence has to be about.  "you only have to unlock the skins"
#: matches "to unlock" and answers nothing about the collection, so a sentence
#: has to say which thing it is opening as well.
ABOUT_THE_THING = ("collection", "achievement")
STARTS_WITH = ("it is unlocked", "to unlock", "before unlocking", "unlocked by", "this is unlocked")


def _about_unlocking(sentence: str) -> bool:
    """Whether this sentence answers "what opens this?"."""
    said = (sentence or "").strip().lower()
    if not any(mark in said for mark in UNLOCKING):
        return False
    return (any(word in said for word in ABOUT_THE_THING)
            or said.startswith(STARTS_WITH))


@dataclass(frozen=True)
class Unlock:
    """What one collection's page says opens it."""

    page: str
    achievement_id: int | None = None
    says: str = ""

    @property
    def said(self) -> str:
        return self.says or NOT_ON_THE_PAGE

    @classmethod
    def read(cls, row: Mapping[str, Any]) -> "Unlock":
        notes = flatten(str(row.get("notes") or ""))
        lead = flatten(str(row.get("lead") or ""))
        said = ""
        for text in (notes, lead):
            found = [s.strip() for s in _SENTENCE.split(text) if _about_unlocking(s)]
            if not found:
                continue
            # Where the wiki quotes the game's own instruction text and then
            # corrects it - "Actually, you need to craft Unbound ... and then
            # talk to Kelvei" - the correction is the sentence a row wants: it
            # is what he does, and it does not drag a quotation full of colons
            # onto the line (block 11, section 5).
            better = [one for one in found if one.lower().startswith(CORRECTS)]
            said = " ".join(better or found)[:_HOW_LONG].strip()
            break
        got = row.get("achievement_id")
        return cls(page=str(row.get("page") or ""),
                   achievement_id=int(got) if got not in (None, "") else None,
                   says=said)


def load(reference_dir: str | Path) -> dict[str, Unlock]:
    """What unlocks each collection, by the collection's own name."""
    path = Path(reference_dir) / "wiki-unlocks" / FILENAME
    if not path.is_file():
        return {}
    found: dict[str, Unlock] = {}
    try:
        for row in read_rows(path):
            page = str(row.get("page") or "")
            if page:
                found[page] = Unlock.read(row)
    except (OSError, ValueError):
        return {}
    return found


def collections_that_need_unlocking(reference_dir: str | Path) -> dict[str, int]:
    """Every achievement ArenaNet flags RequiresUnlock: name -> id."""
    path = Path(reference_dir) / "api-achievements" / "achievements.jsonl"
    found: dict[str, int] = {}
    if not path.is_file():
        return found
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                row = row.get("data", row)
                if not isinstance(row, Mapping) or row.get("id") is None:
                    continue
                if "RequiresUnlock" not in (row.get("flags") or ()):
                    continue
                name = str(row.get("name") or "").strip()
                if name:
                    found[name] = int(row["id"])
    except OSError:
        return found
    return found


class WikiUnlocksSource(ReferenceSource):
    """What opens each collection the game keeps shut until something is done."""

    name = "wiki-unlocks"
    description = "what unlocks each collection ArenaNet flags as needing unlocking"
    provider = "GW2 Wiki"
    group = "web"
    confidence = "estimated"
    live_filename = FILENAME
    default_cadence_days = 7
    default_auto_adopt = True
    refresh_on_game_build = True

    def __init__(self, http: HttpClient | None = None, wanted: Any = None) -> None:
        self.http = http
        #: A callable or a mapping, so the list is read when the pull runs.
        self._wanted = wanted

    def pages_to_read(self, settings: Settings) -> dict[str, int]:
        if self._wanted is not None:
            found = self._wanted() if callable(self._wanted) else self._wanted
            return dict(found)
        return collections_that_need_unlocking(settings.reference.directory)

    def _api(self, settings: Settings) -> tuple[HttpClient, str]:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http, settings.reference.wiki_api_url or DEFAULT_WIKI_API

    def read_one(self, page: str, achievement_id: int, settings: Settings) -> dict[str, Any]:
        """One collection's page, stored as the wiki wrote it."""
        http, api = self._api(settings)
        got = http.get_json(f"{api}?" + urlencode({"action": "parse", "page": page,
                                                   "prop": "wikitext", "format": "json",
                                                   "formatversion": "2"}))
        found = ((got or {}).get("parse") or {}).get("wikitext") or ""
        if isinstance(found, Mapping):
            found = found.get("*") or ""
        text = str(found)[:MAX_PAGE]
        lead = _LEAD.search(text)
        notes = _NOTES.search(text)
        return {"page": page, "achievement_id": int(achievement_id),
                "lead": lead.group(1).strip() if lead else "",
                "notes": notes.group(1).strip() if notes else "",
                "record_version": RECORD_VERSION}

    def seed_from(self, settings: Settings) -> dict[str, Any]:
        live = Path(settings.reference.directory) / self.name / self.live_filename
        if not live.is_file():
            return {}
        found: dict[str, Any] = {}
        try:
            for row in read_rows(live):
                page = str(row.get("page") or "")
                if page and str(row.get("record_version") or "") == RECORD_VERSION:
                    found[page] = {k: row.get(k) for k in
                                   ("page", "achievement_id", "lead", "notes", "record_version")}
        except (OSError, ValueError):
            return {}
        return found

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        """Every collection that needs unlocking, resumable and seeded."""
        staging.mkdir(parents=True, exist_ok=True)
        progress_path = staging / PROGRESS_FILENAME
        progress: dict[str, Any] = {}
        if progress_path.is_file():
            try:
                progress = json.loads(progress_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                progress = {}
        if not progress:
            progress = {"request_id": new_request_id(), "done": self.seed_from(settings)}
        request_id = progress.setdefault("request_id", new_request_id())
        done: dict[str, Any] = progress.setdefault("done", {})

        wanted = self.pages_to_read(settings)
        http, api = self._api(settings)
        asked = 0
        for page, achievement_id in sorted(wanted.items()):
            if page in done:
                continue
            try:
                done[page] = self.read_one(page, achievement_id, settings)
            except Exception as exc:                 # noqa: BLE001 - keep what is read
                write_json_atomically(progress_path, progress)
                raise RefreshError(
                    f"wiki unlocks: '{page}' failed ({exc}); everything already read is kept "
                    f"and the next run carries on from here") from exc
            asked += 1
            if asked % 20 == 0:
                write_json_atomically(progress_path, progress)
        write_json_atomically(progress_path, progress)

        target = staging / FILENAME
        observed = http.clock.now().isoformat()
        rows = [row for row in done.values() if row.get("page")]
        header = {HEADER_KEY: {
            "endpoint": "MediaWiki parse", "api_url": api, "fetched_at": observed,
            "request_id": request_id, "requested": len(wanted), "returned": len(rows),
            "missing_ids": sorted(str(r.get("page")) for r in rows if not Unlock.read(r).says),
            "invalid_ids": [], "asked_this_run": asked, "record_version": RECORD_VERSION,
        }}
        tmp = target.with_suffix(target.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header) + "\n")
            for row in sorted(rows, key=lambda r: str(r.get("page"))):
                out.write(json.dumps({**row, "pulled_at": observed, "api_url": api,
                                      "request_id": request_id, "source": "gw2_wiki",
                                      "confidence": self.confidence}) + "\n")
        replace_patiently(tmp, target)
        return Fetched(path=target, origin=f"{api} parse",
                       upstream_version=f"{len(rows):,} collections")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        try:
            read_header(path)
        except (ValueError, json.JSONDecodeError) as exc:
            result.problems.append(f"not a Compass dataset file: {exc}")
            return result
        collections = with_a_sentence = 0
        for row in read_rows(path):
            if not row.get("page"):
                continue
            collections += 1
            if Unlock.read(row).says:
                with_a_sentence += 1
        result.counts = {"collections": collections, "with_a_sentence": with_a_sentence}
        return result


__all__ = ["WikiUnlocksSource", "Unlock", "load", "collections_that_need_unlocking",
           "FILENAME", "RECORD_VERSION", "NOT_ON_THE_PAGE", "UNLOCKING"]
