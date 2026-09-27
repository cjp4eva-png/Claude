"""The five drop alerts, and why one did not sound.

Five rules, each with its own switch, its own threshold and its own sound.  They
are not tiers and never were: the numbers beside them are labels, nothing more,
and one being louder than another is only ever a fact about the two thresholds
he typed.  This is carried over from GW2 Black Box, where the same five have
been sounding for months.

**Silence has a reason, always.**  Black Box's own rule, and the one thing that
makes an alert trustworthy: a drop that made no sound must be able to say why
it made none - the rule was off, it was under every threshold, nobody could
price it, it cannot be sold, a louder one was already playing, the sound file
is missing, it was a move, or the account's own read has not confirmed it yet.
"Did not fire" and "was never even looked at" must never be the same thing, so
every evaluation is written down, the silent ones with their reason.

**One sound per burst.**  Sixteen things land in one second when a chest opens.
That is one sound, for the most valuable of them, and the rest are in the fold
under the band.

**One item, never a stack.**  A drop is judged by what ONE of it is worth - the
unit of the one pricing of a drop (droprecord.drop_price) - so six Globs of
Ectoplasm at 17s 06c each never clear a 1g threshold together (block 24, section
2; his words of 25 September: "it should work for any item that runs into this
same issue").  The band and the log still say how many came and what the row is
worth.
"""

from __future__ import annotations

from .everywhere import NOT_PRICED

import datetime as _dt
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from gw2api.storage import replace_patiently

from .blackbox import Event
from .drops import Verdict

DIRNAME = "alerts"
FILENAME = "alerts.json"
LOG = "log.jsonl"
SOUNDS = "sounds"

#: How many rules there are.  Five, as in Black Box, and five is the number he
#: has always had: it is not a limit anybody reasoned to, it is his set.
HOW_MANY = 5

#: How close together two drops have to be to count as one burst.  A chest
#: opening lands its whole contents inside a second; a minute is generous and
#: still nothing like two separate drops.
BURST = _dt.timedelta(seconds=60)

#: Why an alert stayed silent.  Every one of these is written to the log beside
#: the drop it is about, because a silent alert nobody can explain is an alert
#: he stops trusting.
OFF = "the alert is switched off"
UNDER = "under every threshold that is on"
NO_PRICE = NOT_PRICED     # the words live in the one lookup (block 14, 4d)
NOT_TRADABLE = "it cannot be sold, so there is no price to clear a threshold"
LOUDER = "a louder one was already sounding for this burst"
NO_SOUND = "the sound file for this alert is missing"
NOT_A_DROP = "not a drop: {why}"
NOT_YET = "seen in game, and the account's own read has not confirmed it yet"

WHAT = ("Your drop alerts: five rules, each on or off on its own, each with its own "
        "threshold and its own sound. Yours: nothing Compass fetches ever changes this file.")


@dataclass
class Rule:
    """One alert.  Its number is a label, not a rank."""

    number: int
    on: bool = False
    #: What a drop has to be worth to clear it, in copper.
    threshold: int = 0
    #: The file he imported, by name, inside the sounds folder.
    sound: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"number": self.number, "on": self.on, "threshold": self.threshold,
                "sound": self.sound}

    @classmethod
    def read(cls, raw: Mapping[str, Any], number: int) -> "Rule":
        return cls(number=int(raw.get("number") or number), on=bool(raw.get("on")),
                   threshold=max(0, int(raw.get("threshold") or 0)),
                   sound=str(raw.get("sound") or ""))


@dataclass(frozen=True, slots=True)
class Fired:
    """One evaluation: the drop, the rule that sounded, or the reason none did.
    Slotted (block 29, section 2)."""

    at: str
    item_id: int | None
    name: str
    quantity: int
    worth: int | None
    character: str
    map_name: str
    rarity: str = ""
    icon: str = ""
    rule: int | None = None
    sound: str = ""
    silent_because: str = ""

    @property
    def sounded(self) -> bool:
        return self.rule is not None

    def to_dict(self) -> dict[str, Any]:
        return {"at": self.at, "item_id": self.item_id, "name": self.name,
                "quantity": self.quantity, "worth": self.worth, "character": self.character,
                "map": self.map_name, "rarity": self.rarity, "icon": self.icon,
                "rule": self.rule, "sound": self.sound,
                "silent_because": self.silent_because}


class Alerts:
    """His five rules, in one file he can read, and the log of what they did."""

    def __init__(self, rules: Iterable[Rule] = (), path: Path | None = None) -> None:
        found = {r.number: r for r in rules}
        self.rules: list[Rule] = [found.get(n) or Rule(number=n) for n in range(1, HOW_MANY + 1)]
        self.path = path

    # -- the file ------------------------------------------------------------

    @classmethod
    def file(cls, state_dir: str | Path) -> Path:
        return Path(state_dir) / DIRNAME / FILENAME

    @classmethod
    def sounds_dir(cls, state_dir: str | Path) -> Path:
        return Path(state_dir) / DIRNAME / SOUNDS

    @classmethod
    def log_file(cls, state_dir: str | Path) -> Path:
        return Path(state_dir) / DIRNAME / LOG

    @classmethod
    def load(cls, state_dir: str | Path) -> "Alerts":
        path = cls.file(state_dir)
        if not path.is_file():
            return cls(path=path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls(path=path)
        rows = raw.get("rules") if isinstance(raw, Mapping) else raw
        from . import records

        seen = records.note_loaded(path, raw if isinstance(raw, Mapping) else {"rules": rows}, "alerts")
        alerts = cls([Rule.read(r, n) for n, r in enumerate(rows or (), start=1)
                      if isinstance(r, Mapping)], path=path)
        alerts.records_seen = seen
        return alerts

    def save(self) -> Path | None:
        if self.path is None:
            return None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        from . import records

        payload = {"what": WHAT,
                   "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
                   "rules": [r.to_dict() for r in self.rules]}
        records.save_merged(self.path, payload, kind="alerts", before=getattr(self, "records_seen", None))
        return self.path

    def set(self, number: int, *, on: bool | None = None, threshold: int | None = None,
            sound: str | None = None) -> Rule:
        rule = self.rule(number)
        if on is not None:
            rule.on = bool(on)
        if threshold is not None:
            rule.threshold = max(0, int(threshold))
        if sound is not None:
            rule.sound = str(sound)
        self.save()
        return rule

    def rule(self, number: int) -> Rule:
        number = int(number)
        if not 1 <= number <= HOW_MANY:
            raise ValueError(f"there are {HOW_MANY} alerts, numbered 1 to {HOW_MANY}")
        return self.rules[number - 1]

    @property
    def any_on(self) -> bool:
        return any(r.on for r in self.rules)

    # -- deciding ------------------------------------------------------------

    def which(self, worth: int | None, *, have_sound: Any = None) -> tuple[Rule | None, str]:
        """The rule a drop of this worth clears, or why none did.

        ``worth`` is what ONE item of the drop is worth, never the stack's total
        (block 24, section 2).  The highest threshold it clears is the one that sounds.  "Highest" is
        about the numbers he typed and says nothing about which alert matters:
        they are five separate rules, and their numbers are labels.
        """
        on = [r for r in self.rules if r.on]
        if not on:
            return None, OFF
        if worth is None:
            return None, NO_PRICE
        cleared = [r for r in on if worth >= r.threshold]
        if not cleared:
            return None, UNDER
        best = max(cleared, key=lambda r: (r.threshold, r.number))
        if have_sound is not None and not have_sound(best):
            return None, NO_SOUND
        return best, ""


def evaluate(events: Sequence[tuple[Event, Verdict]], alerts: Alerts, *,
             have_sound: Any = None) -> list[Fired]:
    """What the alerts did about each of these drops, sounding included.

    Every row is judged, and a row that sounded nothing carries the reason it
    did not.  The list comes back oldest first, which is the order it happened
    in and the order the log is written in.
    """
    ordered = sorted(events, key=lambda pair: (pair[0].occurred_at, pair[0].id))
    out = [_judge(event, verdict, alerts, have_sound=have_sound) for event, verdict in ordered]

    # One sound per burst.  Which one it is cannot be decided as they arrive:
    # the best of a burst may be its last.  So the burst is gathered first, and
    # then all but its most valuable - by one item's worth - are silenced.
    sounding = [(index, ordered[index][0]) for index in range(len(ordered)) if out[index].sounded]
    for group in bursts(sounding):
        best = loudest(group)
        for index, _ in group:
            if index != best:
                out[index] = louder(out[index])
    return out


def bursts(sounding: Sequence[tuple[Any, Event]]) -> list[list[tuple[Any, Event]]]:
    """The drops that clear a threshold, in the order they landed (their time, then
    their place in the day), grouped into bursts: a burst is a minute from its first.
    The one grouping - ``evaluate``'s, and the kept day's (block 29, section 2)."""
    groups: list[list[tuple[Any, Event]]] = []
    started: _dt.datetime | None = None
    for rank, event in sounding:
        at = event.at()
        if at is None:
            continue
        if started is None or (at - started) > BURST:
            groups.append([])
            started = at
        groups[-1].append((rank, event))
    return groups


def loudest(group: Sequence[tuple[Any, Event]]) -> Any:
    """The one of a burst that sounds: the most valuable by one item's worth, the later
    of two worth the same."""
    return max(group, key=lambda one: (one_item(one[1]) or 0, one[0]))[0]


def louder(fired: Fired) -> Fired:
    """A drop that cleared a threshold, silent because a louder one of its burst sounded."""
    return Fired(**{**fired.to_dict_kwargs(), "rule": None, "sound": "", "silent_because": LOUDER})


@dataclass
class Burst:
    """The burst a drop heard at once belongs to (block 17, section 6): the drops of
    it that cleared a threshold so far, in the order they landed."""

    started: _dt.datetime | None = None
    members: list[tuple[Any, Event]] = field(default_factory=list)
    landed: int = 0


def at_once(events: Sequence[tuple[Event, Verdict]], alerts: Alerts, burst: Burst, *,
            have_sound: Any = None) -> list[Fired]:
    """What the alerts do about drops the moment they are heard (block 17, section 6).

    Each row is judged exactly as ``evaluate`` judges it, every silence with its
    reason, and by ``evaluate``'s own burst rule over the burst as it stands - so what
    one drop decides the moment it lands is what the day judged whole says of it at
    that moment (block 29, section 2).  The one that sounds is the most valuable of
    the burst so far: a louder one interrupts; a quieter one is silent."""
    ordered = sorted(events, key=lambda pair: (pair[0].occurred_at, pair[0].id))
    out = [_judge(event, verdict, alerts, have_sound=have_sound) for event, verdict in ordered]
    mine = []
    for index, (event, _) in enumerate(ordered):
        if not out[index].sounded:
            continue
        at = event.at()
        if at is None:
            continue
        if burst.started is None or (at - burst.started) > BURST:
            burst.started, burst.members = at, []
        burst.landed += 1
        rank = (burst.landed, index)
        burst.members.append((rank, event))
        mine.append((index, rank))
    if mine:
        best = loudest(burst.members)
        for index, rank in mine:
            if rank != best:
                out[index] = louder(out[index])
    return sorted(out, key=lambda one: (one.at, -(one.worth or 0)))


#: Why a thing that is not an item never sounds.  "Not a drop: it is not a drop"
#: told him nothing, and it was what Astral Acclaim, Volatile Magic and Unbound
#: Magic all read.  Every other reason on that list says something; so does this.
#: The Drops tab's words for a wallet currency, and the alerts panel's - one
#: thing, one wording (block 15, section 1b; list item 86).  The rows the log
#: holds from before this say A_CURRENCY_BEFORE and are read as the same.
A_WALLET_CURRENCY = "a wallet currency"
A_CURRENCY = A_WALLET_CURRENCY
A_CURRENCY_BEFORE = "it is a currency, not an item"
COIN_ITSELF = "it is coin"
NOT_AN_ITEM = "it is not an item that can drop"


def _what_it_is(event: Event) -> str:
    """What this row is, where nothing else said why it is not a drop."""
    if event.entity_kind == "currency":
        return COIN_ITSELF if event.is_coin else A_CURRENCY
    return NOT_AN_ITEM


def one_item(event: Event) -> int | None:
    """What ONE item of a drop is worth - the unit the one pricing gave it - which is
    what every threshold and every "louder" compares (block 24, section 2).  None
    where nothing priced it."""
    unit = event.unit_price_copper
    return int(unit) if unit is not None else None


def _judge(event: Event, verdict: Verdict, alerts: Alerts, *, have_sound: Any = None) -> Fired:
    base = dict(at=event.occurred_at, item_id=event.entity_id, name=event.name,
                quantity=event.quantity, worth=event.worth, character=event.character,
                map_name=event.map_name, rarity=event.rarity, icon=event.icon_url)
    if not verdict.is_drop:
        # An infusion swapped out of a slot says "taken out of your gear" here, not
        # the whole of its words (block 21, section 1).
        why = getattr(verdict, "reason", "") or verdict.says or verdict.waiting or _what_it_is(event)
        return Fired(**base, silent_because=NOT_A_DROP.format(why=why))
    if not verdict.confirmed:
        return Fired(**base, silent_because=NOT_YET)
    if event.tradable is False and event.worth is None:
        return Fired(**base, silent_because=NOT_TRADABLE)
    # The row's worth stays on what is written down; the rules judge one item.
    rule, why = alerts.which(one_item(event), have_sound=have_sound)
    if rule is None:
        return Fired(**base, silent_because=why)
    return Fired(**base, rule=rule.number, sound=rule.sound)


def _kwargs(self: Fired) -> dict[str, Any]:
    return {"at": self.at, "item_id": self.item_id, "name": self.name,
            "quantity": self.quantity, "worth": self.worth, "character": self.character,
            "map_name": self.map_name, "rarity": self.rarity, "icon": self.icon,
            "rule": self.rule, "sound": self.sound, "silent_because": self.silent_because}


Fired.to_dict_kwargs = _kwargs        # type: ignore[attr-defined]


#: What a row of the log is about.  Every row written before 2026-09-15 is a
#: drop, and rows with no kind at all are read as drops for that reason.
KIND_DROP = "drop"
#: ...and a watch condition on the Market screen coming true.  The same file
#: because it is the same question - "what happened while I was not looking" -
#: and the Command Center's quiet line counts both out of it.
KIND_WATCH = "watch"


def write_watch_met(state_dir: str | Path, rows: Sequence[Mapping[str, Any]]) -> Path:
    """Append a watch condition coming true, with the numbers that decided it.

    Nothing sounds and nothing pops up.  This is written down so the Command
    Center's one quiet line can say "since you last looked, 2 watch conditions
    met", and for no other reason.
    """
    path = Alerts.log_file(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    when = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
    with path.open("a", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps({"kind": KIND_WATCH, "at": when, **dict(row),
                                  "written_at": when}) + chr(10))
    return path


def write_log(state_dir: str | Path, fired: Sequence[Fired]) -> Path:
    """Append every evaluation, the silent ones included.

    Append-only: what the alerts did is a record, and a record that is rewritten
    is not one.
    """
    path = Alerts.log_file(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    when = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
    with path.open("a", encoding="utf-8") as out:
        for one in fired:
            out.write(json.dumps({**one.to_dict(), "written_at": when}) + "\n")
    return path


class LogFile:
    """The alerts' log as a window writes it: opened once and kept open, each judgement
    appended and flushed (block 29, section 2) - under his festival hour the log was
    opened, with a folder made for it, for every drop heard.  The same lines, in the same
    shape, as ``write_log``'s."""

    def __init__(self, state_dir: str | Path) -> None:
        import threading

        self.path = Alerts.log_file(state_dir)
        self._handle: Any = None
        self._lock = threading.Lock()
        #: How many times the file was opened: for the tests.
        self.opened = 0

    def write(self, fired: Sequence[Fired]) -> Path:
        if not fired:
            return self.path
        when = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
        text = "".join(json.dumps({**one.to_dict(), "written_at": when}) + "\n" for one in fired)
        with self._lock:
            if self._handle is None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._handle = self.path.open("a", encoding="utf-8")
                self.opened += 1
            try:
                self._handle.write(text)
                self._handle.flush()
            except (OSError, ValueError):
                # A handle that went bad is let go: the next write opens the file again.
                handle, self._handle = self._handle, None
                try:
                    handle.close()
                except (OSError, ValueError):
                    pass
                raise
        return self.path

    def close(self) -> None:
        with self._lock:
            handle, self._handle = self._handle, None
        if handle is not None:
            try:
                handle.close()
            except (OSError, ValueError):
                pass

    def __del__(self) -> None:
        handle = getattr(self, "_handle", None)
        if handle is not None:
            try:
                handle.close()
            except (OSError, ValueError):
                pass


def read_log(state_dir: str | Path, *, limit: int = 200,
             kind: str = KIND_DROP, since: str = "") -> list[dict[str, Any]]:
    """The last evaluations of one kind, newest first.

    ``kind`` because two different things are written down here now, and the
    screen that shows what the drop alerts did must not find a watch condition
    among them.  A row with no kind is a drop: every row written before
    2026-09-15 is one.
    """
    path = Alerts.log_file(state_dir)
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if str(row.get("kind") or KIND_DROP) != kind:
            continue
        if since and str(row.get("at") or "") <= since:
            break
        out.append(row)
        if len(out) >= limit:
            break
    return out


__all__ = ["Alerts", "Rule", "Fired", "evaluate", "at_once", "Burst", "one_item", "bursts", "loudest", "louder",
           "LogFile", "write_log", "write_watch_met", "read_log",
           "KIND_DROP", "KIND_WATCH", "HOW_MANY", "BURST",
           "OFF", "UNDER", "NO_PRICE", "NOT_TRADABLE", "LOUDER", "NO_SOUND", "NOT_A_DROP",
           "NOT_YET", "DIRNAME", "FILENAME", "LOG", "SOUNDS", "WHAT",
           "A_CURRENCY", "A_CURRENCY_BEFORE", "A_WALLET_CURRENCY", "COIN_ITSELF", "NOT_AN_ITEM"]
