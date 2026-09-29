"""Lining a map's own picture up with the grid, by a measured fit (block 34, section 6; item 182).

ArenaNet's tile service has no real map of Eternity's Garden (map 1622): its zoom-7 tiles are the
blurry teal world-map art, the same bytes on every floor, and zoom 8 answers 404 - so the window drew
the waypoints, vistas and landmarks on a fog (his picture of 29 September, "compass map window
fogged").  The wiki has the map: "Eternity's Garden map.jpg", a capture of the game's own map screen
with the game's icons baked in.  His words of 29 September: "yes to the wiki picture fix".

The comment of 17 September in maps_without_tiles.py says a shift and a scale "curated per map from
two points identified in the picture by eye" is "a guess dressed as a measurement".  This MEASURES it:
the game's waypoint icons are found in the picture, every waypoint of the map is paired with its icon,
and a scale (x and y) and an offset are fitted to the API's waypoint coordinates by least squares.
The fit keeps each waypoint's residual, in picture pixels, and a fit whose worst residual is over
``WORST_PX`` fails - the map then keeps drawing its tiles as before, never a guess.

**How the icons are found** (one way; the design chat's suggestion was a template cut from the picture
at the waypoint nearest its centre and matched over the whole picture - this uses the icon's colour
instead, which needs no second pass and no numbers library):  the game's waypoint icon on its map
screen is a small diamond whose core is a ring of bright cyan round a white centre.  Measured on the
four icons of Eternity's Garden (29 September): the ring's pixels are red at most 120, green at least
170, blue at least 185, and nothing else in that picture is that colour in a patch of that size - the
lake is (60, 100, 80), the next largest cyan patch is 14 pixels, 5 across.  So every pixel of that
colour over the WHOLE picture is found, a byte table per row (the standard library only: 0.1 s for
2,903 x 3,759 pixels), grouped into patches, and the patches of an icon's size kept.  Each API
waypoint is paired with the nearest patch to its first, coarse place in the picture (the map's
rectangle stretched over the picture's size), the fit is made, every waypoint is paired again through
the fit, and the fit is made again.

The picture is decoded by Windows' own image library (System.Drawing, through Windows PowerShell): a
JPEG decoder in pure Python would take minutes, and Compass has no library of its own for pictures.
"""

from __future__ import annotations

import math
import struct
import subprocess
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

#: A fit whose worst waypoint lands further than this from its own icon fails (the block's number).
WORST_PX = 12.0
#: Every waypoint of the map is fitted, and a map with fewer than this is not fitted at all.
LEAST_WAYPOINTS = 4
#: The waypoint icon's cyan ring (measured, 29 September): red at most, green and blue at least.
CORE_RED_AT_MOST, CORE_GREEN_AT_LEAST, CORE_BLUE_AT_LEAST = 120, 170, 185
#: A patch of that colour the size of an icon's ring: pixels, and how many across (width and height).
ICON_LEAST_PIXELS = 20
ICON_ACROSS = (7, 20)
#: How far from its coarse place a waypoint's icon is looked for, and from its fitted place (px).
COARSE_REACH_PX = 250.0
FITTED_REACH_PX = 40.0
#: The way, in words, for the row and the report.
WAY = ("the waypoint icon's bright cyan core found by colour over the whole picture (red <= 120, green >= "
       "170, blue >= 185; patches of 20+ pixels, 7-20 across); each API waypoint paired with the nearest "
       "patch to its coarse place (the map's rectangle over the picture's size), a least-squares scale and "
       "offset per axis, every waypoint paired again through that fit, and fitted again")


class FitError(Exception):
    """The picture could not be read."""


# ------------------------------------------------------------- the picture --

class Picture:
    """A decoded picture: its size, and one row of it at a time (blue, green, red bytes)."""

    def __init__(self, width: int, height: int, rows: Sequence[bytes]) -> None:
        self.width, self.height = int(width), int(height)
        self._rows = rows

    def row(self, y: int) -> bytes:
        return self._rows[y]

    @classmethod
    def from_bmp(cls, raw: bytes) -> "Picture":
        """A 24- or 32-bit uncompressed BMP, the kind Windows writes."""
        if raw[:2] != b"BM":
            raise FitError("the decoded picture is not a BMP")
        offset = struct.unpack_from("<I", raw, 10)[0]
        width, height = struct.unpack_from("<ii", raw, 18)
        bits = struct.unpack_from("<H", raw, 28)[0]
        if bits not in (24, 32) or struct.unpack_from("<I", raw, 30)[0] not in (0, 3):
            raise FitError(f"the decoded picture is a {bits}-bit BMP this cannot read")
        step = bits // 8
        stride = ((width * step) + 3) & ~3
        upside_down = height > 0
        height = abs(height)
        rows = []
        for y in range(height):
            at = offset + ((height - 1 - y) if upside_down else y) * stride
            line = raw[at:at + width * step]
            if step == 4:                               # drop the fourth byte of each pixel
                line = bytes(b for i, b in enumerate(line) if i % 4 != 3)
            rows.append(line)
        return cls(width, height, rows)

    @classmethod
    def from_rgb(cls, width: int, height: int, pixel: Any) -> "Picture":
        """A made picture, for the tests: ``pixel(x, y)`` gives (red, green, blue)."""
        rows = []
        for y in range(height):
            line = bytearray()
            for x in range(width):
                r, g, b = pixel(x, y)
                line += bytes((b, g, r))
            rows.append(bytes(line))
        return cls(width, height, rows)


def decode(picture: bytes, work: Path) -> Picture:
    """A JPEG or PNG, decoded by Windows' own image library into a BMP beside it, and read."""
    work.mkdir(parents=True, exist_ok=True)
    source, target = work / "picture.in", work / "picture.bmp"
    source.write_bytes(picture)
    target.unlink(missing_ok=True)
    script = ("Add-Type -AssemblyName System.Drawing; "
              f"$p = [System.Drawing.Bitmap]::FromFile('{source}'); "
              f"$p.Save('{target}', [System.Drawing.Imaging.ImageFormat]::Bmp); $p.Dispose()")
    try:
        done = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                              capture_output=True, text=True, timeout=120,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FitError(f"Windows could not decode the picture: {exc}") from exc
    if done.returncode != 0 or not target.is_file():
        raise FitError(f"Windows could not decode the picture: {(done.stderr or done.stdout).strip()[:200]}")
    try:
        return Picture.from_bmp(target.read_bytes())
    finally:
        for path in (source, target):
            path.unlink(missing_ok=True)


# ----------------------------------------------------------------- the icons --

_RED = bytes(1 if v <= CORE_RED_AT_MOST else 0 for v in range(256))
_GREEN = bytes(1 if v >= CORE_GREEN_AT_LEAST else 0 for v in range(256))
_BLUE = bytes(1 if v >= CORE_BLUE_AT_LEAST else 0 for v in range(256))


def patches(picture: Picture) -> list[dict[str, Any]]:
    """Every patch of the icon's cyan in the whole picture: its size and the middle of its box."""
    hits: dict[int, list[int]] = {}
    width = picture.width
    for y in range(picture.height):
        line = picture.row(y)
        found = (int.from_bytes(line[0::3].translate(_BLUE), "big")
                 & int.from_bytes(line[1::3].translate(_GREEN), "big")
                 & int.from_bytes(line[2::3].translate(_RED), "big"))
        if not found:
            continue
        said = found.to_bytes(width, "big")
        xs, at = [], said.find(1)
        while at >= 0:
            xs.append(at)
            at = said.find(1, at + 1)
        hits[y] = xs
    parent: dict[tuple[int, int], tuple[int, int]] = {}

    def root(a: tuple[int, int]) -> tuple[int, int]:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def join(a: tuple[int, int], b: tuple[int, int]) -> None:
        ra, rb = root(a), root(b)
        if ra != rb:
            parent[rb] = ra

    for y, xs in sorted(hits.items()):
        row = set(xs)
        for x in xs:
            parent[(x, y)] = (x, y)
        for x in xs:
            if x - 1 in row:
                join((x, y), (x - 1, y))
            for dx in (-1, 0, 1):
                if (x + dx, y - 1) in parent:
                    join((x, y), (x + dx, y - 1))
    groups: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for point in parent:
        groups.setdefault(root(point), []).append(point)
    out = []
    for points in groups.values():
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        out.append({"pixels": len(points), "x": (min(xs) + max(xs)) / 2.0, "y": (min(ys) + max(ys)) / 2.0,
                    "across": max(xs) - min(xs) + 1, "down": max(ys) - min(ys) + 1})
    return sorted(out, key=lambda one: (-one["pixels"], one["y"], one["x"]))


def icons(found: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The patches the size of a waypoint icon's ring."""
    least, most = ICON_ACROSS
    return [dict(one) for one in found if one["pixels"] >= ICON_LEAST_PIXELS
            and least <= one["across"] <= most and least <= one["down"] <= most]


# ------------------------------------------------------------------ the fit --

def coarse(x: float, y: float, rect: Sequence[Sequence[float]], width: int, height: int) -> tuple[float, float]:
    """A continent point's first place in the picture: the map's rectangle stretched over the picture."""
    (left, top), (right, bottom) = rect
    return ((x - left) * width / (right - left), (y - top) * height / (bottom - top))


def _pair(waypoints: Sequence[Mapping[str, Any]], found: Sequence[Mapping[str, Any]], place: Any,
          reach: float) -> dict[int, int]:
    """Each waypoint's icon: the nearest patch to its place, each patch used once, nearest pairs first."""
    options = []
    for w, point in enumerate(waypoints):
        px, py = place(point)
        for i, patch in enumerate(found):
            far = math.hypot(patch["x"] - px, patch["y"] - py)
            if far <= reach:
                options.append((far, w, i))
    paired: dict[int, int] = {}
    used: set[int] = set()
    for _, w, i in sorted(options):
        if w in paired or i in used:
            continue
        paired[w] = i
        used.add(i)
    return paired


def least_squares(pairs: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """``picture = scale * continent + offset`` for one axis, by least squares."""
    n = len(pairs)
    mean_c = sum(c for c, _ in pairs) / n
    mean_p = sum(p for _, p in pairs) / n
    spread = sum((c - mean_c) ** 2 for c, _ in pairs)
    if spread <= 0:
        raise FitError("the waypoints are all in one line along an axis, so no scale can be fitted")
    scale = sum((c - mean_c) * (p - mean_p) for c, p in pairs) / spread
    return scale, mean_p - scale * mean_c


def fit(picture: Picture, rect: Sequence[Sequence[float]], waypoints: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The measured fit of a map's picture to its API waypoints, or why there is none.

    ``waypoints``: every waypoint of the map, each with its name, id and continent x and y.  The answer
    keeps the scale and offset of each axis, every waypoint's icon in the picture and its fitted place,
    the residual of each and the worst, and whether it passed."""
    said: dict[str, Any] = {"way": WAY, "width": picture.width, "height": picture.height,
                            "waypoints_of_the_map": len(waypoints), "passed": False}
    found = icons(patches(picture))
    said["icons_found"] = len(found)
    if len(waypoints) < LEAST_WAYPOINTS:
        said["why"] = f"the map has {len(waypoints)} waypoints and a fit needs at least {LEAST_WAYPOINTS}"
        return said
    paired = _pair(waypoints, found, lambda p: coarse(p["x"], p["y"], rect, picture.width, picture.height),
                   COARSE_REACH_PX)
    if len(paired) < LEAST_WAYPOINTS:
        said["why"] = (f"{len(paired)} of the map's {len(waypoints)} waypoints have an icon near their coarse "
                       f"place, and a fit needs at least {LEAST_WAYPOINTS}")
        return said
    for _ in range(2):
        sx, ox = least_squares([(waypoints[w]["x"], found[i]["x"]) for w, i in paired.items()])
        sy, oy = least_squares([(waypoints[w]["y"], found[i]["y"]) for w, i in paired.items()])
        paired = _pair(waypoints, found, lambda p: (sx * p["x"] + ox, sy * p["y"] + oy), FITTED_REACH_PX)
        if len(paired) < LEAST_WAYPOINTS:
            said["why"] = (f"through the fit, {len(paired)} of the map's {len(waypoints)} waypoints land within "
                           f"{FITTED_REACH_PX:g} px of an icon")
            return said
    sx, ox = least_squares([(waypoints[w]["x"], found[i]["x"]) for w, i in paired.items()])
    sy, oy = least_squares([(waypoints[w]["y"], found[i]["y"]) for w, i in paired.items()])
    rows = []
    for w, point in enumerate(waypoints):
        fx, fy = sx * point["x"] + ox, sy * point["y"] + oy
        icon = found[paired[w]] if w in paired else None
        rows.append({"name": point.get("name", ""), "id": point.get("id"), "x": point["x"], "y": point["y"],
                     "icon_x": icon["x"] if icon else None, "icon_y": icon["y"] if icon else None,
                     "fitted_x": round(fx, 2), "fitted_y": round(fy, 2),
                     "residual": round(math.hypot(fx - icon["x"], fy - icon["y"]), 2) if icon else None})
    worst = max((r["residual"] for r in rows if r["residual"] is not None), default=None)
    said.update({"scale_x": round(sx, 6), "scale_y": round(sy, 6), "offset_x": round(ox, 3),
                 "offset_y": round(oy, 3), "waypoints": rows, "worst": worst})
    missing = [r["name"] for r in rows if r["residual"] is None]
    if missing:
        said["why"] = f"no icon found for {', '.join(missing)}: every waypoint of the map is fitted, or none"
    elif worst is None or worst > WORST_PX:
        said["why"] = f"the worst waypoint lands {worst} px from its icon, over the {WORST_PX:g} px allowed"
    else:
        said["passed"] = True
        said["why"] = ""
    return said


__all__ = ["WORST_PX", "LEAST_WAYPOINTS", "WAY", "FitError", "Picture", "decode", "patches", "icons", "coarse",
           "least_squares", "fit"]
