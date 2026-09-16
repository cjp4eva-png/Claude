"""(11.3) Words written to be heard.

The spoken part of every answer is read aloud - on his phone, or in his ear
while he plays - so it keeps to the rules for listening: at most six sentences,
gold said as "992 gold", no chat codes, no file names, no routes, none of the
engine's words, and never more than three things listed in one breath.  The
exact figures and the codes stay in the rows.

``words.speak`` applies the rules to every answer and refuses one that breaks
them, so no tool can forget one.
"""

from __future__ import annotations

import unittest

from compass.mcp import words
from compass.mcp.words import NotSayable, gold, listed, plain, problems, sentences, speak


class SixSentencesAtMost(unittest.TestCase):
    def test_six_is_allowed_and_seven_is_refused(self):
        six = [f"Line {n} of the answer" for n in range(1, 7)]
        self.assertEqual(len(sentences(speak(six))), 6)
        with self.assertRaises(NotSayable):
            speak(six + ["One too many"])

    def test_the_limit_is_six(self):
        self.assertEqual(words.MOST_SENTENCES, 6)


class NoEngineWordsNoFilesNoRoutes(unittest.TestCase):
    def test_the_named_engine_words_are_refused(self):
        for word in ("payload", "endpoint", "snapshot"):
            with self.subTest(word=word):
                self.assertTrue(problems(f"The {word} says Conflux is 33 of 64 steps done."))
                with self.assertRaises(NotSayable):
                    speak([f"The {word} was read 3 minutes ago"])

    def test_a_file_or_a_route_is_refused(self):
        for said in ("Read from projects.json today.", "See /api/health for more.",
                     "The archive at C:\\Users\\Alvar\\GW2Compass is fine.",
                     "Read from \\\\192.168.1.88\\NAZ\\archive.db an hour ago."):
            with self.subTest(said=said):
                self.assertIn("a file or a route", problems(said))

    def test_a_word_that_merely_contains_an_engine_word_is_fine(self):
        self.assertEqual(problems("The endpoints of the rope are tied."), [])

    def test_chat_codes_are_taken_out_of_the_spoken_words(self):
        said = plain("Legendary Retired Commander Burn Razor, Armistice Bastion [&BMULAAA=]")
        self.assertEqual(said, "Legendary Retired Commander Burn Razor, Armistice Bastion")
        self.assertIn("a chat code", problems("Go to [&BMULAAA=] now."))


class GoldSaidAsGold(unittest.TestCase):
    def test_coin_is_rounded_the_way_a_person_says_it(self):
        self.assertEqual(gold(9_921_495), "992 gold")
        self.assertEqual(gold(10_000_234), "1,000 gold")
        self.assertEqual(gold(612_276), "61 gold 23 silver")
        self.assertEqual(gold(18_720), "1 gold 87 silver")
        self.assertEqual(gold(540), "5 silver")
        self.assertEqual(gold(53), "53 copper")
        self.assertEqual(gold(0), "nothing")
        self.assertEqual(gold(None), "an unknown amount")
        self.assertEqual(gold(-4_787_725), "minus 479 gold")

    def test_the_screens_coin_is_said_as_gold_inside_a_sentence(self):
        self.assertEqual(plain("Making it: about 992g 14s 95c and 22 day(s)."),
                         "Making it: about 992 gold and 22 day(s).")
        self.assertEqual(plain("20g 40s 92c for 1, 4 from what you hold"), "20 gold 41 silver for 1, 4 from what you hold")
        self.assertIn("coin not said as gold", problems("It costs 992g 14s now."))


class NoLongLists(unittest.TestCase):
    def test_a_list_never_says_more_than_three_things(self):
        self.assertEqual(listed(["Conflux", "Coalescence"]), "Conflux and Coalescence")
        self.assertEqual(listed(["Aurora", "Bolt", "Vision"]), "Aurora, Bolt and Vision")
        self.assertEqual(listed(["a", "b", "c", "d", "e"]), "a, b, c and 2 more")
        self.assertEqual(words.MOST_LISTED, 3)

    def test_a_sentence_listing_five_things_is_refused(self):
        self.assertTrue(problems("You hold Mystic Coin, Glob of Ectoplasm, Ruby Orb, Large Bone and Ruby Crystal."))


class TheScreensNames(unittest.TestCase):
    def test_an_answer_built_from_screen_words_passes(self):
        said = speak([
            "Do next has 29 lines, 6 shown",
            "First, for Conflux: Earn 1,136 WvW Skirmish Claim Ticket, because sets Conflux's 22 days; "
            "at most 365 a week from pips",
            plain("Then Buy 6 things from Legendary Retired Commander Burn Razor for Conflux [&BMULAAA=]"),
            "On today's checklist: Daily crafts 5 of 5 done",
            "Your account was read 7 min ago",
        ])
        self.assertEqual(problems(said), [])
        self.assertIn("Do next", said)
        self.assertIn("checklist", said)


if __name__ == "__main__":
    unittest.main()
