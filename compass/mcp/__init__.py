"""Compass answers questions: a read-only tool server for the Claude app, the phone and a voice.

``python -m compass mcp`` starts it over standard input and output, the way the
Claude app starts a local server; ``python -m compass door run`` serves the same
tools over HTTP behind a login, for the Claude app on his phone.  It loads the
same world the window loads, keeps it warm, and answers any question about the
owner's account - the nine fixed questions and the broad look-ups beside them
(phone 1), the game's servers first and Compass second - in words first, rows
second, without writing to his store.

* ``world``    - the resident data, on a copy of his state, kept current;
* ``tools``    - the questions: the nine, and the broad look-ups (``lookups``,
                 ``stories``, ``unlocks``) over ``live``, the game's servers first;
* ``words``    - the rules for words meant to be heard;
* ``protocol`` - the Model Context Protocol, tools only;
* ``stdio``    - the pipe.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import replace
from pathlib import Path

from gw2api.observability import configure_logging, get_logger
from gw2api.settings import Settings

from .protocol import Protocol
from .tools import Questions
from .world import World


def run_stdio(settings: Settings) -> int:
    """Serve over the pipe until the client closes it, then remove the copy."""
    from .stdio import Pipe, protect_stdout

    channel = protect_stdout()
    world = World(settings)
    # The log lives in the copy's folder, which goes when the server goes: one
    # server per open chat, and a shared log file is what once silenced five
    # programs for five hours.  Warnings also go to standard error, which the
    # client keeps as the server's log.
    configure_logging(replace(settings.logging, directory=str(Path(world.folder) / "logs"), console=False),
                      filename="compass-mcp.log")
    log = get_logger("questions")
    alongside = logging.StreamHandler(sys.stderr)
    alongside.setLevel(logging.WARNING)
    logging.getLogger(log.name.split(".")[0]).addHandler(alongside)
    world.log = log
    questions = Questions(world, health_settings=settings)
    protocol = Protocol(questions.tools(), logger=log)
    world.start()
    try:
        Pipe(protocol, sys.stdin.buffer, channel, logger=log).run()
    finally:
        world.close()
    return 0


#: How often the door writes its heartbeat and reads door.json to see whether it
#: has been switched off.
DOOR_BEAT_SECONDS = 10.0
#: How long before the keeper's rule (``cli.DOOR_BEAT_BELIEVED_SECONDS``, 120 s) the door's watchdog writes every
#: thread's stack (block 61, section 1; his 443): the keeper looks every 30 s, so the dump is on disk before it can
#: end the door.
DOOR_HANG_MARGIN_SECONDS = 30.0


def run_door(settings: Settings, *, stop: "threading.Event | None" = None,
             beat_seconds: float = DOOR_BEAT_SECONDS, hang_seconds: float | None = None) -> int:
    """The door: the questions over HTTP on 127.0.0.1, while state/door/door.json says on.

    It stops by itself within ``beat_seconds`` of the door being switched off,
    and the Compass Recorder's keeper stops it as well if it has not.  Binding the port is
    what keeps it to one copy: a second exits at once.
    """
    import threading

    from ..cli import DOOR_BEAT_BELIEVED_SECONDS
    from .door import HangWatch, copy_folder, is_on, judged_folder, open_door, port_of, write_health

    state_dir = settings.storage.state_directory
    if not is_on(state_dir):
        return 0
    configure_logging(replace(settings.logging, console=False), filename="compass-door.log")
    log = get_logger("door")
    port = port_of(state_dir)
    # The drop days the door judges are kept in its own folder between its starts, and warmed once the data is in -
    # after every start (block 43, section 4, his 248; block 44, section 1(a), his 271): the first drops question
    # after a start was 96 to 305 s, then 20.5 s (36.7 s once a price had moved).
    # ...and its copy of his state is kept in its own folder too, out of the temporary folder whose week-old files
    # Windows' Storage Sense deletes (block 44, section 1(b); his 272): every start looks at it against his files.
    world = World(settings, logger=log, kept_days=judged_folder(state_dir), copy_folder=copy_folder(state_dir))
    questions = Questions(world, health_settings=settings)
    protocol = Protocol(questions.tools(), logger=log)
    from .live import key_parts

    try:
        server, door = open_door(protocol, state_dir, port=port, logger=log,
                                 secrets_of=lambda: key_parts(getattr(settings, "api_key", None)))
    except OSError as exc:
        log.info("the door did not open: 127.0.0.1:%s is taken (%s); another copy is running", port, exc)
        world.close()
        return 0
    world.start()
    log.info("door open on 127.0.0.1:%s", door.port)
    serving = threading.Thread(target=server.serve_forever, name="compass-door", daemon=True)
    serving.start()
    stop = stop or threading.Event()
    # The watchdog (block 61, section 1; his 443): armed again at every beat; a beat that has not come for the
    # keeper's rule minus a margin writes every thread's stack to state/door/hang-armed.txt, kept under its time.
    watch = HangWatch(state_dir, hang_seconds if hang_seconds is not None
                      else DOOR_BEAT_BELIEVED_SECONDS - DOOR_HANG_MARGIN_SECONDS)
    try:
        while not stop.is_set():
            if world.loaded:
                # "warming the drops record: 4 of 23 days" while the warming runs (block 43, section 4).
                warming = world.warming_said()
                doing = warming if isinstance(warming, str) and warming else "answering questions"
            else:
                doing = f"loading the data: {world.state.stage}"
            write_health(state_dir, port=door.port, doing=doing, questions=door.log)
            watch.beat()
            for kept in watch.kept:
                log.warning("the door's heartbeat stood still and came back; every thread's stack is in %s", kept)
            watch.kept.clear()
            if watch.left_over is not None:
                log.warning("an earlier door left every thread's stack at its hang; kept in %s", watch.left_over)
                watch.left_over = None
            if not is_on(state_dir):
                log.info("door switched off; closing 127.0.0.1:%s", door.port)
                break
            stop.wait(beat_seconds)
    finally:
        watch.close()
        server.shutdown()
        server.server_close()
        write_health(state_dir, port=door.port, doing="closed", alive=False, questions=door.log)
        world.close()
    return 0


__all__ = ["run_stdio", "run_door", "World", "Questions", "Protocol", "DOOR_BEAT_SECONDS", "DOOR_HANG_MARGIN_SECONDS"]
