"""The route over known ground (block 44, sections 2 and 3; THE list item 193; his answers 262-268).

His overlay drew the way as a straight line of plates from his feet to the target at his own height - across ravines
and over roofs (his words of 2 October 17:10: "the trail points directly to the waypoint without taking into account
the walking surface").  Nothing in the game publishes walkable ground; what exists is his Blish HUD marker packs:
authored tours walked by their authors, 10,818 trail files with 5.56 million points in the game's own metres, heights
included (the paths facts of 2 October).  So, Compass's half:

* :mod:`compass.routes.packs` - THE PACKS READ: every trail with its map, its category path and its kind (foot by
  default; zipline, launch pad, portal, jumping puzzle, mount race as the category says; air when the category names
  the griffon or the skyscale; outlines are not a route), every mount marker ("swap to raptor here") with its place;
* :mod:`compass.routes.network` - ONE WALKED NETWORK PER MAP: 2 m nodes from every ground trail (every ground line
  serves every ground mount: the kind decides the speed, never a filter), joined with his own on-foot rows and the
  map's waypoints; his own saved trails pieces of their own, never joined (his 268); the swap markers kept as points;
  one compact file a map, ``reference\\routes\\<map id>.bin``;
* :mod:`compass.routes.source` - the two reference sources the refresh job runs: ``blish-packs`` (due when a pack's
  date changed, and at a game update) and ``routes`` (built after it; rebuilt when the packs or his trails change,
  and at a game update);
* :mod:`compass.route` - THE ROUTE: the cheapest in seconds from his place to the target over the map's network, and
  the feed's "way" (section 3).

NO NEW RECORD KIND: the packs are his own files, carried whole (``compass.local_copy``) and kept by the keeper; the
network is a reference dataset built from files, reaching the playing PC through the reference mirror as every
reference dataset does.
"""

from __future__ import annotations

from pathlib import Path

#: Where the packs live on the PC that builds the network: under the reference folder (the 28 September copy moved
#: there by the install; newer ones copied in from the NAS by the source).  Never published: the NAS has them as
#: whole files from the PC he plays on (published_parts.REFERENCE_SKIPPED_DIRS).
PACKS_DIRNAME = "blish-packs"
#: The built network: one file a map and the routes manifest - published and copied to every viewer.
ROUTES_DIRNAME = "routes"
#: The packs source's own file in its folder: every pack, trail and mount marker it read.
PACKS_FILENAME = "packs.json"
#: The routes source's own file: what was built, map by map.
ROUTES_FILENAME = "routes.json"
#: The two sources' names.
PACKS_SOURCE = "blish-packs"
ROUTES_SOURCE = "routes"
#: The packs' folder names under Blish HUD's own folder on the PC he plays on (the paths facts' part 4.4: two folders).
BLISH_MARKER_FOLDERS = ("markers", "gw2ei-markers")
#: An archive is a pack.
PACK_SUFFIXES = (".taco", ".zip")
#: The list of the packs Blish's folders hold on a PC he plays on, written by its window beside the packs it carries to
#: the NAS (peers\\<PC>\\markers): the PC that builds the network follows it, so a pack he deletes from Blish leaves
#: Compass's copy and the network (block 45, section 1(k); his 292's 11).
PACKS_LIST_FILENAME = "packs-in-blish.json"
#: What the copy here did with those lists at the packs source's last look, beside the packs on the PC that builds the
#: network (never published): the health page's refresh row says its words when the lists were not followed - an
#: emptied Blish folder, or one that lost half or more of the packs at once (block 46, (b); block 47, (c)).
PACKS_FOLLOWING_FILENAME = "following.json"


def packs_folder(reference_dir: str | Path) -> Path:
    return Path(reference_dir) / PACKS_DIRNAME


def routes_folder(reference_dir: str | Path) -> Path:
    return Path(reference_dir) / ROUTES_DIRNAME


def map_file(reference_dir: str | Path, map_id: int) -> Path:
    return routes_folder(reference_dir) / f"{int(map_id)}.bin"


def is_a_pack(path: Path) -> bool:
    return path.suffix.lower() in PACK_SUFFIXES


__all__ = ["PACKS_DIRNAME", "ROUTES_DIRNAME", "PACKS_FILENAME", "ROUTES_FILENAME", "PACKS_SOURCE", "ROUTES_SOURCE",
           "BLISH_MARKER_FOLDERS", "PACK_SUFFIXES", "PACKS_LIST_FILENAME", "PACKS_FOLLOWING_FILENAME", "packs_folder",
           "routes_folder", "map_file", "is_a_pack"]
