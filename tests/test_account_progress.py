"""What a plan needs to know about the account, and what it must not pretend to know."""

from __future__ import annotations

import unittest

from compass.account import AccountState, AchievementProgress, AreaStatus


def state_with(**areas: bool) -> AccountState:
    state = AccountState()
    for name, observed in areas.items():
        state.areas[name] = AreaStatus(name, observed, at="2026-09-11T05:00:00+00:00")
    return state


class NotRecordedIsNeverZeroTests(unittest.TestCase):
    def test_achievement_progress_unread_is_unknown(self) -> None:
        state = state_with(achievements=False)
        self.assertIsNone(state.achievement(1), "unread progress is unknown, never nothing done")

    def test_an_unstarted_achievement_reads_as_started_nothing(self) -> None:
        state = state_with(achievements=True)
        progress = state.achievement(999)
        self.assertIsNotNone(progress)
        self.assertFalse(progress.started, "read and genuinely not begun is a different answer")

    def test_mastery_points_unread_is_unknown(self) -> None:
        self.assertIsNone(state_with(mastery_points=False).mastery_points_free("Central Tyria"))

    def test_mastery_points_free_is_earned_less_spent(self) -> None:
        state = state_with(mastery_points=True)
        state.mastery_points["Path of Fire"] = (81, 64)
        self.assertEqual(17, state.mastery_points_free("Path of Fire"))

    def test_story_unread_names_no_character(self) -> None:
        self.assertEqual((None, 0), state_with(story=False).furthest_in_story([1, 2]))

    def test_story_names_the_character_who_is_furthest(self) -> None:
        state = state_with(story=True)
        state.story = {"Ana": {1, 2}, "Bo": {1, 2, 3}, "Cy": set()}
        self.assertEqual(("Bo", 3), state.furthest_in_story([1, 2, 3, 4]))

    def test_hero_points_empty_for_everyone_is_unknown_not_zero(self) -> None:
        # Measured on the real account 2026-09-11: the API answers with an empty
        # list for every character, level-80s included.  That is not evidence of
        # none, so it must not be shown as none.
        state = state_with(hero_points=True)
        state.hero_points = {"Ana": set(), "Bo": set()}
        self.assertFalse(state.hero_points_usable)
        self.assertIsNone(state.hero_points_taken("Ana"))

    def test_hero_points_are_used_when_any_character_has_some(self) -> None:
        state = state_with(hero_points=True)
        state.hero_points = {"Ana": {"0-1"}, "Bo": set()}
        self.assertTrue(state.hero_points_usable)
        self.assertEqual({"0-1"}, state.hero_points_taken("Ana"))
        self.assertEqual(set(), state.hero_points_taken("Bo"), "read and genuinely none")


class CollectionPartsTests(unittest.TestCase):
    def test_the_ticked_parts_of_a_collection_are_kept(self) -> None:
        progress = AchievementProgress(1, current=2, maximum=5, bits=frozenset({0, 3}))
        self.assertEqual({0, 3}, set(progress.bits))
        self.assertTrue(progress.started)


if __name__ == "__main__":
    unittest.main()
