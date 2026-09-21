"""The page's own files, read from index.html itself.

The suite's harnesses copy the window's files into a folder of their own and
serve them there.  Each used to name them by hand, and a file added to the page
and not to a harness answered 404 in it (icon.js, in three of them once).  So
the list is read from the page: whatever index.html loads, a harness copies
(block 13, section 6g).
"""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"

_LOADED = re.compile(r"""(?:src|href)=["']/static/([\w.-]+)["']""")


def page_files(page: str = "index.html") -> list[str]:
    """Every script and stylesheet the page loads from /static/, in its order."""
    html = (WEB / page).read_text(encoding="utf-8")
    seen: list[str] = []
    for name in _LOADED.findall(html):
        if name not in seen:
            seen.append(name)
    return seen
