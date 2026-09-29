"""ArenaNet's own map tiles, at the zoom where the zone is really drawn.

The service is ``https://tiles.guildwars2.com/{continent}/{floor}/{zoom}/{x}/{y}.jpg``
with ``tiles1`` to ``tiles4`` as mirrors of the same bytes.  A tile is 256
pixels square and covers ``256 x 2^(closest - zoom)`` continent pixels, so one
continent pixel is one tile pixel at the closest zoom and the map data's own
coordinates land where they belong with no arithmetic at all.

**Only the closest zoom.**  Measured on 15 September: the API reports
``max_zoom`` 8 for Tyria and zoom 8 answers 404; zoom 7 is where the zone is
drawn as the game draws it.  The wider levels carry the world-map art, which for
Bava Nisos is the titan's body and reads as fog - a picture that looks like a
broken map rather than a map of somewhere else.  So the closest zoom that
answers is probed once per continent, written down, and nothing else is ever
drawn for a zone.

Nothing here fetches unless a map is being shown: the cache is asked for a tile
by the screen that is about to draw it, one at a time, and a tile already on
disk costs nothing.
"""

from __future__ import annotations

import collections
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

from gw2api.settings import Settings

from gw2api.storage import replace_patiently

from ..http import HttpClient, HttpError

#: The service and its mirrors.  All four answer with the same bytes; they are
#: here so a run of a hundred tiles is not a run of a hundred requests to one
#: host.
HOSTS: tuple[str, ...] = ("https://tiles.guildwars2.com", "https://tiles1.guildwars2.com",
                          "https://tiles2.guildwars2.com", "https://tiles3.guildwars2.com",
                          "https://tiles4.guildwars2.com")
#: One tile, in pixels.  ArenaNet's, not ours.
TILE = 256
#: Where kept tiles live, under the reference folder: they are reference data of
#: exactly the kind everything else there is - fetched once, read for ever.
DIRNAME = "tiles"
#: Where the probed closest zoom for each continent is written down.
ZOOM_FILENAME = "closest-zoom.json"
#: The zooms to try, closest first.  Eight is in the list because the API claims
#: it; it has never answered, and asking once a continent is cheap.
TRY_ZOOMS: tuple[int, ...] = (8, 7, 6, 5, 4, 3, 2, 1, 0)

#: What the window's own route answers when it has no tile: a 404 with these
#: words in it, which is an answer and not an error on the page.  Nothing is
#: drawn for it - the map ground shows where the tile would have been - so this
#: no longer travels in the payload the screen draws from (block 8, section 6).
NO_TILE = "no tile"
#: ...and what it answers for a tile it is fetching from the internet right now: the
#: page asks again for that tile in a few seconds (block 26, section 1).
NOT_YET = "no tile yet"
#: ...and for one the internet did not give in the last FAILED_AGAIN_SECONDS: not the
#: service's "no tile", so the Command Center's small map does not fit itself to a
#: picture an outage cut short (block 34, section 7).  Drawn as nothing, like "no tile".
NOT_NOW = "no tile for now: the internet did not give it"
#: The tile lane: how many tiles are fetched from the internet at once.  A fetch runs
#: in one of these threads and never in the window server's own, so the server
#: answers its page at once whatever the internet does (block 26, section 1: with
#: every fetch failing slowly, a map's 210 tiles held the server's handler threads).
LANE_THREADS = 3
#: A tile the internet did not give (no answer, a server error) is not asked for
#: again for this long: the page draws the map's ground there meanwhile.
FAILED_AGAIN_SECONDS = 300.0
#: A lane thread with nothing to fetch for this long ends; the next tile starts one.
LANE_IDLE_SECONDS = 30.0


def tile_size(zoom: int, closest: int) -> int:
    """How many continent pixels one tile covers at this zoom."""
    return TILE * 2 ** (closest - zoom)


def tiles_for(rect: Iterable[Iterable[float]], zoom: int, closest: int,
              margin: int = 1) -> tuple[tuple[int, int, int, int], list[tuple[int, int]]]:
    """The tiles a zone's rectangle needs, with a tile of margin round it.

    The margin is there because a zone's rectangle rarely lands on a tile
    boundary and the edge of the map is part of the picture: the road out of
    Bava Nisos should not stop in mid-air.
    """
    (left, top), (right, bottom) = ((float(a), float(b)) for a, b in rect)
    size = tile_size(zoom, closest)
    x0 = max(0, int(left // size) - margin)
    y0 = max(0, int(top // size) - margin)
    x1 = int((right - 1) // size) + margin
    y1 = int((bottom - 1) // size) + margin
    return (x0, y0, x1, y1), [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]


@dataclass(frozen=True)
class Tile:
    """One tile: where it belongs, and where its bytes are."""

    continent: int
    floor: int
    zoom: int
    x: int
    y: int

    @property
    def parts(self) -> tuple[str, ...]:
        return (str(self.continent), str(self.floor), str(self.zoom), str(self.x),
                f"{self.y}.jpg")

    @property
    def url_path(self) -> str:
        return "/".join(self.parts)


class TileCache:
    """Tiles on this PC, fetched once and read for ever.

    A tile that has been fetched is never fetched again: the game's own map does
    not change between patches, and the ones that do - a new zone - arrive as
    new tiles at new coordinates.
    """

    def __init__(self, settings: Settings, *, http: HttpClient | None = None,
                 logger: Any = None, hosts: tuple[str, ...] = HOSTS) -> None:
        self.settings = settings
        from ..viewer import tiles_root

        # reference.tiles_directory, and nothing else.  It used to be a folder
        # inside reference.directory, which is right while that folder is this
        # PC's own and wrong the moment it is not: a window pointed at another
        # PC's reference data - a check, a screenshot on the real data - wrote
        # its tiles into that PC's store, twice (block 8, section 8).  The note
        # of which zoom each floor is really drawn at goes here too.
        self.root = tiles_root(settings)
        self.hosts = hosts
        self.log = logger
        self._http = http
        self._lock = threading.Lock()
        self._asked = 0
        self._fetched = 0
        self._missing: set[str] = set()
        #: A zoom written down before this was kept per floor: it still answers for
        #: any floor of that continent until one of them is probed.
        self._continent_zooms: dict[int, int] = {}
        self._zooms: dict[tuple[int, int], int] = self._load_zooms()
        #: Pairs nothing answered for, so they are not asked again this run.
        self._nothing_answered: dict[tuple[int, int], int] = {}
        #: The tile lane (block 26, section 1): the tiles waiting to be fetched, the
        #: ones on their way (waiting or being fetched), when each failed tile
        #: failed, and how many lane threads there are.
        self._lane = threading.Condition(threading.Lock())
        self._waiting: collections.deque[Tile] = collections.deque()
        self._coming: set[str] = set()
        self._failed: dict[str, float] = {}
        self._lane_threads = 0
        #: One probe of a floor's closest zoom at a time: an ask of the map while
        #: it runs waits for that probe's answer rather than starting its own - the
        #: page asked for the map once a second, and every ask probed (block 26, 1).
        self._probing: dict[tuple[int, int], threading.Lock] = {}
        #: The probes started behind the map's read, and how many have finished.
        self._started_probes: set[tuple[int, int]] = set()
        self.learned = 0

    # -- where the bytes are -------------------------------------------------

    def path_of(self, tile: Tile) -> Path:
        return self.root.joinpath(*tile.parts)

    def held(self, tile: Tile) -> bool:
        return self.path_of(tile).is_file()

    @property
    def counts(self) -> dict[str, int]:
        """What this cache has done since it was made, for a test to quote."""
        return {"asked": self._asked, "fetched": self._fetched, "missing": len(self._missing),
                "coming": len(self._coming), "failed": len(self._failed), "lane_threads": self._lane_threads}

    # -- the closest zoom ----------------------------------------------------

    def _zoom_file(self) -> Path:
        return self.root / ZOOM_FILENAME

    def _load_zooms(self) -> dict[tuple[int, int], int]:
        """What was written down before: "1/-31" per continent and floor, and a bare
        "1" from before this was kept per floor, which answers for any floor of it."""
        path = self._zoom_file()
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        out: dict[tuple[int, int], int] = {}
        for key, value in (raw.get("closest") or {}).items():
            try:
                if "/" in str(key):
                    continent, floor = str(key).split("/", 1)
                    out[(int(continent), int(floor))] = int(value)
                else:
                    self._continent_zooms[int(key)] = int(value)
            except (TypeError, ValueError):
                continue
        return out

    def _write_zooms(self) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            self._zoom_file().write_text(json.dumps({
                "what": "The closest zoom ArenaNet's tile service really answers for each "
                        "continent and floor. The API reports one it does not serve - it says 6 "
                        "for the Mists, which answers nothing, while 7 answers - so it is asked "
                        "once per floor and written down here.",
                "closest": {f"{c}/{f}": v for (c, f), v in sorted(self._zooms.items())},
            }, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            self._say("could not write the closest zoom: %s", exc)

    def closest_zoom(self, continent: int, floor: int,
                     probe: "tuple[int, int] | Sequence[tuple[int, int]]" = (0, 0),
                     highest: int | None = None) -> int:
        """The closest zoom this continent and floor really answer, asked once and kept.

        Per **floor**, and the whole ladder is tried whatever the API claims.  Both
        of those were measured on 17 September: the API says continent 2's highest
        zoom is 6, and 6 answers 404 for Armistice Bastion's floor while 7 answers
        with the map - so a probe that never looked above the API's word drew every
        map in the Mists as a grid of "no tile" squares, and re-probed them on every
        reload because nothing had been written down.  ``highest`` is kept as the
        starting point where it is higher than the ladder's own first rung.
        """
        continent, floor = int(continent), int(floor)
        known = self._known_zoom(continent, floor)
        if known is not None:
            return known
        with self._lock:
            one = self._probing.setdefault((continent, floor), threading.Lock())
        with one:
            # A probe that finished while this ask waited has written its answer down.
            known = self._known_zoom(continent, floor)
            if known is not None:
                return known
            return self._probe(continent, floor, probe, highest)

    def zoom_or_start(self, continent: int, floor: int,
                      probe: "tuple[int, int] | Sequence[tuple[int, int]]" = (0, 0),
                      highest: int | None = None) -> int | None:
        """The closest zoom when it is known; else the probe is started in a thread of
        its own (one per floor) and the answer is None, at once: the window's map
        read never waits on the internet (block 26, section 1).  ``learned`` counts
        the probes that have finished, for the map's stamp."""
        known = self._known_zoom(int(continent), int(floor))
        if known is not None:
            return known
        key = (int(continent), int(floor))
        with self._lock:
            if key in self._started_probes:
                return None
            self._started_probes.add(key)

        def run() -> None:
            try:
                self.closest_zoom(key[0], key[1], probe=probe, highest=highest)
            except Exception as exc:  # noqa: BLE001 - a map is never a crash
                self._say("the closest zoom could not be probed: %s", exc)
            finally:
                with self._lock:
                    self._started_probes.discard(key)
                    self.learned += 1

        threading.Thread(target=run, name="compass-tile-probe", daemon=True).start()
        return None

    def _known_zoom(self, continent: int, floor: int) -> int | None:
        """The zoom written down for this floor, or the probe's "nothing answered"."""
        with self._lock:
            known = self._zooms.get((continent, floor), self._continent_zooms.get(continent))
            if known is None and (continent, floor) in self._nothing_answered:
                known = self._nothing_answered[(continent, floor)]
        return known

    def _probe(self, continent: int, floor: int,
               probe: "tuple[int, int] | Sequence[tuple[int, int]]", highest: int | None) -> int:
        """The ladder, tried once for a floor (``closest_zoom`` makes sure of once)."""
        zooms = list(TRY_ZOOMS)
        if highest is not None and int(highest) > zooms[0]:
            zooms = [int(highest)] + zooms
        # More than one tile may be asked about at each zoom, and the middle of the
        # map comes first: Mistlock Sanctuary's top-left corner answers 404 at every
        # zoom while the middle of it answers 200 at zoom 7, and probing the corner
        # alone drew the whole map as a grid of "no tile" squares (block 7, section
        # 5, the same fault as the check's).
        at = [probe] if (probe and isinstance(probe[0], int)) else list(probe or [(0, 0)])
        for zoom in zooms:
            for x, y in at:
                tile = Tile(continent, floor, zoom, int(x), int(y))
                if self.held(tile) or self._fetch(tile) is not None:
                    with self._lock:
                        self._zooms[(continent, floor)] = zoom
                    self._write_zooms()
                    self._say("the tile service's closest zoom for continent %s floor %s is %s",
                              continent, floor, zoom)
                    return zoom
        # Nothing answered at all.  Take the API's word so the arithmetic has a
        # number, say so, and do not ask again this run: a map with no tiles is on
        # the curated list and never reaches here twice (block 4, section 3.7).
        answer = int(highest) if highest is not None else TRY_ZOOMS[1]
        with self._lock:
            self._nothing_answered[(continent, floor)] = answer
        self._say("no zoom answered for continent %s floor %s; assuming %s", continent, floor, answer)
        return answer

    # -- fetching ------------------------------------------------------------

    def http(self) -> HttpClient:
        if self._http is None:
            # The same politeness as the gw2.app puller: a throttle between
            # requests and one attempt, with the caller deciding what a failure
            # means.  A map is a hundred tiles and ArenaNet is doing us a favour.
            rate = max(0.1, float(getattr(self.settings.market, "gw2app_rate_per_second", 1.5)))
            self._http = HttpClient.from_settings(self.settings, throttle_seconds=1.0 / rate,
                                                  max_attempts=2)
        return self._http

    def bytes_for(self, tile: Tile) -> bytes | None:
        """This tile's bytes: from disk, or fetched once and kept.  None if neither.

        Called by the screen that is about to draw it, and by nothing else -
        which is what "never fetches while no map is shown" means.
        """
        self._asked += 1
        path = self.path_of(tile)
        if path.is_file():
            try:
                return path.read_bytes()
            except OSError as exc:
                self._say("could not read a kept tile: %s", exc)
        if tile.url_path in self._missing:
            return None
        return self._fetch(tile)

    def is_missing(self, tile: Tile) -> bool:
        """Whether the service itself answered that it has not got this tile."""
        return tile.url_path in self._missing

    def bytes_or_coming(self, tile: Tile) -> tuple[bytes | None, bool]:
        """What the window's tile route answers, at once (block 26, section 1): the
        tile's bytes when they are on disk; else the tile goes into the lane and the
        answer is "on its way" (``(None, True)``), and the page asks again in a few
        seconds; ``(None, False)`` for a tile the service has not got, or one the
        internet did not give in the last FAILED_AGAIN_SECONDS.  Nothing here waits
        on the internet."""
        self._asked += 1
        path = self.path_of(tile)
        if path.is_file():
            try:
                return path.read_bytes(), False
            except OSError as exc:
                self._say("could not read a kept tile: %s", exc)
        key = tile.url_path
        if key in self._missing:
            return None, False
        with self._lane:
            failed = self._failed.get(key)
            if failed is not None and time.monotonic() - failed < FAILED_AGAIN_SECONDS:
                return None, False
            if key not in self._coming:
                self._coming.add(key)
                self._waiting.append(tile)
                if self._lane_threads < LANE_THREADS:
                    self._lane_threads += 1
                    threading.Thread(target=self._lane_run, name="compass-tile-lane", daemon=True).start()
                self._lane.notify()
        return None, True

    def _lane_run(self) -> None:
        """One lane thread: the next waiting tile fetched, and the next, until none
        has waited for LANE_IDLE_SECONDS."""
        while True:
            with self._lane:
                if not self._waiting:
                    self._lane.wait(LANE_IDLE_SECONDS)
                if not self._waiting:
                    self._lane_threads -= 1
                    return
                tile = self._waiting.popleft()
            key = tile.url_path
            got = None
            try:
                got = self._fetch(tile)
            except Exception as exc:  # noqa: BLE001 - a map is never a crash, and the lane goes on
                self._say("could not fetch a tile: %s", exc)
            finally:
                with self._lane:
                    self._coming.discard(key)
                    if got is None and key not in self._missing:
                        self._failed[key] = time.monotonic()
                    else:
                        self._failed.pop(key, None)

    def _fetch(self, tile: Tile) -> bytes | None:
        host = self.hosts[(tile.x + tile.y) % len(self.hosts)]
        url = f"{host}/{tile.url_path}"
        try:
            response = self.http().get(url)
        except HttpError as exc:
            # A row above the floor's clamped view answers 404, and so does a
            # zoom the service does not serve.  Both are answers; neither is
            # worth asking about again.
            if exc.status in (400, 403, 404, 410):
                self._missing.add(tile.url_path)
            else:
                self._say("could not fetch %s: %s", url, exc)
            return None
        except Exception as exc:                 # noqa: BLE001 - a map is never a crash
            self._say("could not fetch %s: %s", url, exc)
            return None
        data = response.body
        if not data:
            self._missing.add(tile.url_path)
            return None
        try:
            path = self.path_of(tile)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".part")
            tmp.write_bytes(data)
            replace_patiently(tmp, path)
        except OSError as exc:
            self._say("could not keep a tile: %s", exc)
        self._fetched += 1
        return data

    def _say(self, message: str, *args: Any) -> None:
        if self.log is not None:
            self.log.info(message, *args)


class Tiles:
    """What one map's picture is: its tiles, their zoom, and where they sit.

    The screen is handed this and nothing else: a list of tiles with their
    place in continent pixels, so the same numbers the map data uses put a
    waypoint on the picture without a second coordinate system.
    """

    def __init__(self, continent: int, floor: int, rect: Iterable[Iterable[float]],
                 zoom: int, closest: int, margin: int = 1) -> None:
        self.continent, self.floor = int(continent), int(floor)
        self.zoom, self.closest = int(zoom), int(closest)
        (self.x0, self.y0, self.x1, self.y1), self.coords = tiles_for(rect, zoom, closest, margin)
        self.size = tile_size(zoom, closest)
        (self.left, self.top), (self.right, self.bottom) = (
            (float(a), float(b)) for a, b in rect)

    def __len__(self) -> int:
        return len(self.coords)

    def __iter__(self) -> Iterator[Tile]:
        for x, y in self.coords:
            yield Tile(self.continent, self.floor, self.zoom, x, y)

    @property
    def covered(self) -> tuple[float, float, float, float]:
        """The continent pixels these tiles cover, margin and all."""
        return (self.x0 * self.size, self.y0 * self.size,
                (self.x1 + 1) * self.size, (self.y1 + 1) * self.size)

    def payload(self) -> dict[str, Any]:
        """What the screen draws from: every tile with its place on the picture."""
        left, top, right, bottom = self.covered
        return {
            "continent": self.continent, "floor": self.floor, "zoom": self.zoom,
            "closest_zoom": self.closest, "tile": TILE, "size": self.size,
            # What the route answers for a tile on its way: the page asks for it again.
            "not_yet": NOT_YET,
            "not_now": NOT_NOW,
            "covered": {"left": left, "top": top, "right": right, "bottom": bottom},
            "rect": {"left": self.left, "top": self.top,
                     "right": self.right, "bottom": self.bottom},
            # No words for a tile that is not there: it draws nothing at all now,
            # so there is nothing to write on it (block 8, section 6).
            "tiles": [{"x": x, "y": y,
                       "left": x * self.size, "top": y * self.size,
                       "url": f"/tiles/{self.continent}/{self.floor}/{self.zoom}/{x}/{y}.jpg"}
                      for x, y in self.coords],
        }


__all__ = ["TileCache", "Tile", "Tiles", "tiles_for", "tile_size", "HOSTS", "TILE", "DIRNAME",
           "ZOOM_FILENAME", "NO_TILE", "NOT_YET", "NOT_NOW", "TRY_ZOOMS", "LANE_THREADS", "FAILED_AGAIN_SECONDS"]
