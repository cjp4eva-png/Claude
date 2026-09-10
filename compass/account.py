"""Account state: what makes the conversion graph personal.

Characters and their crafting disciplines, recipes unlocked on the account,
the wallet, and which daily-limited crafts are already done today.  Fetched
by the recorder alongside holdings (the characters request is shared), and
snapshotted like everything else so "as of when?" is always answerable.

The graph reads the *latest* snapshot; it never calls the API itself.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from gw2api.client import BulkResult, GW2Client
from gw2api.errors import GW2Error
from gw2api.ratelimit import Priority

from .archive import iter_snapshot
from .manifest import parse_time

#: Feature names (gw2api.permissions) the account snapshot needs beyond holdings.
ACCOUNT_FEATURES: tuple[str, ...] = ("account_recipes", "wallet", "daily_crafting")


def fetch_characters(client: GW2Client, *, priority: Priority = Priority.ACCOUNT_SYNC) -> BulkResult:
    """Every character's summary in one bulk request (bags, crafting, level, ...)."""
    names = [str(n) for n in client.get_index("characters", priority=priority, use_cache=False)]
    return client.get_ids("characters", names, priority=priority, id_field="name", use_cache=False)


def fetch_account_rows(client: GW2Client, *, characters: BulkResult | None = None,
                       priority: Priority = Priority.ACCOUNT_SYNC) -> tuple[list[dict[str, Any]], list[str]]:
    """``(rows, problems)`` for the account snapshot.  Each area on its own."""
    rows: list[dict[str, Any]] = []
    problems: list[str] = []

    try:
        result = characters if characters is not None else fetch_characters(client, priority=priority)
        for record in result.records:
            rows.append({
                "kind": "character",
                "name": str(record.get("name") or record.id),
                "level": record.get("level"),
                "profession": record.get("profession"),
                "race": record.get("race"),
                "age_seconds": record.get("age"),
                "last_modified": record.get("last_modified"),
                "crafting": [
                    {"discipline": c.get("discipline"), "rating": c.get("rating"), "active": c.get("active")}
                    for c in (record.get("crafting") or ()) if isinstance(c, Mapping)
                ],
            })
        for name in result.missing_ids:
            problems.append(f"character {name}: did not come back")
        for exc in result.errors:
            problems.append(f"characters: {exc}")
    except GW2Error as exc:
        problems.append(f"characters: {exc}")

    def area(name: str, endpoint: str, kind: str) -> None:
        try:
            record = client.get_one(endpoint, priority=priority, use_cache=False)
            rows.append({"kind": kind, "value": record.get("value")})
        except GW2Error as exc:
            problems.append(f"{name}: {exc}")

    area("unlocked recipes", "account/recipes", "recipes")
    area("wallet", "account/wallet", "wallet")
    area("daily crafting done today", "account/dailycrafting", "dailycrafting_done")
    return rows, problems


def slug(name: str) -> str:
    """``Charged Quartz Crystal`` -> ``charged_quartz_crystal`` (the /v2/dailycrafting id form)."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


@dataclass(frozen=True)
class Character:
    name: str
    level: int
    profession: str
    crafting: Mapping[str, int]          # discipline -> rating (active or not)
    active: frozenset[str]               # disciplines currently active

    def rating(self, discipline: str) -> int:
        return int(self.crafting.get(discipline, 0))


@dataclass
class Holding:
    total: int = 0
    by_location: dict[str, int] = field(default_factory=dict)

    def describe(self) -> str:
        parts = ", ".join(f"{loc} {n:,}" for loc, n in sorted(self.by_location.items(), key=lambda kv: -kv[1]))
        return f"{self.total:,} ({parts})" if len(self.by_location) > 1 else f"{self.total:,} ({parts})"


@dataclass
class AccountState:
    """The latest snapshots, in the shape the graph asks questions of."""

    holdings: dict[int, Holding] = field(default_factory=dict)
    characters: list[Character] = field(default_factory=list)
    known_recipes: set[int] = field(default_factory=set)
    wallet: dict[int, int] = field(default_factory=dict)
    daily_done: set[str] = field(default_factory=set)
    holdings_at: str | None = None
    account_at: str | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def loaded(self) -> bool:
        return bool(self.characters) or bool(self.holdings)

    def owned(self, item_id: int) -> int:
        holding = self.holdings.get(int(item_id))
        return holding.total if holding else 0

    def crafters(self, disciplines: Iterable[str], min_rating: int) -> list[tuple[Character, str, int]]:
        """Characters able to craft at ``min_rating`` in any of ``disciplines``, best first."""
        found = []
        for character in self.characters:
            for discipline in disciplines:
                rating = character.rating(discipline)
                if rating >= min_rating and rating > 0:
                    found.append((character, discipline, rating))
        found.sort(key=lambda t: (-t[2], t[0].name))
        return found

    def closest_crafter(self, disciplines: Iterable[str]) -> tuple[Character, str, int] | None:
        best = None
        for character in self.characters:
            for discipline in disciplines:
                rating = character.rating(discipline)
                if rating > 0 and (best is None or rating > best[2]):
                    best = (character, discipline, rating)
        return best

    def ages(self, now: _dt.datetime) -> dict[str, float | None]:
        def age(stamp: str | None) -> float | None:
            parsed = parse_time(stamp)
            return (now - parsed).total_seconds() / 60.0 if parsed else None
        return {"holdings_minutes": age(self.holdings_at), "account_minutes": age(self.account_at)}

    @classmethod
    def load(cls, archive_dir: str | Path) -> "AccountState":
        root = Path(archive_dir) / "market"
        state = cls()
        latest = _latest_complete(root / "holdings")
        if latest is not None:
            header, rows, trailer = iter_snapshot(latest)
            for row in rows:
                try:
                    item_id, count = int(row["item_id"]), int(row.get("count") or 0)
                except (KeyError, TypeError, ValueError):
                    continue
                location = str(row.get("location") or "?")
                if location == "character" and row.get("character"):
                    location = str(row["character"])
                holding = state.holdings.setdefault(item_id, Holding())
                holding.total += count
                holding.by_location[location] = holding.by_location.get(location, 0) + count
            state.holdings_at = header.get("started_at")
            state.problems.extend(str(p) for p in trailer.get("problems", []) or [])
        latest = _latest_complete(root / "account")
        if latest is not None:
            header, rows, trailer = iter_snapshot(latest)
            for row in rows:
                kind = row.get("kind")
                if kind == "character":
                    crafting = {str(c.get("discipline")): int(c.get("rating") or 0)
                                for c in row.get("crafting") or () if c.get("discipline")}
                    active = frozenset(str(c.get("discipline")) for c in row.get("crafting") or () if c.get("active"))
                    state.characters.append(Character(
                        name=str(row.get("name")), level=int(row.get("level") or 0),
                        profession=str(row.get("profession") or "?"), crafting=crafting, active=active))
                elif kind == "recipes":
                    state.known_recipes = {int(i) for i in (row.get("value") or ()) if str(i).isdigit()}
                elif kind == "wallet":
                    state.wallet = {int(c["id"]): int(c.get("value") or 0) for c in (row.get("value") or ())
                                    if isinstance(c, Mapping) and "id" in c}
                elif kind == "dailycrafting_done":
                    state.daily_done = {str(s) for s in (row.get("value") or ())}
            state.account_at = header.get("started_at")
            state.problems.extend(str(p) for p in trailer.get("problems", []) or [])
        return state


def _latest_complete(kind_dir: Path) -> Path | None:
    if not kind_dir.is_dir():
        return None
    candidates = sorted(p for p in kind_dir.rglob("*.jsonl*") if p.is_file() and not p.name.endswith(".part")
                        and not p.name.endswith(".tmp"))
    return candidates[-1] if candidates else None


__all__ = ["AccountState", "Character", "Holding", "fetch_characters", "fetch_account_rows", "slug", "ACCOUNT_FEATURES"]
