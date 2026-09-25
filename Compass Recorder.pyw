"""The Compass Recorder (block 23, section 3; list item 123): the health window grown
into the program that keeps the recording going on DEDICATED-PC.  Double-click it: it
starts the market recorder, the gw2.app puller and the refresh job if they are not
running, keeps them running, and shows their health.  Closing its window hides it and
the recording goes on; double-clicking it again brings the same window back.  "Stop
recording" is behind the menu at the top right of its page.

Run with pythonw.exe so no console appears - the WINDOW is meant to be seen,
only the black box behind it is not.  Its logon task, "GW2 Compass Recorder", is
registered by "python -m compass recorder-task --install".

On a PC that only views, the same command opens the health window it always was.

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
        get_logger("health").critical("the Compass Recorder stopped on an error it could not handle: %s", reason)
    except BaseException:                # noqa: BLE001 - logging must never hide the original fault
        pass
    raise
sys.exit(code)
