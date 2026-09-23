"""The API key guard, for the pre-commit hook (block 15, section 1a).

    python tools/key_guard.py

Reads his real key the way Compass does, never prints it, and scans every file
git tracks for a window of it.  One line, with the hook's own prefix; answers 1
on a hit, naming the file and the line.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from compass.keyguard import guard  # noqa: E402


def main() -> int:
    ok, line = guard()
    print(f"pre-commit: {line}")
    return 0 if ok else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
