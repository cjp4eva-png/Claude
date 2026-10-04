"""The rotation helper's reference data (rotation 1; THE list item 187).

The game does not publish rotations, so - keep it internal - a site is read once per build and
again only when the game build changes, inside the refresh job's hourly pass (the source
``snowcrows-rotations``, :mod:`compass.rotations.source`).  Everything lives under the reference
folder's ``rotations`` folder, never in a record (no new record kind: this is reference data,
refreshed at a game update like the rest):

* ``builds.json`` - THE BUILDS THAT MATTER TO HIM: every character of the account's newest
  characters record, with the Snow Crows benchmark build its active bar matches (profession, elite
  specialisation from the traits, weapon set), or the sentence that says none does and the
  profession's builds to pick from (:mod:`compass.rotations.match`);
* ``<profession>/<build slug>.json`` - one pulled build: the game build it was read at, the
  addresses, the gear, the food and utility item ids, the precast and the LOOP as Snow Crows' page
  writes it, each step timed from the benchmark log's own casts (:mod:`compass.rotations.build`);
* ``requests.log`` - every request the puller made: when, the host, the path, the bytes;
* ``rotation-sources/`` - what was read, kept on this PC for him alone: the page, the log, the
  benchmarks list and the Combat Simulator's preset files.  NEVER PUBLISHED (the folder name is
  in ``compass.published_parts.REFERENCE_SKIPPED_DIRS``): the simulator's licence reserves all
  rights, which he reads as a bar on distribution and not on his own use (his word of 1 Oct
  13:1x: "that only applies to distribution we are not distributing anything and it's for my own
  personal use so pull those files").

The overlay's feed reads a character's build here (:mod:`compass.rotations.feed`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

#: The folder under the reference directory.
DIRNAME = "rotations"
BUILDS_FILENAME = "builds.json"
REQUESTS_LOG = "requests.log"
#: Kept on this PC only: never in the mirror a viewer reads (published_parts.REFERENCE_SKIPPED_DIRS).
SOURCES_DIRNAME = "rotation-sources"
#: The refresh pipeline's own name for the source.
SOURCE_NAME = "snowcrows-rotations"


def folder(reference_dir: str | Path) -> Path:
    return Path(reference_dir) / DIRNAME


def builds_path(reference_dir: str | Path) -> Path:
    return folder(reference_dir) / BUILDS_FILENAME


def build_path(reference_dir: str | Path, profession: str, slug: str) -> Path:
    return folder(reference_dir) / profession.lower() / f"{slug}.json"


def sources_folder(reference_dir: str | Path) -> Path:
    return folder(reference_dir) / SOURCES_DIRNAME


#: A build refused because its benchmark LOG is missing, not its page (dps.report's "not found"): builds.json's row
#: says "log" under this key (block 47, (b)).
CANNOT_READ_THE = "cannot_read_the"


def cannot_read_words(build: Mapping[str, Any]) -> str:
    """A build of the pick list no reader reads, as its row says it (block 43, section 3): "Compass cannot read this
    build's page: <reason>" - or "Compass cannot read this build's log: <reason>" when it is the log that is missing
    (block 47, (b)); "" for a build with no reason."""
    from ..everywhere import CANNOT_READ_THE_LOG, CANNOT_READ_THE_PAGE

    reason = str(build.get("cannot_read") or "")
    if not reason:
        return ""
    return (CANNOT_READ_THE_LOG if build.get(CANNOT_READ_THE) == "log" else CANNOT_READ_THE_PAGE).format(reason=reason)


__all__ = ["DIRNAME", "BUILDS_FILENAME", "REQUESTS_LOG", "SOURCES_DIRNAME", "SOURCE_NAME", "folder",
           "builds_path", "build_path", "sources_folder", "CANNOT_READ_THE", "cannot_read_words"]
