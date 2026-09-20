"""(Block 11, section 4a) Which meta pays a map's chest, and how an untimed one starts.

His words: *"you should tell me WHAT TIME THE METAS HAPPEN AND HOW LONG I HAVE
UNTIL THEY START"*, and for the ones no timer knows about: *"it should say how
you can advance it ... same for other metas with no timer it should say why"*.

The wikitext here is the real thing, copied from the pages the load reads on
2026-09-20.  What is stored is the page's own words; the sentences are worked
out at read time, so a better reading costs no request.
"""

from __future__ import annotations

import unittest

from compass.sources import wiki_metas as metas

#: "The Road to Heitor", the meta of Inner Nayos: its lead and its notes.
ROAD_LEAD = ("[[The Road to Heitor]] is the [[meta event]] in [[Inner Nayos]]. There is no "
             "associated timer with it, and the meta depends on the readiness of the map.")
ROAD_NOTES = ("* Each event rewards 5% progress of the progress bar, meaning 20 events need "
              "to be completed for the meta preparation phase be completed.")

#: "Into the Spider's Lair" says it is not on a timer under "Event schedule",
#: and nowhere else - which is why that section is kept.
SPIDER_LEAD = ("[[Into the Spider's Lair]] is a [[map meta event]] in [[Citadel of Zakiros]] "
               "in [[Inner Nayos]].")
SPIDER_SCHEDULE = ("This meta event is not on a timer. Instead, it starts once both previous "
                   "meta events have been successfully completed: [[The Road to Heitor]] and "
                   "[[The Fangs That Gnash]].")

#: The last event of a meta, which is what the wiki records the chest against
#: on some maps.  Its infobox names the meta it belongs to.
AN_EVENT = """{{Event infobox
| location = Droknar's Light
| type = group event
| meta event = Unlocking the Wizard's Tower
| requires = soto
}}
[[Purge Lyhr's corruption]] is a level 80 [[group event]] in [[Skywatch Archipelago]]. It is the final event of the [[Unlocking the Wizard's Tower]] [[meta event]].
"""


def a_row(**fields) -> dict:
    row = {"slug": "inner_nayos_heros_choice_chest",
           "chest": "Inner Nayos: Hero's Choice Chest", "meta": "The Road to Heitor",
           "map": "Inner Nayos", "lead": ROAD_LEAD, "schedule": "", "notes": ROAD_NOTES,
           "record_version": metas.RECORD_VERSION}
    row.update(fields)
    return row


class WhatThePageSaysTests(unittest.TestCase):
    def test_a_meta_with_no_timer_says_so_and_why(self) -> None:
        facts = metas.MetaFacts.read(a_row())
        self.assertFalse(facts.on_a_timer)
        self.assertIn("depends on the readiness of the map", facts.starts)

    def test_it_also_says_how_he_can_push_it_along(self) -> None:
        facts = metas.MetaFacts.read(a_row())
        self.assertIn("20 events need to be completed", facts.advance)
        self.assertIn("5% progress", facts.advance)

    def test_the_sentence_under_event_schedule_counts_too(self) -> None:
        # "Into the Spider's Lair" says it in that section and in no other.
        facts = metas.MetaFacts.read(a_row(meta="Into the Spider's Lair", lead=SPIDER_LEAD,
                                           schedule=SPIDER_SCHEDULE, notes=""))
        self.assertFalse(facts.on_a_timer)
        self.assertIn("both previous meta events", facts.starts)

    def test_a_meta_on_a_clock_says_nothing_about_starting(self) -> None:
        facts = metas.MetaFacts.read(a_row(
            meta="The Defense of Amnytas",
            lead="[[The Defense of Amnytas]] is the [[meta event]] in [[Amnytas]].",
            notes=""))
        self.assertTrue(facts.on_a_timer)
        self.assertEqual("", facts.said, "the timers feed answers this one; the row says nothing")

    def test_the_map_is_the_one_the_chest_is_named_after(self) -> None:
        self.assertEqual("Inner Nayos", metas._map_of("Inner Nayos: Hero's Choice Chest"))
        self.assertEqual("Janthir Syntri", metas._map_of("Janthir Syntri: Hero's Choice Chest"))

    def test_nothing_is_invented_when_the_wiki_says_nothing(self) -> None:
        # Three of the nineteen chests have no fact on the wiki at all
        # (Echovald Wilds, Elon Riverlands, Janthir Syntri on 2026-09-20).
        facts = metas.MetaFacts.read(a_row(meta="", lead="", schedule="", notes=""))
        self.assertEqual("", facts.meta)
        self.assertEqual("", facts.said)


class FollowingTheEventToItsMetaTests(unittest.TestCase):
    """The wiki records the chest against a meta's last event as often as the meta."""

    def test_the_events_own_infobox_names_its_meta(self) -> None:
        found = metas._META_FIELD.search(AN_EVENT)
        self.assertIsNotNone(found)
        self.assertEqual("Unlocking the Wizard's Tower", metas.flatten(found.group(1)))

    def test_a_meta_page_does_not_name_one(self) -> None:
        self.assertIsNone(metas._META_FIELD.search(SPIDER_LEAD))


class TheLoadItselfTests(unittest.TestCase):
    """The fetch, with the wiki faked: no request leaves this test."""

    class AFakeWiki:
        def __init__(self) -> None:
            self.asked: list[str] = []

            class Clock:
                def now(self):
                    import datetime as _dt
                    return _dt.datetime(2026, 9, 20, 12, 0, tzinfo=_dt.timezone.utc)

            self.clock = Clock()

        def get_json(self, url: str):
            self.asked.append(url)
            if "action=ask" in url:
                return {"query": {"results": {"Purge Lyhr's corruption#reward1": {}}}}
            if "Purge" in url:
                return {"parse": {"wikitext": AN_EVENT}}
            return {"parse": {"wikitext": f"{SPIDER_LEAD}\n\n== Event schedule ==\n{SPIDER_SCHEDULE}\n"}}

    def test_one_chest_read_end_to_end(self) -> None:
        from tests.compass_support import temp_root

        root = temp_root()
        source = metas.WikiMetasSource(
            http=self.AFakeWiki(),
            chests={"skywatch_archipelago_heros_choice_chest":
                    "Skywatch Archipelago: Hero's Choice Chest"})

        class Settings:
            class reference:
                directory = str(root / "reference")
                wiki_api_url = "https://wiki.example/api.php"

        from compass.sources.arenanet import read_rows

        got = source.fetch(root / "staging", Settings())
        checked = source.validate(got.path)
        self.assertEqual({"chests": 1, "with_a_meta": 1, "untimed_with_words": 1}, checked.counts)
        rows = [metas.MetaFacts.read(r) for r in read_rows(got.path)]
        self.assertEqual(1, len(rows))
        self.assertEqual("Unlocking the Wizard's Tower", rows[0].meta,
                         "the chest is recorded against the meta's last event; the meta is "
                         "what a row says")
        self.assertEqual("Purge Lyhr's corruption", rows[0].event)
        self.assertFalse(rows[0].on_a_timer)
        self.assertEqual({}, metas.load(root / "nothing-here"),
                         "a folder with no dataset in it is empty, never a fault")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
