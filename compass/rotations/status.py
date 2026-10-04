"""``python -m compass rotations status``: the builds pulled, when, and at which game build (rotation 1, section 1).

Read from builds.json and the build files only: no request, nothing written.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Iterable

from ..words import counted
from . import REQUESTS_LOG, build_path, builds_path, cannot_read_words, folder


def _clock(stamp: Any) -> str:
    try:
        return _dt.datetime.fromisoformat(str(stamp)).astimezone().strftime("%d %b %H:%M")
    except (TypeError, ValueError):
        return "?"


#: The health page's order of the four sites in its rotations line (block 49, section 5, the design's words).
LINE_ORDER = ("Snow Crows", "aw2.help", "GuildJen", "MetaBattle")
#: The heading over the low intensity builds of a pick list (overlay 10 draws the same groups).
LOW_INTENSITY_HEADING = "low intensity"
WVW_HEADING = "WvW"


def sites_counts(by_site: Any, read_here: Any = None) -> str:
    """"rotations: Snow Crows 208 builds (196 read), aw2.help 73 (61 read), GuildJen 276 (150 read), MetaBattle 333
    (280 read)" - the four sites' builds of the pick lists and how many have a rotation on the strip (block 49,
    section 5); a site not read on this PC yet says so."""
    from ..everywhere import SITE_COUNTS, SITE_COUNTS_FIRST, SITE_NOT_READ_YET

    parts = []
    for index, site in enumerate(LINE_ORDER):
        counts = (by_site or {}).get(site) or (read_here or {}).get(site)
        if not counts:
            parts.append(SITE_NOT_READ_YET.format(site=site))
            continue
        words = SITE_COUNTS_FIRST if index == 0 else SITE_COUNTS
        parts.append(words.format(site=site, builds=int(counts.get("builds") or 0), read=int(counts.get("read") or 0)))
    return "rotations: " + ", ".join(parts)


def groups(choices: Iterable[Any]) -> list[tuple[str, list[Any]]]:
    """A pick list in its groups, as the add-on draws it (block 49, sections 3 and 5): "low intensity" over the low
    intensity builds, then one heading a specialisation."""
    found: list[tuple[str, list[Any]]] = []
    for choice in choices:
        heading = LOW_INTENSITY_HEADING if choice.get("low_intensity") else str(choice.get("specialisation") or "")
        if not found or found[-1][0] != heading:
            found.append((heading, []))
        found[-1][1].append(choice)
    return found


def rotations_counts(counts: Any) -> str:
    """"rotations: 154 builds, 131 read, 23 cannot be read" - every build of every pick list, counted (block 43,
    section 3); the health page's refresh row and this command say the same words.  Builds a pass has not reached
    are said too ("2 not read yet")."""
    said = (f"rotations: {counted(int(counts.get('builds') or 0), 'build')}, {int(counts.get('read') or 0):,} read, "
            f"{int(counts.get('cannot be read') or 0):,} cannot be read")
    later = int(counts.get("not read yet") or 0)
    return said + (f", {later:,} not read yet" if later else "")


def lines(reference_dir: str | Path, lists: bool = False) -> Iterable[str]:
    path = builds_path(reference_dir)
    try:
        said = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        yield f"no rotations read yet: {path} is not there (the refresh job reads them at its next pass)"
        return
    builds = said.get("builds") or {}
    characters = said.get("characters") or []
    if said.get("counts_by_site"):
        # Every build of every pick list by its site (block 49, section 5), in the health page's own words - a site
        # read but not yet in the pick lists with its own copy's counts.
        from .site_source import SITE_SOURCES, site_index

        here = {cls.site: site_index(reference_dir, cls).get("counts") for cls in SITE_SOURCES}
        yield sites_counts(said["counts_by_site"], {k: v for k, v in here.items() if v})
    elif said.get("counts"):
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
            # "page", or "log" when its log is what is missing (block 47, (b)).
            yield f"  {build.get('name')}: " + (cannot_read_words(build) or str(build.get("said")))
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
        wvw = character.get("choices_wvw") or []
        pick = next((c.get("words") or c.get("name") for c in choices + wvw if c.get("slug") == character.get("pick")),
                    None)
        apart = f", {counted(len(wvw), 'WvW build')} apart" if wvw else ""
        if pick:
            yield f"  {character['character']}: picked {pick}"
        elif choices or wvw:
            first = (choices or wvw)[0]
            yield (f"  {character['character']}: no pick yet - {counted(len(choices), 'build')} to pick from{apart}, "
                   f"{first.get('words') or first.get('name')} first" + ("" if character.get("matched") else
                                                                        f" ({character.get('sentence')})"))
        else:
            yield f"  {character['character']}: {character.get('sentence')}"
        if lists:
            # The pick list as the add-on draws it (block 49, section 5): its groups, each entry's words.
            for heading, entries in groups(choices) + ([(WVW_HEADING, wvw)] if wvw else []):
                yield f"    {heading}"
                for choice in entries:
                    yield f"      {choice.get('words') or choice.get('name')}"
    log = folder(reference_dir) / REQUESTS_LOG
    if log.is_file():
        rows = log.read_text(encoding="utf-8").splitlines()[1:]
        yield f"requests.log: {counted(len(rows), 'request')} in all" + (f", the last {rows[-1].split(chr(9))[0]}" if rows else "")


__all__ = ["lines", "rotations_counts", "sites_counts", "groups", "LINE_ORDER", "LOW_INTENSITY_HEADING",
           "WVW_HEADING"]
