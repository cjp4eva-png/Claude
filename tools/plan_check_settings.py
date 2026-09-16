"""The settings the pre-commit plan check runs on.

The hook runs the three acceptance plans and the Command Center's Do next lines
from a clean checkout of what is being committed, so that a plan which crashes
cannot land.  It ran them with no settings file at all, which means it found the
owner's own ``config.local.json`` and wrote to his live store: every commit
re-saved ``state/projects/projects.json`` and re-priced
``state/graph/currency-rates.json`` under him.  The written_at stamp moved at
04:12, 13:47 and 17:47 on 15 September, and nobody had touched a project.

That is the same fault as the route a served test window once wrote into his
Bolt - a program of mine writing his store because nothing told it not to - and
it fired on every single commit.

So the hook asks for these settings instead: his, with the key taken out, the
reference data still his and read only, and the state directory a throwaway copy
that the hook deletes when it is done.  The lines it prints are still the real
lines, off his real projects and his real archive.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

#: The state folders a plan and the Do next panel actually read: his projects,
#: the currency rates and routes the plans spend, his own recipes, and the
#: alerts the Command Center counts.  The recorder's two big folders - the
#: market series (253 MB) and the window's cache (43 MB) - are read by no plan,
#: and copying them on every commit would make the hook unbearable.
COPIED = ("projects", "graph", "recipes", "alerts", "ledger", "gw2app")

#: An environment variable nobody sets, so ``api_key_env`` cannot quietly hand
#: the key back after ``api_key`` has been taken out.
NO_KEY_ENV = "COMPASS_PLAN_CHECK_HAS_NO_KEY"

FILENAME = "config.plan-check.json"


def write_scratch_settings(into: Path, *, config: Path | None = None,
                           copied: tuple[str, ...] = COPIED, published: str = "") -> Path:
    """Write a settings file for one plan check, and return its path.

    ``into`` is a folder the caller made and will delete.  Nothing under the
    owner's state directory is opened for writing: the folders in ``copied`` are
    copied out of it, and everything the check writes lands in ``into``.
    """
    from gw2api.settings import find_config_file

    source = Path(config) if config else find_config_file(None)
    if source is None or not source.is_file():
        raise SystemExit("plan check: no config file was found to copy settings from.")
    raw = json.loads(source.read_text(encoding="utf-8"))

    into = Path(into)
    state = into / "state"
    state.mkdir(parents=True, exist_ok=True)

    his_state = Path(_expanded(raw.get("storage", {}).get("state_directory") or ""))
    for name in copied:
        folder = his_state / name
        if folder.is_dir():
            shutil.copytree(folder, state / name, dirs_exist_ok=True)

    raw["api_key"] = None
    raw["api_key_file"] = None
    raw["api_key_env"] = NO_KEY_ENV
    storage = dict(raw.get("storage") or {})
    storage["state_directory"] = str(state)
    storage["gap_database"] = str(into / "gaps.sqlite")
    storage["allow_delete"] = False
    # A scratch store never moves anything onto his NAS.
    storage["nas_directory"] = str(into / "nas-archive")
    # And never publishes onto it: off, unless the caller names a mirror to read.
    storage["published_directory"] = published
    raw["storage"] = storage
    logging = dict(raw.get("logging") or {})
    logging["directory"] = str(into / "logs")
    raw["logging"] = logging

    written = into / FILENAME
    written.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    return written


def _expanded(path: str) -> str:
    """``%UserProfile%`` and the rest, the way the settings loader expands them."""
    from gw2api.settings import expand_path

    return expand_path(path, None) if path else path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("into", help="a folder to write the settings and the scratch state into")
    parser.add_argument("--config", default=None, help="the settings to copy (default: the usual one)")
    args = parser.parse_args(argv)
    print(write_scratch_settings(Path(args.into), config=args.config))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    raise SystemExit(main())
