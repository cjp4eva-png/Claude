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

import logging
import os
import tempfile

logging.lastResort = logging.NullHandler()

# A test never publishes onto the real NAS: the publisher refuses any mirror
# outside the temporary folder while this is set, whatever settings a test built.
os.environ["COMPASS_PUBLISH_ONLY_UNDER"] = tempfile.gettempdir()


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
    print(f"  {len(_SKIPPED)} test(s) skipped; every one of them is named above.")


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
