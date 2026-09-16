"""Compass answers questions: a read-only tool server for the Claude app, the phone and a voice.

``python -m compass mcp`` starts it over standard input and output, the way the
Claude app starts a local server.  It loads the same world the window loads,
keeps it warm, and answers nine questions about the owner's account from it -
in words first, rows second - without writing to his store.

* ``world``    - the resident data, on a copy of his state, kept current;
* ``tools``    - the nine questions;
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


__all__ = ["run_stdio", "World", "Questions", "Protocol"]
