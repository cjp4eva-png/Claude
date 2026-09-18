"""The maps ArenaNet's tile service has no picture of.

Block 4, section 3.7.  Mistlock Sanctuary (map 1206) and Armistice Bastion
(1315) answer 404 at every zoom: their continent rectangles sit outside the
Mists' 16,384 x 16,384 square, and there is nothing there to draw.  The window
did not know that, so every reload asked for their tiles again - about fourteen
requests a reload, 312 of them from CHINO-DESKTOP on 17 September - and drew a
grid of "no tile" squares.

So: every map in the API is checked once against the tile service, and the ones
that answer nothing are written down here with the wiki's own picture of them
where their page has one.  A map on this list is never asked of the tile service
again; its picture is laid over its continent rectangle instead, so the
waypoints, the places and his marker land where the picture shows them; and a
map with no picture anywhere says so in one sentence and draws its places on a
plain ground.

**Once.**  The cadence is zero - "refreshes only with --force" - and a game
update is not a reason either: a new zone arrives with tiles, and a zone that
has none today will have none tomorrow.  The whole check is one pass of about a
thousand requests, at the polite rate every other source uses, and then never
again.

**The picture is the wiki's, by its own naming.**  A map page carries its
picture as "<the map's name> map.jpg"; where that file exists it is loaded once
and kept inside this dataset, and where it does not the map simply has none.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Iterable

from gw2api.settings import Settings

from ..http import HttpClient, HttpError
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation
from .map_icons import url_for as wiki_file_url

FILENAME = "maps-without-tiles.jsonl"

#: What the window says about a map nobody has a picture of.  The owner's words.
NO_PICTURE = "ArenaNet's tile service has no picture of this map"

#: ...and what it says under one it does have a picture of.  Measured on 17
#: September: the wiki's pictures are pictures of the map as the game draws it,
#: not tiles of the continent, and they do not line up with the coordinates the
#: map data puts places at - Mistlock Sanctuary's one waypoint lands 225 pixels
#: right and 104 below where the picture shows it on a 745-pixel map.  Lining one
#: up needs a shift and a scale curated per map from two points identified in the
#: picture by eye, which is a guess dressed as a measurement, so nothing is drawn
#: on top of a picture: the places are listed beside it with their codes instead.
NOT_TO_THE_GRID = ("the wiki's own picture of this map · its places cannot be lined up with it, "
                   "so they are listed beside it rather than drawn on it")

#: How a map's picture is named on its wiki page, in the order they are tried.
PICTURE_NAMES: tuple[str, ...] = ("{name} map.jpg", "{name} map.png")

#: What the first bytes of a picture look like.  Anything else is the wiki's
#: "file not found" page, which is html and not a map.
PICTURES = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"))

#: A picture bigger than this is not a map picture.
MOST_BYTES = 8 * 1024 * 1024


def a_tile_of(rect: Any, zoom: int) -> tuple[int, int]:
    """The first tile of a rectangle at this zoom: the one the map starts with."""
    from ..maps.tiles import tiles_for          # here, not at the top: compass.maps
                                                # reads the screens, which read the
                                                # sources, and a cycle is a crash.
    (x0, y0, _, _), _ = tiles_for(rect, zoom, zoom, margin=0)
    return x0, y0


def zooms_to_try() -> tuple[int, ...]:
    from ..maps.tiles import TRY_ZOOMS

    return TRY_ZOOMS


def tile_host() -> str:
    from ..maps.tiles import HOSTS

    return HOSTS[0]


def tile_url(continent: int, floor: int, zoom: int, x: int, y: int, host: str = "") -> str:
    return f"{host or tile_host()}/{int(continent)}/{int(floor)}/{int(zoom)}/{int(x)}/{int(y)}.jpg"


def picture_kind(body: bytes) -> str:
    for magic, kind in PICTURES:
        if body.startswith(magic):
            return kind
    return ""


class MapsWithoutTilesSource(ReferenceSource):
    """One pass over every map, and the list of the ones with no picture."""

    name = "maps-without-tiles"
    kind = "http"
    group = "web"
    confidence = "confirmed"
    description = "Maps the tile service has no picture of, with the wiki's own picture where there is one"
    live_filename = FILENAME
    #: Once: a zone with no tiles today has none tomorrow.
    default_cadence_days = 0
    default_auto_adopt = True
    refresh_on_game_build = False
    #: It is built here, out of the map data on this PC and what the service says,
    #: so a change to how it is built brings it round again.
    builds_from_local_data = True
    builder_version = 1

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def client(self, settings: Settings) -> HttpClient:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http

    # -- the check -----------------------------------------------------------

    def answers(self, http: HttpClient, continent: int, floor: int, zoom: int,
                at: tuple[int, int]) -> bool:
        """Whether the service has this tile.  A 404 is an answer, not a failure."""
        url = tile_url(continent, floor, zoom, at[0], at[1])
        try:
            response = http.get(url, headers={"Accept": "image/jpeg,image/*"})
        except HttpError:
            return False
        return int(getattr(response, "status", 0) or 0) == 200 and bool(response.body)

    def closest_zoom(self, http: HttpClient, found: Any, known: dict[tuple[int, int], int | None]
                     ) -> int | None:
        """The closest zoom this continent and floor really answer, asked once each."""
        key = (int(found.continent), int(found.floor))
        if key in known:
            return known[key]
        answer: int | None = None
        for zoom in zooms_to_try():
            if self.answers(http, found.continent, found.floor, zoom,
                            a_tile_of(found.continent_rect, zoom)):
                answer = zoom
                break
        known[key] = answer
        return answer

    def picture_of(self, http: HttpClient, name: str,
                   kept: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
        """The wiki's own picture of this map, where its page has one.

        Six of his fractal maps are called "Fractals of the Mists" and share one
        picture of 4.9 MB, so a picture already fetched is neither fetched nor
        stored again: the map line names it and ``kept`` holds the one copy.
        """
        kept = {} if kept is None else kept
        for pattern in PICTURE_NAMES:
            already = kept.get(pattern.format(name=name))
            if already is not None:
                return {key: value for key, value in already.items() if key != "picture"}
        for pattern in PICTURE_NAMES:
            filename = pattern.format(name=name)
            url = wiki_file_url(filename)
            try:
                response = http.get(url, headers={"Accept": "image/jpeg,image/png,image/*"})
            except HttpError:
                continue
            body = bytes(getattr(response, "body", b"") or b"")
            kind = picture_kind(body)
            if not kind or len(body) > MOST_BYTES:
                continue
            said = {"picture_file": filename, "picture_url": url, "picture_type": kind,
                    "picture_bytes": len(body),
                    "picture_sha256": hashlib.sha256(body).hexdigest()}
            kept[filename] = {**said, "picture": base64.b64encode(body).decode("ascii")}
            return dict(said)
        return {}

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        from ..maps import maps_on_disk

        http = self.client(settings)
        maps = maps_on_disk(str(settings.reference.directory))
        if not maps:
            raise RefreshError("the map data is not on this machine yet, so there is nothing to check "
                               "against the tile service (refresh api-continents first)")
        known: dict[tuple[int, int], int | None] = {}
        kept: dict[str, dict[str, Any]] = {}
        rows: list[dict[str, Any]] = []
        checked = 0
        for map_id in sorted(maps):
            found = maps[map_id]
            checked += 1
            zoom = self.closest_zoom(http, found, known)
            if zoom is not None and self.answers(http, found.continent, found.floor, zoom,
                                                 a_tile_of(found.continent_rect, zoom)):
                continue
            row: dict[str, Any] = {
                "map_id": int(found.id), "name": found.name, "region": found.region,
                "continent": int(found.continent), "floor": int(found.floor),
                "rect": [list(found.continent_rect[0]), list(found.continent_rect[1])],
                "why": "the tile service answers nothing at any zoom",
                "source": "checked against the tile service", "confidence": self.confidence,
            }
            row.update(self.picture_of(http, found.name, kept))
            rows.append(row)
        staging.mkdir(parents=True, exist_ok=True)
        target = staging / self.live_filename
        head = {"what": f"Maps the tile service has no picture of, checked once against every map "
                        f"the API knows ({checked:,} of them). A map here is never asked of the "
                        f"tile service again. The pictures are the wiki's own, one line each, "
                        f"because several maps of one name share one picture.",
                "checked": checked, "maps": len(rows), "pictures": len(kept)}
        target.write_text(json.dumps(head) + "\n"
                          + "".join(json.dumps(picture) + "\n" for picture in kept.values())
                          + "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return Fetched(path=target, origin="the tile service, and the wiki for the pictures",
                       upstream_version=f"{len(rows)} of {checked} maps")

    # -- what it holds -------------------------------------------------------

    def validate(self, path: Path) -> Validation:
        result = Validation()
        rows = read_rows(path)
        pictures = read_pictures(path)
        for row in rows:
            if not row.get("map_id"):
                result.problems.append("a line with no map on it")
            named = str(row.get("picture_file") or "")
            if named and named not in pictures:
                result.problems.append(f"{row.get('name')} names a picture the file does not carry")
        for name, picture in pictures.items():
            if not picture_kind(picture_of_row(picture)):
                result.problems.append(f"{name} is not a picture")
        result.counts = {"maps": len(rows),
                         "with_a_picture": len([r for r in rows if r.get("picture_file")]),
                         "pictures": len(pictures),
                         "checked": int(read_head(path).get("checked") or 0)}
        result.version = f"{len(rows)} maps"
        return result


def read_head(path: str | Path) -> dict[str, Any]:
    """The first line: what the file is and how many maps were checked."""
    try:
        with Path(path).open("r", encoding="utf-8") as lines:
            first = lines.readline().strip()
    except (OSError, UnicodeDecodeError):
        return {}
    try:
        found = json.loads(first) if first else {}
    except ValueError:
        return {}
    return found if isinstance(found, dict) and "what" in found else {}


def read_rows(path: str | Path) -> list[dict[str, Any]]:
    """Every map on the list; the heading is not one of them."""
    rows: list[dict[str, Any]] = []
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return rows
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("map_id"):
            rows.append(row)
    return rows


def read_pictures(path: str | Path) -> dict[str, dict[str, Any]]:
    """The pictures the file carries, by their wiki file name: one line each,
    however many maps share them."""
    found: dict[str, dict[str, Any]] = {}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return found
    for line in text.splitlines():
        line = line.strip()
        if not line or "picture_sha256" not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("picture") and not row.get("map_id"):
            found[str(row.get("picture_file") or "")] = row
    return found


def picture_of_row(row: dict[str, Any]) -> bytes:
    try:
        return base64.b64decode(str(row.get("picture") or ""), validate=True)
    except (ValueError, TypeError):
        return b""


def list_path(reference_dir: str | Path) -> Path:
    return Path(reference_dir) / MapsWithoutTilesSource.name / FILENAME


class WithoutTiles:
    """The list on this machine: which maps to draw a picture for, and which to
    draw on a plain ground with one sentence."""

    def __init__(self, rows: Iterable[dict[str, Any]] = (),
                 pictures: dict[str, dict[str, Any]] | None = None) -> None:
        self.rows = {int(row["map_id"]): dict(row) for row in rows if row.get("map_id")}
        self.pictures = dict(pictures or {})

    @classmethod
    def load(cls, reference_dir: str | Path) -> "WithoutTiles":
        path = list_path(reference_dir)
        return cls(read_rows(path), read_pictures(path))

    def __contains__(self, map_id: Any) -> bool:
        try:
            return int(map_id) in self.rows
        except (TypeError, ValueError):
            return False

    def __len__(self) -> int:
        return len(self.rows)

    def row(self, map_id: Any) -> dict[str, Any] | None:
        try:
            return self.rows.get(int(map_id))
        except (TypeError, ValueError):
            return None

    def _picture_row(self, map_id: Any) -> dict[str, Any]:
        """The line the picture itself is on, for a map that names one."""
        row = self.row(map_id) or {}
        named = str(row.get("picture_file") or "")
        if not named:
            return {}
        found = self.pictures.get(named)
        if found is not None:
            return found
        return row if row.get("picture") else {}

    def picture(self, map_id: Any) -> bytes:
        return picture_of_row(self._picture_row(map_id))

    def picture_type(self, map_id: Any) -> str:
        return str(self._picture_row(map_id).get("picture_type") or "")

    def names(self) -> list[str]:
        return [str(row.get("name") or row.get("map_id")) for row in self.rows.values()]


__all__ = ["MapsWithoutTilesSource", "WithoutTiles", "NO_PICTURE", "PICTURE_NAMES", "FILENAME",
           "MOST_BYTES", "a_tile_of", "tile_url", "tile_host", "zooms_to_try", "picture_kind",
           "read_rows", "read_head", "read_pictures", "picture_of_row", "list_path"]
