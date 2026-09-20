"""What changed in the gem store, and when.

The wiki's list is checked every day and the list itself says only what is on
sale today.  Nothing on it says what was on it yesterday, so "new", "back after
a while" and "gone" were questions nobody could answer.  They are answerable
now: every adoption keeps the copy it replaced, one per day at most, and writes
down what moved between the two.

**Five kinds, and each of them is a fact about two copies**, never a guess:

* **new** - not in the copy before this one, and history has never seen it;
* **back** - not in the copy before this one, but history has, so it says how
  long it was away;
* **price down** - the same offer, fewer gems;
* **sale** - the wiki's own availability says so;
* **gone** - in the copy before this one and not in this one.

A price going *up* is not on the list: the box is about what is worth looking
at, and "it costs more now" is not.
"""

from __future__ import annotations

import datetime as _dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

DIRNAME = "market"
FILENAME = "gemstore-changes.jsonl"
HISTORY = "history"

NEW = "new"
BACK = "back"
PRICE_DOWN = "price down"
SALE = "sale"
GONE = "gone"
KINDS = (NEW, BACK, PRICE_DOWN, SALE, GONE)
#: Not a kind of its own: what "back" says when the kept copies cannot say how
#: long it was away.  An unknown length is said out loud, never left at nought.
BACK_UNKNOWN = "back_unknown"

#: How a row says each kind, in the words of his board's subline.
WORDS: dict[str, str] = {
    NEW: "new",
    BACK: "back after {days} days away",
    BACK_UNKNOWN: "back, and the copies here do not say how long it was away",
    PRICE_DOWN: "price down, {before} to {after} gems",
    SALE: "on sale",
    GONE: "gone",
}

#: What a row says about whether he has it.  Only skins can be confirmed.
OWNED = "you own this"
CANNOT_TELL = "cannot tell"


@dataclass(frozen=True)
class Change:
    """One thing that moved between two copies of the list."""

    kind: str
    item: str
    section: str = ""
    gems: int | None = None
    was_gems: int | None = None
    #: How long it was away, for the "back" kind, when history can say.
    days_away: int | None = None
    at: str = ""

    def words(self) -> str:
        if self.kind == BACK:
            if self.days_away is None:
                return WORDS[BACK_UNKNOWN]
            return WORDS[BACK].format(days=self.days_away)
        if self.kind == PRICE_DOWN:
            return WORDS[PRICE_DOWN].format(before=f"{self.was_gems:,}", after=f"{self.gems:,}")
        return WORDS.get(self.kind, self.kind)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "item": self.item, "section": self.section, "gems": self.gems,
                "was_gems": self.was_gems, "days_away": self.days_away, "at": self.at}

    @classmethod
    def read(cls, raw: Mapping[str, Any]) -> "Change":
        return cls(kind=str(raw.get("kind") or ""), item=str(raw.get("item") or ""),
                   section=str(raw.get("section") or ""),
                   gems=_whole(raw.get("gems")), was_gems=_whole(raw.get("was_gems")),
                   days_away=_whole(raw.get("days_away")), at=str(raw.get("at") or ""))


def _whole(raw: Any) -> int | None:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return None


def entries_of(document: Any) -> dict[str, dict[str, Any]]:
    """One copy of the list, by the offer it is about."""
    rows = (document or {}).get("entries") if isinstance(document, Mapping) else None
    out: dict[str, dict[str, Any]] = {}
    for row in rows or ():
        item = str(row.get("item") or "")
        if not item:
            continue
        out[f"{item}|{row.get('section', '')}|{row.get('subsection', '')}"] = dict(row)
    return out


def read_copy(path: Path) -> dict[str, dict[str, Any]]:
    try:
        return entries_of(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def changes_between(before: Mapping[str, Mapping[str, Any]],
                    after: Mapping[str, Mapping[str, Any]], *,
                    seen_before: Mapping[str, str] | None = None,
                    at: str = "") -> list[Change]:
    """What moved between two copies of the list.

    ``seen_before`` is when each offer was last on a copy older than these two,
    so an offer coming back can say how long it was away.  Without it a return
    is still a return and says that it cannot say how long.
    """
    out: list[Change] = []
    for key in sorted(set(after) - set(before)):
        row = after[key]
        away = _days_away(seen_before, key, at) if seen_before else None
        kind = BACK if (seen_before and key in seen_before) else NEW
        out.append(Change(kind=kind, item=str(row.get("item") or ""),
                          section=str(row.get("section") or ""), gems=_whole(row.get("cost")),
                          days_away=away, at=at))
    for key in sorted(set(before) - set(after)):
        row = before[key]
        out.append(Change(kind=GONE, item=str(row.get("item") or ""),
                          section=str(row.get("section") or ""), gems=_whole(row.get("cost")),
                          at=at))
    for key in sorted(set(before) & set(after)):
        was, now = before[key], after[key]
        was_gems, gems = _whole(was.get("cost")), _whole(now.get("cost"))
        if was_gems is not None and gems is not None and gems < was_gems:
            out.append(Change(kind=PRICE_DOWN, item=str(now.get("item") or ""),
                              section=str(now.get("section") or ""), gems=gems,
                              was_gems=was_gems, at=at))
        if _on_sale(now) and not _on_sale(was):
            out.append(Change(kind=SALE, item=str(now.get("item") or ""),
                              section=str(now.get("section") or ""), gems=gems, at=at))
    return out


def _on_sale(row: Mapping[str, Any]) -> bool:
    """The wiki's own word for it, and nobody else's."""
    return "sale" in str(row.get("availability") or "").lower()


def _days_away(seen: Mapping[str, str], key: str, at: str) -> int | None:
    last, now = seen.get(key), _when(at)
    first = _when(last or "")
    if first is None or now is None:
        return None
    return max(0, (now - first).days)


def _when(stamp: str) -> _dt.datetime | None:
    try:
        found = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return found if found.tzinfo else found.replace(tzinfo=_dt.timezone.utc)


def seen_in_history(history_dir: Path, *, skip: Iterable[str] = ()) -> dict[str, str]:
    """When each offer was last on a kept copy: the memory behind "back"."""
    skipped = {str(s) for s in skip}
    out: dict[str, str] = {}
    if not history_dir.is_dir():
        return out
    for path in sorted(history_dir.glob("*.json")):
        if path.name in skipped:
            continue
        day = path.stem[:10]
        for key in read_copy(path):
            out[key] = max(out.get(key, ""), day)
    return out


# ---------------------------------------------------------- does he own it --

def skins_by_name(skins: Mapping[int, Any]) -> dict[str, int]:
    """Skin ids by name, for the names that belong to exactly one skin.

    Only the unambiguous ones.  A gem store offer and a skin sharing a name is
    the wiki naming the skin; two skins sharing a name is nothing at all, and
    picking one of them would be a guess wearing a fact's clothes.
    """
    found: dict[str, list[int]] = {}
    for skin_id, skin in (skins or {}).items():
        name = str(getattr(skin, "name", "") or (skin.get("name") if isinstance(skin, Mapping) else "")).strip()
        if name:
            found.setdefault(name, []).append(int(skin_id))
    return {name: ids[0] for name, ids in found.items() if len(ids) == 1}


def owns(item: str, by_name: Mapping[str, int], owned: Any) -> str:
    """"you own this", or "cannot tell", and never a guess between them.

    Only a skin can be confirmed: for an outfit, an emote, a tome or a boost
    the API says nothing at all about what he has, and saying "cannot tell" is
    the whole truth about those.
    """
    skin = by_name.get(str(item or "").strip())
    if skin is None or owned is None:
        return CANNOT_TELL
    return OWNED if int(skin) in owned else CANNOT_TELL


# ------------------------------------------------------------- the record --

def changes_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / DIRNAME / FILENAME


def write_changes(state_dir: str | Path, changes: Sequence[Change]) -> Path:
    """Append what moved.  Append-only: a record that is rewritten is not one."""
    path = changes_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        for change in changes:
            out.write(json.dumps(change.to_dict()) + "\n")
    return path


def changes_for(settings: Any, *, since: str = "") -> list[Change]:
    """Everything written down, newest first - read where this PC keeps it.

    The refresh job writes this file on the PC that adopts the gem store list,
    and only there.  It is published with the refresh job's other products and
    copied by the viewer's local copy, so a window on the other PC reads the
    copy: on CHINO-DESKTOP the box said "Nothing has changed since Wednesday 9
    September" while seventy-nine changes were on record (block 10, section 7).

    One reader, which knows which PC it is on.  A viewer never writes it.
    """
    from .viewer import state_for_reading

    return read_changes_at(state_for_reading(settings, DIRNAME, FILENAME), since=since)


def read_changes(state_dir: str | Path, *, since: str = "") -> list[Change]:
    """Everything written down on THIS PC, newest first."""
    return read_changes_at(changes_path(state_dir), since=since)


def read_changes_at(path: Path, *, since: str = "") -> list[Change]:
    """Everything one copy of the record says, newest first."""
    if not path.is_file():
        return []
    out: list[Change] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in reversed(lines):
        try:
            change = Change.read(json.loads(line))
        except ValueError:
            continue
        if since and change.at and change.at < since:
            continue
        out.append(change)
    return out


def note_adoption(state_dir: str | Path, reference_dir: str | Path, *, live: Path,
                  previous: Path | None, at: str) -> list[Change]:
    """Work out what this adoption changed, and write it down.

    ``previous`` is the copy this one replaced.  Nothing is written when there
    is nothing to compare with: a first copy is not a change.
    """
    if previous is None or not previous.is_file() or not live.is_file():
        return []
    history = Path(reference_dir) / "gemstore" / HISTORY
    changes = changes_between(read_copy(previous), read_copy(live),
                              seen_before=seen_in_history(history), at=at)
    if changes:
        write_changes(state_dir, changes)
    return changes


__all__ = ["Change", "changes_between", "changes_path", "write_changes", "read_changes",
           "read_changes_at", "changes_for",
           "note_adoption", "entries_of", "read_copy", "seen_in_history",
           "skins_by_name", "owns",
           "NEW", "BACK", "BACK_UNKNOWN", "PRICE_DOWN", "SALE", "GONE", "KINDS", "WORDS",
           "OWNED",
           "CANNOT_TELL", "DIRNAME", "FILENAME", "HISTORY"]
