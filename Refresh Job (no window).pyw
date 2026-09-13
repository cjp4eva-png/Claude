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
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

from compass.cli import main  # noqa: E402

try:
    code = main(["refresh-job", "run", "--quiet"])
except BaseException:                    # noqa: BLE001 - a bare exit must be recorded too
    try:
        from gw2api.observability import get_logger

        get_logger("refresh").critical("refresh job stopped on an error it could not handle:\n%s",
                                       traceback.format_exc())
    except Exception:                    # noqa: BLE001 - logging must never hide the original fault
        pass
    raise
sys.exit(code)
