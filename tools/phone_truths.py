"""The phone's truths on his real data, never on his store (phone 1).

    python tools/phone_truths.py store <folder>          # a scratch store: his state copied, his archive
                                                          # and reference read only, no key
    python tools/phone_truths.py areas --config <file>   # section 1: every keyed area, recorded mode
    python tools/phone_truths.py ask --config <file> <tool> [name=value ...]   # one look-up, in process
    python tools/phone_truths.py six --config <file>     # his six questions, word for word
    python tools/phone_truths.py coverage --config <file>  # every keyed address and record kind, with its look-up
    python tools/phone_truths.py keysearch <path> ...    # no part of his key in any of these files

Everything runs on scratch settings: the state is a copy made here, the key is
null (``api_key_env`` names a variable nobody sets), the tile cache, the logs, the
gap database, the NAS, the mirror and the drop archive all point inside the
folder.  His archive and his reference data are read where they are and never
written.  Every process this starts has its web proxy pointed at a closed port,
so nothing here reaches the internet: the live layer answers from Compass's
records, which is what "recorded mode" means.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

#: His store, read only.
HIS = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "GW2Compass"

#: The folders of his state a question never reads, or reads as a cache it rebuilds.
SKIPPED = (("window", "engine-profile"), ("window", "profile"), ("window", "browser-profile"),
           ("market", "index"))

#: No process of these truths reaches the internet.
CLOSED = "http://127.0.0.1:9"


def no_internet() -> None:
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        os.environ[name] = CLOSED
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"


def make_store(into: Path) -> Path:
    """His state copied into ``into``, and settings that write nowhere but there."""
    from compass.mcp.world import StateCopy

    into = Path(into).resolve()
    state = into / "state"
    started = time.perf_counter()
    copy = StateCopy(HIS / "state", state)
    copy._skipped = lambda relative: (any(relative[:len(f)] == f for f in SKIPPED)  # noqa: SLF001
                                      or relative[-1].endswith((".lock", ".pid", ".tmp")))
    copied = copy.top_up()
    raw = {
        "api_key": None, "api_key_file": None, "api_key_env": "COMPASS_PHONE_TRUTHS_HAVE_NO_KEY",
        "features": [],
        "storage": {"directory": str(HIS / "archive"), "gap_database": str(into / "gaps.sqlite"),
                    "state_directory": str(state), "nas_directory": str(into / "nas-archive"),
                    "published_directory": "", "allow_delete": False},
        "logging": {"directory": str(into / "logs"), "console": False},
        "drops": {"archive_path": str(into / "no-blackbox" / "archive.db"),
                  "live_archive_path": str(into / "no-blackbox" / "live.db"),
                  "backups_directory": str(into / "no-blackbox" / "archives")},
        "market": {"watchlist_file": str(into / "config" / "watchlist.json")},
        "viewer": {"local_copy_directory": ""},
        "reference": {"directory": str(HIS / "reference"), "tiles_directory": str(into / "tiles"),
                      "local_files_directory": str(into / "nas"), "urls": {"estreya": "", "wardrobe": ""}},
        "window": {"port": 8791, "position_port": 0},
    }
    config = into / "config.phone-truths.json"
    config.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    print(f"copied {copied:,} files of his state in {time.perf_counter() - started:.1f} s into {state}")
    return config


def settings_of(config: str | Path) -> Any:
    from gw2api.settings import load_settings

    settings = load_settings(str(config))
    if settings.api_key:
        raise SystemExit("these truths run with no key; the settings named one")
    return settings


def world_of(config: str | Path) -> tuple[Any, Any]:
    """A warm world on the scratch store, and its questions, in this process."""
    from compass.mcp.tools import Questions
    from compass.mcp.world import World

    settings = settings_of(config)
    world = World(settings)
    questions = Questions(world, health_settings=settings)
    started = time.perf_counter()
    world.start()
    world.wait_ready(900)
    print(f"world loaded in {time.perf_counter() - started:.1f} s (loaded={world.loaded}, error={world.error!r})",
          flush=True)
    return world, questions


def ask(questions: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    tool = next(t for t in questions.tools() if t.name == name)
    started = time.perf_counter()
    answer = tool.handler(arguments)
    answer = dict(answer)
    answer["_seconds"] = round(time.perf_counter() - started, 2)
    return answer


def show(answer: dict[str, Any], rows: int = 12) -> None:
    print("SPOKEN:", answer.get("spoken"))
    print("READ:", json.dumps(answer.get("read"), ensure_ascii=False, default=str)[:1500])
    for row in (answer.get("rows") or [])[:rows]:
        print("  ROW", json.dumps(row, ensure_ascii=False, default=str)[:400])
    more = len(answer.get("rows") or []) - rows
    if more > 0:
        print(f"  ... {more:,} more rows")
    print("SECONDS:", answer.get("_seconds"))


def key_search(paths: list[str]) -> int:
    """Every file under the paths, searched for any 12-character piece of his real key.

    The key is read the way the pre-commit hook reads it (compass.keyguard), kept in
    memory and never printed; a hit names the file and the line only.
    """
    from compass.keyguard import hits, real_keys

    keys = real_keys()
    files = []
    for raw in paths:
        path = Path(raw)
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(p for p in path.rglob("*") if p.is_file())
    if not keys:
        print(f"key search: no real key can be read on this PC; {len(files):,} files not compared")
        return 0
    found = hits(files, keys)
    size = sum(p.stat().st_size for p in files if p.exists())
    print(f"key search: {len(files):,} files, {size:,} bytes, searched for every 12-character piece of the key: "
          f"{len(found)} hit(s)")
    for where, line in found:
        print(f"  HIT {where} line {line}")
    return 1 if found else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("store")
    one.add_argument("folder")
    for name in ("areas", "six", "coverage"):
        more = sub.add_parser(name)
        more.add_argument("--config", required=True)
    asking = sub.add_parser("ask")
    asking.add_argument("--config", required=True)
    asking.add_argument("tool")
    asking.add_argument("arguments", nargs="*")
    searching = sub.add_parser("keysearch")
    searching.add_argument("paths", nargs="+")
    args = parser.parse_args(argv)
    no_internet()
    if args.command == "store":
        print(make_store(Path(args.folder)))
        return 0
    if args.command == "keysearch":
        return key_search(args.paths)
    if args.command == "areas":
        from tools.phone_truth_areas import run as areas

        return areas(settings_of(args.config))
    world, questions = world_of(args.config)
    try:
        if args.command == "ask":
            arguments = dict(a.split("=", 1) for a in args.arguments)
            show(ask(questions, args.tool, arguments), rows=40)
        elif args.command == "six":
            from tools.phone_truth_six import run as six

            return six(questions)
        elif args.command == "coverage":
            from tools.phone_truth_coverage import run as coverage

            return coverage(questions)
    finally:
        world.close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
