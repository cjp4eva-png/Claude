"""Logging that stays useful at three in the morning.

Three rules from the spec drive this module:

* every request is logged - endpoint, status, duration, ids requested vs
  returned - because "how many came back?" is the question that matters most;
* gaps and retries are logged at a level that stays **on** in normal operation,
  since they are the records that make a failure diagnosable a week later;
* response bodies are not logged by default (they are large and contain account
  data), and the API key is never logged at all.

Everything goes to a rotating file as well as the console, so an overnight
failure is still there in the morning.
"""

from __future__ import annotations

import logging
import logging.handlers
import time
import os
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence

from .settings import LoggingSettings, redact

LOGGER_NAME = "gw2api"

#: Library convention: emit nothing until an application configures logging.
logging.getLogger(LOGGER_NAME).addHandler(logging.NullHandler())


class SecretFilter(logging.Filter):
    """Last line of defence: rewrite any secret that reaches a log record.

    Nothing in this package logs the key deliberately.  This exists because
    "deliberately" is not a guarantee - a third-party library, a traceback, or a
    future edit could carry one through.
    """

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets = [s for s in secrets if s and len(s) >= 8]

    def add(self, secret: str | None) -> None:
        if secret and len(secret) >= 8 and secret not in self._secrets:
            self._secrets.append(secret)

    def _scrub(self, value: Any) -> Any:
        if isinstance(value, str):
            for secret in self._secrets:
                if secret in value:
                    value = value.replace(secret, redact(secret))
            return value
        return value

    def filter(self, record: logging.LogRecord) -> bool:
        if self._secrets:
            record.msg = self._scrub(record.msg)
            if record.args:
                if isinstance(record.args, dict):
                    record.args = {k: self._scrub(v) for k, v in record.args.items()}
                else:
                    record.args = tuple(self._scrub(a) for a in record.args)
        return True


#: How long to wait before trying a rollover again after one was refused.
ROLLOVER_RETRY_SECONDS = 60.0

#: Log lines this process could not write, since when, and why.  Every health
#: file carries it: a log that has stopped growing is otherwise invisible.
LOST_LINES: dict[str, Any] = {"count": 0, "since": None, "reason": "", "healed_at": None}


def lost_log_lines() -> dict[str, Any] | None:
    """The count for a health file, or None when no line has been lost."""
    if not LOST_LINES["count"]:
        return None
    healed = LOST_LINES["healed_at"]
    return {"count": LOST_LINES["count"], "reason": LOST_LINES["reason"],
            "since": _iso(LOST_LINES["since"]), "healed_at": _iso(healed) if healed else None}


def _iso(stamp: float | None) -> str | None:
    import datetime as _dt

    return _dt.datetime.fromtimestamp(stamp, tz=_dt.timezone.utc).isoformat() if stamp else None


class SharedRotatingFileHandler(logging.handlers.RotatingFileHandler):
    """A rollover that would rather keep writing than go silent.

    Windows will not rename a file another process holds open.  The logging
    module's own handler closes the stream, tries the rename, and lets the error
    out; nothing catches it, the message goes to a stderr that a windowless
    process does not have, and because the stream is already closed every record
    after that is lost.  Silently, and for as long as nobody looks.

    So: if the rename is refused, re-open the same file and carry on, and do not
    try again for a minute.  The file grows past its cap until whoever holds it
    lets go, which is a nuisance.  Going quiet is how five hours of a market
    recorder's heartbeat went missing without anyone noticing.
    """

    def __init__(self, *args: Any, **kw: Any) -> None:
        super().__init__(*args, **kw)
        self._retry_rollover_at = 0.0
        #: Set when a rollover was refused, so the status command can say so.
        self.rollover_refused = ""
        self._failed_this_line = False

    def emit(self, record: logging.LogRecord) -> None:
        """Write the line; a line that cannot be written is counted, never shouted.

        The logging module's own answer to a failed write is a traceback on
        stderr - "--- Logging error ---" - which a windowless program does not
        have.  On 16 September a full logs folder lost 150 seconds of the
        recorder's lines that way, every one of them, with nothing anywhere to
        say so.  Now each lost line is counted, the count goes into the program's
        health file, and the first line that lands again takes the fault away.
        """
        self._failed_this_line = False
        super().emit(record)
        if not self._failed_this_line and LOST_LINES["count"] and LOST_LINES["healed_at"] is None:
            LOST_LINES["healed_at"] = time.time()
            try:
                from .storage import TROUBLES

                TROUBLES.written(Path(self.baseFilename).parent)
            except Exception:                    # noqa: BLE001 - never the reason a line is lost
                pass

    def handleError(self, record: logging.LogRecord) -> None:     # noqa: N802 - stdlib name
        self._failed_this_line = True
        exc = sys.exc_info()[1]
        LOST_LINES["count"] += 1
        LOST_LINES["healed_at"] = None
        if LOST_LINES["since"] is None:
            LOST_LINES["since"] = time.time()
        LOST_LINES["reason"] = f"{exc.__class__.__name__}: {exc}" if exc else "unknown"
        try:
            from .storage import TROUBLES

            if exc is not None:
                TROUBLES.failed(self.baseFilename, exc)
        except Exception:                        # noqa: BLE001 - a lost line stays lost, quietly
            pass

    def shouldRollover(self, record: logging.LogRecord) -> int:      # noqa: N802 - stdlib name
        if not super().shouldRollover(record):
            return 0
        if self._retry_rollover_at and time.monotonic() < self._retry_rollover_at:
            return 0
        return 1

    def doRollover(self) -> None:                                    # noqa: N802 - stdlib name
        try:
            super().doRollover()
            self._retry_rollover_at = 0.0
            self.rollover_refused = ""
        except OSError as exc:
            # Another process is holding the file.  Keep writing to it.
            self._retry_rollover_at = time.monotonic() + ROLLOVER_RETRY_SECONDS
            self.rollover_refused = str(exc)
            if self.stream is None:
                self.stream = self._open()


class _PlainFormatter(logging.Formatter):
    """Timestamped, aligned, no jargon in the prefix."""

    def __init__(self) -> None:
        super().__init__(
            fmt="%(asctime)s  %(levelname)-7s %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )


def configure_logging(
    settings: LoggingSettings,
    *,
    secrets: Sequence[str] = (),
    filename: str = "gw2api.log",
) -> logging.Logger:
    """Set up file + console logging.  Returns the package logger."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(getattr(logging, settings.level.upper(), logging.INFO))
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        if not isinstance(handler, logging.NullHandler):
            handler.close()

    secret_filter = SecretFilter(secrets)
    formatter = _PlainFormatter()

    directory = Path(settings.directory)
    directory.mkdir(parents=True, exist_ok=True)
    file_handler = SharedRotatingFileHandler(
        directory / filename,
        maxBytes=int(settings.max_file_size_mb * 1024 * 1024),
        backupCount=settings.keep_files,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(secret_filter)
    logger.addHandler(file_handler)

    if settings.console:
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        console.addFilter(secret_filter)
        logger.addHandler(console)

    logger.debug("logging to %s (level %s)", directory / filename, settings.level)
    return logger


def get_logger(name: str | None = None) -> logging.Logger:
    return logging.getLogger(LOGGER_NAME if not name else f"{LOGGER_NAME}.{name}")


def fields(**values: Any) -> str:
    """Render ``key=value`` pairs, skipping empties, in a fixed order.

    Log lines are read by a person before they are read by a parser, so this
    stays deliberately plain: no JSON, no brackets, no colour.
    """
    parts = []
    for key, value in values.items():
        if value is None or (isinstance(value, str) and not value):
            continue
        if isinstance(value, float):
            value = f"{value:.3f}"
        parts.append(f"{key}={value}")
    return " ".join(parts)


def request_line(
    *,
    endpoint: str,
    status: Any,
    duration: float | None = None,
    attempt: int = 1,
    ids_requested: int | None = None,
    ids_returned: int | None = None,
    request_id: str = "",
    from_cache: bool = False,
    note: str = "",
) -> str:
    """The one-line record of a single request.

    ``seconds`` is emitted whenever a duration was measured, including a
    measured zero - "we timed this and it was instant" is information, and its
    absence would otherwise look like an untimed request.
    """
    ids = None
    if ids_requested is not None:
        ids = f"{ids_returned if ids_returned is not None else 0}/{ids_requested}"
    return fields(
        endpoint=endpoint,
        status="cache" if from_cache else status,
        ids=ids,
        seconds=round(duration, 3) if duration is not None else None,
        attempt=attempt if attempt > 1 else None,
        request=request_id[:8] if request_id else None,
        note=note or None,
    )


__all__ = [
    "configure_logging", "get_logger", "SecretFilter", "fields",
    "request_line", "LOGGER_NAME", "lost_log_lines", "LOST_LINES",
]

def working_set_mb() -> float | None:
    """This process's working set in MB, or None where it cannot be read.

    On the heartbeat lines so growth is visible in the log itself, without
    anyone having to be at the machine with Task Manager open.  No third-party
    package: Windows through ctypes, Linux through /proc.
    """
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class _Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

            counters = _Counters()
            counters.cb = ctypes.sizeof(_Counters)
            # The handle must be typed: the current-process pseudo-handle is -1, and an
            # untyped ctypes call truncates it to 32 bits and the read comes back empty.
            kernel32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Counters), wintypes.DWORD]
            if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
                return None
            return counters.WorkingSetSize / (1024 * 1024)
        with open("/proc/self/statm", encoding="utf-8") as handle:
            pages = int(handle.read().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
    except Exception:                    # noqa: BLE001 - a health line must never be the thing that fails
        return None
