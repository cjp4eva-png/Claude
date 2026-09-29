"""DEDICATED-PC folds in what the other PCs wrote down, once a minute.

Step 6, block 3, section 4.  A window on another PC never writes his master files: it
writes what it changed to its own journal and publishes that journal to the mirror at
``peers/<MACHINE>/changes.jsonl`` (see ``compass.records`` and ``compass.local_copy``).

Here, beside the recorder's other jobs, every peer journal is read and the lines above
the last merged seq for that machine are applied to his files on this PC by the same
rule as any other write: lock, read, merge, write.  Every applied line is logged in
plain words - "merged from CHINO-DESKTOP: project Aurora priority High -> Low (changed
14:31)" - and what has been merged is published as ``owner/merged.json``, so a viewer
can count what is still waiting and trim its journal.
"""

from __future__ import annotations

from .words import counted

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Callable, Mapping

from gw2api.observability import fields
from gw2api.storage import write_json_atomically

from . import nas, records, shared
from .publish import PEERS_DIRNAME, published_root

#: Where this PC writes down what it has merged, and where it is published.
MERGED_DIRNAME = "peers"
MERGED_FILENAME = "merged.json"

#: How often the log says that a change is waiting for a newer Compass here.
#: Once when it is first met, then once an hour: the merge runs every minute,
#: and a line that waits until the owner updates this PC would otherwise write
#: fourteen hundred identical warnings a day.
SAY_IT_AGAIN_SECONDS = 3600.0

#: What waits and why, in the words the viewer's band and the health window's
#: recorder row BOTH use: one sentence, from one source (block 9, section 1).
WAITING = "{count} change{s} waiting for {machine} since {clock} - it needs a newer Compass there"
#: ...and the log's own line, which names the file so it can be acted on.
WAITING_LOG = ("{count} change{s} from {machine} {verb} for a version of Compass that knows "
               "{file} (since {clock})")


def _clock(stamp: Any) -> str:
    """A time of day in his own clock, or "?"."""
    text = str(stamp or "").strip().replace("Z", "+00:00")
    if not text:
        return "?"
    try:
        at = _dt.datetime.fromisoformat(text)
    except ValueError:
        return "?"
    if at.tzinfo is None:
        at = at.replace(tzinfo=_dt.timezone.utc)
    return at.astimezone().strftime("%H:%M")


def waiting_words(waiting: Any, machine: str) -> str:
    """"1 change waiting for CHINO-DESKTOP since 18:22 - it needs a newer Compass there".

    ``waiting`` is one machine's row out of ``merged.json``.  Empty for nothing.
    """
    if not isinstance(waiting, Mapping):
        return ""
    count = int(waiting.get("count") or 0)
    if count <= 0:
        return ""
    return WAITING.format(count=f"{count:,}", s="s" if count > 1 else "",
                          machine=machine, clock=_clock(waiting.get("since")))


def _place_of(held: Mapping[str, Any]) -> Any:
    """Where taking stood in a file, as kept in merged.json ("track_held")."""
    from .follow import Place

    return Place(where=int(held.get("where") or 0), head=str(held.get("head") or "").encode("utf-8"),
                 last=str(held.get("last") or "").encode("utf-8"), ident=tuple(held.get("ident") or ()))


def _held_at(place: Any, size: int, mtime: int, here: int) -> dict[str, Any]:
    """The identity a file was taken at, for merged.json: its size and time as listed, where taking stands in
    it, and how big the copy here was after it - a copy found smaller (or gone) is made whole again."""
    return {"size": int(size), "mtime": int(mtime), "where": int(place.where),
            "head": place.head.decode("utf-8", "replace"), "last": place.last.decode("utf-8", "replace"),
            "ident": list(place.ident), "here": int(here)}


def _keys_held(path: Path) -> set[bytes]:
    """What names each line this PC holds of a day file (``follow.line_key``); nothing when there is no copy."""
    from .follow import line_key

    try:
        data = path.read_bytes()
    except OSError:
        return set()
    return {line_key(line) for line in data.split(b"\n") if line.strip()}


def merged_path(settings: Any) -> Path:
    return Path(settings.storage.state_directory) / MERGED_DIRNAME / MERGED_FILENAME


def read_merged(settings: Any) -> dict[str, Any]:
    try:
        said = shared.read_json(merged_path(settings))
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def _now() -> _dt.datetime:
    from gw2api.clock import utc_now

    return utc_now()


class PeerMerge:
    """One pass of the merge job, and the words for the health file."""

    def __init__(self, settings: Any, *, log: Any, now: Callable[[], _dt.datetime] | None = None) -> None:
        self.settings = settings
        self.log = log
        self.now = now or _now
        self.root = published_root(settings)
        self.state = Path(settings.storage.state_directory)
        self.merged: dict[str, Any] = read_merged(settings)
        self.last_words = ""
        #: Where taking stands in each PC's karma day files, read off the master (block DR1, 1).
        from .karma.record import Taker

        self.karma = Taker(self.state)

    # -- one pass -----------------------------------------------------------------

    def look(self) -> dict[str, Any]:
        """Read every peer's journal and apply what is new.  Raises nothing."""
        said: dict[str, Any] = {"machines": {}, "applied": 0, "skipped": 0, "waiting": 0}
        if self.root is None:
            return said
        mine = records.machine_now()
        try:
            folders = nas.look(self.root / PEERS_DIRNAME,
                               lambda p: sorted(f.name for f in Path(p).iterdir() if f.is_dir()), seconds=10)
        except OSError:
            return said                                   # the NAS is not answering; nothing is lost
        machines = (self.merged.setdefault("machines", {}))
        for machine in folders:
            if machine.upper() == mine.upper():
                continue
            # That PC's own track (block 16, section 6): appended, not journalled.
            track = self._take_the_track(machine)
            if track:
                said.setdefault("track", {})[machine] = track
            # The karma add-on's lines from that PC (block DR1, section 1): the track's road.
            karma = self._take_the_karma(machine)
            if karma:
                said.setdefault("karma", {})[machine] = karma
            path = self.root / PEERS_DIRNAME / machine / records.JOURNAL_FILENAME
            known = int((machines.get(machine) or {}).get("seq") or 0)
            try:
                lines = nas.look(path, lambda p: records.read_journal(p, after=known), seconds=30)
            except OSError:
                continue
            applied = skipped = 0
            waited: dict[str, Any] | None = None
            for at, line in enumerate(lines):
                try:
                    words = records.apply_line(self.state, line, settings=self.settings, log=self.log)
                except records.UnknownKind as unknown:
                    # A change this version has never heard of: the OTHER PC is on a
                    # newer Compass.  The cursor stays where it is, this turn and every
                    # turn, and the lines behind it wait with it in their own order -
                    # skipping it moved the cursor past it for ever and lost it (block
                    # 9, section 1).
                    waited = self._waits(machine, unknown, line, len(lines) - at)
                    break
                except Exception as exc:  # noqa: BLE001 - one line is never why the job stops
                    # Broken beyond reading: no record and no tombstone, or a record
                    # that will not merge.  Broken for ever, so it is skipped and the
                    # cursor moves on, as it always has.
                    self.log.warning("a change from %s could not be applied %s", machine,
                                     fields(seq=line.get("seq"), error=f"{exc.__class__.__name__}: {exc}"))
                    skipped += 1
                    machines[machine] = {**(machines.get(machine) or {}),
                                         "seq": int(line.get("seq") or known),
                                         "merged_at": self.now().isoformat()}
                    continue
                if words:
                    self.log.info("merged from %s: %s", machine, words)
                    applied += 1
                else:
                    skipped += 1
                machines[machine] = {**(machines.get(machine) or {}),
                                     "seq": int(line.get("seq") or known),
                                     "merged_at": self.now().isoformat()}
            # Nothing waits any more: the version that knows the kind is running.
            row = machines.setdefault(machine, {"seq": known})
            if waited is None:
                if row.pop("waiting", None) is not None:
                    self.log.info("nothing from %s is waiting for a newer Compass here", machine)
            else:
                row["waiting"] = waited
            if lines:
                said["machines"][machine] = {"lines": len(lines), "applied": applied, "skipped": skipped,
                                             "seq": int(row.get("seq") or 0),
                                             "waiting": int((waited or {}).get("count") or 0)}
                said["applied"] += applied
                said["skipped"] += skipped
                said["waiting"] += int((waited or {}).get("count") or 0)
                self.log.info("merged %s", fields(machine=machine, lines=len(lines), applied=applied,
                                                  skipped=skipped,
                                                  waiting=int((waited or {}).get("count") or 0) or None))
        self.merged["written_at"] = self.now().isoformat()
        self.merged["what"] = ("What this PC has folded in from the other PCs' journals: the last line of "
                               "each machine's journal it has merged, and when. A machine with a "
                               "\"waiting\" row has written changes this version of Compass does not "
                               "understand; they are kept, in order, until a version that does runs here.")
        try:
            merged_path(self.settings).parent.mkdir(parents=True, exist_ok=True)
            write_json_atomically(merged_path(self.settings), self.merged)
        except OSError as exc:
            self.log.warning("what was merged could not be written down %s", fields(error=str(exc)))
        self.last_words = self.words(said)
        return said

    def _take_the_track(self, machine: str) -> int:
        """The new whole lines of that PC's own track, appended to the same path here.

        ``state/positions/own/<MACHINE>/<day>.jsonl``, beside the track the
        recorder writes from the packets it hears (block 16, section 6).  What has
        been taken of each NAS day file is kept, in bytes, in this PC's merged.json
        under the machine's "track" - which the viewer reads to tidy the NAS - and
        beside it, under "track_held", the identity each file was taken at: its
        size, its time, its first line, its last line and its identity on its
        volume (block 34, section 11a; the check of 687be43, Finding 7: a size-only
        fallback gave a place with no first line, no last line and no identity, so a
        day file rewritten twice took 9 duplicate or broken rows, a rewrite of the
        same size was never looked at, and with the copy gone only the tail was
        taken).  Now a file whose size, time or identity moved is looked at - a
        rewrite of the same size too; one that only grew, its first line and the last
        line taken still where they were, is read on from there; any other change
        reads the file whole and takes only the lines this PC does not hold yet, by
        what names each line (``follow.line_key``) - so no line is taken twice and
        none is lost, the copy here gone or not.  Returns how many rows were taken.
        Raises nothing.
        """
        from .follow import Taken, follow, line_key, replaced_words, the_end
        from .maps.own import TRACK_DIRNAME, append_bytes, own_folder

        source_dir = self.root / PEERS_DIRNAME / machine / TRACK_DIRNAME

        def listing(p: str) -> list[tuple[str, int, int]]:
            if not Path(p).is_dir():
                return []
            found = []
            for f in Path(p).glob("????-??-??.jsonl"):
                stat = f.stat()
                found.append((f.name, stat.st_size, stat.st_mtime_ns))
            return sorted(found)

        try:
            days = nas.look(source_dir, listing, seconds=10)
        except OSError:
            return 0
        row = (self.merged.setdefault("machines", {})).setdefault(machine, {})
        taken: dict[str, int] = {name: int(n) for name, n in (row.get("track") or {}).items()}
        held: dict[str, dict[str, Any]] = {name: dict(v) for name, v in (row.get("track_held") or {}).items()
                                           if isinstance(v, Mapping)}
        rows = 0
        for name, size, mtime in days:
            was = held.get(name)
            mine = own_folder(self.state, machine) / name
            try:
                here = mine.stat().st_size
            except OSError:
                here = -1                                # the copy here is gone
            short = was is not None and here < int(was.get("here") or 0)
            if was is not None and was.get("size") == size and was.get("mtime") == mtime and not short:
                continue                                 # not moved since it was taken, the copy here whole

            def read(p: str, was=None if short else was):  # noqa: ANN001, ANN202
                if was is not None:
                    now, got = follow(p, _place_of(was))
                    if not got.replaced:
                        return now, got.lines, False     # it only grew: the new lines
                now = the_end(p)
                with open(p, "rb") as handle:
                    whole = handle.read(now.where)
                return now, (whole[:-1].split(b"\n") if whole else []), True

            try:
                now, lines, whole = nas.look(source_dir / name, read, seconds=30)
            except OSError:
                continue
            if whole:
                have = _keys_held(mine)
                new, seen = [], set()
                for line in lines:
                    key = line_key(line)
                    if not line.strip() or key in have or key in seen:
                        continue
                    seen.add(key)
                    new.append(line)
                if was is not None:
                    self.log.info("%s", replaced_words(f"the track from {machine} {name}",
                                                       Taken(lines=new, replaced=True, held=len(lines) - len(new))))
                elif new:
                    self.log.info("the track from %s %s was read whole: %s already held here, %s new", machine, name,
                                  counted(len(lines) - len(new), "line"), f"{len(new):,}")
            else:
                new = lines
            if new:
                try:
                    append_bytes(mine, b"".join(line + b"\n" for line in new))
                except OSError as exc:
                    self.log.warning("the track from %s could not be kept %s", machine,
                                     fields(day=name, error=str(exc)))
                    continue
            taken[name] = now.where
            try:
                here = mine.stat().st_size
            except OSError:
                here = 0
            held[name] = _held_at(now, size, mtime, here)
            rows += len(new)
        present = {name for name, _, _ in days}
        if taken or row.get("track"):
            row["track"] = {name: n for name, n in taken.items() if name in present}
        if held or row.get("track_held"):
            row["track_held"] = {name: v for name, v in held.items() if name in present}
        if rows:
            self.log.info("track taken %s", fields(machine=machine, rows=rows))
        return rows

    def _take_the_karma(self, machine: str) -> int:
        """The new whole lines of that PC's karma add-on files, into the master record "karma"
        (block DR1, section 1): ``peers/<MACHINE>/karma/<day>.jsonl`` on the NAS, taken into
        ``state/karma/<day>.jsonl`` here - every line as the add-on wrote it, marked with the PC
        and the time it was taken (compass.karma.record).

        Where taking stands in each NAS day file is read off the master itself, and followed
        by the one follower rule (block 31, section 4): a NAS file written anew is noticed by
        what it is, and none of its lines the master holds is taken again.  What has been taken
        of each NAS file is written down in merged.json under the machine's "karma", in bytes,
        as the track's is - the viewer reads it to tidy the NAS.  Returns how many lines were
        taken.  Raises nothing."""
        from .follow import follow, replaced_words
        from .karma.record import DAY_GLOB, DIRNAME

        source_dir = self.root / PEERS_DIRNAME / machine / DIRNAME

        def listing(p: str) -> list[tuple[str, int]]:
            if not Path(p).is_dir():
                return []
            return sorted((f.name, f.stat().st_size) for f in Path(p).glob(DAY_GLOB))

        try:
            days = nas.look(source_dir, listing, seconds=10)
        except OSError:
            return 0
        row = (self.merged.setdefault("machines", {})).setdefault(machine, {})
        taken: dict[str, int] = {name: int(n) for name, n in (row.get("karma") or {}).items()}
        lines = 0
        for name, size in days:
            place = self.karma.place(machine, name)
            if size == place.where and taken.get(name) == size:
                continue

            def read(p: str, place=place):  # noqa: ANN001, ANN202
                return follow(p, place)

            try:
                now, got = nas.look(source_dir / name, read, seconds=30)
            except OSError:
                continue
            if got.replaced and (got.lines or not got.matched):
                self.log.info("%s", replaced_words(f"the karma add-on's file from {machine} {name}", got))
            if got.lines:
                try:
                    self.karma.take(machine, name, got.lines, now, self.now().isoformat())
                except OSError as exc:
                    self.log.warning("the karma lines from %s could not be kept %s", machine,
                                     fields(day=name, error=str(exc)))
                    continue
                lines += len(got.lines)
            taken[name] = now.where
        present = {name for name, _ in days}
        if taken or row.get("karma"):
            row["karma"] = {name: n for name, n in taken.items() if name in present}
        if lines:
            self.log.info("karma lines taken %s", fields(machine=machine, lines=lines))
        return lines

    def _waits(self, machine: str, unknown: Any, line: Any, behind: int) -> dict[str, Any]:
        """What waits, when it was first met, and the log line - once an hour.

        ``behind`` counts this line and every line behind it: they all wait, in
        their own order, because a journal is read in order and a change made
        after another may depend on it.
        """
        was = ((self.merged.get("machines") or {}).get(machine) or {}).get("waiting") or {}
        first = int(line.get("seq") or 0)
        # First met now, or still the same line as last time: the time it was first
        # met is kept, so "since 18:22" stays 18:22 however long it waits.
        same = int(was.get("first_seq") or 0) == first and str(was.get("file") or "") == unknown.file
        since = str(was.get("since") or "") if same else self.now().isoformat()
        said_at = str(was.get("said_at") or "") if same else ""
        waiting = {"count": behind, "first_seq": first, "kind": unknown.kind,
                   "file": unknown.file, "since": since or self.now().isoformat()}
        if self._due_to_say(said_at):
            self.log.warning(WAITING_LOG.format(
                count=f"{behind:,}", s="s" if behind > 1 else "", machine=machine,
                verb="wait" if behind > 1 else "waits", file=unknown.file,
                clock=_clock(waiting["since"])))
            waiting["said_at"] = self.now().isoformat()
        else:
            waiting["said_at"] = said_at
        return waiting

    def _due_to_say(self, said_at: str) -> bool:
        if not said_at:
            return True                                   # never said: say it now
        try:
            last = _dt.datetime.fromisoformat(said_at)
        except ValueError:
            return True
        if last.tzinfo is None:
            last = last.replace(tzinfo=_dt.timezone.utc)
        return (self.now() - last).total_seconds() >= SAY_IT_AGAIN_SECONDS

    def waiting(self) -> dict[str, dict[str, Any]]:
        """Every machine with changes waiting for a newer Compass here."""
        out: dict[str, dict[str, Any]] = {}
        for machine, row in (self.merged.get("machines") or {}).items():
            said = (row or {}).get("waiting") or {}
            if int(said.get("count") or 0) > 0:
                out[machine] = dict(said)
        return out

    def words(self, said: dict[str, Any] | None = None) -> str:
        """"merged 2 change(s) from CHINO-DESKTOP", or "nothing waiting"."""
        said = said or {}
        by_machine = said.get("machines") or {}
        held = [waiting_words(row, machine) for machine, row in self.waiting().items()]
        if not by_machine:
            return " · ".join(held) or "nothing waiting from another PC"
        return " · ".join([f"merged {counted(row.get('applied', 0), 'change')} from {machine}"
                           for machine, row in by_machine.items()] + [w for w in held if w])

    def to_health(self) -> dict[str, Any]:
        return {"words": self.last_words or "nothing waiting from another PC",
                "machines": (self.merged.get("machines") or {}),
                # What waits for a newer Compass here, in the words the viewer's
                # band uses too: one source for both (block 9, section 1).
                "waiting": self.waiting(),
                "waiting_words": " · ".join(w for w in
                                            (waiting_words(row, machine)
                                             for machine, row in self.waiting().items()) if w),
                "written_at": self.merged.get("written_at")}


def waiting_here(settings: Any) -> dict[str, dict[str, Any]]:
    """Every machine whose changes wait for a newer Compass on THIS PC.

    Read off what was written down rather than worked out again, so the health
    window and the merge job say the same thing.
    """
    out: dict[str, dict[str, Any]] = {}
    for machine, row in (read_merged(settings).get("machines") or {}).items():
        said = (row or {}).get("waiting") or {}
        if int(said.get("count") or 0) > 0:
            out[machine] = dict(said)
    return out


def waiting_for_this_pc(settings: Any, machine: str) -> list[dict[str, Any]]:
    """What that PC has written down that this one has not merged (read on the mirror)."""
    root = published_root(settings)
    if root is None:
        return []
    known = int(((read_merged(settings).get("machines") or {}).get(machine) or {}).get("seq") or 0)
    path = root / PEERS_DIRNAME / machine / records.JOURNAL_FILENAME
    try:
        return nas.look(path, lambda p: records.read_journal(p, after=known), seconds=10)
    except OSError:
        return []


__all__ = ["PeerMerge", "read_merged", "merged_path", "waiting_for_this_pc", "waiting_here",
           "waiting_words", "MERGED_DIRNAME", "MERGED_FILENAME", "WAITING", "WAITING_LOG",
           "SAY_IT_AGAIN_SECONDS"]
