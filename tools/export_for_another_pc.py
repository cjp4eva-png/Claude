"""Put a clean copy of Compass, and the settings a viewer starts from, on the NAS.

    python tools/export_for_another_pc.py [--commit HEAD] [--to "N:/GW2 Compass/compass"]

Step 6: another PC gets Compass from the NAS, beside the mirror it reads.  The copy
is ``git archive`` of one commit - the code and the launchers, nothing else: no
state, no settings, no key, no logs - landed whole under ``<to>/<commit>/``, with
``config.viewer.json`` beside it and ``EXPORT.json`` saying which commit and the
SHA-256 of the archive it came from.  Every file is checked against the archive
after it lands.  The API key never leaves DEDICATED-PC: the template has none.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

#: What goes: the code and the launchers.
CODE = ("compass", "gw2api")
LAUNCHER_SUFFIXES = (".pyw", ".cmd")
DEFAULT_TO = "N:/GW2 Compass/compass"


def archive(commit: str, repo: Path = ROOT) -> tuple[str, bytes]:
    """The short commit and ``git archive`` of its code and launchers, as tar bytes."""
    sha = subprocess.run(["git", "rev-parse", "--short", commit], cwd=repo, capture_output=True, text=True,
                         check=True).stdout.strip()
    names = subprocess.run(["git", "ls-tree", "--name-only", sha], cwd=repo, capture_output=True, text=True,
                           check=True).stdout.splitlines()
    launchers = [n for n in names if n.endswith(LAUNCHER_SUFFIXES)]
    tar = subprocess.run(["git", "archive", "--format=tar", sha, "--", *CODE, *launchers], cwd=repo,
                         capture_output=True, check=True).stdout
    return sha, tar


def land(tar: bytes, target: Path, *, commit: str, template: dict) -> dict:
    """Extract whole beside, check every file, then give it its name."""
    landing = target.with_name(target.name + ".landing")
    if landing.exists():
        shutil.rmtree(landing)
    landing.mkdir(parents=True)
    expected: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(tar)) as bundle:
        for member in bundle.getmembers():
            if not member.isfile():
                continue
            data = bundle.extractfile(member).read()                        # type: ignore[union-attr]
            path = landing / member.name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            expected[member.name] = hashlib.sha256(data).hexdigest()
    mismatched = [name for name, digest in expected.items()
                  if hashlib.sha256((landing / name).read_bytes()).hexdigest() != digest]
    if mismatched:
        raise RuntimeError(f"{len(mismatched)} file(s) did not land whole, e.g. {mismatched[0]}")
    (landing / "config.viewer.json").write_text(json.dumps(template, indent=2) + "\n", encoding="utf-8")
    said = {"commit": commit, "tar_sha256": hashlib.sha256(tar).hexdigest(), "files": len(expected),
            "bytes": sum((landing / n).stat().st_size for n in expected),
            "exported_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
            "what": "git archive of this commit's code and launchers; config.viewer.json is the settings a PC "
                    "that only views starts from. No state, no settings of DEDICATED-PC's, no key, no logs."}
    (landing / "EXPORT.json").write_text(json.dumps(said, indent=2) + "\n", encoding="utf-8")
    if target.exists():
        shutil.rmtree(target)
    landing.rename(target)
    return said


def main(argv: list[str] | None = None) -> int:
    from compass.viewer import viewer_template

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--commit", default="HEAD")
    parser.add_argument("--to", default=DEFAULT_TO)
    args = parser.parse_args(argv)
    commit, tar = archive(args.commit)
    said = land(tar, Path(args.to) / commit, commit=commit, template=viewer_template())
    print(json.dumps({**said, "to": str(Path(args.to) / commit)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
