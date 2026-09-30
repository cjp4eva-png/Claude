"""The game's servers first, Compass second (phone 1, section 1).

His words, 27 September: "it should actually fetch the api first and then
compass for anything it cant get from the api".  So every fact about his account
a question needs is asked of ArenaNet's own servers at the moment of the
question, with his key, and only when they fail - an error, no answer within a
few seconds, the question budget spent - is it answered from the newest record
Compass keeps of the same address.  The answer always says which it was:

* "from the game's servers at 22:31";
* "from Compass's record of 22:05, 26 minutes old" - with why the servers were
  not used.

Never a blank and never silent: an address Compass keeps no record of says so.

The key.  It comes from Compass's own settings loader (``settings.api_key``) and
goes only into the Authorization header of a request to the game.  It is never
returned, never logged and never written: ``/v2/tokeninfo`` answers with the key
itself in its ``id`` field, so that field is taken out; any string that carries
the key anywhere in an answer is replaced; ``/v2/createsubtoken`` - which makes a
new key rather than reading anything - is refused outright, and so is a caller's
own ``access_token``.

The budget.  ArenaNet limits requests per IP address and the recorder spends the
same key from the same PC, so a question process keeps a small bucket of its own
(``QUESTION_BUDGET``), well under the documented limit, and a question that would
wait longer than a moment for it is answered from the record instead.

RECORDED mode (``GameServers(mode="recorded")``, and whenever there is no key):
the same questions answered from the recorder's own records of the same
addresses - the account and holdings records, the trading post record - so
every truth of the build runs with ``api_key`` null, on his real data.
"""

from __future__ import annotations

import datetime as _dt
import re
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

#: How long one request to the game may take before the question is answered
#: from the record.  A voice waits for the answer; the recorder's own reads keep
#: the thirty seconds the API sometimes needs.
TIMEOUT_SECONDS = 6.0

#: The question process's own share of the key.  ArenaNet documents a burst of
#: 300 requests refilling at 5 a second, per IP address and not per key (the
#: wiki's API:Best_practices page, "Rate Limit", read 27 September 2026;
#: gw2api.ratelimit keeps the recorder to it).  Questions keep to about an
#: eighth of the burst and a tenth of the refill - enough for one question that
#: reads every character's story steps (29 requests) - so the recorder's sweeps
#: never meet a question's 429 and a question never waits behind a sweep.
QUESTION_BURST = 40
QUESTION_REFILL_PER_SECOND = 0.5
#: How long a question waits for a token before it answers from the record.
QUESTION_WAIT_SECONDS = 2.0

API_BASE = "https://api.guildwars2.com"

#: Every address in the API's own list (https://api.guildwars2.com/v2.json, read
#: 27 September 2026, 184 routes) that needs a key: 77 of them.  The trading
#: post's four lists sit under ``commerce/transactions`` and are named by the
#: API's page for it, not by the list, so they are added below it.
KEYED_ADDRESSES: tuple[str, ...] = (
    "account", "account/achievements", "account/bank", "account/buildstorage", "account/dailycrafting",
    "account/dungeons", "account/dyes", "account/emotes", "account/finishers", "account/gliders",
    "account/home/cats", "account/home/nodes", "account/homestead/decorations", "account/homestead/glyphs",
    "account/inventory", "account/jadebots", "account/legendaryarmory", "account/luck", "account/mail",
    "account/mailcarriers", "account/mapchests", "account/masteries", "account/mastery/points",
    "account/materials", "account/minis", "account/mounts/skins", "account/mounts/types", "account/novelties",
    "account/outfits", "account/progression", "account/pvp/heroes", "account/raids", "account/recipes",
    "account/skiffs", "account/skins", "account/titles", "account/wallet", "account/wizardsvault/daily",
    "account/wizardsvault/listings", "account/wizardsvault/special", "account/wizardsvault/weekly",
    "account/worldbosses", "account/wvw",
    "characters", "characters/:id/backstory", "characters/:id/buildtabs", "characters/:id/buildtabs/active",
    "characters/:id/core", "characters/:id/crafting", "characters/:id/dungeons", "characters/:id/equipment",
    "characters/:id/equipmenttabs", "characters/:id/equipmenttabs/active", "characters/:id/heropoints",
    "characters/:id/inventory", "characters/:id/quests", "characters/:id/recipes", "characters/:id/sab",
    "characters/:id/skills", "characters/:id/specializations", "characters/:id/training",
    "commerce/delivery", "commerce/transactions", "createsubtoken",
    "guild/:id", "guild/:id/log", "guild/:id/members", "guild/:id/ranks", "guild/:id/stash",
    "guild/:id/storage", "guild/:id/teams", "guild/:id/treasury", "guild/:id/upgrades",
    "pvp/games", "pvp/standings", "pvp/stats", "tokeninfo",
)

#: The trading post's own lists, under commerce/transactions.
TRADING_POST_LISTS: tuple[str, ...] = (
    "commerce/transactions/current/buys", "commerce/transactions/current/sells",
    "commerce/transactions/history/buys", "commerce/transactions/history/sells",
)

#: One character whole: ``/v2/characters/:id``.  The API's list names only
#: ``/v2/characters`` (by name, or ``?ids=``) and the sub-addresses, but the
#: address answers - it is how every character record Compass keeps was read.
ONE_CHARACTER = "characters/:id"

#: Every address shape an answer is matched to.
TEMPLATES: tuple[str, ...] = KEYED_ADDRESSES + TRADING_POST_LISTS + (ONE_CHARACTER,)

#: The API marks these two not active: they answer nothing today.
NOT_ACTIVE: tuple[str, ...] = ("account/mail", "characters/:id/dungeons")

#: Never asked, whatever the question: it makes a key instead of reading anything.
NEVER_ASKED: tuple[str, ...] = ("createsubtoken",)

#: Parameters a question may never pass on: a key of its own.
REFUSED_PARAMETERS: tuple[str, ...] = ("access_token",)

#: What an answer says in place of the key, should the key ever be in one.
KEY_WORDS = "(the key is never shown)"

_SEGMENT = re.compile(r"^[^/?#\\]+$")


def _utcnow() -> _dt.datetime:
    return _dt.datetime.now(tz=_dt.timezone.utc)


def _parse(stamp: Any) -> _dt.datetime | None:
    try:
        taken = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return taken if taken.tzinfo else taken.replace(tzinfo=_dt.timezone.utc)


def clock_words(stamp: Any) -> str:
    """"22:31" on his own clock, or "at a time not recorded"."""
    from gw2api.clock import local_clock

    said = local_clock(stamp) if stamp else ""
    return said or "a time not recorded"


def age_words(minutes: float | None) -> str:
    """"26 minutes old", "3 hours old", "2 days old" - said, not printed.  The minutes rounded DOWN, as the
    windows round them ("4 minutes old" until 5:00; block 36, section 4), through the one floor."""
    from ..words import whole_minutes

    if minutes is None:
        return "of an age not recorded"
    if minutes < 2:
        return "a minute old"
    if minutes < 90:
        return f"{whole_minutes(minutes)} minutes old"
    hours = minutes / 60
    if hours < 36:
        return f"{round(hours)} hours old"
    return f"{round(hours / 24)} days old"


# ------------------------------------------------------------------ addresses --

def split_address(text: str) -> tuple[str, dict[str, str]]:
    """``/v2/account/wallet?ids=1``, ``v2/account/wallet`` or a whole URL, as
    ``("account/wallet", {"ids": "1"})``.  Refuses anything that is not a /v2 path."""
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("say which address of the game's API to read, e.g. account/wallet")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme or parsed.netloc:
        if parsed.netloc.lower() not in ("api.guildwars2.com",):
            raise ValueError("only the game's own API (api.guildwars2.com) is read")
    path = urllib.parse.unquote(parsed.path).strip().strip("/")
    for prefix in ("v2/", "api/v2/"):
        if path.lower().startswith(prefix):
            path = path[len(prefix):]
    if path.lower() in ("v2", "api/v2"):
        path = ""
    segments = [s for s in path.split("/") if s != ""]
    if not segments or any(s in (".", "..") or not _SEGMENT.match(s) for s in segments):
        raise ValueError(f"not an address of the game's API: {text}")
    params = {k: v[-1] for k, v in urllib.parse.parse_qs(parsed.query, keep_blank_values=False).items()}
    return "/".join(segments), params


def template_of(path: str) -> str:
    """The API list's own name for a concrete address: ``characters/Remamis/quests``
    is ``characters/:id/quests``; ``guild/<id>/log`` is ``guild/:id/log``."""
    parts = path.split("/")
    for template in TEMPLATES:
        wanted = template.split("/")
        if len(wanted) != len(parts):
            continue
        if all(w == ":id" or w == p.lower() for w, p in zip(wanted, parts)):
            return template
    return path.lower()


def needs_key(path: str) -> bool:
    from gw2api.client import needs_auth

    return needs_auth(path) or template_of(path) in KEYED_ADDRESSES


# ------------------------------------------------------------------- the key --

def key_parts(key: str | None) -> tuple[str, ...]:
    """The key, and each of its two halves.

    A key is two ids joined (36 characters each); /v2/tokeninfo's ``id`` is the
    first half (the wiki's API:2/tokeninfo page), so half a key is still a secret.
    """
    if not key:
        return ()
    parts = [key]
    if len(key) >= 64:
        parts.extend((key[:36], key[-36:]))
    return tuple(p for p in parts if len(p) >= 20)


def scrub(value: Any, key: str | None) -> Any:
    """The answer with the key - or either half of it - taken out wherever it is, however deep."""
    parts = key_parts(key)
    if not parts:
        return value
    if isinstance(value, str):
        for part in parts:
            if part in value:
                value = value.replace(part, KEY_WORDS)
        return value
    if isinstance(value, Mapping):
        return {scrub(k, key): scrub(v, key) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(v, key) for v in value]
    return value


def without_the_key(path: str, value: Any, key: str | None) -> Any:
    """What an address answered, fit to leave this computer."""
    if template_of(path) == "tokeninfo" and isinstance(value, Mapping):
        # /v2/tokeninfo's "id" IS the key (the wiki's API:2/tokeninfo page).
        value = {k: v for k, v in value.items() if k != "id"}
    return scrub(value, key)


# ------------------------------------------------------------------ readings --

@dataclass
class Reading:
    """One address, read: what it said, where from, and how old it is."""

    address: str                      # the concrete path, e.g. characters/Remamis/quests
    template: str                     # the API list's name for it, e.g. characters/:id/quests
    value: Any = None
    #: "servers" (the game answered now), "record" (Compass's newest record), or
    #: "none" (neither could say).
    source: str = "none"
    at: str = ""                      # when the servers answered, or when the record was taken
    age_minutes: float | None = None
    why_not_live: str = ""            # empty when the servers answered
    seconds: float = 0.0              # how long the reading took
    record_file: str = ""             # the record it came from, for the rows (never spoken)
    problem: str = ""                 # why neither could say

    @property
    def found(self) -> bool:
        return self.source in ("servers", "record", "list")

    @property
    def words(self) -> str:
        """Where the answer came from and how old it is, for a sentence."""
        if self.source == "servers":
            return f"from the game's servers at {clock_words(self.at)}"
        if self.source == "record":
            return f"from Compass's record of {clock_words(self.at)}, {age_words(self.age_minutes)}"
        if self.source == "list":
            taken = _parse(self.at)
            day = taken.astimezone().strftime("%d %B").lstrip("0") if taken else "a day not recorded"
            return f"from Compass's copy of the game's own list, read {day}"
        return "from nowhere: " + (self.problem or "neither the game's servers nor Compass's records could say")

    @property
    def rows(self) -> int:
        if isinstance(self.value, list):
            return len(self.value)
        if isinstance(self.value, Mapping):
            return 1
        return 0 if self.value is None else 1

    def stamp(self) -> dict[str, Any]:
        """The fields every answer built on this reading carries in its "read"."""
        return {"address": "/v2/" + self.address, "from": self.source, "at": self.at,
                "said": self.words, "age_minutes": None if self.age_minutes is None else round(self.age_minutes, 1),
                "why_not_the_servers": self.why_not_live, "seconds": round(self.seconds, 3)}


# ----------------------------------------------------- the game's own lists --

#: The game's public lists Compass keeps a copy of under its reference folder: an
#: address the servers cannot answer, and that is not about his account, is answered
#: from that copy - never "Compass keeps no record" while the list is on his disk.
PUBLIC_LISTS: dict[str, tuple[str, str]] = {
    "items": ("api-items", "items.jsonl"), "recipes": ("api-recipes", "recipes.jsonl"),
    "skins": ("api-skins", "skins.jsonl"), "achievements": ("api-achievements", "achievements.jsonl"),
    "achievements/categories": ("api-achievement-categories", "achievements-categories.jsonl"),
    "achievements/groups": ("api-achievement-groups", "achievements-groups.jsonl"),
    "currencies": ("api-currencies", "currencies.jsonl"), "maps": ("api-maps", "maps.jsonl"),
    "masteries": ("api-masteries", "masteries.jsonl"), "minis": ("api-minis", "minis.jsonl"),
    "outfits": ("api-outfits", "outfits.jsonl"), "gliders": ("api-gliders", "gliders.jsonl"),
    "mailcarriers": ("api-mailcarriers", "mailcarriers.jsonl"), "finishers": ("api-finishers", "finishers.jsonl"),
    "novelties": ("api-novelties", "novelties.jsonl"), "titles": ("api-titles", "titles.jsonl"),
    "mounts/types": ("api-mount-types", "mounts-types.jsonl"), "mounts/skins": ("api-mount-skins", "mounts-skins.jsonl"),
    "stories": ("api-stories", "stories.jsonl"), "stories/seasons": ("api-story-seasons", "stories-seasons.jsonl"),
    "quests": ("api-quests", "quests.jsonl"), "worldbosses": ("api-worldbosses", "worldbosses.jsonl"),
    "mapchests": ("api-mapchests", "mapchests.jsonl"), "raids": ("api-raids", "raids.jsonl"),
    "dungeons": ("api-dungeons", "dungeons.jsonl"), "professions": ("api-professions", "professions.jsonl"),
    "specializations": ("api-specializations", "specializations.jsonl"), "traits": ("api-traits", "traits.jsonl"),
    "skills": ("api-skills", "skills.jsonl"), "itemstats": ("api-itemstats", "itemstats.jsonl"),
    "colors": ("api-colors", "colors.jsonl"), "legendaryarmory": ("api-legendaryarmory", "legendaryarmory.jsonl"),
    "materials": ("api-materials", "materials.jsonl"), "dailycrafting": ("api-dailycrafting", "dailycrafting.jsonl"),
    "emotes": ("api-emotes", "emotes.jsonl"), "jadebots": ("api-jadebots", "jadebots.jsonl"),
    "skiffs": ("api-skiffs", "skiffs.jsonl"), "pvp/heroes": ("api-pvp-heroes", "pvp-heroes.jsonl"),
    "home/cats": ("api-home-cats", "home-cats.jsonl"), "home/nodes": ("api-home-nodes", "home-nodes.jsonl"),
    "homestead/decorations": ("api-homestead-decorations", "homestead-decorations.jsonl"),
    "homestead/glyphs": ("api-homestead-glyphs", "homestead-glyphs.jsonl"),
    "wizardsvault/listings": ("api-wizardsvault-listings", "wizardsvault-listings.jsonl"),
    "wizardsvault/objectives": ("api-wizardsvault-objectives", "wizardsvault-objectives.jsonl"),
}

#: The fields Compass adds to every row it keeps, taken off before a row is answered.
_PROVENANCE = ("observed_at", "game_build", "schema_version", "source", "confidence", "request_id", "endpoint")


class GameLists:
    """Compass's copy of the game's public lists (reference/api-*), each read once when asked."""

    def __init__(self, reference_directory: str | Path | None) -> None:
        self.root = Path(reference_directory) if reference_directory else None
        self._lists: dict[str, tuple[dict[str, Any], str]] = {}
        self._lock = threading.Lock()

    def _list(self, name: str) -> tuple[dict[str, Any], str]:
        with self._lock:
            held = self._lists.get(name)
        if held is not None:
            return held
        rows: dict[str, Any] = {}
        at = ""
        folder, file = PUBLIC_LISTS[name]
        path = (self.root / folder / file) if self.root else None
        if path is not None and path.is_file():
            from ..sources.arenanet import read_rows

            try:
                for row in read_rows(path):
                    if isinstance(row, dict) and row.get("id") is not None:
                        at = max(at, str(row.get("observed_at") or ""))
                        rows[str(row["id"])] = {k: v for k, v in row.items()
                                                if k not in _PROVENANCE and not str(k).startswith("_")}
            except (OSError, ValueError):
                rows = {}
        with self._lock:
            self._lists[name] = (rows, at)
        return rows, at

    def read(self, path: str, params: Mapping[str, str], now: Callable[[], _dt.datetime]) -> Reading | None:
        """The address from the copy, or None when the copy holds no such list."""
        parts = path.split("/")
        name, rest = "", []
        for size in (2, 1):
            candidate = "/".join(parts[:size]).lower()
            if candidate in PUBLIC_LISTS and len(parts) <= size + 1:
                name, rest = candidate, parts[size:]
                break
        if not name:
            return None
        rows, at = self._list(name)
        if not rows:
            return None
        wanted = [w.strip() for w in str(params.get("ids") or "").split(",") if w.strip()]
        if rest:
            value = rows.get(rest[0])
        elif wanted == ["all"]:
            value = list(rows.values())
        elif wanted:
            value = [rows[w] for w in wanted if w in rows]
        else:
            value = [row.get("id") for row in rows.values()]
        reading = Reading(address=path, template=name, value=value, source="list", at=at)
        taken = _parse(at)
        if taken is not None:
            reading.age_minutes = max(0.0, (now() - taken).total_seconds() / 60)
        if value is None:
            reading.source, reading.problem = "none", f"the game's list of {name} has no {rest[0]}"
        return reading


# --------------------------------------------------------------- the records --

class Records:
    """Compass's newest record of every keyed address, read from the archive only.

    The recorder writes three kinds of record about the account: the holdings
    record (every 10 minutes: materials, bank, shared slots, each character's
    bags) with its account part (the characters, what they wear, the wallet), the
    whole account record (every 30 minutes: everything else the game says about
    him), and the trading post record (every 6 minutes).  A record that did not
    ask about an area says nothing about it, so the newest record that DID read
    the area is the one that answers.  Nothing here writes anything.
    """

    #: How many records of a kind are looked back through for an area.
    LOOK_BACK = 60

    def __init__(self, archive_directory: str | Path, *, now: Callable[[], _dt.datetime] = _utcnow) -> None:
        self.root = Path(archive_directory) / "market"
        self.now = now
        self._lock = threading.Lock()
        self._rows: dict[str, tuple[tuple[int, int], dict[str, Any], list[dict[str, Any]]]] = {}
        self._ledger: tuple[Any, Any] | None = None

    # -- files ---------------------------------------------------------------------

    def _files(self, kind: str) -> list[Path]:
        from ..shared import whole_files

        folder = self.root / kind
        if not folder.is_dir():
            return []
        return list(whole_files(folder))

    def _read(self, path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        from ..archive import iter_snapshot

        key = str(path)
        try:
            stat = path.stat()
            mark = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            return {}, []
        with self._lock:
            kept = self._rows.get(key)
            if kept is not None and kept[0] == mark:
                return kept[1], kept[2]
        try:
            header, rows, _ = iter_snapshot(path)
            rows = [r for r in rows if isinstance(r, dict)]
        except (OSError, ValueError):
            return {}, []
        with self._lock:
            if len(self._rows) > 400:
                self._rows.clear()
            self._rows[key] = (mark, dict(header or {}), rows)
        return dict(header or {}), rows

    def newest(self, kinds: Sequence[str], area: str,
               *, rows_of: Callable[[list[dict[str, Any]]], Any]) -> tuple[Any, str, str, str] | None:
        """``(value, taken_at, file, problem)`` from the newest record of any of
        ``kinds`` that read ``area``; the problem is the game's refusal when the
        newest read of it failed."""
        candidates: list[tuple[str, Path]] = []
        for kind in kinds:
            for path in self._files(kind)[-self.LOOK_BACK:]:
                candidates.append((path.parent.name + "/" + path.name, path))
        candidates.sort(key=lambda pair: pair[0], reverse=True)
        refused = ""
        for _, path in candidates:
            header, rows = self._read(path)
            said = next((r for r in rows if r.get("kind") == "area" and str(r.get("area")) == area), None)
            if said is None:
                continue
            if not said.get("observed"):
                refused = refused or str(said.get("error") or "the game refused it")
                continue
            return rows_of(rows), str(header.get("started_at") or ""), str(path), refused
        if refused:
            return None, "", "", refused
        return None

    def ledger(self) -> Any:
        """Every trade the trading post record has kept, read once and again when it grows."""
        from ..transactions import Ledger

        files = self._files("transactions")
        mark = (len(files), str(files[-1]) if files else "")
        with self._lock:
            if self._ledger is not None and self._ledger[0] == mark:
                return self._ledger[1]
        ledger = Ledger.load(str(self.root.parent))
        with self._lock:
            self._ledger = (mark, ledger)
        return ledger

    # -- one address -----------------------------------------------------------------

    def read(self, path: str, params: Mapping[str, str] | None = None) -> Reading:
        started = time.perf_counter()
        template = template_of(path)
        reading = Reading(address=path, template=template)
        try:
            found = self._answer(path, template, dict(params or {}))
        except _NotKept as exc:
            reading.problem = str(exc)
            found = None
        if found is not None:
            value, at, file, problem = found
            if value is None and problem:
                reading.problem = f"Compass's newest record of it says the game refused it: {problem}"
            elif value is None:
                reading.problem = reading.problem or "Compass's records hold no reading of it yet"
            else:
                reading.value, reading.at, reading.record_file = value, at, file
                reading.source = "record"
                taken = _parse(at)
                if taken is not None:
                    reading.age_minutes = max(0.0, (self.now() - taken).total_seconds() / 60)
        elif not reading.problem:
            kept = template in RECORDED or template.startswith("commerce/transactions")
            reading.problem = ("Compass's records hold no reading of it yet" if kept
                               else f"Compass keeps no record of /v2/{path}")
        reading.seconds = time.perf_counter() - started
        return reading

    def _answer(self, path: str, template: str, params: dict[str, str]) -> tuple[Any, str, str, str] | None:
        parts = path.split("/")
        if template in NOT_ACTIVE:
            raise _NotKept("the game itself lists this address as not active; it answers nothing")
        if template in NEVER_ASKED:
            raise _NotKept("this address makes a new key rather than reading anything, so it is never asked")
        rule = RECORDED.get(template)
        if rule is None:
            if template.startswith("commerce/transactions/history/"):
                return self._history(template)
            if template == "commerce/transactions":
                return ["current", "history"], _utcnow().isoformat(), "", ""
            if template in ("commerce/transactions/current", "commerce/transactions/history"):
                return ["buys", "sells"], _utcnow().isoformat(), "", ""
            return None
        kinds, area, build = rule
        character = parts[1] if template.startswith("characters/:id") else ""
        guild = parts[1] if template.startswith("guild/:id") else ""
        area = area.format(character=character, guild=guild)

        def rows_of(rows: list[dict[str, Any]]) -> Any:
            return build(rows, character=character, guild=guild, params=params)

        found = self.newest(kinds, area, rows_of=rows_of)
        if found is not None and found[0] is None and not found[3] and (character or guild):
            name = character or guild
            raise _NotKept(f"Compass's newest record of it holds no {'character' if character else 'guild'} "
                           f"called {name}")
        return found

    def _history(self, template: str) -> tuple[Any, str, str, str] | None:
        """His finished trades as the game lists them, from every one Compass has kept."""
        kind = "history_buy" if template.endswith("buys") else "history_sell"
        ledger = self.ledger()
        rows = [_trade(t) for trades in ledger.history.values() for t in trades
                if t.kind == kind and t.source == "api"]
        if not rows and not ledger.loaded:
            return None
        rows.sort(key=lambda r: str(r.get("purchased") or r.get("created") or ""), reverse=True)
        return rows, str(ledger.current_at or ""), "trading post record", ""


class _NotKept(Exception):
    """An address Compass cannot answer from its records, and why."""


def _trade(t: Any) -> dict[str, Any]:
    """One kept trade in the game's own words (its id stays out, as on every screen)."""
    return {"item_id": t.item_id, "price": t.unit_price, "quantity": t.quantity,
            "created": t.created.isoformat() if t.created else "",
            "purchased": t.at.isoformat() if t.at else ""}


# How each keyed address is answered from the records: the record kinds to look
# in, the area row that says it was read, and how its rows become the answer.

def _value(kind: str) -> Callable[..., Any]:
    def build(rows: list[dict[str, Any]], **_: Any) -> Any:
        row = next((r for r in rows if r.get("kind") == kind), None)
        return None if row is None else row.get("value")
    return build


def _ids_filtered(kind: str) -> Callable[..., Any]:
    """An answer that is a list of objects with ids, cut to ``ids=`` when asked."""
    def build(rows: list[dict[str, Any]], *, params: Mapping[str, str], **_: Any) -> Any:
        value = _value(kind)(rows)
        wanted = {w.strip() for w in str(params.get("ids") or params.get("id") or "").split(",") if w.strip()}
        if not wanted or not isinstance(value, list):
            return value
        return [v for v in value if isinstance(v, Mapping) and str(v.get("id")) in wanted]
    return build


def _slots(location: str) -> Callable[..., Any]:
    """The holdings record's rows of one place, as the game's slots: id and count."""
    def build(rows: list[dict[str, Any]], *, character: str = "", **_: Any) -> Any:
        found = []
        for r in rows:
            if r.get("kind") not in (None, "holding") or r.get("item_id") is None:
                continue
            if str(r.get("location") or "") != location:
                continue
            if location == "character" and str(r.get("character") or "") != character:
                continue
            slot = {"id": r.get("item_id"), "count": r.get("count")}
            for extra in ("binding", "bound_to"):
                if r.get(extra):
                    slot[extra] = r[extra]
            found.append(slot)
        return found
    return build


def _armory(rows: list[dict[str, Any]], **_: Any) -> Any:
    return [{"id": r.get("item_id"), "count": r.get("count")} for r in rows if r.get("kind") == "armory"]


def _mastery_points(rows: list[dict[str, Any]], **_: Any) -> Any:
    row = next((r for r in rows if r.get("kind") == "mastery_points"), None)
    return None if row is None else {"totals": row.get("totals"), "unlocked": row.get("unlocked")}


def _vault_listings(rows: list[dict[str, Any]], **_: Any) -> Any:
    return [{k: v for k, v in r.items() if k != "kind"} for r in rows if r.get("kind") == "wizardsvault_listing"]


def _character_names(rows: list[dict[str, Any]], *, params: Mapping[str, str] | None = None, **_: Any) -> Any:
    """``/v2/characters``: the names; with ``ids=all`` (or names), each character's
    summary and what it wears, from the fast read that asks exactly that."""
    said = next((r for r in rows if r.get("kind") == "area" and r.get("area") == "characters"), None)
    names = said.get("names") if said else None
    if not isinstance(names, list):
        names = sorted({str(r.get("name")) for r in rows if r.get("kind") in ("character", "character_record")})
    names = [str(n) for n in names]
    wanted = str((params or {}).get("ids") or "").strip()
    if not wanted:
        return names
    chosen = set(names) if wanted == "all" else {w.strip() for w in wanted.split(",") if w.strip()}
    worn: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        if r.get("kind") == "equipped":
            worn.setdefault(str(r.get("character")), []).append(
                {"id": r.get("item_id"), "slot": r.get("slot"), "location": r.get("location"),
                 "upgrades": r.get("upgrades") or [], "infusions": r.get("infusions") or [],
                 "count": r.get("count")})
    found = []
    for r in rows:
        if r.get("kind") != "character" or str(r.get("name")) not in chosen:
            continue
        found.append({"name": r.get("name"), "level": r.get("level"), "profession": r.get("profession"),
                      "race": r.get("race"), "age": r.get("age_seconds"), "last_modified": r.get("last_modified"),
                      "crafting": r.get("crafting") or [], "equipment": worn.get(str(r.get("name")), [])})
    return found


def _one_character(kind: str) -> Callable[..., Any]:
    def build(rows: list[dict[str, Any]], *, character: str, **_: Any) -> Any:
        row = next((r for r in rows if r.get("kind") == kind and str(r.get("name")) == character), None)
        return None if row is None else row.get("value")
    return build


#: What each character sub-address answers, out of the whole character record
#: (the game's own /v2/characters/:id carries every one of them).
CORE_FIELDS = ("name", "race", "gender", "profession", "level", "guild", "age", "last_modified", "created",
               "deaths", "title", "flags")


def _character_part(part: str) -> Callable[..., Any]:
    def build(rows: list[dict[str, Any]], *, character: str, **_: Any) -> Any:
        whole = _one_character("character_record")(rows, character=character)
        if not isinstance(whole, Mapping):
            return None
        if part == "core":
            return {k: whole.get(k) for k in CORE_FIELDS if k in whole}
        if part == "backstory":
            return {"backstory": whole.get("backstory")}
        if part == "buildtabs":
            return whole.get("build_tabs")
        if part == "buildtabs/active":
            return next((t for t in whole.get("build_tabs") or () if t.get("is_active")), None)
        if part == "crafting":
            return {"crafting": whole.get("crafting")}
        if part == "equipment":
            return {"equipment": whole.get("equipment")}
        if part == "equipmenttabs":
            return whole.get("equipment_tabs")
        if part == "equipmenttabs/active":
            return next((t for t in whole.get("equipment_tabs") or () if t.get("is_active")), None)
        if part == "inventory":
            return {"bags": whole.get("bags")}
        if part == "recipes":
            return {"recipes": whole.get("recipes")}
        if part == "training":
            return {"training": whole.get("training")}
        tab = next((t for t in whole.get("build_tabs") or () if t.get("is_active")), None) or {}
        build_of_tab = tab.get("build") or {}
        if part == "skills":
            return {"pve": build_of_tab.get("skills"), "wvw": build_of_tab.get("skills"),
                    "pvp": build_of_tab.get("skills"), "aquatic": build_of_tab.get("aquatic_skills")}
        if part == "specializations":
            return {"specializations": {"pve": build_of_tab.get("specializations")}}
        return None
    return build


def _guild(rows: list[dict[str, Any]], *, guild: str, **_: Any) -> Any:
    row = next((r for r in rows if r.get("kind") == "guild" and str(r.get("id")).lower() == guild.lower()), None)
    return None if row is None else row.get("value")


def _pvp_games(rows: list[dict[str, Any]], *, params: Mapping[str, str], **_: Any) -> Any:
    games = [r.get("value") for r in rows if r.get("kind") == "pvp_game" and isinstance(r.get("value"), Mapping)]
    wanted = {w.strip() for w in str(params.get("ids") or "").split(",") if w.strip()}
    if params.get("ids") == "all" or wanted == {"all"}:
        return games
    if wanted:
        return [g for g in games if str(g.get("id")) in wanted]
    return [g.get("id") for g in games]


def _delivery(rows: list[dict[str, Any]], **_: Any) -> Any:
    kept = _value("delivery")(rows)
    if kept is not None:
        return kept
    coins = next((r.get("coins") for r in rows if r.get("kind") == "delivery_coins"), None)
    items = [{"id": r.get("item_id"), "count": r.get("quantity")} for r in rows if r.get("kind") == "delivery"]
    return {"coins": coins, "items": items} if coins is not None or items else None


def _current(kind: str) -> Callable[..., Any]:
    def build(rows: list[dict[str, Any]], **_: Any) -> Any:
        return [{k: v for k, v in r.items() if k != "kind"} for r in rows if r.get("kind") == kind]
    return build


def _keyinfo(rows: list[dict[str, Any]], **_: Any) -> Any:
    value = _value("key")(rows)
    if isinstance(value, Mapping):
        return {k: v for k, v in value.items() if k != "id"}
    return value


ACCOUNT = ("account",)
HOLDINGS = ("holdings",)
BOTH = ("account",)            # the holdings job writes its account part into account/ too

#: address template -> (record kinds, the area row that says it was read, how to build the answer).
RECORDED: dict[str, tuple[tuple[str, ...], str, Callable[..., Any]]] = {
    "account": (ACCOUNT, "account", _value("account")),
    "account/achievements": (ACCOUNT, "achievements", _ids_filtered("achievements")),
    "account/bank": (HOLDINGS, "bank", _slots("bank")),
    "account/buildstorage": (ACCOUNT, "buildstorage", _value("buildstorage")),
    "account/dailycrafting": (ACCOUNT, "dailycrafting", _value("dailycrafting_done")),
    "account/dungeons": (ACCOUNT, "dungeons", _value("dungeons")),
    "account/dyes": (ACCOUNT, "dyes", _value("dyes")),
    "account/emotes": (ACCOUNT, "emotes", _value("emotes")),
    "account/finishers": (ACCOUNT, "finishers", _value("finishers")),
    "account/gliders": (ACCOUNT, "gliders", _value("gliders")),
    "account/home/cats": (ACCOUNT, "home_cats", _value("home_cats")),
    "account/home/nodes": (ACCOUNT, "home_nodes", _value("home_nodes")),
    "account/homestead/decorations": (ACCOUNT, "homestead_decorations", _value("homestead_decorations")),
    "account/homestead/glyphs": (ACCOUNT, "homestead_glyphs", _value("homestead_glyphs")),
    "account/inventory": (HOLDINGS, "shared", _slots("shared")),
    "account/jadebots": (ACCOUNT, "jadebots", _value("jadebots")),
    "account/legendaryarmory": (ACCOUNT, "armory", _armory),
    "account/luck": (ACCOUNT, "luck", _value("luck")),
    "account/mailcarriers": (ACCOUNT, "mailcarriers", _value("mailcarriers")),
    "account/mapchests": (ACCOUNT, "mapchests", _value("mapchests")),
    "account/masteries": (ACCOUNT, "masteries", _value("masteries")),
    "account/mastery/points": (ACCOUNT, "mastery_points", _mastery_points),
    "account/materials": (HOLDINGS, "materials", _slots("materials")),
    "account/minis": (ACCOUNT, "minis", _value("minis")),
    "account/mounts/skins": (ACCOUNT, "mount_skins", _value("mount_skins")),
    "account/mounts/types": (ACCOUNT, "mount_types", _value("mount_types")),
    "account/novelties": (ACCOUNT, "novelties", _value("novelties")),
    "account/outfits": (ACCOUNT, "outfits", _value("outfits")),
    "account/progression": (ACCOUNT, "progression", _value("progression")),
    "account/pvp/heroes": (ACCOUNT, "pvp_heroes", _value("pvp_heroes")),
    "account/raids": (ACCOUNT, "raids", _value("raids")),
    "account/recipes": (ACCOUNT, "recipes", _value("recipes")),
    "account/skiffs": (ACCOUNT, "skiffs", _value("skiffs")),
    "account/skins": (ACCOUNT, "skins", _value("skins")),
    "account/titles": (ACCOUNT, "titles", _value("titles")),
    "account/wallet": (BOTH, "wallet", _value("wallet")),
    "account/wizardsvault/daily": (ACCOUNT, "wizardsvault_daily", _value("wizardsvault_daily")),
    "account/wizardsvault/listings": (ACCOUNT, "wizardsvault", _vault_listings),
    "account/wizardsvault/special": (ACCOUNT, "wizardsvault_special", _value("wizardsvault_special")),
    "account/wizardsvault/weekly": (ACCOUNT, "wizardsvault_weekly", _value("wizardsvault_weekly")),
    "account/worldbosses": (ACCOUNT, "worldbosses", _value("worldbosses")),
    "account/wvw": (ACCOUNT, "account_wvw", _value("account_wvw")),
    "characters": (BOTH, "characters", _character_names),
    **{f"characters/:id/{part}": (ACCOUNT, "character_records", _character_part(part))
       for part in ("backstory", "buildtabs", "buildtabs/active", "core", "crafting", "equipment",
                    "equipmenttabs", "equipmenttabs/active", "recipes", "skills", "specializations",
                    "training")},
    "characters/:id": (ACCOUNT, "character_records", _one_character("character_record")),
    # A character's bags: the holdings record reads them every ten minutes.
    "characters/:id/inventory": (HOLDINGS, "character:{character}", _slots("character")),
    "characters/:id/heropoints": (ACCOUNT, "hero_points", _one_character("character_hero_points")),
    "characters/:id/quests": (ACCOUNT, "story", _one_character("character_story")),
    "characters/:id/sab": (ACCOUNT, "sab", _one_character("character_sab")),
    "commerce/delivery": (("transactions", "account"), "delivery", _delivery),
    "commerce/transactions/current/buys": (("transactions",), "current_buy", _current("current_buy")),
    "commerce/transactions/current/sells": (("transactions",), "current_sell", _current("current_sell")),
    "guild/:id": (ACCOUNT, "guilds", _guild),
    **{f"guild/:id/{book}": (ACCOUNT, f"guild_{book}", lambda rows, **_: None)
       for book in ("log", "members", "ranks", "stash", "storage", "teams", "treasury", "upgrades")},
    "pvp/games": (ACCOUNT, "pvp_games", _pvp_games),
    "pvp/standings": (ACCOUNT, "pvp_standings", _value("pvp_standings")),
    "pvp/stats": (ACCOUNT, "pvp_stats", _value("pvp_stats")),
    "tokeninfo": (ACCOUNT, "key", _keyinfo),
}

#: The record kinds of each keyed address, for the coverage table: which row kind
#: of which record answers it.
def recorded_kind_of(template: str) -> str:
    rule = RECORDED.get(template)
    if rule is None:
        if template.startswith("commerce/transactions/history/"):
            return "the trading post record's history rows (every one Compass has kept)"
        return ""
    kinds, area, _ = rule
    return f"{'/'.join(kinds)} record, area {area}"


# ------------------------------------------------------------ the servers --

@dataclass
class Budget:
    """The question process's own token bucket, apart from the recorder's."""

    capacity: float = QUESTION_BURST
    refill_per_second: float = QUESTION_REFILL_PER_SECOND
    level: float = QUESTION_BURST
    at: float = field(default_factory=time.monotonic)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def take(self, wait_seconds: float = QUESTION_WAIT_SECONDS) -> bool:
        deadline = time.monotonic() + max(0.0, wait_seconds)
        while True:
            with self.lock:
                now = time.monotonic()
                self.level = min(self.capacity, self.level + (now - self.at) * self.refill_per_second)
                self.at = now
                if self.level >= 1.0:
                    self.level -= 1.0
                    return True
                short = (1.0 - self.level) / self.refill_per_second if self.refill_per_second else 60.0
            if time.monotonic() + short > deadline:
                return False
            time.sleep(min(short, 0.25))


class GameServers:
    """Reads an address of the game's API: the servers first, Compass's record second.

    ``mode`` is "live" (ask the servers, fall back to the record) or "recorded"
    (answer from the record only).  With no key the keyed addresses are always
    answered from the record, and say why.
    """

    def __init__(self, *, key: str | None, archive_directory: str | Path, mode: str = "live",
                 schema_version: str | None = None, language: str | None = None,
                 timeout: float = TIMEOUT_SECONDS, budget: Budget | None = None,
                 transport: Any = None, logger: Any = None,
                 now: Callable[[], _dt.datetime] = _utcnow,
                 reference_directory: str | Path | None = None) -> None:
        if mode not in ("live", "recorded"):
            raise ValueError(f"mode must be live or recorded, not {mode!r}")
        self._key = key or None
        self.mode = mode
        self.records = Records(archive_directory, now=now)
        self.lists = GameLists(reference_directory)
        self.timeout = float(timeout)
        self.budget = budget or Budget()
        self.now = now
        self.log = logger
        self._schema = schema_version
        self._language = language
        self._transport = transport
        self._client: Any = None
        self._client_lock = threading.Lock()
        #: How the last readings went, for the health rows and the report.
        self.asked = 0
        self.answered_live = 0
        self.fell_back = 0

    @classmethod
    def from_settings(cls, settings: Any, *, mode: str | None = None, logger: Any = None,
                      transport: Any = None) -> "GameServers":
        """His key and his archive, from Compass's own settings loader."""
        client = getattr(settings, "client", None)
        chosen = mode or ("live" if getattr(settings, "api_key", None) else "recorded")
        return cls(key=getattr(settings, "api_key", None), archive_directory=settings.storage.directory,
                   mode=chosen, schema_version=getattr(client, "schema_version", None),
                   language=getattr(client, "language", None), logger=logger, transport=transport,
                   reference_directory=getattr(getattr(settings, "reference", None), "directory", None))

    @property
    def has_key(self) -> bool:
        return bool(self._key)

    def client(self) -> Any:
        """One client for the life of the process, with the question budget, not the recorder's."""
        from gw2api.client import GW2Client
        from gw2api.config import Config, RateLimitConfig, RetryConfig

        with self._client_lock:
            if self._client is None:
                config = Config(timeout=self.timeout,
                                rate_limit=RateLimitConfig(capacity=QUESTION_BURST,
                                                           refill_per_second=QUESTION_REFILL_PER_SECOND,
                                                           max_wait_seconds=QUESTION_WAIT_SECONDS),
                                retry=RetryConfig(max_attempts=1),
                                user_agent="GW2Compass-questions/1 (+https://github.com/cjp4eva-png/Claude)")
                if self._schema:
                    config = _replace(config, schema_version=self._schema)
                if self._language:
                    config = _replace(config, language=self._language)
                from gw2api.observability import get_logger

                self._client = GW2Client(api_key=self._key, config=config, transport=self._transport,
                                         logger=KeylessLog(self.log or get_logger("questions.servers"),
                                                           self._key))
            return self._client

    # -- reading ----------------------------------------------------------------------

    def read(self, address: str, params: Mapping[str, Any] | None = None) -> Reading:
        """One address, as the game answers it now, or as Compass last recorded it."""
        path, in_address = split_address(address)
        wanted = {**in_address, **{str(k): str(v) for k, v in (params or {}).items() if v is not None}}
        for name in REFUSED_PARAMETERS:
            if name in wanted:
                raise ValueError("a question never passes a key of its own; Compass uses the owner's")
        template = template_of(path)
        self.asked += 1
        if template in NEVER_ASKED:
            return Reading(address=path, template=template, problem="this address makes a new key rather "
                                                                     "than reading anything, so it is never asked")
        keyed = needs_key(path)
        why = ""
        if self.mode == "recorded":
            why = "Compass was asked to answer from its records only"
        elif keyed and not self._key:
            why = "this PC has no key for the game's servers"
        elif template in NOT_ACTIVE:
            why = "the game lists this address as not active"
        else:
            started = time.perf_counter()
            live, why = self._ask(path, wanted)
            if live is not None:
                live.seconds = time.perf_counter() - started
                self.answered_live += 1
                return live
        self.fell_back += 1
        if keyed or template in RECORDED:
            reading = self.records.read(path, wanted)
        else:
            reading = self.lists.read(path, wanted, self.now) or Reading(
                address=path, template=template, problem="Compass keeps no copy of this address")
        reading.why_not_live = why
        return reading

    def _ask(self, path: str, params: Mapping[str, str]) -> tuple[Reading | None, str]:
        from gw2api.errors import GW2Error
        from gw2api.ratelimit import Priority

        if not self.budget.take():
            return None, "the questions' share of the game's rate limit is spent for the moment"
        started_at = self.now()
        try:
            fetched = self.client().fetch(path, params=dict(params), priority=Priority.INTERACTIVE,
                                          use_cache=False, record_gaps=False, timeout=self.timeout,
                                          max_attempts=1)
        except GW2Error as exc:
            return None, _why_the_servers_failed(exc, self.timeout, self._key)
        except Exception as exc:  # noqa: BLE001 - a failed read falls back, never crashes a question
            return None, scrub(f"the game's servers could not be read: {type(exc).__name__}", self._key)
        value = without_the_key(path, fetched.payload, self._key)
        return Reading(address=path, template=template_of(path), value=value, source="servers",
                       at=started_at.isoformat(), age_minutes=0.0), ""


class KeylessLog:
    """A logger that takes the key out of every line before it is written.

    The client logs one line per request and repeats a failure's own words; the
    key is in no URL and no header it logs, but a line is never trusted to stay so.
    """

    def __init__(self, logger: Any, key: str | None) -> None:
        self._logger = logger
        self._key = key

    def _say(self, level: str, message: str, *args: Any, **kwargs: Any) -> None:
        try:
            text = str(message) % args if args else str(message)
        except (TypeError, ValueError):
            text = " ".join(str(part) for part in (message, *args))
        kwargs.pop("exc_info", None)
        getattr(self._logger, level)("%s", scrub(text, self._key), **kwargs)

    def debug(self, message: str, *args: Any, **kwargs: Any) -> None:
        self._say("debug", message, *args, **kwargs)

    def info(self, message: str, *args: Any, **kwargs: Any) -> None:
        self._say("info", message, *args, **kwargs)

    def warning(self, message: str, *args: Any, **kwargs: Any) -> None:
        self._say("warning", message, *args, **kwargs)

    def error(self, message: str, *args: Any, **kwargs: Any) -> None:
        self._say("error", message, *args, **kwargs)

    def exception(self, message: str, *args: Any, **kwargs: Any) -> None:
        self._say("error", message, *args, **kwargs)

    def isEnabledFor(self, level: int) -> bool:  # noqa: N802 - logging's own name
        check = getattr(self._logger, "isEnabledFor", None)
        return bool(check(level)) if check else True


def _why_the_servers_failed(exc: Any, timeout: float, key: str | None) -> str:
    from gw2api.errors import RateLimitedError

    text = str(exc)
    if "timed out" in text.lower() or "timeout" in text.lower():
        return f"the game's servers did not answer within {timeout:g} seconds"
    if isinstance(exc, RateLimitedError):
        return "the game's servers asked Compass to slow down"
    status = getattr(exc, "status", None) or getattr(exc, "status_code", None)
    if status:
        return scrub(f"the game's servers answered {status}", key)
    first = text.split(":")[0][:120]
    return scrub(f"the game's servers could not be read ({type(exc).__name__}: {first})", key)


def _replace(config: Any, **changes: Any) -> Any:
    from dataclasses import replace

    return replace(config, **changes)


__all__ = ["GameServers", "Records", "Reading", "Budget", "split_address", "template_of", "needs_key",
           "scrub", "without_the_key", "recorded_kind_of", "KEYED_ADDRESSES", "TRADING_POST_LISTS",
           "RECORDED", "NOT_ACTIVE", "NEVER_ASKED", "TIMEOUT_SECONDS", "QUESTION_BURST",
           "QUESTION_REFILL_PER_SECOND", "KEY_WORDS", "clock_words", "age_words"]
