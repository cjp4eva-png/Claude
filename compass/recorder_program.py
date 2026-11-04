"""The Compass Recorder: ONE program on DEDICATED-PC that keeps the recording going
(block 23, section 3; list item 123, his decision of 25 September 09:2x: "Compass" is
the window with the tabs on every PC, "Compass Recorder" is this).

It is the health window grown into the launcher.  Double-click it and:

* the three background jobs - the market recorder, the gw2.app puller and the refresh
  job - are started if they are not running, at once and every 30 seconds after;
* one that has died is started again, and one that is alive but has said nothing for
  as long as the refresh job's keeper allows (``cli.REFRESH_FROZEN_MINUTES``) is ended
  and started again;
* a job this program has just started gets GRACE_SECONDS (5 minutes) before it can
  be judged frozen - its first stamp may be slow after a long stop or a logon after a
  long shutdown (block 24, section 3); one it found already running gets none;
* their health is shown, the same rows the health window showed;
* closing the window hides it: the program and the jobs run on, and double-clicking
  Compass Recorder again brings the same window back to the front;
* "Stop recording", behind the page's menu, ends the three and keeps them ended until
  "Start recording" - the only way to stop them, and never the window's close button.

The three jobs stay what they are: their own processes, their own locks, logs and
health files.  This program only asks each one's lock whether it runs, starts one the
way ``python -m compass market start`` does (its windowless launcher, detached), and
ends one with the same ``end_process`` the refresh job's keeper uses.  The puller's
own keeper of the refresh job stays: two keepers meet at the lock, and a second copy
exits at once, as it always has.

Every start, end and reason is one line in the log and one line in this program's own
health file (``state/recorder-program/health.json``).

The door (phone 1, section 5) is its fourth job, kept apart from the three.  It runs only
while its own switch is on - ``python -m compass door on`` / ``off``, state/door/door.json
- AND the recording is not stopped (phone 2, section 2; his decision of 27 September, THE
list item 169: "need to keep it consistent, its not like i would ever stop recording
unless i were to stop playing guild wars 2 all together").  "Stop recording" ends a
running door at once, with the three; while the recording is stopped the keeper starts
none and ends one it finds running at its next look, with no grace, because the stop is
his own act; "Start recording" starts it at once when its switch is on, and none when it
is off.  Neither ever changes the switch.  While the switch is on, the recording runs and
the door is not answering it is started as ``pythonw -m compass door run`` (no launcher
file, no start-up entry of its own: it rides this program's existing logon task); one
that stops beating is ended and started again; one still running a minute after it was
switched off is ended (it closes itself within ten seconds, so that is only ever a
frozen one).  Its one-copy rule is the port it binds; its heartbeat is
state/door/health.json, every ten seconds.  A pid is ended as the door's only while it
is still that door: the one in the heartbeat only if its process began before that
heartbeat was written, the one this program started only if its process began when it
was started - a pid Windows has handed to another program since is never touched.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from gw2api.clock import utc_now
from gw2api.observability import get_logger

#: The program's name, as the window's title bar and taskbar say it.
PROGRAM = "Compass Recorder"
#: The page's heading: the program and the machine it runs on, the name never typed in, and
#: the commit it runs - its own, read at its start (block 52, section 3): the page has a row
#: for every program but itself.
HEADING = "Compass Recorder on {machine} · {commit}"
#: What double-clicking starts, beside the other launchers in the program's folder.
LAUNCHER = "Compass Recorder.pyw"
#: Its window the first time it opens: as wide and as tall as the three sections side
#: by side need with every row, cell and card in view (block 24, section 5).  Measured
#: on his page of 25 September 14:49 at 1,464 px inside the window: 714 px tall
#: running, 733 px stopped; 860 leaves room for a problem line or a second peer row.
#: Where he then moves or sizes it is kept in its own placement file - the old
#: one-column health window's (1280 x 860) is not its size any more.
WINDOW_SIZE = (1480, 860)
PLACEMENT = "recorder-placement.json"
#: The page's footer sentence, his expected behaviour word for word (block 23, 3f).
FOOTER = ("Closing this window hides it; the recording goes on. Double-click Compass Recorder to bring it "
          "back.")
#: How often the keeper asks each job's lock.
KEEPER_SECONDS = 30.0
#: How long a job this program started is never judged frozen, missing stamp or old
#: (block 24, section 3; his "Yes" of 25 September).  Kept in the program, not on disk.
GRACE_SECONDS = 300.0
#: Where this program keeps its own files, in the state folder.
STATE_DIRNAME = "recorder-program"
LOCK_FILENAME = "program.lock"
#: The first copy's pid and port, beside its lock: what a second copy asks.
OPEN_FILENAME = "program.json"
HEALTH_FILENAME = "health.json"
#: The flag "Stop recording" writes, so the keeper starts nothing until "Start recording".
STOPPED_FILENAME = "stopped.json"
#: How many of the latest starts and ends the health file keeps.
EVENTS_KEPT = 50

#: The menu, in the picture's words (block 24, section 5; his approval of 25 September
#: 15:2x): the "···" button at the top right of the header line, named "menu", with a
#: title that says what its one item does, and that one item.
MENU_BUTTON = "···"
MENU_LABEL = "menu"
MENU_TITLE_STOP = "stop the recording"
#: ...and while stopped, the picture's own words (its script, picture.js line 98; block 25,
#: section 5).
MENU_TITLE_START = "start the recording again"
STOP = "Stop recording"
START = "Start recording"
#: The rows while he has stopped the recording: muted, never red - red is for a
#: fault he did not ask for.
STOPPED_CHIP = "stopped"
STOPPED_BY_YOU = "stopped by you at {clock}"
NOTHING_RECORDED = "nothing is recorded until you start it again"
#: ...the header line while stopped, in the muted colour (the stopped words win on
#: the header line), and the "Listening to DRF" card (block 24, section 5).
RECORDING_STOPPED = "recording stopped by you at {clock}"
DRF_STOPPED = "stopped with the recorder at {clock} · nothing is heard until you start it again"
#: ...and the door's row while he has stopped the recording with its switch on: the door is
#: closed with the recording (phone 2, section 2), said in the same muted colour.
DOOR_STOPPED = "stopped with the recording at {clock} · Claude on your phone gets no answers until you start it again"

#: The door, the fourth job (phone 1, section 5): how long after this program starts it
#: before it is judged at all - it copies his state and writes its first heartbeat after
#: that, tens of seconds on his PC - and how long after "door off" a door still running is
#: ended (it closes itself within its ten-second beat).
DOOR_KEY = "door"
DOOR_NAME = "door"
DOOR_GRACE_SECONDS = 180.0
DOOR_OFF_GRACE_SECONDS = 60.0
DOOR_STARTED = "door switched on but not answering; started"
DOOR_FROZEN = "door switched on but its heartbeat stopped at {heard}; ended pid {pid} and started again"
#: ...and, when its watchdog wrote every thread's stack before it was ended (block 61, section 1; his 443), the file.
DOOR_HANG_FILE = " · every thread's stack at the hang: {path}"
DOOR_OFF_ENDED = "door still running {seconds} s after it was switched off; ended pid {pid}"

#: A job or door judged silent is looked at again before it is ended (block 61, sections 2 and 3; his 443 and 444):
#: on Windows a read that falls in the moment its writer replaces the file is refused - measured on DEDICATED-PC,
#: 3,747 of 78,447 reads while the file was replaced 28 times - and one such read was believed.
SECOND_LOOKS = 4
SECOND_LOOK_SECONDS = 0.25

#: What the log and the health file say, one line each.
NOT_RUNNING = "{name} not running; started"
FROZEN_ENDED = "{name} frozen, nothing heard since {heard}; ended pid {pid} and started again"
ENDED_BY_YOU = "{name} ended: you stopped recording"
STARTED_BY_YOU = "{name} started: you started recording"
COULD_NOT_START = "{name} not running; could not start it: {why}"
COULD_NOT_END = "{name} could not be ended (pid {pid})"


@dataclass(frozen=True)
class Job:
    """One of the three background jobs, as this program sees it: its lock and pid
    file, its health file and the stamp in it that says it is alive, and the
    launcher that starts it."""

    key: str
    name: str
    launcher: str                 # cli.LAUNCHERS key: market, gw2app, refresh
    folder: str                   # under the state folder
    lock: str
    health: str
    stamp: str                    # the health file's "I am alive" time

    def lock_path(self, state: Path) -> Path:
        return state / self.folder / self.lock

    def pid_path(self, state: Path) -> Path:
        return self.lock_path(state).with_suffix(".pid")

    def health_path(self, state: Path) -> Path:
        return state / self.folder / self.health


#: In the order "Stop recording" ends them: the refresh job, the puller, the recorder.
JOBS: tuple[Job, ...] = (
    Job("refresh", "refresh job", "refresh", "refresh", "refresh.lock", "health.json", "written_at"),
    Job("puller", "puller", "gw2app", "gw2app", "puller.lock", "health.json", "written_at"),
    Job("recorder", "recorder", "market", "market", "recorder.lock", "market-health.json", "checked_at"),
)
#: ...and the order they are started in.
START_ORDER: tuple[Job, ...] = tuple(reversed(JOBS))


class AlreadyOpen(Exception):
    """A Compass Recorder already runs on this PC."""


def state_dir(settings: Any) -> Path:
    return Path(settings.storage.state_directory)


def program_dir(settings: Any) -> Path:
    return state_dir(settings) / STATE_DIRNAME


def stopped(settings: Any) -> dict[str, Any] | None:
    """When he stopped the recording, or None while it runs."""
    try:
        said = json.loads((program_dir(settings) / STOPPED_FILENAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return said if isinstance(said, dict) else {}


def _parse(stamp: Any) -> _dt.datetime | None:
    try:
        at = _dt.datetime.fromisoformat(str(stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=_dt.timezone.utc)


def _clock(stamp: Any) -> str:
    try:
        at = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return "?"
    return at.astimezone().strftime("%H:%M")


def stopped_clock(settings: Any) -> str:
    """"15:42", when he stopped the recording, or "" while it runs."""
    said = stopped(settings)
    return "" if said is None else _clock(said.get("at"))


def stopped_words(settings: Any) -> str:
    """"stopped by you at 15:42", or "" while the recording runs."""
    clock = stopped_clock(settings)
    return STOPPED_BY_YOU.format(clock=clock) if clock else ""


def menu(settings: Any) -> dict[str, Any]:
    """The page's menu: the button and its one item - "Stop recording" while it runs,
    "Start recording" while he has stopped it (block 24, section 5)."""
    recording = stopped(settings) is None
    item = {"key": "stop", "label": STOP} if recording else {"key": "start", "label": START}
    return {"button": MENU_BUTTON, "label": MENU_LABEL, "title": MENU_TITLE_STOP if recording else MENU_TITLE_START,
            "items": [{**item, "enabled": True}]}


def is_running(job: Job, state: Path) -> bool:
    """Whether the job holds its lock right now - the exact question, asked of the
    operating system, as the puller's keeper asks it of the refresh job."""
    from .market import InstanceLock, RecorderAlreadyRunning

    try:
        lock = InstanceLock(job.lock_path(state)).acquire(note="checking")
    except RecorderAlreadyRunning:
        return True
    except OSError:
        return False
    lock.release()
    return False


def _health_stamp(job: Job, state: Path) -> _dt.datetime | None:
    """The job's "I am alive" time, or None when its health file has none.  Read the way a reader that never holds up
    the writer reads (``shared``), and read again SECOND_LOOKS times SECOND_LOOK_SECONDS apart when the read is
    refused (block 61, section 3; his 444): a read in the instant the job replaces the file is refused on Windows."""
    import time

    from . import shared

    said: Any = None
    for attempt in range(SECOND_LOOKS + 1):
        try:
            said = json.loads(shared.read_text(job.health_path(state)))
            break
        except FileNotFoundError:
            # Gone in the instant of a rename, or not there at all: one more look, a moment later.
            if attempt:
                return None
            time.sleep(0.1)
        except (OSError, ValueError):
            if attempt == SECOND_LOOKS:
                return None
            time.sleep(SECOND_LOOK_SECONDS)
    raw = str((said or {}).get(job.stamp) or "") if isinstance(said, dict) else ""
    try:
        at = _dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=_dt.timezone.utc)


def job_pid(job: Job, state: Path) -> int | None:
    """The job's own pid, from its lock's sidecar - never one a check wrote there."""
    from .processes import pid_in

    path = job.pid_path(state)
    try:
        if "checking" in path.read_text(encoding="utf-8"):
            return None
    except OSError:
        return None
    pid = pid_in(path)
    return None if pid in (None, os.getpid()) else pid


class RecorderProgram:
    """The keeper, the stop and start, and the one-copy rule of the Compass Recorder.

    ``start`` and ``end`` are how a job is started and ended; a test hands in its own.
    """

    def __init__(self, settings: Any, *, config: str | None = None, log: Any = None,
                 start: Callable[[Job], int | None] | None = None,
                 end: Callable[[int], bool] | None = None,
                 alive: Callable[[int], bool] | None = None,
                 now: Callable[[], _dt.datetime] | None = None,
                 start_door: Callable[[], int | None] | None = None) -> None:
        self.settings = settings
        self.config = config
        self.log = log or get_logger("recorder-program")
        self.state = state_dir(settings)
        self.folder = program_dir(settings)
        self._start = start or self._start_detached
        self._start_door = start_door or self._start_door_detached
        self._end = end
        self._alive = alive
        self.now = now or utc_now
        self.lock_: Any = None
        self.port: int | None = None
        self.started_at = self.now()
        #: When THIS program started each job - the keeper's starts and "Start
        #: recording"'s - for the grace (block 24, section 3).
        self.started_jobs: dict[str, _dt.datetime] = {}
        #: The last "I am alive" time this keeper read from each job's health file: what a refused read is judged by
        #: (block 61, section 3).
        self.heard: dict[str, _dt.datetime] = {}
        self.events: list[dict[str, Any]] = []
        self._stop = threading.Event()
        self._busy = threading.Lock()
        #: The window's own "show yourself" and "are you shown", set once it exists.
        self.show_window: Callable[[], Any] | None = None
        self.window_visible: Callable[[], bool] | None = None

    # -- one copy -----------------------------------------------------------------

    def claim(self) -> None:
        """Hold the program's lock, or raise AlreadyOpen when a first copy holds it."""
        from .market import InstanceLock, RecorderAlreadyRunning

        try:
            self.lock_ = InstanceLock(self.folder / LOCK_FILENAME).acquire(note="run")
        except RecorderAlreadyRunning as exc:
            raise AlreadyOpen(str(exc)) from None

    def opened_on(self, port: int) -> None:
        """The window's port is known: written beside the pid, and the keeper starts."""
        self.port = int(port)
        self._write_open()
        self.write_health()
        threading.Thread(target=self.keep, name="compass-recorder-keeper", daemon=True).start()

    def _write_open(self) -> None:
        from .processes import machine_name

        said = {"pid": os.getpid(), "port": self.port, "started_at": self.started_at.isoformat(),
                "machine": machine_name().upper()}
        path = self.folder / OPEN_FILENAME
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(said), encoding="utf-8")

    def ask_the_first_to_show(self, *, timeout: float = 3.0) -> bool:
        """A second copy: let the first come to the front, ask it to show itself on its
        own port, and say whether it answered.  The second copy exits after this."""
        try:
            said = json.loads((self.folder / OPEN_FILENAME).read_text(encoding="utf-8"))
            pid, port = int(said["pid"]), int(said["port"])
        except (OSError, ValueError, KeyError, TypeError):
            return False
        allow_to_the_front(pid)
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/show", timeout=timeout) as answer:
                return answer.status == 200
        except OSError:
            return False

    def show(self) -> bool:
        """Asked by a second copy: the window shown and brought to the front."""
        if self.show_window is None:
            return False
        self.show_window()
        return True

    # -- the keeper ------------------------------------------------------------------

    def keep(self) -> None:
        """At start and every KEEPER_SECONDS until the program ends."""
        while not self._stop.is_set():
            try:
                self.look()
            except Exception as exc:  # noqa: BLE001 - the keeper keeps going; the next look tries again
                self.log.warning("the keeper could not look at the jobs: %s", exc, exc_info=True)
            if self._stop.wait(KEEPER_SECONDS):
                return

    def look(self) -> list[str]:
        """One look at the three: start one not running, replace one frozen.  Nothing
        while he has stopped the recording.  A job this program started less than
        GRACE_SECONDS ago is never judged frozen, and one it started that has written no
        stamp since counts from its start; one it found running is judged by its stamp
        alone, as before.  Returns what it did, in its own words."""
        from .cli import REFRESH_FROZEN_MINUTES

        did: list[str] = []
        with self._busy:
            try:
                self.keep_door(did)
            except Exception as exc:  # noqa: BLE001 - the door never stops the three being kept
                self.log.warning("the keeper could not look at the door: %s", exc, exc_info=True)
            if stopped(self.settings) is not None:
                self.write_health()
                return did
            for job in START_ORDER:
                if not is_running(job, self.state):
                    did.append(self._start_one(job, NOT_RUNNING.format(name=job.name)))
                    continue
                began = self.started_jobs.get(job.key)
                if began is not None and (self.now() - began).total_seconds() < GRACE_SECONDS:
                    continue
                heard = _health_stamp(job, self.state)
                # A stamp that could not be read is the last one this keeper read, never its own start time (block
                # 61, section 3; his 444): the start time stood in for one refused read and judged the refresh job
                # "nothing heard since 22:05" - 23 October's 22:05, the moment this program started it - on 1
                # November at 02:50, and "since 02:50" on 2 November at 12:13, while it beat every minute.
                if heard is None:
                    heard = self.heard.get(job.key)
                else:
                    self.heard[job.key] = heard
                if began is not None and (heard is None or heard < began):
                    heard = began
                if heard is None or (self.now() - heard).total_seconds() < REFRESH_FROZEN_MINUTES * 60:
                    continue
                pid = job_pid(job, self.state)
                if pid is None or not self._is_alive(pid):
                    continue
                if not self._end_one(job, pid):
                    continue
                did.append(self._start_one(job, FROZEN_ENDED.format(name=job.name, heard=_clock(heard.isoformat()),
                                                                    pid=pid)))
            self.write_health()
        return did

    def keep_door(self, did: list[str]) -> None:
        """The fourth job: the door started while door.json says on, the recording runs and it
        does not answer, ended and started again when its heartbeat stops, ended when it
        outlives "door off" - and, while he has stopped the recording, never started and
        ended at once wherever it is found running (phone 2, section 2)."""
        from .cli import door_running
        from .mcp.door import is_on, keep_the_hang, read_door, read_health as read_door_health

        now = self.now()
        running = door_running(self.settings, now)
        health = read_door_health(self.state)
        if stopped(self.settings) is not None:
            # Closed with the recording: no grace, because the stop is his own act.
            self._end_the_door(health, ENDED_BY_YOU.format(name=DOOR_NAME), did)
            return
        pid = self._beating_pid(health)
        if not is_on(self.state):
            if running is None:
                return
            switched = _parse(read_door(self.state).get("switched_at"))
            if switched is not None and (now - switched).total_seconds() > DOOR_OFF_GRACE_SECONDS and pid:
                if self._end_pid(pid):
                    words = DOOR_OFF_ENDED.format(seconds=round((now - switched).total_seconds()), pid=pid)
                    self._said_of(DOOR_KEY, "ended", words, pid=pid)
                    did.append(words)
            return
        if running is not None:
            return
        began = self.started_jobs.get(DOOR_KEY)
        loading = bool(self._our_door())
        if loading and began is not None and (now - began).total_seconds() < DOOR_GRACE_SECONDS:
            # Started by this program and still loading: its first heartbeat comes after
            # the copy of his state.  One that has died is started again at once.
            return
        if self._door_answers_at_a_second_look():
            return
        health = read_door_health(self.state) or health
        pid = pid or self._beating_pid(health)
        words = DOOR_STARTED
        for frozen in dict.fromkeys(p for p in (pid, self._our_door()) if p):
            heard = _clock(str(health.get("written_at") or "")) if health.get("written_at") else "no heartbeat"
            if not self._end_pid(frozen):
                return
            words = DOOR_FROZEN.format(heard=heard, pid=frozen)
        # The stack dump its watchdog wrote before it was ended, kept under its time and named (block 61, section 1).
        hang = keep_the_hang(self.state, patience=3.0)
        if hang is not None:
            words += DOOR_HANG_FILE.format(path=hang)
        self._start_the_door(words, did)

    def _door_answers_at_a_second_look(self) -> bool:
        """Before a door is ended, it is looked at again (block 61, section 2; his 443): a read of its heartbeat that
        falls in the moment the door replaces the file is refused, and one such read ended a beating door on 4, 9, 10
        and 30 October - "its heartbeat stopped at 23:20", said at 23:20:15.  True when it answers at one of
        SECOND_LOOKS looks, SECOND_LOOK_SECONDS apart."""
        import time

        from .cli import door_running

        for _ in range(SECOND_LOOKS):
            time.sleep(SECOND_LOOK_SECONDS)
            if door_running(self.settings, self.now()) is not None:
                return True
        return False

    def _start_the_door(self, words: str, did: list[str]) -> None:
        """Start the door, said in ``words``; the pid and the moment its process began kept,
        for its grace and to know it again."""
        now = self.now()
        try:
            started = self._start_door()
        except Exception as exc:  # noqa: BLE001 - said, and tried again at the next look
            started, why = None, f"{exc.__class__.__name__}: {exc}"
        else:
            why = "" if started else "it did not start"
        if not started:
            said = COULD_NOT_START.format(name=DOOR_NAME, why=why)
            self._said_of(DOOR_KEY, "could not start", said, warn=True)
            did.append(said)
            return
        self.door_pid = int(started)
        self.door_began = self._began(self.door_pid)
        self.started_jobs[DOOR_KEY] = now
        self._said_of(DOOR_KEY, "started", words, pid=started)
        did.append(words)

    def _end_the_door(self, health: dict[str, Any], words: str, did: list[str]) -> None:
        """End every process that is still the door - the one in its heartbeat and the one
        this program last started - each said in ``words``."""
        for pid in dict.fromkeys(p for p in (self._beating_pid(health), self._our_door()) if p):
            if self._end_pid(pid):
                self._said_of(DOOR_KEY, "ended", words, pid=pid)
                did.append(words)

    def _beating_pid(self, health: dict[str, Any]) -> int:
        """The pid in the door's heartbeat while that process is still the door, or 0.

        The heartbeat keeps saying "alive" after its process was ended or the PC was shut
        down, and Windows hands a pid on: after a restart the old one may be any program's.
        A door writes its heartbeat after it starts, so a process that began after the
        heartbeat was written is not the door and is never ended as one."""
        pid = int(health.get("pid") or 0) if health.get("alive") else 0
        if not pid or not self._is_alive(pid):
            return 0
        began, beat = self._began(pid), _parse(health.get("written_at"))
        return 0 if began is not None and beat is not None and began > beat else pid

    def _our_door(self) -> int:
        """The door this program last started while that process is still it - alive, and
        begun when it was started - or 0."""
        pid = self.door_pid
        if not pid or not self._is_alive(pid):
            return 0
        if self._alive is not None:
            return pid                                   # a test's stand-in processes
        began = self._began(pid)
        if began is None or self.door_began is None or abs((began - self.door_began).total_seconds()) > 1.0:
            return 0
        return pid

    def _began(self, pid: int) -> _dt.datetime | None:
        """When the process holding ``pid`` began, as Windows says; None for a test's stand-in
        processes or when it cannot tell."""
        if self._alive is not None:
            return None
        from .processes import look_at

        return getattr(look_at(pid), "started_at", None)

    #: The pid of the door this program last started, for its grace, and when its process
    #: began, to know it again.
    door_pid: int | None = None
    door_began: _dt.datetime | None = None

    def _start_door_detached(self) -> int | None:
        from .cli import start_windowless

        pid, _, problem = start_windowless(["-m", "compass", "door", "run", "--quiet"],
                                           cwd=Path(__file__).resolve().parent.parent, config=self.config)
        if pid is None:
            raise RuntimeError(problem)
        return pid

    def _end_pid(self, pid: int) -> bool:
        from .cli import end_process

        ended = (self._end or end_process)(int(pid))
        if not ended:
            self._said_of(DOOR_KEY, "could not end", COULD_NOT_END.format(name=DOOR_NAME, pid=pid), warn=True)
        return bool(ended)

    def _said_of(self, key: str, did: str, words: str, *, pid: int | None = None, warn: bool = False) -> None:
        (self.log.warning if warn else self.log.info)("%s%s", words, f" (pid {pid})" if pid else "")
        self.events.append({"at": self.now().isoformat(), "job": key, "did": did, "words": words,
                            **({"pid": pid} if pid else {})})
        del self.events[:-EVENTS_KEPT]

    def _is_alive(self, pid: int) -> bool:
        if self._alive is not None:
            return bool(self._alive(pid))
        from .processes import look_at

        return look_at(pid) is not None

    def _end_one(self, job: Job, pid: int) -> bool:
        import time

        from .cli import end_process

        ended = (self._end or end_process)(int(pid))
        if not ended:
            self._said(job, "could not end", COULD_NOT_END.format(name=job.name, pid=pid), warn=True)
            return False
        for _ in range(50):                               # the lock goes with the process
            if not is_running(job, self.state):
                break
            time.sleep(0.2)
        return True

    def _start_one(self, job: Job, words: str) -> str:
        try:
            pid = self._start(job)
        except Exception as exc:  # noqa: BLE001 - said, and tried again at the next look
            pid, why = None, f"{exc.__class__.__name__}: {exc}"
        else:
            why = "" if pid else "the launcher did not start"
        if not pid:
            said = COULD_NOT_START.format(name=job.name, why=why)
            self._said(job, "could not start", said, warn=True)
            return said
        self.started_jobs[job.key] = self.now()
        self._said(job, "started", words, pid=pid)
        return words

    def _start_detached(self, job: Job) -> int | None:
        from .cli import start_job

        pid, _, problem = start_job(job.launcher, config=self.config)
        if pid is None:
            raise RuntimeError(problem)
        return pid

    def _said(self, job: Job, did: str, words: str, *, pid: int | None = None, warn: bool = False) -> None:
        (self.log.warning if warn else self.log.info)("%s%s", words, f" (pid {pid})" if pid else "")
        self.events.append({"at": self.now().isoformat(), "job": job.key, "did": did, "words": words,
                            **({"pid": pid} if pid else {})})
        del self.events[:-EVENTS_KEPT]

    # -- stop and start -----------------------------------------------------------------

    def stop_recording(self) -> dict[str, Any]:
        """"Stop recording": the flag first, so the keeper starts nothing, then a running
        door ended at once - it is closed with the recording (phone 2, section 2), its
        switch left as it is - then the three ended - the refresh job, the puller, the
        recorder - and ended again for up to ten seconds if one comes back (the puller's
        keeper may start the refresh job in the instant before the puller itself goes)."""
        import time

        from .mcp.door import read_health as read_door_health

        with self._busy:
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / STOPPED_FILENAME).write_text(
                json.dumps({"at": self.now().isoformat(), "by": "you"}), encoding="utf-8")
            try:
                self._end_the_door(read_door_health(self.state), ENDED_BY_YOU.format(name=DOOR_NAME), [])
            except Exception as exc:  # noqa: BLE001 - the three are ended whatever the door does
                self.log.warning("the door could not be ended with the recording: %s", exc, exc_info=True)
            ends = time.monotonic() + 10.0
            while True:
                left = [job for job in JOBS if is_running(job, self.state)]
                for job in left:
                    pid = job_pid(job, self.state)
                    if pid is not None and self._end_one(job, pid):
                        self._said(job, "ended", ENDED_BY_YOU.format(name=job.name), pid=pid)
                if not left or time.monotonic() > ends:
                    break
                time.sleep(0.2)
            self.write_health()
        return self.status()

    def start_recording(self) -> dict[str, Any]:
        """"Start recording": the flag gone, the three started at once, and the door started
        at once when its switch is on - none when it is off (phone 2, section 2)."""
        from .cli import door_running
        from .mcp.door import is_on

        with self._busy:
            try:
                (self.folder / STOPPED_FILENAME).unlink()
            except FileNotFoundError:
                pass
            for job in START_ORDER:
                if not is_running(job, self.state):
                    self._start_one(job, STARTED_BY_YOU.format(name=job.name))
            try:
                if is_on(self.state) and door_running(self.settings, self.now()) is None and not self._our_door():
                    self._start_the_door(STARTED_BY_YOU.format(name=DOOR_NAME), [])
            except Exception as exc:  # noqa: BLE001 - the keeper's next look tries again
                self.log.warning("the door could not be started with the recording: %s", exc, exc_info=True)
            self.write_health()
        return self.status()

    def status(self) -> dict[str, Any]:
        return {"ok": True, "recording": stopped(self.settings) is None, "menu": menu(self.settings),
                "stopped": stopped_words(self.settings)}

    # -- its own health file -------------------------------------------------------------

    def write_health(self) -> None:
        from .processes import machine_name
        from .version import running_commit

        said = {"written_at": self.now().isoformat(), "machine": machine_name().upper(), "pid": os.getpid(),
                "port": self.port, "started_at": self.started_at.isoformat(),
                # The commit it runs, read once at its start (block 51, section 3).
                "commit": running_commit(),
                "recording": stopped(self.settings) is None, "stopped": stopped(self.settings),
                "events": list(self.events)}
        path = self.folder / HEALTH_FILENAME
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(path.name + ".part")
            part.write_text(json.dumps(said, indent=1), encoding="utf-8")
            part.replace(path)
        except OSError as exc:
            self.log.warning("the Compass Recorder's health file could not be written: %s", exc)

    def close(self) -> None:
        self._stop.set()


def allow_to_the_front(pid: int) -> None:
    """Let the first copy bring its window to the front: Windows lets only the program
    he just double-clicked do that, and hands the right on when asked."""
    try:
        import ctypes

        ctypes.windll.user32.AllowSetForegroundWindow(int(pid))
    except (AttributeError, OSError):
        pass


__all__ = ["PROGRAM", "HEADING", "LAUNCHER", "WINDOW_SIZE", "PLACEMENT", "FOOTER", "KEEPER_SECONDS", "GRACE_SECONDS", "JOBS", "Job", "RecorderProgram",
           "DOOR_KEY", "DOOR_GRACE_SECONDS", "DOOR_OFF_GRACE_SECONDS", "DOOR_STARTED", "DOOR_FROZEN", "DOOR_HANG_FILE", "DOOR_OFF_ENDED",
           "AlreadyOpen", "stopped", "stopped_words", "stopped_clock", "menu", "is_running", "job_pid", "STOP", "START",
           "STOPPED_CHIP", "RECORDING_STOPPED", "DRF_STOPPED", "DOOR_STOPPED", "MENU_LABEL", "MENU_TITLE_STOP", "MENU_TITLE_START",
           "STOPPED_BY_YOU", "NOTHING_RECORDED", "NOT_RUNNING", "MENU_BUTTON"]
