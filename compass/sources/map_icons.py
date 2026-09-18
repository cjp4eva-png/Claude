"""The game's own map icons, from the wiki, loaded once.

Block 4, section 3.1.  Both maps - the small one on the Command Center and the
map's own window - drew waypoints as dots, points of interest as triangles and
vistas as diamonds, which is nobody's idea of what those things look like.  The
wiki keeps the game's own icons as files, under exact names, in Category:Map
icons; this loads them once and every map draws with them afterwards.

**Once, and never again on a clock.**  Icons do not change: the cadence is zero,
which the store reads as "refreshes only with --force", and a game update is not
a reason either (``refresh_on_game_build`` is off).  One load, and then nothing
asks the wiki about them again.

**One file, with the pictures inside it.**  The reference store adopts one file
per dataset - it is what makes an adoption atomic, what the mirror publishes and
what a viewer's copy carries - so the seventeen pictures live inside
``icons.jsonl``, one line each, with the PNG's bytes base64-encoded beside its
kind.  Seventeen small PNGs come to about forty kilobytes; a folder of loose
files would have needed the pipeline, the publisher and the local copy all
taught a second shape for no gain.

The contract: every kind a map draws has a line here, and every line's bytes
really are a PNG.  ``compass.contracts`` checks both against the adopted copy.
"""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote

from gw2api.settings import Settings

from ..http import HttpClient
from ..pipeline import Fetched, ReferenceSource, RefreshError, Validation

#: Where the wiki hands over a file by its name, whatever it is called on disk.
FILE_PATH_URL = "https://wiki.guildwars2.com/wiki/Special:FilePath/{name}"

#: The kinds a map draws, and the wiki file that is the game's icon for each.
#: Every name here was seen in the wiki's Category:Map icons on 17 September.
#: A hero challenge and a mastery insight look different by region, so those
#: carry a region of their own; everything else is one picture.
ICONS: tuple[tuple[str, str, str], ...] = (
    # kind, region ("" when one picture serves), wiki file name
    ("waypoint", "", "Waypoint (map icon).png"),
    ("waypoint-contested", "", "Contested waypoint (map icon).png"),
    ("landmark", "", "Point of interest (map icon).png"),
    ("vista", "", "Vista (map icon).png"),
    ("hero", "", "Hero Challenge (map icon).png"),
    ("hero", "Heart of Thorns", "Hero Challenge (Heart of Thorns map icon).png"),
    ("heart", "", "Renown Heart (map icon).png"),
    ("mastery", "Tyria", "Mastery insight (Central Tyria) (map icon).png"),
    ("mastery", "Maguuma", "Mastery insight (Heart of Thorns) (map icon).png"),
    ("mastery", "Desert", "Mastery insight (Path of Fire) (map icon).png"),
    ("mastery", "Tundra", "Mastery insight (Icebrood Saga) (map icon).png"),
    ("mastery", "none", "Mastery insight (none) (map icon).png"),
    ("adventure", "", "Adventure (map icon).png"),
    ("dungeon", "", "Dungeon (map icon).png"),
    ("raid", "", "Raid (map icon).png"),
    ("strike", "", "Strike Mission (map icon).png"),
    ("puzzle", "", "Jumping puzzle.png"),
)

#: What the game's data calls a mastery region, against the region names above.
#: A region the data does not name falls back to "none", which is the icon the
#: game itself uses when it does not know either.
MASTERY_REGIONS = ("Tyria", "Maguuma", "Desert", "Tundra", "Jade", "Sky", "Unknown")

#: The first bytes of every PNG.  A wiki that hands back an error page instead
#: of a picture is caught here rather than on the screen.
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

#: Nobody draws an icon bigger than this; a file this size is not an icon.
MOST_BYTES = 512 * 1024


def key_of(kind: str, region: str = "") -> str:
    """``waypoint`` / ``hero:Heart of Thorns`` - how a drawing asks for one."""
    return f"{kind}:{region}" if region else str(kind)


def wanted_keys() -> tuple[str, ...]:
    """Every key the dataset must carry, in the order it is written."""
    return tuple(key_of(kind, region) for kind, region, _ in ICONS)


def url_for(name: str) -> str:
    return FILE_PATH_URL.format(name=quote(name.replace(" ", "_"), safe="()_.,'"))


class MapIconsSource(ReferenceSource):
    """The seventeen pictures, fetched once and written into one file."""

    name = "map-icons"
    kind = "http"
    group = "web"
    confidence = "confirmed"
    description = "The game's own map icons (waypoints, points of interest, vistas and the rest), from the wiki"
    live_filename = "icons.jsonl"
    #: Zero: once loaded it is never due again.  Icons do not change.
    default_cadence_days = 0
    default_auto_adopt = True
    #: And a game update is not a reason to ask the wiki for them either.
    refresh_on_game_build = False

    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http

    def client(self, settings: Settings) -> HttpClient:
        if self.http is None:
            self.http = HttpClient.from_settings(settings)
        return self.http

    def fetch(self, staging: Path, settings: Settings) -> Fetched:
        http = self.client(settings)
        rows: list[dict[str, Any]] = []
        for kind, region, filename in ICONS:
            url = url_for(filename)
            response = http.get(url, headers={"Accept": "image/png,image/*"})
            body = bytes(response.body or b"")
            if not body.startswith(PNG_MAGIC):
                raise RefreshError(f"{filename} did not come back as a PNG "
                                   f"({len(body):,} bytes from {url})")
            if len(body) > MOST_BYTES:
                raise RefreshError(f"{filename} is {len(body):,} bytes, which is not a map icon")
            rows.append({"key": key_of(kind, region), "kind": kind, "region": region,
                         "file": filename, "url": url, "bytes": len(body),
                         "sha256": hashlib.sha256(body).hexdigest(),
                         "png": base64.b64encode(body).decode("ascii"),
                         "source": "the wiki", "confidence": self.confidence})
        staging.mkdir(parents=True, exist_ok=True)
        target = staging / self.live_filename
        target.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return Fetched(path=target, origin="wiki Special:FilePath",
                       upstream_version=f"{len(rows)} icons {self.content_hash(target)[7:19]}")

    def validate(self, path: Path) -> Validation:
        result = Validation()
        found = {row["key"]: row for row in read_icons(path)}
        missing = [key for key in wanted_keys() if key not in found]
        if missing:
            result.problems.append(f"no picture for {', '.join(missing)}")
        for key, row in found.items():
            if not str(row.get("png") or ""):
                result.problems.append(f"{key} carries no picture")
                continue
            if not bytes_of(row).startswith(PNG_MAGIC):
                result.problems.append(f"{key} is not a PNG")
        result.counts = {"icons": len(found), "kinds": len({row["kind"] for row in found.values()}),
                         "bytes": sum(int(row.get("bytes") or 0) for row in found.values())}
        result.version = f"{len(found)} icons"
        return result


#: What the map data calls a place, against the icon it draws with.  A sector is
#: a name written across the zone and has no icon of its own.
PLACE_ICONS: dict[str, str] = {
    "waypoint": "waypoint", "vista": "vista", "landmark": "landmark",
    "hero challenge": "hero", "mastery point": "mastery", "heart": "heart",
    "adventure": "adventure",
}

#: The region whose hero challenges the game draws with the other icon.  The map
#: data's own region name for the Heart of Thorns maps.
THORNS_REGION = "Heart of Maguuma"


def key_for_place(kind: str, *, region: str = "", map_region: str = "") -> str:
    """Which icon this place draws with, or "" for one that has none.

    A hero challenge in the Heart of Maguuma is the Heart of Thorns icon, as it
    is in the game.  A mastery insight is its region's icon where the wiki has
    one, and "(none)" where it has not - which is the icon the game itself uses
    when it does not know the region either.
    """
    icon = PLACE_ICONS.get(str(kind or "").strip().lower(), "")
    if not icon:
        return ""
    if icon == "mastery":
        wanted = key_of("mastery", str(region or "").strip())
        return wanted if wanted in set(wanted_keys()) else key_of("mastery", "none")
    if icon == "hero" and str(map_region or "").strip() == THORNS_REGION:
        return key_of("hero", "Heart of Thorns")
    return key_of(icon)


def read_icons(path: str | Path) -> list[dict[str, Any]]:
    """Every line of an icons file; a line nobody can read is left out."""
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
        if isinstance(row, dict) and row.get("key"):
            rows.append(row)
    return rows


def bytes_of(row: dict[str, Any]) -> bytes:
    """One row's picture, as bytes."""
    try:
        return base64.b64decode(str(row.get("png") or ""), validate=True)
    except (ValueError, TypeError):
        return b""


def icons_path(reference_dir: str | Path) -> Path:
    return Path(reference_dir) / MapIconsSource.name / MapIconsSource.live_filename


class Icons:
    """The icons on this machine, read once and answered from memory.

    A window asks for one by kind and region; a kind with no picture of its own
    answers the plain one, and a mastery region nobody named answers "none" -
    which is the icon the game itself draws when it does not know either.
    """

    def __init__(self, rows: Iterable[dict[str, Any]] = ()) -> None:
        self.rows = {str(row.get("key")): dict(row) for row in rows}

    @classmethod
    def load(cls, reference_dir: str | Path) -> "Icons":
        return cls(read_icons(icons_path(reference_dir)))

    def __len__(self) -> int:
        return len(self.rows)

    @property
    def loaded(self) -> bool:
        return bool(self.rows)

    def row(self, kind: str, region: str = "") -> dict[str, Any] | None:
        found = self.rows.get(key_of(kind, region))
        if found is not None:
            return found
        if kind == "mastery":
            return self.rows.get(key_of("mastery", "none"))
        return self.rows.get(key_of(kind))

    def png(self, kind: str, region: str = "") -> bytes:
        row = self.row(kind, region)
        return bytes_of(row) if row else b""

    def keys(self) -> tuple[str, ...]:
        return tuple(self.rows)


__all__ = ["MapIconsSource", "ICONS", "MASTERY_REGIONS", "PNG_MAGIC", "FILE_PATH_URL", "Icons",
           "PLACE_ICONS", "THORNS_REGION", "key_of", "key_for_place", "wanted_keys", "url_for",
           "read_icons", "bytes_of", "icons_path"]
