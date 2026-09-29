"""The history tools' own log: <root>/logs/<tool>.log, and the same lines on the screen.

The tools write only into the folder they are told, so their log lives there too, not
in Compass's log folder.  Every line printed is also a line of the log, with its time,
so a run left going overnight can be read afterwards.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Callable


def tool_log(root: str | Path, name: str) -> tuple[logging.Logger, Callable[[str], None]]:
    """(the logger, a ``say`` that prints a line and logs it).  Refused outside the tests' folder."""
    from .store import refuse_outside_the_guard

    folder = refuse_outside_the_guard(Path(root) / "logs", "a history tool's log")
    folder.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"compass.history.{name}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    path = folder / f"{name}.log"
    if not any(isinstance(h, logging.FileHandler) and Path(h.baseFilename) == path.resolve()
               for h in logger.handlers):
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
        handler = logging.FileHandler(path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)

    def say(text: str) -> None:
        print(text, flush=True, file=sys.stdout)
        logger.info("%s", text)

    return logger, say


def close(logger: logging.Logger) -> None:
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


__all__ = ["tool_log", "close"]
