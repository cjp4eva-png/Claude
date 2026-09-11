"""Screens: each one is a function that builds a view from the data already on
this PC, and a renderer that prints it.  The command line is the first
surface; a windowed surface renders the same views later, so nothing in here
knows what it is drawn on."""

from . import projects  # noqa: E402,F401 - the Projects screen
