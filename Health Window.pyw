"""Opens the health window at logon: one small window that says whether
everything is running.

Run with pythonw.exe so no console appears - the WINDOW is meant to be seen,
only the black box behind it is not.  Started from a shortcut in the owner's
Startup folder rather than a scheduled task: it is his own window on his own
desktop, and a window that needs an administrator to arrange is a window that
stops working the first time something changes.

It reads the health files the recorder, the puller and the refresh job already
write, the process list, the reference manifest, the NAS folder, the combined
drop archive and Task Scheduler.  It writes nothing anywhere.

There is no console for a traceback to reach, so the handler below writes one
to the log before the process goes.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

from compass.cli import main  # noqa: E402

try:
    code = main(["health", "--quiet"], from_launcher=True)
except BaseException as exc:             # noqa: BLE001 - a bare exit must be recorded too
    try:
        from compass.cli import last_words
        from gw2api.observability import get_logger

        # The boundary in main has already written the traceback and "ended:
        # <reason>" to the log and the health file; an error it never saw is
        # written the same way here, and this line says the launcher saw it too.
        reason = last_words(exc)
        get_logger("health").critical("the health window stopped on an error it could not handle: %s", reason)
    except BaseException:                # noqa: BLE001 - logging must never hide the original fault
        pass
    raise
sys.exit(code)
