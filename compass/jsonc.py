"""JSON that may contain comments.

Some versions of the Estreya event schedule ship with ``//`` line comments,
which the standard library's JSON parser rejects outright.  Rather than fail
the whole refresh, strip the comments - carefully, so a ``//`` inside a
string (a URL, say) is left alone - and parse what remains.
"""

from __future__ import annotations

import json
import os
from typing import Any


def strip_comments(text: str) -> str:
    """Remove ``//`` line comments and ``/* */`` block comments outside strings."""
    out: list[str] = []
    i = 0
    n = len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            end = text.find("\n", i)
            i = n if end == -1 else end   # keep the newline for line numbers
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def loads(text: str) -> Any:
    """Parse JSON, tolerating comments.  Plain JSON is parsed untouched."""
    text = text.lstrip("﻿")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return json.loads(strip_comments(text))


def load_path(path: str | os.PathLike[str]) -> Any:
    with open(path, encoding="utf-8") as handle:
        return loads(handle.read())


__all__ = ["strip_comments", "loads", "load_path"]
