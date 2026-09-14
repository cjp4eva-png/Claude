"""How an event starts, read off the event's own wiki page.

The sentence is in the page's opening paragraph and in no structured fact, so
what is stored is the paragraph and what is read out of it is worked out at
read time - a better reading then costs no request.  The wikitext in these
tests is the real thing, copied from the pages the owner's plans name on
2026-09-14.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.sources import wiki_events as events

from tests.compass_support import temp_root

#: The lead section of "Defeat the Legendary bounty (Legendary Awakened
#: Hoarder)", as the wiki stores it (fetched 2026-09-14).
A_BOUNTY = """{{otheruses|a specific Legendary bounty event|other Legendary bounty events|Defeat the Legendary bounty}}
{{event infobox
| name = Defeat the Legendary bounty
| location = The Bonestrand
| type = Group Event
| level = 80
}}
[[Defeat the Legendary bounty (Legendary Awakened Hoarder)|Defeat the Legendary bounty]] is a level 80 [[group event]] that occurs in [[The Desolation]]. The bounty can be picked up at the [[The Bonestrand]] [[Bounty Board]] near {{waypoint|Bonestrand Waypoint}}. The event lasts 10 minutes.
"""

#: A page that says what the event is and never says how it begins.
SAYS_NOTHING = """{{event infobox
| name = Traverse the Spirit Woods
| location = Spirit Vale
}}
'''Traverse the Spirit Woods''' is an [[event]] in [[Spirit Vale]].
"""


class ReadingAPageTests(unittest.TestCase):
    def test_the_page_says_how_the_bounty_starts(self) -> None:
        self.assertEqual(
            "The bounty can be picked up at the Bonestrand Bounty Board near Bonestrand Waypoint.",
            events.how_it_starts(A_BOUNTY))

    def test_the_sentence_carries_no_duration(self) -> None:
        """The owner cut durations from every event line on 2026-09-13, and the
        page's own paragraph is where one would come back in."""
        said = events.how_it_starts(A_BOUNTY)
        for word in ("10 minutes", "lasts"):
            self.assertNotIn(word, said)

    def test_the_wikis_own_stutter_is_not_repeated(self) -> None:
        """The page writes "at the [[The Bonestrand]] Bounty Board"; flattened
        without care that reads "at the The Bonestrand"."""
        self.assertNotIn("the The", events.how_it_starts(A_BOUNTY))

    def test_the_map_and_the_waypoint_come_off_the_page(self) -> None:
        self.assertEqual(("The Bonestrand", "Bonestrand Waypoint"), events.where_it_is(A_BOUNTY))

    def test_a_page_that_does_not_say_is_not_made_to_say(self) -> None:
        self.assertEqual("", events.how_it_starts(SAYS_NOTHING))
        facts = events.EventFacts.read({"page": "Traverse the Spirit Woods", "lead": SAYS_NOTHING})
        self.assertEqual("how it starts: not on the page", facts.said)
        self.assertEqual("Spirit Vale", facts.where, "where it is is still known")


class WhatIsStoredTests(unittest.TestCase):
    def test_the_page_is_stored_and_the_reading_happens_afterwards(self) -> None:
        """Record raw, interpret at read time: improving the reading must not
        cost another request to the wiki."""
        facts = events.EventFacts.read({"page": "A bounty", "lead": A_BOUNTY,
                                        "waypoint": "[&BNwKAAA=]"})
        self.assertTrue(facts.starts.startswith("The bounty can be picked up"))
        self.assertEqual("The Bonestrand", facts.where)
        self.assertEqual("[&BNwKAAA=]", facts.waypoint)

    def test_a_row_from_the_older_shape_is_still_read(self) -> None:
        facts = events.EventFacts.read({"page": "A bounty", "starts": "Talk to Hasara.",
                                        "where": "Desert Highlands"})
        self.assertEqual("Talk to Hasara.", facts.starts)
        self.assertEqual("Desert Highlands", facts.where)


class TheListOfPagesTests(unittest.TestCase):
    def test_the_plans_leave_the_list_and_the_source_reads_it(self) -> None:
        root = temp_root()
        (root / "state" / "projects").mkdir(parents=True, exist_ok=True)
        events.write_named(root / "state", ["Skirmish reward", "A bounty", "A bounty", ""])
        self.assertEqual(["A bounty", "Skirmish reward"], events.events_named(root / "state"))

    def test_no_list_is_no_pages_rather_than_a_crash(self) -> None:
        self.assertEqual([], events.events_named(temp_root() / "state"))

    def test_the_file_says_what_it_is_for(self) -> None:
        root = temp_root()
        (root / "state" / "projects").mkdir(parents=True, exist_ok=True)
        events.write_named(root / "state", ["A bounty"])
        held = json.loads((root / "state" / "projects" / events.NAMED_FILENAME)
                          .read_text(encoding="utf-8"))
        self.assertIn("the events the plans named", held["what"].lower())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
