"""The pin search offers everything with a time, with the right names and times (block 40, section 4; the
appointments picture's P2 states 1, 2, 3, 4, 5 and 7 - the map bonus one out; the facts' PART 2, F2.6 to F2.9).

- Compass's own schedule additions (compass/curated/schedule-additions.json): the eleven timers the schedule file
  lacks, read beside it by the same loader;
- the four entries a name clash dropped kept apart under their own names, a pin made by an old name still finding
  its time, his pin "Convergence" untouched;
- ``startingDate`` read: the Awakened invasions and the weekly key counted from their own first day;
- the game's tasks offered, P2's label | note pairs exactly.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.sources import estreya
from compass.sources.estreya import load_events, next_said, next_window
from tests.compass_support import temp_root

#: The picture's search, 01:37 his time on 29 September.
PICTURE = _dt.datetime(2026, 9, 29, 5, 37, tzinfo=_dt.timezone.utc)
#: The facts' F2.8 moment, 20:43 UTC on 29 September.
FACTS = _dt.datetime(2026, 9, 29, 20, 43, tzinfo=_dt.timezone.utc)


def local(moment: _dt.datetime) -> str:
    return f"{moment.astimezone():%H:%M}"


def utc(hour: int, minute: int = 0, day: int = 29) -> _dt.datetime:
    return _dt.datetime(2026, 9, day, hour, minute, tzinfo=_dt.timezone.utc)


def entry(key: str, name: str, offset: str, repeat: str, duration: int, location: str = "", **more) -> dict:
    return {"key": key, "name": name, "offset": offset, "repeat": repeat, "duration": duration,
            "location": location, "waypoint": more.pop("waypoint", ""), **more}


#: The schedule file's clashing entries as the facts quote them (F2.7), his pin's convergence, two invasions and
#: the weekly key (F2.8), and Tequatl's once-a-day times.
SCHEDULE = {"version": "3.3.0", "eventCategories": [
    {"key": "weeklyBlackLionKey", "name": "Weekly Black Lion Key", "events": [
        entry("weeklyBlackLionKey", "Weekly Black Lion Key", "07:30", "07.00:00", 10080, startingDate="2022-05-09")]},
    {"key": "worldBossesHardcore", "name": "Hard World Bosses", "events": [
        entry("tequatl", "Tequatl the Sunless", "00:00", "", 15), entry("tequatl", "Tequatl the Sunless", "03:00", "", 15)]},
    {"key": "fractalIncursions", "name": "Fractal Incursions", "events": [
        entry("snowdenDrifts", "Snowden Drifts", "03:00", "04:00", 15, "Snowden Drifts")]},
    {"key": "dragonBash", "name": "Dragon Bash", "events": [
        entry("wayfarer", "Wayfarer Foothills", "00:00", "01:00", 5, "Wayfarer Foothills"),
        entry("snowden", "Snowden Drifts", "00:45", "01:00", 5, "Snowden Drifts")]},
    {"key": "invadingAwakened", "name": "Invading Awakened", "events": [
        entry("southsun", "Southsun Cove", "00:30", "07:00", 15, "Southsun Cove", startingDate="2023-02-20"),
        entry("caledon", "Caledon Forest", "02:30", "07:00", 15, "Caledon Forest", startingDate="2023-02-20"),
        entry("wayfarer", "Wayfarer Foothills", "04:30", "07:00", 15, "Wayfarer Foothills", startingDate="2023-02-20")]},
    {"key": "dragonsEnd", "name": "Dragon's End", "events": [
        entry("preparations", "Preparations", "00:00", "02:00", 5, "Dragon's End", waypoint="[&BKIMAAA=]"),
        entry("jadeMaw", "Jade Maw", "00:05", "02:00", 8, "Dragon's End", waypoint="[&BKIMAAA=]"),
        entry("preparations", "Preparations", "00:13", "02:00", 32, "Dragon's End", waypoint="[&BKIMAAA=]"),
        entry("jadeMaw", "Jade Maw", "00:45", "02:00", 15, "Dragon's End", waypoint="[&BKIMAAA=]")]},
    {"key": "mountBalrior", "name": "Mount Balrior", "events": [
        entry("convergence", "Convergence", "00:00", "03:00", 10, "Mount Balrior", waypoint="[&BK4OAAA=]")]},
]}


def a_reference() -> Path:
    root = temp_root() / "reference"
    (root / "estreya").mkdir(parents=True)
    (root / "estreya" / "events.json").write_text(json.dumps(SCHEDULE), encoding="utf-8")
    return root


class TheAdditionsAreReadBesideTheSchedule(unittest.TestCase):
    def test_eleven_timers_and_no_festival(self) -> None:
        added = [event["name"] for _, event in estreya.additions()]
        self.assertEqual(["Dusk in Castora", "Night in Castora", "Dawn in Castora", "Day in Castora",
                          "Convergence: Nexus of Eternity", "Shackles of the Ancients", "Depths of Cruelty",
                          "Reset in Auric Basin", "Prep in Tangled Depths", "Help the Outposts in Tangled Depths",
                          "Third Preparations on Dragon's End"], added)
        self.assertNotIn("Water Balloons", json.dumps(estreya.additions()), "the festival one is out (his 100)")
        self.assertEqual(Path(estreya.__file__).resolve().parent.parent / "curated" / "schedule-additions.json",
                         estreya.ADDITIONS, "shipped with the program: nothing writes his store")

    def test_the_loader_reads_them_with_the_schedule(self) -> None:
        events = load_events(a_reference())
        for name in ("Dusk in Castora", "Shackles of the Ancients", "Third Preparations on Dragon's End"):
            self.assertIn(name, events)
        self.assertEqual("[&BPwPAAA=]", events["Shackles of the Ancients"]["waypoint"])
        self.assertEqual("Day-Night Cycle", events["Dusk in Castora"]["category"],
                         "Castora's clock is a day-night cycle, as Tyria's is: never an appointment by itself")

    def test_no_additions_without_the_schedule(self) -> None:
        self.assertEqual({}, load_events(temp_root() / "no-reference"))


class TheClashesAreKeptApart(unittest.TestCase):
    def setUp(self) -> None:
        self.events = load_events(a_reference())

    def test_one_place_by_order_and_two_places_by_category(self) -> None:
        for name, was in (("First Preparations on Dragon's End", "Preparations"),
                          ("Second Preparations on Dragon's End", "Preparations"),
                          ("First Jade Maw on Dragon's End", "Jade Maw"), ("Second Jade Maw on Dragon's End", "Jade Maw"),
                          ("Fractal Incursions in Snowden Drifts", "Snowden Drifts"),
                          ("Dragon Bash in Snowden Drifts", "Snowden Drifts"),
                          ("Dragon Bash in Wayfarer Foothills", "Wayfarer Foothills"),
                          ("Invading Awakened in Wayfarer Foothills", "Wayfarer Foothills")):
            self.assertEqual(was, self.events[name]["was"], name)
        for gone in ("Preparations", "Jade Maw", "Snowden Drifts", "Wayfarer Foothills"):
            self.assertNotIn(gone, self.events)
        self.assertEqual("00:13", self.events["Second Preparations on Dragon's End"]["offset"])

    def test_once_a_day_times_still_fold_and_his_convergence_is_untouched(self) -> None:
        self.assertEqual(["00:00", "03:00"], self.events["Tequatl the Sunless"]["offsets"])
        self.assertNotIn("was", self.events["Convergence"])

    def test_a_pin_by_the_old_name_finds_the_first(self) -> None:
        self.assertEqual("First Preparations on Dragon's End", estreya.renamed(self.events, "Preparations")[0])
        self.assertIsNone(estreya.renamed(self.events, "Convergence"))

    def test_the_box_times_a_pin_made_by_the_old_name(self) -> None:
        from compass.command import Mine
        from compass.projects import ProjectStore
        from compass.screens import command

        mine = Mine(path=Mine.file(temp_root() / "state"))
        mine.pin("Preparations", kind="event", key="Preparations")
        row = command.appointments(ProjectStore([]), {}, mine, self.events, PICTURE)["pinned"][0]
        self.assertEqual(f"next at {local(utc(6))}, every 2 hours", row["when"])
        self.assertEqual("First Preparations on Dragon's End", row["schedule"])


class TheirOwnFirstDay(unittest.TestCase):
    def setUp(self) -> None:
        self.events = load_events(a_reference())

    def test_the_invasions_are_right_on_a_tuesday(self) -> None:
        """F2.8: at 20:43 UTC on Tuesday 29 September, Southsun Cove next at 01:30 UTC, Caledon Forest running
        since 20:30 UTC - counted in 7-hour steps from 20 February 2023, the file's own startingDate."""
        self.assertEqual(utc(1, 30, day=30), next_window(self.events["Southsun Cove"], FACTS)[0])
        self.assertEqual(utc(20, 30), next_window(self.events["Caledon Forest"], FACTS)[0])

    def test_the_weekly_key_is_next_monday(self) -> None:
        monday = _dt.datetime(2026, 10, 5, 7, 30, tzinfo=_dt.timezone.utc)
        self.assertEqual((monday, f"Next on {monday.astimezone():%A} at {local(monday)}."),
                         next_said(self.events["Weekly Black Lion Key"], FACTS))

    def test_a_run_begun_before_the_reset_is_still_the_one_on(self) -> None:
        help_the_outposts = {"offset": "00:50", "repeat": "02:00", "duration": 95}
        self.assertEqual(utc(22, 50, day=28), next_window(help_the_outposts, utc(0, 10))[0])


class ThePictureSearch(unittest.TestCase):
    """P2's states 1, 2, 3, 4, 5 and 7, label | note, at the picture's moment."""

    def setUp(self) -> None:
        from tests.test_the_appointments_hold_everything import MATCH, a_reference as tasks_reference, an_account

        reference = tasks_reference()
        (reference / "estreya").mkdir(parents=True, exist_ok=True)
        (reference / "estreya" / "events.json").write_text(json.dumps(SCHEDULE), encoding="utf-8")
        events = load_events(reference)
        account = an_account(match=MATCH)
        from compass.server import AppState

        self.app = SimpleNamespace(
            snapshot=lambda: (SimpleNamespace(account=account, reference=SimpleNamespace(items={})), None),
            events=lambda: events, settings=SimpleNamespace(reference=SimpleNamespace(directory=str(reference))),
            _schedule_pairing=lambda where: {**AppState._schedule_pairing(where), "map_names": {}})

    def search(self, typed: str) -> list[tuple[str, str]]:
        from unittest import mock

        from compass.server import AppState

        class Pinned(_dt.datetime):
            @classmethod
            def now(cls, tz=None):  # noqa: ANN001, ANN206
                return PICTURE if tz is None else PICTURE.astimezone(tz)

        with mock.patch("compass.server._dt.datetime", Pinned):
            return [(m["what"], m["note"]) for m in AppState.command_search(self.app, typed)["matches"]]

    def test_strike(self) -> None:
        self.assertEqual([("Raid bounties today", f"Today's four raid encounters. They change at {local(utc(0, day=30))}."),
                          ("Weekly strike missions",
                           "All 14 strike encounters, once a week. The game ticks them for you.")],
                         self.search("strike"))

    def test_pact(self) -> None:
        self.assertEqual([("Pact Supply Network Agents", f"Where the six agents stand today. They move at {local(utc(8))}.")],
                         self.search("pact"))

    def test_wvw(self) -> None:
        reset = _dt.datetime(2026, 10, 3, 2, 0, tzinfo=_dt.timezone.utc)
        self.assertEqual([("WvW skirmish", f"Every 2 hours. The next one starts at {local(utc(6))}."),
                          ("WvW matchup reset", f"Once a week, on {reset.astimezone():%A} at {local(reset)}.")],
                         self.search("wvw"))

    def test_castora(self) -> None:
        # Dusk's 05:35 run (5 minutes) is on at the picture's 05:37: "On now." since block 41 (section 1d; the
        # block-40 check's Finding 15) - the picture's "Next at 01:35." named a start already past.
        self.assertEqual([("Dusk in Castora", "On now."),
                          ("Night in Castora", f"Next at {local(utc(5, 40))}."),
                          ("Dawn in Castora", f"Next at {local(utc(6, 35))}."),
                          ("Day in Castora", f"Next at {local(utc(6, 40))}.")], self.search("castora"))

    def test_craft(self) -> None:
        self.assertEqual([("Daily crafting", "The five crafts you can make once a day. The game ticks them for you.")],
                         self.search("craft"))

    def test_preparations(self) -> None:
        self.assertEqual([("First Preparations on Dragon's End", f"Next at {local(utc(6))}."),
                          ("Second Preparations on Dragon's End", f"Next at {local(utc(6, 13))}."),
                          ("Third Preparations on Dragon's End", f"Next at {local(utc(6, 53))}.")],
                         self.search("preparations"))

    def test_his_pin_still_answers_to_its_name(self) -> None:
        self.assertEqual(("Convergence", f"Next at {local(utc(6))}."), self.search("convergence")[0])

    def test_every_task_offered_can_be_pinned(self) -> None:
        from compass import tasks
        from compass.command import Mine
        from compass.server import AppState

        mine = Mine(path=Mine.file(temp_root() / "state"))
        state = SimpleNamespace(mine=lambda: mine)
        for task in tasks.OFFERED:
            option = next(m for m in AppState.command_search(self.app, task.name)["matches"] if m["key"] == task.key)
            AppState.command_post(state, "/api/command/pin", option)
        self.assertEqual([t.name for t in tasks.OFFERED], [p.what for p in mine.pins])


if __name__ == "__main__":
    unittest.main()
