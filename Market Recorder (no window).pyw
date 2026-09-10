"""Starts the GW2 Compass market recorder with no window at all.

Windows runs .pyw files with pythonw.exe, which has no console, so this is
what the logon task should run: nothing opens at logon, nothing sits at
"Press any key", and a second copy (a remote login while one is already
running) is refused silently with one line in the log.

"Start Market Recorder.cmd" stays for starting it by hand in a window.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

from compass.cli import main  # noqa: E402

sys.exit(main(["market", "run"]))
