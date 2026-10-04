"""THE ROUTE (block 44, section 3; THE list item 193; his answers 263, 264, 265, 267, 268; the route facts' parts 2-3).

From his place - the map, x, z, his height, the mount he is on - to the needle's target (an appointment's waypoint,
a marked place, his own target, a saved trail's nearest point): THE CHEAPEST IN SECONDS over the target map's walked
network (:mod:`compass.routes.network`), every kind a leg of its own costed in time (his 263: "why would we leave
out the zip lines, waypoints, etc"):

* ON A FLYING MOUNT (the griffon, the skyscale): ONE air leg, the straight line from him to the target at that mount's
  own speed - never a ground route (block 45, section 1(f); his 289) - a teleport first only as for every way;
* A FOOT OR MOUNT LEG along the known ground at HIS OWN SPEED for the mount he is on (the newest reading's mount):
  on foot 6.77 m/s, skyscale 15.64, skimmer 20.93, roller beetle 30.54, warclaw 16.38 - the steady stretches of his
  own positions (the route facts' part 2.2).  The raptor, springer, jackal, siege turtle and skiff have no row of
  his, and the gate found no speed of theirs on disk: the foot speed, said so (block 44's report); the griffon, a
  flyer with no row of his, the skyscale's measured speed (block 46, (d));
* A ZIPLINE, LAUNCH PAD OR PORTAL LEG along its link at its kind's speed - none in his record and none on disk:
  the foot speed over its length, said so;
* A TELEPORT LEG - 9 s standing still before a jump on the same map, 17 s before a map change (his own record) -
  ONLY WHEN IT SAVES AT LEAST 30 SECONDS over the best way without one (his 267), and only to a waypoint that is
  his: a position of his within 30 m of it (an arrival lands within 3 m), or every waypoint of a map he marked "every
  waypoint here is yours" on the Command Center;
* AN AIR LEG where he stands off the known ground or the target lies off it (his 264 and 268): the straight line
  between its two ends, said at the FOOT speed whatever he rides - never as fast as walking the known ground - and
  weighed double in the search, so a way along the ground wins unless it is more than twice as long (the route
  facts' prototype found the search cut corners through it otherwise).  From him: to any node within 30 m, or to the
  nearest node of every big piece (100 nodes or more) within 300 m - standing on a small piece, the dashed first
  stretch goes to the nearest known ground (his 268 (a)); to the target: from any node within 60 m, or the nearest
  of each big piece within 300 m.  In the middle of a way, A DASHED HOP of up to 50 m between two pieces of the known
  ground (block 45, section 1(g); his 292's 4), weighed the same, so it is taken only where it makes the way shorter
  in time.  The straight line from him to the target only where no way over the known ground exists (he or the
  target off every piece, or their pieces never come within reach): the known ground, where it leads there, is
  always the way (his 264: "never plates pretending to be ground").

THE FEED'S WAY (the shape shared word for word with the add-on's overlay 5): ``way_for_the_feed`` - the legs in travel
order, each cut to its points within 300 m of him (an air leg keeps its two ends; a leg on another map, none), "near"
written [leg, point]: the first leg that starts within 300 m of him and its first near point (block 45, section 1(i);
compass.overlay's shape text says it whole).  None when the target's map has no network: the feed keeps its straight
line.
"""

from __future__ import annotations

import heapq
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from .routes import map_file
from .routes.network import LINK_NAMES, decode

#: His speeds, metres a second, by Mumble's mount number (the route facts' part 2.2: the steady stretches of his own
#: positions since the record has the mount, 23 September).  A mount with no row of his: the foot speed.  Since block
#: 45 (section 1(h); his 292's 5) these are only where the PC has measured none yet: the speeds measured from his own
#: rows as he rides, kept in his state (compass.routes.speeds), are the ones the way is worked out at.
FOOT_MPS = 6.77
MEASURED_MPS = {0: FOOT_MPS, 4: 20.93, 6: 30.54, 7: 16.38, 8: 15.64}
#: Mumble's mount numbers (the wiki's API:MumbleLink page, saved under prompts\combat-hud\sites).
MOUNT_NAMES = {1: "Jackal", 2: "Griffon", 3: "Springer", 4: "Skimmer", 5: "Raptor", 6: "Roller Beetle", 7: "Warclaw",
               8: "Skyscale", 9: "Skiff", 10: "Siege Turtle"}
#: The packs' words for a mount marker, as the feed names it.
MARKER_NAMES = {"raptor": "Raptor", "springer": "Springer", "skimmer": "Skimmer", "jackal": "Jackal",
                "griffon": "Griffon", "roller beetle": "Roller Beetle", "warclaw": "Warclaw", "skyscale": "Skyscale",
                "siege turtle": "Siege Turtle"}
#: A link's speed: none of his rows rode one, and the gate found none on disk - the foot speed over its length.
LINK_MPS = FOOT_MPS
#: A teleport: his standing still before a same-map jump, and before a map change (the route facts' part 2.3).
TELEPORT_S = 9.0
TELEPORT_OTHER_MAP_S = 17.0
#: A teleport wins only when it saves at least this much over the best way without one (his 267).
TELEPORT_SAVES_S = 30.0
#: An air leg weighs double in the search (said at the foot speed).
AIR_WEIGHT = 2.0
#: A dashed hop between two pieces in the middle of a way (block 45, section 1(g); compass.routes.network.hops): an
#: air leg like the two ends' - said at the foot speed, weighed double in the search, so it is taken only where it
#: makes the way shorter in time.  Its kind in a node's neighbours, beside the walked ground (0) and the links.
HOP_KIND = -1
#: Where the air legs may land: any node this near him / the target, or the nearest node of a big piece this near.
FROM_HIM_M = 30.0
TO_TARGET_M = 60.0
BIG_PIECE_NODES = 100
PIECE_REACH_M = 300.0
#: A target this near a node is on it: no air leg at the end.
ON_THE_GROUND_M = 1.0
#: A mount marker this near a node of the way starts a leg there: "swap to <mount> here".
SWAP_AT_M = 3.0
#: The add-on draws within 300 m of him (its REACH_METRES): the feed sends the points of the way within it.
NEAR_STRETCH_M = 300.0
#: The way is worked out again when he moves this far, the target changes or the mount changes (section 3).
MOVED_M = 10.0
#: A waypoint is his once a position of his lies within this of it (compass.routes.network.HIS_WAYPOINT_M).
HIS_WAYPOINT_M = 30.0
#: Standing this near the target he is there (block 45, section 1(c); his 284): the way has no leg, and its line says
#: so - the in-game overlay draws nothing then (overlay 6 writes the same words).
ARRIVED_M = 3.0
YOU_ARE_THERE = "you are there"
#: The mounts that fly - the griffon and the skyscale (Mumble's 2 and 8): on one of them the way is ONE air leg, the
#: straight line from him to the target, at that mount's speed - never a ground route (block 45, section 1(f); his
#: 289: the dashed line in the game).
FLYING_MOUNTS = frozenset({2, 8})
#: A flying mount with no rows of his flies at the other one's measured speed until its own rows measure it (block 46,
#: (d); the block-45 check's T19: the griffon at the foot speed made its 292 m air leg 43 s, and the way a teleport).
OTHER_FLYER = {2: 8, 8: 2}


def speed_of(mount: int | None, speeds: Mapping[int, float] | None = None) -> float:
    """His speed on a mount, metres a second: measured from his own rows as he rides it (``speeds``: the table kept in
    his state, compass.routes.speeds - block 45, section 1(h)); a FLYING mount with no rows yet at the other flyer's
    measured speed - the griffon at the skyscale's, the skyscale at the griffon's (block 46, (d)); a ground mount with
    no rows yet at his measured foot speed.  With none measured on this PC yet: the code's own table, block 44's five
    numbers, by the same rules."""
    table = MEASURED_MPS if speeds is None else speeds
    foot = table.get(0) or FOOT_MPS
    mount = int(mount or 0)
    own = table.get(mount)
    if own:
        return own
    if mount in OTHER_FLYER and table.get(OTHER_FLYER[mount]):
        return table[OTHER_FLYER[mount]]
    return foot


# ---------------------------------------------------------------- one map's network, loaded --

class Network:
    """One map's walked network, ready for a search: each node's neighbours with the metres between them."""

    CELL = 2.0

    def __init__(self, data: bytes) -> None:
        decoded = decode(data)
        self.meta = decoded.meta
        self.map_id = int(decoded.meta["map_id"])
        self.name = str(decoded.meta.get("name") or "")
        self.xs, self.zs, self.ys = decoded.xs, decoded.zs, decoded.ys
        self.kinds, self.pieces = decoded.kinds, decoded.pieces
        n = len(self.xs)
        #: For each node: (neighbour, metres, kind - 0 walked ground, else the link's number).
        self.adjacency: list[list[tuple[int, float, int]]] = [[] for _ in range(n)]
        xs, zs, ys = self.xs, self.zs, self.ys
        for a, b in decoded.edges:
            dy = ys[a] - ys[b]
            metres = math.sqrt((xs[a] - xs[b]) ** 2 + (zs[a] - zs[b]) ** 2 + (dy * dy if dy == dy else 0.0))
            self.adjacency[a].append((b, metres, 0))
            self.adjacency[b].append((a, metres, 0))
        for a, b, kind, both, metres in decoded.links:
            self.adjacency[a].append((b, metres, kind))
            if both:
                self.adjacency[b].append((a, metres, kind))
        # The dashed hops between pieces (block 45, section 1(g)), both ways.
        self.hops = len(decoded.hops)
        for a, b, metres in decoded.hops:
            self.adjacency[a].append((b, metres, HOP_KIND))
            self.adjacency[b].append((a, metres, HOP_KIND))
        self.cells: dict[tuple[int, int], list[int]] = {}
        for i in range(n):
            self.cells.setdefault((math.floor(xs[i] / self.CELL), math.floor(zs[i] / self.CELL)), []).append(i)
        self.piece_size: dict[int, int] = {}
        for p in self.pieces:
            self.piece_size[p] = self.piece_size.get(p, 0) + 1
        self.waypoints: list[dict[str, Any]] = list(decoded.meta.get("waypoints") or [])
        self.saved: list[dict[str, Any]] = list(decoded.meta.get("saved") or [])
        self.markers: dict[tuple[int, int], list[tuple[float, float, float, str]]] = {}
        for x, z, y, mount in decoded.meta.get("markers") or ():
            self.markers.setdefault((math.floor(x / self.CELL), math.floor(z / self.CELL)), []).append(
                (float(x), float(z), float(y), str(mount)))

    def within(self, x: float, z: float, metres: float) -> list[tuple[float, int]]:
        """Every node within ``metres`` across of (x, z): (metres across, node)."""
        reach = int(metres / self.CELL) + 1
        cx, cz = math.floor(x / self.CELL), math.floor(z / self.CELL)
        found = []
        for dx in range(-reach, reach + 1):
            for dz in range(-reach, reach + 1):
                for i in self.cells.get((cx + dx, cz + dz), ()):
                    across = math.hypot(self.xs[i] - x, self.zs[i] - z)
                    if across <= metres:
                        found.append((across, i))
        return found

    def place(self, i: int, y_otherwise: float | None = None) -> tuple[float, float, float]:
        y = self.ys[i]
        if y != y:                                         # a point of his saved trail with no height known
            y = y_otherwise if y_otherwise is not None else 0.0
        return self.xs[i], self.zs[i], y

    def swap_near(self, i: int) -> str | None:
        """The mount of a marker within 3 m of a node: "swap to <mount> here"."""
        x, z, y = self.xs[i], self.zs[i], self.ys[i]
        cx, cz = math.floor(x / self.CELL), math.floor(z / self.CELL)
        best = None
        for dx in (-2, -1, 0, 1, 2):
            for dz in (-2, -1, 0, 1, 2):
                for mx, mz, my, mount in self.markers.get((cx + dx, cz + dz), ()):
                    far = math.hypot(mx - x, mz - z)
                    if far <= SWAP_AT_M and (y != y or abs(my - y) <= 4.0) and (best is None or far < best[0]):
                        best = (far, mount)
        return MARKER_NAMES.get(best[1], best[1].title()) if best is not None else None


class Networks:
    """The maps' networks as the reference holds them, a few kept loaded (a map is loaded once, at its first way)."""

    KEEP = 3

    def __init__(self, reference_dir: str | Path) -> None:
        self.reference_dir = Path(reference_dir)
        self._kept: OrderedDict[int, tuple[tuple[int, int], Network]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, map_id: int | None) -> Network | None:
        if map_id is None:
            return None
        path = map_file(self.reference_dir, int(map_id))
        try:
            st = path.stat()
        except OSError:
            return None
        stamp = (st.st_mtime_ns, st.st_size)
        with self._lock:
            held = self._kept.get(int(map_id))
            if held is not None and held[0] == stamp:
                self._kept.move_to_end(int(map_id))
                return held[1]
        try:
            network = Network(path.read_bytes())
        except (OSError, ValueError):
            return None
        with self._lock:
            self._kept[int(map_id)] = (stamp, network)
            while len(self._kept) > self.KEEP:
                self._kept.popitem(last=False)
        return network


# ---------------------------------------------------------------- the way --

@dataclass
class Leg:
    kind: str                                   # foot | mount | zipline | launch | portal | teleport | air
    metres: float = 0.0
    seconds: float = 0.0
    points: list[tuple[float, float, float]] = field(default_factory=list)      # (x, z, y)
    mount: str = ""
    waypoint: str = ""
    waypoint_at: tuple[float, float, float] | None = None
    swap: str = ""
    on_another_map: bool = False


@dataclass
class Way:
    to: str
    legs: list[Leg]
    #: How long the search took (the truth's "time per question").
    searched_s: float = 0.0
    #: The best way without a teleport, in seconds, when a teleport was weighed (his 267's rule, for the truth).
    without_teleport_s: float | None = None

    @property
    def seconds(self) -> float:
        return sum(leg.seconds for leg in self.legs)

    @property
    def metres(self) -> float:
        return sum(leg.metres for leg in self.legs)


_START, _GOAL = -1, -2
_LINK_KIND = {"zipline": "zipline", "launch pad": "launch", "portal": "portal"}


def _search(network: Network, starts: Sequence[tuple[int, float, Any]], goals: Mapping[int, tuple[float, Any]],
            speed: float, direct: tuple[float, Any] | None = None,
            hops: bool = True, foot: float = FOOT_MPS) -> tuple[float, list[int], dict[int, Any]] | None:
    """Dijkstra from a made start (its edges ``starts``: node, cost, how) to a made goal (``goals``: node -> cost,
    how), over the walked ground at ``speed``, the links at the foot speed and - ``hops`` - the dashed hops between
    pieces (``foot``: his own measured, block 45 section 1(h)); ``direct``: the start's own edge to the goal (the
    straight line).  Returns (cost, the path's nodes, how each was reached)."""
    dist: dict[int, float] = {_START: 0.0}
    previous: dict[int, int] = {}
    how: dict[int, Any] = {}
    heap: list[tuple[float, int]] = [(0.0, _START)]
    done: set[int] = set()
    adjacency = network.adjacency
    while heap:
        d, u = heapq.heappop(heap)
        if u in done:
            continue
        done.add(u)
        if u == _GOAL:
            break
        if u == _START:
            edges = [(v, c, k) for v, c, k in starts]
            if direct is not None:
                edges.append((_GOAL, direct[0], direct[1]))
        else:
            edges = []
            if u in goals:
                edges.append((_GOAL, goals[u][0], goals[u][1]))
            for v, metres, kind in adjacency[u]:
                if kind == 0:
                    edges.append((v, metres / speed, kind))
                elif kind == HOP_KIND:
                    if hops:
                        edges.append((v, metres / foot * AIR_WEIGHT, kind))
                else:
                    edges.append((v, metres / foot, kind))
        for v, cost, kind in edges:
            nd = d + cost
            if nd < dist.get(v, math.inf):
                dist[v] = nd
                previous[v] = u
                how[v] = kind
                heapq.heappush(heap, (nd, v))
    if _GOAL not in dist:
        return None
    path = [_GOAL]
    while path[-1] != _START:
        path.append(previous[path[-1]])
    path.reverse()
    return dist[_GOAL], path, how


def _ends(network: Network, x: float, z: float, y: float | None, near: float) -> list[tuple[float, int]]:
    """Where an air leg from (x, z, y) may land: every node within ``near``, and the nearest node of every big piece
    within 300 m - as (metres in 3D, node)."""
    found: dict[int, float] = {}
    nearest_of_piece: dict[int, tuple[float, int]] = {}
    for across, i in network.within(x, z, PIECE_REACH_M):
        dy = (network.ys[i] - y) if (y is not None and network.ys[i] == network.ys[i]) else 0.0
        metres = math.hypot(across, dy)
        if across <= near:
            found[i] = metres
        piece = network.pieces[i]
        if network.piece_size.get(piece, 0) >= BIG_PIECE_NODES:
            held = nearest_of_piece.get(piece)
            if held is None or metres < held[0]:
                nearest_of_piece[piece] = (metres, i)
    for metres, i in nearest_of_piece.values():
        found.setdefault(i, metres)
    return [(metres, i) for i, metres in found.items()]


def off_the_known_ground(network: Network, place: tuple[float, float, float | None]) -> bool:
    """Whether a place lies off every piece of the known ground: no node within 60 m of it and no big piece within
    300 m - a way to it ends with the straight line through the air (block 44, section 4's sentence)."""
    x, z, y = place
    return not _ends(network, x, z, y, TO_TARGET_M)


def arrived(here: tuple[float, float, float | None], target: tuple[float, float, float | None]) -> bool:
    """Whether he stands on the target: within 3 m of it - in three dimensions where both heights are known (on a
    roof 10 m above a waypoint he is not there yet)."""
    across = math.hypot(target[0] - here[0], target[1] - here[1])
    if here[2] is None or target[2] is None:
        return across <= ARRIVED_M
    return math.hypot(across, target[2] - here[2]) <= ARRIVED_M


def his_waypoints(network: Network, *, every: bool = False,
                  near_him: Callable[[float, float], bool] | None = None) -> list[dict[str, Any]]:
    """The map's waypoints that are his: reached by his positions when the network was built, or since (the
    window's own reading, ``near_him``), or every one on a map he marked "every waypoint here is yours"."""
    mine = []
    for wp in network.waypoints:
        if wp.get("node") is None:
            continue
        if every or wp.get("his") or (near_him is not None and near_him(float(wp["x"]), float(wp["z"]))):
            mine.append(wp)
    return mine


def find_way(network: Network, here: tuple[float, float, float] | None, target: tuple[float, float, float | None],
             *, to: str, mount: int | None = 0, waypoints: Sequence[Mapping[str, Any]] = (),
             another_map: bool = False, speeds: Mapping[int, float] | None = None) -> Way | None:
    """The cheapest way in seconds to ``target`` (x, z, y) on ``network``'s map from ``here`` (x, z, y) on the same
    map - or, ``another_map``, from another map: a teleport to one of ``waypoints`` (his, on the target's map) first.
    ``waypoints``: the map's waypoints that are his; ``speeds``: his speeds measured as he rides (``speed_of``).  None
    when no way exists (another map and no waypoint of his)."""
    import time

    started = time.perf_counter()
    if not another_map and here is not None and arrived(here, target):
        # He stands on it (block 45, section 1(c); his 284): a way of no leg - its line says "you are there", and the
        # in-game overlay draws nothing.
        return Way(to=to, legs=[], searched_s=time.perf_counter() - started)
    if int(mount or 0) in FLYING_MOUNTS:
        return _flying(network, here, target, to=to, mount=int(mount), waypoints=waypoints, another_map=another_map,
                       started=started, speeds=speeds)
    speed, foot = speed_of(mount, speeds), speed_of(0, speeds)
    tx, tz, ty = target
    # The target's end: from any node within 60 m, or the nearest of each big piece, an air leg (weighed double).
    goals: dict[int, tuple[float, Any]] = {}
    for metres, i in _ends(network, tx, tz, ty, TO_TARGET_M):
        goals[i] = (metres / foot * AIR_WEIGHT if metres > ON_THE_GROUND_M else 0.0, ("air end", metres))
    teleport_s = TELEPORT_OTHER_MAP_S if another_map else TELEPORT_S
    jumps = [(int(wp["node"]), teleport_s, ("teleport", wp)) for wp in waypoints]
    best_walk = None
    if not another_map and here is not None:
        hx, hz, hy = here
        starts = [(i, metres / foot * AIR_WEIGHT if metres > ON_THE_GROUND_M else 0.0, ("air start", metres))
                  for metres, i in _ends(network, hx, hz, hy, FROM_HIM_M)]
        straight = math.dist((hx, hz, hy if hy is not None else 0.0), (tx, tz, ty if ty is not None else hy or 0.0))
        best_walk = _search(network, starts, goals, speed, foot=foot)
        if best_walk is not None and any(best_walk[2].get(node) == HOP_KIND for node in best_walk[1]) \
                and _search(network, starts, goals, speed, hops=False, foot=foot) is None \
                and straight / foot * AIR_WEIGHT < best_walk[0]:
            # A way that crosses between pieces by a dashed hop (block 45, section 1(g)) is taken only where it is
            # shorter in time than the two ends' rule gives - here the straight line, its air weighed double as every
            # dashed stretch is in the search.
            best_walk = None
        if best_walk is None:
            # No way over the known ground from where he stands to where the target lies (he or the target off
            # every piece, or their pieces never meet): the straight line between the two (his 264) - never while
            # the known ground leads there, "never plates pretending to be ground", nor a line pretending to be one.
            best_walk = _search(network, [], {}, speed, direct=(straight / foot, ("air direct", straight)),
                                foot=foot)
    best_jump = _search(network, jumps, goals, speed, foot=foot) if jumps else None
    walk = _legs(network, best_walk, here, target, speed, mount, foot=foot) if best_walk is not None else None
    jump = _legs(network, best_jump, here, target, speed, mount, another_map=another_map, foot=foot) \
        if best_jump is not None else None
    chosen = walk
    if jump is not None and (walk is None or sum(l.seconds for l in walk) - sum(l.seconds for l in jump)
                             >= TELEPORT_SAVES_S):
        chosen = jump
    if chosen is None:
        return None
    way = Way(to=to, legs=chosen, searched_s=time.perf_counter() - started,
              without_teleport_s=sum(l.seconds for l in walk) if walk is not None and jump is not None else None)
    return way


def _flying(network: Network, here: tuple[float, float, float] | None, target: tuple[float, float, float | None], *,
            to: str, mount: int, waypoints: Sequence[Mapping[str, Any]], another_map: bool,
            started: float, speeds: Mapping[int, float] | None = None) -> Way | None:
    """On a flying mount (block 45, section 1(f); his 289): ONE air leg, the straight line from him to the target at
    the mount's own speed - never the ground.  A teleport first only as for every way: from another map, or where it
    saves 30 seconds or more (his 267) - then the one air leg from the waypoint."""
    import time

    fly = speed_of(mount, speeds)
    tx, tz, ty = target

    def air_to_it(start: tuple[float, float, float]) -> list[Leg]:
        end = (tx, tz, ty if ty is not None else start[2])
        metres = math.dist(start, end)
        return [Leg("air", metres, metres / fly, [start, end], on_another_map=another_map)] \
            if metres > ON_THE_GROUND_M else []

    flown = None
    if not another_map and here is not None:
        flown = air_to_it((here[0], here[1], here[2] if here[2] is not None else (ty if ty is not None else 0.0)))
    teleport_s = TELEPORT_OTHER_MAP_S if another_map else TELEPORT_S
    jump = None
    for wp in waypoints:
        at = network.place(int(wp["node"]), here[2] if here is not None else None)
        legs = [Leg("teleport", 0.0, teleport_s, waypoint=f"{wp.get('name')} {wp.get('link')}".strip(), waypoint_at=at,
                    on_another_map=another_map)] + air_to_it(at)
        if jump is None or sum(leg.seconds for leg in legs) < sum(leg.seconds for leg in jump):
            jump = legs
    chosen = flown
    if jump is not None and (flown is None or sum(leg.seconds for leg in flown) - sum(leg.seconds for leg in jump)
                             >= TELEPORT_SAVES_S):
        chosen = jump
    if chosen is None:
        return None
    return Way(to=to, legs=chosen, searched_s=time.perf_counter() - started,
               without_teleport_s=sum(leg.seconds for leg in flown) if flown is not None and jump is not None else None)


def _legs(network: Network, found: tuple[float, list[int], dict[int, Any]], here: Any, target: Any, speed: float,
          mount: int | None, *, another_map: bool = False, foot: float = FOOT_MPS) -> list[Leg]:
    """The legs of a search's path, in travel order: an air or teleport start, the ground in runs of one kind (a new
    leg where a mount marker stands), the links, an air end."""
    _, path, how = found
    hy = here[2] if here is not None else None
    walk_kind = "mount" if mount else "foot"
    walk_mount = MOUNT_NAMES.get(int(mount or 0), "") if mount else ""
    legs: list[Leg] = []
    #: The marker a ground leg began at, so the nodes around one marker start one leg, not one each.
    marker_here = ""
    for a, b in zip(path, path[1:]):
        kind = how[b]
        if a == _START and isinstance(kind, tuple) and kind[0] == "teleport":
            wp = kind[1]
            legs.append(Leg("teleport", 0.0, TELEPORT_OTHER_MAP_S if another_map else TELEPORT_S,
                            waypoint=f"{wp.get('name')} {wp.get('link')}".strip(), waypoint_at=network.place(b, hy),
                            on_another_map=another_map))
            continue
        if isinstance(kind, tuple):                       # an air leg: from him, to the target, or the straight line
            metres = float(kind[1])
            start = (here[0], here[1], here[2] if here[2] is not None else 0.0) if a == _START else network.place(a, hy)
            end = (target[0], target[1], target[2] if target[2] is not None else start[2]) if b == _GOAL \
                else network.place(b, hy)
            if metres > ON_THE_GROUND_M:
                legs.append(Leg("air", metres, metres / foot, [start, end], on_another_map=another_map))
            continue
        p, q = network.place(a, hy), network.place(b, hy)
        metres = math.dist(p, q)
        if kind == HOP_KIND:
            # A dashed hop between two pieces (block 45, section 1(g)): an air leg of its two ends, at the foot speed.
            legs.append(Leg("air", metres, metres / foot, [p, q], on_another_map=another_map))
            marker_here = ""
            continue
        last = legs[-1] if legs else None
        if kind == 0:
            leg_kind, seconds = walk_kind, metres / speed
            swap = network.swap_near(a) or ""
            # A new ground leg where the kind changes, or where a mount marker stands that this leg did not begin at.
            new_leg = last is None or last.kind != leg_kind or (swap and swap != marker_here)
            marker_here = swap if swap else (marker_here if last is not None and last.kind == leg_kind else "")
        else:
            leg_kind, seconds = _LINK_KIND.get(LINK_NAMES.get(kind, ""), "portal"), metres / foot
            swap, new_leg, marker_here = "", True, ""
        if new_leg:
            legs.append(Leg(leg_kind, 0.0, 0.0, [p], mount=walk_mount if leg_kind == "mount" else "", swap=swap,
                            on_another_map=another_map))
            last = legs[-1]
        last.points.append(q)
        last.metres += metres
        last.seconds += seconds
    return legs


# ---------------------------------------------------------------- the feed's shape --

def way_for_the_feed(way: Way, here: tuple[float, float, float] | None) -> dict[str, Any]:
    """The feed's "way" (the shape shared with the add-on's overlay 5, word for word): every leg in travel order, its
    points cut to those within 300 m of him (an air leg keeps its two ends; a leg on another map, none).  "near" is
    written [leg, point]: the first leg that STARTS within 300 m of him - a teleport starts where the way stands, his
    feet when it comes first, so the add-on finds its words from there - and the index of its first near point among
    the points sent (0: the cut leaves no far point before it)."""
    legs: list[dict[str, Any]] = []
    near = None
    #: Where the way stands before each leg, on his map: him first; nowhere once a teleport has left his map.
    standing: tuple[float, float, float] | None = here
    for index, leg in enumerate(way.legs):
        said: dict[str, Any] = {"kind": leg.kind}
        if leg.kind == "mount":
            said["mount"] = leg.mount
        if leg.kind == "teleport":
            said["waypoint"] = leg.waypoint
            said["waypoint_at"] = [round(v, 2) for v in leg.waypoint_at] if leg.waypoint_at else None
        said["metres"] = whole(leg.metres)
        said["seconds"] = whole(leg.seconds)
        points: list[list[float]] = []
        if leg.kind != "teleport" and not leg.on_another_map:
            for x, z, y in leg.points:
                if leg.kind == "air" or here is None or math.hypot(x - here[0], z - here[1]) <= NEAR_STRETCH_M:
                    points.append([round(x, 2), round(z, 2), round(y, 2)])
        start = standing if (leg.kind == "teleport" or not leg.points) else \
            (None if leg.on_another_map else leg.points[0])
        if near is None and here is not None and start is not None \
                and math.hypot(start[0] - here[0], start[1] - here[1]) <= NEAR_STRETCH_M:
            near = [index, 0]
        if leg.kind == "teleport":
            standing = None if leg.on_another_map else leg.waypoint_at
        elif leg.points:
            standing = None if leg.on_another_map else leg.points[-1]
        said["points"] = points
        if leg.swap:
            said["swap"] = leg.swap
        legs.append(said)
    return {"to": way.to, "seconds": whole(way.seconds), "metres": whole(way.metres), "legs": legs,
            "near": near}


def whole(number: float) -> int:
    """A number to the nearest whole one, a half away from nought - C++'s llround, so a line the add-on writes
    from the same numbers reads the same (Python's round takes a half to the even number)."""
    return int(math.floor(number + 0.5)) if number >= 0 else -int(math.floor(-number + 0.5))


def leg_words(leg: Mapping[str, Any]) -> str:
    """A leg as the way's line says it - the add-on's own words (overlay 5's words.cpp leg_words, word for word)."""
    metres = whole(float(leg.get("metres") or 0))
    said = f"{metres} m " if metres >= 1 else ""
    kind = str(leg.get("kind") or "foot")
    if kind == "mount":
        return said + "on " + (str(leg.get("mount") or "") or "a mount")
    if kind == "zipline":
        return said + "by zipline"
    if kind == "launch":
        return said + "by launch pad"
    if kind == "portal":
        return "through a portal"
    if kind == "teleport":
        return "teleport to " + (waypoint_name(leg.get("waypoint")) or "a waypoint")
    if kind == "air":
        return said + "in the air"
    return said + "on foot"


def waypoint_name(waypoint: Any) -> str:
    """A teleport leg's waypoint as its name: "<name> [&code]" cut at its LAST " [&", and only when it ends with "]" -
    the add-on's own cut (words.cpp read_way), so a name the two read differently never shows (the check of block 44,
    T49)."""
    text = str(waypoint or "")
    cut = text.rfind(" [&")
    return text[:cut] if cut != -1 and text.endswith("]") else text


def said_legs(legs: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any] | str]:
    """The way's legs as its line says them (block 45, section 1(j); his 292's 7): two legs of the same kind in a row
    - and on a mount, the same mount - are one, their metres added; a swap marker at a leg's start is named before it
    ("swap to Griffon") and keeps the legs apart, but never a swap to the mount he already rides.  A teleport is never
    joined.  Each item a leg (a dict) or the swap's words."""
    said: list[Mapping[str, Any] | str] = []
    last: dict[str, Any] | None = None
    for leg in legs:
        kind = str(leg.get("kind") or "foot")
        mount = str(leg.get("mount") or "")
        swap = str(leg.get("swap") or "")
        if swap and kind == "mount" and swap.strip().lower() == mount.strip().lower():
            swap = ""
        if swap:
            said.append(f"swap to {swap}")
            last = None
        elif last is not None and kind != "teleport" and kind == last["kind"] and mount == last.get("mount", ""):
            last["metres"] = float(last.get("metres") or 0) + float(leg.get("metres") or 0)
            continue
        last = dict(leg, kind=kind)
        said.append(last)
    return said


#: THE SIXTH RULE OF THE WAY'S LINE - THE FOLD (block 46, (f); the block-45 report's Finding 5: Journeykin Outpost's
#: line ran to twelve pieces): a piece whose whole metres are under this, between two pieces of one kind, is folded.
FOLD_UNDER_M = 10
#: The pieces of a kind RULE 6 never folds and never folds across (a swap piece, words, neither): a teleport (block 46,
#: (f)); a portal, a zipline, a launch pad (block 47, (d); his 308 - the game draws each, so the line says each:
#: "100 m on foot, then through a portal, then 50 m on foot" read "155 m on foot").
NEVER_FOLDED = frozenset({"teleport", "portal", "zipline", "launch"})


def folded(said: Iterable[Mapping[str, Any] | str]) -> list[Mapping[str, Any] | str]:
    """RULE 6, IN THE LINE'S WORDS ONLY (the feed's legs stay as they are: the game draws every hop): after rules 1 to 4
    have made the pieces (``said_legs``), a piece whose whole metres are under 10 that stands BETWEEN two pieces of one
    kind (and, on a mount, one mount) is folded into them: the three become one piece with their metres added; from
    the start of the line, the first such piece each time, again until none is left; a piece under 10 m at the start or
    at the end of the way, or between two pieces of different kinds, stays as it is; a teleport piece, a swap piece, a
    portal piece, a zipline piece and a launch pad piece are never folded and nothing folds across them; the line's
    seconds are the way's, unchanged."""
    pieces = list(said)

    def leg(item: Any) -> bool:
        return not isinstance(item, str) and str(item.get("kind") or "foot") not in NEVER_FOLDED

    def metres(item: Any) -> float:
        return float(item.get("metres") or 0)

    while True:
        for i in range(1, len(pieces) - 1):
            before, piece, after = pieces[i - 1], pieces[i], pieces[i + 1]
            if not (leg(before) and leg(piece) and leg(after)) or whole(metres(piece)) >= FOLD_UNDER_M:
                continue
            if before["kind"] != after["kind"] or str(before.get("mount") or "") != str(after.get("mount") or ""):
                continue
            pieces[i - 1:i + 2] = [dict(before, metres=metres(before) + metres(piece) + metres(after))]
            break
        else:
            return pieces


def way_words(way: Mapping[str, Any] | None) -> str:
    """"the way: 323 m, about 50 s - 17 m in the air, then 305 m on foot" - the way's line, the add-on's words leg by
    leg (overlay 5's words.cpp way_line, word for word), its legs as ``said_legs`` says them: "... then 171 m on foot,
    then swap to Griffon, then 1115 m on foot" (block 45, section 1(j); overlay 6 gives the add-on the same), and a
    piece under 10 m between two of one kind folded into them (``folded``; block 46, (f); overlay 7 gives the add-on
    the same) - never a portal, a zipline or a launch pad (block 47, (d); overlay 8 the same).  "you are there" for a
    way of no leg (section 1(c)).

    RULE 7 - when the way's whole metres are 0 (every piece a teleport, or nothing to walk), the line opens
    "the way: about <s> s - " without the metres; otherwise "the way: <m> m, about <s> s - " as today.
    (Block 48, (e); the design chat's 331 - his screenshot's "the way: 0 m, about 17 s - teleport to Harvest Den
    Waypoint"; overlay 9 builds the same into the add-on's way_line.)"""
    if not way:
        return ""
    if not way.get("legs"):
        # A way of no leg: he stands on the target (block 45, section 1(c)).
        return YOU_ARE_THERE
    seconds = max(0, int(way.get("seconds") or 0))
    about = f"about {seconds} s" if seconds < 60 else f"about {whole(seconds / 60.0)} min"
    metres = int(way.get("metres") or 0)
    opens = f"the way: {metres} m, {about} - " if metres else f"the way: {about} - "
    return opens + ", then ".join(item if isinstance(item, str) else leg_words(item)
                                  for item in folded(said_legs(way.get("legs") or ())))


__all__ = ["FOOT_MPS", "MEASURED_MPS", "MOUNT_NAMES", "MARKER_NAMES", "LINK_MPS", "TELEPORT_S", "TELEPORT_OTHER_MAP_S",
           "TELEPORT_SAVES_S", "AIR_WEIGHT", "HOP_KIND", "FROM_HIM_M", "TO_TARGET_M", "BIG_PIECE_NODES", "PIECE_REACH_M",
           "SWAP_AT_M", "NEAR_STRETCH_M", "MOVED_M", "HIS_WAYPOINT_M", "ARRIVED_M", "YOU_ARE_THERE", "FLYING_MOUNTS",
           "OTHER_FLYER", "speed_of", "Network", "Networks", "Leg", "Way", "find_way", "arrived", "his_waypoints",
           "off_the_known_ground", "way_for_the_feed", "whole", "leg_words", "waypoint_name", "said_legs",
           "FOLD_UNDER_M", "NEVER_FOLDED", "folded", "way_words"]
