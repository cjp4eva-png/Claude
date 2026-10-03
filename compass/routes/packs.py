"""THE PACKS READ (block 44, section 2(a); his 262, 263, 266; the route facts' part 1, the paths facts' parts 2 and 3).

A pack is one archive (``.taco`` or ``.zip``: a zip with its own name) of XML files and ``.trl`` trail files:

* the XML holds a tree of ``MarkerCategory`` elements (a ``name`` each - their dotted path is a trail's or a marker's
  ``type`` - with a ``DisplayName``, an ``iconFile`` and a ``texture`` the children inherit), ``Trail`` elements
  (``type``, ``trailData`` = the .trl file inside the archive, sometimes a ``texture``) and ``POI`` markers (``type``,
  ``MapID``, ``xpos ypos zpos``).  Element and attribute names are read without case, as Blish and TacO read them;
* a ``.trl`` file is an 8-byte header - a version (0, the only one there is) and the map id, two little-endian
  int32 - then 12-byte points, three float32: x, HEIGHT, z in the game's own metres, the Mumble frame the feed already
  uses (the paths facts measured it against his positions: heights to a median of 0.11 m); a point of three zeros
  ends a section and starts the next.

THE KIND of a trail, from its own category chain (the display names from the root down, read without case) and the
picture it is drawn with, the first rule that holds (the route facts' rules, made the block's kinds):

1. NOT A ROUTE - the HeartZones pack, ``IsWall``, a boundary, heart zone, outline, hit area, caution trail or guide
   hoops (drawn shapes, never walked);
2. ZIPLINE - "zipline" / "zip line" (Lady Elyssa's ``.mapt.zip`` too);
3. LAUNCH PAD - "launch pad";
4. PORTAL - "map traversal", sand portals, teleporters, portal links, trail teleports;
5. AIR - the category names the griffon or the skyscale as the way to travel: "Routes - Griffon Edition", "Routes -
   For Griffon", "Routes - Skyscale Edition", a griffon or skyscale course, a heading that is the mount's own name;
   and a glide or a flying mount said (a line in the air is never walked ground);
6. MOUNT RACE - a ground mount's course or race ("Beetle Races", "Raptor Ride", "Springer Fling", "Warclaw Run"...),
   a heading that is a ground mount's name - but never the walk to a course ("Trail To Adventure");
7. JUMPING PUZZLE - "jumping puzzle" / "jump puzzle" / "JP";
8. FOOT - everything else, by default: "Barefoot", "With Mounts", Tekkit's editions for the ground mounts (his
   "Barefoot Edition" means "without the griffon" - its own markers say raptor, springer, skimmer), and the 45 % of
   trails whose category says nothing.  Every ground line serves every ground mount (his 266): the kind of the
   ground decides nothing about who may walk it, only the speed of whoever does.

THE MOUNT MARKERS (his 266: kept as "swap to <mount> here" points, a look, never a filter): every marker whose
category's picture is a mount - Lady Elyssa's ``Mounts/Mount_Springer.png``, Tekkit's ``tw_trail_swap_raptor`` and
his course signs, Teh's - with its map, its place and its mount; a dismount or a mount's skill is not a mount.
"""

from __future__ import annotations

import html
import re
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator

#: The mounts by the words the packs use for them, and the names the feed says (the add-on's colours read them).
MOUNTS = ("raptor", "springer", "skimmer", "jackal", "griffon", "roller beetle", "warclaw", "skyscale",
          "siege turtle")
MOUNT_NAMES = {"raptor": "Raptor", "springer": "Springer", "skimmer": "Skimmer", "jackal": "Jackal",
               "griffon": "Griffon", "roller beetle": "Roller Beetle", "warclaw": "Warclaw", "skyscale": "Skyscale",
               "siege turtle": "Siege Turtle"}
#: The two that fly: a line their category names is in the air (the block's rule).
AIR_MOUNTS = ("griffon", "skyscale")

FOOT, MOUNT_RACE, ZIPLINE, LAUNCH, PORTAL, JUMPING, AIR, NOT_A_ROUTE = (
    "foot", "mount race", "zipline", "launch pad", "portal", "jumping puzzle", "air", "not a route")
KINDS = (FOOT, MOUNT_RACE, ZIPLINE, LAUNCH, PORTAL, JUMPING, AIR, NOT_A_ROUTE)
#: The walked ground of the network: every ground line, for every ground mount (his 266).
GROUND_KINDS = (FOOT, MOUNT_RACE)
#: Fixed links: a leg of their own kind, start to end (a zipline drawn one way is ridden one way).
LINK_KINDS = (ZIPLINE, LAUNCH, PORTAL)

_NOT_A_ROUTE = re.compile(r"boundar|heart zones?\b|outlines?\b|hitbox|attack indicator|autoattack range|trap range|"
                          r"\bareas?\b|trigger area|caution trail|guide hoops|guide rings|trails of shame|wave hitbox|"
                          r"death aoe|bucket")
_COURSE = re.compile(r"\b(raptor|springer|skimmer|jackal|griffon|warclaw|skyscale|beetle|turtle)\b[^>]*\b(ride|runner|"
                     r"fling|run|slalom|expert|master|training|trial|target practice|scramble|relic scour|race)\b|"
                     r"\b(slalom) (skimmer)\b|race - slalom skimmer")
_EDITION = re.compile(r"routes - (\w+) edition|routes - for (griffon)")
_JUMPING = re.compile(r"jumping puzzle|jump puzzle|\bjp\b")
_PORTAL = re.compile(r"\bsand portals\b|\bteleporters\b|portal links|portal connection|trail teleports?\b")
_GLIDE = re.compile(r"\bglid|flying mount|glide / fly")

_ELEMENT = re.compile(rb"<(/?)(markercategory|trail|poi)\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*?)(/?)>", re.I | re.S)
_ATTRIBUTE = re.compile(rb"([A-Za-z_][A-Za-z0-9_\-:.]*)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.S)


def _mount_word(text: str) -> str | None:
    word = text.replace("_", " ").strip().lower()
    word = {"beetle": "roller beetle", "rollerbeetle": "roller beetle", "turtle": "siege turtle",
            "siegeturtle": "siege turtle", "skyscal": "skyscale", "jackallaunch": "jackal",
            "dismounttogriff": "griffon"}.get(word.replace(" ", ""), word)
    return word if word in MOUNTS else None


def icon_mount(icon: str) -> str | None:
    """The mount a marker's picture shows - "swap to <mount> here" - or None (the route facts' mountpois.py rules)."""
    icon = str(icon or "").replace("\\", "/").lower()
    base = icon.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    if not base:
        return None
    if base.startswith("mount_"):
        return _mount_word(base[len("mount_"):])
    found = re.match(r"(?:tw_trail_swap_|tw_trail_checkpoint_|tw_trail_finish_|tw_mc_startsign_)([a-z_]+)$", base)
    if found:
        return _mount_word(found.group(1))
    found = re.match(r"([a-z_]+)_icon$", base)
    if found and "/mounts/" in icon:
        return _mount_word(found.group(1))
    if "/markers/" in icon or "/mounts/" in icon:
        return _mount_word(base)
    return None


def classify(pack: str, chain: list[str], names: str, texture: str, wall: str = "") -> tuple[str, str]:
    """A trail's kind and the rule that said it, from its category chain (display names, root first, lower case),
    its dotted category path and its picture's file name (lower case)."""
    joined = " > ".join(chain)
    last = chain[-1] if chain else ""
    if pack.lower().startswith("heartzones") or wall.lower() in ("1", "true") or _NOT_A_ROUTE.search(joined) \
            or texture in ("boundary.png", "redline.png"):
        return NOT_A_ROUTE, "1: an outline, a boundary or a hit area"
    if "zipline" in joined or "zip line" in joined or ".mapt.zip" in names:
        return ZIPLINE, "2: a zipline"
    if "launch pad" in joined:
        return LAUNCH, "3: a launch pad"
    if "map traversal" in joined or _PORTAL.search(joined):
        return PORTAL, "4: a portal or a teleporter"
    edition = _EDITION.search(joined)
    if edition:
        mount = _mount_word(edition.group(1) or edition.group(2) or "")
        if mount in AIR_MOUNTS:
            return AIR, f"5: routes for the {mount}"
        return FOOT, f"8: routes of the {edition.group(1) or 'ground'} edition, ground"
    approach = "trail to adventure" in joined
    course = None if approach else _COURSE.search(joined)
    mount = _mount_word(last) if not approach else None
    if course:
        mount = _mount_word(course.group(1) or course.group(4) or "skimmer") or mount
    if mount in AIR_MOUNTS or _GLIDE.search(joined):
        return AIR, f"5: {mount or 'a glide or a flying mount'}, in the air"
    if not approach and ("beetle race" in joined or "roller beetle training" in joined):
        return MOUNT_RACE, "6: a roller beetle race"
    if mount is not None:
        return MOUNT_RACE, f"6: a {mount} course"
    if _JUMPING.search(joined) or ".jp." in names or names.startswith("legs.jp"):
        return JUMPING, "7: a jumping puzzle"
    return FOOT, "8: ground, by default"


def trl_sections(data: bytes) -> tuple[int, int, list[list[tuple[float, float, float]]]]:
    """A .trl file: its version, its map id and its sections of (x, height, z) points."""
    if len(data) < 8:
        return -1, 0, []
    version, map_id = struct.unpack_from("<ii", data, 0)
    count = (len(data) - 8) // 12
    floats = struct.unpack_from(f"<{count * 3}f", data, 8)
    sections: list[list[tuple[float, float, float]]] = []
    current: list[tuple[float, float, float]] = []
    for k in range(count):
        point = (floats[3 * k], floats[3 * k + 1], floats[3 * k + 2])
        if point == (0.0, 0.0, 0.0):
            if current:
                sections.append(current)
            current = []
        else:
            current.append(point)
    if current:
        sections.append(current)
    return version, map_id, sections


@dataclass
class PackTrail:
    """One Trail element of a pack: what it draws (the .trl file inside the archive), where, and what kind it is."""

    pack: str
    file: str
    map_id: int
    category: str
    kind: str
    rule: str
    bidirectional: bool = False
    sections: int = 0
    points: int = 0

    def to_row(self) -> list[Any]:
        return [self.pack, self.file, self.map_id, self.category, self.kind, self.rule, int(self.bidirectional),
                self.sections, self.points]

    @classmethod
    def from_row(cls, row: list[Any]) -> "PackTrail":
        return cls(str(row[0]), str(row[1]), int(row[2]), str(row[3]), str(row[4]), str(row[5]), bool(row[6]),
                   int(row[7]), int(row[8]))


@dataclass
class MountMarker:
    """A marker whose picture is a mount: "swap to <mount> here", at its place on its map."""

    pack: str
    map_id: int
    x: float
    y: float
    z: float
    mount: str

    def to_row(self) -> list[Any]:
        return [self.pack, self.map_id, round(self.x, 2), round(self.y, 2), round(self.z, 2), self.mount]

    @classmethod
    def from_row(cls, row: list[Any]) -> "MountMarker":
        return cls(str(row[0]), int(row[1]), float(row[2]), float(row[3]), float(row[4]), str(row[5]))


@dataclass
class Pack:
    """What one archive gave: its trails (each with its points' counts), its mount markers, and its problems."""

    name: str
    bytes: int
    trails: list[PackTrail] = field(default_factory=list)
    markers: list[MountMarker] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, Any]:
        kinds: dict[str, int] = {}
        for trail in self.trails:
            kinds[trail.kind] = kinds.get(trail.kind, 0) + 1
        mounts: dict[str, int] = {}
        for marker in self.markers:
            mounts[marker.mount] = mounts.get(marker.mount, 0) + 1
        return {"trails": len(self.trails), "trail files": len({t.file for t in self.trails}),
                "points": sum(t.points for t in {t.file: t for t in self.trails}.values()),
                "maps": len({t.map_id for t in self.trails}), "kinds": kinds, "mount markers": len(self.markers),
                "markers by mount": mounts}


def _attributes(raw: bytes) -> dict[str, str]:
    return {name.decode("ascii", "replace").lower(): html.unescape((a if a is not None else b).decode("utf-8", "replace"))
            for name, a, b in ((m.group(1), m.group(2), m.group(3)) for m in _ATTRIBUTE.finditer(raw))}


def _elements(data: bytes) -> Iterator[tuple[bool, str, dict[str, str], bool]]:
    for found in _ELEMENT.finditer(data):
        yield bool(found.group(1)), found.group(2).decode("ascii").lower(), _attributes(found.group(3)), \
            bool(found.group(4))


def read_pack(path: Path, *, with_points: bool = True) -> tuple[Pack, dict[str, tuple[int, list]]]:
    """One archive read: its trails and mount markers, and (``with_points``) every .trl file it names - (map id, the
    sections) by its path inside the archive, lower case with forward slashes."""
    path = Path(path)
    pack = Pack(path.name, path.stat().st_size)
    files: dict[str, tuple[int, list]] = {}
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        pack.problems.append(f"{path.name} is not an archive Compass can open: {exc}")
        return pack, files
    with archive:
        entries = {info.filename.replace("\\", "/").lower(): info for info in archive.infolist()}
        categories: dict[str, dict[str, str]] = {}
        trails: list[dict[str, str]] = []
        pois: list[dict[str, str]] = []
        for name in sorted(entries):
            if not name.endswith(".xml"):
                continue
            try:
                data = archive.read(entries[name])
            except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
                pack.problems.append(f"{name}: {exc}")
                continue
            stack: list[str] = []
            for closing, tag, attributes, self_closing in _elements(data):
                if tag == "markercategory":
                    if closing:
                        if stack:
                            stack.pop()
                        continue
                    stack.append(str(attributes.get("name") or "").lower())
                    category = categories.setdefault(".".join(stack), {})
                    category.update({k: v for k, v in attributes.items() if v})
                    if self_closing:
                        stack.pop()
                elif tag == "trail" and not closing:
                    trails.append(attributes)
                elif tag == "poi" and not closing:
                    pois.append(attributes)

        def inherited(path_: str, key: str) -> str:
            parts = path_.split(".")
            for k in range(len(parts), 0, -1):
                value = categories.get(".".join(parts[:k]), {}).get(key)
                if value:
                    return value
            return ""

        def chain_of(path_: str) -> list[str]:
            parts = path_.split(".")
            return [str(categories.get(".".join(parts[:k]), {}).get("displayname") or parts[k - 1]).strip().lower()
                    for k in range(1, len(parts) + 1)]

        for attributes in trails:
            category = str(attributes.get("type") or "").lower()
            file = str(attributes.get("traildata") or "").replace("\\", "/").lower()
            if not file:
                continue
            texture = (attributes.get("texture") or inherited(category, "texture")).replace("\\", "/").lower()
            chain = chain_of(category)
            kind, rule = classify(pack.name, chain, category, texture.rsplit("/", 1)[-1],
                                  attributes.get("iswall") or inherited(category, "iswall"))
            if file not in files and file in entries:
                try:
                    _, map_id, sections = trl_sections(archive.read(entries[file]))
                except (OSError, zipfile.BadZipFile, RuntimeError, struct.error) as exc:
                    pack.problems.append(f"{file}: {exc}")
                    continue
                files[file] = (map_id, sections)
            if file not in files:
                pack.problems.append(f"{file}: named by a trail, not in the archive")
                continue
            map_id, sections = files[file]
            pack.trails.append(PackTrail(pack.name, file, int(map_id), category, kind, rule,
                                         bidirectional="bidirectional" in " > ".join(chain),
                                         sections=len(sections), points=sum(len(s) for s in sections)))
        for attributes in pois:
            category = str(attributes.get("type") or "").lower()
            mount = icon_mount(inherited(category, "iconfile"))
            if mount is None:
                continue
            try:
                marker = MountMarker(pack.name, int(attributes.get("mapid") or 0), float(attributes["xpos"]),
                                     float(attributes["ypos"]), float(attributes["zpos"]), mount)
            except (KeyError, TypeError, ValueError):
                continue
            pack.markers.append(marker)
    if not with_points:
        files.clear()
    return pack, files


def the_packs(folder: Path) -> list[Path]:
    """Every pack in a folder, by name."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    from . import is_a_pack

    return sorted((p for p in folder.iterdir() if p.is_file() and is_a_pack(p)), key=lambda p: p.name.lower())


def read_packs(paths: Iterable[Path], *, with_points: bool = True) -> tuple[list[Pack], dict[tuple[str, str], tuple]]:
    """Every pack read: the packs, and every trail file's (map id, sections) by (pack, file)."""
    packs: list[Pack] = []
    points: dict[tuple[str, str], tuple] = {}
    for path in paths:
        pack, files = read_pack(Path(path), with_points=with_points)
        packs.append(pack)
        for file, value in files.items():
            points[(pack.name, file)] = value
    return packs, points


__all__ = ["MOUNTS", "MOUNT_NAMES", "AIR_MOUNTS", "KINDS", "GROUND_KINDS", "LINK_KINDS", "FOOT", "MOUNT_RACE",
           "ZIPLINE", "LAUNCH", "PORTAL", "JUMPING", "AIR", "NOT_A_ROUTE", "classify", "icon_mount", "trl_sections",
           "PackTrail", "MountMarker", "Pack", "read_pack", "read_packs", "the_packs"]
