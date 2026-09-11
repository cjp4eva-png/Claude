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

logging.lastResort = logging.NullHandler()
