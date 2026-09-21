"""(Step 6, block 3, sections 1 and 2) Every record has an id, a stamp and a machine,
and every write is lock, read, merge, write.

Audit B's point 7 and point 3: two programs writing one file whole, the later save
wiping the earlier one's change without a word - five projects lost that way.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
import unittest
from pathlib import Path
from unittest import mock

from compass import records
from compass.projects.model import Project, ProjectStore

from tests.compass_support import temp_root

NOW = _dt.datetime(2026, 9, 17, 12, 0, tzinfo=_dt.timezone.utc)


def at(minutes: int) -> _dt.datetime:
    return NOW + _dt.timedelta(minutes=minutes)


def clock(minutes: int):  # noqa: ANN201
    return lambda: at(minutes)


class TheOldShapeGainsIds(unittest.TestCase):
    """His files today carry no ids at all."""

    def setUp(self) -> None:
        self.state = temp_root() / "state"
        self.path = records.KINDS["projects"].path(self.state)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.old = {"what": "Your projects.", "written_at": NOW.isoformat(),
                    "projects": [{"name": "Aurora", "priority": "High", "chosen": {"Gift of Sentience": {"way": "buy"}}},
                                 {"name": "Conflux", "priority": "Normal", "chosen": {}}]}
        self.path.write_text(json.dumps(self.old), encoding="utf-8")

    def test_it_gains_the_three_fields_and_loses_nothing(self) -> None:
        store = ProjectStore.load(self.state)
        store.save(self.state)
        after = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(["Aurora", "Conflux"], [p["name"] for p in after["projects"]])
        for project in after["projects"]:
            self.assertTrue(project["id"], project)
            self.assertTrue(project["changed_at"])
            self.assertEqual(records.machine_now(), project["changed_on"])
        self.assertEqual({"way": "buy"}, after["projects"][0]["chosen"]["Gift of Sentience"])
        self.assertEqual("High", after["projects"][0]["priority"])
        kept = Path(str(self.path) + records.BEFORE_IDS)
        self.assertEqual(self.old, json.loads(kept.read_text(encoding="utf-8")), "a copy from before the ids")

    def test_an_id_is_given_once_and_an_unchanged_record_keeps_its_time(self) -> None:
        with mock.patch.object(records, "_now", clock(0)):
            ProjectStore.load(self.state).save(self.state)
        first = {p["name"]: p for p in json.loads(self.path.read_text(encoding="utf-8"))["projects"]}
        store = ProjectStore.load(self.state)
        store.get("Conflux").priority = "Low"
        with mock.patch.object(records, "_now", clock(5)):
            store.save(self.state)
        second = {p["name"]: p for p in json.loads(self.path.read_text(encoding="utf-8"))["projects"]}
        self.assertEqual(first["Aurora"]["id"], second["Aurora"]["id"], "the id is given once")
        self.assertEqual(first["Conflux"]["id"], second["Conflux"]["id"])
        self.assertEqual(first["Aurora"]["changed_at"], second["Aurora"]["changed_at"], "untouched, so unchanged")
        self.assertEqual(at(5).isoformat(), second["Conflux"]["changed_at"])
        self.assertEqual(1, len(list(Path(str(self.path) + records.BEFORE_IDS).parent.glob("*.before-ids"))))

    def test_the_window_still_writes_his_file(self) -> None:
        store = ProjectStore.load(self.state)
        store.add(Project(name="Vision", item_id=1))
        store.save(self.state)
        self.assertEqual(["Aurora", "Conflux", "Vision"],
                         sorted(p.name for p in ProjectStore.load(self.state).projects))


class TheMergeRules(unittest.TestCase):
    def setUp(self) -> None:
        self.state = temp_root() / "state"
        self.path = records.KINDS["projects"].path(self.state)

    def write(self, projects: list[dict], *, minutes: int = 0, machine: str = "DEDICATED-PC",
              before: set[str] | None = None) -> records.Merged:
        return records.save_merged(self.path, {"projects": projects}, kind="projects", machine=machine,
                                   now=clock(minutes), journal=False, before=before)

    def read(self) -> dict:
        return {p["name"]: p for p in records.read_payload(self.path, "projects")["projects"]}

    def test_a_record_another_program_added_is_kept(self) -> None:
        self.write([{"name": "Aurora", "priority": "High"}])
        mine = ProjectStore.load(self.state)                      # the window reads it here
        self.write([{"name": "Aurora", "priority": "High"}, {"name": "Bolt", "priority": "Low"}], minutes=1)
        mine.get("Aurora").priority = "Low"
        mine.save(self.state)                                     # and saves without ever seeing Bolt
        after = self.read()
        self.assertEqual(["Aurora", "Bolt"], sorted(after))
        self.assertEqual("Low", after["Aurora"]["priority"])
        self.assertEqual("Low", after["Bolt"]["priority"])

    def test_the_owner_removing_one_writes_a_tombstone(self) -> None:
        self.write([{"name": "Aurora"}, {"name": "Bolt"}])
        store = ProjectStore.load(self.state)
        store.remove("Bolt")
        store.save(self.state)
        payload = records.read_payload(self.path, "projects")
        self.assertEqual(["Aurora"], [p["name"] for p in payload["projects"]])
        self.assertEqual(1, len(payload[records.REMOVED]))
        self.assertTrue(payload[records.REMOVED][0]["removed_at"])
        self.assertEqual(records.machine_now(), payload[records.REMOVED][0]["removed_on"])

    def test_a_tombstone_beats_an_older_record_and_loses_to_a_newer_one(self) -> None:
        theirs = {"id": "abc", "name": "Bolt", "priority": "High", "changed_at": at(0).isoformat(),
                  "changed_on": "CHINO-DESKTOP"}
        stone = {"id": "abc", "removed_at": at(5).isoformat(), "removed_on": "DEDICATED-PC"}
        self.assertTrue(records._removed_by(stone, theirs))
        newer = dict(theirs, changed_at=at(9).isoformat())
        self.assertFalse(records._removed_by(stone, newer), "he made it again after removing it")

    def test_an_equal_stamp_tie_keeps_the_recording_pc_s_record(self) -> None:
        mine = {"id": "a", "name": "Aurora", "priority": "Low", "changed_at": at(0).isoformat(),
                "changed_on": "CHINO-DESKTOP"}
        theirs = dict(mine, priority="High", changed_on="DEDICATED-PC")
        merged = records.merge_record(mine, theirs, "projects", master="DEDICATED-PC")
        self.assertEqual("High", merged["priority"])
        merged = records.merge_record(theirs, mine, "projects", master="DEDICATED-PC")
        self.assertEqual("High", merged["priority"], "whichever way round it is asked")

    def test_the_newer_change_wins_and_the_picks_inside_merge_key_by_key(self) -> None:
        self.write([{"name": "Aurora", "priority": "High", "chosen": {"step one": {"way": "buy"}}}])
        theirs = self.read()["Aurora"]
        # On the other PC: a pick for another step, made a minute later.
        mine = dict(theirs, chosen={"step one": {"way": "buy"}, "step two": {"way": "craft"}},
                    changed_at=at(1).isoformat(), changed_on="CHINO-DESKTOP",
                    stamps={**theirs.get("stamps", {}), "chosen.step two": {"at": at(1).isoformat(),
                                                                            "on": "CHINO-DESKTOP"}})
        # ...and here, priority changed two minutes later.
        theirs = dict(theirs, priority="Low", changed_at=at(2).isoformat(), changed_on="DEDICATED-PC")
        merged = records.merge_record(mine, theirs, "projects", master="DEDICATED-PC")
        self.assertEqual("Low", merged["priority"], "the newer record wins outside its maps")
        self.assertEqual({"step one", "step two"}, set(merged["chosen"]), "and both picks survive")


class TwoWritersAtOnce(unittest.TestCase):
    """The window and the merge job write the same projects.json at the same moment."""

    def test_two_hundred_writes_lose_nothing_and_double_nothing(self) -> None:
        state = temp_root() / "state"
        path = records.KINDS["projects"].path(state)
        records.save_merged(path, {"projects": []}, kind="projects", journal=False)
        errors: list[BaseException] = []

        def write(mark: str) -> None:
            try:
                for number in range(100):
                    payload = {"projects": [{"name": f"{mark}{number}", "priority": "Normal"}]}
                    # Each writer knows only its own record: the other's must survive.
                    records.save_merged(path, payload, kind="projects", journal=False, before=set())
            except BaseException as exc:  # noqa: BLE001 - reported below
                errors.append(exc)

        threads = [threading.Thread(target=write, args=(mark,)) for mark in ("window-", "merge-")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(120)
        self.assertEqual([], errors)
        rows = records.read_payload(path, "projects")["projects"]
        names = [row["name"] for row in rows]
        self.assertEqual(200, len(names), "no record lost")
        self.assertEqual(200, len(set(names)), "and none doubled")
        self.assertEqual(200, len({row["id"] for row in rows}), "one id each")

    def test_his_stars_from_two_writers_lose_nothing(self) -> None:
        """Block 13, section 5: the window presses stars while the merge writes the file."""
        from compass.stars import Stars

        state = temp_root() / "state"
        errors: list[BaseException] = []

        def press(mark: str) -> None:
            try:
                stars = Stars(state)
                for number in range(100):
                    stars.set(f"{mark}{number}", f"{mark}{number}", True, now=at(number))
            except BaseException as exc:  # noqa: BLE001 - reported below
                errors.append(exc)

        threads = [threading.Thread(target=press, args=(mark,)) for mark in ("window-", "merge-")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(120)
        self.assertEqual([], errors)
        rows = records.read_payload(Stars(state).path, "stars")["stars"]
        self.assertEqual(200, len({row["key"] for row in rows}), "no star lost")
        self.assertEqual(200, len(rows), "and none doubled")
        self.assertEqual(200, len(Stars(state).keys()))


class TheOtherFiles(unittest.TestCase):
    """Every file in section 1 goes through the same door."""

    def test_each_kind_saves_with_ids_and_reads_back(self) -> None:
        state = temp_root() / "state"
        payloads = {
            "earned": {"rows": [{"item": "Gift of Battle", "hours": 8.0, "confirmed": True}]},
            "mine": {"pins": [{"id": "p1", "what": "Tequatl"}], "activities": [{"id": "a1", "what": "dailies"}]},
            "watch": {"watching": [{"id": "w1", "item_id": 19721, "kind": "buy_at_or_above", "value": 1}]},
            "holdbacks": {"19721": {"units": 25, "note": "for Conflux"}},
            "alerts": {"rules": [{"number": n, "on": n == 1} for n in range(1, 6)]},
            "questions": {"questions": [{"id": "q1", "item_id": 1, "item": "Gift", "answered": "yes"}]},
            # Block 13, section 5: the gem store's stars.
            "stars": {"stars": [{"id": "star-1", "key": "GUID-1", "name": "Abaddon's Glider", "on": True}]},
        }
        for kind, payload in payloads.items():
            with self.subTest(kind=kind):
                path = records.KINDS[kind].path(state)
                records.save_merged(path, payload, kind=kind, journal=False, now=clock(0))
                found = records.records_in(records.read_payload(path, kind), kind)
                self.assertTrue(found, kind)
                for row in found.values():
                    self.assertTrue(row.get("id"))
                    self.assertEqual(at(0).isoformat(), row.get("changed_at"))
                    self.assertEqual(records.machine_now(), row.get("changed_on"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
