"""ONE WALKED NETWORK PER MAP (block 44, section 2(c); his 262, 263, 266, 268; the route facts' part 3).

Built by the refresh job after the packs are read, one compact file a map, ``reference\\routes\\<map id>.bin``:

* NODES of 2 m: every point of every GROUND trail (foot and mount races - every ground line serves every ground
  mount, his 266: the kind decides the speed, never a filter) filled in every metre; a node keeps its own height, and
  one 2 m square holds a node per 4 m of height, so a bridge over a road and the road are two nodes.  The trail's
  own steps are trusted (a stair, a jump down); a step longer than 5 m inside a section is not walked ground (a cut,
  a drawn gap, a teleport) and is not joined;
* HIS OWN ON-FOOT ROWS (the positions record) joined the same way: two rows of one character on one map at most 3 s
  and 25 m apart, both on foot - mount 0 since 23 September; before that the record has no mount - and every step at
  a walking pace (at most 10 m a second over the ground - his on-foot 90th percentile is 9.91 - and at most 2 m a
  second up or down - his on-foot climb stays within -1.06 and +0.74 for 80 % of his seconds): gliding and falling
  read mount 0 in the game's block too (block 45, section 1(e));
* JOINS: neighbouring nodes whose heights are within 2 m are one ground;
* LINKS: a zipline, launch pad or portal section from its first point to its last, one way as drawn - both ways
  when its category says "bidirectional", and a portal always;
* THE WAYPOINTS of the map (the game's map data): a node each, at its ground height (the median of his positions
  within 5 m, else 10 m - block 43's reading - else the nearest trail node's within 10 m), joined to the nearest node
  within 10 m and 6 m of height; each says whether it is HIS - a position of his within 30 m of it (an arrival lands
  within 3 m, so every arrival is within it; the route facts' part 2.4);
* HIS SAVED TRAILS (his 268: "my manual tracks don't need to be joined to anything"): pieces of their own, never
  joined - his points every metre, on his positions' heights where he walked near them;
* THE MOUNT MARKERS kept as "swap to <mount> here" points with their place (his 266: a look, never a filter);
* THE HOPS (block 45, section 1(g); his 292's 4): a dashed hop of up to 50 m between two pieces of the known ground,
  for the middle of a way - the nearest pair of their nodes in each 50 m square where they come that near; his saved
  trails never hop.

THE FILE: ``CWN1`` then zlib of: the meta as JSON (the waypoints, the markers, his saved trails, the counts) and the
arrays - the nodes' places to the decimetre (each the difference from the one before), their kinds and pieces, the
walked edges and the links, and last the hops (an older reader stops before them).  Read by :mod:`compass.route` on
the PC he plays on, from its copy of the reference mirror.
"""

from __future__ import annotations

import json
import math
import struct
import sys
import zlib
from array import array
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

#: The network's grain: a node per 2 m square (the add-on draws a plate every 2 m).
CELL_M = 2.0
#: One square holds a node per 4 m of height: a bridge and the road under it are two nodes.
LEVEL_M = 4.0
#: Neighbouring nodes within 2 m of height are one ground.
JOIN_DH_M = 2.0
#: A step longer than this inside a trail's section is not walked ground.
MAX_STEP_M = 5.0
#: His rows joined into lines: at most 3 s and 25 m apart (the route facts' prototype).
ROW_GAP_S = 3.0
ROW_STEP_M = 25.0
#: A step of his rows counts as walking only within these (his own on-foot numbers) - mount 0 or no mount at all.
WALKING_MPS = 10.0
WALKING_CLIMB_MPS = 2.0
#: A waypoint joins the nearest node within 10 m across and 6 m of height.
WAYPOINT_JOIN_M = 10.0
WAYPOINT_JOIN_DH_M = 6.0
#: A waypoint is his once a position of his lies within 30 m of it (the design's number; the game's own reach is
#: not on disk - the route facts' part 2.4).
HIS_WAYPOINT_M = 30.0
#: The ground height of a point from his positions: within 5 m, else 10 m (block 43's reading, compass.maps.ground).
NEAR_M = (5.0, 10.0)

#: A dashed HOP between two pieces of the known ground, for the middle of a way (block 45, section 1(g); his 292's
#: 4): up to 50 m in three dimensions, between the nearest nodes of two pieces - one hop for each two pieces in each
#: 50 m square; never into or out of his saved trails (his 268).  Found from one node of each piece in each 10 m
#: square, the nearest pair then looked for among the two squares' nodes.
HOP_M = 50.0
HOP_SQUARE_M = 10.0
HOP_REGION_M = 50.0

#: A node's kind, as bits: what made it.
PACK, TRACK, SAVED, WAYPOINT, LINK = 1, 2, 4, 8, 16
#: A link's kind, by number in the file.
LINK_NUMBERS = {"zipline": 1, "launch pad": 2, "portal": 3}
LINK_NAMES = {number: name for name, number in LINK_NUMBERS.items()}

MAGIC = b"CWN1"
FORMAT_VERSION = 1


@dataclass
class Built:
    """One map's network, made: its nodes, edges and links, and the meta its file carries."""

    map_id: int
    name: str = ""
    xs: list[float] = field(default_factory=list)
    ys: list[float] = field(default_factory=list)
    zs: list[float] = field(default_factory=list)
    kinds: list[int] = field(default_factory=list)
    edges: set[tuple[int, int]] = field(default_factory=set)
    links: list[tuple[int, int, int, float, bool]] = field(default_factory=list)
    waypoints: list[dict[str, Any]] = field(default_factory=list)
    markers: list[list[Any]] = field(default_factory=list)
    saved: list[dict[str, Any]] = field(default_factory=list)
    pieces: list[int] = field(default_factory=list)
    #: The dashed hops between pieces (block 45, section 1(g)): (node, node, metres).
    hops: list[tuple[int, int, float]] = field(default_factory=list)
    counts: dict[str, Any] = field(default_factory=dict)


class Builder:
    """The nodes of one map, keyed by their 2 m square and their 4 m band of height."""

    def __init__(self, map_id: int, name: str = "") -> None:
        self.built = Built(int(map_id), name)
        self._key: dict[tuple[int, int, int], int] = {}

    # -- nodes and lines --------------------------------------------------------------------------------------

    def node(self, x: float, y: float, z: float, kind: int) -> int:
        b = self.built
        key = (math.floor(x / CELL_M), math.floor(z / CELL_M), math.floor(y / LEVEL_M))
        found = self._key.get(key)
        if found is None:
            # A height just across a band's edge belongs to the neighbouring band's node.
            for band in (key[2] - 1, key[2] + 1):
                other = self._key.get((key[0], key[1], band))
                if other is not None and abs(b.ys[other] - y) <= LEVEL_M / 2:
                    found = other
                    break
        if found is None:
            found = len(b.xs)
            self._key[key] = found
            b.xs.append(x)
            b.ys.append(y)
            b.zs.append(z)
            b.kinds.append(0)
        b.kinds[found] |= kind
        return found

    def _edge(self, a: int, c: int) -> None:
        if a != c:
            self.built.edges.add((a, c) if a < c else (c, a))

    def line(self, points: Sequence[Sequence[float]], kind: int, *, trusted_step: float = MAX_STEP_M) -> int:
        """A walked line (x, y, z) filled every metre: each square it crosses a node, each two in a row an edge; a
        step longer than ``trusted_step`` breaks it.  Returns how many nodes it touched."""
        previous = None
        touched = 0
        for a, c in zip(points, points[1:]):
            step = math.hypot(c[0] - a[0], c[2] - a[2])
            if step > trusted_step:
                previous = None
                continue
            pieces = max(1, int(step / (CELL_M / 2)))
            for k in range(pieces + 1):
                t = k / pieces
                here = self.node(a[0] + (c[0] - a[0]) * t, a[1] + (c[1] - a[1]) * t, a[2] + (c[2] - a[2]) * t, kind)
                if previous is not None and previous != here:
                    self._edge(previous, here)
                previous = here
                touched += 1
        return touched

    def link(self, section: Sequence[Sequence[float]], kind: str, both: bool) -> None:
        if len(section) < 2:
            return
        a, c = section[0], section[-1]
        start = self.node(a[0], a[1], a[2], LINK)
        end = self.node(c[0], c[1], c[2], LINK)
        if start == end:
            return
        metres = sum(math.dist(p, q) for p, q in zip(section, section[1:]))
        self.built.links.append((start, end, LINK_NUMBERS[kind], metres, both))

    def joins(self) -> int:
        """Neighbouring squares' nodes within 2 m of height: one ground."""
        b = self.built
        made = 0
        for (cx, cz, band), i in list(self._key.items()):
            yi = b.ys[i]
            for dx in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for db in (-1, 0, 1):
                        if dx == dz == db == 0:
                            continue
                        j = self._key.get((cx + dx, cz + dz, band + db))
                        if j is None or j == i:
                            continue
                        if abs(b.ys[j] - yi) <= JOIN_DH_M:
                            pair = (i, j) if i < j else (j, i)
                            if pair not in b.edges:
                                b.edges.add(pair)
                                made += 1
        return made

    # -- the nearest node --------------------------------------------------------------------------------------

    def nearest(self, x: float, z: float, y: float | None, within: float, dh: float | None = None) -> int | None:
        b = self.built
        reach = int(within / CELL_M) + 1
        cx, cz = math.floor(x / CELL_M), math.floor(z / CELL_M)
        best: tuple[float, int] | None = None
        for (kx, kz, _), i in self._near_keys(cx, cz, reach):
            across = math.hypot(b.xs[i] - x, b.zs[i] - z)
            if across > within:
                continue
            if y is not None and dh is not None and abs(b.ys[i] - y) > dh:
                continue
            far = math.hypot(across, (b.ys[i] - y) if y is not None else 0.0)
            if best is None or far < best[0]:
                best = (far, i)
        return best[1] if best is not None else None

    def _near_keys(self, cx: int, cz: int, reach: int):  # noqa: ANN202
        if not hasattr(self, "_by_square"):
            by_square: dict[tuple[int, int], list] = {}
            for key, i in self._key.items():
                by_square.setdefault((key[0], key[1]), []).append((key, i))
            self._by_square = by_square
        for dx in range(-reach, reach + 1):
            for dz in range(-reach, reach + 1):
                yield from self._by_square.get((cx + dx, cz + dz), ())

    # -- what stands apart --------------------------------------------------------------------------------------

    def apart(self, x: float, y: float, z: float, kind: int) -> int:
        """A node of its own, never keyed with the ground (a waypoint, a point of his saved trail)."""
        b = self.built
        b.xs.append(x)
        b.ys.append(y)
        b.zs.append(z)
        b.kinds.append(kind)
        return len(b.xs) - 1

    def pieces(self) -> list[int]:
        """Each node's piece: the ground and the links joined to it, teleports apart."""
        b = self.built
        n = len(b.xs)
        neighbours: list[list[int]] = [[] for _ in range(n)]
        for a, c in b.edges:
            neighbours[a].append(c)
            neighbours[c].append(a)
        for a, c, _, _, _ in b.links:
            neighbours[a].append(c)
            neighbours[c].append(a)
        piece = [-1] * n
        count = 0
        for start in range(n):
            if piece[start] >= 0:
                continue
            piece[start] = count
            stack = [start]
            while stack:
                u = stack.pop()
                for v in neighbours[u]:
                    if piece[v] < 0:
                        piece[v] = count
                        stack.append(v)
            count += 1
        b.pieces = piece
        return piece


def hops(built: Built) -> list[tuple[int, int, float]]:
    """The dashed hops between the pieces of a built map (block 45, section 1(g)): for each two pieces that come within
    50 m of each other, in each 50 m square where they do, the nearest pair of their nodes - found from one node of
    each piece in each 10 m square, then looked for among the two squares' nodes.  His saved trails, and a node with
    no height, never hop.  A 50 m square whose neighbourhood holds one piece is passed over at once."""
    xs, ys, zs, kinds, pieces = built.xs, built.ys, built.zs, built.kinds, built.pieces
    squares: dict[tuple[int, int], dict[int, list[int]]] = {}
    regions: dict[tuple[int, int], set[int]] = {}
    for i in range(len(xs)):
        if kinds[i] & SAVED or ys[i] != ys[i]:
            continue
        squares.setdefault((math.floor(xs[i] / HOP_SQUARE_M), math.floor(zs[i] / HOP_SQUARE_M)), {}) \
            .setdefault(pieces[i], []).append(i)
        regions.setdefault((math.floor(xs[i] / HOP_REGION_M), math.floor(zs[i] / HOP_REGION_M)), set()).add(pieces[i])
    reach = int(math.ceil(HOP_M / HOP_SQUARE_M))
    #: One node of a square may lie up to a square's diagonal from the nearest pair: look a little further first.
    first_look = HOP_M + 2 * HOP_SQUARE_M * math.sqrt(2)
    per_square = int(HOP_REGION_M / HOP_SQUARE_M)
    best: dict[tuple[int, int, int, int], tuple[float, tuple[int, int], tuple[int, int]]] = {}
    for (cx, cz), here in squares.items():
        rx, rz = cx // per_square, cz // per_square
        around: set[int] = set()
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                around |= regions.get((rx + dx, rz + dz), set())
        if len(around) < 2:
            continue
        for dx in range(-reach, reach + 1):
            for dz in range(-reach, reach + 1):
                there = squares.get((cx + dx, cz + dz))
                if there is None:
                    continue
                for pa, a_nodes in here.items():
                    a = a_nodes[0]
                    for pb, b_nodes in there.items():
                        if pa >= pb:
                            continue
                        b = b_nodes[0]
                        far = math.sqrt((xs[a] - xs[b]) ** 2 + (zs[a] - zs[b]) ** 2 + (ys[a] - ys[b]) ** 2)
                        if far > first_look:
                            continue
                        key = (pa, pb, rx, rz)
                        held = best.get(key)
                        if held is None or far < held[0]:
                            best[key] = (far, (cx, cz), (cx + dx, cz + dz))
    found: list[tuple[int, int, float]] = []
    seen: set[tuple[int, int]] = set()
    for (pa, pb, _, _), (_, here, there) in sorted(best.items()):
        nearest = None
        for a in squares[here][pa]:
            for b in squares[there][pb]:
                far = math.sqrt((xs[a] - xs[b]) ** 2 + (zs[a] - zs[b]) ** 2 + (ys[a] - ys[b]) ** 2)
                if nearest is None or far < nearest[0]:
                    nearest = (far, a, b)
        if nearest is not None and nearest[0] <= HOP_M and (nearest[1], nearest[2]) not in seen:
            seen.add((nearest[1], nearest[2]))
            found.append((nearest[1], nearest[2], round(nearest[0], 1)))
    return found


# ---------------------------------------------------------------- his positions --

def walking_lines(rows: Sequence[tuple[str, float, float, float, float, Any]]) -> list[list[tuple[float, float, float]]]:
    """His on-foot lines on one map, from his rows (character, seconds, x, y, z, mount) in time order per character:
    two rows at most 3 s and 25 m apart whose step is walking - both on foot (mount 0, or no mount before the record
    had one) and the step at most 10 m a second across and 2 m a second up or down.  Each line filled every metre."""
    lines: list[list[tuple[float, float, float]]] = []
    current: list[tuple[float, float, float]] = []

    def close() -> None:
        if len(current) >= 2:
            dense: list[tuple[float, float, float]] = []
            for p, q in zip(current, current[1:]):
                n = max(1, int(math.dist(p, q)))
                dense.extend(tuple(p[c] + (q[c] - p[c]) * k / n for c in range(3)) for k in range(n))
            dense.append(current[-1])
            lines.append(dense)

    for a, c in zip(rows, rows[1:]):
        gap = c[1] - a[1]
        across = math.hypot(c[2] - a[2], c[4] - a[4])
        walking = a[0] == c[0] and 0 < gap <= ROW_GAP_S and across <= ROW_STEP_M
        if walking and (a[5] is not None or c[5] is not None):
            # Since 23 September the row says the mount: a step with a mount is never his feet.
            walking = a[5] == 0 and c[5] == 0
        if walking:
            # ...and every step at a walking pace, mount 0 or no mount at all (block 45, section 1(e); his 288): the
            # game says mount 0 while he glides or falls - the check of block 44 found 1,924 such steps joined to the
            # walked ground, most of them on Sandswept Isles.
            walking = across / gap <= WALKING_MPS and abs(c[3] - a[3]) / gap <= WALKING_CLIMB_MPS
        if walking:
            if not current:
                current.append((a[2], a[3], a[4]))
            current.append((c[2], c[3], c[4]))
        else:
            close()
            current = []
    close()
    return lines


class HisRows:
    """His positions on one map, in 10 m squares, for the two questions the network asks of them: the ground height
    near a point (median within 5 m, else 10 m) and whether any lies within 30 m."""

    SQUARE = 10.0

    def __init__(self, rows: Iterable[Sequence[Any]]) -> None:
        self._squares: dict[tuple[int, int], list[tuple[float, float, float]]] = {}
        for row in rows:
            x, y, z = row[2], row[3], row[4]
            self._squares.setdefault((math.floor(x / self.SQUARE), math.floor(z / self.SQUARE)), []).append((x, z, y))

    def _around(self, x: float, z: float, reach: float):  # noqa: ANN202
        span = int(reach / self.SQUARE) + 1
        sx, sz = math.floor(x / self.SQUARE), math.floor(z / self.SQUARE)
        for dx in range(-span, span + 1):
            for dz in range(-span, span + 1):
                yield from self._squares.get((sx + dx, sz + dz), ())

    def height(self, x: float, z: float) -> float | None:
        found = [(math.hypot(px - x, pz - z), py) for px, pz, py in self._around(x, z, NEAR_M[-1])]
        for within in NEAR_M:
            heights = sorted(y for far, y in found if far <= within)
            if heights:
                middle = len(heights) // 2
                return heights[middle] if len(heights) % 2 else (heights[middle - 1] + heights[middle]) / 2
        return None

    def any_within(self, x: float, z: float, metres: float) -> bool:
        return any(math.hypot(px - x, pz - z) <= metres for px, pz, _ in self._around(x, z, metres))


# ---------------------------------------------------------------- one map --

def build_map(map_id: int, *, name: str = "", ground: Iterable[Sequence[Sequence[float]]] = (),
              links: Iterable[tuple[str, bool, Sequence[Sequence[float]]]] = (),
              rows: Sequence[tuple[str, float, float, float, float, Any]] = (),
              waypoints: Iterable[Mapping[str, Any]] = (), saved: Iterable[Mapping[str, Any]] = (),
              markers: Iterable[Sequence[Any]] = ()) -> Built:
    """One map's network.  ``ground``: the sections of its ground trails, (x, height, z) points; ``links``: (kind,
    both ways, section); ``rows``: his positions (character, seconds, x, y, z, mount) in time order per character;
    ``waypoints``: {"id", "name", "link", "x", "z"} in the game's metres; ``saved``: his saved trails {"id", "name",
    "loop", "points": [[x, z] or [x, z, y], ...]}; ``markers``: (x, y, z, mount)."""
    builder = Builder(map_id, name)
    built = builder.built
    sections = 0
    for section in ground:
        if len(section) >= 2:
            builder.line(section, PACK)
            sections += 1
    link_count = 0
    for kind, both, section in links:
        builder.link(section, kind, both or kind == "portal")
        link_count += 1
    tracks = walking_lines(rows)
    for line in tracks:
        builder.line(line, TRACK, trusted_step=ROW_STEP_M)
    joins = builder.joins()
    his = HisRows(rows)
    # The waypoints: a node each, at its ground height, joined to the nearest node near it.
    for wp in waypoints:
        x, z = float(wp["x"]), float(wp["z"])
        y = his.height(x, z)
        near = builder.nearest(x, z, None, WAYPOINT_JOIN_M)
        if y is None and near is not None:
            y = built.ys[near]
        node = builder.apart(x, y if y is not None else math.nan, z, WAYPOINT)
        joined = builder.nearest(x, z, y, WAYPOINT_JOIN_M, WAYPOINT_JOIN_DH_M) if y is not None else None
        if joined is not None:
            builder._edge(node, joined)
        built.waypoints.append({"id": wp.get("id"), "name": wp.get("name"), "link": wp.get("link"),
                                "x": round(x, 2), "z": round(z, 2), "y": round(y, 2) if y is not None else None,
                                "node": node, "joined": joined is not None,
                                "his": his.any_within(x, z, HIS_WAYPOINT_M)})
    # His saved trails: pieces of their own (his 268), every metre, on his positions' heights where he walked near.
    for trail in saved:
        points = [p for p in trail.get("points") or () if len(p) >= 2]
        if len(points) < 2:
            continue
        loop = bool(trail.get("loop")) and len(points) > 2
        if loop:
            points = points + [points[0]]
        first = len(built.xs)
        previous = None
        last_pair = len(points) - 2
        for index, (p, q) in enumerate(zip(points, points[1:])):
            n = max(1, int(math.hypot(q[0] - p[0], q[1] - p[1]) / (CELL_M / 2)))
            # The last point is a node of its own, but a loop's last point is its first: it closes on it instead.
            for k in range(n + (1 if index == last_pair and not loop else 0)):
                t = k / n
                x, z = p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
                y = his.height(x, z)
                if y is None and len(p) > 2 and len(q) > 2:
                    y = p[2] + (q[2] - p[2]) * t
                node = builder.apart(x, y if y is not None else math.nan, z, SAVED)
                if previous is not None:
                    builder._edge(previous, node)
                previous = node
        if loop and previous is not None:
            builder._edge(previous, first)
        built.saved.append({"id": trail.get("id"), "name": trail.get("name"), "first": first,
                            "last": len(built.xs) - 1, "loop": bool(trail.get("loop"))})
    # The mount markers, once each (two packs place the same one): "swap to <mount> here".
    seen: set[tuple[int, int, int, str]] = set()
    for x, y, z, mount in markers:
        key = (round(float(x)), round(float(y)), round(float(z)), str(mount))
        if key in seen:
            continue
        seen.add(key)
        built.markers.append([round(float(x), 2), round(float(z), 2), round(float(y), 2), str(mount)])
    pieces = builder.pieces()
    # The dashed hops between the pieces (block 45, section 1(g)): the route may use one in the middle of a way.
    built.hops = hops(built)
    sizes: dict[int, int] = {}
    for p in pieces:
        sizes[p] = sizes.get(p, 0) + 1
    track_nodes = sum(1 for k in built.kinds if k & TRACK)
    both = sum(1 for k in built.kinds if k & TRACK and k & PACK)
    built.counts = {"nodes": len(built.xs), "edges": len(built.edges), "joins": joins, "links": link_count,
                    "pieces": len(sizes), "biggest piece": max(sizes.values()) if sizes else 0,
                    "pack sections": sections, "his on-foot lines": len(tracks),
                    "nodes of the packs": sum(1 for k in built.kinds if k & PACK),
                    "nodes of his track": track_nodes, "nodes of both": both,
                    "waypoints": len(built.waypoints), "his waypoints": sum(1 for w in built.waypoints if w["his"]),
                    "markers": len(built.markers), "saved trails": len(built.saved), "hops": len(built.hops)}
    return built


# ---------------------------------------------------------------- the file --

#: A height no one knows (a point of his saved trail where he never walked near it), in the file.
NO_HEIGHT_DM = 2 ** 30


def _decimetres(values: Iterable[float]) -> array:
    """Places to the decimetre, each as its difference from the one before (nodes are made along their lines, so the
    differences are small and the file packs to a third: Lowland Shore 0.73 MB as whole centimetres, 0.33 MB so)."""
    out = array("i")
    previous = 0
    for value in values:
        here = int(round(value * 10)) if value == value else NO_HEIGHT_DM
        out.append(here - previous)
        previous = here
    return out


def _running(values: array) -> list[int]:
    out = []
    total = 0
    for step in values:
        total += step
        out.append(total)
    return out


def _bytes(values: array) -> bytes:
    if sys.byteorder == "little":
        return values.tobytes()
    copy = array(values.typecode, values)
    copy.byteswap()
    return copy.tobytes()


def encode(built: Built) -> bytes:
    """The compact file: ``CWN1`` + zlib(the meta's length, the meta as JSON, then the arrays - the places to the
    decimetre as differences, the kinds, the pieces, the walked edges as differences, the links - and last the hops
    (block 45, section 1(g)), after everything an older reader takes: an older window reads the file as before)."""
    edges = sorted(built.edges)
    meta = {"format": FORMAT_VERSION, "map_id": built.map_id, "name": built.name, "nodes": len(built.xs),
            "edges": len(edges), "links": len(built.links), "hops": len(built.hops), "waypoints": built.waypoints,
            "markers": built.markers, "saved": built.saved, "counts": built.counts}
    raw = json.dumps(meta, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    first = array("i")
    previous = 0
    for a, _ in edges:
        first.append(a - previous)
        previous = a
    parts = [struct.pack("<I", len(raw)), raw,
             _bytes(_decimetres(built.xs)), _bytes(_decimetres(built.zs)), _bytes(_decimetres(built.ys)),
             _bytes(array("B", built.kinds)), _bytes(array("I", built.pieces or [0] * len(built.xs))),
             _bytes(first), _bytes(array("i", (c - a for a, c in edges))),
             _bytes(array("I", (link[0] for link in built.links))), _bytes(array("I", (link[1] for link in built.links))),
             _bytes(array("B", (link[2] for link in built.links))),
             _bytes(array("B", (1 if link[4] else 0 for link in built.links))),
             _bytes(array("i", (int(round(link[3] * 10)) for link in built.links))),
             _bytes(array("I", (hop[0] for hop in built.hops))), _bytes(array("I", (hop[1] for hop in built.hops))),
             _bytes(array("i", (int(round(hop[2] * 10)) for hop in built.hops)))]
    return MAGIC + zlib.compress(b"".join(parts), 9)


@dataclass
class Decoded:
    """A network as its file holds it: the places in metres (a height no one knows: nan), each node's kind and piece,
    the walked edges (a, b), the links (from, to, kind number, both ways, metres), the hops (node, node, metres; none
    in a file built before block 45)."""

    meta: dict[str, Any]
    xs: list[float]
    zs: list[float]
    ys: list[float]
    kinds: array
    pieces: array
    edges: list[tuple[int, int]]
    links: list[tuple[int, int, int, bool, float]]
    hops: list[tuple[int, int, float]] = field(default_factory=list)


def decode(data: bytes) -> Decoded:
    if not data.startswith(MAGIC):
        raise ValueError("not a walked network's file")
    body = zlib.decompress(data[len(MAGIC):])
    (length,) = struct.unpack_from("<I", body, 0)
    meta = json.loads(body[4:4 + length].decode("utf-8"))
    if int(meta.get("format") or 0) != FORMAT_VERSION:
        raise ValueError(f"a walked network of another shape ({meta.get('format')})")
    at = 4 + length
    n, m, k = int(meta["nodes"]), int(meta["edges"]), int(meta["links"])

    def take(code: str, count: int) -> array:
        nonlocal at
        values = array(code)
        size = values.itemsize * count
        values.frombytes(body[at:at + size])
        if sys.byteorder != "little":
            values.byteswap()
        at += size
        return values

    xs = [v / 10.0 for v in _running(take("i", n))]
    zs = [v / 10.0 for v in _running(take("i", n))]
    ys = [math.nan if v == NO_HEIGHT_DM else v / 10.0 for v in _running(take("i", n))]
    kinds, pieces = take("B", n), take("I", n)
    first = _running(take("i", m))
    second = take("i", m)
    edges = [(a, a + d) for a, d in zip(first, second)]
    link_a, link_b, link_kind, link_both, link_dm = take("I", k), take("I", k), take("B", k), take("B", k), take("i", k)
    links = [(link_a[i], link_b[i], link_kind[i], bool(link_both[i]), link_dm[i] / 10.0) for i in range(k)]
    h = int(meta.get("hops") or 0)
    hop_a, hop_b, hop_dm = take("I", h), take("I", h), take("i", h)
    hops_read = [(hop_a[i], hop_b[i], hop_dm[i] / 10.0) for i in range(h)]
    return Decoded(meta, xs, zs, ys, kinds, pieces, edges, links, hops_read)


def write(path: Path, built: Built) -> int:
    data = encode(built)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(data)
    part.replace(path)
    return len(data)


__all__ = ["CELL_M", "LEVEL_M", "JOIN_DH_M", "MAX_STEP_M", "ROW_GAP_S", "ROW_STEP_M", "WALKING_MPS", "HOP_M", "hops",
           "WALKING_CLIMB_MPS", "WAYPOINT_JOIN_M", "WAYPOINT_JOIN_DH_M", "HIS_WAYPOINT_M", "PACK", "TRACK", "SAVED",
           "WAYPOINT", "LINK", "LINK_NUMBERS", "LINK_NAMES", "Built", "Builder", "HisRows", "walking_lines",
           "build_map", "encode", "decode", "write", "Decoded", "MAGIC", "FORMAT_VERSION", "NO_HEIGHT_DM"]
