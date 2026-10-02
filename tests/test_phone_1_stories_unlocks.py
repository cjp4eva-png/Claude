"""(phone 1, section 3) Unlocks and stories, per character.

"what other steps do i need to do to unlock warbringer?", "what do i need to do
to unlock the griffon mount? is there anything time gated or blocking me from
progress like quests or masteries?", "what character is further along in visions
of eternity story mode?", "how long would it take me to finish vision of
eternity with the character that is the furthest along?" - these pin the rules;
the answers on his real data are tools/phone_truths.py six, quoted in the report.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.mcp.names import Names
from compass.mcp.positions import Positions
from compass.mcp.stories import Stories, learned_from_positions, said_minutes
from compass.mcp.unlocks import next_daily_reset, next_weekly_reset, time_gate, when_words

from tests.compass_support import temp_root


def write_list(ref: Path, folder: str, file: str, rows: list[dict]) -> None:
    (ref / folder).mkdir(parents=True, exist_ok=True)
    with (ref / folder / file).open("w", encoding="utf-8") as handle:
        handle.write(json.dumps({"_compass": {"endpoint": folder}}) + "\n")
        for row in rows:
            handle.write(json.dumps(row) + "\n")


def a_reference(root: Path) -> Path:
    """Two seasons: one with the game's steps, one the game keeps none for (like Visions of Eternity)."""
    ref = root / "reference"
    write_list(ref, "api-story-seasons", "stories-seasons.jsonl", [
        {"id": "S1", "name": "Path of Fire", "order": 6, "stories": [1, 2, 3]},
        {"id": "S2", "name": "Visions of Eternity", "order": 23, "stories": [11, 12, 13, 14]},
        {"id": "S0", "name": "My Story", "order": 1, "stories": [21, 22]},
    ])
    write_list(ref, "api-stories", "stories.jsonl", [
        {"id": 1, "name": "1. Sparking the Flame", "order": 1}, {"id": 2, "name": "2. Crystal Desert", "order": 2},
        {"id": 3, "name": "3. The Departing", "order": 3},
        {"id": 11, "name": "Prologue: On the Sly", "order": 1}, {"id": 12, "name": "7. Fumbling in the Dark", "order": 2},
        {"id": 13, "name": "8. Path of Divinity", "order": 3}, {"id": 14, "name": "14. Deeper Revelations", "order": 4},
        {"id": 21, "name": "My Story", "order": 0, "races": ["Human"], "level": 1},
        {"id": 22, "name": "The Orders of Tyria", "order": 1, "level": 40},
    ])
    write_list(ref, "api-quests", "quests.jsonl", [
        {"id": 500, "name": "Sparking the Flame", "story": 1, "level": 80},
        {"id": 501, "name": "Crystal Desert", "story": 2, "level": 80},
        {"id": 502, "name": "Branded", "story": 2, "level": 80},
        {"id": 503, "name": "The Departing", "story": 3, "level": 80},
        # Two steps of one name: the same step on two branches, one of them is enough.
        {"id": 504, "name": "The Departing", "story": 3, "level": 80},
        {"id": 30, "name": "Human level 1 a", "story": 21, "level": 1},
        {"id": 31, "name": "Human level 1 b", "story": 21, "level": 1},
        {"id": 32, "name": "Human level 10", "story": 21, "level": 10},
        {"id": 40, "name": "Order level 40", "story": 22, "level": 40},
    ])
    write_list(ref, "api-achievements", "achievements.jsonl", [
        {"id": 8936, "name": "On the Sly"}, {"id": 8955, "name": "Fumbling in the Dark"},
        {"id": 9292, "name": "Deeper Revelations"},
    ])
    write_list(ref, "api-maps", "maps.jsonl", [{"id": 1598, "name": "Fumbling in the Dark: Starlit Basilica"}])
    feed = {"fetched_at": "2026-09-24T21:49:13+00:00", "data": [
        {"id": "S1", "name": "Path of Fire", "stories": [
            {"id": 1, "quests": [{"id": 500, "times": {"full": {"avg_mins": 20.0, "submissions": 3}}}]},
            {"id": 2, "quests": [{"id": 501, "times": {"full": {"avg_mins": 10.0, "submissions": 1}}},
                                 {"id": 502, "times": {"full": {"avg_mins": 15.0, "submissions": 1}}}]},
            {"id": 3, "quests": [{"id": 503, "times": {"full": {"avg_mins": 30.0, "submissions": 0}}}]}]},
        {"id": "S2", "name": "Visions of Eternity", "stories": [
            {"id": 11, "external": True, "quests": [{"id": 10009, "name": "Prologue: On the Sly",
                                                     "times": {"full": {"avg_mins": 8.91, "submissions": 1}}}]},
            {"id": 12, "external": True, "quests": [{"id": 10016, "name": "7. Fumbling in the Dark",
                                                     "times": {"full": {"avg_mins": 25.49, "submissions": 1}}}]},
            {"id": 13, "external": True, "quests": [{"id": 10017, "name": "8. Path of Divinity",
                                                     "times": {"full": {"avg_mins": 50, "submissions": 0}}}]}]},
        {"id": "S0", "name": "My Story", "stories": [
            {"id": 21, "quests": [{"id": 30, "times": {"full": {"avg_mins": 10}}}, {"id": 31, "times": {"full": {"avg_mins": 20}}},
                                  {"id": 32, "times": {"full": {"avg_mins": 30}}}]},
            {"id": 22, "quests": [{"id": 40, "times": {"full": {"avg_mins": 40}}}]}]},
    ]}
    # The steps' times, kept once in the feed's own shape (compass/curated/story-times.json since block 40,
    # section 5): here a made copy beside the reference.
    (root / "story-times.json").write_text(json.dumps(feed), encoding="utf-8")
    return ref


def stories_of(root: Path) -> Stories:
    ref = a_reference(root)
    curated = root / "estimates.json"
    curated.write_text(json.dumps({"chapters": [{"chapter": "14. Deeper Revelations", "story_id": 14, "minutes": 27.0,
                                                  "videos": [{"id": "a"}, {"id": "b"}, {"id": "c"}]}]}),
                       encoding="utf-8")
    return Stories(Names(ref), ref, curated=curated, times=root / "story-times.json")


class PerCharacter(unittest.TestCase):
    def setUp(self):
        self.stories = stories_of(temp_root())
        self.pof = self.stories.season_named("pof")

    def test_the_chapter_is_the_first_with_a_step_not_done(self):
        said = self.stories.progress(self.pof, {500, 501})
        self.assertEqual(said["in"], "2. Crystal Desert")
        self.assertEqual(said["finished"], 1)
        self.assertEqual(said["left"], ["2. Crystal Desert", "3. The Departing"])
        self.assertAlmostEqual(said["left_minutes"], 55.0)

    def test_one_branch_of_a_step_is_enough(self):
        said = self.stories.progress(self.pof, {500, 501, 502, 504})
        self.assertTrue(said["done"])

    def test_a_character_that_never_started_says_so(self):
        said = self.stories.progress(self.pof, {117})
        self.assertEqual(said["in"], "not started")
        self.assertFalse(said["started"])

    def test_my_story_counts_one_branch_a_level(self):
        my_story = self.stories.season_named("My Story")
        said = self.stories.progress(my_story, {30}, race="Human")
        # Level 1 is done (one of its two branches); left: level 10 and level 40.
        self.assertEqual(said["left"], ["level 10", "level 40"])
        self.assertAlmostEqual(said["left_minutes"], 70.0)


class TheAccountWhereTheGameKeepsNoSteps(unittest.TestCase):
    def setUp(self):
        self.stories = stories_of(temp_root())
        self.voe = self.stories.season_named("Visions of Eternity")

    def test_the_season_is_not_per_character(self):
        self.assertFalse(self.voe.per_character)

    def test_the_furthest_chapter_from_the_chapter_achievements(self):
        found = self.stories.account_furthest(self.voe, {8936: {"done": True}, 8955: {"done": True}})
        self.assertEqual(found["furthest"], "7. Fumbling in the Dark")
        states = {r["chapter"]: r["state"] for r in found["rows"]}
        self.assertEqual(states["8. Path of Divinity"], "cannot be read")
        self.assertEqual(states["14. Deeper Revelations"], "not done")

    def test_a_chapter_with_no_achievement_is_done_when_a_later_one_is(self):
        found = self.stories.account_furthest(self.voe, {8936: {"done": True}, 8955: {"done": True},
                                                          9292: {"done": True}})
        states = {r["chapter"]: r["state"] for r in found["rows"]}
        self.assertEqual(states["8. Path of Divinity"], "done, because a later chapter is")

    def test_every_chapter_left_has_its_time_and_its_kind(self):
        left = self.stories.remaining(self.voe, 2)
        kinds = {r["chapter"]: (r["minutes"], r["time"]) for r in left}
        self.assertEqual(kinds["8. Path of Divinity"], (50.0, "GW2 Story Times average"))
        self.assertEqual(kinds["14. Deeper Revelations"], (27.0, "estimated from walkthrough videos"))

    def test_the_times_are_said_as_heard(self):
        self.assertEqual(said_minutes(340.85), "about 5 hours 41 minutes")
        self.assertEqual(said_minutes(36.4), "about 36 minutes")


class LearnedFromPositions(unittest.TestCase):
    def test_a_character_standing_in_a_chapters_own_map_is_learned(self):
        root = temp_root()
        stories = stories_of(root)
        voe = stories.season_named("Visions of Eternity")
        folder = root / "positions"
        folder.mkdir()
        line = {"position": {"machine": "CHINO-DESKTOP", "character": "Ñengo", "map_id": 1598,
                             "at": "2026-09-28T01:00:00+00:00"}, "arrived_at": "2026-09-28T01:00:00+00:00"}
        (folder / "2026-09-28.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")
        positions = Positions(folder)
        learned = learned_from_positions(voe, positions)
        self.assertEqual([(r["character"], r["chapter"]) for r in learned], [("Ñengo", "7. Fumbling in the Dark")])
        # The day's file grows while he plays; only the new lines are read.
        with (folder / "2026-09-28.jsonl").open("a", encoding="utf-8") as handle:
            line["position"]["map_id"] = 1288
            line["position"]["at"] = "2026-09-28T01:05:00+00:00"
            handle.write(json.dumps(line) + "\n")
        last = positions.last_of_each()
        self.assertEqual(last[0]["map_id"], 1288)


class TimeGates(unittest.TestCase):
    NOW = _dt.datetime(2026, 9, 27, 23, 30, tzinfo=_dt.timezone.utc)

    def test_the_daily_and_weekly_resets(self):
        self.assertEqual(next_daily_reset(self.NOW), _dt.datetime(2026, 9, 28, 0, 0, tzinfo=_dt.timezone.utc))
        # 27 September 2026 is a Sunday: the weekly reset is Monday 07:30 UTC.
        self.assertEqual(next_weekly_reset(self.NOW), _dt.datetime(2026, 9, 28, 7, 30, tzinfo=_dt.timezone.utc))

    def test_a_meta_says_when_it_next_starts(self):
        gate = time_gate({"state": "READY", "meta": "Dragon's Stand", "meta_at": "2026-09-28T01:30:00+00:00"},
                         self.NOW)
        self.assertIn("Dragon's Stand next starts", gate)

    def test_a_chest_taken_today_opens_after_the_daily_reset(self):
        gate = time_gate({"state": "READY", "chest_taken": True, "time": "4 d"}, self.NOW)
        self.assertIn("today's is taken", gate)

    def test_days_of_earning_are_said_as_pace(self):
        self.assertEqual(time_gate({"state": "READY", "time": "47 d", "how": "Earned in WvW"}, self.NOW),
                         "47 d of earning at your pace")

    def test_a_done_step_is_never_gated(self):
        self.assertEqual(time_gate({"state": "DONE", "time": "47 d"}, self.NOW), "")


class AMount(unittest.TestCase):
    def test_every_step_is_checked_against_the_account(self):
        from compass.mcp.live import Reading
        from compass.mcp.unlocks import Unlocks

        ref = temp_root() / "reference"
        write_list(ref, "api-achievements", "achievements.jsonl", [
            {"id": 3736, "name": "Open Skies: Sunspear Sanctuary", "bits": [{}, {}]},
            {"id": 3662, "name": "Open Skies: Sunspear Wisdom"}, {"id": 3867, "name": "Open Skies: On Wings and a Prayer"}])
        write_list(ref, "api-masteries", "masteries.jsonl", [
            {"id": 7, "name": "Springer", "levels": [{"name": "Leap"}, {"name": "High Vault"}]}])
        values = {"account/mounts/types": ["raptor", "springer", "skimmer"], "account/achievements": [],
                  "account/wallet": [{"id": 1, "value": 30000000}], "account/masteries": [{"id": 7, "level": 1}]}

        def read(address, params=None):
            return Reading(address=address, template=address, value=values.get(address), source="record",
                           at="2026-09-27T23:00:00+00:00", age_minutes=5.0)

        look = SimpleNamespace(read=read, names=Names(ref), currency_names=lambda: {1: "Coin"})
        story = SimpleNamespace(progress_of=lambda season: {"best": {"character": "Babyrasta", "in": "9. The Departing",
                                                                      "left": ["a", "b"]}},
                                stories=SimpleNamespace(season_named=lambda text: SimpleNamespace(name=text)))
        unlocks = Unlocks(SimpleNamespace(), look, story)
        said = unlocks.unlock("the griffon mount")
        self.assertIn("To unlock the Griffon, 2 steps are left", said["spoken"])
        self.assertIn("Babyrasta, is in chapter 9, The Departing", said["spoken"])
        self.assertIn("needs the jackal", said["spoken"])
        coin = next(r for r in said["rows"] if r.get("kind") == "coin")
        self.assertTrue(coin["enough"])
        jackal = next(r for r in said["rows"] if r.get("kind") == "mastery")
        self.assertEqual(jackal["levels"]["High Vault"], True)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
