"""No part of his API key in any file git tracks (block 15, section 1a; list item 93).

Commit ea4a2b5 (15 September) wrote the first 36 characters of the owner's real
key into a test as the ``api_key`` of a made-up settings file, and it sat there
for six days and one push.  Half a key opens nothing; none of it belongs there.

The guard reads the real key at that moment the way Compass itself reads it -
from the settings file ``config.local.json`` names, on its own line, in a file
it points at, or in the environment variable it names - keeps it in memory,
never writes it anywhere and never prints it, and looks for any 12-character
window of it in every file ``git ls-files`` names.  A hit names the file and the
line, not the key.  Where no key can be read (a PC that only views, the suite)
or where the code is not a git checkout (the NAS export), it says so in one line
and passes: a guard that has nothing to compare has not failed.

It runs on every commit, first thing in the pre-commit hook (the key was
committed in a test file, which touches no plan, so the plan check would never
have seen it), and in ``check``.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Iterable, Mapping

#: How much of the key is enough to count as the key.  Twelve characters of a
#: 72-character key are three thousand million million chances against.
WINDOW = 12

#: The guard's own words.  Never the key, never a window of it.
NO_KEY = "api key guard: no real key can be read on this PC, so there is nothing to compare"
NOT_A_CHECKOUT = "api key guard: not a git checkout, so there is nothing to scan"
CLEAN = "api key guard: no part of your API key is in any of the {files:,} tracked files"
HIT = "api key guard: REFUSED - a part of your API key is in {where}"


def real_keys(settings_path: str | os.PathLike[str] | None = None,
              env: Mapping[str, str] | None = None) -> list[str]:
    """The real key(s) as Compass reads them now: from the settings file
    config.local.json names by default, and from ``settings_path`` when one is
    given - the key's own line, the file it points at, or the environment
    variable it names, in that order, as gw2api.settings resolves it.  Read
    straight from the file, so the suite's path guard (which refuses his
    settings whole, and rightly) does not blind the guard.  Kept in memory only;
    an unreadable settings file is no key."""
    import json

    from gw2api.settings import find_config_file

    env = os.environ if env is None else env
    found: list[str] = []
    candidates: list[Path] = []
    default = find_config_file(None, env=env)
    if default is not None:
        candidates.append(default)
    if settings_path:
        candidates.append(Path(settings_path))
    for path in candidates:
        try:
            if not path.is_file():
                continue
            values = json.loads(path.read_text(encoding="utf-8"))
            key = _key_of(values if isinstance(values, dict) else {}, env)
        except Exception:                                # noqa: BLE001 - no key is no key
            continue
        if len(key) >= WINDOW and key not in found:
            found.append(key)
    return found


def _key_of(values: Mapping[str, object], env: Mapping[str, str]) -> str:
    """The key a settings file's values resolve to, the way Compass resolves them."""
    from gw2api.settings import DEFAULT_KEY_ENV

    own = str(values.get("api_key") or "").strip()
    if own:
        return own
    named = str(values.get("api_key_file") or "").strip()
    if named:
        path = Path(named).expanduser()
        return path.read_text(encoding="utf-8").strip() if path.is_file() else ""
    return str(env.get(str(values.get("api_key_env") or DEFAULT_KEY_ENV) or "") or "").strip()


def windows(key: str, size: int = WINDOW) -> list[bytes]:
    """Every distinct ``size``-character window of the key, as bytes."""
    key = str(key or "")
    if len(key) < size:
        return []
    seen: list[bytes] = []
    for start in range(len(key) - size + 1):
        piece = key[start:start + size].encode("utf-8")
        if piece not in seen:
            seen.append(piece)
    return seen


def repo_root(start: str | os.PathLike[str] | None = None) -> Path | None:
    """The folder holding ``.git`` above ``start`` (this file's folder by default),
    or None: an export on the NAS is not a checkout."""
    here = Path(start or Path(__file__).resolve().parent)
    for folder in (here, *here.parents):
        if (folder / ".git").exists():
            return folder
    return None


def tracked_files(root: Path) -> list[Path] | None:
    """Every file git tracks under ``root``, or None when git cannot say."""
    try:
        done = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True,
                              check=False, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    names = [one for one in done.stdout.decode("utf-8", "replace").split("\0") if one]
    return [root / name for name in names]


def hits(files: Iterable[Path], keys: Iterable[str], *, root: Path | None = None) -> list[tuple[str, int]]:
    """Every file holding a window of a key, with the line the first one is on.

    The file is read as bytes, so a binary file is scanned like any other, and
    the answer never carries the key: the path and a line number, no more.
    """
    pieces = [piece for key in keys for piece in windows(key)]
    found: list[tuple[str, int]] = []
    if not pieces:
        return found
    for path in files:
        try:
            data = Path(path).read_bytes()
        except OSError:
            continue
        at = min((data.find(piece) for piece in pieces if piece in data), default=-1)
        if at < 0:
            continue
        line = data.count(b"\n", 0, at) + 1
        said = Path(path)
        if root is not None:
            try:
                said = said.relative_to(root)
            except ValueError:
                pass
        found.append((said.as_posix(), line))
    return found


def guard(settings_path: str | os.PathLike[str] | None = None, *,
          env: Mapping[str, str] | None = None,
          root: Path | None = None, keys: list[str] | None = None) -> tuple[bool, str]:
    """Whether the tracked files are clean, and the one line that says so.

    ``keys`` and ``root`` are for the tests; the hook and ``check`` read the
    real key and find the checkout themselves.
    """
    keys = real_keys(settings_path, env) if keys is None else keys
    if not keys:
        return True, NO_KEY
    root = root or repo_root()
    files = tracked_files(root) if root is not None else None
    if files is None:
        return True, NOT_A_CHECKOUT
    found = hits(files, keys, root=root)
    if found:
        where = ", ".join(f"{path} line {line}" for path, line in found)
        return False, HIT.format(where=where)
    return True, CLEAN.format(files=len(files))


__all__ = ["WINDOW", "NO_KEY", "NOT_A_CHECKOUT", "CLEAN", "HIT", "real_keys", "windows",
           "repo_root", "tracked_files", "hits", "guard"]
