"""What he still needs to unlock a thing (phone 1, section 3a).

His questions: "what other steps do i need to do to unlock warbringer?" and
"what do i need to do to unlock the griffon mount? is there anything time gated
or blocking me from progress like quests or masteries?"

* A legendary, an item, a skin, a collection or an achievement: Compass's own
  planner, exactly as "+ New project" would plan it and never saved
  (``Questions.plan_of``) - the remaining steps in the plan's order, what is
  TIME-GATED (a daily or weekly limit, a meta's next start, days of earning) and
  when it next opens, what is BLOCKED and what opens it, and the cost of what is
  bought.
* A mount: the wiki's own unlock steps (compass/curated/mount_unlocks.json),
  each checked against his account - the story per character, the collections'
  progress, the masteries, the mounts he has, the coin in his wallet - from the
  game's servers first.
* A mastery: the game's own track - its levels, their points and experience,
  what unlocks the track - against what he has trained and the points he has
  free in that region.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import words
from .names import plain_key

MOUNTS_FILE = Path(__file__).resolve().parent.parent / "curated" / "mount_unlocks.json"

#: Daily reset is 00:00 UTC; the weekly reset is Monday 07:30 UTC (the wiki's "Server reset").
DAILY_RESET = _dt.time(0, 0)
WEEKLY_RESET = (0, _dt.time(7, 30))


def _now() -> _dt.datetime:
    from gw2api.clock import utc_now

    return utc_now()


def last_daily_reset(now: _dt.datetime) -> _dt.datetime:
    """The daily reset this day of the game began with: 00:00 UTC (block 34, section 9)."""
    return now.astimezone(_dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def last_weekly_reset(now: _dt.datetime) -> _dt.datetime:
    """The weekly reset this week of the game began with: Monday 07:30 UTC (block 34, section 9)."""
    return next_weekly_reset(now) - _dt.timedelta(days=7)


def next_daily_reset(now: _dt.datetime) -> _dt.datetime:
    today = now.astimezone(_dt.timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return today + _dt.timedelta(days=1)


def next_weekly_reset(now: _dt.datetime) -> _dt.datetime:
    now = now.astimezone(_dt.timezone.utc)
    weekday, at = WEEKLY_RESET
    days = (weekday - now.weekday()) % 7
    candidate = (now + _dt.timedelta(days=days)).replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += _dt.timedelta(days=7)
    return candidate


def when_words(moment: _dt.datetime, now: _dt.datetime) -> str:
    """"tonight at 20:00", "tomorrow at 03:30", "on Monday at 03:30" - on his own clock."""
    local = moment.astimezone()
    today = now.astimezone().date()
    clock = local.strftime("%H:%M")
    if local.date() == today:
        return f"today at {clock}"
    if local.date() == today + _dt.timedelta(days=1):
        return f"tomorrow at {clock}"
    return f"on {local.strftime('%A')} at {clock}"


def time_gate(line: Mapping[str, Any], now: _dt.datetime) -> str:
    """What makes a plan line wait for time, and when it next opens; empty when nothing does."""
    if line.get("state") == "DONE":
        return ""
    meta_at = line.get("meta_at")
    if meta_at:
        try:
            moment = _dt.datetime.fromisoformat(str(meta_at).replace("Z", "+00:00"))
            said = f"{line.get('meta') or 'its meta'} next starts {when_words(moment, now)}"
        except ValueError:
            said = f"{line.get('meta') or 'its meta'} runs on a timer"
        if line.get("chest_taken"):
            said += f"; today's chest is taken, so the next one counts after the daily reset {when_words(next_daily_reset(now), now)}"
        return said
    time_text = str(line.get("time") or "")
    lowered = time_text.lower()
    if "week" in lowered:
        return f"a weekly limit ({time_text}); the next week opens {when_words(next_weekly_reset(now), now)}"
    if line.get("chest_taken"):
        return f"one a day; today's is taken; the next opens {when_words(next_daily_reset(now), now)}"
    if " d" in f" {time_text}" and any(ch.isdigit() for ch in time_text) and time_text.strip().endswith("d"):
        daily = "a day" in str(line.get("how") or "") or "daily" in str(line.get("how") or "").lower()
        if daily:
            return (f"{time_text} at one a day; the next one counts after the daily reset "
                    f"{when_words(next_daily_reset(now), now)}")
        return f"{time_text} of earning at your pace"
    return ""


class Unlocks:
    """The unlock look-up, over the questions' shared world."""

    def __init__(self, questions: Any, look: Any, stories: Any) -> None:
        self.questions = questions
        self.look = look
        self.stories = stories
        self._mounts: dict[str, Any] | None = None

    def mounts(self) -> dict[str, Any]:
        if self._mounts is None:
            try:
                self._mounts = json.loads(MOUNTS_FILE.read_text(encoding="utf-8")).get("mounts") or {}
            except (OSError, ValueError):
                self._mounts = {}
        return self._mounts

    # -- which thing ----------------------------------------------------------------

    def unlock(self, thing: str) -> dict[str, Any]:
        wanted = plain_key(thing)
        for key, mount in self.mounts().items():
            name = plain_key(mount["name"])
            if wanted in (name, name + " mount", "the " + name, "the " + name + " mount", key) or \
                    (name in wanted and "skin" not in wanted):
                return self.mount(key, mount)
        tracks = self.look.names.matching("mastery", thing, limit=5)
        exact_track = [t for t in tracks if t["exact"]]
        if exact_track and not self._is_a_goal(thing):
            return self.mastery(exact_track[0]["id"])
        return self.planned(thing)

    def _is_a_goal(self, thing: str) -> bool:
        match, problem = self.questions._goal_named(thing)
        return problem is None and bool(match) and match.get("kind") != "mastery"

    # -- a planned goal -----------------------------------------------------------------

    def planned(self, thing: str) -> dict[str, Any]:
        from .tools import answer

        waiting = self.questions._not_loaded()
        if waiting:
            return waiting
        worked = self.questions.plan_of(thing)
        if worked.get("answer") is not None:
            return worked["answer"]
        name, plan, view, prices = worked["name"], worked["plan"], worked["view"], worked["prices"]
        now = _now()
        lines = [dict(l) for l in view.lines if not l.get("heading")]
        from ..projects.plan import BLOCKED, DONE, READY, WAITING

        left = [l for l in lines if l.get("state") != DONE]
        rows: list[dict[str, Any]] = []
        gated, blocked = [], []
        for number, line in enumerate(left, start=1):
            gate = time_gate(line, now)
            row = {"section": "step", "number": number, "state": line.get("state"), "kind": line.get("kind"),
                   "step": line.get("step"), "need": line.get("need"), "have": line.get("have"),
                   "to_get_the_rest": line.get("get"), "time": line.get("time"),
                   "how_where_who": words.plain(str(line.get("how") or "")), "time_gated": gate,
                   "blocked_by": line.get("unblock") or "", "group": line.get("group") or "",
                   "item_id": line.get("item_id")}
            rows.append(row)
            if gate:
                gated.append(row)
            if line.get("state") == BLOCKED:
                blocked.append(row)
        for line in lines:
            if line.get("state") == DONE:
                rows.append({"section": "done", "step": line.get("step"), "need": line.get("need"),
                             "have": line.get("have")})
        summary = plan.summary
        spend = (f"about {words.gold(summary.left_to_spend)} left to buy" if summary.left_to_spend
                 else "nothing left to buy" if summary.left_to_spend == 0 else "the cost not priced")
        unpriced = f", {summary.left_to_spend_unknown:,} steps not priced" if summary.left_to_spend_unknown else ""
        spoken = [f"{name} has {len(left):,} steps left of {summary.steps_total:,}, {spend}{unpriced}"]
        if blocked:
            for one in blocked[:2]:
                spoken.append(f"Blocked: {one['step']}" + (f"; to open it, {one['blocked_by']}" if one["blocked_by"]
                                                           else "; the plan's rows say more"))
            if len(blocked) > 2:
                spoken.append(f"{len(blocked) - 2} more steps are blocked; they are in the rows")
        else:
            spoken.append("Nothing is blocked")
        if gated:
            first = gated[0]
            more_gated = f" ({len(gated) - 1} more)" if len(gated) > 1 else ""
            spoken.append(f"Time-gated: {first['step']}{more_gated}, {words.time_said(first['time_gated'])}")
        else:
            spoken.append("Nothing is time-gated")
        ready = [r for r in rows if r.get("state") == READY][:3]
        if ready:
            spoken.append("You can do these now: " + words.listed([_doing(r) for r in ready]))
        from ..screens.ages import when

        spoken.append(f"Planned by Compass from your account, {when(prices)}")
        return answer(spoken[:6], rows, {"prices": when(prices), "account": self.questions._account_age(now)},
                      thing=name, steps_left=len(left), steps_total=summary.steps_total, blocked=len(blocked),
                      time_gated=len(gated), left_to_spend=summary.left_to_spend,
                      not_saved="a plan of a goal that is not one of your projects is never saved")

    # -- a mount -------------------------------------------------------------------------

    def mount(self, key: str, mount: Mapping[str, Any]) -> dict[str, Any]:
        from .lookups import _answer, achievement_row

        look = self.look
        readings = []
        types = look.read("account/mounts/types")
        readings.append(types)
        have = set(types.value or []) if types.found else set()
        rows: list[dict[str, Any]] = []
        name = mount["name"]
        if key in have:
            return _answer([f"You already have the {name}"], [{"section": "mount", "mount": name, "unlocked": True}],
                           readings)
        achievements = look.read("account/achievements")
        readings.append(achievements)
        progress = {int(a.get("id")): a for a in achievements.value or [] if isinstance(a, Mapping)}
        blockers: list[str] = []
        left: list[str] = []
        mastery_notes: list[str] = []
        for step in mount.get("steps") or []:
            kind = step.get("kind")
            if kind == "story":
                said = self._story_step(step)
                rows.append({"section": "step", "kind": "story", "step": step["words"], **said})
                if not said.get("done"):
                    left.append(step["words"])
                    blockers.append(f"First the {step['season']} story: {said.get('where')}")
            elif kind == "achievements":
                ids = {n: self._achievement_id(n) for n in step.get("names") or []}
                parts = step.get("parts") or {}
                all_done = True
                for title, achievement_id in ids.items():
                    record = look.names.get("achievement", achievement_id) or {"id": achievement_id, "name": title}
                    row = achievement_row(record, progress.get(int(achievement_id)) if achievement_id else None)
                    row["section"] = "step"
                    row["kind"] = "collection"
                    if achievement_id is None:
                        row["note"] = "not in the game's achievement list"
                    rows.append(row)
                    all_done = all_done and row["done"]
                    for part in parts.get(title) or []:
                        part_id = self._achievement_id(part)
                        prow = achievement_row(look.names.get("achievement", part_id) or {"name": part},
                                               progress.get(int(part_id)) if part_id else None)
                        prow["section"] = "part"
                        prow["part_of"] = title
                        rows.append(prow)
                if not all_done:
                    left.append(step["words"])
                    started = [t for t, i in ids.items() if i and progress.get(int(i))]
                    if step.get("opens") and not started:
                        blockers.append(f"The {len(ids)} collections are not started; {step['opens']}")
                    elif not started:
                        blockers.append(f"The {len(ids)} collections are not started")
            elif kind == "coin":
                wallet = look.read("account/wallet")
                readings.append(wallet)
                coin = next((int(w.get("value") or 0) for w in wallet.value or [] if w.get("id") == 1), None) \
                    if wallet.found else None
                enough = coin is not None and coin >= int(step["copper"])
                rows.append({"section": "step", "kind": "coin", "step": step["words"], "need": step["copper"],
                             "have": coin, "enough": enough})
                if not enough:
                    left.append(step["words"])
            elif kind == "mastery":
                trained = self._levels_trained(step.get("levels") or [])
                ok = any(trained.values()) if step.get("any") else all(trained.values())
                rows.append({"section": "step", "kind": "mastery", "step": step["words"],
                             "levels": trained, "done": ok})
                if not ok:
                    left.append(step["words"])
                    blockers.append(step["words"])
            elif kind == "buy":
                wallet = look.read("account/wallet")
                readings.append(wallet)
                held = {int(w.get("id")): int(w.get("value") or 0) for w in wallet.value or []} if wallet.found else {}
                names = {plain_key(v): int(k) for k, v in look.currency_names().items()}
                short = []
                if held.get(1, 0) < int(step.get("copper") or 0):
                    short.append(f"{words.exact_gold(int(step['copper']) - held.get(1, 0))} more")
                for currency, amount in (step.get("currencies") or {}).items():
                    have = held.get(names.get(plain_key(currency), -1), 0)
                    if have < int(amount):
                        short.append(f"{int(amount) - have:,} more {currency}")
                rows.append({"section": "step", "kind": "buy", "step": step["words"], "enough": not short,
                             "short": short})
                left.append(step["words"] + ("" if not short else f" (you need {words.listed(short)})"))
            elif kind == "route":
                missing = [m for m in step.get("mounts") or [] if m not in have]
                rows.append({"section": "step", "kind": "the way there", "step": step["words"],
                             "mounts_you_lack": missing})
                if missing:
                    blockers.append(f"The wiki's way there needs the {words.listed(missing)}, which you do not have "
                                    f"yet; it says there are other ways")
                    for other in missing:
                        needs = next((s for s in (self.mounts().get(other) or {}).get("steps") or []
                                      if s.get("kind") == "mastery"), None)
                        if needs is None:
                            continue
                        trained = self._levels_trained(needs.get("levels") or [])
                        ok = any(trained.values()) if needs.get("any") else all(trained.values())
                        rows.append({"section": "step", "kind": "mastery", "for": other, "step": needs["words"],
                                     "levels": trained, "done": ok})
                        mastery_notes.append(f"The {other} itself needs {needs['words']}: "
                                             f"{'you have it' if ok else 'not trained yet'}")
            else:
                rows.append({"section": "step", "kind": "in game", "step": step["words"],
                             "note": "the game does not report this step; check in game"})
                left.append(step["words"])
        for other in (mount.get("other_ways"),):
            if other:
                rows.append({"section": "other ways", "words": other})
        rows.append({"section": "source", "wiki_page": mount.get("page"), "revision": mount.get("revision")})
        spoken = [f"To unlock the {name}, {len(left):,} step{'s' if len(left) != 1 else ''} "
                  f"{'are' if len(left) != 1 else 'is'} left" if left
                  else f"Every step of the {name} the game reports is done"]
        spoken.extend(blockers[:3])
        spoken.extend(mastery_notes[:1])
        if not blockers:
            spoken.extend(f"Left to do: {step}" for step in left[:2])
        gates = [s.get("gates") for s in mount.get("steps") or [] if s.get("gates")]
        own_mastery = [s for s in mount.get("steps") or [] if s.get("kind") == "mastery"]
        spoken.append((f"Time-gated: {gates[0]}" if gates else "Nothing in it is time-gated")
                      + ("" if own_mastery or mastery_notes else ", and it needs no mastery of its own"))
        return _answer(spoken, rows, readings, mount=name, steps_left=len(left), blockers=len(blockers))

    def _achievement_id(self, name: str) -> int | None:
        found = [m for m in self.look.names.matching("achievement", name, limit=10) if m["exact"]]
        return int(found[0]["id"]) if found else None

    def _levels_trained(self, levels: Sequence[str]) -> dict[str, bool]:
        reading = self.look.read("account/masteries")
        trained = {int(m.get("id")): int(m.get("level", -1)) for m in reading.value or [] if isinstance(m, Mapping)}
        out = {}
        for level_name in levels:
            match = next((m for m in self.look.names.mastery_levels(level_name) if m["exact"]), None)
            if match is None:
                out[level_name] = False
                continue
            # The account's level is the 0-based index of the highest trained tier.
            out[level_name] = trained.get(int(match["id"]), -1) >= int(match["level_index"])
        return out

    def _story_step(self, step: Mapping[str, Any]) -> dict[str, Any]:
        """How far his furthest character is in a story season."""
        season = self.stories.stories.season_named(step["season"])
        if season is None:
            return {"done": False, "where": "the season is not in Compass's story data"}
        answer = self.stories.progress_of(season)
        best = answer.get("best") or {}
        if best.get("done"):
            return {"done": True, "where": f"{best.get('character')} has finished it", "character": best.get("character")}
        if best.get("character"):
            left = len(best.get("left") or [])
            return {"done": False, "where": (f"your furthest character, {best['character']}, is in "
                                             f"{words.chapter_words(best.get('in'))} with {left} "
                                             f"chapter{'s' if left != 1 else ''} to go"),
                    "character": best["character"], "chapters_left": left}
        return {"done": False, "where": "no character has started it"}

    # -- a mastery -----------------------------------------------------------------------

    def mastery(self, mastery_id: Any) -> dict[str, Any]:
        from .lookups import _answer

        look = self.look
        record = look.names.get("mastery", mastery_id) or {}
        reading = look.read("account/masteries")
        points = look.read("account/mastery/points")
        trained = {int(m.get("id")): int(m.get("level", -1)) for m in reading.value or [] if isinstance(m, Mapping)}
        index = trained.get(int(mastery_id), -1)
        levels = record.get("levels") or []
        rows = []
        for number, level in enumerate(levels):
            rows.append({"section": "level", "level": level.get("name"), "trained": number <= index,
                         "points": level.get("point_cost"), "experience": level.get("exp_cost")})
        region = str(record.get("region") or "")
        free = None
        if points.found and isinstance(points.value, Mapping):
            for total in points.value.get("totals") or []:
                if plain_key(total.get("region")) == plain_key(_region_words(region)):
                    free = (total.get("earned") or 0) - (total.get("spent") or 0)
        left = [r for r in rows if not r["trained"]]
        needed = sum(int(r["points"] or 0) for r in left)
        spoken = [f"{record.get('name')}: {len(levels) - len(left)} of {len(levels)} levels trained"]
        if index < 0:
            spoken.append(f"The track is not started; the game says: {record.get('requirement') or 'nothing'}")
        if left:
            spoken.append(f"Next is {left[0]['level']}, {left[0]['points']} mastery points and "
                          f"{int(left[0]['experience'] or 0):,} experience")
            spoken.append(f"The rest needs {needed:,} points in all" + (f"; you have {free:,} free in that region"
                                                                          if free is not None else ""))
        return _answer(spoken, rows, [reading, points], mastery=record.get("name"), region=region)


def _region_words(region: str) -> str:
    """The masteries list says "Desert"; the points list says "Path of Fire"."""
    return {"Tyria": "Central Tyria", "Maguuma": "Heart of Thorns", "Desert": "Path of Fire",
            "Tundra": "Icebrood Saga", "Jade": "End of Dragons", "Sky": "Secrets of the Obscure",
            "Wild": "Janthir Wilds", "Magic": "Visions of Eternity"}.get(region, region)


def _doing(row: Mapping[str, Any]) -> str:
    short = int(row.get("need") or 0) - int(row.get("have") or 0)
    kind = str(row.get("kind") or "")
    verb = {"buy": "buy", "craft": "craft", "forge": "forge", "earn": "earn", "collect": "finish",
            "salvage": "salvage", "open": "open"}.get(kind, kind or "get")
    amount = f"{short:,} " if short > 1 and kind != "collect" else ""
    return f"{verb} {amount}{row.get('step')}".strip()


__all__ = ["Unlocks", "time_gate", "next_daily_reset", "next_weekly_reset", "when_words"]
