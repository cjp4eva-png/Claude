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

**A second list: the world art** (block 34, section 6; item 182).  Some maps DO
have tiles - but the service's tiles there are only the blurry teal world-map
art, the same bytes on every floor, and nothing above zoom 7: Eternity's Garden
(1622, its first and today only member, a known fact written down by hand in
``WORLD_ART_MAPS``).  The window drew its places on a fog.  For a member the
wiki's own picture is the GROUND, lined up by a measured fit to the map's
waypoints (compass.sources.map_fit) and drawn under everything, as tiles are.
This list is looked at again at every game update, as every reference source
is: each member is re-checked (zoom 8 still nothing, the middle tile at zoom 7
still the same bytes on every floor) with its picture's version on the wiki and
its fit; a member that gains real tiles leaves the list with a log line; a fit
whose worst waypoint is over 12 px from its icon fails, and the map draws its
tiles as before.  A new map that looks like one is LOGGED for the design chat,
never added by the code.  The first list is carried over as it stands: its pass
is once, and a game update is still no reason for it.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Iterable

from gw2api.observability import fields, get_logger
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

#: The second list (block 34, section 6): maps whose service tiles are only the world-map art.  A KNOWN
#: FACT, written here by hand; the refresh re-checks each member and never adds one.
WORLD_ART = "world art"
WORLD_ART_MAPS: dict[int, str] = {1622: "Eternity's Garden"}
#: The zoom the world art is drawn at; the one above it answers nothing for a member.
WORLD_ART_ZOOM = 7
#: How many maps new since the last look are looked at for a candidate, at most.
CANDIDATES_AT_MOST = 30
#: The rules of the no-tile pass (``builder_version`` 5): a copy built by them is carried over as it
#: stands when the world art is looked at again.  Raise it to have the no-tile pass run again.
NO_TILE_RULES = 5

#: How a map's picture is named on its wiki page, in the order they are tried.
PICTURE_NAMES: tuple[str, ...] = ("{name} map.jpg", "{name} map.png")

#: What the first bytes of a picture look like.  Anything else is the wiki's
#: "file not found" page, which is html and not a map.
PICTURES = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"))

#: A picture bigger than this is not a map picture.
MOST_BYTES = 8 * 1024 * 1024

#: How many tiles of one map's rectangle are asked about before it counts as
#: having none.  The service answers one request a second and there are 1,086
#: maps, so every tile of every rectangle is not a pass anybody would wait for -
#: some rectangles are forty tiles across.  These are the ones nearest the
#: middle, which is where a map that is drawn at all is drawn; Mistlock
#: Sanctuary's middle answers on the first request.
MOST_PROBES = 24

#: ...and how many at every other zoom, for a map that answered at none of the
#: chosen zoom's: the middle, the rectangle's own four corners, and the margin's
#: four.  A floor's zoom is decided by whichever of its maps the pass met first,
#: and that map may be drawn at no zoom at all: floor 76's first map is Mother of
#: Stars: Cosmic Observatory, and at zoom 7 the service answers for the top-left
#: corner of its rectangle and eleven tiles beside it - which is why the
#: rectangle's own corners are asked about, and why this is nine and not five
#: (block 9, section 2).
CORNER_PROBES = 9

#: ...and how many at every OTHER zoom, for a map that answered at none of the
#: chosen zoom's tiles: the middle and the four corners again.  The middle alone
#: was tried and measured on 18 September: it left 39 maps on the list where
#: asking about the corners too leaves 31, and those eight are maps drawn at one
#: corner at a zoom the floor's own choice is not.  The window probes the middle
#: and the corners at every zoom for a map that is not on this list, so a map it
#: would draw must not be on it.


def a_tile_of(rect: Any, zoom: int) -> tuple[int, int]:
    """The first tile of a rectangle at this zoom: the one the map starts with.

    Kept because it is what the window's own zoom probe uses; the check asks
    about the middle of a rectangle instead (``tiles_of``), because the corner
    is exactly where a map that IS drawn can answer nothing.
    """
    from ..maps.tiles import tiles_for          # here, not at the top: compass.maps
                                                # reads the screens, which read the
                                                # sources, and a cycle is a crash.
    (x0, y0, _, _), _ = tiles_for(rect, zoom, zoom, margin=0)
    return x0, y0


def tiles_of(rect: Any, zoom: int, *, margin: int = 1) -> list[tuple[int, int]]:
    """Every tile the window would draw for this rectangle, the middle ones first.

    The middle first, and that is the whole of block 7 section 5: the check asked
    for the FIRST tile of each rectangle - its top-left corner - and Mistlock
    Sanctuary's corner, /1/-31/7/181/130.jpg, answers 404 while 49 of the 81
    tiles around its rectangle answer 200.  So a map the service draws perfectly
    well went on the list as having no picture at all, and the window drew the
    wiki's 494-pixel picture stretched across it with nothing on it.

    The margin is the window's own: the tiles it draws are the rectangle's plus
    one all round, so a tile that only the margin covers still counts as a tile
    of this map.
    """
    from ..maps.tiles import tiles_for

    (x0, y0, x1, y1), tiles = tiles_for(rect, zoom, zoom, margin=margin)
    # The rectangle's OWN corners, asked about before the margin's.  With a margin
    # of one all round, the corners of the covered grid sit a tile outside the map
    # on every side - and for Mother of Stars: Cosmic Observatory that was the
    # whole fault: the service answers at zoom 7 for exactly twelve tiles, x 92-94
    # and y 87-90, the top-left corner of its rectangle, while the margin's corner
    # beside it (91/87) answers 404.  92/88 was this probe's 165th request and it
    # stopped at 24, so a map the service draws went on the list and the window
    # drew the plain ground and the sentence (block 9, section 2).
    (own_x0, own_y0, own_x1, own_y1), _ = tiles_for(rect, zoom, zoom, margin=0)
    middle_x, middle_y = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    outward = sorted(tiles, key=lambda at: ((at[0] - middle_x) ** 2 + (at[1] - middle_y) ** 2, at))
    # The middle, then the rectangle's own four corners, then the margin's four,
    # then outward from the middle.  Corners at all because some maps are drawn at
    # one corner and nowhere else - Bloodtide Coast (Public)'s tile (186, 125)
    # answers 200 at zoom 7 and its middle and other three corners answer 404 -
    # and asking about the middle alone put four such maps on the list that the
    # old corner question had rightly kept off it (18 September, block 7).
    held = set(tiles)
    first = [outward[0]]
    for at in ((own_x0, own_y0), (own_x1, own_y0), (own_x0, own_y1), (own_x1, own_y1),
               (x0, y0), (x1, y0), (x0, y1), (x1, y1)):
        if at in held and at not in first:
            first.append(at)
    seen = set(first)
    return first + [at for at in outward if at not in seen]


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
    #: Once for the no-tile list: a zone with no tiles today has none tomorrow.
    default_cadence_days = 0
    default_auto_adopt = True
    #: ...and at every game update for the world art (block 34, section 6): its members are re-checked
    #: and fitted again; the no-tile list is carried over as it stands.
    refresh_on_game_build = True
    #: It is built here, out of the map data on this PC and what the service says,
    #: so a change to how it is built brings it round again.
    builds_from_local_data = True
    #: 1 asked about the corner of each rectangle and put maps the service draws
    #: on the list; 2 asked about the middle alone, which put four maps drawn at
    #: one corner and nowhere else on it, and left a map on it whose floor's zoom
    #: had been decided by a neighbour that answers nowhere.  3 and 4 ask about
    #: the middle, then the corners, then outward; 3 asked about the middle alone
    #: at the other zooms and 4 asks about their corners too, which is eight more
    #: maps the service really draws.  5 asks about the RECTANGLE'S OWN corners
    #: before the margin's: 4's corners were the covered grid's, a tile outside
    #: the map on every side, and Mother of Stars: Cosmic Observatory is drawn at
    #: the corner of its rectangle and nowhere else (block 9, section 2).  6 adds the second list, the
    #: world art, and carries the no-tile rows over (block 34, section 6).
    builder_version = 6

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
        """The closest zoom this continent and floor really answer, asked once each.

        Asked about the middle of this map's rectangle rather than its corner: a
        corner is where the service stops answering while the map itself is drawn
        (block 7, section 5).
        """
        key = (int(found.continent), int(found.floor))
        if key in known:
            return known[key]
        answer: int | None = None
        for zoom in zooms_to_try():
            middle = tiles_of(found.continent_rect, zoom)[0]
            if self.answers(http, found.continent, found.floor, zoom, middle):
                answer = zoom
                break
        known[key] = answer
        return answer

    def first_tile_that_answers(self, http: HttpClient, found: Any, zoom: int,
                                most: int = MOST_PROBES) -> tuple[int, int] | None:
        """The first tile of this map's rectangle the service has, middle first.

        Stops at the first one that answers: one request for a map the service
        draws, and at most ``most`` for one it does not.
        """
        for at in tiles_of(found.continent_rect, zoom)[:most]:
            if self.answers(http, found.continent, found.floor, zoom, at):
                return at
        return None

    def a_tile_the_service_has(self, http: HttpClient, found: Any,
                              known: dict[tuple[int, int], int | None]
                              ) -> tuple[int, tuple[int, int]] | None:
        """The first zoom and tile of this map the service answers for, or None.

        The continent and floor's closest zoom first, because it is the one the
        window draws and it is asked once per floor; then this map's own zooms
        with the middle and the corners, because a floor's zoom is decided by
        whichever of its maps the pass met first and that map may answer nowhere.
        """
        zoom = self.closest_zoom(http, found, known)
        if zoom is not None:
            at = self.first_tile_that_answers(http, found, zoom)
            if at is not None:
                return zoom, at
        for other in zooms_to_try():
            if other == zoom:
                continue
            at = self.first_tile_that_answers(http, found, other, most=CORNER_PROBES)
            if at is not None:
                return other, at
        return None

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
        live = Path(settings.reference.directory) / self.name / self.live_filename
        carried = self.carried(live)
        if carried is None:
            rows, kept, checked = self.no_tile_pass(http, maps)
        else:
            rows, kept, checked = carried
        log = get_logger("reference")
        before = {int(row["map_id"]): row for row in read_rows(live) if row.get("list") == WORLD_ART}
        floors = floors_of(settings.reference.directory)
        members = []
        for map_id, name in WORLD_ART_MAPS.items():
            row = self.world_art_member(http, maps.get(map_id), map_id, name, floors, kept, before.get(map_id),
                                        staging, log)
            if row is not None:
                members.append(row)
        head_before = read_head(live)
        candidates = self.candidates(http, maps, floors, head_before.get("map_ids"), log)
        staging.mkdir(parents=True, exist_ok=True)
        target = staging / self.live_filename
        head = {"what": f"Maps the tile service has no picture of, checked once against every map "
                        f"the API knows ({checked:,} of them). A map here is never asked of the "
                        f"tile service again. The pictures are the wiki's own, one line each, "
                        f"because several maps of one name share one picture. And a second list, "
                        f"the world art (block 34): maps whose tiles are only the world-map art, "
                        f"drawn on the wiki's picture lined up by a measured fit.",
                "checked": checked, "maps": len(rows), "pictures": len(kept), "no_tile_rules": NO_TILE_RULES,
                "world_art_checked": len(WORLD_ART_MAPS), "world_art": len(members),
                "grounds": len([m for m in members if m.get("ground")]),
                "candidates": candidates, "map_ids": sorted(int(i) for i in maps)}
        target.write_text(json.dumps(head) + "\n"
                          + "".join(json.dumps(picture) + "\n" for picture in kept.values())
                          + "".join(json.dumps(row) + "\n" for row in rows + members), encoding="utf-8")
        return Fetched(path=target, origin="the tile service, and the wiki for the pictures",
                       upstream_version=f"{len(rows)} of {checked} maps; {len(members)} world art")

    def carried(self, live: Path) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], int] | None:
        """The no-tile list as the copy in use holds it, when it was built by today's rules: its pass is
        once, so it is carried over rather than asked of the service again."""
        if not live.is_file():
            return None
        head = read_head(live)
        if not head.get("checked") or int(head.get("no_tile_rules") or NO_TILE_RULES) != NO_TILE_RULES:
            return None
        rows = [row for row in read_rows(live) if row.get("list") != WORLD_ART]
        named = {str(row.get("picture_file") or "") for row in rows}
        kept = {name: picture for name, picture in read_pictures(live).items() if name in named}
        return rows, kept, int(head["checked"])

    def no_tile_pass(self, http: HttpClient, maps: dict[int, Any]
                     ) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], int]:
        """Every map asked of the tile service once (the first list)."""
        known: dict[tuple[int, int], int | None] = {}
        kept: dict[str, dict[str, Any]] = {}
        rows: list[dict[str, Any]] = []
        checked = 0
        for map_id in sorted(maps):
            found = maps[map_id]
            checked += 1
            if self.a_tile_the_service_has(http, found, known) is not None:
                continue                         # the service draws this map: it draws it
            zoom = known.get((int(found.continent), int(found.floor)))
            whole = len(tiles_of(found.continent_rect, zoom if zoom is not None else 7))
            probed = min(MOST_PROBES, whole)
            row: dict[str, Any] = {
                "map_id": int(found.id), "name": found.name, "region": found.region,
                "continent": int(found.continent), "floor": int(found.floor),
                "rect": [list(found.continent_rect[0]), list(found.continent_rect[1])],
                "why": (f"the tile service answers for no tile of this map: {probed} of its {whole} "
                        f"tiles asked at zoom {zoom} - the middle, its four corners, then outward -"
                        f" and the middle and corners at every other zoom" if zoom is not None
                        else "the tile service answers nothing for this map at any zoom: the middle "
                             "and the four corners of its rectangle were asked about at each"),
                "source": "checked against the tile service", "confidence": self.confidence,
            }
            row.update(self.picture_of(http, found.name, kept))
            rows.append(row)
        return rows, kept, checked

    # -- the second list: the world art (block 34, section 6) ------------------

    def tile_body(self, http: HttpClient, continent: int, floor: int, zoom: int, at: tuple[int, int]) -> bytes:
        """One tile's bytes, or nothing: a 404 is an answer, not a failure."""
        try:
            response = http.get(tile_url(continent, floor, zoom, at[0], at[1]), headers={"Accept": "image/jpeg,image/*"})
        except HttpError:
            return b""
        if int(getattr(response, "status", 0) or 0) != 200:
            return b""
        return bytes(getattr(response, "body", b"") or b"")

    def world_art_tiles(self, http: HttpClient, found: Any, floors: list[int]) -> dict[str, Any]:
        """What the service draws for a map: its middle tile at the world art's zoom on every floor, and
        whether the zoom above answers.  World art: nothing above, the same bytes on every floor."""
        from ..maps.tiles import tiles_for

        def middle_at(zoom: int) -> tuple[int, int]:
            # The middle tile of the map's own rectangle at this zoom, a tile being 256 continent
            # pixels at the world art's zoom and half that at the zoom above.
            (x0, y0, x1, y1), _ = tiles_for(found.continent_rect, zoom, WORLD_ART_ZOOM, margin=0)
            return (x0 + x1) // 2, (y0 + y1) // 2

        middle, above = middle_at(WORLD_ART_ZOOM), middle_at(WORLD_ART_ZOOM + 1)
        higher = bool(self.tile_body(http, found.continent, found.floor, WORLD_ART_ZOOM + 1, above))
        bodies = {int(floor): self.tile_body(http, found.continent, floor, WORLD_ART_ZOOM, middle) for floor in floors}
        digests = {floor: hashlib.sha256(body).hexdigest() for floor, body in bodies.items() if body}
        same = bool(bodies) and len(digests) == len(bodies) and len(set(digests.values())) == 1
        first = next(iter(bodies.values()), b"")
        return {"zoom": WORLD_ART_ZOOM, "tile": list(middle), "above": list(above), "floors": [int(f) for f in floors],
                "bytes": len(first), "sha256": next(iter(digests.values()), ""),
                "same_on_every_floor": same, "zoom_above_answers": higher,
                "world_art": same and not higher}

    def world_art_member(self, http: HttpClient, found: Any, map_id: int, name: str, floors: dict[int, list[int]],
                         kept: dict[str, dict[str, Any]], before: dict[str, Any] | None, staging: Path,
                         log: Any) -> dict[str, Any] | None:
        """One member, looked at again: still world art, its picture on the wiki, and its fit."""
        from . import map_fit

        if found is None:
            log.info("maps without tiles: %s", fields(world_art=name, map=map_id, said="not in the map data on "
                                                      "this machine, so not looked at"))
            return dict(before) if before else None
        tiles = self.world_art_tiles(http, found, floors.get(int(map_id)) or [int(found.floor)])
        if not tiles["world_art"]:
            log.info("maps without tiles: %s", fields(
                world_art=name, map=map_id, said="left the world-art list: the tile service draws it now "
                f"(zoom {WORLD_ART_ZOOM + 1} answers: {tiles['zoom_above_answers']}; the middle tile the same "
                f"on every floor: {tiles['same_on_every_floor']})"))
            return None
        row: dict[str, Any] = {
            "map_id": int(found.id), "name": found.name, "region": found.region,
            "continent": int(found.continent), "floor": int(found.floor), "list": WORLD_ART,
            "rect": [list(found.continent_rect[0]), list(found.continent_rect[1])],
            "why": (f"the tile service draws only the world-map art here: zoom {WORLD_ART_ZOOM + 1} answers "
                    f"nothing, and the middle tile at zoom {WORLD_ART_ZOOM} ({tiles['tile'][0]}/{tiles['tile'][1]}, "
                    f"{tiles['bytes']:,} bytes) is the same bytes on floors "
                    f"{', '.join(str(f) for f in tiles['floors'])}"),
            "tiles": tiles, "source": "a known fact (block 34), re-checked against the tile service",
            "confidence": self.confidence, "ground": False}
        fresh: dict[str, dict[str, Any]] = {}
        row.update(self.picture_of(http, found.name, fresh))
        if not row.get("picture_file"):
            row["fit"] = {"passed": False, "why": "the wiki has no picture of this map"}
            log.info("maps without tiles: %s", fields(world_art=name, map=map_id, said="no picture on the wiki: "
                                                      "it keeps drawing its tiles"))
            return row
        kept.update(fresh)
        if before and before.get("picture_sha256") and before.get("picture_sha256") != row.get("picture_sha256"):
            log.info("maps without tiles: %s", fields(world_art=name, map=map_id, said="a new picture on the wiki",
                                                      was=str(before.get("picture_sha256"))[:12],
                                                      now=str(row.get("picture_sha256"))[:12]))
        waypoints = [{"name": p.get("name", ""), "id": p.get("id"), "x": float(p["x"]), "y": float(p["y"])}
                     for p in found.payload().get("places", []) if p.get("kind") == "waypoint"]
        try:
            picture = map_fit.decode(picture_of_row(fresh[row["picture_file"]]), staging / "fit-work")
            fitted = map_fit.fit(picture, found.continent_rect, waypoints)
        except map_fit.FitError as exc:
            fitted = {"passed": False, "why": str(exc), "way": map_fit.WAY}
        row["fit"] = fitted
        row["ground"] = bool(fitted.get("passed"))
        if row["ground"]:
            log.info("maps without tiles: %s", fields(
                world_art=name, map=map_id, said=f"fitted to its {len(waypoints)} waypoints",
                scale_x=fitted["scale_x"], scale_y=fitted["scale_y"], offset_x=fitted["offset_x"],
                offset_y=fitted["offset_y"], worst_px=fitted["worst"]))
        else:
            log.info("maps without tiles: %s", fields(world_art=name, map=map_id,
                                                      said=f"the fit failed: {fitted.get('why')}: it keeps "
                                                           f"drawing its tiles"))
        return row

    def candidates(self, http: HttpClient, maps: dict[int, Any], floors: dict[int, list[int]],
                   seen_before: Any, log: Any) -> list[dict[str, Any]]:
        """Maps new since the last look whose middle tile at the world art's zoom is the same bytes on every
        floor, with nothing above it: LOGGED for the design chat, never put on the list."""
        if not isinstance(seen_before, list):
            log.info("maps without tiles: %s", fields(said="no earlier list of maps on this copy, so no new map "
                                                      "was looked at for the world-art list this time"))
            return []
        new = sorted(set(int(i) for i in maps) - {int(i) for i in seen_before})
        said = []
        for map_id in new[:CANDIDATES_AT_MOST]:
            if map_id in WORLD_ART_MAPS:
                continue
            found = maps[map_id]
            tiles = self.world_art_tiles(http, found, floors.get(map_id) or [int(found.floor)])
            if tiles["world_art"]:
                said.append({"map_id": map_id, "name": found.name, "tile": tiles["tile"], "sha256": tiles["sha256"]})
                log.info("maps without tiles: %s", fields(
                    candidate=found.name, map=map_id, said=f"its middle tile at zoom {WORLD_ART_ZOOM} is the same "
                    "bytes on every floor and nothing answers above it - for the design chat; not added"))
        log.info("maps without tiles: %s", fields(new_maps=len(new), looked_at=min(len(new), CANDIDATES_AT_MOST),
                                                  candidates=len(said)))
        return said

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
        members = [row for row in rows if row.get("list") == WORLD_ART]
        rows = [row for row in rows if row.get("list") != WORLD_ART]
        from .map_fit import LEAST_WAYPOINTS, WORST_PX

        for row in members:
            fitted = row.get("fit") or {}
            if row.get("ground") and not (fitted.get("passed") and fitted.get("worst") is not None
                                          and float(fitted["worst"]) <= WORST_PX
                                          and len(fitted.get("waypoints") or ()) >= LEAST_WAYPOINTS):
                result.problems.append(f"{row.get('name')} is drawn on its picture without a fit that holds")
        head = read_head(path)
        result.counts = {"maps": len(rows),
                         "with_a_picture": len([r for r in rows if r.get("picture_file")]),
                         "pictures": len(pictures),
                         "checked": int(head.get("checked") or 0),
                         "world_art_checked": int(head.get("world_art_checked") or 0),
                         "world_art": len(members),
                         "grounds": len([m for m in members if m.get("ground")])}
        result.version = f"{len(rows)} maps, {len(members)} world art"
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


def floors_of(reference_dir: str | Path) -> dict[int, list[int]]:
    """Every map's floors, from the API's map list on this machine (api-maps)."""
    found: dict[int, list[int]] = {}
    try:
        text = (Path(reference_dir) / "api-maps" / "maps.jsonl").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return found
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("id") is not None and isinstance(row.get("floors"), list):
            found[int(row["id"])] = [int(f) for f in row["floors"]]
    return found


class WithoutTiles:
    """The list on this machine: which maps to draw a picture for, and which to
    draw on a plain ground with one sentence."""

    def __init__(self, rows: Iterable[dict[str, Any]] = (),
                 pictures: dict[str, dict[str, Any]] | None = None) -> None:
        rows = [dict(row) for row in rows if row.get("map_id")]
        self.rows = {int(row["map_id"]): row for row in rows if row.get("list") != WORLD_ART}
        #: The second list (block 34, section 6): maps whose tiles are the world art.
        self.world_art = {int(row["map_id"]): row for row in rows if row.get("list") == WORLD_ART}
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

    def ground(self, map_id: Any) -> dict[str, Any] | None:
        """A world-art map drawn on its picture: its row, when its fit held and its picture is carried."""
        try:
            row = self.world_art.get(int(map_id))
        except (TypeError, ValueError):
            return None
        if not row or not row.get("ground") or not (row.get("fit") or {}).get("passed"):
            return None
        return row if self.picture(map_id) else None

    def _picture_row(self, map_id: Any) -> dict[str, Any]:
        """The line the picture itself is on, for a map that names one - on either list."""
        row = self.row(map_id)
        if row is None:
            try:
                row = self.world_art.get(int(map_id))
            except (TypeError, ValueError):
                row = None
        row = row or {}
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


__all__ = ["MapsWithoutTilesSource", "WithoutTiles", "NO_PICTURE", "PICTURE_NAMES", "FILENAME", "WORLD_ART",
           "WORLD_ART_MAPS", "WORLD_ART_ZOOM", "NO_TILE_RULES", "floors_of",
           "MOST_BYTES", "a_tile_of", "tile_url", "tile_host", "zooms_to_try", "picture_kind",
           "read_rows", "read_head", "read_pictures", "picture_of_row", "list_path"]
