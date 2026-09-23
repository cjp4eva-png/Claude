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

logging.lastResort = logging.NullHandler()

# One folder for this run, and everything a test makes goes inside it: tempfile is
# pointed at it, so every mkdtemp and mkstemp lands there, and so are TMP and TEMP,
# so does every program a test starts.  It is removed when the run ends.
#
# Before this each run left its folders behind: 398,402 of them had gathered in his
# temporary folder by 17 September, and making one more folder in a directory that
# size is slow, so the suite was paying for every run it had ever done.
_RUN_FOLDER = tempfile.mkdtemp(prefix="compass-run-")
tempfile.tempdir = _RUN_FOLDER
os.environ["TMP"] = os.environ["TEMP"] = _RUN_FOLDER
atexit.register(shutil.rmtree, _RUN_FOLDER, ignore_errors=True)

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
