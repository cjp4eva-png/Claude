"""A Compass window on a PC that only views: it reads DEDICATED-PC's mirror on the NAS.

A settings file makes a PC a viewer when ``storage.published_directory`` names the
mirror and ``reference.directory`` lies inside it - which is how the viewer's
settings template (config.viewer.json) sets them.  The rule is the settings rather
than which programs happen to be running, so a recorder that is stopped for a
minute never turns DEDICATED-PC's own window into a viewer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .publish import published_root


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except (ValueError, OSError):
        return False


def is_viewer(settings: Any) -> bool:
    """Whether this PC reads another PC's mirror instead of producing its own data."""
    root = published_root(settings)
    if root is None:
        return False
    return _inside(Path(settings.reference.directory), root)


__all__ = ["is_viewer"]
