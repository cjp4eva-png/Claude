"""Story progress per character, and how long the rest takes (phone 1, section 3b).

His words, 27 September 18:2x: gw2.app shows the chapter each character is in
"not for visions of eternity but it does for the rest of the game PER CHARACTER".
So this answers, for every story season:

* **Seasons with the game's own steps** (My Story to Secrets of the Obscure, and
  Janthir Wilds' first eleven chapters): each character's finished steps come
  from the game (``/v2/characters/:id/quests``, servers first, Compass's record
  second); the chapter it is in is the first chapter, in the season's order,
  with a step it has not done; what is left is every step after that.
* **Chapters the game keeps no steps for** (all of Visions of Eternity, the last
  nine of Janthir Wilds): the game has no quest for them, so no character's list
  can hold one.  The ACCOUNT's furthest chapter comes from the chapter
  achievements (each chapter's completion achievement carries its own name);
  the character is said as not known, and from now on it is learned from
  Compass's positions: the first time a character stands in one of that
  chapter's instance maps.

How long: the GW2 Story Times averages gw2.app carried, kept once since block 40
(section 5) in compass/curated/story-times.json - the game's API publishes no
time, and the puller pulls no feed any more - mission play only, with every
cutscene watched, no travel, masteries or collections.  The chapters and their
steps are the game's own (api-stories, api-story-seasons, api-quests).  For
Visions of Eternity 14 to 19, which no site has yet, the walkthrough estimates in
compass/curated/voe_walkthrough_estimates.json, always said as "estimated from
walkthrough videos".
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import threading
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from . import words
from .names import Names, plain_key

CURATED = Path(__file__).resolve().parent.parent / "curated" / "voe_walkthrough_estimates.json"
#: The story steps' times, kept once from gw2.app's weekly story feed (block 40, section 5).
TIMES = Path(__file__).resolve().parent.parent / "curated" / "story-times.json"

#: What the Story Times numbers count, said once wherever a time is said.
WHAT_A_TIME_COUNTS = "That counts mission play with every cutscene; travel, masteries and collections come on top"

NOT_PER_CHARACTER = "the game does not keep story progress per character for {season}"

_NUMBERED = re.compile(r"^(?:Prologue: |Epilogue: |\d+\. )")


def bare(name: str) -> str:
    """A chapter's name without its number: "7. Fumbling in the Dark" is "Fumbling in the Dark"."""
    return _NUMBERED.sub("", str(name or "")).strip()


def _mins(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def said_minutes(minutes: float | None) -> str:
    """"about 5 hours 41 minutes", "about 36 minutes"."""
    if minutes is None:
        return "an unknown time"
    total = int(round(minutes))
    hours, mins = divmod(total, 60)
    if hours and mins:
        return f"about {hours} hour{'s' if hours != 1 else ''} {mins} minute{'s' if mins != 1 else ''}"
    if hours:
        return f"about {hours} hour{'s' if hours != 1 else ''}"
    return f"about {mins} minute{'s' if mins != 1 else ''}"


class Chapter:
    """One chapter (the API's "story") of a season, with its steps and its time."""

    def __init__(self, story: Mapping[str, Any], order: int) -> None:
        self.id = int(story["id"])
        self.name = str(story.get("name") or f"story {story['id']}")
        self.order = order
        self.level = int(story.get("level") or 0)
        self.races = list(story.get("races") or [])
        #: The game's own steps, in the feed's order where it has them.
        self.steps: list[dict[str, Any]] = []
        #: The chapter's time from the feed: its steps' averages summed, or the
        #: external mission's own time.
        self.minutes: float | None = None
        self.time_kind = ""
        self.time_basis = ""
        #: The chapter's completion achievement, where one carries its name.
        self.achievement_id: int | None = None
        #: The chapter's instance maps, by the map names that start with its own.
        self.maps: list[int] = []

    @property
    def has_steps(self) -> bool:
        return any(s["id"] < 10000 for s in self.steps)

    def to_row(self) -> dict[str, Any]:
        return {"chapter": self.name, "story_id": self.id, "order": self.order,
                "steps": len([s for s in self.steps if s["id"] < 10000]),
                "minutes": None if self.minutes is None else round(self.minutes, 1),
                "time": self.time_kind, "time_basis": self.time_basis,
                "achievement_id": self.achievement_id}


class Season:
    def __init__(self, record: Mapping[str, Any]) -> None:
        self.id = str(record["id"])
        self.name = str(record.get("name") or self.id)
        self.order = int(record.get("order") or 0)
        self.chapters: list[Chapter] = []

    @property
    def per_character(self) -> bool:
        return any(c.has_steps for c in self.chapters)


class Stories:
    """The seasons, their chapters, the steps, the times - read once, from disk."""

    def __init__(self, names: Names, reference_directory: str | Path, *, curated: Path = CURATED,
                 times: Path = TIMES) -> None:
        self.names = names
        self.reference = Path(reference_directory)
        self.curated_path = curated
        self.times_path = times
        self._seasons: list[Season] | None = None
        self._lock = threading.Lock()
        self.feed_at = ""
        self.estimates: dict[int, dict[str, Any]] = {}

    # -- loading ---------------------------------------------------------------

    def seasons(self) -> list[Season]:
        with self._lock:
            if self._seasons is not None:
                return self._seasons
        seasons = self._load()
        with self._lock:
            self._seasons = seasons
        return seasons

    def _load(self) -> list[Season]:
        feed = self._feed()
        feed_stories = {int(s["id"]): s for season in feed for s in season.get("stories") or []}
        quests_by_story: dict[int, list[dict[str, Any]]] = {}
        for quest in self.names.rows("quest").values():
            quests_by_story.setdefault(int(quest.get("story") or 0), []).append(quest)
        achievements = {}
        for record in self.names.rows("achievement").values():
            achievements.setdefault(plain_key(record.get("name")), []).append(record)
        maps_by_prefix: dict[str, list[int]] = {}
        for map_id, record in self.names.rows("map").items():
            name = str(record.get("name") or "")
            if ": " in name:
                maps_by_prefix.setdefault(plain_key(name.split(": ", 1)[0]), []).append(int(map_id))
        self.estimates = self._estimates()
        stories = self.names.rows("story")
        seasons: list[Season] = []
        for record in sorted(self.names.rows("story season").values(), key=lambda r: r.get("order") or 0):
            season = Season(record)
            ids = [int(i) for i in record.get("stories") or [] if int(i) in stories]
            ids.sort(key=lambda i: (stories[i].get("order") or 0, i))
            for position, story_id in enumerate(ids, start=1):
                chapter = Chapter(stories[story_id], position)
                fed = feed_stories.get(story_id)
                fed_quests = {int(q["id"]): q for q in (fed or {}).get("quests") or []}
                game = sorted(quests_by_story.get(story_id, []), key=lambda q: (q.get("level") or 0, q["id"]))
                order = [int(q["id"]) for q in (fed or {}).get("quests") or []]
                game.sort(key=lambda q: order.index(int(q["id"])) if int(q["id"]) in order else 10_000 + q["id"])
                chapter.steps = [{"id": int(q["id"]), "name": str(q.get("name") or ""), "level": q.get("level") or 0,
                                  "minutes": _mins((((fed_quests.get(int(q["id"])) or {}).get("times") or {})
                                                    .get("full") or {}).get("avg_mins")),
                                  "players": (((fed_quests.get(int(q["id"])) or {}).get("times") or {})
                                              .get("full") or {}).get("submissions")}
                                 for q in game]
                external = [q for q in (fed or {}).get("quests") or [] if int(q["id"]) >= 10000]
                if external:
                    chapter.steps.extend({"id": int(q["id"]), "name": str(q.get("name") or ""), "level": 80,
                                          "minutes": _mins(((q.get("times") or {}).get("full") or {}).get("avg_mins")),
                                          "players": ((q.get("times") or {}).get("full") or {}).get("submissions")}
                                         for q in external)
                timed = [s["minutes"] for s in chapter.steps if s["minutes"] is not None]
                if timed:
                    chapter.minutes = sum(timed) if season.name != "My Story" else None
                    players = sum(int(s.get("players") or 0) for s in chapter.steps)
                    chapter.time_kind = "GW2 Story Times average"
                    chapter.time_basis = (f"the site's starting estimate from walkthrough videos and "
                                          f"{players} player time{'s' if players != 1 else ''}" if players else
                                          "the site's starting estimate from walkthrough videos; no player has "
                                          "sent a time yet")
                elif story_id in self.estimates:
                    estimate = self.estimates[story_id]
                    chapter.minutes = float(estimate["minutes"])
                    chapter.time_kind = "estimated from walkthrough videos"
                    chapter.time_basis = (f"the average of {len(estimate['videos'])} YouTube walkthrough recordings")
                named = achievements.get(plain_key(bare(chapter.name))) or []
                if named:
                    chapter.achievement_id = int(min(named, key=lambda a: a["id"])["id"])
                chapter.maps = sorted(maps_by_prefix.get(plain_key(bare(chapter.name)), []))
                season.chapters.append(chapter)
            seasons.append(season)
        return seasons

    def _feed(self) -> list[dict[str, Any]]:
        """The steps' times and their order, from the copy kept once (``TIMES``) - in the shape the feed had."""
        try:
            document = json.loads(self.times_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        self.feed_at = str(document.get("fetched_at") or "")
        data = document.get("data")
        return data if isinstance(data, list) else []

    def _estimates(self) -> dict[int, dict[str, Any]]:
        try:
            document = json.loads(self.curated_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {int(c["story_id"]): c for c in document.get("chapters") or []}

    def season_named(self, text: str) -> Season | None:
        wanted = plain_key(text)
        if not wanted:
            return None
        seasons = self.seasons()
        for season in seasons:
            if plain_key(season.name) == wanted:
                return season
        aliases = {"voe": "visions of eternity", "vision of eternity": "visions of eternity", "pof": "path of fire",
                   "hot": "heart of thorns", "eod": "end of dragons", "soto": "secrets of the obscure",
                   "jw": "janthir wilds", "lw3": "living world season 3", "lw4": "living world season 4",
                   "lw2": "living world season 2", "lw1": "living world season 1", "ibs": "the icebrood saga",
                   "icebrood saga": "the icebrood saga", "personal story": "my story"}
        wanted = aliases.get(wanted, wanted)
        for season in seasons:
            if wanted in plain_key(season.name) or plain_key(season.name) in wanted:
                return season
        return None

    # -- one character -------------------------------------------------------------

    def progress(self, season: Season, done: set[int], race: str = "") -> dict[str, Any]:
        """Where a character is in a season with the game's steps, and what is left."""
        if season.name == "My Story":
            return self._my_story(season, done, race)
        chapters = [c for c in season.chapters if c.has_steps]
        current = None
        left: list[Chapter] = []
        finished = 0
        for chapter in chapters:
            if _chapter_done(chapter, done):
                finished += 1
                continue
            if current is None:
                current = chapter
            left.append(chapter)
        started = any(s["id"] in done for c in chapters for s in c.steps)
        minutes = [c.minutes for c in left if c.minutes is not None]
        return {"season": season.name, "chapters": len(chapters), "finished": finished,
                "in": (current.name if current else "") if started else "not started", "started": started,
                "done": current is None and started,
                "left": [c.name for c in left], "left_minutes": sum(minutes) if minutes else None,
                "left_untimed": len(left) - len(minutes)}

    def _my_story(self, season: Season, done: set[int], race: str) -> dict[str, Any]:
        """My Story branches by race and by choices: a character plays one branch of each level.

        What is left is every level above the highest one it has done, each level
        timed as the average of its branches; the chapter it is in is the story of
        the next level.
        """
        mine = [c for c in season.chapters if not c.races or not race or race in c.races]
        levels: dict[tuple[int, int], list[dict[str, Any]]] = {}
        for chapter in mine:
            for step in chapter.steps:
                levels.setdefault((chapter.order if chapter.races else 100 + chapter.order, int(step["level"])),
                                  []).append({**step, "chapter": chapter.name})
        keys = sorted(levels)
        done_keys = [k for k in keys if any(s["id"] in done for s in levels[k])]
        highest = max(done_keys) if done_keys else None
        left = [k for k in keys if highest is None or k > highest]
        minutes = []
        for key in left:
            timed = [s["minutes"] for s in levels[key] if s["minutes"] is not None]
            if timed:
                minutes.append(sum(timed) / len(timed))
        nxt = levels[left[0]][0] if left else None
        return {"season": season.name, "chapters": len(keys), "finished": len(done_keys),
                "in": f"{nxt['chapter']}, level {nxt['level']}" if nxt else "", "started": bool(done_keys),
                "done": bool(done_keys) and not left, "left": [f"level {k[1]}" for k in left],
                "left_minutes": sum(minutes) if minutes else None, "left_untimed": len(left) - len(minutes),
                "branches": "the time averages the branches of each level"}

    # -- the account, for chapters the game keeps no steps for ------------------------

    def account_furthest(self, season: Season, achieved: Mapping[int, Mapping[str, Any]]) -> dict[str, Any]:
        """The furthest chapter the ACCOUNT has finished, from each chapter's completion achievement."""
        rows = []
        furthest = None
        for chapter in season.chapters:
            if chapter.has_steps:
                continue
            state = "no achievement of its own"
            if chapter.achievement_id is not None:
                mine = achieved.get(chapter.achievement_id)
                state = "done" if mine and mine.get("done") else "not done"
            rows.append({"chapter": chapter.name, "order": chapter.order, "achievement_id": chapter.achievement_id,
                         "state": state})
        done_orders = [r["order"] for r in rows if r["state"] == "done"]
        last_done = max(done_orders) if done_orders else 0
        for row in rows:
            if row["state"] == "no achievement of its own":
                # A later chapter done means this one is done; otherwise nothing can say.
                row["state"] = "done, because a later chapter is" if row["order"] < last_done else "cannot be read"
        done_rows = [r for r in rows if r["state"].startswith("done")]
        if done_rows:
            furthest = max(done_rows, key=lambda r: r["order"])
        return {"rows": rows, "furthest": furthest["chapter"] if furthest else "",
                "furthest_order": furthest["order"] if furthest else 0}

    def remaining(self, season: Season, after_order: int) -> list[dict[str, Any]]:
        """Every chapter after one, with its time and what kind of time it is."""
        out = []
        for chapter in season.chapters:
            if chapter.order <= after_order:
                continue
            out.append({"chapter": chapter.name, "order": chapter.order,
                        "minutes": None if chapter.minutes is None else round(chapter.minutes, 1),
                        "time": chapter.time_kind or "no time known", "basis": chapter.time_basis})
        return out


def _chapter_done(chapter: Chapter, done: set[int]) -> bool:
    """A chapter is done when each of its steps is - steps of the same name are one
    step played on different branches, and one of them is enough."""
    groups: dict[str, list[int]] = {}
    for step in chapter.steps:
        if step["id"] >= 10000:
            continue
        groups.setdefault(plain_key(step["name"]), []).append(step["id"])
    return bool(groups) and all(any(i in done for i in ids) for ids in groups.values())


from .positions import Positions  # noqa: E402 - where each character has stood


def learned_from_positions(season: Season, positions: Positions) -> list[dict[str, Any]]:
    """For chapters the game keeps no steps for: which character first stood in each chapter's maps."""
    everywhere = positions.everywhere()
    rows = []
    for chapter in season.chapters:
        if chapter.has_steps or not chapter.maps:
            continue
        for name, maps in everywhere.items():
            hits = [maps[m] for m in chapter.maps if m in maps]
            if hits:
                rows.append({"chapter": chapter.name, "order": chapter.order, "character": name,
                             "first_seen": min(h[0] for h in hits), "last_seen": max(h[1] for h in hits)})
    return rows


class StoryLook:
    """The story look-up: every character, every season, the times - servers first for the steps."""

    def __init__(self, look: Any, reference_directory: str | Path, positions: "Positions | str | Path") -> None:
        self.look = look
        self.stories = Stories(look.names, reference_directory)
        self.positions = positions if isinstance(positions, Positions) else Positions(positions)

    def everyone(self) -> tuple[list[dict[str, Any]], list[Any]]:
        """Each character: name, race, profession, level and the story steps it has done."""
        whole, readings = self.look.characters_whole()
        out = []
        steps_readings = []
        for c in whole:
            name = str(c.get("name"))
            reading = self.look.read(f"characters/{name}/quests")
            steps_readings.append(reading)
            done = {int(q) for q in reading.value or []} if reading.found else None
            out.append({"character": name, "race": c.get("race"), "profession": c.get("profession"),
                        "level": c.get("level"), "done": done, "reading": reading})
        live = [r for r in steps_readings if r.source == "servers"]
        kept = [r for r in steps_readings if r.source == "record"]
        return out, readings[:1] + ((live[:1] + kept[:1]) if (live or kept) else steps_readings[:1])

    def progress_of(self, season: Season, characters: list[dict[str, Any]] | None = None,
                    readings: list[Any] | None = None) -> dict[str, Any]:
        if characters is None:
            characters, readings = self.everyone()
        rows = []
        for c in characters:
            if c["done"] is None:
                rows.append({"character": c["character"], "season": season.name, "in": "",
                             "note": "its story steps could not be read"})
                continue
            said = self.stories.progress(season, c["done"], str(c.get("race") or ""))
            rows.append({"character": c["character"], "level": c.get("level"), **said})
        started = [r for r in rows if r.get("started")]
        best = max(started, key=lambda r: (bool(r.get("done")), r.get("finished") or 0), default=None)
        return {"rows": rows, "best": best, "readings": readings or []}

    def story(self, season_text: str = "", character: str = "") -> dict[str, Any]:
        from .lookups import _answer

        if not season_text:
            return self.overview(character)
        season = self.stories.season_named(season_text)
        if season is None:
            names = [s.name for s in self.stories.seasons()]
            return _answer([f"Compass knows no story season called {season_text}",
                            f"The seasons are {words.listed(names[:3])}"],
                           [{"section": "season", "season": n} for n in names], [])
        if not season.per_character:
            return self.without_steps(season)
        characters, readings = self.everyone()
        if character:
            wanted = plain_key(character)
            characters = [c for c in characters if wanted in plain_key(c["character"])] or characters
        found = self.progress_of(season, characters, readings)
        rows = [{"section": "character", **{k: v for k, v in r.items() if k != "left"},
                 "chapters_left": len(r.get("left") or []), "left_minutes": _round(r.get("left_minutes"))}
                for r in found["rows"]]
        rows.sort(key=lambda r: (not r.get("done"), -(r.get("finished") or 0), r["character"]))
        extra = self.without_steps(season, quiet=True) if any(not c.has_steps for c in season.chapters) else None
        best = found["best"]
        finished = [r for r in rows if r.get("done")]
        spoken = []
        if best is None:
            spoken.append(f"No character has started {season.name}")
        elif best.get("done"):
            verb = "has" if len(finished) == 1 else "have"
            spoken.append(f"{_counted(len(finished), 'character')} {verb} finished {season.name}: "
                          f"{words.listed([r['character'] for r in finished[:3]])}")
        else:
            spoken.append(f"Furthest in {season.name} is {best['character']}, in "
                          f"{words.chapter_words(best.get('in'))}")
            spoken.append(f"{best['character']} has done {best.get('finished')} of {best.get('chapters')} chapters")
            if best.get("left_minutes"):
                spoken.append(f"The rest takes {said_minutes(best['left_minutes'])} of story")
                spoken.append(WHAT_A_TIME_COUNTS)
        if extra:
            spoken.append(extra["spoken_line"])
            rows.extend(extra["rows"])
        return _answer(spoken, rows, found["readings"], season=season.name)

    def without_steps(self, season: Season, *, quiet: bool = False) -> dict[str, Any]:
        """Visions of Eternity (and Janthir Wilds' last nine): the account's furthest chapter, the times."""
        from .lookups import _answer

        achievements = self.look.read("account/achievements")
        progress = {int(a.get("id")): a for a in achievements.value or [] if isinstance(a, Mapping)}
        account = self.stories.account_furthest(season, progress)
        learned = learned_from_positions(season, self.positions)
        days = self.positions.days()
        rows = [{"section": "chapter, the account", **r} for r in account["rows"]]
        after = account["furthest_order"]
        unknown = [r for r in account["rows"] if r["state"] == "cannot be read" and r["order"] > after]
        start = min([r["order"] for r in unknown] + [after + 1]) - 1
        by_order = {c.order: c for c in season.chapters}
        remaining = [r for r in self.stories.remaining(season, start)
                     if not by_order[r["order"]].has_steps]
        timed = [r["minutes"] for r in remaining if r["minutes"] is not None]
        total = sum(timed) if timed else None
        estimated = [r for r in remaining if r["time"] == "estimated from walkthrough videos"]
        story_times = [r for r in remaining if r["time"] == "GW2 Story Times average"]
        for r in remaining:
            rows.append({"section": "chapter left", **r})
        for r in learned:
            rows.append({"section": "character seen in a chapter's own maps", **r})
        per_character = NOT_PER_CHARACTER.format(season=season.name)
        furthest = account["furthest"] or "no chapter"
        spoken_line = (f"In the chapters the game keeps no steps for, the account has finished up to "
                       f"{words.chapter_words(furthest)}")
        if quiet:
            return {"rows": rows, "spoken_line": spoken_line}
        spoken = [f"Your account has finished {season.name} up to {words.chapter_words(furthest)}"
                  if account["furthest"] else f"Your account has not finished a chapter of {season.name}"]
        if not learned:
            since = _day(days[0]) if days else "it began"
            spoken.append(f"Which character is not known: {per_character}, and Compass has seen no character in "
                          f"its chapters' maps since {since}")
        else:
            spoken.append(f"Compass has seen {learned[-1]['character']} in "
                          f"{words.chapter_words(learned[-1]['chapter'])}; {per_character}")
        if unknown:
            said = words.chapter_words(unknown[0]["chapter"])
            spoken.append(f"{said[:1].upper()}{said[1:]} has no achievement of its own, so it is counted as left")
        if remaining:
            kinds = (f"; {len(story_times)} {'is a GW2 Story Times average' if len(story_times) == 1 else 'are GW2 Story Times averages'}"
                     f" and {len(estimated)} {'is' if len(estimated) == 1 else 'are'} estimated from walkthrough videos"
                     if estimated else "")
            spoken.append(f"The rest is {_counted(len(remaining), 'chapter')}, {said_minutes(total)} of mission play "
                          f"with every cutscene{kinds}")
            spoken.append("Masteries and collections come on top")
        return _answer(spoken, rows, [achievements], season=season.name, furthest=account["furthest"],
                       chapters_left=len(remaining), minutes_left=_round(total),
                       estimated_chapters=len(estimated))

    def overview(self, character: str = "") -> dict[str, Any]:
        from .lookups import _answer

        characters, readings = self.everyone()
        if character:
            wanted = plain_key(character)
            characters = [c for c in characters if wanted in plain_key(c["character"])] or characters
        rows = []
        for season in self.stories.seasons():
            if not season.per_character:
                rows.append({"section": "season", "season": season.name, "per_character": False})
                continue
            found = self.progress_of(season, characters, readings)
            best = found["best"]
            done = [r for r in found["rows"] if r.get("done")]
            rows.append({"section": "season", "season": season.name, "finished_by": len(done),
                         "furthest": best["character"] if best else "", "furthest_in": (best or {}).get("in", ""),
                         "per_character": True})
        spoken = [f"Story progress across {_counted(len(rows), 'season')} for {_counted(len(characters), 'character')}"]
        unfinished = [r for r in rows if r.get("per_character") and not r.get("finished_by")]
        if unfinished:
            more = f" and {len(unfinished) - 3} more" if len(unfinished) > 3 else ""
            spoken.append(f"No character has finished {words.listed([r['season'] for r in unfinished[:3]])}{more}")
        spoken.append("Ask with a season's name for each character's chapter and the time left")
        return _answer(spoken, rows, readings)


def _round(minutes: float | None) -> float | None:
    return None if minutes is None else round(minutes, 1)


def _counted(n: int, noun: str, plural: str = "") -> str:
    return f"{n:,} {noun if n == 1 else (plural or noun + 's')}"


def _day(stamp: str) -> str:
    try:
        return _dt.date.fromisoformat(stamp[:10]).strftime("%d %B").lstrip("0")
    except ValueError:
        return stamp


__all__ = ["Stories", "StoryLook", "Season", "Chapter", "Positions", "learned_from_positions", "said_minutes", "bare",
           "WHAT_A_TIME_COUNTS", "NOT_PER_CHARACTER"]
