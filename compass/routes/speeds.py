"""HIS SPEEDS, MEASURED FROM HIS OWN ROWS AS HE RIDES (block 45, section 1(h); his 292's 5; the route facts' part 2.2).

The way is worked out in seconds at his own speed for the mount he rides.  Block 44 held five numbers in the code -
on foot 6.77 m/s, skyscale 15.64, skimmer 20.93, roller beetle 30.54, warclaw 16.38 - and every other mount at the
foot speed; now each mount's speed is measured from his own positions as he rides it, the way the facts measured the
skyscale, and kept in his state (``state\\routes\\speeds.json``, beside nothing else: the PC where the game runs keeps
its own), so a mount he rides for the first time gets its own speed within the hour:

* PAIRS of his rows: two rows of one character in a row, on one map, on the same mount (the record has the mount
  since 23 September; a row with none is never measured), 0.5 to 1.5 s apart;
* MOVING: a pair at 1 to 150 m a second over the ground (across - his height left out);
* STEADY STRETCHES: five moving pairs or more in a row - starting, stopping and turning on the spot left out;
* HIS SPEED on a mount: the metres over all its steady stretches by their seconds.  Beside it, for the record, the
  middle (the median) of its moving pairs - it counts every slow second of turning and climbing, so it is slower.

A ground mount with no steady stretch of his yet goes at the foot speed - his own measured foot speed - and a flying
mount with none at the other flyer's measured speed, the griffon at the skyscale's (block 46, (d)); the file says it
has none, and the health page's table says so ("griffon: the skyscale's 15.64 m/s until your own rows measure it").
Nothing here is a record kind: it is worked out from the positions record and written over each time.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import os
from pathlib import Path
from statistics import median
from typing import Any, Iterable, Mapping, Sequence

#: The folder and the file under his state.
DIRNAME = "routes"
FILENAME = "speeds.json"
#: A pair of rows is measured when they lie this far apart in time (seconds).
PAIR_SECONDS = (0.5, 1.5)
#: ...and it is a moving pair at this speed over the ground (metres a second).
MOVING_MPS = (1.0, 150.0)
#: A steady stretch: this many moving pairs in a row, or more.
STEADY_PAIRS = 5
#: How often the PC where the game runs measures again (the route's own rows grow while he plays).
MEASURE_EVERY_S = 3600.0
#: Mumble's mount numbers, on foot first (compass.route.MOUNT_NAMES's).
NAMES = {0: "on foot", 1: "Jackal", 2: "Griffon", 3: "Springer", 4: "Skimmer", 5: "Raptor", 6: "Roller Beetle",
         7: "Warclaw", 8: "Skyscale", 9: "Skiff", 10: "Siege Turtle"}


def path_of(state_dir: str | Path) -> Path:
    return Path(state_dir) / DIRNAME / FILENAME


def measure(rows_by_map: Mapping[int, Sequence[Sequence[Any]]]) -> dict[int, dict[str, Any]]:
    """Each mount's numbers from his rows (``compass.routes.source.his_rows``: by map, (character, seconds, x, y, z,
    mount) in time order per character): pairs, moving pairs, the steady stretches' count, seconds and metres, the
    speed over them, and the median of the moving pairs.  Only the mounts with a row."""
    counted: dict[int, dict[str, Any]] = {}

    def of(mount: int) -> dict[str, Any]:
        return counted.setdefault(mount, {"pairs": 0, "moving": [], "stretches": 0, "seconds": 0.0, "metres": 0.0})

    run: list[tuple[float, float]] = []              # the moving pairs in a row: (seconds, metres)
    run_mount: int | None = None

    def close() -> None:
        if run_mount is not None and len(run) >= STEADY_PAIRS:
            mine = of(run_mount)
            mine["stretches"] += 1
            mine["seconds"] += sum(s for s, _ in run)
            mine["metres"] += sum(m for _, m in run)

    for rows in rows_by_map.values():
        # Consecutive rows: a pair that breaks the run (another character, another mount, a gap, standing) ends it.
        for a, c in zip(rows, rows[1:]):
            mount = a[5]
            gap = c[1] - a[1]
            if a[0] != c[0] or mount is None or c[5] != mount or not (PAIR_SECONDS[0] <= gap <= PAIR_SECONDS[1]):
                close()
                run, run_mount = [], None
                continue
            mine = of(int(mount))
            mine["pairs"] += 1
            across = math.hypot(c[2] - a[2], c[4] - a[4])
            if not (MOVING_MPS[0] <= across / gap <= MOVING_MPS[1]):
                close()
                run, run_mount = [], None
                continue
            mine["moving"].append(across / gap)
            if run_mount != int(mount):
                close()
                run, run_mount = [], int(mount)
            run.append((gap, across))
        close()
        run, run_mount = [], None
    said: dict[int, dict[str, Any]] = {}
    for mount, mine in sorted(counted.items()):
        moving = mine.pop("moving")
        said[mount] = {"name": NAMES.get(mount, f"mount {mount}"), "pairs": mine["pairs"], "moving pairs": len(moving),
                       "median of the moving pairs": round(median(moving), 2) if moving else None,
                       "steady stretches": mine["stretches"], "steady seconds": round(mine["seconds"], 1),
                       "steady metres": round(mine["metres"], 1),
                       "speed": round(mine["metres"] / mine["seconds"], 2) if mine["seconds"] else None}
    return said


def table_of(measured: Mapping[int, Mapping[str, Any]]) -> dict[int, float]:
    """The speeds the route uses: each mount with a steady stretch of his, by its number."""
    return {int(mount): float(row["speed"]) for mount, row in measured.items() if row.get("speed")}


#: The speeds table's words (block 46, (d)): a flyer with no rows of his - "griffon: the skyscale's 15.64 m/s until your
#: own rows measure it" (the design's words); the ground mounts with none, together, at the foot speed.
OWN_WORDS = "{name}: {mps:.2f} m/s"
FLYER_WORDS = "{name}: the {other}'s {mps:.2f} m/s until your own rows measure it"
GROUND_WORDS = "{names}: the foot speed, {mps:.2f} m/s, until your own rows measure {them}"


def table_words(speeds: Mapping[int, float]) -> list[str]:
    """The table the route works his ways out at, a line each, on foot first: a mount his rows measured, its speed; a
    flying mount with none, the other flyer's (compass.route.speed_of); the ground mounts with none, the foot speed."""
    from ..route import FOOT_MPS, OTHER_FLYER, speed_of

    foot = speeds.get(0) or FOOT_MPS
    lines = [OWN_WORDS.format(name=NAMES[0], mps=foot)]
    waiting: list[str] = []
    for mount in sorted(m for m in NAMES if m):
        name = NAMES[mount].lower()
        if speeds.get(mount):
            lines.append(OWN_WORDS.format(name=name, mps=speeds[mount]))
        elif mount in OTHER_FLYER and speeds.get(OTHER_FLYER[mount]):
            lines.append(FLYER_WORDS.format(name=name, other=NAMES[OTHER_FLYER[mount]].lower(),
                                            mps=speed_of(mount, speeds)))
        else:
            waiting.append(name)
    if waiting:
        lines.append(GROUND_WORDS.format(names=", ".join(waiting), mps=foot,
                                         them="them" if len(waiting) > 1 else "it"))
    return lines


def write(state_dir: str | Path, measured: Mapping[int, Mapping[str, Any]], *, rows_through: str = "",
          now: _dt.datetime | None = None) -> Path:
    """The file, written over (beside and renamed in)."""
    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    path = path_of(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    said = {"what": ("his speeds, measured from his own positions as he rides: the metres over every steady stretch "
                     "(five moving seconds or more in a row) by their seconds, for each mount he has rows on; a mount "
                     "with none goes at the foot speed (block 45, section 1(h))"),
            "measured_at": now.isoformat(), "rows_through": rows_through,
            "mounts": {str(mount): dict(row) for mount, row in sorted(measured.items())}}
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(said, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(part, path)
    return path


def read(state_dir: str | Path) -> dict[int, float] | None:
    """The speeds kept, or None when none were measured on this PC yet (the code's own table stands then)."""
    try:
        said = json.loads(path_of(state_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    mounts = said.get("mounts") if isinstance(said, dict) else None
    if not isinstance(mounts, dict):
        return None
    try:
        return table_of({int(k): v for k, v in mounts.items() if isinstance(v, Mapping)}) or None
    except (TypeError, ValueError):
        return None


def measure_and_keep(state_dir: str | Path, *, now: _dt.datetime | None = None) -> dict[int, float]:
    """His rows read, every mount measured, the file written: the table the route uses."""
    from .source import his_rows

    rows = his_rows(state_dir)
    newest = max((r[1] for found in rows.values() for r in found), default=None)
    measured = measure(rows)
    write(state_dir, measured, now=now,
          rows_through=_dt.datetime.fromtimestamp(newest, tz=_dt.timezone.utc).isoformat() if newest else "")
    return table_of(measured)


__all__ = ["DIRNAME", "FILENAME", "PAIR_SECONDS", "MOVING_MPS", "STEADY_PAIRS", "MEASURE_EVERY_S", "NAMES", "path_of",
           "measure", "table_of", "OWN_WORDS", "FLYER_WORDS", "GROUND_WORDS", "table_words", "write", "read",
           "measure_and_keep"]
