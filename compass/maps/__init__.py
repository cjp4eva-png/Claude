"""The live map: ArenaNet's own picture of a zone, and what the map data puts on it.

Two readers and one engine.  ``tiles`` fetches and keeps the picture; ``places``
reads the waypoints, vistas, landmarks, mastery points, hearts, adventures and
sector names out of the map data already on this PC.  Neither knows anything
about a screen: the server hands both to the map panel and to the map window,
which draw the same thing at the same moment.

The owner's requirement of 10 September stands over all of it: the map has to
work on any PC away from home, with no dependency on the NAS or DEDICATED-PC.
The map data lives in every copy's reference store; the tiles come from
ArenaNet over the internet and are kept locally after the first view.
"""

from __future__ import annotations

from .places import MapPlaces, Place, map_named, maps_on_disk, to_continent, to_map_coords
from . import pin, position
from .showing import LastDrop, last_drop, which_map
from .timed import WvwFeed, is_wvw, timed_on
from .tiles import TileCache, Tiles, tile_size, tiles_for

__all__ = ["TileCache", "Tiles", "tiles_for", "tile_size",
           "MapPlaces", "Place", "map_named", "maps_on_disk", "to_continent", "to_map_coords",
           "LastDrop", "last_drop", "which_map",
           "WvwFeed", "is_wvw", "timed_on", "pin", "position"]
