"""What the tests of block 53 (every PC with an API key reads its own account) share: made snapshots in the recorder's
shape, a PC that only views with or without a key, and this PC named CHINO-DESKTOP for a test.

Nothing here reaches the real API: a viewer's reads go to the scratch API of test_the_key_in_the_window on 127.0.0.1
with its made-up key, and every folder is the test's own.
"""

from __future__ import annotations

import datetime as _dt
import gzip
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from gw2api.settings import _validate, settings_from_values

from compass.processes import MACHINE_NAME_ENV

UTC = _dt.timezone.utc
T0 = _dt.datetime(2026, 10, 7, 22, 30, tzinfo=UTC)


def hhmm(at: _dt.datetime) -> str:
    return at.astimezone().strftime("%H:%M")


def a_snapshot(folder: Path, when: _dt.datetime, rows: list[dict], *, name: str, machine: str = "") -> Path:
    """One finished snapshot in the recorder's shape, named as every writer names it."""
    day = folder / when.strftime("%Y-%m-%d")
    day.mkdir(parents=True, exist_ok=True)
    path = day / f"{when:%H%M%S}-{name}.jsonl.gz"
    header = {"started_at": when.isoformat(), **({"machine": machine} if machine else {})}
    with gzip.open(path, "wt", encoding="utf-8") as out:
        out.write(json.dumps({"_compass": header}) + "\n")
        for row in rows:
            out.write(json.dumps(row) + "\n")
        out.write(json.dumps({"_compass_end": {"complete": True, "records": len(rows)}}) + "\n")
    return path


def holdings(count: int, item: int = 100) -> list[dict]:
    return [{"kind": "area", "area": area, "observed": True} for area in ("materials", "bank", "shared")] + \
        [{"item_id": item, "count": count, "location": "bank"}]


def viewer_settings(root: Path, *, key: str | None, base_url: str = "http://127.0.0.1:9", **storage: str):  # noqa: ANN201
    """A PC that only views (its reference inside the mirror), with or without a key, every folder the test's own."""
    mirror = root / "mirror"
    (mirror / "archive").mkdir(parents=True, exist_ok=True)
    (mirror / "reference").mkdir(parents=True, exist_ok=True)
    raw = {
        "viewer": {"local_copy_directory": ""},
        "market": {"watchlist_file": str(root / "config" / "watchlist.json")},
        "features": [], "api_key": key, "api_key_env": "COMPASS_TEST_VIEWER_HAS_NO_KEY",
        "api": {"base_url": base_url},
        "retry": {"first_delay_seconds": 0.05, "max_delay_seconds": 0.1, "jitter": False},
        "storage": {"directory": str(mirror / "archive"), "gap_database": str(root / "gaps.sqlite"),
                    "state_directory": str(root / "state"), "published_directory": str(mirror),
                    "nas_directory": str(root / "nas-archive"), "keeper_directory": "", **storage},
        "logging": {"directory": str(root / "logs"), "console": False},
        "reference": {"directory": str(mirror / "reference"), "local_files_directory": str(root / "nas"),
                      "tiles_directory": str(root / "tiles"), "check_contracts": False,
                      "urls": {"estreya": "", "wardrobe": ""}},
        "drops": {"archive_path": str(root / "blackbox" / "archive.db"),
                  "live_archive_path": str(root / "blackbox" / "live.db"),
                  "backups_directory": str(root / "blackbox" / "archives")},
    }
    return settings_from_values(_validate(raw, "(test)"), env={}, source="(test)")


def named(test: unittest.TestCase, machine: str = "CHINO-DESKTOP") -> None:
    """This PC is ``machine`` for the length of the test."""
    patch = mock.patch.dict(os.environ, {MACHINE_NAME_ENV: machine})
    patch.start()
    test.addCleanup(patch.stop)


def a_viewer_window(test: unittest.TestCase, root: Path, *, key: str | None, base_url: str = "http://127.0.0.1:9"):  # noqa: ANN201
    """A Compass window on a PC that only views, its graph made from the tests' small world, no account read yet."""
    from compass.graph import Graph
    from compass.server import AppState

    from tests.test_graph import build_world

    app = AppState(viewer_settings(root / "chino", key=key, base_url=base_url))
    test.addCleanup(app._stop.set)
    ref, market = build_world(root / "world")
    app.graph = Graph(ref, market)
    return app
