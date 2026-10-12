"""What the health window shows: one page, read from what is already written.

Nothing here asks the network or the game.  The recorder, the puller and the
refresh job each write a health file every minute; the reference manifest says
what is loaded; Windows says which processes exist; the NAS folder says when
each computer last backed its drops up; Task Scheduler says when the backup and
the combine last ran and what they returned.  This module reads those and says
what they add up to, in the owner's words.

Two rules run through all of it, both learned the hard way on 2026-09-11 when a
log stopped and nothing noticed for a day:

* **Every line is an outcome, never a log.**  "Alive" means the process is in
  the process list *and* its health file is younger than its heartbeat allows.
  A program that stopped writing is not quiet, it is a fault.
* **Silence is said, never guessed.**  A file that cannot be read puts that
  sentence on its own line; it never leaves a blank, and it never fills the gap
  with the last number anybody saw.
"""

from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import os
import sqlite3
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from gw2api.settings import Settings

from . import shared
from .manifest import MANIFEST_FILENAME, Manifest, parse_time
from .processes import look_at, machine_name, pid_in
from .version import KEY as COMMIT_KEY, alive_since, running_commit, said_by

#: All three write a heartbeat every minute; three missed ones is a fault, not a
#: slow minute.  The recorder's wait is capped at sixty seconds for exactly this.
HEARTBEAT_ALLOWANCE = _dt.timedelta(minutes=3)

#: How long the window's own answer is reused, so the page and the watcher that
#: flashes the taskbar do not read the archive twice a minute between them.
CACHE_SECONDS = 5.0

#: Where each computer keeps its own copy, used only when no setting says
#: otherwise.  Which archive Compass reads is one decision, and it is
#: ``drops.archive_path`` - the same setting the Drops tab reads, whose default
#: is the NAS copy of the combined archive.  This window used to hard-code the
#: local copy, so the two screens could and did disagree about the newest drop.
ARCHIVE_ENV = "LOCALAPPDATA"
ARCHIVE_PARTS = ("BlackBoxArchive", "archive.db")
BACKUP_TASK = "GW2 Black Box - backup to NAS"
COMBINE_TASK = "GW2 Black Box - combine every PC"
#: When those two run on DEDICATED-PC: the backups every two hours at ten past, the
#: combine every three hours at forty past.  A viewer has neither task - it read
#: "there is no scheduled task called ... on this computer" and called it a problem -
#: so it works the times out from the NAS copies and this clock instead (block 3, 7.5).
#: (every so many hours, at this minute, on hours that leave this remainder): his
#: backups run at 18:10, 20:10 ... and his combine at 16:40, 19:40 ...
BACKUP_EVERY_HOURS, BACKUP_MINUTE, BACKUP_ANCHOR = 2, 10, 0
COMBINE_EVERY_HOURS, COMBINE_MINUTE, COMBINE_ANCHOR = 3, 40, 1

#: Computers that have been renamed, old name -> the name they have now.
#:
#: The drop archive files every drop under whatever Windows called the machine
#: at the time, and it is never rewritten: those rows are the history.
#: CHINO-DESKTOP was called GAMING-PC until it was renamed in mid-August 2026,
#: so its first 1.5 million drops are filed under the old name.  A screen that
#: showed both would be showing two computers that do not exist, so the old
#: name is folded into the new one here, on the way to the screen, and never
#: appears on it.
RENAMED_MACHINES = {"GAMING-PC": "CHINO-DESKTOP"}

FOOTER = ("Reads the health files every minute. A line turns red the moment a program stops "
          "answering, with the time it stopped, and the taskbar button flashes.")


# --------------------------------------------------------------- the shapes --

@dataclass
class Chip:
    """The word on the right of a row, and how it reads."""

    word: str
    tone: str = "ok"                       # ok | busy | warn | bad


@dataclass
class Row:
    """One program, or one part of the drop feed."""

    key: str
    name: str
    chip: Chip
    saying: str = ""                       # the white line
    notes: list[str] = field(default_factory=list)     # the grey lines
    problem: bool = False
    #: The white line in the muted colour: a program he stopped himself (block 23, 3d).
    muted: bool = False
    #: A second white line under the first, in its colour: the stopped recorder's
    #: "nothing is recorded until you start it again" (the picture's page 1, block 24).
    also: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "name": self.name, "chip": self.chip.word, "tone": self.chip.tone,
                "saying": self.saying, "notes": list(self.notes), "problem": self.problem,
                "muted": self.muted, "also": self.also}


@dataclass
class Cell:
    """One of the four data cells."""

    key: str
    label: str
    value: str
    detail: str = ""
    problem: bool = False
    #: A line across the page rather than one of the paired cells.
    wide: bool = False
    #: The value in the muted colour: nothing is wrong, it is on its way (the keeper's first round, block 37, 4).
    muted: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "value": self.value,
                "detail": self.detail, "problem": self.problem, "wide": self.wide, "muted": self.muted}


# ------------------------------------------------------------- small words --

def when(stamp: Any) -> str:
    """A time as a person reads it off a clock: 23:47."""
    parsed = parse_time(str(stamp)) if stamp else None
    return parsed.astimezone().strftime("%H:%M") if parsed else "?"


def day_and_month(stamp: Any) -> str:
    """10 September."""
    parsed = parse_time(str(stamp)) if stamp else None
    if parsed is None:
        return "an unknown day"
    local = parsed.astimezone()
    return f"{local.day} {local:%B}"


def ago(stamp: Any, now: _dt.datetime) -> str:
    """"2 min ago", "3 h ago", "3 days ago" - what the four cells show."""
    from .screens.ages import ahead_words

    parsed = parse_time(str(stamp)) if stamp else None
    if parsed is None:
        return "never"
    ahead = ahead_words(stamp, now)
    if ahead:
        return ahead
    minutes = max(0.0, (now - parsed).total_seconds() / 60.0)
    if minutes < 1.5:
        return "just now"
    if minutes < 90:
        from .words import minutes_ago  # the one rounding: down (block 35, 7c)
        return minutes_ago(minutes)
    if minutes < 48 * 60:
        return f"{minutes / 60:.0f} h ago"
    return f"{minutes / 1440:.0f} days ago"


def _megabytes(value: float | None) -> str:
    return f"{value:,.0f} MB" if value is not None else "memory not recorded"


def _plainly(name: str) -> str:
    return str(name or "").replace("api-", "").replace("-", " ")


#: The last time each health file read whole, by path, for "last good HH:MM".
_LAST_GOOD: dict[str, str] = {}


def _read_json(path: Path) -> tuple[dict[str, Any] | None, str]:
    """The file, or nothing and the sentence that says why.

    An unreadable or empty health file is itself the fault, said with the time
    it went bad and the last time it read whole: "health file unreadable since
    11:04 (last good 11:03)".  It used to say "not readable (JSONDecodeError)"
    with no time at all.
    """
    if not path.is_file():
        return None, f"no health file at {path.name} yet"
    try:
        # Read so the program that writes it can still rename its new one over it:
        # the recorder rewrites market-health.json every minute and this window
        # reads it every minute, and a plain read made its saves retry (3.1).
        found = json.loads(shared.read_text(path))
        if not isinstance(found, dict):
            raise ValueError("not a health file")
    except (OSError, ValueError):
        try:
            since = _dt.datetime.fromtimestamp(path.stat().st_mtime, tz=_dt.timezone.utc).astimezone()
            since_words = f" since {since:%H:%M}"
        except OSError:
            since_words = ""
        last = _LAST_GOOD.get(str(path))
        good = f"last good {when(last)}" if last else "no whole read of it since this window opened"
        return None, f"health file unreadable{since_words} ({good})"
    stamp = found.get("checked_at") or found.get("written_at")
    if stamp:
        _LAST_GOOD[str(path)] = str(stamp)
    return found, ""


def _stamped_in_the_future(health: Mapping[str, Any], now: _dt.datetime) -> str:
    """"health file stamped in the future, at 19:00", or "" for one stamped in the past.

    A frozen recorder whose file was stamped tomorrow read green "alive" for as
    long as it stayed frozen: its heartbeat never looked old.  A stamp on another
    day names the day: "at 17:22 on 17 September" read at 17:22 today is not "at
    17:22", which looks like now.
    """
    stamp = parse_time(str(health.get("checked_at") or health.get("written_at") or ""))
    if stamp is None or (stamp - now).total_seconds() <= 60:
        return ""
    local = stamp.astimezone()
    day = "" if local.date() == now.astimezone().date() else f" on {local.day} {local:%B}"
    return f"health file stamped in the future, at {when(stamp.isoformat())}{day}"


# ------------------------------------------------------------ the programs --

#: What the note says once the deadline it gave has itself gone by.  A window
#: that keeps promising a restart which never came is one he stops reading.
OVERDUE = "It should have been restarted by now; something else is wrong."
#: ...and what a frozen program's note says instead.  A hung process still holds
#: the OS lock, so its task's new copy is refused and no restart can ever come:
#: the only thing that helps is ending it.  This is the shape of the 10
#: September freeze, when the line stayed red for hours promising a restart.
FROZEN_NOTE = ("Its task cannot replace it while it is frozen: end pythonw.exe PID {pid} in "
               "Task Manager, and the task starts a fresh copy within 5 minutes.")
#: ...and the refresh job's, which has no task: the puller's keeper replaces it.
FROZEN_REFRESH_NOTE = ("The puller's keeper ends a refresh job that has been silent for five minutes "
                       "(PID {pid}) and starts a fresh one within a minute.")
#: The chip on that row.  Red and flashing like the other, and not the same word,
#: because it is not the same fault and it does not want the same thing done.
FROZEN = "frozen"


def _cannot_write(health: Mapping[str, Any]) -> list[str]:
    """What a program says it could not write, one sentence each, oldest first.

    "cannot write sweep-prices.json: [WinError 5] Access is denied, since 10:18".
    The program keeps the sentence until a write in that folder works again, so a
    row that shows one is a row with a fault in it now, not a memory of one.
    """
    said = [str(t.get("words")) for t in (health.get("cannot_write") or ())
            if isinstance(t, Mapping) and t.get("words")]
    lost = health.get("log_lines_lost") or {}
    if isinstance(lost, Mapping) and lost.get("count") and not lost.get("healed_at"):
        said.append(f"{int(lost['count']):,} log lines lost since {when(lost.get('since'))}")
    return said


def _lost_lines_note(health: Mapping[str, Any]) -> str:
    """A log that lost lines and has recovered: said once, grey, with the count."""
    lost = health.get("log_lines_lost") or {}
    if not isinstance(lost, Mapping) or not lost.get("count") or not lost.get("healed_at"):
        return ""
    return (f"{int(lost['count']):,} log lines lost between {when(lost.get('since'))} "
            f"and {when(lost.get('healed_at'))}")


def _with_write_faults(row: Row, health: Mapping[str, Any]) -> Row:
    """A live program that cannot write is red, with the sentence that says why.

    And whatever it is working around, one grey line each: a whole file read from
    its copy, a newer snapshot that was cut, ids a stopped sweep still owes.
    """
    faults = _cannot_write(health)
    healed = _lost_lines_note(health)
    if healed:
        row.notes.append(healed)
    for said in (health.get("unreadable") or ()):
        row.notes.append(str(said))
    if health.get("incomplete"):
        row.notes.append(str(health["incomplete"]))
    for owed in (health.get("owes") or {}).values():
        if isinstance(owed, Mapping) and owed.get("words"):
            row.notes.append(str(owed["words"]))
    if not faults:
        return row
    return Row(row.key, row.name, Chip("cannot write", "bad"), faults[0],
               faults[1:] + ([row.saying] if row.saying else []) + row.notes, problem=True)


def _ended(health: Mapping[str, Any] | None) -> str:
    """"ended: KeyError: 'id'", when the program wrote its last words."""
    said = str((health or {}).get("ended") or "")
    return said if said.startswith("ended") else (f"ended: {said}" if said else "")


def _stopped_row(key: str, name: str, last_heard: Any, restart: str, trailing: str,
                 now: _dt.datetime, *, minutes_to_restart: int = 5) -> Row:
    """A program that is not running at all, in the board's words.

    No process for the pid, or no pid file: nothing holds the lock, so its task
    really can put a fresh copy up.  The deadline in the note counts forward
    from now at every refresh - it used to be worked out from when the program
    last spoke and never moved, so at 12:39 the window was still telling him to
    check back at 12:17, twenty-two minutes into the past.
    """
    parsed = parse_time(str(last_heard)) if last_heard else None
    if parsed is None:
        saying = "Nothing heard at all; it has never written a health file"
        notes = [restart.format(by=(now + _dt.timedelta(minutes=minutes_to_restart))
                                .astimezone().strftime("%H:%M"))]
    else:
        minutes = max(0, int((now - parsed).total_seconds() // 60))
        saying = f"Nothing heard since {when(last_heard)}, {minutes} minutes ago"
        if minutes > minutes_to_restart:
            # The promise has already failed; making it again would be a lie.
            notes = [OVERDUE]
        else:
            by = (now + _dt.timedelta(minutes=minutes_to_restart)).astimezone().strftime("%H:%M")
            notes = [restart.format(by=by)]
    if trailing:
        notes.append(trailing)
    return Row(key, name, Chip("not answering", "bad"), saying, notes, problem=True)


def _frozen_row(key: str, name: str, last_heard: Any, running: Any, trailing: str,
                now: _dt.datetime, health: Mapping[str, Any] | None = None) -> Row:
    """A program that is alive and has stopped speaking.

    Different from gone, and the difference is the whole point: a hung process
    holds its lock for the life of the process, so its task's new copy is
    refused and the line stays red for ever while the old note kept promising a
    restart.  He has to end it himself, and this says so with the number he
    needs to do it.
    """
    parsed = parse_time(str(last_heard)) if last_heard else None
    minutes = max(0, int((now - parsed).total_seconds() // 60)) if parsed is not None else 0
    # "Alive since 16:16 · 95a1e3f": its start and the commit it runs (block 51, section 3).
    since = alive_since(getattr(running, "started_at", None), health)
    saying = (f"{since}, but nothing heard since {when(last_heard)}, {minutes} minutes ago"
              if parsed is not None else f"{since}, but it has never written a health file")
    notes = [(FROZEN_REFRESH_NOTE if key == "refresh" else FROZEN_NOTE).format(pid=getattr(running, "pid", "?"))]
    if trailing:
        notes.append(trailing)
    return Row(key, name, Chip(FROZEN, "bad"), saying, notes, problem=True)


def _recorder_row(settings: Settings, now: _dt.datetime) -> Row:
    state = _producers_state(settings)
    health, trouble = _read_json(state / "market" / "market-health.json")
    running = _running(settings, state / "market" / "recorder.pid", health, now)
    if health is None:
        return Row("recorder", "Market recorder", Chip("not answering", "bad"), trouble, [], problem=True)
    future = _stamped_in_the_future(health, now)
    if future:
        return Row("recorder", "Market recorder", Chip("cannot say", "bad"), future, [], problem=True)
    jobs = health.get("jobs") or {}
    prices = (jobs.get("prices") or {})
    last = prices.get("last") or {}
    swept = f"{int(last.get('records') or 0):,}"
    saying = (f"Prices every {prices.get('interval_minutes', 5):g} min: swept {swept} items at "
              f"{when(last.get('finished_at'))}, next {when(prices.get('next_due'))}")
    cadences = " · ".join(said for said in (
        _cadence(jobs, "holdings", "Holdings and wallet every {m:g} min"),
        _cadence(jobs, "account", "account areas every {m:g} min"),
        _cadence(jobs, "transactions", "trades every {m:g} min"),
        _cadence(jobs, "listings", "full depth hourly", hourly=True),
    ) if said)
    requests = f"{int(health.get('requests_made') or 0):,} requests"
    if running is not None and running.started_at is not None:
        requests += f" since {running.started_at.astimezone():%H:%M}"
    key = health.get("api_key_words") or f"API key {health.get('api_key') or 'not checked'}"
    clock_words = str((health.get("clock") or {}).get("words") or "")
    notes = [cadences, f"{key} · {requests} · {_megabytes(running.memory_mb if running else None)}"]
    # The recorder listens for the position Black Box sends from the playing PC,
    # so this row is where a feed that is not arriving shows.
    # What it is on this minute, from the heartbeat it writes while a job runs:
    # "working: full depth, chunk 42 of 140".  Between jobs there is nothing to say.
    if health.get("doing"):
        notes.insert(0, f"working: {health['doing']}")
    # The fold catching up on the week's books, while it does (block 15, section 2).
    folding = str((health.get("moves") or {}).get("doing") or "")
    if folding:
        notes.insert(0, folding)
    if clock_words:
        # "this PC's clock is 180 minutes behind the API since 14:58", first.
        notes.insert(0, clock_words)
    # A change from the other PC that this version cannot understand: it waits, it
    # is not lost, and this row says so in the same words the viewer's band uses,
    # from the same source (block 9, section 1).  First, because it is the one
    # thing on this row he has to do something about.
    held = str((health.get("merging") or {}).get("waiting_words") or "")
    if held:
        notes.insert(0, held)
    feed = (health.get("position") or {})
    if feed.get("clause"):
        notes.append(str(feed["clause"]))
    if feed.get("problem") and not feed.get("port_held"):
        notes.append(str(feed["problem"]))
    if feed.get("dropped_words"):
        notes.append(str(feed["dropped_words"]))
    # Compass's own port, when it cannot listen (block 16, section 5).
    if feed.get("compass_problem"):
        notes.append(str(feed["compass_problem"]))
    quiet = _too_quiet(health.get("checked_at"), now)
    if running is None or quiet:
        trailing = (f"Last price sweep {when(last.get('finished_at'))} · "
                    f"log stopped {when(health.get('checked_at'))}")
        # Alive and silent is not the same fault as gone, and it does not want
        # the same thing done about it.
        if running is not None:
            return _frozen_row("recorder", "Market recorder", health.get("checked_at"),
                               running, trailing, now, health)
        row = _stopped_row("recorder", "Market recorder", health.get("checked_at"),
                           "Its task restarts it within 5 minutes. If this line is still red at "
                           "{by}, something else is wrong.", trailing, now)
        if _ended(health):
            row.notes.insert(0, _ended(health))
        return row
    # Its start and the commit it runs, the row's last line (block 51, section 3).
    notes.append(alive_since(running.started_at, health))
    if feed.get("port_held") and feed.get("problem"):
        # Alive, and deaf: the feed cannot listen until the other program lets go.
        return _with_write_faults(Row("recorder", "Market recorder", Chip("feed port held", "bad"),
                                      str(feed["problem"]), [saying] + notes, problem=True), health)
    return _with_write_faults(Row("recorder", "Market recorder", Chip("alive"), saying, notes), health)


def _cadence(jobs: Mapping[str, Any], name: str, shape: str, *, hourly: bool = False) -> str:
    job = jobs.get(name)
    if job is None:
        return ""
    minutes = float(job.get("interval_minutes") or 0)
    return shape if hourly else shape.format(m=minutes)


#: The puller's row when its settings switch it off (market.gw2app_enabled false; block 41, section 3).
SWITCHED_OFF = "switched off in the settings"


def _puller_row(settings: Settings, now: _dt.datetime) -> Row:
    state = _producers_state(settings)
    health, trouble = _read_json(state / "gw2app" / "health.json")
    running = _running(settings, state / "gw2app" / "puller.pid", health, now)
    if health is None:
        return Row("puller", "gw2.app puller", Chip("not answering", "bad"), trouble, [], problem=True)
    future = _stamped_in_the_future(health, now)
    if future:
        return Row("puller", "gw2.app puller", Chip("cannot say", "bad"), future, [], problem=True)
    queued = int(health.get("queued") or 0)
    rate = health.get("requests_per_second_last_5_min") or 0
    # After a game update gw2.app's pages say something different, so every
    # cached one is read again.  That is the puller's work for hours, and it is
    # what this row should say it is doing.
    re_read = str(health.get("re_read") or "")
    left = int(health.get("re_read_left") or 0)
    cached = health.get("cached") or {}
    missing = int((health.get("missing") or {}).get("item") or 0)
    # What it does now (block 41, section 7): the item pages, each read again after a game update - no price, no
    # feed, no Peu lane any more.
    notes = [f"{int(cached.get('items') or 0):,} item pages, each read again after a game update · "
             f"{int(health.get('requests') or 0):,} pages read since it started · "
             f"{missing:,} items gw2.app does not have · "
             f"{_megabytes(running.memory_mb if running else None)}"]
    if re_read and not left:
        notes.insert(0, re_read)                 # the one that just finished
    # What it is on this minute, while its start-up work runs: reading its cache,
    # preparing a re-read, bundling the pages.  That work is minutes long and it
    # used to be silent, so the row called a working program frozen and told him
    # to end it in Task Manager (block 9, section 3).  It says the word while the
    # health file is fresh; "frozen" is for a health file that has gone stale.
    doing = str(health.get("doing") or "")
    if doing:
        saying = doing[0].upper() + doing[1:]
        chip = Chip("working", "busy")
    elif left:
        saying = re_read[0].upper() + re_read[1:] if re_read else f"Re-reading {left:,} pages"
        if rate:
            saying += f", at {rate:.1f} a second"
        chip = Chip("working", "busy")
    elif queued:
        hours = health.get("eta_hours")
        saying = (f"Fetching what is missing: {queued:,} left"
                  + (f", about {hours:g} h at {rate:.1f} a second" if hours else ""))
        chip = Chip("working", "busy")
    else:
        due = health.get("next_check_at")
        saying = ("Everything cached; checks again at " + when(due)) if due else \
                 "Everything cached; checking again within the hour"
        chip = Chip("idle")
    if health.get("switched_off") and running is not None and not _too_quiet(health.get("written_at"), now):
        # market.gw2app_enabled is false (block 41, section 3): the program waits, keeping the refresh job running.
        return Row("puller", "gw2.app puller", Chip("off"), SWITCHED_OFF,
                   [f"{int(cached.get('items') or 0):,} item pages kept · {_megabytes(running.memory_mb)}",
                    alive_since(running.started_at, health)])
    if running is None or _too_quiet(health.get("written_at"), now):
        trailing = (f"{int(health.get('requests') or 0):,} pages read · "
                    f"log stopped {when(health.get('written_at'))}")
        if running is not None:
            return _frozen_row("puller", "gw2.app puller", health.get("written_at"),
                               running, trailing, now, health)
        row = _stopped_row("puller", "gw2.app puller", health.get("written_at"),
                           "Its task restarts it within 5 minutes. If this line is still red at "
                           "{by}, something else is wrong.", trailing, now)
        if _ended(health):
            row.notes.insert(0, _ended(health))
        return row
    # Its start and the commit it runs, the row's last line (block 51, section 3).
    notes.append(alive_since(running.started_at, health))
    return _with_write_faults(Row("puller", "gw2.app puller", chip, saying, notes), health)


#: The Peu Research Center source on the refresh job's row (block 41, section 6): the puller's lane went, and the
#: refresh job is the one place that reads the site - with the reference data, at a game update.
PEU_READ = "Peu Research Center: read with the reference data at a game update"


def _peu_words(settings: Settings) -> str:
    """"Peu Research Center: read with the reference data at a game update; last read 27 September, build 207318"."""
    return _read_at_an_update(settings, "peu-research", PEU_READ)


#: The rotations source on the same row, named the Peu way (block 43, section 1(j); his 258 "name it": the install of 2
#: October found it counted only among "70 of 71 current").
ROTATIONS_READ = "rotations: read with the reference data at a game update"


def _rotations_words(settings: Settings) -> str:
    """"rotations: Snow Crows 208 builds (196 read), aw2.help 73 (61 read), GuildJen 276 (150 read), MetaBattle 333
    (280 read); read with the reference data at a game update; last read 4 October, build 208039" - every build of
    every pick list counted by its site (block 49, section 5) once a pass has counted them; before that the Snow
    Crows count of block 43 ("rotations: 154 builds, 131 read, 23 cannot be read"), the Peu way after."""
    from .rotations import SOURCE_NAME, builds_path
    from .rotations.site_source import SITE_SOURCES, site_index
    from .rotations.status import rotations_counts, sites_counts

    said, _ = _read_json(builds_path(settings.reference.directory))
    counts = (said or {}).get("counts") if isinstance(said, Mapping) else None
    by_site = (said or {}).get("counts_by_site") if isinstance(said, Mapping) else None
    when = _read_at_an_update(settings, SOURCE_NAME, ROTATIONS_READ)
    if by_site:
        # A site whose copy is read but not yet in the pick lists: its own copy's counts.
        here = {cls.site: site_index(settings.reference.directory, cls).get("counts") for cls in SITE_SOURCES}
        return f"{sites_counts(by_site, {k: v for k, v in here.items() if v})}; {when[len('rotations: '):]}"
    if not counts:
        return when
    return f"{rotations_counts(counts)}; {when[len('rotations: '):]}"


#: His marker packs and the walked network the overlay's way is worked out over (block 44, section 4): named on the
#: refresh job's row with their counts - "routes: 390 maps, 15 MB, rebuilt 2 Oct 21:00" (the design's words).
PACKS_WORDS = "marker packs: {packs:,} packs, {trails:,} trails, {markers:,} mount markers, read {at}"
PACKS_NOT_READ = "marker packs: not read yet"
#: The packs the last read took out of the copy here - gone from his Blish folders - named after the line's counts
#: (block 48, (b); the block-47 check's T9 and Finding 4: after a deletion the row showed only the new counts): the
#: archives' names without .taco, as the window's list names them; nothing when the last read took none out.
PACKS_TAKEN_OUT = "taken out at the last read: {names}"
ROUTES_WORDS = "routes: {maps:,} maps, {size} MB, rebuilt {at}"
ROUTES_NOT_BUILT = "routes: not built yet"
#: While a network built is refused, the routes line says so and why (block 48, (c); the block-47 check's T34 and
#: Finding 5: the reason lived in the refresh log alone, the page showed "72 of 73 current" in red and the refusal
#: repeated every hourly pass): the refusal's reason as the log writes it, the network in use with its maps and its
#: time; gone once a build is accepted.
ROUTES_REFUSED = ("routes: the network built at {at} was refused: {reason}; the network in use stays ({maps:,} maps, "
                  "built {built})")
#: The pipeline's own opening of a refusal's reason ("rejected as invalid: ..."): "was refused" says it already.
REFUSED_OPENING = "rejected as invalid: "


def _day_month_clock(stamp: Any) -> str:
    """"2 Oct 21:00", this PC's clock."""
    parsed = parse_time(str(stamp)) if stamp else None
    if parsed is None:
        return "at an unknown time"
    local = parsed.astimezone()
    return f"{local.day} {local:%b %H:%M}"


def _packs_words(settings: Settings) -> str:
    """"marker packs: 18 packs, 14,559 trails, 6,741 mount markers, read 3 Oct 03:13" - from the packs source's own
    summary (``reference\\blish-packs\\packs.json``)."""
    from .routes import PACKS_FILENAME, packs_folder

    said, _ = _read_json(packs_folder(settings.reference.directory) / PACKS_FILENAME)
    if not isinstance(said, Mapping) or not said.get("read_at"):
        return PACKS_NOT_READ
    words = PACKS_WORDS.format(packs=len(said.get("packs") or ()), trails=len(said.get("trails") or ()),
                               markers=len(said.get("markers") or ()), at=_day_month_clock(said.get("read_at")))
    # The packs this read took out (packs.json's "taken out this time"; block 48, (b)).
    gone = [_without_taco(name) for name in said.get("taken out this time") or () if str(name or "").strip()]
    return f"{words}; {PACKS_TAKEN_OUT.format(names=', '.join(gone))}" if gone else words


def _without_taco(name: Any) -> str:
    """"LadyElyssa.taco" -> "LadyElyssa": a pack's archive name without .taco, as the window's list names it."""
    text = str(name)
    return text[:-len(".taco")] if text.lower().endswith(".taco") else text


def _packs_held_words(settings: Settings) -> str:
    """"Blish's folders list no packs: nothing taken out; the packs read before stay", or "10 packs left his Blish
    folders at once: nothing taken out until the list has stood a day" - the packs source's own words at its last look
    (``reference\\blish-packs\\following.json``; block 46, (b)), "" while it follows his Blish folders."""
    from .routes import PACKS_FOLLOWING_FILENAME, packs_folder

    said, _ = _read_json(packs_folder(settings.reference.directory) / PACKS_FOLLOWING_FILENAME)
    return str(said.get("words") or "") if isinstance(said, Mapping) else ""


def _routes_words(settings: Settings) -> str:
    """"routes: 406 maps, 9.5 MB, rebuilt 3 Oct 03:14" - from the network's own summary
    (``reference\\routes\\routes.json``): its maps, its files' bytes, when it was built."""
    from .routes import ROUTES_FILENAME, routes_folder

    said, _ = _read_json(routes_folder(settings.reference.directory) / ROUTES_FILENAME)
    if not isinstance(said, Mapping) or not said.get("built_at"):
        return ROUTES_NOT_BUILT
    refused = _routes_refused(settings)
    if refused is not None:
        at, reason = refused
        return ROUTES_REFUSED.format(at=at, reason=reason, maps=len(said.get("maps") or ()),
                                     built=_day_month_clock(said.get("built_at")))
    megabytes = float(said.get("bytes") or 0) / 1_000_000
    size = f"{megabytes:.1f}" if megabytes < 10 else f"{megabytes:,.0f}"
    return ROUTES_WORDS.format(maps=len(said.get("maps") or ()), size=size, at=_day_month_clock(said.get("built_at")))


def _routes_refused(settings: Settings) -> tuple[str, str] | None:
    """(when, why) a network built after the one in use was refused - while that refusal stands: the manifest's routes
    entry keeps its reason, its time and how it ended ("refused") until a build is accepted (block 48, (c)).  None
    when the last build was accepted, or ended any other way."""
    from .routes import ROUTES_SOURCE

    manifest, _ = _read_json(Path(settings.reference.directory) / MANIFEST_FILENAME)
    entry = ((manifest or {}).get("sources") or {}).get(ROUTES_SOURCE) if isinstance(manifest, Mapping) else None
    if not isinstance(entry, Mapping) or not entry.get("failure_reason"):
        return None
    if str((entry.get("failed_under") or {}).get("how") or "") != "refused":
        return None
    reason = str(entry["failure_reason"])
    if reason.startswith(REFUSED_OPENING):
        reason = reason[len(REFUSED_OPENING):]
    return _day_month_clock(entry.get("failed_at")), reason


def _read_at_an_update(settings: Settings, source: str, said: str) -> str:
    manifest, _ = _read_json(Path(settings.reference.directory) / MANIFEST_FILENAME)
    entry = ((manifest or {}).get("sources") or {}).get(source) or {}
    checked = entry.get("last_verified") or entry.get("adopted_at") or entry.get("fetched_at")
    if not checked:
        return f"{said}; not read yet"
    build = entry.get("game_build")
    return f"{said}; last read {day_and_month(checked)}" + (f", build {build}" if build else "")


#: A known web source his settings file's own reference.web_sources list leaves out (block 43, section 1(j); his 252):
#: such a list pins the set, and a source added to the code later is skipped without a word - the rotations source
#: would never have been read.  Named on the refresh job's row.
LEFT_OUT = "left out by your settings: {names}"


def _left_out_words(settings: Settings) -> str:
    """"left out by your settings: snowcrows-rotations", or "" when his settings load every known web source - and
    every dataset of the game's own API (reference.arenanet_sources pins its set the same way; block 43, section 3
    added api-legends)."""
    from gw2api.settings import ARENANET_REFERENCE_SOURCES, WEB_REFERENCE_SOURCES

    left = []
    for known, setting in ((WEB_REFERENCE_SOURCES, "web_sources"), (ARENANET_REFERENCE_SOURCES, "arenanet_sources")):
        pinned = set(getattr(settings.reference, setting, known) or ())
        left += [name for name in known if name not in pinned]
    return LEFT_OUT.format(names=", ".join(left)) if left else ""


def _refresh_row(settings: Settings, now: _dt.datetime) -> Row:
    state = _producers_state(settings)
    health, trouble = _read_json(state / "refresh" / "health.json")
    running = _running(settings, state / "refresh" / "refresh.pid", health, now)
    if health is None:
        return Row("refresh", "Refresh job", Chip("not answering", "bad"), trouble, [], problem=True)
    future = _stamped_in_the_future(health, now)
    if future:
        return Row("refresh", "Refresh job", Chip("cannot say", "bad"), future, [], problem=True)
    build = health.get("game_build")
    update = health.get("game_update") or {}
    if update.get("seen_at"):
        build_words = f"Game build {build}, changed on {day_and_month(update['seen_at'])}"
    else:
        build_words = f"Game build {build}, unchanged since {day_and_month(_build_first_seen(settings, build))}"
    adoption = health.get("last_adoption") or {}
    adopted = (f"last adoption: {adoption['source']} at {when(adoption.get('at'))}"
               if adoption.get("source") else "nothing adopted yet")
    started = f" · started {when(health.get('started_at'))}" if health.get("started_at") else ""
    notes = [f"{build_words} · {adopted}{started} · {_megabytes(running.memory_mb if running else None)}"]
    # The currency routes it owns: "currency routes worked out 06:12, 131 s", or
    # behind, and why (block 13, section 1c).
    from .refresh import routes_words

    routes = routes_words(health.get("currency_routes"))
    if routes:
        notes.append(routes)
    # The one place Compass reads Peu Research Center (block 41, section 6), and the rotations (block 43, section 1(j)).
    notes.append(_peu_words(settings))
    notes.append(_rotations_words(settings))
    # His marker packs and the walked network the overlay's way is worked out over (block 44, section 4); and, when
    # his Blish folders' lists are held back, why nothing was taken out (block 46, (b)).
    notes.append(_packs_words(settings))
    held = _packs_held_words(settings)
    if held:
        notes.append(held)
    notes.append(_routes_words(settings))
    # A known source his settings leave out, named - never skipped without a word (block 43, section 1(j)).
    left_out = _left_out_words(settings)
    if left_out:
        notes.append(left_out)
    # A manifest read from its last good copy, and datasets put back at start.
    if health.get("manifest_problem"):
        notes.insert(0, str(health["manifest_problem"]))
    notes.extend(str(said) for said in (health.get("restored") or ()))
    # Every dataset still from before the update, with what failed and when - the
    # same sentences the band says, from the same function.
    behind = [str(n) for n in (health.get("behind_the_update") or ()) if n != health.get("source")]
    if behind:
        from .refresh import behind_sentences

        notes.extend(behind_sentences(settings, behind))

    if running is None or _too_quiet(health.get("written_at"), now):
        trailing = (f"{int(health.get('passes') or 0):,} checks · "
                    f"log stopped {when(health.get('written_at'))}")
        if running is not None:
            return _frozen_row("refresh", "Refresh job", health.get("written_at"),
                               running, trailing, now, health)
        # A minute, not five: the puller is what puts this one back up.
        row = _stopped_row("refresh", "Refresh job", health.get("written_at"),
                           "The puller restarts it within a minute. If this line is still red at "
                           "{by}, something else is wrong.", trailing, now,
                           minutes_to_restart=1)
        if _ended(health):
            row.notes.insert(0, _ended(health))
        return row
    # Its start and the commit it runs, the row's last line (block 51, section 3).
    notes.append(alive_since(running.started_at, health))
    if _cannot_write(health):
        return _with_write_faults(Row("refresh", "Refresh job", Chip("waiting"), "", notes), health)
    standing_off = health.get("backoff_until")
    if standing_off:
        until = now + _dt.timedelta(seconds=float(standing_off))
        since = health.get("last_error_at") or health.get("written_at")
        return Row("refresh", "Refresh job", Chip("standing off", "warn"),
                   f"The API asked for less at {when(since)}; trying again at "
                   f"{until.astimezone():%H:%M}", notes)
    source = health.get("source")
    if source:
        progress = str(health.get("progress") or "").replace(" chunks", " parts").replace(" queries", " parts")
        saying = f"Working on {_plainly(source)}"
        step = str(health.get("step") or "")
        if step:
            saying += f", {step}"
        if progress:
            saying += f", {progress}"
        # How long it has been on this one.  A pull that takes eight minutes is
        # not a fault, but a screen that says only "working" for eight minutes
        # tells him nothing about whether to worry.
        minutes = int(_minutes_since(health.get("source_since"), now) or 0)
        if minutes:
            saying += f", {minutes} min"
        return Row("refresh", "Refresh job", Chip("working", "busy"), saying, notes)
    saying = f"Waiting for the next hourly check at {when(health.get('next_due'))}"
    return Row("refresh", "Refresh job", Chip("waiting"), saying, notes)


#: The door's three states, in the owner's words (correction 11, 16 September).
DOOR_CLOSED = "closed"
DOOR_WAITING = "open on this PC, port {port}; waiting for the tunnel"
DOOR_ASKED = "open; last question at {clock} from {client}"


def _door_row(settings: Settings, now: _dt.datetime) -> Row:
    """The door: closed, open and waiting for the tunnel, or open with its last question.

    Read from the door's own files - door.json says on or off, health.json is its
    heartbeat, and the last question comes with the heartbeat.  A door that is
    switched on but has stopped beating is a fault the Compass Recorder mends
    within half a minute (its fourth job, phone 1), said the way the refresh
    job's is.  While he has stopped the recording the door is closed with it
    (phone 2, section 2): switched on, it is a stopped row in the muted colour of
    the other stopped rows, never red - built here, so every place the row is
    shown says the same.
    """
    from .mcp.door import read_door, read_health as read_door_health
    from .recorder_program import DOOR_STOPPED, STOPPED_CHIP, stopped_clock

    state = settings.storage.state_directory
    door = read_door(state)
    if not door.get("on"):
        return Row("door", "Door", Chip(DOOR_CLOSED, "ok"), DOOR_CLOSED, [])
    clock = stopped_clock(settings)
    if clock:
        return Row("door", "Door", Chip(STOPPED_CHIP, "muted"), DOOR_STOPPED.format(clock=clock), [], muted=True)
    health = read_door_health(state)
    running = look_at(health.get("pid")) if health.get("alive") else None
    if running is None or _too_quiet(health.get("written_at"), now):
        return _stopped_row("door", "Door", health.get("written_at"),
                            "The Compass Recorder starts it again within half a minute (by hand: python -m "
                            "compass door run); to close it for good, python -m compass door off.", "", now,
                            minutes_to_restart=1)
    port = health.get("port") or door.get("port")
    last = health.get("last_question") or {}
    notes = [str(health.get("doing") or "")] if health.get("doing") else []
    # Its start and the commit it runs, the row's last line (block 51, section 3).
    notes.append(alive_since(running.started_at, health))
    if last.get("at"):
        saying = DOOR_ASKED.format(clock=when(last.get("at")), client=last.get("client") or "a client")
    else:
        saying = DOOR_WAITING.format(port=port)
    return Row("door", "Door", Chip("open", "busy"), saying, notes)


def _minutes_since(stamp: Any, now: _dt.datetime) -> float | None:
    """How long since a moment, in minutes, or None if there is no moment."""
    parsed = parse_time(str(stamp)) if stamp else None
    return None if parsed is None else max(0.0, (now - parsed).total_seconds() / 60.0)


def _too_quiet(stamp: Any, now: _dt.datetime) -> bool:
    parsed = parse_time(str(stamp)) if stamp else None
    return parsed is None or (now - parsed) > HEARTBEAT_ALLOWANCE


def _build_first_seen(settings: Settings, build: Any) -> str | None:
    """When this game build was first recorded, which is what "unchanged since" means."""
    try:
        manifest = Manifest.load(Path(settings.reference.directory) / MANIFEST_FILENAME)
    except Exception:  # noqa: BLE001 - a date on a screen is not worth a crash
        return None
    stamps = [e.fetched_at for e in manifest.sources.values()
              if e.game_build and build and int(e.game_build) == int(build) and e.fetched_at]
    return min(stamps) if stamps else None


# ---------------------------------------------------------------- the data --

def _producers_state(settings: Settings) -> Path:
    """Where the recorder's, the puller's and the refresh job's files are read: this
    PC's state, or on a PC that only views, the state DEDICATED-PC published."""
    from .viewer import state_for_reading

    return state_for_reading(settings)


def _running(settings: Settings, pid_file: Path, health: Mapping[str, Any] | None, now: _dt.datetime) -> Any:
    """The process behind a health file.

    On this PC, what Windows says about the pid in the file.  On a PC that only
    views, never that: the pid is another machine's (audit B finding 29), so a
    program counts as running while its published heartbeat is recent.
    """
    from .viewer import is_viewer

    if not is_viewer(settings):
        return look_at(pid_in(pid_file))
    stamp = (health or {}).get("checked_at") or (health or {}).get("written_at")
    if health is None or _too_quiet(stamp, now):
        return None
    from .processes import Running

    return Running(pid=0, started_at=parse_time(str(health.get("started_at") or "")),
                   memory_mb=float(health.get("memory_mb") or 0.0) or None)


def _data_cells(settings: Settings, now: _dt.datetime) -> list[Cell]:
    state = _producers_state(settings)
    health, _ = _read_json(state / "market" / "market-health.json")
    jobs = (health or {}).get("jobs") or {}
    cells: list[Cell] = []

    account = (jobs.get("account") or {})
    last = account.get("last") or {}
    # The age counts from the last read that worked.  A read that failed, or one
    # skipped for want of a key, is said as that - never "just now".
    read_at = account.get("last_good") or (last.get("finished_at") if not last.get("error") else None)
    due = account.get("next_due")
    detail = f"{when(read_at)} · next {when(due)}"
    failed = account_read_failed(last)
    if failed:
        detail = f"{failed} · next {when(due)}"
    # And whether the last read of the Wizard's Vault carried the whole list.
    # After a season rolls over ArenaNet answers with part of it until a
    # character logs in, and a plan reading a missing cap as "no cap" says
    # something false.  The row says so in one clause rather than sitting there
    # looking healthy.
    short = _vault_short_words(settings)
    if short:
        detail += f" · {short}"
    carried = _characters_not_reread(jobs)
    if carried:
        detail += f" · {carried}"
    # Which areas the last read did not get, and why the first of them.  A run
    # only errors when every area fails, so without this a read that quietly
    # left eight areas unread looked perfect (block 11, section 12).
    unread = _areas_not_read(last)
    if unread:
        detail += f" · {unread}"
    cells.append(Cell("account", "Account read", ago(read_at, now), detail,
                      problem=_overdue(due, now) or bool(short) or bool(failed)))

    prices = (jobs.get("prices") or {})
    last = prices.get("last") or {}
    cells.append(Cell("prices", "Prices", ago(last.get("finished_at"), now),
                      f"{when(last.get('finished_at'))} · {int(last.get('records') or 0):,} items",
                      problem=_overdue(prices.get("next_due"), now)))

    refresh, _ = _read_json(state / "refresh" / "health.json")
    build = (refresh or {}).get("game_build")
    update = (refresh or {}).get("game_update") or {}
    if update.get("seen_at"):
        detail = f"changed {_today_or_day(update['seen_at'], now)} at {when(update['seen_at'])}"
    else:
        detail = f"unchanged since {day_and_month(_build_first_seen(settings, build))}"
    cells.append(Cell("build", "Game build", str(build or "not read"), detail))

    cells.append(_reference_cell(settings, now, refresh or {}))
    cells.append(_archive_cell(health))
    kept = _kept_cell(health)
    if kept is not None:
        cells.append(kept)
    published = _published_cell(settings, health, refresh)
    if published is not None:
        cells.append(published)
    return cells


def _characters_not_reread(jobs: Mapping[str, Any]) -> str:
    """"8 characters not re-read since 02:01": what the newest read did not get back.

    The rows for those characters are carried from the last read that had them
    (compass.account), so nothing counts as gone; this says so out loud.
    """
    for name in ("holdings", "account"):
        last = (jobs.get(name) or {}).get("last") or {}
        said = [str(p) for p in last.get("problems") or [] if "did not come back" in str(p)]
        if said:
            return (f"{len(said)} character{'s' if len(said) > 1 else ''} not re-read since "
                    f"{when(last.get('finished_at'))}")
    return ""


def _published_cell(settings: Settings, recorder: Mapping[str, Any] | None,
                    refresh: Mapping[str, Any] | None) -> Cell | None:
    """"Published to the NAS: 19:42", the first copy's progress, or in red the wait -
    from what the recorder, the puller and the refresh job said about the mirror."""
    from .publish import published_root

    if published_root(settings) is None:
        return None
    puller, _ = _read_json(Path(settings.storage.state_directory) / "gw2app" / "health.json")
    said = [(who, (health or {}).get("publishing")) for who, health in
            (("recorder", recorder), ("puller", puller), ("refresh job", refresh))]
    said = [(who, pub) for who, pub in said if isinstance(pub, Mapping)]
    where = str(settings.storage.published_directory)
    if not said:
        return Cell("published", "Published", "not published yet", f"to {where}", wide=True)
    detail = " · ".join(f"{who} {pub.get('words')}" for who, pub in said)
    waiting = [pub for _, pub in said if pub.get("waiting_since")]
    if waiting:
        return Cell("published", "Published", str(waiting[0].get("words") or ""), detail, problem=True, wide=True)
    busy = [pub for _, pub in said if str(pub.get("words") or "").startswith("publishing:")]
    if busy:
        return Cell("published", "Published", str(busy[0].get("words") or ""), detail, wide=True)
    stamps = [str(pub.get("last_published")) for _, pub in said if pub.get("last_published")]
    if not stamps:
        return Cell("published", "Published", "not published yet", detail, wide=True)
    reads = " · ".join(f"{peer['machine']} read it {when(peer.get('read_mirror_at'))}"
                       for peer in read_peers(settings) if peer.get("read_mirror_at"))
    value = f"Published to the NAS: {when(max(stamps))}" + (f" · {reads}" if reads else "")
    return Cell("published", "Published", value, detail, wide=True)


def _kept_cell(health: Mapping[str, Any] | None) -> Cell | None:
    """The NAS archive, the permanent record (block 34, section 12): the keeper's own sentence - "the NAS holds
    every record up to 17:05", or "3 files waiting for the NAS since 17:05", and what was refused - in red while
    anything waits or was refused.  None where the recorder runs no keeper."""
    said = (health or {}).get("keeper")
    if not isinstance(said, Mapping):
        return None
    if said.get("none_named"):
        # No keeper folder named in the settings (block 36, section 5): the sentence, in red, the row's own box.
        return Cell("kept", "Kept on the NAS", str(said.get("words") or ""), "", problem=True, wide=True)
    detail = f"{int(said.get('kept') or 0):,} files, {_bytes(int(said.get('kept_bytes') or 0))} · {said.get('to') or ''}"
    if isinstance(said.get("first_round"), Mapping):
        # The keeper's first round goes on (block 37, section 4): its files on their way are not "waiting", and
        # nothing is wrong - the muted colour; red only for a NAS that does not answer, or a refusal.
        problem = bool(said.get("waiting_since") or said.get("refused"))
        return Cell("kept", "Kept on the NAS", str(said.get("words") or ""), detail, problem=problem, wide=True,
                    muted=not problem)
    problem = bool(said.get("waiting_since") or said.get("waiting_files") or said.get("refused"))
    return Cell("kept", "Kept on the NAS", str(said.get("words") or ""), detail, problem=problem, wide=True)


def _archive_cell(health: Mapping[str, Any] | None) -> Cell:
    """"on this PC 7 days, 8.4 GB · on the NAS since 10 September", or in red the
    days waiting for a NAS that does not answer - as the recorder last said it."""
    said = (health or {}).get("archive_move") or {}
    if not said:
        return Cell("archive", "Archive", "not said by the recorder yet", "", wide=True)
    where = str(said.get("nas_directory") or "")
    if said.get("raw_days") is not None:
        # The diet (block 18, section 4): this PC's days on the first line, the days
        # already on the NAS from before it on the second - his to delete.
        return Cell("archive", "Archive", str(said.get("words") or ""), str(said.get("nas_words") or ""), wide=True)
    if said.get("problem"):
        here = (f"on this PC {int(said.get('local_days') or 0)} days, "
                f"{_bytes(int(said.get('local_bytes') or 0))}; nothing is removed until its copy on the NAS is checked")
        return Cell("archive", "Archive", str(said.get("words") or ""), here, problem=True, wide=True)
    return Cell("archive", "Archive", str(said.get("words") or ""),
                f"days older than seven move to {where}" if where else "", wide=True)


def _bytes(value: int) -> str:
    from .archive import human_bytes

    return human_bytes(value)


def _areas_not_read(last: Mapping[str, Any]) -> str:
    """"3 of the account's areas were not read: unlocked dyes: ...", or "".

    Each address the recorder reads is an area of its own, so one refusal costs
    the others nothing - and the line has to say that one was refused, or a read
    missing a third of the account reads as a clean one (block 11, section 12).
    """
    problems = [str(p) for p in ((last or {}).get("problems") or ()) if str(p).strip()]
    if not problems:
        return ""
    first = problems[0]
    if len(first) > 90:
        first = first[:87].rstrip() + "..."
    if len(problems) == 1:
        return f"1 area not read: {first}"
    return f"{len(problems):,} areas not read, the first: {first}"


def account_read_failed(last: Mapping[str, Any]) -> str:
    """"account read failed at 10:35: <reason>", "no key; not read", or "" for a read that worked."""
    error = str((last or {}).get("error") or "")
    if not error:
        return ""
    if "no API key" in error:
        return "no key; not read"
    from .account import read_failed_because

    return (f"account read failed at {when(last.get('finished_at') or last.get('started_at'))}: "
            f"{read_failed_because(error)}")


def _daily_after_an_update(settings: Settings, now: _dt.datetime) -> str:
    """"daily until 22 September, after the update of the 15th", or ""."""
    try:
        from .refresh import daily_words

        return daily_words(settings, now=now)
    except Exception:  # noqa: BLE001 - a clause on a screen is not worth a crash
        return ""


def _vault_short_words(settings: Settings) -> str:
    """The Vault clause for the account row, or "" when the read was whole.

    Read from the archive and the reference folder, both of which this window
    only ever reads; a folder it cannot open is no clause at all.
    """
    try:
        from .account import AccountState, vault_short_words
        from .graph.vault import VaultSeason

        season = VaultSeason.load(settings.reference.directory)
        from .own_reads import own_account_root

        return vault_short_words(AccountState.load(settings.storage.directory, own=own_account_root(settings)),
                                 season.listings)
    except Exception:  # noqa: BLE001 - a clause on a screen is not worth a crash
        return ""


def _today_or_day(stamp: Any, now: _dt.datetime) -> str:
    parsed = parse_time(str(stamp)) if stamp else None
    if parsed is None:
        return "on an unknown day"
    return "today" if parsed.astimezone().date() == now.astimezone().date() else f"on {day_and_month(stamp)}"


def _overdue(due: Any, now: _dt.datetime) -> bool:
    """A cell is red when the thing that feeds it is past its own next-due.

    Late by a minute is a slow sweep; late by its whole interval again is a
    program that has stopped doing the one thing it is for.
    """
    parsed = parse_time(str(due)) if due else None
    return parsed is not None and now > parsed + _dt.timedelta(minutes=5)


def _reference_cell(settings: Settings, now: _dt.datetime, refresh: Mapping[str, Any]) -> Cell:
    try:
        manifest = Manifest.load(Path(settings.reference.directory) / MANIFEST_FILENAME)
    except Exception as exc:  # noqa: BLE001
        return Cell("reference", "Reference data", "cannot say",
                    f"the manifest is not readable ({exc.__class__.__name__})", problem=True)
    # A retired source's entry is passed over (block 43, section 5: gw2efficiency's blacklist): the refresh job drops
    # it from the manifest when it next opens it, and until then - or on a PC reading the mirror - it is no dataset
    # that can ever be current again, as the refresh job's own rows already say (refresh.py).
    from .pipeline import RETIRED

    entries = {name: entry for name, entry in manifest.sources.items() if name not in RETIRED}
    behind = list(refresh.get("behind_the_update") or ())
    # Current and not behind.  A dataset behind the update is not current, and
    # the failed ones were already out of the "current" list: subtracting all of
    # them again said "39 of 45 current" when 42 were.
    current = [e for e in entries.values() if e.status == "current" and e.name not in behind]
    value = f"{len(current)} of {len(entries)} current"
    if behind:
        value = f"{len(current)} of {len(entries)} current · {len(behind)} still from before the update"
    looked = [(e.name, parse_time(e.last_checked or e.last_verified or e.fetched_at))
              for e in entries.values()]
    looked = [(name, at) for name, at in looked if at is not None]
    detail = "nothing loaded yet"
    if looked:
        newest = max(looked, key=lambda pair: pair[1])
        oldest = min(looked, key=lambda pair: pair[1])
        detail = (f"newest: {newest[0]}, {ago(newest[1].isoformat(), now)} · "
                  f"oldest: {oldest[0]}, {ago(oldest[1].isoformat(), now)}")
    week = _daily_after_an_update(settings, now)
    if week:
        detail += f" · {week}"
    problem = any(e.status in ("stale", "failed") for e in entries.values())
    return Cell("reference", "Reference data", value, detail, problem=problem)


# ------------------------------------------------------- the drop live feed --

def archive_path(settings: Settings | None = None) -> Path:
    """Which Black Box archive this computer reads: the setting, or the local copy.

    One source for the whole of Compass.  ``drops.archive_path`` is what the
    Drops tab reads and what the settings page documents, so it is what this
    window reads too.
    """
    said = str(getattr(getattr(settings, "drops", None), "archive_path", "") or "")
    if said:
        return Path(said)
    return Path(os.environ.get(ARCHIVE_ENV, "")).joinpath(*ARCHIVE_PARTS)


def _read_only_uri(path: Path) -> str:
    """A read-only SQLite URI for this archive, network share included.

    Asked of the Drops tab's own reader rather than worked out a second time
    here: a share has to be spelled with four slashes or SQLite reads the
    machine name as a URI authority and refuses it, and two copies of that rule
    are two chances to get it wrong.
    """
    from .blackbox import Archive

    return Archive(path).uri()


def real_name(machine: Any) -> str:
    """What a computer is called now, whatever the archive filed it under."""
    said = str(machine or "").strip()
    return RENAMED_MACHINES.get(said.upper(), said)


def fold_renames(rows: Iterable[tuple[Any, Any, Any]]) -> dict[str, dict[str, Any]]:
    """Per computer: how many drops, and the newest, old names folded in.

    Merged rather than hidden: a renamed computer's counts add up and its newest
    drop is the newest under either name.
    """
    folded: dict[str, dict[str, Any]] = {}
    for machine, drops, newest in rows:
        name = real_name(machine)
        if not name:
            continue
        held = folded.setdefault(name, {"drops": 0, "newest": ""})
        held["drops"] += int(drops or 0)
        at = parse_time(str(newest)) if newest else None
        keeping = parse_time(str(held["newest"])) if held["newest"] else None
        if at is not None and (keeping is None or at > keeping):
            held["newest"] = str(newest)
    return folded


def newest_drop_per_machine(path: Path | None = None) -> tuple[dict[str, dict[str, Any]], str]:
    """Each computer's drops - how many, and the newest - and any reason it is
    unknown.

    Read-only, and read without ever taking a write lock: the task that
    combines every computer's archive holds this same file, and a window must
    never be the reason a combine fails.  Nothing here is stored.

    The count comes free: both readings are the same scan of the same covering
    index - measured at 0.18 s on the 1.5 million row archive - so counting
    costs nothing and lets a rename be folded in as a merge rather than a
    choice between two rows.
    """
    from . import nas

    path = path or archive_path()
    try:
        there = nas.exists(path)
    except nas.NasNotAnswering:
        # Five seconds at most, once in five minutes: the page used to wait 21
        # seconds on every refresh for a NAS that was off.
        return {}, nas.words(path)
    if not there:
        # Named in full, because which file it looked for is the whole question
        # when two screens disagree about the newest drop.
        return {}, f"no drop archive at {path} yet"
    try:
        conn = sqlite3.connect(_read_only_uri(path), uri=True, timeout=2.0)
    except sqlite3.Error as exc:
        return {}, f"the drop archive at {path} could not be opened ({exc.__class__.__name__})"
    try:
        rows = conn.execute("SELECT machine, COUNT(*), MAX(occurred_at) "
                            "FROM events GROUP BY machine").fetchall()
    except sqlite3.Error as exc:
        return {}, f"the drop archive at {path} could not be read ({exc.__class__.__name__})"
    finally:
        conn.close()
    return fold_renames(rows), ""


def _at_or_never(stamp: Any) -> _dt.datetime:
    """For ordering: the time itself, and the beginning of time for no time.

    Stamps from two computers can be written with different offsets, and then
    the later one is not the larger string.
    """
    at = parse_time(str(stamp)) if stamp else None
    return at or _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)


def _drop_phrase(stamp: Any, now: _dt.datetime) -> str:
    """The newest drop's time, and its day when that is not today.

    Always a time.  "None today" on its own was the fault of the first night:
    the newest drop was eleven hours old and the line said nothing about when.
    """
    at = parse_time(str(stamp)) if stamp else None
    if at is None:
        return "at a time that could not be read"
    local, today = at.astimezone(), now.astimezone().date()
    if local.date() == today:
        return f"{local:%H:%M}"
    if local.date() == today - _dt.timedelta(days=1):
        return f"yesterday {local:%H:%M}"
    return f"on {day_and_month(stamp)} {local:%H:%M}"


def _fed_the_combine(at: _dt.datetime | None, combined: _dt.datetime | None,
                     every: _dt.timedelta | None) -> _dt.datetime | None:
    """Which of that computer's backups the last combine actually read.

    Naming its newest backup would claim a freshness the copy on this disk does
    not have: a backup made after the combine ran has not reached this computer
    yet.  The backups run on a clock - every two hours - so stepping back from
    the newest one by that interval says which was the last one before the
    combine, and that is the copy these drops came from.
    """
    if at is None or combined is None or at <= combined:
        return at
    if every is None or every.total_seconds() <= 0:
        return None                      # the schedule is unknown; say nothing rather than guess
    steps = int((at - combined).total_seconds() // every.total_seconds()) + 1
    return at - steps * every


def _every(task: Mapping[str, Any] | None) -> _dt.timedelta | None:
    """How often a scheduled task runs, from its own last and next run."""
    last, nxt = parse_time(str((task or {}).get("last_run") or "")), parse_time(str((task or {}).get("next_run") or ""))
    return nxt - last if last and nxt and nxt > last else None


def _which_copy(pc: str, backups: Mapping[str, _dt.datetime] | None,
                combine: Mapping[str, Any] | None, backup: Mapping[str, Any] | None = None) -> str:
    """Which copy of the archive those times were read from.

    This window reads whichever archive ``drops.archive_path`` names, which is
    the one the Drops tab reads.  A drop recorded on another computer reaches it
    by that computer's backup to the NAS and then the combine, so the line can
    never be fresher than the two of them together - every two hours and every
    three.  Saying so is the honesty: a line that looked live would be claiming
    something no copy anywhere can support.
    """
    combined = parse_time(str((combine or {}).get("last_run") or ""))
    at = _fed_the_combine((backups or {}).get(pc), combined, _every(backup))
    said = []
    if at is not None:
        said.append(f"from the {when(at.isoformat())} backup")
    if combined is not None:
        said.append(f"combined {when(combined.isoformat())}")
    return ", ".join(said)


def _recording_row(now: _dt.datetime, backups: Mapping[str, _dt.datetime] | None = None,
                   combine: Mapping[str, Any] | None = None,
                   backup: Mapping[str, Any] | None = None,
                   settings: Settings | None = None) -> Row:
    per_machine, trouble = newest_drop_per_machine(archive_path(settings))
    if trouble:
        return Row("recording", "Recording", Chip("cannot say", "bad"), trouble, [], problem=True)
    if not per_machine:
        return Row("recording", "Recording", Chip("working", "busy"),
                   "no drops recorded yet", [])
    ordered = sorted(per_machine.items(), key=lambda pair: _at_or_never(pair[1]["newest"]),
                     reverse=True)
    parts = []
    for pc, held in ordered:
        if not held.get("newest"):
            parts.append(f"no drops recorded yet on {pc}")
            continue
        said = f"{_drop_phrase(held['newest'], now)} on {pc}"
        parts.append(said if parts else f"Last drop {said}")
    copy = _which_copy(ordered[0][0], backups, combine, backup)
    if copy:
        parts.append(copy)
    # Which file these figures came out of, so this row and the Drops tab can be
    # held to the same answer rather than quietly reading different archives.
    notes = [f"read from {archive_path(settings)}"]
    return Row("recording", "Recording", Chip("working", "busy"), " · ".join(parts), notes)


# ------------------------------------------ the drop live feed's three cards --
# Block 17, section 9 (his yes of 23 September 20:5x): once Compass listens to
# DRF itself, the section says whether it is listening, the last drop it heard,
# and what Black Box's archive - the past, read-only - holds.  Black Box's two
# scheduled jobs (backup and combine) have nothing left to do after the switch,
# so their cards are no longer drawn.

LISTENING_TITLE = "Listening to DRF"
LAST_DROP_TITLE = "Last drop"
OLD_ARCHIVE_TITLE = "The old archive"
WORKING, NOT_LISTENING_CHIP, UNREACHABLE_CHIP = "working", "not listening", "unreachable"
LISTENING_WORDS = "since {since} · {messages} today, the last at {last}"
LISTENING_QUIET = "since {since} · no messages today"
UNREACHABLE_WORDS = "since {since}, trying again"
RAW_NOTE = "every message kept as it arrived in {path}"
LAST_DROP_WORDS = "{at}{where}, seen by {seen} · {events:,} today"
BOTH_PCS = "both PCs"
OLD_ARCHIVE_WORDS = "Black Box's {count:,} drops up to {day}, read-only {where}"
#: The window's drops heard and not judged yet (block 29, section 1): said on the
#: card and in the window's log, never silent, whenever the judging is behind.
HEARD_NOT_JUDGED = "{drops} heard, not judged yet"


def heard_not_judged(drops: int) -> str:
    """"1 drop heard, not judged yet", "2,480 drops heard, not judged yet"."""
    from .words import counted

    return HEARD_NOT_JUDGED.format(drops=counted(int(drops), "drop"))


def _judging_note(settings: Settings, now: _dt.datetime) -> str:
    """The window's own count of drops heard and not judged yet, from its heartbeat on
    this PC while it is recent; "" when none wait (or no window beats here)."""
    beat, _ = _read_json(Path(settings.storage.state_directory) / "window" / WINDOW_BEAT)
    part = (beat or {}).get("judging") if isinstance(beat, Mapping) else None
    if not isinstance(part, Mapping) or _too_quiet((beat or {}).get("written_at"), now):
        return ""
    drops = int(part.get("waiting_drops") or 0)
    return heard_not_judged(drops) if drops > 0 else ""
ON_THE_NAS, ON_THIS_PC = "on the NAS", "on this PC"


def _clock_words(stamp: Any, now: _dt.datetime, *, seconds: bool = False) -> str:
    """"19:23" today, "yesterday 19:23", "22 September 19:23" before that."""
    at = parse_time(str(stamp)) if stamp else None
    if at is None:
        return "?"
    local, today = at.astimezone(), now.astimezone().date()
    clock = f"{local:%H:%M:%S}" if seconds else f"{local:%H:%M}"
    if local.date() == today:
        return clock
    if local.date() == today - _dt.timedelta(days=1):
        return f"yesterday {clock}"
    return f"{local.day} {local:%B} {clock}"


def _drf_part(settings: Settings) -> tuple[Mapping[str, Any] | None, str]:
    """The recorder's health file's "drf" part, and why there is none."""
    from .everywhere import NO_DRF_PART

    health, trouble = _read_json(_producers_state(settings) / "market" / "market-health.json")
    if health is None:
        return None, trouble
    part = health.get("drf")
    return (part, "") if isinstance(part, Mapping) else (None, NO_DRF_PART)


def _listening_row(settings: Settings, now: _dt.datetime, part: Mapping[str, Any] | None = None,
                   trouble: str = "") -> Row:
    """"Listening to DRF": WORKING with since when, the day's messages and the
    last one's time; NOT LISTENING with why; UNREACHABLE since when."""
    from .drf import LISTENING, NO_TOKEN, UNREACHABLE

    if part is None and not trouble:
        part, trouble = _drf_part(settings)
    if part is None:
        return Row("drf", LISTENING_TITLE, Chip("cannot say", "bad"), trouble, [], problem=True)
    state, since = str(part.get("state") or ""), _clock_words(part.get("since"), now)
    notes = [RAW_NOTE.format(path=part["raw_path"])] if part.get("raw_path") else []
    waiting = _judging_note(settings, now)
    if waiting:
        notes.append(waiting)
    if state == LISTENING:
        count = int(part.get("messages_today") or 0)
        if count and part.get("last_message_at"):
            messages = f"{count:,} message" + ("" if count == 1 else "s")
            saying = LISTENING_WORDS.format(since=since, messages=messages,
                                            last=_clock_words(part.get("last_message_at"), now, seconds=True))
        else:
            saying = LISTENING_QUIET.format(since=since)
        return Row("drf", LISTENING_TITLE, Chip(WORKING, "busy"), saying, notes)
    if state == UNREACHABLE:
        return Row("drf", LISTENING_TITLE, Chip(UNREACHABLE_CHIP, "warn"), UNREACHABLE_WORDS.format(since=since),
                   notes, problem=True)
    reason = str(part.get("reason") or "")
    return Row("drf", LISTENING_TITLE, Chip(NOT_LISTENING_CHIP, "bad"), NO_TOKEN if reason == NO_TOKEN else reason,
               notes, problem=True)


def _record_today(path: Path, now: _dt.datetime) -> list[dict[str, Any]]:
    """Today's lines of Compass's drop record and the newest line, read from the
    end of the file backwards: the record grows by thousands of lines a day and
    this window is drawn every few seconds."""
    if not path.is_file():
        return []
    start = now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0) - _dt.timedelta(hours=1)
    lines: list[dict[str, Any]] = []
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        where, rest, older = handle.tell(), b"", 0
        while where > 0 and older < 200:
            step = min(65536, where)
            where -= step
            handle.seek(where)
            parts = (handle.read(step) + rest).split(b"\n")
            rest = parts.pop(0) if where > 0 else b""
            for raw in reversed(parts):
                try:
                    row = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(row, dict) or row.get("kind") != "drop":
                    continue
                at = parse_time(str(row.get("at") or ""))
                if at is not None and at < start and lines:
                    older += 1
                    continue
                lines.append(row)
    lines.reverse()
    return lines


def _last_drop_row(settings: Settings, now: _dt.datetime, recorder_machine: str = "") -> Row:
    """"Last drop": the newest drop of Compass's own record, which PCs heard it,
    and the day's count of events; the NOT KNOWN words when there is no record."""
    from .droprecord import fold, lines_on, record_path
    from .everywhere import NO_DROP_HEARD

    try:
        lines = _record_today(record_path(settings.storage.state_directory), now)
    except OSError as exc:
        return Row("lastdrop", LAST_DROP_TITLE, Chip("cannot say", "bad"),
                   f"Compass's drop record could not be read ({exc.__class__.__name__})", [], problem=True)
    drops = fold(lines)
    if not drops:
        return Row("lastdrop", LAST_DROP_TITLE, Chip("not known", "warn"), NO_DROP_HEARD, [])
    newest = drops[-1]
    seen = [str(m).upper() for m in (newest.get("seen_by") or [newest.get("machine") or ""]) if m]
    playing = [m for m in seen if m != recorder_machine.upper()] if recorder_machine else []
    today = now.astimezone().date().isoformat()
    events = sum(len(d.get("items") or ()) + len(d.get("currencies") or ()) for d in fold(lines_on(lines, today)))
    saying = LAST_DROP_WORDS.format(at=_clock_words(newest.get("at"), now, seconds=True),
                                    where=f" on {playing[0]}" if len(playing) == 1 else "",
                                    seen=BOTH_PCS if len(seen) >= 2 else (seen[0] if seen else "?"),
                                    events=events)
    return Row("lastdrop", LAST_DROP_TITLE, Chip("ok"), saying, [])


def _old_archive_row(settings: Settings | None, now: _dt.datetime) -> Row:
    """"The old archive": how many drops Black Box's archive holds and its last
    day, measured off the file itself, read-only."""
    from . import nas

    path = archive_path(settings)
    per_machine, trouble = newest_drop_per_machine(path)
    if trouble:
        return Row("oldarchive", OLD_ARCHIVE_TITLE, Chip("cannot say", "bad"), trouble, [], problem=True)
    count = sum(int(held.get("drops") or 0) for held in per_machine.values())
    newest = max((held.get("newest") for held in per_machine.values() if held.get("newest")),
                 key=_at_or_never, default="")
    saying = OLD_ARCHIVE_WORDS.format(count=count, day=day_and_month(newest) if newest else "no day",
                                      where=ON_THE_NAS if nas.is_remote(path) else ON_THIS_PC)
    return Row("oldarchive", OLD_ARCHIVE_TITLE, Chip("ok"), saying, [f"read from {path}"])


def drop_cards(settings: Settings, now: _dt.datetime) -> list[Row]:
    """The drop live feed's three cards, in his order."""
    part, trouble = _drf_part(settings)
    recorder = str((part or {}).get("machine") or "")
    return [_listening_row(settings, now, part, trouble),
            _last_drop_row(settings, now, recorder),
            _old_archive_row(settings, now)]


def backups_folder(settings: Settings | None = None) -> str:
    """Where Black Box backs each computer's archive up: the setting, never a constant.

    It used to be written into this module, so pointing the drop archive at a
    scratch share still had this window read the real NAS.
    """
    from gw2api.settings import DEFAULT_DROP_BACKUPS

    said = str(getattr(getattr(settings, "drops", None), "backups_directory", "") or "")
    return said or DEFAULT_DROP_BACKUPS


def nas_backups(root: str | None = None, *, settings: Settings | None = None
                ) -> tuple[dict[str, _dt.datetime], str]:
    """When each computer last backed its archive up, from the folder itself."""
    from . import nas

    root = root or backups_folder(settings)
    folder = Path(root)

    def listing(_: str) -> dict[str, _dt.datetime]:
        if not folder.is_dir():
            raise FileNotFoundError(root)
        found: dict[str, _dt.datetime] = {}
        for child in folder.iterdir():
            archive = child / "archive.db"
            if child.is_dir() and archive.is_file():
                at = _dt.datetime.fromtimestamp(archive.stat().st_mtime, tz=_dt.timezone.utc)
                # A folder under a computer's old name is that computer: the
                # newest of the two is when it last backed anything up.
                name = real_name(child.name)
                if name not in found or at > found[name]:
                    found[name] = at
        return found

    try:
        found = nas.look(root, listing)
    except nas.NasNotAnswering:
        return {}, nas.words(root)
    except OSError:
        return {}, f"the backup folder on the NAS could not be listed ({root})"
    return found, "" if found else f"no computer has backed anything up to {root} yet"


def _backup_row(now: _dt.datetime, found: Mapping[str, _dt.datetime] | None = None,
                trouble: str | None = None, task: Mapping[str, Any] | None = None) -> Row:
    if found is None or trouble is None:
        found, trouble = nas_backups()
    task = task if task is not None else task_info(BACKUP_TASK)
    if trouble:
        return Row("backup", "Backed up to the NAS", Chip("cannot say", "bad"), trouble,
                   _last_good(found, now), problem=True)
    if task.get("failed"):
        return Row("backup", "Backed up to the NAS", Chip("failed", "bad"),
                   f"Could not reach the NAS at {when(task.get('last_run'))} · "
                   f"next try {when(task.get('next_run'))}",
                   _last_good(found, now), problem=True)
    parts = [f"{pc} {_backup_words(at, now)}" for pc, at in sorted(found.items())]
    if task.get("next_run"):
        parts.append(f"next {when(task['next_run'])}")
    return Row("backup", "Backed up to the NAS", Chip("ok"), " · ".join(parts), [])


def _backup_words(at: _dt.datetime, now: _dt.datetime) -> str:
    """An old backup is information, not a fault: a computer that was off has
    nothing to back up.  Today it is a time; before that it is how long ago."""
    return when(at.isoformat()) if at.astimezone().date() == now.astimezone().date() \
        else ago(at.isoformat(), now)


def _last_good(found: Mapping[str, _dt.datetime], now: _dt.datetime) -> list[str]:
    if not found:
        return []
    return ["Last good copies: " + " · ".join(f"{pc} {_backup_words(at, now)}"
                                              for pc, at in sorted(found.items()))]


def _combine_row(now: _dt.datetime, task: Mapping[str, Any] | None = None, *, nas_down: str = "") -> Row:
    task = task if task is not None else task_info(COMBINE_TASK)
    if nas_down:
        # Task Scheduler still says it ran; with the NAS not answering there is
        # nothing it could have combined, so the row is red with the reason.
        return Row("combine", "Combined from every PC", Chip("cannot say", "bad"), nas_down,
                   [f"last combine {when(task.get('last_run'))} · next {when(task.get('next_run'))}"],
                   problem=True)
    if task.get("trouble"):
        return Row("combine", "Combined from every PC", Chip("cannot say", "bad"),
                   task["trouble"], [], problem=True)
    if task.get("failed"):
        return Row("combine", "Combined from every PC", Chip("failed", "bad"),
                   f"The last combine failed at {when(task.get('last_run'))} · "
                   f"next try {when(task.get('next_run'))}", [], problem=True)
    return Row("combine", "Combined from every PC", Chip("ok"),
               f"{when(task.get('last_run'))} · next {when(task.get('next_run'))}", [])


def _next_at(after: _dt.datetime, every_hours: int, minute: int, anchor: int = 0) -> _dt.datetime:
    """The next time a thing that runs every so many hours at a fixed minute is due."""
    here = after.astimezone()
    at = here.replace(minute=minute, second=0, microsecond=0)
    while at <= here or at.hour % every_hours != anchor % every_hours:
        at += _dt.timedelta(hours=1)
    return at


def _from_the_nas(last: _dt.datetime | None, now: _dt.datetime, every_hours: int, minute: int,
                  anchor: int = 0) -> dict[str, Any]:
    """What a viewer says about a job it cannot ask Task Scheduler about: when the NAS
    copy says it last ran, and when the clock says it runs next."""
    return {"last_run": last.isoformat() if last is not None else None,
            "next_run": _next_at(now, every_hours, minute, anchor).isoformat(),
            "result": "", "failed": False, "from_the_nas": True}


def _black_box_tasks(settings: Settings, now: _dt.datetime,
                     backups: Mapping[str, _dt.datetime]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The two tasks as this PC can know them: asked here, or read off the NAS on a viewer."""
    from .viewer import is_viewer

    if not is_viewer(settings):
        return task_info(BACKUP_TASK), task_info(COMBINE_TASK)
    combined = None
    try:
        from . import nas

        stamp = nas.look(archive_path(settings), lambda p: Path(p).stat().st_mtime, seconds=4)
        combined = _dt.datetime.fromtimestamp(float(stamp), tz=_dt.timezone.utc)
    except (OSError, ValueError, TypeError):
        combined = None
    newest_backup = max(backups.values()) if backups else None
    return (_from_the_nas(newest_backup, now, BACKUP_EVERY_HOURS, BACKUP_MINUTE, BACKUP_ANCHOR),
            _from_the_nas(combined, now, COMBINE_EVERY_HOURS, COMBINE_MINUTE, COMBINE_ANCHOR))


def task_info(name: str) -> dict[str, Any]:
    """What Task Scheduler says about one task.  Asked, never changed."""
    try:
        done = subprocess.run(["schtasks", "/query", "/tn", name, "/fo", "CSV", "/v"],
                              capture_output=True, text=True, timeout=20,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        return {"trouble": f"Task Scheduler could not be asked ({exc.__class__.__name__})"}
    if done.returncode != 0:
        return {"trouble": f"there is no scheduled task called \"{name}\" on this computer"}
    rows = list(csv.DictReader(io.StringIO(done.stdout)))
    if not rows:
        return {"trouble": f"Task Scheduler said nothing about \"{name}\""}
    row = rows[0]
    result = str(row.get("Last Result") or "").strip()
    return {
        "last_run": _task_time(row.get("Last Run Time")),
        "next_run": _task_time(row.get("Next Run Time")),
        "result": result,
        "failed": bool(result) and result not in ("0", "267009", "267011"),
        "trouble": "",
    }


def _task_time(said: Any) -> str | None:
    """Task Scheduler's local time, as an ISO stamp the rest of this reads."""
    text = str(said or "").strip()
    if not text or text.upper().startswith("N/A"):
        return None
    for shape in ("%m/%d/%Y %I:%M:%S %p", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return _dt.datetime.strptime(text, shape).astimezone().isoformat()
        except ValueError:
            continue
    return None


# ------------------------------------------------------------- the picture --

_LAST: dict[str, Any] = {}
_LOCK = threading.Lock()


def picture(settings: Settings, *, now: _dt.datetime | None = None, fresh: bool = False,
            recorder: bool = False) -> dict[str, Any]:
    """Everything on the page, in one read.

    Held for a few seconds so the page and the watcher that flashes the taskbar
    share one look at the archive rather than taking two.  ``recorder``: the page is
    the Compass Recorder's (block 23, section 3) - its heading, its menu, its footer
    and the rows of the jobs he stopped.
    """
    if now is None:
        # Ages on the API's clock: this window asks the API nothing itself, so it
        # takes what the recorder measured against every answer it had.
        from gw2api.clock import CLOCK_GUARD

        from .viewer import is_viewer, mirror_answers, reads_copy

        said: Mapping[str, Any] = {}
        # Never a wait on a share that is down; a local copy is read whatever the NAS does.
        if not is_viewer(settings) or reads_copy(settings) or mirror_answers(settings):
            said = ((_read_json(_producers_state(settings) / "market" / "market-health.json")[0]
                     or {}).get("clock") or {})
        CLOCK_GUARD.adopt(float(said.get("skew_seconds") or 0.0), parse_time(said.get("since")))
        now = CLOCK_GUARD.now()
    with _LOCK:
        held = _LAST.get("picture")
        at = _LAST.get("at")
        if held is not None and at is not None and not fresh and (now - at).total_seconds() < CACHE_SECONDS \
                and _LAST.get("recorder") == recorder and _LAST.get("stopped") == _stopped_mark(settings):
            return held
    built = _build(settings, now)
    if recorder and not built.get("viewer"):
        built = _as_the_recorder(settings, built, now)
    with _LOCK:
        _LAST["picture"], _LAST["at"] = built, now
        _LAST["recorder"], _LAST["stopped"] = recorder, _stopped_mark(settings)
    return built


def _stopped_mark(settings: Settings) -> str:
    from .recorder_program import stopped_words

    return stopped_words(settings)


def _as_the_recorder(settings: Settings, built: dict[str, Any], now: _dt.datetime) -> dict[str, Any]:
    """The Compass Recorder's page (block 23, section 3): its heading with this PC's
    name, the menu, both footer sentences - its own first - and - while he has
    stopped the recording - each stopped job's row saying so in the muted colour,
    never red, the header line saying so, and the "Listening to DRF" card stopped
    with the recorder.  The door's row comes stopped already from ``_door_row``, as
    it does everywhere it is shown (phone 2, section 2).  Its three sections side by
    side (block 24, section 5): a viewer's health window is not this page and is
    unchanged."""
    from .recorder_program import DRF_STOPPED, FOOTER as RECORDER_FOOTER, HEADING, JOBS, NOTHING_RECORDED, \
        RECORDING_STOPPED, STOPPED_CHIP, job_pid, menu, stopped_clock, stopped_words

    # Its own commit in its heading (block 52, section 3): the page has a row for every
    # program but itself.  This page is served by the Compass Recorder's own process
    # (server.py: only a window with its recorder_program asks for it), so the commit
    # is the one it started on - never "commit not written".
    out = {**built, "title": HEADING.format(machine=built["machine"], commit=running_commit()),
           "footer": f"{RECORDER_FOOTER} {FOOTER}", "menu": menu(settings), "layout": "side"}
    words = stopped_words(settings)
    if not words:
        return out
    state = _producers_state(settings)
    jobs = {job.key: job for job in JOBS}
    programs = []
    for row in built["programs"]:
        job = jobs.get(row.get("key"))
        # A pid file a lock check wrote ("checking") is no job's: the job is not running.
        if job is not None and look_at(job_pid(job, state)) is None:
            row = Row(job.key, row["name"], Chip(STOPPED_CHIP, "muted"), words, list(row.get("notes") or []),
                      muted=True, also=NOTHING_RECORDED if job.key == "recorder" else "").to_dict()
        programs.append(row)
    out["programs"] = programs
    # The DRF listener lives in the recorder: stopped with it, its notes kept.
    clock = stopped_clock(settings)
    drops = [Row(row["key"], row["name"], Chip(STOPPED_CHIP, "muted"), DRF_STOPPED.format(clock=clock),
                 list(row.get("notes") or []), muted=True).to_dict() if row.get("key") == "drf" else row
             for row in built.get("drops") or []]
    out["drops"] = drops
    problems = [r["key"] for r in programs + drops if r.get("problem")] + \
        [c["key"] for c in built.get("data") or [] if c.get("problem")]
    out["problems"] = problems
    # The stopped words win on the header line, in the muted colour; a red row
    # elsewhere is still red.
    out["header"] = RECORDING_STOPPED.format(clock=clock)
    out["header_tone"] = "muted"
    return out


#: How old DEDICATED-PC's newest published health may be before a viewer says it stopped.
PUBLISHED_STALE = _dt.timedelta(minutes=15)
#: How long a peer PC may be silent before it reads "not heard from".
PEER_ALLOWANCE = _dt.timedelta(minutes=3)
PEER_FILENAME = "health.json"
_PEER_WRITTEN: dict[str, float] = {}


def read_peers(settings: Settings) -> list[dict[str, Any]]:
    """What each other PC's viewer last wrote under the mirror's peers folder."""
    from . import nas
    from .publish import PEERS_DIRNAME, published_root

    root = published_root(settings)
    if root is None:
        return []
    mine = machine_name().upper()

    def read(folder: str) -> list[dict[str, Any]]:
        found = []
        base = Path(folder)
        if not base.is_dir():
            return found
        for path in sorted(base.glob(f"*/{PEER_FILENAME}")):
            try:
                # Another PC writes each of these every minute (3.1).
                said = json.loads(shared.read_text(path))
            except (OSError, ValueError):
                continue
            if isinstance(said, dict) and str(said.get("machine") or "").upper() != mine:
                found.append(said)
        return found

    try:
        return nas.look(root / PEERS_DIRNAME, read)
    except OSError:
        return []


def _peer_rows(settings: Settings, now: _dt.datetime) -> list[Row]:
    rows = []
    for peer in read_peers(settings):
        machine = str(peer.get("machine") or "another PC").upper()
        written = parse_time(str(peer.get("written_at") or ""))
        name = f"{machine} window"
        waiting = _changes_waiting(settings, machine, now)
        files = peer_files_words(settings, machine)
        # The speeds that PC works his ways out at, as its window wrote them (block 46, (d)).
        speeds = [str(line) for line in peer.get("speeds") or () if line]
        if written is not None and now - written <= PEER_ALLOWANCE:
            read = peer.get("read_mirror_at") or peer.get("written_at")
            # Its window's start and the commit it runs, while it is open (block 51, section 3); a file
            # older code wrote says "commit not written".
            commit = ([alive_since(parse_time(str(peer.get("started_at") or "")), peer)]
                      if peer.get("window_open") else [])
            rows.append(Row(f"peer-{machine}", name, Chip("alive"),
                            f"alive, read the mirror at {when(read)}" + waiting,
                            ([str(peer.get("window_words") or "")] if peer.get("window_words") else [])
                            + ([files] if files else []) + speeds + commit))
        else:
            rows.append(Row(f"peer-{machine}", name, Chip("not heard from", "warn"),
                            f"not heard from since {when(peer.get('written_at'))}" + waiting,
                            ([files] if files else []) + speeds))
    return rows


#: The speeds table (block 46, (d)): the speeds this PC works his ways out at - measured from his own rows as he rides
#: (compass.routes.speeds; written where the game runs) - on the row of the window that measures them, and on
#: DEDICATED-PC's page under that PC's row (the window writes them beside its row on the NAS each minute).
SPEEDS_LEAD = "your speeds, measured from your own rows as you ride:"


def speeds_words(settings: Settings) -> list[str]:
    """The lead and the table - "on foot: 6.77 m/s", ..., "griffon: the skyscale's 15.64 m/s until your own rows
    measure it" - or none where this PC has measured none (no game here, or no way worked out yet)."""
    from .routes import speeds as speeds_module

    kept = speeds_module.read(settings.storage.state_directory)
    return [SPEEDS_LEAD] + speeds_module.table_words(kept) if kept else []


#: What each of a PC's files under the mirror's peers folder is called on its row, in the
#: order the row says them: its journal, then its day files by kind (block DR1, section 1:
#: the karma add-on's lines are counted with the others).
PEER_DAY_FILES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("positions",), "????-??-??.jsonl", "of its track"),
    (("karma",), "????-??-??.jsonl", "of the karma add-on's lines"),
    (("drf", "raw"), "????-??-??.log", "of raw DRF"),
)
_PEER_FILES_SAID: dict[str, tuple[float, str]] = {}


def peer_files_words(settings: Settings, machine: str) -> str:
    """"its files on the NAS: the journal, 7 days of its track, 2 days of the karma add-on's
    lines, 3 days of raw DRF": what that PC keeps under peers/<MACHINE>/ for this one to take,
    counted.  Looked at once a minute at most; "" when nothing is there or the NAS is quiet."""
    import time as _time

    from . import nas
    from .publish import PEERS_DIRNAME, published_root

    root = published_root(settings)
    if root is None:
        return ""
    folder = root / PEERS_DIRNAME / machine
    key = str(folder)
    kept = _PEER_FILES_SAID.get(key)
    if kept is not None and _time.monotonic() - kept[0] < 60.0:
        return kept[1]

    def count(path: str) -> str:
        from .records import JOURNAL_FILENAME

        base = Path(path)
        said = []
        if (base / JOURNAL_FILENAME).is_file():
            said.append("the journal")
        for parts, pattern, what in PEER_DAY_FILES:
            days = len(list(base.joinpath(*parts).glob(pattern))) if base.joinpath(*parts).is_dir() else 0
            if days:
                said.append(f"{days} day{'s' if days != 1 else ''} {what}")
        return ("its files on the NAS: " + ", ".join(said)) if said else ""

    try:
        words = nas.look(folder, count, seconds=10)
    except OSError:
        words = ""
    _PEER_FILES_SAID[key] = (_time.monotonic(), words)
    return words


def _changes_waiting(settings: Settings, machine: str, now: _dt.datetime) -> str:
    """" · 2 changes waiting": what that PC wrote down that this one has not merged -
    counted by the Drops band's own rule (block 23, section 5): his own edits only,
    waiting two minutes or more, never the routine lines.  A change that waits for a
    newer Compass on this PC is said the way the band says it."""
    from .local_copy import his_edits_waiting
    from .peers import waiting_for_this_pc, waiting_here, waiting_words

    try:
        held = waiting_here(settings).get(machine)
        if held:
            return " · " + waiting_words(held, machine_name().upper())
        lines = waiting_for_this_pc(settings, machine)
    except Exception:                                # noqa: BLE001 - a row is never what fails
        return ""
    old = his_edits_waiting(lines, now)
    if not old:
        return ""
    return f" · {len(old)} change{'s' if len(old) > 1 else ''} waiting"


def _own_window_row(settings: Settings, now: _dt.datetime) -> Row:
    """On a viewer: whether this PC's Compass window is open, and when it read the mirror - and the speeds it works his
    ways out at (block 46, (d))."""
    beat, _ = _read_json(Path(settings.storage.state_directory) / "window" / WINDOW_BEAT)
    name = f"Compass window on {machine_name().upper()}"
    stamp = (beat or {}).get("written_at")
    speeds = speeds_words(settings)
    if beat is None:
        return Row("window", name, Chip("not open", "warn"), "not opened on this PC yet", speeds)
    if _too_quiet(stamp, now):
        return Row("window", name, Chip("not open", "warn"), f"last open {when(stamp)}", speeds)
    # ...that it reads his account itself every ten minutes while it does (block 53, section 4: the published read
    # older than that, or the NAS away) - its own last read, as its heartbeat carries it.
    from .own_reads import cycle_words

    cycle = cycle_words((beat.get("own_reads") or {}) if isinstance(beat.get("own_reads"), dict) else {}, now)
    # Its start and the commit it runs (block 51, section 3).
    return Row("window", name, Chip("alive"), f"read the mirror at {when(beat.get('read_mirror_at') or stamp)}",
               ([cycle] if cycle else []) + speeds + [alive_since(parse_time(str(beat.get("started_at") or "")), beat)])


def _reading_cell(settings: Settings, now: _dt.datetime) -> Cell:
    """"Reading from the NAS: published 10:02 by DEDICATED-PC", red when it does not answer
    or has not published for fifteen minutes."""
    from .viewer import mirror_words, source_machine

    down = mirror_words(settings)
    if down:
        return Cell("reading", "Reading from the NAS", down, "", problem=True, wide=True)
    state = _producers_state(settings)
    stamps = []
    for rel in (("market", "market-health.json"), ("gw2app", "health.json"), ("refresh", "health.json")):
        health, _ = _read_json(state.joinpath(*rel))
        stamp = parse_time(str((health or {}).get("checked_at") or (health or {}).get("written_at") or ""))
        if stamp is not None:
            stamps.append(stamp)
    machine = source_machine(settings)
    if not stamps:
        return Cell("reading", "Reading from the NAS", f"{machine} has not published yet", "", problem=True, wide=True)
    newest = max(stamps)
    if now - newest > PUBLISHED_STALE:
        return Cell("reading", "Reading from the NAS", f"{machine} has not published since {when(newest.isoformat())}",
                    "", problem=True, wide=True)
    return Cell("reading", "Reading from the NAS", f"Reading from the NAS: published {when(newest.isoformat())} by {machine}",
                str(settings.storage.published_directory), wide=True)


def _local_copy_cell(settings: Settings) -> Cell:
    """"Local copy: 1.1 GB · refreshed from the NAS at 10:02", red with the reason when the
    copy cannot be written."""
    from .local_copy import health_words

    value, detail, problem = health_words(settings)
    return Cell("local-copy", "Local copy", value, detail, problem=problem, wide=True)


def peer_beat(settings: Settings, now: _dt.datetime, *, read_mirror_at: str = "",
              force: bool = False) -> None:
    """The viewer's own row, written under the mirror once a minute while it is running.

    It used to be written only when its health page was read, so DEDICATED-PC said
    "CHINO-DESKTOP window: not heard from since 14:10" while the window was open there
    (block 3, 7.7).  Now the copy's refresh writes it every minute.
    """
    beat, _ = _read_json(Path(settings.storage.state_directory) / "window" / WINDOW_BEAT)
    stamp = (beat or {}).get("written_at")
    open_now = beat is not None and not _too_quiet(stamp, now)
    _write_peer_file(settings, now, window_open=open_now,
                     read_mirror_at=read_mirror_at or (beat or {}).get("read_mirror_at") or now.isoformat(),
                     words=f"its window: {'open' if open_now else 'not open'}", force=force)


def write_peer(settings: Settings, built: Mapping[str, Any], now: _dt.datetime) -> None:
    """A viewer's one file under the mirror: peers/<machine>/health.json, once a minute."""
    window = next((r for r in built.get("programs") or [] if r.get("key") == "window"), {})
    beat, _ = _read_json(Path(settings.storage.state_directory) / "window" / WINDOW_BEAT)
    alive = window.get("chip") == "alive"
    _write_peer_file(settings, now, window_open=alive,
                     read_mirror_at=((beat or {}).get("read_mirror_at") if alive else None) or now.isoformat(),
                     words=f"its window: {window.get('saying') or 'not open'}")


def _write_peer_file(settings: Settings, now: _dt.datetime, *, window_open: bool, read_mirror_at: str,
                     words: str, force: bool = False) -> None:
    import time as _time

    from . import nas
    from .publish import PEERS_DIRNAME, published_root
    from .viewer import is_viewer, mirror_answers

    root = published_root(settings)
    if root is None or not is_viewer(settings) or not mirror_answers(settings):
        return
    key = str(root)
    if not force and _time.monotonic() - _PEER_WRITTEN.get(key, 0.0) < 60.0:
        return
    _PEER_WRITTEN[key] = _time.monotonic()
    said = {"machine": machine_name().upper(), "written_at": now.isoformat(),
            "read_mirror_at": read_mirror_at, "window_open": window_open, "window_words": words,
            # The speeds table, for DEDICATED-PC's page under this PC's row (block 46, (d)).
            "speeds": speeds_words(settings)}
    # The window's start and the commit it runs, as its own heartbeat says them, for that row (block 51, section 3).
    beat, _ = _read_json(Path(settings.storage.state_directory) / "window" / WINDOW_BEAT)
    if beat and beat.get(COMMIT_KEY):
        said[COMMIT_KEY] = beat.get(COMMIT_KEY)
        said["started_at"] = beat.get("started_at")
    folder = root / PEERS_DIRNAME / machine_name().upper()

    def put(_: str) -> None:
        from gw2api.storage import write_json_atomically

        # Only into a mirror folder that is there (block 43, section 1(c)): never the mirror made again by a viewer.
        nas.folder_under(root, PEERS_DIRNAME, machine_name().upper())
        write_json_atomically(folder / PEER_FILENAME, said)

    def write() -> None:
        try:
            nas.look(folder, put, seconds=10)
        except OSError:
            pass

    from .viewer import reads_copy

    if reads_copy(settings):
        # Beside the page, never in its way: a page read from the local copy answers
        # at once, and a share that has just stopped answering could hold it ten seconds.
        import threading as _threading

        _threading.Thread(target=write, name="compass-peer-file", daemon=True).start()
    else:
        write()


#: The window's heartbeat, written under its own state every half minute.
WINDOW_BEAT = "heartbeat.json"

#: A program that has written no health file at all, on `status`'s list (block 51, section 3).
NO_HEALTH_FILE = "no health file"
#: This PC's window, on `status`'s list, when its heartbeat is older than the health page's alive window
#: (block 52, section 6): DEDICATED-PC's list said "Compass window  commit not written", read from a heartbeat a
#: window left there on 27 September.
WINDOW_NOT_RUNNING = "not running (its last heartbeat {last})"


def _window_not_running(beat: Mapping[str, Any], path: Path, now: _dt.datetime) -> str:
    """"not running (its last heartbeat 2026-09-27 15:16)", his clock - "" while the window beats, judged as the
    health page's own window row judges it (``_too_quiet``: three minutes)."""
    stamp = beat.get("written_at")
    if not _too_quiet(stamp, now):
        return ""
    last = parse_time(str(stamp)) if stamp else None
    if last is None:
        # A beat that never said when: the file's own time is when it was last written.
        try:
            last = _dt.datetime.fromtimestamp(path.stat().st_mtime, tz=_dt.timezone.utc)
        except OSError:
            last = None
    return WINDOW_NOT_RUNNING.format(last=f"{last.astimezone():%Y-%m-%d %H:%M}" if last else "not dated")


def program_commits(settings: Settings, now: _dt.datetime | None = None) -> list[tuple[str, str]]:
    """Each program and the commit its health file says it runs (block 51, section 3), for `status`: the market
    recorder, the puller and the refresh job (from DEDICATED-PC's published copy on a PC that only views), the Compass
    Recorder, the door and this PC's window - "commit not written" for a file older code wrote, never a blank.  The
    window is judged as the health page judges it (block 52, section 6): a heartbeat older than the alive window says
    "not running (its last heartbeat <date> <time>)", never a commit for a window that is not running."""
    from .mcp.door import door_folder
    from .recorder_program import HEALTH_FILENAME as RECORDER_HEALTH, program_dir

    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    state = Path(settings.storage.state_directory)
    producers = _producers_state(settings)
    files = [("Market recorder", producers / "market" / "market-health.json"),
             ("gw2.app puller", producers / "gw2app" / "health.json"),
             ("Refresh job", producers / "refresh" / "health.json"),
             ("Compass Recorder", program_dir(settings) / RECORDER_HEALTH),
             ("Door", door_folder(state) / "health.json"),
             ("Compass window", state / "window" / WINDOW_BEAT)]
    said = []
    for name, path in files:
        health, _ = _read_json(path) if path.is_file() else (None, "")
        gone = _window_not_running(health, path, now) if health is not None and name == "Compass window" else ""
        said.append((name, gone or (said_by(health) if health is not None else NO_HEALTH_FILE)))
    return said


#: The health page's heading where the Compass Recorder does not serve it - the health
#: window on a PC that only views, a Compass window's own /health: the PC, then the commit
#: of the program serving the page (block 52, section 3).
WINDOW_HEADING = "Compass on {machine} · {commit}"


def window_heading() -> str:
    """"Compass on CHINO-DESKTOP · e83f19e": the commit this process started on, its own -
    never "commit not written"."""
    return WINDOW_HEADING.format(machine=machine_name().upper(), commit=running_commit())


def _build(settings: Settings, now: _dt.datetime) -> dict[str, Any]:
    from .refresh import update_words
    from .viewer import is_viewer, mirror_answers, mirror_words, reads_copy

    viewer = is_viewer(settings)
    copy = reads_copy(settings)
    nas_down = viewer and not mirror_answers(settings)
    if nas_down and not copy:
        # Within five seconds, from the last page this window built: nothing on the
        # share is read while it does not answer.
        held = dict(_LAST.get("viewer_picture") or {})
        down = mirror_words(settings)
        cells = [c for c in held.get("data") or [] if c.get("key") != "reading"]
        cells.insert(0, _reading_cell(settings, now).to_dict())
        programs = [_own_window_row(settings, now).to_dict()] + [
            r for r in held.get("programs") or [] if r.get("key") != "window"]
        return {**held, "machine": machine_name().upper(), "title": window_heading(),
                "viewer": True, "at": now.isoformat(),
                "clock": now.astimezone().strftime("%H:%M"), "header": "1 problem",
                "problems": ["reading"], "band": down, "programs": programs, "data": cells,
                "drops": held.get("drops") or [], "footer": held.get("footer") or FOOTER}
    programs = [_recorder_row(settings, now), _puller_row(settings, now), _refresh_row(settings, now)]
    if viewer:
        machine = None
        for row, file in zip(programs, (("market", "market-health.json"), ("gw2app", "health.json"),
                                        ("refresh", "health.json"))):
            health, _ = _read_json(_producers_state(settings).joinpath(*file))
            stamp = (health or {}).get("checked_at") or (health or {}).get("written_at")
            if machine is None:
                from .viewer import source_machine

                machine = source_machine(settings)
            row.name = f"{row.name} on {machine}"
            if stamp:
                row.notes.insert(0, f"published {when(stamp)}")
        programs.insert(0, _own_window_row(settings, now))
    else:
        programs.append(_door_row(settings, now))
        programs.extend(_peer_rows(settings, now))
    cells = _data_cells(settings, now)
    if viewer:
        cells = [c for c in cells if c.key != "published"]
        for cell in cells:
            if cell.key == "archive":                   # DEDICATED-PC's disk, said as such
                cell.value = cell.value.replace("on this PC", f"on {machine}")
                cell.detail = cell.detail.replace("on this PC", f"on {machine}")
        cells.insert(0, _reading_cell(settings, now))
        if copy:
            cells.insert(1, _local_copy_cell(settings))
    held_drops = (_LAST.get("viewer_picture") or {}).get("drops") if nas_down else None
    if held_drops:
        # A viewer reading its copy while the NAS does not answer: Black Box's rows as
        # this window last read them, never a wait on the share.
        drops = [Row(str(r.get("key")), str(r.get("name")), Chip(str(r.get("chip") or ""), str(r.get("tone") or "ok")),
                     str(r.get("saying") or ""), list(r.get("notes") or []), bool(r.get("problem")))
                 for r in held_drops]
    else:
        drops = drop_cards(settings, now)
    problems = [r.key for r in programs + drops if r.problem] + [c.key for c in cells if c.problem]
    header = "everything running" if not problems else (
        "1 problem" if len(problems) == 1 else f"{len(problems)} problems")
    built = {
        "machine": machine_name().upper(),
        # The heading, in the server's words: the health window's on a PC that only
        # views; the Compass Recorder's page puts its own (block 23, section 3).
        "title": window_heading(),
        "viewer": viewer,
        "at": now.isoformat(),
        "clock": now.astimezone().strftime("%H:%M"),
        "header": header,
        "problems": problems,
        "band": update_words(settings),
        "programs": [r.to_dict() for r in programs],
        "data": [c.to_dict() for c in cells],
        "drops": [r.to_dict() for r in drops],
        "footer": FOOTER,
    }
    if viewer:
        with _LOCK:
            _LAST["viewer_picture"] = built
        write_peer(settings, built, now)
    return built


__all__ = ["picture", "drop_cards", "newest_drop_per_machine", "nas_backups", "task_info", "archive_path",
           "fold_renames", "real_name", "Row", "Cell", "Chip", "FOOTER", "HEARTBEAT_ALLOWANCE",
           "backups_folder", "BACKUP_TASK", "COMBINE_TASK", "RENAMED_MACHINES", "WINDOW_HEADING", "window_heading"]
