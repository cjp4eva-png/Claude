"""The three requirements the account can answer about itself.

Twelve hundred distinct requirement sentences are on record; three shapes are
answerable from /v2/account and the rest are not.  These hold the parser to
exactly those three, because a guess that reads like an answer is worse than a
sentence that says to go and look.
"""

from __future__ import annotations

import unittest

from compass.account import AccountState, AreaStatus
from compass.graph.gates import ACCESS_FLAGS, IMPLIES, read


def an_account(**record) -> AccountState:
    return AccountState(account_record=dict(record),
                        areas={"account": AreaStatus("account", True, at="now")})


class ExpansionTests(unittest.TestCase):
    def test_an_expansion_he_owns_says_nothing_and_never_blocks(self) -> None:
        # It used to read "you own Janthir Wilds" on the row, in the Command
        # Center's "why now" and on Get more.  He has known that since he
        # bought it (block 11, section 7, his item 26).
        gate = read("[[Guild Wars 2: Janthir Wilds]]", an_account(access=["JanthirWilds"]))
        self.assertEqual(("expansion", True), (gate.kind, gate.met))
        self.assertEqual("", gate.says)

    def test_the_plain_spelling_is_the_one_that_actually_arrives(self) -> None:
        # The addon database holds the wiki-link form and the loader strips the
        # markup, so what reaches the gate is the plain product name.  Matching
        # only the link form answered none of the 277 offers that carry it -
        # Burn Razor's Certificate of Heroics among them.
        account = an_account(access=["GuildWars2", "PathOfFire"])
        for said in ("Guild Wars 2: Heart of Thorns", "Heart of Thorns",
                     "[[Guild Wars 2: Heart of Thorns]]",
                     "[[Guild Wars 2: Heart of Thorns|Heart of Thorns]]"):
            gate = read(said, account)
            self.assertIsNotNone(gate, said)
            # And it says nothing: an expansion he owns is not news (block 11,
            # section 7, his item 26).  What matters is that the gate is met.
            self.assertTrue(gate.met, said)
            self.assertEqual("", gate.says, said)

    def test_an_expansion_nobody_has_heard_of_is_not_read_as_one(self) -> None:
        # The pattern names the six expansions rather than taking whatever
        # follows a colon, so a seventh cannot be invented by a wiki edit.
        self.assertIsNone(read("Guild Wars 2: Something Nobody Has Heard Of",
                               an_account(access=["GuildWars2"])))

    def test_path_of_fire_grants_heart_of_thorns(self) -> None:
        # The wiki's API:2/account page: "accounts that recieve Heart of Thorns
        # by purchasing Path of Fire will not have this flag set".  The owner's
        # account is one of them, and without this seventy-one vendor offers
        # would read as needing an expansion he has had for years.
        account = an_account(access=["GuildWars2", "PathOfFire", "EndOfDragons"])
        gate = read("[[Guild Wars 2: Heart of Thorns]]", account)
        self.assertTrue(gate.met, gate.says)
        self.assertEqual("", gate.says, "an expansion he owns says nothing")
        self.assertEqual(("HeartOfThorns",), IMPLIES["PathOfFire"])

    def test_an_expansion_he_does_not_own_is_shut(self) -> None:
        gate = read("[[Guild Wars 2: End of Dragons]]", an_account(access=["GuildWars2"]))
        self.assertFalse(gate.met)
        self.assertEqual("needs End of Dragons, which this account does not own", gate.says)

    def test_the_other_wording_is_read_too(self) -> None:
        gate = read("End of Dragons to purchase", an_account(access=["EndOfDragons"]))
        self.assertTrue(gate.met)

    def test_an_expansion_the_api_does_not_report_on_says_nothing(self) -> None:
        # Visions of Eternity is on 34 vendor offers and has no access flag.
        # Reporting it as unowned would be inventing an answer.
        self.assertNotIn("visions of eternity", ACCESS_FLAGS)
        self.assertIsNone(read("[[Guild Wars 2: Visions of Eternity]]",
                               an_account(access=["GuildWars2"])))

    def test_it_says_nothing_until_the_account_has_been_read(self) -> None:
        gate = read("[[Guild Wars 2: End of Dragons]]", AccountState())
        self.assertIsNone(gate.met)
        self.assertEqual("requires End of Dragons", gate.says)


    def test_the_negated_wording_is_left_alone(self) -> None:
        # 38 offers read "account does not own [[Guild Wars 2: Heart of
        # Thorns]]" - they exist *because* he has not bought it.  Reading that
        # as "requires Heart of Thorns" would be exactly backwards.
        for said in ("account does not own [[Guild Wars 2: Heart of Thorns]]",
                     "account does not own Guild Wars 2: Heart of Thorns"):
            self.assertIsNone(read(said, an_account(access=["PathOfFire"])), said)

    def test_a_compound_requirement_is_left_alone(self) -> None:
        # 195 offers ask for an expansion and a World Experience tier in one
        # sentence.  Answering half of it would read as answering all of it.
        for said in ("[[Guild Wars 2: Heart of Thorns|Heart of Thorns]] and "
                     "[[World Experience#Provisions Master|Provisions Master]] 6th tier",
                     "Heart of Thorns and Provisions Master 6th tier",
                     "Heart of Thorns and completion of Knight of the Thorn",
                     "Janthir Wilds and completion of Forms of the Thorn",
                     "previous acquisition by buying the relic from a Visions of Eternity "
                     "relic vendor, by progressing"):
            self.assertIsNone(read(said, an_account(access=["PathOfFire"])), said)


class RankTests(unittest.TestCase):
    def test_a_wvw_rank_says_how_far_off_he_is(self) -> None:
        gate = read("WvW rank 10,000 to purchase", an_account(wvw_rank=107))
        self.assertEqual(("wvw_rank", False, 9893), (gate.kind, gate.met, gate.short_by))
        self.assertEqual("reach WvW rank 10,000; you are 107, 9,893 to go", gate.says)

    def test_a_rank_he_has_reached_is_enough(self) -> None:
        gate = read("WvW rank 10,000 to purchase", an_account(wvw_rank=12000))
        self.assertTrue(gate.met)
        self.assertEqual("you are WvW rank 12,000, which is enough", gate.says)

    def test_the_rank_is_read_from_either_schema(self) -> None:
        # It moved into a wvw object in the 2024-07-20 schema; a client pinned
        # to an older one must not silently answer "not recorded".
        self.assertEqual(107, an_account(wvw_rank=107).wvw_rank)
        self.assertEqual(240, an_account(wvw={"rank": 240, "team_id": 1}).wvw_rank)
        self.assertIsNone(an_account().wvw_rank)

    def test_a_fractal_level_reads_the_same_way(self) -> None:
        gate = read("Personal Fractal Level of 100", an_account(fractal_level=67))
        self.assertEqual(("fractal_level", False, 33), (gate.kind, gate.met, gate.short_by))
        self.assertEqual("reach personal fractal level 100; you are 67, 33 to go", gate.says)

    def test_a_rank_says_so_when_the_account_has_not_been_read(self) -> None:
        gate = read("WvW rank 10,000 to purchase", AccountState())
        self.assertIsNone(gate.met)
        self.assertIn("has not been read for it", gate.says)


class EverythingElseTests(unittest.TestCase):
    def test_a_sentence_with_two_requirements_in_it_is_left_alone(self) -> None:
        self.assertIsNone(read(
            "[[Character#Progression|level]] 80 and [[World Experience|world rank]] 14 or higher",
            an_account(wvw_rank=107)))

    def test_the_ordinary_requirements_are_left_alone(self) -> None:
        for said in ("Fractal Empowerment 2", "Janthir Explorer Proficiency",
                     "[[Fractal Rush]]", "Master of Masteries: Janthir Wilds",
                     "Unlock: Currently only obtainable by completing open-world content "
                     "from its respective expansion", ""):
            self.assertIsNone(read(said, an_account(access=["GuildWars2"], wvw_rank=1)), said)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
