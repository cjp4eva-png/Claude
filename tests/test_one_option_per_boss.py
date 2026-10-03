"""One option per boss in the pin search (block 12, section 5b; his list, item 63).

His words, with a screenshot, on 20 September at 18:52: "when i type golem mark
II i get two options, why?" - "Inquest Golem Mark II · World Bosses" (the event
schedule: it knows WHEN) and "Inquest Golem Mark II · world boss" (ArenaNet's
own list: what the game TICKS).  Each of ArenaNet's entries is paired with the
schedule's entry for the same thing, offered once, and a pin of it carries both
halves: the time in Appointments and the game's own tick.
"""

from __future__ import annotations

import datetime as _dt
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import schedule
from compass.server import AppState
from compass.screens.command import appointments
from compass.sources.wiki_metas import MetaFacts

NOW = _dt.datetime(2026, 9, 20, 22, 50, tzinfo=_dt.timezone.utc)


def _event(name: str, **more) -> dict:
    said = {"name": name, "offset": "02:00", "repeat": "03:00", "duration": 15,
            "category": "World Bosses", "location": "Mount Maelstrom",
            "wiki": "https://wiki.guildwars2.com/wiki/" + name.replace(" ", "_")}
    said.update(more)
    return said


#: The schedule's own entries, with the names it gives them: the wurm is
#: "Evolved Jungle Wurm" and links to Triple_Trouble; Drakkar's name is long
#: and its key is "drakkar".
EVENTS = {
    "Inquest Golem Mark II": _event("Inquest Golem Mark II"),
    "Evolved Jungle Wurm": _event("Evolved Jungle Wurm", key="tripleTrouble",
                                  wiki="https://wiki.guildwars2.com/wiki/Triple_Trouble"),
    "Drakkar, the Ice Dragon's Champion": _event("Drakkar, the Ice Dragon's Champion", key="drakkar",
                                                 wiki="https://wiki.guildwars2.com/wiki/Drakkar"),
    "Night and the Enemy": _event("Night and the Enemy", category="Verdant Brink", mapIds=[1052]),
    "Chak Gerent": _event("Chak Gerent", category="Tangled Depths", mapIds=[1045],
                          wiki="https://wiki.guildwars2.com/wiki/Chak_Gerent"),
    "Gang War": _event("Gang War", category="The Echovald Wilds", mapIds=[1452]),
    "Aspenwood": _event("Aspenwood", category="The Echovald Wilds", mapIds=[1452]),
    "Of Mists and Monsters": _event("Of Mists and Monsters", category="Janthir Syntri", mapIds=[1554],
                                    location="Janthir Syntri"),
    "Chak Gerent's Cousin": _event("Chak Gerent's Cousin", category="Somewhere", mapIds=[9]),
}
MAP_NAMES = {1052: "Verdant Brink", 1045: "Tangled Depths", 1452: "The Echovald Wilds",
             1554: "Janthir Syntri"}
METAS = {
    "verdant_brink_heros_choice_chest": MetaFacts(chest="Verdant Brink: Hero's Choice Chest",
                                                  meta="Night and the Enemy", map="Verdant Brink"),
    # The wiki's name for the meta is not the schedule's: paired by the map,
    # where the map has exactly one entry.
    "tangled_depths_heros_choice_chest": MetaFacts(chest="Tangled Depths: Hero's Choice Chest",
                                                   meta="King of the Jungle", map="Tangled Depths"),
    # Two entries on the map: which one pays the chest is not the lists' to say.
    "echovald_wilds_heros_choice_chest": MetaFacts(chest="Echovald Wilds: Hero's Choice Chest",
                                                   meta="Something Else", map="Echovald Wilds"),
    # The wiki names no meta: paired by the chest's own map, where the map has
    # exactly one entry (block 14, section 6b).
    "wild_island_heros_choice_chest": MetaFacts(chest="Janthir Syntri: Hero's Choice Chest",
                                                meta="", map="Janthir Syntri"),
    # ...and never by a map with two.
    "echovald_nameless_chest": MetaFacts(chest="The Echovald Wilds: Nameless Chest", meta="",
                                         map="The Echovald Wilds"),
    # No schedule on disk has these maps (21 September): the meta is named and
    # no time is guessed; the wiki says two of them have no timer at all.
    "citadel_of_zakiros_heros_choice_chest": MetaFacts(chest="Citadel of Zakiros: Hero's Choice Chest",
                                                       meta="Into the Spider's Lair", map="Citadel of Zakiros",
                                                       on_a_timer=False),
    "gyala_delve_heros_choice_chest": MetaFacts(chest="Gyala Delve: Hero's Choice Chest",
                                                meta="Destroy the ravenous wanderer", map="Gyala Delve"),
    "inner_nayos_heros_choice_chest": MetaFacts(chest="Inner Nayos: Hero's Choice Chest",
                                                meta="The Road to Heitor", map="Inner Nayos", on_a_timer=False),
}


class TheNamesAreComparedPlainlyTests(unittest.TestCase):
    def test_the_the_and_the_meta_event_words_do_not_count(self) -> None:
        self.assertEqual(schedule.norm("Shatterer"), schedule.norm("The Shatterer"))
        self.assertEqual(schedule.norm("Dragon's Stand"), schedule.norm("Dragon's Stand (meta event)"))
        self.assertEqual("inquestgolemmarkii", schedule.norm("Inquest Golem Mark II"))

    def test_the_wiki_page_an_entry_links_to_is_a_name_it_answers_to(self) -> None:
        self.assertEqual("Triple Trouble", schedule.wiki_title(EVENTS["Evolved Jungle Wurm"]))
        self.assertIn("tripletrouble", schedule.answers_to("Evolved Jungle Wurm", EVENTS["Evolved Jungle Wurm"]))


class AWorldBossIsPairedTests(unittest.TestCase):
    def pair(self, key: str, name: str):
        return schedule.for_api(EVENTS, kind="world boss", key=key, name=name)

    def test_by_its_own_name(self) -> None:
        self.assertEqual("Inquest Golem Mark II", self.pair("inquest_golem_mark_ii", "Inquest Golem Mark II")[0])

    def test_by_the_page_the_schedule_links_to(self) -> None:
        self.assertEqual("Evolved Jungle Wurm", self.pair("triple_trouble_wurm", "Triple Trouble")[0])

    def test_by_the_schedules_own_key(self) -> None:
        self.assertEqual("Drakkar, the Ice Dragon's Champion", self.pair("drakkar", "Drakkar")[0])

    def test_one_the_schedule_does_not_have_is_paired_with_nothing(self) -> None:
        self.assertIsNone(self.pair("karka_queen", "Karka Queen"))


class AMapChestIsPairedTests(unittest.TestCase):
    def pair(self, key: str):
        return schedule.for_api(EVENTS, kind="map chest", key=key, name="", metas=METAS,
                                names_by_id=MAP_NAMES)

    def test_by_the_meta_the_wiki_says_pays_it(self) -> None:
        self.assertEqual("Night and the Enemy", self.pair("verdant_brink_heros_choice_chest")[0])

    def test_by_the_map_when_the_names_differ_and_the_map_has_one_entry(self) -> None:
        self.assertEqual("Chak Gerent", self.pair("tangled_depths_heros_choice_chest")[0])

    def test_never_by_a_map_with_two_entries(self) -> None:
        self.assertIsNone(self.pair("echovald_wilds_heros_choice_chest"))

    def test_where_the_wiki_names_no_meta_by_the_chests_own_map(self) -> None:
        self.assertEqual("Of Mists and Monsters", self.pair("wild_island_heros_choice_chest")[0])

    def test_never_by_its_own_map_when_the_map_has_two_entries(self) -> None:
        self.assertIsNone(self.pair("echovald_nameless_chest"))

    def test_never_a_chest_no_schedule_has_the_map_of(self) -> None:
        for slug in ("citadel_of_zakiros_heros_choice_chest", "gyala_delve_heros_choice_chest",
                     "inner_nayos_heros_choice_chest"):
            self.assertIsNone(self.pair(slug), slug)

    def test_never_a_chest_the_wiki_has_nothing_on(self) -> None:
        self.assertIsNone(self.pair("nowhere_heros_choice_chest"))

    def test_the_map_a_chest_is_named_for(self) -> None:
        self.assertEqual("Janthir Syntri", schedule.chest_map("Janthir Syntri: Hero's Choice Chest"))
        self.assertEqual("", schedule.chest_map("Karka Queen"))


def _reference(root: Path) -> Path:
    """ArenaNet's two lists and the wiki's metas, as they sit in the reference."""
    for folder, filename, ids in (("api-worldbosses", "worldbosses.jsonl",
                                   ["inquest_golem_mark_ii", "triple_trouble_wurm", "drakkar",
                                    "karka_queen"]),
                                  ("api-mapchests", "mapchests.jsonl",
                                   ["verdant_brink_heros_choice_chest", "wild_island_heros_choice_chest",
                                    "citadel_of_zakiros_heros_choice_chest", "gyala_delve_heros_choice_chest",
                                    "inner_nayos_heros_choice_chest"])):
        (root / folder).mkdir(parents=True)
        lines = [json.dumps({"_compass": {"endpoint": folder}})] + [json.dumps({"id": i}) for i in ids]
        (root / folder / filename).write_text("\n".join(lines) + "\n", encoding="utf-8")
    (root / "wiki-metas").mkdir()
    rows = [json.dumps({"_compass": {"endpoint": "wiki"}})]
    rows += [json.dumps({"slug": slug, "chest": facts.chest, "meta": facts.meta, "map": facts.map,
                         "schedule": "" if facts.on_a_timer else "This meta event is not on a timer."})
             for slug, facts in METAS.items()]
    (root / "wiki-metas" / "metas.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return root


class TheSchedulesOwnIdComesFirstTests(unittest.TestCase):
    """The schedule names ArenaNet's id itself on 36 of its entries (21 September)."""

    CODED = {
        "Evolved Jungle Wurm": _event("Evolved Jungle Wurm", apiType="worldboss", apiCode="triple_trouble_wurm",
                                      wiki="https://wiki.guildwars2.com/wiki/Something_Else"),
        "Defending Tarir": _event("Defending Tarir", apiType="mapchest", apiCode="auric_basin_heros_choice_chest",
                                  wiki="https://wiki.guildwars2.com/wiki/Battle_in_Tarir"),
        "Trial by Fire": _event("Trial by Fire", apiType="mapchest", apiCode="auric_basin_heros_choice_chest",
                                wiki="https://wiki.guildwars2.com/wiki/Battle_in_Tarir"),
        "Battle in Tarir": _event("Battle in Tarir", apiType="mapchest", apiCode="auric_basin_heros_choice_chest"),
        "Doppelganger": _event("Doppelganger", apiType="mapchest", apiCode="elon_riverlands_heros_choice_chest",
                               wiki="https://wiki.guildwars2.com/wiki/The_Path_to_Ascension"),
        "The Path to Ascension": _event("The Path to Ascension", apiType="mapchest",
                                        apiCode="elon_riverlands_heros_choice_chest"),
        "Gang War": _event("Gang War", apiType="mapchest", apiCode="echovald_wilds_heros_choice_chest",
                           wiki="https://wiki.guildwars2.com/wiki/The_Gang_War_of_Echovald"),
        "Convergences": _event("Convergences", apiType="mapchest", apiCode="convergence_heros_choice_chest"),
    }

    def pair(self, kind: str, key: str, meta: str = ""):
        metas = {key: MetaFacts(chest="", meta=meta, map="")} if kind == "map chest" else None
        found = schedule.for_api(self.CODED, kind=kind, key=key, name="nothing alike", metas=metas)
        return found[0] if found else None

    def test_a_boss_whose_names_all_differ(self) -> None:
        self.assertEqual("Evolved Jungle Wurm", self.pair("world boss", "triple_trouble_wurm"))

    def test_of_three_entries_that_pay_a_chest_the_one_the_wiki_names(self) -> None:
        self.assertEqual("Battle in Tarir", self.pair("map chest", "auric_basin_heros_choice_chest",
                                                      meta="Battle in Tarir"))

    def test_else_the_one_that_is_its_own_pages_subject(self) -> None:
        self.assertEqual("The Path to Ascension", self.pair("map chest", "elon_riverlands_heros_choice_chest"))

    def test_one_entry_that_names_the_chest_is_the_schedules_word_not_a_guess(self) -> None:
        self.assertEqual("Gang War", self.pair("map chest", "echovald_wilds_heros_choice_chest"))
        self.assertEqual("Convergences", self.pair("map chest", "convergence_heros_choice_chest",
                                                   meta="Convergence: Outer Nayos"))


class OnceADayAtSetTimesTests(unittest.TestCase):
    """Tequatl is listed six times, each with no repeat; every time is kept."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.reference = Path(folder.name)
        (self.reference / "estreya").mkdir()
        tequatl = [{"name": "Tequatl the Sunless", "offset": at, "repeat": "", "duration": 30,
                    "location": "Sparkfly Fen"} for at in ("00:00", "03:00", "07:00", "11:30", "16:00", "19:00")]
        pvp = [{"name": "Balthazar's Brawl", "offset": "00:00", "repeat": "", "duration": 60},
               {"name": "Balthazar's Brawl", "offset": "12:00", "repeat": "", "duration": 60}]
        golem = [{"name": "Inquest Golem Mark II", "offset": "02:00", "repeat": "03:00", "duration": 15}]
        data = {"eventCategories": [{"name": "Hard World Bosses", "events": tequatl},
                                    {"name": "PvP Automated Tournaments", "events": pvp},
                                    {"name": "World Bosses", "events": golem}]}
        (self.reference / "estreya" / "events.json").write_text(json.dumps(data), encoding="utf-8")

    def test_every_time_is_kept_on_the_one_entry(self) -> None:
        from compass.sources.estreya import load_events

        events = load_events(self.reference)
        self.assertEqual(["00:00", "03:00", "07:00", "11:30", "16:00", "19:00"],
                         events["Tequatl the Sunless"]["offsets"])
        self.assertEqual(["00:00", "12:00"], events["Balthazar's Brawl"]["offsets"])
        self.assertNotIn("offsets", events["Inquest Golem Mark II"])

    def test_the_next_time_is_worked_out_from_them(self) -> None:
        from compass.sources.estreya import how_often, load_events, next_window

        tequatl = load_events(self.reference)["Tequatl the Sunless"]
        at = lambda h, m: _dt.datetime(2026, 9, 21, h, m, tzinfo=_dt.timezone.utc)  # noqa: E731
        self.assertEqual((at(7, 0), at(7, 30)), next_window(tequatl, at(4, 10)))
        # On now: the window that has not ended.
        self.assertEqual(at(11, 30), next_window(tequatl, at(11, 45))[0])
        # After the last one of the day, the first one of the next.
        self.assertEqual(_dt.datetime(2026, 9, 22, 0, 0, tzinfo=_dt.timezone.utc),
                         next_window(tequatl, at(19, 31))[0])
        self.assertEqual("6 times a day", how_often(tequatl))

    def test_a_pin_of_tequatl_has_a_time(self) -> None:
        from compass.sources.estreya import load_events, when_words

        tequatl = load_events(self.reference)["Tequatl the Sunless"]
        said = when_words(tequatl, _dt.datetime(2026, 9, 21, 4, 10, tzinfo=_dt.timezone.utc))
        self.assertTrue(said.startswith("next at "), said)
        self.assertTrue(said.endswith(", 6 times a day"), said)


class TheSearchOffersOneOptionTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        reference = _reference(Path(folder.name))
        self.app = SimpleNamespace(
            snapshot=lambda: (None, None), events=lambda: EVENTS,
            settings=SimpleNamespace(reference=SimpleNamespace(directory=str(reference))),
            # The wiki's metas as the reference holds them, and the maps' names
            # the real reference carries (no map files here).
            _schedule_pairing=lambda where: {**AppState._schedule_pairing(where), "map_names": MAP_NAMES})

    def search(self, typed: str) -> list[dict]:
        # The clock pinned OUTSIDE a run (block 44, section 1(f); the block-43 check's Finding 7): NOW is 22:50 UTC,
        # ten minutes before the made schedule's 23:00 run (02:00 and every 3 hours, 15 minutes) - on the PC's own
        # clock the Golem Mark II and Janthir Syntri tests failed from 23:00 to 23:15, every three hours ("on now,
        # every 3 hours" where "next at" is asked for).
        return AppState.command_search(self.app, typed, now=NOW)["matches"]

    def test_golem_mark_is_one_option_with_both_halves(self) -> None:
        found = [m for m in self.search("golem mark") if "golem" in m["what"].lower()]
        self.assertEqual(1, len(found), found)
        self.assertEqual("Inquest Golem Mark II", found[0]["what"])
        self.assertEqual("world boss", found[0]["kind"])
        self.assertEqual("worldboss:inquest_golem_mark_ii", found[0]["key"])
        self.assertTrue(found[0]["note"].startswith("world boss · next at "), found[0]["note"])
        self.assertEqual("Inquest Golem Mark II", found[0]["event"])

    def test_the_wurm_answers_to_both_its_names_once(self) -> None:
        for typed in ("triple trouble", "evolved jungle wurm"):
            found = self.search(typed)
            self.assertEqual(["Triple Trouble"], [m["what"] for m in found], typed)

    def test_a_meta_finds_the_chest_it_pays(self) -> None:
        found = self.search("night and the enemy")
        self.assertEqual(["Verdant Brink: Hero's Choice Chest"], [m["what"] for m in found])
        self.assertEqual("mapchest:verdant_brink_heros_choice_chest", found[0]["key"])

    def test_a_boss_the_schedule_does_not_have_is_still_offered_once_without_a_time(self) -> None:
        found = self.search("karka queen")
        self.assertEqual(["Karka Queen"], [m["what"] for m in found])
        self.assertEqual("world boss", found[0]["note"])

    def test_janthir_syntris_chest_has_the_time_of_the_entry_on_its_map(self) -> None:
        found = self.search("janthir syntri")
        chest = [m for m in found if m["kind"] == "map chest"]
        self.assertEqual(["Janthir Syntri: Hero's Choice Chest"], [m["what"] for m in chest])
        self.assertTrue(chest[0]["note"].startswith("map chest · next at "), chest[0]["note"])
        self.assertEqual("Of Mists and Monsters", chest[0]["event"])

    def test_the_three_no_schedule_has_name_their_meta_and_guess_no_time(self) -> None:
        said = {typed: [(m["what"], m["note"]) for m in self.search(typed)]
                for typed in ("zakiros", "gyala", "inner nayos")}
        self.assertEqual([("Citadel of Zakiros: Hero's Choice Chest",
                           "map chest · Into the Spider's Lair · no timer: players start it")], said["zakiros"])
        self.assertEqual([("Gyala Delve: Hero's Choice Chest",
                           "map chest · Destroy the ravenous wanderer · no time on record")], said["gyala"])
        self.assertEqual([("Inner Nayos: Hero's Choice Chest",
                           "map chest · The Road to Heitor · no timer: players start it")], said["inner nayos"])

    def test_a_meta_the_wiki_names_finds_its_chest(self) -> None:
        self.assertEqual(["Citadel of Zakiros: Hero's Choice Chest"],
                         [m["what"] for m in self.search("spider's lair")])

    def test_an_entry_of_the_schedule_nobody_pairs_is_offered_as_it_was(self) -> None:
        found = self.search("gang war")
        self.assertEqual([("Gang War", "event")], [(m["what"], m["kind"]) for m in found])


class APinCarriesBothHalvesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.account = SimpleNamespace(area_observed=lambda area: area in ("worldbosses", "mapchests"),
                                       worldbosses=["inquest_golem_mark_ii"], mapchests=[])
        self.lists = {"metas": METAS, "map_names": MAP_NAMES}

    def pinned(self, *pins) -> list[dict]:
        mine = SimpleNamespace(pins=list(pins))
        store = SimpleNamespace(active=[], projects=[])
        return appointments(store, {}, mine, EVENTS, NOW, account=self.account, lists=self.lists)["pinned"]

    def test_a_pinned_boss_has_its_time_and_the_games_tick(self) -> None:
        row, = self.pinned(SimpleNamespace(id="a", what="Inquest Golem Mark II", kind="world boss",
                                           key="worldboss:inquest_golem_mark_ii"))
        self.assertTrue(row["when"].startswith("next at "), row)
        self.assertEqual("done today", row["tick"])
        self.assertTrue(row["done"])
        self.assertEqual("Mount Maelstrom", row["where"])

    def test_a_pinned_chest_by_its_meta(self) -> None:
        row, = self.pinned(SimpleNamespace(id="b", what="Verdant Brink: Hero's Choice Chest", kind="map chest",
                                           key="mapchest:verdant_brink_heros_choice_chest"))
        self.assertTrue(row["when"].startswith("next at "), row)
        self.assertEqual("not done today", row["tick"])

    def test_a_pinned_chest_paired_by_its_map(self) -> None:
        row, = self.pinned(SimpleNamespace(id="c", what="Janthir Syntri: Hero's Choice Chest", kind="map chest",
                                           key="mapchest:wild_island_heros_choice_chest"))
        self.assertTrue(row["when"].startswith("next at "), row)
        self.assertEqual("Janthir Syntri", row["where"])
        self.assertEqual("not done today", row["tick"])

    def test_a_pinned_chest_with_no_schedule_entry_names_its_meta_and_still_ticks(self) -> None:
        zakiros, gyala = self.pinned(
            SimpleNamespace(id="z", what="Citadel of Zakiros: Hero's Choice Chest", kind="map chest",
                            key="mapchest:citadel_of_zakiros_heros_choice_chest"),
            SimpleNamespace(id="g", what="Gyala Delve: Hero's Choice Chest", kind="map chest",
                            key="mapchest:gyala_delve_heros_choice_chest"))
        self.assertEqual("Into the Spider's Lair · no timer: players start it", zakiros["when"])
        self.assertEqual("Destroy the ravenous wanderer · no time on record", gyala["when"])
        self.assertEqual("not done today", gyala["tick"])

    def test_a_pinned_boss_no_schedule_has_says_no_time_on_record(self) -> None:
        row, = self.pinned(SimpleNamespace(id="k", what="Karka Queen", kind="world boss",
                                           key="worldboss:karka_queen"))
        self.assertEqual("no time on record", row["when"])

    def test_a_pinned_event_is_as_it_was(self) -> None:
        row, = self.pinned(SimpleNamespace(id="d", what="Gang War", kind="event", key="Gang War"))
        self.assertTrue(row["when"].startswith("next at "))
        self.assertNotIn("tick", row)


if __name__ == "__main__":
    unittest.main()
