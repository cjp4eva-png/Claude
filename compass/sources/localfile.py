"""Sources that come from a file the operator obtained by hand.

The Mystic Crafting database was extracted from an addon, the wardrobe file
and the event schedule were downloaded once.  They sit in the folder named by
``reference.local_files_directory`` (the NAS, by default).  "Fetching" is a
copy into staging; everything after that - validation, hashing, diffing,
atomic adoption - is the shared pipeline.

If the folder is unreachable the copy already loaded keeps serving, and the
manifest says it is stale.  That is the whole point of copying rather than
reading the NAS at query time.
"""

from __future__ import annotations

import datetime as _dt
import shutil
from pathlib import Path

from typing import Any

from gw2api.settings import Settings

from ..pipeline import Fetched, ReferenceSource


class LocalFileSource(ReferenceSource):
    kind = "local_file"
    #: ``is_due`` stats the file on the NAS, which is a look at the upstream.
    is_due_looks_upstream = True
    #: Filename patterns to look for, in order of preference.  When a pattern
    #: matches several files the most recently modified one wins.
    patterns: tuple[str, ...] = ()

    def locate(self, directory: Path) -> Path:
        if not directory.is_dir():
            raise FileNotFoundError(
                f"the folder for hand-loaded files, {directory}, is not reachable "
                f"(check reference.local_files_directory in the settings, and that the "
                f"drive is connected)"
            )
        for pattern in self.patterns:
            matches = [p for p in directory.glob(pattern) if p.is_file()]
            if matches:
                return max(matches, key=lambda p: p.stat().st_mtime)
        raise FileNotFoundError(
            f"no file matching {' or '.join(self.patterns)} in {directory}"
        )

    def version_of(self, path: Path) -> str | None:
        """Files without a version inside carry the date they were last changed."""
        stamp = _dt.datetime.fromtimestamp(path.stat().st_mtime, tz=_dt.timezone.utc)
        return f"file dated {stamp:%Y-%m-%d}"

    def is_due(self, entry: Any, now: Any, store: Any) -> tuple[bool, str] | None:
        """Look at the file's date; copy it only when that has changed.

        The version of a hand-loaded file is the date it was last written, and
        it is already recorded against the adopted copy.  Checking it costs a
        stat; copying to find out costs the whole file.
        """
        from .. import nas

        if entry is None or not entry.has_copy or entry.status in ("stale", "failed"):
            return None                      # the generic rules already say "due"
        folder = Path(store.settings.reference.local_files_directory)
        try:
            version = nas.look(folder, lambda _: self.version_of(self.locate(folder)))
        except nas.NasNotAnswering as exc:
            # Due now, so the pass tries, fails at once and writes the failure down
            # the same hour.  Left to the ordinary clock, a NAS that was off said
            # nothing at all until the next day.
            return True, str(exc)
        except (OSError, FileNotFoundError):
            return None                      # unreachable: let the ordinary rules try and record why
        if not version or not entry.upstream_version:
            # Nothing to compare.  The wardrobe's version lives in an HTTP
            # header and its version_of answers None by design; reading that as
            # a change fetched 6.8 MB every hour to adopt it as "unchanged".
            # Unknown is unknown: the source's own clock decides, and the
            # content hash settles it after whatever fetch that clock asks for.
            return None
        if version == entry.upstream_version:
            return False, f"the file has not changed ({version})"
        return True, f"the file changed: {entry.upstream_version} -> {version}"

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        from .. import nas

        folder = Path(settings.reference.local_files_directory)
        origin = nas.look(folder, lambda _: self.locate(folder))
        target = staging / self.live_filename
        staging.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin, target)
        shutil.copystat(origin, target)
        return Fetched(path=target, origin=str(origin), upstream_version=self.version_of(origin))


__all__ = ["LocalFileSource"]
