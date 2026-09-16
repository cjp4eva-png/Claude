"""Starts the gw2.app puller with no window at all.

Its own process since 2026-09-11: the market recorder does ArenaNet fetches and
folds the price series, nothing else, so a slow or stuck puller can never hold
the recorder up and neither can take the other down.

Windows runs .pyw files with pythonw.exe, which has no console, so nothing opens
at logon or at a remote login.  A second copy is refused by the puller's own lock
and exits at once with one line in the log.

The cache is the resume point: whatever has already been fetched is skipped, so
stopping and starting this costs nothing but the time it was not running.

As with the recorder's launcher, there is no console for a traceback to reach,
so the handler below writes one to the log before the process goes.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

from compass.cli import main  # noqa: E402

try:
    code = main(["gw2app", "run", "--quiet"], from_launcher=True)
except BaseException as exc:             # noqa: BLE001 - a bare exit must be recorded too
    try:
        from compass.cli import last_words
        from gw2api.observability import get_logger

        # The boundary in main has already written the traceback and "ended:
        # <reason>" to the log and the health file; an error it never saw is
        # written the same way here, and this line says the launcher saw it too.
        reason = last_words(exc)
        get_logger("gw2app").critical("gw2app puller stopped on an error it could not handle: %s", reason)
    except BaseException:                # noqa: BLE001 - logging must never hide the original fault
        pass
    raise
sys.exit(code)
