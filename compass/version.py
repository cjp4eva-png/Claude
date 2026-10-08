"""Which commit of Compass a program runs (block 51, section 3; question 373 of 7 October).

No program used to say which code it ran: the block-49 install and the block-50 check both reckoned it from the
processes' start times against the commits' times (the Compass Recorder and the door restarted at 16:16:47 on a tree
that had moved to 95a1e3f at 16:11:38, while the refresh job of 16:00:01 held 8f645a4).  Now ONE reader says it:

* EXPORT.json's "commit", when that file sits beside the package's folder - an export on the NAS, the code
  CHINO-DESKTOP runs (C:\\Projects\\Compass);
* else git's own short sha of HEAD, asked once in that folder (``git rev-parse --short HEAD``, five seconds at most) -
  DEDICATED-PC runs the git working tree C:\\Projects\\Claude, which has no EXPORT.json - with " + changes" after it
  when git says the tree's tracked files differ from HEAD (block 52, section 4: block 50's plan.py sat uncommitted in
  the tree from 16:01 to 16:11 on 7 October, and a program started then would have named HEAD, not what it loaded);
* else "unknown".

Every program reads it ONCE, when it starts (``cli.main`` asks before its command runs), and writes it as "commit"
into its health file.  It is never read again while the program runs: a tree that moves under a running program does
not change what that program says, and that is the point - the commit is the code it LOADED, not the code on disk now.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Mapping

#: The file an export carries beside the package (export_nas: {"commit": ..., "tar_sha256": ..., ...}).
EXPORT_FILENAME = "EXPORT.json"
#: The key every health file carries it under.
KEY = "commit"
#: Neither an export's file nor git could say.
UNKNOWN = "unknown"
#: A health file written by older code, before this key existed: said on its row, never a blank.
NOT_WRITTEN = "commit not written"
#: The most git is given, once, at a program's start.
GIT_SECONDS = 5.0
#: After git's sha when the tree's tracked files differ from HEAD: what loaded is HEAD and edits not yet committed.
CHANGES = " + changes"

_RUNNING: dict[str, str] = {}


def code_folder() -> Path:
    """The folder the package sits in: C:\\Projects\\Claude, or an export's folder."""
    return Path(__file__).resolve().parent.parent


def read_commit(folder: str | os.PathLike[str] | None = None) -> str:
    """The commit of the code in ``folder`` (the package's own folder when None), read now.

    EXPORT.json's "commit" when the file is there and names one (never " + changes": an export is a commit's files);
    else git's short sha of HEAD, asked in that folder and only when that folder IS the repository's top (a copy of
    the code inside some other repository is not that repository's HEAD), with " + changes" after it when the tree's
    tracked files differ from HEAD; else "unknown".
    """
    folder = Path(folder) if folder is not None else code_folder()
    try:
        said = json.loads((folder / EXPORT_FILENAME).read_text(encoding="utf-8"))
        commit = str(said.get(KEY) or "").strip() if isinstance(said, dict) else ""
        if commit:
            return commit
    except (OSError, ValueError):
        pass
    try:
        done = subprocess.run(["git", "rev-parse", "--show-toplevel", "--short", "HEAD"], cwd=str(folder),
                              capture_output=True, text=True, timeout=GIT_SECONDS,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return UNKNOWN
    lines = done.stdout.split()
    if done.returncode != 0 or len(lines) != 2:
        return UNKNOWN
    top, commit = lines
    if os.path.normcase(os.path.realpath(top)) != os.path.normcase(os.path.realpath(folder)):
        return UNKNOWN
    return commit + CHANGES if _tracked_files_changed(folder) else commit


def _tracked_files_changed(folder: Path) -> bool:
    """Whether git says the tree's TRACKED files differ from HEAD (block 52, section 4): ``git status --porcelain
    --untracked-files=no``, once, the same five seconds, printing anything.

    Tracked files only: an untracked file is no part of the code that loaded unless a tracked file was edited to load
    it - and that edit already says so.  ``--no-optional-locks``: a program starting while a commit is being made never
    takes git's index lock from it (a plain ``git status`` refreshes the index and writes it).  Git that cannot say
    (no git, the time up, an error) leaves the sha alone, as before this block.
    """
    try:
        done = subprocess.run(["git", "--no-optional-locks", "status", "--porcelain", "--untracked-files=no"],
                              cwd=str(folder), capture_output=True, text=True, timeout=GIT_SECONDS,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and bool(done.stdout.strip())


def running_commit() -> str:
    """The commit this process started on: read at the first ask - its start - and never again while it runs."""
    if KEY not in _RUNNING:
        _RUNNING[KEY] = read_commit()
        _RUNNING["read_at"] = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
    return _RUNNING[KEY]


def read_at() -> str:
    """When this process read its commit - its start, for a program that has no other start time (the window)."""
    running_commit()
    return _RUNNING["read_at"]


def said_by(health: Mapping[str, Any] | None) -> str:
    """The commit a health file says its program runs, or "commit not written" when older code wrote it."""
    commit = str((health or {}).get(KEY) or "").strip()
    return commit or NOT_WRITTEN


def alive_since(started_at: _dt.datetime | None, health: Mapping[str, Any] | None) -> str:
    """"Alive since 16:16 · 95a1e3f": when the program started, his clock, and the commit it runs."""
    since = f"Alive since {started_at.astimezone():%H:%M}" if started_at is not None else "Alive"
    return f"{since} \u00b7 {said_by(health)}"


__all__ = ["EXPORT_FILENAME", "KEY", "UNKNOWN", "NOT_WRITTEN", "GIT_SECONDS", "CHANGES", "code_folder", "read_commit",
           "running_commit", "read_at", "said_by", "alive_since"]
