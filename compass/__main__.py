"""``python -m compass``."""

from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    # Character and item names carry accents and other non-ASCII letters; the
    # Windows console's default code page would print them as a broken symbol.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
