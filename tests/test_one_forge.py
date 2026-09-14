"""One Mystic Forge, one chip, on both screens that name it.

Every forge in the game is the same forge.  The Command Center's forge line
carried the Mistlock Sanctuary chip while twenty-one rows of the Conflux plan
said "any Mystic Forge, Lion's Arch, Mystic Plaza" and carried no chip at all -
and Mystic Plaza is a landmark in the game data, not a waypoint, so the chip the
board drew could never have been ported to.
"""

from __future__ import annotations

import unittest

from compass.forge import (FORGE_WHERE, MISTLOCK_PASSKEYS, MISTLOCK_WAYPOINT,
                           TRADERS_FORUM_WAYPOINT, any_clause_names_a_forge, forge_waypoint,
                           names_a_forge)
from compass.projects.plan import Line, _one_forge


class Holding:
    def __init__(self, *item_ids: int) -> None:
        self.held = set(item_ids)

    def owned_anywhere(self, item_id: int) -> int:
        return 1 if item_id in self.held else 0


class WhichWaypointTests(unittest.TestCase):
    def test_with_the_permanent_passkey_it_is_mistlock(self) -> None:
        self.assertEqual(MISTLOCK_WAYPOINT, forge_waypoint(Holding(81664)))

    def test_a_two_week_passkey_counts_while_he_holds_it(self) -> None:
        for passkey in MISTLOCK_PASSKEYS:
            self.assertEqual(MISTLOCK_WAYPOINT, forge_waypoint(Holding(passkey)), passkey)

    def test_without_one_it_is_the_forum(self) -> None:
        self.assertEqual(TRADERS_FORUM_WAYPOINT, forge_waypoint(Holding()))

    def test_an_unread_account_is_not_a_passkey(self) -> None:
        self.assertEqual(TRADERS_FORUM_WAYPOINT, forge_waypoint(None))


class WhichClausesAreADirectionTests(unittest.TestCase):
    def test_the_cost_models_own_spelling_is_one(self) -> None:
        self.assertTrue(names_a_forge("any Mystic Forge, Lion's Arch, Mystic Plaza"))
        self.assertTrue(names_a_forge("any Mystic Forge"))
        self.assertTrue(names_a_forge("at a Mystic Forge"))

    def test_a_quotation_is_never_one(self) -> None:
        """Coalescence quotes the wiki: "Jump into the Mystic Forge in Lion's
        Arch".  Rewriting that would be putting our words in its mouth."""
        self.assertFalse(names_a_forge(
            "the wiki says: Jump into the Mystic Forge in Lion's Arch"))

    def test_a_how_is_asked_clause_by_clause(self) -> None:
        self.assertTrue(any_clause_names_a_forge(
            "uses up 71 you hold; any Mystic Forge, Lion's Arch"))
        self.assertFalse(any_clause_names_a_forge(
            "the wiki says: Jump into the Mystic Forge in Lion's Arch; check in game"))


class WhatAPlanLineEndsUpSayingTests(unittest.TestCase):
    def a_line(self, how: str, waypoints=()) -> Line:
        return Line(state="READY", kind="forge", step="Ancient Bone", need=220, have=71,
                    how=how, waypoints=list(waypoints))

    def test_the_words_become_the_command_centers_words(self) -> None:
        line = self.a_line("any Mystic Forge, Lion's Arch, Mystic Plaza; uses up 71 you hold")
        _one_forge(line, Holding(81664))
        self.assertEqual(f"{FORGE_WHERE}; uses up 71 you hold", line.how)

    def test_the_chip_is_the_one_the_command_center_puts_on_it(self) -> None:
        line = self.a_line("any Mystic Forge, Lion's Arch, Mystic Plaza")
        _one_forge(line, Holding(81664))
        self.assertEqual([MISTLOCK_WAYPOINT], line.waypoints)

    def test_without_a_passkey_it_is_the_forum(self) -> None:
        line = self.a_line("any Mystic Forge, Lion's Arch, Mystic Plaza")
        _one_forge(line, Holding())
        self.assertEqual([TRADERS_FORUM_WAYPOINT], line.waypoints)

    def test_the_forge_chip_leads_and_the_others_keep_their_places(self) -> None:
        line = self.a_line("any Mystic Forge, Lion's Arch", ["[&BBAEAAA=]", "[&BDkMAAA=]"])
        _one_forge(line, Holding(81664))
        self.assertEqual([MISTLOCK_WAYPOINT, "[&BBAEAAA=]", "[&BDkMAAA=]"], line.waypoints)

    def test_a_crafting_station_is_left_alone_on_purpose(self) -> None:
        """There is no one crafting station, so there is nothing honest to pin."""
        line = self.a_line("Babyrasta, Weaponsmith 500, any crafting station")
        _one_forge(line, Holding(81664))
        self.assertEqual("Babyrasta, Weaponsmith 500, any crafting station", line.how)
        self.assertEqual([], line.waypoints)

    def test_a_quoted_forge_keeps_the_wikis_sentence_and_gets_no_chip(self) -> None:
        said = "the wiki says: Jump into the Mystic Forge in Lion's Arch; check in game"
        line = self.a_line(said)
        _one_forge(line, Holding(81664))
        self.assertEqual(said, line.how)
        self.assertEqual([], line.waypoints)


class BothScreensAgreeTests(unittest.TestCase):
    def test_the_command_center_reads_the_same_rule(self) -> None:
        from compass.screens import command

        self.assertEqual(FORGE_WHERE, command.FORGE_WHERE)
        self.assertEqual(MISTLOCK_WAYPOINT, command.MISTLOCK_WAYPOINT)
        self.assertEqual(MISTLOCK_PASSKEYS, command.MISTLOCK_PASSKEYS)
        self.assertEqual(MISTLOCK_WAYPOINT, command._forge_waypoint(Holding(81664)))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
