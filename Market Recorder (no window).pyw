"""Starts the GW2 Compass market recorder with no window at all.

Windows runs .pyw files with pythonw.exe, which has no console, so this is
what the logon task should run: nothing opens at logon, nothing sits at
"Press any key", and a second copy (a remote login while one is already
running) is refused silently with one line in the log.

"Start Market Recorder.cmd" stays for starting it by hand in a window.

Because there is no console, anything written to stderr goes nowhere - a
crash would leave no trace at all.  That is why the stop at 20:47 on
2026-09-10 had no explanation in the log.  The last-resort handler below
writes the traceback to the log file, the only place anyone could find it
afterwards.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

from compass.cli import main  # noqa: E402

try:
    code = main(["market", "run"], from_launcher=True)
except BaseException as exc:             # noqa: BLE001 - a bare exit must be recorded too
    try:
        from compass.cli import last_words
        from gw2api.observability import get_logger

        # The boundary in main has already written the traceback and "ended:
        # <reason>" to the log and the health file; an error it never saw is
        # written the same way here, and this line says the launcher saw it too.
        reason = last_words(exc)
        get_logger("market").critical("market recorder stopped on an error it could not handle: %s", reason)
    except BaseException:                # noqa: BLE001 - logging must never hide the original fault
        pass
    raise
sys.exit(code)
