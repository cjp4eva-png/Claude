"""Starts the refresh job with no window at all.

Its own process since 2026-09-12, for the same reason the puller is: the market
recorder does ArenaNet fetches and folds the price series and nothing else, and
a chunked item load takes minutes the five-minute price sweep cannot spare.

It is started by the puller rather than by a scheduled task of its own - one
fewer thing to register, and the puller is already the thing that runs all day.
A second copy is refused by the job's own lock and exits at once with one line
in the log, so starting it twice costs nothing.

Windows runs .pyw files with pythonw.exe, which has no console, so nothing
opens at logon or at a remote login.  There is therefore no console for a
traceback to reach, so the handler below writes one to the log before the
process goes.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

from compass.cli import main  # noqa: E402

try:
    code = main(["refresh-job", "run", "--quiet"], from_launcher=True)
except BaseException as exc:             # noqa: BLE001 - a bare exit must be recorded too
    try:
        from compass.cli import last_words
        from gw2api.observability import get_logger

        # The boundary in main has already written the traceback and "ended:
        # <reason>" to the log and the health file; an error it never saw is
        # written the same way here, and this line says the launcher saw it too.
        reason = last_words(exc)
        get_logger("refresh").critical("refresh job stopped on an error it could not handle: %s", reason)
    except BaseException:                # noqa: BLE001 - logging must never hide the original fault
        pass
    raise
sys.exit(code)
