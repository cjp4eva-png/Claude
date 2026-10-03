"""``python -m compass rotations status``: the builds pulled, when, and at which game build (rotation 1, section 1).

Read from builds.json and the build files only: no request, nothing written.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Iterable

from ..everywhere import CANNOT_READ_THE_PAGE
from ..words import counted
from . import REQUESTS_LOG, build_path, builds_path, folder


def _clock(stamp: Any) -> str:
    try:
        return _dt.datetime.fromisoformat(str(stamp)).astimezone().strftime("%d %b %H:%M")
    except (TypeError, ValueError):
        return "?"


def rotations_counts(counts: Any) -> str:
    """"rotations: 154 builds, 131 read, 23 cannot be read" - every build of every pick list, counted (block 43,
    section 3); the health page's refresh row and this command say the same words.  Builds a pass has not reached
    are said too ("2 not read yet")."""
    said = (f"rotations: {counted(int(counts.get('builds') or 0), 'build')}, {int(counts.get('read') or 0):,} read, "
            f"{int(counts.get('cannot be read') or 0):,} cannot be read")
    later = int(counts.get("not read yet") or 0)
    return said + (f", {later:,} not read yet" if later else "")


def lines(reference_dir: str | Path) -> Iterable[str]:
    path = builds_path(reference_dir)
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        yield f"no rotations read yet: {path} is not there (the refresh job reads them at its next pass)"
        return
    builds = said.get("builds") or {}
    characters = said.get("characters") or []
    if said.get("counts"):
        # Every build of every pick list (block 43, section 3), in the health page's own words.
        yield rotations_counts(said["counts"])
    # His pick decides a character's build, the match only orders its list (block 42, section 2(b)).
    yield (f"rotations at game build {said.get('game_build')}, made {_clock(said.get('made_at'))}: "
           f"{counted(sum(1 for b in builds.values() if b.get('file')), 'build')} read, "
           f"{sum(1 for c in characters if c.get('pick'))} of {counted(len(characters), 'character')} picked, "
           f"{sum(1 for c in characters if c.get('matched'))} with a build their bar matches first on their list; "
           f"Snow Crows' list of {(said.get('list') or {}).get('rows')} builds read {_clock((said.get('list') or {}).get('read_at'))}")
    for slug, build in sorted(builds.items(), key=lambda kv: (kv[1].get("profession") or "", kv[0])):
        if not build.get("file"):
            reason = build.get("cannot_read")
            yield f"  {build.get('name')}: " + (CANNOT_READ_THE_PAGE.format(reason=reason) if reason
                                                 else str(build.get("said")))
            continue
        made = {}
        try:
            made = json.loads(build_path(reference_dir, build["profession"], slug).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        loop = made.get("loop_in_the_log") or {}
        kind = " (a priority)" if made.get("loop_kind") == "priority" else ""
        yield (f"  {build.get('name')} ({build.get('profession')}): read {_clock(build.get('read_at'))} at game build "
               f"{build.get('game_build')}; the log's {int(build.get('dps') or 0):,} DPS; loop{kind} of "
               f"{counted(int(loop.get('steps') or 0), 'step')}, {loop.get('matched')} timed by the log - {build.get('said')}"
               # A build kept whose loop its log does not time says so on its row (block 44, section 1(h)).
               + (f" - {build['not_timed']}" if build.get("not_timed") else ""))
    for character in characters:
        choices = character.get("choices") or []
        pick = next((c.get("name") for c in choices if c.get("slug") == character.get("pick")), None)
        if pick:
            yield f"  {character['character']}: picked {pick}"
        elif choices:
            yield (f"  {character['character']}: no pick yet - {counted(len(choices), 'build')} to pick from, "
                   f"{choices[0].get('name')} first" + ("" if character.get("matched") else
                                                        f" ({character.get('sentence')})"))
        else:
            yield f"  {character['character']}: {character.get('sentence')}"
    log = folder(reference_dir) / REQUESTS_LOG
    if log.is_file():
        rows = log.read_text(encoding="utf-8").splitlines()[1:]
        yield f"requests.log: {counted(len(rows), 'request')} in all" + (f", the last {rows[-1].split(chr(9))[0]}" if rows else "")


__all__ = ["lines", "rotations_counts"]
