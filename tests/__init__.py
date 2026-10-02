"""The test suite.

A run should print its own results and nothing else.  Code under test logs
warnings by design - a recorder that cannot read holdings says so - and Python's
last-resort handler prints any warning that reaches a logger with no handler
attached, so those lines landed among the dots.

Replacing that last-resort handler with one that discards stops it, and changes
nothing a test can see: the tests that are about logging attach their own handlers
and assert on those.  It is done here rather than by attaching a handler to the
library's logger because those same tests strip every handler off it when they
finish, which would take a guard with them.
"""

import atexit
import logging
import os
import shutil
import tempfile
import time

logging.lastResort = logging.NullHandler()

#: The name every run's own folder starts with - the only folders of the Temp folder this package ever removes - and
#: the length of its random part.  Short (block 42, section 2(c); the rotation check's question 169): every path a test
#: makes lies under the run's folder and a test's own (compass_support.temp_root, "t" and five), and with "compass-run-"
#: and "compass-test-" and eight random letters each, a Temp folder longer than about 113 characters put the deepest
#: test paths past Windows' 260 - 169 tests failed from a Temp of 140.  Now no chat has a Temp rule to remember.
RUN_PREFIX = "cpr-"
RUN_NAME_LENGTH = 4
#: ...and the names of the runs before block 42, removed the same way.
EARLIER_RUN_PREFIXES = ("compass-run-",)
#: A folder of an earlier run written to more recently than this may be a run still going - another chat's suite -
#: and stays: a running suite makes a folder in its own every few seconds, and the whole suite takes about ten minutes.
#: A day since block 40 (section 1g; THE list item 189: "older than a day"), where block 36 kept half an hour.
LIVE_RUN_SECONDS = 24 * 3600


def short_folder(parent: str, prefix: str, length: int) -> str:
    """A new folder in ``parent`` named ``prefix`` and ``length`` random letters and digits - ``tempfile.mkdtemp``'s
    way (made, never taken over: a name already there is tried again), with a shorter random part."""
    import secrets

    letters = "abcdefghijklmnopqrstuvwxyz0123456789"
    for _ in range(10_000):
        path = os.path.join(parent, prefix + "".join(secrets.choice(letters) for _ in range(length)))
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            continue
        return os.path.abspath(path)
    raise FileExistsError(f"no free name for a folder of {prefix!r} in {parent}")


def clear_earlier_runs(temp: str, *, now: float | None = None) -> list[str]:
    """Every run folder (cpr-*, and compass-run-* of the runs before block 42) an earlier run left in the Temp folder,
    removed at the start of a run (block 36, section 6; THE list item 189): each run left about 2 MB behind - its
    windows' log files were still open when its folder went - and 506 of them had gathered by 30 September.  A folder
    written to in the last day may be a run still going and stays; nothing in Temp but this package's own folders is
    ever looked at.  The names removed."""
    removed: list[str] = []
    try:
        entries = list(os.scandir(temp))
    except OSError:
        return removed
    now = time.time() if now is None else now
    for entry in entries:
        try:
            if not entry.name.startswith((RUN_PREFIX, *EARLIER_RUN_PREFIXES)) or not entry.is_dir(follow_symlinks=False):
                continue
            if now - entry.stat(follow_symlinks=False).st_mtime < LIVE_RUN_SECONDS:
                continue
        except OSError:
            continue
        shutil.rmtree(entry.path, ignore_errors=True)
        if not os.path.exists(entry.path):
            removed.append(entry.name)
    return removed


def close_what_it_holds(folder: str) -> int:
    """Every database connection, and every file under the run's folder, still open when the run ends, closed: the
    tests' windows keep their alert logs (state\\alerts\\log.jsonl) and the made Mystic Crafting databases open in
    caches that outlive every test - 56 files of the whole suite's run on 30 September stayed for that, not for a log
    handler (block 36, section 6).  The run is over, so nothing reads them again.  How many were closed.

    A cursor goes first (block 40, section 1g; the block-36 build's Finding 13: 49 files still held at a whole run's
    end): SQLite keeps a closed connection's file while a statement of it is alive, and a cursor whose connection is
    closed can no longer be closed - so each cursor of an open connection under the folder is closed before its
    connection, and what is left of the rest is collected (``gc.collect``) before the folder goes.

    And thawed before anything (block 40, section 1g, the whole run's exit after a878780 - 49 files still there): a
    test runs the plan check in this process (test_the_hook_shows_both_screens: tools/plan_check.py freezes every
    object alive, for the check's own speed), and a frozen object is neither listed by ``gc.get_objects`` nor ever
    collected - the exit found none of the 13 databases.  Then every cache of the program's own functions and
    methods is emptied (``functools.lru_cache``): a forge database's reader is kept by its methods' caches, its
    connection closed by its test and its file still held by a statement."""
    import functools
    import gc
    import io
    import sqlite3

    gc.unfreeze()
    for thing in gc.get_objects():
        try:
            if isinstance(thing, functools._lru_cache_wrapper) and str(
                    getattr(thing, "__module__", "") or "").startswith(("compass", "gw2api", "tests", "tools")):
                thing.cache_clear()
        except Exception:  # noqa: BLE001 - a cache that will not empty keeps what it holds; the rest still go
            continue
    gc.collect()
    root = os.path.normcase(os.path.abspath(folder))

    def under(name: object) -> bool:
        return isinstance(name, str) and bool(name) and os.path.normcase(os.path.abspath(name)).startswith(root)

    def its_file_is_under(connection: object) -> bool:
        return any(under(row[2]) for row in connection.execute("PRAGMA database_list"))

    closed = 0
    for thing in gc.get_objects():
        try:
            if isinstance(thing, sqlite3.Cursor) and its_file_is_under(thing.connection):
                thing.close()
        except Exception:  # noqa: BLE001 - a cursor of a closed connection will not answer; collected below
            continue
    for thing in gc.get_objects():
        try:
            if isinstance(thing, sqlite3.Connection):
                # Only a database whose file lies under the folder (a closed one, or one another thread
                # made, will not answer, and stays as it is).
                if any(under(row[2]) for row in thing.execute("PRAGMA database_list")):
                    thing.close()
                    closed += 1
            elif isinstance(thing, io.IOBase) and not thing.closed:
                if under(getattr(thing, "name", None)):
                    thing.close()
                    closed += 1
        except Exception:  # noqa: BLE001 - one that will not close stays; the second try below still runs
            continue
    gc.collect()
    return closed


def remove_run_folder(folder: str, *, shutdown=None, wait: float = 1.0, tries: int = 5) -> bool:  # noqa: ANN001
    """The run's own folder at its end (block 36, section 6): what the run holds open is closed first - logging's
    handlers, which atexit would close only after this, logging having registered its own shutdown first, at import;
    and the databases and files the tests' windows keep open (``close_what_it_holds``) - then the folder goes, and
    again after a short wait, up to ``tries`` times, for what a test's thread let go of late.  True when gone."""
    if shutdown is None:
        logging.raiseExceptions = False          # a late line of a daemon thread says nothing now

        def shutdown() -> None:
            logging.shutdown()
            close_what_it_holds(folder)
    try:
        shutdown()
    except Exception:  # noqa: BLE001 - the folder goes whatever a handler said
        pass
    shutil.rmtree(folder, ignore_errors=True)
    for _ in range(max(0, tries - 1)):
        if not os.path.exists(folder):
            break
        time.sleep(wait)
        shutil.rmtree(folder, ignore_errors=True)
    return not os.path.exists(folder)


# One folder for this run, and everything a test makes goes inside it: tempfile is
# pointed at it, so every mkdtemp and mkstemp lands there, and so are TMP and TEMP,
# so does every program a test starts.  It is removed when the run ends.
#
# Before this each run left its folders behind: 398,402 of them had gathered in his
# temporary folder by 17 September, and making one more folder in a directory that
# size is slow, so the suite was paying for every run it had ever done.
EARLIER_RUNS_REMOVED = clear_earlier_runs(tempfile.gettempdir())
_RUN_FOLDER = short_folder(tempfile.gettempdir(), RUN_PREFIX, RUN_NAME_LENGTH)
tempfile.tempdir = _RUN_FOLDER
os.environ["TMP"] = os.environ["TEMP"] = _RUN_FOLDER
atexit.register(remove_run_folder, _RUN_FOLDER)

# And every path a test's settings resolve to - the archive, the state, the reference,
# the mirror, the copy, Black Box's archive and its backups, the logs, the watchlist -
# must lie inside that folder, or the settings refuse to load.  A test of mine wrote
# fourteen bytes over his own Black Box archive on 17 September because its settings
# named none and the default was his (block 4, section 0).
os.environ["COMPASS_PATHS_ONLY_UNDER"] = _RUN_FOLDER


# ---------------------------------------------------------------------------
# No test reaches ArenaNet's tile service.  A map payload asks the service which
# zoom a floor is drawn at, and every test that drew a map through the server
# asked it over the internet: ten requests with the tile cache's own polite pause
# between them, 2.8 to 4.8 s a test, about 95 s of every run, and a green run
# that needed the internet to be up (block 12, section 1).  A cache made without
# an http of its own is handed one that answers "not there" for every tile - the
# answer the service gives for a zoom it does not draw - so it falls back to the
# API's own zoom exactly as it does when the service has nothing.  A test about
# fetching tiles passes its own http, as those tests always have, and gets it.

class _NoTileService:
    """The tile service as far as a test is concerned: nothing, at once."""

    asked = 0

    def get(self, url, *args, **kwargs):             # noqa: ANN001, ANN002, ANN003
        from compass.http import HttpError

        _NoTileService.asked += 1
        raise HttpError("no tile service while the tests run", url=url, status=404)


def _no_tile_service() -> None:
    from compass.maps import tiles

    def http(self):                                    # noqa: ANN001, ANN202 - TileCache.http
        if self._http is None:
            self._http = _NoTileService()
        return self._http

    tiles.TileCache.http = http


_no_tile_service()


# ---------------------------------------------------------------------------
# A skipped test is a test that did not run, and a green suite that quietly
# leaves seven of them out is a green suite about a smaller thing than it looks.
# Every skip is named at the end of the run, with the reason the test itself
# gave, so "OK (skipped=1)" can never hide which one and why.

_SKIPPED: list[tuple[str, str]] = []


def _remember(test, reason):
    _SKIPPED.append((test.id().replace("tests.", ""), str(reason)))


def _say_which() -> None:
    if not _SKIPPED:
        return
    print()
    print("Skipped, and why (these did not run):")
    for name, reason in sorted(_SKIPPED):
        print(f"  {name}")
        print(f"      {reason}")
    from compass.words import counted

    print(f"  {counted(len(_SKIPPED), 'test')} skipped; every one of them is named above.")


def _install() -> None:
    """Record every skip, whoever runs the suite, and say them all at the end."""
    import atexit
    import unittest

    original = unittest.TestResult.addSkip

    def addSkip(self, test, reason):          # noqa: N802 - the base class's name
        _remember(test, reason)
        return original(self, test, reason)

    unittest.TestResult.addSkip = addSkip
    atexit.register(_say_which)


_install()
