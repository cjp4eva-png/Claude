"""The reset rule: one rule for every place that counts a daily or weekly tick (block 35, section 4).

The game updates the daily lists - the daily crafting, the world bosses, the map chests, the dungeon paths and the
Wizard's Vault's daily objectives - and the weekly ones - the raid encounters and the Vault's weekly objectives -
only while he is logged in.  After the daily reset (00:00 UTC, 20:00 his time) or the weekly (Monday 07:30 UTC,
03:30 his) they keep yesterday's or last week's ticks until he logs in.  A track's lists are the previous day's or
week's when either test says so:

1. the account's last_modified is before the reset: he has not logged in since (block 34, section 9);
2. the read is after the reset and NONE of the track's lists has changed since the last read before the reset,
   while one of them holds something: every one of them empties or changes at the reset (the Vault's objectives
   are a new set every day and every week), so an unchanged list after it is yesterday's.  The one read of his
   record the first test lets through: 28 Sep 00:07 UTC, last_modified 00:02 - after the reset - and still 27 Sep's
   three crafts, its world boss and its Vault daily until the read of 00:38 (the check of 5583e8a, Finding 3).

``judge`` is the rule.  The phone's answers (``compass.mcp.lookups``) and the Command Center's Do next
(``account_judged``, used by ``compass.screens.command``) both ask it, each with the lists it shows, against the
last read before the reset (``lists_before``): the phone said "Not logged in since the daily reset" while Do next
said "Daily crafts 5 of 5 done" (Finding 4).

THE RESET CHECK (block 40, section 2): a read counts for today or this week when (1) the account's last_modified
is after the reset, (2) the list's own read is after the reset (``area_judged``: an area whose newest read failed
is carried from an older read, which may be from before it), and (3) not every list of the track is the same as
in the last read before the reset.  The three recorded reads prove the first and the third: 27 Sep 00:02:09 UTC,
last_modified 26 Sep 23:56 - not counted by (1); 28 Sep 00:07:02 UTC, last_modified 00:02, after the reset, its
lists and the Vault's daily set still 27 Sep's - not counted by (3), which a test of last_modified alone, or of the
area's own read time (00:07:02), lets through; 28 Sep 05:38:09 UTC, before that Monday's 07:30 - this week's still,
counted.  Every tick of the Command Center - daily crafting, the Vault's daily and weekly, map chests, world bosses,
dungeons, raids, rifts, the pinned bosses and chests, the box's task rows - and the phone's answers read it; the
day and the week his own ticks are kept by are this module's too (``day_key``, ``week_key``).
"""

from __future__ import annotations

import datetime as _dt
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

DAILY, WEEKLY = "daily", "weekly"
#: The reset instants, UTC (the wiki's "Server reset").
DAILY_RESET = _dt.time(0, 0)
WEEKLY_RESET = (0, _dt.time(7, 30))
#: Each track's lists, by the recorder's own row kinds in an account read.
TRACK_LISTS: dict[str, tuple[str, ...]] = {
    DAILY: ("dailycrafting_done", "worldbosses", "mapchests", "dungeons", "wizardsvault_daily"),
    WEEKLY: ("raids", "wizardsvault_weekly"),
}
#: The phone's areas and the Command Center's rows, by the track that starts them again.
AREA_TRACK = {"daily crafting": DAILY, "world bosses": DAILY, "map chests": DAILY, "dungeons": DAILY,
              "raids": WEEKLY}
#: What a stale list is called, by track.
OLDER = {DAILY: "yesterday's", WEEKLY: "last week's"}


def _utc(moment: _dt.datetime) -> _dt.datetime:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    return moment.astimezone(_dt.timezone.utc)


def last_daily_reset(now: _dt.datetime) -> _dt.datetime:
    """The daily reset this day of the game began with: 00:00 UTC."""
    return _utc(now).replace(hour=DAILY_RESET.hour, minute=DAILY_RESET.minute, second=0, microsecond=0)


def next_weekly_reset(now: _dt.datetime) -> _dt.datetime:
    now = _utc(now)
    weekday, at = WEEKLY_RESET
    days = (weekday - now.weekday()) % 7
    candidate = (now + _dt.timedelta(days=days)).replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += _dt.timedelta(days=7)
    return candidate


def last_weekly_reset(now: _dt.datetime) -> _dt.datetime:
    """The weekly reset this week of the game began with: Monday 07:30 UTC."""
    return next_weekly_reset(now) - _dt.timedelta(days=7)


def last_reset(track: str, now: _dt.datetime) -> _dt.datetime:
    return last_weekly_reset(now) if track == WEEKLY else last_daily_reset(now)


def next_daily_reset(now: _dt.datetime) -> _dt.datetime:
    return last_daily_reset(now) + _dt.timedelta(days=1)


def next_reset(track: str, now: _dt.datetime) -> _dt.datetime:
    return next_weekly_reset(now) if track == WEEKLY else next_daily_reset(now)


def day_key(now: _dt.datetime | None = None) -> str:
    """The game's day a tick belongs to: the UTC date the daily reset began it with ("2026-09-16")."""
    return last_daily_reset(now or _dt.datetime.now(tz=_dt.timezone.utc)).strftime("%Y-%m-%d")


def week_key(now: _dt.datetime | None = None) -> str:
    """The game's week a tick belongs to: the ISO week of the Monday 07:30 UTC that began it ("2026-W38")."""
    year, week, _ = last_weekly_reset(now or _dt.datetime.now(tz=_dt.timezone.utc)).isocalendar()
    return f"{year}-W{week:02d}"


def _parse(stamp: Any) -> _dt.datetime | None:
    if not stamp:
        return None
    try:
        return _utc(_dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")))
    except ValueError:
        return None


def members(kind: str, value: Any) -> frozenset:
    """What a list holds, for comparing two reads of it: the names for a plain list, the objectives (id and
    title) for a Wizard's Vault track - never its progress, which moves within a day."""
    if kind.startswith("wizardsvault_"):
        objectives = value.get("objectives") if isinstance(value, Mapping) else None
        return frozenset((o.get("id"), str(o.get("title") or "")) for o in objectives or () if isinstance(o, Mapping))
    return frozenset(str(v) for v in value or ()) if isinstance(value, (list, tuple, set, frozenset)) else frozenset()


@dataclass(frozen=True)
class Judged:
    """One track's lists as of a moment: stale (the previous day's or week's) or not, and why."""

    track: str
    stale: bool
    reset: _dt.datetime
    #: "last_modified" (test 1), "unchanged" (test 2), "read before" (the list's own read, ``area_judged``), or ""
    #: when the lists count.
    because: str = ""

    @property
    def counts(self) -> bool:
        """Whether the read counts for today (this week)."""
        return not self.stale

    @property
    def older(self) -> str:
        """"yesterday's" / "last week's"."""
        return OLDER[self.track]

    def sentence(self) -> str:
        """The block-34 sentence, through the one lookup; "" when the lists count.  A list whose own last read is from
        before the reset says so (block 40, section 2), never "not logged in"."""
        from .everywhere import (NOT_SINCE_DAILY_RESET, NOT_SINCE_WEEKLY_RESET, READ_BEFORE_DAILY_RESET,
                                 READ_BEFORE_WEEKLY_RESET)

        if not self.stale:
            return ""
        local = self.reset.astimezone()
        read_before = self.because == READ_BEFORE
        if self.track == WEEKLY:
            return (READ_BEFORE_WEEKLY_RESET if read_before else NOT_SINCE_WEEKLY_RESET).format(
                day=local.strftime("%A"), clock=local.strftime("%H:%M"))
        return (READ_BEFORE_DAILY_RESET if read_before else NOT_SINCE_DAILY_RESET).format(clock=local.strftime("%H:%M"))


#: Why a list is the previous period's when its own read is from before the reset (``area_judged``).
READ_BEFORE = "read before"


def area_judged(judged: Judged | None, read_at: Any) -> Judged | None:
    """The track's judgement for one list, and the list's own read (THE RESET CHECK's guard 2): a list last read
    before the reset is the previous period's whatever the track says - the newest read of it failed and an older one
    carried it.  ``read_at``: the list's own read (``AccountState.areas[<area>].at``), None when not known."""
    if judged is None or judged.stale:
        return judged
    when = read_at if isinstance(read_at, _dt.datetime) else _parse(read_at)
    if when is not None and _utc(when) < judged.reset:
        return Judged(judged.track, True, judged.reset, READ_BEFORE)
    return judged


def list_read_at(account: Any, area: str) -> _dt.datetime | None:
    """When one of the account's lists was itself read (``AccountState.areas[<area>].at``: the read that carried it,
    an older one where the newest failed), UTC; None when it was never read."""
    status = (getattr(account, "areas", None) or {}).get(area) if account is not None and area else None
    if status is None or not getattr(status, "observed", False):
        return None
    return _parse(getattr(status, "at", None))


def list_judged(judged: Mapping[str, Judged] | None, account: Any, area: str, track: str) -> Judged | None:
    """THE RESET CHECK for one of the account's lists: the track's judgement (``account_judged``) and the list's own
    read after the reset (``area_judged``) - the one function every tick of the Command Center goes through."""
    return area_judged((judged or {}).get(track), list_read_at(account, area))


def judge(track: str, now: _dt.datetime, *, last_modified: Any, lists_now: Mapping[str, Any] | None,
          lists_before: Mapping[str, Any] | None) -> Judged:
    """THE rule, for one track: stale when the account's last_modified is before the reset, or when none of the
    track's lists read now has changed since the last read before the reset and one of them holds something."""
    reset = last_reset(track, now)
    changed = _parse(last_modified) if not isinstance(last_modified, _dt.datetime) else _utc(last_modified)
    if changed is None:
        return Judged(track, False, reset)                  # nothing says when he last logged in
    if changed < reset:
        return Judged(track, True, reset, "last_modified")
    if not lists_now or not lists_before:
        return Judged(track, False, reset)
    compared = [kind for kind in TRACK_LISTS[track] if kind in lists_now and kind in lists_before]
    if not compared:
        return Judged(track, False, reset)
    if any(members(kind, lists_now[kind]) != members(kind, lists_before[kind]) for kind in compared):
        return Judged(track, False, reset)                  # a list moved: the game has refreshed them
    if any(members(kind, lists_now[kind]) for kind in compared):
        return Judged(track, True, reset, "unchanged")
    return Judged(track, False, reset)


# -- the account reads in the archive -------------------------------------------------------------------------

@dataclass(frozen=True)
class Read:
    """One account read, as the rule needs it."""

    at: _dt.datetime
    last_modified: str | None
    lists: dict[str, Any]
    file: str


class AccountReads:
    """The account reads of an archive (``<archive>/market/account/<UTC day>/<HHMMSS>-<id>.jsonl.gz``), each read
    once and kept while its file is as it was."""

    def __init__(self, archive_dir: str | Path) -> None:
        self.folder = Path(archive_dir) / "market" / "account"
        self._kept: dict[str, tuple[tuple[int, int], Read | None]] = {}
        self._lock = threading.Lock()

    def _files(self) -> list[Path]:
        from .shared import whole_files

        return list(whole_files(self.folder))

    @staticmethod
    def _stamp(path: Path) -> str:
        """"2026-09-28/000702": the read's UTC day and time, from its name."""
        return f"{path.parent.name}/{path.name[:6]}"

    def read(self, path: Path) -> Read | None:
        """The read's lists and last_modified; None for a read that carries no list of either track."""
        from .archive import iter_snapshot

        try:
            stat = path.stat()
        except OSError:
            return None
        mark = (stat.st_mtime_ns, stat.st_size)
        with self._lock:
            held = self._kept.get(str(path))
        if held is not None and held[0] == mark:
            return held[1]
        wanted = {kind for kinds in TRACK_LISTS.values() for kind in kinds}
        found: Read | None = None
        try:
            header, rows, _ = iter_snapshot(path)
            lists: dict[str, Any] = {}
            last_modified = None
            for row in rows:
                kind = row.get("kind") if isinstance(row, dict) else None
                if kind in wanted:
                    lists[kind] = row.get("value")
                elif kind == "account" and isinstance(row.get("value"), Mapping):
                    last_modified = row["value"].get("last_modified")
            at = _parse(header.get("started_at"))
            if lists and at is not None:
                found = Read(at=at, last_modified=last_modified, lists=lists, file=self._stamp(path))
        except (OSError, ValueError):
            found = None
        with self._lock:
            if len(self._kept) > 2000:
                self._kept.clear()
            self._kept[str(path)] = (mark, found)
        return found

    def newest(self, track: str, *, before: _dt.datetime, inclusive: bool = False) -> Read | None:
        """The newest read taken before ``before`` (or at it, with ``inclusive``) that carries a list of the track."""
        limit = _utc(before).strftime("%Y-%m-%d/%H%M%S")
        for path in reversed(self._files()):
            stamp = self._stamp(path)
            if stamp > limit or (stamp == limit and not inclusive):
                continue
            said = self.read(path)
            if said is None or not any(kind in said.lists for kind in TRACK_LISTS[track]):
                continue
            if said.at > _utc(before) or (said.at == _utc(before) and not inclusive):
                continue
            return said
        return None

    def judged(self, track: str, now: _dt.datetime) -> Judged:
        """The rule as of ``now``, from the newest read by then and the last read before the reset."""
        now = _utc(now)
        latest = self.newest(track, before=now, inclusive=True)
        if latest is None:
            return Judged(track, False, last_reset(track, now))
        reset = last_reset(track, now)
        before = self.newest(track, before=reset) if latest.at >= reset else None
        return judge(track, now, last_modified=latest.last_modified, lists_now=latest.lists,
                     lists_before=before.lists if before is not None else None)


#: One reader per archive folder for the life of the program: its reads are kept, so a screen that asks every
#: refresh reads a new file only when one has landed.
_READERS: dict[str, AccountReads] = {}
_READERS_LOCK = threading.Lock()


def reads_of(archive_dir: str | Path) -> AccountReads:
    key = str(Path(archive_dir))
    with _READERS_LOCK:
        found = _READERS.get(key)
        if found is None:
            found = _READERS[key] = AccountReads(archive_dir)
        return found


def judged(archive_dir: str | Path | None, now: _dt.datetime) -> dict[str, Judged]:
    """Both tracks as of ``now``, from the account reads of this archive alone (the newest read by then against
    the last read before the reset) - the rule, for a tool that has nothing but the archive."""
    if not archive_dir:
        return {track: Judged(track, False, last_reset(track, now)) for track in (DAILY, WEEKLY)}
    reads = reads_of(archive_dir)
    return {track: reads.judged(track, now) for track in (DAILY, WEEKLY)}


def lists_before(archive_dir: str | Path | None, track: str, now: _dt.datetime) -> dict[str, Any] | None:
    """The track's lists in the last account read taken before the reset that began ``now``'s day or week; None
    when no archive or no such read is there."""
    if not archive_dir:
        return None
    said = reads_of(archive_dir).newest(track, before=last_reset(track, now))
    return dict(said.lists) if said is not None else None


#: How an account state (compass.account.AccountState) holds each list: its attribute, and the area a read must
#: have carried for the list to be known at all.
_ACCOUNT_LISTS = {"dailycrafting_done": ("daily_done", "dailycrafting"), "worldbosses": ("worldbosses", "worldbosses"),
                  "mapchests": ("mapchests", "mapchests"), "dungeons": ("dungeons", "dungeons"),
                  "wizardsvault_daily": ("wizardsvault_daily", "wizardsvault_daily"), "raids": ("raids", "raids"),
                  "wizardsvault_weekly": ("wizardsvault_weekly", "wizardsvault_weekly")}


def account_judged(account: Any, archive_dir: str | Path | None, now: _dt.datetime) -> dict[str, Judged]:
    """Both tracks as of ``now`` for the Command Center: the account state's own lists and last_modified, against
    the last read before each reset - through ``judge``, the same rule the phone asks."""
    lists: dict[str, Any] = {}
    for kind, (attribute, area) in _ACCOUNT_LISTS.items():
        observed = getattr(account, "area_observed", None)
        if account is not None and callable(observed) and observed(area):
            value = getattr(account, attribute, None)
            lists[kind] = sorted(value) if isinstance(value, (set, frozenset)) else value
    record = getattr(account, "account_record", None) or {}
    last_modified = record.get("last_modified") if isinstance(record, Mapping) else None
    return {track: judge(track, now, last_modified=last_modified, lists_now=lists,
                         lists_before=lists_before(archive_dir, track, now) if lists else None)
            for track in (DAILY, WEEKLY)}


__all__ = ["DAILY", "WEEKLY", "TRACK_LISTS", "AREA_TRACK", "Judged", "judge", "judged", "account_judged",
           "lists_before", "AccountReads", "reads_of", "last_daily_reset", "last_weekly_reset", "next_weekly_reset",
           "next_daily_reset", "next_reset", "last_reset", "members", "OLDER", "day_key", "week_key", "area_judged",
           "READ_BEFORE", "list_read_at", "list_judged"]
